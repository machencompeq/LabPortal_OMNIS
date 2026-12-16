"""VoxLink 設定：全部從環境變數讀，測試時直接建 Settings(...)。

金鑰（*_TOKEN）只放 VM 的 .env（mode 600），不得進 git、log 或前端。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(_env("VOXLINK_DATA_DIR", "data")))
    db_url: str = field(default_factory=lambda: _env("VOXLINK_DB_URL"))
    admin_token: str = field(default_factory=lambda: _env("VOXLINK_ADMIN_TOKEN"))
    worker_token: str = field(default_factory=lambda: _env("VOXLINK_WORKER_TOKEN"))
    notedistill_token: str = field(default_factory=lambda: _env("VOXLINK_NOTEDISTILL_TOKEN"))
    timezone: str = field(default_factory=lambda: _env("VOXLINK_TZ", "Asia/Taipei"))
    max_upload_mb: int = field(default_factory=lambda: int(_env("VOXLINK_MAX_UPLOAD_MB", "1024")))
    library_max_mb: int = field(default_factory=lambda: int(_env("VOXLINK_LIBRARY_MAX_MB", "500")))   # 學習資料庫單檔上限
    match_buffer_min: int = field(default_factory=lambda: int(_env("VOXLINK_MATCH_BUFFER_MIN", "10")))
    lease_min: int = field(default_factory=lambda: int(_env("VOXLINK_LEASE_MIN", "180")))
    max_attempts: int = field(default_factory=lambda: int(_env("VOXLINK_MAX_ATTEMPTS", "3")))
    eeclass_file: str = field(default_factory=lambda: _env("VOXLINK_EECLASS_FILE"))   # eeclass 爬蟲的 app_data.json
    eeclass_check_min: int = field(default_factory=lambda: int(_env("VOXLINK_EECLASS_CHECK_MIN", "10")))
    live_idle_min: int = field(default_factory=lambda: int(_env("VOXLINK_LIVE_IDLE_MIN", "10")))
    secure_cookie: bool = field(default_factory=lambda: _env("VOXLINK_SECURE_COOKIE", "1") == "1")
    # 1 = 網頁不用登入金鑰（負責人 2026-12-14 決定）。只靠 NPM 的校內 IP 限制擋人；worker 與 NoteDistill 金鑰照舊
    open_access: bool = field(default_factory=lambda: _env("VOXLINK_OPEN_ACCESS", "0") == "1")

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        if not self.db_url:
            self.db_url = f"sqlite:///{(self.data_dir / 'voxlink.db').as_posix()}"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    @property
    def live_dir(self) -> Path:
        return self.data_dir / "live"

    @property
    def library_dir(self) -> Path:
        return self.data_dir / "library"
