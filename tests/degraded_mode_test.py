# -*- coding: utf-8 -*-
"""degraded_mode 回归：三态由证据推出 + 降级必须说清楚 + 绝不假装分布式。

运行（Windows 实跑，三种跑法都要过）：
    cd xlly-harness
    python -m unittest tests.degraded_mode_test -v
    python tests\\degraded_mode_test.py
    python -O -m unittest tests.degraded_mode_test -v

覆盖（对应用户契约逐条落断言）：
  1. 三态 ``FULL_COOP`` / ``DEGRADED_LOCAL`` / ``FAILED`` 只由显式证据推出：
     ``FULL_COOP`` = 应走路径全完成（不是「完成过一条」）；``unreachable``
     是数据不是异常；``local_can_run=None`` 是「没算」→ 拒绝；
     ``path_status=None``（缺证据）与 ``{}``（显式全可达）分开处理；
     ``required_paths`` 是必填 keyword-only（漏传 = 原生 ``TypeError``），
     ``()`` 合法 = 本次无需协同（``FULL_COOP`` + ``is_empty``）；
  2. ``DEGRADED_LOCAL`` 的 ``notice`` 非空，且能读出「在哪些环节降级」：
     一条都没完成时说「本次没有协同成功」，部分完成时说「只完成了 X/Y」，
     两种话术不混用；``degraded_stages == ()`` 直接判实现错误；
  3. 能力损失清单必填：``None``（没计算）与 ``()``（算了、没损失）不同；
     ``FULL_COOP`` 时必须是空 tuple；
  4. 三路径全 ``unreachable`` 时不得出现 ``FULL_COOP``，且
     ``completed_remotely == 0``；``FULL_COOP`` + 零完成的组合构造即报错；
  5. ``recover()`` 只允许 ``DEGRADED_LOCAL → FULL_COOP``；``FAILED`` 必须先
     ``reset()``；跨态跳转报 ``InvalidTransition`` 且消息带「当前态 → 目标态」；
  6. 不 import ``time`` / ``os`` / 网络模块（AST 级断言），时间由调用方传入；
  7. i18n：10 语种齐全、占位符跨语种一致、辅助函数第一个形参不叫 ``key``。

纯离线：本模块不读配置、不落盘、不联网，因此无需数据根隔离。
"""
import ast
import inspect
import os
import string
import sys
import unittest

# 本文件在 ``<repo>/tests/`` 下：``__file__`` 剥两层即仓库根；挪进来之前它住在
# ``xlly_harness/tests/``，那一层要剥三层——层数少剥一层会指到仓库外面。
# ``python tests\degraded_mode_test.py`` 的 ``sys.path[0]`` 是 ``tests\``，不含
# 仓库根，所以引导不能省；``-m unittest`` 从仓库根跑时它是空操作。
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from xlly_harness.core import degraded_mode as DM  # noqa: E402

LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

#: 本模块全部 10 语种词条 key（与 I18N_ENTRIES 对账用）。
EXPECTED_KEYS = set(
    [DM._KEY_STATE_PREFIX + name for name in DM.STATES]
    + [DM._KEY_PATH_PREFIX + name for name in DM.COOP_PATHS]
    + [DM._KEY_CAPABILITY_PREFIX + name for name in (
        DM.CAPABILITY_REMOTE_DISPATCH, DM.CAPABILITY_REMOTE_APPROVAL,
        DM.CAPABILITY_CROSS_DEVICE_RESUME, DM.CAPABILITY_LOCAL_RUN)]
    + [DM._KEY_REASON_PREFIX + name for name in DM.REASON_CODES]
    + [DM.KEY_NOTICE_FULL_COOP, DM.KEY_NOTICE_NO_PATHS,
       DM.KEY_NOTICE_DEGRADED, DM.KEY_NOTICE_FAILED,
       DM.KEY_NOTICE_PARTIAL, DM.KEY_NOTICE_STAGES, DM.KEY_NOTICE_STALE,
       DM.KEY_LOSS_LINE, DM.KEY_LIST_SEPARATOR]
)


def _all_reachable():
    """三条协同路径都可达（没有完成记录）的证据底座。"""
    return {path: DM.PATH_REACHABLE for path in DM.COOP_PATHS}


def _evidence(**kw):
    """构造证据：显式声明「本次三条都该走」，三路径可达、本机能单跑。

    ``required_paths`` 在模块里没有缺省值，这里的缺省只是测试助手在替用例
    表达「本次世界是三条全走」；需要别的取值的用例必须自己传。
    """
    base = dict(required_paths=DM.COOP_PATHS, path_status=_all_reachable(),
                completed_paths=(), local_can_run=True)
    base.update(kw)
    return DM.CoordinationEvidence(**base)


