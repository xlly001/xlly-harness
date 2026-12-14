#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/permission_option_semantics_test.py — 审批回复的「选项集合语义」回归。

背景（手机线实测，2026-11-16）
------------------------------
`safety/permission.py::request_approval` 曾把 `opts` 里的**每一个**选项都并进
批准集合：

    _approve = set(opts) | {"批准", "1", "y", "Y", "yes", "是", "同意", "允许"}

而 `opts` 固定是 `["批准", "拒绝"]`（目标模式为 `human_judgment.option_labels()`
的本地化两项：「批准这一次 / 拒绝并暂停」）。于是用户回「拒绝」也命中批准集合
—— **点拒绝反而执行了工具**。手机线实测复现，本仓 HEAD（9ca19459）同样存在。

本测试把口径钉死（谁改回来谁红）：
  ① 只有 `opts[0]` 算批准；`opts[1:]` 一律拒绝，且**先于**任何宽松匹配；
  ② 肯定词表（批准/同意/允许/1/yes…）只加批准，不覆盖已声明的拒绝选项；
  ③ 两面行为：拒绝 → 工具真的没执行、原因如实回传；允许 → 正常执行；
  ④ 将来加「暂停」等第三选项时，第三项也必须算拒绝，不许被前缀/词表放行。

用法：python tests/permission_option_semantics_test.py    （退出码 0 = 全通过）
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

HARNESS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if HARNESS not in sys.path:
    sys.path.insert(0, HARNESS)


class _SandboxBase(unittest.TestCase):
    """临时数据根 + 固定档位，避免测试碰到真实 data/ 与用户档位。"""

    def setUp(self):
        from xlly_harness import config as cfg
        from xlly_harness.safety import permission as P
        from xlly_harness.tools import ask_tools as ASK

        self._tmp = tempfile.TemporaryDirectory()
        self._old_vals = {}
        for attr in ("ROOT_DIR", "SESSION_DIR", "PLUGIN_DIR"):
            self._old_vals[attr] = getattr(cfg, attr, None)
            setattr(cfg, attr, self._tmp.name)
        # 工作区边界：ROOT_DIR 即工作区根（_default_root 是函数，包一层）
        from xlly_harness.safety import workspace as ws
        self._old_root = ws._default_root
        ws._default_root = lambda: self._tmp.name
        # 档位 manual：只读放行、写操作一律要问 —— 让审批路径确定发生
        cfg.PERMISSION_LEVEL = "manual"
        P.clear_approved()
        ASK.clear_hook()

    def tearDown(self):
        from xlly_harness import config as cfg
        from xlly_harness.safety import permission as P
        from xlly_harness.tools import ask_tools as ASK
        for attr, val in self._old_vals.items():
            if val is not None:
                setattr(cfg, attr, val)
            else:
                try:
                    delattr(cfg, attr)
                except AttributeError:
                    pass
        from xlly_harness.safety import workspace as ws
        ws._default_root = self._old_root
        P.clear_approved()
        ASK.clear_hook()
        # Windows 文件锁：logger 常驻句柄指向临时目录，先关再清理
        try:
            from xlly_harness import logger as _lg
            _lg._close_handle()
            _lg._close_turn_handle()
        except Exception:
            pass
        self._tmp.cleanup()

    def _hook_answering(self, text):
        """装一条通道：收到 ask_user 就立刻回 `text`。"""
        from xlly_harness.tools import ask_tools as ASK

        def _hook(event, data):
            if str(event) == "ask_user":
                ASK.submit_answer(text)
        ASK.set_hook(_hook)


