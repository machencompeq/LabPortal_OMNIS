"""登入、伺服器端 session、CSRF 與登入次數限制。

- 密碼只存 scrypt 雜湊（格式 scrypt$n$r$p$salt_b64$hash_b64），比對用 hmac.compare_digest。
- session ID 是 32 bytes 亂數，只放在 httponly cookie；資料庫只存它的 SHA-256，資料庫外洩也拿不到可用的 cookie。
- 每個 session 有自己的 CSRF token，所有非 GET 請求都要帶 X-CSRF-Token。
- 時間一律經 clock()，測試可以快轉。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# scrypt 參數：n=2^15、r=8、p=1，約 32 MiB 記憶體、單次約 0.1 秒
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1
_DUMMY_HASH = ""   # 沒設定密碼時也跑一次 scrypt，避免從回應時間猜出設定狀態


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def hash_password(password: str, *, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * r * n, dklen=32)
    return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    """格式錯或未設定都回 False（仍跑一次 scrypt，時間差不多）。"""
    global _DUMMY_HASH
    try:
        algo, n_s, r_s, p_s, salt_b64, hash_b64 = stored.split("$")
        n, r, p = int(n_s), int(r_s), int(p_s)
        if algo != "scrypt" or not (2 ** 10 <= n <= 2 ** 20 and 1 <= r <= 32 and 1 <= p <= 16):
            raise ValueError
        salt, expected = base64.b64decode(salt_b64, validate=True), base64.b64decode(hash_b64, validate=True)
        if not salt or not expected:
            raise ValueError
    except ValueError:
        if not _DUMMY_HASH:
            _DUMMY_HASH = hash_password(secrets.token_hex(8))
        verify_password(secrets.token_hex(8), _DUMMY_HASH)
        return False
    got = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * r * n, dklen=len(expected))
    return hmac.compare_digest(got, expected)


def same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())


@dataclass(frozen=True)
class Identity:
    """登入身份。之後接校內 SSO／RBAC 時，在這裡加上 roles 與專案範圍。"""
    actor: str
    role: str
    session_key: str      # session ID 的 SHA-256（不是 cookie 本身）
    csrf: str
    created_at: float
    last_seen: float
    idle_expires_at: float
    expires_at: float


class SessionStore:
    """SQLite 存的伺服器端 session：閒置 idle_s 或建立超過 max_s 就失效。"""

    def __init__(self, path: Path, idle_s: int, max_s: int, clock: Callable[[], float] = time.time):
        self.path, self.idle_s, self.max_s, self.clock = Path(path), idle_s, max_s, clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS sessions (key TEXT PRIMARY KEY, actor TEXT NOT NULL, "
                       "role TEXT NOT NULL, csrf TEXT NOT NULL, created REAL NOT NULL, last_seen REAL NOT NULL)")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            yield db
        finally:
            db.close()

    @staticmethod
    def key(sid: str) -> str:
        return hashlib.sha256(sid.encode()).hexdigest()

    def _identity(self, key: str, actor: str, role: str, csrf: str, created: float, last_seen: float) -> Identity:
        return Identity(actor, role, key, csrf, created, last_seen,
                        last_seen + self.idle_s, created + self.max_s)

    def create(self, actor: str, role: str = "admin") -> tuple[str, Identity]:
        sid, csrf, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), self.clock()
        with self._lock, self._db() as db:
            db.execute("DELETE FROM sessions WHERE last_seen < ? OR created < ?", (now - self.idle_s, now - self.max_s))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?)", (self.key(sid), actor, role, csrf, now, now))
        return sid, self._identity(self.key(sid), actor, role, csrf, now, now)

    def get(self, sid: str) -> Identity | None:
        if not sid or len(sid) > 128:
            return None
        key, now = self.key(sid), self.clock()
        with self._lock, self._db() as db:
            row = db.execute("SELECT actor, role, csrf, created, last_seen FROM sessions WHERE key = ?",
                             (key,)).fetchone()
            if not row:
                return None
            actor, role, csrf, created, last_seen = row
            if now - last_seen > self.idle_s or now - created > self.max_s:
                db.execute("DELETE FROM sessions WHERE key = ?", (key,))
                return None
            if now - last_seen > 30:   # 滑動閒置期限；30 秒內不重寫，少寫磁碟
                db.execute("UPDATE sessions SET last_seen = ? WHERE key = ?", (now, key))
                last_seen = now
        return self._identity(key, actor, role, csrf, created, last_seen)

    def delete(self, key: str) -> None:
        with self._lock, self._db() as db:
            db.execute("DELETE FROM sessions WHERE key = ?", (key,))


class LoginLimiter:
    """同一 IP 在 window_s 內失敗 max_fail 次就鎖到最舊那次失敗過期為止（記憶體；單一程序）。"""

    def __init__(self, max_fail: int, window_s: int, clock: Callable[[], float] = time.time):
        self.max_fail, self.window_s, self.clock = max_fail, window_s, clock
        self._fails: dict[str, deque] = {}
        self._lock = threading.Lock()

    def _trim(self, ip: str) -> deque:
        q = self._fails.setdefault(ip, deque())
        cutoff = self.clock() - self.window_s
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def retry_after(self, ip: str) -> int:
        """0 = 可以試；否則回還要等幾秒。"""
        with self._lock:
            q = self._trim(ip)
            if len(q) < self.max_fail:
                return 0
            return max(1, int(q[0] + self.window_s - self.clock()) + 1)

    def fail(self, ip: str) -> None:
        with self._lock:
            self._trim(ip).append(self.clock())
            if len(self._fails) > 10000:      # 防止被灌爆記憶體：丟掉已過期的
                for k in [k for k, v in self._fails.items() if not v]:
                    self._fails.pop(k, None)

    def reset(self, ip: str) -> None:
        with self._lock:
            self._fails.pop(ip, None)


def client_ip(headers, peer: str | None, trust_proxy: bool) -> str:
    """trust_proxy 時取 X-Forwarded-For 最右邊一個（NPM 自己附加的；左邊的可被用戶端偽造）。"""
    if trust_proxy:
        xff = headers.get("x-forwarded-for", "")
        last = xff.split(",")[-1].strip() if xff else ""
        if last:
            return last[:64]
    return (peer or "unknown")[:64]
