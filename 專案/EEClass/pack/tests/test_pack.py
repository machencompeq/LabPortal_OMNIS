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
        "open(os.path.join(a.out, '_系統資料', 'app_data.json'), 'w', encoding='utf-8').write("
        "    '{\"courses\": [{\"name\": \"微積分\", \"full\": \"微積分\", \"info\": {\"學期\": \"1151\"}}]}')\n"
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
    assert "115-1/微積分/檔案/w1.pdf" in names, "課程要放在學期資料夾底下"
    assert "行事曆.html" in names, "行事曆這類全學期共用的檔留在根目錄"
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


def test_job_copy_has_no_owner_data(cfg, tmp_path):
    """使用者的打包不能帶到爬蟲原本（負責人）的提醒、.env 與 cookie。"""
    from server.jobs import JobManager
    copy = tmp_path / "copy"
    JobManager(cfg)._prepare_crawler_copy(copy)
    assert json.loads((copy / "手動提醒.json").read_text(encoding="utf-8")) == {"exams": [], "school": [], "skip": []}
    assert not (copy / ".env").exists() and not (copy / "cookie.txt").exists()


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


# ── 登入 cookie 與個人資料不能留在磁碟上 ─────────────────────────

def leftovers(cfg, word=b"COOKIE-ok"):
    return [p for p in cfg.jobs_dir.rglob("*") if p.is_file() and p.suffix != ".zip" and word in p.read_bytes()]


def test_cookie_removed_after_success(client, cfg):
    job = client.post("/api/v1/jobs", json={"invite_code": GOOD_CODE, "account": "411", "password": GOOD_PW, "agree": True}).json()["job_id"]
    assert wait_done(client, job)["status"] == "done"
    time.sleep(0.3)
    assert leftovers(cfg) == []
    assert client.get(f"/api/v1/jobs/{job}/download").status_code == 200


def test_nothing_left_after_failed_crawl(client, cfg):
    (cfg.crawler_dir / "crawl.py").write_text("import sys; sys.exit(1)", encoding="utf-8")
    job = client.post("/api/v1/jobs", json={"invite_code": GOOD_CODE, "account": "411", "password": GOOD_PW, "agree": True}).json()["job_id"]
    assert wait_done(client, job)["status"] == "failed"
    time.sleep(0.3)
    assert not (cfg.jobs_dir / job).exists()


def test_restart_clears_orphans(cfg):
    """重開後編號都失效、沒人下載得到，上一輪留下的資料要清掉。"""
    old = cfg.jobs_dir / "deadbeef" / "crawler"
    old.mkdir(parents=True)
    (old / "cookie.txt").write_text("COOKIE-ok")
    create_app(cfg)
    assert not (cfg.jobs_dir / "deadbeef").exists()


def test_audit_ip_cannot_be_faked(client, cfg):
    client.post("/api/v1/jobs", headers={"X-Forwarded-For": "1.2.3.4, 140.115.9.9"},
                json={"invite_code": GOOD_CODE, "account": "411", "password": GOOD_PW, "agree": True})
    log = cfg.audit_log.read_text(encoding="utf-8")
    assert "140.115.9.9" in log and "1.2.3.4" not in log


@pytest.mark.parametrize("path", ["/api/v1/jobs/..%2f..%2faudit.log/download", "/..%2fserver%2fsettings.py", "/%2e%2e/requirements.txt"])
def test_path_traversal(client, path):
    assert client.get(path).status_code == 404


def test_zip_puts_unknown_course_under_unknown_term(tmp_path):
    from server.jobs import course_terms, term_label
    out = tmp_path / "out"
    (out / "_系統資料").mkdir(parents=True)
    (out / "_系統資料" / "app_data.json").write_text(
        json.dumps({"courses": [{"name": "資料庫系統", "full": "資料庫系統 (IM3001)", "info": {"學期": "1152"}},
                                {"name": "沒有學期", "info": {}}]}, ensure_ascii=False), encoding="utf-8")
    terms = course_terms(out)
    assert terms["資料庫系統"] == "115-2"
    assert terms["資料庫系統 (IM3001)"] == "115-2"
    assert "沒有學期" not in terms
    assert term_label("1151") == "115-1" and term_label("abc") == ""
    assert course_terms(tmp_path / "沒有這個資料夾") == {}
