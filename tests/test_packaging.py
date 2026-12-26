import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import prepare_android  # noqa: E402


class PackagingTest(unittest.TestCase):
    """构建脚本产出的源码目录必须是可直接跑的最小结构。"""

    @classmethod
    def setUpClass(cls):
        prepare_android.main()
        cls.build_dir = ROOT / "android" / "build_src"

    def test_entry_exists_and_imports_server(self):
        entry = self.build_dir / "main.py"
        self.assertTrue(entry.is_file())
        text = entry.read_text(encoding="utf-8")
        self.assertIn("from bumo.server import main", text)
        self.assertIn("main()", text)

    def test_package_and_assets_copied(self):
        for relative in ("bumo/__init__.py", "bumo/server.py", "bumo/engine.py",
                         "bumo/crypto.py", "bumo/assets/web/index.html",
                         "bumo/assets/web/style.css", "bumo/assets/web/app.js",
                         "bumo/assets/web/theme.css", "bumo/assets/web/shell.js",
                         "bumo/assets/web/floral.svg", "bumo/assets/web/flowers/startup.jpg",
                         "bumo/assets/web/flowers/bloom.jpg", "bumo/assets/web/fonts/BodoniModa-Regular.ttf",
                         "bumo/assets/web/fonts/OFL.txt", "bumo/assets/web/brand/lily-icon.png",
                         "bumo/assets/web/brand/lily-original.jpg", "bumo/assets/web/brand/lily.ico",
                         "bumo/assets/web/brand/lily-android.png",
                         "bumo/assets/web/vendor/mdui/mdui.css", "bumo/assets/web/vendor/mdui/mdui.global.js",
                         "bumo/assets/web/vendor/mdui/LICENSE.txt",
                         "bumo/assets/web/vendor/lucide/lucide.min.js", "bumo/assets/web/vendor/lucide/LICENSE.txt",
                         "bumo/assets/web/vendor/locate/L.Control.Locate.min.js",
                         "bumo/assets/web/vendor/locate/L.Control.Locate.min.css",
                         "bumo/assets/web/vendor/locate/LICENSE.txt",
                         "bumo/assets/web/map.html", "bumo/assets/web/map.js", "bumo/assets/web/map.css",
                         "bumo/assets/web/imagery.js", "bumo/assets/web/tile-error.svg",
                         "bumo/assets/web/vendor/providers/leaflet-providers.js",
                         "bumo/assets/web/vendor/providers/LICENSE.txt",
                         "bumo/assets/web/vendor/fallback/leaflet.tilelayer.fallback-src.js",
                         "bumo/assets/web/vendor/fallback/LICENSE.txt",
                         "bumo/assets/web/vendor/leaflet/leaflet.js",
                         "bumo/assets/web/vendor/leaflet/images/marker-icon.png",
                         "bumo/assets/web/vendor/leaflet/LICENSE.txt",
                         "bumo/assets/web/vendor/geoman/leaflet-geoman.js",
                         "bumo/assets/web/vendor/geoman/LICENSE.txt",
                         "bumo/vendor/coordtransform-LICENSE.txt",
                         "bumo/vendor/__init__.py",
                         "bumo/vendor/cacert.pem", "bumo/vendor/certifi-LICENSE.txt",
                         "bumo/vendor/gmssl/sm2.py"):
            self.assertTrue((self.build_dir / relative).is_file(), relative)

    def test_no_cache_dirs(self):
        self.assertFalse(list(self.build_dir.rglob("__pycache__")))


if __name__ == "__main__":
    unittest.main()
