import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bumo.checkpoints import CheckpointTracker
from bumo.coordinates import wgs84_to_gcj02, gcj02_to_wgs84
from bumo.map_service import MapService
from bumo.track import generate_route_track, haversine
from map_fixture import COORDINATES
from mock_api import MockCampus
from test_integration import configured_engine, FakeClock


def point_task():
    return {'id':77, 'raType':'T3', 'points':'|'.join('%.8f,%.8f' % wgs84_to_gcj02(*p) for p in COORDINATES[:-1]),
            'cardRange':10, 'raDislikes':4, 'raMinDislikes':2}


class PointCampus(MockCampus):
    def respond(self, path, payload, headers):
        result = super().respond(path, payload, headers)
        if path == 'run/getHomeRunInfo':
            result['cralist'][0].update(point_task())
        return result


class CheckpointTest(unittest.TestCase):
    def test_inverse_coordinate_transform_uses_same_wgs84_points(self):
        for lng, lat in COORDINATES:
            x, y = gcj02_to_wgs84(*wgs84_to_gcj02(lng, lat))
            self.assertLess(haversine(lat,lng,y,x), .01)

    def test_unvisited_are_not_marked_and_hits_follow_upload_order(self):
        task = point_task()
        tracker = CheckpointTracker(task)
        self.assertTrue(all(p['marked']=='N' for p in tracker.report()))
        samples, _ = generate_route_track(COORDINATES,.6,400,start_ts=0)
        tracker.update(samples[:1]); self.assertEqual(len(tracker.hits),1)
        tracker.update(samples); tracker.update(samples)
        self.assertEqual(len(tracker.hits),4)
        self.assertEqual(sorted(int(p['index']) for p in tracker.report()),[0,1,2,3])
        tracker.reset(); self.assertEqual(len(tracker.hits),0)

    def test_distinct_random_selection_remains_fixed_across_chunks(self):
        task=point_task(); task['raDislikes']=3
        select=mock.Mock(side_effect=lambda points,count:points[:count])
        tracker=CheckpointTracker(task,choose=select)
        samples,_=generate_route_track(COORDINATES,.6,400,start_ts=0)
        tracker.update(samples[:20]);tracker.update(samples[19:])
        select.assert_called_once();self.assertEqual(len(tracker.report()),3)
        tracker.require_coverage()

    def test_invalid_or_unsupported_rules_do_not_silently_succeed(self):
        for change in ({'points':''},{'cardRange':0},{'cardRange':'nan'},
                       {'points':'117,31|117,31'},{'raType':'T1'}, {'raIsOrderSign':'Y'}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                CheckpointTracker(dict(point_task(),**change))

    def test_local_mock_finish_contains_sample_based_checkpoint_details(self):
        clock=FakeClock()
        with tempfile.TemporaryDirectory() as directory,PointCampus(clock.monotonic) as api:
            engine=configured_engine(directory,api.url)
            with mock.patch('bumo.engine.time.monotonic',clock.monotonic),mock.patch('bumo.engine.time.sleep',clock.sleep):
                self.assertEqual(engine.run_once(),('fixture-record',.6))
            self.assertEqual(api.errors,[])
            self.assertEqual(api.finish['recodeDislikes'],'4')
            self.assertEqual(api.finish['raIsStartPoint'],'Y');self.assertEqual(api.finish['raIsEndPoint'],'Y')
            self.assertEqual(len(api.finish['manageList']),4)
            self.assertTrue(all(p['marked']=='Y' for p in api.finish['manageList']))
            before=len(api.calls)
            context=MapService(engine).context()
            self.assertEqual(len(context['checkpoints']),4);self.assertEqual(len(api.calls),before)
            engine.make_client=mock.Mock(side_effect=AssertionError('must not log in'))
            MapService(engine).context()

    def test_route_missing_points_stops_before_start(self):
        with tempfile.TemporaryDirectory() as directory,PointCampus() as api:
            engine=configured_engine(directory,api.url)
            route=MapService(engine).context()['route']
            route['geometry']['coordinates']=[[x+.01,y+.01] for x,y in COORDINATES]
            MapService(engine).save(route)
            with self.assertRaisesRegex(ValueError,'未创建跑步记录'):
                engine.run_once()
            self.assertFalse(any(c['path']=='run/start' for c in api.calls))
            self.assertEqual(engine.week_count(),0)

    def test_suspend_does_not_burst_upload_or_finish(self):
        clock=FakeClock()
        def suspended(seconds): clock.elapsed+=seconds+3600
        with tempfile.TemporaryDirectory() as directory,PointCampus(clock.monotonic) as api:
            engine=configured_engine(directory,api.url)
            with mock.patch('bumo.engine.time.monotonic',clock.monotonic),mock.patch('bumo.engine.time.sleep',suspended):
                with self.assertRaisesRegex(RuntimeError,'停止补传'): engine.run_once()
            self.assertEqual(api.points,[]);self.assertIsNone(api.finish)
            self.assertEqual(engine.week_count(),0)

    def test_failed_upload_does_not_finish_or_count(self):
        with tempfile.TemporaryDirectory() as directory,PointCampus(fail_path='run/splitPointCheating') as api:
            engine=configured_engine(directory,api.url)
            cfg=engine.cfg();cfg['realtime']=False;engine.save_cfg(cfg)
            with self.assertRaises(Exception):engine.run_once()
            self.assertIsNone(api.finish);self.assertEqual(engine.week_count(),0)

    def test_deep_sleep_detected_even_when_monotonic_excludes_suspend(self):
        clock=FakeClock();wall_extra=[0]
        def suspended(seconds):
            clock.elapsed+=seconds
            wall_extra[0]+=3600
        with tempfile.TemporaryDirectory() as directory,PointCampus(clock.monotonic) as api:
            engine=configured_engine(directory,api.url)
            with mock.patch('bumo.engine.time.monotonic',clock.monotonic), \
                 mock.patch('bumo.engine.time.time',lambda:100000+clock.elapsed+wall_extra[0]), \
                 mock.patch('bumo.engine.time.sleep',suspended):
                with self.assertRaisesRegex(RuntimeError,'停止补传'):engine.run_once()
            self.assertEqual(api.points,[]);self.assertIsNone(api.finish)

    def test_slow_upload_acknowledgement_does_not_submit_finish(self):
        clock=FakeClock()
        class SlowCampus(PointCampus):
            def respond(self,path,payload,headers):
                response=super().respond(path,payload,headers)
                if path=='run/splitPointCheating':clock.elapsed+=3600
                return response
        with tempfile.TemporaryDirectory() as directory,SlowCampus(clock.monotonic) as api:
            engine=configured_engine(directory,api.url)
            with mock.patch('bumo.engine.time.monotonic',clock.monotonic),mock.patch('bumo.engine.time.sleep',clock.sleep):
                with self.assertRaisesRegex(RuntimeError,'上传响应延迟'):engine.run_once()
            self.assertEqual(len(api.points),1);self.assertIsNone(api.finish)
            self.assertEqual(engine.week_count(),0)

    def test_cache_invalid_or_school_mismatch_is_hidden(self):
        with tempfile.TemporaryDirectory() as directory:
            engine=configured_engine(directory,'http://127.0.0.1:1/')
            for value in ([], {'school_id':'other','school_name':'other','task':point_task()}):
                (Path(directory)/'checkpoint-task.json').write_text(json.dumps(value))
                context=MapService(engine).context()
                self.assertEqual(context['checkpoint_source'],'reference')
                self.assertEqual(len(context['checkpoints']),6)
