"""任務、工作階段、事件與開關，存 SQLite。任務欄位照規劃文件 8.2。"""
import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path

ACTIVE = ("queued", "running", "waiting_approval")


class Store:
    def __init__(self, file: Path):
        file.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(file, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, owner TEXT, project TEXT, agent TEXT, title TEXT, updated REAL);
            CREATE TABLE IF NOT EXISTS tasks(task_id TEXT PRIMARY KEY, session TEXT, owner TEXT, project TEXT, agent TEXT, status TEXT,
                level_used TEXT, model TEXT, think INTEGER DEFAULT 0, why TEXT DEFAULT '', input TEXT, answer TEXT DEFAULT '',
                eta_text TEXT DEFAULT '', tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0, denied INTEGER DEFAULT 0,
                pending TEXT, error_hint TEXT DEFAULT '', created_at REAL, started_at REAL, finished_at REAL);
            CREATE TABLE IF NOT EXISTS events(n INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, at REAL, type TEXT, data TEXT);
            CREATE INDEX IF NOT EXISTS ev ON events(task_id, n);
            CREATE TABLE IF NOT EXISTS toggles(kind TEXT, name TEXT, enabled INTEGER, by TEXT, at REAL, PRIMARY KEY(kind, name));
            CREATE TABLE IF NOT EXISTS pins(owner TEXT, project TEXT, PRIMARY KEY(owner, project));
        """)
        have = {r["name"] for r in self.db.execute("PRAGMA table_info(tasks)")}
        for name, kind in (("web", "INTEGER DEFAULT 0"), ("mode", "TEXT DEFAULT ''"), ("effort", "INTEGER DEFAULT -1")):
            if name not in have:
                self.db.execute(f"ALTER TABLE tasks ADD COLUMN {name} {kind}")

    def q(self, sql: str, *args) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def close(self) -> None:
        self.db.close()

    def new_session(self, owner: str, project: str, agent: str, title: str) -> str:
        sid = "s_" + secrets.token_hex(8)
        self.q("INSERT INTO sessions VALUES(?,?,?,?,?,?)", sid, owner, project, agent, title[:40], time.time())
        return sid

    def session(self, sid: str) -> dict | None:
        r = self.q("SELECT * FROM sessions WHERE id=?", sid)
        return dict(r[0]) if r else None

    def drop_session(self, sid: str) -> None:
        self.q("DELETE FROM events WHERE task_id IN (SELECT task_id FROM tasks WHERE session=?)", sid)
        # 留下用量，內容清掉；不然刪對話就能把用量歸零
        self.q("UPDATE tasks SET session='', input='', answer='', pending=NULL, error_hint='', why='' WHERE session=?", sid)
        self.q("DELETE FROM sessions WHERE id=?", sid)

    def usage(self, owner: str | None, days: int) -> list[dict]:
        since = time.time() - days * 86400
        return [dict(r) for r in self.q(
            "SELECT owner, COUNT(*) tasks, SUM(tokens_in) tokens_in, SUM(tokens_out) tokens_out, SUM(web) web, SUM(denied) denied, "
            "SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) failed, MAX(created_at) last FROM tasks "
            "WHERE created_at>? AND (? IS NULL OR owner=?) GROUP BY owner ORDER BY SUM(tokens_in)+SUM(tokens_out) DESC", since, owner, owner)]

    def new_task(self, **f) -> str:
        tid = time.strftime("AG-%Y-%m-%d-") + secrets.token_hex(4)
        f |= {"task_id": tid, "status": "queued", "created_at": time.time()}
        self.q(f"INSERT INTO tasks({','.join(f)}) VALUES({','.join('?' * len(f))})", *f.values())
        self.q("UPDATE sessions SET updated=? WHERE id=?", time.time(), f["session"])
        return tid

    def update(self, tid: str, **f) -> None:
        self.q(f"UPDATE tasks SET {','.join(k + '=?' for k in f)} WHERE task_id=?", *f.values(), tid)

    @staticmethod
    def _row(r) -> dict:
        d = dict(r)
        d["pending"] = json.loads(d["pending"]) if d["pending"] else None
        d["tokens"] = {"in": d.pop("tokens_in"), "out": d.pop("tokens_out")}
        d["think"], d["web"] = bool(d["think"]), bool(d["web"])
        return d

    def task(self, tid: str) -> dict | None:
        r = self.q("SELECT * FROM tasks WHERE task_id=?", tid)
        return self._row(r[0]) if r else None

    def tasks(self, owner: str | None, status: str = "", session: str = "", limit: int = 50) -> list[dict]:
        rows = self.q("SELECT * FROM tasks WHERE (? IS NULL OR owner=?) AND (?='' OR status=?) AND (?='' OR session=?) AND session<>'' "
                      "ORDER BY created_at DESC LIMIT ?", owner, owner, status, status, session, session, limit)
        return [self._row(r) for r in rows]

    def add_tokens(self, tid: str, used: int, made: int) -> None:
        self.q("UPDATE tasks SET tokens_in=tokens_in+?, tokens_out=tokens_out+? WHERE task_id=?", used, made, tid)

    def event(self, tid: str, kind: str, data: dict) -> None:
        self.q("INSERT INTO events(task_id,at,type,data) VALUES(?,?,?,?)", tid, time.time(), kind, json.dumps(data, ensure_ascii=False))

    def events(self, tid: str) -> list[dict]:
        # data 放前面：事件內容裡的同名欄位不能蓋掉事件種類
        return [{**json.loads(r["data"]), "event": r["type"], "at": r["at"]}
                for r in self.q("SELECT * FROM events WHERE task_id=? ORDER BY n", tid)]

    def toggles(self) -> dict[tuple[str, str], bool]:
        return {(r["kind"], r["name"]): bool(r["enabled"]) for r in self.q("SELECT * FROM toggles")}

    def set_toggle(self, kind: str, name: str, on: bool, by: str) -> None:
        self.q("INSERT INTO toggles VALUES(?,?,?,?,?) ON CONFLICT(kind,name) DO UPDATE SET "
               "enabled=excluded.enabled, by=excluded.by, at=excluded.at", kind, name, int(on), by, time.time())
