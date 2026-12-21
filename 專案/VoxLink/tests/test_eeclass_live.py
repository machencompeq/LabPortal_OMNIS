import json
import struct
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from voxlink.api import create_app
from voxlink.eeclass import mentioned_dates, normalize, parse_slots
from voxlink.settings import Settings

A = {"Authorization": "Bearer a"}
W = {"Authorization": "Bearer w"}

# 依 VM 上真實 app_data.json 的格式縮小而成（課名、公告字樣照實際出現過的寫法）
APP_DATA = {
    "generated": "2026-12-14T11:01:21", "lastRun": "2026-12-14 11:01",
    "courses": [
        {"id": "1", "name": "電腦網路安全", "full": "電腦網路安全 Computer Network Security",
         "info": {"學期": "1151", "課程代碼": "IM6055*"}, "extra": ["/course/info/1"],
         "weeks": [{"n": i, "date": (date(2026, 9, 11) + timedelta(weeks=i - 1)).isoformat(),
                    "topic": f"主題{i}", "label": ""} for i in range(1, 16)]},
        {"id": "2", "name": "管理資訊系統", "full": "管理資訊系統", "info": {"學期": "1151"}, "extra": [],
         "weeks": [{"n": i, "date": (date(2026, 9, 7) + timedelta(weeks=i - 1)).isoformat(),
                    "topic": f"MIS {i}", "label": ""} for i in range(1, 13)]},
        {"id": "3", "name": "企業電腦網路", "full": "企業電腦網路", "info": {"學期": "1151"},
         "extra": ["/course/info/3"], "weeks": []},
    ],
    "pages": {
        "/course/info/1": {"kind": "課程資訊", "body": "課表 / 星期五 / 第六節(I-314), 第七節(I-314), 第八節(I-314)"},
        "/course/info/3": {"kind": "課程資訊", "body": "課表\n星期二 / 第六節(I1-404), 第七節(I1-404), 第八節(I1-404)"},
        "b1": {"kind": "公告", "cid": "1", "title": "今天颱風假停課暨下週期中考週正常上課公告",
               "body": "人氣: 20, 公告日期 10-23, 電腦網路安全", "first_seen": "2026-11-21T00:00:00"},
        "b2": {"kind": "公告", "cid": "1", "title": "今天（11/20)延後半小時，從2:30開始上課",
               "body": "公告日期 11-20", "first_seen": "2026-11-21T00:00:00"},
        "b3": {"kind": "公告", "cid": "2", "title": "補課通知", "body": "12/19（六）上午補課，地點不變。",
               "first_seen": "2026-12-14T00:00:00"},
        "b4": {"kind": "公告", "cid": "2", "title": "教室更換提醒", "body": "之後的上課教室都改至「志希館I-314」教室",
               "first_seen": "2026-09-30T00:00:00"},
    },
    "events": [{"type": "school", "kind": "停課", "title": "全校運動會（全校停課）", "start": "2026-11-11 00:00:00"},
               {"type": "school", "kind": "考試週", "title": "期末考週（12/21–24）", "start": "2026-12-21 00:00:00"}],
    "classes": [],
}


def test_slots_and_dates():
    assert parse_slots("星期五 / 第六節(I-314), 第七節(I-314), 第八節(I-314)") == [
        {"weekday": 4, "periods": ["6", "7", "8"], "start": "14:00", "end": "16:50", "room": "I-314"}]
    posted = date(2026, 12, 14)   # 週一
    assert mentioned_dates("下週四停課", posted) == [date(2026, 12, 24)]
    assert mentioned_dates("今天停課，12/18 補課", posted) == [date(2026, 12, 18), date(2026, 12, 14)]
    assert mentioned_dates("1/5 補課", posted) == [date(2027, 1, 5)]


