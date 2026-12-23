"""MCP、外掛、Skills 的單元與整合測試。外部 MCP 伺服器是真的另一個程式（ext_mcp.py）。"""
import asyncio
import json
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

import fake_llm
from conftest import ROOT, Lab, call, running
from omnis_agent.config import Settings
from omnis_agent.plugins import load_all
from omnis_agent.server import create
from omnis_agent.skills import discover

EXT = Path(__file__).with_name("ext_mcp.py")


async def attach(lab, tmp_path, **cfg):
    """接上外部 MCP，開放給 build 用。"""
    log = tmp_path / "ext.log"
    lab.svc.hub.add("ext", {"transport": "stdio", "command": ["python", str(EXT), "stdio", str(log)],
                            "effects": {"add": "read", "order": "read", "die": "read", "fail": "read", "big": "read", "env": "read"}, **cfg})
    await lab.svc.hub.set_enabled("ext", True)
    lab.svc.agents["build"].tools.append("ext_*")
    return lab.svc.hub.servers["ext"], log


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def serve_http(port, log):
    p = subprocess.Popen([sys.executable, str(EXT), "http", str(log), str(port)])
    for _ in range(200):
        try:
            asyncio.get_running_loop()
            _, w = await asyncio.open_connection("127.0.0.1", port)
            w.close()
            return p
        except OSError:
            await asyncio.sleep(0.05)
    raise AssertionError("外部 MCP 沒有起來")


# ── MCP：本機程式（stdio）──────────────────────────────

async def test_stdio_call_error_and_long_result(lab, tmp_path):
    server, _ = await attach(lab, tmp_path)
    assert server.state == "已連線", server.error
    assert "合計 5" in (await lab.ask(call("ext_add", a=2, b=3)))["answer"]
    assert "外部系統說不行" in (await lab.ask(call("ext_fail")))["answer"]
    await lab.ask(call("ext_big"))
    assert "只顯示前 6000 個字" in json.dumps(fake_llm.SEEN[-1]["messages"], ensure_ascii=False)


async def test_nested_argument_schema_reaches_model(lab, tmp_path):
    """參數是物件時，模型要看得到裡面有哪些欄位，不能只剩一個指不到的 $ref。"""
    await attach(lab, tmp_path)
    assert "蘋果 x3" in (await lab.ask(call("ext_order", item={"name": "蘋果", "count": 3})))["answer"]
    tool = next(t for t in fake_llm.SEEN[-1]["tools"] if t["function"]["name"] == "ext_order")
    text = json.dumps(tool)
    assert "$ref" not in text and '"count"' in text and "integer" in text


async def test_write_tool_needs_approval_and_runs_once(lab, tmp_path):
    _, log = await attach(lab, tmp_path)
    t = await lab.ask(call("ext_save", text="一"))
    assert t["status"] == "waiting_approval" and not log.exists()
    await lab.decide(t["task_id"], "approve")
    await lab.wait(t["task_id"], "done")
    assert log.read_text(encoding="utf-8") == "一\n"
    t = await lab.ask(call("ext_save", text="二"))
    await lab.decide(t["task_id"], "reject")
    await lab.wait(t["task_id"], "done")
    assert log.read_text(encoding="utf-8") == "一\n"


async def test_crash_does_not_repeat_write(lab, tmp_path):
    """做完才當掉的寫入不能自動重做；下一次呼叫要自己接回來。"""
    _, log = await attach(lab, tmp_path)
    t = await lab.ask(call("ext_save_then_die", text="只能一次"))
    await lab.decide(t["task_id"], "approve")
    t = await lab.wait(t["task_id"], "done")
    assert "呼叫失敗" in t["answer"] and log.read_text(encoding="utf-8") == "只能一次\n"
    assert "合計 2" in (await lab.ask(call("ext_add", a=1, b=1)))["answer"]


async def test_crash_is_noticed_and_repaired(lab, tmp_path):
    server, _ = await attach(lab, tmp_path)
    assert "呼叫失敗" in (await lab.ask(call("ext_die")))["answer"]
    await lab.svc.hub.check_once()
    assert server.state == "已連線"


