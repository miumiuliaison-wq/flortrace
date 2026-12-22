"""Serve the local route editor using only the Python standard library."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit

from .map_service import MapService

STATIC = Path(__file__).resolve().parent / "static"


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, maps, **kwargs):
        self.maps = maps
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def reply(self, status, value):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def local_request(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        if host not in hosts or (origin is not None and origin != f"http://{host}"):
            self.reply(403, {"error": "请通过本机地址打开路线编辑器"})
            return False
        return True

    def do_GET(self):
        if not self.local_request():
            return
        path = urlsplit(self.path).path
        try:
            if path == "/api/map/context":
                return self.reply(200, self.maps.context())
            if path == "/api/map/library":
                return self.reply(200, self.maps.library())
        except (ValueError, OSError):
            return self.reply(400, {"error": "无法读取本机路线收藏"})
        if path in ("/", "/map"):
            self.path = "/map.html"
        elif path.startswith("/static/") and not path.endswith("/"):
            self.path = path.removeprefix("/static")
        else:
            return self.reply(404, {"error": "页面不存在"})
        return super().do_GET()

    def send_head(self):
        file = Path(self.translate_path(self.path)).resolve()
        if not file.is_relative_to(STATIC) or not file.is_file():
            self.send_error(404)
            return None
        return super().send_head()

    def do_HEAD(self):
        self.send_error(405)

    def read_body(self):
        size = int(self.headers.get("Content-Length", "0"))
        if self.headers.get_content_type() != "application/json" or not 0 < size <= 128 * 1024:
            raise ValueError("请提供有效的 JSON 请求")
        try:
            data = json.loads(self.rfile.read(size))
        except (UnicodeError, ValueError):
            raise ValueError("JSON 格式不正确") from None
        if not isinstance(data, dict):
            raise ValueError("请提供 JSON 对象")
        return data

    def do_POST(self):
        self.write_route("POST")

    def do_PUT(self):
        self.write_route("PUT")

    def write_route(self, method):
        if not self.local_request():
            return
        path = urlsplit(self.path).path
        routes = {
            ("POST", "/api/map/preview"),
            ("POST", "/api/map/library/use"),
            ("PUT", "/api/map/route"),
        }
        if (method, path) not in routes:
            return self.reply(404, {"error": "接口不存在"})
        try:
            body = self.read_body()
            if path == "/api/map/preview":
                return self.reply(200, self.maps.preview(body))
            if path == "/api/map/library/use":
                return self.reply(200, {"route": self.maps.use(body.get("id"))})
            if "route" not in body:
                raise ValueError("请提供路线")
            return self.reply(200, {"route": self.maps.save(body["route"], body.get("name", ""))})
        except ValueError as error:
            return self.reply(400, {"error": str(error)})
        except (TypeError, OverflowError):
            return self.reply(400, {"error": "路线或预览参数格式不正确"})
        except OSError:
            return self.reply(500, {"error": "无法写入本机路线文件"})


def main():
    parser = argparse.ArgumentParser(description="flortrace 本地路线编辑器")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parent / ".local-data")
    args = parser.parse_args()
    maps = MapService(args.data_dir)
    with ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, maps=maps)) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
