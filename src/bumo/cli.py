# -*- coding: utf-8 -*-
"""命令行入口。

    python -m bumo.cli status      # 本周进度
    python -m bumo.cli once        # 立刻跑一次
    python -m bumo.cli week        # 旧入口，仅提示手动运行
    python -m bumo.cli probe       # 联调：学校列表 + 登录 + 接口试探
    python -m bumo.cli config      # 打印配置路径与当前值
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import APP_NAME, __version__, config as config_mod
from .engine import RunEngine


def default_base() -> str:
    return os.environ.get("BUMO_HOME") or os.path.abspath(os.getcwd())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bumo", description="%s 命令行" % APP_NAME)
    parser.add_argument("--home", default=None, help="数据目录（默认当前目录或 BUMO_HOME）")
    parser.add_argument("--version", action="version", version="%s %s" % (APP_NAME, __version__))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="查看本周进度")
    sub.add_parser("once", help="立刻执行一次")
    sub.add_parser("week", help="旧入口：请改用 once")
    probe = sub.add_parser("probe", help="只读检查")
    probe.add_argument("--reauth", action="store_true", help="明确重新登录并检查，可能使官方旧会话失效")
    sub.add_parser("config", help="打印配置")
    sub.add_parser("map", help="在本机浏览器打开地图初版，不恢复自动调度")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    base = args.home or default_base()
    engine = RunEngine(base, logger=lambda line: print(line, flush=True))

    if args.command == "map":
        import threading
        import webbrowser
        from .server import start_map_server
        httpd = start_map_server(engine, map_only=False)
        url = "http://127.0.0.1:%d/map" % httpd.server_address[1]
        print("地图预览：%s（关闭此窗口或按 Ctrl+C 退出）" % url, flush=True)
        webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.shutdown()
            httpd.server_close()
        return 0

    if args.command == "status":
        state = engine.state()
        cfg = engine.cfg()
        print("目录：%s" % base)
        print("本周：%s  已完成 %d 天　今天%s" % (
            engine.iso_week(), engine.week_count(state),
            "已打卡" if engine.done_today(state) else "未打卡"))
        return 0

    if args.command == "once":
        record_id, km = engine.run_once()
        if record_id:
            print("完成 %s %.2f km" % (record_id, km))
            return 0
        print("未执行，检查日志")
        return 1

    if args.command == "week":
        print("已改为手动模式，请使用 once；未启动任务")
        return 1

    if args.command == "probe":
        return 0 if engine.probe(reauth=args.reauth) else 1

    if args.command == "config":
        print("配置：%s" % engine.config_path)
        cfg = engine.cfg()
        if cfg.get("password"):
            cfg["password"] = "********"
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
