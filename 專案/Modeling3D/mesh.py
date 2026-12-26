"""把合成的那張皮（few_geo.Skin）變成網格：四邊形的面、攤平的貼圖座標、烘好的顏色。算法只用 numpy。

    surface()  皮是一格一格「離表面多遠」的數字，把 0 的地方連成面：表面穿過的每一格出一個頂點，四格圍成一個四邊形
    whole()    只留身體那一塊：飄在旁邊的碎片、包在身體裡面的空洞都拿掉
    polish()   頂點沿著表面排勻，再推回剛好是 0 的位置，不會有一格一格的階梯
    split()    臉和手的面再切細，邊界用三角形接起來。整個人是同一張網格，頭和身體之間沒有接縫
    relief()   照法線圖把五官、皺褶的起伏做出來
    unwrap()   照面朝的方向切成一片一片，每一片正對著攤平，排進一張正方形的貼圖
    bake()     貼圖的每一格回到皮上的那一點，問 Paint 那一點是什麼顏色
    kinds()    每個頂點是臉、頭髮、手、衣服，還是其他皮膚

    mesh.py --model gen/model.pkl --read <read_net 的模型> --out gen/mesh

寫出 person.npz（網格）、skin.png 和 rest.png（皮膚一張貼圖、衣服和頭髮一張，拿掉光影以後的顏色；_photo 是照片上的樣子）、
light.json 和 environment.hdr（照片的光）、points.npz（每張圖看到的 308 個點）、photos/（去背的真照片和拍它的相機，拿來比對）。

座標跟 Skin 一樣：x 往右、y 往下、z 往前（右手系），單位公尺。貼圖的直軸往下，跟圖檔一樣。
"""
from __future__ import annotations

import argparse
import copy
import math
import pickle
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from few_geo import REACH, SAME, Skin, View, around, pool

LEAST = 0.01          # 一塊的面數不到全部的這麼多，就是碎片
ROUNDS = 3            # 頂點排勻幾次
# 攤平用的方向：身體大致是直的筒，所以繞著直軸每 45 度一個，斜上、斜下各四個，再加頂和底
TOWARD = np.array([(math.sin(math.radians(a)) * c, s, math.cos(math.radians(a)) * c) for s, c, turns in ((0, 1, range(0, 360, 45)), (-.7071, .7071, range(0, 360, 90)), (.7071, .7071, range(0, 360, 90))) for a in turns]
                  + [(0, -1, 0), (0, 1, 0)])
SLANT = 0.4           # 一個面跟它那一片的方向，夾角的餘弦至少要這麼多：再斜，貼圖會被拉長到兩倍半
CLING = 0.12          # 旁邊有一個面跟它同一片，值得多斜這麼多。越大，片數越少、邊界越整齊
FEW = 30              # 一片不到這麼多個面，就併到旁邊那一片
PAD = 6               # 片跟片之間留幾格。顏色往外多抹這麼多格，縮小看的時候邊緣才不會透出底色
WIDE = 0.010          # 公尺。比這細很多的起伏（鼻翼、眼皮、唇縫、布的皺褶）聽法線的，比這大很多的聽量到的深度
RELIEF = 0.012        # 公尺。法線最多把表面推這麼遠，再多就是法線看錯了
KINDS = "臉", "頭髮", "手", "衣服和鞋", "身體皮膚"      # read_net.ZONES 的幾區。臉包括脖子
LONGEST = 4096        # 像素。比對用的真照片，長邊最多這麼大
CELL = 0.002          # 公尺。整個人用多細的格子。人太大放不下時自動放粗
FINER = {"臉": 2, "手": 1}      # 這幾種再對切幾次：臉到 0.5 公釐、手到 1 公釐
SHEETS = {"skin": ("臉", "手", "身體皮膚"), "rest": ("頭髮", "衣服和鞋")}      # 兩張貼圖各放哪幾種。分開放，皮膚才夠細


def groups(a: np.ndarray, b: np.ndarray, n: int) -> np.ndarray:
    """a[i] 和 b[i] 連在一起。回傳 n 個東西各屬於哪一群（群裡最小的那個編號）。"""
    up = np.arange(n)
    while True:
        x, y = up[a], up[b]
        go = x != y
        if not go.any():
            return up
        np.minimum.at(up, np.maximum(x, y)[go], np.minimum(x, y)[go])
        while (up[up] != up).any():
            up = up[up]


