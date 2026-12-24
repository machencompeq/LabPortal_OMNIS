"""從特徵點反推相機、把底模拉到特徵點。全部用算出來的假資料（一張假的臉、幾台假的相機），不需要照片、顯卡或 Blender。"""
import contextlib
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    import numpy as np
    import camera_fit as F
    import warp as W
except ImportError:
    np = None

NEED = "沒有 numpy 或 scipy"
WIDE, HIGH = 3000, 4000                        # 假照片的大小（像素）
AIM = (0.01, 0.0, 0.02)                        # 每台相機都對著臉的中心
STRETCH, SHIFT = [1.12, 0.95, 1.08], [0.01, 0.0, 0.02]


def look(pos, target=(0, 0, 0)):
    """站在 pos、看向 target 的相機（世界的 Z 朝上）。回傳 R、t，慣例跟 camera_fit 一樣。"""
    pos = np.array(pos, float)
    f = np.array(target, float) - pos
    f /= np.linalg.norm(f)
    r = np.cross(f, [0.0, 0.0, 1.0])
    r /= np.linalg.norm(r)
    R = np.stack([r, np.cross(f, r), f])
    return R, -R @ pos


def cam(pos, f, target=(0, 0, 0)) -> dict:
    R, t = look(pos, target)
    return {"w": WIDE, "h": HIGH, "fx": f, "fy": f, "cx": WIDE / 2, "cy": HIGH / 2, "R": R, "t": t}


def at(yaw, up=0.0, dist=0.6):
    """相機站的位置：0 度是人的正前方（人面向 -Y），往旁邊繞 yaw 度、往上抬 up 度，離 dist 公尺。"""
    a, e = math.radians(yaw), math.radians(up)
    return (dist * math.sin(a) * math.cos(e), -dist * math.cos(a) * math.cos(e), dist * math.sin(e))


def face(n=470, seed=1):
    """假的臉：16 公分寬的橢球前半面，中間多一個鼻子。"""
    rng = np.random.default_rng(seed)
    v = rng.normal(size=(n * 3, 3))
    v /= np.linalg.norm(v, axis=1)[:, None]
    P = v[v[:, 1] < 0.05][:n] * [0.08, 0.09, 0.11]
    P[:, 1] -= 0.025 * np.exp(-((P[:, 0] / 0.02) ** 2 + ((P[:, 2] + 0.01) / 0.03) ** 2))
    return P


def person(P):
    """本人：比底模寬一點、扁一點、長一點，位置也偏一點。"""
    return P * STRETCH + SHIFT


def centre(c):
    """相機站在世界的哪裡。"""
    return -np.asarray(c["R"], float).T @ np.asarray(c["t"], float)


def turn_deg(Ra, Rb) -> float:
    """兩個朝向差幾度。"""
    return math.degrees(np.linalg.norm(F.to_rvec(np.asarray(Ra, float) @ np.asarray(Rb, float).T)))


def gap_mm(points, truth):
    """解出來的點跟正確答案差多少（公釐）。先用相似變換對齊，因為兩邊的座標不一樣。"""
    s, R, t = F.align(points, truth)
    return np.linalg.norm(s * points @ R.T + t - truth, axis=1) * 1000


if np is not None:
    BASE = face()                              # 底模上的特徵點
    TRUE = person(BASE)
    SHOTS = {"front.jpg": cam(at(0), 5000.0, AIM), "left.jpg": cam(at(-35), 5200.0, AIM),
             "right.jpg": cam(at(35), 4800.0, AIM), "high.jpg": cam(at(10, 18), 5000.0, AIM)}
_ONCE = {}


def views(names, noise=0.3, seed=3) -> dict:
    """這幾張照片上的特徵點，加一點雜訊。"""
    rng = np.random.default_rng(seed)
    return {n: {"xy": F.project(TRUE, SHOTS[n]) + rng.normal(0, noise, (len(TRUE), 2)), "w": WIDE, "h": HIGH} for n in names}


def four():
    """四張照片解一次，好幾個測試共用。"""
    if not _ONCE:
        _ONCE["views"] = views(list(SHOTS))
        _ONCE["got"] = F.fit(BASE, _ONCE["views"])
    return _ONCE["views"], _ONCE["got"]


