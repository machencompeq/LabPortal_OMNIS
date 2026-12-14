"""Qwen3-ASR-1.7B 定稿轉錄（GPU）。由 worker 用 .venv-qwen 的 Python 另開程序執行，做完程序結束、顯存全還。

    .venv-qwen/Scripts/python voxlink/qwen_runner.py <16k單聲道.wav> <輸出.json> [--context 課程名稱]

這支檔案只用 .venv-qwen 的套件（torch、transformers、qwen-asr），不 import voxlink 其他模組。

照 專案/ComputeQueue/docx/GPU使用規則.md：
- 模型只從固定 commit 的本機快取載入，執行時離線（HF_HUB_OFFLINE）。
- 每段 60 秒（對齊器上限 180 秒；60 秒較準也較省顯存），每批之間檢查 Ollama；LLM 一載入模型就停手，
  輸出 yielded=true 與 done_s，剩下的由 worker 用 CPU 補完。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import types
import urllib.request

ASR = ("Qwen/Qwen3-ASR-1.7B", "7278e1e70fe206f11671096ffdd38061171dd6e5")
ALIGNER = ("Qwen/Qwen3-ForcedAligner-0.6B", "c7cbfc2048c462b0d63a45797104fc9db3ad62b7")
MODEL_TAG = f"qwen3-asr-1.7b@{ASR[1][:7]}"
RATE = 16000
CHUNK_S = int(os.environ.get("QWEN_CHUNK_S", "60"))   # 實測 40 分鐘：60 秒段錯字 0.85%、峰值 7.7 GB；180 秒段 1.8%、13 GB
BATCH = int(os.environ.get("QWEN_BATCH", "2"))     # 60 秒段：2 段一批 125 秒、7.7 GB；4 段一批 74 秒、10 GB

_CJK = "㐀-鿿豈-﫿"
_UNIT = re.compile(rf"[{_CJK}]|[A-Za-z0-9]+(?:['’][A-Za-z]+)?")
_SENT_END = re.compile(r"(?<=[。！？!?；;])")


def ollama_busy(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/api/ps", timeout=3) as r:
            return bool(json.load(r).get("models"))
    except Exception:
        return False


def snapshot(repo: str, rev: str) -> str:
    from huggingface_hub import snapshot_download
    return snapshot_download(repo, revision=rev, local_files_only=True)


def sentences(text: str, max_chars: int = 60) -> list[str]:
    """先照句尾標點切；太長的再照逗號切。"""
    out = []
    for s in filter(None, (p.strip() for p in _SENT_END.split(text))):
        while len(s) > max_chars:
            cut = max(s.rfind(c, 0, max_chars) for c in "，,、")
            cut = cut + 1 if cut > 10 else max_chars
            out.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            out.append(s)
    return out


def to_segments(text: str, items: list, offset: float) -> list[dict]:
    """把對齊器的逐字時間（不含標點）套回帶標點的句子。"""
    segs, i, n = [], 0, len(items)
    for sent in sentences(text):
        k = len(_UNIT.findall(sent))
        if k == 0:
            if segs:
                segs[-1]["text"] += sent
            continue
        if i >= n:
            if segs:
                segs[-1]["text"] += sent
            continue
        j = min(i + k, n)
        segs.append({"start": round(offset + items[i].start_time, 2),
                     "end": round(offset + items[j - 1].end_time, 2), "text": sent})
        i = j
    return segs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("out")
    ap.add_argument("--context", default="")
    ap.add_argument("--language", default="Chinese")
    ap.add_argument("--ollama", default=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"))
    ap.add_argument("--no-yield", action="store_true", help="測試用：不讓 LLM")
    a = ap.parse_args()

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    sys.modules.setdefault("nagisa", types.ModuleType("nagisa"))   # 只有日文會用到；路徑含中文時它載不起來

    import soundfile as sf
    import torch
    from qwen_asr import Qwen3ASRModel
    from qwen_asr.inference.utils import split_audio_into_chunks

    t0 = time.perf_counter()
    wav, sr = sf.read(a.wav, dtype="float32")
    if sr != RATE or wav.ndim != 1:
        raise SystemExit("需要 16 kHz 單聲道 wav（worker 會先轉好）")
    duration = len(wav) / RATE
    kw = dict(dtype=torch.bfloat16, device_map="cuda:0", use_safetensors=True,
              attn_implementation=os.environ.get("QWEN_ATTN", "sdpa"))
    model = Qwen3ASRModel.from_pretrained(snapshot(*ASR), max_inference_batch_size=BATCH, max_new_tokens=2048,
                                          forced_aligner=snapshot(*ALIGNER), forced_aligner_kwargs=kw, **kw)
    context = ("大學課堂講課錄音。" + a.context).strip()
    chunks = split_audio_into_chunks(wav, RATE, CHUNK_S)
    segments, done, yielded = [], 0.0, False
    for b in range(0, len(chunks), BATCH):
        if b and not a.no_yield and ollama_busy(a.ollama):
            yielded = True
            break
        batch = chunks[b:b + BATCH]
        results = model.transcribe([(c, RATE) for c, _ in batch], context=context, language=a.language,
                                   return_time_stamps=True)
        for (c, off), r in zip(batch, results):
            segments += to_segments(r.text, list(r.time_stamps or []), off)
            done = off + len(c) / RATE
        print(f"VOXLINK_PROGRESS {done:.1f} {duration:.1f}", file=sys.stderr, flush=True)   # worker 讀來回報進度
    peak = torch.cuda.max_memory_reserved() >> 20
    del model
    torch.cuda.empty_cache()
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"segments": segments, "duration_s": duration, "done_s": round(done, 2), "yielded": yielded, "model": MODEL_TAG,
                   "peak_vram_mib": peak, "seconds": round(time.perf_counter() - t0, 1)}, f, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
