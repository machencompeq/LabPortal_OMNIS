"""地端生圖網頁服務：給 Portal 對話頁的「生圖」開關用。只綁 127.0.0.1:11438。

外面怎麼進來：瀏覽器 → VM NPM `/v1/`（API 金鑰、只限校內）→ 反向 SSH 通道 → GPU 仲裁器 11436
→ 仲裁器看到 `/v1/images/` 就轉來這裡。所以這裡不再驗金鑰，也絕不能綁到 127.0.0.1 以外。

API（工作制：送出後立刻回 ID，回頭查；排隊再久也不會撞到 NPM 600 秒逾時，切走分頁也不會掉）
  POST   /v1/images/jobs        {"prompt": "...", "size": "1024x1024", "n": 1, "seed": 42}
                                → 202 {"id", "status": "queued", "position"}
  GET    /v1/images/jobs/{id}   → {"id", "status": queued|waiting_gpu|running|done|error|cancelled,
                                   "position", "message", "images": [{"b64_png", "seed", "seconds"}]}
  DELETE /v1/images/jobs/{id}   取消還沒開始的工作
  GET    /v1/images/status      佇列概況（給服務狀態頁）

做法：一條工作執行緒。手上有排隊的工作就向 GPU 仲裁器拿租約（LLM 退讓），把當下排隊的工作一次做完
（文字編碼一次、模型載一次），再歸還顯卡。不存提示詞與圖片到磁碟，結果只在記憶體留 RESULT_TTL_S。
圖生圖（mode=edit）：帶 image（JPEG/PNG/WebP 的 base64 或 data URL）與 strength（重繪幅度 0.2–0.9），
只有支援的引擎（RealVisXL）能用。上傳圖片只在記憶體解碼、裁成指定尺寸，不寫入磁碟，工作結束就丟掉。
換衣服（mode=tryon）：帶 image 與 part（upper 上衣／lower 下身／dress 洋裝），prompt 寫新衣服。先在 CPU 分割出該部位，
再用 RealVisXL inpaint 只重畫遮罩內；找不到衣服就回 error，不占顯卡。
依文字局部重繪（mode=inpaint）：帶 image、target（要改哪裡，中英文都可）與 prompt（要畫成什麼）。Grounding DINO 找位置、
SAM 2.1 切遮罩（CPU），再用同一條 inpaint 重畫；找不到就回 error，不占顯卡。
文字生圖與圖生圖（只有 RealVisXL）可帶 refs：[{"image", "kind": "style"|"face"}] 最多 4 張與 ref_scale 0.2–1.0
（IP-Adapter：風格／內容、人臉兩個 adapter 同時掛，參考圖只在記憶體，用完即丟）。
tryon、inpaint 可再帶 control="canny"（保留原圖輪廓）與 control_scale 0.2–1.0（ControlNet Union SDXL promax，第一次用才載入）。

只用標準函式庫＋Pillow＋engine.py；用 imagegen 的 venv 跑：.venv\\Scripts\\python.exe server.py
"""
from __future__ import annotations

import base64
import contextlib
import functools
import io
import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve()
sys.path.insert(0, str(ROOT.parents[2] / "ComputeQueue"))

HOST = "127.0.0.1"
PORT = int(os.environ.get("IMAGEGEN_PORT", "11438"))
MAX_QUEUE = 10                 # 排隊上限（不含正在做的）
MAX_PROMPT = 1000              # 字
MAX_REFS = 4                   # 參考圖張數上限
MAX_BODY = 16 * 1024 * 1024    # 請求本體上限（多張參考圖會比單張大）
MAX_TARGET = 100               # 局部重繪「要改哪裡」的描述，字
MAX_N = 4                      # 一次最多幾張
GPU_WAIT_S = 1800              # 最多等顯卡多久
RESULT_TTL_S = 3600            # 結果在記憶體留多久
# 約 1 百萬像素的幾種比例；峰值顯存是用 1024×1024 量的，更大的尺寸沒驗證過，不開放
DEFAULT_MODEL = "zimage"
MODEL_NAMES = {"zimage", "realvis", "tryon"}   # API 的 model 欄位白名單
MAX_IMAGE_B64 = 4_000_000      # 上傳圖片 base64 字元上限（約 3 MB）
MAX_IMAGE_PIXELS = 4096 * 4096 # 解碼前先看標頭尺寸，擋解壓縮炸彈
IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")
STRENGTH_RANGE = (0.2, 0.9)
DEFAULT_STRENGTH = 0.6
SIZES = {"1024x1024", "1152x896", "896x1152", "1216x832", "832x1216", "1344x768", "768x1344"}


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%dT%H:%M:%S"), msg, flush=True)


