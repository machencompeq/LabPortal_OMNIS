"""登入、session、CSRF、限流、稽核與安全標頭。"""
from __future__ import annotations

import json

from fastapi.routing import APIRoute

from conftest import PASSWORD, VOXLINK_TOKEN, login
from omnis_admin.app import LOGIN_CSRF_COOKIE, SID_COOKIE
from omnis_admin.security import hash_password, verify_password

PUBLIC_API = {"/admin/api/v1/login-csrf", "/admin/api/v1/login"}


def test_every_api_route_rejects_unauthenticated(client):
    routes = [(m, r.path) for r in client.app.state.router.routes if isinstance(r, APIRoute)
              and r.path.startswith("/admin/api/") and r.path not in PUBLIC_API for m in r.methods]
    assert len(routes) >= 9, routes
    for method, path in routes:
        res = client.request(method, path)
        assert res.status_code == 401, (method, path, res.status_code)
        assert res.headers["cache-control"] == "no-store"
    # 後台程式本身也要登入後才拿得到；頁面轉去登入頁
    for asset in ("app.js", "apps.js"):
        assert client.get(f"/admin/static/{asset}").status_code == 401
    res = client.get("/admin/", follow_redirects=False)
    assert res.status_code == 303 and res.headers["location"] == "/admin/login"
    assert client.get("/admin/login").status_code == 200
    assert client.get("/admin/static/app.css").status_code == 200


def test_wrong_password_is_rejected(client):
    res = login(client, "not-the-password")
    assert res.status_code == 401
    assert SID_COOKIE not in res.cookies
    assert client.get("/admin/api/v1/me").status_code == 401


def test_login_sets_hardened_cookie_and_session_works(make_client):
    client = make_client(secure_cookie=True)
    client.base_url = "https://testserver"
    res = login(client)
    assert res.status_code == 200
    cookie = next(v for k, v in res.headers.multi_items() if k == "set-cookie" and v.startswith(SID_COOKIE))
    low = cookie.lower()
    for attr in ("httponly", "secure", "samesite=strict", "path=/admin"):
        assert attr in low, cookie
    sid = cookie.split(";")[0].split("=", 1)[1]
    assert len(sid) >= 43          # 32 bytes urlsafe base64
    me = client.get("/admin/api/v1/me").json()
    assert me["actor"] == "admin" and me["csrf"] == res.json()["csrf"]
    assert client.get("/admin/", follow_redirects=False).status_code == 200


def test_login_rate_limit_per_ip(client, clock):
    for _ in range(5):
        assert login(client, "wrong-guess").status_code == 401
    res = login(client)                      # 正確密碼也擋
    assert res.status_code == 429
    assert int(res.headers["retry-after"]) > 0
    clock.advance(15 * 60 + 1)
    assert login(client).status_code == 200


def test_rate_limit_uses_forwarded_for_only_when_trusted(make_client):
    trusted = make_client(trust_proxy=True)
    for _ in range(5):
        login(trusted, "wrong", headers={"X-Forwarded-For": "1.2.3.4, 10.0.0.9"})
    # 同一個真實來源（最右邊那個是 NPM 加的），左邊亂填也一樣被擋
    assert login(trusted, headers={"X-Forwarded-For": "9.9.9.9, 10.0.0.9"}).status_code == 429
    assert login(trusted, headers={"X-Forwarded-For": "10.0.0.7"}).status_code == 200

    untrusted = make_client(trust_proxy=False, data_dir=trusted.app.state.settings.data_dir.parent / "d2")
    for i in range(5):
        login(untrusted, "wrong", headers={"X-Forwarded-For": f"10.0.0.{i}"})
    assert login(untrusted, headers={"X-Forwarded-For": "10.0.0.99"}).status_code == 429


def test_csrf_required_on_non_get(client):
    # 登入：沒有 double-submit token
    assert client.post("/admin/api/v1/login", json={"password": PASSWORD}).status_code == 403
    client.get("/admin/api/v1/login-csrf")
    assert client.post("/admin/api/v1/login", json={"password": PASSWORD},
                       headers={"X-CSRF-Token": "forged"}).status_code == 403
    res = login(client)
    csrf = res.json()["csrf"]
    # 登出：沒帶、帶錯都拒絕，session 仍有效
    assert client.post("/admin/api/v1/logout").status_code == 403
    assert client.post("/admin/api/v1/logout", headers={"X-CSRF-Token": "x" * 43}).status_code == 403
    # 跨站 Origin 直接擋
    assert client.post("/admin/api/v1/logout", headers={"X-CSRF-Token": csrf,
                                                        "Origin": "https://evil.example"}).status_code == 403
    assert client.get("/admin/api/v1/me").status_code == 200
    assert client.post("/admin/api/v1/logout", headers={"X-CSRF-Token": csrf,
                                                        "Origin": "http://testserver"}).status_code == 200
    assert client.get("/admin/api/v1/me").status_code == 401


