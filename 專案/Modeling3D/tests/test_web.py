"""上傳照片的網頁服務。流程換成假的，不需要顯卡，也不連外面。"""
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import web as W  # noqa: E402

KEY = "test-key-0123456789"

# 假的流程：照著 run.py 的樣子寫 run.json，並記下自己收到什麼參數。照片檔名裡有 slow 就一直跑，給「停止」的測試用
FAKE = '''import json, sys, time
from pathlib import Path
a = sys.argv[1:]
w = Path(a[a.index("--out") + 1]); w.mkdir(parents=True, exist_ok=True)
(w.parent / "argv.json").write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
steps = ["補角度", "網格", "挑畫面", "相機位置", "去背", "錨點", "訓練", "裁切", "分段", "比分", "算圖", "疊圖", "成果頁"]
n = w / "run.json"
s = json.loads(n.read_text(encoding="utf-8")) if n.exists() else {"done": [], "report": {}}
photos = list(Path(a[0]).iterdir())
print("▶ 補角度", flush=True)
if (w.parent / "slow").exists():
    s["done"] = steps[:2]; n.write_text(json.dumps(s), encoding="utf-8")
    time.sleep(60)
if (w.parent / "bad").exists():
    print("停在「相機位置」：算不出相機位置。通常是畫面糊", flush=True)
    s["done"] = steps[:2]; n.write_text(json.dumps(s), encoding="utf-8")
    sys.exit(1)
s["done"] = steps; s["report"] = {"設定": {"來源": "繞拍", "張數": len(photos)}, "畫面": {"留下": len(photos), "重拍": [], "注意": []}}
n.write_text(json.dumps(s), encoding="utf-8")
(w / "report.json").write_text(json.dumps(s["report"]), encoding="utf-8")
o = w / "out" / "render" / "turn"; o.mkdir(parents=True, exist_ok=True)
(o / "turn_000.jpg").write_bytes(b"\\xff\\xd8turn")
(w / "out" / "成果.html").write_text("<script>1</script>", encoding="utf-8")
print("全部跑完。", flush=True)
'''


