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
    assert rec["filename"] == "2026-12-15_115-1_機器學習_第14週_注意力機制.m4a"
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
