"""保留時段：負責人指定某專案的使用時段，時段內其他工作一律讓路。

時段寫在同資料夾的 `保留時段.json`（主機讀本機 repo；VM 讀 ~/omnis 的 git pull 版本）。
只用標準函式庫，主機和 VM 的任何 Python 3.9+ 都能跑。

程式內用：
    from reservation import blocking
    r = blocking("VoxLink", "gpu")      # None = 可以用；否則是佔用中的時段

殼層用（排程工作開頭加一行）：
    python reservation.py --as EEClass --need network            # 0 = 可以跑，75 = 保留中
    python reservation.py --as EEClass --need network --wait 6   # 等到時段結束（最多 6 小時）
    python reservation.py --status                               # 列出現在與今天的保留時段

規則：
- 時段的主人（project）照常用；其他專案用到時段 needs 裡的資源就要讓路。
- 主人自己的維護工作（部署、備份、同步）也會打斷使用，用 --as _maintenance 呼叫，一樣要讓路。
- start 和 end 一樣＝從那個時間起算整整 24 小時（例如 00:00 到 00:00 是一整天）。
- 時段檔讀不到：視為沒有保留（不能因為打錯字讓所有服務停擺），並在 stderr 警告。
- 只有某一筆寫錯：跳過那筆並警告，其他筆照常有效。改完檔案先跑 `python reservation.py --check`。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TW = timezone(timedelta(hours=8))          # 台灣沒有日光節約；Windows 的 Python 沒有 tz 資料庫，直接用 +8
RESOURCES = ("cpu", "gpu", "network")
RESERVED_EXIT = 75                          # EX_TEMPFAIL
DEFAULT_FILE = Path(__file__).with_name("保留時段.json")


def _hm(s: str) -> tuple[int, int]:
    h, m = s.split(":")
    return int(h), int(m)


def _row(r) -> dict:
    """檢查並整理一筆；有問題就丟 ValueError，說明哪裡錯。"""
    if not isinstance(r, dict):
        raise ValueError("每一筆都要是 { } 物件")
    out = dict(r)
    out["project"] = str(r.get("project") or "").strip()
    if not out["project"]:
        raise ValueError("缺 project")
    for k in ("start", "end"):
        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(r.get(k, "")))
        if not m or int(m[1]) > 23 or int(m[2]) > 59:
            raise ValueError(f"{k} 要寫成 HH:MM，現在是 {r.get(k)!r}")
        out[k] = f"{int(m[1]):02}:{m[2]}"
    for k in ("date", "from", "until"):
        if r.get(k):
            try:
                date.fromisoformat(str(r[k]))
            except ValueError:
                raise ValueError(f"{k} 要寫成 YYYY-MM-DD，現在是 {r[k]!r}") from None
    if not r.get("date"):
        try:
            out["weekdays"] = [int(d) for d in r.get("weekdays") or []]
        except (TypeError, ValueError):
            raise ValueError("weekdays 要是 1 到 7 的數字") from None
        if not out["weekdays"] or not all(1 <= d <= 7 for d in out["weekdays"]):
            raise ValueError("要有 date，或 weekdays（1 到 7）")
        if r.get("from") and r.get("until") and str(r["from"]) > str(r["until"]):
            raise ValueError("from 比 until 晚")
    needs = r.get("needs", list(RESOURCES))
    out["needs"] = [str(n).strip().lower() for n in needs] if isinstance(needs, (list, tuple)) else []
    if not out["needs"] or set(out["needs"]) - set(RESOURCES):
        raise ValueError(f"needs 只能是 {'、'.join(RESOURCES)}")
    return out


def open_ended(rows: list[dict]) -> list[str]:
    """每週時段沒寫 until 的提醒：換學期後還會一直讓路。回傳一行一筆。"""
    return [f"第 {i} 筆（{r['project']}）是每週時段但沒寫 until，換學期後還會一直讓路；請寫到學期末（上學期 01-31、下學期 07-31）"
            for i, r in enumerate(rows, 1) if not r.get("date") and not r.get("until")]


def _parse(data) -> tuple[list[dict], list[str]]:
    items = data.get("reservations") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return [], ["要有 reservations，而且是 [ ] 清單"]
    good, bad = [], []
    for i, r in enumerate(items, 1):
        try:
            good.append(_row(r))
        except ValueError as e:
            bad.append(f"第 {i} 筆：{e}")
    return good, bad


def problems(data) -> list[str]:
    return _parse(data)[1]


def _read(path: Path | None) -> tuple[Path, list[dict], list[str]]:
    path = Path(path or os.environ.get("SCHEDULER_RESERVATIONS", DEFAULT_FILE))
    try:
        return path, *_parse(json.loads(path.read_text(encoding="utf-8-sig")))   # 記事本存檔會加 BOM
    except FileNotFoundError:
        return path, [], []
    except (OSError, ValueError) as exc:
        return path, [], [f"讀不懂：{exc}"]


def load(path: Path | None = None) -> list[dict]:
    """讀出有效的保留時段。寫錯的那筆跳過並警告，其他筆照常有效。"""
    path, good, bad = _read(path)
    for b in bad:
        print(f"保留時段檔 {path.name} {b}（這筆沒有生效）", file=sys.stderr)
    return good


def _windows_on(r: dict, day: date) -> list[tuple[datetime, datetime]]:
    """某一天這筆保留的時段（可跨午夜）。"""
    if r.get("date") and date.fromisoformat(r["date"]) != day:
        return []
    if not r.get("date"):
        if day.isoweekday() not in r.get("weekdays", []):
            return []
        if r.get("from") and day < date.fromisoformat(r["from"]):
            return []
        if r.get("until") and day > date.fromisoformat(r["until"]):
            return []
    (sh, sm), (eh, em) = _hm(r["start"]), _hm(r["end"])
    start = datetime(day.year, day.month, day.day, sh, sm, tzinfo=TW)
    end = datetime(day.year, day.month, day.day, eh, em, tzinfo=TW)
    if end <= start:
        end += timedelta(days=1)
    return [(start, end)]


def active(now: datetime | None = None, items: list[dict] | None = None) -> list[dict]:
    now = (now or datetime.now(TW)).astimezone(TW)
    items = load() if items is None else items
    out = []
    for r in items:
        for d in (now.date() - timedelta(days=1), now.date()):
            for start, end in _windows_on(r, d):
                if start <= now < end:
                    out.append({**r, "_start": start, "_end": end})
    return out


def blocking(project: str, need: str, now: datetime | None = None, items: list[dict] | None = None) -> dict | None:
    """project 想用 need 資源；被別人的保留時段擋住就回那筆，否則 None。"""
    who = project.strip().casefold()
    for r in active(now, items):
        if r["project"].strip().casefold() != who and need in r.get("needs", RESOURCES):
            return r
    return None


def describe(r: dict) -> str:
    return f"{r['project']} 保留到 {r['_end']:%H:%M}" + (f"（{r['note']}）" if r.get("note") else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="檢查保留時段")
    ap.add_argument("--as", dest="project", help="呼叫的專案（主人自己的維護工作用 _maintenance）")
    ap.add_argument("--need", default=",".join(RESOURCES), help="要用的資源，逗號分隔：cpu,gpu,network")
    ap.add_argument("--wait", type=float, metavar="小時", help="被擋就等，最多等幾小時")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--check", action="store_true", help="檢查保留時段檔有沒有寫錯（1 = 有錯）")
    a = ap.parse_args(argv)
    if a.check:
        path, good, bad = _read(None)
        print("\n".join(bad) if bad else f"{path.name} 沒有問題，共 {len(good)} 筆。")
        for line in open_ended(good):
            print("提醒：" + line)
        return 1 if bad else 0
    if a.status:
        now = datetime.now(TW)
        rows = load()
        for line in open_ended(rows):
            print("提醒：" + line, file=sys.stderr)
        for r in rows:
            spans = [w for w in _windows_on(r, now.date() - timedelta(days=1)) if w[1] > now] + _windows_on(r, now.date())
            for s, e in spans:
                mark = "進行中" if s <= now < e else ""
                print(f"{s:%H:%M}-{e:%H:%M} {r['project']} {','.join(r.get('needs', RESOURCES))} {r.get('note', '')} {mark}")
        return 0
    if not a.project:
        ap.error("需要 --as")
    needs = [n.strip().lower() for n in a.need.split(",") if n.strip()]
    if not needs or set(needs) - set(RESOURCES):
        ap.error(f"--need 只能是 {'、'.join(RESOURCES)}")
    deadline = time.monotonic() + (a.wait or 0) * 3600
    while True:
        hits = [r for r in (blocking(a.project, n) for n in needs) if r]
        if not hits:
            return 0
        if time.monotonic() >= deadline:
            print(f"保留時段中，{a.project} 讓路：{describe(hits[0])}", file=sys.stderr)
            return RESERVED_EXIT
        print(f"保留時段中，{a.project} 等待：{describe(hits[0])}", file=sys.stderr)
        time.sleep(min(60, max(1, deadline - time.monotonic())))


if __name__ == "__main__":
    sys.exit(main())
