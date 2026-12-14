"""量 ASR 實際吃多少顯存、多快、準不準。

    python tools/measure_asr.py 音檔.wav --device cuda --compute int8_float16 --batch 8 --ref 參考稿.txt

Windows 拿不到單一程序顯存，所以量整張卡：先記基準，轉錄期間每 50 ms 取樣，峰值減基準就是 ASR 用量。
量的時候不要開其他吃 GPU 的程式。
"""
from __future__ import annotations

import argparse
import re
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from voxlink.asr import PROMPT, to_traditional  # noqa: E402
from voxlink.gpu import add_cuda_dll_dirs, vram_mib  # noqa: E402


def cer(hyp: str, ref: str) -> float:
    strip = lambda t: re.sub(r"[\s\W_]", "", to_traditional(t)).lower()  # noqa: E731
    h, r = strip(hyp), strip(ref)
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i]
        for j, hc in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1] / max(len(r), 1)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("audio")
    p.add_argument("--model", default="large-v3-turbo")
    p.add_argument("--device", default="cuda")
    p.add_argument("--compute", default="int8_float16")
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--threads", type=int, default=8)
    p.add_argument("--ref")
    a = p.parse_args()

    add_cuda_dll_dirs()
    from faster_whisper import BatchedInferencePipeline, WhisperModel

    base = vram_mib()
    peak = {"used": base["used"] if base else 0}
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            m = vram_mib()
            if m:
                peak["used"] = max(peak["used"], m["used"])
            time.sleep(0.05)

    threading.Thread(target=sample, daemon=True).start()
    t0 = time.perf_counter()
    model = WhisperModel(a.model, device=a.device, compute_type=a.compute, cpu_threads=a.threads)
    t_load = time.perf_counter() - t0
    after_load = vram_mib()
    kw = dict(language="zh", initial_prompt=PROMPT, vad_filter=True)
    t1 = time.perf_counter()
    if a.batch > 1:
        segs, info = BatchedInferencePipeline(model).transcribe(a.audio, batch_size=a.batch, **kw)
    else:
        segs, info = model.transcribe(a.audio, beam_size=5, **kw)
    text = "".join(to_traditional(s.text) for s in segs)
    t_run = time.perf_counter() - t1
    stop.set()
    time.sleep(0.1)

    print(f"model={a.model} device={a.device} compute={a.compute} batch={a.batch} threads={a.threads}")
    print(f"audio={info.duration:.1f}s load={t_load:.1f}s transcribe={t_run:.1f}s RTF={t_run / info.duration:.3f}")
    if base:
        print(f"VRAM baseline={base['used']}MiB after_load=+{after_load['used'] - base['used']}MiB "
              f"peak=+{peak['used'] - base['used']}MiB (total {base['total']}MiB)")
    if a.ref:
        print(f"CER={cer(text, Path(a.ref).read_text(encoding='utf-8')):.3%}")
    print("text:", text[:160])


if __name__ == "__main__":
    main()