def test_normalize_cancel_shift_makeup_and_slot_weeks():
    out = normalize(APP_DATA, today=date(2026, 12, 14))
    by = {(s["course"], s["date"]): s for s in out["sessions"]}
    assert out["terms"] == ["115-1"] and out["semester_start"] == "2026-09-07"
    typhoon = by[("電腦網路安全", "2026-10-23")]
    assert typhoon["status"] == "cancelled" and typhoon["start"] == "14:00"
    assert by[("電腦網路安全", "2026-11-20")]["start"] == "14:30"
    makeup = by[("管理資訊系統", "2026-12-19")]
    assert makeup["status"] == "makeup" and makeup["start"] is None
    # 企業電腦網路沒有每週日期，用課表推出每週二，週次照學期週算
    assert by[("企業電腦網路", "2026-12-15")]["week"] == 15
    assert by[("企業電腦網路", "2026-12-15")]["start"] == "14:00"
    room = next(n for n in out["notices"] if n["title"] == "教室更換提醒")
    assert room["kinds"] == ["makeup", "room"] or "room" in room["kinds"]


@pytest.fixture()
def app_with_eeclass(tmp_path):
    f = tmp_path / "app_data.json"
    f.write_text(json.dumps(APP_DATA, ensure_ascii=False), encoding="utf-8")
    app = create_app(Settings(data_dir=tmp_path / "d", admin_token="a", worker_token="w", eeclass_file=str(f),
                              eeclass_check_min=60))
    return app, TestClient(app), f


def up(c, when):
    r = c.post("/api/v1/recordings", headers=A, files={"file": ("x.m4a", b"aud", "audio/mp4")},
               data={"recorded_at": when})
    assert r.status_code == 201, r.text
    return r.json()


def test_eeclass_import_matches_and_respects_cancellation(app_with_eeclass):
    app, c, f = app_with_eeclass
    r = c.post("/api/v1/courses/import-eeclass", headers=A).json()
    assert r["event_count"] > 30
    friday = up(c, "2026-12-11T14:05:00+08:00")
    assert friday["course_name"] == "電腦網路安全" and friday["week"] == 14 and friday["course_confirmed"]
    monday = up(c, "2026-11-23T10:00:00+08:00")            # 只知道日期的課：當天只有它 → 對上
    assert monday["course_name"] == "管理資訊系統" and monday["week"] == 12
    typhoon = up(c, "2026-10-23T14:10:00+08:00")           # 停課那天還有錄音：不自動歸課
    assert typhoon["course_name"] == "" and "停課" in typhoon["match_note"]
    notices = c.get("/api/v1/courses/notices", headers=A).json()["notices"]
    assert any("颱風" in n["title"] for n in notices)


def test_new_announcement_rematches_but_keeps_manual_fixes(app_with_eeclass):
    app, c, f = app_with_eeclass
    c.post("/api/v1/courses/import-eeclass", headers=A)
    auto = up(c, "2026-12-18T14:05:00+08:00")
    manual = up(c, "2026-12-18T14:06:00+08:00")
    c.patch(f"/api/v1/recordings/{manual['id']}", headers=A, json={"course_name": "電腦網路安全", "week": 15})
    assert auto["course_name"] == "電腦網路安全"

    data = json.loads(f.read_text(encoding="utf-8"))
    data["pages"]["b9"] = {"kind": "公告", "cid": "1", "title": "12/18 停課", "body": "老師出國，本週五停課",
                           "first_seen": "2026-12-15T00:00:00"}
    f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert c.post("/api/v1/courses/import-eeclass", headers=A).json()["rematched"] == 1
    assert c.get(f"/api/v1/recordings/{auto['id']}", headers=A).json()["course_name"] == ""
    assert c.get(f"/api/v1/recordings/{manual['id']}", headers=A).json()["course_name"] == "電腦網路安全"


