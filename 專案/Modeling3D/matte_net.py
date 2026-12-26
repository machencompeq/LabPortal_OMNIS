"""去背：每張畫面算出人的透明度，細到一根一根的頭髮。由 matte.py 用「有 PyTorch 的 Python」叫起來，不用自己跑。

    <有 PyTorch 的 Python> matte_net.py <來源資料夾> <輸出資料夾> --models <模型資料夾>

三個模型接起來，每一個只做它最會的：
  1. grounding-dino/  人在畫面的哪裡（方框）。好幾個人時拿中間的、大的那一個
  2. sam2/            方框裡哪些是人（粗的範圍，一格大約畫面的 1/256）。畫面自己已經帶著輪廓時，這兩步都不用
  3. vitmatte/        範圍的邊緣往內往外各留一圈「要細看」，只有這一圈交給它算透明度，頭髮才不會被一刀切掉
細看的那一步照原圖的解析度一塊一塊算（TILE），再把接縫慢慢換過去，所以畫面多大顯存都一樣多。
2026-12-25 用同一批頭部畫面比：去背之後再訓練，沒看過的角度從 24.5 dB 升到 34.7 dB，因為訓練工具不會再拿點去填背景。

這個檔的計算只用 numpy 和 Pillow；PyTorch 和 transformers 只在 load() 裡用到，所以沒裝也能測其他部分。
模型都是 safetensors、不帶程式碼、執行時不連網路。
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

SIDE = 2048           # 人的那一塊最長縮到這麼大再細看。頭的那一塊本來就不到這麼大，照原本的解析度
TILE, LAP = 1024, 128  # 細看時一塊多大、相鄰兩塊重疊多少
BAND = 0.03           # 邊緣往內、往外各看多寬（人的那一塊長邊的比例）。頭髮飄出去的距離要在裡面
ROUGH = 1.5           # 粗的範圍自己大約有幾格不準。窄的地方再怎麼少看，也不能比這個少
KNOWN = 0.004         # 畫面自己帶著的輪廓（整張畫面去背的結果）準到多少，人的那一塊長邊的比例
PAD = 0.06            # 方框外面多留多少，頭髮飄出去才不會被切掉
SCORE = 0.3           # 方框至少要有幾分才算人
FOLDERS = ("grounding-dino", "sam2", "vitmatte")      # 三個模型各自的資料夾，host/tools.json 照這個放


def choose(found: list, size: tuple[int, int]) -> int | None:
    """好幾個人時要哪一個：涵蓋畫面中間的優先，再看分數和大小。一個都沒有回 None。"""
    if not found:
        return None
    b, s = np.array([f[0] for f in found], float), np.array([f[1] for f in found], float)
    w, h = size
    area = np.maximum(b[:, 2] - b[:, 0], 0) * np.maximum(b[:, 3] - b[:, 1], 0)
    middle = (b[:, 0] < w / 2) & (b[:, 2] > w / 2) & (b[:, 1] < h * 0.8) & (b[:, 3] > h * 0.2)
    return int(np.argmax(s * np.sqrt(area) * (middle + 0.1)))


def known(im: Image.Image) -> np.ndarray | None:
    """畫面自己帶著的輪廓（0 到 1）。沒有透明度、或整張都一樣就是還不知道，回 None。"""
    if im.mode != "RGBA":
        return None
    a = np.asarray(im.getchannel("A"), np.float32) / 255
    return a if (a > 0.5).any() and (a < 0.5).any() else None


def grow(m: np.ndarray, r: int) -> np.ndarray:
    """範圍往外長 r 個像素（方形）。用累加算，r 多大都一樣快。"""
    h, w = m.shape
    c = np.zeros((h + 1, w + 1), np.int32)
    c[1:, 1:] = m.astype(np.int32).cumsum(0).cumsum(1)
    y0, y1 = np.clip(np.arange(h) - r, 0, h), np.clip(np.arange(h) + r + 1, 0, h)
    x0, x1 = np.clip(np.arange(w) - r, 0, w), np.clip(np.arange(w) + r + 1, 0, w)
    return c[y1][:, x1] - c[y0][:, x1] - c[y1][:, x0] + c[y0][:, x0] > 0


def trimap(m: np.ndarray, r: int, least: int | None = None) -> np.ndarray:
    """1 確定是人、0 確定不是、0.5 要細看（邊緣往內往外各 r 個像素）。

    鞋子和手比兩圈還窄，往內看 r 個像素就整隻都要細看，細看的模型沒有一塊「確定是人」可以比：白鞋子的鞋頭被當成剩兩成不透明，
    模型上就是一個洞（2026-12-26 量到的）。所以給 least（粗的範圍自己有多不準）時，窄的地方往內少看一點，中間那一半左右直接算是人。
    """
    out = np.full(m.shape, 0.5, np.float32)
    out[~grow(~m, r)] = 1
    out[~grow(m, r)] = 0
    while least and r // 2 >= least:
        wide = grow(~grow(~m, 2 * r), 2 * r)                           # 放得下邊長 4r 的方塊就不算窄，照原本的看
        r //= 2                                                        # 窄的只看一半，更窄的再減半
        out[~grow(~m, r) & ~wide] = 1
    return out


def tiles(h: int, w: int, side: int, lap: int) -> list[tuple[int, int, int, int]]:
    """把畫面切成最大 side 的方塊，相鄰的至少重疊 lap：[(上, 下, 左, 右)]。"""
    def cuts(n):
        if n <= side:
            return [(0, n)]
        k = -(-(n - lap) // (side - lap))
        return [(a, a + side) for a in (round(i * (n - side) / (k - 1)) for i in range(k))]
    return [(y0, y1, x0, x1) for y0, y1 in cuts(h) for x0, x1 in cuts(w)]


def refine_tiles(rgb: np.ndarray, tri: np.ndarray, refine, side: int = TILE, lap: int = LAP) -> np.ndarray:
    """一塊一塊算透明度再接起來。整塊都確定的不用算；接縫照離邊多遠慢慢換過去。"""
    h, w = tri.shape
    total, weight = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32)
    for y0, y1, x0, x1 in tiles(h, w, side, lap):
        part = tri[y0:y1, x0:x1]
        if not (part == 0.5).any():
            continue

        def ramp(n, first, last):                                      # 畫面真正的邊不用淡掉
            i, r = np.arange(n) + 0.5, np.ones(n)
            r = r if first else np.minimum(r, i / lap)
            return r if last else np.minimum(r, (n - i) / lap)
        k = (ramp(y1 - y0, y0 == 0, y1 == h)[:, None] * ramp(x1 - x0, x0 == 0, x1 == w)[None]).astype(np.float32)
        total[y0:y1, x0:x1] += k * refine(rgb[y0:y1, x0:x1], part)
        weight[y0:y1, x0:x1] += k
    out = np.divide(total, weight, out=np.zeros_like(total), where=weight > 0)
    return np.where(tri == 0.5, np.clip(out, 0, 1), tri)


def _scale(a: np.ndarray, size: tuple[int, int], box=None, how=Image.BILINEAR) -> np.ndarray:
    return np.asarray(Image.fromarray(a.astype(np.float32), "F").resize(size, how, box=box))


def cut(im: Image.Image, steps, side: int = SIDE, tile: int = TILE, box: tuple | None = None, seen: np.ndarray | None = None) -> np.ndarray | None:
    """一張畫面的透明度（跟原圖一樣大，0 到 1）。認不出人回 None。

    box：已經知道人在哪裡（左、上、右、下），就不用找。
    seen：已經有輪廓（known），就不用再猜一次哪裡是人，只把邊緣照更高的解析度重看。
    """
    w, h = im.size
    if seen is not None:
        ys, xs = np.nonzero(seen > 0.5)
        box, rough = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1), seen - 0.5
    elif box is None:
        found = steps.find(im)
        k = choose(found, (w, h))
        if k is None:
            return None
        box = found[k][0]
    if seen is None:
        rough = steps.outline(im, box)
    if not (rough > 0).any():
        return None
    pad = PAD * max(box[2] - box[0], box[3] - box[1])
    x0, y0, x1, y1 = int(max(0, box[0] - pad)), int(max(0, box[1] - pad)), int(min(w, box[2] + pad)), int(min(h, box[3] + pad))
    f = min(1.0, side / max(x1 - x0, y1 - y0))
    size = max(1, round((x1 - x0) * f)), max(1, round((y1 - y0) * f))
    piece = im.crop((x0, y0, x1, y1))
    rgb = np.asarray(piece.resize(size, Image.LANCZOS) if f < 1 else piece, np.float32) / 255
    mh, mw = rough.shape
    inside = _scale(rough, size, (x0 * mw / w, y0 * mh / h, x1 * mw / w, y1 * mh / h)) > 0
    off = KNOWN * max(size) if seen is not None else ROUGH * f * max(w / mw, h / mh)                # 範圍自己有多不準
    tri = trimap(inside, max(4, round(BAND * max(size))), max(2, round(off)))
    a = refine_tiles(rgb, tri, steps.refine, tile, min(LAP, tile // 4))
    out = np.zeros((h, w), np.float32)
    out[y0:y1, x0:x1] = np.clip(_scale(a, (x1 - x0, y1 - y0), how=Image.BICUBIC), 0, 1) if f < 1 else a
    return out


def run(src: Path, dst: Path, steps, side: int = SIDE, say=lambda text: None) -> dict:
    """src 裡每一張去背後存到 dst，檔名一樣、顏色不動，只加透明度。

    原本就帶著（粗的）輪廓的，照那個輪廓細看邊緣：頭是從去過背的整張畫面裁下來的，再猜一次反而會猜錯，前後兩次也不一定是同一個人。
    認不出人的照原樣交出去：整張變透明的話，訓練工具會以為那個角度什麼都沒有。
    """
    if not src.is_dir():
        raise SystemExit("找不到來源資料夾")
    files = sorted(p for p in src.iterdir() if p.is_file())
    for p in files:
        if p.suffix.lower() != ".png":
            raise SystemExit(f"{p.name} 不是 PNG。訓練工具要求檔名一模一樣，所以畫面一開始就要存成 PNG")
    if not files:
        raise SystemExit("來源資料夾裡沒有畫面")
    dst.mkdir(parents=True, exist_ok=True)
    cover, none, saving = [], [], []

    def read(p):
        with Image.open(p) as im:
            im.load()
            return im
    with ThreadPoolExecutor(4) as pool:                                # 大張的 PNG 讀寫比算還慢，分給別的執行緒做
        ahead = [pool.submit(read, p) for p in files[:4]]
        for i, p in enumerate(files):
            im = ahead.pop(0).result()
            if i + 4 < len(files):
                ahead.append(pool.submit(read, files[i + 4]))
            rgb = im.convert("RGB")
            a = cut(rgb, steps, side, seen=known(im))
            if a is None:
                none.append(p.name)
                rgb = im
            else:
                cover.append(float(a.mean()))
                rgb.putalpha(Image.fromarray((a * 255 + 0.5).astype(np.uint8)))
            saving.append(pool.submit(rgb.save, dst / p.name, compress_level=1))
            if len(saving) > 6:
                saving.pop(0).result()
            if (i + 1) % 10 == 0 or i + 1 == len(files):
                say(f"去背 {i + 1}/{len(files)}")
        for s in saving:
            s.result()
    return {"張數": len(files), "人佔畫面": round(float(np.median(cover)), 3) if cover else 0.0, "沒認出人": none}


def load(folder: Path, device: str):
    """三個模型叫起來。用顯卡時用半精度，透明度跟全精度差不到一階。"""
    import torch
    import torch.nn.functional as F
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor, Sam2Model, Sam2Processor, VitMatteForImageMatting
    only = {"local_files_only": True, "use_safetensors": True}
    dino, sam, matting = (folder / n for n in FOLDERS)
    prep_d, prep_s = AutoProcessor.from_pretrained(dino, local_files_only=True), Sam2Processor.from_pretrained(sam, local_files_only=True)
    net_d = AutoModelForZeroShotObjectDetection.from_pretrained(dino, **only).to(device).eval()
    net_s = Sam2Model.from_pretrained(sam, **only).to(device).eval()
    net_m = VitMatteForImageMatting.from_pretrained(matting, **only).to(device).eval()
    half = torch.autocast(device, torch.float16, enabled=device == "cuda")

    class Steps:
        @torch.no_grad()
        def find(self, im):
            small = im.copy()
            small.thumbnail((1024, 1024))
            q = prep_d(images=small, text="a person.", return_tensors="pt").to(device)
            r = prep_d.post_process_grounded_object_detection(net_d(**q), q.input_ids, threshold=SCORE, text_threshold=0.25, target_sizes=[im.size[::-1]])[0]
            return list(zip(r["boxes"].float().cpu().numpy().tolist(), r["scores"].float().cpu().numpy().tolist()))

        @torch.no_grad()
        def outline(self, im, box):
            q = prep_s(images=im, input_boxes=[[list(box)]], return_tensors="pt").to(device)
            m = net_s(**q, multimask_output=False).pred_masks
            return m.reshape(m.shape[-2:]).float().cpu().numpy()

        @torch.no_grad()
        def refine(self, rgb, tri):
            h, w = tri.shape
            x = np.concatenate([(rgb.transpose(2, 0, 1) - 0.5) / 0.5, tri[None]]).astype(np.float32)
            x = F.pad(torch.from_numpy(x)[None].to(device), (0, -w % 32, 0, -h % 32))
            with half:
                a = net_m(pixel_values=x).alphas
            return a[0, 0, :h, :w].float().cpu().numpy()
    return Steps()


def _torch_peak() -> float:
    import torch
    return torch.cuda.max_memory_reserved() / 2 ** 20


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="去背：畫面換成背景透明的 PNG")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--models", required=True, help="裡面有三個資料夾：" + "、".join(FOLDERS))
    ap.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    ap.add_argument("--side", type=int, default=SIDE)
    a = ap.parse_args(argv)
    began = time.monotonic()
    steps = load(Path(a.models), a.device)
    print(f"去背的模型載好了（{time.monotonic() - began:.0f} 秒）", flush=True)
    got = run(Path(a.src), Path(a.dst), steps, a.side, lambda t: print(t, flush=True))
    print(f"去背 {got['張數']} 張，人大約佔畫面的 {got['人佔畫面'] * 100:.0f}%" + ("" if a.device == "cpu" else f"，顯存最多用到 {_torch_peak():,.0f} MiB"))
    if got["沒認出人"]:
        print(f"有 {len(got['沒認出人'])} 張沒認出人，照原樣留著：" + "、".join(got["沒認出人"][:5]) + ("…" if len(got["沒認出人"]) > 5 else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
