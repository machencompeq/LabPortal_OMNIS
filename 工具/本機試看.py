# -*- coding: utf-8 -*-
"""用假資料在自己電腦打開網頁，給照圖施工和拍成品截圖用。不連正式站、不用金鑰。

python 工具/本機試看.py voxlink   http://127.0.0.1:8771/（VoxLink）、http://127.0.0.1:8771/learn/（歷年課程）
python 工具/本機試看.py admin     http://127.0.0.1:8772/admin/（密碼印在畫面上，是假的）
python 工具/本機試看.py portal    http://127.0.0.1:8773/
python 工具/本機試看.py chat      http://127.0.0.1:8774/#/chat（對話、模式、實驗室專案；模型與網頁都是假的，金鑰印在畫面上）
python 工具/本機試看.py m3d       http://127.0.0.1:8775/m3d/（3D 建模；人是畫出來的替身，要先 pip install pillow numpy scipy。鑰匙印在畫面上，是假的）
按 Ctrl+C 結束。第一次會準備環境，要幾分鐘。
© 2026 Ming-An Chen. All rights reserved.
"""
import contextlib
import datetime as dt
import json
import mimetypes
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPS = {"voxlink": ("VoxLink", "requirements-server.txt"), "admin": ("OmnisAdmin", "requirements.txt"), "chat": ("LOCALLLM/agent", "requirements.txt")}


