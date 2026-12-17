"""HTTP 入口。全部掛在 /agent 底下，反向代理只要轉一個路徑。"""
import hmac
import json
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import mcp_server
from .config import Settings, level_min
from .keys import APPS, Who
from .service import Reject, Service
from .web import canon, clean
from .workspace import ToolError

COOKIE = "omnis_agent"
BODY_MAX = 6_000_000
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'self'"


class RunIn(BaseModel):
    project: str
    input: str = Field(max_length=60_000)
    model: str = "auto"
    session: str = ""
    level_max: str = Field("", pattern="^(R[0-4])?$")
    images: list[str] = Field(default_factory=list, max_length=4)
    stream: bool = False
    web: bool = False
    mode: str = Field("", pattern="^(manual|edits|plan|auto)?$")
    effort: int = Field(-1, ge=-1, le=3)


class SearchIn(BaseModel):
    query: str = Field(max_length=300)
    topic: str = "general"
    max_results: int = 5


class FetchIn(BaseModel):
    url: str = Field(max_length=2000)


class LoginIn(BaseModel):
    key: str = Field(max_length=200)
    remember: bool = False


class DecisionIn(BaseModel):
    decision: str
    note: str = ""


class ToggleIn(BaseModel):
    enabled: bool


class PinIn(BaseModel):
    pinned: bool


class TitleIn(BaseModel):
    title: str = Field(min_length=1, max_length=40)


class KeyIn(BaseModel):
    app: str = "llm"
    purpose: str
    level: str = Field("", pattern="^(R[0-4])?$")
    days: int = Field(180, ge=1, le=365)


