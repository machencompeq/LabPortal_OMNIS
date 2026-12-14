"""EEClass 匯出的 .ics 課表 → 課程時段。邏輯與 index.html 的 parseIcs 相同，另外處理 EXDATE 與取消事件。

回傳的時間是 UTC naive datetime。週次 = 該系列的第幾次上課（從 1 起算）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

WEEKDAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]   # Python weekday() 順序
MAX_SPAN_DAYS = 200


@dataclass
class IcsEvent:
    course_name: str
    start: datetime   # UTC naive
    end: datetime     # UTC naive
    week: int | None


def _unescape(text: str) -> str:
    return re.sub(r"\\([;,\\])", r"\1", text).replace("\\n", " ").replace("\\N", " ").strip()


def _parse_dt(value: str, params: str, default_tz: ZoneInfo) -> datetime | None:
    raw = value.strip()
    if re.fullmatch(r"\d{8}", raw):
        local = datetime(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
        return local.replace(tzinfo=default_tz)
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})?(Z)?", raw)
    if not m:
        return None
    y, mo, d, h, mi, s, utc = m.groups()
    dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0))
    if utc:
        return dt.replace(tzinfo=timezone.utc)
    tz = re.search(r"TZID=([^;:]+)", params or "", re.I)
    zone = default_tz
    if tz:
        try:
            zone = ZoneInfo(tz.group(1).strip('"'))
        except Exception:
            zone = default_tz
    return dt.replace(tzinfo=zone)


def _to_utc_naive(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def parse_ics(text: str, tz_name: str = "Asia/Taipei", now: datetime | None = None) -> list[IcsEvent]:
    default_tz = ZoneInfo(tz_name)
    lines = re.sub(r"\r?\n[ \t]", "", text).splitlines()
    raw_events: list[dict] = []
    current: dict | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {"EXDATE": []}
            continue
        if line == "END:VEVENT":
            if current is not None:
                raw_events.append(current)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        key_params, value = line.split(":", 1)
        key = key_params.split(";")[0].upper()
        if key == "EXDATE":
            current["EXDATE"].extend((v, key_params) for v in value.split(","))
        elif key in {"SUMMARY", "DTSTART", "DTEND", "RRULE", "STATUS"}:
            current[key] = (value, key_params)

    events: list[IcsEvent] = []
    for raw in raw_events:
        if raw.get("STATUS", ("",))[0].upper() == "CANCELLED":
            continue
        summary = _unescape(raw["SUMMARY"][0]) if "SUMMARY" in raw else "未命名課程"
        if "DTSTART" not in raw:
            continue
        start = _parse_dt(*raw["DTSTART"], default_tz)
        if start is None:
            continue
        end = _parse_dt(*raw["DTEND"], default_tz) if "DTEND" in raw else None
        duration = (end - start) if end and end > start else timedelta(hours=1)
        excluded = {_to_utc_naive(dt) for v, p in raw["EXDATE"] if (dt := _parse_dt(v, p, default_tz))}

        rule_text = raw.get("RRULE", ("",))[0]
        rule = dict(pair.split("=", 1) for pair in rule_text.split(";") if "=" in pair)
        if not rule_text or rule.get("FREQ") != "WEEKLY":
            events.append(IcsEvent(summary, _to_utc_naive(start), _to_utc_naive(start + duration), None))
            continue

        local_tz = start.tzinfo
        local_start = start.astimezone(local_tz)
        by_days = [WEEKDAYS.index(d[-2:]) for d in rule.get("BYDAY", "").split(",") if d[-2:] in WEEKDAYS] \
            or [local_start.weekday()]
        interval = max(1, int(rule.get("INTERVAL", "1") or 1))
        count = int(rule["COUNT"]) if rule.get("COUNT") else None
        stop = local_start + timedelta(days=MAX_SPAN_DAYS)
        if rule.get("UNTIL"):
            until = _parse_dt(rule["UNTIL"], "", default_tz)
            if until and until < stop:
                stop = until
        series_day = local_start.date()
        occurrence = 0
        for offset in range(MAX_SPAN_DAYS + 7):
            day = series_day + timedelta(days=offset)
            if day.weekday() not in by_days or (offset // 7) % interval:
                continue
            occ_start = datetime.combine(day, local_start.time()).replace(tzinfo=local_tz)
            if occ_start < start:
                continue
            if occ_start > stop:
                break
            occurrence += 1
            if count is not None and occurrence > count:
                break
            utc_start = _to_utc_naive(occ_start)
            if utc_start in excluded:
                continue   # 停課：週次仍往下數，與 EEClass 週次對齊
            events.append(IcsEvent(summary, utc_start, _to_utc_naive(occ_start + duration), occurrence))
    events.sort(key=lambda e: e.start)
    return events