def voxlink(tmp):
    import test_library as fake
    import uvicorn
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from voxlink.api import create_app
    from voxlink.models import Recording
    from voxlink.settings import Settings

    cfg = Settings(data_dir=tmp, admin_token="fake", worker_token="fake-w", notedistill_token="fake-n", secure_cookie=False, open_access=True)
    app, lib = create_app(cfg), "/api/v1/library"
    with TestClient(app) as c:
        c.post("/api/v1/courses/import", files={"file": ("c.ics", fake.ICS.encode(), "text/calendar")}).raise_for_status()
        term = next(t["id"] for t in c.get(lib + "/tree").json()["terms"] if t["code"] == "115-1")
        for n, course in enumerate(c.get(lib + "/tree", params={"term_id": term}).json()["courses"]):
            for week in range(1, 14):
                for kind, name, body in (("slides", "第%d週投影片.pdf", fake.PDF), ("note", "第%d週筆記.md", "# 重點\n示範內容".encode())):
                    if (week + n) % (2 if kind == "note" else 5):   # 故意缺幾週，才看得出完整度
                        c.post(lib + "/items", data={"course_id": str(course["id"]), "kind": kind, "week": str(week)},
                               files={"file": (name % week, body + str(week).encode(), "application/octet-stream")}).raise_for_status()
    with Session(create_engine(cfg.db_url)) as s:
        for n, (course, first) in enumerate((("機器學習", dt.datetime(2026, 9, 15, 1)), ("永續發展", dt.datetime(2026, 9, 17, 6)))):
            for week in (2, 3, 4, 6, 7, 10, 11, 12, 13, 14):
                state = "completed" if week < 13 else "needs_review" if week == 13 else ("transcribing", "queued")[n]
                done = state in ("completed", "needs_review")
                s.add(Recording(owner_id=1, original_filename="%s_第%d週.m4a" % (course, week), size_bytes=48_000_000, duration_s=9600,
                                recorded_at=first + dt.timedelta(weeks=week - 1), status=state, term="115-1", course_name=course, week=week,
                                course_confirmed=True, match_source="schedule", audio_sha256="%064d" % (n * 100 + week),
                                asr_model="large-v3" if done else "", transcript_version=int(done)))
        s.commit()
    print("VoxLink   http://127.0.0.1:8771/\n歷年課程  http://127.0.0.1:8771/learn/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8771, log_level="warning")


def admin(tmp):
    import conftest as fake
    import uvicorn

    services = tmp / "services.json"
    services.write_text(json.dumps({"services": [
        {"id": "portal", "name": "OMNIS Portal", "url": "http://fake-portal/", "expect_status": 200},
        {"id": "broken", "name": "示範：壞掉的服務", "url": "http://fake-broken/", "app_id": "WEBAPP-02"}]}), encoding="utf-8")
    cfg = fake.Settings(password_hash=fake.PASSWORD_HASH, data_dir=tmp / "data", prefix="/admin", secure_cookie=False, trust_proxy=False,
                        services_file=str(services), notes_file="", apps_js=str(ROOT / "portal" / "apps.js"), voxlink_url=fake.VOXLINK_URL,
                        voxlink_token=fake.VOXLINK_TOKEN, gate_url=fake.GATE_URL, imagegen_url="")
    print("管理後台  http://127.0.0.1:8772/admin/\n假密碼    " + fake.PASSWORD, flush=True)
    uvicorn.run(fake.create_app(cfg, fetch=fake.FakeUpstream(fake.healthy_routes())), host="127.0.0.1", port=8772, log_level="warning")


def chat(tmp):
    import fake_llm
    import httpx
    import uvicorn
    from fastapi import FastAPI, Request
    from fastapi.responses import StreamingResponse
    from fastapi.staticfiles import StaticFiles
    from omnis_agent.config import Settings
    from omnis_agent.server import create
    from omnis_agent.web import canon

    demo = tmp / "demo"
    demo.mkdir()
    (demo / "app.py").write_text("def start_queue(limit):\n    # 排隊上限\n    return limit\n", encoding="utf-8")
    projects = tmp / "projects.json"
    projects.write_text(json.dumps({"示範專案": {"path": "demo", "level_max": "R3", "web": True, "checks": {"測試": ["python", "-c", "print('全部通過')"]}}}), encoding="utf-8")
    srv, url = fake_llm.start()
    app = create(Settings(base_url=url, api_key="fake", data_dir=tmp / "data", projects_file=projects, secure_cookie=False, tools_key="fake"))

    async def search(query, news=False):
        return [{"title": f"示範結果：{query}", "url": "https://example.com/a", "text": "這是假的搜尋結果。", "date": "2026-12-17"}]

    async def page(u):
        return {"url": canon(u), "title": "示範網頁", "text": "這是假的網頁內容。", "links": []}
    real = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def life(a):
        async with real(a) as state:
            svc = a.state.svc
            svc.web.search, svc.web.page = search, page
            svc.keys.add_member("demo", "示範同學", "member")
            print("對話      http://127.0.0.1:8774/#/chat\n對話金鑰  fake\n個人金鑰  " + svc.keys.issue("demo")
                  + '\n訊息裡寫一行 CALL 工具名 {參數}，假模型就會照做，例如：\n  CALL write_file {"path": "new.txt", "content": "第一行"}\n  CALL web_search {"query": "排隊"}', flush=True)
            yield state
    app.router.lifespan_context = life
    site = FastAPI()          # 跟正式站一樣分開送：/agent、/tools 給 Agent 服務，其他是 Portal

    @site.post("/v1/chat/completions")
    async def v1(request: Request):
        body = await request.body()

        async def relay():
            async with httpx.AsyncClient(timeout=60, trust_env=False) as c, c.stream("POST", url + "/chat/completions", content=body) as r:
                async for part in r.aiter_raw():
                    yield part
        return StreamingResponse(relay(), media_type="text/event-stream")

    mimetypes.add_type("text/javascript", ".js")
    site.mount("/", StaticFiles(directory=ROOT / "portal", html=True))

    async def front(scope, receive, send):
        mine = scope["type"] == "lifespan" or scope["path"].startswith(("/agent", "/tools/"))
        await (app if mine else site)(scope, receive, send)
    uvicorn.run(front, host="127.0.0.1", port=8774, log_level="warning")


def m3d(tmp):
    import time

    import numpy as np
    from PIL import Image, ImageChops
    import live
    import test_live as toy
    import web

    def figure(turn, w, h, zoom=1.0, shift=0.0):
        """替身：一顆頭加肩膀，身上一格一格的顏色，轉起來看得出方向。"""
        y, x = np.mgrid[0:h, 0:w]
        x, y = (x - w / 2) / h * 2 / zoom + shift, (y - h / 2) / h * 2 / zoom
        out = np.repeat(np.repeat(np.linspace(214, 188, h)[:, None, None], w, 1), 3, 2)
        paint = np.array([(108, 160, 214), (236, 196, 120), (120, 190, 160), (226, 140, 130), (176, 150, 210)])
        for cy, rx, ry in ((1.0, .86, .55), (-.12, .36, .5)):
            u, v = x / rx, (y - cy) / ry
            z = np.sqrt(np.clip(1 - u * u - v * v, 0, 1))
            cell = (np.floor((np.degrees(np.arctan2(u, z)) + turn) / 24) * 2 + np.floor(np.degrees(np.arcsin(np.clip(v, -1, 1))) / 20) * 3).astype(int) % 5
            on = z > 0
            out[on] = (paint[cell] * (.55 + .45 * z)[..., None])[on]
        return Image.fromarray(out.astype("uint8"))

    (Path(tmp) / "installed.json").write_text(json.dumps({"matte": {"路徑": str(tmp)}}), encoding="utf-8")       # 當成裝好了去背模型
    web.locate.few = lambda home=None: ["示範"]                                                                   # 也當成裝好了補角度的模型：一到十九張照片能按「開始」
    app = web.App(tmp, "fake", gate=lambda: {"on": True, "using": {"job": "3D 人像訓練", "mib": 8000, "held_s": 540}, "waiting": [{"job": "語音轉文字"}]})
    gates = {"位移_px": .5, "輪廓中位數_px": 1.0, "輪廓九成五_px": 3.0, "顏色中位數_階": 3.0, "細節保留率_最低": .7}
    photos = [{"name": "IMG_%d.JPG" % (2101 + i), "file": "%03d.jpg" % i, "size": 2_400_000} for i in range(52)]
    head = {"設定": {"來源": "繞拍", "張數": 52, "身體": "半身", "高度_公尺": .6, "高度來源": "填的", "步數": 10000}, "補角度": "不用（來源本身就繞了一圈）", "用時": {"挑畫面": 21, "相機位置": 298, "訓練": 1450, "裁切": 9, "分段": 1210, "比分": 14, "算圖": 505, "疊圖": 73},
            "畫面": {"留下": 50, "重拍": [], "注意": ["2 張是糊的（IMG_2116.JPG、IMG_2138.JPG），已經拿掉"]}, "角度": {"算得出位置": 50, "畫面": 50, "最大缺口": 15, "重拍": [], "注意": []}, "去背": "做了", "錨點": None}
    rest = {"訓練": {"步數": 10000, "解析度": 2160, "點數上限": 4_000_000, "分鐘": 24.2, "顯存最高_MiB": 13100, "降級": []}, "裁切": {"全部": 1_900_000, "留下": 820_000}, "分段": {"頭": {"做": True, "說明": "", "接回去": {"頭": 420_000, "身體": 400_000}}},
            "比分": {"張數": 7, "平均_dB": 33.4, "最差_dB": 29.8}, "算圖": {"特寫": "", "轉盤": ["半身", "臉"], "每圈張數": 24}, "疊圖": {"張數": 8, "過關": 7, "總結": {}}, "成果頁": "out/成果.html"}

    few = {"設定": {**head["設定"], "來源": "照片", "張數": 3}, "補角度": {"照片": 3, "補了幾張": 72, "並排": "gen/sheet.jpg", "沒畫成": [{"哪裡": "頭，右後方 135 度", "原因": "畫了 3 次都沒有照著底圖畫。最後一次：人的輪廓只重疊 68%，要 75% 以上"}]},
           "用時": {"補角度": 1020, "挑畫面": 2, "相機位置": 3, "去背": 70, "錨點": 6}, "畫面": {"留下": 75, "重拍": [], "注意": []}, "角度": {"算得出位置": 75, "畫面": 75, "最大缺口": 11, "重拍": [], "注意": []}, "錨點": {"照片": 3, "沒用上": 0}}

    def job(n, name, version, state, done, more=(), **kw):
        d = app.root / ("20261224-%012d" % n)
        (d / "work" / "out").mkdir(parents=True)
        (d / "input").mkdir()
        app.save({"id": d.name, "name": name, "made": time.time() - 86400 + n * 3600, "state": state, "files": photos, "settings": {"body": "半身"}, "version": version, "why": "", "redo": "", "queued": 0, "began": time.time() - 900, **kw})
        (d / "work" / "run.json").write_text(json.dumps({"來源": "input", "done": done, "report": {**head, **dict(more)}}, ensure_ascii=False), encoding="utf-8")
        return d / "work" / "out"

    for n, version in ((1, 1), (2, 2)):
        out = job(n, "人像：示範（替身）", version, "done", web.STEPS, rest)
        for folder, zoom, shift in (("turn", .8, 0), ("turn_face", 1.5, 0), ("close", 1.5, 0)):
            (out / "render" / folder).mkdir(parents=True)
            for i in range(24 if folder != "close" else 0):
                figure(15 * i, 960, 640, zoom, shift).save(out / "render" / folder / ("turn_%03d.jpg" % i), quality=88)
        figure(20, 960, 1200, 1.3).save(out / "render" / "close" / "render.png")
        (out / "render" / "views.json").write_text(json.dumps([{"名稱": "半身", "資料夾": "turn", "張數": 24}, {"名稱": "臉", "資料夾": "turn_face", "張數": 24}], ensure_ascii=False), encoding="utf-8")
        rows, whole = [], out / "overlay" / "whole"
        whole.mkdir(parents=True)
        for i in range(8):
            a, b = figure(45 * i, 480, 640, .9), figure(45 * i + 1, 480, 640, .9)
            for kind, im in (("photo", a), ("render", b), ("blend", Image.blend(a, b, .5)), ("diff", ImageChops.invert(ImageChops.difference(a, b)))):
                im.save(whole / ("%d_%s.jpg" % (i, kind)), quality=88)
            rows.append({"名稱": "f_%04d" % (1 + 7 * i), "位移量_px": .21, "輪廓": {"中位數_px": .62, "九成五_px": 2.4 if i else 3.4}, "顏色": {"中位數_階": 2.1}, "細節": {"細節保留率": .81}, "沒過": [] if i else ["外框差比較多的地方到 3.4 像素（門檻 3.0）"],
                         "圖": {k: "%d_%s.jpg" % (i, k) for k in ("photo", "render", "blend", "diff")}})
        (whole / "overlay.json").write_text(json.dumps({"門檻": gates, "每張": rows}, ensure_ascii=False), encoding="utf-8")
        (out / "overlay" / "index.json").write_text(json.dumps([{"代號": "whole", "名稱": "整個人", "張數": 8, "過關": 7}], ensure_ascii=False), encoding="utf-8")
        (out / "compare").mkdir()
        for i in range(7):
            pair = Image.new("RGB", (960, 640))
            for k in (0, 1):
                pair.paste(figure(52 * i + k, 480, 640, .9), (480 * k, 0))
            pair.save(out / "compare" / ("pair-%d.jpg" % (i + 1)), quality=88)
        (out / "compare" / "scores.json").write_text(json.dumps({"pairs": [{"n": i + 1, "name": "f_%04d" % (1 + 8 * i), "psnr": 29.8 + i} for i in range(7)]}), encoding="utf-8")
        (out.parent / "check.json").write_text(json.dumps({"量測": [{"file": "f_%04d.png" % (i + 1), "from": "%03d.jpg" % i} for i in range(52)]}), encoding="utf-8")
        live.write(*toy.work(out.parent, toy.person()[0], toy.HEAD))        # 即時檢視用的小人，跟測試是同一個
        (out / "成果.html").write_text("示範", encoding="utf-8")
    job(3, "人像：拍太少", 1, "stopped", ["補角度"], {"畫面": None}.items(), why="停在「挑畫面」：清楚的畫面只有 9 張，至少要 20 張")
    out = job(4, "人像：示範（正在跑）", 1, "running", web.STEPS[:5], few, files=photos[:3])
    (out / "gen").mkdir()
    sheet = Image.new("RGB", (6 * 480 + 40, 640), "white")                 # 左起照片、去背以後、模型照著畫的四面
    for i, turn in enumerate((0, 0, 0, 90, 180, 270)):
        sheet.paste(figure(turn, 480, 640, .9), (480 * i + 20 * min(i, 2), 0))
    sheet.save(out / "gen" / "sheet.jpg", quality=88)
    (out / "rung.json").write_text(json.dumps({"rung": [2160, 4_000_000], "tried": [{"解析度": 2880}]}), encoding="utf-8")
    for k, step in enumerate((1666, 3332)):        # 存過兩次檔，才推得出現在第幾步
        (out / ("export_%d.ply" % step)).write_bytes(b"x")
        os.utime(out / ("export_%d.ply" % step), (time.time() - 440 + 220 * k,) * 2)
    os.utime(out / "rung.json", (time.time() - 660,) * 2)
    print("3D 建模   http://127.0.0.1:8775/m3d/\n假鑰匙    fake", flush=True)
    web.server(app, 8775).serve_forever()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    if which == "portal":
        print("Portal    http://127.0.0.1:8773/", flush=True)
        return subprocess.call([sys.executable, "-m", "http.server", "8773", "--bind", "127.0.0.1", "-d", str(ROOT / "portal")])
    if which == "m3d":
        sys.path[:0] = [str(ROOT / "專案" / "Modeling3D"), str(ROOT / "專案" / "Modeling3D" / "tests")]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            m3d(Path(tmp))
        return 0
    if which not in APPS:
        print(__doc__)
        return 1
    folder = ROOT / "專案" / APPS[which][0]
    if os.environ.get("OMNIS_PREVIEW") != "1":   # 先換到那個服務的測試環境，再跑一次自己
        from test_all import python_for
        return subprocess.call([python_for(folder, APPS[which][1]), str(Path(__file__)), which], env={**os.environ, "OMNIS_PREVIEW": "1", "PYTHONUTF8": "1"})
    sys.path[:0] = [str(folder), str(folder / "tests")]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        {"voxlink": voxlink, "admin": admin, "chat": chat}[which](Path(tmp))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
