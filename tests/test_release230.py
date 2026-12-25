import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from bumo.engine import RunEngine
from bumo.server import Runtime, Handler, ThreadingHTTPServer


class WarningTest(unittest.TestCase):
    def test_confirmation_clock_boundaries(self):
        with tempfile.TemporaryDirectory() as home:
            rt = Runtime(home)
            self.assertTrue(rt.disclaimer_needed())
            for stamp, expected in [(1000, False), (999, False), (1000-86400, True), (1001, True), (float('nan'), True), (float('inf'), True)]:
                Path(rt.disclaimer_path()).write_text(str(stamp))
                with mock.patch('bumo.server.time.time', return_value=1000):
                    self.assertEqual(rt.disclaimer_needed(), expected, stamp)
            Path(rt.disclaimer_path()).write_text('broken')
            self.assertTrue(rt.disclaimer_needed())


class SessionReuseTest(unittest.TestCase):
    def test_reuse_and_configuration_invalidation(self):
        with tempfile.TemporaryDirectory() as home:
            engine = RunEngine(home)
            cfg = engine.cfg()
            first, second = object(), object()
            with mock.patch.object(engine, '_login_client', side_effect=[first, second]) as login:
                self.assertIs(engine.make_client(cfg), first)
                self.assertIs(engine.make_client(dict(cfg)), first)
                cfg['min_km'] = 3
                engine.save_cfg(cfg)
                self.assertIs(engine.make_client(cfg), first)
                cfg['device_id'] = 'different-device'
                engine.save_cfg(cfg)
                self.assertIs(engine.make_client(cfg), second)
                self.assertEqual(login.call_count, 2)

    def test_failed_login_not_cached_or_retried(self):
        with tempfile.TemporaryDirectory() as home:
            engine = RunEngine(home)
            with mock.patch.object(engine, '_login_client', side_effect=RuntimeError('no session')) as login:
                with self.assertRaises(RuntimeError):
                    engine.make_client(engine.cfg())
                self.assertIsNone(engine._session)
                self.assertEqual(login.call_count, 1)

    def test_concurrent_clients_only_login_once(self):
        with tempfile.TemporaryDirectory() as home:
            engine = RunEngine(home)
            client = object()
            with mock.patch.object(engine, '_login_client', return_value=client) as login:
                found = []
                threads = [threading.Thread(target=lambda: found.append(engine.make_client(engine.cfg()))) for _ in range(4)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                self.assertEqual(login.call_count, 1)
                self.assertEqual(found, [client]*4)


class LocalHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.rt = Runtime(self.temp.name)
        handler = type('HistoryHandler', (Handler,), {'runtime': self.rt})
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = 'http://127.0.0.1:%d' % self.httpd.server_port

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.temp.cleanup()

    def get(self, path):
        with urllib.request.urlopen(self.base+path) as response:
            return json.load(response)

    def test_cross_year_multiple_records_and_read_only(self):
        state = {'weeks': {'2027-W01': [
            {'date':'2026-12-31', 'time':'10:00', 'km':2, 'record':'a'},
            {'date':'2027-01-01', 'time':'11:00', 'km':3, 'record':'b'},
            {'date':'2027-01-01', 'time':'12:00', 'km':2, 'record':'c'}]}}
        self.rt.engine.save_state(state)
        before = Path(self.rt.engine.state_path).read_bytes()
        with mock.patch.object(self.rt.engine, 'make_client', side_effect=AssertionError('must stay offline')):
            self.assertEqual(len(self.get('/api/history?month=2027-01')['records']), 2)
            self.assertEqual(self.get('/api/history?month=2026-12')['records'][0]['record'], 'a')
        self.assertEqual(Path(self.rt.engine.state_path).read_bytes(), before)

    def test_empty_and_malformed_records(self):
        self.assertEqual(self.get('/api/history?month=2026-10')['records'], [])
        self.rt.engine.save_state({'weeks':{'x':[{}, {'date':'2026-10-99','km':2}, {'date':'2026-10-01','km':-1}, {'date':'2026-10-01','km':'nan'}], 'bad':None}})
        self.assertEqual(self.get('/api/history?month=2026-10')['records'], [])

    def test_invalid_month(self):
        for month in ['2026-13', '2026-1', 'hello']:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.get('/api/history?month='+month)
            self.assertEqual(error.exception.code, 400)

    def test_map_only_isolation(self):
        self.rt.map_only = True
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.get('/api/history?month=2026-10')
        self.assertEqual(error.exception.code, 404)

    def test_font_mime_and_local_reads_do_not_login(self):
        with mock.patch.object(self.rt.engine, 'make_client', side_effect=AssertionError('local reads must not log in')):
            for path in ['/api/status', '/api/history?month=2026-10', '/api/meta']:
                self.get(path)
        with urllib.request.urlopen(self.base+'/static/fonts/BodoniModa-Regular.ttf') as response:
            self.assertEqual(response.headers['Content-Type'], 'font/ttf')
            self.assertEqual(response.read(4), b'\x00\x01\x00\x00')
