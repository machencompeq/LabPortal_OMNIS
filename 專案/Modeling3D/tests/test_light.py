"""還原光線。基底圖和照片都是程式算出來的假資料，不開 Blender、不碰顯卡。"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import light_fit as L      # noqa: E402

W, H, N = 64, 48, 24


def smooth_basis(n=N, seed=0, w=W, h=H):
    """n 張彼此不相干、各自平滑的假基底圖：小張的亂數放大。全部是正的。"""
    rng = np.random.default_rng(seed)
    small = rng.random((n, 6, 8, 3)).astype(np.float32)
    out = np.empty((n, h, w, 3), np.float32)
    for i in range(n):
        for c in range(3):
            out[i, :, :, c] = np.asarray(Image.fromarray(small[i, :, :, c]).resize((w, h), Image.BICUBIC))
    return np.clip(out, 0.02, None) * 0.08


def scene(seed=0, n=N, spiky=False):
    """假基底圖、已知的亮度、照這個亮度加起來的照片（線性，最亮的地方是 0.8，不會過曝）。"""
    rng = np.random.default_rng(seed + 100)
    basis = smooth_basis(n, seed)
    weights = rng.random((n, 3)) + 0.2
    if spiky:                                       # 只有幾盞亮，其他全暗
        weights *= (rng.random((n, 1)) < 0.25)
        weights[0] = 1.0
    photo = L.relit(basis, weights)
    k = 0.8 / float(photo.max())
    return basis, weights * k, photo * k


def as_png(path: Path, linear, alpha=None) -> Path:
    """線性的圖轉成螢幕色存成 PNG；alpha 有給就存成帶透明度的。"""
    rgb = (L.to_srgb(linear) * 255 + 0.5).astype(np.uint8)
    if alpha is not None:
        rgb = np.dstack([rgb, (np.asarray(alpha, dtype=np.float32) * 255 + 0.5).astype(np.uint8)])
    Image.fromarray(rgb).save(path)
    return path


def write_basis(folder: Path, basis, alpha=False) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for i, one in enumerate(basis):
        np.save(folder / f"light_{i:02d}.npy", np.dstack([one, np.ones(one.shape[:2], np.float32)]) if alpha else one)
    return folder


def quiet(fn, *args, **kw):
    """跑一個會印訊息的函式，回傳（結果, 印出來的字）。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = fn(*args, **kw)
    return got, buf.getvalue()


class Directions(unittest.TestCase):
    def test_unit_length_fixed_order_and_evenly_spread(self):
        d = L.directions()
        self.assertEqual(d.shape, (L.N_LIGHTS, 3))
        self.assertEqual(L.N_LIGHTS, 24)
        np.testing.assert_allclose(np.linalg.norm(d, axis=1), 1.0, atol=1e-12)
        np.testing.assert_array_equal(d, L.directions())                   # 每次都一樣，不靠亂數
        self.assertGreater(d[0, 2], 0.9)                                    # 第 0 盞最靠近正上方
        self.assertLess(d[-1, 2], -0.9)                                     # 最後一盞最靠近正下方
        self.assertTrue(np.all(np.diff(d[:, 2]) < 0))                       # 由上往下排
        ang = np.degrees(np.arccos(np.clip(d @ d.T, -1, 1)))
        np.fill_diagonal(ang, 999)
        self.assertGreater(ang.min(), 25.0)                                 # 沒有兩盞擠在一起
        self.assertLess(np.abs(d.mean(0)).max(), 0.05)                      # 四面八方大致平均

    def test_other_counts(self):
        self.assertEqual(L.directions(0).shape, (0, 3))
        self.assertEqual(L.directions(1).shape, (1, 3))
        np.testing.assert_allclose(np.linalg.norm(L.directions(100), axis=1), 1.0, atol=1e-12)

    def test_neighbours_are_symmetric_and_everyone_has_some(self):
        adj = L.neighbours(L.directions())
        np.testing.assert_array_equal(adj, adj.T)
        self.assertEqual(np.trace(adj), 0)
        self.assertTrue(np.all(adj.sum(1) >= 1))
        self.assertTrue(np.all(adj.sum(1) <= 8))
        self.assertEqual(L.neighbours(L.directions(1)).shape, (1, 1))


