"""資料表。時間一律存 UTC（naive datetime），顯示與命名時才換成課表時區。"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

from sqlalchemy import (JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text,
                        UniqueConstraint, create_engine)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CourseSnapshot(Base):
    """一次課表匯入（每學期一次，需要時手動重新匯入）。查詢只看每人最新一份。"""
    __tablename__ = "course_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    source: Mapped[str] = mapped_column(String(20))          # ics / eeclass
    source_name: Mapped[str] = mapped_column(String(200), default="")
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    event_count: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)   # EEClass 匯入時存公告異動等，給網頁看


class CourseEvent(Base):
    __tablename__ = "course_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("course_snapshots.id"), index=True)
    course_name: Mapped[str] = mapped_column(String(200))
    start: Mapped[datetime] = mapped_column(DateTime, index=True)
    end: Mapped[datetime] = mapped_column(DateTime)
    week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    topic: Mapped[str] = mapped_column(String(200), default="")
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)     # 只知道日期、不知道幾點上課
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)   # 公告或校曆停課
    note: Mapped[str] = mapped_column(Text, default="")


class Recording(Base):
    __tablename__ = "recordings"
    id: Mapped[int] = mapped_column(primary_key=True)
    # 二選一：登入帳號 owner_id，或訪客 guest_session_id（訪客模式尚未開放）
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True, nullable=True)
    guest_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    original_filename: Mapped[str] = mapped_column(String(255))
    audio_path: Mapped[str] = mapped_column(String(500), default="")
    audio_sha256: Mapped[str] = mapped_column(String(64), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    recorded_at: Mapped[datetime] = mapped_column(DateTime)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)

    # created → queued → transcribing → needs_review / completed；失敗為 failed
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    error: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    worker_id: Mapped[str] = mapped_column(String(80), default="")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    asr_model: Mapped[str] = mapped_column(String(120), default="")
    asr_device: Mapped[str] = mapped_column(String(20), default="")
    language: Mapped[str] = mapped_column(String(10), default="zh")

    term: Mapped[str] = mapped_column(String(10), default="")          # 例：115-1
    course_name: Mapped[str] = mapped_column(String(200), default="")
    week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    topic: Mapped[str] = mapped_column(String(200), default="")
    course_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    match_source: Mapped[str] = mapped_column(String(20), default="none")  # schedule / manual / none
    match_candidates: Mapped[list] = mapped_column(JSON, default=list)
    match_note: Mapped[str] = mapped_column(Text, default="")             # 例：這堂公告停課

    send_to_distill: Mapped[bool] = mapped_column(Boolean, default=True)
    transcript_version: Mapped[int] = mapped_column(Integer, default=0)

    # 上一次交給 NoteDistill 的狀態，用來決定要送 upsert 還是 retract
    handoff_published: Mapped[bool] = mapped_column(Boolean, default=False)
    handoff_version: Mapped[int] = mapped_column(Integer, default=0)
    handoff_path: Mapped[list] = mapped_column(JSON, default=list)

    # 即時轉錄：網頁邊錄邊傳 16 kHz 單聲道 PCM；live → ended → done
    live_status: Mapped[str] = mapped_column(String(10), default="")
    live_next_seq: Mapped[int] = mapped_column(Integer, default=0)
    live_samples: Mapped[int] = mapped_column(Integer, default=0)
    live_done_samples: Mapped[int] = mapped_column(Integer, default=0)
    live_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class LiveSegment(Base):
    """即時預覽文字。錄完後的定稿另存 TranscriptVersion，這裡不改。"""
    __tablename__ = "live_segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    recording_id: Mapped[int] = mapped_column(ForeignKey("recordings.id"), index=True)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)


class TranscriptVersion(Base):
    __tablename__ = "transcript_versions"
    __table_args__ = (UniqueConstraint("recording_id", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    recording_id: Mapped[int] = mapped_column(ForeignKey("recordings.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(10))        # asr / edit
    segments: Mapped[list] = mapped_column(JSON)            # [{start, end, text}]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HandoffEvent(Base):
    """交給 NoteDistill 的事件紀錄。id 就是拉取游標，只增不改。"""
    __tablename__ = "handoff_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    recording_id: Mapped[int] = mapped_column(ForeignKey("recordings.id"), index=True)
    owner_id: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))           # upsert / retract
    version: Mapped[int] = mapped_column(Integer)
    path: Mapped[list] = mapped_column(JSON)                # [學期, 課程, 第 N 週]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class JobEvent(Base):
    """每個錄音檔自己的轉錄紀錄：上傳、排隊、開始、進度、完成、失敗、重試、修訂。只增不改。

    2026-12 新增的表；舊資料庫啟動時 create_all 會自動建立，不動既有表。
    """
    __tablename__ = "job_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    recording_id: Mapped[int] = mapped_column(ForeignKey("recordings.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    kind: Mapped[str] = mapped_column(String(20))     # uploaded / live / queued / started / progress / completed / failed / retry / edited
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    worker_id: Mapped[str] = mapped_column(String(80), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)   # 例：{"done_s": 120, "total_s": 3000, "device": "cuda"}


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"
    worker_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    info: Mapped[dict] = mapped_column(JSON, default=dict)


# ── 學習資料庫（2026-12 新增；只新增表，不動上面的表）──────────────────────
# 規劃見 docx/學習資料庫規劃.md。所有查詢都要帶 owner_id。

class LibTerm(Base):
    """學期。code 用民國學年度：115-1、115-2。"""
    __tablename__ = "lib_terms"
    __table_args__ = (UniqueConstraint("owner_id", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    code: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(80), default="")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    week1_date: Mapped[date | None] = mapped_column(Date, nullable=True)   # 第 1 週的星期一；推算週次用
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LibCourse(Base):
    """某學期的一門課。不同學期的同一門課是不同列，用 subject（科目鍵）串起來。"""
    __tablename__ = "lib_courses"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    term_id: Mapped[int] = mapped_column(ForeignKey("lib_terms.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    origin_name: Mapped[str] = mapped_column(String(200), default="")   # 自動建立時的課表名稱；改名後仍靠它對錄音與課表
    subject: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    eeclass_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    teacher: Mapped[str] = mapped_column(String(120), default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LibItem(Base):
    """一份資料（筆記、講義、考古題……）。內容在 LibVersion，刪除只做軟刪除。"""
    __tablename__ = "lib_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("lib_courses.id"), index=True, nullable=True)  # 空 = 收件匣
    parent_item_id: Mapped[int | None] = mapped_column(ForeignKey("lib_items.id"), nullable=True)          # 解答 → 題目
    kind: Mapped[str] = mapped_column(String(20), default="other")
    title: Mapped[str] = mapped_column(String(300))
    week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    week_auto: Mapped[bool] = mapped_column(Boolean, default=False)     # 週次是依日期推算的
    date: Mapped[date | None] = mapped_column(Date, nullable=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    exam_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    origin_term: Mapped[str | None] = mapped_column(String(20), nullable=True)   # 考古題是哪一年的考試
    current_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class LibVersion(Base):
    """資料的每一版。檔案依 sha256 存（data_dir/library/<sha[:2]>/<sha>），同內容只存一份。"""
    __tablename__ = "lib_versions"
    __table_args__ = (UniqueConstraint("item_id", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("lib_items.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    mime: Mapped[str] = mapped_column(String(120), default="application/octet-stream")   # 伺服器自己判斷，不信用戶端
    original_filename: Mapped[str] = mapped_column(String(255), default="")
    storage_key: Mapped[str] = mapped_column(String(80))
    text_content: Mapped[str | None] = mapped_column(Text, nullable=True)   # 網頁上寫的 Markdown 筆記、小型文字檔（給搜尋）
    note: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


def make_sessionmaker(db_url: str):
    kwargs = {"connect_args": {"check_same_thread": False}} if db_url.startswith("sqlite") else {}
    # JSON 欄位存原文中文（不轉 \uXXXX），學習資料庫才能用 LIKE 搜尋標籤；舊資料照樣讀得出來
    engine = create_engine(db_url, json_serializer=lambda o: json.dumps(o, ensure_ascii=False), **kwargs)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
