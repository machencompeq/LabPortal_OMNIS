"""從皮和照片估光，把光影從顏色裡拿掉。只用 numpy（皮放在顯卡上時，查皮的部分用顯卡算）。

    sky()       每個頂點照得到多少光：被頭髮、下巴、手擋住的方向照不進來
    lamps()     解出四周 24 盞柔光各多亮，讓「光照在皮膚上」最像照片。光一律當成白的，偏黃、偏紅都留在膚色裡
    plain()     照片上的顏色 ÷ 照到的光 = 本來的顏色

想法：照片上的顏色 = 皮膚本來的顏色 × 照到那一點的光。同一個部位本來的顏色差不多，所以亮暗差多少，大多是光造成的。
每個部位各自量自己的膚色，不強制統一：手比臉深、比較紅，拿掉光影以後還是。

24 盞燈的方向跟 light_fit.directions() 一樣（那邊的座標是 Blender 的：Z 朝上、人面向 -Y；這裡 y 往下、z 往前）。
亮度的單位：一塊白的、正對著唯一一盞亮度 1 的燈，算出來大約是 1。給 Blender 的環境光用 light_fit.environment(gain=π)。
"""
from __future__ import annotations

import math

import numpy as np

from few_geo import Skin

LAMPS = 24
WIDE = 35.0           # 度。一盞柔光有多寬（亮度掉到一半的地方），跟 light_fit.environment 一樣
RAYS = 160            # 每個頂點往幾個方向看有沒有被擋住
FARTHEST = 0.6        # 公尺。再遠的東西擋不到多少光
STRIDE = 0.015        # 公尺。找有沒有被擋住的時候，一步最多跨這麼遠。跨太大，手臂、下巴會漏掉
CALM = 0.01           # 相鄰兩盞燈的亮度不要差太多（light_fit 的 smooth）。2026-12-26 用算得出答案的假光比過 0.0005 到 0.05，這個誤差最小
BRIGHT = 1.5          # 皮膚照得最亮的地方，光算這麼多。拍照時曝光會把亮部拍得比東西本來的顏色亮：算 1 的話，白人的皮膚會反光 97%，真的大約 65%
LEAST = 0.15          # 光最少當成有這麼多。更暗的地方照片裡全是雜訊，除下去會變成一片花
ODD = 0.18            # 比「膚色 × 光」亮或暗超過這麼多成的，是反光、鬍子、陰影算錯，解光的時候慢慢不算


def to_linear(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0, 1)
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0, 1)
    return np.where(c <= .0031308, c * 12.92, 1.055 * np.maximum(c, 1e-9) ** (1 / 2.4) - .055).astype(np.float32)


def around(n: int) -> np.ndarray:
    """均勻分布在球面上的 n 個方向（跟 light_fit.directions 同一種排法），換成這裡的座標。"""
    from light_fit import directions
    d = directions(n)
    return np.stack([d[:, 0], -d[:, 2], d[:, 1]], 1)


