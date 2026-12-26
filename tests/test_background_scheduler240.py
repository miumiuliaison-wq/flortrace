import datetime as dt
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from bumo import config as config_mod
from bumo import scheduler, server
from bumo.engine import RunEngine
from mock_api import MockCampus
from test_integration import configured_engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import prepare_android_shell  # noqa: E402


class ScheduleConfig240Test(unittest.TestCase):
    def test_defaults_and_legacy_weekend_migration(self):
        cfg = config_mod.default_config()
        self.assertFalse(cfg["auto_enabled"])
        self.assertTrue(cfg["keep_alive"])
        self.assertEqual(cfg["schedule_days"], [0, 1, 2, 3, 4, 5, 6])

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            config_mod.save(path, {"allow_weekend": False})
            loaded = config_mod.load(path)
            self.assertEqual(loaded["schedule_days"], [0, 1, 2, 3, 4])

    def test_validation_rejects_bad_window_days_and_quota(self):
        cfg = config_mod.default_config()
        for bad in ("22:00-06:00", "25:00-26:00", "invalid"):
            with self.assertRaises(ValueError):
                config_mod.apply_form(cfg, {"time_window": bad})
        for bad_days in ([], [7], [-1], ""):
            with self.assertRaises(ValueError):
                config_mod.apply_form(cfg, {"schedule_days": bad_days})
        for bad_quota in (0, 8, -2):
            with self.assertRaises(ValueError):
                config_mod.apply_form(cfg, {"per_week": bad_quota})

        merged = config_mod.apply_form(cfg, {
            "auto_enabled": "true",
            "keep_alive": "false",
            "time_window": ["18:00", "20:30"],
            "schedule_days": [0, 2, 4],
            "per_week": "3",
        })
        self.assertTrue(merged["auto_enabled"])
        self.assertFalse(merged["keep_alive"])
        self.assertEqual(merged["time_window"], ["18:00", "20:30"])
        self.assertEqual(merged["schedule_days"], [0, 2, 4])
        self.assertFalse(merged["allow_weekend"])
        self.assertEqual(merged["per_week"], 3)


