"""皮變成網格（mesh.py）：形狀用算得出正確答案的球和假人測，貼圖用「位置決定顏色」的假人測，每一格該是什麼顏色都知道。不用顯卡。"""
import contextlib
import io
import json
import pickle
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

if np is not None:
    import few_geo as G
    import mesh as M
    from test_few import BALLS, paint, view


def ball(n=40, cell=.01, middle=(0, 0, 0), r=.12, more=lambda p, d: d):
    """一顆球的「離表面多遠」（以 REACH 格為 1）。"""
    lo = np.full(3, -n * cell / 2)
    p = lo + (np.stack(np.meshgrid(*[np.arange(n)] * 3, indexing="ij"), -1) + .5) * cell
    return np.clip(more(p, np.linalg.norm(p - middle, axis=-1) - r) / (G.REACH * cell), -1, 1).astype(np.float32), lo, cell


def outside(p):
    """離假人（四顆橢球）的表面大約幾公尺：在外面是正的。"""
    return np.min([(np.linalg.norm((p - c) / r, axis=1) - 1) * min(r) for c, r in ((np.array(c), np.array(r)) for c, r in BALLS)], axis=0)


def edges(q):
    """每一條邊被幾個面共用。"""
    return np.unique(np.sort(M.sides(q), 1), axis=0, return_counts=True)[1]


def at(image, uv):
    """貼圖上（橫、直，單位是格）的顏色，旁邊四格照距離平均：Blender 也是這樣拿的。"""
    x, y = uv[:, 0] - .5, uv[:, 1] - .5
    i, j = np.floor(y).astype(int), np.floor(x).astype(int)
    s, t = (y - i)[:, None], (x - j)[:, None]
    return (image[i, j] * (1 - t) + image[i, j + 1] * t) * (1 - s) + (image[i + 1, j] * (1 - t) + image[i + 1, j + 1] * t) * s


@unittest.skipIf(np is None, "缺 numpy")
class Shape(unittest.TestCase):
    def test_a_ball_becomes_one_closed_surface_facing_out(self):
        far, lo, cell = ball()
        v, q = M.surface(far, lo, cell)
        r = np.linalg.norm(v, axis=1)
        self.assertLess(np.abs(r - .12).max(), .15 * cell)
        self.assertTrue((edges(q) == 2).all())                 # 每條邊剛好兩個面：沒有洞、沒有多出來的面
        self.assertEqual(len(v) - len(q), 2)                   # 頂點 − 邊 + 面 = 2：就是一顆球，沒有把手
        n, _ = M.facing(v, q)
        mid = v[q].mean(1)
        self.assertGreater(((n * mid).sum(1) / np.linalg.norm(mid, axis=1)).min(), .9)

    def test_chips_floating_beside_and_holes_inside_are_dropped(self):
        def more(p, d):
            chip, hole = np.linalg.norm(p - [.17, .17, 0], axis=-1) - .012, .05 - np.linalg.norm(p, axis=-1)
            return np.maximum(np.minimum(d, chip), hole)
        far, lo, cell = ball(more=more)
        v, q = M.surface(far, lo, cell)
        a, b = M.whole(v, q)
        self.assertLess(len(b), len(q))
        self.assertLess(np.abs(np.linalg.norm(a, axis=1) - .12).max(), .15 * cell)      # 只剩外面那一層
        self.assertTrue((edges(b) == 2).all())
        self.assertEqual(len(np.unique(b)), len(a))            # 沒有多餘的頂點

    def test_polishing_puts_the_points_on_the_surface_and_spreads_them_evenly(self):
        skin = G.Skin([view(a) for a in (0, 90, 180, -90)], .012)
        v, q = M.whole(*M.surface(skin.far.reshape(skin.n), skin.lo, skin.cell))
        w = M.polish(skin, v, q)
        spread = lambda v: (lambda s: s.std() / s.mean())(np.linalg.norm(v[M.sides(q)[:, 0]] - v[M.sides(q)[:, 1]], axis=1))          # noqa: E731
        self.assertLess(spread(w), .8 * spread(v))
        self.assertLess(np.percentile(np.abs(skin.value(w)) * G.REACH * skin.cell, 99), .02 * skin.cell)
        self.assertLess(np.median(np.abs(outside(w))), .004)