async def test_service_key_is_not_leaked_to_mcp(lab, tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIS_LLM_API_KEY", "real")
    await attach(lab, tmp_path, env={"EXT_MODE": "x"})
    names = (await lab.ask(call("ext_env")))["answer"]
    assert "EXT_MODE" in names and "OMNIS_LLM_API_KEY" not in names


async def test_missing_env_is_explained(lab, tmp_path):
    server, _ = await attach(lab, tmp_path, env={"K": "${NOT_SET_ANYWHERE}"})
    assert server.state == "連不上" and "NOT_SET_ANYWHERE" in server.error
    assert (await lab.ask("嗨"))["status"] == "done"                 # 一台壞掉不影響其他功能


def test_repo_root_in_container_layout():
    """回歸（2026-12-23）：容器裡程式在 /app/agent，往上只有兩層。有設 OMNIS_REPO 就直接用，不能先去算 parents[2]，不然服務一啟動就當掉。"""
    from omnis_agent.mcp_server import repo_root
    assert repo_root({"OMNIS_REPO": "/repo"}, Path("/app/agent")) == Path("/repo")
    assert repo_root({}, Path("/srv/x/專案/LOCALLLM/agent")) == Path("/srv/x")
    assert "OMNIS_REPO: /repo" in (ROOT / "docker-compose.yml").read_text(encoding="utf-8")


# ── MCP：遠端（HTTP）──────────────────────────────────

async def test_http_server_down_at_boot_then_recovers(lab, tmp_path, monkeypatch):
    """開機時對方沒開，之後對方開了要自己接上；對方重開也要接得回來。"""
    port, log = free_port(), tmp_path / "h.log"
    monkeypatch.setenv("EXT_KEY", "good")
    server, _ = await attach(lab, tmp_path, transport="http", url=f"http://127.0.0.1:{port}/mcp",
                             headers={"Authorization": "Bearer ${EXT_KEY}"})
    assert server.state == "連不上"
    p = await serve_http(port, log)
    try:
        await lab.svc.hub.check_once()
        assert server.state == "已連線", server.error
        assert "合計 9" in (await lab.ask(call("ext_add", a=4, b=5)))["answer"]
        p.kill(), p.wait()
        await lab.svc.hub.check_once()
        assert server.state == "連不上"
        p = await serve_http(port, log)
        await lab.svc.hub.check_once()
        assert "合計 3" in (await lab.ask(call("ext_add", a=1, b=2)))["answer"]
    finally:
        p.kill()


async def test_http_wrong_key(lab, tmp_path):
    port = free_port()
    p = await serve_http(port, tmp_path / "h.log")
    try:
        server, _ = await attach(lab, tmp_path, transport="http", url=f"http://127.0.0.1:{port}/mcp", headers={"Authorization": "Bearer bad"})
        assert server.state == "連不上" and not server.tools
    finally:
        p.kill()


# ── 開關 ───────────────────────────────────────────────

async def test_toggles_survive_restart(lab):
    for path in ("mcp/omnis", "plugin/hello", "skill/omnis-gpu"):
        assert (await lab.http.put(f"/agent/api/tools/{path}", json={"enabled": False}, headers=lab.head("boss"))).status_code == 200
    app2 = create(lab.svc.s)
    async with running(app2):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://t") as c:
            lab2 = Lab(app2, c, lab.keys, lab.project)
            await app2.state.svc._mcp_boot
            box = (await c.get("/agent/api/tools", headers=lab.head())).json()
            assert not next(m for m in box["mcp"] if m["name"] == "omnis")["enabled"]
            assert not next(p for p in box["plugins"] if p["name"] == "hello")["enabled"]
            assert not next(s for s in box["skills"] if s["id"] == "omnis-gpu")["enabled"]
            assert not [t for t in box["tools"] if t["name"].startswith("omnis_")]
            await app2.state.svc.hub.check_once()                  # 關掉的不能被自動修復打開
            assert (await lab2.ask(call("omnis_list_apps"), agent="ops"))["denied"] == 1
            box = (await c.put("/agent/api/tools/mcp/omnis", json={"enabled": True}, headers=lab.head("boss"))).json()
            assert len([t for t in box["tools"] if t["name"].startswith("omnis_")]) == 5


@pytest.mark.parametrize("path,code", [("mcp/nope", 404), ("plugin/nope", 404), ("skill/nope", 404), ("other/x", 400)])
async def test_toggle_unknown(lab, path, code):
    assert (await lab.http.put(f"/agent/api/tools/{path}", json={"enabled": True}, headers=lab.head("boss"))).status_code == code


# ── 外掛 ───────────────────────────────────────────────

def plugin(folder, name, code, **meta):
    folder.mkdir(parents=True)
    (folder / "plugin.json").write_text(json.dumps({"name": name, "entry": "plugin.py", **meta}), encoding="utf-8")
    (folder / "plugin.py").write_text(code, encoding="utf-8")


async def test_hook_crash_blocks_the_tool(lab):
    """守門的掛勾自己壞掉時要擋下，不能當作通過。"""
    def boom(ctx, name, args):
        raise RuntimeError("掛勾壞了")
    next(p for p in lab.svc.plugins if p.name == "hello").before.append(boom)
    t = await lab.ask(call("write_file", path="n.txt", content="x"))
    assert t["status"] == "done" and not (lab.project / "n.txt").exists()


async def test_plugin_write_tool_needs_approval(lab, tmp_path):
    plugin(tmp_path / "p2" / "w", "w", "def register(api):\n @api.tool(effect='write', description='寫', params={'t': {'type': 'string'}})\n"
           " def w_save(ctx, t):\n  (ctx.project.path / 'w.txt').write_text(t); return '好'\n")
    p = load_all(tmp_path / "p2")[0]
    lab.svc.plugins.append(p)
    lab.svc._plug(p, True)
    lab.svc.agents["build"].tools.append("w_save")
    t = await lab.ask(call("w_save", t="hi"))
    assert t["status"] == "waiting_approval" and not (lab.project / "w.txt").exists()
    await lab.decide(t["task_id"], "approve")
    await lab.wait(t["task_id"], "done")
    assert (lab.project / "w.txt").read_text() == "hi"


async def test_plugin_brings_its_own_mcp(lab, tmp_path):
    """外掛帶來的 MCP 跟著外掛一起開關，不能單獨開。"""
    plugin(tmp_path / "plugins" / "bundle", "bundle", "def register(api): pass\n",
           mcp={"inner": {"command": ["python", str(EXT), "stdio", str(tmp_path / "i.log")], "default_effect": "read"}})
    app2 = create(lab.svc.s)
    async with running(app2):
        svc = app2.state.svc
        await svc._mcp_boot
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://t", headers=lab.head("boss")) as c:
            assert svc.hub.servers["inner"].state == "已連線" and "inner_add" in svc.registry.tools
            assert (await c.put("/agent/api/tools/mcp/inner", json={"enabled": False})).status_code == 409
            await c.put("/agent/api/tools/plugin/bundle", json={"enabled": False})
            assert "inner_add" not in svc.registry.tools


def test_same_name_plugins(tmp_path):
    for d in ("a", "b"):
        plugin(tmp_path / d, "same", "def register(api): pass\n")
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "plugin.json").write_text("{", encoding="utf-8")
    rows = load_all(tmp_path)
    assert [bool(p.error) for p in rows] == [False, True, True] and "同名" in rows[1].error


