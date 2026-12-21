"""打包工作：登入、爬取、壓縮、到期清除。全部跑在背景執行緒，同時只跑一個（全域佇列）。

密碼只活在這個模組呼叫堆疊的區域變數裡：從 API 收到、傳給 login_requests()、立刻丟棄。
不寫進任何屬性、不進任何 dict 會被序列化或記錄的欄位。
"""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import audit

STATUS_QUEUED = "queued"
STATUS_LOGIN = "logging_in"
STATUS_CRAWLING = "crawling"
STATUS_PACKING = "packing"
STATUS_DONE = "done"
STATUS_FAILED = "failed"

# 爬蟲用的資料夾名稱沿用 115_1_curriculum（VoxLink/eeclass App 不讀這裡，彼此獨立）
_EXCLUDE_FROM_ZIP = {"_系統資料"}
_APP_DATA = Path("_系統資料") / "app_data.json"   # 爬蟲的原始快取，裡面有每門課的學期
UNKNOWN_TERM = "學期不明"


def _safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", s).strip()


def term_label(raw: str) -> str:
    """EEClass 的 1151 → 115-1；看不懂就回空字串。"""
    m = re.fullmatch(r"(\d{3})([12])", str(raw or "").strip())
    return f"{m[1]}-{m[2]}" if m else ""


