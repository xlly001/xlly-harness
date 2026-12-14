# -*- coding: utf-8 -*-
"""autonomy_policy 回归：四态裁决、严格布尔、默认最保守、冲突取严、可审计。

运行：
    python -m unittest tests.autonomy_policy_test -v
    python -O -m unittest tests.autonomy_policy_test -v
    python tests/autonomy_policy_test.py

覆盖（与需求逐条对应）：
  1. 四态：三条规则分别产出 LOCAL_OK / NEED_REPORT / MUST_ASK；未注册动作在
     规则匹配层返回 UNKNOWN（绝不等同 LOCAL_OK），理由文案写明「未匹配任何规则」；
  2. 三个布尔维度严格校验：1 / 0 / "1" / "true" / "false" / None 一律
     InvalidFlagError(reason_code=invalid_flag)，bool 原值正常通过；
  3. 默认最保守：未匹配默认 MUST_ASK；strict_default 的 None / False / True
     三态可区分，strict 下 hard_reject=True，且 docstring 写明
     「这是默认裁决，不是替调用方拍板」；apply_default 的 None / False /
     True 同样三态分开（None 生效为 True 且有 Decision.apply_default 留痕），
     strict_default=True + apply_default=False 时规则匹配层优先（UNKNOWN）；
  4. 冲突取严：MUST_ASK > NEED_REPORT > LOCAL_OK，全部命中规则完整写入
     matched（每条带 rule_id 与自身裁决），不只留赢家；
  5. 可审计：decision / reason_code / matched / inputs 齐全；ALL_REASON_CODES
     与实际触发路径做集合相等断言；
  6. 不用内置 hash()：源码 AST 无 hash 调用，摘要走 sha256；
  7. 不 import os / time / 网络模块：inspect + AST 断言；
  8. i18n：10 语种齐全、占位符跨语种一致、辅助函数首参不叫 key。

被测模块无 I/O；测试仍把数据根指到临时目录并在退出时清理，避免包导入触碰
真实 data/。全部断言走 self.assert*，可在 python -O 下复跑。
"""
import ast
import atexit
import inspect
import os
import shutil
import string
import sys
import tempfile
import unittest

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-autonomy-policy-")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import autonomy_policy as AP  # noqa: E402


LANGS = frozenset({"zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt",
                   "zh-TW"})
FORBIDDEN_IMPORTS = frozenset({
    "os", "time", "socket", "ssl", "http", "urllib", "requests", "urllib3",
    "asyncio", "select", "selectors", "subprocess", "ctypes",
})
REQUIRED_DOC_PHRASE = "这是默认裁决，不是替调用方拍板"
REQUIRED_ENTRY_PHRASE = "调用方该用"


def make_spec(action, writes_state=False, spends_money=False,
              leaves_device=False):
    """测试用动作描述，三个维度默认全 False，按需覆盖。"""
    return AP.ActionSpec(action=action, writes_state=writes_state,
                         spends_money=spends_money,
                         leaves_device=leaves_device)


def make_rule(rule_id, decision, actions, conditions=None):
    return AP.Rule(rule_id=rule_id, decision=decision,
                   actions=frozenset(actions),
                   conditions=dict(conditions or {}))


def placeholders(template):
    """提取 ``{name}`` 形式的占位符集合（不含格式说明）。"""
    found = set()
    for _, field_name, _, _ in string.Formatter().parse(template):
        if field_name:
            found.add(field_name.split(":")[0].split("!")[0])
    return found


def called_names(tree):
    """AST 中所有被调用的裸函数名 / 方法名。"""
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            names.add(node.func.id)
        elif isinstance(node.func, ast.Attribute):
            names.add(node.func.attr)
    return names


def imported_roots(tree):
    """AST 中所有 import 的顶层模块名。"""
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                roots.add(node.module.split(".")[0])
    return roots


