"""讀 COLMAP 算出來的相機和每張畫面的位置，也能在裡面多加幾張畫面。文字檔（.txt）和二進位（.bin）都收。

格式照 COLMAP 4.2.1 的原始碼（reconstruction_io_binary.cc、sensor/models.h）。
座標慣例：q、t 是「世界到相機」，相機的 +X 朝右、+Y 朝下、+Z 朝前。
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

import numpy as np

# 相機型號：編號 → (名稱, 參數個數)
MODELS = {
    0: ("SIMPLE_PINHOLE", 3), 1: ("PINHOLE", 4), 2: ("SIMPLE_RADIAL", 4), 3: ("RADIAL", 5), 4: ("OPENCV", 8), 5: ("OPENCV_FISHEYE", 8),
    6: ("FULL_OPENCV", 12), 7: ("FOV", 5), 8: ("SIMPLE_RADIAL_FISHEYE", 4), 9: ("RADIAL_FISHEYE", 5), 10: ("THIN_PRISM_FISHEYE", 12),
    11: ("RAD_TAN_THIN_PRISM_FISHEYE", 16), 12: ("SIMPLE_DIVISION", 4), 13: ("DIVISION", 5), 14: ("SIMPLE_FISHEYE", 3), 15: ("FISHEYE", 4), 16: ("EUCM", 6),
}
ONE_FOCAL = {"SIMPLE_PINHOLE", "SIMPLE_RADIAL", "RADIAL", "SIMPLE_RADIAL_FISHEYE", "RADIAL_FISHEYE", "SIMPLE_DIVISION", "SIMPLE_FISHEYE"}


def find_sparse(data: Path) -> Path | None:
    """相機檔在哪個資料夾：sparse/0/ 或 sparse/。"""
    for d in (data / "sparse" / "0", data / "sparse"):
        if (d / "images.bin").exists() or (d / "images.txt").exists():
            return d
    return None


def _camera(name: str, w, h, p) -> dict:
    fx, fy, cx, cy = (p[0], p[0], p[1], p[2]) if name in ONE_FOCAL else p[:4]
    return {"model": name, "w": int(w), "h": int(h), "fx": float(fx), "fy": float(fy), "cx": float(cx), "cy": float(cy)}


def _lines(path: Path) -> list[str]:
    return [s for s in path.read_text(encoding="utf-8").splitlines() if not s.startswith("#")]


def _raw_cameras(d: Path) -> dict[int, tuple]:
    """檔案裡寫的原樣：{編號: (型號, 寬, 高, 全部參數)}。"""
    out = {}
    if (d / "cameras.bin").exists():
        b = (d / "cameras.bin").read_bytes()
        (n,), at = struct.unpack_from("<Q", b, 0), 8
        for _ in range(n):
            cid, model, w, h = struct.unpack_from("<IiQQ", b, at)
            if model not in MODELS:
                raise ValueError(f"不認得的相機型號編號 {model}。用 colmap model_converter --output_type TXT 轉成文字檔再試")
            name, k = MODELS[model]
            out[cid] = name, w, h, struct.unpack_from(f"<{k}d", b, at + 24)
            at += 24 + 8 * k
        return out
    for s in _lines(d / "cameras.txt"):
        f = s.split()
        if len(f) >= 7:
            out[int(f[0])] = f[1], f[2], f[3], tuple(float(v) for v in f[4:])
    return out


def read_cameras(d: Path) -> dict[int, dict]:
    """每台相機的型號、畫面大小、焦距、中心點。鏡頭變形的參數不在裡面，要的話用 read_bends。"""
    return {cid: _camera(*c) for cid, c in _raw_cameras(d).items()}


BENDS = {"SIMPLE_PINHOLE": 0, "PINHOLE": 0, "SIMPLE_RADIAL": 1, "RADIAL": 2, "OPENCV": 4}        # 會算的型號各有幾個變形參數，都在參數的最後面


def read_bends(d: Path) -> dict[int, tuple[float, float, float, float]]:
    """每台相機的鏡頭變形（k1, k2, p1, p2），給 bend() 用。不會算的型號（魚眼那幾種）不在裡面。"""
    return {cid: (*p[len(p) - BENDS[name]:], 0.0, 0.0, 0.0, 0.0)[:4] for cid, (name, _, _, p) in _raw_cameras(d).items() if name in BENDS}


def bend(k: tuple, x, y) -> tuple:
    """光線沒有變形時落在 (x, y)，經過這顆鏡頭會落在哪裡。座標是離中心點幾個焦距。"""
    r = x * x + y * y
    far = 1 + r * (k[0] + r * k[1])
    return x * far + 2 * k[2] * x * y + k[3] * (r + 2 * x * x), y * far + 2 * k[3] * x * y + k[2] * (r + 2 * y * y)


def read_images(d: Path) -> list[dict]:
    """每張畫面的名稱、朝向（q：w x y z）、位移（t）、用哪一台相機。照檔名排序。"""
    out = []
    if (d / "images.bin").exists():
        b = (d / "images.bin").read_bytes()
        (n,), at = struct.unpack_from("<Q", b, 0), 8
        for _ in range(n):
            v = struct.unpack_from("<I7dI", b, at)
            end = b.index(b"\0", at + 64)
            (m,) = struct.unpack_from("<Q", b, end + 1)
            out.append({"id": v[0], "q": v[1:5], "t": v[5:8], "camera_id": v[8], "name": b[at + 64:end].decode("utf-8")})
            at = end + 9 + 24 * m
    else:
        rows = _lines(d / "images.txt")
        i = 0
        while i < len(rows):
            f = rows[i].split(None, 9)
            if len(f) < 10:                      # 檔尾的空行
                i += 1
                continue
            out.append({"id": int(f[0]), "q": tuple(float(v) for v in f[1:5]), "t": tuple(float(v) for v in f[5:8]), "camera_id": int(f[8]), "name": f[9].strip()})
            i += 2                               # 下一行是這張畫面的特徵點，用不到
    return sorted(out, key=lambda r: r["name"])


ANCHOR = re.compile(r"^anchor\d*_\d+(\.png)?$")


def is_anchor(name: str) -> bool:
    """這個檔名是不是真照片的複本：第一張照片是 anchor_0.png、anchor_1.png …，第二張起是 anchor1_0.png、anchor2_0.png …"""
    return bool(ANCHOR.match(name.replace("\\", "/").rsplit("/", 1)[-1]))


def add_views(d: Path, cam: dict, views: list) -> int:
    """在相機檔的最前面加一台沒有鏡頭變形的相機，和用它拍的幾張畫面。原本的紀錄一個位元組都不動。

    cam：{"w", "h", "fx", "fy", "cx", "cy"}；views：[(檔名, q, t), …]。回傳新相機的編號。
    二進位檔和文字檔都在的話兩邊都加，免得讀的人拿到不一樣的內容。
    """
    if not any((d / f"cameras.{k}").exists() and (d / f"images.{k}").exists() for k in ("bin", "txt")):
        raise ValueError("這個資料夾裡沒有成對的 cameras 和 images 檔")
    cid = max(read_cameras(d), default=0) + 1
    iid = max((im["id"] for im in read_images(d)), default=0) + 1
    size, p = (int(cam["w"]), int(cam["h"])), [float(cam[k]) for k in ("fx", "fy", "cx", "cy")]
    if (d / "cameras.bin").exists() and (d / "images.bin").exists():
        b = (d / "cameras.bin").read_bytes()
        (d / "cameras.bin").write_bytes(struct.pack("<Q", struct.unpack_from("<Q", b)[0] + 1) + struct.pack("<IiQQ4d", cid, 1, *size, *p) + b[8:])
        b = (d / "images.bin").read_bytes()
        new = b"".join(struct.pack("<I7dI", iid + i, *q, *t, cid) + name.encode("utf-8") + b"\0" + struct.pack("<Q", 0) for i, (name, q, t) in enumerate(views))
        (d / "images.bin").write_bytes(struct.pack("<Q", struct.unpack_from("<Q", b)[0] + len(views)) + new + b[8:])
    if (d / "cameras.txt").exists() and (d / "images.txt").exists():
        num = lambda vs: " ".join(repr(float(v)) for v in vs)                              # noqa: E731
        (d / "cameras.txt").write_bytes(f"{cid} PINHOLE {size[0]} {size[1]} {num(p)}\n".encode() + (d / "cameras.txt").read_bytes())
        new = "".join(f"{iid + i} {num(q)} {num(t)} {cid} {name}\n\n" for i, (name, q, t) in enumerate(views))      # 第二行是特徵點，空的
        (d / "images.txt").write_bytes(new.encode("utf-8") + (d / "images.txt").read_bytes())
    return cid


def rename(d: Path, new) -> None:
    """改每張畫面的檔名（new：舊檔名 → 新檔名），其他一個位元組都不動。二進位檔和文字檔都在的話兩邊都改。"""
    if (d / "images.bin").exists():
        b = (d / "images.bin").read_bytes()
        (n,), at, out = struct.unpack_from("<Q", b, 0), 8, [b[:8]]
        for _ in range(n):
            end = b.index(b"\0", at + 64)
            (m,) = struct.unpack_from("<Q", b, end + 1)
            to = end + 9 + 24 * m
            out += [b[at:at + 64], new(b[at + 64:end].decode("utf-8")).encode("utf-8"), b[end:to]]
            at = to
        (d / "images.bin").write_bytes(b"".join(out + [b[at:]]))
    if (d / "images.txt").exists():
        rows = (d / "images.txt").read_bytes().decode("utf-8").split("\n")
        i = 0
        while i < len(rows):
            f = rows[i].split(None, 9)
            if rows[i].startswith("#") or len(f) < 10:
                i += 1
                continue
            rows[i] = rows[i][:rows[i].rindex(f[9])] + new(f[9].strip()) + f[9][len(f[9].rstrip()):]
            i += 2                               # 下一行是這張畫面的特徵點
        (d / "images.txt").write_bytes("\n".join(rows).encode("utf-8"))


def rotation(q) -> np.ndarray:
    """四元數（w x y z）變成 3×3 旋轉矩陣（世界到相機）。"""
    w, x, y, z = np.asarray(q, float) / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def poses(images: list[dict]):
    """每台相機在世界裡的位置、朝前的方向、朝上的方向。"""
    R = np.stack([rotation(i["q"]) for i in images])
    t = np.array([i["t"] for i in images], float)
    return -np.einsum("nji,nj->ni", R, t), R[:, 2, :], -R[:, 1, :]


def look_point(centres: np.ndarray, forward: np.ndarray) -> np.ndarray:
    """所有相機都看著的那一點：離每條視線最近的點。"""
    A = np.eye(3)[None] - forward[:, :, None] * forward[:, None, :]
    return np.linalg.lstsq(A.sum(0), np.einsum("nij,nj->i", A, centres), rcond=None)[0]


def _angles(rel: np.ndarray, up: np.ndarray):
    first = rel[0] - (rel[0] @ up) * up
    e1 = first / np.linalg.norm(first)
    e2 = np.cross(up, e1)
    az = np.degrees(np.arctan2(rel @ e2, rel @ e1)) % 360
    az = np.where(az > 360 - 1e-6, 0.0, az)       # 第一張畫面就是 0 度，不要因為小數誤差變成 360
    el = np.degrees(np.arcsin(np.clip((rel @ up) / np.linalg.norm(rel, axis=1), -1, 1)))
    return e1, az, el


def biggest_gap(az: np.ndarray) -> float:
    a = np.sort(az)
    return float(np.max(np.diff(np.append(a, a[0] + 360))))


def orbit(images: list[dict]) -> dict:
    """繞拍的幾何：看著哪一點、哪邊是上、每張畫面在第幾度。

    方位角從第一張畫面算起，往拍攝者的右手邊繞是正的；仰角是相機比那一點高幾度。
    「上」的算法：手機拿正的時候，每張畫面的「右邊」都是水平的，所以跟所有「右邊」都垂直的方向就是上。
    這樣相機往下拍、往上拍都不影響，只繞半圈也算得準。
    """
    C, F, U = poses(images)
    look = look_point(C, F)
    rel = C - look
    up = U.mean(0)
    up /= np.linalg.norm(up)
    s, vt = np.linalg.svd(np.cross(F, U))[1:]
    if s[1] > 0.05 * s[0]:                       # 所有畫面都從同一個方向拍的話分不出來，就用平均值
        up = vt[2] if vt[2] @ up > 0 else -vt[2]
    front, az, el = _angles(rel, up)
    return {"look": look, "up": up, "front": front, "az": az, "el": el, "dist": float(np.median(np.linalg.norm(rel, axis=1))), "centres": C}


def read_points(d: Path) -> tuple[np.ndarray, np.ndarray]:
    """稀疏點（算相機位置時順便算出來的點）：位置 (N,3) 和顏色 (N,3，0 到 255)。兩種檔都沒有就回兩個空的。"""
    xyz, rgb = [], []
    if (d / "points3D.bin").exists():
        b = (d / "points3D.bin").read_bytes()
        (n,), at = struct.unpack_from("<Q", b, 0), 8
        for _ in range(n):
            v = struct.unpack_from("<Q3d3BdQ", b, at)    # 編號、位置、顏色、誤差、被幾張畫面看到
            xyz.append(v[1:4])
            rgb.append(v[4:7])
            at += 51 + 8 * v[8]                          # 後面接著「哪幾張畫面看到它」的清單，用不到，跳過
    elif (d / "points3D.txt").exists():
        for s in _lines(d / "points3D.txt"):
            f = s.split(None, 7)
            if len(f) >= 7:
                xyz.append([float(v) for v in f[1:4]])
                rgb.append([int(float(v)) for v in f[4:7]])
    return np.array(xyz, np.float64).reshape(-1, 3), np.array(rgb, np.uint8).reshape(-1, 3)


def read_tracks(d: Path) -> tuple[np.ndarray, list[list[int]]]:
    """稀疏點的位置 (N,3)，和每個點被哪幾張畫面看到（畫面的 id）。沒有點的檔就回空的。"""
    xyz, seen = [], []
    if (d / "points3D.bin").exists():
        b = (d / "points3D.bin").read_bytes()
        (n,), at = struct.unpack_from("<Q", b, 0), 8
        for _ in range(n):
            v = struct.unpack_from("<Q3d3BdQ", b, at)
            xyz.append(v[1:4])
            seen.append(sorted(set(np.frombuffer(b, "<i4", 2 * v[8], at + 51)[::2].tolist())))
            at += 51 + 8 * v[8]
    elif (d / "points3D.txt").exists():
        for s in _lines(d / "points3D.txt"):
            f = s.split()
            if len(f) >= 8:
                xyz.append([float(v) for v in f[1:4]])
                seen.append(sorted({int(v) for v in f[8::2]}))
    return np.array(xyz, np.float64).reshape(-1, 3), seen


def write_text(d: Path, cams: dict[int, dict], images: list[dict], xyz=None, rgb=None) -> None:
    """把相機、每張畫面的位置、稀疏點寫成 COLMAP 的文字檔（cameras.txt、images.txt、points3D.txt）。

    cams、images 就是 read_cameras、read_images 回傳的樣子；xyz、rgb 是 read_points 回傳的樣子（不給 xyz 就寫一份沒有點的，不給 rgb 就用灰色）。
    同一個資料夾原本的 cameras.bin、images.bin、points3D.bin 會刪掉，免得兩種並存時讀到舊的。
    read_cameras 沒有留鏡頭變形的參數，所以那幾個參數寫出去一律是 0：只有校正過（沒有鏡頭變形）的相機寫出去才跟原本一樣。
    畫面上的特徵點、每個點被哪幾張畫面看到，這裡都不寫。
    """
    count = dict(MODELS.values())
    num = lambda vs: " ".join(repr(float(v)) for v in vs)                              # noqa: E731
    rows = ["# Camera list with one line of data per camera:", "#   CAMERA_ID, MODEL, WIDTH, HEIGHT, PARAMS[]", f"# Number of cameras: {len(cams)}"]
    for cid in sorted(cams):
        c = cams[cid]
        if c["model"] not in count:
            raise ValueError(f"不認得的相機型號 {c['model']}")
        p = [c["fx"], c["cx"], c["cy"]] if c["model"] in ONE_FOCAL else [c["fx"], c["fy"], c["cx"], c["cy"]]
        rows.append(f"{int(cid)} {c['model']} {int(c['w'])} {int(c['h'])} {num(p + [0.0] * (count[c['model']] - len(p)))}")
    shots = ["# Image list with two lines of data per image:", "#   IMAGE_ID, QW, QX, QY, QZ, TX, TY, TZ, CAMERA_ID, NAME", "#   POINTS2D[] as (X, Y, POINT3D_ID)", f"# Number of images: {len(images)}"]
    for im in images:
        shots += [f"{int(im['id'])} {num(im['q'])} {num(im['t'])} {int(im['camera_id'])} {im['name']}", ""]      # 第二行是特徵點，空的
    xyz = np.zeros((0, 3)) if xyz is None else np.asarray(xyz, float).reshape(-1, 3)
    rgb = np.full((len(xyz), 3), 128, np.uint8) if rgb is None else np.asarray(rgb).reshape(-1, 3)
    if len(rgb) != len(xyz):
        raise ValueError(f"位置有 {len(xyz)} 個點，顏色卻有 {len(rgb)} 個")
    dots = ["# 3D point list with one line of data per point:", "#   POINT3D_ID, X, Y, Z, R, G, B, ERROR, TRACK[] as (IMAGE_ID, POINT2D_IDX)", f"# Number of points: {len(xyz)}"]
    dots += [f"{i} {num(p)} {int(c[0])} {int(c[1])} {int(c[2])} 0.0" for i, (p, c) in enumerate(zip(xyz.tolist(), rgb.tolist()), 1)]
    d.mkdir(parents=True, exist_ok=True)
    for name, lines in (("cameras", rows), ("images", shots), ("points3D", dots)):
        (d / f"{name}.txt").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    for name in ("cameras", "images", "points3D"):       # 三個文字檔都寫好了才刪舊的
        (d / f"{name}.bin").unlink(missing_ok=True)
