"""主要流程：查、改、核准、排隊、選模型。

在 agent 資料夾執行：python -m pytest -q
"""
import asyncio
import json
import re

import httpx
import pytest

import fake_llm
from conftest import ROOT, Lab, call, running
from omnis_agent import workspace as ws
from omnis_agent.config import Settings
from omnis_agent.router import Router
from omnis_agent.server import create

PNG = "data:image/png;base64,iVBORw0KGgo="


# ── 工作區 ─────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["../x", "a/../../x", "/etc/passwd", "C:/x", "\\\\host\\x", ".env", "sub/.env.local", "_private/k.txt", "我的金鑰.txt", ".git/config"])
def test_workspace_blocks(tmp_path, bad):
    with pytest.raises(ws.ToolError):
        ws.resolve(tmp_path, bad)


def test_workspace_allows(tmp_path):
    assert ws.resolve(tmp_path, "src/a.py") == (tmp_path / "src" / "a.py").resolve()
    assert ws.resolve(tmp_path, ".env.example")


def test_locate_recovers_dropped_folder(tmp_path):
    """回歸（2026-12-23）：gpt-oss 會把中文資料夾漏掉，把 專案/LOCALLLM/host/gpu_gate.py 寫成 LOCALLLM/host/gpu_gate.py，
    以前一直回「沒有這個檔案」，基準有三題因此繞圈。結尾只有一個相符就用它，並告訴模型正確路徑。"""
    gate = tmp_path / "專案" / "LOCALLLM" / "host" / "gpu_gate.py"
    gate.parent.mkdir(parents=True)
    gate.write_text("x", encoding="utf-8")
    for d in ("a", "b", "_private"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "x.py").write_text(d, encoding="utf-8")
    f, note = ws.locate(tmp_path, "LOCALLLM/host/gpu_gate.py")
    assert f == gate.resolve() and "改用 專案/LOCALLLM/host/gpu_gate.py" in note
    d, note = ws.locate(tmp_path, "./LOCALLLM/host", "dir")
    assert d == gate.parent.resolve() and note
    assert ws.locate(tmp_path, "a/x.py") == ((tmp_path / "a" / "x.py").resolve(), "")      # 寫對的不用改
    with pytest.raises(ws.ToolError, match="好幾個.*a/x.py、b/x.py"):                       # 不唯一就不猜
        ws.locate(tmp_path, "x.py")
    with pytest.raises(ws.ToolError, match="同名的有：專案/LOCALLLM/host/gpu_gate.py"):
        ws.locate(tmp_path, "nope/gpu_gate.py")
    with pytest.raises(ws.ToolError) as e:                                                 # 機密資料夾不會被猜出來，也不會被列出來
        ws.locate(tmp_path, "zzz/x.py")
    assert "_private" not in str(e.value)
    with pytest.raises(ws.ToolError, match="機密檔"):
        ws.locate(tmp_path, "_private/x.py")


def test_hidden_files(tmp_path, monkeypatch):
    """基準考試時把考卷藏起來：讀不到、搜不到、列不出來，錯誤訊息跟不存在一樣。"""
    from omnis_agent.config import Project
    from omnis_agent.tools import Ctx, list_tree, search_project
    exam = tmp_path / "agent" / "bench" / "ask.json"
    exam.parent.mkdir(parents=True)
    exam.write_text('{"must": "start_queue"}', encoding="utf-8")
    (tmp_path / "app.py").write_text("def start_queue(): pass", encoding="utf-8")
    monkeypatch.setattr(ws, "HIDDEN", ["*agent/bench/*.json"])
    with pytest.raises(ws.ToolError, match="沒有這個檔案"):
        ws.resolve(tmp_path, "agent/bench/ask.json")
    with pytest.raises(ws.ToolError, match="沒有這個檔案"):
        ws.locate(tmp_path, "bench/ask.json")
    ctx = Ctx(Project("t", tmp_path, "R0"), "u")
    assert "bench" not in search_project(ctx, "start_queue") and list_tree(ctx, "agent/bench") == "（空的）"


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


