import io
import zipfile
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from voxlink.api import create_app
from voxlink.settings import Settings

ADMIN, WORKER, ND = "admin-t", "worker-t", "nd-t"
A = {"Authorization": f"Bearer {ADMIN}"}
W = {"Authorization": f"Bearer {WORKER}"}
N = {"Authorization": f"Bearer {ND}"}

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
SUMMARY:機器學習
DTSTART;TZID=Asia/Taipei:20260915T090000
DTEND;TZID=Asia/Taipei:20260915T120000
RRULE:FREQ=WEEKLY;BYDAY=TU;COUNT=18
END:VEVENT
BEGIN:VEVENT
SUMMARY:永續發展
DTSTART;TZID=Asia/Taipei:20260917T140000
DTEND;TZID=Asia/Taipei:20260917T170000
RRULE:FREQ=WEEKLY;BYDAY=TH;COUNT=18
END:VEVENT
END:VCALENDAR
"""
SEGS = [{"start": 0.0, "end": 3.2, "text": "各位同學早安"}, {"start": 3.2, "end": 7.0, "text": "今天講注意力機制"}]


@pytest.fixture()
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, admin_token=ADMIN, worker_token=WORKER,
                              notedistill_token=ND, secure_cookie=False))
    return TestClient(app)


def upload(client, when="2026-12-15T09:30:00+08:00", **form):
    r = client.post("/api/v1/recordings", headers=A, files={"file": ("lec.m4a", b"fake-audio", "audio/mp4")},
                    data={"recorded_at": when, **form})
    assert r.status_code == 201, r.text
    return r.json()


def run_worker(client, segments=SEGS):
    job = client.post("/api/v1/worker/claim", headers=W, json={"worker_id": "w1"}).json()["job"]
    assert job
    audio = client.get(f"/api/v1/worker/jobs/{job['id']}/audio", headers=W, params={"worker_id": "w1"})
    assert audio.content == b"fake-audio"
    r = client.post(f"/api/v1/worker/jobs/{job['id']}/result", headers=W,
                    json={"worker_id": "w1", "segments": segments, "model": "large-v3-turbo", "device": "cuda"})
    assert r.status_code == 200, r.text
    return job["id"]


def handoff(client, since=0):
    r = client.get("/api/v1/handoff/notedistill", headers=N, params={"since": since})
    assert r.status_code == 200
    return r.json()


def test_tokens_are_separate(client):
    assert client.get("/api/v1/recordings").status_code == 401
    assert client.get("/api/v1/recordings", headers=W).status_code == 401
    assert client.get("/api/v1/handoff/notedistill", headers=A).status_code == 401
    assert client.post("/api/v1/worker/claim", headers=N, json={"worker_id": "x"}).status_code == 401


def test_cookie_login(client):
    assert client.post("/api/v1/session", json={"token": "wrong"}).status_code == 401
    assert client.post("/api/v1/session", json={"token": ADMIN}).status_code == 200
    assert client.get("/api/v1/recordings").status_code == 200


def test_schedule_match_names_file_and_hands_off(client):
    r = client.post("/api/v1/courses/import", headers=A, files={"file": ("c.ics", ICS.encode(), "text/calendar")})
    assert r.json()["courses"] == ["機器學習", "永續發展"]
    rec = upload(client, topic="注意力機制")
    assert rec["course_name"] == "機器學習" and rec["week"] == 14 and rec["course_confirmed"]
    assert rec["term"] == "115-1"
    assert rec["filename"] == "2026-12-15_115-1_機器學習_第1堂_第14週_注意力機制.m4a"
    assert handoff(client)["events"] == []            # 還沒轉錄，不交

    run_worker(client)
    rec = client.get(f"/api/v1/recordings/{rec['id']}", headers=A).json()
    assert rec["status"] == "completed" and rec["transcript_version"] == 1 and rec["distill_published"]
    ev = handoff(client)["events"]
    assert [(e["kind"], e["version"], e["path"]) for e in ev] == [("upsert", 1, ["115-1", "機器學習", "第 14 週"])]

    doc = client.get(f"/api/v1/handoff/notedistill/{rec['id']}", headers=N).json()
    assert doc["source_type"] == "voxlink" and doc["version"] == 1
    assert "各位同學早安今天講注意力機制" in doc["markdown"]
    assert "**[00:00:00]**" in doc["markdown"]


def test_unmatched_waits_for_course_then_hands_off(client):
    rec = upload(client, when="2026-12-13T20:00:00+08:00")
    assert rec["course_name"] == "" and not rec["course_confirmed"]
    assert rec["filename"] == "2026-12-13_未匹配課程_錄音.m4a"
    run_worker(client)
    assert client.get(f"/api/v1/recordings/{rec['id']}", headers=A).json()["status"] == "needs_review"
    assert handoff(client)["events"] == []

    r = client.patch(f"/api/v1/recordings/{rec['id']}", headers=A, json={"course_name": "資料庫系統", "week": 13})
    assert r.json()["status"] == "completed"
    assert [e["kind"] for e in handoff(client)["events"]] == ["upsert"]


def test_switch_off_edit_and_delete_emit_retract(client):
    rec = upload(client, course_name="機器學習", week=14)
    run_worker(client)
    rid = rec["id"]
    cur = handoff(client)["next_cursor"]

    # 修訂逐字稿 → 新版本
    client.put(f"/api/v1/recordings/{rid}/transcript", headers=A, json={"segments": SEGS[:1]})
    ev = handoff(client, cur)
    assert [(e["kind"], e["version"]) for e in ev["events"]] == [("upsert", 2)]
    cur = ev["next_cursor"]

    # 改週次 → 舊路徑撤回、新路徑上架
    client.patch(f"/api/v1/recordings/{rid}", headers=A, json={"week": 15})
    ev = handoff(client, cur)
    assert [(e["kind"], e["path"][2]) for e in ev["events"]] == [("retract", "第 14 週"), ("upsert", "第 15 週")]
    cur = ev["next_cursor"]

    # 關掉送去蒸餾 → 撤回，取內容回 410
    client.patch(f"/api/v1/recordings/{rid}", headers=A, json={"send_to_distill": False})
    assert [e["kind"] for e in handoff(client, cur)["events"]] == ["retract"]
    assert client.get(f"/api/v1/handoff/notedistill/{rid}", headers=N).status_code == 410

    # 再打開 → 重新上架；刪除 → 撤回
    client.patch(f"/api/v1/recordings/{rid}", headers=A, json={"send_to_distill": True})
    cur = handoff(client)["next_cursor"]
    assert client.delete(f"/api/v1/recordings/{rid}", headers=A).status_code == 204
    assert [e["kind"] for e in handoff(client, cur)["events"]] == ["retract"]
    assert client.get(f"/api/v1/recordings/{rid}", headers=A).status_code == 404


def test_send_to_distill_defaults_on(client):
    assert upload(client)["send_to_distill"] is True


def test_worker_fail_retries_then_fails(client):
    rec = upload(client)
    for attempt in range(3):
        job = client.post("/api/v1/worker/claim", headers=W, json={"worker_id": "w1"}).json()["job"]
        assert job["id"] == rec["id"]
        st = client.post(f"/api/v1/worker/jobs/{job['id']}/fail", headers=W,
                         json={"worker_id": "w1", "error": "CUDA out of memory"}).json()["status"]
    assert st == "failed"
    assert client.post("/api/v1/worker/claim", headers=W, json={"worker_id": "w1"}).json()["job"] is None


def test_other_worker_cannot_post_result(client):
    rec = upload(client)
    client.post("/api/v1/worker/claim", headers=W, json={"worker_id": "w1"})
    r = client.post(f"/api/v1/worker/jobs/{rec['id']}/result", headers=W, json={"worker_id": "w2", "segments": SEGS})
    assert r.status_code == 409


def test_transcript_formats(client):
    rec = upload(client, course_name="機器學習", week=14)
    run_worker(client)
    srt = client.get(f"/api/v1/recordings/{rec['id']}/transcript", headers=A, params={"format": "srt"}).text
    assert srt.startswith("1\n00:00:00,000 --> 00:00:03,200\n各位同學早安")
    vtt = client.get(f"/api/v1/recordings/{rec['id']}/transcript", headers=A, params={"format": "vtt"}).text
    assert vtt.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:03.200")


def test_recordings_archive_includes_all_audio_and_transcripts(client):
    first = upload(client, course_name="機器學習", week=14)
    run_worker(client)
    second = upload(client, when="2026-12-20T20:00:00+08:00")
    run_worker(client)
    third = upload(client, when="2026-12-21T20:00:00+08:00")
    run_worker(client)

    assert client.post("/api/v1/recordings/archive", json={"include_all": True}).status_code == 401
    response = client.post("/api/v1/recordings/archive", headers=A,
                           json={"recordings": [{"id": first["id"], "transcript_format": "vtt"},
                                                {"id": second["id"], "transcript_format": "txt"}]})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        first_folder = first["filename"].rsplit(".", 1)[0]
        second_folder = second["filename"].rsplit(".", 1)[0]
        assert f"{first_folder}/{first['filename'].rsplit('.', 1)[0]}.vtt" in names
        assert f"{second_folder}/{second['filename'].rsplit('.', 1)[0]}.txt" in names
        assert not any(name.startswith(f"{third['filename'].rsplit('.', 1)[0]}/") for name in names)
        assert all(name.endswith((".vtt", ".txt")) for name in names)
        vtt = archive.read(f"{first_folder}/{first['filename'].rsplit('.', 1)[0]}.vtt").decode("utf-8")
        assert "各位同學早安" in vtt

    all_response = client.post("/api/v1/recordings/archive", headers=A,
                               json={"include_all": True,
                                     "recordings": [{"id": first["id"], "transcript_format": "srt"}],
                                     "default_transcript_format": "md"})
    assert all_response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(all_response.content)) as archive:
        names = archive.namelist()
        assert any(name.startswith(f"{third['filename'].rsplit('.', 1)[0]}/") for name in names)
        assert any(name.endswith(".md") for name in names)
        assert any(name.endswith(".srt") for name in names)
        assert all(name.endswith((".md", ".srt")) for name in names)


def test_archive_packs_only_what_each_row_selected(client):
    done = upload(client, course_name="機器學習", week=14)
    run_worker(client)
    queued = upload(client, when="2026-12-20T20:00:00+08:00")      # 還沒轉錄：只能打包錄音
    r = client.post("/api/v1/recordings/archive", headers=A, json={"recordings": [
        {"id": done["id"], "audio": False, "transcript": True, "transcript_format": "srt"},
        {"id": queued["id"], "audio": True, "transcript": False}]})
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
        names = set(archive.namelist())
    done_stem, queued_stem = done["filename"].rsplit(".", 1)[0], queued["filename"].rsplit(".", 1)[0]
    assert names == {f"{done_stem}/{done_stem}.srt", f"{queued_stem}/{queued['filename']}"}
    r = client.post("/api/v1/recordings/archive", headers=A,
                    json={"recordings": [{"id": queued["id"], "audio": False, "transcript": True}]})
    assert r.status_code == 404


def test_rejects_non_audio_and_oversize(client, tmp_path):
    r = client.post("/api/v1/recordings", headers=A, files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415
    small = TestClient(create_app(Settings(data_dir=tmp_path / "s", admin_token=ADMIN, max_upload_mb=1)))
    r = small.post("/api/v1/recordings", headers=A, files={"file": ("a.wav", b"0" * (1024 * 1024 + 1), "audio/wav")})
    assert r.status_code == 413
    assert not any((tmp_path / "s" / "audio").rglob("*.wav"))


def test_open_access_needs_no_login_but_worker_still_does(tmp_path):
    """VOXLINK_OPEN_ACCESS=1：網頁不用金鑰；worker 與 NoteDistill 介面仍要金鑰。"""
    c = TestClient(create_app(Settings(data_dir=tmp_path, admin_token=ADMIN, worker_token=WORKER,
                                       notedistill_token="nd", open_access=True)))
    assert c.get("/api/v1/recordings").status_code == 200
    assert c.post("/api/v1/worker/claim", json={"worker_id": "w"}).status_code == 401
    assert c.get("/api/v1/handoff/notedistill").status_code == 401


def test_same_course_recordings_get_session_numbers(client):
    """需求 3：同學期同課程依錄音時間編第 N 堂；同一天錄兩段也不重複。沒課程的同一天第 2 段起加第 N 段。"""
    client.post("/api/v1/courses/import", headers=A, files={"file": ("c.ics", ICS.encode(), "text/calendar")})
    late = upload(client, when="2026-12-15T11:00:00+08:00")     # 同一天第二段
    early = upload(client, when="2026-12-15T09:10:00+08:00")
    first = upload(client, when="2026-12-08T09:30:00+08:00")    # 上週
    names = {r["id"]: r for r in client.get("/api/v1/recordings", headers=A).json()["recordings"]}
    assert [names[x["id"]]["session_no"] for x in (first, early, late)] == [1, 2, 3]
    assert "_機器學習_第2堂_第14週" in names[early["id"]]["filename"]
    assert "_機器學習_第3堂_第14週" in names[late["id"]]["filename"]
    assert len({r["filename"] for r in names.values()}) == 3
    a = upload(client, when="2026-12-13T20:00:00+08:00")
    b = upload(client, when="2026-12-13T21:00:00+08:00")
    got = {r["id"]: r["filename"] for r in client.get("/api/v1/recordings", headers=A).json()["recordings"]}
    assert got[a["id"]] == "2026-12-13_未匹配課程_錄音.m4a"
    assert got[b["id"]] == "2026-12-13_未匹配課程_錄音_第2段.m4a"
    client.delete(f"/api/v1/recordings/{first['id']}", headers=A)     # 刪掉後重排
    assert client.get(f"/api/v1/recordings/{early['id']}", headers=A).json()["session_no"] == 1


def test_queue_shows_running_and_waiting_with_task_ids(client):
    """需求 1：佇列看得到正在轉的、排隊的順序與 task ID；需求 2：每個檔有自己的轉錄紀錄。"""
    one = upload(client, when="2026-12-13T20:00:00+08:00")
    two = upload(client, when="2026-12-14T20:00:00+08:00")
    q = client.get("/api/v1/queue", headers=A).json()
    assert q["running"] == [] and [(w["task_id"], w["position"]) for w in q["waiting"]] == [
        (f"VL-{one['id']}", 1), (f"VL-{two['id']}", 2)]
    job = client.post("/api/v1/worker/claim", headers=W, json={"worker_id": "w1", "info": {"device": "cuda"}}).json()["job"]
    assert job["id"] == one["id"]
    r = client.post(f"/api/v1/worker/jobs/{job['id']}/progress", headers=W,
                    json={"worker_id": "w1", "done_s": 120, "total_s": 600})
    assert r.status_code == 200
    q = client.get("/api/v1/queue", headers=A).json()
    assert [r["task_id"] for r in q["running"]] == [f"VL-{one['id']}"]
    assert q["running"][0]["progress"]["done_s"] == 120 and q["running"][0]["progress"]["total_s"] == 600
    assert [(w["task_id"], w["position"]) for w in q["waiting"]] == [(f"VL-{two['id']}", 1)]
    assert q["workers"][0]["worker_id"] == "w1" and q["workers"][0]["state"] == "busy" and q["workers"][0]["online"]
    client.post(f"/api/v1/worker/jobs/{job['id']}/fail", headers=W, json={"worker_id": "w1", "error": "boom"})
    run_worker(client)          # 第二次領到的還是 one（建立時間較早）
    ev = client.get(f"/api/v1/recordings/{one['id']}/events", headers=A).json()
    assert ev["task_id"] == f"VL-{one['id']}"
    assert [e["kind"] for e in ev["events"]] == ["uploaded", "queued", "started", "progress", "failed", "started", "completed"]
    assert ev["events"][4]["attempt"] == 1 and ev["events"][6]["attempt"] == 2
    assert "boom" in ev["events"][4]["message"]
    q = client.get("/api/v1/queue", headers=A).json()
    assert q["running"] == [] and [r["task_id"] for r in q["recent"]] == [f"VL-{one['id']}"]


def test_worker_heartbeat_reports_waiting_reason(client):
    r = client.post("/api/v1/worker/heartbeat", headers=W, json={"worker_id": "w1", "state": "waiting", "reason": "上課中"})
    assert r.status_code == 200
    w = client.get("/api/v1/queue", headers=A).json()["workers"][0]
    assert (w["state"], w["reason"], w["online"]) == ("waiting", "上課中", True)
    assert client.post("/api/v1/worker/heartbeat", headers=A, json={"worker_id": "x"}).status_code == 401


def test_archive_selected_contains_exactly_selection(client):
    """需求 5：只打包所選的那幾筆，沒選的不會混進去。"""
    recs = [upload(client, when=f"2026-12-1{i}T20:00:00+08:00") for i in range(3)]
    for _ in recs:
        run_worker(client)
    chosen = [recs[0], recs[2]]
    r = client.post("/api/v1/recordings/archive", headers=A, json={"recordings": [
        {"id": x["id"], "audio": True, "transcript": True, "transcript_format": "txt"} for x in chosen]})
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
        names = set(archive.namelist())
    current = {x["id"]: x for x in client.get("/api/v1/recordings", headers=A).json()["recordings"]}
    want = set()
    for x in chosen:
        name = current[x["id"]]["filename"]
        stem = name.rsplit(".", 1)[0]
        want |= {f"{stem}/{name}", f"{stem}/{stem}.txt"}
    assert names == want


# ── 沒帶錄音時間的上傳（iPhone 捷徑）：從檔案找錄音時間 ─────────────────────────
def m4a_made_at(when_utc: datetime, version: int = 0) -> bytes:
    """最小的 m4a：ftyp、mdat、moov(mvhd)。語音備忘錄的 moov 也在檔尾。"""
    import struct
    seconds = int((when_utc - datetime(1904, 1, 1)).total_seconds())
    body = (struct.pack(">B3xQQIQ", 1, seconds, seconds, 1000, 0) if version else struct.pack(">B3xIIII", 0, seconds, seconds, 1000, 0)) + b"\0" * 80
    box = lambda kind, data: struct.pack(">I4s", len(data) + 8, kind) + data  # noqa: E731
    return box(b"ftyp", b"M4A \0\0\0\0") + box(b"mdat", b"\x11" * 64) + box(b"moov", box(b"mvhd", body))


def test_upload_without_time_reads_it_from_the_file(client):
    client.post("/api/v1/courses/import", headers=A, files={"file": ("c.ics", ICS.encode(), "text/calendar")})
    for version in (0, 1):   # 2026-12-15 09:40 台灣時間 = 01:40 UTC，週二的機器學習
        r = client.post("/api/v1/recordings", headers=A,
                        files={"file": ("新錄音 5.m4a", m4a_made_at(datetime(2026, 12, 15, 1, 40), version), "audio/x-m4a")})
        assert r.status_code == 201, r.text
        rec = r.json()
        assert rec["recorded_at"].startswith("2026-12-15T09:40"), rec["recorded_at"]
        assert rec["course_name"] == "機器學習" and rec["term"] == "115-1"


def test_upload_without_time_falls_back_to_filename_then_now(client):
    client.post("/api/v1/courses/import", headers=A, files={"file": ("c.ics", ICS.encode(), "text/calendar")})
    named = client.post("/api/v1/recordings", headers=A, files={"file": ("20261217_141000.m4a", b"not-really-m4a", "audio/mp4")}).json()
    assert named["recorded_at"].startswith("2026-12-17T14:10") and named["course_name"] == "永續發展"
    for junk in (b"\0\0\0\x08moov", b"\xff" * 40, m4a_made_at(datetime(1999, 1, 1))):   # 壞檔、太舊的時間：不能出錯，用上傳時間
        r = client.post("/api/v1/recordings", headers=A, files={"file": ("memo.m4a", junk, "audio/mp4")})
        assert r.status_code == 201, r.text
        assert r.json()["recorded_at"][:4] >= "2026"


def test_given_time_still_wins_over_the_file(client):
    rec = client.post("/api/v1/recordings", headers=A, data={"recorded_at": "2026-12-16T10:00:00+08:00"},
                      files={"file": ("a.m4a", m4a_made_at(datetime(2026, 12, 15, 1, 40)), "audio/mp4")}).json()
    assert rec["recorded_at"].startswith("2026-12-16T10:00")