class FlagValidationTest(unittest.TestCase):
    """三个维度 / 各开关只接受真正的 bool。"""

    def _base(self):
        return {
            "action": "demo.action",
            "writes_state": False,
            "spends_money": False,
            "leaves_device": False,
        }

    def test_each_dimension_rejects_non_bool(self):
        bad_values = (1, 0, "1", "true", "false", None, 1.0, [])
        for name in AP.DIMENSIONS:
            for bad in bad_values:
                kwargs = self._base()
                kwargs[name] = bad
                with self.assertRaises(AP.InvalidFlagError) as ctx:
                    AP.ActionSpec(**kwargs)
                self.assertEqual(ctx.exception.reason_code, "invalid_flag")
                self.assertEqual(ctx.exception.field_name, name)
                self.assertEqual(ctx.exception.value, bad)

    def test_bool_values_accepted(self):
        for flag in (True, False):
            spec = AP.ActionSpec(action="demo.action", writes_state=flag,
                                 spends_money=flag, leaves_device=flag)
            self.assertIs(spec.writes_state, flag)
            self.assertIs(spec.spends_money, flag)
            self.assertIs(spec.leaves_device, flag)

    def test_from_mapping_rejects_non_bool(self):
        bad = {"action": "demo.action", "writes_state": "false",
               "spends_money": False, "leaves_device": False}
        with self.assertRaises(AP.InvalidFlagError) as ctx:
            AP.ActionSpec.from_mapping(bad)
        self.assertEqual(ctx.exception.reason_code, "invalid_flag")
        self.assertEqual(ctx.exception.field_name, "writes_state")

    def test_from_mapping_requires_all_fields(self):
        with self.assertRaises(ValueError) as ctx:
            AP.ActionSpec.from_mapping({"action": "demo.action"})
        self.assertIn("缺少字段", str(ctx.exception))

    def test_from_mapping_requires_mapping(self):
        with self.assertRaises(TypeError):
            AP.ActionSpec.from_mapping(["not", "a", "mapping"])

    def test_empty_action_rejected(self):
        with self.assertRaises(ValueError):
            make_spec("")
        with self.assertRaises(ValueError):
            make_spec("   ")

    def test_rule_condition_flag_is_strict(self):
        with self.assertRaises(AP.InvalidFlagError) as ctx:
            make_rule("r.bad", AP.LOCAL_OK, {"demo.action"},
                      {"leaves_device": 1})
        self.assertEqual(ctx.exception.reason_code, "invalid_flag")
        self.assertEqual(ctx.exception.field_name, "conditions.leaves_device")

    def test_rule_rejects_unknown_condition_dimension(self):
        with self.assertRaises(ValueError):
            make_rule("r.bad", AP.LOCAL_OK, {"demo.action"}, {"deletes": True})

    def test_rule_rejects_unknown_decision(self):
        with self.assertRaises(ValueError):
            make_rule("r.bad", AP.UNKNOWN, {"demo.action"})

    def test_rule_rejects_empty_actions(self):
        with self.assertRaises(ValueError):
            make_rule("r.bad", AP.LOCAL_OK, set())

    def test_policy_strict_default_flag_is_strict(self):
        with self.assertRaises(AP.InvalidFlagError) as ctx:
            AP.AutonomyPolicy([], strict_default=1)
        self.assertEqual(ctx.exception.reason_code, "invalid_flag")
        self.assertEqual(ctx.exception.field_name, "strict_default")

    def test_decide_apply_default_flag_is_strict(self):
        with self.assertRaises(AP.InvalidFlagError) as ctx:
            AP.AutonomyPolicy([]).decide(make_spec("x"), apply_default=1)
        self.assertEqual(ctx.exception.reason_code, "invalid_flag")
        self.assertEqual(ctx.exception.field_name, "apply_default")


