"""從照片上的特徵點反推相機：每張照片的相機位置、朝向、焦距，還有那批特徵點在空間裡的位置。只做數學，不碰影像模型。

    python camera_fit.py --base <base_marks.json> --points <放每張照片特徵點的資料夾> --out <輸出資料夾>

base_marks.json：{"marks": [[x, y, z], …]}，底模上那批特徵點的位置。
每張照片一個 json：{"photo": 檔名, "width": w, "height": h, "face": [[x, y, (z)], …], "f0": 焦距（像素，可以不給）, "vis": [true, …]（可以不給）}。
face 只取前兩欄（像素），點數和順序要跟 marks 一樣。
寫出 cameras.json（每張照片的相機）、points3d.json（解出來的點）、fit.json（每張的誤差、每個點被幾台相機看到）。
結束碼：0 是每張都對得上；1 是有照片的中位數誤差超過 2 px（結果照樣寫出來）；2 是讀不到檔案或解不出來。

座標慣例（整個專案統一）：
    相機跟 COLMAP、OpenCV 一樣：x_cam = R @ X_world + t；相機的 x 往右、y 往下、z 往前；
    像素 u = fx * x / z + cx、v = fy * y / z + cy；影像原點在左上角。
    世界：公尺、Z 朝上、人面向 -Y（Blender 的正面）。
一台相機是一個 dict：{"w", "h", "fx", "fy", "cx", "cy", "R": 3×3, "t": [3]}，另外可以帶「中位數_px」「九成五_px」「點數」「焦距來源」。

焦距的限制：臉很淺，「鏡頭比較長、站比較遠」跟「鏡頭比較短、站比較近」拍出來幾乎一樣，所以單靠一張臉的特徵點，焦距常常解不準。
只有兩張照片、兩台相機又都對著臉拍的時候，數學上本來就分不出焦距；三張以上、角度拉得開（左右各 30 度以上，或有一張從上面拍）才分得出來。
解不準時「焦距來源」會寫「估計（不可靠）」。知道焦距（例如從照片的拍攝資訊換算）就用 f0 給，比猜的準。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import lil_matrix

FOV_WIDE, FOV_TELE, SCAN = 100.0, 8.0, 16     # 不知道焦距時，對角視角從 8 度掃到 100 度，試這麼多個
ALT = 1.25                # 判斷焦距可不可靠：把焦距改長、改短這麼多倍，姿態重新調到最好，再看差多少
SAME = 0.02               # 誤差差不到這個比例，就是這批點分不出焦距
FAINT_PX, FAINT_SHARE = 1.0, 0.0015           # 或者改了焦距之後，點在畫面上平均只移動不到這麼多（像素；或主體大小的這個比例）
FAINT_TIMES = 2.0         # 或者移動的量不到「現在還對不上的量」的這個倍數：點的位置本身不準時（拿通用的底模去對某個人的臉），焦距會被帶偏
KEEP = 0.9                # 算「還對不上的量」時，最大的一成不算（離群點）
                          # 門檻都是起始值，用算出來的假資料定的，還沒用真照片校過：
                          # 一張照片：把假的臉拉寬、拉長 2% 到 12% 當成「底模跟本人不一樣」，45 種情況裡被判成可靠的，焦距最多差 2.5%；被判成不可靠的，差 0.2% 到 44% 都有
                          # 兩到五張：10 種擺法、雜訊 0.3 到 2 px，348 台相機裡被判成可靠的，焦距最多差 1%；被判成不可靠的，最多差 12%
MIN_POINTS = 6
MAX_MEDIAN_PX = 2.0       # main()：任何一張的中位數誤差超過這個就回 1
CONVENTION = "相機：x_cam = R @ X_world + t，x 往右、y 往下、z 往前，u = fx*x/z + cx，影像原點在左上角。世界：公尺、Z 朝上、人面向 -Y。"
GIVEN, GUESS, SHAKY = "給定", "估計", "估計（不可靠）"
SEEN = "每點被幾台看到"       # fit.json 裡多存的一項


def project(X, cam) -> np.ndarray:
    """世界裡的點 (N,3) 投到這台相機的畫面上 (N,2)。在相機後面的點是 NaN。"""
    X = np.atleast_2d(np.asarray(X, float))
    c = X @ np.asarray(cam["R"], float).T + np.asarray(cam["t"], float)
    z = np.where(c[:, 2] > 1e-9, c[:, 2], np.nan)
    return np.stack([cam["fx"] * c[:, 0] / z + cam["cx"], cam["fy"] * c[:, 1] / z + cam["cy"]], 1)


def _skew(k) -> np.ndarray:
    return np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])


def rodrigues(r) -> np.ndarray:
    """旋轉向量（方向是轉軸、長度是弧度）變成 3×3 旋轉矩陣。"""
    r = np.asarray(r, float).reshape(3)
    th = float(np.linalg.norm(r))
    if th < 1e-12:
        return np.eye(3) + _skew(r)
    K = _skew(r / th)
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)


def to_rvec(R) -> np.ndarray:
    """3×3 旋轉矩陣變回旋轉向量。轉 180 度左右也算得對。"""
    R = np.asarray(R, float)
    v = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    s, c = float(np.linalg.norm(v)) / 2, (float(np.trace(R)) - 1) / 2
    th = math.atan2(s, c)
    if s > 1e-6:
        return v * (th / (2 * s))
    if c > 0:                                    # 幾乎沒轉
        return v / 2
    A = ((R + R.T) / 2 - c * np.eye(3)) / (1 - c)                 # 接近 180 度（站在人正後方的相機就是）：sin 快要是 0，改從對稱的部分取轉軸
    i = int(np.argmax(np.diag(A)))
    k = A[:, i] / math.sqrt(A[i, i])
    return (-k if k @ v < 0 else k) * th


def align(P, Q) -> tuple[float, np.ndarray, np.ndarray]:
    """找縮放 s、旋轉 R、位移 t，讓 s * R @ P + t 最接近 Q（Umeyama 的做法）。P、Q 都是 (N,3)，一對一。"""
    P, Q = np.asarray(P, float), np.asarray(Q, float)
    if P.shape != Q.shape or P.ndim != 2 or P.shape[1] != 3 or len(P) < 3:
        raise ValueError("align 要兩批一對一的點，各至少 3 個")
    pm, qm = P.mean(0), Q.mean(0)
    A, B = P - pm, Q - qm
    U, S, Vt = np.linalg.svd(B.T @ A / len(P))
    d = np.ones(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:  # 不能翻成鏡像
        d[2] = -1
    R = U @ np.diag(d) @ Vt
    var = float((A ** 2).sum() / len(P))
    if var < 1e-18:
        raise ValueError("align 的點全部擠在同一個位置")
    s = float((S * d).sum() / var)
    return s, R, qm - s * R @ pm


def _residual(p, X, x, c, f=None) -> np.ndarray:
    """重投影誤差（像素）。p 是旋轉向量、位移，f 沒給時最後一格是焦距的自然對數。"""
    cam = X @ rodrigues(p[:3]).T + p[3:6]
    z = np.where(np.abs(cam[:, 2]) < 1e-9, 1e-9, cam[:, 2])
    return ((math.exp(p[6]) if f is None else f) * cam[:, :2] / z[:, None] + c - x).ravel()


def _lsq(fun, p0, scale: float, **kw):
    """抗離群點的最小平方：誤差超過 scale 像素的點，影響力只照距離算、不照平方算。"""
    return least_squares(fun, p0, loss="soft_l1", f_scale=scale, x_scale="jac", method="trf", **kw)


def _level(r, scale: float) -> float:
    """一批誤差的大小（像素）。算法跟 _lsq 一樣抗離群點；沒有離群點時就是均方根。"""
    z = (np.asarray(r, float) / scale) ** 2
    return math.sqrt(max(0.0, float(np.mean(2 * (np.sqrt(1 + z) - 1))))) * scale


def _weak_pose(X, x, c):
    """姿態的初值：當成很遠的相機（弱透視），直接用線性的方法解。回傳 R、點的中心、中心在畫面上離主點多遠、一公尺是幾個像素。"""
    Xm, xm = X.mean(0), x.mean(0)
    M = np.linalg.lstsq(X - Xm, x - xm, rcond=None)[0].T          # 2×3：x - xm ≈ M @ (X - Xm)
    U, S, Vt = np.linalg.svd(M, full_matrices=False)
    if S.mean() < 1e-12 or not np.isfinite(S).all():
        raise ValueError("特徵點擠在一起或排成一條線，解不出相機")
    r = U @ Vt                                                    # 最接近的兩列互相垂直的單位向量
    return np.stack([r[0], r[1], np.cross(r[0], r[1])]), Xm, xm - c, float(S.mean())


def _rescale(p, Xm, ratio: float) -> np.ndarray:
    """焦距換成原本的 ratio 倍時，相機跟著退後（或靠近）同樣的倍數，主體在畫面上的大小和位置不變。當成下一次求解的起點。"""
    R = rodrigues(p[:3])
    T = R @ Xm + p[3:6]
    T[2] *= ratio
    return np.concatenate([p[:3], T - R @ Xm])


def _scan(X, x, c, diag: float, scale: float):
    """不知道焦距：從長鏡頭掃到廣角，每個候選焦距各解一次姿態。長鏡頭時弱透視的初值最準，所以從那頭開始，一個接一個往下走。"""
    half = diag / 2
    fs = np.geomspace(half / math.tan(math.radians(FOV_TELE / 2)), half / math.tan(math.radians(FOV_WIDE / 2)), SCAN)
    R, Xm, off, s = _weak_pose(X, x, c)
    p = np.concatenate([to_rvec(R), np.array([off[0] / s, off[1] / s, fs[0] / s]) - R @ Xm])
    tried = []
    for i, f in enumerate(fs):
        if i:
            p = _rescale(p, Xm, f / fs[i - 1])
        sol = _lsq(lambda q, f=f: _residual(q, X, x, c, f), p, scale, max_nfev=40)
        p = sol.x
        tried.append((sol.cost, float(f), p.copy()))
    return min(tried, key=lambda r: r[0])


def _faint(r, x) -> float:
    """改了焦距之後，點在畫面上平均移動不到這麼多像素，就當成沒動。r 是現在的誤差（像素），x 是照片上的點。
    三個門檻取最大的：固定的像素數、主體在畫面上大小的一個比例、現在還對不上的量的倍數。
    最後一個是保守的：點的位置本身不準（例如拿通用的底模去對某個人的臉）時，焦距會被帶偏，而且從誤差的大小看不出偏了多少。"""
    small = np.sort(np.abs(r))[:max(1, int(len(r) * KEEP))]
    off = float(np.sqrt(np.mean(small ** 2)))                     # 現在還對不上的量，最大的一成不算
    size = float(np.linalg.norm(np.percentile(x, 98, axis=0) - np.percentile(x, 2, axis=0)))
    return max(FAINT_PX, FAINT_SHARE * size, FAINT_TIMES * off)


def _trust(X, x, c, f: float, p, scale: float) -> bool:
    """點的位置已經知道時，這批點分不分得出這台相機的焦距。把焦距改長、改短 ALT 倍，姿態各自重新調到最好，
    誤差幾乎一樣（差不到 SAME），或畫面上的點幾乎沒動（不到 _faint 算的門檻），就是分不出來。"""
    here = _residual(p, X, x, c, f)
    e0, faint, Xm = _level(here, scale), _faint(here, x), X.mean(0)
    for g in (f * ALT, f / ALT):
        sol = _lsq(lambda q, g=g: _residual(q, X, x, c, g), _rescale(p, Xm, g / f), scale, max_nfev=60)
        there = _residual(sol.x, X, x, c, g)
        moved = float(np.sqrt(np.mean(np.sum((there - here).reshape(-1, 2) ** 2, axis=1))))
        if _level(there, scale) <= e0 * (1 + SAME) or moved < faint:
            return False
    return True


def _scale_px(w, h) -> float:
    """幾個像素以上算離群：照片越大，特徵點的誤差也跟著大。"""
    return max(1.0, math.hypot(w, h) / 2000)


def _pack(w, h, f: float, R, t) -> dict:
    return {"w": int(w), "h": int(h), "fx": float(f), "fy": float(f), "cx": w / 2, "cy": h / 2, "R": np.asarray(R, float), "t": np.asarray(t, float)}


def _errors(X, x, cam) -> tuple[float, float]:
    e = np.linalg.norm(project(X, cam) - x, axis=1)
    e = e[np.isfinite(e)]
    if not len(e):
        return float("inf"), float("inf")
    return round(float(np.median(e)), 4), round(float(np.percentile(e, 95)), 4)


def _plain(cam: dict) -> dict:
    """相機裡的矩陣換成一般的 list，方便存成 JSON。"""
    return {k: (np.asarray(v, float).tolist() if k in ("R", "t") else v) for k, v in cam.items()}


def _seen(X, x, vis) -> np.ndarray:
    ok = np.isfinite(x).all(1) & np.isfinite(X).all(1)
    if vis is None:
        return ok
    vis = np.asarray(vis, bool)
    if vis.shape != ok.shape:
        raise ValueError(f"vis 有 {vis.size} 個，特徵點有 {len(ok)} 個，數量要一樣")
    return ok & vis


def _in_pixels(x, who: str = "") -> None:
    """照片上的位置要用像素。偵測工具常常給 0 到 1 的比例，忘了乘上照片的寬和高就會全部擠在一個像素裡，這裡先擋下來。"""
    if np.ptp(x, axis=0).max() < 2.0:
        raise ValueError(f"{who}特徵點全部擠在不到 2 個像素的範圍裡。照片上的位置要用像素；偵測工具給的如果是 0 到 1 的比例，要先乘上照片的寬和高")


def _prior(n: int, f0, f_weight: float):
    """相信給定焦距的程度，換成一條額外的誤差：焦距差到 e 倍（自然對數差 1），等於每個點都多 f_weight 像素的誤差。"""
    return None if f0 is None or not f_weight or math.isinf(f_weight) else (math.log(f0), math.sqrt(2 * n) * f_weight)


def _solve(X, x, w, h, start: tuple[float, np.ndarray] | None, f0, f_weight: float, label: bool = True) -> tuple[dict, np.ndarray]:
    """解一台相機。start 是（焦距, 姿態）的起點，沒有就自己掃。回傳相機和姿態參數。label=False 時不判斷焦距可不可靠（省時間）。"""
    c, scale, n = np.array([w / 2, h / 2]), _scale_px(w, h), len(X)
    use_f0 = f0 is not None and f_weight > 0
    fixed = use_f0 and math.isinf(f_weight)
    if start is None:
        if use_f0:                                                # 有給焦距：從它開始，不用掃
            R, Xm, off, s = _weak_pose(X, x, c)
            f, p = float(f0), np.concatenate([to_rvec(R), np.array([off[0] / s, off[1] / s, f0 / s]) - R @ Xm])
            p = _lsq(lambda q: _residual(q, X, x, c, f), p, scale, max_nfev=60).x
        else:
            _, f, p = _scan(X, x, c, math.hypot(w, h), scale)
    else:
        f, p = start
    if fixed:
        f = float(f0)
        p = _lsq(lambda q: _residual(q, X, x, c, f), p, scale).x
    else:
        pri = _prior(n, f0, f_weight) if use_f0 else None

        def fun(q):
            r = _residual(q, X, x, c)
            return r if pri is None else np.append(r, pri[1] * (q[6] - pri[0]))
        sol = _lsq(fun, np.append(p, math.log(f)), scale)
        p, f = sol.x[:6], math.exp(sol.x[6])
    cam = _pack(w, h, f, rodrigues(p[:3]), p[3:6])
    cam["中位數_px"], cam["九成五_px"] = _errors(X, x, cam)
    cam["點數"] = int(n)
    if label:
        cam["焦距來源"] = GIVEN if use_f0 else (GUESS if _trust(X, x, c, f, p, scale) else SHAKY)
    return cam, p


def pnp(X, x, w, h, f0=None, f_weight: float = 0.0, vis=None) -> dict:
    """已知一批點在空間裡的位置 X (N,3) 和它們在照片上的位置 x (N,2)，解這台相機的朝向、位置和焦距（fx = fy，主點固定在影像中心）。

    f0：事先知道的焦距（像素）。f_weight：相信它的程度。0 是完全不管（照樣自己估）；
        大於 0 時焦距會被拉向 f0：焦距差到 e 倍，等於每個點都多 f_weight 像素的誤差；無限大（math.inf）是直接用 f0、不改。
    vis：(N,) 這張照片看得到哪些點；不給就是全部。x 裡的 NaN 也當成看不到。
    回傳相機 dict，帶「中位數_px」「九成五_px」「點數」「焦距來源」：
        給定：用了 f0（f_weight > 0，不管拉得多用力）；估計：自己估的，這批點分得出焦距；估計（不可靠）：自己估的，但這批點其實分不出來。
    """
    X, x = np.asarray(X, float), np.asarray(x, float)
    if X.ndim != 2 or X.shape[1] != 3 or x.ndim != 2 or x.shape[1] < 2 or len(X) != len(x):
        raise ValueError("pnp 要 (N,3) 的點和 (N,2) 的照片位置，數量一樣")
    x = x[:, :2]
    ok = _seen(X, x, vis)
    if ok.sum() < MIN_POINTS:
        raise ValueError(f"這張照片只有 {int(ok.sum())} 個點可以用，至少要 {MIN_POINTS} 個")
    _in_pixels(x[ok])
    return _plain(_solve(X[ok], x[ok], w, h, None, f0, f_weight)[0])


def triangulate(cams: list[dict], xs: list[np.ndarray], vis: list[np.ndarray] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """多張照片上的同一批點，算出它們在空間裡的位置。

    cams、xs 一對一：xs[j] 是第 j 張照片上的 (N,2)。回傳位置 (N,3) 和每個點被幾台相機看到 (N,)。
    只被一台看到（或都沒看到）的點，位置是 NaN。先用線性的方法解，再把重投影誤差（像素）調到最小。
    """
    n = len(xs[0])
    if len(cams) != len(xs) or any(len(x) != n for x in xs):
        raise ValueError("triangulate 要每台相機一份照片上的點，每份的點數一樣")
    see = np.stack([np.isfinite(np.asarray(x, float)[:, :2]).all(1) & (np.ones(n, bool) if vis is None else np.asarray(vis[j], bool)) for j, x in enumerate(xs)])
    count = see.sum(0)
    A = np.zeros((n, 2 * len(cams), 4))
    for j, (cam, x) in enumerate(zip(cams, xs)):
        R, t, x = np.asarray(cam["R"], float), np.asarray(cam["t"], float), np.nan_to_num(np.asarray(x, float)[:, :2])
        P = np.hstack([R, t[:, None]])
        un, vn = (x[:, 0] - cam["cx"]) / cam["fx"], (x[:, 1] - cam["cy"]) / cam["fy"]
        A[:, 2 * j] = (un[:, None] * P[2] - P[0]) * see[j][:, None]
        A[:, 2 * j + 1] = (vn[:, None] * P[2] - P[1]) * see[j][:, None]
    v = np.linalg.svd(A)[2][:, -1]
    X = v[:, :3] / np.where(np.abs(v[:, 3:]) < 1e-12, np.nan, v[:, 3:])
    good = (count >= 2) & np.isfinite(X).all(1)
    for _ in range(3):                                            # 線性解量的不是像素，再用像素誤差修幾次
        H, g = np.zeros((n, 3, 3)), np.zeros((n, 3))
        for j, (cam, x) in enumerate(zip(cams, xs)):
            R, t = np.asarray(cam["R"], float), np.asarray(cam["t"], float)
            c = np.nan_to_num(X) @ R.T + t
            z = np.where(np.abs(c[:, 2]) < 1e-9, 1e-9, c[:, 2])
            r = np.stack([cam["fx"] * c[:, 0] / z + cam["cx"], cam["fy"] * c[:, 1] / z + cam["cy"]], 1) - np.nan_to_num(np.asarray(x, float)[:, :2])
            Ju = (cam["fx"] / z)[:, None] * (R[0] - (c[:, 0] / z)[:, None] * R[2])
            Jv = (cam["fy"] / z)[:, None] * (R[1] - (c[:, 1] / z)[:, None] * R[2])
            m = (see[j] & good)[:, None]
            H += m[:, :, None] * (Ju[:, :, None] * Ju[:, None, :] + Jv[:, :, None] * Jv[:, None, :])
            g += m * (Ju * r[:, :1] + Jv * r[:, 1:])
        H += np.eye(3) * (1e-9 * np.trace(H, axis1=1, axis2=2)[:, None, None] + 1e-30)
        X = np.where(good[:, None], np.nan_to_num(X) - np.linalg.solve(H, g[:, :, None])[:, :, 0], X)
    X[~good] = np.nan
    return X, count


def _move(cam: dict, s: float, Rg: np.ndarray, tg: np.ndarray) -> None:
    """世界整個做了相似變換（X' = s * Rg @ X + tg）之後，相機跟著換算，拍出來的畫面不變。"""
    cam["R"] = cam["R"] @ Rg.T
    cam["t"] = s * cam["t"] - cam["R"] @ tg


