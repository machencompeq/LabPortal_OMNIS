"""補角度用的模型，只有這個檔會用到 PyTorch。few.py 決定要做什麼，這裡只管「怎麼在 16 GB 的卡上跑」。

三種模型輪流上顯卡，一次只有一種在上面，其他的先放在主記憶體：
  1. 去背（matte_net.py 那三個）
  2. Sapiens2 pointmap：一張人像 → 每個像素在相機前面的哪裡（公尺）。專門看人的模型，臉和手比一般的深度模型細
  3. Qwen-Image-2.1（原版）：照著參考照片和已經知道的部分，把沒看過的角度畫完。畫 40 步，皮膚和髮絲比 8 步的 Turbo 細
繪圖模型原本要 31 GB，兩個大塊都壓成 int8（每一列各自縮放），再分段上顯卡，最高用到約 8 GB。
顯卡上空的地方不夠（別的程式開著），放不下的那幾層就留在主記憶體，算到了才搬上去：慢一點，不會停下來等。
一張要多久看主記憶體：空的有 9 GB 以上，提示詞和參考圖那一段只算一次（Kept），約 2 分鐘；不夠就每一步重算，約 4.5 分鐘（2026-12-26 實測）。
模型都是 safetensors、不帶程式碼、固定版本、執行時不連網路。
"""
from __future__ import annotations

import gc
import glob
import json
import math
import os
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

import matte_net
from few_geo import Skin
from locate import spare_memory_gb

os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", USE_HUB_KERNELS="NO")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

MEAN, STD = np.array([.485, .456, .406], np.float32), np.array([.229, .224, .225], np.float32)
CELL = 16             # 繪圖模型一格是 16×16 個像素：畫面大小要是它的倍數，「釘住」也是一格一格算
OVER = 24             # 解碼時相鄰兩塊重疊幾格，中間慢慢換過去，看不到接縫
ONCE = 1_000_000      # 解碼一次最多幾個像素。再多顯存就要 10 GB 以上
READ, PAINT = 5500, 3500      # 放權重的時候，顯卡上至少留這麼多 MiB 給計算用：讀提示詞（四張參考圖）、畫圖。2026-12-26 量的是 4,500 和 2,900
STEPS = 40            # 原版繪圖模型畫幾步（官方建議）。Turbo 的 8 步寫在它自己的 model_index.json
SPARE = 5             # 主記憶體至少留這麼多 GB 給別的程式
DEVICE = "cuda"       # draw() 和 paint() 在哪裡算。測試時換成 cpu 對答案
AFTER = 240           # 一張畫好以後，去背、量位置、接上去最多要幾秒


class Later(Exception):
    """這次借顯卡的時間不夠再畫一張。畫好的都記下來了，下一次借到再接著畫。"""


def patient(work, clean, say, wait: float = 20):
    """記憶體不夠不要整件停掉：放掉暫存、等一下再試，最多三次。別的程式一時佔走的，過一會就會還。work(第幾次，從 0 開始)。"""
    for n in range(3):
        try:
            return work(n)
        except (RuntimeError, MemoryError) as e:                      # 顯卡和主記憶體不夠，PyTorch 各有各的說法，都有 memory 這個字
            if n == 2 or not (isinstance(e, MemoryError) or "memory" in str(e)):
                raise
            why = (str(e).splitlines() or [""])[0]
        say(f"記憶體不夠（{why}）。放掉暫存，{wait:.0f} 秒後再試一次")
        clean()
        time.sleep(wait)


def _free() -> None:
    import torch
    gc.collect()
    torch.cuda.empty_cache()


def _left() -> float:
    """還能用多少 MiB 顯存：空著的，加上 PyTorch 先佔著、但還沒用到的；不超過借來的那麼多（run.py 用 OMNIS_GPU_MIB 說借了多少，其中 600 是 CUDA 自己要用的）。"""
    import torch
    used = torch.cuda.memory_allocated()
    return min(torch.cuda.mem_get_info()[0] + torch.cuda.memory_reserved() - used, (float(os.environ.get("OMNIS_GPU_MIB") or 1e6) - 600) * 2 ** 20 - used) / 2 ** 20


