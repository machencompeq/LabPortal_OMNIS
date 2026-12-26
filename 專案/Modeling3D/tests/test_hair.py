"""頭髮（hair.py）：用一顆畫了經線的球測，每一點的髮絲該往哪裡走都算得出來。不用顯卡。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    import scipy  # noqa: F401
except ImportError:
    np = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

if np is not None:
    import few_geo as G
    import hair as H
    import mesh as M

R, LOW = .11, .03          # 球的半徑；y 比這小（比較高）的地方是頭髮


def shot(az, el=0.0, rank=1.0, size=384):
    """拍那顆球：亮暗一條一條的，從頭頂往下，像分開的髮絲。"""
    cam = G.orbit((0, 0, 0), 1.0, az, el, 1275, size, size)
    way = cam.rays() @ cam.R
    way /= np.linalg.norm(way, axis=-1, keepdims=True)
    b = way @ cam.eye
    d = b * b - (cam.eye @ cam.eye - R * R)
    on = d > 0
    p = np.where(on[..., None], cam.eye + way * (-b - np.sqrt(np.maximum(d, 0)))[..., None], [0, 0, 1.])
    light = .35 + .12 * np.sin(90 * np.arctan2(p[..., 0], p[..., 2])) + .1 * p[..., 1] / R           # 再加上大片的明暗
    return G.View(cam, np.where(on, (p - cam.eye) @ cam.R[2], 1.0), on, np.where(on[..., None], light[..., None], 1.0) * np.ones(3), on.astype(np.float32), f"{az}_{el}", rank)


def down(p):
    """經線的方向：沿著球面往下。"""
    n = p / np.linalg.norm(p, axis=1, keepdims=True)
    return M.unit(np.array([[0, 1., 0]]) - n[:, 1:2] * n)


@unittest.skipIf(np is None, "缺 numpy 或 scipy")
class Grain(unittest.TestCase):
    def test_it_reads_the_way_the_lines_run_and_is_unsure_where_there_are_none(self):
        y, x = np.mgrid[:160, :200].astype(np.float32)
        for deg in (0, 25, 90, 140):
            a = np.radians(deg)
            image = .4 + .1 * np.sin((-np.sin(a) * x + np.cos(a) * y) * 2 * np.pi / 7) + .002 * x      # 線往 deg 度走，旁邊再加一片漸層
            image[:, 120:] = .4 + .002 * x[:, 120:]                                                    # 右邊沒有線
            c, s, clear = np.moveaxis(H.grain(np.repeat(image[..., None], 3, -1), np.ones_like(image)), -1, 0)
            got = np.degrees(np.arctan2(s, c) / 2)[30:-30, 30:90]
            self.assertLess(np.abs((got - deg + 90) % 180 - 90).max(), 3, deg)
            self.assertGreater(clear[30:-30, 30:90].min(), .8)
            self.assertLess(clear[30:-30, 150:180].max(), .05)

    def test_the_outline_of_the_person_is_not_a_line(self):
        image, alpha = np.full((120, 120, 3), .2, np.float32), np.zeros((120, 120), np.float32)
        alpha[:, 40:] = 1
        image[:, :40] = 1                                                                              # 背景是白的
        self.assertLess(H.grain(image, alpha)[..., 2].max(), .05)


@unittest.skipIf(np is None, "缺 numpy 或 scipy")
class Strands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        shots = [shot(0), *(shot(a, e, .8) for a, e in ((90, 0), (180, 0), (-90, 0), (0, 55), (180, 55)))]
        skin = G.Skin(shots, .004, (np.full(3, -.13), np.full(3, .13)))
        v, cls.q = M.whole(*M.surface(skin.far.reshape(skin.n), skin.lo, skin.cell))
        cls.v = M.polish(skin, v, cls.q)
        cls.kind = np.where(cls.v[:, 1] < LOW, H.HAIR, 0)
        cls.t, cls.clear = H.flow(skin, shots, cls.v, cls.q, cls.v, cls.kind == H.HAIR)
        cls.got = H.strands(cls.v, cls.q, cls.kind, cls.t, 1000)
        cls.first = np.cumsum(cls.got["sizes"]) - cls.got["sizes"]

    def test_every_place_knows_which_way_the_hair_runs(self):
        on = (self.kind == H.HAIR) & (self.v[:, 1] > -.085)                                            # 最頂端的線擠在一起，看不清楚
        off = np.degrees(np.arccos(np.clip(np.abs((self.t * down(self.v)).sum(1)), 0, 1)))[on]
        self.assertLess(np.median(off), 4)
        self.assertLess(np.percentile(off, 95), 15)
        self.assertTrue((self.t[self.kind != H.HAIR] == 0).all())
        self.assertLess(np.abs((self.t * M.facing(self.v, self.q)[1]).sum(1)).max(), 1e-3)             # 貼著表面

    def test_strands_run_from_the_crown_down_and_stop_where_the_hair_ends(self):
        g, first = self.got, self.first
        self.assertGreater(len(g["sizes"]), 900)
        self.assertEqual((g["sizes"].sum(), len(g["radius"]), len(g["at"])), (len(g["points"]),) * 3)
        last = first + g["sizes"] - 1
        self.assertGreater((g["points"][first, 1] < g["points"][last, 1]).mean(), .97)                  # 髮根在上面
        self.assertLess(g["points"][:, 1].max(), LOW + .015)
        self.assertGreater(np.median(g["points"][last, 1]), LOW - .02)                                  # 大多長到頭髮的下緣
        r = np.linalg.norm(g["points"], axis=1) - R
        self.assertLess(r.max(), .016)
        self.assertGreater(r.min(), -H.DEEP[1] * 1.5 - .004)
        self.assertGreater((r < 0).mean(), .85)

    def test_a_strand_follows_its_line_and_does_not_jump(self):
        g = self.got
        step = np.linalg.norm(np.diff(g["points"], axis=0), axis=1)
        inside = np.ones(len(step), bool)
        inside[self.first[1:] - 1] = False
        self.assertLess(step[inside].max(), 2.5 * H.STEP)
        turn, spread = np.arctan2(g["points"][:, 0], g["points"][:, 2]), []
        for i in range(len(g["sizes"])):
            y, a = (k[self.first[i]:][:g["sizes"][i]] for k in (g["points"][:, 1], turn))
            self.assertLess(min(y[0], y[-1]) - y.min(), H.OVER + .015)                                  # 不會翻過頭頂，從兩側都垂下來
            spread += [np.ptp(np.unwrap(a[8:]))] if len(a) > 20 else []                                 # 頭頂附近方位角沒有意義
        self.assertLess(np.percentile(spread, 90), .4)

    def test_strands_get_thin_at_the_tip_and_the_same_seed_gives_the_same_hair(self):
        g, last = self.got, self.first + self.got["sizes"] - 1
        self.assertLess(np.median(g["radius"][last] / g["radius"][self.first]), .2)
        again = H.strands(self.v, self.q, self.kind, self.t, 1000)
        self.assertTrue(all((again[k] == g[k]).all() for k in g))

    def test_a_bald_head_has_no_hair(self):
        self.assertEqual(len(H.strands(self.v, self.q, np.zeros(len(self.v)), self.t, 100)["sizes"]), 0)

    def test_the_command_writes_the_colour_of_every_point(self):
        with tempfile.TemporaryDirectory() as t:
            rgb = np.clip(self.v * 3 + .5, 0, 1).astype(np.float32)
            np.savez(Path(t, "person.npz"), v=self.v, q=self.q, kind=self.kind, flow=self.t, rgb=rgb)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(H.main(["--mesh", str(Path(t, "person.npz")), "--out", str(Path(t, "hair.npz")), "--many", "300"]), 0)
            with np.load(Path(t, "hair.npz")) as z:
                self.assertEqual(sorted(z.files), ["at", "points", "radius", "rgb", "sizes"])
                self.assertLess(np.abs(z["rgb"] - np.clip(z["points"] * 3 + .5, 0, 1)).max(), .08)


if __name__ == "__main__":
    unittest.main()
