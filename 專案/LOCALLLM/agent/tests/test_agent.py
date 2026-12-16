"""整條路都用真的 LangGraph、MCP 與 HTTP 跑，只有模型是假的。

在 agent 資料夾執行：python -m pytest tests -q
"""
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
from omnis_agent import workspace as ws  # noqa: E402
from omnis_agent.config import Settings  # noqa: E402
from omnis_agent.router import Router  # noqa: E402
from omnis_agent.server import create  # noqa: E402

PNG = "data:image/png;base64,iVBORw0KGgo="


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


# ── 工作區 ─────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["../x", "a/../../x", "/etc/passwd", "C:/x", "\\\\host\\x", ".env", "sub/.env.local", "_private/k.txt", "我的金鑰.txt", ".git/config"])
def test_workspace_blocks(tmp_path, bad):
    with pytest.raises(ws.ToolError):
        ws.resolve(tmp_path, bad)


def test_workspace_allows(tmp_path):
    assert ws.resolve(tmp_path, "src/a.py") == (tmp_path / "src" / "a.py").resolve()
    assert ws.resolve(tmp_path, ".env.example")


# ── 查資料 ─────────────────────────────────────────────

async def test_search_then_read(lab):
    t = await lab.ask(call("search_project", query="排队 limit") + "\n" + call("read_project_file", path="app.py"), agent="ask")
    assert t["status"] == "done" and "def start_queue" in t["answer"]
    ends = [e for e in t["events"] if e["event"] == "tool_end"]
    assert "在 start_queue" in ends[0]["text"]                    # 簡體關鍵字也找得到，並附上所在函式
    assert t["tokens"]["in"] > 0 and t["denied"] == 0


async def test_secret_never_reaches_model(lab):
    t = await lab.ask(call("read_project_file", path=".env") + "\n" + call("search_project", query="TOKEN"))
    assert "機密檔" in next(e for e in t["events"] if e["event"] == "tool_end")["text"]
    assert "abc" not in json.dumps(fake_llm.SEEN)


async def test_nudge_when_not_reading(lab):
    t = await lab.ask("FORGET\n" + call("read_project_file", path="app.py"), agent="ask")
    assert any(e["event"] == "nudge" for e in t["events"]) and "start_queue" in t["answer"]


# ── 權限與核准 ─────────────────────────────────────────

async def test_edit_waits_then_applies(lab):
    before = (lab.project / "app.py").read_bytes()
    t = await lab.ask(call("edit_file", path="app.py", old="return limit", new="return limit + 1"))
    assert t["status"] == "waiting_approval" and (lab.project / "app.py").read_bytes() == before
    assert "+    return limit + 1" in t["pending"]["items"][0]["view"]["body"]
    assert (await lab.decide(t["task_id"], "approve")).status_code == 200
    t = await lab.wait(t["task_id"], "done")
    assert "limit + 1" in (lab.project / "app.py").read_text(encoding="utf-8") and "已修改" in t["answer"]


async def test_reject_keeps_file(lab):
    before = (lab.project / "app.py").read_bytes()
    t = await lab.ask(call("write_file", path="app.py", content="x"))
    await lab.decide(t["task_id"], "reject", note="不要動")
    t = await lab.wait(t["task_id"], "done")
    assert (lab.project / "app.py").read_bytes() == before and "不要動" in t["answer"]


async def test_changed_while_waiting(lab):
    t = await lab.ask(call("write_file", path="app.py", content="mine"))
    (lab.project / "app.py").write_text("別人剛改的", encoding="utf-8")
    await lab.decide(t["task_id"], "approve")
    t = await lab.wait(t["task_id"], "done")
    assert (lab.project / "app.py").read_text(encoding="utf-8") == "別人剛改的" and "被別人改過" in t["answer"]


async def test_guest_cannot_write(lab):
    t = await lab.ask(call("write_file", path="n.txt", content="x"), who="visitor")
    assert t["status"] == "done" and t["denied"] == 1 and not (lab.project / "n.txt").exists()
    names = [x["function"]["name"] for x in fake_llm.SEEN[-1]["tools"]]
    assert "write_file" not in names                              # 沒權限的工具連看都看不到


