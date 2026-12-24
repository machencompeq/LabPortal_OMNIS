"""疊圖驗收的量測。全部用算出來的假圖，不需要照片、顯卡或 Blender。"""
import contextlib
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    import numpy as np
    from PIL import Image
    from scipy import ndimage
    import overlay as O
except ImportError:
    np = None

H, W = 240, 320


def grid():
    return np.mgrid[0:H, 0:W]


def scene(seed=0, r=80, opaque=False):
    """一個假的「人」：橢圓形的外框（邊緣有半透明的過渡），裡面是粗細不同的隨機紋路。回傳（高, 寬, 4），0 到 1。"""
    rng = np.random.default_rng(seed)
    tex = np.stack([ndimage.gaussian_filter(rng.random((H, W)), s) for s in (1.2, 2.5, 5.0)], 2)
    tex = 0.15 + 0.7 * (tex - tex.min((0, 1))) / (tex.max((0, 1)) - tex.min((0, 1)))        # 留一點餘裕，加亮幾階不會頂到上限
    yy, xx = grid()
    alpha = np.ones((H, W)) if opaque else np.clip(r - np.hypot(xx + 0.5 - W / 2, (yy + 0.5 - H / 2) / 1.15) + 0.5, 0, 1)
    return np.concatenate([tex, alpha[..., None]], 2).astype(np.float32)


def moved(x, dx, dy):
    """整張往右 dx、往下 dy 個像素（可以有小數）。"""
    return np.clip(ndimage.shift(x, (dy, dx, 0), order=3, mode="constant", cval=0.0), 0, 1).astype(np.float32)


def blurred(x, sigma):
    y = x.copy()
    y[..., :3] = ndimage.gaussian_filter(x[..., :3], (sigma, sigma, 0))
    return y


def disc(r, cx=W / 2, cy=H / 2):
    yy, xx = grid()
    return np.clip(r - np.hypot(xx + 0.5 - cx, yy + 0.5 - cy) + 0.5, 0, 1).astype(np.float32)


def stripes(deg, period=5.0):
    """一整片斜條紋；deg 是明暗變化的方向。"""
    yy, xx = grid()
    p = math.radians(deg)
    return (0.5 + 0.4 * np.sin(2 * np.pi * (xx * math.cos(p) + yy * math.sin(p)) / period)).astype(np.float32)


def save(x, path: Path):
    Image.fromarray(np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8)).save(path)


def size_of(path: Path):
    with Image.open(path) as im:
        return im.size


def quiet(fn, *args, **kw):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        return fn(*args, **kw), out.getvalue()


