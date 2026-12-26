"""Local map APIs; public search is limited to user-triggered internal trials."""
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, track
from .config import IMAGERY_TILE_URL, OSM_TILE_URL
from .client import _ssl_context
from .routes import atomic_json, load_route, validate_route, route_key
from .checkpoints import parse_points
from .coordinates import gcj02_to_wgs84

_SEARCH_LOCK = threading.Lock()
_LAST_SEARCH = 0.0
DEFAULT_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
ARCGIS_GEOCODE_URL = "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates"
_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*[,，\s]+\s*(-?\d+(?:\.\d+)?)\s*$")


def _parse_coord_query(query):
    match = _COORD_RE.match(query)
    if not match:
        return None
    a, b = float(match.group(1)), float(match.group(2))
    if not (math.isfinite(a) and math.isfinite(b)):
        return None
    # Support both "lat, lng" and China-common "lng, lat" ordering.
    if 70 <= a <= 140 and 0 <= b <= 60:
        lat, lng = b, a
    elif -85 <= a <= 85 and -180 <= b <= 180:
        lat, lng = a, b
    elif -85 <= b <= 85 and -180 <= a <= 180:
        lat, lng = b, a
    else:
        return None
    return {
        "name": "坐标 %.5f, %.5f" % (lat, lng),
        "lng": lng,
        "lat": lat,
        "bbox": [lat - 0.0025, lat + 0.0025, lng - 0.0025, lng + 0.0025],
        "source": "coordinate",
    }


