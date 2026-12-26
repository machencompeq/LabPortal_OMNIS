"""流程的入口（來源怎麼分）、照片路、借顯卡、開著視窗的 Blender、卡住時的交接、成果頁。工具都換成假的，不需要顯卡、不開 Blender。"""
import argparse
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
import types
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
        self.trained, self.built, self.viewed, self.leased, self.studios, self.instant = [], [], [], [], [], []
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
        for f in sorted((w / argv[argv.index("--data") + 1] / "images").glob("*.png"))[::8]:              # 跟訓練工具一樣：照檔名排，每 8 塊留 1 塊
            shutil.copyfile(f, w / "out" / "eval_3000" / f.name)
        (w / "out" / "stats.json").write_text(json.dumps({"seconds": 600.0, "vram_peak_mib": 13000, "exit": 0, "stopped": "", "last_export": 3000}), encoding="utf-8")
        return 0

    def build(self, result, out, blender, **kw):
        self.built.append((Path(out).name, kw))
        who, cam = next(b for b in result["boxes"] if b["name"] == "subject"), result["camera"]
        self.studios.append({"name": Path(out).name, "look": (cam["look_at"][2] - who["min"][2]) / who["size"][2], "frame": cam["focus_m"] * 24 / cam["lens_mm"] / who["size"][2]})

    def views(self, blender, script, argv, session=None, log=None, timeout=3600):
        argv = [str(v) for v in argv]
        out = Path(argv[argv.index("--out") + 1])
        out.mkdir(parents=True, exist_ok=True)
        if script == "blender_person":                               # 網格人：.blend、從照片的相機算的一張、兩圈轉盤
            (out / "person.blend").write_bytes(b"BLENDER")
            (out / "person.json").write_text(json.dumps({"照片": ["photo_00.png"], "每一輪差幾階": [{"臉": 5.0}, {"臉": 1.0}]}, ensure_ascii=False), encoding="utf-8")
            shutil.copyfile(Path(argv[argv.index("--mesh") + 1]) / "photos" / "photo_00.png", out / "photo_00.png")
            for ring in ("mesh", "mesh_head"):
                (out / ring).mkdir()
                for i in range(int(argv[argv.index("--turn") + 1])):
                    Image.new("RGBA", (30, 40), (200, 0, 0, 255 if ring == "mesh" else 0)).save(out / ring / f"turn_{i:03d}.png")
            return ""
        names = argv[argv.index("--names") + 1].split(",")
        for n in names:
            shutil.copyfile(out.parents[3] / "train" / "images" / n, out / (Path(n).stem + ".png"))
        self.viewed.append(names)
        self.view_args = argv
        return ""

    def go(self, *args, lease=None):
        @contextlib.contextmanager
        def lease_fn(job, need, wait, project=""):
            self.leased.append((job, need))
            yield {"ok": True} if lease is None else lease(need) if callable(lease) else lease
        @contextlib.contextmanager
        def live(a, w, rep):
            self.instant.append((w / "out" / "subject.ply").is_file())
            yield
        with mock.patch.object(U.train, "main", self.train), mock.patch.object(U.planner, "build", self.build), mock.patch.object(U.blender_live, "run_script", self.views), mock.patch.object(U, "live_files", live):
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
        for n in ("IMG_1.HEIC", "IMG_2.heif"):                                                # iPhone 和有些 Android 預設存這種
            (self.d / n).write_bytes(toy.PHONE)
            self.assertEqual(U.sources([self.d / n]), ("照片", [(self.d / n).resolve()]))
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
        self.assertEqual(self.leased[0], ("3D 人像：補角度", U.GEN_MIB[0]))                         # 補角度要先借顯卡
        self.assertEqual({k: rep["錨點"][k] for k in ("對上的畫面", "放了幾份", "拿去學的份數", "照片", "沒用上")}, {"對上的畫面": "0000.png", "放了幾份": 8, "拿去學的份數": 7, "照片": 1, "沒用上": 0})
        names = sorted(f.name for f in (w / "train" / "images").glob("*.png"))
        self.assertEqual(names, [f"{i:04d}.png" for i in range(24)] + [f"anchor_{i}.png" for i in range(8)])
        self.assertEqual(self.viewed, [["anchor_0.png"]])                                        # 疊圖只拿真照片當標準，補出來的畫面不算
        self.assertEqual((rep["疊圖"]["張數"], rep["疊圖"]["過關"]), (1, 1))
        self.assertEqual([n for n, _ in self.built], ["close", "turn", "turn_face"])             # 半身：特寫、半身一圈、臉一圈
        self.assertEqual(self.instant, [True])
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
        of = U.tiles.read(w / "tiles")
        held = sorted(of[f.name]["畫面"].split("_")[0] for f in (w / "out" / "eval_3000").glob("*.png") if C.is_anchor(of[f.name]["畫面"]))
        self.assertEqual(held, ["anchor", "anchor1"])                                            # 每張真照片剛好各留一份不學
        self.assertEqual((rep["比分"]["張數"], rep["錨點"]["拿去學的份數"], self.viewed), (5, 7, [["anchor1_0.png", "anchor_0.png"]]))

    def test_what_the_generator_could_not_draw_is_told_and_its_picture_is_shown(self):
        (self.d / "gen.py").write_text(GEN + '\nPath(a.out, "missed.json").write_text(json.dumps([{"where": "左後方 135 度", "why": "輪廓不合"}]), encoding="utf-8")\nshutil.copyfile(Path(a.photos, "p00.png"), Path(a.out, "sheet.jpg"))\n', encoding="utf-8")
        code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--body", "半身")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        rep = json.loads((w / "report.json").read_text(encoding="utf-8"))["補角度"]
        self.assertEqual((rep["沒畫成"], rep["並排"]), ([{"哪裡": "左後方 135 度", "原因": "輪廓不合"}], "gen/sheet.jpg"))
        self.assertEqual((w / "out" / "gen" / "sheet.jpg").read_bytes(), (w / "gen" / "sheet.jpg").read_bytes())
        (w / "gen" / "beauty.json").write_text(json.dumps([{"where": "頭，正面", "name": "頭+000", "挪_毫米": [.8, 2.1], "顏色_階": [6.5, 20], "照片一個像素": 3.2}]), encoding="utf-8")       # 它在照片拍得到的地方改了多少
        (w / "gen" / "beauty.jpg").write_bytes(b"jpg")
        rep = U.drawn(w)
        self.assertEqual((rep["美化量"], rep["美化並排"]), ([{"哪裡": "頭，正面", "挪_毫米": [.8, 2.1], "顏色_階": [6.5, 20.0]}], "gen/beauty.jpg"))
        shutil.rmtree(w / "gen")                                                                 # 換一次重做、生成工具什麼都沒交代：舊的圖不能留著
        self.assertEqual((U.drawn(w), (w / "out" / "gen" / "sheet.jpg").exists()), ({}, False))

    def test_filling_makes_do_with_less_memory_when_another_program_holds_the_card(self):
        """別人開著 Blender 佔著顯存：借不到 13 GB 就改借 10 GB、8 GB 省著用，不是停下來，也跟工具說只借到這麼多。連 8 GB 都沒有、或是在排隊等不到，才停。"""
        (self.d / "gen.py").write_text(GEN + '\nimport os\nPath(a.out, "lent.txt").write_text(os.environ["OMNIS_GPU_MIB"], encoding="utf-8")\n', encoding="utf-8")
        short = lambda most: lambda need: {"ok": True} if need <= most else {"ok": False, "reason": f"顯存不夠：剩 {most} MiB < 需要 {need} MiB"}          # noqa: E731
        code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--body", "半身", lease=short(8200))
        self.assertEqual(code, 0, said)
        self.assertEqual([n for j, n in self.leased if "補角度" in j], [13000, 10000, 8000])
        self.assertIn("改成省著用（8000 MiB）", said)
        self.assertEqual((self.d / "w" / "gen" / "lent.txt").read_text(encoding="utf-8"), "8000")
        for lease, tried, why in ((short(5000), 3, "剩 5000 MiB"), ({"ok": False, "reason": "等了 900 秒，前面還有人"}, 1, "前面還有人")):
            self.leased.clear()
            code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--body", "半身", "--redo", "補角度", lease=lease)
            self.assertEqual((code, len(self.leased)), (1, tried), said)
            self.assertIn(why, said)

    def test_filling_that_runs_out_of_time_gives_the_card_back_and_goes_on_from_there(self):
        """顯卡一次最多借一小時。工具說時間到了：先還，再借一次，做到一半的還在；一張都做不完才停。指名從這一步重做，就不接上次的。"""
        slow = '\nimport os, sys\nk = Path(a.out, "kept")\nk.mkdir(exist_ok=True)\nn = len(list(k.glob("*")))\nprint("第", n, "次", os.environ["OMNIS_M3D_MINUTES"])\n'
        tool, GEN = self.d / "gen.py", globals()["GEN"].replace("a.out)\n", "a.out, dirs_exist_ok=True)\n", 1)
        tool.write_text(GEN + slow + 'if n < 2:\n    (k / str(n)).write_text("x")\n    sys.exit(75)\n', encoding="utf-8")
        code, said = self.go(self.d / "正面.png", "--generator", tool, "--body", "半身", "--gen-minutes", "30")
        self.assertEqual(code, 0, said)
        self.assertEqual(sum("補角度" in j for j, _ in self.leased), 3, self.leased)
        self.assertEqual(said.count("先把顯卡還回去，再借一次接著做"), 2, said)
        self.assertIn("第 1 次 29.0", (self.d / "w" / "gen.log").read_text(encoding="utf-8"))
        self.assertFalse((self.d / "w" / "gen" / "kept").exists())                               # 做完就清掉，佔很大
        tool.write_text(GEN + slow + 'if n < 1:\n    (k / str(n)).write_text("x")\nsys.exit(75 if n else 9)\n', encoding="utf-8")
        self.leased.clear()
        code, said = self.go(self.d / "正面.png", "--generator", tool, "--body", "半身", "--redo", "補角度")
        self.assertEqual((code, len(self.leased)), (1, 1), said)                                # 沒做完就壞了：做到一半的留著
        code, said = self.go(self.d / "正面.png", "--generator", tool, "--body", "半身")
        self.assertEqual((code, len(self.leased)), (1, 3), said)                                # 從留著的接（所以是第 1 次，不是第 0 次），兩次都沒有新的東西就停
        self.assertIn("一張都來不及做完", said)
        tool.write_text(GEN + slow + 'sys.exit(0 if n == 0 else 8)\n', encoding="utf-8")
        code, said = self.go(self.d / "正面.png", "--generator", tool, "--body", "半身", "--redo", "補角度")
        self.assertEqual(code, 0, said)

    def test_the_overlay_also_measures_the_face_when_the_reading_models_are_there(self):
        """裝了看懂人的模型：照片和算圖各看一次，量五官差幾公釐、分區看顏色；看不成就照原本的量，流程照常。"""
        import numpy as np
        real, called = U.call, []

        def call(cmd, log):
            if "read_net.py" not in str(cmd[3]):
                return real(cmd, log)
            called.append([str(c) for c in cmd])
            for j in json.loads(Path(cmd[4]).read_text(encoding="utf-8")):
                p = np.ones((308, 3), np.float32)
                p[:, 0], p[:, 1] = np.linspace(20, 80, 308) + (2 if "render" in j["存"] else 0), 50
                p[[277, 286], :2] = p[[273, 282], :2] - (10, 0)
                with Image.open(j["圖"]) as im:
                    parts = np.full(im.size[::-1], 3, np.uint8)
                Path(j["存"]).parent.mkdir(parents=True, exist_ok=True)
                np.savez(j["存"], parts=parts, points=p)
        find = lambda name, home=None: "C:/m/seg/model.safetensors" if name == "read" else None            # noqa: E731
        args = self.d / "正面.png", "--generator", self.d / "gen.py", "--blender", "blender", "--body", "半身"
        with mock.patch.object(U.locate, "tool", find), mock.patch.object(U.locate, "torch_python", lambda: "py"), mock.patch.object(U, "call", call):
            code, said = self.go(*args)
        self.assertEqual(code, 0, said)
        self.assertEqual((called[0][5:], [k for k in self.leased if "五官" in k[0]]), (["--models", str(Path("C:/m"))], [("3D 人像：量五官和分區", U.READ_MIB)]))
        row = json.loads((self.d / "w" / "out" / "overlay" / "whole" / "overlay.json").read_text(encoding="utf-8"))["每張"][0]
        self.assertEqual((row["特徵點"]["中位數_px"], row["特徵點"]["中位數_公釐"], row["其他的點"]["手指"]["中位數_公釐"]), (2.0, 2.34, 2.34))        # 虹膜 10 個像素＝11.7 公釐
        self.assertEqual((list(row["分區"]), any("臉上的點一般差 2.34 公釐" in t for t in row["沒過"])), (["臉"], True))
        with mock.patch.object(U.locate, "tool", find), mock.patch.object(U.locate, "torch_python", lambda: "py"), mock.patch.object(U, "call", mock.Mock(side_effect=U.Stop("read_net 沒有跑完"))):
            code, said = self.go(*args, "--redo", "疊圖")
        self.assertEqual(code, 0, said)
        self.assertIn("五官和分區這次沒有量到：read_net 沒有跑完", said)

    def mesh(self, *args, broken=False):
        """跑一次有網格的流程：mesh.py 和 hair.py 換成假的。回傳（結束碼, 說的話, 紀錄, 叫了哪些程式）。"""
        (self.d / "gen.py").write_text(GEN + '\nPath(a.out, "model.pkl").write_bytes(b"x")\n', encoding="utf-8")
        real, called, w = U.call, [], self.d / "w"

        def call(cmd, log):
            name = Path(str(cmd[3])).name if len(cmd) > 3 else ""
            if name not in ("mesh.py", "hair.py"):
                return real(cmd, log)
            called.append([name, *(str(c) for c in cmd[4:])])
            if broken:
                raise U.Stop("mesh 沒有跑完")
            out = Path(cmd[-1])
            if name == "mesh.py":
                (out / "photos").mkdir(parents=True)
                shutil.copyfile(self.d / "正面.png", out / "photos" / "photo_00.png")
            (out / "person.npz" if name == "mesh.py" else out).write_bytes(b"12345")
        find = lambda name, home=None: "C:/m/seg/model.safetensors" if name == "read" else None            # noqa: E731
        with mock.patch.object(U.locate, "tool", find), mock.patch.object(U.locate, "torch_python", lambda: "py"), mock.patch.object(U, "call", call), mock.patch.object(U, "reading", lambda a, out, to, sets: self.asked.append(sets) or {}):
            self.asked = []
            code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--body", "半身", "--blender", "blender", "--redo", "補角度", *args)
        return code, said, json.loads((w / "report.json").read_text(encoding="utf-8")), called

    def test_the_filled_in_person_becomes_a_mesh_in_blender_and_is_measured_too(self):
        code, said, rep, called = self.mesh()
        w, gen = self.d / "w", self.d / "w" / "gen"
        self.assertEqual(code, 0, said)
        self.assertEqual(called, [["mesh.py", "--model", str(gen / "model.pkl"), "--read", str(Path("C:/m")), "--out", str(gen / "mesh")],
                                  ["hair.py", "--mesh", str(gen / "mesh" / "person.npz"), "--out", str(gen / "mesh" / "hair.npz")]])
        self.assertEqual([(j, n) for j, n in self.leased if "網格" in j], [("3D 人像：做網格", U.MESH_MIB), ("3D 人像：網格放進 Blender", U.RENDER_MIB)])
        got = rep["網格"]
        self.assertEqual((got["Blender 檔"], got["每一輪差幾階"][-1]), ("person/person.blend", {"臉": 1.0}))
        self.assertTrue((w / "out" / got["Blender 檔"]).is_file())
        views = json.loads((w / "out" / "render" / "views.json").read_text(encoding="utf-8"))
        self.assertEqual([(v["名稱"], v["張數"]) for v in views[:2]], [("網格：整個人", U.MESH_TURN), ("網格：頭", U.MESH_TURN)])      # 排在最前面
        self.assertGreater(len(views), 2)
        for ring, want in (("mesh", (200, 0, 0)), ("mesh_head", (118, 118, 120))):                                              # 透明的地方墊灰色
            files = sorted((w / "out" / "render" / ring).glob("turn_*.jpg"))
            self.assertEqual(len(files), U.MESH_TURN)
            with Image.open(files[0]) as im:
                self.assertTrue(all(abs(a - b) < 4 for a, b in zip(im.getpixel((15, 20)), want)))
        self.assertEqual([g["代號"] for g in json.loads((w / "out" / "overlay" / "index.json").read_text(encoding="utf-8"))], ["whole", "mesh"])
        self.assertEqual(rep["疊圖"]["組"]["網格"]["張數"], 1)
        self.assertEqual(self.asked, [["whole", "mesh"]])                    # 兩種都量五官

    def test_without_a_mesh_the_flow_still_goes_on_and_says_why(self):
        code, said, rep, _ = self.mesh(broken=True)
        self.assertEqual((code, rep["網格"], list(rep["疊圖"]["組"])), (0, "沒有做成：mesh 沒有跑完", ["整個人"]), said)
        code, said = self.go(self.d / "正面.png", "--generator", self.d / "gen.py", "--body", "半身", "--redo", "補角度")
        rep = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual((code, rep["網格"]), (0, "沒有做（沒有裝看懂人的模型，見 host/install.py --with-few）"), said)

    def test_a_photo_the_generator_only_used_as_a_reference_is_not_put_on_a_frame(self):
        (self.d / "gen.py").write_text(GEN + '\nPath(a.out, "anchors.json").write_text(json.dumps([{"photo": "p00.png", "frame": "0000.png"}, {"photo": "p01.png", "frame": None, "why": "姿勢不一樣"}]), encoding="utf-8")\n', encoding="utf-8")
        code, said = self.go(self.d / "正面.png", self.photo(6, "側面.png"), "--generator", self.d / "gen.py", "--body", "半身")
        self.assertEqual(code, 0, said)
        rep = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual((rep["錨點"]["照片"], rep["錨點"]["沒用上"], [r["對上的畫面"] for r in rep["錨點"]["每張"]]), (1, 1, ["0000.png"]))      # 第二張明明跟 0006 一模一樣，生成工具說只當參考就不放

    def test_the_built_in_generator_is_used_once_its_models_are_there(self):
        with self.assertRaisesRegex(U.Stop, "--with-few"):
            U.generator(mock.Mock(generator=None, home=self.d / "home"))
        have = lambda *names: mock.patch.object(U.locate, "tool", lambda name, home=None: name if name in names else None)                       # noqa: E731
        with mock.patch.object(U.locate, "torch_python", lambda: "py"):
            for names in ((), ("few",), ("matte",)):                                             # 少一樣模型就不能用
                with have(*names):
                    self.assertIsNone(U.locate.few(self.d))
            with have("few", "matte"):
                self.assertEqual(U.generator(mock.Mock(generator=None, home=self.d)), ["py", str(Path(U.__file__).with_name("few.py"))])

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
        self.assertEqual(self.instant, [True])                                                   # 即時看的小檔不用 Blender，也不用顯卡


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

    def test_how_many_steps_the_person_and_the_head_take(self):
        """點長得密的時候練得快：10,000 步皮膚的細紋理就有原圖的 84%（照片自己是 96%；2026-12-25）。2026-12-26 品質優先，最少練 30,000 步。整個人要多練幾步時，頭不用跟著加。"""
        for more, want in (((), [30000, 30000]), (("--steps", "50000"), [50000, 30000]), (("--steps", "4000"), [4000, 4000]), (("--part-steps", "16000"), [30000, 16000])):
            self.trained = []
            shutil.rmtree(self.d / "w", ignore_errors=True)
            code, said = self.run_it("--body", "半身", *more)
            self.assertEqual(code, 0, said)
            self.assertEqual([int(t[t.index("--steps") + 1]) for t in self.trained], want, more)

    def cut(self, argv, lease_fn=None):
        """假的去背：第幾次叫就加上 256 減幾的不透明度，看得出每一張是哪一次做的。"""
        self.cuts.append([str(v) for v in argv])
        code = self.cut_codes[min(len(self.cuts), len(self.cut_codes)) - 1]
        if code:
            return code
        Path(argv[1]).mkdir(parents=True, exist_ok=True)
        for f in Path(argv[0]).glob("*.png"):
            with Image.open(f) as im:
                im = im.convert("RGB")
            im.putalpha(256 - len(self.cuts))
            im.save(Path(argv[1]) / f.name)
        return 0

    def with_matte(self, *codes, more=()):
        self.cuts, self.cut_codes = [], list(codes) or [0]
        with mock.patch.object(U.matte, "main", self.cut):
            return self.run_it("--body", "半身", "--matte", "m.safetensors", *more)

    def alphas(self, folder: Path) -> set:
        got = set()
        for f in folder.glob("*.png"):
            with Image.open(f) as im:
                got.add(im.getchannel("A").getextrema() if im.mode == "RGBA" else None)
        return got

    def test_the_head_is_cut_out_again_at_full_size(self):
        """整張畫面去背時人被縮小過，髮絲只有大概。頭的那一塊裁下來之後照原本的解析度再去背一次。"""
        code, said = self.with_matte()
        w = self.d / "w"
        self.assertEqual((code, len(self.cuts)), (0, 2), said)
        self.assertEqual(self.alphas(w / "train" / "images"), {(255, 255)})
        self.assertEqual(self.alphas(w / "parts" / "head" / "train" / "images"), {(254, 254)})
        self.assertEqual(sorted(p.name for p in (w / "parts" / "head" / "train").iterdir()), ["images", "sparse"])       # 訓練資料旁邊不留別的東西
        self.assertEqual(json.loads((w / "report.json").read_text(encoding="utf-8"))["去背"], "做了")

    def test_frames_that_bring_their_own_outline_are_not_cut_out_again(self):
        """補角度的工具照 3D 算好輪廓的畫面照原樣用（只拍到腿的近照，去背會認不出人）；照片，和不是它交出來的，照舊去背。"""
        src, dst, own = (self.d / n for n in ("src", "dst", "own"))
        clear, a = Image.new("RGBA", (8, 8), (200, 10, 10, 255)), types.SimpleNamespace(matte="m", wait=1, lease_fn=None, no_gate=False)
        clear.putpixel((0, 0), (0, 0, 0, 0))
        for folder, names in ((src, ("f000.png", "anchor_0.png")), (own, ("f000.png",))):
            folder.mkdir()
            for n in names:
                clear.save(folder / n)
            Image.new("RGB", (8, 8), "red").save(folder / "photo_00.png")
        self.cuts, self.cut_codes = [], [0]
        with mock.patch.object(U.matte, "main", self.cut):
            why, said = quiet(U.cut_out, a, src, dst, 0, own)
            self.assertEqual((why, len(self.cuts), sorted(f.name for f in dst.iterdir())), ("", 1, ["anchor_0.png", "f000.png", "photo_00.png"]), said)
            self.assertEqual({f.name: Image.open(f).getchannel("A").getextrema() for f in dst.iterdir()}, {"anchor_0.png": (255, 255), "f000.png": (0, 255), "photo_00.png": (255, 255)})
            self.assertFalse((self.d / "dst_rest").exists())
            for n in ("anchor_0.png", "photo_00.png"):
                (src / n).unlink()
            self.assertEqual((quiet(U.cut_out, a, src, self.d / "only", 0, own)[0], len(self.cuts)), ("", 1))          # 每一張都帶著輪廓：不用借顯卡
        self.assertEqual([f.name for f in (self.d / "only").iterdir()], ["f000.png"])

    def test_the_head_comes_from_the_original_when_the_photos_are_bigger(self):
        """手機 2,400 萬畫素以上的照片比拿去算相機位置的畫面大：頭從原檔裁，去背也照那個大小做。"""
        def widest():
            got = []
            for f in (self.d / "w" / "parts" / "head" / "train" / "images").glob("*.png"):
                with Image.open(f) as im:
                    got.append(max(im.size))
            return max(got)
        self.run_it("--body", "半身")
        plain, asked = widest(), []

        def originals(w, src):
            asked.append((w, src))
            cam = {"model": "PINHOLE", "w": toy.W, "h": toy.H, "fx": toy.F, "fy": toy.F, "cx": toy.W / 2, "cy": toy.H / 2}
            return {f.name: {"file": f, "size": (2 * toy.W, 2 * toy.H), "cam": cam, "bend": (0.0,) * 4, "gain": (1.0,) * 3} for f in src.glob("*.png")}
        shutil.rmtree(self.d / "w")
        with mock.patch.object(U.head, "originals", originals):
            code, said = self.with_matte()
        self.assertEqual((code, asked), (0, [(self.d / "w", (self.d / "很多").resolve())]), said)
        self.assertEqual(widest(), 2 * plain)
        self.assertEqual([c[c.index("--side") + 1] if "--side" in c else None for c in self.cuts], [None, str(U.head.TOP)])
        self.assertIn("24 張直接從原檔裁", json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["分段"]["頭"]["說明"])

    def test_a_failed_second_cut_keeps_the_rough_one(self):
        code, said = self.with_matte(0, 1)
        self.assertEqual((code, len(self.cuts)), (0, 2), said)
        self.assertEqual(self.alphas(self.d / "w" / "parts" / "head" / "train" / "images"), {(255, 255)})
        self.assertIn("頭先用整張畫面去背的結果", said)

    def test_a_model_that_cannot_run_here_is_skipped_but_a_busy_card_stops(self):
        code, said = self.with_matte(5)
        self.assertEqual((code, len(self.cuts)), (0, 1), said)                                   # 少了 PyTorch：當成沒裝去背，照樣做完
        self.assertIn("沒有做", json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["去背"])
        code, said = self.with_matte(4, more=("--redo", "去背"))
        self.assertEqual(code, 1)
        self.assertIn("停在「去背」", said)

    def test_stills_get_more_samples_than_the_ring(self):
        """特寫和驗收的圖要乾淨到看得出細紋；一圈有幾十張，少取樣幾次。"""
        self.run_it("--body", "半身")
        kw = dict(self.built)
        self.assertEqual((kw["close"]["samples"], kw["turn"]["samples"], kw["turn_face"]["samples"]), (1024, 128, 128))
        self.assertEqual(self.view_args[self.view_args.index("--samples") + 1], "1024")

    def test_the_face_ring_looks_at_the_head(self):
        self.run_it("--body", "半身")
        ring = next(r for r in self.studios if r["name"] == "turn_face")
        with open(self.d / "w" / "head.json", encoding="utf-8") as f:
            h = json.load(f)
        self.assertGreater(ring["look"], 0.5)                                                    # 臉在上半身，不是照固定比例猜的
        self.assertLess(ring["frame"], 0.75)
        self.assertEqual(h["根據"], "臉")

    def test_the_face_ring_turns_around_the_head_even_when_the_world_is_crooked(self):
        """2026-12-25 整輪實跑：頭在轉盤上左右晃，轉到側面臉被切掉。Blender 擺人和這裡找頭，要用同一個外框。"""
        import crop
        import numpy as np
        rng, Q = np.random.default_rng(0), np.array([[0.36, 0.48, -0.8], [-0.8, 0.6, 0.0], [0.48, 0.64, 0.6]])
        w, move = self.d / "歪", np.array([3.0, -2.0, 5.0])
        toy.splat(w / "out" / "subject.ply", people=9000)
        lines, pts = crop.read_ply(w / "out" / "subject.ply")
        man = np.vstack([rng.uniform([-.2, -.1, 0], [.2, .1, 1.0], (len(pts) - 20, 3)), rng.uniform([-3, -3, -3], [3, 3, -2], (20, 3))])       # 20 顆飄在外面的點
        pts["x"], pts["y"], pts["z"] = (man @ Q.T + move).T
        crop.write_ply(w / "out" / "subject.ply", lines, pts)
        (w / "out" / "subject.json").write_text(json.dumps({"rotation": Q.T.tolist()}), encoding="utf-8")
        (w / "head.json").write_text(json.dumps({"中心": (Q @ [.05, -.03, .9] + move).tolist(), "方框": .18}), encoding="utf-8")
        for got, want in zip(U.face_view(w), (.9, U.FACE_FRAME * .18, .05, -.03)):
            self.assertAlmostEqual(got, want, delta=.012)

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