async def test_level_max_lowers(lab):
    t = await lab.ask(call("write_file", path="n.txt", content="x"), level_max="R0")
    assert t["denied"] == 1 and not (lab.project / "n.txt").exists()


async def test_other_people_cannot_touch(lab):
    t = await lab.ask(call("write_file", path="n.txt", content="x"))
    assert (await lab.decide(t["task_id"], "approve", who="visitor")).status_code == 404
    assert (await lab.http.get(f"/agent/api/tasks/{t['task_id']}", headers=lab.head("visitor"))).status_code == 404
    await lab.send("嗨", project="boss-only", ok=404)


async def test_run_check_is_whitelist_and_clean_env(lab, monkeypatch):
    monkeypatch.setenv("OMNIS_LLM_API_KEY", "real")
    t = await lab.ask(call("run_check", name="rm -rf"))
    assert t["status"] == "done" and "只有" in t["answer"]
    t = await lab.ask(call("run_check", name="測試"))
    assert t["status"] == "waiting_approval"
    await lab.decide(t["task_id"], "approve")
    assert "ok False" in (await lab.wait(t["task_id"], "done"))["answer"]


async def test_approval_survives_restart(lab):
    """等核准時服務重啟，核准之後還接得下去。"""
    t = await lab.ask(call("write_file", path="n.txt", content="重啟後"))
    s = lab.svc.s
    app2 = create(s)
    async with running(app2):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://t") as c:
            lab2 = Lab(app2, c, lab.keys, lab.project)
            assert (await lab2.decide(t["task_id"], "approve")).status_code == 200
            await lab2.wait(t["task_id"], "done")
    assert (lab.project / "n.txt").read_text(encoding="utf-8") == "重啟後"


# ── MCP、外掛、Skills ──────────────────────────────────

async def test_mcp_tool_via_agent(lab):
    t = await lab.ask(call("omnis_list_apps", status="運作中"), agent="ops")
    assert t["status"] == "done" and "TOOL-01" in t["answer"], t
    box = (await lab.http.get("/agent/api/tools", headers=lab.head())).json()
    assert box["mcp"][0]["state"] == "已連線" and len(box["mcp"][0]["tools"]) == 5


async def test_mcp_off_for_industry(lab):
    t = await lab.ask(call("omnis_list_apps"), agent="ops", project="ind")
    assert t["denied"] == 1


async def test_mcp_http_needs_key_and_works(lab):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_doc", "arguments": {"path": "README.md", "lines": 2}}}
    head = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
    assert (await lab.http.post("/agent/mcp/", json=body, headers=head)).status_code == 401
    r = await lab.http.post("/agent/mcp/", json=body, headers=head | lab.head())
    assert r.status_code == 200 and "README.md 第 1" in r.text, r.text


async def test_mcp_unknown_effect_needs_approval(lab):
    server = lab.svc.hub.servers["omnis"]
    server.cfg = {**server.cfg, "default_effect": "write"}
    await lab.svc.hub.set_enabled("omnis", False)
    await lab.svc.hub.set_enabled("omnis", True)
    lab.svc.agents["ops"].level = "R2"
    assert (await lab.ask(call("omnis_list_apps"), agent="ops"))["status"] == "waiting_approval"


async def test_plugin_tool_hooks_and_toggle(lab):
    t = await lab.ask(call("load_greeting", name="小明"))
    assert "你好 小明 在 demo [看過]" in t["answer"]
    t = await lab.ask(call("write_file", path="n.txt", content="FORBID"))
    assert t["status"] == "done" and "外掛擋下" in t["answer"]
    url = "/agent/api/tools/plugin/hello"
    assert (await lab.http.put(url, json={"enabled": False}, headers=lab.head())).status_code == 403
    box = (await lab.http.put(url, json={"enabled": False}, headers=lab.head("boss"))).json()
    assert "load_greeting" not in [x["name"] for x in box["tools"]] and "hello-skill" not in [x["id"] for x in box["skills"]]
    assert (await lab.ask(call("load_greeting", name="小明")))["denied"] == 1


async def test_broken_plugin_is_contained(lab):
    box = (await lab.http.get("/agent/api/tools", headers=lab.head())).json()
    row = next(p for p in box["plugins"] if p["name"] == "broken")
    assert "壞了" in row["error"] and not row["enabled"]
    assert (await lab.http.put("/agent/api/tools/plugin/broken", json={"enabled": True}, headers=lab.head("boss"))).status_code == 409