def _together(cams: list[dict], pts: np.ndarray, ok: np.ndarray, xs, sees, fixed, priors, scale: float) -> None:
    """相機和點一起調，讓全部照片的重投影誤差最小（攝影測量說的光束法平差）。只調被兩台以上看到的點；直接改 cams 和 pts。"""
    J, idx = len(cams), np.flatnonzero(ok)
    at = np.full(len(pts), -1)
    at[idx] = np.arange(len(idx))
    obs = [np.flatnonzero(sees[j] & ok) for j in range(J)]
    col = {j: 6 * J + k for k, j in enumerate(j for j in range(J) if not fixed[j])}     # 焦距可以調的相機，焦距放在第幾格
    first = 6 * J + len(col)
    pri = [j for j in col if priors[j] is not None]
    p0 = np.concatenate([np.concatenate([to_rvec(c["R"]), c["t"]]) for c in cams] + [np.log([cams[j]["fx"] for j in col])] + [pts[idx].ravel()])
    rows = 2 * sum(len(o) for o in obs)
    S = lil_matrix((rows + len(pri), len(p0)), dtype=np.int8)     # 哪條誤差跟哪個參數有關，求導數時才不用一格一格試
    r = 0
    for j, o in enumerate(obs):
        both = np.arange(r, r + 2 * len(o))
        S[both, 6 * j:6 * j + 6] = 1
        if j in col:
            S[both, col[j]] = 1
        for k in range(3):
            S[both, np.repeat(first + 3 * at[o] + k, 2)] = 1
        r += 2 * len(o)
    for k, j in enumerate(pri):
        S[rows + k, col[j]] = 1
    centre = [np.array([c["cx"], c["cy"]]) for c in cams]

    def fun(p):
        X, out = p[first:].reshape(-1, 3), []
        for j, o in enumerate(obs):
            cam = X[at[o]] @ rodrigues(p[6 * j:6 * j + 3]).T + p[6 * j + 3:6 * j + 6]
            z = np.where(np.abs(cam[:, 2]) < 1e-9, 1e-9, cam[:, 2])
            f = math.exp(p[col[j]]) if j in col else cams[j]["fx"]
            out.append((f * cam[:, :2] / z[:, None] + centre[j] - xs[j][o]).ravel())
        out.append(np.array([priors[j][1] * (p[col[j]] - priors[j][0]) for j in pri]))
        return np.concatenate(out)

    p = least_squares(fun, p0, jac_sparsity=S, loss="soft_l1", f_scale=scale, x_scale="jac", method="trf", max_nfev=200).x
    for j, cam in enumerate(cams):
        cam["R"], cam["t"] = rodrigues(p[6 * j:6 * j + 3]), p[6 * j + 3:6 * j + 6].copy()
        if j in col:
            cam["fx"] = cam["fy"] = math.exp(p[col[j]])
    pts[idx] = p[first:].reshape(-1, 3)


