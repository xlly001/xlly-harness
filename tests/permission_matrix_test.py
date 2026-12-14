#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/permission_matrix_test.py — D4.6 权限矩阵与哨兵（计划判据点名）。

矩阵：风险级 safe / caution / dangerous / critical × 模式 plan / manual / auto / full。
断言（每格的真值表）：
  1. gate() 是唯一裁决入口：plan 模式读工具区外路径 -> confirm（fail-closed）。
  2. plan 模式读工具工作区内路径 -> 不因路径被拦（回退 permission 裁决）。
  3. 非 plan 模式 -> 原样走 permission.decide（风险层在链内，sentinel 永不 safe）。
  4. unlock_all_tools 二次确认必触发（reason 非空 -> is_high_risk 恒真）。
  5. sentinel.evaluate：benign 高置信也只降一级、永不 safe（D4.6 钉死）。

用法：python tests/permission_matrix_test.py    （退出码 0 = 全通过）
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

HARNESS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if HARNESS not in sys.path:
    sys.path.insert(0, HARNESS)


class _MatrixBase(unittest.TestCase):
    """临时数据根：permission/workspace 都读 config.ROOT_DIR / SESSION_DIR。"""

    def setUp(self):
        from xlly_harness import config as cfg
        self._tmp = tempfile.TemporaryDirectory()
        self._old_vals = {}
        for attr in ("ROOT_DIR", "SESSION_DIR", "PLUGIN_DIR"):
            self._old_vals[attr] = getattr(cfg, attr, None)
            setattr(cfg, attr, self._tmp.name)
        # 工作区边界：ROOT_DIR 即工作区根（_default_root 是函数，包一层）
        from xlly_harness.safety import workspace as ws
        self._old_root = ws._default_root
        ws._default_root = lambda: self._tmp.name

    def tearDown(self):
        from xlly_harness import config as cfg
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
        # Windows 文件锁：logger 常驻句柄指向临时目录，先关再清理
        try:
            from xlly_harness import logger as _lg
            _lg._close_handle()
            _lg._close_turn_handle()
        except Exception:
            pass
        self._tmp.cleanup()


class GatesMatrix(_MatrixBase):

    def _in_ws(self, name):
        return os.path.join(self._tmp.name, name)

    def test_plan_read_outside_workspace_confirm(self):
        from xlly_harness.safety import gates
        outside = os.path.join(os.path.dirname(self._tmp.name), "..", "outside.txt")
        d = gates.gate("read_file", {"path": outside}, mode="plan")
        self.assertEqual(d["action"], "confirm")
        self.assertIn("工作区内", d["reason"])
        self.assertEqual(d["mode_gate"], "plan")

    def test_plan_read_inside_workspace_not_blocked_by_path(self):
        from xlly_harness.safety import gates
        inside = self._in_ws("inside.txt")
        with open(inside, "w", encoding="utf-8") as f:
            f.write("x")
        d = gates.gate("read_file", {"path": inside}, mode="plan")
        # 路径不是拦的原因；action 由 permission 裁决（读工具通常 allow/confirm 之一定义）
        self.assertNotIn("mode_gate", d)

    def test_plan_read_list_param_any_outside_confirm(self):
        from xlly_harness.safety import gates
        inside = self._in_ws("ok.txt")
        with open(inside, "w", encoding="utf-8") as f:
            f.write("x")
        outside = os.path.join(os.path.dirname(self._tmp.name), "nope.txt")
        d = gates.gate("list_dir", {"path_list": [inside, outside]}, mode="plan")
        self.assertEqual(d["action"], "confirm")
        self.assertIn("nope.txt", d["reason"])

    def test_non_plan_goes_to_permission(self):
        from xlly_harness.safety import gates
        d = gates.gate("read_file", {"path": self._in_ws("a.txt")}, mode="manual")
        self.assertNotIn("mode_gate", d)
        self.assertIn(d["action"], ("allow", "confirm"))

    def test_plan_active_detection_from_state(self):
        # mode 未显式传入时从模式状态读（懒加载）。默认非 plan -> 不拦。
        from xlly_harness.safety import gates
        d = gates.gate("read_file", {"path": self._in_ws("b.txt")})
        self.assertNotIn("mode_gate", d)


class UnlockAllGate(_MatrixBase):

    def test_unlock_all_requires_confirm(self):
        from xlly_harness.safety import double_confirm as dc
        from xlly_harness.safety import gates
        # reason 非空 => is_high_risk 恒真
        self.assertTrue(dc.is_high_risk("unlock_all_tools", {},
                                        reason="提权，需二次确认"))
        # 工具层接线：确认被拒时返回 [权限未通过]
        from xlly_harness.tools import discovery as D
        out = D._unlock_all()
        self.assertIn("权限未通过", out)


class SentinelNeverSafe(_MatrixBase):

    def test_high_confidence_benign_only_downgrades_one_level(self):
        from xlly_harness.safety import sentinel as S
        orig_review = S.review
        try:
            def fake_review(tool_name, args, **kw):
                return {"verdict": "benign", "confidence": 0.99,
                        "why": "高置信", "cached": False}
            S.review = fake_review
            S._cache.clear()
            r = S.evaluate("run_shell", {"command": "rm -rf /tmp/x"},
                           risk="dangerous", reason="递归删除")
            self.assertEqual(r["risk"], "caution")      # 只降一级
            self.assertNotEqual(r["risk"], "safe")      # 永不 safe
            self.assertTrue(r["adjusted"])

            S._cache.clear()
            r2 = S.evaluate("run_shell", {"command": "rm -rf /"},
                            risk="critical", reason="删除根路径")
            self.assertEqual(r2["risk"], "dangerous")
            self.assertNotEqual(r2["risk"], "safe")
        finally:
            S.review = orig_review

    def test_matrix_all_cells_no_safe_from_sentinel(self):
        # safe/caution/dangerous/critical 的语义复核路径：输入级即使最高
        # 置信也不会被 sentinel 抬到 safe（safe 只由 permission 原始裁决给）。
        from xlly_harness.safety import sentinel as S
        orig_review = S.review
        try:
            def fake_review(tool_name, args, **kw):
                return {"verdict": "benign", "confidence": 0.95,
                        "why": "ok", "cached": False}
            S.review = fake_review
            for risk in ("dangerous", "critical"):
                S._cache.clear()
                r = S.evaluate("run_shell", {"command": "ls -la"},
                               risk=risk, reason="r")
                self.assertNotEqual(r["risk"], "safe", risk)
                self.assertIn(r["risk"], ("caution", "dangerous"))
        finally:
            S.review = orig_review


if __name__ == "__main__":
    unittest.main(verbosity=2)