@unittest.skipUnless(np is not None, "沒有 numpy、scipy 或 Pillow")
class Measures(unittest.TestCase):
    def test_same_picture_has_no_error_and_passes(self):
        x = scene()
        m = O.measure(x, x.copy())
        self.assertEqual((m["位移_px"], m["位移量_px"]), ([0.0, 0.0], 0.0))
        self.assertEqual(m["輪廓"], {"中位數_px": 0.0, "九成五_px": 0.0, "最大_px": 0.0})
        self.assertEqual((m["顏色"]["中位數_階"], m["顏色"]["九成五_階"], m["顏色"]["各色版"]), (0.0, 0.0, [0.0, 0.0, 0.0]))
        self.assertEqual((m["psnr_dB"], m["ssim"]), (99.0, 1.0))
        self.assertEqual(m["細節"]["細節保留率"], 1.0)
        self.assertEqual(m["方向"]["方向差中位數_度"], 0.0)
        self.assertEqual(m["尺寸"], [W, H])
        self.assertNotIn("縮放過", m)
        self.assertNotIn("注意", m)
        self.assertEqual(O.judge(m), [])
        json.dumps(m, ensure_ascii=False)                              # 全部是一般的數字，存得進 JSON

    def test_whole_pixel_move_is_found(self):
        x = scene()
        y = moved(x, 3, -2)
        dx, dy = O.shift(x, y)
        self.assertLess(abs(dx - 3), 0.15)
        self.assertLess(abs(dy + 2), 0.15)
        m = O.measure(x, y)
        self.assertLess(abs(m["位移_px"][0] - 3), 0.15)
        self.assertLess(abs(m["位移_px"][1] + 2), 0.15)
        self.assertLess(abs(m["位移量_px"] - math.hypot(3, 2)), 0.15)
        # 平移時，跟移動方向平行的外框是沿著自己滑過去，所以中位數大約是位移量的七成，最大值才接近位移量
        self.assertTrue(0.5 * math.hypot(3, 2) < m["輪廓"]["中位數_px"] <= math.hypot(3, 2) + 0.5, m["輪廓"])
        self.assertLess(abs(m["輪廓"]["最大_px"] - math.hypot(3, 2)), 0.8)
        bad = O.judge(m)
        self.assertTrue(any(s.startswith("整體偏了") and "門檻 0.5" in s for s in bad), bad)
        self.assertTrue(any(s.startswith("外框") for s in bad), bad)

    def test_sub_pixel_move_is_found(self):
        x = scene()
        for want in ((0.4, 0.0), (-0.3, 0.25), (7.6, 4.3)):
            dx, dy = O.shift(x, moved(x, *want))
            self.assertLess(abs(dx - want[0]), 0.1, want)
            self.assertLess(abs(dy - want[1]), 0.1, want)
        self.assertEqual(O.judge(O.measure(x, moved(x, 0.2, 0))), [])       # 偏 0.2 像素還在門檻裡
        self.assertTrue(O.judge(O.measure(x, moved(x, 0.9, 0))))            # 偏 0.9 像素就不行

    def test_shift_only_looks_inside_the_mask(self):
        a = scene(opaque=True)
        b = a.copy()
        b[:, :160] = moved(a, 3, 0)[:, :160]                           # 只有左半邊偏了 3 個像素
        left, right = np.zeros((H, W), bool), np.zeros((H, W), bool)
        left[20:220, 20:140], right[20:220, 180:300] = True, True
        self.assertLess(abs(O.shift(a, b, left)[0] - 3), 0.15)
        self.assertLess(abs(O.shift(a, b, right)[0]), 0.15)
        self.assertLess(abs(O.measure(a, b, mask=left)["位移_px"][0] - 3), 0.15)
        self.assertEqual(O.shift(np.full((H, W), 0.5), np.full((H, W), 0.5)), (0.0, 0.0))      # 兩張都沒有邊緣可比
        with self.assertRaises(ValueError):
            O.shift(a, a[:100])
        with self.assertRaises(ValueError):
            O.measure(a, b, mask=left[:100])

    def test_colour_off_by_five_levels(self):
        x = scene()
        y = x.copy()
        y[..., :3] += 5 / 255
        m = O.measure(x, y)
        self.assertLess(abs(m["顏色"]["中位數_階"] - 5), 0.2)
        for got in m["顏色"]["各色版"] + m["顏色"]["偏向"]:
            self.assertLess(abs(got - 5), 0.2)
        self.assertLess(m["位移量_px"], 0.1)                             # 整張變亮不會被當成偏掉
        self.assertEqual(m["輪廓"]["中位數_px"], 0.0)
        bad = O.judge(m)
        self.assertEqual(len(bad), 1, bad)
        self.assertTrue(bad[0].startswith("顏色一般差") and "門檻 3.0" in bad[0], bad)
        darker = x.copy()
        darker[..., 0] -= 4 / 255
        tone = O.colour(x, darker, x[..., 3] > 0.9)
        self.assertLess(abs(tone["偏向"][0] + 4), 0.2)                   # 偏向看得出是哪個顏色、往哪邊：紅色暗了 4 階
        self.assertEqual(tone["偏向"][1:], [0.0, 0.0])
        self.assertIsNone(O.colour(x, y, np.zeros((H, W), bool)))

    def test_outline_grown_by_four_pixels(self):
        c = O.contour(disc(60), disc(64))
        self.assertLess(abs(c["中位數_px"] - 4), 0.5)
        self.assertLess(abs(c["最大_px"] - 4), 0.75)
        self.assertLess(abs(O.contour(disc(60), disc(61.5))["中位數_px"] - 1.5), 0.3)      # 放大 2 倍再量，分得出半個像素
        x = scene()
        y = x.copy()
        y[..., 3] = np.clip(84 - np.hypot(grid()[1] + 0.5 - W / 2, (grid()[0] + 0.5 - H / 2) / 1.15) + 0.5, 0, 1)   # 算圖的人胖了一圈
        m = O.measure(x, y)
        self.assertGreater(m["輪廓"]["中位數_px"], 3)
        self.assertTrue(any(s.startswith("外框一般差") for s in O.judge(m)))
        with self.assertRaises(ValueError):
            O.contour(disc(60), disc(60)[:100])

    def test_frame_edge_is_not_an_outline(self):
        bust = disc(90, cy=H)                                          # 半身照：人被畫面底邊切掉
        self.assertEqual(O.contour(bust, bust), {"中位數_px": 0.0, "九成五_px": 0.0, "最大_px": 0.0})
        self.assertLess(abs(O.contour(bust, disc(94, cy=H))["最大_px"] - 4), 0.75)             # 切掉的那一刀不算，只比弧形的部分
        self.assertIsNone(O.contour(np.ones((H, W)), bust))             # 整張不透明：沒有外框
        self.assertIsNone(O.contour(bust, np.zeros((H, W))))            # 整張透明：也沒有

    def test_pictures_without_alpha(self):
        a = scene(opaque=True)[..., :3]                                # 三個色版，沒有透明度
        m = O.measure(a, a.copy())
        self.assertIsNone(m["輪廓"])
        self.assertEqual(m["注意"], ["沒有輪廓可比"])
        self.assertEqual(O.judge(m), [])                                # 量不到的項目不算沒過
        self.assertEqual(m["顏色"]["中位數_階"], 0.0)
        m = O.measure(a, moved(scene(opaque=True), 2, 0)[..., :3])
        self.assertLess(abs(m["位移_px"][0] - 2), 0.15)
        self.assertEqual(O.measure(a[..., 0], a[..., 0])["位移量_px"], 0.0)       # 灰階也收
        with self.assertRaises(ValueError):
            O.measure(np.zeros((4, 4, 2)), a)

    def test_render_of_another_size(self):
        x = scene()
        half = np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(x[..., c])).resize((W // 2, H // 2), Image.LANCZOS)) for c in range(4)], 2)
        marks = np.array([[100.0, 80.0], [200.5, 120.25], [160.0, 60.0]])
        m = O.measure(x, half, pa=marks, pb=marks / 2)                 # 算圖上的點用算圖自己的像素座標
        self.assertTrue(m["縮放過"])
        self.assertEqual(m["尺寸"], [W, H])
        self.assertLess(m["位移量_px"], 0.3)
        self.assertLess(m["輪廓"]["中位數_px"], 1.0)
        self.assertGreater(m["psnr_dB"], 30)
        self.assertEqual((m["特徵點"]["中位數_px"], m["特徵點"]["點數"]), (0.0, 3))
        self.assertEqual(O.judge(m), [])
        self.assertNotIn("注意", m)
        squashed = O.measure(x, half[:, ::2])                          # 長寬比不一樣：照樣比，但要講
        self.assertIn("算圖的長寬比跟照片不一樣，是拉成一樣大再比的", squashed["注意"])

    def test_big_pictures_report_original_pixels(self):
        x = scene()
        y = moved(x, 4, -2)
        with mock.patch.object(O, "LONG", 160):                        # 當成長邊超過上限：縮成一半再量
            m = O.measure(x, y)
        self.assertLess(abs(m["位移_px"][0] - 4), 0.3)                  # 報出來的還是原本大小的像素
        self.assertLess(abs(m["位移_px"][1] + 2), 0.3)
        self.assertTrue(2.0 <= m["輪廓"]["最大_px"] <= 5.5, m["輪廓"])
        self.assertEqual(m["尺寸"], [W, H])

    def test_points(self):
        pa = np.array([[0.0, 0.0], [10.0, 0.0], [0.0, 10.0], [5.0, 5.0]])
        pb = pa + np.array([[3.0, 4.0], [0.0, 0.0], [0.0, 1.0], [np.nan, np.nan]])
        self.assertEqual(O.points(pa, pb), {"中位數_px": 1.0, "九成五_px": 4.6, "最大_px": 5.0, "點數": 3})     # 空值的那一點不算
        self.assertIsNone(O.points(np.full((3, 2), np.nan), np.zeros((3, 2))))
        with self.assertRaises(ValueError):
            O.points(pa, pb[:2])
        x = scene()
        m = O.measure(x, x, pa=pa, pb=pa + [[2.0, 0.0]])
        self.assertEqual(m["特徵點"]["中位數_px"], 2.0)
        bad = O.judge(m)
        self.assertTrue(any(s.startswith("特徵點一般差 2.0 像素") for s in bad), bad)
        m = O.measure(x, x, pa=np.full((2, 2), np.nan), pb=np.zeros((2, 2)))
        self.assertIsNone(m["特徵點"])
        self.assertIn("沒有特徵點可比", m["注意"])

    def test_blurred_render_loses_detail(self):
        x = scene()
        inside = ndimage.binary_erosion(x[..., 3] > 0.5, iterations=8)     # 直接呼叫時遮罩要自己避開外框（measure 會代勞）
        self.assertEqual(O.detail(x, x, inside)["細節保留率"], 1.0)
        soft = O.detail(x, blurred(x, 1.5), inside)
        self.assertTrue(0.3 < soft["細節保留率"] < 0.7, soft)
        self.assertLess(soft["算圖細節量"], soft["照片細節量"])
        self.assertLess(O.detail(x, blurred(x, 3), inside)["細節保留率"], soft["細節保留率"])       # 越糊剩越少
        m = O.measure(x, blurred(x, 1.5))
        self.assertLess(m["細節"]["細節保留率"], 0.7)
        bad = O.judge(m)
        self.assertTrue(any(s.startswith("細節只剩照片的") and "看起來會糊（門檻 70%）" in s for s in bad), bad)
        self.assertFalse(any("細節" in s for s in O.judge(O.measure(x, blurred(x, 0.5)))))       # 只糊一點點還過得了
        noisy = x.copy()
        noisy[..., :3] = np.clip(x[..., :3] + np.random.default_rng(1).normal(0, 6 / 255, (H, W, 3)), 0, 1)
        self.assertGreater(O.detail(x, noisy, inside)["細節保留率"], 1.05)                       # 雜點會讓它超過 1
        self.assertLess(abs(O.detail(x, moved(x, 2, 1), inside)["細節保留率"] - 1), 0.05)       # 偏兩個像素不影響
        edge = x[..., 3] > 0.5                                         # 遮罩貼著外框：人和黑底的交界很強，糊掉的紋路被它蓋過去
        self.assertGreater(O.detail(x, blurred(x, 1.5), edge)["細節保留率"], soft["細節保留率"] + 0.1)
        flat = np.full((H, W), 0.5, np.float32)
        self.assertIsNone(O.detail(flat, x, inside))                    # 照片本身沒有細節：沒得比
        self.assertIsNone(O.detail(x, x, np.zeros((H, W), bool)))
        self.assertIsNone(O.measure(flat, flat)["細節"])
        self.assertEqual(O.judge(O.measure(flat, flat)), [])

    def test_strand_direction(self):
        middle = disc(90) > 0.5
        a = stripes(30)
        self.assertEqual(O.orientation(a, a, middle)["方向差中位數_度"], 0.0)
        got = O.orientation(a, stripes(50), middle)
        self.assertLess(abs(got["方向差中位數_度"] - 20), 1.0)
        self.assertGreater(got["像素數"], 1000)
        turned = ndimage.rotate(a, 20, reshape=False, order=3, mode="nearest")                  # 同一張圖轉 20 度
        self.assertLess(abs(O.orientation(a, turned, middle)["方向差中位數_度"] - 20), 1.5)
        self.assertLess(abs(O.orientation(stripes(10, 3.0), stripes(170, 3.0), middle)["方向差中位數_度"] - 20), 1.0)   # 10 度和 170 度只差 20 度；3 像素一條的細紋也準
        self.assertLess(abs(O.orientation(stripes(0), stripes(90), middle)["方向差中位數_度"] - 90), 1.0)              # 最多就是 90
        few = np.zeros((H, W), bool)
        few[100:110, 100:110] = True
        self.assertIsNone(O.orientation(a, a, few))                     # 能用的像素不到 200 個
        self.assertIsNone(O.orientation(np.full((H, W), 0.5, np.float32), a, middle))            # 照片是平的：沒有走向
        no_strands = np.full((H, W), 0.5, np.float32) + np.random.default_rng(2).normal(0, 0.01, (H, W)).astype(np.float32)
        self.assertGreater(O.orientation(a, no_strands, middle)["方向差中位數_度"], 30)           # 算圖沒有絲：量到的接近亂數
        x = scene()
        m = O.measure(a, stripes(50))
        self.assertLess(abs(m["方向"]["方向差中位數_度"] - 20), 1.0)
        self.assertFalse(any("方向" in s for s in O.judge({**O.measure(x, x), "方向": m["方向"]})))  # 方向還沒有門檻，只報數字

    def test_regions_get_their_own_numbers(self):
        x = scene(r=100)
        yy, xx = grid()
        y = x.copy()
        y[:, :160, :3] += 6 / 255                                      # 左半邊（當成臉）整片亮 6 階
        y[:, 160:, :3] = blurred(x, 2)[:, 160:, :3]                    # 右半邊（當成頭髮）糊掉
        hand = np.zeros((H, W), bool)
        hand[100:130, 150:170] = True
        y[100:130, 150:170, 3] = 0                                     # 算圖在「手」這一塊是空的
        regions = {"臉": xx < 160, "頭髮": xx >= 160, "手": hand, "腳": np.zeros((H, W), bool), "耳環": None}
        m = O.measure(x, y, regions=regions)
        face, hair = m["分區"]["臉"], m["分區"]["頭髮"]
        self.assertLess(abs(face["顏色"]["中位數_階"] - 6), 0.3)
        self.assertLess(abs(face["顏色"]["偏向"][1] - 6), 0.3)
        self.assertGreater(face["細節"]["細節保留率"], 0.9)
        self.assertLess(hair["細節"]["細節保留率"], 0.6)
        self.assertLess(abs(hair["顏色"]["偏向"][1]), 1.0)               # 糊掉不會整片偏色
        self.assertGreater(face["像素數"], 5000)
        self.assertIn("方向", hair)
        self.assertEqual(m["分區"]["手"], {"像素數": 0, "顏色": None, "細節": None, "方向": None})
        self.assertIsNone(m["分區"]["腳"])                               # 照片上沒有這一區
        self.assertIsNone(m["分區"]["耳環"])
        bad = O.judge(m)
        self.assertTrue(any(s.startswith("臉：顏色一般差") for s in bad), bad)
        self.assertTrue(any(s.startswith("頭髮：細節只剩照片的") for s in bad), bad)
        self.assertFalse(any(s.startswith("臉：細節") for s in bad), bad)
        self.assertIn("手：算圖在這一區是空的，顏色量不了", bad)
        self.assertFalse(any(s.startswith(("腳", "耳環")) for s in bad), bad)
        self.assertNotIn("分區", O.measure(x, x))
        with self.assertRaises(ValueError):
            O.measure(x, y, regions={"臉": np.ones((10, 10), bool)})
        with mock.patch.object(O, "LONG", 160):                        # 縮小量的時候，各區的遮罩也跟著縮
            small = O.measure(x, y, regions=regions)
        self.assertLess(abs(small["分區"]["臉"]["顏色"]["中位數_階"] - 6), 0.5)
        self.assertIsNone(small["分區"]["腳"])

    def test_judge_sentences(self):
        m = {"位移量_px": 2.3, "輪廓": {"中位數_px": 1.5, "九成五_px": 4.0, "最大_px": 6.0}, "顏色": {"中位數_階": 4.2}, "細節": {"細節保留率": 0.52},
             "特徵點": {"中位數_px": 1.4, "九成五_px": 3.0}}
        self.assertEqual(O.judge(m), ["整體偏了 2.3 像素（門檻 0.5）", "外框一般差 1.5 像素（門檻 1.0）", "外框差比較多的地方到 4.0 像素（門檻 3.0）",
                                      "顏色一般差 4.2 階（門檻 3.0，一階是 0 到 255 的 1）", "細節只剩照片的 52%，看起來會糊（門檻 70%）",
                                      "特徵點一般差 1.4 像素（門檻 1.0）", "特徵點差比較多的到 3.0 像素（門檻 2.5）"])
        loose = {"位移_px": 5, "輪廓中位數_px": 5, "輪廓九成五_px": 5, "顏色中位數_階": 5, "特徵點中位數_px": 5, "特徵點九成五_px": 5, "細節保留率_最低": 0.5}
        self.assertEqual(O.judge(m, loose), [])
        self.assertEqual(O.judge(m, {"位移_px": 5})[0], "外框一般差 1.5 像素（門檻 1.0）")     # 只改一項，其他照原本的門檻
        self.assertEqual(O.judge({"位移量_px": 0.1, "輪廓": None, "顏色": None, "細節": None}), ["兩張圖沒有重疊的範圍，顏色量不了"])
        self.assertEqual(O.GATES["細節保留率_最低"], 0.7)
        self.assertEqual(set(O.GATES), {"位移_px", "輪廓中位數_px", "輪廓九成五_px", "顏色中位數_階", "特徵點中位數_px", "特徵點九成五_px",
                                        "特徵點中位數_公釐", "特徵點九成五_公釐", "細節保留率_最低"})

    def test_landmark_gate_follows_the_size_of_the_face(self):
        x = scene()
        pa = np.array([[40.0, 50.0], [80.0, 50.0], [60.0, 70.0], [60.0, 90.0]])
        small = O.measure(x, x, pa=pa, pb=pa + (1.5, 0.0), unit_px=10.0)          # 小臉（虹膜 10 像素）：差 1.5 像素是 1.76 公釐
        self.assertEqual((small["特徵點"]["虹膜_px"], small["特徵點"]["中位數_px"], small["特徵點"]["中位數_公釐"]), (10.0, 1.5, round(1.5 * 11.7 / 10, 2)))
        self.assertTrue(any(s.startswith("臉上的點一般差 1.75 公釐") or s.startswith("臉上的點一般差 1.76 公釐") for s in O.judge(small)), O.judge(small))
        big = O.measure(x, x, pa=pa, pb=pa + (1.5, 0.0), unit_px=40.0)            # 大臉（虹膜 40 像素）：同樣差 1.5 像素只有 0.44 公釐，是偵測工具自己的誤差範圍
        self.assertEqual(big["特徵點"]["中位數_公釐"], 0.44)
        self.assertEqual([s for s in O.judge(big) if "點" in s], [])
        plain = O.measure(x, x, pa=pa, pb=pa + (1.5, 0.0))                         # 不知道虹膜多大：照舊用像素的門檻
        self.assertNotIn("中位數_公釐", plain["特徵點"])
        self.assertTrue(any(s.startswith("特徵點一般差 1.5 像素（門檻 1.0）") for s in O.judge(plain)))
        far = {"位移量_px": 0.0, "顏色": {"中位數_階": 1.0}, "特徵點": {"中位數_px": 9.0, "九成五_px": 30.0, "中位數_公釐": 0.5, "九成五_公釐": 2.0, "虹膜_px": 200.0}}
        self.assertEqual(O.judge(far), ["臉上的點差比較多的到 2.0 公釐（30.0 像素；門檻 1.75 公釐）"])      # 有公釐就只看公釐：像素再大也不算
        self.assertAlmostEqual(O._over(far, {}), 2.0 / 1.75)                       # 挑最差的那一張也用同一把尺
        self.assertAlmostEqual(O.GATES["特徵點中位數_公釐"] / O.IRIS_MM, 0.06, places=2)

    def test_psnr_and_ssim(self):
        x = scene()
        inside = x[..., 3] > 0.5
        y = x.copy()
        y[..., :3] += 10 / 255
        self.assertLess(abs(O.psnr(x, y, inside) - 20 * math.log10(255 / 10)), 0.1)     # 每個像素都差 10 階
        self.assertEqual(O.psnr(x, x, inside), 99.0)
        self.assertEqual(O.ssim(x, x, inside), 1.0)
        self.assertLess(O.ssim(x, blurred(x, 2), inside), 0.95)
        self.assertLess(O.ssim(x, scene(seed=5), inside), 0.5)          # 不相干的兩張圖
        self.assertLess(O.ssim(x, scene(seed=5), inside), O.ssim(x, blurred(x, 2), inside))
        nothing = np.zeros((H, W), bool)
        self.assertEqual((O.psnr(x, y, nothing), O.ssim(x, y, nothing)), (0.0, 0.0))


@unittest.skipUnless(np is not None, "沒有 numpy、scipy 或 Pillow")
class Files(unittest.TestCase):
    def test_load_turns_phone_photos_upright_and_fills_alpha(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            save(scene(opaque=True)[..., :3], d / "rgb.png")
            got = O.load(d / "rgb.png")
            self.assertEqual((got.shape, got.dtype), ((H, W, 4), np.float32))
            self.assertTrue((got[..., 3] == 1).all())                   # 沒有透明度的圖，透明度整張是 1
            self.assertTrue(0 <= got.min() and got.max() <= 1)
            save(scene(), d / "cut.png")
            got = O.load(d / "cut.png")
            self.assertEqual((got[0, 0, 3], got[H // 2, W // 2, 3]), (0.0, 1.0))
            tag = Image.Exif()
            tag[0x0112] = 6                                             # 手機直拍：檔案裡是橫的，要順時針轉 90 度才是正的
            Image.fromarray(np.zeros((20, 40, 3), np.uint8)).save(d / "phone.jpg", exif=tag)
            self.assertEqual(O.load(d / "phone.jpg").shape, (40, 20, 4))
            self.assertEqual(O.measure(d / "cut.png", d / "cut.png")["位移量_px"], 0.0)     # 直接給檔名也可以

    def test_sheet_writes_four_pictures_of_one_size(self):
        x = scene()
        y = x.copy()
        y[..., :3] += 10 / 255
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            names = O.sheet(x, y, d / "new", "f000", width=160)
            self.assertEqual(names, {"photo": "f000_photo.jpg", "render": "f000_render.jpg", "blend": "f000_blend.jpg", "diff": "f000_diff.jpg"})
            self.assertEqual({size_of(d / "new" / n) for n in names.values()}, {(160, 120)})
            with Image.open(d / "new" / names["diff"]) as im:
                self.assertGreater(im.getpixel((80, 60))[0], 240)       # 人的中間差 10 階：全亮
                self.assertLess(max(im.getpixel((2, 2))), 12)           # 背景兩張都是黑的：沒差
            with Image.open(d / "new" / names["blend"]) as im, Image.open(d / "new" / names["photo"]) as p, Image.open(d / "new" / names["render"]) as r:
                mid = [im.getpixel((80, 60))[0], p.getpixel((80, 60))[0], r.getpixel((80, 60))[0]]
            self.assertLess(abs(mid[0] - (mid[1] + mid[2]) / 2), 6)     # 疊圖是兩張各一半
            with Image.open(d / "new" / names["photo"]) as p, Image.open(d / "new" / names["render"]) as r:
                for im in (p, r):                                       # 給人看的兩張墊同一個灰底，不是黑的
                    self.assertLess(max(abs(c - g) for c, g in zip(im.getpixel((2, 2)), (0xDA, 0xD8, 0xD3))), 6)
            same = O.sheet(x, x, d, "same")                             # 照片比指定的寬度小：用原本的大小
            self.assertEqual(size_of(d / same["photo"]), (W, H))
            with Image.open(d / same["diff"]) as im:
                self.assertEqual(int(np.asarray(im).max()), 0)
            small = O.sheet(x, x[::2, ::2], d, "small")                 # 算圖比較小：放大成跟照片一樣
            self.assertEqual(size_of(d / small["render"]), size_of(d / small["photo"]))

    def _folders(self, d: Path, shifted: bool):
        (d / "photos").mkdir()
        (d / "renders").mkdir()
        a, b = scene(0), scene(1)
        save(a, d / "photos" / "a.png")
        save(b, d / "photos" / "b.png")
        save(scene(2), d / "photos" / "lone.png")                       # 沒有對應的算圖
        (d / "photos" / "notes.txt").write_text("不是圖", encoding="utf-8")
        save(a, d / "renders" / "a.png")
        save(moved(b, 3, 0) if shifted else b, d / "renders" / "b.png")
        save(scene(3), d / "renders" / "extra.png")                     # 沒有對應的照片
        return d / "photos", d / "renders"

    def test_run_pairs_by_name_and_writes_json(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            photos, renders = self._folders(d, shifted=True)
            r = O.run(photos, renders, d / "out", width=200)
            self.assertEqual((r["張數"], r["過關"]), (2, 1))
            self.assertEqual([p["名稱"] for p in r["每張"]], ["a", "b"])
            self.assertEqual(r["落單"], {"照片": ["lone.png"], "算圖": ["extra.png"]})
            self.assertEqual(r["門檻"], O.GATES)
            first, second = r["每張"]
            for key in ("名稱", "位移_px", "位移量_px", "輪廓", "顏色", "psnr_dB", "ssim", "細節", "方向", "沒過", "圖"):
                self.assertIn(key, first)
            self.assertEqual((first["沒過"], first["位移量_px"], first["顏色"]["中位數_階"], first["細節"]["細節保留率"]), ([], 0.0, 0.0, 1.0))
            self.assertLess(abs(second["位移_px"][0] - 3), 0.15)
            self.assertTrue(second["沒過"])
            self.assertEqual(r["最差"], {"名稱": "b", "沒過": second["沒過"]})
            self.assertEqual(set(r["總結"]), {"位移_px", "輪廓中位數_px", "顏色中位數_階", "psnr_dB", "ssim", "細節保留率", "特徵點中位數_px", "特徵點中位數_公釐"})
            self.assertIsNone(r["總結"]["特徵點中位數_公釐"])                # 沒給特徵點：是空的，不是 0
            self.assertLess(abs(r["總結"]["位移_px"] - 1.5), 0.1)        # 兩張的中位數：0 和 3 的中間
            for p in r["每張"]:
                self.assertEqual(set(p["圖"]), {"photo", "render", "blend", "diff"})
                for name in p["圖"].values():
                    self.assertEqual(size_of(d / "out" / name), (200, 150))
            self.assertEqual(json.loads((d / "out" / "overlay.json").read_text(encoding="utf-8")), json.loads(json.dumps(r, ensure_ascii=False)))
            self.assertIn("整體偏了", (d / "out" / "overlay.json").read_text(encoding="utf-8"))     # 中文照原樣寫，不轉成 \u 開頭的碼

    def test_run_with_nothing_to_pair(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "p").mkdir()
            (d / "r").mkdir()
            save(scene(), d / "p" / "a.png")
            save(scene(), d / "r" / "z.png")
            r = O.run(d / "p", d / "r", d / "out")
            self.assertEqual((r["張數"], r["過關"], r["最差"], r["每張"]), (0, 0, None, []))
            self.assertIsNone(r["總結"]["位移_px"])
            self.assertTrue((d / "out" / "overlay.json").exists())

    def test_main_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            photos, renders = self._folders(d, shifted=False)
            code, said = quiet(O.main, [str(photos), str(renders), "--out", str(d / "ok")])
            self.assertEqual(code, 0)
            self.assertIn("2 張裡 2 張過關", said)
            save(moved(scene(1), 3, 0), renders / "b.png")              # 其中一張偏了
            code, said = quiet(O.main, [str(photos), str(renders), "--out", str(d / "bad"), "--width", "160"])
            self.assertEqual(code, 1)
            self.assertIn("最差的是 b", said)
            self.assertIn("沒過：整體偏了", said)
            self.assertEqual(size_of(d / "bad" / "b_diff.jpg"), (160, 120))
            (d / "empty").mkdir()
            code, said = quiet(O.main, [str(photos), str(d / "empty"), "--out", str(d / "none")])
            self.assertEqual(code, 2)
            self.assertIn("沒有檔名相同的圖", said)


if __name__ == "__main__":
    unittest.main()
