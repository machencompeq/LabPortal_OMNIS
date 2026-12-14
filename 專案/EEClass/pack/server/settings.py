"""eeclass-pack 設定：全部從環境變數讀。

密碼規則：本服務任何一處都不得把 EEClass 密碼寫進檔案、log 或資料庫。
settings.py 本身也不保存密碼；它只放邀請碼與服務設定。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(_env("PACK_DATA_DIR", "data")))
    # crawler_dir：115_1_curriculum 的 crawler/ 原始碼所在（部署時複製進來，不含 .env、cookie.txt、手動提醒.json）
    crawler_dir: Path = field(default_factory=lambda: Path(_env("PACK_CRAWLER_DIR", "crawler")))
    admin_token: str = field(default_factory=lambda: _env("PACK_ADMIN_TOKEN"))
    # 邀請碼：逗號分隔多組，每組可各自命名（給誰用、何時發的），存法見 invites.py
    invites_file: Path = field(default_factory=lambda: Path(_env("PACK_INVITES_FILE", "invites.json")))
    retain_hours: int = field(default_factory=lambda: int(_env("PACK_RETAIN_HOURS", "24")))
    max_upload_mb: int = field(default_factory=lambda: int(_env("PACK_MAX_ZIP_MB", "1024")))
    job_timeout_s: int = field(default_factory=lambda: int(_env("PACK_JOB_TIMEOUT_S", "2400")))  # 40 分鐘

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.crawler_dir = Path(self.crawler_dir)
        self.invites_file = Path(self.invites_file)

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def audit_log(self) -> Path:
        return self.data_dir / "audit.log"
