"""頭：臉要最細，所以頭另外訓練一個模型，做好再接回身體，成品還是一個完整的人。

    python head.py <工作資料夾>        # 找臉在空間裡的哪裡，寫 head.json，印出每張畫面的頭有幾個像素

為什麼要另外做：整個人一起訓練時，畫面大部分的像素和點都花在衣服和背景上，臉只分到一點點。
這裡把每張畫面裡「頭的那一塊」照原本的解析度裁下來，配上移動過中心點的相機，讓訓練工具的像素和點全部用在頭上。

臉在哪裡：先用 OpenCV 內附的人臉分類器（跟著套件來的 .xml，不用另外下載模型）在每張畫面上找方框，
再用算好的相機位置，把方框換成空間裡的一個點；好幾張畫面說的是同一個地方才算數，所以衣服上的花紋被誤認也不影響。
一張臉都找不到（只拍到背面、戴口罩）時，改用身體最上面那一塊。

長度單位一律是重建的單位；「方框」是臉方框的邊長，真人大約 0.18 公尺，頭多大、脖子在哪都用它推。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

import colmap_io as C
import crop

FACE_M = 0.18         # 臉的方框大約是真人的幾公尺（2026-12-25 用知道真實大小的假相簿量到 0.186）
LOOK_SIDE = 960       # 找臉時畫面縮到長邊這麼大
AGREE = 3             # 至少要幾張畫面說的是同一張臉
OFF, SCALE = 0.5, 0.4                # 視線離那個點不到方框的幾成、方框大小差不到幾成，才算同一張臉
RISE, BACK = 0.15, 0.25              # 頭的中心在臉的上面、後面多少（方框的倍數）
REACH = 1.25          # 頭的範圍（畫面就裁這麼大）：以頭的中心為圓心、方框的這個倍數當半徑
OWN = (1.0, 1.15)     # 接回身體時：這個倍數以內全部用頭的模型，到後面那個倍數慢慢換成身體的（蓬起來的頭髮不會被切一刀）
NECK = 0.75           # 接縫在臉下面多少（方框的倍數）：下巴和領口中間
SEAM = 0.08           # 接縫上下各這麼寬（方框的倍數）慢慢換過去
MIN_VIEWS = 20        # 至少要幾張拍到頭的畫面
MAX_GAP = 120.0       # 繞著頭看，最大可以有幾度沒拍到
FINE = 0.45           # 畫面上頭的大小不到最清楚那幾張的這個比例，就算粗的：清楚的已經繞了一圈就不用粗的
WHOLE = 0.6           # 頭至少要有這個比例在畫面裡


def spot(folder: Path, names: list[str]) -> dict[str, list[dict]]:
    """每張畫面裡臉的方框：{"檔名": [{"u", "v"（方框中心）, "side"（邊長）, "front"（正臉還是側臉）}]}，單位是原圖的像素。"""
    from concurrent.futures import ThreadPoolExecutor

    import cv2

    def one(name):
        g = cv2.imdecode(np.fromfile(folder / name, np.uint8), cv2.IMREAD_GRAYSCALE)
        if g is None:
            return name, []
        k = min(1.0, LOOK_SIDE / max(g.shape))
        small, out = cv2.equalizeHist(cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)), []
        for kind, flip in (("frontalface_alt2", False), ("profileface", False), ("profileface", True)):      # 側臉的分類器只認一邊，另一邊把畫面左右翻過來找
            for x, y, w, h in cv2.CascadeClassifier(f"{cv2.data.haarcascades}haarcascade_{kind}.xml").detectMultiScale(small[:, ::-1] if flip else small, 1.08, 5, minSize=(LOOK_SIDE // 16,) * 2):
                x = small.shape[1] - x - w if flip else x
                out.append({"u": float(x + w / 2) / k, "v": float(y + h / 2) / k, "side": float(w) / k, "front": kind.startswith("front")})
        return name, out
    with ThreadPoolExecutor(8) as ex:
        return dict(ex.map(one, names))


def _cross(c: np.ndarray, d: np.ndarray) -> np.ndarray:
    """離這些視線最近的點。"""
    d = d / np.linalg.norm(d, axis=1, keepdims=True)
    A = np.eye(3)[None] - d[:, :, None] * d[:, None, :]
    return np.linalg.lstsq(A.sum(0), np.einsum("nij,nj->i", A, c), rcond=None)[0]


def meet(images: list[dict], cams: dict, boxes: dict[str, list[dict]]) -> dict | None:
    """把每張畫面的方框合起來，找出空間裡的那張臉。說的是同一個地方的畫面不到 AGREE 張就回 None。

    做法：任兩張畫面的方框交出一個點，看有幾張畫面同意（視線夠近、換算成真實大小也差不多），選最多張同意的。
    """
    at, ray, size, name, front = [], [], [], [], []
    for im in images:
        R, c = C.rotation(im["q"]), cams[im["camera_id"]]
        for b in boxes.get(im["name"], []):
            at.append(-R.T @ np.array(im["t"], float))
            ray.append(R.T @ np.array([(b["u"] - c["cx"]) / c["fx"], (b["v"] - c["cy"]) / c["fy"], 1.0]))
            size.append(b["side"] / c["fx"])
            name.append(im["name"])
            front.append(b["front"])
    if len(set(name)) < AGREE:
        return None
    at, ray, size, name, front = np.array(at), np.array(ray), np.array(size), np.array(name), np.array(front)

    def agree(x):
        deep = np.einsum("ij,ij->i", x - at, ray) / np.einsum("ij,ij->i", ray, ray)
        real = size * deep                                                                # 照這個距離，方框是多大
        return deep, real, np.linalg.norm(at + deep[:, None] * ray - x, axis=1)
    pairs = [(a, b) for a in range(len(at)) for b in range(a + 1, len(at)) if name[a] != name[b]]
    if len(pairs) > 4000:
        pairs = [pairs[i] for i in np.random.default_rng(0).choice(len(pairs), 4000, replace=False)]
    best, most = None, 0
    for a, b in pairs:
        deep, real, off = agree(_cross(at[[a, b]], ray[[a, b]]))
        ref = float(np.median(real[[a, b]]))
        if ref <= 0:
            continue
        ok = (deep > 0) & (off < OFF * ref) & (np.abs(real / ref - 1) < SCALE)
        n = len(set(name[ok]))
        if n > most:
            best, most = ok, n
    if most < AGREE:
        return None
    x = _cross(at[best], ray[best])
    side = float(np.median(agree(x)[1][best]))
    use = best & front if (best & front).any() else best                                  # 臉朝哪邊：看得到正臉的那幾台相機的方向
    face = ((at[use] - x) / np.linalg.norm(at[use] - x, axis=1, keepdims=True)).mean(0)
    return {"臉": x.tolist(), "方框": side, "前": (face / np.linalg.norm(face)).tolist(), "幾張": most, "根據": "臉"}


def region(face: dict, up) -> dict:
    """從臉的位置推出頭的範圍：中心、半徑，和跟身體接起來的脖子高度。"""
    up, x, s = np.asarray(up, float), np.asarray(face["臉"], float), float(face["方框"])
    front = np.asarray(face["前"], float)
    front = front - (front @ up) * up
    n = np.linalg.norm(front)
    back = -front / n if n > 1e-6 else np.zeros(3)
    return {**face, "上": up.tolist(), "中心": (x + RISE * s * up + BACK * s * back).tolist(), "半徑": REACH * s, "脖子": (x - NECK * s * up).tolist()}


def from_top(xyz: np.ndarray, up, metre: float) -> dict:
    """找不到臉時：身體最上面 0.24 公尺當成頭。metre 是一公尺等於幾個重建的單位。"""
    up, s = np.asarray(up, float), FACE_M * metre
    h = np.asarray(xyz, float) @ up
    top = float(np.percentile(h, 99.8))
    cap = np.asarray(xyz, float)[h > top - 0.2 * metre]
    mid = np.median(cap, axis=0)
    centre = mid + (top - 0.12 * metre - mid @ up) * up
    return {"臉": (centre - RISE * s * up).tolist(), "方框": s, "前": [0.0, 0.0, 0.0], "幾張": 0, "根據": "身體最上面", "上": up.tolist(), "中心": centre.tolist(), "半徑": REACH * s,
            "脖子": (centre - (RISE + NECK) * s * up).tolist()}


def _rect(im: dict, c: dict, head: dict):
    """頭在這張畫面的哪一塊：（左, 上, 右, 下, 頭的半徑有幾個像素, 有幾成在畫面裡）。頭在相機後面就回 None。"""
    p = C.rotation(im["q"]) @ np.asarray(head["中心"], float) + np.asarray(im["t"], float)
    if p[2] <= head["半徑"]:
        return None
    u, v, r = c["fx"] * p[0] / p[2] + c["cx"], c["fy"] * p[1] / p[2] + c["cy"], c["fy"] * head["半徑"] / p[2]
    x0, y0, x1, y1 = max(0, int(u - r)), max(0, int(v - r)), min(c["w"], int(u + r) + 1), min(c["h"], int(v + r) + 1)
    share = max(0, x1 - x0) * max(0, y1 - y0) / (4 * r * r)
    return x0, y0, x1, y1, r, share


def pick(images: list[dict], cams: dict, head: dict) -> list[tuple[dict, tuple]]:
    """哪些畫面拿來訓練頭：[(畫面, 裁哪一塊)]。清楚的（頭在畫面上夠大）優先；清楚的不夠多、或沒有繞一圈，才往下加比較粗的。"""
    got = []
    for im in images:
        r = _rect(im, cams[im["camera_id"]], head)
        if r and r[5] >= WHOLE:
            got.append((im, r))
    if not got:
        return []
    got.sort(key=lambda g: -g[1][4])
    best = float(np.percentile([g[1][4] for g in got], 90))
    up, mid = np.asarray(head["上"], float), np.asarray(head["中心"], float)
    front = np.eye(3)[int(np.argmin(np.abs(up)))]
    e1 = front - (front @ up) * up
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(up, e1)
    rel = np.array([-C.rotation(im["q"]).T @ np.array(im["t"], float) - mid for im, _ in got])
    az = np.degrees(np.arctan2(rel @ e2, rel @ e1)) % 360
    n = sum(g[1][4] >= FINE * best for g in got)
    while n < len(got) and (n < MIN_VIEWS or C.biggest_gap(az[:n]) > MAX_GAP):
        n += 1
    return sorted(got[:n], key=lambda g: g[0]["name"])


def write(sparse: Path, folder: Path, dst: Path, head: dict) -> int:
    """準備頭的訓練資料夾：dst/images/ 是裁下來的畫面（解析度照原本，不縮放），dst/sparse/0/ 是對應的相機。回傳放了幾張。

    裁切只是把畫面的中心點搬家，所以相機的焦距不變、中心點減掉左上角的位置就對了。
    """
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image
    images, cams = C.read_images(sparse), C.read_cameras(sparse)
    chosen = pick(images, cams, head)
    if dst.exists():
        shutil.rmtree(dst)
    (dst / "images").mkdir(parents=True)

    def cut(g):
        im, (x0, y0, x1, y1, *_) = g
        to = dst / "images" / im["name"]
        to.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(folder / im["name"]) as pic:
            pic.crop((x0, y0, x1, y1)).save(to, compress_level=1)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(cut, chosen))
    views, small = [], {}
    for k, (im, (x0, y0, x1, y1, *_)) in enumerate(chosen, 1):
        c = cams[im["camera_id"]]
        small[k] = {"model": "PINHOLE", "w": x1 - x0, "h": y1 - y0, "fx": c["fx"], "fy": c["fy"], "cx": c["cx"] - x0, "cy": c["cy"] - y0}
        views.append({**im, "camera_id": k})
    C.write_text(dst / "sparse" / "0", small, views, *C.read_points(sparse))
    return len(views)


def _weight(xyz: np.ndarray, head: dict) -> np.ndarray:
    """每個點有幾成算頭的：頭的範圍裡、接縫以上是 1，接縫以下是 0，中間慢慢換過去。"""
    up, s = np.asarray(head["上"], float), float(head["方框"])
    h = (xyz @ up - float(np.asarray(head["脖子"], float) @ up)) / (2 * SEAM * s) + 0.5
    far = (OWN[1] - np.linalg.norm(xyz - np.asarray(head["中心"], float), axis=1) / s) / (OWN[1] - OWN[0])
    ease = lambda v: np.clip(v, 0, 1) ** 2 * (3 - 2 * np.clip(v, 0, 1))              # noqa: E731
    return ease(h) * ease(far)


def join(body: Path, face: Path, head: dict, out: Path) -> dict:
    """頭用頭的模型、其他用身體的模型，接成一個。接縫那一小段兩邊各自淡掉，看不出一條線。回傳兩邊各留下幾個點。"""
    lines, a = crop.read_ply(body)
    other, b = crop.read_ply(face)
    if a.dtype != b.dtype:
        raise ValueError("頭和身體的模型欄位不一樣，接不起來")
    keep = []
    for pts, mine in ((a, lambda w: 1 - w), (b, lambda w: w)):
        w = mine(_weight(np.stack([pts["x"], pts["y"], pts["z"]], 1).astype(float), head))
        opaque = 1 / (1 + np.exp(-pts["opacity"].astype(float)))
        thin = 1 - (1 - np.clip(opaque, 0, 1 - 1e-7)) ** w                       # 兩邊疊起來剛好跟原本一樣不透明
        ok = thin > 0.004
        some = pts[ok].copy()
        half = w[ok] < 1
        some["opacity"][half] = np.log(thin[ok] / (1 - thin[ok]))[half]
        keep.append(some)
    crop.write_ply(out, lines, np.concatenate(keep))
    return {"身體": int(len(keep[0])), "頭": int(len(keep[1]))}


def find(work: Path, metre: float = 0.0) -> dict | None:
    """這一件的頭在哪裡，寫到 head.json。先看臉；找不到臉、又知道比例（metre）時，用裁好的人最上面那一塊。都不行就回 None。"""
    work = Path(work)
    sparse = C.find_sparse(work / "train")
    images, cams = [im for im in C.read_images(sparse) if not C.is_anchor(im["name"])], C.read_cameras(sparse)
    folder = work / "undistorted" / "images"
    up = C.orbit(images)["up"]
    face = meet(images, cams, spot(folder if folder.is_dir() else work / "train" / "images", [im["name"] for im in images]))
    if face:
        head = region(face, up)
    elif metre > 0 and (work / "out" / "subject.ply").is_file():
        _, pts = crop.read_ply(work / "out" / "subject.ply")
        solid = 1 / (1 + np.exp(-pts["opacity"].astype(float))) > crop.SOLID
        head = from_top(np.stack([pts["x"], pts["y"], pts["z"]], 1)[solid], up, metre)
    else:
        return None
    (work / "head.json").write_text(json.dumps(head, ensure_ascii=False, indent=1), encoding="utf-8")
    return head


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="頭在空間裡的哪裡、每張畫面的頭有幾個像素")
    ap.add_argument("work", help="工作資料夾（裡面有 train/sparse/ 和畫面）")
    a = ap.parse_args(argv)
    head = find(Path(a.work))
    if head is None:
        print("找不到臉")
        return 1
    sparse = C.find_sparse(Path(a.work) / "train")
    got = pick(C.read_images(sparse), C.read_cameras(sparse), head)
    side = sorted(2 * r[4] for _, r in got)
    print(f"{head['幾張']} 張畫面說的是同一張臉。拿來訓練頭的有 {len(got)} 張，頭的範圍在畫面上是 {round(side[0])} 到 {round(side[-1])} 個像素" if got else "沒有拍到整個頭的畫面")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
