# -*- coding: utf-8 -*-
"""``core/self_eval_gate.py`` 的评分器单测（2026-11-10）。

运行：``python -m unittest tests.self_eval_gate_scorer_test -v``（在 ``xlly-harness`` 下）
或：``python tests/self_eval_gate_scorer_test.py``

钉住四件事：
  1. **确定性**：同进程重复调用、以及不同 ``PYTHONHASHSEED`` 的两次进程运行，
     必须得到逐字节相同的报告；
  2. **严格上升**：持平默认拒绝，下降永远拒绝；``allow_tie=True`` 才放行持平，
     且必须留下 ``review_required`` 标记；
  3. **失败即闭合**：缺维度 / 非数值 / 越界 / 权重非法全部判「不合入」，
     且能点名维度与原始值，不把缺失读成 0 分或满分；
  4. **可复核**：被扣分维度带前后读数、加权影响与候选侧证据项。

注意：本测试只断言模块内的 i18n **key 映射**完整；词条本身按批次登记到
``xlly_harness/i18n.py`` 与 ``i18n_data/*.py``，本文件不修改语种数据，
因此不断言 ``missing_keys()`` —— 那会要求词条先落库，顺序上做不到。
"""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from xlly_harness.core import self_eval_gate as G  # noqa: E402

_MODULE_PATH = os.path.join(_ROOT, "xlly_harness", "core", "self_eval_gate.py")
_SAVED_DATA = []


def setUpModule():
    """隔离数据根（本模块不落盘，但保持与全仓测试一致的隔离约定）。"""
    _SAVED_DATA.append(os.environ.get("XLLY_DATA"))
    os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-selfevalgate-")


def tearDownModule():
    tmp = os.environ.get("XLLY_DATA", "")
    old = _SAVED_DATA.pop() if _SAVED_DATA else None
    if old is None:
        os.environ.pop("XLLY_DATA", None)
    else:
        os.environ["XLLY_DATA"] = old
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)


def flat(correctness=80.0, regression=80.0, maintainability=80.0,
         performance=80.0):
    """四维齐平的直接给分写法（顺序与模块无关）。"""
    return {
        "correctness": correctness,
        "regression": regression,
        "maintainability": maintainability,
        "performance": performance,
    }


