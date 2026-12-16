"""唯讀狀態 API：形狀、下游掛掉、快取、敏感值、筆記跳脫、路徑前綴。"""
from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from conftest import GATE_URL, VOXLINK_TOKEN, VOXLINK_URL, FakeUpstream, healthy_routes, login
from omnis_admin.probes import http_get, parse_services

ITEM_KEYS = {"schema_version", "id", "name", "status", "checked_at", "source", "error_code", "data"}


def get(client, path):
    res = client.get("/admin/api/v1/" + path)
    assert res.status_code == 200, res.text
    return res.json()


def test_summary_shape_with_down_sources(make_client):
    routes = healthy_routes()
    del routes[f"{VOXLINK_URL}/api/v1/health"]                # VoxLink 連不上
    routes[f"{GATE_URL}/v1/images/status"] = "timeout"        # 生圖逾時
    client = make_client(FakeUpstream(routes))
    login(client)
    body = get(client, "status/summary")
    assert body["schema_version"] == 1 and body["now"]
    items = {i["id"]: i for i in body["items"]}
    assert set(items) == {"voxlink", "gpu-gate", "imagegen", "portal", "broken"}
    for it in items.values():
        assert set(it) == ITEM_KEYS and it["status"] in ("ok", "warn", "down", "unknown") and it["checked_at"]
    assert (items["voxlink"]["status"], items["voxlink"]["error_code"]) == ("down", "connect_error")
    assert (items["imagegen"]["status"], items["imagegen"]["error_code"]) == ("down", "timeout")
    assert (items["broken"]["status"], items["broken"]["error_code"]) == ("down", "http_503")
    assert items["portal"]["status"] == "ok"
    assert items["gpu-gate"]["status"] == "ok"
    assert body["counts"] == {"ok": 2, "warn": 0, "down": 3, "unknown": 0}


def test_every_upstream_down_still_renders(make_client):
    client = make_client(FakeUpstream({}))
    login(client)
    body = get(client, "status/summary")
    assert {i["status"] for i in body["items"]} == {"down"}
    assert get(client, "status/compute")["items"]
    assert get(client, "status/voxlink")["items"][0]["status"] == "down"


def test_not_configured_sources_are_unknown(make_client):
    client = make_client(voxlink_url="", gate_url="", services_file="")
    login(client)
    body = get(client, "status/summary")
    assert body["services_file"] == "not_configured"
    assert {(i["id"], i["status"], i["error_code"]) for i in body["items"]} == {
        ("voxlink", "unknown", "not_configured"), ("gpu-gate", "unknown", "not_configured"),
        ("imagegen", "unknown", "not_configured")}


def test_results_cached_for_15_seconds(make_client, clock):
    upstream = FakeUpstream(healthy_routes())
    client = make_client(upstream)
    login(client)
    get(client, "status/summary")
    get(client, "status/compute")
    assert upstream.count("/gate/status") == 1 and upstream.count("http://fake-portal/") == 1
    clock.advance(14)
    get(client, "status/summary")
    assert upstream.count("/gate/status") == 1
    clock.advance(2)
    get(client, "status/summary")
    assert upstream.count("/gate/status") == 2 and upstream.count("http://fake-portal/") == 2


def test_voxlink_data_and_token_only_server_side(make_client):
    upstream = FakeUpstream(healthy_routes())
    client = make_client(upstream)
    login(client)
    it = get(client, "status/voxlink")["items"][0]
    assert it["status"] == "ok" and it["data"]["waiting_total"] == 1
    assert it["data"]["workers"][0]["seen_s"] == 5
    assert it["data"]["running"][0]["progress"] == {"done_s": 30, "total_s": 120}
    # token 只在伺服器對上游的請求裡（health 不帶）
    sent = {url: hdr for url, hdr in upstream.calls}
    assert sent[f"{VOXLINK_URL}/api/v1/queue"] == {"Authorization": f"Bearer {VOXLINK_TOKEN}"}
    assert sent[f"{VOXLINK_URL}/api/v1/health"] is None


def test_voxlink_unauthorized_is_warn(make_client):
    routes = healthy_routes()
    routes[f"{VOXLINK_URL}/api/v1/queue"] = (401, {"detail": "需要登入"})
    routes[f"{VOXLINK_URL}/api/v1/status"] = (401, {"detail": "需要登入"})
    client = make_client(FakeUpstream(routes), voxlink_token="")
    login(client)
    it = get(client, "status/voxlink")["items"][0]
    assert (it["status"], it["error_code"]) == ("warn", "unauthorized")
    assert it["data"] == {"health": True, "token_configured": False}


def test_voxlink_waiting_without_worker_is_warn(make_client):
    routes = healthy_routes()
    status, queue = routes[f"{VOXLINK_URL}/api/v1/queue"]
    queue = {**queue, "running": [], "workers": [{**queue["workers"][0], "online": False, "seen_s": 900}]}
    routes[f"{VOXLINK_URL}/api/v1/queue"] = (200, queue)
    client = make_client(FakeUpstream(routes))
    login(client)
    assert get(client, "status/voxlink")["items"][0]["error_code"] == "no_worker"


