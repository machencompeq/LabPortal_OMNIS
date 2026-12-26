"""曝光拉平：手機每張照片自己決定曝光和白平衡，同一塊皮膚在不同張的顏色會差好幾階。

    python even.py <工作資料夾>        # 改 undistorted/images/ 裡的畫面；原始的 frames/ 不動

為什麼要做：毛孔的深淺只有不到一階，曝光差 3% 就有三階。訓練工具看到同一個地方忽亮忽暗，會長出一條一條的假紋路去湊每一張，毛孔反而練不出來。

做法：算相機位置時已經知道空間裡有哪些點、每個點在哪幾張照片看得到。每個點到每張照片上取一次顏色（取同樣真實大小的一塊，遠拍近拍才能比），
再一次解出「每張照片的紅、綠、藍各要乘多少」，讓同一個點在每一張的顏色都一樣。被擋住的、反光的觀測會跟大家差很多，份量自動降到幾乎是零。
基準是所有照片的中間值，所以整體看起來還是照片原本的亮度。
2026-12-25 用知道正確答案的假相簿量：每張差 2.7% 到 3.1%，拉平之後剩 0.3%。
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import colmap_io as C

SPOT = 4.0            # 每個點取多大一塊的顏色：在一般遠近的照片上大約是半徑幾個像素
WIDE = 60.0           # 跟「已經看到它的那幾張」的方向差不到幾度的照片，也當成看得到（真的被擋住的，份量會自己降下去）
STEPS = (0.5, 0.25, 0.12, 0.06, 0.04, 0.04, 0.04, 0.04, 0.04, 0.04)     # 差多少就開始不信它：從寬到嚴，一開始曝光差很多也收得到正確答案
MIN_SEEN = 40         # 一張照片至少要有這麼多個可信的點，不然不動它
SAME = 0.004          # 每張都差不到這麼多，就不用改


def _linear() -> np.ndarray:
    """8 位元的顏色換成線性光的對照表。"""
    s = np.arange(256) / 255
    return np.where(s <= 0.04045, s / 12.92, ((s + 0.055) / 1.055) ** 2.4)


def _table(k: float) -> np.ndarray:
    """「線性光乘 k 倍」的 8 位元對照表。"""
    lin = np.clip(_linear() * k, 0, 1)
    s = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * np.maximum(lin, 1e-9) ** (1 / 2.4) - 0.055)
    return (np.clip(s, 0, 1) * 255 + 0.5).astype(np.uint8)


def lit(a: np.ndarray, k) -> np.ndarray:
    """三個顏色各乘多少（線性光），8 位元進、8 位元出。"""
    import cv2
    return cv2.LUT(a, np.stack([_table(float(v)) for v in k], 1)[None])


def _sample(a: np.ndarray, u: np.ndarray, v: np.ndarray, spot: np.ndarray) -> np.ndarray:
    """在 (u, v) 取半徑大約 spot 個像素的平均顏色。畫面一層一層縮小，大塊的就到小張的上面取，再大都一樣快。"""
    import cv2
    level = np.clip(0.5 * np.log2(3 * np.maximum(spot, 0.6) ** 2 + 1), 0, 7.999)
    out, layer = np.zeros((len(u), 3), np.float32), a
    for k in range(9):
        w = np.clip(1 - np.abs(level - k), 0, 1).astype(np.float32)
        j = w > 0
        if j.any():
            x, y = ((u[j] - 0.5) / 2 ** k).astype(np.float32), ((v[j] - 0.5) / 2 ** k).astype(np.float32)
            for i in range(0, len(x), 30000):                             # remap 的寬高有上限，分批
                s = slice(i, i + 30000)
                got = cv2.remap(layer, x[s][None], y[s][None], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0]
                out[np.where(j)[0][s]] += w[j][s, None] * got
        if min(layer.shape[:2]) < 4 or not (level > k).any():
            break
        layer = cv2.pyrDown(layer)
    return out


def observe(folder: Path, images: list[dict], cams: dict, xyz: np.ndarray, seen: list[list[int]]):
    """每個點到看得到它的每張照片上取色。回（第幾張, 第幾個點, 顏色的對數 (n,3)）。太暗、太亮（爆掉）的不要。"""
    import cv2
    R, T = np.array([C.rotation(im["q"]) for im in images]), np.array([im["t"] for im in images], float)
    cam, at = [cams[im["camera_id"]] for im in images], {im["id"]: i for i, im in enumerate(images)}
    own = np.zeros((len(images), len(xyz)), bool)
    for p, ids in enumerate(seen):
        own[[at[i] for i in ids if i in at], p] = True
    ray = xyz[None] + np.einsum("nji,nj->ni", R, T)[:, None]
    ray /= np.linalg.norm(ray, axis=2, keepdims=True)
    mean = np.einsum("np,npj->pj", own, ray)
    mean /= np.maximum(np.linalg.norm(mean, axis=1, keepdims=True), 1e-9)
    see = own | (np.einsum("npj,pj->np", ray, mean) > np.cos(np.radians(WIDE)))
    deep = np.einsum("nj,pj->np", R[:, 2], xyz) + T[:, 2:3]
    focal = np.array([c["fx"] for c in cam])
    if not own.any():
        return np.zeros(0, int), np.zeros(0, int), np.zeros((0, 3))
    size = SPOT * float(np.median((deep / focal[:, None])[own]))                    # 真實大小：每張都取這麼大一塊
    table = _linear().astype(np.float32)

    def one(i):
        c, q = cam[i], xyz @ R[i].T + T[i]
        z = np.where(q[:, 2] > 1e-9, q[:, 2], np.inf)
        u, v, spot = c["fx"] * q[:, 0] / z + c["cx"], c["fy"] * q[:, 1] / z + c["cy"], focal[i] * size / z
        edge = np.maximum(3, spot)
        j = np.where(see[i] & np.isfinite(z) & (u > edge) & (v > edge) & (u < c["w"] - edge) & (v < c["h"] - edge))[0]
        a = cv2.imdecode(np.fromfile(folder / images[i]["name"], np.uint8), cv2.IMREAD_COLOR)
        if a is None or not len(j):
            return np.zeros(0, int), np.zeros((0, 3), np.float32)
        return j, _sample(table[a[..., ::-1]], u[j], v[j], spot[j])
    with ThreadPoolExecutor(6) as ex:
        got = list(ex.map(one, range(len(images))))
    img, pid, col = np.concatenate([np.full(len(j), i) for i, (j, _) in enumerate(got)]), np.concatenate([j for j, _ in got]), np.concatenate([c for _, c in got])
    ok = ((col > 0.008) & (col < 0.9)).all(1)
    return img[ok].astype(int), pid[ok].astype(int), np.log(col[ok].astype(float))


def solve(img: np.ndarray, pid: np.ndarray, col: np.ndarray, n: int, p: int) -> tuple[np.ndarray, np.ndarray]:
    """每張照片比中間值亮多少（對數，紅綠藍分開），和每張有幾個可信的點。

    一輪：照現在的份量，同時解「每張的倍數」和「每個點真正的顏色」（點的顏色可以直接消掉，只剩張數那麼大的方程式），再照剩下的差重新給份量。
    """
    from scipy import sparse
    gain, w = np.zeros((n, 3)), np.ones(len(img))
    for k, trust in enumerate((None, *STEPS)):
        if trust:
            left = np.abs(col - gain[img] - point[pid]).max(1)
            w = 1 / (1 + (left / trust) ** 2) ** 2
        a = sparse.csr_matrix((w, (pid, img)), shape=(p, n))
        per = np.maximum(np.asarray(a.sum(1)).ravel(), 1e-12)
        share = a.multiply(1 / per[:, None]).tocsr()
        m = np.diag(np.asarray(a.sum(0)).ravel()) - (a.T @ share).toarray()
        for c in range(3):
            b = np.bincount(img, w * col[:, c], n) - share.T @ np.bincount(pid, w * col[:, c], p)
            gain[:, c] = np.linalg.lstsq(m, b, rcond=1e-10)[0]
        gain -= np.median(gain, 0)
        point = np.stack([np.bincount(pid, w * (col - gain[img])[:, c], p) / per for c in range(3)], 1)
    return gain, np.bincount(img, w > 0.25, n)


def even(work: Path) -> dict:
    """把 undistorted/images/ 裡每張的曝光、白平衡拉到一致。回報每張乘了多少、原本差最多幾成。"""
    import cv2
    work = Path(work)
    folder, sparse = work / "undistorted" / "images", C.find_sparse(work / "undistorted")
    images, cams = C.read_images(sparse), C.read_cameras(sparse)
    xyz, seen = C.read_tracks(sparse)
    row = {"做": False, "張數": len(images), "差最多_%": None, "說明": "", "倍數": {}}
    use = [i for i, s in enumerate(seen) if len(s) >= 2]
    if len(use) < MIN_SEEN:
        return {**row, "說明": "照片之間沒有足夠的共同點，曝光照原樣"}
    img, pid, col = observe(folder, images, cams, xyz[use], [seen[i] for i in use])
    gain, count = solve(img, pid, col, len(images), len(use))
    gain[count < MIN_SEEN] = 0
    row["差最多_%"] = round(100 * float(np.abs(np.exp(gain) - 1).max()), 1)
    row["倍數"] = {im["name"]: [round(float(v), 5) for v in np.exp(-g)] for im, g in zip(images, gain)}
    if np.abs(gain).max() < SAME:
        return {**row, "說明": "每張的曝光本來就一致"}

    def one(i):
        f = folder / images[i]["name"]
        a = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_UNCHANGED)
        rgb = lit(a[..., :3], np.exp(-gain[i, ::-1]))                      # OpenCV 的順序是藍、綠、紅
        a = np.dstack([rgb, a[..., 3:]]) if a.shape[2] > 3 else rgb
        tmp = f.with_name(f.name + ".tmp")
        cv2.imencode(".png", a, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tofile(tmp)
        tmp.replace(f)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, [i for i in range(len(images)) if np.abs(gain[i]).max() >= SAME / 4]))
    return {**row, "做": True, "說明": "曝光和白平衡拉到一致"}


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="把每張照片的曝光、白平衡拉到一致")
    ap.add_argument("work", help="工作資料夾（裡面有 undistorted/）")
    got = even(Path(ap.parse_args(argv).work))
    print(f"{got['張數']} 張，原本差最多 {got['差最多_%']}%。{got['說明']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
