"""測試共用：假時鐘、假上游、建 app 的工廠。所有密碼與金鑰都是明顯的假值。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omnis_admin.app import create_app  # noqa: E402
from omnis_admin.probes import Fetched  # noqa: E402
from omnis_admin.security import hash_password  # noqa: E402
from omnis_admin.settings import Settings  # noqa: E402

PASSWORD = "fake-test-password-0000"
# 測試用小參數，跑得快；正式雜湊用 hashpw 的預設 n=2^15
PASSWORD_HASH = hash_password(PASSWORD, n=2 ** 10)
VOXLINK_TOKEN = "fake-voxlink-token-XYZ"
GATE_URL = "http://fake-tunnel-host:11436"
VOXLINK_URL = "http://fake-voxlink:8000"


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class FakeUpstream:
    """URL → (狀態碼, JSON) 或錯誤字串（"timeout" / "connect_error"）。沒列到的一律連不上。"""

    def __init__(self, routes: dict | None = None):
        self.routes = dict(routes or {})
        self.calls: list[tuple[str, dict | None]] = []

    def __call__(self, url: str, headers: dict | None = None, timeout: float = 3.0) -> Fetched:
        self.calls.append((url, headers))
        hit = self.routes.get(url, "connect_error")
        if isinstance(hit, str):
            return Fetched(None, b"", hit, 3000 if hit == "timeout" else 1)
        status, body = hit
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return Fetched(status, raw, None, 12)

    def count(self, suffix: str) -> int:
        return sum(1 for url, _ in self.calls if url.endswith(suffix))


def healthy_routes() -> dict:
    return {
        f"{VOXLINK_URL}/api/v1/health": (200, {"ok": True}),
        f"{VOXLINK_URL}/api/v1/status": (200, {"queue": {"queued": 1, "completed": 4},
                                               "workers": [], "schedule": {"imported_at": "2026-12-15T08:00:00+08:00",
                                                                            "source_name": "C:\\Users\\someone\\課表.json",
                                                                            "event_count": 12}}),
        f"{VOXLINK_URL}/api/v1/queue": (200, {
            "running": [{"task_id": "VX-1", "filename": "第1次.m4a", "course_name": "測試課", "attempt": 1,
                         "worker_id": "gpu-1", "started_at": "2026-12-15T09:00:00+08:00", "stale": False,
                         "progress": {"done_s": 30, "total_s": 120, "device": "cuda"}, "size_bytes": 1}],
            "waiting": [{"task_id": "VX-2", "filename": "第2次.m4a", "course_name": "測試課", "position": 1,
                         "attempt": 2, "created_at": "2026-12-15T09:01:00+08:00",
                         "last_error": "FileNotFoundError: /srv/voxlink/data/audio/2.m4a"}],
            "live": [], "recent": [],
            "workers": [{"worker_id": "gpu-1", "seen_s": 5, "online": True, "state": "busy", "reason": "",
                         "device": "cuda", "seen_at": "2026-12-15T09:02:00+08:00"}]}),
        f"{GATE_URL}/gate/status": (200, {"schema_version": 1, "lease": {"job": "生圖", "need_mib": 12000, "held_s": 40,
                                                                      "beat_age_s": 3, "id": "SECRET-LEASE-ID"},
                                          "pending": [{"job": "轉錄", "need_mib": 8000, "waited_s": 12}],
                                          "llm_inflight": 0, "llm_waiting": 2, "ollama_loaded": [],
                                          "vram_free_mib": 3500}),
        f"{GATE_URL}/v1/images/status": (200, {"state": "running", "queued": 1, "running": ["abc123"],
                                               "done_recent": 3}),
        "http://fake-portal/": (200, {}),
        "http://fake-broken/": (503, {}),
    }


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def services_file(tmp_path: Path) -> Path:
    path = tmp_path / "services.json"
    path.write_text(json.dumps({"services": [
        {"id": "portal", "name": "OMNIS Portal", "url": "http://fake-portal/", "expect_status": 200},
        {"id": "broken", "name": "壞掉的服務", "url": "http://fake-broken/", "app_id": "WEBAPP-02"},
    ]}), encoding="utf-8")
    return path


@pytest.fixture
def make_client(tmp_path: Path, clock: Clock, services_file: Path):
    def make(upstream: FakeUpstream | None = None, **overrides) -> TestClient:
        opts = dict(password_hash=PASSWORD_HASH, data_dir=tmp_path / "data", prefix="/admin", secure_cookie=False,
                    trust_proxy=False, services_file=str(services_file), notes_file="", apps_js="",
                    voxlink_url=VOXLINK_URL, voxlink_token=VOXLINK_TOKEN, gate_url=GATE_URL, imagegen_url="")
        opts.update(overrides)
        app = create_app(Settings(**opts), fetch=upstream or FakeUpstream(healthy_routes()), clock=clock)
        return TestClient(app)
    return make


def login(client: TestClient, password: str = PASSWORD, headers: dict | None = None):
    token = client.get("/admin/api/v1/login-csrf").json()["csrf"]
    return client.post("/admin/api/v1/login", json={"password": password},
                       headers={"X-CSRF-Token": token, **(headers or {})})


@pytest.fixture
def client(make_client) -> TestClient:
    return make_client()


@pytest.fixture
def authed(client) -> tuple[TestClient, str]:
    res = login(client)
    assert res.status_code == 200, res.text
    return client, res.json()["csrf"]
