"""去背（matte_net.py）：挑哪一個人、把範圍變成「確定是、確定不是、要細看」、一塊一塊算再接起來、認不出人時怎麼辦。
三個模型都換成假的，不需要 PyTorch、顯卡、模型檔或真的照片。模型怎麼叫由 matte.py 決定，那一段也在這裡測。"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

if np is not None:
    import locate
    import matte as M
    import matte_net as N
    import toy


def quiet(fn, *args, **kw):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        return fn(*args, **kw), out.getvalue()


def disc(h, w, cx, cy, r):
    y, x = np.mgrid[0:h, 0:w]
    return np.hypot(x + 0.5 - cx, y + 0.5 - cy) - r


class Fake:
    """假的三個模型：人是一顆圓，邊緣有 12 個像素的漸層（像頭髮）。"""

    def __init__(self, cx=200, cy=150, r=80, found=True):
        self.cx, self.cy, self.r, self.found, self.sizes = cx, cy, r, found, []

    def find(self, im):
        return [((self.cx - self.r, self.cy - self.r, self.cx + self.r, self.cy + self.r), 0.8)] if self.found else []

    def outline(self, im, box):
        """粗的範圍：不管圖多大都只有 64×64，正的是人。"""
        w, h = im.size
        y, x = np.mgrid[0:64, 0:64]
        return (self.r - np.hypot((x + 0.5) * w / 64 - self.cx, (y + 0.5) * h / 64 - self.cy)).astype(np.float32)

    def refine(self, rgb, tri):
        """細的邊緣直接從圖上讀：假照片的紅色就是正確答案。"""
        self.sizes.append(tri.shape)
        assert set(np.unique(tri)) <= {0.0, 0.5, 1.0}
        return rgb[..., 0]

    def photo(self, path: Path, size=(400, 300)):
        w, h = size
        a = np.clip(0.5 - disc(h, w, self.cx, self.cy, self.r) / 12, 0, 1)
        pic = np.stack([a, np.full_like(a, 0.3), np.full_like(a, 0.6)], -1)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray((pic * 255 + 0.5).astype(np.uint8)).save(path)
        return a


@unittest.skipIf(np is None, "沒有 numpy 或 Pillow")
class Pieces(unittest.TestCase):
    def test_picks_the_person_in_the_middle_not_the_bystander(self):
        middle, side, tiny = ((300, 100, 600, 900), 0.6), ((0, 100, 250, 950), 0.9), ((440, 480, 460, 520), 0.95)
        self.assertEqual(N.choose([side, middle, tiny], (900, 1000)), 1)
        self.assertEqual(N.choose([side], (900, 1000)), 0)                                  # 只有一個就是他，站在旁邊也算
        self.assertIsNone(N.choose([], (900, 1000)))

    def test_grow_reaches_exactly_that_many_pixels(self):
        m = np.zeros((40, 60), bool)
        m[20, 30] = True
        got = N.grow(m, 3)
        self.assertEqual((int(got.sum()), got[17:24, 27:34].all()), (49, True))
        m[:] = False
        m[0, 0] = True                                                                       # 貼著邊也不會繞到另一邊去
        self.assertEqual(int(N.grow(m, 3).sum()), 16)

    def test_three_kinds_of_pixels(self):
        tri = N.trimap(disc(200, 200, 100, 100, 50) < 0, 10)
        self.assertEqual((tri[100, 100], tri[5, 5], tri[100, 150]), (1.0, 0.0, 0.5))
        self.assertAlmostEqual(float((tri[100] == 0.5).sum()), 40, delta=4)                  # 左右兩邊各 20 個像素要細看

    def test_a_shoe_keeps_a_middle_that_is_surely_the_person(self):
        """鞋子比兩圈「要細看」還窄：以前整隻都要細看，白鞋頭就被當成半透明，模型上是一個洞。"""
        m = np.zeros((400, 400), bool)
        m[50:250, 100:300] = m[250:380, 180:220] = True                                      # 身體，和一條 40 個像素寬的腿
        plain, tri = N.trimap(m, 25), N.trimap(m, 25, 5)
        self.assertEqual((plain[330, 200], tri[330, 200]), (0.5, 1.0))
        self.assertTrue((tri[330, [177, 183, 217, 223]] == 0.5).all())                       # 腿的邊緣還是要細看
        self.assertTrue(np.array_equal(plain[:200], tri[:200]))                              # 寬的地方跟原本一樣
        self.assertTrue(np.array_equal(plain == 0, tri == 0))                                # 往外看的那一圈也一樣：頭髮飄在那裡
        thin = np.zeros((200, 200), bool)
        thin[20:180, 96:104] = True                                                          # 比粗的範圍的誤差還窄（手指）：說不準，全部細看
        self.assertEqual(float(N.trimap(thin, 25, 5).max()), 0.5)

    def test_tiles_cover_everything_and_overlap(self):
        for h, w in ((300, 300), (1024, 1024), (1025, 700), (2500, 3100)):
            seen = np.zeros((h, w), int)
            for y0, y1, x0, x1 in N.tiles(h, w, 1024, 128):
                self.assertTrue(0 <= y0 < y1 <= h and 0 <= x0 < x1 <= w and y1 - y0 <= 1024 and x1 - x0 <= 1024)
                seen[y0:y1, x0:x1] += 1
            self.assertGreaterEqual(int(seen.min()), 1)
        rows = sorted({(y0, y1) for y0, y1, _, _ in N.tiles(2500, 500, 1024, 128)})
        self.assertTrue(all(a[1] - b[0] >= 128 for a, b in zip(rows, rows[1:])), rows)       # 相鄰兩塊至少重疊這麼多，接縫才接得順

    def test_only_tiles_with_something_to_decide_are_computed(self):
        tri = np.zeros((2000, 2000), np.float32)
        tri[900:1100, 100:300] = 0.5
        done = []

        def refine(rgb, t):
            done.append(t.shape)
            return np.full(t.shape, 0.25, np.float32)
        got = N.refine_tiles(np.zeros((2000, 2000, 3), np.float32), tri, refine, 512, 64)
        self.assertLessEqual(len(done), 4)                                                   # 一共 25 塊，只有碰到邊緣的要算
        np.testing.assert_allclose(got[tri == 0.5], 0.25, atol=1e-6)
        self.assertEqual(float(got[tri == 0].max()), 0)                                      # 確定不是的就是 0，不聽模型的
        tri[:] = 1
        self.assertEqual(float(N.refine_tiles(np.zeros((2000, 2000, 3), np.float32), tri, refine, 512, 64).min()), 1)

    def test_seams_between_tiles_do_not_show(self):
        """相鄰兩塊的答案差一點點時，接起來要慢慢換過去，不能有一條線。"""
        n = [0]

        def refine(rgb, t):
            n[0] += 1
            return np.full(t.shape, 0.4 + 0.2 * (n[0] % 2), np.float32)
        got = N.refine_tiles(np.zeros((512, 1800, 3), np.float32), np.full((512, 1800), 0.5, np.float32), refine, 512, 128)
        self.assertLess(float(np.abs(np.diff(got, axis=1)).max()), 0.02)


@unittest.skipIf(np is None, "沒有 numpy 或 Pillow")
class Cut(unittest.TestCase):
    def test_soft_edges_survive_and_the_rest_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            f = Fake(400, 300, 160)
            want = f.photo(Path(d) / "a.png", (800, 600))
            with Image.open(Path(d) / "a.png") as im:
                got = N.cut(im.convert("RGB"), f)
        self.assertEqual(got.shape, (600, 800))
        self.assertLess(float(np.abs(got - want).max()), 0.02)                               # 邊緣 12 個像素的漸層要原樣留著，不是一刀切
        self.assertEqual((float(got[300, 400]), float(got[5, 5])), (1.0, 0.0))

    def test_a_huge_picture_is_shrunk_for_the_models_only(self):
        with tempfile.TemporaryDirectory() as d:
            f = Fake(1000, 900, 700)
            want = f.photo(Path(d) / "a.png", (2000, 1800))
            with Image.open(Path(d) / "a.png") as im:
                got = N.cut(im.convert("RGB"), f, side=600, tile=512)
        self.assertEqual(got.shape, (1800, 2000))                                            # 透明度跟原圖一樣大
        self.assertTrue(f.sizes and max(max(s) for s in f.sizes) <= 512)
        self.assertLess(float(np.abs(got - want).mean()), 0.01)

    def test_nobody_found(self):
        with tempfile.TemporaryDirectory() as d:
            f = Fake(found=False)
            f.photo(Path(d) / "a.png")
            with Image.open(Path(d) / "a.png") as im:
                self.assertIsNone(N.cut(im.convert("RGB"), f))
                known = N.cut(im.convert("RGB"), f, box=(120, 70, 280, 230))                 # 已經知道人在哪裡（只拍到腿的近照），就不用認
        self.assertEqual((float(known[150, 200]), float(known[5, 5])), (1.0, 0.0))


@unittest.skipIf(np is None, "沒有 numpy 或 Pillow")
class Folder(unittest.TestCase):
    def test_writes_every_picture_and_leaves_the_source_alone(self):
        with tempfile.TemporaryDirectory() as d:
            d, f = Path(d), Fake()
            for n in ("a.png", "b.png"):
                f.photo(d / "src" / n)
            before = (d / "src" / "a.png").read_bytes()
            got = N.run(d / "src", d / "dst", f)
            self.assertEqual((got["張數"], got["沒認出人"]), (2, []))
            self.assertAlmostEqual(got["人佔畫面"], np.pi * 80 ** 2 / (400 * 300), delta=0.01)
            self.assertEqual((d / "src" / "a.png").read_bytes(), before)
            with Image.open(d / "dst" / "b.png") as im, Image.open(d / "src" / "b.png") as raw:
                self.assertEqual((im.mode, im.size), ("RGBA", raw.size))
                np.testing.assert_array_equal(np.asarray(im)[..., :3], np.asarray(raw))      # 透明的地方顏色也留著：之後裁一小塊要重新去背

    def test_a_picture_without_a_person_is_passed_on_unchanged(self):
        """整張變透明會教壞訓練工具（它會以為那個角度什麼都沒有）。原本就帶著粗的透明度時（頭的那一塊）就留著粗的。"""
        with tempfile.TemporaryDirectory() as d:
            d, f = Path(d), Fake(found=False)
            f.photo(d / "src" / "plain.png")
            f.photo(d / "src" / "rough.png")
            with Image.open(d / "src" / "rough.png") as im:
                im = im.convert("RGB")
                im.putalpha(Image.new("L", im.size, 77))
                im.save(d / "src" / "rough.png")
            got = N.run(d / "src", d / "dst", f)
            self.assertEqual(got["沒認出人"], ["plain.png", "rough.png"])
            with Image.open(d / "dst" / "plain.png") as a, Image.open(d / "dst" / "rough.png") as b:
                self.assertEqual((a.convert("RGBA").getpixel((5, 5))[3], b.getpixel((5, 5))[3]), (255, 77))

    def test_a_picture_that_brings_its_outline_is_not_guessed_again(self):
        """頭是從去過背的整張畫面裁下來的。再猜一次會只認出頭髮；照原本的輪廓只重看邊緣，還要比原本的細。"""
        with tempfile.TemporaryDirectory() as d:
            d, f = Path(d), Fake(400, 300, 160)
            want = f.photo(d / "src" / "a.png", (800, 600))
            with Image.open(d / "src" / "a.png") as im:
                im = im.convert("RGB")
                im.putalpha(Image.fromarray(((want > 0.7) * 255).astype(np.uint8)))          # 粗的：一刀切，還切多了一點
                im.save(d / "src" / "a.png")
            with mock.patch.object(f, "find", side_effect=AssertionError), mock.patch.object(f, "outline", side_effect=AssertionError):
                got = N.run(d / "src", d / "dst", f)
            self.assertEqual(got["沒認出人"], [])
            with Image.open(d / "dst" / "a.png") as im:
                self.assertLess(float(np.abs(np.asarray(im)[..., 3] / 255 - want).max()), 0.02)

    def test_only_png(self):
        with tempfile.TemporaryDirectory() as d:
            toy.noise(Path(d) / "src" / "a.jpg", 1)
            with self.assertRaises(SystemExit) as e:
                N.run(Path(d) / "src", Path(d) / "dst", Fake())
            self.assertIn("不是 PNG", str(e.exception))


@unittest.skipIf(np is None, "沒有 numpy 或 Pillow")
class Called(unittest.TestCase):
    """matte.py 借顯卡、叫另一個有 PyTorch 的 Python 跑 matte_net.py。"""

    def go(self, d: Path, *extra, python="py", lease={"ok": True}, code=0):
        ran, asked = [], []

        @contextlib.contextmanager
        def fn(job, need, wait, project=""):
            asked.append((job, need))
            yield lease
        toy.noise(d / "src" / "a.png", 1)
        with mock.patch.object(M.locate, "torch_python", lambda: python), mock.patch.object(M.subprocess, "run", lambda cmd, **kw: ran.append((cmd, kw)) or mock.Mock(returncode=code)):
            got = quiet(M.main, [str(d / "src"), str(d / "dst"), "--model", str(d / "models" / "vitmatte" / "model.safetensors"), *extra], lease_fn=fn)
        return got, ran, asked

    def test_runs_the_other_python_under_one_lease(self):
        with tempfile.TemporaryDirectory() as d:
            (code, _), ran, asked = self.go(Path(d))
            self.assertEqual((code, asked), (0, [("3D 人像去背", M.NEED_MIB)]))
            cmd, kw = ran[0]
            self.assertEqual((cmd[0], Path(cmd[cmd.index("--models") + 1]).name, cmd[cmd.index("--device") + 1]), ("py", "models", "cuda"))
            self.assertEqual(Path(next(c for c in cmd if str(c).endswith(".py"))).name, "matte_net.py")
            self.assertEqual((kw["env"]["HF_HUB_OFFLINE"], kw["env"]["TRANSFORMERS_OFFLINE"]), ("1", "1"))      # 執行時不連網路
            self.assertNotIn("--side", cmd)
            _, ran, _ = self.go(Path(d), "--side", "3840")                                                      # 頭從原檔裁下來比較大：照那個大小細看
            self.assertEqual(ran[0][0][ran[0][0].index("--side") + 1], "3840")

    def test_a_busy_card_is_not_used(self):
        with tempfile.TemporaryDirectory() as d:
            (code, said), ran, _ = self.go(Path(d), lease={"ok": False, "reason": "別人保留中"})
            self.assertEqual((code, ran), (4, []))
            self.assertIn("別人保留中", said)
            with mock.patch.object(M.gpu_guard, "old_rule", lambda need: "有人在用顯卡"):         # 仲裁器沒開，照舊規則顯卡被佔用
                (code, _), ran, _ = self.go(Path(d), "--wait", "0", lease=None)
            self.assertEqual((code, ran), (4, []))

    def test_processor_needs_no_lease(self):
        with tempfile.TemporaryDirectory() as d:
            (code, _), ran, asked = self.go(Path(d), "--device", "cpu")
            self.assertEqual((code, asked, ran[0][0][ran[0][0].index("--device") + 1]), (0, [], "cpu"))

    def test_says_what_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            (code, said), ran, _ = self.go(Path(d), python=None)
            self.assertEqual((code, ran), (5, []))
            self.assertIn("PyTorch", said)
        with tempfile.TemporaryDirectory() as d:
            (code, _), _, _ = self.go(Path(d), code=1)
            self.assertEqual(code, 1)

    def test_finds_the_python_that_has_torch(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "python.exe"
            with mock.patch.dict(os.environ, {"OMNIS_M3D_TORCH_PYTHON": str(exe)}):
                self.assertIsNone(locate.torch_python())                                     # 指到不存在的檔案：當成沒有
                exe.write_text("", encoding="utf-8")
                self.assertEqual(locate.torch_python(), str(exe))


if __name__ == "__main__":
    unittest.main()
