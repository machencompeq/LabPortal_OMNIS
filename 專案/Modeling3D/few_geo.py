"""補角度的幾何：照片裡的人在空間的哪裡、換一個角度看會看到什麼、哪些地方還沒有任何照片看過。只用 numpy。

座標跟照片的相機一樣：x 往畫面右邊、y 往下、z 往前，單位公尺。
「有深度的圖」（View）是這裡的主角：一張圖、它的相機、每個像素多遠、每個像素可信幾成。照片本身是第一張，之後每補一個角度就多一張。
"""
from __future__ import annotations

import math

import numpy as np


class Cam:
    """沒有鏡頭變形的相機。R 是世界轉到相機的旋轉，eye 是相機的位置，f、cx、cy 的單位是像素。"""

    def __init__(self, R, eye, f, w, h, cx=None, cy=None):
        self.R, self.eye, self.f = np.asarray(R, float), np.asarray(eye, float), float(f)
        self.w, self.h = int(w), int(h)
        self.cx, self.cy = w / 2 if cx is None else float(cx), h / 2 if cy is None else float(cy)

    def see(self, p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """空間的點落在畫面的哪裡：（橫, 直, 多遠）。在相機後面的點，距離是負的。"""
        q = (p - self.eye) @ self.R.T
        z = np.where(np.abs(q[..., 2]) < 1e-9, 1e-9, q[..., 2])
        return self.f * q[..., 0] / z + self.cx, self.f * q[..., 1] / z + self.cy, q[..., 2]

    def rays(self) -> np.ndarray:
        """每個像素中心往哪裡看（相機座標，往前那一格是 1）。"""
        u, v = np.meshgrid((np.arange(self.w) + .5 - self.cx) / self.f, (np.arange(self.h) + .5 - self.cy) / self.f)
        return np.stack([u, v, np.ones_like(u)], -1)

    def lift(self, depth: np.ndarray) -> np.ndarray:
        """每個像素照它的深度放回空間。"""
        return (self.rays() * depth[..., None]) @ self.R + self.eye

    def scaled(self, k: float) -> "Cam":
        """同一台相機，畫面大小變成 k 倍。"""
        return Cam(self.R, self.eye, self.f * k, round(self.w * k), round(self.h * k), self.cx * k, self.cy * k)

    def pinhole(self) -> dict:
        """colmap_io.write_text 要的相機格式。"""
        return {"model": "PINHOLE", "w": self.w, "h": self.h, "fx": self.f, "fy": self.f, "cx": self.cx, "cy": self.cy}

    def pose(self) -> dict:
        """colmap_io.write_text 要的位置格式（四元數 w x y z，和平移）。"""
        return {"q": quaternion(self.R), "t": tuple(float(v) for v in -self.R @ self.eye)}


def quaternion(R: np.ndarray) -> tuple:
    """旋轉矩陣變成四元數（w x y z）。先算四個裡最大的那一個，轉 180 度也準。"""
    d = np.array([R[0, 0] + R[1, 1] + R[2, 2], R[0, 0] - R[1, 1] - R[2, 2], R[1, 1] - R[0, 0] - R[2, 2], R[2, 2] - R[0, 0] - R[1, 1]])
    k = int(np.argmax(d))
    s = 2 * math.sqrt(1 + d[k])
    a, b, c = R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]
    x, y, z = R[0, 1] + R[1, 0], R[0, 2] + R[2, 0], R[1, 2] + R[2, 1]
    q = [(s / 4, a / s, b / s, c / s), (a / s, s / 4, x / s, y / s), (b / s, x / s, s / 4, z / s), (c / s, y / s, z / s, s / 4)][k]
    return tuple(float(v) for v in q)


def orbit(middle, dist: float, az: float, el: float, f: float, w: int, h: int, cx=None, cy=None) -> Cam:
    """繞著 middle 轉、一直看著它、不會歪頭的相機。

    az 是往畫面右邊繞幾度（人面對鏡頭時，看到的是人的左邊），0 就是照片那一邊；el 是往上抬幾度。
    """
    a, e = math.radians(az), math.radians(el)
    out = np.array([math.sin(a) * math.cos(e), -math.sin(e), -math.cos(a) * math.cos(e)])          # 從人往相機
    right = np.array([math.cos(a), 0.0, math.sin(a)])
    R = np.stack([right, np.cross(-out, right), -out])
    return Cam(R, np.asarray(middle, float) + out * dist, f, w, h, cx, cy)


def focal(p: np.ndarray, ok: np.ndarray) -> tuple[float, float, float]:
    """從「每個像素在空間的哪裡」反推相機：（焦距, 光軸橫, 光軸直），單位是 p 的格子。

    橫的位置 = 焦距 × x ÷ z + 光軸，直的也一樣，兩個一起做最小平方；離譜的點每一輪減一點份量，不會被帶偏。
    """
    v, u = np.nonzero(ok)
    q = p[v, u].astype(float)
    if len(q) > 200_000:
        pick = np.linspace(0, len(q) - 1, 200_000).astype(int)
        q, u, v = q[pick], u[pick], v[pick]
    a, b, one, no = q[:, 0] / q[:, 2], q[:, 1] / q[:, 2], np.ones(len(q)), np.zeros(len(q))
    A = np.concatenate([np.stack([a, one, no], 1), np.stack([b, no, one], 1)])
    y = np.concatenate([u + .5, v + .5])
    w = np.ones(len(y))
    for _ in range(10):
        s = np.linalg.lstsq(A * w[:, None], y * w, rcond=None)[0]
        e = np.abs(A @ s - y)
        w = 1 / (1 + (e / max(2.0, float(np.median(e)))) ** 2)
    return tuple(float(k) for k in s)


def pool(a: np.ndarray, r: int, how=np.maximum) -> np.ndarray:
    """每個像素換成周圍 r 格（方形）裡最大的；how 給 np.minimum 就是最小的。畫面外的不算。"""
    for axis in (0, 1):
        out = a.copy()
        x, y = np.moveaxis(a, axis, 0), np.moveaxis(out, axis, 0)
        for d in range(1, min(r, len(x) - 1) + 1):
            how(y[d:], x[:-d], out=y[d:])
            how(y[:-d], x[d:], out=y[:-d])
        a = out
    return a


def shrink(m: np.ndarray, r: int) -> np.ndarray:
    """範圍往內縮 r 格。"""
    return pool(m, r, np.minimum)


def blur(a: np.ndarray, s: float) -> np.ndarray:
    """高斯模糊，邊緣外面當成跟邊緣一樣。"""
    r = max(1, math.ceil(3 * s))
    k = np.exp(-.5 * (np.arange(-r, r + 1) / s) ** 2).astype(np.float32)
    k /= k.sum()
    for axis in (0, 1):
        x = np.pad(np.moveaxis(a.astype(np.float32), axis, 0), [(r, r)] + [(0, 0)] * (a.ndim - 1), mode="edge")
        a = np.moveaxis(sum(w * x[i:len(x) - 2 * r + i] for i, w in enumerate(k)), 0, axis)
    return a


