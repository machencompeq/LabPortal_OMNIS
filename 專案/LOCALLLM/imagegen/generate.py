"""地端生圖：Z-Image-Turbo（Tongyi-MAI，Apache-2.0，固定 commit），照 GPU 使用規則當「大任務」跑。

    python generate.py "一隻在圖書館看書的貓，水彩風格" --out outputs --count 2

流程：
1. 向 GPU 仲裁器拿租約（LLM 卸載、排隊等）＋全主機大任務檔案鎖。仲裁器沒開時退回舊規則：
   Ollama 有載入模型就不做。
2. 分兩段載入，權重直接從 safetensors 放到 GPU（主機 RAM 只剩幾 GB，不能整包先讀進記憶體）：
   a. 只載 text encoder（Qwen3-4B，約 7.7 GB）把提示詞編成向量，然後卸掉；
   b. 載 transformer（6B，約 12.3 GB）＋ VAE 出圖，一張一段，段與段之間由 gpu_lease 續約。
3. 做完卸載、清 CUDA 快取、歸還租約，LLM 立刻恢復。

資安：只從本機快取載入（HF_HUB_OFFLINE=1），關掉 Hub kernel（USE_HUB_KERNELS=NO），不開 trust_remote_code，
      repo 只有 safetensors 與 json。
離開碼：0 成功；75 顯卡等不到（可稍後重試）；其他為錯誤。
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
# transformers 5 預設會從 Hub 下載並執行預編譯 kernel（kernels-community/*）：等於跑遠端程式，一律關掉。
os.environ["USE_HUB_KERNELS"] = "NO"
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

ROOT = Path(__file__).resolve()
sys.path.insert(0, str(ROOT.parents[2] / "ComputeQueue"))
from gpu_lease import batch_file_lock, gate_status, gpu_lease  # noqa: E402

REPO = "Tongyi-MAI/Z-Image-Turbo"
REVISION = "f332072aa78be7aecdf3ee76d5c247082da564a6"
NEED_MIB = int(os.environ.get("IMAGEGEN_NEED_MIB", "14500"))   # 實測峰值 14409 MiB（1024×1024，2026-12-15）
EXIT_BUSY = 75


def model_dir() -> str:
    """固定 commit 的本機快照。只下載了權重與設定（沒抓展示圖），所以不用 snapshot_download 的完整性檢查。"""
    from huggingface_hub.constants import HF_HUB_CACHE
    path = Path(HF_HUB_CACHE) / f"models--{REPO.replace('/', '--')}" / "snapshots" / REVISION
    if not (path / "model_index.json").is_file():
        raise SystemExit(f"找不到模型快照 {path}；先照 README 下載")
    return str(path)


def encode(path: str, prompts: list[str]):
    import torch
    from diffusers import ZImagePipeline
    from transformers import AutoModel

    te = AutoModel.from_pretrained(path, subfolder="text_encoder", torch_dtype=torch.bfloat16, device_map="cuda")
    pipe = ZImagePipeline.from_pretrained(path, transformer=None, vae=None, text_encoder=te,
                                          torch_dtype=torch.bfloat16)
    with torch.inference_mode():
        embeds = [pipe.encode_prompt(p, device="cuda", do_classifier_free_guidance=False)[0] for p in prompts]
    del pipe, te
    gc.collect()
    torch.cuda.empty_cache()
    return embeds


def render(path: str, embeds, args, out_dir: Path) -> list[dict]:
    import torch
    from diffusers import AutoencoderKL, ZImagePipeline, ZImageTransformer2DModel

    transformer = ZImageTransformer2DModel.from_pretrained(path, subfolder="transformer",
                                                           torch_dtype=torch.bfloat16, device_map="cuda")
    vae = AutoencoderKL.from_pretrained(path, subfolder="vae", torch_dtype=torch.bfloat16).to("cuda")
    pipe = ZImagePipeline.from_pretrained(path, transformer=transformer, vae=vae, text_encoder=None,
                                          torch_dtype=torch.bfloat16)
    results = []
    try:
        for index, embed in enumerate(embeds):
            for n in range(args.count):
                seed = args.seed + n if args.seed is not None else int(time.time() * 1000) % 2**31
                started = time.monotonic()
                with torch.inference_mode():
                    image = pipe(prompt_embeds=embed, height=args.height, width=args.width,
                                 num_inference_steps=args.steps, guidance_scale=0.0,
                                 generator=torch.Generator("cuda").manual_seed(seed)).images[0]
                name = out_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{index + 1}-{seed}.png"
                image.save(name)
                results.append({"file": str(name), "seed": seed, "seconds": round(time.monotonic() - started, 1)})
                print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    finally:
        del pipe, transformer, vae
        gc.collect()
        torch.cuda.empty_cache()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="地端生圖（Z-Image-Turbo）")
    parser.add_argument("prompt", nargs="+", help="提示詞（可多個）")
    parser.add_argument("--out", type=Path, default=ROOT.parent / "outputs")
    parser.add_argument("--width", type=int, default=1024)
    parser.add_argument("--height", type=int, default=1024)
    parser.add_argument("--steps", type=int, default=9)     # 官方建議 9 步（實際 8 次 DiT 前向）
    parser.add_argument("--count", type=int, default=1, help="每個提示詞幾張")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--wait", type=float, default=600, help="最多等顯卡幾秒")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    import torch
    path = model_dir()
    with batch_file_lock() as got_lock:
        if not got_lock:
            print("另一個大任務正在用顯卡（gpu-batch.lock），稍後再試", file=sys.stderr)
            return EXIT_BUSY
        with gpu_lease("生圖", NEED_MIB, args.wait) as lease:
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
            embeds = encode(path, args.prompt)
            peak_encode = torch.cuda.max_memory_allocated() >> 20
            torch.cuda.reset_peak_memory_stats()
            results = render(path, embeds, args, args.out)
            peak_render = torch.cuda.max_memory_allocated() >> 20
            print(json.dumps({"images": len(results), "total_s": round(time.monotonic() - started, 1),
                              "peak_encode_mib": peak_encode, "peak_render_mib": peak_render}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
