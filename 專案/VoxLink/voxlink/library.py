"""學習資料庫：自己的筆記、教材、考試、考古題、解答，依「學期 → 課程 → 週次」整理。

- 資料屬於 VoxLink 同一個帳號（owner()）、同一個資料庫；網頁獨立在 /learn/，不放進 VoxLink 畫面。
- 檔案依 sha256 存在 data_dir/library/<sha[:2]>/<sha>，同內容只存一份；使用者的檔名只記在資料庫。
- 上傳一律串流寫進磁碟、邊寫邊算雜湊，超過 VOXLINK_LIBRARY_MAX_MB 立刻中止。
- 檔案類型由伺服器看檔頭判斷，不信用戶端；HTML、SVG、JS 這類一律當附件下載，不在瀏覽器裡開。
- 錄音不複製：課程週次畫面把同學期、同課名、同週的 VoxLink 錄音當成唯讀項目併進來。
- 刪除是軟刪除（版本與檔案都留著）。
規劃見 docx/學習資料庫規劃.md。
"""

import codecs
import hashlib
import json
import os
import re
import tempfile
import threading
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, quote

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field, ValidationError, field_validator
from python_multipart import MultipartParser
from python_multipart.multipart import parse_options_header
from sqlalchemy import String, cast, exists, func, or_, select
from sqlalchemy.exc import IntegrityError

from .models import (CourseEvent, CourseSnapshot, LibCourse, LibItem, LibTerm, LibVersion, Recording, utcnow)
from .naming import term_for

Day = date     # 欄位名叫 date，型別另取名，免得 pydantic 解析註解時撞名
LIBRARY_HTML = Path(__file__).resolve().parent.parent / "library.html"

KINDS = {"note": "筆記", "material": "教材", "slides": "投影片", "assignment": "作業", "exam": "考試",
         "past_exam": "考古題", "solution": "解答", "other": "其他"}
Kind = Literal["note", "material", "slides", "assignment", "exam", "past_exam", "solution", "other"]
TERM_RE = re.compile(r"^\d{2,3}-[12]$")
MAX_TEXT_NOTE = 2 * 1024 * 1024      # 網頁上寫的 Markdown 筆記
MAX_FIELD = 20 * 1024                # 其他表單欄位
TEXT_INDEX_MAX = 1024 * 1024         # 小於這個大小的文字檔，內容存進 text_content 給搜尋

# ── 檔案類型 ─────────────────────────────────────────────────────────
IMAGE_INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "image/avif"}
RISKY_EXT = {"html", "htm", "xhtml", "xht", "shtml", "svg", "svgz", "js", "mjs", "xml", "xsl", "xslt", "swf"}
RISKY_MIME = {"text/html", "image/svg+xml", "application/xhtml+xml", "text/javascript", "application/javascript",
              "application/xml", "text/xml"}
TEXT_EXT = {"md": "text/markdown", "markdown": "text/markdown", "txt": "text/plain", "csv": "text/csv",
            "json": "application/json", "tex": "text/plain", "py": "text/plain", "c": "text/plain",
            "cpp": "text/plain", "java": "text/plain", "r": "text/plain", "sql": "text/plain", "log": "text/plain"}
