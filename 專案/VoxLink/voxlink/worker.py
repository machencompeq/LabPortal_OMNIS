"""ASR Worker（跑在 GPU 主機 DESKTOP-UM87FMH，Windows 原生）。

Worker 主動向 VM 上的 VoxLink API 領工作（只需主機 → VM 的 HTTPS），VM 不必連進主機。

    set VOXLINK_API=https://omnis.140-115-82-165.sslip.io/voxlink
    set VOXLINK_WORKER_TOKEN=...（不得寫進 git）
    python -m voxlink.worker

環境變數：
    VOXLINK_GPU_POLICY   llm-first（預設）/ gpu / cpu，見 gpu.py
    VOXLINK_ASR_MODEL    large-v3-turbo（預設）
    VOXLINK_ASR_NEED_MIB GPU 至少要空這麼多才用 GPU，預設 2000（實測 batch 4 峰值約 1.6 GiB）
    VOXLINK_CPU_THREADS  CPU 轉錄用幾個執行緒，預設 8（留核心給 VM）
    VOXLINK_BATCH        批次大小，預設 4（8 快 8% 但多吃 0.6 GiB）
    OLLAMA_URL           http://127.0.0.1:11434
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from .asr import FasterWhisperEngine
from .gpu import choose_device, ollama_loaded, vram_mib

log = logging.getLogger("voxlink.worker")


class Api:
    def __init__(self, base: str, token: str):
        self.base, self.token = base.rstrip("/"), token

    def _req(self, method: str, path: str, body: dict | None = None, timeout: float = 60):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.base}{path}", data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
            "User-Agent": "VoxLink-Worker/0.1"})
        return urllib.request.urlopen(req, timeout=timeout)

    def post(self, path: str, body: dict) -> dict:
        with self._req("POST", path, body) as r:
            return json.load(r)

    def download(self, path: str, dest: Path) -> str:
        digest = hashlib.sha256()
        with self._req("GET", path, timeout=600) as r, dest.open("wb") as fh:
            while chunk := r.read(1 << 20):
                digest.update(chunk)
                fh.write(chunk)
        return digest.hexdigest()


def run_once(api: Api, engine, worker_id: str, policy: str, need_mib: int, ollama_url: str) -> bool:
    """領一個工作做完。回傳 True = 有做事。"""
    device, reason = choose_device(policy, need_mib, ollama_url)
    job = api.post("/api/v1/worker/claim", {"worker_id": worker_id,
                                            "info": {"device": device, "reason": reason, "vram": vram_mib()}})["job"]
    if not job:
        return False
    jid = job["id"]
    log.info("工作 %s：%s（%s）", jid, device, reason)
    with tempfile.TemporaryDirectory(prefix="voxlink-") as tmp:
        audio = Path(tmp) / f"audio.{job['audio_ext']}"
        try:
            sha = api.download(f"/api/v1/worker/jobs/{jid}/audio?worker_id={worker_id}", audio)
            if sha != job["audio_sha256"]:
                raise RuntimeError("音檔雜湊不符")
            try:
                result = engine.transcribe(str(audio), device, job.get("language") or "zh")
            except RuntimeError as exc:
                if device != "cuda" or "out of memory" not in str(exc).lower():
                    raise
                log.warning("GPU 顯存不足，改用 CPU：%s", exc)
                result = engine.transcribe(str(audio), "cpu", job.get("language") or "zh")
            api.post(f"/api/v1/worker/jobs/{jid}/result", {
                "worker_id": worker_id, "segments": result.segments, "language": result.language,
                "model": result.model, "device": result.device, "duration_s": result.duration_s})
            log.info("工作 %s 完成：音長 %.0f 秒，花 %.0f 秒（RTF %.3f）", jid, result.duration_s, result.seconds,
                     result.seconds / max(result.duration_s, 1))
        except Exception as exc:
            log.exception("工作 %s 失敗", jid)
            retryable = not isinstance(exc, urllib.error.HTTPError) or exc.code >= 500
            try:
                api.post(f"/api/v1/worker/jobs/{jid}/fail",
                         {"worker_id": worker_id, "error": f"{type(exc).__name__}: {exc}"[:2000], "retryable": retryable})
            except Exception:
                log.exception("回報失敗也失敗了；租約到期後 API 會把工作放回佇列")
    if device == "cuda":
        squeezed = [m for m in (ollama_loaded(ollama_url) or []) if m.get("size_vram", 0) < m.get("size", 0)]
        if squeezed:
            log.warning("ASR 用 GPU 期間 LLM 被載入且沒全放進 GPU：%s。Ollama 卸載後再載入就會恢復。",
                        ", ".join(m.get("name", "?") for m in squeezed))
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    base, token = os.environ.get("VOXLINK_API", ""), os.environ.get("VOXLINK_WORKER_TOKEN", "")
    if not base or not token:
        raise SystemExit("需要 VOXLINK_API 與 VOXLINK_WORKER_TOKEN")
    api = Api(base, token)
    engine = FasterWhisperEngine(os.environ.get("VOXLINK_ASR_MODEL", "large-v3-turbo"),
                                 int(os.environ.get("VOXLINK_CPU_THREADS", "8")),
                                 int(os.environ.get("VOXLINK_BATCH", "4")))
    worker_id = os.environ.get("VOXLINK_WORKER_ID", socket.gethostname())
    policy = os.environ.get("VOXLINK_GPU_POLICY", "llm-first")
    need = int(os.environ.get("VOXLINK_ASR_NEED_MIB", "2000"))
    ollama = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    poll = float(os.environ.get("VOXLINK_POLL_S", "20"))
    log.info("Worker %s 啟動，GPU 政策 %s，模型 %s", worker_id, policy, engine.model_name)
    while True:
        try:
            busy = run_once(api, engine, worker_id, policy, need, ollama)
        except Exception:
            log.exception("連不到 API，稍後重試")
            busy = False
        if not busy:
            time.sleep(poll)


if __name__ == "__main__":
    main()
