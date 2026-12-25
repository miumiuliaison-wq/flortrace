"""用 p4a 对应的 hostpython 验证 APK 内解出的真实 Python 字节码。"""
import argparse
import base64
import importlib.util
import json
import sys
import tempfile
import threading
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--private", required=True)
parser.add_argument("--expected-version", default="2.3.1")
args = parser.parse_args()
private = Path(args.private).resolve()
assert (private / "bumo/config.pyc").read_bytes()[:4] == importlib.util.MAGIC_NUMBER
sys.path.insert(0, str(private))

from bumo import __version__, config, crypto, server, track
from bumo.client import ApiClient

assert __version__ == args.expected_version
assert crypto._sm2.__name__ == "bumo.vendor.gmssl.sm2"
assert config.default_config()["per_week"] == 7
assert config.default_config()["allow_weekend"] is True
assert crypto.APP_VERSION == "3.6.7"
api = ApiClient()
api.call = lambda path, payload: path
assert api.send_points({}) == "run/splitPointCheating"
points = [{"runMileage": 0.0, "runTime": 0, "runStep": 0, "isMock": False},
          {"runMileage": 0.15, "runTime": 60000, "runStep": 160, "isMock": False}]
wire = track.build_points_payload("test-user", "100", "fixture-record", points, track.segment_summary(points))
assert wire["mileage"] == 150 and wire["times"] == 60 and wire["StepNumber"] == 160
assert wire["cardPointList"][-1]["isRunMock"] == "0"
key = bytes.fromhex("0123456789abcdeffedcba9876543210")
assert base64.b64decode(crypto.sm4_encrypt_b64(key, key)).hex() == (
    "681edf34d206965e86b3e94f536e4246002a8a4efa863ccad024ac0300bb40d2")

with tempfile.TemporaryDirectory() as directory:
    runtime = server.Runtime(directory)
    server.Handler.runtime = runtime
    httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    base_url = "http://127.0.0.1:%d" % httpd.server_address[1]
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(base_url + "/api/status", timeout=5) as response:
            status = json.load(response)
        assert status["version"] == args.expected_version and status["per_week"] == 7 and not status["auto"]
        with opener.open(base_url + "/", timeout=5) as response:
            home_html = response.read().decode()
            assert "Routes" in home_html and "calendarGrid" in home_html
            assert 'id="homeView"' in home_html and 'vendor/mdui/mdui.global.js' in home_html
        for name in ('theme.css', 'shell.js', 'floral.svg', 'vendor/mdui/mdui.css', 'brand/lily-icon.png', 'brand/lily-original.jpg', 'brand/lily.ico'):
            with opener.open(base_url + '/static/' + name, timeout=5) as response:
                assert response.status == 200 and response.read()
        request = Request(base_url + "/api/config", data=json.dumps({"school_name": "合肥工业大学"}).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with opener.open(request, timeout=5) as response:
            assert json.load(response)["ok"]
        assert runtime.engine.cfg()["school_name"] == "合肥工业大学"
        assert (private / "bumo/assets/web/vendor/leaflet/leaflet.js").is_file()
        assert (private / "bumo/assets/web/vendor/geoman/leaflet-geoman.js").is_file()
        assert (private / "bumo/assets/web/vendor/leaflet/images/marker-icon.png").is_file()
        with opener.open(base_url + "/api/map/context", timeout=5) as response:
            map_context = json.load(response)
        assert map_context["route"] is None and "password" not in map_context
        feature = {"type":"Feature", "geometry":{"type":"LineString", "coordinates":[
            [117.2,31.77],[117.201,31.77],[117.201,31.771],[117.2,31.771],[117.2,31.77]]},
            "properties":{"school_id":"", "school_name":"合肥工业大学", "campus":"packaged fixture",
                          "confirmed":True, "crs":"WGS84"}}
        request = Request(base_url+"/api/map/route", data=json.dumps({"route":feature}).encode(),
                          headers={"Content-Type":"application/json"}, method="PUT")
        with opener.open(request, timeout=5) as response:
            assert json.load(response)["ok"]
        request = Request(base_url+"/api/map/preview", data=json.dumps({"route":feature,"distance_km":2,
                          "pace_sec_per_km":400}).encode(), headers={"Content-Type":"application/json"}, method="POST")
        with opener.open(request, timeout=5) as response:
            assert json.load(response)["duration_s"] == 800
    finally:
        httpd.shutdown()
        httpd.server_close()
        worker.join(timeout=2)
print(json.dumps({"packaged_python_startup": "passed", "python": sys.version.split()[0],
                  "version": __version__, "web_settings": "passed", "crypto_vector": "passed",
                  "manual_unlimited": True, "weekend_enabled": True, "auto_enabled": False,
                  "upload_route_and_units": "passed", "packaged_map_preview": "passed"}))