class Site(unittest.TestCase):
    """開一個真的伺服器（只綁本機、隨機埠），流程換成上面那支假的。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "fake.py").write_text(FAKE, encoding="utf-8")
        self.open()

    def open(self, **kw):
        self.app = W.App(self.d / "data", KEY, runner=[sys.executable, "-X", "utf8", str(self.d / "fake.py")], gate=lambda: {"on": False}, **kw)
        self.srv = W.server(self.app, 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.app.start()
        self.cookie = ""

    def close(self):
        self.app.close()
        self.srv.shutdown()
        self.srv.server_close()

    def tearDown(self):
        self.close()
        self.tmp.cleanup()

    def ask(self, method, path, body=None, headers=None, raw=False):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"Cookie": self.cookie, **(headers or {})}
        if body is not None and not isinstance(body, bytes):
            body, h["Content-Type"] = json.dumps(body).encode(), "application/json"
        c.request(method, path, body, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        self.last = r
        if raw:
            return r.status, data
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data

    def login(self):
        code, _ = self.ask("POST", "/m3d/api/login", {"key": KEY})
        self.assertEqual(code, 200)
        self.cookie = self.last.getheader("Set-Cookie").split(";")[0]

    def new(self, n=3, **kw):
        """建一件工作並把照片傳上去。"""
        files = [{"name": f"IMG_{i}.jpg", "size": 5 + i} for i in range(n)]
        code, j = self.ask("POST", "/m3d/api/jobs", {"name": "小明", "files": files, **kw})
        self.assertEqual(code, 200, j)
        for i, f in enumerate(files):
            code, r = self.ask("PUT", f"/m3d/api/jobs/{j['id']}/files/{i}", b"x" * f["size"])
            self.assertEqual(code, 200, r)
        return j["id"]

    def until(self, jid, *states, s=20):
        end = time.time() + s
        while time.time() < end:
            j = self.ask("GET", f"/m3d/api/jobs/{jid}")[1]
            if j["state"] in states:
                return j
            time.sleep(0.05)
        self.fail(f"等不到 {states}，現在是 {j['state']}")


class Door(Site):
    """誰進得來。"""

    def test_nothing_without_the_key(self):
        for m, p in (("GET", "/m3d/api/jobs"), ("POST", "/m3d/api/jobs"), ("PUT", "/m3d/api/jobs/a/files/0"), ("GET", "/m3d/files/a/out/subject.ply"), ("DELETE", "/m3d/api/jobs/a")):
            self.assertEqual(self.ask(m, p, {} if m == "POST" else None)[0], 401, p)

    def test_the_page_itself_opens_so_the_key_can_be_typed(self):
        for p, kind in (("/m3d/", "text/html"), ("/m3d/web.js", "text/javascript"), ("/m3d/live.js", "text/javascript"), ("/m3d/omnis.css", "text/css")):
            code, body = self.ask("GET", p, raw=True)
            self.assertEqual(code, 200, p)
            self.assertIn(kind, self.last.getheader("Content-Type"))
            self.assertTrue(body)
        self.assertIn("default-src 'self'", self.last.getheader("Content-Security-Policy"))

    def test_the_cookie_cannot_be_read_by_scripts_or_sent_by_other_sites(self):
        self.login()
        c = self.last.getheader("Set-Cookie")
        for part in ("HttpOnly", "Secure", "SameSite=Strict", "Path=/m3d/"):
            self.assertIn(part, c)
        self.assertNotIn(KEY, c)
        self.assertEqual(self.ask("GET", "/m3d/api/jobs")[0], 200)

    def test_a_made_up_or_expired_cookie_is_refused(self):
        self.cookie = "m3d=9999999999.0000"
        self.assertEqual(self.ask("GET", "/m3d/api/jobs")[0], 401)
        self.cookie = "m3d=" + self.app.ticket(now=time.time() - W.STAY_S - 5)
        self.assertEqual(self.ask("GET", "/m3d/api/jobs")[0], 401)

    def test_five_wrong_keys_close_the_door_for_a_while(self):
        for _ in range(W.TRIES):
            self.assertEqual(self.ask("POST", "/m3d/api/login", {"key": "wrong"})[0], 401)
        code, r = self.ask("POST", "/m3d/api/login", {"key": KEY})
        self.assertEqual(code, 429)
        self.assertIn("分鐘", r["error"])
        self.app.wrong[:] = [t - W.LOCK_S - 1 for t in self.app.wrong]
        self.login()

    def test_other_sites_cannot_press_buttons(self):
        self.login()
        code, _ = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": []}, headers={"Origin": "https://evil.example", "Host": "omnis.example"})
        self.assertEqual(code, 403)

    def test_only_listens_on_this_computer(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_two_services_cannot_share_the_port(self):
        with self.assertRaises(OSError):                             # Windows 預設會讓兩個程式同時聽同一個埠，誰收到請求不一定
            W.server(self.app, self.port).server_close()

    @unittest.skipUnless(os.name == "nt", "只有 Windows 要這樣做")
    def test_when_the_service_is_killed_the_pipeline_goes_with_it(self):
        code = "import subprocess, sys, time; sys.path.insert(0, sys.argv[1]); import web; web.together(); p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); print(p.pid, flush=True); time.sleep(60)"
        p = subprocess.Popen([sys.executable, "-c", code, str(Path(W.__file__).parent)], stdout=subprocess.PIPE, text=True)
        child = int(p.stdout.readline())
        self.assertTrue(W.alive(child))
        p.kill()                                                     # 像是工作排程器硬停：來不及收尾
        p.wait()
        p.stdout.close()
        end = time.time() + 5
        while W.alive(child) and time.time() < end:
            time.sleep(0.1)
        self.assertFalse(W.alive(child))


class Key(unittest.TestCase):
    """鑰匙檔和給手機掃的圖。"""

    def test_the_key_is_made_once_and_kept(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "私人" / "鑰匙.txt"
            k = W.read_key(f)
            self.assertGreaterEqual(len(k), 20)
            self.assertEqual(W.read_key(f), k)
            f.write_text("換過的：\n\nabcdefghijklmnop1234\n", encoding="utf-8")
            self.assertEqual(W.read_key(f), "abcdefghijklmnop1234")

    def test_the_picture_opens_the_page_with_the_key(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("沒有 OpenCV")
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "手機登入.png"
            W.qr(f, "https://omnis.example/m3d/", "abcdefghijklmnop1234")
            im = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_GRAYSCALE)
            self.assertGreaterEqual(min(im.shape), 400)
            self.assertEqual(cv2.QRCodeDetector().detectAndDecode(im)[0], "https://omnis.example/m3d/#key=abcdefghijklmnop1234")


class Upload(Site):
    """照片傳上來。"""

    def setUp(self):
        super().setUp()
        self.login()

    def test_photos_land_in_the_job_and_nowhere_else(self):
        code, j = self.ask("POST", "/m3d/api/jobs", {"name": "小明", "files": [{"name": "..\\..\\evil.jpg", "size": 3}, {"name": "/etc/IMG 2.HEIC", "size": 4}, {"name": "IMG_1.jpg", "size": 3}, {"name": "IMG_1.jpg", "size": 5}]})
        self.assertEqual(code, 200, j)
        for i, n in enumerate((3, 4, 3, 5)):
            self.assertEqual(self.ask("PUT", f"/m3d/api/jobs/{j['id']}/files/{i}", b"x" * n)[0], 200)
        got = sorted(f.name for f in (self.d / "data" / "jobs" / j["id"] / "input").iterdir())
        self.assertEqual(len(got), 4)                              # 同名的兩張都留著
        self.assertTrue(all(g[:3].isdigit() for g in got), got)    # 檔名由我們編，順序照傳進來的
        self.assertEqual([p for p in self.d.rglob("*evil*") if p.parent.name != "input"], [])

    def test_only_pictures_and_video(self):
        for bad in ("a.exe", "a.zip", "a.html", "noext"):
            code, r = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": bad, "size": 3}]})
            self.assertEqual(code, 400, bad)
            self.assertIn(bad, r["error"])

    def test_one_video_or_many_photos_not_both(self):
        code, r = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.mp4", "size": 3}, {"name": "b.jpg", "size": 3}]})
        self.assertEqual(code, 400)
        self.assertIn("影片", r["error"])

    def test_size_must_match_what_was_promised(self):
        _, j = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.jpg", "size": 10}]})
        code, r = self.ask("PUT", f"/m3d/api/jobs/{j['id']}/files/0", b"x" * 9)
        self.assertEqual(code, 400)
        self.assertEqual(list((self.d / "data" / "jobs" / j["id"] / "input").iterdir()), [])      # 半張的不留
        self.assertEqual(self.ask("PUT", f"/m3d/api/jobs/{j['id']}/files/7", b"x")[0], 404)

    def test_too_big_or_too_many_or_no_room(self):
        self.assertEqual(self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.jpg", "size": W.PHOTO_MAX + 1}]})[0], 413)
        self.assertEqual(self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": f"{i}.jpg", "size": 1} for i in range(W.FILES_MAX + 1)]})[0], 413)
        with mock.patch.object(W, "free_bytes", lambda p: W.KEEP_FREE):
            code, r = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.jpg", "size": 5}]})
        self.assertEqual(code, 507)
        self.assertIn("空間", r["error"])

    def test_a_refused_big_upload_still_says_why(self):
        _, j = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.jpg", "size": 10}]})
        for _ in range(5):                                          # 還沒收完就回錯誤時，對方要看得到原因，不是只看到斷線
            code, r = self.ask("PUT", f"/m3d/api/jobs/{j['id']}/files/0", b"x" * (3 << 20))
            self.assertEqual(code, 400)
            self.assertIn("大小", r["error"])

    def test_the_reason_comes_after_the_whole_photo_has_arrived(self):
        """還在送就先回答的話，中間的轉送程式和防毒會把答案弄丟，對方等到最後只看到斷線。"""
        _, j = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.jpg", "size": 10}]})
        n = 1 << 20
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as c:
            c.sendall(f"PUT /m3d/api/jobs/{j['id']}/files/0 HTTP/1.1\r\nHost: x\r\nCookie: {self.cookie}\r\nConnection: close\r\nContent-Length: {n}\r\n\r\n".encode() + b"x" * (n // 2))
            c.settimeout(0.5)
            with self.assertRaises(TimeoutError):                   # 才收到一半，還不能回
                c.recv(1)
            c.settimeout(10)
            c.sendall(b"x" * (n // 2))
            said = b""
            while b := c.recv(65536):
                said += b
        self.assertIn(b" 400 ", said.split(b"\r\n")[0])
        self.assertIn("大小", said.decode())

    def test_a_broken_upload_goes_on_where_it_stopped(self):
        _, j = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.jpg", "size": 3}, {"name": "b.jpg", "size": 3}]})
        self.ask("PUT", f"/m3d/api/jobs/{j['id']}/files/0", b"xxx")
        self.assertEqual(self.ask("GET", f"/m3d/api/jobs/{j['id']}")[1]["missing"], [1])
        code, r = self.ask("POST", f"/m3d/api/jobs/{j['id']}/start")
        self.assertEqual(code, 409)
        self.assertIn("1 張", r["error"])

    def test_the_list_of_files_can_be_matched_again_on_the_phone(self):
        _, j = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.jpg", "size": 3}, {"name": "b.jpg", "size": 4}]})
        self.assertEqual(self.ask("GET", f"/m3d/api/jobs/{j['id']}")[1]["files"], [{"name": "a.jpg", "size": 3}, {"name": "b.jpg", "size": 4}])

    def test_the_page_knows_which_tools_are_missing(self):
        d = self.ask("GET", "/m3d/api/jobs")[1]
        self.assertEqual((d["few_photos"], d["matte"]), (False, False))
        for name in ("generator", "matte"):
            (self.d / name).write_text("x")
        (self.d / "data" / "tools").mkdir(exist_ok=True)
        with mock.patch.object(W.locate, "tool", lambda name, home=None: str(self.d / name)):
            d = self.ask("GET", "/m3d/api/jobs")[1]
        self.assertEqual((d["few_photos"], d["matte"]), (True, True))

    def test_settings_outside_the_menu_are_refused(self):
        for bad in ({"body": "上半身"}, {"steps": "9; rm"}, {"steps": 10 ** 9}, {"height_m": 30}, {"generator": "C:/evil.exe"}, {"max_resolution": 1234}, {"gen_views": 4}, {"gen_minutes": 90}, {"gen_vram": 99_999}):
            code, r = self.ask("POST", "/m3d/api/jobs", {"name": "x", "files": [{"name": "a.jpg", "size": 3}], "settings": bad})
            self.assertEqual(code, 400, bad)


class Work(Site):
    """排隊、跑、停、接著跑。"""

    def setUp(self):
        super().setUp()
        self.login()

    def argv(self, jid):
        return json.loads((self.d / "data" / "jobs" / jid / "argv.json").read_text(encoding="utf-8"))

    def test_from_photos_to_result(self):
        jid = self.new(3, settings={"body": "半身", "height_m": 0.62, "steps": 20000, "use": "繞拍", "blender": "background"})
        self.assertEqual(self.ask("POST", f"/m3d/api/jobs/{jid}/start")[0], 200)
        j = self.until(jid, "done")
        a = self.argv(jid)
        for flag, v in (("--body", "半身"), ("--height-m", "0.62"), ("--steps", "20000"), ("--input", "繞拍"), ("--blender-mode", "background")):
            self.assertEqual(a[a.index(flag) + 1], v)
        self.assertEqual(Path(a[0]).name, "input")
        self.assertEqual([s["state"] for s in j["steps"]].count("done") + [s["state"] for s in j["steps"]].count("skip"), len(W.STEPS))
        self.assertEqual(self.ask("GET", f"/m3d/files/{jid}/out/render/turn/turn_000.jpg", raw=True), (200, b"\xff\xd8turn"))

    def test_a_job_that_is_being_saved_right_now_is_read_a_moment_later(self):
        """Windows 上檔案正在換的那一瞬間讀不到。不能回「主機出錯」，清單裡也不能少一件。"""
        jid, real, left = self.new(3), Path.read_text, []

        def busy(p, *a, **k):
            if p.name == "job.json" and left:
                left.pop()
                raise PermissionError(13, "正在換")
            return real(p, *a, **k)
        with mock.patch.object(Path, "read_text", busy):
            left[:] = [1, 1]
            self.assertEqual(self.ask("GET", f"/m3d/api/jobs/{jid}")[0], 200)
            left[:] = [1, 1]
            self.assertEqual([j["id"] for j in self.app.jobs()], [jid])

    def test_defaults_are_the_pipeline_defaults(self):
        jid = self.new(3)
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        self.until(jid, "done")
        a = self.argv(jid)
        self.assertEqual(a[a.index("--body") + 1], "全身")
        self.assertNotIn("--steps", a)                    # 沒動過的不要寫死，流程改了預設這裡才會跟著改
        self.assertNotIn("--max-resolution", a)

    def test_one_at_a_time(self):
        a, b = self.new(), self.new()
        (self.d / "data" / "jobs" / a / "slow").touch()
        self.ask("POST", f"/m3d/api/jobs/{a}/start")
        self.until(a, "running")
        self.ask("POST", f"/m3d/api/jobs/{b}/start")
        time.sleep(0.4)
        j = self.ask("GET", f"/m3d/api/jobs/{b}")[1]
        self.assertEqual((j["state"], j["ahead"]), ("queued", 1))
        self.ask("POST", f"/m3d/api/jobs/{a}/stop")
        self.until(b, "done")

    def test_stop_really_stops_and_start_goes_on(self):
        jid = self.new()
        slow = self.d / "data" / "jobs" / jid / "slow"
        slow.touch()
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        end = time.time() + 15
        while time.time() < end and self.ask("GET", f"/m3d/api/jobs/{jid}")[1]["at"] != 3:       # 做到第 3 步
            time.sleep(0.05)
        pid = self.app.proc.pid
        self.assertEqual(self.ask("POST", f"/m3d/api/jobs/{jid}/stop")[0], 200)
        j = self.until(jid, "stopped")
        self.assertIn("你按了停止", j["why"])
        self.assertFalse(W.alive(pid))
        slow.unlink()
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        self.until(jid, "done")

    def test_the_running_step_shows_how_long_it_has_been_going(self):
        jid = self.new()
        slow = self.d / "data" / "jobs" / jid / "slow"
        slow.touch()
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        end, j = time.time() + 15, {}
        while time.time() < end and j.get("at") != 3:
            j = self.ask("GET", f"/m3d/api/jobs/{jid}")[1]
        self.assertRegex(j["steps"][2]["time"], r"^0:\d\d$")

    def test_a_step_that_fails_says_why(self):
        jid = self.new()
        (self.d / "data" / "jobs" / jid / "bad").touch()
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        j = self.until(jid, "stopped")
        self.assertIn("算不出相機位置", j["why"])
        self.assertEqual([s["state"] for s in j["steps"]][2], "fail")

    def test_redo_from_a_step_with_changes(self):
        jid = self.new()
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        self.until(jid, "done")
        code, _ = self.ask("POST", f"/m3d/api/jobs/{jid}/start", {"redo": "訓練", "settings": {"max_resolution": 1920}})
        self.assertEqual(code, 200)
        self.until(jid, "done")
        a = self.argv(jid)
        self.assertEqual((a[a.index("--redo") + 1], a[a.index("--max-resolution") + 1]), ("訓練", "1920"))
        self.assertEqual(self.ask("POST", f"/m3d/api/jobs/{jid}/start", {"redo": "隨便"})[0], 400)

    def test_redo_before_the_first_run_does_not_break_the_page(self):
        jid = self.new()
        self.app.save({**self.app.load(jid), "state": "running", "from": "訓練", "began": time.time()})       # 正在跑、指定從中間做，但還沒有任何紀錄
        code, j = self.ask("GET", f"/m3d/api/jobs/{jid}")
        self.assertEqual((code, j["at"]), (200, 1))

    def test_redo_is_only_used_once(self):
        jid = self.new()
        self.ask("POST", f"/m3d/api/jobs/{jid}/start", {"redo": "訓練"})
        self.until(jid, "done")
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        self.until(jid, "done")
        end = time.time() + 5
        while "--redo" in self.argv(jid) and time.time() < end:
            time.sleep(0.05)
        self.assertNotIn("--redo", self.argv(jid))

    def test_computer_restart_goes_on_by_itself(self):
        jid = self.new()
        slow = self.d / "data" / "jobs" / jid / "slow"
        slow.touch()
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        self.until(jid, "running")
        self.close()                                       # 像是電腦重開：程式沒了，工作還記著在跑
        note = self.d / "data" / "jobs" / jid / "job.json"
        j = json.loads(note.read_text(encoding="utf-8"))
        j["state"] = "running"
        note.write_text(json.dumps(j), encoding="utf-8")
        slow.unlink()
        self.open()
        self.login()
        self.until(jid, "done")

    def test_same_name_is_the_next_version(self):
        a, b = self.new(), self.new()
        L = {j["id"]: j for j in self.ask("GET", "/m3d/api/jobs")[1]["jobs"]}
        self.assertEqual((L[a]["version"], L[b]["version"]), (1, 2))


class Files(Site):
    """看得到什麼、刪得掉什麼。"""

    def setUp(self):
        super().setUp()
        self.login()
        self.jid = self.new()
        self.ask("POST", f"/m3d/api/jobs/{self.jid}/start")
        self.until(self.jid, "done")

    def test_cannot_walk_out_of_the_result_folder(self):
        (self.d / "secret.txt").write_text("s", encoding="utf-8")
        for p in ("out/../../../../secret.txt", "out/%2e%2e/%2e%2e/%2e%2e/%2e%2e/secret.txt", "..%5c..%5csecret.txt", "job.json", "out/../job.json", "C:/Windows/win.ini", "out/render"):
            self.assertEqual(self.ask("GET", f"/m3d/files/{self.jid}/{p}", raw=True)[0], 404, p)
        for bad in ("..", "%2e%2e", "a/b", ""):
            self.assertIn(self.ask("GET", f"/m3d/api/jobs/{bad}")[0], (200, 404))

    def test_result_page_may_run_its_own_script(self):
        code, _ = self.ask("GET", f"/m3d/files/{self.jid}/out/%E6%88%90%E6%9E%9C.html", raw=True)
        self.assertEqual(code, 200)
        self.assertIn("'unsafe-inline'", self.last.getheader("Content-Security-Policy"))
        self.assertIn("private", self.last.getheader("Cache-Control"))

    def test_delete_removes_photos_and_model(self):
        self.assertEqual(self.ask("DELETE", f"/m3d/api/jobs/{self.jid}")[0], 200)
        self.assertFalse((self.d / "data" / "jobs" / self.jid).exists())
        self.assertEqual(self.ask("GET", f"/m3d/api/jobs/{self.jid}")[0], 404)

    def test_a_running_job_cannot_be_deleted(self):
        jid = self.new()
        (self.d / "data" / "jobs" / jid / "slow").touch()
        self.ask("POST", f"/m3d/api/jobs/{jid}/start")
        self.until(jid, "running")
        self.assertEqual(self.ask("DELETE", f"/m3d/api/jobs/{jid}")[0], 409)
        self.assertTrue((self.d / "data" / "jobs" / jid).exists())


    def test_space_is_not_counted_again_for_finished_jobs(self):
        first = self.ask("GET", "/m3d/api/jobs")[1]["bytes"]
        self.assertGreaterEqual(first, sum(5 + i for i in range(3)))
        with mock.patch.object(Path, "rglob", side_effect=AssertionError("又整個資料夾掃一次")):
            self.assertEqual(self.ask("GET", "/m3d/api/jobs"), (200, mock.ANY))
            self.assertEqual(self.ask("GET", "/m3d/api/jobs")[1]["bytes"], first)
        self.ask("DELETE", f"/m3d/api/jobs/{self.jid}")
        self.assertEqual(self.ask("GET", "/m3d/api/jobs")[1]["bytes"], 0)


class Bring(Site):
    """用指令跑好的成品放進網頁。檔案的樣子照真的跑完那一份。"""

    def setUp(self):
        super().setUp()
        self.login()
        o = self.d / "跑好的" / "out"
        for p in ("render/turn/turn_000.jpg", "render/turn/turn_001.jpg", "render/turn_face/turn_000.jpg", "render/turn_face/s/turn_000.jpg", "render/close/render.png", "compare/pair-1.jpg", "overlay/whole/a_photo.jpg", "export_30000.ply", "subject.ply", "成果.html"):
            (o / p).parent.mkdir(parents=True, exist_ok=True)
            (o / p).write_bytes(b"x" * 10)
        (o / "render" / "views.json").write_text(json.dumps([{"名稱": "半身", "資料夾": "turn", "張數": 2, "模型": "整個人"}, {"名稱": "臉", "資料夾": "turn_face", "張數": 1, "模型": "整個人"}, {"名稱": "沒算到", "資料夾": "turn_x", "張數": 1}]), encoding="utf-8")
        (o / "overlay" / "index.json").write_text(json.dumps([{"代號": "whole", "名稱": "整個人", "張數": 1, "過關": 0}]), encoding="utf-8")
        (o / "overlay" / "whole" / "overlay.json").write_text(json.dumps({"門檻": {"位移_px": 0.5}, "張數": 1, "過關": 0, "每張": [{"名稱": "a", "位移量_px": 0.13, "沒過": ["顏色一般差 3.05 階"], "圖": {"photo": "a_photo.jpg"}}]}), encoding="utf-8")
        (o / "compare" / "scores.json").write_text(json.dumps({"pairs": [{"n": 1, "name": "a", "psnr": 30.8}], "count": 1, "mean": 30.8, "worst": None}), encoding="utf-8")
        (self.d / "跑好的" / "frames").mkdir()
        (self.d / "跑好的" / "frames" / "f_0001.png").write_bytes(b"x" * 1000)
        (self.d / "跑好的" / "run.json").write_text(json.dumps({"done": W.STEPS, "report": {"設定": {"來源": "繞拍", "張數": 99, "身體": "半身", "步數": 30000}, "比分": {"張數": 1, "平均_dB": 30.8, "最差_dB": None}}}), encoding="utf-8")

    def test_everything_on_the_result_pages_comes_from_the_files(self):
        jid = W.bring(self.d / "data", self.d / "跑好的", "人像：畢業照")
        j = self.ask("GET", f"/m3d/api/jobs/{jid}")[1]
        self.assertEqual((j["name"], j["state"], j["count"], j["body"], j["at"]), ("人像：畢業照", "done", 99, "半身", len(W.STEPS)))
        self.assertEqual(j["views"], [{"name": "半身", "folder": "turn", "shots": ["turn_000.jpg", "turn_001.jpg"], "small": False}, {"name": "臉", "folder": "turn_face", "shots": ["turn_000.jpg"], "small": True}])
        self.assertEqual(self.ask("GET", f"/m3d/files/{jid}/out/render/turn_face/s/turn_000.jpg", raw=True)[0], 200)      # 轉的時候用的小張
        self.assertEqual(j["overlays"][0]["rows"][0]["沒過"], ["顏色一般差 3.05 階"])
        self.assertEqual(j["overlays"][0]["gates"], {"位移_px": 0.5})
        self.assertEqual(j["pairs"][0]["psnr"], 30.8)
        self.assertEqual([d["path"] for d in j["downloads"]], ["subject.ply", "render/close/render.png", "成果.html"])
        self.assertEqual(self.ask("GET", f"/m3d/files/{jid}/out/overlay/whole/a_photo.jpg", raw=True)[0], 200)
        self.assertTrue((self.d / "跑好的" / "out" / "export_30000.ply").is_file())                # 原本的不動
        self.assertFalse((self.d / "data" / "jobs" / jid / "work" / "out" / "export_30000.ply").exists())      # 用不到的大檔不抄

    def test_the_model_can_be_turned_live_when_its_small_files_are_there(self):
        jid = W.bring(self.d / "data", self.d / "跑好的", "人像")
        self.assertEqual(self.ask("GET", f"/m3d/api/jobs/{jid}")[1]["live"], 0)                  # 舊的工作沒有做過這個
        o = self.d / "data" / "jobs" / jid / "work" / "out" / "live"
        o.mkdir()
        (o / "live.json").write_text("{}", encoding="utf-8")
        (o / "00.bin").write_bytes(b"x" * 24)
        os.utime(o / "live.json", (1_800_000_000, 1_800_000_000))
        self.assertEqual(self.ask("GET", f"/m3d/api/jobs/{jid}")[1]["live"], 1_800_000_000)      # 哪一次做的：接在網址後面，重做過就會抓新的
        self.assertEqual(self.ask("GET", f"/m3d/files/{jid}/out/live/00.bin?v=1800000000", raw=True), (200, b"x" * 24))
        self.assertEqual(self.last.getheader("Cache-Control"), "private, max-age=31536000, immutable")      # 30 MB，同一個版本不用再抓一次
        self.assertEqual(self.last.getheader("Content-Type"), "application/octet-stream")
        self.ask("GET", f"/m3d/files/{jid}/out/live/00.bin", raw=True)
        self.assertEqual(self.last.getheader("Cache-Control"), "private, max-age=3600")          # 沒有寫版本的不能存那麼久

    def test_numbers_are_shown_with_the_names_of_the_uploaded_photos(self):
        jid = W.bring(self.d / "data", self.d / "跑好的", "人像")
        d = self.d / "data" / "jobs" / jid
        self.app.save({**self.app.load(jid), "files": [{"name": "IMG_2101.HEIC", "file": "000_IMG_2101.heic", "size": 3}, {"name": "正面 1.jpg", "file": "001_1.jpg", "size": 3}]})
        (d / "work" / "check.json").write_text(json.dumps({"畫面": {}, "量測": [{"file": "f_0001.png", "from": "000_IMG_2101.heic"}, {"file": "f_0002.png", "from": "001_1.jpg"}]}), encoding="utf-8")
        self.assertEqual(self.ask("GET", f"/m3d/api/jobs/{jid}")[1]["names"], {"f_0001": "IMG_2101.HEIC", "f_0002": "正面 1.jpg"})

    def test_a_running_job_is_left_alone(self):
        a = self.new()
        (self.d / "data" / "jobs" / a / "slow").touch()
        self.ask("POST", f"/m3d/api/jobs/{a}/start")
        self.until(a, "running")
        W.bring(self.d / "data", self.d / "跑好的", "人像")
        self.assertEqual(self.ask("GET", f"/m3d/api/jobs/{a}")[1]["state"], "running")

    def test_there_are_no_photos_to_run_again(self):
        jid = W.bring(self.d / "data", self.d / "跑好的", "人像")
        code, r = self.ask("POST", f"/m3d/api/jobs/{jid}/start", {"redo": "訓練"})
        self.assertEqual(code, 409)
        self.assertIn("沒有照片", r["error"])


class Words(unittest.TestCase):
    """每一步顯示的字：都從流程的紀錄來，沒有的不編。"""

    def test_the_steps_shown_before_anything_is_known_are_the_real_default(self):
        import run
        self.assertEqual((W.TRAIN_STEPS, run.parser(["訓練"]).get_default("steps")), (run.FEWEST, 0))
        self.assertIn('INP("steps", "自動")', (Path(W.__file__).parent / "web.js").read_text(encoding="utf-8"))

    def test_training_progress_counts_towards_the_steps_the_flow_chose(self):
        with tempfile.TemporaryDirectory() as d:
            app, out, j = W.App(Path(d) / "data", KEY, gate=lambda: {"on": False}), Path(d) / "work" / "out", {"settings": {}}
            out.mkdir(parents=True)
            self.assertEqual(app._training(out.parent, j, {})["steps"], W.TRAIN_STEPS)                  # 還沒切好小塊：先顯示最少的步數
            (out / "rung.json").write_text(json.dumps({"rung": [3838, 4000000], "步數": 16000, "tried": []}), encoding="utf-8")
            now = time.time()
            os.utime(out / "rung.json", (now - 400, now - 400))
            for n, ago in ((2666, 300), (5332, 200)):
                (out / f"export_{n:05d}.ply").write_bytes(b"x")
                os.utime(out / f"export_{n:05d}.ply", (now - ago, now - ago))
            got = app._training(out.parent, j, {})
        self.assertEqual((got["steps"], got["resolution"]), (16000, 3838))
        self.assertTrue(7000 < got["step"] < 8000, got)                                                 # 上次存檔之後，中間照目前的速度推
        self.assertEqual(got["percent"], round(100 * got["step"] / 16000))

    REPORT = {"設定": {"來源": "繞拍", "張數": 52, "身體": "全身", "步數": 30000}, "補角度": "不用（來源本身就繞了一圈）", "畫面": {"留下": 50, "重拍": [], "注意": ["有 2 張糊掉"]},
              "角度": {"算得出位置": 49, "畫面": 50, "最大缺口": 13, "重拍": [], "注意": []}, "去背": "做了", "訓練": {"步數": 30000, "解析度": 2160, "點數上限": 4000000, "分鐘": 31.4, "顯存最高_MiB": 12800, "降級": [{"解析度": 2880, "原因": "顯存快滿了"}]},
              "裁切": {"全部": 3000000, "留下": 2120000}, "分段": {"頭": {"做": True}, "胸肩": {"做": True}, "大腿": {"做": False}}, "比分": {"張數": 6, "平均_dB": 31.2, "最差_dB": 27.9},
              "算圖": {"轉盤": ["全身", "上半身", "臉"], "每圈張數": 72}, "疊圖": {"張數": 8, "過關": 6}, "用時": {"訓練": 1884.0, "挑畫面": 62.4}}

    def test_every_step_has_plain_words(self):
        rows = W.describe(self.REPORT, W.STEPS, "")
        text = {r["name"]: r["text"] for r in rows}
        self.assertEqual(rows[0]["state"], "skip")
        self.assertIn("52 張留下 50 張", text["挑畫面"])
        self.assertIn("49 張算得出位置", text["相機位置"])
        self.assertIn("13°", text["相機位置"])
        self.assertIn("解析度 2160", text["訓練"])
        self.assertIn("2880 裝不下", text["訓練"])
        self.assertIn("212 萬", text["裁切"])
        self.assertIn("頭、胸肩", text["分段"])
        self.assertIn("31.2 dB", text["比分"])
        self.assertIn("全身、上半身、臉各 72 張", text["算圖"])
        self.assertIn("8 張裡 6 張過關", text["疊圖"])
        t = {r["name"]: r["time"] for r in rows}
        self.assertEqual((t["訓練"], t["挑畫面"], t["裁切"]), ("31:24", "1:02", ""))

    def test_photos_that_were_only_a_reference_are_counted(self):
        said = lambda v: next(r for r in W.describe({"設定": {"來源": "照片"}, "錨點": v}, W.STEPS, "") if r["name"] == "錨點")["text"]          # noqa: E731
        self.assertEqual(said({"照片": 3, "沒用上": 0}), "3 張真照片都對到同一個取景的那一格")
        self.assertEqual(said({"照片": 1, "沒用上": 2}), "1 張真照片對到同一個取景的那一格。另外 2 張姿勢或衣服不一樣，只當參考")

    def test_angles_the_model_could_not_draw_are_named(self):
        said = lambda more: W.describe({"補角度": {"照片": 1, "補了幾張": 72, **more}}, W.STEPS, "")[0]["text"]                                      # noqa: E731
        self.assertEqual(said({}), "1 張照片補出 72 張環繞畫面")
        self.assertEqual(said({"沒畫成": [{"哪裡": "左後方 135 度", "原因": "輪廓不合"}, {"哪裡": "背面", "原因": "輪廓不合"}]}), "1 張照片補出 72 張環繞畫面。沒畫成的角度：左後方 135 度、背面")

    def test_filling_in_angles_says_how_far_it_got(self):
        with tempfile.TemporaryDirectory() as d:
            app, w, j = W.App(Path(d) / "data", KEY, gate=lambda: {"on": False}), Path(d) / "work", {"settings": {"gen_views": 32}, "files": [{}, {}], "began": time.time() - 60}
            w.mkdir()
            start = "請生成工具從 2 張照片補出 32 張環繞畫面。"
            self.assertEqual(app._filling(w, j), start + "等顯卡")
            (w / "gen.log").write_text("進度 1/7 看照片\n[   3 秒] p00.png\n進度 3/7 補 +45、-45 度\n  import pynvml\n", encoding="utf-8")
            self.assertEqual(app._filling(w, j), start + "第 3 段，共 7 段：補 +45、-45 度")
            os.utime(w / "gen.log", (time.time() - 900, time.time() - 900))                             # 上一次跑剩下的紀錄不算
            self.assertEqual(app._filling(w, j), start + "等顯卡")

    def test_uneven_exposure_is_mentioned_when_it_was_fixed(self):
        said = lambda v: next(r for r in W.describe({**self.REPORT, "曝光": v}, W.STEPS, "") if r["name"] == "相機位置")["text"]      # noqa: E731
        self.assertIn("曝光差最多 6.2%，已經拉平", said({"做": True, "差最多_%": 6.2, "說明": "曝光和白平衡拉到一致"}))
        self.assertNotIn("曝光", said({"做": False, "差最多_%": 0.2, "說明": "每張的曝光本來就一致"}))

    def test_says_when_the_photos_came_from_several_lenses(self):
        said = lambda more: next(r for r in W.describe({**self.REPORT, "角度": {**self.REPORT["角度"], **more}}, W.STEPS, "") if r["name"] == "相機位置")["text"]      # noqa: E731
        self.assertIn("3 種鏡頭或拍法，分開校正", said({"鏡頭": 3}))
        self.assertNotIn("鏡頭", said({}))

    def test_a_skipped_cutout_says_why(self):
        row = lambda v: next(r for r in W.describe({"去背": v}, W.STEPS, "") if r["name"] == "去背")      # noqa: E731
        self.assertEqual(row("做了")["text"], "背景拿掉了")
        got = row("沒有做（這台沒有跑得動去背模型的 Python）")
        self.assertEqual((got["state"], got["text"]), ("skip", "這次不用：這台沒有跑得動去背模型的 Python，背景靠裁切拿掉"))

    def test_an_overlay_that_did_not_pass_is_marked(self):
        rows = W.describe(self.REPORT, W.STEPS, "")
        self.assertEqual((rows[11]["state"], rows[12]["state"]), ("fail", "done"))
        rows = W.describe({"疊圖": {"張數": 8, "過關": 8}}, W.STEPS, "")
        self.assertEqual(rows[11]["state"], "done")

    def test_steps_not_reached_stay_empty(self):
        rows = W.describe({}, ["補角度"], "網格")
        self.assertEqual([r["state"] for r in rows[:3]], ["done", "now", ""])
        self.assertEqual(rows[5]["text"], "")

    def test_half_body_skips_the_parts(self):
        said = lambda v: next(r for r in W.describe({"分段": v}, W.STEPS, "") if r["name"] == "分段")["text"]      # noqa: E731
        self.assertEqual(said({"頭": {"做": True, "說明": "另外訓練一個，接回身體", "接回去": {"頭": 9, "身體": 9}}}), "頭另外訓練一個細的，接回身體")
        self.assertEqual(said({"頭": {"做": False, "說明": "拍到整個頭的畫面只有 6 張，至少要 20 張"}}), "頭沒有另外做：拍到整個頭的畫面只有 6 張，至少要 20 張")
        self.assertEqual(said({"頭": {"做": True, "說明": "x", "接回去": {}}, "胸肩": {"做": True}, "大腿": {"做": False}}), "頭另外訓練一個細的，接回身體。胸肩做了細節模型。大腿近拍不夠，沒做")
        rows = W.describe({"分段": "沒有做（只拍半身）"}, W.STEPS, "")
        self.assertEqual(rows[8]["state"], "skip")

    def test_same_steps_as_the_pipeline(self):
        import run
        self.assertEqual(W.STEPS, [n for n, _ in run.STEPS])


if __name__ == "__main__":
    unittest.main()
