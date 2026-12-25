"""回归真机闪退：先导入残缺的全局 gmssl，不能影响应用自己的算法包。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class ImportIsolationTest(unittest.TestCase):
    def test_preloaded_broken_global_package_cannot_shadow_vendor(self):
        source = Path(__file__).resolve().parents[1] / "src"
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "gmssl"
            fake.mkdir()
            (fake / "__init__.py").write_text("", encoding="utf-8")
            (fake / "sm2.py").write_text("raise ModuleNotFoundError(\"No module named 'Cryptodome'\")\n",
                                          encoding="utf-8")
            code = '''
import base64, sys
sys.path[:0] = sys.argv[1:3]
import gmssl
try:
    from gmssl import sm2
except ModuleNotFoundError:
    pass
else:
    raise AssertionError("broken fixture was not imported")
assert "gmssl" in sys.modules
from bumo import crypto, server
assert crypto._sm2.__name__ == "bumo.vendor.gmssl.sm2"
assert "gmssl.sm2" not in sys.modules
key = bytes.fromhex("0123456789abcdeffedcba9876543210")
expected = "681edf34d206965e86b3e94f536e4246002a8a4efa863ccad024ac0300bb40d2"
assert base64.b64decode(crypto.sm4_encrypt_b64(key, key)).hex() == expected
print("isolated imports and server startup imports passed")
'''
            result = subprocess.run([sys.executable, "-B", "-S", "-c", code, directory, str(source)],
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
