"""工具裝在哪裡。

host/install.py 把 Blender、訓練工具這些裝在 repo 外面，並記在 installed.json。
run.py 沒被告知路徑時從這裡找，所以裝好之後一行指令就能跑，不用每次抄五個路徑。
"""
from __future__ import annotations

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


def tool(name: str, h: Path | None = None) -> str | None:
    """某個工具的執行檔（或模型檔）路徑。沒裝、或檔案已經不在了，回 None。"""
    rec = installed(h).get(name)
    return rec["路徑"] if rec and Path(rec["路徑"]).exists() else None
