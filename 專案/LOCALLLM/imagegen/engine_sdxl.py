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
import re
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

NEED_MIB = int(os.environ.get("IMAGEGEN_SDXL_NEED_MIB", "12000"))  # 實測峰值：文字生圖 11569、圖生圖 11150 MiB（896×1152，VAE 分塊，2026-12-17）；超過就 OOM
STEPS = 30
GUIDANCE = 5.0                                                      # RealVisXL V5 建議 CFG 3–7、25–40 步
PROMPT_PREFIX = "RAW photo, "                                       # 只加在寫實人像
BASE_NEGATIVE = ("(worst quality, low quality, normal quality, lowres:1.3), blurry, jpeg artifacts, watermark, "
                 "signature, text, deformed, bad anatomy, bad hands, extra fingers")
PHOTO_NEGATIVE = BASE_NEGATIVE + ", cartoon, 3d render, painting"    # 使用者沒指定畫風時才擋非照片風格
CLIP_TOKENS = 77
# 使用者要的是插畫、繪畫等非照片風格：不加 RAW photo、不掛皮膚 LoRA、負向提示詞不擋這些風格
STYLE = re.compile(r"\b(painting|painted|oil|watercolou?r|illustration|illustrated|drawing|sketch|anime|manga|cartoon|"
                   r"comic|3d|render|pixel|vector|ink|pencil|digital art|concept art|chibi|ukiyo|impressionis\w*|"
                   r"poster|logo|icon)\b", re.I)
SUPPORTS_EDIT = True                                                # 圖生圖（img2img）：與文字生圖共用同一份權重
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


def prepare(prompt: str) -> tuple[str, str]:
    """拿顯卡前呼叫：中文翻英文（地端 LLM），再修到 CLIP 讀得完的長度。回傳 (實際用的英文提示詞, 註記)。"""
    import prompting
    english, note = prompting.translate(prompt)
    fitted, dropped = fit(english)
    if dropped:
        note = (note + "；" if note else "") + f"提示詞超過模型能讀的長度（{CLIP_TOKENS} token），已省略最後幾項：{dropped}"
    return fitted, note


def fit(english: str) -> tuple[str, str]:
    """從最後一個逗號片語開始拿掉，直到連同前綴、LoRA 觸發詞都放得進 77 token。回傳 (結果, 被拿掉的部分)。"""
    parts = [p.strip() for p in english.split(",") if p.strip()]
    kept = list(parts)
    while len(kept) > 1 and count_tokens(build(", ".join(kept))["prompt"]) > CLIP_TOKENS:
        kept.pop()
    if count_tokens(build(", ".join(kept))["prompt"]) > CLIP_TOKENS:      # 只剩一段還是太長：原樣交給模型（會被截斷）
        return english, ""
    return ", ".join(kept), ", ".join(parts[len(kept):])


def build(english: str) -> dict:
    """依內容決定前綴、LoRA 與負向提示詞：寫實人像才加 RAW photo 與皮膚細節 LoRA。"""
    import prompting
    styled = bool(STYLE.search(english))
    person = prompting.is_person(english) and not styled
    return {"prompt": f"{PROMPT_PREFIX}{english}, {LORA_TRIGGER}" if person else english,
            "lora": LORA_SCALE if person else 0.0,
            "negative": BASE_NEGATIVE if styled else PHOTO_NEGATIVE}


_tok = None


def count_tokens(text: str) -> int:
    """CLIP token 數（含開頭結尾兩個特殊 token）；讀本機快照的 tokenizer，不連網。"""
    global _tok
    if _tok is None:
        from transformers import CLIPTokenizer
        _tok = CLIPTokenizer.from_pretrained(str(Path(model_dir()) / "tokenizer"), local_files_only=True)
    return len(_tok(text, truncation=False)["input_ids"])


def encode(prompts: list[str]):
    """SDXL 兩個 text encoder 很小（1.6 GB），跟 UNet 一起載；這裡只整理提示詞（已是 prepare 後的英文）。"""
    return [build(p) for p in prompts]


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
        # VAE 分塊編碼／解碼：圖生圖的 VAE encode 疊在 UNet 上會超過 16 GB，Windows 會默默改用共享記憶體、慢到卡死顯卡
        self.pipe.vae.enable_tiling()
        # 硬上限：超過申報量就直接 OOM 報錯，不讓驅動溢出到系統記憶體拖住 LLM
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(1.0, NEED_MIB * 2**20 / total))
        self._img2img = None
        return self

    def _edit_pipe(self):
        """圖生圖管線：直接拿同一組元件（UNet、文字編碼器、VAE、LoRA、排程器）組起來，不多佔顯存。
        不用 from_pipe：diffusers 0.43 的 from_pipe 會把共用模組轉成 float32，顯存翻倍。"""
        if self._img2img is None:
            from diffusers import StableDiffusionXLImg2ImgPipeline
            self._img2img = StableDiffusionXLImg2ImgPipeline(**self.pipe.components)
            self._img2img.set_progress_bar_config(disable=True)
        return self._img2img

    def render(self, spec: dict, width: int, height: int, seed: int | None, init_image=None, strength=None):
        """init_image（PIL RGB，已裁成 width×height）有給就是圖生圖；strength 0–1 是重繪幅度。"""
        import torch

        seed = seed if seed is not None else int(time.time() * 1000) % 2**31
        gen = torch.Generator("cuda").manual_seed(seed)
        self.pipe.set_adapters(["skin"], adapter_weights=[spec["lora"]])
        prompt, negative = spec["prompt"], spec["negative"]
        started = time.monotonic()
        with torch.inference_mode():
            if init_image is None:
                image = self.pipe(prompt=prompt, negative_prompt=negative, width=width, height=height,
                                  num_inference_steps=STEPS, guidance_scale=GUIDANCE, generator=gen).images[0]
            else:
                image = self._edit_pipe()(prompt=prompt, negative_prompt=negative, image=init_image,
                                          strength=strength, num_inference_steps=STEPS, guidance_scale=GUIDANCE,
                                          generator=gen).images[0]
        return image, seed, round(time.monotonic() - started, 1)

    def __exit__(self, *exc):
        import torch

        del self.pipe, self._img2img
        free_cuda()
        torch.cuda.set_per_process_memory_fraction(1.0)   # 同一個服務行程之後還要跑 Z-Image（申報 14500 MiB）
        return False
