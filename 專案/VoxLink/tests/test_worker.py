"""Worker 走真的 HTTP 對 API 跑一輪（假的 ASR 引擎）。"""
import socket
import threading
import time

import pytest
import uvicorn
from fastapi.testclient import TestClient

from voxlink import gpu, worker
from voxlink.api import create_app
from voxlink.asr import AsrResult
from voxlink.settings import Settings


class FakeEngine:
    model_name = "fake"

    def __init__(self, fail_cuda_oom=False):
        self.calls, self.fail_cuda_oom = [], fail_cuda_oom

    def transcribe(self, path, device, language="zh"):
        self.calls.append(device)
        if self.fail_cuda_oom and device == "cuda":
            raise RuntimeError("CUDA failed with error out of memory")
        assert open(path, "rb").read() == b"fake-audio"
        return AsrResult([{"start": 0.0, "end": 1.0, "text": "測試"}], "zh", 1.0, "fake", device, 0.1)


@pytest.fixture()
def server(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, admin_token="a", worker_token="w", notedistill_token="n"))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.05)
    yield app, f"http://127.0.0.1:{port}"
    srv.should_exit = True
    t.join(5)


def _upload(app):
    c = TestClient(app)
    r = c.post("/api/v1/recordings", headers={"Authorization": "Bearer a"},
               files={"file": ("x.wav", b"fake-audio", "audio/wav")}, data={"course_name": "課", "week": "1"})
    return c, r.json()["id"]


def test_worker_round_trip(server, monkeypatch):
    app, url = server
    c, rid = _upload(app)
    monkeypatch.setattr(worker, "choose_device", lambda *a: ("cuda", "test"))
    monkeypatch.setattr(worker, "ollama_loaded", lambda *a: [])
    api = worker.Api(url, "w")
    eng = FakeEngine()
    assert worker.run_once(api, eng, "w1", "llm-first", 3000, "http://x") is True
    assert worker.run_once(api, eng, "w1", "llm-first", 3000, "http://x") is False
    rec = c.get(f"/api/v1/recordings/{rid}", headers={"Authorization": "Bearer a"}).json()
    assert rec["status"] == "completed" and rec["asr_device"] == "cuda"


def test_worker_falls_back_to_cpu_on_oom(server, monkeypatch):
    app, url = server
    c, rid = _upload(app)
    monkeypatch.setattr(worker, "choose_device", lambda *a: ("cuda", "test"))
    monkeypatch.setattr(worker, "ollama_loaded", lambda *a: [])
    eng = FakeEngine(fail_cuda_oom=True)
    worker.run_once(worker.Api(url, "w"), eng, "w1", "llm-first", 3000, "http://x")
    assert eng.calls == ["cuda", "cpu"]
    rec = c.get(f"/api/v1/recordings/{rid}", headers={"Authorization": "Bearer a"}).json()
    assert rec["status"] == "completed" and rec["asr_device"] == "cpu"


def test_llm_first_policy(monkeypatch):
    monkeypatch.setattr(gpu, "vram_mib", lambda: {"name": "g", "total": 16311, "used": 900, "free": 15400})
    monkeypatch.setattr(gpu, "ollama_loaded", lambda url: [{"name": "gpt-oss:20b"}])
    assert gpu.choose_device("llm-first", 3000, "")[0] == "cpu"
    monkeypatch.setattr(gpu, "ollama_loaded", lambda url: [])
    assert gpu.choose_device("llm-first", 3000, "")[0] == "cuda"
    monkeypatch.setattr(gpu, "ollama_loaded", lambda url: None)          # 沒裝 Ollama
    assert gpu.choose_device("llm-first", 3000, "")[0] == "cuda"
    monkeypatch.setattr(gpu, "vram_mib", lambda: {"name": "g", "total": 16311, "used": 14000, "free": 2300})
    assert gpu.choose_device("llm-first", 3000, "")[0] == "cpu"
    assert gpu.choose_device("cpu", 3000, "")[0] == "cpu"
