"""GPU 主機上 ASR 與地端 LLM（Ollama）共用一張卡的規則。

原則：LLM 優先。ASR 只拿「現在空著」的顯存，而且用完馬上還。
- llm-first（預設）：Ollama 有模型載入中 → ASR 走 CPU；GPU 空閒且剩餘顯存夠 → ASR 用 GPU。
- gpu：一律 GPU（ASR 優先，會擠到 LLM）。
- cpu：一律 CPU（完全不碰 GPU）。
"""
from __future__ import annotations

import contextlib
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


def reserved_by_other(need: str, project: str = "VoxLink") -> dict | None:
    """別的專案的保留時段（專案/Scheduler/保留時段.json）擋住 need（cpu／gpu／network）就回那筆。

    找不到 Scheduler/reservation.py（例如 API 跑在 VM、只拷了 VoxLink）時視為沒有保留。
    """
    path = Path(os.environ.get("SCHEDULER_RESERVATION_PY",
                               Path(__file__).resolve().parents[2] / "Scheduler" / "reservation.py"))
    if not path.exists():
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("omnis_reservation", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
        return mod.blocking(project, need)
    except Exception:
        return None


def choose_device(policy: str, need_mib: int, ollama_url: str) -> tuple[str, str]:
    """回傳 (device, 原因)。device 是 None = 保留時段中，CPU 也不能用，這次不做。"""
    cpu_block = reserved_by_other("cpu")
    gpu_block = reserved_by_other("gpu")
    if cpu_block and (gpu_block or policy == "cpu"):
        return None, f"保留時段：{cpu_block['project']} 使用中，VoxLink 讓路"
    if gpu_block:
        return "cpu", f"保留時段：{gpu_block['project']} 使用 GPU，改用 CPU"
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


@contextlib.contextmanager
def gpu_batch_lock():
    """全主機一次只准一個「自己載模型到 GPU」的批次工作（ComputeQueue/docx/GPU使用規則.md 第 3 節）。

    用檔案鎖：%LOCALAPPDATA%\\ComputeQueue\\gpu-batch.lock（可用 COMPUTEQUEUE_LOCK 改）。
    拿不到不等待，回 False，呼叫端改用 CPU。程序結束時作業系統會自動放鎖。
    """
    default = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ComputeQueue" / "gpu-batch.lock"
    path = Path(os.environ.get("COMPUTEQUEUE_LOCK", default))
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+b")
    got = False
    try:
        try:
            if sys.platform == "win32":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            got = True
        except OSError:
            got = False
        yield got
    finally:
        if got:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()
