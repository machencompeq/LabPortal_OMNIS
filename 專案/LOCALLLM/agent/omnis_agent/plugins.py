"""外掛：一個資料夾一個外掛，可以帶工具、掛勾、Skills 與 MCP 設定。

plugin.json  { name, version, description, entry?, skills?, mcp?, enabled? }
plugin.py    def register(api): ...

外掛的程式跟服務同一個權限執行，所以只能由管理者放進伺服器的 plugins 資料夾，
網頁上只能開關，不能上傳。
"""
import importlib.util
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .skills import Skill, discover
from .tools import Tool


class Deny(Exception):
    """掛勾丟這個就會擋下工具，訊息會回給模型。"""


@dataclass
class Plugin:
    name: str
    version: str
    description: str
    folder: Path
    default_on: bool = True
    tools: list[Tool] = field(default_factory=list)
    skills: list[Skill] = field(default_factory=list)
    mcp: dict = field(default_factory=dict)
    before: list[Callable] = field(default_factory=list)
    after: list[Callable] = field(default_factory=list)
    error: str = ""


class Api:
    """外掛 register() 拿到的物件。"""

    def __init__(self, plugin: Plugin):
        self._p = plugin

    def tool(self, *, effect: str, description: str, params: dict | None = None, required: list[str] | None = None,
             name: str | None = None, preview: Callable | None = None):
        def wrap(fn):
            self._p.tools.append(Tool(name or fn.__name__, description, params or {}, required or [], effect, fn,
                                      f"外掛 {self._p.name}", preview))
            return fn
        return wrap

    def before_tool(self, fn):
        """fn(ctx, tool_name, args) → 回傳新的 args 或 None；丟 Deny 就擋下。核准前後都會跑，不能有副作用。"""
        self._p.before.append(fn)
        return fn

    def after_tool(self, fn):
        """fn(ctx, tool_name, args, result) → 回傳新的結果或 None。"""
        self._p.after.append(fn)
        return fn


def load(folder: Path) -> Plugin:
    meta = json.loads((folder / "plugin.json").read_text(encoding="utf-8"))
    p = Plugin(meta["name"], str(meta.get("version", "0")), meta.get("description", ""), folder, bool(meta.get("enabled", True)))
    try:
        if meta.get("entry"):
            spec = importlib.util.spec_from_file_location(f"omnis_plugin_{p.name.replace('-', '_')}", folder / meta["entry"])
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.register(Api(p))
        p.skills = discover(folder / meta.get("skills", "skills"), f"外掛 {p.name}")
        p.mcp = meta.get("mcp", {})
    except Exception as e:                 # 一個外掛壞掉不能拖垮整個服務
        p.error = f"{type(e).__name__}: {e}"
        p.tools, p.before, p.after = [], [], []
    return p


def load_all(folder: Path) -> list[Plugin]:
    out = []
    for f in sorted(folder.glob("*/plugin.json")) if folder.is_dir() else []:
        try:
            p = load(f.parent)
            if any(o.name == p.name for o in out):
                p = Plugin(p.name, p.version, p.description, f.parent, False, error=f"已經有同名的外掛：{p.name}")
            out.append(p)
        except Exception as e:
            out.append(Plugin(f.parent.name, "?", "plugin.json 讀不懂", f.parent, False, error=str(e)))
    return out
