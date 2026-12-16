"""大任務借顯卡的用戶端測試：真的仲裁器，假的 Ollama。

python -m unittest discover -s 專案/ComputeQueue/tests
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

APPS = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(APPS / "ComputeQueue"), str(APPS / "LOCALLLM" / "host")]
import test_gpu_gate as G  # noqa: E402  （它會先把各種等待時間調短）
import gpu_gate  # noqa: E402
import gpu_lease as L  # noqa: E402


class Lease(unittest.TestCase):
    def setUp(self):
        ollama = G.FakeOllama()
        self.gate = gpu_gate.Gate(ollama.addr, vram=lambda: 15000, images=ollama.addr)
        proxy, control = gpu_gate.serve(self.gate, 0, 0)
        for s in (proxy, control, ollama.srv):
            self.addCleanup(s.shutdown)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.table = Path(d.name) / "r.json"
        self.table.write_text('{"reservations": []}', encoding="utf-8")
        for p in (mock.patch.object(L, "CONTROL", f"http://127.0.0.1:{control.server_address[1]}"), mock.patch.object(L, "BEAT_S", 0.2),
                  mock.patch.dict(os.environ, {"SCHEDULER_RESERVATIONS": str(self.table)})):
            p.start()
            self.addCleanup(p.stop)

    def test_keeps_alive_then_returns(self):
        with L.gpu_lease("生圖", 1000) as lease:
            self.assertTrue(lease["ok"])
            time.sleep(1.5)                          # 超過心跳上限 1 秒，靠自動續約撐住
            self.gate.reap()
            self.assertIsNotNone(self.gate.lease)
            self.assertFalse(lease["lost"])
        self.assertIsNone(self.gate.lease)

    def test_returned_even_when_job_crashes(self):
        with self.assertRaises(RuntimeError):
            with L.gpu_lease("生圖", 1000):
                raise RuntimeError("當掉")
        self.assertIsNone(self.gate.lease)

    def test_job_is_told_when_lease_is_taken_back(self):
        """規則第 3 節第 4 點：租約被收回就要停手，所以程式要看得到。"""
        with L.gpu_lease("生圖", 1000) as lease:
            self.gate.release(lease["lease"], "測試收回")
            time.sleep(0.6)
            self.assertTrue(lease["lost"])

    def test_gate_not_running(self):
        with mock.patch.object(L, "CONTROL", "http://127.0.0.1:9"):
            with L.gpu_lease("生圖", 1000) as lease:
                self.assertIsNone(lease)

    def test_yields_to_reservation(self):
        """別的專案保留顯卡時，不能去借。"""
        every = {"project": "SDGS", "weekdays": [1, 2, 3, 4, 5, 6, 7], "start": "00:00", "end": "23:59", "needs": ["gpu"]}
        more = {**every, "start": "23:59", "end": "00:01"}
        self.table.write_text(json.dumps({"reservations": [every, more]}), encoding="utf-8")
        with L.gpu_lease("生圖", 1000, project="LOCALLLM") as lease:
            self.assertFalse(lease["ok"])
            self.assertIn("SDGS", lease["reason"])
        with L.gpu_lease("上課用", 1000, project="SDGS") as lease:
            self.assertTrue(lease["ok"])


if __name__ == "__main__":
    unittest.main()