def sky(skin: Skin, p: np.ndarray, n: np.ndarray, rays: int = RAYS) -> np.ndarray:
    """（幾個點, LAMPS）：每一盞燈亮度是 1 的時候，照到這一點的光有多少。p 是皮上的點（做起伏之前的位置），n 是那裡朝哪邊。
    skin 是拿來擋光的皮：做頭的時候給整個人的，肩膀才擋得到。"""
    L, way, lamp = skin.lib, around(rays), around(LAMPS)
    spot = np.exp(-.5 * (np.arccos(np.clip(way @ lamp.T, -1, 1)) / (math.radians(WIDE) / 2.3548)) ** 2)
    spot = (spot / spot.sum(0)).astype(np.float32)                                                       # 每一盞燈的光分給附近幾個方向，加起來是 1
    out, cell, (nx, ny, nz), F = np.zeros((len(p), LAMPS), np.float32), skin.cell, skin.n, skin.far
    step, far = [], 2 * cell                                                                             # 越走越大步
    while far < FARTHEST:
        step.append(far)
        far += min(max(1.5 * cell, .18 * far), max(STRIDE, 1.5 * cell))
    once = max(1, L.ONCE // 8)
    for a in range(0, len(p), once):
        q, m = L.put((p[a:a + once] + n[a:a + once] * 1.5 * cell - skin.lo) / cell), L.put(n[a:a + once])
        got = 0 * m[:, :1] + L.put(np.zeros(LAMPS, np.float32))
        for k, d in enumerate(way):
            e = L.put(d)
            face = (m * e).sum(1)
            at = L.find(face > .02)
            o, face = q[at], face[at]
            for s in step:                                                                               # 一個方向只有擋住和沒擋住；一盞燈分給好幾個方向，影子的邊緣自然是軟的
                if not len(at):
                    break
                i = L.whole(L.clip(o + e * (s / cell), 0, 1e6))
                x, y, z = (L.clip(i[:, j], None, size - 1) for j, size in enumerate((nx, ny, nz)))
                free = L.find(F[(x * ny + y) * nz + z] > 0)
                at, o, face = at[free], o[free], face[free]
            got[at] = got[at] + face[:, None] * L.put(spot[k])
        out[a:a + once] = L.get(got)
    return out


def _tame(A: np.ndarray, b: np.ndarray, rounds: int = 4000) -> np.ndarray:
    """不能是負的最小平方：A 是正規方程。加速的投影梯度法。"""
    step = 1 / float(np.linalg.eigvalsh(A)[-1])
    x = y = np.maximum(b, 0) / np.maximum(np.diag(A), 1e-12) / len(b)
    t = 1.0
    for _ in range(rounds):
        new = np.maximum(y - step * (A @ y - b), 0)
        s = (1 + math.sqrt(1 + 4 * t * t)) / 2
        y, done = new + (t - 1) / s * (new - x), np.abs(new - x).max() < 1e-9
        x, t = new, s
        if done:
            break
    return x


def lamps(lit: np.ndarray, color: np.ndarray, part: np.ndarray, weight: np.ndarray, calm: float = CALM, rounds: int = 12) -> tuple[np.ndarray, dict]:
    """（每盞燈多亮, {部位: 本來的顏色}）。

    lit 是 sky() 的結果、color 是照片上的顏色（線性）、part 是每一點屬於哪個部位（負的不用）、weight 是照片看得多清楚。
    先只看亮度解光（光是白的），再量每個部位的顏色；兩件事輪流做幾次。整體亮度的單位：臉上照得最亮的地方，光是 BRIGHT。
    """
    from light_fit import neighbours
    use = (part >= 0) & (weight > .3) & (color.max(1) < .96) & (lit.sum(1) > .05)                        # 過曝的不算
    if use.sum() < 200:
        raise ValueError("看得到的皮膚太少，估不出光")
    lit, color, part, weight = lit[use].astype(np.float64), color[use].astype(np.float64), part[use], weight[use].astype(np.float64)
    names, part = np.unique(part, return_inverse=True)
    bright = color @ (.2126, .7152, .0722)
    near = neighbours(around(LAMPS))
    lap = np.diag(near.sum(1)) - near
    level, trust = np.array([np.median(bright[part == i]) for i in range(len(names))]), np.ones(len(bright))
    for _ in range(rounds):
        k = weight * trust / np.maximum(level[part], 1e-6) ** 2                                          # 深色的部位跟淺色的一樣重要
        M = lit * level[part, None]
        A = (M * k[:, None]).T @ M
        x = _tame(A + calm * np.trace(A) / LAMPS * lap, (M * k[:, None]).T @ bright)
        light = np.maximum(lit @ x, 1e-6)
        for i in range(len(names)):
            on = part == i
            level[i] = _middle(bright[on] / light[on], (weight * trust * light)[on])
        off = bright / (light * level[part]) - 1
        trust = np.exp(-(off / ODD) ** 2)
    top = float(np.percentile(light, 95)) / BRIGHT
    tone = {int(names[i]): [_middle(color[part == i, c] / light[part == i], (weight * trust * light)[part == i]) * top for c in range(3)] for i in range(len(names))}
    return x / top, tone


def plain(color: np.ndarray, light: np.ndarray) -> np.ndarray:
    """圖上的顏色（螢幕的）→ 拿掉光影以後的（也是螢幕的）。"""
    return to_srgb(to_linear(color) / np.maximum(light, LEAST)[..., None])


def _middle(a: np.ndarray, w: np.ndarray) -> float:
    """有份量的中位數。"""
    i = np.argsort(a)
    c = np.cumsum(w[i])
    return float(a[i[np.searchsorted(c, c[-1] / 2)]])