async def test_zh_tw_plugin_converts_before_approval(lab):
    t = await lab.ask(call("write_file", path="n.md", content="这个软件的网络设置"))
    assert "這個" in t["pending"]["items"][0]["view"]["body"]
    await lab.decide(t["task_id"], "approve")
    await lab.wait(t["task_id"], "done")
    assert "這個" in (lab.project / "n.md").read_text(encoding="utf-8")


async def test_skills(lab):
    await lab.ask("嗨")
    system = fake_llm.SEEN[-1]["messages"][0]["content"]
    assert "omnis-commit" in system and "不要 push" not in system  # 只公告說明，不塞全文
    t = await lab.ask(call("load_skill", id="omnis-new-tool") + "\n" + call("read_skill_file", id="omnis-new-tool", path="references/plugin-example.md"))
    assert "外掛範例" in t["answer"]
    await lab.ask("/omnis-commit 幫我整理")
    assert "不要 push" in json.dumps(fake_llm.SEEN[-1]["messages"], ensure_ascii=False)
    await lab.http.put("/agent/api/tools/skill/omnis-commit", json={"enabled": False}, headers=lab.head("boss"))
    await lab.ask("嗨")
    assert "omnis-commit" not in fake_llm.SEEN[-1]["messages"][0]["content"]


# ── 模型與顯卡 ─────────────────────────────────────────

def test_router():
    r = Router(Settings().models_file)
    assert (r.pick("auto", "你好", False).model, r.pick("auto", "你好", False).think) == ("qwen3:14b", False)
    assert r.pick("auto", "為什麼會慢", False).think and r.pick("auto", "這是什麼", True).model == "gemma4:12b"
    assert r.pick("qwen3:14b-think", "x", False).think
    with pytest.raises(ValueError):
        r.pick("gpt-9", "x", False)


async def test_auto_model_on_the_wire(lab):
    await lab.ask("你好")
    assert fake_llm.SEEN[-1]["model"] == "qwen3:14b" and fake_llm.SEEN[-1]["reasoning_effort"] == "none"
    await lab.ask("分析這段程式")
    assert "reasoning_effort" not in fake_llm.SEEN[-1]
    t = await lab.ask("這張圖", images=[PNG])
    assert fake_llm.SEEN[-1]["model"] == "gemma4:12b" and "image_url" in json.dumps(fake_llm.SEEN[-1])
    await lab.ask("左邊那個呢", session=t["session"])               # 追問圖片，繼續用看得懂圖的模型
    assert fake_llm.SEEN[-1]["model"] == "gemma4:12b"
    await lab.send("圖", images=[PNG], model="qwen3:14b", ok=400)


async def test_gpu_wait_and_busy(lab):
    t = await lab.ask("GPUWAIT 你好")
    assert [e["text"] for e in t["events"] if e["event"] == "gpu_wait"][-1] == "顯卡忙：生圖使用中，你排第 1 位" and t["status"] == "done"
    t = await lab.ask("GPUBUSY")
    assert t["status"] == "failed" and "顯卡忙" in t["error_hint"]


async def test_long_history_fits_context(lab):
    (lab.project / "big.txt").write_text("這是一段很長的內容。" * 3000, encoding="utf-8")
    ses, text = "", call("read_project_file", path="big.txt", lines=200)
    for _ in range(4):
        t = await lab.ask("\n".join([text] * 4), **({"session": ses} if ses else {}))
        assert t["status"] == "done"
        ses = t["session"]
    from omnis_agent.graph import estimate
    for body in fake_llm.SEEN:
        size = estimate(json.dumps(body["messages"], ensure_ascii=False)) + estimate(json.dumps(body.get("tools", []), ensure_ascii=False))
        assert size < 16384 - 3072 + 600, size
        ids = {c["id"] for m in body["messages"] for c in m.get("tool_calls") or []}
        assert ids == {m["tool_call_id"] for m in body["messages"] if m["role"] == "tool"}   # 呼叫與結果要成對


# ── 排隊、取消、串流 ───────────────────────────────────

