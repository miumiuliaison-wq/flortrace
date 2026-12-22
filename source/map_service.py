"""Local collection and geometric playback for the route editor."""
import json
import math
from pathlib import Path
import threading

from .routes import atomic_json, load_route, route_key, sample_loop, validate_route

ROUTE_COLLECTION = {"school_id": "local", "school_name": ""}


class MapService:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.route_path = self.directory / "route.json"
        self.library_path = self.directory / "route-library.json"
        self.library_lock = threading.RLock()

    def context(self):
        with self.library_lock:
            try:
                route = load_route(self.directory, ROUTE_COLLECTION)
            except ValueError:
                route = None
        return {
            **ROUTE_COLLECTION,
            "version": "2.3.8 · 地图源码版",
            "route": route,
            "tile_url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}?blankTile=false",
            "imagery_provider": "Esri.WorldImagery",
            "road_tile_url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "road_provider": "OpenStreetMap.Mapnik",
            "native_zoom": 19,
            "max_zoom": 22,
            "distance_km": 2,
            "pace_sec_per_km": 400,
            "default_place": {"lat": 31.774, "lng": 117.201, "zoom": 15},
        }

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
        route = validate_route(feature, ROUTE_COLLECTION)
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
            try: current = load_route(self.directory, ROUTE_COLLECTION)
            except ValueError: current = None
            result = []
            for item in self._read_library():
                try: route = validate_route(item.get('route'), ROUTE_COLLECTION)
                except (ValueError, TypeError): continue
                result.append({'id':item.get('id'), 'name':str(item.get('name') or route['properties']['campus']), 'route':route, 'active':bool(current and route_key(current)==route_key(route))})
            return {'routes':result}

    def use(self, item_id):
        if not isinstance(item_id, str): raise ValueError('请选择收藏路线')
        with self.library_lock:
            item = next((item for item in self._read_library() if item.get('id') == item_id), None)
            if item is None: raise ValueError('收藏路线不存在，请刷新后重试')
            route = validate_route(item.get('route'), ROUTE_COLLECTION)
            return self.save(route, item.get('name', ''))

    def save(self, feature, name=""):
        with self.library_lock:
            if feature is None:
                atomic_json(self.route_path, None)
                return None
            route = validate_route(feature, ROUTE_COLLECTION)
            self.store(route, name)
            atomic_json(self.route_path, route)
            return route

    def preview(self, body):
        route = validate_route(body.get("route"), ROUTE_COLLECTION, require_confirmed=False)
        km = float(body.get("distance_km", 2))
        pace = float(body.get("pace_sec_per_km", 400))
        if not (math.isfinite(km) and .01 <= km <= 20 and math.isfinite(pace) and 60 <= pace <= 1800):
            raise ValueError("预览里程须在 0.01～20 公里，配速须在 60～1800 秒/公里")
        lap = route["properties"]["lap_m"]
        total = km * 1000
        samples = sample_loop(route["geometry"]["coordinates"], total, 10)
        return {
            "coordinates": [[lng, lat] for lat, lng, _ in samples],
            "elapsed_ms": [round(metres * pace) for _, _, metres in samples],
            "lap_m": lap,
            "distance_m": total,
            "full_laps": int(total / lap),
            "remainder_m": total % lap,
            "duration_s": km * pace,
        }