def decode_image(data, width: int, height: int, fit: bool = True):
    """上傳圖片 → PIL RGB，置中裁切後縮放成 width×height。格式不對、太大、壞檔都回 None。"""
    import binascii
    import re
    import warnings

    from PIL import Image, ImageOps

    if not isinstance(data, str) or not data or len(data) > MAX_IMAGE_B64:
        return None
    m = re.match(r"data:image/(?:jpeg|png|webp);base64,", data)
    if m:
        data = data[m.end():]
    elif data.startswith("data:"):
        return None
    try:
        raw = base64.b64decode(data, validate=True)
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(raw), formats=IMAGE_FORMATS)   # 只開這三種解碼器
            if img.format not in IMAGE_FORMATS or img.width * img.height > MAX_IMAGE_PIXELS:
                return None
            img.load()
        img = ImageOps.exif_transpose(img).convert("RGB")
        return ImageOps.fit(img, (width, height), Image.Resampling.LANCZOS) if fit else img
    except (binascii.Error, ValueError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None


def decode_ref(data):
    """參考圖 → PIL RGB，不裁切、長邊縮到 1024 以內（IP-Adapter 自己會處理成 224）。不合格回 None。"""
    from PIL import Image, ImageOps

    img = decode_image(data, 16, 16, fit=False)
    if img is None:
        return None
    img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    return img


class LeaseLost(Exception):
    """租約被仲裁器收回（用太久或仲裁器重開）。"""


class Jobs:
    """工作表＋排隊。engine 由外面傳進來（測試時換成假的）。"""

    def __init__(self, engine, lease_fn, status_fn, extra_engines=None, open_engine=None):
        self.engine = engine
        self.engines = {DEFAULT_MODEL: engine, **(extra_engines or {})}   # 白名單：只有這些名稱能被選
        self.lease_fn = lease_fn            # gpu_lease(job, need_mib, wait_s) context manager
        self.status_fn = status_fn          # gate_status()
        # open_engine(model) → context manager，給出這一批要用的引擎。正式跑用 engine_proc.session：
        # 每批開子程序、做完結束（主機記憶體才會真的還回去）。不給就直接用 self.engines 裡的（測試用）。
        self.open_engine = open_engine or (lambda model: contextlib.nullcontext(self.engines[model]))
        self.cond = threading.Condition()
        self.jobs: dict[str, dict] = {}
        self.queue: list[str] = []
        self.state = "idle"                 # idle | waiting_gpu | running

    # ── 給 HTTP 用 ──
    def submit(self, body: dict) -> tuple[int, dict]:
        mode = body.get("mode", "generate")
        if mode not in ("generate", "edit", "tryon", "inpaint"):
            return 400, {"error": {"message": "mode 只能是 generate、edit、tryon 或 inpaint", "type": "invalid_request"}}
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return 400, {"error": {"message": "提示詞是空的", "type": "invalid_request"}}
        if len(prompt) > MAX_PROMPT:
            return 400, {"error": {"message": f"提示詞太長（上限 {MAX_PROMPT} 字）", "type": "invalid_request"}}
        size = str(body.get("size") or "1024x1024")
        if size not in SIZES:
            return 400, {"error": {"message": f"尺寸只能是 {', '.join(sorted(SIZES))}", "type": "invalid_request"}}
        try:
            n = int(body.get("n", 1))
            seed = None if body.get("seed") in (None, "") else int(body["seed"]) % 2**31
        except (TypeError, ValueError):
            return 400, {"error": {"message": "n、seed 要是整數", "type": "invalid_request"}}
        if not 1 <= n <= MAX_N:
            return 400, {"error": {"message": f"一次 1 到 {MAX_N} 張", "type": "invalid_request"}}
        model = "tryon" if mode in ("tryon", "inpaint") else (body.get("model") or DEFAULT_MODEL)
        if mode not in ("tryon", "inpaint") and model == "tryon":
            return 400, {"error": {"message": "局部重繪請用 mode=tryon 或 inpaint", "type": "invalid_request"}}
        if not isinstance(model, str) or model not in MODEL_NAMES or model not in self.engines:
            return 400, {"error": {"message": "不支援的生圖模型", "type": "invalid_request"}}
        width, height = (int(x) for x in size.split("x"))
        init_image, strength, part, target = None, None, None, None
        if mode == "inpaint":
            if not getattr(self.engines.get(model), "SUPPORTS_INPAINT", False):
                return 400, {"error": {"message": "局部重繪功能沒有啟用", "type": "invalid_request"}}
            target = body.get("target")
            if not isinstance(target, str) or not target.strip() or len(target.strip()) > MAX_TARGET:
                return 400, {"error": {"message": f"target 要寫想改哪個地方（1 到 {MAX_TARGET} 字）", "type": "invalid_request"}}
            target = target.strip()
            init_image = decode_image(body.get("image"), width, height)
            if init_image is None:
                return 400, {"error": {"message": "圖片讀不出來（只收 JPEG、PNG、WebP，3 MB、1600 萬像素以內）",
                                       "type": "invalid_request"}}
        if mode == "tryon":
            if not getattr(self.engines.get(model), "SUPPORTS_TRYON", False):
                return 400, {"error": {"message": "換衣服功能沒有啟用", "type": "invalid_request"}}
            part = body.get("part", "upper")
            if part not in self.engines[model].PARTS:
                return 400, {"error": {"message": f"part 只能是 {', '.join(self.engines[model].PARTS)}",
                                       "type": "invalid_request"}}
            init_image = decode_image(body.get("image"), width, height)
            if init_image is None:
                return 400, {"error": {"message": "圖片讀不出來（只收 JPEG、PNG、WebP，3 MB、1600 萬像素以內）",
                                       "type": "invalid_request"}}
        refs, ref_scale = [], None
        if body.get("refs") not in (None, [], ""):
            eng = self.engines.get(model)
            if mode not in ("generate", "edit") or not getattr(eng, "SUPPORTS_REFS", False):
                return 400, {"error": {"message": "參考圖只支援 RealVisXL 的文字生圖與圖生圖", "type": "invalid_request"}}
            raw = body["refs"]
            if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_REFS:
                return 400, {"error": {"message": f"參考圖 1 到 {MAX_REFS} 張", "type": "invalid_request"}}
            for r in raw:
                kind = r.get("kind") if isinstance(r, dict) else None
                pic = decode_ref(r.get("image")) if isinstance(r, dict) else None
                if kind not in eng.REF_KINDS or pic is None:
                    return 400, {"error": {"message": "參考圖要有 kind（style 或 face）和讀得出來的 image（JPEG、PNG、WebP）",
                                           "type": "invalid_request"}}
                refs.append((kind, pic))
            lo, hi = eng.REF_SCALE_RANGE
            try:
                ref_scale = float(body.get("ref_scale", 0.6))
            except (TypeError, ValueError):
                ref_scale = -1.0
            if not lo <= ref_scale <= hi:
                return 400, {"error": {"message": f"ref_scale 要在 {lo} 到 {hi}", "type": "invalid_request"}}
        control, control_scale = None, None
        if mode in ("tryon", "inpaint") and body.get("control") not in (None, "", "off"):
            eng = self.engines[model]
            control = body.get("control")
            if not isinstance(control, str) or control not in getattr(eng, "CONTROLS", ()):
                return 400, {"error": {"message": f"control 只能是 {', '.join(getattr(eng, 'CONTROLS', ()))}", "type": "invalid_request"}}
            lo, hi = eng.CONTROL_SCALE_RANGE
            try:
                control_scale = float(body.get("control_scale", 0.6))
            except (TypeError, ValueError):
                control_scale = -1.0
            if not lo <= control_scale <= hi:
                return 400, {"error": {"message": f"control_scale 要在 {lo} 到 {hi}", "type": "invalid_request"}}
        if mode == "edit":
            if not getattr(self.engines[model], "SUPPORTS_EDIT", False):
                return 400, {"error": {"message": "圖生圖只支援 RealVisXL", "type": "invalid_request"}}
            try:
                strength = float(body.get("strength", DEFAULT_STRENGTH))
            except (TypeError, ValueError):
                strength = -1.0
            if not STRENGTH_RANGE[0] <= strength <= STRENGTH_RANGE[1]:      # NaN 也會被擋
                return 400, {"error": {"message": f"重繪幅度要在 {STRENGTH_RANGE[0]} 到 {STRENGTH_RANGE[1]}",
                                       "type": "invalid_request"}}
            init_image = decode_image(body.get("image"), width, height)
            if init_image is None:
                return 400, {"error": {"message": "圖片讀不出來（只收 JPEG、PNG、WebP，3 MB、1600 萬像素以內）",
                                       "type": "invalid_request"}}
        with self.cond:
            self._expire()
            if len(self.queue) >= MAX_QUEUE:
                return 429, {"error": {"message": "生圖排隊已滿，請稍後再試", "type": "queue_full"}}
            job = {"id": uuid.uuid4().hex[:12], "status": "queued", "prompt": prompt, "width": width,
                   "height": height, "n": n, "seed": seed, "model": model, "mode": mode,
                   "init_image": init_image, "strength": strength, "part": part, "target": target, "control": control, "control_scale": control_scale, "refs": refs, "ref_scale": ref_scale, "mask": None, "created": time.time(), "message": "", "images": []}
            self.jobs[job["id"]] = job
            self.queue.append(job["id"])
            self.cond.notify_all()
            return 202, self.view(job)

    def get(self, job_id: str) -> dict | None:
        with self.cond:
            job = self.jobs.get(job_id)
            return self.view(job) if job else None

    def cancel(self, job_id: str) -> tuple[int, dict]:
        with self.cond:
            job = self.jobs.get(job_id)
            if not job:
                return 404, {"error": {"message": "找不到這個工作", "type": "not_found"}}
            if job_id not in self.queue:
                return 409, {"error": {"message": "已經開始或結束，不能取消", "type": "conflict"}}
            self.queue.remove(job_id)
            job["status"], job["message"], job["init_image"], job["mask"], job["refs"] = "cancelled", "已取消", None, None, []
            return 200, self.view(job)

    def overview(self) -> dict:
        with self.cond:
            self._expire()
            running = [j["id"] for j in self.jobs.values() if j["status"] == "running"]
            return {"state": self.state, "queued": len(self.queue), "running": running,
                    "done_recent": sum(j["status"] == "done" for j in self.jobs.values())}

    def view(self, job: dict) -> dict:
        out = {k: job[k] for k in ("id", "status", "message", "n", "mode")}
        out["size"] = f"{job['width']}x{job['height']}"
        out["position"] = self.queue.index(job["id"]) + 1 if job["id"] in self.queue else 0
        out["images"] = job["images"] if job["status"] == "done" else []
        if "prompt_used" in job:
            out["prompt_used"], out["note"] = job["prompt_used"], job["note"]
        return out

    def _expire(self) -> None:
        cutoff = time.time() - RESULT_TTL_S
        for jid in [j for j, v in self.jobs.items() if v.get("finished", time.time()) < cutoff]:
            del self.jobs[jid]

    # ── 工作執行緒 ──
    def _set(self, ids, status, message=""):
        with self.cond:
            for jid in ids:
                self.jobs[jid]["status"], self.jobs[jid]["message"] = status, message

    def run_once(self) -> bool:
        """有工作就拿一次租約做完當下所有排隊的；沒工作回 False。"""
        with self.cond:
            if not self.queue:
                return False
            model = self.jobs[self.queue[0]]["model"]       # 一次只載一種模型：先到先做，其他模型的留在佇列
            batch = [j for j in self.queue if self.jobs[j]["model"] == model]
            self.state = "waiting_gpu"
        try:
            with self.open_engine(model) as engine:
                return self._run_batch(model, engine, batch)
        finally:
            with self.cond:
                self.state = "idle"

    def _run_batch(self, model: str, engine, batch: list[str]) -> bool:
        # 引擎要先整理提示詞（RealVisXL：中文翻英文）就在拿顯卡之前做：拿到租約後 LLM 會被卸載、排隊
        prep = getattr(engine, "prepare", None)
        if prep:
            todo = [jid for jid in batch if "prompt_used" not in self.jobs[jid]]
            self._set(todo, "queued", "整理提示詞（翻譯成英文）")
            for jid in todo:
                job = self.jobs[jid]
                try:
                    used, note = prep(job["prompt"])
                except Exception as exc:          # 整理失敗不擋生圖，用原文
                    log(f"整理提示詞失敗：{exc!r}")
                    used, note = job["prompt"], "提示詞整理失敗，用原文生圖"
                with self.cond:
                    job["prompt_used"], job["note"] = used, note
        # 換衣服：衣服分割在 CPU 上做，也在拿顯卡之前；找不到衣服的工作直接結束，不占顯卡
        if getattr(engine, "SUPPORTS_TRYON", False):
            for jid in list(batch):
                job = self.jobs[jid]
                if job["mode"] not in ("tryon", "inpaint") or job["mask"] is not None:
                    continue
                try:
                    if job["mode"] == "inpaint":      # 區域描述也要先翻成英文（Grounding DINO 只讀英文）
                        import prompting
                        target_en = prompting.translate_target(job["target"])
                        mask = engine.make_mask_text(job["init_image"], target_en) if target_en else None
                    else:
                        mask = engine.make_mask(job["init_image"], job["part"])
                except Exception as exc:
                    log(f"衣服分割失敗：{exc!r}")
                    mask = None
                with self.cond:
                    if mask is None:
                        self.queue.remove(jid)
                        batch.remove(jid)
                        job["status"], job["message"], job["finished"] = "error", (
                            "照片裡找不到你描述的地方，換個說法再試" if job["mode"] == "inpaint" else "照片裡找不到要換的衣服"), time.time()
                        job["init_image"] = None
                    else:
                        job["mask"] = mask
            if not batch:
                with self.cond:
                    self.state = "idle"
                return True
        gate = self.status_fn() or {}
        holder = (gate.get("lease") or {}).get("job") or ""
        self._set(batch, "waiting_gpu", f"等顯卡（{holder} 使用中）" if holder else "等顯卡")
        with self.lease_fn("Portal 生圖", engine.NEED_MIB, GPU_WAIT_S) as lease:
            if lease is not None and not lease.get("ok"):
                with self.cond:
                    for jid in batch:
                        if jid in self.queue:
                            self.queue.remove(jid)
                            j = self.jobs[jid]
                            j["status"], j["message"], j["finished"] = "error", lease.get("reason", "等不到顯卡"), time.time()
                            j["init_image"] = j["mask"] = None
                            j["refs"] = []
                    self.state = "idle"
                return True
            with self.cond:     # 拿到顯卡當下排隊的全部一起做（等的期間有人取消、也有人新加入）
                # 需要整理提示詞的引擎：等顯卡期間才加入、還沒整理的留到下一輪（現在不能叫 LLM）
                batch = [j for j in self.queue if self.jobs[j]["model"] == model
                         and (not prep or "prompt_used" in self.jobs[j])]
                for j in batch:
                    self.queue.remove(j)
                self.state = "running"
            self._set(batch, "running", "產生中")
            log(f"開始 {len(batch)} 個工作")
            try:
                texts = [self.jobs[jid].get("prompt_used", self.jobs[jid]["prompt"]) for jid in batch]
                plain = [self.jobs[jid]["mode"] == "inpaint" for jid in batch]
                if any(plain):                    # 局部重繪的提示詞不加「穿著」前綴，其餘照舊一次編碼
                    embeds = [(engine.encode_plain if pl else engine.encode)([t])[0] for t, pl in zip(texts, plain)]
                else:
                    embeds = engine.encode(texts)
                with engine.Renderer() as r:
                    for jid, embed in zip(batch, embeds):
                        job = self.jobs[jid]
                        try:
                            for k in range(job["n"]):
                                if lease and lease.get("lost"):
                                    raise LeaseLost()
                                seed = job["seed"] + k if job["seed"] is not None else None
                                extra = ({"init_image": job["init_image"], "strength": job["strength"]}
                                         if job["mode"] == "edit" else
                                         {"init_image": job["init_image"], "mask": job["mask"],
                                          "control": job["control"], "control_scale": job["control_scale"]}
                                         if job["mode"] in ("tryon", "inpaint") else {})
                                if job["refs"]:
                                    extra = {**extra, "refs": job["refs"], "ref_scale": job["ref_scale"]}
                                image, used, seconds = r.render(embed, job["width"], job["height"], seed, **extra)
                                buf = io.BytesIO()
                                image.save(buf, format="PNG")
                                with self.cond:
                                    job["images"].append({"b64_png": base64.b64encode(buf.getvalue()).decode(),
                                                          "seed": used, "seconds": seconds})
                                    job["message"] = f"完成 {k + 1}/{job['n']} 張"
                            with self.cond:
                                job["status"], job["finished"] = "done", time.time()
                        except LeaseLost:         # 顯卡已經是別人的了，後面的也不能做
                            raise
                        except Exception as exc:  # 單一工作失敗不拖垮整批
                            log(f"工作 {jid} 失敗：{exc!r}")
                            with self.cond:
                                job["status"], job["message"], job["finished"] = "error", "產生失敗", time.time()
            except Exception as exc:
                log(f"批次失敗：{exc!r}")
                with self.cond:
                    for jid in batch:
                        if self.jobs[jid]["status"] not in ("done", "error"):
                            j = self.jobs[jid]
                            why = "顯卡被收回了，請再送一次" if isinstance(exc, LeaseLost) else "產生失敗（模型載入或顯存問題）"
                            j["status"], j["message"], j["finished"] = "error", why, time.time()
            finally:
                with self.cond:
                    self.state = "idle"
                    for jid in batch:            # 上傳的原圖用完就丟
                        self.jobs[jid]["init_image"] = self.jobs[jid]["mask"] = None
                        self.jobs[jid]["refs"] = []
                log(f"結束 {len(batch)} 個工作")
        return True

    def worker(self) -> None:
        while True:
            with self.cond:
                while not self.queue:
                    self.cond.wait()
            try:
                self.run_once()
            except Exception as exc:
                log(f"工作執行緒錯誤：{exc!r}")
                time.sleep(5)


def make_handler(jobs: Jobs):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # 不記請求（避免提示詞進 log）
            pass

        def _reply(self, code: int, obj: dict) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _job_id(self) -> str | None:
            parts = self.path.split("?")[0].rstrip("/").split("/")
            return parts[4] if len(parts) == 5 and parts[:4] == ["", "v1", "images", "jobs"] else None

        def do_GET(self):
            path = self.path.split("?")[0].rstrip("/")
            if path == "/v1/images/status":
                return self._reply(200, jobs.overview())
            jid = self._job_id()
            job = jobs.get(jid) if jid else None
            if job:
                return self._reply(200, job)
            self._reply(404, {"error": {"message": "找不到這個工作（可能已過期）", "type": "not_found"}})

        def do_POST(self):
            if self.path.split("?")[0].rstrip("/") != "/v1/images/jobs":
                return self._reply(404, {"error": {"message": "not found", "type": "not_found"}})
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._reply(413, {"error": {"message": "請求太大", "type": "invalid_request"}})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                assert isinstance(body, dict)
            except (ValueError, AssertionError):
                return self._reply(400, {"error": {"message": "JSON 格式錯誤", "type": "invalid_request"}})
            self._reply(*jobs.submit(body))

        def do_DELETE(self):
            jid = self._job_id()
            if not jid:
                return self._reply(404, {"error": {"message": "not found", "type": "not_found"}})
            self._reply(*jobs.cancel(jid))

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256      # 預設只有 5：很多人同時連進來時，後面的會直接被拒絕連線


def serve(jobs: Jobs, port: int = PORT) -> ThreadingHTTPServer:
    srv = Server((HOST, port), make_handler(jobs))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=jobs.worker, daemon=True).start()
    return srv


if __name__ == "__main__":
    import engine
    from gpu_lease import gate_status, gpu_lease

    engine.model_dir()          # 快照不在就直接停
    import engine_sdxl
    import engine_tryon

    import engine_proc

    engine_sdxl.model_dir()
    engine_tryon.model_dir()
    modules = {DEFAULT_MODEL: engine, "realvis": engine_sdxl, "tryon": engine_tryon}
    s = serve(Jobs(engine, functools.partial(gpu_lease, project="LOCALLLM"), gate_status,
                   {"realvis": engine_sdxl, "tryon": engine_tryon},
                   open_engine=lambda model: engine_proc.session(modules[model])))
    log(f"生圖服務：{HOST}:{s.server_address[1]}")
    while True:
        time.sleep(3600)
