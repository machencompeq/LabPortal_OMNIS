"""大任務向 GPU 仲裁器（LOCALLLM/host/gpu_gate.py）申請整張顯卡的共用工具。

用法：
    from gpu_lease import gpu_lease
    with gpu_lease("生圖", need_mib=13000, wait_s=600) as lease:
        if lease is None: ...        # 仲裁器沒開：照舊規則（Ollama 有載模型就不上 GPU）
        elif not lease["ok"]: ...    # 等不到顯卡（lease["reason"]）
        else: ...                    # 拿到了：LLM 已卸載並排隊等你，盡量快做完
規則見 ComputeQueue/docx/GPU使用規則.md。租約期間每 20 秒自動續約，離開 with 就歸還。
"""
from __future__ import annotations

import contextlib
import json
import os
import threading
import urllib.error
import urllib.request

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


@contextlib.contextmanager
def gpu_lease(job: str, need_mib: int, wait_s: float = 600):
    try:
        _, result = _post("/acquire", {"job": job, "need_mib": need_mib, "wait_s": wait_s}, timeout=wait_s + 90)
    except (OSError, ValueError):
        yield None
        return
    if not result.get("ok"):
        yield result
        return
    stop = threading.Event()

    def beat():
        while not stop.wait(20):
            try:
                _post("/heartbeat", {"lease": result["lease"]}, timeout=10)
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