def _slack(cams: list[dict], pts: np.ndarray, ok: np.ndarray, xs, sees, free: list[int], priors, scale: float) -> dict[int, float]:
    """多張照片一起解的時候，每台焦距還沒定的相機分不分得出焦距：把它的焦距改 ALT 倍，其他全部（每台相機的姿態、別台的焦距、每個點的位置）
    重新調到最好之後，它畫面上的點平均還要移動幾個像素。0 是完全分不出來（兩台相機都對著同一個點看就是這樣），越大越分得出來。
    用現在這組解附近的線性近似算，不重新求解：先扣掉每個點自己挪一下就能吸收的部分，剩下的再讓相機去吸收。
    free 是焦距可以調的相機編號，回傳 {相機編號: 像素}。"""
    J = len(cams)
    col = {j: 6 * J + k for k, j in enumerate(free)}              # 每台相機六格姿態，後面接可以調的焦距
    width = 6 * J + len(free)
    As, Bs, who, seen = [], [], [], {}
    for j, cam in enumerate(cams):
        o = np.flatnonzero(ok & sees[j])
        R, t, f = cam["R"], cam["t"], cam["fx"]
        c = pts[o] @ R.T + t
        z = np.where(np.abs(c[:, 2]) < 1e-9, 1e-9, c[:, 2])
        uv = f * c[:, :2] / z[:, None]                            # 點離主點多遠（像素）；也是焦距的對數每變 1，點在畫面上移動多少
        D = np.zeros((len(o), 2, 3))                              # 點在相機前面移動一公尺，畫面上移動幾個像素
        D[:, 0, 0] = D[:, 1, 1] = f / z
        D[:, :, 2] = -uv / z[:, None]
        v = c - t
        S = np.zeros((len(o), 3, 3))                              # 相機轉一點點，點在相機前面怎麼移動
        S[:, 0, 1], S[:, 0, 2], S[:, 1, 2] = v[:, 2], -v[:, 1], v[:, 0]
        S -= np.swapaxes(S, 1, 2)
        B = np.zeros((len(o), 2, width))
        B[:, :, 6 * j:6 * j + 3], B[:, :, 6 * j + 3:6 * j + 6] = D @ S, D
        if j in col:
            B[:, :, col[j]] = uv
        w = (1 + ((uv + [cam["cx"], cam["cy"]] - xs[j][o]) / scale) ** 2) ** -0.25      # 離群點的份量照 _lsq 的算法打折
        As.append((D @ R) * w[:, :, None])
        Bs.append(B * w[:, :, None])
        who.append(o)
        seen[j] = len(o)
    A, B, who = np.concatenate(As), np.concatenate(Bs), np.concatenate(who)
    order = np.argsort(who, kind="stable")                        # 同一個點在各張照片上的那幾列排在一起
    A, B = A[order], B[order]
    _, start, count = np.unique(who[order], return_index=True, return_counts=True)
    rows = []
    for s in np.unique(count):                                    # 被同樣多台看到的點一起算
        take = (start[count == s][:, None] + np.arange(s)).ravel()
        Q = np.linalg.qr(A[take].reshape(-1, 2 * s, 3), mode="complete")[0]
        rows.append((np.swapaxes(Q[:, :, 3:], 1, 2) @ B[take].reshape(-1, 2 * s, width)).reshape(-1, width))      # 點自己吸收不掉的部分
    for j in free:
        if priors[j] is not None:                                 # 有給焦距而且只是「拉向它」的相機：那股拉力也算一列
            rows.append(np.zeros((1, width)))
            rows[-1][0, col[j]] = priors[j][1]
    M, out = np.concatenate(rows), {}
    for j in free:
        rest = np.delete(M, col[j], axis=1)
        rest = rest / np.maximum(np.linalg.norm(rest, axis=0), 1e-300)
        left = M[:, col[j]] - rest @ np.linalg.lstsq(rest, M[:, col[j]], rcond=1e-9)[0]
        out[j] = math.log(ALT) * float(np.linalg.norm(left)) / math.sqrt(max(1, seen[j]))
    return out