def _a_loss(capability=DM.CAPABILITY_LOCAL_RUN,
            reason=DM.REASON_LOCAL_UNAVAILABLE, path=None):
    """构造一条合法的能力损失，供「直连构造结果对象」的用例使用。"""
    return DM.CapabilityLoss(capability, reason, path)


class StateDerivationTest(unittest.TestCase):
    """契约 1：三态只由显式证据推出。"""

    def test_partial_completion_is_degraded_not_full(self):
        # 1 条完成 + 2 条不可达：必须 DEGRADED_LOCAL，不许说成 FULL_COOP。
        got = DM.derive_state(_evidence(
            path_status={DM.PATH_DISPATCH: DM.PATH_REACHABLE,
                         DM.PATH_APPROVAL: DM.PATH_UNREACHABLE,
                         DM.PATH_RESUME: DM.PATH_UNREACHABLE},
            completed_paths=(DM.PATH_DISPATCH,)))
        self.assertEqual(got.status, DM.STATE_DEGRADED_LOCAL)
        self.assertEqual(got.completed_remotely, 1)
        self.assertEqual(got.degraded_stages, (DM.PATH_APPROVAL, DM.PATH_RESUME))
        self.assertEqual(len(got.capability_losses), 2)

    def test_full_coop_requires_every_required_path(self):
        got = DM.derive_state(_evidence(
            completed_paths=DM.COOP_PATHS))
        self.assertEqual(got.status, DM.STATE_FULL_COOP)
        self.assertEqual(got.completed_remotely, len(DM.COOP_PATHS))
        self.assertEqual(got.degraded_stages, ())
        self.assertEqual(got.capability_losses, ())
        self.assertTrue(got.notice.strip())

    def test_required_paths_can_be_narrowed(self):
        # 这次只应走 task dispatch：它完成即 FULL_COOP，不把审批/续跑算成降级。
        got = DM.derive_state(_evidence(
            required_paths=(DM.PATH_DISPATCH,),
            completed_paths=(DM.PATH_DISPATCH,)))
        self.assertEqual(got.status, DM.STATE_FULL_COOP)
        self.assertEqual(got.completed_remotely, 1)
        self.assertEqual(got.degraded_stages, ())

    def test_unfinished_required_paths_only(self):
        got = DM.derive_state(_evidence(required_paths=(DM.PATH_RESUME,)))
        self.assertEqual(got.status, DM.STATE_DEGRADED_LOCAL)
        self.assertEqual(got.degraded_stages, (DM.PATH_RESUME,))
        self.assertEqual(len(got.capability_losses), 1)

    def test_missing_required_paths_is_native_type_error(self):
        # 漏传就是缺参数：Python 原生 TypeError，不是自定义异常。
        with self.assertRaises(TypeError):
            DM.CoordinationEvidence(path_status=_all_reachable())

    def test_required_paths_is_keyword_only(self):
        with self.assertRaises(TypeError):
            DM.CoordinationEvidence(DM.COOP_PATHS)

    def test_empty_required_paths_means_no_cooperation(self):
        # 显式 () = 本次无需协同：空真的 FULL_COOP，不是「三条全走」。
        got = DM.derive_state(_evidence(required_paths=()))
        self.assertEqual(got.status, DM.STATE_FULL_COOP)
        self.assertTrue(got.is_empty)
        self.assertEqual(got.required_paths, ())
        self.assertEqual(got.completed_remotely, 0)
        self.assertEqual(got.degraded_stages, ())
        self.assertEqual(got.capability_losses, ())
        self.assertEqual(got.notice, DM.format_message(
            DM.KEY_NOTICE_NO_PATHS, lang="zh"))

    def test_two_required_paths_both_completed_is_full_coop(self):
        # 反证：不是「三条都对」的场景。只声明两条且都完成，必须 FULL_COOP；
        # 若模块偷偷缺省三条，这条会红——这正是它存在的意义。
        got = DM.derive_state(_evidence(
            required_paths=(DM.PATH_DISPATCH, DM.PATH_APPROVAL),
            completed_paths=(DM.PATH_DISPATCH, DM.PATH_APPROVAL)))
        self.assertEqual(got.status, DM.STATE_FULL_COOP)
        self.assertFalse(got.is_empty)
        self.assertEqual(got.completed_remotely, 2)
        self.assertEqual(got.required_paths,
                         (DM.PATH_DISPATCH, DM.PATH_APPROVAL))
        self.assertEqual(got.degraded_stages, ())

    def test_none_required_paths_is_rejected(self):
        with self.assertRaises(DM.IncompleteEvidence):
            _evidence(required_paths=None)

    def test_unknown_required_path_is_rejected(self):
        with self.assertRaises(DM.InconsistentEvidence):
            _evidence(required_paths=("teleport",))

    def test_completion_outside_required_is_rejected(self):
        with self.assertRaises(DM.InconsistentEvidence):
            _evidence(required_paths=(DM.PATH_DISPATCH,),
                      completed_paths=(DM.PATH_RESUME,))

    def test_full_coop_even_when_local_cannot_run(self):
        # 本机不能跑，但应走的全部在远端完成：仍是 FULL_COOP。
        got = DM.derive_state(_evidence(
            completed_paths=DM.COOP_PATHS, local_can_run=False))
        self.assertEqual(got.status, DM.STATE_FULL_COOP)
        self.assertEqual(got.completed_remotely, len(DM.COOP_PATHS))

    def test_all_unreachable_degrades_to_local_when_local_can_run(self):
        status = {path: DM.PATH_UNREACHABLE for path in DM.COOP_PATHS}
        got = DM.derive_state(_evidence(path_status=status, local_can_run=True))
        self.assertEqual(got.status, DM.STATE_DEGRADED_LOCAL)
        self.assertEqual(got.completed_remotely, 0)

    def test_all_unreachable_fails_when_local_cannot_run(self):
        status = {path: DM.PATH_UNREACHABLE for path in DM.COOP_PATHS}
        got = DM.derive_state(_evidence(path_status=status, local_can_run=False))
        self.assertEqual(got.status, DM.STATE_FAILED)
        self.assertEqual(got.completed_remotely, 0)

    def test_unreachable_is_data_not_exception(self):
        # 「连不上」必须作为数据被返回，而不是靠异常类型推断三态。
        status = {path: DM.PATH_UNREACHABLE for path in DM.COOP_PATHS}
        got = DM.derive_state(_evidence(path_status=status))
        self.assertIsInstance(got, DM.DegradationResult)

    def test_none_path_status_is_incomplete_evidence(self):
        # 「没告诉我哪些连不上」= 缺证据，不能推出任何态。
        with self.assertRaises(DM.IncompleteEvidence):
            DM.derive_state(_evidence(path_status=None))

    def test_empty_path_status_is_explicitly_all_reachable(self):
        # 「明确告诉我没有一条不可达」= 强结论：三路径均可达，只是都没完成。
        got = DM.derive_state(_evidence(path_status={}))
        self.assertEqual(got.status, DM.STATE_DEGRADED_LOCAL)
        reasons = {loss.reason_code for loss in got.capability_losses}
        self.assertEqual(reasons, {DM.REASON_NOT_COMPLETED})
        self.assertEqual(got.degraded_stages, DM.COOP_PATHS)

    def test_none_and_empty_path_status_are_distinct(self):
        # 一个抛缺证据，一个正常派生：这条就是「不许被 or 并成一回事」的读数。
        with self.assertRaises(DM.IncompleteEvidence):
            DM.derive_state(_evidence(path_status=None))
        self.assertEqual(
            DM.derive_state(_evidence(path_status={})).status,
            DM.STATE_DEGRADED_LOCAL)

    def test_partially_declared_status_marks_missing_as_unknown(self):
        got = DM.derive_state(_evidence(
            path_status={DM.PATH_DISPATCH: DM.PATH_REACHABLE,
                         DM.PATH_APPROVAL: DM.PATH_REACHABLE}))
        reasons = {loss.path: loss.reason_code for loss in got.capability_losses}
        self.assertEqual(reasons[DM.PATH_RESUME], DM.REASON_PATH_UNKNOWN)
        self.assertEqual(reasons[DM.PATH_DISPATCH], DM.REASON_NOT_COMPLETED)

    def test_reachable_but_not_completed_reports_not_completed(self):
        got = DM.derive_state(_evidence())
        self.assertEqual(got.status, DM.STATE_DEGRADED_LOCAL)
        reasons = {loss.reason_code for loss in got.capability_losses}
        self.assertEqual(reasons, {DM.REASON_NOT_COMPLETED})

    def test_local_can_run_none_is_incomplete_evidence(self):
        with self.assertRaises(DM.IncompleteEvidence):
            DM.derive_state(_evidence(local_can_run=None))

    def test_local_can_run_must_be_bool(self):
        for bad in (1, 0, "yes", "true"):
            with self.assertRaises(DM.InconsistentEvidence):
                _evidence(local_can_run=bad)

    def test_completion_on_unreachable_path_is_rejected(self):
        with self.assertRaises(DM.InconsistentEvidence):
            _evidence(path_status={DM.PATH_DISPATCH: DM.PATH_UNREACHABLE},
                      completed_paths=(DM.PATH_DISPATCH,))

    def test_completion_on_unknown_path_is_rejected(self):
        with self.assertRaises(DM.InconsistentEvidence):
            _evidence(path_status={DM.PATH_APPROVAL: DM.PATH_REACHABLE},
                      completed_paths=(DM.PATH_DISPATCH,))

    def test_unknown_path_name_is_rejected(self):
        with self.assertRaises(DM.InconsistentEvidence):
            _evidence(path_status={"disptach": DM.PATH_REACHABLE})

    def test_invalid_path_status_is_rejected(self):
        with self.assertRaises(DM.InconsistentEvidence):
            _evidence(path_status={DM.PATH_DISPATCH: "maybe"})

    def test_duplicate_completions_counted_once(self):
        got = DM.derive_state(_evidence(
            completed_paths=(DM.PATH_DISPATCH, DM.PATH_DISPATCH)))
        self.assertEqual(got.completed_remotely, 1)

    def test_non_evidence_input_is_type_error(self):
        with self.assertRaises(TypeError):
            DM.derive_state({"path_status": _all_reachable()})

    def test_status_for_unknown_path_raises(self):
        with self.assertRaises(DM.InconsistentEvidence):
            _evidence().status_for("nope")