def dent(n):
    """球面上每個方向的起伏：上下 2.5 公釐，一個波大約 4 公分。"""
    return .0025 * np.sin(n[..., 0] * 18) * np.cos(n[..., 1] * 16)


def bumpy(p, r=.11):
    """（離有起伏的球面多遠, 那裡朝哪邊）。"""
    far = lambda p: (lambda k: k - r - dent(p / k[..., None]))(np.linalg.norm(p, axis=-1))          # noqa: E731
    n = np.stack([far(p + e) - far(p - e) for e in np.eye(3) * 1e-4], -1)
    return far(p), n / np.linalg.norm(n, axis=-1, keepdims=True)


def smooth_shot(az, el=0.0, rank=1.0, r=.11, size=224):
    """拍那顆有起伏的球：深度是平滑的（量深度的模型看不到細的）、法線是準的。回傳（圖, 法線）。"""
    cam = G.orbit((0, 0, 0), 1.2, az, el, 900, size, size)
    way = cam.rays() @ cam.R
    way /= np.linalg.norm(way, axis=-1, keepdims=True)
    b = way @ cam.eye
    d = b * b - (cam.eye @ cam.eye - r * r)
    on, t = d > 0, -b - np.sqrt(np.maximum(d, 0))
    p = np.where(on[..., None], cam.eye + way * t[..., None], [0, 0, 1.])
    n = np.where(on[..., None], bumpy(p)[1] @ cam.R.T, [0, 0, -1.])
    z = np.where(on, (p - cam.eye) @ cam.R[2], 1.2)
    return G.View(cam, z, on, np.repeat(on[..., None] * .5, 3, -1), on.astype(np.float32), f"{az}_{el}", rank), n


