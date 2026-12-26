"""即時看模型：把做好的模型整理成手機瀏覽器也畫得動的小檔，順便算好「轉頭」和「換光」要用的資料。

    python live.py <工作資料夾> [--height 公尺]      # 讀 out/subject.ply、out/subject.json、head.json，寫 out/live/

網頁那一側是 live.js：每個點都在瀏覽器裡用顯卡畫，所以角度隨便轉、頭可以動、光可以換，不用回主機重算。

每個點多算四件事：
1. 表面朝哪邊、四周擋住多少光。點雲沒有面，所以把點照自己的大小灑進立體格子，再從很多方向往裡看：看得到的是空的，
   看不到的是人，兩者的交界就是表面。直接拿點的濃淡當表面不行，平滑的臉頰點又大又少，會坑坑巴巴。
2. 照片當時的光。皮膚的底色幾乎一樣，所以皮膚上的明暗就是光；先除掉它，換上去的光才不會跟原本的疊兩次。
3. 頭動的時候跟著動幾成。下巴以上整塊一起動，脖子慢慢減到領口為止；領子和衣服用顏色認出來，不跟著動。
4. 看不看得到。藏在身體裡面、哪個方向都看不到的點不放進去，檔案小很多。

長度單位一律是公尺，頭頂朝上，腳底是 0。只用 CPU。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage as ND

import crop
import locate
import splat_color

PIECE = 2048 * 48           # 一個檔放幾個點。分開放，畫面才會先出來再慢慢變清楚；斷線也只要重抓一塊。貼圖一列 2,048 個點，要是它的倍數
POINT = np.dtype([("p", "<u2", 3), ("n", "i1", 2), ("s", "u1", 3), ("a", "u1"), ("q", "i1", 4), ("c", "<u4"), ("w", "u1"), ("o", "u1"), ("l", "u1"), ("k", "u1")])      # 位置、表面方向、大小、不透明度、方向、顏色、跟著動、遮擋、原本多亮、像不像皮膚
SMALL = -11.5               # 點的大小（取對數）從這裡開始存；比這個還小的在畫面上看不到
TINT = (-0.25, 1.35)        # 顏色的範圍：半透明的點疊起來才是真的顏色，單一顆會超出 0 到 1
BODY, FACE, SHADE = 0.004, 0.0025, 0.006        # 立體格子的邊長：整個人、頭、算遮擋（公尺）
LOOK, LAMPS = 42, 64        # 從幾個方向看表面；從幾個方向算遮擋
HIDDEN = 0.01               # 從最看得到的方向也剩不到這麼多光的點，就是藏在裡面
FAINT = 1 / 255             # 不透明度比這個低的點存起來也是 0
PLAIN = 0.05                # 皮膚的明暗能被光解釋的比例低於這個，就當成光很平均
CHIN = 0.56                 # 量不出下巴時，下巴在臉的中心下面多少（臉方框的倍數）


def ease(a, b, v):
    """v 從 a 到 b 時，慢慢從 0 變成 1。"""
    t = np.clip((v - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def decode(v):
    """螢幕數值換成真正的亮度。"""
    v = np.asarray(v)
    return np.where(v <= 0.04045, v / 12.92, ((np.maximum(v, 0) + 0.055) / 1.055) ** 2.4)


def encode(v):
    """真正的亮度換成螢幕數值。"""
    v = np.asarray(v)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.maximum(v, 1e-9) ** (1 / 2.4) - 0.055)


# ── 擺正 ────────────────────────────────────────────────────────────

def upright(pts: np.ndarray, info: dict, height: float) -> dict:
    """訓練工具的點換成公尺、頭頂朝上、站在原點。"""
    turn, k = np.asarray(info["rotation"], float), height / info["size"][2]
    raw = np.stack([pts["x"], pts["y"], pts["z"]], 1).astype(float)
    lo, hi = (v * k for v in crop.extent(raw, turn))
    base = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
    q = np.stack([pts[f"rot_{i}"] for i in range(4)], 1).astype(np.float32)
    q /= np.linalg.norm(q, axis=1, keepdims=True) + 1e-12
    w, x, y, z = q.T
    axes = np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y), 2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x), 2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], 1).reshape(-1, 3, 3)
    a, bx, by, bz = _quat(turn)
    spun = np.stack([a * w - bx * x - by * y - bz * z, a * x + bx * w + by * z - bz * y, a * y - bx * z + by * w + bz * x, a * z + bx * y - by * x + bz * w], 1)
    return {"位置": (raw @ turn.T * k - base).astype(np.float32), "大小": np.exp(np.stack([pts[f"scale_{i}"] for i in range(3)], 1).astype(np.float32)) * np.float32(k),
            "軸": np.einsum("ij,njk->nik", turn.astype(np.float32), axes), "方向": spun * np.where(spun[:, :1] < 0, -1, 1), "不透明": 1 / (1 + np.exp(-pts["opacity"].astype(np.float32))),
            "顏色": (0.5 + splat_color.C0 * np.stack([pts[f"f_dc_{i}"] for i in range(3)], 1)).astype(np.float32), "範圍": (lo - base, hi - base), "擺正": turn, "一單位": k, "原點": base}


def _quat(m: np.ndarray) -> np.ndarray:
    """旋轉矩陣換成四元數（w, x, y, z）。"""
    s = np.array([1 + m[0, 0] + m[1, 1] + m[2, 2], 1 + m[0, 0] - m[1, 1] - m[2, 2], 1 - m[0, 0] + m[1, 1] - m[2, 2], 1 - m[0, 0] - m[1, 1] + m[2, 2]])
    i = int(np.argmax(s))
    r = np.sqrt(s[i]) * 2
    a, b, c, d, e, f = m[2, 1] - m[1, 2], m[0, 2] - m[2, 0], m[1, 0] - m[0, 1], m[0, 1] + m[1, 0], m[0, 2] + m[2, 0], m[1, 2] + m[2, 1]
    return np.array([[r / 4, a / r, b / r, c / r], [a / r, r / 4, d / r, e / r], [b / r, d / r, r / 4, f / r], [c / r, e / r, f / r, r / 4]][i])


def stand(head: dict, u: dict) -> dict:
    """head.json 的位置換到擺正之後的公尺。"""
    at = lambda v: np.asarray(v, float) @ u["擺正"].T * u["一單位"] - u["原點"]                  # noqa: E731
    front = np.asarray(head["前"], float) @ u["擺正"].T
    front[2] = 0
    n = np.linalg.norm(front)
    return {"臉": at(head["臉"]), "中心": at(head["中心"]), "方框": float(head["方框"]) * u["一單位"], "前": front / n if n > 0.1 else np.zeros(3)}


# ── 表面 ────────────────────────────────────────────────────────────

def _spread(n: int) -> np.ndarray:
    """平均散開的 n 個方向。"""
    i = np.arange(n) + 0.5
    ph, th = np.arccos(1 - 2 * i / n), np.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(th) * np.sin(ph), np.sin(th) * np.sin(ph), np.cos(ph)], 1)


def _fog(u: dict, lo: np.ndarray, dim: np.ndarray, cell: float) -> np.ndarray:
    """每一格擋住多少光（光學厚度）。大的點照自己的形狀灑成很多小份，不然平滑的地方會有洞。"""
    x, s, rng = u["位置"], u["大小"], np.random.default_rng(0)
    big = np.sort(s, 1)
    area = 2 * np.pi * big[:, 1] * big[:, 2]
    use = np.nonzero(((x > lo - 0.03) & (x < lo + dim * cell + 0.03)).all(1) & (u["不透明"] > 0.004))[0]
    bits = np.clip(np.ceil(2 * area[use] / cell ** 2), 1, 64).astype(int)
    out = np.zeros(int(np.prod(dim)), np.float32)
    for part in np.array_split(np.arange(len(use)), max(1, int(bits.sum()) // 4_000_000)):
        j, m = np.repeat(use[part], bits[part]), np.repeat((u["不透明"] * area)[use[part]] / bits[part], bits[part])
        at = np.floor((x[j] + np.einsum("nij,nj->ni", u["軸"][j], rng.standard_normal((len(j), 3)).astype(np.float32) * s[j]) - lo) / cell).astype(int)
        ok = ((at >= 0) & (at < dim)).all(1)
        out += np.bincount(np.ravel_multi_index(at[ok].T, dim), m[ok], len(out)).astype(np.float32)
    return np.minimum(out.reshape(dim) / cell ** 2, 6)


def _through(fog: np.ndarray, d: np.ndarray) -> np.ndarray:
    """光從 d 那個方向照進來，走到每一格還剩多少。"""
    side = np.cross(d, np.eye(3)[np.argmin(np.abs(d))])
    side /= np.linalg.norm(side)
    A, dim = np.stack([-d, side, np.cross(d, side)]), np.array(fog.shape)
    mid = (dim - 1) / 2
    big = np.ceil((np.abs(A) @ (dim / 2) + 1) * 2).astype(int)
    to = (big - 1) / 2
    lined = ND.affine_transform(fog, A.T, mid - A.T @ to, tuple(big), order=1, mode="constant")
    left = np.exp(-(np.cumsum(lined, 0) - 0.5 * lined))
    return ND.affine_transform(left, A, to - A @ mid, tuple(dim), order=1, mode="nearest").astype(np.float32)


def _pick(field: np.ndarray, x: np.ndarray, lo: np.ndarray, cell: float) -> np.ndarray:
    return ND.map_coordinates(field, ((x - lo) / cell - 0.5).T, order=1, mode="nearest")


def _hands(dim: np.ndarray) -> int:
    """同時算幾個方向。格子斜著放要三份，每份最多是對角線的三次方：人的手張開、或場景比較大時一個方向就要將近 2 GB，八個一起會把電腦的記憶體吃光。"""
    one, spare = 12 * float(np.linalg.norm(dim)) ** 3 / 2 ** 30, locate.spare_memory_gb()
    return 4 if spare is None else int(np.clip(0.6 * spare / one, 1, 8))


def _open(u: dict, lo: np.ndarray, hi: np.ndarray, cell: float, ex) -> np.ndarray:
    """每一格從最看得到的方向看，還剩多少光：外面是 1，身體裡面是 0。"""
    dim = np.maximum(np.ceil((hi - lo) / cell).astype(int), 4)
    fog, best = _fog(u, lo, dim, cell), np.zeros(tuple(dim), np.float32)
    for got in ex.map(lambda d: _through(fog, d), _spread(LOOK)):
        np.maximum(best, got, out=best)
    return best


def surface(u: dict, fine: list[tuple]) -> dict:
    """每個點的表面方向、四周擋住多少光、看不看得到。fine：要算細一點的地方 [(中心, 半徑)]，頭用。"""
    x = u["位置"]
    lo, hi = u["範圍"][0] - 0.05, u["範圍"][1] + 0.05
    with ThreadPoolExecutor(_hands((hi - lo) / BODY)) as ex:
        seen = _open(u, lo, hi, BODY, ex)
        normal = np.stack([_pick(g, x, lo, BODY) for g in np.gradient(ND.gaussian_filter(seen, 1.3))], 1)
        clear = _pick(seen, x, lo, BODY)
        for mid, r in fine:
            a, b = np.asarray(mid) - r, np.asarray(mid) + r
            near = ((x > a + 0.015) & (x < b - 0.015)).all(1)
            if near.any():
                part = _open(u, a, b, FACE, ex)
                normal[near] = np.stack([_pick(g, x[near], a, FACE) for g in np.gradient(ND.gaussian_filter(part, 1.3))], 1)
        normal /= np.linalg.norm(normal, axis=1, keepdims=True) + 1e-9
        out, found = np.zeros(len(x), np.float32), np.zeros(len(x), bool)
        for t in np.arange(0, 0.034, 0.004):                                          # 往外走到真的在外面為止，不然埋在表面底下的點會把自己算成被擋住
            free = _pick(seen, x + normal * t, lo, BODY) > 0.5
            out[free & ~found] = t
            found |= free
        out[~found] = 0.034
        off, dim = x + normal * (out[:, None] + 0.01), np.maximum(np.ceil((hi - lo) / SHADE).astype(int), 4)
        fog, lamps = _fog(u, lo, dim, SHADE), _spread(LAMPS)

        def one(d):
            c = np.maximum(normal @ d.astype(np.float32), 0)
            return _pick(_through(fog, d), off, lo, SHADE) * c, c
        got = list(ex.map(one, lamps))
    shade = sum(a for a, _ in got) / np.maximum(sum(b for _, b in got), 1e-6)
    return {"法線": normal.astype(np.float32), "遮擋": np.clip(shade, 0, 1).astype(np.float32), "看得到": clear > HIDDEN}


# ── 照片當時的光 ────────────────────────────────────────────────────

def _waves(n: np.ndarray) -> np.ndarray:
    """光從四面八方來的時候，朝 n 的面有多亮，用這 9 個慢慢變的函數就夠描述。"""
    x, y, z = n.T
    return np.stack([np.ones(len(n)), y, z, x, x * y, y * z, 3 * z * z - 1, x * z, x * x - y * y], 1)


def old_light(u: dict, h: dict | None, s: dict) -> dict:
    """每個點在照片裡被照得多亮（平均是 1）、像不像皮膚。找不到臉，或皮膚上的明暗跟方向無關時，都當成 1。"""
    n = len(u["位置"])
    flat = {"亮度": np.ones(n, np.float32), "皮膚": np.zeros(n, np.float32), "解釋": 0.0}
    if h is None or not h["前"].any():
        return flat
    rgb, al, x = decode(np.clip(u["顏色"], 0, 1)), u["不透明"], u["位置"]
    log = np.log(np.maximum(rgb, 1e-4))
    hue, far = np.stack([log[:, 0] - log[:, 1], log[:, 1] - log[:, 2]], 1), np.linalg.norm(x - h["臉"], axis=1)
    fair = (al > 0.03) & (rgb.max(1) < 0.99)
    core = fair & (far < 0.45 * h["方框"]) & ((x - h["臉"]) @ h["前"] > -0.25 * h["方框"]) & (rgb[:, 1] > 0.05)
    if core.sum() < 100:
        return flat
    tone, bright = np.median(hue[core], 0), np.median(log[core, 1])
    skin = np.exp(-0.5 * (((hue - tone) / (0.22, 0.2)) ** 2).sum(1)) * np.exp(-0.5 * np.minimum(log[:, 1] - bright, 0) ** 2)
    use = fair & (skin > 0.5) & (np.linalg.norm(x - h["中心"], axis=1) < h["方框"]) & (s["遮擋"] > 0.3)
    if use.sum() < 100:
        return {**flat, "皮膚": skin.astype(np.float32)}
    y, w = rgb[use] @ np.array([0.2126, 0.7152, 0.0722]), al[use].astype(float)
    mean = np.average(y, weights=w)
    spread, best = np.average((y - mean) ** 2, weights=w), None
    for power in (0, 0.5, 1):                                                         # 遮擋要算幾成，看哪一種最說得通
        A = _waves(s["法線"][use]) * s["遮擋"][use][:, None] ** power
        c = np.linalg.solve((A * w[:, None]).T @ A + np.diag([0] + [0.01] * 3 + [0.03] * 5) * w.sum(), (A * w[:, None]).T @ y)
        r = 1 - np.average((y - A @ c) ** 2, weights=w) / max(spread, 1e-12)
        if best is None or r > best[0]:
            best = r, power, c
    r, power, c = best
    if r < PLAIN or spread < (0.02 * mean) ** 2:
        return {"亮度": flat["亮度"], "皮膚": skin.astype(np.float32), "解釋": round(float(max(r, 0)), 3)}
    lit = (_waves(s["法線"]) * s["遮擋"][:, None] ** power) @ c / mean
    return {"亮度": np.clip(lit, 0.35, 1.8).astype(np.float32), "皮膚": skin.astype(np.float32), "解釋": round(float(r), 3)}


# ── 轉頭 ────────────────────────────────────────────────────────────

def _chin(x: np.ndarray, solid: np.ndarray, h: dict) -> float:
    """下巴的高度：從臉的中心沿著正中間往下走，表面突然往後縮的地方。量不出來就用比例。"""
    f, box, rel = h["前"], h["方框"], x - h["臉"]
    strip = solid & (np.abs(rel @ np.array([-f[1], f[0], 0])) < 0.07 * box) & (np.linalg.norm(rel[:, :2], axis=1) < 1.2 * box)
    down = np.arange(0.3, 0.92, 0.02) * box
    ahead = np.full(len(down), np.nan)
    for i, z in enumerate(down):
        q = strip & (np.abs(rel[:, 2] + z) < 0.02 * box)
        if q.sum() > 8:
            ahead[i] = np.percentile(rel[q] @ f, 97)
    for i in range(len(down) - 4):
        if ahead[i] - np.nanmin(np.append(ahead[i + 1:i + 5], np.inf)) > 0.14 * box:
            return float(h["臉"][2] - down[i] - 0.02 * box)
    return float(h["臉"][2] - CHIN * box)


def neck(u: dict, h: dict) -> dict:
    """頭動的時候，每個點跟著動幾成；還有脖子的兩個關節在哪裡。"""
    x, rgb, mass, f, box = u["位置"], np.clip(u["顏色"], 0, 1), u["不透明"], h["前"], h["方框"]
    solid, chin = mass > 0.1, _chin(x, u["不透明"] > 0.15, h)
    far, back = np.linalg.norm(x - h["中心"], axis=1), np.maximum(-(x - h["臉"]) @ f - 0.1 * box, 0)
    top = chin + 0.45 * back                                                         # 越往後腦勺，跟頭一起動的界線越高：後面的界線是髮際，不是下巴
    over = x[:, 2] - top
    # 衣服還是皮膚、頭髮：嘴以上的顏色和胸口以下的顏色各做一張分布，看比較像哪一邊，再跟旁邊的點商量一下
    bins, n = 24, len(x)
    code = np.clip(np.stack([rgb.mean(1), (rgb[:, 0] - rgb[:, 1]) * 1.5 + 0.35, (rgb[:, 1] - rgb[:, 2]) * 1.5 + 0.35], 1), 0, 0.999)
    code = np.ravel_multi_index((code * bins).astype(int).T, (bins,) * 3)

    def tones(m):
        t = ND.gaussian_filter(np.bincount(code[m], mass[m], bins ** 3).reshape((bins,) * 3), 0.8)
        return t / max(t.sum(), 1e-9)
    above = tones((x[:, 2] > chin + 0.2 * box) & (far < 1.1 * box))
    below = tones((x[:, 2] < chin - 0.2 * box) & (np.linalg.norm(x[:, :2] - h["中心"][:2], axis=1) < 1.6 * box))
    cloth = (below / (above + below + 1e-7)).ravel()[code]
    cell, near, lo = 0.003, (np.abs(x - h["中心"]) < 1.6 * box).all(1), h["中心"] - 1.6 * box
    dim = (int(np.ceil(3.2 * box / cell)),) * 3
    at = np.ravel_multi_index(np.minimum(((x[near] - lo) / cell).astype(int), dim[0] - 1).T, dim)
    blur = lambda v: ND.gaussian_filter(np.bincount(at, v, int(np.prod(dim))).reshape(dim), 1.2).ravel()[at]      # noqa: E731
    calm = np.ones(n)
    calm[near] = blur(mass[near] * cloth[near]) / np.maximum(blur(mass[near]), 1e-9)
    cover = ease(0.3, 0.7, 0.3 * cloth + 0.7 * calm)
    bare = solid & (cover < 0.4) & (np.abs(over + 0.1 * box) < 0.07 * box) & (far < 1.1 * box)
    mid = h["中心"][:2]
    if bare.sum() > 50:                                                              # 關節在脖子中間；看得到的皮膚偏一邊時，往頭的中心靠一點
        mid = (mid + (np.percentile(x[bare, :2], 5, 0) + np.percentile(x[bare, :2], 95, 0)) / 2) / 2
    # 領口多高：繞脖子一圈分 24 份，每一份找衣服最高到哪裡。脖子到領口就不動，皮膚才不會跑到領子外面
    parts, v = 24, x[:, :2] - mid
    turn = np.arctan2(v[:, 1], v[:, 0]) / (2 * np.pi) % 1 * parts
    rim = solid & (cover > 0.6) & (np.hypot(*v.T) < 0.62 * box) & (over > -0.5 * box) & (over < 0.05 * box)
    edge = np.array([np.percentile(x[q, 2], 97) if (q := rim & (turn.astype(int) % parts == i)).sum() > 20 else np.nan for i in range(parts)])
    have, low = np.nonzero(~np.isnan(edge))[0], top - 0.36 * box
    if len(have) >= 3:
        round_ = np.interp(np.arange(-parts, 2 * parts), np.concatenate([have - parts, have, have + parts]), np.tile(edge[have], 3))
        low = np.maximum(low, np.interp(turn, np.arange(-parts, 2 * parts) + 0.5, ND.gaussian_filter1d(round_, 1.0)) - 0.03 * box)
    low = np.minimum(low, top - 0.13 * box)
    follow = ease(0, 1, (x[:, 2] - low) / (top - low)) * ease(1.5, 1.1, far / box)
    still = cover * (1 - ease(0, 0.04 * box, over - 0.12 * box * ease(0.25 * box, 0.6 * box, back)))      # 下巴以上不管什麼顏色都跟著頭動：嘴唇、鬍子、眼鏡
    return {"跟著動": (follow * (1 - still)).astype(np.float32), "下關節": [*map(float, mid), chin - 0.2 * box], "上關節": [*map(float, mid), chin + 0.28 * box], "下巴": chin}


# ── 檔案 ────────────────────────────────────────────────────────────

def _near(x: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """把空間裡靠近的點排在一起的順序。"""
    g = np.clip((x - lo) / (hi - lo) * 1023, 0, 1023).astype(np.uint32)

    def gap(v):
        for s, m in ((16, 0x030000FF), (8, 0x0300F00F), (4, 0x030C30C3), (2, 0x09249249)):
            v = (v | v << s) & m
        return v
    return np.argsort(gap(g[:, 0]) | gap(g[:, 1]) << 1 | gap(g[:, 2]) << 2, kind="stable")


def pack(u: dict, s: dict, old: dict, move: dict | None) -> tuple[dict, np.ndarray]:
    """（檔頭, 每個點 24 個位元組）。越撐得起形狀的點排越前面，網頁先抓到的就先看得出是誰。"""
    big, size = np.sort(u["大小"], 1), np.log(np.maximum(u["大小"], 1e-9))
    keep = np.nonzero(s["看得到"] & (u["不透明"] > FAINT))[0]
    keep = keep[np.argsort(-(u["不透明"] * big[:, 1] * big[:, 2])[keep], kind="stable")]
    x = u["位置"][keep]
    lo, hi = x.min(0).astype(float), x.max(0).astype(float)
    keep = np.concatenate([part[_near(u["位置"][part], lo, hi)] for part in np.split(keep, range(PIECE, len(keep), PIECE))])
    n, top = s["法線"][keep].astype(float), max(float(size[keep].max()), SMALL + 1)
    n /= np.abs(n).sum(1, keepdims=True) + 1e-9
    flat, under = n[:, :2].copy(), n[:, 2] < 0                                       # 方向攤平成兩個數字：下半球折到四個角
    flat[under] = ((1 - np.abs(n[:, 1::-1])) * np.where(n[:, :2] >= 0, 1, -1))[under]
    r = np.zeros(len(keep), POINT)
    r["p"] = np.round((u["位置"][keep] - lo) / (hi - lo) * 65535)
    r["n"] = np.round(np.clip(flat, -1, 1) * 127)
    r["s"] = np.round(np.clip((size[keep] - SMALL) / (top - SMALL), 0, 1) * 255)
    r["a"] = np.round(u["不透明"][keep] * 255)
    r["q"] = np.round(u["方向"][keep] * 127)
    c = np.clip((u["顏色"][keep] - TINT[0]) / (TINT[1] - TINT[0]), 0, 1)
    r["c"] = np.round(c[:, 0] * 2047).astype(np.uint32) | np.round(c[:, 1] * 2047).astype(np.uint32) << 11 | np.round(c[:, 2] * 1023).astype(np.uint32) << 22
    if move:
        r["w"] = np.round(move["跟著動"][keep] * 255)
    r["o"], r["l"], r["k"] = np.round(s["遮擋"][keep] * 255), np.round(np.clip(old["亮度"][keep] / 2, 0, 1) * 255), np.round(old["皮膚"][keep] * 255)
    return {"n": len(keep), "lo": lo.tolist(), "hi": hi.tolist(), "s": [SMALL, top], "c": list(TINT)}, r


def write(work: Path, height: float) -> dict:
    """做出 out/live/。height 是人（或拍到的範圍）有多高，公尺。"""
    out = Path(work) / "out"
    u = upright(crop.read_ply(out / "subject.ply")[1], json.loads((out / "subject.json").read_text(encoding="utf-8")), height)
    note = Path(work) / "head.json"
    h = stand(json.loads(note.read_text(encoding="utf-8")), u) if note.exists() else None
    s = surface(u, [(h["中心"], 1.1 * h["方框"])] if h else [])
    move = neck(u, h) if h and h["前"].any() else None
    old = old_light(u, h, s)
    head, points = pack(u, s, old, move)
    new = out / "live.tmp"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    head["pieces"] = []
    for i in range(0, len(points), PIECE):
        name = f"{i // PIECE:02d}.bin"
        (new / name).write_bytes(points[i:i + PIECE].tobytes())
        head["pieces"].append({"f": name, "n": len(points[i:i + PIECE])})
    head["size"] = (u["範圍"][1] - u["範圍"][0]).tolist()
    head["face"] = {"at": h["中心"].tolist(), "r": 1.25 * h["方框"]} if h else None
    head["front"] = h["前"].tolist() if h and h["前"].any() else [0.0, -1.0, 0.0]
    head["pose"] = {"low": move["下關節"], "high": move["上關節"]} if move else None
    (new / "live.json").write_text(json.dumps(head, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(out / "live", ignore_errors=True)
    new.replace(out / "live")
    return {"點": len(points), "藏在裡面的": int((~s["看得到"]).sum()), "MB": round(points.nbytes / 1e6, 1), "頭可以動": bool(move), "光的方向說得通": old["解釋"]}


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="把模型整理成網頁即時看的小檔")
    ap.add_argument("work", help="工作資料夾（裡面有 out/subject.ply）")
    ap.add_argument("--height", type=float, default=0, help="人（或拍到的範圍）有多高，公尺；不給就用 run.json 記的")
    a = ap.parse_args(argv)
    tall = a.height or json.loads((Path(a.work) / "run.json").read_text(encoding="utf-8"))["report"]["設定"]["高度_公尺"]
    print(json.dumps(write(Path(a.work), tall), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
