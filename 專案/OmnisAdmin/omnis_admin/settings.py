"""OMNIS 後台設定：全部從環境變數讀，測試時直接建 Settings(...)。

密碼雜湊與上游金鑰（*_TOKEN）只放 VM 的 .env（mode 600），不得進 git、log 或前端。
前端只會看到「已設定／未設定」。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _flag(name: str, default: str) -> bool:
    return _env(name, default) in ("1", "true", "yes", "on")


def _prefix(raw: str) -> str:
    """路徑前綴正規化：'/admin/' → '/admin'；空字串代表掛在根目錄。"""
    raw = "/" + raw.strip("/") if raw.strip("/") else ""
    return raw


@dataclass
class Settings:
    # 單一管理者（之後換成逐人 RBAC；見 security.current_admin 的接縫）
    admin_user: str = field(default_factory=lambda: _env("OMNIS_ADMIN_USER", "admin"))
    password_hash: str = field(default_factory=lambda: _env("OMNIS_ADMIN_PASSWORD_HASH"))
    data_dir: Path = field(default_factory=lambda: Path(_env("OMNIS_ADMIN_DATA_DIR", "/data")))
    prefix: str = field(default_factory=lambda: _env("OMNIS_ADMIN_PREFIX", "/admin"))
    secure_cookie: bool = field(default_factory=lambda: _flag("OMNIS_ADMIN_SECURE_COOKIE", "1"))
    # 1 = 從 NPM 加的 X-Forwarded-For 取用戶端 IP（只有在 NPM 後面才開）
    trust_proxy: bool = field(default_factory=lambda: _flag("OMNIS_ADMIN_TRUST_PROXY", "0"))
    session_idle_s: int = field(default_factory=lambda: int(_env("OMNIS_ADMIN_SESSION_IDLE_S", str(8 * 3600))))
    session_max_s: int = field(default_factory=lambda: int(_env("OMNIS_ADMIN_SESSION_MAX_S", str(24 * 3600))))
    login_max_fail: int = 5
    login_window_s: int = 15 * 60
    # 唯讀資料源
    services_file: str = field(default_factory=lambda: _env("OMNIS_ADMIN_SERVICES", "/config/services.json"))
    notes_file: str = field(default_factory=lambda: _env("OMNIS_ADMIN_NOTES"))
    apps_js: str = field(default_factory=lambda: _env("OMNIS_APPS_JS"))      # 選填：掛載最新 portal/apps.js
    voxlink_url: str = field(default_factory=lambda: _env("OMNIS_VOXLINK_URL"))
    voxlink_token: str = field(default_factory=lambda: _env("OMNIS_VOXLINK_TOKEN"))
    gate_url: str = field(default_factory=lambda: _env("OMNIS_GATE_URL"))
    imagegen_url: str = field(default_factory=lambda: _env("OMNIS_IMAGEGEN_URL"))  # 空白 = 經仲裁器
    probe_timeout_s: float = field(default_factory=lambda: float(_env("OMNIS_ADMIN_PROBE_TIMEOUT_S", "3")))
    cache_ttl_s: float = field(default_factory=lambda: float(_env("OMNIS_ADMIN_CACHE_TTL_S", "15")))

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.prefix = _prefix(self.prefix)
        for name in ("voxlink_url", "gate_url", "imagegen_url"):
            setattr(self, name, getattr(self, name).rstrip("/"))
        self.imagegen_via_gate = not self.imagegen_url
        if not self.imagegen_url:
            self.imagegen_url = self.gate_url   # 仲裁器把 /v1/images/ 轉給生圖服務

    @property
    def cookie_path(self) -> str:
        return self.prefix or "/"
