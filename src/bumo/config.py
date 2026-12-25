# -*- coding: utf-8 -*-
"""配置模型：默认值、合并、读写。

全项目只有这一处定义默认配置，桌面端、安卓端、CLI 共用。
"""
from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict

from .client import DEFAULT_BASE_URL
from .crypto import APP_VERSION

OSM_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
IMAGERY_TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}?blankTile=false"

DEFAULT_CONFIG: Dict[str, Any] = {
    # ---- 账号 ----
    "user": "",                 # 学号 / 手机号
    "password": "",
    "school_id": "100",
    "school_name": "合肥工业大学",
    "login_type": "1",
    "relation_type": "1",       # 学生=1

    # ---- 服务端 ----
    "base_url": DEFAULT_BASE_URL,
    "update_url": "",           # 版本 JSON 地址，可空
    "map_tile_url": IMAGERY_TILE_URL,
    "map_road_tile_url": OSM_TILE_URL,
    "map_native_zoom": 19,
    "map_search_url": "https://nominatim.openstreetmap.org/search",

    # ---- 设备指纹（建议与常用真机一致且固定）----
    "device_id": "0123456789abcdef",
    "device_name": "Xiaomi(MI 9)",
    "sys_edition": "11",
    "app_version": APP_VERSION,

    # ---- 一次跑步的目标区间 ----
    "min_km": 2.0,
    "max_km": 3.0,
    "pace_min": 360,            # 秒/公里，360 = 6'00"
    "pace_max": 435,
    "radius_m": 90,             # 操场半径
    "center": {"lat": 30.2741, "lng": 120.1551},
    "chunk": 30,                # 每次上传的点数
    "realtime": True,           # 按真实时间轴节流

    # ---- 调度 ----
    "per_week": 7,
    "allow_weekend": True,
    "time_window": ["06:30", "22:00"],
    "is_morning": "N",

    # ---- 任务固定值（自动识别不到时手填）----
    "task": {"ra_id": "", "ra_type": "", "ra_run_area": ""},
}

# 面板 / 设置页展示的字段顺序
FORM_FIELDS = [
    ("user", "学号/手机号"),
    ("password", "密码"),
    ("school_id", "学校ID"),
    ("school_name", "学校名称（精确匹配，可空）"),
    ("device_id", "设备标识"),
    ("device_name", "设备名"),
    ("base_url", "接口基址"),
    ("lat", "旧中心纬度（以地图路线为准）"),
    ("lng", "旧中心经度（以地图路线为准）"),
    ("min_km", "最小里程(km)"),
    ("max_km", "最大里程(km)"),
    ("pace_min", "最快配速(秒/km)"),
    ("pace_max", "最慢配速(秒/km)"),
    ("ra_id", "任务id(可空)"),
    ("ra_type", "任务类型(可空)"),
    ("ra_area", "任务区域(可空)"),
    ("update_url", "更新地址(可空)"),
    ("map_tile_url", "卫星影像地址"),
    ("map_road_tile_url", "道路底图地址"),
]

# 表单扁平键 -> 配置里嵌套的位置
NESTED_KEYS = {
    "lat": ("center", "lat"),
    "lng": ("center", "lng"),
    "ra_id": ("task", "ra_id"),
    "ra_type": ("task", "ra_type"),
    "ra_area": ("task", "ra_run_area"),
}

NUMERIC_KEYS = ("min_km", "max_km", "pace_min", "pace_max")
INT_KEYS = ("per_week",)


def default_config() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_CONFIG)


def load(path: str) -> Dict[str, Any]:
    """读配置并与默认值合并；文件缺失/损坏时返回默认值。"""
    cfg = default_config()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh) or {}
        if isinstance(data, dict):
            sid = str(data.get("school_id") or "").strip()
            school = str(data.get("school_name") or "").strip()
            if not sid and not school or sid == "100" and not school or school == "合肥工业大学" and not sid:
                data["school_id"], data["school_name"] = "100", "合肥工业大学"
            if data.get("map_tile_url") == OSM_TILE_URL and "map_road_tile_url" not in data:
                data["map_tile_url"] = IMAGERY_TILE_URL
                data["map_road_tile_url"] = OSM_TILE_URL
            if str(data.get("base_url", "")).rstrip("/") == "http://sports.aiyyd.com:9001/api":
                data["base_url"] = DEFAULT_BASE_URL
            if data.get("app_version") == "3.6.2":
                data["app_version"] = APP_VERSION
                data["allow_weekend"] = True
                if data.get("per_week") == 5:
                    data["per_week"] = 7
            cfg.update(data)
    except (OSError, ValueError):
        pass
    return cfg


def save(path: str, cfg: Dict[str, Any]) -> None:
    from .routes import atomic_json
    atomic_json(path, cfg)


def apply_form(cfg: Dict[str, Any], form: Dict[str, str]) -> Dict[str, Any]:
    """把设置页的扁平表单合并进配置。"""
    out = copy.deepcopy(cfg)
    for key, value in form.items():
        value = (value or "").strip() if isinstance(value, str) else value
        if key in NESTED_KEYS:
            section, field = NESTED_KEYS[key]
            out.setdefault(section, {})[field] = float(value or 0) if field in ("lat", "lng") else value
        elif key == "time_window":
            if isinstance(value, str):
                start, _, end = value.partition("-")
                out["time_window"] = [start.strip() or "06:30", end.strip() or "22:00"]
            elif isinstance(value, (list, tuple)) and len(value) == 2:
                out["time_window"] = [str(value[0]), str(value[1])]
        elif key in NUMERIC_KEYS:
            out[key] = float(value or 0)
        elif key in INT_KEYS:
            out[key] = int(float(value or DEFAULT_CONFIG[key]))
        else:
            out[key] = value
    return out


def flatten(cfg: Dict[str, Any]) -> Dict[str, str]:
    """配置 -> 表单值（设置页回显用）。"""
    flat = {}
    for key, _label in FORM_FIELDS:
        if key in NESTED_KEYS:
            section, field = NESTED_KEYS[key]
            flat[key] = str((cfg.get(section) or {}).get(field, ""))
        elif key == "time_window":
            win = cfg.get("time_window") or ["06:30", "22:00"]
            flat[key] = "%s-%s" % (win[0], win[1])
        else:
            value = cfg.get(key, "")
            flat[key] = "" if value is None else str(value)
    return flat