def fit(base: np.ndarray, views: dict[str, dict], rounds: int = 6, f_weight: float = 0.0, refine: bool = True) -> dict:
    """一批照片上的特徵點 → 每張照片的相機，和這批點在空間裡的位置。

    base：底模上那批特徵點的位置 (N,3)。views：{照片檔名: {"xy": (N,2), "w", "h", "vis": (N,) 可省略, "f0": 可省略}}。
    f_weight：相信各張照片給的 f0 的程度，意思跟 pnp 的一樣。
    兩張以上：輪流做「用目前的點解每台相機」和「用全部相機把點重新算一次」，每一輪結束把點用相似變換對回底模
        （不然尺度和朝向會慢慢漂走），相機跟著換算；所以解出來的世界座標一直是底模的座標。最後（refine）相機和點再一起調一次。
        只被一台相機看到的點留在底模原本的位置，result["seen"] 看得出是哪些。
        焦距沒給的相機，最後會檢查這批照片分不分得出它的焦距（只有兩張、或角度太接近時分不出來），分不出來就標「估計（不可靠）」。
    只有一張：深度沒有資訊，不改；只把每個點沿著跟影像平面平行的方向移到照片上的位置。
    回傳 {"cameras": {檔名: 相機}, "points": (N,3), "seen": (N,) 每個點被幾台相機看到, "report": {...}}。
    之後拿這些點去拉底模（warp.py）時，只用真的有解出位置的點：多張是 seen >= 2，單張是 seen >= 1。
    其他的點還在底模原本的位置，一起丟進去會把那一帶釘在底模的形狀。
    """
    base = np.asarray(base, float)
    if base.ndim != 2 or base.shape[1] != 3:
        raise ValueError("底模的特徵點要是 (N,3) 的陣列")
    names = list(views)
    if not names:
        raise ValueError("一張照片都沒有")
    xs = []
    for n in names:
        try:
            x = np.asarray(views[n]["xy"], float)
        except (TypeError, ValueError):
            x = np.zeros(0)
        if x.ndim != 2 or x.shape[1] < 2:
            raise ValueError(f"「{n}」的特徵點要是 (N,2) 的陣列，一列一個點")
        if len(x) != len(base):
            raise ValueError(f"「{n}」的特徵點有 {len(x)} 個，底模上標了 {len(base)} 個，數量要一樣")
        xs.append(x[:, :2])
    sees = []
    for n, x in zip(names, xs):
        try:
            sees.append(_seen(base, x, views[n].get("vis")))
        except ValueError as e:
            raise ValueError(f"「{n}」：{e}") from None
        if sees[-1].sum() < MIN_POINTS:
            raise ValueError(f"「{n}」只有 {int(sees[-1].sum())} 個點可以用，至少要 {MIN_POINTS} 個")
        _in_pixels(x[sees[-1]], f"「{n}」的")
    size = [(views[n]["w"], views[n]["h"]) for n in names]
    f0s = [views[n].get("f0") for n in names]
    if len(names) == 1:
        return _single(base, names[0], xs[0], sees[0], size[0], f0s[0], f_weight)

    given = [f0s[j] is not None and f_weight > 0 for j in range(len(names))]

    def resect(j, pts, use, start):
        try:
            return _solve(pts[use], xs[j][use], *size[j], start, f0s[j], f_weight, label=False)[0]
        except ValueError as e:
            raise ValueError(f"「{names[j]}」：{e}") from None

    pts = base.copy()
    cams = [resect(j, pts, sees[j], None) for j in range(len(names))]                  # 第一輪：用底模的點解每台相機
    ok, done, last, rounds = np.zeros(len(base), bool), 0, None, max(1, int(rounds))
    for done in range(1, rounds + 1):
        tri, count = triangulate(cams, xs, sees)
        ok = (count >= 2) & np.isfinite(tri).all(1)
        if ok.sum() < MIN_POINTS:
            raise ValueError("被兩張以上照片同時看到的點太少，算不出位置。確認每張照片的特徵點順序一樣")
        pts = base.copy()
        s, Rg, tg = align(tri[ok], base[ok])                      # 對回底模的座標
        pts[ok] = s * tri[ok] @ Rg.T + tg
        for cam in cams:
            _move(cam, s, Rg, tg)
        now = float(np.sqrt(np.mean(np.concatenate([np.sum((project(pts[ok & sees[j]], cams[j]) - xs[j][ok & sees[j]]) ** 2, axis=1) for j in range(len(names))]))))
        if last is not None and abs(last - now) < 1e-4 * max(now, 1e-3):
            break                                                 # 沒有再變好，不用再輪
        last = now
        if done == rounds:
            break
        for j in range(len(names)):
            use = ok & sees[j] if (ok & sees[j]).sum() >= MIN_POINTS else sees[j]
            cams[j] = resect(j, pts, use, (cams[j]["fx"], np.concatenate([to_rvec(cams[j]["R"]), cams[j]["t"]])))
    fixed = [given[j] and math.isinf(f_weight) for j in range(len(names))]
    priors = [_prior(int((ok & sees[j]).sum()), f0s[j], f_weight) for j in range(len(names))]
    scale = max(_scale_px(*z) for z in size)
    if refine:
        _together(cams, pts, ok, xs, sees, fixed, priors, scale)
        s, Rg, tg = align(pts[ok], base[ok])
        pts[ok] = s * pts[ok] @ Rg.T + tg
        for cam in cams:
            _move(cam, s, Rg, tg)
    slack = _slack(cams, pts, ok, xs, sees, [j for j in range(len(names)) if not fixed[j]], priors, scale)
    out, rep = {}, {}
    for j, n in enumerate(names):
        use = ok & sees[j] if (ok & sees[j]).sum() >= MIN_POINTS else sees[j]
        cam = _pack(*size[j], cams[j]["fx"], cams[j]["R"], cams[j]["t"])
        cam["中位數_px"], cam["九成五_px"] = _errors(pts[use], xs[j][use], cam)
        cam["點數"] = int(use.sum())
        if given[j]:
            cam["焦距來源"] = GIVEN
        else:                                                     # 兩種都要過：點固定時這台分得出焦距，點和別台相機都可以動時也分得出
            p, c = np.concatenate([to_rvec(cam["R"]), cam["t"]]), np.array([cam["cx"], cam["cy"]])
            firm = slack[j] >= _faint(_residual(p, pts[use], xs[j][use], c, cam["fx"]), xs[j][use])
            cam["焦距來源"] = GUESS if firm and _trust(pts[use], xs[j][use], c, cam["fx"], p, _scale_px(*size[j])) else SHAKY
        out[n] = _plain(cam)
        rep[n] = {"中位數_px": cam["中位數_px"], "九成五_px": cam["九成五_px"], "焦距_px": round(cam["fx"], 2), "焦距來源": cam["焦距來源"]}
    return {"cameras": out, "points": pts, "seen": np.sum(sees, axis=0).astype(int),
            "report": {"照片": rep, "輪數": int(done), "單張照片": False, "一起精修": bool(refine), "看到兩台以上的點": int(ok.sum())}}


