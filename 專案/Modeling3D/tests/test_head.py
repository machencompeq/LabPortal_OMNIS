"""頭的細節模型：找臉在哪裡、裁出頭的畫面、接回身體。全部用算出來的假資料，不需要照片、顯卡或 Blender。"""
import json
import math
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
    import colmap_io as C
    import crop
    import head as H
    import toy
    from test_parts import CAM, SHIFT, TALL, TILT, UP, circle, numbered, place
except ImportError:
    np = None

if np is not None:
    import crop
    import head as H

    FACE = np.array([0.09, 0.0, 0.91 * TALL])                    # 臉在這裡（人的座標），朝 +x 那一邊
    SIDE = 0.18                                                  # 臉的方框有多大


def seen_faces(views, wrong=()):
    """假的找臉：相機在臉前面 60 度以內就找得到，方框照遠近算。wrong 裡的畫面另外多報一個不相干的方框。"""
    out = {}
    for v in views:
        p = C.rotation(v["q"]) @ place(FACE) + np.array(v["t"])
        c = CAM[1]
        pos = (-C.rotation(v["q"]).T @ np.array(v["t"]) - SHIFT) @ TILT
        boxes = []
        if (pos - FACE)[0] / np.linalg.norm(pos - FACE) > 0.5 and p[2] > 0:
            boxes.append({"u": c["fx"] * p[0] / p[2] + c["cx"], "v": c["fy"] * p[1] / p[2] + c["cy"], "side": c["fx"] * SIDE / p[2], "front": True})
        if v["name"] in wrong:
            boxes.append({"u": 20.0, "v": 200.0, "side": 40.0, "front": True})
        out[v["name"]] = boxes
    return out


def shots():
    """兩圈遠景、一圈靠近頭的。"""
    return numbered(circle("far_a", dist=3.0) + circle("far_b", dist=2.6, lift=20) + circle("head", n=12, dist=0.9, at=0.91))


@unittest.skipIf(np is None, "沒有 numpy 或 Pillow")
class Find(unittest.TestCase):
    def test_the_face_is_found_in_space_from_boxes_on_the_pictures(self):
        V = shots()
        r = H.meet(V, CAM, seen_faces(V))
        self.assertLess(np.linalg.norm(np.array(r["臉"]) - place(FACE)), 0.01)
        self.assertAlmostEqual(r["方框"], SIDE, delta=0.01)
        self.assertGreater(np.array(r["前"]) @ (TILT @ [1.0, 0, 0]), 0.9)
        self.assertGreaterEqual(r["幾張"], 8)

    def test_boxes_that_do_not_agree_with_the_others_are_ignored(self):
        V = shots()
        r = H.meet(V, CAM, seen_faces(V, wrong={v["name"] for v in V[::3]}))
        self.assertLess(np.linalg.norm(np.array(r["臉"]) - place(FACE)), 0.01)

    def test_too_few_faces_is_no_answer(self):
        V = shots()
        boxes = seen_faces(V)
        few = [n for n, b in boxes.items() if b][:2]
        self.assertIsNone(H.meet(V, CAM, {n: b if n in few else [] for n, b in boxes.items()}))

    def test_without_a_face_the_top_of_the_body_is_used(self):
        rng = np.random.default_rng(0)
        body = np.column_stack([rng.uniform(-.2, .2, 4000), rng.uniform(-.1, .1, 4000), rng.uniform(0, 1.45, 4000)])
        top = rng.normal(0, 1, (2000, 3))
        top = top / np.linalg.norm(top, axis=1)[:, None] * [.09, .1, .125] + [.03, 0, TALL - .125]
        r = H.from_top(place(np.vstack([body, top])), UP, metre=1.0)
        self.assertLess(np.linalg.norm(np.array(r["中心"]) - place([.03, 0, TALL - .12])), 0.03)