@unittest.skipIf(np is None, "缺 numpy")
class Relief(unittest.TestCase):
    """法線看得到的細起伏要做進網格。"""

    @classmethod
    def setUpClass(cls):
        far, lo, cell = ball(n=66, cell=.004, r=.11)
        cls.v, cls.q = M.surface(far, lo, cell)
        cls.off = staticmethod(lambda v: float(np.sqrt(np.mean(bumpy(v)[0] ** 2))) * 1000)             # 公釐

    def test_small_bumps_come_from_the_normals_and_the_big_shape_stays(self):
        want, sure = bumpy(self.v)[1], np.ones(len(self.v))
        w = M.relief(self.v, self.q, want, sure)
        self.assertGreater(self.off(self.v), 1.0)
        self.assertLess(self.off(w), .5)
        lean = M.unit(self.v + .06 * np.array([1, 0, 0]))                                               # 法線整片歪十幾度：大範圍的形狀照原本的
        self.assertLess(np.abs(np.linalg.norm(M.relief(self.v, self.q, lean, sure), axis=1) - .11).max(), .004)

    def test_where_no_picture_is_sure_nothing_moves(self):
        sure = (self.v[:, 2] < -.03).astype(float)
        w = M.relief(self.v, self.q, bumpy(self.v)[1], sure)
        self.assertLess(np.abs(w - self.v)[self.v[:, 2] > .02].max(), .0004)
        self.assertLess(self.off(w[self.v[:, 2] < -.05]), .5)

    def test_a_wrong_normal_cannot_move_the_surface_far(self):
        want = bumpy(self.v)[1]
        want[self.v[:, 2] < -.09] = M.unit(np.array([[.8, 0, -.6]]))
        self.assertLess(np.linalg.norm(M.relief(self.v, self.q, want, np.ones(len(self.v))) - self.v, axis=1).max(), M.RELIEF * 1.01)

    def test_the_normals_of_every_picture_end_up_in_the_mesh_the_photo_first(self):
        shots = [smooth_shot(0), *(smooth_shot(a, e, .8) for a, e in ((90, 0), (180, 0), (-90, 0), (0, 70), (0, -70)))]
        views, ways = [v for v, _ in shots], {v.name: n for v, n in shots}
        for v in views[1:]:                                                                             # 補出來的每一張，五官都挪了位置
            ways[v.name] = np.roll(ways[v.name], 6, 1)
        box = np.full(3, -.13), np.full(3, .13)
        skin = G.Skin(views, .004, box)
        plain, done = (M.make(skin, [views[:1], views[1:]], 256, w)["v"] for w in (None, ways))
        front = plain[:, 2] < -.08
        self.assertGreater(self.off(plain[front]), 1.0)
        self.assertLess(self.off(done[front]), .55)                                                     # 照片看得到的那一面聽照片的

    def test_a_place_pushed_in_deep_still_takes_the_colour_of_the_photo(self):
        shot = smooth_shot(0)[0]
        shot.image[...] = (.8, .4, .2)
        skin = G.Skin([shot], .004, (np.full(3, -.13), np.full(3, .13)))
        p, n = np.array([[0, 0, -.11]], np.float32), np.array([[0, 0, -1]], np.float32)
        deep = p + [0, 0, .010]                                                                         # 鼻孔裡面，推進去一公分
        self.assertFalse(skin.shade([shot], deep.astype(np.float32), n, 400)[2][0])
        color, _, has = skin.shade([shot], deep.astype(np.float32), n, 400, p)
        self.assertTrue(has[0])
        self.assertLess(np.abs(color[0] - (.8, .4, .2)).max(), .01)


@unittest.skipIf(np is None, "缺 numpy")
class Finer(unittest.TestCase):
    """臉切細、旁邊不切：還是同一張封閉的網格。"""

    @classmethod
    def setUpClass(cls):
        cls.v, cls.q = M.surface(*ball(n=30, cell=.012))
        cls.on = (cls.v[cls.q][:, :, 1] < -.05).all(1)

    def solid(self, v, q):
        """每條邊兩個面（三角形重複的那個角不算），圍起來的體積跟球一樣，全部朝外。"""
        line = M.sides(q)
        line = np.sort(line[line[:, 0] != line[:, 1]], 1)
        self.assertTrue((np.unique(line, axis=0, return_counts=True)[1] == 2).all())
        self.assertEqual(len(np.unique(q)), len(v))
        a, b, c, d = (v[q[:, k]].astype(float) for k in range(4))
        self.assertAlmostEqual(float(((a * np.cross(b, c)).sum(1) + (a * np.cross(c, d)).sum(1)).sum() / 6), 4 / 3 * np.pi * .12 ** 3, delta=2e-4)
        n, mid = M.facing(v, q)[0], v[q].mean(1)
        self.assertGreater(((n * mid).sum(1) / np.linalg.norm(mid, axis=1)).min(), .85)

    def test_splitting_part_of_it_leaves_no_crack(self):
        q, grow = M.split(len(self.v), self.q, self.on)
        v = grow(self.v)
        self.solid(v, q)
        short = lambda v, q, on: np.median(np.linalg.norm(v[q[on][:, 0]] - v[q[on][:, 1]], axis=1))          # noqa: E731
        top = (v[q][:, :, 1] < -.07).all(1)
        self.assertAlmostEqual(short(v, q, top) / short(self.v, self.q, self.on), .5, delta=.05)
        self.assertEqual((v[q][:, :, 1] > 0).all(1).sum(), (self.v[self.q][:, :, 1] > 0).all(1).sum())        # 沒說要切的地方沒動
        again, more = M.split(len(v), q, (v[q][:, :, 1] < -.05).all(1))                                      # 再切一次：碰得到第一次留下的三角形
        self.solid(more(v), again)

    def test_numbers_on_the_points_come_along(self):
        q, grow = M.split(len(self.v), self.q, self.on)
        self.assertTrue(np.allclose(grow(self.v * 3 + 1), grow(self.v) * 3 + 1, atol=1e-5))
        self.assertEqual(grow(np.zeros(len(self.v), np.float32)).shape, (len(np.unique(q)),))
        q, grow = M.split(len(self.v), self.q, np.zeros(len(self.q), bool))                                  # 都不切
        self.assertTrue((q == self.q).all() and len(grow(self.v)) == len(self.v))

    def test_the_finer_mesh_still_lies_flat_without_overlapping(self):
        q, grow = M.split(len(self.v), self.q, self.on)
        v = grow(self.v)
        uv, per = M.unwrap(v, q, 512)
        tri = lambda p, k: M_cross(p[:, k[1]] - p[:, k[0]], p[:, k[2]] - p[:, k[0]]) / 2                    # noqa: E731
        flat = np.abs(tri(uv, (0, 1, 2)) + tri(uv, (0, 2, 3)))
        _, on = M.bake(v, q, uv, 512, lambda p, corner, w: p * 0)
        self.assertAlmostEqual(on.sum() / flat.sum(), 1, delta=.04)