OLE_EXT = {"doc": "application/msword", "ppt": "application/vnd.ms-powerpoint", "xls": "application/vnd.ms-excel"}
OOXML = (("word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
         ("ppt/presentation.xml", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
         ("xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))


def ext_of(name: str) -> str:
    m = re.search(r"\.([A-Za-z0-9]{1,8})$", name or "")
    return m.group(1).lower() if m else ""


def _looks_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head, final=False)   # 結尾切到一半的中文字不算錯
        return True
    except UnicodeDecodeError:
        return False


def sniff(path: Path, filename: str) -> str:
    """看檔頭判斷類型。副檔名只用來區分同一種容器（zip、OLE、純文字）裡的細類。"""
    with path.open("rb") as fh:
        head = fh.read(4096)
    ext = ext_of(filename)
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF":
        return {b"WEBP": "image/webp", b"WAVE": "audio/wav", b"AVI ": "video/x-msvideo"}.get(
            head[8:12], "application/octet-stream")
    if head[:2] == b"BM" and ext == "bmp":
        return "image/bmp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
            return "image/heic"
        if brand in (b"avif", b"avis"):
            return "image/avif"
        if brand in (b"M4A ", b"M4B ") or ext in ("m4a", "m4b"):
            return "audio/mp4"
        if brand == b"qt  ":
            return "video/quicktime"
        return "video/mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return {"weba": "audio/webm", "mkv": "video/x-matroska"}.get(ext, "video/webm")
    if head[:4] == b"OggS":
        return "video/ogg" if ext == "ogv" else "audio/ogg"
    if head[:4] == b"fLaC":
        return "audio/flac"
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0 and ext in ("mp3", "aac")):
        return "audio/aac" if ext == "aac" else "audio/mpeg"
    if head[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                for marker, mime in OOXML:
                    if marker in names:
                        return mime
                if "mimetype" in names and zf.getinfo("mimetype").file_size < 100:
                    declared = zf.read("mimetype").decode("ascii", "replace").strip()
                    if declared.startswith(("application/epub", "application/vnd.oasis")):
                        return declared
        except (zipfile.BadZipFile, OSError, KeyError):
            pass
        return "application/zip"
    if head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return OLE_EXT.get(ext, "application/x-ole-storage")
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return "application/x-7z-compressed"
    if head[:4] == b"Rar!":
        return "application/vnd.rar"
    if head[:2] == b"\x1f\x8b":
        return "application/gzip"
    if head.startswith(b"{\\rtf"):
        return "application/rtf"
    if _looks_text(head):
        low = head[:2048].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if ext in ("svg", "svgz") or low.startswith(b"<svg") or (low.startswith(b"<?xml") and b"<svg" in low):
            return "image/svg+xml"
        if ext in ("html", "htm", "shtml") or low.startswith((b"<!doctype html", b"<html", b"<script")):
            return "text/html"
        if ext in ("xhtml", "xht"):
            return "application/xhtml+xml"
        if ext in ("js", "mjs"):
            return "text/javascript"
        if ext in ("xml", "xsl", "xslt") or low.startswith(b"<?xml"):
            return "application/xml"
        return TEXT_EXT.get(ext, "text/plain")
    return "application/octet-stream"


def is_risky(mime: str, filename: str) -> bool:
    return mime in RISKY_MIME or ext_of(filename) in RISKY_EXT


def preview_of(mime: str, filename: str) -> str:
    """網頁怎麼預覽：image / pdf / audio / video / markdown / text / none。"""
    if is_risky(mime, filename):
        return "none"
    if mime in IMAGE_INLINE:
        return "image"
    if mime == "application/pdf":
        return "pdf"
    if mime.startswith("audio/"):
        return "audio"
    if mime.startswith("video/"):
        return "video"
    if mime == "text/markdown":
        return "markdown"
    if mime in ("text/plain", "text/csv", "application/json"):
        return "text"
    return "none"


def disposition(kind: str, name: str) -> str:
    """RFC 6266／5987：ASCII 備用名 + UTF-8 原檔名。"""
    name = re.sub(r"[\r\n\"\\/]", "_", name or "download")
    fallback = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip() or "download"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


def term_range(code: str) -> tuple[date, date]:
    """115-1 → 2026-08-01～2027-01-31；115-2 → 2027-02-01～2027-07-31（同 naming.term_for 的切法）。"""
    year, sem = code.split("-")
    y = int(year) + 1911
    return (date(y, 8, 1), date(y + 1, 1, 31)) if sem == "1" else (date(y + 1, 2, 1), date(y + 1, 7, 31))


def term_label(code: str) -> str:
    year, sem = code.split("-")
    return f"{year} 學年度第 {sem} 學期"


def _blank_to_none(v):
    return None if isinstance(v, str) and not v.strip() else v


def _tags(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        s = v.strip()
        if s.startswith("["):
            try:
                v = json.loads(s)
            except ValueError:
                raise ValueError("標籤格式錯誤")
        else:
            v = re.split(r"[,，、;；\n]", s)
    if not isinstance(v, list):
        raise ValueError("標籤要是清單")
    out: list[str] = []
    for t in v:
        t = str(t).strip()[:40]
        if t and t not in out:
            out.append(t)
    if len(out) > 30:
        raise ValueError("標籤最多 30 個")
    return out


# ── 輸入格式 ─────────────────────────────────────────────────────────
class TermIn(BaseModel):
    code: str = Field(max_length=10)
    name: str = Field(default="", max_length=80)
    start_date: date | None = None
    end_date: date | None = None
    week1_date: date | None = None

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = v.strip()
        if not TERM_RE.match(v):
            raise ValueError("學期代碼格式：115-1 或 115-2")
        return v


class TermPatch(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    start_date: date | None = None
    end_date: date | None = None
    week1_date: date | None = None
    archived: bool | None = None


class CourseIn(BaseModel):
    term_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=200)
    subject: str | None = Field(default=None, max_length=200)
    teacher: str = Field(default="", max_length=120)


class CoursePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    subject: str | None = Field(default=None, max_length=200)
    teacher: str | None = Field(default=None, max_length=120)
    archived: bool | None = None


class ItemMeta(BaseModel):
    """新增與修改共用。修改時只動有送的欄位；course_id 送 null = 移回收件匣。"""
    course_id: int | None = Field(default=None, gt=0)
    parent_item_id: int | None = Field(default=None, gt=0)
    kind: Kind = "other"
    title: str = Field(default="", max_length=300)
    week: int | None = Field(default=None, ge=0, le=60)
    date: Day | None = None
    tags: list[str] = Field(default_factory=list)
    description: str = Field(default="", max_length=10000)
    exam_date: Day | None = None
    origin_term: str | None = Field(default=None, max_length=20)

    @field_validator("course_id", "parent_item_id", "week", "date", "exam_date", "origin_term", mode="before")
    @classmethod
    def _blank(cls, v):
        return _blank_to_none(v)

    @field_validator("tags", mode="before")
    @classmethod
    def _tag_list(cls, v):
        return _tags(v)


# ── 串流上傳 ─────────────────────────────────────────────────────────
def _decode_name(b: bytes) -> str:
    """瀏覽器送 UTF-8；Windows 上的 curl 等工具可能送 Big5（cp950），再不行才用替代字元。"""
    for enc in ("utf-8", "cp950"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


class Upload:
    """一個 multipart 請求：文字欄位 + 最多一個檔案（已寫到暫存檔、算好 sha256）。"""

    def __init__(self) -> None:
        self.fields: dict[str, str] = {}
        self.filename: str | None = None
        self.tmp: Path | None = None
        self.sha = hashlib.sha256()
        self.size = 0

    def discard(self) -> None:
        if self.tmp:
            self.tmp.unlink(missing_ok=True)
            self.tmp = None


async def read_multipart(request: Request, tmp_dir: Path, limit: int) -> Upload:
    ctype, opts = parse_options_header(request.headers.get("content-type", ""))
    if ctype == b"application/x-www-form-urlencoded":       # 只有文字筆記、沒有檔案時也接受一般表單
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_TEXT_NOTE + 64 * 1024:
                raise HTTPException(413, "內容太長")
        up = Upload()
        up.fields = {k: v[-1] for k, v in parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True).items()}
        return up
    if ctype != b"multipart/form-data" or not opts.get(b"boundary"):
        raise HTTPException(415, "請用 multipart/form-data 上傳")
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > limit + 1024 * 1024:
        raise HTTPException(413, f"檔案超過上限 {limit // 1048576} MB")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    up = Upload()
    st: dict = {"headers": {}, "field": b"", "value": b"", "name": "", "is_file": False, "buf": bytearray(),
                "fh": None, "count": 0}

    def on_part_begin() -> None:
        st["headers"], st["buf"], st["is_file"] = {}, bytearray(), False
        st["count"] += 1
        if st["count"] > 40:
            raise HTTPException(422, "表單欄位太多")

    def on_header_field(data: bytes, start: int, end: int) -> None:
        st["field"] += data[start:end]

    def on_header_value(data: bytes, start: int, end: int) -> None:
        st["value"] += data[start:end]

    def on_header_end() -> None:
        st["headers"][st["field"].lower()] = st["value"]
        st["field"], st["value"] = b"", b""

    def on_headers_finished() -> None:
        _, disp = parse_options_header(st["headers"].get(b"content-disposition", b""))
        st["name"] = disp.get(b"name", b"").decode("utf-8", "replace")
        if b"filename" in disp:
            if up.tmp is not None:
                raise HTTPException(422, "一次只能上傳一個檔案")
            raw = _decode_name(disp[b"filename"])
            up.filename = re.split(r"[\\/]", raw)[-1].strip()[:255]
            fd, name = tempfile.mkstemp(dir=tmp_dir, prefix="up-")
            up.tmp = Path(name)
            st["fh"] = os.fdopen(fd, "wb")
            st["is_file"] = True

    def on_part_data(data: bytes, start: int, end: int) -> None:
        chunk = data[start:end]
        if st["is_file"]:
            up.size += len(chunk)
            if up.size > limit:
                raise HTTPException(413, f"檔案超過上限 {limit // 1048576} MB")
            up.sha.update(chunk)
            st["fh"].write(chunk)
        else:
            st["buf"] += chunk
            cap = MAX_TEXT_NOTE if st["name"] == "text" else MAX_FIELD
            if len(st["buf"]) > cap:
                raise HTTPException(413, f"欄位 {st['name']} 太長")

    def on_part_end() -> None:
        if st["is_file"]:
            st["fh"].close()
            st["fh"] = None
        else:
            up.fields[st["name"]] = st["buf"].decode("utf-8", "replace")

    parser = MultipartParser(opts[b"boundary"], {
        "on_part_begin": on_part_begin, "on_part_data": on_part_data, "on_part_end": on_part_end,
        "on_header_field": on_header_field, "on_header_value": on_header_value, "on_header_end": on_header_end,
        "on_headers_finished": on_headers_finished})
    try:
        async for chunk in request.stream():
            parser.write(chunk)
        parser.finalize()
    except BaseException as exc:
        if st["fh"]:
            st["fh"].close()
        up.discard()
        if isinstance(exc, HTTPException):
            raise
        if isinstance(exc, Exception):
            raise HTTPException(400, "上傳中斷或格式錯誤")
        raise
    if up.tmp is not None and (up.size == 0 and not up.filename):
        up.discard()      # 沒選檔案的空欄位
    return up


class _LearnPrefix:
    """學習資料庫的 ASGI 包裝：回應一律 no-store；/learn/api/... 改成 /api/...：網頁在 /learn/ 底下用相對路徑 ./api/v1/library 呼叫。

    這樣不論 NPM 把 /learn/ 整段轉給容器的 /learn/、或掛在 /voxlink/learn/ 底下，API 都找得到。
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and scope.get("path", "").startswith("/learn/api/"):
            scope = dict(scope)
            scope["path"] = scope["path"][len("/learn"):]
            raw = scope.get("raw_path")
            if raw and raw.startswith(b"/learn/api/"):
                scope["raw_path"] = raw[len(b"/learn"):]
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/v1/library"):
            await self.app(scope, receive, send)
            return

        async def no_store(message):
            # 個人資料不准快取（docs/資安檢查.md：共用電腦登出後按上一頁不能看到）
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                message = {**message, "headers": headers + [(b"cache-control", b"private, no-store")]}
            await send(message)

        await self.app(scope, receive, no_store)


def register(app, ctx) -> None:
    cfg = ctx.cfg
    Owner, DB = ctx.Owner, ctx.DB
    store_dir = cfg.library_dir
    store_dir.mkdir(parents=True, exist_ok=True)
    limit = cfg.library_max_mb * 1024 * 1024
    sync_lock = threading.Lock()
    synced: dict[int, tuple] = {}         # owner_id → (最大快照 id, 錄音標記)；沒變就不重掃
    synced_snap: dict[int, int] = {}      # owner_id → 已處理到的快照 id

    app.add_middleware(_LearnPrefix)
    r = APIRouter(prefix="/api/v1/library", tags=["學習資料庫"])

    def today() -> date:
        return ctx.local(utcnow()).date()

    def utc_midnight(d: date) -> datetime:
        return ctx.as_utc(datetime.combine(d, time()))

    def names_of(c: LibCourse) -> list[str]:
        return [n for n in dict.fromkeys([c.name, c.origin_name]) if n]

    # ── 學期、課程自動建立 ────────────────────────────────────────────
    def sync_catalog(s, owner_id: int) -> None:
        """從課表快照（含 EEClass）與 VoxLink 錄音的學期、課名，補建 lib_terms、lib_courses。

        每學期只看「最新一份含該學期課程的快照」；已存在的不動（使用者改名、封存都保留）。
        """
        with sync_lock:
            max_snap = s.scalar(select(func.max(CourseSnapshot.id)).where(CourseSnapshot.owner_id == owner_id)) or 0
            rec_mark = tuple(s.execute(select(func.count(), func.max(Recording.updated_at)).where(
                Recording.owner_id == owner_id, Recording.deleted_at.is_(None))).one())
            key = (max_snap, rec_mark, today())
            if synced.get(owner_id) == key:
                return
            terms = {t.code: t for t in s.scalars(select(LibTerm).where(LibTerm.owner_id == owner_id))}
            courses: dict[tuple[int, str], LibCourse] = {}
            for c in s.scalars(select(LibCourse).where(LibCourse.owner_id == owner_id)):
                for n in names_of(c):
                    courses.setdefault((c.term_id, n), c)

            def term(code: str, week1: date | None = None) -> LibTerm:
                t = terms.get(code)
                if t is None:
                    start, end = term_range(code)
                    t = LibTerm(owner_id=owner_id, code=code, name=term_label(code), start_date=start, end_date=end)
                    s.add(t)
                    s.flush()
                    terms[code] = t
                if week1 and not t.week1_date:
                    t.week1_date = week1
                return t

            def course(t: LibTerm, name: str, meta: dict | None = None) -> None:
                name = name.strip()[:200]
                if not name:
                    return
                c = courses.get((t.id, name))
                meta = meta or {}
                if c is None:
                    c = LibCourse(owner_id=owner_id, term_id=t.id, name=name, origin_name=name, subject=name,
                                  eeclass_id=meta.get("id") or None, teacher=meta.get("teacher", ""))
                    s.add(c)
                    s.flush()
                    courses[(t.id, name)] = c
                else:
                    if meta.get("id") and not c.eeclass_id:
                        c.eeclass_id = meta["id"]
                    if meta.get("teacher") and not c.teacher:
                        c.teacher = meta["teacher"]

            term(term_for(ctx.local(utcnow())))
            last = synced_snap.get(owner_id, 0)
            week1_start = func.min(CourseEvent.start).filter(CourseEvent.week == 1)
            rows = s.execute(select(CourseEvent.snapshot_id, CourseEvent.course_name, func.min(CourseEvent.start),
                                    week1_start)
                             .join(CourseSnapshot, CourseSnapshot.id == CourseEvent.snapshot_id)
                             .where(CourseSnapshot.owner_id == owner_id, CourseEvent.snapshot_id > last)
                             .group_by(CourseEvent.snapshot_id, CourseEvent.course_name)).all()
            by_term: dict[str, dict[int, dict[str, date | None]]] = {}
            for sid, name, first, w1 in rows:
                code = term_for(ctx.local(first))
                by_term.setdefault(code, {}).setdefault(sid, {})[name] = ctx.local(w1).date() if w1 else None
            meta: dict[int, dict[str, dict]] = {}
            for snap in s.scalars(select(CourseSnapshot).where(CourseSnapshot.owner_id == owner_id,
                                                               CourseSnapshot.id > last,
                                                               CourseSnapshot.source == "eeclass")):
                for c in (snap.payload or {}).get("courses", []):
                    if not c.get("name"):
                        continue
                    meta.setdefault(snap.id, {})[c["name"]] = c
                    if TERM_RE.match(c.get("term") or ""):
                        by_term.setdefault(c["term"], {}).setdefault(snap.id, {}).setdefault(c["name"], None)
            for code, snaps in by_term.items():
                if not TERM_RE.match(code):
                    continue
                sid = max(snaps)
                firsts = [d for d in snaps[sid].values() if d]
                week1 = min(firsts) - timedelta(days=min(firsts).weekday()) if firsts else None
                t = term(code, week1)
                for name in snaps[sid]:
                    course(t, name, meta.get(sid, {}).get(name))

            for code, cname in s.execute(select(Recording.term, Recording.course_name).where(
                    Recording.owner_id == owner_id, Recording.deleted_at.is_(None)).distinct()):
                if code and TERM_RE.match(code):
                    t = term(code)
                    if cname:
                        course(t, cname)
            try:
                s.commit()
            except IntegrityError:
                s.rollback()
                return
            synced[owner_id], synced_snap[owner_id] = key, max_snap

    def current_term(terms: list[LibTerm]) -> LibTerm | None:
        d = today()
        live = [t for t in terms if not t.archived]
        for t in live:
            if t.start_date <= d <= (t.end_date or term_range(t.code)[1]):
                return t
        code = term_for(ctx.local(utcnow()))
        return next((t for t in terms if t.code == code), None) or (max(live or terms, key=lambda t: t.start_date)
                                                                     if terms else None)

    # ── 共用查詢 ─────────────────────────────────────────────────────
    def get_term(s, owner_id: int, term_id: int) -> LibTerm:
        t = s.get(LibTerm, term_id)
        if not t or t.owner_id != owner_id:
            raise HTTPException(404, "找不到學期")
        return t

    def get_course(s, owner_id: int, course_id: int) -> LibCourse:
        c = s.get(LibCourse, course_id)
        if not c or c.owner_id != owner_id:
            raise HTTPException(404, "找不到課程")
        return c

    def get_item(s, owner_id: int, item_id: int) -> LibItem:
        it = s.get(LibItem, item_id)
        if not it or it.owner_id != owner_id or it.deleted_at:
            raise HTTPException(404, "找不到資料")
        return it

    def get_version(s, item: LibItem, version: int | None = None) -> LibVersion:
        v = s.scalars(select(LibVersion).where(LibVersion.item_id == item.id,
                                               LibVersion.version == (version or item.current_version))).first()
        if not v:
            raise HTTPException(404, "找不到這個版本")
        return v

    def derive_week(s, owner_id: int, course: LibCourse | None, day: date | None) -> int | None:
        """依日期推算週次：當天那堂課的週次 → 前 6 天內最近一堂 → 學期第 1 週起算。"""
        if course is None or day is None:
            return None
        rows = s.execute(select(CourseEvent, CourseSnapshot.id)
                         .join(CourseSnapshot, CourseSnapshot.id == CourseEvent.snapshot_id)
                         .where(CourseSnapshot.owner_id == owner_id, CourseEvent.course_name.in_(names_of(course)),
                                CourseEvent.week.is_not(None),
                                CourseEvent.start >= utc_midnight(day - timedelta(days=6)),
                                CourseEvent.start < utc_midnight(day + timedelta(days=1)))
                         .order_by(CourseSnapshot.id.desc(), CourseEvent.start.desc())).all()
        if rows:
            newest = rows[0][1]
            events = [e for e, sid in rows if sid == newest]
            same = [e for e in events if ctx.local(e.start).date() == day]
            return (same or events)[0].week
        t = s.get(LibTerm, course.term_id)
        if t and t.week1_date and day >= t.week1_date:
            w = (day - t.week1_date).days // 7 + 1
            return w if w <= 25 else None
        return None

    def suggestions(s, owner_id: int, item: LibItem, filename: str) -> list[dict]:
        """收件匣資料建議放哪門課：檔名／標題含課名或科目，或那天有上這門課。"""
        sync_catalog(s, owner_id)
        terms = {t.id: t for t in s.scalars(select(LibTerm).where(LibTerm.owner_id == owner_id))}
        courses = [c for c in s.scalars(select(LibCourse).where(LibCourse.owner_id == owner_id,
                                                                 LibCourse.archived.is_(False)))]
        out: dict[int, dict] = {}
        text = f"{item.title} {filename}".lower()
        day = item.date or item.exam_date
        day_code = term_for(datetime.combine(day, time())) if day else None
        for c in courses:
            keys = [k.lower() for k in names_of(c) + [c.subject or ""] if k and len(k) >= 2]
            if any(k in text for k in keys):
                same_term = terms[c.term_id].code == day_code
                if c.id not in out:
                    out[c.id] = {"course_id": c.id, "name": c.name, "term": terms[c.term_id].code,
                                 "reason": "檔名含課名", "score": 2 + (1 if same_term else 0)}
        if day:
            evs = s.execute(select(CourseEvent.course_name)
                            .join(CourseSnapshot, CourseSnapshot.id == CourseEvent.snapshot_id)
                            .where(CourseSnapshot.owner_id == owner_id, CourseEvent.cancelled.is_(False),
                                   CourseEvent.start >= utc_midnight(day),
                                   CourseEvent.start < utc_midnight(day + timedelta(days=1)))).scalars().all()
            for c in courses:
                if terms[c.term_id].code == day_code and set(names_of(c)) & set(evs):
                    if c.id in out:
                        out[c.id]["score"] += 2
                        out[c.id]["reason"] += "、當天有課"
                    else:
                        out[c.id] = {"course_id": c.id, "name": c.name, "term": day_code, "reason": "當天有課",
                                     "score": 2}
        return sorted(out.values(), key=lambda x: -x["score"])[:5]

    # ── 輸出 ─────────────────────────────────────────────────────────
    def term_out(t: LibTerm, cur: LibTerm | None = None) -> dict:
        return {"id": t.id, "code": t.code, "name": t.name or term_label(t.code),
                "start_date": t.start_date.isoformat(), "end_date": t.end_date.isoformat() if t.end_date else None,
                "week1_date": t.week1_date.isoformat() if t.week1_date else None, "archived": t.archived,
                "current": bool(cur and cur.id == t.id)}

    def course_out(c: LibCourse, t: LibTerm | None = None) -> dict:
        return {"id": c.id, "term_id": c.term_id, "term": t.code if t else None, "name": c.name,
                "origin_name": c.origin_name, "subject": c.subject, "teacher": c.teacher,
                "eeclass_id": c.eeclass_id, "archived": c.archived}

    def version_out(item_id: int, v: LibVersion) -> dict:
        return {"version": v.version, "sha256": v.sha256, "size": v.size, "mime": v.mime,
                "original_filename": v.original_filename, "note": v.note,
                "created_at": ctx.iso_local(v.created_at), "preview": preview_of(v.mime, v.original_filename),
                "risky": is_risky(v.mime, v.original_filename), "typed": v.text_content is not None
                and v.mime == "text/markdown" and v.original_filename.endswith(".md"),
                "download": f"items/{item_id}/versions/{v.version}/download"}

    def items_out(s, owner_id: int, items: list[LibItem]) -> list[dict]:
        if not items:
            return []
        courses = {c.id: c for c in s.scalars(select(LibCourse).where(LibCourse.owner_id == owner_id))}
        terms = {t.id: t for t in s.scalars(select(LibTerm).where(LibTerm.owner_id == owner_id))}
        ids = [it.id for it in items]
        versions = {v.item_id: v for v in s.scalars(
            select(LibVersion).join(LibItem, LibItem.id == LibVersion.item_id)
            .where(LibVersion.item_id.in_(ids), LibVersion.version == LibItem.current_version))}
        out = []
        for it in items:
            c = courses.get(it.course_id) if it.course_id else None
            t = terms.get(c.term_id) if c else None
            v = versions.get(it.id)
            out.append({"id": it.id, "kind": it.kind, "kind_label": KINDS.get(it.kind, it.kind), "title": it.title,
                        "course_id": it.course_id, "course_name": c.name if c else None,
                        "subject": c.subject if c else None, "term_id": t.id if t else None,
                        "term": t.code if t else None, "week": it.week, "week_auto": it.week_auto,
                        "date": it.date.isoformat() if it.date else None, "tags": it.tags or [],
                        "description": it.description,
                        "exam_date": it.exam_date.isoformat() if it.exam_date else None,
                        "origin_term": it.origin_term, "parent_item_id": it.parent_item_id,
                        "current_version": it.current_version, "created_at": ctx.iso_local(it.created_at),
                        "updated_at": ctx.iso_local(it.updated_at),
                        "file": version_out(it.id, v) if v else None})
        return out

    def recording_out(rec: Recording) -> dict:
        title = " ".join(x for x in [rec.course_name, f"第 {rec.week} 週" if rec.week else "", rec.topic] if x)
        links = {"transcript": f"recordings/{rec.id}/transcript?format=md"} if rec.transcript_version else {}
        if rec.audio_path:
            links["audio"] = f"recordings/{rec.id}/audio"
        return {"type": "recording", "readonly": True, "id": rec.id, "title": title or rec.original_filename,
                "recorded_at": ctx.iso_local(rec.recorded_at), "term": rec.term, "course_name": rec.course_name,
                "week": rec.week, "topic": rec.topic, "status": rec.status, "duration_s": rec.duration_s,
                "transcript_version": rec.transcript_version, "links": links}

    def recordings_for(s, owner_id: int, course: LibCourse, t: LibTerm) -> list[Recording]:
        return list(s.scalars(select(Recording).where(
            Recording.owner_id == owner_id, Recording.deleted_at.is_(None), Recording.term == t.code,
            Recording.course_name.in_(names_of(course))).order_by(Recording.recorded_at)))

    # ── 檔案存放 ─────────────────────────────────────────────────────
    def store_upload(up: Upload) -> tuple[str, int, str, str]:
        """暫存檔 → 內容定址的位置。回 (sha, size, mime, storage_key)。同內容已存在就丟掉暫存檔。"""
        sha = up.sha.hexdigest()
        mime = sniff(up.tmp, up.filename or "")
        key = f"{sha[:2]}/{sha}"
        dest = store_dir / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            up.discard()
        else:
            os.replace(up.tmp, dest)
            up.tmp = None
        return sha, up.size, mime, key

    def store_bytes(data: bytes) -> tuple[str, str]:
        sha = hashlib.sha256(data).hexdigest()
        key = f"{sha[:2]}/{sha}"
        dest = store_dir / key
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(dir=dest.parent, prefix="up-")
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(name, dest)
        return sha, key

    def make_version(item: LibItem, up: Upload, note: str) -> LibVersion:
        """從上傳內容做出一個版本（還沒加進 session）。檔案或文字 text 二選一。"""
        text = up.fields.get("text")
        if up.tmp is not None:
            sha, size, mime, key = store_upload(up)
            fname = up.filename or "file"
            content = None
            if size <= TEXT_INDEX_MAX and preview_of(mime, fname) in ("markdown", "text"):
                content = (store_dir / key).read_bytes().decode("utf-8", "replace")
        elif text is not None and text.strip():
            data = text.encode("utf-8")
            if len(data) > limit:
                raise HTTPException(413, f"內容超過上限 {cfg.library_max_mb} MB")
            sha, key = store_bytes(data)
            size, mime, content = len(data), "text/markdown", text
            fname = (re.sub(r'[\\/:*?"<>|\r\n]', "-", item.title).strip() or "筆記")[:240] + ".md"
        else:
            raise HTTPException(422, "請選擇檔案或輸入筆記內容")
        return LibVersion(item_id=item.id, version=item.current_version + 1, sha256=sha, size=size, mime=mime,
                          original_filename=fname[:255], storage_key=key, text_content=content, note=note[:500])

    def duplicates(s, owner_id: int, sha: str, item_id: int) -> list[dict]:
        rows = s.execute(select(LibItem.id, LibItem.title).join(LibVersion, LibVersion.item_id == LibItem.id)
                         .where(LibItem.owner_id == owner_id, LibItem.deleted_at.is_(None), LibItem.id != item_id,
                                LibVersion.sha256 == sha).distinct().limit(5)).all()
        return [{"item_id": i, "title": t} for i, t in rows]

    def where_text(s, owner_id: int, item: LibItem) -> str:
        if not item.course_id:
            return "收件匣"
        c = s.get(LibCourse, item.course_id)
        t = s.get(LibTerm, c.term_id)
        parts = [t.code, c.name, f"第 {item.week} 週" if item.week else "", KINDS.get(item.kind, "")]
        return " › ".join(p for p in parts if p)

    def apply_meta(s, owner_id: int, item: LibItem, meta: ItemMeta, fields: set[str]) -> None:
        if "course_id" in fields:
            if meta.course_id is not None:
                get_course(s, owner_id, meta.course_id)
            item.course_id = meta.course_id
        if "parent_item_id" in fields:
            if meta.parent_item_id is not None:
                if meta.parent_item_id == item.id:
                    raise HTTPException(422, "不能把自己設成題目")
                get_item(s, owner_id, meta.parent_item_id)
            item.parent_item_id = meta.parent_item_id
        for name in ("kind", "date", "tags", "exam_date", "origin_term"):
            if name in fields:
                setattr(item, name, getattr(meta, name))
        if "title" in fields and meta.title.strip():
            item.title = meta.title.strip()
        if "description" in fields:
            item.description = meta.description
        if "week" in fields:
            item.week, item.week_auto = meta.week, False
        # 有日期沒週次（或週次原本就是推算的）→ 依課表重算
        if (item.week is None or item.week_auto) and ({"date", "exam_date", "course_id"} & fields):
            w = derive_week(s, owner_id, s.get(LibCourse, item.course_id) if item.course_id else None,
                            item.date or item.exam_date)
            item.week, item.week_auto = (w, True) if w else (item.week if not item.week_auto else None, False)

    def parse_meta(fields: dict[str, str]) -> tuple[ItemMeta, set[str]]:
        known = {k: v for k, v in fields.items() if k in ItemMeta.model_fields}
        try:
            meta = ItemMeta.model_validate(known)
        except ValidationError as exc:
            raise HTTPException(422, "；".join(f"{'.'.join(map(str, e['loc']))}：{e['msg']}" for e in exc.errors()))
        return meta, set(known)

    def file_response(v: LibVersion, inline: bool) -> FileResponse:
        path = store_dir / v.storage_key
        if not path.is_file():
            raise HTTPException(410, "檔案不在儲存區（可能還沒從備份還原）")
        pv = preview_of(v.mime, v.original_filename)
        risky = is_risky(v.mime, v.original_filename)
        show = inline and not risky and pv != "none"
        media = "application/octet-stream" if risky else v.mime
        if show and pv in ("markdown", "text"):
            media = "text/plain; charset=utf-8"
        headers = {"Content-Disposition": disposition("inline" if show else "attachment",
                                                      v.original_filename or f"file-{v.sha256[:8]}"),
                   "X-Content-Type-Options": "nosniff"}
        if not (show and pv == "pdf"):
            headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return FileResponse(path, media_type=media, headers=headers)

    # ── 學期 ─────────────────────────────────────────────────────────
    @r.get("/terms")
    def list_terms(owner_id: Owner, s: DB):
        sync_catalog(s, owner_id)
        terms = list(s.scalars(select(LibTerm).where(LibTerm.owner_id == owner_id).order_by(LibTerm.start_date.desc())))
        cur = current_term(terms)
        return {"terms": [term_out(t, cur) for t in terms], "current_term_id": cur.id if cur else None}

    @r.post("/terms", status_code=201)
    def create_term(body: TermIn, owner_id: Owner, s: DB):
        if s.scalars(select(LibTerm).where(LibTerm.owner_id == owner_id, LibTerm.code == body.code)).first():
            raise HTTPException(409, f"學期 {body.code} 已存在")
        start, end = term_range(body.code)
        t = LibTerm(owner_id=owner_id, code=body.code, name=body.name.strip() or term_label(body.code),
                    start_date=body.start_date or start, end_date=body.end_date or end, week1_date=body.week1_date)
        s.add(t)
        s.commit()
        return term_out(t)

    @r.patch("/terms/{term_id}")
    def patch_term(term_id: int, body: TermPatch, owner_id: Owner, s: DB):
        t = get_term(s, owner_id, term_id)
        f = body.model_fields_set
        if "name" in f and body.name is not None:
            t.name = body.name.strip() or term_label(t.code)
        if "start_date" in f and body.start_date:
            t.start_date = body.start_date
        for name in ("end_date", "week1_date"):
            if name in f:
                setattr(t, name, getattr(body, name))
        if "archived" in f and body.archived is not None:
            t.archived = body.archived
        s.commit()
        return term_out(t)

    # ── 課程 ─────────────────────────────────────────────────────────
    @r.get("/courses")
    def list_courses(owner_id: Owner, s: DB, term_id: int | None = None, include_archived: bool = False):
        sync_catalog(s, owner_id)
        q = select(LibCourse).where(LibCourse.owner_id == owner_id)
        if term_id:
            q = q.where(LibCourse.term_id == term_id)
        if not include_archived:
            q = q.where(LibCourse.archived.is_(False))
        terms = {t.id: t for t in s.scalars(select(LibTerm).where(LibTerm.owner_id == owner_id))}
        rows = sorted(s.scalars(q), key=lambda c: (-terms[c.term_id].start_date.toordinal(), c.name))
        return {"courses": [course_out(c, terms[c.term_id]) for c in rows]}

    @r.post("/courses", status_code=201)
    def create_course(body: CourseIn, owner_id: Owner, s: DB):
        t = get_term(s, owner_id, body.term_id)
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "請輸入課程名稱")
        c = LibCourse(owner_id=owner_id, term_id=t.id, name=name, origin_name=name,
                      subject=(body.subject or "").strip() or name, teacher=body.teacher.strip())
        s.add(c)
        s.commit()
        return course_out(c, t)

    @r.patch("/courses/{course_id}")
    def patch_course(course_id: int, body: CoursePatch, owner_id: Owner, s: DB):
        c = get_course(s, owner_id, course_id)
        f = body.model_fields_set
        if "name" in f and body.name and body.name.strip():
            c.name = body.name.strip()
        if "subject" in f:
            c.subject = (body.subject or "").strip() or None
        if "teacher" in f and body.teacher is not None:
            c.teacher = body.teacher.strip()
        if "archived" in f and body.archived is not None:
            c.archived = body.archived
        s.commit()
        return course_out(c, s.get(LibTerm, c.term_id))

    @r.get("/courses/{course_id}/weeks")
    def course_weeks(course_id: int, owner_id: Owner, s: DB):
        """週次時間軸：每週的上課日、主題、資料，加上同週的 VoxLink 錄音（唯讀）。"""
        c = get_course(s, owner_id, course_id)
        t = s.get(LibTerm, c.term_id)
        items = list(s.scalars(select(LibItem).where(LibItem.owner_id == owner_id, LibItem.course_id == c.id,
                                                     LibItem.deleted_at.is_(None))
                               .order_by(LibItem.date, LibItem.created_at)))
        recs = recordings_for(s, owner_id, c, t)
        lo, hi = t.start_date, t.end_date or term_range(t.code)[1]
        ev_rows = s.execute(select(CourseEvent, CourseSnapshot.id)
                            .join(CourseSnapshot, CourseSnapshot.id == CourseEvent.snapshot_id)
                            .where(CourseSnapshot.owner_id == owner_id, CourseEvent.course_name.in_(names_of(c)),
                                   CourseEvent.start >= utc_midnight(lo),
                                   CourseEvent.start < utc_midnight(hi + timedelta(days=1)))
                            .order_by(CourseSnapshot.id.desc(), CourseEvent.start)).all()
        events = [e for e, sid in ev_rows if sid == ev_rows[0][1]] if ev_rows else []
        last = max([18] + [x.week or 0 for x in items] + [x.week or 0 for x in recs] + [e.week or 0 for e in events])
        weeks = {n: {"week": n, "sessions": [], "items": [], "recordings": []} for n in range(1, last + 1)}
        for e in events:
            if e.week in weeks:
                weeks[e.week]["sessions"].append({"date": ctx.local(e.start).date().isoformat(), "topic": e.topic,
                                                  "cancelled": bool(e.cancelled), "note": e.note or ""})
        packed = dict(zip([x.id for x in items], items_out(s, owner_id, items)))
        unscheduled = []
        for it in items:
            (weeks[it.week]["items"] if it.week in weeks else unscheduled).append(packed[it.id])
        loose_recs = []
        for rec in recs:
            (weeks[rec.week]["recordings"] if rec.week in weeks else loose_recs).append(recording_out(rec))
        return {"course": course_out(c, t), "term": term_out(t), "weeks": list(weeks.values()),
                "unscheduled": unscheduled, "unscheduled_recordings": loose_recs}

    # ── 樹狀總覽 ─────────────────────────────────────────────────────
    @r.get("/tree")
    def tree(owner_id: Owner, s: DB, term_id: int | None = None, include_archived: bool = False):
        """網頁左欄：學期 → 課程（各類資料數、每週數量、錄音數）＋收件匣數量。"""
        sync_catalog(s, owner_id)
        terms = list(s.scalars(select(LibTerm).where(LibTerm.owner_id == owner_id).order_by(LibTerm.start_date.desc())))
        cur = current_term(terms)
        t = get_term(s, owner_id, term_id) if term_id else cur
        inbox = s.scalar(select(func.count()).select_from(LibItem).where(
            LibItem.owner_id == owner_id, LibItem.course_id.is_(None), LibItem.deleted_at.is_(None))) or 0
        result = {"terms": [term_out(x, cur) for x in terms], "current_term_id": cur.id if cur else None,
                  "term": term_out(t, cur) if t else None, "courses": [], "inbox": inbox,
                  "max_upload_mb": cfg.library_max_mb, "kinds": KINDS}
        if not t:
            return result
        q = select(LibCourse).where(LibCourse.owner_id == owner_id, LibCourse.term_id == t.id)
        if not include_archived:
            q = q.where(LibCourse.archived.is_(False))
        courses = sorted(s.scalars(q), key=lambda c: c.name)
        ids = [c.id for c in courses]
        alive = (LibItem.owner_id == owner_id, LibItem.deleted_at.is_(None), LibItem.course_id.in_(ids))
        kinds: dict[int, dict] = {}
        for cid, kind, n in s.execute(select(LibItem.course_id, LibItem.kind, func.count()).where(*alive)
                                      .group_by(LibItem.course_id, LibItem.kind)):
            kinds.setdefault(cid, {})[kind] = n
        weeks: dict[int, dict] = {}
        for cid, week, n in s.execute(select(LibItem.course_id, LibItem.week, func.count()).where(*alive)
                                      .group_by(LibItem.course_id, LibItem.week)):
            if week is not None:
                weeks.setdefault(cid, {})[week] = n
        recs: dict[str, int] = dict(s.execute(select(Recording.course_name, func.count()).where(
            Recording.owner_id == owner_id, Recording.deleted_at.is_(None), Recording.term == t.code)
            .group_by(Recording.course_name)).all())
        for c in courses:
            k = kinds.get(c.id, {})
            result["courses"].append({**course_out(c, t), "counts": k, "total": sum(k.values()),
                                      "weeks": weeks.get(c.id, {}),
                                      "recordings": sum(recs.get(n, 0) for n in names_of(c))})
        return result

    # ── 資料 ─────────────────────────────────────────────────────────
    @r.get("/items")
    def list_items(owner_id: Owner, s: DB, term_id: int | None = None, term: str | None = Query(None, max_length=10),
                   course_id: int | None = None, inbox: bool = False, subject: str | None = Query(None, max_length=200),
                   kind: str | None = Query(None, max_length=200), week: int | None = Query(None, ge=0, le=60),
                   q: str | None = Query(None, max_length=200), limit: int = Query(200, ge=1, le=500),
                   offset: int = Query(0, ge=0)):
        query = select(LibItem).where(LibItem.owner_id == owner_id, LibItem.deleted_at.is_(None))
        if inbox:
            query = query.where(LibItem.course_id.is_(None))
        if course_id:
            query = query.where(LibItem.course_id == course_id)
        if term_id or term or subject:
            sub = select(LibCourse.id).join(LibTerm, LibTerm.id == LibCourse.term_id).where(
                LibCourse.owner_id == owner_id)
            if term_id:
                sub = sub.where(LibCourse.term_id == term_id)
            if term:
                sub = sub.where(LibTerm.code == term)
            if subject:
                sub = sub.where(LibCourse.subject == subject)
            query = query.where(LibItem.course_id.in_(sub))
        if kind:
            wanted = [k for k in kind.split(",") if k in KINDS]
            query = query.where(LibItem.kind.in_(wanted))
        if week is not None:
            query = query.where(LibItem.week == week)
        if q and q.strip():
            like = "%" + re.sub(r"([\\%_])", r"\\\1", q.strip()) + "%"
            query = query.where(or_(
                LibItem.title.ilike(like, escape="\\"), LibItem.description.ilike(like, escape="\\"),
                cast(LibItem.tags, String).ilike(like, escape="\\"),
                exists(select(LibVersion.id).where(LibVersion.item_id == LibItem.id, or_(
                    LibVersion.text_content.ilike(like, escape="\\"),
                    LibVersion.original_filename.ilike(like, escape="\\"))))))
        total = s.scalar(select(func.count()).select_from(query.subquery()))
        rows = list(s.scalars(query.order_by(LibItem.date.is_(None), LibItem.date.desc(), LibItem.updated_at.desc())
                              .limit(limit).offset(offset)))
        return {"items": items_out(s, owner_id, rows), "total": total}

    @r.post("/items", status_code=201)
    async def create_item(request: Request, owner_id: Owner, s: DB):
        """multipart：file（一個檔案）或 text（Markdown 筆記），加上 ItemMeta 欄位與 note（版本說明）。"""
        up = await read_multipart(request, store_dir / "tmp", limit)
        try:
            meta, fields = parse_meta(up.fields)
            title = meta.title.strip() or (re.sub(r"\.[A-Za-z0-9]{1,8}$", "", up.filename or "") if up.tmp else "")
            item = LibItem(owner_id=owner_id, kind=meta.kind, title=(title or "未命名筆記")[:300])
            s.add(item)
            s.flush()
            apply_meta(s, owner_id, item, meta, fields - {"title"})
            v = make_version(item, up, up.fields.get("note", ""))
            s.add(v)
            item.current_version = v.version
            s.commit()
        except BaseException:
            s.rollback()
            raise
        finally:
            up.discard()
        out = items_out(s, owner_id, [item])[0]
        return {"item": out, "version": version_out(item.id, v), "duplicates": duplicates(s, owner_id, v.sha256, item.id),
                "suggestions": suggestions(s, owner_id, item, v.original_filename) if not item.course_id else [],
                "message": f"已存入 {where_text(s, owner_id, item)}（第 {v.version} 版）"}

    @r.get("/items/{item_id}")
    def get_item_detail(item_id: int, owner_id: Owner, s: DB):
        it = get_item(s, owner_id, item_id)
        out = items_out(s, owner_id, [it])[0]
        v = get_version(s, it) if it.current_version else None
        out["text_content"] = v.text_content if v else None
        kids = list(s.scalars(select(LibItem).where(LibItem.owner_id == owner_id, LibItem.parent_item_id == it.id,
                                                    LibItem.deleted_at.is_(None))))
        out["children"] = items_out(s, owner_id, kids)
        parent = s.get(LibItem, it.parent_item_id) if it.parent_item_id else None
        out["parent"] = ({"id": parent.id, "title": parent.title, "kind": parent.kind}
                         if parent and parent.owner_id == owner_id and not parent.deleted_at else None)
        out["suggestions"] = suggestions(s, owner_id, it, v.original_filename if v else "") if not it.course_id else []
        out["where"] = where_text(s, owner_id, it)
        return out

    @r.patch("/items/{item_id}")
    def patch_item(item_id: int, body: ItemMeta, owner_id: Owner, s: DB):
        it = get_item(s, owner_id, item_id)
        apply_meta(s, owner_id, it, body, set(body.model_fields_set))
        it.updated_at = utcnow()
        s.commit()
        return {**items_out(s, owner_id, [it])[0], "where": where_text(s, owner_id, it)}

    @r.delete("/items/{item_id}", status_code=204)
    def delete_item(item_id: int, owner_id: Owner, s: DB):
        it = get_item(s, owner_id, item_id)
        it.deleted_at = utcnow()      # 軟刪除：版本與檔案都留著
        s.commit()
        return Response(status_code=204)

    @r.get("/items/{item_id}/versions")
    def list_versions(item_id: int, owner_id: Owner, s: DB):
        it = get_item(s, owner_id, item_id)
        rows = s.scalars(select(LibVersion).where(LibVersion.item_id == it.id).order_by(LibVersion.version.desc()))
        return {"item_id": it.id, "current_version": it.current_version,
                "versions": [version_out(it.id, v) for v in rows]}

    @r.post("/items/{item_id}/versions", status_code=201)
    async def upload_version(item_id: int, request: Request, response: Response, owner_id: Owner, s: DB):
        """上傳新版（file 或 text）。內容和目前版本一樣就不新增版本，回 200 unchanged。"""
        it = get_item(s, owner_id, item_id)
        up = await read_multipart(request, store_dir / "tmp", limit)
        try:
            current = get_version(s, it) if it.current_version else None
            pending = up.sha.hexdigest() if up.tmp is not None else (
                hashlib.sha256(up.fields.get("text", "").encode("utf-8")).hexdigest() if up.fields.get("text") else "")
            if current and pending == current.sha256:
                response.status_code = 200
                return {"unchanged": True, "item": items_out(s, owner_id, [it])[0],
                        "message": f"內容和第 {current.version} 版相同，沒有新增版本"}
            v = make_version(it, up, up.fields.get("note", ""))
            s.add(v)
            it.current_version, it.updated_at = v.version, utcnow()
            s.commit()
        except BaseException:
            s.rollback()
            raise
        finally:
            up.discard()
        return {"unchanged": False, "item": items_out(s, owner_id, [it])[0], "version": version_out(it.id, v),
                "message": f"已更新為第 {v.version} 版（{where_text(s, owner_id, it)}）"}

    @r.get("/items/{item_id}/download")
    def download_current(item_id: int, owner_id: Owner, s: DB, inline: bool = False):
        it = get_item(s, owner_id, item_id)
        return file_response(get_version(s, it), inline)

    @r.get("/items/{item_id}/versions/{version}/download")
    def download_version(item_id: int, version: int, owner_id: Owner, s: DB, inline: bool = False):
        it = get_item(s, owner_id, item_id)
        return file_response(get_version(s, it, version), inline)

    # ── 各科考古題（跨學期）────────────────────────────────────────────
    @r.get("/subjects")
    def list_subjects(owner_id: Owner, s: DB):
        sync_catalog(s, owner_id)
        terms = {t.id: t for t in s.scalars(select(LibTerm).where(LibTerm.owner_id == owner_id))}
        counts = dict(s.execute(select(LibCourse.subject, func.count(LibItem.id))
                                .join(LibItem, LibItem.course_id == LibCourse.id)
                                .where(LibCourse.owner_id == owner_id, LibItem.deleted_at.is_(None),
                                       LibItem.kind.in_(("past_exam", "solution")))
                                .group_by(LibCourse.subject)).all())
        subjects: dict[str, dict] = {}
        for c in s.scalars(select(LibCourse).where(LibCourse.owner_id == owner_id, LibCourse.subject.is_not(None))):
            e = subjects.setdefault(c.subject, {"subject": c.subject, "terms": [], "course_ids": [],
                                                "past_exams": counts.get(c.subject, 0)})
            e["course_ids"].append(c.id)
            if terms[c.term_id].code not in e["terms"]:
                e["terms"].append(terms[c.term_id].code)
        for e in subjects.values():
            e["terms"].sort(reverse=True)
        return {"subjects": sorted(subjects.values(), key=lambda e: (-e["past_exams"], e["subject"]))}

    @r.get("/subjects/{subject}/past_exams")
    def subject_past_exams(subject: str, owner_id: Owner, s: DB):
        """同一科目（subject）所有學期的考古題與解答；解答掛在它的題目底下，依考試年份分組。"""
        if len(subject) > 200:
            raise HTTPException(422, "科目名稱太長")
        course_ids = select(LibCourse.id).where(LibCourse.owner_id == owner_id, LibCourse.subject == subject)
        rows = list(s.scalars(select(LibItem).where(LibItem.owner_id == owner_id, LibItem.deleted_at.is_(None),
                                                    LibItem.course_id.in_(course_ids),
                                                    LibItem.kind.in_(("past_exam", "solution")))))
        packed = dict(zip([x.id for x in rows], items_out(s, owner_id, rows)))
        exams = {i: {**packed[i], "solutions": []} for i, x in packed.items() if x["kind"] == "past_exam"}
        loose = []
        for x in packed.values():
            if x["kind"] != "solution":
                continue
            if x["parent_item_id"] in exams:
                exams[x["parent_item_id"]]["solutions"].append(x)
            else:
                loose.append(x)
        groups: dict[str, list] = {}
        for x in list(exams.values()) + loose:
            groups.setdefault(x["origin_term"] or x["term"] or "未標年份", []).append(x)
        return {"subject": subject,
                "groups": [{"label": k, "items": sorted(v, key=lambda x: (x["kind"], x["title"]))}
                           for k, v in sorted(groups.items(), key=lambda kv: kv[0], reverse=True)]}

    app.include_router(r)

    # ── 網頁 ─────────────────────────────────────────────────────────
    @app.get("/learn", include_in_schema=False)
    def learn_redirect():
        return RedirectResponse("learn/", status_code=301)

    @app.get("/learn/", include_in_schema=False)
    def learn_page():
        return FileResponse(LIBRARY_HTML, media_type="text/html; charset=utf-8",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})
