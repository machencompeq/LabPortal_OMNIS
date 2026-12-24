"""照片上的特徵點和分區（face_points.py）。

偵測模型用假的頂替：照圖的左上角那個像素認是哪一張，回預先算好的點。所以這裡不需要裝 mediapipe、不需要模型檔、不需要顯卡。
真的開模型跑一張的那一項預設不跑。要跑：先 pip install mediapipe、python host/install.py fetch --with-points，再
    OMNIS_M3D_REAL_POINTS=<一張正面人像的路徑> python -m unittest discover -s tests -p test_points.py
"""
import contextlib
import io
import json
import math
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    import numpy as np
    from PIL import Image
    import camera_fit as F
    import face_points as P
    import overlay as O
except ImportError:
    np = None

NEED = "沒有 numpy、scipy 或 Pillow"
WIDE, HIGH, FOCAL = 3000, 4000, 5200           # 假相機：畫面大小和焦距（像素）
N = 478


def look(pos, target=(0, 0, 0)):
    """站在 pos、看向 target 的相機（世界的 Z 朝上）。慣例跟 camera_fit 一樣。"""
    pos = np.array(pos, float)
    f = np.array(target, float) - pos
    f /= np.linalg.norm(f)
    r = np.cross(f, [0.0, 0.0, 1.0])
    r /= np.linalg.norm(r)
    R = np.stack([r, np.cross(f, r), f])
    return {"w": WIDE, "h": HIGH, "fx": FOCAL, "fy": FOCAL, "cx": WIDE / 2, "cy": HIGH / 2, "R": R, "t": -R @ pos}


def at(yaw, up=0.0, dist=0.7):
    """相機站的位置：0 度是人的正前方（人面向 -Y），往旁邊繞 yaw 度、往上抬 up 度。"""
    a, e = math.radians(yaw), math.radians(up)
    return (dist * math.sin(a) * math.cos(e), -dist * math.cos(a) * math.cos(e), dist * math.sin(e))


def head(seed=3):
    """假的臉：478 個點，14 公分寬的橢球前半面。兩眼虹膜左右兩端的點各相距 11.7 公釐（真人的大小）。"""
    rng = np.random.default_rng(seed)
    v = rng.normal(size=(N * 4, 3))
    v /= np.linalg.norm(v, axis=1)[:, None]
    pts = v[v[:, 1] < 0.05][:N] * [0.07, 0.08, 0.10]
    for (a, b), cx in zip(P.IRIS, (-0.032, 0.032)):
        pts[a], pts[b] = [cx - 0.00585, -0.075, 0.02], [cx + 0.00585, -0.075, 0.02]
    return pts


def seen(pts, cam, turn=0.0, nod=0.0, blink=0.0, noise=0.0, seed=0) -> dict:
    """這台相機拍到的特徵點，格式跟 Detector.face() 回的一樣。z 照 MediaPipe 的定義：相對深度，單位跟 x 的像素一樣。"""
    c = pts @ np.asarray(cam["R"]).T + np.asarray(cam["t"])
    xy = F.project(pts, cam)
    if noise:
        xy = xy + np.random.default_rng(seed).normal(scale=noise, size=xy.shape)
    return {"xy": xy, "z": (c[:, 2] - c[:, 2].mean()) * cam["fx"] / c[:, 2].mean(), "width": cam["w"], "height": cam["h"],
            "blink": blink, "turn_deg": turn, "nod_deg": nod}


class Fake:
    """假的偵測器。圖左上角那個像素的紅色值是「第幾張」，照這個回預先放好的結果。"""

    def __init__(self, faces=None, hands=None, parts=None):
        self.faces, self._hands, self._parts = faces or {}, hands or {}, parts or {}
        self.paths = {"face": "假的"}
        self.asked, self.closed = [], False

    def _key(self, image) -> int:
        return int(P._pixels(image)[0, 0, 0])

    def face(self, image):
        self.asked.append(self._key(image))
        return self.faces.get(self._key(image))

    def hands(self, image):
        return self._hands.get(self._key(image), [])

    def regions(self, image):
        return self._parts.get(self._key(image), {})

    def close(self):
        self.closed = True


