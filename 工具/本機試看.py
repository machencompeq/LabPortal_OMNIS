# -*- coding: utf-8 -*-
"""用假資料在自己電腦打開網頁，給照圖施工和拍成品截圖用。不連正式站、不用金鑰。

python 工具/本機試看.py voxlink   http://127.0.0.1:8771/（VoxLink）、http://127.0.0.1:8771/learn/（歷年課程）
python 工具/本機試看.py admin     http://127.0.0.1:8772/admin/（密碼印在畫面上，是假的）
python 工具/本機試看.py portal    http://127.0.0.1:8773/
python 工具/本機試看.py chat      http://127.0.0.1:8774/#/chat（對話、模式、實驗室專案；模型與網頁都是假的，金鑰印在畫面上）
按 Ctrl+C 結束。第一次會準備環境，要幾分鐘。
© 2026 Ming-An Chen. All rights reserved.
"""
import contextlib
import datetime as dt
import json
import mimetypes
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPS = {"voxlink": ("VoxLink", "requirements-server.txt"), "admin": ("OmnisAdmin", "requirements.txt"), "chat": ("LOCALLLM/agent", "requirements.txt")}


def voxlink(tmp):
    import test_library as fake
    import uvicorn
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from voxlink.api import create_app
    from voxlink.models import Recording
    from voxlink.settings import Settings

    cfg = Settings(data_dir=tmp, admin_token="fake", worker_token="fake-w", notedistill_token="fake-n", secure_cookie=False, open_access=True)
    app, lib = create_app(cfg), "/api/v1/library"
    with TestClient(app) as c:
        c.post("/api/v1/courses/import", files={"file": ("c.ics", fake.ICS.encode(), "text/calendar")}).raise_for_status()
        term = next(t["id"] for t in c.get(lib + "/tree").json()["terms"] if t["code"] == "115-1")
        for n, course in enumerate(c.get(lib + "/tree", params={"term_id": term}).json()["courses"]):
            for week in range(1, 14):
                for kind, name, body in (("slides", "第%d週投影片.pdf", fake.PDF), ("note", "第%d週筆記.md", "# 重點\n示範內容".encode())):
                    if (week + n) % (2 if kind == "note" else 5):   # 故意缺幾週，才看得出完整度
                        c.post(lib + "/items", data={"course_id": str(course["id"]), "kind": kind, "week": str(week)},
                               files={"file": (name % week, body + str(week).encode(), "application/octet-stream")}).raise_for_status()
    with Session(create_engine(cfg.db_url)) as s:
        for n, (course, first) in enumerate((("機器學習", dt.datetime(2026, 9, 15, 1)), ("永續發展", dt.datetime(2026, 9, 17, 6)))):
            for week in (2, 3, 4, 6, 7, 10, 11, 12, 13, 14):
                state = "completed" if week < 13 else "needs_review" if week == 13 else ("transcribing", "queued")[n]
                done = state in ("completed", "needs_review")
                s.add(Recording(owner_id=1, original_filename="%s_第%d週.m4a" % (course, week), size_bytes=48_000_000, duration_s=9600,
                                recorded_at=first + dt.timedelta(weeks=week - 1), status=state, term="115-1", course_name=course, week=week,
                                course_confirmed=True, match_source="schedule", audio_sha256="%064d" % (n * 100 + week),
                                asr_model="large-v3" if done else "", transcript_version=int(done)))
        s.commit()
    print("VoxLink   http://127.0.0.1:8771/\n歷年課程  http://127.0.0.1:8771/learn/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8771, log_level="warning")


def admin(tmp):
    import conftest as fake
    import uvicorn

    services = tmp / "services.json"
    services.write_text(json.dumps({"services": [
        {"id": "portal", "name": "OMNIS Portal", "url": "http://fake-portal/", "expect_status": 200},
        {"id": "broken", "name": "示範：壞掉的服務", "url": "http://fake-broken/", "app_id": "WEBAPP-02"}]}), encoding="utf-8")
    cfg = fake.Settings(password_hash=fake.PASSWORD_HASH, data_dir=tmp / "data", prefix="/admin", secure_cookie=False, trust_proxy=False,
                        services_file=str(services), notes_file="", apps_js=str(ROOT / "portal" / "apps.js"), voxlink_url=fake.VOXLINK_URL,
                        voxlink_token=fake.VOXLINK_TOKEN, gate_url=fake.GATE_URL, imagegen_url="")
    print("管理後台  http://127.0.0.1:8772/admin/\n假密碼    " + fake.PASSWORD, flush=True)
    uvicorn.run(fake.create_app(cfg, fetch=fake.FakeUpstream(fake.healthy_routes())), host="127.0.0.1", port=8772, log_level="warning")


def chat(tmp):
    import fake_llm
    import httpx
    import uvicorn
    from fastapi import FastAPI, Request
    from fastapi.responses import StreamingResponse
    from fastapi.staticfiles import StaticFiles
    from omnis_agent.config import Settings
    from omnis_agent.server import create
    from omnis_agent.web import canon

    demo = tmp / "demo"
    demo.mkdir()
    (demo / "app.py").write_text("def start_queue(limit):\n    # 排隊上限\n    return limit\n", encoding="utf-8")
    projects = tmp / "projects.json"
    projects.write_text(json.dumps({"示範專案": {"path": "demo", "level_max": "R3", "web": True, "checks": {"測試": ["python", "-c", "print('全部通過')"]}}}), encoding="utf-8")
    srv, url = fake_llm.start()
    app = create(Settings(base_url=url, api_key="fake", data_dir=tmp / "data", projects_file=projects, secure_cookie=False, tools_key="fake"))

    async def search(query, news=False):
        return [{"title": f"示範結果：{query}", "url": "https://example.com/a", "text": "這是假的搜尋結果。", "date": "2026-12-17"}]

    async def page(u):
        return {"url": canon(u), "title": "示範網頁", "text": "這是假的網頁內容。", "links": []}
    real = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def life(a):
        async with real(a) as state:
            svc = a.state.svc
            svc.web.search, svc.web.page = search, page
            svc.keys.add_member("demo", "示範同學", "member")
            print("對話      http://127.0.0.1:8774/#/chat\n對話金鑰  fake\n個人金鑰  " + svc.keys.issue("demo")
                  + '\n訊息裡寫一行 CALL 工具名 {參數}，假模型就會照做，例如：\n  CALL write_file {"path": "new.txt", "content": "第一行"}\n  CALL web_search {"query": "排隊"}', flush=True)
            yield state
    app.router.lifespan_context = life
    site = FastAPI()          # 跟正式站一樣分開送：/agent、/tools 給 Agent 服務，其他是 Portal

    @site.post("/v1/chat/completions")
    async def v1(request: Request):
        body = await request.body()

        async def relay():
            async with httpx.AsyncClient(timeout=60, trust_env=False) as c, c.stream("POST", url + "/chat/completions", content=body) as r:
                async for part in r.aiter_raw():
                    yield part
        return StreamingResponse(relay(), media_type="text/event-stream")

    mimetypes.add_type("text/javascript", ".js")
    site.mount("/", StaticFiles(directory=ROOT / "portal", html=True))

    async def front(scope, receive, send):
        mine = scope["type"] == "lifespan" or scope["path"].startswith(("/agent", "/tools/"))
        await (app if mine else site)(scope, receive, send)
    uvicorn.run(front, host="127.0.0.1", port=8774, log_level="warning")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    if which == "portal":
        print("Portal    http://127.0.0.1:8773/", flush=True)
        return subprocess.call([sys.executable, "-m", "http.server", "8773", "--bind", "127.0.0.1", "-d", str(ROOT / "portal")])
    if which not in APPS:
        print(__doc__)
        return 1
    folder = ROOT / "專案" / APPS[which][0]
    if os.environ.get("OMNIS_PREVIEW") != "1":   # 先換到那個服務的測試環境，再跑一次自己
        from test_all import python_for
        return subprocess.call([python_for(folder, APPS[which][1]), str(Path(__file__)), which], env={**os.environ, "OMNIS_PREVIEW": "1", "PYTHONUTF8": "1"})
    sys.path[:0] = [str(folder), str(folder / "tests")]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        {"voxlink": voxlink, "admin": admin, "chat": chat}[which](Path(tmp))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
