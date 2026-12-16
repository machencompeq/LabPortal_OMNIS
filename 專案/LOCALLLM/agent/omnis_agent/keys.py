"""成員、金鑰與登入狀態。

金鑰長相：omnis_<成員代號>_<應用>_<用途>_<32 位亂碼>
例如      omnis_machen_all_login_x7Kp…      登入時自動發的通用金鑰
          omnis_machen_llm_opencode-nb_…   只能用在地端 LLM，給筆電的 OpenCode

前四段看得出是誰、哪個應用、做什麼用；真正的祕密只有最後一段，資料庫只存雜湊。
權限一律查資料庫，不從名稱判斷，所以改名字騙不到權限。
"""
import hashlib
import re
import secrets
import sqlite3
import string
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .config import LEVELS, level_min

APPS = {"all": "所有應用", "llm": "地端 LLM", "vox": "VoxLink（聲鏈）", "note": "NoteDistill", "course": "歷年課程", "ocr": "地端 OCR",
        "eeclass": "EEClass 課程包", "statai": "STATAI", "market": "市場研究報告", "sched": "排程中樞"}
HANDLE = re.compile(r"^[a-z][a-z0-9-]{1,15}$")
PURPOSE = re.compile(r"^[a-z0-9][a-z0-9-]{0,19}$")
ROLES = {"admin": "R4", "member": "R3", "guest": "R0"}
ALPHA = string.ascii_letters + string.digits
REMEMBER_S = 30 * 86400
SESSION_S = 12 * 3600


@dataclass
class Who:
    handle: str
    name: str
    role: str
    level: str
    app: str
    key_id: str

    @property
    def admin(self) -> bool:
        # 發給管理者的低等級金鑰（例如給腳本用的）不能順便拿到管理權
        return self.role == "admin" and self.app == "all" and self.level == ROLES["admin"]


def _hash(text: str) -> str:
    # 亂碼有 190 位元，用不著慢雜湊；每個請求都要驗，快比較重要
    return hashlib.sha256(text.encode()).hexdigest()