def picture(path: Path, key: int, size=(8, 6)) -> Path:
    """一張小圖，整張的紅色值是 key（假偵測器靠它認是哪一張）。"""
    Image.new("RGB", size, (key, 90, 60)).save(path)
    return path


def quiet(fn, *a, **k):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = fn(*a, **k)
    return got, out.getvalue()


@unittest.skipIf(np is None, NEED)
class Pure(unittest.TestCase):
    def test_turn_of_reads_left_right_and_up_down(self):
        self.assertEqual(P.turn_of(np.eye(4)), (0.0, 0.0))
        a = math.radians(30)
        yaw = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
        turn, nod = P.turn_of(yaw)
        self.assertAlmostEqual(turn, 30.0, places=6)
        self.assertAlmostEqual(nod, 0.0, places=6)
        b = math.radians(20)
        pitch = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
        turn, nod = P.turn_of(pitch)
        self.assertAlmostEqual(turn, 0.0, places=6)
        self.assertAlmostEqual(nod, 20.0, places=6)
        full = np.eye(4)
        full[:3, :3] = yaw
        full[:3, 3] = [3.0, -2.0, 40.0]                       # 位置不影響角度
        self.assertAlmostEqual(P.turn_of(full)[0], 30.0, places=6)
        odd = np.eye(3)
        odd[1, 2] = -1.0000001                                # 四捨五入超出 1 一點點也不能壞掉
        self.assertAlmostEqual(P.turn_of(odd)[1], 90.0, places=3)

    def test_iris_px_is_the_mean_of_both_eyes(self):
        xy = np.zeros((N, 2))
        xy[469], xy[471] = [100, 50], [110, 50]               # 一眼 10 個像素
        xy[474], xy[476] = [200, 50], [212, 55]               # 另一眼 13 個像素（斜的）
        self.assertAlmostEqual(P.iris_px(xy), (10 + 13) / 2, places=9)

    def test_base_marks_turns_pixels_into_metres(self):
        xy = np.zeros((N, 2))
        z = np.zeros(N)
        xy[469], xy[471], xy[474], xy[476] = [100, 50], [111.7, 50], [200, 50], [211.7, 50]      # 虹膜 11.7 像素：一個像素就是一公釐
        xy[1], z[1] = [300, 400], 25.0
        marks = P.base_marks({"xy": xy, "z": z})
        self.assertEqual(marks.shape, (N, 3))
        np.testing.assert_allclose(marks.mean(axis=0), 0, atol=1e-12)                             # 原點在這批點的中心
        np.testing.assert_allclose(marks[1] - marks[0], [0.300, 0.025, -0.400], atol=1e-9)       # 往右 +X、越遠 +Y、畫面往下是 -Z
        np.testing.assert_allclose(marks[471] - marks[469], [0.0117, 0, 0], atol=1e-12)

    def test_base_marks_needs_a_visible_iris(self):
        with self.assertRaises(ValueError) as e:
            P.base_marks({"xy": np.zeros((N, 2)), "z": np.zeros(N)})
        self.assertIn("虹膜", str(e.exception))

    def test_base_marks_gets_the_real_face_back_from_a_front_photo(self):
        truth = head()
        off = {}
        for dist in (0.7, 1.5, 3.0):
            marks = P.base_marks(seen(truth, look(at(0, dist=dist))))
            eyes = np.linalg.norm((marks[469] + marks[471]) / 2 - (marks[474] + marks[476]) / 2) * 1000
            self.assertAlmostEqual(eyes, 64.0, delta=0.05)    # 尺是虹膜，所以眼睛那個深度的大小是準的：兩眼相距 64 公釐
            s, R, t = F.align(marks, truth)
            self.assertGreater(R[0, 0], 0.9999)               # 方向沒有被轉掉
            self.assertGreater(R[2, 2], 0.9999)
            off[dist] = (abs(s - 1.0), float(np.median(np.linalg.norm(s * marks @ R.T + t - truth, axis=1))) * 1000)
        # 一張照片的極限：比眼睛遠的部位在照片上比較小，整張臉會被算小一點。站越遠拍越準。
        self.assertLess(off[0.7][0], 0.09)                    # 70 公分拍：整體小 7% 左右
        self.assertLess(off[1.5][0], 0.04)
        self.assertLess(off[3.0][0], 0.02)                    # 3 公尺拍：不到 2%
        self.assertGreater(off[0.7][0], off[1.5][0])
        self.assertGreater(off[1.5][0], off[3.0][0])
        self.assertLess(off[0.7][1], 2.5)                     # 大小對齊之後，形狀差的中位數（公釐）；這個差要靠其他角度的照片修
        self.assertLess(off[3.0][1], 0.6)

    def test_pixels_accepts_every_kind_of_picture(self):
        solid = np.zeros((2, 3, 4), np.uint8)
        solid[...] = (200, 100, 50, 255)
        np.testing.assert_array_equal(P._pixels(solid), np.full((2, 3, 3), (200, 100, 50), np.uint8))
        clear = np.zeros((2, 3, 4), np.uint8)                 # 全透明：墊成中灰，不是黑
        np.testing.assert_array_equal(P._pixels(clear), np.full((2, 3, 3), 128, np.uint8))
        half = np.zeros((1, 1, 4), np.uint8)
        half[...] = (255, 0, 0, 128)
        got = P._pixels(half)[0, 0]
        self.assertTrue(190 <= got[0] <= 193 and 62 <= got[1] <= 65, got)
        floats = np.full((2, 2, 3), 0.5, np.float32)
        self.assertEqual(P._pixels(floats).dtype, np.uint8)
        self.assertEqual(int(P._pixels(floats)[0, 0, 0]), 128)
        self.assertEqual(int(P._pixels(np.full((2, 2, 3), 1.7, np.float32))[0, 0, 0]), 255)      # 超出範圍的夾住
        grey = np.full((2, 2), 77, np.uint8)
        np.testing.assert_array_equal(P._pixels(grey), np.full((2, 2, 3), 77, np.uint8))
        self.assertTrue(P._pixels(solid).flags["C_CONTIGUOUS"])

    def test_pixels_reads_files_and_turns_phone_photos_upright(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "直拍.jpg"
            im = Image.new("RGB", (40, 20), (10, 200, 30))
            exif = im.getexif()
            exif[0x0112] = 6                                  # 手機直拍：存的是橫的，加一個「要轉 90 度」的記號
            im.save(f, exif=exif)
            self.assertEqual(P._pixels(f).shape, (40, 20, 3))
            self.assertEqual(P._pixels(str(f)).shape, (40, 20, 3))

    def test_most_frontal_prefers_open_eyes(self):
        rows = [{"photo": "側", "blink": 0.0, "turn_deg": 40.0, "nod_deg": 0.0},
                {"photo": "正但閉眼", "blink": 0.9, "turn_deg": 0.0, "nod_deg": 0.0},
                {"photo": "正", "blink": 0.1, "turn_deg": -3.0, "nod_deg": 2.0},
                {"photo": "抬頭", "blink": 0.0, "turn_deg": 1.0, "nod_deg": 20.0}]
        self.assertEqual(P.most_frontal(rows)["photo"], "正")
        self.assertEqual(P.most_frontal([rows[1]])["photo"], "正但閉眼")      # 只有閉眼的也要回一張
        self.assertIsNone(P.most_frontal([]))

    def test_gather_takes_pictures_only(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "組").mkdir()
            for n in ("b.png", "a.JPG", "說明.txt", "c.webp"):
                (d / "組" / n).write_bytes(b"x")
            (d / "單張.jpeg").write_bytes(b"x")
            (d / "筆記.md").write_bytes(b"x")
            got = P.gather([d / "組", d / "單張.jpeg", d / "筆記.md", d / "不存在.png"])
            self.assertEqual([f.name for f in got], ["a.JPG", "b.png", "c.webp", "單張.jpeg"])

    def test_models_lists_only_what_is_installed(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "face.task").write_bytes(b"x")
            (d / "installed.json").write_text(json.dumps({
                "mp-face": {"路徑": str(d / "face.task")}, "mp-hand": {"路徑": str(d / "不見了.task")}, "blender": {"路徑": str(d / "face.task")}}), encoding="utf-8")
            self.assertEqual(P.models(d), {"face": str(d / "face.task")})
            self.assertEqual(P.models(d / "空的"), {})


@unittest.skipIf(np is None, NEED)
class Extra(unittest.TestCase):
    """給疊圖驗收用的那一段：照片和算圖各抓一次點。"""

    def setUp(self):
        self.truth = head()
        self.cam = look(at(0))
        self.photo, self.render = np.zeros((6, 8, 3), np.uint8), np.zeros((6, 8, 3), np.uint8)
        self.photo[..., 0], self.render[..., 0] = 1, 2

    def test_gives_points_scale_and_regions(self):
        a, b = seen(self.truth, self.cam), seen(self.truth, self.cam, noise=0.8, seed=4)
        part = {"臉": np.ones((6, 8), bool), "頭髮": np.zeros((6, 8), bool)}
        det = Fake({1: a, 2: b}, parts={1: part})
        more = P.overlay_extra(detector=det)("p00", self.photo, self.render)
        self.assertEqual(sorted(more), ["pa", "pb", "regions", "unit_px"])
        np.testing.assert_array_equal(more["pa"], a["xy"])
        np.testing.assert_array_equal(more["pb"], b["xy"])
        self.assertAlmostEqual(more["unit_px"], P.iris_px(a["xy"]), places=9)     # 尺是照片上的虹膜，不是算圖的
        self.assertAlmostEqual(more["unit_px"], 0.0117 * FOCAL / 0.625, delta=1.0)
        self.assertIs(more["regions"], part)
        self.assertEqual(det.asked, [1, 2])

    def test_no_face_on_one_side_still_gives_regions(self):
        part = {"臉": np.ones((6, 8), bool)}
        for faces, who in (({2: seen(self.truth, self.cam)}, "照片"), ({1: seen(self.truth, self.cam)}, "算圖")):
            more, said = quiet(P.overlay_extra(detector=Fake(faces, parts={1: part})), "正面", self.photo, self.render)
            self.assertEqual(list(more), ["regions"])
            self.assertIn(f"「正面」的{who}上找不到臉", said)

    def test_nothing_found_gives_none(self):
        more, said = quiet(P.overlay_extra(detector=Fake()), "正面", self.photo, self.render)
        self.assertIsNone(more)
        self.assertIn("找不到臉", said)

    def test_without_the_library_or_the_model_there_is_no_extra(self):
        with mock.patch.dict(sys.modules, {"mediapipe": None}):                   # 沒裝 mediapipe
            self.assertIsNone(P.overlay_extra())
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(sys.modules, {"mediapipe": types.ModuleType("mediapipe")}):
            self.assertIsNone(P.overlay_extra(d))                                 # 裝了函式庫、沒抓模型
            (Path(d) / "face.task").write_bytes(b"x")
            (Path(d) / "installed.json").write_text(json.dumps({"mp-face": {"路徑": str(Path(d) / "face.task")}}), encoding="utf-8")
            self.assertTrue(callable(P.overlay_extra(d)))                         # 兩樣都有才給（模型用到才載，這裡不會真的開）

    def test_overlay_run_reports_millimetres(self):
        """整段接起來：overlay.run() 拿這裡給的點，誤差換成公釐、用公釐的門檻判定。"""
        a = seen(self.truth, self.cam)
        wide = P.iris_px(a["xy"])
        moved = dict(a, xy=a["xy"] + [wide * 0.5, 0.0])                           # 算圖上每一點都偏了半個虹膜：5.85 公釐
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for sub, key in (("photo", 1), ("render", 2)):
                (d / sub).mkdir()
                im = np.zeros((60, 80, 4), np.uint8)
                im[10:50, 20:60] = (key, 120, 90, 255)
                im[0, 0] = (key, 0, 0, 255)
                Image.fromarray(im).save(d / sub / "p00.png")
            result, _ = quiet(O.run, d / "photo", d / "render", d / "out", extra=P.overlay_extra(detector=Fake({1: a, 2: moved})))
            row = result["每張"][0]
            self.assertEqual(row["特徵點"]["點數"], N)
            self.assertAlmostEqual(row["特徵點"]["虹膜_px"], wide, delta=0.01)
            self.assertAlmostEqual(row["特徵點"]["中位數_公釐"], 5.85, delta=0.02)
            self.assertAlmostEqual(row["特徵點"]["中位數_px"], wide * 0.5, delta=0.01)
            self.assertTrue(any("臉上的點一般差" in s and "公釐" in s for s in row["沒過"]), row["沒過"])
            self.assertAlmostEqual(result["總結"]["特徵點中位數_公釐"], 5.85, delta=0.02)
            same, _ = quiet(O.run, d / "photo", d / "render", d / "out2", extra=P.overlay_extra(detector=Fake({1: a, 2: a})))
            self.assertEqual(same["每張"][0]["特徵點"]["中位數_公釐"], 0.0)
            self.assertFalse([s for s in same["每張"][0]["沒過"] if "臉上的點" in s])

    def test_a_broken_detector_does_not_lose_the_picture(self):
        class Broken(Fake):
            def face(self, image):
                raise RuntimeError("模型壞了")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for sub in ("photo", "render"):
                (d / sub).mkdir()
                Image.new("RGBA", (40, 30), (90, 120, 90, 255)).save(d / sub / "p00.png")
            result, said = quiet(O.run, d / "photo", d / "render", d / "out", extra=P.overlay_extra(detector=Broken()))
            self.assertEqual(result["張數"], 1)
            self.assertNotIn("特徵點", [k for k, v in result["每張"][0].items() if v])
            self.assertIn("沒有量到", said)


@unittest.skipIf(np is None, NEED)
class Command(unittest.TestCase):
    """python face_points.py：寫出 camera_fit.py 直接吃的檔案。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = Path(self._tmp.name)
        (self.d / "照片").mkdir()
        self.truth = head()
        self.shots = {"正面.png": (1, 0, 0.0), "左.png": (2, -35, 0.0), "右.png": (3, 35, 0.0), "上.png": (4, 0, 0.0)}
        self.faces = {}
        for name, (key, yaw, blink) in self.shots.items():
            picture(self.d / "照片" / name, key)
            up = 25 if name == "上.png" else 0
            self.faces[key] = seen(self.truth, look(at(yaw, up)), turn=float(yaw), nod=float(up), blink=blink, noise=0.3, seed=key)

    def tearDown(self):
        self._tmp.cleanup()

    def go(self, *argv, det=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = P.main([*map(str, argv)], detector=det if det is not None else Fake(self.faces))
        return code, out.getvalue()

    def test_writes_one_file_per_photo(self):
        hand = {"side": "右", "points": np.arange(42, dtype=float).reshape(21, 2) + 0.123456}
        det = Fake(self.faces, hands={1: [hand]})
        code, said = self.go(self.d / "照片", "--out", self.d / "out", det=det)
        self.assertEqual(code, 0, said)
        self.assertEqual(sorted(f.name for f in (self.d / "out").iterdir()), ["points"])          # 沒加 --base 就不寫底模的點
        self.assertEqual(sorted(f.name for f in (self.d / "out" / "points").iterdir()), ["上.json", "右.json", "左.json", "正面.json"])
        row = json.loads((self.d / "out" / "points" / "正面.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(row), ["blink", "face", "hands", "height", "iris_px", "nod_deg", "photo", "turn_deg", "width"])
        self.assertEqual((row["photo"], row["width"], row["height"]), ("正面.png", WIDE, HIGH))
        self.assertEqual(np.array(row["face"]).shape, (N, 3))
        np.testing.assert_allclose(np.array(row["face"])[:, :2], self.faces[1]["xy"], atol=0.0006)   # 存到小數三位
        self.assertAlmostEqual(row["iris_px"], P.iris_px(self.faces[1]["xy"]), delta=0.006)
        self.assertEqual(row["hands"][0]["side"], "右")
        self.assertEqual(np.array(row["hands"][0]["points"]).shape, (21, 2))
        self.assertEqual(json.loads((self.d / "out" / "points" / "左.json").read_text(encoding="utf-8"))["hands"], [])
        self.assertIn("4 張有抓到臉", said)
        self.assertIn("✓ 左.png：臉往左轉 35 度", said)
        self.assertIn("✓ 右.png：臉往右轉 35 度", said)
        self.assertFalse(det.closed)                                                               # 別人給的偵測器不替他關

    def test_base_comes_from_the_most_frontal_open_eyed_photo(self):
        self.faces[1]["blink"] = 0.9                                                               # 正面那張閉眼 → 改用「上」那張（轉 0 度、抬 25 度）
        code, said = self.go(self.d / "照片", "--out", self.d / "out", "--base")
        self.assertEqual(code, 0, said)
        base = json.loads((self.d / "out" / "base_marks.json").read_text(encoding="utf-8"))
        self.assertEqual(base["來源"], "上.png")
        self.assertEqual(np.array(base["marks"]).shape, (N, 3))
        self.assertIn("眼睛是閉的", said)
        self.assertIn("底模特徵點取自最正面的 上.png", said)

    def test_output_feeds_camera_fit(self):
        """整段接起來：這裡寫出來的檔，camera_fit.py 不用改任何東西就能解出相機和臉的形狀。"""
        code, said = self.go(self.d / "照片", "--out", self.d / "out", "--base")
        self.assertEqual(code, 0, said)
        self.assertEqual(json.loads((self.d / "out" / "base_marks.json").read_text(encoding="utf-8"))["來源"], "正面.png")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = F.main(["--base", str(self.d / "out" / "base_marks.json"), "--points", str(self.d / "out" / "points"), "--out", str(self.d / "out" / "fit")])
        self.assertEqual(code, 0, out.getvalue())
        got = F.load(self.d / "out" / "fit")
        self.assertEqual(sorted(got["cameras"]), sorted(self.shots))
        for name, r in got["report"]["照片"].items():
            self.assertLess(r["中位數_px"], 1.0, name)
        s, R, t = F.align(got["points"], self.truth)
        gap = np.linalg.norm(s * got["points"] @ R.T + t - self.truth, axis=1) * 1000
        self.assertLess(float(np.median(gap)), 0.5)                                                # 四張照片解出來的臉，跟本人差不到半公釐

    def test_photos_without_a_face_are_listed(self):
        picture(self.d / "照片" / "背影.png", 9)
        code, said = self.go(self.d / "照片", "--out", self.d / "out")
        self.assertEqual(code, 0)
        self.assertIn("✗ 背影.png：找不到臉", said)
        self.assertIn("4 張有抓到臉，1 張沒有", said)
        self.assertFalse((self.d / "out" / "points" / "背影.json").exists())

    def test_exit_codes(self):
        (self.d / "空的").mkdir()
        code, said = self.go(self.d / "空的", "--out", self.d / "out")
        self.assertEqual(code, 2)
        self.assertIn("沒有圖片", said)
        code, said = self.go(self.d / "照片", "--out", self.d / "out2", det=Fake())                # 每一張都找不到臉
        self.assertEqual(code, 1)
        self.assertIn("0 張有抓到臉，4 張沒有", said)
        tiny = {k: dict(v, xy=np.zeros((N, 2))) for k, v in self.faces.items()}                     # 虹膜量不出大小
        code, said = self.go(self.d / "照片", "--out", self.d / "out3", "--base", det=Fake(tiny))
        self.assertEqual(code, 1)
        self.assertIn("底模特徵點沒有寫出來", said)
        self.assertFalse((self.d / "out3" / "base_marks.json").exists())

    def test_says_what_to_install(self):
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"mediapipe": None}), contextlib.redirect_stdout(out):
            code = P.main([str(self.d / "照片"), "--out", str(self.d / "out")])
        self.assertEqual(code, 2)
        self.assertIn("pip install mediapipe", out.getvalue())
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"mediapipe": types.ModuleType("mediapipe")}), contextlib.redirect_stdout(out):
            code = P.main([str(self.d / "照片"), "--out", str(self.d / "out"), "--home", str(self.d / "沒裝過")])
        self.assertEqual(code, 2)
        self.assertIn("install.py fetch --with-points", out.getvalue())
        self.assertFalse((self.d / "out").exists())                                                # 不能跑就不留空資料夾


@unittest.skipIf(np is None, NEED)
class Loading(unittest.TestCase):
    """Detector 自己：模型用到才載、沒裝的那一種安靜地回空的。"""

    def test_missing_models_give_empty_answers_without_loading_anything(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(sys.modules, {"mediapipe": None}):   # 就算沒有 mediapipe 也不能出錯
            det = P.Detector(d)
            px = np.zeros((4, 4, 3), np.uint8)
            self.assertEqual(det.paths, {})
            self.assertIsNone(det.face(px))
            self.assertEqual(det.hands(px), [])
            self.assertIsNone(det.body(px))
            self.assertEqual(det.regions(px), {})
            det.close()

    def test_hush_gives_the_error_output_back(self):
        fd = sys.__stderr__.fileno() if getattr(sys, "__stderr__", None) else None
        if fd is None:
            self.skipTest("這個環境沒有錯誤輸出")
        before = os.fstat(fd)
        with P._hush():
            pass
        with self.assertRaises(KeyError), P._hush():                                              # 中間出錯也要還回去
            raise KeyError("x")
        after = os.fstat(fd)
        self.assertEqual((before.st_dev, before.st_ino, before.st_mode), (after.st_dev, after.st_ino, after.st_mode))


REAL = os.environ.get("OMNIS_M3D_REAL_POINTS")


@unittest.skipUnless(REAL and np is not None, "要真的開模型才跑：設 OMNIS_M3D_REAL_POINTS=<一張正面人像>")
class RealModel(unittest.TestCase):
    def test_a_real_portrait(self):
        det = P.Detector()
        self.assertIn("face", det.paths, "臉部模型還沒裝：python host/install.py fetch --with-points")
        try:
            f = det.face(REAL)
            self.assertIsNotNone(f, "這張照片上找不到臉")
            self.assertEqual(f["xy"].shape, (N, 2))
            self.assertGreater(P.iris_px(f["xy"]), 2.0)
            again = det.face(REAL)
            np.testing.assert_array_equal(f["xy"], again["xy"])                                   # 同一張跑兩次要一模一樣
            self.assertLess(float(np.ptp(P.base_marks(f)[:, 0])) * 1000, 260)                      # 臉寬是合理的大小（公釐）
            self.assertGreater(float(np.ptp(P.base_marks(f)[:, 0])) * 1000, 90)
        finally:
            det.close()


if __name__ == "__main__":
    unittest.main()
