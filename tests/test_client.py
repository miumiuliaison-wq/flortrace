import json
import unittest
import ssl
import gzip
from unittest import mock

from bumo import crypto
from bumo.client import ApiClient, ApiError
from bumo.client import _ssl_context


class TrustStoreTest(unittest.TestCase):
    def test_android_without_system_ca_loads_bundle_and_keeps_validation(self):
        empty = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.assertEqual(empty.cert_store_stats()["x509_ca"], 0)
        with mock.patch("bumo.client.ssl.create_default_context", return_value=empty):
            context = _ssl_context()
        self.assertGreater(context.cert_store_stats()["x509_ca"], 0)
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)


class ClientTest(unittest.TestCase):
    def test_upload_uses_current_route_and_gzip_before_encryption(self):
        key = bytes.fromhex("0123456789abcdeffedcba9876543210")
        client = ApiClient()
        model = {"crsRunRecordId": "fixture-record", "cardPointList": []}
        with mock.patch("bumo.client.os.urandom", return_value=key), \
             mock.patch("bumo.client._post", return_value=(200, '{"code":200,"data":{}}')) as post:
            client.send_points(model)
        url, body, _, _ = post.call_args.args
        self.assertTrue(url.endswith("run/splitPointCheating"))
        compressed = crypto.sm4_decrypt_b64(key, json.loads(body)["content"])
        self.assertEqual(compressed[:2], b"\x1f\x8b")
        self.assertEqual(json.loads(gzip.decompress(compressed)), model)

    def test_http_failure_identifies_route_without_exposing_body(self):
        client = ApiClient()
        with mock.patch("bumo.client._post", return_value=(404, "server-secret")):
            with self.assertRaises(ApiError) as error:
                client.send_points({})
        self.assertEqual(error.exception.code, 404)
        self.assertIn("run/splitPointCheating", str(error.exception))
        self.assertNotIn("server-secret", str(error.exception))

    def test_catalog_is_signed_plaintext_without_token(self):
        client = ApiClient(token="do-not-send", app_version="3.6.7-test", sys_version="15")
        with mock.patch("bumo.client._post", return_value=(200, '{"code":200,"data":[]}')) as post:
            self.assertEqual(client.school_list(), [])
        url, body, headers, timeout = post.call_args.args
        self.assertTrue(url.endswith("app/lisshtcool"))
        self.assertEqual(json.loads(body), {})
        self.assertNotIn("token", headers)
        self.assertEqual(headers["version"], "3.6.7-test")
        self.assertEqual(headers["sysVersion"], "15")
        self.assertEqual(headers["sign"], crypto.sign(int(headers["utc"]), headers["uuid"]))

    def test_select_school_requires_unique_exact_match(self):
        client = ApiClient()
        schools = [{"schoolName": "合肥工业大学", "schoolId": "100", "schoolUrl": "https://school.invalid/api/"},
                   {"schoolName": "合肥工业大学宣城校区", "schoolId": "101"}]
        client.select_school(schools, school_name="合肥工业大学")
        self.assertEqual(client.school_id, "100")
        self.assertEqual(client.base_url, "https://school.invalid/api/")
        for candidates, name in ((schools, "合肥"), (schools + schools[:1], "合肥工业大学")):
            with self.subTest(name=name), self.assertRaises(ApiError):
                client.select_school(candidates, school_name=name)

    def test_hfut_login_and_explicit_override(self):
        client = ApiClient(school_id="100")
        result = {"token": "fixture-token", "schoolInfo": {"schoolId": "100", "schoolUrl": "https://school.invalid/api/"}}
        with mock.patch.object(client, "call", return_value=result) as call:
            client.login("test-user", "test-password")
            self.assertEqual(call.call_args.args[0], "login/appLoginHGD")
            client.login("test-user", "test-password", path="login/custom")
            self.assertEqual(call.call_args.args[0], "login/custom")
        self.assertEqual(client.base_url, "https://school.invalid/api/")

    def test_missing_login_token_is_not_success(self):
        client = ApiClient()
        with mock.patch.object(client, "call", return_value={}):
            with self.assertRaises(ApiError):
                client.login("test-user", "test-password")

    def test_query_paths_match_apk_annotations(self):
        client = ApiClient()
        with mock.patch.object(client, "call", return_value=[]) as call:
            client.running_task()
            client.today_data()
            client.record_list()
        self.assertEqual([c.args[0] for c in call.call_args_list], [
            "run/getHomeRunInfo", "run/myInfoCrsRunInfo", "run/crsReocordInfoList"])

    def test_http_business_and_malformed_failures(self):
        client = ApiClient()
        for status, response in ((503, '{"code":200}'), (200, '{"code":401}'),
                                 (200, '{"code":0}'), (200, '[]'), (200, '<html>error</html>')):
            with self.subTest(status=status, response=response):
                with mock.patch("bumo.client._post", return_value=(status, response)):
                    with self.assertRaises(ApiError):
                        client.call("fixture", {})