class RandomWindowSchedulerTest(unittest.TestCase):
    def _ready_engine(self, directory, **overrides):
        engine = RunEngine(directory)
        cfg = engine.cfg()
        cfg.update(
            user="test-user",
            password="pw",
            time_window=["18:00", "20:00"],
            schedule_days=[0, 1, 2, 3, 4, 5, 6],
            per_week=5,
        )
        cfg.update(overrides)
        engine.save_cfg(cfg)
        return engine

    def test_daily_random_plan_persists_inside_window_and_rerolls_on_change(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = self._ready_engine(directory)
            sched = scheduler.WeeklyScheduler(engine)
            now = dt.datetime(2026, 12, 25, 10, 0, 0)
            first = sched.ensure_daily_plan(engine.cfg(), now=now, persist=True)
            self.assertGreaterEqual(first["trigger_time"], "18:00:00")
            self.assertLessEqual(first["trigger_time"], "20:00:00")

            # Same day + same window must reuse exact same persisted trigger time
            second = sched.ensure_daily_plan(engine.cfg(), now=dt.datetime(2026, 12, 25, 11, 0, 0), persist=True)
            self.assertEqual(first["trigger_time"], second["trigger_time"])

            # Window change produces a fresh plan inside the new window
            cfg = engine.cfg()
            cfg["time_window"] = ["07:00", "08:00"]
            engine.save_cfg(cfg)
            changed = sched.ensure_daily_plan(engine.cfg(), now=dt.datetime(2026, 12, 25, 6, 0, 0), persist=True)
            self.assertGreaterEqual(changed["trigger_time"], "07:00:00")
            self.assertLessEqual(changed["trigger_time"], "08:00:00")

    def test_waiting_then_triggering_then_window_passed_and_day_skip(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = self._ready_engine(directory, schedule_days=[0, 2, 4])  # Mon/Wed/Fri
            sched = scheduler.WeeklyScheduler(engine)
            # 2026-12-25 is Friday (weekday=4)
            morning = dt.datetime(2026, 12, 25, 10, 0, 0)
            plan = sched.ensure_daily_plan(engine.cfg(), now=morning, persist=True)
            hh, mm, ss = map(int, plan["trigger_time"].split(":"))
            before = dt.datetime(2026, 12, 25, hh, mm, ss) - dt.timedelta(seconds=30)
            at_time = dt.datetime(2026, 12, 25, hh, mm, ss)
            after_window = dt.datetime(2026, 12, 25, 20, 30, 0)
            saturday = dt.datetime(2026, 12, 26, 19, 0, 0)

            res_wait = sched.evaluate_scheduled(engine.cfg(), now=before, route_ready=True, persist_plan=True)
            self.assertEqual(res_wait["status"], scheduler.WAITING_RANDOM)
            self.assertFalse(res_wait["should_run"])
            self.assertEqual(res_wait["seconds_until_trigger"], 30)

            res_run = sched.evaluate_scheduled(engine.cfg(), now=at_time, route_ready=True, persist_plan=True)
            self.assertEqual(res_run["status"], scheduler.RAN)
            self.assertTrue(res_run["should_run"])

            res_passed = sched.evaluate_scheduled(engine.cfg(), now=after_window, route_ready=True, persist_plan=False)
            self.assertEqual(res_passed["status"], scheduler.WINDOW_PASSED)
            self.assertIn("周一", res_passed["next_run_label"])

            res_skip = sched.evaluate_scheduled(engine.cfg(), now=saturday, route_ready=True, persist_plan=False)
            self.assertEqual(res_skip["status"], scheduler.DAY_SKIP)
            self.assertFalse(res_skip["should_run"])

    def test_auth_expired_and_paused_error_stop_auto_runs_without_writing_state(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = self._ready_engine(directory)
            sched = scheduler.WeeklyScheduler(engine)
            res_exp = sched.evaluate_scheduled(engine.cfg(), auth_state="expired", persist_plan=False)
            self.assertEqual(res_exp["status"], scheduler.AUTH_EXPIRED)
            self.assertFalse(res_exp["should_run"])

            res_paused = sched.evaluate_scheduled(engine.cfg(), paused_error="网络超时", persist_plan=False)
            self.assertEqual(res_paused["status"], scheduler.AUTO_PAUSED)
            self.assertFalse(res_paused["should_run"])
            self.assertFalse(Path(directory, "state.json").exists())


class BackgroundRuntimeAndApi240Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bumo-240-")
        self.rt = server.Runtime(self.temp.name)
        handler = type("Api240Handler", (server.Handler,), {"runtime": self.rt})
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % self.httpd.server_port

    def tearDown(self):
        self.rt.close()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as response:
            return json.load(response)

    def post(self, path, body):
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    def test_schedule_api_keepalive_and_auth_guard(self):
        status = self.get("/api/status")
        self.assertEqual(status["version"], "2.5.0")
        self.assertTrue(status["keep_alive"])
        self.assertFalse(status["auto"])
        self.assertIn("progress", status)
        self.assertIn("schedule", status)

        ka_idle = self.get("/api/keepalive")
        self.assertTrue(ka_idle["keep_service"])
        self.assertFalse(ka_idle["need_wakelock"])

        # Turn off keep_alive while auto is off -> foreground service may stop
        self.post("/api/schedule", {"keep_alive": False, "auto_enabled": False})
        ka_off = self.get("/api/keepalive")
        self.assertFalse(ka_off["keep_service"])

        # Configure window & enable auto
        res = self.post("/api/schedule", {
            "auto_enabled": True,
            "keep_alive": True,
            "time_window": ["18:00", "21:00"],
            "schedule_days": [0, 1, 2, 3, 4],
            "per_week": 4,
            "reroll": True,
        })
        self.assertTrue(res["ok"])
        self.assertTrue(res["auto"])
        self.assertEqual(res["schedule"]["window"], ["18:00", "21:00"])
        self.assertEqual(res["schedule"]["per_week"], 4)

        ka_auto = self.post("/api/heartbeat", {"wake": True})
        self.assertTrue(ka_auto["keep_service"])
        self.assertTrue(ka_auto["auto"])
        self.assertFalse(ka_auto["need_wakelock"])
        self.assertGreater(ka_auto["next_wake_s"], 0)

        # Auth expired blocks enabling auto with 401
        self.rt.stop_auto()
        self.rt.engine.auth_state = "expired"
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.post("/api/toggle", {"on": True})
        self.assertEqual(err.exception.code, 401)

    def test_auto_trigger_executes_once_and_updates_progress(self):
        with tempfile.TemporaryDirectory() as directory, MockCampus() as api:
            engine = configured_engine(directory, api.url)
            cfg = engine.cfg()
            cfg.update(realtime=False, time_window=["00:00", "23:59"], auto_enabled=False)
            engine.save_cfg(cfg)
            rt = server.Runtime(directory, engine=engine)
            try:
                with mock.patch.object(rt, "_ensure_worker_started"):
                    rt.start_auto(interval_s=60)
                # Force today's random plan to 00:00:01 so it triggers immediately
                state = engine.state()
                state["schedule_plan"] = {
                    "date": dt.date.today().isoformat(),
                    "window": "00:00-23:59",
                    "trigger_time": "00:00:01",
                    "triggered": False,
                    "expired": False,
                }
                engine.save_state(state)
                rt.run_scheduler_step(now=dt.datetime.combine(dt.date.today(), dt.time(12, 0, 0)))
                # Wait for background run thread to finish
                deadline = time.time() + 5
                while engine.running and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(engine._run_lock.acquire(timeout=3))
                engine._run_lock.release()
                self.assertEqual(engine.week_count(), 1)
                last = engine.last_run()
                self.assertIsNotNone(last)
                self.assertEqual(last["source"], "auto")
                self.assertTrue(last["ok"])
            finally:
                rt.close()

    def test_auto_error_pauses_and_alerts_without_retrying(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = RunEngine(directory)
            cfg = engine.cfg()
            cfg.update(user="u", password="p", time_window=["00:00", "23:59"])
            engine.save_cfg(cfg)
            rt = server.Runtime(directory, engine=engine)
            try:
                with mock.patch.object(rt, "_ensure_worker_started"):
                    rt.start_auto(interval_s=60)
                state = engine.state()
                state["schedule_plan"] = {
                    "date": dt.date.today().isoformat(),
                    "window": "00:00-23:59",
                    "trigger_time": "00:00:01",
                    "triggered": False,
                    "expired": False,
                }
                engine.save_state(state)
                with mock.patch.object(engine, "_run_once", side_effect=RuntimeError("mock net error")) as run:
                    rt.run_scheduler_step(now=dt.datetime.combine(dt.date.today(), dt.time(12, 0, 0)))
                    self.assertTrue(engine._run_lock.acquire(timeout=3))
                    engine._run_lock.release()
                    time.sleep(0.05)
                    # Second evaluation must NOT retry
                    info = rt.run_scheduler_step(now=dt.datetime.combine(dt.date.today(), dt.time(12, 1, 0)))
                    self.assertEqual(info["status"], scheduler.AUTO_PAUSED)
                    run.assert_called_once()
                ka = rt.keepalive_payload()
                self.assertTrue(ka["alert"])
                self.assertIn("mock net error", ka["alert_text"])
            finally:
                rt.close()


class AndroidShellPatch240Test(unittest.TestCase):
    def test_buildozer_permissions_and_java_templates(self):
        spec = (ROOT / "android" / "buildozer.spec").read_text(encoding="utf-8")
        for perm in (
            "FOREGROUND_SERVICE",
            "FOREGROUND_SERVICE_DATA_SYNC",
            "WAKE_LOCK",
            "POST_NOTIFICATIONS",
            "REQUEST_IGNORE_BATTERY_OPTIMIZATIONS",
            "ACCESS_COARSE_LOCATION",
            "ACCESS_FINE_LOCATION",
        ):
            self.assertIn(perm, spec)
        self.assertIn("version = 2.5.0", spec)

        service_java = prepare_android_shell.KEEPALIVE_SERVICE_JAVA
        self.assertIn("startForeground(", service_java)
        self.assertIn("PARTIAL_WAKE_LOCK", service_java)
        self.assertIn("/api/keepalive", service_java)
        self.assertIn("setAndAllowWhileIdle", service_java)

        receiver_java = prepare_android_shell.WAKE_RECEIVER_JAVA
        self.assertIn("FlortraceKeepAliveService.wake", receiver_java)

        fake_manifest = """        <activity android:name="org.kivy.android.PythonActivity"
                  {% if args.activity_launch_mode %}
                  android:launchMode="{{ args.activity_launch_mode }}"
                  {% endif %}
        </activity>
        {% if service %}"""
        patched_manifest = prepare_android_shell.patch_manifest(fake_manifest)
        self.assertIn('android:launchMode="singleTask"', patched_manifest)
        self.assertIn("org.kivy.android.FlortraceKeepAliveService", patched_manifest)
        self.assertIn("org.kivy.android.FlortraceWakeReceiver", patched_manifest)

        patched_build = prepare_android_shell.patch_build_py("        shprint(host_python, '-m', 'venv', 'venv')\n")
        self.assertIn("'--clear', 'venv'", patched_build)


class MapSearchAndLibrary250Test(unittest.TestCase):
    def test_coordinate_search_both_orders_offline(self):
        with tempfile.TemporaryDirectory() as directory:
            rt = server.Runtime(directory)
            try:
                res1 = rt.maps.search("31.774, 117.201")
                self.assertEqual(res1["source"], "coordinate")
                self.assertAlmostEqual(res1["results"][0]["lat"], 31.774, places=4)
                self.assertAlmostEqual(res1["results"][0]["lng"], 117.201, places=4)

                # China lng,lat order auto-normalized
                res2 = rt.maps.search("117.201, 31.774")
                self.assertAlmostEqual(res2["results"][0]["lat"], 31.774, places=4)
                self.assertAlmostEqual(res2["results"][0]["lng"], 117.201, places=4)
            finally:
                rt.close()

    def test_nominatim_primary_and_arcgis_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            rt = server.Runtime(directory)
            try:
                fake_nom = [{"name": "某大学操场", "lng": 118.0, "lat": 32.0,
                             "bbox": [31.99, 32.01, 117.99, 118.01], "source": "nominatim"}]
                with mock.patch.object(rt.maps, "_search_nominatim", return_value=fake_nom) as nom, \
                     mock.patch.object(rt.maps, "_search_arcgis", side_effect=AssertionError("should not fallback")):
                    out = rt.maps.search("某大学操场")
                    self.assertEqual(out["results"][0]["source"], "nominatim")
                    nom.assert_called_once()

                # Fallback to ArcGIS when Nominatim fails or times out (common in CN)
                fake_arcgis = [{"name": "合肥工业大学翡翠湖校区", "lng": 117.1978, "lat": 31.7720,
                                "bbox": [31.77, 31.78, 117.19, 117.20], "source": "arcgis"}]
                with mock.patch.object(rt.maps, "_search_nominatim", side_effect=OSError("timeout")), \
                     mock.patch.object(rt.maps, "_search_arcgis", return_value=fake_arcgis) as ag:
                    out2 = rt.maps.search("合肥工业大学翡翠湖校区")
                    self.assertEqual(out2["results"][0]["source"], "arcgis")
                    ag.assert_called_once()
            finally:
                rt.close()

    def test_library_rename_and_delete(self):
        from map_fixture import route_fixture
        with tempfile.TemporaryDirectory() as directory:
            rt = server.Runtime(directory)
            try:
                saved = rt.maps.store(route_fixture(rt.engine.cfg()), "操场测试路线")
                renamed = rt.maps.rename(saved["id"], "操场外圈新版")
                self.assertEqual(renamed["name"], "操场外圈新版")
                self.assertTrue(any(item["name"] == "操场外圈新版" for item in rt.maps.library()["routes"]))
                deleted = rt.maps.remove(saved["id"])
                self.assertEqual(deleted["deleted"], saved["id"])
                self.assertFalse(any(item["id"] == saved["id"] for item in rt.maps.library()["routes"]))
            finally:
                rt.close()


if __name__ == "__main__":
    unittest.main()