def test_search_ranks_the_source_first(tmp_path):
    """回歸（2026-12-24）：中文整句以前當成一個關鍵字，差一個字就「找不到」；
    以前用命中行數排序，又長又雜的網頁永遠排在真正的程式前面。
    （這裡的例子故意跟考卷無關：這個檔案 Agent 搜得到，寫考題等於漏題。）"""
    from omnis_agent.config import Project
    from omnis_agent.tools import Ctx, search_project
    (tmp_path / "gate.py").write_text("# 圖書館\nDAYS = 14\n\ndef remind():\n    # 沒有歸還的書自動寄信\n    pass\n", encoding="utf-8")
    (tmp_path / "page.html").write_text("<p>歸還</p>\n<p>多久</p>\n<p>沒有</p>\n" * 200, encoding="utf-8")
    (tmp_path / "style.css").write_text(".shelf { margin: 0 }\n" * 50, encoding="utf-8")
    (tmp_path / "server.py").write_text("MAX_SHELF = 6  # 書架層數上限\n", encoding="utf-8")
    ctx = Ctx(Project("t", tmp_path, "R0"), "u")

    def first(q):
        return search_project(ctx, q).split("（命中")[0]
    assert first("書多久沒有歸還就會自動寄信") == "gate.py"
    assert first("shelf 書架最多幾層") == "server.py"
    assert "在 remind" in search_project(ctx, "自動寄信通知")
    assert "找不到" in search_project(ctx, "完全無關") and "找不到" in search_project(ctx, "zzz")


def test_short_reads_are_widened(tmp_path):
    """回歸（2026-12-24）：模型一次只讀 10 行，答案就在上面十幾行，差一點看到。"""
    from omnis_agent.config import Project
    from omnis_agent.tools import READ_MIN, Ctx, read_project_file
    (tmp_path / "a.py").write_text("\n".join(f"line{i}" for i in range(1, 301)), encoding="utf-8")
    ctx = Ctx(Project("t", tmp_path, "R0"), "u")

    def span(**kw):
        got = read_project_file(ctx, "a.py", **kw).split("\n")[1:]
        return int(got[0].split(":")[0]), int(got[-1].split(":")[0])
    low, high = span(start=100, lines=10)
    assert low < 100 and high > 110 and high - low + 1 == READ_MIN
    assert span(start=1, lines=5) == (1, READ_MIN) and span(start=300, lines=5) == (301 - READ_MIN, 300)
    assert span(start=50, lines=120) == (50, 169)                              # 要得夠多就照它要的


async def test_nudge_when_not_reading(lab):
    t = await lab.ask("FORGET\n" + call("read_project_file", path="app.py"), agent="ask")
    assert any(e["event"] == "nudge" for e in t["events"]) and "start_queue" in t["answer"]


async def test_wrong_path_gets_a_useful_answer(lab):
    """回歸（2026-12-23）：模型漏寫中文資料夾也讀得到，結果會說正確路徑；資料夾不存在要明說，不能只回「找不到」或「這不是資料夾」。"""
    (lab.project / "專案" / "host").mkdir(parents=True)
    (lab.project / "專案" / "host" / "gate.py").write_text("HOLD_MAX_S = 540\n", encoding="utf-8")
    t = await lab.ask(call("read_project_file", path="host/gate.py"), agent="ask")
    assert "540" in t["answer"] and "改用 專案/host/gate.py" in t["answer"]

    async def said(*calls):
        t = await lab.ask("\n".join(calls), agent="ask")
        return [e["text"] for e in t["events"] if e["event"] == "tool_end"]
    found, missing, not_dir = await said(call("search_project", query="HOLD", path="host"), call("search_project", query="HOLD", path="nowhere"),
                                         call("list_tree", path="app.py"))
    assert "改用 專案/host" in found and "HOLD_MAX_S" in found
    assert "沒有這個路徑：nowhere" in missing and "是檔案，不是資料夾" in not_dir


async def test_last_step_stops_stubborn_model(lab):
    """回歸（2026-12-23）：最後一步沒給工具，gpt-oss 還是會寫工具呼叫。以前照做，一路跑到 LangGraph 的遞迴上限，任務失敗。
    一模一樣的查詢也不再重跑。"""
    from omnis_agent.graph import FINAL, GAVE_UP, REPEAT
    t = await lab.ask("STUBBORN\n" + call("read_project_file", path="app.py"), agent="ask", effort=0)
    assert t["status"] == "done" and t["answer"] == GAVE_UP
    ends = [e for e in t["events"] if e["event"] == "tool_end"]
    assert [e["ok"] for e in ends] == [True, False, False, False] and ends[1]["text"] == REPEAT
    assert "tools" not in fake_llm.SEEN[-1] and FINAL in json.dumps(fake_llm.SEEN[-1]["messages"], ensure_ascii=False)