def enlarge(a: np.ndarray, h: int, w: int) -> np.ndarray:
    """放大或縮小到 h×w，中間的值用旁邊兩格照距離平均（跟影像軟體的雙線性一樣，格子中心對齊）。"""
    for axis, n in ((0, h), (1, w)):
        x = np.moveaxis(a, axis, 0)
        at = np.clip((np.arange(n) + .5) * len(x) / n - .5, 0, len(x) - 1)
        i = np.minimum(at.astype(int), max(len(x) - 2, 0))
        t = (at - i).astype(np.float32).reshape((-1,) + (1,) * (x.ndim - 1))
        a = np.moveaxis(x[i] * (1 - t) + x[np.minimum(i + 1, len(x) - 1)] * t, 0, axis)
    return a


JUMP = 0.012          # 相鄰的像素前後差超過這麼多公尺，就當成兩個東西（例如手臂在身體前面），中間不連起來
AWAY = 0.05           # 表面跟新相機的方向夾角的餘弦低於這個值，就當成背對它
FACING = (0.22, 0.72)  # 表面有多正對鏡頭（1 是正對、0 是完全側面）：低於前面那個不能信，高於後面那個完全能信


class View:
    """一張有深度的圖。

    depth、ok 是 cam 那個大小；image（0 到 1）和 alpha（人的透明度）可以比較大，長寬比要一樣。
    trust 是每個像素可信幾成：正對鏡頭的地方高，斜的地方低，前後斷開的邊緣和 ok 以外是 0。rank 是整張圖的份量，照片 1，補出來的低一點。
    """

    def __init__(self, cam: Cam, depth: np.ndarray, ok: np.ndarray, image: np.ndarray, alpha: np.ndarray, name: str = "", rank: float = 1.0):
        self.cam, self.name, self.rank = cam, name, rank
        self.depth, self.image, self.alpha = depth.astype(np.float32), image.astype(np.float32), alpha.astype(np.float32)
        far, close = np.where(ok, self.depth, -1e9), np.where(ok, self.depth, 1e9)
        gap = pool(far, 1) - pool(close, 1, np.minimum)
        self.ok = ok & (gap < np.maximum(JUMP, 9 * self.depth / cam.f))
        on = self.ok.astype(np.float32)
        calm = np.where(self.ok, blur(self.depth * on, 1.5) / np.maximum(blur(on, 1.5), 1e-3), self.depth)       # 算表面方向用平滑過的深度，不然全是雜訊
        self.normal, self.facing = normals(cam.lift(calm), cam.eye)
        inside = blur(shrink(on, 2), 2)
        self.trust = np.clip((self.facing - FACING[0]) / (FACING[1] - FACING[0]), 0, 1).astype(np.float32) * inside * on * rank
        self.share = np.ones_like(self.trust)

    def less(self, much: np.ndarray) -> None:
        """每個像素再打一個折（0 到 1）：別張圖說那裡沒有東西、或太靠近被切掉的畫面邊緣。"""
        self.share, self.trust = self.share * much, self.trust * much

    def dots(self, k: int, eye=None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """每個像素切成 k×k 個點：（位置, 顏色, 可信幾成）。不能信的地方不生點。給 eye（新相機的位置）時，背對它的那一面也不生點：從背後看不到臉。"""
        h, w = self.cam.h * k, self.cam.w * k
        t = self.trust
        if eye is not None:
            to = np.asarray(eye, float) - self.cam.lift(self.depth)
            t = np.where((self.normal * to).sum(-1) > AWAY * np.linalg.norm(to, axis=-1), t, 0).astype(np.float32)
        t = enlarge(t, h, w)
        use = (t > .02) & (enlarge(self.ok.astype(np.float32), h, w) > .999)
        z = enlarge(self.depth, h, w)
        big = Cam(self.cam.R, self.cam.eye, self.cam.f * k, w, h, self.cam.cx * k, self.cam.cy * k)
        color = self.image if self.image.shape[:2] == (h, w) else enlarge(self.image, h, w)
        v, u = np.nonzero(use)
        q = np.stack([(u + .5 - big.cx) / big.f, (v + .5 - big.cy) / big.f, np.ones(len(u))], 1) * z[v, u, None]
        return (q @ big.R + big.eye).astype(np.float32), color[v, u], t[v, u]


def normals(p: np.ndarray, eye: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """從每個像素的位置算表面朝哪裡，和有多正對鏡頭（0 到 1）。"""
    dx, dy = np.zeros_like(p), np.zeros_like(p)
    dx[:, 1:-1], dy[1:-1] = p[:, 2:] - p[:, :-2], p[2:] - p[:-2]
    n = np.cross(dy, dx)
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-12)
    to = eye - p
    c = (n * to).sum(-1) / np.maximum(np.linalg.norm(to, axis=-1), 1e-9)
    return n * np.where(c < 0, -1.0, 1.0)[..., None], np.abs(c)


NEAR = 0.012          # 跟最前面那一層差不到這麼多公尺的都算同一層，照可信程度平均


def spacing(v: View, cam: Cam) -> int:
    """換到新的相機時，每個像素要切成幾格才不會有洞。"""
    dense = (cam.f / np.linalg.norm(cam.eye - _middle(v))) / (v.cam.f / np.linalg.norm(v.cam.eye - _middle(v)))
    return int(np.clip(math.ceil(1.5 * dense), 1, 4))


def draw(views: list[View], cam: Cam) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """看過的角度換到新的相機會看到什麼：（顏色, 深度, 可信幾成, 有沒有東西）。後面的會被前面的擋住。"""
    n = cam.w * cam.h
    nearest, seen = np.full(n, np.inf, np.float32), []
    for v in views:
        p, c, t = v.dots(spacing(v, cam), cam.eye)
        x, y, z = (k.astype(np.float32) for k in cam.see(p))                 # 先換成單精度再看在不在畫面裡：359.9999999 換了會變成 360
        on = (z > .05) & (x >= 0) & (x < cam.w) & (y >= 0) & (y < cam.h)
        x, y, z, c, t = x[on], y[on], z[on], c[on], t[on]
        at = y.astype(np.int64) * cam.w + x.astype(np.int64)
        np.minimum.at(nearest, at, z)
        seen.append((x, y, z, c, t, at))
    front = pool(nearest.reshape(cam.h, cam.w), 1, np.minimum).ravel()
    total, weight, sure = np.zeros((4, n)), np.zeros(n), np.zeros(n, np.float32)
    for x, y, z, c, t, at in seen:
        keep = z < front[at] + NEAR
        x, y, z, c, t = x[keep] - .5, y[keep] - .5, z[keep], c[keep], t[keep]
        x0, y0 = np.floor(x), np.floor(y)
        fx, fy, much = x - x0, y - y0, t ** 3
        for dx, dy, k in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
            u, w = (x0 + dx).astype(np.int64), (y0 + dy).astype(np.int64)
            o = (u >= 0) & (u < cam.w) & (w >= 0) & (w < cam.h) & (k > 1e-3)
            i, g = w[o] * cam.w + u[o], (k * much)[o]
            weight += np.bincount(i, g, n)
            for j in range(3):
                total[j] += np.bincount(i, c[o, j] * g, n)
            total[3] += np.bincount(i, z[o] * g, n)
            np.maximum.at(sure, i[k[o] > .2], t[o][k[o] > .2])
    has, size = weight > 1e-7, (cam.h, cam.w)
    total /= np.maximum(weight, 1e-9)
    return total[:3].T.reshape(*size, 3).astype(np.float32), total[3].reshape(size).astype(np.float32), (sure * has).reshape(size), has.reshape(size)


def _middle(v: View) -> np.ndarray:
    """這張圖拍到的東西大概在哪裡。"""
    z = float(np.median(v.depth[v.ok])) if v.ok.any() else 1.0
    return v.cam.eye + v.cam.R[2] * z


def empty(views: list[View], cam: Cam, middle, reach: float = 0.75, steps: int = 64) -> np.ndarray:
    """新的相機裡哪些像素一定是背景：整條視線上（人的前後 reach 公尺內）的每一點，都至少有一張看過的圖說「這裡沒有人」。

    畫面外面也算沒有人，除非人在那一邊被切掉（半身照的下緣）：那一邊外面是「不知道」。
    照四分之一的大小算，再往外讓一格，所以人的邊緣不會被誤判成背景。
    """
    k = 4 if min(cam.w, cam.h) >= 256 else 2
    small = Cam(cam.R, cam.eye, cam.f / k, -(-cam.w // k), -(-cam.h // k), cam.cx / k, cam.cy / k)
    way, far = small.rays() @ small.R, float((np.asarray(middle, float) - cam.eye) @ cam.R[2])
    body = [pool((v.alpha > .5), max(2, round(2.5 * v.alpha.shape[0] / v.cam.h * v.cam.f / np.linalg.norm(v.cam.eye - _middle(v)) * .004))) for v in views]
    cut = [(a[0].any(), a[-1].any(), a[:, 0].any(), a[:, -1].any()) for a in (v.alpha > .5 for v in views)]          # 人碰到畫面的上、下、左、右邊：那一邊外面還有沒拍到的身體
    maybe = np.zeros((small.h, small.w), bool)
    for z in np.linspace(far - reach, far + reach, steps):
        todo = ~maybe
        if not todo.any():
            break
        p, hit = way[todo] * z + cam.eye, np.ones(int(todo.sum()), bool)
        for v, a, (up, down, left, right) in zip(views, body, cut):
            x, y, q = v.cam.see(p)
            s = a.shape[0] / v.cam.h
            i, j = np.floor(y * s), np.floor(x * s)
            above, below, before, after = i < 0, i >= a.shape[0], j < 0, j >= a.shape[1]
            inside = ~(above | below | before | after)
            on = a[np.clip(i, 0, a.shape[0] - 1).astype(int), np.clip(j, 0, a.shape[1] - 1).astype(int)] & inside
            hit &= on | (above & up) | (below & down) | (before & left) | (after & right) | (q <= .05)
        maybe[todo] = hit
    return np.repeat(np.repeat(~pool(maybe, 1), k, 0), k, 1)[:cam.h, :cam.w]


MOST_TILT = 25.0      # 手機最多當成斜了這麼多度，再多就是量錯了


def tilt(p: np.ndarray, ok: np.ndarray) -> float:
    """照片是從上面往下拍幾度（往上拍是負的）。站直的人從頭到腳應該是鉛直的，量出來往前或往後倒，就是相機斜了。只有全身照才量得準。"""
    q = p[ok]
    lo, hi = np.percentile(q[:, 1], (1, 99))
    at, mid = np.linspace(lo, hi, 41), []
    for a, b in zip(at[:-1], at[1:]):                          # 一段一段取中間的深度，胸口、腳尖凸出去的那幾段不會帶偏
        s = q[(q[:, 1] >= a) & (q[:, 1] < b), 2]
        if len(s) > 10:
            mid.append(((a + b) / 2, float(np.median(s))))
    if len(mid) < 8:
        return 0.0
    y, z = np.array(mid).T
    w = np.ones(len(y))
    for _ in range(10):
        k = np.polyfit(y, z, 1, w=w)
        e = np.abs(np.polyval(k, y) - z)
        w = 1 / (1 + (e / max(.01, float(np.median(e)))) ** 2)
    return float(np.clip(math.degrees(math.atan(k[0])), -MOST_TILT, MOST_TILT))


def level(down: float) -> np.ndarray:
    """往下斜了 down 度的相機的旋轉。用它把照片放回空間，人就是站直的。"""
    a = math.radians(down)
    return np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])


def spread(a: np.ndarray, known: np.ndarray, rounds: int = 60) -> np.ndarray:
    """known 的地方照 a，其他地方從四周順順地接過來（像把一張膜繃在上面）。先在縮小的圖上算，再一層一層放大修。"""
    if not known.any():
        return np.zeros_like(a, np.float32)
    steps = [(np.where(known, a, 0).astype(np.float32), known.astype(np.float32))]
    while min(steps[-1][0].shape) > 8:
        x, k = steps[-1]
        pad = [(0, x.shape[0] % 2), (0, x.shape[1] % 2)]
        x, k = np.pad(x * k, pad), np.pad(k, pad)
        half = lambda m: (m[::2, ::2] + m[1::2, ::2] + m[::2, 1::2] + m[1::2, 1::2]) / 4          # noqa: E731
        n = half(k)
        steps.append((np.divide(half(x), n, out=np.zeros_like(n), where=n > 0), (n > 0).astype(np.float32)))
    out = None
    for x, k in reversed(steps):
        rest = float((x * k).sum() / max(float(k.sum()), 1)) if out is None else enlarge(out, *x.shape)
        out = np.where(k > 0, x, rest).astype(np.float32)
        for _ in range(rounds):
            y = np.pad(out, 1, mode="edge")
            out = np.where(k > 0, x, (y[1:-1, 2:] + y[1:-1, :-2] + y[2:, 1:-1] + y[:-2, 1:-1]) / 4)
    return out


BEND = 0.06           # 新的圖跟已知的深度最多照這麼多公尺去彎它，再多就是量錯了


def fit(new: np.ndarray, old: np.ndarray, both: np.ndarray, area: np.ndarray) -> tuple[np.ndarray, float]:
    """補出來的圖自己量的深度 new，接到已經知道的深度 old 上（both 是兩邊都有的地方）。回傳（接好的深度, 接之前中間差幾公尺）。

    先找整體的比例和遠近，剩下的差再順順地分到 area 的其他地方。both 的地方最後跟 old 一模一樣，所以同一塊衣服在每個角度都在同一個位置。
    """
    a, b = new[both].astype(float), old[both].astype(float)
    if len(a) < 50:
        return new, math.nan
    k, m, w = 1.0, float(np.median(b - a)), np.ones(len(a))
    w = 1 / (1 + ((a + m - b) / .05) ** 2)
    for _ in range(15):                                        # 離譜的點每一輪減一點份量
        s = w.sum()
        ma, mb = (w * a).sum() / s, (w * b).sum() / s
        k = float(np.clip((w * (a - ma) * (b - mb)).sum() / max((w * (a - ma) ** 2).sum(), 1e-9), .5, 2))
        m = mb - k * ma
        w = 1 / (1 + ((k * a + m - b) / .01) ** 2)
    flat = (k * new + m).astype(np.float32)
    off = np.where(both, np.clip(old - flat, -BEND, BEND), 0).astype(np.float32)
    out = np.where(area, flat + spread(off, both), flat)
    return np.where(both, old, out).astype(np.float32), float(np.median(np.abs(k * a + m - b)))


def carve(rough: list[View], sure: list[View], slack: float = 0.008) -> None:
    """粗的 3D 裡，照片說「那裡沒有東西」的點不要：在照片量到的表面前面的，和在人的輪廓外面的。直接改 rough 的 trust。"""
    for u in sure:
        s, k = u.alpha.shape[0] / u.cam.h, max(1, math.ceil(slack * u.cam.f / float(np.median(u.depth[u.ok])) * u.alpha.shape[0] / u.cam.h))
        air = ~pool(u.alpha > .5, k)
        for v in rough:
            i, j = np.nonzero(v.trust > 0)
            x, y, z = u.cam.see(v.cam.lift(v.depth)[i, j])
            on = (z > .05) & (x >= 0) & (x < u.cam.w) & (y >= 0) & (y < u.cam.h)
            a, b = y[on].astype(int), x[on].astype(int)
            bad = np.zeros(len(i), bool)
            bad[on] = air[(y[on] * s).astype(int), (x[on] * s).astype(int)] | (u.ok[a, b] & (z[on] < u.depth[a, b] - slack))
            keep = np.ones_like(v.trust)
            keep[i[bad], j[bad]] = 0
            v.less(keep)


def fade(v: View, wide: float) -> None:
    """人在畫面邊緣被切掉的那幾邊，越靠近邊緣份量越少，wide 公尺以內慢慢變成 0。不這樣做，近照的邊在身上會看到一條線。"""
    n, on, much = max(2, round(wide * v.cam.f / float(np.median(v.depth[v.ok])))), v.ok, np.ones((v.cam.h, v.cam.w), np.float32)
    ramp = lambda size: np.clip((np.arange(size) + .5) / n, 0, 1)          # noqa: E731
    y, x = ramp(v.cam.h), ramp(v.cam.w)
    for hit, k in ((on[0].any(), y[:, None]), (on[-1].any(), y[::-1, None]), (on[:, 0].any(), x[None]), (on[:, -1].any(), x[None, ::-1])):
        much = much * (k if hit else 1)
    v.less(much.astype(np.float32))


def turn(az: float) -> np.ndarray:
    """從 az 度拍的照片，它自己的座標轉到世界座標的旋轉（人在照片裡是站直的）。"""
    return orbit((0, 0, 0), 1, az, 0, 1, 2, 2).R.T


def moved(v: View, Q, t, s: float = 1.0, rank: float | None = None, name: str | None = None) -> View:
    """整張圖連同相機搬家：先放大 s 倍、轉 Q、再移 t。"""
    c, Q = v.cam, np.asarray(Q, float)
    cam = Cam(c.R @ Q.T, s * Q @ c.eye + np.asarray(t, float), c.f, c.w, c.h, c.cx, c.cy)
    return View(cam, v.depth * s, v.ok, v.image, v.alpha, name or v.name, v.rank if rank is None else rank)


def spots(v: View) -> np.ndarray:
    """這張圖拍到的每一點在空間的哪裡（一點一列）。"""
    return v.cam.lift(v.depth)[v.ok]


BANDS = 48            # 從頭到腳分成幾段來看輪廓


def edge(p: np.ndarray, k: int, y: tuple[float, float], far: bool) -> np.ndarray:
    """從上到下每一段，往 k 這個方向（0 橫、2 前後）最外面到哪裡。far 是要大的那一邊。沒有點的段是 nan。"""
    i, out = np.floor((p[:, 1] - y[0]) / (y[1] - y[0]) * BANDS).astype(int), np.full(BANDS, np.nan)
    order = np.argsort(i, kind="stable")
    cut = np.searchsorted(i[order], np.arange(BANDS + 1))
    for b in range(BANDS):
        if cut[b + 1] - cut[b] > 20:
            out[b] = np.percentile(p[order[cut[b]:cut[b + 1]], k], 98 if far else 2)
    return out


def middle(a: np.ndarray) -> float:
    """有值的那幾段的中間值。"""
    a = a[np.isfinite(a)]
    return float(np.median(a)) if len(a) else 0.0


def along(gap: np.ndarray, y: tuple[float, float], wide: float):
    """每一段的差距順過去（沒有值的段用旁邊的）。回傳一個函式：高度 → 差多少。"""
    at, ok = y[0] + (np.arange(BANDS) + .5) * (y[1] - y[0]) / BANDS, np.isfinite(gap)
    if not ok.any():
        return lambda h: np.zeros_like(h)
    k = np.exp(-.5 * ((at[:, None] - at[None]) / wide) ** 2)
    smooth = (k * np.interp(at, at[ok], gap[ok])[None]).sum(1) / k.sum(1)
    return lambda h: np.interp(h, at, smooth)


def slope(gap: np.ndarray, y: tuple[float, float]) -> float:
    """每一段的差距大致沿著高度斜多少（往下一公尺多差幾公尺），離譜的段不算。"""
    at, ok = y[0] + (np.arange(BANDS) + .5) * (y[1] - y[0]) / BANDS, np.isfinite(gap)
    if ok.sum() < 8:
        return 0.0
    x, g, w = at[ok], gap[ok], np.ones(int(ok.sum()))
    for _ in range(10):
        k = np.polyfit(x, g, 1, w=w)
        e = np.abs(np.polyval(k, x) - g)
        w = 1 / (1 + (e / max(.01, float(np.median(e)))) ** 2)
    return float(k[0])


def bent(v: View, f) -> View:
    """每個像素的深度照它在空間的高度加上 f(高度)，最多 15 公分。"""
    h = v.cam.lift(v.depth)[..., 1]
    return View(v.cam, v.depth + np.clip(f(h), -.15, .15).astype(np.float32), v.ok, v.image, v.alpha, v.name, v.rank)


SOLE = 0.045          # 鞋底往上這麼高以內，深度照「踩在地上」修
FOOT = 0.10           # 離地這麼高以內算腳
STICK = 0.008         # 腳突出側面圖的輪廓這麼多公尺以內，不算錯


def _deeper(v: View, more: np.ndarray) -> View:
    """每個像素往後推 more 公尺，其他都不變。"""
    n = View(v.cam, v.depth + more.astype(np.float32), v.ok, v.image, v.alpha, v.name, v.rank)
    n.less(v.share)
    return n


def plant(v: View, ground: float, sides: list[View]) -> View:
    """腳踩在地上（ground：地面多高，往下是正的），鞋尖不突出側面圖（sides）的輪廓。只動腳。

    量深度的模型把鞋子的下緣量成一面直直的牆，近了五公分：從正面看不出來，轉到側面鞋尖就翹在半空中，鞋底前端也不見了。
    每一欄最低的那一格，視線打到地面的地方才是鞋底。
    """
    c, on = v.cam, v.ok
    m = float(np.median(v.depth[on])) / c.f                               # 一個像素幾公尺
    u = np.flatnonzero(on.any(0))
    r = c.h - 1 - on[::-1, u].argmax(0)
    z = v.depth[np.maximum(r - max(1, round(.004 / m)), 0), u]            # 邊緣那兩三格量不準，往上一點點看
    down = (np.stack([(u + .5 - c.cx) / c.f, (r + 1 - c.cy) / c.f, np.ones(len(u))], 1) @ c.R)[:, 1]
    good = (down > .1) & (np.abs(c.eye[1] + z * down - ground) < SOLE)    # 褲管的下緣離地面遠，那幾欄不是鞋底
    if not good.any():
        return v
    gap = np.clip((ground - c.eye[1]) / np.maximum(down, .1) - z, -BEND, BEND)
    k = np.exp(-.5 * ((np.arange(c.w)[:, None] - u[good][None]) * m / .01) ** 2)
    n = k.sum(1)
    much = (k * gap[good][None]).sum(1) / np.maximum(n, 1e-6) * np.clip(n, 0, 1)
    low = np.full(c.w, c.h - 1.0)
    low[u] = r
    high = np.clip((low[None] - np.arange(c.h)[:, None]) * m / SOLE, 0, 1)
    v = _deeper(v, much[None] * (1 - high * high * (3 - 2 * high)))
    return _within(v, sides, v.ok & (ground - c.lift(v.depth)[..., 1] < FOOT))


def _within(v: View, sides: list[View], on: np.ndarray, most: float = 0.08) -> View:
    """on 的點從側面看不能突出人的輪廓。突出的沿著視線往後推到輪廓裡面；推了 most 公尺還在外面的是姿勢不同，不動。

    只能用在腳：臉上不行。側面圖的下巴只要高一公分，下巴就會被當成突出脖子，整個往後推。
    """
    p, way, need = v.cam.lift(v.depth)[on], (v.cam.rays() @ v.cam.R)[on], np.full(int(on.sum()), np.nan)
    for d in np.arange(0, most, .002):
        todo = np.flatnonzero(np.isnan(need))
        q, hit = p[todo] + way[todo] * d, np.ones(len(todo), bool)
        for s in sides:
            x, y, _ = s.cam.see(q)
            k = s.alpha.shape[0] / s.cam.h
            i, j = np.floor(y * k).astype(int), np.floor(x * k).astype(int)
            inside = (i >= 0) & (i < s.alpha.shape[0]) & (j >= 0) & (j < s.alpha.shape[1])
            hit &= inside
            hit[inside] &= s.alpha[i[inside], j[inside]] > .5
        need[todo[hit]] = d
    d, more = np.nan_to_num(need), np.zeros_like(v.depth)
    more[on] = d * np.clip(d / STICK - 1, 0, 1)
    return _deeper(v, np.where(v.ok, blur(more, 2) / np.maximum(blur(v.ok.astype(np.float32), 2), 1e-3), 0))


def tidy(image: np.ndarray, alpha: np.ndarray, r: int = 2) -> np.ndarray:
    """人的邊緣沾到背景顏色的那幾個像素，換成裡面一點的顏色。不換的話，轉到別的角度就會看到一圈草地的綠色。"""
    solid = shrink(alpha > .97, r)
    rim = (pool(alpha, r) > .02) & ~solid
    if not solid.any() or not rim.any():
        return image
    out, todo, have, color = image.copy(), rim.copy(), solid.astype(np.float32), image * solid[..., None]
    for s in (1.5, 4.0, 10.0):                                 # 先用很近的，太細的髮絲旁邊沒有「裡面」，再往外找
        k = blur(have, s)
        near = todo & (k > .02)
        out[near] = blur(color, s)[near] / k[near][:, None]
        todo &= ~near
    return out


def nudge(p: np.ndarray, q: np.ndarray, n: np.ndarray, w: np.ndarray, loose=(1, 1, 1, 1, 1, 1, 1)) -> tuple[np.ndarray, np.ndarray, float]:
    """一批點 p 要貼到表面 q（朝 n）上，該怎麼挪：（轉, 移, 放大幾倍），新的位置 = 放大 × 轉 × p + 移。

    只看沿著表面方向差多少，所以可以順著表面滑。loose：轉（三個軸）、移（三個方向）、大小各准動多少，0 就是不准動。
    """
    c, k = p.mean(0), np.asarray(loose, float)
    r = ((q - p) * n).sum(1)
    J = np.concatenate([np.cross(p - c, n), n, ((p - c) * n).sum(1, keepdims=True)], 1) * k
    A = (J * w[:, None]).T @ J
    x = np.linalg.solve(A + np.eye(7) * (1e-3 * np.trace(A) / 7 + 1e-9), (J * w[:, None]).T @ r) * k
    a = float(np.linalg.norm(x[:3]))
    K = np.array([[0, -x[2], x[1]], [x[2], 0, -x[0]], [-x[1], x[0], 0]]) / max(a, 1e-12)
    R, s = np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K, float(np.exp(x[6]))
    return R, c + x[3:6] - s * R @ c, s


def overlay(a: np.ndarray, b: np.ndarray, area: np.ndarray, at: tuple[float, float]) -> tuple[float, float, float]:
    """圖 a 要放大幾倍（以 at 這一點為中心）、往右、往下移幾個像素，才會跟圖 b 疊在一起。先在縮小的圖上對大概，再看清楚的對仔細；area 以外的不看。"""
    g = np.array([1.0, 0.0, 0.0])
    for small, steps in ((4, 10), (2, 5), (1, 3)):
        h, w = (n // small for n in a.shape[:2])
        less = lambda m: m[:h * small, :w * small].reshape(h, small, w, small, -1).mean((1, 3))          # noqa: E731
        p, q, some, mid = blur(less(a), 1.5), blur(less(b), 1.5), less(area)[..., 0], [(k + .5) / small - .5 for k in at]
        y, x = np.mgrid[:h, :w].astype(np.float32)
        g[1:] /= small
        for _ in range(steps):
            u, v = (x - mid[0] - g[1]) / g[0] + mid[0], (y - mid[1] - g[2]) / g[0] + mid[1]
            i, j = np.clip(np.floor(v), 0, h - 2).astype(int), np.clip(np.floor(u), 0, w - 2).astype(int)
            m, n = np.clip(v - i, 0, 1)[..., None], np.clip(u - j, 0, 1)[..., None]
            now = (p[i, j] * (1 - n) + p[i, j + 1] * n) * (1 - m) + (p[i + 1, j] * (1 - n) + p[i + 1, j + 1] * n) * m
            dy, dx = np.gradient(now, axis=(0, 1))
            off = q - now
            k = some / (1 + (np.abs(off).sum(-1) / .3) ** 2)                                   # 差很多的地方（手放的位置不一樣、少了一隻鞋）不要帶偏
            J = np.stack([-(dx * (x - mid[0])[..., None] + dy * (y - mid[1])[..., None]), -dx, -dy], -1)
            A = np.einsum("abci,abcj,ab->ij", J, J, k)
            g = g + np.linalg.solve(A + np.eye(3) * (1e-6 * np.trace(A) + 1e-9), np.einsum("abci,abc,ab->i", J, off, k))
            g[0] = np.clip(g[0], .8, 1.25)
        g[1:] *= small
    return float(g[0]), float(g[1]), float(g[2])


def shifted(a: np.ndarray, g: float, dx: float, dy: float, at: tuple[float, float], paper: float) -> np.ndarray:
    """照 overlay() 說的搬：以 at 為中心放大 g 倍，再往右、往下移。露出來的邊是 paper。"""
    from PIL import Image
    x, y = (k + .5 - (k + .5 + d) / g for k, d in zip(at, (dx, dy)))
    one = lambda c: np.asarray(Image.fromarray(c - paper).transform((a.shape[1], a.shape[0]), Image.AFFINE, (1 / g, 0, x, 0, 1 / g, y), Image.BICUBIC)) + paper          # noqa: E731
    a = np.asarray(a, np.float32)
    return one(a) if a.ndim == 2 else np.clip(np.stack([one(a[..., k]) for k in range(a.shape[2])], -1), 0, 1)


class Numpy:
    """Skin 用的計算工具。few_net.Card 是顯卡上的同一組，算法只寫一份。"""
    put = staticmethod(lambda a: np.ascontiguousarray(a, np.float32))
    get = staticmethod(np.asarray)
    whole = staticmethod(lambda a: a.astype(np.int64))
    find = staticmethod(lambda m: np.nonzero(m)[0])
    where, clip, cat, stack, roll, zeros = np.where, np.clip, np.concatenate, np.stack, np.roll, staticmethod(lambda n: np.zeros(n, np.float32))
    ONCE = 500_000


REACH = 4.0           # 離皮幾格以內才記得差多遠，再遠就只記「外面」
FREE = 0.35           # 「這條視線穿過去沒有東西」跟「表面就在這裡」比，算幾成的份量
GRAZE = 0.3           # 表面很斜的地方（頭頂、鞋尖、身體兩側）量到的深度不準，但至少說明「這裡有東西」，算這麼多份量。不算的話，別張圖的輪廓矮一點就把它挖掉，只會越挖越小
TRUE = 4.0            # 真照片的輪廓是準的，份量是補出來的幾倍
SHARP = 3             # 顏色照可信程度的幾次方混：越大，越是由看得最正的那一張說了算
CRISP = 16            # 細節（毛孔、髮絲、布紋）照「有多正」的幾次方混：幾乎只取看得最正的那一張。平均的話，兩張差一點點，細節就糊掉
BROAD = 8             # 幾個像素以上的明暗算大片的顏色，照 SHARP 平均；比這細的是細節，照 CRISP
WEAK = 1e-4           # 每一張都看得很斜的地方（頭頂、肩膀上面），還是用看得最不斜的那張，份量只有這麼多，有別張看得正就輪不到它
LEAST = 0.01          # 沒有一張圖看得到的格子才輪到的份量
SLIP = 0.006          # 皮上的一點比某張圖看到的皮還遠這麼多公尺，就是在那張圖裡被擋住了
THICK = 0.012         # 公尺。離表面這麼深的格子算「厚的地方」：軀幹、手臂、手掌
HOLD = 0.3            # 公尺。從厚的地方沿著裡面走，這麼遠以內走得到的都留：手指、馬尾、帽簷。飄在旁邊的碎片又薄又不相連，走不到


class Skin:
    """一張封閉的皮：每個角度各自量到的表面，合成同一個身體。

    每張圖自己量的深度都差一兩公分，直接疊在一起，頭髮前後兩片會接不起來、衣服下擺會缺一角。所以把空間切成小格，每一格問每一張圖「你看到的表面在我前面還是後面、差多遠」，
    照可信程度平均，平均是 0 的地方就是皮。畫面上沒有人的地方，視線穿過的格子都算外面；每一張都被擋住的格子算裡面，所以皮一定是封閉的，不會有洞。
    顏色不這樣平均：從皮上的一點回去看每一張圖，看得越正的份量越大。
    """

    def __init__(self, views: list[View], cell: float, box=None, lib=Numpy):
        self.cell, self.lib, self.known, self.last = cell, lib, {}, (None, None)
        if box is None:
            p = np.concatenate([spots(v)[::7] for v in views])
            box = np.percentile(p, .1, axis=0) - .03, np.percentile(p, 99.9, axis=0) + .03
        self.lo = np.asarray(box[0], float)
        self.n = tuple(int(k) for k in np.ceil((np.asarray(box[1], float) - self.lo) / cell))
        self.far = self._attached(self._smooth(self._fuse(views))).reshape(-1)

    def _fuse(self, views: list[View]):
        """每一格離皮多遠：以 REACH 格為 1，外面是正的，裡面是負的。"""
        L, (nx, ny, nz), reach = self.lib, self.n, REACH * self.cell
        X, Y, Z = (L.put(self.lo[k] + (np.arange(m) + .5) * self.cell) for k, m in enumerate(self.n))
        flat = [(v.cam, v.rank ** SHARP, *(L.put(a) for a in (v.depth, np.maximum(v.trust ** SHARP, GRAZE * v.rank ** SHARP * v.ok * v.share), np.where(v.ok, np.maximum(v.facing, .25), 0), beyond(v, math.ceil(1.5 * reach * v.cam.f / float(np.median(v.depth[v.ok]))))))) for v in views]
        out, wide = L.zeros(self.n), max(1, L.ONCE // (ny * nz))
        for a in range(0, nx, wide):
            total, much, hull = 0, 0, -9 + 0 * (X[a:a + wide, None, None] + Y[None, :, None] + Z[None, None])
            for cam, rank, depth, trust, facing, gap in flat:
                R, t = cam.R, -cam.R @ cam.eye
                x, y, z = (float(R[k, 0]) * X[a:a + wide, None, None] + float(R[k, 1]) * Y[None, :, None] + float(R[k, 2]) * Z[None, None] + float(t[k]) for k in range(3))
                deep = L.clip(z, .05, None)
                u, w = cam.f * x / deep + cam.cx, cam.f * y / deep + cam.cy
                on = (z > .05) & (u >= 0) & (u < cam.w) & (w >= 0) & (w < cam.h)
                i, j = L.whole(L.clip(w, 0, cam.h - 1)), L.whole(L.clip(u, 0, cam.w - 1))
                k, face, off = trust[i, j], facing[i, j], L.clip(gap[i, j] * deep / cam.f / reach, -1, 1)
                d = (depth[i, j] - z) * face / reach                                                    # 正的：這一格在表面前面
                far = L.clip(d, -1, 1)
                much_here = L.where(d >= 1, FREE * rank * (face > 0), k * L.clip(1 + d, 0, 1))          # 表面後面越深，越說不準
                much_here = L.where(off > 0, FREE * rank * (TRUE if rank >= 1 else 1), much_here) * on
                far = L.where(off > 0, off, far)
                hull = L.where(on & (off > hull), off, hull)
                total, much = total + much_here * far, much + much_here
            out[a:a + wide] = (total + LEAST * L.where(hull < -2, 1.0, hull)) / (much + LEAST)          # 沒有一張看得到的格子：離輪廓的邊多深就算多裡面；全部都在畫面外的算外面
        return out

    def _smooth(self, a, s: float = 0.7):
        """跟旁邊的格子平均一下，皮才不會一格一格的。盒子的外殼一律當成外面。"""
        k = [math.exp(-.5 * (d / s) ** 2) for d in range(3)]
        k = [v / (k[0] + 2 * k[1] + 2 * k[2]) for v in k]
        for axis in range(3):
            a = k[0] * a + k[1] * (self.lib.roll(a, 1, axis) + self.lib.roll(a, -1, axis)) + k[2] * (self.lib.roll(a, 2, axis) + self.lib.roll(a, -2, axis))
        a[:2], a[-2:], a[:, :2], a[:, -2:], a[:, :, :2], a[:, :, -2:] = 1, 1, 1, 1, 1, 1
        return a

    def _attached(self, a):
        """只留跟身體連在一起的。各張圖的輪廓對不齊的時候，邊緣會多出一顆一顆飄在旁邊的碎片。"""
        inside, kept = a < 0, a < -min(.95, THICK / (REACH * self.cell))
        for _ in range(math.ceil(HOLD / self.cell)):
            for axis in range(3):
                kept = kept | self.lib.roll(kept, 1, axis) | self.lib.roll(kept, -1, axis)
            kept = kept & inside
        return self.lib.where(inside & ~kept, .25, a)

    def value(self, p):
        """空間的一點離皮多遠：旁邊八格照距離平均。"""
        L, (nx, ny, nz), F = self.lib, self.n, self.far
        g = [L.clip((p[:, k] - float(self.lo[k])) / self.cell - .5, 0, m - 1.01) for k, m in enumerate(self.n)]
        i = [L.whole(k) for k in g]
        (a, b, c), at = (u - v for u, v in zip(g, i)), (i[0] * ny + i[1]) * nz + i[2]
        line = lambda k: F[k] * (1 - c) + F[k + 1] * c                # noqa: E731
        side = lambda k: line(k) * (1 - b) + line(k + nz) * b          # noqa: E731
        return side(at) * (1 - a) + side(at + ny * nz) * a

    def _cast(self, cam: Cam):
        """每個像素的視線碰到皮的地方：（第幾個像素, 多遠, 在空間的哪裡）。沒碰到的不在裡面。"""
        L, eye = self.lib, L_eye(self.lib, cam)
        way = L.put((cam.rays() @ cam.R).reshape(-1, 3))
        near, far = 0 * way[:, 0] + .05, 0 * way[:, 0] + 1e6
        for k in range(3):                                            # 視線從哪裡進、從哪裡出這個盒子
            d = L.where(abs(way[:, k]) < 1e-9, 1e-9, way[:, k])
            a, b = (float(self.lo[k]) - eye[k]) / d, (float(self.lo[k] + self.n[k] * self.cell) - eye[k]) / d
            a, b = L.where(a < b, a, b), L.where(a < b, b, a)
            near, far = L.where(a > near, a, near), L.where(b < far, b, far)
        pix = L.find(near < far)
        way, z, far = way[pix], near[pix], far[pix]
        reach, before, was, got = REACH * self.cell, z, 0 * z + 1, []
        for _ in range(600):
            if len(pix) == 0:
                break
            f = self.value(eye + way * z[:, None])
            hit = f <= 0
            if bool(hit.any()):
                a, b, fa, fb, d = before[hit], z[hit], was[hit], f[hit], way[hit]
                for _ in range(3):                                    # 一邊正一邊負，中間照比例找 0
                    m = a + (b - a) * L.clip(fa / L.clip(fa - fb, 1e-9, None), .05, .95)
                    fm = self.value(eye + d * m[:, None])
                    out = fm > 0
                    a, fa, b, fb = L.where(out, m, a), L.where(out, fm, fa), L.where(out, b, m), L.where(out, fb, fm)
                m = a + (b - a) * L.clip(fa / L.clip(fa - fb, 1e-9, None), 0, 1)
                got.append((pix[hit], m, eye + d * m[:, None]))
            step = z + L.clip(f * reach * .8, .4 * self.cell, None)
            go = ~hit & (step < far)
            pix, way, before, was, z, far = pix[go], way[go], z[go], f[go], step[go], far[go]
        return tuple(L.cat([g[k] for g in got]) for k in range(3)) if got else None

    def depth(self, cam: Cam) -> tuple[np.ndarray, np.ndarray]:
        """從這台相機看，皮離多遠：（深度, 有沒有碰到皮）。"""
        return self._flat(cam, self._cast(cam))

    def _look(self, cam: Cam):
        """跟 _cast 一樣；同一台相機連著問第二次，不用重算。"""
        if self.last[0] is not cam:
            self.last = cam, self._cast(cam)
        return self.last[1]

    def _flat(self, cam, hits):
        z, on = np.zeros(cam.w * cam.h, np.float32), np.zeros(cam.w * cam.h, bool)
        if hits is not None:
            at = self.lib.get(hits[0])
            z[at], on[at] = self.lib.get(hits[1]), True
        return z.reshape(cam.h, cam.w), on.reshape(cam.h, cam.w)

    def wear(self, v: View) -> View:
        """這張圖的每個像素都放到皮上：顏色不變，深度換成皮的。"""
        if id(v) not in self.known:
            z, on = self.depth(v.cam)
            w = View(v.cam, z, on & (enlarge(v.alpha, v.cam.h, v.cam.w) > .5), v.image, v.alpha, v.name, v.rank)
            w.less(v.share)
            weak = np.clip((w.facing - .05) / .6, 0, 1) * w.ok * v.rank * v.share
            L = self.lib
            self.known[id(v)] = v, w, tuple(L.put(a) for a in (np.where(on, z, 0), w.trust, weak, np.clip(w.facing, 0, 1))), [(v.image, v.alpha)], {}
        return self.known[id(v)][1]

    def _picture(self, v: View, cam: Cam):
        """這張圖的顏色，分成（全部, 大片的）兩份。它比新的畫面細很多時，先把旁邊幾個像素平均起來縮小，不然會跳著取樣，畫面上都是雜點。"""
        sizes, ready = self.known[id(v)][3:]
        dense = (v.cam.f * v.image.shape[0] / v.cam.h / np.linalg.norm(v.cam.eye - _middle(v))) / (cam.f / np.linalg.norm(cam.eye - _middle(v)))
        for _ in range(max(0, math.floor(math.log2(max(dense, 1e-3)) + .2)) + 1 - len(sizes)):
            h, w = (k // 2 * 2 for k in sizes[-1][1].shape)
            sizes.append(tuple((a[0:h:2, 0:w:2] + a[1:h:2, 0:w:2] + a[0:h:2, 1:w:2] + a[1:h:2, 1:w:2]) / 4 for a in sizes[-1]))
        k = min(len(sizes) - 1, max(0, math.floor(math.log2(max(dense, 1e-3)) + .2)))
        if k not in ready:
            image, on = sizes[k][0], (sizes[k][1] > .5).astype(np.float32)
            much = haze(on, BROAD, 4)
            soft = np.where(much[..., None] > .02, haze(image * on[..., None], BROAD, 4) / np.maximum(much, .02)[..., None], image)          # 只跟人身上的平均，不沾到背景
            ready[k] = self.lib.put(image), self.lib.put(soft)
        return ready[k]

    def draw(self, views: list[View], cam: Cam) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """從新的相機看這張皮，顏色從 views 來：（顏色, 深度, 可信幾成, 有沒有顏色）。用法跟上面的 draw 一樣。"""
        L, hits, n = self.lib, self._look(cam), cam.w * cam.h
        color, sure, has = np.zeros((n, 3), np.float32), np.zeros(n, np.float32), np.zeros(n, bool)
        if hits is not None and views:
            pix, _, p = hits
            total, much, best = 0 * p, 0 * p[:, 0], 0 * p[:, 0]
            fine, most = 0 * p, 0 * p[:, 0]
            for v in views:
                self.wear(v)
                c, (see, trust, weak, front), (image, soft) = v.cam, self.known[id(v)][2], self._picture(v, cam)
                q = (p - L_eye(L, c)) @ L.put(c.R.T)
                deep = L.clip(q[:, 2], .05, None)
                x, y = c.f * q[:, 0] / deep + c.cx, c.f * q[:, 1] / deep + c.cy
                on = (q[:, 2] > .05) & (x >= 0) & (x < c.w) & (y >= 0) & (y < c.h)
                on = on & (q[:, 2] < _at(L, see, x, y) + SLIP)
                t = _at(L, trust, x, y) * on
                w = t ** SHARP + WEAK * (_at(L, weak, x, y) * on) ** SHARP
                at = x * image.shape[1] / c.w, y * image.shape[0] / c.h
                low, k = _at(L, soft, *at), w * _at(L, front, x, y) ** CRISP
                total, much, best = total + w[:, None] * low, much + w, L.where(t > best, t, best)
                fine, most = fine + k[:, None] * (_at(L, image, *at) - low), most + k
            at, good = L.get(pix), L.get(much > 1e-9)
            color[at], sure[at], has[at] = L.get(total / L.clip(much, 1e-9, None)[:, None] + fine / L.clip(most, 1e-30, None)[:, None]), L.get(best), good
        z, _ = self._flat(cam, hits)
        size = cam.h, cam.w
        return color.reshape(*size, 3), z, (sure * has).reshape(size), has.reshape(size)


SAME = 0.2            # 接縫兩邊的顏色差在這麼多以內，當成同一樣東西
FINE = 2              # 畫面的每個像素切成這麼多乘這麼多再平均，邊緣才不會一格一格的


def seen(skin: Skin, layers: list[list[View]], cam: Cam) -> list[tuple]:
    """photo 的前半：每一疊從 cam 看過去的（那一疊的份量, 顏色, 深度, 可信幾成, 有沒有顏色），最後面的一疊在最前面。要用顯卡，一次只能做一張。"""
    big = cam.scaled(FINE)
    return [(max(v.rank for v in views), *skin.draw(views, big)) for views in reversed([k for k in layers if k])]


def blend(got: list[tuple], cam: Cam) -> tuple[np.ndarray, np.ndarray]:
    """photo 的後半：一疊一疊接起來。回傳（顏色, 透明度）。只用處理器，可以好幾張同時做。

    每一疊都只斜斜看到的地方，用旁邊看得清楚的顏色：布的邊緣斜著看會反光，直接拿來用，轉過來就是一條亮的。哪一張圖都沒看到的小地方也一樣補。
    """
    fine, c, q, out, alpha = FINE, None, None, np.zeros((cam.h, cam.w, 3), np.float32), np.zeros((cam.h, cam.w), np.float32)
    for rank, c1, z, sure, has in got:
        rows, cols = (np.flatnonzero((z > 0).any(k)) // fine for k in (1, 0))
        if not len(rows):
            return out, alpha
        part = tuple(slice(max(0, k[0] - 8), k[-1] + 9) for k in (rows, cols))                          # 只算有人的那一塊，其他地方都是背景
        c1, z, sure, has = (a[part[0].start * fine:part[0].stop * fine, part[1].start * fine:part[1].stop * fine] for a in (c1, z, sure, has))
        w = np.where(has, np.clip((sure / rank - .05) / .3, 1e-3, 1), 0).astype(np.float32)
        if c is None:
            c, q = c1, w
        else:
            under = (1 - w) * q
            c, q = ((c + seam(c1, w, c, under)) * under[..., None] + c1 * w[..., None]) / np.maximum(w + under, 1e-9)[..., None], w + under
    few = lambda a: a.reshape(a.shape[0] // fine, fine, a.shape[1] // fine, fine, -1).mean((1, 3))          # noqa: E731
    body, much = few((z > 0).astype(np.float32)), few(q)
    color = few(c * q[..., None])
    full, clear = color / np.maximum(much, 1e-9), np.minimum(much / np.maximum(body, 1e-6), 1)           # clear：這個像素看得多清楚
    todo = (body > 0) & (clear < .99)
    for s, small, least in ((2.0, 1, .3), (6.0, 2, .3), (20.0, 8, .02), (60.0, 8, 1e-6)):
        if not todo.any():
            break
        k = haze(much, s, small)
        near = (todo & (k > least))[..., 0]                                                             # 先用很近的；旁邊也看不清楚，再往外找
        mix = np.maximum(clear[near], np.where(much[near] > 1e-6, 1 - k[near] / .3, 0))                # 附近都看不清楚，就還是用自己的
        full[near] = full[near] * mix + haze(color, s, small)[near] / k[near] * (1 - mix)
        todo[near] = False
    out[part], alpha[part] = full, body[..., 0]
    return out, alpha


def photo(skin: Skin, layers: list[list[View]], cam: Cam, paper: float = 1.0) -> np.ndarray:
    """從 cam 看過去的完整畫面，單色背景。layers：顏色先從前面那一疊來，那一疊看不清楚的地方慢慢換成後面那一疊。"""
    c, a = blend(seen(skin, layers, cam), cam)
    return c * a[..., None] + paper * (1 - a[..., None])


def seam(top: np.ndarray, w: np.ndarray, low: np.ndarray, u: np.ndarray) -> np.ndarray:
    """後面那一疊在接縫旁邊要調多少顏色，才跟前面那一疊接得起來；離接縫越遠調越少。差太多的是兩樣東西（頭髮和臉），不調。"""
    a, b, x, y = (_small(k, 8, 8) for k in (w, u, top * w[..., None], low * u[..., None]))               # 都是大片的顏色，在八分之一的圖上算就夠了
    off = x / np.maximum(a, 1e-6)[..., None] - y / np.maximum(b, 1e-6)[..., None]
    both = (np.minimum(a, b) * np.exp(-(np.abs(off).max(-1) / SAME) ** 2))[..., None]
    h, k = w.shape
    return enlarge(blur(off * both, 3) / np.maximum(blur(both, 3), .05), a.shape[0] * 8, a.shape[1] * 8)[:h, :k]


def _small(a: np.ndarray, s: float, small: int) -> np.ndarray:
    """縮成 small 分之一再模糊（s 是原本的幾個像素）。"""
    h, w = a.shape[:2]
    a = np.pad(a, [(0, -h % small), (0, -w % small)] + [(0, 0)] * (a.ndim - 2), mode="edge")
    return blur(a.reshape(a.shape[0] // small, small, a.shape[1] // small, small, *a.shape[2:]).mean((1, 3)), s / small)


def haze(a: np.ndarray, s: float, small: int) -> np.ndarray:
    """跟 blur 一樣，在縮成 small 分之一的圖上算。大範圍的模糊直接算一張要三秒，這樣算看不出差別。"""
    if small == 1:
        return blur(a, s)
    h, w = a.shape[:2]
    a = _small(a, s, small)
    return enlarge(a, a.shape[0] * small, a.shape[1] * small)[:h, :w]


def L_eye(L, cam: Cam):
    return L.put(cam.eye)


def _at(L, a, x, y):
    """畫面上（橫 x、直 y）那一點的值，旁邊四格照距離平均。"""
    h, w = a.shape[:2]
    x, y = L.clip(x - .5, 0, w - 1.01), L.clip(y - .5, 0, h - 1.01)
    i, j = L.whole(y), L.whole(x)
    s, t = y - i, x - j
    if a.ndim == 3:
        s, t = s[:, None], t[:, None]
    return (a[i, j] * (1 - t) + a[i, j + 1] * t) * (1 - s) + (a[i + 1, j] * (1 - t) + a[i + 1, j + 1] * t) * s


def beyond(v: View, most: int) -> np.ndarray:
    """每個像素離人的輪廓幾個像素：外面是正的，裡面是負的，最多數到 most。"""
    on = enlarge(v.alpha, v.cam.h, v.cam.w) > .5
    out, big, small = np.where(on, .5, -.5).astype(np.float32), on, on
    for _ in range(most):
        out += ~big
        out -= small
        big, small = pool(big, 1), shrink(small, 1)
    return out
