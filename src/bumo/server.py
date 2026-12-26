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
from .scheduler import WeeklyScheduler, RAN, WAITING_RANDOM, AUTH_EXPIRED, AUTO_PAUSED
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
    """进程级状态：引擎、日志缓冲、后台随机定时调度与保活状态同步。"""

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
        self.scheduler = WeeklyScheduler(self.engine)
        self.map_only = map_only
        self.auto = False
        self._worker = None
        self._worker_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self.auto_paused_error = ""
        self.background_alert = ""
        self._last_heartbeat = time.time()
        if not map_only:
            self.engine.disable_legacy_auto()
            if self.engine.cfg().get("auto_enabled"):
                self._ensure_worker_started()

    # 日志同时进内存（给页面）、文件（给排查）、外部 logger
    def _tee(self, line: str) -> None:
        self.logs.append(line)
        del self.logs[:-300]

    def log(self, message: str) -> None:
        self.engine.log(str(message))

    def _route_ready(self) -> bool:
        try:
            return bool(self.maps.context()["route"])
        except Exception:
            return False

    def schedule_status(self, now: dt.datetime = None, persist_plan: bool = False) -> dict:
        cfg = self.engine.cfg()
        info = self.scheduler.evaluate_scheduled(
            cfg,
            now=now,
            route_ready=self._route_ready(),
            auth_state=self.engine.auth_state,
            paused_error=self.auto_paused_error,
            persist_plan=persist_plan and self.auto,
        )
        info["enabled"] = bool(self.auto)
        info["keep_alive"] = bool(cfg.get("keep_alive", True))
        return info

    def _ensure_worker_started(self, interval_s: int = 15) -> None:
        with self._worker_lock:
            self.auto = True
            self._stop_event.clear()
            if self._worker is not None and self._worker.is_alive():
                self._wake_event.set()
                return
            worker = threading.Thread(
                target=self._scheduler_loop,
                args=(max(1, int(interval_s)),),
                name="FlortraceScheduler",
                daemon=True,
            )
            self._worker = worker
            worker.start()

    def _on_auto_error(self, exc: Exception) -> None:
        text = self.engine.redact(str(exc))
        self.auto_paused_error = text
        self.background_alert = "自动跑步失败已暂停：%s" % text

    def _on_auto_done(self, record_id: str, km: float) -> None:
        self.auto_paused_error = ""
        self.background_alert = ""

    def run_scheduler_step(self, now: dt.datetime = None) -> dict:
        info = self.schedule_status(now=now, persist_plan=True)
        if not self.auto:
            return info
        if info["status"] == AUTH_EXPIRED:
            self.background_alert = info["message"]
            return info
        if info["should_run"] and not self.engine.running and not self.engine.checking:
            self.scheduler.mark_plan_triggered(now=now)
            self.log(info["message"])
            submitted = self.engine.submit_run(
                on_error=self._on_auto_error,
                source="auto",
                on_done=self._on_auto_done,
            )
            if not submitted:
                self.log("已有任务进行中，跳过本次自动触发")
        return info

    def _scheduler_loop(self, interval_s: int = 15) -> None:
        while not self._stop_event.is_set() and self.auto:
            wait_s = float(interval_s)
            try:
                info = self.run_scheduler_step()
                delta = info.get("seconds_until_trigger")
                if isinstance(delta, (int, float)) and delta > 0:
                    wait_s = min(float(interval_s), max(1.0, float(delta)))
            except Exception as exc:
                self._on_auto_error(exc)
                self.log("自动调度异常，已暂停：%s" % exc)
            self._wake_event.wait(timeout=wait_s)
            self._wake_event.clear()

    def start_auto(self, interval_s: int = 15) -> dict:
        if self.map_only:
            raise ValueError("地图预览模式不支持自动定时")
        if self.engine.auth_state == "expired":
            raise PermissionError("登录已失效，请先重新登录并检查")
        cfg = self.engine.cfg()
        cfg["auto_enabled"] = True
        self.engine.save_cfg(cfg)
        self.auto_paused_error = ""
        self.background_alert = ""
        self.auto = True
        info = self.schedule_status(persist_plan=True)
        self._ensure_worker_started(interval_s=interval_s)
        self.log("已开启自动定时跑步：%s" % info["message"])
        return info

    def stop_auto(self) -> None:
        self.auto = False
        self.auto_paused_error = ""
        self._stop_event.set()
        self._wake_event.set()
        self.engine.disable_legacy_auto()
        cfg = self.engine.cfg()
        if cfg.get("auto_enabled"):
            cfg["auto_enabled"] = False
            try:
                self.engine.save_cfg(cfg)
            except RuntimeError:
                pass
        self.log("已关闭自动定时跑步")

    def update_schedule(self, body: dict) -> dict:
        if not isinstance(body, dict):
            raise ValueError("定时配置必须是 JSON 对象")
        cfg = self.engine.cfg()
        patch = {}
        for key in ("auto_enabled", "keep_alive", "time_window", "schedule_days", "per_week", "allow_weekend"):
            if key in body:
                patch[key] = body[key]
        if patch.get("auto_enabled") and self.engine.auth_state == "expired":
            raise PermissionError("登录已失效，请先重新登录并检查")
        merged = config_mod.apply_form(cfg, patch)
        self.engine.save_cfg(merged)
        if body.get("clear_alert"):
            self.auto_paused_error = ""
            self.background_alert = ""
        if merged.get("auto_enabled"):
            self.auto_paused_error = "" if body.get("clear_alert") or body.get("reroll") else self.auto_paused_error
            self._ensure_worker_started()
            if body.get("reroll"):
                self.scheduler.ensure_daily_plan(merged, force_reroll=True, persist=True)
                self.background_alert = ""
            self._wake_event.set()
            info = self.schedule_status(persist_plan=True)
            self.log("定时设置已更新：%s" % info["message"])
            return info
        self.auto = False
        self._stop_event.set()
        self._wake_event.set()
        if body.get("reroll"):
            self.scheduler.ensure_daily_plan(merged, force_reroll=True, persist=True)
        info = self.schedule_status(persist_plan=False)
        self.log("定时与后台配置已保存")
        return info

    def keepalive_payload(self, wake: bool = False) -> dict:
        self._last_heartbeat = time.time()
        if wake and self.auto:
            self._wake_event.set()
        cfg = self.engine.cfg()
        running = self.engine.running
        checking = self.engine.checking
        keep_alive = bool(cfg.get("keep_alive", True))
        progress = self.engine.progress()
        sched = self.schedule_status(persist_plan=False)
        alert_text = self.background_alert or (
            "登录已失效，请重新登录并检查" if self.engine.auth_state == "expired" else ""
        )
        progress_percent = -1
        next_wake_s = 0
        if running:
            phase_labels = {
                "preparing": "正在准备路线与参数",
                "login": "正在验证登录会话",
                "task": "正在读取学校跑步任务",
                "starting": "正在创建跑步记录",
                "running": "上传点位 %d/%d" % (progress["sent"], progress["total"]) if progress["total"] else "正在上传轨迹",
                "finishing": "正在提交结束结算",
            }
            eta_min = max(1, (int(progress.get("eta_s") or 0) + 59) // 60) if progress.get("eta_s") else 0
            suffix = (" · 约剩 %d 分钟" % eta_min) if eta_min else ""
            title = "flortrace · 跑步中 %d%%" % int(progress.get("percent") or 0)
            text = phase_labels.get(progress.get("phase"), "跑步进行中") + suffix
            progress_percent = int(progress.get("percent") or 0)
            next_wake_s = 5
        elif checking:
            title = "flortrace · 正在检查接口"
            text = "只读验证账号与学校任务中…"
            next_wake_s = 5
        elif alert_text:
            title = "flortrace · 需要注意"
            text = alert_text
            next_wake_s = 60 if self.auto else 0
        elif self.auto:
            title = "flortrace · 定时待机中"
            if sched.get("status") == WAITING_RANDOM and sched.get("planned_time"):
                text = "今日 %s 自动开跑（%s–%s 随机）· 后台在线" % (
                    sched["planned_time"], sched["window"][0], sched["window"][1])
                delta = sched.get("seconds_until_trigger")
                if isinstance(delta, (int, float)) and delta > 0:
                    next_wake_s = int(min(180, max(15, delta)))
                else:
                    next_wake_s = 20
            else:
                text = "%s · 下次：%s" % (sched.get("message") or "自动定时已开启", sched.get("next_run_label") or "待定")
                next_wake_s = 180
        elif keep_alive:
            title = "flortrace · 后台在线"
            text = "本地服务保持运行，切回即可继续"
            next_wake_s = 0
        else:
            title = "flortrace"
            text = "后台保活已关闭"
            next_wake_s = 0

        return {
            "keep_service": bool(running or checking or self.auto or keep_alive),
            "keep_alive": keep_alive,
            "auto": bool(self.auto),
            "running": running,
            "checking": checking,
            "need_wakelock": bool(running),
            "title": title,
            "text": text,
            "progress_percent": progress_percent,
            "alert": bool(alert_text),
            "alert_text": alert_text,
            "next_wake_s": next_wake_s,
            "server_time": dt.datetime.now().strftime("%H:%M:%S"),
        }

    def close(self) -> None:
        self.auto = False
        self._stop_event.set()
        self._wake_event.set()
        worker = self._worker
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=1.5)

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
            sched = rt.schedule_status(persist_plan=False)
            return self.send_payload(200, {
                "week": rt.engine.iso_week(),
                "done": rt.engine.week_count(state),
                "per_week": int(cfg.get("per_week") or config_mod.DEFAULT_CONFIG["per_week"]),
                "today": rt.engine.done_today(state),
                "auto": bool(rt.auto),
                "keep_alive": bool(cfg.get("keep_alive", True)),
                "running": rt.engine.running,
                "version": __version__,
                "route_ready": bool(rt.maps.context()["route"]),
                "auth_state": rt.engine.auth_state,
                "checking": rt.engine.checking,
                "auth_error": rt.engine.diagnostics().get("error_kind", ""),
                "auth_phase": rt.engine.diagnostics().get("phase", "idle"),
                "progress": rt.engine.progress(),
                "last_run": rt.engine.last_run(),
                "schedule": sched,
                "background_alert": rt.background_alert,
                "server_time": dt.datetime.now().strftime("%H:%M:%S"),
            })
        if path == "/api/keepalive":
            wake = parse_qs(urlparse(self.path).query).get("wake", ["0"])[0] in ("1", "true", "yes")
            return self.send_payload(200, rt.keepalive_payload(wake=wake))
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

        if path == "/api/map/library/rename":
            try:
                if not isinstance(body, dict): raise ValueError("请提供路线 ID 与新名称")
                return self.send_payload(200, {"ok":True, "item":rt.maps.rename(body.get("id"), body.get("name", ""))})
            except (ValueError, TypeError, OSError) as exc:
                return self.send_payload(400, {"ok":False, "error":str(exc)})

        if path == "/api/map/library/delete":
            try:
                if not isinstance(body, dict): raise ValueError("请选择要删除的收藏路线")
                return self.send_payload(200, {"ok":True, **rt.maps.remove(body.get("id"))})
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
            if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
                return self.send_payload(400, {"ok": False, "error": "on 必须为布尔值"})
            if body["on"]:
                try:
                    info = rt.start_auto()
                except PermissionError as exc:
                    return self.send_payload(401, {"ok": False, "error": str(exc)})
                except (ValueError, RuntimeError, OSError) as exc:
                    return self.send_payload(400, {"ok": False, "error": str(exc)})
                return self.send_payload(200, {"ok": True, "auto": True, "schedule": info})
            rt.stop_auto()
            return self.send_payload(200, {"ok": True, "auto": False, "schedule": rt.schedule_status(persist_plan=False)})

        if path == "/api/schedule":
            try:
                info = rt.update_schedule(body)
            except PermissionError as exc:
                return self.send_payload(401, {"ok": False, "error": str(exc)})
            except RuntimeError as exc:
                return self.send_payload(409, {"ok": False, "error": str(exc)})
            except (ValueError, TypeError, OSError) as exc:
                return self.send_payload(400, {"ok": False, "error": str(exc)})
            return self.send_payload(200, {"ok": True, "auto": bool(rt.auto), "schedule": info})

        if path == "/api/heartbeat":
            wake = bool(body.get("wake", True)) if isinstance(body, dict) else True
            return self.send_payload(200, rt.keepalive_payload(wake=wake))

        if path == "/api/once":
            if rt.engine.auth_state == "expired":
                return self.send_payload(401, {"ok": False, "error": "登录已失效，请点击重新登录并检查"})
            if not rt.engine.submit_run():
                return self.send_payload(409, {"ok": False, "error": "已有任务运行中，请等待结束后重试"})
            return self.send_payload(200, {"ok": True})

        if path == "/api/probe":
            if not isinstance(body, dict) or ("reauth" in body and not isinstance(body["reauth"], bool)):
                return self.send_payload(400, {"ok": False, "error": "reauth 必须为布尔值"})
            if body.get("reauth", False):
                rt.auto_paused_error = ""
                rt.background_alert = ""
            if not rt.engine.submit_probe(reauth=body.get("reauth", False)):
                return self.send_payload(409, {"ok": False, "error": "已有运行或检查进行中，请等待结束"})
            return self.send_payload(200, {"ok": True})

        if path == "/api/config":
            try:
                cfg = config_mod.apply_form(rt.engine.cfg(), body)
                if cfg.get("auto_enabled") and rt.engine.auth_state == "expired":
                    return self.send_payload(401, {"ok": False, "error": "登录已失效，请先重新登录并检查"})
                rt.engine.save_cfg(cfg)
            except RuntimeError as exc:
                return self.send_payload(409, {"ok": False, "error": str(exc)})
            except (ValueError, TypeError, OSError) as exc:
                return self.send_payload(400, {"ok": False, "error": str(exc) or "配置未保存，请检查输入和本机存储后重试"})
            if cfg.get("auto_enabled"):
                rt._ensure_worker_started()
                rt._wake_event.set()
            elif "auto_enabled" in body:
                rt.auto = False
                rt._stop_event.set()
                rt._wake_event.set()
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
