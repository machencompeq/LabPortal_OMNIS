"""邀請碼：負責人指定誰能用這個工具，不對全校開放。

invites.json 格式：
{
  "codes": {
    "<邀請碼>": {"label": "給誰、何時發的", "created": "2026-12-14", "uses": 0, "max_uses": null, "disabled": false}
  }
}

max_uses 為 null 表示不限次數；每次成功打包會讓 uses +1（在 audit 寫入時一併更新）。
這個檔案只存邀請碼本身與備註，不存任何 EEClass 帳密。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

_lock = threading.Lock()


def _load(path: Path) -> dict:
    if not path.is_file():
        return {"codes": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"codes": {}}


def check(path: Path, code: str) -> tuple[bool, str]:
    """邀請碼有效回傳 (True, '')；否則 (False, 原因)。"""
    code = (code or "").strip()
    if not code:
        return False, "請輸入邀請碼"
    data = _load(path)
    entry = data.get("codes", {}).get(code)
    if entry is None:
        return False, "邀請碼不存在"
    if entry.get("disabled"):
        return False, "邀請碼已停用"
    max_uses = entry.get("max_uses")
    if max_uses is not None and entry.get("uses", 0) >= max_uses:
        return False, "邀請碼已達使用次數上限"
    return True, ""


def mark_used(path: Path, code: str) -> None:
    with _lock:
        data = _load(path)
        entry = data.get("codes", {}).get(code)
        if entry is not None:
            entry["uses"] = entry.get("uses", 0) + 1
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
