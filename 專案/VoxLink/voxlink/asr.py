"""ASR 引擎。

- QwenAsrEngine：定稿預設。Qwen3-ASR-1.7B 在 GPU 上跑（另開 .venv-qwen 程序），中文比 Whisper 準。
  不能用 GPU、或做到一半 LLM 要 GPU 時，剩下的改用 Whisper turbo 在 CPU 上補完。
- FasterWhisperEngine：Whisper（CTranslate2），也是 Qwen 的 CPU 備援。
"""
from __future__ import annotations

import gc
import json
import logging
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from dataclasses import dataclass

PROMPT = "以下是台灣大學課堂的繁體中文錄音，可能夾雜英文術語。"


@dataclass
class AsrResult:
    segments: list[dict]
    language: str
    duration_s: float
    model: str
    device: str
    seconds: float


_converter = None


def to_traditional(text: str) -> str:
    """Whisper 的中文常吐簡體；轉成台灣繁體與用語（s2twp）。"""
    global _converter
    if _converter is None:
        try:
            from opencc import OpenCC
            _converter = OpenCC("s2twp")
        except Exception:
            _converter = False
    text = _converter.convert(text) if _converter else text
    return _full_width(text)


_CJK = r"[㐀-鿿豈-﫿]"
_PUNCT = {",": "，", "?": "？", "!": "！", ":": "：", ";": "；"}


def _full_width(text: str) -> str:
    """中文字旁邊的半形標點換成全形；英文句子裡的不動。"""
    import re
    return re.sub(rf"(?<={_CJK})\s*([,?!:;])\s*|\s*([,?!:;])\s*(?={_CJK})",
                  lambda m: _PUNCT[m.group(1) or m.group(2)], text)


class FasterWhisperEngine:
    def __init__(self, model: str = "large-v3-turbo", cpu_threads: int = 8, batch_size: int = 4):
        self.model_name, self.cpu_threads, self.batch_size = model, cpu_threads, batch_size

    def transcribe(self, audio_path: str, device: str, language: str = "zh", context: str = "",
                   progress=None, offset_s: float = 0.0) -> AsrResult:
        """progress(done_s, total_s)：每轉完一段就回報（worker 會節流後送給 API，顯示在佇列與轉錄紀錄）。"""
        from .gpu import add_cuda_dll_dirs
        add_cuda_dll_dirs()
        from faster_whisper import BatchedInferencePipeline, WhisperModel

        compute = "int8_float16" if device == "cuda" else "int8"
        t0 = time.perf_counter()
        model = WhisperModel(self.model_name, device=device, compute_type=compute, cpu_threads=self.cpu_threads)
        try:
            kwargs = dict(language=language or None, initial_prompt=(PROMPT + context)[-200:], vad_filter=True)
            if self.batch_size > 1:
                seg_iter, info = BatchedInferencePipeline(model).transcribe(audio_path, batch_size=self.batch_size, **kwargs)
            else:
                seg_iter, info = model.transcribe(audio_path, beam_size=5, **kwargs)
            segments = []
            for s in seg_iter:
                segments.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": to_traditional(s.text.strip())})
                if progress:
                    progress(offset_s + s.end, offset_s + info.duration)
        finally:
            del model          # 用完立刻釋放顯存，讓給 LLM
            gc.collect()
        return AsrResult(segments, info.language, info.duration, f"faster-whisper/{self.model_name}/{compute}",
                         device, time.perf_counter() - t0)


log = logging.getLogger("voxlink.asr")
QWEN_LANG = {"zh": "Chinese", "en": "English", "ja": "Japanese", "ko": "Korean"}


def _write_wav(path: Path, samples) -> None:
    import numpy as np
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm.tobytes())


