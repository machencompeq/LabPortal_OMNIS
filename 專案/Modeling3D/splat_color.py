"""高斯潑濺的顏色：讓 Blender 疊出來的跟訓練工具一樣。

訓練工具把每個點的顏色直接用螢幕上的數值一層一層疊；Blender 先把每個點換成線性光再疊。皮膚和頭髮都是很多半透明的點疊出來的，
疊法不同就整體偏亮、細紋變淡。2026-12-25 用同一個頭、同幾台相機比：Blender 平常的算法跟訓練工具只有 23.7 dB（平均亮 15 階），照這裡的做法是 34.8 dB。

做法：照現在這台相機，把每個點「會隨角度變的顏色」先算成一個固定的顏色，換成 Blender 解開之後剛好等於螢幕數值的數字，
隨角度變的部分關掉，輸出時不再轉換（view_transform 用 Raw）。相機或人一動就要重算一次（50 萬點不到 0.1 秒）。

這樣算出來的圖只能有人。背景和道具是燈真的照出來的，要另外算一張（Standard），再用 over() 疊起來。
這個檔不 import bpy：Blender 那一側把點雲資料、相機位置、物件的矩陣交進來就好，所以不開 Blender 也能測。
"""
from __future__ import annotations

import numpy as np

C0 = 0.28209479177387814                        # 沒有方向的那一項的常數：顏色 = 0.5 + C0 × f_dc
BASE, ANGLE = "radiance:base", "radiance:sh_"   # Blender 5.3 匯入 .ply 之後的欄位名稱


def basis(d: np.ndarray) -> np.ndarray:
    """每個方向（單位向量，從相機看向點）的 15 個角度函數。順序和正負號照 3D 高斯潑濺原本的算法。"""
    x, y, z = np.asarray(d).T
    xx, yy, zz = x * x, y * y, z * z
    return np.stack([
        -0.4886025119029199 * y, 0.4886025119029199 * z, -0.4886025119029199 * x,
        1.0925484305920792 * x * y, -1.0925484305920792 * y * z, 0.31539156525252005 * (2 * zz - xx - yy), -1.0925484305920792 * x * z, 0.5462742152960396 * (xx - yy),
        -0.5900435899266435 * y * (3 * xx - yy), 2.890611442640554 * x * y * z, -0.4570457994644658 * y * (4 * zz - xx - yy), 0.3731763325901154 * z * (2 * zz - 3 * xx - 3 * yy),
        -0.4570457994644658 * x * (4 * zz - xx - yy), 1.445305721320277 * z * (xx - yy), -0.5900435899266435 * x * (xx - 3 * yy)], 1)


def seen(dc: np.ndarray, rest: np.ndarray, d: np.ndarray) -> np.ndarray:
    """從 d 這個方向看過去，每個點在螢幕上的顏色。dc 是（點, 3），rest 是（點, 幾個角度函數, 3）。"""
    return np.maximum(0.5 + C0 * dc + np.einsum("nk,nkc->nc", basis(d)[:, :rest.shape[1]], rest), 0)


def stored(c: np.ndarray) -> np.ndarray:
    """要寫進 radiance:base 的數字。Blender 會把它換成線性光；先反過來換一次，最後寫進圖裡的就剛好是 c。"""
    c = np.asarray(c)
    return (np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.maximum(c, 0.0031308) ** (1 / 2.4) - 0.055) - 0.5) / C0


def over(front: np.ndarray, back: np.ndarray) -> np.ndarray:
    """人（帶透明度，顏色沒有先乘過）疊在背景上，直接用螢幕數值疊。兩張都是（高, 寬, 4）。"""
    a = front[..., 3:]
    out = np.ones_like(front)
    out[..., :3] = front[..., :3] * a + back[..., :3] * (1 - a)
    return out


def is_splat(o) -> bool:
    """這個 Blender 物件是不是高斯潑濺。網格的人、替身照平常的算法就好。"""
    return o.type == "POINTCLOUD" and BASE in o.data.attributes


def places(o) -> np.ndarray:
    """點雲物件每個點的位置（物件自己的座標）。"""
    return _get(o.data.attributes["position"], 3)


def _get(column, width: int) -> np.ndarray:
    a = np.empty(len(column.data) * width, np.float32)
    column.data.foreach_get("vector", a)
    return a.reshape(-1, width)


class Paint:
    """把一個高斯潑濺換成「照這台相機看到的顏色」。算圖前 aim()，全部算完 restore()，模型就跟原來一模一樣。"""

    def __init__(self, data):
        at = data.attributes
        self.data, self.xyz, self.base = data, _get(at["position"], 3), _get(at[BASE], 4)
        self.names = [n for n in (f"{ANGLE}{i}" for i in range(15)) if n in at]
        self.rest = np.stack([_get(at[n], 3) for n in self.names], 1) if self.names else np.zeros((len(self.xyz), 0, 3), np.float32)

    def _put(self, base: np.ndarray, rest: np.ndarray) -> None:
        at = self.data.attributes
        at[BASE].data.foreach_set("vector", np.ascontiguousarray(base, np.float32).ravel())
        for i, n in enumerate(self.names):
            at[n].data.foreach_set("vector", np.ascontiguousarray(rest[:, i], np.float32).ravel())
        self.data.update_tag()

    def aim(self, eye, world) -> None:
        """eye 是相機的位置，world 是人這個物件的 4×4 矩陣（可以移動、轉、等比例縮放）。"""
        local = np.linalg.inv(np.array([list(r) for r in world], float)) @ np.array([*eye[:3], 1.0])
        d = self.xyz - local[:3].astype(np.float32)
        d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
        base = self.base.copy()
        base[:, :3] = stored(seen(self.base[:, :3], self.rest, d))
        self._put(base, np.zeros_like(self.rest))

    def restore(self) -> None:
        self._put(self.base, self.rest)