@unittest.skipIf(np is None, "沒有 numpy 或 Pillow")
class Cut(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.V = shots()
        (self.d / "images").mkdir()
        for i, v in enumerate(self.V):
            toy.noise(self.d / "images" / v["name"], seed=i)
        rng = np.random.default_rng(1)
        C.write_text(self.d / "sparse", CAM, self.V, place(rng.uniform(-.3, .3, (50, 3)) + [0, 0, 1.4]))
        self.head = H.region({"臉": place(FACE).tolist(), "方框": SIDE, "前": (TILT @ [1.0, 0, 0]).tolist()}, UP)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_point_on_the_head_lands_on_the_same_pixel_of_the_cut_picture(self):
        n = H.write(self.d / "sparse", self.d / "images", self.d / "out", self.head)
        self.assertGreaterEqual(n, H.MIN_VIEWS)
        got, cams = C.read_images(self.d / "out" / "sparse" / "0"), C.read_cameras(self.d / "out" / "sparse" / "0")
        whole = {v["name"]: v for v in self.V}
        p = place(FACE + [0.01, 0.02, -0.03])
        for g in got:
            c, v = cams[g["camera_id"]], whole[g["name"]]
            q = C.rotation(v["q"]) @ p + np.array(v["t"])
            big = CAM[1]["fx"] * q[0] / q[2] + CAM[1]["cx"], CAM[1]["fy"] * q[1] / q[2] + CAM[1]["cy"]
            small = c["fx"] * q[0] / q[2] + c["cx"], c["fy"] * q[1] / q[2] + c["cy"]
            with Image.open(self.d / "images" / g["name"]) as a, Image.open(self.d / "out" / "images" / g["name"]) as b:
                self.assertEqual(b.size, (c["w"], c["h"]))
                self.assertLess(b.size[0] * b.size[1], a.size[0] * a.size[1] + 1)
                at = lambda pic, uv: pic.convert("RGB").getpixel(tuple(int(v + 1e-6) for v in uv))      # noqa: E731
                self.assertEqual(at(a, big), at(b, small))

    LENS = {"model": "SIMPLE_RADIAL", "w": CAM[1]["w"] + 6, "h": CAM[1]["h"] + 4, "fx": CAM[1]["fx"], "fy": CAM[1]["fy"], "cx": CAM[1]["cx"] + 3, "cy": CAM[1]["cy"] + 2} if np is not None else {}

    def dotted(self, k: float, gain=(1.0, 1.0, 1.0)) -> tuple[dict, np.ndarray]:
        """每張畫面都有一張大 k 倍、帶著鏡頭變形的原檔，頭上同一個地方有一個小白點。回傳（原檔的清單, 那個地方在空間裡的位置）。"""
        p, raw, bend = place(FACE + [0.01, 0.02, -0.03]), {}, (0.08, 0.0, 0.0, 0.0)
        (self.d / "photos").mkdir()
        size = round(self.LENS["w"] * k), round(self.LENS["h"] * k)
        yy, xx = np.mgrid[:size[1], :size[0]] + 0.5
        for v in self.V:
            q = C.rotation(v["q"]) @ p + np.array(v["t"])
            x, y = C.bend(bend, q[0] / q[2], q[1] / q[2])
            u, w = (self.LENS["fx"] * x + self.LENS["cx"]) * k, (self.LENS["fy"] * y + self.LENS["cy"]) * k
            a = 60 + 160 * np.exp(-((xx - u) ** 2 + (yy - w) ** 2) / (2 * 3.0 ** 2))
            Image.fromarray((a + 0.5).astype(np.uint8)).convert("RGB").save(self.d / "photos" / v["name"], compress_level=1)
            raw[v["name"]] = {"file": self.d / "photos" / v["name"], "size": size, "cam": self.LENS, "bend": bend, "gain": gain}
        return raw, p

    def sizes(self, p=None) -> dict:
        """裁好的每一張多大。給了 p 就順便量：小白點離「照新相機算的位置」不能差超過 0.15 個像素。"""
        cams, out = C.read_cameras(self.d / "out" / "sparse" / "0"), {}
        for g in C.read_images(self.d / "out" / "sparse" / "0"):
            c, q = cams[g["camera_id"]], None if p is None else C.rotation(g["q"]) @ p + np.array(g["t"])
            with Image.open(self.d / "out" / "images" / g["name"]) as im:
                self.assertEqual(im.size, (c["w"], c["h"]))
                out[g["name"]], a = im.size, np.clip(np.asarray(im.convert("L"), float) - 62, 0, None)
            if p is not None:
                yy, xx = np.mgrid[:c["h"], :c["w"]] + 0.5
                off = (a * xx).sum() / a.sum() - c["fx"] * q[0] / q[2] - c["cx"], (a * yy).sum() / a.sum() - c["fy"] * q[1] / q[2] - c["cy"]
                self.assertLess(np.hypot(*off), 0.15, g["name"])
        return out

    def test_a_bigger_original_gives_a_finer_head_at_the_right_place(self):
        """手機 2,400 萬畫素以上的照片比拿去算相機位置的畫面大。頭從原檔裁，才不會先縮小丟掉細節；鏡頭變形要一起校正。"""
        raw, p = self.dotted(2.0)
        H.write(self.d / "sparse", self.d / "images", self.d / "out", self.head)
        plain = self.sizes()
        H.write(self.d / "sparse", self.d / "images", self.d / "out", self.head, raw)
        fine = self.sizes(p)
        self.assertEqual(sorted(fine), sorted(plain))
        for n, (w, h) in fine.items():
            self.assertEqual((w, h), (2 * plain[n][0], 2 * plain[n][1]))

    def test_the_outline_follows_into_the_finer_picture(self):
        """整張畫面已經去過背：從原檔重新裁的那一塊要帶著同一個輪廓，再細看邊緣時才不用重猜哪裡是人。"""
        raw, p = self.dotted(2.0)
        for v in self.V:                                                                     # 輪廓：白點附近 9 個像素算人
            q = C.rotation(v["q"]) @ p + np.array(v["t"])
            u, w = CAM[1]["fx"] * q[0] / q[2] + CAM[1]["cx"], CAM[1]["fy"] * q[1] / q[2] + CAM[1]["cy"]
            with Image.open(self.d / "images" / v["name"]) as im:
                im = im.convert("RGB")
                im.putalpha(Image.fromarray(np.where(np.hypot(*(np.mgrid[:im.height, :im.width] + 0.5 - np.array([w, u])[:, None, None])) < 9, 255, 0).astype(np.uint8)))
            im.save(self.d / "images" / v["name"])
        H.write(self.d / "sparse", self.d / "images", self.d / "out", self.head, raw)
        self.sizes(p)
        cams = C.read_cameras(self.d / "out" / "sparse" / "0")
        for g in C.read_images(self.d / "out" / "sparse" / "0"):
            c, q = cams[g["camera_id"]], C.rotation(g["q"]) @ p + np.array(g["t"])
            with Image.open(self.d / "out" / "images" / g["name"]) as im:
                self.assertEqual(im.mode, "RGBA")
                y, x = np.nonzero(np.asarray(im)[..., 3] > 127)
            self.assertLess(np.hypot(x.mean() + 0.5 - c["fx"] * q[0] / q[2] - c["cx"], y.mean() + 0.5 - c["fy"] * q[1] / q[2] - c["cy"]), 0.6, g["name"])
            self.assertAlmostEqual(len(x), np.pi * 18 ** 2, delta=60)

    def test_the_head_never_gets_bigger_than_the_training_can_use(self):
        raw, p = self.dotted(2.0)
        H.write(self.d / "sparse", self.d / "images", self.d / "out", self.head)
        top = round(1.3 * max(max(s) for s in self.sizes().values()))                            # 比畫面裡的頭大、比原檔裡的頭小
        with mock.patch.object(H, "TOP", top):
            H.write(self.d / "sparse", self.d / "images", self.d / "out", self.head, raw)
        self.assertEqual(max(max(s) for s in self.sizes(p).values()), top)

    def test_the_original_gets_the_same_exposure_as_its_frame(self):
        raw, _ = self.dotted(1.5, gain=(2.0, 1.0, 0.5))
        H.write(self.d / "sparse", self.d / "images", self.d / "out", self.head, raw)
        for f in (self.d / "out" / "images").glob("*.png"):
            with Image.open(f) as im:
                np.testing.assert_allclose(im.getpixel((0, 0)), (85, 60, 41), atol=1)        # 線性光乘 2 倍、不動、乘一半

    def test_which_frames_have_a_sharper_original(self):
        w, album, big = self.d / "w", self.d / "相簿", [2 * toy.W, 2 * toy.H]
        toy.write_binary(w / "colmap" / "kept", toy.ring(4, elevations=(0,)))
        for n in ("大.jpg", "差不多.jpg", "沒用上.jpg", "舊的.jpg"):
            toy.noise(album / n)
        (w / "undistorted").mkdir()
        (w / "undistorted" / "exposure.json").write_text(json.dumps({"f_0001.png": [1.1, 1.0, 0.9]}), encoding="utf-8")
        rows = [("大.jpg", "f_0001.png", big), ("差不多.jpg", "f_0002.png", [round(1.05 * v) for v in (toy.W, toy.H)]), ("刪掉了.jpg", "f_0003.png", big), ("沒用上.jpg", "f_0099.png", big)]
        older = {"from": "舊的.jpg", "file": "f_0004.png"}                                      # 2026-12-25 以前做的工作沒有記照片多大
        (w / "check.json").write_text(json.dumps({"量測": [older, *({"from": a, "file": f, "size": s} for a, f, s in rows)]}), encoding="utf-8")
        got = H.originals(w, album)
        self.assertEqual(list(got), ["f_0001.png"])
        one = got["f_0001.png"]
        self.assertEqual((one["file"], list(one["size"]), one["gain"], one["bend"], one["cam"]["w"]), (album / "大.jpg", big, [1.1, 1.0, 0.9], (0.01, 0, 0, 0), toy.W))
        self.assertEqual(H.originals(w, album / "大.jpg"), {})                                   # 影片：沒有一張一張的原檔
        self.assertEqual(H.originals(self.d / "相機是別人給的", album), {})

    def test_much_coarser_pictures_are_left_out_when_the_close_ones_go_all_the_way_round(self):
        V = numbered(circle("far", dist=6.0) + circle("head", n=24, dist=0.9, at=0.91))
        self.assertEqual({v["name"][:4] for v, _ in H.pick(V, CAM, self.head)}, {"head"})
        V = numbered(circle("far", dist=6.0) + circle("head", n=24, dist=0.9, at=0.91, sweep=120))       # 近的只繞了一小段：遠的補上沒拍到的角度
        self.assertEqual({v["name"][:4] for v, _ in H.pick(V, CAM, self.head)}, {"far_", "head"})
        V = numbered(circle("a", dist=0.9, at=0.91) + circle("b", dist=0.9, at=0.91))                    # 一樣遠，但是 b 的原檔大 3 倍：b 才是清楚的
        self.assertEqual({v["name"][0] for v, _ in H.pick(V, CAM, self.head, {v["name"]: 3.0 for v in V if v["name"][0] == "b"})}, {"b"})

    def test_pictures_that_only_show_part_of_the_head_are_not_used(self):
        V = numbered(circle("feet", dist=0.9, at=0.2) + circle("head", n=24, dist=0.9, at=0.91))
        self.assertEqual({v["name"][:4] for v, _ in H.pick(V, CAM, self.head)}, {"head"})


@unittest.skipIf(np is None, "沒有 numpy 或 Pillow")
class Join(unittest.TestCase):
    def cloud(self, path, xyz, mark):
        toy.splat(path)
        lines, pts = crop.read_ply(path)
        a = np.zeros(len(xyz), pts.dtype)
        a["x"], a["y"], a["z"] = np.asarray(xyz, np.float32).T
        a["opacity"], a["rot_0"], a["f_dc_0"] = 4.0, 1.0, mark
        crop.write_ply(path, lines, a)

    def test_the_head_comes_from_the_head_model_and_the_rest_from_the_body(self):
        rng = np.random.default_rng(2)
        a, r = rng.uniform(0, 2 * math.pi, 9000), rng.uniform(0, .07, 9000)
        man = np.column_stack([r * np.cos(a), r * np.sin(a), rng.uniform(0, TALL, 9000)])
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self.cloud(d / "body.ply", place(man), 1.0)
            self.cloud(d / "head.ply", place(man), 2.0)
            where = H.region({"臉": place(FACE).tolist(), "方框": SIDE, "前": (TILT @ [1.0, 0, 0]).tolist()}, UP)
            info = H.join(d / "body.ply", d / "head.ply", where, d / "one.ply")
            _, one = crop.read_ply(d / "one.ply")
            z = ((np.stack([one["x"], one["y"], one["z"]], 1) - SHIFT) @ TILT)[:, 2]
            neck = float((np.array(where["脖子"]) - SHIFT) @ UP)
            self.assertTrue((one["f_dc_0"][z > neck + 0.02] == 2).all())
            self.assertTrue((one["f_dc_0"][z < neck - 0.02] == 1).all())
            self.assertGreater(z.max(), TALL - 0.01)
            self.assertLess(abs(len(one) - 9000), 400)                  # 接縫那裡兩邊各半透明，不會破一個洞也不會多一層
            self.assertEqual(info["頭"] + info["身體"], len(one))


if __name__ == "__main__":
    unittest.main()
