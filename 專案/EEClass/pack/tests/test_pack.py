"""eeclass-pack 測試：重點放在「密碼絕不落地」與邀請碼、流程、到期清除。

不連真的 EEClass：用一份假 crawler/login.py，login_requests 回固定 cookie、crawl.py 寫幾個假檔案。
"""
import json
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server import audit, invites
from server.app import create_app
from server.settings import Settings

ADMIN = "admin-token"
GOOD_CODE = "INVITE-OK"
GOOD_PW = "s3cret-pw"


def fake_crawler(dir: Path):
    """放一份假 crawler：login.py 和 crawl.py，不連網路。"""
    dir.mkdir(parents=True, exist_ok=True)
    (dir / "login.py").write_text(
        "def login_requests(account, password):\n"
        f"    return 'COOKIE-ok' if password == {GOOD_PW!r} else None\n"
        "def save_cookie(c):\n"
        "    open(__file__.replace('login.py', 'cookie.txt'), 'w').write(c)\n",
        encoding="utf-8")
    (dir / "crawl.py").write_text(
        "import argparse, os\n"
        "ap = argparse.ArgumentParser()\n"
        "ap.add_argument('--cookie')\n"
        "ap.add_argument('--out')\n"
        "ap.add_argument('--full', action='store_true')\n"
        "a = ap.parse_args()\n"
        "assert a.cookie == 'COOKIE-ok'\n"
        "os.makedirs(os.path.join(a.out, '微積分', '檔案'), exist_ok=True)\n"
        "os.makedirs(os.path.join(a.out, '_系統資料'), exist_ok=True)\n"
        "os.makedirs(os.path.join(a.out, '微積分', '助教_管理資料'), exist_ok=True)\n"
        "open(os.path.join(a.out, '行事曆.html'), 'w').write('cal')\n"
        "open(os.path.join(a.out, '微積分', '檔案', 'w1.pdf'), 'w').write('pdf')\n"
        "open(os.path.join(a.out, '_系統資料', 'state.json'), 'w').write('{}')\n"
        "open(os.path.join(a.out, '微積分', '助教_管理資料', 'students.txt'), 'w').write('secret')\n",
        encoding="utf-8")
    (dir / "手動提醒.json").write_text('{"exams":[{"course":"我的"}]}', encoding="utf-8")
    (dir / ".env").write_text("EECLASS_ACCOUNT=owner\nEECLASS_PASSWORD=ownerpw\n", encoding="utf-8")
    (dir / "cookie.txt").write_text("OWNER-COOKIE", encoding="utf-8")


@pytest.fixture()
def cfg(tmp_path):
    crawler = tmp_path / "crawler"
    fake_crawler(crawler)
    invites_file = tmp_path / "invites.json"
    invites_file.write_text(json.dumps({"codes": {
        GOOD_CODE: {"label": "test", "created": "2026-12-14", "uses": 0, "max_uses": 2, "disabled": False},
    }}), encoding="utf-8")
    return Settings(data_dir=tmp_path / "data", crawler_dir=crawler, admin_token=ADMIN,
                    invites_file=invites_file, retain_hours=24)


@pytest.fixture()
def client(cfg):
    return TestClient(create_app(cfg))


def wait_done(client, job_id, timeout=30):
    for _ in range(timeout * 10):
        r = client.get(f"/api/v1/jobs/{job_id}").json()
        if r["status"] in ("done", "failed"):
            return r
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def start(client, **over):
    body = {"invite_code": GOOD_CODE, "account": "109123456", "password": GOOD_PW, "agree": True}
    body.update(over)
    return client.post("/api/v1/jobs", json=body)


def test_full_flow_builds_zip(client):
    r = start(client)
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    res = wait_done(client, job_id)
    assert res["status"] == "done", res
    assert res["course_count"] == 1
    dl = client.get(f"/api/v1/jobs/{job_id}/download")
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "application/zip"


def test_zip_excludes_system_and_ta_data(client, cfg):
    job_id = start(client).json()["job_id"]
    wait_done(client, job_id)
    job = create_app  # noqa  (just to keep import used)
    zpath = next((cfg.jobs_dir).glob("*/eeclass課程資料.zip"))
    with zipfile.ZipFile(zpath) as zf:
        names = zf.namelist()
    assert any("行事曆.html" in n for n in names)
    assert any("w1.pdf" in n for n in names)
    assert not any("_系統資料" in n for n in names), "原始快取不應進 zip"
    assert not any("助教_管理資料" in n for n in names), "助教端學生個資不應進 zip"


def test_wrong_password_fails_without_leaking(client, cfg):
    job_id = start(client, password="wrong").json()["job_id"]
    res = wait_done(client, job_id)
    assert res["status"] == "failed"
    # 稽核紀錄裡不得出現任何密碼
    log = cfg.audit_log.read_text(encoding="utf-8")
    assert "wrong" not in log
    assert GOOD_PW not in log


def test_password_never_in_audit_log(client, cfg):
    job_id = start(client).json()["job_id"]
    wait_done(client, job_id)
    log = cfg.audit_log.read_text(encoding="utf-8")
    assert GOOD_PW not in log
    assert "password" not in log.lower()
    assert "109123456" in log  # 帳號有留（稽核需要）


def test_each_job_gets_clean_reminders(client, cfg):
    """使用者的打包不能帶到爬蟲原本（負責人）的 手動提醒.json。"""
    job_id = start(client).json()["job_id"]
    wait_done(client, job_id)
    copy = cfg.jobs_dir / job_id / "crawler" / "手動提醒.json"
    data = json.loads(copy.read_text(encoding="utf-8"))
    assert data == {"exams": [], "school": [], "skip": []}


def test_owner_env_and_cookie_not_copied(client, cfg):
    job_id = start(client).json()["job_id"]
    wait_done(client, job_id)
    cdir = cfg.jobs_dir / job_id / "crawler"
    assert not (cdir / ".env").exists(), "負責人 .env 不應複製到 job"
    # cookie.txt 會是這個 job 自己登入寫的，不是負責人那份
    assert (cdir / "cookie.txt").read_text(encoding="utf-8") == "COOKIE-ok"


def test_invite_required(client):
    assert start(client, invite_code="nope").status_code == 403
    assert start(client, invite_code="").status_code == 403


def test_agree_required(client):
    assert start(client, agree=False).status_code == 422


def test_invite_max_uses_enforced(client):
    assert start(client).status_code == 200
    assert start(client).status_code == 200
    # max_uses=2 用完
    assert start(client).status_code == 403


def test_admin_audit_needs_token(client):
    assert client.get("/api/v1/admin/audit").status_code == 401
    r = client.get("/api/v1/admin/audit", headers={"Authorization": f"Bearer {ADMIN}"})
    assert r.status_code == 200


def test_audit_scrub_blocks_password_field(tmp_path):
    log = tmp_path / "a.log"
    audit.write(log, "j1", "test", account="x", password="LEAK", cookie="C")
    text = log.read_text(encoding="utf-8")
    assert "LEAK" not in text
    assert '"account": "x"' in text


def test_invite_check_disabled(tmp_path):
    f = tmp_path / "inv.json"
    f.write_text(json.dumps({"codes": {"D": {"disabled": True}}}), encoding="utf-8")
    ok, reason = invites.check(f, "D")
    assert not ok and "停用" in reason
