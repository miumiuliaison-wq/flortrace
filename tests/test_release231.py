import datetime as dt
import io
import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from bumo import cli, server
from bumo.engine import RunEngine
from mock_api import MockCampus
from test_integration import configured_engine


class ManualRunTest(unittest.TestCase):
    def test_daily_weekly_window_and_weekend_never_block_manual(self):
        with tempfile.TemporaryDirectory() as directory, MockCampus() as api:
            engine = configured_engine(directory, api.url)
            cfg = engine.cfg()
            cfg.update(realtime=False, per_week=1, allow_weekend=False, time_window=['00:00', '00:01'])
            engine.save_cfg(cfg)
            engine.mark_done('earlier', 1)
            self.assertEqual(engine.run_once(), ('fixture-record', 0.6))
            self.assertEqual(engine.week_count(), 1)
            self.assertEqual(len(engine.week_records()), 2)
            self.assertEqual(api.errors, [])

    def test_failed_upload_and_finish_can_be_retried(self):
        for failure in ('run/splitPointCheating', 'run/finish'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory, MockCampus(fail_path=failure) as api:
                engine = configured_engine(directory, api.url)
                cfg = engine.cfg(); cfg['realtime'] = False; engine.save_cfg(cfg)
                with self.assertRaises(Exception):
                    engine.run_once()
                self.assertFalse(engine.running)
                self.assertEqual(engine.week_count(), 0)
                api.fail_path = None
                self.assertEqual(engine.run_once(), ('fixture-record', 0.6))
                self.assertEqual(engine.week_count(), 1)

    def test_days_are_unique_and_history_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = RunEngine(directory)
            engine.mark_done('first', 2)
            engine.mark_done('second', 3)
            self.assertEqual(engine.week_count(), 1)
            self.assertEqual(len(engine.week_records()), 2)
            self.assertTrue(engine.done_today())
            state = engine.state()
            state['weeks'][engine.iso_week()].append({'date': '2026-10-99', 'km': 3})
            self.assertEqual(engine.week_count(state), 1)

    def test_cli_week_never_executes_and_status_has_no_quota(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(RunEngine, 'run_once', side_effect=AssertionError('must not run')):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(cli.main(['--home', directory, 'week']), 1)
                self.assertEqual(cli.main(['--home', directory, 'status']), 0)
            self.assertIn('once', output.getvalue())
            self.assertIn('已完成 0 天', output.getvalue())

    def test_cross_day_counts_once_each_and_ignores_invalid_records(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = RunEngine(directory)
            engine.save_state({'weeks': {'2026-W44': [
                {'date':'2026-10-26','km':2,'record':'a'},
                {'date':'2026-10-26','km':3,'record':'b'},
                {'date':'2026-10-27','km':2,'record':'c'},
                {'date':'2026-10-28','km':'nan'},
                {'date':'bad-date','km':2}]}})
            with mock.patch.object(engine, 'iso_week', return_value='2026-W44'):
                self.assertEqual(engine.week_count(), 2)
                self.assertEqual(len(engine.week_records()), 5)

    def test_async_failure_unlocks_without_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = RunEngine(directory)
            failed = threading.Event()
            with mock.patch.object(engine, '_run_once', side_effect=RuntimeError('mock failure')) as run:
                self.assertTrue(engine.submit_run(on_error=lambda error: failed.set()))
                self.assertTrue(failed.wait(3))
                # Acquire waits until the worker's finally has released it.
                self.assertTrue(engine._run_lock.acquire(timeout=3))
                engine._run_lock.release()
                run.assert_called_once()
            self.assertFalse(engine.running)


class ManualHttpTest(unittest.TestCase):
    def test_reservation_busy_status_and_compatibility(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = RunEngine(directory)
            httpd = server.start_map_server(engine, map_only=False)
            base = 'http://127.0.0.1:%d' % httpd.server_address[1]
            entered, release = threading.Event(), threading.Event()
            def run():
                entered.set(); release.wait(4); return None, 0
            def post(path, body):
                request = urllib.request.Request(base+path, data=json.dumps(body).encode(), headers={'Content-Type':'application/json'})
                with urllib.request.urlopen(request, timeout=3) as response:
                    return json.load(response)
            try:
                with mock.patch.object(engine, '_run_once', side_effect=run) as action:
                    self.assertTrue(post('/api/once', {})['ok'])
                    self.assertTrue(entered.wait(3))
                    with urllib.request.urlopen(base+'/api/status') as response:
                        self.assertTrue(json.load(response)['running'])
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        post('/api/once', {})
                    self.assertEqual(error.exception.code, 409)
                    action.assert_called_once()
                    release.set()
                    self.assertTrue(engine._run_lock.acquire(timeout=3)); engine._run_lock.release()
                toggled = post('/api/toggle', {'on': True})
                self.assertTrue(toggled['ok'])
                self.assertTrue(toggled['auto'])
                stopped = post('/api/toggle', {'on': False})
                self.assertTrue(stopped['ok'])
                self.assertFalse(stopped['auto'])
                self.assertFalse(engine.running)
            finally:
                httpd.RequestHandlerClass.runtime.close()
                release.set(); httpd.shutdown(); httpd.server_close()