def test_session_idle_expiry(authed, clock):
    client, _ = authed
    clock.advance(7 * 3600)
    assert client.get("/admin/api/v1/me").status_code == 200     # 有活動：閒置計時重來
    clock.advance(8 * 3600 + 5)
    assert client.get("/admin/api/v1/me").status_code == 401


def test_session_absolute_expiry(authed, clock):
    client, _ = authed
    for _ in range(3):
        clock.advance(7 * 3600)
        assert client.get("/admin/api/v1/me").status_code == 200
    clock.advance(3 * 3600 + 5)                                 # 建立後超過 24 小時
    assert client.get("/admin/api/v1/me").status_code == 401


def test_new_login_replaces_old_session(client):
    first = login(client)
    old_sid = client.cookies.get(SID_COOKIE)
    second = login(client)
    assert second.status_code == 200 and client.cookies.get(SID_COOKIE) != old_sid
    client.cookies.set(SID_COOKIE, old_sid)
    assert client.get("/admin/api/v1/me").status_code == 401
    assert first.json()["csrf"] != second.json()["csrf"]


def test_audit_log_written_without_secrets(client):
    login(client, "wrong-password-should-not-be-logged")
    res = login(client)
    csrf = res.json()["csrf"]
    sid = client.cookies.get(SID_COOKIE)
    login_csrf = res.request.headers["x-csrf-token"]
    client.get("/admin/api/v1/status/summary")
    client.post("/admin/api/v1/logout", headers={"X-CSRF-Token": csrf})
    client.post("/admin/api/v1/logout")                        # 未登入的非 GET 也要記
    raw = (client.app.state.settings.data_dir / "audit.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in raw.splitlines()]
    for secret in (PASSWORD, "wrong-password-should-not-be-logged", sid, csrf, login_csrf, VOXLINK_TOKEN):
        assert secret not in raw
    assert all(set(r) == {"ts", "request_id", "ip", "actor", "action", "target", "result"} for r in rows)
    got = [(r["action"], r["result"], r["actor"]) for r in rows]
    assert ("login", "fail", "-") in got
    assert ("login", "ok", "admin") in got
    assert ("logout", "ok", "admin") in got
    assert ("POST /admin/api/v1/logout", "401", "-") in got
    assert not any(r["action"].startswith("GET") for r in rows)  # GET 不記
    # 稽核 API 讀得到（新到舊）
    client2 = client
    login(client2)
    items = client2.get("/admin/api/v1/audit?limit=3").json()["items"]
    assert items[0]["action"] == "login" and len(items) == 3


def test_validation_error_does_not_echo_password(client):
    token = client.get("/admin/api/v1/login-csrf").json()["csrf"]
    long_pw = "fake-long-secret-" + "z" * 300
    res = client.post("/admin/api/v1/login", json={"password": long_pw}, headers={"X-CSRF-Token": token})
    assert res.status_code == 422
    assert long_pw not in res.text and "zzzz" not in res.text


def test_security_headers(authed):
    client, _ = authed
    for path in ("/admin/", "/admin/api/v1/me", "/admin/login"):
        res = client.get(path)
        csp = res.headers["content-security-policy"]
        assert "script-src 'self'" in csp and "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp
        assert res.headers["x-frame-options"] == "DENY"
        assert res.headers["cache-control"] == "no-store"
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-request-id"]


def test_login_csrf_cookie_is_strict(client):
    res = client.get("/admin/api/v1/login-csrf")
    cookie = next(v for k, v in res.headers.multi_items() if k == "set-cookie" and v.startswith(LOGIN_CSRF_COOKIE))
    assert "httponly" in cookie.lower() and "samesite=strict" in cookie.lower() and "path=/admin" in cookie.lower()


def test_password_hash_format_and_verify():
    stored = hash_password("fake-pw-1234567", n=2 ** 10)
    algo, n, r, p, salt, digest = stored.split("$")
    assert (algo, n, r, p) == ("scrypt", "1024", "8", "1")
    assert verify_password("fake-pw-1234567", stored)
    assert not verify_password("fake-pw-7654321", stored)
    for bad in ("", "scrypt$1$8$1$AAAA$AAAA", "md5$x", "scrypt$1024$8$1$!!$??"):
        assert not verify_password("anything", bad)


def test_missing_password_hash_never_logs_in(make_client):
    client = make_client(password_hash="")
    assert login(client).status_code == 401
    assert login(client, "").status_code == 422
