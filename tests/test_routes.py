import copy
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bumo import config, track
from bumo.coordinates import wgs84_to_gcj02
from bumo.engine import RunEngine
from bumo.map_service import MapService
from bumo.routes import distance, load_route, sample_loop, validate_coordinates
from map_fixture import COORDINATES, route_fixture


class CoordinatesTest(unittest.TestCase):
    def test_fixed_upstream_beijing_vector_and_outside_china(self):
        actual = wgs84_to_gcj02(116.404, 39.915)
        self.assertAlmostEqual(actual[0], 116.41024449916938, places=10)
        self.assertAlmostEqual(actual[1], 39.91640428150164, places=10)
        self.assertEqual(wgs84_to_gcj02(-0.12, 51.5), (-0.12, 51.5))

    def test_upload_conversion_once_does_not_mutate_preview(self):
        points, summary = track.generate_route_track(COORDINATES, .1, 400, start_ts=0)
        original = copy.deepcopy(points)
        a = track.build_points_payload("test-user", "100", "fixture", points, summary, "WGS84")
        b = track.build_points_payload("test-user", "100", "fixture", points, summary, "WGS84")
        self.assertEqual(a, b)
        self.assertEqual(points, original)
        self.assertNotEqual(a["cardPointList"][0]["point"], points[0]["point"])


class GeometryTest(unittest.TestCase):
    def test_400_and_500_metre_reference_lengths_remain_geographic(self):
        for width, height in ((120,80),(150,100)):
            corners = [track.offset(31.77,117.2,n,e) for n,e in ((0,0),(0,width),(height,width),(height,0),(0,0))]
            coords = [[lng,lat] for lat,lng in corners]
            _, length = validate_coordinates(coords)
            self.assertAlmostEqual(length,2*(width+height),delta=1)

    def test_rejects_open_degenerate_repeated_crossing_and_invalid_coordinates(self):
        cases = [COORDINATES[:-1], [[0,0],[1,0],[2,0],[0,0]],
                 [[0,0],[1,1],[0,1],[1,0],[0,0]],
                 [[0,0],[1,0],[1,1],[1,0],[0,0]],
                 [[True,0],[1,0],[1,1],[True,0]],
                 [[0,0],[math.nan,0],[1,1],[0,0]],
                 [[200,0],[201,0],[201,1],[200,0]]]
        for coords in cases:
            with self.subTest(coords=coords), self.assertRaises(ValueError):
                validate_coordinates(coords)

    def test_shorter_than_one_lap_multiple_laps_and_exact_finish(self):
        coords, lap = validate_coordinates(COORDINATES)
        for total in (lap*.35, lap, lap*3+7.5):
            samples = sample_loop(coords, total, 14.9)
            self.assertAlmostEqual(samples[-1][2], total)
            self.assertEqual(samples[0][2], 0)
            actual = sum(track.haversine(a[0],a[1],b[0],b[1]) for a,b in zip(samples,samples[1:]))
            self.assertAlmostEqual(actual, total, delta=.02)
            # Every full-turn corner appears, so consecutive points never cut a bend.
            if total > lap:
                for lng, lat in coords[:-1]:
                    self.assertTrue(any(abs(s[0]-lat)<1e-10 and abs(s[1]-lng)<1e-10 for s in samples))

    def test_track_stays_on_drawn_edges_and_exact_time(self):
        points, summary = track.generate_route_track(COORDINATES, 1.234, 400, start_ts=1000)
        self.assertAlmostEqual(summary["mileage"], 1.234, places=6)
        self.assertEqual(summary["times"], 493600)
        for point in points:
            lng, lat = map(float, point["point"].split(","))
            self.assertTrue(min(abs(lng-117.2), abs(lng-117.201), abs(lat-31.77), abs(lat-31.771)) < 1e-8)


class RouteServiceTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.engine = RunEngine(self.directory.name)
        self.cfg = config.default_config()
        self.cfg.update(school_name="合肥工业大学", school_id="100")
        self.engine.save_cfg(self.cfg)
        self.service = MapService(self.engine)

    def test_persistence_school_change_and_explicit_clear(self):
        saved = self.service.save(route_fixture(self.cfg))
        self.assertEqual(load_route(self.directory.name, self.cfg), saved)
        other = dict(self.cfg, school_name="其他学校")
        with self.assertRaises(ValueError):
            load_route(self.directory.name, other)
        self.service.save(None)
        self.assertIsNone(self.service.context()["route"])
        self.assertFalse(os.path.exists(self.engine.state_path))

    def test_preview_no_state_or_network_and_unconfirmed_route_not_saved(self):
        before = Path(self.service.route_path).read_bytes()
        feature = route_fixture(self.cfg)
        feature["properties"]["confirmed"] = False
        with self.assertRaises(ValueError):
            self.service.save(feature)
        with mock.patch("bumo.client._post", side_effect=AssertionError("unexpected upstream call")):
            data = self.service.preview({"route": feature, "distance_km": 2, "pace_sec_per_km": 400})
        self.assertEqual(data["duration_s"], 800)
        self.assertGreater(data["full_laps"], 1)
        self.assertFalse(os.path.exists(self.engine.state_path))
        self.assertEqual(Path(self.service.route_path).read_bytes(), before)

    def test_context_excludes_credentials_and_does_not_use_legacy_center(self):
        self.engine.save_cfg(dict(self.cfg, user="private-user", password="private-password"))
        data = json.dumps(self.service.context())
        self.assertNotIn("private-user", data)
        self.assertNotIn("private-password", data)
        self.assertNotIn("30.2741", data)
        self.assertIsNotNone(self.service.context()["route"])

    def test_search_user_agent_cache_limit_and_failure(self):
        raw = [{"lon":"117.2", "lat":"31.77", "display_name":"测试校区",
                "boundingbox":["31.76","31.78","117.19","117.21"]}]
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(raw).encode()
        with mock.patch("bumo.map_service.urllib.request.urlopen", return_value=response) as fetch, \
             mock.patch("bumo.map_service.time.sleep") as sleep, mock.patch("bumo.map_service._LAST_SEARCH", 0):
            first = self.service.search("合肥工业大学")
            cached = MapService(self.engine).search("合肥工业大学")
            self.service.search("合肥工业大学 操场")
        self.assertFalse(first["cached"])
        self.assertTrue(cached["cached"])
        self.assertEqual(fetch.call_count, 2)
        self.assertTrue(sleep.called)
        self.assertIn("bumo-map/", fetch.call_args.args[0].get_header("User-agent"))
        with mock.patch("bumo.map_service.urllib.request.urlopen", side_effect=OSError("offline")), \
             mock.patch("bumo.map_service.time.sleep"):
            with self.assertRaisesRegex(ValueError, "搜索暂不可用"):
                self.service.search("另一个校区")
        self.assertIsNotNone(self.service.context()["route"])
