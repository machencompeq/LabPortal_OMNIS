"""分段、讀寫稀疏點。全部用算出來的假資料，不需要照片、顯卡、COLMAP 或 Blender。"""
import contextlib
import io
import json
import math
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import numpy as np
    import colmap_io as C
    import parts as P
    import toy
except ImportError:
    np = None

TALL = 1.7                                                                              # 假人的身高
if np is not None:
    TILT = np.array([[0.36, 0.48, -0.8], [-0.8, 0.6, 0.0], [0.48, 0.64, 0.6]])          # 一個歪掉的世界
    SHIFT = np.array([3.0, -2.0, 5.0])                                                  # 人也不在原點：這裡是腳底
    UP = TILT @ [0.0, 0.0, 1.0]
    CAM = {1: {"model": "PINHOLE", "w": toy.W, "h": toy.H, "fx": toy.F, "fy": toy.F, "cx": toy.W / 2, "cy": toy.H / 2}}
    AXIS = {"base": SHIFT, "up": UP, "height": TALL, "根據": "稀疏點", "front": TILT @ [1.0, 0.0, 0.0]}     # 正確答案


def quiet(fn, *args, **kw):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        return fn(*args, **kw), out.getvalue()


def place(p):
    """人的座標（x、y 是水平，z 從腳底往上）搬到歪掉的世界裡。"""
    return np.asarray(p, float) @ TILT.T + SHIFT


def circle(tag, n=24, dist=0.6, at=0.5, lift=0.0, sweep=360.0):
    """繞著人拍一圈：看著身高比例 at 的地方、離那裡 dist、相機比那裡高 lift 度。"""
    out = []
    for i in range(n):
        a, el = math.radians(sweep * i / n), math.radians(lift)
        target = np.array([0.0, 0.0, at * TALL])
        pos = target + dist * np.array([math.cos(el) * math.cos(a), math.cos(el) * math.sin(a), math.sin(el)])
        q, t = toy.camera_at(place(pos), target=place(target), up=UP)
        out.append({"id": 0, "q": q, "t": t, "camera_id": 1, "name": f"{tag}_{i:03d}.png"})
    return out


def numbered(views):
    """照檔名排好、編上號，跟 colmap_io.read_images 讀出來的一樣。"""
    views = sorted(views, key=lambda v: v["name"])
    for i, v in enumerate(views, 1):
        v["id"] = i
    return views


def capture():
    """三圈遠景（看得到全身），加上對著頭、胸肩、大腿各繞一圈的近拍。"""
    far = circle("far_a", dist=3.0) + circle("far_b", dist=3.0, lift=20) + circle("far_c", dist=3.0, lift=-15)
    return numbered(far + circle("head", at=0.93) + circle("chest", at=0.77) + circle("thigh", at=0.39))


def names(views, tag):
    return [v["name"] for v in views if v["name"].startswith(tag)]


def cloud(seed=0):
    """假的稀疏點：一根直立的「人」（半徑小、高 TALL，前 3000 個），加上地板和很遠的牆。"""
    rng = np.random.default_rng(seed)
    a, r = rng.uniform(0, 2 * math.pi, 3000), rng.uniform(0.05, 0.18, 3000)
    body = np.column_stack([r * np.cos(a), r * np.sin(a), rng.uniform(0, TALL, 3000)])
    floor = np.column_stack([rng.uniform(-4, 4, 1500), rng.uniform(-4, 4, 1500), np.zeros(1500)])
    wall = np.column_stack([rng.uniform(-6, 6, 1500), np.full(1500, 6.0), rng.uniform(-0.5, 3.0, 1500)])
    return place(np.vstack([body, floor, wall]))


