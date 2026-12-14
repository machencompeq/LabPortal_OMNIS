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
    """錄音開始時間比對課表。

    - 有上課時間的課（前後各放寬 buffer）優先；沒有時間、只知道日期的課（all_day）其次。
    - 停課的那堂不算；若只對到停課的課，回 none 並附註，讓使用者自己指定（例如臨時補課）。
    - 只有一門課命中 → 直接確認；多門 → ambiguous 給候選；沒命中 → none，候選放同一天的所有課，方便改時段時手動選。
    events 需有 course_name、start、end、week、topic、all_day、cancelled 屬性（UTC naive）。
    """
    buf = timedelta(minutes=buffer_min)
    flag = lambda e, name: bool(getattr(e, name, False))  # noqa: E731
    near = lambda e: e.start - buf <= recorded_at <= e.end + buf  # noqa: E731
    active = [e for e in events if not flag(e, "cancelled")]
    timed = [e for e in active if not flag(e, "all_day") and near(e)]
    hits = [e for e in timed if e.start <= recorded_at <= e.end] or timed
    if not hits:
        hits = [e for e in active if flag(e, "all_day") and e.start <= recorded_at < e.end]

    def cand(e) -> dict:
        return {"course_name": e.course_name, "week": e.week, "topic": e.topic or "",
                "cancelled": flag(e, "cancelled"), "note": getattr(e, "note", "") or ""}

    names = []
    for e in hits:
        if e.course_name not in names:
            names.append(e.course_name)
    if len(names) == 1:
        best = hits[0]
        return {"status": "matched", "course_name": best.course_name, "week": best.week,
                "topic": best.topic or "", "candidates": [cand(e) for e in hits], "note": ""}
    if names:
        return {"status": "ambiguous", "candidates": [cand(e) for e in hits], "note": ""}
    day = recorded_at.date()
    same_day = [e for e in events if e.start.date() <= day <= e.end.date()]
    stopped = [e for e in events if flag(e, "cancelled") and (near(e) or (flag(e, "all_day") and e.start <= recorded_at < e.end))]
    note = "；".join(f"{e.course_name} 這堂停課（{e.note}）" if e.note else f"{e.course_name} 這堂停課" for e in stopped)
    return {"status": "none", "candidates": [cand(e) for e in same_day], "note": note}


def _clean(part: str) -> str:
    part = re.sub(r'[\\/:*?"<>|]', "-", str(part or "").strip())
    part = re.sub(r"\s+", "-", part)
    part = re.sub(r"-+", "-", part).strip(".-")
    return part[:80]


def extension_of(name: str) -> str:
    m = re.search(r"\.([A-Za-z0-9]{1,8})$", name or "")
    return m.group(1).lower() if m else "webm"


def formatted_name(local: datetime, term: str, course: str, week: int | None, topic: str, ext: str,
                   session: int | None = None) -> str:
    """2026-12-14_115-1_機器學習_第3堂_第14週_注意力機制.wav；沒有課程時 2026-12-14_未匹配課程_錄音.wav。

    session（堂次）見 session_numbers()：有課程時是「第 N 堂」；沒課程時同一天第 2 段起加「第 N 段」。
    """
    date = local.strftime("%Y-%m-%d")
    if not course:
        parts = [date, topic] if topic else [date, "未匹配課程", "錄音"]
        if session and session > 1:
            parts.append(f"第{session}段")
    else:
        parts = [date, term, course, f"第{session}堂" if session else "", f"第{week}週" if week else "", topic]
    return "_".join(p for p in (_clean(x) for x in parts) if p) + f".{ext}"


def session_numbers(recs: list, tz_name: str) -> dict[int, int]:
    """堂次規則（2026-12 需求 3）：

    - 有課程：同一學期、同一門課的錄音依錄音時間排，第 1 筆是第 1 堂、第 2 筆是第 2 堂……
      同一天同一門課錄兩段（例如上下午、或中間斷掉重錄），也各算一堂，檔名就不會重複。
    - 沒課程（未匹配或非課程）：同一天依時間排，第 2 段起加「第 N 段」。
    - 刪掉的錄音不算；改了課程或時間，堂次會跟著重排。
    recs 需有 id、term、course_name、recorded_at（UTC naive）。
    """
    groups: dict[tuple, list] = {}
    for r in recs:
        key = (r.term, r.course_name) if r.course_name else ("", "", to_local(r.recorded_at, tz_name).date())
        groups.setdefault(key, []).append(r)
    out = {}
    for items in groups.values():
        items.sort(key=lambda r: (r.recorded_at, r.id))
        for n, r in enumerate(items, 1):
            out[r.id] = n
    return out
