# -*- coding: utf-8 -*-
"""把 src/bumo 组装成 python-for-android 能吃的源码目录。

p4a 要求 ``main.py`` 位于 ``source.dir`` 根，且该目录会被整体复制到应用私有目录、
加入 sys.path。因此这里做三件事：

1. 复制包（src/bumo -> android/build_src/bumo）；
2. 写一个只有两行的入口 main.py；
3. 清掉 __pycache__，避免带进上一个版本的解释器缓存。
"""
from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_SRC = ROOT / "src" / "bumo"
BUILD_DIR = ROOT / "android" / "build_src"

ENTRY = '''# -*- coding: utf-8 -*-
"""安卓入口：p4a 从这里启动 Python，随后由本地服务接管。"""
from bumo.server import main

main()
'''


def copy_tree(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "config.json", "protocol.local.json", "state.json", "device-identity.json", "route.json", "route-library.json", "route-defaults.json", "checkpoint-task.json", "map-search-cache.json", "*.log", ".disclaimer"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="准备安卓源码目录")
    parser.add_argument("--include-protocol-config", action="store_true",
                        help="从本机私有配置生成包含服务联调密钥的 APK 源码目录")
    args = parser.parse_args(argv if argv is not None else [])

    if not PACKAGE_SRC.is_dir():
        raise SystemExit("找不到包目录：%s" % PACKAGE_SRC)

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    copy_tree(PACKAGE_SRC, BUILD_DIR / "bumo")
    (BUILD_DIR / "main.py").write_text(ENTRY, encoding="utf-8")
    if args.include_protocol_config:
        import json
        import sys
        sys.path.insert(0, str(ROOT / "src"))
        from bumo.crypto import load_app_secret
        secret = load_app_secret()
        (BUILD_DIR / "bumo" / "protocol.local.json").write_text(
            json.dumps({"app_secret": secret}), encoding="utf-8")

    files = sum(1 for _ in BUILD_DIR.rglob("*") if _.is_file())
    print("已准备 %s（%d 个文件）" % (BUILD_DIR, files))
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