async def test_queue_cancel_and_session_lock(lab):
    a = await lab.send("SLOW " + "長" * 150)
    await lab.wait(a["task_id"], "running")
    b = await lab.send("第二件")
    assert lab.svc.store.task(b["task_id"])["eta_text"] == "前面還有 1 件"
    await lab.send("同一個工作階段", session=a["session"], ok=409)
    assert (await lab.http.post(f"/agent/api/tasks/{a['task_id']}/cancel", headers=lab.head())).json()["status"] == "cancelled"
    assert (await lab.wait(b["task_id"], "done"))["answer"]
    assert (await lab.ask("取消後繼續", session=a["session"]))["status"] == "done"


async def test_cancel_pending_then_continue(lab):
    t = await lab.ask(call("write_file", path="n.txt", content="x"))
    await lab.http.post(f"/agent/api/tasks/{t['task_id']}/cancel", headers=lab.head())
    t2 = await lab.ask("換個話題", session=t["session"])
    assert t2["status"] == "done" and not (lab.project / "n.txt").exists()


async def test_stream(lab):
    r = await lab.http.post("/agent/api/agents/build/run", headers=lab.head(), json={"project": "demo", "input": "你好", "stream": True})
    kinds = [json.loads(x[6:])["event"] for x in r.text.split("\n\n") if x.startswith("data: ")]
    assert kinds[0] == "model" and "token" in kinds and kinds[-1] == "end"


# ── 登入與金鑰 ─────────────────────────────────────────

async def test_key_name_scope_and_revoke(lab):
    k = (await lab.http.post("/agent/api/keys", headers=lab.head(), json={"app": "vox", "purpose": "phone"})).json()["key"]
    assert k.startswith("omnis_amy_vox_phone_")
    v = "/agent/api/auth/verify"
    r = await lab.http.get(v, params={"app": "vox"}, headers={"Authorization": f"Bearer {k}"})
    assert r.status_code == 204 and r.headers["x-omnis-user"] == "amy"
    assert (await lab.http.get(v, params={"app": "llm"}, headers={"Authorization": f"Bearer {k}"})).status_code == 401
    assert (await lab.http.get(v, params={"app": "vox"}, headers=lab.head())).status_code == 204      # 通用金鑰到處能用
    forged = k.replace("_amy_vox_", "_boss_all_")
    assert (await lab.http.get(v, headers={"Authorization": f"Bearer {forged}"})).status_code == 401
    rows = (await lab.http.get("/agent/api/keys", headers=lab.head())).json()["keys"]
    assert k not in json.dumps(rows) and rows[0]["label"].endswith("••••" + k[-4:])
    assert (await lab.http.delete(f"/agent/api/keys/{rows[0]['id']}", headers=lab.head("visitor"))).status_code == 404
    await lab.http.delete(f"/agent/api/keys/{rows[0]['id']}", headers=lab.head())
    assert (await lab.http.get(v, params={"app": "vox"}, headers={"Authorization": f"Bearer {k}"})).status_code == 401


async def test_login_cookie_remember(lab):
    r = await lab.http.post("/agent/api/login", json={"key": lab.keys["amy"], "remember": True})
    c = r.headers["set-cookie"]
    assert "Max-Age=2592000" in c and "HttpOnly" in c and "strict" in c.lower() and lab.keys["amy"] not in c
    assert (await lab.http.get("/agent/api/me")).json()["handle"] == "amy"
    lab.svc.keys.disable_member("amy")
    assert (await lab.http.get("/agent/api/me")).status_code == 401
    r = await lab.http.post("/agent/api/login", json={"key": lab.keys["boss"]})
    assert "Max-Age" not in r.headers["set-cookie"]


async def test_everything_needs_login(lab):
    for path in ("agents", "models", "projects", "tools", "tasks", "sessions", "keys", "me"):
        assert (await lab.http.get(f"/agent/api/{path}")).status_code == 401, path
    assert (await lab.http.get("/agent/api/health")).json() == {"ok": True}


async def test_page_is_served(lab):
    assert "app.js" in (await lab.http.get("/agent/")).text
    assert (await lab.http.get("/agent/app.js")).headers["content-type"].startswith("text/javascript")
    assert (await lab.http.get("/agent/projects.json")).status_code == 404