@unittest.skipIf(np is None, "缺 numpy")
class Flat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skin = G.Skin([view(a) for a in (0, 90, 180, -90)], .012)
        v, q = M.whole(*M.surface(cls.skin.far.reshape(cls.skin.n), cls.skin.lo, cls.skin.cell))
        cls.v, cls.q, cls.size = M.polish(cls.skin, v, q), q, 1024
        cls.uv, cls.per = M.unwrap(cls.v, cls.q, cls.size)

    def test_every_face_has_its_own_place_and_is_hardly_stretched(self):
        self.assertTrue((self.uv > M.PAD / 2).all() and (self.uv < self.size - M.PAD / 2).all())
        area = lambda p: np.abs(M_cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 1])) / 2          # noqa: E731
        real = np.linalg.norm(np.cross(self.v[self.q[:, 2]] - self.v[self.q[:, 0]], self.v[self.q[:, 3]] - self.v[self.q[:, 1]]), axis=1) / 2 * self.per ** 2
        flat = area(self.uv)
        self.assertGreater(np.percentile(flat / real, 1), M.SLANT * .8)
        self.assertLess(np.percentile(flat / real, 99), 1.05)                               # 攤平只會變窄，不會變大
        _, on = M.bake(self.v, self.q, self.uv, self.size, lambda p, corner, w: p * 0)
        self.assertAlmostEqual(on.sum() / flat.sum(), 1, delta=.03)                         # 有兩個面疊在一起的話，佔到的格子會比面積少
        self.assertGreater(flat.sum() / self.size ** 2, .38)                                # 貼圖沒有浪費太多

    def test_the_picture_put_back_on_the_surface_is_the_colour_of_that_place(self):
        image, on = M.bake(self.v, self.q, self.uv, self.size, lambda p, corner, w: paint(p).astype(np.float32))
        rng = np.random.default_rng(1)
        f, a, b = rng.integers(0, len(self.q), 4000), rng.random((4000, 1)), rng.random((4000, 1))
        mix = lambda c: (c[:, 0] * (1 - a) + c[:, 1] * a) * (1 - b) + (c[:, 3] * (1 - a) + c[:, 2] * a) * b          # noqa: E731
        off = np.abs(at(image, mix(self.uv[f])) - paint(mix(self.v[self.q[f]])))
        self.assertLess(np.percentile(off, 99), .03)                                        # 連片的邊緣也對：外面多抹了幾格
        self.assertFalse(on.all())

    def test_nothing_is_too_small_to_fit(self):
        with self.assertRaises(ValueError):
            M.unwrap(self.v, self.q, 24)