def _int8():
    """把線性層的權重壓成 int8：每一列除以自己的最大值，算的時候再乘回來。跟原本的差別看不出來，顯存只要四分之一。"""
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    kind = torch.bfloat16

    class Small(nn.Module):
        def __init__(self, bias: bool):
            super().__init__()
            self.bias = nn.Parameter(torch.empty(0), requires_grad=False) if bias else None

        weight = property(lambda self: torch.empty(0, dtype=kind, device=self.w.device))

        def put(self, t):
            w, k = [], []
            for part in t.split(16384):                               # 一次一部分，不然最大的那一層光是轉換就要多 2.5 GB
                part = part.float()
                k.append(part.abs().amax(1, keepdim=True).clamp_min(1e-12) / 127)
                w.append((part / k[-1]).round().to(torch.int8))
            self.register_buffer("w", torch.cat(w))
            self.register_buffer("k", torch.cat(k).to(kind))

        def lift(self, room):
            """搬上顯卡；顯卡上會剩不到 room（MiB）就留在（或搬回）主記憶體。"""
            to = "cuda" if _left() - (0 if self.w.is_cuda else self.w.numel() / 2 ** 20) > room else "cpu"
            self.w, self.k = self.w.to(to), self.k.to(to)
            if self.bias is not None:
                self.bias.data = self.bias.data.cuda()

        def forward(self, x):
            return F.linear(x, self.w.to(x.device).to(kind) * self.k.to(x.device), self.bias)
    return Small


def _up(net, room: float) -> None:
    """整個模型搬上顯卡，放不下的留在主記憶體。"""
    for m in net.modules():
        if hasattr(m, "lift"):
            m.lift(room)
        else:
            m._apply(lambda t: t.cuda(), recurse=False)


def _share(net) -> float:
    """有幾成的權重在顯卡上。"""
    every = [m.w for m in net.modules() if hasattr(m, "lift")]
    return sum(w.numel() for w in every if w.is_cuda) / max(1, sum(w.numel() for w in every))


def _tensors(f: str, want):
    """一個一個讀出 safetensors 檔裡的權重（want(名稱) 說要的才讀）：（名稱, 權重）。

    不用套件的讀法：它在 Windows 上會先佔掉跟整個檔案一樣大的虛擬記憶體（文字編碼器是 17 GB），別的程式開多一點就會說「分頁檔太小」。
    """
    import torch
    kinds = {"BF16": torch.bfloat16, "F16": torch.float16, "F32": torch.float32}
    with open(f, "rb", buffering=0) as h:
        head = json.loads(h.read(int.from_bytes(h.read(8), "little")))
        start = h.tell()
        for name, a in sorted((r for r in head.items() if r[0] != "__metadata__" and want(r[0])), key=lambda r: r[1]["data_offsets"][0]):
            lo, hi = a["data_offsets"]
            buf, got = bytearray(hi - lo), 0
            h.seek(start + lo)
            while got < len(buf):
                n = h.readinto(memoryview(buf)[got:])
                if not n:
                    raise OSError(f"模型檔不完整：{Path(f).name}")
                got += n
            yield name, torch.frombuffer(buf, dtype=kinds[a["dtype"]]).reshape(a["shape"])


def _load(make, files: list[str], small, room: float, stay=(), skip=()):
    """建一個空的模型，權重一個一個從檔案直接放上顯卡，small(名稱) 說要壓的就壓成 int8。主記憶體不用先裝下整個模型。
    room 是顯卡上要留多少 MiB 給計算用，放不下的權重留在主記憶體。stay 是留在主記憶體的查表（一次只查幾個字，不值得佔 1.2 GB 顯存），查完才搬上去。skip 是用不到、不用讀的部分。"""
    import torch
    import torch.nn as nn
    from accelerate import init_empty_weights
    Small = _int8()
    with init_empty_weights(include_buffers=False):
        net = make()
    mods, packed = dict(net.named_modules()), {}
    for name, layer in list(mods.items()):
        if isinstance(layer, nn.Linear) and small(name):
            up, _, leaf = name.rpartition(".")
            packed[name] = mods[name] = Small(layer.bias is not None)
            setattr(mods[up], leaf, packed[name])
    for f in files:
        for key, t in _tensors(f, lambda key: key.rpartition(".")[0] in mods and not key.startswith(tuple(skip))):
            name, _, leaf = key.rpartition(".")
            if name in stay:
                mods[name]._parameters[leaf] = nn.Parameter(t.to(torch.bfloat16), requires_grad=False)
                mods[name].register_forward_pre_hook(lambda m, x: tuple(v.cpu() for v in x))
                mods[name].register_forward_hook(lambda m, x, y: y.cuda())
            elif name in packed and leaf == "weight":
                packed[name].put(t.cuda())
                packed[name].lift(room)
            else:
                mods[name]._parameters[leaf] = nn.Parameter(t.cuda().to(torch.bfloat16), requires_grad=False)
    for m in net.modules():
        for k, b in list(m._buffers.items()):
            if b is not None and b.device.type != "cuda" and not hasattr(m, "lift"):
                m._buffers[k] = b.cuda()
    return net.eval()


