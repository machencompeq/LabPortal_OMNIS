"""GPU 仲裁器：擋在 Ollama 前面，讓「大任務」（生圖、VoxLink 定稿轉錄）跑的時候 LLM 退讓。

規則（2026-12-15 負責人決定，取代「LLM 永遠優先」）：
- 大任務向控制埠申請顯卡（POST /acquire）。仲裁器先暫停放行新的 LLM 生成請求，
  等正在生成的請求做完，卸載 Ollama 的模型，確認顯存夠了才發租約（lease）給大任務。
- 租約期間 LLM 生成請求排隊等；串流請求先回 200 並每 10 秒送一行 SSE 註解（": ..."）當心跳，
  讓 NPM（read timeout 600 秒）和瀏覽器不會斷。等太久（HOLD_MAX_S）就回「顯卡忙」錯誤。
- 大任務做完 POST /release；當掉沒續約（HEARTBEAT_TTL_S 沒心跳）會自動收回；單次租約最長 LEASE_MAX_S。
- 同一時間只有一張租約，申請照先來後到排隊。

埠：
- 127.0.0.1:11436  代理 → Ollama 127.0.0.1:11434（反向 SSH 通道接這裡，不再直接接 Ollama）
                   例外：GET /gate/status 由仲裁器自己回答（唯讀狀態，不含租約 ID），給 OMNIS 後台
- 127.0.0.1:11437  控制（/acquire /heartbeat /release /status），只給本機，通道不轉這個埠

只用標準函式庫，主機的 Python 3.12 直接跑：python gpu_gate.py
"""
from __future__ import annotations

import http.client
import json
import os
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OLLAMA = os.environ.get("GATE_OLLAMA", "127.0.0.1:11434")
# /v1/images/ 開頭的請求轉給地端生圖服務（LOCALLLM/imagegen/server.py）。它自己向本仲裁器申請租約，
# 所以這裡不算 LLM 生成、不擋。
IMAGES = os.environ.get("GATE_IMAGES", "127.0.0.1:11438")
IMAGES_PREFIX = "/v1/images/"
# 代理埠上由仲裁器自己回答的唯讀狀態（給 OMNIS 後台；不含租約 ID）
STATUS_PATH = "/gate/status"
PROXY_PORT = int(os.environ.get("GATE_PROXY_PORT", "11436"))
CONTROL_PORT = int(os.environ.get("GATE_CONTROL_PORT", "11437"))
HOLD_MAX_S = float(os.environ.get("GATE_HOLD_MAX_S", "540"))        # 比 NPM 的 600 秒短
HEARTBEAT_S = float(os.environ.get("GATE_HEARTBEAT_S", "10"))
HEARTBEAT_TTL_S = float(os.environ.get("GATE_HEARTBEAT_TTL_S", "90"))
LEASE_MAX_S = float(os.environ.get("GATE_LEASE_MAX_S", "3600"))
VRAM_WAIT_S = float(os.environ.get("GATE_VRAM_WAIT_S", "30"))
GEN_PATHS = {"/v1/chat/completions", "/v1/completions", "/v1/embeddings", "/v1/responses",
             "/api/chat", "/api/generate", "/api/embed", "/api/embeddings"}
HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "proxy-connection", "upgrade", "te"}


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%dT%H:%M:%S"), msg, flush=True)


