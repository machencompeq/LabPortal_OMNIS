"""保留時段的正確性測試。只用標準函式庫：

python -m unittest discover -s 專案/Scheduler/tests
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reservation as r  # noqa: E402

TUE = {"project": "SDGS", "weekdays": [2], "start": "13:20", "end": "15:10"}      # 2026-12-15 是週二


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=r.TW)


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.file = Path(d.name) / "r.json"
        env = mock.patch.dict(os.environ, {"SCHEDULER_RESERVATIONS": str(self.file)})
        env.start()
        self.addCleanup(env.stop)

    def put(self, *items):
        self.file.write_text(json.dumps({"reservations": items}, ensure_ascii=False), encoding="utf-8")

    def load(self, *items):
        self.put(*items)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            rows = r.load()
        return rows, err.getvalue()

    def blocked(self, when, who="VoxLink", need="gpu", items=(TUE,)):
        return r.blocking(who, need, at(when), self.load(*items)[0]) is not None

    def run_cli(self, *argv, now=None):
        out, err = io.StringIO(), io.StringIO()
        patch = mock.patch.object(r, "datetime", wraps=datetime) if now else contextlib.nullcontext()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), patch as dt:
            if now:
                dt.now.side_effect = lambda tz=None: at(now)
            try:
                code = r.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()


class Windows(Case):
    def test_edges(self):
        """開始那一刻算在內，結束那一刻不算。"""
        for t, want in (("13:19:59", False), ("13:20:00", True), ("15:09:59", True), ("15:10:00", False)):
            with self.subTest(t):
                self.assertEqual(self.blocked(f"2026-12-15 {t}"), want)

    def test_same_start_and_end_means_24_hours(self):
        """00:00 到 00:00 是保留一整天，VoxLink 的測試也靠這條規則。"""
        x = {**TUE, "start": "00:00", "end": "00:00"}
        for t, want in (("14 23:59:59", False), ("15 00:00:00", True), ("15 23:59:59", True), ("16 00:00:00", False)):
            with self.subTest(t):
                self.assertEqual(self.blocked(f"2026-12-{t}", items=[x]), want)

    def test_only_that_weekday(self):
        hits = [d for d in range(14, 21) if self.blocked(f"2026-12-{d} 14:00")]
        self.assertEqual(hits, [15])

    def test_over_midnight(self):
        x = {**TUE, "start": "23:00", "end": "01:00"}
        for t, want in (("2026-12-15 22:59", False), ("2026-12-15 23:00", True), ("2026-12-16 00:59", True),
                        ("2026-12-16 01:00", False), ("2026-12-15 00:30", False)):
            with self.subTest(t):
                self.assertEqual(self.blocked(t, items=[x]), want)

    def test_over_midnight_on_the_last_day(self):
        x = {**TUE, "start": "23:00", "end": "01:00", "until": "2026-12-15"}
        self.assertTrue(self.blocked("2026-12-16 00:30", items=[x]))
        self.assertFalse(self.blocked("2026-12-22 23:30", items=[x]))

    def test_from_until_include_both_days(self):
        x = {**TUE, "from": "2026-12-08", "until": "2026-12-15"}
        got = [d for d in ("2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22") if self.blocked(f"{d} 14:00", items=[x])]
        self.assertEqual(got, ["2026-12-08", "2026-12-15"])

    def test_single_date_new_year_and_leap_day(self):
        for day, nxt in (("2026-12-31", "2027-01-01"), ("2028-02-29", "2028-03-01")):
            x = {"project": "SDGS", "date": day, "start": "23:30", "end": "00:30"}
            with self.subTest(day):
                self.assertTrue(self.blocked(f"{nxt} 00:10", items=[x]))
                self.assertFalse(self.blocked(f"{nxt} 23:40", items=[x]))

    def test_vm_in_utc_gets_the_same_answer(self):
        """VM 的系統時區不是台灣也要算對。"""
        rows = self.load(TUE)[0]
        utc = datetime(2026, 12, 15, 6, 0, tzinfo=timezone.utc)      # 台灣 14:00
        self.assertTrue(r.blocking("VoxLink", "gpu", utc, rows))
        self.assertFalse(r.blocking("VoxLink", "gpu", utc + timedelta(hours=8), rows))

    def test_every_minute_of_a_week(self):
        """整週每一分鐘都跟另一種算法對答案。"""
        rows = self.load(TUE, {"project": "A", "weekdays": [5, 7], "start": "22:00", "end": "02:00"})[0]
        t = at("2026-12-14 00:00")
        for i in range(7 * 1440):
            now, m = t + timedelta(minutes=i), i % 1440
            day = now.isoweekday()
            want = (day == 2 and 800 <= m < 910) or (day in (5, 7) and m >= 1320) or (day in (6, 1) and m < 120 and not (day == 1 and i < 1440))
            # 週一凌晨屬於上一個週日的時段，也要擋
            want = want or (day == 1 and m < 120)
            self.assertEqual(bool(r.blocking("VoxLink", "gpu", now, rows)), want, now)


class Who(Case):
    def test_owner_keeps_working(self):
        self.assertFalse(self.blocked("2026-12-15 14:00", who="SDGS"))

    def test_owner_name_ignores_case(self):
        self.assertFalse(self.blocked("2026-12-15 14:00", who="sdgs"))

    def test_owner_maintenance_also_yields(self):
        self.assertTrue(self.blocked("2026-12-15 14:00", who="_maintenance"))

    def test_only_reserved_resources(self):
        x = {**TUE, "needs": ["gpu"]}
        self.assertTrue(self.blocked("2026-12-15 14:00", need="gpu", items=[x]))
        self.assertFalse(self.blocked("2026-12-15 14:00", need="network", items=[x]))

    def test_two_owners_at_once_block_each_other(self):
        items = [TUE, {**TUE, "project": "VoxLink"}]
        self.assertTrue(self.blocked("2026-12-15 14:00", who="SDGS", items=items))
        self.assertTrue(self.blocked("2026-12-15 14:00", who="VoxLink", items=items))


class Typos(Case):
    """打錯字：壞的那筆跳過並說明，其他照常有效，永遠不能丟例外讓服務停擺。"""
    BAD = [{"weekdays": [2], "start": "13:00", "end": "14:00"}, {**TUE, "start": "25:00"}, {**TUE, "end": "14:60"}, {**TUE, "start": "下午"},
           {"project": "A", "date": "2026/12/15", "start": "13:00", "end": "15:00"}, {**TUE, "until": "明年"}, {**TUE, "weekdays": [0]},
           {**TUE, "weekdays": [8]}, {"project": "A", "start": "13:00", "end": "15:00"}, {**TUE, "needs": ["顯卡"]}, {**TUE, "start": 1320}, "不是物件",
           {**TUE, "from": "2027-01-01", "until": "2026-01-01"}]

    def test_bad_row_is_skipped_and_good_row_stays(self):
        for bad in self.BAD:
            with self.subTest(bad):
                rows, err = self.load(bad, TUE)
                self.assertEqual(len(rows), 1)
                self.assertIn("第 1 筆", err)
                self.assertTrue(r.blocking("VoxLink", "gpu", at("2026-12-15 14:00"), rows))

    def test_harmless_variations_still_work(self):
        for x in ({**TUE, "needs": ["GPU"]}, {**TUE, "weekdays": ["2"]}, {**TUE, "start": "13:20 "}, {**TUE, "project": " SDGS "}):
            with self.subTest(x):
                self.assertTrue(self.blocked("2026-12-15 14:00", items=[x]))

    def test_broken_or_missing_file(self):
        for text in (None, "", "{", "[]", '{"reservations": null}', '{"reservations": {}}'):
            with self.subTest(text):
                self.file.unlink(missing_ok=True) if text is None else self.file.write_text(text, encoding="utf-8")
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(r.load(), [])

    def test_file_saved_by_notepad(self):
        self.file.write_bytes(b"\xef\xbb\xbf" + json.dumps({"reservations": [TUE]}).encode())
        self.assertEqual(len(r.load()), 1)

    def test_check_command(self):
        self.put(TUE)
        self.assertEqual(self.run_cli("--check")[0], 0)
        self.put(TUE, {**TUE, "start": "25:00"})
        code, out, err = self.run_cli("--check")
        self.assertEqual(code, 1)
        self.assertIn("第 2 筆", out + err)


class Cli(Case):
    def test_exit_codes(self):
        self.put(TUE)
        self.assertEqual(self.run_cli("--as", "VoxLink", now="2026-12-15 14:00")[0], 75)
        self.assertEqual(self.run_cli("--as", "VoxLink", now="2026-12-15 16:00")[0], 0)
        self.assertEqual(self.run_cli("--as", "SDGS", now="2026-12-15 14:00")[0], 0)

    def test_wrong_resource_name_is_an_error(self):
        """--need 打錯字不能被當成沒有保留。"""
        self.put(TUE)
        self.assertNotIn(self.run_cli("--as", "VoxLink", "--need", "gpuu", now="2026-12-15 14:00")[0], (0, 75))

    def test_status_shows_window_from_yesterday(self):
        self.put({**TUE, "start": "23:00", "end": "01:00"})
        out = self.run_cli("--status", now="2026-12-16 00:30")[1]
        self.assertIn("進行中", out)

    def test_wait_gives_up_on_time(self):
        self.put({"project": "SDGS", "weekdays": [1, 2, 3, 4, 5, 6, 7], "start": "00:00", "end": "23:59"})
        clock = [0.0]
        with mock.patch.object(r.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(r.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)):
            code = self.run_cli("--as", "VoxLink", "--wait", "1", now="2026-12-15 14:00")[0]
        self.assertEqual(code, 75)
        self.assertEqual(clock[0], 3600)


class RealFile(unittest.TestCase):
    def test_the_file_in_this_repo_is_valid(self):
        self.assertEqual(r.problems(json.loads(r.DEFAULT_FILE.read_text(encoding="utf-8"))), [])


if __name__ == "__main__":
    unittest.main()


class OpenEnded(unittest.TestCase):
    """每週時段沒寫 until：照常生效，但 --check 與 --status 要提醒寫到學期末。"""

    def test_weekly_without_until_is_flagged(self):
        rows = [TUE, {**TUE, "until": "2027-01-31"}, {"project": "SDGS", "date": "2027-03-05", "start": "09:00", "end": "12:00"}]
        notes = r.open_ended(rows)
        self.assertEqual(len(notes), 1)
        self.assertIn("第 1 筆", notes[0])
        self.assertIn("學期末", notes[0])
