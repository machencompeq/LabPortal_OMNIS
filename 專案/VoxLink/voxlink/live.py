"""即時轉錄：網頁邊錄邊傳，GPU 主機的 Worker 邊收邊轉，網頁看到預覽文字；按停止後再整段定稿。

LLM 優先：即時預覽預設用 CPU 跑小模型（Worker 端決定），完全不佔 GPU；
定稿走一般轉錄佇列，GPU 空著才用 GPU，否則用 CPU。

音訊格式：16 kHz、單聲道、16-bit little-endian PCM（網頁端用 AudioWorklet 轉好）。
網頁每 0.5 秒送一段，序號從 0 起連號；漏段時 API 回 409 告訴網頁下一段該送幾號。

延遲（2026-12 需求 9，目標 1～2 秒）：Worker 每收到新音訊就把「還沒定稿的那一小段」整段重轉一次，
結果當暫定文字（partial）放在記憶體裡給網頁看；累積約 12 秒再在安靜處切開、寫成正式預覽段落。
暫定文字只存在 API 程序記憶體（單一 uvicorn 程序），重啟就沒了，不影響正式段落與定稿。
"""
import hashlib
import secrets
import struct
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from .models import LiveSegment, Recording, utcnow
from .naming import term_for

RATE = 16000
MAX_CHUNK = 1024 * 1024          # 一段最多 1 MB（約 32 秒）
CLIENT_JS = Path(__file__).resolve().parent.parent / "voxlink-live.js"


class LiveStart(BaseModel):
    recorded_at: datetime | None = None
    course_name: str = Field(default="", max_length=200)
    week: int | None = Field(default=None, ge=0, le=60)
    topic: str = Field(default="", max_length=200)
    send_to_distill: bool = True


class LiveSegmentIn(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str = Field(max_length=5000)


class LiveResult(BaseModel):
    from_sample: int = Field(ge=0)
    to_sample: int = Field(ge=0)
    segments: list[LiveSegmentIn]


class LivePartial(BaseModel):
    from_sample: int = Field(ge=0)
    to_sample: int = Field(ge=0)
    text: str = Field(max_length=5000)


def wav_header(n_bytes: int) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + n_bytes) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * 2, 2, 16) + b"data" + struct.pack("<I", n_bytes))