class FourStateTest(unittest.TestCase):
    """四态裁决，UNKNOWN 绝不退化成 LOCAL_OK。"""

    def _policy(self):
        return AP.AutonomyPolicy([
            make_rule("r.read", AP.LOCAL_OK, {"fs.read"}),
            make_rule("r.sync", AP.NEED_REPORT, {"fs.sync"}),
            make_rule("r.delete", AP.MUST_ASK, {"fs.delete"}),
        ])

    def test_local_ok(self):
        d = self._policy().decide(make_spec("fs.read"))
        self.assertEqual(d.decision, AP.LOCAL_OK)
        self.assertEqual(d.reason_code, AP.REASON_RULE_LOCAL_OK)
        self.assertFalse(d.default_used)
        self.assertFalse(d.conflict)
        self.assertFalse(d.hard_reject)

    def test_need_report(self):
        d = self._policy().decide(make_spec("fs.sync"))
        self.assertEqual(d.decision, AP.NEED_REPORT)
        self.assertEqual(d.reason_code, AP.REASON_RULE_NEED_REPORT)

    def test_must_ask(self):
        d = self._policy().decide(make_spec("fs.delete"))
        self.assertEqual(d.decision, AP.MUST_ASK)
        self.assertEqual(d.reason_code, AP.REASON_RULE_MUST_ASK)

    def test_unregistered_action_is_unknown(self):
        """最要紧的一条：规则表里没有的动作 -> UNKNOWN，不是 LOCAL_OK。"""
        policy = self._policy()
        d = policy.evaluate(make_spec("net.upload"))
        self.assertEqual(d.decision, AP.UNKNOWN)
        self.assertNotEqual(d.decision, AP.LOCAL_OK)
        self.assertEqual(d.reason_code, AP.REASON_NO_RULE_MATCHED)
        self.assertIn("未匹配任何规则", d.reason)
        self.assertEqual(d.matched, ())
        self.assertFalse(d.default_used)

    def test_many_unregistered_actions_never_local_ok(self):
        policy = self._policy()
        for action in ("erp.export", "mail.send", "db.drop", "x"):
            d = policy.evaluate(make_spec(action))
            self.assertEqual(d.decision, AP.UNKNOWN, action)
            self.assertNotEqual(d.decision, AP.LOCAL_OK, action)

    def test_decide_without_default_is_unknown(self):
        d = self._policy().decide(make_spec("net.upload"), apply_default=False)
        self.assertEqual(d.decision, AP.UNKNOWN)
        self.assertEqual(d.reason_code, AP.REASON_NO_RULE_MATCHED)

    def test_evaluate_ignores_strict_default(self):
        policy = AP.AutonomyPolicy([], strict_default=True)
        self.assertEqual(policy.evaluate(make_spec("x")).decision, AP.UNKNOWN)

    def test_mapping_spec_is_accepted(self):
        d = self._policy().decide({
            "action": "fs.read",
            "writes_state": False,
            "spends_money": False,
            "leaves_device": False,
        })
        self.assertEqual(d.decision, AP.LOCAL_OK)

    def test_bad_spec_type_rejected(self):
        with self.assertRaises(TypeError):
            self._policy().decide("fs.read")


class DefaultDecisionTest(unittest.TestCase):
    """默认裁决最保守；strict_default 三态可区分。"""

    def test_default_unmatched_is_must_ask(self):
        policy = AP.AutonomyPolicy([make_rule("r.read", AP.LOCAL_OK,
                                             {"fs.read"})])
        d = policy.decide(make_spec("net.upload"))
        self.assertEqual(d.decision, AP.MUST_ASK)
        self.assertEqual(d.reason_code, AP.REASON_CONSERVATIVE_DEFAULT)
        self.assertTrue(d.default_used)
        self.assertFalse(d.hard_reject)
        self.assertEqual(d.matched, ())

    def test_fallback_is_the_strictest_actionable_state(self):
        policy = AP.AutonomyPolicy([])
        self.assertEqual(policy.fallback_decision, AP.MUST_ASK)
        self.assertEqual(policy.decide(make_spec("anything")).decision,
                         AP.MUST_ASK)

    def test_strict_default_three_states(self):
        implicit = AP.AutonomyPolicy([])
        self.assertFalse(implicit.strict_default_explicit)
        self.assertFalse(implicit.strict_default)

        explicit_off = AP.AutonomyPolicy([], strict_default=False)
        self.assertTrue(explicit_off.strict_default_explicit)
        self.assertFalse(explicit_off.strict_default)

        explicit_on = AP.AutonomyPolicy([], strict_default=True)
        self.assertTrue(explicit_on.strict_default_explicit)
        self.assertTrue(explicit_on.strict_default)

    def test_strict_default_rejects_unmatched(self):
        policy = AP.AutonomyPolicy([], strict_default=True)
        d = policy.decide(make_spec("net.upload"))
        self.assertEqual(d.decision, AP.MUST_ASK)
        self.assertEqual(d.reason_code, AP.REASON_STRICT_DEFAULT_REJECT)
        self.assertTrue(d.default_used)
        self.assertTrue(d.hard_reject)
        self.assertIn("strict_default", d.reason)

    def test_explicit_off_matches_implicit_behaviour(self):
        implicit = AP.AutonomyPolicy([]).decide(make_spec("x"))
        explicit = AP.AutonomyPolicy([], strict_default=False).decide(
            make_spec("x"))
        self.assertEqual(implicit.decision, explicit.decision)
        self.assertEqual(implicit.reason_code, explicit.reason_code)
        self.assertEqual(implicit.hard_reject, explicit.hard_reject)

    def test_docstring_states_default_is_not_a_decision_for_caller(self):
        self.assertIn(REQUIRED_DOC_PHRASE, AP.__doc__ or "")
        self.assertIn(REQUIRED_DOC_PHRASE, AP.AutonomyPolicy.__doc__ or "")

    def test_matched_rule_wins_over_default(self):
        policy = AP.AutonomyPolicy([make_rule("r.read", AP.LOCAL_OK,
                                             {"fs.read"})],
                                   strict_default=True)
        d = policy.decide(make_spec("fs.read"))
        self.assertEqual(d.decision, AP.LOCAL_OK)
        self.assertFalse(d.default_used)
        self.assertFalse(d.hard_reject)


