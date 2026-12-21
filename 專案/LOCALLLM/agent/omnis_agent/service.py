"""把零件接起來：排隊、執行、核准、取消、重啟後接續。"""
import asyncio
import json
import time

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from . import graph as g
from .config import EFFORT_STEPS, MODES, Settings, allows, level_min
from .keys import ROLES, KeyStore, Who
from .llm import LLM, on_wait
from .mcp_hub import Hub
from .plugins import Plugin, load_all
from .router import Choice, Router
from .skills import SkillBook, discover
from .store import ACTIVE, Store
from .tools import Ctx, Registry, builtin
from .web import Web

IMAGE_HEAD = ("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")
# 給使用者看的說法，不帶內部網址
HINTS = {"APIConnectionError": "連不到模型服務。", "APITimeoutError": "模型太久沒有回應。",
         "AuthenticationError": "模型服務不收這把金鑰，請通知負責人。", "NotFoundError": "模型服務上沒有這個模型。"}

QUEUE_PER_USER = 5            # 一個人最多同時排幾件，免得一個人把隊伍塞滿


class Reject(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class Service:
    def __init__(self, s: Settings):
        self.s = s
        self.keys = KeyStore(s.data_dir / "keys.db")
        self.store = Store(s.data_dir / "tasks.db")
        self.registry = Registry()
        self.skills = SkillBook()
        self.hub = Hub(self.registry)
        self.router = Router(s.models_file)
        self.llm = LLM(s)
        self.web = Web(s)
        self.agents = g.load_agents(s.agents_dir)
        self.plugins: list[Plugin] = []
        self.queue: list[str] = []
        self.extra: dict[str, dict] = {}              # 任務要開始或接續時帶進去的東西
        self.wake = asyncio.Condition()
        self.running: dict[str, asyncio.Task] = {}
        self.listeners: dict[str, set[asyncio.Queue]] = {}
        self.partial: dict[str, str] = {}
        self.workers: list[asyncio.Task] = []

    # ── 啟動與關閉 ─────────────────────────────
    async def start(self) -> None:
        for t in builtin() + self.skills.tools() + self.web.tools():
            self.registry.add(t)
        self.skills.add(discover(self.s.skills_dir, "實驗室", self.skills.errors))
        self.skills.add(discover(self.s.open_skills_dir, "開源", self.skills.errors))
        state = self.store.toggles()
        if self.s.mcp_file.exists():
            for name, cfg in json.loads(self.s.mcp_file.read_text(encoding="utf-8")).get("servers", {}).items():
                self.hub.add(name, cfg)
        self.plugins = load_all(self.s.plugins_dir)
        for p in self.plugins:
            self._plug(p, state.get(("plugin", p.name), p.default_on) and not p.error)
            for name, cfg in p.mcp.items():
                self.hub.add(name, {**cfg, "enabled": p.on}, f"外掛 {p.name}")
        for name, server in self.hub.servers.items():
            if not server.origin:
                server.enabled = state.get(("mcp", name), server.enabled)
        self.skills.off = {n for (k, n), on in state.items() if k == "skill" and not on}
        # 別人寫的、又會跑指令或連外的，管理者打開過才能用
        self.skills.off |= {s.id for s in self.skills.all.values() if s.source == "開源" and s.risk != "低" and not state.get(("skill", s.id))}
        self._saver = AsyncSqliteSaver.from_conn_string(str(self.s.data_dir / "checkpoints.db"))
        self._checkpoints = await self._saver.__aenter__()
        self.graph = g.build(self.s, self.llm, self._checkpoints)
        # 重啟前還沒開始的重新排隊；跑到一半的不自動重跑，免得同一個動作做兩次
        for t in self.store.tasks(None, "running", limit=1000):
            self.store.update(t["task_id"], status="failed", error_hint="服務重新啟動，這次沒有跑完。請再送一次。", finished_at=time.time())
        self.queue = [t["task_id"] for t in reversed(self.store.tasks(None, "queued", limit=1000))]
        self.workers = [asyncio.create_task(self._worker()) for _ in range(self.s.workers)]
        # MCP 在背景連，某個伺服器連不上也不影響服務啟動
        self._mcp_boot = asyncio.create_task(self.hub.start_all())
        self._mcp_watch = asyncio.create_task(self.hub.watch())

    async def stop(self) -> None:
        jobs = [*self.workers, *self.running.values(), self._mcp_boot, self._mcp_watch]
        for t in jobs:
            t.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await self.hub.close_all()
        await self.llm.http.aclose()
        await self.web.close()
        await self._saver.__aexit__(None, None, None)
        self.store.close()
        self.keys.close()

    # ── 工具箱的開關 ───────────────────────────
    def _plug(self, p: Plugin, on: bool) -> None:
        source = f"外掛 {p.name}"
        self.registry.drop_source(source)
        self.skills.all = {k: s for k, s in self.skills.all.items() if s.source != source}
        p.on = on
        if not on:
            return
        try:
            for t in p.tools:
                self.registry.add(t)
            self.skills.add(p.skills)
        except ValueError as e:
            self.registry.drop_source(source)
            p.on, p.error = False, str(e)

    async def toggle(self, kind: str, name: str, on: bool, by: str) -> None:
        if kind == "plugin":
            p = next((p for p in self.plugins if p.name == name), None)
            if not p:
                raise Reject(404, "沒有這個外掛")
            if on and p.error:
                raise Reject(409, f"這個外掛載入失敗：{p.error}")
            self._plug(p, on)
            for n in p.mcp:
                await self.hub.set_enabled(n, on)
        elif kind == "mcp":
            if name not in self.hub.servers:
                raise Reject(404, "沒有這個 MCP 伺服器")
            if self.hub.servers[name].origin:
                raise Reject(409, f"這個 MCP 跟著{self.hub.servers[name].origin}一起開關")
            await self.hub.set_enabled(name, on)
        elif kind == "skill":
            if name not in self.skills.all:
                raise Reject(404, "沒有這個 skill")
            (self.skills.off.discard if on else self.skills.off.add)(name)
        else:
            raise Reject(400, "kind 要是 plugin、mcp 或 skill")
        self.store.set_toggle(kind, name, on, by)

    # ── 事件 ───────────────────────────────────
    def emit(self, tid: str, kind: str, data: dict) -> None:
        if kind == "token":                           # 逐字內容不進資料庫，最後的答案才存
            self.partial[tid] = self.partial.get(tid, "") + data["text"]
        else:
            if kind in ("nudge", "tool_start"):
                self.partial[tid] = ""
            if kind == "usage":
                self.store.add_tokens(tid, data["in"], data["out"])
            if kind == "tool_end" and data["denied"]:
                self.store.q("UPDATE tasks SET denied=denied+1 WHERE task_id=?", tid)
            self.store.event(tid, kind, data)
        for q in self.listeners.get(tid, ()):
            q.put_nowait({**data, "event": kind})

    async def watch(self, tid: str):
        """先重播已經發生的，再接著送新的；斷線重連不會漏。"""
        q: asyncio.Queue = asyncio.Queue()
        self.listeners.setdefault(tid, set()).add(q)
        try:
            for e in self.store.events(tid):
                yield e
            if self.partial.get(tid):
                yield {"event": "token", "text": self.partial[tid]}
            while True:
                t = self.store.task(tid)
                if t["status"] not in ("queued", "running") and q.empty():
                    yield {"event": "end", "task": t}
                    return
                try:
                    yield await asyncio.wait_for(q.get(), 10)
                except asyncio.TimeoutError:
                    yield {"event": "ping"}
        finally:
            left = self.listeners.get(tid, set())
            left.discard(q)
            if not left:
                self.listeners.pop(tid, None)

    # ── 送出、核准、取消 ───────────────────────
    async def submit(self, who: Who, agent: str, project: str, text: str, model: str = "auto", session: str = "",
                     level_max: str = "", images: list[str] | None = None, web: bool = False,
                     mode: str = "", effort: int = -1) -> dict:
        a, images = self.agents.get(agent), images or []
        if not a:
            raise Reject(404, "沒有這個 Agent")
        proj = self.s.projects().get(project)
        if not proj or not (proj.visible_to(who.handle) or who.admin):
            raise Reject(404, "要先選一個你能用的專案")
        if web and not proj.web:
            raise Reject(400, "產學專案不能連網。" if proj.industry else "這個專案沒有開放連網，請負責人在 projects.json 打開。")
        if web and who.role == "guest":
            raise Reject(403, "訪客不能連網。")
        if mode and mode not in MODES:
            raise Reject(400, f"模式只有 {'、'.join(MODES)}")
        if not text.strip():
            raise Reject(400, "內容是空的")
        if any(not i.startswith(IMAGE_HEAD) for i in images):
            raise Reject(400, "圖片只收 PNG、JPEG、WebP")
        level = level_min(a.level, proj.level_max, who.level, *([level_max] if level_max else []))
        if session:
            ses = self.store.session(session)
            if not ses or ses["owner"] != who.handle or ses["project"] != project:
                raise Reject(404, "沒有這個工作階段")
        try:
            choice = self.router.pick(model, text, bool(images) or await self._recent_image(session))
        except ValueError as e:
            raise Reject(400, str(e))
        if effort >= 0:
            choice.think = effort >= 2 and self.router.thinks(choice.model)
        if images and not self.router.vision(choice.model):
            raise Reject(400, "這個模型看不懂圖片，請改用「自動」或 Gemma 4。")
        # 檢查與建立之間不能有 await，不然同一個工作階段可能同時進來兩則
        if session and any(t["status"] in ACTIVE for t in self.store.tasks(who.handle, session=session, limit=5)):
            raise Reject(409, "上一則還沒結束。等它做完，或先取消。")
        if sum(t["status"] in ("queued", "running") for t in self.store.tasks(who.handle, limit=200)) >= QUEUE_PER_USER:
            raise Reject(429, f"你已經有 {QUEUE_PER_USER} 件在排隊，等做完一件再送。")
        session = session or self.store.new_session(who.handle, project, agent, text.strip().split("\n")[0])
        tid = self.store.new_task(session=session, owner=who.handle, project=project, agent=agent, level_used=level,
                                  model=choice.model, think=int(choice.think), why=choice.why, input=text, web=int(web),
                                  mode=mode, effort=effort)
        self.extra[tid] = {"images": images}
        self.emit(tid, "model", {"model": choice.model, "think": choice.think, "why": choice.why, "auto": choice.auto})
        await self._enqueue(tid)
        return self.store.task(tid)

    async def _recent_image(self, session: str) -> bool:
        """上一則有貼圖的話，追問也要用看得懂圖的模型。"""
        if not session:
            return False
        snap = await self.graph.aget_state({"configurable": {"thread_id": session}})
        humans = [m for m in snap.values.get("messages", []) if isinstance(m, HumanMessage) and not m.additional_kwargs.get("nudge")]
        return any(not isinstance(m.content, str) for m in humans[-1:])

    async def _enqueue(self, tid: str) -> None:
        async with self.wake:
            self.queue.append(tid)
            self._positions()
            self.wake.notify()

    def _positions(self) -> None:
        for i, tid in enumerate(self.queue):
            ahead = i + len(self.running)
            self.store.update(tid, eta_text=f"前面還有 {ahead} 件" if ahead else "馬上開始")

    def _owned(self, who: Who, tid: str) -> dict:
        t = self.store.task(tid)
        if not t or (t["owner"] != who.handle and not who.admin):
            raise Reject(404, "沒有這個任務")
        return t

    async def approve(self, who: Who, tid: str, decision: str, note: str = "") -> dict:
        t = self._owned(who, tid)
        if t["status"] != "waiting_approval":
            raise Reject(409, "這個任務現在不需要核准")
        if decision not in ("approve", "reject"):
            raise Reject(400, "decision 要是 approve 或 reject")
        items = t["pending"]["items"]
        if decision == "approve" and not all(allows(who.level, i["effect"]) for i in items):
            raise Reject(403, "你的權限不能核准這個動作")
        self.extra[tid] = {"answer": {"decision": decision, "note": note[:500], "items": items, "by": who.handle}}
        self.store.update(tid, status="queued", pending=None)
        self.emit(tid, "decision", {"decision": decision, "by": who.handle, "note": note[:500]})
        await self._enqueue(tid)
        return self.store.task(tid)

    async def cancel(self, who: Who, tid: str) -> dict:
        t = self._owned(who, tid)
        if t["status"] not in ACTIVE:
            return t
        job = self.running.get(tid)
        if job:
            job.cancel()
            await asyncio.wait([job], timeout=10)
        if tid in self.queue:
            self.queue.remove(tid)
        self.extra.pop(tid, None)
        self.store.update(tid, status="cancelled", pending=None, eta_text="", finished_at=time.time())
        self.emit(tid, "cancelled", {"by": who.handle})
        return self.store.task(tid)

    # ── 工作階段 ───────────────────────────────
    def own_session(self, who: Who, sid: str) -> dict:
        ses = self.store.session(sid)
        if not ses or ses["owner"] != who.handle:
            raise Reject(404, "沒有這個工作階段")
        return ses

    async def drop_session(self, who: Who, sid: str) -> None:
        self.own_session(who, sid)
        if any(t["status"] in ACTIVE for t in self.store.tasks(who.handle, session=sid, limit=5)):
            raise Reject(409, "還有事情在做。等它做完或先取消，再刪除。")
        self.store.drop_session(sid)
        await self._checkpoints.adelete_thread(sid)

    # ── 執行 ───────────────────────────────────
    async def _worker(self) -> None:
        while True:
            async with self.wake:
                await self.wake.wait_for(lambda: self.queue)
                tid = self.queue.pop(0)
                job = self.running[tid] = asyncio.create_task(self._execute(tid))
                self._positions()
            try:
                await asyncio.wait([job])
            finally:
                self.running.pop(tid, None)
                self._positions()

    def _run_for(self, t: dict) -> g.Run:
        # 排隊或等核准可能隔很久，執行當下再查一次：人還在不在、專案還能不能用、等級有沒有被調低
        agent, project, role = self.agents.get(t["agent"]), self.s.projects().get(t["project"]), self.keys.role_of(t["owner"])
        if not role:
            raise Reject(403, "這個帳號已經停用，任務不再執行。")
        if not agent or not project or not (project.visible_to(t["owner"]) or role == "admin"):
            raise Reject(403, "你已經不能使用這個專案，任務不再執行。")
        level = level_min(t["level_used"], agent.level, project.level_max, ROLES[role])
        web = t["web"] and project.web and role != "guest"
        tools = [x for x in self.registry.select([*agent.tools, *(["web_search", "web_fetch"] if web else [])])
                 if allows(level, x.effect) and (web or x.effect != "web")]
        if t["mode"] == "plan":
            tools = [x for x in tools if x.effect in ("read", "web")]
        if project.industry:                          # 產學專案：不掛 MCP、不連外
            tools = [x for x in tools if not x.source.startswith("MCP") and x.effect != "network"]
        active = [p for p in self.plugins if p.on]
        return g.Run(agent, Ctx(project, t["owner"]), level, Choice(t["model"], t["think"], t["why"], True, self.router.reasoning(t["model"], t["think"], t["effort"]),
                                                                           self.router.context(t["model"])), tools,
                     self.skills.catalog() if "load_skill" in agent.tools else "", self.router.vision(t["model"]),
                     lambda kind, data: self.emit(t["task_id"], kind, data),
                     [h for p in active for h in p.before], [h for p in active for h in p.after], web, t["mode"],
                     EFFORT_STEPS[t["effort"]] if t["effort"] >= 0 else self.s.max_steps)

    def _message(self, t: dict, images: list[str]) -> HumanMessage:
        text = t["input"]
        if text.startswith("/"):                      # 使用者直接打 /skill名稱
            head, *rest = text[1:].split(maxsplit=1)
            if any(s.id == head for s in self.skills.enabled()):
                text = f"{self.skills.render(head)}\n\n---\n使用者的要求：{rest[0] if rest else '照這個 skill 做。'}"
        if not images:
            return HumanMessage(text)
        return HumanMessage([{"type": "text", "text": text}, *({"type": "image_url", "image_url": {"url": i}} for i in images)])

    async def _execute(self, tid: str) -> None:
        t, extra = self.store.task(tid), self.extra.pop(tid, {})
        self.store.update(tid, status="running", eta_text="", started_at=t["started_at"] or time.time())
        self.emit(tid, "running", {})

        def waiting(info):
            text = f"顯卡忙：{info.get('holder', '其他工作')}使用中，你排第 {info.get('position', '?')} 位"
            self.store.update(tid, eta_text=text)
            self.emit(tid, "gpu_wait", {"text": text})

        on_wait.set(waiting)
        self.partial[tid] = ""
        try:
            config = {"configurable": {"thread_id": t["session"], "run": self._run_for(t)}, "recursion_limit": 100}
            if "answer" in extra:
                start = Command(resume=extra["answer"])
            else:
                start = {"messages": [self._message(t, extra.get("images", []))], "verdicts": [], "steps": 0, "reads": 0, "nudges": 0}
            state = await self.graph.ainvoke(start, config)
            stop = state.get("__interrupt__")
            if stop:
                pending = stop[0].value
                self.store.update(tid, status="waiting_approval", eta_text="", pending=json.dumps(pending, ensure_ascii=False))
                self.emit(tid, "approval", pending)
                return
            answer = str(state["messages"][-1].content).strip()
            self.store.update(tid, status="done" if answer else "needs_review", answer=answer, eta_text="", finished_at=time.time(),
                              error_hint="" if answer else "模型沒有給出答案，請換個問法。")
            self.emit(tid, "answer", {"text": answer})
        except asyncio.CancelledError:
            self.store.update(tid, status="cancelled", eta_text="", finished_at=time.time())
            raise
        except Reject as e:
            self.store.update(tid, status="failed", error_hint=e.message, eta_text="", finished_at=time.time())
            self.emit(tid, "error", {"kind": "rejected", "text": e.message})
        except Exception as e:
            text = str(e)
            busy = "顯卡忙" in text or "gpu_busy" in text
            hint = "顯卡忙，排隊超過上限。晚點再送一次。" if busy else HINTS.get(type(e).__name__, f"執行失敗（{type(e).__name__}）。")
            self.store.update(tid, status="failed", error_hint=hint, eta_text="", finished_at=time.time())
            self.emit(tid, "error", {"kind": "gpu_busy" if busy else "failed", "text": hint})
            print(f"[{tid}] {type(e).__name__}: {text[:300]}", flush=True)
        finally:
            self.partial.pop(tid, None)

    # ── 給前端的清單 ───────────────────────────
    def toolbox(self) -> dict:
        def tool(t):
            return {"name": t.name, "description": t.description, "effect": t.effect, "source": t.source}
        return {
            "tools": [tool(t) for t in self.registry.tools.values()],
            "mcp": [{"name": s.name, "description": s.cfg.get("description", ""), "transport": s.cfg.get("transport", "stdio"),
                     "enabled": s.enabled, "state": s.state, "error": s.error, "from": s.origin, "tools": [tool(t) for t in s.tools]}
                    for s in self.hub.servers.values()],
            "plugins": [{"name": p.name, "version": p.version, "description": p.description, "enabled": p.on, "error": p.error,
                         "tools": [t.name for t in p.tools], "skills": [s.id for s in p.skills], "mcp": list(p.mcp),
                         "hooks": len(p.before) + len(p.after)} for p in self.plugins],
            "skills": [{"id": s.id, "name": s.name, "description": s.description, "source": s.source, "risk": s.risk, "risk_why": s.risk_why, "files": s.files(),
                        "enabled": s.id not in self.skills.off} for s in self.skills.all.values()],
            "skill_errors": self.skills.errors,
            "web_source": self.web.source,
        }

    def agent_list(self, who: Who) -> list[dict]:
        return [{"id": a.id, "name": a.name, "description": a.description, "level": a.level, "level_for_you": level_min(a.level, who.level),
                 "tools": [t.name for t in self.registry.select(a.tools)]} for a in self.agents.values()]
