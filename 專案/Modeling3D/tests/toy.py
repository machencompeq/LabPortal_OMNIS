"""測試用的假資料：繞著原點拍的相機、一團像人的點加上牆和飄浮的雜點、雜訊畫面。全部用算的，不需要真的照片。"""
import math
import struct
from pathlib import Path

import numpy as np

W, H, F = 320, 240, 300.0


def _quat(R):
    """旋轉矩陣變四元數（w x y z）。轉 180 度左右也算得對。"""
    tr = R[0][0] + R[1][1] + R[2][2]
    if tr > 0:
        s = math.sqrt(tr + 1) * 2
        return s / 4, (R[2][1] - R[1][2]) / s, (R[0][2] - R[2][0]) / s, (R[1][0] - R[0][1]) / s
    i = max(range(3), key=lambda n: R[n][n])
    j, k = (i + 1) % 3, (i + 2) % 3
    s = math.sqrt(R[i][i] - R[j][j] - R[k][k] + 1) * 2
    q = [0.0] * 4
    q[0], q[i + 1], q[j + 1], q[k + 1] = (R[k][j] - R[j][k]) / s, s / 4, (R[j][i] + R[i][j]) / s, (R[k][i] + R[i][k]) / s
    return tuple(q)


def camera_at(pos, target=(0, 0, 0), up=(0, 0, 1)):
    """相機在 pos、看著 target。回傳 COLMAP 的 q（w x y z）和 t。"""
    pos, f = np.array(pos, float), np.array(target, float) - np.array(pos, float)
    f /= np.linalg.norm(f)
    r = np.cross(f, up)
    r /= np.linalg.norm(r)
    R = np.stack([r, np.cross(f, r), f])
    return _quat(R), tuple(-R @ pos)


def ring(n=24, dist=2.0, elevations=(0, 20, -15), start=0.0, sweep=360.0, world=None):
    """繞著原點拍的幾圈。回傳 images 的清單（跟 colmap_io.read_images 一樣的格式）。
    world 是 3×3 旋轉：整個世界轉過去，模擬 COLMAP 算出來的座標是歪的。"""
    out, Q = [], np.eye(3) if world is None else np.asarray(world, float)
    for e in elevations:
        for i in range(n):
            a, el = math.radians(start + sweep * i / n), math.radians(e)
            pos = (dist * math.cos(el) * math.cos(a), dist * math.cos(el) * math.sin(a), dist * math.sin(el))
            q, t = camera_at(Q @ pos, up=Q @ (0, 0, 1))
            out.append({"id": len(out) + 1, "q": q, "t": t, "camera_id": 1, "name": f"f_{len(out) + 1:04d}.png"})
    return out


def write_text(d: Path, images):
    d.mkdir(parents=True, exist_ok=True)
    (d / "cameras.txt").write_text(f"# cameras\n1 PINHOLE {W} {H} {F} {F} {W / 2} {H / 2}\n", encoding="utf-8")
    rows = ["# images"]
    for im in images:
        rows += [" ".join(str(v) for v in (im["id"], *im["q"], *im["t"], im["camera_id"], im["name"])), ""]
    (d / "images.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (d / "points3D.txt").write_text("# points\n", encoding="utf-8")


def write_binary(d: Path, images, lens=True):
    """照 COLMAP 4.2.1 的二進位格式寫。相機預設用 SIMPLE_RADIAL（一個焦距、一個變形參數）；
    lens=False 是校正過、沒有鏡頭變形的 PINHOLE。"""
    d.mkdir(parents=True, exist_ok=True)
    params = struct.pack("<IiQQ", 1, 2, W, H) + struct.pack("<4d", F, W / 2, H / 2, 0.01) if lens else struct.pack("<IiQQ", 1, 1, W, H) + struct.pack("<4d", F, F, W / 2, H / 2)
    (d / "cameras.bin").write_bytes(struct.pack("<Q", 1) + params)
    b = struct.pack("<Q", len(images))
    for im in images:
        b += struct.pack("<I7dI", im["id"], *im["q"], *im["t"], im["camera_id"]) + im["name"].encode() + b"\0"
        b += struct.pack("<Q", 2) + struct.pack("<ddQ", 1.0, 2.0, 7) + struct.pack("<ddQ", 3.0, 4.0, 2 ** 64 - 1)
    (d / "images.bin").write_bytes(b)


BODY = (0.30, 0.21, 0.39)       # 假人是一顆橢球：往 x、y、z 的半徑


def splat(path: Path, seed=0, world=None, people=2000):
    """一顆假的高斯潑濺：中間一個人（橢球表面 people 點）、遠處一面牆（800）、空中的雜點（60）、一顆很大的霧（1）。
    回傳每種各有幾點。欄位順序跟 Brush 匯出的一樣（照字母排）。"""
    rng = np.random.default_rng(seed)
    body = rng.normal(0, 1, (people, 3))
    body = body / np.linalg.norm(body, axis=1, keepdims=True) * rng.uniform(0.97, 1.0, (people, 1)) * np.array(BODY)
    wall = np.column_stack([rng.uniform(-4, 4, 800), np.full(800, 5.0), rng.uniform(-2, 3, 800)])
    dust = rng.normal(0, 1, (60, 3))
    dust = dust / np.linalg.norm(dust, axis=1, keepdims=True) * rng.uniform(0.75, 0.95, (60, 1))
    fog = np.array([[0.05, 0.0, 0.1]])
    xyz = np.vstack([body, wall, dust, fog])
    if world is not None:
        xyz = xyz @ np.asarray(world, float).T
    n = len(xyz)
    names = ["f_dc_0", "f_dc_1", "f_dc_2", "opacity", "rot_0", "rot_1", "rot_2", "rot_3", "scale_0", "scale_1", "scale_2", "x", "y", "z"]
    a = np.zeros(n, dtype=[(k, "<f4") for k in names])
    a["x"], a["y"], a["z"] = xyz.T
    a["opacity"], a["rot_0"] = 4.0, 1.0
    for k in ("scale_0", "scale_1", "scale_2"):
        a[k] = math.log(0.01)
        a[k][-1] = math.log(0.5)
    a["f_dc_0"] = np.arange(n)                                      # 每個點一個編號，測試用來認是哪一個
    head = "ply\nformat binary_little_endian 1.0\ncomment Exported from Brush\nelement vertex %d\n" % n + "".join(f"property float {k}\n" for k in names) + "end_header\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(head.encode("ascii") + a.tobytes())
    return {"人": people, "牆": 800, "雜點": 60, "霧": 1}


def noise(path: Path, seed=0, size=(W, H), blur=0, bright=0):
    """一張雜訊畫面。blur 越大越糊；bright 加亮（測過曝）。"""
    from PIL import Image, ImageFilter
    a = np.random.default_rng(seed).integers(40, 200, (size[1], size[0], 3)).astype(np.int32) + bright
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return im
