"""權限的單元與整合測試：誰、用哪把金鑰、在哪個專案、能做到什麼程度。"""
import time

import pytest

from conftest import call
from omnis_agent.config import EFFECT_LEVEL, LEVELS, allows, level_min
from omnis_agent.keys import APPS, KeyStore

WRITE = call("write_file", path="n.txt", content="x")
CHECK = call("run_check", name="測試")


@pytest.fixture
def store(tmp_path):
    k = KeyStore(tmp_path / "k.db")
    for h, r in (("amy", "member"), ("boss", "admin"), ("visitor", "guest")):
        k.add_member(h, h, r)
    yield k
    k.close()


# ── 單元：等級表、金鑰規則 ─────────────────────────────

@pytest.mark.parametrize("level", LEVELS)
def test_level_table(level):
    can = {e for e in EFFECT_LEVEL if allows(level, e)} - {"web"}        # web 不看等級，規則在 test_web.py
    assert can == {"R0": {"read"}, "R1": {"read", "propose"}, "R2": {"read", "propose", "write"},
                   "R3": {"read", "propose", "write", "exec"}, "R4": set(EFFECT_LEVEL) - {"web"}}[level]


def test_unknown_level_never_passes():
    with pytest.raises(ValueError):
        level_min("R0", "R9")


@pytest.mark.parametrize("handle", ["A", "a", "1abc", "a_b", "陳", "a" * 17, "a b", ""])
def test_bad_handle(store, handle):
    with pytest.raises(ValueError):
        store.add_member(handle, "x")


@pytest.mark.parametrize("purpose", ["", "A", "a_b", "筆電", "a" * 21, "-a"])
def test_bad_purpose(store, purpose):
    with pytest.raises(ValueError):
        store.issue("amy", "llm", purpose)


@pytest.mark.parametrize("app", APPS)
def test_key_name_tells_who_where_what(store, app):
    key = store.issue("amy", app, "nb-1")
    assert key.split("_")[:4] == ["omnis", "amy", app, "nb-1"] and len(key.split("_")[4]) == 32
    for other in APPS:
        assert bool(store.check(key, other)) == (app in ("all", other))


def test_only_hash_is_stored(store, tmp_path):
    key = store.issue("amy")
    store.close()
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("k.db*"))
    assert key.encode() not in raw and key[-32:].encode() not in raw


def test_role_caps_key(store):
    assert store.check(store.issue("visitor", level="R4")).level == "R0"
    assert store.check(store.issue("amy", level="R4")).level == "R3"
    key = store.issue("boss")
    store.add_member("boss", "boss", "member")                      # 降職後，舊金鑰馬上跟著降
    assert store.check(key).level == "R3" and not store.check(key).admin


def test_expired_key(store, monkeypatch):
    key = store.issue("amy", days=1)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 86400 - 5)
    assert store.check(key)
    monkeypatch.setattr(time, "time", lambda: now + 86400 + 5)
    assert not store.check(key)


@pytest.mark.parametrize("remember,hours", [(True, 30 * 24), (False, 12)])
def test_login_expires(store, monkeypatch, remember, hours):
    token, _ = store.login(store.check(store.issue("amy")), remember)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + hours * 3600 - 5)
    assert store.from_cookie(token)
    monkeypatch.setattr(time, "time", lambda: now + hours * 3600 + 5)
    assert not store.from_cookie(token)


