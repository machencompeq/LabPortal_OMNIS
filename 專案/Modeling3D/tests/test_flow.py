"""流程的入口（來源怎麼分）、照片路、借顯卡、開著視窗的 Blender、卡住時的交接、成果頁。工具都換成假的，不需要顯卡、不開 Blender。"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PIL import Image  # noqa: E402

import blender_live as L  # noqa: E402
import colmap_io as C  # noqa: E402
import director as D  # noqa: E402
import gpu_guard as G  # noqa: E402
import report_page as P  # noqa: E402
import run as U  # noqa: E402
import toy  # noqa: E402

# 假的補角度工具：照合約收參數，把準備好的那一圈畫面交出去，並記下自己收到了什麼
GEN = '''import argparse, json, os, shutil, sys
from pathlib import Path
ap = argparse.ArgumentParser()
for k in ("--photos", "--out", "--views", "--body"):
    ap.add_argument(k, required=True)
a = ap.parse_args()
if os.environ.get("TOY_GEN_FAIL"):
    print("顯存不夠")
    sys.exit(3)
shutil.copytree(os.environ["TOY_GEN"], a.out)
photos = sorted(f.name for f in Path(a.photos).glob("*.png"))
if not os.environ.get("TOY_GEN_NO_TABLE"):
    (Path(a.out) / "anchors.json").write_text(json.dumps([{"photo": photos[0], "frame": "0000.png"}]))
(Path(a.out) / "seen.json").write_text(json.dumps({"photos": photos, "views": a.views, "body": a.body, "home": os.environ.get("OMNIS_M3D_HOME", "")}))
'''


def quiet(fn, *args, **kw):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        return fn(*args, **kw), out.getvalue()


class Flow(unittest.TestCase):
    """共用的假工具：訓練、擺場景、從照片的相機算圖、借顯卡。"""
    people = 2000       # 假人身上有幾個點

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.trained, self.built, self.viewed, self.leased, self.studios = [], [], [], [], []
        self.train_codes = [0]
        ring = toy.ring(24, elevations=(0,))
        for i, v in enumerate(ring):
            v["name"] = f"{i:04d}.png"
            toy.noise(self.d / "生成" / "images" / v["name"], seed=100 + i, blur=2)
        toy.write_text(self.d / "生成" / "sparse" / "0", ring)
        self.ring = ring
        (self.d / "gen.py").write_text(GEN, encoding="utf-8")
        self.photo(0, "正面.png")
        self.env = mock.patch.dict(os.environ, {"TOY_GEN": str(self.d / "生成")})
        self.env.start()
        for k in ("TOY_GEN_FAIL", "TOY_GEN_NO_TABLE", "OMNIS_M3D_GENERATOR", "OMNIS_M3D_GENERATOR_PYTHON", "OMNIS_M3D_DIRECTOR", D.ENV_NESTED):
            os.environ.pop(k, None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def photo(self, frame: int, name: str) -> Path:
        """「真照片」：某一格放大三倍。"""
        with Image.open(self.d / "生成" / "images" / f"{frame:04d}.png") as im:
            im.resize((toy.W * 3, toy.H * 3), Image.LANCZOS).save(self.d / name)
        return self.d / name

    def train(self, argv, lease_fn=None):
        self.trained.append(argv)
        w, code = Path(argv[0]), self.train_codes[min(len(self.trained), len(self.train_codes)) - 1]
        if code:
            return code
        toy.splat(w / "out" / "export_3000.ply", people=self.people)
        (w / "out" / "eval_3000").mkdir(exist_ok=True)
        for f in sorted((w / "train" / "images").glob("*.png"))[::8]:              # 跟訓練工具一樣：照檔名排，每 8 張留 1 張
            shutil.copyfile(f, w / "out" / "eval_3000" / f.name)
        (w / "out" / "stats.json").write_text(json.dumps({"seconds": 600.0, "vram_peak_mib": 13000, "exit": 0, "stopped": "", "last_export": 3000}), encoding="utf-8")
        return 0

    def build(self, result, out, blender, **kw):
        self.built.append((Path(out).name, kw))
        who, cam = next(b for b in result["boxes"] if b["name"] == "subject"), result["camera"]
        self.studios.append({"name": Path(out).name, "look": (cam["look_at"][2] - who["min"][2]) / who["size"][2], "frame": cam["focus_m"] * 24 / cam["lens_mm"] / who["size"][2]})

    def views(self, blender, script, argv, session=None, log=None, timeout=3600):
        argv = [str(v) for v in argv]
        out, names = Path(argv[argv.index("--out") + 1]), argv[argv.index("--names") + 1].split(",")
        out.mkdir(parents=True, exist_ok=True)
        for n in names:
            shutil.copyfile(out.parents[3] / "train" / "images" / n, out / (Path(n).stem + ".png"))
        self.viewed.append(names)
        return ""

    def go(self, *args, lease=None):
        @contextlib.contextmanager
        def lease_fn(job, need, wait, project=""):
            self.leased.append((job, need))
            yield {"ok": True} if lease is None else lease
        with mock.patch.object(U.train, "main", self.train), mock.patch.object(U.planner, "build", self.build), mock.patch.object(U.blender_live, "run_script", self.views):
            return quiet(U.main, [*map(str, args), "--out", str(self.d / "w"), "--brush", "brush", "--home", str(self.d / "home"), "--blender-mode", "background"], lease_fn=lease_fn)


class Sources(Flow):
    def test_tells_photos_orbit_shots_and_video_apart(self):
        for i in range(21):
            toy.noise(self.d / "很多" / f"a{i:02d}.jpg", seed=i)
        (self.d / "片.MP4").write_bytes(b"x")
        (self.d / "筆記.txt").write_text("x")
        self.assertEqual(U.sources([self.d / "正面.png"])[0], "照片")
        self.assertEqual([(k, len(f)) for k, f in [U.sources([self.d / "很多"])]], [("繞拍", 21)])
        self.assertEqual(U.sources([self.d / "很多"], "照片")[0], "照片")                     # 可以自己指定
        self.assertEqual(U.sources([self.d / "正面.png", self.d / "正面.png"], "繞拍")[0], "繞拍")
        self.assertEqual(U.sources([self.d / "片.MP4"]), ("影片", [(self.d / "片.MP4").resolve()]))
        kind, files = U.sources([self.d / "正面.png", self.d / "很多"])                       # 檔案和資料夾可以混著給
        self.assertEqual((kind, len(files)), ("繞拍", 22))
        for bad, said in (([self.d / "沒有"], "找不到來源"), ([self.d / "筆記.txt"], "看不懂這個來源"), ([self.d / "片.MP4", self.d / "正面.png"], "看不懂這個來源")):
            with self.assertRaises(U.Stop) as e:
                U.sources(bad)
            self.assertIn(said, str(e.exception))
        with self.assertRaises(U.Stop):
            U.sources([self.d / "片.MP4"], "照片")
        (self.d / "空").mkdir()
        with self.assertRaises(U.Stop):
            U.sources([self.d / "空"])

    def test_loose_orbit_photos_are_put_in_one_folder(self):
        a, b = self.d / "正面.png", self.d / "x" / "正面.png"
        b.parent.mkdir()
        shutil.copyfile(a, b)
        got = U.gather([a, b], self.d / "收")
        self.assertEqual(sorted(f.name for f in got.iterdir()), ["正面.png", "正面_1.png"])

    def test_a_bad_source_ends_with_a_usage_error_before_anything_is_made(self):
        (code, said) = self.go(self.d / "沒有這個檔.png")
        self.assertEqual((code, (self.d / "w").exists()), (2, False))
        self.assertIn("找不到來源", said)


class PhotoRoute(Flow):
    def test_one_photo_goes_through_the_generator_and_becomes_the_anchor(self):
        code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--gen-views", "24", "--blender", "blender", "--body", "半身")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        rep = json.loads((w / "report.json").read_text(encoding="utf-8"))
        self.assertEqual((rep["設定"]["來源"], rep["設定"]["張數"], rep["補角度"]), ("照片", 1, {"照片": 1, "照片大小": [[toy.W * 3, toy.H * 3]], "補了幾張": 24}))
        seen = json.loads((w / "gen" / "seen.json").read_text(encoding="utf-8"))                # 生成工具收到的：照片改過名、張數、身體範圍、工具資料夾
        self.assertEqual(seen, {"photos": ["p00.png"], "views": "24", "body": "半身", "home": str(self.d / "home")})
        self.assertEqual(self.leased[0], ("3D 人像：補角度", U.GEN_MIB))                         # 補角度要先借顯卡
        self.assertEqual({k: rep["錨點"][k] for k in ("對上的畫面", "放了幾份", "拿去學的份數", "照片", "沒用上")}, {"對上的畫面": "0000.png", "放了幾份": 8, "拿去學的份數": 7, "照片": 1, "沒用上": 0})
        names = sorted(f.name for f in (w / "train" / "images").glob("*.png"))
        self.assertEqual(names, [f"{i:04d}.png" for i in range(24)] + [f"anchor_{i}.png" for i in range(8)])
        self.assertEqual(self.viewed, [["anchor_0.png"]])                                        # 疊圖只拿真照片當標準，補出來的畫面不算
        self.assertEqual((rep["疊圖"]["張數"], rep["疊圖"]["過關"]), (1, 1))
        self.assertEqual([n for n, _ in self.built], ["close", "turn", "turn_face"])             # 半身：特寫、半身一圈、臉一圈
        page = (w / "out" / "成果.html").read_text(encoding="utf-8")
        self.assertIn("從 1 張照片補出 24 張環繞畫面", page)
        self.assertNotIn("http", page)                                                           # 成果頁不連網路
        with Image.open(w / "photos" / "p00.png") as im:
            self.assertEqual(im.info.get("exif"), None)

    def test_every_step_notes_how_long_it_took(self):
        self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--body", "半身")
        took = json.loads((self.d / "w" / "run.json").read_text(encoding="utf-8"))["report"]["用時"]
        self.assertEqual(list(took), [n for n, _ in U.STEPS])
        self.assertTrue(all(isinstance(v, float) and v >= 0 for v in took.values()), took)

    def test_several_photos_each_become_an_anchor_and_a_stranger_is_left_out(self):
        toy.noise(self.d / "不相干.png", seed=999, size=(toy.W * 3, toy.H * 3))
        os.environ["TOY_GEN_NO_TABLE"] = "1"                                                     # 生成工具沒寫對照表：每張自己找最像的那一格
        code, said = self.go(self.d / "正面.png", self.photo(6, "側面.png"), self.d / "不相干.png", "--generator", self.d / "gen.py", "--blender", "blender", "--body", "半身")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        rep = json.loads((w / "report.json").read_text(encoding="utf-8"))
        self.assertEqual((rep["錨點"]["照片"], rep["錨點"]["沒用上"], [r["對上的畫面"] for r in rep["錨點"]["每張"]]), (2, 1, ["0000.png", "0006.png"]))
        self.assertIn("有一張照片沒有用上", said)
        views = {v["name"]: v for v in C.read_images(w / "train" / "sparse" / "0")}
        self.assertEqual(len(views), 24 + 16)
        self.assertEqual((views["anchor1_3.png"]["q"], views["anchor_3.png"]["q"]), (views["0006.png"]["q"], views["0000.png"]["q"]))
        held = sorted(f.name for f in (w / "out" / "eval_3000").glob("anchor*.png"))             # 每張真照片剛好各留一份不學
        self.assertEqual(held, ["anchor1_0.png", "anchor_0.png"])
        self.assertEqual((rep["比分"]["張數"], rep["錨點"]["拿去學的份數"], self.viewed), (5, 7, [["anchor1_0.png", "anchor_0.png"]]))

    def test_without_a_generator_it_stops_plainly_and_leaves_a_handoff_note(self):
        code, said = self.go(self.d / "正面.png")
        self.assertEqual(code, 1)
        self.assertIn("停在「補角度」：還沒有裝「補角度」的生成工具", said)
        note = (self.d / "w" / "交接單.md").read_text(encoding="utf-8")
        self.assertIn("停在「補角度」", note)
        self.assertEqual((self.trained, self.leased), ([], []))

    def test_generator_problems_are_reported_in_plain_words(self):
        os.environ["TOY_GEN_FAIL"] = "1"
        code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py")
        self.assertEqual(code, 1)
        self.assertIn("補角度的工具沒有跑完（結束碼 3），紀錄在 gen.log", said)
        self.assertIn("顯存不夠", (self.d / "w" / "gen.log").read_text(encoding="utf-8", errors="replace"))
        (self.d / "g.cmd").write_text("x")
        self.assertIn("不能是批次檔", self.go(self.d / "正面.png", "--generator", self.d / "g.cmd")[1])
        self.assertIn("找不到補角度的工具", self.go(self.d / "正面.png", "--generator", self.d / "沒有.py")[1])
        del os.environ["TOY_GEN_FAIL"]
        shutil.rmtree(self.d / "生成" / "sparse")
        self.assertIn("沒有交出畫面和相機", self.go(self.d / "正面.png", "--generator", self.d / "gen.py")[1])

    def test_many_photos_can_still_be_sent_down_the_photo_route(self):
        for i in range(22):
            shutil.copyfile(self.d / "正面.png", self.d / "一堆" / f"{i}.png") if (self.d / "一堆").exists() else ((self.d / "一堆").mkdir(), shutil.copyfile(self.d / "正面.png", self.d / "一堆" / f"{i}.png"))
        code, said = self.go(self.d / "一堆", "--input", "照片", "--gen-vram-mib", "0")
        self.assertIn("停在「補角度」", said)                                                    # 明講當成照片：走照片路（這裡沒有生成工具，所以停在那一步）
        self.assertEqual(self.leased, [])

    def test_the_card_is_not_borrowed_when_the_generator_needs_none(self):
        code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--gen-vram-mib", "0")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.leased, [])                                                        # 沒有 Blender、訓練是假的：整條都沒借


class Head(Flow):
    """頭另外訓練一個模型，再接回身體。找臉換成假的：畫面是雜訊，本來就沒有臉。"""
    people = 40000      # 只看頭那一小塊，點要夠密才連得起來

    def spot(self, folder, names):
        """每張畫面正中間偏上有一張臉：相機都看著原點，所以是空間裡的同一個地方。"""
        cams, views = C.read_cameras(folder.parent.parent / "train" / "sparse" / "0"), {v["name"]: v for v in C.read_images(folder.parent.parent / "train" / "sparse" / "0")}
        out = {}
        for n in names:
            v = views[n]
            c, p = cams[v["camera_id"]], C.rotation(v["q"]) @ [0.0, 0.0, 0.2] + v["t"]
            out[n] = [{"u": c["fx"] * p[0] / p[2] + c["cx"], "v": c["fy"] * p[1] / p[2] + c["cy"], "side": c["fx"] * 0.18 / p[2], "front": True}] if self.faces else []
        return out

    def run_it(self, *more, faces=True):
        self.faces = faces
        many = self.d / "很多"
        if not many.exists():
            shutil.copytree(self.d / "生成" / "images", many)
        with mock.patch.object(U.head, "spot", self.spot):
            return self.go(many, "--sparse", self.d / "生成" / "sparse" / "0", "--blender", "blender", *more)

    def test_the_head_is_trained_on_its_own_and_put_back(self):
        code, said = self.run_it("--body", "半身", "--steps", "6000")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        self.assertEqual([Path(t[0]).name for t in self.trained], ["w", "head"])                 # 整個人一次、頭一次
        self.assertEqual(["--dense" in t for t in self.trained], [False, True])                  # 頭要最細：點長得快一點
        rep = json.loads((w / "report.json").read_text(encoding="utf-8"))["分段"]["頭"]
        self.assertEqual((rep["做"], rep["近拍"]), (True, 24))
        self.assertGreater(rep["接回去"]["頭"], 100)
        self.assertGreater(rep["接回去"]["身體"], 100)
        import crop
        whole, body = (len(crop.read_ply(w / "out" / f)[1]) for f in ("subject.ply", "body.ply"))
        self.assertEqual(whole, rep["接回去"]["頭"] + rep["接回去"]["身體"])
        with Image.open(next((w / "parts" / "head" / "train" / "images").glob("*.png"))) as im:
            self.assertLess(im.size[0], toy.W)                                                   # 只裁頭那一塊
        code, said = self.run_it("--body", "半身", "--steps", "6000", "--redo", "分段")            # 重做分段：從原本的身體重新接，不會接在接過的上面
        self.assertEqual((code, len(crop.read_ply(w / "out" / "body.ply")[1])), (0, body), said)
        self.assertEqual(len(crop.read_ply(w / "out" / "subject.ply")[1]), whole)

    def test_the_face_ring_looks_at_the_head(self):
        self.run_it("--body", "半身")
        ring = next(r for r in self.studios if r["name"] == "turn_face")
        with open(self.d / "w" / "head.json", encoding="utf-8") as f:
            h = json.load(f)
        self.assertGreater(ring["look"], 0.5)                                                    # 臉在上半身，不是照固定比例猜的
        self.assertLess(ring["frame"], 0.75)
        self.assertEqual(h["根據"], "臉")

    def test_without_faces_or_when_told_not_to_the_body_stays_as_it_is(self):
        code, said = self.run_it("--body", "半身", "--no-parts", faces=False)
        self.assertEqual((code, len(self.trained)), (0, 1), said)
        self.assertFalse((self.d / "w" / "out" / "body.ply").exists())
        self.assertIsInstance(json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["分段"], str)

    def test_a_head_that_fails_to_train_does_not_throw_the_body_away(self):
        self.train_codes = [0, 1]
        code, said = self.run_it("--body", "半身")
        self.assertEqual(code, 0, said)
        rep = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["分段"]["頭"]
        self.assertFalse(rep["做"])
        self.assertIn("沒有訓練完", rep["說明"])


class Rings(Flow):
    """轉盤圖給手機看：轉的時候用小張的，停下來才抓原本那一張。"""

    def test_big_frames_get_small_copies_for_turning(self):
        ring = self.d / "turn_face"
        for i in range(3):
            toy.noise(ring / f"turn_{i:03d}.jpg", seed=i, size=(1600, 2000), blur=3)
        before = (ring / "turn_000.jpg").read_bytes()
        self.assertTrue(U.small_frames(ring))
        self.assertEqual(sorted(f.name for f in (ring / "s").iterdir()), ["turn_000.jpg", "turn_001.jpg", "turn_002.jpg"])
        with Image.open(ring / "s" / "turn_002.jpg") as im:
            self.assertEqual(im.size, (U.SMALL_WIDTH, U.SMALL_WIDTH * 2000 // 1600))
        self.assertEqual((ring / "turn_000.jpg").read_bytes(), before)                           # 原本那一張不動

    def test_frames_that_are_already_small_are_left_alone(self):
        ring = self.d / "turn"
        toy.noise(ring / "turn_000.jpg", size=(640, 480))
        self.assertFalse(U.small_frames(ring))
        self.assertFalse((ring / "s").exists())

    def test_the_window_opens_only_after_the_card_is_borrowed(self):
        """Blender 的視窗一開就佔顯存。先開才借，等顯卡的時候會佔著別人要用的。"""
        order = []

        @contextlib.contextmanager
        def lease_fn(job, need, wait, project=""):
            order.append("借")
            yield {"ok": True}
            order.append("還")

        class Window:
            def run(self, *a, **kw):
                order.append("清")

        a = mock.Mock(wait=1, lease_fn=lease_fn, no_gate=False, keep_open=False, blender_mode="live", home=str(self.d), blender="blender", live=None, live_failed=False)
        with mock.patch.object(L.Session, "open", lambda *x, **kw: order.append("開") or Window()), mock.patch.object(L.Session, "alive", lambda s: False), mock.patch.object(U, "settle", lambda: order.append("等")):
            for _ in range(2):
                with U.on_card(a, "算圖", {}) as s:
                    order.append("算")
                    self.assertIsInstance(s, Window)
        self.assertEqual(order, ["借", "開", "算", "清", "等", "還", "借", "算", "清", "等", "還"])     # 還之前等顯存真的退回來

    def test_waits_until_the_memory_is_really_back(self):
        """場景清掉以後，驅動程式要過一下才把顯存還回去。還沒退完就還顯卡，下一個人會借不到。"""
        got, now = iter([9000, 9000, 5200, 2100, 2100, 2100, 2100]), [0.0]
        U.settle(probe=lambda: next(got), sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])
        self.assertLess(now[0], 6)
        now[0] = 0.0
        U.settle(probe=lambda: 9000 - 100 * now[0], sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])     # 一直在動：最多等一下就走
        self.assertLessEqual(now[0], U.SETTLE_S + 1)
        U.settle(probe=lambda: None, sleep=lambda s: self.fail("量不到就不用等"), clock=lambda: 0.0)


class Handoff(Flow):
    def test_local_model_picks_from_the_menu_and_the_flow_tries_once_more(self):
        self.train_codes = [4, 0]
        asked = []

        def ask(messages):
            asked.append(messages)
            return '{"動作": "重跑這一步", "原因": "顯卡剛好被佔用"}'
        with mock.patch.object(U.planner, "ask_model", ask):
            code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--director", "local")
        self.assertEqual(code, 0, said)
        self.assertEqual((len(self.trained), len(asked)), (3, 1))                                # 整個人失敗一次、重跑成功一次，再加頭一次
        self.assertIn("地端模型挑的動作：重跑這一步", said)
        self.assertIn("停在「訓練」", asked[0][1]["content"])                                    # 模型看到的是交接單的文字
        self.assertNotIn("正面.png", asked[0][0]["content"])

    def test_local_model_that_keeps_failing_stops_after_the_allowed_rounds(self):
        self.train_codes = [4]
        with mock.patch.object(U.planner, "ask_model", lambda m: '{"動作": "重跑這一步"}'):
            code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--director", "local", "--director-rounds", "2")
        self.assertEqual((code, len(self.trained)), (1, 2))                                      # 同一個動作試過就不再挑，改成等人處理
        self.assertIn("等人處理", said)

    def test_claude_code_gets_the_note_and_only_what_it_needs(self):
        self.train_codes = [4]
        got = {}

        def repair(work, text, attach, **kw):
            got.update(kw, text=text, attach=attach)
            return {"說了什麼": "原因：顯卡被佔用。", "被拒絕的動作": 1}
        with mock.patch.object(U.director, "repair", repair):
            code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--director", "claude")
            self.assertEqual(code, 1)
            self.assertEqual((got["sees"], got["rounds"], got["attach"]), ("需要的", 2, []))
            self.assertIn("原因：顯卡被佔用。", said)
            self.assertIn("有 1 個動作因為沒有人可以按核准而沒做", said)
            got.clear()
            with mock.patch.dict(os.environ, {D.ENV_NESTED: "1"}):                               # Claude Code 自己重跑流程時：不會再叫一次 Claude Code
                self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--director", "claude")
            self.assertEqual(got, {})

    def test_strict_mode_turns_a_failed_overlay_into_an_exit_code(self):
        def dark(blender, script, argv, session=None, log=None, timeout=3600):                    # 算出來全黑：疊圖一定不過
            argv = [str(v) for v in argv]
            out = Path(argv[argv.index("--out") + 1])
            out.mkdir(parents=True, exist_ok=True)
            for n in argv[argv.index("--names") + 1].split(","):
                Image.new("RGB", (toy.W, toy.H)).save(out / (Path(n).stem + ".png"))
            return ""
        self.views = dark
        code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--blender", "blender", "--body", "半身", "--strict")
        self.assertEqual(code, 3, said)
        self.assertIn("疊圖沒有全部過關", said)
        note = (self.d / "w" / "交接單.md").read_text(encoding="utf-8")
        self.assertIn("疊圖有 1 張沒過門檻", note)
        self.assertIn("_diff.jpg", note)                                                         # 「需要的」：只附沒過那張的差異圖
        self.assertNotIn("_photo.jpg", note)
        self.assertIn("疊圖有 1 張沒過", (self.d / "w" / "out" / "成果.html").read_text(encoding="utf-8"))
        self.assertEqual(self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--blender", "blender", "--body", "半身")[0], 0)      # 不加 --strict：照樣回 0，結果寫在報告裡


class Guard(unittest.TestCase):
    def test_old_rule(self):
        self.assertEqual(G.old_rule(8000, free=lambda: None), "")                                # 沒有 NVIDIA 顯卡：沒有東西好管
        self.assertEqual(G.old_rule(8000, free=lambda: 12000, loaded=lambda: []), "")
        self.assertIn("語言模型還載在顯卡上（gpt-oss）", G.old_rule(8000, free=lambda: 12000, loaded=lambda: ["gpt-oss"]))
        self.assertIn("顯存只空著 8500 MiB", G.old_rule(8000, free=lambda: 8500, loaded=lambda: []))        # 要多留 1 GiB

    def lease(self, value):
        @contextlib.contextmanager
        def fn(job, need, wait, project=""):
            self.asked = (job, need, project)
            yield value
        return fn

    def test_borrow(self):
        with G.borrow("訓練", 9000, 5, self.lease({"ok": True})) as got:
            self.assertEqual((got, self.asked), ({"ok": True}, ("訓練", 9000, "Modeling3D")))
        with self.assertRaises(G.Busy) as e:
            with G.borrow("訓練", 9000, 5, self.lease({"ok": False, "reason": "保留時段"})):
                self.fail("借不到就不該進來")
        self.assertIn("保留時段", str(e.exception))
        answers, naps = iter(["忙", "忙", ""]), []
        now = iter(range(0, 1000, 10))
        with contextlib.redirect_stdout(io.StringIO()):
            with G.borrow("訓練", 9000, 60, self.lease(None), rule=lambda need: next(answers), sleep=naps.append, clock=lambda: next(now)) as got:
                self.assertEqual((got, len(naps)), (None, 2))                                    # 仲裁器沒開：等到舊規則說可以
            with self.assertRaises(G.Busy):
                with G.borrow("訓練", 9000, 0, self.lease(None), rule=lambda need: "忙"):
                    self.fail("等不到就不該進來")
            with G.borrow("訓練", 9000, 0, self.lease(None), no_gate=True, rule=lambda need: "忙") as got:
                self.assertIsNone(got)                                                           # 明講不看舊規則

    def refused(self, *args, **kw):
        with self.assertRaises(G.Busy) as e, contextlib.redirect_stdout(io.StringIO()):
            with G.borrow(*args, **kw):
                self.fail("借不到就不該進來")
        return e.exception

    def test_too_little_free_memory_is_not_the_same_as_waiting_for_a_turn(self):
        # 拒絕的那句話由真的仲裁器來說，不在這裡抄一份：哪天那邊改了字，這裡就會紅
        with mock.patch.object(sys, "path", [str(Path(G.__file__).resolve().parent.parent / "LOCALLLM" / "host"), *sys.path]):
            import gpu_gate
        with mock.patch.object(gpu_gate.Gate, "ollama_loaded", lambda self: []), mock.patch.object(gpu_gate, "VRAM_WAIT_S", 0):
            said, _ = quiet(gpu_gate.Gate(vram=lambda: 5000).acquire, "訓練", 9000, 0)
        why = self.refused("訓練", 9000, 5, self.lease(said))
        self.assertIsInstance(why, G.Short)
        self.assertIn("剩 5000 MiB", str(why))
        why = self.refused("訓練", 9000, 0, self.lease(None), rule=lambda need: G.old_rule(need, free=lambda: 5000, loaded=lambda: []))
        self.assertIsInstance(why, G.Short)                                                      # 仲裁器沒開、照舊規則看的時候也一樣
        for lease, rule in (({"ok": False, "reason": "等不到顯卡（生圖）"}, None), ({"ok": False, "reason": "保留時段：SDGS"}, None), (None, lambda need: "語言模型還載在顯卡上（gpt-oss）")):
            self.assertNotIsInstance(self.refused("訓練", 9000, 0, self.lease(lease), rule=rule), G.Short)    # 還沒輪到：不是顯存的問題


class Live(unittest.TestCase):
    def test_only_listed_scripts_and_plain_text_get_in(self):
        ok = json.dumps({"script": "blender_views", "argv": ["--out", "x"]}).encode()
        self.assertEqual(L.parse_job(ok), ("blender_views", ["--out", "x"]))
        self.assertEqual(L.parse_job(b'{"script": "quit"}'), ("quit", []))
        for bad in (b'{"script": "os", "argv": []}', b'{"script": "../x", "argv": []}', b'{"script": "blender_views", "argv": [1]}', b'{"script": "blender_views", "argv": "rm"}',
                    b'[1]', b'\xff\xfe', b'import os', b'{"script": "blender_build", "argv": ["' + b"a" * L.JOB_BYTES + b'"]}'):
            with self.assertRaises(ValueError):
                L.parse_job(bad)
        with self.assertRaises(L.LiveError):
            L.run_script("blender", "os", [])                                                    # 背景模式也只跑清單上的
        with tempfile.TemporaryDirectory() as d, self.assertRaises(L.LiveError):
            L.Session(Path(d)).run("subprocess", [])
        self.assertEqual(list((Path(d) / "jobs").glob("*")) if (Path(d) / "jobs").exists() else [], [])

    def serve(self, root: Path, reply):
        """假的 Blender：看到工作檔就照 reply 回。"""
        def loop():
            end = time.time() + 5
            while time.time() < end:
                for f in (root / "jobs").glob("*.json"):
                    job = json.loads(f.read_text(encoding="utf-8"))
                    f.unlink()
                    L._write(root / "done" / f.name, reply(job))
                    return
                time.sleep(0.02)
        (root / "jobs").mkdir(parents=True, exist_ok=True)
        (root / "done").mkdir(parents=True, exist_ok=True)
        L._write(root / L.HEART, {"pid": os.getpid(), "time": time.time(), "busy": None, "step": ""})
        t = threading.Thread(target=loop, daemon=True)
        t.start()
        return t

    def test_hands_a_job_over_and_gets_the_answer_back(self):
        with tempfile.TemporaryDirectory() as d:
            root, got = Path(d), []
            t = self.serve(root, lambda job: (got.append(job), {"ok": True, "output": "轉盤 1/1\n"})[1])
            self.assertEqual(L.Session(root).run("blender_build", ["--out", 3], poll=0.02), "轉盤 1/1\n")
            t.join()
            self.assertEqual(got, [{"script": "blender_build", "argv": ["--out", "3"]}])         # 參數一律變成文字
            self.assertEqual(list((root / "done").iterdir()), [])
            t = self.serve(root, lambda job: {"ok": False, "error": "人像檔案裡沒有可以用的模型", "output": "x"})
            with self.assertRaises(L.LiveError) as e:
                L.Session(root).run("blender_views", [], poll=0.02)
            self.assertIn("人像檔案裡沒有可以用的模型", str(e.exception))
            t.join()

    def test_knows_when_the_window_is_gone(self):
        with tempfile.TemporaryDirectory() as d:
            root, s = Path(d), L.Session(Path(d))
            self.assertFalse(s.alive())
            L._write(root / L.HEART, {"pid": os.getpid(), "time": time.time() - 3, "busy": None})
            self.assertTrue(s.alive())
            L._write(root / L.HEART, {"pid": os.getpid(), "time": time.time() - 600, "busy": None})
            self.assertFalse(s.alive())                                                          # 閒著卻很久沒心跳：當成不在了
            L._write(root / L.HEART, {"pid": os.getpid(), "time": time.time() - 600, "busy": "blender_build"})
            self.assertTrue(s.alive())                                                           # 正在算很久的圖：看那個程式還在不在
            L._write(root / L.HEART, {"pid": 0, "time": time.time() - 600, "busy": "blender_build"})
            self.assertFalse(s.alive())
            (root / L.HEART).write_text("壞掉的", encoding="utf-8")
            self.assertFalse(s.alive())
            with self.assertRaises(L.LiveError) as e, mock.patch.object(L.time, "sleep", lambda s: None):
                s.run("blender_build", [], timeout=0.01)
            self.assertIn("還沒做完", str(e.exception))

    def test_opens_a_window_only_when_none_is_waiting(self):
        with tempfile.TemporaryDirectory() as d:
            home, started = Path(d), []

            def popen(cmd, **kw):
                started.append(cmd)
                L._write(home / "live" / L.HEART, {"pid": os.getpid(), "time": time.time(), "busy": None})
            L.Session.open("blender.exe", home, wait_s=5, popen=popen)
            L.Session.open("blender.exe", home, wait_s=5, popen=popen)                           # 已經有一個在等了：不再開
            self.assertEqual(len(started), 1)
            cmd = started[0]
            self.assertEqual((cmd[0], cmd[1:5], cmd[-4:-1]), ("blender.exe", ["--factory-startup", "--disable-autoexec", "--no-window-focus", "--offline-mode"], ["--", "--serve", "--root"]))
            with tempfile.TemporaryDirectory() as e, self.assertRaises(L.LiveError):
                L.Session.open("blender.exe", Path(e), wait_s=0.05, popen=lambda cmd, **kw: None)  # 開了卻一直沒準備好

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as d:
            code, said = quiet(L.main, ["status", "--home", d])
            self.assertEqual((code, said.strip()), (1, "沒有開著的 Blender"))
            self.assertEqual(quiet(L.main, ["clear", "--home", d])[0], 1)
            self.assertEqual(quiet(L.main, ["open", "--home", d])[0], 2)                         # 沒裝 Blender
            root = Path(d) / "live"
            t = self.serve(root, lambda job: {"ok": True, "output": "好了 " + " ".join(job["argv"])})
            code, said = quiet(L.main, ["run", "blender_views", "--home", d, "--", "--names", "a.png"])
            t.join()
            self.assertEqual((code, said.strip()), (0, "好了 --names a.png"))
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                L.main(["run", "os", "--home", d])


class Director(unittest.TestCase):
    def test_note_holds_numbers_and_logs_and_no_photos(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d)
            (w / "out" / "overlay" / "whole").mkdir(parents=True)
            rows = [{"名稱": f"v{i}", "沒過": ["外框一般差 9 像素"] * (i + 1), "圖": {"diff": f"v{i}_diff.jpg", "photo": f"v{i}_photo.jpg"}} for i in range(5)]
            (w / "out" / "overlay" / "whole" / "overlay.json").write_text(json.dumps({"每張": rows + [{"名稱": "好的", "沒過": [], "圖": {"diff": "x"}}]}), encoding="utf-8")
            for r in rows:
                (w / "out" / "overlay" / "whole" / r["圖"]["diff"]).write_bytes(b"x")
            (w / "out" / "train.log").write_text("\n".join(f"第 {i} 行" for i in range(200)), encoding="utf-8")
            state = {"done": ["補角度", "挑畫面"], "report": {"畫面": {"留下": 24}}}
            text, attach = D.note(w, ["a b.png", "--out", "w"], state, "訓練", "顯存不夠", ["補角度", "挑畫面", "訓練"], "需要的")
            self.assertEqual(text, (w / "交接單.md").read_text(encoding="utf-8"))
            self.assertIn('python run.py "a b.png" --out w', text)
            self.assertIn("| 挑畫面 | 做完 | {\"留下\": 24} |", text)
            self.assertIn("| 訓練 | 停在這裡 |", text)
            self.assertIn("第 199 行", text)
            self.assertNotIn("第 100 行", text)                                                  # 紀錄只附最後幾十行
            self.assertEqual([p.name for p in attach], ["v4_diff.jpg", "v3_diff.jpg", "v2_diff.jpg"])     # 最差的三張
            self.assertNotIn("_photo.jpg", text)
            text, attach = D.note(w, [], state, None, "", ["補角度"], "數字")
            self.assertEqual(attach, [])
            self.assertNotIn("_diff.jpg", text)
            self.assertIn("疊圖有 5 張沒過門檻", text)

    def test_finds_the_real_program_behind_the_npm_wrapper(self):
        with tempfile.TemporaryDirectory() as d:
            real = Path(d) / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
            real.parent.mkdir(parents=True)
            real.write_bytes(b"x")
            self.assertEqual(D.claude_command(lambda n: str(Path(d) / "claude.CMD")), [str(real)])
            self.assertEqual(D.claude_command(lambda n: "/usr/bin/claude"), ["/usr/bin/claude"])
            self.assertIsNone(D.claude_command(lambda n: None))

    def test_talks_to_claude_code_through_stdin_only(self):
        seen = {}

        def run(cmd, **kw):
            seen.update(cmd=cmd, **kw)
            return subprocess.CompletedProcess(cmd, 0, '警告\n{"type":"result","is_error":false,"result":"修好了","num_turns":4,"total_cost_usd":0.5,"permission_denials":[{}],"session_id":"s1"}\n', "")
        got = D.ask_claude("交接單內容：秘密的路徑", Path("."), add_dirs=[Path("圖")], model="fable", run=run, which=lambda n: "/usr/bin/claude")
        self.assertEqual(got, {"ok": True, "說了什麼": "修好了", "回合": 4, "花費_美元": 0.5, "被拒絕的動作": 1, "session": "s1"})
        self.assertNotIn("秘密的路徑", " ".join(seen["cmd"]))                                     # 要說的話不放在命令列上
        self.assertEqual((seen["input"], seen["env"][D.ENV_NESTED], seen["timeout"]), ("交接單內容：秘密的路徑", "1", 3600))
        self.assertEqual(seen["cmd"][1:8], ["-p", "--output-format", "json", "--permission-prompts", "none", "--permission-mode", "auto"])
        self.assertEqual(seen["cmd"][-4:], ["--add-dir", "圖", "--model", "fable"])
        D.ask_claude("x", Path("."), agent=False, run=run, which=lambda n: "/usr/bin/claude")
        self.assertIn("plan", seen["cmd"])                                                       # 只要文字的時候：不能動任何東西
        self.assertIn("--safe-mode", seen["cmd"])

    def test_says_plainly_when_nobody_can_help(self):
        def late(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 1)
        for run, which, said in ((None, lambda n: None, "沒有裝 Claude Code"), (late, lambda n: "claude", "還沒做完"),
                                 (lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "Not logged in"), lambda n: "claude", "沒有給結果")):
            with self.assertRaises(D.NoHelp) as e:
                D.ask_claude("x", Path("."), run=run, which=which)
            self.assertIn(said, str(e.exception))
        with tempfile.TemporaryDirectory() as d, self.assertRaises(D.NoHelp):                     # 經過批次檔的話，路徑裡不能有會被改掉的符號
            D.ask_claude("x", Path("."), add_dirs=[Path("a&b")], run=late, which=lambda n: str(Path(d) / "claude.cmd"))

    def test_repair_prompt_follows_what_may_be_seen(self):
        seen = {}

        def run(cmd, **kw):
            seen.update(cmd=cmd, **kw)
            return subprocess.CompletedProcess(cmd, 0, '{"result":"好"}', "")
        with tempfile.TemporaryDirectory() as d:
            w = Path(d)
            pic = w / "out" / "overlay" / "whole" / "v_diff.jpg"
            D.repair(w, "交接單", [pic], sees="需要的", run=run, which=lambda n: "claude")
            self.assertIn("照片、模型、算圖都不要打開；除了交接單最後列的那幾張差異圖", seen["input"])
            self.assertEqual(seen["cmd"][seen["cmd"].index("--add-dir") + 1], str(pic.parent))
            self.assertEqual((w / "交接單-回覆.md").read_text(encoding="utf-8"), "好\n")
            D.repair(w, "交接單", [], sees="數字", run=run, which=lambda n: "claude")
            self.assertNotIn("--add-dir", seen["cmd"])
            self.assertIn("門檻（overlay.GATES）不能為了過關而放寬", seen["input"])
            self.assertEqual(Path(seen["cwd"]), D.REPO)

    def test_local_model_can_only_pick_from_the_menu(self):
        self.assertEqual(D.pick("x", lambda m: '好的 {"動作": "重新去背", "原因": "外框差很多"}')["動作"], "重新去背")
        for answer in ('{"動作": "刪掉資料夾"}', "我不知道", "", '{"動作": "重跑這一步"}'):
            self.assertEqual(D.pick("x", lambda m, a=answer: a, tried=("重跑這一步",))["動作"], "等人處理", answer)

        def down(m):
            raise OSError("連不上")
        self.assertIn("問不到地端的模型", D.pick("x", down)["原因"])
        prompt = D.pick_prompt("交接單")
        self.assertEqual((prompt[1]["content"], all(k in prompt[0]["content"] for k in D.MENU)), ("交接單", True))

    def test_actions_become_the_next_command(self):
        argv = ["照片.png", "--out", "w", "--redo", "裁切", "--steps", "8000"]
        self.assertEqual(D.apply("重跑這一步", argv, "訓練", {}, 8000), ["照片.png", "--out", "w", "--steps", "8000", "--redo", "訓練"])
        self.assertEqual(D.apply("降低解析度", argv, "訓練", {"訓練": {"解析度": 2160}}, 8000)[-4:], ["--max-resolution", "1920", "--redo", "訓練"])
        self.assertIsNone(D.apply("降低解析度", argv, "訓練", {"訓練": {"解析度": 1080}}, 8000))  # 已經最低了
        self.assertEqual(D.apply("多訓練一些", argv, None, {}, 8000)[-4:], ["--steps", "12000", "--redo", "訓練"])
        self.assertEqual(D.apply("重新去背", argv, None, {}, 8000)[-2:], ["--redo", "去背"])
        self.assertIsNone(D.apply("等人處理", argv, "訓練", {}, 8000))
        self.assertIsNone(D.apply("重跑這一步", argv, None, {}, 8000))

    def test_the_quiz_scores_an_answer_sheet(self):
        key = {text: want for text, want in D.CASES}
        perfect = D.evaluate(lambda m: json.dumps({"動作": next(v for k, v in key.items() if k in m[1]["content"])}, ensure_ascii=False))
        self.assertEqual((perfect["對"], perfect["題數"]), (len(D.CASES), len(D.CASES)))
        self.assertEqual(D.evaluate(lambda m: "不知道")["對"], sum(want == "等人處理" for _, want in D.CASES))


class Page(unittest.TestCase):
    def test_page_shows_turntables_overlays_and_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d)
            out = w / "out"
            for folder in ("turn", "turn_face"):
                (out / "render" / folder).mkdir(parents=True)
                for i in range(3):
                    (out / "render" / folder / f"turn_{i:03d}.jpg").write_bytes(b"x")
            (out / "render" / "close").mkdir()
            (out / "render" / "close" / "render.png").write_bytes(b"x")
            (out / "render" / "views.json").write_text(json.dumps([{"名稱": "全身", "資料夾": "turn", "張數": 3, "模型": "整個人"}, {"名稱": "臉", "資料夾": "turn_face", "張數": 3, "模型": "整個人"},
                                                                 {"名稱": "沒算出來的", "資料夾": "gone", "張數": 3}], ensure_ascii=False), encoding="utf-8")
            (out / "overlay" / "whole").mkdir(parents=True)
            rows = [{"名稱": "anchor_0", "位移量_px": 0.2, "輪廓": {"中位數_px": 0.4}, "顏色": {"中位數_階": 1.5}, "細節": {"細節保留率": 0.91}, "沒過": [],
                     "圖": {"photo": "anchor_0_photo.jpg", "render": "anchor_0_render.jpg", "blend": "anchor_0_blend.jpg", "diff": "anchor_0_diff.jpg"}},
                    {"名稱": "<b>", "位移量_px": 3.0, "輪廓": None, "顏色": None, "細節": None, "沒過": ["位置差了 3 像素 <script>"], "圖": {"photo": "x_photo.jpg", "render": "x_render.jpg"}}]
            (out / "overlay" / "whole" / "overlay.json").write_text(json.dumps({"張數": 2, "過關": 1, "每張": rows}, ensure_ascii=False), encoding="utf-8")
            (out / "overlay" / "index.json").write_text(json.dumps([{"代號": "whole", "名稱": "整個人"}], ensure_ascii=False), encoding="utf-8")
            rep = {"設定": {"來源": "照片", "張數": 1, "身體": "全身", "高度_公尺": 1.65, "高度來源": "填的"}, "訓練": {"步數": 30000, "解析度": 2160, "點數上限": 4000000, "分鐘": 41.5, "顯存最高_MiB": 14100,
                                                                                                                                       "降級": [{"解析度": 3840, "原因": "別的程式佔著顯存"}, {"解析度": 2880, "原因": "別的程式佔著顯存"}]},
                   "疊圖": {"張數": 2, "過關": 1, "總結": {"位移_px": 0.2, "輪廓中位數_px": 0.4, "顏色中位數_階": 4.5, "細節保留率": 0.91},
                            "門檻": {"位移_px": 0.5, "輪廓中位數_px": 1.0, "顏色中位數_階": 3.0, "細節保留率_最低": 0.7}}}
            for i in range(3):
                (out / "render" / "turn_face" / "s").mkdir(exist_ok=True)
                (out / "render" / "turn_face" / "s" / f"turn_{i:03d}.jpg").write_bytes(b"x")
            page = P.build(w, rep, title="</title><script>alert(1)</script>").read_text(encoding="utf-8")
            data = json.loads(page.split('id="data">')[1].split("</script>")[0])
            self.assertEqual([(v["name"], v["dir"], len(v["files"]), v["small"]) for v in data["views"]], [("全身", "render/turn", 3, False), ("臉", "render/turn_face", 3, True)])     # 沒有圖的那一圈不列；有小張的，轉的時候用小張
            self.assertNotIn("<script>alert", page)                                              # 名稱裡的符號不會變成網頁的一部分
            self.assertNotIn("3 像素 <script>", page)
            self.assertIn("疊圖有 1 張沒過", page)
            self.assertIn("30000 步，解析度 2160，點數上限 400 萬", page)
            self.assertIn("降了 2 次才裝得下（別的程式佔著顯存）", page)                              # 看得出來是這台裝不下，還是有別的程式佔著
            self.assertIn('<div class="v bad">4.5 <small>階</small></div>', page)                # 超過門檻的數字標出來
            self.assertIn('<div class="v">91 <small>%</small></div>', page)
            self.assertIn('<div class="k">臉上的點</div><div class="v">沒有量到', page)          # 沒裝特徵點模型：寫沒有量到，不寫 0
            self.assertIn('src="render/close/render.png"', page)
            self.assertEqual(page.count("<figure "), 2)
            self.assertIn("整個人　第 1 張照片", page)                                            # 真照片寫成第幾張，不寫檔名
            self.assertIn("整個人　畫面 &lt;b&gt;", page)
            self.assertEqual(P.shot_name("anchor2_0"), "第 3 張照片")
            self.assertEqual(P.shot_name("f012"), "畫面 f012")
            self.assertIn('<details class="card"><summary>每一步的數字', page)                    # 每一步的數字預設收起來
            self.assertNotIn("http", page)
            empty = P.build(w / "空的", {}, title="x").read_text(encoding="utf-8")                # 什麼都還沒有也開得起來
            self.assertIn("還沒有轉盤圖", empty)
            self.assertIn("還沒有疊圖", empty)
            self.assertEqual(quiet(P.main, [str(w)])[0], 0)


if __name__ == "__main__":
    unittest.main()
