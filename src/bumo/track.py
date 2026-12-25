# -*- coding: utf-8 -*-
"""轨迹生成与分段统计。

输出结构与上行报文字段一一对应：

    每个点  point="经度,纬度" / speed / runStatus / runTime(ms) / runStep /
            runMileage(km) / isFence / isMock / ts(秒)
    每段    mileage / times(ms) / stepNumber / speeds / runSteps / strides

生成策略：沿椭圆环形折线按 ``速度×采样间隔`` 逐步推进，叠加米级抖动，
保证里程、时间、步数三者单调且相互自洽。
"""
from __future__ import annotations

import math
import random
import time
from typing import Dict, List, Tuple

EARTH_RADIUS_M = 6371008.8
METERS_PER_DEGREE = 111320.0


def haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """两点球面距离（米）。"""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def offset(lat: float, lng: float, north_m: float, east_m: float) -> Tuple[float, float]:
    """以米为单位偏移坐标。"""
    return (lat + north_m / METERS_PER_DEGREE,
            lng + east_m / (METERS_PER_DEGREE * math.cos(math.radians(lat))))


def stadium_loop(center_lat: float, center_lng: float, radius_m: float,
                 segments: int = 240) -> List[Tuple[float, float]]:
    """近似操场跑道的闭合折线。"""
    points = []
    for index in range(segments):
        theta = 2 * math.pi * index / segments
        points.append(offset(center_lat, center_lng,
                             radius_m * 1.35 * math.cos(theta),
                             radius_m * math.sin(theta)))
    points.append(points[0])
    return points


def walk_loop(loop: List[Tuple[float, float]], total_m: float,
              step_m: float) -> List[Tuple[float, float, float]]:
    """沿闭合折线连续走 ``total_m`` 米，返回 (lat, lng, 累计里程)。"""
    if total_m <= 0 or step_m <= 0:
        raise ValueError("里程与采样步长必须大于零")
    walked_points = []
    index = 0
    edge_offset = 0.0
    walked = 0.0
    while walked < total_m:
        step = min(step_m, total_m - walked)
        remaining = step
        while remaining > 1e-9:
            a, b = loop[index], loop[(index + 1) % len(loop)]
            segment = haversine(a[0], a[1], b[0], b[1])
            available = segment - edge_offset
            if available <= remaining:
                remaining -= max(0, available)
                index = (index + 1) % len(loop)
                edge_offset = 0.0
            else:
                edge_offset += remaining
                remaining = 0.0
        walked = min(total_m, walked + step)
        a, b = loop[index], loop[(index + 1) % len(loop)]
        segment = haversine(a[0], a[1], b[0], b[1])
        ratio = edge_offset / segment if segment else 0.0
        walked_points.append((a[0] + (b[0] - a[0]) * ratio,
                              a[1] + (b[1] - a[1]) * ratio, walked))
    return walked_points


def generate_track(center_lat: float, center_lng: float, target_km: float,
                   pace_sec_per_km: float, radius_m: float = 90.0,
                   cadence_spm: int = 168, interval_s: float = 6.0,
                   start_ts: int = None) -> Tuple[List[dict], Dict[str, float]]:
    """生成一次跑步的点列表与汇总。

    :param pace_sec_per_km: 配速（秒/公里），400 ≈ 6'40"
    :param cadence_spm: 步频（步/分钟）
    :param interval_s: 采样间隔（秒）
    """
    start_ts = int(start_ts if start_ts is not None else time.time())
    if target_km <= 0 or pace_sec_per_km <= 0 or radius_m <= 0 or interval_s <= 0:
        raise ValueError("里程、配速、半径与采样间隔必须大于零")
    speed = 1000.0 / pace_sec_per_km
    step_m = speed * interval_s
    total_m = target_km * 1000.0

    loop = stadium_loop(center_lat, center_lng, radius_m)
    samples = walk_loop(loop, total_m, step_m)

    points: List[dict] = [{
        "point": "%.6f,%.6f" % (loop[0][1], loop[0][0]),
        "speed": "%.2f" % speed, "runStatus": "1", "runTime": 0,
        "isFence": "0", "runStep": 0, "runMileage": 0.0,
        "isMock": False, "ts": str(start_ts),
    }]
    elapsed = 0.0
    steps = 0
    previous_m = 0.0
    for lat, lng, walked in samples:
        lat += random.uniform(-2.0e-5, 2.0e-5)
        lng += random.uniform(-2.0e-5, 2.0e-5)
        distance_m = walked - previous_m
        dt = distance_m / speed * random.uniform(0.96, 1.05)
        elapsed += dt
        steps += int(round(cadence_spm / 60.0 * dt))
        previous_m = walked
        points.append({
            "point": "%.6f,%.6f" % (lng, lat),      # 经度在前
            "speed": "%.2f" % (distance_m / dt),
            "runStatus": "1",                        # 1=跑动 2=暂停
            "runTime": int(elapsed * 1000),
            "isFence": "0",
            "runStep": steps,
            "runMileage": round(walked / 1000.0, 4),
            "isMock": False,
            "ts": str(start_ts + int(elapsed)),
        })

    distance_km = points[-1]["runMileage"]
    duration_ms = points[-1]["runTime"]
    summary = {
        "mileage": distance_km,
        "times": duration_ms,
        "stepNumber": steps,
        "speeds": round(duration_ms / 1000.0 / distance_km, 4) if distance_km else 0,
        "runSteps": round(steps / (duration_ms / 1000.0), 4) if duration_ms else 0,
        "strides": round(distance_km / steps, 6) if steps else 0,
    }
    return points, summary