@unittest.skipIf(np is None, "缺 numpy")
class Colour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        front, *other = [view(a) for a in (0, 90, 180, -90)]
        other = [G.View(v.cam, v.depth, v.ok, np.clip(v.image + .06, 0, 1), v.alpha, v.name, .8) for v in other]      # 補出來的亮一點：接縫要看不出來
        cls.front, cls.skin = front, G.Skin([front, *other], .012)
        cls.got = M.make(cls.skin, [[front], other], 512)

    def test_what_the_photo_shows_is_the_photo_and_there_is_no_line_where_it_ends(self):
        g, cam = self.got, self.front.cam
        mid, n = g["v"][g["q"]].mean(1), M.facing(g["v"], g["q"])[0]
        c = at(g["color"][0], g["uv"].mean(1) * 512)
        to = cam.eye - mid
        face = (n * to).sum(1) / np.linalg.norm(to, axis=1)
        x, y, z = cam.see(mid)
        seen = np.abs(self.skin.depth(cam)[0][np.clip(y, 0, cam.h - 1).astype(int), np.clip(x, 0, cam.w - 1).astype(int)] - z) < .01
        off = (c - paint(mid)).mean(1)                                                      # 比正確答案亮多少
        self.assertLess(np.percentile(np.abs(off[seen & (face > .5)]), 95), .02)            # 照片看得到的地方就是照片
        self.assertAlmostEqual(float(np.median(off[face < -.7])), .06, delta=.02)           # 背面是補出來的那幾張
        near = (np.abs(face) < .35) & (mid[:, 1] > -.3) & (mid[:, 1] < .3) & (np.abs(mid[:, 0]) < .23)
        self.assertGreater(float(np.median(off[near])), -.01)
        self.assertLess(float(np.median(off[near])), .06)

    def test_a_place_no_picture_shows_takes_the_colour_beside_it(self):
        front = self.front
        skin = G.Skin([front], .012)
        g = M.make(skin, [[front]], 512)                       # 只有正面一張：背面沒有任何一張看得到
        mid, n = g["v"][g["q"]].mean(1), M.facing(g["v"], g["q"])[0]
        c = at(g["color"][0], g["uv"].mean(1) * 512)[n[:, 2] > .5]
        self.assertGreater(len(c), 100)
        self.assertGreater(c.min(), .02)                       # 不是一片黑
        self.assertLess(c.max(), .98)


