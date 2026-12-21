"""Skill 的風險等級：看它「能做到什麼」，不看內容講什麼。只用標準函式庫，工具/開源skill.py 也用這一份。

  低  只有文字說明。
  中  附程式，或叫模型在電腦上跑指令。
  高  會連外抓東西、安裝套件、部署上線，或會碰金鑰與帳號。

這是用文字比對的初步分級，抓得到明顯的，抓不到刻意藏的。採用前還是要有人讀過 SKILL.md。
"""
import re
from pathlib import Path

LEVELS = ["低", "中", "高"]
CODE = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".sh", ".bash", ".ps1", ".bat", ".cmd", ".rb", ".pl", ".exe", ".dll", ".jar"}
TEXT = CODE | {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".html", ".css", ".xml", ".csv", ""}
ASSET = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".ttf", ".otf", ".woff", ".woff2", ".pdf", ".xsd"}
HIGH = [
    ("會安裝套件", r"\b(?:npm|pnpm|yarn|bun)\s+(?:i|install|add|create)\b|\b(?:npx|bunx|uvx)\s+\S|\bpip3?\s+install\b|\buv\s+(?:add|pip)\b|\b(?:brew|apt|apt-get|winget|choco)\s+install\b|\bplaywright\s+install\b"),
    ("會連外抓東西", r"\bcurl\s+\S|\bwget\s+\S|\bInvoke-WebRequest\b|\biwr\s+\S|\bWebFetch\b|\brequests\.(?:get|post|put)\(|\burllib\.request\b|\bhttpx\.|\bfetch\(\s*[\"'`]https?:|\braw\.githubusercontent\.com"),
    ("會部署或推送出去", r"\bgit\s+push\b|\bvercel\s+(?:deploy|--prod|link|login)\b|\bdocker\s+push\b|\bnpm\s+publish\b|\bgh\s+(?:pr|release|repo)\s+create\b"),
    ("會用到金鑰或帳號", r"\b[A-Z][A-Z0-9_]*(?:API_KEY|TOKEN|SECRET|PASSWORD)\b"),
    ("會刪檔或提高權限", r"\brm\s+-\w*[rf]\w*\s|\bsudo\s+\S|\bRemove-Item\b.*-Recurse"),
]
SHELL = re.compile(r"```(?:bash|sh|shell|zsh|console|powershell|ps1|cmd)\b|\b(?:python3?|node|bash)\s+[\w./-]+\.(?:py|js|mjs|sh|ts)\b", re.I)


def assess(folder: Path) -> tuple[str, list[str]]:
    """回傳等級與原因。不認得的檔案類型算中風險，要人去看是什麼。"""
    level, why, seen = 0, [], set()

    def add(n: int, text: str) -> None:
        nonlocal level
        level = max(level, n)
        if text not in seen:
            seen.add(text)
            why.append(text)

    scripts = 0
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        ext = f.suffix.lower()
        scripts += ext in CODE
        if ext not in TEXT | ASSET:
            add(1, f"有不認得的檔案（{ext}）")
        if ext not in TEXT:
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        for name, pattern in HIGH:
            if re.search(pattern, text):
                add(2, name)
        if ext == ".md" and SHELL.search(text):
            add(1, "會叫模型跑指令")
    if scripts:
        add(1, f"附 {scripts} 個程式檔")
    return LEVELS[level], why or ["只有文字說明"]
