import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bumo import config, devices
from bumo.client import ApiClient, ApiError, _post
from bumo.engine import RunEngine, RUN_PROBE_PATHS
from bumo.server import Runtime, Handler


class Fixture:
    def __init__(self, failure=None):
        self.calls=[]; self.logins=0; self.failure=failure
    def post(self, url, body, headers, timeout):
        path=url.split('/api/')[-1]
        self.calls.append((path,dict(headers)))
        if path=='app/lisshtcool':
            data=[{'schoolId':'100','schoolName':'合肥工业大学','schoolUrl':'http://fixture.invalid/api/'}]
        elif path=='login/appLoginHGD':
            self.logins+=1
            data={'token':'secret-token-'+str(self.logins),'schoolInfo':{'schoolId':'100','schoolUrl':'http://fixture.invalid/api/'}}
        else:
            if path=='run/getHomeRunInfo' and self.failure:
                if self.failure=='http':return 401,'not exposed'
                return 200,json.dumps({'code':'401' if self.failure=='string' else 401,'msg':'not exposed'})
            data={'cralist':[]} if path=='run/getHomeRunInfo' else []
        return 200,json.dumps({'code':200,'data':data})


def configured(directory):
    engine=RunEngine(directory)
    cfg=engine.cfg();cfg.update(user='private-user',password='private-password',base_url='http://fixture.invalid/api/')
    engine.save_cfg(cfg)
    return engine


class Device238Test(unittest.TestCase):
    def test_installations_are_distinct_stable_and_survive_account_change(self):
        with tempfile.TemporaryDirectory() as a,tempfile.TemporaryDirectory() as b:
            first=RunEngine(a); x=first.cfg()['device_id']; y=RunEngine(b).cfg()['device_id']
            self.assertRegex(x,r'^[0-9a-f]{32}$');self.assertNotEqual(x,y)
            self.assertEqual(RunEngine(a).cfg()['device_id'],x)
            cfg=first.cfg();cfg.update(user='another',password='other');first.save_cfg(cfg)
            self.assertEqual(RunEngine(a).cfg()['device_id'],x)
    def test_placeholder_migrates_and_custom_values_are_preserved(self):
        with tempfile.TemporaryDirectory() as a:
            path=os.path.join(a,'config.json')
            config.save(path,{'device_id':devices.PLACEHOLDER,'user':'private-user'})
            e=RunEngine(a);self.assertNotEqual(e.cfg()['device_id'],devices.PLACEHOLDER)
            config.save(path,{'device_id':'keep-id','device_name':'keep-name','sys_edition':'11'})
            with mock.patch.dict(os.environ,{'FLORTRACE_DEVICE_NAME':'new model','FLORTRACE_SYS_VERSION':'15'}):
                self.assertEqual(e.cfg()['device_id'],'keep-id');self.assertEqual(e.cfg()['device_name'],'keep-name');self.assertEqual(e.cfg()['sys_edition'],'11')
    def test_android_metadata_and_fallback_source(self):
        with tempfile.TemporaryDirectory() as a:
            with mock.patch.dict(os.environ,{'FLORTRACE_DEVICE_NAME':'vivo(Model)','FLORTRACE_SYS_VERSION':'15'}):
                c=RunEngine(a).cfg();self.assertEqual(c['device_name'],'vivo(Model)');self.assertEqual(c['sys_edition'],'15')
                self.assertEqual(c['_device_source'],'installation/android')
            with mock.patch.dict(os.environ,{'FLORTRACE_DEVICE_NAME':'','FLORTRACE_SYS_VERSION':''}):
                self.assertEqual(RunEngine(a).cfg()['_device_source'],'installation/compatibility-defaults')
    def test_storage_failure_keeps_ui_available_and_prevents_network(self):
        with tempfile.TemporaryDirectory() as a:
            e=RunEngine(a)
            with mock.patch('bumo.devices.atomic_json',side_effect=OSError('denied')),mock.patch('bumo.client._post') as post:
                self.assertIn('_device_error',e.cfg());self.assertFalse(e.probe(reauth=True));post.assert_not_called()
                self.assertEqual(e.diagnostics()['device_source'],'unavailable')
    def test_bad_identity_is_not_silently_replaced(self):
        with tempfile.TemporaryDirectory() as a:
            e=RunEngine(a);Path(a,devices.IDENTITY_FILE).write_text('{"id":"bad"}')
            self.assertIn('_device_error',e.cfg());self.assertEqual(Path(a,devices.IDENTITY_FILE).read_text(),'{"id":"bad"}')