class KeyStore:
    def __init__(self, file: Path):
        file.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(file, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS members(handle TEXT PRIMARY KEY, name TEXT, role TEXT, active INTEGER DEFAULT 1, created REAL);
            CREATE TABLE IF NOT EXISTS keys(id TEXT PRIMARY KEY, handle TEXT, app TEXT, purpose TEXT, hash TEXT UNIQUE, tail TEXT,
                level TEXT, created REAL, expires REAL, used REAL, revoked REAL);
            CREATE TABLE IF NOT EXISTS logins(hash TEXT PRIMARY KEY, key_id TEXT, expires REAL);
        """)
        if "remember" not in {r["name"] for r in self.db.execute("PRAGMA table_info(logins)")}:
            self.db.execute("ALTER TABLE logins ADD COLUMN remember INTEGER DEFAULT 0")

    def _q(self, sql: str, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def close(self) -> None:
        self.db.close()

    # ── 成員（白名單）──────────────────────────
    def add_member(self, handle: str, name: str, role: str = "member") -> None:
        if not HANDLE.match(handle):
            raise ValueError("成員代號要 2 到 16 個字，小寫英數與連字號，開頭是英文。")
        if role not in ROLES:
            raise ValueError(f"角色只有 {'、'.join(ROLES)}")
        self._q("INSERT INTO members(handle,name,role,created) VALUES(?,?,?,?) "
                "ON CONFLICT(handle) DO UPDATE SET name=excluded.name, role=excluded.role, active=1", handle, name, role, time.time())

    def disable_member(self, handle: str) -> None:
        """停用後金鑰一起撤銷；之後人回來了，也要重新發，舊的不會復活。"""
        self._q("UPDATE members SET active=0 WHERE handle=?", handle)
        self._q("DELETE FROM logins WHERE key_id IN (SELECT id FROM keys WHERE handle=?)", handle)
        self._q("UPDATE keys SET revoked=? WHERE handle=? AND revoked IS NULL", time.time(), handle)

    def role_of(self, handle: str) -> str | None:
        """現在的角色；不在名單或已停用就是 None。"""
        rows = self._q("SELECT role FROM members WHERE handle=? AND active=1", handle)
        return rows[0]["role"] if rows else None

    # ── 金鑰 ───────────────────────────────────
    def issue(self, handle: str, app: str = "all", purpose: str = "login", level: str = "", days: int = 180) -> str:
        m = self._q("SELECT role FROM members WHERE handle=? AND active=1", handle)
        if not m:
            raise ValueError(f"沒有這個成員或已停用：{handle}")
        if app not in APPS:
            raise ValueError(f"應用代號只有：{'、'.join(APPS)}")
        if not PURPOSE.match(purpose):
            raise ValueError("用途要 1 到 20 個字，小寫英數與連字號，例如 opencode-nb。")
        top = ROLES[m[0]["role"]]
        level = level_min(level, top) if level in LEVELS else top
        key = f"omnis_{handle}_{app}_{purpose}_{''.join(secrets.choice(ALPHA) for _ in range(32))}"
        now = time.time()
        self._q("INSERT INTO keys(id,handle,app,purpose,hash,tail,level,created,expires) VALUES(?,?,?,?,?,?,?,?,?)",
                "k_" + secrets.token_hex(5), handle, app, purpose, _hash(key), key[-4:], level, now, now + days * 86400)
        return key

    def _who(self, column: str, value: str) -> Who | None:
        now = time.time()
        rows = self._q("SELECT k.id,k.handle,k.app,k.level,k.used,m.name,m.role FROM keys k JOIN members m ON m.handle=k.handle "
                       f"WHERE k.{column}=? AND k.revoked IS NULL AND k.expires>? AND m.active=1", value, now)
        if not rows:
            return None
        r = rows[0]
        if now - (r["used"] or 0) > 60:
            self._q("UPDATE keys SET used=? WHERE id=?", now, r["id"])
        return Who(r["handle"], r["name"], r["role"], level_min(r["level"], ROLES[r["role"]]), r["app"], r["id"])

    def check(self, key: str, app: str = "llm") -> Who | None:
        who = self._who("hash", _hash(key)) if key.startswith("omnis_") else None
        return who if who and who.app in ("all", app) else None

    def list_keys(self, handle: str | None = None) -> list[dict]:
        rows = self._q("SELECT * FROM keys WHERE (? IS NULL OR handle=?) ORDER BY created DESC", handle, handle)
        return [{"id": r["id"], "handle": r["handle"], "app": r["app"], "app_name": APPS.get(r["app"], r["app"]), "purpose": r["purpose"],
                 "label": f"omnis_{r['handle']}_{r['app']}_{r['purpose']}_••••{r['tail']}", "level": r["level"], "created": r["created"],
                 "expires": r["expires"], "used": r["used"], "revoked": bool(r["revoked"])} for r in rows]

    def revoke(self, key_id: str, handle: str | None = None) -> bool:
        with self.lock:
            n = self.db.execute("UPDATE keys SET revoked=? WHERE id=? AND revoked IS NULL AND (? IS NULL OR handle=?)",
                                (time.time(), key_id, handle, handle)).rowcount
        if n:
            self._q("DELETE FROM logins WHERE key_id=?", key_id)
        return n > 0

    # ── 瀏覽器登入：cookie 裡放另一串亂碼，不放金鑰本身 ──
    def login(self, who: Who, remember: bool) -> tuple[str, int | None]:
        token, now = secrets.token_urlsafe(32), time.time()
        self._q("DELETE FROM logins WHERE expires<?", now)
        self._q("INSERT INTO logins(hash,key_id,expires,remember) VALUES(?,?,?,?)", _hash(token), who.key_id,
                now + (REMEMBER_S if remember else SESSION_S), int(remember))
        return token, (REMEMBER_S if remember else None)

    def from_cookie(self, token: str) -> Who | None:
        rows = self._q("SELECT key_id FROM logins WHERE hash=? AND expires>?", _hash(token), time.time())
        return self._who("id", rows[0]["key_id"]) if rows else None

    def renew(self, token: str) -> int | None:
        """有在用就往後延，不必一直重新登入。回傳 cookie 要設的秒數；還不用延就回 None。

        一天最多延一次。人被停用或金鑰被撤銷時 from_cookie 就不會過，延不到。
        """
        now = time.time()
        rows = self._q("SELECT expires,remember FROM logins WHERE hash=? AND expires>?", _hash(token), now)
        if not rows:
            return None
        span = REMEMBER_S if rows[0]["remember"] else SESSION_S
        if rows[0]["expires"] - now > span - min(86400, span / 2):
            return None
        self._q("UPDATE logins SET expires=? WHERE hash=?", now + span, _hash(token))
        return span if rows[0]["remember"] else None

    def logout(self, token: str) -> None:
        self._q("DELETE FROM logins WHERE hash=?", _hash(token))