def test_repeats_allow_reread_after_edit():
    from langchain_core.messages import AIMessage, HumanMessage
    from omnis_agent.graph import repeats
    eff = {"read_project_file": "read", "edit_file": "write"}

    def read(i):
        return {"name": "read_project_file", "args": {"path": "a.py"}, "id": f"r{i}", "type": "tool_call"}
    edit = {"name": "edit_file", "args": {"path": "a.py"}, "id": "e", "type": "tool_call"}

    def ai(*calls):
        return AIMessage("", tool_calls=list(calls))
    ask = HumanMessage("改 a.py")
    assert repeats([ask, ai(read(1)), ai(read(2))], eff) == {"r2"}
    assert repeats([ask, ai(read(1), read(2))], eff) == {"r2"}
    assert repeats([ask, ai(read(1)), ai(edit), ai(read(2))], eff) == set()            # 改完再讀一次是合理的
    assert repeats([ask, ai(read(1)), HumanMessage("再看一次"), ai(read(2))], eff) == set()  # 新的一輪重新算
    assert repeats([ask, ai(read(1)), ai(edit), ai(edit), ai(read(2))], eff) == set()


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

OSS = "huihui_ai/gpt-oss-abliterated:20b"


def test_router():
    r = Router(Settings().models_file)
    assert (r.pick("auto", "你好", False).model, r.pick("auto", "你好", False).think) == (OSS, False)
    assert r.pick("auto", "為什麼會慢", False).model == OSS and r.pick("auto", "為什麼會慢", False).think
    assert r.pick("auto", "這是什麼", True).model == "gemma4:12b"
    assert r.pick("qwen3:14b-think", "x", False).think
    with pytest.raises(ValueError):
        r.pick("gpt-9", "x", False)
    # gpt-oss 關不掉思考，只收三個等級；其他模型用 none 關
    assert [r.reasoning(OSS, *a) for a in ((False, 0), (False, 1), (True, 2), (True, 3), (True, -1))] == ["low", "low", "medium", "high", "medium"]
    assert (r.reasoning("qwen3:14b", False), r.reasoning("qwen3:14b", True)) == ("none", "")


def test_opencode_has_every_model():
    """自動選到的模型，OpenCode 設定裡一定要有；不然選「自動」就會失敗。"""
    home = Settings().models_file.parent / "opencode"
    conf = re.sub(r"^\s*//.*$|(?<=[\s,])// .*$", "", (home / "opencode.jsonc").read_text(encoding="utf-8"), flags=re.M)
    conf = json.loads(conf)
    have, rules = conf["providers"]["omnis"]["models"], json.loads(Settings().models_file.read_text(encoding="utf-8"))
    want = {rules["fallback"], *(r["model"] + ("-think" if r.get("think") else "") for r in rules["routes"])}
    assert want <= set(have) and set(rules["models"]) <= {m.get("modelID", k) for k, m in have.items()}
    for name, m in have.items():
        levels = rules["models"].get(m.get("modelID", name), {}).get("levels")
        assert not levels or m["body"]["reasoning_effort"] in levels, name
        assert m["limit"]["context"] == rules["models"].get(m.get("modelID", name), {}).get("context", Settings().context_tokens), name
    # 標題、摘要跟主要模型用同一個，不然每次都要換模型
    assert {a["model"] for a in conf["agents"].values()} == {"omnis/" + rules["fallback"]}


async def test_auto_model_on_the_wire(lab):
    await lab.ask("你好")
    assert fake_llm.SEEN[-1]["model"] == OSS and fake_llm.SEEN[-1]["reasoning_effort"] == "low"
    await lab.ask("分析這段程式")
    assert fake_llm.SEEN[-1]["model"] == OSS and fake_llm.SEEN[-1]["reasoning_effort"] == "medium"
    await lab.ask("嗨", model=OSS, effort=3)
    assert fake_llm.SEEN[-1]["reasoning_effort"] == "high"
    await lab.ask("嗨", model="qwen3:14b", effort=1)
    assert fake_llm.SEEN[-1]["reasoning_effort"] == "none"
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


# ── gpt-oss 的毛病 ─────────────────────────────────────

async def test_bad_tool_call_is_retried(lab):
    """Ollama 讀不懂模型寫的工具參數會回 500，重問一次就好；一直壞就停，不能沒完沒了。"""
    t = await lab.ask("BADCALL\n" + call("read_project_file", path="app.py"))
    assert t["status"] == "done" and "排隊上限" in t["answer"]
    assert [e["event"] for e in lab.svc.store.events(t["task_id"])].count("retry") >= 1
    fake_llm.SEEN.clear()
    t = await lab.ask("BADCALLS")
    assert t["status"] == "failed" and len(fake_llm.SEEN) == 3