def segment_summary(points: List[dict]) -> Dict[str, float]:
    """一段点的汇总（末点减首点，与服务端统计口径一致）。"""
    first, last = points[0], points[-1]
    mileage = round(last["runMileage"] - first["runMileage"], 4)
    times = last["runTime"] - first["runTime"]
    steps = last["runStep"] - first["runStep"]
    return {
        "mileage": mileage,
        "times": times,
        "stepNumber": steps,
        "speeds": round(times / 1000.0 / mileage, 4) if mileage else 0,
        "runSteps": round(steps / (times / 1000.0), 4) if times else 0,
        "strides": round(mileage / steps, 6) if steps else 0,
    }


def generate_route_track(coordinates, target_km, pace_sec_per_km, cadence_spm=168,
                         interval_s=6.0, start_ts=None):
    """Sample a WGS84 user loop, preserving corners and exact total distance."""
    from .routes import sample_loop, validate_coordinates
    if not all(math.isfinite(n) and n > 0 for n in (target_km, pace_sec_per_km, interval_s, cadence_spm)):
        raise ValueError("里程、配速、采样间隔与步频必须大于零")
    coords, _ = validate_coordinates(coordinates)
    samples = sample_loop(coords, target_km*1000, 1000/pace_sec_per_km*interval_s)
    start_ts = int(time.time() if start_ts is None else start_ts)
    points = []
    for lat, lng, walked in samples:
        elapsed = walked/1000*pace_sec_per_km
        points.append({"point": "%.8f,%.8f" % (lng, lat), "speed": "%.2f" % (1000/pace_sec_per_km),
                       "runStatus": "1", "runTime": int(round(elapsed*1000)), "runMileage": walked/1000,
                       "runStep": int(round(cadence_spm/60*elapsed)), "isFence": "0",
                       "isMock": False, "ts": str(start_ts+int(elapsed))})
    return points, segment_summary(points)


def build_points_payload(user_name: str, school_id: str, record_id: str,
                         points: List[dict], summary: Dict[str, float], coordinate_system="GCJ02") -> dict:
    """内部公里/毫秒转成 3.6.7 UpPointsModel 的米/秒，不改动内部轨迹。"""
    wire_points = []
    for point in points:
        wire = dict(point)
        if coordinate_system == "WGS84":
            from .coordinates import wgs84_to_gcj02
            lng, lat = wgs84_to_gcj02(*map(float, point["point"].split(",")))
            wire["point"] = "%.8f,%.8f" % (lng, lat)
        elif coordinate_system != "GCJ02":
            raise ValueError("未知坐标系")
        wire["runMileage"] = round(point["runMileage"] * 1000.0, 3)
        wire["runTime"] = int(point["runTime"] / 1000)
        wire["isRunMock"] = "1" if wire.pop("isMock", False) else "0"
        wire_points.append(wire)
    mileage = round(wire_points[-1]["runMileage"] - wire_points[0]["runMileage"], 3)
    seconds = wire_points[-1]["runTime"] - wire_points[0]["runTime"]
    steps = summary["stepNumber"]
    return {
        "userName": user_name,
        "schoolId": school_id,
        "crsRunRecordId": record_id,
        "cardPointList": wire_points,
        "orientationNum": 0,
        "a": 0,
        "mileage": mileage,
        "times": seconds,
        "StepNumber": steps,
        "speeds": (seconds / 60.0) / (mileage / 1000.0) if seconds > 0 and mileage > 10 else 0,
        "runSteps": steps / (seconds / 60.0) if seconds else 0,
        "strides": mileage / steps if steps else 0,
        "simulateNum": 0,
    }