def course_terms(out_dir: Path) -> dict[str, str]:
    """課程資料夾名稱 → 學期。讀爬蟲的 app_data.json；讀不到就回空 dict，zip 會全部放「學期不明」。"""
    try:
        data = json.loads((out_dir / _APP_DATA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, str] = {}
    for c in (data.get("courses", []) if isinstance(data, dict) else []):
        if not isinstance(c, dict):
            continue
        term = term_label((c.get("info") or {}).get("學期", ""))
        if not term:
            continue
        for key in (c.get("name"), c.get("full")):
            if key:
                out[str(key)] = term
                out[_safe_name(str(key))] = term
    return out


@dataclass
class Job:
    id: str
    account_hint: str  # 帳號前兩碼＋遮罩，給使用者和管理者在畫面上辨識，不是完整帳號
    status: str = STATUS_QUEUED
    error: str = ""
    zip_path: Path | None = None
    zip_size: int = 0
    created_at: float = field(default_factory=time.time)
    expires_at: float = 0.0
    course_count: int = 0
    file_count: int = 0


class JobManager:
    def __init__(self, cfg):
        self.cfg = cfg
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        # 編號只記在記憶體，重開後沒人下載得到，上一輪留下的資料與登入狀態直接清掉
        for old in cfg.jobs_dir.iterdir() if cfg.jobs_dir.is_dir() else []:
            shutil.rmtree(old, ignore_errors=True)
        self._queue: "queue.Queue[tuple[str, str, str]]" = queue.Queue()
        self._worker = threading.Thread(target=self._run_forever, daemon=True)
        self._worker.start()
        self._purge_thread = threading.Thread(target=self._purge_forever, daemon=True)
        self._purge_thread.start()

    # ── 對外 ─────────────────────────────────────────────────────
    def submit(self, account: str, password: str, remote_ip: str) -> Job:
        job_id = secrets.token_hex(8)
        hint = (account[:2] + "***") if len(account) > 2 else "***"
        job = Job(id=job_id, account_hint=hint)
        with self._lock:
            self._jobs[job_id] = job
        # account/password 只進佇列，跑到才用；跑完這個 tuple 就被丟棄，不保留在任何地方
        self._queue.put((job_id, account, password))
        audit.write(self.cfg.audit_log, job_id, "queued", account=account, ip=remote_ip)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def queue_position(self, job_id: str) -> int:
        """1 = 現在正在跑；0 = 找不到。"""
        with self._lock:
            ids = [j.id for j in self._jobs.values() if j.status in (STATUS_QUEUED, STATUS_LOGIN, STATUS_CRAWLING, STATUS_PACKING)]
        return (ids.index(job_id) + 1) if job_id in ids else 0

    # ── 背景執行 ──────────────────────────────────────────────────
    def _run_forever(self) -> None:
        while True:
            job_id, account, password = self._queue.get()
            try:
                self._run_job(job_id, account, password)
            finally:
                # account/password 的區域變數到此作用域結束，不再被任何東西持有
                del account, password

    def _set(self, job_id: str, **kw) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for k, v in kw.items():
                setattr(job, k, v)

    def _run_job(self, job_id: str, account: str, password: str) -> None:
        job_dir = self.cfg.jobs_dir / job_id
        out_dir = job_dir / "out"
        crawler_copy = job_dir / "crawler"
        t0 = time.time()
        try:
            self._set(job_id, status=STATUS_LOGIN)
            cookie = self._login(crawler_copy, account, password)
            if not cookie:
                self._set(job_id, status=STATUS_FAILED, error="帳號或密碼錯誤，或 EEClass 要求額外驗證")
                audit.write(self.cfg.audit_log, job_id, "login_failed", account=account)
                return
            audit.write(self.cfg.audit_log, job_id, "login_ok", account=account)

            self._set(job_id, status=STATUS_CRAWLING)
            ok, course_count, file_count = self._crawl(crawler_copy, out_dir, cookie)
            if not ok:
                self._set(job_id, status=STATUS_FAILED, error="爬取失敗，請稍後再試一次")
                audit.write(self.cfg.audit_log, job_id, "crawl_failed", account=account)
                return
            audit.write(self.cfg.audit_log, job_id, "crawl_done", account=account,
                        course_count=course_count, file_count=file_count, seconds=round(time.time() - t0))

            self._set(job_id, status=STATUS_PACKING)
            zip_path, zip_size = self._zip(job_dir, out_dir)
            expires = time.time() + self.cfg.retain_hours * 3600
            self._set(job_id, status=STATUS_DONE, zip_path=zip_path, zip_size=zip_size,
                      course_count=course_count, file_count=file_count, expires_at=expires)
            audit.write(self.cfg.audit_log, job_id, "zip_ready", account=account,
                        zip_bytes=zip_size, expires_at=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(expires)))
        except Exception as exc:  # 任何未預期錯誤都不能讓密碼留在例外訊息以外的地方外流；exc 本身不含密碼
            self._set(job_id, status=STATUS_FAILED, error="系統發生錯誤，請稍後再試一次")
            audit.write(self.cfg.audit_log, job_id, "crawl_failed", account=account, error=type(exc).__name__)
        finally:
            # 登入 cookie 等同登入狀態：成功就刪掉爬蟲副本（裡面有 cookie.txt），只留 zip；失敗就整個資料夾刪掉
            job = self.get(job_id)
            if job and job.status == STATUS_DONE:
                shutil.rmtree(crawler_copy, ignore_errors=True)
                shutil.rmtree(out_dir, ignore_errors=True)
            else:
                shutil.rmtree(job_dir, ignore_errors=True)
                self._set(job_id, expires_at=time.time() + 3600)   # 失敗原因再留一小時給使用者看

    def _login(self, crawler_copy: Path, account: str, password: str) -> str | None:
        self._prepare_crawler_copy(crawler_copy)
        sys.path.insert(0, str(crawler_copy))
        try:
            import importlib
            login = importlib.import_module("login")
            importlib.reload(login)  # 每個 job 用各自路徑下的模組，避免跨 job 的 HERE/COOKIE_PATH 互相污染
            cookie = login.login_requests(account, password)
            if not cookie:
                # 表單直送不一定過（EEClass 登入頁有 JS）：改用背景瀏覽器自動填，跟爬蟲本身同一套
                try:
                    cookie = login.login_browser(account, password, headless=True)
                except Exception:
                    cookie = None
            if cookie:
                login.save_cookie(cookie)  # 寫進這個 job 專屬的 crawler_copy/cookie.txt，爬完就刪
            return cookie
        finally:
            sys.path.remove(str(crawler_copy))
            sys.modules.pop("login", None)

    def _prepare_crawler_copy(self, dst: Path) -> None:
        dst.mkdir(parents=True, exist_ok=True)
        for item in self.cfg.crawler_dir.iterdir():
            if item.name in (".env", "cookie.txt", "手動提醒.json"):
                continue
            target = dst / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target)
        # 每個使用者一份全新、空白的手動提醒：不能帶到負責人或其他使用者的提醒
        (dst / "手動提醒.json").write_text('{"exams": [], "school": [], "skip": []}', encoding="utf-8")

    def _crawl(self, crawler_copy: Path, out_dir: Path, cookie: str) -> tuple[bool, int, int]:
        out_dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env.pop("EECLASS_ACCOUNT", None)
        env.pop("EECLASS_PASSWORD", None)
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "crawl.py", "--cookie", cookie, "--out", str(out_dir)],
            cwd=crawler_copy, env=env, capture_output=True, text=True, timeout=self.cfg.job_timeout_s,
        )
        if proc.returncode != 0:
            return False, 0, 0
        courses = [p for p in out_dir.iterdir() if p.is_dir() and p.name not in _EXCLUDE_FROM_ZIP and p.name != "_個人紀錄"]
        files = sum(1 for _ in out_dir.rglob("*") if _.is_file())
        return True, len(courses), files

    def _zip(self, job_dir: Path, out_dir: Path) -> tuple[Path, int]:
        zip_path = job_dir / "eeclass課程資料.zip"
        terms = course_terms(out_dir)   # 第一層放學期（115-1／115-2），同一個 zip 裡跨學期的課才分得開
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in out_dir.rglob("*"):
                if path.is_dir():
                    continue
                rel = path.relative_to(out_dir)
                if rel.parts and rel.parts[0] in _EXCLUDE_FROM_ZIP:
                    continue
                if "助教_管理資料" in rel.parts:  # 學生個資：這個工具是給學生拿自己的課程資料，不含助教端個資
                    continue
                if len(rel.parts) > 1:   # 課程資料夾 → 學期/課程/…；根目錄的行事曆等檔案留在根目錄
                    rel = Path(terms.get(rel.parts[0], UNKNOWN_TERM)) / rel
                zf.write(path, str(rel).replace("\\", "/"))
        return zip_path, zip_path.stat().st_size

    # ── 到期清除 ─────────────────────────────────────────────────
    def _purge_forever(self) -> None:
        while True:
            time.sleep(600)
            now = time.time()
            with self._lock:
                expired = [j for j in self._jobs.values() if j.expires_at and j.expires_at <= now]
            for job in expired:
                job_dir = self.cfg.jobs_dir / job.id
                shutil.rmtree(job_dir, ignore_errors=True)
                audit.write(self.cfg.audit_log, job.id, "purge")
                with self._lock:
                    self._jobs.pop(job.id, None)

    def mark_downloaded(self, job_id: str) -> None:
        audit.write(self.cfg.audit_log, job_id, "download")