class Colour(unittest.TestCase):
    def test_round_trip_and_known_values(self):
        x = np.linspace(0, 1, 257)
        np.testing.assert_allclose(L.to_srgb(L.to_linear(x)), x, atol=1e-9)
        np.testing.assert_allclose(L.to_linear(L.to_srgb(x)), x, atol=1e-9)
        self.assertAlmostEqual(float(L.to_linear(0.5)), 0.21404, places=4)
        self.assertAlmostEqual(float(L.to_linear(0.04045)), 0.04045 / 12.92, places=9)
        self.assertEqual(float(L.to_linear(0.0)), 0.0)
        self.assertAlmostEqual(float(L.to_srgb(1.0)), 1.0, places=9)

    def test_out_of_range_is_clamped_and_float32_stays_float32(self):
        self.assertEqual(float(L.to_srgb(7.0)), 1.0)
        self.assertEqual(float(L.to_srgb(-1.0)), 0.0)
        self.assertEqual(L.to_srgb(np.zeros((2, 2), np.float32)).dtype, np.float32)
        self.assertEqual(L.to_linear(np.zeros((2, 2), np.float32)).dtype, np.float32)


class Files(unittest.TestCase):
    def test_load_basis_takes_three_or_four_channels(self):
        with tempfile.TemporaryDirectory() as d:
            basis = smooth_basis(3)
            got = L.load_basis(write_basis(Path(d) / "a", basis))
            self.assertEqual((got.shape, got.dtype), ((3, H, W, 3), np.float32))
            np.testing.assert_array_equal(got, basis)
            np.testing.assert_array_equal(L.load_basis(write_basis(Path(d) / "b", basis, alpha=True)), basis)

    def test_load_basis_says_which_one_is_wrong(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            with self.assertRaisesRegex(ValueError, "沒有基底圖"):
                L.load_basis(d)
            write_basis(d, smooth_basis(4))
            (d / "light_02.npy").unlink()
            with self.assertRaisesRegex(ValueError, r"light_02\.npy"):
                L.load_basis(d)
            np.save(d / "light_02.npy", np.zeros((H + 2, W, 3), np.float32))
            with self.assertRaisesRegex(ValueError, r"light_02\.npy.*不一樣大"):
                L.load_basis(d)
            np.save(d / "light_02.npy", np.zeros((H, W), np.float32))
            with self.assertRaisesRegex(ValueError, r"light_02\.npy.*形狀"):
                L.load_basis(d)
            np.save(d / "light_02.npy", np.zeros((H, W, 3), np.float32))
            self.assertEqual(L.load_basis(d).shape[0], 4)
            with self.assertRaisesRegex(ValueError, r"light_04\.npy.*少 20 張"):
                L.load_basis(d, n=24)                                        # 說好 24 盞，只有 4 張

    def test_load_photo_resizes_keeps_alpha_and_gives_linear(self):
        with tempfile.TemporaryDirectory() as d:
            lin = np.full((H, W, 3), 0.21404, np.float32)
            alpha = np.zeros((H, W), np.float32)
            alpha[:, : W // 2] = 1
            got, a = L.load_photo(as_png(Path(d) / "p.png", lin, alpha))
            self.assertEqual((got.shape, a.shape), ((H, W, 3), (H, W)))
            np.testing.assert_allclose(got, 0.21404, atol=0.004)            # 存成 8 位元再讀回來，差不到半階
            np.testing.assert_array_equal(a, alpha)
            small, a2 = L.load_photo(Path(d) / "p.png", (32, 24))
            self.assertEqual((small.shape, a2.shape), ((24, 32, 3), (24, 32)))
            plain, a3 = L.load_photo(as_png(Path(d) / "q.png", lin))
            self.assertEqual(float(a3.min()), 1.0)                          # 沒有透明度的照片，全部算不透明
            self.assertEqual(plain.dtype, np.float32)

    def test_load_photo_turns_phone_photos_upright(self):
        with tempfile.TemporaryDirectory() as d:
            exif = Image.Exif()
            exif[0x0112] = 6                                                # 手機直拍：檔案裡是橫的，附註說要轉 90 度
            Image.new("RGB", (40, 20), (200, 100, 50)).save(Path(d) / "p.jpg", exif=exif)
            got, _ = L.load_photo(Path(d) / "p.jpg")
            self.assertEqual(got.shape, (40, 20, 3))
            self.assertEqual(L._shape_of(Path(d) / "p.jpg"), (20, 40))

    def test_hdr_round_trip(self):
        rng = np.random.default_rng(3)
        with tempfile.TemporaryDirectory() as d:
            for w, h in ((128, 64), (9, 5), (300, 2), (5, 4)):             # 最後一組寬度小於 8，走平坦寫法
                im = (rng.random((h, w, 3)) ** 3 * 40).astype(np.float32)   # 有很暗的，也有超過 1 很多的
                im[0, 0] = 0
                im[-1, -1] = (1e-6, 2e-6, 3e-6)
                L.write_hdr(Path(d) / "e.hdr", im)
                back = L.read_hdr(Path(d) / "e.hdr")
                self.assertEqual((back.shape, back.dtype), ((h, w, 3), np.float32))
                top = im.max(-1, keepdims=True)
                self.assertLess(float((np.abs(back - im) / np.maximum(top, 1e-30)).max()), 0.01, (w, h))   # 誤差不到最亮色版的 1%
                np.testing.assert_array_equal(back[0, 0], 0)
            head = (Path(d) / "e.hdr").read_bytes()[:60]
            self.assertTrue(head.startswith(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 4 +X 5\n"))

    def test_hdr_row_that_looks_like_a_compressed_header_survives(self):
        # 平坦寫法的地雷：某一列開頭的像素剛好是 2、2、寬度。用分色版寫法就不會被讀錯。
        w, h = 128, 3
        im = np.full((h, w, 3), 0.25, np.float32)
        im[1, 0] = (2 / 256, 2 / 256, 0.0)          # 編碼後是 (2, 2, 0, 128)，跟寬度 128 的壓縮標記一模一樣
        with tempfile.TemporaryDirectory() as d:
            L.write_hdr(Path(d) / "e.hdr", im)
            back = L.read_hdr(Path(d) / "e.hdr")
        np.testing.assert_allclose(back[1, 1:], 0.25, rtol=0.01)
        np.testing.assert_allclose(back[2], 0.25, rtol=0.01)

    def test_read_hdr_reads_real_run_length_rows_and_rejects_other_files(self):
        w, h = 16, 2
        body = b""
        for _ in range(h):
            body += bytes([2, 2, 0, w]) + bytes([128 + w, 128]) * 3 + bytes([128 + w, 129])     # 每個色版：同一個值重複 16 次
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "run.hdr"
            p.write_bytes(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 2 +X 16\n" + body)
            got = L.read_hdr(p)
            np.testing.assert_allclose(got, 128.5 / 256 * 2, rtol=1e-6)     # (128 + 0.5) × 2^(129 − 136)
            (Path(d) / "no.hdr").write_bytes(b"not a picture")
            with self.assertRaisesRegex(ValueError, "不是 Radiance"):
                L.read_hdr(Path(d) / "no.hdr")
            (Path(d) / "turned.hdr").write_bytes(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n+X 16 -Y 2\n" + body)
            with self.assertRaisesRegex(ValueError, "方向"):
                L.read_hdr(Path(d) / "turned.hdr")

    def test_save_and_load(self):
        _, weights, _ = scene(1)
        rep = {"weights": weights, "中位數_階": np.float32(1.25), "用到的像素": np.int64(77), "各色版_階": [1.0, 2.0, 3.0], "照不到的燈": []}
        with tempfile.TemporaryDirectory() as d:
            L.save(Path(d) / "light.json", weights, rep)
            doc = json.loads((Path(d) / "light.json").read_text(encoding="utf-8"))
            got = L.load(Path(d) / "light.json")
        self.assertEqual(len(doc["燈"]), N)
        self.assertEqual(set(doc["燈"][0]), {"方向", "顏色"})
        self.assertNotIn("weights", doc["量到"])
        self.assertEqual(doc["量到"]["用到的像素"], 77)
        np.testing.assert_allclose(got["weights"], weights)
        np.testing.assert_allclose(got["dirs"], L.directions())
        self.assertEqual(got["量到"]["中位數_階"], 1.25)


class Solve(unittest.TestCase):
    def test_finds_the_lighting_of_a_photo_saved_as_png(self):
        basis, weights, photo = scene(0)
        with tempfile.TemporaryDirectory() as d:
            seen, _ = L.load_photo(as_png(Path(d) / "p.png", photo))       # 照片經過 8 位元存檔，跟真的照片一樣
        rep = L.solve(basis, seen, np.ones((H, W), bool))
        self.assertEqual(rep["weights"].shape, (N, 3))
        self.assertTrue(np.all(rep["weights"] >= 0))
        self.assertLess(rep["中位數_階"], 1.0)
        self.assertLess(rep["九成五_階"], 1.5)
        self.assertEqual((rep["用到的像素"], rep["過曝排除"], rep["照不到的燈"]), (W * H, 0, []))
        self.assertEqual(len(rep["各色版_階"]), 3)
        again = (np.abs(L.to_srgb(L.relit(basis, rep["weights"])) - L.to_srgb(seen)) * 255).mean(-1)
        self.assertAlmostEqual(float(np.median(again)), rep["中位數_階"], places=2)   # 回報的數字跟自己重算的一樣

    def test_exact_photo_gives_back_the_exact_weights(self):
        basis, weights, photo = scene(2)
        rep = L.solve(basis, photo, np.ones((H, W), bool))
        np.testing.assert_allclose(rep["weights"], weights, rtol=1e-3, atol=1e-4)
        self.assertLess(rep["中位數_階"], 0.01)

    def test_weights_never_go_negative(self):
        basis, weights, photo = scene(3)
        photo = np.clip(photo - 1.5 * basis[5] * weights[5], 0, None)       # 照片比任何一種打光都暗：沒有限制的話會解出負的亮度
        rep = L.solve(basis, photo, np.ones((H, W), bool))
        self.assertTrue(np.all(rep["weights"] >= 0))
        self.assertTrue(np.any(rep["weights"] == 0))

    def test_lights_that_reach_nothing_stay_off(self):
        basis, weights, photo = scene(4)
        basis[[3, 17]] = 0                                                  # 這兩盞照不到人
        photo = L.relit(basis, weights)
        for smooth in (0.0, 2.0):
            rep = L.solve(basis, photo, np.ones((H, W), bool), smooth=smooth)
            np.testing.assert_array_equal(rep["weights"][[3, 17]], 0)
            self.assertEqual(rep["照不到的燈"], [3, 17])
        self.assertLess(L.solve(basis, photo, np.ones((H, W), bool))["中位數_階"], 0.05)

    def test_all_dark_basis_does_not_crash(self):
        rep = L.solve(np.zeros((4, 8, 8, 3), np.float32), np.full((8, 8, 3), 0.2, np.float32), np.ones((8, 8), bool))
        np.testing.assert_array_equal(rep["weights"], 0)
        self.assertEqual(rep["照不到的燈"], [0, 1, 2, 3])

    def test_lights_that_look_the_same_do_not_break_it(self):
        basis, weights, photo = scene(5)
        basis[7] = basis[6]                                                 # 兩盞照出來一模一樣：誰亮多少分不出來，但加起來要對
        photo = L.relit(basis, weights)
        rep = L.solve(basis, photo, np.ones((H, W), bool))
        self.assertLess(rep["中位數_階"], 0.05)
        np.testing.assert_allclose(rep["weights"][6] + rep["weights"][7], weights[6] + weights[7], rtol=1e-3)

    def test_blown_out_pixels_are_left_out(self):
        basis, weights, photo = scene(6)
        spoiled = photo.copy()
        spoiled[:10, :20] = 1.0                                             # 一塊過曝：真正多亮已經不知道了
        mask = np.ones((H, W), bool)
        rep = L.solve(basis, spoiled, mask)
        self.assertEqual((rep["過曝排除"], rep["用到的像素"]), (200, W * H - 200))
        np.testing.assert_allclose(rep["weights"], weights, rtol=1e-3, atol=1e-4)
        fooled = L.solve(basis, spoiled, mask, clip=2.0)                    # 不排除的話會被那一塊帶歪
        self.assertEqual(fooled["過曝排除"], 0)
        self.assertGreater(np.abs(fooled["weights"] - weights).max(), 10 * np.abs(rep["weights"] - weights).max())

    def test_pixels_outside_the_mask_do_not_matter(self):
        basis, weights, photo = scene(7)
        mask = np.zeros((H, W), bool)
        mask[8:40, 10:50] = True
        junk = photo.copy()
        junk[~mask] = np.random.default_rng(1).random((int((~mask).sum()), 3)) * 0.9
        a, b = L.solve(basis, photo, mask), L.solve(basis, junk, mask)
        np.testing.assert_array_equal(a["weights"], b["weights"])
        self.assertEqual(a["用到的像素"], int(mask.sum()))
        self.assertEqual(a["中位數_階"], b["中位數_階"])
        for other in (mask.astype(np.float32), mask.astype(np.uint8) * 255):   # 遮罩給 0 到 1 的小數或 0／255 的圖都可以
            np.testing.assert_array_equal(L.solve(basis, junk, other)["weights"], a["weights"])

    def test_smooth_evens_out_neighbouring_lights(self):
        basis, weights, photo = scene(8, spiky=True)
        mask = np.ones((H, W), bool)
        plain, soft, softer = (L.solve(basis, photo, mask, smooth=s) for s in (0.0, 1.0, 20.0))
        np.testing.assert_allclose(plain["weights"], weights, rtol=1e-3, atol=1e-4)
        rough = [L.roughness(r["weights"]) for r in (plain, soft, softer)]
        self.assertLess(rough[1], 0.8 * rough[0])
        self.assertLess(rough[2], 0.5 * rough[1])
        self.assertGreaterEqual(soft["中位數_階"], plain["中位數_階"])       # 換來的是跟照片沒那麼貼
        self.assertTrue(np.all(softer["weights"] >= 0))

    def test_smooth_uses_the_directions_it_is_given(self):
        basis, weights, photo = scene(9, n=6, spiky=True)
        line = np.array([[np.cos(a), np.sin(a), 0.0] for a in np.radians([0, 20, 40, 60, 80, 100])])   # 排成一排：只有前後兩盞算相鄰
        got = L.solve(basis, photo, np.ones((H, W), bool), smooth=5.0, dirs=line)
        self.assertEqual(L.neighbours(line).sum(1).astype(int).tolist(), [1, 2, 2, 2, 2, 1])
        self.assertLess(L.roughness(got["weights"], line), L.roughness(weights, line))

    def test_answer_does_not_depend_on_how_pixels_are_batched(self):
        basis, _, photo = scene(10)
        mask = np.ones((H, W), bool)
        mask[::3] = False
        whole = L.solve(basis, photo, mask)
        old = L.BLOCK
        try:
            L.BLOCK = 97                                                    # 一次只拿 97 個像素，分很多批
            parts = L.solve(basis, photo, mask)
        finally:
            L.BLOCK = old
        np.testing.assert_allclose(parts["weights"], whole["weights"], rtol=1e-7, atol=1e-10)
        self.assertAlmostEqual(parts["中位數_階"], whole["中位數_階"], places=3)

    def test_slower_solver_takes_over_when_the_usual_one_gives_up(self):
        basis, weights, photo = scene(14)

        def gives_up(*args, **kw):
            raise RuntimeError("Maximum number of iterations reached.")

        with unittest.mock.patch("scipy.optimize.nnls", gives_up):
            rep = L.solve(basis, photo, np.ones((H, W), bool))
        np.testing.assert_allclose(rep["weights"], weights, rtol=1e-3, atol=1e-4)
        self.assertTrue(np.all(rep["weights"] >= 0))

    def test_says_what_is_wrong_with_the_input(self):
        basis, _, photo = scene(11, n=4)
        ok = np.ones((H, W), bool)
        with self.assertRaisesRegex(ValueError, "沒有可以拿來解的像素"):
            L.solve(basis, photo, np.zeros((H, W), bool))
        with self.assertRaisesRegex(ValueError, "沒有可以拿來解的像素"):
            L.solve(basis, np.ones((H, W, 3), np.float32), ok)             # 整張過曝
        with self.assertRaisesRegex(ValueError, "照片的大小"):
            L.solve(basis, photo[:, :-1], ok)
        with self.assertRaisesRegex(ValueError, "遮罩的大小"):
            L.solve(basis, photo, ok[:-1])
        with self.assertRaisesRegex(ValueError, "基底圖要是"):
            L.solve(basis[..., :2], photo, ok)

    def test_relit_shape_and_sum(self):
        basis, weights, photo = scene(12)
        got = L.relit(basis, weights)
        self.assertEqual((got.shape, got.dtype), ((H, W, 3), np.float32))
        np.testing.assert_allclose(got, photo, rtol=1e-5)
        one = np.zeros((N, 3))
        one[4] = (1, 0, 2)
        np.testing.assert_allclose(L.relit(basis, one), basis[4] * np.array([1, 0, 2], np.float32), rtol=1e-6)


class Environment(unittest.TestCase):
    SIZE = (128, 64)

    def test_direction_and_picture_position_go_both_ways(self):
        d = L.directions(200)
        np.testing.assert_allclose(L.uv_to_dir(L.dir_to_uv(d)), d, atol=1e-12)
        uv = np.random.default_rng(0).random((50, 2)) * 0.98 + 0.01
        np.testing.assert_allclose(L.dir_to_uv(L.uv_to_dir(uv)), uv, atol=1e-12)
        self.assertEqual(L.dir_to_uv(d).shape, (200, 2))

    def test_same_formula_as_blender(self):
        # Blender 5.3.1 自己的寫法（EEVEE 和 Cycles 的著色器原文都是這兩行）：
        #   u = -atan2(y, x) / 2π + 0.5        v = atan2(z, hypot(x, y)) / π + 0.5
        d = np.random.default_rng(2).normal(size=(300, 3))
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        u = -np.arctan2(d[:, 1], d[:, 0]) / (2 * np.pi) + 0.5
        v = np.arctan2(d[:, 2], np.hypot(d[:, 0], d[:, 1])) / np.pi + 0.5
        np.testing.assert_allclose(L.dir_to_uv(d), np.stack([u % 1.0, v], 1), atol=1e-12)

    def test_the_layout_is_the_one_written_in_the_file_header(self):
        for d, u in (((1, 0, 0), 0.5), ((0, 1, 0), 0.25), ((0, -1, 0), 0.75), ((-1, 0, 0), 0.0)):
            np.testing.assert_allclose(L.dir_to_uv(d), (u, 0.5), atol=1e-12)                 # +X 在正中間、背後在左邊四分之一、正前方在四分之三
        self.assertAlmostEqual(float(L.dir_to_uv((0, 0, 1))[1]), 1.0)                         # 正上方在最上緣
        self.assertAlmostEqual(float(L.dir_to_uv((0, 0, -1))[1]), 0.0)
        self.assertEqual(L.uv_to_pixel((0.5, 1.0), self.SIZE).tolist(), [64, 0])              # 第 0 列是圖的最上面
        self.assertEqual(L.uv_to_pixel((0.0, 0.0), self.SIZE).tolist(), [0, 63])
        self.assertEqual(L.uv_to_pixel((0.999, 0.5), self.SIZE).tolist(), [127, 32])

    def test_one_light_shines_where_its_direction_says(self):
        dirs = L.directions()
        for i in (4, 9, 12, 15, 19):                                                          # 不挑最靠近上下兩端的，那裡一欄只有一點點寬
            one = np.zeros((N, 3))
            one[i] = (1.0, 0.5, 0.25)
            env = L.environment(one, size=self.SIZE)
            self.assertEqual((env.shape, env.dtype), ((64, 128, 3), np.float32))
            row, col = np.unravel_index(int(env[:, :, 0].argmax()), env.shape[:2])
            want = L.uv_to_pixel(L.dir_to_uv(dirs[i]), self.SIZE)
            self.assertLessEqual(abs(row - want[1]), 1, i)
            self.assertLessEqual(min(abs(col - want[0]), 128 - abs(col - want[0])), 1, i)     # 左右兩邊是接在一起的
            np.testing.assert_allclose(env[row, col], env[row, col, 0] * np.array([1.0, 0.5, 0.25]), rtol=1e-5)   # 顏色照亮度的比例

    def test_known_directions_land_on_known_columns(self):
        for d, col in (((1, 0, 0), 64), ((0, 1, 0), 32), ((0, -1, 0), 96)):
            env = L.environment(np.ones((1, 3)), dirs=np.array([d], dtype=float), size=self.SIZE, spread_deg=10)
            row, got = np.unravel_index(int(env[:, :, 1].argmax()), env.shape[:2])
            self.assertIn(got, (col - 1, col), d)                                             # 方向剛好在兩欄中間
            self.assertIn(row, (31, 32), d)

    def test_straight_up_is_the_top_row(self):
        for d, row in (((0, 0, 1), 0), ((0, 0, -1), 63)):
            env = L.environment(np.ones((1, 3)), dirs=np.array([d], dtype=float), size=self.SIZE)
            self.assertEqual(int(env[:, :, 0].max(1).argmax()), row)
            np.testing.assert_allclose(env[row, :, 0], env[row, 0, 0], rtol=1e-5)             # 那一整列一樣亮

    def test_total_light_equals_the_weights_whatever_the_softness(self):
        _, weights, _ = scene(13)
        solid = L.solid_angles(self.SIZE)
        self.assertAlmostEqual(float(solid.sum() * 128), 4 * np.pi, places=9)
        for spread, gain in ((35.0, 1.0), (10.0, 1.0), (80.0, 2.5)):
            env = L.environment(weights, size=self.SIZE, spread_deg=spread, gain=gain)
            np.testing.assert_allclose((env * solid[:, None, None]).sum((0, 1)), weights.sum(0) * gain, rtol=1e-4)
        self.assertEqual(float(L.environment(np.zeros((N, 3)), size=(16, 8)).max()), 0.0)

    def test_softer_spot_is_wider_and_dimmer(self):
        one = np.zeros((N, 3))
        one[12] = 1
        sharp, soft = (L.environment(one, size=self.SIZE, spread_deg=s)[:, :, 0] for s in (15.0, 60.0))
        self.assertGreater(float(sharp.max()), 4 * float(soft.max()))
        self.assertGreater(int((soft > soft.max() / 2).sum()), 4 * int((sharp > sharp.max() / 2).sum()))


class Main(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.basis, self.weights, self.photo = scene(20)
        self.alpha = np.zeros((H, W), np.float32)
        self.alpha[6:42, 8:56] = 1
        write_basis(self.d / "basis", self.basis)

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, *extra):
        return quiet(L.main, ["--basis", str(self.d / "basis"), "--out", str(self.d / "out"), *extra])

    def test_writes_four_files_and_passes(self):
        as_png(self.d / "photo.png", self.photo, self.alpha)
        code, said = self.run_main("--photo", str(self.d / "photo.png"))
        self.assertEqual(code, 0, said)
        self.assertIn("過關", said)
        out = self.d / "out"
        self.assertEqual(sorted(f.name for f in out.iterdir()), ["diff.png", "environment.hdr", "light.json", "relit.png"])
        doc = json.loads((out / "light.json").read_text(encoding="utf-8"))
        self.assertEqual(len(doc["燈"]), N)
        self.assertEqual(doc["量到"]["用到的像素"], int(self.alpha.sum()))             # 只比照片不透明的地方
        self.assertLess(doc["量到"]["中位數_階"], 1.0)
        self.assertEqual((doc["量到"]["燈數"], doc["量到"]["大小"], doc["量到"]["注意"]), (N, [W, H], []))
        got = L.load(out / "light.json")["weights"]
        np.testing.assert_allclose(got, self.weights, rtol=0.25, atol=0.02)          # 照片存成 8 位元，亮度只會大約一樣
        with Image.open(out / "relit.png") as im:
            self.assertEqual((im.size, im.mode), ((W, H), "RGB"))
            again = np.asarray(im, dtype=np.float32)
        want = (L.to_srgb(self.photo) * 255)
        self.assertLess(float(np.median(np.abs(again - want)[self.alpha > 0.5])), 1.5)
        with Image.open(out / "diff.png") as im:
            heat = np.asarray(im)
        self.assertEqual(heat.shape, (H, W, 3))
        self.assertEqual(int(heat[self.alpha < 0.5].max()), 0)                       # 不在比較範圍裡的是黑的
        env = L.read_hdr(out / "environment.hdr")
        self.assertEqual(env.shape, (64, 128, 3))
        np.testing.assert_allclose(env, L.environment(got), rtol=0.02, atol=1e-6)

    def test_mask_picture_decides_what_is_compared(self):
        as_png(self.d / "photo.png", self.photo)                                     # 照片沒有去背
        Image.fromarray((self.alpha * 255).astype(np.uint8)).save(self.d / "mask.png")
        code, said = self.run_main("--photo", str(self.d / "photo.png"), "--mask", str(self.d / "mask.png"))
        self.assertEqual(code, 0, said)
        self.assertNotIn("注意", said)
        doc = json.loads((self.d / "out" / "light.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["量到"]["用到的像素"], int(self.alpha.sum()))

    def test_plain_photo_without_mask_gets_a_warning(self):
        as_png(self.d / "photo.png", self.photo)
        code, said = self.run_main("--photo", str(self.d / "photo.png"))
        self.assertEqual(code, 0, said)
        self.assertIn("沒有去背", said)

    def test_photo_of_another_size_is_scaled_and_odd_shape_is_flagged(self):
        big = np.asarray(Image.fromarray((L.to_srgb(self.photo) * 255 + 0.5).astype(np.uint8)).resize((W * 4, H * 4), Image.BICUBIC))
        Image.fromarray(big).save(self.d / "big.png")
        code, said = self.run_main("--photo", str(self.d / "big.png"))
        self.assertEqual(code, 0, said)
        self.assertNotIn("長寬比", said)
        Image.fromarray(big[:, : W * 2]).save(self.d / "narrow.png")
        code, said = self.run_main("--photo", str(self.d / "narrow.png"))
        self.assertIn("長寬比不一樣", said)

    def test_wrong_photo_fails(self):
        noise = np.random.default_rng(5).random((H, W, 3)).astype(np.float32) * 0.9
        as_png(self.d / "other.png", noise, self.alpha)
        code, said = self.run_main("--photo", str(self.d / "other.png"))
        self.assertEqual(code, 1, said)
        self.assertIn("沒過", said)
        self.assertTrue((self.d / "out" / "light.json").exists())                    # 沒過也把結果留下來看

    def test_model_not_covering_the_mask_is_reported(self):
        holed = self.basis.copy()
        holed[:, 6:12, 8:56] = 0                                                     # 模型比照片裡的人矮一截
        write_basis(self.d / "basis", holed)
        as_png(self.d / "photo.png", self.photo, self.alpha)
        code, said = self.run_main("--photo", str(self.d / "photo.png"))
        self.assertIn("模型沒蓋到", said)
        doc = json.loads((self.d / "out" / "light.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["量到"]["模型沒蓋到的像素"], 6 * 48)
        self.assertEqual(doc["量到"]["用到的像素"], int(self.alpha.sum()) - 6 * 48)

    def test_missing_files_are_explained(self):
        as_png(self.d / "photo.png", self.photo, self.alpha)
        (self.d / "basis" / "light_05.npy").unlink()
        code, said = self.run_main("--photo", str(self.d / "photo.png"))
        self.assertEqual(code, 2)
        self.assertIn("light_05.npy", said)
        code, said = quiet(L.main, ["--basis", str(self.d / "nowhere"), "--photo", str(self.d / "photo.png"), "--out", str(self.d / "out")])
        self.assertEqual(code, 2)
        self.assertIn("沒有基底圖", said)
        write_basis(self.d / "basis", self.basis)
        code, said = self.run_main("--photo", str(self.d / "gone.png"))
        self.assertEqual(code, 2)
        self.assertIn("沒有做完", said)


if __name__ == "__main__":
    unittest.main()
