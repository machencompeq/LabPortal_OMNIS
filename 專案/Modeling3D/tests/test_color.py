"""高斯潑濺的顏色（splat_color.py）：隨角度變的顏色怎麼算、Blender 疊出來會不會等於螢幕數值、人和背景怎麼疊。
全部用算的，不需要照片、顯卡或 Blender。真的開 Blender 的那一項在 test_scene.py（要設 OMNIS_BLENDER）。"""
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

try:
    import numpy as np
except ImportError:
    np = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if np is not None:
    import splat_color as S  # noqa: E402


def ball(n: int):
    """球面上平均撒 n 個方向。"""
    i = np.arange(n) + 0.5
    z, a = 1 - 2 * i / n, math.pi * (1 + math.sqrt(5)) * i
    r = np.sqrt(1 - z * z)
    return np.stack([r * np.cos(a), r * np.sin(a), z], 1)


def blender_shows(stored):
    """Blender 5.3 拿到 radiance:base 之後做的事：加回 0.5，再從螢幕數值換成線性光。輸出設成 Raw 時，這個數字原封不動寫進圖裡。"""
    c = 0.5 + 0.28209479177387814 * np.asarray(stored, float)
    return np.where(c <= 0.04045, c / 12.92, ((np.maximum(c, 0.04045) + 0.055) / 1.055) ** 2.4)


class Column:
    """假的 Blender 屬性：只有 foreach_get、foreach_set。"""

    def __init__(self, a):
        self.a, self.data = np.array(a, np.float32), self

    def __len__(self):
        return len(self.a)

    def foreach_get(self, key, buf):
        assert key == "vector" and len(buf) == self.a.size
        buf[:] = self.a.ravel()

    def foreach_set(self, key, buf):
        assert key == "vector" and len(buf) == self.a.size
        self.a = np.array(buf, np.float32).reshape(self.a.shape)


class Cloud:
    """假的 Blender 點雲：欄位名稱跟 Blender 5.3 匯入 .ply 之後的一樣。"""

    def __init__(self, n=40, terms=15, seed=0):
        g = np.random.default_rng(seed)
        self.attributes = {"position": Column(g.normal(0, 0.2, (n, 3))), "radiance:base": Column(g.normal(0, 0.8, (n, 4)))}
        for i in range(terms):
            self.attributes[f"radiance:sh_{i}"] = Column(g.normal(0, 0.15, (n, 3)))
        self.told = 0

    def update_tag(self):
        self.told += 1

    def now(self):
        return {k: v.a.copy() for k, v in self.attributes.items()}


def turned(deg, scale=1.0, move=(0, 0, 0)):
    c, s = math.cos(math.radians(deg)) * scale, math.sin(math.radians(deg)) * scale
    return np.array([[c, -s, 0, move[0]], [s, c, 0, move[1]], [0, 0, scale, move[2]], [0, 0, 0, 1]], float)


@unittest.skipIf(np is None, "沒有 numpy")
class Angles(unittest.TestCase):
    def test_the_fifteen_shapes_are_independent_and_evenly_weighted(self):
        B = S.basis(ball(20000))
        self.assertEqual(B.shape, (20000, 15))
        self.assertLess(np.abs(4 * math.pi * (B.T @ B) / len(B) - np.eye(15)).max(), 0.01)       # 常數抄錯一個這裡就不會是單位矩陣

    def test_signs_and_order_are_the_trainers(self):
        """正負號和順序照 3D 高斯潑濺原本的算法。對錯了模型轉到側面顏色會跑掉，正面卻看不出來。"""
        t = 1 / math.sqrt(3)
        got = S.basis(np.array([[t, t, t], [1, 0, 0], [0, 1, 0], [0, 0, 1]]))
        want = [-0.2821, 0.2821, -0.2821, 0.3642, -0.3642, 0.0, -0.3642, 0.0, -0.2271, 0.5563, -0.1759, -0.2873, -0.1759, 0.0, 0.2271]
        np.testing.assert_allclose(got[0], want, atol=1e-4)
        self.assertEqual([round(float(v), 3) for v in (got[1, 2], got[2, 0], got[3, 1], got[3, 5], got[3, 11])], [-0.489, -0.489, 0.489, 0.631, 0.746])

    def test_colour_changes_with_the_side_you_look_from(self):
        rest = np.zeros((2, 15, 3))
        rest[:, 1, 0] = 0.4                                           # 紅色隨上下變：從下往上看比較紅
        got = S.seen(np.zeros((2, 3)), rest, np.array([[0, 0, 1.0], [0, 0, -1.0]]))
        np.testing.assert_allclose(got, [[0.5 + 0.4 * 0.4886, 0.5, 0.5], [0.5 - 0.4 * 0.4886, 0.5, 0.5]], atol=1e-4)
        self.assertEqual(S.seen(np.full((1, 3), -9.0), rest[:1], np.array([[0, 0, 1.0]])).min(), 0)     # 比黑還黑就是黑