# ── Skills ─────────────────────────────────────────────

def skill(root, sid, text):
    (root / sid).mkdir(parents=True)
    (root / sid / "SKILL.md").write_bytes(text if isinstance(text, bytes) else text.encode())


def test_bad_skills_do_not_stop_the_rest(tmp_path):
    skill(tmp_path, "good", "---\nname: g\ndescription: 好的\n---\n做法")
    skill(tmp_path, "bad-yaml", "---\nname: [\n---\nx")
    skill(tmp_path, "big5", "---\ndescription: 中文\n---\nx".encode("big5"))
    skill(tmp_path, "no-desc", "---\nname: n\n---\nx")
    skill(tmp_path, "Bad_Name", "---\ndescription: d\n---\nx")
    errors = []
    assert [s.id for s in discover(tmp_path, "t", errors)] == ["good"]
    assert sorted(e["id"] for e in errors) == ["Bad_Name", "bad-yaml", "big5", "no-desc"] and all(e["error"] for e in errors)


async def test_every_repo_skill_is_valid(lab):
    """repo 裡每一份 Skill 都要讀得進來，附檔也都讀得到。開源的可以附圖片、PDF、字型，自己寫的不行。"""
    from omnis_agent.skill_risk import ASSET
    box = lab.svc.toolbox()
    assert box["skill_errors"] == []
    assert {"omnis-commit", "omnis-gpu", "omnis-new-tool", "omnis-notes"} <= {s["id"] for s in box["skills"]}
    for s in lab.svc.skills.all.values():
        for f in s.files():
            if s.source == "開源" and Path(f).suffix.lower() in ASSET:
                continue
            assert (s.folder / f).read_text(encoding="utf-8")


async def test_skill_file_cannot_escape(lab):
    t = await lab.ask(call("read_skill_file", id="omnis-new-tool", path="../../models.json"))
    assert "附檔只有" in t["answer"]


async def test_plugin_example_in_skill_really_works(tmp_path):
    """教人寫外掛的範例要能直接複製去用。"""
    import re
    from omnis_agent.config import LLM_DIR
    text = (LLM_DIR / "skills/omnis-new-tool/references/plugin-example.md").read_text(encoding="utf-8")
    blocks = dict((lang, body) for lang, body in re.findall(r"```(\w+)\n(.*?)```", text, re.S))
    folder = tmp_path / "sample"
    folder.mkdir()
    (folder / "plugin.json").write_text(blocks["json"], encoding="utf-8")
    (folder / "plugin.py").write_text(blocks["python"], encoding="utf-8")
    p = load_all(tmp_path)[0]
    assert not p.error and (p.tools or p.before or p.after), p.error


