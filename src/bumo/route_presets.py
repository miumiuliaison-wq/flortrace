"""One-time local preset initialization; never logs in or starts a run."""
import json
import os
import threading
from pathlib import Path
from .routes import atomic_json, validate_route, route_key

_LOCK = threading.RLock()
PRESET_NAME = "翡翠湖操场·默认路线"

def initialize_route_defaults(base, cfg):
    marker = os.path.join(base, 'route-defaults.json')
    with _LOCK:
        if os.path.exists(marker): return
        preset_file = Path(__file__).parent/'assets/presets/hfut-feicuihu.json'
        preset = validate_route(json.loads(preset_file.read_text(encoding='utf-8')), {'school_id':'100','school_name':'合肥工业大学'})
        library_path = os.path.join(base, 'route-library.json')
        try:
            with open(library_path, encoding='utf-8') as handle: items = json.load(handle)
        except FileNotFoundError: items = []
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError('路线收藏文件损坏，初始化未覆盖原数据')
        route_path = os.path.join(base, 'route.json')
        try:
            with open(route_path, encoding='utf-8') as handle: current = json.load(handle)
        except FileNotFoundError: current = None
        def complete_school(route):
            if not isinstance(route, dict): return False
            props = route.get('properties')
            if not isinstance(props, dict): return False
            sid, name = str(props.get('school_id') or ''), props.get('school_name') or ''
            if sid == '100' and not name:
                props['school_name'] = '合肥工业大学'; return True
            if name == '合肥工业大学' and not sid:
                props['school_id'] = '100'; return True
            return False
        current_completed = complete_school(current)
        for item in items: complete_school(item.get('route'))
        if not any(isinstance(item.get('route'),dict) and route_key(item['route']) == route_key(preset) for item in items):
            if len(items) >= 50: raise ValueError('路线收藏已满，初始化未覆盖原数据')
            items.append({'id':route_key(preset), 'name':PRESET_NAME, 'route':preset})
        # Existing non-null geometry belongs to the user, even when it needs repair.
        atomic_json(library_path, items)
        if current_completed: atomic_json(route_path, current)
        if current is None and str(cfg.get('school_id')) == '100' and cfg.get('school_name') == '合肥工业大学':
            atomic_json(route_path, preset)
        atomic_json(marker, {'initialized':True, 'preset':'hfut-feicuihu-v1'})