def points_bin(path, xyz, rgb, seen):
    """照 COLMAP 4.2.1 的二進位格式寫稀疏點。seen[i] 是第 i 個點被幾張畫面看到（後面要接那麼多筆紀錄）。"""
    rows = [struct.pack("<Q", len(xyz))]
    for i, (p, c, k) in enumerate(zip(np.asarray(xyz).tolist(), np.asarray(rgb).tolist(), seen)):
        rows.append(struct.pack("<Q3d3BdQ", 1000 + i, *p, *c, 0.5, k) + b"".join(struct.pack("<II", 7 + j, 100 + j) for j in range(k)))
    path.write_bytes(b"".join(rows))


def workspace(d, views, xyz=None, binary=False, shots=()):
    """假的工作資料夾：train/sparse/0/ 和 train/images/。shots 是要放圖檔的那幾張（內容就是檔名，不是真的圖）。"""
    sparse, pics = d / "train" / "sparse" / "0", d / "train" / "images"
    if binary:
        toy.write_binary(sparse, views, lens=False)
        if xyz is not None:
            points_bin(sparse / "points3D.bin", xyz, np.full((len(xyz), 3), 90, np.uint8), [i % 3 for i in range(len(xyz))])
    else:
        C.write_text(sparse, CAM, views, xyz)
    pics.mkdir(parents=True)
    for name in shots:
        (pics / name).write_bytes(name.encode())
    return sparse, pics


def angle(a, b):
    return math.degrees(math.acos(float(np.clip(np.dot(a, b) / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))))


