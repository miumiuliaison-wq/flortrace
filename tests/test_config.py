import unittest
import os
import tempfile

from bumo import config


class ConfigTest(unittest.TestCase):
    def test_legacy_osm_migrates_to_imagery_but_custom_tile_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            config.save(path, {"map_tile_url":config.OSM_TILE_URL,"password":"fixture-secret"})
            migrated = config.load(path)
            self.assertEqual(migrated["map_tile_url"], config.IMAGERY_TILE_URL)
            self.assertEqual(migrated["map_road_tile_url"], config.OSM_TILE_URL)
            self.assertEqual(migrated["password"], "fixture-secret")
            config.save(path, {"map_tile_url":"https://custom.invalid/{z}/{x}/{y}.png"})
            self.assertEqual(config.load(path)["map_tile_url"], "https://custom.invalid/{z}/{x}/{y}.png")

    def test_daily_running_defaults(self):
        cfg = config.default_config()
        self.assertTrue(cfg["allow_weekend"])
        self.assertEqual(cfg["per_week"], 7)

    def test_legacy_defaults_migrate_without_losing_other_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            config.save(path, {"base_url": "http://sports.aiyyd.com:9001/api/", "app_version": "3.6.2",
                               "allow_weekend": False, "per_week": 5, "device_id": "keep-device"})
            cfg = config.load(path)
            self.assertEqual(cfg["base_url"], "https://sports.aiyyd.com:9011/api/")
            self.assertEqual(cfg["app_version"], "3.6.7")
            self.assertEqual(cfg["per_week"], 7)
            self.assertTrue(cfg["allow_weekend"])
            self.assertEqual(cfg["device_id"], "keep-device")

    def test_custom_endpoint_version_and_quota_survive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            config.save(path, {"base_url": "https://test.invalid/api/", "app_version": "custom", "per_week": 4})
            cfg = config.load(path)
            self.assertEqual(cfg["base_url"], "https://test.invalid/api/")
            self.assertEqual(cfg["app_version"], "custom")
            self.assertEqual(cfg["per_week"], 4)

    def test_defaults_are_independent(self):
        first = config.default_config()
        first["center"]["lat"] = 1.0
        self.assertNotEqual(first["center"]["lat"], config.default_config()["center"]["lat"])

    def test_apply_form_writes_nested_and_typed_values(self):
        cfg = config.default_config()
        merged = config.apply_form(cfg, {
            "user": "test-user",
            "password": "pw",
            "lat": "31.85",
            "lng": "117.26",
            "min_km": "2.5",
            "per_week": "4",
            "time_window": "07:00-21:30",
            "ra_id": "8848",
        })
        self.assertEqual(merged["user"], "test-user")
        self.assertAlmostEqual(merged["center"]["lat"], 31.85)
        self.assertAlmostEqual(merged["center"]["lng"], 117.26)
        self.assertAlmostEqual(merged["min_km"], 2.5)
        self.assertEqual(merged["per_week"], 4)
        self.assertEqual(merged["time_window"], ["07:00", "21:30"])
        self.assertEqual(merged["task"]["ra_id"], "8848")

    def test_flatten_roundtrip(self):
        cfg = config.default_config()
        flat = config.flatten(cfg)
        self.assertNotIn("time_window", flat)  # Legacy values load but are no longer editable scheduling fields.
        self.assertNotIn("per_week", flat)
        self.assertEqual(float(flat["lat"]), cfg["center"]["lat"])
        for key, _label in config.FORM_FIELDS:
            self.assertIn(key, flat)


if __name__ == "__main__":
    unittest.main()
