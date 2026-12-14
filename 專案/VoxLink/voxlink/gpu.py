"""GPU 主機上 ASR 與地端 LLM（Ollama）共用一張卡的規則。

原則：LLM 優先。ASR 只拿「現在空著」的顯存，而且用完馬上還。
- llm-first（預設）：Ollama 有模型載入中 → ASR 走 CPU；GPU 空閒且剩餘顯存夠 → ASR 用 GPU。
- gpu：一律 GPU（ASR 優先，會擠到 LLM）。
- cpu：一律 CPU（完全不碰 GPU）。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path


def add_cuda_dll_dirs() -> None:
    """Windows：pip 裝的 cuBLAS / cuDNN DLL 在 site-packages/nvidia/*/bin，要先加進搜尋路徑。"""
    if sys.platform != "win32":
        return
    dirs = [Path(d) for d in os.environ.get("VOXLINK_CUDA_DLL_DIRS", "").split(os.pathsep) if d]
    for base in map(Path, sys.path):
        if (base / "nvidia").is_dir():
            dirs += list((base / "nvidia").glob("*/bin"))
    for bin_dir in dirs:
        if bin_dir.is_dir():
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


def vram_mib() -> dict | None:
    """整張卡的顯存（MiB）。Windows WDDM 下拿不到單一程序用量，只能看整張卡。"""
    try:
        import pynvml
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        mem = pynvml.nvmlDeviceGetMemoryInfo(h)
        name = pynvml.nvmlDeviceGetName(h)
        return {"name": name if isinstance(name, str) else name.decode(), "total": mem.total >> 20,
                "used": mem.used >> 20, "free": mem.free >> 20}
    except Exception:
        return None


def ollama_loaded(ollama_url: str, timeout: float = 3.0) -> list[dict] | None:
    """Ollama /api/ps：目前載入的模型。None = 連不到 Ollama（視為沒在用）。"""
    try:
        with urllib.request.urlopen(f"{ollama_url.rstrip('/')}/api/ps", timeout=timeout) as r:
            return json.load(r).get("models", [])
    except Exception:
        return None


def choose_device(policy: str, need_mib: int, ollama_url: str) -> tuple[str, str]:
    """回傳 (device, 原因)。"""
    if policy == "cpu":
        return "cpu", "policy=cpu"
    mem = vram_mib()
    if mem is None:
        return "cpu", "沒有 NVIDIA GPU"
    if policy == "gpu":
        return "cuda", "policy=gpu"
    loaded = ollama_loaded(ollama_url)
    if loaded:
        names = ", ".join(m.get("name", "?") for m in loaded)
        return "cpu", f"LLM 使用中（{names}），ASR 讓出 GPU"
    if mem["free"] < need_mib:
        return "cpu", f"GPU 剩 {mem['free']} MiB < 需要 {need_mib} MiB"
    return "cuda", f"GPU 空閒，剩 {mem['free']} MiB"
