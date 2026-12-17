"""換衣服引擎：衣服分割（CPU）＋ SDXL 局部重繪（GPU）。介面與 engine_sdxl.py 相同，server.py 用名稱挑選。

模型（固定 commit，只收 safetensors，Hugging Face 快取內；2026-12-17 負責人核准）：
  分割  mattmdjaga/segformer_b2_clothes @ 584abc1e1d260e23c0fc627c5217a09b2b461046
        只有 model.safetensors（109 MB）與設定檔。授權欄 other，第三方模型，列為例外。CPU 跑，不占顯存。
  重繪  OzzyGT/RealVisXL_V4.0_inpainting @ d96a5d31bda33a1295cac59cae975b5ac4875339
        第三方（diffusers 團隊成員），fp16 safetensors 約 6.9 GB。RealVisXL 作者沒出 V5 的 inpaint 版本，所以是 V4。

流程：上傳的人像 → 分割出要換的部位（上衣、下身、洋裝）→ 遮罩稍微外擴 → 只重繪遮罩內。臉、頭髮、手、背景原樣保留。
資安：HF_HUB_OFFLINE=1、不開 trust_remote_code、use_safetensors=True、載入前檢查快照內沒有 .bin/.pt/.ckpt/.pkl/.py。
"""
from __future__ import annotations

import gc
import os
import re
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["USE_HUB_KERNELS"] = "NO"
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

SEG_REPO = "mattmdjaga/segformer_b2_clothes"
SEG_REV = "584abc1e1d260e23c0fc627c5217a09b2b461046"
INPAINT_REPO = "OzzyGT/RealVisXL_V4.0_inpainting"
INPAINT_REV = "d96a5d31bda33a1295cac59cae975b5ac4875339"

NEED_MIB = int(os.environ.get("IMAGEGEN_TRYON_NEED_MIB", "9000"))    # 實測峰值：保留 7882 MiB（896×1152，VAE 分塊，2026-12-17），留約 1 GiB 餘裕
STEPS = 30
GUIDANCE = 6.0
STRENGTH = 0.99                                                     # 遮罩內幾乎全部重畫
MASK_GROW_PX = 12                                                   # 遮罩外擴，蓋住舊衣服邊緣
PROMPT_PREFIX = "RAW photo, wearing "
NEGATIVE = ("(worst quality, low quality, lowres:1.3), blurry, jpeg artifacts, watermark, text, deformed, "
            "bad anatomy, bad hands, extra fingers, cartoon, 3d render, painting")
SUPPORTS_EDIT = False
SUPPORTS_TRYON = True
BAD_SUFFIX = {".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".py"}

# segformer_b2_clothes 的標籤編號
# outer＝外套／大衣：連手臂一起重畫，才長得出袖子
LABELS = {"upper": (4,), "outer": (4, 14, 15), "lower": (5, 6), "dress": (4, 5, 6, 7)}
PARTS = tuple(LABELS)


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
    _snapshot(SEG_REPO, SEG_REV)
    return str(_snapshot(INPAINT_REPO, INPAINT_REV))


def free_cuda() -> None:
    import torch
    gc.collect()
    torch.cuda.empty_cache()


_seg = None


def make_mask(image, part: str):
    """CPU 上分割，回傳 PIL 'L' 遮罩（白＝要重畫）。找不到該部位回 None。"""
    import numpy as np
    import torch
    from PIL import Image, ImageFilter
    from transformers import AutoImageProcessor, SegformerForSemanticSegmentation

    global _seg
    if part not in LABELS:
        raise ValueError(f"part 只能是 {', '.join(PARTS)}")
    if _seg is None:
        path = str(_snapshot(SEG_REPO, SEG_REV))
        _seg = (AutoImageProcessor.from_pretrained(path, local_files_only=True),
                SegformerForSemanticSegmentation.from_pretrained(path, local_files_only=True, use_safetensors=True).eval())
    proc, model = _seg
    with torch.inference_mode():
        logits = model(**proc(images=image, return_tensors="pt")).logits
        up = torch.nn.functional.interpolate(logits, size=image.size[::-1], mode="bilinear", align_corners=False)
        labels = up.argmax(dim=1)[0].numpy()
    hit = np.isin(labels, LABELS[part])
    if hit.sum() < 0.01 * hit.size:          # 不到整張圖 1%：多半沒抓到衣服
        return None
    mask = Image.fromarray((hit * 255).astype("uint8"), "L")
    size = MASK_GROW_PX * 2 + 1
    return mask.filter(ImageFilter.MaxFilter(size)).filter(ImageFilter.GaussianBlur(2))


def prepare(prompt: str) -> tuple[str, str]:
    """拿顯卡前呼叫：中文翻英文（地端 LLM）。回傳 (實際用的英文提示詞, 註記)。"""
    import prompting
    english, note = prompting.translate(prompt)
    return english, note


OUTER_RE = re.compile(r"\b(coat|jacket|blazer|cardigan|hoodie|parka|trench)\b", re.I)
OUTER_SUFFIX = ", buttoned up, closed front, fully covering the torso, solid color"      # 不加的話模型常畫成敞開的外套＋白內搭
OUTER_NEGATIVE = ", open jacket, undershirt, white shirt, two-tone, contrast panel"


def encode(prompts: list[str]):
    out = []
    for p in prompts:
        outer = bool(OUTER_RE.search(p))
        out.append({"prompt": f"{PROMPT_PREFIX}{p}{OUTER_SUFFIX if outer else ''}",
                    "negative": NEGATIVE + (OUTER_NEGATIVE if outer else "")})
    return out


class Renderer:
    def __enter__(self):
        import torch
        from diffusers import DPMSolverMultistepScheduler, StableDiffusionXLInpaintPipeline

        self.pipe = StableDiffusionXLInpaintPipeline.from_pretrained(
            model_dir(), torch_dtype=torch.float16, variant="fp16", use_safetensors=True,
            trust_remote_code=False, local_files_only=True).to("cuda")
        self.pipe.scheduler = DPMSolverMultistepScheduler.from_config(
            self.pipe.scheduler.config, use_karras_sigmas=True, algorithm_type="sde-dpmsolver++")
        self.pipe.set_progress_bar_config(disable=True)
        self.pipe.vae.enable_tiling()
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(1.0, NEED_MIB * 2**20 / total))
        return self

    def render(self, spec: dict, width: int, height: int, seed: int | None, init_image=None, mask=None, **_):
        import torch

        seed = seed if seed is not None else int(time.time() * 1000) % 2**31
        gen = torch.Generator("cuda").manual_seed(seed)
        started = time.monotonic()
        with torch.inference_mode():
            image = self.pipe(prompt=spec["prompt"], negative_prompt=spec["negative"], image=init_image,
                              mask_image=mask, width=width, height=height, strength=STRENGTH,
                              num_inference_steps=STEPS, guidance_scale=GUIDANCE, generator=gen).images[0]
        return image, seed, round(time.monotonic() - started, 1)

    def __exit__(self, *exc):
        import torch

        del self.pipe
        free_cuda()
        torch.cuda.set_per_process_memory_fraction(1.0)
        return False
