"""設定全部從環境變數與 JSON 檔來，程式裡不寫死網址、模型或路徑。"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # 專案/LOCALLLM/agent
LLM_DIR = HERE.parent                                   # 專案/LOCALLLM

LEVELS = ["R0", "R1", "R2", "R3", "R4"]
# web 是「只讀公開網頁」：不看等級，看專案有沒有開放、使用者這次有沒有打開。network 是其他任意連外，要 R4
EFFECT_LEVEL = {"read": "R0", "web": "R0", "propose": "R1", "write": "R2", "exec": "R3", "network": "R4"}


# 模式只決定「要不要停下來問人」，不會讓等級變高。空字串是沒有選模式的舊行為：讀取不問，其他都問
MODES = {"manual": "手動", "edits": "接受修改", "plan": "規劃", "auto": "自動"}
EFFORT_STEPS = [4, 12, 16, 24]            # 思考程度 0 到 3，最多查幾輪；2 以上才開模型的思考模式


def level_min(*levels: str) -> str:
    return min(levels, key=LEVELS.index)


def allows(level: str, effect: str) -> bool:
    return LEVELS.index(level) >= LEVELS.index(EFFECT_LEVEL[effect])


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in _env(name, default).split(",") if x.strip()]


@dataclass
class Project:
    name: str
    path: Path
    level_max: str = "R2"
    industry: bool = False                # 產學：不掛 MCP、不准連外
    members: list[str] = field(default_factory=lambda: ["*"])
    checks: dict[str, list[str]] = field(default_factory=dict)   # 准跑的檢查指令
    web: bool = False                     # 負責人開放後，成員才能打開「連網」

    def visible_to(self, handle: str) -> bool:
        return "*" in self.members or handle in self.members


@dataclass
class Settings:
    base_url: str = field(default_factory=lambda: _env("OMNIS_LLM_BASE_URL", "http://127.0.0.1:11436/v1"))
    api_key: str = field(default_factory=lambda: _env("OMNIS_LLM_API_KEY", "none"))
    # 走 VM 內部的 llm-bridge 時，Ollama 只收 localhost 的 Host，這裡可以覆寫
    host_header: str = field(default_factory=lambda: _env("OMNIS_LLM_HOST_HEADER"))
    data_dir: Path = field(default_factory=lambda: Path(_env("OMNIS_AGENT_DATA", str(HERE / "data"))))
    projects_file: Path = field(default_factory=lambda: Path(_env("OMNIS_AGENT_PROJECTS", str(HERE / "projects.json"))))
    mcp_file: Path = field(default_factory=lambda: Path(_env("OMNIS_AGENT_MCP", str(HERE / "mcp.json"))))
    agents_dir: Path = HERE / "agents"
    plugins_dir: Path = field(default_factory=lambda: Path(_env("OMNIS_AGENT_PLUGINS", str(HERE / "plugins"))))
    skills_dir: Path = field(default_factory=lambda: Path(_env("OMNIS_AGENT_SKILLS", str(LLM_DIR / "skills"))))
    # 別人寫的 Skill，由 工具/開源skill.py 採用後放進來
    open_skills_dir: Path = field(default_factory=lambda: Path(_env("OMNIS_AGENT_OPEN_SKILLS", str(LLM_DIR / "skills-open"))))
    models_file: Path = LLM_DIR / "models.json"
    web_dir: Path = HERE / "web"
    context_tokens: int = field(default_factory=lambda: int(_env("OMNIS_LLM_CONTEXT", "16384")))
    output_tokens: int = field(default_factory=lambda: int(_env("OMNIS_LLM_OUTPUT", "3072")))
    max_steps: int = field(default_factory=lambda: int(_env("OMNIS_AGENT_MAX_STEPS", "12")))
    workers: int = field(default_factory=lambda: int(_env("OMNIS_AGENT_WORKERS", "1")))
    # 連網。search_url 是自架的 SearXNG；沒有設定就改查維基百科與論文索引，不需要金鑰
    search_url: str = field(default_factory=lambda: _env("OMNIS_SEARCH_URL"))
    # 另外不准連的公開網段，例如 140.115.0.0/16。校內網站可以讀是 2026-12-17 負責人決定的；私人位址永遠不行
    web_block: list[str] = field(default_factory=lambda: _list("OMNIS_WEB_BLOCK"))
    web_allow: list[str] = field(default_factory=lambda: _list("OMNIS_WEB_ALLOW"))     # 上面網段裡的例外，寫網站名稱
    # 讀網頁時 User-Agent 附的聯絡方式（網址或信箱）。維基百科等網站會擋沒寫聯絡方式的爬蟲；附不附、附什麼由負責人決定，沒設就不附
    web_contact: str = field(default_factory=lambda: _env("OMNIS_WEB_CONTACT"))
    # 網站對話查資料（/tools/）用的共用金鑰，跟反向代理 /v1/ 那把一樣；不填就只收個人金鑰
    tools_key: str = field(default_factory=lambda: _env("OMNIS_TOOLS_KEY"))
    tools_per_min: int = field(default_factory=lambda: int(_env("OMNIS_TOOLS_PER_MIN", "40")))
    # 正式站一律 https；只有本機用 http 測試時才設成 0
    secure_cookie: bool = field(default_factory=lambda: _env("OMNIS_AGENT_SECURE_COOKIE", "1") != "0")

    def projects(self) -> dict[str, Project]:
        if not self.projects_file.exists():
            return {}
        raw = json.loads(self.projects_file.read_text(encoding="utf-8"))
        out = {}
        for name, p in raw.items():
            if name.startswith("_"):
                continue
            path = (self.projects_file.parent / p["path"]).resolve()
            level = p.get("level_max", "R2")
            if p.get("industry"):
                level = level_min(level, "R2")
            out[name] = Project(name, path, level, bool(p.get("industry")), p.get("members", ["*"]), p.get("checks", {}),
                                bool(p.get("web")) and not p.get("industry"))
        return out
