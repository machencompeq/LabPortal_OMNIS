"""EEClass 課表自動匯入 VoxLink。

VM 上 eeclass 待辦 App 的爬蟲一天爬 4 次，輸出 app_data.json。VoxLink 容器以唯讀方式掛載它
（VOXLINK_EECLASS_FILE），每 VOXLINK_EECLASS_CHECK_MIN 分鐘看一次修改時間，有變就：
1. 用 eeclass.normalize() 算出每堂課（含停課、補課、改時間）。
2. 存成新的課表快照（source=eeclass），公告異動放 payload.notices。
3. 重新比對「不是手動指定」的錄音；手動改過課程的錄音不動。
"""

import json
import logging
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select

from .eeclass import normalize
from .models import CourseEvent, CourseSnapshot, Recording

log = logging.getLogger("voxlink.schedule")


def events_from_schedule(schedule: dict, tz_name: str) -> list[dict]:
    tz = ZoneInfo(tz_name)

    def utc(local: datetime) -> datetime:
        return local.replace(tzinfo=tz).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)

    out = []
    for s in schedule.get("sessions", []):
        day = date.fromisoformat(s["date"])
        if s.get("start"):
            h, m = map(int, s["start"].split(":"))
            start = datetime.combine(day, datetime.min.time()).replace(hour=h, minute=m)
            if s.get("end"):
                eh, em = map(int, s["end"].split(":"))
                end = start.replace(hour=eh, minute=em)
            else:
                end = start + timedelta(hours=3)
            all_day = False
        else:
            start = datetime.combine(day, datetime.min.time())
            end = start + timedelta(days=1)
            all_day = True
        out.append({"course_name": s["course"][:200], "start": utc(start), "end": utc(end), "week": s.get("week"),
                    "topic": (s.get("topic") or "")[:200], "all_day": all_day,
                    "cancelled": s.get("status") == "cancelled", "note": "；".join(s.get("notes", []))})
    return out


def import_schedule(s, owner_id: int, schedule: dict, source_name: str, tz_name: str) -> CourseSnapshot:
    events = events_from_schedule(schedule, tz_name)
    snap = CourseSnapshot(owner_id=owner_id, source="eeclass", source_name=source_name[:200], event_count=len(events),
                          payload={"notices": schedule.get("notices", [])[:200],
                                   "source_last_run": schedule.get("source_last_run", ""),
                                   "terms": schedule.get("terms", []),
                                   # id、term、teacher 給學習資料庫自動建課程用（2026-12）
                                   "courses": [{"name": c["name"], "slots": c.get("slots", []),
                                                "id": str(c.get("id", ""))[:40], "term": c.get("term", ""),
                                                "teacher": (c.get("teacher") or "")[:120]}
                                               for c in schedule.get("courses", [])]})
    s.add(snap)
    s.flush()
    s.add_all(CourseEvent(snapshot_id=snap.id, **e) for e in events)
    return snap


def register(app, ctx) -> None:
    cfg = ctx.cfg
    state = {"mtime": None, "last_error": "", "last_import": None}

    def rematch(s, owner_id: int) -> int:
        n = 0
        for rec in s.scalars(select(Recording).where(Recording.owner_id == owner_id, Recording.deleted_at.is_(None),
                                                     Recording.match_source != "manual")):
            before = (rec.course_name, rec.week, rec.course_confirmed)
            ctx.apply_match(s, rec)
            if (rec.course_name, rec.week, rec.course_confirmed) != before:
                ctx.review_status(rec)
                ctx.sync_handoff(s, rec)
                n += 1
        return n

    def run_import(force: bool = False) -> dict:
        path = Path(cfg.eeclass_file)
        if not cfg.eeclass_file or not path.is_file():
            raise FileNotFoundError(f"找不到 EEClass 資料：{cfg.eeclass_file or '（未設定 VOXLINK_EECLASS_FILE）'}")
        mtime = path.stat().st_mtime
        if not force and mtime == state["mtime"]:
            return {"changed": False}
        schedule = normalize(json.loads(path.read_text(encoding="utf-8")))
        with ctx.Sessions() as s:
            snap = import_schedule(s, 1, schedule, f"EEClass {schedule.get('source_last_run', '')}", cfg.timezone)
            changed = rematch(s, 1)
            s.commit()
        state.update(mtime=mtime, last_error="", last_import=datetime.now().isoformat(timespec="seconds"))
        log.info("EEClass 課表匯入：%s 堂，重新比對 %s 筆錄音", snap.event_count, changed)
        return {"changed": True, "event_count": snap.event_count, "rematched": changed,
                "notices": len(schedule.get("notices", []))}

    @app.post("/api/v1/courses/import-eeclass")
    def import_eeclass(owner_id: ctx.Owner):
        try:
            return run_import(force=True)
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc))

    @app.get("/api/v1/courses/notices")
    def notices(owner_id: ctx.Owner, s: ctx.DB):
        snap = s.scalars(select(CourseSnapshot).where(CourseSnapshot.owner_id == owner_id,
                                                      CourseSnapshot.source == "eeclass")
                         .order_by(CourseSnapshot.imported_at.desc(), CourseSnapshot.id.desc())).first()
        return {"imported_at": ctx.iso_local(snap.imported_at) if snap else None,
                "source_last_run": (snap.payload or {}).get("source_last_run") if snap else None,
                "last_error": state["last_error"], "notices": (snap.payload or {}).get("notices", []) if snap else []}

    app.state.eeclass_import = run_import

    if cfg.eeclass_file:
        def watch() -> None:
            while True:
                try:
                    run_import()
                except Exception as exc:   # 檔案暫時不在、JSON 寫到一半：下一輪再試
                    state["last_error"] = f"{type(exc).__name__}: {exc}"
                    log.warning("EEClass 課表匯入失敗：%s", exc)
                time.sleep(max(1, cfg.eeclass_check_min) * 60)

        threading.Thread(target=watch, name="eeclass-watch", daemon=True).start()
