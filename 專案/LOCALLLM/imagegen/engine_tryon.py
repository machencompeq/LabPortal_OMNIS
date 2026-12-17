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

輪廓控制（control=canny，2026-12-17 負責人核准）：
  xinsir/controlnet-union-sdxl-1.0 @ 801a4a3fa3d4c936f4feea95b98607bc6726f80c（第三方個人作者，Apache-2.0，只收 promax 的 2.5 GB safetensors）
  diffusers 的 Union inpaint 管線只吃 4 通道 UNet，所以開輪廓時改用 RealVisXL V5 底模（engine_sdxl 已有）＋ControlNet，
  同時餵 canny 邊緣圖與「遮罩內塗黑」的 repaint 圖；沒開輪廓仍是 V4 inpaint。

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
CN_REPO = "xinsir/controlnet-union-sdxl-1.0"                # ControlNet Union SDXL promax（2026-12-17 負責人核准）
CN_REV = "801a4a3fa3d4c936f4feea95b98607bc6726f80c"         # 第三方個人作者，Apache-2.0；只收 promax 的 safetensors（2.5 GB）
CN_CONFIG, CN_WEIGHTS = "config_promax.json", "diffusion_pytorch_model_promax.safetensors"
CN_MODE = {"canny": 3, "repaint": 7}                        # Union 的控制類型編號：canny／lineart／mlsd 是 3，inpaint／outpaint 是 7
CONTROLS = ("off", "canny")
CONTROL_SCALE_RANGE = (0.2, 1.0)
INPAINT_REPO = "OzzyGT/RealVisXL_V4.0_inpainting"
INPAINT_REV = "d96a5d31bda33a1295cac59cae975b5ac4875339"

NEED_MIB = int(os.environ.get("IMAGEGEN_TRYON_NEED_MIB", "14000"))   # 實測（896×1152，VAE 分塊，2026-12-17）：沒開輪廓 7964 MiB；開輪廓（V5＋ControlNet）峰值 13776 MiB，取 14000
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


def _control_files() -> tuple[Path, Path]:
    snap = _snapshot(CN_REPO, CN_REV)
    return snap / CN_CONFIG, snap / CN_WEIGHTS


def model_dir() -> str:
    import engine_sdxl

    _snapshot(SEG_REPO, SEG_REV)
    _control_files()
    engine_sdxl._snapshot(engine_sdxl.BASE_REPO, engine_sdxl.BASE_REV)
    return str(_snapshot(INPAINT_REPO, INPAINT_REV))


