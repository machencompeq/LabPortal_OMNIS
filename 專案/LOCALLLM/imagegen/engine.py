"""生圖引擎（指令列 generate.py 與網頁服務 server.py 共用）。

Z-Image-Turbo（Tongyi-MAI，Apache-2.0，固定 commit）。分兩段載入，權重直接從 safetensors 放到 GPU
（主機 RAM 只剩幾 GB，不能整包先讀進記憶體）：
  a. 只載 text encoder（Qwen3-4B，約 7.7 GB）把提示詞編成向量，然後卸掉；
  b. 載 transformer（6B，約 12.3 GB）＋ VAE 出圖。
呼叫端要先拿到 GPU 租約（見 ComputeQueue/gpu_lease.py）。

資安：只從本機快取載入（HF_HUB_OFFLINE=1），關掉 Hub kernel（USE_HUB_KERNELS=NO），不開 trust_remote_code，
      repo 只有 safetensors 與 json。
"""
from __future__ import annotations

import gc
import os
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
# transformers 5 預設會從 Hub 下載並執行預編譯 kernel（kernels-community/*）：等於跑遠端程式，一律關掉。
os.environ["USE_HUB_KERNELS"] = "NO"
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

REPO = "Tongyi-MAI/Z-Image-Turbo"
REVISION = "f332072aa78be7aecdf3ee76d5c247082da564a6"
NEED_MIB = int(os.environ.get("IMAGEGEN_NEED_MIB", "14500"))   # 實測峰值 14409 MiB（1024×1024，2026-12-15）
STEPS = 9                                                       # 官方建議 9 步（實際 8 次 DiT 前向）


def model_dir() -> str:
    """固定 commit 的本機快照。只下載了權重與設定（沒抓展示圖），所以不用 snapshot_download 的完整性檢查。"""
    from huggingface_hub.constants import HF_HUB_CACHE
    path = Path(HF_HUB_CACHE) / f"models--{REPO.replace('/', '--')}" / "snapshots" / REVISION
    if not (path / "model_index.json").is_file():
        raise SystemExit(f"找不到模型快照 {path}；先照 README 下載")
    return str(path)


def free_cuda() -> None:
    import torch
    gc.collect()
    torch.cuda.empty_cache()


def encode(prompts: list[str]):
    """提示詞 → 向量（每個提示詞一個）。"""
    import torch
    from diffusers import ZImagePipeline
    from transformers import AutoModel

    path = model_dir()
    te = AutoModel.from_pretrained(path, subfolder="text_encoder", torch_dtype=torch.bfloat16, device_map="cuda")
    pipe = ZImagePipeline.from_pretrained(path, transformer=None, vae=None, text_encoder=te,
                                          torch_dtype=torch.bfloat16)
    try:
        with torch.inference_mode():
            return [pipe.encode_prompt(p, device="cuda", do_classifier_free_guidance=False)[0] for p in prompts]
    finally:
        del pipe, te
        free_cuda()


class Renderer:
    """載入 transformer ＋ VAE；用 with 包起來，離開時卸載。"""

    def __enter__(self):
        import torch
        from diffusers import AutoencoderKL, ZImagePipeline, ZImageTransformer2DModel

        path = model_dir()
        self.transformer = ZImageTransformer2DModel.from_pretrained(path, subfolder="transformer",
                                                                    torch_dtype=torch.bfloat16, device_map="cuda")
        self.vae = AutoencoderKL.from_pretrained(path, subfolder="vae", torch_dtype=torch.bfloat16).to("cuda")
        self.pipe = ZImagePipeline.from_pretrained(path, transformer=self.transformer, vae=self.vae,
                                                   text_encoder=None, torch_dtype=torch.bfloat16)
        return self

    def render(self, embed, width: int, height: int, seed: int | None):
        """回傳 (PIL 圖, 實際用的 seed, 秒數)。"""
        import torch

        seed = seed if seed is not None else int(time.time() * 1000) % 2**31
        started = time.monotonic()
        with torch.inference_mode():
            image = self.pipe(prompt_embeds=embed, height=height, width=width, num_inference_steps=STEPS,
                              guidance_scale=0.0, generator=torch.Generator("cuda").manual_seed(seed)).images[0]
        return image, seed, round(time.monotonic() - started, 1)

    def __exit__(self, *exc):
        del self.pipe, self.transformer, self.vae
        free_cuda()
        return False