class ApplyDefaultTriStateTest(unittest.TestCase):
    """apply_default 三态分开；与 strict_default 反向时规则匹配层优先。"""

    def _read(self, policy, spec, **kwargs):
        d = policy.decide(spec, **kwargs)
        return (d.decision, d.reason_code, d.default_used, d.apply_default,
                d.hard_reject)

    def test_four_readings(self):
        """漏传 / None / False / True 四种情形的真实返回。"""
        policy = AP.AutonomyPolicy([make_rule("r.read", AP.LOCAL_OK,
                                              {"fs.read"})])
        spec = make_spec("net.upload")
        omitted = self._read(policy, spec)
        explicit_none = self._read(policy, spec, apply_default=None)
        explicit_false = self._read(policy, spec, apply_default=False)
        explicit_true = self._read(policy, spec, apply_default=True)

        self.assertEqual(omitted, (AP.MUST_ASK,
                                   AP.REASON_CONSERVATIVE_DEFAULT,
                                   True, True, False))
        self.assertEqual(explicit_none, omitted)
        self.assertEqual(explicit_true, omitted)
        self.assertEqual(explicit_false, (AP.UNKNOWN,
                                          AP.REASON_NO_RULE_MATCHED,
                                          False, False, False))
        self.assertNotEqual(explicit_none, explicit_false)

    def test_false_still_honours_rules(self):
        policy = AP.AutonomyPolicy([make_rule("r.read", AP.LOCAL_OK,
                                              {"fs.read"})])
        d = policy.decide(make_spec("fs.read"), apply_default=False)
        self.assertEqual((d.decision, d.default_used, d.apply_default),
                         (AP.LOCAL_OK, False, False))

    def test_apply_default_false_beats_strict_default(self):
        policy = AP.AutonomyPolicy([], strict_default=True)
        d = policy.decide(make_spec("net.upload"), apply_default=False)
        self.assertEqual(d.decision, AP.UNKNOWN)
        self.assertEqual(d.reason_code, AP.REASON_NO_RULE_MATCHED)
        self.assertFalse(d.default_used)
        self.assertFalse(d.hard_reject)

    def test_both_reverse_combinations(self):
        """strict 开 + 默认层关 -> 规则层赢；strict 关 + 默认层开 -> 默认层赢。"""
        strict_on = AP.AutonomyPolicy([], strict_default=True).decide(
            make_spec("x"), apply_default=False)
        strict_off = AP.AutonomyPolicy([], strict_default=False).decide(
            make_spec("x"), apply_default=True)
        self.assertEqual(
            (strict_on.decision, strict_on.reason_code, strict_on.default_used,
             strict_on.hard_reject),
            (AP.UNKNOWN, AP.REASON_NO_RULE_MATCHED, False, False))
        self.assertEqual(
            (strict_off.decision, strict_off.reason_code,
             strict_off.default_used, strict_off.hard_reject),
            (AP.MUST_ASK, AP.REASON_CONSERVATIVE_DEFAULT, True, False))

    def test_rule_must_ask_and_default_must_ask_are_distinguishable(self):
        """同为 MUST_ASK：reason_code 与 default_used 必须能分开。"""
        rule_driven = AP.AutonomyPolicy(
            [make_rule("r.ask", AP.MUST_ASK, {"fs.delete"})]
        ).decide(make_spec("fs.delete"))
        default_driven = AP.AutonomyPolicy([]).decide(make_spec("fs.delete"))
        self.assertEqual(rule_driven.decision, default_driven.decision)
        self.assertNotEqual(rule_driven.reason_code,
                            default_driven.reason_code)
        self.assertNotEqual(rule_driven.default_used,
                            default_driven.default_used)
        self.assertEqual((rule_driven.reason_code, rule_driven.default_used),
                         (AP.REASON_RULE_MUST_ASK, False))
        self.assertEqual(
            (default_driven.reason_code, default_driven.default_used),
            (AP.REASON_CONSERVATIVE_DEFAULT, True))

    def test_evaluate_unknown_vs_decide_default(self):
        policy = AP.AutonomyPolicy(
            [make_rule("r.ask", AP.MUST_ASK, {"fs.delete"})])
        unknown = policy.evaluate(make_spec("net.upload"))
        fallback = policy.decide(make_spec("net.upload"))
        self.assertNotEqual(unknown.decision, fallback.decision)
        self.assertEqual(unknown.decision, AP.UNKNOWN)
        self.assertEqual(fallback.decision, AP.MUST_ASK)
        self.assertNotEqual(unknown.reason_code, fallback.reason_code)
        self.assertNotEqual(unknown.default_used, fallback.default_used)
        self.assertFalse(unknown.apply_default)
        self.assertTrue(fallback.apply_default)

    def test_docstrings_explain_entry_choice_and_priority(self):
        self.assertIn(REQUIRED_ENTRY_PHRASE, AP.__doc__ or "")
        decide_doc = AP.AutonomyPolicy.decide.__doc__ or ""
        self.assertIn("apply_default", decide_doc)
        self.assertIn("strict_default", decide_doc)
        self.assertIn("不是静默兜底", decide_doc)
        self.assertIn("evaluate", AP.AutonomyPolicy.evaluate.__doc__ or "")


