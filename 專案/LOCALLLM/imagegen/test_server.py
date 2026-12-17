"""server.py 的單元測試：假引擎、假租約，不碰 GPU。python -m unittest test_server"""
import base64
import contextlib
import http.client
import io
import json
import threading
import time
import unittest

import server


class FakeImage:
    def save(self, buf, format):
        buf.write(b"\x89PNG fake")


class FakeEngine:
    NEED_MIB = 100

    def __init__(self, delay=0.0, fail_prompt=None):
        self.delay = delay
        self.fail_prompt = fail_prompt
        self.encode_calls = []
        self.render_loads = 0
        self.render_kw = []

    def encode(self, prompts):
        self.encode_calls.append(list(prompts))
        return list(prompts)

    def Renderer(self):
        outer = self

        class R:
            def __enter__(self):
                outer.render_loads += 1
                return self

            def render(self, embed, w, h, seed, **kw):
                outer.render_kw.append(kw)
                time.sleep(outer.delay)
                if embed == outer.fail_prompt:
                    raise RuntimeError("boom")
                return FakeImage(), seed if seed is not None else 7, 0.1

            def __exit__(self, *a):
                return False

        return R()


def make_lease(result=None, gate=None):
    @contextlib.contextmanager
    def lease(job, need, wait):
        if gate:
            gate.wait(5)
        yield result if result is not None else {"ok": True, "lease": "x", "waited_s": 0}
    return lease


def call(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=json.dumps(body).encode() if body is not None else None,
                 headers={"Content-Type": "application/json"})
    r = conn.getresponse()
    return r.status, json.loads(r.read() or b"{}")