@unittest.skipIf(np is None, "缺 numpy")
class Making(unittest.TestCase):
    """從補好的角度一路做到存檔。假人的頭是最上面那一顆橢球：上半是頭髮、下半是臉，身體是衣服。"""

    @classmethod
    def setUpClass(cls):
        import few_net
        from read_net import CLASSES
        cls.top, cls.chin = -.62, -.42                          # 頭髮、臉、衣服的分界（y 往下）
        cls.shots = [view(a) for a in (0, 90, 180, -90)]
        for v in cls.shots[1:]:
            v.less(np.float32(.8))
            v.rank = .8

        def understand(views, models, work, say):
            cls.asked = [v.name for v in views], models, work.is_dir()
            out = []
            for v in views:
                y = v.cam.lift(v.depth)[..., 1]
                parts = np.where(~v.ok, 0, np.where(y < cls.top, CLASSES.index("頭髮"), np.where(y < cls.chin, CLASSES.index("臉和脖子"), 1)))
                n = np.where(v.ok[..., None], v.normal, [0, 0, -1.]) @ v.cam.R.T * [1, -1, -1]
                out.append({"parts": parts.astype(np.uint8), "normal": (n * 127).round().astype(np.int8), "points": np.zeros((308, 3), np.float32)})
            return out
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "model.pkl").write_bytes(pickle.dumps({"views": cls.shots, "near": {}, "rough": [], "used": [("0", None, cls.shots[0].cam)], "close": {}}))
            with mock.patch.object(M, "understand", understand), mock.patch.object(few_net.Nets, "skin", staticmethod(lambda views, cell, box: G.Skin(views, 6 * cell, box))), contextlib.redirect_stdout(io.StringIO()) as said:
                cls.code = M.main(["--model", str(t / "model.pkl"), "--read", str(t / "read"), "--out", str(t / "mesh"), "--size", "512"])
            cls.said, cls.files = said.getvalue(), sorted(p.name for p in (t / "mesh").iterdir())
            cls.g, cls.points = ({k: z[k] for k in z.files} for z in (np.load(t / "mesh" / f"{n}.npz") for n in ("person", "points")))
            cls.lights = json.loads((t / "mesh" / "light.json").read_text(encoding="utf-8"))

    def test_it_hands_over_one_person_with_a_finer_face(self):
        self.assertEqual((self.code, self.files), (0, ["environment.hdr", "light.json", "person.npz", "points.npz", "rest.png", "rest_photo.png", "skin.png", "skin_photo.png"]))
        self.assertTrue(self.asked[2])
        self.assertEqual(self.points["points"].shape, (4, 308, 3))
        v, q, face = self.g["v"], self.g["q"], np.sort(self.g["kind"][self.g["q"]], 1)[:, 1]
        edge = lambda on: float(np.median(np.linalg.norm(v[q[on][:, 0]] - v[q[on][:, 1]], axis=1)))          # noqa: E731
        inside = np.abs(v[q].mean(1)[:, 1] - (self.top + self.chin) / 2) < .03
        self.assertLess(edge((face == 0) & inside), .3 * edge(face == M.KINDS.index("衣服和鞋")))
        line = np.sort(M.sides(q)[M.sides(q)[:, 0] != M.sides(q)[:, 1]], 1)
        self.assertTrue((np.unique(line, axis=0, return_counts=True)[1] == 2).all())                        # 還是同一張網格，頭和身體之間沒有縫
        self.assertTrue(((self.g["sheet"] == 1) == np.isin(face, (1, 3))).all())
        self.assertGreater(self.g["per"][0], self.g["per"][1])                                              # 皮膚的貼圖比較細

    def test_the_light_is_measured_once_and_taken_out_of_the_colours(self):
        g = self.g
        self.assertEqual(self.said.count("照片的光估好了"), 1)
        self.assertEqual((len(self.lights["燈"]), list(self.lights["量到"]["膚色"])), (24, ["臉"]))
        self.assertEqual(len(g["light"]), len(g["v"]))
        self.assertGreaterEqual(g["light"].min(), .119)
        self.assertEqual(g["flow"].shape, g["v"].shape)
        self.assertTrue((g["flow"][g["kind"] != 1] == 0).all())

    def test_every_point_knows_what_it_is(self):
        y, k = self.g["v"][:, 1], self.g["kind"]
        self.assertGreater((k[y < self.top - .03] == M.KINDS.index("頭髮")).mean(), .98)
        self.assertGreater((k[(y > self.top + .03) & (y < self.chin - .03)] == M.KINDS.index("臉")).mean(), .95)
        self.assertGreater((k[y > self.chin + .04] == M.KINDS.index("衣服和鞋")).mean(), .98)

    def test_a_few_wrong_points_far_away_are_not_the_head(self):
        v, q, kind = self.g["v"], self.g["q"], self.g["kind"].copy()
        on = M.head(q, kind)
        kind[np.flatnonzero(v[:, 1] > .3)[:12]] = 1                                                        # 鞋子上幾點被認成頭髮
        self.assertTrue((M.head(q, kind) == on).all())
        self.assertLess(v[on, 1].max(), self.chin + .03)
        self.assertFalse(M.head(q, np.full(len(v), 3)).any())


def M_cross(a, b):
    return a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]


if __name__ == "__main__":
    unittest.main()
