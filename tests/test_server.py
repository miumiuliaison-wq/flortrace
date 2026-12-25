import json
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock

from bumo import server
from bumo.client import ApiError
from map_fixture import route_fixture


class ManualModeTest(unittest.TestCase):
    def test_legacy_auto_is_disabled_without_starting_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = server.RunEngine(directory)
            engine.save_state({"auto_enabled": True, "weeks": {"old": []}})
            runtime = server.Runtime(directory)
            with self.assertRaisesRegex(ValueError, "手动模式"):
                runtime.start_auto()
            self.assertIsNone(runtime._worker)
            self.assertFalse(runtime.auto)
            self.assertFalse(runtime.engine.state()["auto_enabled"])
            self.assertEqual(runtime.engine.week_count(), 0)
            self.assertEqual(runtime.engine.state()["weeks"], {"old": []})


class ServerSmokeTest(unittest.TestCase):
    """每个用例都用独立数据目录，避免用例之间互相影响。"""

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="bumo-server-")
        server.Handler.runtime = server.Runtime(self.base)
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        time.sleep(0.15)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def get(self, path):
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (self.port, path), timeout=5) as r:
            return r.status, r.read().decode("utf-8")

    def post(self, path, payload):
        request = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path),
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(request, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def put(self, path, payload):
        request = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path),
            data=json.dumps(payload).encode(), headers={"Content-Type":"application/json"}, method="PUT")
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read())

    def test_named_save_and_direct_use_without_login(self):
        maps = server.Handler.runtime.maps
        original = maps.library()['routes'][0]
        route = route_fixture(maps.engine.cfg())
        self.put('/api/map/route', {'route':route, 'name':'应用内新路线'})
        _, raw = self.get('/api/map/library')
        items = json.loads(raw)['routes']
        self.assertTrue(any(item['name']=='应用内新路线' and item['active'] for item in items))
        with mock.patch.object(maps.engine, 'make_client', side_effect=AssertionError('must not log in')):
            _, result = self.post('/api/map/library/use', {'id':original['id']})
        self.assertEqual(result['route']['geometry'],original['route']['geometry'])
        self.assertEqual(maps.context()['route']['geometry'],original['route']['geometry'])

    def test_map_route_preview_clear_and_no_state_changes(self):
        engine = server.Handler.runtime.engine
        cfg = engine.cfg()
        cfg.update(school_id="100", school_name="合肥工业大学", password="private-password")
        engine.save_cfg(cfg)
        _, raw = self.get("/api/map/context")
        self.assertNotIn("private-password", raw)
        self.assertIsNotNone(json.loads(raw)["route"])
        route = route_fixture(cfg)
        self.assertTrue(self.put("/api/map/route", {"route":route})["ok"])
        _, preview = self.post("/api/map/preview", {"route":route,"distance_km":2,"pace_sec_per_km":400})
        self.assertEqual(preview["duration_s"], 800)
        self.assertFalse(engine.state().get("weeks"))
        self.put("/api/map/route", {"route":None})
        _, raw = self.get("/api/map/route")
        self.assertIsNone(json.loads(raw)["route"])

    def test_map_nested_assets_and_traversal(self):
        _, js = self.get("/static/vendor/leaflet/leaflet.js")
        self.assertIn("1.9.4", js)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.get("/static/%2e%2e/%2e%2e/config.py")
        self.assertEqual(error.exception.code, 404)

    def test_map_only_server_shares_engine_without_scheduler_or_run_apis(self):
        engine = server.Handler.runtime.engine
        httpd = server.start_map_server(engine)
        try:
            self.assertIs(httpd.RequestHandlerClass.runtime.engine, engine)
            self.assertFalse(httpd.RequestHandlerClass.runtime.auto)
            self.assertIsNone(httpd.RequestHandlerClass.runtime._worker)
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen("http://127.0.0.1:%d/api/config" % httpd.server_address[1], timeout=5)
            self.assertEqual(error.exception.code, 404)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_standalone_map_panel_receives_shared_engine_logs(self):
        engine = server.Handler.runtime.engine
        httpd = server.start_map_server(engine, map_only=False)
        try:
            engine.log("fixture map log")
            self.assertIn("fixture map log", httpd.RequestHandlerClass.runtime.logs[-1])
            self.assertFalse(httpd.RequestHandlerClass.runtime.auto)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_index_and_static(self):
        status, html = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("flortrace", html)
        self.assertIn("/static/app.js", html)
        self.assertIn("homeView", html)
        _, route = self.get("/map")
        self.assertIn("/static/map.js", route)
        self.assertIn("/static/vendor/leaflet/leaflet.js", route)
        _, panel = self.get("/panel")
        self.assertIn("/static/app.js", panel)

        status, css = self.get("/static/style.css")
        self.assertEqual(status, 200)
        self.assertIn(".floral-hero", css)

        status, js = self.get("/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("/api/status", js)

    def test_home_aliases_and_map_only_root(self):
        for path in ("/", "/panel", "/index.html"):
            _, html = self.get(path)
            self.assertIn('id="homeView"', html)
        httpd = server.start_map_server(server.Handler.runtime.engine)
        try:
            base = "http://127.0.0.1:%d" % httpd.server_address[1]
            with urllib.request.urlopen(base + "/", timeout=5) as response:
                self.assertIn('id="routeMap"', response.read().decode())
            for path in ("/panel", "/index.html", "/api/status", "/api/log", "/api/config"):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(base + path, timeout=5)
                self.assertEqual(error.exception.code, 404)
            self.assertIsNone(httpd.RequestHandlerClass.runtime._worker)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_brand_resources_have_browser_content_types(self):
        for filename, mime, signature in (
            ("lily-icon.png", "image/png", b"\x89PNG"),
            ("lily-original.jpg", "image/jpeg", b"\xff\xd8"),
            ("lily.ico", "image/vnd.microsoft.icon", b"\x00\x00\x01\x00"),
        ):
            with urllib.request.urlopen("http://127.0.0.1:%d/static/brand/%s" % (self.port, filename), timeout=5) as response:
                self.assertEqual(response.headers.get_content_type(), mime)
                self.assertTrue(response.read().startswith(signature))

    def test_status_defaults(self):
        status, body = self.get("/api/status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["per_week"], 7)
        self.assertEqual(data["done"], 0)
        self.assertFalse(data["today"])
        self.assertFalse(data["auto"])
        self.assertIn("W", data["week"])

    def test_meta_and_log(self):
        status, body = self.get("/api/meta")
        data = json.loads(body)
        self.assertIn("使用说明", data["doc"])
        self.assertIn("个人开发", data["disclaimer"])
        self.assertEqual(data["disclaimer_lead"], "请先前往「设置」底部查看「使用说明」，阅读后再使用。")
        self.assertIn("miumuiliaison@gmail.com", data["doc"])
        self.assertIn("千万不要申诉", data["doc"])
        self.assertTrue(data["need_disclaimer"])

        status, body = self.get("/api/log")
        self.assertIsInstance(json.loads(body)["lines"], list)

    def test_config_roundtrip(self):
        status, body = self.get("/api/config")
        data = json.loads(body)
        self.assertTrue(data["fields"])
        self.assertTrue(any(key == "user" for key, _ in data["fields"]))

        status, saved = self.post("/api/config", {"user": "test-user", "per_week": "4"})
        self.assertTrue(saved["ok"])

        status, body = self.get("/api/config")
        data = json.loads(body)
        self.assertEqual(data["cfg"]["user"], "test-user")
        self.assertEqual(data["cfg"]["per_week"], 4)

    def test_disclaimer_ack_suppresses(self):
        status, result = self.post("/api/disclaimer/ack", {})
        self.assertTrue(result["ok"])
        status, body = self.get("/api/meta")
        self.assertFalse(json.loads(body)["need_disclaimer"])

    def test_toggle_without_credentials_is_safe(self):
        status, result = self.post("/api/toggle", {"on": False})
        self.assertTrue(result["ok"])
        self.assertFalse(result["auto"])

    def test_unknown_route(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/api/nope")
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
