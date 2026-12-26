"""頭髮：從圖上量髮絲往哪裡走，貼到網格上，沿著它長出一根一根的髮絲。只用 numpy 和 scipy，不用顯卡。

    grain()    一張圖上每個像素的紋路往哪裡走（亮暗一條一條的方向）
    flow()     每張圖看到的紋路放回皮上，合成每個頂點的髮絲方向
    strands()  從頭髮的表面撒點，順著方向往兩頭長，長到頭髮的邊界為止；旁邊的幾十根往同一根靠攏成一撮，髮尾長短不齊
    tint()     每個點在貼圖上是什麼顏色

    hair.py --mesh gen/mesh/person.npz --out gen/mesh/hair.npz [--many 90000]

量得到的皮是頭髮最外面那一層。髮絲大多長在這一層底下幾公釐，越靠外越密，少數幾根飛散出來。
方向分不出頭尾（一條線從哪一頭看都一樣）：翻過頭頂、兩頭都垂下去的，在最高的地方分成兩根；比較高的那一端當作髮根。
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

import numpy as np

from few_geo import Skin, View, blur, shrink
from mesh import KINDS, SHEETS, ask, bake, even, facing, sides, unit

HAIR = KINDS.index("頭髮")
THREAD, BUNDLE = 1.2, 5.0       # 像素。算亮暗變化前先抹平多少（雜訊）、一小撮髮絲多寬（這麼大一塊用同一個方向）
MANY = 90_000                   # 長幾根
STEP = 0.004                    # 公尺。一步走多遠，髮絲就是這麼長的一節一節
THIN = 2                        # 每幾個點留一個
LONGEST = 0.5                   # 公尺。從一點往一頭最多走多遠。要走得到頭髮的邊界，才知道這一根有沒有翻過頭頂
BEND = 0.5                      # 下一步跟這一步夾角的餘弦低於這個值就停：到了分線或髮尾打結的地方
OVER = 0.07                     # 公尺。兩頭都比最高的地方低這麼多，就是翻過頭頂了，要分開。額頭往後梳的只往上走 5、6 公分，不分
DEEP = 0.003, 0.010             # 公尺。長在皮底下多深：平均、最深
LIFT = 0.025, 0.003, 0.012      # 幾成的髮絲飛散出來；髮尾離開頭髮多遠（公尺，最少和最多）
LOCK = 0.008, 0.12, 0.7         # 公尺。髮尾一撮大約多寬、從離髮尾多遠開始收攏；最多往中間靠幾成
RAGGED = 0.006, 0.012, 0.030    # 公尺。髮尾：平均剪短多少、平均多長出去多少、最多多長出去多少
WAVY = 0.0005                   # 公尺。每一根自己左右飄多少，才不會像梳子梳過
THICK = 0.00004                 # 公尺。髮絲的半徑（真的頭髮是 0.03 到 0.05 公釐）


def grain(image: np.ndarray, alpha: np.ndarray, thread: float = THREAD, bundle: float = BUNDLE) -> np.ndarray:
    """（兩倍角的餘弦, 兩倍角的正弦, 有多清楚 0 到 1），跟圖一樣大。角度從畫面的右邊往下量。

    用兩倍角，因為線沒有頭尾：往上和往下是同一個方向，兩倍以後就一樣，才能平均。
    """
    on = shrink((alpha > .5).astype(np.float32), 2).astype(np.float32)
    much = blur((alpha > .5).astype(np.float32), 4 * bundle)
    g = image.mean(-1) * (alpha > .5)
    g = blur(g, thread) - np.where(much > .02, blur(g, 4 * bundle) / np.maximum(much, .02), 0) * blur((alpha > .5).astype(np.float32), thread)          # 大片的明暗（反光）不算紋路
    y, x = np.gradient(g)
    x, y = x * on, y * on
    a, b, both = blur(x * x - y * y, bundle), blur(2 * x * y, bundle), blur(x * x + y * y, bundle)
    size = np.hypot(a, b)
    clear = size / np.maximum(both, 1e-9) * np.clip(both / (.0012 ** 2) - .3, 0, 1)                      # 紋路跟明暗變化最大的方向垂直；幾乎沒有變化的地方說不準
    return np.stack([-a / np.maximum(size, 1e-12), -b / np.maximum(size, 1e-12), clear], -1).astype(np.float32)


def flow(skin: Skin, views: list[View], v: np.ndarray, q: np.ndarray, old: np.ndarray, on: np.ndarray, rounds: int = 6) -> tuple[np.ndarray, np.ndarray]:
    """（每個頂點的髮絲往哪裡走, 說得多準 0 到 1）。on 是哪些頂點是頭髮。照片說話比補出來的大聲。"""
    n, line = facing(v, q)[1], sides(q)
    total, many = np.zeros((len(v), 6), np.float32), np.zeros(len(v), np.float32)
    a, b = np.triu_indices(3)
    for view in views:
        shown = skin.dress(view, grain(view.image, view.alpha) * (.5, .5, 1) + (.5, .5, 0))
        c, w = ask(skin, [shown], v, n, 1 / skin.cell, old)
        turn = np.arctan2(c[:, 1] * 2 - 1, c[:, 0] * 2 - 1) / 2
        flat = np.cos(turn)[:, None] * view.cam.R[0] + np.sin(turn)[:, None] * view.cam.R[1]              # 畫面上的方向 → 空間的方向，再貼到表面上
        t = unit(np.cross(n, np.cross(v - view.cam.eye, flat)))
        k = w * np.clip(c[:, 2], 0, 1) ** 2 * (4 if view.rank >= 1 else 1) * on
        total, many = total + t[:, a] * t[:, b] * k[:, None], many + k
    keep = line[on[line].all(1)]
    for _ in range(rounds):                                                                              # 跟旁邊的頭髮平均，方向才連得起來
        total = (total + even(total, keep)) / 2
    known = many > .02
    for _ in range(400):                                                                                 # 沒有一張看得清楚的地方，從旁邊接過去
        if known[on].all():
            break
        m = even(np.where(known[:, None], total, 0), keep)
        new = on & ~known & (np.abs(m).sum(1) > 0)
        if not new.any():
            break
        total[new], known = m[new], known | new
    T = np.zeros((len(v), 3, 3), np.float32)
    T[:, a, b] = T[:, b, a] = total
    T[~on] = 0
    size, way = np.linalg.eigh(T + 1e-12 * np.eye(3))
    t = way[:, :, 2] - (way[:, :, 2] * n).sum(1, keepdims=True) * n
    return unit(t) * on[:, None], np.where(on, (size[:, 2] - size[:, 1]) / np.maximum(size[:, 2], 1e-12), 0).astype(np.float32)


def _walk(tree, p: np.ndarray, d: np.ndarray, v: np.ndarray, n: np.ndarray, t: np.ndarray, near: float, steps: int) -> list[tuple]:
    """從 p 往 d 一步一步走，每一步都貼回表面。回傳每一步的（還在走的是哪幾根, 位置, 最近的頂點）。"""
    go, out = np.arange(len(p)), []
    for _ in range(steps):
        p = p + STEP * d
        far, i = tree.query(p, workers=-1)
        p = p - ((p - v[i]) * n[i]).sum(1, keepdims=True) * n[i]
        new = t[i] * np.where((t[i] * d).sum(1) < 0, -1, 1)[:, None]
        ok = (far < near) & ((new * d).sum(1) > BEND)
        go, p, d, i = go[ok], p[ok], unit(new[ok] + .5 * d[ok]), i[ok]
        if not len(go):
            break
        out.append((go, p, i))
    return out


def _locked(points: np.ndarray, who: np.ndarray, sizes: np.ndarray, rng) -> np.ndarray:
    """髮尾靠近的幾十根是一撮：越到髮尾越往帶頭的那一根靠，撮跟撮之間才有縫。"""
    from scipy.spatial import cKDTree
    last, many = np.cumsum(sizes) - 1, len(sizes)
    tip = points[last]
    lead = np.unique(np.floor((tip + rng.uniform(0, LOCK[0], 3)) / LOCK[0]).astype(int), axis=0, return_index=True)[1]                   # 每一小格髮尾挑一根帶頭
    mine = lead[cKDTree(tip[lead]).query(tip, workers=-1)[1]]
    left = last[who] - np.arange(len(points))                                                            # 離髮尾還有幾步
    aim = last[mine][who] - left
    ok = left < sizes[mine][who]
    gap = points[np.where(ok, aim, 0)] - points
    ok &= np.linalg.norm(gap, axis=1) < 3 * LOCK[0]
    pull = LOCK[2] * rng.uniform(.2, 1, many)[who] * np.clip(1 - left * STEP / LOCK[1], 0, 1) ** 1.5 * ok
    return points + gap * pull[:, None]


def _ragged(points: np.ndarray, at: np.ndarray, sizes: np.ndarray, body: tuple, hair: np.ndarray, rng) -> tuple:
    """髮尾長短不齊：每一根剪短一點，或順著往下多長一點。多長出去的不蓋在臉上，碰到衣服就貼在衣服外面。回傳（點, 頂點, 每根幾個點, 每根多長了幾個點）。"""
    from scipy.spatial import cKDTree
    v, n, kind = body
    many, first = len(sizes), np.cumsum(sizes) - sizes
    tip, before = first + sizes - 1, first + np.maximum(sizes - 4, 0)
    p, d, tree = points[tip], unit(points[tip] - points[before]), cKDTree(v)
    long = (rng.random(many) < .5) & (sizes > 6) & (d[:, 1] > .2)                                        # 往下長的才會垂出去
    less = np.where(long, 0, np.minimum((rng.exponential(RAGGED[0], many) / STEP).astype(int), np.maximum(sizes - 6, 0)))
    want, more, extra = np.where(long, np.minimum(rng.exponential(RAGGED[1], many), RAGGED[2]) / STEP, 0).astype(int), np.zeros(many, int), []
    for k in range(int(want.max(initial=0))):
        go = np.flatnonzero((want > k) & (more == k))
        d[go] = unit(d[go] + .12 * np.array([0, 1, 0]))
        new = p[go] + STEP * d[go]
        near = tree.query(new, workers=-1)[1]
        off = new - v[near]
        high = (off * n[near]).sum(1)
        new += n[near] * np.where((high < .0015) & (np.linalg.norm(off, axis=1) < .02), .0015 - high, 0)[:, None]
        ok = ~(np.isin(kind[near], [KINDS.index("臉"), KINDS.index("身體皮膚")]) & (high < .01))
        go = go[ok]
        extra.append((go, new[ok]))
        p[go], more[go] = new[ok], k + 1
    keep = np.arange(len(points)) - np.repeat(first, sizes) < np.repeat(sizes - less, sizes)
    who = np.concatenate([np.repeat(np.arange(many), sizes)[keep], *(g for g, _ in extra)])
    order = np.argsort(who, kind="stable")                                                               # 接在各自的髮尾後面
    return np.concatenate([points[keep], *(x for _, x in extra)])[order], np.concatenate([at[keep], *(at[tip[g]] for g, _ in extra)])[order], sizes - less + more, more


def tint(g: dict, image: np.ndarray, points: np.ndarray) -> np.ndarray:
    """每個點在貼圖上是什麼顏色：找頭髮表面上離它最近的那一格。頂點的顏色兩公釐才一個，髮絲的亮暗會不見。"""
    from scipy.spatial import cKDTree
    on, size = (np.sort(g["kind"][g["q"]], 1)[:, 1] == HAIR) & (g["sheet"] == list(SHEETS).index("rest")), len(image)
    where, has = bake(g["v"], g["q"][on], g["uv"][on] * size, size, lambda p, corner, w: p)
    return image[has][cKDTree(where[has]).query(points, workers=-1)[1]]


def strands(v: np.ndarray, q: np.ndarray, kind: np.ndarray, t: np.ndarray, many: int = MANY, seed: int = 1) -> dict:
    """{"sizes": 每一根幾個點, "points": 全部的點接在一起（髮根在前）, "at": 每個點旁邊是網格的哪個頂點, "radius": 每個點多粗}。"""
    from scipy.spatial import cKDTree
    rng, n = np.random.default_rng(seed), facing(v, q)[1]
    hair = np.flatnonzero(kind == HAIR)
    if len(hair) < 50:
        return {"sizes": np.zeros(0, np.int32), "points": np.zeros((0, 3), np.float32), "at": np.zeros(0, np.int32), "radius": np.zeros(0, np.float32)}
    line = sides(q)
    line = line[(kind[line] == HAIR).all(1)]                                                             # 臉的網格比頭髮細，不能一起算
    gap = float(np.median(np.linalg.norm(v[line[:, 0]] - v[line[:, 1]], axis=1)))
    tree, hn, ht, hv = cKDTree(v[hair]), n[hair], t[hair], v[hair]
    start = rng.integers(0, len(hair), many)
    p = hv[start] + unit(np.cross(hn[start], ht[start])) * rng.uniform(-gap, gap, (many, 1))
    ends = [_walk(tree, p, s * ht[start], hv, hn, ht, 2.5 * gap, int(LONGEST / STEP)) for s in (1, -1)]
    who = np.concatenate([*(g for g, _, _ in ends[0]), np.arange(many), *(g for g, _, _ in ends[1])])
    turn = np.concatenate([*(np.full(len(g), k + 1) for k, (g, _, _) in enumerate(ends[0])), np.zeros(many, int), *(np.full(len(g), -k - 1) for k, (g, _, _) in enumerate(ends[1]))])
    points = np.concatenate([*(x for _, x, _ in ends[0]), p, *(x for _, x, _ in ends[1])])
    at = np.concatenate([*(i for _, _, i in ends[0]), start, *(i for _, _, i in ends[1])])
    order = np.lexsort((turn, who))
    who, points, at = who[order], points[order], at[order]
    count = lambda who: (lambda n: (n, np.cumsum(n) - n, np.cumsum(n) - 1))(np.bincount(who))            # noqa: E731
    y, (sizes, first, last) = points[:, 1], count(who)                                                   # y 往下
    top = np.lexsort((y, who))[first]
    split = (y[first] - y[top] > OVER) & (y[last] - y[top] > OVER)
    who = np.unique(2 * who + (split[who] & (np.arange(len(who)) > top[who])), return_inverse=True)[1].ravel()
    (sizes, first, last), many = count(who), int(who.max()) + 1
    back = np.repeat(y[last] < y[first], sizes)
    here = np.arange(len(who)) - np.repeat(first, sizes)
    pick = np.where(back, np.repeat(last, sizes) - here, np.arange(len(who)))
    points, at = points[pick], at[pick]
    points, at, sizes, more = _ragged(_locked(points, who, sizes, rng), at, sizes, (v, n, kind), hair, rng)
    who, here = np.repeat(np.arange(many), sizes), np.arange(len(points)) - np.repeat(np.cumsum(sizes) - sizes, sizes)
    s = here / np.maximum(np.repeat(sizes, sizes) - 1, 1)                                                # 從髮根 0 到髮尾 1
    each = lambda a: np.repeat(a, sizes)                                                                 # noqa: E731
    deep = np.minimum(rng.exponential(DEEP[0], many), DEEP[1])
    out = each(np.where(rng.random(many) < LIFT[0], rng.uniform(LIFT[1], LIFT[2], many), 0))
    down = each(deep) + (np.clip(1 - s * each(sizes) * STEP / .02, 0, 1) * DEEP[1] / 2)                   # 髮根那兩公分慢慢鑽進頭皮
    down = np.where(out > 0, np.minimum(down, .001) - out * s ** 1.5, down * np.where(each(more) > 0, np.clip((each(sizes - more) - 1 - here) / 6, 0, 1), 1))      # 長出頭髮外面的那一段不能再往裡面鑽
    side, run = unit(np.cross(hn[at], ht[at])), here * STEP
    wave = sum(each(rng.normal(0, 1, many)) * np.sin(2 * math.pi * run / each(rng.uniform(a, b, many)) + each(rng.uniform(0, 7, many))) for a, b in ((.02, .05), (.05, .12)))
    points = points - hn[at] * down[:, None] + side * (WAVY * wave * (.3 + s))[:, None]
    long = np.repeat(sizes >= 4, sizes) & ((here % THIN == 0) | (here == np.repeat(sizes, sizes) - 1))           # 走的時候一步 4 公釐才不會走歪，記下來的可以疏一點：Blender 會畫成平滑的曲線
    left = np.bincount(who[long], minlength=many)
    return {"sizes": left[left > 0].astype(np.int32), "points": points[long].astype(np.float32), "at": hair[at[long]].astype(np.int32),
            "radius": (THICK * np.clip((1 - s[long]) / .4, .15, 1) * each(rng.uniform(.7, 1.25, many))[long]).astype(np.float32)}


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="從網格上的方向長出髮絲")
    ap.add_argument("--mesh", type=Path, required=True, help="mesh.py 做的 person.npz")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--many", type=int, default=MANY)
    a = ap.parse_args(argv)
    began, texture = time.monotonic(), a.mesh.parent / "rest.png"
    with np.load(a.mesh) as z:
        g = {k: z[k] for k in z.files}
    got = strands(g["v"], g["q"], g["kind"], g["flow"], a.many)
    if texture.is_file() and len(got["sizes"]):
        from PIL import Image
        with Image.open(texture) as im:
            rgb = tint(g, np.asarray(im.convert("RGB"), np.float32) / 255, got["points"])
    else:
        rgb = g["rgb"][got["at"]]
    np.savez(a.out, sizes=got["sizes"], points=got["points"], radius=got["radius"], at=got["at"], rgb=rgb)
    print(f"{len(got['sizes']):,} 根髮絲、{len(got['points']):,} 個點，{time.monotonic() - began:.0f} 秒", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