def test_manual_fix_for_rescheduled_class_and_non_course(app_with_eeclass):
    app, c, f = app_with_eeclass
    c.post("/api/v1/courses/import-eeclass", headers=A)
    rec = up(c, "2026-12-16T19:00:00+08:00")               # 週三晚上臨時改上課，課表沒有
    assert rec["course_name"] == ""
    r = c.patch(f"/api/v1/recordings/{rec['id']}", headers=A, json={
        "course_name": "企業電腦網路", "week": 15, "topic": "改時段補課", "recorded_at": "2026-12-16T19:05:00+08:00"})
    j = r.json()
    assert (j["course_name"], j["week"], j["topic"], j["match_source"]) == ("企業電腦網路", 15, "改時段補課", "manual")
    assert j["recorded_at"].startswith("2026-12-16T19:05")
    meeting = up(c, "2026-12-16T21:00:00+08:00")
    j = c.patch(f"/api/v1/recordings/{meeting['id']}", headers=A,
                json={"course_name": "", "course_confirmed": True, "topic": "實驗室會議"}).json()
    assert j["course_confirmed"] and j["filename"] == "2026-12-16_實驗室會議.m4a"


def test_manual_fix_can_go_back_to_automatic_matching(app_with_eeclass):
    app, c, f = app_with_eeclass
    c.post("/api/v1/courses/import-eeclass", headers=A)
    rec = up(c, "2026-12-11T14:05:00+08:00")
    c.patch(f"/api/v1/recordings/{rec['id']}", headers=A, json={"course_name": "企業電腦網路", "week": 3})
    # 改錄音時間 + 取消手動設定：依新時間重新對課表
    j = c.patch(f"/api/v1/recordings/{rec['id']}", headers=A,
                json={"course_confirmed": False, "recorded_at": "2026-12-15T14:10:00+08:00"}).json()
    assert (j["course_name"], j["week"], j["match_source"]) == ("企業電腦網路", 15, "schedule")
    j = c.patch(f"/api/v1/recordings/{rec['id']}", headers=A,
                json={"course_confirmed": False, "recorded_at": "2026-10-23T14:10:00+08:00"}).json()
    assert j["course_name"] == "" and not j["course_confirmed"] and "停課" in j["match_note"]


def test_course_list_for_a_day_marks_cancelled_sessions(app_with_eeclass):
    app, c, f = app_with_eeclass
    c.post("/api/v1/courses/import-eeclass", headers=A)
    events = c.get("/api/v1/courses", headers=A, params={"date": "2026-10-23"}).json()["events"]
    typhoon = [e for e in events if e["course_name"] == "電腦網路安全"]
    assert typhoon and typhoon[0]["cancelled"] and not typhoon[0]["all_day"]
    assert typhoon[0]["start"].startswith("2026-10-23T14:00")


def pcm(seconds: float) -> bytes:
    return struct.pack(f"<{int(seconds * 16000)}h", *([0] * int(seconds * 16000)))


def test_live_session_round_trip(tmp_path):
    c = TestClient(create_app(Settings(data_dir=tmp_path, admin_token="a", worker_token="w", live_idle_min=10)))
    rec = c.post("/api/v1/live", headers=A, json={"recorded_at": "2026-12-15T14:00:00+08:00"}).json()
    rid = rec["id"]
    assert rec["status"] == "live" and rec["live_status"] == "live"
    assert c.put(f"/api/v1/live/{rid}/chunks/0", headers=A, content=pcm(2)).json()["next_seq"] == 1
    assert c.put(f"/api/v1/live/{rid}/chunks/0", headers=A, content=pcm(2)).json()["duplicate"]   # 重送
    gap = c.put(f"/api/v1/live/{rid}/chunks/5", headers=A, content=pcm(2))
    assert gap.status_code == 409 and gap.json()["detail"]["next_seq"] == 1
    c.put(f"/api/v1/live/{rid}/chunks/1", headers=A, content=pcm(2))

    sess = c.get("/api/v1/worker/live", headers=W).json()["sessions"]
    assert sess == [{"id": rid, "live_status": "live", "samples": 64000, "done_samples": 0, "language": "zh"}]
    audio = c.get(f"/api/v1/worker/live/{rid}/audio", headers=W, params={"start": 16000, "max_samples": 16000})
    assert len(audio.content) == 32000
    r = c.post(f"/api/v1/worker/live/{rid}/segments", headers=W,
               json={"from_sample": 0, "to_sample": 48000, "segments": [{"start": 0, "end": 3, "text": "各位同學早安"}]})
    assert r.json()["done_samples"] == 48000
    stale = c.post(f"/api/v1/worker/live/{rid}/segments", headers=W,
                   json={"from_sample": 0, "to_sample": 48000, "segments": []})
    assert stale.status_code == 409
    segs = c.get(f"/api/v1/live/{rid}/segments", headers=A).json()
    assert [s["text"] for s in segs["segments"]] == ["各位同學早安"] and segs["received_s"] == 4.0

    stopped = c.post(f"/api/v1/live/{rid}/stop", headers=A).json()
    assert stopped["status"] == "queued" and stopped["duration_s"] == 4.0
    assert c.put(f"/api/v1/live/{rid}/chunks/2", headers=A, content=pcm(1)).status_code == 409
    job = c.post("/api/v1/worker/claim", headers=W, json={"worker_id": "w1"}).json()["job"]
    wav = c.get(f"/api/v1/worker/jobs/{job['id']}/audio", headers=W, params={"worker_id": "w1"}).content
    assert wav[:4] == b"RIFF" and len(wav) == 44 + 128000
    # 最後一段預覽送完 → 收尾、刪暫存 PCM
    c.post(f"/api/v1/worker/live/{rid}/segments", headers=W, json={"from_sample": 48000, "to_sample": 64000, "segments": []})
    assert not (tmp_path / "live" / f"{rid}.pcm").exists()
    assert c.get("/api/v1/worker/live", headers=W).json()["sessions"] == []


