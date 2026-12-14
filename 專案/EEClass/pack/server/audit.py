"""稽核紀錄：JSONL，一行一筆事件。絕對不含密碼或 cookie。

事件種類（kind）：
  login_ok / login_failed  帳號、IP、邀請碼、時間
  crawl_done / crawl_failed  課程數、檔案數、耗時
  zip_ready  zip 檔名、大小
  download   下載時間
  purge      刪除時間（到期自動清除）
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

_lock = threading.Lock()

_FORBIDDEN_KEYS = {"password", "pwd", "pass", "cookie"}


def _scrub(fields: dict) -> dict:
    """保險絲：就算呼叫端不小心塞了密碼欄位也擋下來，不讓它寫進 log。"""
    return {k: v for k, v in fields.items() if k.lower() not in _FORBIDDEN_KEYS}


def write(path: Path, job_id: str, kind: str, **fields) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "job_id": job_id, "kind": kind, **_scrub(fields)}
    line = json.dumps(record, ensure_ascii=False)
    with _lock:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
