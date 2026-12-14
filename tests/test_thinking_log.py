"""thinking_log 测试（M5）。

运行：python tests/test_thinking_log.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import thinking_log as TL       # noqa: E402


class T(unittest.TestCase):
    def test_write_and_recent(self):
        p = TL.write("我在想：先看渲染代码", tag="reasoning")
        self.assertTrue(os.path.exists(p))
        tail = TL.recent(50)
        self.assertIn("先看渲染代码", tail)

    def test_empty_noop(self):
        TL.write("")
        TL.write("   ")

    def test_strip_thinking_tag(self):
        s = "答案在这里。<thinking>内部推理不该出现</thinking>结束。"
        out = TL.strip(s)
        self.assertNotIn("内部推理", out)
        self.assertIn("答案在这里", out)

    def test_strip_bracket(self):
        s = "正文开始\n[思考]\n这里是过程\n\n正文继续"
        out = TL.strip(s)
        self.assertNotIn("这里是过程", out)

    def test_strip_keeps_plain(self):
        s = "普通回复，没有思考标签"
        self.assertEqual(TL.strip(s), s)


if __name__ == "__main__":
    unittest.main(verbosity=2)