def test_old_gate_without_status_endpoint_is_warn(make_client):
    routes = healthy_routes()
    routes[f"{GATE_URL}/gate/status"] = (404, {"error": "not found"})
    client = make_client(FakeUpstream(routes))
    login(client)
    gate = next(i for i in get(client, "status/compute")["items"] if i["id"] == "gpu-gate")
    assert (gate["status"], gate["error_code"]) == ("warn", "gate_status_missing")


def test_no_sensitive_values_reach_browser(authed):
    client, _ = authed
    texts = [client.get("/admin/api/v1/" + p).text
             for p in ("status/summary", "status/compute", "status/voxlink", "status/services", "config", "me")]
    blob = "\n".join(texts)
    for secret in (VOXLINK_TOKEN, "SECRET-LEASE-ID", "fake-tunnel-host", "11436", "fake-voxlink:8000",
                   "http://fake-portal/", "/srv/voxlink", "C:\\\\Users", "abc123"):
        assert secret not in blob, secret
    assert "‹路徑›" in blob          # 錯誤訊息裡的路徑被遮掉
    cfg = json.loads(texts[4])
    assert {i["id"]: i["configured"] for i in cfg["items"]}["voxlink_token"] is True
    assert all(set(i) <= {"id", "label", "configured", "detail"} for i in cfg["items"])


def test_gate_payload_is_whitelisted(authed):
    client, _ = authed
    gate = next(i for i in get(client, "status/compute")["items"] if i["id"] == "gpu-gate")
    assert gate["data"]["lease"] == {"job": "生圖", "need_mib": 12000, "held_s": 40, "beat_age_s": 3}
    assert gate["data"]["pending"] == [{"job": "轉錄", "need_mib": 8000, "waited_s": 12}]
    img = next(i for i in get(client, "status/compute")["items"] if i["id"] == "imagegen")
    assert img["data"] == {"state": "running", "queued": 1, "running": 1, "done_recent": 3}


def test_invalid_services_file(make_client, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"services": [{"id": "x", "url": "file:///etc/passwd"}]}', encoding="utf-8")
    client = make_client(services_file=str(bad))
    login(client)
    body = get(client, "status/services")
    assert body["file"] == "invalid" and body["items"] == []
    import pytest
    with pytest.raises(ValueError):
        parse_services([{"id": "voxlink", "url": "http://x/"}])     # 和內建項目撞名
    assert parse_services([{"id": "ok-1", "url": "https://example.invalid/", "expect_status": [200, 302]}])[0]["expect"] == [200, 302]


def test_notes_markdown_is_sanitized(make_client, tmp_path):
    notes = tmp_path / "ops.md"
    notes.write_text("# 營運\n\n<script>alert(1)</script>\n\n[壞連結](javascript:alert(1))\n\n"
                     "<img src=x onerror=alert(1)>\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n[好連結](https://example.invalid/)\n",
                     encoding="utf-8")
    client = make_client(notes_file=str(notes))
    login(client)
    body = get(client, "notes")
    html = body["html"]
    assert body["status"] == "ok" and "<h1>營運</h1>" in html and "<table>" in html
    assert "<script" not in html and "&lt;script&gt;" in html
    assert "<img" not in html and 'href="javascript' not in html
    assert 'href="https://example.invalid/"' in html
    assert str(tmp_path) not in json.dumps(body)


def test_notes_not_configured(authed):
    client, _ = authed
    assert get(client, "notes") == {"configured": False, "status": "not_configured", "html": "", "updated_at": None}


def test_path_prefix(authed):
    client, _ = authed
    res = client.get("/admin", follow_redirects=False)
    assert res.status_code == 308 and res.headers["location"] == "/admin/"
    assert client.get("/api/v1/me").status_code == 404          # 沒前綴就不存在
    assert client.get("/admin/healthz").json() == {"ok": True}
    page = client.get("/admin/").text
    assert 'src="static/app.js"' in page and 'href="static/app.css"' in page
    assert 'src="/' not in page                                 # 資源都用相對網址
    assert client.get("/admin/static/apps.js").status_code == 200
    assert client.get("/admin/static/../app.py").status_code == 404


def test_custom_prefix(make_client):
    client = make_client(prefix="/ops-console/")
    token = client.get("/ops-console/api/v1/login-csrf").json()["csrf"]
    from conftest import PASSWORD
    res = client.post("/ops-console/api/v1/login", json={"password": PASSWORD}, headers={"X-CSRF-Token": token})
    assert res.status_code == 200 and "path=/ops-console" in res.headers["set-cookie"].lower()
    assert client.get("/admin/api/v1/me").status_code == 404


# ── 真的 HTTP：連不上與逾時（不經假上游）──────────────────────────────
def test_http_get_connect_error_and_timeout():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    # Windows 對關閉的埠會重送 SYN 約 2 秒才回拒絕，所以這裡給 5 秒
    assert http_get(f"http://127.0.0.1:{port}/", timeout=5).error == "connect_error"

    class Slow(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            time.sleep(1.5)
            self.send_response(200)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        started = time.monotonic()
        res = http_get(f"http://127.0.0.1:{srv.server_address[1]}/", timeout=0.3)
        assert res.error == "timeout" and res.status is None
        assert time.monotonic() - started < 1.2
    finally:
        srv.shutdown()


def test_http_get_does_not_follow_redirects():
    class Redirect(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/")
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert http_get(f"http://127.0.0.1:{srv.server_address[1]}/", timeout=2).status == 302
    finally:
        srv.shutdown()
