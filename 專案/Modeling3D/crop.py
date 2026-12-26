"""步驟 3：裁切整理。訓練出來的模型帶著房間和飄浮的雜點，這支只留下人。

    python crop.py <工作資料夾>                # 讀 out/ 裡最新的 export_*.ply 和 train/sparse/，寫 out/subject.ply 和 out/subject.json

怎麼判斷哪些是人：
1. 有去背過的畫面時：一個點在「看得到它的那些畫面」裡，要有八成以上落在人的身上才留。
   這樣全身加近拍也能用：近拍臉的畫面看不到腳，不會因此把腳裁掉；牆、地板、家具落在去背後透明的地方，會被拿掉。
   沒有去背時退回舊做法：離得比較遠的那一半畫面，每一張都拍得到的範圍才留。
2. 特別大的一團拿掉（通常是糊成一片的背景）。
3. 跟最大那一塊沒有連在一起的拿掉（飄在空中的雜點）。

留下來的點只改大小，把訓練工具畫圖時多抹開的那一圈寫進去（spread）。顏色、位置、不透明度都不動。
擺正要用的旋轉寫在 subject.json，由 blender_build.py 套用：頭頂朝上，第一張畫面的方向當正面。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

import colmap_io as C

TYPES = {"float": "<f4", "float32": "<f4", "double": "<f8", "float64": "<f8", "uchar": "u1", "uint8": "u1", "char": "i1", "int8": "i1",
         "short": "<i2", "int16": "<i2", "ushort": "<u2", "uint16": "<u2", "int": "<i4", "int32": "<i4", "uint": "<u4", "uint32": "<u4"}
SEEN = 0.9          # 沒有去背時：離得遠的那一半畫面，至少這個比例拍得到，才算在拍攝範圍裡
ON_BODY = 0.8       # 有去背時：看得到這個點的畫面裡，至少這個比例是落在人身上
MIN_SEEN = 0.08     # 有去背時：至少要被這個比例的畫面看到（而且不少於 3 張），不然資料太少不可信
SOFT = 0.15         # 去背後不透明度超過這個值就算「人身上」；設得寬，髮絲邊緣才不會被切掉
MATTE_SIDE = 384    # 判斷用的去背圖縮到長邊這麼大就夠了
BLOB = 0.25         # 一顆的大小超過主體半徑的這個比例，算背景糊成的一團
SOLID = 0.3         # 不透明度超過這個值的點，才拿來判斷連不連在一起
GRID = 64           # 判斷連不連在一起時，最長邊切成幾格
BLUR = 0.3          # 訓練工具（Brush 0.3.0）畫每一顆點時，在畫面上固定多抹開這麼多平方像素
FINEST = 0.1        # 一個像素有多大：看得到這個點的畫面有遠有近，照最細的這一成算
SPOTS = 200         # 算一個像素有多大時，最長邊切成幾格，同一格的點一起算


def read_ply(path: Path):
    """讀高斯潑濺的 .ply（二進位）。回傳檔頭的每一行和資料。"""
    with open(path, "rb") as f:
        head = b""
        while not head.endswith(b"end_header\n"):
            line = f.readline()
            if not line or len(head) > 65536:
                raise ValueError("這不是 .ply 檔")
            head += line
        at = f.tell()
    lines = head.decode("ascii").splitlines()
    if "format binary_little_endian 1.0" not in lines or sum(s.startswith("element ") for s in lines) != 1:
        raise ValueError("只收二進位、只有點的 .ply")
    n = int(next(s for s in lines if s.startswith("element vertex")).split()[-1])
    dtype = np.dtype([(s.split()[2], TYPES[s.split()[1]]) for s in lines if s.startswith("property ")])
    return lines, np.fromfile(path, dtype=dtype, count=n, offset=at)


def extent(xyz: np.ndarray, rotation) -> tuple[np.ndarray, np.ndarray]:
    """人擺正（rotation）之後佔的範圍：最小角、最大角。上下各去掉千分之五，飄在外面的幾顆點不算。

    人多大、在場景裡站哪裡、臉的取景，都要用這一個算，各算各的就會對不起來。
    要先把每個點擺正再量：相機算出來的世界是歪的，量歪的外框再轉正會大一倍（2026-12-25 整輪實跑抓到）。
    """
    stood = np.asarray(xyz, np.float64) @ np.asarray(rotation, np.float64).T
    return np.percentile(stood, 0.5, axis=0), np.percentile(stood, 99.5, axis=0)


def count(path: Path) -> int:
    """這個模型有幾個點。只讀檔頭。"""
    with open(path, "rb") as f:
        for line in f:
            if line.startswith(b"element vertex"):
                return int(line.split()[-1])
            if line.startswith(b"end_header"):
                break
    raise ValueError("這不是 .ply 檔")


def write_ply(path: Path, lines: list[str], data: np.ndarray) -> None:
    head = "\n".join(re.sub(r"^element vertex \d+$", f"element vertex {len(data)}", s) for s in lines) + "\n"
    with open(path, "wb") as f:
        f.write(head.encode("ascii"))
        f.write(data.tobytes())


def seen_share(xyz: np.ndarray, images: list[dict], cams: dict) -> np.ndarray:
    """每個點被幾成的畫面拍到。"""
    count = np.zeros(len(xyz), np.int32)
    for im in images:
        c = cams[im["camera_id"]]
        p = xyz @ C.rotation(im["q"]).T.astype(np.float32) + np.asarray(im["t"], np.float32)
        z = np.where(p[:, 2] > 1e-6, p[:, 2], np.inf)
        u, v = c["fx"] * p[:, 0] / z + c["cx"], c["fy"] * p[:, 1] / z + c["cy"]
        count += (p[:, 2] > 1e-6) & (u >= 0) & (u <= c["w"]) & (v >= 0) & (v <= c["h"])
    return count / max(1, len(images))


def _project(xyz: np.ndarray, im: dict, c: dict):
    """點投影到這張畫面：回傳（u, v, 有沒有落在畫面裡）。"""
    p = xyz @ C.rotation(im["q"]).T.astype(np.float32) + np.asarray(im["t"], np.float32)
    z = np.where(p[:, 2] > 1e-6, p[:, 2], np.inf)
    u, v = c["fx"] * p[:, 0] / z + c["cx"], c["fy"] * p[:, 1] / z + c["cy"]
    return u, v, (p[:, 2] > 1e-6) & (u >= 0) & (u < c["w"]) & (v >= 0) & (v < c["h"])


def mattes(folder: Path, images: list[dict], side: int = MATTE_SIDE) -> dict[str, np.ndarray]:
    """每張畫面去背後的不透明度（縮小過的）。畫面沒有透明資訊（沒去背）就不在回傳裡。真照片的複本只留一份，免得同一個角度被算很多次。"""
    from PIL import Image
    out, anchored = {}, False
    for im in images:
        f = folder / im["name"]
        if C.is_anchor(im["name"]):
            if anchored:
                continue
            anchored = True
        if not f.is_file():
            continue
        with Image.open(f) as pic:
            if pic.mode not in ("RGBA", "LA", "PA") and "transparency" not in pic.info:
                continue
            a = pic.convert("RGBA").getchannel("A")
            k = side / max(a.size)
            if k < 1:
                a = a.resize((max(1, round(a.size[0] * k)), max(1, round(a.size[1] * k))), Image.BILINEAR)
            out[im["name"]] = np.asarray(a, np.float32) / 255
    return out


def on_body_share(xyz: np.ndarray, images: list[dict], cams: dict, alpha: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """每個點：（看得到它的畫面裡，有幾成落在人身上；被幾張畫面看到）。只算有去背資訊的畫面。"""
    seen, on = np.zeros(len(xyz), np.int32), np.zeros(len(xyz), np.int32)
    for im in images:
        a = alpha.get(im["name"])
        if a is None:
            continue
        c = cams[im["camera_id"]]
        u, v, inside = _project(xyz, im, c)
        col = np.clip((u[inside] * a.shape[1] / c["w"]).astype(np.int64), 0, a.shape[1] - 1)
        row = np.clip((v[inside] * a.shape[0] / c["h"]).astype(np.int64), 0, a.shape[0] - 1)
        seen += inside
        on[inside] += a[row, col] > SOFT
    return on / np.maximum(seen, 1), seen


def pixel(xyz: np.ndarray, images: list[dict], cams: dict) -> np.ndarray:
    """訓練用的畫面上，每個點那裡的一個像素有多大（重建的單位）。沒有畫面拍得到的是 0。"""
    lo = xyz.min(0)
    cell = max(float((xyz.max(0) - lo).max()) / SPOTS, 1e-9)
    spots, which = np.unique(np.floor((xyz - lo) / cell).astype(np.int32), axis=0, return_inverse=True)
    spots = ((spots + 0.5) * cell + lo).astype(np.float32)
    size = np.full((len(images), len(spots)), np.inf, np.float32)
    for row, im in zip(size, images):
        c = cams[im["camera_id"]]
        inside = _project(spots, im, c)[2]
        row[inside] = (spots[inside] @ C.rotation(im["q"])[2].astype(np.float32) + float(im["t"][2])) / c["fy"]
    size.sort(axis=0)
    n = np.isfinite(size).sum(0)
    fine = size[(FINEST * np.maximum(n - 1, 0)).astype(int), np.arange(len(spots))]
    return np.where(n > 0, fine, 0)[which.ravel()]


def spread(pts: np.ndarray, px: np.ndarray) -> np.ndarray:
    """把訓練工具多抹開的那一圈寫進每個點的大小。

    它學的時候每顆點都多抹開 BLUR 平方像素，細紋是照那個樣子學出來的；Blender 和網頁不會多抹，照原樣畫的話小顆的點就縮成一粒一粒，
    底下的顏色透出來，針織的紋路變成斑。2026-12-26 用同一台相機比訓練工具自己算的圖：照原樣是 30 dB，寫進去之後是 56 dB。
    """
    out = pts.copy()
    for k in ("scale_0", "scale_1", "scale_2"):
        out[k] = 0.5 * np.log(np.exp(2 * pts[k].astype(np.float64)) + BLUR * px.astype(np.float64) ** 2)
    return out


def far_half(images: list[dict]) -> list[dict]:
    """離人比較遠的那一半畫面。全身加近拍的時候，只有遠的那些是「每一張都拍得到整個人」。"""
    centres, forward, _ = C.poses(images)
    dist = np.linalg.norm(centres - C.look_point(centres, forward), axis=1)
    return [im for im, d in zip(images, dist) if d >= np.median(dist)]


def main_body(xyz: np.ndarray, solid: np.ndarray, grid: int = GRID) -> np.ndarray:
    """跟最大那一塊連在一起的點。solid 標出夠不透明、可以拿來判斷的點。"""
    if not solid.any():
        return np.zeros(len(xyz), bool)
    lo = xyz[solid].min(0)
    cell = max(float((xyz[solid].max(0) - lo).max()) / grid, 1e-9)
    idx = np.floor((xyz - lo) / cell).astype(np.int64)
    near = ((idx >= -1) & (idx <= grid + 1)).all(1)
    key = np.where(near, ((idx[:, 0] + 2) * 4096 + idx[:, 1] + 2) * 4096 + idx[:, 2] + 2, -1)
    cells, counts = np.unique(key[solid], return_counts=True)
    mass = dict(zip(cells.tolist(), counts.tolist()))
    steps = [(dx * 4096 + dy) * 4096 + dz for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1) if dx or dy or dz]
    best, left = (0, set()), set(mass)
    while left:
        start = left.pop()
        group, todo, total = {start}, [start], mass[start]
        while todo:
            k = todo.pop()
            for s in steps:
                if k + s in left:
                    left.discard(k + s)
                    group.add(k + s)
                    todo.append(k + s)
                    total += mass[k + s]
        if total > best[0]:
            best = (total, group)
    body = best[1]
    body = body | {k + s for k in body for s in steps}        # 往外多留一格，髮絲邊緣那些半透明的點才不會被切掉
    return np.isin(key, np.fromiter(body, np.int64, len(body)))


def upright(o: dict) -> np.ndarray:
    """擺正用的旋轉：新的 Z 朝上，第一張畫面的方向是正面（Blender 的正面是 -Y）。新座標 = R @ 舊座標。"""
    z = o["up"] / np.linalg.norm(o["up"])
    y = -o["front"]
    return np.stack([np.cross(y, z), y, z])


def crop(data: Path, source: Path | None = None, seen: float = SEEN, blob: float = BLOB, grid: int = GRID, ball: tuple | None = None) -> dict:
    """ball =（中心, 半徑）：只要這顆球裡面的（頭的細節模型用）。頭的畫面常常只拍到一部分的頭，不能用「每張都拍得到」來判斷。"""
    out = data / "out"
    if source is None:
        found = sorted(out.glob("export_*.ply"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
        if not found:
            raise SystemExit("out/ 裡沒有訓練出來的模型（export_*.ply）")
        source = found[-1]
    sparse = C.find_sparse(data / "train")
    if sparse is None:
        raise SystemExit("找不到相機位置（train/sparse/），沒辦法判斷哪些是人")
    images, cams = C.read_images(sparse), C.read_cameras(sparse)
    lines, pts = read_ply(source)
    xyz = np.stack([pts["x"], pts["y"], pts["z"]], 1).astype(np.float32)
    alpha = mattes(data / "train" / "images", images)
    if alpha:
        share, count = on_body_share(xyz, images, cams, alpha)
        in_view = (count >= max(3, MIN_SEEN * len(alpha))) & (share >= ON_BODY)
        how = "去背"
    elif ball:
        in_view, how = np.ones(len(xyz), bool), "範圍"
    else:
        in_view = seen_share(xyz, far_half(images), cams) >= seen
        how = "拍攝範圍"
    if ball:
        in_view &= np.linalg.norm(xyz - np.asarray(ball[0], np.float32), axis=1) <= ball[1]
    if in_view.sum() < 10:
        raise SystemExit("沒有任何一塊落在人身上。先看去背的結果對不對" if alpha else "沒有任何一塊是每張畫面都拍到的。拍的時候人要一直在畫面中間")
    o = C.orbit(images)
    radius = float(np.percentile(np.linalg.norm(xyz[in_view] - o["look"].astype(np.float32), axis=1), 95))
    size = np.exp(np.stack([pts["scale_0"], pts["scale_1"], pts["scale_2"]], 1)).max(1)
    small = size <= blob * radius
    opaque = 1 / (1 + np.exp(-pts["opacity"].astype(np.float64)))
    keep = in_view & small
    keep &= main_body(xyz, keep & (opaque >= SOLID), grid)
    if keep.sum() < 10:
        raise SystemExit("裁完幾乎沒有東西留下。先看訓練出來的模型對不對")
    pieces = C.find_sparse(data / "tiles")                                   # 真正拿去學的是切好的小塊：畫面大的先縮小過，像素比原圖大
    learned = (C.read_images(pieces), C.read_cameras(pieces)) if pieces else (images, cams)
    write_ply(out / "subject.ply", lines, spread(pts[keep], pixel(xyz[keep], *learned)))
    R = upright(o)
    lo, hi = extent(xyz[keep], R)
    info = {"來源": source.name, "全部": int(len(pts)), "留下": int(keep.sum()), "判斷依據": how,
            "拿掉": {"不在拍攝範圍": int((~in_view).sum()), "太大一團": int((in_view & ~small).sum()), "沒連在一起": int((in_view & small).sum() - keep.sum())},
            "rotation": [[round(float(v), 6) for v in row] for row in R], "size": [round(float(v), 5) for v in hi - lo]}
    (out / "subject.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return info


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="裁切整理：訓練出來的模型只留下人")
    ap.add_argument("data", help="工作資料夾（裡面有 train/sparse/ 和 out/）")
    ap.add_argument("--source", help="指定要裁哪一個 .ply；不給就用 out/ 裡步數最大的")
    ap.add_argument("--seen", type=float, default=SEEN)
    ap.add_argument("--blob", type=float, default=BLOB)
    ap.add_argument("--grid", type=int, default=GRID)
    a = ap.parse_args(argv)
    info = crop(Path(a.data), Path(a.source) if a.source else None, a.seen, a.blob, a.grid)
    drop = info["拿掉"]
    print(f"{info['全部']} 個點留下 {info['留下']} 個，存成 out/subject.ply")
    print(f"拿掉：不在拍攝範圍 {drop['不在拍攝範圍']}、太大一團 {drop['太大一團']}、沒連在一起 {drop['沒連在一起']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
