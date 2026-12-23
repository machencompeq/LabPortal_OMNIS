"""OMNIS 的 MCP 伺服器，全部只讀。OpenCode、Agent 服務、其他程式都能接。

本機 stdio：python -m omnis_agent.mcp_server
遠端：Agent 服務把同一組工具掛在 /agent/mcp/，要帶金鑰。
"""
import json
import os
import re
import urllib.request
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from . import workspace as ws
from .config import HERE, Project
from .tools import Ctx, read_project_file, search_project


def repo_root(env=os.environ, here: Path = HERE) -> Path:
    """有設 OMNIS_REPO 就直接用，不去算 here.parents[2]：容器裡程式在 /app/agent，往上只有兩層，算下去會出錯。"""
    return Path(env.get("OMNIS_REPO") or here.parents[2])


REPO = repo_root()
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)


def _ctx() -> Ctx:
    return Ctx(Project("OMNIS", REPO, "R0"), "mcp")


def apps() -> list[dict]:
    text = (REPO / "portal" / "apps.js").read_text(encoding="utf-8")
    out = []
    for block in re.findall(r"\{\s*id:\s*\"[A-Z]+-\d+\".*?content:\s*\"[^\"]*\"\s*\}|\{\s*id:\s*\"[A-Z]+-\d+\".*?note:\s*\"[^\"]*\"\s*\}", text, re.S):
        row = dict(re.findall(r"\b(id|name|brief|status|url|note):\s*\"([^\"]*)\"", block))
        out.append(row)
    return out


def build() -> FastMCP:
    # 對外時由 Agent 服務先驗金鑰，所以關掉只給 localhost 用的 Host 檢查
    server = FastMCP("omnis", instructions="OMNIS 實驗室的查詢工具，全部只讀。", stateless_http=True, json_response=True,
                     streamable_http_path="/", log_level="WARNING",
                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    @server.tool(annotations=READ)
    def list_apps(status: str = "") -> str:
        """列出實驗室的應用：代號、名稱、狀態、網址。status 可填 運作中、開發中、規劃中。"""
        rows = [a for a in apps() if not status or a.get("status") == status]
        return "\n".join(f"{a['id']} {a['name']}｜{a.get('status', '')}｜{a.get('url') or '沒有網址'}｜{a.get('brief', '')}" for a in rows) or "沒有符合的應用。"

    @server.tool(annotations=READ)
    def search_docs(query: str) -> str:
        """在實驗室的 Markdown 文件裡找關鍵字，回傳檔名、行號與章節。"""
        words = [w.lower() for w in re.split(r"[\s,，、]+", query) if w]
        hits = []
        for file, rel in ws.walk(REPO):
            if not rel.endswith(".md"):
                continue
            where = ""
            if file.stat().st_size > ws.TEXT_MAX:
                continue
            for i, line in enumerate(ws.read_text(file).split("\n"), 1):
                if line.startswith("#"):
                    where = line.lstrip("# ")
                n = sum(w in line.lower() for w in words)
                if n:
                    hits.append((-n, rel, i, line.strip()[:140], where))
        hits.sort()
        return "\n".join(f"{rel}:{i} 〔{where}〕 {line}" for _, rel, i, line, where in hits[:20]) or "找不到，換個關鍵字。"

    @server.tool(annotations=READ)
    def read_doc(path: str, start: int = 1, lines: int = 120) -> str:
        """讀一份文件的片段。path 用 search_docs 回傳的檔名。"""
        if not path.endswith(".md"):
            raise ws.ToolError("這個工具只讀 .md 文件。")
        return read_project_file(_ctx(), path, start, lines)

    @server.tool(annotations=READ)
    def schedule_table() -> str:
        """實驗室的排程總表：幾點跑什麼、會不會用到顯卡。"""
        return ws.read_text(REPO / "專案" / "Scheduler" / "docx" / "排程總表.md")[:6000]

    @server.tool(annotations=READ)
    def gpu_status() -> str:
        """顯卡現在誰在用、幾個人在排隊。"""
        url = os.environ.get("OMNIS_GATE_STATUS_URL", "")
        if not url:
            return "還沒接上顯卡仲裁器的狀態（伺服器沒設定 OMNIS_GATE_STATUS_URL）。"
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url, timeout=5) as r:
                return json.dumps(json.load(r), ensure_ascii=False)
        except Exception as e:
            return f"問不到顯卡仲裁器：{type(e).__name__}"

    return server


if __name__ == "__main__":
    build().run("stdio")
