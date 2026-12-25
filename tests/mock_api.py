"""仅监听本机的测试服务；SM2 使用专属测试密钥，不请求官方服务。"""
import base64
import hashlib
import json
import gzip
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from bumo import crypto


class MockCampus:
    def __init__(self, clock=lambda: 0, fail_path=None, quoted_response=True, fail_code=403):
        self.clock = clock
        self.fail_path = fail_path
        self.fail_code = fail_code
        self.calls = []
        self.errors = []
        self.points = []
        self.finish = None
        self.quoted_response = quoted_response

    def __enter__(self):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                key = None
                try:
                    raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                    headers = {k.lower(): v for k, v in self.headers.items()}
                    for name in ("uuid", "utc", "sign", "sysversion", "version"):
                        assert headers.get(name), "missing header " + name
                    signed = "platform=android&utc=%s&uuid=%s&appsecret=%s" % (
                        headers["utc"], headers["uuid"], crypto.APP_SECRET)
                    assert headers["sign"] == hashlib.md5(signed.encode()).hexdigest(), "bad sign"
                    path = self.path.removeprefix("/api/")
                    envelope = json.loads(raw)
                    if path == "app/lisshtcool":
                        assert "cipherKey" not in envelope, "catalog must be plaintext"
                        assert "token" not in headers, "catalog must not send token"
                        payload = envelope
                    else:
                        encrypted_key = base64.b64decode(envelope["cipherKey"])
                        assert encrypted_key[0] == 4, "missing uncompressed SM2 prefix"
                        key = base64.b64decode(owner.sm2.decrypt(encrypted_key[1:]))
                        # 单层解密后必须直接是业务 JSON，额外填充会使 json.loads 失败。
                        cipher = crypto.CryptSM4()
                        cipher.set_key(key, crypto.SM4_DECRYPT)
                        decoded = cipher.crypt_ecb(base64.b64decode(envelope["content"]))
                        if path in ("run/splitPointCheating", "run/splitPointBreakpoint"):
                            assert decoded[:2] == b"\x1f\x8b", "point uploads must be gzipped"
                            decoded = gzip.decompress(decoded)
                        payload = json.loads(decoded)
                    owner.calls.append({"path": path, "headers": headers,
                                        "payload": payload, "time": owner.clock()})
                    status = 404 if path == "run/splitPoints" else 200
                    if status == 404:
                        response = {"code": 404, "msg": "legacy route removed"}
                    elif owner.fail_path == path:
                        response = {"code": owner.fail_code, "msg": "fixture rejection"}
                    else:
                        response = {"code": 200, "data": owner.respond(path, payload, headers)}
                except Exception as exc:
                    status = 200
                    owner.errors.append(str(exc))
                    response = {"code": 422, "msg": "fixture rejected malformed request"}
                body = json.dumps(response).encode()
                if key is not None:
                    if path == "run/crsReocordInfo":
                        body = gzip.compress(body)
                    cipher = crypto.CryptSM4()
                    cipher.set_key(key, crypto.SM4_ENCRYPT)
                    encrypted = base64.b64encode(cipher.crypt_ecb(body)).decode()
                    body = (json.dumps(encrypted) if owner.quoted_response else encrypted).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d/api/" % self.httpd.server_address[1]
        public = crypto._sm2.default_ecc_table["g"]
        self.sm2 = crypto._sm2.CryptSM2(private_key="1".rjust(64, "0"), public_key=public, mode=1)
        self.patch = mock.patch.object(crypto, "SERVER_PUBLIC_KEY",
                                      base64.b64encode(bytes.fromhex("04" + public)).decode())
        self.patch.start()
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.patch.stop()

    def respond(self, path, payload, headers):
        if path == "app/lisshtcool":
            return [{"schoolName": "合肥工业大学", "schoolId": "100", "schoolUrl": self.url}]
        if path == "login/appLoginHGD":
            assert payload == {"userName": "test-user", "password": "test-password",
                               "schoolId": "100", "type": "1"}, "bad login payload"
            return {"token": "fixture-token", "schoolInfo": {"schoolId": "100", "schoolUrl": self.url}}
        assert headers.get("token") == "fixture-token", "missing session"
        if path == "run/getHomeRunInfo":
            return {"raTargetNum": 7, "isMorning": "N", "cralist": [{
                "id": 77, "raType": "1", "raRunArea": "3",
                "raSingleMileageMin": 0.6, "raSingleMileageMax": 0.6,
                "raCadenceMin": 150, "raCadenceMax": 190}]}
        if path in ("run/myInfoCrsRunInfo", "run/crsReocordInfoList"):
            return []
        if path == "run/crsReocordInfo":
            return {"id": "fixture-record"}
        if path == "run/start":
            assert payload["raId"] == "77", "wrong task id"
            return {"id": "fixture-record", "recordStartTime": "2026-10-27 15:10:36", "canSport": "Y"}
        if path == "run/splitPointCheating":
            assert payload["crsRunRecordId"] == "fixture-record", "wrong record id"
            assert "StepNumber" in payload and "stepNumber" not in payload, "Gson field is case-sensitive"
            assert all("isRunMock" in p and "isMock" not in p for p in payload["cardPointList"]), "wrong point model"
            assert 0 <= payload["cardPointList"][-1]["runMileage"] <= 600, "fixture distance is 600 metres"
            assert 0 <= payload["cardPointList"][-1]["runTime"] <= 260, "fixture duration is about 240 seconds"
            self.points.append(payload)
            return {}
        if path == "run/finish":
            assert payload["raId"] == "77", "wrong finish task id"
            assert payload["id"] == "fixture-record", "finish must use the same record id"
            assert payload["recordStartTime"] == "2026-10-27 15:10:36", "finish must preserve server start time"
            assert payload["recordMileage"] == "0.60", "finish mileage is in kilometres"
            assert 230 <= int(payload["duration"]) <= 260, "finish duration is in seconds"
            assert 6.3 <= float(payload["recodePace"]) <= 7.3, "finish pace is in minutes/km"
            assert "scoreId" not in payload, "legacy finish payload"
            self.finish = payload
            return {}
        raise AssertionError("unexpected path " + path)
