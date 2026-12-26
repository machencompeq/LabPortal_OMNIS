"""疊圖驗收：同一台相機的「照片」和「模型算出來的圖」疊在一起差多少。重建路（高斯潑濺）和網格路共用。要 numpy、scipy、Pillow。

    python overlay.py <照片資料夾> <算圖資料夾> --out <輸出資料夾>

兩邊用檔名（不含副檔名）配對。每一對量：
    位移    算圖整體比照片偏了幾個像素（往右、往下是正的）。用兩張圖的邊緣做相位相關，量得到小數點以下
    輪廓    人的外框差幾個像素。兩張都要有透明背景才量得到；整張不透明的圖沒有外框，這一項略過
    顏色    同一個位置的顏色差幾階（一階是 0 到 255 的 1）
    相似度  PSNR（dB）和 SSIM（0 到 1），越高越像
    細節    算圖的細紋路還剩照片的幾成。1 是一樣銳利，0.5 是細節只剩一半（糊掉了），超過 1.2 通常是雜點
    方向    紋路（髮絲）的走向差幾度。只報數字，還沒有訂門檻
    特徵點  有給兩邊的 2D 特徵點時，量每一點差幾個像素

量之前不會先把兩張圖對齊：偏掉本身就是要報出來的誤差。背景透明的圖先疊在黑底上再比（訓練工具和算圖的背景都是黑的）。
大小不同時把算圖縮放成照片的大小；長邊超過 2048 的先縮到 2048 再量，位移、輪廓的像素數會換算回照片原本的大小。
細節和方向會避開人的外框往裡 6 個像素：外框是人和黑底的交界，對比很強，會蓋過皮膚和頭髮本身的紋路。

輸出：每一對四張圖（_photo 和 _render 一樣大，給網頁滑桿切換；_blend 是兩張各半透明疊在一起；_diff 是差異熱圖，黑是沒差、
差 8 階以上全亮）和 overlay.json。

GATES 是起始門檻（2026-12-24 訂的，還沒有用真的人像校過），之後要用真資料調。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

EXT = (".png", ".jpg", ".jpeg", ".webp")
GATES = {"位移_px": 0.5, "輪廓中位數_px": 1.0, "輪廓九成五_px": 3.0, "顏色中位數_階": 3.0, "特徵點中位數_px": 1.0, "特徵點九成五_px": 2.5,
         "特徵點中位數_公釐": 0.7, "特徵點九成五_公釐": 1.75, "細節保留率_最低": 0.7}
IRIS_MM = 11.7       # 人的虹膜直徑（公釐）。知道虹膜在照片上是幾個像素，像素就能換成公釐
# 特徵點的門檻為什麼用公釐：偵測工具自己的誤差大約是虹膜直徑的 3%（中位數）到 10%（九成五），臉在照片裡越大，換成像素就越多。
# 固定用「幾個像素」當門檻，大臉的照片永遠過不了。0.7 和 1.75 公釐是虹膜直徑的 6% 和 15%，是偵測誤差的兩倍左右。
# （2026-12-24 用一張公開的人像量的；真的照片對真的算圖要到顯卡主機再校正。）不知道虹膜大小時才退回用像素的門檻。
LONG = 2048          # 量的時候長邊最多這麼大，再大就先縮小
FULL_DIFF = 8.0      # 差異熱圖：差到這麼多階就全亮
PEAK = 1.0           # 相位相關的峰磨成這麼寬（像素），小數點以下才內插得準
FEATHER = 2.0        # 遮罩的邊緣磨這麼寬（像素），免得遮罩自己的邊被當成圖的邊
FINE = 2             # 比輪廓前先放大幾倍，放大 2 倍可以量到半個像素
SOFT = 2.0           # 細節＝原圖減掉模糊這麼寬（像素）的自己，剩下的細紋路
NO_DETAIL = 0.25     # 照片的細節量不到這麼多階，算沒有細節可比
WEAVE = 3.0          # 算紋路走向時，往旁邊看這麼寬（像素）
GRAD = 1.0           # 量明暗變化方向用的鐘形寬度（像素）。不用 Sobel：它在細紋路上方向會偏（紋路 3 像素一條時偏到 6 度，鐘形的偏不到 0.1 度）
FEW = 200            # 能用的像素少於這個數，方向就不算
INSET = 6            # 量細節和方向時，離人的外框至少這麼多像素
LUMA = np.array([0.299, 0.587, 0.114], np.float32)
HEAT = np.array([[0, 0, 0, 0], [0.25, 70, 12, 110], [0.5, 190, 50, 80], [0.75, 250, 140, 30], [1, 255, 250, 200]], np.float32)   # 差多少（0 到 1）對到什麼顏色


def _r(v, n: int = 2) -> float:
    """四捨五入；-0.0 寫成 0.0。"""
    return round(float(v), n) + 0.0


def _nd():
    from scipy import ndimage
    return ndimage


def load(path) -> np.ndarray:
    """讀成（高, 寬, 4）的小數陣列：紅綠藍 0 到 1（螢幕上的顏色，不轉成線性）加透明度 0 到 1。
    沒有透明度的圖，透明度整張是 1。手機直拍的照片會先轉正。"""
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        return np.asarray(im.convert("RGBA"), dtype=np.float32) / 255.0


def _arr(x) -> np.ndarray:
    """給檔名就讀檔；給陣列就補成（高, 寬, 4）。三個色版的補上不透明，單一色版的當成灰階。"""
    if isinstance(x, (str, Path)):
        return load(x)
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 2:
        x = np.repeat(x[..., None], 3, axis=2)
    if x.ndim != 3 or x.shape[2] not in (3, 4):
        raise ValueError("圖要是（高, 寬）、（高, 寬, 3）或（高, 寬, 4）的陣列")
    return x if x.shape[2] == 4 else np.concatenate([x, np.ones(x.shape[:2] + (1,), np.float32)], axis=2)


def _flat(x: np.ndarray) -> np.ndarray:
    """疊在黑底上的紅綠藍（高, 寬, 3）。"""
    return x[..., :3] * x[..., 3:4]


BACKDROP = np.array([0xDA, 0xD8, 0xD3], np.float32) / 255.0       # 給人看的對照圖墊在人後面的顏色，跟成果頁的檢視區同一個灰


def _shown(x: np.ndarray) -> np.ndarray:
    """給人看的紅綠藍（高, 寬, 3）：去背過的墊在 BACKDROP 上，照片和算圖才會是同一個底。量數字不用這個，用 _flat。"""
    return x[..., :3] * x[..., 3:4] + BACKDROP * (1.0 - x[..., 3:4])


def _rgb3(x) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 2:
        return np.repeat(x[..., None], 3, axis=2)
    return _flat(x) if x.shape[2] == 4 else x[..., :3]


def _grey(x) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    return x if x.ndim == 2 else _rgb3(x) @ LUMA


def _resize(x: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """小數陣列縮放成（寬, 高）。一個色版一個色版做，結果壓回 0 到 1。"""
    from PIL import Image
    x = np.asarray(x, dtype=np.float32)
    planes = [x] if x.ndim == 2 else [x[..., c] for c in range(x.shape[2])]
    out = [np.asarray(Image.fromarray(np.ascontiguousarray(p)).resize(size, Image.LANCZOS), dtype=np.float32) for p in planes]
    return np.clip(out[0] if x.ndim == 2 else np.stack(out, axis=2), 0.0, 1.0)


def _near_peak(lo: float, mid: float, hi: float) -> float:
    """最高的那一格和左右兩格，推出真正的峰偏了多少格（-0.5 到 0.5）。峰磨成鐘形，所以取對數後是拋物線。"""
    if min(lo, mid, hi) > 0:
        lo, mid, hi = math.log(lo), math.log(mid), math.log(hi)
    bend = lo - 2 * mid + hi
    return 0.0 if bend >= 0 else max(-0.5, min(0.5, 0.5 * (lo - hi) / bend))


def shift(a, b, mask=None) -> tuple[float, float]:
    """b 整體比 a 偏了多少個像素：(往右, 往下)，量得到小數點以下。兩張要一樣大。

    先把兩張都換成「邊緣有多強」的圖（整張偏亮偏暗就不影響），再做相位相關：兩張的頻譜相除只留相位，轉回來會在位移的地方出現一個峰。
    峰用鐘形磨寬一點，再拿最高的一格和旁邊兩格內插。mask 有給的話只看遮罩裡的邊緣。兩張圖都沒有邊緣可比時回 (0, 0)。"""
    nd = _nd()
    ga, gb = _grey(a), _grey(b)
    if ga.shape != gb.shape:
        raise ValueError("量位移的兩張圖要一樣大")
    ea, eb = (nd.gaussian_gradient_magnitude(g.astype(np.float64), 1.0) for g in (ga, gb))
    h, w = ea.shape
    win = np.outer(np.hanning(h), np.hanning(w))                # 壓低四邊，免得圖的邊界接起來變成假的邊緣
    if mask is not None:
        win = win * nd.gaussian_filter(np.asarray(mask, dtype=np.float64), FEATHER)
    ea, eb = (ea - ea.mean()) * win, (eb - eb.mean()) * win
    cross = np.conj(np.fft.rfft2(ea)) * np.fft.rfft2(eb)
    size = np.abs(cross)
    if not size.max() > 0:
        return 0.0, 0.0
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None, :]
    peak = np.fft.irfft2(cross / (size + 1e-9 * size.max()) * np.exp(-2 * math.pi ** 2 * PEAK ** 2 * (fx * fx + fy * fy)), s=(h, w))
    y, x = np.unravel_index(int(np.argmax(peak)), peak.shape)
    dy = y + _near_peak(peak[y - 1, x], peak[y, x], peak[(y + 1) % h, x])
    dx = x + _near_peak(peak[y, x - 1], peak[y, x], peak[y, (x + 1) % w])
    return (float(dx - w if dx > w / 2 else dx), float(dy - h if dy > h / 2 else dy))


def _outline(alpha: np.ndarray, fine: int) -> np.ndarray:
    """外框上的那一圈像素。圖的四邊不算外框：半身照被畫面切掉的那一刀不是人的輪廓。"""
    nd = _nd()
    a = np.asarray(alpha, dtype=np.float32)
    if fine > 1:
        a = nd.zoom(a, fine, order=1, mode="nearest", grid_mode=True)
    inside = a > 0.5
    return inside & ~nd.binary_erosion(inside, border_value=1)


def contour(alpha_a, alpha_b, fine: int = FINE) -> dict | None:
    """兩張圖的外框差幾個像素（透明度以 0.5 為界）。A 外框上每一點到 B 外框最近的距離，反過來再算一次，各項取比較大的那個。
    其中一張沒有外框（整張不透明或整張透明）就回 None。fine 是先放大幾倍再量，放大 2 倍可以量到半個像素。

    注意：整個人只是平移時，跟移動方向平行的那幾段外框是沿著自己滑過去，距離接近 0，所以中位數大約是位移量的七成，最大值才接近位移量。"""
    nd = _nd()
    if np.shape(alpha_a) != np.shape(alpha_b):
        raise ValueError("比輪廓的兩張圖要一樣大")
    ea, eb = _outline(alpha_a, fine), _outline(alpha_b, fine)
    if not ea.any() or not eb.any():
        return None
    ys, xs = np.nonzero(ea | eb)                                 # 只留有外框的那一塊，省記憶體
    box = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
    ea, eb = ea[box], eb[box]
    da = nd.distance_transform_edt(~eb)[ea]
    db = nd.distance_transform_edt(~ea)[eb]
    return {"中位數_px": round(float(max(np.median(da), np.median(db))) / fine, 2),
            "九成五_px": round(float(max(np.percentile(da, 95), np.percentile(db, 95))) / fine, 2),
            "最大_px": round(float(max(da.max(), db.max())) / fine, 2)}


def colour(a, b, mask) -> dict | None:
    """遮罩裡同一個位置的顏色差幾階（0 到 255）。每個像素取紅綠藍三個差的平均，再看中位數和第 95 百分位。
    「各色版」是紅、綠、藍各自差的中位數；「偏向」是算圖減照片的中位數（正的是算圖比較亮），看得出偏哪個顏色。遮罩是空的就回 None。"""
    m = np.asarray(mask) > 0.5
    if not m.any():
        return None
    d = (_rgb3(b)[m].astype(np.float64) - _rgb3(a)[m]) * 255.0
    each = np.abs(d)
    return {"中位數_階": _r(np.median(each.mean(axis=1))), "九成五_階": _r(np.percentile(each.mean(axis=1), 95)),
            "各色版": [_r(v) for v in np.median(each, axis=0)], "偏向": [_r(v) for v in np.median(d, axis=0)]}


def psnr(a, b, mask) -> float:
    """遮罩裡的 PSNR（dB，越高越像）。完全一樣回 99。"""
    m = np.asarray(mask) > 0.5
    if not m.any():
        return 0.0
    mse = float(((_rgb3(a)[m].astype(np.float64) - _rgb3(b)[m]) ** 2).mean())
    return 99.0 if mse == 0 else round(10 * math.log10(1.0 / mse), 2)


def ssim(a, b, mask) -> float:
    """遮罩裡的 SSIM（0 到 1，1 是一模一樣）。看的是明暗的結構像不像，用寬 1.5 像素的鐘形視窗，只統計遮罩裡的像素。"""
    nd = _nd()
    m = np.asarray(mask) > 0.5
    if not m.any():
        return 0.0
    x, y = _grey(a).astype(np.float64), _grey(b).astype(np.float64)
    mx, my = nd.gaussian_filter(x, 1.5), nd.gaussian_filter(y, 1.5)
    vx, vy, vxy = nd.gaussian_filter(x * x, 1.5) - mx * mx, nd.gaussian_filter(y * y, 1.5) - my * my, nd.gaussian_filter(x * y, 1.5) - mx * my
    c1, c2 = 0.01 ** 2, 0.03 ** 2
    score = ((2 * mx * my + c1) * (2 * vxy + c2)) / ((mx * mx + my * my + c1) * (vx + vy + c2))
    return round(float(score[m].mean()), 3)


def _fine_lines(x) -> np.ndarray:
    """只留細紋路：灰階減掉模糊過的自己。"""
    g = _grey(x).astype(np.float64)
    return g - _nd().gaussian_filter(g, SOFT)


def _detail_of(fa: np.ndarray, fb: np.ndarray, mask) -> dict | None:
    m = np.asarray(mask) > 0.5
    if not m.any():
        return None
    ea, eb = (math.sqrt(float((f[m] ** 2).mean())) * 255.0 for f in (fa, fb))
    if ea < NO_DETAIL:
        return None
    return {"細節保留率": round(eb / ea, 3), "照片細節量": round(ea, 3), "算圖細節量": round(eb, 3)}


def detail(a, b, mask) -> dict | None:
    """算圖的細紋路還剩照片的幾成（a 是照片、b 是算圖）。兩張各自轉灰階、減掉模糊過的自己，只留細紋路，在遮罩裡量它有多強。

    「細節保留率」1 是一樣銳利，0.5 是細節只剩一半（糊掉了），超過 1.2 通常是算圖有雜點。細節量的單位是階（0 到 255）。
    這一項不用兩張圖對得很準，偏一兩個像素不影響。照片本身幾乎沒有細紋路（一片平的顏色），或遮罩是空的，回 None。
    遮罩不要貼著人的外框：人和黑底的交界對比很強，會蓋過皮膚和頭髮本身的紋路（measure 會自己往裡縮，直接呼叫時要自己避開）。"""
    return _detail_of(_fine_lines(a), _fine_lines(b), mask)


def _weave(x) -> tuple[np.ndarray, np.ndarray]:
    """每個像素的紋路走向（0 到 180 度，從水平往下轉，沒有正反之分）和走向有多明顯。
    做法是結構張量：把附近的明暗變化方向收集起來，看它們最一致的方向；紋路的走向跟明暗變化的方向垂直。"""
    nd = _nd()
    g = _grey(x).astype(np.float64)
    gx, gy = nd.gaussian_filter(g, GRAD, order=(0, 1)), nd.gaussian_filter(g, GRAD, order=(1, 0))
    jxx, jyy, jxy = nd.gaussian_filter(gx * gx, WEAVE), nd.gaussian_filter(gy * gy, WEAVE), nd.gaussian_filter(gx * gy, WEAVE)
    return (np.degrees(0.5 * np.arctan2(2 * jxy, jxx - jyy)) + 90.0) % 180.0, np.hypot(jxx - jyy, 2 * jxy)


def _orientation_of(wa: tuple, wb: tuple, mask) -> dict | None:
    (ta, sa), (tb, _) = wa, wb
    ok = (np.asarray(mask) > 0.5) & (sa > 1e-14)                # 照片上完全平的地方沒有走向可言
    if ok.sum() < FEW:
        return None
    use = ok & (sa >= np.median(sa[ok]))                         # 只看照片上走向明顯的那一半
    if use.sum() < FEW:
        return None
    d = np.abs(ta[use] - tb[use]) % 180.0
    d = np.minimum(d, 180.0 - d)                                 # 10 度和 170 度其實只差 20 度
    return {"方向差中位數_度": round(float(np.median(d)), 1), "方向差九成五_度": round(float(np.percentile(d, 95)), 1), "像素數": int(use.sum())}


def orientation(a, b, mask) -> dict | None:
    """紋路（髮絲）的走向，算圖跟照片差幾度（a 是照片、b 是算圖）。0 是完全一樣，最大 90。

    只統計遮罩裡、照片上走向最明顯的那一半像素（頭髮、眉毛這種有絲的地方）；皮膚這種沒有固定走向的地方本來就不準。
    算圖在那些地方沒有絲的話，量到的會接近亂數（中位數 45 度上下）。能用的像素不到 200 個回 None。遮罩同樣不要貼著人的外框。"""
    return _orientation_of(_weave(a), _weave(b), mask)


def points(pa, pb) -> dict | None:
    """兩組 2D 特徵點（各 N 個、順序一樣）每一點差幾個像素。有一邊是空值（NaN）的點不算。一個能比的點都沒有就回 None。"""
    pa, pb = np.asarray(pa, dtype=np.float64).reshape(-1, 2), np.asarray(pb, dtype=np.float64).reshape(-1, 2)
    if pa.shape != pb.shape:
        raise ValueError("兩組特徵點的數量要一樣")
    d = np.hypot(*(pa - pb).T)
    d = d[np.isfinite(d)]
    if not len(d):
        return None
    return {"中位數_px": round(float(np.median(d)), 2), "九成五_px": round(float(np.percentile(d, 95)), 2), "最大_px": round(float(d.max()), 2), "點數": int(len(d))}


def measure(photo, render, mask=None, pa=None, pb=None, regions: dict | None = None, unit_px: float | None = None, marks: dict | None = None) -> dict:
    """照片和算圖全部量一次。photo、render 是 load() 讀出來的陣列，或直接給檔名。

    unit_px：照片上虹膜的直徑是幾個像素。有給的話，特徵點的誤差會多換算成公釐，門檻也改用公釐的。

    mask：只比這個範圍（跟照片一樣大，例如只比頭和手）；沒給就比兩張都不透明的地方。
    pa、pb：照片和算圖上的 2D 特徵點，各自用自己那張圖的像素座標（左上角是 0,0，第一個像素的中心是 0.5,0.5）。
    marks：名稱 →（照片上的點, 算圖上的點），臉以外的（手指、身體）。各自出數字，放在結果的「其他的點」，不訂門檻。
    regions：名稱 → 遮罩（跟照片一樣大，例如 臉、頭髮、手、身體）。有給就每一區各算一次顏色、細節、方向，放在結果的「分區」。
            照片上沒有這一區（遮罩是空的，或都落在透明的地方）時，那一區是 None。
    算圖跟照片不一樣大時，縮放成照片的大小再比，結果裡會有「縮放過」；位移、輪廓、特徵點的像素數都是照片原本大小的像素。"""
    nd = _nd()
    photo, render = _arr(photo), _arr(render)
    h, w = photo.shape[:2]
    out, notes = {"尺寸": [w, h]}, []
    fa, aa, fb, ab = _flat(photo), photo[..., 3], _flat(render), render[..., 3]
    sx, sy = w / render.shape[1], h / render.shape[0]
    if render.shape[:2] != (h, w):
        fb, ab = _resize(fb, (w, h)), _resize(ab, (w, h))
        out["縮放過"] = True
        if abs(sx / sy - 1) > 0.01:
            notes.append("算圖的長寬比跟照片不一樣，是拉成一樣大再比的")
    masks = {None: mask, **(regions or {})}
    for name, m in masks.items():
        if m is not None and np.shape(m) != (h, w):
            raise ValueError("遮罩要跟照片一樣大" + ("" if name is None else f"（{name}）"))
    masks = {name: None if m is None else np.asarray(m, dtype=np.float32) for name, m in masks.items()}
    k = 1.0
    if max(h, w) > LONG:                                        # 太大的先縮小再量，量到的像素數最後除以 k 換回原本的大小
        k = LONG / max(h, w)
        small = (max(1, round(w * k)), max(1, round(h * k)))
        fa, aa, fb, ab = (_resize(v, small) for v in (fa, aa, fb, ab))
        masks = {name: None if m is None else _resize(m, small) for name, m in masks.items()}
    seen = (aa > 0.5) & (ab > 0.5)                               # 兩張都不透明的地方
    mask = masks.pop(None)
    both = seen if mask is None else mask > 0.5
    core = nd.binary_erosion(seen, iterations=INSET, border_value=1)

    def inner(m):                                                # 量細節和方向時避開人的外框；縮完剩太少就用原本的範圍
        c = m & core
        return c if c.sum() >= FEW else m

    dx, dy = shift(fa, fb, None if mask is None else both)
    out["位移_px"] = [_r(dx / k), _r(dy / k)]
    out["位移量_px"] = _r(math.hypot(dx, dy) / k)
    edge = contour(aa, ab)
    if edge is None:
        notes.append("沒有輪廓可比")
    out["輪廓"] = None if edge is None else {key: _r(v / k) for key, v in edge.items()}
    out["顏色"] = colour(fa, fb, both)
    if out["顏色"] is None:
        notes.append("沒有重疊的範圍可比")
    out["psnr_dB"], out["ssim"] = psnr(fa, fb, both), ssim(fa, fb, both)
    lines, weave = (_fine_lines(fa), _fine_lines(fb)), (_weave(fa), _weave(fb))        # 整張只算一次，各區共用
    out["細節"], out["方向"] = _detail_of(*lines, inner(both)), _orientation_of(*weave, inner(both))
    if regions:
        out["分區"] = {}
        for name, m in masks.items():
            if m is None or not ((m > 0.5) & (aa > 0.5)).any():
                out["分區"][name] = None
                continue
            part = (m > 0.5) & seen
            out["分區"][name] = {"像素數": int(part.sum()), "顏色": colour(fa, fb, part),
                                 "細節": _detail_of(*lines, inner(part)), "方向": _orientation_of(*weave, inner(part))}
    def far(a, b):
        got = points(a, np.asarray(b, dtype=np.float64).reshape(-1, 2) * (sx, sy))
        if got and unit_px and unit_px > 0:
            mm = IRIS_MM / float(unit_px)
            got.update({"虹膜_px": round(float(unit_px), 2), "中位數_公釐": round(got["中位數_px"] * mm, 2), "九成五_公釐": round(got["九成五_px"] * mm, 2)})
        return got
    if pa is not None and pb is not None:
        out["特徵點"] = far(pa, pb)
        if out["特徵點"] is None:
            notes.append("沒有特徵點可比")
    if marks:
        out["其他的點"] = {name: far(*pair) for name, pair in marks.items()}
    if notes:
        out["注意"] = notes
    return out


def _tone_and_detail(got: dict, g: dict, where: str, empty: str) -> list[str]:
    bad = []
    tone, fine = got.get("顏色"), got.get("細節")
    if tone is None:
        bad.append(where + empty)
    elif tone["中位數_階"] > g["顏色中位數_階"]:
        bad.append(f"{where}顏色一般差 {tone['中位數_階']} 階（門檻 {g['顏色中位數_階']}，一階是 0 到 255 的 1）")
    if fine and fine["細節保留率"] < g["細節保留率_最低"]:
        bad.append(f"{where}細節只剩照片的 {round(fine['細節保留率'] * 100)}%，看起來會糊（門檻 {round(g['細節保留率_最低'] * 100)}%）")
    return bad


def judge(m: dict, gates: dict = GATES) -> list[str]:
    """沒過門檻的項目，每項一句白話。空的清單就是過關。量不到的項目（沒有輪廓、沒給特徵點、照片沒有細節）不算沒過。
    有分區時，每一區的顏色和細節各自套同樣的門檻，句子前面加區名。方向還沒有門檻，只報數字。"""
    g = {**GATES, **gates}
    bad = []
    if m["位移量_px"] > g["位移_px"]:
        bad.append(f"整體偏了 {m['位移量_px']} 像素（門檻 {g['位移_px']}）")
    edge = m.get("輪廓")
    if edge:
        if edge["中位數_px"] > g["輪廓中位數_px"]:
            bad.append(f"外框一般差 {edge['中位數_px']} 像素（門檻 {g['輪廓中位數_px']}）")
        if edge["九成五_px"] > g["輪廓九成五_px"]:
            bad.append(f"外框差比較多的地方到 {edge['九成五_px']} 像素（門檻 {g['輪廓九成五_px']}）")
    bad += _tone_and_detail(m, g, "", "兩張圖沒有重疊的範圍，顏色量不了")
    for name, part in (m.get("分區") or {}).items():
        if part is not None:
            bad += _tone_and_detail(part, g, f"{name}：", "算圖在這一區是空的，顏色量不了")
    marks = m.get("特徵點")
    if marks and "中位數_公釐" in marks:                           # 知道虹膜多大：用公釐的門檻
        if marks["中位數_公釐"] > g["特徵點中位數_公釐"]:
            bad.append(f"臉上的點一般差 {marks['中位數_公釐']} 公釐（{marks['中位數_px']} 像素；門檻 {g['特徵點中位數_公釐']} 公釐）")
        if marks["九成五_公釐"] > g["特徵點九成五_公釐"]:
            bad.append(f"臉上的點差比較多的到 {marks['九成五_公釐']} 公釐（{marks['九成五_px']} 像素；門檻 {g['特徵點九成五_公釐']} 公釐）")
    elif marks:
        if marks["中位數_px"] > g["特徵點中位數_px"]:
            bad.append(f"特徵點一般差 {marks['中位數_px']} 像素（門檻 {g['特徵點中位數_px']}）")
        if marks["九成五_px"] > g["特徵點九成五_px"]:
            bad.append(f"特徵點差比較多的到 {marks['九成五_px']} 像素（門檻 {g['特徵點九成五_px']}）")
    return bad


def _heat(levels: np.ndarray) -> np.ndarray:
    """差幾階（0 到 255）換成熱圖的顏色：0 是黑，FULL_DIFF 以上全亮。"""
    t = np.clip(levels / FULL_DIFF, 0, 1)
    return np.stack([np.interp(t, HEAT[:, 0], HEAT[:, c]) for c in (1, 2, 3)], axis=2)


def sheet(photo, render, out: Path, stem: str, width: int = 1280) -> dict:
    """存四張一樣大的 JPEG 給人看，回傳檔名：photo、render（網頁滑桿切換用）、blend（各半透明疊在一起）、diff（差異熱圖）。
    寬度最多 width，照片比它小就用照片原本的大小。都是新開的圖，不帶原檔的拍攝資訊。"""
    from PIL import Image
    photo, render = _arr(photo), _arr(render)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    h, w = photo.shape[:2]
    size = (min(width, w), max(1, round(h * min(width, w) / w)))
    fit = lambda x: x if x.shape[:2] == (size[1], size[0]) else _resize(x, size)
    a, b = fit(_flat(photo)), fit(_flat(render))                # 差異照量數字的方式算（黑底）
    sa, sb = fit(_shown(photo)), fit(_shown(render))            # 給人看的墊同一個灰底
    pictures = {"photo": sa * 255, "render": sb * 255, "blend": (sa + sb) * 127.5, "diff": _heat(np.abs(a - b).mean(axis=2) * 255)}
    names = {}
    for kind, pixels in pictures.items():
        names[kind] = f"{stem}_{kind}.jpg"
        Image.fromarray(np.clip(np.rint(pixels), 0, 255).astype(np.uint8)).save(out / names[kind], quality=90)
    return names


def _over(m: dict, gates: dict) -> float:
    """離門檻最遠的那一項是門檻的幾倍。拿來挑最差的一張。"""
    g = {**GATES, **gates}
    edge, tone, marks, fine = m.get("輪廓") or {}, m.get("顏色"), m.get("特徵點") or {}, m.get("細節")
    unit = "公釐" if "中位數_公釐" in marks else "px"
    pairs = [(m["位移量_px"], "位移_px"), (edge.get("中位數_px"), "輪廓中位數_px"), (edge.get("九成五_px"), "輪廓九成五_px"),
             (tone["中位數_階"] if tone else None, "顏色中位數_階"), (marks.get("中位數_" + unit), "特徵點中位數_" + unit), (marks.get("九成五_" + unit), "特徵點九成五_" + unit)]
    worst = [v / g[key] for v, key in pairs if v is not None] + [math.inf if tone is None else 0.0]
    if fine:
        worst.append(g["細節保留率_最低"] / max(fine["細節保留率"], 1e-6))
    return max(worst)


def _middle(values) -> float | None:
    got = [v for v in values if v is not None]
    return round(float(np.median(got)), 3) if got else None


def run(photos: Path, renders: Path, out: Path, width: int = 1280, gates: dict = GATES, extra=None) -> dict:
    """兩個資料夾照檔名（不含副檔名）配對，一對一對量、判定、存對照圖，寫出 out/overlay.json，回傳同一份內容。
    extra(名稱, 照片, 算圖) 可以回傳要多給 measure() 的東西（特徵點 pa、pb，臉以外的點 marks，虹膜幾個像素 unit_px，分區的遮罩 regions）；回 None 或丟出例外就照一般的量。"""
    photos, renders, out = Path(photos), Path(renders), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    theirs = {}
    for f in sorted(renders.iterdir()):
        if f.suffix.lower() in EXT:
            theirs.setdefault(f.stem, f)
    rows, alone, used = [], [], set()
    for f in sorted(photos.iterdir()):
        if f.suffix.lower() not in EXT:
            continue
        if f.stem not in theirs or f.stem in used:
            alone.append(f.name)
            continue
        used.add(f.stem)
        a, b = load(f), load(theirs[f.stem])
        more = None
        if extra is not None:
            try:
                more = extra(f.stem, a, b)
            except Exception as e:                       # 多量的那一部分出錯，不能讓整張沒有結果
                print(f"「{f.stem}」的特徵點或分區沒有量到：{e}")
        m = measure(a, b, **(more or {}))
        rows.append({"名稱": f.stem, **m, "沒過": judge(m, gates), "圖": sheet(a, b, out, f.stem, width)})
    worst = max(rows, key=lambda r: _over(r, gates)) if rows else None
    result = {"門檻": {**GATES, **gates}, "張數": len(rows), "過關": sum(not r["沒過"] for r in rows),
              "最差": {"名稱": worst["名稱"], "沒過": worst["沒過"]} if worst else None,
              "總結": {"位移_px": _middle(r["位移量_px"] for r in rows), "輪廓中位數_px": _middle(r["輪廓"]["中位數_px"] if r["輪廓"] else None for r in rows),
                       "顏色中位數_階": _middle(r["顏色"]["中位數_階"] if r["顏色"] else None for r in rows),
                       "psnr_dB": _middle(r["psnr_dB"] for r in rows), "ssim": _middle(r["ssim"] for r in rows),
                       "細節保留率": _middle(r["細節"]["細節保留率"] if r["細節"] else None for r in rows),
                       "特徵點中位數_px": _middle((r.get("特徵點") or {}).get("中位數_px") for r in rows),
                       "特徵點中位數_公釐": _middle((r.get("特徵點") or {}).get("中位數_公釐") for r in rows)},
              "落單": {"照片": alone, "算圖": [f.name for s, f in theirs.items() if s not in used]},
              "每張": rows}
    (out / "overlay.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="疊圖驗收：照片和算圖疊在一起差多少")
    ap.add_argument("photos", help="照片資料夾")
    ap.add_argument("renders", help="模型從同一台相機算出來的圖，檔名（不含副檔名）跟照片一樣")
    ap.add_argument("--out", required=True, help="對照圖和 overlay.json 放哪裡")
    ap.add_argument("--width", type=int, default=1280, help="對照圖的寬度（像素）")
    a = ap.parse_args(argv)
    r = run(Path(a.photos), Path(a.renders), Path(a.out), a.width)
    if not r["張數"]:
        print("兩個資料夾裡沒有檔名相同的圖")
        return 2
    for p in r["每張"]:
        edge = "沒有輪廓可比" if p["輪廓"] is None else f"外框差 {p['輪廓']['中位數_px']} 像素"
        tone = "顏色量不了" if p["顏色"] is None else f"顏色差 {p['顏色']['中位數_階']} 階"
        fine = "" if p["細節"] is None else f"、細節剩 {round(p['細節']['細節保留率'] * 100)}%"
        print(f"{p['名稱']}：偏 {p['位移量_px']} 像素、{edge}、{tone}{fine}、{p['psnr_dB']} dB" + ("" if not p["沒過"] else "　沒過：" + "；".join(p["沒過"])))
    print(f"{r['張數']} 張裡 {r['過關']} 張過關" + ("" if r["過關"] == r["張數"] else f"，最差的是 {r['最差']['名稱']}") + f"。對照圖在 {a.out}")
    return 0 if r["過關"] == r["張數"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