def _single(base, name, x, see, size, f0, f_weight) -> dict:
    """只有一張照片：相機用底模的點解；每個看得到的點保持原本離相機的深度，只在跟影像平面平行的方向上移到照片上的位置。"""
    try:
        cam, _ = _solve(base[see], x[see], *size, None, f0, f_weight)
    except ValueError as e:
        raise ValueError(f"「{name}」：{e}") from None
    c = base @ cam["R"].T + cam["t"]
    can = see & (c[:, 2] > 1e-9)
    c[can, :2] = (x[can] - [cam["cx"], cam["cy"]]) / [cam["fx"], cam["fy"]] * c[can, 2:3]
    pts = base.copy()                                             # 看不到的點完全不動
    pts[can] = (c[can] - cam["t"]) @ cam["R"]
    before = cam["中位數_px"]
    cam["中位數_px"], cam["九成五_px"] = _errors(pts[can], x[can], cam)
    rep = {"中位數_px": cam["中位數_px"], "九成五_px": cam["九成五_px"], "焦距_px": round(cam["fx"], 2), "焦距來源": cam["焦距來源"], "底模誤差_px": before}
    return {"cameras": {name: _plain(cam)}, "points": pts, "seen": can.astype(int),
            "report": {"照片": {name: rep}, "輪數": 1, "單張照片": True, "一起精修": False, "看到兩台以上的點": 0}}