def surface(far: np.ndarray, lo, cell: float) -> tuple[np.ndarray, np.ndarray]:
    """（頂點, 四邊形）。far 是三維的：裡面是負的、外面是正的，最外圈一律當成外面（盒子切過脖子的地方就封起來）。從外面看，四個角是逆時針。"""
    far = np.pad(far[1:-1, 1:-1, 1:-1], 1, constant_values=1.0)
    on = far < 0
    some = every = on
    for k in range(3):
        a, b = (tuple(s if j == k else slice(None) for j in range(3)) for s in (slice(None, -1), slice(1, None)))
        some, every = some[a] | some[b], every[a] & every[b]
    at, size = np.flatnonzero(some & ~every), some.shape
    i = np.stack(np.unravel_index(at, size), 1)
    bits = np.array([[b >> k & 1 for k in range(3)] for b in range(8)])
    c = np.stack([far[tuple((i + b).T)] for b in bits], 1)
    total, many = np.zeros((len(i), 3), np.float32), np.zeros(len(i), np.float32)
    for k in range(3):                                                 # 格子的 12 條邊：一頭在裡面、一頭在外面的，照比例找到 0 在哪裡，全部平均
        for a in range(8):
            if not a >> k & 1:
                u, v = c[:, a], c[:, a | 1 << k]
                cut = (u < 0) != (v < 0)
                p = np.repeat(bits[a:a + 1].astype(np.float32), len(i), 0)
                p[:, k] = np.where(cut, u / np.where(cut, u - v, 1), 0)
                total, many = total + p * cut[:, None], many + cut
    name = np.full(some.size, -1, np.int32)
    name[at] = np.arange(len(at))
    name, quads, one = name.reshape(size), [], np.eye(3, dtype=int)
    for k in range(3):
        a, b = one[(k + 1) % 3], one[(k + 2) % 3]
        first, then = (on[tuple(s if j == k else slice(None) for j in range(3))] for s in (slice(None, -1), slice(1, None)))
        j = np.stack(np.nonzero(first != then), 1)
        q = np.stack([name[tuple((j - s * a - t * b).T)] for s, t in ((1, 1), (0, 1), (0, 0), (1, 0))], 1)
        out = first[tuple(j.T)]
        quads.append(np.where(out[:, None], q, q[:, ::-1]))
    return (np.asarray(lo) + (i + .5 + total / many[:, None]) * cell).astype(np.float32), np.concatenate(quads)


