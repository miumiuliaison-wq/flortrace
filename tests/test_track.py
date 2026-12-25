import unittest

from bumo import track


class TrackTest(unittest.TestCase):
    def test_apk_wire_units_and_field_case_with_fixed_vector(self):
        points = [
            {"point": "117.1,31.8", "runTime": 63999, "runMileage": 0.1, "runStep": 160, "isMock": False},
            {"point": "117.2,31.8", "runTime": 123001, "runMileage": 0.25, "runStep": 320, "isMock": True},
        ]
        payload = track.build_points_payload("test-user", "100", "rec-1", points, track.segment_summary(points))
        self.assertEqual(payload["mileage"], 150)
        self.assertEqual(payload["times"], 60)
        self.assertEqual(payload["StepNumber"], 160)
        self.assertNotIn("stepNumber", payload)
        self.assertAlmostEqual(payload["speeds"], 6.6666666667)
        self.assertEqual(payload["runSteps"], 160)
        self.assertEqual(payload["strides"], 0.9375)
        self.assertEqual([p["runTime"] for p in payload["cardPointList"]], [63, 123])
        self.assertEqual([p["runMileage"] for p in payload["cardPointList"]], [100, 250])
        self.assertEqual([p["isRunMock"] for p in payload["cardPointList"]], ["0", "1"])
        self.assertNotIn("isMock", payload["cardPointList"][0])
        self.assertEqual(points[0]["runTime"], 63999)
        self.assertFalse(points[0]["isMock"])

    def test_origin_and_final_sample_cover_exact_target(self):
        points, summary = track.generate_track(31.85, 117.26, 2.003, 400, start_ts=1000)
        self.assertEqual(points[0]["runTime"], 0)
        self.assertEqual(points[0]["runMileage"], 0)
        self.assertEqual(points[0]["runStep"], 0)
        self.assertEqual(points[-1]["runMileage"], 2.003)
        self.assertEqual(summary["mileage"], 2.003)

    def setUp(self):
        self.points, self.summary = track.generate_track(
            31.8555, 117.2612, target_km=2.0, pace_sec_per_km=400,
            radius_m=90, cadence_spm=168, interval_s=6.0, start_ts=1792736000)

    def test_point_count_matches_distance(self):
        # 2km / (2.5m/s * 6s) ≈ 133 个点
        self.assertGreater(len(self.points), 100)
        self.assertLess(len(self.points), 200)

    def test_monotonic_mileage_time_steps(self):
        for prev, cur in zip(self.points, self.points[1:]):
            self.assertGreater(cur["runMileage"], prev["runMileage"])
            self.assertGreater(cur["runTime"], prev["runTime"])
            self.assertGreaterEqual(cur["runStep"], prev["runStep"])

    def test_point_fields(self):
        point = self.points[-1]
        for key in ("point", "speed", "runStatus", "runTime", "isFence",
                    "runStep", "runMileage", "isMock", "ts"):
            self.assertIn(key, point)
        lng, lat = point["point"].split(",")
        self.assertAlmostEqual(float(lat), 31.8555, delta=0.01)
        self.assertAlmostEqual(float(lng), 117.2612, delta=0.01)
        self.assertEqual(point["runStatus"], "1")
        self.assertFalse(point["isMock"])

    def test_summary_consistency(self):
        summary = self.summary
        self.assertAlmostEqual(summary["mileage"], 2.0, delta=0.05)
        self.assertGreater(summary["times"], 0)
        self.assertGreater(summary["stepNumber"], 0)
        self.assertAlmostEqual(summary["speeds"],
                               summary["times"] / 1000.0 / summary["mileage"], places=3)
        self.assertAlmostEqual(summary["strides"],
                               summary["mileage"] / summary["stepNumber"], places=5)

    def test_segment_summary_matches_last_minus_first(self):
        part = self.points[10:40]
        segment = track.segment_summary(part)
        self.assertAlmostEqual(segment["mileage"],
                               part[-1]["runMileage"] - part[0]["runMileage"], places=4)
        self.assertEqual(segment["times"], part[-1]["runTime"] - part[0]["runTime"])
        self.assertEqual(segment["stepNumber"], part[-1]["runStep"] - part[0]["runStep"])

    def test_payload_shape(self):
        payload = track.build_points_payload("test-user", "1001", "rec-1",
                                             self.points[:30], track.segment_summary(self.points[:30]))
        self.assertEqual(payload["crsRunRecordId"], "rec-1")
        self.assertEqual(payload["simulateNum"], 0)
        self.assertEqual(len(payload["cardPointList"]), 30)


class DistanceTest(unittest.TestCase):
    def test_haversine_one_degree_latitude(self):
        meters = track.haversine(0.0, 0.0, 1.0, 0.0)
        self.assertAlmostEqual(meters, 111195, delta=200)


if __name__ == "__main__":
    unittest.main()