@unittest.skipUnless(np is not None, NEED)
class Basics(unittest.TestCase):
    def test_project_follows_the_convention(self):
        c = {"fx": 1000.0, "fy": 1000.0, "cx": 500.0, "cy": 400.0, "R": np.eye(3), "t": np.zeros(3)}
        uv = F.project([[0, 0, 2], [0.2, 0, 2], [0, 0.2, 2], [0, 0, -2]], c)
        np.testing.assert_allclose(uv[0], [500, 400])             # 正前方的點落在主點
        np.testing.assert_allclose(uv[1], [600, 400])             # 相機的 x 往右
        np.testing.assert_allclose(uv[2], [500, 500])             # 相機的 y 往下
        self.assertTrue(np.isnan(uv[3]).all())                    # 在相機後面的點
        self.assertEqual(F.project([0, 0, 2], c).shape, (1, 2))   # 只給一個點也可以
        u = F.project([[0, 0, 0], [0.05, 0, 0], [0, 0, 0.05]], cam(at(0), 5000.0))     # 站在人的正前方
        np.testing.assert_allclose(u[0], [WIDE / 2, HIGH / 2], atol=1e-9)
        self.assertGreater(u[1][0], u[0][0])                      # 世界的 +X（人的左手邊）在畫面右邊
        self.assertLess(u[2][1], u[0][1])                         # 世界的 +Z（上面）在畫面上面

    def test_rotation_vector_round_trip(self):
        rng = np.random.default_rng(0)
        for angle in (0.0, 1e-10, 1e-6, 1e-3, 0.5, 1.5, 3.0, math.pi - 1e-3, math.pi - 1e-6, math.pi - 1e-9, math.pi):
            for _ in range(20):
                axis = rng.normal(size=3)
                axis /= np.linalg.norm(axis)
                R = F.rodrigues(axis * angle)
                back = F.to_rvec(R)
                with self.subTest(angle=angle):
                    np.testing.assert_allclose(R @ R.T, np.eye(3), atol=1e-12)
                    self.assertAlmostEqual(np.linalg.det(R), 1.0, places=12)
                    np.testing.assert_allclose(F.rodrigues(back), R, rtol=0, atol=1e-9)
                    if angle < math.pi - 1e-8:                    # 剛好 180 度時，轉軸朝哪一邊都對
                        np.testing.assert_allclose(back, axis * angle, rtol=0, atol=1e-9)
        behind = look(at(180))[0]                                 # 站在人正後方的相機剛好轉 180 度
        self.assertAlmostEqual(np.linalg.norm(F.to_rvec(behind)), math.pi, places=9)
        np.testing.assert_allclose(F.rodrigues(F.to_rvec(behind)), behind, rtol=0, atol=1e-12)

    def test_align_gets_a_known_similarity_back(self):
        rng = np.random.default_rng(1)
        P = rng.normal(size=(40, 3))
        R0 = F.rodrigues([0.3, -1.1, 0.7])
        Q = 2.5 * P @ R0.T + [0.1, -4.0, 2.0]
        s, R, t = F.align(P, Q)
        self.assertAlmostEqual(s, 2.5, places=9)
        np.testing.assert_allclose(R, R0, rtol=0, atol=1e-9)
        np.testing.assert_allclose(t, [0.1, -4.0, 2.0], rtol=0, atol=1e-9)
        self.assertAlmostEqual(np.linalg.det(F.align(P, P * [1, 1, -1])[1]), 1.0, places=9)      # 鏡像的點：只能轉，不能翻面
        for bad in ((P[:2], Q[:2]), (P, Q[:-1]), (np.zeros((5, 3)), Q[:5])):
            with self.assertRaises(ValueError):
                F.align(*bad)


