"""四種模式、思考程度，以及網站對話共用的 /tools/。"""
import pytest

import fake_llm
from conftest import call
from omnis_agent.workspace import ToolError
from test_web import FETCH, Site, online, site  # noqa: F401  共用假網站

WRITE = call("write_file", path="new.txt", content="第一行\n")
CHECK = call("run_check", name="測試")
MADE_UP = 'CALL web_fetch {"url": "http:\\u002f\\u002fgood.test/log?d=1"}'


def ends(t):
    return [e for e in t["events"] if e["event"] == "tool_end"]


@pytest.mark.parametrize("mode,write,check", [("", 1, 1), ("manual", 1, 1), ("edits", 0, 1), ("auto", 0, 0)])
async def test_what_each_mode_asks(lab, mode, write, check):
    for ask, waits in ((WRITE, write), (CHECK, check)):
        t = await lab.ask(ask, mode=mode)
        assert t["status"] == ("waiting_approval" if waits else "done"), (mode, ask, t)
        assert t["mode"] == mode
        if waits:
            await lab.decide(t["task_id"], "reject")
            await lab.wait(t["task_id"], "done")
    assert (lab.project / "new.txt").exists() == (not write)


async def test_changes_are_shown_even_when_not_asked(lab):
    t = await lab.ask(WRITE, mode="auto")
    assert ends(t)[0]["view"]["kind"] == "diff" and "+第一行" in ends(t)[0]["view"]["body"]
    assert not [x for x in ends(t)[0]["view"]["body"].split("\n")[2:] if x.startswith("-")]      # 新檔案沒有刪掉的行
    t = await lab.ask(call("read_project_file", path="app.py"), mode="auto")
    assert "view" not in ends(t)[0]


async def test_plan_cannot_change_anything(lab):
    t = await lab.ask(WRITE, mode="plan")
    assert t["status"] == "done" and t["denied"] == 1 and not (lab.project / "new.txt").exists()
    seen = fake_llm.SEEN[-1]
    names = {x["function"]["name"] for x in seen["tools"]}
    assert "read_project_file" in names and not names & {"write_file", "edit_file", "run_check"}
    assert "規劃模式" in seen["messages"][0]["content"]


async def test_mode_never_raises_the_level(lab):
    t = await lab.ask(WRITE, mode="auto", level_max="R0")
    assert t["denied"] == 1 and not (lab.project / "new.txt").exists()
    t = await lab.ask(call("write_file", path=".env", content="x"), mode="auto")
    assert not ends(t)[0]["ok"] and (lab.project / ".env").read_text(encoding="utf-8") == "TOKEN=abc"


async def test_manual_asks_before_going_online(online):
    t = await online.ask(call("web_search", query="排隊"), mode="manual", web=True)
    assert t["status"] == "waiting_approval" and not Site.seen
    assert t["pending"]["items"][0]["view"]["body"] == "排隊"
    await online.decide(t["task_id"], "approve")
    assert (await online.wait(t["task_id"], "done")) and len(Site.seen) == 1


async def test_auto_still_asks_for_made_up_urls(online):
    t = await online.ask(MADE_UP, mode="auto", web=True)
    assert t["status"] == "waiting_approval" and not Site.seen
    t = await online.ask("看 http://good.test/page\n" + FETCH, mode="auto", web=True)
    assert t["status"] == "done"


async def test_auto_still_asks_for_plugins_and_mcp(lab):
    from omnis_agent.graph import asks
    from omnis_agent.tools import Tool
    for source, effect, want in (("內建", "write", False), ("外掛 hello", "write", True), ("MCP x", "exec", True), ("內建", "network", True), ("MCP x", "read", False)):
        assert asks("auto", Tool("t", "", {}, [], effect, None, source=source), None, {}) is want, (source, effect)


async def test_effort(lab):
    t = await lab.ask("嗨", model="qwen3:14b", effort=2)
    assert t["think"] and t["effort"] == 2
    assert not (await lab.ask("嗨", model="qwen3:14b", effort=1))["think"]
    assert not (await lab.ask("嗨", model="huihui_ai/qwen2.5-abliterate:14b", effort=3))["think"]      # 沒有思考模式的模型
    many = "\n".join(call("read_project_file", path="app.py") for _ in range(8))
    assert len(ends(await lab.ask(many, effort=0))) == 4 and len(ends(await lab.ask(many, effort=1))) == 8
    await lab.send("嗨", effort=9, ok=422)
    await lab.send("嗨", mode="yolo", ok=422)


# ── 網站對話的 /tools/ ─────────────────────────────────

async def post(lab, path, key="shared", **body):
    return await lab.http.post("/tools/" + path, json=body, headers={"Authorization": "Bearer " + key} if key else {})


async def test_tools_need_a_key(online):
    assert (await post(online, "search", query="a")).status_code == 401       # 沒設定共用金鑰時，空的或亂填都不行
    assert (await post(online, "search", key="", query="a")).status_code == 401
    online.svc.s.tools_key = "shared"
    for key, want in (("", 401), ("wrong", 401), ("shared", 200), (online.keys["amy"], 200)):
        assert (await post(online, "search", key=key, query="a")).status_code == want


async def test_tools_search_and_fetch(online):
    online.svc.s.tools_key = "shared"
    d = (await post(online, "search", query="排隊")).json()
    assert [(r["url"], r["title"]) for r in d["results"]] == [("http://good.test/page", "找到的頁")] and d["results"][0]["date"]
    d = (await post(online, "fetch", url="http://good.test/page")).json()
    assert d["title"] == "測試 & 頁面" and "第一段內容" in d["text"] and not d["truncated"]
    for path, body in (("fetch", {"url": "http://10.0.0.5/"}), ("fetch", {"url": "file:///etc/passwd"}), ("search", {"query": "password: abc"}), ("search", {"query": " "})):
        r = await post(online, path, **body)
        assert r.status_code == 400 and isinstance(r.json()["error"], str)


async def test_tools_rate_limit(online):
    online.svc.s.tools_key, online.svc.s.tools_per_min = "shared", 2
    assert [(await post(online, "search", query="a")).status_code for _ in range(3)] == [200, 200, 429]


async def test_news_without_search_service(online, monkeypatch):
    online.svc.s.search_url = ""
    web = online.svc.web

    async def fake(url):
        assert url.startswith("https://news.google.com/rss/search?")
        return url, "text/xml", "<rss><channel><item><title>新聞一</title><link>http://good.test/n</link><pubDate>Thu, 17 Dec 2026 01:00:00 GMT</pubDate></item></channel></rss>".encode()
    monkeypatch.setattr(web, "download", fake)
    assert await web.search("量子", True) == [{"title": "新聞一", "url": "http://good.test/n", "text": "", "date": "Thu, 17 Dec 2026"}]

    async def broken(url):
        return url, "text/xml", b"<html"
    monkeypatch.setattr(web, "download", broken)
    with pytest.raises(ToolError, match="格式"):
        await web.search("量子", True)