class Kept:
    """提示詞和參考圖在某一層的 K、V。它們跟畫到第幾步無關（模型就是這樣訓練的），所以第一步算好留著，後面每一步只算要畫的那張圖，結果一樣。
    顯卡放不下就放主記憶體，輪到這一層才搬上去。"""
    def store(self, *kv):
        self.kv = [t if _left() > PAINT else t.cpu() for t in kv]

    def get(self):
        return [t.to(DEVICE) for t in self.kv]


class Painter:
    """Qwen-Image-2.1（原版 40 步，或 Turbo 8 步，看資料夾裡放的是哪一種）。先 read() 一次讀完所有提示詞（文字編碼器只上顯卡這一次），之後每一輪 paint()。"""

    def __init__(self, folder: Path, say=print):
        import torch
        from diffusers import AutoencoderKLQwenImage21, FlowMatchEulerDiscreteScheduler, QwenImage21Pipeline
        from transformers import Qwen3VLProcessor
        self.dir, self.say, self.net, self.until, self.took = folder, say, None, math.inf, 0.0          # until：顯卡要還的時刻；took：畫一張最久花了幾秒
        self.fixed = json.loads((folder / "model_index.json").read_text(encoding="utf-8")).get("sample_sigmas")
        self.clock = FlowMatchEulerDiscreteScheduler.from_pretrained(folder, subfolder="scheduler", local_files_only=True)
        self.vae = AutoencoderKLQwenImage21.from_pretrained(folder, subfolder="vae", torch_dtype=torch.bfloat16, local_files_only=True, use_safetensors=True).eval()
        self.pipe = QwenImage21Pipeline(self.clock, self.vae, None, Qwen3VLProcessor.from_pretrained(folder / "processor", local_files_only=True), None, self.fixed)

    def _hurry(self) -> None:
        """還來不來得及再畫一張。"""
        if time.monotonic() + 1.2 * self.took + AFTER > self.until:
            raise Later

    @staticmethod
    def size(im: Image.Image, side: int) -> tuple[int, int]:
        """參考圖縮到多大：面積約 side×side，兩邊都是 32 的倍數，長寬比越準越好。壓扁 3%，它畫出來的人就矮 3%（原本的算法就是這樣，一輪接一輪，頭頂少了 7 公分）。"""
        tall, near = im.height / im.width, range(-4, 5)
        a, b = round(side / math.sqrt(tall) / 32), round(side * math.sqrt(tall) / 32)
        every = [(max(1, a + i) * 32, max(1, b + j) * 32) for i in near for j in near]
        return min(every, key=lambda s: abs(math.log(s[1] / s[0] / tall)) + .1 * abs(math.log(s[0] * s[1] / side ** 2)))

    @staticmethod
    def fit(im: Image.Image, w: int, h: int) -> Image.Image:
        """縮成 w×h，不拉長也不壓扁：剩下對不上的一點點，兩邊各切掉一半。"""
        k = min(im.width / w, im.height / h)
        x, y = (im.width - w * k) / 2, (im.height - h * k) / 2
        return im.resize((w, h), Image.LANCZOS, box=(x, y, x + w * k, y + h * k))

    def _encode(self, im: Image.Image, w: int, h: int):
        import torch
        self.vae.cuda()
        with torch.inference_mode():
            x = self.pipe.image_processor.preprocess(self.fit(im.convert("RGBA"), w, h), width=w, height=h).unsqueeze(2)
            return self.pipe._encode_vae_image(x.cuda().to(torch.bfloat16), None).flatten(3).squeeze(2).transpose(1, 2)

    def _texts(self) -> list[str]:
        return sorted(glob.glob(str(self.dir / "text_encoder" / "*.safetensors")))

    def _reader(self, skip=()):
        from transformers import AutoConfig, Qwen3VLForConditionalGeneration
        self.vae.cpu()
        if self.net is not None:                                      # 主記憶體夠就先搬下來，不夠就丟掉，等一下再從檔案讀
            self.net = self.net.cpu() if (spare_memory_gb() or 0) > 14 else None
        _free()
        return _load(lambda: Qwen3VLForConditionalGeneration._from_config(AutoConfig.from_pretrained(self.dir / "text_encoder", local_files_only=True)), self._texts(),
                     lambda n: ".blocks." in n or ".layers." in n or n == "lm_head", READ, stay=("model.language_model.embed_tokens",), skip=skip)

    def tell(self, items: list[tuple[str, Image.Image]], choices: str) -> np.ndarray:
        """看圖回答選擇題：[(題目, 圖)] → 每一題選每個字母的機率（一題一列）。"""
        import torch
        import torch.nn as nn
        began, reader, words, out = time.monotonic(), self._reader(skip=("lm_head.",)), self.pipe.processor, []
        letters = [words.tokenizer.convert_tokens_to_ids(c) for c in choices]
        rows = next(t[letters].cuda() for f in self._texts() for _, t in _tensors(f, "lm_head.weight".__eq__))

        class Pick(nn.Module):                                        # 只算這幾個字母的分數。整本字典有十五萬個字，算一次要多佔 1.9 GB 顯存
            def forward(self, x):
                return x @ rows.to(x.dtype).T
        reader.lm_head = Pick()
        with torch.inference_mode():
            for text, im in items:
                k = min(1.0, 768 / max(im.size))
                small = im.convert("RGB").resize((max(32, round(im.width * k)), max(32, round(im.height * k))), Image.LANCZOS)
                talk = words.apply_chat_template([{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": text}]}], add_generation_prompt=True, tokenize=False)
                x = words(text=[talk], images=[small], return_tensors="pt").to("cuda")
                out.append(reader(**x, logits_to_keep=1).logits[0, -1].float().softmax(0).cpu().numpy())
        del reader
        _free()
        self.say(f"看完 {len(items)} 張照片（{time.monotonic() - began:.0f} 秒）")
        return np.stack(out)

    def read(self, items: list[tuple[str, list[Image.Image], int]]) -> list[dict]:
        """[(提示詞, 參考圖, 參考圖多大)] → 每一件的特徵，交給 paint()。"""
        return patient(lambda n: self._read(items), _free, self.say)

    def _read(self, items: list[tuple[str, list[Image.Image], int]]) -> list[dict]:
        import torch
        import torch.nn as nn
        self._hurry()
        began = time.monotonic()
        done, known = [], {}
        for _, ims, side in items:                                    # 同一張參考圖只編碼一次
            for im in ims:
                if (id(im), side) not in known:
                    known[id(im), side] = self._encode(im, *self.size(im, side))

        class First(nn.Module):                                       # 只要特徵，不要它接著寫字
            def forward(self, x):
                return x[..., :1]
        reader = self._reader(skip=("lm_head.",))
        reader.lm_head = First()
        self.pipe.text_encoder = reader
        with torch.inference_mode():
            for text, ims, side in items:
                sizes = [self.size(im, side) for im in ims]
                small = [self.fit(im.convert("RGBA"), w, h) for im, (w, h) in zip(ims, sizes)]
                words, _, mask = self.pipe._get_qwen_prompt_embeds(text, small or None, "cuda")
                done.append({"words": words, "mask": mask, "shapes": [(1, h // CELL, w // CELL) for w, h in sizes], "refs": [known[id(im), side] for im in ims]})
                _free()
        self.pipe.text_encoder = None
        del reader
        _free()
        self.say(f"讀完 {len(items)} 段提示詞（{time.monotonic() - began:.0f} 秒）")
        return done

    def levels(self, n: int) -> list[float]:
        """畫面有 n 格時，每一步從多少雜訊開始（1 是全部雜訊），最後是 0。跟官方流程的算法一樣。"""
        from diffusers.pipelines.qwenimage21.pipeline_qwenimage21 import calculate_shift
        c = self.clock.config
        self.clock.set_timesteps(sigmas=self.fixed or np.linspace(1, 1 / STEPS, STEPS), mu=calculate_shift(n, c.base_image_seq_len, c.max_image_seq_len, c.base_shift, c.max_shift))
        return self.clock.sigmas.tolist()

    def _kept(self, mask):
        """每一層一個 Kept。兩邊的記憶體加起來都裝不下就不留：每一步從頭算，慢很多，畫出來一樣。mask 是提示詞裡哪些位置是圖（一個位置是 2×2 格）。"""
        c, n = self.net.config, mask.numel() + 3 * int(mask.sum())
        need = n * c.num_layers * c.num_attention_heads * c.attention_head_dim * 4 / 2 ** 20                    # K 和 V，一個數字兩個位元組
        if max(0.0, _left() - PAINT) + max(0.0, (spare_memory_gb() or 0) - SPARE) * 1024 < need:
            return None
        rows = [Kept() for _ in range(c.num_layers)]
        return SimpleNamespace(get_layer=rows.__getitem__)

    def paint(self, jobs: list[dict]) -> list[np.ndarray]:
        """jobs：[{"read": read() 的一件, "w", "h", "seed", "base": 底圖 (h,w,3) 或沒有, "free": 哪些像素要自己畫（其他的釘在底圖上）,
        "loose": 雜訊降到這麼少以後就不釘，讓它把接縫修順（0 是釘到底）, "kept": 畫好記在哪個檔，已經有就不重畫}]。回傳每一張 (h, w, 3)，0 到 1。"""
        import torch
        from diffusers import QwenImage21Transformer2DModel as Net
        kind, ready = torch.bfloat16, []
        out = [torch.from_numpy(np.load(j["kept"])).to(DEVICE, kind) if j.get("kept") and Path(j["kept"]).exists() else None for j in jobs]
        if all(x is not None for x in out):
            return self._show(out, jobs)
        for j in jobs:
            base = None if j.get("base") is None else self._encode(_image(j["base"]), j["w"], j["h"])
            free = None if base is None else torch.from_numpy(cells(j["free"]).astype(np.float32)).flatten()[None, :, None].to(DEVICE, kind)
            ready.append((base, free))
        self.vae.cpu()
        _free()
        if self.net is None:
            began = time.monotonic()
            self.net = _load(lambda: Net.from_config(Net.load_config(self.dir / "transformer")), sorted(glob.glob(str(self.dir / "transformer" / "*.safetensors"))), lambda n: "transformer_blocks." in n, PAINT)
            on = _share(self.net)
            self.say(f"繪圖模型載好了（{time.monotonic() - began:.0f} 秒" + ("）" if on > .999 else f"；顯存不夠，{on:.0%} 放在顯卡上，其他的輪到才搬）"))
        else:
            _up(self.net, PAINT)
        for i, (j, (base, free)) in enumerate(zip(jobs, ready)):
            if out[i] is not None:
                continue
            self._hurry()
            began = time.monotonic()
            x = out[i] = patient(lambda n: self._draw(j, base, free, n), self._down, self.say)                       # noqa: B023
            if j.get("kept"):
                with open(f"{j['kept']}.new", "wb") as f:
                    np.save(f, x.float().cpu().numpy())
                os.replace(f"{j['kept']}.new", j["kept"])
            self.took = max(self.took, time.monotonic() - began)
            _free()
        self.net = self.net.cpu() if (spare_memory_gb() or 0) > 14 else None
        _free()
        return self._show(out, jobs)

    def _down(self) -> None:
        """繪圖模型先整個搬回主記憶體。"""
        self.net.cpu()
        _free()

    def _draw(self, j: dict, base, free, again: int):
        """畫一張。again 是第幾次重試：重試的時候顯卡上少放一點權重，也不留暫存，慢但是省。"""
        import torch
        kind, r, w, h = torch.bfloat16, j["read"], j["w"] // CELL, j["h"] // CELL
        if again:
            _up(self.net, PAINT + 1500 * again)
        shapes, mask = [[*r["shapes"], (1, h, w)]], torch.cat([r["mask"], r["mask"].new_ones(1, w * h // 4)], 1)
        with torch.inference_mode():
            refs = torch.cat(r["refs"], 1).to(kind) if r["refs"] else None
            noise = torch.randn((1, w * h, 64), generator=torch.Generator("cpu").manual_seed(j["seed"])).to(DEVICE, kind)
            x, steps, kept = noise, self.levels(w * h), None if again else self._kept(r["mask"])
            for n, (a, b) in enumerate(zip(steps[:-1], steps[1:])):
                v = self.net(hidden_states=x if refs is None else torch.cat([refs, x], 1), timestep=torch.tensor([a], device=DEVICE, dtype=kind), encoder_hidden_states=r["words"],
                             encoder_hidden_states_mask=None, img_shapes=shapes, img_mask=mask, kv_cache=kept, kv_cache_mode=None if kept is None else "cached" if n else "extract", return_dict=False)[0][:, -w * h:]
                x = (x.float() + (b - a) * v.float()).to(kind)
                if base is not None and b >= j.get("loose", 0):       # 已經知道的地方：每一步都換回底圖加上這一步該有的雜訊
                    x = free * x + (1 - free) * ((1 - b) * base + b * noise)
        return x

    def _show(self, out: list, jobs: list[dict]) -> list[np.ndarray]:
        done = [self._decode(x, j["w"], j["h"]) for x, j in zip(out, jobs)]
        self.vae.cpu()
        _free()
        return done

    def _decode(self, x, w: int, h: int) -> np.ndarray:
        """整張一次解碼要 14 GB 以上，所以沿長的那一邊切成幾塊，重疊的地方慢慢換過去。"""
        import torch
        self.vae.cuda()
        mean, std = (torch.tensor(getattr(self.vae.config, k)).view(1, -1, 1, 1, 1).cuda().to(torch.bfloat16) for k in ("latents_mean", "latents_std"))
        z = x.transpose(1, 2).reshape(1, 64, 1, h // CELL, w // CELL) * std + mean
        tall, n, short = h >= w, max(h, w) // CELL, min(h, w)
        total, weight = np.zeros((h, w, 3), np.float32), np.zeros((max(h, w),), np.float32)
        with torch.inference_mode():
            for a, b in _cuts(n, max(OVER * 2, (ONCE if _left() > 9500 else ONCE // 2) // short // CELL)):          # 顯存不夠寬就切小一點
                part = z[:, :, :, a:b] if tall else z[:, :, :, :, a:b]
                y = self.vae.decode(part.contiguous(), return_dict=False)[0][0, :3, 0].float().clamp(-1, 1).add(1).div(2).permute(1, 2, 0).cpu().numpy()
                _free()
                at, k, wide = np.arange(a * CELL, b * CELL) + .5, np.ones((b - a) * CELL, np.float32), OVER * CELL - 160       # 每一塊最邊緣的 80 個像素不用
                if a > 0:
                    k *= np.clip((at - a * CELL - 80) / wide, 0, 1)
                if b < n:
                    k *= np.clip((b * CELL - 80 - at) / wide, 0, 1)
                here = slice(a * CELL, b * CELL)
                if tall:
                    total[here] += y * k[:, None, None]
                else:
                    total[:, here] += y * k[None, :, None]
                weight[here] += k
        return np.clip(total / np.maximum(weight[:, None, None] if tall else weight[None, :, None], 1e-6), 0, 1)


def _cuts(n: int, most: int) -> list[tuple[int, int]]:
    """n 格切成幾段，每段最多 most 格，相鄰兩段剛好重疊 OVER 格以上。"""
    if n <= most:
        return [(0, n)]
    k = -(-(n - OVER) // (most - OVER))
    return [(a, a + most) for a in (round(i * (n - most) / (k - 1)) for i in range(k))]


def _image(a: np.ndarray) -> Image.Image:
    return Image.fromarray((np.clip(a, 0, 1) * 255 + .5).astype(np.uint8))


LOOSE = 0.12          # 一格裡有超過這麼多像素還不知道，就整格重畫；比這少的（零星小洞）先用旁邊的顏色填，整格釘住


def cells(free: np.ndarray) -> np.ndarray:
    """要自己畫的像素 → 要自己畫的格子。"""
    h, w = free.shape
    return free[: h // CELL * CELL, : w // CELL * CELL].reshape(h // CELL, CELL, w // CELL, CELL).mean((1, 3)) > LOOSE


def frame(box: tuple, pad: float = 0.06) -> tuple[float, float, float, float]:
    """人的方框 → 模型要的 3:4 直式方框，四周多留一點。可以超出畫面。"""
    x0, y0, x1, y1 = box
    w, h = (x1 - x0) * (1 + 2 * pad), (y1 - y0) * (1 + 2 * pad)
    h = max(h, w * 4 / 3)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return cx - h * 3 / 8, cy - h / 2, cx + h * 3 / 8, cy + h / 2


class Places:
    """Sapiens2 pointmap：每個像素在相機前面的哪裡。"""
    SIZE = 768, 1024

    def __init__(self, folder: Path):
        import torch
        from transformers import Sapiens2ForPointmapEstimation
        self.net = Sapiens2ForPointmapEstimation.from_pretrained(folder, dtype=torch.float16, local_files_only=True, use_safetensors=True).eval()

    def __call__(self, jobs: list[tuple[Image.Image, tuple]]) -> list[np.ndarray]:
        """[(圖, 3:4 的方框)] → 每一件 (1024, 768, 3)，方框裡每一格的位置（公尺）。方框超出畫面的地方用邊緣的顏色補。"""
        import torch
        self.net.cuda()
        out = []
        with torch.inference_mode():
            for im, box in jobs:
                x = torch.from_numpy(((look(im, box, *self.SIZE) - MEAN) / STD).transpose(2, 0, 1).copy())[None].cuda().half()

                def one(x):
                    r = self.net(x)
                    return (r.pointmaps / r.scales[:, :, None, None]).float()[0]
                a, b = one(x), one(x.flip(-1)).flip(-1)               # 左右翻過來再量一次取平均，兩邊比較對稱，雜訊也少
                b[0] = -b[0]
                out.append(((a + b * (a[2].median() / b[2].median())) / 2).permute(1, 2, 0).cpu().numpy())
        self.net.cpu()
        _free()
        return out


def look(im: Image.Image, box: tuple, w: int, h: int) -> np.ndarray:
    """圖上的一塊縮放成 w×h（0 到 1）。方框超出畫面的地方用邊緣的顏色補。"""
    x0, y0, x1, y1 = box
    pad = [max(0, math.ceil(v)) for v in (-x0, -y0, x1 - im.width, y1 - im.height)]
    if any(pad):
        a = np.pad(np.asarray(im.convert("RGB")), ((pad[1], pad[3]), (pad[0], pad[2]), (0, 0)), mode="edge")
        im, x0, y0, x1, y1 = Image.fromarray(a), x0 + pad[0], y0 + pad[1], x1 + pad[0], y1 + pad[1]
    return np.asarray(im.convert("RGB").resize((w, h), Image.LANCZOS if x1 - x0 > w else Image.BICUBIC, box=(x0, y0, x1, y1)), np.float32) / 255


def draw(views: list, cam) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """few_geo.draw 的顯卡版。算法一樣（tests/test_few.py 有對答案），一張不到一秒。"""
    import torch
    import torch.nn.functional as F
    from few_geo import AWAY, NEAR, spacing
    up = lambda a: torch.from_numpy(np.ascontiguousarray(a, np.float32)).to(DEVICE)          # noqa: E731
    n, eye, R = cam.w * cam.h, up(cam.eye), up(cam.R)
    grow = lambda a, h, w: a if a.shape[-2:] == (h, w) else F.interpolate(a[None], (h, w), mode="bilinear", align_corners=False)[0]          # noqa: E731
    nearest, seen = torch.full((n,), torch.inf, device=DEVICE), []
    with torch.inference_mode():
        for v in views:
            k = spacing(v, cam)
            h, w, z, t = v.cam.h * k, v.cam.w * k, up(v.depth), up(v.trust)
            to = eye - up(v.cam.lift(v.depth))
            t = torch.where((up(v.normal) * to).sum(-1) > AWAY * to.norm(dim=-1), t, 0)
            t, solid, z, c = grow(t[None], h, w)[0], grow(up(v.ok)[None], h, w)[0], grow(z[None], h, w)[0], grow(up(v.image).permute(2, 0, 1), h, w)
            i, j = torch.nonzero((t > .02) & (solid > .999), as_tuple=True)
            z, t, c = z[i, j], t[i, j], c[:, i, j]
            q = torch.stack([(j + .5 - v.cam.cx * k) / (v.cam.f * k), (i + .5 - v.cam.cy * k) / (v.cam.f * k), torch.ones_like(z)], 1) * z[:, None]
            q = (q @ up(v.cam.R) + up(v.cam.eye) - eye) @ R.T
            x, y, z = cam.f * q[:, 0] / q[:, 2] + cam.cx, cam.f * q[:, 1] / q[:, 2] + cam.cy, q[:, 2]
            on = (z > .05) & (x >= 0) & (x < cam.w) & (y >= 0) & (y < cam.h)
            x, y, z, t, c = x[on], y[on], z[on], t[on], c[:, on]
            at = y.long() * cam.w + x.long()
            nearest.scatter_reduce_(0, at, z, "amin")
            seen.append((x, y, z, t, c, at))
        front = -F.max_pool2d(-nearest.view(1, 1, cam.h, cam.w), 3, 1, 1).flatten()
        total, sure = torch.zeros((5, n), device=DEVICE), torch.zeros(n, device=DEVICE)
        for x, y, z, t, c, at in seen:
            on = z < front[at] + NEAR
            x, y, z, t, c = x[on] - .5, y[on] - .5, z[on], t[on], c[:, on]
            x0, y0 = x.floor(), y.floor()
            fx, fy, both = x - x0, y - y0, torch.cat([c, z[None], torch.ones_like(z)[None]])
            for dx, dy, k in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
                u, w = (x0 + dx).long(), (y0 + dy).long()
                on = (u >= 0) & (u < cam.w) & (w >= 0) & (w < cam.h) & (k > 1e-3)
                i = w[on] * cam.w + u[on]
                total.index_add_(1, i, both[:, on] * (k * t ** 3)[on])
                sure.scatter_reduce_(0, i[k[on] > .2], t[on][k[on] > .2], "amax")
        has = total[4] > 1e-7
        total = (total[:4] / total[4].clamp_min(1e-9)).view(4, cam.h, cam.w).cpu().numpy()
        sure, has = (sure * has).view(cam.h, cam.w).cpu().numpy(), has.view(cam.h, cam.w).cpu().numpy()
    return np.moveaxis(total[:3], 0, -1).copy(), total[3], sure, has


class Card:
    """few_geo.Skin 用的計算工具，在顯卡上算。算法在 few_geo.py，只有一份。"""
    put = staticmethod(lambda a: _torch().from_numpy(np.ascontiguousarray(a, np.float32)).to(DEVICE))
    get = staticmethod(lambda a: a.cpu().numpy())
    whole = staticmethod(lambda a: a.long())
    find = staticmethod(lambda m: _torch().nonzero(m)[:, 0])
    zeros = staticmethod(lambda n: _torch().zeros(n, device=DEVICE))
    where, clip, cat, stack, roll = (staticmethod(lambda *a, _k=k: getattr(_torch(), _k)(*a)) for k in ("where", "clip", "cat", "stack", "roll"))
    ONCE = 6_000_000


def _torch():
    import torch
    return torch


class Nets:
    """few.py 看到的樣子：cut（去背）、place（量位置）、tell（看圖回答）、read、paint、draw（換角度看）、skin（把看過的角度合成一張皮）。"""
    draw = staticmethod(draw)
    skin = staticmethod(lambda views, cell, box=None: Skin(views, cell, box, Card))

    def __init__(self, matte: Path, places: Path, painter: Path, say=print, until: float = math.inf):
        self.matte, self.places, self.say, self.until = matte, places, say, until
        self._place, self._paint, self._painter = None, None, painter

    def cut(self, ims: list[Image.Image], boxes: list | None = None) -> list[np.ndarray | None]:
        """每張圖的人的透明度。boxes：已經知道人在哪裡的（照底圖畫的那些）就不用找，只拍到腿的近照也認得出來。"""
        steps = matte_net.load(self.matte, "cuda")
        out = [matte_net.cut(im.convert("RGB"), steps, box=box) for im, box in zip(ims, boxes or [None] * len(ims))]
        del steps
        _free()
        return out

    def place(self, jobs):
        if self._place is None:
            self._place = Places(self.places)
        return self._place(jobs)

    def painter(self) -> Painter:
        if self._paint is None:
            self._paint = Painter(self._painter, self.say)
            self._paint.until = self.until
        return self._paint

    def tell(self, items, choices):
        return self.painter().tell(items, choices)

    def read(self, items):
        return self.painter().read(items)

    def paint(self, jobs):
        return self.painter().paint(jobs)
