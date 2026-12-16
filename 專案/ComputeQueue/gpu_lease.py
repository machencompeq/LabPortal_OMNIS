"""大任務向 GPU 仲裁器（LOCALLLM/host/gpu_gate.py）申請整張顯卡的共用工具。

用法：
    from gpu_lease import gpu_lease
    with gpu_lease("生圖", need_mib=13000, wait_s=600) as lease:
        if lease is None: ...        # 仲裁器沒開：照舊規則（Ollama 有載模型就不上 GPU）
        elif not lease["ok"]: ...    # 等不到顯卡（lease["reason"]）
        else: ...                    # 拿到了：LLM 已卸載並排隊等你，盡量快做完
規則見 ComputeQueue/docx/GPU使用規則.md。租約期間每 20 秒自動續約，離開 with 就歸還。
每做完一段要看 lease["lost"]：True 代表租約已被收回（超時或仲裁器重開），要馬上卸載模型停手。
給 project（例如 "LOCALLLM"）就會先看保留時段；別的專案保留顯卡時回 ok=False，不去借。
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
from pathlib import Path
import urllib.error
import urllib.request

BEAT_S = 20
CONTROL = os.environ.get("GPU_GATE_URL", "http://127.0.0.1:11437")


def _post(path: str, body: dict, timeout: float) -> tuple[int, dict]:
    req = urllib.request.Request(CONTROL + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def gate_status(timeout: float = 3) -> dict | None:
    try:
        with urllib.request.urlopen(CONTROL + "/status", timeout=timeout) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


def _reserved(project: str) -> str:
    """別的專案正保留顯卡就回說明，否則空字串。"""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Scheduler"))
    try:
        import reservation
        r = reservation.blocking(project, "gpu")
        return f"保留時段：{reservation.describe(r)}" if r else ""
    except ImportError:
        return ""
    finally:
        sys.path.pop(0)


@contextlib.contextmanager
def gpu_lease(job: str, need_mib: int, wait_s: float = 600, project: str = ""):
    held = _reserved(project) if project else ""
    if held:
        yield {"ok": False, "reason": held}
        return
    try:
        _, result = _post("/acquire", {"job": job, "need_mib": need_mib, "wait_s": wait_s}, timeout=wait_s + 90)
    except (OSError, ValueError):
        yield None
        return
    if not result.get("ok"):
        yield result
        return
    result["lost"] = False
    stop = threading.Event()

    def beat():
        while not stop.wait(BEAT_S):
            try:
                code, _ = _post("/heartbeat", {"lease": result["lease"]}, timeout=10)
                if code == 410:
                    result["lost"] = True
                    return
            except (OSError, ValueError):
                pass

    threading.Thread(target=beat, daemon=True).start()
    try:
        yield result
    finally:
        stop.set()
        try:
            _post("/release", {"lease": result["lease"]}, timeout=10)
        except (OSError, ValueError):
            pass   # 歸還失敗：仲裁器 90 秒沒心跳會自動收回


@contextlib.contextmanager
def batch_file_lock():
    """全主機的大任務檔案鎖 %LOCALAPPDATA%\\ComputeQueue\\gpu-batch.lock（和 VoxLink 的 gpu_batch_lock 同一把）。

    拿不到不等待，yield False。程序結束時作業系統會自動放鎖。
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
