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

    def transcribe(self, path, device, language="zh", context="", progress=None):
        self.calls.append(device)
        if progress:
            progress(0.5, 1.0)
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
    kinds = [e["kind"] for e in c.get(f"/api/v1/recordings/{rid}/events", headers={"Authorization": "Bearer a"}).json()["events"]]
    assert kinds == ["queued", "started", "progress", "completed"] or kinds == ["uploaded", "queued", "started", "progress", "completed"]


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


def test_live_transcriber_cuts_and_posts(server, monkeypatch):
    import struct
    app, url = server
    c = TestClient(app)
    A = {"Authorization": "Bearer a"}
    rid = c.post("/api/v1/live", headers=A, json={}).json()["id"]
    loud = struct.pack("<16000h", *([3000, -3000] * 8000))
    quiet = struct.pack("<8000h", *([0] * 8000))
    for i, part in enumerate([loud * 4 + quiet + loud * 4]):     # 8.5 秒，中間有 0.5 秒安靜
        c.put(f"/api/v1/live/{rid}/chunks/{i}", headers=A, content=part)
    lt = worker.LiveTranscriber(worker.Api(url, "w"), partial=False, chunk_s=8)
    calls = []
    monkeypatch.setattr(lt, "_transcribe", lambda audio, offset, prompt: calls.append((len(audio), offset)) or
                        [{"start": offset, "end": offset + 1, "text": "預覽"}])
    assert lt.step() is True and lt.active is True
    assert calls[0][1] == 0.0 and calls[0][0] < 136000          # 在安靜處切，沒有整段吃完
    assert lt.step() is False                                    # 剩下不到 8 秒，等更多音訊
    c.post(f"/api/v1/live/{rid}/stop", headers=A)
    assert lt.step() is True                                     # 停止後把尾巴轉完
    segs = c.get(f"/api/v1/live/{rid}/segments", headers=A).json()
    assert [s["text"] for s in segs["segments"]] == ["預覽", "預覽"]
    assert worker.run_once(worker.Api(url, "w"), FakeEngine(), "w1", "cpu", 0, "", lambda: True) is False
    w = c.get("/api/v1/queue", headers=A).json()["workers"][0]          # 讓路時也回報心跳與原因
    assert w["state"] == "waiting" and "即時轉錄" in w["reason"]


def test_live_transcriber_posts_partial_before_commit(server, monkeypatch):
    """不到 8 秒也先送暫定文字；沒有新音訊就不重轉。"""
    app, url = server
    c = TestClient(app)
    A = {"Authorization": "Bearer a"}
    rid = c.post("/api/v1/live", headers=A, json={}).json()["id"]
    c.put(f"/api/v1/live/{rid}/chunks/0", headers=A, content=b"\x10\x00" * 16000)     # 1 秒
    lt = worker.LiveTranscriber(worker.Api(url, "w"))
    monkeypatch.setattr(lt, "_transcribe", lambda audio, offset, prompt, fast=False: [{"start": 0, "end": 1, "text": f"{len(audio)}"}])
    assert lt.step() is True
    assert c.get(f"/api/v1/live/{rid}/segments", headers=A).json()["partial"] == "16000"
    assert lt.step() is False                       # 沒有新音訊
    c.put(f"/api/v1/live/{rid}/chunks/1", headers=A, content=b"\x10\x00" * 8000)
    assert lt.step() is True
    seg = c.get(f"/api/v1/live/{rid}/segments", headers=A).json()
    assert seg["partial"] == "24000" and seg["segments"] == []


def test_live_audio_is_fetched_incrementally_in_small_pieces(server, monkeypatch):
    """已抓過的音訊不重抓；每次最多 4 秒，避免大回應被主機防毒卡住。"""
    app, url = server
    c = TestClient(app)
    A = {"Authorization": "Bearer a"}
    rid = c.post("/api/v1/live", headers=A, json={}).json()["id"]
    c.put(f"/api/v1/live/{rid}/chunks/0", headers=A, content=b"\x10\x00" * 16000 * 6)     # 6 秒
    api = worker.Api(url, "w")
    lt = worker.LiveTranscriber(api)
    asked = []
    real = api.get_bytes
    monkeypatch.setattr(api, "get_bytes", lambda path, **k: asked.append(path) or real(path, **k))
    monkeypatch.setattr(lt, "_transcribe", lambda audio, offset, prompt, fast=False: [{"start": 0, "end": 1, "text": str(len(audio))}])
    assert lt.step() is True
    assert [p.split("?")[1] for p in asked] == ["start=0&max_samples=64000", "start=64000&max_samples=32000"]
    c.put(f"/api/v1/live/{rid}/chunks/1", headers=A, content=b"\x10\x00" * 8000)
    asked.clear()
    assert lt.step() is True
    assert [p.split("?")[1] for p in asked] == ["start=96000&max_samples=8000"]
    assert c.get(f"/api/v1/live/{rid}/segments", headers=A).json()["partial"] == "104000"
