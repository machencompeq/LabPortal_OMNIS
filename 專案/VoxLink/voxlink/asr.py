"""ASR 引擎。MVP 用 faster-whisper（CTranslate2）；之後要換 Qwen3-ASR，實作同樣的 transcribe() 即可。"""
from __future__ import annotations

import gc
import time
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

    def transcribe(self, audio_path: str, device: str, language: str = "zh") -> AsrResult:
        from .gpu import add_cuda_dll_dirs
        add_cuda_dll_dirs()
        from faster_whisper import BatchedInferencePipeline, WhisperModel

        compute = "int8_float16" if device == "cuda" else "int8"
        t0 = time.perf_counter()
        model = WhisperModel(self.model_name, device=device, compute_type=compute, cpu_threads=self.cpu_threads)
        try:
            kwargs = dict(language=language or None, initial_prompt=PROMPT, vad_filter=True)
            if self.batch_size > 1:
                seg_iter, info = BatchedInferencePipeline(model).transcribe(audio_path, batch_size=self.batch_size, **kwargs)
            else:
                seg_iter, info = model.transcribe(audio_path, beam_size=5, **kwargs)
            segments = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": to_traditional(s.text.strip())}
                        for s in seg_iter]
        finally:
            del model          # 用完立刻釋放顯存，讓給 LLM
            gc.collect()
        return AsrResult(segments, info.language, info.duration, f"faster-whisper/{self.model_name}/{compute}",
                         device, time.perf_counter() - t0)
