"""EEClass 爬蟲資料（app_data.json）→ 課表.json：每堂課的日期、時間、週次、主題，含停課、補課、改時間。

資料來源是 VM 上 eeclass 待辦 App（LEARNING-04）的爬蟲，一天爬 4 次。這裡不登入 EEClass，只讀它的輸出。
只用標準函式庫，其他應用可以直接跑：

    python eeclass.py app_data.json 課表.json

課表從哪來（依序疊加）：
1. 每週進度標題裡的日期（例「第 3 週 2026/09/21 …」）→ 那天有課、第幾週、主題。
2. 課程資訊的「課表」（例「星期五 / 第六節(I-314), 第七節…」）→ 上課時間；沒有每週日期的課，用它推出每週上課日。
3. 校曆的「停課」「放假」→ 那天全部停課。
4. 公告：「停課」「補課／調課」「延後／從 2:30 開始」等字樣加上日期 → 標成停課、補課或改時間。
   判斷不出日期的公告列在 notices，給人確認。
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta

# 中央大學節次（課務組公告：1 節 08:00–08:50、Z 節 12:00、5 節 13:00、A 節 18:00，其餘依此類推）
PERIODS = {"1": "08:00", "2": "09:00", "3": "10:00", "4": "11:00", "Z": "12:00", "5": "13:00", "6": "14:00",
           "7": "15:00", "8": "16:00", "9": "17:00", "A": "18:00", "B": "19:00", "C": "20:00", "D": "21:00"}
CN_NUM = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9"}
WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

CANCEL = re.compile(r"停課|不上課|暫停上課|課程暫停|no class|class(es)? (is |are )?cancel", re.I)
MAKEUP = re.compile(r"補課|調課|(改至|改到|改在|改為|移至|挪到).{0,12}上課")
SHIFT = re.compile(r"延後|提前|提早|從\s*\d{1,2}[:：]\d{2}\s*開始")
ROOM = re.compile(r"教室(更換|變更|異動|改)|改至.{0,8}(教室|館)")
ONLINE = re.compile(r"線上上課|改線上|遠距上課|視訊上課|Teams|Google Meet|webex", re.I)


def term_label(raw: str) -> str:
    """'1151' → '115-1'。"""
    m = re.fullmatch(r"(\d{3})([12])", (raw or "").strip())
    return f"{m.group(1)}-{m.group(2)}" if m else (raw or "")


def parse_slots(text: str) -> list[dict]:
    """「星期五 / 第六節(I-314), 第七節(I-314), 第八節(I-314)」→ [{weekday 4, periods [6,7,8], 14:00–16:50, room}]。"""
    slots = []
    for m in re.finditer(r"星期([一二三四五六日天])\s*/\s*((?:第[一二三四五六七八九\dZABCDzabcd]節(?:\([^)]*\))?[,、\s]*)+)", text):
        periods, rooms = [], []
        for p in re.finditer(r"第([一二三四五六七八九\dZABCDzabcd])節(?:\(([^)]*)\))?", m.group(2)):
            code = CN_NUM.get(p.group(1), p.group(1).upper())
            if code in PERIODS:
                periods.append(code)
                if p.group(2) and p.group(2) not in rooms:
                    rooms.append(p.group(2))
        if not periods:
            continue
        order = list(PERIODS)
        periods.sort(key=order.index)
        end_h, end_m = map(int, PERIODS[periods[-1]].split(":"))
        slots.append({"weekday": WEEKDAY[m.group(1)], "periods": periods, "start": PERIODS[periods[0]],
                      "end": f"{end_h:02d}:{end_m + 50:02d}", "room": "、".join(rooms)})
    return slots


def _infer_year(month: int, day: int, near: date) -> date | None:
    best = None
    for y in (near.year - 1, near.year, near.year + 1):
        try:
            cand = date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((cand - near).days) < abs((best - near).days):
            best = cand
    return best


def mentioned_dates(text: str, posted: date) -> list[date]:
    """公告裡提到的上課日期：明寫的 12/18、12月18日，或相對的 今天、明天、下週四、本週五。"""
    found: list[date] = []

    def add(d: date | None) -> None:
        if d and d not in found:
            found.append(d)

    for m in re.finditer(r"(?<![\d/])(\d{1,2})\s*[/／月]\s*(\d{1,2})\s*日?(?![\d/])", text):
        mo, da = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12 and 1 <= da <= 31:
            add(_infer_year(mo, da, posted))
    if re.search(r"今天|今日|本日", text):
        add(posted)
    if re.search(r"明天|明日", text):
        add(posted + timedelta(days=1))
    for m in re.finditer(r"(下|本|這)\s*(?:週|周|星期|禮拜)\s*([一二三四五六日天])", text):
        monday = posted - timedelta(days=posted.weekday())
        if m.group(1) == "下":
            monday += timedelta(days=7)
        add(monday + timedelta(days=WEEKDAY[m.group(2)]))
    return found


def _posted_date(page: dict, fallback: date) -> date:
    body = page.get("body", "")
    seen = (page.get("first_seen") or "")[:10]
    try:
        near = date.fromisoformat(seen) if seen else fallback
    except ValueError:
        near = fallback
    m = re.search(r"公告日期\s*(\d{1,2})-(\d{1,2})", body)
    if m:
        return _infer_year(int(m.group(1)), int(m.group(2)), near) or near
    return near


def normalize(data: dict, today: date | None = None) -> dict:
    today = today or date.today()
    courses_out, sessions = [], {}   # (course_id, date) → session
    pages = data.get("pages", {})
    terms = set()

    week1 = []
    for c in data.get("courses", []):
        for w in c.get("weeks", []):
            if w.get("date") and w.get("n") == 1:
                week1.append(date.fromisoformat(w["date"]))
    sem_start = min(week1) if week1 else None
    if sem_start:
        sem_start -= timedelta(days=sem_start.weekday())
    exam_week = next((date.fromisoformat(e["start"][:10]) for e in data.get("events", [])
                      if e.get("type") == "school" and "期末考" in e.get("title", "") and e.get("start")), None)
    sem_end = (exam_week + timedelta(days=6)) if exam_week else (sem_start + timedelta(weeks=18) if sem_start else None)

    def sem_week(d: date) -> int | None:
        return (d - sem_start).days // 7 + 1 if sem_start and d >= sem_start else None

    def session(cid: str, name: str, d: date) -> dict:
        key = (cid, d.isoformat())
        if key not in sessions:
            sessions[key] = {"course_id": cid, "course": name, "date": d.isoformat(), "start": None, "end": None,
                             "week": None, "topic": "", "status": "scheduled", "sources": [], "notes": []}
        return sessions[key]

    for c in data.get("courses", []):
        cid, name = str(c.get("id", "")), c.get("name", "")
        info = c.get("info", {})
        term = term_label(info.get("學期", ""))
        if term:
            terms.add(term)
        slot_text = "\n".join(pages.get(k, {}).get("body", "") for k in c.get("extra", [])
                              if pages.get(k, {}).get("kind") == "課程資訊")
        slots = parse_slots(slot_text)
        courses_out.append({"id": cid, "name": name, "full": c.get("full", name), "code": info.get("課程代碼", ""),
                            "term": term, "teacher": info.get("老師", ""), "slots": slots,
                            "weeks": [{"n": w["n"], "date": w.get("date", ""), "topic": w.get("topic", "")}
                                      for w in c.get("weeks", [])]})

        dated = [w for w in c.get("weeks", []) if w.get("date")]
        for w in dated:
            s = session(cid, name, date.fromisoformat(w["date"]))
            s["week"], s["topic"] = w["n"], w.get("topic", "")
            s["sources"].append("每週進度")
        if slots and not dated and sem_start and sem_end:
            d = sem_start
            while d <= sem_end:
                if any(sl["weekday"] == d.weekday() for sl in slots):
                    s = session(cid, name, d)
                    s["week"] = sem_week(d)
                    s["sources"].append("課表")
                d += timedelta(days=1)
        for key, s in sessions.items():
            if key[0] != cid:
                continue
            slot = next((sl for sl in slots if sl["weekday"] == date.fromisoformat(s["date"]).weekday()), None)
            if slot and not s["start"]:
                s["start"], s["end"] = slot["start"], slot["end"]

    # 校曆停課／放假
    for e in data.get("events", []):
        if e.get("type") != "school" or not e.get("start"):
            continue
        if re.search(r"停課|放假", (e.get("kind", "") + e.get("title", ""))):
            d = e["start"][:10]
            for s in sessions.values():
                if s["date"] == d:
                    s["status"] = "cancelled"
                    s["notes"].append(f"校曆：{e.get('title', '')}")

    # 公告
    notices = []
    by_id = {c["id"]: c for c in courses_out}
    for key, p in pages.items():
        if p.get("kind") != "公告":
            continue
        text = f"{p.get('title', '')}\n{p.get('body', '')}"
        kinds = [k for k, rx in (("cancel", CANCEL), ("makeup", MAKEUP), ("time", SHIFT), ("room", ROOM),
                                 ("online", ONLINE)) if rx.search(text)]
        if not kinds:
            continue
        cid = str(p.get("cid", ""))
        name = by_id.get(cid, {}).get("name", "")
        posted = _posted_date(p, today)
        # 只看提到關鍵字的那幾句，避免把整篇公告的日期都算進去
        hits = [seg for seg in re.split(r"[。\n！!；;]", text) if any(
            rx.search(seg) for rx in (CANCEL, MAKEUP, SHIFT, ROOM, ONLINE))]
        dates = []
        for seg in hits:
            dates += [d for d in mentioned_dates(seg, posted) if d not in dates]
        applied = False
        for d in dates:
            iso = d.isoformat()
            existing = sessions.get((cid, iso))
            if "cancel" in kinds and existing:
                existing["status"] = "cancelled"
                existing["notes"].append(f"公告：{p.get('title', '')}")
                applied = True
            elif "makeup" in kinds and cid:
                s = session(cid, name, d)
                if s["status"] == "scheduled" and "每週進度" not in s["sources"] and "課表" not in s["sources"]:
                    s["status"] = "makeup"
                s["week"] = s["week"] or sem_week(d)
                s["sources"].append("公告")
                s["notes"].append(f"公告：{p.get('title', '')}")
                applied = True
            elif "time" in kinds and existing:
                t = re.search(r"從\s*(\d{1,2})[:：](\d{2})\s*開始", text)
                if t:
                    h = int(t.group(1))
                    h = h + 12 if h < 8 else h
                    existing["start"] = f"{h:02d}:{t.group(2)}"
                existing["notes"].append(f"公告：{p.get('title', '')}")
                applied = True
            elif existing and ("room" in kinds or "online" in kinds):
                existing["notes"].append(f"公告：{p.get('title', '')}")
        notices.append({"course_id": cid, "course": name, "posted": posted.isoformat(), "title": p.get("title", ""),
                        "kinds": kinds, "dates": [d.isoformat() for d in dates], "applied": applied,
                        "url": p.get("url", "")})

    notices.sort(key=lambda n: n["posted"], reverse=True)
    out_sessions = sorted(sessions.values(), key=lambda s: (s["date"], s["start"] or "", s["course"]))
    for s in out_sessions:
        s["sources"] = sorted(set(s["sources"]))
    return {"generated": datetime.now().isoformat(timespec="seconds"), "source_generated": data.get("generated", ""),
            "source_last_run": data.get("lastRun", ""), "terms": sorted(terms),
            "semester_start": sem_start.isoformat() if sem_start else None,
            "semester_end": sem_end.isoformat() if sem_end else None,
            "periods": PERIODS, "courses": courses_out, "sessions": out_sessions, "notices": notices}


def main(argv: list[str]) -> None:
    if len(argv) != 3:
        raise SystemExit("用法：python eeclass.py app_data.json 課表.json")
    with open(argv[1], encoding="utf-8") as f:
        data = json.load(f)
    result = normalize(data)
    with open(argv[2], "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    cancelled = sum(1 for s in result["sessions"] if s["status"] == "cancelled")
    print(f"{len(result['courses'])} 門課、{len(result['sessions'])} 堂、停課 {cancelled} 堂、公告異動 {len(result['notices'])} 則")


if __name__ == "__main__":
    main(sys.argv)