def edge_image(image):
    """原圖的邊緣圖（黑底白線，給 ControlNet canny 用）。沒有 OpenCV，用 Sobel＋門檻自己做。"""
    import numpy as np
    from PIL import Image, ImageFilter

    gray = np.asarray(image.convert("L").filter(ImageFilter.GaussianBlur(1.2)), dtype="float32")
    gx = np.zeros_like(gray); gy = np.zeros_like(gray)
    gx[:, 1:-1] = gray[:, 2:] - gray[:, :-2]
    gy[1:-1, :] = gray[2:, :] - gray[:-2, :]
    mag = np.hypot(gx, gy)
    edges = mag > max(8.0, float(np.percentile(mag, 90)))   # 取最強的 10% 當輪廓
    return Image.fromarray((edges * 255).astype("uint8"), "L").filter(ImageFilter.MaxFilter(3)).convert("RGB")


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
    """同一時間只有一條管線在顯卡上：沒開輪廓控制用 V4 inpaint（9 通道 UNet）；開了就換成 V5 底模＋ControlNet Union。
    原因：diffusers 的 ControlNet Union inpaint 管線只吃 4 通道 UNet，不能和 V4 inpaint 的 9 通道 UNet 一起用。
    切換要多等幾秒（權重在系統記憶體快取裡，不用重讀硬碟）。"""

    def __enter__(self):
        import torch

        self.pipe = self.cn_pipe = None
        total = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(1.0, NEED_MIB * 2**20 / total))
        self._main()
        return self

    def _scheduler(self, pipe):
        from diffusers import DPMSolverMultistepScheduler

        pipe.scheduler = DPMSolverMultistepScheduler.from_config(
            pipe.scheduler.config, use_karras_sigmas=True, algorithm_type="sde-dpmsolver++")
        pipe.set_progress_bar_config(disable=True)
        pipe.vae.enable_tiling()
        return pipe

    def _main(self):
        import torch
        from diffusers import StableDiffusionXLInpaintPipeline

        if self.pipe is None:
            self._drop_control()
            self.pipe = self._scheduler(StableDiffusionXLInpaintPipeline.from_pretrained(
                model_dir(), torch_dtype=torch.float16, variant="fp16", use_safetensors=True,
                trust_remote_code=False, local_files_only=True).to("cuda"))
        return self.pipe

    def _drop_control(self):
        if self.cn_pipe is not None:
            self.cn_pipe = None
            free_cuda()

    def _control(self):
        """V5 底模（4 通道）＋ ControlNet Union promax 的 inpaint 管線；第一次要用才載。"""
        import json

        import torch
        from diffusers import ControlNetUnionModel, StableDiffusionXLControlNetUnionInpaintPipeline
        from safetensors.torch import load_file

        import engine_sdxl

        if self.cn_pipe is None:
            if self.pipe is not None:
                self.pipe = None
                free_cuda()
            cfg_file, weight_file = _control_files()
            cn = ControlNetUnionModel.from_config(json.loads(cfg_file.read_text(encoding="utf-8")))
            cn.load_state_dict(load_file(str(weight_file)))
            cn = cn.to(device="cuda", dtype=torch.float16).eval()
            base = engine_sdxl._snapshot(engine_sdxl.BASE_REPO, engine_sdxl.BASE_REV)
            self.cn_pipe = self._scheduler(StableDiffusionXLControlNetUnionInpaintPipeline.from_pretrained(
                str(base), controlnet=cn, torch_dtype=torch.float16, variant="fp16", use_safetensors=True,
                trust_remote_code=False, local_files_only=True).to("cuda"))
        return self.cn_pipe

    def render(self, spec: dict, width: int, height: int, seed: int | None, init_image=None, mask=None,
               control=None, control_scale=None, **_):
        """control＝"canny"：原圖邊緣圖（canny，模式 3）加「遮罩內塗黑的原圖」（repaint，模式 7）一起約束；
        control_scale 越大越照原輪廓。"""
        import torch
        from PIL import Image

        seed = seed if seed is not None else int(time.time() * 1000) % 2**31
        gen = torch.Generator("cuda").manual_seed(seed)
        started = time.monotonic()
        extra = {}
        if control in CN_MODE:
            pipe = self._control()
            hole = init_image.copy()
            hole.paste(Image.new("RGB", hole.size, (0, 0, 0)), mask=mask.point(lambda v: 255 if v > 127 else 0))
            scale = float(control_scale or 0.6)
            extra = {"control_image": [edge_image(init_image), hole], "control_mode": [CN_MODE[control], CN_MODE["repaint"]],
                     "controlnet_conditioning_scale": [scale, 0.8]}
        else:
            pipe = self._main()
        with torch.inference_mode():
            image = pipe(prompt=spec["prompt"], negative_prompt=spec["negative"], image=init_image,
                         mask_image=mask, width=width, height=height, strength=STRENGTH,
                         num_inference_steps=STEPS, guidance_scale=GUIDANCE, generator=gen, **extra).images[0]
        return image, seed, round(time.monotonic() - started, 1)

    def __exit__(self, *exc):
        import torch

        self.pipe = self.cn_pipe = None
        free_cuda()
        torch.cuda.set_per_process_memory_fraction(1.0)
        return False
