"""GPU 仲裁器的行為測試：用假的 Ollama（標準函式庫 HTTP 伺服器），不碰真的顯卡。

python -m unittest test_gpu_gate -v
"""
import http.client
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ["GATE_HEARTBEAT_S"] = "0.2"
os.environ["GATE_HOLD_MAX_S"] = "3"
os.environ["GATE_HEARTBEAT_TTL_S"] = "1"
os.environ["GATE_VRAM_WAIT_S"] = "1"

import gpu_gate  # noqa: E402  （要先設好環境變數）


class FakeOllama:
    def __init__(self, gen_seconds=0.0):
        self.loaded = ["qwen3:14b"]
        self.unloaded = []
        self.gen_seconds = gen_seconds
        self.paths = []
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _json(self, obj):
                data = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.paths.append(self.path)
                if self.path == "/api/ps":
                    return self._json({"models": [{"name": n} for n in outer.loaded]})
                self._json({"data": []})

            def do_POST(self):
                outer.paths.append(self.path)
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if body.get("keep_alive") == 0:
                    outer.unloaded.append(body["model"])
                    outer.loaded = [n for n in outer.loaded if n != body["model"]]
                    return self._json({"done": True})
                time.sleep(outer.gen_seconds)
                if body.get("model") and body["model"] not in outer.loaded:
                    outer.loaded = [body["model"]]
                if body.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n')
                    self.close_connection = True
                    return
                self._json({"choices": [{"message": {"content": "hi"}}]})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addr = f"127.0.0.1:{self.srv.server_address[1]}"


def call(port, method, path, body=None, timeout=10):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    data = json.dumps(body).encode() if body is not None else None
    conn.request(method, path, body=data, headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    return resp.status, resp.read().decode()


class GateTests(unittest.TestCase):
    def start(self, gen_seconds=0.0, free=15000):
        self.ollama = FakeOllama(gen_seconds)
        self.images = FakeOllama()          # 假的生圖服務，只看請求有沒有轉到它
        self.free = free
        self.gate = gpu_gate.Gate(self.ollama.addr, vram=lambda: self.free, images=self.images.addr)
        proxy, control = gpu_gate.serve(self.gate, 0, 0)
        self.addCleanup(proxy.shutdown)
        self.addCleanup(control.shutdown)
        self.addCleanup(self.ollama.srv.shutdown)
        self.addCleanup(self.images.srv.shutdown)
        self.proxy, self.control = proxy.server_address[1], control.server_address[1]

    def acquire(self, job="生圖", need=12000, wait=5):
        status, text = call(self.control, "POST", "/acquire", {"job": job, "need_mib": need, "wait_s": wait}, 30)
        return status, json.loads(text)

    def test_images_go_to_imagegen_and_never_wait(self):
        """生圖請求轉給生圖服務；就算大任務拿著租約也不擋（生圖服務自己會排隊申請租約）。"""
        self.start()
        self.assertEqual(self.acquire()[0], 200)
        started = time.time()
        status, _ = call(self.proxy, "POST", "/v1/images/jobs", {"prompt": "貓"})
        self.assertEqual(status, 200)
        self.assertLess(time.time() - started, 2)
        self.assertIn("/v1/images/jobs", self.images.paths)
        self.assertNotIn("/v1/images/jobs", self.ollama.paths)

    def test_proxy_passes_through_when_free(self):
        self.start()
        status, text = call(self.proxy, "POST", "/v1/chat/completions", {"model": "qwen3:14b", "messages": []})
        self.assertEqual(status, 200)
        self.assertIn("hi", text)

    def test_acquire_unloads_ollama_and_blocks_llm_until_release(self):
        self.start()
        status, lease = self.acquire()
        self.assertEqual(status, 200)
        self.assertEqual(self.ollama.unloaded, ["qwen3:14b"])

        result = {}

        def chat():
            result["at_start"] = time.time()
            result["res"] = call(self.proxy, "POST", "/v1/chat/completions", {"model": "qwen3:14b", "messages": []})
            result["at_end"] = time.time()

        t = threading.Thread(target=chat)
        t.start()
        time.sleep(0.8)
        self.assertTrue(t.is_alive(), "LLM 請求在租約期間應該被擋著")
        self.assertEqual(json.loads(call(self.control, "GET", "/status")[1])["llm_waiting"], 1)
        call(self.control, "POST", "/release", {"lease": lease["lease"]})
        t.join(5)
        self.assertEqual(result["res"][0], 200)
        self.assertGreater(result["at_end"] - result["at_start"], 0.7)

    def test_acquire_waits_for_inflight_generation(self):
        self.start(gen_seconds=1.0)
        t = threading.Thread(target=call, args=(self.proxy, "POST", "/v1/chat/completions",
                                                {"model": "qwen3:14b", "messages": []}))
        t.start()
        time.sleep(0.2)
        began = time.time()
        status, _ = self.acquire()
        self.assertEqual(status, 200)
        self.assertGreater(time.time() - began, 0.6, "要等正在生成的請求做完才發租約")
        t.join(5)

    def test_streaming_request_gets_heartbeat_then_answer(self):
        self.start()
        _, lease = self.acquire()
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("r", call(
            self.proxy, "POST", "/v1/chat/completions", {"model": "qwen3:14b", "stream": True, "messages": []})))
        t.start()
        time.sleep(0.5)
        call(self.control, "POST", "/release", {"lease": lease["lease"]})
        t.join(5)
        status, text = out["r"]
        self.assertEqual(status, 200)
        self.assertIn(": omnis-gpu-wait", text)
        self.assertIn('"content":"hi"', text)

    def test_held_too_long_returns_gpu_busy(self):
        self.start()
        _, lease = self.acquire()
        stop = threading.Event()
        threading.Thread(target=lambda: [call(self.control, "POST", "/heartbeat", {"lease": lease["lease"]})
                                         for _ in iter(lambda: stop.wait(0.3), True)], daemon=True).start()
        status, text = call(self.proxy, "POST", "/v1/chat/completions", {"model": "qwen3:14b", "messages": []})
        stop.set()
        self.assertEqual(status, 503)
        self.assertIn("gpu_busy", text)

    def test_lease_without_heartbeat_is_reclaimed(self):
        self.start()
        self.acquire()
        time.sleep(1.3)
        self.gate.reap()
        self.assertIsNone(json.loads(call(self.control, "GET", "/status")[1])["lease"])

    def test_second_job_waits_for_first(self):
        self.start()
        _, first = self.acquire("生圖")
        status, second = self.acquire("轉錄", wait=0.5)
        self.assertEqual(status, 409)
        call(self.control, "POST", "/release", {"lease": first["lease"]})
        status, second = self.acquire("轉錄", wait=2)
        self.assertEqual(status, 200)

    def test_not_enough_vram_is_refused(self):
        self.start(free=3000)
        status, result = self.acquire(need=12000)
        self.assertEqual(status, 409)
        self.assertIn("顯存不夠", result["reason"])
        status, _ = call(self.proxy, "POST", "/v1/chat/completions", {"model": "qwen3:14b", "messages": []})
        self.assertEqual(status, 200, "申請失敗後 LLM 要立刻恢復")

    def test_metadata_paths_never_wait(self):
        self.start()
        self.acquire()
        began = time.time()
        status, _ = call(self.proxy, "GET", "/v1/models")
        self.assertEqual(status, 200)
        self.assertLess(time.time() - began, 0.5)


if __name__ == "__main__":
    unittest.main()
