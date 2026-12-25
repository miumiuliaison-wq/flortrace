# -*- coding: utf-8 -*-
"""安卓端本地服务：把引擎能力暴露成 HTTP 接口 + 一套静态页面。

WebView 外壳只做一件事——加载 http://127.0.0.1:5000/ ——
所有交互都是页面 fetch 这些接口，因此界面可以独立迭代。
"""
from __future__ import annotations

import datetime as dt
import json
import re
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

from . import APP_NAME, __version__, config as config_mod
from .engine import RunEngine
from .map_service import MapService
from .usage import DOC, DISCLAIMER, DISCLAIMER_LEAD

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "web")
DEFAULT_PORTS = (5000, 8000, 8080)     # 5000 是外壳约定的端口，其余为兜底
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/vnd.microsoft.icon",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".txt": "text/plain; charset=utf-8",
}

ERROR_PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>flortrace · 启动失败</title>
<style>body{margin:0;padding:20px;font:15px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
background:#fff5f5;color:#3a2020}h1{font-size:19px;margin:0 0 8px;color:#c0392b}
p{font-size:13px;color:#7a5a5a;margin:0 0 12px}
pre{background:#fff;border-radius:10px;padding:12px;font:12px/1.5 Menlo,monospace;
white-space:pre-wrap;word-break:break-all;box-shadow:0 1px 3px rgba(0,0,0,.08)}</style></head><body>
<h1>启动失败：引擎未能加载</h1>
<p>把下面这段（或应用私有目录里的 daka.log）发给维护者即可定位。</p>
<pre>__ERR__</pre></body></html>"""


class Runtime:
    """进程级状态：引擎与日志缓冲，任务仅由用户手动启动。"""

    def __init__(self, base_dir: str, logger=None, engine=None, map_only=False):
        self.base_dir = base_dir
        self.logs = []
        self.engine = engine or RunEngine(base_dir, logger=self._tee)
        if engine is not None and not map_only:
            previous_logger = engine._logger
            def shared_log(line):
                self._tee(line)
                if previous_logger:
                    previous_logger(line)
            engine._logger = shared_log
        self.maps = MapService(self.engine)
        self.map_only = map_only
        self.auto = False
        self._worker = None
        if not map_only:
            self.engine.disable_legacy_auto()

    # 日志同时进内存（给页面）、文件（给排查）、外部 logger
    def _tee(self, line: str) -> None:
        self.logs.append(line)
        del self.logs[:-300]

    def log(self, message: str) -> None:
        self.engine.log(str(message))

    # Compatibility for older local clients; no scheduler is started.
    def start_auto(self, interval_s: int = 600) -> None:
        raise ValueError("已改为手动模式，请点击跑一次")

    def stop_auto(self) -> None:
        self.engine.disable_legacy_auto()

    # -------------------------------------------------------- 免责
    def disclaimer_path(self) -> str:
        return os.path.join(self.base_dir, ".disclaimer")

    def disclaimer_needed(self) -> bool:
        try:
            with open(self.disclaimer_path()) as fh:
                stamp = float(fh.read().strip() or 0)
            return not (0 <= time.time() - stamp < 24 * 3600)
        except (OSError, ValueError):
            return True

    def accept_disclaimer(self) -> None:
        with open(self.disclaimer_path(), "w") as fh:
            fh.write(str(time.time()))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    runtime: Runtime = None      # 由 serve() 注入
    import_error: str = ""

    # -------------------------------------------------------- 工具
    def log_message(self, fmt, *args):        # 静音默认访问日志
        pass

    def send_payload(self, code: int, body, content_type="application/json; charset=utf-8"):
        raw = json.dumps(body, ensure_ascii=False).encode() if isinstance(body, (dict, list)) \
            else (body.encode() if isinstance(body, str) else body)
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except ValueError:
            return {}

    def send_asset(self, name: str) -> None:
        path = os.path.realpath(os.path.join(ASSETS_DIR, unquote(name)))
        try:
            inside = os.path.commonpath((ASSETS_DIR, path)) == ASSETS_DIR
        except ValueError:
            inside = False
        if not inside:
            return self.send_payload(404, {"error": "asset not found"})
        ext = os.path.splitext(path)[1]
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            return self.send_payload(404, {"error": "asset not found"})
        self.send_payload(200, raw, CONTENT_TYPES.get(ext, "application/octet-stream"))

    # -------------------------------------------------------- GET
    def do_GET(self):
        path = urlparse(self.path).path
        rt = self.runtime

        if path in ("/", "/map", "/map.html", "/panel", "/index.html"):
            if rt is None:
                return self.send_payload(200, ERROR_PAGE.replace("__ERR__", self.import_error),
                                         "text/html; charset=utf-8")
            if rt.map_only and path in ("/panel", "/index.html"):
                return self.send_payload(404, {"error": "map editor only"})
            is_panel = path in ("/panel", "/index.html") or (path == "/" and not rt.map_only)
            return self.send_asset("index.html" if is_panel else "map.html")
        if path.startswith("/static/"):
            return self.send_asset(path[len("/static/"):])

        if rt is None:
            return self.send_payload(500, {"error": self.import_error})

        if path.startswith("/api/map/"):
            try:
                if path == "/api/map/context":
                    data = rt.maps.context()
                    data["map_only"] = rt.map_only
                    return self.send_payload(200, data)
                if path == "/api/map/library":
                    return self.send_payload(200, rt.maps.library())
                if path == "/api/map/route":
                    data = rt.maps.context()
                    return self.send_payload(200, {"route": data["route"], "reason": data["route_reason"]})
                if path == "/api/map/search":
                    query = parse_qs(urlparse(self.path).query).get("q", [""])[0]
                    return self.send_payload(200, rt.maps.search(query))
            except (ValueError, TypeError, OSError) as exc:
                return self.send_payload(400, {"ok": False, "error": str(exc)})
        if rt.map_only:
            return self.send_payload(404, {"error": "map editor only"})

        if path == "/api/history":
            month = parse_qs(urlparse(self.path).query).get("month", [dt.date.today().strftime("%Y-%m")])[0]
            if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
                return self.send_payload(400, {"ok": False, "error": "月份格式应为 YYYY-MM"})
            records = []
            for week in rt.engine.state().get("weeks", {}).values():
                if not isinstance(week, list):
                    continue
                for record in week:
                    if not isinstance(record, dict):
                        continue
                    try:
                        day = dt.date.fromisoformat(str(record.get("date", "")))
                        km = float(record.get("km", 0))
                        if not (0 < km < float("inf")):
                            continue
                    except (ValueError, TypeError):
                        continue
                    if day.strftime("%Y-%m") == month:
                        records.append({"date": day.isoformat(), "time": str(record.get("time", "")),
                                        "km": km, "record": str(record.get("record", ""))})
            records.sort(key=lambda item: (item["date"], item["time"]))
            return self.send_payload(200, {"month": month, "records": records})

        if path == "/api/status":
            state = rt.engine.state()
            cfg = rt.engine.cfg()
            return self.send_payload(200, {
                "week": rt.engine.iso_week(),
                "done": rt.engine.week_count(state),
                "per_week": int(cfg.get("per_week") or config_mod.DEFAULT_CONFIG["per_week"]),
                "today": rt.engine.done_today(state),
                "auto": False,
                "running": rt.engine.running,
                "version": __version__,
                "route_ready": bool(rt.maps.context()["route"]),
                "auth_state": rt.engine.auth_state,
                "checking": rt.engine.checking,
                "auth_error": rt.engine.diagnostics().get("error_kind", ""),
                "auth_phase": rt.engine.diagnostics().get("phase", "idle"),
            })
        if path == "/api/diagnostics":
            return self.send_payload(200, rt.engine.diagnostics())
        if path == "/api/meta":
            return self.send_payload(200, {
                "app": APP_NAME, "version": __version__,
                "doc": DOC, "disclaimer": DISCLAIMER, "disclaimer_lead": DISCLAIMER_LEAD,
                "need_disclaimer": rt.disclaimer_needed(),
            })
        if path == "/api/log":
            return self.send_payload(200, {"lines": rt.logs[-200:]})
        if path == "/api/config":
            return self.send_payload(200, {
                "cfg": rt.engine.cfg(),
                "form": config_mod.flatten(rt.engine.cfg()),
                "fields": config_mod.FORM_FIELDS,
            })
        return self.send_payload(404, {"error": "not found"})

    # -------------------------------------------------------- POST
    def do_POST(self):
        path = urlparse(self.path).path
        rt = self.runtime
        body = self.read_json()

        if rt is None and path != "/api/disclaimer/ack":
            return self.send_payload(500, {"ok": False, "error": self.import_error})
        if rt is None:                        # 免责确认不需要引擎
            return self.send_payload(200, {"ok": True})

        if path == "/api/map/library/use":
            try:
                if not isinstance(body, dict): raise ValueError("请选择收藏路线")
                return self.send_payload(200, {"ok":True, "route":rt.maps.use(body.get("id"))})
            except (ValueError, TypeError, OSError) as exc:
                return self.send_payload(400, {"ok":False, "error":str(exc)})

        if path == "/api/map/library":
            try:
                if not isinstance(body, dict): raise ValueError("请提供路线对象")
                return self.send_payload(200, {"ok":True, "item":rt.maps.store(body.get("route"), body.get("name", ""))})
            except (ValueError, TypeError, OSError) as exc:
                return self.send_payload(400, {"ok":False, "error":str(exc)})

        if path == "/api/map/preview":
            try:
                if not isinstance(body, dict):
                    raise ValueError("预览请求必须是 JSON 对象")
                return self.send_payload(200, rt.maps.preview(body))
            except (ValueError, TypeError, OverflowError, OSError) as exc:
                return self.send_payload(400, {"ok": False, "error": str(exc)})
        if rt.map_only:
            return self.send_payload(404, {"error": "map editor only"})

        if path == "/api/toggle":
            if body.get("on"):
                return self.send_payload(400, {"ok": False, "error": "已改为手动模式，请点击跑一次"})
            rt.stop_auto()
            return self.send_payload(200, {"ok": True, "auto": False})

        if path == "/api/once":
            if rt.engine.auth_state == "expired":
                return self.send_payload(401, {"ok": False, "error": "登录已失效，请点击重新登录并检查"})
            if not rt.engine.submit_run():
                return self.send_payload(409, {"ok": False, "error": "已有任务运行中，请等待结束后重试"})
            return self.send_payload(200, {"ok": True})

        if path == "/api/probe":
            if not isinstance(body, dict) or ("reauth" in body and not isinstance(body["reauth"], bool)):
                return self.send_payload(400, {"ok": False, "error": "reauth 必须为布尔值"})
            if not rt.engine.submit_probe(reauth=body.get("reauth", False)):
                return self.send_payload(409, {"ok": False, "error": "已有运行或检查进行中，请等待结束"})
            return self.send_payload(200, {"ok": True})

        if path == "/api/config":
            try:
                cfg = config_mod.apply_form(rt.engine.cfg(), body)
                rt.engine.save_cfg(cfg)
            except RuntimeError as exc:
                return self.send_payload(409, {"ok": False, "error": str(exc)})
            except (ValueError, TypeError, OSError):
                return self.send_payload(400, {"ok": False, "error": "配置未保存，请检查输入和本机存储后重试"})
            rt.log("配置已保存")
            return self.send_payload(200, {"ok": True})

        if path == "/api/disclaimer/ack":
            rt.accept_disclaimer()
            return self.send_payload(200, {"ok": True})

        if path == "/api/update":
            url = (rt.engine.cfg().get("update_url") or "").strip()
            if not url:
                return self.send_payload(200, {"ok": False, "msg": "未配置更新地址"})
            import urllib.request
            try:
                with urllib.request.urlopen(url, timeout=12) as response:
                    info = json.loads(response.read().decode("utf-8"))
            except Exception as exc:
                return self.send_payload(200, {"ok": False, "msg": "检查失败：%s" % exc})
            newest = str(info.get("version") or "0")
            if newest > __version__ and info.get("url"):
                rt.log("发现新版本 %s" % newest)
                return self.send_payload(200, {"ok": True, "msg": "新版本 %s：%s" % (newest, info["url"])})
            return self.send_payload(200, {"ok": True, "msg": "已是最新（%s）" % __version__})

        return self.send_payload(404, {"error": "not found"})


    def do_PUT(self):
        if urlparse(self.path).path != "/api/map/route" or self.runtime is None:
            return self.send_payload(404, {"error": "not found"})
        try:
            body = self.read_json()
            if not isinstance(body, dict) or "route" not in body:
                raise ValueError("请提供 route；清空路线需明确传入 null")
            route = self.runtime.maps.save(body["route"], body.get("name", ""))
            return self.send_payload(200, {"ok": True, "route": route})
        except (ValueError, TypeError, OverflowError, OSError) as exc:
            return self.send_payload(400, {"ok": False, "error": str(exc)})


def start_map_server(engine, port=0, map_only=True):
    """Desktop editor shares its engine; never restores another scheduler."""
    runtime = Runtime(engine.dir, engine=engine, map_only=map_only)
    handler = type("MapHandler", (Handler,), {"runtime": runtime})
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def serve(base_dir: str, ports=DEFAULT_PORTS, runtime: Runtime = None) -> Runtime:
    """启动纯手动本地服务，不恢复旧自动任务。"""
    rt = runtime or Runtime(base_dir)
    handler = type("AppHandler", (Handler,), {"runtime": rt})

    rt.log("%s %s 启动，监听 %s" % (APP_NAME, __version__,
                                    ",".join(str(p) for p in ports)))
    servers = []
    for port in ports:
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), handler)
            servers.append(server)
            threading.Thread(target=server.serve_forever, daemon=True).start()
        except OSError as exc:
            rt.log("端口 %d 不可用：%s" % (port, exc))
    if not servers:
        raise SystemExit("没有可用端口")

    while True:
        time.sleep(3600)


def main() -> None:
    base = os.environ.get("ANDROID_PRIVATE") or os.getcwd()
    serve(base)