@unittest.skipUnless(np is not None, "沒有 numpy")
class Points(unittest.TestCase):
    def test_reads_text_and_binary(self):
        xyz = np.array([[1.67241, 0.292931, 0.609726], [-2.5, 1e-9, 3.0], [0.1, 0.2, 0.3]])
        rgb = np.array([[115, 121, 122], [0, 255, 7], [1, 2, 3]], np.uint8)
        tail = ["1.33927 16 6542 15 7345 6 6714", "0.5", "0.612829 118 4140"]            # 誤差，後面接著哪幾張畫面看到它
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "t").mkdir()
            (d / "b").mkdir()
            rows = [f"{63390 + i} {p[0]!r} {p[1]!r} {p[2]!r} {c[0]} {c[1]} {c[2]} {e}" for i, (p, c, e) in enumerate(zip(xyz.tolist(), rgb.tolist(), tail))]
            (d / "t" / "points3D.txt").write_text("# 3D point list with one line of data per point:\n# Number of points: 3\n" + "\n".join(rows) + "\n", encoding="utf-8")
            points_bin(d / "b" / "points3D.bin", xyz, rgb, seen=[2, 0, 5])               # 每個點後面接的紀錄長度不一樣
            for kind in ("t", "b"):
                got = C.read_points(d / kind)
                np.testing.assert_array_equal(got[0], xyz, kind)
                np.testing.assert_array_equal(got[1], rgb, kind)
                self.assertEqual((got[0].dtype, got[1].dtype), (np.float64, np.uint8), kind)

    def test_no_points_gives_two_empty_arrays(self):
        with tempfile.TemporaryDirectory() as d:
            xyz, rgb = C.read_points(Path(d))                                            # 兩種檔都沒有
            self.assertEqual((xyz.shape, rgb.shape, xyz.dtype, rgb.dtype), ((0, 3), (0, 3), np.float64, np.uint8))
            toy.write_text(Path(d), toy.ring(4, elevations=(0,)))                        # 有檔，但裡面只有說明
            xyz, rgb = C.read_points(Path(d))
            self.assertEqual((xyz.shape, rgb.shape), ((0, 3), (0, 3)))

    def test_write_then_read_gives_the_same(self):
        views = capture()[:30]
        views[3]["camera_id"] = 5
        cams = {1: CAM[1], 5: {"model": "PINHOLE", "w": 960, "h": 720, "fx": 900.5, "fy": 901.25, "cx": 480.0, "cy": 360.0}}
        xyz, rgb = cloud()[:200], np.random.default_rng(1).integers(0, 256, (200, 3)).astype(np.uint8)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d) / "sparse" / "0"                                                 # 資料夾還不存在也要能寫
            C.write_text(d, cams, views, xyz, rgb)
            self.assertEqual(sorted(p.name for p in d.iterdir()), ["cameras.txt", "images.txt", "points3D.txt"])
            self.assertEqual(C.read_cameras(d), cams)
            back = C.read_images(d)
            self.assertEqual([(v["id"], v["camera_id"], v["name"]) for v in back], [(v["id"], v["camera_id"], v["name"]) for v in views])
            for a, b in zip(back, views):                                                # 數字一個位元都不能差
                self.assertEqual((a["q"], a["t"]), (tuple(float(x) for x in b["q"]), tuple(float(x) for x in b["t"])))
            got = C.read_points(d)
            np.testing.assert_array_equal(got[0], xyz)
            np.testing.assert_array_equal(got[1], rgb)
            self.assertEqual(b"\r" in (d / "images.txt").read_bytes(), False)            # 在 Windows 寫也不帶 CR

    def test_old_binary_files_are_removed(self):
        ring = toy.ring(6, elevations=(0,))
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            toy.write_binary(d, ring, lens=False)
            points_bin(d / "points3D.bin", np.ones((4, 3)), np.full((4, 3), 9, np.uint8), [1, 1, 1, 1])
            cams, views = C.read_cameras(d), C.read_images(d)
            self.assertEqual(len(C.read_points(d)[0]), 4)
            C.write_text(d, cams, views[:2], np.zeros((1, 3)))
            self.assertEqual(sorted(p.name for p in d.iterdir()), ["cameras.txt", "images.txt", "points3D.txt"])
            self.assertEqual([v["name"] for v in C.read_images(d)], [v["name"] for v in ring[:2]])       # 讀到的是新寫的，不是舊的
            self.assertEqual(C.read_cameras(d), cams)
            xyz, rgb = C.read_points(d)
            np.testing.assert_array_equal(xyz, np.zeros((1, 3)))
            np.testing.assert_array_equal(rgb, [[128, 128, 128]])                        # 不給顏色就是灰色

    def test_every_camera_model_survives(self):
        cams = {}
        for i, (name, _) in sorted(C.MODELS.items()):
            f = 500.0 + i
            cams[i + 1] = {"model": name, "w": 640 + i, "h": 480 + i, "fx": f, "fy": f if name in C.ONE_FOCAL else f + 0.5, "cx": 320.25, "cy": 240.75}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            C.write_text(d, cams, toy.ring(3, elevations=(0,)))
            self.assertEqual(C.read_cameras(d), cams)
            rows = [s.split() for s in (d / "cameras.txt").read_text(encoding="utf-8").splitlines() if not s.startswith("#")]
            self.assertEqual({r[1]: len(r) - 4 for r in rows}, dict(C.MODELS.values()))  # 參數個數要跟 COLMAP 規定的一樣，不然它不收
            self.assertEqual(C.read_points(d)[0].shape, (0, 3))                          # 不給點就寫一份沒有點的

    def test_camera_with_lens_distortion(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            toy.write_binary(d / "b", toy.ring(4, elevations=(0,)))                      # SIMPLE_RADIAL：一個焦距、一個鏡頭變形參數
            cams, views = C.read_cameras(d / "b"), C.read_images(d / "b")
            self.assertEqual(cams[1]["model"], "SIMPLE_RADIAL")
            C.write_text(d / "t", cams, views)
            self.assertEqual(C.read_cameras(d / "t"), cams)
            self.assertEqual(C.read_images(d / "t"), views)
            row = [s for s in (d / "t" / "cameras.txt").read_text(encoding="utf-8").splitlines() if not s.startswith("#")][0].split()
            self.assertEqual(row[4:], ["300.0", "160.0", "120.0", "0.0"])                # 變形參數讀的時候就沒留，寫出去是 0

    def test_refuses_what_it_cannot_write(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            with self.assertRaises(ValueError):
                C.write_text(d / "a", {1: dict(CAM[1], model="NO_SUCH_MODEL")}, [])
            with self.assertRaises(ValueError):
                C.write_text(d / "b", CAM, [], np.zeros((3, 3)), np.zeros((2, 3), np.uint8))
            self.assertFalse((d / "a").exists() or (d / "b").exists())                   # 寫不出來就什麼都不留


@unittest.skipUnless(np is not None, "沒有 numpy")
class Axis(unittest.TestCase):
    def test_finds_the_standing_line_from_points(self):
        axis = P.body_axis(capture(), CAM, cloud())
        self.assertEqual(axis["根據"], "稀疏點")
        self.assertLess(angle(axis["up"], UP), 3)
        self.assertLess(abs(axis["height"] - TALL) / TALL, 0.05)
        self.assertLess(float(np.linalg.norm(axis["base"] - SHIFT)), 0.05 * TALL)        # 腳底的位置
        np.testing.assert_allclose(axis["front"], AXIS["front"], atol=1e-6)              # 第一張畫面那一邊

    def test_far_walls_and_floor_do_not_stretch_it(self):
        rng = np.random.default_rng(5)
        lamp = place(np.column_stack([rng.uniform(3, 5, (500, 2)), rng.uniform(4, 6, 500)]))    # 離人很遠、很高的東西
        axis = P.body_axis(capture(), CAM, np.vstack([cloud(), lamp]))
        self.assertLess(abs(axis["height"] - TALL) / TALL, 0.05)

    def test_without_points_it_goes_by_where_the_cameras_look(self):
        for xyz in (None, np.zeros((0, 3)), cloud()[:3000:100]):                         # 沒給、空的、人身上的點不到 50 個
            axis = P.body_axis(capture(), CAM, xyz)
            self.assertEqual(axis["根據"], "相機")
            self.assertLess(angle(axis["up"], UP), 3)
            foot = axis["base"] - SHIFT
            self.assertAlmostEqual(axis["height"], (0.93 - 0.39) * 1.2 * TALL, delta=0.02)        # 相機對著 0.39 到 0.93，上下各多算一成
            self.assertAlmostEqual(float(foot @ UP), (0.39 - 0.054) * TALL, delta=0.02)
            self.assertLess(float(np.linalg.norm(foot - (foot @ UP) * UP)), 0.02)                 # 還是在人站的那條線上

    def test_points_all_at_one_height_do_not_count(self):
        flat = np.column_stack([np.random.default_rng(3).uniform(-0.3, 0.3, (400, 2)), np.zeros(400)])   # 只算出腳邊的地板
        self.assertEqual(P.body_axis(capture(), CAM, place(flat))["根據"], "相機")

    def test_cameras_all_looking_at_one_height(self):
        ring = toy.ring(24, dist=2.0, world=TILT)                                        # 三圈都看著同一點
        axis = P.body_axis(ring, CAM)
        self.assertEqual(axis["根據"], "相機")
        self.assertAlmostEqual(axis["height"], 2.0 * math.cos(math.radians(15)) * toy.H / toy.F, delta=0.01)   # 一張畫面看得到的高度
        s = P.split(ring, CAM, axis)
        self.assertEqual(len(s["全身"]), 72)                                             # 沒有近拍，全部是全身
        self.assertFalse(any(v["做"] for v in s["分段"].values()))

    def test_needs_three_views(self):
        with self.assertRaises(ValueError):
            P.body_axis(capture()[:2], CAM)


@unittest.skipUnless(np is not None, "沒有 numpy")
class Views(unittest.TestCase):
    def test_where_one_view_is(self):
        head = circle("head", at=0.93)
        v = P.view_info(head[0], CAM[1], AXIS)
        self.assertAlmostEqual(v["高度比例"], 0.93, places=6)
        self.assertAlmostEqual(v["距離"], 0.6, places=6)
        self.assertAlmostEqual(v["涵蓋"], 0.6 * toy.H / toy.F / TALL, places=6)
        self.assertEqual([round(P.view_info(x, CAM[1], AXIS)["方位角_度"], 3) for x in head[:4]], [0.0, 15.0, 30.0, 45.0])
        v = P.view_info(circle("far", dist=3.0, lift=20)[5], CAM[1], AXIS)               # 相機比較高、往下看
        self.assertAlmostEqual(v["高度比例"], 0.5, places=6)
        self.assertAlmostEqual(v["距離"], 3.0 * math.cos(math.radians(20)), places=6)
        self.assertGreater(v["涵蓋"], 1.0)
        self.assertAlmostEqual(v["方位角_度"], 75.0, places=3)

    def test_axis_read_back_from_json(self):
        plain = {"base": SHIFT.tolist(), "up": UP.tolist(), "height": TALL}              # 都是 list，也沒有 front
        head = circle("head", at=0.93)
        az = [P.view_info(x, CAM[1], plain)["方位角_度"] for x in head]
        self.assertEqual(sorted(set(np.round(np.diff(az + az[:1]) % 360, 3).tolist())), [15.0])   # 0 度在哪不一定，但一樣是一格 15 度
        self.assertAlmostEqual(P.view_info(head[7], CAM[1], plain)["高度比例"], 0.93, places=6)

    def test_looking_straight_down_or_away(self):
        q, t = toy.camera_at(place([0, 0, 1.5 * TALL]), target=place([0, 0, 0]), up=TILT @ [1.0, 0.0, 0.0])
        v = P.view_info({"id": 1, "q": q, "t": t, "camera_id": 1, "name": "top.png"}, CAM[1], AXIS)      # 從頭頂正上方往下拍
        self.assertAlmostEqual(v["高度比例"], 1.5, places=6)                             # 用相機自己的高度
        self.assertAlmostEqual(v["距離"], 0.0, places=6)
        self.assertAlmostEqual(v["涵蓋"], 0.0, places=6)
        q, t = toy.camera_at(place([2, 0, 0.5 * TALL]), target=place([5, 0, 1.2 * TALL]), up=UP)
        v = P.view_info({"id": 2, "q": q, "t": t, "camera_id": 1, "name": "away.png"}, CAM[1], AXIS)     # 背對著人
        self.assertAlmostEqual(v["高度比例"], 0.5, places=6)

    def test_far_views_stay_whole_and_each_ring_goes_to_its_part(self):
        views = capture()
        s = P.split(views, CAM, AXIS)
        self.assertEqual(s["全身"], names(views, "far"))
        for part, tag in {"頭": "head", "胸肩": "chest", "大腿": "thigh"}.items():
            got = s["分段"][part]
            self.assertEqual(got["畫面"], names(views, tag), part)
            self.assertEqual((got["張數"], got["做"]), (24, True), part)
            self.assertAlmostEqual(got["缺口_度"], 15, delta=0.1)
        for part in ("腰腹", "小腿和腳"):
            got = s["分段"][part]
            self.assertEqual((got["畫面"], got["張數"], got["做"], got["缺口_度"]), ([], 0, False, 360.0), part)
            self.assertIn("沒有靠近拍" + part, got["原因"])
        self.assertEqual(list(s["分段"]), [b[0] for b in P.BANDS])
        self.assertEqual(json.loads(json.dumps(s, ensure_ascii=False)), s)               # 可以直接存成 JSON

    def test_measured_axis_gives_the_same_split(self):
        views = capture()
        a, b = P.split(views, CAM, P.body_axis(views, CAM, cloud())), P.split(views, CAM, AXIS)
        self.assertEqual(a["全身"], b["全身"])
        for part in a["分段"]:
            self.assertEqual((a["分段"][part]["畫面"], a["分段"][part]["做"]), (b["分段"][part]["畫面"], b["分段"][part]["做"]), part)

    def test_too_few_close_views(self):
        views = numbered(circle("far", dist=3.0) + circle("thigh", n=8, at=0.39))
        got = P.split(views, CAM, AXIS)["分段"]["大腿"]
        self.assertEqual((got["張數"], got["做"]), (8, False))
        self.assertEqual(got["原因"], "大腿的近拍只有 8 張，至少要 20 張")

    def test_only_half_way_round(self):
        views = numbered(circle("far", dist=3.0) + circle("chest", at=0.77, sweep=180))
        got = P.split(views, CAM, AXIS)["分段"]["胸肩"]
        self.assertEqual((got["張數"], got["做"]), (24, False))
        self.assertAlmostEqual(got["缺口_度"], 187.5, delta=0.1)
        said = re.fullmatch(r"繞著胸肩有 (\d+) 度沒拍到，最多只能缺 120 度", got["原因"])
        self.assertIsNotNone(said, got["原因"])
        self.assertIn(int(said.group(1)), (187, 188))
        views = numbered(circle("far", dist=3.0) + circle("chest", n=26, at=0.77, sweep=260))    # 缺 110 度還可以
        got = P.split(views, CAM, AXIS)["分段"]["胸肩"]
        self.assertEqual((got["張數"], got["做"]), (26, True))
        self.assertAlmostEqual(got["缺口_度"], 110, delta=0.1)

    def test_views_on_a_boundary_go_to_both(self):
        edge = 0.86                                                                      # 頭和胸肩的交界
        views = numbered(circle("far", dist=3.0) + circle("on", at=edge) + circle("near", at=edge + 0.03) + circle("up", at=edge + 0.06) + circle("down", at=edge - 0.06))
        s = P.split(views, CAM, AXIS)["分段"]
        self.assertEqual(s["頭"]["畫面"], names(views, "near") + names(views, "on") + names(views, "up"))
        self.assertEqual(s["胸肩"]["畫面"], names(views, "down") + names(views, "near") + names(views, "on"))
        self.assertEqual(s["腰腹"]["張數"], 0)

    def test_copies_of_the_real_photo_stay_whole(self):
        head = circle("head", at=0.93)
        copies = [dict(head[i], name=f"anchor_{i}.png") for i in range(3)] + [dict(head[5], name="sub/anchor_9.png")]
        views = numbered(head + copies + circle("far", dist=3.0))
        s = P.split(views, CAM, AXIS)
        self.assertEqual(s["全身"], names(views, "anchor_") + names(views, "far") + ["sub/anchor_9.png"])
        self.assertEqual(s["分段"]["頭"]["畫面"], names(views, "head"))

    def test_above_the_head_and_below_the_feet(self):
        views = numbered(circle("far", dist=3.0) + circle("hair", at=1.08) + circle("sole", at=-0.07))
        s = P.split(views, CAM, AXIS)["分段"]
        self.assertEqual(s["頭"]["畫面"], names(views, "hair"))
        self.assertEqual(s["小腿和腳"]["畫面"], names(views, "sole"))
        self.assertEqual(sum(v["張數"] for v in s.values()), 48)

    def test_which_points_belong_to_a_part(self):
        ratio = np.array([-0.05, -0.03, 0.01, 0.27, 0.30, 0.34, 0.5, 1.0])
        side = np.random.default_rng(2).uniform(-0.4, 0.4, (len(ratio), 2))              # 水平的位置不影響
        xyz = place(np.column_stack([side, ratio * TALL]))
        self.assertEqual(P.slab(xyz, AXIS, 0.0, 0.28).tolist(), [False, True, True, True, True, False, False, False])
        self.assertEqual(P.slab(xyz, AXIS, 0.0, 0.28, margin=0).tolist(), [False, False, True, True, False, False, False, False])
        self.assertEqual(P.slab(xyz, AXIS, 0.28, 0.5, margin=0.1).tolist(), [False, False, False, True, True, True, True, False])
        self.assertEqual(P.slab(xyz.astype(np.float32), AXIS, 0.0, 0.28).tolist(), [False, True, True, True, True, False, False, False])   # 模型檔的座標是 float32
        self.assertEqual(P.slab(np.zeros((0, 3)), AXIS, 0, 1).shape, (0,))
        every = np.zeros(len(ratio), bool)
        for _, lo, hi in P.BANDS:                                                        # 五段接起來沒有縫
            every |= P.slab(xyz, AXIS, lo, hi)
        self.assertEqual(every.tolist(), [False] + [True] * 7)


@unittest.skipUnless(np is not None, "沒有 numpy")
class Folders(unittest.TestCase):
    def test_part_folder(self):
        views, dots = capture(), cloud()[::50]
        head = names(views, "head")[:6]                                                  # 這台的硬碟慢，少放幾張
        for binary in (False, True):
            with tempfile.TemporaryDirectory() as d:
                d = Path(d)
                sparse, pics = workspace(d, views, dots, binary, shots=head)
                cid = C.add_views(sparse, {"w": 960, "h": 720, "fx": 900, "fy": 900, "cx": 480, "cy": 360}, [("anchor_0.png", views[0]["q"], views[0]["t"])])
                (pics / "anchor_0.png").write_bytes(b"anchor")
                dst = d / "parts" / "頭"
                (dst / "images").mkdir(parents=True)
                (dst / "images" / "old.png").write_bytes(b"old")                         # 上次留下來的畫面
                (dst / "export_100.ply").write_bytes(b"old")                             # 舊的模型檔留著，訓練工具會拿它當起點
                self.assertEqual(P.write_part(sparse, pics, dst, head), 6)
                self.assertEqual(sorted(p.name for p in dst.iterdir()), ["images", "sparse"])
                self.assertEqual(sorted(p.name for p in (dst / "images").iterdir()), head)
                self.assertEqual((dst / "images" / head[3]).read_bytes(), head[3].encode())
                out = dst / "sparse" / "0"
                self.assertEqual(C.find_sparse(dst), out)
                self.assertEqual(sorted(p.name for p in out.iterdir()), ["cameras.txt", "images.txt", "points3D.txt"])
                self.assertEqual(C.read_cameras(out), CAM)                               # 只剩用到的那一台
                back = C.read_images(out)
                self.assertEqual([v["name"] for v in back], head)
                for a, b in zip(back, [v for v in views if v["name"] in head]):
                    np.testing.assert_allclose(a["q"] + a["t"], tuple(b["q"]) + tuple(b["t"]), atol=1e-12)
                np.testing.assert_array_equal(C.read_points(out)[0], dots)               # 稀疏點全部留著
                self.assertEqual(P.write_part(sparse, pics, dst, head[:2] + ["anchor_0.png"]), 3)       # 再做一次：舊的清掉重來
                self.assertEqual(sorted(p.name for p in (dst / "images").iterdir()), ["anchor_0.png"] + head[:2])
                self.assertEqual(sorted(C.read_cameras(out)), [1, cid])                  # 真照片複本用的那台相機，有用到才留
                self.assertEqual((len(C.read_images(sparse)), len(list(pics.iterdir()))), (len(views) + 1, len(head) + 1))    # 來源沒有少

    def test_part_folder_refuses_and_leaves_things_alone(self):
        views = capture()
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            sparse, pics = workspace(d, views, shots=["head_000.png", "head_001.png"])
            dst = d / "parts" / "頭"
            dst.mkdir(parents=True)
            (dst / "keep.txt").write_text("x", encoding="utf-8")
            with self.assertRaises(ValueError):                                          # 名單裡有相機檔沒有的畫面
                P.write_part(sparse, pics, dst, ["head_000.png", "nope.png"])
            (pics / "head_001.png").unlink()
            with self.assertRaises(FileNotFoundError):                                   # 畫面檔不見了
                P.write_part(sparse, pics, dst, ["head_000.png", "head_001.png"])
            self.assertEqual([p.name for p in dst.iterdir()], ["keep.txt"])              # 沒做成就不清舊的
            for bad in (d, d / "train", pics, sparse):                                   # 清掉舊東西時會連來源一起刪的位置
                with self.assertRaises(ValueError):
                    P.write_part(sparse, pics, bad, ["head_000.png"])
            self.assertTrue((sparse / "images.txt").exists() and (pics / "head_000.png").exists())
            self.assertEqual(P.write_part(sparse, pics, dst, []), 0)                     # 空的名單：空的資料夾
            self.assertEqual((list((dst / "images").iterdir()), C.read_images(dst / "sparse" / "0")), ([], []))

    def test_plan_writes_what_it_returns(self):
        views = capture()
        for binary in (False, True):
            with tempfile.TemporaryDirectory() as d:
                d = Path(d)
                workspace(d, views, cloud(), binary)
                p = P.plan(d)
                self.assertEqual(json.loads((d / "parts.json").read_text(encoding="utf-8")), p)
                self.assertEqual(set(p), {"全身", "分段", "軸"})
                self.assertEqual(p["全身"], names(views, "far"))
                self.assertEqual([k for k, v in p["分段"].items() if v["做"]], ["頭", "胸肩", "大腿"])
                axis = p["軸"]
                self.assertEqual(axis["根據"], "稀疏點")
                self.assertTrue(all(isinstance(axis[k], list) and len(axis[k]) == 3 for k in ("base", "up", "front")))
                self.assertLess(abs(axis["height"] - TALL) / TALL, 0.05)
                self.assertAlmostEqual(P.view_info(views[0], CAM[1], axis)["高度比例"], 0.77, delta=0.03)   # 「軸」可以直接再拿去用
                self.assertEqual(int(P.slab(cloud()[:3000], axis, 0.0, 1.0).sum()), 3000)                   # 人身上的點都在 0 到 1 之間

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as d:
            workspace(Path(d), capture(), cloud())
            code, said = quiet(P.main, [d])
            self.assertEqual(code, 0)
            self.assertIn("全身（遠景）：72 張", said)
            self.assertIn("頭：24 張近拍，做。", said)
            self.assertIn("腰腹：0 張近拍，不做。沒有靠近拍腰腹的畫面，至少要 20 張", said)
            self.assertNotIn("要全身都細緻", said)
            self.assertNotIn("注意", said)
            self.assertTrue((Path(d) / "parts.json").exists())

    def test_command_line_when_no_part_can_be_done(self):
        views = numbered(circle("far_a", dist=3.0) + circle("far_b", dist=3.0, lift=20) + circle("thigh", n=8, at=0.39))
        with tempfile.TemporaryDirectory() as d:
            workspace(Path(d), views)                                                    # 連稀疏點都沒有
            code, said = quiet(P.main, [d])
            self.assertEqual(code, 1)
            self.assertIn("全身（遠景）：48 張", said)
            self.assertIn("8 張近拍，不做。", said)
            self.assertIn("要全身都細緻，每一段都要靠近繞一圈拍", said)
            self.assertIn("沒有稀疏點", said)
            self.assertEqual(json.loads((Path(d) / "parts.json").read_text(encoding="utf-8"))["軸"]["根據"], "相機")

    def test_plan_needs_camera_positions(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit) as e:
                P.plan(Path(d))
            self.assertIn("找不到相機位置", str(e.exception))
            workspace(Path(d), capture()[:2])
            with self.assertRaises(SystemExit) as e:
                P.plan(Path(d))
            self.assertIn("2 張", str(e.exception))
            self.assertFalse((Path(d) / "parts.json").exists())


if __name__ == "__main__":
    unittest.main()
