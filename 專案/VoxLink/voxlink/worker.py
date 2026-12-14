"""ASR Worker（跑在 GPU 主機 DESKTOP-UM87FMH，Windows 原生）。

Worker 主動向 VM 上的 VoxLink API 領工作（只需主機 → VM 的 HTTPS），VM 不必連進主機。

    set VOXLINK_API=https://omnis.140-115-82-165.sslip.io/voxlink
    set VOXLINK_WORKER_TOKEN=...（不得寫進 git）
    python -m voxlink.worker

環境變數：
    VOXLINK_GPU_POLICY   llm-first（預設）/ gpu / cpu，見 gpu.py
    VOXLINK_ASR_ENGINE   qwen3-asr（預設，GPU 定稿）/ faster-whisper
    VOXLINK_QWEN_PYTHON  .venv-qwen 的 python.exe（預設 VoxLink/.venv-qwen/Scripts/python.exe；不存在就用 Whisper）
    VOXLINK_ASR_MODEL    Whisper 模型，預設 large-v3-turbo（Qwen 的 CPU 備援也用它）
    VOXLINK_ASR_NEED_MIB GPU 至少要空這麼多才用 GPU；Qwen 預設見 QWEN_NEED_MIB，Whisper 預設 2000
    VOXLINK_CPU_THREADS  CPU 轉錄用幾個執行緒，預設 8（留核心給 VM）
    VOXLINK_BATCH        批次大小，預設 4（8 快 8% 但多吃 0.6 GiB）
    VOXLINK_LIVE_MODEL   即時預覽正式段落的模型，預設 small（CPU 上一次約 1.2 秒，不論音訊長短）
    VOXLINK_LIVE_DEVICE  即時預覽用 cpu（預設，LLM 優先、完全不碰 GPU）或 cuda
    VOXLINK_LIVE_THREADS 即時預覽 CPU 執行緒，預設 4
    VOXLINK_LIVE_PARTIAL 1（預設）= 還沒切段的那一小段也先轉成暫定文字；0 = 關掉（省 CPU）
    VOXLINK_LIVE_PARTIAL_MODEL 暫定文字用的模型，預設 base（快）；設成和 VOXLINK_LIVE_MODEL 一樣則只載入一個模型
    OLLAMA_URL           http://127.0.0.1:11434
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .asr import FasterWhisperEngine, QwenAsrEngine
from .gpu import choose_device, ollama_loaded, reserved_by_other, vram_mib

log = logging.getLogger("voxlink.worker")
QWEN_NEED_MIB = 9000  # 實測 40 分鐘峰值 7.7 GB，留 1.3 GB 餘裕


class Api:
    def __init__(self, base: str, token: str):
        self.base, self.token = base.rstrip("/"), token
        self._local = threading.local()

    def _keep(self, method: str, path: str, body: dict | None, timeout: float) -> bytes:
        """即時預覽專用：同一執行緒重用同一條連線（keep-alive），每次請求省掉連線與 TLS 交握（實測約 0.1 秒）。

        只給可以安全重送的請求用（讀取、暫定文字覆蓋、預覽段落有 from_sample 檢查）；舊連線被關掉時換新連線重送一次。
        """
        import http.client
        import io
        from urllib.parse import urlsplit
        u = urlsplit(self.base)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
                   "User-Agent": "VoxLink-Worker/0.1"}
        for attempt in (0, 1):
            conn = getattr(self._local, "conn", None)
            fresh = conn is None
            if fresh:
                cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
                conn = self._local.conn = cls(u.hostname, u.port, timeout=timeout)
            conn.timeout = timeout
            if conn.sock:
                conn.sock.settimeout(timeout)
            try:
                conn.request(method, u.path + path, body=data, headers=headers)
                r = conn.getresponse()
                payload = r.read()
            except (http.client.HTTPException, OSError):
                conn.close()
                self._local.conn = None
                if fresh or attempt:
                    raise
                continue
            if r.will_close:
                conn.close()
                self._local.conn = None
            if r.status >= 400:
                raise urllib.error.HTTPError(self.base + path, r.status, r.reason, r.headers, io.BytesIO(payload))
            expected = r.headers.get("Content-Length")
            if expected is not None and int(expected) != len(payload):
                raise ConnectionError(f"只收到 {len(payload)}／{expected} bytes")
            return payload
        raise AssertionError("unreachable")

    def _req(self, method: str, path: str, body: dict | None = None, timeout: float = 60):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.base}{path}", data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
            "User-Agent": "VoxLink-Worker/0.1"})
        return urllib.request.urlopen(req, timeout=timeout)

    def post(self, path: str, body: dict, timeout: float = 60, keep: bool = False) -> dict:
        if keep:
            return json.loads(self._keep("POST", path, body, timeout))
        with self._req("POST", path, body, timeout=timeout) as r:
            return json.load(r)

    def get_json(self, path: str, timeout: float = 60, keep: bool = False) -> dict:
        if keep:
            return json.loads(self._keep("GET", path, None, timeout))
        with self._req("GET", path, timeout=timeout) as r:
            return json.load(r)

    def get_bytes(self, path: str, attempts: int = 3, keep: bool = False) -> bytes:
        """連線被重置或卡住時重試，並核對長度。
        本機實測：Norton 360 開著時，127.0.0.1 上 256 KB 以上的 HTTP 回應偶爾在約 19 秒後被重置（連 python -m http.server 也會），
        所以逾時設短（8 秒；60 秒音訊約 1.9 MB，區網不到 1 秒）。"""
        for i in range(attempts):
            try:
                if keep:
                    return self._keep("GET", path, None, 8)
                with self._req("GET", path, timeout=8) as r:
                    data = r.read()
                    expected = r.headers.get("Content-Length")
                    if expected is not None and int(expected) != len(data):
                        raise ConnectionError(f"只收到 {len(data)}／{expected} bytes")
                    return data
            except (ConnectionError, OSError) as exc:
                if isinstance(exc, urllib.error.HTTPError) or i == attempts - 1:
                    raise
                time.sleep(0.3 * (i + 1))
        raise AssertionError("unreachable")

    def download(self, path: str, dest: Path) -> str:
        digest = hashlib.sha256()
        with self._req("GET", path, timeout=600) as r, dest.open("wb") as fh:
            while chunk := r.read(1 << 20):
                digest.update(chunk)
                fh.write(chunk)
        return digest.hexdigest()


RATE = 16000


def quiet_cut(audio, tail_s: float = 2.0, win_s: float = 0.3) -> int:
    """在最後 tail_s 秒裡找最安靜的 0.3 秒，從那裡切，避免把一個字切成兩半。"""
    import numpy as np
    n, win = len(audio), int(win_s * RATE)
    lo = max(0, n - int(tail_s * RATE))
    if n - lo < win * 2:
        return n
    energy = np.convolve(audio[lo:] ** 2, np.ones(win), mode="valid")
    return lo + int(np.argmin(energy)) + win // 2


class LiveTranscriber(threading.Thread):
    """即時預覽：輪詢 API 上正在錄的課。預設 CPU，GPU 留給 LLM。

    - 每累積約 12 秒，在安靜處切開、用 small 轉成正式預覽段落（commit）；這一輪約 1.3～2.5 秒，暫定文字會停一下，
      所以不切太勤（原本 8 秒）。
    - 中間每有新音訊，就把還沒 commit 的那一小段整段重轉，當暫定文字（partial）送給網頁；
      Whisper 不論音訊長短都補到 30 秒算：small 在 CPU 一次約 1.1～1.3 秒，base 約 0.4 秒，
      所以暫定文字用 base（字錯較多，但十幾秒內就會被 small 的正式段落取代）。
    """

    def __init__(self, api: Api, model: str = "small", device: str = "cpu", threads: int = 4,
                 chunk_s: float = 12.0, poll_s: float = 1.0, idle_release_s: float = 300,
                 partial: bool = True, min_partial_s: float = 0.5, live_poll_s: float = 0.15,
                 partial_model: str = "base"):
        super().__init__(name="live", daemon=True)
        self.api, self.model_name, self.device, self.threads = api, model, device, threads
        self.chunk, self.poll, self.idle_release = int(chunk_s * RATE), poll_s, idle_release_s
        self.partial, self.min_partial, self.live_poll = partial, int(min_partial_s * RATE), live_poll_s
        self.partial_model = partial_model
        self._models: dict = {}
        self.active = False          # 有課正在錄 → 主迴圈暫停 CPU 定稿，避免搶 CPU 讓預覽延遲
        self._model, self._last_used, self._prev = None, 0.0, {}
        self._partial_at: dict[int, int] = {}     # 每段錄音上次做暫定文字時收到幾個樣本
        self._buf: dict[int, tuple[int, bytearray]] = {}   # 每段錄音還沒 commit 的音訊（起點樣本, PCM）

    def _audio(self, sid: int, done: int, upto: int):
        """[done, upto) 的音訊。已抓過的留在記憶體，只下載新的部分，每次最多 4 秒（128 KB）。

        2026-12-15 實測：主機上的防毒會攔住較大的 application/octet-stream 回應，
        整段重抓 8～30 秒音訊時曾卡 8～30 秒（逾時重試），即時預覽因此延遲十幾秒。
        """
        import numpy as np
        start, buf = self._buf.get(sid, (done, bytearray()))
        if not start <= done <= start + len(buf) // 2:
            start, buf = done, bytearray()
        else:
            del buf[:(done - start) * 2]
            start = done
        have = start + len(buf) // 2
        while have < upto:
            n = min(upto - have, 4 * RATE)
            raw = self.api.get_bytes(f"/api/v1/worker/live/{sid}/audio?start={have}&max_samples={n}", keep=True)
            if not raw:
                break
            buf += raw
            have += len(raw) // 2
        self._buf[sid] = (start, buf)
        return np.frombuffer(bytes(buf[:(min(upto, have) - start) * 2]), dtype=np.int16).astype(np.float32) / 32768

    def _load(self, name: str):
        from .gpu import add_cuda_dll_dirs
        if name not in self._models:
            add_cuda_dll_dirs()
            from faster_whisper import WhisperModel
            compute = "int8_float16" if self.device == "cuda" else "int8"
            self._models[name] = WhisperModel(name, device=self.device, compute_type=compute, cpu_threads=self.threads)
            log.info("即時預覽模型已載入：%s／%s", name, self.device)
        return self._models[name]

    def _transcribe(self, audio, offset: float, prompt: str, fast: bool = False) -> list[dict]:
        """fast=True：暫定文字用較小的模型（預設 base，一次約 0.4 秒）；正式預覽段落用 small（約 1.2 秒）。"""
        from .asr import PROMPT, to_traditional
        model = self._load(self.partial_model if fast and self.partial_model else self.model_name)
        self._model = model
        # temperature 固定 0、限制輸出長度：預覽不做「重複就換溫度重解」，否則一段 7 秒音訊實測可拖到 17 秒
        seconds = len(audio) / RATE
        segs, _ = model.transcribe(audio, language="zh", beam_size=1, vad_filter=True, temperature=0.0,
                                   max_new_tokens=min(224, int(seconds * 9) + 16),
                                   initial_prompt=(PROMPT + prompt)[-100:], condition_on_previous_text=False)
        self._last_used = time.monotonic()
        return [{"start": round(offset + s.start, 2), "end": round(offset + s.end, 2),
                 "text": to_traditional(s.text.strip())} for s in segs if s.text.strip()]

    def step(self) -> bool:
        import numpy as np
        # 即時預覽的請求逾時設短：主機連 VM 偶爾連不上（WinError 10060），卡 60 秒預覽就斷很久
        sessions = self.api.get_json("/api/v1/worker/live", timeout=5, keep=True)["sessions"]
        self.active = any(s["live_status"] == "live" for s in sessions)
        if sessions and reserved_by_other("cpu"):
            return False      # 別的專案的保留時段：預覽先停，音訊照收，下課後定稿一樣會做
        if not sessions and self._models and time.monotonic() - self._last_used > self.idle_release:
            self._model, self._models = None, {}
            log.info("即時預覽閒置，釋放模型")
        did = False
        for sid in [k for k in self._buf if k not in {s["id"] for s in sessions}]:
            self._buf.pop(sid, None)
            self._partial_at.pop(sid, None)
        for sess in sessions:
            sid, done = sess["id"], sess["done_samples"]
            avail, ended = sess["samples"] - done, sess["live_status"] == "ended"
            if avail <= 0:
                continue
            if not ended and avail < self.chunk:
                if self.partial and avail >= self.min_partial and sess["samples"] > self._partial_at.get(sid, 0):
                    did = self._post_partial(sid, done, avail) or did
                continue
            take = min(avail, 30 * RATE)
            audio = self._audio(sid, done, done + take)
            cut = len(audio) if ended and take == avail else quiet_cut(audio)
            segments = self._transcribe(audio[:cut], done / RATE, self._prev.get(sid, ""))
            if segments:
                self._prev[sid] = "".join(s["text"] for s in segments)[-100:]
            try:
                self.api.post(f"/api/v1/worker/live/{sid}/segments",
                              {"from_sample": done, "to_sample": done + cut, "segments": segments}, timeout=10, keep=True)
            except urllib.error.HTTPError as exc:
                if exc.code != 409:      # 409 = 別的 worker 已處理過這段
                    raise
            did = True
        return did

    def _post_partial(self, sid: int, done: int, avail: int) -> bool:
        audio = self._audio(sid, done, done + avail)
        if not len(audio):
            return False
        segments = self._transcribe(audio, done / RATE, self._prev.get(sid, ""), fast=True)
        self._partial_at[sid] = done + len(audio)
        try:
            self.api.post(f"/api/v1/worker/live/{sid}/partial", {
                "from_sample": done, "to_sample": done + len(audio), "text": "".join(s["text"] for s in segments)},
                timeout=5, keep=True)
        except urllib.error.HTTPError as exc:
            if exc.code != 409:      # 409 = 這段剛被 commit 掉，下一輪重算
                raise
        return True

    def run(self) -> None:
        while True:
            try:
                busy = self.step()
            except Exception:
                log.exception("即時轉錄失敗，稍後重試")
                busy = False
            if not busy:
                time.sleep(self.live_poll if self.active else self.poll)


def progress_reporter(api: Api, jid: int, worker_id: str, every_s: float = 15.0):
    """回傳 progress(done_s, total_s)：最多每 15 秒送一次給 API（轉錄紀錄與佇列頁的進度）。送失敗不影響轉錄。"""
    last = [0.0]

    def report(done_s: float, total_s: float) -> None:
        now = time.monotonic()
        if now - last[0] < every_s:
            return
        last[0] = now
        try:
            api.post(f"/api/v1/worker/jobs/{jid}/progress",
                     {"worker_id": worker_id, "done_s": float(done_s), "total_s": float(total_s)})
        except Exception:
            log.warning("回報工作 %s 進度失敗（不影響轉錄）", jid)
    return report


def run_once(api: Api, engine, worker_id: str, policy: str, need_mib: int, ollama_url: str,
             live_active=lambda: False) -> bool:
    """領一個工作做完。回傳 True = 有做事。"""
    device, reason = choose_device(policy, need_mib, ollama_url)
    wait = None
    if device is None:
        wait = reason         # 別的專案的保留時段，連 CPU 都要讓
    elif device == "cpu" and live_active():
        wait = "上課即時轉錄中，CPU 定稿等下課再做"
    if wait:
        try:                  # 讓佇列頁知道 worker 活著、為什麼在等
            api.post("/api/v1/worker/heartbeat", {"worker_id": worker_id, "state": "waiting", "reason": wait,
                                                  "info": {"device": device or ""}})
        except Exception:
            pass
        return False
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
            report = progress_reporter(api, jid, worker_id)
            try:
                result = engine.transcribe(str(audio), device, job.get("language") or "zh", job.get("context", ""),
                                           progress=report)
            except RuntimeError as exc:
                if device != "cuda" or "out of memory" not in str(exc).lower():
                    raise
                log.warning("GPU 顯存不足，改用 CPU：%s", exc)
                result = engine.transcribe(str(audio), "cpu", job.get("language") or "zh", job.get("context", ""),
                                           progress=report)
            api.post(f"/api/v1/worker/jobs/{jid}/result", {
                "worker_id": worker_id, "segments": result.segments, "language": result.language,
                "model": result.model, "device": result.device, "duration_s": result.duration_s,
                "seconds": round(result.seconds, 1)})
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
    ollama = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    whisper = FasterWhisperEngine(os.environ.get("VOXLINK_ASR_MODEL", "large-v3-turbo"),
                                  int(os.environ.get("VOXLINK_CPU_THREADS", "8")),
                                  int(os.environ.get("VOXLINK_BATCH", "4")))
    qwen_py = Path(os.environ.get("VOXLINK_QWEN_PYTHON",
                                  Path(__file__).resolve().parents[1] / ".venv-qwen" / "Scripts" / "python.exe"))
    engine = whisper
    if os.environ.get("VOXLINK_ASR_ENGINE", "qwen3-asr") == "qwen3-asr":
        if qwen_py.exists():
            engine = QwenAsrEngine(str(qwen_py), whisper, ollama)
        else:
            log.warning("找不到 %s，定稿改用 Whisper", qwen_py)
    worker_id = os.environ.get("VOXLINK_WORKER_ID", socket.gethostname())
    policy = os.environ.get("VOXLINK_GPU_POLICY", "llm-first")
    need = int(os.environ.get("VOXLINK_ASR_NEED_MIB", QWEN_NEED_MIB if engine is not whisper else 2000))
    poll = float(os.environ.get("VOXLINK_POLL_S", "20"))
    live = LiveTranscriber(api, os.environ.get("VOXLINK_LIVE_MODEL", "small"),
                           os.environ.get("VOXLINK_LIVE_DEVICE", "cpu"), int(os.environ.get("VOXLINK_LIVE_THREADS", "4")),
                           partial=os.environ.get("VOXLINK_LIVE_PARTIAL", "1") == "1",
                           partial_model=os.environ.get("VOXLINK_LIVE_PARTIAL_MODEL", "base"))
    live.start()
    log.info("Worker %s 啟動，GPU 政策 %s，定稿模型 %s，即時預覽 %s／%s", worker_id, policy, engine.model_name,
             live.model_name, live.device)
    while True:
        try:
            busy = run_once(api, engine, worker_id, policy, need, ollama, lambda: live.active)
        except Exception:
            log.exception("連不到 API，稍後重試")
            busy = False
        if not busy:
            time.sleep(poll)


if __name__ == "__main__":
    main()
