"""Spinner / LogBuffer 测试（M5，非 TTY 逻辑，不依赖真实终端）。

运行：python tests/test_spinner.py
"""
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli.spinner import Spinner, LogBuffer, FRAMES, OK_MARK, FAIL_MARK  # noqa: E402


class T(unittest.TestCase):
    def test_disabled_notty(self):
        # 非 TTY 流：不产生动画字符
        s = io.StringIO()
        sp = Spinner("测试", stream=s, enabled=False)
        sp.start(); sp.finish(True)
        self.assertEqual(s.getvalue(), "")

    def test_enabled_writes_single_line(self):
        # 强制开启（伪 TTY）：finish 后应只留一行 ✓ 结果，且含清行转义
        s = io.StringIO()
        sp = Spinner("改文件", stream=s, enabled=True, interval=0.01)
        sp.start()
        sp.finish(True)
        out = s.getvalue()
        self.assertIn(OK_MARK, out)
        self.assertIn("\r\x1b[K", out)       # 原地清行
        self.assertTrue(out.endswith("\n"))

    def test_finish_fail(self):
        s = io.StringIO()
        sp = Spinner("跑命令", stream=s, enabled=True, interval=0.01)
        sp.start(); sp.finish(False)
        self.assertIn(FAIL_MARK, s.getvalue())

    def test_context_manager_ok(self):
        s = io.StringIO()
        with Spinner("任务", stream=s, enabled=True, interval=0.01):
            pass
        self.assertIn(OK_MARK, s.getvalue())

    def test_context_manager_exception(self):
        s = io.StringIO()
        try:
            with Spinner("任务", stream=s, enabled=True, interval=0.01):
                raise ValueError("boom")
        except ValueError:
            pass
        self.assertIn(FAIL_MARK, s.getvalue())

    def test_frames_present(self):
        self.assertIn("⠋", FRAMES)
        self.assertGreaterEqual(len(FRAMES), 8)

    # ── LogBuffer ────────────────────────────────────
    def test_logbuffer_capture(self):
        lb = LogBuffer()
        lb.write("line1\n")
        lb.write("line2\n")
        lb.write("line3")
        self.assertEqual(lb.count(), 3)
        self.assertIn("line3", lb.summary())
        full = lb.drain()
        self.assertIn("line1", full)
        self.assertEqual(lb.count(), 0)      # drain 后清空

    def test_logbuffer_ring(self):
        lb = LogBuffer(limit_lines=3)
        for i in range(5):
            lb.write("l%d\n" % i)
        # 上限 3，保留最近
        self.assertLessEqual(len(lb.drain().splitlines()), 4)  # 3 行 + 截断提示

    def test_logbuffer_writable(self):
        lb = LogBuffer()
        self.assertTrue(lb.writable())


if __name__ == "__main__":
    unittest.main(verbosity=2)
