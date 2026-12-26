"""補角度（few.py、few_geo.py）：一到十九張照片變成一圈畫面。幾何用三顆橢球拼的假人測，每個角度該看到什麼都能直接算出正確答案。
會用到顯卡的模型（量位置、畫圖、去背）都換成假的，不需要 PyTorch、模型檔或真的照片。"""
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy as np
except ImportError:
    np = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import locate

if np is not None:
    import colmap_io as C
    import few
    import few_geo as G
    from PIL import Image

BALLS = [((0.0, -0.62, 0.0), (0.10, 0.13, 0.11)), ((0.0, 0.0, 0.0), (0.22, 0.50, 0.14)), ((0.30, -0.05, -0.05), (0.05, 0.30, 0.06)), ((-0.30, -0.02, -0.02), (0.05, 0.32, 0.06))]      # 頭、身體、兩隻手（中心, 半徑），公尺，y 往下
MIDDLE = (0.0, -0.1, 0.0)


def paint(p):
    """位置 → 顏色（0 到 1）。平滑又不對稱，擺錯一點就看得出來。"""
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    return np.stack([.5 + .4 * np.sin(9 * x + 2 * y), .5 + .4 * np.sin(7 * y + 1), .5 + .4 * np.sin(11 * z + 3 * x)], -1)


def sight(cam):
    """相機看到的（顏色, 深度, 有沒有人）。深度是沿著相機前方的距離。"""
    d = cam.rays() @ cam.R
    best = np.full(d.shape[:2], np.inf)
    for c, r in BALLS:
        o, k = (cam.eye - np.array(c)) / np.array(r), d / np.array(r)
        a, b, e = (k * k).sum(-1), (k * o).sum(-1), (o * o).sum() - 1
        q = b * b - a * e
        with np.errstate(invalid="ignore", divide="ignore"):
            t = np.where(q > 0, (-b - np.sqrt(np.maximum(q, 0))) / a, np.inf)
        best = np.minimum(best, np.where(t > 0, t, np.inf))
    on = np.isfinite(best)
    z = np.where(on, best, 0.0)
    return np.where(on[..., None], paint(cam.eye + d * z[..., None]), 1.0), z, on


NEARER = ((("頭", 0, 0), ("頭", 180, 0)), (("頭", 0, 50), ("頭", 90, 0)))             # 近照：測試只畫兩輪，看得出有沒有接起來就好
CLOTHES = ((("上身", 180, 0), ("下身", 180, 0)),)


