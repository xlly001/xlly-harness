# -*- coding: utf-8 -*-
"""终端图形化聚合测试（run_quick 入口）。

驱动 ``tests/render/`` 下的全部用例：
- 原型迁移来的 121 项（canvas / charts / svg / caps / export）；
- 接入契约 ``test_bridge``（三态开关 / 数值列 / 窄屏 / 缓存）。

单独运行：``python tests/render_graphics_test.py``
也可直接用 unittest：``python -m unittest discover -s tests/render -v``
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

#: 原型迁移基线：少于这个数说明有用例在搬运中掉了。
BASELINE = 121


def main():
    start = os.path.join(HERE, "render")
    suite = unittest.TestLoader().discover(start, top_level_dir=start)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    assert result.testsRun >= BASELINE, (
        "图形化用例数不足：%d < %d" % (result.testsRun, BASELINE))
    if not result.wasSuccessful():
        return 1
    print("render graphics: %d tests OK" % result.testsRun)
    return 0


if __name__ == "__main__":
    sys.exit(main())