class NoFakeDistributedTest(unittest.TestCase):
    """契约 4：绝不把「没连上」写成「已完成」。"""

    def test_all_three_unreachable_never_full_coop(self):
        status = {path: DM.PATH_UNREACHABLE for path in DM.COOP_PATHS}
        for local in (True, False):
            got = DM.derive_state(_evidence(path_status=status,
                                             local_can_run=local))
            self.assertIn(got.status, (DM.STATE_DEGRADED_LOCAL, DM.STATE_FAILED))
            self.assertEqual(got.completed_remotely, 0)
            self.assertFalse(
                got.status == DM.STATE_FULL_COOP and got.completed_remotely == 0,
                msg="FULL_COOP 与零完成同时成立是自相矛盾的")

    def test_full_coop_with_zero_completions_cannot_be_built(self):
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_FULL_COOP, notice="假装完成了",
                required_paths=DM.COOP_PATHS,
                degraded_stages=(), capability_losses=(),
                completed_remotely=0)

    def test_degraded_with_all_required_completed_cannot_be_built(self):
        # 应走的全完成了却报 DEGRADED_LOCAL：计数能对上，但结论自相矛盾。
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_DEGRADED_LOCAL, notice="x",
                required_paths=DM.COOP_PATHS,
                degraded_stages=(), capability_losses=(),
                completed_remotely=len(DM.COOP_PATHS))

    def test_empty_required_full_coop_can_be_built(self):
        # 本次无需协同：FULL_COOP 空真，零完成合法，is_empty 可读。
        got = DM.DegradationResult(
            status=DM.STATE_FULL_COOP, notice="无需协同",
            required_paths=(), degraded_stages=(),
            capability_losses=(), completed_remotely=0)
        self.assertTrue(got.is_empty)
        self.assertEqual(got.completed_remotely, 0)

    def test_partial_completion_can_be_built(self):
        # 1 条完成 + 2 条降级：这是合法的部分协同结论，不再被误挡。
        got = DM.DegradationResult(
            status=DM.STATE_DEGRADED_LOCAL, notice="1/3",
            required_paths=DM.COOP_PATHS,
            degraded_stages=(DM.PATH_APPROVAL, DM.PATH_RESUME),
            capability_losses=(_a_loss(DM.CAPABILITY_REMOTE_APPROVAL,
                                       DM.REASON_NOT_COMPLETED,
                                       DM.PATH_APPROVAL),),
            completed_remotely=1)
        self.assertEqual(got.completed_remotely, 1)
        self.assertEqual(got.degraded_stages, (DM.PATH_APPROVAL, DM.PATH_RESUME))

    def test_derived_full_coop_always_has_completions(self):
        got = DM.derive_state(_evidence(completed_paths=DM.COOP_PATHS))
        self.assertEqual(got.status, DM.STATE_FULL_COOP)
        self.assertGreater(got.completed_remotely, 0)


