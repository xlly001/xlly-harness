# -*- coding: utf-8 -*-
"""`python -m xlly_harness.boot` 统一入口（D6.1 四平台启动器共用）。

计划判据：各平台启动器统一调 `python -m xlly_harness.boot`；
这里转发到 bootstrap.main（真正的启动逻辑），参数原样透传。
"""
from __future__ import annotations

import sys

from .bootstrap import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
