"""Skills：一個資料夾一份 SKILL.md。平常只讓模型看到名稱與說明，需要時才載入內文。"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .skill_risk import assess
from .tools import Tool
from .workspace import ToolError, is_secret

S = {"type": "string"}


@dataclass
class Skill:
    id: str
    name: str
    description: str
    folder: Path
    body: str
    source: str
    risk: str = "低"
    risk_why: list[str] = field(default_factory=list)

    def files(self) -> list[str]:
        return [p.relative_to(self.folder).as_posix() for p in sorted(self.folder.rglob("*"))
                if p.is_file() and p.name != "SKILL.md" and not is_secret(p.name)][:20]


def frontmatter(text: str) -> tuple[dict, str]:
    m = re.match(r"^\ufeff?---\r?\n(.*?)\r?\n---\r?\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    meta = yaml.safe_load(m.group(1))
    return (meta if isinstance(meta, dict) else {}), m.group(2).strip()


def discover(folder: Path, source: str, errors: list | None = None) -> list[Skill]:
    """讀一個資料夾裡的 Skills。寫壞的跳過並記在 errors，不影響其他的。"""
    out = []
    for file in sorted(folder.glob("*/SKILL.md")) if folder.is_dir() else []:
        sid, problem, meta, body = file.parent.name, "", {}, ""
        try:
            meta, body = frontmatter(file.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, yaml.YAMLError) as e:
            problem = "檔案要存成 UTF-8" if isinstance(e, UnicodeDecodeError) else f"開頭的設定寫錯：{str(e).splitlines()[0]}"
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", sid):
            problem = "資料夾名稱只能用小寫英數與連字號"   # 跟 OpenCode 同一套命名規則，兩邊才能共用
        elif not problem and not meta.get("description"):
            problem = "少了 description"
        if problem:
            if errors is not None:
                errors.append({"id": sid, "source": source, "error": problem})
            continue
        out.append(Skill(sid, str(meta.get("name", sid)), str(meta["description"]), file.parent, body, source, *assess(file.parent)))
    return out


class SkillBook:
    def __init__(self):
        self.all: dict[str, Skill] = {}
        self.off: set[str] = set()
        self.errors: list[dict] = []

    def add(self, skills: list[Skill]) -> None:
        for s in skills:
            self.all.setdefault(s.id, s)

    def enabled(self) -> list[Skill]:
        return [s for s in self.all.values() if s.id not in self.off]

    def get(self, sid: str) -> Skill:
        skill = self.all.get(str(sid).lstrip("/"))
        if not skill or skill.id in self.off:
            raise ToolError(f"沒有這個 skill：{sid}。可用的有：{'、'.join(s.id for s in self.enabled()) or '（無）'}")
        return skill

    def catalog(self) -> str:
        rows = [f"- {s.id}：{s.description}" for s in self.enabled()]
        return "可用的 Skills（符合情況時先用 load_skill 讀做法再動手）：\n" + "\n".join(rows) if rows else ""

    def render(self, sid: str) -> str:
        s = self.get(sid)
        extra = f"\n\n附檔（用 read_skill_file 讀）：{'、'.join(s.files())}" if s.files() else ""
        return f"# Skill：{s.name}\n\n{s.body}{extra}"

    def tools(self) -> list[Tool]:
        def load_skill(ctx, id):
            return self.render(id)

        def read_skill_file(ctx, id, path):
            s = self.get(id)
            if path not in s.files():
                raise ToolError(f"這個 skill 的附檔只有：{'、'.join(s.files()) or '（無）'}")
            try:
                return (s.folder / path).read_text(encoding="utf-8")
            except UnicodeDecodeError:
                raise ToolError(f"{path} 不是文字檔，讀不了。需要的話請使用者自己打開看。")

        return [
            Tool("load_skill", "讀一個 skill 的完整做法。", {"id": S}, ["id"], "read", load_skill, "Skills"),
            Tool("read_skill_file", "讀 skill 資料夾裡的附檔。", {"id": S, "path": S}, ["id", "path"], "read", read_skill_file, "Skills"),
        ]
