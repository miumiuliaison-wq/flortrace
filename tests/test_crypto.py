import base64
import json
import unittest

from bumo import crypto


class SignTest(unittest.TestCase):
    def test_sign_is_stable(self):
        # 同一组输入必须得到同一签名，改 utc 必须变
        a = crypto.sign(1792736181, "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE")
        b = crypto.sign(1792736181, "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE")
        c = crypto.sign(1792736182, "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual(len(a), 32)

    def test_headers_carry_required_fields(self):
        headers = crypto.build_headers("token-x", "dev-1", "Xiaomi(MI 9)",
                                       utc=1792736181, uid="AAAA-BBBB")
        for key in ("Content-Type", "token", "isApp", "deviceId", "deviceName",
                    "version", "sysVersion", "platform", "uuid", "utc", "sign"):
            self.assertIn(key, headers)
        self.assertEqual(headers["platform"], "android")
        self.assertEqual(headers["utc"], "1792736181")
        self.assertEqual(headers["sign"], crypto.sign(1792736181, "AAAA-BBBB"))
        self.assertEqual(headers["uuid"], "AAAA-BBBB")

    def test_header_version_overrides(self):
        headers = crypto.build_headers("", "dev", "device", version="3.6.7-test", sys_version="15")
        self.assertEqual(headers["version"], "3.6.7-test")
        self.assertEqual(headers["sysVersion"], "15")
        self.assertEqual(headers["sign"], crypto.sign(int(headers["utc"]), headers["uuid"]))

    def test_uuid_is_upper(self):
        uid = crypto.make_uuid()
        self.assertEqual(uid, uid.upper())
        self.assertEqual(len(uid), 36)


class EnvelopeTest(unittest.TestCase):
    def test_sm4_independent_known_vector(self):
        # SM4 标准首块 681edf...；含一层 PKCS7 的整段由 OpenSSL 独立计算。
        key = bytes.fromhex("0123456789abcdeffedcba9876543210")
        expected = bytes.fromhex("681edf34d206965e86b3e94f536e4246002a8a4efa863ccad024ac0300bb40d2")
        self.assertEqual(base64.b64decode(crypto.sm4_encrypt_b64(key, key)), expected)
        self.assertEqual(crypto.sm4_decrypt_b64(key, base64.b64encode(expected).decode()), key)

    def test_sm4_has_exactly_one_padding_layer(self):
        for size in (0, 1, 15, 16, 17, 32):
            with self.subTest(size=size):
                encrypted = base64.b64decode(crypto.sm4_encrypt_b64(b"0123456789abcdef", b"x" * size))
                self.assertEqual(len(encrypted), (size // 16 + 1) * 16)

    def test_sm4_roundtrip(self):
        key = b"0123456789abcdef"
        text = b'{"hello":"world"}'
        blob = crypto.sm4_encrypt_b64(key, text)
        self.assertEqual(crypto.sm4_decrypt_b64(key, blob), text)

    def test_sm4_padding_for_block_multiple(self):
        key = b"0123456789abcdef"
        text = b"x" * 16
        blob = crypto.sm4_encrypt_b64(key, text)
        self.assertEqual(crypto.sm4_decrypt_b64(key, blob), text)

    def test_wrap_body_shape(self):
        envelope = crypto.wrap_body(json.dumps({"a": 1}))
        self.assertEqual(set(envelope), {"content", "cipherKey"})
        base64.b64decode(envelope["content"])
        cipher_key = base64.b64decode(envelope["cipherKey"])
        self.assertEqual(cipher_key[0], 0x04)       # 未压缩点前缀

    def test_gzip_variant_differs(self):
        plain = crypto.wrap_body(json.dumps({"a": 1}), gzip_first=False)
        zipped = crypto.wrap_body(json.dumps({"a": 1}), gzip_first=True)
        self.assertNotEqual(plain["content"], zipped["content"])


if __name__ == "__main__":
    unittest.main()
