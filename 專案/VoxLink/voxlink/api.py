"""VoxLink API（跑在 VM）：上傳、轉錄佇列、課表、逐字稿、交給 NoteDistill。

三種金鑰，各管各的：
- 管理者（本人）：網頁與全部錄音操作。瀏覽器登入後改用 HttpOnly cookie。
- Worker：只能領工作、取音檔、回傳結果。
- NoteDistill：只能讀 handoff。
"""

import hashlib
import hmac
import secrets
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from starlette.background import BackgroundTask
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, object_session

from . import render
from .ics import parse_ics
from .models import (CourseEvent, CourseSnapshot, HandoffEvent, JobEvent, Recording, TranscriptVersion, User,
                     WorkerHeartbeat, make_sessionmaker, utcnow)
from .audio_time import recorded_time
from .naming import extension_of, formatted_name, match_course, session_numbers, term_for, to_local
from .settings import Settings

AUDIO_EXTS = {"mp3", "wav", "m4a", "aac", "ogg", "oga", "opus", "webm", "mp4", "flac"}
COOKIE = "voxlink_session"
INDEX_HTML = Path(__file__).resolve().parent.parent / "index.html"


class SegmentIn(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str = Field(max_length=5000)


class ResultIn(BaseModel):
    worker_id: str = Field(max_length=80)
    segments: list[SegmentIn]
    language: str = Field(default="zh", max_length=10)
    model: str = Field(default="", max_length=120)
    device: str = Field(default="", max_length=20)
    duration_s: float | None = None
    seconds: float | None = None     # 實際花了幾秒（算 RTF 用，舊版 worker 不送）


class FailIn(BaseModel):
    worker_id: str = Field(max_length=80)
    error: str = Field(max_length=2000)
    retryable: bool = True


class ClaimIn(BaseModel):
    worker_id: str = Field(max_length=80)
    info: dict = Field(default_factory=dict)


class ProgressIn(BaseModel):
    worker_id: str = Field(max_length=80)
    done_s: float = Field(ge=0)
    total_s: float = Field(ge=0)
    note: str = Field(default="", max_length=300)


class HeartbeatIn(BaseModel):
    worker_id: str = Field(max_length=80)
    state: str = Field(default="idle", max_length=20)      # idle / waiting（讓路中）
    reason: str = Field(default="", max_length=300)
    info: dict = Field(default_factory=dict)


class PatchIn(BaseModel):
    course_name: str | None = Field(default=None, max_length=200)
    week: int | None = Field(default=None, ge=0, le=60)
    term: str | None = Field(default=None, max_length=10)
    topic: str | None = Field(default=None, max_length=200)
    course_confirmed: bool | None = None
    send_to_distill: bool | None = None
    recorded_at: datetime | None = None


class TranscriptIn(BaseModel):
    segments: list[SegmentIn]


class LoginIn(BaseModel):
    token: str = Field(max_length=500)


class ArchiveRecordingIn(BaseModel):
    id: int = Field(gt=0)
    transcript_format: Literal["md", "txt", "srt", "vtt"] = "md"
    audio: bool = False          # 打包錄音檔
    transcript: bool = True      # 打包逐字稿


class ArchiveIn(BaseModel):
    include_all: bool = False
    recordings: list[ArchiveRecordingIn] = Field(default_factory=list, max_length=500)
    default_transcript_format: Literal["md", "txt", "srt", "vtt"] = "md"


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    cfg.audio_dir.mkdir(parents=True, exist_ok=True)
    Sessions = make_sessionmaker(cfg.db_url)
    with Sessions() as s:
        if s.get(User, 1) is None:
            s.add(User(id=1, name="管理者"))
            s.commit()

    app = FastAPI(title="VoxLink API", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    app.state.settings = cfg
    app.state.sessions = Sessions

    # ── 共用 ─────────────────────────────────────────────────────────
    def db():
        with Sessions() as s:
            yield s

    def _same(given: str, expected: str) -> bool:
        return bool(expected) and bool(given) and hmac.compare_digest(given.encode(), expected.encode())

    def _bearer(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        return auth[7:].strip() if auth.lower().startswith("bearer ") else ""

    def owner(request: Request) -> int:
        if cfg.open_access:
            return 1
        if _same(_bearer(request), cfg.admin_token) or _same(request.cookies.get(COOKIE, ""), cfg.admin_token):
            return 1
        raise HTTPException(401, "需要登入")

    def worker(request: Request) -> None:
        if not _same(_bearer(request), cfg.worker_token):
            raise HTTPException(401, "worker 金鑰錯誤")

    def notedistill(request: Request) -> None:
        if not _same(_bearer(request), cfg.notedistill_token):
            raise HTTPException(401, "NoteDistill 金鑰錯誤")

    Owner = Annotated[int, Depends(owner)]
    DB = Annotated[Session, Depends(db)]

    def local(dt: datetime) -> datetime:
        return to_local(dt, cfg.timezone)

    def iso_local(dt: datetime | None) -> str | None:
        return local(dt).isoformat(timespec="seconds") if dt else None

    def as_utc(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(cfg.timezone))
        return dt.astimezone(timezone.utc).replace(tzinfo=None)

    def latest_snapshot(s: Session, owner_id: int) -> CourseSnapshot | None:
        return s.scalars(select(CourseSnapshot).where(CourseSnapshot.owner_id == owner_id)
                         .order_by(CourseSnapshot.imported_at.desc(), CourseSnapshot.id.desc())).first()

    def latest_events(s: Session, owner_id: int) -> list[CourseEvent]:
        snap = latest_snapshot(s, owner_id)
        if not snap:
            return []
        return list(s.scalars(select(CourseEvent).where(CourseEvent.snapshot_id == snap.id)))

    def get_rec(s: Session, rec_id: int, owner_id: int) -> Recording:
        rec = s.get(Recording, rec_id)
        if not rec or rec.deleted_at or rec.owner_id != owner_id:
            raise HTTPException(404, "找不到錄音")
        return rec

    def apply_match(s: Session, rec: Recording) -> None:
        result = match_course(rec.recorded_at, latest_events(s, rec.owner_id), cfg.match_buffer_min)
        rec.match_candidates, rec.match_note = result["candidates"], result.get("note", "")
        if result["status"] == "matched":
            rec.course_name, rec.week = result["course_name"], result["week"]
            if result["topic"] and not rec.topic:
                rec.topic = result["topic"]
            rec.course_confirmed, rec.match_source = True, "schedule"
        else:
            rec.course_name, rec.week = "", None
            rec.course_confirmed, rec.match_source = False, "none"

    def review_status(rec: Recording) -> None:
        # 手動確認「不是課程」（course_name 空、course_confirmed=True）也算完成，只是不送蒸餾
        if rec.transcript_version and rec.status in ("completed", "needs_review"):
            rec.status = "completed" if rec.course_confirmed else "needs_review"

    def handoff_path(rec: Recording) -> list:
        return [rec.term, rec.course_name, f"第 {rec.week} 週"]

    def sync_handoff(s: Session, rec: Recording) -> None:
        """送去 NoteDistill 的規則：見 docx/架構規劃.md「交給 NoteDistill」。"""
        eligible = bool(rec.owner_id and not rec.deleted_at and rec.status == "completed"
                        and rec.course_confirmed and rec.course_name and rec.week
                        and rec.send_to_distill and rec.transcript_version > 0)
        path = handoff_path(rec) if eligible else []
        old_path = list(rec.handoff_path or [])

        def emit(kind: str, version: int, p: list) -> None:
            s.add(HandoffEvent(recording_id=rec.id, owner_id=rec.owner_id or 0, kind=kind, version=version, path=p))

        if eligible:
            moved = rec.handoff_published and old_path != path
            if moved:
                emit("retract", rec.handoff_version, old_path)
            if moved or not rec.handoff_published or rec.handoff_version != rec.transcript_version:
                emit("upsert", rec.transcript_version, path)
            rec.handoff_published, rec.handoff_version, rec.handoff_path = True, rec.transcript_version, path
        elif rec.handoff_published:
            emit("retract", rec.handoff_version, old_path)
            rec.handoff_published, rec.handoff_path = False, []

    def latest_transcript(s: Session, rec: Recording, version: int | None = None) -> TranscriptVersion | None:
        v = version or rec.transcript_version
        if not v:
            return None
        return s.scalars(select(TranscriptVersion).where(TranscriptVersion.recording_id == rec.id,
                                                         TranscriptVersion.version == v)).first()

    def numbers_for(s: Session | None, owner_id: int | None) -> dict[int, int]:
        """這個人所有錄音的堂次（規則見 naming.session_numbers）。"""
        if s is None:
            return {}
        recs = list(s.scalars(select(Recording).where(Recording.owner_id == owner_id, Recording.deleted_at.is_(None))))
        return session_numbers(recs, cfg.timezone)

    def session_of(rec: Recording, nums: dict | None) -> int | None:
        if nums is None:
            nums = numbers_for(object_session(rec), rec.owner_id)
        return nums.get(rec.id)

    def display_name(rec: Recording, nums: dict | None = None) -> str:
        return formatted_name(local(rec.recorded_at), rec.term, rec.course_name, rec.week, rec.topic,
                              extension_of(rec.original_filename), session_of(rec, nums))

    def task_id(rec_id: int) -> str:
        return f"VL-{rec_id}"

    def log_event(s: Session, rec: Recording, kind: str, message: str = "", worker_id: str = "", **detail) -> None:
        s.add(JobEvent(recording_id=rec.id, kind=kind, attempt=rec.attempts, worker_id=worker_id or "",
                       message=message[:2000], detail=detail))

    def meta(rec: Recording) -> dict:
        return {"title": " ".join(x for x in [rec.course_name or "未匹配課程",
                                               f"第 {rec.week} 週" if rec.week else "", rec.topic] if x),
                "date": local(rec.recorded_at).strftime("%Y-%m-%d %H:%M"), "term": rec.term,
                "course_name": rec.course_name, "week": rec.week, "topic": rec.topic,
                "asr_model": rec.asr_model, "version": rec.transcript_version}

    def out(rec: Recording, nums: dict | None = None) -> dict:
        if nums is None:
            nums = numbers_for(object_session(rec), rec.owner_id)
        return {
            "id": rec.id, "task_id": task_id(rec.id), "session_no": nums.get(rec.id),
            "status": rec.status, "error": rec.error, "attempts": rec.attempts,
            "original_filename": rec.original_filename, "filename": display_name(rec, nums),
            "size_bytes": rec.size_bytes, "duration_s": rec.duration_s,
            "recorded_at": iso_local(rec.recorded_at), "term": rec.term, "course_name": rec.course_name,
            "week": rec.week, "topic": rec.topic, "course_confirmed": rec.course_confirmed,
            "match_source": rec.match_source, "match_candidates": rec.match_candidates or [],
            "match_note": rec.match_note, "live_status": rec.live_status,
            "send_to_distill": rec.send_to_distill, "transcript_version": rec.transcript_version,
            "distill_published": rec.handoff_published, "asr_model": rec.asr_model,
            "asr_device": rec.asr_device, "created_at": iso_local(rec.created_at),
            "updated_at": iso_local(rec.updated_at),
        }

    # ── 網頁與登入 ───────────────────────────────────────────────────
    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX_HTML, media_type="text/html; charset=utf-8")

    @app.post("/api/v1/session")
    def login(body: LoginIn, response: Response):
        if not _same(body.token, cfg.admin_token):
            raise HTTPException(401, "金鑰錯誤")
        response.set_cookie(COOKIE, body.token, httponly=True, secure=cfg.secure_cookie, samesite="strict",
                            max_age=30 * 86400)
        return {"ok": True}

    @app.delete("/api/v1/session")
    def logout(response: Response):
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/v1/health")
    def health(s: DB):
        s.execute(select(1))
        return {"ok": True}

    @app.get("/api/v1/status")
    def status(owner_id: Owner, s: DB):
        counts = dict(s.execute(select(Recording.status, func.count()).where(Recording.deleted_at.is_(None))
                                .group_by(Recording.status)).all())
        workers = [{"worker_id": w.worker_id, "seen_at": iso_local(w.seen_at), "info": w.info}
                   for w in s.scalars(select(WorkerHeartbeat).order_by(WorkerHeartbeat.seen_at.desc()))]
        snap = s.scalars(select(CourseSnapshot).where(CourseSnapshot.owner_id == owner_id)
                         .order_by(CourseSnapshot.imported_at.desc())).first()
        return {"queue": counts, "workers": workers,
                "schedule": {"imported_at": iso_local(snap.imported_at), "source_name": snap.source_name,
                             "event_count": snap.event_count} if snap else None}

    # ── 課表 ─────────────────────────────────────────────────────────
    @app.post("/api/v1/courses/import")
    async def import_courses(owner_id: Owner, s: DB, file: UploadFile = File(...)):
        raw = await file.read(5 * 1024 * 1024 + 1)
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(413, "課表檔太大")
        events = parse_ics(raw.decode("utf-8", errors="replace"), cfg.timezone)
        if not events:
            raise HTTPException(422, "課表檔中沒有可辨識的課程時段")
        snap = CourseSnapshot(owner_id=owner_id, source="ics", source_name=(file.filename or "")[:200],
                              event_count=len(events))
        s.add(snap)
        s.flush()
        s.add_all(CourseEvent(snapshot_id=snap.id, course_name=e.course_name[:200], start=e.start, end=e.end,
                              week=e.week) for e in events)
        s.commit()
        return {"snapshot_id": snap.id, "event_count": len(events),
                "courses": sorted({e.course_name for e in events})}

    @app.get("/api/v1/courses")
    def courses(owner_id: Owner, s: DB, date: str | None = None):
        snap = latest_snapshot(s, owner_id)
        all_events = latest_events(s, owner_id)
        events = all_events
        if date:
            events = [e for e in events if local(e.start).strftime("%Y-%m-%d") == date]
        events.sort(key=lambda e: e.start)
        names = sorted({e.course_name for e in all_events})
        # 學期交接時課表會同時有兩個學期的課，照學期分開算（EEClass 匯入才有學期；ics 匯入是空字串）
        term_of = {c.get("name"): c.get("term", "") for c in ((snap.payload or {}).get("courses", []) if snap else [])
                   if isinstance(c, dict) and c.get("name")}
        by_term: dict[str, list[str]] = {}
        for n in names:
            by_term.setdefault(term_of.get(n) or "", []).append(n)
        return {"courses": names,
                "terms": [{"term": t, "courses": cs} for t, cs in sorted(by_term.items(), reverse=True)],
                "events": [{"course_name": e.course_name, "start": iso_local(e.start), "end": iso_local(e.end),
                            "week": e.week, "topic": e.topic, "all_day": bool(e.all_day),
                            "cancelled": bool(e.cancelled), "note": e.note or ""} for e in events][:500]}

    # ── 錄音 ─────────────────────────────────────────────────────────
    @app.post("/api/v1/recordings", status_code=201)
    async def upload(owner_id: Owner, s: DB, file: UploadFile = File(...),
                     recorded_at: datetime | None = Form(None), course_name: str = Form(""),
                     week: int | None = Form(None), topic: str = Form(""), term: str = Form(""),
                     send_to_distill: bool = Form(True)):
        ext = extension_of(file.filename or "")
        if ext not in AUDIO_EXTS:
            raise HTTPException(415, f"不支援的音檔格式：.{ext}")
        now = utcnow()
        rel = Path(now.strftime("%Y/%m")) / f"{secrets.token_hex(12)}.{ext}"
        dest = cfg.audio_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        limit = cfg.max_upload_mb * 1024 * 1024
        digest, size = hashlib.sha256(), 0
        try:
            with dest.open("wb") as fh:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, f"音檔超過 {cfg.max_upload_mb} MB")
                    digest.update(chunk)
                    fh.write(chunk)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        if size == 0:
            dest.unlink(missing_ok=True)
            raise HTTPException(422, "音檔是空的")

        # 沒帶錄音時間（例如 iPhone 捷徑直接丟檔案上來）：先看檔案本身，不然下課才上傳會對不到課
        guessed, guessed_from = (None, "") if recorded_at else recorded_time(dest, file.filename or "", cfg.timezone, now)
        rec = Recording(owner_id=owner_id, original_filename=(file.filename or f"recording.{ext}")[:255],
                        audio_path=rel.as_posix(), audio_sha256=digest.hexdigest(), size_bytes=size,
                        recorded_at=as_utc(recorded_at) if recorded_at else guessed or now, status="queued",
                        topic=topic.strip()[:200], send_to_distill=send_to_distill)
        rec.term = term.strip()[:10] or term_for(local(rec.recorded_at))
        s.add(rec)
        s.flush()
        if course_name.strip():
            rec.course_name, rec.week = course_name.strip()[:200], week
            rec.course_confirmed, rec.match_source = True, "manual"
        else:
            apply_match(s, rec)
        log_event(s, rec, "uploaded", f"上傳 {rec.original_filename}（{size / 1048576:.1f} MB）", size_bytes=size)
        if guessed:
            log_event(s, rec, "recorded_at_guessed", f"錄音時間取自{guessed_from}：{iso_local(rec.recorded_at)}")
        log_event(s, rec, "queued", "排入轉錄佇列")
        s.commit()
        return out(rec)

    @app.get("/api/v1/recordings")
    def list_recordings(owner_id: Owner, s: DB, limit: int = Query(100, ge=1, le=500)):
        recs = s.scalars(select(Recording).where(Recording.owner_id == owner_id, Recording.deleted_at.is_(None))
                         .order_by(Recording.recorded_at.desc()).limit(limit))
        nums = numbers_for(s, owner_id)
        return {"recordings": [out(r, nums) for r in recs]}

    @app.post("/api/v1/recordings/archive")
    def download_recordings_archive(body: ArchiveIn, owner_id: Owner, s: DB):
        if not body.include_all and not body.recordings:
            raise HTTPException(422, "請選擇要打包的錄音")
        requested_ids = [recording.id for recording in body.recordings]
        if len(requested_ids) != len(set(requested_ids)):
            raise HTTPException(422, "打包清單含重複錄音")
        query = select(Recording).where(Recording.owner_id == owner_id, Recording.deleted_at.is_(None))
        if not body.include_all:
            query = query.where(Recording.id.in_(requested_ids))
        recs = list(s.scalars(query.order_by(Recording.recorded_at.desc())))
        if not body.include_all and len(recs) != len(requested_ids):
            raise HTTPException(404, "找不到部分錄音紀錄")
        if not recs:
            raise HTTPException(404, "目前沒有可打包的逐字稿")
        wanted = {recording.id: recording for recording in body.recordings}
        default = ArchiveRecordingIn(id=1, transcript_format=body.default_transcript_format)
        items = []   # (rec, 逐字稿版本或 None, 錄音檔路徑或 None)
        for rec in recs:
            want = wanted.get(rec.id, default)
            tv = latest_transcript(s, rec) if want.transcript else None
            audio = cfg.audio_dir / rec.audio_path if want.audio and rec.audio_path else None
            if audio is not None and not audio.is_file():
                audio = None
            if tv or audio:
                items.append((rec, tv, audio, want.transcript_format))
        if not items:
            raise HTTPException(404, "所選錄音沒有可打包的逐字稿或錄音檔")

        archive_path: Path | None = None
        completed = False
        folder_names: dict[str, int] = {}
        nums = numbers_for(s, owner_id)
        try:
            with tempfile.NamedTemporaryFile(prefix="voxlink-recordings-", suffix=".zip",
                                             dir=cfg.data_dir, delete=False) as archive_file:
                archive_path = Path(archive_file.name)
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as archive:
                for rec, tv, audio, transcript_format in items:
                    name = display_name(rec, nums)
                    stem = name.rsplit(".", 1)[0]
                    duplicate = folder_names.get(stem, 0)
                    folder_names[stem] = duplicate + 1
                    folder = f"{stem}_{rec.id}" if duplicate else stem
                    if audio is not None:
                        archive.write(audio, f"{folder}/{name}")
                    if tv is None:
                        continue
                    segments = tv.segments
                    renderers = {
                        "md": lambda: render.to_markdown(segments, meta(rec)),
                        "txt": lambda: render.to_txt(segments),
                        "srt": lambda: render.to_srt(segments),
                        "vtt": lambda: render.to_vtt(segments),
                    }
                    archive.writestr(f"{folder}/{stem}.{transcript_format}",
                                     renderers[transcript_format]().encode("utf-8"))
            completed = True
        finally:
            if not completed and archive_path:
                archive_path.unlink(missing_ok=True)

        assert archive_path is not None
        filename = "VoxLink-全部逐字稿.zip" if body.include_all else "VoxLink-選取錄音與逐字稿.zip"
        return FileResponse(archive_path, media_type="application/zip", filename=filename,
                            background=BackgroundTask(archive_path.unlink, missing_ok=True))

    @app.get("/api/v1/recordings/{rec_id}")
    def get_recording(rec_id: int, owner_id: Owner, s: DB):
        return out(get_rec(s, rec_id, owner_id))

    @app.patch("/api/v1/recordings/{rec_id}")
    def patch_recording(rec_id: int, body: PatchIn, owner_id: Owner, s: DB):
        rec = get_rec(s, rec_id, owner_id)
        fields = body.model_fields_set
        if "recorded_at" in fields and body.recorded_at:
            rec.recorded_at = as_utc(body.recorded_at)
            if "term" not in fields:
                rec.term = term_for(local(rec.recorded_at))
            if rec.match_source != "manual" and "course_name" not in fields:
                apply_match(s, rec)
        if "course_name" in fields:
            name = (body.course_name or "").strip()
            rec.course_name = name
            # 課程留空 + course_confirmed=True = 手動確認「這段不是上課」（例：停課後改開會）
            rec.course_confirmed = bool(name) if body.course_confirmed is None else body.course_confirmed
            rec.match_source = "manual" if name or body.course_confirmed else "none"
        elif body.course_confirmed is True:
            rec.course_confirmed, rec.match_source = True, "manual"
        elif body.course_confirmed is False:
            # 取消手動設定：回到依錄音時間自動比對課表
            apply_match(s, rec)
        if "week" in fields:
            rec.week = body.week
        if "term" in fields and body.term:
            rec.term = body.term.strip()
        if "topic" in fields:
            rec.topic = (body.topic or "").strip()
        if body.send_to_distill is not None:
            rec.send_to_distill = body.send_to_distill
        review_status(rec)
        sync_handoff(s, rec)
        s.commit()
        return out(rec)

    @app.delete("/api/v1/recordings/{rec_id}", status_code=204)
    def delete_recording(rec_id: int, owner_id: Owner, s: DB):
        rec = get_rec(s, rec_id, owner_id)
        if rec.audio_path:
            (cfg.audio_dir / rec.audio_path).unlink(missing_ok=True)
        for tv in s.scalars(select(TranscriptVersion).where(TranscriptVersion.recording_id == rec.id)):
            s.delete(tv)
        (cfg.live_dir / f"{rec.id}.pcm").unlink(missing_ok=True)
        rec.deleted_at, rec.audio_path, rec.live_status = utcnow(), "", ""
        sync_handoff(s, rec)
        s.commit()
        return Response(status_code=204)

    @app.post("/api/v1/recordings/{rec_id}/retry")
    def retry(rec_id: int, owner_id: Owner, s: DB):
        rec = get_rec(s, rec_id, owner_id)
        if rec.status == "transcribing":
            raise HTTPException(409, "轉錄中")
        rec.status, rec.error, rec.attempts, rec.worker_id, rec.claimed_at = "queued", "", 0, "", None
        log_event(s, rec, "retry", "手動重試，重新排入佇列")
        sync_handoff(s, rec)
        s.commit()
        return out(rec)

    @app.get("/api/v1/recordings/{rec_id}/audio")
    def download_audio(rec_id: int, owner_id: Owner, s: DB):
        rec = get_rec(s, rec_id, owner_id)
        return FileResponse(cfg.audio_dir / rec.audio_path, filename=display_name(rec))

    @app.get("/api/v1/recordings/{rec_id}/transcript")
    def transcript(rec_id: int, owner_id: Owner, s: DB, format: str = "md", version: int | None = None):
        rec = get_rec(s, rec_id, owner_id)
        tv = latest_transcript(s, rec, version)
        if not tv:
            raise HTTPException(404, "還沒有逐字稿")
        if format == "json":
            return {"version": tv.version, "source": tv.source, "segments": tv.segments}
        renderers = {"md": lambda seg: render.to_markdown(seg, meta(rec)), "txt": render.to_txt,
                     "srt": render.to_srt, "vtt": render.to_vtt}
        if format not in renderers:
            raise HTTPException(422, "format 只能是 md、txt、srt、vtt、json")
        stem = display_name(rec).rsplit(".", 1)[0]
        media = "text/vtt" if format == "vtt" else "text/plain"
        return PlainTextResponse(renderers[format](tv.segments), media_type=f"{media}; charset=utf-8",
                                 headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_quote(stem)}.{format}"})

    @app.put("/api/v1/recordings/{rec_id}/transcript")
    def edit_transcript(rec_id: int, body: TranscriptIn, owner_id: Owner, s: DB):
        rec = get_rec(s, rec_id, owner_id)
        if not rec.transcript_version:
            raise HTTPException(409, "還沒有逐字稿可修訂")
        rec.transcript_version += 1
        s.add(TranscriptVersion(recording_id=rec.id, version=rec.transcript_version, source="edit",
                                segments=[seg.model_dump() for seg in body.segments]))
        log_event(s, rec, "edited", f"手動修訂逐字稿，成為第 {rec.transcript_version} 版", version=rec.transcript_version)
        sync_handoff(s, rec)
        s.commit()
        return out(rec)

    @app.get("/api/v1/recordings/{rec_id}/events")
    def recording_events(rec_id: int, owner_id: Owner, s: DB):
        """這個錄音檔自己的轉錄紀錄（時間由舊到新）。"""
        rec = get_rec(s, rec_id, owner_id)
        rows = s.scalars(select(JobEvent).where(JobEvent.recording_id == rec.id).order_by(JobEvent.id))
        return {"task_id": task_id(rec.id), "status": rec.status, "attempts": rec.attempts,
                "events": [{"at": iso_local(e.at), "kind": e.kind, "attempt": e.attempt, "worker_id": e.worker_id,
                            "message": e.message, "detail": e.detail or {}} for e in rows]}

    # ── 工作佇列（只看得到 VoxLink 自己的工作）───────────────────────────
    def last_progress(s: Session, rec: Recording) -> dict | None:
        start = s.scalars(select(JobEvent).where(JobEvent.recording_id == rec.id, JobEvent.kind == "started")
                          .order_by(JobEvent.id.desc())).first()
        if not start:
            return None
        e = s.scalars(select(JobEvent).where(JobEvent.recording_id == rec.id, JobEvent.kind == "progress",
                                             JobEvent.id > start.id).order_by(JobEvent.id.desc())).first() or start
        d = e.detail or {}
        return {"done_s": d.get("done_s") or 0, "total_s": d.get("total_s") or rec.duration_s or 0,
                "device": (start.detail or {}).get("device", ""), "at": iso_local(e.at)}

    @app.get("/api/v1/queue")
    def queue(owner_id: Owner, s: DB):
        """現在在轉哪一個、後面排了哪些。順序和 worker 領工作的順序一樣（先進先出，依建立時間）。

        範圍只有 VoxLink 自己的工作；同一台主機上其他系統（地端 LLM 等）的排程不在這裡。
        """
        now = utcnow()
        stale = now - timedelta(minutes=cfg.lease_min)
        base = select(Recording).where(Recording.deleted_at.is_(None), Recording.owner_id == owner_id)
        nums = numbers_for(s, owner_id)

        def brief(rec: Recording) -> dict:
            return {"task_id": task_id(rec.id), "id": rec.id, "filename": display_name(rec, nums),
                    "course_name": rec.course_name, "session_no": nums.get(rec.id), "status": rec.status,
                    "attempt": rec.attempts, "duration_s": rec.duration_s, "size_bytes": rec.size_bytes,
                    "recorded_at": iso_local(rec.recorded_at), "created_at": iso_local(rec.created_at)}

        running = [{**brief(r), "worker_id": r.worker_id, "started_at": iso_local(r.claimed_at),
                    "stale": bool(r.claimed_at and r.claimed_at < stale), "progress": last_progress(s, r)}
                   for r in s.scalars(base.where(Recording.status == "transcribing").order_by(Recording.claimed_at))]
        waiting = [{**brief(r), "position": i, "last_error": r.error}
                   for i, r in enumerate(s.scalars(base.where(Recording.status == "queued")
                                                   .order_by(Recording.created_at)), 1)]
        live = [{**brief(r), "live_status": r.live_status, "received_s": r.live_samples / 16000,
                 "transcribed_s": r.live_done_samples / 16000}
                for r in s.scalars(base.where(Recording.live_status.in_(("live", "ended"))).order_by(Recording.id))]
        recent = [{**brief(r), "finished_at": iso_local(r.updated_at), "error": r.error}
                  for r in s.scalars(base.where(Recording.status.in_(("completed", "needs_review", "failed")))
                                     .order_by(Recording.updated_at.desc()).limit(5))]
        workers = []
        for w in s.scalars(select(WorkerHeartbeat).order_by(WorkerHeartbeat.seen_at.desc())):
            info = w.info or {}
            busy = any(r["worker_id"] == w.worker_id for r in running)
            age = (now - w.seen_at).total_seconds()
            workers.append({"worker_id": w.worker_id, "seen_at": iso_local(w.seen_at), "seen_s": round(age),
                            "online": busy or age < 180, "state": "busy" if busy else info.get("state", "idle"),
                            "reason": info.get("reason", ""), "device": info.get("device", "")})
        return {"now": iso_local(now), "running": running, "waiting": waiting, "live": live, "recent": recent,
                "workers": workers, "scope": "voxlink"}

    # ── Worker（GPU 主機）────────────────────────────────────────────
    @app.post("/api/v1/worker/claim", dependencies=[Depends(worker)])
    def claim(body: ClaimIn, s: DB):
        now = utcnow()
        hb = s.get(WorkerHeartbeat, body.worker_id) or WorkerHeartbeat(worker_id=body.worker_id)
        hb.seen_at, hb.info = now, {**body.info, "state": "idle"}
        s.add(hb)
        stale = now - timedelta(minutes=cfg.lease_min)
        q = (select(Recording).where(Recording.deleted_at.is_(None),
                                     or_(Recording.status == "queued",
                                         (Recording.status == "transcribing") & (Recording.claimed_at < stale)))
             .order_by(Recording.created_at).with_for_update(skip_locked=True))
        for rec in s.scalars(q):
            expired = rec.status == "transcribing"
            if rec.attempts >= cfg.max_attempts:
                rec.status, rec.error = "failed", rec.error or "超過重試次數"
                log_event(s, rec, "failed", f"已試 {rec.attempts} 次仍失敗，停止重試：{rec.error}")
                continue
            if expired:
                log_event(s, rec, "queued", f"{rec.worker_id} 超過 {cfg.lease_min} 分鐘沒回報，收回重排",
                          worker_id=rec.worker_id)
            rec.status, rec.worker_id, rec.claimed_at = "transcribing", body.worker_id, now
            rec.attempts += 1
            hb.info = {**body.info, "state": "busy", "job": rec.id}
            info = body.info or {}
            log_event(s, rec, "started", f"{body.worker_id} 開始轉錄（第 {rec.attempts} 次，{info.get('device', '?')}"
                      f"{'：' + str(info['reason']) if info.get('reason') else ''}）", worker_id=body.worker_id,
                      device=info.get("device", ""), total_s=rec.duration_s)
            s.commit()
            return {"job": {"id": rec.id, "language": rec.language, "audio_ext": extension_of(rec.audio_path),
                            "size_bytes": rec.size_bytes, "audio_sha256": rec.audio_sha256,
                            # 給 ASR 當提示（課名、主題裡的專有名詞比較不會聽錯）
                            "context": "；".join(x for x in (rec.course_name, rec.topic) if x)}}
        s.commit()
        return {"job": None}

    def worker_job(s: Session, rec_id: int, worker_id: str) -> Recording:
        rec = s.get(Recording, rec_id)
        if not rec or rec.deleted_at or rec.status != "transcribing" or rec.worker_id != worker_id:
            raise HTTPException(409, "這個工作已不屬於此 worker")
        return rec

    @app.get("/api/v1/worker/jobs/{rec_id}/audio", dependencies=[Depends(worker)])
    def worker_audio(rec_id: int, worker_id: str, s: DB):
        rec = worker_job(s, rec_id, worker_id)
        return FileResponse(cfg.audio_dir / rec.audio_path, media_type="application/octet-stream")

    @app.post("/api/v1/worker/jobs/{rec_id}/result", dependencies=[Depends(worker)])
    def worker_result(rec_id: int, body: ResultIn, s: DB):
        rec = worker_job(s, rec_id, body.worker_id)
        rec.transcript_version += 1
        s.add(TranscriptVersion(recording_id=rec.id, version=rec.transcript_version, source="asr",
                                segments=[seg.model_dump() for seg in body.segments]))
        rec.language, rec.asr_model, rec.asr_device = body.language, body.model, body.device
        rec.duration_s, rec.error, rec.claimed_at = body.duration_s, "", None
        rec.status = "completed"
        review_status(rec)
        took = f"，花 {body.seconds:.0f} 秒" if body.seconds else ""
        log_event(s, rec, "completed", f"轉錄完成：音長 {body.duration_s or 0:.0f} 秒{took}，{body.model}（{body.device}），"
                  f"第 {rec.transcript_version} 版", worker_id=body.worker_id, done_s=body.duration_s,
                  total_s=body.duration_s, seconds=body.seconds, device=body.device, model=body.model)
        sync_handoff(s, rec)
        s.commit()
        return {"ok": True, "status": rec.status}

    @app.post("/api/v1/worker/jobs/{rec_id}/fail", dependencies=[Depends(worker)])
    def worker_fail(rec_id: int, body: FailIn, s: DB):
        rec = worker_job(s, rec_id, body.worker_id)
        rec.error, rec.claimed_at, rec.worker_id = body.error, None, ""
        rec.status = "queued" if body.retryable and rec.attempts < cfg.max_attempts else "failed"
        then = "，重新排隊" if rec.status == "queued" else "，不再重試"
        log_event(s, rec, "failed", f"第 {rec.attempts} 次失敗{then}：{body.error}", worker_id=body.worker_id,
                  retryable=body.retryable)
        s.commit()
        return {"ok": True, "status": rec.status}

    @app.post("/api/v1/worker/jobs/{rec_id}/progress", dependencies=[Depends(worker)])
    def worker_progress(rec_id: int, body: ProgressIn, s: DB):
        rec = worker_job(s, rec_id, body.worker_id)
        hb = s.get(WorkerHeartbeat, body.worker_id)
        if hb:
            hb.seen_at = utcnow()
        pct = f"（{body.done_s / body.total_s * 100:.0f}%）" if body.total_s else ""
        log_event(s, rec, "progress", f"已轉 {body.done_s:.0f}／{body.total_s:.0f} 秒{pct}{'，' + body.note if body.note else ''}",
                  worker_id=body.worker_id, done_s=round(body.done_s, 1), total_s=round(body.total_s, 1))
        s.commit()
        return {"ok": True}

    @app.post("/api/v1/worker/heartbeat", dependencies=[Depends(worker)])
    def worker_heartbeat(body: HeartbeatIn, s: DB):
        """worker 沒領工作時（保留時段讓路、上課中 CPU 讓給即時轉錄）也回報一下，佇列頁才知道它活著、為什麼在等。"""
        hb = s.get(WorkerHeartbeat, body.worker_id) or WorkerHeartbeat(worker_id=body.worker_id)
        hb.seen_at, hb.info = utcnow(), {**body.info, "state": body.state, "reason": body.reason}
        s.add(hb)
        s.commit()
        return {"ok": True}

    # ── NoteDistill handoff（只讀）────────────────────────────────────
    @app.get("/api/v1/handoff/notedistill", dependencies=[Depends(notedistill)])
    def handoff_list(s: DB, since: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)):
        events = list(s.scalars(select(HandoffEvent).where(HandoffEvent.id > since)
                                .order_by(HandoffEvent.id).limit(limit)))
        return {"events": [{"cursor": e.id, "kind": e.kind, "recording_id": e.recording_id, "version": e.version,
                            "owner_id": e.owner_id, "path": e.path, "created_at": iso_local(e.created_at)}
                           for e in events],
                "next_cursor": events[-1].id if events else since}

    @app.get("/api/v1/handoff/notedistill/{rec_id}", dependencies=[Depends(notedistill)])
    def handoff_get(rec_id: int, s: DB, version: int | None = None):
        rec = s.get(Recording, rec_id)
        if not rec or not rec.handoff_published:
            raise HTTPException(410, "已撤回或未交付")
        if version is not None and version != rec.handoff_version:
            raise HTTPException(409, f"目前交付的是第 {rec.handoff_version} 版")
        tv = latest_transcript(s, rec, rec.handoff_version)
        return {"source_type": "voxlink", "source_id": rec.id, "version": rec.handoff_version,
                "owner_id": rec.owner_id, "path": rec.handoff_path, "term": rec.term,
                "course_name": rec.course_name, "week": rec.week, "topic": rec.topic,
                "recorded_at": iso_local(rec.recorded_at), "asr_model": rec.asr_model,
                "markdown": render.to_markdown(tv.segments, meta(rec)),
                "segments": [{"start": p["start"], "end": p["end"], "text": p["text"]}
                             for p in render.paragraphs(tv.segments)]}

    # ── 即時轉錄、EEClass 課表自動匯入（各自的模組）──────────────────────
    from types import SimpleNamespace
    from . import library, live, schedule_sync
    ctx = SimpleNamespace(cfg=cfg, Sessions=Sessions, Owner=Owner, DB=DB, worker=worker, get_rec=get_rec,
                          apply_match=apply_match, review_status=review_status, sync_handoff=sync_handoff,
                          out=out, local=local, iso_local=iso_local, as_utc=as_utc, log_event=log_event)
    live.register(app, ctx)
    schedule_sync.register(app, ctx)
    library.register(app, ctx)          # 學習資料庫：/api/v1/library/*，網頁 /learn/

    return app


def _quote(name: str) -> str:
    from urllib.parse import quote
    return quote(name)
