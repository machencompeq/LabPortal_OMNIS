"""學期推算、課表比對、檔名。"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def to_local(dt_utc: datetime, tz_name: str) -> datetime:
    return dt_utc.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz_name))


def term_for(local: datetime) -> str:
    """台灣學年度：8 月～隔年 1 月是上學期，2～7 月是下學期。2026-12 → 115-1。"""
    if local.month >= 8:
        return f"{local.year - 1911}-1"
    if local.month == 1:
        return f"{local.year - 1912}-1"
    return f"{local.year - 1912}-2"


def match_course(recorded_at: datetime, events: list, buffer_min: int) -> dict:
    """錄音開始時間落在某堂課（前後各放寬 buffer）就算命中。

    只有一門課命中 → 直接確認；多門重疊 → 給候選，要使用者選；沒命中 → none。
    events 需有 course_name、start、end、week、topic 屬性（UTC naive）。
    """
    buf = timedelta(minutes=buffer_min)
    hits = [e for e in events if e.start - buf <= recorded_at <= e.end + buf]
    inside = [e for e in hits if e.start <= recorded_at <= e.end] or hits
    names = []
    for e in inside:
        if e.course_name not in names:
            names.append(e.course_name)
    candidates = [{"course_name": e.course_name, "week": e.week, "topic": e.topic or ""} for e in inside]
    if len(names) == 1:
        best = inside[0]
        return {"status": "matched", "course_name": best.course_name, "week": best.week,
                "topic": best.topic or "", "candidates": candidates}
    if names:
        return {"status": "ambiguous", "candidates": candidates}
    return {"status": "none", "candidates": []}


def _clean(part: str) -> str:
    part = re.sub(r'[\\/:*?"<>|]', "-", str(part or "").strip())
    part = re.sub(r"\s+", "-", part)
    part = re.sub(r"-+", "-", part).strip(".-")
    return part[:80]


def extension_of(name: str) -> str:
    m = re.search(r"\.([A-Za-z0-9]{1,8})$", name or "")
    return m.group(1).lower() if m else "webm"


def formatted_name(local: datetime, term: str, course: str, week: int | None, topic: str, ext: str) -> str:
    """2026-12-14_115-1_機器學習_第14週_注意力機制.wav；沒有課程時 2026-12-14_未匹配課程_錄音.wav。"""
    date = local.strftime("%Y-%m-%d")
    if not course:
        parts = [date, "未匹配課程", topic or "錄音"]
    else:
        parts = [date, term, course, f"第{week}週" if week else "", topic]
    return "_".join(p for p in (_clean(x) for x in parts) if p) + f".{ext}"