class ServerTests(unittest.TestCase):
    def start(self, engine=None, lease=None):
        self.engine = engine or FakeEngine()
        self.jobs = server.Jobs(self.engine, lease or make_lease(), lambda: {"lease": None})
        srv = server.serve(self.jobs, 0)
        self.addCleanup(srv.shutdown)
        self.port = srv.server_address[1]

    def wait_done(self, jid, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            status, job = call(self.port, "GET", f"/v1/images/jobs/{jid}")
            if job.get("status") in ("done", "error", "cancelled"):
                return job
            time.sleep(0.05)
        self.fail(f"工作 {jid} 沒做完")

    def test_submit_and_get_result(self):
        self.start()
        status, job = call(self.port, "POST", "/v1/images/jobs", {"prompt": "貓", "n": 2, "seed": 5})
        self.assertEqual(status, 202)
        done = self.wait_done(job["id"])
        self.assertEqual(done["status"], "done")
        self.assertEqual([i["seed"] for i in done["images"]], [5, 6])
        self.assertEqual(base64.b64decode(done["images"][0]["b64_png"]), b"\x89PNG fake")

    def test_model_whitelist_and_per_model_engine(self):
        self.start()
        self.jobs.engines["realvis"] = other = FakeEngine()
        for bad in ("../../etc/passwd", "sdxl", 5, ["realvis"], ""):
            code = call(self.port, "POST", "/v1/images/jobs", {"prompt": "a", "model": bad})[0]
            self.assertEqual(code, 400 if bad != "" else 202, bad)
        status, job = call(self.port, "POST", "/v1/images/jobs", {"prompt": "人像", "model": "realvis"})
        self.assertEqual(status, 202)
        self.assertEqual(self.wait_done(job["id"])["status"], "done")
        self.assertEqual(other.encode_calls, [["人像"]])

    def png_b64(self, w=64, h=48, fmt="PNG"):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (w, h), (200, 30, 30)).save(buf, format=fmt)
        return base64.b64encode(buf.getvalue()).decode()

    def test_edit_img2img(self):
        self.start()
        edit = FakeEngine()
        edit.SUPPORTS_EDIT = True
        self.jobs.engines["realvis"] = edit
        body = {"prompt": "油畫風", "mode": "edit", "model": "realvis", "size": "896x1152", "strength": 0.5,
                "image": "data:image/png;base64," + self.png_b64()}
        status, job = call(self.port, "POST", "/v1/images/jobs", body)
        self.assertEqual(status, 202, job)
        self.assertEqual(self.wait_done(job["id"])["status"], "done")
        kw = edit.render_kw[-1]
        self.assertEqual(kw["strength"], 0.5)
        self.assertEqual(kw["init_image"].size, (896, 1152))
        self.assertEqual(kw["init_image"].mode, "RGB")
        self.assertIsNone(self.jobs.jobs[job["id"]]["init_image"])     # 原圖用完就丟
        self.assertEqual(self.engine.render_kw, [])                    # 文字生圖引擎沒被叫到

    def test_edit_validation(self):
        self.start()
        edit = FakeEngine()
        edit.SUPPORTS_EDIT = True
        self.jobs.engines["realvis"] = edit
        good = self.png_b64()
        base = {"prompt": "a", "mode": "edit", "model": "realvis"}
        cases = [
            ({**base, "model": "zimage", "image": good}, 400),             # Z-Image 不支援圖生圖
            ({**base}, 400),                                               # 沒圖
            ({**base, "image": "not base64!!"}, 400),
            ({**base, "image": base64.b64encode(b"GIF89a....").decode()}, 400),
            ({**base, "image": "data:image/svg+xml;base64," + good}, 400),
            ({**base, "image": self.png_b64(fmt="BMP")}, 400),             # 不收 BMP
            ({**base, "image": "A" * (server.MAX_IMAGE_B64 + 4)}, 400),
            ({**base, "image": good, "strength": 0.95}, 400),
            ({**base, "image": good, "strength": "nan"}, 400),
            ({**base, "image": good, "strength": [1]}, 400),
            ({**base, "image": self.png_b64(fmt="JPEG")}, 202),
            ({**base, "image": self.png_b64(fmt="WEBP"), "strength": 0.2}, 202),
        ]
        for body, code in cases:
            self.assertEqual(call(self.port, "POST", "/v1/images/jobs", body)[0], code, {k: str(v)[:40] for k, v in body.items()})

    def tryon_engine(self, mask="MASK"):
        eng = FakeEngine()
        eng.SUPPORTS_TRYON = True
        eng.PARTS = ("upper", "lower", "dress")
        eng.CONTROLS = ("off", "canny")
        eng.CONTROL_SCALE_RANGE = (0.2, 1.0)
        eng.mask_calls = []

        def make_mask(image, part):
            eng.mask_calls.append(part)
            return mask
        eng.make_mask = make_mask
        return eng

    def test_tryon_passes_mask_and_drops_image(self):
        self.start()
        eng = self.tryon_engine()
        self.jobs.engines["tryon"] = eng
        body = {"prompt": "紅色洋裝", "mode": "tryon", "part": "dress", "size": "896x1152", "image": self.png_b64()}
        status, job = call(self.port, "POST", "/v1/images/jobs", body)
        self.assertEqual(status, 202, job)
        self.assertEqual(self.wait_done(job["id"])["status"], "done")
        self.assertEqual(eng.mask_calls, ["dress"])
        kw = eng.render_kw[-1]
        self.assertEqual(kw["mask"], "MASK")
        self.assertEqual(kw["init_image"].size, (896, 1152))
        self.assertIsNone(self.jobs.jobs[job["id"]]["init_image"])
        self.assertIsNone(self.jobs.jobs[job["id"]]["mask"])
        self.assertEqual(self.engine.render_kw, [])

    def test_tryon_no_clothes_found_skips_gpu(self):
        self.start()
        eng = self.tryon_engine(mask=None)
        self.jobs.engines["tryon"] = eng
        body = {"prompt": "外套", "mode": "tryon", "image": self.png_b64()}
        status, job = call(self.port, "POST", "/v1/images/jobs", body)
        done = self.wait_done(job["id"])
        self.assertEqual(done["status"], "error")
        self.assertIn("找不到", done["message"])
        self.assertEqual(eng.render_loads, 0)

    def test_tryon_validation(self):
        self.start()
        self.jobs.engines["tryon"] = self.tryon_engine()
        good = self.png_b64()
        base = {"prompt": "a", "mode": "tryon", "image": good}
        cases = [
            ({**base, "part": "head"}, 400),
            ({**base, "part": ["upper"]}, 400),
            ({"prompt": "a", "mode": "tryon"}, 400),                       # 沒圖
            ({**base, "image": "not base64!!"}, 400),
            ({"prompt": "a", "model": "tryon", "image": good}, 400),       # 一般模式不能直接選 tryon
            ({**base, "model": "zimage"}, 202),                            # model 欄位被忽略，一律 tryon
            ({**base, "part": "lower"}, 202),
        ]
        for body, code in cases:
            self.assertEqual(call(self.port, "POST", "/v1/images/jobs", body)[0], code, {k: str(v)[:40] for k, v in body.items()})

    def inpaint_engine(self, mask="MASK"):
        eng = self.tryon_engine(mask)
        eng.SUPPORTS_INPAINT = True
        eng.text_calls = []
        eng.make_mask_text = lambda image, target: (eng.text_calls.append(target), mask)[1]
        eng.encode_plain = lambda prompts: [f"PLAIN:{p}" for p in prompts]
        return eng

    def test_inpaint_uses_text_mask_and_plain_prompt(self):
        self.start()
        eng = self.inpaint_engine()
        self.jobs.engines["tryon"] = eng
        body = {"prompt": "a vase", "mode": "inpaint", "target": "cup", "image": self.png_b64()}
        status, job = call(self.port, "POST", "/v1/images/jobs", body)
        self.assertEqual(status, 202, job)
        self.assertEqual(self.wait_done(job["id"])["status"], "done")
        self.assertEqual(eng.text_calls, ["cup"])
        self.assertEqual(eng.mask_calls, [])                           # 沒走衣服分割
        self.assertEqual(eng.render_kw[-1]["mask"], "MASK")
        self.assertEqual(eng.encode_calls, [])                         # 用 encode_plain，不是穿衣服的 encode

    def test_inpaint_target_not_found_skips_gpu(self):
        self.start()
        eng = self.inpaint_engine(mask=None)
        self.jobs.engines["tryon"] = eng
        _, job = call(self.port, "POST", "/v1/images/jobs", {"prompt": "x", "mode": "inpaint", "target": "cup", "image": self.png_b64()})
        done = self.wait_done(job["id"])
        self.assertEqual(done["status"], "error")
        self.assertIn("找不到", done["message"])
        self.assertEqual(eng.render_loads, 0)

    def test_inpaint_validation(self):
        self.start()
        self.jobs.engines["tryon"] = self.inpaint_engine()
        good = self.png_b64()
        base = {"prompt": "a", "mode": "inpaint", "image": good, "target": "cup"}
        cases = [
            ({**base, "target": ""}, 400), ({**base, "target": "x" * (server.MAX_TARGET + 1)}, 400),
            ({**base, "target": ["cup"]}, 400), ({k: v for k, v in base.items() if k != "target"}, 400),
            ({**base, "image": "not base64!!"}, 400), ({**base}, 202),
        ]
        for body, code in cases:
            self.assertEqual(call(self.port, "POST", "/v1/images/jobs", body)[0], code, {k: str(v)[:40] for k, v in body.items()})

    def test_control_passthrough_and_validation(self):
        self.start()
        eng = self.inpaint_engine()
        self.jobs.engines["tryon"] = eng
        good = self.png_b64()
        base = {"prompt": "a", "mode": "inpaint", "target": "cup", "image": good}
        cases = [({**base, "control": "depth"}, 400), ({**base, "control": ["canny"]}, 400),
                 ({**base, "control": "canny", "control_scale": 2}, 400), ({**base, "control": "canny", "control_scale": "x"}, 400),
                 ({**base, "control": "off"}, 202), ({**base, "control": "canny", "control_scale": 0.5}, 202),
                 ({**base, "mode": "tryon", "part": "upper", "control": "canny"}, 202)]
        for body, code in cases:
            self.assertEqual(call(self.port, "POST", "/v1/images/jobs", body)[0], code, {k: str(v)[:30] for k, v in body.items()})
        status, job = call(self.port, "POST", "/v1/images/jobs", {**base, "control": "canny", "control_scale": 0.4})
        self.wait_done(job["id"])
        kw = eng.render_kw[-1]
        self.assertEqual((kw["control"], kw["control_scale"]), ("canny", 0.4))
        status, job = call(self.port, "POST", "/v1/images/jobs", base)
        self.wait_done(job["id"])
        self.assertIsNone(eng.render_kw[-1]["control"])

    def test_refs_passthrough_and_validation(self):
        self.start()
        eng = FakeEngine()
        eng.SUPPORTS_REFS = eng.SUPPORTS_EDIT = True
        eng.REF_KINDS = ("style", "face")
        eng.REF_SCALE_RANGE = (0.2, 1.0)
        self.jobs.engines["realvis"] = eng
        pic = "data:image/png;base64," + self.png_b64()
        base = {"prompt": "人像", "model": "realvis"}
        ok = [{"image": pic, "kind": "style"}, {"image": pic, "kind": "face"}]
        cases = [({**base, "refs": []}, 202), ({**base, "refs": ok}, 202), ({**base, "refs": ok * 3}, 400),
                 ({**base, "refs": [{"image": pic, "kind": "pose"}]}, 400), ({**base, "refs": [{"image": "zz", "kind": "face"}]}, 400),
                 ({**base, "refs": ["x"]}, 400), ({**base, "refs": "x"}, 400),
                 ({**base, "refs": ok, "ref_scale": 3}, 400), ({**base, "refs": ok, "ref_scale": "a"}, 400),
                 ({**base, "model": "zimage", "refs": ok}, 400),
                 ({**base, "mode": "edit", "strength": 0.5, "image": pic, "refs": ok, "ref_scale": 0.4}, 202)]
        for body, code in cases:
            self.assertEqual(call(self.port, "POST", "/v1/images/jobs", body)[0], code, {k: str(v)[:40] for k, v in body.items()})
        status, job = call(self.port, "POST", "/v1/images/jobs", {**base, "refs": ok, "ref_scale": 0.5})
        self.wait_done(job["id"])
        kw = eng.render_kw[-1]
        self.assertEqual([k for k, _ in kw["refs"]], ["style", "face"])
        self.assertEqual(kw["ref_scale"], 0.5)
        self.assertEqual(self.jobs.jobs[job["id"]]["refs"], [])           # 用完即丟
        status, job = call(self.port, "POST", "/v1/images/jobs", base)
        self.wait_done(job["id"])
        self.assertNotIn("refs", eng.render_kw[-1])

    def test_tryon_disabled_without_engine(self):
        self.start()
        body = {"prompt": "a", "mode": "tryon", "image": self.png_b64()}
        self.assertEqual(call(self.port, "POST", "/v1/images/jobs", body)[0], 400)

    def test_decode_rejects_pixel_bomb(self):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("1", (5000, 5000)).save(buf, format="PNG")   # 檔案很小、像素 2500 萬
        self.assertIsNone(server.decode_image(base64.b64encode(buf.getvalue()).decode(), 64, 64))

    def test_prepare_runs_before_lease_and_shows_prompt_used(self):
        order = []

        class Prep(FakeEngine):
            def prepare(self, prompt):
                order.append("prepare")
                return "english " + prompt, "註記"

        prep = Prep()

        @contextlib.contextmanager
        def lease(job, need, wait):
            order.append("lease")
            yield {"ok": True, "lease": "x", "waited_s": 0}

        self.start(lease=lease)
        self.jobs.engines["realvis"] = prep
        status, job = call(self.port, "POST", "/v1/images/jobs", {"prompt": "貓", "model": "realvis"})
        done = self.wait_done(job["id"])
        self.assertEqual(order[:2], ["prepare", "lease"])          # 先翻譯再拿顯卡
        self.assertEqual(prep.encode_calls, [["english 貓"]])
        self.assertEqual((done["prompt_used"], done["note"]), ("english 貓", "註記"))

    def test_job_added_while_waiting_gpu_is_not_run_unprepared(self):
        gate = threading.Event()

        class Prep(FakeEngine):
            def prepare(self, prompt):
                return "en:" + prompt, ""

        prep = Prep()
        self.start(lease=make_lease(gate=gate))
        self.jobs.engines["realvis"] = prep
        a = call(self.port, "POST", "/v1/images/jobs", {"prompt": "一", "model": "realvis"})[1]
        time.sleep(0.3)                                             # 第一個已在等顯卡
        b = call(self.port, "POST", "/v1/images/jobs", {"prompt": "二", "model": "realvis"})[1]
        gate.set()
        self.wait_done(a["id"]); self.wait_done(b["id"])
        self.assertEqual(prep.encode_calls, [["en:一"], ["en:二"]])  # 第二個下一輪才做，而且有翻譯

    def test_validation(self):
        self.start()
        for body, code in [({"prompt": ""}, 400), ({"prompt": "x" * 1001}, 400), ({"prompt": "a", "n": 5}, 400),
                           ({"prompt": "a", "size": "4096x4096"}, 400), ({"prompt": "a", "n": "x"}, 400),
                           ({"prompt": "a", "mode": "edit"}, 400), ({"prompt": "a", "mode": "x"}, 400)]:
            self.assertEqual(call(self.port, "POST", "/v1/images/jobs", body)[0], code, body)
        self.assertEqual(call(self.port, "GET", "/v1/images/jobs/nope")[0], 404)

    def test_queued_jobs_share_one_lease_and_one_model_load(self):
        gate = threading.Event()
        self.start(lease=make_lease(gate=gate))
        ids = [call(self.port, "POST", "/v1/images/jobs", {"prompt": p})[1]["id"] for p in ("a", "b", "c")]
        time.sleep(0.2)
        status, job = call(self.port, "GET", f"/v1/images/jobs/{ids[0]}")
        self.assertEqual(job["status"], "waiting_gpu")
        gate.set()
        for jid in ids:
            self.assertEqual(self.wait_done(jid)["status"], "done")
        self.assertEqual(self.engine.encode_calls, [["a", "b", "c"]])
        self.assertEqual(self.engine.render_loads, 1)

    def test_cancel_while_waiting_for_gpu(self):
        gate = threading.Event()
        self.start(lease=make_lease(gate=gate))
        a = call(self.port, "POST", "/v1/images/jobs", {"prompt": "a"})[1]["id"]
        b = call(self.port, "POST", "/v1/images/jobs", {"prompt": "b"})[1]["id"]
        self.assertEqual(call(self.port, "DELETE", f"/v1/images/jobs/{b}")[0], 200)
        gate.set()
        self.assertEqual(self.wait_done(a)["status"], "done")
        self.assertEqual(call(self.port, "GET", f"/v1/images/jobs/{b}")[1]["status"], "cancelled")
        self.assertEqual(self.engine.encode_calls, [["a"]])

    def test_gpu_refused_marks_error(self):
        self.start(lease=make_lease(result={"ok": False, "reason": "等不到顯卡（VoxLink）"}))
        jid = call(self.port, "POST", "/v1/images/jobs", {"prompt": "a"})[1]["id"]
        job = self.wait_done(jid)
        self.assertEqual(job["status"], "error")
        self.assertIn("等不到顯卡", job["message"])

    def test_one_failure_does_not_spoil_batch(self):
        gate = threading.Event()
        self.start(engine=FakeEngine(fail_prompt="bad"), lease=make_lease(gate=gate))
        bad = call(self.port, "POST", "/v1/images/jobs", {"prompt": "bad"})[1]["id"]
        good = call(self.port, "POST", "/v1/images/jobs", {"prompt": "good"})[1]["id"]
        gate.set()
        self.assertEqual(self.wait_done(bad)["status"], "error")
        self.assertEqual(self.wait_done(good)["status"], "done")

    def test_stops_when_lease_is_taken_back(self):
        """顯卡被收回後，還沒畫的都要停下來，並告訴使用者原因。"""
        lease = {"ok": True, "lease": "x", "waited_s": 0, "lost": True}
        self.start(lease=make_lease(result=lease))
        jid = call(self.port, "POST", "/v1/images/jobs", {"prompt": "a"})[1]["id"]
        job = self.wait_done(jid)
        self.assertEqual(job["status"], "error")
        self.assertIn("收回", job["message"])

    def test_queue_full(self):
        gate = threading.Event()
        self.start(lease=make_lease(gate=gate))
        call(self.port, "POST", "/v1/images/jobs", {"prompt": "first"})   # 被工作執行緒拿走、卡在等租約
        time.sleep(0.2)
        codes = [call(self.port, "POST", "/v1/images/jobs", {"prompt": str(i)})[0] for i in range(server.MAX_QUEUE + 1)]
        self.assertEqual(codes.count(429), 2)   # 第一筆還算在排隊裡（租約前沒移出），所以多出 2 筆被拒
        gate.set()

    def test_status_overview(self):
        self.start()
        status, ov = call(self.port, "GET", "/v1/images/status")
        self.assertEqual(status, 200)
        self.assertEqual(ov["state"], "idle")


if __name__ == "__main__":
    unittest.main()