class BodyLimit:
    """邊收邊數，超過就停。不能只看 Content-Length，因為分段傳送可以不帶。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        size = dict(scope["headers"]).get(b"content-length", b"0")
        seen, over = 0, not size.isdigit() or int(size) > BODY_MAX
        answer = JSONResponse({"error": {"message": "內容太大", "type": "too_large"}}, 413)

        async def counted():
            nonlocal seen, over
            m = await receive()
            seen += len(m.get("body", b""))
            if seen > BODY_MAX:
                over = True
                return {"type": "http.disconnect"}
            return m

        async def guarded(m):
            if not over:                # 已經超量的話，裡面不管回什麼都不送，最後統一回 413
                await send(m)

        if not over:
            await self.app(scope, counted, guarded)
        if over:
            await answer(scope, receive, send)


def create(settings: Settings | None = None) -> FastAPI:
    s = settings or Settings()
    mcp = mcp_server.build()
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def life(app):
        app.state.svc = Service(s)
        await app.state.svc.start()
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            await app.state.svc.stop()

    app = FastAPI(title="OMNIS Agent", lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)

    def svc() -> Service:
        return app.state.svc

    def identify(request: Request, app_code: str = "llm") -> Who | None:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return svc().keys.check(auth[7:].strip(), app_code)
        token = request.cookies.get(COOKIE)
        who = svc().keys.from_cookie(token) if token else None
        return who if who and who.app in ("all", app_code) else None

    def set_login(response: Response, token: str, age: int | None) -> None:
        response.set_cookie(COOKIE, token, max_age=age, httponly=True, samesite="strict", secure=s.secure_cookie, path="/agent")

    def me(request: Request) -> Who:
        who = identify(request)
        if not who:
            raise Reject(401, "請先登入，或檢查金鑰是不是過期了。")
        return who

    def admin(who: Who = Depends(me)) -> Who:
        if not who.admin:
            raise Reject(403, "只有管理者能做這件事。")
        return who

    @app.exception_handler(Reject)
    async def rejected(_, e: Reject):
        return JSONResponse({"error": {"message": e.message, "type": "rejected"}}, e.code)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path.startswith("/agent/mcp") and not identify(request):
            return JSONResponse({"error": {"message": "需要金鑰", "type": "unauthorized"}}, 401)
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Content-Security-Policy", CSP)
        if request.url.path.startswith("/agent/api"):
            resp.headers["Cache-Control"] = "no-store"     # 共用電腦上，登出後按上一頁也看不到
        return resp

    app.add_middleware(BodyLimit)

    # ── 登入與金鑰 ─────────────────────────────
    @app.post("/agent/api/login")
    async def login(body: LoginIn, response: Response):
        who = svc().keys.check(body.key.strip())
        if not who:
            raise Reject(401, "金鑰不對、過期，或不能用在地端 LLM。")
        set_login(response, *svc().keys.login(who, body.remember))
        return {"handle": who.handle, "name": who.name, "admin": who.admin}

    @app.post("/agent/api/logout")
    async def logout(request: Request, response: Response):
        svc().keys.logout(request.cookies.get(COOKIE, ""))
        response.delete_cookie(COOKIE, path="/agent")
        return {"ok": True}

    @app.get("/agent/api/me")
    async def whoami(request: Request, response: Response, who: Who = Depends(me)):
        # 每次打開網頁都會問這裡，順便把登入往後延
        token = request.cookies.get(COOKIE)
        age = svc().keys.renew(token) if token else None
        if age:
            set_login(response, token, age)
        return {"handle": who.handle, "name": who.name, "role": who.role, "level": who.level, "admin": who.admin}

    @app.get("/agent/api/auth/verify")
    async def verify(request: Request, app: str = "llm"):
        """給反向代理的 auth_request 用：同一把金鑰就能用在 /v1 和其他應用。"""
        if app not in APPS:
            return Response(status_code=403)
        who = identify(request, app)
        if not who:
            return Response(status_code=401)
        return Response(status_code=204, headers={"X-Omnis-User": who.handle, "X-Omnis-Key": who.key_id})

    @app.get("/agent/api/keys")
    async def my_keys(who: Who = Depends(me)):
        return {"keys": svc().keys.list_keys(who.handle), "apps": APPS}

    @app.post("/agent/api/keys")
    async def new_key(body: KeyIn, who: Who = Depends(me)):
        if who.app != "all":
            raise Reject(403, "要用通用金鑰登入才能發新的金鑰。")
        try:
            return {"key": svc().keys.issue(who.handle, body.app, body.purpose, level_min(body.level or who.level, who.level), body.days)}
        except ValueError as e:
            raise Reject(400, str(e))

    @app.delete("/agent/api/keys/{key_id}")
    async def drop_key(key_id: str, who: Who = Depends(me)):
        if not svc().keys.revoke(key_id, None if who.admin else who.handle):
            raise Reject(404, "沒有這把金鑰")
        return {"ok": True}

    # ── 清單 ───────────────────────────────────
    @app.get("/agent/api/agents")
    async def agents(who: Who = Depends(me)):
        return svc().agent_list(who)

    @app.get("/agent/api/models")
    async def models(who: Who = Depends(me)):
        try:
            live = await svc().llm.models()
        except Exception:
            live = None
        return {"online": live is not None,
                "models": [{**m, "ready": None if live is None else m["id"] in live} for m in svc().router.models()]}

    @app.get("/agent/api/projects")
    async def projects(who: Who = Depends(me)):
        pins = {r["project"] for r in svc().store.q("SELECT project FROM pins WHERE owner=?", who.handle)}
        rows = [{"name": p.name, "level_max": p.level_max, "industry": p.industry, "pinned": p.name in pins, "checks": list(p.checks),
                 "web": p.web and who.role != "guest"}
                for p in s.projects().values() if p.visible_to(who.handle) or who.admin]
        return sorted(rows, key=lambda p: (not p["pinned"], p["name"]))

    @app.put("/agent/api/projects/{name}/pin")
    async def pin(name: str, body: PinIn, who: Who = Depends(me)):
        sql = "INSERT OR IGNORE INTO pins VALUES(?,?)" if body.pinned else "DELETE FROM pins WHERE owner=? AND project=?"
        svc().store.q(sql, who.handle, name)
        return {"ok": True}

    @app.get("/agent/api/tools")
    async def tools(who: Who = Depends(me)):
        return svc().toolbox()

    @app.put("/agent/api/tools/{kind}/{name}")
    async def toggle(kind: str, name: str, body: ToggleIn, who: Who = Depends(admin)):
        await svc().toggle(kind, name, body.enabled, who.handle)
        return svc().toolbox()

    # ── 執行 ───────────────────────────────────
    def sse(tid: str) -> StreamingResponse:
        async def lines():
            async for e in svc().watch(tid):
                yield ": ping\n\n" if e["event"] == "ping" else f"data: {json.dumps(e, ensure_ascii=False)}\n\n"
        return StreamingResponse(lines(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/agent/api/agents/{agent}/run", status_code=202)
    async def run(agent: str, body: RunIn, who: Who = Depends(me)):
        t = await svc().submit(who, agent, body.project, body.input, body.model, body.session, body.level_max, body.images, body.web, body.mode, body.effort)
        return sse(t["task_id"]) if body.stream else t

    @app.get("/agent/api/sessions")
    async def sessions(who: Who = Depends(me)):
        return [dict(r) for r in svc().store.q("SELECT * FROM sessions WHERE owner=? ORDER BY updated DESC LIMIT 200", who.handle)]

    @app.get("/agent/api/sessions/{sid}")
    async def session(sid: str, who: Who = Depends(me)):
        ses = svc().own_session(who, sid)
        rows = svc().store.tasks(who.handle, session=sid, limit=100)
        return {**ses, "tasks": [{**t, "events": svc().store.events(t["task_id"])} for t in reversed(rows)]}

    @app.put("/agent/api/sessions/{sid}")
    async def rename_session(sid: str, body: TitleIn, who: Who = Depends(me)):
        svc().own_session(who, sid)
        title = " ".join(body.title.split())
        if not title:
            raise Reject(400, "名稱是空的")
        svc().store.q("UPDATE sessions SET title=? WHERE id=?", title, sid)
        return {"ok": True}

    @app.delete("/agent/api/sessions/{sid}")
    async def drop_session(sid: str, who: Who = Depends(me)):
        await svc().drop_session(who, sid)
        return {"ok": True}

    @app.get("/agent/api/usage")
    async def usage(days: int = Query(30, ge=1, le=365), who: Who = Depends(me)):
        """自己的用量；管理者看得到每個人的。"""
        return {"days": days, "rows": svc().store.usage(None if who.admin else who.handle, days)}

    @app.get("/agent/api/tasks")
    async def tasks(status: str = "", owner: str = "me", who: Who = Depends(me)):
        return svc().store.tasks(None if owner == "all" and who.admin else who.handle, status)

    @app.get("/agent/api/tasks/{tid}")
    async def task(tid: str, who: Who = Depends(me)):
        return {**svc()._owned(who, tid), "events": svc().store.events(tid)}

    @app.get("/agent/api/tasks/{tid}/events")
    async def events(tid: str, who: Who = Depends(me)):
        svc()._owned(who, tid)
        return sse(tid)

    @app.post("/agent/api/tasks/{tid}/approve")
    async def approve(tid: str, body: DecisionIn, who: Who = Depends(me)):
        return await svc().approve(who, tid, body.decision, body.note)

    @app.post("/agent/api/tasks/{tid}/cancel")
    async def cancel(tid: str, who: Who = Depends(me)):
        return await svc().cancel(who, tid)

    @app.get("/agent/api/health")
    async def health():
        """不用登入，給監控用，所以只回有沒有活著。"""
        return {"ok": True}

    # ── 網站對話查資料用的兩個工具（沒有選實驗室專案的一般對話）──
    hits: list[float] = []

    def tools_user(request: Request) -> None:
        given = request.headers.get("authorization", "")[7:].strip()
        if not (s.tools_key and hmac.compare_digest(given.encode(), s.tools_key.encode())) and not identify(request):
            raise Reject(401, "需要金鑰")
        now = time.monotonic()
        hits[:] = [t for t in hits if now - t < 60]
        if len(hits) >= s.tools_per_min:
            raise Reject(429, "查詢太頻繁，稍後再試")
        hits.append(now)

    @app.exception_handler(ToolError)
    async def tool_failed(_, e: ToolError):
        return JSONResponse({"error": str(e)}, 400)

    @app.post("/tools/search", dependencies=[Depends(tools_user)])
    async def tools_search(body: SearchIn):
        rows = []
        for r in await svc().web.search(clean(body.query), body.topic == "news"):
            try:
                rows.append({"title": r["title"][:120], "url": canon(r["url"]), "snippet": r["text"][:300], **({"date": r["date"]} if r["date"] else {})})
            except ToolError:
                continue
        return {"source": svc().web.source, "results": rows[:max(1, min(body.max_results, 8))]}

    @app.post("/tools/fetch", dependencies=[Depends(tools_user)])
    async def tools_fetch(body: FetchIn):
        p = await svc().web.page(body.url)
        return {"url": p["url"], "title": p["title"], "text": p["text"][:6000], "truncated": len(p["text"]) > 6000}

    # ── 網頁 ───────────────────────────────────
    app.mount("/agent/mcp", mcp_app)

    @app.get("/agent")
    async def home():
        return RedirectResponse("/agent/")

    @app.get("/agent/")
    async def page():
        return FileResponse(s.web_dir / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/agent/{name}")
    async def asset(name: str):
        # 類型自己寫明：有些 Windows 電腦會把 .js 猜成純文字，瀏覽器就不執行
        kind = {"app.js": "text/javascript", "app.css": "text/css"}.get(name)
        if not kind:
            raise Reject(404, "沒有這個頁面")
        return FileResponse(s.web_dir / name, media_type=kind, headers={"Cache-Control": "no-cache"})

    return app
