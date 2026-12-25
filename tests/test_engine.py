import datetime as dt
import os
import tempfile
import unittest
from unittest import mock

from bumo import config as config_mod
from bumo import scheduler
from bumo.engine import RunEngine


class FakeEngine(RunEngine):
    """把落盘与网络都拿掉的测试替身。"""

    def __init__(self, cfg, week_count=0, done_today=False):
        self.base_dir = tempfile.mkdtemp(prefix="bumo-test-")
        super().__init__(self.base_dir)
        self._cfg = cfg
        self._week_count = week_count
        self._done_today = done_today
        self.ran = 0

    def cfg(self):
        return self._cfg

    def state(self):
        return {"weeks": {}}

    def save_state(self, state):
        pass

    def week_count(self, state=None):
        return self._week_count

    def done_today(self, state=None):
        return self._done_today

    def run_once(self, pace_log=None):
        self.ran += 1
        return "rec-x", 2.5

    def log(self, message):
        pass


def base_cfg(**overrides):
    cfg = config_mod.default_config()
    cfg.update({"user": "test-user", "password": "pw", "per_week": 5})
    cfg.update(overrides)
    return cfg


class SchedulerTest(unittest.TestCase):
    def test_no_credentials(self):
        engine = FakeEngine(base_cfg(user="", password=""))
        status, message = scheduler.WeeklyScheduler(engine).evaluate(engine.cfg())
        self.assertEqual(status, scheduler.NO_CREDENTIALS)
        self.assertTrue(message)

    def test_week_full(self):
        engine = FakeEngine(base_cfg(), week_count=5)
        status, _ = scheduler.WeeklyScheduler(engine).evaluate(engine.cfg())
        self.assertEqual(status, scheduler.WEEK_FULL)

    def test_today_done(self):
        engine = FakeEngine(base_cfg(), week_count=2, done_today=True)
        status, _ = scheduler.WeeklyScheduler(engine).evaluate(engine.cfg())
        self.assertEqual(status, scheduler.TODAY_DONE)

    def test_all_seven_days_are_eligible_by_default(self):
        engine = FakeEngine(base_cfg(per_week=7))
        sched = scheduler.WeeklyScheduler(engine)
        for day in range(7):
            engine._week_count = day
            now = dt.datetime(2026, 10, 19 + day, 9, 0)
            self.assertEqual(sched.evaluate(engine.cfg(), now)[0], scheduler.RAN)
        engine._week_count = 7
        self.assertEqual(sched.evaluate(engine.cfg(), now)[0], scheduler.WEEK_FULL)

    def test_explicit_weekend_exclusion_still_works(self):
        engine = FakeEngine(base_cfg(allow_weekend=False))
        status, _ = scheduler.WeeklyScheduler(engine).evaluate(engine.cfg(), dt.datetime(2026, 10, 24, 9))
        self.assertEqual(status, scheduler.WEEKEND_SKIP)

    def test_outside_window(self):
        engine = FakeEngine(base_cfg(time_window=["06:30", "22:00"]))
        sched = scheduler.WeeklyScheduler(engine)
        self.assertFalse(sched.in_window(engine.cfg(), dt.datetime(2026, 10, 23, 23, 30)))
        self.assertTrue(sched.in_window(engine.cfg(), dt.datetime(2026, 10, 23, 12, 0)))

    def test_tick_runs_once(self):
        engine = FakeEngine(base_cfg())
        sched = scheduler.WeeklyScheduler(engine)
        # 强制落在时间窗内：把窗口放大到整天
        engine._cfg["time_window"] = ["00:00", "23:59"]
        engine._cfg["allow_weekend"] = True
        status = sched.tick()
        self.assertIn(status, (scheduler.RAN,))
        self.assertEqual(engine.ran, 1)


class EngineStateTest(unittest.TestCase):
    def test_cross_week_resets_count_and_retains_history(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = RunEngine(directory)
            with mock.patch.object(engine, "iso_week", return_value="2026-W43"):
                engine.mark_done("previous-week-record", 2.4)
                self.assertEqual(engine.week_count(), 1)
            with mock.patch.object(engine, "iso_week", return_value="2026-W44"):
                self.assertEqual(engine.week_count(), 0)
                self.assertFalse(engine.done_today())
            self.assertEqual(len(engine.state()["weeks"]["2026-W43"]), 1)

    def test_concurrent_run_is_rejected_without_network(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = RunEngine(directory)
            engine._run_lock.acquire()
            try:
                self.assertEqual(engine.run_once(), (None, 0.0))
            finally:
                engine._run_lock.release()

    def test_mark_done_updates_week_count(self):
        engine = RunEngine(tempfile.mkdtemp(prefix="bumo-state-"))
        self.assertEqual(engine.week_count(), 0)
        engine.mark_done("rec-1", 2.4)
        self.assertEqual(engine.week_count(), 1)
        self.assertTrue(engine.done_today())

    def test_iso_week_format(self):
        week = RunEngine.iso_week(dt.date(2026, 10, 23))
        self.assertRegex(week, r"^\d{4}-W\d{2}$")

    def test_normalize_task_from_config(self):
        engine = RunEngine(tempfile.mkdtemp(prefix="bumo-task-"))
        cfg = base_cfg(task={"ra_id": "77", "ra_type": "2", "ra_run_area": "9"})
        task = engine.normalize_task(cfg, None)
        self.assertEqual(task["ra_id"], "77")
        self.assertEqual(task["ra_type"], "2")

    def test_normalize_task_from_response(self):
        engine = RunEngine(tempfile.mkdtemp(prefix="bumo-task2-"))
        cfg = base_cfg(task={"ra_id": ""})
        raw = {"cralist": [{"id": 12, "raType": "1", "raRunArea": "3",
                            "raSingleMileageMin": 2.0, "raSingleMileageMax": 3.0,
                            "raCadenceMin": 150, "raCadenceMax": 190,
                            "raTargetNum": 5}]}
        task = engine.normalize_task(cfg, raw)
        self.assertEqual(task["ra_id"], 12)
        self.assertEqual(task["cadence_min"], 150)
        self.assertEqual(task["target_num"], 5)

    def test_normalize_task_without_source_raises(self):
        engine = RunEngine(tempfile.mkdtemp(prefix="bumo-task3-"))
        cfg = base_cfg(task={"ra_id": ""})
        with self.assertRaises(RuntimeError):
            engine.normalize_task(cfg, {"unexpected": []})


if __name__ == "__main__":
    unittest.main()