class TestDeterminism(unittest.TestCase):
    def test_default_weights_are_declared_and_normalized(self):
        self.assertEqual(tuple(G.DEFAULT_WEIGHTS), G.DIMENSIONS)
        self.assertAlmostEqual(sum(G.DEFAULT_WEIGHTS.values()), 1.0, places=12)
        # 权重排序即风险排序：正确性 > 回归 > 可维护性 > 性能
        ordered = [G.DEFAULT_WEIGHTS[name] for name in G.DIMENSIONS]
        self.assertEqual(ordered, sorted(ordered, reverse=True))
        self.assertEqual(G.TIE_POLICY, "reject")

    def test_same_input_twice_same_score(self):
        profile = flat(73.5, 81.25, 66.0, 90.0)
        first = G.score(profile)
        second = G.score(profile)
        self.assertEqual(first, second)
        self.assertEqual(G.compare(profile, profile).as_dict(),
                         G.compare(profile, profile).as_dict())

    def test_input_key_order_does_not_change_report(self):
        before = flat(70.0, 75.0, 80.0, 85.0)
        after = flat(72.0, 75.0, 80.0, 85.0)
        shuffled = {"performance": 85.0, "maintainability": 80.0,
                    "correctness": 70.0, "regression": 75.0}
        self.assertEqual(G.compare(before, after).as_dict(),
                         G.compare(shuffled, after).as_dict())

    def test_same_score_under_different_hash_seeds(self):
        snippet = (
            "import json, sys;"
            "sys.path.insert(0, %r);"
            "from xlly_harness.core import self_eval_gate as G;"
            "a = {'correctness': 70.0, 'regression': 75.0,"
            "     'maintainability': 80.0, 'performance': 85.0};"
            "b = {'correctness': 71.0, 'regression': 75.0,"
            "     'maintainability': 80.0, 'performance': 90.0};"
            "print(json.dumps(G.compare(a, b).as_dict(), sort_keys=True))"
            % _ROOT
        )
        outputs = []
        for seed in ("0", "12345"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            proc = subprocess.run([sys.executable, "-c", snippet],
                                  capture_output=True, text=True, env=env,
                                  timeout=120, cwd=_ROOT)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            outputs.append(proc.stdout)
        self.assertEqual(outputs[0], outputs[1])

    def test_module_has_no_nondeterministic_imports(self):
        with open(_MODULE_PATH, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        roots = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.extend(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.append(node.module.split(".")[0])
        forbidden = {"random", "time", "datetime", "secrets", "uuid",
                     "os", "platform", "socket", "hashlib"}
        self.assertEqual(sorted(forbidden.intersection(roots)), [])


class TestDecision(unittest.TestCase):
    def test_strict_increase_merges(self):
        before = flat(88.0, 88.0, 88.0, 88.0)
        after = flat(91.0, 88.0, 88.0, 88.0)
        decision = G.compare(before, after)
        self.assertTrue(decision.merged)
        self.assertTrue(G.should_merge(before, after))
        self.assertEqual(decision.reason_code, G.REASON_MERGED)
        self.assertAlmostEqual(decision.total_delta, 1.35, places=9)
        self.assertFalse(decision.review_required)

    def test_tie_is_rejected_by_default(self):
        profile = flat(90.0, 90.0, 90.0, 90.0)
        decision = G.compare(profile, profile)
        self.assertFalse(decision.merged)
        self.assertFalse(G.should_merge(profile, profile))
        self.assertEqual(decision.reason_code, G.REASON_TIED)
        self.assertTrue(decision.tie)
        self.assertEqual(decision.total_delta, 0.0)
        # 拒绝持平时必须报「不允许合入」那条文案，不能报「已放行」
        self.assertEqual(decision.message_key,
                         G.REASON_MESSAGE_KEYS[G.REASON_TIED])
        # 持平被拒时不是「需要人工复核」，而是结论就是不合入
        self.assertFalse(decision.review_required)

    def test_tie_allowed_explicitly_still_needs_review(self):
        profile = flat(90.0, 90.0, 90.0, 90.0)
        decision = G.compare(profile, profile, allow_tie=True)
        self.assertTrue(decision.merged)
        self.assertTrue(decision.tie)
        self.assertTrue(decision.review_required)
        self.assertEqual(decision.reason_code, G.REASON_TIED)
        # 放行的持平必须走专用文案，否则 UI 会把「已放行」显示成「被拒绝」
        self.assertEqual(decision.message_key, G.TIED_ALLOWED_MESSAGE_KEY)
        self.assertNotEqual(decision.message_key,
                            G.REASON_MESSAGE_KEYS[G.REASON_TIED])

    def test_decrease_is_rejected_with_evidence(self):
        before = flat(90.0, 90.0, 90.0, 90.0)
        after = {
            "correctness": {"score": 60.0,
                            "evidence": ["suite: 3 failed / 812",
                                         "typecheck: 2 errors"]},
            "regression": 90.0,
            "maintainability": 90.0,
            "performance": 90.0,
        }
        decision = G.compare(before, after)
        self.assertFalse(decision.merged)
        self.assertEqual(decision.reason_code, G.REASON_DECREASED)
        self.assertLess(decision.total_delta, 0)
        self.assertEqual(decision.degraded_dimensions, ("correctness",))
        item = decision.deductions[0]
        self.assertEqual(item.before, 90.0)
        self.assertEqual(item.after, 60.0)
        self.assertEqual(item.delta, -30.0)
        self.assertEqual(item.evidence,
                         ("suite: 3 failed / 812", "typecheck: 2 errors"))

    def test_masked_regression_is_exposed_not_hidden(self):
        before = flat(70.0, 80.0, 80.0, 80.0)
        after = flat(80.0, 80.0, 80.0, 70.0)
        decision = G.compare(before, after)
        self.assertTrue(decision.merged)          # 总分 75.5 -> 79.0
        self.assertEqual(decision.masked_regressions, ("performance",))
        self.assertTrue(decision.review_required)
        self.assertEqual(decision.degraded_dimensions, ("performance",))

    def test_relative_weights_are_normalized(self):
        profile = flat(73.0, 64.0, 91.0, 55.0)
        relative = {"correctness": 4, "regression": 3,
                    "maintainability": 2, "performance": 1}
        decimal = {"correctness": 0.4, "regression": 0.3,
                   "maintainability": 0.2, "performance": 0.1}
        self.assertEqual(G.score(profile, weights=relative),
                         G.score(profile, weights=decimal))
        # 默认权重的 10 倍整数写法必须与默认权重等价（只是标尺不同）
        tenfold = {"correctness": 9, "regression": 6,
                   "maintainability": 3, "performance": 2}
        self.assertEqual(G.score(profile, weights=tenfold),
                         G.score(profile))

    def test_weighted_total_matches_weights(self):
        only_correctness = flat(100.0, 0.0, 0.0, 0.0)
        only_regression = flat(0.0, 100.0, 0.0, 0.0)
        only_maintainability = flat(0.0, 0.0, 100.0, 0.0)
        only_performance = flat(0.0, 0.0, 0.0, 100.0)
        self.assertEqual(G.score(only_correctness), 45.0)
        self.assertEqual(G.score(only_regression), 30.0)
        self.assertEqual(G.score(only_maintainability), 15.0)
        self.assertEqual(G.score(only_performance), 10.0)

    def test_custom_weights_change_the_decision(self):
        before = flat(70.0, 90.0, 80.0, 80.0)
        after = flat(80.0, 80.0, 80.0, 80.0)
        # 默认权重下 +10 正确性 -10 回归 = +4.5 - 3.0 > 0 -> 合入
        self.assertTrue(G.compare(before, after).merged)
        # 把回归权重抬到 9/12 = 0.75：+0.83 - 7.5 < 0 -> 拒绝
        regression_heavy = {"correctness": 1, "regression": 9,
                            "maintainability": 1, "performance": 1}
        self.assertFalse(
            G.compare(before, after, weights=regression_heavy).merged)


class TestFailClosed(unittest.TestCase):
    def test_missing_dimension_is_not_zero_or_full(self):
        before = flat(80.0, 80.0, 80.0, 80.0)
        after = {"correctness": 90.0, "regression": 90.0,
                 "maintainability": 90.0}
        decision = G.compare(before, after)
        self.assertFalse(decision.merged)
        self.assertEqual(decision.reason_code, G.REASON_MISSING)
        self.assertIsNone(decision.total_before)
        self.assertIsNone(decision.total_after)
        self.assertEqual(decision.degraded_dimensions, ("performance",))
        self.assertEqual(decision.deductions[0].status, "missing")

    def test_invalid_readings_fail_closed(self):
        before = flat()
        for bad in (True, "95", None, float("nan"), float("inf"), 101, -0.1):
            with self.subTest(bad=bad):
                after = flat(correctness=bad)
                decision = G.compare(before, after)
                self.assertFalse(decision.merged)
                self.assertEqual(decision.reason_code, G.REASON_INVALID)
                self.assertEqual(decision.degraded_dimensions, ("correctness",))
                self.assertEqual(decision.deductions[0].status, "invalid")

    def test_entry_mapping_without_score_is_invalid(self):
        before = flat()
        after = flat()
        after["correctness"] = {"evidence": ["no score here"]}
        decision = G.compare(before, after)
        self.assertFalse(decision.merged)
        self.assertEqual(decision.reason_code, G.REASON_INVALID)

    def test_unknown_dimension_is_invalid(self):
        before = flat()
        after = dict(flat(), extra=99.0)
        decision = G.compare(before, after)
        self.assertFalse(decision.merged)
        self.assertEqual(decision.reason_code, G.REASON_INVALID)

    def test_invalid_weights_fail_closed(self):
        before = flat()
        after = flat(correctness=99.0)
        cases = [
            {"correctness": 1, "regression": 1, "maintainability": 1},
            {"correctness": 1, "regression": 1, "maintainability": 1,
             "performance": 1, "mystery": 1},
            {"correctness": 0, "regression": 0, "maintainability": 0,
             "performance": 0},
            {"correctness": -1, "regression": 1, "maintainability": 1,
             "performance": 1},
            {"correctness": True, "regression": 1, "maintainability": 1,
             "performance": 1},
            "not-a-mapping",
        ]
        for weights in cases:
            with self.subTest(weights=weights):
                decision = G.compare(before, after, weights=weights)
                self.assertFalse(decision.merged)
                self.assertEqual(decision.reason_code, G.REASON_WEIGHTS)
                self.assertEqual(decision.deductions, ())

    def test_should_merge_never_raises(self):
        for before, after in ((None, None), ([], {}), ("x", 1),
                              ({"correctness": 80}, flat())):
            with self.subTest(before=before):
                self.assertFalse(G.should_merge(before, after))

    def test_score_raises_on_bad_input(self):
        with self.assertRaises(G.GateInputError) as ctx:
            G.score({"correctness": 90.0})
        self.assertEqual(ctx.exception.code, G.REASON_MISSING)
        self.assertEqual(ctx.exception.payload.get("dimensions"),
                         ("regression", "maintainability", "performance"))


class TestReportShape(unittest.TestCase):
    def test_report_is_json_serializable(self):
        decision = G.compare(flat(70.0, 80.0, 80.0, 80.0),
                             flat(80.0, 80.0, 80.0, 70.0))
        payload = json.loads(json.dumps(decision.as_dict(), sort_keys=True))
        self.assertIs(payload["merged"], True)
        self.assertEqual(payload["masked_regressions"], ["performance"])
        self.assertEqual(payload["deductions"][0]["dimension"], "performance")
        self.assertEqual(payload["deductions"][0]["label_key"],
                         "core.self_eval_gate.dim.performance")

    def test_reason_codes_all_have_i18n_keys(self):
        codes = (G.REASON_MERGED, G.REASON_TIED, G.REASON_DECREASED,
                 G.REASON_MISSING, G.REASON_INVALID, G.REASON_WEIGHTS)
        for code in codes:
            with self.subTest(code=code):
                self.assertTrue(
                    G.REASON_MESSAGE_KEYS[code].startswith(
                        "core.self_eval_gate."))
        self.assertEqual(sorted(G.REASON_MESSAGE_KEYS), sorted(codes))
        self.assertTrue(G.TIED_ALLOWED_MESSAGE_KEY.startswith(
            "core.self_eval_gate."))

    def test_dimension_labels_all_have_i18n_keys(self):
        self.assertEqual(tuple(G.DIMENSION_LABEL_KEYS), G.DIMENSIONS)
        for name, key in G.DIMENSION_LABEL_KEYS.items():
            with self.subTest(dimension=name):
                self.assertTrue(key.startswith("core.self_eval_gate.dim."))
        self.assertTrue(G.EVIDENCE_MISSING_KEY.startswith(
            "core.self_eval_gate."))
        self.assertTrue(G.MASKED_REGRESSION_KEY.startswith(
            "core.self_eval_gate."))

    def test_deductions_keep_evidence_order(self):
        evidence = ["z-last-check", "a-first-check"]
        before = flat(correctness=90.0)
        after = {
            "correctness": {"score": 50.0, "evidence": evidence},
            "regression": 80.0,
            "maintainability": 80.0,
            "performance": 80.0,
        }
        decision = G.compare(before, after)
        self.assertEqual(decision.deductions[0].evidence, tuple(evidence))


if __name__ == "__main__":
    unittest.main(verbosity=2)
