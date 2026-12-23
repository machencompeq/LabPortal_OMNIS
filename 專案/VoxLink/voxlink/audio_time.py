"""從音檔本身找錄音時間。

手機用「語音備忘錄」錄完、下課才上傳時，上傳時間不是上課時間，拿去比課表會對不到課。
所以沒帶 recorded_at 的上傳，先看檔案：
1. m4a／mp4 檔頭裡的建立時間（iPhone 語音備忘錄會寫，UTC）
2. 檔名裡的日期時間（很多錄音 App 用 20261217_141000 這種檔名，當成本地時間）
都沒有才用上傳時間。只用標準函式庫，不需要 ffmpeg。
"""
from __future__ import annotations

import re
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

MP4_EPOCH = datetime(1904, 1, 1)
OLDEST = datetime(2015, 1, 1)
NAME_TIME = re.compile(r"(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[ _T-]+(\d{2})[.:_-]?(\d{2})(?:[.:_-]?(\d{2}))?(?!\d)")


def _boxes(fh, start: int, end: int):
    """走過 [start, end) 這一層的 MP4 box，給（類型、內容開始、內容結束）。壞檔就提早結束。"""
    pos = start
    while pos + 8 <= end:
        fh.seek(pos)
        head = fh.read(8)
        if len(head) < 8:
            return
        size, kind = struct.unpack(">I4s", head)
        body = pos + 8
        if size == 1:                      # 64 位元長度
            big = fh.read(8)
            if len(big) < 8:
                return
            size, body = struct.unpack(">Q", big)[0], pos + 16
        elif size == 0:                    # 一路到檔尾
            size = end - pos
        if size < body - pos or pos + size > end:
            return
        yield kind, body, pos + size
        pos += size


def mp4_created(path: Path) -> datetime | None:
    """m4a／mp4 的 moov/mvhd 建立時間（UTC，沒有時區資訊）。讀不到回 None。"""
    try:
        total = path.stat().st_size
        with path.open("rb") as fh:
            for kind, a, b in _boxes(fh, 0, total):
                if kind != b"moov":
                    continue
                for inner, c, d in _boxes(fh, a, b):
                    if inner != b"mvhd":
                        continue
                    fh.seek(c)
                    raw = fh.read(12)
                    if len(raw) < 12:
                        return None
                    seconds = struct.unpack(">Q", raw[4:12])[0] if raw[0] == 1 else struct.unpack(">I", raw[4:8])[0]
                    return MP4_EPOCH + timedelta(seconds=seconds) if seconds else None
    except (OSError, struct.error, OverflowError):
        return None
    return None


def name_time(filename: str, tz_name: str) -> datetime | None:
    """檔名裡的日期時間，當成本地時間換成 UTC。"""
    m = NAME_TIME.search(filename or "")
    if not m:
        return None
    try:
        local = datetime(*(int(x) for x in m.groups(default="0")), tzinfo=ZoneInfo(tz_name))
    except ValueError:
        return None
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def recorded_time(path: Path, filename: str, tz_name: str, now: datetime) -> tuple[datetime | None, str]:
    """回（錄音時間 UTC、怎麼知道的）。太舊或在未來的不採用。"""
    for value, source in ((mp4_created(path), "檔案內的建立時間"), (name_time(filename, tz_name), "檔名")):
        if value and OLDEST <= value <= now + timedelta(days=1):
            return value, source
    return None, ""
