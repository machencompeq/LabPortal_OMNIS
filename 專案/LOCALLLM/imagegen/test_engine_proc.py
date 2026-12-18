"""engine_proc.py 的測試：用假的引擎模組在真的子程序裡跑，不碰 GPU。python -m unittest test_engine_proc"""
import base64
import contextlib
import importlib
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

import engine_proc
import server

FAKE = textwrap.dedent('''
    import os
    NEED_MIB = 100
    SUPPORTS_EDIT = True
    PARTS = ("upper",)

    def prepare(prompt):
        return prompt.upper(), "整理過"

    def make_mask(image, part):
        return image if part == "upper" else None

    class _Embed:                     # 模擬留在子程序裡的 CUDA tensor：只能在子程序用
        def __init__(self, text):
            self.text, self.pid = text, os.getpid()

    def encode(prompts):
        return [_Embed(p) for p in prompts]

    class Renderer:
        def __enter__(self):
            return self

        def render(self, embed, width, height, seed, **kw):
            if embed.pid != os.getpid():
                raise RuntimeError("嵌入向量被搬出子程序了")
            if embed.text == "BOOM":
                raise ValueError("壞掉了")
            if embed.text == "DIE":
                os._exit(3)
            from PIL import Image
            return Image.new("RGB", (width // 64, height // 64)), seed if seed is not None else 7, 0.1

        def __exit__(self, *exc):
            return False
''')


def setUpModule():
    global TMP
    TMP = tempfile.TemporaryDirectory()
    Path(TMP.name, "fake_engine_proc_mod.py").write_text(FAKE, encoding="utf-8")
    sys.path.insert(0, TMP.name)       # spawn 的子程序會帶著父程序的 sys.path


def tearDownModule():
    sys.path.remove(TMP.name)
    TMP.cleanup()


def fake_module():
    return importlib.import_module("fake_engine_proc_mod")


class SessionTests(unittest.TestCase):
    def test_round_trip_runs_in_child_and_child_exits(self):
        mod = fake_module()
        with engine_proc.session(mod) as eng:
            self.assertEqual(eng.NEED_MIB, 100)
            self.assertEqual(eng.PARTS, ("upper",))
            self.assertEqual(eng.prepare("cat"), ("CAT", "整理過"))
            embeds = eng.encode(["a", "b"])
            self.assertTrue(all(isinstance(e, int) for e in embeds))   # 前端只拿到編號
            with eng.Renderer() as r:
                image, seed, seconds = r.render(embeds[1], 128, 192, 5)
            self.assertEqual(image.size, (2, 3))
            self.assertEqual(seed, 5)
            proc = eng._proc
            self.assertTrue(proc.is_alive())
        self.assertFalse(proc.is_alive())          # 一批做完子程序就結束，記憶體還給系統

    def test_missing_function_is_absent_on_proxy(self):
        with engine_proc.session(fake_module()) as eng:
            self.assertIsNone(getattr(eng, "make_mask_text", None))
            self.assertIsNone(getattr(eng, "SUPPORTS_TRYON", None))
            self.assertIsNotNone(getattr(eng, "prepare", None))

    def test_child_does_not_start_until_first_call(self):
        with engine_proc.session(fake_module()) as eng:
            self.assertIsNone(eng._proc)
            self.assertEqual(eng.NEED_MIB, 100)    # 讀常數不用開子程序
            self.assertIsNone(eng._proc)

    def test_engine_exception_becomes_engine_error(self):
        with engine_proc.session(fake_module()) as eng:
            e = eng.encode(["BOOM", "ok"])
            with eng.Renderer() as r:
                with self.assertRaises(engine_proc.EngineError) as cm:
                    r.render(e[0], 64, 64, 1)
                self.assertIn("壞掉了", str(cm.exception))
                image, _, _ = r.render(e[1], 64, 64, 1)   # 同一個子程序還能繼續用
            self.assertEqual(image.size, (1, 1))

    def test_child_crash_raises_instead_of_hanging(self):
        t0 = time.time()
        with engine_proc.session(fake_module()) as eng:
            e = eng.encode(["DIE"])
            with self.assertRaises(engine_proc.EngineError):
                with eng.Renderer() as r:
                    r.render(e[0], 64, 64, 1)
        self.assertLess(time.time() - t0, 60)


class JobsWithSubprocessTests(unittest.TestCase):
    def test_jobs_run_through_child_process(self):
        mod = fake_module()

        @contextlib.contextmanager
        def lease(job, need, wait):
            yield {"ok": True, "lease": "x", "waited_s": 0}

        jobs = server.Jobs(mod, lease, lambda: {"lease": None},
                           open_engine=lambda model: engine_proc.session(mod))
        code, job = jobs.submit({"prompt": "貓", "n": 2, "seed": 9})
        self.assertEqual(code, 202)
        self.assertTrue(jobs.run_once())
        done = jobs.get(job["id"])
        self.assertEqual(done["status"], "done", done["message"])
        self.assertEqual([i["seed"] for i in done["images"]], [9, 10])
        self.assertTrue(base64.b64decode(done["images"][0]["b64_png"]).startswith(b"\x89PNG"))
        self.assertEqual(done["prompt_used"], "貓".upper())
        self.assertEqual(jobs.overview()["state"], "idle")

    def test_open_engine_failure_keeps_job_queued_and_state_idle(self):
        @contextlib.contextmanager
        def broken(model):
            raise OSError("開不了子程序")
            yield

        jobs = server.Jobs(fake_module(), None, lambda: {}, open_engine=broken)
        code, job = jobs.submit({"prompt": "貓"})
        with self.assertRaises(OSError):
            jobs.run_once()
        self.assertEqual(jobs.get(job["id"])["status"], "queued")
        self.assertEqual(jobs.overview()["state"], "idle")


if __name__ == "__main__":
    unittest.main()
