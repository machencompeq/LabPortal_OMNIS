"""分段：全身每一處都要細，一個模型裝不下，所以把人從腳到頭切成幾段，每一段另外訓練一個。

    python parts.py <工作資料夾>        # 讀 train/sparse/，寫 parts.json，印出全身幾張、每一段幾張近拍、做不做

全身一個模型管遠看；每一段只用「靠近拍那一段」的畫面再訓練一個細的。所有畫面都要在同一次 COLMAP 重建裡，位置才對得起來。
這支只做四件事：找出人站立的那條線、看每張畫面是遠景還是哪一段的近拍、替每一段準備訓練資料夾、判斷哪些點屬於哪一段。
訓練由別的程式做。

重建出來的大小沒有固定單位，所以長度一律用「全身高度的幾成」來說：腳底是 0，頭頂是 1。
下面的分段位置和門檻都是起始值，照「站著、手放下」抓的，還沒有用真的人像拍攝校過。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

import colmap_io as C

BANDS = [("頭", 0.86, 1.0), ("胸肩", 0.68, 0.86), ("腰腹", 0.50, 0.68), ("大腿", 0.28, 0.50), ("小腿和腳", 0.0, 0.28)]   # （段名, 從多高, 到多高）
CLOSE = 0.6          # 這張畫面上下看得到的高度不到全身的這個比例，才算近拍
MIN_VIEWS = 20       # 一段至少要這麼多張近拍，才值得另外訓練
MAX_GAP = 120.0      # 繞著這一段看，最大一段沒拍到的角度超過這個就不做
MARGIN = 0.04        # 每一段上下各多留全身高度的這個比例，段跟段之間才接得起來
NEAR = 0.35          # 離人站的那條線不到「相機離那條線的距離（中位數）」的這個比例，才當成人身上的點
MIN_POINTS = 50      # 人身上的點至少要這麼多，才用它們量身高
STRETCH = 0.10       # 沒有點可以量時：相機對著的最高處和最低處，各往外多算這個比例
FLAT = 0.25          # 量出來的身高不到「一張畫面上下看得到的高度」的這個比例，當作量不出來


def _aim(centres: np.ndarray, forward: np.ndarray, base: np.ndarray, up: np.ndarray) -> np.ndarray:
    """每台相機正對著那條線的哪個高度：視線離那條線最近的地方，從 base 沿 up 量（重建的單位）。

    視線跟那條線平行（從正上方往下拍），或最近的地方在相機背後（沒有對著人），就用相機自己的高度。
    """
    w = centres - base
    b, wu, wf = forward @ up, w @ up, np.einsum("ij,ij->i", w, forward)
    den = 1.0 - b * b
    ok = den > 1e-9
    s = np.where(ok, (wu - b * wf) / np.where(ok, den, 1.0), wu)
    return np.where(ok & (s * b - wf > 0), s, wu)


def _front(axis: dict) -> np.ndarray:
    """方位角 0 度的方向（跟人站的那條線垂直）。軸裡沒有記 front 就挑一個固定的。"""
    up = np.asarray(axis["up"], float)
    for f in (axis.get("front"), np.eye(3)[int(np.argmin(np.abs(up)))]):
        if f is not None:
            f = np.asarray(f, float)
            f = f - (f @ up) * up
            if np.linalg.norm(f) > 1e-9:
                return f / np.linalg.norm(f)
    raise ValueError("軸的 up 不能是零")


def _is_anchor(name: str) -> bool:
    return C.is_anchor(name)


def body_axis(images: list[dict], cams: dict, xyz: np.ndarray | None = None) -> dict:
    """人站立的那條線：腳底在哪（base）、哪邊是上（up）、全身多高（height，重建的單位）。

    有稀疏點就用靠近那條線的點量：最低和最高各去掉 1%，當腳底和頭頂，「根據」是「稀疏點」。
    沒有點、或靠近的點太少，就看每台相機正對著哪個高度，最高和最低各往外多算一成，「根據」是「相機」。
    後面這種只有在近拍從腳拍到頭的時候才準，所以結果要當成大概。
    另外附上 front：方位角 0 度的方向（第一張畫面那一邊），跟 colmap_io.orbit 算的一樣。
    """
    if len(images) < 3:
        raise ValueError("畫面不到 3 張，看不出人站在哪裡")
    o = C.orbit(images)
    up, look = o["up"], o["look"]
    centres, forward, _ = C.poses(images)
    rel = centres - look
    away = np.linalg.norm(rel - np.outer(rel @ up, up), axis=1)                       # 每台相機離那條線多遠
    tall = [cams[im["camera_id"]]["h"] / cams[im["camera_id"]]["fy"] for im in images]
    see = float(np.median(away * np.array(tall)))                                     # 一張畫面上下大約看得到多高
    lo = hi = None
    if xyz is not None and len(xyz):
        p = np.asarray(xyz, float) - look
        h = p @ up
        near = np.linalg.norm(p - np.outer(h, up), axis=1) <= NEAR * np.median(away)
        if near.sum() >= MIN_POINTS:
            lo, hi = (float(v) for v in np.percentile(h[near], [1, 99]))
    based = "稀疏點"
    if lo is None or hi - lo < FLAT * see:               # 沒有點，或點都擠在同一個高度（例如只算出地板）
        based = "相機"
        aim = _aim(centres, forward, look, up)
        pad = STRETCH * float(aim.max() - aim.min())
        lo, hi = float(aim.min()) - pad, float(aim.max()) + pad
        if hi - lo < FLAT * see:                         # 每台相機都對著同一個高度，量不出身高：把一張畫面看得到的範圍當成全身
            lo, hi = float(aim.mean()) - see / 2, float(aim.mean()) + see / 2
    if not hi - lo > 0:
        raise ValueError("量不出人有多高：相機都擠在同一條線上")
    return {"base": look + lo * up, "up": up, "height": hi - lo, "根據": based, "front": o["front"]}


def view_info(image: dict, cam: dict, axis: dict) -> dict:
    """一張畫面相對於人的位置。

    高度比例：相機正對著身上多高的地方（0 是腳底、1 是頭頂，可以超出）。
    距離：相機離人站的那條線多遠（重建的單位）。
    涵蓋：在那個距離，畫面上下看得到的高度是全身的幾倍；小於 1 就是只拍到身體的一部分。
    方位角_度：相機在人的哪一邊，0 到 360，從 front 那一邊算起，往拍攝者的右手邊繞是正的。
    """
    base, up, height = np.asarray(axis["base"], float), np.asarray(axis["up"], float), float(axis["height"])
    centres, forward, _ = C.poses([image])
    w = centres[0] - base
    flat = w - (w @ up) * up
    dist = float(np.linalg.norm(flat))
    e1 = _front(axis)
    az = float(np.degrees(np.arctan2(flat @ np.cross(up, e1), flat @ e1)) % 360)
    return {"高度比例": float(_aim(centres, forward, base, up)[0]) / height, "距離": dist,
            "涵蓋": dist * cam["h"] / cam["fy"] / height, "方位角_度": 0.0 if az > 360 - 1e-6 else az}


def split(images: list[dict], cams: dict, axis: dict) -> dict:
    """把畫面分成「全身」（遠景）和各段的近拍，並判斷每一段的近拍夠不夠另外訓練。

    近拍照它正對著的高度歸段；離兩段交界不到 MARGIN 的，兩段都收。比腳底低、比頭頂高的歸最下面、最上面那一段。
    檔名以 anchor_ 開頭的（真照片的複本）一律留在全身。
    """
    bottom, top = min(b[1] for b in BANDS), max(b[2] for b in BANDS)
    whole, near = [], {name: [] for name, _, _ in BANDS}
    for im in images:
        v = None if _is_anchor(im["name"]) else view_info(im, cams[im["camera_id"]], axis)
        r = None if v is None or v["涵蓋"] >= CLOSE else v["高度比例"]
        hit = [] if r is None else [name for name, lo, hi in BANDS if lo - MARGIN <= r <= hi + MARGIN or (lo == bottom and r < lo) or (hi == top and r > hi)]
        if not hit:                                      # 遠景、真照片的複本，或位置算不出來的
            whole.append(im["name"])
        for name in hit:
            near[name].append((im["name"], v["方位角_度"]))
    parts = {}
    for name, _, _ in BANDS:
        n = len(near[name])
        gap = C.biggest_gap(np.array([a for _, a in near[name]])) if n else 360.0
        if n == 0:
            why = f"沒有靠近拍{name}的畫面，至少要 {MIN_VIEWS} 張"
        elif n < MIN_VIEWS:
            why = f"{name}的近拍只有 {n} 張，至少要 {MIN_VIEWS} 張"
        elif gap > MAX_GAP:
            why = f"繞著{name}有 {round(gap)} 度沒拍到，最多只能缺 {round(MAX_GAP)} 度"
        else:
            why = f"近拍夠多，繞一圈最大的缺口只有 {round(gap)} 度"
        parts[name] = {"畫面": [f for f, _ in near[name]], "張數": n, "缺口_度": round(gap, 1), "做": n >= MIN_VIEWS and gap <= MAX_GAP, "原因": why}
    return {"全身": whole, "分段": parts}


def write_part(sparse: Path, src_images: Path, dst: Path, names: list[str]) -> int:
    """替一段準備訓練資料夾：dst/images/ 放這一段的畫面，dst/sparse/0/ 放它們的相機和位置。回傳放了幾張。

    稀疏點全部留著，給訓練當起始點。dst 原本有東西會先清掉，所以來源（sparse、src_images）不能放在 dst 裡面。
    名單或檔案有缺就不動 dst，直接報錯。
    """
    sparse, src_images, dst = Path(sparse), Path(src_images), Path(dst)
    home = dst.resolve()
    for p in (sparse.resolve(), src_images.resolve()):
        if p == home or home in p.parents:
            raise ValueError("輸出的資料夾不能包住來源，不然清掉舊東西時會把來源一起刪掉")
    want = set(names)
    views = [im for im in C.read_images(sparse) if im["name"] in want]
    lost = sorted(want - {im["name"] for im in views})
    if lost:
        raise ValueError(f"相機檔裡沒有這 {len(lost)} 張畫面（第一張是「{lost[0]}」）")
    gone = [im["name"] for im in views if not (src_images / im["name"]).is_file()]
    if gone:
        raise FileNotFoundError(f"畫面資料夾裡少了 {len(gone)} 張（第一張是「{gone[0]}」）")
    cams = C.read_cameras(sparse)
    xyz, rgb = C.read_points(sparse)
    if dst.exists():
        shutil.rmtree(dst)
    (dst / "images").mkdir(parents=True)
    for im in views:
        to = dst / "images" / im["name"]
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_images / im["name"], to)
    C.write_text(dst / "sparse" / "0", {i: cams[i] for i in sorted({im["camera_id"] for im in views})}, views, xyz, rgb)
    return len(views)


def slab(xyz: np.ndarray, axis: dict, lo: float, hi: float, margin: float = MARGIN) -> np.ndarray:
    """哪些點在這一段裡：高度比例從 lo 到 hi，上下各多留 margin。回傳一排 True／False。"""
    xyz = np.asarray(xyz)
    if xyz.dtype.kind != "f":
        xyz = xyz.astype(float)
    up = np.asarray(axis["up"], float)
    r = (xyz @ up.astype(xyz.dtype) - float(np.asarray(axis["base"], float) @ up)) / float(axis["height"])
    return (r >= lo - margin) & (r <= hi + margin)


def plan(work: Path) -> dict:
    """讀工作資料夾的相機位置和稀疏點，回傳哪些畫面是全身、每一段有哪些近拍、做不做，並寫到 parts.json。

    回傳的「軸」是 body_axis 的結果（數字轉成 list），可以直接再交給 view_info 和 slab。
    """
    work = Path(work)
    sparse = C.find_sparse(work / "train")
    if sparse is None:
        raise SystemExit("找不到相機位置（train/sparse/）。先算相機位置")
    images, cams = C.read_images(sparse), C.read_cameras(sparse)
    if len(images) < 3:
        raise SystemExit(f"只有 {len(images)} 張畫面算得出位置，沒辦法分段")
    axis = body_axis(images, cams, C.read_points(sparse)[0])
    out = split(images, cams, axis)
    out["軸"] = {k: v.tolist() if isinstance(v, np.ndarray) else v for k, v in axis.items()}
    (work / "parts.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="分段：看每一段有沒有足夠的近拍可以另外訓練")
    ap.add_argument("work", help="工作資料夾（裡面有 train/sparse/）")
    a = ap.parse_args(argv)
    p = plan(Path(a.work))
    print(f"全身（遠景）：{len(p['全身'])} 張")
    for name, s in p["分段"].items():
        print(f"{name}：{s['張數']} 張近拍，{'做' if s['做'] else '不做'}。{s['原因']}")
    if p["軸"]["根據"] == "相機":
        print("注意：沒有稀疏點可以量身高，是照相機對著的高度估的，分段可能不準")
    if not any(s["做"] for s in p["分段"].values()):
        print("要全身都細緻，每一段都要靠近繞一圈拍")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