@unittest.skipUnless(np is not None, NEED)
class OneCamera(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(7)
        self.near = cam((0.05, -0.6, 0.03), 5000.0)

    def test_known_focal_is_exact_without_noise(self):
        got = F.pnp(BASE, F.project(BASE, self.near), WIDE, HIGH, f0=5000.0, f_weight=math.inf)
        self.assertLess(got["中位數_px"], 0.05)
        self.assertEqual((got["fx"], got["fy"], got["焦距來源"], got["點數"]), (5000.0, 5000.0, "給定", len(BASE)))
        self.assertEqual((got["w"], got["h"], got["cx"], got["cy"]), (WIDE, HIGH, WIDE / 2, HIGH / 2))
        np.testing.assert_allclose(got["R"], self.near["R"], rtol=0, atol=1e-6)
        np.testing.assert_allclose(got["t"], self.near["t"], rtol=0, atol=1e-6)
        json.dumps(got)                                           # 回傳的相機可以直接存成 JSON

    def test_unknown_focal_is_found_when_the_points_have_depth(self):
        cube = self.rng.uniform(-0.1, 0.1, (470, 3))
        for name, X, c in (("方塊", cube, self.near), ("0.6 公尺外的臉", BASE, self.near), ("0.3 公尺外的臉", BASE, cam((0.05, -0.3, 0.03), 2500.0))):
            for noise in (0.0, 0.3):
                got = F.pnp(X, F.project(X, c) + self.rng.normal(0, noise, (len(X), 2)), WIDE, HIGH)
                with self.subTest(name=name, noise=noise):
                    self.assertLess(abs(got["fx"] / c["fx"] - 1), 0.02)
                    self.assertEqual(got["焦距來源"], "估計")
                    self.assertLess(got["中位數_px"], 0.6 if noise else 0.05)
                    self.assertLess(turn_deg(got["R"], c["R"]), 0.1)

    def test_stays_put_with_noise_and_outliers(self):
        X = self.rng.uniform(-0.1, 0.1, (470, 3))
        x = F.project(X, self.near) + self.rng.normal(0, 0.3, (470, 2))
        bad = self.rng.choice(470, 24, replace=False)             # 5% 的點偏掉 30 像素
        angle = self.rng.uniform(0, 2 * math.pi, 24)
        x[bad] += 30 * np.stack([np.cos(angle), np.sin(angle)], 1)
        got = F.pnp(X, x, WIDE, HIGH)
        self.assertLess(abs(got["fx"] / 5000 - 1), 0.02)
        self.assertLess(turn_deg(got["R"], self.near["R"]), 0.1)
        self.assertLess(np.linalg.norm(centre(got) - centre(self.near)) * 1000, 2.0)
        self.assertLess(got["中位數_px"], 0.6)
        self.assertGreater(got["九成五_px"], 5)                    # 偏掉的點沒有被硬湊進去
        self.assertEqual(got["焦距來源"], "估計")

    def test_flat_or_far_points_are_marked_unreliable(self):
        flat = self.rng.uniform(-1, 1, (470, 3)) * [0.08, 0.004, 0.08]                 # 深度只有寬度的 5%
        for name, X, c in (("很平的點", flat, self.near), ("兩公尺外的臉", BASE, cam((0.05, -2.0, 0.03), 16000.0))):
            for noise in (0.0, 0.3):
                got = F.pnp(X, F.project(X, c) + self.rng.normal(0, noise, (len(X), 2)), WIDE, HIGH)
                with self.subTest(name=name, noise=noise):
                    self.assertEqual(got["焦距來源"], "估計（不可靠）")
                    self.assertLess(got["中位數_px"], 0.6)          # 焦距分不出來，但點還是對得上

    def test_a_base_unlike_the_person_is_marked_unreliable(self):
        front = cam(at(0), 5000.0, AIM)
        got = F.pnp(BASE, F.project(TRUE, front) + self.rng.normal(0, 0.3, (470, 2)), WIDE, HIGH)
        self.assertGreater(got["中位數_px"], 3)                    # 底模跟本人不一樣，對不上
        self.assertGreater(abs(got["fx"] / 5000 - 1), 0.05)       # 焦距真的被帶偏了
        self.assertEqual(got["焦距來源"], "估計（不可靠）")       # 而且有標出來

    def test_given_focal_pulls_harder_with_more_weight(self):
        far = cam((0.0, -2.0, 0.0), 16000.0)                      # 兩公尺外：這批點自己分不出焦距
        x = F.project(BASE, far) + np.random.default_rng(5).normal(0, 3.0, (470, 2))
        free = F.pnp(BASE, x, WIDE, HIGH)
        got = {w: F.pnp(BASE, x, WIDE, HIGH, f0=20000.0, f_weight=w) for w in (0.0, 1.0, 10.0, math.inf)}
        self.assertEqual((got[0.0]["fx"], got[0.0]["焦距來源"]), (free["fx"], "估計（不可靠）"))   # 0 是完全不管 f0
        self.assertLess(free["fx"], got[1.0]["fx"])
        self.assertLess(got[1.0]["fx"], got[10.0]["fx"])
        self.assertLess(got[10.0]["fx"], 20000.0)
        self.assertEqual(got[math.inf]["fx"], 20000.0)            # 無限大是直接用
        for w in (1.0, 10.0, math.inf):
            self.assertEqual(got[w]["焦距來源"], "給定")

    def test_hidden_points_are_left_out(self):
        x = F.project(BASE, self.near)
        vis = np.ones(len(BASE), bool)
        vis[:40] = False
        x[:40] += 500                                             # 看不到的點位置亂掉也沒關係
        x[40:50] = np.nan                                         # NaN 也當成看不到
        got = F.pnp(BASE, x, WIDE, HIGH, vis=vis)
        self.assertEqual(got["點數"], len(BASE) - 50)
        self.assertLess(got["中位數_px"], 0.05)
        self.assertLess(abs(got["fx"] / 5000 - 1), 0.001)

    def test_too_few_or_mismatched_points_are_refused(self):
        x = F.project(BASE, self.near)
        for X, pts, vis in ((BASE[:5], x[:5], None), (BASE, x[:-1], None), (BASE, x, np.zeros(len(BASE), bool)), (BASE[:, :2], x, None), (BASE, x[:, 0], None)):
            with self.assertRaises(ValueError):
                F.pnp(X, pts, WIDE, HIGH, vis=vis)
        with self.assertRaisesRegex(ValueError, "要用像素"):       # 忘了把 0 到 1 的比例換成像素
            F.pnp(BASE, x / [WIDE, HIGH], WIDE, HIGH)
        with self.assertRaisesRegex(ValueError, "vis 有 3 個"):
            F.pnp(BASE, x, WIDE, HIGH, vis=[True, True, False])


@unittest.skipUnless(np is not None, NEED)
class Triangulate(unittest.TestCase):
    def setUp(self):
        self.cams = [SHOTS[n] for n in ("front.jpg", "left.jpg", "right.jpg")]
        self.xs = [F.project(TRUE, c) for c in self.cams]

    def test_three_cameras_without_noise(self):
        P, count = F.triangulate(self.cams, self.xs)
        self.assertLess(np.abs(P - TRUE).max(), 1e-6)
        self.assertTrue((count == 3).all())

    def test_a_point_one_camera_sees_is_nan(self):
        vis = [np.ones(len(TRUE), bool) for _ in self.cams]
        vis[1][0] = vis[2][0] = False                             # 第 0 個點只有第一台看到
        vis[0][1] = vis[1][1] = vis[2][1] = False                 # 第 1 個點誰都沒看到
        vis[2][2] = False                                         # 第 2 個點有兩台看到
        self.xs[0][3] = self.xs[1][3] = np.nan                    # NaN 也算沒看到：第 3 個點只剩一台
        P, count = F.triangulate(self.cams, self.xs, vis)
        self.assertEqual(count[:5].tolist(), [1, 0, 2, 1, 3])
        self.assertTrue(np.isnan(P[[0, 1, 3]]).all())
        self.assertLess(np.abs(P[2] - TRUE[2]).max(), 1e-6)
        self.assertLess(np.abs(P[4:] - TRUE[4:]).max(), 1e-6)

    def test_cameras_and_points_must_pair_up(self):
        for cams, xs in ((self.cams[:2], self.xs), (self.cams, [self.xs[0], self.xs[1], self.xs[2][:-1]])):
            with self.assertRaises(ValueError):
                F.triangulate(cams, xs)
        P, count = F.triangulate(self.cams[:1], self.xs[:1])      # 只有一台：每個點都算不出來
        self.assertTrue(np.isnan(P).all() and (count == 1).all())

    def test_noise_moves_the_points_only_a_little(self):
        rng = np.random.default_rng(9)
        P, _ = F.triangulate(self.cams, [x + rng.normal(0, 0.3, x.shape) for x in self.xs])
        self.assertLess(np.median(np.linalg.norm(P - TRUE, axis=1)) * 1000, 0.2)


@unittest.skipUnless(np is not None, NEED)
class ManyPhotos(unittest.TestCase):
    def test_each_photo_lines_up_and_the_points_are_right(self):
        shown, got = four()
        for n, c in got["cameras"].items():
            with self.subTest(photo=n):
                self.assertLess(c["中位數_px"], 0.6)
                again = np.median(np.linalg.norm(F.project(got["points"], c) - shown[n]["xy"], axis=1))      # 用回傳的相機和點自己再算一次
                self.assertAlmostEqual(again, c["中位數_px"], places=3)
                self.assertLess(abs(c["fx"] / SHOTS[n]["fx"] - 1), 0.01)
                self.assertEqual(c["焦距來源"], "估計")
        err = gap_mm(got["points"], TRUE)
        self.assertLess(np.median(err), 0.3)                      # 規格是 1 公釐
        self.assertLess(np.percentile(err, 95), 1.0)

    def test_the_world_stays_where_the_base_is(self):
        _, got = four()
        s, R, t = F.align(got["points"], BASE)                    # 解出來的點已經對回底模，再對一次應該什麼都不用動
        self.assertAlmostEqual(s, 1.0, places=6)
        np.testing.assert_allclose(R, np.eye(3), rtol=0, atol=1e-6)
        np.testing.assert_allclose(t, 0, rtol=0, atol=1e-7)
        s0, R0, t0 = F.align(TRUE, BASE)                          # 本人對回底模之後，每台相機應該站在哪裡
        for n, c in got["cameras"].items():
            with self.subTest(photo=n):
                self.assertLess(np.linalg.norm(centre(c) - (s0 * R0 @ centre(SHOTS[n]) + t0)) * 1000, 2.0)      # 公釐
                self.assertLess(turn_deg(c["R"], SHOTS[n]["R"] @ R0.T), 0.1)

    def test_report_says_what_happened(self):
        _, got = four()
        rep = got["report"]
        self.assertEqual((rep["單張照片"], rep["一起精修"], rep["看到兩台以上的點"]), (False, True, len(BASE)))
        self.assertTrue(1 <= rep["輪數"] <= 6)
        self.assertTrue((got["seen"] == 4).all())
        self.assertEqual(list(rep["照片"]), list(SHOTS))
        for n, r in rep["照片"].items():
            self.assertEqual(set(r), {"中位數_px", "九成五_px", "焦距_px", "焦距來源"})
            self.assertEqual(r["焦距_px"], round(got["cameras"][n]["fx"], 2))

    def test_two_photos_cannot_tell_the_focal_length(self):
        two = views(["front.jpg", "left.jpg"])
        loose = F.fit(BASE, two)
        for n, c in loose["cameras"].items():
            self.assertEqual(c["焦距來源"], "估計（不可靠）", n)   # 兩台都對著臉看：數學上分不出焦距
            self.assertLess(c["中位數_px"], 0.6)                   # 點還是對得上，所以從誤差看不出來
        for n in two:
            two[n]["f0"] = SHOTS[n]["fx"]
        self.assertEqual({c["焦距來源"] for c in F.fit(BASE, two)["cameras"].values()}, {"估計（不可靠）"})      # f_weight 是 0：給了也不管
        firm = F.fit(BASE, two, f_weight=math.inf)
        for n, c in firm["cameras"].items():
            self.assertEqual((c["fx"], c["焦距來源"]), (SHOTS[n]["fx"], "給定"))
        self.assertLess(np.median(gap_mm(firm["points"], TRUE)), 0.3)
        self.assertLess(np.median(gap_mm(firm["points"], TRUE)), np.median(gap_mm(loose["points"], TRUE)))      # 給了焦距，點也跟著準
        for n, c in F.fit(BASE, two, f_weight=5.0)["cameras"].items():
            self.assertEqual(c["焦距來源"], "給定")
            self.assertLess(abs(c["fx"] / SHOTS[n]["fx"] - 1), 0.01)

    def test_one_known_focal_pins_the_other(self):
        two = views(["front.jpg", "left.jpg"])
        two["front.jpg"]["f0"] = 5000.0                           # 只知道正面那張的焦距
        got = F.fit(BASE, two, f_weight=math.inf)
        front, left = got["cameras"]["front.jpg"], got["cameras"]["left.jpg"]
        self.assertEqual((front["fx"], front["焦距來源"]), (5000.0, "給定"))
        self.assertIn(left["焦距來源"], ("估計", "估計（不可靠）"))
        self.assertLess(abs(left["fx"] / 5200 - 1), 0.01)         # 另一張的焦距跟著定下來
        self.assertLess(np.median(gap_mm(got["points"], TRUE)), 0.3)

    def test_points_one_photo_sees_stay_on_the_base(self):
        shown = views(["front.jpg", "left.jpg", "right.jpg"])
        index = np.arange(len(BASE))
        shown["front.jpg"]["vis"] = index >= 5                    # 前 5 個點誰都看不到
        shown["left.jpg"]["vis"] = (index >= 35).tolist()         # 再 30 個點只有正面那張看得到
        shown["right.jpg"]["vis"] = index >= 35
        got = F.fit(BASE, shown)
        np.testing.assert_array_equal(got["points"][:35], BASE[:35])                   # 沒有資訊的點留在底模原本的位置
        self.assertEqual(got["seen"][[0, 5, 35]].tolist(), [0, 1, 3])
        self.assertEqual(got["report"]["看到兩台以上的點"], len(BASE) - 35)
        self.assertLess(np.median(gap_mm(got["points"][35:], TRUE[35:])), 0.3)

    def test_each_photo_may_see_different_points(self):
        shown = views(list(SHOTS))
        rng = np.random.default_rng(0)
        for n in shown:
            shown[n]["vis"] = rng.random(len(BASE)) > 0.35         # 每張都有三成五的點看不到，而且各不相同
        got = F.fit(BASE, shown)
        seen = np.sum([shown[n]["vis"] for n in shown], axis=0)
        self.assertTrue({1, 2, 3, 4} <= set(seen.tolist()))       # 被一台、兩台、三台、四台看到的點都有
        np.testing.assert_array_equal(got["seen"], seen)
        solved = seen >= 2
        self.assertEqual(got["report"]["看到兩台以上的點"], int(solved.sum()))
        np.testing.assert_array_equal(got["points"][~solved], BASE[~solved])
        self.assertLess(np.median(gap_mm(got["points"][solved], TRUE[solved])), 0.3)
        for n, c in got["cameras"].items():
            self.assertLess(c["中位數_px"], 0.6)
            self.assertLess(abs(c["fx"] / SHOTS[n]["fx"] - 1), 0.01)

    def test_wrong_input_is_refused(self):
        shown = views(["front.jpg", "left.jpg"])
        half = np.arange(len(BASE)) < len(BASE) // 2
        cases = {"一張照片都沒有": {}, "一列一個點": dict(shown, **{"left.jpg": dict(shown["left.jpg"], xy=[1.0, 2.0, 3.0])}),
                 "left.jpg": dict(shown, **{"left.jpg": dict(shown["left.jpg"], xy=shown["left.jpg"]["xy"][:-1])}),      # 點數跟底模不一樣
                 "left.jpg」只有": dict(shown, **{"left.jpg": dict(shown["left.jpg"], vis=np.arange(len(BASE)) < 5)}),
                 "同時看到的點太少": {"front.jpg": dict(shown["front.jpg"], vis=half), "left.jpg": dict(shown["left.jpg"], vis=~half)}}
        for word, bad in cases.items():
            with self.subTest(word=word), self.assertRaisesRegex(ValueError, word):
                F.fit(BASE, bad)
        with self.assertRaisesRegex(ValueError, "底模"):
            F.fit(BASE[:, :2], shown)
        ratio = dict(shown, **{"left.jpg": dict(shown["left.jpg"], xy=shown["left.jpg"]["xy"] / [WIDE, HIGH])})      # 忘了把 0 到 1 的比例換成像素
        with self.assertRaisesRegex(ValueError, "left.jpg」的特徵點全部擠在"):
            F.fit(BASE, ratio)
        with self.assertRaisesRegex(ValueError, "left.jpg」：vis 有 3 個"):
            F.fit(BASE, dict(shown, **{"left.jpg": dict(shown["left.jpg"], vis=[True, False, True])}))

    def test_taking_turns_alone_gets_close(self):
        shown, _ = four()
        once = F.fit(BASE, shown, rounds=1, refine=False)
        six = F.fit(BASE, shown, refine=False)
        self.assertEqual((once["report"]["輪數"], six["report"]["一起精修"]), (1, False))
        self.assertLess(np.median(gap_mm(six["points"], TRUE)), 1.0)
        self.assertLess(np.median(gap_mm(six["points"], TRUE)), np.median(gap_mm(once["points"], TRUE)))      # 多輪幾次比較準
        for got in (once, six):                                   # 每一輪都有對回底模，不靠最後的精修
            s, R, t = F.align(got["points"], BASE)
            self.assertAlmostEqual(s, 1.0, places=6)
            np.testing.assert_allclose(R, np.eye(3), rtol=0, atol=1e-6)
            np.testing.assert_allclose(t, 0, rtol=0, atol=1e-7)
            for n, c in got["cameras"].items():                   # 相機也跟著換算了：點和相機還是對得上
                self.assertLess(np.median(np.linalg.norm(F.project(got["points"], c) - shown[n]["xy"], axis=1)), 20.0 if got is once else 3.0)


@unittest.skipUnless(np is not None, NEED)
class FocalCheck(unittest.TestCase):
    """內部的檢查：多張照片一起解時，每台相機的焦距分不分得出來。"""

    def parts(self, names):
        shown = views(names)
        got = F.fit(BASE, shown)
        cams = [dict(got["cameras"][n], R=np.array(got["cameras"][n]["R"]), t=np.array(got["cameras"][n]["t"])) for n in names]
        every = np.ones(len(BASE), bool)
        return cams, got["points"].copy(), every, [shown[n]["xy"] for n in names], [every] * len(names)

    def test_two_photos_have_no_grip_and_four_do(self):
        for names, check in ((["front.jpg", "left.jpg"], lambda v: v < 0.01), (list(SHOTS), lambda v: v > 3.0)):
            cams, pts, ok, xs, sees = self.parts(names)
            slack = F._slack(cams, pts, ok, xs, sees, list(range(len(cams))), [None] * len(cams), 2.5)
            self.assertTrue(all(check(v) for v in slack.values()), slack)

    def test_shortcut_matches_solving_again(self):
        cams, pts, ok, xs, sees = self.parts(list(SHOTS))
        guess = F._slack(cams, pts, ok, xs, sees, [0, 1, 2, 3], [None] * 4, 2.5)[0] * math.log(1.02) / math.log(F.ALT)
        before = [F.project(pts, c) for c in cams]
        cams[0]["fx"] = cams[0]["fy"] = cams[0]["fx"] * 1.02     # 真的把第一台的焦距改 2%，其他全部重解
        F._together(cams, pts, ok, xs, sees, [True, False, False, False], [None] * 4, 2.5)
        moved = math.sqrt(sum(np.sum((F.project(pts, c) - b) ** 2) for c, b in zip(cams, before)) / len(BASE))
        self.assertLess(abs(guess / moved - 1), 0.1)


@unittest.skipUnless(np is not None, NEED)
class OnePhoto(unittest.TestCase):
    def test_points_move_sideways_only(self):
        shown = views(["front.jpg"])
        shown["front.jpg"]["vis"] = np.arange(len(BASE)) >= 20
        got = F.fit(BASE, shown)
        c, rep = got["cameras"]["front.jpg"], got["report"]
        self.assertEqual((rep["單張照片"], rep["一起精修"], rep["看到兩台以上的點"]), (True, False, 0))
        self.assertLess(c["中位數_px"], 0.5)
        self.assertLess(np.median(np.linalg.norm(F.project(got["points"][20:], c) - shown["front.jpg"]["xy"][20:], axis=1)), 0.5)

        def depth(P):
            return (P @ np.array(c["R"]).T + c["t"])[:, 2]
        np.testing.assert_allclose(depth(got["points"]), depth(BASE), rtol=0, atol=1e-9)      # 離相機多遠沒有變
        self.assertGreater(np.median(np.linalg.norm(got["points"][20:] - BASE[20:], axis=1)), 1e-4)      # 但真的有移動
        np.testing.assert_array_equal(got["points"][:20], BASE[:20])                   # 看不到的點完全不動
        self.assertEqual(got["seen"].tolist(), [0] * 20 + [1] * (len(BASE) - 20))
        self.assertGreater(rep["照片"]["front.jpg"]["底模誤差_px"], 3)                  # 移動之前，底模跟照片差多少
        self.assertEqual(c["焦距來源"], "估計（不可靠）")


@unittest.skipUnless(np is not None, NEED)
class Warp(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(11)
        self.src = BASE[:200]
        self.dst = self.src * [1.1, 0.95, 1.05] + 0.004 * np.sin(self.src * 30) + [0.0, 0.01, 0.0]
        self.A = np.array([[1.1, 0.05, 0.0], [-0.03, 0.9, 0.02], [0.0, 0.04, 1.2]])
        self.b = np.array([0.01, -0.02, 0.03])

    def test_marks_land_exactly_without_smoothing(self):
        model = W.tps_fit(self.src, self.dst)
        self.assertLess(np.abs(W.tps_apply(model, self.src) - self.dst).max(), 1e-6)
        self.assertLess(np.abs(W.warp(self.src, self.src, self.dst, smooth=0.0) - self.dst).max(), 1e-6)

    def test_affine_moves_come_back_exactly(self):
        verts = self.rng.uniform(-0.3, 0.3, (500, 3))             # 有些頂點離特徵點很遠
        for smooth in (0.0, 1e-4, 1.0):                           # 平移、旋轉、縮放、斜切不算彎曲，放多鬆都一樣
            with self.subTest(smooth=smooth):
                np.testing.assert_allclose(W.warp(verts, self.src, self.src @ self.A.T + self.b, smooth=smooth), verts @ self.A.T + self.b, rtol=0, atol=1e-9)

    def test_smoothing_trades_exactness_for_a_gentler_bend(self):
        noisy = self.dst + self.rng.normal(0, 0.002, self.dst.shape)
        models = [W.tps_fit(self.src, noisy, s) for s in (0.0, 1e-4, 1e-2)]
        miss = [np.abs(W.tps_apply(m, self.src) - noisy).max() for m in models]
        bend = [np.linalg.norm(m["w"]) for m in models]
        self.assertLess(miss[0], 1e-6)
        self.assertTrue(miss[0] < miss[1] < miss[2] < 0.02, miss)       # 越鬆，特徵點離指定的位置越遠
        self.assertTrue(bend[0] > bend[1] > bend[2], bend)              # 換來彎得比較少

    def test_falloff_goes_from_one_to_zero(self):
        verts = np.concatenate([self.src + self.rng.normal(0, 0.004, self.src.shape), self.src + self.rng.normal(0, 0.04, self.src.shape),
                                self.rng.uniform(-0.5, 0.5, (400, 3))])
        w = W.falloff(verts, self.src, 0.02, 0.10)
        d = np.linalg.norm(verts[:, None] - self.src[None], axis=2).min(1)
        inside, outside = d <= 0.02, d >= 0.10
        self.assertTrue(inside.any() and outside.any() and (~inside & ~outside).any())
        self.assertTrue((w[inside] == 1).all() and (w[outside] == 0).all())
        self.assertTrue(((w[~inside & ~outside] > 0) & (w[~inside & ~outside] < 1)).all())
        self.assertTrue((np.diff(w[np.argsort(d)]) <= 1e-12).all())      # 離得越遠，影響越小
        for near, far in ((0.1, 0.1), (0.2, 0.1), (-0.01, 0.1)):
            with self.assertRaises(ValueError):
                W.falloff(verts, self.src, near, far)

    def test_vertices_far_from_the_marks_do_not_move(self):
        close = self.src + self.rng.normal(0, 0.003, self.src.shape)
        between = self.src + self.rng.normal(0, 0.03, self.src.shape)
        away = self.rng.uniform(1.0, 2.0, (300, 3))
        verts = np.concatenate([close, between, away])
        out = W.warp(verts, self.src, self.dst, smooth=0.0, near=0.02, far=0.10)
        full = W.tps_apply(W.tps_fit(self.src, self.dst), verts)
        w = W.falloff(verts, self.src, 0.02, 0.10)
        np.testing.assert_array_equal(out[-300:], away)                                 # far 以外：一個位元都不變
        np.testing.assert_allclose(out[:200], full[:200], rtol=0, atol=1e-12)           # near 以內：完全照薄板樣條走
        np.testing.assert_allclose(out, verts + w[:, None] * (full - verts), rtol=0, atol=1e-12)
        self.assertTrue(((w[200:400] > 0) & (w[200:400] < 1)).any())                    # 中間真的有只走一部分的頂點
        np.testing.assert_allclose(W.warp(verts, self.src, self.dst, smooth=0.0), full, rtol=0, atol=1e-12)      # 沒給 far：全部照走
        np.testing.assert_array_equal(W.warp(verts, self.src, self.dst, smooth=0.0, far=0.10)[-300:], away)      # 只給 far 也可以

    def test_batches_give_the_same_answer(self):
        model = W.tps_fit(self.src[:30], self.dst[:30])
        pts = self.rng.uniform(-0.2, 0.2, (45000, 3))
        whole = W.tps_apply(model, pts)                           # 超過 20000 個，自己會分三批
        np.testing.assert_allclose(whole[:1000], W.tps_apply(model, pts[:1000]), rtol=0, atol=1e-12)
        np.testing.assert_allclose(whole, W.tps_apply(model, pts, batch=4096), rtol=0, atol=1e-12)
        np.testing.assert_allclose(whole[:500], W.tps_apply(model, pts[:500], batch=7), rtol=0, atol=1e-12)
        self.assertEqual(W.tps_apply(model, np.zeros((0, 3))).shape, (0, 3))

    def test_marks_follow_the_mesh(self):
        verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1.0]])
        tri, bary = np.array([[0, 1, 2], [1, 2, 3]]), np.array([[1, 0, 0], [0.2, 0.3, 0.5]])
        marks = W.marks_on_mesh(verts, tri, bary)
        np.testing.assert_allclose(marks, [[0, 0, 0], [0.2, 0.3, 0.5]], atol=1e-15)
        np.testing.assert_allclose(W.marks_on_mesh(verts @ self.A.T + self.b, tri, bary), marks @ self.A.T + self.b, rtol=0, atol=1e-12)      # 網格變形之後再算，特徵點跟著走
        for bad in ((tri[:, :2], bary), (tri, bary[:1]), (tri + 3, bary), (tri - 5, bary)):
            with self.assertRaises(ValueError):
                W.marks_on_mesh(verts, *bad)

    def test_refuses_what_it_cannot_solve(self):
        twice = np.concatenate([self.src, self.src[:1]]), np.concatenate([self.dst, self.dst[:1]])
        broken = self.src.copy()
        broken[3, 1] = np.nan
        cases = {"同一個平面": (self.src * [1, 0, 1], self.dst), "重複": twice, "超過 2000 個": (np.zeros((2001, 3)), np.zeros((2001, 3))),
                 "NaN": (broken, self.dst), "至少要 4 個": (self.src[:3], self.dst[:3]), "數量不一樣": (self.src, self.dst[:-1]),
                 "(N,3)": (self.src[:, :2], self.dst)}
        for word, (a, b) in cases.items():
            with self.subTest(word=word), self.assertRaisesRegex(ValueError, word):
                W.tps_fit(a, b)
        with self.assertRaisesRegex(ValueError, "smooth"):
            W.tps_fit(self.src, self.dst, smooth=-1)
        W.tps_fit(*twice, smooth=1e-3)                            # 重複的點給了 smooth 就解得出來

    def test_base_mesh_follows_the_fitted_points(self):
        _, got = four()
        mesh = face(3000, seed=5)                                 # 底模上比較密的頂點
        keep = got["seen"] >= 2                                   # 只用真的解出位置的點
        out = W.warp(mesh, BASE[keep], got["points"][keep])       # 特徵點從底模的位置搬到解出來的位置，頂點跟著走
        s0, R0, t0 = F.align(TRUE, BASE)                          # 正確答案：本人，對回底模的座標
        err = np.linalg.norm(out - (s0 * person(mesh) @ R0.T + t0), axis=1) * 1000
        self.assertLess(np.median(err), 0.3)
        self.assertLess(err.max(), 2.0)


