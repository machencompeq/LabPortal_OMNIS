"""拍攝檢查、讀相機位置、去背、裁切、整條流程。全部用算出來的假資料，不需要照片、顯卡、COLMAP 或 Blender。"""
import contextlib
import io
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import numpy as np
    from PIL import Image
    import capture_check as K
    import colmap_io as C
    import crop as R
    import matte as M
    import run as U
    import toy
except ImportError:
    np = None

TILT = None if np is None else np.array([[0.36, 0.48, -0.8], [-0.8, 0.6, 0.0], [0.48, 0.64, 0.6]])     # 一個歪掉的世界


def quiet(fn, *args, **kw):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        return fn(*args, **kw), out.getvalue()


@unittest.skipUnless(np is not None, "沒有 Pillow 或 numpy")
class Cameras(unittest.TestCase):
    def test_text_and_binary_files_say_the_same(self):
        with tempfile.TemporaryDirectory() as d:
            ims = toy.ring()
            toy.write_text(Path(d) / "t", ims)
            toy.write_binary(Path(d) / "b", ims)
            a, b = C.read_images(Path(d) / "t"), C.read_images(Path(d) / "b")
            self.assertEqual([i["name"] for i in a], [i["name"] for i in ims])
            self.assertEqual([i["name"] for i in b], [i["name"] for i in ims])
            for x, y, z in zip(a, b, ims):
                np.testing.assert_allclose(x["q"], z["q"], atol=1e-9)
                np.testing.assert_allclose(y["q"], z["q"], atol=1e-12)
                np.testing.assert_allclose(y["t"], z["t"], atol=1e-12)
            ct, cb = C.read_cameras(Path(d) / "t")[1], C.read_cameras(Path(d) / "b")[1]
            self.assertEqual((ct["model"], cb["model"]), ("PINHOLE", "SIMPLE_RADIAL"))
            for c in (ct, cb):
                self.assertEqual((c["w"], c["h"], c["fx"], c["fy"], c["cx"], c["cy"]), (toy.W, toy.H, toy.F, toy.F, toy.W / 2, toy.H / 2))

    def test_lens_bending_is_the_same_as_opencv(self):
        """COLMAP 的 OPENCV 型號就是照 OpenCV 寫的，簡單的型號少幾個參數。拿 OpenCV 自己算的當標準答案。"""
        import cv2
        xy = np.random.default_rng(3).uniform(-.6, .6, (50, 2))
        kinds = {"PINHOLE": ((300, 310, 160, 120), (0, 0, 0, 0)), "SIMPLE_RADIAL": ((300, 160, 120, .07), (.07, 0, 0, 0)), "RADIAL": ((300, 160, 120, .07, -.02), (.07, -.02, 0, 0)),
                 "OPENCV": ((300, 310, 160, 120, .07, -.02, .003, -.004), (.07, -.02, .003, -.004))}
        with tempfile.TemporaryDirectory() as d:
            rows = [f"{i} {name} 320 240 {' '.join(map(str, p))}" for i, (name, (p, _)) in enumerate(kinds.items(), 1)]
            (Path(d) / "cameras.txt").write_text("\n".join([*rows, "9 OPENCV_FISHEYE 320 240 300 300 160 120 0 0 0 0"]) + "\n", encoding="utf-8")
            bends = C.read_bends(Path(d))
            toy.write_binary(Path(d) / "b", toy.ring(4, elevations=(0,)))
            self.assertEqual(C.read_bends(Path(d) / "b"), {1: (.01, 0, 0, 0)})
        self.assertEqual(sorted(bends), [1, 2, 3, 4])                                    # 不會算的（魚眼）不在裡面
        for i, (_, k) in enumerate(kinds.values(), 1):
            self.assertEqual(bends[i], k)
            want = cv2.projectPoints(np.column_stack([xy, np.ones(50)]), np.zeros(3), np.zeros(3), np.eye(3), np.array(k, float))[0][:, 0]
            np.testing.assert_allclose(np.column_stack(C.bend(bends[i], *xy.T)), want, atol=1e-9)

    def test_finds_the_folder_either_way(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(C.find_sparse(Path(d)))
            toy.write_text(Path(d) / "sparse", toy.ring(4, elevations=(0,)))
            self.assertEqual(C.find_sparse(Path(d)), Path(d) / "sparse")
            toy.write_binary(Path(d) / "sparse" / "0", toy.ring(4, elevations=(0,)))
            self.assertEqual(C.find_sparse(Path(d)), Path(d) / "sparse" / "0")

    def test_where_the_cameras_are(self):
        centres, forward, up = C.poses(toy.ring(8, dist=2.0, elevations=(0,)))
        np.testing.assert_allclose(np.linalg.norm(centres, axis=1), 2.0, atol=1e-9)
        np.testing.assert_allclose(centres[0], [2, 0, 0], atol=1e-9)
        np.testing.assert_allclose(forward, -centres / 2.0, atol=1e-9)             # 每台都看著原點
        np.testing.assert_allclose(up, np.tile([0, 0, 1.0], (8, 1)), atol=1e-9)

    def test_orbit_in_a_tilted_world(self):
        o = C.orbit(toy.ring(24, world=TILT))
        np.testing.assert_allclose(o["look"], [0, 0, 0], atol=1e-6)
        np.testing.assert_allclose(o["up"], TILT @ [0, 0, 1], atol=1e-6)
        np.testing.assert_allclose(o["front"], TILT @ [1, 0, 0], atol=1e-6)        # 第一張畫面的方向
        np.testing.assert_allclose(o["az"][:4], [0, 15, 30, 45], atol=1e-4)        # 往拍攝者右手邊繞是正的
        self.assertAlmostEqual(o["dist"], 2.0, places=5)
        self.assertEqual(sorted(set(np.round(o["el"]).astype(int).tolist())), [-15, 0, 20])
        self.assertAlmostEqual(C.biggest_gap(o["az"]), 15, places=3)

    def test_partial_arc_still_knows_which_way_is_up(self):
        o = C.orbit(toy.ring(12, sweep=120, elevations=(0, 25), world=TILT))
        np.testing.assert_allclose(o["up"], TILT @ [0, 0, 1], atol=0.12)
        self.assertGreater(C.biggest_gap(o["az"]), 200)


    def test_extra_views_go_in_front_and_nothing_else_changes(self):
        ring = toy.ring(4, elevations=(0,))
        for kind, write in (("txt", toy.write_text), ("bin", toy.write_binary)):
            with tempfile.TemporaryDirectory() as d:
                d = Path(d)
                write(d, ring)
                before = {n: (d / f"{n}.{kind}").read_bytes() for n in ("cameras", "images")}
                cid = C.add_views(d, {"w": 960, "h": 720, "fx": 900, "fy": 901, "cx": 480, "cy": 360}, [(f"anchor_{i}.png", ring[2]["q"], ring[2]["t"]) for i in range(3)])
                cams, views = C.read_cameras(d), C.read_images(d)
                self.assertEqual((cid, cams[cid]), (2, {"model": "PINHOLE", "w": 960, "h": 720, "fx": 900.0, "fy": 901.0, "cx": 480.0, "cy": 360.0}), kind)
                self.assertEqual([(v["name"], v["camera_id"]) for v in views[:3]], [(f"anchor_{i}.png", 2) for i in range(3)])
                self.assertEqual(len({v["id"] for v in views}), 7)                                    # 編號沒有撞到原本的
                np.testing.assert_allclose(views[0]["q"] + views[0]["t"], tuple(ring[2]["q"]) + tuple(ring[2]["t"]), atol=1e-12)
                self.assertEqual(cams[1], C.read_cameras(self._old(d, before, kind))[1])               # 原本那台相機沒變
                skip = 8 if kind == "bin" else 0                                                       # 二進位檔開頭 8 個位元組是筆數
                for n, old in before.items():
                    self.assertTrue((d / f"{n}.{kind}").read_bytes().endswith(old[skip:]), (kind, n))  # 原本的紀錄原封不動接在後面
                self.assertEqual([v["name"] for v in views[3:]], [v["name"] for v in ring])
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                C.add_views(Path(d), {"w": 1, "h": 1, "fx": 1, "fy": 1, "cx": 0, "cy": 0}, [])

    def test_picture_names_can_be_changed_and_nothing_else_moves(self):
        """照鏡頭分資料夾算完相機以後，檔名前面多了資料夾的名字，要拿掉。"""
        ring = toy.ring(4, elevations=(0,))
        inside = [{**v, "name": f"{i % 2}/{v['name']}"} for i, v in enumerate(ring)]
        for kind, write in (("txt", toy.write_text), ("bin", toy.write_binary)):
            with tempfile.TemporaryDirectory() as d:
                write(Path(d) / "a", inside)
                write(Path(d) / "b", ring)
                C.rename(Path(d) / "a", lambda n: n.rsplit("/", 1)[-1])
                for n in ("cameras", "images"):
                    self.assertEqual((Path(d) / "a" / f"{n}.{kind}").read_bytes(), (Path(d) / "b" / f"{n}.{kind}").read_bytes(), (kind, n))

    def _old(self, d, before, kind):
        o = d / "old"
        o.mkdir()
        for n, b in before.items():
            (o / f"{n}.{kind}").write_bytes(b)
        return o


@unittest.skipUnless(np is not None, "沒有 Pillow 或 numpy")
class Check(unittest.TestCase):
    def photos(self, d, n, blurry=(), bright=0, size=(toy.W, toy.H)):
        for i in range(n):
            toy.noise(Path(d) / "拍的" / f"IMG_{i:03d}.png", seed=i, blur=4 if i in blurry else 0, bright=bright, size=size)
        return Path(d) / "拍的"

    def test_blur_and_overexposure_show_in_the_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            sharp, soft, hot = (K.measure(toy.noise(Path(d) / "a.png", 1, blur=b, bright=g)) for b, g in ((0, 0), (4, 0), (0, 220)))
            self.assertGreater(sharp["sharp"], 20 * soft["sharp"])
            self.assertLess(sharp["hot"], 0.01)
            self.assertGreater(hot["hot"], 0.9)

    def test_good_photos_pass_and_blurry_ones_are_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            src, w = self.photos(d, 70, blurry=(5, 6, 40)), Path(d) / "w"
            code, said = quiet(K.main, [str(src), "--out", str(w)])
            self.assertEqual(code, 0)
            rep = json.loads((w / "check.json").read_text(encoding="utf-8"))["畫面"]
            self.assertEqual(len(rep["用"]), 67)
            self.assertEqual(sorted(p.name for p in (w / "frames").iterdir()), sorted(rep["用"]))        # 糊的檔案真的拿掉了
            self.assertIn("IMG_005.png", said)                                                          # 說得出是哪幾張
            self.assertTrue(any("短邊只有 240" in s for s in rep["注意"]))
            with Image.open(w / "frames" / rep["用"][0]) as im:
                self.assertEqual((im.size, im.mode), ((toy.W, toy.H), "RGB"))

    def test_too_few_too_blurry_or_blown_out_means_retake(self):
        with tempfile.TemporaryDirectory() as d:
            for name, kw, word in (("少", {"n": 12}, "至少要 20 張"), ("糊", {"n": 60, "blurry": range(0, 60, 3)}, "糊的太多"), ("亮", {"n": 60, "bright": 220}, "過曝")):
                src = self.photos(Path(d) / name, **kw)
                code, said = quiet(K.main, [str(src), "--out", str(Path(d) / name / "w")])
                self.assertEqual(code, 1, name)
                self.assertIn("要重拍", said)
                self.assertIn(word, said)

    def test_twenty_photos_are_enough_but_more_is_better(self):
        """手機選 20 張就能上傳。裡面糊掉一兩張也照樣做，只提醒張數偏少。"""
        row = lambda i, sharp: {"file": f"f{i}", "from": f"IMG_{i}.JPG", "side": 3000, "sharp": sharp, "hot": 0.0, "dark": 0.0, "exposure": 1.0}      # noqa: E731
        rep = K.judge([row(i, 100.0 if i > 1 else 5.0) for i in range(20)], False)
        self.assertEqual((rep["ok"], len(rep["用"]), len(rep["拿掉"])), (True, 18, 2))
        self.assertTrue(any("偏少" in s and "50 張以上" in s for s in rep["注意"]), rep["注意"])
        self.assertEqual(K.judge([row(i, 100.0) for i in range(50)], False)["注意"], [])
        self.assertFalse(K.judge([row(i, 100.0) for i in range(15)], False)["ok"])

    def test_big_frames_are_shrunk_to_the_limit(self):
        with tempfile.TemporaryDirectory() as d:
            src = self.photos(d, 3, size=(800, 600))
            quiet(K.main, [str(src), "--out", str(Path(d) / "w"), "--max-side", "400"])
            with Image.open(Path(d) / "w" / "frames" / "f_0001.png") as im:
                self.assertEqual(im.size, (400, 300))

    def test_iphone_photos_come_in_upright_and_in_normal_colours(self):
        """iPhone 預設存 HEIC、廣色域。數字直接拿來用，皮膚會變灰；要先換成一般螢幕的顏色。"""
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "拍的"
            src.mkdir()
            (src / "IMG_0001.HEIC").write_bytes(toy.PHONE)
            rows = K.scan(src, Path(d) / "w")
            self.assertEqual([(r["from"], r["exposure"]) for r in rows], [("IMG_0001.HEIC", 2.0)])
            with Image.open(Path(d) / "w" / "frames" / "f_0001.png") as im:
                self.assertEqual((im.size, im.mode), ((48, 64), "RGB"))
                self.assertNotIn("icc_profile", im.info)
                top, low = im.getpixel((24, 12)), im.getpixel((24, 52))
        np.testing.assert_allclose(top, (213, 115, 83), atol=3)                  # 200, 120, 90 換成一般螢幕的數字
        np.testing.assert_allclose(low, (50, 91, 144), atol=3)

    def test_a_photo_with_a_broken_colour_note_is_used_as_it_is(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.jpg"
            Image.new("RGB", (40, 30), (200, 120, 90)).save(p, quality=95, icc_profile=b"not a profile")
            im, shot = K.open_photo(p)
            self.assertEqual(shot, {"exposure": None, "lens": [None, None, None]})
            np.testing.assert_allclose(im.getpixel((20, 15)), (200, 120, 90), atol=2)

    def test_notes_which_lens_took_each_photo(self):
        """手機的 1 倍和 2 倍是不同的鏡頭，直拍橫拍畫面大小不同：算相機位置時要分開。"""
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "拍的"
            src.mkdir()
            for n, size, tags in (("a", (40, 30), {41989: 24}), ("b", (40, 30), {41989: 48, 37386: 6.86}), ("c", (30, 40), {41989: 24, 41988: 1.0}), ("d", (40, 30), {41989: 24, 41988: 2.0}), ("e", (40, 30), {})):
                e = Image.Exif()
                e.get_ifd(0x8769).update(tags)
                toy.noise(src / f"{n}.png", size=size).save(src / f"{n}.jpg", exif=e)
                (src / f"{n}.png").unlink()
            rows = K.scan(src, Path(d) / "w")
            self.assertEqual([r["size"] for r in rows], [[40, 30], [40, 30], [30, 40], [40, 30], [40, 30]])
            self.assertEqual([r["lens"] for r in rows], [[None, 24.0, None], [6.86, 48.0, None], [None, 24.0, None], [None, 24.0, 2.0], [None, None, None]])
            json.dumps(rows)                                                                    # 要存得進 check.json

    def test_one_unreadable_photo_does_not_stop_the_rest(self):
        with tempfile.TemporaryDirectory() as d:
            src, w = self.photos(d, 30), Path(d) / "w"
            (src / "IMG_007.png").write_bytes(b"\x89PNG\r\n\x1a\nbroken")
            (src / "IMG_100.jpg").write_bytes(b"")
            code, said = quiet(K.main, [str(src), "--out", str(w)])
            self.assertEqual(code, 0, said)
            rep = json.loads((w / "check.json").read_text(encoding="utf-8"))["畫面"]
            self.assertEqual(len(rep["用"]), 29)
            self.assertTrue(any("2 張打不開" in s and "IMG_007.png" in s and "IMG_100.jpg" in s for s in rep["注意"]), rep["注意"])

    def test_a_photo_that_is_far_too_big_is_skipped_like_a_broken_one(self):
        """讀圖工具碰到大得離譜的圖會丟另一種錯，以前整件會停掉。手機最大的 2 億像素模式要讀得了。"""
        self.assertGreater(2 * Image.MAX_IMAGE_PIXELS, 16320 * 12240)
        with tempfile.TemporaryDirectory() as d:
            src, w = self.photos(d, 30), Path(d) / "w"
            toy.noise(src / "IMG_007.png", size=(900, 900))
            with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 900 * 900 // 3):
                code, said = quiet(K.main, [str(src), "--out", str(w)])
            self.assertEqual(code, 0, said)
            rep = json.loads((w / "check.json").read_text(encoding="utf-8"))
            self.assertTrue(any("1 張打不開（IMG_007.png）" in s for s in rep["畫面"]["注意"]), rep["畫面"]["注意"])
            self.assertEqual([(r["file"], r["from"]) for r in rep["量測"]][5:8], [("f_0006.png", "IMG_005.png"), ("f_0007.png", "IMG_006.png"), ("f_0008.png", "IMG_008.png")])      # 順序照檔名，編號連著

    def test_says_what_to_install_when_heic_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(sys.modules, {"pi_heif": None}):
            (Path(d) / "IMG_0001.HEIC").write_bytes(toy.PHONE)
            with self.assertRaises(SystemExit) as e:
                K.open_photo(Path(d) / "IMG_0001.HEIC")
            self.assertIn("install.py deps", str(e.exception))

    def test_uneven_exposure_between_photos_is_flagged(self):
        rows = [{"file": f"f{i}", "from": i, "side": 2160, "sharp": 100.0, "hot": 0.0, "dark": 0.0, "exposure": e} for i, e in enumerate([1.0] * 40 + [4.0] * 30)]
        self.assertTrue(any("曝光不一樣" in s for s in K.judge(rows, False)["注意"]))
        for r in rows:
            r["exposure"] = 1.0
        self.assertEqual(K.judge(rows, False), {"ok": True, "重拍": [], "注意": [], "用": [r["file"] for r in rows], "拿掉": []})

    def test_video_keeps_the_sharpest_frame_of_each_window(self):
        try:
            import cv2
        except ImportError:
            self.skipTest("沒有 OpenCV")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "clip.mp4"
            vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (320, 240))
            if not vw.isOpened():
                self.skipTest("這台的 OpenCV 不能寫影片")
            yy, xx = np.mgrid[0:240, 0:320]
            for i in range(60):                                   # 每秒看 10 張，所以每 3 格是一張候選；單數的候選是糊的
                img = (((xx + i * 5) // 16 + yy // 16) % 2 * 200 + 30).astype(np.uint8)
                img = np.dstack([img, img, img])
                if (i // 3) % 2:
                    img = cv2.GaussianBlur(img, (0, 0), 6)
                vw.write(img)
            vw.release()
            rows = K.scan(path, Path(d) / "w", want=5)
            self.assertEqual(len(rows), 5)
            for r in rows:
                self.assertEqual(round(r["from"] * 30 / 3) % 2, 0, r)                # 挑到的都是清楚的那幾張
            self.assertTrue(K.judge(rows, True)["ok"] is False)                       # 只有 5 張，不夠
            self.assertEqual(len(list((Path(d) / "w" / "frames").glob("*.png"))), 5)

    def angles(self, d, images, frames=None):
        w = Path(d)
        shutil.rmtree(w / "train", ignore_errors=True)
        toy.write_text(w / "train" / "sparse" / "0", images)
        (w / "frames").mkdir(exist_ok=True)
        for i in range(frames or len(images)):
            (w / "frames" / f"f_{i + 1:04d}.png").write_bytes(b"")
        return K.angles(w)

    def test_full_orbit_passes(self):
        with tempfile.TemporaryDirectory() as d:
            rep = self.angles(d, toy.ring(24, world=TILT))
            self.assertEqual((rep["ok"], rep["重拍"], rep["注意"]), (True, [], []))
            self.assertEqual((rep["算得出位置"], rep["畫面"], rep["最大缺口"], rep["相機高低"]), (72, 72, 15, [-15, 20]))

    def test_says_which_side_was_not_shot(self):
        with tempfile.TemporaryDirectory() as d:
            rep = self.angles(d, toy.ring(24, sweep=180))            # 只繞了右半圈
            self.assertFalse(rep["ok"])
            self.assertTrue(any("起點往左四分之一圈" in s and "沒拍到" in s for s in rep["重拍"]), rep["重拍"])
            rep = self.angles(d, toy.ring(24, sweep=320))            # 缺 40 度左右：提醒，不用重拍
            self.assertTrue(rep["ok"])
            self.assertTrue(any("起點往左八分之一圈" in s for s in rep["注意"]), rep["注意"])

    def test_one_ring_only_is_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            rep = self.angles(d, toy.ring(48, elevations=(5,)))
            self.assertTrue(rep["ok"])
            self.assertTrue(any("同一個高度" in s for s in rep["注意"]))

    def test_frames_that_could_not_be_placed(self):
        with tempfile.TemporaryDirectory() as d:
            rep = self.angles(d, toy.ring(24), frames=100)
            self.assertFalse(rep["ok"])
            self.assertTrue(any("100 張裡只有 72 張" in s for s in rep["重拍"]))
            self.assertFalse(K.angles(Path(d) / "沒有")["ok"])


@unittest.skipUnless(np is not None, "沒有 Pillow 或 numpy")
class Crop(unittest.TestCase):
    def test_the_size_is_measured_after_standing_the_person_up(self):
        """相機算出來的世界是歪的。要先擺正再量；量歪的外框再轉正會大一倍，人放進場景就縮小、還偏到一邊。飄在外面的一兩顆點不算。"""
        rng, Q = np.random.default_rng(0), np.array([[0.36, 0.48, -0.8], [-0.8, 0.6, 0.0], [0.48, 0.64, 0.6]])
        man = np.vstack([rng.uniform([-.2, -.1, 0], [.2, .1, 1.0], (20000, 3)), rng.uniform([-3, -3, -3], [3, 3, -2], (20, 3))])
        lo, hi = R.extent((man @ Q.T + [3, -2, 5]).astype(np.float32), Q.T)
        np.testing.assert_allclose(hi - lo, [.4, .2, 1.0], atol=.02)
        np.testing.assert_allclose((lo + hi) / 2, Q.T @ [3, -2, 5] + [0, 0, .5], atol=.02)

    def work(self, d, world=None, **ring):
        w = Path(d)
        toy.write_text(w / "train" / "sparse" / "0", toy.ring(24, world=world, **ring))
        (w / "out").mkdir()
        (w / "out" / "export_200.ply").write_bytes(b"old")                    # 步數比較小的舊檔，不該被拿來用
        return w, toy.splat(w / "out" / "export_3000.ply", world=world)

    def test_keeps_the_person_and_drops_room_dust_and_fog(self):
        with tempfile.TemporaryDirectory() as d:
            w, parts = self.work(d)
            info = R.crop(w)
            lines, kept = R.read_ply(w / "out" / "subject.ply")
            ids = kept["f_dc_0"].astype(int)
            self.assertTrue((ids < parts["人"]).all())                          # 牆、雜點、霧都不在
            self.assertGreater(len(ids), 0.97 * parts["人"])                    # 人幾乎都在
            self.assertEqual((info["來源"], info["全部"], info["留下"]), ("export_3000.ply", 2861, len(ids)))
            self.assertEqual(info["拿掉"]["不在拍攝範圍"] + info["拿掉"]["太大一團"] + info["拿掉"]["沒連在一起"], 2861 - len(ids))
            self.assertGreaterEqual(info["拿掉"]["不在拍攝範圍"], parts["牆"])
            self.assertEqual(info["拿掉"]["太大一團"], 1)
            self.assertIn(f"element vertex {len(ids)}", lines)
            _, full = R.read_ply(w / "out" / "export_3000.ply")
            full = full[np.isin(full["f_dc_0"].astype(int), ids)]
            for k in full.dtype.names:                                           # 留下的點只有大小變了：多抹開一圈，其他一個位元都沒改
                (self.assertTrue((kept[k] > full[k]).all()) if k.startswith("scale_") else self.assertEqual(kept[k].tobytes(), full[k].tobytes(), k))

    def test_every_point_gets_the_blur_the_trainer_drew_it_with(self):
        """訓練工具每顆點都多抹開 0.3 平方像素，Blender 和網頁不會。沒有寫進去，細紋就變成斑（2026-12-26）。"""
        cams = {1: {"w": toy.W, "h": toy.H, "fx": toy.F, "fy": toy.F, "cx": toy.W / 2, "cy": toy.H / 2}}
        far, near, x = toy.ring(24, dist=2.0), toy.ring(8, dist=1.0), np.zeros((1, 3), np.float32)
        self.assertAlmostEqual(float(R.pixel(x, far, cams)[0]), 2 / toy.F, places=6)
        self.assertAlmostEqual(float(R.pixel(x, far + near, cams)[0]), 1 / toy.F, places=6)                          # 有近拍的地方照近拍的算，才不會把細節抹掉
        self.assertEqual(float(R.pixel(x, [{**v, "t": [0, 0, -9]} for v in far], cams)[0]), 0)                       # 沒有畫面拍得到：不動它
        p = np.zeros(1, [(f"scale_{i}", "<f4") for i in range(3)])
        p["scale_0"], p["scale_1"], p["scale_2"] = np.log(1e-6), np.log(.004), np.log(.5)
        got = [float(np.exp(R.spread(p, np.array([.01], np.float32))[f"scale_{i}"][0])) for i in range(3)]
        np.testing.assert_allclose(got, [np.sqrt(.3) * .01, np.hypot(.004, np.sqrt(.3) * .01), .5], rtol=1e-3)

    def test_stands_it_upright_facing_the_first_frame(self):
        with tempfile.TemporaryDirectory() as d:
            w, _ = self.work(d, world=TILT)
            info = R.crop(w)
            rot = np.array(info["rotation"])
            np.testing.assert_allclose(rot @ rot.T, np.eye(3), atol=1e-5)
            self.assertAlmostEqual(float(np.linalg.det(rot)), 1.0, places=5)
            np.testing.assert_allclose(rot @ TILT @ [0, 0, 1], [0, 0, 1], atol=1e-4)        # 頭頂朝上
            np.testing.assert_allclose(rot @ TILT @ [1, 0, 0], [0, -1, 0], atol=1e-4)       # 第一張畫面那一側是正面
            bx, by, bz = toy.BODY
            np.testing.assert_allclose(info["size"], [2 * by, 2 * bx, 2 * bz], rtol=0.06)   # 擺正之後的寬、深、高

    def test_plain_messages_when_it_cannot_work(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d)
            with self.assertRaises(SystemExit) as e:
                R.crop(w)
            self.assertIn("沒有訓練出來的模型", str(e.exception))
            toy.splat(w / "out" / "export_10.ply")
            with self.assertRaises(SystemExit) as e:
                R.crop(w)
            self.assertIn("找不到相機位置", str(e.exception))
            with self.assertRaises(ValueError):
                R.read_ply(Path(__file__))


@unittest.skipUnless(np is not None, "沒有 Pillow 或 numpy")
class Run(unittest.TestCase):
    """整條流程。COLMAP、訓練工具、Blender 換成假的；挑畫面、看角度、裁切、比分是真的在跑。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        for i in range(72):
            toy.noise(self.d / "拍的" / f"IMG_{i:03d}.png", seed=i)
        self.calls, self.trained, self.built = [], [], []
        self.train_codes = [5, 0]                                   # 第一次租約到了先停，第二次跑完
        self.ring = toy.ring(24)
        self.loose = []                                             # 假的 COLMAP 說這幾張幾乎沒有共同點
        self.crash_at = 0                                           # 假的訓練工具當掉之前存到第幾步
        self.real_live = 0                                          # 即時看的小檔真的做幾次。一次要半分鐘，每個測試都做會太慢；test_live 另外測它自己
        self.lens = True                                            # 假的校正結果用哪種相機：True 是測試讀檔用的 SIMPLE_RADIAL，False 是真的會拿到的 PINHOLE

    def tearDown(self):
        self.tmp.cleanup()

    def colmap(self, cmd, log):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        get = lambda k: Path(cmd[cmd.index(k) + 1])                 # noqa: E731
        if cmd[1] == "automatic_reconstructor":
            img = get("--image_path")
            inside = {f.name: f"{f.parent.name}/{f.name}" for f in img.rglob("*.png") if f.parent != img}      # 分了資料夾的話，算出來的檔名帶著資料夾
            toy.write_text(get("--workspace_path") / "sparse" / "0", [{**v, "name": inside.get(v["name"], v["name"])} for v in self.ring])
            toy.write_text(get("--workspace_path") / "sparse" / "1", self.ring[:5])     # 另一組比較小的，不該被選
        elif cmd[1] == "image_filterer":
            self.assertTrue(get("--output_path").is_dir())                                                       # 真的工具不會自己建資料夾
            toy.write_text(get("--output_path"), [v for v in C.read_images(get("--input_path")) if v["name"].split("/")[-1] not in self.loose])
        else:
            self.solved = [v["name"] for v in C.read_images(get("--input_path"))]
            shutil.copytree(get("--image_path"), get("--output_path") / "images")
            toy.write_binary(get("--output_path") / "sparse", [v for v in self.ring if v["name"] in self.solved], lens=self.lens)

    def train(self, argv, lease_fn=None):
        self.trained.append(argv)
        w, code = Path(argv[0]), self.train_codes[min(len(self.trained), len(self.train_codes)) - 1]
        if code in (2, 3, 4, 8):                                    # 還沒開始訓練就被擋下來，不會留下任何紀錄
            return code
        if self.arg(-1, "--start") != "0":                          # 接著跑：真的外殼會把上次的成品放在訓練資料旁邊當起點
            (w / "tiles" / "init.ply").write_bytes(b"ply")
        step = {5: 1000, 6: self.crash_at, 7: self.crash_at}.get(code, 3000)
        if step:
            toy.splat(w / "out" / f"export_{step}.ply", people=20000)      # 只看頭那一小塊也要夠密，不然會被當成沒連在一起
        if code == 0:                                               # 跟訓練工具一樣：照檔名排，每 8 塊留 1 塊算出來給人比
            (w / "out" / "eval_3000").mkdir(exist_ok=True)
            for f in sorted((w / self.arg(-1, "--data") / "images").glob("*.png"))[::8]:
                shutil.copyfile(f, w / "out" / "eval_3000" / f.name)
        (w / "out" / "stats.json").write_text(json.dumps({"seconds": 600.0, "vram_peak_mib": 9000 if code == 5 else 13000, "exit": 0,
                                                           "stopped": "快到租約上限" if code == 5 else "", "last_export": step}), encoding="utf-8")
        return code

    def build(self, result, out, blender, **kw):
        self.built.append((result["spec"]["camera"]["framing"], [round(v, 3) for v in next(b for b in result["boxes"] if b["name"] == "subject")["size"]], Path(out).name, kw))

    def go(self, *extra, src="拍的"):
        @contextlib.contextmanager
        def lease(job, need, wait, project=""):
            self.leased = getattr(self, "leased", []) + [job]
            yield {"ok": True}
        true_live = U.live_files

        @contextlib.contextmanager
        def live(a, w, rep):
            self.real_live -= 1
            if self.real_live >= 0:
                with true_live(a, w, rep):
                    yield
            else:
                yield
                rep["即時"] = {"點": 1}
        with mock.patch.object(U, "live_files", live), mock.patch.object(U, "call", self.colmap), mock.patch.object(U.train, "main", self.train), mock.patch.object(U.planner, "build", self.build), \
                mock.patch.object(U.blender_live, "run_script", self.views):
            return quiet(U.main, [str(self.d / src), "--out", str(self.d / "w"), "--colmap", "colmap", "--brush", "brush", "--home", str(self.d / "home"),
                                  "--blender-mode", "background", *extra], lease_fn=lease)

    def views(self, blender, script, argv, session=None, log=None, timeout=3600):
        """假的「從照片的相機再算一次」：直接交出照片本身，所以疊圖一定完全對得上。"""
        argv = [str(v) for v in argv]
        out, names = Path(argv[argv.index("--out") + 1]), argv[argv.index("--names") + 1].split(",")
        out.mkdir(parents=True, exist_ok=True)
        for n in names:
            shutil.copyfile(out.parents[3] / "train" / "images" / n, out / (Path(n).stem + ".png"))
        self.viewed = getattr(self, "viewed", []) + [(script, names)]
        return ""

    def test_whole_flow_then_resume_and_redo(self):
        self.real_live = 1
        code, said = self.go("--blender", "blender", "--height-m", "1.7")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        rep = json.loads((w / "report.json").read_text(encoding="utf-8"))
        self.assertTrue((w / "out" / "live" / "live.json").is_file(), rep["即時"])                # 這一次是真的做出來的
        self.assertEqual(list(rep), ["設定", "補角度", "用時", "畫面", "角度", "曝光", "去背", "訓練", "裁切", "分段", "比分", "算圖模式", "算圖", "即時", "疊圖", "成果頁"])
        self.assertEqual((rep["設定"]["來源"], rep["設定"]["張數"], rep["補角度"][:2], rep["算圖模式"]), ("繞拍", 72, "不用", "不開視窗"))
        self.assertEqual(rep["畫面"]["留下"], 72)
        self.assertEqual((rep["角度"]["算得出位置"], rep["角度"]["最大缺口"]), (72, 15))
        self.assertEqual((rep["曝光"]["做"], "共同點" in rep["曝光"]["說明"]), (False, True))      # 假的校正結果沒有共同點：說明原因，照樣往下走
        self.assertEqual(rep["訓練"], {"步數": 30000, "解析度": 1080, "點數上限": 1000000, "小塊": 72, "分鐘": 20.0, "顯存最高_MiB": 13000, "降級": []})   # 兩段的時間加起來，顯存取最高
        self.assertEqual(rep["比分"], {"張數": 9, "平均_dB": 99.0, "最差_dB": 99.0})
        self.assertGreater(rep["裁切"]["留下"], 1900)
        # COLMAP：用處理器、照片模式、同一台相機；校正時用畫面最多的那一組
        a, f, b = self.calls
        self.assertEqual([a[a.index(k) + 1] for k in ("--data_type", "--single_camera", "--use_gpu", "--dense")], ["individual", "1", "0", "0"])
        self.assertNotIn("--single_camera_per_folder", a)
        self.assertNotIn("鏡頭", rep["角度"])                                                     # 全部同一種拍法：不用提
        self.assertTrue(f[f.index("--input_path") + 1].replace("\\", "/").endswith("colmap/sparse/0"))
        self.assertEqual(b[b.index("--input_path") + 1], f[f.index("--output_path") + 1])
        self.assertTrue((w / "train" / "sparse" / "0" / "images.bin").exists())
        self.assertEqual(len(list((w / "train" / "images").glob("*.png"))), 72)
        self.assertEqual(list((w / "train").rglob("*.ply")), [])                                # 訓練資料旁邊沒有模型檔
        # 練完只留最後一份模型和拿來比分的那幾塊：中間的存檔、拿去學的小塊一件就好幾 GB，練完就用不到
        for d in (w, w / "parts" / "head"):
            self.assertEqual([f.name for f in (d / "out").glob("export_*.ply")], ["export_3000.ply"])
            self.assertEqual({f.name for f in (d / "tiles" / "images").iterdir()}, {f.name for f in (d / "out" / "eval_3000").iterdir()})
            self.assertEqual(list((d / "tiles").glob("*.ply")), [])
        # 訓練：第二次從第一次存到的地方接著跑；第三次是頭（畫面是雜訊、找不到臉，改用身高推頭在哪）
        self.assertEqual([t[t.index("--start") + 1] for t in self.trained], ["0", "1000", "0"])
        self.assertEqual([Path(t[0]).name for t in self.trained], ["w", "w", "head"])
        self.assertTrue(all("--dense" in t for t in self.trained))                               # 每一個模型的點都長得密
        # 算圖：特寫一次，全身、上半身、臉各轉一圈，大小照實際身高換算；每一件各借一次顯卡
        self.assertEqual([(f, n) for f, _, n, _ in self.built], [("close", "close"), ("medium", "turn"), ("medium", "turn_upper"), ("medium", "turn_face")])
        self.assertAlmostEqual(self.built[0][1][2], 1.7, places=2)
        self.assertEqual((self.built[0][3]["render"], self.built[1][3]["turntable"], self.built[1][3]["aspect"]), (True, 72, 0.75))
        self.assertEqual(self.leased, ["3D 人像算圖：特寫", "3D 人像算圖：全身", "3D 人像算圖：上半身", "3D 人像算圖：臉", "3D 人像疊圖：整個人"])
        self.assertEqual([v["名稱"] for v in json.loads((w / "out" / "render" / "views.json").read_text(encoding="utf-8"))], ["全身", "上半身", "臉"])
        # 疊圖：繞一圈平均挑 8 張，跟照片比；假的算圖就是照片本身，所以全部過關
        self.assertEqual((self.viewed[0][0], len(self.viewed[0][1])), ("blender_views", 8))
        self.assertEqual((rep["疊圖"]["張數"], rep["疊圖"]["過關"], rep["疊圖"]["總結"]["位移_px"]), (8, 8, 0.0))
        self.assertTrue((w / "out" / "成果.html").is_file())
        self.assertFalse((w / "交接單.md").exists())                                              # 全部過關就不留交接單
        # 再跑一次：全部做過了，什麼都不重跑
        code, said = self.go("--blender", "blender")
        self.assertEqual((code, len(self.trained), len(self.calls), len(self.built)), (0, 3, 3, 4))
        self.assertEqual(said.count("做過了"), 12)
        self.assertIn("沒有真照片要當錨點", quiet(lambda: self.go("--redo", "錨點"))[0][1])           # 一般拍攝那條路：錨點這一步什麼都不做
        self.assertEqual(len(list((w / "train" / "images").glob("*.png"))), 72)
        self.assertEqual([Path(t[0]).name for t in self.trained[3:]], ["w", "head"])               # 沒給身高，推出來的頭換了位置，所以頭也重新訓練
        # 從裁切重做：前面的不動；分段在裁切後面，所以頭重新訓練
        code, _ = self.go("--blender", "blender", "--redo", "裁切")
        self.assertEqual((code, [Path(t[0]).name for t in self.trained[5:]], len(self.calls), len(self.built)), (0, ["head"], 3, 8))
        self.assertTrue(json.loads((w / "report.json").read_text(encoding="utf-8"))["分段"]["頭"]["做"])

    def test_each_lens_gets_its_own_camera(self):
        for i in range(0, 72, 3):                                                               # 三張裡有一張是橫拍
            toy.noise(self.d / "拍的" / f"IMG_{i:03d}.png", seed=i, size=(toy.H, toy.W))
        (self.d / "w" / "colmap" / "sparse" / "7").mkdir(parents=True)                          # 上一次留下來的結果：不能被選到
        toy.write_text(self.d / "w" / "colmap" / "sparse" / "7", toy.ring(40))
        with mock.patch.object(U, "STEPS", U.STEPS[:3]):
            code, said = self.go()
        self.assertEqual(code, 0, said)
        a, _, b = self.calls
        self.assertEqual([a[a.index(k) + 1] for k in ("--single_camera", "--single_camera_per_folder")], ["0", "1"])
        img = Path(a[a.index("--image_path") + 1])
        self.assertEqual({d.name: len(list(d.glob("*.png"))) for d in img.iterdir()}, {"0": 48, "1": 24})
        self.assertEqual(self.solved, [v["name"] for v in self.ring])                           # 後面的步驟看到的還是原本的檔名
        self.assertEqual(Path(b[b.index("--image_path") + 1]).name, "frames")
        rep = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(rep["角度"]["鏡頭"], 2)

    def test_colmap_takes_only_as_many_threads_as_the_memory_allows(self):
        """抽特徵點時一條執行緒吃 0.5 GB（2026-12-25 量到 28 條 14.5 GB）。記憶體不夠還全開，它自己或別人的程式會當掉。"""
        used = []
        for spare in (60.0, 9.0, 1.0, None):
            self.calls = []
            shutil.rmtree(self.d / "w", ignore_errors=True)
            with mock.patch.object(U.locate, "spare_memory_gb", lambda spare=spare: spare), mock.patch.object(U.os, "cpu_count", lambda: 28), mock.patch.object(U, "STEPS", U.STEPS[:3]):
                code, said = self.go()
            self.assertEqual(code, 0, said)
            a = self.calls[0]
            used.append(int(a[a.index("--num_threads") + 1]) if "--num_threads" in a else "全開")
        self.assertEqual((used[0], used[3]), ("全開", "全開"))                                     # 夠用、或問不到：不限制
        self.assertTrue(8 <= used[1] <= 14, used)
        self.assertEqual(used[2], 2)

    def test_a_photo_that_hardly_shares_anything_with_the_others_is_left_out(self):
        """靠三、四個點擺的照片，位置可以差到十幾度，拿去訓練會留下錯的影子（2026-12-25 混著 2 倍特寫的相簿量到的）。"""
        self.loose = [self.ring[3]["name"], self.ring[40]["name"]]
        with mock.patch.object(U, "STEPS", U.STEPS[:3]):
            code, said = self.go()
        self.assertEqual(code, 0, said)
        f = self.calls[1]
        self.assertEqual(f[f.index("--min_num_observations") + 1], "30")
        rep = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual((rep["角度"]["算得出位置"], rep["角度"]["畫面"]), (70, 72))
        self.assertEqual(sorted(set(v["name"] for v in self.ring) - set(self.solved)), sorted(self.loose))

    def test_exposure_is_evened_out_before_the_cutout(self):
        order = []

        def fake_even(work):
            order.append(("拉平", len(list((Path(work) / "undistorted" / "images").glob("*.png")))))
            return {"做": True, "張數": 72, "差最多_%": 6.2, "說明": "曝光和白平衡拉到一致", "倍數": {"f_0000.png": [1, 1, 1]}}

        def fake_cut(a, src, dst, **_):
            order.append("去背")
            return "沒有去背模型"
        with mock.patch.object(U.even, "even", fake_even), mock.patch.object(U, "cut_out", fake_cut):
            code, said = self.go()
        self.assertEqual(code, 0, said)
        self.assertEqual(order[:2], [("拉平", 72), "去背"])
        self.assertEqual(sum(x != "去背" for x in order), 1)
        rep = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(rep["曝光"], {"做": True, "差最多_%": 6.2, "說明": "曝光和白平衡拉到一致"})       # 每張的倍數太長，另外存
        self.assertEqual(json.loads((self.d / "w" / "undistorted" / "exposure.json").read_text(encoding="utf-8")), {"f_0000.png": [1, 1, 1]})

    def test_runs_tools_directly_and_reports_a_failed_one(self):
        # COLMAP 的 Windows 版：bin/colmap.exe 旁邊有 plugins/，原本由 COLMAP.bat 設的變數要自己設
        (self.d / "colmap" / "bin").mkdir(parents=True)
        (self.d / "colmap" / "plugins").mkdir()
        env = U.tool_env(self.d / "colmap" / "bin" / "colmap.exe")
        self.assertEqual(env["QT_PLUGIN_PATH"].split(U.os.pathsep)[0], str((self.d / "colmap" / "plugins").resolve()))
        self.assertIn("PATH", {k.upper() for k in env})                          # 其他環境變數都還在
        self.assertIsNone(U.tool_env(self.d / "別的工具" / "tool.exe"))
        # 真的叫一個程式：輸出進紀錄檔；結束碼不是 0 就停，並說紀錄在哪
        log = self.d / "tool.log"
        U.call([sys.executable, "-c", "print('done-123')"], log)
        self.assertIn("done-123", log.read_text(encoding="utf-8", errors="replace"))
        with self.assertRaises(U.Stop) as e:
            U.call([sys.executable, "-c", "import sys; sys.exit(3)"], log)
        self.assertIn("結束碼 3", str(e.exception))
        self.assertIn("tool.log", str(e.exception))

    def test_stops_at_the_capture_check_and_says_why(self):
        for i in range(8):
            toy.noise(self.d / "太少" / f"a{i}.png", seed=i)
        code, said = self.go("--input", "繞拍", src="太少")                 # 只有 8 張本來會當成「照片」；這裡明講是繞拍，才會進拍攝檢查
        self.assertEqual(code, 1)
        self.assertIn("停在「挑畫面」", said)
        self.assertIn("至少要 20 張", said)
        self.assertEqual((self.calls, json.loads((self.d / "w" / "run.json").read_text(encoding="utf-8"))["done"]), ([], ["補角度"]))
        code, said = self.go()                                       # 同一個工作資料夾換了來源
        self.assertEqual(code, 2)
        self.assertIn("換一個 --out", said)

    def test_stops_when_one_side_was_not_shot(self):
        self.ring = toy.ring(24, sweep=200)
        code, said = self.go()
        self.assertEqual(code, 1)
        self.assertIn("停在「相機位置」", said)
        self.assertIn("沒拍到", said)
        self.assertEqual(self.trained, [])

    def test_training_failure_is_reported_and_can_continue_later(self):
        self.train_codes = [4]
        code, said = self.go()
        self.assertEqual(code, 1)
        self.assertIn("停在「訓練」", said)
        self.train_codes = [4, 0]                                    # 之後再跑同一行：前面三步不重做，直接訓練
        code, said = self.go()
        self.assertEqual((code, len(self.calls)), (0, 3), said)
        self.assertIn("沒有 Blender", said)

    def arg(self, i, name):
        return self.trained[i][self.trained[i].index(name) + 1]

    def generated(self, n=24, scale=3):
        """假裝是生成模型吐出來的一圈畫面（檔名是數字）、另外算好的相機，和第一格放大後的「真照片」。"""
        ring = toy.ring(n, elevations=(0,))
        for i, v in enumerate(ring):
            v["name"] = f"{i:04d}.png"
            toy.noise(self.d / "生成" / v["name"], seed=100 + i, blur=2)
        toy.write_text(self.d / "相機", ring)
        (self.d / "相機" / "points.ply").write_bytes(b"ply")              # 別的工具順手留下的模型檔，不能跟著進訓練資料
        with Image.open(self.d / "生成" / "0000.png") as im:
            im.resize((toy.W * scale, toy.H * scale), Image.LANCZOS).save(self.d / "真照片.png")
        self.train_codes = [0]
        return ring

    def test_one_photo_route_makes_the_real_photo_the_heaviest_view(self):
        ring = self.generated()
        code, said = self.go("--sparse", str(self.d / "相機"), "--anchor", str(self.d / "真照片.png"), src="生成")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        self.assertEqual(self.calls, [])                                                       # 相機已經算好，不跑 COLMAP
        rep = json.loads((w / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(rep["畫面"], {"留下": 24, "重拍": [], "注意": ["畫面全部照用，沒有再挑"]})
        self.assertEqual({k: rep["錨點"][k] for k in ("真照片", "對上的畫面", "放了幾份", "拿去學的份數", "照片", "沒用上")},
                         {"真照片": [960, 720], "對上的畫面": "0000.png", "放了幾份": 8, "拿去學的份數": 7, "照片": 1, "沒用上": 0})
        self.assertGreater(rep["錨點"]["跟那一格的相似度"], 0.95)
        self.assertEqual((rep["比分"]["張數"], rep["比分"]["真照片那一面_dB"]), (4, 99.0))      # 8 份裡剛好 1 份被留下來比分
        # 訓練資料：24 格原樣（檔名沒改）加 8 份真照片，沒有模型檔
        names = sorted(f.name for f in (w / "train" / "images").glob("*.png"))
        self.assertEqual(names, [f"{i:04d}.png" for i in range(24)] + [f"anchor_{i}.png" for i in range(8)])
        with Image.open(w / "train" / "images" / "anchor_3.png") as im:
            self.assertEqual(im.size, (960, 720))
        self.assertEqual(list((w / "train").rglob("*.ply")), [])
        # 相機檔：多一台解析度三倍的相機，8 份都掛在第一格的位置
        sp = w / "train" / "sparse" / "0"
        cams, views = C.read_cameras(sp), C.read_images(sp)
        self.assertEqual(cams[2], {"model": "PINHOLE", "w": 960, "h": 720, "fx": 900.0, "fy": 900.0, "cx": 480.0, "cy": 360.0})
        mine = [v for v in views if v["name"].startswith("anchor_")]
        self.assertEqual((len(views), len(mine), {v["camera_id"] for v in mine}), (32, 8, {2}))
        for v in mine:
            np.testing.assert_allclose(v["q"] + v["t"], tuple(ring[0]["q"]) + tuple(ring[0]["t"]), atol=1e-12)
        self.assertEqual(self.arg(0, "--max-resolution"), "1080")
        # 從錨點重做：不會加兩次
        code, _ = self.go("--sparse", str(self.d / "相機"), "--anchor", str(self.d / "真照片.png"), "--anchor-weight", "3", "--redo", "錨點", src="生成")
        self.assertEqual((code, len(C.read_images(sp)), len(list((w / "train" / "images").glob("anchor_*.png")))), (0, 28, 4))

    def test_the_background_colour_on_the_photos_edge_is_taken_off(self):
        """草地前面拍的人，邊緣那一圈沾到綠色：拿去訓練的那一份換成裡面的顏色，透明度和裡面都不動，驗收用的原本那一份不改。"""
        y, x = np.mgrid[:400, :300]
        far = np.hypot(x - 150, y - 200) - 90
        alpha, skin, grass = np.clip(.5 - far / 4, 0, 1), np.array([200, 150, 130.]), np.array([20, 120, 20.])
        rgb = skin * alpha[..., None] + grass * (1 - alpha[..., None])
        a = np.dstack([rgb, alpha * 255]).round().astype(np.uint8)
        cut, clean = self.d / "cut", self.d / "clean"
        cut.mkdir()
        Image.fromarray(a).save(cut / "anchor.png")
        Image.fromarray(a[..., :3]).save(cut / "anchor1.png")                                     # 沒有透明度的（去背沒做成）照原樣
        self.assertEqual(U.clean_edges(cut, clean), clean)
        got = np.asarray(Image.open(clean / "anchor.png")).astype(int)
        seen = alpha > .05
        self.assertGreater(int(np.abs(a[..., :3].astype(int) - skin)[seen].max()), 100)
        self.assertLessEqual(int(np.abs(got[..., :3] - skin)[seen].max()), 6)
        np.testing.assert_array_equal(got[..., 3], a[..., 3])
        np.testing.assert_array_equal(got[alpha == 1][:, :3], a[alpha == 1][:, :3])
        np.testing.assert_array_equal(np.asarray(Image.open(clean / "anchor1.png")), a[..., :3])
        np.testing.assert_array_equal(np.asarray(Image.open(cut / "anchor.png")), a)

    def test_the_photo_is_matched_to_the_frame_it_looks_like(self):
        ring = self.generated()
        with Image.open(self.d / "生成" / "0005.png") as im:                                    # 這次真照片其實是第 6 格
            im.resize((toy.W * 2, toy.H * 2), Image.LANCZOS).save(self.d / "真照片.png")
        code, said = self.go("--sparse", str(self.d / "相機"), "--anchor", str(self.d / "真照片.png"), src="生成")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        self.assertEqual(json.loads((w / "report.json").read_text(encoding="utf-8"))["錨點"]["對上的畫面"], "0005.png")
        v = next(v for v in C.read_images(w / "train" / "sparse" / "0") if v["name"] == "anchor_0.png")
        np.testing.assert_allclose(v["q"] + v["t"], tuple(ring[5]["q"]) + tuple(ring[5]["t"]), atol=1e-12)
        # 指定哪一格：照指定的
        code, _ = self.go("--sparse", str(self.d / "相機"), "--anchor", str(self.d / "真照片.png"), "--anchor-frame", "0005.png", "--redo", "錨點", src="生成")
        self.assertEqual(code, 0)
        code, said = self.go("--sparse", str(self.d / "相機"), "--anchor", str(self.d / "真照片.png"), "--anchor-frame", "沒有這格.png", "--redo", "錨點", src="生成")
        self.assertEqual(code, 1)
        self.assertIn("沒有「沒有這格.png」這一格", said)

    def test_wrong_photo_is_refused(self):
        self.generated()
        toy.noise(self.d / "別張.png", seed=999, size=(960, 720), blur=2)
        base = ("--sparse", str(self.d / "相機"))
        code, said = self.go(*base, "--anchor", str(self.d / "別張.png"), src="生成")
        self.assertEqual(code, 1)
        self.assertIn("停在「錨點」", said)
        self.assertIn("對不起來", said)
        self.assertEqual((self.trained, list((self.d / "w" / "train" / "images").glob("anchor_*"))), ([], []))
        toy.noise(self.d / "方的.png", seed=100, size=(900, 900))                               # 長寬比不一樣：一定不是同一個取景
        code, said = self.go(*base, "--anchor", str(self.d / "方的.png"), src="生成")
        self.assertEqual(code, 1)
        self.assertIn("長寬比不一樣", said)
        code, said = self.go(*base, "--anchor", str(self.d / "不存在.png"), src="生成")
        self.assertEqual(code, 1)
        self.assertIn("找不到真照片", said)
        code, said = self.go(*base, "--anchor", str(self.d / "別張.png"), "--force", src="生成")     # 明說要硬跑
        self.assertEqual(code, 0, said)

    def test_a_phone_photo_lying_on_its_side_is_turned_upright(self):
        self.generated()
        with Image.open(self.d / "真照片.png") as im:
            exif = Image.Exif()
            exif[0x0112] = 6                                                                   # 手機的註記：顯示時要順時針轉 90 度
            im.rotate(90, expand=True).save(self.d / "直拍.jpg", quality=95, exif=exif)
        code, said = self.go("--sparse", str(self.d / "相機"), "--anchor", str(self.d / "直拍.jpg"), src="生成")
        self.assertEqual(code, 0, said)
        with Image.open(self.d / "w" / "anchor" / "src" / "anchor.png") as im:
            self.assertEqual((im.size, im.getexif().get(0x0112)), ((960, 720), None))            # 轉正了，也沒有帶著拍攝資訊
        self.assertEqual(json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["錨點"]["對上的畫面"], "0000.png")

    def test_cameras_made_elsewhere_must_fit_the_frames(self):
        ring = self.generated()
        toy.write_binary(self.d / "有變形", ring)
        code, said = self.go("--sparse", str(self.d / "有變形"), src="生成")
        self.assertEqual(code, 1)
        self.assertIn("帶著鏡頭變形（SIMPLE_RADIAL）", said)
        toy.write_text(self.d / "多一格" / "sparse" / "0", ring + [dict(ring[0], id=99, name="9999.png")])     # 放在 sparse/0/ 底下也找得到
        code, said = self.go("--sparse", str(self.d / "多一格"), "--redo", "挑畫面", src="生成")
        self.assertEqual(code, 1)
        self.assertIn("「9999.png」不在畫面裡", said)
        code, said = self.go("--sparse", str(self.d / "空的"), "--redo", "挑畫面", src="生成")
        self.assertEqual(code, 1)
        self.assertIn("找不到 images.bin 或 images.txt", said)
        code, said = self.go("--sparse", str(self.d / "相機"), "--redo", "挑畫面", src="拍的")       # 換成另一批畫面：檔名對不上（IMG_000.png…）
        self.assertEqual(code, 1)
        self.assertIn("「0000.png」不在畫面裡（共 24 張對不上）", said)
        (self.d / "只有影片").mkdir()
        with mock.patch.object(U, "call", self.colmap):
            code, said = quiet(U.main, [str(self.d / "只有影片"), "--out", str(self.d / "w2"), "--sparse", str(self.d / "相機"), "--brush", "brush", "--home", str(self.d / "home")])
        self.assertEqual(code, 2)
        self.assertIn("來源裡沒有圖片", said)
        with self.assertRaises(SystemExit):                                                     # 兩個都沒給：不知道相機位置從哪來
            quiet(U.main, [str(self.d / "生成"), "--out", str(self.d / "w3"), "--brush", "brush", "--home", str(self.d / "home")])

    def test_one_photo_with_colmap_and_cutout(self):
        """沒有另外算相機：生成的畫面交給 COLMAP。有去背模型：畫面、真照片各去背一次，頭裁下來的那幾張再去一次。"""
        self.generated()
        self.ring, self.lens, cut = toy.ring(24, elevations=(0,)), False, []
        for i, v in enumerate(self.ring):
            v["name"] = f"{i:04d}.png"

        def fake_matte(argv, lease_fn=None):
            src, dst = Path(argv[0]), Path(argv[1])
            dst.mkdir(parents=True, exist_ok=True)
            for f in sorted(src.glob("*.png")):
                with Image.open(f) as im:
                    im = im.convert("RGBA")
                    im.putalpha(128)
                    im.save(dst / f.name)
            cut.append((src.name, len(list(src.glob("*.png")))))
            return 0
        with mock.patch.object(U.matte, "main", fake_matte):
            code, said = self.go("--anchor", str(self.d / "真照片.png"), "--matte", "model.safetensors", src="生成")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        self.assertEqual([c[1] for c in self.calls], ["automatic_reconstructor", "image_filterer", "image_undistorter"])
        self.assertEqual(sorted(f.name for f in (w / "frames").glob("*.png")), [f"{i:04d}.png" for i in range(24)])      # 給了真照片：畫面不挑、不改名
        self.assertEqual(cut, [("images", 24), ("src", 1), ("images", len(list((w / "parts" / "head" / "train" / "images").glob("*.png"))))])
        for n in ("0003.png", "anchor_0.png", "anchor_7.png"):
            with Image.open(w / "train" / "images" / n) as im:
                self.assertEqual(im.mode, "RGBA", n)
        self.assertEqual(len(C.read_images(w / "train" / "sparse" / "0")), 32)

    def test_tries_the_best_quality_first_and_steps_down_until_it_fits(self):
        self.train_codes = [6, 7, 0]                                 # 第一級顯存快滿、第二級當掉、第三級跑完
        with mock.patch.object(U, "rungs", lambda frames, top=0: [(3840, 6_000_000), (2160, 4_000_000), (1920, 3_000_000)]):
            code, said = self.go()
        self.assertEqual(code, 0, said)
        self.assertEqual([(self.arg(i, "--max-resolution"), self.arg(i, "--max-splats"), self.arg(i, "--start")) for i in range(3)],
                         [("3840", "6000000", "0"), ("2160", "4000000", "0"), ("1920", "3000000", "0")])
        got = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["訓練"]
        self.assertEqual((got["解析度"], got["點數上限"]), (1920, 3000000))
        self.assertEqual([(x["解析度"], x["原因"]) for x in got["降級"]], [(3840, "顯存快滿了"), (2160, "跑到一半當掉")])

    def test_big_pictures_go_to_the_trainer_in_pieces(self):
        """一張畫面太大，訓練工具會整張算成黑的（tiles.py）。交給它的是切好的小塊；裁切、疊圖照舊用整張的。"""
        with mock.patch.object(U.tiles, "SIDE", 200):
            code, said = self.go("--no-parts")
        self.assertEqual(code, 0, said)
        w = self.d / "w"
        n = len(U.tiles.read(w / "tiles"))
        self.assertGreater(n, 72)
        self.assertEqual([self.arg(i, "--data") for i in range(2)], ["tiles", "tiles"])
        rep = json.loads((w / "report.json").read_text(encoding="utf-8"))
        self.assertEqual((rep["訓練"]["小塊"], rep["比分"]["張數"], rep["比分"]["平均_dB"]), (n, -(-n // 8), 99.0))
        self.assertEqual(len(list((w / "train" / "images").glob("*.png"))), 72)

    def test_more_pieces_get_more_steps(self):
        """每一塊都要練到差不多的次數：照片多、畫面大，切出來的塊多，步數就跟著多。使用者指定幾步就照他的。"""
        self.assertEqual([U.enough(n) for n in (1, 72, 100_000)], [U.FEWEST, U.FEWEST, U.MOST])
        self.train_codes, w = [0], self.d / "w"
        with mock.patch.object(U.tiles, "SIDE", 200), mock.patch.object(U, "FEWEST", 1000):
            code, said = self.go()
            self.assertEqual(code, 0, said)
            n, head = (len(U.tiles.read(d / "tiles")) for d in (w, w / "parts" / "head"))
            self.assertEqual([int(self.arg(i, "--steps")) for i in range(2)], [U.enough(n), U.enough(head)])           # 頭的塊數不同，步數各算各的
            self.assertNotEqual(U.enough(n), U.enough(head))
            self.assertEqual(json.loads((w / "out" / "rung.json").read_text(encoding="utf-8"))["步數"], U.enough(n))      # 進度頁要知道總共幾步
            self.assertEqual(json.loads((w / "report.json").read_text(encoding="utf-8"))["訓練"]["步數"], U.enough(n))
            self.trained = []
            self.assertEqual(self.go("--steps", "3000", "--redo", "訓練")[0], 0)
            self.assertEqual([self.arg(i, "--steps") for i in range(2)], ["3000", "3000"])

    def test_a_lower_level_trains_on_smaller_pictures(self):
        self.train_codes = [6, 0]
        with mock.patch.object(U, "rungs", lambda frames, top=0: [(320, 4_000_000), (160, 2_000_000)]):
            code, said = self.go("--no-parts")
        self.assertEqual(code, 0, said)
        cams = C.read_cameras(self.d / "w" / "tiles" / "sparse" / "0")
        self.assertEqual({(c["w"], c["h"], c["fx"]) for c in cams.values()}, {(160, 120, toy.F / 2)})

    def test_black_pictures_are_not_taken_as_a_result(self):
        """點太多時，訓練工具會把整張畫面算成黑的，照樣說跑完了（2026-12-25 實測）。看它自己留的驗收圖，有黑的就降一級重來。"""
        self.train_codes, real = [0], self.train

        def train(argv, lease_fn=None):
            code = real(argv, lease_fn)
            if len(self.trained) == 1:
                f = sorted((Path(argv[0]) / "out" / "eval_3000").glob("*.png"))[2]
                Image.new("RGB", (toy.W, toy.H)).save(f)
            return code
        self.train = train
        with mock.patch.object(U, "rungs", lambda frames, top=0: list(self.LEVELS)):
            code, said = self.go("--no-parts")
        self.assertEqual(code, 0, said)
        self.assertEqual([self.arg(i, "--max-splats") for i in range(len(self.trained))], ["6000000", "4000000"])
        got = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(([x["原因"] for x in got["訓練"]["降級"]], got["比分"]["最差_dB"]), (["點太多，有些畫面算成全黑"], 99.0))

    def test_a_crash_goes_on_from_the_last_save_before_the_quality_drops(self):
        """中途當掉常常是別的程式把記憶體用光（2026-12-25 遇過），不是這一級太大。先從存到的地方接著跑，同一個地方又當掉才降級。"""
        self.train_codes, self.crash_at = [7, 0, 0], 2000
        with mock.patch.object(U, "rungs", lambda frames, top=0: list(self.LEVELS)):
            code, said = self.go("--no-parts")
        self.assertEqual(code, 0, said)
        self.assertEqual([(self.arg(i, "--max-resolution"), self.arg(i, "--start")) for i in range(len(self.trained))], [("3840", "0"), ("3840", "2000")])
        self.assertEqual(json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["訓練"]["降級"], [])
        self.trained, self.train_codes = [], [7, 7, 0]
        with mock.patch.object(U, "rungs", lambda frames, top=0: list(self.LEVELS)):
            code, said = self.go("--no-parts", "--redo", "訓練")
        self.assertEqual(code, 0, said)
        self.assertEqual([(self.arg(i, "--max-resolution"), self.arg(i, "--start")) for i in range(3)], [("3840", "0"), ("3840", "2000"), ("2160", "0")])

    def test_when_the_card_fills_up_it_goes_on_from_the_last_save_without_new_points(self):
        """點長到裝不下時，上次存檔的那些點還裝得下。從那裡接著練、不再長新的點，比降一級從頭來省時間，也比較清楚。"""
        self.train_codes, self.crash_at = [6, 5, 0], 500
        with mock.patch.object(U, "rungs", lambda frames, top=0: list(self.LEVELS)):
            code, said = self.go("--no-parts")
        self.assertEqual(code, 0, said)
        self.assertEqual([(self.arg(i, "--max-resolution"), self.arg(i, "--start")) for i in range(3)], [("3840", "0"), ("3840", "500"), ("3840", "1000")])
        saved = U.crop.count(self.d / "w" / "out" / "export_3000.ply")                # 假的訓練每次存檔的點數都一樣
        self.assertEqual([self.arg(i, "--max-splats") for i in range(3)], ["6000000", str(saved), str(saved)])
        self.assertEqual(json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["訓練"]["降級"], [])

    def test_gives_up_plainly_when_even_the_lowest_setting_does_not_fit(self):
        self.train_codes = [6]
        code, said = self.go()
        self.assertEqual(code, 1)
        self.assertIn("降到最低一級顯存還是不夠", said)

    LEVELS = [(3840, 6_000_000), (2160, 4_000_000), (1920, 3_000_000)]

    def test_steps_down_when_another_program_sits_on_the_memory(self):
        self.train_codes = [8, 8, 0]                                 # 前兩級都是輪到了但空的顯存不夠
        with mock.patch.object(U, "rungs", lambda frames, top=0: list(self.LEVELS)):
            code, said = self.go()
        self.assertEqual(code, 0, said)
        self.assertEqual([self.arg(i, "--max-resolution") for i in range(3)], ["3840", "2160", "1920"])
        got = json.loads((self.d / "w" / "report.json").read_text(encoding="utf-8"))["訓練"]
        self.assertEqual([(x["解析度"], x["原因"]) for x in got["降級"]], [(3840, "別的程式佔著顯存"), (2160, "別的程式佔著顯存")])
        self.assertIn("要最高畫質", said)                             # 說清楚怎樣才拿得到最高畫質，不是默默降級

    def test_says_what_to_do_when_even_the_lowest_setting_cannot_borrow(self):
        self.train_codes = [8]
        code, said = self.go()
        self.assertEqual(code, 1)
        self.assertIn("別的程式佔著顯存", said)

    def test_half_a_training_is_kept_when_the_memory_is_taken_in_between(self):
        self.train_codes = [5, 8]                                    # 跑了一段，要接著跑時顯存被別的程式佔走
        with mock.patch.object(U, "rungs", lambda frames, top=0: list(self.LEVELS)):
            code, said = self.go()
            self.assertEqual((code, len(self.trained)), (1, 2))      # 停下來等，不降級：跑好的那一段還在
            self.train_codes = [5, 8, 0]
            code, said = self.go()
        self.assertEqual(code, 0, said)
        self.assertEqual((self.arg(2, "--start"), self.arg(2, "--max-resolution")), ("1000", "3840"))

    def test_picks_up_the_same_setting_after_the_lease_ran_out(self):
        self.train_codes = [5, 4]                                    # 跑了一段，接著跑的時候借不到顯卡
        self.assertEqual(self.go()[0], 1)
        (self.d / "w" / "tiles" / "記號").write_text("x")
        self.train_codes = [5, 4, 0]                                 # 之後再跑同一行
        code, said = self.go()
        self.assertEqual(code, 0, said)
        self.assertTrue((self.d / "w" / "tiles" / "記號").exists())   # 切好的小塊不用重切
        self.assertEqual([self.arg(i, "--start") for i in range(3)], ["0", "1000", "1000"])         # 第三次從存到的地方接，不是從頭

    def test_the_top_level_fits_on_the_card(self):
        """2026-12-25 在 16 GB 的卡上量的，訓練自己用掉：3840 長邊 200 萬點 7,859 MiB、400 萬點 11,322 MiB。桌面和瀏覽器平常另外佔 3,400。"""
        side, points = U.LADDER[0]
        self.assertEqual(side, 3840)
        self.assertLess(7859 + (11322 - 7859) * (points / 1e6 - 2) / 2 + 3400, 16311 - U.train.HEADROOM_MIB)
        self.assertTrue(7859 < U.train.need_mib(side) < 11322)                                                 # 不用照點數上限借：長到裝不下時自己會停止長新的點

    def test_no_level_asks_for_more_points_than_the_trainer_can_draw(self):
        """2026-12-25 實測：練到 400 萬點時，點多的那幾塊整塊算成黑的（訓練工具一張最多記得住約 1,678 萬筆「點蓋到哪一格」），白練 26 分鐘；200 萬點沒有這個問題。"""
        self.assertLessEqual(max(n for _, n in U.LADDER), 2_000_000)
        self.assertEqual([n for _, n in U.LADDER], sorted((n for _, n in U.LADDER), reverse=True))              # 解析度降級時點數不會變多

    def test_which_settings_to_try_depends_on_the_frames(self):
        for size, top, want in (((3840, 80), 0, 3840), ((2560, 80), 0, 2560), ((3840, 80), 2000, 2000), ((640, 80), 0, 1080)):
            d = self.d / f"r{size[0]}_{top}"
            toy.noise(d / "f_0001.png", size=size)
            got = U.rungs(d, top)
            self.assertEqual(got[0][0], want, (size, top))
            self.assertEqual([r for r, _ in got], sorted({r for r, _ in got}, reverse=True))          # 從高排到低，沒有重複
        self.assertEqual(U.rungs(self.d / "r2560_0")[0], (2560, 2_000_000))                             # 表上沒有的大小：用畫面原本的大小
        self.assertEqual(U.rungs(self.d / "r3840_2000", 2000)[:2], [(2000, 2_000_000), (1920, 2_000_000)])       # 指定上限：最高就到那裡
        toy.noise(self.d / "r640_0" / "anchor_0.png", size=(2200, 90))                                   # 生成的畫面很小，但真照片很大：照最大的那一張
        self.assertEqual(U.rungs(self.d / "r640_0")[0], (2200, 2_000_000))

    def test_restarting_training_clears_old_results(self):
        (self.d / "w" / "out").mkdir(parents=True)
        (self.d / "w" / "out" / "export_90000.ply").write_bytes(b"old")
        self.train_codes = [0]
        code, said = self.go()
        self.assertEqual(code, 0, said)
        self.assertFalse((self.d / "w" / "out" / "export_90000.ply").exists())
        self.assertEqual(json.loads((self.d / "w" / "out" / "subject.json").read_text(encoding="utf-8"))["來源"], "export_3000.ply")


if __name__ == "__main__":
    unittest.main()
