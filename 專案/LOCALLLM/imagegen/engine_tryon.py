"""局部重繪引擎：換衣服（mode=tryon）與依文字指定區域重畫（mode=inpaint）。介面與 engine_sdxl.py 相同，server.py 用名稱挑選。

模型（固定 commit，只收 safetensors，Hugging Face 快取內；2026-12-17 負責人核准）：
  分割  mattmdjaga/segformer_b2_clothes @ 584abc1e1d260e23c0fc627c5217a09b2b461046
        只有 model.safetensors（109 MB）與設定檔。授權欄 other，第三方模型，列為例外。CPU 跑，不占顯存。
  重繪  OzzyGT/RealVisXL_V4.0_inpainting @ d96a5d31bda33a1295cac59cae975b5ac4875339
        第三方（diffusers 團隊成員），fp16 safetensors 約 6.9 GB。RealVisXL 作者沒出 V5 的 inpaint 版本，所以是 V4。

依文字指定區域（mode=inpaint，2026-12-17 負責人核准）：
  找位置  IDEA-Research/grounding-dino-tiny @ a2bb814dd30d776dcf7e30523b00659f4f141c71（Apache-2.0，model.safetensors 689 MB）
  切遮罩  facebook/sam2.1-hiera-tiny @ de431c4043854a71d8101e17995dfe596bf101a5（Apache-2.0，model.safetensors 156 MB）
  兩者都在 CPU 跑；英文描述 → 框 → 遮罩，之後和換衣服共用同一條 RealVisXL V4 inpaint。

換衣服流程：上傳的人像 → 分割出要換的部位（上衣、下身、洋裝）→ 遮罩稍微外擴 → 只重繪遮罩內。臉、頭髮、手、背景原樣保留。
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
DINO_REPO = "IDEA-Research/grounding-dino-tiny"
DINO_REV = "a2bb814dd30d776dcf7e30523b00659f4f141c71"
SAM_REPO = "facebook/sam2.1-hiera-tiny"
SAM_REV = "de431c4043854a71d8101e17995dfe596bf101a5"
DINO_BOX_THRESHOLD, DINO_TEXT_THRESHOLD, MAX_BOXES = 0.4, 0.3, 6   # 找不到的東西 DINO 也會給低分大框（實測 0.46–0.54，真的有的 0.78 以上）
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
SUPPORTS_INPAINT = True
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


_dino = _sam = None


def make_mask_text(image, target: str):
    """依英文描述找出區域：Grounding DINO 出框、SAM 2.1 切遮罩（都在 CPU）。回傳 PIL 'L' 遮罩（白＝要重畫），找不到回 None。"""
    import numpy as np
    import torch
    from PIL import Image, ImageFilter
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor, Sam2Model, Sam2Processor

    global _dino, _sam
    if _dino is None:
        path = str(_snapshot(DINO_REPO, DINO_REV))
        _dino = (AutoProcessor.from_pretrained(path, local_files_only=True),
                 AutoModelForZeroShotObjectDetection.from_pretrained(path, local_files_only=True, use_safetensors=True).eval())
    if _sam is None:
        path = str(_snapshot(SAM_REPO, SAM_REV))
        _sam = (Sam2Processor.from_pretrained(path, local_files_only=True),
                Sam2Model.from_pretrained(path, local_files_only=True, use_safetensors=True).eval())
    text = target.strip().lower().rstrip(".") + "."          # Grounding DINO 要小寫英文、句點結尾
    dproc, dmodel = _dino
    with torch.inference_mode():
        inputs = dproc(images=image, text=text, return_tensors="pt")
        out = dmodel(**inputs)
        found = dproc.post_process_grounded_object_detection(
            out, inputs.input_ids, threshold=DINO_BOX_THRESHOLD, text_threshold=DINO_TEXT_THRESHOLD,
            target_sizes=[image.size[::-1]])[0]
    order = found["scores"].argsort(descending=True)[:MAX_BOXES]
    boxes = [[round(float(v), 1) for v in found["boxes"][i]] for i in order]
    if not boxes:
        return None
    sproc, smodel = _sam
    with torch.inference_mode():
        sin = sproc(images=image, input_boxes=[boxes], return_tensors="pt")
        sout = smodel(**sin, multimask_output=False)
        masks = sproc.post_process_masks(sout.pred_masks, sin["original_sizes"])[0]      # (框數, 1, H, W) 布林
    hit = masks.reshape(-1, *masks.shape[-2:]).any(dim=0).numpy()
    if hit.sum() < 0.002 * hit.size:                          # 不到整張圖 0.2%：多半是雜訊
        return None
    mask = Image.fromarray((hit * 255).astype("uint8"), "L")
    return mask.filter(ImageFilter.MaxFilter(MASK_GROW_PX * 2 + 1)).filter(ImageFilter.GaussianBlur(2))


def encode_plain(prompts: list[str]):
    """一般局部重繪（不是穿衣服）：提示詞就是要畫在遮罩裡的東西。"""
    return [{"prompt": f"{p}, photorealistic, natural lighting, high quality", "negative": NEGATIVE} for p in prompts]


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
