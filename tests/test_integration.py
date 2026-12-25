import json
import os
import tempfile
import unittest
from unittest import mock

from bumo import config
from bumo.client import ApiError
from bumo.engine import RunEngine, RUN_PROBE_PATHS
from mock_api import MockCampus
from bumo.map_service import MapService
from bumo.coordinates import wgs84_to_gcj02
from map_fixture import route_fixture, COORDINATES


class FakeClock:
    def __init__(self):
        self.elapsed = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.elapsed

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.elapsed += seconds


def configured_engine(directory, url):
    engine = RunEngine(directory)
    cfg = config.default_config()
    cfg.update({"base_url": url, "user": "test-user", "password": "test-password",
                "school_name": "合肥工业大学", "min_km": 0.6, "max_km": 0.6,
                "pace_min": 400, "pace_max": 400, "chunk": 30})
    engine.save_cfg(cfg)
    MapService(engine).save(route_fixture(cfg))
    return engine


class PipelineTest(unittest.TestCase):
    def test_missing_route_stops_before_login_or_start(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = configured_engine(directory, "https://test.invalid/api/")
            MapService(engine).save(None)
            with mock.patch.object(engine, "make_client") as login:
                with self.assertRaisesRegex(ValueError, "地图"):
                    engine.run_once()
                login.assert_not_called()

    def test_start_denial_or_missing_server_time_stops_before_upload(self):
        for response in ({"id": "fixture-record", "canSport": "N", "warnContent": "fixture denial"},
                         {"id": "fixture-record", "canSport": "Y"}):
            with self.subTest(response=response), tempfile.TemporaryDirectory() as directory:
                engine = configured_engine(directory, "https://test.invalid/api/")
                cfg = engine.cfg()
                cfg["task"] = {"ra_id": "77", "ra_type": "1", "ra_run_area": "3"}
                engine.save_cfg(cfg)
                client = mock.Mock()
                client.start_run.return_value = response
                with mock.patch.object(engine, "make_client", return_value=client):
                    with self.assertRaises((ApiError, RuntimeError)):
                        engine.run_once()
                client.send_points.assert_not_called()
                client.finish_run.assert_not_called()
                self.assertEqual(engine.week_count(), 0)

    def test_unquoted_encrypted_response_and_gzip_detail(self):
        with tempfile.TemporaryDirectory() as directory, MockCampus(quoted_response=False) as api:
            engine = configured_engine(directory, api.url)
            client = engine.make_client(engine.cfg())
            self.assertEqual(client.call("run/crsReocordInfo", {}), {"id": "fixture-record"})
            self.assertEqual(api.errors, [])

    def test_complete_pipeline_and_real_time_segment_totals(self):
        clock = FakeClock()
        with tempfile.TemporaryDirectory() as directory, MockCampus(clock.monotonic) as api:
            engine = configured_engine(directory, api.url)
            with mock.patch("bumo.engine.time.monotonic", clock.monotonic), \
                 mock.patch("bumo.engine.time.sleep", clock.sleep):
                record, km = engine.run_once()
            self.assertEqual(api.errors, [])
            self.assertEqual(record, "fixture-record")
            self.assertEqual(km, 0.6)
            self.assertEqual(engine.week_count(), 1)
            uploads = [c for c in api.calls if c["path"] == "run/splitPointCheating"]
            self.assertGreater(len(uploads), 1)
            for request in uploads:
                self.assertGreaterEqual(request["time"], request["payload"]["cardPointList"][-1]["runTime"])
            self.assertGreater(uploads[0]["time"], 60)   # 原来的 60 秒上限不能提前传第一批
            for a, b in zip(api.points, api.points[1:]):
                self.assertEqual(a["cardPointList"][-1], b["cardPointList"][0])
            self.assertAlmostEqual(sum(p["mileage"] for p in api.points), km * 1000, places=3)
            last = api.points[-1]["cardPointList"][-1]
            self.assertEqual(sum(p["times"] for p in api.points), last["runTime"])
            self.assertEqual(sum(p["StepNumber"] for p in api.points), last["runStep"])
            self.assertEqual(int(api.finish["duration"]), last["runTime"])
            first = api.points[0]["cardPointList"][0]
            expected = wgs84_to_gcj02(*COORDINATES[0])
            actual = list(map(float, first["point"].split(",")))
            self.assertAlmostEqual(actual[0], expected[0], places=7)
            self.assertAlmostEqual(actual[1], expected[1], places=7)
            self.assertEqual(api.finish["appEdition"], "3.6.7")
            calls_before = len(api.calls)
            with mock.patch("bumo.engine.time.monotonic", clock.monotonic), \
                 mock.patch("bumo.engine.time.sleep", clock.sleep):
                self.assertEqual(engine.run_once(), ("fixture-record", 0.6))
            self.assertGreater(len(api.calls), calls_before)
            self.assertEqual(engine.week_count(), 1)  # 两次运行，同一天只计一天
            self.assertEqual(len(engine.week_records()), 2)

    def test_upload_or_finish_failure_never_increments_count(self):
        for failed in ("run/splitPointCheating", "run/finish"):
            with self.subTest(path=failed), tempfile.TemporaryDirectory() as directory, MockCampus(fail_path=failed) as api:
                engine = configured_engine(directory, api.url)
                cfg = engine.cfg()
                cfg["realtime"] = False
                engine.save_cfg(cfg)
                with self.assertRaises(ApiError):
                    engine.run_once()
                self.assertEqual(engine.week_count(), 0)
                self.assertFalse(os.path.exists(engine.state_path))
                self.assertEqual(sum(c["path"] == failed for c in api.calls), 1)
                if failed == "run/splitPointCheating":
                    self.assertFalse(any(c["path"] == "run/finish" for c in api.calls))

    def test_probe_only_uses_read_only_allowlist_and_redacts_login(self):
        with tempfile.TemporaryDirectory() as directory, MockCampus() as api:
            engine = configured_engine(directory, api.url)
            engine.probe()
            self.assertEqual(api.errors, [])
            self.assertEqual([c["path"] for c in api.calls],
                             ["app/lisshtcool", "login/appLoginHGD", *RUN_PROBE_PATHS])
            self.assertFalse(os.path.exists(engine.state_path))
            for name in ("daka.log", "login.json", "schools.json"):
                with open(os.path.join(directory, name), encoding="utf-8") as fh:
                    text = fh.read()
                self.assertNotIn("test-password", text)
                self.assertNotIn("fixture-token", text)

    def test_failed_school_catalog_is_not_saved_as_success(self):
        with tempfile.TemporaryDirectory() as directory, MockCampus(fail_path="app/lisshtcool") as api:
            engine = configured_engine(directory, api.url)
            engine.probe()
            self.assertFalse(os.path.exists(os.path.join(directory, "schools.json")))
            self.assertEqual(len(api.calls), 1)

    def test_invalid_mileage_stops_before_start(self):
        with tempfile.TemporaryDirectory() as directory, MockCampus() as api:
            engine = configured_engine(directory, api.url)
            cfg = engine.cfg()
            cfg["min_km"] = 2.0
            engine.save_cfg(cfg)
            with self.assertRaises(RuntimeError):
                engine.run_once()
            self.assertFalse(any(c["path"] == "run/start" for c in api.calls))