def register(app, ctx) -> None:
    cfg = ctx.cfg
    cfg.live_dir.mkdir(parents=True, exist_ok=True)
    partials: dict[int, dict] = {}      # rec_id → {"from", "to", "text"}：還沒定稿的暫定文字

    def pcm_path(rec: Recording) -> Path:
        return cfg.live_dir / f"{rec.id}.pcm"

    def live_rec(s, rec_id: int, owner_id: int) -> Recording:
        rec = ctx.get_rec(s, rec_id, owner_id)
        if rec.live_status != "live":
            raise HTTPException(409, "這段錄音已經結束")
        return rec

    def finish(s, rec: Recording) -> None:
        """停止錄音：PCM 包成 WAV 當正式音檔，排入定稿轉錄。"""
        src = pcm_path(rec)
        n = src.stat().st_size if src.exists() else 0
        rec.live_status, rec.live_seen_at = "ended", utcnow()
        if n == 0:
            rec.status, rec.error = "failed", "沒有收到任何音訊"
            ctx.log_event(s, rec, "failed", "錄音結束，但沒有收到任何音訊")
            return
        rel = Path(utcnow().strftime("%Y/%m")) / f"{secrets.token_hex(12)}.wav"
        dest = cfg.audio_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with dest.open("wb") as out, src.open("rb") as fh:
            header = wav_header(n)
            out.write(header)
            digest.update(header)
            while chunk := fh.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
        rec.audio_path, rec.audio_sha256 = rel.as_posix(), digest.hexdigest()
        rec.size_bytes, rec.duration_s = n + 44, n / 2 / RATE
        rec.status = "queued"
        ctx.log_event(s, rec, "queued", f"即時錄音結束（{rec.duration_s:.0f} 秒），整段排入定稿轉錄",
                      total_s=rec.duration_s)

    def stop_idle(s) -> None:
        """網頁關掉沒按停止：太久沒收到音訊就自動結束，照樣排定稿。"""
        limit = utcnow() - timedelta(minutes=cfg.live_idle_min)
        for rec in s.scalars(select(Recording).where(Recording.live_status == "live", Recording.live_seen_at < limit)):
            ctx.log_event(s, rec, "live", f"網頁超過 {cfg.live_idle_min} 分鐘沒送音訊，自動結束錄音")
            finish(s, rec)
            rec.error = "網頁中斷，已自動結束錄音"

    # ── 網頁 ─────────────────────────────────────────────────────────
    @app.get("/voxlink-live.js", include_in_schema=False)
    def client_js():
        return FileResponse(CLIENT_JS, media_type="text/javascript; charset=utf-8")

    @app.post("/api/v1/live", status_code=201)
    def start(body: LiveStart, owner_id: ctx.Owner, s: ctx.DB):
        now = utcnow()
        rec = Recording(owner_id=owner_id, original_filename=f"live-{now:%Y%m%d-%H%M%S}.wav",
                        recorded_at=ctx.as_utc(body.recorded_at) if body.recorded_at else now, status="live",
                        topic=body.topic.strip(), live_status="live", live_seen_at=now,
                        send_to_distill=body.send_to_distill)
        rec.term = term_for(ctx.local(rec.recorded_at))
        s.add(rec)
        s.flush()
        if body.course_name.strip():
            rec.course_name, rec.week = body.course_name.strip(), body.week
            rec.course_confirmed, rec.match_source = True, "manual"
        else:
            ctx.apply_match(s, rec)
        ctx.log_event(s, rec, "live", "開始即時錄音（邊錄邊轉預覽）")
        s.commit()
        return ctx.out(rec)

    @app.put("/api/v1/live/{rec_id}/chunks/{seq}")
    async def chunk(rec_id: int, seq: int, request: Request, owner_id: ctx.Owner, s: ctx.DB):
        rec = live_rec(s, rec_id, owner_id)
        body = await request.body()
        if len(body) > MAX_CHUNK or len(body) % 2:
            raise HTTPException(422, "音訊段大小不對")
        if seq < rec.live_next_seq:
            return {"next_seq": rec.live_next_seq, "duplicate": True}
        if seq > rec.live_next_seq:
            raise HTTPException(409, {"next_seq": rec.live_next_seq})
        if (rec.live_samples * 2 + len(body)) > cfg.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"錄音超過 {cfg.max_upload_mb} MB")
        with pcm_path(rec).open("ab") as fh:
            fh.write(body)
        rec.live_next_seq, rec.live_samples = seq + 1, rec.live_samples + len(body) // 2
        rec.live_seen_at = utcnow()
        s.commit()
        return {"next_seq": rec.live_next_seq, "seconds": rec.live_samples / RATE}

    @app.post("/api/v1/live/{rec_id}/stop")
    def stop(rec_id: int, owner_id: ctx.Owner, s: ctx.DB):
        rec = live_rec(s, rec_id, owner_id)
        finish(s, rec)
        s.commit()
        return ctx.out(rec)

    @app.get("/api/v1/live/{rec_id}/segments")
    def segments(rec_id: int, owner_id: ctx.Owner, s: ctx.DB, after: int = Query(0, ge=0)):
        rec = ctx.get_rec(s, rec_id, owner_id)
        rows = s.scalars(select(LiveSegment).where(LiveSegment.recording_id == rec.id, LiveSegment.id > after)
                         .order_by(LiveSegment.id).limit(500))
        p = partials.get(rec.id)
        partial = p["text"] if p and p["from"] >= rec.live_done_samples and rec.live_status in ("live", "ended") else ""
        return {"live_status": rec.live_status, "status": rec.status, "received_s": rec.live_samples / RATE,
                "transcribed_s": rec.live_done_samples / RATE, "partial": partial,
                "partial_s": (p["to"] / RATE) if partial else rec.live_done_samples / RATE,
                "segments": [{"id": r.id, "start": r.start, "end": r.end, "text": r.text} for r in rows]}

    # ── Worker ───────────────────────────────────────────────────────
    @app.get("/api/v1/worker/live", dependencies=[Depends(ctx.worker)])
    def worker_sessions(s: ctx.DB):
        stop_idle(s)
        for rec in s.scalars(select(Recording).where(Recording.live_status == "ended",
                                                     Recording.live_done_samples >= Recording.live_samples)):
            rec.live_status = "done"
            pcm_path(rec).unlink(missing_ok=True)
        s.commit()
        recs = s.scalars(select(Recording).where(Recording.live_status.in_(("live", "ended")),
                                                 Recording.deleted_at.is_(None)))
        return {"sessions": [{"id": r.id, "live_status": r.live_status, "samples": r.live_samples,
                              "done_samples": r.live_done_samples, "language": r.language} for r in recs]}

    def worker_live(s, rec_id: int) -> Recording:
        rec = s.get(Recording, rec_id)
        if not rec or rec.deleted_at or rec.live_status not in ("live", "ended"):
            raise HTTPException(409, "沒有進行中的即時轉錄")
        return rec

    @app.get("/api/v1/worker/live/{rec_id}/audio", dependencies=[Depends(ctx.worker)])
    def worker_audio(rec_id: int, s: ctx.DB, start: int = Query(0, ge=0), max_samples: int = Query(30 * RATE, ge=1)):
        rec = worker_live(s, rec_id)
        end = min(rec.live_samples, start + min(max_samples, 60 * RATE))
        if start >= end:
            return Response(b"", media_type="application/octet-stream")
        with pcm_path(rec).open("rb") as fh:
            fh.seek(start * 2)
            return Response(fh.read((end - start) * 2), media_type="application/octet-stream")

    @app.post("/api/v1/worker/live/{rec_id}/segments", dependencies=[Depends(ctx.worker)])
    def worker_segments(rec_id: int, body: LiveResult, s: ctx.DB):
        rec = worker_live(s, rec_id)
        if body.from_sample != rec.live_done_samples:
            raise HTTPException(409, {"done_samples": rec.live_done_samples})
        if not body.from_sample < body.to_sample <= rec.live_samples:
            raise HTTPException(422, "音訊範圍不對")
        s.add_all(LiveSegment(recording_id=rec.id, start=seg.start, end=seg.end, text=seg.text)
                  for seg in body.segments if seg.text.strip())
        rec.live_done_samples = body.to_sample
        p = partials.get(rec.id)
        if p and p["from"] < rec.live_done_samples:
            partials.pop(rec.id, None)     # 暫定文字已被正式段落取代
        if rec.live_status == "ended" and rec.live_done_samples >= rec.live_samples:
            rec.live_status = "done"
            pcm_path(rec).unlink(missing_ok=True)
        s.commit()
        return {"done_samples": rec.live_done_samples, "live_status": rec.live_status}

    @app.post("/api/v1/worker/live/{rec_id}/partial", dependencies=[Depends(ctx.worker)])
    def worker_partial(rec_id: int, body: LivePartial, s: ctx.DB):
        """還沒定稿那一小段的暫定文字（每次重轉都整段覆蓋）。"""
        rec = worker_live(s, rec_id)
        if body.from_sample != rec.live_done_samples or body.to_sample > rec.live_samples:
            raise HTTPException(409, {"done_samples": rec.live_done_samples})
        partials[rec.id] = {"from": body.from_sample, "to": body.to_sample, "text": body.text.strip()}
        for rid in [r for r in partials if r != rec.id and len(partials) > 50]:
            partials.pop(rid, None)
        return {"ok": True}
