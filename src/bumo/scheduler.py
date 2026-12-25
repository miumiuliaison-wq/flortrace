# -*- coding: utf-8 -*-
"""每周频次与时间段随机触发调度。

纯决策与计划落盘逻辑，不睡眠、不起线程——由宿主（安卓本地服务 / 桌面面板）驱动，
这样规则可完整单测，重启后也能复用当天的随机触发时刻。
"""
from __future__ import annotations

import datetime as dt
import random
from typing import Any, Dict, List, Optional, Tuple

from .engine import RunEngine
from .config import DEFAULT_CONFIG

# tick() / evaluate() 返回值
RAN = "ran"
WEEK_FULL = "week-full"
TODAY_DONE = "today-done"
WEEKEND_SKIP = "weekend-skip"
DAY_SKIP = "day-skip"
OUTSIDE_WINDOW = "outside-window"
WAITING_RANDOM = "waiting-random"
WINDOW_PASSED = "window-passed"
NO_CREDENTIALS = "no-credentials"
ROUTE_MISSING = "route-missing"
AUTH_EXPIRED = "auth-expired"
AUTO_PAUSED = "auto-paused"

WEEKDAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

MESSAGES = {
    WEEK_FULL: "本周已满额，自动待机等下周",
    TODAY_DONE: "今天已完成，等下一个计划日",
    WEEKEND_SKIP: "周末跳过",
    DAY_SKIP: "今日不在执行星期内",
    OUTSIDE_WINDOW: "不在时间窗内，等待",
    WAITING_RANDOM: "等待今日随机触发时间",
    WINDOW_PASSED: "今日时间段已过，等待下一个计划日",
    NO_CREDENTIALS: "还没配置账号",
    ROUTE_MISSING: "尚未保存当前学校的有效路线",
    AUTH_EXPIRED: "登录已失效，自动定时已暂停，请重新登录并检查",
    AUTO_PAUSED: "上次自动运行异常已暂停",
}


def _clock_to_seconds(clock: str) -> int:
    parts = str(clock or "00:00").strip().split(":")
    hour = int(parts[0])
    minute = int(parts[1]) if len(parts) > 1 else 0
    second = int(parts[2]) if len(parts) > 2 else 0
    return hour * 3600 + minute * 60 + second


def _seconds_to_clock(total_seconds: int) -> str:
    clamped = max(0, min(23 * 3600 + 59 * 60 + 59, int(total_seconds)))
    hour = clamped // 3600
    minute = (clamped % 3600) // 60
    second = clamped % 60
    return "%02d:%02d:%02d" % (hour, minute, second)


