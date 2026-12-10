"""Basalt 启动器入口（按路径执行也能找到 launcher 包，供注册表自启与快捷方式使用）。"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from launcher.main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
