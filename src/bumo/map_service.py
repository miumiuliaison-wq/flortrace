"""Local map APIs; public search is limited to user-triggered internal trials."""
import json
import math
import os
from pathlib import Path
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

    def search(self, query):
        global _LAST_SEARCH
        query = str(query).strip()
        if not 2 <= len(query) <= 120:
            raise ValueError("请输入 2～120 个字符的学校、校区或操场名称")
        endpoint = str(self.engine.cfg().get("map_search_url") or "")
        parsed = urllib.parse.urlparse(endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("地图搜索服务地址无效")
        key = endpoint + "|" + query
        with _SEARCH_LOCK:
            try:
                with open(self.cache_path, encoding="utf-8") as handle:
                    cache = json.load(handle)
                if not isinstance(cache, dict):
                    cache = {}
            except (OSError, ValueError):
                cache = {}
            entry = cache.get(key) or {}
            if entry.get("time", 0) > time.time()-7*86400:
                return {"results": entry["results"], "cached": True}
            remaining = 1.1-(time.monotonic()-_LAST_SEARCH)
            if remaining > 0:
                time.sleep(remaining)
            _LAST_SEARCH = time.monotonic()
            parameters = urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": 5,
                                                 "accept-language": "zh-CN"})
            url = endpoint + ("&" if "?" in endpoint else "?") + parameters
            request = urllib.request.Request(url, headers={"User-Agent": "bumo-map/%s (single-instance internal prototype)" % __version__,
                                                          "Accept": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=12,
                        context=_ssl_context() if parsed.scheme == "https" else None) as response:
                    raw = json.loads(response.read(1024*1024))
                if not isinstance(raw, list):
                    raise ValueError("invalid search result")
                results = []
                for item in raw[:5]:
                    lng, lat = float(item["lon"]), float(item["lat"])
                    if not (math.isfinite(lng) and math.isfinite(lat) and -180 <= lng <= 180 and -85 <= lat <= 85):
                        continue
                    bbox = [float(n) for n in item.get("boundingbox", [])]
                    if len(bbox) != 4 or not all(math.isfinite(n) for n in bbox):
                        bbox = [lat-.002, lat+.002, lng-.002, lng+.002]
                    results.append({"name": str(item.get("display_name") or query)[:300],
                                    "lng": lng, "lat": lat, "bbox": bbox})
            except (OSError, ValueError, KeyError, TypeError):
                raise ValueError("地点搜索暂不可用，请稍后重试；已有路线仍可预览，也可手动拖动地图选点") from None
            cache[key] = {"time": time.time(), "results": results}
            # Bound retained searches; never include account details.
            cache = dict(sorted(cache.items(), key=lambda entry: entry[1].get("time", 0))[-100:])
            atomic_json(self.cache_path, cache)
            return {"results": results, "cached": False}