class OptionSemanticsPure(unittest.TestCase):
    """`_answer_kind(raw, opts)` 的真值表：选项集合 ≠ 批准集合。"""

    def setUp(self):
        from xlly_harness.safety.permission import _answer_kind as K
        self.K = K

    def test_reject_label_is_deny_not_approve(self):
        # 这条就是手机线抓到的缺陷：opts 里的「拒绝」曾被当成批准词
        self.assertEqual(self.K("拒绝", ["批准", "拒绝"]), "deny")
        self.assertEqual(self.K("批准", ["批准", "拒绝"]), "approve")

    def test_localized_labels_follow_index_zero(self):
        zh = ["批准这一次", "拒绝并暂停"]
        self.assertEqual(self.K(zh[0], zh), "approve")
        self.assertEqual(self.K(zh[1], zh), "deny")
        en = ["Approve once", "Reject and pause"]
        self.assertEqual(self.K(en[0], en), "approve")
        self.assertEqual(self.K(en[1], en), "deny")
        # 大小写不同的拒绝原文也必须算拒绝（fail-closed 方向）
        self.assertEqual(self.K("reject and pause", en), "deny")

    def test_future_third_option_is_deny(self):
        # 将来加「暂停」也不能被宽松匹配放行
        opts = ["执行", "拒绝", "暂停"]
        self.assertEqual(self.K("执行", opts), "approve")
        self.assertEqual(self.K("拒绝", opts), "deny")
        self.assertEqual(self.K("暂停", opts), "deny")

    def test_approve_wordlist_still_works(self):
        opts = ["批准", "拒绝"]
        for word in ("批准", "批准这一次", "同意", "允许", "1", "y", "Y",
                     "yes", "是", "Approve", "approve once"):
            self.assertEqual(self.K(word, opts), "approve", word)

    def test_numeric_index_and_free_text(self):
        opts = ["批准", "拒绝"]
        self.assertEqual(self.K("1", opts), "approve")
        self.assertEqual(self.K("2", opts), "deny")
        self.assertEqual(self.K("", opts), "")
        self.assertEqual(self.K("我再想想", opts), "deny")


class ApprovalTwoSidesEndToEnd(_SandboxBase):
    """真正走 registry.execute：拒绝 → 没写盘；允许 → 正常写盘。"""

    def _target(self, name="probe.txt"):
        return os.path.join(self._tmp.name, name)

    def test_deny_really_skips_tool_and_reports_reason(self):
        from xlly_harness.tools import registry as R
        p = self._target("deny.txt")
        self._hook_answering("拒绝")
        out = R.execute("write_file", {"path": p, "content": "should-not-land"})
        self.assertIn("权限未通过", out)
        self.assertIn("用户拒绝（原话：拒绝）", out)
        self.assertFalse(os.path.exists(p), "拒绝后文件不该出现：%s" % p)

    def test_approve_really_executes_tool(self):
        from xlly_harness.tools import registry as R
        p = self._target("approve.txt")
        self._hook_answering("批准")
        out = R.execute("write_file", {"path": p, "content": "landed"})
        self.assertNotIn("权限未通过", out)
        self.assertTrue(os.path.exists(p), "批准后文件应存在：%s" % p)
        with open(p, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "landed")

    def test_localized_reject_label_pauses_goal(self):
        """目标模式用本地化选项时，回拒绝标签也必须算拒绝并登记暂停。"""
        from xlly_harness import turn_context as TC
        from xlly_harness.safety import human_judgment as HJ
        from xlly_harness.safety import permission as P

        labels = HJ.option_labels()
        self.assertEqual(len(labels), 2, labels)
        self._hook_answering(labels[1])
        with TC.bind(TC.new(turn_id="t-opt-localized", goal_auto="1")):
            HJ.clear_pending()
            ok, msg = P.request_approval(
                "write_file", {"path": self._target("paused.txt"), "content": "x"},
                {"action": "confirm", "level": "manual", "reason": "测试"},
                timeout=5, goal_auto=True)
            self.assertFalse(ok, msg)
            self.assertTrue((HJ.peek_pending() or {}).get("tool"), "应登记暂停")
            HJ.clear_pending()


if __name__ == "__main__":
    unittest.main(verbosity=2)
