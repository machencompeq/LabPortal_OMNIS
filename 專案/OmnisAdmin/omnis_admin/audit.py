"""稽核紀錄：資料目錄裡的 append-only JSONL（一行一筆）。

欄位固定：ts, request_id, ip, actor, action, target, result。
絕不寫入密碼、token、cookie、請求內容或查詢字串；target 只放路徑。
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

FIELDS = ("ts", "request_id", "ip", "actor", "action", "target", "result")


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, *, request_id: str, ip: str, actor: str, action: str, target: str, result: str) -> None:
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "request_id": request_id, "ip": ip,
               "actor": actor or "-", "action": action, "target": target[:200], "result": str(result)[:60]}
        line = (json.dumps(row, ensure_ascii=False) + "\n").encode()
        with self._lock:
            # O_APPEND：只會往後加，不覆寫舊紀錄
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)

    def tail(self, limit: int = 100) -> list[dict]:
        """最新的 limit 筆（新到舊）。只讀檔尾 512 KiB。"""
        if not self.path.exists():
            return []
        with open(self.path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 512 * 1024))
            lines = f.read().decode("utf-8", "replace").splitlines()
        if size > 512 * 1024:
            lines = lines[1:]          # 第一行可能被切半
        out = []
        for line in reversed(lines):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            out.append({k: row.get(k, "") for k in FIELDS})
            if len(out) >= limit:
                break
        return out
