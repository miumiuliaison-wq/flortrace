import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from bumo.engine import RunEngine
from bumo.map_service import MapService
from bumo.routes import atomic_json

class RangeReferenceTest(unittest.TestCase):
 def test_fresh_install_offline_reference_without_login_or_cache_write(self):
  with tempfile.TemporaryDirectory() as base, mock.patch('bumo.client._post',side_effect=AssertionError('No upstream')):
   engine=RunEngine(base);context=MapService(engine).context()
   self.assertEqual(context['checkpoint_source'],'reference');self.assertEqual(len(context['checkpoints']),6)
   self.assertTrue(all(p['source']=='reference' and p['radius_m']==20 for p in context['checkpoints']))
   self.assertIn('非实时',context['checkpoint_note'])
   self.assertFalse((Path(base)/'checkpoint-task.json').exists())
   self.assertEqual(engine.cfg()['user'],'')
 def test_valid_task_cache_wins_and_keeps_its_radius(self):
  with tempfile.TemporaryDirectory() as base:
   engine=RunEngine(base);cfg=engine.cfg()
   atomic_json(str(Path(base)/'checkpoint-task.json'),{'school_id':cfg['school_id'],'school_name':cfg['school_name'],'fetched_at':time.time(),'task':{'points':'117.205977,31.774414|117.206644,31.773429','cardRange':13}})
   context=MapService(engine).context()
   self.assertEqual(context['checkpoint_source'],'task_cache');self.assertEqual(len(context['checkpoints']),2)
   self.assertTrue(all(p['radius_m']==13 and p['source']=='task_cache' for p in context['checkpoints']))
 def test_other_school_has_no_hfut_reference(self):
  with tempfile.TemporaryDirectory() as base:
   engine=RunEngine(base);cfg=engine.cfg();cfg.update(school_id='999',school_name='Other');engine.save_cfg(cfg)
   context=MapService(engine).context();self.assertEqual(context['checkpoint_source'],'none');self.assertEqual(context['checkpoints'],[])
 def test_distant_hfut_route_does_not_display_feicuihu_reference(self):
  with tempfile.TemporaryDirectory() as base:
   engine=RunEngine(base);maps=MapService(engine);route=maps.context()['route']
   for p in route['geometry']['coordinates']:p[0]+=.1
   maps.save(route,'其他校区')
   context=maps.context();self.assertEqual(context['checkpoint_source'],'none');self.assertEqual(context['checkpoints'],[])
