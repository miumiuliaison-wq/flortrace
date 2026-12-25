# -*- coding: utf-8 -*-
"""Windows 桌面端入口：双击运行（pythonw），数据放在本文件同级目录。"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "src"))

from bumo.gui import main  # noqa: E402  - 需要先把 src 加进 sys.path

if __name__ == "__main__":
    main(ROOT)