def ring(az, el=0.0, h=360, dist=3.0):
    return G.orbit(MIDDLE, dist, az, el, 0.8 * h * dist / 1.4, h * 2 // 3, h)


def view(az, el=0.0, h=360):
    cam = ring(az, el, h)
    rgb, z, on = sight(cam)
    return G.View(cam, z, on, rgb, on.astype(np.float32), f"{az}")


@unittest.skipIf(np is None, "缺 numpy")
class Camera(unittest.TestCase):
    def test_the_orbit_camera_looks_at_the_middle_and_stays_level(self):
        for az in (0, 45, -90, 180):
            for el in (0, 60):
                cam = ring(az, el)
                u, v, z = cam.see(np.array([MIDDLE]))
                self.assertAlmostEqual(float(u[0]), cam.w / 2, places=4)
                self.assertAlmostEqual(float(v[0]), cam.h / 2, places=4)
                self.assertAlmostEqual(float(z[0]), 3.0, places=5)
                self.assertAlmostEqual(float(cam.R[0, 1]), 0.0, places=9)                    # 畫面的「右邊」是水平的
                self.assertTrue(np.allclose(cam.R @ cam.R.T, np.eye(3), atol=1e-9))
                self.assertGreater(np.linalg.det(cam.R), 0.99)

    def test_turning_right_shows_the_persons_left_side_and_going_up_looks_down(self):
        self.assertGreater(ring(90).eye[0], 2.9)               # 往畫面右邊繞（人面對鏡頭，右邊是人的左手）
        self.assertLess(ring(0, 60).eye[1], -2.0)              # y 往下，所以往上抬是負的
        self.assertLess(ring(0).eye[2], -2.9)                  # 0 度就在照片那一邊

    def test_a_pixel_lifted_with_its_depth_lands_back_on_the_same_pixel(self):
        cam = ring(30, 20)
        z = np.full((cam.h, cam.w), 2.5)
        u, v, back = cam.see(cam.lift(z))
        self.assertTrue(np.allclose(u, np.arange(cam.w) + .5) and np.allclose(v, (np.arange(cam.h) + .5)[:, None]) and np.allclose(back, 2.5))

    def test_the_written_camera_is_the_one_colmap_would_read(self):
        cam, p = ring(-70, 15), np.array([[.1, -.3, .05], [-.2, .4, .1]])
        with tempfile.TemporaryDirectory() as d:
            C.write_text(Path(d), {1: cam.pinhole()}, [{"id": 1, "camera_id": 1, "name": "a.png", **cam.pose()}])
            c, im = C.read_cameras(Path(d))[1], C.read_images(Path(d))[0]
        q = p @ C.rotation(im["q"]).T + np.array(im["t"])
        u, v, _ = cam.see(p)
        self.assertTrue(np.allclose(q[:, 0] / q[:, 2] * c["fx"] + c["cx"], u) and np.allclose(q[:, 1] / q[:, 2] * c["fy"] + c["cy"], v))

    def test_the_focal_length_is_read_from_the_position_of_each_pixel(self):
        """照片沒有寫焦距時，從「每個像素在空間的哪裡」反推。裁過的照片光軸不在正中間，也要一起推出來。"""
        cam = G.Cam(np.eye(3), (0, 0, 0), 900.0, 240, 320, 100.0, 190.0)
        rng = np.random.default_rng(1)
        p = cam.lift(3 + .2 * np.sin(np.arange(240) / 30)[None] + np.zeros((320, 1))) + rng.normal(0, .001, (320, 240, 3))
        p[:20] += 1.0                                          # 有一塊量錯了也不能帶偏
        f, cx, cy = G.focal(p, np.ones((320, 240), bool))
        self.assertLess(abs(f - 900), 9)
        self.assertLess(max(abs(cx - 100), abs(cy - 190)), 3)


@unittest.skipIf(np is None, "缺 numpy")
class Turning(unittest.TestCase):
    """從看過的角度畫出沒看過的角度。"""

    def test_a_new_angle_shows_what_the_known_angles_saw(self):
        cam = ring(22, h=600)
        rgb, depth, sure, has = G.draw([view(0, h=600), view(45, h=600)], cam)
        want, z, on = sight(cam)
        good = has & on & (sure > .5)
        self.assertGreater(good.sum() / on.sum(), .8)                                         # 兩邊都看過的，中間大半都畫得出來
        self.assertLess(float(np.abs(rgb - want)[good].mean()), .012)
        self.assertLess(float(np.percentile(np.abs(depth - z)[good], 99)), .005)              # 位置差不到 5 毫米（這個距離一個像素是 2.9 毫米）

    def test_the_front_hides_what_is_behind_it(self):
        """背後那一面的點離相機比較遠，不能從前面透出來。"""
        cam = ring(0, h=600)
        rgb, depth, sure, has = G.draw([view(0, h=600), view(180, h=600), view(90, h=600)], cam)
        want, z, on = sight(cam)
        good = has & on & (sure > .5)
        self.assertLess(float(np.percentile(np.abs(depth - z)[good], 99.5)), .004)
        self.assertLess(float(np.abs(rgb - want)[good].mean()), .012)

    def test_a_point_on_the_very_edge_does_not_land_outside(self):
        """落在邊線上的點（359.9999999）換成單精度會進位成 360，變成畫面外的一格。"""
        class Edge(G.Cam):
            def see(self, p):
                x, y, z = super().see(p)
                return np.full_like(x, self.w - 1e-9), np.full_like(y, self.h - 1e-9), z
        c = ring(0)
        self.assertFalse(G.draw([view(0)], Edge(c.R, c.eye, c.f, c.w, c.h))[3].any())

    def test_a_surface_seen_from_the_side_is_not_trusted(self):
        """照片裡斜著看的地方（臉頰邊緣、身體側面）拉開來只有幾個像素，不能當成看清楚了。"""
        v = view(0)
        n = v.cam.eye - v.cam.lift(v.depth)
        self.assertGreater(float(v.trust[180, 120]), .95)                                     # 身體正中間
        edge = v.ok & (sight(v.cam)[1] > 0)
        rim = edge & (v.trust == 0)
        self.assertTrue(.03 < rim.sum() / edge.sum() < .4)
        self.assertEqual(float(v.trust[~v.ok].max()), 0.0)
        self.assertEqual(n.shape, v.cam.rays().shape)

    def test_the_far_side_is_left_for_the_painter(self):
        """只看過正面時，轉到側面：前半身是已知的，後半身要留白。"""
        cam = ring(90)
        _, _, sure, has = G.draw([view(0)], cam)
        want, z, on = sight(cam)
        back = on & (cam.lift(z)[..., 2] > .06)
        self.assertLess(float((has & (sure > .35))[back].mean()), .02)

    def test_places_no_photo_can_contain_are_background(self):
        """看過的角度都說那裡沒有人，就一定是背景；人自己的每一個像素都不能被當成背景。"""
        seen, cam = [view(0), view(90)], ring(45)
        void, on = G.empty(seen, cam, MIDDLE), sight(cam)[2]
        self.assertFalse((void & on).any())
        self.assertGreater(float(void[~on].mean()), .8)
        self.assertGreater(float(void.mean()), float(G.empty(seen[:1], cam, MIDDLE).mean()))   # 看過越多角度，知道是背景的地方越多

    def test_below_a_half_body_photo_is_unknown_not_background(self):
        """半身照的下緣把身體切掉了，再往下是「不知道」；頭頂上面是真的沒有人。"""
        whole = view(0)
        half = G.View(G.Cam(whole.cam.R, whole.cam.eye, whole.cam.f, whole.cam.w, 200, whole.cam.cx, whole.cam.cy), whole.depth[:200], whole.ok[:200], whole.image[:200], whole.alpha[:200])
        void = G.empty([half], ring(0), MIDDLE)
        self.assertFalse(void[230:, 100:140].any())
        self.assertTrue(void[:15].all())
        self.assertTrue(G.empty([whole], ring(0), MIDDLE)[-15:].all())                        # 全身照的腳底下就真的是背景


@unittest.skipIf(np is None, "缺 numpy")
class Joining(unittest.TestCase):
    """把一張一張各自量的深度，接成同一個人。"""

    def test_a_photo_taken_from_above_is_stood_upright(self):
        """手機常常由上往下拍。人是站直的，所以從身體的方向反推相機斜了幾度，後面繞的圈才會是水平的。"""
        for down in (12, -8, 0):
            cam = ring(0, down, h=480)
            _, z, on = sight(cam)
            flat = G.Cam(np.eye(3), (0, 0, 0), cam.f, cam.w, cam.h)                          # 照片自己不知道斜了
            self.assertAlmostEqual(G.tilt(flat.lift(z), on), down, delta=2.0)
            p = G.Cam(G.level(down), (0, 0, 0), cam.f, cam.w, cam.h).lift(z)[on]
            head, foot = p[p[:, 1] < np.percentile(p[:, 1], 8)], p[p[:, 1] > np.percentile(p[:, 1], 92)]
            self.assertLess(abs(float(np.median(head[:, 2]) - np.median(foot[:, 2]))), .06)

    def test_a_tilt_that_cannot_be_true_is_ignored(self):
        cam = ring(0, 55, h=480)
        _, z, on = sight(cam)
        self.assertLessEqual(abs(G.tilt(G.Cam(np.eye(3), (0, 0, 0), cam.f, cam.w, cam.h).lift(z), on)), G.MOST_TILT)

    def test_the_gap_between_known_places_is_filled_smoothly(self):
        y, x = np.mgrid[0:90, 0:130].astype(np.float32)
        want = .3 * x - .1 * y + 5
        known = (x < 12) | (x > 117) | (y < 9) | (y > 80)
        got = G.spread(np.where(known, want, 999), known)
        self.assertTrue(np.allclose(got[known], want[known], atol=1e-4))                       # 已知的不動
        self.assertLess(float(np.abs(got - want).max()), .9)                                   # 中間順順地接過去（從 5 變到 43）
        self.assertTrue(np.allclose(G.spread(np.where(known, 7.0, 0).astype(np.float32), known), 7, atol=1e-3))

    def test_nothing_known_means_nothing_to_spread(self):
        self.assertEqual(float(np.abs(G.spread(np.zeros((40, 40), np.float32), np.zeros((40, 40), bool))).max()), 0)

    def test_a_new_picture_is_fitted_onto_the_known_depth(self):
        """每張補出來的圖自己量的深度，大小和遠近都有一點差。已經知道的地方要一模一樣，其他地方順順地跟上。"""
        cam = ring(45, h=480)
        _, z, on = sight(cam)
        y, x = np.mgrid[0:cam.h, 0:cam.w]
        off = (z * .85 + .3 + .012 * np.sin(x / 60) * np.cos(y / 80)).astype(np.float32)         # 量出來的：比例、遠近都不對，還有一點彎
        both = on & (cam.lift(z)[..., 2] < -.02)                                                # 只有前面那一半是已知的
        got, far = G.fit(off, np.where(both, z, 0).astype(np.float32), both, on)
        self.assertLess(float(np.abs(got - z)[both].max()), 1e-4)
        self.assertLess(float(np.percentile(np.abs(got - z)[on & ~both], 95)), .02)
        self.assertLess(far, .02)
        wild = off.copy()
        wild[:, : cam.w // 2 - 20] += .5                                                       # 有一塊完全量錯，比例也不能被帶偏
        self.assertLess(float(np.median(np.abs(G.fit(wild, np.where(both, z, 0).astype(np.float32), both, on)[0] - z)[on & (x > cam.w // 2)])), .02)

    def test_the_rough_model_never_sticks_out_in_front_of_the_photo(self):
        """粗的側面立得太前面，從照片看會多出一個鼻子：照片量到的表面前面不可以有東西。"""
        rough = view(90)
        rough = G.View(G.Cam(rough.cam.R, rough.cam.eye + np.array([0, 0, -.05]), rough.cam.f, rough.cam.w, rough.cam.h), rough.depth, rough.ok, rough.image, rough.alpha, "粗")
        before = int((rough.trust > 0).sum())
        G.carve([rough], [view(0)])
        p = rough.cam.lift(rough.depth)[rough.trust > 0]
        want = view(0)
        x, y, z = want.cam.see(p)
        on = want.ok[y.astype(int), x.astype(int)]
        self.assertGreater(float((z[on] - want.depth[y[on].astype(int), x[on].astype(int)]).min()), -.0081)
        self.assertTrue(.3 < (rough.trust > 0).sum() / before < .95)

    def test_a_point_floating_in_front_of_a_photo_is_dropped_and_good_ones_stay(self):
        """從側面猜的深度，換到照片一看浮在空氣裡：那些點不要。擺對的不能被誤刪。"""
        good, side = view(0), view(90)
        z = good.depth.copy()
        z[100:200, 100:140] -= .35                                                             # 胸口猜到前面 35 公分的空氣裡
        bad = G.View(good.cam, z, good.ok, good.image, good.alpha, "錯")
        G.carve([bad], [side])
        self.assertLess(float((bad.trust[110:190, 108:132] > 0).mean()), .02)
        whole = view(45)
        before = (whole.trust > 0).sum()
        G.carve([whole], [view(0), view(90)])
        self.assertGreater((whole.trust > 0).sum() / before, .97)

    def test_a_shoe_measured_as_a_wall_is_put_back_on_the_ground(self):
        """量深度的模型把鞋子下緣量近了五公分：鞋尖翹起來、突出側面圖。修完要踩在地上，腿和身體一點都不動。"""
        boxes = [((-.05, .42, -.16), (.05, .50, .12)), ((-.04, .0, .0), (.04, .45, .10))]                  # 鞋子、小腿（最小的角, 最大的角）

        def seen(az):
            cam = G.orbit(MIDDLE, 3.0, az, 0, 1000, 240, 480)
            way, best = cam.rays() @ cam.R, np.full((480, 240), np.inf)
            for lo, hi in boxes:
                with np.errstate(divide="ignore", invalid="ignore"):
                    a, b = (np.array(lo) - cam.eye) / way, (np.array(hi) - cam.eye) / way
                near, far = np.minimum(a, b).max(-1), np.maximum(a, b).min(-1)
                best = np.where(near < far, np.minimum(best, near), best)
            on = np.isfinite(best)
            return cam, np.where(on, best, 3.0).astype(np.float32), on
        make = lambda cam, z, on: G.View(cam, z, on, np.ones((*on.shape, 3)), on.astype(np.float32))          # noqa: E731
        sides, (cam, z, on) = [make(*seen(az)) for az in (90, -90)], seen(0)
        y = cam.lift(z)[..., 1]
        wrong = z - .05 * np.clip(1 - (.50 - y) / .045, 0, 1) - .03 * (y < .1)                             # 腿的上半截也突出三公分，但那不歸這一步管
        got = G.plant(make(cam, wrong.astype(np.float32), on), .50, sides)
        foot, inner = on & (y > .46), G.shrink(on, 3)
        self.assertGreater(float(np.abs(wrong - z)[foot].max()), .04)
        self.assertLess(float(np.abs(got.depth - z)[foot & inner].max()), .012)
        self.assertTrue(np.array_equal(got.depth[on & (y < .38)], wrong.astype(np.float32)[on & (y < .38)]))
        same = make(cam, z, on)
        self.assertLess(float(np.abs(G.plant(same, .50, sides).depth - z)[on].max()), .012)                 # 本來就對的，幾乎不動
        self.assertIs(G.plant(same, .90, sides), same)                                                     # 最低的地方離地很遠：沒拍到腳

    def test_the_brightness_of_a_painted_picture_follows_the_known_part(self):
        """畫出來的整張偏亮：跟已經知道的地方比，差多少就整張調回來，細節不動。"""
        y, x = np.mgrid[0:240, 0:120].astype(np.float32)
        true = np.repeat((.5 + .1 * np.sin(x / 2))[..., None], 3, -1)
        both, area = x < 50, np.ones((240, 120), bool)
        got = true + .08
        got = got + few.tint(np.where(both[..., None], true, 0) - got, both, area)
        self.assertLess(float(np.abs(got - true).mean()), .012)
        self.assertEqual(float(np.abs(few.tint(true, np.zeros_like(both), area)).max()), 0.0)


@unittest.skipIf(np is None, "缺 numpy")
class Outline(unittest.TestCase):
    """合成的皮從照片那裡看過去，要跟照片裡的人一樣寬。照片只有一張，補出來的有十幾張，不能照人數多的。"""
    OTHERS = 45, -45, 90, -90, 135, -135, 180

    def skin(self, photo, others, extra=(), cell=.009):
        """photo、others：照片裡的人、補出來那幾張裡的人（BALLS 那種格式）。"""
        with mock.patch.dict(globals(), BALLS=photo):
            front = view(0)
        with mock.patch.dict(globals(), BALLS=others):
            made = [view(az) for az in self.OTHERS]
        made = [G.View(v.cam, v.depth, v.ok, v.image, v.alpha, v.name, .8) for v in made]
        return G.Skin([front, *extra, *made], cell), front

    def off(self, skin, v):
        """皮的輪廓離照片的輪廓幾個像素：（中間值, 95% 的都在這以內）。"""
        q, _ = G.rim(skin.depth(v.cam)[1].astype(np.float32))
        near = np.abs(G.margin(v.alpha, 30))[q[:, 1].astype(int), q[:, 0].astype(int)]
        return float(np.median(near)), float(np.percentile(near, 95))

    def test_a_thinner_or_fatter_crowd_does_not_change_the_photo_side(self):
        for k in (.88, 1.12):
            other = [(c, (r[0] * k, r[1], r[2])) for c, r in BALLS]
            half, most = self.off(*self.skin(BALLS, other))
            self.assertLess(half, .8, k)
            self.assertLess(most, 1.6, k)

    def test_what_was_already_right_stays_as_it_was(self):
        """本來就對的，推了也不能變形：每個角度的深度都跟正確答案一樣。"""
        skin, front = self.skin(BALLS, BALLS)
        for az in (0, 60, 90, 180):
            cam = ring(az)
            z, on = skin.depth(cam)
            _, want, has = sight(cam)
            inner = G.shrink(on & has, 4)
            self.assertLess(float(np.percentile(np.abs(z - want)[inner], 95)), .008, az)

    def test_a_finger_only_the_photo_shows_is_kept(self):
        """補出來的每一張都少了一根細細的東西，照片裡有：皮上要有，而且在照片量到的深度。"""
        stick = ((.12, -.62, .0), (.10, .02, .02))
        skin, front = self.skin([*BALLS, stick], BALLS, cell=.006)
        z, on = skin.depth(front.cam)
        x, y, _ = front.cam.see(np.array([.17, -.62, -.02]))
        at = np.s_[int(y) - 2:int(y) + 3, int(x) - 8:int(x) + 5]
        self.assertGreater(float(on[at].mean()), .9)
        self.assertLess(float(np.abs(z[at][on[at]] - front.depth[at][on[at]]).max()), .02)
        self.assertLess(self.off(skin, front)[1], 1.6)

    def test_a_second_photo_that_stops_at_the_waist_does_not_cut_the_body(self):
        """第二張照片只拍到腰：腰以下它沒看到，不是說那裡沒有人。"""
        side, line = view(90), 190
        below = np.arange(side.cam.h)[:, None] >= line
        half = G.View(side.cam, side.depth, side.ok & ~below, side.image, side.alpha * ~below, "半身", blind=below & np.ones_like(side.ok))
        skin, front = self.skin(BALLS, BALLS, [half])
        z, on = skin.depth(ring(0))
        inner = G.shrink(sight(ring(0))[2], 3)
        self.assertGreater(float(on[inner].mean()), .995)


@unittest.skipIf(np is None, "缺 numpy")
class Honest(unittest.TestCase):
    """照片拍得到的地方，成品要跟照片一樣；繪圖模型只准補照片看不到的細節。"""

    def test_from_the_photos_own_place_everything_is_the_photos_colour(self):
        """其他角度畫出來的顏色不一樣：從照片那裡看過去，連斜斜看到的邊緣都要是照片的顏色。"""
        front, cam = view(0), ring(0)
        other = [G.View(v.cam, v.depth, v.ok, 1 - v.image, v.alpha, v.name, .8) for v in (view(a) for a in (45, -45, 90, -90, 180))]
        with mock.patch.object(G, "FINE", 1):
            skin = G.Skin([front, *other], .009)
            got = G.photo(skin, [[front], other], cam)
            away = G.photo(skin, [[front], other], ring(40))
        inner = G.shrink(front.alpha > .5, 1)
        self.assertLess(float(np.percentile(np.abs(got - front.image)[inner].max(-1), 99)), .03)
        want, _, on = sight(ring(40))
        self.assertGreater(float((np.abs(away - want)[G.shrink(on, 3)].max(-1) > .1).mean()), .1)          # 轉開以後，照片斜斜看到的那幾條就不用照片的
        near = lambda v, cam: float(G.beside(v, cam, np.array([MIDDLE]))[0])          # noqa: E731
        self.assertEqual([near(front, ring(a)) for a in (0, 3, 20)], [1, 1, 0])
        self.assertTrue(0 < near(front, ring(8)) < 1)
        self.assertEqual(near(other[0], other[0].cam), 0)                                                    # 補出來的圖沒有這個待遇

    def test_what_the_photo_saw_at_a_slant_is_not_stretched_over_the_side(self):
        """照片斜斜拍到的地方，轉到側面看會被拉長好幾倍，變成一片糊的：不能當成看清楚了，要留給繪圖模型畫。沒拉長的照樣算照片的。"""
        front, cam = view(0), ring(90)
        _, _, sure, has = G.Skin([front, *(G.View(v.cam, v.depth, v.ok, v.image, v.alpha, v.name, .8) for v in (view(a) for a in (90, -90, 180)))], .009).draw([front], cam)
        _, z, on = sight(cam)
        p, n = cam.lift(z), G.normals(cam.lift(z), cam.eye)[0]
        square = lambda eye: np.abs((n * (eye - p)).sum(-1)) / np.maximum(np.linalg.norm(eye - p, axis=-1), 1e-6)          # noqa: E731
        long, clean = square(cam.eye) / np.maximum(square(front.cam.eye), 1e-3), G.shrink(on, 3) & (p[..., 2] < -.01)
        pulled = clean & (long > 1.8) & (long < 2.6)                                               # 這一段最看得出來：拉得更長的，照片自己就已經不信了
        self.assertGreater(int(pulled.sum()), 300)
        self.assertLess(float((has & (sure > .1))[pulled].mean()), .12)
        self.assertGreater(float((has & (sure > .3))[clean & (long < 1.1) & (square(front.cam.eye) > .5)].mean()), .7)
        with mock.patch.object(G, "STRETCH", (1e3, 2e3)):                                          # 不管拉長的話，同一塊會有一大片被當成看清楚了
            _, _, sure, has = G.Skin([front, *(G.View(v.cam, v.depth, v.ok, v.image, v.alpha, v.name, .8) for v in (view(a) for a in (90, -90, 180)))], .009).draw([front], cam)
        self.assertGreater(float((has & (sure > .1))[pulled].mean()), .2)

    def faces(self, n=320):
        """（真的樣子, 畫出來的樣子）：畫出來的眼睛往外挪了 4 個像素、整張亮一點，但是有很細的紋路。"""
        y, x = np.mgrid[:n, :n].astype(np.float32)
        spot = lambda a, b, r: np.exp(-((x - a) ** 2 + (y - b) ** 2) / (2 * r * r))          # noqa: E731
        face = lambda d: .6 - .4 * spot(110 - d, 130, 9) - .4 * spot(210 + d, 130, 9) - .3 * spot(160, 230, 22) + .05 * np.sin(x / 11) * np.sin(y / 13)          # noqa: E731
        fine = .06 * np.sin(x * 1.4) * np.sin(y * 1.3)
        return tuple(np.repeat(np.clip(a, 0, 1)[..., None], 3, -1).astype(np.float32) for a in (face(0), face(4) * .9 + .1 + fine))

    def test_small_shifts_are_found_and_flat_places_stay(self):
        true, made = self.faces()
        area = np.ones(true.shape[:2], np.float32)
        f = G.drawn_to(G.blur(made, 2), G.blur(true, 1), area, 12)
        self.assertLess(abs(float(f[130, 110, 0]) + 4), 1.2)
        self.assertLess(abs(float(f[130, 210, 0]) - 4), 1.2)
        self.assertEqual(float(np.abs(G.drawn_to(true, true, area, 12)).max()), 0)
        area[:, :160] = 0
        self.assertLess(float(np.abs(G.drawn_to(G.blur(made, 2), G.blur(true, 1), area, 12)[:, :120]).max()), .05)

    def test_what_the_photo_shows_is_put_back_and_the_finer_detail_stays(self):
        true, made = self.faces()
        n, look = len(true), G.enlarge(G.enlarge(G.blur(true, 1.6), 80, 80), 320, 320)                       # 照片的一個像素是近照的 4 個像素
        clear = np.ones((n, n), np.float32)
        clear[:, 270:] = 0                                                                                     # 右邊那一條照片沒拍到
        job = {"true": (look, clear, 4.0), "cam": G.Cam(np.eye(3), (0, 0, 0), 2000, n, n), "depth": np.ones((n, n), np.float32), "solid": np.ones((n, n), bool)}
        got, _, how = few.honest(job, made, np.ones((n, n), np.float32))
        seen = np.s_[20:300, 20:250]
        before, after = (float(np.abs(G.blur(a, 2) - look)[seen].mean()) for a in (made, got))
        self.assertGreater(before, .03)
        self.assertLess(after, .006)
        eye = np.s_[118:142, 98:122]
        self.assertLess(float(np.abs(G.blur(got, 2) - look)[eye].max()), .05)                                 # 眼睛回到照片的位置，沒有兩個影子
        rough = lambda a: float((a - G.blur(a, 2))[seen].std())          # noqa: E731
        self.assertGreater(rough(got), .8 * rough(made))
        self.assertLess(float(np.abs(got - made)[:, 290:].max()), .02)
        self.assertTrue(how["顏色_階"][0] > 5 and how["挪_毫米"][1] > .8, how)
        on = np.zeros((n, n), np.float32)
        on[:, 60:240] = 1                                                                                      # 人只有中間那一塊，外面是灰的背景；照片那邊外面什麼都沒有（黑的）
        got, _, _ = few.honest({**job, "true": (look * on[..., None], clear * on, 4.0)}, made * on[..., None] + .5 * (1 - on[..., None]), on)
        self.assertLess(float(np.abs(G.blur(got, 2) - look)[60:260, 66:234].mean()), .01)
        self.assertLess(float(np.abs(got - .5)[:, :60].max()), .02)                                           # 背景沒有沾到人，也沒有多一條黑線
        self.assertLess(abs(float((got - look)[60:260, 60:63].mean())), .02)
        far = np.roll(on, 5, 1)                                                                                # 整個人被畫偏了 5 個像素：內容推回去，輪廓也要跟著推，不然邊緣會露出一條背景（這裡是白的）
        got, seen, _ = few.honest({**job, "true": (look * on[..., None], clear * on, 4.0)}, np.roll(made, 5, 1) * far[..., None] + 1 - far[..., None], far)
        self.assertLess(float(got[60:260][seen[60:260] > .9].max()), .85)
        self.assertGreater(float((seen[60:260, 150:] > .5).sum(1).mean()), 80)
        self.assertEqual(few.honest({**job, "true": None}, made, clear), (made, clear, None))
        self.assertIsNone(few.honest({**job, "true": (look, clear * 0, 4.0)}, made, clear)[2])

    def test_background_colour_leaves_the_hair_and_the_strands_stay(self):
        """草地前面的髮絲：外緣半透明的那一圈，綠色要拿掉，一根一根的紋路要留著。知道答案的合成圖。"""
        y, x = np.mgrid[:400, :300].astype(np.float32)
        hair = np.clip(.18 + (.08 * np.sin(x + 6 * np.sin(y / 40)) + .05 * np.sin(x * .37 + y / 25))[..., None] * np.array([1, .8, .7], np.float32), 0, 1)
        alpha = np.clip(1.4 - np.abs(x - 150) / 90 + .25 * np.sin(x * 1.7 + y / 9), 0, 1)
        grass = np.stack([.2 + y / 2000, .35 + x / 1500, .1 + 0 * x], -1)
        photo = hair * alpha[..., None] + grass * (1 - alpha[..., None])
        got, rim = G.tidy(photo, alpha), (alpha > .4) & (alpha < .97)
        off = lambda a: float(np.abs(G.blur((a - hair) * rim[..., None], 4) / np.maximum(G.blur(rim.astype(np.float32), 4), .05)[..., None])[rim].mean() * 255)          # noqa: E731
        self.assertGreater(off(photo), 10)
        self.assertLess(off(got), 2)
        p, q = ((a - G.blur(a, 3))[rim].ravel() for a in (hair, got))
        self.assertGreater(float(p @ q / (p @ p)), .8)
        self.assertLess(float((q - p).std() * 255), 3)
        np.testing.assert_array_equal(got[alpha > .998], photo[alpha > .998].astype(np.float32))              # 整個是人的地方一個像素都不改
        np.testing.assert_array_equal(G.tidy(got, alpha * 0), got)                                             # 沒有人就照原樣

    def test_the_outline_seen_from_the_side_is_left_to_the_painter(self):
        """側臉的輪廓在照片裡很清楚，貼到側面的位置卻是靠估出來的深度，會把嘴唇切平：那一條不換成照片的。從照片自己那裡看，邊緣也算照片的。"""
        front = view(0)
        skin = G.Skin([front, *(G.View(v.cam, v.depth, v.ok, v.image, v.alpha, v.name, .8) for v in (view(a) for a in (90, -90, 180)))], .009)
        for cam, least, most, inner in ((ring(90), 0, .25, 0), (ring(45), 0, .4, .4), (front.cam, .75, 1, .75)):
            j = few.half_done(skin, [front], [[front]], cam, 0, 0, .5, [], "頭", [front])
            clear, on = j["true"][1], j["solid"]
            seen = skin.draw([front], cam)[2] > .5
            rim = on & ~G.shrink(on, 3) & seen                                                                # 照片拍得很清楚、又在這個角度的輪廓上
            self.assertGreater(int(rim.sum()), 100)
            self.assertTrue(least <= float(clear[rim].mean()) <= most, float(clear[rim].mean()))
            self.assertGreater(float(clear[G.shrink(on, 6) & seen].mean()), inner)                            # 斜前方：裡面那一大片照樣換回照片的


@unittest.skipIf(np is None, "缺 numpy")
class Placing(unittest.TestCase):
    """一張照片是從哪裡拍的。"""

    def test_a_photo_finds_its_own_place_around_the_person(self):
        """只知道大概從哪個方向拍（差 25 度）、不知道相機斜了幾度、量出來的大小差 4%，也要對到原本的位置。"""
        cam = ring(40, 8)
        rgb, z, on = sight(cam)
        own = G.View(G.Cam(np.eye(3), (0, 0, 0), cam.f, cam.w, cam.h), z * 1.04, on, rgb, on.astype(np.float32), "照片")
        v, got = few.join(G.draw, [view(a) for a in (0, 90, 180, -90)], own, [15, 65], False)
        self.assertLess(float(np.linalg.norm(v.cam.eye - cam.eye)), .01)
        self.assertGreater(float(np.trace(v.cam.R @ cam.R.T)), 1 + 2 * math.cos(math.radians(.3)))
        self.assertAlmostEqual(got["az"], 40, delta=.3)
        self.assertGreater(got["重疊"], .9)
        self.assertGreater(got["貼合"], .95)

    def test_a_wrong_depth_does_not_change_the_size_of_the_person(self):
        """照片量出來的厚薄差很多（少了四成）的時候，只貼表面會把人放大 3%，頭頂就高出三、四公分。照輪廓再對一次就不會。"""
        cam = ring(0, 6)
        rgb, z, on = sight(cam)
        flat = np.where(on, np.median(z[on]) + .6 * (z - np.median(z[on])), 0)
        own = G.View(G.Cam(np.eye(3), (0, 0, 0), cam.f, cam.w, cam.h), flat, on, rgb, on.astype(np.float32), "照片")
        v, got = few.join(G.draw, [view(a) for a in (0, 90, 180, -90)], own, [0], False)
        c = v.cam
        a, b = (np.flatnonzero(m.any(1)) for m in (sight(G.Cam(c.R, c.eye, c.f, c.w, c.h, c.cx, c.cy))[2], on))
        self.assertLessEqual(max(abs(int(a[0] - b[0])), abs(int(a[-1] - b[-1]))), 1)
        self.assertGreater(got["重疊"], .94)
        self.assertGreater(got["貼合"], .9)

    def test_two_pictures_are_laid_on_top_of_each_other(self):
        """人在圖裡大一點、偏一點，要說得出大多少、偏多少；手擺得不一樣也不會被帶偏。"""
        one = sight(ring(0))[0].astype(np.float32)
        for other in (BALLS, BALLS[:3] + [((-0.42, -0.30, -0.02), (0.22, 0.05, 0.06))]):
            with mock.patch.object(sys.modules[__name__], "BALLS", other):
                far = G.orbit(MIDDLE, 3.0 * 1.06, 0, 0, ring(0).f, 240, 360, 120 + 4, 180 - 6)
                two = sight(far)[0].astype(np.float32)
            grow, x, y = G.overlay(one, two, np.ones((360, 240), np.float32), (120, 180))
            self.assertAlmostEqual(grow, 1 / 1.06, delta=.006)
            self.assertLess(math.hypot(x - 4, y + 6), .6)

    def test_a_picture_drawn_too_small_is_put_back_onto_its_base(self):
        """畫好的人小了 2.5%、偏了幾個像素：每一輪都這樣，疊七輪頭頂就少 7 公分。搬回去之後要跟底圖疊在一起；根本畫成別的樣子的就不動它。"""
        cam = ring(60, 0, 300)
        base, _, on = sight(cam)
        job, h, w = {"base": base.astype(np.float32), "solid": on, "paper": 1.0}, *on.shape
        small, alpha = G.shifted(base, .975, 3, -2, (w / 2, h / 2), 1.0), G.shifted(on.astype(np.float32), .975, 3, -2, (w / 2, h / 2), 0.0)
        image, a, far = few.seat(job, small, alpha)
        self.assertGreater(far, 3)
        self.assertGreater(((a > .5) & on).sum() / ((a > .5) | on).sum(), .985)
        self.assertLess(np.abs(image - base)[G.shrink(on, 3)].mean(), .012)
        other = sight(ring(240, 0, 300))[0].astype(np.float32)[:, ::-1]
        self.assertLess(few.seat(job, other, on[:, ::-1].astype(np.float32))[2], .08 * h)

    def test_the_small_copy_the_painter_looks_at_has_the_same_proportions(self):
        """底圖縮小給繪圖模型看。高度被壓扁 3%，畫出來的人就矮 3%。"""
        from few_net import Painter
        for w, h in few.SIZES:
            a, b = Painter.size(Image.new("L", (w, h)), 800)
            self.assertLess(abs(b / a / (h / w) - 1), .003, (w, h))
            self.assertEqual((a % 32, b % 32, w % 32, h % 32), (0, 0, 0, 0))
        im = Painter.fit(Image.fromarray(np.tile(np.arange(100, dtype=np.uint8), (200, 1))), 64, 64)          # 長寬比差很多的就切掉一點，不壓扁
        self.assertEqual(im.size, (64, 64))
        self.assertLess(abs(int(np.asarray(im)[0, -1]) - 98), 3)

    def test_the_background_colour_is_not_the_colour_of_anything_worn(self):
        """整個人只有鞋子是白的，配白背景，鞋子會跟背景一起被去掉。"""
        def dressed(*bands):
            im, a = np.full((240, 80, 3), .3, np.float32), np.zeros((240, 80), np.float32)
            a[20:220, 20:60] = 1
            for i, c in enumerate(bands):
                im[20 + i * 20:40 + i * 20, 20:60] = c
            return few.paper_for(im, a)
        dark = (.1, .1, .3)
        self.assertEqual(dressed(*[dark] * 9, (.95, .95, .95)), "medium grey")
        self.assertEqual(dressed(*[dark] * 9, (.5, .5, .5)), "white")

    def test_another_pose_is_not_forced_in(self):
        """手舉起來的那一張跟主要那張不是同一個姿勢，要看得出來對不上。"""
        with mock.patch.object(sys.modules[__name__], "BALLS", BALLS[:2] + [((0.42, -0.55, -0.05), (0.30, 0.06, 0.06))]):
            rgb, z, on = sight(ring(0))
        own = G.View(G.Cam(np.eye(3), (0, 0, 0), ring(0).f, 240, 360), z, on, rgb, on.astype(np.float32), "照片")
        _, got = few.join(G.draw, [view(a) for a in (0, 90, 180, -90)], own, [0], False)
        self.assertFalse(got["重疊"] >= few.ALIKE[0] and got["貼合"] >= few.ALIKE[1] and got["顏色差"] <= few.ALIKE[2])

    def test_every_angle_fits_the_whole_person_in_the_frame(self):
        stand = few.Stand([view(a) for a in (0, 90, 180, -90)], ring(0).eye)
        for az in range(0, 360, 30):
            on = sight(stand.cam(az))[2]
            y, x = np.nonzero(on)
            self.assertTrue(y.min() > 0 and y.max() < stand.h - 1 and x.min() > 0 and x.max() < stand.w - 1, az)
            self.assertGreater((y.max() - y.min()) / stand.h, .8)
        self.assertEqual((stand.w % 32, stand.h % 32), (0, 0))

    def test_a_half_body_photo_never_shows_where_it_was_cut(self):
        """半身照：每個角度的畫面下緣都要還在身體上，不能露出一截斷掉的身體。"""
        half = []
        for a in (0, 90, 180, -90):
            v = view(a)
            half.append(G.View(v.cam, v.depth, v.ok & (v.cam.lift(v.depth)[..., 1] < .1), v.image, v.alpha))
        stand = few.Stand(half, ring(0).eye, cut=True)
        for az in range(0, 360, 45):
            _, z, on = sight(stand.cam(az))
            low = stand.cam(az).lift(z)[-1][on[-1]]
            self.assertTrue(on[-1].any() and low[:, 1].max() < .1, az)
            self.assertGreater(int(np.nonzero(on)[0].min()), 0)


class Toy:
    """假的模型：去背看顏色，深度和畫圖直接算出正確答案。"""
    draw = staticmethod(G.draw) if np is not None else None
    skin = staticmethod(lambda views, cell, box=None: G.Skin(views, 5 * cell, box))          # 假人沒有細節，格子大一點就快很多

    def __init__(self, photos):
        self.cams, self.order, self.at = dict(photos), [], {}

    def cut(self, ims, boxes=None):
        self.order = [self.cams.get(im.tobytes()) for im in ims]
        return [None if c is None else (np.asarray(im, np.float32) / 255 < .985).any(-1).astype(np.float32) for im, c in zip(ims, self.order)]

    def place(self, jobs):
        out = []
        for (im, box), cam in zip(jobs, [c for c in self.order if c is not None]):
            k = (box[2] - box[0]) / 192
            part = G.Cam(np.eye(3), (0, 0, 0), cam.f / k, 192, 256, (cam.cx - box[0]) / k, (cam.cy - box[1]) / k)
            _, z, on = sight(G.Cam(cam.R, cam.eye, part.f, 192, 256, part.cx, part.cy))
            out.append(part.lift(np.where(on, z, np.median(z[on]))).astype(np.float32))
        return out

    def tell(self, items, choices):
        az = [math.degrees(math.atan2(-c.R[2][0], c.R[2][2])) for c in self.order if c is not None]
        return np.stack([np.eye(8)[round(a / 45) % 8] for a in az])

    def read(self, items):
        self.asked = getattr(self, "asked", []) + items
        return items

    def paint(self, jobs):
        out = []
        for j in jobs:
            if "base" not in j:                                          # 四面圖：四個人各自一塊
                cams = [ring(a, 0, 960) for a in (0, 90, 180, -90)]
                parts = [sight(c)[0][:, 64:576] for c in cams]
                self.sheet = [G.Cam(c.R, c.eye, c.f, 512, 960, c.cx - 64, c.cy) for c in cams]
                out.append(np.concatenate(parts, 1).astype(np.float32))
            else:
                cam = self.at[id(j["base"])][0]
                w, h = j["w"], j["h"]
                out.append(G.shifted(sight(cam)[0], .975, 0, 0, (w / 2, h / 2), 1.0))          # 真的繪圖模型也會把人畫小一點
                self.cams[Image.fromarray((out[-1] * 255 + .5).astype(np.uint8)).tobytes()] = cam
        return out


def figures(nets, sheet):
    """四面圖切開來的四個人，並讓假的模型記得每一張的相機。"""
    out = [Image.fromarray((p * 255 + .5).astype(np.uint8)) for p in np.split(sheet, 4, 1)]
    nets.cams.update({im.tobytes(): c for im, c in zip(out, nets.sheet)})
    return out


@unittest.skipIf(np is None, "缺 numpy")
class Whole(unittest.TestCase):
    """整條走一次：照片進去，一圈畫面、相機、起始點、對照表出來。"""

    def run_it(self, *angles, extra=(), nearer=NEARER, then=lambda a: None):
        shots = {}
        for i, (az, el) in enumerate(angles):
            cam = ring(az, el, 480)
            shots[f"p{i:02d}.png"] = (Image.fromarray((sight(cam)[0] * 255 + .5).astype(np.uint8)), cam)
        nets, said, real = Toy({im.tobytes(): c for im, c in shots.values()}), [], few.half_done
        self.jobs, self.cams = [], {}

        def spy(skin, views, layers, cam, *k):
            # 對好的 3D 跟假人的座標差一個小小的移動和比例，用第一張照片的相機換回來
            j = real(skin, views, layers, cam, *k)
            nets.at[id(j["base"])] = back(cam, a, shots[a.used[0][0]][1]), j["base"]
            self.jobs.append((j["name"], float((~j["free"] & j["solid"]).sum() / j["solid"].sum())))
            self.cams[j["name"]] = cam
            return j
        photos = [(n, im) for n, (im, _) in shots.items()] + list(extra)
        a = few.Around(photos, nets, say=said.append)
        with mock.patch.object(few, "SIZES", ((160, 288), (192, 256), (224, 224))), mock.patch.object(G, "FINE", 1), mock.patch.object(few, "FOLLOW", (.7, .2)), mock.patch.object(few, "half_done", spy), mock.patch.object(few, "figures", lambda s: figures(nets, s)):
            a.go(nearer=nearer)
            then(a)
        return a, shots, said

    def test_one_photo_becomes_a_ring_that_shows_the_same_person(self):
        many = []

        def one_more(a):                                                                           # 有一個角度怎麼畫都不照底圖：不用它，但是要說出來
            many.extend([len(a.views), len(a.missed)])
            with mock.patch.object(few, "follows", lambda *k: (.5, 0.0)):
                a.turn([("", 135, 0)])
        a, shots, said = self.run_it((0, 6), nearer=NEARER + CLOTHES, then=one_more)
        self.assertEqual([u[0] for u in a.used], ["p00.png"])
        self.assertTrue(any("靠近再畫：上身，背面；下身，背面" in t for t in said), said)
        self.assertEqual({k: len(v) for k, v in a.near.items()}, {"頭": 3, "上身": 1, "下身": 1})      # 正面照片自己就夠清楚，不用畫
        pinned = {name: much for name, much in self.jobs if name.startswith("頭")}
        self.assertEqual([k.replace("-", "+") for k in list(pinned)[1:]], ["頭+180_+00", "頭+000_+50", "頭+090_+00"])
        self.assertLess(np.linalg.norm(self.cams[list(pinned)[0]].eye - a.views[0].cam.eye), .001)  # 頭的正面站在照片原本拍的地方，等於照片放大
        self.assertEqual(len(a.mine([("頭", 90, 0), ("頭", 0, 50), ("上身", 0, 0), ("下身", 180, 0)])), 1)       # 離照片太遠的不換；一張照片在每一段只換一個
        self.assertEqual(list(pinned.values())[1], 0)                                              # 背面沒有照片拍到，第一輪整張重畫
        self.assertGreater(min(list(pinned.values())[2:]), .1)                                     # 第二輪接著第一輪：畫過的釘住，不會一張有耳朵、一張沒有
        self.assertEqual((many, len(a.missed), a.missed[0]["where"]), ([len(a.views), 0], 1, "左後方 135 度"))
        self.assertIn("只重疊 50%", a.missed[0]["why"])
        with tempfile.TemporaryDirectory() as d:
            few.hand_in(Path(d), a, 8)
            self.assertEqual(few.json.loads((Path(d) / "missed.json").read_text(encoding="utf-8")), a.missed)
            with Image.open(Path(d) / "sheet.jpg") as im:                                          # 左起照片、去背以後、四面圖，一樣高
                self.assertEqual(im.size, (a.sheet.shape[1], 960))
                wide = (im.width - 4 * 512 - 2 * 30) // 2
                got = np.asarray(im, np.float32) / 255
            self.assertLess(float(np.abs(got[:, :wide] - got[:, wide + 30:2 * wide + 30])[got[:, :wide].min(-1) < .9].mean()), .02)           # 人在兩張一樣
            self.assertAlmostEqual(float(got[5, wide + 35].mean()), .5, delta=.02)                  # 去背以後的底是灰的
            sp = Path(d) / "sparse" / "0"
            cams, ims, table = C.read_cameras(sp), C.read_images(sp), few.json.loads((Path(d) / "anchors.json").read_text(encoding="utf-8"))
            self.assertEqual(table, [{"photo": "p00.png", "frame": "photo_00.png"}])
            self.assertEqual({i["name"] for i in ims}, {f.name for f in (Path(d) / "images").glob("*.png")})
            self.assertEqual(len(ims), 8 + 6 + 4 + 4 + 1)                                         # 整個人、頭、上身、下身各一圈，加照片自己
            self.assertGreater(len(C.read_points(sp)[0]), 5000)
            for i in ims:
                got = np.asarray(Image.open(Path(d) / "images" / i["name"]), np.float32) / 255
                self.assertEqual(got.shape[2], 3 if i["name"].startswith("photo") else 4)          # 補出來的自己帶著輪廓；照片還是照片
                got = got[..., :3] * got[..., 3:] + 1 - got[..., 3:] if got.shape[2] == 4 else got
                c = cams[i["camera_id"]]
                self.assertEqual(got.shape[:2], (c["h"], c["w"]))
                if not i["name"].startswith("photo"):
                    R = C.rotation(i["q"])
                    want, _, on = sight(back(G.Cam(R, -R.T @ np.array(i["t"]), c["fx"], c["w"], c["h"], c["cx"], c["cy"]), a, shots["p00.png"][1]))
                    solid = G.shrink(on, 4)
                    self.assertLess(float(np.abs(got - want)[solid].mean()), .03, i["name"])
                    self.assertLess(float((got[~G.pool(on, 4)] < .9).any(-1).mean()), .01, i["name"])

    def test_a_side_photo_and_a_back_photo_are_placed_and_a_photo_of_nobody_is_not(self):
        empty = Image.new("RGB", (64, 64), "white")
        with mock.patch.object(few, "FINER", 99):                                                # 當成照片都不夠細：近照每一張都要畫，畫完換回照片的樣子
            a, shots, said = self.run_it((180, 0), (10, 4), (95, 0), extra=[("p03.png", empty)])
        self.assertEqual(len(a.near["頭"]), 4)
        self.assertTrue(any(b["where"].startswith("頭，左前方 1") for b in a.beauty), a.beauty)      # 頭的正面站在那張照片拍的地方，左前方 10 度
        self.assertTrue(any("已經換回照片的" in t for t in said), said)
        self.assertEqual(a.used[0][0], "p01.png")                                               # 最正面的當主要那一張，不是第一張
        self.assertEqual({u[0] for u in a.used}, {"p00.png", "p01.png", "p02.png"})
        self.assertEqual(a.unused, [("p03.png", "照片裡找不到人")])
        true = {n: c for n, (_, c) in shots.items()}
        for name, _, cam in a.used:                                                             # 相機三公尺遠，差不到 3 度；拿它看假人，跟照片裡的輪廓疊得起來
            c, t = back(cam, a, true["p01.png"]), true[name]
            self.assertLess(float(np.linalg.norm(c.eye - t.eye)), .15, name)
            p, q = sight(G.Cam(c.R, c.eye, c.f, t.w, t.h, c.cx, c.cy))[2], sight(t)[2]
            self.assertGreater(float((p & q).sum() / (p | q).sum()), .77, name)

    def test_an_angle_painted_the_wrong_way_round_is_painted_again(self):
        """背後那幾張偶爾會畫成正面：跟底圖一比就知道，換一個種子重畫；一直畫錯就不用那個角度。"""
        cam, wrong = ring(180), ring(0)
        job = {"base": sight(cam)[0].astype(np.float32), "solid": sight(cam)[2]}
        for c, good in ((cam, True), (wrong, False)):
            rgb, _, on = sight(c)
            lap, off = few.follows(job, rgb.astype(np.float32), on.astype(np.float32))
            self.assertEqual(lap >= few.FOLLOW[0] and off <= few.FOLLOW[1], good, (lap, off))

    def test_the_sheet_is_cut_between_the_people_even_when_they_wear_white(self):
        sheet = np.ones((200, 800, 3), np.float32)
        for i, x in enumerate((70, 330, 500, 690)):
            sheet[20:190, x - 45:x + 45] = .97                                                     # 白衣服，跟背景只差一點點
            sheet[20:50, x - 12:x + 12] = .2                                                       # 頭髮
        got = few.figures(sheet)
        self.assertEqual(len(got), 4)
        for im in got:
            a = np.asarray(im, np.float32) / 255
            self.assertAlmostEqual(float((a.min(-1) < .985).any(0).sum()), 90, delta=2)
            self.assertAlmostEqual(float((a.min(-1) < .5).any(0).sum()), 24, delta=1)

    def test_nobody_in_any_photo_is_said_out_loud(self):
        with self.assertRaisesRegex(SystemExit, "找不到人"):
            few.Around([("p00.png", Image.new("RGB", (64, 64), "white"))], Toy({}), say=lambda t: None).go()

    def test_angles_are_named_from_the_persons_own_left_and_right(self):
        self.assertEqual([few.where(a) for a in (0, 45, 90, -135, 180, -178, 270)], ["正面", "左前方 45 度", "左側 90 度", "右後方 135 度", "背面", "背面", "右側 90 度"])
        self.assertEqual([few.where(-45, "頭"), few.where(180, "頭", 50), few.where(0, "頭", -30), few.where(180, "上身")], ["頭，右前方 45 度", "頭頂，從背面上面看", "下巴，從正面下面看", "上身，背面"])

    def test_the_ring_goes_all_the_way_round(self):
        for n in (8, 28, 48):
            r = few.ring(n)
            self.assertEqual(len(r), n)
            flat = sorted(az % 360 for az, el in r if el == 0)
            self.assertLess(max(b - a for a, b in zip(flat, flat[1:] + [flat[0] + 360])), 361 / (n - n // 3))
            top = few.ring(n, above=n // 4)
            self.assertEqual((len(top), sum(el == 45 for _, el in top)), (n, n // 4))                # 從很上面看的那幾張，頭頂才看得到


def back(cam, a, true):
    """對好的座標裡的相機，換回假人自己的座標。用主要那張照片比：同一台相機在兩邊的位置，和照片裡的人在兩邊各離多遠。"""
    mine, v = a.used[0][2], a.views[0]
    _, z, on = sight(G.Cam(true.R, true.eye, v.cam.f, v.cam.w, v.cam.h, v.cam.cx, v.cam.cy))
    s, Q = float(np.median((z / v.depth)[on & v.ok])), true.R.T @ mine.R
    return G.Cam(cam.R @ Q.T, true.eye + s * Q @ (cam.eye - mine.eye), cam.f, cam.w, cam.h, cam.cx, cam.cy)


TINY = r"""
import os, sys, tempfile, time, types
import numpy as np, torch
torch.bfloat16 = torch.float32                                       # 對答案要準，不要被四捨五入蓋掉
sys.path.insert(0, sys.argv[1])
import few_net as N
from diffusers import FlowMatchEulerDiscreteScheduler as Clock, QwenImage21Transformer2DModel as Net
N.DEVICE, N.STEPS, N._up, N._free, N._left = "cpu", 6, lambda net, room: None, lambda: None, lambda: 0
torch.manual_seed(0)
net, modes = Net(attention_head_dim=16, axes_dims_rope=[4, 6, 6], context_in_dim=32, in_channels=64, num_attention_heads=2, num_layers=2, out_channels=64, patch_size=1, mlp_ratio=3, causal_condition=True).eval(), []
run = net.forward
net.forward = lambda **k: modes.append(k["kv_cache_mode"]) or run(**k)
p = object.__new__(N.Painter)
p.vae, p.say, p.fixed, p.until, p.took = types.SimpleNamespace(cpu=lambda: None), print, None, float("inf"), 0.0
p.clock = Clock(shift_terminal=.02, use_dynamic_shifting=True, base_shift=.5, max_shift=.9, base_image_seq_len=256, max_image_seq_len=8192)
base = torch.randn(1, 24, 64)
p._encode, p._decode = lambda im, w, h: base, lambda x, w, h: x.numpy()
free = np.zeros((64, 96), bool); free[:, 48:] = True                 # 右半邊自己畫，左半邊釘在底圖上
mask = torch.tensor([[0, 0, 1, 1, 1, 1, 0, 1, 1, 1, 1, 0]], dtype=torch.bool)
def go(gb, words, **more):
    p.net, N.spare_memory_gb = net, lambda: gb
    modes.clear()
    return p.paint([{"read": {"words": words, "mask": mask, "shapes": [(1, 4, 4), (1, 4, 4)], "refs": [refs[:, :16], refs[:, 16:]]}, "w": 96, "h": 64, "seed": 3, **more}])[0], list(modes)
refs, words, other = torch.randn(1, 32, 64), torch.randn(1, 12, 32), torch.randn(1, 12, 32)
(kept, a), (every, b) = go(99, words), go(0, words)
assert a == ["extract"] + ["cached"] * 5 and b == [None] * 6, (a, b)
assert np.abs(kept - every).max() < 1e-4 < 1e-3 < np.abs(kept - go(99, other)[0]).max()
left = np.arange(24).reshape(4, 6)[:, :3].ravel(); right = np.setdiff1d(np.arange(24), left)
told = {"base": np.zeros((64, 96, 3), np.float32), "free": free}
held, loose = go(99, words, **told)[0], go(99, words, **told, loose=.7)[0]
gap = lambda x, at: np.abs(x - base.numpy())[0, at].max()
assert gap(held, left) < 1e-5 < .1 < gap(held, right) and gap(loose, left) > .01, (gap(held, left), gap(held, right), gap(loose, left))
with tempfile.TemporaryDirectory() as d:                             # 畫好的記下來：第二次不用模型也拿得到同一張；時間不夠就不開始畫
    f = os.path.join(d, "a.npy")
    one, two = go(99, words, kept=f), go(99, words, kept=f)
    assert len(one[1]) == 6 and two[1] == [] and np.array_equal(one[0], two[0]) and p.took > 0, (one[1], two[1])
    p.until = time.monotonic() + 10
    assert np.array_equal(go(99, words, kept=f)[0], one[0])
    try:
        go(99, words, kept=f + "b")
        raise SystemExit("時間不夠還是畫了")
    except N.Later:
        assert os.listdir(d) == ["a.npy"]
    p.until = float("inf")
s = p.levels(4624)
assert len(s) == 7 and s[0] == 1 and abs(s[-2] - .02) < 1e-6 and s[-1] == 0 and all(x > y for x, y in zip(s, s[1:])), s
p.clock, p.fixed = Clock(), [1.0, .9, .4]
assert np.allclose(p.levels(4624), [1, .9, .4, 0]), p.levels(4624)
print("ok")
"""


class Standing:
    """假的相機架：只記得自己是哪一段的。"""
    def head(self, views):
        return "頭", len(views)

    def band(self, views, lo, hi):
        return lo, len(views)


class Halfway(unittest.TestCase):
    """顯卡一次最多借一小時：做不完先停，下一次接著做。"""
    def test_it_goes_on_from_the_step_where_it_stopped(self):
        from few_net import Later
        did, stop = [], None

        class Quick(few.Around):
            def look(self):
                did.append("看")
                self.shots = [{"az": 10.0, "cut": False}]

            def start(self):
                did.append("起")
                self.rough, self.views, self.stand = ["粗"], ["照片"], Standing()

            def turn(self, todo):
                if len(did) == stop:
                    raise Later
                did.append([k[:3] for k in todo])
                (self.near.setdefault(todo[0][0], []) if todo[0][0] else self.views).append(len(did))

            def mine(self, spots):
                return {}
        whole = Quick([], None, say=lambda t: None).go()
        steps, know = list(did), lambda a: (a.views, a.near, a.close, a.done)                      # noqa: E731
        self.assertEqual(len(steps), 2 + len(few.ROUNDS) + len(few.NEARER))
        for at in range(2, len(steps)):
            with tempfile.TemporaryDirectory() as d:
                did.clear()
                stop = at
                self.assertRaises(Later, Quick([], None, say=lambda t: None, kept=Path(d)).go)
                self.assertEqual(did, steps[:at])
                said, stop = [], None
                b = Quick([], None, say=said.append, kept=Path(d)).go()
                self.assertEqual((did, know(b)), (steps, know(whole)), at)                          # 每一步只做一次，知道的東西跟一次做完一樣
                self.assertIn(f"進度 {at + 1}/", said[1])                                              # 網頁上的進度從停下來的那一步接著算

    def test_a_picture_that_was_already_painted_is_not_read_again(self):
        asked, painted = [], []
        nets = mock.Mock(read=lambda items: asked.append(list(items)) or [f"讀了{t}" for t in items], paint=lambda jobs: painted.append(jobs) or [None] * len(jobs))
        with tempfile.TemporaryDirectory() as d:
            a = few.Around([], nets, kept=Path(d))
            jobs = [{"text": "甲", "name": "+045_+00", "w": 16, "h": 32}, {"text": "乙", "name": "-045_+00", "w": 16, "h": 32}]
            a.slot("+045_+00", 1).write_bytes(b"")
            a.paint(jobs, 1)
            self.assertEqual((asked, [j.get("read") for j in painted[0]]), ([["乙"]], [None, "讀了乙"]))
            a.paint(jobs, 2)                                                                       # 畫錯了換一個種子：沒讀過的才補讀
            self.assertEqual((asked[1:], [j["read"] for j in painted[1]], painted[1][0]["kept"].name), ([["甲"]], ["讀了甲", "讀了乙"], "+045_+00_2.npy"))

    def test_another_photo_or_setting_starts_over(self):
        with tempfile.TemporaryDirectory() as d:
            photo = Path(d) / "p00.png"
            photo.write_bytes(b"1")
            shelf = lambda *k: few.shelf(Path(d), [photo], *k)                                     # noqa: E731
            (shelf(1, "全身") / "state.pkl").write_bytes(b"x")
            self.assertTrue((shelf(1, "全身") / "state.pkl").exists())
            self.assertFalse((shelf(2, "全身") / "state.pkl").exists())
            (shelf(2, "全身") / "state.pkl").write_bytes(b"x")
            photo.write_bytes(b"2")
            self.assertFalse((shelf(2, "全身") / "state.pkl").exists())


class Paint(unittest.TestCase):
    @unittest.skipUnless(locate.torch_python(), "這台沒有 PyTorch")
    def test_keeping_the_prompt_changes_nothing_and_the_photo_stays_pinned(self):
        """真的 PyTorch、很小的假模型：提示詞只算一次跟每一步都算，畫出來一樣；釘住的地方不變；步數照模型自己的規定。"""
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "OMNIS"))}
        done = subprocess.run([locate.torch_python(), "-X", "utf8", "-c", TINY, str(Path(few.__file__).parent)], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        self.assertEqual((done.returncode, done.stdout.strip()[-2:]), (0, "ok"), done.stderr[-1500:])



@unittest.skipIf(np is None, "缺 numpy")
class Memory(unittest.TestCase):
    """畫到一半記憶體不夠：放掉暫存再試，不是整件停掉。"""

    def go(self, *errors):
        import few_net as N
        left, tries, said, cleaned = list(errors), [], [], []

        def work(n):
            tries.append(n)
            if left:
                raise left.pop(0)
            return "畫好了"
        with mock.patch.object(N.time, "sleep"):
            return N.patient(work, lambda: cleaned.append(1), said.append), tries, said, len(cleaned)

    def test_short_of_memory_waits_and_tries_again(self):
        got, tries, said, cleaned = self.go(RuntimeError("CUDA error: out of memory\nmore"), MemoryError())
        self.assertEqual((got, tries, cleaned), ("畫好了", [0, 1, 2], 2))
        self.assertIn("CUDA error: out of memory", said[0])

    def test_three_times_is_enough_and_other_errors_stop_at_once(self):
        with self.assertRaisesRegex(RuntimeError, "not enough memory"):
            self.go(*[RuntimeError("DefaultCPUAllocator: not enough memory")] * 3)
        with self.assertRaisesRegex(RuntimeError, "size mismatch"):
            self.go(RuntimeError("size mismatch"))


if __name__ == "__main__":
    unittest.main()