@unittest.skipIf(np is None, "沒有 numpy")
class Screen(unittest.TestCase):
    def test_blender_writes_exactly_the_screen_value(self):
        c = np.array([0.0, 0.002, 0.0031308, 0.01, 0.2, 0.5, 0.9, 1.0, 1.3])
        np.testing.assert_allclose(blender_shows(S.stored(c)), c, atol=1e-6)


@unittest.skipIf(np is None, "沒有 numpy")
class Paint(unittest.TestCase):
    def shown(self, cloud):
        return blender_shows(cloud.attributes["radiance:base"].a[:, :3])

    def test_every_point_gets_the_colour_this_camera_sees(self):
        cloud, eye = Cloud(), (0.3, -2.0, 0.4)
        before = cloud.now()
        S.Paint(cloud).aim(eye, np.eye(4))
        d = before["position"] - np.array(eye)
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        rest = np.stack([before[f"radiance:sh_{i}"] for i in range(15)], 1)
        np.testing.assert_allclose(self.shown(cloud), S.seen(before["radiance:base"][:, :3], rest, d), atol=2e-5)
        np.testing.assert_array_equal(cloud.attributes["radiance:base"].a[:, 3], before["radiance:base"][:, 3])          # 透明度不動
        self.assertEqual(max(np.abs(cloud.attributes[f"radiance:sh_{i}"].a).max() for i in range(15)), 0)                # 角度的部分已經算進去了，留著會算兩次
        self.assertEqual(cloud.told, 1)                                                                                  # 沒通知 Blender，算出來還是舊的顏色

    def test_moving_the_person_and_the_camera_together_changes_nothing(self):
        plain, moved, eye = Cloud(), Cloud(), np.array([0.3, -2.0, 0.4, 1.0])
        S.Paint(plain).aim(eye[:3], np.eye(4))
        M = turned(70, scale=1.8, move=(1, -2, 0.5))
        S.Paint(moved).aim((M @ eye)[:3], M)
        np.testing.assert_allclose(self.shown(moved), self.shown(plain), atol=2e-5)

    def test_a_turning_person_is_seen_from_the_other_side(self):
        """轉盤是人在轉、相機不動：每一張都要照人現在的方向重算，不能留著上一張的顏色。"""
        a, b, eye = Cloud(), Cloud(), np.array([0.0, -2.0, 0.0])
        one = S.Paint(a)
        one.aim(eye, np.eye(4))
        first = self.shown(a)
        one.aim(eye, turned(90))
        S.Paint(b).aim((np.linalg.inv(turned(90)) @ [*eye, 1])[:3], np.eye(4))
        np.testing.assert_allclose(self.shown(a), self.shown(b), atol=2e-5)
        self.assertGreater(np.abs(self.shown(a) - first).max(), 0.05)

    def test_restore_puts_the_model_back_to_the_last_digit(self):
        cloud = Cloud()
        before, p = cloud.now(), S.Paint(cloud)
        p.aim((0, -2, 0), np.eye(4))
        p.aim((2, 0, 0), np.eye(4))
        p.restore()
        for k, v in cloud.now().items():
            np.testing.assert_array_equal(v, before[k], k)

    def test_a_model_without_angle_colours_works_too(self):
        cloud = Cloud(terms=0)
        before = cloud.now()["radiance:base"]
        S.Paint(cloud).aim((0, -2, 0), np.eye(4))
        np.testing.assert_allclose(self.shown(cloud), np.maximum(0.5 + 0.28209479 * before[:, :3], 0), atol=2e-5)

    def test_knows_which_models_it_can_do(self):
        self.assertTrue(S.is_splat(SimpleNamespace(type="POINTCLOUD", data=Cloud())))
        self.assertFalse(S.is_splat(SimpleNamespace(type="MESH", data=SimpleNamespace(attributes={}))))                   # 網格的人、替身：照平常的算法
        self.assertFalse(S.is_splat(SimpleNamespace(type="POINTCLOUD", data=SimpleNamespace(attributes={"position": 1}))))


@unittest.skipIf(np is None, "沒有 numpy")
class Over(unittest.TestCase):
    def test_person_goes_on_top_of_the_backdrop_by_screen_values(self):
        front = np.array([[[0.2, 0.4, 0.6, 0.5], [0.9, 0.9, 0.9, 0.0], [0.1, 0.2, 0.3, 1.0]]], np.float32)
        back = np.full((1, 3, 4), 0.8, np.float32)
        got = S.over(front, back)
        np.testing.assert_allclose(got, [[[0.5, 0.6, 0.7, 1], [0.8, 0.8, 0.8, 1], [0.1, 0.2, 0.3, 1]]], atol=1e-6)


if __name__ == "__main__":
    unittest.main()
