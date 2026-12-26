"""看懂人：一張人像裡，每個像素是身體的哪裡（29 類）、308 個點在哪裡、表面朝哪裡。由別的程式用「有 PyTorch 的 Python」叫起來，不用自己跑。

    <有 PyTorch 的 Python> read_net.py <工作.json> --models <模型資料夾>

工作.json 是一串 {"圖": 檔案, "存": 檔案.npz, "框": [左, 上, 右, 下], "要": ["分區", "點", "法線"], "放大": true}
  框    人在圖上的哪裡（像素）。不給就看圖自己的透明度；沒有透明度就是整張
  要    不給就是三樣都要
  放大  看完整個人，再把頭和兩隻手各放大看一次，蓋掉原本的。整個人塞進 1,024 個像素高的時候，一根手指只有五、六個像素寬，分不開
存下來的：
  parts   每個像素是哪一類：CLASSES 的編號，0 是背景
  sure    分得多有把握（0 到 255）
  points  308 個點：往右、往下第幾個像素（左上角是 0,0）、把握（0 到 1）
  normal  表面朝哪裡：往右、往上、往鏡頭（-127 到 127）
  boxes   放大看的是哪幾塊（JSON）

三個模型（Sapiens2-1B 的分區、關鍵點、法線）輪流上顯卡，一次只有一個。每一塊都左右翻過來再看一次取平均，兩邊比較對稱，雜訊也少。
去過背的圖先墊成灰色再看：照片和算圖墊一樣的底，兩張量出來的才能比。
模型都是 safetensors、不帶程式碼、固定版本、執行時不連網路。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from few_net import MEAN, STD, _free, frame, look

FOLDERS = {"分區": "seg", "點": "pose", "法線": "normal"}          # 三個模型各自的資料夾，host/tools.json 照這個放
SIZE = 768, 1024      # 模型看的大小：寬、高
CLASSES = ("背景", "其他衣物", "眼鏡", "臉和脖子", "頭髮", "左腳", "左手", "左前臂", "左小腿", "左鞋", "左襪", "左上臂", "左大腿", "下半身衣服",
           "右腳", "右手", "右前臂", "右小腿", "右鞋", "右襪", "右上臂", "右大腿", "軀幹", "上半身衣服", "下唇", "上唇", "下排牙齒", "上排牙齒", "舌頭")
MIRROR = [CLASSES.index({"左": "右", "右": "左"}.get(c[0], c[0]) + c[1:]) for c in CLASSES]      # 左右翻過來以後，左手變右手
FACE = [CLASSES.index(c) for c in ("眼鏡", "臉和脖子", "下唇", "上唇", "下排牙齒", "上排牙齒", "舌頭")]
HAIR, HANDS = CLASSES.index("頭髮"), {"左手": CLASSES.index("左手"), "右手": CLASSES.index("右手")}
GROUPS = {"頭": [0, 1, 2, 3, 4, *range(70, 308)], "右手": [*range(21, 42)], "左手": [*range(42, 63)]}      # 308 個點裡，哪些是放大那一塊看得比較準的
SOFT = 0.15           # 放大那一塊最外圈這麼寬（半個方框的比例），慢慢換回整個人看到的，沒有接縫
AGREE = 0.08          # 放大看到的點，離整個人看到的不能超過方框高的這麼多。兩隻手疊在一起時，放大那一塊會認成另一隻手
SEEN = 0.3            # 點的把握要有這麼高才算看到
STRIP = 256           # 貼回原圖時一次算幾列。圖再大，顯存都一樣多
IRIS = (273, 277), (282, 286)                                    # 兩眼虹膜三點鐘和九點鐘方向的點：距離就是虹膜的直徑
MARKS = {"手指": range(21, 63), "身體": [*range(21), *range(63, 70)]}               # 臉以外的點，各自出數字
ZONES = {"臉": FACE, "頭髮": [HAIR], "手": [*HANDS.values()], "衣服和鞋": [i for i, c in enumerate(CLASSES) if c.endswith(("衣服", "衣物", "鞋", "襪"))],
         "身體皮膚": [i for i, c in enumerate(CLASSES) if c.endswith(("腳", "臂", "腿", "軀幹"))]}


def flat(im: Image.Image) -> tuple[Image.Image, tuple]:
    """（墊在灰底上的圖, 人的方框）。沒有透明度就原樣、方框是整張。"""
    im = ImageOps.exif_transpose(im)
    box = (0, 0, *im.size)
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
        box = im.getchannel("A").point(lambda v: 255 * (v > 127)).getbbox() or box
        im = Image.alpha_composite(Image.new("RGBA", im.size, (128, 128, 128, 255)), im)
    return im.convert("RGB"), box


def _span(on: np.ndarray) -> tuple[int, int, int, int] | None:
    """一區的方框。零星認錯的幾個像素不算：左右上下各丟掉最外面的千分之五。"""
    ys, xs = np.nonzero(on)
    if len(ys) < max(30, on.size * 2e-5):
        return None
    (x0, x1), (y0, y1) = (np.percentile(v, (.5, 99.5)) for v in (xs, ys))
    return int(x0), int(y0), int(x1) + 1, int(y1) + 1


def close_ups(parts: np.ndarray) -> dict[str, tuple]:
    """分區的結果 → 頭和兩隻手的方框（像素）。看不到的就沒有。

    長頭髮會一路垂到腰，頭的方框只到脖子為止：放大是要看清楚臉和頭皮那一塊。看不到臉（背面）時，頭髮最上面跟寬度差不多高的那一段當作頭。
    """
    out = {}
    face, hair = _span(np.isin(parts, FACE)), _span(parts == HAIR)
    if face or hair:
        top = min(b[1] for b in (face, hair) if b)
        low = face[3] if face else min(hair[3], top + round(1.3 * (hair[2] - hair[0])))
        head = _span(np.isin(parts[top:low], [*FACE, HAIR]))
        if head:
            tall, mid = low - top, (face[0] + face[2]) / 2 if face else (head[0] + head[2]) / 2
            out["頭"] = int(max(head[0], mid - tall)), top, int(min(head[2], mid + tall)) + 1, low
    for name, k in HANDS.items():
        if b := _span(parts == k):
            out[name] = b
    return out


def join(whole: np.ndarray, near: dict[str, tuple[np.ndarray, tuple]]) -> np.ndarray:
    """整個人看到的 308 個點，換成放大看到的（同一個點）。放大的那一塊自己沒把握、或跑到另一隻手上，就留著原本的。"""
    out = whole.copy()
    for name, (p, box) in near.items():
        i = np.array(GROUPS[name])
        far = np.hypot(*(p[i, :2] - whole[i, :2]).T) > AGREE * (box[3] - box[1])
        good = (p[i, 2] >= SEEN) & ~(far & (whole[i, 2] >= SEEN))
        out[i[good]] = p[i[good]]
    return out


def paste(maps: list, w: int, h: int, keep) -> list[np.ndarray]:
    """[(C×高×寬 的結果, 它是圖上的哪一塊, 是不是放大的)] → 整張圖。後面的蓋掉前面的，放大的邊緣慢慢換過去。

    一次算 STRIP 列。keep 收到 C×列數×寬，回 [要留下來的, …]（每一樣都是列在最前面），各自接成一張。
    """
    import torch
    import torch.nn.functional as F
    rows = []
    with torch.inference_mode():
        for y in range(0, h, STRIP):
            n, got = min(STRIP, h - y), 0
            for m, (x0, y0, x1, y1), near in maps:
                v = ((torch.arange(y, y + n, device=m.device) + .5 - y0) / (y1 - y0) * 2 - 1)[:, None].expand(n, w)
                u = ((torch.arange(w, device=m.device) + .5 - x0) / (x1 - x0) * 2 - 1)[None].expand(n, w)
                k = 1 - torch.maximum(u.abs(), v.abs())                # 離這一塊的邊多遠：邊上是 0、正中間是 1
                k = (k / SOFT).clamp(0, 1) if near else (k > 0).to(m.dtype)
                got = got * (1 - k) + k * F.grid_sample(m[None], torch.stack([u, v], -1)[None].to(m.dtype), mode="bilinear", padding_mode="border", align_corners=False)[0]
            rows.append([a.cpu().numpy() for a in keep(got)])
    return [np.concatenate(a) for a in zip(*rows)]


class Net:
    """一個模型。one(圖, 3:4 的方框) → 那一塊的結果（左右翻過來再看一次，取平均）。"""

    def __init__(self, kind: str, models: Path):
        import torch
        import transformers as T
        cls = {"分區": T.Sapiens2ForSemanticSegmentation, "點": T.Sapiens2ForPoseEstimation, "法線": T.Sapiens2ForNormalEstimation}[kind]
        self.kind, self.net = kind, cls.from_pretrained(models / FOLDERS[kind], dtype=torch.float16, device_map={"": 0}, local_files_only=True, use_safetensors=True).eval()
        self.pairs = torch.tensor(self.net.config.flip_pairs, device="cuda") if kind == "點" else None

    def one(self, im: Image.Image, box: tuple):
        import torch
        import torch.nn.functional as F
        with torch.inference_mode():
            x = torch.from_numpy(((look(im, box, *SIZE) - MEAN) / STD).transpose(2, 0, 1).copy())[None].cuda().half()
            if self.kind == "點":
                return spots((self.net(x).heatmaps + self.net(x.flip(-1), flip_pairs=self.pairs).heatmaps).float() / 2, box)
            if self.kind == "分區":
                a, b = (self.net(v).logits.float().softmax(1)[0] for v in (x, x.flip(-1)))
                return (a + b[MIRROR].flip(-1)) / 2
            a, b = (F.normalize(self.net(v).normals.float()[0], dim=0) for v in (x, x.flip(-1)))
            return F.normalize(a + b.flip(-1) * torch.tensor([-1., 1, 1], device=b.device)[:, None, None], dim=0)


def spots(heat, box: tuple) -> np.ndarray:
    """熱圖 → (308, 3)：在圖上的位置（像素）、把握。官方的算法，量得到熱圖一格的幾分之一；熱圖第一格和最後一格的中心，對到輸入第一個和最後一個像素的中心。"""
    from transformers.models.sapiens2.image_processing_sapiens2 import get_keypoint_predictions, post_dark_unbiased_data_processing
    at, sure = get_keypoint_predictions(heat)
    at, (h, w) = post_dark_unbiased_data_processing(at, heat)[0].cpu().numpy(), heat.shape[-2:]
    (x0, y0, x1, y1), (W, H) = box, SIZE
    return np.stack([x0 + (at[:, 0] * (W - 1) / (w - 1) + .5) / W * (x1 - x0), y0 + (at[:, 1] * (H - 1) / (h - 1) + .5) / H * (y1 - y0), sure[0].cpu().numpy().clip(0, 1)], 1).astype(np.float32)


def read(jobs: list[dict], net, say=lambda text: None) -> list[dict]:
    """每一件工作看完的結果。net(哪一種) → 有 one() 的模型；一種模型看完全部的圖，才換下一種。"""
    done = [{} for _ in jobs]
    wants = [set(j.get("要") or FOLDERS) | ({"分區"} if j.get("放大", True) else set()) for j in jobs]      # 要先分區，才知道頭和手在哪裡

    def opened(j):
        with Image.open(j["圖"]) as im:
            im, box = flat(im)
        return im, frame(j.get("框") or box)
    for kind in FOLDERS:
        todo = [i for i, w in enumerate(wants) if kind in w]
        if not todo:
            continue
        t, model = time.monotonic(), net(kind)
        for i in todo:
            (im, box), r = opened(jobs[i]), done[i]
            first = model.one(im, box)
            if kind == "分區":
                full = lambda maps: paste(maps, *im.size, lambda p: [p.argmax(0).byte(), (p.amax(0) * 255).byte()])          # noqa: B023,E731
                r["parts"], r["sure"] = full([(first, box, False)])
                r["boxes"] = {k: frame(b, .15) for k, b in close_ups(r["parts"]).items()} if jobs[i].get("放大", True) else {}
                if r["boxes"]:
                    r["parts"], r["sure"] = full([(first, box, False), *((model.one(im, b), b, True) for b in r["boxes"].values())])
            elif kind == "點":
                r["points"] = join(first, {k: (model.one(im, b), b) for k, b in r.get("boxes", {}).items()})
            else:
                r["normal"], = paste([(first, box, False), *((model.one(im, b), b, True) for b in r.get("boxes", {}).values())], *im.size,
                                     lambda p: [(p / p.norm(dim=0).clamp_min(1e-6) * 127).round().char().permute(1, 2, 0)])
        del model
        _free()
        say(f"{kind}：{len(todo)} 張，{time.monotonic() - t:.0f} 秒")
    return done


def overlay_extra(folder: Path):
    """給 overlay.run() 的 extra。folder 裡 photo/<名稱>.npz 和 render/<名稱>.npz 是照片和算圖各看一次的結果：
    臉上（眉、眼、鼻、嘴、耳、虹膜）的點、手指、身體各差多少，並把照片分區。兩邊都看得到的點才比；虹膜當尺，像素換成公釐。"""
    def extra(stem: str, photo, render) -> dict:
        (a, p), (_, q) = ((z["parts"], z["points"]) for z in (np.load(folder / side / f"{stem}.npz") for side in ("photo", "render")))
        good = (p[:, 2] >= SEEN) & (q[:, 2] >= SEEN)
        pair = lambda want: (p[(i := [k for k in want if good[k]]), :2], q[i, :2])                    # noqa: E731
        wide = [float(np.hypot(*(p[i, :2] - p[j, :2]))) for i, j in IRIS if min(p[i, 2], p[j, 2]) >= SEEN]
        more = {"regions": {k: on for k, v in ZONES.items() if (on := np.isin(a, v)).any()}, "marks": {k: pair(v) for k, v in MARKS.items() if any(good[i] for i in v)}}
        if good[70:].any():
            more["pa"], more["pb"] = pair(range(70, 308))
            more["unit_px"] = max(wide, default=None)                                                 # 臉側著的時候，遠的那一眼看起來比較窄
        return more
    return extra


def main(argv=None) -> int:
    import torch
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="看懂人：分區、308 個點、法線")
    ap.add_argument("jobs", type=Path)
    ap.add_argument("--models", type=Path, required=True)
    a = ap.parse_args(argv)
    jobs = json.loads(a.jobs.read_text(encoding="utf-8"))
    for j, r in zip(jobs, read(jobs, lambda kind: Net(kind, a.models), lambda t: print(t, flush=True))):
        Path(j["存"]).parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(j["存"], boxes=json.dumps(r.pop("boxes", {}), ensure_ascii=False), **r)
    print(f"看完 {len(jobs)} 張，顯存最多用到 {torch.cuda.max_memory_reserved() / 2 ** 20:,.0f} MiB", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
