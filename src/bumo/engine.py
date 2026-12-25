# -*- coding: utf-8 -*-
"""引擎：把配置、协议、轨迹串成"完成一次跑步"。

职责边界：
* 只依赖标准库与包内模块，不碰界面；
* 所有落盘（配置、周计数、日志、探测结果）都在 :attr:`RunEngine.dir` 下；
* 失败抛出异常或写日志，不做重试——重试策略交给上层调度。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import time
import threading
import re
from typing import Any, Dict, List, Optional, Tuple

from . import config as config_mod
from . import track as track_mod
from .routes import load_route
from .client import DEFAULT_BASE_URL, ApiClient, ApiError
from .checkpoints import CheckpointTracker, TASK_FIELDS
from .routes import atomic_json
from .route_presets import initialize_route_defaults
from . import devices, __version__
from .client import safe_origin

RUN_PROBE_PATHS = (
    "run/getHomeRunInfo",
    "run/myInfoCrsRunInfo",
    "run/crsReocordInfoList",
)


class RunEngine:
    """一个账号一次会话的执行器。"""

    def __init__(self, base_dir: str, logger=None):
        self.dir = base_dir
        self.config_path = os.path.join(base_dir, "config.json")
        self.state_path = os.path.join(base_dir, "state.json")
        self.log_path = os.path.join(base_dir, "daka.log")
        self._logger = logger
        self._secrets = set()
        self._run_lock = threading.Lock()
        self._session_lock = threading.RLock()
        self._device_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._progress_lock = threading.Lock()
        self._checking = False
        self._run_source = "manual"
        self._progress = self._idle_progress()
        self._last_run = None
        self.auth_state = "not_logged_in"
        self._candidate = None
        self._diagnostic = {"phase": "idle", "reused_session": False}
        self._session = None
        self._session_key = None
        initialize_route_defaults(self.dir, config_mod.load(self.config_path))

    # ------------------------------------------------------------ 落盘
    def cfg(self) -> Dict[str, Any]:
        with self._device_lock:
            cfg = config_mod.load(self.config_path)
            try:
                return devices.resolve(self.dir, cfg)
            except (OSError, ValueError, KeyError, TypeError):
                cfg["_device_error"] = "设备标识无法读取或保存，请检查本机存储后重试"
                cfg["_device_source"] = "unavailable"
                return cfg

    def save_cfg(self, cfg: Dict[str, Any]) -> None:
        old = self.cfg()
        changed = self.session_key(old) != self.session_key(cfg)
        reserved = self._run_lock.acquire(blocking=False)
        if not reserved and changed:
            raise RuntimeError("运行或检查期间不能修改账号、学校及设备配置")
        try:
            cfg = dict(cfg)
            if any(str(cfg.get(k) or "") != str(old.get(k) or "") for k in ("device_id", "device_name", "sys_edition")):
                cfg["_device_mode"] = "custom" if cfg.get("device_id") and cfg.get("device_id") != devices.PLACEHOLDER else "auto"
            for key in ("_device_error", "_device_source"):
                cfg.pop(key, None)
            config_mod.save(self.config_path, cfg)
            if changed:
                with self._session_lock:
                    self._session = self._session_key = None
                    self.auth_state = "not_logged_in"
                    self._diagnostic = {"phase": "configuration_changed", "reused_session": False}
        finally:
            if reserved:
                self._run_lock.release()

    def diagnostics(self):
        cfg = self.cfg()
        version = str(cfg.get("sys_edition") or "")
        return {"version": __version__, "system_version": version if re.fullmatch(r"[0-9.]{1,20}", version) else "custom",
                "device_source": cfg.get("_device_source", "custom"), "auth_state": self.auth_state,
                "checking": self.checking, **dict(self._diagnostic)}

    def _request_event(self, client, event):
        relevant = client is self._session or client is self._candidate
        if self._session is not None and not relevant and event["path"] != "app/lisshtcool":
            return  # A late response from a replaced client must not overwrite current diagnostics.
        allowed = set(RUN_PROBE_PATHS) | {"app/lisshtcool", "login/appLoginHGD", "login/appLoginCHZU", "login/appLogin", "run/start", "run/splitPointCheating", "run/finish"}
        code = event.get("business_code")
        code = code if code is None or re.fullmatch(r"[0-9]{1,5}", str(code)) else "other"
        path = event["path"] if event["path"] in allowed else "other"
        self._diagnostic = {**self._diagnostic, "phase": path, "server": event["server"],
                            "http_status": event.get("http_status"), "business_code": code,
                            "error_kind": event.get("error_kind", ""), "redirect_to": event.get("redirect_to", "")}
        if event.get("http_status") is not None or event.get("error_kind"):
            step = {key:self._diagnostic[key] for key in ("phase", "server", "http_status", "business_code", "error_kind", "redirect_to")}
            self._diagnostic = {**self._diagnostic, "steps": (self._diagnostic.get("steps", []) + [step])[-12:]}
        if relevant and (event.get("http_status") == 401 or str(code) == "401"):
            with self._session_lock:
                client.token = ""
                if client is self._session:
                    self._session = self._session_key = None
                self.auth_state = "expired"
        elif relevant and path == "run/getHomeRunInfo" and str(code) == "200":
            if self.auth_state != "ready":
                self.log("认证通过：任务查询成功")
            self.auth_state = "ready"

    def _capture_error(self, exc):
        if isinstance(exc, ApiError) and str(exc.code) == "401":
            with self._session_lock:
                self._session = self._session_key = None
                self.auth_state = "expired"
        elif self.auth_state != "expired" and (isinstance(exc, ApiError) or self.auth_state == "checking"):
            self.auth_state = "error"
        code = getattr(exc, "code", None)
        self._diagnostic = {**self._diagnostic,
                            "error_kind": getattr(exc, "kind", "local"),
                            "error_code": code if code is None or re.fullmatch(r"[0-9]{1,5}|NETWORK|BAD_URL|SCHOOL_MISMATCH", str(code)) else "other"}

    def state(self) -> Dict[str, Any]:
        with self._state_lock:
            try:
                with open(self.state_path, encoding="utf-8") as fh:
                    return json.load(fh) or {"weeks": {}}
            except (OSError, ValueError):
                return {"weeks": {}}

    def save_state(self, state: Dict[str, Any]) -> None:
        with self._state_lock:
            config_mod.save(self.state_path, state)

    def dump(self, name: str, payload: Any) -> str:
        """把原始返回落盘，便于离线分析（安卓上可用 adb run-as 取回）。"""
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        return path

    def redact(self, message: str) -> str:
        message = str(message)
        for secret in self._secrets:
            if secret:
                message = message.replace(secret, "[已隐藏]")
        return message

    def log(self, message: str) -> None:
        message = self.redact(message)
        line = "[%s] %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message)
        try:
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
        if self._logger:
            self._logger(line)

    # ------------------------------------------------------------ 周计数
    @staticmethod
    def iso_week(day: Optional[dt.date] = None) -> str:
        day = day or dt.date.today()
        year, week, _ = day.isocalendar()
        return "%d-W%02d" % (year, week)

    def week_records(self, state: Optional[dict] = None) -> List[dict]:
        state = state if state is not None else self.state()
        return state.get("weeks", {}).get(self.iso_week(), [])

    def week_count(self, state: Optional[dict] = None) -> int:
        return len({record.get("date") for record in self.week_records(state)
                    if isinstance(record, dict) and self.valid_record(record)})

    @staticmethod
    def valid_record(record: dict) -> bool:
        try:
            dt.date.fromisoformat(str(record.get("date", "")))
            return 0 < float(record.get("km", 0)) < float("inf")
        except (ValueError, TypeError):
            return False

    def done_today(self, state: Optional[dict] = None) -> bool:
        today = dt.date.today().isoformat()
        return any(isinstance(record, dict) and record.get("date") == today
                   and self.valid_record(record) for record in self.week_records(state))

    @property
    def running(self) -> bool:
        return self._run_lock.locked() and not self._checking

    @property
    def checking(self) -> bool:
        return self._checking

    def disable_legacy_auto(self) -> None:
        state = self.state()
        if state.get("auto_enabled"):
            state["auto_enabled"] = False
            self.save_state(state)

    @staticmethod
    def _idle_progress() -> Dict[str, Any]:
        return {
            "active": False,
            "phase": "idle",
            "sent": 0,
            "total": 0,
            "percent": 0,
            "target_km": 0.0,
            "eta_s": 0,
            "source": "",
        }

    def _set_progress(self, **updates: Any) -> None:
        with self._progress_lock:
            self._progress = {**self._progress, **updates}

    def _reset_progress(self) -> None:
        with self._progress_lock:
            self._progress = self._idle_progress()

    def progress(self) -> Dict[str, Any]:
        with self._progress_lock:
            return dict(self._progress)

    def last_run(self) -> Optional[Dict[str, Any]]:
        with self._progress_lock:
            return dict(self._last_run) if self._last_run else None

    def _record_last_run(self, source: str, ok: bool, record_id: str = "", km: float = 0.0, error: str = "") -> None:
        with self._progress_lock:
            self._last_run = {
                "source": source,
                "ok": ok,
                "at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "record": str(record_id or ""),
                "km": round(float(km or 0.0), 2),
                "error": self.redact(error) if error else "",
            }

    def submit_run(self, on_error=None, source: str = "manual", on_done=None) -> bool:
        """Reserve before spawning, so concurrent HTTP/desktop requests cannot queue runs."""
        if not self._run_lock.acquire(blocking=False):
            return False
        self._run_source = source
        label = "自动定时跑步" if source == "auto" else "手动打卡"
        self._set_progress(active=True, phase="preparing", sent=0, total=0, percent=0, target_km=0.0, eta_s=0, source=source)

        def job():
            try:
                record, km = self._run_once()
                if record:
                    self._record_last_run(source, True, record_id=record, km=km)
                    self.log("%s完成 %s %.2f km" % (label, record, km))
                    if on_done:
                        on_done(record, km)
            except Exception as exc:
                self._capture_error(exc)
                self._record_last_run(source, False, error=str(exc))
                self.log("%s失败：%s" % (label, exc))
                if on_error:
                    on_error(exc)
            finally:
                self._reset_progress()
                self._run_source = "manual"
                self._run_lock.release()

        try:
            threading.Thread(target=job, daemon=True).start()
        except Exception:
            self._reset_progress()
            self._run_source = "manual"
            self._run_lock.release()
            raise
        return True

    def mark_done(self, record_id: str, km: float) -> None:
        state = self.state()
        state.setdefault("weeks", {}).setdefault(self.iso_week(), []).append({
            "date": dt.date.today().isoformat(),
            "time": dt.datetime.now().strftime("%H:%M:%S"),
            "record": str(record_id),
            "km": km,
        })
        self.save_state(state)

    # ------------------------------------------------------------ 前置检查
    def ready(self) -> Tuple[bool, Dict[str, Any]]:
        cfg = self.cfg()
        if cfg.get("password"):
            self._secrets.add(cfg["password"])
        if not (cfg.get("user") or "").strip() or not (cfg.get("password") or "").strip():
            self.log("还没配置账号：请先填写学号 / 密码 / 学校ID")
            return False, cfg
        return True, cfg

    def new_client(self, cfg: Dict[str, Any]) -> ApiClient:
        if cfg.get("_device_error"):
            raise RuntimeError(cfg["_device_error"])
        return ApiClient(
            base_url=cfg.get("base_url") or DEFAULT_BASE_URL,
            device_id=cfg.get("device_id") or "0123456789abcdef",
            device_name=cfg.get("device_name") or "Xiaomi(MI 9)",
            school_id=cfg.get("school_id"),
            app_version=cfg.get("app_version") or config_mod.APP_VERSION,
            sys_version=cfg.get("sys_edition") or "11",
            observer=self._request_event,
        )

    @staticmethod
    def session_key(cfg):
        return tuple(str(cfg.get(key) or "") for key in (
            "user", "password", "school_id", "school_name", "base_url", "device_id",
            "device_name", "login_type", "app_version", "sys_edition"))

    def make_client(self, cfg: Dict[str, Any], schools: Optional[list] = None) -> ApiClient:
        # Only retain a session in memory. A read failure never triggers automatic login.
        with self._session_lock:
            key = self.session_key(cfg)
            if self.auth_state == "expired":
                raise ApiError(401, "登录已失效，请点击重新登录并检查")
            if self._session is not None and key == self._session_key:
                self._diagnostic = {**self._diagnostic, "reused_session": True}
                self.log("复用本进程登录会话")
                return self._session
            self._diagnostic = {"phase": "login", "reused_session": False}
            self.auth_state = "checking"
            try:
                client = self._login_client(cfg, schools)
            except Exception as exc:
                self._capture_error(exc)
                raise
            finally:
                self._candidate = None
            self._session, self._session_key = client, key
            return client

    def _login_client(self, cfg: Dict[str, Any], schools: Optional[list] = None) -> ApiClient:
        client = self.new_client(cfg)
        self._candidate = client
        for key in ("user", "password", "device_id"):
            if cfg.get(key):
                self._secrets.add(str(cfg[key]))
        if cfg.get("password"):
            self._secrets.add(cfg["password"])
        school_id = str(cfg.get("school_id") or "")
        school_name = str(cfg.get("school_name") or "").strip()
        if not (school_id or school_name):
            raise RuntimeError("请填写学校ID或完整学校名称")
        client.select_school(schools if schools is not None else client.school_list(),
                             school_id=school_id, school_name=school_name)
        self.log("开始登录：已精确选择学校，设备配置来源 %s" % cfg.get("_device_source", "custom"))
        client.login(cfg.get("user", ""), cfg.get("password", ""),
                     client.school_id, cfg.get("login_type", "1"))
        self._secrets.add(client.token)
        self.log("已获取登录凭据，正在验证；服务端 %s" % safe_origin(client.base_url))
        return client

    # ------------------------------------------------------------ 任务
    def normalize_task(self, cfg: Dict[str, Any], raw: Any) -> Dict[str, Any]:
        """把任务列表/单个任务统一成执行所需字段；缺失则回落到配置。"""
        fixed = cfg.get("task") or {}
        if (fixed.get("ra_id") or "").strip():
            return {
                "ra_id": fixed["ra_id"],
                "ra_type": fixed.get("ra_type"),
                "ra_run_area": fixed.get("ra_run_area"),
                "is_morning": cfg.get("is_morning", "N"),
                "min_km": float(cfg.get("min_km") or 2.0),
                "max_km": float(cfg.get("max_km") or 3.0),
                "cadence_min": 120,
                "cadence_max": 200,
                "start_point": fixed.get("ra_is_start_point") or "N",
                "end_point": fixed.get("ra_is_end_point") or "N",
            }

        task = None
        if isinstance(raw, dict):
            for key in ("cralist", "list", "Cralist", "data"):
                value = raw.get(key)
                if isinstance(value, list) and value:
                    task = value[0]
                    break
            if task is None and raw.get("id"):
                task = raw
        elif isinstance(raw, list) and raw:
            task = raw[0]

        if not task:
            raise RuntimeError("任务结构未识别，请在配置的 task 段填写 ra_id / ra_type / ra_run_area")

        return {
            "ra_id": task.get("id"),
            "ra_type": task.get("raType"),
            "ra_run_area": task.get("raRunArea"),
            "is_morning": task.get("isMorning") or (raw.get("isMorning") if isinstance(raw, dict) else None)
                          or cfg.get("is_morning", "N"),
            "min_km": float(task.get("raSingleMileageMin") or 1.0),
            "max_km": float(task.get("raSingleMileageMax") or 5.0),
            "cadence_min": int(task.get("raCadenceMin") or 120),
            "cadence_max": int(task.get("raCadenceMax") or 200),
            "start_point": task.get("raIsStartPoint") or "N",
            "end_point": task.get("raIsEndPoint") or "N",
            "target_num": int((raw.get("raTargetNum") if isinstance(raw, dict) else None)
                              or task.get("raTargetNum") or 0),
            "checkpoint_task": {key: task.get(key) for key in TASK_FIELDS},
        }

    # ------------------------------------------------------------ 主流程
    def run_once(self, pace_log=None) -> Tuple[Optional[str], float]:
        """完成一次：开跑 -> 分段传点 -> 结束。返回 (记录ID, 公里数)。"""
        if not self._run_lock.acquire(blocking=False):
            self.log("已有跑步任务进行中")
            return None, 0.0
        try:
            self._set_progress(active=True, phase="preparing", sent=0, total=0, percent=0, target_km=0.0, eta_s=0, source=self._run_source)
            record, km = self._run_once()
            if record:
                self._record_last_run(self._run_source, True, record_id=record, km=km)
            return record, km
        except Exception as exc:
            self._capture_error(exc)
            self._record_last_run(self._run_source, False, error=str(exc))
            raise
        finally:
            self._reset_progress()
            self._run_lock.release()

    def _run_once(self) -> Tuple[Optional[str], float]:
        self._set_progress(active=True, phase="preparing", source=self._run_source)
        ok, cfg = self.ready()
        if not ok:
            return None, 0.0
        route = load_route(self.dir, cfg)
        self._set_progress(phase="login")
        client = self.make_client(cfg)
        self._set_progress(phase="task")
        fixed = cfg.get("task") or {}
        raw = client.running_task()
        task = self.normalize_task(cfg, None if fixed.get("ra_id") else raw)

        low = max(task["min_km"], float(cfg.get("min_km") or 2.0))
        high = min(task["max_km"], float(cfg.get("max_km") or 3.0))
        if low <= 0 or high < low:
            raise RuntimeError("配置里程与任务允许区间没有交集")
        if task["cadence_min"] > task["cadence_max"]:
            raise RuntimeError("任务步频区间无效")
        if any(task.get(k) in (None, "") for k in ("ra_id", "ra_type", "ra_run_area")):
            raise RuntimeError("任务缺少ID、类型或区域")
        target_km = min(high, max(low, round(random.uniform(low, high), 2))) if high > low else low
        pace = random.uniform(float(cfg.get("pace_min") or 360), float(cfg.get("pace_max") or 435))
        if pace <= 0:
            raise RuntimeError("配速必须大于零")

        checkpoint_task = task.get('checkpoint_task')
        if task['ra_type'] == 'T3' and not checkpoint_task:
            raise ValueError('固定任务缺少官方打卡点信息，停止开跑；请取消固定任务并读取学校任务')
        tracker = CheckpointTracker(checkpoint_task)
        if checkpoint_task:
            atomic_json(os.path.join(self.dir, 'checkpoint-task.json'), {
                'school_id': str(cfg.get('school_id') or ''),
                'school_name': cfg.get('school_name') or '', 'fetched_at': time.time(), 'task': checkpoint_task})
        points, _summary = track_mod.generate_route_track(
            route['geometry']['coordinates'], target_km, pace,
            cadence_spm=min(max(168, task['cadence_min']), task['cadence_max']), start_ts=0)
        tracker.update(points)
        tracker.require_coverage()
        if tracker.points:
            self.log('路线预检：本次所选打卡点 %d/%d，半径 %g 米；仅按采样点计算' %
                     (len(tracker.hits), len(tracker.points), tracker.radius))
        tracker.reset()

        self._set_progress(phase="starting", total=len(points), target_km=round(float(_summary["mileage"]), 2),
                           eta_s=int(_summary["times"] / 1000.0))
        self.log("开跑 raId=%s type=%s area=%s" % (task["ra_id"], task["ra_type"], task["ra_run_area"]))
        start = client.start_run(task["ra_id"], task["ra_run_area"], task["ra_type"],
                                 task.get("is_morning", "N"))
        record_id = (start or {}).get("id") if isinstance(start, dict) else None
        if not record_id:
            raise RuntimeError("start 未返回记录 id")
        if start.get("canSport") == "N":
            raise ApiError(200, start.get("warnContent") or "服务端不允许本次跑步")
        if not start.get("recordStartTime"):
            raise RuntimeError("start 未返回 recordStartTime，停止上传")
        self.log("记录 %s" % record_id)
        started = time.monotonic()
        wall_started = time.time()
        for point in points:
            point['ts'] = str(int(wall_started) + int(point['runTime']/1000))
        self.log("校区 %s / 单圈 %.1f 米 / WGS84 路线" %
                 (route["properties"]["campus"], route["properties"]["lap_m"]))
        self.log("轨迹 %d 点 / %.2f km / %.1f 分钟" %
                 (len(points), _summary["mileage"], _summary["times"] / 60000.0))

        chunk = max(2, int(cfg.get("chunk") or 30))
        realtime = bool(cfg.get("realtime", True))
        school_id = str(client.school_id or cfg.get("school_id") or "")
        total_duration_s = points[-1]["runTime"] / 1000.0
        self._set_progress(phase="running", sent=0, total=len(points), percent=1,
                           target_km=round(float(_summary["mileage"]), 2),
                           eta_s=int(total_duration_s) if realtime else 0)
        sent = 0
        while sent < len(points):
            part = points[sent:sent + chunk]
            if realtime:
                target_elapsed = part[-1]["runTime"] / 1000.0
                while True:
                    elapsed = max(time.monotonic() - started, time.time() - wall_started)
                    if elapsed - target_elapsed > 60:
                        raise RuntimeError('运行中断超过 60 秒，已停止补传且不计本机完成；请开启后台保活并忽略电池优化，查看官方记录后再手动处理')
                    self._set_progress(eta_s=max(0, int(total_duration_s - elapsed)))
                    remaining = target_elapsed - elapsed
                    if remaining <= 0:
                        break
                    time.sleep(min(remaining, 15))
            payload = track_mod.build_points_payload(
                cfg.get("user", ""), school_id, str(record_id), part,
                track_mod.segment_summary(part), coordinate_system="WGS84")
            client.send_points(payload)
            if realtime and max(time.monotonic()-started, time.time()-wall_started) - target_elapsed > 60:
                raise RuntimeError('上传响应延迟超过 60 秒，已停止后续补传且不计本机完成；请先查看官方记录')
            tracker.update(part)  # Only acknowledged uploads contribute to the report.
            uploaded = sent + len(part)
            elapsed_now = max(time.monotonic() - started, time.time() - wall_started)
            self._set_progress(
                phase="running",
                sent=uploaded,
                total=len(points),
                percent=min(99, max(1, int(round(uploaded / float(len(points)) * 100)))),
                eta_s=max(0, int(total_duration_s - elapsed_now)) if realtime else 0,
            )
            self.log("上传点位 %d/%d" % (uploaded, len(points)))
            if uploaded == len(points):
                break
            sent += len(part) - 1       # 相邻分段共享边界点，统计不漏间隔

        self._set_progress(phase="finishing", sent=len(points), total=len(points), percent=99, eta_s=0)

        duration = int(points[-1]["runTime"] / 1000)
        finish_payload = {
            "id": str(record_id),
            "raId": str(task["ra_id"]),
            "raType": str(task["ra_type"]),
            "raRunArea": str(task["ra_run_area"]),
            "recordMileage": "%.2f" % _summary["mileage"],
            "duration": str(duration),
            "recordStartTime": start["recordStartTime"],
            "recodeCadence": str(int(_summary["stepNumber"] / (duration / 60.0))),
            "recodePace": "%.2f" % (duration / 60.0 / _summary["mileage"]),
            "deviceName": cfg.get("device_name") or "Xiaomi(MI 9)",
            "sysEdition": "Android_" + (cfg.get("sys_edition") or "11"),
            "appEdition": client.app_version,
            "raIsStartPoint": ('Y' if tracker.hits else 'N') if tracker.points else task["start_point"],
            "raIsEndPoint": ('Y' if tracker.hits else 'N') if tracker.points else task["end_point"],
            "recodeDislikes": str(len(tracker.hits)),
            "manageList": tracker.report(),
        }
        tracker.require_coverage()
        if tracker.points:
            self.log('已上传采样点覆盖 %d/%d 打卡点，提交经过明细；官方审核结果另行确认' %
                     (len(tracker.hits), len(tracker.points)))
        client.finish_run(finish_payload)
        self.log("结束成功")
        self.mark_done(record_id, _summary["mileage"])
        return str(record_id), _summary["mileage"]

    # ------------------------------------------------------------ 探测
    def submit_probe(self, reauth=False) -> bool:
        if not self._run_lock.acquire(blocking=False):
            return False
        self._checking = True
        def job():
            try:
                self._execute_probe(reauth)
            finally:
                self._checking = False
                self._run_lock.release()
        try:
            threading.Thread(target=job, daemon=True).start()
        except Exception:
            self._checking = False
            self._run_lock.release()
            raise
        return True

    def probe(self, reauth=False) -> bool:
        if not self._run_lock.acquire(blocking=False):
            self.log("已有运行或检查进行中")
            return False
        self._checking = True
        try:
            return self._execute_probe(reauth)
        finally:
            self._checking = False
            self._run_lock.release()

    def _execute_probe(self, reauth):
        try:
            self._diagnostic = {"phase": "school_catalog", "reused_session": False}
            if reauth:
                with self._session_lock:
                    if self._session is not None:
                        self._session.token = ""
                    self._session = self._session_key = None
                    self.auth_state = "not_logged_in"
                self.log("用户主动重新登录并检查；可能使官方旧会话失效")
            elif self.auth_state == "expired":
                raise ApiError(401, "登录已失效，请点击重新登录并检查")
            return self._probe()
        except Exception as exc:
            self._capture_error(exc)
            self.log("检查失败：%s" % exc)
            return False

    def _probe(self) -> bool:
        """只读联调：学校目录、登录、任务与记录；不调用跑步写入接口。"""
        cfg = self.cfg()
        schools = self.new_client(cfg).school_list()
        self.dump("schools.json", schools)
        self.log("学校目录成功，共 %d 项（此步骤不代表登录成功）" % len(schools))
        ok, cfg = self.ready()
        if not ok:
            self.auth_state = "not_logged_in"
            return False
        client = self.make_client(cfg, schools=schools)
        for path in RUN_PROBE_PATHS:
            data = client.call(path, {})
            self.log("OK   %-26s 返回 %s" % (path, type(data).__name__))
        self.dump("login.json", {"base_url": client.base_url, "school_id": client.school_id,
                                 "authenticated": self.auth_state == "ready"})
        self.log("只读检查完成，未启动跑步")
        return True