def vram_free_mib() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, check=True).stdout
        return int(out.split()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


class Gate:
    def __init__(self, ollama: str = OLLAMA, vram=vram_free_mib, images: str = IMAGES):
        self.ollama = ollama
        self.images = images
        self.vram = vram
        self.cond = threading.Condition()
        self.inflight = 0          # 正在生成的 LLM 請求
        self.queue: list[object] = []   # 被擋著排隊的 LLM 請求，先來的在前
        self.lease: dict | None = None
        self.pending: list[dict] = []   # 排隊中的大任務申請（先來後到）

    @property
    def waiting(self) -> int:
        return len(self.queue)

    # ── 狀態 ──
    def blocked(self) -> bool:
        return self.lease is not None or bool(self.pending)

    def holder(self) -> str:
        if self.lease:
            return self.lease["job"]
        return self.pending[0]["job"] if self.pending else ""

    def status(self) -> dict:
        with self.cond:
            lease = dict(self.lease) if self.lease else None
            if lease:
                lease["held_s"] = round(time.monotonic() - lease["began"])
                lease.pop("beat", None)
                lease.pop("began", None)
            return {"lease": lease, "pending": [p["job"] for p in self.pending], "llm_inflight": self.inflight,
                    "llm_waiting": self.waiting, "ollama_loaded": self.ollama_loaded(), "vram_free_mib": self.vram()}

    def public_status(self) -> dict:
        """給代理埠 GET /gate/status 的唯讀狀態（OMNIS 後台讀這個）。

        與控制埠 /status 同一份資料，但拿掉租約 ID（拿到 ID 就能續約或歸還，屬於敏感值）
        與心跳時間戳；排隊項目只留名稱、需要的 MiB 與已等秒數。
        """
        now = time.monotonic()      # began／beat／asked 都是 monotonic（since 是牆上時間，只給人看）
        with self.cond:
            lease = ({"job": self.lease["job"], "need_mib": self.lease["need_mib"],
                      "held_s": round(now - self.lease["began"]), "beat_age_s": round(now - self.lease["beat"])}
                     if self.lease else None)
            pending = [{"job": p["job"], "need_mib": p["need_mib"], "waited_s": round(now - p["asked"])}
                       for p in self.pending]
            inflight, waiting = self.inflight, self.waiting
        # 查 Ollama 與 nvidia-smi 可能要幾秒，不要抱著鎖
        return {"schema_version": 1, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "lease": lease,
                "pending": pending, "llm_inflight": inflight, "llm_waiting": waiting,
                "ollama_loaded": self.ollama_loaded(), "vram_free_mib": self.vram()}

    # ── 對 Ollama ──
    def _ollama(self, method: str, path: str, body: dict | None = None, timeout: float = 30):
        conn = http.client.HTTPConnection(self.ollama, timeout=timeout)
        try:
            data = json.dumps(body).encode() if body is not None else None
            conn.request(method, path, body=data, headers={"Host": self.ollama, "Content-Type": "application/json"})
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def ollama_loaded(self) -> list[str] | None:
        try:
            status, raw = self._ollama("GET", "/api/ps", timeout=5)
            return [m.get("name", "?") for m in json.loads(raw).get("models", [])] if status == 200 else None
        except (OSError, ValueError):
            return None

    def unload_all(self) -> list[str]:
        names = self.ollama_loaded() or []
        for name in names:
            try:
                self._ollama("POST", "/api/generate", {"model": name, "keep_alive": 0}, timeout=60)
            except OSError:
                pass
        deadline = time.monotonic() + 30
        while names and time.monotonic() < deadline and (self.ollama_loaded() or []):
            time.sleep(0.5)
        return names

    # ── 大任務租約 ──
    def acquire(self, job: str, need_mib: int, wait_s: float) -> dict:
        ticket = {"id": uuid.uuid4().hex, "job": job[:60] or "?", "need_mib": int(need_mib), "asked": time.monotonic()}
        deadline = time.monotonic() + max(0.0, wait_s)
        with self.cond:
            self.pending.append(ticket)
            self.cond.notify_all()
            log(f"申請 {ticket['job']}（{need_mib} MiB），排第 {len(self.pending)} 位")
            # 輪到我：前面沒人、沒有租約、LLM 生成都做完
            while not (self.pending[0] is ticket and self.lease is None and self.inflight == 0):
                left = deadline - time.monotonic()
                if left <= 0:
                    self.pending.remove(ticket)
                    self.cond.notify_all()
                    reason = f"等不到顯卡（{self.holder() or 'LLM 生成中'}）"
                    log(f"{ticket['job']} {reason}")
                    return {"ok": False, "reason": reason}
                self.cond.wait(min(left, 1.0))
        # 這時新的 LLM 請求都被擋著（pending 不空），卸載模型、等顯存
        try:
            unloaded = self.unload_all()
            free = self.vram()
            vram_deadline = time.monotonic() + VRAM_WAIT_S
            while free is not None and free < ticket["need_mib"] and time.monotonic() < vram_deadline:
                time.sleep(1)
                free = self.vram()
        except Exception as exc:
            # 這裡出錯一定要把號碼牌收回，不然 LLM 會永遠被擋著
            with self.cond:
                self.pending.remove(ticket)
                self.cond.notify_all()
            log(f"{ticket['job']} 準備顯卡時出錯：{exc!r}")
            return {"ok": False, "reason": "準備顯卡時出錯，請稍後再試"}
        with self.cond:
            self.pending.remove(ticket)
            if free is not None and free < ticket["need_mib"]:
                self.cond.notify_all()
                reason = f"顯存不夠：剩 {free} MiB < 需要 {ticket['need_mib']} MiB"
                log(f"{ticket['job']} {reason}")
                return {"ok": False, "reason": reason}
            now = time.monotonic()
            self.lease = {"id": ticket["id"], "job": ticket["job"], "need_mib": ticket["need_mib"],
                          "since": time.time(), "began": now, "beat": now}
            self.cond.notify_all()
        log(f"租約給 {ticket['job']}：卸載 {unloaded or '無'}，剩 {free} MiB，等了 {round(now - ticket['asked'])} 秒")
        return {"ok": True, "lease": ticket["id"], "unloaded": unloaded, "vram_free_mib": free,
                "waited_s": round(now - ticket["asked"], 1), "heartbeat_ttl_s": HEARTBEAT_TTL_S}

    def heartbeat(self, lease_id: str) -> bool:
        with self.cond:
            if self.lease and self.lease["id"] == lease_id:
                self.lease["beat"] = time.monotonic()
                return True
            return False

    def release(self, lease_id: str, why: str = "做完") -> bool:
        with self.cond:
            if not self.lease or self.lease["id"] != lease_id:
                return False
            log(f"收回 {self.lease['job']} 的租約（{why}，用了 {round(time.monotonic() - self.lease['began'])} 秒）")
            self.lease = None
            self.cond.notify_all()
            return True

    def reap(self) -> None:
        """心跳過期或用太久的租約自動收回（大任務當掉時不讓 LLM 永遠卡住）。"""
        with self.cond:
            lease = self.lease
            if not lease:
                return
            now = time.monotonic()       # 不用時鐘：電腦校時不能讓租約提早或永遠不到期
            if now - lease["beat"] > HEARTBEAT_TTL_S:
                self.release(lease["id"], "心跳逾時")      # Condition 的鎖可以重入，判斷和收回要一氣呵成
            elif now - lease["began"] > LEASE_MAX_S:
                self.release(lease["id"], "超過單次上限")

    # ── LLM 請求放行 ──
    def admit(self, on_wait=None) -> bool:
        """擋著就等；回 False 表示等太久。on_wait(holder, position) 每 HEARTBEAT_S 叫一次（送心跳用）。"""
        deadline = time.monotonic() + HOLD_MAX_S
        with self.cond:
            if self.blocked():
                me = object()
                self.queue.append(me)
                try:
                    while self.blocked():
                        left = deadline - time.monotonic()
                        if left <= 0:
                            return False
                        if on_wait:
                            holder, pos = self.holder(), self.queue.index(me) + 1
                            self.cond.release()
                            try:
                                on_wait(holder, pos)
                            finally:
                                self.cond.acquire()
                        self.cond.wait(min(left, HEARTBEAT_S))
                finally:
                    self.queue.remove(me)
            self.inflight += 1
            return True

    def done(self) -> None:
        with self.cond:
            self.inflight -= 1
            self.cond.notify_all()


def make_proxy_handler(gate: Gate):
    class Proxy(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # 不記每個請求（避免提示詞進 log）
            pass

        def _body(self) -> bytes:
            if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                parts = []
                while True:
                    size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                    if size == 0:
                        self.rfile.readline()
                        break
                    parts.append(self.rfile.read(size))
                    self.rfile.readline()
                return b"".join(parts)
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))

        def _send_json(self, code: int, obj: dict, extra: dict | None = None) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _handle(self) -> None:
            body = self._body() if self.command in ("POST", "PUT", "PATCH") else None
            path = self.path.split("?", 1)[0]
            if path == STATUS_PATH:
                # 仲裁器自己回答，不轉給 Ollama；只開放 GET（唯讀）
                if self.command == "GET":
                    self._send_json(200, gate.public_status(), {"Cache-Control": "no-store"})
                else:
                    self._send_json(405, {"error": {"message": "只能 GET", "type": "method_not_allowed"}},
                                    {"Allow": "GET"})
                self.close_connection = True
                return
            upstream = gate.images if path.startswith(IMAGES_PREFIX) else gate.ollama
            is_gen = path in GEN_PATHS
            stream = False
            if is_gen and body:
                try:
                    payload = json.loads(body)
                    stream = bool(payload.get("stream", path in ("/api/chat", "/api/generate")))
                except ValueError:
                    pass
            sse_open = False   # 已先回 200 + event-stream（排隊時送心跳）

            def on_wait(holder: str, position: int) -> None:
                nonlocal sse_open
                if not stream:
                    return
                if not sse_open:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    sse_open = True
                note = json.dumps({"holder": holder, "position": position}, ensure_ascii=False)
                self.wfile.write(f": omnis-gpu-wait {note}\n\n".encode())
                self.wfile.flush()

            if is_gen and not gate.admit(on_wait):
                msg = f"顯卡忙：{gate.holder() or '大任務'}執行中，請稍後再試"
                if sse_open:
                    err = json.dumps({"error": {"message": msg, "type": "gpu_busy"}}, ensure_ascii=False)
                    self.wfile.write(f"data: {err}\n\ndata: [DONE]\n\n".encode())
                else:
                    self._send_json(503, {"error": {"message": msg, "type": "gpu_busy"}}, {"Retry-After": "60"})
                self.close_connection = True
                return
            try:
                conn = http.client.HTTPConnection(upstream, timeout=None)
                headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
                # Ollama 只收 localhost 的 Host（防 DNS rebinding）；VM 內部容器直連時 Host 是容器名，改成上游位址
                headers = {k: v for k, v in headers.items() if k.lower() != "host"}
                headers["Host"] = upstream
                if body is not None:
                    headers["Content-Length"] = str(len(body))
                conn.request(self.command, self.path, body=body, headers=headers)
                resp = conn.getresponse()
                if sse_open:
                    if resp.status != 200:
                        detail = resp.read()[:500].decode("utf-8", "replace")
                        err = json.dumps({"error": {"message": detail, "type": "upstream"}}, ensure_ascii=False)
                        self.wfile.write(f"data: {err}\n\ndata: [DONE]\n\n".encode())
                        return
                else:
                    self.send_response(resp.status, resp.reason)
                    for k, v in resp.getheaders():
                        if k.lower() not in HOP:
                            self.send_header(k, v)
                    self.send_header("Connection", "close")
                    self.end_headers()
                while chunk := resp.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except OSError as exc:
                if not sse_open:
                    try:
                        what = "生圖服務" if upstream == gate.images else "Ollama"
                        self._send_json(502, {"error": {"message": f"連不到{what}：{exc}", "type": "upstream"}})
                    except OSError:
                        pass
            finally:
                self.close_connection = True
                if is_gen:
                    gate.done()

        do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = _handle

    return Proxy


