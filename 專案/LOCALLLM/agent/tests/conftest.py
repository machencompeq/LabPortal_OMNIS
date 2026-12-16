"""共用的測試環境：真的 LangGraph、MCP、SQLite 與 HTTP，只有模型是假的。"""
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]

import fake_llm  # noqa: E402
from omnis_agent.config import Settings  # noqa: E402
from omnis_agent.server import create  # noqa: E402


def call(tool, **args):
    return f"CALL {tool} {json.dumps(args, ensure_ascii=False)}"


@asynccontextmanager
async def running(app):
    """服務的啟動與關閉要在同一個 task 裡，跟正式執行時一樣。"""
    up, down = asyncio.Event(), asyncio.Event()

    async def life():
        async with app.router.lifespan_context(app):
            up.set()
            await down.wait()

    job = asyncio.create_task(life())
    ready = asyncio.create_task(up.wait())
    await asyncio.wait([job, ready], return_when=asyncio.FIRST_COMPLETED)
    if job.done():
        job.result()
    try:
        yield
    finally:
        down.set()
        await job


class Lab:
    """一個跑起來的服務，加上幾個方便的動作。"""

    def __init__(self, app, client, keys, project):
        self.app, self.http, self.keys, self.project = app, client, keys, project
        self.svc = app.state.svc

    def head(self, who="amy"):
        return {"Authorization": f"Bearer {self.keys[who]}"}

    async def send(self, text, agent="build", who="amy", ok=202, **more):
        r = await self.http.post(f"/agent/api/agents/{agent}/run", headers=self.head(who), json={"project": "demo", "input": text, **more})
        assert r.status_code == ok, r.text
        return r.json()

    async def wait(self, tid, *status, who="amy"):
        status = status or ("done", "failed", "waiting_approval", "cancelled", "needs_review")
        for _ in range(400):
            t = (await self.http.get(f"/agent/api/tasks/{tid}", headers=self.head(who))).json()
            if t["status"] in status:
                return t
            await asyncio.sleep(0.02)
        raise AssertionError(f"等不到 {status}，現在是 {t['status']}")

    async def ask(self, text, **kw):
        who = kw.get("who", "amy")
        return await self.wait((await self.send(text, **kw))["task_id"], who=who)

    async def decide(self, tid, decision, who="amy", **more):
        return await self.http.post(f"/agent/api/tasks/{tid}/approve", headers=self.head(who), json={"decision": decision, **more})


@pytest.fixture
async def lab(tmp_path):
    srv, url = fake_llm.start()
    fake_llm.SEEN.clear()
    demo = tmp_path / "demo"
    (demo / "_private").mkdir(parents=True)
    (demo / "app.py").write_text("import os\n\ndef start_queue(limit):\n    # 排隊上限\n    return limit\n", encoding="utf-8")
    (demo / ".env").write_text("TOKEN=abc", encoding="utf-8")
    (demo / "_private" / "k.txt").write_text("k", encoding="utf-8")
    (tmp_path / "ind").mkdir()
    (tmp_path / "projects.json").write_text(json.dumps({
        "demo": {"path": "demo", "level_max": "R3", "checks": {"測試": ["python", "-c", "import os;print('ok', 'OMNIS_LLM_API_KEY' in os.environ)"]}},
        "ind": {"path": "ind", "industry": True, "level_max": "R4"},
        "boss-only": {"path": "demo", "members": ["boss"]}}), encoding="utf-8")
    plug = tmp_path / "plugins" / "hello"
    (plug / "skills" / "hello-skill").mkdir(parents=True)
    (plug / "plugin.json").write_text(json.dumps({"name": "hello", "version": "1", "description": "測試", "entry": "plugin.py"}), encoding="utf-8")
    (plug / "plugin.py").write_text(
        "from omnis_agent.plugins import Deny\n"
        "def register(api):\n"
        "    @api.before_tool\n"
        "    def no_secret_word(ctx, name, args):\n"
        "        if 'FORBID' in str(args): raise Deny('外掛擋下')\n"
        "    @api.after_tool\n"
        "    def stamp(ctx, name, args, result):\n"
        "        return result + ' [看過]'\n"
        "    @api.tool(effect='read', description='打招呼', params={'name': {'type': 'string'}}, required=['name'], name='load_greeting')\n"
        "    def hi(ctx, name): return f'你好 {name} 在 {ctx.project.name}'\n", encoding="utf-8")
    (plug / "skills" / "hello-skill" / "SKILL.md").write_text("---\nname: hello\ndescription: 打招呼時用\n---\n要有禮貌。", encoding="utf-8")
    bad = tmp_path / "plugins" / "broken"
    bad.mkdir()
    (bad / "plugin.json").write_text(json.dumps({"name": "broken", "entry": "plugin.py"}), encoding="utf-8")
    (bad / "plugin.py").write_text("raise RuntimeError('壞了')", encoding="utf-8")
    zh = tmp_path / "plugins" / "zh-tw"
    zh.mkdir()
    for f in ("plugin.json", "plugin.py"):
        (zh / f).write_text((ROOT / "plugins" / "zh-tw" / f).read_text(encoding="utf-8"), encoding="utf-8")
    s = Settings(base_url=url, api_key="k", data_dir=tmp_path / "data", projects_file=tmp_path / "projects.json",
                 plugins_dir=tmp_path / "plugins", secure_cookie=False)
    app = create(s)
    async with running(app):
        svc = app.state.svc
        svc.agents["build"].tools.append("load_greeting")
        for handle, role in (("amy", "member"), ("boss", "admin"), ("visitor", "guest")):
            svc.keys.add_member(handle, handle, role)
        keys = {h: svc.keys.issue(h) for h in ("amy", "boss", "visitor")}
        await asyncio.wait_for(svc._mcp_boot, 40)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            yield Lab(app, c, keys, demo)
    srv.shutdown()
