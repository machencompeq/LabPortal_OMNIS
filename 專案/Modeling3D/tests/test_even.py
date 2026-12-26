"""曝光拉平（even.py）：每張照片自己的曝光和白平衡，要從「好幾張都看得到的同一個點」算回來。
場景是一面算出來的花牆，每台相機拍到的顏色都是算的，再乘上各自的曝光，所以正確答案是知道的。"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

if np is not None:
    import colmap_io as C
    import even as E
    import toy


def wall(x, y):
    """牆上每個位置的顏色（線性光）：慢慢變的花樣，再加一點細紋。"""
    return np.stack([0.30 + 0.12 * np.sin(2.1 * x + k) * np.cos(1.7 * y - k) + 0.03 * np.sin(23 * x + 5 * k) * np.sin(19 * y) for k in range(3)], -1)


@unittest.skipIf(np is None, "沒有 numpy 或 Pillow")
class Even(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.w = Path(self.tmp.name)
        self.rng = np.random.default_rng(5)

    def tearDown(self):
        self.tmp.cleanup()

    def scene(self, gains, block=None, tracks=True):
        """牆在 z = 0，相機在牆前面走一圈，遠近不同。gains：每張每個顏色乘多少。block：第幾張前面擋了一塊深色的東西。"""
        n = len(gains)
        self.views = []
        for i in range(n):
            a, far = 2 * np.pi * i / n, 1.6 + 1.2 * (i % 3)
            q, t = toy.camera_at((1.1 * np.cos(a), 1.1 * np.sin(a), far), (0.3 * np.cos(a), 0.3 * np.sin(a), 0), up=(0, 1, 0))
            self.views.append({"id": i + 1, "q": q, "t": t, "camera_id": 1, "name": f"f_{i:04d}.png"})
        pts = np.column_stack([self.rng.uniform(-1.6, 1.6, (900, 2)), np.zeros(900)])
        seen = [[] for _ in pts]
        (self.w / "undistorted" / "images").mkdir(parents=True)
        v, u = np.mgrid[0:toy.H, 0:toy.W]
        ray = np.stack([(u + 0.5 - toy.W / 2) / toy.F, (v + 0.5 - toy.H / 2) / toy.F, np.ones_like(u, float)], -1)
        for i, im in enumerate(self.views):
            R, t = C.rotation(im["q"]), np.array(im["t"])
            at, d = -R.T @ t, ray @ R
            hit = at + d * (-at[2] / d[..., 2])[..., None]
            lin = wall(hit[..., 0], hit[..., 1]) * np.asarray(gains[i])
            if i == block:
                lin[:, : toy.W // 2] = 0.05
            self.save(self.w / "undistorted" / "images" / im["name"], lin)
            p = pts @ R.T + t
            x, y = p[:, 0] / p[:, 2] * toy.F + toy.W / 2, p[:, 1] / p[:, 2] * toy.F + toy.H / 2
            for k in np.where((x > 8) & (y > 8) & (x < toy.W - 8) & (y < toy.H - 8))[0]:
                if self.rng.random() < 0.6:                                             # COLMAP 不會每一張都對到
                    seen[k].append(im["id"])
        toy.write_binary(self.w / "undistorted" / "sparse", self.views, lens=False, points=[(p, s) for p, s in zip(pts, seen) if len(s) > 1] if tracks else [((0, 0, 0), [1])])
        return self.w

    def save(self, path, lin):
        s = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * np.clip(lin, 1e-9, None) ** (1 / 2.4) - 0.055)
        Image.fromarray((np.clip(s, 0, 1) * 255 + 0.5).astype(np.uint8)).save(path)

    def at(self, i, x, y):
        """牆上 (x, y) 那一點在第 i 張上的顏色。"""
        im = self.views[i]
        p = C.rotation(im["q"]) @ [x, y, 0] + np.array(im["t"])
        u, v = int(p[0] / p[2] * toy.F + toy.W / 2), int(p[1] / p[2] * toy.F + toy.H / 2)
        with Image.open(self.w / "undistorted" / "images" / im["name"]) as pic:
            return np.asarray(pic, float)[v - 1:v + 2, u - 1:u + 2].mean((0, 1))

    def run_it(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return E.even(self.w)

    def test_the_same_spot_ends_up_with_the_same_colour_everywhere(self):
        gains = np.exp(self.rng.normal(0, 0.12, (12, 1)) + self.rng.normal(0, 0.03, (12, 3)))        # 曝光差很多，白平衡也差一點
        self.scene(gains)
        before = np.array([self.at(i, 0.1, 0.05) for i in range(12)])
        got = self.run_it()
        after = np.array([self.at(i, 0.1, 0.05) for i in range(12)])
        self.assertGreater(before.std(0).max(), 6)
        self.assertLess(after.std(0).max(), 1.2)                                                     # 剩下的是 8 位元存檔的誤差
        want = np.log(gains) - np.median(np.log(gains), 0)
        np.testing.assert_allclose(np.log(np.array([got["倍數"][v["name"]] for v in self.views])), -want, atol=0.01)
        self.assertEqual((got["做"], got["張數"]), (True, 12))
        self.assertAlmostEqual(got["差最多_%"], 100 * np.abs(np.exp(want) - 1).max(), delta=1.5)

    def test_something_in_the_way_does_not_pull_the_answer(self):
        gains = np.exp(self.rng.normal(0, 0.05, (12, 1))) * np.ones((1, 3))
        self.scene(gains, block=4)                                                                   # 第 5 張左半邊被擋住，那些點的顏色全是錯的
        got = self.run_it()
        want = np.log(gains) - np.median(np.log(gains), 0)
        np.testing.assert_allclose(np.log(np.array([got["倍數"][v["name"]] for v in self.views])), -want, atol=0.012)

    def test_pictures_that_already_agree_are_left_alone(self):
        self.scene(np.ones((9, 3)))
        files = sorted((self.w / "undistorted" / "images").iterdir())
        before = [f.read_bytes() for f in files]
        got = self.run_it()
        self.assertFalse(got["做"])
        self.assertEqual([f.read_bytes() for f in files], before)                                    # 不多存一次，免得白白多一次四捨五入

    def test_no_shared_points_means_no_change(self):
        self.scene(np.exp(self.rng.normal(0, 0.1, (6, 3))), tracks=False)
        files = sorted((self.w / "undistorted" / "images").iterdir())
        before = [f.read_bytes() for f in files]
        got = self.run_it()
        self.assertEqual((got["做"], [f.read_bytes() for f in files] == before), (False, True))
        self.assertIn("共同點", got["說明"])

    def test_tracks_are_read_from_both_formats(self):
        pts = [((0.5, -1.0, 2.0), [3, 1]), ((1.0, 2.0, 3.0), [2, 4, 5])]
        for kind, write in (("bin", lambda d: toy.write_binary(d, toy.ring(5, elevations=(0,)), points=pts)), ("txt", lambda d: toy.write_text(d, toy.ring(5, elevations=(0,)), points=pts))):
            write(self.w / kind)
            xyz, seen = C.read_tracks(self.w / kind)
            np.testing.assert_allclose(xyz, [p for p, _ in pts], err_msg=kind)
            self.assertEqual([sorted(s) for s in seen], [[1, 3], [2, 4, 5]], kind)
            np.testing.assert_allclose(C.read_points(self.w / kind)[0], xyz)                         # 舊的讀法照樣讀得到
        (self.w / "空").mkdir()
        self.assertEqual(len(C.read_tracks(self.w / "空")[0]), 0)


if __name__ == "__main__":
    unittest.main()
