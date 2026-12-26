"""步驟 0：拍攝檢查。挑出清楚的畫面，拍不好就說要重拍哪裡。

    python capture_check.py <影片或照片資料夾> --out <工作資料夾>    # 挑畫面，存到 <工作資料夾>/frames/
    python capture_check.py --angles <工作資料夾>                     # 算完相機位置後，看哪個方向沒拍到

結果寫在 <工作資料夾>/check.json。要重拍時結束碼是 1。
下面的門檻是起始值，還沒有用真的人像影片校過。
"""
from __future__ import annotations

import argparse
import io
import json
import os
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps

import colmap_io as C
import locate

Image.MAX_IMAGE_PIXELS = 110_000_000      # 讀圖工具的上限是這個的兩倍：手機的 2 億像素模式要讀得了
WANT = 120                      # 要挑幾張
LOOK_PER_S = 10                 # 影片每秒看幾張候選
BLUR = 0.35                     # 清晰度不到中位數的這個比例，算糊
BLUR_TOO_MANY = 0.15            # 糊的超過這個比例，整段重拍
ASK, MIN_OK, MIN_GOOD = 20, 16, 50      # 請人拍幾張、拿掉糊的以後至少剩幾張、最好幾張。2026-12-25 用假相簿量過：20 張就全部算得出相機（位置差中位 4.7 mm），50 張差 0.9 mm
SHORT_SIDE = 1080
HOT_WARN, HOT_FAIL = 0.02, 0.08  # 畫面中間全白的比例
DARK_WARN = 0.25
GAP_WARN, GAP_FAIL = 30, 60     # 連續幾度沒拍到
REG_WARN, REG_FAIL = 0.95, 0.80  # 算得出位置的比例
RINGS = 15                      # 相機高低差不到這個度數，算只拍了一圈
HEIC = {".heic", ".heif"}        # iPhone 預設存這種，有些 Android 也是
PHOTO = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"} | HEIC
PLACES = ["起點附近", "起點往右八分之一圈", "起點往右四分之一圈", "起點往右八分之三圈", "起點的正對面", "起點往左八分之三圈", "起點往左四分之一圈", "起點往左八分之一圈"]


def measure(im: Image.Image) -> dict:
    """畫面中間六成的清晰度、過曝比例、太暗比例。人在中間，背景糊沒關係。"""
    w, h = im.size
    g = im.crop((int(w * 0.2), int(h * 0.2), int(w * 0.8), int(h * 0.8)))
    k = 1440 / max(g.size)
    if k < 1:
        g = g.resize((max(3, round(g.size[0] * k)), max(3, round(g.size[1] * k))), Image.BILINEAR)
    a = np.asarray(g.convert("RGB"), np.float32)
    lum = a @ np.array([0.299, 0.587, 0.114], np.float32)
    lap = 4 * lum[1:-1, 1:-1] - lum[:-2, 1:-1] - lum[2:, 1:-1] - lum[1:-1, :-2] - lum[1:-1, 2:]
    return {"sharp": float(lap.var()), "hot": float((a.max(2) >= 250).mean()), "dark": float((lum <= 8).mean())}


def _exposure(im: Image.Image) -> float | None:
    """快門時間乘感光度。照片沒有記就回 None。"""
    try:
        e = im.getexif().get_ifd(0x8769)
        t, iso = e.get(33434), e.get(34855)
        iso = iso[0] if isinstance(iso, (tuple, list)) else iso
        return float(t) * float(iso) if t and iso else None
    except (AttributeError, TypeError, ValueError, ZeroDivisionError):
        return None


def _lens(im: Image.Image) -> list:
    """用哪顆鏡頭、放大幾倍拍的：（焦距, 換算 35 公釐底片的焦距, 數位變焦）。照片沒有記的是 None。"""
    try:
        e = im.getexif().get_ifd(0x8769)
        got = [round(float(e[k]), 2) if e.get(k) else None for k in (37386, 41989, 41988)]
    except (AttributeError, TypeError, ValueError, ZeroDivisionError):
        return [None] * 3
    return got[:2] + [None if got[2] == 1 else got[2]]                         # 放大 1 倍就是沒有放大