def test_using_it_keeps_you_logged_in(store, monkeypatch):
    """每隔 20 天打開一次，一年都不用重新登入；31 天沒來才要。"""
    token, _ = store.login(store.check(store.issue("amy", days=365)), True)
    clock = [time.time()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    for _ in range(18):
        clock[0] += 20 * 86400
        assert store.from_cookie(token)
        assert store.renew(token) == 30 * 86400 and store.renew(token) is None      # 一天只延一次
    clock[0] += 31 * 86400
    assert not store.from_cookie(token) and store.renew(token) is None


def test_old_key_stays_dead_after_member_returns(store):
    key = store.issue("amy")
    token, _ = store.login(store.check(key), True)
    store.disable_member("amy")
    assert not store.check(key) and not store.from_cookie(token)
    store.add_member("amy", "amy")                                  # 人回來了，要重新發金鑰
    assert not store.check(key) and not store.from_cookie(token)
    assert store.check(store.issue("amy"))


def test_weak_admin_key_is_not_admin(store):
    assert store.check(store.issue("boss")).admin
    assert not store.check(store.issue("boss", level="R0")).admin
    assert not store.check(store.issue("boss", "llm", "nb")).admin


async def test_cookie_is_renewed_on_visit(lab, monkeypatch):
    await lab.http.post("/agent/api/login", json={"key": lab.keys["amy"], "remember": True})
    assert "set-cookie" not in (await lab.http.get("/agent/api/me")).headers
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 3 * 86400)
    r = await lab.http.get("/agent/api/me")
    assert r.json()["handle"] == "amy" and "Max-Age=2592000" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]


# ── 整合：角色 × 動作 ─────────────────────────────────

@pytest.mark.parametrize("who,text,status", [
    ("visitor", WRITE, "done"), ("visitor", CHECK, "done"),
    ("amy", WRITE, "waiting_approval"), ("amy", CHECK, "waiting_approval"),
    ("boss", WRITE, "waiting_approval"), ("boss", CHECK, "waiting_approval")])
async def test_role_matrix(lab, who, text, status):
    """沒權限的直接擋；有權限的也一定要先核准，管理者也一樣。"""
    t = await lab.ask(text, who=who)
    assert t["status"] == status and t["denied"] == (0 if status == "waiting_approval" else 1)
    assert not (lab.project / "n.txt").exists()


@pytest.mark.parametrize("level,write,check", [("R0", 0, 0), ("R1", 0, 0), ("R2", 1, 0), ("R3", 1, 1)])
async def test_key_level_matrix(lab, level, write, check):
    lab.keys["amy"] = lab.svc.keys.issue("amy", level=level)
    assert ((await lab.ask(WRITE))["status"] == "waiting_approval") == bool(write)
    assert ((await lab.ask(CHECK))["status"] == "waiting_approval") == bool(check)


async def test_low_key_cannot_mint_higher_key(lab):
    lab.keys["amy"] = lab.svc.keys.issue("amy", level="R0")
    r = await lab.http.post("/agent/api/keys", headers=lab.head(), json={"app": "all", "purpose": "up", "level": "R3"})
    assert r.status_code == 200 and lab.svc.keys.check(r.json()["key"]).level == "R0"


async def test_single_app_key_cannot_mint(lab):
    lab.keys["amy"] = lab.svc.keys.issue("amy", "llm", "nb")
    assert (await lab.http.post("/agent/api/keys", headers=lab.head(), json={"app": "llm", "purpose": "x"})).status_code == 403


@pytest.mark.parametrize("body", [{"app": "nope", "purpose": "x"}, {"app": "llm", "purpose": "大寫"}, {"app": "llm", "purpose": "x", "level": "R9"},
                                  {"app": "llm", "purpose": "x", "days": 0}, {"app": "llm", "purpose": "x", "days": 9999}])
async def test_bad_key_request(lab, body):
    assert (await lab.http.post("/agent/api/keys", headers=lab.head(), json=body)).status_code in (400, 422)


async def test_other_app_key_cannot_enter(lab):
    key = lab.svc.keys.issue("boss", "vox", "x")
    head = {"Authorization": f"Bearer {key}"}
    assert (await lab.http.get("/agent/api/me", headers=head)).status_code == 401
    assert (await lab.http.post("/agent/api/login", json={"key": key})).status_code == 401
    assert (await lab.http.post("/agent/mcp/", headers=head, json={})).status_code == 401