class ConflictTest(unittest.TestCase):
    """冲突取严，matched 记录全部命中规则。"""

    def test_conflict_takes_must_ask_and_keeps_all(self):
        rules = [
            make_rule("r.local", AP.LOCAL_OK, {"deploy"}),
            make_rule("r.report", AP.NEED_REPORT, {"deploy"}),
            make_rule("r.ask", AP.MUST_ASK, {"deploy"}),
        ]
        d = AP.AutonomyPolicy(rules).decide(make_spec("deploy"))
        self.assertEqual(d.decision, AP.MUST_ASK)
        self.assertEqual(d.reason_code, AP.REASON_RULE_MUST_ASK)
        self.assertTrue(d.conflict)
        self.assertEqual(len(d.matched), 3)
        self.assertEqual(d.matched_rule_ids, ("r.ask", "r.local", "r.report"))
        by_id = {item.rule_id: item.decision for item in d.matched}
        self.assertEqual(by_id, {
            "r.local": AP.LOCAL_OK,
            "r.report": AP.NEED_REPORT,
            "r.ask": AP.MUST_ASK,
        })
        for item in d.matched:
            self.assertIsInstance(item.reason_code, str)
            self.assertTrue(item.reason_code)

    def test_need_report_beats_local_ok(self):
        rules = [
            make_rule("r.local", AP.LOCAL_OK, {"deploy"}),
            make_rule("r.report", AP.NEED_REPORT, {"deploy"}),
        ]
        d = AP.AutonomyPolicy(rules).decide(make_spec("deploy"))
        self.assertEqual(d.decision, AP.NEED_REPORT)
        self.assertTrue(d.conflict)
        self.assertEqual(len(d.matched), 2)

    def test_order_independent_and_deterministic(self):
        forward = [
            make_rule("r.b", AP.MUST_ASK, {"deploy"}),
            make_rule("r.a", AP.MUST_ASK, {"deploy"}),
        ]
        backward = list(reversed(forward))
        first = AP.AutonomyPolicy(forward).decide(make_spec("deploy"))
        second = AP.AutonomyPolicy(backward).decide(make_spec("deploy"))
        self.assertEqual(first.decision, second.decision)
        self.assertEqual(first.reason_code, second.reason_code)
        self.assertEqual(first.matched_rule_ids, second.matched_rule_ids)
        self.assertEqual(first.matched_rule_ids, ("r.a", "r.b"))

    def test_condition_filters_rule_out(self):
        policy = AP.AutonomyPolicy([
            make_rule("r.remote", AP.MUST_ASK, {"send"},
                      {"leaves_device": True}),
        ])
        local = policy.evaluate(make_spec("send", leaves_device=False))
        self.assertEqual(local.decision, AP.UNKNOWN)
        remote = policy.evaluate(make_spec("send", leaves_device=True))
        self.assertEqual(remote.decision, AP.MUST_ASK)
        self.assertEqual(remote.matched_rule_ids, ("r.remote",))

    def test_conditions_combine(self):
        policy = AP.AutonomyPolicy([
            make_rule("r.costly", AP.MUST_ASK, {"deploy"},
                      {"spends_money": True, "leaves_device": True}),
        ])
        self.assertEqual(
            policy.evaluate(make_spec("deploy", spends_money=True,
                                      leaves_device=False)).decision,
            AP.UNKNOWN)
        self.assertEqual(
            policy.evaluate(make_spec("deploy", spends_money=True,
                                      leaves_device=True)).decision,
            AP.MUST_ASK)

    def test_duplicate_rule_id_rejected(self):
        with self.assertRaises(ValueError):
            AP.AutonomyPolicy([
                make_rule("same", AP.LOCAL_OK, {"a"}),
                make_rule("same", AP.MUST_ASK, {"b"}),
            ])

    def test_non_rule_rejected(self):
        with self.assertRaises(TypeError):
            AP.AutonomyPolicy([object()])


