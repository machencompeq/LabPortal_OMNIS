"""看懂人（read_net.py）：頭和手的方框、放大看到的怎麼蓋回去、左右怎麼對調。

真的模型要顯示卡，這裡不跑；用假的頂替。跟 PyTorch 有關的（貼回原圖、熱圖換成位置）用生圖服務那個 Python 跑，沒有就跳過。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import locate  # noqa: E402
import read_net as R  # noqa: E402

K = {c: i for i, c in enumerate(R.CLASSES)}


def person(hair_to: int = 700, face: bool = True) -> np.ndarray:
    """1000 高 × 600 寬的假分區圖：頭在 (300, 160)，長頭髮垂到 hair_to，兩隻手在身體兩邊。人面向我們，所以他的左手在畫面右邊。"""
    y, x = np.mgrid[:1000, :600]
    p = np.zeros((1000, 600), np.uint8)
    p[(abs(x - 300) < 90) & (y > 80) & (y < hair_to)] = K["頭髮"]
    p[(abs(x - 300) < 110) & (y > 260) & (y < 640) & (p == 0)] = K["上半身衣服"]
    if face:
        p[((x - 300) / 60) ** 2 + ((y - 180) / 80) ** 2 < 1] = K["臉和脖子"]
        p[(abs(x - 300) < 20) & (y > 205) & (y < 215)] = K["上唇"]
    p[np.hypot(x - 460, y - 600) < 24] = K["左手"]
    p[np.hypot(x - 140, y - 600) < 24] = K["右手"]
    return p


class Boxes(unittest.TestCase):
    def test_left_and_right_swap_when_the_picture_is_mirrored(self):
        self.assertEqual(R.CLASSES[R.MIRROR[K["左手"]]], "右手")
        self.assertEqual([R.MIRROR[i] for i in R.MIRROR], list(range(len(R.CLASSES))))
        self.assertEqual(sum(a != i for i, a in enumerate(R.MIRROR)), 16)

    def test_long_hair_does_not_stretch_the_head_box(self):
        got = R.close_ups(person())
        self.assertEqual(set(got), {"頭", "左手", "右手"})
        x0, y0, x1, y1 = got["頭"]
        self.assertTrue(78 < y0 < 95 and 250 < y1 < 270, got["頭"])                                 # 頭頂到下巴，不是到腰
        self.assertTrue(205 < x0 < 220 and 380 < x1 < 395, got["頭"])                               # 兩邊的頭髮在裡面
        self.assertTrue(430 < got["左手"][0] < 442 and 570 < got["左手"][1] < 580, got["左手"])

    def test_the_back_of_the_head_is_the_top_part_of_the_hair(self):
        x0, y0, x1, y1 = R.close_ups(person(face=False))["頭"]
        self.assertTrue(78 < y0 < 95 and 300 < y1 < 330, (y0, y1))

    def test_a_few_stray_pixels_are_not_a_hand(self):
        p = person()
        p[p == K["右手"]] = 0
        p[900:903, 20:23] = K["右手"]
        self.assertNotIn("右手", R.close_ups(p))
        p = person()
        p[900, 20] = K["左手"]                                                                       # 認錯的一個像素不會把方框拉大
        self.assertGreater(R.close_ups(p)["左手"][0], 430)
        self.assertEqual(R.close_ups(np.zeros((50, 40), np.uint8)), {})

    def test_a_cut_out_picture_is_put_on_grey(self):
        a = np.zeros((40, 30, 4), np.uint8)
        a[10:20, 5:15] = 200, 100, 50, 255
        im, box = R.flat(Image.fromarray(a, "RGBA"))
        self.assertEqual((im.mode, box, im.getpixel((0, 0)), im.getpixel((8, 12))), ("RGB", (5, 10, 15, 20), (128, 128, 128), (200, 100, 50)))
        self.assertEqual(R.flat(Image.new("RGB", (30, 40), "white"))[1], (0, 0, 30, 40))


class Join(unittest.TestCase):
    def test_the_close_up_wins_unless_it_looks_at_the_other_hand(self):
        whole, near = np.zeros((308, 3), np.float32), np.zeros((308, 3), np.float32)
        whole[:] = 100, 100, .8
        near[:] = 103, 101, .9
        near[25] = 160, 100, .9                                                                     # 右手食指：跑到別的地方去了
        near[26] = 102, 100, .1                                                                     # 自己沒把握
        whole[27], near[27] = (10, 10, .1), (160, 100, .9)                                          # 整個人那次根本沒看到，就用放大的
        got = R.join(whole, {"右手": (near, (60, 0, 210, 200))})
        self.assertEqual(got[24].tolist(), near[24].tolist())
        self.assertEqual(got[25].tolist(), whole[25].tolist())
        self.assertEqual(got[26].tolist(), whole[26].tolist())
        self.assertEqual(got[27].tolist(), near[27].tolist())
        self.assertEqual(got[45].tolist(), whole[45].tolist())                                      # 左手的點不歸右手那一塊管
        self.assertEqual(sorted(i for g in R.GROUPS.values() for i in g), sorted({*range(5), *range(21, 63), *range(70, 308)}))


SCRIPT = r'''
import json, sys
import numpy as np, torch
from PIL import Image
sys.path.insert(0, sys.argv[1])
import read_net as R

# 貼回原圖：每一塊的內容就是「自己在圖上的哪裡」，貼完每個像素要等於自己的位置
def where(box, w=96, h=128):
    x0, y0, x1, y1 = box
    x = x0 + (torch.arange(w) + .5) / w * (x1 - x0)
    y = y0 + (torch.arange(h) + .5) / h * (y1 - y0)
    return torch.stack([x[None].expand(h, w), y[:, None].expand(h, w), torch.ones(h, w)])
whole, near = (-20., -10., 340., 470.), (100., 50., 190., 170.)
one = where(near); one[2] = 5
a, = R.paste([(where(whole), whole, False), (one, near, True)], 300, 460, lambda p: [p.permute(1, 2, 0)])
y, x = np.mgrid[:460, :300] + .5
out = {"off": float(np.abs(a[..., :2] - np.stack([x, y], -1)).max()), "middle": float(a[110, 145, 2]), "outside": float(a[300, 145, 2]), "step": float(np.abs(np.diff(a[110, :, 2])).max())}

# 熱圖：在已知的位置放一個高斯，要量得回來
box, at = (10., 20., 394., 532.), np.stack([np.linspace(40, 360, 308), np.linspace(500, 60, 308)], 1)
W, H = R.SIZE
ix, iy = ((at[:, 0] - box[0]) / (box[2] - box[0]) * W - .5) * 191 / (W - 1), ((at[:, 1] - box[1]) / (box[3] - box[1]) * H - .5) * 255 / (H - 1)
v, u = np.mgrid[:256, :192]
heat = np.exp(-((u[None] - ix[:, None, None]) ** 2 + (v[None] - iy[:, None, None]) ** 2) / (2 * 2.0 ** 2))
got = R.spots(torch.tensor(heat[None], dtype=torch.float32), box)
out["spot"], out["score"] = float(np.abs(got[:, :2] - at).max()), float(got[:, 2].min())

# 整條：假的模型照顏色回答。左半邊紅色、右半邊藍色的人
class Fake:
    def __init__(self, kind): self.kind = kind
    def one(self, im, box):
        seen.append((self.kind, tuple(round(b) for b in box)))
        x = torch.tensor(R.look(im, box, 96, 128)).permute(2, 0, 1)
        if self.kind == "分區":
            p = torch.full((29, 128, 96), .001)
            p[3], p[6], p[15] = x[1], x[0], x[2]
            return p
        if self.kind == "點":
            return np.full((308, 3), .5, np.float32)
        return x - .5
seen = []
im = np.zeros((400, 300, 3), np.uint8)
im[40:120, 110:190, 1] = 255; im[200:230, 40:70, 0] = 255; im[200:230, 230:260, 2] = 255
Image.fromarray(im).save(sys.argv[2])
r, = R.read([{"圖": sys.argv[2]}], Fake)
out.update(parts=[int(r["parts"][80, 150]), int(r["parts"][215, 55]), int(r["parts"][215, 245]), int(r["parts"][390, 10])], boxes=sorted(r["boxes"]), kinds=[k for k, _ in seen], shape=[r["parts"].shape, r["points"].shape, r["normal"].shape, str(r["normal"].dtype)])
out["alone"] = sorted(R.read([{"圖": sys.argv[2], "要": ["點"], "放大": False}], Fake)[0])
print("結果" + json.dumps(out))
'''


class Compare(unittest.TestCase):
    def test_the_photo_and_the_render_become_points_a_ruler_and_regions(self):
        """兩邊都看得到的點才比；臉、手指、身體分開；虹膜當尺，臉側著時用比較寬的那一眼；照片上沒有的區不出現。"""
        p = np.ones((308, 3), np.float32)
        p[:, :2] = np.random.default_rng(1).uniform(50, 500, (308, 2))
        p[277, :2], p[286, :2] = p[273, :2] - (12, 0), p[282, :2] - (7, 0)
        q = p.copy()
        q[:, 0] += 3
        p[100, 2], q[30, 2], q[:21, 2], p[63:70, 2] = .1, .2, 0, 0
        with tempfile.TemporaryDirectory() as d:
            for side, points in (("photo", p), ("render", q)):
                (Path(d) / side).mkdir()
                np.savez(Path(d) / side / "甲.npz", parts=person(), points=points)
            got = R.overlay_extra(Path(d))("甲", None, None)
        self.assertEqual((len(got["pa"]), len(got["marks"]["手指"][0]), list(got["marks"])), (237, 41, ["手指"]))         # 照片那邊沒把握的一個臉點、算圖那邊沒把握的一個手指不算；身體一個都看不到
        np.testing.assert_allclose(got["pb"] - got["pa"], np.tile([3, 0], (237, 1)), atol=1e-3)
        self.assertAlmostEqual(got["unit_px"], 12, places=3)
        self.assertEqual(set(got["regions"]), {"臉", "頭髮", "手", "衣服和鞋"})
        self.assertEqual(int(got["regions"]["手"].sum()), int(np.isin(person(), [K["左手"], K["右手"]]).sum()))


@unittest.skipUnless(locate.torch_python(), "這台沒有 PyTorch 的 Python")
class Torch(unittest.TestCase):
    def test_what_is_read_lands_on_the_right_pixel(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.py").write_text(SCRIPT, encoding="utf-8")
            p = subprocess.run([locate.torch_python(), "-X", "utf8", str(Path(d) / "a.py"), str(HERE), str(Path(d) / "a.png")], capture_output=True, text=True, encoding="utf-8",
                               env={**os.environ, "CUDA_VISIBLE_DEVICES": "-1"})
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        r = json.loads(p.stdout.split("結果")[1])
        self.assertLess(r["off"], .02)                                                              # 每個像素都落在自己的位置上，放大的那一塊也是
        self.assertEqual((r["middle"], r["outside"]), (5, 1))
        self.assertLess(r["step"], .7)                                                              # 放大的邊緣慢慢換過去，沒有接縫
        self.assertLess(r["spot"], .1)
        self.assertGreater(r["score"], .9)
        self.assertEqual(r["parts"], [3, 6, 15, 0])
        self.assertEqual(r["boxes"], ["右手", "左手", "頭"])
        self.assertEqual(r["kinds"], ["分區"] * 4 + ["點"] * 4 + ["法線"] * 4)                       # 一種模型看完全部才換下一種
        self.assertEqual(r["shape"], [[400, 300], [308, 3], [400, 300, 3], "int8"])
        self.assertEqual(r["alone"], ["points"])


if __name__ == "__main__":
    unittest.main()
