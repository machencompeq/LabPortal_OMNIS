"""工具裝在哪裡。

host/install.py 把 Blender、訓練工具這些裝在 repo 外面，並記在 installed.json。
run.py 沒被告知路徑時從這裡找，所以裝好之後一行指令就能跑，不用每次抄五個路徑。
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
from pathlib import Path


def home(given: str | None = None) -> Path:
    """放工具、下載檔、預設工作資料夾的地方。可以用 --home 或環境變數 OMNIS_M3D_HOME 改。"""
    v = given or os.environ.get("OMNIS_M3D_HOME")
    if v:
        return Path(v).expanduser().resolve()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "OMNIS" / "Modeling3D"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "omnis" / "modeling3d"


def installed(h: Path | None = None) -> dict:
    """裝了哪些：{名稱: {"版本", "sha256", "路徑", "時間"}}。還沒裝過就是空的。"""
    try:
        return json.loads(((h or home()) / "installed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def spare_memory_gb() -> float | None:
    """這台電腦現在還有多少主記憶體可以用（GB）。實體記憶體和「還能配置多少」取小的那個。問不到回 None。"""
    if sys.platform != "win32":
        try:
            return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2 ** 30
        except (AttributeError, OSError, ValueError):
            return None

    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [(n, ctypes.c_uint64) for n in ("phys", "phys_free", "commit", "commit_free", "virt", "virt_free", "ext")]
    s = Status()
    s.size = ctypes.sizeof(s)
    return min(s.phys_free, s.commit_free) / 2 ** 30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None


def torch_python() -> str | None:
    """有 PyTorch 的那個 Python（去背用）。先看環境變數 OMNIS_M3D_TORCH_PYTHON，再用同一份 repo 裡生圖服務的環境；都沒有回 None。
    PyTorch 有好幾 GB，生圖服務已經裝了一份，所以這條流程自己的環境不再裝。"""
    given = os.environ.get("OMNIS_M3D_TORCH_PYTHON")
    env = Path(__file__).resolve().parents[1] / "LOCALLLM" / "imagegen" / ".venv"
    for p in [Path(given)] if given else [env / "Scripts" / "python.exe", env / "bin" / "python"]:
        if p.is_file():
            return str(p)
    return None


def tool(name: str, h: Path | None = None) -> str | None:
    """某個工具的執行檔（或模型檔）路徑。沒裝、或檔案已經不在了，回 None。"""
    rec = installed(h).get(name)
    return rec["路徑"] if rec and Path(rec["路徑"]).exists() else None


def few(h: Path | None = None) -> list[str] | None:
    """用這個資料夾的 few.py 補角度要怎麼叫。它要的模型（補角度、去背）和有 PyTorch 的 Python 都在才行，少一樣回 None。"""
    python = torch_python()
    return [python, str(Path(__file__).resolve().parent / "few.py")] if python and tool("few", h) and tool("matte", h) else None