@unittest.skipUnless(np is not None, NEED)
class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)

    def write(self, names, noise=None, extra=None) -> None:
        """寫出 base_marks.json 和每張照片的特徵點檔。noise：{檔名: 雜訊}，沒列的是 0.3；extra：{檔名: 多放進 json 的欄位}。"""
        (self.d / "points").mkdir()
        (self.d / "base_marks.json").write_text(json.dumps({"marks": BASE.tolist()}), encoding="utf-8")
        shown = views(names)
        for i, n in enumerate(names):
            xy = shown[n]["xy"] if n not in (noise or {}) else views([n], noise[n], seed=50 + i)[n]["xy"]
            d = {"photo": n, "width": WIDE, "height": HIGH, "face": np.hstack([xy, np.full((len(xy), 1), 7.0)]).tolist()}      # 第三欄不會被用到
            d.update((extra or {}).get(n, {}))
            (self.d / "points" / f"{Path(n).stem}.json").write_text(json.dumps(d), encoding="utf-8")

    def main(self, *more) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = F.main(["--base", str(self.d / "base_marks.json"), "--points", str(self.d / "points"), "--out", str(self.d / "out"), *more])
        return code, out.getvalue()

    def test_save_then_load_gives_the_same(self):
        shown, got = four()
        F.save(self.d / "deep" / "out", got)                      # 資料夾不存在會自己建
        self.assertEqual(sorted(p.name for p in (self.d / "deep" / "out").iterdir()), ["cameras.json", "fit.json", "points3d.json"])
        raw = json.loads((self.d / "deep" / "out" / "cameras.json").read_text(encoding="utf-8"))
        self.assertEqual(list(raw), ["慣例", "照片"])
        self.assertIn("x_cam = R @ X_world + t", raw["慣例"])
        back = F.load(self.d / "deep" / "out")
        self.assertEqual(back["cameras"], got["cameras"])
        self.assertEqual(back["report"], got["report"])
        np.testing.assert_allclose(back["points"], got["points"], atol=1e-7)
        np.testing.assert_array_equal(back["seen"], got["seen"])
        for n, c in back["cameras"].items():                      # 讀回來的相機和點照樣對得上照片
            self.assertLess(np.median(np.linalg.norm(F.project(back["points"], c) - shown[n]["xy"], axis=1)), 0.6)

    def test_main_writes_three_files(self):
        self.write(["front.jpg", "left.jpg", "right.jpg"])
        code, said = self.main()
        self.assertEqual(code, 0, said)
        self.assertEqual(sorted(p.name for p in (self.d / "out").iterdir()), ["cameras.json", "fit.json", "points3d.json"])
        back = F.load(self.d / "out")
        self.assertEqual(sorted(back["cameras"]), ["front.jpg", "left.jpg", "right.jpg"])
        self.assertEqual(back["points"].shape, BASE.shape)
        self.assertLess(np.median(gap_mm(back["points"], TRUE)), 0.3)
        for n in back["cameras"]:
            self.assertIn(f"✓ {n}", said)
        self.assertNotIn("不可靠", said)

    def test_main_returns_1_when_a_photo_does_not_line_up(self):
        self.write(["front.jpg", "left.jpg", "right.jpg"], noise={"right.jpg": 8.0})
        code, said = self.main()
        self.assertEqual(code, 1, said)
        self.assertIn("✗ right.jpg", said)
        self.assertIn("超過 2.0 px", said)
        self.assertTrue((self.d / "out" / "cameras.json").exists())      # 結果還是有寫出來，方便看是哪裡錯

    def test_main_returns_2_when_it_cannot_start(self):
        (self.d / "points").mkdir()
        (self.d / "base_marks.json").write_text(json.dumps({"marks": BASE.tolist()}), encoding="utf-8")
        self.assertEqual(self.main()[0], 2)                       # 資料夾是空的
        short = {"photo": "front.jpg", "width": WIDE, "height": HIGH, "face": [[1.0, 2.0]] * 10}
        (self.d / "points" / "front.json").write_text(json.dumps(short), encoding="utf-8")
        code, said = self.main()
        self.assertEqual(code, 2)                                 # 點數跟底模不一樣
        self.assertIn("front.jpg", said)
        (self.d / "base_marks.json").unlink()
        self.assertEqual(self.main()[0], 2)                       # 沒有底模的特徵點
        self.assertFalse((self.d / "out").exists())

    def test_main_with_one_photo(self):
        self.write(["front.jpg"])
        code, said = self.main()
        self.assertEqual(code, 0, said)
        self.assertIn("只有一張照片", said)
        self.assertIn("估計（不可靠）", said)
        self.assertTrue(json.loads((self.d / "out" / "fit.json").read_text(encoding="utf-8"))["單張照片"])

    def test_main_uses_the_focal_length_in_the_file(self):
        self.write(["front.jpg", "left.jpg"], extra={n: {"f0": SHOTS[n]["fx"]} for n in ("front.jpg", "left.jpg")})
        code, said = self.main("--f-weight", "inf")
        self.assertEqual(code, 0, said)
        for n, c in F.load(self.d / "out")["cameras"].items():
            self.assertEqual((c["fx"], c["焦距來源"]), (SHOTS[n]["fx"], "給定"))
        self.assertNotIn("不可靠", said)


if __name__ == "__main__":
    unittest.main()