class MapService:
    def __init__(self, engine):
        self.engine = engine
        self.route_path = os.path.join(engine.dir, "route.json")
        self.library_path = os.path.join(engine.dir, "route-library.json")
        self.library_lock = threading.RLock()
        self.cache_path = os.path.join(engine.dir, "map-search-cache.json")

    def context(self):
        cfg = self.engine.cfg()
        try:
            route, reason = load_route(self.engine.dir, cfg), ""
        except ValueError as exc:
            route, reason = None, str(exc)
        tile_url = cfg.get("map_tile_url") or IMAGERY_TILE_URL
        road_url = cfg.get("map_road_tile_url") or OSM_TILE_URL
        checkpoint_source = 'none'
        checkpoints, checkpoint_note = [], '暂无任务打卡点缓存；开跑前会读取任务并检查路线。打开地图不会登录。'
        try:
            with open(os.path.join(self.engine.dir, 'checkpoint-task.json'), encoding='utf-8') as handle:
                cached = json.load(handle)
            if not isinstance(cached, dict):
                raise ValueError('Invalid checkpoint cache')
            if cached.get('school_id') == str(cfg.get('school_id') or '') and cached.get('school_name') == (cfg.get('school_name') or ''):
                task = cached['task']
                if not isinstance(task, dict):
                    raise ValueError('Invalid checkpoint task')
                radius = float(task['cardRange'])
                if not math.isfinite(radius) or radius <= 0:
                    raise ValueError('Invalid checkpoint radius')
                for index, (_, lng, lat) in enumerate(parse_points(task.get('points'))):
                    x, y = gcj02_to_wgs84(lng, lat)
                    checkpoints.append({'index': index+1, 'lng': x, 'lat': y, 'radius_m': radius})
                stamp = time.strftime('%m-%d %H:%M', time.localtime(float(cached['fetched_at'])))
                checkpoint_source = 'task_cache'
                checkpoint_note = '任务候选点 %d 个，有效半径 %g 米；缓存于 %s。T3 每次随机选点，开跑前保守预检须经过全部所选点；以最新任务及官方审核为准。' % (len(checkpoints), radius, stamp)
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            checkpoints = []
        if not checkpoints and str(cfg.get('school_id')) == '100' and cfg.get('school_name') == '合肥工业大学':
            reference = json.loads((Path(__file__).parent/'assets/presets/hfut-feicuihu-reference.json').read_text(encoding='utf-8'))
            points = reference['points']
            center_lng = sum(p['lng'] for p in points)/len(points)
            center_lat = sum(p['lat'] for p in points)/len(points)
            nearby = route is None or all(track.haversine(p[1],p[0],center_lat,center_lng)<=1500 for p in route['geometry']['coordinates'])
            if nearby:
                checkpoints = points
                checkpoint_source = 'reference'
                checkpoint_note = '未读取当前任务，显示 6 个离线参考点及 20 米参考范围（历史样例，非实时），仅供画路线；不能当作本次任务有效范围。打开地图不会登录。'
        checkpoints = [dict(point,source=checkpoint_source) for point in checkpoints]
        return {"version": __version__, "school_id": str(cfg.get("school_id") or ""),
                "school_name": cfg.get("school_name") or "", "route": route, "route_reason": reason,
                "tile_url": tile_url, "tile_attribution": "Tiles © Esri" if tile_url == IMAGERY_TILE_URL else "自定义底图",
                "imagery_provider": "Esri.WorldImagery" if tile_url == IMAGERY_TILE_URL else None,
                "road_tile_url": road_url, "road_provider": "OpenStreetMap.Mapnik" if road_url == OSM_TILE_URL else None,
                "native_zoom": max(0, min(20, int(cfg.get("map_native_zoom", 19)))), "max_zoom": 22,
                "distance_km": cfg.get("min_km") or 2, "pace_sec_per_km": cfg.get("pace_min") or 400,
                "default_place": {"name":"合肥工业大学翡翠湖校区", "lat":31.774, "lng":117.201, "zoom":16},
                "checkpoints": checkpoints, "checkpoint_note": checkpoint_note, "checkpoint_source":checkpoint_source}

    def _read_library(self):
        try:
            with open(self.library_path, encoding="utf-8") as handle:
                items = json.load(handle)
        except FileNotFoundError:
            return []
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError("路线收藏文件损坏，请先备份后处理")
        return items

    def store(self, feature, name=""):
        route = validate_route(feature, self.engine.cfg())
        key = route_key(route)
        title = str(name or route['properties']['campus'][:60]).strip()
        if not 1 <= len(title) <= 60:
            raise ValueError("路线名称须为 1～60 个字符")
        with self.library_lock:
            items = self._read_library()
            existing = next((item for item in items if isinstance(item.get('route'),dict) and route_key(item['route']) == key), None)
            if existing and not name: title = existing['name']
            if any(item is not existing and item.get('name') == title for item in items):
                if name: raise ValueError('该名称已用于另一条路线，请修改名称')
                if existing is None:
                    base, number = title[:50], 2
                    while any(item.get('name') == title for item in items):
                        title = base + '（%d）' % number; number += 1
            if existing:
                key = existing['id']
                existing['route'] = route
                if name: existing['name'] = title
            else:
                if len(items) >= 50: raise ValueError("最多收藏 50 条路线，本次未保存")
                items.append({'id':key, 'name':title, 'route':route})
            atomic_json(self.library_path, items)
        return {'id':key, 'name':existing['name'] if existing else title, 'route':route}

    def library(self):
        with self.library_lock:
            try: current = load_route(self.engine.dir, self.engine.cfg())
            except ValueError: current = None
            if current: self.store(current)
            result = []
            for item in self._read_library():
                try: route = validate_route(item.get('route'), self.engine.cfg())
                except (ValueError, TypeError): continue
                result.append({'id':item.get('id'), 'name':str(item.get('name') or route['properties']['campus']), 'route':route, 'active':bool(current and route_key(current)==route_key(route))})
            return {'routes':result}

    def use(self, item_id):
        if not isinstance(item_id, str): raise ValueError('请选择收藏路线')
        with self.library_lock:
            item = next((item for item in self._read_library() if item.get('id') == item_id), None)
            if item is None: raise ValueError('收藏路线不存在，请刷新后重试')
            route = validate_route(item.get('route'), self.engine.cfg())
            return self.save(route, item.get('name', ''))

    def rename(self, item_id, name):
        if not isinstance(item_id, str):
            raise ValueError('请选择要重命名的路线')
        title = str(name or '').strip()
        if not 1 <= len(title) <= 60:
            raise ValueError('路线名称须为 1～60 个字符')
        with self.library_lock:
            items = self._read_library()
            target = next((item for item in items if item.get('id') == item_id), None)
            if target is None:
                raise ValueError('收藏路线不存在，请刷新后重试')
            if any(item is not target and item.get('name') == title for item in items):
                raise ValueError('该名称已用于另一条路线，请换一个名称')
            target['name'] = title
            atomic_json(self.library_path, items)
            return {'id': item_id, 'name': title}

    def remove(self, item_id):
        if not isinstance(item_id, str):
            raise ValueError('请选择要删除的收藏路线')
        with self.library_lock:
            items = self._read_library()
            remaining = [item for item in items if item.get('id') != item_id]
            if len(remaining) == len(items):
                raise ValueError('收藏路线不存在或已删除')
            atomic_json(self.library_path, remaining)
            return {'deleted': item_id, 'remaining': len(remaining)}

    def save(self, feature, name=""):

        if feature is None:
            # Invalidate atomically: in-flight runs use their already-loaded snapshot.
            atomic_json(self.route_path, None)
            return None
        route = validate_route(feature, self.engine.cfg())
        try: previous = load_route(self.engine.dir, self.engine.cfg())
        except ValueError: previous = None
        if previous: self.store(previous)
        self.store(route, name)
        atomic_json(self.route_path, route)
        return route

    def preview(self, body):
        route = validate_route(body.get("route"), self.engine.cfg(), require_confirmed=False)
        km = float(body.get("distance_km", 2))
        pace = float(body.get("pace_sec_per_km", 400))
        if not math.isfinite(km) or not .01 <= km <= 20 or not math.isfinite(pace) or not 60 <= pace <= 1800:
            raise ValueError("预览里程须在 0.01～20 公里，配速须在 60～1800 秒/公里")
        points, summary = track.generate_route_track(route["geometry"]["coordinates"], km, pace, start_ts=0)
        lap = route["properties"]["lap_m"]
        return {"coordinates": [list(map(float, p["point"].split(","))) for p in points],
                "elapsed_ms": [p["runTime"] for p in points], "lap_m": lap, "distance_m": km*1000,
                "full_laps": int(km*1000/lap), "remainder_m": km*1000 % lap,
                "duration_s": summary["times"]/1000, "point_count": len(points)}

    def _search_arcgis(self, query):
        params = urllib.parse.urlencode({
            "SingleLine": query,
            "f": "json",
            "maxLocations": 6,
            "outFields": "Match_addr,PlaceName",
        })
        url = ARCGIS_GEOCODE_URL + "?" + params
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "bumo-map/%s" % __version__,
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=10, context=_ssl_context()) as response:
            raw = json.loads(response.read(1024 * 1024))
        candidates = raw.get("candidates") if isinstance(raw, dict) else None
        if not isinstance(candidates, list):
            raise ValueError("invalid arcgis result")
        results = []
        seen = set()
        for item in candidates[:6]:
            loc = item.get("location") or {}
            lng, lat = float(loc.get("x", "nan")), float(loc.get("y", "nan"))
            if not (math.isfinite(lng) and math.isfinite(lat) and -180 <= lng <= 180 and -85 <= lat <= 85):
                continue
            ext = item.get("extent") or {}
            try:
                bbox = [float(ext["ymin"]), float(ext["ymax"]), float(ext["xmin"]), float(ext["xmax"])]
                if not all(math.isfinite(n) for n in bbox):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                bbox = [lat - 0.0025, lat + 0.0025, lng - 0.0025, lng + 0.0025]
            name = str(item.get("address") or (item.get("attributes") or {}).get("PlaceName") or query).strip()[:300]
            dedup = (name, round(lat, 4), round(lng, 4))
            if dedup in seen:
                continue
            seen.add(dedup)
            results.append({"name": name, "lng": lng, "lat": lat, "bbox": bbox, "source": "arcgis"})
        return results

    def _search_nominatim(self, endpoint, query):
        parsed = urllib.parse.urlparse(endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("地图搜索服务地址无效")
        parameters = urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": 6,
                                             "accept-language": "zh-CN"})
        url = endpoint + ("&" if "?" in endpoint else "?") + parameters
        request = urllib.request.Request(url, headers={"User-Agent": "bumo-map/%s (single-instance internal prototype)" % __version__,
                                                      "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=6,
                context=_ssl_context() if parsed.scheme == "https" else None) as response:
            raw = json.loads(response.read(1024*1024))
        if not isinstance(raw, list):
            raise ValueError("invalid search result")
        results = []
        for item in raw[:6]:
            lng, lat = float(item["lon"]), float(item["lat"])
            if not (math.isfinite(lng) and math.isfinite(lat) and -180 <= lng <= 180 and -85 <= lat <= 85):
                continue
            bbox = [float(n) for n in item.get("boundingbox", [])]
            if len(bbox) != 4 or not all(math.isfinite(n) for n in bbox):
                bbox = [lat-.002, lat+.002, lng-.002, lng+.002]
            results.append({"name": str(item.get("display_name") or query)[:300],
                            "lng": lng, "lat": lat, "bbox": bbox, "source": "nominatim"})
        return results

    def search(self, query):
        global _LAST_SEARCH
        query = str(query).strip()
        if not 2 <= len(query) <= 120:
            raise ValueError("请输入 2～120 个字符的学校、校区、操场名或经纬度坐标")
        coord_hit = _parse_coord_query(query)
        if coord_hit is not None:
            return {"results": [coord_hit], "cached": False, "source": "coordinate"}

        endpoint = str(self.engine.cfg().get("map_search_url") or DEFAULT_NOMINATIM_URL).strip()
        parsed = urllib.parse.urlparse(endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("地图搜索服务地址无效")
        use_arcgis_primary = endpoint.rstrip("/") == DEFAULT_NOMINATIM_URL.rstrip("/")
        key = ("arcgis+" if use_arcgis_primary else "") + endpoint + "|" + query
        with _SEARCH_LOCK:
            try:
                with open(self.cache_path, encoding="utf-8") as handle:
                    cache = json.load(handle)
                if not isinstance(cache, dict):
                    cache = {}
            except (OSError, ValueError):
                cache = {}
            entry = cache.get(key) or {}
            if entry.get("time", 0) > time.time()-7*86400 and entry.get("results"):
                return {"results": entry["results"], "cached": True}
            remaining = 1.0-(time.monotonic()-_LAST_SEARCH)
            if remaining > 0:
                time.sleep(remaining)
            _LAST_SEARCH = time.monotonic()

            results = []
            last_error = None
            providers = (
                [("nominatim", lambda: self._search_nominatim(endpoint, query)),
                 ("arcgis", lambda: self._search_arcgis(query))]
                if use_arcgis_primary else
                [("nominatim", lambda: self._search_nominatim(endpoint, query))]
            )
            for _name, runner in providers:
                try:
                    found = runner()
                    if found:
                        results = found
                        break
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    last_error = exc
            if not results and last_error is not None:
                raise ValueError("地点搜索暂不可用，请稍后重试，或直接输入经纬度（如 31.774, 117.201）定位") from None
            if results:
                cache[key] = {"time": time.time(), "results": results}
                # Bound retained searches; never include account details.
                cache = dict(sorted(cache.items(), key=lambda entry: entry[1].get("time", 0))[-100:])
                atomic_json(self.cache_path, cache)
            return {"results": results, "cached": False}