class AuditTest(unittest.TestCase):
    """每条结果都可审计：inputs 原值、matched 明细、理由可渲染。"""

    def test_inputs_echo_original_flags(self):
        spec = make_spec("deploy", writes_state=True, spends_money=False,
                         leaves_device=True)
        d = AP.AutonomyPolicy([make_rule("r.deploy", AP.NEED_REPORT,
                                        {"deploy"})]).decide(spec)
        self.assertEqual(dict(d.inputs), {
            "writes_state": True,
            "spends_money": False,
            "leaves_device": True,
        })
        self.assertEqual(dict(d.inputs), spec.as_inputs())

    def test_inputs_are_a_copy(self):
        spec = make_spec("deploy", writes_state=True)
        policy = AP.AutonomyPolicy([])
        first = policy.decide(spec)
        first.inputs["writes_state"] = False
        second = policy.decide(spec)
        self.assertIs(second.inputs["writes_state"], True)

    def test_reason_is_rendered_not_a_code(self):
        d = AP.AutonomyPolicy([]).decide(make_spec("net.upload"))
        self.assertEqual(d.reason_code, AP.REASON_CONSERVATIVE_DEFAULT)
        self.assertNotEqual(d.reason, d.reason_code)
        self.assertIn("net.upload", d.reason)
        self.assertNotIn("{action}", d.reason)

    def test_all_reason_codes_have_a_trigger_path(self):
        seen = set()

        seen.add(AP.AutonomyPolicy(
            [make_rule("r.local", AP.LOCAL_OK, {"a"})]
        ).decide(make_spec("a")).reason_code)
        seen.add(AP.AutonomyPolicy(
            [make_rule("r.report", AP.NEED_REPORT, {"b"})]
        ).decide(make_spec("b")).reason_code)
        seen.add(AP.AutonomyPolicy(
            [make_rule("r.ask", AP.MUST_ASK, {"c"})]
        ).decide(make_spec("c")).reason_code)
        seen.add(AP.AutonomyPolicy(
            [make_rule("r.local", AP.LOCAL_OK, {"a"})]
        ).evaluate(make_spec("zzz")).reason_code)
        seen.add(AP.AutonomyPolicy(
            [make_rule("r.local", AP.LOCAL_OK, {"a"})]
        ).decide(make_spec("zzz")).reason_code)
        seen.add(AP.AutonomyPolicy(
            [], strict_default=True
        ).decide(make_spec("zzz")).reason_code)

        self.assertEqual(set(AP.ALL_REASON_CODES), seen)

    def test_rule_decision_maps_to_closed_reason_code(self):
        rules = [
            make_rule("r.local", AP.LOCAL_OK, {"a"}),
            make_rule("r.report", AP.NEED_REPORT, {"b"}),
            make_rule("r.ask", AP.MUST_ASK, {"c"}),
        ]
        policy = AP.AutonomyPolicy(rules)
        for action in ("a", "b", "c"):
            decision = policy.decide(make_spec(action)).reason_code
            self.assertIn(decision, AP.ALL_REASON_CODES)