def kept(v: np.ndarray, q: np.ndarray, keep: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """只留 keep 的面，沒用到的頂點拿掉。"""
    q = q[keep]
    use = np.zeros(len(v), bool)
    use[q] = True
    return v[use], (np.cumsum(use) - 1)[q]


def whole(v: np.ndarray, q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    of = groups(q.ravel(), np.roll(q, 1, 1).ravel(), len(v))[q[:, 0]]
    a, b, c, d = (v[q[:, k]].astype(float) - v.mean(0) for k in range(4))
    room = np.bincount(of, ((a * np.cross(b, c)).sum(1) + (a * np.cross(c, d)).sum(1)) / 6, len(v))        # 圍起來的體積；裡面的空洞，面是朝裡的，是負的
    return kept(v, q, (room[of] > 0) & (np.bincount(of, minlength=len(v))[of] >= LEAST * len(q)))


def onto(skin: Skin, v: np.ndarray, steps: int = 2) -> np.ndarray:
    """每一點順著最陡的方向，推到剛好在皮上。"""
    L, out = skin.lib, []
    for a in range(0, len(v), L.ONCE):
        p = L.put(v[a:a + L.ONCE])
        for _ in range(steps):
            g = L.stack([skin.value(p + L.put(e)) - skin.value(p - L.put(e)) for e in np.eye(3) * skin.cell / 2], 1)
            p = p - L.clip((skin.value(p) * skin.cell / L.clip((g * g).sum(1), 1e-3, None))[:, None] * g, -skin.cell / 2, skin.cell / 2)
        out.append(L.get(p))
    return np.concatenate(out)


def sides(q: np.ndarray) -> np.ndarray:
    """每一條邊的兩個頂點。兩個面共用的邊會出現兩次。"""
    return np.stack([q, np.roll(q, -1, 1)], -1).reshape(-1, 2)


def even(v: np.ndarray, line: np.ndarray) -> np.ndarray:
    """每個頂點四周的平均。v 是頂點上的任何數字（位置、顏色）。"""
    a, b = line.T
    many = np.maximum(np.bincount(a, minlength=len(v)) + np.bincount(b, minlength=len(v)), 1)
    return np.stack([(np.bincount(a, v[b, k], len(v)) + np.bincount(b, v[a, k], len(v))) / many for k in range(v.shape[1])], 1).astype(np.float32)


def polish(skin: Skin, v: np.ndarray, q: np.ndarray) -> np.ndarray:
    line = sides(q)
    for _ in range(ROUNDS):
        v = onto(skin, (v + even(v, line)) / 2)
    return v


def unit(a: np.ndarray) -> np.ndarray:
    return (a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-20)).astype(np.float32)


def facing(v: np.ndarray, q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """（每個面, 每個頂點）朝哪裡，長度是 1。"""
    c = v[q].astype(float)
    n = np.cross(c[:, 2] - c[:, 0], c[:, 3] - c[:, 1])
    p = np.stack([np.bincount(q.ravel(), np.repeat(n[:, k], 4), len(v)) for k in range(3)], 1)              # 大的面說話比較大聲
    return unit(n), unit(p)


def relief(v: np.ndarray, q: np.ndarray, want: np.ndarray, sure: np.ndarray, wide: float = WIDE, steps: int = 300) -> np.ndarray:
    """頂點推出去或收進來，讓表面朝法線圖說的方向。want 是每個頂點該朝哪裡，sure 是多可信（0 到 1）。

    量深度的模型只給得出平滑的臉，看法線的模型才看得到五官和皺褶的起伏。每一條邊都該跟兩頭的法線垂直，大範圍的形狀照原本的：
    兩邊一起滿足，解一次最小平方。各張圖的五官差一兩公釐，先做起伏再平均會糊掉，所以是皮合好以後才做，法線跟顏色一樣由看得最正的那一張說了算。
    """
    line = sides(q)
    line = line[line[:, 0] < line[:, 1]]                                                                 # 兩個面共用的邊只算一次
    (a, b), out = line.T, facing(v, q)[1]
    for _ in range(4):
        out = unit(even(out, line))                                                                      # 推的方向要平順，旁邊的頂點才不會交叉
    n, step = unit(want[a] + want[b]), v[b] - v[a]
    ka, kb = (n * out[a]).sum(1), (n * out[b]).sum(1)
    w = np.minimum(sure[a], sure[b]) * np.clip((np.minimum(ka, kb) - .3) / .3, 0, 1)                     # 法線跟表面差超過 70 度的不聽
    add = lambda x, y: (np.bincount(a, x, len(v)) + np.bincount(b, y, len(v))).astype(np.float32)          # noqa: E731
    long, off = np.linalg.norm(step, axis=1), -(n * step).sum(1)
    pull = (add(long, long) / np.maximum(add(0 * a + 1, 0 * b + 1), 1) / wide) ** 2                       # 網格有粗有細，各自照四周的邊長算
    ease = 1 / (add(w * ka * ka, w * kb * kb) + pull)
    x, r = np.zeros(len(v), np.float32), add(-w * ka * off, w * kb * off)
    p, was = ease * r, float((ease * r * r).sum())
    goal = was * 1e-7
    for _ in range(steps):                                                                               # 共軛梯度法
        if was <= goal or was == 0:
            break
        g = w * (kb * p[b] - ka * p[a])
        s = add(-ka * g, kb * g) + pull * p
        k = was / float((p * s).sum())
        x, r = x + k * p, r - k * s
        now = float((ease * r * r).sum())
        p, was = ease * r + now / was * p, now
    return v + (RELIEF * np.tanh(x / RELIEF))[:, None] * out


def split(n: int, q: np.ndarray, on: np.ndarray) -> tuple:
    """on 的面每一面切成四面。旁邊沒切的面，邊上會多出一個點：從面的中心拉三角形接起來（第四個角重複第三個），網格不會裂開。

    n 是原本幾個頂點。回傳（新的面, grow）：grow(a) 把頂點上的數字（位置、顏色）帶到新的頂點，新的點是它那條邊、那一面的平均。
    """
    line = np.sort(sides(q), 1).astype(np.int64)
    names, edge = np.unique(line[:, 0] * n + line[:, 1], return_inverse=True)
    edge, a, b = edge.reshape(-1, 4), names // n, names % n
    cut = np.zeros(len(names), bool)
    cut[edge[on]] = True
    cut &= a != b                                                                                        # 重複的角不是一條邊
    touch = on | cut[edge].any(1)
    mid, heart = np.where(cut, n + np.cumsum(cut) - 1, b), n + int(cut.sum()) + np.cumsum(touch) - 1
    ends, faces = np.stack([a[cut], b[cut]], 1), q[touch]
    c, m, x = q[on].T, mid[edge[on]].T, heart[on]
    new = [q[~touch], *(np.stack(k, 1) for k in ((c[0], m[0], x, m[3]), (m[0], c[1], m[1], x), (x, m[1], c[2], m[2]), (m[3], x, m[2], c[3])))]
    beside = np.flatnonzero(touch & ~on)
    for k in range(4):
        a, b, m, x, s = q[beside, k], q[beside, (k + 1) % 4], mid[edge[beside, k]], heart[beside], cut[edge[beside, k]]
        new += [np.stack(t, 1)[keep] for t, keep in (((x, a, m, m), s), ((x, m, b, b), s), ((x, a, b, b), ~s & (a != b)))]
    return np.concatenate(new), lambda a: np.concatenate([a, a[ends].mean(1), a[faces].mean(1)]).astype(a.dtype)


def across(q: np.ndarray) -> np.ndarray:
    """每個面的四條邊，另一邊是哪一個面（F×4）。沒有的、或一條邊有三個面以上的，是自己。"""
    line = np.sort(sides(q), 1)
    key = line[:, 0].astype(np.int64) * (int(q.max()) + 1) + line[:, 1]
    order = np.argsort(key, kind="stable")
    same = key[order][1:] == key[order][:-1]
    pair = np.flatnonzero(same & ~np.append(same[1:], False) & ~np.insert(same[:-1], 0, False))
    out, a, b = np.repeat(np.arange(len(q)), 4), order[pair], order[pair + 1]
    out[a], out[b] = b // 4, a // 4
    return out.reshape(-1, 4)


def cut(v: np.ndarray, q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """切成一片一片：（每個面是哪一片, 那一片往 TOWARD 的哪個方向攤平）。同一片裡，沒有兩個面會攤到同一個地方。"""
    score, by, row = facing(v, q)[0] @ TOWARD.T.astype(np.float32), across(q), np.arange(len(q))
    way = score.argmax(1)
    for _ in range(12):
        pick = np.concatenate([way[:, None], way[by]], 1)                                               # 自己的、和四個鄰居的方向，挑一個
        worth = np.take_along_axis(score, pick, 1)
        new = pick[row, np.where(worth < SLANT, worth - 9, worth + CLING * (pick[:, :, None] == way[by][:, None]).sum(-1)).argmax(1)]
        if (new == way).all():
            break
        way = new
    joined = lambda *same: groups(*(k[np.logical_and.reduce([s[:, None] == s[by] for s in same])] for k in (np.repeat(row[:, None], 4, 1), by)), len(q))          # noqa: E731
    for _ in range(3):                                                                                  # 太小的一片併到旁邊
        many = np.bincount(part := joined(way), minlength=len(q))[part]
        worth = np.where((many[by] > many[:, None]) & (way[by] != way[:, None]), np.take_along_axis(score, way[by], 1), -9)
        go = (many < FEW) & (worth.max(1) > SLANT / 2)
        if not go.any():
            break
        way = np.where(go, way[by][row, worth.argmax(1)], way)
    part, mid = joined(way), v[q].mean(1)                                                               # 前後疊在一起的（耳朵後面、髮束），深的那一層另外一片
    big = 1.5 * float(np.percentile(np.linalg.norm(v[q[:, 1]] - v[q[:, 0]], axis=1), 90))
    flat = np.stack([(mid * k[way]).sum(1) for k in frames()], 1)
    _, spot = np.unique(np.concatenate([part[:, None], np.floor(flat[:, :2] / big).astype(np.int64)], 1), axis=0, return_inverse=True)
    spot, top = spot.ravel(), np.full(len(q), -np.inf)
    np.maximum.at(top, spot, flat[:, 2])
    return joined(way, part, flat[:, 2] < top[spot] - 3 * big), way


def frames() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """TOWARD 的每個方向：攤平以後的橫、直、和離眼睛多近（就是那個方向自己）。"""
    up = np.where(np.abs(TOWARD[:, 1:2]) > .9, [[0, 0, 1.]], [[0, 1., 0]])
    a = np.cross(up, TOWARD)
    a /= np.linalg.norm(a, axis=1, keepdims=True)
    return a, np.cross(TOWARD, a), TOWARD


def shelves(wide: np.ndarray, tall: np.ndarray, size: int) -> np.ndarray | None:
    """把一片一片的長方形由高到矮，一層一層排進 size×size。回傳左上角；排不下是 None。"""
    out, x, y, row = np.zeros((len(wide), 2), int), 0, 0, 0
    for i in np.argsort(-tall, kind="stable"):
        w, h = int(wide[i]), int(tall[i])
        if x + w > size:
            x, y, row = 0, y + row, 0
        if w > size or y + h > size:
            return None
        out[i], x, row = (x, y), x + w, max(row, h)
    return out


def unwrap(v: np.ndarray, q: np.ndarray, size: int) -> tuple[np.ndarray, float]:
    """（每個面四個角在貼圖上的位置 F×4×2，單位是格, 一公尺幾格）。"""
    part, way = cut(v, q)
    _, part = np.unique(part, return_inverse=True)
    part, c = part.ravel(), v[q]
    flat = np.stack([(c * k[way][:, None]).sum(-1) for k in frames()[:2]], -1)                          # F×4×2，公尺
    order = np.argsort(part, kind="stable")
    turns = np.radians(np.arange(0, 90, 6))
    wide, tall = np.zeros(part.max() + 1), np.zeros(part.max() + 1)
    for i, f in enumerate(np.split(order, np.flatnonzero(np.diff(part[order])) + 1)):                    # 每一片轉到方框最小的角度，躺著放
        p = flat[f].reshape(-1, 2)
        box = np.stack([np.ptp(p @ [math.cos(t), math.sin(t)]) * np.ptp(p @ [-math.sin(t), math.cos(t)]) for t in turns])
        t = turns[box.argmin()]
        p = p @ np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])
        if np.ptp(p[:, 0]) < np.ptp(p[:, 1]):
            p = np.stack([p[:, 1], -p[:, 0]], 1)
        p -= p.min(0)
        flat[f], (wide[i], tall[i]) = p.reshape(-1, 4, 2), p.max(0)
    fits = lambda k: shelves(np.ceil(wide * k) + 1 + 2 * PAD, np.ceil(tall * k) + 1 + 2 * PAD, size)     # noqa: E731
    lo, hi, best = 0.0, size / math.sqrt(float((wide * tall).sum())), None
    for _ in range(14):                                                                                  # 能多細就多細
        k = (lo + hi) / 2
        at = fits(k)
        lo, hi, best = (k, hi, (at, k)) if at is not None else (lo, k, best)
    if best is None:
        raise ValueError(f"切成 {len(wide)} 片，一張 {size}×{size} 的貼圖放不下")
    return (best[0][part][:, None] + PAD + .5 + flat * best[1]).astype(np.float32), best[1]


def bake(v: np.ndarray, q: np.ndarray, uv: np.ndarray, size: int, color, once: int = 1_500_000) -> tuple[np.ndarray, np.ndarray]:
    """（貼圖, 哪些格子有皮）。color(位置, 哪三個頂點, 各佔多少) → 顏色。片的外面多抹 PAD 格。"""
    out, on = np.zeros((size, size, 3), np.float32), np.zeros((size, size), bool)
    tri, at = (np.concatenate([a[:, [0, 1, 2]], a[:, [0, 2, 3]]]) for a in (q, uv.astype(np.float64)))
    lo, hi = np.ceil(at.min(1) - .5 - 1e-3).astype(int), np.floor(at.max(1) - .5 + 1e-3).astype(int)
    wide, tall = np.maximum(hi - lo + 1, 0).T
    e, f = at[:, 1] - at[:, 0], at[:, 2] - at[:, 0]
    area = e[:, 0] * f[:, 1] - e[:, 1] * f[:, 0]
    many = wide * tall * (np.abs(area) > 1e-9)
    for t in np.split(np.arange(len(tri)), np.searchsorted(np.cumsum(many), np.arange(once, many.sum(), once))):
        n = many[t]
        t, k = np.repeat(t, n), np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
        x, y = lo[t, 0] + k % np.maximum(wide[t], 1), lo[t, 1] + k // np.maximum(wide[t], 1)
        dx, dy = x + .5 - at[t, 0, 0], y + .5 - at[t, 0, 1]
        b, c = (dx * f[t, 1] - dy * f[t, 0]) / area[t], (dy * e[t, 0] - dx * e[t, 1]) / area[t]
        go = (b > -1e-4) & (c > -1e-4) & (b + c < 1 + 1e-4)
        t, x, y, b, c = (a[go] for a in (t, x, y, b, c))
        if len(t):
            w = np.stack([1 - b - c, b, c], 1).astype(np.float32)
            out[y, x], on[y, x] = color((v[tri[t]] * w[..., None]).sum(1), tri[t], w), True
    has = on.copy()
    for _ in range(PAD):
        y, x = np.nonzero(pool(has, 1) & ~has)
        total, some = 0, 0
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                i, j = np.clip(y + dy, 0, size - 1), np.clip(x + dx, 0, size - 1)
                total, some = total + out[i, j] * has[i, j, None], some + has[i, j]
        out[y, x], has[y, x] = total / some[:, None], True
    return out, on


def ask(skin: Skin, views: list[View], p: np.ndarray, n: np.ndarray, per: float, old: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """一疊圖說這些點是什麼顏色、說得多清楚（0 到 1）。"""
    color, sure, has = skin.shade(views, p, n, per, old)
    return color, np.where(has, np.clip((sure / max(v.rank for v in views) - .05) / .3, 1e-3, 1), 0).astype(np.float32)


def over(low: tuple | None, top: tuple, off=0) -> tuple[np.ndarray, np.ndarray]:
    """上面那一疊看不清楚的地方，慢慢換成下面那一疊。off：下面那一疊先調這麼多。"""
    if low is None:
        return top
    (c, much), (c1, w) = low, top
    under = (1 - w) * much
    return ((c + off) * under[:, None] + c1 * w[:, None]) / np.maximum(w + under, 1e-9)[:, None], w + under


def nearby(a: np.ndarray, sure: np.ndarray, line: np.ndarray) -> np.ndarray:
    """每個頂點四周看得清楚的數字：先看很近的，沒有再往外找。"""
    a = np.concatenate([a * sure[:, None], sure[:, None]], 1)
    known = a[:, -1] > .3
    near = np.where(known[:, None], a[:, :-1] / np.maximum(a[:, -1:], 1e-6), 0)
    for _ in range(200):
        if known.all():
            break
        a = even(np.where(known[:, None], np.concatenate([near, np.ones((len(a), 1), np.float32)], 1), 0), line)
        new = ~known & (a[:, -1] > 0)
        if not new.any():
            break
        near[new], known = a[new, :-1] / a[new, -1:], known | new
    return near


class Paint:
    """皮上的一點是什麼顏色。

    layers 跟 few_geo.photo 的一樣：顏色先從最前面那一疊（照片、近照）拿，那一疊看不清楚的地方慢慢換成後面那一疊。
    兩疊的顏色在接縫旁邊差一點點，就在頂點上算出要調多少、順著網格抹開，離接縫越遠調越少。
    哪一疊都看不清楚的（腋下、下巴底下），用旁邊看得清楚的顏色。
    """

    def __init__(self, skin: Skin, layers: list[list[View]], v: np.ndarray, q: np.ndarray):
        self.skin, self.per, self.n, self.old, self.layers = skin, 1 / skin.cell, facing(v, q)[1], v, [k for k in layers if k][::-1]          # 由後面往前面疊
        line, spread = sides(q), max(8, round((.025 / skin.cell) ** 2 / 2))                              # 抹開大約 2.5 公分
        self.off, got = [], None
        for views in self.layers:
            c1, w = top = ask(skin, views, v, self.n, self.per, v)
            if got is None:
                got = top
                continue
            c, much = got
            both = np.minimum(w, much) * np.exp(-(np.abs(c1 - c).max(1) / SAME) ** 2)                    # 差太多的是兩樣東西（頭髮和臉），不調
            a = np.concatenate([(c1 - c) * both[:, None], both[:, None]], 1)
            for _ in range(spread):
                a = even(a, line)
            self.off.append(a[:, :3] / np.maximum(a[:, 3:], .05))
            got = over(got, top, self.off[-1])
        self.near = nearby(got[0], np.clip(got[1], 0, 1) ** 2, line)

    def moved(self, grow, v: np.ndarray, q: np.ndarray, old: np.ndarray) -> "Paint":
        """網格切細、做了起伏以後，同樣的顏色搬過去。old 是頂點做起伏之前的位置。"""
        new = copy.copy(self)
        new.n, new.old, new.off, new.near = facing(v, q)[1], old, [grow(a) for a in self.off], grow(self.near)
        return new

    def look(self, p: np.ndarray, corner: np.ndarray, w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """（顏色, 看得多清楚）。p 在哪三個頂點中間、各佔多少。"""
        at = lambda a: (a[corner] * w[..., None]).sum(1)                                                 # noqa: E731
        got, n, old = None, unit(at(self.n)), at(self.old)
        for views, off in zip(self.layers, [None, *self.off]):
            got = over(got, ask(self.skin, views, p, n, self.per, old), 0 if off is None else at(off))
        return got

    def here(self, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """每個頂點的（顏色, 看得多清楚）。"""
        return self.look(v, np.repeat(np.arange(len(v))[:, None], 3, 1), np.tile(np.float32([1, 0, 0]), (len(v), 1)))

    def __call__(self, p: np.ndarray, corner: np.ndarray, w: np.ndarray) -> np.ndarray:
        c, much = self.look(p, corner, w)
        k = np.clip(much / .3, 0, 1)[:, None]
        return np.clip(c * k + (self.near[corner] * w[..., None]).sum(1) * (1 - k), 0, 1)


def swap(skin: Skin, layers: list[list[View]], images: dict) -> list[list[View]]:
    """每張圖的顏色換成別的（images：{圖的名字: 做出那張圖的函式}）。沒有的就不放。"""
    got = [[skin.dress(k, images[k.name](k)) for k in views if k.name in images] for views in layers]
    return [k for k in got if k]


def kinds(skin: Skin, layers: list[list[View]], v: np.ndarray, q: np.ndarray, old: np.ndarray, zones: dict) -> np.ndarray:
    """每個頂點是 KINDS 的第幾種。每張圖各自分好區（zones：{圖的名字: 每個像素是第幾種，都不是的是 255}），跟顏色一樣接起來，哪一種多就算哪一種。"""
    n, line, votes = facing(v, q)[1], sides(q), []
    for some in ((0, 1, 2), (3, 4, 9)):
        got = None
        for views in swap(skin, layers, {k: lambda _, z=z, some=some: np.stack([z == i for i in some], -1) for k, z in zones.items()})[::-1]:
            got = over(got, ask(skin, views, v, n, 1 / skin.cell, old))
        votes.append(got)
    a = nearby(np.concatenate([c for c, _ in votes], 1), np.clip(votes[0][1], 0, 1), line)
    for _ in range(3):                                                                                  # 邊界上零星認錯的幾點，聽旁邊的
        a = (a + even(a, line)) / 2
    return a.argmax(1).astype(np.uint8)


def make(skin: Skin, layers: list[list[View]], size: int = 4096, ways: dict | None = None, zones: dict | None = None) -> dict:
    """皮 → {"v": 頂點, "q": 四邊形（第四個角跟第三個一樣的是三角形）, "kind": 每個頂點是哪一種, "sheet": 每個面用 SHEETS 的哪一張貼圖,
    "uv": 貼圖座標（F×4×2，0 到 1，直軸往下）, "color": 兩張貼圖（0 到 1；沒有面用到的是 None）, "per": 各是一公尺幾格, "rgb": 頂點的顏色, "old": 頂點做起伏之前在哪裡}。

    ways 是每張圖的法線：{圖的名字: 跟 image 一樣大，每個像素朝哪裡（那台相機的往右、往下、往前）}。有給就照它把起伏做出來。
    zones 是每張圖的分區，看 kinds()。沒給就不切細，全部放第一張貼圖。
    """
    v, q = whole(*surface(skin.lib.get(skin.far).reshape(skin.n), skin.lo, skin.cell))
    v = polish(skin, v, q)
    paint, bumps = Paint(skin, layers, v, q), Paint(skin, swap(skin, layers, {k: lambda view, a=a: (a @ view.cam.R + 1) / 2 for k, a in ways.items()}), v, q) if ways else None
    steps, first = [], kinds(skin, layers, v, q, v, zones) if zones else np.zeros(len(v), np.uint8)
    for level in range(max(FINER.values()) if zones else 0):
        on = np.isin(first, [KINDS.index(k) for k, many in FINER.items() if many > level]).astype(np.float32)
        for step in steps:
            on = step(on)
        q, step = split(len(v), q, (on[q] > .99).all(1))
        v, steps = step(v), [*steps, step]

    def grow(a):
        for step in steps:
            a = step(a)
        return a
    v = old = onto(skin, v) if steps else v
    if ways:
        c, much = bumps.moved(grow, v, q, old).here(v)
        v = relief(v, q, unit(c * 2 - 1), np.clip(much / .3, 0, 1))
    kind = kinds(skin, layers, v, q, old, zones) if zones else first
    paint = paint.moved(grow, v, q, old)
    out = {"v": v, "q": q, "kind": kind, "uv": np.zeros((len(q), 4, 2), np.float32), "color": [], "per": [], "old": old,
           "sheet": np.isin(np.sort(kind[q], 1)[:, 1], [KINDS.index(k) for k in SHEETS["rest"]]).astype(np.uint8)}
    c, much = paint.here(v)
    k = np.clip(much / .3, 0, 1)[:, None]
    out["rgb"] = np.clip(c * k + paint.near * (1 - k), 0, 1).astype(np.float32)
    for s in range(len(SHEETS)):
        on = out["sheet"] == s
        uv, paint.per = unwrap(v, q[on], size) if on.any() else (None, 0.0)
        out["per"].append(paint.per)
        out["color"].append(bake(v, q[on], uv, size, paint)[0] if on.any() else None)
        out["uv"][on] = uv / size if on.any() else 0
    return out


def understand(views: list[View], models: Path, work: Path, say=print) -> list[dict]:
    """每張圖看懂了什麼（read_net.py）：分區、308 個點、法線。要用顯卡。"""
    from PIL import Image
    import read_net
    jobs = [{"圖": str(work / f"{i:02d}.png")} for i in range(len(views))]
    for j, v in zip(jobs, views):
        Image.fromarray((np.clip(np.dstack([v.image, v.alpha]), 0, 1) * 255 + .5).astype(np.uint8)).save(j["圖"], compress_level=1)
    return read_net.read(jobs, lambda kind: read_net.Net(kind, models), say)


def named(views: list[View], got: list[dict]) -> tuple[dict, dict]:
    """看懂的東西照圖的名字排好 → make() 要的 (ways, zones)。"""
    return {v.name: r["normal"] * np.array([1, -1, -1], np.float32) / 127 for v, r in zip(views, got)}, {v.name: zoned(r["parts"]) for v, r in zip(views, got)}


def zoned(parts: np.ndarray) -> np.ndarray:
    """read_net 的 29 種 → KINDS 的第幾種，都不是的是 255。"""
    from read_net import CLASSES, ZONES
    table = np.full(len(CLASSES), 255, np.uint8)
    for i, k in enumerate(KINDS):
        table[ZONES[k]] = i
    return table[parts]


def head(q: np.ndarray, kind: np.ndarray) -> np.ndarray:
    """哪些頂點是頭、脖子、頭髮。零星認錯的不算，只看最大的一塊。"""
    on, line = kind <= 1, sides(q)
    if not on.any():
        return on
    line = line[on[line].all(1)]
    of = groups(*line.T, len(kind))
    return on & (of == np.bincount(of[on]).argmax())


def lighting(lit: np.ndarray, color: np.ndarray, kind: np.ndarray, seen: np.ndarray, out: Path, say=print) -> np.ndarray:
    """解出照片的光，寫成 light.json（數字）和 environment.hdr（Blender 的環境光）。皮膚露得太少就當成四面八方一樣亮。"""
    import light_fit
    import relight
    skin = np.isin(kind, [KINDS.index(k) for k in ("臉", "手", "身體皮膚")])
    try:
        lamp, tone = relight.lamps(lit, relight.to_linear(color), np.where(skin, kind.astype(int), -1), seen)
        report = {"膚色": {KINDS[k]: [round(v, 4) for v in c] for k, c in tone.items()}}
    except ValueError as e:
        lamp, report = np.full(relight.LAMPS, 4 * relight.BRIGHT / relight.LAMPS), {"膚色": {}, "原因": str(e)}
        say(f"{e}，當成四面八方一樣亮")
    rgb = np.repeat(lamp[:, None], 3, 1)
    light_fit.save(out / "light.json", rgb, report)
    light_fit.write_hdr(out / "environment.hdr", light_fit.environment(rgb, size=(256, 128), gain=math.pi))
    say("照片的光估好了：" + "；".join(f"{k}本來的顏色 " + "、".join(f"{v:.2f}" for v in c) for k, c in report["膚色"].items()))
    return lamp


def write(skin: Skin, clear: list[View], layers: list[list[View]], real: list[View], ways: dict, zones: dict, size: int, out: Path, say=print) -> None:
    """皮 → 資料夾裡的 person.npz（網格）、skin.png 和 rest.png（拿掉光的貼圖）、*_photo.png（沒拿掉的）、light.json、environment.hdr。"""
    import hair
    import relight
    from PIL import Image
    g = make(skin, layers, size, ways, zones)
    v, q, old, n = g["v"], g["q"], g.pop("old"), facing(g["v"], g["q"])[1]
    say(f"網格好了：身體一格 {skin.cell * 1000:.1f} 公釐，{len(v):,} 點、{len(q):,} 面；貼圖一格：" + "、".join(f"{'皮膚' if s == 'skin' else '其他'} {1000 / k:.2f} 公釐" for s, k in zip(SHEETS, g["per"]) if k))
    c, seen = ask(skin, real, v, n, 1 / skin.cell, old)
    g["seen"] = np.stack([ask(skin, [r], v, n, 1 / skin.cell, old)[1] for r in real], 1) if len(real) > 1 else seen[:, None]
    lit = relight.sky(skin, old, n)
    light = np.maximum(lit @ lighting(lit, c, g["kind"], seen, out, say), relight.LEAST).astype(np.float32)
    for s, (name, color) in enumerate(zip(SHEETS, g.pop("color"))):
        on = g["sheet"] == s
        if color is not None:
            shade = bake(v, q[on], g["uv"][on] * size, size, lambda p, corner, w: np.repeat((light[corner] * w).sum(1)[:, None], 3, 1))[0][..., 0]
            for end, image in (("", relight.plain(color, shade)), ("_photo", color)):
                Image.fromarray((image * 255 + .5).astype(np.uint8)).save(out / f"{name}{end}.png", compress_level=1)
    g["light"], g["rgb"], g["size"] = light, relight.plain(g["rgb"], light), [size, size]
    g["flow"], g["clear"] = hair.flow(skin, clear, v, q, old, head(q, g["kind"]) & (g["kind"] == hair.HAIR))
    np.savez(out / "person.npz", **g)
    say("存好了")


def negatives(shots: list[tuple], out: Path) -> None:
    """真照片（去背）和拍它的相機，存成 photo_00.png… 和 cameras.txt：Blender 從同一台相機算一張來比。shots 是（照片, 透明度, 相機）。"""
    from PIL import Image

    import colmap_io
    out.mkdir(parents=True, exist_ok=True)
    cams, images = {}, []
    for i, (im, alpha, cam) in enumerate(shots):
        cam, name, im = cam.scaled(min(1.0, LONGEST / max(cam.w, cam.h))), f"photo_{i:02d}.png", im.convert("RGB")
        im.putalpha(Image.fromarray((np.clip(alpha, 0, 1) * 255 + .5).astype(np.uint8)).resize(im.size))
        im.resize((cam.w, cam.h), Image.LANCZOS).save(out / name, compress_level=1)
        cams[i + 1] = cam.pinhole()
        images.append({"id": i + 1, "camera_id": i + 1, "name": name, **cam.pose()})
    colmap_io.write_text(out, cams, images)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="補好角度的人做成一個網格，臉和手的格子比較細")
    ap.add_argument("--model", type=Path, required=True, help="few.py 記下來的 state.pkl")
    ap.add_argument("--read", type=Path, required=True, help="read_net.py 的模型資料夾")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--size", type=int, default=4096, help="貼圖一邊幾格")
    a = ap.parse_args(argv)
    import few
    from few_net import Nets
    began = time.monotonic()
    say = lambda t: print(f"[{time.monotonic() - began:4.0f} 秒] {t}", flush=True)                       # noqa: E731
    who = few.Around([], None)
    with open(a.model, "rb") as f:
        vars(who).update(pickle.load(f))
    clear = who.views + who.closeups()
    a.out.mkdir(parents=True, exist_ok=True)
    alphas = {s["name"]: s["alpha"] for s in who.shots}
    negatives([(im, alphas[name], cam) for name, im, cam in who.used], a.out / "photos")
    with tempfile.TemporaryDirectory(dir=a.out) as work:
        got = understand(clear, a.read, Path(work), say)
    ways, zones = named(clear, got)
    np.savez_compressed(a.out / "points.npz", names=[v.name for v in clear], points=np.stack([r["points"] for r in got]), sizes=[v.image.shape[1::-1] for v in clear])
    lo, hi = around(clear + who.rough)
    skin = Nets.skin(clear + who.rough, max(CELL, float(np.prod(hi - lo) / few.MOST) ** (1 / 3)), (lo, hi))
    write(skin, clear, who.layers(), who.real(), ways, zones, a.size, a.out, say)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
