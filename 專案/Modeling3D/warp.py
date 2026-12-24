"""把底模（標準人體網格）拉到解出來的特徵點位置：薄板樣條。只做數學，不碰影像模型。

薄板樣條的意思：幾百個特徵點各自指定「從哪裡搬到哪裡」，中間的頂點跟著平順地變形，像一片有彈性的薄板，彎得越少越好。
三維的核函數是 U(r) = r，外加一個仿射項（平移、旋轉、縮放、斜切不算彎曲）。

座標慣例（整個專案統一）：世界是公尺、Z 朝上、人面向 -Y（Blender 的正面）。
特徵點的位置由 camera_fit.py 解出來；特徵點在底模上的位置用「哪個三角形、重心座標多少」定義時，用 marks_on_mesh 換算。

接在 camera_fit.fit 後面的用法（base 是底模上的特徵點，got 是 fit 的結果）：
    keep = got["seen"] >= 2                      # 只用真的解出位置的點（只有一張照片時是 >= 1）
    new = warp(vertices, base[keep], got["points"][keep], near=0.03, far=0.12)      # 離特徵點 12 公分以外的頂點不動
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist

MAX_MARKS = 2000                 # 特徵點超過這麼多就不解（要解一個 N×N 的方程組），請先抽樣
BATCH = 20000                    # 一次最多算這麼多個頂點
BATCH_BYTES = 64 * 1024 * 1024   # 一批用掉的暫存記憶體上限；特徵點多的時候一批會自動變小


def _points(a, what: str) -> np.ndarray:
    a = np.asarray(a, float)
    if a.ndim != 2 or a.shape[1] != 3:
        raise ValueError(f"{what}要是 (N,3) 的陣列")
    if not np.isfinite(a).all():
        raise ValueError(f"{what}裡有 NaN 或無限大。沒解出來的特徵點要先拿掉")
    return a


def tps_fit(src, dst, smooth: float = 0.0) -> dict:
    """解出把 src 的每個點搬到 dst 的薄板樣條。src、dst 都是 (N,3)，一對一。

    smooth = 0：每個特徵點剛好搬到指定的位置。
    smooth > 0：不強迫剛好到位，換來比較平順的變形（特徵點有雜訊時用）。數值跟這批點的大小無關，1e-4 幾乎等於剛好到位，1 已經很鬆。
    """
    src, dst = _points(src, "特徵點原本的位置"), _points(dst, "特徵點要去的位置")
    n = len(src)
    if len(dst) != n:
        raise ValueError("特徵點原本的位置和要去的位置數量不一樣")
    if n < 4:
        raise ValueError("至少要 4 個不在同一個平面上的特徵點")
    if n > MAX_MARKS:
        raise ValueError(f"特徵點有 {n} 個，超過 {MAX_MARKS} 個。先抽樣再解")
    if smooth < 0:
        raise ValueError("smooth 不能是負的")
    mid = src.mean(0)
    size = float(np.sqrt(((src - mid) ** 2).sum(1).mean()))
    if size < 1e-12:
        raise ValueError("特徵點全部擠在同一個位置")
    s = (src - mid) / size                       # 先搬到原點、縮到大小 1 再解，數字比較穩
    flat = np.linalg.svd(s, compute_uv=False)
    if flat[-1] < 1e-9 * flat[0]:
        raise ValueError("薄板樣條解不出來：特徵點全部在同一個平面上（或同一條線上）")
    if smooth == 0 and n > 1 and cKDTree(s).query(s, k=2)[0][:, 1].min() < 1e-12:
        raise ValueError("薄板樣條解不出來：特徵點有重複的。拿掉重複的，或給 smooth > 0")
    A = np.zeros((n + 4, n + 4))
    A[:n, :n] = -cdist(s, s)                     # 核函數取 -r：數學上跟 r 一樣，但這樣 smooth 加在對角線上才是「放鬆」
    A[:n, :n] += np.eye(n) * smooth
    A[:n, n] = A[n, :n] = 1
    A[:n, n + 1:] = s
    A[n + 1:, :n] = s.T
    b = np.zeros((n + 4, 3))
    b[:n] = dst
    try:
        sol = np.linalg.solve(A, b)
    except np.linalg.LinAlgError:
        raise ValueError("薄板樣條解不出來：特徵點有重複的，或全部在同一個平面上") from None
    if not np.isfinite(sol).all():
        raise ValueError("薄板樣條解不出來：特徵點有重複的，或全部在同一個平面上")
    return {"src": s, "mid": mid, "size": size, "w": sol[:n], "a": sol[n:], "smooth": float(smooth)}


def tps_apply(model: dict, pts, batch: int | None = None) -> np.ndarray:
    """用解好的薄板樣條搬一批點 (M,3)。分批算，頂點幾十萬個也不會吃爆記憶體。"""
    pts = _points(pts, "要搬的點")
    n = len(model["src"])
    step = batch or max(256, min(BATCH, BATCH_BYTES // (8 * n)))
    step = max(1, min(step, BATCH))
    out = np.empty((len(pts), 3))
    for i in range(0, len(pts), step):
        p = (pts[i:i + step] - model["mid"]) / model["size"]
        out[i:i + step] = -cdist(p, model["src"]) @ model["w"] + model["a"][0] + p @ model["a"][1:]
    return out


def falloff(vertices, marks, near: float, far: float) -> np.ndarray:
    """每個頂點受變形影響的程度（0 到 1），看它離最近的特徵點多遠：near 以內是 1，far 以外是 0，中間平順地遞減。
    用來讓脖子以下不被臉的變形帶歪。"""
    vertices, marks = _points(vertices, "頂點"), _points(marks, "特徵點")
    if not 0 <= near < far:
        raise ValueError("near 要小於 far，而且不能是負的")
    d = cKDTree(marks).query(vertices)[0]
    t = np.clip((far - d) / (far - near), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def warp(vertices, src_marks, dst_marks, smooth: float = 1e-4, near: float | None = None, far: float | None = None) -> np.ndarray:
    """把網格的頂點照特徵點的搬動變形。新頂點 = 舊頂點 + 影響程度 ×（薄板樣條算出來的位置 − 舊頂點）。

    far 沒給：每個頂點都完全照薄板樣條走。有給：離特徵點 far 以外的頂點完全不動，near（沒給就是 0）以內的完全照走。
    """
    vertices = _points(vertices, "頂點")
    model = tps_fit(src_marks, dst_marks, smooth)
    if far is None:
        return tps_apply(model, vertices)
    w = falloff(vertices, src_marks, 0.0 if near is None else near, far)
    out, move = vertices.copy(), w > 0
    if move.any():                               # 不受影響的頂點不用算，也保證一個位元都不變
        out[move] += w[move, None] * (tps_apply(model, vertices[move]) - vertices[move])
    return out


def marks_on_mesh(vertices, tri, bary) -> np.ndarray:
    """特徵點用「在哪個三角形、重心座標多少」定義時，從目前的頂點算出它們的位置。
    tri：(K,3) 三個頂點的編號；bary：(K,3) 三個頂點各佔多少（加起來是 1）。網格變形之後再算一次，特徵點會跟著走。"""
    vertices, tri, bary = np.asarray(vertices, float), np.asarray(tri, int), np.asarray(bary, float)
    if tri.ndim != 2 or tri.shape[1] != 3 or bary.shape != tri.shape:
        raise ValueError("tri 和 bary 都要是 (K,3)")
    if tri.size and (tri.min() < 0 or tri.max() >= len(vertices)):
        raise ValueError("tri 裡有不存在的頂點編號")
    return (vertices[tri] * bary[:, :, None]).sum(1)
