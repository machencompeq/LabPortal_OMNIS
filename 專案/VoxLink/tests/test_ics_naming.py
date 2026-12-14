from datetime import datetime

from voxlink.ics import parse_ics
from voxlink.naming import formatted_name, match_course, term_for

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
SUMMARY:機器學習\\, 進階
DTSTART;TZID=Asia/Taipei:20260915T090000
DTEND;TZID=Asia/Taipei:20260915T120000
RRULE:FREQ=WEEKLY;BYDAY=TU;COUNT=3
EXDATE;TZID=Asia/Taipei:20260922T090000
END:VEVENT
BEGIN:VEVENT
SUMMARY:取消的課
STATUS:CANCELLED
DTSTART:20260916T010000Z
END:VEVENT
BEGIN:VEVENT
SUMMARY:演講
DTSTART:20261001T060000Z
DTEND:20261001T080000Z
END:VEVENT
END:VCALENDAR
"""


def test_weekly_rule_exdate_and_cancelled():
    events = parse_ics(ICS)
    assert [(e.course_name, e.start, e.week) for e in events] == [
        ("機器學習, 進階", datetime(2026, 9, 15, 1, 0), 1),
        ("機器學習, 進階", datetime(2026, 9, 29, 1, 0), 3),    # 第 2 週停課，週次照算
        ("演講", datetime(2026, 10, 1, 6, 0), None),
    ]
    assert events[0].end == datetime(2026, 9, 15, 4, 0)


def test_term_for():
    assert term_for(datetime(2026, 12, 14)) == "115-1"
    assert term_for(datetime(2027, 1, 10)) == "115-1"
    assert term_for(datetime(2027, 3, 1)) == "115-2"
    assert term_for(datetime(2026, 8, 1)) == "115-1"


class E:
    def __init__(self, name, start, end, week):
        self.course_name, self.start, self.end, self.week, self.topic = name, start, end, week, ""


def test_match_overlap_needs_choice():
    a = E("A", datetime(2026, 1, 1, 1), datetime(2026, 1, 1, 3), 1)
    b = E("B", datetime(2026, 1, 1, 2), datetime(2026, 1, 1, 4), 2)
    assert match_course(datetime(2026, 1, 1, 1, 30), [a, b], 10)["course_name"] == "A"
    assert match_course(datetime(2026, 1, 1, 2, 30), [a, b], 10)["status"] == "ambiguous"
    assert match_course(datetime(2026, 1, 1, 0, 55), [a, b], 10)["status"] == "matched"   # 提早 5 分鐘開錄
    assert match_course(datetime(2026, 1, 1, 6), [a, b], 10)["status"] == "none"


def test_filename_strips_unsafe_chars():
    when = datetime(2026, 12, 14, 9)
    assert formatted_name(when, "115-1", "機器/學習", 14, "注意力 機制?", "wav") == "2026-12-14_115-1_機器-學習_第14週_注意力-機制.wav"


def test_full_width_punctuation_only_next_to_chinese():
    from voxlink.asr import _full_width
    assert _full_width("也就是RNN,還有LSTM? Hello, world!") == "也就是RNN，還有LSTM? Hello, world!"
    assert _full_width("早安 , 今天") == "早安，今天"
