import json
import tempfile
import unittest
from pathlib import Path
from bumo import config
from bumo.engine import RunEngine
from bumo.map_service import MapService
from bumo.routes import atomic_json, load_route
from map_fixture import route_fixture

class PresetTest(unittest.TestCase):
    def test_blank_school_migration_preserves_account_and_custom_settings(self):
        with tempfile.TemporaryDirectory() as base:
            path=str(Path(base)/'config.json')
            config.save(path, {'user':'fixture-user','password':'fixture-password','school_id':'','school_name':'','pace_min':399})
            cfg=RunEngine(base).cfg()
            self.assertEqual((cfg['school_id'],cfg['school_name']),('100','合肥工业大学'))
            self.assertEqual((cfg['user'],cfg['password'],cfg['pace_min']),('fixture-user','fixture-password',399))
            self.assertAlmostEqual(load_route(base,cfg)['properties']['lap_m'],384.3381666)

    def test_upgrade_preserves_custom_route_and_adds_preset_once(self):
        with tempfile.TemporaryDirectory() as base:
            cfg=config.default_config();route=route_fixture(cfg)
            path=Path(base)/'route.json';atomic_json(str(path),route);before=path.read_bytes()
            engine=RunEngine(base);self.assertEqual(path.read_bytes(),before)
            self.assertEqual(len(MapService(engine).library()['routes']),2)
            RunEngine(base);self.assertEqual(len(MapService(engine).library()['routes']),2)

    def test_other_school_not_changed_or_activated(self):
        with tempfile.TemporaryDirectory() as base:
            config.save(str(Path(base)/'config.json'),{'school_id':'999','school_name':'Other'})
            engine=RunEngine(base);maps=MapService(engine)
            self.assertEqual(engine.cfg()['school_id'],'999');self.assertIsNone(maps.context()['route'])
            self.assertEqual(maps.library()['routes'],[])

    def test_clear_is_not_reset_on_restart(self):
        with tempfile.TemporaryDirectory() as base:
            engine=RunEngine(base);MapService(engine).save(None)
            self.assertIsNone(MapService(RunEngine(base)).context()['route'])
            self.assertEqual(len(MapService(engine).library()['routes']),1)

    def test_legacy_partial_school_route_metadata(self):
        with tempfile.TemporaryDirectory() as base:
            cfg=config.default_config();cfg['school_name']=''
            config.save(str(Path(base)/'config.json'),cfg)
            route=route_fixture(cfg);atomic_json(str(Path(base)/'route.json'),route)
            engine=RunEngine(base)
            self.assertEqual(load_route(base,engine.cfg())['geometry'],route['geometry'])
            self.assertEqual(engine.cfg()['school_name'],'合肥工业大学')

    def test_duplicate_name_failure_keeps_current_and_library(self):
        with tempfile.TemporaryDirectory() as base:
            engine=RunEngine(base);maps=MapService(engine)
            before=Path(maps.route_path).read_bytes();library=Path(maps.library_path).read_bytes()
            with self.assertRaisesRegex(ValueError,'名称'):
                maps.save(route_fixture(engine.cfg()),'翡翠湖操场·默认路线')
            self.assertEqual(Path(maps.route_path).read_bytes(),before)
            self.assertEqual(Path(maps.library_path).read_bytes(),library)

    def test_same_geometry_rename_and_direct_use(self):
        with tempfile.TemporaryDirectory() as base:
            engine=RunEngine(base);maps=MapService(engine);original=maps.library()['routes'][0]
            route=original['route'];route['properties']['campus']='New campus label'
            item=maps.store(route,'我的操场')
            self.assertEqual(len(maps.library()['routes']),1)
            maps.save(route_fixture(engine.cfg()),'新路线')
            selected=maps.use(item['id'])
            self.assertEqual(load_route(base,engine.cfg()),selected)
            self.assertEqual(selected['geometry'],route['geometry'])
            self.assertEqual(sum(bool(i['active']) for i in maps.library()['routes']),1)

    def test_unknown_or_wrong_school_use_keeps_data(self):
        with tempfile.TemporaryDirectory() as base:
            engine=RunEngine(base);maps=MapService(engine);key=maps.library()['routes'][0]['id'];before=Path(maps.route_path).read_bytes()
            with self.assertRaises(ValueError):maps.use('missing')
            cfg=engine.cfg();cfg.update(school_id='999',school_name='Other');engine.save_cfg(cfg)
            with self.assertRaises(ValueError):maps.use(key)
            self.assertEqual(Path(maps.route_path).read_bytes(),before)

    def test_damaged_route_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as base:
            path=Path(base)/'route.json';path.write_text('broken')
            with self.assertRaises(ValueError):RunEngine(base)
            self.assertEqual(path.read_text(),'broken')