def _screen(im: Image.Image, profile: bytes) -> Image.Image:
    """照片裡註明的顏色（例如 iPhone 的 Display P3）換成一般螢幕的 sRGB。註明讀不懂就照原樣。"""
    try:
        own = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        if "srgb" in ImageCms.getProfileDescription(own).lower():
            return im
        return ImageCms.profileToProfile(im, own, ImageCms.createProfile("sRGB"), ImageCms.Intent.RELATIVE_COLORIMETRIC, im.mode, flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
    except (ImageCms.PyCMSError, OSError, ValueError):
        return im


def open_photo(p: Path) -> tuple[Image.Image, dict]:
    """打開一張照片：轉正、換成一般螢幕的顏色，拍攝資訊不留。回傳（畫面, {"exposure": 曝光量, "lens": 哪顆鏡頭}）。有透明度的留著透明度。

    手機常用廣色域存照片，數字直接拿來用，皮膚會變灰一點。
    """
    if p.suffix.lower() in HEIC:
        try:
            import pi_heif
        except ImportError:
            raise SystemExit("讀 HEIC 照片要 pi-heif，這台還沒裝：python host/install.py deps") from None
        pi_heif.register_heif_opener()
    with Image.open(p) as im:
        shot, profile = {"exposure": _exposure(im), "lens": _lens(im)}, im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else "RGB")
    if profile:
        im = _screen(im, profile)
    im.info = {}
    return im, shot


def _row(label, im: Image.Image, shot: dict) -> dict:
    return {"from": label, "side": min(im.size), "size": list(im.size), **shot, **measure(im)}


def _save(im: Image.Image, to: Path, max_side: int) -> None:
    if max(im.size) > max_side:
        k = max_side / max(im.size)
        im = im.resize((round(im.size[0] * k), round(im.size[1] * k)), Image.LANCZOS)
    im.save(to, compress_level=3)


def workers(files: list[Path]) -> int:
    """同時處理幾張照片。一張大約要「像素數 × 12 位元組」的主記憶體，最多用掉現在空著的一半。"""
    big = 0
    for p in files[:3]:
        try:
            with Image.open(p) as im:
                big = max(big, im.size[0] * im.size[1])
        except Exception:                                                       # 打不開的，等一下會記下來
            continue
    spare = locate.spare_memory_gb() or 4
    return max(1, min(8, os.cpu_count() or 1, int(spare / 2 * 2 ** 30 / (big * 12 or 1))))


def album(src: Path, frames: Path, max_side: int, broken: list[str]) -> list[dict]:
    """資料夾裡的照片每一張都留，好幾張同時做。打不開的不停下來，檔名記在 broken；留下的照檔名排、編號連著。"""
    files = sorted(p for p in src.iterdir() if p.suffix.lower() in PHOTO)

    def one(i: int, p: Path) -> dict | None:
        try:
            im, shot = open_photo(p)
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):          # 沒傳完、壞掉、大得離譜的檔
            return None
        im = im.convert("RGB")
        _save(im, frames / f"t_{i}.png", max_side)
        return _row(p.name, im, shot)

    with ThreadPoolExecutor(workers(files)) as pool:
        got = list(pool.map(one, range(len(files)), files))
    rows = []
    for i, (p, row) in enumerate(zip(files, got)):
        if row is None:
            broken.append(p.name)
            continue
        row["file"] = f"f_{len(rows) + 1:04d}.png"
        os.replace(frames / f"t_{i}.png", frames / row["file"])
        rows.append(row)
    return rows


def video(src: Path, look: int = LOOK_PER_S):
    """影片每秒取 look 張，回傳（第幾秒, 畫面, 拍攝資訊）。回傳的第一項是每個時間窗該有幾張候選的估計用總數。"""
    try:
        import cv2
    except ImportError:
        raise SystemExit("讀影片要 OpenCV：pip install opencv-python-headless")
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise SystemExit("打不開這個影片：" + src.name)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step, i = max(1, round(fps / look)), 0
    yield max(0, int(cap.get(cv2.CAP_PROP_FRAME_COUNT))) // step
    while cap.grab():
        if i % step == 0:
            ok, bgr = cap.retrieve()
            if ok:
                yield i / fps, Image.fromarray(np.ascontiguousarray(bgr[:, :, ::-1])), {"exposure": None, "lens": None}
        i += 1
    cap.release()


