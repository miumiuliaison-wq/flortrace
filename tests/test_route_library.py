import tempfile
import unittest
from pathlib import Path
from bumo.engine import RunEngine
from bumo.map_service import MapService
from bumo.routes import load_route,atomic_json
from bumo import config
from map_fixture import route_fixture

class RouteLibraryTest(unittest.TestCase):
 def test_clean_install(self):
  with tempfile.TemporaryDirectory() as folder:
   maps=MapService(RunEngine(folder));cfg=maps.engine.cfg()
   for key in ['user','password']:self.assertEqual(cfg[key],'')
   self.assertEqual((cfg['school_id'],cfg['school_name']),('100','合肥工业大学'))
   self.assertEqual(len(maps.library()['routes']),1);self.assertTrue(maps.library()['routes'][0]['active'])
   self.assertAlmostEqual(maps.context()['route']['properties']['lap_m'],384.3381666)
   self.assertEqual(maps.context()['default_place']['name'],'合肥工业大学翡翠湖校区')
   self.assertEqual(cfg['map_tile_url'],config.IMAGERY_TILE_URL)
   self.assertEqual((cfg['min_km'],cfg['max_km'],cfg['pace_min'],cfg['pace_max']),(2,3,360,435))
 def test_persistence_duplicate_and_clear(self):
  with tempfile.TemporaryDirectory() as folder:
   engine=RunEngine(folder);cfg=engine.cfg();cfg.update(school_name='Fixture');engine.save_cfg(cfg)
   maps=MapService(engine);route=route_fixture(cfg);maps.save(route,'外圈');maps.save(route,'操场')
   self.assertEqual(len(maps.library()['routes']),1);self.assertEqual(maps.library()['routes'][0]['name'],'操场')
   maps.save(None);self.assertEqual(len(MapService(engine).library()['routes']),1)
   with self.assertRaises(ValueError):load_route(folder,cfg)
 def test_old_route_and_school_isolation(self):
  with tempfile.TemporaryDirectory() as folder:
   engine=RunEngine(folder);cfg=engine.cfg();cfg.update(school_name='Fixture');engine.save_cfg(cfg)
   atomic_json(str(Path(folder)/'route.json'),route_fixture(cfg));maps=MapService(engine)
   self.assertEqual(len(maps.library()['routes']),1)
   cfg['school_name']='Other';engine.save_cfg(cfg);self.assertEqual(maps.library()['routes'],[])
   cfg['school_name']='Fixture';engine.save_cfg(cfg);self.assertEqual(len(maps.library()['routes']),1)
 def test_bad_import_keeps_data(self):
  with tempfile.TemporaryDirectory() as folder:
   engine=RunEngine(folder);cfg=engine.cfg();cfg.update(school_name='Fixture');engine.save_cfg(cfg)
   maps=MapService(engine);route=route_fixture(cfg);maps.save(route);before=Path(maps.library_path).read_bytes()
   with self.assertRaises(ValueError):maps.store({'type':'Feature'},'bad')
   self.assertEqual(Path(maps.library_path).read_bytes(),before);self.assertEqual(load_route(folder,cfg)['geometry'],route['geometry'])