class NoticeTest(unittest.TestCase):
    """契约 2 / 3：降级说明与能力损失清单必须说清楚。"""

    def _degraded(self):
        status = {path: DM.PATH_UNREACHABLE for path in DM.COOP_PATHS}
        return DM.derive_state(_evidence(path_status=status))

    def test_degraded_notice_says_no_cooperation(self):
        got = self._degraded()
        self.assertEqual(got.status, DM.STATE_DEGRADED_LOCAL)
        self.assertTrue(got.notice.strip())
        self.assertIn("没有协同成功", got.notice)

    def test_degraded_notice_lists_every_stage(self):
        got = self._degraded()
        self.assertTrue(got.degraded_stages, msg="降级环节不能为空 tuple")
        for path in got.degraded_stages:
            label = DM.I18N_ENTRIES[DM._KEY_PATH_PREFIX + path]["zh"]
            self.assertIn(label, got.notice, msg=path)

    def test_degraded_capability_losses_have_reason_codes(self):
        got = self._degraded()
        self.assertEqual(len(got.capability_losses), len(DM.COOP_PATHS))
        for loss in got.capability_losses:
            self.assertIn(loss.reason_code, DM.REASON_CODES)
            self.assertIn(loss.path, DM.COOP_PATHS)
            self.assertIn(
                DM.I18N_ENTRIES[DM._KEY_CAPABILITY_PREFIX + loss.capability]["zh"],
                got.notice)

    def test_failed_notice_says_local_impossible(self):
        status = {path: DM.PATH_UNREACHABLE for path in DM.COOP_PATHS}
        got = DM.derive_state(_evidence(path_status=status, local_can_run=False))
        self.assertEqual(got.status, DM.STATE_FAILED)
        self.assertIn("无法执行", got.notice)

    def test_failed_losses_lead_with_local_run(self):
        status = {path: DM.PATH_UNREACHABLE for path in DM.COOP_PATHS}
        got = DM.derive_state(_evidence(path_status=status, local_can_run=False))
        self.assertEqual(len(got.capability_losses), len(DM.COOP_PATHS) + 1)
        first = got.capability_losses[0]
        self.assertEqual(first.capability, DM.CAPABILITY_LOCAL_RUN)
        self.assertEqual(first.reason_code, DM.REASON_LOCAL_UNAVAILABLE)
        self.assertIsNone(first.path)

    def test_full_coop_notice_mentions_stage_count(self):
        got = DM.derive_state(_evidence(completed_paths=DM.COOP_PATHS))
        self.assertIn(str(len(DM.COOP_PATHS)), got.notice)

    def test_partial_notice_reads_one_of_three(self):
        # 「三件里成了一件」必须能从 notice 里读出来，且不能说「没有协同成功」。
        got = DM.derive_state(_evidence(
            path_status={DM.PATH_DISPATCH: DM.PATH_REACHABLE,
                         DM.PATH_APPROVAL: DM.PATH_UNREACHABLE,
                         DM.PATH_RESUME: DM.PATH_UNREACHABLE},
            completed_paths=(DM.PATH_DISPATCH,)))
        self.assertEqual(got.status, DM.STATE_DEGRADED_LOCAL)
        self.assertIn("1/3", got.notice)
        self.assertNotIn("没有协同成功", got.notice)
        self.assertIn(DM.I18N_ENTRIES[DM._KEY_PATH_PREFIX + DM.PATH_APPROVAL]["zh"],
                      got.notice)

    def test_failed_partial_notice_does_not_claim_zero_cooperation(self):
        # FAILED 且完成了 1 条：措辞不能退化成「没有协同成功」。
        got = DM.derive_state(_evidence(
            path_status={DM.PATH_DISPATCH: DM.PATH_REACHABLE,
                         DM.PATH_APPROVAL: DM.PATH_UNREACHABLE,
                         DM.PATH_RESUME: DM.PATH_UNREACHABLE},
            completed_paths=(DM.PATH_DISPATCH,), local_can_run=False))
        self.assertEqual(got.status, DM.STATE_FAILED)
        self.assertNotIn("没有协同成功", got.notice)

    def test_notice_key_is_bound_to_status_and_counts(self):
        """文案不是调用方能挑的：每组 (status, completed, required) 唯一绑定一个词条。"""
        unreachable = {p: DM.PATH_UNREACHABLE for p in DM.COOP_PATHS}
        partial_status = {DM.PATH_DISPATCH: DM.PATH_REACHABLE,
                          DM.PATH_APPROVAL: DM.PATH_UNREACHABLE,
                          DM.PATH_RESUME: DM.PATH_UNREACHABLE}
        cases = (
            ("empty", _evidence(required_paths=()),
             dict(completed=0, required=0), DM.KEY_NOTICE_NO_PATHS),
            ("full", _evidence(completed_paths=DM.COOP_PATHS),
             dict(completed=3, required=3), DM.KEY_NOTICE_FULL_COOP),
            ("degraded", _evidence(path_status=unreachable),
             dict(completed=0, required=3), DM.KEY_NOTICE_DEGRADED),
            ("partial", _evidence(path_status=partial_status,
                                  completed_paths=(DM.PATH_DISPATCH,)),
             dict(completed=1, required=3), DM.KEY_NOTICE_PARTIAL),
            ("failed", _evidence(path_status=partial_status,
                                 completed_paths=(DM.PATH_DISPATCH,),
                                 local_can_run=False),
             dict(completed=1, required=3), DM.KEY_NOTICE_FAILED),
        )
        for label, evidence, params, expected in cases:
            got = DM.derive_state(evidence, lang="zh")
            head = DM.format_message(expected, lang="zh", **params)
            self.assertTrue(got.notice.startswith(head), msg=label)

    def test_notice_bindings_table_covers_all_five_keys(self):
        keys = tuple(key for key, _ in DM.NOTICE_BINDINGS)
        self.assertEqual(keys, (
            DM.KEY_NOTICE_NO_PATHS, DM.KEY_NOTICE_FULL_COOP,
            DM.KEY_NOTICE_DEGRADED, DM.KEY_NOTICE_PARTIAL,
            DM.KEY_NOTICE_FAILED))

    def test_degraded_with_empty_stages_is_implementation_error(self):
        # 空清单等于什么都没说：这条要能在构造处被挡住，而不是靠注释。
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_DEGRADED_LOCAL, notice="x",
                required_paths=DM.COOP_PATHS,
                degraded_stages=(), capability_losses=(_a_loss(),))

    def test_degraded_with_empty_losses_is_implementation_error(self):
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_DEGRADED_LOCAL, notice="x",
                required_paths=DM.COOP_PATHS,
                degraded_stages=DM.COOP_PATHS, capability_losses=())

    def test_none_losses_is_not_the_same_as_empty_tuple(self):
        # None = 未计算 = 实现错误；() = 算了、没有损失（仅 FULL_COOP 允许）。
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_FULL_COOP, notice="x",
                degraded_stages=(), capability_losses=None,
                required_paths=(DM.PATH_DISPATCH,), completed_remotely=1)
        ok = DM.DegradationResult(
            status=DM.STATE_FULL_COOP, notice="x",
            degraded_stages=(), capability_losses=(),
            required_paths=(DM.PATH_DISPATCH,), completed_remotely=1)
        self.assertEqual(ok.capability_losses, ())
        self.assertIsNotNone(ok.capability_losses)
        self.assertNotEqual(ok.capability_losses, None)
        self.assertIsInstance(ok.capability_losses, tuple)

    def test_full_coop_with_losses_is_implementation_error(self):
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_FULL_COOP, notice="x",
                degraded_stages=(), capability_losses=(_a_loss(),),
                required_paths=(DM.PATH_DISPATCH,), completed_remotely=1)

    def test_full_coop_with_stages_is_implementation_error(self):
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_FULL_COOP, notice="x",
                degraded_stages=(DM.PATH_DISPATCH,), capability_losses=(),
                required_paths=(DM.PATH_DISPATCH, DM.PATH_RESUME),
                completed_remotely=1)

    def test_blank_notice_is_implementation_error(self):
        for blank in ("", "   "):
            with self.assertRaises(DM.ImplementationError):
                DM.DegradationResult(
                    status=DM.STATE_DEGRADED_LOCAL, notice=blank,
                    required_paths=DM.COOP_PATHS,
                    degraded_stages=DM.COOP_PATHS,
                    capability_losses=(_a_loss(),))

    def test_unknown_status_is_implementation_error(self):
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status="pretend_ok", notice="x",
                required_paths=DM.COOP_PATHS,
                degraded_stages=DM.COOP_PATHS,
                capability_losses=(_a_loss(),))

    def test_bool_completed_count_is_rejected(self):
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_FULL_COOP, notice="x",
                required_paths=DM.COOP_PATHS,
                degraded_stages=(), capability_losses=(),
                completed_remotely=True)

    def test_unknown_stage_name_is_implementation_error(self):
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_DEGRADED_LOCAL, notice="x",
                required_paths=DM.COOP_PATHS,
                degraded_stages=("teleport",),
                capability_losses=(_a_loss(),))

    def test_unknown_capability_reason_is_implementation_error(self):
        with self.assertRaises(DM.ImplementationError):
            DM.CapabilityLoss(DM.CAPABILITY_LOCAL_RUN, "made_up_reason")

    def test_stale_without_age_is_implementation_error(self):
        with self.assertRaises(DM.ImplementationError):
            DM.DegradationResult(
                status=DM.STATE_DEGRADED_LOCAL, notice="x",
                required_paths=DM.COOP_PATHS,
                degraded_stages=DM.COOP_PATHS,
                capability_losses=(_a_loss(),), stale=True, age_s=None)