def test_live_abandoned_page_auto_stops(tmp_path):
    c = TestClient(create_app(Settings(data_dir=tmp_path, admin_token="a", worker_token="w", live_idle_min=0)))
    rid = c.post("/api/v1/live", headers=A, json={}).json()["id"]
    c.put(f"/api/v1/live/{rid}/chunks/0", headers=A, content=pcm(1))
    sess = c.get("/api/v1/worker/live", headers=W).json()["sessions"]
    assert sess[0]["live_status"] == "ended"
    rec = c.get(f"/api/v1/recordings/{rid}", headers=A).json()
    assert rec["status"] == "queued" and "自動結束" in rec["error"]


def test_live_partial_text_shows_until_committed(tmp_path):
    """需求 9：還沒定稿的暫定文字馬上看得到；正式段落寫入後暫定文字消失。"""
    c = TestClient(create_app(Settings(data_dir=tmp_path, admin_token="a", worker_token="w", secure_cookie=False)))
    rid = c.post("/api/v1/live", headers=A, json={}).json()["id"]
    c.put(f"/api/v1/live/{rid}/chunks/0", headers=A, content=pcm(1))
    assert c.post(f"/api/v1/worker/live/{rid}/partial", headers=W,
                  json={"from_sample": 0, "to_sample": 16000, "text": "各位同學"}).status_code == 200
    seg = c.get(f"/api/v1/live/{rid}/segments", headers=A).json()
    assert seg["partial"] == "各位同學" and seg["partial_s"] == 1.0
    assert c.post(f"/api/v1/worker/live/{rid}/partial", headers=W,
                  json={"from_sample": 0, "to_sample": 99999, "text": "x"}).status_code == 409
    c.post(f"/api/v1/worker/live/{rid}/segments", headers=W,
           json={"from_sample": 0, "to_sample": 16000, "segments": [{"start": 0, "end": 1, "text": "各位同學早"}]})
    seg = c.get(f"/api/v1/live/{rid}/segments", headers=A).json()
    assert seg["partial"] == "" and [s["text"] for s in seg["segments"]] == ["各位同學早"]
    kinds = [e["kind"] for e in c.get(f"/api/v1/recordings/{rid}/events", headers=A).json()["events"]]
    assert kinds == ["live"]


def test_courses_api_groups_by_term(app_with_eeclass):
    _app, c, _f = app_with_eeclass
    c.post("/api/v1/courses/import-eeclass", headers=A)
    r = c.get("/api/v1/courses", headers=A).json()
    assert r["terms"] == [{"term": "115-1", "courses": sorted(r["courses"])}]
    assert len(r["courses"]) == 3