class QwenAsrEngine:
    """Qwen3-ASR-1.7B（GPU）＋ Whisper（CPU 備援）。規則見 ComputeQueue/docx/GPU使用規則.md。"""

    def __init__(self, python: str, fallback: FasterWhisperEngine, ollama_url: str, timeout_s: int = 3600):
        self.python, self.fallback, self.ollama_url, self.timeout_s = python, fallback, ollama_url, timeout_s
        self.model_name = "qwen3-asr-1.7b"
        self.runner = Path(__file__).with_name("qwen_runner.py")

    def transcribe(self, audio_path: str, device: str, language: str = "zh", context: str = "",
                   progress=None) -> AsrResult:
        if device != "cuda" or (language or "zh") not in QWEN_LANG:
            return self.fallback.transcribe(audio_path, "cpu" if device != "cuda" else device, language,
                                            progress=progress)
        from .gpu import add_cuda_dll_dirs, gpu_batch_lock
        add_cuda_dll_dirs()
        from faster_whisper.audio import decode_audio

        t0 = time.perf_counter()
        samples = decode_audio(audio_path, sampling_rate=16000)
        with tempfile.TemporaryDirectory(prefix="voxlink-qwen-") as tmp:
            wav, out = Path(tmp) / "in.wav", Path(tmp) / "out.json"
            _write_wav(wav, samples)
            with gpu_batch_lock() as got:
                if not got:
                    log.info("另一個 GPU 批次工作在跑，這次改用 CPU")
                    return self.fallback.transcribe(audio_path, "cpu", language, progress=progress)
                cmd = [self.python, str(self.runner), str(wav), str(out), "--context", context or "",
                       "--language", QWEN_LANG[language or "zh"], "--ollama", self.ollama_url]
                returncode, stderr = self._run(cmd, progress)
            if returncode != 0:
                raise RuntimeError(f"Qwen3-ASR 失敗（{returncode}）：{stderr[-1500:]}")
            r = json.loads(out.read_text(encoding="utf-8"))
            segments = [{"start": s["start"], "end": s["end"], "text": to_traditional(s["text"])} for s in r["segments"]]
            model, used = f"{r['model']}/bf16/peak{r['peak_vram_mib']}MiB", "cuda"
            if r["yielded"] and r["done_s"] < r["duration_s"] - 0.5:
                start = int(r["done_s"] * 16000)
                log.info("LLM 要用 GPU，Qwen 停在 %.0f 秒；剩下 %.0f 秒改用 CPU", r["done_s"], r["duration_s"] - r["done_s"])
                tail = Path(tmp) / "tail.wav"
                _write_wav(tail, samples[start:])
                rest = self.fallback.transcribe(str(tail), "cpu", language, progress=progress, offset_s=r["done_s"])
                segments += [{**s, "start": round(s["start"] + r["done_s"], 2), "end": round(s["end"] + r["done_s"], 2)}
                             for s in rest.segments]
                model, used = f"{model} + {rest.model}（{r['done_s']:.0f} 秒起）", "cuda+cpu"
        return AsrResult(segments, language or "zh", r["duration_s"], model, used, time.perf_counter() - t0)

    def _run(self, cmd: list[str], progress) -> tuple[int, str]:
        """跑 qwen_runner：邊讀 stderr 邊找進度行（VOXLINK_PROGRESS 已轉秒數 總秒數），逾時就砍掉。"""
        import threading
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace")
        timed_out = []
        timer = threading.Timer(self.timeout_s, lambda: (timed_out.append(True), p.kill()))
        timer.start()
        tail: list[str] = []
        try:
            for line in p.stderr:
                if line.startswith("VOXLINK_PROGRESS "):
                    try:
                        done, total = map(float, line.split()[1:3])
                        if progress:
                            progress(done, total)
                    except Exception:
                        pass
                    continue
                tail.append(line)
                del tail[:-200]
            p.wait()
        finally:
            timer.cancel()
        if timed_out:
            tail.append(f"逾時 {self.timeout_s} 秒被中止")
        return p.returncode, "".join(tail)