class Authentication238Test(unittest.TestCase):
    def test_all_401_variants_stop_and_require_explicit_recovery(self):
        for failure in ['http','number','string']:
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as a:
                e=configured(a);fixture=Fixture(failure)
                with mock.patch('bumo.client._post',side_effect=fixture.post):
                    self.assertFalse(e.probe());self.assertEqual(e.auth_state,'expired');self.assertIsNone(e._session)
                    self.assertEqual([p for p,h in fixture.calls],['app/lisshtcool','login/appLoginHGD','run/getHomeRunInfo'])
                    before=len(fixture.calls);self.assertFalse(e.probe());self.assertEqual(len(fixture.calls),before)
                    with self.assertRaises(ApiError):e.run_once()
                    self.assertEqual(len(fixture.calls),before)
                    fixture.failure=None;self.assertTrue(e.probe(reauth=True));self.assertEqual(e.auth_state,'ready');self.assertEqual(fixture.logins,2)
                    self.assertTrue(e.probe());self.assertEqual(fixture.logins,2)
                self.assertFalse(e.checking);self.assertFalse(e.running);self.assertEqual(e.week_count(),0)
                self.assertTrue(all(p in ['app/lisshtcool','login/appLoginHGD',*RUN_PROBE_PATHS] for p,h in fixture.calls))
    def test_diagnostics_are_whitelisted_and_headers_share_device_settings(self):
        with tempfile.TemporaryDirectory() as a:
            e=configured(a);f=Fixture()
            with mock.patch('bumo.client._post',side_effect=f.post):self.assertTrue(e.probe())
            report=json.dumps(e.diagnostics());logs=Path(e.log_path).read_text(encoding='utf-8')
            for secret in ['private-user','private-password','secret-token-1',e.cfg()['device_id']]:
                self.assertNotIn(secret,report);self.assertNotIn(secret,logs)
            self.assertEqual({h['deviceId'] for p,h in f.calls},{e.cfg()['device_id']})
            self.assertEqual({h['sysVersion'] for p,h in f.calls},{e.cfg()['sys_edition']})
            self.assertTrue(all(h['token']=='secret-token-1' for p,h in f.calls if p.startswith('run/')))
            self.assertFalse(Path(a,'state.json').exists())
    def test_late_old_response_cannot_expire_new_session(self):
        with tempfile.TemporaryDirectory() as a:
            e=RunEngine(a);old=e.new_client(e.cfg());new=e.new_client(e.cfg());e._session=new;e.auth_state='ready'
            e._request_event(old,{'path':'run/getHomeRunInfo','server':'http://fixture.invalid','http_status':200,'business_code':401,'error_kind':'business'})
            self.assertIs(e._session,new);self.assertEqual(e.auth_state,'ready')
    def test_operation_mutex_and_configuration_changes(self):
        with tempfile.TemporaryDirectory() as a:
            e=configured(a);started=threading.Event();release=threading.Event()
            def hold():started.set();release.wait(3);return True
            with mock.patch.object(e,'_probe',side_effect=hold):
                self.assertTrue(e.submit_probe());self.assertTrue(started.wait(2));self.assertTrue(e.checking);self.assertFalse(e.running)
                self.assertFalse(e.submit_run());self.assertFalse(e.submit_probe(reauth=True))
                c=e.cfg();c['password']='changed'
                with self.assertRaises(RuntimeError):e.save_cfg(c)
                self.assertEqual(e.cfg()['password'],'private-password')
                release.set();self.assertTrue(e._run_lock.acquire(timeout=3));e._run_lock.release()
            c=e.cfg();c['password']='changed';e.save_cfg(c);self.assertEqual(e.auth_state,'not_logged_in')
    def test_401_during_upload_or_finish_never_retries_or_counts(self):
        from mock_api import MockCampus
        from test_integration import configured_engine
        for path in ['run/splitPointCheating','run/finish']:
            with self.subTest(path=path),tempfile.TemporaryDirectory() as directory,MockCampus(fail_path=path,fail_code=401) as api:
                e=configured_engine(directory,api.url);c=e.cfg();c['realtime']=False;e.save_cfg(c)
                with self.assertRaises(ApiError):e.run_once()
                self.assertEqual(e.auth_state,'expired');self.assertEqual(e.week_count(),0)
                self.assertEqual(sum(call['path']==path for call in api.calls),1)
                if path=='run/splitPointCheating':self.assertFalse(any(call['path']=='run/finish' for call in api.calls))
    def test_invalid_tokens_and_school_mismatch_rejected(self):
        c=ApiClient(school_id='100')
        for token in [None,123,{},'  ','bad\r\ntoken','非法令牌']:
            with mock.patch.object(c,'call',return_value={'token':token}):
                with self.assertRaises(ApiError):c.login('u','p')
        with mock.patch.object(c,'call',return_value={'token':'secret','schoolInfo':{'schoolId':'106'}}):
            with self.assertRaises(ApiError):c.login('u','p')
        self.assertEqual(c.token,'')
    def test_bad_addresses_rejected_and_plain_http_is_supported(self):
        for address in ['file:///bad','https://u:p@example.invalid/api/','https://example.invalid/api/?token=x','https://example.invalid:bad/api/']:
            with self.assertRaises(ApiError):ApiClient(base_url=address)
        self.assertEqual(ApiClient(base_url='http://example.invalid/m-api').base_url,'http://example.invalid/m-api/')
    def test_redirect_does_not_forward_credentials(self):
        destinations=[]
        class Redirect(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length',0)));destinations.append(self.path);self.send_response(302);self.send_header('Location','http://127.0.0.1:1/secret?token=hidden');self.send_header('Content-Length','0');self.end_headers()
        server=ThreadingHTTPServer(('127.0.0.1',0),Redirect)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with self.assertRaises(ApiError) as error:_post('http://127.0.0.1:%d/login'%server.server_port,b'private',{'token':'secret'},3)
            self.assertEqual(error.exception.kind,'redirect');self.assertNotIn('hidden',str(error.exception));self.assertEqual(destinations,['/login'])
        finally:server.shutdown();server.server_close();thread.join()
    def test_network_errors_are_distinct(self):
        import socket,ssl,urllib.error
        for reason,kind in [(socket.gaierror('private'),'dns'),(TimeoutError('private'),'timeout'),(ssl.SSLError('private'),'tls'),(ConnectionRefusedError('private'),'network')]:
            with mock.patch('bumo.client._post',side_effect=urllib.error.URLError(reason)):
                with self.assertRaises(ApiError) as error:ApiClient().running_task()
            self.assertEqual(error.exception.kind,kind);self.assertNotIn('private',str(error.exception))


class Api238Test(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.rt=Runtime(self.temp.name)
        handler=type('FixtureHandler',(Handler,),{'runtime':self.rt})
        self.server=ThreadingHTTPServer(('127.0.0.1',0),handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:%d'%self.server.server_port
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()
    def request(self,path,body=None):
        import urllib.request
        req=urllib.request.Request(self.base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=3) as response:return json.load(response)
    def test_status_diagnostics_and_calendar_are_offline(self):
        with mock.patch('bumo.client._post',side_effect=AssertionError('no upstream')):
            for path in ['/api/status','/api/diagnostics','/api/history?month=2026-11','/api/map/context']:
                self.request(path)
        status=self.request('/api/status');self.assertEqual(status['auth_state'],'not_logged_in');self.assertFalse(status['checking'])
    def test_explicit_reauth_and_duplicate_conflict(self):
        import urllib.error
        with mock.patch.object(self.rt.engine,'submit_probe',return_value=True) as start:
            self.assertTrue(self.request('/api/probe',{'reauth':True})['ok']);start.assert_called_once_with(reauth=True)
        with mock.patch.object(self.rt.engine,'submit_probe',return_value=False):
            with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/probe',{})
            self.assertEqual(error.exception.code,409)
        with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/probe',{'reauth':'yes'})
        self.assertEqual(error.exception.code,400)
    def test_expired_run_returns_401_and_config_change_while_busy_returns_409(self):
        import urllib.error
        e=self.rt.engine;e.auth_state='expired'
        with mock.patch('bumo.client._post') as post:
            with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/once',{})
            self.assertEqual(error.exception.code,401);post.assert_not_called()
        e._run_lock.acquire()
        try:
            with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/config',{'user':'changed'})
            self.assertEqual(error.exception.code,409)
        finally:e._run_lock.release()
    def test_map_only_rejects_diagnostics_and_login(self):
        import urllib.error
        self.rt.map_only=True
        for path,body in [('/api/diagnostics',None),('/api/probe',{'reauth':True})]:
            with self.assertRaises(urllib.error.HTTPError) as error:self.request(path,body)
            self.assertEqual(error.exception.code,404)


if __name__=='__main__':unittest.main()
