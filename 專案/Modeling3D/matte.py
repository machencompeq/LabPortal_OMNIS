"""步驟 1：去背。每張畫面算出人的範圍，存成背景透明的 PNG。

    python matte.py <來源資料夾> <輸出資料夾> --model <去背模型.onnx>

來源是校正過鏡頭變形的畫面（PNG），輸出給訓練工具用，檔名一樣。來源不會被改。
訓練工具看到透明的地方就不會長東西（2026-12-24 實測），所以模型裡不會有房間，頭髮邊緣也比較乾淨。

模型用 BiRefNet 的 ONNX 檔（MIT 授權）。輸入大小從模型檔讀，所以一般版、人像版、高解析版都能用。
用到顯卡時會先向顯卡仲裁器借。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ComputeQueue"))

import gpu_guard  # noqa: E402

MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
GPU = ("CUDAExecutionProvider", "DmlExecutionProvider")
NEED_MIB = 6000


def providers(device: str, available: list[str]) -> list[str]:
    """要用哪個執行方式。auto：有顯卡用顯卡，沒有用處理器。"""
    gpu = [p for p in GPU if p in available]
    if device == "gpu" and not gpu:
        raise SystemExit("這個 onnxruntime 不能用顯卡。裝 onnxruntime-gpu 或 onnxruntime-directml")
    return ([] if device == "cpu" else gpu[:1]) + ["CPUExecutionProvider"]


def alpha(session, im: Image.Image, size: int = 1024) -> Image.Image:
    """一張畫面的透明度（白的是人）。"""
    inp = session.get_inputs()[0]
    h, w = (d if isinstance(d, int) and d > 0 else size for d in inp.shape[2:4])
    x = (np.asarray(im.convert("RGB").resize((w, h), Image.BILINEAR), np.float32) / 255 - MEAN) / STD
    y = session.run(None, {inp.name: x.transpose(2, 0, 1)[None]})[-1]
    y = 1 / (1 + np.exp(-np.asarray(y, np.float32).reshape(y.shape[-2], y.shape[-1])))
    return Image.fromarray((y * 255 + 0.5).astype(np.uint8)).resize(im.size, Image.BILINEAR)


def run(src: Path, dst: Path, session, size: int = 1024) -> dict:
    """src 裡每一張去背後存到 dst。回傳張數和人佔畫面的比例。"""
    if not src.is_dir():
        raise SystemExit("找不到來源資料夾")
    dst.mkdir(parents=True, exist_ok=True)
    cover = []
    for p in sorted(src.iterdir()):
        if p.suffix.lower() != ".png":
            raise SystemExit(f"{p.name} 不是 PNG。訓練工具要求檔名一模一樣，所以畫面一開始就要存成 PNG")
        with Image.open(p) as im:
            rgb = im.convert("RGB")
        a = alpha(session, rgb, size)
        rgb.putalpha(a)
        rgb.save(dst / p.name, compress_level=3)
        cover.append(float(np.asarray(a, np.float32).mean() / 255))
    if not cover:
        raise SystemExit("來源資料夾裡沒有畫面")
    return {"張數": len(cover), "人佔畫面": round(float(np.median(cover)), 3), "空的": sum(c < 0.01 for c in cover)}


def main(argv=None, lease_fn=None, make_session=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="去背：畫面換成背景透明的 PNG")
    ap.add_argument("src", help="來源資料夾：校正過的畫面（PNG）")
    ap.add_argument("dst", help="輸出資料夾：去背後的畫面")
    ap.add_argument("--model", required=True, help="去背模型的 .onnx 檔")
    ap.add_argument("--device", choices=("auto", "gpu", "cpu"), default="auto")
    ap.add_argument("--size", type=int, default=1024, help="模型檔沒寫輸入大小時用這個")
    ap.add_argument("--wait", type=float, default=600, help="顯卡被佔用時最多等幾秒")
    ap.add_argument("--no-gate", action="store_true", help="顯卡仲裁器沒開時不看舊規則直接跑")
    a = ap.parse_args(argv)
    src, dst = Path(a.src).resolve(), Path(a.dst).resolve()
    if make_session is None:
        import onnxruntime as ort

        def make_session(path, prov):
            return ort.InferenceSession(path, providers=prov)
        available = ort.get_available_providers()
    else:
        available = list(GPU) + ["CPUExecutionProvider"]
    prov = providers(a.device, available)
    if prov[0] == "CPUExecutionProvider":
        stats = run(src, dst, make_session(a.model, prov), a.size)
    else:
        try:
            with gpu_guard.borrow("3D 人像去背", NEED_MIB, a.wait, lease_fn, a.no_gate):
                stats = run(src, dst, make_session(a.model, prov), a.size)
        except gpu_guard.Busy as e:
            print(f"{e}。或加 --device cpu 用處理器慢慢算")
            return 4
    print(f"去背 {stats['張數']} 張，人大約佔畫面的 {stats['人佔畫面'] * 100:.0f}%")
    if stats["空的"]:
        print(f"有 {stats['空的']} 張幾乎整張透明，模型沒認出人。看一下輸出資料夾裡那幾張")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
