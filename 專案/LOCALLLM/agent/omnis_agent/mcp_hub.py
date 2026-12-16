"""MCP 客戶端：每個伺服器一條常駐連線，斷了下次呼叫自動重連。"""
import asyncio
import os
import re
import sys
from contextlib import AsyncExitStack
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from .config import HERE
from .tools import Registry, Tool
from .workspace import ToolError

CONNECT_S = 30
CALL_S = 120
# 只傳啟動程式需要的環境變數，不把服務的金鑰交給別人的 MCP 伺服器
PASS_ENV = ["PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "OMNIS_REPO", "OMNIS_GATE_STATUS_URL"]


def expand(text: str) -> str:
    def get(m):
        if m.group(1) not in os.environ:
            raise ToolError(f"沒有設定環境變數 {m.group(1)}")
        return os.environ[m.group(1)]
    return re.sub(r"\$\{(\w+)\}", get, text)


class Server:
    def __init__(self, name: str, cfg: dict, source: str = ""):
        self.name, self.cfg = name, cfg
        self.source = f"MCP {name}"
        self.origin = source
        self.enabled = bool(cfg.get("enabled", True))
        self.state, self.error = "未連線", ""
        self.tools: list[Tool] = []
        self._session: ClientSession | None = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()

    def effect_of(self, tool: str) -> str:
        return self.cfg.get("effects", {}).get(tool, self.cfg.get("default_effect", "write"))

    async def _hold(self, ready: asyncio.Future):
        """連線的開與關要在同一個 task 裡，所以由這個 task 一直拿著。"""
        try:
            async with AsyncExitStack() as stack:
                if self.cfg.get("transport", "stdio") == "stdio":
                    cmd = [sys.executable if i == 0 and c == "python" else expand(c) for i, c in enumerate(self.cfg["command"])]
                    env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
                    env |= {"PYTHONUTF8": "1", **{k: expand(v) for k, v in self.cfg.get("env", {}).items()}}
                    params = StdioServerParameters(command=cmd[0], args=cmd[1:], env=env, cwd=str(HERE))
                    read, write = await stack.enter_async_context(stdio_client(params))
                else:
                    headers = {k: expand(v) for k, v in self.cfg.get("headers", {}).items()}
                    http = await stack.enter_async_context(create_mcp_http_client(headers=headers))
                    read, write, _ = await stack.enter_async_context(streamable_http_client(self.cfg["url"], http_client=http))
                session = await stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
                listed = (await session.list_tools()).tools
                self._session = session
                self.tools = [self._wrap(t) for t in listed]
                self.state, self.error = "已連線", ""
                if not ready.done():
                    ready.set_result(True)
                await self._stop.wait()
        except BaseException as e:
            inner = e
            while isinstance(inner, BaseExceptionGroup) and inner.exceptions:
                inner = inner.exceptions[0]
            self.state, self.error = "連不上", f"{type(inner).__name__}: {inner}"[:300]
            if not ready.done():
                ready.set_exception(ToolError(f"MCP {self.name} 連不上：{self.error}"))
            if isinstance(e, asyncio.CancelledError):
                raise
        finally:
            self._session = None
            if self.state == "已連線":
                self.state = "未連線"

    async def connect(self) -> None:
        async with self._lock:
            if self._session:
                return
            await self._close()
            self._stop = asyncio.Event()
            ready = asyncio.get_running_loop().create_future()
            self._task = asyncio.create_task(self._hold(ready))
            try:
                await asyncio.wait_for(asyncio.shield(ready), CONNECT_S)
            except asyncio.TimeoutError:
                ready.cancel()
                await self._close()
                self.state, self.error = "連不上", f"{CONNECT_S} 秒沒有回應"
                raise ToolError(f"MCP {self.name} {self.error}")

    async def _close(self) -> None:
        if self._task:
            self._stop.set()
            try:
                await asyncio.wait_for(self._task, 5)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                self._task.cancel()
            self._task = None

    async def close(self) -> None:
        async with self._lock:
            await self._close()

    def _wrap(self, t) -> Tool:
        schema = t.inputSchema or {}
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", f"{self.name}_{t.name}")[:64]

        async def call(ctx, args):
            for attempt in (1, 2):
                if not self._session:
                    await self.connect()
                try:
                    res = await self._session.call_tool(t.name, args, read_timeout_seconds=timedelta(seconds=CALL_S))
                    break
                except ToolError:
                    raise
                except Exception as e:
                    await self.close()
                    # 會改東西的工具不自動重試，免得同一件事做兩次
                    if attempt == 2 or self.effect_of(t.name) != "read":
                        raise ToolError(f"MCP {self.name} 呼叫失敗：{type(e).__name__}: {e}")
            text = "\n".join(getattr(c, "text", f"（{c.type} 內容，無法顯示）") for c in res.content)
            if res.isError:
                raise ToolError(text or "MCP 工具回報錯誤")
            return text

        return Tool(safe, (t.description or t.name).strip()[:500], schema.get("properties", {}), schema.get("required", []),
                    self.effect_of(t.name), call, self.source)


class Hub:
    def __init__(self, registry: Registry):
        self.registry = registry
        self.servers: dict[str, Server] = {}

    def add(self, name: str, cfg: dict, source: str = "") -> None:
        if name not in self.servers:
            self.servers[name] = Server(name, cfg, source)

    async def start(self, name: str) -> None:
        s = self.servers[name]
        self.registry.drop_source(s.source)
        try:
            await s.connect()
        except Exception as e:
            s.error = s.error or str(e)
            return
        for t in s.tools:
            try:
                self.registry.add(t)
            except ValueError as e:
                s.error = str(e)

    async def set_enabled(self, name: str, on: bool) -> None:
        s = self.servers[name]
        s.enabled = on
        if on:
            await self.start(name)
        else:
            self.registry.drop_source(s.source)
            await s.close()
            s.state, s.error, s.tools = "已關閉", "", []

    async def start_all(self) -> None:
        await asyncio.gather(*(self.start(n) for n, s in self.servers.items() if s.enabled))

    async def close_all(self) -> None:
        await asyncio.gather(*(s.close() for s in self.servers.values()), return_exceptions=True)
