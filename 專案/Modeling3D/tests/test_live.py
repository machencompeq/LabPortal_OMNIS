"""即時看模型：把模型整理成網頁畫得動的小檔，並算好轉頭和換光要用的資料。用一個捏出來的小人檢查，不需要顯卡。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import numpy as np
    import scipy  # noqa: F401
except ImportError:
    np = None
if np is not None:
    import crop
    import live as V
    import splat_color as SC

SKIN, WHITE, DARK, HAIR = (0.88, 0.66, 0.58), (0.95, 0.95, 0.97), (0.10, 0.08, 0.08), (0.16, 0.11, 0.10)


def ball(n, r, at=(0, 0, 0), stretch=(1, 1, 1)):
    """球面上平均撒 n 個點。回傳位置和往外的方向。"""
    i = np.arange(n) + 0.5
    ph, th = np.arccos(1 - 2 * i / n), np.pi * (1 + 5 ** 0.5) * i
    d = np.stack([np.cos(th) * np.sin(ph), np.sin(th) * np.sin(ph), np.cos(ph)], 1)
    out = d / np.array(stretch)
    return d * r * np.array(stretch) + np.array(at), out / np.linalg.norm(out, axis=1, keepdims=True)


def tube(n, r, z0, z1, at=(0, 0)):
    """直立的圓筒。"""
    i = np.arange(n) + 0.5
    th = np.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(th) * r + at[0], np.sin(th) * r + at[1], z0 + (z1 - z0) * i / n], 1)


def splats(xyz, rgb, size=0.004, alpha=0.9, flat=None):
    """點，欄位跟訓練工具存的一樣。平常是圓的；給 flat（每個點的表面方向）就壓扁貼在表面上。"""
    n = len(xyz)
    p = np.zeros(n, dtype=[(k, "<f4") for k in ("x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", *(f"f_rest_{i}" for i in range(45)), "opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3")])
    for i, k in enumerate("xyz"):
        p[k] = np.asarray(xyz)[:, i]
    for i in range(3):
        p[f"f_dc_{i}"] = (np.broadcast_to(np.asarray(rgb), (n, 3))[:, i] - 0.5) / SC.C0
        p[f"scale_{i}"] = np.log(size)
    p["opacity"], p["rot_0"] = np.log(alpha / (1 - alpha)), 1
    if flat is not None:                                                            # 把 z 軸轉到表面方向
        p["scale_2"], p["rot_0"], p["rot_1"], p["rot_2"] = np.log(size / 8), 1 + flat[:, 2], -flat[:, 1], flat[:, 0]
    return p


def person():
    """小人（公尺，頭頂朝上，臉朝 −y）：頭、脖子、比脖子高的白領子、深色的身體。回傳點和每一塊的範圍。"""
    head, _ = ball(9000, 0.11, (0, 0, 1.45), (0.8, 1.0, 1.15))
    chin = np.array([0, -0.085, 1.345]) + ball(1200, 0.03)[0]
    parts = {"頭": (head, np.where(head[:, 2:] > 1.50, HAIR, SKIN)), "下巴": (chin, SKIN), "脖子": (tube(3000, 0.055, 1.20, 1.36, (0, 0.015)), SKIN), "領子": (tube(3000, 0.068, 1.20, 1.32, (0, 0.015)), WHITE),
             "身體": (ball(14000, 0.2, (0, 0, 1.03), (1.0, 0.6, 1.0))[0], DARK)}
    pts, where, at = [], {}, 0
    for k, (x, c) in parts.items():
        pts.append(splats(x, c))
        where[k] = slice(at, at + len(x))
        at += len(x)
    return np.concatenate(pts), where


def work(d, pts, head, k=1.0, turn=None):
    """假的工作資料夾。k：重建的單位是公尺的幾倍；turn：重建的世界歪成什麼樣子。回傳資料夾和身高。"""
    R = np.eye(3) if turn is None else np.asarray(turn, float)
    p = pts.copy()
    xyz = np.stack([p["x"], p["y"], p["z"]], 1).astype(float) @ R / k                        # 擺正是 R @ x，所以歪的是 Rᵀ 那邊
    p["x"], p["y"], p["z"] = xyz.T
    for i in range(3):
        p[f"scale_{i}"] -= np.log(k)
    out = d / "out"
    out.mkdir(parents=True, exist_ok=True)
    crop.write_ply(out / "subject.ply", ["ply", "format binary_little_endian 1.0", f"element vertex {len(p)}", *(f"property float {n}" for n in p.dtype.names), "end_header"], p)
    lo, hi = crop.extent(xyz, R)
    (out / "subject.json").write_text(json.dumps({"rotation": R.tolist(), "size": (hi - lo).tolist()}), encoding="utf-8")
    if head:
        h = {**head, **{key: (np.asarray(head[key], float) @ R / k).tolist() for key in ("臉", "中心", "脖子")}, "前": (np.asarray(head["前"], float) @ R).tolist(), "上": (np.asarray(head["上"], float) @ R).tolist(), "方框": head["方框"] / k, "半徑": head["半徑"] / k}
        (d / "head.json").write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")
    return d, float((hi - lo)[2] * k)


HEAD = {"臉": [0, -0.06, 1.45], "方框": 0.19, "前": [0.0, -1.0, 0.0], "幾張": 9, "根據": "臉", "上": [0, 0, 1], "中心": [0, -0.0125, 1.4785], "半徑": 0.2375, "脖子": [0, -0.06, 1.3075]}


@unittest.skipUnless(np is not None, "沒有 numpy 或 scipy")
class Live(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.quick = mock.patch.multiple(V, LOOK=14, LAMPS=16)                       # 檢查檔案的測試不用算那麼多方向
        if "file" in self._testMethodName or "comes" in self._testMethodName or "again" in self._testMethodName or "without" in self._testMethodName:
            self.quick.start()
            self.addCleanup(self.quick.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def job(self, pts, head=HEAD, **kw):
        return work(self.d / "work", pts, head, **kw)

    # ── 主記憶體 ──

    def test_fewer_directions_run_together_when_memory_is_short(self):
        small, wide = np.array([60, 40, 120]), np.array([420, 260, 460])            # 站直的小人；手張開或場景比較大的人
        one = 12 * float(np.linalg.norm(wide)) ** 3 / 2 ** 30                         # 一個方向要幾 GB
        with mock.patch.object(V.locate, "spare_memory_gb", return_value=12.0):
            self.assertEqual(V._hands(small), 8)
            self.assertLessEqual(V._hands(wide) * one, 0.6 * 12)
            self.assertGreaterEqual(V._hands(wide), 1)
        with mock.patch.object(V.locate, "spare_memory_gb", return_value=0.2):
            self.assertEqual(V._hands(wide), 1)                                        # 再少也要能算完
        with mock.patch.object(V.locate, "spare_memory_gb", return_value=None):
            self.assertEqual(V._hands(small), 4)

    # ── 表面 ──

    def test_normals_point_out_of_the_body(self):
        x, out = ball(12000, 0.12)
        got = V.surface(V.upright(splats(x, SKIN), {"rotation": np.eye(3), "size": [0.24, 0.24, 0.24]}, 0.24), [])
        self.assertGreater(np.einsum("ij,ij->i", got["法線"], out).mean(), 0.97)
        self.assertGreater(np.percentile(np.einsum("ij,ij->i", got["法線"], out), 2), 0.9)

    def test_a_big_soft_point_counts_everywhere_it_covers(self):
        x, out = ball(700, 0.12)                                                    # 點很少但每顆很大：平滑的臉頰就是這樣
        got = V.surface(V.upright(splats(x, SKIN, size=0.012, flat=out), {"rotation": np.eye(3), "size": [0.24, 0.24, 0.24]}, 0.24), [])
        self.assertGreater(np.percentile(np.einsum("ij,ij->i", got["法線"], out), 5), 0.9)
        self.assertGreater(np.percentile(got["遮擋"], 5), 0.75)                       # 圓球沒有東西擋它，不能把自己算成擋住自己

    def test_corners_get_less_light_than_open_places(self):
        a, _ = ball(9000, 0.1)
        b, _ = ball(9000, 0.1, (0.19, 0, 0))                                        # 兩顆球幾乎碰在一起
        got = V.surface(V.upright(splats(np.concatenate([a, b]), SKIN), {"rotation": np.eye(3), "size": [0.39, 0.2, 0.2]}, 0.2), [])
        x = np.concatenate([a, b])
        between, open_ = np.linalg.norm(x - [0.095, 0, 0], axis=1) < 0.035, x[:, 0] < -0.05
        self.assertLess(got["遮擋"][between].mean(), 0.6 * got["遮擋"][open_].mean())

    def test_points_nobody_can_see_are_left_out(self):
        shell, _ = ball(16000, 0.12)
        core, _ = ball(500, 0.03)
        got = V.surface(V.upright(splats(np.concatenate([shell, core]), SKIN), {"rotation": np.eye(3), "size": [0.24] * 3}, 0.24), [])
        self.assertTrue(got["看得到"][:16000].all())
        self.assertFalse(got["看得到"][16000:].any())

    # ── 轉頭 ──

    def moved(self):
        pts, where = person()
        u = V.upright(pts, {"rotation": np.eye(3), "size": [0.4, 0.24, 0.75]}, 0.75)
        got = V.neck(u, V.stand(HEAD, u))
        return {**got, **{k: np.array(got[k]) + u["原點"] for k in ("下關節", "上關節")}}, where, np.stack([pts["x"], pts["y"], pts["z"]], 1)

    def test_the_head_moves_as_one_piece_and_the_clothes_stay(self):
        got, where, x = self.moved()
        w = got["跟著動"]
        self.assertGreater(w[where["頭"]][x[where["頭"]][:, 2] > 1.41].min(), 0.98)
        self.assertGreater(np.percentile(w[where["下巴"]][x[where["下巴"]][:, 2] > 1.335], 5), 0.95)        # 下巴不能跟臉分開
        self.assertLess(w[where["身體"]].max(), 0.02)
        self.assertLess(np.percentile(w[where["領子"]], 98), 0.05)                                          # 領子跟脖子一樣高也不能動

    def test_the_neck_follows_little_by_little_and_stops_at_the_collar(self):
        got, where, x = self.moved()
        w, z = got["跟著動"][where["脖子"]], x[where["脖子"]][:, 2]
        self.assertLess(w[z < 1.315].mean(), 0.05)
        self.assertGreater(w[z > 1.355].mean(), w[(z > 1.33) & (z < 1.34)].mean() + 0.1)

    def test_the_neck_joints_sit_inside_the_neck(self):
        got, _, _ = self.moved()
        low, high = got["下關節"], got["上關節"]
        for j in (low, high):
            self.assertLess(np.linalg.norm(j[:2] - [0, 0.0]), 0.035)
        self.assertLess(low[2], 1.32)
        self.assertGreater(high[2], 1.36)

    # ── 照片當時的光 ──

    def test_the_old_light_is_read_from_the_skin(self):
        x, n = ball(12000, 0.11, (0, 0, 1.45))
        lamp = np.array([-0.6, -0.6, 0.53])
        bright = 0.35 + 0.65 * np.clip(n @ lamp, 0, None)
        u = V.upright(splats(x, V.encode(np.array([0.72, 0.38, 0.29]) * bright[:, None])), {"rotation": np.eye(3), "size": [0.22] * 3}, 0.22)
        s = V.surface(u, [])
        got = V.old_light(u, V.stand(HEAD, u), s)
        self.assertGreater(np.corrcoef(got["亮度"], bright)[0, 1], 0.9)
        self.assertGreater(got["皮膚"].mean(), 0.7)
        self.assertGreater(got["解釋"], 0.7)

    def test_even_light_changes_nothing(self):
        x, _ = ball(9000, 0.11, (0, 0, 1.45))
        u = V.upright(splats(x, SKIN), {"rotation": np.eye(3), "size": [0.22] * 3}, 0.22)
        got = V.old_light(u, V.stand(HEAD, u), V.surface(u, []))
        np.testing.assert_allclose(got["亮度"], 1, atol=0.03)

    # ── 檔案 ──

    def test_the_file_holds_the_same_model(self):
        pts, _ = person()
        a = 0.7
        turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]) @ np.array([[1, 0, 0], [0, 0.8, -0.6], [0, 0.6, 0.8]])
        w, tall = self.job(pts, k=0.4, turn=turn)
        r = V.write(w, tall)
        o = w / "out" / "live"
        j = json.loads((o / "live.json").read_text(encoding="utf-8"))
        self.assertEqual(j["n"], sum(p["n"] for p in j["pieces"]))
        self.assertEqual(r["點"], j["n"])
        self.assertGreater(j["n"], 0.6 * len(pts))
        got = np.concatenate([np.frombuffer((o / p["f"]).read_bytes(), V.POINT) for p in j["pieces"]])
        self.assertEqual(V.POINT.itemsize, 24)
        xyz = np.array(j["lo"]) + got["p"] / 65535 * (np.array(j["hi"]) - np.array(j["lo"]))
        want = np.stack([pts["x"], pts["y"], pts["z"]], 1)
        lo, hi = crop.extent(want, np.eye(3))
        want = want - [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]]                                    # 站在原點上，腳底是 0，單位是公尺
        from scipy.spatial import cKDTree
        far, who = cKDTree(want).query(xyz)
        self.assertLess(far.max(), 0.0005)
        c = np.stack([got["c"] & 2047, got["c"] >> 11 & 2047, got["c"] >> 22], 1) / [2047, 2047, 1023] * (j["c"][1] - j["c"][0]) + j["c"][0]
        dc = np.stack([pts[f"f_dc_{i}"] for i in range(3)], 1) * SC.C0 + 0.5
        self.assertLess(np.abs(c - dc[who]).max(), 0.003)
        size = np.exp(j["s"][0] + got["s"] / 255 * (j["s"][1] - j["s"][0]))
        self.assertLess(np.abs(size / 0.004 - 1).max(), 0.05)
        self.assertGreater(got["w"][want[who][:, 2] > want[:, 2].max() - 0.15].min(), 250)                 # 頭
        self.assertEqual(got["w"][want[who][:, 2] < 0.3].max(), 0)

    def test_the_shape_comes_in_first_and_the_fine_points_later(self):
        x, _ = ball(20000, 0.3)
        small, _ = ball(3 * V.PIECE - 20000, 0.302)
        w, tall = self.job(np.concatenate([splats(small, SKIN, 0.0006, 0.5), splats(x, SKIN, 0.006)]), head=None)
        V.write(w, tall)
        o = w / "out" / "live"
        j = json.loads((o / "live.json").read_text(encoding="utf-8"))
        first = np.frombuffer((o / j["pieces"][0]["f"]).read_bytes(), V.POINT)
        size = np.exp(j["s"][0] + first["s"][:, 0] / 255 * (j["s"][1] - j["s"][0]))
        self.assertGreater((size > 0.003).sum(), 19000)
        self.assertTrue(all(p["n"] == V.PIECE for p in j["pieces"][:-1]))
        self.assertEqual(V.PIECE % 2048, 0)                                                                # 一塊剛好是貼圖的整數列

    def test_without_a_face_it_still_turns_but_the_head_does_not(self):
        pts, _ = person()
        w, tall = self.job(pts, head=None)
        V.write(w, tall)
        j = json.loads((w / "out" / "live" / "live.json").read_text(encoding="utf-8"))
        self.assertIsNone(j["pose"])
        got = np.concatenate([np.frombuffer((w / "out" / "live" / p["f"]).read_bytes(), V.POINT) for p in j["pieces"]])
        self.assertEqual(int(got["w"].max()), 0)

    def test_doing_it_again_leaves_nothing_of_the_old_one(self):
        pts, _ = person()
        w, tall = self.job(pts)
        o = w / "out" / "live"
        o.mkdir(parents=True)
        (o / "77.bin").write_bytes(b"old")
        V.write(w, tall)
        self.assertFalse((o / "77.bin").exists())
        self.assertFalse(list((w / "out").glob("live*tmp*")))


if __name__ == "__main__":
    unittest.main()