def _dumps(data, pad: str = "") -> str:
    """轉成 JSON 的文字：字典一層一層縮排，一串數字留在同一行，打開來比較好讀。"""
    if isinstance(data, dict) and data:
        return "{\n" + ",\n".join(f"{pad} {json.dumps(str(k), ensure_ascii=False)}: {_dumps(v, pad + ' ')}" for k, v in data.items()) + f"\n{pad}}}"
    if isinstance(data, list) and data and isinstance(data[0], (list, dict)):
        return "[\n" + ",\n".join(f"{pad} {_dumps(v, pad + ' ')}" for v in data) + f"\n{pad}]"
    return json.dumps(data, ensure_ascii=False)


def save(path, result: dict) -> None:
    """存成 cameras.json（每張照片的相機）、points3d.json（解出來的點）、fit.json（每張的誤差，最後一項是每個點被幾台相機看到）。path 是資料夾。"""
    out = Path(path)
    out.mkdir(parents=True, exist_ok=True)
    dump = lambda name, data: (out / name).write_text(_dumps(data) + "\n", encoding="utf-8", newline="\n")      # noqa: E731
    dump("cameras.json", {"慣例": CONVENTION, "照片": {n: _plain(c) for n, c in result["cameras"].items()}})
    dump("points3d.json", [[round(float(v), 7) for v in p] for p in np.asarray(result["points"], float)])
    report = dict(result.get("report", {}))
    if result.get("seen") is not None:
        report[SEEN] = [int(v) for v in result["seen"]]
    dump("fit.json", report)