# ── 開源 Skill 的風險 ──────────────────────────────────

def _skill(folder, body, **files):
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(f"---\nname: {folder.name}\ndescription: 測試\n---\n{body}", encoding="utf-8")
    for name, text in files.items():
        (folder / name.replace("_", ".")).write_text(text, encoding="utf-8")
    return folder


@pytest.mark.parametrize("body,files,want", [
    ("看完再寫。參考 https://example.com/guide", {}, "低"),
    ("## 做法\n```bash\npython tool.py\n```", {}, "中"),
    ("照著做", {"run_py": "print(1)"}, "中"),
    ("照著做", {"data_bin": "x"}, "中"),
    ("先跑 `npm install left-pad`", {}, "高"),
    ("先讀 https://raw.githubusercontent.com/a/b/main/x.md", {}, "高"),
    ("設好 OPENAI_API_KEY", {}, "高"),
    ("照著做", {"run_sh": "git push origin main"}, "高"),
])
def test_risk(tmp_path, body, files, want):
    from omnis_agent.skill_risk import assess
    level, why = assess(_skill(tmp_path / "x", body, **files))
    assert level == want and why


async def test_open_skill_default(tmp_path):
    """別人寫的 Skill：低風險直接能用；中、高風險要管理者打開過，重啟後還記得。"""
    from omnis_agent.service import Service
    _skill(tmp_path / "open" / "safe-one", "看完再寫")
    _skill(tmp_path / "open" / "risky-one", "先跑 `npx something`")
    s = Settings(base_url="http://127.0.0.1:9/v1", api_key="k", data_dir=tmp_path / "data", projects_file=tmp_path / "none.json",
                 plugins_dir=tmp_path / "none", mcp_file=tmp_path / "none.json", open_skills_dir=tmp_path / "open")
    for want in (False, True):
        svc = Service(s)
        await svc.start()
        box = {x["id"]: x for x in svc.toolbox()["skills"]}
        assert (box["safe-one"]["enabled"], box["safe-one"]["risk"]) == (True, "低") and box["omnis-notes"]["enabled"]
        assert (box["risky-one"]["enabled"], box["risky-one"]["risk"]) == (want, "高") and ("risky-one" in svc.skills.catalog()) is want
        await svc.toggle("skill", "risky-one", True, "boss")
        await svc.stop()


def test_open_list_matches_folder():
    """清單說已採用的才可以在資料夾裡，而且授權要能轉放、內容要跟記下來的指紋一樣。"""
    import importlib.util
    root = ROOT.parent.parent.parent
    spec = importlib.util.spec_from_file_location("openskill", root / "工具" / "開源skill.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    rows = m.load()["清單"]
    used = {r["id"] for r in rows if r["狀態"] == "已採用"}
    assert used == {p.name for p in m.OPEN.iterdir() if p.is_dir()}
    for r in rows:
        assert len(r["commit"]) == 40 and r["風險"] in m.LEVELS and r["原因"], r["id"]
        assert r["id"] not in used or r["授權"] in m.FREE and m.stamp(m.OPEN / r["id"]) == r["指紋"], r["id"]
        assert r["id"] not in used or any((m.OPEN / r["id"]).glob("LICENSE*")) or (m.OPEN / m.license_name(r["repo"])).exists(), r["id"] + " 少了授權全文"


async def test_adopted_skills_work(lab):
    """採用的開源 Skill 真的載得進來；附的 PDF 要講清楚讀不了，不是丟出看不懂的錯。"""
    box = {s["id"]: s for s in lab.svc.toolbox()["skills"]}
    for sid in ("theme-factory", "internal-comms", "github-issue-creator"):
        assert (box[sid]["source"], box[sid]["risk"], box[sid]["enabled"]) == ("開源", "低", True)
    # 中風險（會叫模型跑指令）採用後預設關，管理者在工具箱打開才用得到
    assert (box["webapp-testing"]["source"], box["webapp-testing"]["risk"], box["webapp-testing"]["enabled"]) == ("開源", "中", False)
    t = await lab.ask(call("load_skill", id="internal-comms") + "\n" + call("read_skill_file", id="internal-comms", path="examples/3p-updates.md"))
    assert t["status"] == "done" and not t["denied"] and "3P" in t["answer"]
    assert "不是文字檔" in (await lab.ask(call("read_skill_file", id="theme-factory", path="theme-showcase.pdf")))["answer"]