class NoBuiltinHashTest(unittest.TestCase):
    """规则键 / 摘要不使用内置 hash()，改用 sha256。"""

    def setUp(self):
        self.tree = ast.parse(inspect.getsource(AP))

    def test_no_builtin_hash_call(self):
        self.assertNotIn("hash", called_names(self.tree))

    def test_no_round_call(self):
        self.assertNotIn("round", called_names(self.tree))

    def test_rules_digest_is_sha256_hex(self):
        policy = AP.AutonomyPolicy([
            make_rule("r.one", AP.LOCAL_OK, {"a", "b"}),
            make_rule("r.two", AP.MUST_ASK, {"c"},
                      {"leaves_device": True}),
        ])
        digest = policy.rules_digest()
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertEqual(digest, policy.rules_digest())

    def test_rules_digest_changes_with_content(self):
        local = AP.AutonomyPolicy([make_rule("r", AP.LOCAL_OK, {"a"})])
        ask = AP.AutonomyPolicy([make_rule("r", AP.MUST_ASK, {"a"})])
        other_action = AP.AutonomyPolicy([make_rule("r", AP.LOCAL_OK, {"b"})])
        self.assertNotEqual(local.rules_digest(), ask.rules_digest())
        self.assertNotEqual(local.rules_digest(), other_action.rules_digest())

    def test_empty_policy_digest_is_stable(self):
        self.assertEqual(AP.AutonomyPolicy([]).rules_digest(),
                         AP.AutonomyPolicy([]).rules_digest())


class ImportBoundaryTest(unittest.TestCase):
    """模块顶层不 import os / time / 网络模块。"""

    def test_no_forbidden_imports(self):
        tree = ast.parse(inspect.getsource(AP))
        self.assertEqual(imported_roots(tree) & FORBIDDEN_IMPORTS, set())

    def test_no_os_or_time_module_attributes(self):
        self.assertFalse(hasattr(AP, "os"))
        self.assertFalse(hasattr(AP, "time"))
        self.assertFalse(hasattr(AP, "socket"))

    def test_inspect_source_is_available(self):
        source = inspect.getsource(AP)
        self.assertIn("class AutonomyPolicy", source)


class I18nTest(unittest.TestCase):
    """10 语种齐全、占位符一致、辅助函数首参不叫 key。"""

    def test_ten_languages_present(self):
        self.assertEqual(len(AP.I18N_ENTRIES), len(AP.ALL_REASON_CODES))
        for text_key, entry in AP.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(LANGS), text_key)

    def test_placeholders_consistent_across_languages(self):
        for text_key, entry in AP.I18N_ENTRIES.items():
            expected = placeholders(entry["zh"])
            self.assertEqual(expected, {"action"}, text_key)
            for lang, text in entry.items():
                self.assertTrue(text.strip(), "%s/%s 为空" % (text_key, lang))
                self.assertEqual(placeholders(text), expected,
                                 "%s/%s 占位符不一致" % (text_key, lang))

    def test_format_helper_first_param_is_not_key(self):
        params = list(inspect.signature(AP.format_reason).parameters)
        self.assertTrue(params)
        self.assertNotEqual(params[0], "key")
        self.assertEqual(params[0], "reason_code")

    def test_formats_every_reason_in_every_language(self):
        for reason_code in AP.ALL_REASON_CODES:
            for lang in LANGS:
                text = AP.format_reason(reason_code, lang, action="demo.act")
                self.assertTrue(text)
                self.assertIn("demo.act", text,
                              "%s/%s 未替换占位符" % (reason_code, lang))
                self.assertNotIn("{action}", text)

    def test_unknown_reason_code_raises(self):
        with self.assertRaises(KeyError):
            AP.format_reason("not.a.reason", "zh", action="x")

    def test_unknown_language_falls_back_to_english(self):
        text = AP.format_reason(AP.REASON_NO_RULE_MATCHED, "xx",
                                action="demo.act")
        self.assertIn("demo.act", text)
        self.assertNotIn("{action}", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
