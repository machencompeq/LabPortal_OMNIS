"""Qwen3-ASR 定稿：句子對時間、GPU 批次鎖、LLM 插隊時剩下改用 CPU。不需要 GPU 或模型。"""
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from voxlink import asr as asr_mod
from voxlink.asr import AsrResult, QwenAsrEngine
from voxlink.gpu import gpu_batch_lock
from voxlink.qwen_runner import sentences, to_segments


@dataclass
class Item:
    text: str
    start_time: float
    end_time: float


def test_punctuated_sentences_get_times_from_aligned_units():
    text = "大家好。今天講 Transformer 的注意力，很重要！"
    units = ["大", "家", "好", "今", "天", "講", "Transformer", "的", "注", "意", "力", "很", "重", "要"]
    items = [Item(u, i * 0.5, i * 0.5 + 0.4) for i, u in enumerate(units)]
    segs = to_segments(text, items, offset=100.0)
    assert [s["text"] for s in segs] == ["大家好。", "今天講 Transformer 的注意力，很重要！"]
    assert segs[0]["start"] == 100.0 and segs[0]["end"] == 101.4
    assert segs[1]["start"] == 101.5 and segs[1]["end"] == 106.9


def test_long_sentence_is_split_at_a_comma():
    parts = sentences("這是一段很長的句子" * 5 + "，" + "後面還有一段" * 5 + "。", max_chars=60)
    assert len(parts) == 2 and parts[0].endswith("，")


def test_only_one_gpu_batch_job_on_the_host(tmp_path, monkeypatch):
    monkeypatch.setenv("COMPUTEQUEUE_LOCK", str(tmp_path / "gpu.lock"))
    with gpu_batch_lock() as first:
        with gpu_batch_lock() as second:
            assert first is True and second is False
    with gpu_batch_lock() as again:
        assert again is True


class FakeWhisper:
    model_name = "fake-whisper"

    def __init__(self):
        self.calls = []

    def transcribe(self, path, device, language="zh", context="", progress=None, offset_s=0.0):
        self.calls.append(device)
        if progress:
            progress(offset_s + 2.0, offset_s + 5.0)
        return AsrResult([{"start": 1.0, "end": 2.0, "text": "後半段"}], language, 5.0, "faster-whisper/fake/int8",
                         device, 0.1)


def test_llm_takes_the_gpu_midway_and_the_rest_runs_on_cpu(tmp_path, monkeypatch):
    monkeypatch.setenv("COMPUTEQUEUE_LOCK", str(tmp_path / "gpu.lock"))
    monkeypatch.setattr("faster_whisper.audio.decode_audio", lambda path, sampling_rate: np.zeros(16000 * 10, "float32"))

    def fake_run(self, cmd, progress):
        progress(5.0, 10.0)
        out = Path(cmd[3])
        out.write_text(json.dumps({"segments": [{"start": 0.0, "end": 4.0, "text": "前半段软件"}], "duration_s": 10.0,
                                   "done_s": 5.0, "yielded": True, "model": "qwen3-asr-1.7b@7278e1e",
                                   "peak_vram_mib": 5000, "seconds": 3}), encoding="utf-8")
        assert cmd[cmd.index("--language") + 1] == "Chinese"
        assert cmd[cmd.index("--context") + 1] == "機器學習"
        return 0, ""

    monkeypatch.setattr(QwenAsrEngine, "_run", fake_run)
    whisper = FakeWhisper()
    seen = []
    r = QwenAsrEngine("python", whisper, "http://127.0.0.1:9").transcribe("a.wav", "cuda", "zh", "機器學習",
                                                                          progress=lambda d, t: seen.append((d, t)))
    assert whisper.calls == ["cpu"]
    assert seen == [(5.0, 10.0), (7.0, 10.0)]          # GPU 做到 5 秒；CPU 補的那段接著算
    assert [s["text"] for s in r.segments] == ["前半段軟體", "後半段"]       # 簡轉繁台灣用語
    assert r.segments[1]["start"] == 6.0 and r.segments[1]["end"] == 7.0    # CPU 那段加上 5 秒
    assert r.device == "cuda+cpu" and "faster-whisper" in r.model


def test_no_gpu_means_whisper_on_cpu_without_starting_qwen(monkeypatch):
    monkeypatch.setattr(QwenAsrEngine, "_run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不該啟動 Qwen")))
    whisper = FakeWhisper()
    QwenAsrEngine("python", whisper, "http://127.0.0.1:9").transcribe("a.wav", "cpu")
    assert whisper.calls == ["cpu"]


def test_reserved_window_of_another_project_makes_voxlink_yield(tmp_path, monkeypatch):
    import voxlink.gpu as gpu
    table = tmp_path / "保留時段.json"
    monkeypatch.setenv("SCHEDULER_RESERVATIONS", str(table))
    monkeypatch.setattr(gpu, "vram_mib", lambda: {"name": "x", "total": 16000, "used": 1000, "free": 15000})
    monkeypatch.setattr(gpu, "ollama_loaded", lambda url: None)
    every_day = {"weekdays": [1, 2, 3, 4, 5, 6, 7], "start": "00:00", "end": "00:00"}   # 整天
    table.write_text(json.dumps({"reservations": [{"project": "SDGS", **every_day}]}), encoding="utf-8")
    assert gpu.choose_device("llm-first", 2000, "")[0] is None                  # 全部資源：連 CPU 都讓
    table.write_text(json.dumps({"reservations": [{"project": "SDGS", "needs": ["gpu"], **every_day}]}), encoding="utf-8")
    assert gpu.choose_device("llm-first", 2000, "")[0] == "cpu"                 # 只保留 GPU：改用 CPU
    table.write_text(json.dumps({"reservations": [{"project": "VoxLink", **every_day}]}), encoding="utf-8")
    assert gpu.choose_device("llm-first", 2000, "")[0] == "cuda"                # 自己的時段照常


def test_runner_progress_lines_are_read_from_stderr():
    """qwen_runner 每批印一行 VOXLINK_PROGRESS，worker 邊讀邊回報；其他 stderr 留著當錯誤訊息。"""
    import sys
    code = ("import sys;print('VOXLINK_PROGRESS 60.0 300.0',file=sys.stderr,flush=True);"
            "print('warn',file=sys.stderr);print('VOXLINK_PROGRESS 120.0 300.0',file=sys.stderr);sys.exit(3)")
    seen = []
    rc, err = QwenAsrEngine("python", FakeWhisper(), "")._run([sys.executable, "-c", code], lambda d, t: seen.append((d, t)))
    assert rc == 3 and seen == [(60.0, 300.0), (120.0, 300.0)] and err.strip() == "warn"
