"""工具登記表與內建工具。內建、外掛、MCP 三種來源，登記後對 Agent 都一樣。"""
import asyncio
import difflib
import fnmatch
import inspect
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import workspace as ws
from .config import EFFECT_LEVEL, Project
from .workspace import ToolError

OUTPUT_MAX = 6000  # 每個工具結果最多幾個字，免得一次吃光 16K 上下文


@dataclass
class Ctx:
    """工具執行時拿得到的東西。"""
    project: Project
    user: str
    services: dict[str, Any] = field(default_factory=dict)


@dataclass
class Tool:
    name: str
    description: str
    params: dict
    required: list[str]
    effect: str
    fn: Callable
    source: str = "內建"
    preview: Callable | None = None      # 產生給人看的預覽（diff、要跑的指令），不能有副作用
    auto: Callable | None = None         # auto(ctx, args) 回 True 就不必問人；沒有就照 effect 決定

    def __post_init__(self):
        if self.effect not in EFFECT_LEVEL:
            raise ValueError(f"{self.name} 的 effect 要是 {list(EFFECT_LEVEL)} 其中之一")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.name):
            raise ValueError(f"工具名稱只能用英數、底線與連字號：{self.name}")

    def schema(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                "parameters": {"type": "object", "properties": self.params, "required": self.required}}}

    async def call(self, ctx: Ctx, args: dict) -> str:
        missing = [k for k in self.required if args.get(k) in (None, "")]
        if missing:
            raise ToolError(f"缺少參數：{'、'.join(missing)}")
        if self.source.startswith("MCP"):
            out = self.fn(ctx, args)
        else:
            known = {k: v for k, v in args.items() if k in self.params}
            if inspect.iscoroutinefunction(self.fn):
                out = self.fn(ctx, **known)
            else:
                out = asyncio.to_thread(self.fn, ctx, **known)
        text = await out
        text = text if isinstance(text, str) else str(text)
        if len(text) > OUTPUT_MAX:
            text = text[:OUTPUT_MAX] + f"\n（結果太長，只顯示前 {OUTPUT_MAX} 個字，請縮小範圍再查）"
        return text


class Registry:
    def __init__(self):
        self.tools: dict[str, Tool] = {}

    def add(self, tool: Tool) -> None:
        if tool.name in self.tools:
            raise ValueError(f"工具名稱重複：{tool.name}（已由 {self.tools[tool.name].source} 使用）")
        self.tools[tool.name] = tool

    def drop_source(self, source: str) -> None:
        self.tools = {k: t for k, t in self.tools.items() if t.source != source}

    def select(self, patterns: list[str]) -> list[Tool]:
        return [t for t in self.tools.values() if any(fnmatch.fnmatch(t.name, p) for p in patterns)]


# ── 內建工具 ──────────────────────────────────────────────

def _to_trad(text: str) -> str:
    try:
        from opencc import OpenCC
        return OpenCC("s2tw").convert(text)
    except Exception:
        return text


def list_tree(ctx: Ctx, path: str = ".") -> str:
    base, note = ws.locate(ctx.project.path, path, "dir")
    if not base.is_dir():
        raise ToolError(f"{path} 是檔案，不是資料夾。用 read_project_file 讀它。")
    rows = [note] if note else []
    for item in sorted(base.iterdir(), key=lambda p: (p.is_file(), p.name)):
        rel = item.relative_to(ctx.project.path.resolve()).as_posix()
        if item.name in ws.SKIP_DIRS or ws.is_secret(rel) or ws.is_hidden(rel):
            continue
        rows.append(rel + "/" if item.is_dir() else f"{rel}  {item.stat().st_size} bytes")
    return "\n".join(rows[:200]) or "（空的）"


