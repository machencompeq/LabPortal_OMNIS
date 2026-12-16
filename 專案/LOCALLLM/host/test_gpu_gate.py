"""GPU 仲裁器的行為測試：用假的 Ollama（標準函式庫 HTTP 伺服器），不碰真的顯卡。

python -m unittest test_gpu_gate -v
"""
import http.client
import json
import os
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ["GATE_HEARTBEAT_S"] = "0.2"
os.environ["GATE_HOLD_MAX_S"] = "3"
os.environ["GATE_HEARTBEAT_TTL_S"] = "1"
os.environ["GATE_VRAM_WAIT_S"] = "1"

import gpu_gate  # noqa: E402  （要先設好環境變數）


class BusyServer(ThreadingHTTPServer):
    request_queue_size = 128      # 假的 Ollama 不能自己先拒絕連線，不然測不出仲裁器的問題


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

        self.srv = BusyServer(("127.0.0.1", 0), H)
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

    def test_gate_status_on_proxy_port_is_read_only_and_hides_lease_id(self):
        """代理埠 GET /gate/status 由仲裁器自己回答（不轉 Ollama），不含租約 ID；其他方法回 405。"""
        self.start()
        _, lease = self.acquire("生圖", need=12000)
        status, text = call(self.proxy, "GET", "/gate/status")
        self.assertEqual(status, 200)
        data = json.loads(text)
        self.assertNotIn("/gate/status", self.ollama.paths, "不能轉給 Ollama")
        self.assertNotIn(lease["lease"], text, "租約 ID 不能外露")
        self.assertEqual(data["lease"]["job"], "生圖")
        self.assertEqual(data["lease"]["need_mib"], 12000)
        self.assertNotIn("id", data["lease"])
        # 秒數要合理（時鐘來源用錯會差出幾十年）
        self.assertTrue(0 <= data["lease"]["held_s"] < 60 and 0 <= data["lease"]["beat_age_s"] < 60, data["lease"])
        self.assertEqual(data["pending"], [])
        self.assertEqual(data["vram_free_mib"], 15000)
        self.assertIn("ollama_loaded", data)
        self.assertEqual(call(self.proxy, "POST", "/gate/status", {})[0], 405)
        # 排隊中的申請：只看到名稱、MiB 與等候秒數
        t = threading.Thread(target=self.acquire, args=("轉錄", 8000, 1.5))
        t.start()
        time.sleep(0.4)
        pending = json.loads(call(self.proxy, "GET", "/gate/status")[1])["pending"]
        self.assertEqual([sorted(p) for p in pending], [["job", "need_mib", "waited_s"]])
        self.assertEqual(pending[0]["job"], "轉錄")
        self.assertTrue(0 <= pending[0]["waited_s"] < 60, pending)
        t.join(5)

    def test_metadata_paths_never_wait(self):
        self.start()
        self.acquire()
        began = time.time()
        status, _ = call(self.proxy, "GET", "/v1/models")
        self.assertEqual(status, 200)
        self.assertLess(time.time() - began, 0.5)

    # ── 排隊正確性（2026-12-16 補）──
    def positions(self, text):
        return [json.loads(line.split("omnis-gpu-wait ", 1)[1])["position"] for line in text.splitlines() if line.startswith(": omnis-gpu-wait")]

    def test_position_never_goes_up(self):
        """後面來了別人，我的排位不能變大。"""
        self.start()
        _, lease = self.acquire()
        stop = threading.Event()
        self.addCleanup(stop.set)
        threading.Thread(target=lambda: [self.gate.heartbeat(lease["lease"]) for _ in iter(lambda: stop.wait(0.3), True)], daemon=True).start()
        out, threads = {}, []
        for i in range(3):
            threads.append(threading.Thread(target=lambda i=i: out.__setitem__(i, call(
                self.proxy, "POST", "/v1/chat/completions", {"model": "qwen3:14b", "stream": True, "messages": []})[1])))
            threads[-1].start()
            time.sleep(0.4)
        time.sleep(0.4)
        call(self.control, "POST", "/release", {"lease": lease["lease"]})
        for t in threads:
            t.join(5)
        for i in range(3):
            with self.subTest(第幾個=i + 1):
                self.assertEqual(set(self.positions(out[i])), {i + 1})

    def test_error_while_acquiring_does_not_block_llm_forever(self):
        self.start()
        real = self.gate.vram

        def boom():
            raise RuntimeError("驅動異常")
        self.gate.vram = boom
        status, result = self.acquire()
        self.assertEqual(status, 409)
        self.assertIn("出錯", result["reason"])
        self.gate.vram = real
        self.assertFalse(self.gate.blocked())
        self.assertEqual(call(self.proxy, "POST", "/v1/chat/completions", {"model": "qwen3:14b", "messages": []})[0], 200)

    def test_clock_change_does_not_break_lease(self):
        """電腦校時往前跳，正常續約中的租約不能被當成逾時收回。"""
        self.start()
        _, lease = self.acquire()
        with unittest.mock.patch.object(gpu_gate.time, "time", lambda now=time.time(): now + 7200):
            self.gate.reap()
        self.assertTrue(self.gate.heartbeat(lease["lease"]))

    def test_lease_has_a_hard_limit(self):
        self.start()
        _, lease = self.acquire()
        with unittest.mock.patch.object(gpu_gate, "LEASE_MAX_S", 0.2):
            time.sleep(0.3)
            self.gate.heartbeat(lease["lease"])
            self.gate.reap()
        self.assertFalse(self.gate.heartbeat(lease["lease"]), "一直續約也不能超過上限")

    def test_jobs_are_first_come_first_served_and_never_overlap(self):
        self.start()
        order, inside, worst, lock = [], [0], [0], threading.Lock()

        def job(i):
            status, lease = self.acquire(f"工作{i}", wait=20)
            self.assertEqual(status, 200)
            with lock:
                order.append(i)
                inside[0] += 1
                worst[0] = max(worst[0], inside[0])
            time.sleep(0.15)
            with lock:
                inside[0] -= 1
            call(self.control, "POST", "/release", {"lease": lease["lease"]})
        threads = []
        for i in range(6):
            threads.append(threading.Thread(target=job, args=(i,)))
            threads[-1].start()
            time.sleep(0.05)
        for t in threads:
            t.join(20)
        self.assertEqual(order, list(range(6)))
        self.assertEqual(worst[0], 1)

    def test_llm_never_generates_while_leased(self):
        """60 個對話與 5 個大任務混著來：租約期間不能有任何生成，結束後計數要歸零。"""
        self.start(gen_seconds=0.02)
        longer = unittest.mock.patch.object(gpu_gate, "HOLD_MAX_S", 60)      # 這題不考等太久
        longer.start()
        self.addCleanup(longer.stop)
        leased, bad, done = threading.Event(), [], []
        real = self.ollama.srv.RequestHandlerClass.do_POST

        def watched(handler):
            if leased.is_set() and handler.path == "/v1/chat/completions":
                bad.append(handler.path)
            real(handler)
        self.ollama.srv.RequestHandlerClass.do_POST = watched

        def chat():
            done.append(call(self.proxy, "POST", "/v1/chat/completions", {"model": "qwen3:14b", "messages": []}, 30)[0])

        def big():
            status, lease = self.acquire("大任務", wait=20)
            if status == 200:
                leased.set()
                time.sleep(0.1)
                leased.clear()
                call(self.control, "POST", "/release", {"lease": lease["lease"]})
        threads = [threading.Thread(target=big if i % 13 == 6 else chat) for i in range(65)]
        for t in threads:
            t.start()
            time.sleep(0.01)
        for t in threads:
            t.join(30)
        self.assertEqual(bad, [])
        self.assertEqual(set(done), {200})
        self.assertEqual((self.gate.inflight, self.gate.waiting, self.gate.lease, self.gate.pending), (0, 0, None, []))

    def test_burst_of_connections_is_not_refused(self):
        """200 個人同一瞬間連進來，一個都不能被拒絕連線。"""
        self.start()
        start, results = threading.Barrier(200), []

        def visit():
            start.wait(20)
            try:
                results.append(call(self.proxy, "GET", "/v1/models", None, 30)[0])
            except OSError as exc:
                results.append(type(exc).__name__)
        threads = [threading.Thread(target=visit) for _ in range(200)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(40)
        self.assertEqual({r: results.count(r) for r in set(results)}, {200: 200})

    def test_client_that_leaves_does_not_hold_a_place(self):
        self.start()
        _, lease = self.acquire()
        conn = http.client.HTTPConnection("127.0.0.1", self.proxy, timeout=5)
        conn.request("POST", "/v1/chat/completions", json.dumps({"stream": True, "messages": []}), {"Content-Type": "application/json"})
        conn.getresponse()
        conn.close()
        for _ in range(30):
            time.sleep(0.1)
            self.gate.heartbeat(lease["lease"])
            if self.gate.waiting == 0:
                break
        self.assertEqual(self.gate.waiting, 0)

    def test_bad_requests_to_control(self):
        self.start()
        for path, body, want in (("/acquire", {"job": "x", "need_mib": "很多"}, 400), ("/release", {"lease": "不存在"}, 410),
                                 ("/heartbeat", {}, 410), ("/nope", {}, 404)):
            with self.subTest(path):
                self.assertEqual(call(self.control, "POST", path, body)[0], want)
        self.assertFalse(self.gate.blocked())


if __name__ == "__main__":
    unittest.main()
