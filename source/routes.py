"""Confirmed WGS84 loops, validation, persistence and distance sampling."""
import bisect
import hashlib
import json
import math
import os
import tempfile

EARTH_RADIUS_M = 6371008.8


def haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """两点球面距离（米）。"""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def atomic_json(path, value):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".map-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def route_key(route):
    props = route.get('properties') or {}
    identity = [str(props.get('school_id') or ''), props.get('school_name') or '', (route.get('geometry') or {}).get('coordinates')]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:24]


def distance(a, b):
    return haversine(a[1], a[0], b[1], b[0])


def _cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def _on_segment(a, b, p):
    return (abs(_cross(a, b, p)) < 1e-14 and
            min(a[0], b[0])-1e-12 <= p[0] <= max(a[0], b[0])+1e-12 and
            min(a[1], b[1])-1e-12 <= p[1] <= max(a[1], b[1])+1e-12)


def _intersects(a, b, c, d):
    if _cross(a, b, c)*_cross(a, b, d) < 0 and _cross(c, d, a)*_cross(c, d, b) < 0:
        return True
    return any((_on_segment(a, b, c), _on_segment(a, b, d),
                _on_segment(c, d, a), _on_segment(c, d, b)))


def validate_coordinates(raw):
    if not isinstance(raw, list) or not 4 <= len(raw) <= 501:
        raise ValueError("请画至少三个节点并闭合路线（最多 500 个节点）")
    coords = []
    for point in raw:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("路线点必须是经度、纬度")
        if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) for n in point):
            raise ValueError("路线坐标必须是有限数字")
        lng, lat = map(float, point)
        if not -180 <= lng <= 180 or not -85 <= lat <= 85:
            raise ValueError("路线坐标超出地图范围")
        if not coords or distance(coords[-1], (lng, lat)) >= .2:
            coords.append([lng, lat])
    if len(coords) < 4 or distance(coords[0], coords[-1]) > .2:
        raise ValueError("路线尚未闭合，请点击起点闭合后再保存")
    coords[-1] = coords[0][:]
    if len(set(tuple(p) for p in coords[:-1])) != len(coords)-1:
        raise ValueError("路线含重复节点或重复路段，请调整后再保存")
    if max(p[0] for p in coords)-min(p[0] for p in coords) > 1 or max(p[1] for p in coords)-min(p[1] for p in coords) > 1:
        raise ValueError("路线范围过大，请只绘制目标场地")
    # Translate first: avoids cancellation of large longitude/latitude products.
    local = [[p[0]-coords[0][0], p[1]-coords[0][1]] for p in coords]
    area = sum(a[0]*b[1]-b[0]*a[1] for a, b in zip(local, local[1:]))
    if abs(area) < 1e-12:
        raise ValueError("路线退化或发生交叉，请绘制闭合跑圈路线")
    n = len(coords)-1
    for i in range(n):
        a, b = coords[i], coords[i+1]
        c = coords[(i+2) % n]
        if abs(_cross(a, b, c)) < 1e-14 and (b[0]-a[0])*(c[0]-b[0]) + (b[1]-a[1])*(c[1]-b[1]) < 0:
            raise ValueError("路线存在折返重叠，请调整节点")
        for j in range(i+1, n):
            if j == i+1 or (i == 0 and j == n-1):
                continue
            if _intersects(a, b, coords[j], coords[j+1]):
                raise ValueError("路线存在交叉或重叠，请调整节点")
    length = sum(distance(a, b) for a, b in zip(coords, coords[1:]))
    if not 5 <= length <= 20000:
        raise ValueError("单圈长度须在 5 米到 20 公里之间")
    return coords, length


def validate_route(feature, cfg, require_confirmed=True):
    if not isinstance(feature, dict) or feature.get("type") != "Feature":
        raise ValueError("请先在地图上选择校区并保存路线")
    geometry = feature.get("geometry") or {}
    properties = feature.get("properties") or {}
    if not isinstance(properties, dict) or not isinstance(geometry, dict):
        raise ValueError("路线信息无效")
    if geometry.get("type") != "LineString" or properties.get("crs") != "WGS84":
        raise ValueError("路线必须使用 WGS84 闭合折线")
    if require_confirmed and properties.get("confirmed") is not True:
        raise ValueError("请先确认校区并保存闭合路线")
    school_id, school_name = str(cfg.get("school_id") or ""), str(cfg.get("school_name") or "").strip()
    if not (school_id or school_name):
        raise ValueError("路线集合缺少标识")
    if str(properties.get("school_id") or "") != school_id or str(properties.get("school_name") or "") != school_name:
        raise ValueError("路线与当前学校不一致，请重新选择校区")
    campus = str(properties.get("campus") or "").strip()[:200]
    if not campus:
        raise ValueError("请先选择并确认校区或操场")
    coords, length = validate_coordinates(geometry.get("coordinates"))
    return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {"school_id": school_id, "school_name": school_name, "campus": campus,
                           "crs": "WGS84", "confirmed": properties.get("confirmed") is True,
                           "lap_m": length}}


def load_route(base, cfg):
    try:
        with open(os.path.join(base, "route.json"), encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError):
        raise ValueError("请先在地图上选择校区并保存路线") from None
    return validate_route(value, cfg)


def sample_loop(coords, total_m, step_m):
    """Include every corner and regular samples. No chord cuts a turn."""
    cumulative = [0.0]
    for a, b in zip(coords, coords[1:]):
        cumulative.append(cumulative[-1] + distance(a, b))
    lap = cumulative[-1]
    if not all(math.isfinite(n) and n > 0 for n in (total_m, step_m)):
        raise ValueError("里程与采样间隔必须大于零")
    laps = int(total_m / lap)
    if (laps+1)*len(coords) + total_m/step_m > 10000:
        raise ValueError("路线节点过密或预览距离过长，请减少节点或距离")
    targets = {0.0, total_m}
    for i in range(1, int(total_m/step_m)+1):
        targets.add(min(total_m, i*step_m))
    for turn in range(laps+1):
        for value in cumulative:
            location = turn*lap + value
            if location < total_m:
                targets.add(location)
    samples = []
    for walked in sorted(targets):
        if samples and walked-samples[-1][2] < 1e-8 and walked != total_m:
            continue
        location = walked % lap
        index = min(len(coords)-2, bisect.bisect_right(cumulative, location)-1)
        fraction = (location-cumulative[index]) / (cumulative[index+1]-cumulative[index])
        a, b = coords[index], coords[index+1]
        samples.append((a[1]+(b[1]-a[1])*fraction, a[0]+(b[0]-a[0])*fraction, walked))
    return samples