DEF = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:def|class|function|const|let)\s+([\w$]+)|^(#{1,4} .+)")


CJK = re.compile(r"[\u3400-\u9fff]+")
PAGES = (".html", ".css", ".svg")        # 網頁與樣式：字多又雜，常只是轉述，排在程式與文件後面
SIDE = re.compile(r"(^|/)((tests?|designs)/|test_[^/]*$)")
NEAR = 12                                 # 幾行以內算同一段


def _terms(query: str) -> dict[str, float]:
    """關鍵字與份量。中文沒有空格，整句比對幾乎不會中，所以再拆成兩字一組；整句命中的份量比較重。"""
    out: dict[str, float] = {}
    for word in re.split(r"[\s,，、。；;：:？?！!（）()「」]+", query):
        for w in dict.fromkeys((word.lower(), _to_trad(word).lower())):
            if not w:
                continue
            out[w] = max(out.get(w, 0), 1.5)
            for run in CJK.findall(w):
                out[run] = max(out.get(run, 0), 1.0 + len(run) / 4)
                for i in range(len(run) - 1):
                    out.setdefault(run[i:i + 2], 1.0)
    return out


def search_project(ctx: Ctx, query: str, path: str = ".") -> str:
    """關鍵字拆開比對：越少檔案有的字份量越重，集中在同一段的排越前面；長檔案東湊西湊不加分。每個命中行附上所在的函式或標題。"""
    terms = _terms(query)
    if not terms:
        raise ToolError("請給關鍵字。")
    note = ""
    if str(path or ".").strip() not in ("", ".", "./"):
        where, note = ws.locate(ctx.project.path, path, "any")       # 資料夾寫錯要說出來，不能回「找不到」讓模型以為沒有
        path = where.relative_to(ctx.project.path.resolve()).as_posix() or "."
    total, found = 0, []
    for file, rel in ws.walk(ctx.project.path, path):
        if file.stat().st_size > 400_000:
            continue
        try:
            text = ws.read_text(file)
        except ToolError:
            continue
        total += 1
        low, name = text.lower(), rel.lower()
        kinds = {w for w in terms if w in low or w in name}
        if kinds:
            found.append((rel, name, text, kinds))
    if not found:
        return (note + "\n" if note else "") + f"找不到：{query}。換英文識別字、拆短一點，或用 list_tree 看有哪些檔案。"
    seen = {w: sum(w in kinds for _, _, _, kinds in found) for w in terms}
    weight = {w: v * math.log(1 + total / seen[w]) for w, v in terms.items() if seen[w]}
    ranked = []
    for rel, name, text, kinds in found:
        hits, where = [], ""
        for i, line in enumerate(text.split("\n"), 1):
            m = DEF.match(line)
            if m:
                where = (m.group(1) or m.group(2) or "").strip()
            low = line.lower()
            got = {w for w in kinds if w in low}
            if got:
                hits.append((sum(weight[w] for w in got), i, line.strip()[:160], where, got))
        best = max((h[0] for h in hits), default=0)
        near = 0.0
        for n, h in enumerate(hits):
            words = set(h[4])
            for later in hits[n + 1:]:
                if later[1] - h[1] >= NEAR:
                    break
                words |= later[4]
            near = max(near, sum(weight[w] for w in words))
        score = near + best + sum(weight[w] for w in kinds if w in name)
        score *= (0.5 if name.endswith(PAGES) else 1) * (0.7 if SIDE.search(name) else 1)
        ranked.append((score, rel, len(kinds), hits))
    ranked.sort(key=lambda f: (-f[0], f[1]))
    out = [note] if note else []
    for _, rel, kinds, hits in ranked[:8]:
        out.append(f"{rel}（命中 {kinds} 種關鍵字）")
        for _, i, line, where, _ in sorted(hits, key=lambda h: (-h[0], h[1]))[:4]:
            out.append(f"  {i}: {line}" + (f"  〔在 {where}〕" if where and where not in line else ""))
    if len(ranked) > 8:
        out.append(f"（還有 {len(ranked) - 8} 個檔案命中，縮小關鍵字再查）")
    return "\n".join(out)


READ_MIN = 80       # 模型常只要 5 到 20 行，答案差幾行就看不到（2026-12-23 基準實測），所以往前後補到這麼多


def read_project_file(ctx: Ctx, path: str, start: int = 1, lines: int = 120) -> str:
    file, note = ws.locate(ctx.project.path, path, "file")
    if not file.is_file():
        raise ToolError(f"{path} 是資料夾，不是檔案。用 list_tree 看裡面有什麼。")
    if note:
        path = note + "\n" + file.relative_to(ctx.project.path.resolve()).as_posix()
    body = ws.read_text(file).split("\n")
    start, lines = max(1, int(start)), min(200, max(1, int(lines)))
    if lines < READ_MIN:
        start = max(1, min(start - (READ_MIN - lines) // 2, len(body) - READ_MIN + 1))
        lines = READ_MIN
    part = body[start - 1:start - 1 + lines]
    return f"{path} 第 {start} 到 {start + len(part) - 1} 行，全檔 {len(body)} 行\n" + "\n".join(
        f"{start + i}: {line}" for i, line in enumerate(part))


def _diff(old: str, new: str, path: str) -> str:
    return "\n".join(difflib.unified_diff(old.split("\n") if old else [], new.split("\n"), f"a/{path}", f"b/{path}", lineterm=""))


def _edited(ctx: Ctx, path: str, old: str, new: str) -> tuple[Path, str, str]:
    file = ws.resolve(ctx.project.path, path)
    if not file.is_file():
        raise ToolError(f"沒有這個檔案：{path}。要新增檔案請用 write_file。")
    text = ws.read_text(file)
    count = text.count(old) if old else 0
    if count != 1:
        raise ToolError(f"要取代的原文在檔案裡出現 {count} 次，必須剛好一次。請先讀檔，多帶幾行上下文。")
    return file, text, text.replace(old, new)


def _save(file: Path, text: str) -> None:
    # 保留原檔的換行格式，不要讓整個檔案變成一大片 diff
    crlf = file.exists() and b"\r\n" in file.read_bytes()[:65536]
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(file.name + ".omnis-tmp")
    tmp.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
    os.replace(tmp, file)


def edit_file(ctx: Ctx, path: str, old: str, new: str) -> str:
    file, _, text = _edited(ctx, path, old, new)
    _save(file, text)
    return f"已修改 {path}"


def edit_preview(ctx: Ctx, path: str, old: str, new: str) -> dict:
    file, before, after = _edited(ctx, path, old, new)
    return {"kind": "diff", "title": path, "body": _diff(before, after, path), "digest": ws.digest(file)}


def write_file(ctx: Ctx, path: str, content: str) -> str:
    _save(ws.resolve(ctx.project.path, path), content.replace("\r\n", "\n"))
    return f"已寫入 {path}"


def write_preview(ctx: Ctx, path: str, content: str) -> dict:
    file = ws.resolve(ctx.project.path, path)
    if file.is_dir():
        raise ToolError("這是資料夾，不是檔案。")
    before = ws.read_text(file) if file.exists() else ""
    return {"kind": "diff", "title": path + ("" if file.exists() else "（新檔案）"),
            "body": _diff(before, content.replace("\r\n", "\n"), path), "digest": ws.digest(file)}


def _check(ctx: Ctx, name: str) -> list[str]:
    cmd = ctx.project.checks.get(name)
    if not cmd:
        raise ToolError(f"這個專案能跑的檢查只有：{'、'.join(ctx.project.checks) or '（沒有設定）'}")
    return [sys.executable if c == "python" else c for c in cmd]


def run_check(ctx: Ctx, name: str) -> str:
    """只能跑 projects.json 登記過的指令，不經過 shell，也不帶服務的金鑰。"""
    env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD", k, re.I)}
    env["PYTHONUTF8"] = "1"
    try:
        p = subprocess.run(_check(ctx, name), cwd=ctx.project.path, env=env, capture_output=True, timeout=180)
    except subprocess.TimeoutExpired:
        return "超過 180 秒，已停止。"
    except OSError as e:
        raise ToolError(f"跑不起來：{e}")
    text = (p.stdout + b"\n" + p.stderr).decode("utf-8", errors="replace").strip()
    return f"結束代碼 {p.returncode}\n" + text[-4000:]


def check_preview(ctx: Ctx, name: str) -> dict:
    _check(ctx, name)
    return {"kind": "command", "title": name, "body": " ".join(ctx.project.checks[name]), "digest": ""}


S = {"type": "string"}


def builtin() -> list[Tool]:
    return [
        Tool("list_tree", "列出專案某個資料夾裡有什麼。", {"path": {**S, "description": "相對路徑，預設是根目錄"}}, [], "read", list_tree),
        Tool("search_project", "用關鍵字搜尋專案的檔名與內容，回傳檔名、行號、所在函式。多個關鍵字用空白分開。",
             {"query": S, "path": {**S, "description": "只搜某個資料夾或檔案，可不填"}}, ["query"], "read", search_project),
        Tool("read_project_file", "讀一個檔案的片段，附行號。",
             {"path": S, "start": {"type": "integer", "description": "從第幾行開始"}, "lines": {"type": "integer", "description": "讀幾行，最多 200"}},
             ["path"], "read", read_project_file),
        Tool("edit_file", "把檔案裡剛好出現一次的原文換成新文字。會先給使用者看差異並等核准。",
             {"path": S, "old": {**S, "description": "原文，要跟檔案一模一樣"}, "new": S}, ["path", "old"], "write", edit_file, preview=edit_preview),
        Tool("write_file", "新增檔案或整個覆寫。會先給使用者看差異並等核准。", {"path": S, "content": S}, ["path", "content"],
             "write", write_file, preview=write_preview),
        Tool("run_check", "跑這個專案登記過的檢查，例如單元測試。會先等使用者核准。", {"name": {**S, "description": "檢查的名稱"}}, ["name"],
             "exec", run_check, preview=check_preview),
    ]