def load(path) -> dict:
    """讀回 save 存的東西：{"cameras": {檔名: 相機}, "points": (N,3), "report": {...}}，有存的話還有 "seen": (N,)。"""
    d = Path(path)
    read = lambda name: json.loads((d / name).read_text(encoding="utf-8"))      # noqa: E731
    out = {"cameras": read("cameras.json")["照片"], "points": np.array(read("points3d.json"), float),
           "report": read("fit.json") if (d / "fit.json").exists() else {}}
    if SEEN in out["report"]:
        out["seen"] = np.array(out["report"].pop(SEEN), int)
    return out


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="從照片上的特徵點反推每張照片的相機和特徵點的位置")
    ap.add_argument("--base", required=True, help="底模上那批特徵點的位置：{\"marks\": [[x, y, z], …]}")
    ap.add_argument("--points", required=True, help="資料夾：每張照片一個 json，裡面有 photo、width、height、face")
    ap.add_argument("--out", required=True, help="輸出資料夾")
    ap.add_argument("--rounds", type=int, default=6, help="最多輪幾次")
    ap.add_argument("--f-weight", type=float, default=0.0, help="相信照片 json 裡 f0 的程度。0 是不管，inf 是直接用")
    a = ap.parse_args(argv)
    try:
        base = np.array(json.loads(Path(a.base).read_text(encoding="utf-8"))["marks"], float)
        views = {}
        for f in sorted(Path(a.points).glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            views[d.get("photo") or f.stem] = {"xy": d["face"], "w": d["width"], "h": d["height"], "vis": d.get("vis"), "f0": d.get("f0")}
        if not views:
            print("資料夾裡沒有照片的特徵點（*.json）")
            return 2
        result = fit(base, views, rounds=a.rounds, f_weight=a.f_weight)
    except (OSError, KeyError, ValueError, IndexError, TypeError, AttributeError) as e:
        print(f"解不出來：{e}")
        return 2
    save(a.out, result)
    bad = 0
    for n, r in result["report"]["照片"].items():
        over = r["中位數_px"] > MAX_MEDIAN_PX
        bad += over
        print(f"{'✗' if over else '✓'} {n}：中位數 {r['中位數_px']} px、九成五 {r['九成五_px']} px、焦距 {r['焦距_px']} px，焦距來源：{r['焦距來源']}")
    if result["report"]["單張照片"]:
        before = next(iter(result["report"]["照片"].values()))["底模誤差_px"]
        print(f"只有一張照片：深度沒有資訊，每個點只在畫面的方向上移動。移動之前，底模的點跟照片差 {before} px（中位數）")
    if any(r["焦距來源"] == SHAKY for r in result["report"]["照片"].values()):
        print("標「估計（不可靠）」的照片：這批特徵點分不出鏡頭的長短。照片的拍攝資訊裡有焦距的話，換算成像素填進那張的 f0，再加 --f-weight inf；"
              "或補拍到三張以上、角度拉開")
    if bad:
        print(f"{bad} 張的中位數誤差超過 {MAX_MEDIAN_PX} px。先看那幾張的特徵點有沒有抓錯")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