def scan(src: Path, out: Path, want: int = WANT, max_side: int = 3840, broken: list[str] | None = None) -> list[dict]:
    """挑畫面存到 out/frames/，回傳每張的量測。影片：每個時間窗留最清楚的一張；照片：每張都留，打不開的檔名放進 broken。"""
    frames = out / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    for old in [*frames.glob("f_*.png"), *frames.glob("t_*.png")]:          # 重跑時清掉上一次挑的
        old.unlink()
    if src.is_dir():
        return album(src, frames, max_side, [] if broken is None else broken)
    if not src.is_file():
        raise SystemExit("找不到：" + src.name)
    items = video(src)
    size = max(1, next(items) // want) if want else 1
    rows, best = [], None

    def flush():
        nonlocal best
        if best is None:
            return
        row, im = best
        row["file"] = f"f_{len(rows) + 1:04d}.png"
        _save(im, frames / row["file"], max_side)
        rows.append(row)
        best = None

    for k, (label, im, shot) in enumerate(items):
        if k % size == 0:
            flush()
        row = _row(label, im, shot)
        if best is None or row["sharp"] > best[0]["sharp"]:
            best = (row, im)
    flush()
    return rows


def _names(names: list[str]) -> str:
    return "、".join(names[:5]) + (" 等" if len(names) > 5 else "")


def _spans(bad: list[dict], is_video: bool) -> str:
    if not is_video:
        return _names([str(r["from"]) for r in bad])
    out, start, last = [], None, None
    for t in sorted(float(r["from"]) for r in bad):
        if start is None:
            start = last = t
        elif t - last <= 2.0:
            last = t
        else:
            out.append((start, last))
            start = last = t
    out.append((start, last))
    return "、".join(f"第 {a:.0f} 秒" if b - a < 1 else f"第 {a:.0f} 到 {b:.0f} 秒" for a, b in out[:6]) + (" 等" if len(out) > 6 else "")


def judge(rows: list[dict], is_video: bool) -> dict:
    """看量測決定能不能用。回傳要重拍的原因、要注意的事、留下和拿掉的檔名。"""
    if not rows:
        return {"ok": False, "重拍": ["讀不到任何畫面"], "注意": [], "用": [], "拿掉": []}
    retake, note = [], []
    mid = statistics.median(r["sharp"] for r in rows)
    blurry = [r for r in rows if r["sharp"] < BLUR * mid]
    keep = [r for r in rows if r["sharp"] >= BLUR * mid]
    if blurry:
        msg = f"{len(blurry)} 張是糊的（{_spans(blurry, is_video)}），已經拿掉"
        if len(blurry) > BLUR_TOO_MANY * len(rows):
            retake.append(msg + "。糊的太多：手拿穩、繞慢一點，光線要夠亮")
        else:
            note.append(msg)
    if len(keep) < MIN_OK:
        retake.append(f"清楚的畫面只有 {len(keep)} 張，至少要 {ASK} 張。" + ("影片拍 30 秒以上，繞慢一點" if is_video else "多拍一些，每隔 10 度左右一張"))
    elif len(keep) < MIN_GOOD:
        note.append(f"清楚的畫面有 {len(keep)} 張，偏少，做得出來但比較糊。{MIN_GOOD} 張以上比較細")
    side = statistics.median(r["side"] for r in keep)
    if side < SHORT_SIDE:
        note.append(f"畫面短邊只有 {int(side)} 像素，特寫會糊。用 4K 拍")
    hot = statistics.median(r["hot"] for r in keep)
    if hot >= HOT_FAIL:
        retake.append("畫面中間有一大片全白（過曝），那裡的皮膚細節救不回來。把光調柔、曝光調低")
    elif hot >= HOT_WARN:
        note.append("畫面中間有些地方全白（過曝），那裡的皮膚細節會不見")
    if statistics.median(r["dark"] for r in keep) >= DARK_WARN:
        note.append("畫面太暗，暗的地方會有雜點。光線加強")
    exp = [r["exposure"] for r in keep if r.get("exposure")]
    if len(exp) >= 0.8 * len(keep) and max(exp) > 2 * min(exp):
        note.append("每張照片的曝光不一樣，流程會自己拉平。下次拍的時候鎖定曝光，皮膚會更細")
    return {"ok": not retake, "重拍": retake, "注意": note, "用": [r["file"] for r in keep], "拿掉": [r["file"] for r in blurry]}


def where(az: float) -> str:
    return PLACES[int(((az + 22.5) % 360) // 45)]


def angles(data: Path) -> dict:
    """相機位置算出來之後：有幾張算得出位置、哪個方向沒拍到、有沒有拍高低兩圈。"""
    sparse = C.find_sparse(data / "train")
    if sparse is None:
        return {"ok": False, "重拍": ["找不到相機位置（train/sparse/）。先算相機位置"], "注意": []}
    imgs = C.read_images(sparse)
    total = len(list((data / "frames").glob("*.png"))) or len(imgs)
    if len(imgs) < 3:
        return {"ok": False, "重拍": [f"{total} 張裡只有 {len(imgs)} 張算得出拍攝位置，沒辦法用"], "注意": []}
    retake, note = [], []
    o, share = C.orbit(imgs), len(imgs) / total
    lost = f"{total} 張裡只有 {len(imgs)} 張算得出拍攝位置"
    if share < REG_FAIL:
        retake.append(lost + "。通常是畫面糊、移動太快，或背景太單調（整面白牆）。背景留一些有花紋的東西再拍")
    elif share < REG_WARN:
        note.append(lost)
    az = np.sort(o["az"])
    gaps = [(float(a), float(b)) for a, b in zip(az, np.append(az[1:], az[0] + 360)) if b - a >= GAP_WARN]
    for a, b in sorted(gaps, key=lambda g: g[0] - g[1]):
        text = f"{where((a + b) / 2)}有 {round(b - a)} 度沒拍到"
        if b - a >= GAP_FAIL:
            retake.append(text + "。要能轉一整圈看，每個方向都要拍到")
        else:
            note.append(text + "，那個方向會比較糊")
    lo, hi = (float(v) for v in np.percentile(o["el"], [2, 98]))
    if hi - lo < RINGS:
        note.append("只拍了同一個高度的一圈，頭頂和下巴底下會糊。再補略高、略低各一圈")
    return {"ok": not retake, "重拍": retake, "注意": note, "算得出位置": len(imgs), "畫面": total,
            "最大缺口": round(C.biggest_gap(o["az"])), "相機高低": [round(lo), round(hi)]}


def show(rep: dict) -> None:
    for title, key in (("要重拍：", "重拍"), ("要注意：", "注意")):
        if rep.get(key):
            print(title)
            for s in rep[key]:
                print("  - " + s)
    if rep["ok"] and not rep.get("注意"):
        print("沒有問題")


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="拍攝檢查：挑清楚的畫面，說要重拍哪裡")
    ap.add_argument("src", nargs="?", help="影片檔，或放照片的資料夾")
    ap.add_argument("--out", help="工作資料夾")
    ap.add_argument("--angles", help="工作資料夾：相機位置算完後，看哪個方向沒拍到")
    ap.add_argument("--want", type=int, default=WANT, help="影片要挑幾張")
    ap.add_argument("--max-side", type=int, default=3840)
    a = ap.parse_args(argv)
    if not a.angles and not (a.src and a.out):
        ap.error("要給影片或照片資料夾和 --out，或是 --angles <工作資料夾>")
    data = Path(a.angles or a.out)
    note = data / "check.json"
    saved = json.loads(note.read_text(encoding="utf-8")) if note.exists() else {}
    if a.angles:
        rep = saved["角度"] = angles(data)
    else:
        src = Path(a.src)
        broken = []
        rows = scan(src, data, a.want, a.max_side, broken)
        rep = judge(rows, src.is_file())
        if broken:
            rep["注意"].insert(0, f"{len(broken)} 張打不開（{_names(broken)}），沒有用")
        for name in rep["拿掉"]:
            (data / "frames" / name).unlink(missing_ok=True)
        saved = {"畫面": rep, "量測": rows}
        print(f"留下 {len(rep['用'])} 張，存在 frames/")
    note.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    show(rep)
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
