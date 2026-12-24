"""還原光線：解出人四周 24 盞柔光各要多亮、什麼顏色，讓它們加起來最接近照片。要 numpy、scipy、Pillow。

    python light_fit.py --basis <基底圖資料夾> --photo <照片> [--mask <遮罩圖>] --out <輸出資料夾> [--smooth 0.0]

做法：Blender 在人的四周放 24 盞一樣的柔光，一次只開一盞，各算一張圖（基底圖，存成 light_00.npy … light_23.npy，
線性的 float32）。光可以相加，所以「24 盞各自乘上一個亮度再加起來」就能湊出任何一種打光。這支程式解出那 24 組亮度
（紅、綠、藍各一個，不能是負的），讓加起來的圖在遮罩範圍內最接近照片。這裡只做數學和讀寫檔案，不開 Blender。

輸出：
    light.json        每盞燈的方向和顏色（就是解出來的亮度），還有跟照片差幾階
    environment.hdr   把 24 盞燈合成一張環境光貼圖（等距長方圖），Blender 的 Environment Texture 可以直接讀
    relit.png         照解出來的亮度加起來的圖
    diff.png          跟照片的差異：黑色是 0 階，差 8 階以上全亮
「階」是 0 到 255 的色階：算出來的圖和照片都轉回螢幕色（sRGB）之後，差多少。
結束碼：0 是中位數差在 3 階以內，1 是超過，2 是檔案有問題沒做完。

座標：世界 Z 朝上，人面向 -Y。燈的「方向」是從人的中心指向那盞燈的單位向量。
等距長方圖怎麼對到方向（跟 Blender 的 Environment Texture、Equirectangular 的算法一樣；2026-12-24 對過 Blender 5.3.1
內附的著色器原文，EEVEE 和 Cycles 都是這兩行。還沒有真的在 Blender 裡載入這裡寫出來的 .hdr 看方向）：
    橫的 u = 0.5 − atan2(y, x) ÷ 2π   圖的正中間那一欄是 +X（人的左手邊）；由左往右四分之一處是 +Y（人的背後）；
                                     四分之三處是 -Y（人的正前方）；最左和最右接在一起，是 -X（人的右手邊）
    直的 v = 0.5 + asin(z) ÷ π        圖的最上緣是正上方 +Z，最下緣是正下方 -Z
陣列和檔案的第 0 列是圖的最上面。

要知道的限制：
- 照片的相機有自己的色調曲線，這裡一律當成標準 sRGB 反轉回線性，是近似。
- 整體曝光和白平衡不另外解：紅、綠、藍各自的亮度已經把它們包含進去了。
- 照片裡過曝的像素（任何一個色版 ≥ 0.98）不拿來解，因為真正的亮度已經被切掉。
- 基底圖和照片要是同一個相機位置、同一個取景。這裡只把照片縮放成基底圖的大小，不會幫忙對位。
- 基底圖長邊 512 到 1024 像素就夠（解的是光，不是細節）；24 張 1024×768 大約佔 230 MB 記憶體。
- 環境光貼圖的亮度單位：每盞燈的光斑加總起來（對整個球面）等於它的亮度 × gain。要讓這張貼圖照出來跟 24 盞燈一樣亮，
  gain 要填「一盞基底燈照在正對著它的白色漫射面上，算出來的像素值」× π。沒填就是 1，方向和顏色對、整體亮度要自己調。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

N_LIGHTS = 24
LIMIT = 3.0                 # 中位數差超過這麼多階，算沒過
HEAT_FULL = 8.0             # 差異圖：差到這麼多階就全亮
BLOCK = 65536               # 一次處理幾個像素。只影響記憶體用量，不影響結果
SOLID_ALPHA = 0.95          # 照片的透明度要超過這個值才算「是人」；邊緣半透明的像素混到背景，不拿來比
CLIP = 0.98                 # 照片任何一個色版的螢幕色到這個值，就當成過曝


def directions(n: int = N_LIGHTS) -> np.ndarray:
    """均勻分布在球面上的 n 個方向（Fibonacci 球），順序固定：第 0 個最靠近正上方，最後一個最靠近正下方。
    每一個都是從人的中心指向那盞燈的單位向量。Blender 那邊的腳本也用這個函式，所以兩邊的燈一定對得上。"""
    turn = math.pi * (3.0 - math.sqrt(5.0))                    # 黃金角
    out = []
    for i in range(n):
        z = 1.0 - (2 * i + 1) / n
        r = math.sqrt(max(0.0, 1.0 - z * z))
        out.append([r * math.cos(turn * i), r * math.sin(turn * i), z])
    return np.array(out, dtype=np.float64).reshape(n, 3)


def _float(x) -> np.ndarray:
    a = np.asarray(x)
    return a if a.dtype == np.float32 else a.astype(np.float64)


def to_linear(srgb):
    """螢幕色（sRGB，0 到 1）→ 線性亮度（0 到 1）。"""
    s = np.clip(_float(srgb), 0.0, 1.0)
    return np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4).astype(s.dtype)


def to_srgb(linear):
    """線性亮度 → 螢幕色（sRGB）。超過 1 的當成 1，負的當成 0。"""
    v = np.clip(_float(linear), 0.0, 1.0)
    return np.where(v >= 1.0, 1.0, np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055)).astype(v.dtype)   # 1 要剛好回到 1


def load_basis(folder: Path, n: int | None = None) -> np.ndarray:
    """讀基底圖 light_00.npy、light_01.npy…（Blender 存的線性 float32，（高, 寬, 3）或（高, 寬, 4））→（幾盞, 高, 寬, 3）。
    n 有給就檢查是不是剛好那麼多張；沒給就從 0 讀到檔名裡最大的編號。"""
    folder = Path(folder)
    found = {}
    for f in folder.glob("light_*.npy"):
        digits = f.stem[len("light_"):]
        if digits.isdigit():
            found[int(digits)] = f
    if not found:
        raise ValueError(f"「{folder.name}」裡沒有基底圖（light_00.npy 起）")
    count = n if n is not None else max(found) + 1
    missing = [i for i in range(count) if i not in found]
    if missing:
        raise ValueError(f"基底圖少了 light_{missing[0]:02d}.npy" + (f"（一共少 {len(missing)} 張）" if len(missing) > 1 else ""))
    out = None
    for i in range(count):
        a = np.load(found[i], allow_pickle=False)
        if a.ndim != 3 or a.shape[2] not in (3, 4):
            raise ValueError(f"{found[i].name} 的形狀是 {a.shape}，要是（高, 寬, 3）或（高, 寬, 4）")
        if out is None:
            out = np.empty((count,) + a.shape[:2] + (3,), np.float32)
        elif a.shape[:2] != out.shape[1:3]:
            raise ValueError(f"{found[i].name} 是 {a.shape[1]}×{a.shape[0]}，跟 {found[0].name} 的 {out.shape[2]}×{out.shape[1]} 不一樣大")
        out[i] = a[:, :, :3]
    return out


def load_photo(path: Path, size: tuple[int, int] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """照片 → 線性的（高, 寬, 3）和透明度（高, 寬）。手機直拍的會先轉正；size=(寬, 高) 有給就縮放成那個大小。
    沒有透明度的照片，透明度全部是 1。"""
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else "RGB")
        if size and tuple(size) != im.size:
            im = im.resize((int(size[0]), int(size[1])), Image.LANCZOS)       # 有透明度的圖，Pillow 會先乘上透明度再縮，邊緣不會沾到背景色
        a = np.asarray(im, dtype=np.float32) / 255.0
    alpha = a[:, :, 3].copy() if a.shape[2] == 4 else np.ones(a.shape[:2], np.float32)
    return to_linear(a[:, :, :3]), alpha


def neighbours(dirs) -> np.ndarray:
    """哪些燈算相鄰：夾角不超過「每盞離最近那一盞的夾角」中位數的 1.5 倍；每盞至少跟最近的那一盞相鄰。
    回傳 n×n 的表（相鄰是 1），對稱，對角線是 0。"""
    d = np.asarray(dirs, dtype=np.float64)
    n = len(d)
    if n < 2:
        return np.zeros((n, n))
    d = d / np.linalg.norm(d, axis=1, keepdims=True)
    ang = np.arccos(np.clip(d @ d.T, -1.0, 1.0))
    np.fill_diagonal(ang, np.inf)
    w = (ang <= 1.5 * np.median(ang.min(1))).astype(np.float64)
    w[np.arange(n), ang.argmin(1)] = 1.0
    return np.maximum(w, w.T)


def roughness(weights, dirs=None) -> float:
    """相鄰的燈亮度差多少（差的平方加總）。越小表示光越平順。"""
    w = np.asarray(weights, dtype=np.float64)
    i, j = np.nonzero(np.triu(neighbours(directions(len(w)) if dirs is None else dirs)))
    return float(((w[i] - w[j]) ** 2).sum())


def _flat(basis: np.ndarray, photo: np.ndarray):
    n = basis.shape[0]
    return basis.reshape(n, -1, 3), photo.reshape(-1, 3)


def _normal(basis: np.ndarray, photo: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """正規方程：每個色版一個 n×n 的表和一個長度 n 的向量。像素一批一批加進來，不會把整個（像素數 × 燈數）的大表複製出來。"""
    n = basis.shape[0]
    B, P = _flat(basis, photo)
    G, h = np.zeros((3, n, n)), np.zeros((3, n))
    where = np.flatnonzero(valid.ravel())
    for s in range(0, len(where), BLOCK):
        idx = where[s:s + BLOCK]
        a = np.ascontiguousarray(B[:, idx, :].transpose(2, 0, 1), dtype=np.float64)     # （色版, 燈, 像素），每個色版連續放，乘起來比較快
        b = P[idx].astype(np.float64)
        for c in range(3):
            G[c] += a[c] @ a[c].T
            h[c] += a[c] @ b[:, c]
    return G, h


def _nnls(G: np.ndarray, h: np.ndarray, adj: np.ndarray | None, smooth: float) -> np.ndarray:
    """解「亮度不能是負的」的最小平方。G、h 是正規方程；adj 是這幾盞燈的相鄰表（要平順才給）。"""
    from scipy.optimize import nnls
    k = len(h)
    if not k:
        return np.zeros(0)
    s = 1.0 / np.sqrt(np.diag(G))                              # 每盞燈先除以自己的大小再解，數值比較穩；解完再乘回來
    A = G * s[:, None] * s[None, :]
    b = h * s
    if adj is not None and smooth > 0:
        lap = np.diag(adj.sum(1)) - adj                        # 相鄰兩盞亮度差的平方加總，寫成矩陣
        A = A + smooth * (np.trace(G) / k) * (lap * s[:, None] * s[None, :])
    lam, vec = np.linalg.eigh((A + A.T) / 2)
    keep = lam > 1e-10 * lam.max()                             # 幾盞燈照出來幾乎一樣時，表會接近奇異；把沒有資訊的方向拿掉
    root = np.sqrt(lam[keep])
    M, d = root[:, None] * vec[:, keep].T, (vec[:, keep].T @ b) / root
    try:
        y, _ = nnls(M, d, maxiter=50 * k)
    except RuntimeError:                                       # 很少見：疊代次數用完。換一個比較慢但一定收斂的解法
        from scipy.optimize import lsq_linear
        y = lsq_linear(M, d, bounds=(0.0, np.inf)).x
    return np.maximum(y, 0.0) * s


def _levels(basis: np.ndarray, photo: np.ndarray, valid: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """每個用到的像素、每個色版，算出來的圖跟照片差幾階。回傳（用到的像素, 3）。"""
    B, P = _flat(basis, photo)
    where = np.flatnonzero(valid.ravel())
    out = np.empty((len(where), 3), np.float32)
    wt = weights.astype(np.float32)
    for s in range(0, len(where), BLOCK):
        idx = where[s:s + BLOCK]
        got = np.einsum("nmc,nc->mc", B[:, idx, :].astype(np.float32), wt)
        out[s:s + len(idx)] = np.abs(to_srgb(got) - to_srgb(P[idx].astype(np.float32))) * 255.0
    return out


def solve(basis, photo, mask, smooth: float = 0.0, clip: float = CLIP, dirs=None) -> dict:
    """解每盞燈的亮度。basis（幾盞, 高, 寬, 3）和 photo（高, 寬, 3）都是線性的；mask（高, 寬）是要比的範圍。

    只看 mask 裡面、而且照片沒有過曝的像素（任何一個色版的螢幕色 ≥ clip 就算過曝；clip 給超過 1 的數就是不排除）。
    smooth 大於 0 時，多加一個條件讓相鄰的燈亮度不要差太多；dirs 是每盞燈的方向，沒給就用 directions()。
    在用到的像素裡整張全黑的燈（照不到人），亮度固定是 0。

    回傳的「階」：每個像素取紅綠藍三個差的平均，再對所有用到的像素取中位數和第 95 百分位；「各色版_階」是三個色版各自的中位數。
    """
    basis, photo, mask = np.asarray(basis), np.asarray(photo), np.asarray(mask)
    if basis.ndim != 4 or basis.shape[3] != 3:
        raise ValueError("基底圖要是（幾盞, 高, 寬, 3）")
    n, h, w = basis.shape[:3]
    if photo.shape != (h, w, 3):
        raise ValueError(f"照片的大小跟基底圖不一樣（基底圖是 {w}×{h}），要先縮放成一樣大")
    if mask.shape != (h, w):
        raise ValueError(f"遮罩的大小跟基底圖不一樣（基底圖是 {w}×{h}）")
    inside = mask if mask.dtype == bool else mask > 0.5
    over = photo.max(-1) >= float(to_linear(clip)) if clip <= 1 else np.zeros((h, w), bool)
    valid = inside & ~over
    used = int(valid.sum())
    if not used:
        raise ValueError("沒有可以拿來解的像素：遮罩是空的，或遮罩裡的照片全部過曝")
    G, hh = _normal(basis, photo, valid)
    adj = neighbours(directions(n) if dirs is None else dirs) if smooth > 0 and n > 1 else None
    weights, unused = np.zeros((n, 3)), np.ones(n, bool)
    for c in range(3):
        diag = np.diag(G[c])
        alive = diag > 1e-12 * diag.max() if diag.max() > 0 else np.zeros(n, bool)
        pick = np.ix_(alive, alive)
        weights[alive, c] = _nnls(G[c][pick], hh[c][alive], adj[pick] if adj is not None else None, smooth)
        unused &= ~alive
    levels = _levels(basis, photo, valid, weights)
    each = levels.mean(1)
    return {"weights": weights, "用到的像素": used, "過曝排除": int((inside & over).sum()),
            "中位數_階": round(float(np.median(each)), 3), "九成五_階": round(float(np.percentile(each, 95)), 3),
            "各色版_階": [round(float(v), 3) for v in np.median(levels, axis=0)],
            "照不到的燈": [int(i) for i in np.flatnonzero(unused)]}


def relit(basis, weights) -> np.ndarray:
    """照解出來的亮度把基底圖加起來：（高, 寬, 3），線性。"""
    basis = np.asarray(basis)
    return np.einsum("nhwc,nc->hwc", basis, np.asarray(weights).astype(basis.dtype))


def dir_to_uv(d) -> np.ndarray:
    """方向 → 等距長方圖上的位置（u 由左到右 0 到 1，v 由下到上 0 到 1）。可以一次給很多個方向（最後一維是 3）。"""
    d = np.asarray(d, dtype=np.float64)
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    return np.stack([(0.5 - np.arctan2(y, x) / (2 * np.pi)) % 1.0, 0.5 + np.arctan2(z, np.hypot(x, y)) / np.pi], -1)


def uv_to_dir(uv) -> np.ndarray:
    """等距長方圖上的位置 → 單位方向。dir_to_uv 的反函式。"""
    uv = np.asarray(uv, dtype=np.float64)
    lon, lat = (0.5 - uv[..., 0]) * 2 * np.pi, (uv[..., 1] - 0.5) * np.pi
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], -1)


def uv_to_pixel(uv, size: tuple[int, int]) -> np.ndarray:
    """圖上的位置 → 像素（欄, 列）。size 是（寬, 高）；第 0 列是圖的最上面。"""
    uv = np.asarray(uv, dtype=np.float64)
    w, h = int(size[0]), int(size[1])
    col = np.clip(np.floor(uv[..., 0] * w), 0, w - 1)
    row = np.clip(np.floor((1.0 - uv[..., 1]) * h), 0, h - 1)
    return np.stack([col, row], -1).astype(int)


def solid_angles(size: tuple[int, int]) -> np.ndarray:
    """等距長方圖每一列的一個像素佔多大的立體角（越靠近上下兩端越小）。全部像素加起來是 4π。"""
    w, h = int(size[0]), int(size[1])
    edge = np.pi / 2 - np.pi * np.arange(h + 1) / h
    return (2 * np.pi / w) * (np.sin(edge[:-1]) - np.sin(edge[1:]))


def environment(weights, dirs=None, size: tuple[int, int] = (128, 64), spread_deg: float = 35.0, gain: float = 1.0) -> np.ndarray:
    """把每盞燈合成一張環境光貼圖：等距長方圖，線性，（高, 寬, 3）。size 是（寬, 高）。

    每盞燈在它的方向上貢獻一個圓形的柔和光斑；spread_deg 是光斑的寬度（亮度掉到一半的地方，直徑是這麼多度）。
    每個光斑對整個球面加總等於那盞燈的亮度 × gain，所以改 spread_deg 只改光的軟硬，不改總亮度。"""
    wts = np.asarray(weights, dtype=np.float64)
    n = len(wts)
    dirs = directions(n) if dirs is None else np.asarray(dirs, dtype=np.float64)
    w, h = int(size[0]), int(size[1])
    u, v = (np.arange(w) + 0.5) / w, 1.0 - (np.arange(h) + 0.5) / h
    grid = uv_to_dir(np.stack(np.meshgrid(u, v), -1))          # 每個像素中心的方向
    solid = solid_angles((w, h))[:, None]
    sigma = math.radians(spread_deg) / (2 * math.sqrt(2 * math.log(2)))
    out = np.zeros((h, w, 3))
    for i in range(n):
        if not wts[i].any():
            continue
        ang = np.arccos(np.clip(grid @ (dirs[i] / np.linalg.norm(dirs[i])), -1.0, 1.0))
        spot = np.exp(-0.5 * (ang / sigma) ** 2)
        out += (spot / (spot * solid).sum())[:, :, None] * wts[i]
    return (out * gain).astype(np.float32)


def write_hdr(path: Path, image) -> None:
    """存成 Radiance .hdr（RGBE）。image 是線性的（高, 寬, 3），第 0 列是最上面。

    寬度 8 到 32767 時每一列用格式規定的「分色版」寫法，但內容不壓縮（每段原樣照抄）。不用最簡單的平坦寫法，是因為
    平坦的資料如果某一列剛好以 2、2、寬度開頭，讀的程式會誤認成壓縮格式。"""
    im = np.asarray(image, dtype=np.float32)
    if im.ndim != 3 or im.shape[2] != 3:
        raise ValueError("要存的圖要是（高, 寬, 3）")
    im = np.clip(np.where(np.isfinite(im), im, 0.0), 0.0, 1e38)
    h, w = im.shape[:2]
    top = im.max(-1)
    lit = top > 1e-32
    m, e = np.frexp(top)                                       # top = m × 2^e，m 在 0.5 到 1 之間
    scale = np.where(lit, m * 256.0 / np.where(lit, top, 1.0), 0.0)
    rgbe = np.empty((h, w, 4), np.uint8)
    rgbe[:, :, :3] = np.clip(np.floor(im * scale[:, :, None]), 0, 255)
    rgbe[:, :, 3] = np.where(lit, e + 128, 0)
    with open(path, "wb") as f:
        f.write(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n" + f"-Y {h} +X {w}\n".encode("ascii"))
        if not 8 <= w <= 0x7FFF:
            f.write(rgbe.tobytes())
            return
        for row in rgbe:
            f.write(bytes([2, 2, w >> 8, w & 255]))
            for c in range(4):
                line = row[:, c].tobytes()
                for s in range(0, w, 128):
                    part = line[s:s + 128]
                    f.write(bytes([len(part)]) + part)


def read_hdr(path: Path) -> np.ndarray:
    """讀 Radiance .hdr（RGBE）→ 線性的（高, 寬, 3）。只認最常見的方向（-Y 高 +X 寬）；舊式的壓縮寫法不支援。"""
    data = Path(path).read_bytes()
    end = data.find(b"\n\n")
    if not data.startswith(b"#?") or end < 0:
        raise ValueError(f"{Path(path).name} 不是 Radiance .hdr 檔")
    stop = data.index(b"\n", end + 2)
    res = data[end + 2:stop].decode("ascii", "replace").split()
    if len(res) != 4 or res[0] != "-Y" or res[2] != "+X":
        raise ValueError(f"{Path(path).name} 的方向寫法是「{' '.join(res)}」，這裡只讀「-Y 高 +X 寬」")
    h, w, pos = int(res[1]), int(res[3]), stop + 1
    if 8 <= w <= 0x7FFF and data[pos:pos + 4] == bytes([2, 2, w >> 8, w & 255]):
        rgbe = np.empty((h, w, 4), np.uint8)
        for y in range(h):
            if data[pos:pos + 4] != bytes([2, 2, w >> 8, w & 255]):
                raise ValueError(f"{Path(path).name} 第 {y + 1} 列的開頭不對，檔案可能壞了")
            pos += 4
            for c in range(4):
                x = 0
                while x < w:
                    code = data[pos]
                    pos += 1
                    if not code:
                        raise ValueError(f"{Path(path).name} 第 {y + 1} 列的內容不對，檔案可能壞了")
                    if code > 128:                             # 同一個值重複 code − 128 次
                        rgbe[y, x:x + code - 128, c] = data[pos]
                        pos, x = pos + 1, x + code - 128
                    else:                                      # 接下來 code 個值照抄
                        rgbe[y, x:x + code, c] = np.frombuffer(data, np.uint8, code, pos)
                        pos, x = pos + code, x + code
    else:
        rgbe = np.frombuffer(data, np.uint8, h * w * 4, pos).reshape(h, w, 4)
    e = rgbe[:, :, 3].astype(np.int32)
    f = np.ldexp(1.0, e - 136)
    return np.where(e[:, :, None] > 0, (rgbe[:, :, :3] + 0.5) * f[:, :, None], 0.0).astype(np.float32)


def _plain(v):
    """把 numpy 的數字和陣列換成 json 存得了的樣子。"""
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def save(path: Path, weights, report: dict, dirs=None) -> None:
    """存 light.json。report 是 solve() 回傳的那一份（裡面的 weights 不重複存）。"""
    w = np.asarray(weights, dtype=np.float64)
    d = directions(len(w)) if dirs is None else np.asarray(dirs, dtype=np.float64)
    doc = {"說明": "每盞燈的方向（從人的中心指向燈；世界 Z 朝上、人面向 -Y）和顏色（線性的紅綠藍，是基底燈亮度的幾倍）。由 light_fit.py 解出來",
           "燈": [{"方向": [float(v) for v in d[i]], "顏色": [float(v) for v in w[i]]} for i in range(len(w))],
           "量到": _plain({k: v for k, v in report.items() if k != "weights"})}
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def load(path: Path) -> dict:
    """讀 light.json → {"weights":（幾盞, 3）, "dirs":（幾盞, 3）, "量到": {...}}。"""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    lights = doc["燈"]
    return {"weights": np.array([one["顏色"] for one in lights], dtype=np.float64).reshape(len(lights), 3),
            "dirs": np.array([one["方向"] for one in lights], dtype=np.float64).reshape(len(lights), 3), "量到": doc.get("量到", {})}


def heat(levels, inside) -> np.ndarray:
    """差異圖：0 階是黑的，越差越亮（黑 → 紅 → 黃 → 白），差到 HEAT_FULL 階以上全亮。不在比較範圍裡的像素是黑的。"""
    t = np.clip(np.asarray(levels, dtype=np.float32) / HEAT_FULL, 0.0, 1.0)
    rgb = np.stack([np.clip(3 * t, 0, 1), np.clip(3 * t - 1, 0, 1), np.clip(3 * t - 2, 0, 1)], -1)
    rgb[~np.asarray(inside, dtype=bool)] = 0.0
    return (rgb * 255 + 0.5).astype(np.uint8)


def _shape_of(path: Path) -> tuple[int, int]:
    """照片轉正之後的（寬, 高），只讀檔頭。"""
    from PIL import Image
    with Image.open(path) as im:
        w, h = im.size
        return (h, w) if im.getexif().get(0x0112) in (5, 6, 7, 8) else (w, h)


def fit(basis_dir: Path, photo_path: Path, out: Path, mask_path: Path | None = None, smooth: float = 0.0) -> dict:
    """整套做完：讀檔、解、寫出四個檔。回傳 solve() 的結果再加幾個數字。"""
    from PIL import Image
    basis = load_basis(basis_dir)
    n, h, w = basis.shape[:3]
    notes = []
    pw, ph = _shape_of(photo_path)
    if abs(pw / ph - w / h) > 0.02 * w / h:
        notes.append(f"照片是 {pw}×{ph}，基底圖是 {w}×{h}，長寬比不一樣；縮放後會變形，對不準")
    photo, alpha = load_photo(photo_path, (w, h))
    if mask_path:
        with Image.open(mask_path) as m:
            inside = np.asarray(m.convert("L").resize((w, h), Image.BILINEAR)) > 127
    else:
        inside = alpha > SOLID_ALPHA
        if float(alpha.min()) >= 1.0:
            notes.append("照片沒有去背、也沒給遮罩，整張都拿去比；背景會拉低準確度")
    lit = basis.max(axis=(0, 3)) > 0                           # 至少有一盞燈照得到的像素，也就是模型在的地方
    missed = int((inside & ~lit).sum())
    if missed:
        notes.append(f"要比的範圍裡有 {missed} 個像素模型沒蓋到（模型和照片的輪廓沒對齊），這些不拿來解")
    rep = solve(basis, photo, inside & lit, smooth)
    rep.update({"模型沒蓋到的像素": missed, "燈數": n, "大小": [w, h], "注意": notes})
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    got = relit(basis, rep["weights"])
    Image.fromarray((to_srgb(got) * 255 + 0.5).astype(np.uint8)).save(out / "relit.png")
    used = inside & lit & ~(photo.max(-1) >= float(to_linear(CLIP)))
    levels = (np.abs(to_srgb(got) - to_srgb(photo)) * 255.0).mean(-1)
    Image.fromarray(heat(levels, used)).save(out / "diff.png")
    write_hdr(out / "environment.hdr", environment(rep["weights"]))
    save(out / "light.json", rep["weights"], rep)
    return rep


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="還原光線：解出每盞燈的亮度，讓基底圖加起來最接近照片")
    ap.add_argument("--basis", required=True, help="基底圖資料夾（light_00.npy 起，Blender 存的線性 float32）")
    ap.add_argument("--photo", required=True, help="照片。要跟基底圖同一個相機位置、同一個取景")
    ap.add_argument("--mask", help="遮罩圖：白色是要比的範圍（例如只比皮膚）。沒給就用照片的透明度")
    ap.add_argument("--out", required=True, help="輸出資料夾")
    ap.add_argument("--smooth", type=float, default=0.0, help="讓相鄰的燈亮度不要差太多；0 是不管，1 左右就有感覺")
    a = ap.parse_args(argv)
    try:
        rep = fit(Path(a.basis), Path(a.photo), Path(a.out), Path(a.mask) if a.mask else None, a.smooth)
    except (ValueError, OSError) as e:
        print(f"沒有做完：{e}")
        return 2
    for line in rep["注意"]:
        print("注意：" + line)
    ok = rep["中位數_階"] <= LIMIT
    print(f"{rep['燈數']} 盞燈、用了 {rep['用到的像素']} 個像素（過曝排除 {rep['過曝排除']} 個）。算出來的圖跟照片差的中位數是 {rep['中位數_階']} 階，"
          f"九成五的像素在 {rep['九成五_階']} 階以內。" + ("過關" if ok else f"沒過（要 {LIMIT:g} 階以內）") + f"。結果在 {a.out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
