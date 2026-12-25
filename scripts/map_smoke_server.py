"""Browser QA with explicitly labelled local fixtures, no campus API access."""
import argparse
import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bumo.engine import RunEngine
from bumo.server import start_map_server


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/tiles/"):
            body = b'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#eef3ef"/><path d="M0 0H256V256H0Z M0 128H256 M128 0V256" fill="none" stroke="#d5dfdb"/><text x="16" y="28" fill="#80918c" font-size="12">Local QA map</text></svg>'
            status, content_type = 200, "image/svg+xml"
        else:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q", [""])[0]
            status, content_type = (503 if "offline" in query else 200), "application/json"
            body = json.dumps([{"display_name": "合肥工业大学 · 测试校区（模拟位置）", "lat":31.7705,
                                "lon":117.2005, "boundingbox":[31.768,31.773,117.198,117.203]}], ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", required=True)
    parser.add_argument("--port", type=int, default=18510)
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--full", action="store_true", help="Expose the local panel for UI acceptance, with blank credentials")
    args = parser.parse_args()
    os.makedirs(args.home, exist_ok=True)
    engine = RunEngine(args.home)
    cfg = engine.cfg()
    cfg.update(user="", password="", school_name="合肥工业大学", school_id="100")
    fixture = None
    if args.fixture:
        fixture = ThreadingHTTPServer(("127.0.0.1",0), FixtureHandler)
        threading.Thread(target=fixture.serve_forever, daemon=True).start()
        host = "http://127.0.0.1:%d" % fixture.server_address[1]
        cfg.update(map_tile_url=host+"/tiles/{z}/{x}/{y}.svg", map_road_tile_url=host+"/tiles/{z}/{x}/{y}.svg", map_search_url=host+"/search")
    engine.save_cfg(cfg)
    httpd = start_map_server(engine, port=args.port, map_only=not args.full)
    if args.full:
        httpd.RequestHandlerClass.runtime.log("本地界面验收：测试环境，未连接线上业务服务。")
    print(json.dumps({"url":"http://127.0.0.1:%d/map" % httpd.server_address[1], "fixture":args.fixture}), flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
        httpd.server_close()
        if fixture:
            fixture.shutdown()
            fixture.server_close()


if __name__ == "__main__":
    main()