def make_control_handler(gate: Gate):
    class Control(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _reply(self, code: int, obj: dict) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.split("?")[0] == "/status":
                return self._reply(200, gate.status())
            self._reply(404, {"error": "not found"})

        def do_POST(self):
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except ValueError:
                return self._reply(400, {"error": "JSON 格式錯誤"})
            path = self.path.split("?")[0]
            if path == "/acquire":
                try:
                    need, wait = int(body.get("need_mib", 0)), float(body.get("wait_s", 600))
                except (TypeError, ValueError):
                    return self._reply(400, {"error": "need_mib 和 wait_s 要是數字"})
                result = gate.acquire(str(body.get("job", "")), need, wait)
                return self._reply(200 if result["ok"] else 409, result)
            if path == "/heartbeat":
                ok = gate.heartbeat(str(body.get("lease", "")))
                return self._reply(200 if ok else 410, {"ok": ok})
            if path == "/release":
                ok = gate.release(str(body.get("lease", "")))
                return self._reply(200 if ok else 410, {"ok": ok})
            self._reply(404, {"error": "not found"})

    return Control


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256      # 預設只有 5：很多人同時連進來時，後面的會直接被拒絕連線


def serve(gate: Gate, proxy_port: int = PROXY_PORT, control_port: int = CONTROL_PORT):
    proxy = Server(("127.0.0.1", proxy_port), make_proxy_handler(gate))
    control = Server(("127.0.0.1", control_port), make_control_handler(gate))
    for srv in (proxy, control):
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    def reaper():
        while True:
            time.sleep(5)
            gate.reap()

    threading.Thread(target=reaper, daemon=True).start()
    return proxy, control


if __name__ == "__main__":
    g = Gate()
    p, c = serve(g)
    log(f"GPU 仲裁器：代理 127.0.0.1:{p.server_address[1]} → {OLLAMA}，控制 127.0.0.1:{c.server_address[1]}")
    while True:
        time.sleep(3600)
