"""訓練外殼和並排比分。用假的訓練程式、假的租約、假的顯存數字，不碰顯卡。"""
import contextlib
import json
import sys
import tempfile
import unittest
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

    def test_records_time_peak_and_last_export(self):
        with tempfile.TemporaryDirectory() as d:
            seen = iter([13500, 9000, 12000])                  # 最高的在第一次，不管量到幾次都抓得到
            s = T.run(fake_cmd(Path(d), 0.3), Path(d) / "out", {"ok": True, "lost": False}, probe=lambda: next(seen, 11000), tick=0.05)
            self.assertEqual(s["exit"], 0)
            self.assertEqual(s["vram_peak_mib"], 13500)
            self.assertEqual(s["last_export"], 4000)
            self.assertEqual(s["stopped"], "")
            self.assertEqual(json.loads((Path(d) / "out" / "stats.json").read_text(encoding="utf-8")), s)

    def test_stops_when_the_lease_is_taken_back(self):
        with tempfile.TemporaryDirectory() as d:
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
        with tempfile.TemporaryDirectory() as d:
            s = T.run(fake_cmd(Path(d), 30), Path(d) / "out", {"ok": True, "lost": False}, probe=lambda: None, limit_s=0.2, tick=0.05)
            self.assertEqual(s["stopped"], "快到租約上限")
            self.assertIsNone(s["vram_peak_mib"])

    def _main(self, d, lease, extra=()):
        @contextlib.contextmanager
        def lease_fn(job, need, wait, project=""):
            self.asked = (job, need, project)
            yield lease
        return T.main([str(d), "--brush", "不存在的程式", *extra], lease_fn=lease_fn)

    def test_main_refuses_without_gpu(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self._main(Path(d), None), 2)                    # 資料夾不對
            (Path(d) / "images").mkdir()
            (Path(d) / "sparse").mkdir()
            self.assertEqual(self._main(Path(d), None), 3)                    # 仲裁器沒開
            self.assertEqual(self._main(Path(d), {"ok": False, "reason": "別人保留中"}), 4)
            self.assertEqual(self.asked, ("3D 人像訓練", 14000, "Modeling3D"))


try:
    import numpy  # noqa: F401
    from PIL import Image
except ImportError:
    Image = None


@unittest.skipUnless(Image, "沒有 Pillow 或 numpy，略過並排比分")
class Compare(unittest.TestCase):
    def test_pairs_by_name_and_scores(self):
        with tempfile.TemporaryDirectory() as d:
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

    def test_nothing_to_compare(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a").mkdir()
            (Path(d) / "b").mkdir()
            self.assertEqual(C.main([str(Path(d) / "a"), str(Path(d) / "b"), "--out", str(Path(d) / "o")]), 1)


if __name__ == "__main__":
    unittest.main()
