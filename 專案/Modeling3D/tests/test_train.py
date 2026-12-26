"""訓練外殼和並排比分。用假的訓練程式、假的租約、假的顯存數字，不碰顯卡。"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import compare as C      # noqa: E402
import train as T        # noqa: E402

FAKE = "import sys,time,pathlib\nout=pathlib.Path(sys.argv[sys.argv.index('--export-path')+1])\nout.mkdir(parents=True,exist_ok=True)\n" \
       "(out/'export_2000.ply').write_text('x')\ntime.sleep(float(sys.argv[1]))\n(out/'export_4000.ply').write_text('x')\n"


def fake_cmd(d: Path, seconds: float) -> list[str]:
    (d / "fake.py").write_text(FAKE, encoding="utf-8")
    return [sys.executable, str(d / "fake.py"), str(seconds), "--export-path", str(d / "out")]


class Train(unittest.TestCase):
    def test_command_has_what_the_plan_needs(self):
        cmd = T.command("brush", Path("d"), Path("d/out"), 30000, 0, 1920)
        self.assertEqual(cmd[:4], ["brush", "d", "--total-steps", "30000"])
        self.assertIn("--eval-save-to-disk", cmd)
        self.assertEqual(cmd[cmd.index("--eval-split-every") + 1], "8")
        self.assertNotIn("--start-iter", cmd)
        self.assertEqual(T.command("b", Path("d"), Path("o"), 30000, 20000, 1920)[-2:], ["--start-iter", "20000"])
        self.assertNotIn("--max-splats", cmd)
        self.assertNotIn("--growth-grad-threshold", cmd)
        fast = T.command("b", Path("d"), Path("o"), 30000, 0, 2160, dense=True)                 # 頭用的：點長得密，皮膚的毛孔才有點可以畫
        self.assertLessEqual(float(fast[fast.index("--growth-grad-threshold") + 1]), 5e-6)       # 訓練工具的預設是 4e-5 和 0.1；2e-5 時一顆點要管 14 個像素，毛孔畫不出來
        self.assertGreaterEqual(float(fast[fast.index("--growth-select-fraction") + 1]), 0.3)
        more = T.command("b", Path("d"), Path("o"), 30000, 0, 3840, 6_000_000)
        self.assertEqual((more[more.index("--max-resolution") + 1], more[more.index("--max-splats") + 1]), ("3840", "6000000"))

    def test_points_stop_growing_early_enough_to_settle(self):
        """訓練工具固定長到第 15,000 步：步數設少的時候會一路長到最後，剛長出來的點沒有時間學好。"""
        stop = lambda steps, **k: int((c := T.command("b", Path("d"), Path("o"), steps, 0, 1920, **k))[c.index("--growth-stop-iter") + 1])      # noqa: E731
        self.assertEqual(stop(30000), 15000)
        self.assertEqual(stop(10000), 5000)
        self.assertLess(stop(20000, dense=True), 10000)

    def test_matted_pictures_must_keep_their_outline(self):
        """去背過的畫面：透明的地方要真的空著。預設的份量太輕，臉前面會留半透明的飄點（2026-12-25 實測，沒看過的角度從 31.8 變 37.0 dB）。"""
        self.assertNotIn("--match-alpha-weight", T.command("b", Path("d"), Path("o"), 9000, 0, 1920))
        got = T.command("b", Path("d"), Path("o"), 9000, 0, 1920, matted=True)
        self.assertEqual(got[got.index("--match-alpha-weight") + 1], "1.0")
        if Image is None:
            self.skipTest("沒有 Pillow 或 numpy")
        ran = []
        done = {"vram_peak_mib": 9000, "last_export": 2000, "stopped": "", "exit": 0, "seconds": 900.0}
        for mode, want in (("RGB", False), ("RGBA", True)):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
                w = self._work(d)
                Image.new(mode, (64, 48)).save(w / "train" / "images" / "a.png")
                with unittest.mock.patch.object(T, "run", lambda cmd, *a, **k: ran.append(cmd) or done):
                    self.assertEqual(self._main(w, {"ok": True}), 0)
            self.assertEqual("--match-alpha-weight" in ran[-1], want, mode)

    def test_records_time_peak_and_last_export(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            seen = iter([13500, 9000, 12000])                  # 最高的在第一次，不管量到幾次都抓得到
            s = T.run(fake_cmd(Path(d), 0.3), Path(d) / "out", {"ok": True, "lost": False}, probe=lambda: next(seen, 11000), tick=0.05)
            self.assertEqual(s["exit"], 0)
            self.assertEqual(s["vram_peak_mib"], 13500)
            self.assertEqual(s["last_export"], 4000)
            self.assertEqual(s["stopped"], "")
            self.assertEqual(json.loads((Path(d) / "out" / "stats.json").read_text(encoding="utf-8")), s)

    def test_stops_when_the_lease_is_taken_back(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            lease = {"ok": True, "lost": False}

            def probe():                                        # 等假程式存了第一個檔才收回租約，不靠時間
                if (Path(d) / "out" / "export_2000.ply").exists():
                    lease["lost"] = True
                return 10000
            s = T.run(fake_cmd(Path(d), 30), Path(d) / "out", lease, probe=probe, tick=0.05)
            self.assertEqual(s["stopped"], "租約被收回")
            self.assertLess(s["seconds"], 20)
            self.assertEqual(s["last_export"], 2000)             # 只存到一半，之後用 --start 接著跑

    def test_stops_before_the_lease_limit(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            s = T.run(fake_cmd(Path(d), 30), Path(d) / "out", {"ok": True, "lost": False}, probe=lambda: None, limit_s=0.2, tick=0.05)
            self.assertEqual(s["stopped"], "快到租約上限")
            self.assertIsNone(s["vram_peak_mib"])

    def test_stops_when_memory_is_nearly_full(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            seen = iter([9000, 15800, 9000, 15800, 15900, 16000])       # 一次超過不算，連續三次才停
            s = T.run(fake_cmd(Path(d), 30), Path(d) / "out", {"ok": True, "lost": False}, probe=lambda: next(seen, 16000), tick=0.05, vram_limit=15700)
            self.assertEqual(s["stopped"], T.FULL)
            self.assertLess(s["seconds"], 20)
            self.assertEqual(s["vram_peak_mib"], 16000)

    def test_exit_codes_tell_the_caller_what_to_do(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w = self._work(d)
            for stats, code in (({"stopped": T.FULL, "exit": -15, "seconds": 300.0}, 6), ({"stopped": "快到租約上限", "exit": -15, "seconds": 3300.0}, 5),
                                ({"stopped": "", "exit": 1, "seconds": 900.0}, 7), ({"stopped": "", "exit": 1, "seconds": 3.0}, 1), ({"stopped": "", "exit": 0, "seconds": 900.0}, 0)):
                full = {"vram_peak_mib": 15000, "last_export": 2000, **stats}
                with unittest.mock.patch.object(T, "run", lambda *a, **k: full), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(self._main(w, {"ok": True}), code, stats)

    def _main(self, d, lease, extra=(), free=False):
        @contextlib.contextmanager
        def lease_fn(job, need, wait, project=""):
            self.asked = (job, need, project)
            yield lease
        rule = (lambda need: "") if free else (lambda need: "有人在用顯卡")          # 仲裁器沒開時改看舊規則：這裡假裝顯卡空著或被佔用
        with unittest.mock.patch.object(T.gpu_guard, "old_rule", rule), contextlib.redirect_stdout(io.StringIO()):
            return T.main([str(d), "--brush", "不存在的程式", "--wait", "0", *extra], lease_fn=lease_fn)

    def _work(self, d):
        (Path(d) / "train" / "images").mkdir(parents=True)
        (Path(d) / "train" / "sparse").mkdir()
        (Path(d) / "out").mkdir()
        return Path(d)

    def test_main_refuses_without_gpu(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            self.assertEqual(self._main(Path(d), None), 2)                    # 資料夾不對
            w = self._work(d)
            self.assertEqual(self._main(w, None), 4)                          # 仲裁器沒開，照舊規則顯卡被佔用
            self.assertEqual(self._main(w, {"ok": False, "reason": "別人保留中"}), 4)
            self.assertEqual(self.asked, ("3D 人像訓練", T.need_mib(1920), "Modeling3D"))      # 沒有指定解析度：預設 1920

    def test_asks_only_for_what_the_setting_needs(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w, asked = self._work(d), []
            for res in (1080, 1440, 1920, 2160, 2880, 3840):
                self._main(w, {"ok": False, "reason": "別人保留中"}, ["--max-resolution", str(res)])
                asked.append(self.asked[1])
            self.assertEqual(asked, sorted(asked))                            # 解析度越高要越多
            self.assertLess(asked[0], asked[-1])
            self.assertEqual(T.need_mib(2560), T.need_mib(2880))              # 表上沒有的大小：照大一級的算，寧可多借
            self.assertEqual(T.need_mib(9000), T.need_mib(3840))
            self._main(w, {"ok": False, "reason": "別人保留中"}, ["--need-mib", "5000"])
            self.assertEqual(self.asked[1], 5000)                             # 指定多少就借多少

    def test_too_little_free_memory_has_its_own_exit_code(self):
        # 輪到了但空的顯存不夠：再等也沒有用，外層要知道可以降一級；其他借不到的原因照舊是 4
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w = self._work(d)
            self.assertEqual(self._main(w, {"ok": False, "reason": "顯存不夠：剩 5000 MiB < 需要 9000 MiB"}), 8)
            self.assertEqual(self._main(w, {"ok": False, "reason": "等不到顯卡（生圖）"}), 4)

    def test_without_the_arbiter_it_follows_the_old_rule(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w = self._work(d)
            done = {"vram_peak_mib": 9000, "last_export": 2000, "stopped": "", "exit": 0, "seconds": 900.0}
            with unittest.mock.patch.object(T, "run", lambda *a, **k: done):
                self.assertEqual(self._main(w, None, free=True), 0)                 # 仲裁器沒開，顯卡空著：照做
                self.assertEqual(self._main(w, None), 4)                            # 顯卡被佔用：不做
                self.assertEqual(self._main(w, None, ["--no-gate"]), 0)             # 明講不看舊規則：照做

    def test_old_models_must_not_sit_next_to_the_training_data(self):
        # 訓練工具會把資料夾裡的 .ply 當起點（2026-12-24 實測），所以有別的模型檔就不跑
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w = self._work(d)
            (w / "train" / "old.ply").write_text("x")
            self.assertEqual(self._main(w, None), 2)
            (w / "out" / "export_9.ply").write_text("x")                        # 成品放在 out/ 沒關係
            (w / "train" / "old.ply").unlink()
            self.assertEqual(self._main(w, None), 4)

    def test_resume_names_the_starting_model(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w = self._work(d)
            self.assertEqual(self._main(w, None, ["--start", "2000"]), 2)       # 沒有那一步的成品
            (w / "out" / "export_2000.ply").write_text("第 2000 步")
            self.assertEqual(self._main(w, None, ["--start", "2000"]), 4)
            self.assertEqual((w / "train" / "init.ply").read_text(), "第 2000 步")
            self.assertEqual(self._main(w, None), 4)                            # 從頭跑：把上次留下的起點拿掉
            self.assertFalse((w / "train" / "init.ply").exists())

    def test_trains_on_the_folder_it_is_told_to(self):
        """整張畫面在 train/，切好的小塊在 tiles/，用 --data 指定。接著跑的起點也放在那一個資料夾，另一個不動。"""
        ran, done = [], {"vram_peak_mib": 9000, "last_export": 2000, "stopped": "", "exit": 0, "seconds": 900.0}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w = self._work(d)
            self.assertEqual(self._main(w, None, ["--data", "tiles"]), 2)       # 還沒切好
            shutil.copytree(w / "train", w / "tiles")
            (w / "out" / "export_2000.ply").write_text("第 2000 步")
            with unittest.mock.patch.object(T, "run", lambda cmd, *a, **k: ran.append(cmd) or done):
                self.assertEqual(self._main(w, {"ok": True}, ["--data", "tiles", "--start", "2000"]), 0)
            self.assertEqual(Path(ran[0][1]), (w / "tiles").resolve())
            self.assertEqual(((w / "tiles" / "init.ply").exists(), (w / "train" / "init.ply").exists()), (True, False))

    def test_tiny_image_files_are_padded_and_the_picture_stays_the_same(self):
        # 訓練工具讀不了小於 16,387 位元組的圖檔（2026-12-24 實測），而且一張讀不了就整批不收
        if Image is None:
            self.skipTest("沒有 Pillow 或 numpy")
        import numpy as np
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w = self._work(d)
            imgs = w / "train" / "images"
            flat = Image.new("RGBA", (640, 480), (0, 0, 0, 0))                 # 去背後整片透明：畫面不小，檔案卻只有幾百個位元組
            flat.paste((200, 120, 90, 255), (300, 200, 340, 280))
            flat.save(imgs / "flat.png")
            Image.fromarray(np.random.default_rng(0).integers(0, 255, (200, 200, 3), dtype=np.uint8)).save(imgs / "busy.png")     # 內容複雜：檔案本來就夠大
            Image.new("RGB", (64, 64), (9, 9, 9)).save(imgs / "small.jpg")     # 不是 PNG：不動
            edge = imgs / "edge.png"
            flat.save(edge)
            b = edge.read_bytes()
            edge.write_bytes(b[:-12] + self._chunk(T.TOO_SMALL - 1 - len(b) - 12) + b[-12:])     # 剛好差一個位元組
            self.assertEqual(edge.stat().st_size, T.TOO_SMALL - 1)
            before = {f.name: (f.read_bytes(), np.asarray(Image.open(f).convert("RGBA")).copy()) for f in imgs.iterdir()}
            self.assertLess(len(before["flat.png"][0]), 2000)
            self.assertEqual(self._main(w, None), 4)                             # 借顯卡之前就補好了
            for name, (old, pixels) in before.items():
                f = imgs / name
                if name in ("flat.png", "edge.png"):
                    self.assertGreaterEqual(f.stat().st_size, T.TOO_SMALL, name)
                else:
                    self.assertEqual(f.read_bytes(), old, name)                  # 夠大的、不是 PNG 的：原封不動
                with Image.open(f) as im:
                    np.testing.assert_array_equal(np.asarray(im.convert("RGBA")), pixels, name)       # 畫面一個像素都沒變
            self.assertEqual((imgs / "flat.png").stat().st_size, T.PAD_TO)
            self.assertEqual(T.pad_small_images(imgs), 0)                        # 再跑一次：沒有要補的了

    def _chunk(self, n):
        import struct
        import zlib
        body = b"x" * n
        return struct.pack(">I", n) + b"tEXt" + body + struct.pack(">I", zlib.crc32(b"tEXt" + body) & 0xFFFFFFFF)

    def test_a_file_that_is_not_really_a_png_is_left_alone(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            w = self._work(d)
            (w / "train" / "images" / "bad.png").write_bytes(b"not a png")
            self.assertEqual(T.pad_small_images(w / "train" / "images"), 0)
            self.assertEqual((w / "train" / "images" / "bad.png").read_bytes(), b"not a png")


try:
    import numpy  # noqa: F401
    from PIL import Image
except ImportError:
    Image = None


@unittest.skipUnless(Image, "沒有 Pillow 或 numpy，略過並排比分")
class Compare(unittest.TestCase):
    def test_pairs_by_name_and_scores(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            src, got, out = Path(d) / "a", Path(d) / "b", Path(d) / "o"
            src.mkdir()
            got.mkdir()
            Image.new("RGB", (40, 30), (100, 100, 100)).save(src / "f001.png")
            Image.new("RGB", (40, 30), (100, 100, 100)).save(got / "f001.png")       # 一模一樣
            Image.new("RGB", (40, 30), (100, 100, 100)).save(src / "f002.png")
            Image.new("RGB", (80, 60), (110, 100, 100)).save(got / "f002.jpg")       # 大小、副檔名不同，紅色差 10
            Image.new("RGB", (40, 30), (0, 0, 0)).save(src / "f003.png")             # 沒有對應的算圖
            r = C.compare(src, got, out)
            self.assertEqual([p["name"] for p in r["pairs"]], ["f001", "f002"])
            self.assertEqual(r["pairs"][0]["psnr"], 99.0)
            self.assertAlmostEqual(r["pairs"][1]["psnr"], 32.9, delta=0.6)             # 10·log10(255² ÷ (100÷3))
            self.assertEqual(r["worst"]["name"], "f002")
            with Image.open(out / "pair-1.jpg") as sheet:
                self.assertEqual(sheet.size, (1280, 480))
            self.assertEqual(json.loads((out / "scores.json").read_text(encoding="utf-8"))["count"], 2)

    def test_a_black_picture_is_told_apart_from_a_bad_likeness(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            for name, colour in (("人", (120, 90, 80)), ("黑衣服", (2, 2, 2)), ("全黑", (0, 0, 0)), ("很暗", (1, 0, 0))):
                Image.new("RGB", (40, 30), colour).save(Path(d) / f"{name}.png")
            Image.new("RGBA", (40, 30), (200, 200, 200, 0)).save(Path(d) / "沒有人.png")
            got = {(a, b): C.black(Path(d) / f"{a}.png", Path(d) / f"{b}.png") for a in ("人", "黑衣服", "沒有人") for b in ("全黑", "很暗")}
            self.assertEqual([k for k, v in got.items() if v], [("人", "全黑")])         # 本來就幾乎是黑的、或那一塊沒有人：黑的是對的

    def test_nothing_to_compare(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            (Path(d) / "a").mkdir()
            (Path(d) / "b").mkdir()
            self.assertEqual(C.main([str(Path(d) / "a"), str(Path(d) / "b"), "--out", str(Path(d) / "o")]), 1)


if __name__ == "__main__":
    unittest.main()
