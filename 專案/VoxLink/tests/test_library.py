"""學習資料庫（/api/v1/library）測試。"""
import io
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from voxlink.api import create_app
from voxlink.models import LibCourse, LibItem, LibTerm, LibVersion, Recording, User
from voxlink.naming import term_for
from voxlink.settings import Settings

ADMIN = "admin-t"
A = {"Authorization": f"Bearer {ADMIN}"}
L = "/api/v1/library"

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
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 40
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def make_client(tmp_path, **kw):
    app = create_app(Settings(data_dir=tmp_path, admin_token=ADMIN, worker_token="w", notedistill_token="n",
                              secure_cookie=False, **kw))
    return TestClient(app)


@pytest.fixture()
def client(tmp_path):
    return make_client(tmp_path)


def import_ics(client):
    r = client.post("/api/v1/courses/import", headers=A, files={"file": ("c.ics", ICS.encode(), "text/calendar")})
    assert r.status_code == 200, r.text


def tree(client, **params):
    r = client.get(f"{L}/tree", headers=A, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def course_id(client, name, term=None):
    t = tree(client)
    if term:
        t = tree(client, term_id=next(x["id"] for x in t["terms"] if x["code"] == term))
    return next(c["id"] for c in t["courses"] if c["name"] == name)


def add_item(client, filename="講義.pdf", content=PDF, **data):
    r = client.post(f"{L}/items", headers=A, files={"file": (filename, content, "application/octet-stream")},
                    data={k: (json.dumps(v, ensure_ascii=False) if isinstance(v, list) else str(v))
                          for k, v in data.items()})
    assert r.status_code == 201, r.text
    return r.json()


def stored_files(tmp_path):
    return [p for p in (tmp_path / "library").rglob("*") if p.is_file() and p.parent.name != "tmp"]


def test_needs_owner(client, tmp_path):
    # 沒權限的人做不到：不帶金鑰、帶錯金鑰都擋下，也不會留下檔案
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer w"}):
        assert client.get(f"{L}/tree", headers=headers).status_code == 401
        assert client.post(f"{L}/items", headers=headers, files={"file": ("a.txt", b"x")}).status_code == 401
        assert client.get(f"/learn/api/v1/library/items", headers=headers).status_code == 401
    assert stored_files(tmp_path) == []


def test_responses_not_cached(client):
    it = add_item(client)["item"]
    assert client.get(f"{L}/tree", headers=A).headers["cache-control"] == "private, no-store"
    r = client.get(f"{L}/items/{it['id']}/download", headers=A)
    assert r.headers["cache-control"] == "private, no-store"


def test_multi_term_tree_from_schedule_and_recordings(client):
    import_ics(client)
    # 上學期的錄音（手動指定課程）→ 自動出現 114-2 學期與那門課
    r = client.post("/api/v1/recordings", headers=A, files={"file": ("old.m4a", b"a", "audio/mp4")},
                    data={"recorded_at": "2026-04-07T10:00:00+08:00", "course_name": "統計學", "week": 7})
    assert r.status_code == 201 and r.json()["term"] == "114-2"

    t = tree(client)
    codes = [x["code"] for x in t["terms"]]
    assert {"115-1", "114-2"} <= set(codes)
    assert codes.index("115-1") < codes.index("114-2")             # 新學期在前
    assert t["term"]["code"] == term_for(__import__("datetime").datetime.now())
    t1 = tree(client, term_id=next(x["id"] for x in t["terms"] if x["code"] == "115-1"))
    assert sorted(c["name"] for c in t1["courses"]) == ["機器學習", "永續發展"]
    assert t1["term"]["week1_date"] == "2026-09-14"                # 第 1 週的星期一
    old = tree(client, term_id=next(x["id"] for x in t["terms"] if x["code"] == "114-2"))
    assert [(c["name"], c["recordings"]) for c in old["courses"]] == [("統計學", 1)]

    # 同步是冪等的：再叫一次不會多出課程
    again = tree(client, term_id=t1["term"]["id"])
    assert len(again["courses"]) == 2

    # 手動新增學期、改名、封存
    r = client.post(f"{L}/terms", headers=A, json={"code": "113-1"})
    assert r.status_code == 201 and r.json()["start_date"] == "2024-08-01"
    assert client.post(f"{L}/terms", headers=A, json={"code": "113-1"}).status_code == 409
    assert client.post(f"{L}/terms", headers=A, json={"code": "abc"}).status_code == 422
    r = client.patch(f"{L}/terms/{r.json()['id']}", headers=A, json={"name": "大三上", "archived": True})
    assert r.json()["name"] == "大三上" and r.json()["archived"]

    # 課程改名後，同步不會再用原名補建一門
    mid = course_id(client, "機器學習", "115-1")
    client.patch(f"{L}/courses/{mid}", headers=A, json={"name": "ML", "subject": "機器學習"})
    assert sorted(c["name"] for c in tree(client, term_id=t1["term"]["id"])["courses"]) == ["ML", "永續發展"]


def test_upload_versions_and_dedupe(client, tmp_path):
    import_ics(client)
    cid = course_id(client, "機器學習", "115-1")
    res = add_item(client, "第3週講義.pdf", PDF, course_id=cid, kind="material", week=3)
    item = res["item"]
    assert item["title"] == "第3週講義" and item["current_version"] == 1 and item["week"] == 3
    assert item["file"]["mime"] == "application/pdf" and item["file"]["preview"] == "pdf"
    assert "機器學習" in res["message"] and "第 3 週" in res["message"]

    iid = item["id"]
    r = client.post(f"{L}/items/{iid}/versions", headers=A, files={"file": ("v2.pdf", PDF + b"% v2\n")},
                    data={"note": "補上第 5 頁"})
    assert r.status_code == 201 and r.json()["item"]["current_version"] == 2
    # 和目前版本一模一樣 → 不新增版本
    r = client.post(f"{L}/items/{iid}/versions", headers=A, files={"file": ("again.pdf", PDF + b"% v2\n")})
    assert r.status_code == 200 and r.json()["unchanged"]

    vs = client.get(f"{L}/items/{iid}/versions", headers=A).json()["versions"]
    assert [v["version"] for v in vs] == [2, 1] and vs[0]["note"] == "補上第 5 頁"
    assert client.get(f"{L}/items/{iid}/versions/1/download", headers=A).content == PDF
    assert client.get(f"{L}/items/{iid}/download", headers=A).content == PDF + b"% v2\n"

    # 另一份資料傳同樣內容：檔案只存一份，回報重複
    res2 = add_item(client, "copy.pdf", PDF, course_id=cid, kind="past_exam")
    assert res2["duplicates"] == [{"item_id": iid, "title": "第3週講義"}]
    assert len(stored_files(tmp_path)) == 2
    for p in stored_files(tmp_path):
        assert p.name not in ("第3週講義.pdf", "copy.pdf") and len(p.name) == 64   # 依 sha256 存，不用使用者檔名
    assert not list((tmp_path / "library" / "tmp").iterdir())


def test_typed_markdown_note_and_search(client):
    r = client.post(f"{L}/items", headers=A, data={"text": "# 注意力機制\n\nQ、K、V 的意思", "title": "上課筆記",
                                                   "kind": "note", "tags": "期末,重點"})
    assert r.status_code == 201, r.text
    it = r.json()["item"]
    assert it["file"]["mime"] == "text/markdown" and it["file"]["preview"] == "markdown"
    assert it["file"]["original_filename"] == "上課筆記.md" and it["tags"] == ["期末", "重點"]
    detail = client.get(f"{L}/items/{it['id']}", headers=A).json()
    assert detail["text_content"].startswith("# 注意力機制") and detail["where"] == "收件匣"

    def search(q):
        return [x["id"] for x in client.get(f"{L}/items", headers=A, params={"q": q}).json()["items"]]
    assert search("注意力") == [it["id"]]       # 內文
    assert search("重點") == [it["id"]]         # 標籤（中文）
    assert search("沒有這個字") == []
    assert search("100%") == []                 # 萬用字元被跳脫

    # 改內容 = 新版本
    r = client.post(f"{L}/items/{it['id']}/versions", headers=A, data={"text": "# 注意力機制\n\n補充 softmax"})
    assert r.status_code == 201 and r.json()["item"]["current_version"] == 2
    assert search("softmax") == [it["id"]]


def test_mime_sniffed_and_risky_types_only_attachment(client):
    # 副檔名騙人的 HTML → 判成 text/html，只能下載
    evil = add_item(client, "photo.png", b"<html><script>alert(1)</script></html>")["item"]
    assert evil["file"]["mime"] == "text/html" and evil["file"]["risky"] and evil["file"]["preview"] == "none"
    r = client.get(f"{L}/items/{evil['id']}/download", headers=A, params={"inline": 1})
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in r.headers["content-security-policy"]

    svg = add_item(client, "圖.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>')["item"]
    assert svg["file"]["mime"] == "image/svg+xml"
    r = client.get(f"{L}/items/{svg['id']}/download", headers=A, params={"inline": 1})
    assert r.headers["content-disposition"].startswith("attachment")

    # 真的 PNG 取名 .txt → 判成圖片，可以內嵌顯示
    img = add_item(client, "板書.txt", PNG)["item"]
    assert img["file"]["mime"] == "image/png" and img["file"]["preview"] == "image"
    r = client.get(f"{L}/items/{img['id']}/download", headers=A, params={"inline": 1})
    assert r.headers["content-disposition"].startswith("inline") and r.headers["content-type"] == "image/png"
    assert "filename*=UTF-8''%E6%9D%BF%E6%9B%B8.txt" in r.headers["content-disposition"]   # RFC 5987

    pdf = add_item(client, "a.pdf", PDF)["item"]
    r = client.get(f"{L}/items/{pdf['id']}/download", headers=A, params={"inline": 1})
    assert r.headers["content-disposition"].startswith("inline") and r.headers["content-type"] == "application/pdf"
    # 不帶 inline 一律附件
    r = client.get(f"{L}/items/{pdf['id']}/download", headers=A)
    assert r.headers["content-disposition"].startswith("attachment")

    # Word（zip 容器）看內容判斷
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", "<w/>")
    doc = add_item(client, "報告.zip", buf.getvalue())["item"]
    assert doc["file"]["mime"].endswith("wordprocessingml.document")


def test_size_limit(tmp_path):
    client = make_client(tmp_path, library_max_mb=1)
    r = client.post(f"{L}/items", headers=A, files={"file": ("big.bin", b"x" * (1024 * 1024 + 10))})
    assert r.status_code == 413
    assert stored_files(tmp_path) == [] and not list((tmp_path / "library" / "tmp").iterdir())
    r = client.post(f"{L}/items", headers=A, files={"file": ("ok.bin", b"x" * 1000)})
    assert r.status_code == 201

    # 不標長度（chunked）的上傳也在串流中途擋下
    def body():
        yield b'--B\r\nContent-Disposition: form-data; name="file"; filename="big.bin"\r\n\r\n'
        for _ in range(20):
            yield b"y" * 100_000
        yield b"\r\n--B--\r\n"
    r = client.post(f"{L}/items", headers={**A, "content-type": "multipart/form-data; boundary=B"}, content=body())
    assert r.status_code == 413
    assert len(stored_files(tmp_path)) == 1 and not list((tmp_path / "library" / "tmp").iterdir())


def test_week_derived_from_schedule(client):
    import_ics(client)
    cid = course_id(client, "機器學習", "115-1")
    # 2026-09-29 週二上課 = 第 3 週；週四（課後兩天）也算第 3 週
    a = add_item(client, "a.pdf", PDF + b"a", course_id=cid, kind="note", date="2026-09-29")["item"]
    assert a["week"] == 3 and a["week_auto"]
    b = add_item(client, "b.pdf", PDF + b"b", course_id=cid, kind="note", date="2026-10-01")["item"]
    assert b["week"] == 3
    # 改日期 → 推算的週次跟著改
    r = client.patch(f"{L}/items/{a['id']}", headers=A, json={"date": "2026-10-06"})
    assert r.json()["week"] == 4 and r.json()["week_auto"]
    # 手動指定週次後，改日期不再覆蓋
    client.patch(f"{L}/items/{a['id']}", headers=A, json={"week": 9})
    r = client.patch(f"{L}/items/{a['id']}", headers=A, json={"date": "2026-10-13"})
    assert r.json()["week"] == 9 and not r.json()["week_auto"]
    # 課表沒涵蓋的日期：用學期第 1 週起算
    c = add_item(client, "c.pdf", PDF + b"c", course_id=cid, kind="note", date="2027-01-26")["item"]
    assert c["week"] == 20


def test_inbox_and_suggestions(client):
    import_ics(client)
    res = add_item(client, "機器學習_補充.pdf", PDF, kind="material")
    assert res["item"]["course_id"] is None and res["message"].startswith("已存入 收件匣")
    assert res["suggestions"][0]["name"] == "機器學習"
    # 只靠日期：那天（週四）有永續發展
    res = add_item(client, "IMG_0001.jpg", PNG, date="2026-09-17")
    assert [x["name"] for x in res["suggestions"]] == ["永續發展"]
    assert tree(client)["inbox"] == 2
    assert len(client.get(f"{L}/items", headers=A, params={"inbox": 1}).json()["items"]) == 2
    # 移到課程
    cid = res["suggestions"][0]["course_id"]
    r = client.patch(f"{L}/items/{res['item']['id']}", headers=A, json={"course_id": cid})
    assert r.json()["course_name"] == "永續發展" and r.json()["week"] == 1
    assert tree(client)["inbox"] == 1


def test_recordings_merged_read_only(client):
    import_ics(client)
    r = client.post("/api/v1/recordings", headers=A, files={"file": ("lec.m4a", b"audio", "audio/mp4")},
                    data={"recorded_at": "2026-09-15T09:30:00+08:00", "topic": "導論"})
    rec = r.json()
    assert rec["course_name"] == "機器學習" and rec["week"] == 1
    cid = course_id(client, "機器學習", "115-1")
    add_item(client, "w1.pdf", PDF, course_id=cid, week=1, kind="slides")

    weeks = client.get(f"{L}/courses/{cid}/weeks", headers=A).json()
    w1 = weeks["weeks"][0]
    assert w1["week"] == 1 and w1["sessions"][0]["date"] == "2026-09-15"
    assert [x["title"] for x in w1["items"]] == ["w1"]
    assert len(w1["recordings"]) == 1
    v = w1["recordings"][0]
    assert v["readonly"] and v["type"] == "recording" and v["id"] == rec["id"]
    assert v["links"] == {"audio": f"recordings/{rec['id']}/audio"}     # 還沒逐字稿
    assert len(weeks["weeks"]) == 18
    # 錄音沒有被複製成資料；資料庫 API 也改不到錄音
    assert client.get(f"{L}/items", headers=A).json()["total"] == 1
    assert client.get(f"/api/v1/recordings/{rec['id']}", headers=A).json()["course_name"] == "機器學習"
    assert tree(client, term_id=weeks["term"]["id"])["courses"][0]["recordings"] == 1


def test_soft_delete_keeps_versions_and_files(client, tmp_path):
    it = add_item(client)["item"]
    assert client.delete(f"{L}/items/{it['id']}", headers=A).status_code == 204
    assert client.get(f"{L}/items/{it['id']}", headers=A).status_code == 404
    assert client.get(f"{L}/items/{it['id']}/download", headers=A).status_code == 404
    assert client.get(f"{L}/items", headers=A).json()["total"] == 0
    with client.app.state.sessions() as s:
        row = s.get(LibItem, it["id"])
        assert row.deleted_at is not None
        assert s.query(LibVersion).filter_by(item_id=row.id).count() == 1
    assert len(stored_files(tmp_path)) == 1


def test_owner_scoping(client, tmp_path):
    import_ics(client)
    mine = add_item(client, "mine.pdf", PDF)["item"]
    with client.app.state.sessions() as s:
        s.add(User(id=2, name="別人"))
        t = LibTerm(owner_id=2, code="115-1", name="x", start_date=date(2026, 8, 1))
        s.add(t)
        s.flush()
        c = LibCourse(owner_id=2, term_id=t.id, name="機器學習", origin_name="機器學習", subject="機器學習")
        s.add(c)
        s.flush()
        other = LibItem(owner_id=2, course_id=c.id, kind="past_exam", title="別人的考古題", current_version=1)
        s.add(other)
        s.flush()
        s.add(LibVersion(item_id=other.id, version=1, sha256=mine["file"]["sha256"], size=1, mime="application/pdf",
                         original_filename="x.pdf", storage_key=f"{mine['file']['sha256'][:2]}/{mine['file']['sha256']}"))
        from datetime import datetime
        s.add(Recording(owner_id=2, original_filename="o.m4a", recorded_at=datetime(2026, 9, 15, 1, 30),
                        term="115-1", course_name="機器學習", week=1))
        s.commit()
        other_id, other_course, other_term = other.id, c.id, t.id

    ids = [x["id"] for x in client.get(f"{L}/items", headers=A).json()["items"]]
    assert ids == [mine["id"]]
    assert client.get(f"{L}/items/{other_id}", headers=A).status_code == 404
    assert client.get(f"{L}/items/{other_id}/download", headers=A).status_code == 404
    assert client.patch(f"{L}/items/{other_id}", headers=A, json={"title": "x"}).status_code == 404
    assert client.delete(f"{L}/items/{other_id}", headers=A).status_code == 404
    assert client.post(f"{L}/items/{other_id}/versions", headers=A, data={"text": "x"}).status_code == 404
    assert client.patch(f"{L}/courses/{other_course}", headers=A, json={"name": "x"}).status_code == 404
    assert client.get(f"{L}/courses/{other_course}/weeks", headers=A).status_code == 404
    assert client.patch(f"{L}/terms/{other_term}", headers=A, json={"name": "x"}).status_code == 404
    assert client.get(f"{L}/tree", headers=A, params={"term_id": other_term}).status_code == 404
    # 不能把自己的資料掛到別人的課程或題目下
    assert client.patch(f"{L}/items/{mine['id']}", headers=A, json={"course_id": other_course}).status_code == 404
    assert client.patch(f"{L}/items/{mine['id']}", headers=A, json={"parent_item_id": other_id}).status_code == 404
    # 重複檢查也只看自己的
    assert add_item(client, "again.pdf", PDF)["duplicates"] == [{"item_id": mine["id"], "title": "mine"}]
    assert client.get(f"{L}/subjects/機器學習/past_exams", headers=A).json()["groups"] == []
    # 別人的錄音不會併進來
    cid = course_id(client, "機器學習", "115-1")
    weeks = client.get(f"{L}/courses/{cid}/weeks", headers=A).json()
    assert weeks["weeks"][0]["recordings"] == []


def test_past_exams_across_terms(client):
    import_ics(client)
    t = client.post(f"{L}/terms", headers=A, json={"code": "114-1"}).json()
    old = client.post(f"{L}/courses", headers=A, json={"term_id": t["id"], "name": "機器學習（舊）",
                                                       "subject": "機器學習"}).json()
    new = course_id(client, "機器學習", "115-1")
    e1 = add_item(client, "113期中.pdf", PDF + b"1", course_id=old["id"], kind="past_exam", origin_term="113-1")["item"]
    s1 = add_item(client, "113期中解答.pdf", PDF + b"2", course_id=old["id"], kind="solution",
                  parent_item_id=e1["id"])["item"]
    e2 = add_item(client, "114期中.pdf", PDF + b"3", course_id=new, kind="past_exam", origin_term="114-1")["item"]
    add_item(client, "講義.pdf", PDF + b"4", course_id=new, kind="material")

    subs = {x["subject"]: x for x in client.get(f"{L}/subjects", headers=A).json()["subjects"]}
    assert subs["機器學習"]["past_exams"] == 3 and subs["機器學習"]["terms"] == ["115-1", "114-1"]
    g = client.get(f"{L}/subjects/機器學習/past_exams", headers=A).json()["groups"]
    assert [x["label"] for x in g] == ["114-1", "113-1"]
    assert g[0]["items"][0]["id"] == e2["id"]
    assert g[1]["items"][0]["id"] == e1["id"] and [x["id"] for x in g[1]["items"][0]["solutions"]] == [s1["id"]]
    detail = client.get(f"{L}/items/{e1['id']}", headers=A).json()
    assert [x["id"] for x in detail["children"]] == [s1["id"]]
    # 篩選：科目 + 類別
    r = client.get(f"{L}/items", headers=A, params={"subject": "機器學習", "kind": "past_exam"}).json()
    assert {x["id"] for x in r["items"]} == {e1["id"], e2["id"]}


def test_validation(client):
    r = client.post(f"{L}/items", headers=A, data={"text": "x", "kind": "bogus"})
    assert r.status_code == 422
    r = client.post(f"{L}/items", headers=A, data={"title": "空的"})
    assert r.status_code == 422
    r = client.post(f"{L}/items", headers=A, data={"text": "x", "title": "t" * 301})
    assert r.status_code == 422
    r = client.post(f"{L}/items", headers={**A, "content-type": "application/json"}, content=b"{}")
    assert r.status_code == 415
    it = add_item(client)["item"]
    assert client.patch(f"{L}/items/{it['id']}", headers=A, json={"week": 99}).status_code == 422
    assert client.patch(f"{L}/items/{it['id']}", headers=A, json={"parent_item_id": it["id"]}).status_code == 422


def test_page_and_prefixed_api(client):
    r = client.get("/learn/")
    assert r.status_code == 200 and "學習資料庫" in r.text
    assert client.get("/learn", follow_redirects=False).status_code == 301
    # NPM 把 /learn/ 整段轉給容器時，網頁用 ./api/v1/library 也找得到
    r = client.get("/learn/api/v1/library/terms", headers=A)
    assert r.status_code == 200 and r.json()["terms"]
