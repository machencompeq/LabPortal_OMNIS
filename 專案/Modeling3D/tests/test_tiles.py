"""切小塊：訓練工具一次算不完太大的畫面，所以每張畫面切成小塊再交給它。這裡檢查切出來的跟原本的畫面、相機完全對得上。"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import numpy as np
    from PIL import Image

    import colmap_io as C
    import tiles as T
    import toy
except ImportError:
    np = None


@unittest.skipUnless(np is not None, "沒有 Pillow 或 numpy")
class Tiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def photos(self, names, person=(60, 20, 260, 230)):
        """一圈畫面：雜訊當內容，只有 person 那一塊是人（其他透明）。person 給 None 就是沒有去背過。"""
        views = [{**v, "name": n} for v, n in zip(toy.ring(max(3, len(names)), elevations=(0,)), names)]
        toy.write_text(self.d / "train" / "sparse" / "0", views, points=[((0.1, 0.2, 0.3), [1, 2])])
        for i, n in enumerate(names):
            im = toy.noise(self.d / "train" / "images" / n, seed=i)
            if person:
                a = np.zeros((toy.H, toy.W), np.uint8)
                a[person[1]:person[3], person[0]:person[2]] = 255
                im.putalpha(Image.fromarray(a))
                im.save(self.d / "train" / "images" / n)
        return views

    def cut(self, **kw):
        got = T.write(self.d / "train", self.d / "tiles", **{"side": 128, "lap": 16, "margin": 8, **kw})
        sp = self.d / "tiles" / "sparse" / "0"
        return got, C.read_cameras(sp), {i["name"]: i for i in C.read_images(sp)}

    def test_every_tile_is_a_piece_of_the_photo_and_the_whole_person_is_covered(self):
        self.photos(["a.png", "b.png"])
        got, cams, views = self.cut()
        self.assertEqual(sorted(got), sorted(f.name for f in (self.d / "tiles" / "images").iterdir()))
        self.assertEqual(sorted(got), sorted(views))
        self.assertEqual(got, T.read(self.d / "tiles"))                                    # 哪一塊是哪張照片的哪裡，存下來給後面用
        seen = {n: np.zeros((toy.H, toy.W), int) for n in ("a.png", "b.png")}
        for n, t in got.items():
            x0, y0, x1, y1 = t["在哪"]
            with Image.open(self.d / "tiles" / "images" / n) as im, Image.open(self.d / "train" / "images" / t["畫面"]) as whole:
                self.assertEqual(im.mode, "RGBA")
                np.testing.assert_array_equal(np.asarray(im), np.asarray(whole.crop((x0, y0, x1, y1))))
                c = cams[views[n]["camera_id"]]
                self.assertEqual((c["w"], c["h"]), im.size)
                self.assertLessEqual(max(im.size), 128)
            seen[t["畫面"]][y0:y1, x0:x1] += 1
        for s in seen.values():
            self.assertTrue((s[20:230, 60:260] > 0).all())                                  # 人身上每一個像素都有學到
            self.assertEqual(s[:, 300:].sum(), 0)                                           # 離人很遠的地方不浪費
            self.assertGreater((s > 1).sum(), 0)                                            # 塊跟塊之間有重疊，接縫才學得好

    def test_a_point_in_space_lands_on_the_same_pixel(self):
        whole = {v["name"]: v for v in self.photos(["a.png", "b.png", "c.png"])}
        got, cams, views = self.cut()
        big, p = C.read_cameras(self.d / "train" / "sparse" / "0")[1], np.array([0.07, -0.05, 0.11])
        for n, t in got.items():
            at = []
            for v, c in ((whole[t["畫面"]], big), (views[n], cams[views[n]["camera_id"]])):
                q = C.rotation(v["q"]) @ p + np.array(v["t"])
                at.append((c["fx"] * q[0] / q[2] + c["cx"], c["fy"] * q[1] / q[2] + c["cy"]))
            self.assertAlmostEqual(at[0][0], at[1][0] + t["在哪"][0], places=6)
            self.assertAlmostEqual(at[0][1], at[1][1] + t["在哪"][1], places=6)
        np.testing.assert_allclose(C.read_points(self.d / "tiles" / "sparse" / "0")[0], [[0.1, 0.2, 0.3]])         # 起始點照樣帶過去

    def test_every_tile_has_its_own_number(self):
        """訓練工具用編號認畫面，編號一樣的只會留下最後一塊（2026-12-25 實測：223 塊只學到 43 塊，頭整個不見）。"""
        self.photos(["a.png", "b.png", "c.png"])
        got, _, views = self.cut()
        self.assertGreater(len(got), 6)
        self.assertEqual(len({v["id"] for v in views.values()}), len(got))
        self.assertEqual(len({v["camera_id"] for v in views.values()}), len(got))

    def test_smaller_pictures_when_asked(self):
        """指定解析度上限（或裝不下要降一級）：整張先縮小再切，相機跟著縮。"""
        whole = {v["name"]: v for v in self.photos(["a.png"])}
        got, cams, views = self.cut(top=160)
        big, p = C.read_cameras(self.d / "train" / "sparse" / "0")[1], np.array([0.07, -0.05, 0.11])
        with Image.open(self.d / "train" / "images" / "a.png") as im:
            small = np.asarray(im.resize((160, 120), Image.LANCZOS))
        for n, t in got.items():
            x0, y0, x1, y1 = t["在哪"]
            self.assertTrue(x1 <= 160 and y1 <= 120)
            with Image.open(self.d / "tiles" / "images" / n) as im:
                np.testing.assert_array_equal(np.asarray(im), small[y0:y1, x0:x1])
            c, q = cams[views[n]["camera_id"]], C.rotation(whole["a.png"]["q"]) @ p + np.array(whole["a.png"]["t"])
            self.assertAlmostEqual(c["fx"] * q[0] / q[2] + c["cx"] + x0, (big["fx"] * q[0] / q[2] + big["cx"]) / 2, places=6)
            self.assertAlmostEqual(c["fy"] * q[1] / q[2] + c["cy"] + y0, (big["fy"] * q[1] / q[2] + big["cy"]) / 2, places=6)

    def test_pictures_with_the_background_are_used_whole(self):
        self.photos(["a.png"], person=None)
        got, _, _ = self.cut()
        s = np.zeros((toy.H, toy.W), int)
        for t in got.values():
            x0, y0, x1, y1 = t["在哪"]
            s[y0:y1, x0:x1] += 1
        self.assertTrue((s > 0).all())

    def test_a_tile_with_nobody_in_it_is_left_out(self):
        self.photos(["a.png"], person=(10, 10, 60, 60))
        with Image.open(self.d / "train" / "images" / "a.png") as im:                         # 右下角再放一小塊：外框變大，但中間大片是空的
            a = np.asarray(im).copy()
        a[200:230, 280:310, 3] = 255
        Image.fromarray(a).save(self.d / "train" / "images" / "a.png")
        got, _, _ = self.cut()
        for n in got:
            with Image.open(self.d / "tiles" / "images" / n) as im:
                self.assertGreater(np.asarray(im)[..., 3].max(), 0, n)
        self.assertGreater(len(got), 1)

    def test_the_ones_kept_for_scoring_never_take_a_whole_body_part_away(self):
        """訓練工具照檔名排，每 8 塊留 1 塊不學。每張照片剛好切成 4 塊或 8 塊時，照原本的順序排會永遠留掉同一個部位。"""
        self.photos([f"p{i:02d}.png" for i in range(24)], person=(0, 0, 320, 240))
        got, _, _ = self.cut(side=176, lap=16, margin=0)
        self.assertEqual(len(got), 24 * 4)
        kept = [got[n] for n in sorted(got)[::8]]
        for corner in {tuple(t["在哪"]) for t in got.values()}:
            self.assertEqual(sum(tuple(t["在哪"]) == corner for t in kept), 3, corner)            # 每個部位都是 24 張裡留 3 張

    def test_one_copy_of_every_piece_of_the_real_photo_is_kept_for_scoring(self):
        """真照片放 8 份：每一塊都是 7 份拿去學、1 份留著比分。"""
        self.photos([f"anchor_{i}.png" for i in range(8)] + [f"p{i:02d}.png" for i in range(5)], person=(0, 0, 320, 240))
        got, _, _ = self.cut(side=176, lap=16, margin=0)
        kept = [got[n] for n in sorted(got)[::8]]
        real = [tuple(t["在哪"]) for t in kept if C.is_anchor(t["畫面"])]
        self.assertEqual((len(real), len(set(real))), (4, 4))

    def test_old_tiles_do_not_stay(self):
        self.photos(["a.png", "b.png"])
        self.cut()
        (self.d / "tiles" / "images" / "舊的.png").write_bytes(b"x")
        (self.d / "tiles" / "init.ply").write_bytes(b"x")
        got, _, _ = self.cut()
        self.assertEqual(sorted(got), sorted(f.name for f in (self.d / "tiles" / "images").iterdir()))
        self.assertFalse((self.d / "tiles" / "init.ply").exists())


if __name__ == "__main__":
    unittest.main()