class WeeklyScheduler:
    """决定"现在该不该跑一次"，并管理每日时间段内的随机计划时间。"""

    def __init__(self, engine: RunEngine):
        self.engine = engine

    @staticmethod
    def active_days(cfg: Dict[str, Any]) -> List[int]:
        raw_days = cfg.get("schedule_days")
        if isinstance(raw_days, (list, tuple)) and raw_days:
            days = sorted({int(day) for day in raw_days if 0 <= int(day) <= 6})
            if days:
                return days
        if not cfg.get("allow_weekend", DEFAULT_CONFIG["allow_weekend"]):
            return [0, 1, 2, 3, 4]
        return [0, 1, 2, 3, 4, 5, 6]

    @staticmethod
    def window_pair(cfg: Dict[str, Any]) -> List[str]:
        window = cfg.get("time_window") or DEFAULT_CONFIG["time_window"]
        if isinstance(window, (list, tuple)) and len(window) == 2:
            return [str(window[0]), str(window[1])]
        return list(DEFAULT_CONFIG["time_window"])

    def in_window(self, cfg: Dict[str, Any], now: Optional[dt.datetime] = None) -> bool:
        window = self.window_pair(cfg)
        clock = (now or dt.datetime.now()).strftime("%H:%M")
        return window[0] <= clock <= window[1]

    def next_eligible_day_label(self, cfg: Dict[str, Any], now: dt.datetime, week_full: bool = False) -> str:
        days = set(self.active_days(cfg))
        window = self.window_pair(cfg)
        today = now.date()
        start_offset = 7 - today.weekday() if week_full else 1
        for offset in range(start_offset, start_offset + 14):
            candidate = today + dt.timedelta(days=offset)
            if candidate.weekday() in days:
                if offset == 1:
                    day_text = "明日"
                elif offset == 2:
                    day_text = "后天"
                else:
                    day_text = "%s(%s)" % (WEEKDAY_NAMES[candidate.weekday()], candidate.strftime("%m-%d"))
                return "%s %s–%s 随机" % (day_text, window[0], window[1])
        return "待设置执行星期"

    def ensure_daily_plan(
        self,
        cfg: Dict[str, Any],
        now: Optional[dt.datetime] = None,
        force_reroll: bool = False,
        persist: bool = True,
    ) -> Dict[str, Any]:
        """为今天生成（或复用）一个落在时间窗内的随机触发时刻。"""
        now = now or dt.datetime.now()
        today = now.date().isoformat()
        window = self.window_pair(cfg)
        win_sig = "%s-%s" % (window[0], window[1])
        state = self.engine.state()
        existing = state.get("schedule_plan")
        if (
            not force_reroll
            and isinstance(existing, dict)
            and existing.get("date") == today
            and existing.get("window") == win_sig
            and isinstance(existing.get("trigger_time"), str)
        ):
            return dict(existing)

        start_s = _clock_to_seconds(window[0])
        end_s = _clock_to_seconds(window[1])
        now_s = now.hour * 3600 + now.minute * 60 + now.second
        if now_s > end_s:
            plan = {
                "date": today,
                "window": win_sig,
                "trigger_time": "",
                "triggered": False,
                "expired": True,
            }
        else:
            effective_start = start_s if now_s < start_s else min(end_s, now_s + 5)
            chosen_s = random.randint(effective_start, end_s) if end_s > effective_start else end_s
            plan = {
                "date": today,
                "window": win_sig,
                "trigger_time": _seconds_to_clock(chosen_s),
                "triggered": False,
                "expired": False,
            }
        if persist:
            state["schedule_plan"] = plan
            self.engine.save_state(state)
        return plan

    def mark_plan_triggered(self, now: Optional[dt.datetime] = None) -> None:
        now = now or dt.datetime.now()
        state = self.engine.state()
        plan = state.get("schedule_plan")
        if isinstance(plan, dict) and plan.get("date") == now.date().isoformat():
            plan["triggered"] = True
            plan["triggered_at"] = now.strftime("%H:%M:%S")
            state["schedule_plan"] = plan
            self.engine.save_state(state)

    def evaluate_scheduled(
        self,
        cfg: Dict[str, Any],
        now: Optional[dt.datetime] = None,
        route_ready: bool = True,
        auth_state: str = "not_logged_in",
        paused_error: str = "",
        persist_plan: bool = False,
    ) -> Dict[str, Any]:
        """完整评估定时随机触发状态，返回结构化结果供调度器、API 与通知栏共用。"""
        now = now or dt.datetime.now()
        window = self.window_pair(cfg)
        days = self.active_days(cfg)
        target = int(cfg.get("per_week") or DEFAULT_CONFIG["per_week"])
        state = self.engine.state()
        done = self.engine.week_count(state)
        base = {
            "status": WAITING_RANDOM,
            "should_run": False,
            "message": "",
            "planned_time": "",
            "planned_time_full": "",
            "seconds_until_trigger": None,
            "next_run_label": "",
            "window": window,
            "days": days,
            "per_week": target,
            "done": done,
            "paused_error": paused_error,
        }

        if auth_state == "expired":
            return {**base, "status": AUTH_EXPIRED, "message": MESSAGES[AUTH_EXPIRED], "next_run_label": "需重新登录"}
        if paused_error:
            return {**base, "status": AUTO_PAUSED, "message": "上次自动运行异常已暂停：%s" % paused_error, "next_run_label": "已暂停，需确认恢复"}
        if not (cfg.get("user") or "").strip() or not (cfg.get("password") or "").strip():
            return {**base, "status": NO_CREDENTIALS, "message": MESSAGES[NO_CREDENTIALS], "next_run_label": "待填写账号"}
        if not route_ready:
            return {**base, "status": ROUTE_MISSING, "message": MESSAGES[ROUTE_MISSING], "next_run_label": "待保存路线"}
        if done >= target:
            next_label = self.next_eligible_day_label(cfg, now, week_full=True)
            return {**base, "status": WEEK_FULL, "message": "本周已完成 %d/%d 天，下周自动继续" % (done, target), "next_run_label": next_label}
        if self.engine.done_today(state):
            next_label = self.next_eligible_day_label(cfg, now, week_full=(done >= target))
            return {**base, "status": TODAY_DONE, "message": MESSAGES[TODAY_DONE], "next_run_label": next_label}

        weekday = now.weekday()
        if weekday not in days:
            code = WEEKEND_SKIP if weekday >= 5 and days == [0, 1, 2, 3, 4] else DAY_SKIP
            next_label = self.next_eligible_day_label(cfg, now)
            return {**base, "status": code, "message": MESSAGES[code], "next_run_label": next_label}

        end_s = _clock_to_seconds(window[1])
        now_s = now.hour * 3600 + now.minute * 60 + now.second
        if now_s > end_s:
            next_label = self.next_eligible_day_label(cfg, now)
            return {**base, "status": WINDOW_PASSED, "message": MESSAGES[WINDOW_PASSED], "next_run_label": next_label}

        plan = self.ensure_daily_plan(cfg, now=now, persist=persist_plan)
        trigger_full = plan.get("trigger_time") or ""
        if not trigger_full:
            next_label = self.next_eligible_day_label(cfg, now)
            return {**base, "status": WINDOW_PASSED, "message": MESSAGES[WINDOW_PASSED], "next_run_label": next_label}

        trigger_s = _clock_to_seconds(trigger_full)
        trigger_hhmm = trigger_full[:5]
        if plan.get("triggered"):
            next_label = self.next_eligible_day_label(cfg, now)
            return {
                **base,
                "status": WAITING_RANDOM,
                "message": "今日计划 %s 已触发" % trigger_hhmm,
                "planned_time": trigger_hhmm,
                "planned_time_full": trigger_full,
                "next_run_label": next_label,
            }

        if now_s < trigger_s:
            delta = trigger_s - now_s
            return {
                **base,
                "status": WAITING_RANDOM,
                "message": "今日计划 %s 自动开跑（%s–%s 内随机）" % (trigger_hhmm, window[0], window[1]),
                "planned_time": trigger_hhmm,
                "planned_time_full": trigger_full,
                "seconds_until_trigger": delta,
                "next_run_label": "今日 %s" % trigger_hhmm,
            }

        return {
            **base,
            "status": RAN,
            "should_run": True,
            "message": "已到今日随机时间 %s，开始自动跑步" % trigger_hhmm,
            "planned_time": trigger_hhmm,
            "planned_time_full": trigger_full,
            "seconds_until_trigger": 0,
            "next_run_label": "即将开始 (%s)" % trigger_hhmm,
        }

    def evaluate(self, cfg: Dict[str, Any], now: Optional[dt.datetime] = None) -> Tuple[str, str]:
        """兼容旧版简单窗口评估接口，返回 (状态, 说明)。"""
        if not (cfg.get("user") or "").strip() or not (cfg.get("password") or "").strip():
            return NO_CREDENTIALS, MESSAGES[NO_CREDENTIALS]

        state = self.engine.state()
        now = now or dt.datetime.now()
        target = int(cfg.get("per_week") or DEFAULT_CONFIG["per_week"])
        done = self.engine.week_count(state)
        if done >= target:
            return WEEK_FULL, "本周已完成 %d/%d，停止自动打卡" % (done, target)
        if self.engine.done_today(state):
            return TODAY_DONE, MESSAGES[TODAY_DONE]
        if not cfg.get("allow_weekend", DEFAULT_CONFIG["allow_weekend"]) and now.weekday() >= 5:
            return WEEKEND_SKIP, MESSAGES[WEEKEND_SKIP]
        if not self.in_window(cfg, now):
            return OUTSIDE_WINDOW, MESSAGES[OUTSIDE_WINDOW]
        return RAN, "开始打卡"

    def tick(self) -> str:
        """执行一轮：该跑就跑，返回状态。"""
        status, message = self.evaluate(self.engine.cfg())
        if status != RAN:
            self.engine.log(message)
            return status
        self.engine.log(message)
        record_id, km = self.engine.run_once()
        if record_id:
            self.engine.log("完成 %s %.2f km" % (record_id, km))
        return RAN
