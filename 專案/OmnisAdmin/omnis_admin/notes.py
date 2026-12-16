"""主機與營運筆記：把掛載進來的 Markdown 轉成 HTML。

- markdown-it 關掉原始 HTML（html=False），文件裡的 <script> 等標籤會被跳脫成文字。
- 連結只允許 http/https/mailto/站內錨點；javascript:、data: 等由 markdown-it 的 validateLink 擋掉，
  再加上 CSP 不允許內嵌腳本，雙重保險。
- 不回傳檔案路徑，只回內容、更新時間與狀態。
"""
from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

from markdown_it import MarkdownIt

MAX_BYTES = 1_000_000
_ALLOWED = ("http://", "https://", "mailto:", "#")


def _renderer() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False}).enable("table")
    md.enable("strikethrough")
    default_validate = md.validateLink

    def validate(url: str) -> bool:
        return default_validate(url) and url.strip().lower().startswith(_ALLOWED)

    md.validateLink = validate
    return md


class Notes:
    def __init__(self, path: str):
        self.path = Path(path) if path else None
        self._md = _renderer()
        self._mtime: float | None = None
        self._html = ""
        self._lock = threading.Lock()

    def render(self) -> dict:
        if not self.path:
            return {"configured": False, "status": "not_configured", "html": "", "updated_at": None}
        with self._lock:
            try:
                st = self.path.stat()
                if st.st_size > MAX_BYTES:
                    return {"configured": True, "status": "too_large", "html": "", "updated_at": None}
                if st.st_mtime != self._mtime:
                    self._html = self._md.render(self.path.read_text(encoding="utf-8"))
                    self._mtime = st.st_mtime
            except (OSError, UnicodeDecodeError):
                return {"configured": True, "status": "unreadable", "html": "", "updated_at": None}
            updated = datetime.fromtimestamp(self._mtime).astimezone().isoformat(timespec="seconds")
            return {"configured": True, "status": "ok", "html": self._html, "updated_at": updated}
