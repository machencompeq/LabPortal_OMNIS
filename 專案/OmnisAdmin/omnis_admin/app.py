"""OMNIS 整合後台 API 與網頁。

部署：容器 omnis-admin，NPM 把 https://omnis.../admin/ 原路徑（不去掉前綴）轉進來。
所有路由都掛在 Settings.prefix（預設 /admin）底下；前端一律用相對網址。

安全層（規格見 README.md「安全設計」與 docs/資安檢查.md）：
- 伺服器端 session（httponly、SameSite=Strict、path=/admin），每個 API 請求都重新驗證。
- 非 GET 一律要 CSRF token；有 Origin 標頭時必須同源。
- 登入失敗每 IP 15 分鐘 5 次。
- 每個非 GET 與登入／登出寫稽核紀錄（不含密碼、token、cookie）。
- 狀態 API 只讀，敏感值只回「已設定／未設定」。
"""

import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated, Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import __version__
from .audit import AuditLog
from .notes import Notes
from .probes import Prober, http_get
from .security import Identity, LoginLimiter, SessionStore, client_ip, same, verify_password
from .settings import Settings

STATIC = Path(__file__).parent / "static"
SID_COOKIE = "omnis_admin_sid"
LOGIN_CSRF_COOKIE = "omnis_admin_login_csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "font-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "X-Robots-Tag": "noindex, nofollow",
    "Cache-Control": "no-store",
}


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=256)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def create_app(settings: Settings | None = None, *, fetch: Callable | None = None,
               clock: Callable[[], float] = time.time) -> FastAPI:
    cfg = settings or Settings()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    store = SessionStore(cfg.data_dir / "sessions.db", cfg.session_idle_s, cfg.session_max_s, clock)
    limiter = LoginLimiter(cfg.login_max_fail, cfg.login_window_s, clock)
    audit = AuditLog(cfg.data_dir / "audit.jsonl")
    prober = Prober(cfg, fetch or http_get, clock)
    notes = Notes(cfg.notes_file)
    P = cfg.prefix

    app = FastAPI(title="OMNIS 整合後台", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None, redirect_slashes=False)
    app.state.settings, app.state.store, app.state.limiter = cfg, store, limiter
    app.state.audit, app.state.prober = audit, prober

    # ── 共用：request ID、IP、同源檢查、安全標頭、非 GET 稽核 ─────────────
    @app.middleware("http")
    async def guard(request: Request, call_next):
        request.state.request_id = secrets.token_hex(8)
        request.state.ip = client_ip(request.headers, request.client.host if request.client else None,
                                     cfg.trust_proxy)
        request.state.actor = "-"
        request.state.audited = False
        unsafe = request.method not in SAFE_METHODS
        response: Response
        try:
            origin = request.headers.get("origin")
            if unsafe and origin is not None and urlsplit(origin).netloc != request.headers.get("host", ""):
                response = JSONResponse({"detail": "來源不符"}, status_code=403)
            else:
                response = await call_next(request)
        except Exception:
            if unsafe and not request.state.audited:
                _audit(request, f"{request.method} {request.url.path}", "error")
            raise
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        response.headers["X-Request-ID"] = request.state.request_id
        if unsafe and not request.state.audited:
            route = request.scope.get("route")
            _audit(request, f"{request.method} {getattr(route, 'path', request.url.path)}", str(response.status_code))
        return response

    def _audit(request: Request, action: str, result: str, actor: str | None = None) -> None:
        request.state.audited = True
        audit.write(request_id=request.state.request_id, ip=request.state.ip,
                    actor=actor or request.state.actor, action=action, target=request.url.path, result=result)

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError):
        # 不用 FastAPI 預設格式：它會把送來的值（可能是密碼）原樣回傳
        return JSONResponse({"detail": "輸入格式錯誤"}, status_code=422)

    # ── 身份 ───────────────────────────────────────────────────────
    def current_admin(request: Request) -> Identity:
        """唯一的授權接縫：之後換校內 SSO／RBAC 時只改這裡（回傳的 Identity 加上角色與範圍）。"""
        ident = store.get(request.cookies.get(SID_COOKIE, ""))
        if ident is None:
            raise HTTPException(401, "需要登入")
        request.state.actor = ident.actor
        if request.method not in SAFE_METHODS and not same(request.headers.get("x-csrf-token", ""), ident.csrf):
            raise HTTPException(403, "CSRF 驗證失敗，請重新整理頁面")
        return ident

    Admin = Annotated[Identity, Depends(current_admin)]
    r = APIRouter(prefix=P)

    # ── 頁面與靜態檔 ─────────────────────────────────────────────────
    def _page(name: str) -> FileResponse:
        return FileResponse(STATIC / name, media_type="text/html; charset=utf-8")

    def _logged_in(request: Request) -> bool:
        return store.get(request.cookies.get(SID_COOKIE, "")) is not None

    if P:
        @app.get(P, include_in_schema=False)
        def to_slash():
            return RedirectResponse(P + "/", status_code=308)

    @r.get("/", include_in_schema=False)
    def index(request: Request):
        if not _logged_in(request):
            return RedirectResponse(P + "/login", status_code=303)
        return _page("index.html")

    @r.get("/login", include_in_schema=False)
    def login_page(request: Request):
        if _logged_in(request):
            return RedirectResponse(P + "/", status_code=303)
        return _page("login.html")

    @r.get("/healthz", include_in_schema=False)
    def healthz():
        return {"ok": True}

    public_assets = {"app.css": "text/css; charset=utf-8", "login.js": "text/javascript; charset=utf-8"}
    private_assets = {"app.js": "text/javascript; charset=utf-8", "apps.js": "text/javascript; charset=utf-8"}

    @r.get("/static/{name}", include_in_schema=False)
    def static(name: str, request: Request):
        if name in public_assets:
            return FileResponse(STATIC / name, media_type=public_assets[name])
        if name not in private_assets:
            raise HTTPException(404, "找不到")
        current_admin(request)            # 後台程式只給登入後的人
        path = STATIC / name
        if name == "apps.js" and cfg.apps_js and Path(cfg.apps_js).is_file():
            path = Path(cfg.apps_js)      # 掛載的最新 portal/apps.js
        return FileResponse(path, media_type=private_assets[name])

    # ── 登入／登出 ─────────────────────────────────────────────────
    @r.get("/api/v1/login-csrf")
    def login_csrf():
        """登入表單的 double-submit CSRF：cookie 與標頭要一致。"""
        token = secrets.token_urlsafe(32)
        resp = JSONResponse({"csrf": token})
        resp.set_cookie(LOGIN_CSRF_COOKIE, token, max_age=3600, httponly=True, secure=cfg.secure_cookie,
                        samesite="strict", path=cfg.cookie_path)
        return resp

    @r.post("/api/v1/login")
    def login(body: LoginIn, request: Request):
        ip = request.state.ip
        if not same(request.headers.get("x-csrf-token", ""), request.cookies.get(LOGIN_CSRF_COOKIE, "")):
            _audit(request, "login", "csrf_rejected")
            raise HTTPException(403, "CSRF 驗證失敗，請重新整理頁面")
        wait = limiter.retry_after(ip)
        if wait:
            _audit(request, "login", "rate_limited")
            raise HTTPException(429, f"登入失敗太多次，請 {wait // 60 + 1} 分鐘後再試", headers={"Retry-After": str(wait)})
        if not verify_password(body.password, cfg.password_hash):
            limiter.fail(ip)
            _audit(request, "login", "fail" if cfg.password_hash else "fail_not_configured")
            raise HTTPException(401, "密碼錯誤")
        limiter.reset(ip)
        old = request.cookies.get(SID_COOKIE)
        if old:                              # 換新 session，防 session fixation
            store.delete(store.key(old))
        sid, ident = store.create(cfg.admin_user)
        request.state.actor = ident.actor
        _audit(request, "login", "ok")
        resp = JSONResponse({"ok": True, "actor": ident.actor, "csrf": ident.csrf})
        resp.set_cookie(SID_COOKIE, sid, max_age=cfg.session_max_s, httponly=True, secure=cfg.secure_cookie,
                        samesite="strict", path=cfg.cookie_path)
        resp.delete_cookie(LOGIN_CSRF_COOKIE, path=cfg.cookie_path)
        return resp

    @r.post("/api/v1/logout")
    def logout(admin: Admin, request: Request):
        store.delete(admin.session_key)
        _audit(request, "logout", "ok")
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(SID_COOKIE, path=cfg.cookie_path, secure=cfg.secure_cookie, httponly=True,
                           samesite="strict")
        return resp

    @r.get("/api/v1/me")
    def me(admin: Admin):
        return {"actor": admin.actor, "role": admin.role, "csrf": admin.csrf,
                "idle_expires_at": _iso(admin.idle_expires_at), "expires_at": _iso(admin.expires_at)}

    # ── 設定狀態（只回已設定／未設定）───────────────────────────────
    @r.get("/api/v1/config")
    def config(admin: Admin):
        services, err = prober.services_file.load()
        notes_state = notes.render()["status"] if cfg.notes_file else "not_configured"
        return {"version": __version__, "cache_ttl_s": cfg.cache_ttl_s, "probe_timeout_s": cfg.probe_timeout_s,
                "items": [
                    {"id": "password_hash", "label": "管理密碼雜湊", "configured": bool(cfg.password_hash)},
                    {"id": "secure_cookie", "label": "Cookie 只走 HTTPS", "configured": cfg.secure_cookie},
                    {"id": "trust_proxy", "label": "信任 NPM 的來源 IP", "configured": cfg.trust_proxy},
                    {"id": "voxlink_url", "label": "VoxLink 位址", "configured": bool(cfg.voxlink_url)},
                    {"id": "voxlink_token", "label": "VoxLink 讀取金鑰", "configured": bool(cfg.voxlink_token)},
                    {"id": "gate_url", "label": "GPU 仲裁器位址", "configured": bool(cfg.gate_url)},
                    {"id": "imagegen_url", "label": "生圖服務狀態", "configured": bool(cfg.imagegen_url),
                     "detail": "經仲裁器轉送" if cfg.imagegen_via_gate and cfg.imagegen_url else ""},
                    {"id": "services_file", "label": "服務探針清單", "configured": err is None,
                     "detail": f"{len(services)} 項" if err is None else err},
                    {"id": "notes_file", "label": "主機與營運筆記", "configured": notes_state == "ok",
                     "detail": "" if notes_state == "ok" else notes_state},
                    {"id": "apps_js", "label": "應用登錄表", "configured": True,
                     "detail": "掛載檔" if cfg.apps_js and Path(cfg.apps_js).is_file() else "映像內副本"},
                ]}

    # ── 唯讀狀態 ───────────────────────────────────────────────────
    def envelope(**payload) -> dict:
        return {"schema_version": 1, "now": prober.now_iso(), **payload}

    @r.get("/api/v1/status/summary")
    def status_summary(admin: Admin):
        return envelope(**prober.summary())

    @r.get("/api/v1/status/services")
    def status_services(admin: Admin):
        return envelope(**prober.services())

    @r.get("/api/v1/status/compute")
    def status_compute(admin: Admin):
        return envelope(items=prober.compute())

    @r.get("/api/v1/status/voxlink")
    def status_voxlink(admin: Admin):
        return envelope(items=[prober.voxlink()])

    @r.get("/api/v1/notes")
    def get_notes(admin: Admin):
        return notes.render()

    @r.get("/api/v1/audit")
    def get_audit(admin: Admin, limit: int = Query(100, ge=1, le=500)):
        return {"items": audit.tail(limit)}

    app.include_router(r)
    app.state.router = r          # 測試用：列出所有路由
    return app
