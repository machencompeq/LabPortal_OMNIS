"""eeclass-pack：受邀請碼限定的人輸入自己的 EEClass 帳密，伺服器幫他爬一次、打包 zip 給他下載。

密碼只活在 submit() 收到request body 到交給 JobManager.submit() 之間；之後只存在 jobs.py
的佇列 tuple，worker 執行緒取出用過即丟。本檔案不把密碼寫進任何變數以外的地方。
"""
from __future__ import annotations

import hmac
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import invites, jobs
from .settings import Settings

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def _same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a, b)


class StartIn(BaseModel):
    invite_code: str = Field(max_length=200)
    account: str = Field(max_length=200)
    password: str = Field(max_length=500)
    agree: bool


def create_app(cfg: Settings | None = None) -> FastAPI:
    cfg = cfg or Settings()
    cfg.jobs_dir.mkdir(parents=True, exist_ok=True)
    mgr = jobs.JobManager(cfg)
    app = FastAPI(title="eeclass-pack")

    def client_ip(request: Request) -> str:
        fwd = request.headers.get("x-forwarded-for", "")
        # 最後一個才是我們自己的反向代理寫的；前面的使用者可以亂填
        return fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else "")

    @app.post("/api/v1/jobs")
    def start_job(body: StartIn, request: Request):
        if not body.agree:
            raise HTTPException(422, "請先勾選同意條款")
        ok, reason = invites.check(cfg.invites_file, body.invite_code)
        if not ok:
            raise HTTPException(403, reason)
        if not body.account.strip() or not body.password:
            raise HTTPException(422, "請輸入 EEClass 帳號與密碼")
        job = mgr.submit(body.account.strip(), body.password, client_ip(request))
        invites.mark_used(cfg.invites_file, body.invite_code)
        # body 離開這個函式 scope 後，密碼不再被任何變數持有（mgr.submit 內部已把它放進佇列，不另存）
        return {"job_id": job.id}

    @app.get("/api/v1/jobs/{job_id}")
    def job_status(job_id: str):
        job = mgr.get(job_id)
        if job is None:
            raise HTTPException(404, "找不到這個工作，可能已經到期清除")
        return {
            "status": job.status, "error": job.error, "account_hint": job.account_hint,
            "course_count": job.course_count, "file_count": job.file_count,
            "zip_bytes": job.zip_size, "queue_position": mgr.queue_position(job_id),
            "expires_at": job.expires_at,
        }

    @app.get("/api/v1/jobs/{job_id}/download")
    def download(job_id: str):
        job = mgr.get(job_id)
        if job is None or job.status != jobs.STATUS_DONE or not job.zip_path or not job.zip_path.is_file():
            raise HTTPException(404, "檔案還沒準備好或已經到期清除")
        mgr.mark_downloaded(job_id)
        return FileResponse(job.zip_path, filename="eeclass課程資料.zip", media_type="application/zip")

    # ── 管理：只看稽核紀錄，不涉及密碼 ──────────────────────────────
    @app.get("/api/v1/admin/audit")
    def admin_audit(request: Request, lines: int = 200):
        token = request.headers.get("authorization", "")[7:].strip()
        if not _same(token, cfg.admin_token):
            raise HTTPException(401, "需要管理金鑰")
        if not cfg.audit_log.is_file():
            return {"lines": []}
        text = cfg.audit_log.read_text(encoding="utf-8").splitlines()
        return {"lines": text[-max(1, min(lines, 1000)):]}

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    if WEB.is_dir():
        app.mount("/", StaticFiles(directory=WEB, html=True), name="web")

    return app
# 啟動：uvicorn server.app:create_app --factory（跟 VoxLink 一樣，import 時不自動啟動背景執行緒）