async def test_model_load_crash_is_retried_once(lab, monkeypatch):
    """回歸（2026-12-24）：Ollama 載入模型時偶爾當掉（CUDA 初始化失敗），下一次載入就好。只重試一次。"""
    from omnis_agent import graph
    monkeypatch.setattr(graph, "LOAD_WAIT_S", 0)
    fake_llm.SEEN.clear()
    t = await lab.ask("LOADFAIL\n" + call("read_project_file", path="app.py"))
    assert t["status"] == "done" and "排隊上限" in t["answer"]
    fake_llm.SEEN.clear()
    t = await lab.ask("LOADFAILS")
    assert t["status"] == "failed" and len(fake_llm.SEEN) == 2


async def test_messy_tool_name(lab):
    from omnis_agent.graph import tool_name
    assert [tool_name(x) for x in ("functions.edit_file<|channel|>commentary", "edit_file", None)] == ["edit_file", "edit_file", ""]
    t = await lab.ask(call("functions.read_project_file<|channel|>json", path="app.py"))
    assert "排隊上限" in t["answer"] and not t["denied"]


def test_toolcheck(capsys):
    """假模型只會講話不會叫工具，所以要用工具的題目應該全部沒過，不用工具的要過。"""
    from omnis_agent import toolcheck
    srv, url = fake_llm.start()
    try:
        assert toolcheck.main(Settings(base_url=url, api_key="k"), [OSS, "qwen3:14b-think"], 1) == 1
    finally:
        srv.shutdown()
    out = capsys.readouterr().out
    assert out.count("沒過  0/1") == 8 and out.count("過  1/1") == 4, out
    assert toolcheck.main(Settings(), ["沒有這個"], 1) == 2
    ok = {c.name: c.ok for c in toolcheck.CASES}
    edit = [{"name": "edit_file", "args": {"path": "app.py", "old": "LIMIT = 5", "new": "LIMIT = 8"}}]
    assert ok["讀完接著改"](edit, "") and not ok["讀完接著改"]([], "改好了") and not ok["做完會收尾"](edit, "")


def test_grade_ignores_markdown():
    """回歸（2026-12-24）：答案是對的，粗體記號夾在中間就被判成錯。"""
    from omnis_agent.bench import grade
    assert grade("書架最多 **6 層**，在 `MAX_SHELF`", [["最多 6 層"], ["max_shelf"]]) == []
    assert grade("第 6 行", [["最多 6 層"]]) == ["最多 6 層"]


def test_bench(tmp_path, monkeypatch):
    """回歸（2026-12-23）：服務執行前會再查一次名單，基準用的帳號沒登記，VM 上 10 題全被擋成「帳號已經停用」。"""
    from omnis_agent import bench
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "app.py").write_text("def start_queue(limit):\n    return limit\n", encoding="utf-8")
    copy = tmp_path / "demo" / "專案" / "LOCALLLM" / "agent" / "bench" / "ask.json"      # 工作區裡的考卷，寫著答案
    copy.parent.mkdir(parents=True)
    copy.write_text('{"q": "start_queue", "must": [["start_queue"]]}', encoding="utf-8")
    (tmp_path / "projects.json").write_text(json.dumps({"demo": {"path": "demo", "level_max": "R0"}}), encoding="utf-8")
    (tmp_path / "bench").mkdir()
    exam = {"project": "demo", "questions": [{"q": call("read_project_file", path="app.py"), "must": [["start_queue"]]},
                                             {"q": call("read_project_file", path="app.py") + "\n" + call("search_project", query="start_queue"),
                                              "must": [["app.py"]]}]}
    (tmp_path / "bench" / "t.json").write_text(json.dumps(exam, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(bench, "HERE", tmp_path)
    srv, url = fake_llm.start()
    s = Settings(base_url=url, api_key="k", data_dir=tmp_path / "data", projects_file=tmp_path / "projects.json", plugins_dir=tmp_path / "plugins")
    try:
        assert bench.main(s, "ask", "auto", "x", "t") == 0
        assert bench.main(s, "ask", "auto", "x", "t") == 2           # 同一個 label 不覆蓋
    finally:
        srv.shutdown()
    rows = json.loads((tmp_path / "data" / "bench-results" / "t-x.json").read_text(encoding="utf-8"))["rows"]
    assert rows[0]["ok"] and rows[0]["tools"] == ["read_project_file"], rows[0]
    assert rows[1]["ok"] and "bench" not in rows[1]["answer"], rows[1]       # 考試時搜不到考卷
    assert ws.HIDDEN == []                                                    # 考完就恢復，線上服務不受影響