async def test_admin_only_things(lab):
    put = lambda who: lab.http.put("/agent/api/tools/skill/omnis-gpu", json={"enabled": True}, headers=lab.head(who))
    assert [(await put(w)).status_code for w in ("visitor", "amy", "boss")] == [403, 403, 200]
    mine = await lab.ask("嗨")
    assert (await lab.http.get("/agent/api/tasks", params={"owner": "all"}, headers=lab.head("visitor"))).json() == []
    everyone = (await lab.http.get("/agent/api/tasks", params={"owner": "all"}, headers=lab.head("boss"))).json()
    assert mine["task_id"] in [t["task_id"] for t in everyone]


async def test_projects_are_hidden_from_non_members(lab):
    names = lambda who: lab.http.get("/agent/api/projects", headers=lab.head(who))
    assert "boss-only" not in [p["name"] for p in (await names("amy")).json()]
    assert "boss-only" in [p["name"] for p in (await names("boss")).json()]


async def test_other_people_data(lab):
    t = await lab.ask("嗨")
    for path in (f"tasks/{t['task_id']}", f"tasks/{t['task_id']}/events", f"sessions/{t['session']}"):
        assert (await lab.http.get(f"/agent/api/{path}", headers=lab.head("visitor"))).status_code == 404
    assert (await lab.http.post(f"/agent/api/tasks/{t['task_id']}/cancel", headers=lab.head("visitor"))).status_code == 404
    await lab.send("接著問", session=t["session"], who="visitor", ok=404)


# ── 整合：送出之後權限才改變 ───────────────────────────

async def change_projects(lab, **demo):
    import json
    f = lab.svc.s.projects_file
    raw = json.loads(f.read_text(encoding="utf-8"))
    raw["demo"] |= demo
    f.write_text(json.dumps(raw), encoding="utf-8")


async def test_member_disabled_while_waiting(lab):
    t = await lab.ask(WRITE)
    lab.svc.keys.disable_member("amy")
    assert (await lab.decide(t["task_id"], "approve")).status_code == 401
    assert (await lab.decide(t["task_id"], "approve", who="boss")).status_code == 200
    t = await lab.wait(t["task_id"], "failed", who="boss")
    assert "停用" in t["error_hint"] and not (lab.project / "n.txt").exists()


async def test_removed_from_project_while_waiting(lab):
    t = await lab.ask(WRITE)
    await change_projects(lab, members=["boss"])
    await lab.decide(t["task_id"], "approve")
    t = await lab.wait(t["task_id"], "failed")
    assert "專案" in t["error_hint"] and not (lab.project / "n.txt").exists()


async def test_project_lowered_while_waiting(lab):
    t = await lab.ask(WRITE)
    await change_projects(lab, level_max="R0")
    await lab.decide(t["task_id"], "approve")
    await lab.wait(t["task_id"], "done", "failed")
    assert not (lab.project / "n.txt").exists()


async def test_lower_key_cannot_approve(lab):
    t = await lab.ask(WRITE)
    lab.keys["amy"] = lab.svc.keys.issue("amy", level="R0")
    assert (await lab.decide(t["task_id"], "approve")).status_code == 403
    assert (await lab.decide(t["task_id"], "reject")).status_code == 200


async def test_double_approve(lab):
    t = await lab.ask(WRITE)
    codes = [(await lab.decide(t["task_id"], "approve")).status_code for _ in range(2)]
    assert codes == [200, 409]


async def test_industry_project_stays_closed(lab):
    """產學專案：管理者也一樣，MCP 與連網工具連看都看不到，等級最高 R2。"""
    import fake_llm
    lab.svc.agents["build"].tools.append("omnis_*")
    t = await lab.ask(CHECK, who="boss", project="ind")
    assert t["denied"] == 1
    names = [x["function"]["name"] for x in fake_llm.SEEN[-1]["tools"]]
    assert "write_file" in names and not [n for n in names if n.startswith("omnis_") or n == "run_check"]