class Instant(unittest.TestCase):
    """算圖的時候，另外開一支程式把網頁即時看的小檔做好。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.w = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def during(self, code, then=lambda: None):
        (self.w / "live.py").write_text(code, encoding="utf-8")
        rep, a = {}, argparse.Namespace(height=1.68)
        with mock.patch.object(U, "LIVE", self.w / "live.py"):
            _, said = quiet(lambda: self.inside(a, rep, then))
        return rep["即時"], said

    def inside(self, a, rep, then):
        with U.live_files(a, self.w, rep):
            then()

    def test_it_works_while_the_pictures_are_being_made(self):
        def then():                                         # 算圖做到一半，那一支要已經在跑了
            for _ in range(200):
                if (self.w / "started").exists():
                    return (self.w / "go").touch()
                time.sleep(0.05)
            self.fail("沒有同時做")
        got, _ = self.during("import json, sys, time\nfrom pathlib import Path\nw = Path(sys.argv[1]); (w / 'started').touch()\nwhile not (w / 'go').exists(): time.sleep(.02)\nprint(json.dumps({'點': 5, '高': sys.argv[sys.argv.index('--height') + 1]}))", then)
        self.assertEqual(got, {"點": 5, "高": "1.68"})

    def test_if_it_fails_the_rest_still_counts(self):
        got, said = self.during("import sys\nprint('讀到一半'); sys.exit('ValueError: 這不是 .ply 檔')")
        self.assertEqual(got, "沒有做成：ValueError: 這不是 .ply 檔")
        self.assertIn("即時看的小檔沒有做成", said)

    def test_a_stopped_render_does_not_leave_it_running(self):
        def then():
            raise U.Stop("算圖停了")
        with self.assertRaises(U.Stop):
            self.during("import time\ntime.sleep(60)", then)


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
        self.assertEqual(D.apply("多訓練一些", argv, None, {"訓練": {"步數": 14000}}, 0)[-4:], ["--steps", "21000", "--redo", "訓練"])       # 步數是自動的：照上次真的跑了幾步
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
