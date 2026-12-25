# -*- coding: utf-8 -*-
"""每周频次调度。

纯决策逻辑，不睡眠、不起线程——由宿主（桌面面板 / 安卓服务）驱动，
这样同一份规则可以在两种外壳里复用，也好写测试。
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, Tuple

from .engine import RunEngine
from .config import DEFAULT_CONFIG

# tick() 返回值
RAN = "ran"
WEEK_FULL = "week-full"
TODAY_DONE = "today-done"
WEEKEND_SKIP = "weekend-skip"
OUTSIDE_WINDOW = "outside-window"
NO_CREDENTIALS = "no-credentials"

MESSAGES = {
    WEEK_FULL: "本周已满额，自动停止",
    TODAY_DONE: "今天已打卡，等明天",
    WEEKEND_SKIP: "周末跳过",
    OUTSIDE_WINDOW: "不在时间窗内，等待",
    NO_CREDENTIALS: "还没配置账号",
}


class WeeklyScheduler:
    """决定"现在该不该跑一次"。"""

    def __init__(self, engine: RunEngine):
        self.engine = engine

    def in_window(self, cfg: Dict, now: dt.datetime = None) -> bool:
        window = cfg.get("time_window") or ["06:30", "22:00"]
        clock = (now or dt.datetime.now()).strftime("%H:%M")
        return window[0] <= clock <= window[1]

    def evaluate(self, cfg: Dict, now: dt.datetime = None) -> Tuple[str, str]:
        """返回 (状态, 说明)，状态见模块常量。"""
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