class TransitionTest(unittest.TestCase):
    """契约 5：降级的可逆性——只开两条迁移。"""

    def test_recover_from_degraded_reaches_full_coop(self):
        mode = DM.DegradedMode(DM.STATE_DEGRADED_LOCAL)
        self.assertEqual(mode.recover(), DM.STATE_FULL_COOP)
        self.assertEqual(mode.state, DM.STATE_FULL_COOP)

    def test_recover_from_failed_is_rejected_with_arrow_message(self):
        mode = DM.DegradedMode(DM.STATE_FAILED)
        with self.assertRaises(DM.InvalidTransition) as ctx:
            mode.recover()
        self.assertIn("failed → full_coop", str(ctx.exception))
        self.assertEqual(ctx.exception.from_state, DM.STATE_FAILED)
        self.assertEqual(ctx.exception.to_state, DM.STATE_FULL_COOP)
        self.assertEqual(mode.state, DM.STATE_FAILED)

    def test_failed_must_reset_then_recover(self):
        mode = DM.DegradedMode(DM.STATE_FAILED)
        self.assertEqual(mode.reset(), DM.STATE_DEGRADED_LOCAL)
        self.assertEqual(mode.recover(), DM.STATE_FULL_COOP)

    def test_reset_from_degraded_is_rejected(self):
        mode = DM.DegradedMode(DM.STATE_DEGRADED_LOCAL)
        with self.assertRaises(DM.InvalidTransition) as ctx:
            mode.reset()
        self.assertIn("degraded_local → degraded_local", str(ctx.exception))

    def test_recover_from_full_coop_is_rejected(self):
        mode = DM.DegradedMode(DM.STATE_FULL_COOP)
        with self.assertRaises(DM.InvalidTransition):
            mode.recover()

    def test_reset_from_full_coop_is_rejected(self):
        mode = DM.DegradedMode(DM.STATE_FULL_COOP)
        with self.assertRaises(DM.InvalidTransition):
            mode.reset()

    def test_unknown_initial_state_is_value_error(self):
        with self.assertRaises(ValueError):
            DM.DegradedMode("maybe")

    def test_from_result_accepts_derived_result(self):
        status = {path: DM.PATH_UNREACHABLE for path in DM.COOP_PATHS}
        got = DM.derive_state(_evidence(path_status=status))
        mode = DM.DegradedMode.from_result(got)
        self.assertEqual(mode.state, DM.STATE_DEGRADED_LOCAL)

    def test_from_result_rejects_other_types(self):
        with self.assertRaises(TypeError):
            DM.DegradedMode.from_result({"status": DM.STATE_FULL_COOP})


