"""SDXL 寫實人像引擎（RealVisXL V5.0 ＋ skin texture LoRA）。介面與 engine.py 相同，server.py 用名稱挑選。

模型（固定 commit，只收 safetensors，Hugging Face 快取內）：
  底模  SG161222/RealVisXL_V5.0 @ ac93e0dda1f6d448cae19bbfab8c5e720a5e48bc（SDXL 架構，openrail++）
  LoRA  MarkBW/detailed-skin-xl @ 3607d12a452704be904d43d6d751f3848d2f5f7a（SDXL LoRA，皮膚細節）
兩者同為 SDXL（UNet 2.6B）。這條管線只有 StableDiffusionXLPipeline，本來就沒有 NSFW Safety Checker 元件，
我們也不另外加過濾器；內容管理由 Portal 的校內網路與 API 金鑰負責。

資安：HF_HUB_OFFLINE=1、不開 trust_remote_code、use_safetensors=True（不讀 pickle）、載入前檢查快照內沒有
      .bin/.pt/.ckpt/.pkl/.py 檔、提示詞只當字串、LoRA 權重固定不開放使用者指定。
"""
from __future__ import annotations

import gc
import os
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["USE_HUB_KERNELS"] = "NO"
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

BASE_REPO = "SG161222/RealVisXL_V5.0"
BASE_REV = "ac93e0dda1f6d448cae19bbfab8c5e720a5e48bc"
LORA_REPO = "MarkBW/detailed-skin-xl"
LORA_REV = "3607d12a452704be904d43d6d751f3848d2f5f7a"
LORA_FILE = "skin texture style v4.safetensors"
LORA_SCALE = 0.7
LORA_TRIGGER = "skin texture style, detailed skin pore, realistic skin"

NEED_MIB = int(os.environ.get("IMAGEGEN_SDXL_NEED_MIB", "12000"))  # 實測峰值 11569 MiB（896×1152，2026-12-17）
STEPS = 30
GUIDANCE = 5.0                                                      # RealVisXL V5 建議 CFG 3–7、25–40 步
PROMPT_PREFIX = "RAW photo, "
DEFAULT_NEGATIVE = ("(worst quality, low quality, normal quality, lowres:1.3), blurry, jpeg artifacts, watermark, "
                    "signature, text, deformed, bad anatomy, bad hands, extra fingers, cartoon, 3d render, painting")
BAD_SUFFIX = {".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".py"}


def _snapshot(repo: str, rev: str) -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE
    path = Path(HF_HUB_CACHE) / f"models--{repo.replace('/', '--')}" / "snapshots" / rev
    if not path.is_dir():
        raise SystemExit(f"找不到模型快照 {path}；先下載")
    bad = [p.name for p in path.rglob("*") if p.suffix.lower() in BAD_SUFFIX]
    if bad:
        raise SystemExit(f"快照含不允許的檔案類型（pickle 或程式碼）：{bad}")
    return path


def model_dir() -> str:
    _snapshot(LORA_REPO, LORA_REV)
    return str(_snapshot(BASE_REPO, BASE_REV))


def free_cuda() -> None:
    import torch
    gc.collect()
    torch.cuda.empty_cache()


def encode(prompts: list[str]):
    """SDXL 兩個 text encoder 很小（1.6 GB），跟 UNet 一起載；這裡只整理提示詞。"""
    return [PROMPT_PREFIX + p + ", " + LORA_TRIGGER for p in prompts]


class Renderer:
    def __enter__(self):
        import torch
        from diffusers import DPMSolverMultistepScheduler, StableDiffusionXLPipeline

        base = model_dir()
        lora = _snapshot(LORA_REPO, LORA_REV)
        self.pipe = StableDiffusionXLPipeline.from_pretrained(
            base, torch_dtype=torch.float16, variant="fp16", use_safetensors=True,
            trust_remote_code=False, local_files_only=True).to("cuda")
        self.pipe.scheduler = DPMSolverMultistepScheduler.from_config(
            self.pipe.scheduler.config, use_karras_sigmas=True, algorithm_type="sde-dpmsolver++")
        self.pipe.load_lora_weights(str(lora), weight_name=LORA_FILE, adapter_name="skin")
        self.pipe.set_adapters(["skin"], adapter_weights=[LORA_SCALE])
        self.pipe.set_progress_bar_config(disable=True)
        return self

    def render(self, prompt: str, width: int, height: int, seed: int | None):
        import torch

        seed = seed if seed is not None else int(time.time() * 1000) % 2**31
        started = time.monotonic()
        with torch.inference_mode():
            image = self.pipe(prompt=prompt, negative_prompt=DEFAULT_NEGATIVE, width=width, height=height,
                              num_inference_steps=STEPS, guidance_scale=GUIDANCE,
                              generator=torch.Generator("cuda").manual_seed(seed)).images[0]
        return image, seed, round(time.monotonic() - started, 1)

    def __exit__(self, *exc):
        del self.pipe
        free_cuda()
        return False
