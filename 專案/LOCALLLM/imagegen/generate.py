"""地端生圖：Z-Image-Turbo（Tongyi-MAI，Apache-2.0，固定 commit），照 GPU 使用規則當「大任務」跑。

    python generate.py "一隻在圖書館看書的貓，水彩風格" --out outputs --count 2

流程：
1. 向 GPU 仲裁器拿租約（LLM 卸載、排隊等）＋全主機大任務檔案鎖。仲裁器沒開時退回舊規則：
   Ollama 有載入模型就不做。
2. 用 engine.py 分兩段載入出圖（見該檔說明），段與段之間由 gpu_lease 續約。
3. 做完卸載、清 CUDA 快取、歸還租約，LLM 立刻恢復。
網頁（Portal 對話頁）走 server.py，同一個引擎。

離開碼：0 成功；75 顯卡等不到（可稍後重試）；其他為錯誤。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import engine
import engine_sdxl

ROOT = Path(__file__).resolve()
sys.path.insert(0, str(ROOT.parents[2] / "ComputeQueue"))
from gpu_lease import batch_file_lock, gate_status, gpu_lease  # noqa: E402

ENGINES = {"zimage": engine, "realvis": engine_sdxl}   # 白名單
EXIT_BUSY = 75


def render(eng, embeds, args, out_dir: Path) -> list[dict]:
    results = []
    with eng.Renderer() as r:
        for index, embed in enumerate(embeds):
            for n in range(args.count):
                image, seed, seconds = r.render(embed, args.width, args.height,
                                                args.seed + n if args.seed is not None else None)
                name = out_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{index + 1}-{seed}.png"
                image.save(name)
                results.append({"file": str(name), "seed": seed, "seconds": seconds})
                print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="地端生圖（Z-Image-Turbo）")
    parser.add_argument("prompt", nargs="+", help="提示詞（可多個）")
    parser.add_argument("--out", type=Path, default=ROOT.parent / "outputs")
    parser.add_argument("--width", type=int, default=1024)
    parser.add_argument("--height", type=int, default=1024)
    parser.add_argument("--count", type=int, default=1, help="每個提示詞幾張")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--model", choices=sorted(ENGINES), default="zimage")
    parser.add_argument("--wait", type=float, default=600, help="最多等顯卡幾秒")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    import torch
    eng = ENGINES[args.model]
    eng.model_dir()
    with batch_file_lock() as got_lock:
        if not got_lock:
            print("另一個大任務正在用顯卡（gpu-batch.lock），稍後再試", file=sys.stderr)
            return EXIT_BUSY
        with gpu_lease("生圖", eng.NEED_MIB, args.wait, project="LOCALLLM") as lease:
            if lease is None:
                status = gate_status()
                print("GPU 仲裁器沒開，照舊規則：Ollama 載著模型就不做", file=sys.stderr)
                import urllib.request
                try:
                    with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=3) as r:
                        if json.load(r).get("models"):
                            return EXIT_BUSY
                except OSError:
                    pass
            elif not lease["ok"]:
                print(lease.get("reason", "等不到顯卡"), file=sys.stderr)
                return EXIT_BUSY
            else:
                print(f"拿到顯卡：等了 {lease['waited_s']} 秒，卸載 {lease['unloaded'] or '無'}，"
                      f"剩 {lease['vram_free_mib']} MiB", flush=True)
            started = time.monotonic()
            torch.cuda.reset_peak_memory_stats()
            embeds = eng.encode(args.prompt)
            peak_encode = torch.cuda.max_memory_allocated() >> 20
            torch.cuda.reset_peak_memory_stats()
            results = render(eng, embeds, args, args.out)
            peak_render = torch.cuda.max_memory_allocated() >> 20
            print(json.dumps({"images": len(results), "total_s": round(time.monotonic() - started, 1),
                              "peak_encode_mib": peak_encode, "peak_render_mib": peak_render}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