class StalenessTest(unittest.TestCase):
    """契约 6：时间由调用方传入；过期只追加提示，不篡改状态。"""

    def _ev(self, observed=100):
        return _evidence(observed_at=observed)

    def test_stale_evidence_adds_notice_but_keeps_state(self):
        got = DM.derive_state(self._ev(100), now=160, max_age_s=30)
        self.assertEqual(got.status, DM.STATE_DEGRADED_LOCAL)
        self.assertTrue(got.stale)
        self.assertEqual(got.age_s, 60.0)
        self.assertIn("过期", got.notice)

    def test_fresh_evidence_is_not_stale(self):
        got = DM.derive_state(self._ev(100), now=110, max_age_s=30)
        self.assertFalse(got.stale)
        self.assertEqual(got.age_s, 10.0)
        self.assertNotIn("过期", got.notice)

    def test_without_threshold_age_is_reported_but_not_stale(self):
        got = DM.derive_state(self._ev(100), now=160)
        self.assertFalse(got.stale)
        self.assertEqual(got.age_s, 60.0)

    def test_clock_skew_is_treated_as_stale(self):
        got = DM.derive_state(self._ev(100), now=50, max_age_s=30)
        self.assertTrue(got.stale)
        self.assertEqual(got.age_s, 0.0)

    def test_now_without_observed_at_is_incomplete(self):
        with self.assertRaises(DM.IncompleteEvidence):
            DM.derive_state(_evidence(observed_at=None), now=110)

    def test_max_age_without_now_is_incomplete(self):
        with self.assertRaises(DM.IncompleteEvidence):
            DM.derive_state(self._ev(100), max_age_s=30)

    def test_stale_full_coop_keeps_state_but_flags_is_stale(self):
        # 昨天的成功不是今天的保证：状态仍如实记 FULL_COOP（观测当时的事实），
        # 但 ``is_stale`` 必须为 True，且 notice 里能读出「过期」。
        got = DM.derive_state(
            _evidence(completed_paths=DM.COOP_PATHS, observed_at=100),
            now=160, max_age_s=30)
        self.assertEqual(got.status, DM.STATE_FULL_COOP)
        self.assertEqual(got.completed_remotely, len(DM.COOP_PATHS))
        self.assertTrue(got.stale)
        self.assertTrue(got.is_stale)
        self.assertEqual(got.age_s, 60.0)
        self.assertIn("过期", got.notice)

    def test_fresh_full_coop_is_not_stale(self):
        got = DM.derive_state(
            _evidence(completed_paths=DM.COOP_PATHS, observed_at=100),
            now=110, max_age_s=30)
        self.assertEqual(got.status, DM.STATE_FULL_COOP)
        self.assertFalse(got.stale)
        self.assertFalse(got.is_stale)
        self.assertNotIn("过期", got.notice)


