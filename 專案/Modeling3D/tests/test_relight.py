"""估光（relight.py）：自己打光、自己畫照片，看解不解得回來。不用顯卡。"""
import sys
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError:
    np = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

if np is not None:
    import few_geo as G
    import relight as R
    from test_mesh import ball

SKIN, HAND = (.52, .34, .25), (.38, .22, .15)          # 兩個部位本來的顏色（線性）


class Solid:
    """few_geo.Skin 裡 sky() 用得到的部分。"""
    def __init__(self, far, lo, cell):
        self.far, self.n, self.lo, self.cell, self.lib = far.reshape(-1), far.shape, lo, cell, G.Numpy


@unittest.skipIf(np is None, "缺 numpy")
class Sky(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.n = R.around(300).astype(np.float32)
        cls.p = cls.n * .1

    def test_the_lamps_are_the_ones_blender_uses_and_an_open_ball_gets_the_light_it_faces(self):
        from light_fit import directions
        d, a = directions(R.LAMPS), R.around(R.LAMPS)
        self.assertTrue(np.allclose(a[:, 1], -d[:, 2]) and np.allclose(a[:, 0], d[:, 0]) and np.allclose(a[:, 2], d[:, 1]))
        lit = R.sky(Solid(*ball(n=40, cell=.008, r=.1)), self.p, self.n)
        self.assertEqual(lit.shape, (300, R.LAMPS))
        self.assertAlmostEqual(float(lit.max()), .93, delta=.05)                                       # 正對著一盞柔光：大約是 1
        face = self.n @ a.T.astype(np.float32)
        self.assertLess(lit[face < -.45].max(), .02)                                                   # 背對的燈照不到
        self.assertLess(np.abs(lit - np.clip(face, 0, None))[np.abs(face) > .5].max(), .12)

    def test_something_in_the_way_casts_a_shadow(self):
        roof = lambda p, d: np.minimum(d, np.maximum(np.abs(p[..., 1] + .16) - .01, np.abs(p[..., [0, 2]]).max(-1) - .15))          # noqa: E731
        open_, shut = (R.sky(Solid(*ball(n=52, cell=.008, r=.1, more=m)), self.p, self.n) for m in (lambda p, d: d, roof))
        up = R.around(R.LAMPS)[:, 1].argmin()                                                          # 正上方那一盞（y 往下）
        top = self.n[:, 1] < -.8
        self.assertGreater(open_[top, up].min(), .6)
        self.assertLess(shut[top, up].max(), .15)
        low = self.n[:, 1] > .8
        self.assertLess(np.abs(shut - open_)[low].max(), .05)                                          # 下面不受影響


@unittest.skipIf(np is None, "缺 numpy")
class Lamps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.n = R.around(6000).astype(np.float32)
        cls.lit = np.clip(cls.n @ R.around(R.LAMPS).T.astype(np.float32), 0, None)
        rng, a = np.random.default_rng(3), R.around(R.LAMPS)
        cls.true = .06 + .9 * np.exp(-((a - (.5, -.6, -.62)) ** 2).sum(1) / .5)                        # 右上前方一大片光
        cls.light = cls.lit @ cls.true
        cls.part = np.where(np.arange(6000) % 4 == 0, 2, 0)                                            # 四分之一是手，跟臉一樣各種方向都有
        cls.seen = np.clip(-cls.n[:, 2] * 2, 0, 1)                                                     # 照片只拍到正面
        cls.color = np.where((cls.part == 2)[:, None], HAND, SKIN) * cls.light[:, None] / np.percentile(cls.light, 99) * rng.normal(1, .03, (6000, 1))

    def test_light_and_the_colour_of_each_part_come_back(self):
        x, tone = R.lamps(self.lit, self.color, self.part, self.seen)
        front = self.seen > .5
        got = (self.lit @ x)[front]
        k = self.light[front] / np.median(self.light[front] / got)
        self.assertLess(np.median(np.abs(got / k - 1)), .03)
        self.assertLess(np.percentile(np.abs(got - k), 95), .06 * k.max())                             # 暗的那一側也不會差太多
        self.assertTrue(np.allclose(np.array(tone[2]) / tone[0], np.array(HAND) / SKIN, rtol=.05))     # 兩個部位的差別留著，不會拉成一樣
        self.assertTrue(np.allclose(np.array(tone[0]) / tone[0][0], np.array(SKIN) / SKIN[0], rtol=.03))          # 光是白的：偏紅的留在膚色裡

    def test_highlights_and_eyebrows_do_not_change_the_light(self):
        color, spot = self.color.copy(), np.random.default_rng(1).random(6000)
        color[spot < .08] *= 1.6                                                                       # 反光
        color[spot > .92] *= .3                                                                        # 眉毛、鬍子
        a, b = (self.lit @ R.lamps(self.lit, c, self.part, self.seen)[0] for c in (self.color, np.clip(color, 0, 1)))
        self.assertLess(np.median(np.abs(a / b - 1)[self.seen > .5]), .04)

    def test_taking_the_light_out_leaves_one_even_colour(self):
        x, tone = R.lamps(self.lit, self.color, self.part, self.seen)
        front = (self.seen > .5) & (self.part == 0) & (self.lit @ x > .3 * R.BRIGHT)
        got = R.to_linear(R.plain(R.to_srgb(self.color), self.lit @ x))[front]
        self.assertLess(got.std(0).max() / got.mean(), .08)
        self.assertGreater(self.color[front].std(0).max() / self.color[front].mean(), .2)              # 拿掉以前亮暗差很多
        self.assertTrue(np.allclose(got.mean(0), tone[0], rtol=.05))
        self.assertAlmostEqual(np.percentile((self.lit @ x)[(self.seen > .3) & (self.part >= 0)], 95), R.BRIGHT, delta=.05)      # 照得最亮的地方

    def test_no_skin_to_measure_is_said_plainly(self):
        with self.assertRaisesRegex(ValueError, "估不出光"):
            R.lamps(self.lit, self.color, np.full(6000, -1), self.seen)


if __name__ == "__main__":
    unittest.main()
