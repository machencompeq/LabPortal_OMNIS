"""工作區的檔案存取：路徑不能跑出去，機密檔永遠碰不到。"""
import fnmatch
import hashlib
import os
import re
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".pytest_cache", "dist", "build", "site-packages", ".idea", ".vscode"}
SECRET = [".env", ".env.*", "*.pem", "*.key", "*.pfx", "id_rsa*", "id_ed25519*", "*金鑰*", "*secret*", "credentials*.json", "keys.json",
          ".npmrc", ".netrc", ".pypirc", ".git-credentials", "*.p12", "*.kdbx"]
SECRET_OK = [".env.example"]
TEXT_MAX = 2_000_000
# 這個行程裡當作不存在的檔案（fnmatch，比對相對路徑）。基準考試時用來藏考卷，免得 Agent 搜到題目直接抄答案；線上服務是空的
HIDDEN: list[str] = []


class ToolError(Exception):
    """給模型看的錯誤；訊息要說怎麼修正。"""


def is_secret(rel: str) -> bool:
    parts = [p.lower() for p in Path(rel).parts]
    if "_private" in parts or ".git" in parts:
        return True
    for part in parts:
        if any(fnmatch.fnmatch(part, ok) for ok in SECRET_OK):
            continue
        if any(fnmatch.fnmatch(part, pat) for pat in SECRET):
            return True
    return False


def is_hidden(rel: str) -> bool:
    return any(fnmatch.fnmatch(rel, pat) for pat in HIDDEN)


def resolve(root: Path, rel: str) -> Path:
    rel = str(rel or ".").strip().replace("\\", "/")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise ToolError("路徑要寫成相對於專案根目錄，例如 src/app.py。")
    # 冒號與 NUL 在 Windows 有特殊意義（例如 .env::$DATA 會讀到 .env），正常檔名不會有
    if ":" in rel or "\0" in rel:
        raise ToolError("路徑裡有不能用的字元。")
    root = root.resolve()
    # resolve() 會跟著符號連結走，所以連到外面的連結在這裡就會被擋
    target = (root / rel).resolve()
    if target != root and root not in target.parents:
        raise ToolError("路徑不能離開這個專案。")
    inside = target.relative_to(root).as_posix()
    if is_secret(rel) or is_secret(inside):
        raise ToolError("這是機密檔，不能讀也不能寫。")
    if is_hidden(inside):
        raise ToolError(f"沒有這個檔案：{rel}。")
    return target


def walk(root: Path, sub: str = "."):
    """走訪專案裡的一般檔案，回傳（絕對路徑, 相對路徑）。"""
    base = resolve(root, sub)
    root = root.resolve()
    if base.is_file():
        yield base, base.relative_to(root).as_posix()
        return
    for folder, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".venv") and not is_secret(d))
        for name in sorted(files):
            path = Path(folder) / name
            rel = path.relative_to(root).as_posix()
            if not is_secret(rel) and not path.is_symlink() and not is_hidden(rel):
                yield path, rel


def _folders(root: Path):
    for folder, dirs, _ in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".venv") and not is_secret(d))
        for d in dirs:
            rel = (Path(folder) / d).relative_to(root).as_posix()
            if not is_secret(rel) and not (Path(folder) / d).is_symlink():
                yield rel


def locate(root: Path, rel: str, kind: str = "file") -> tuple[Path, str]:
    """找檔案或資料夾（kind：file、dir、any）。照寫的找不到時，找結尾相符而且只有一個的路徑：
    gpt-oss 常把中文資料夾名稱漏掉，例如把 專案/LOCALLLM/host 寫成 LOCALLLM/host（2026-12-23 基準實測）。
    回傳（位置, 給模型看的改正說明）；照原樣找到時說明是空字串。"""
    target = resolve(root, rel)
    if target.exists():
        return target, ""
    want = str(rel).strip().replace("\\", "/").strip("/")
    while want.startswith("./"):
        want = want[2:]
    top = root.resolve()
    pool = []
    if kind in ("dir", "any"):
        pool += list(_folders(top))
    if kind in ("file", "any"):
        pool += [r for _, r in walk(top)]
    hits = [r for r in pool if r.endswith("/" + want)]
    noun = {"file": "檔案", "dir": "資料夾"}.get(kind, "路徑")
    if len(hits) == 1:
        return resolve(root, hits[0]), f"（沒有 {want}，改用 {hits[0]}。之後請照這個路徑寫）"
    if hits:
        raise ToolError(f"沒有 {want}。結尾相符的{noun}有好幾個，請寫完整路徑：{'、'.join(hits[:6])}")
    name = want.rsplit("/", 1)[-1]
    same = [r for r in pool if r.rsplit("/", 1)[-1] == name][:6]
    hint = f"同名的有：{'、'.join(same)}" if same else "先用 search_project 或 list_tree 找。"
    raise ToolError(f"沒有這個{noun}：{want}。路徑要從專案根目錄寫起，照搜尋結果原樣抄，中文資料夾名稱也要寫。{hint}")


def read_text(path: Path) -> str:
    if path.stat().st_size > TEXT_MAX:
        raise ToolError("檔案太大，這個工具讀不了。")
    data = path.read_bytes()
    if b"\0" in data[:4096]:
        raise ToolError("這不是文字檔。")
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "new"