class I18nTest(unittest.TestCase):
    """契约 7：10 语种词条齐全、占位符跨语种一致、形参不叫 key。"""

    def test_exactly_the_expected_keys_are_present(self):
        self.assertEqual(set(DM.I18N_ENTRIES), EXPECTED_KEYS)
        self.assertEqual(len(EXPECTED_KEYS), 23)

    def test_all_ten_languages_present_and_non_empty(self):
        self.assertEqual(tuple(DM.SUPPORTED_LANGS), LANGS)
        for msg_key, item in DM.I18N_ENTRIES.items():
            self.assertEqual(set(item), set(LANGS), msg=msg_key)
            for lang, text in item.items():
                self.assertTrue(text.strip(), msg="%s/%s" % (msg_key, lang))

    def test_placeholders_match_across_languages(self):
        fmt = string.Formatter()
        for msg_key, item in DM.I18N_ENTRIES.items():
            expected = None
            for lang, text in item.items():
                fields = {name for _, name, _, _ in fmt.parse(text) if name}
                if expected is None:
                    expected = fields
                self.assertEqual(fields, expected, msg="%s/%s" % (msg_key, lang))

    def test_notice_entries_carry_their_placeholders(self):
        fmt = string.Formatter()
        cases = {
            DM.KEY_NOTICE_NO_PATHS: set(),
            DM.KEY_NOTICE_FULL_COOP: {"completed"},
            DM.KEY_NOTICE_DEGRADED: {"required"},
            DM.KEY_NOTICE_PARTIAL: {"completed", "required"},
            DM.KEY_NOTICE_FAILED: {"completed", "required"},
            DM.KEY_NOTICE_STAGES: {"stages", "losses"},
            DM.KEY_NOTICE_STALE: {"age"},
            DM.KEY_LOSS_LINE: {"capability", "reason"},
        }
        for msg_key, expected in cases.items():
            for lang, text in DM.I18N_ENTRIES[msg_key].items():
                fields = {name for _, name, _, _ in fmt.parse(text) if name}
                self.assertEqual(fields, expected, msg="%s/%s" % (msg_key, lang))

    def test_three_degradation_notices_are_pairwise_distinct_in_all_languages(self):
        # 防止以后改文案把「零完成」「部分完成」「本机也不行」改成同一句。
        keys = (DM.KEY_NOTICE_DEGRADED, DM.KEY_NOTICE_PARTIAL,
                DM.KEY_NOTICE_FAILED)
        for lang in LANGS:
            rendered = [DM.format_message(
                msg_key, lang=lang, completed=1, required=3)
                for msg_key in keys]
            self.assertEqual(len(set(rendered)), 3, msg=lang)

    def test_degradation_notices_carry_numbers(self):
        # 「未全部成功」到底成了几个，必须能从文案里读出来。
        for lang in LANGS:
            degraded = DM.format_message(
                DM.KEY_NOTICE_DEGRADED, lang=lang, required=3)
            failed = DM.format_message(
                DM.KEY_NOTICE_FAILED, lang=lang, completed=1, required=3)
            self.assertIn("3", degraded, msg="degraded/%s" % lang)
            self.assertIn("1", failed, msg="failed/%s" % lang)
            self.assertIn("3", failed, msg="failed/%s" % lang)

    def test_format_message_first_parameter_is_not_key(self):
        params = list(inspect.signature(DM.format_message).parameters)
        self.assertEqual(params[0], "msg_key")
        self.assertNotEqual(params[0], "key")

    def test_format_message_renders_other_languages(self):
        text = DM.format_message(
            DM.KEY_NOTICE_STAGES, lang="ja", stages="A", losses="B")
        self.assertIn("A", text)
        self.assertIn("B", text)
        text_tw = DM.format_message(
            DM.KEY_NOTICE_FULL_COOP, lang="zh-TW", completed=2)
        self.assertIn("2", text_tw)

    def test_unknown_key_and_language_raise_key_error(self):
        with self.assertRaises(KeyError):
            DM.format_message("core.degraded_mode.not_exist")
        with self.assertRaises(KeyError):
            DM.format_message(DM.KEY_NOTICE_STAGES, lang="xx",
                              stages="A", losses="B")


class PurityTest(unittest.TestCase):
    """契约 6 / 红线：纯标准库、禁 time/os/网络、禁 round、行数上限。"""

    ALLOWED_TOP_LEVEL = {"__future__", "dataclasses", "typing"}

    def _source(self):
        return inspect.getsource(DM)

    def _tree(self):
        return ast.parse(self._source())

    def test_only_allowed_stdlib_imports(self):
        for node in ast.walk(self._tree()):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [(node.module or "").split(".")[0]]
            for name in names:
                self.assertIn(name, self.ALLOWED_TOP_LEVEL, msg=name)

    def test_no_forbidden_modules_bound(self):
        for name in ("time", "os", "socket", "urllib", "http", "asyncio",
                     "requests", "platform"):
            self.assertFalse(hasattr(DM, name), msg=name)

    def test_no_round_call(self):
        for node in ast.walk(self._tree()):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "round")

    def test_file_and_function_size_limits(self):
        self.assertLessEqual(len(self._source().splitlines()), 1200)
        for node in ast.walk(self._tree()):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = node.end_lineno - node.lineno + 1
                self.assertLessEqual(length, 120, msg=node.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
