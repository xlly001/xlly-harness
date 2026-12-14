# -*- coding: utf-8 -*-
"""断点续跑检查点（core/checkpoint.py）回归测试。

覆盖：
  A. 往返一致性：写盘再读回，逐字段相等；
  B. 原子写入：模拟写到一半抛异常，原文件仍是旧内容且无临时文件残留；
  C. 三档恢复语义：全部成功 / 部分完成（含 skipped 必须显式配置）/ 有 running；
  D. fail-closed：JSON 截断、缺必填字段、schema/版本不符均拒绝加载；
  E. 跨设备：设备标识不同不被误判为不兼容；
  F. 不可序列化：句柄与环引用都抛 CheckpointError 并点名键路径；
  G. 写入占用：Windows 读者持句柄时有限重试后转 CheckpointError（不裸抛）；
  H. 判读/统计分工：2×3 六行 stage 矩阵逐行断言，轴之外另有逐状态 counts。

数据根与临时产物全部落在独立临时目录，不碰真实 data/。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

# 导入 xlly_harness 前先钉住私有数据根，避免污染真实 data/。
_BOOT_ROOT = tempfile.mkdtemp(prefix="xlly-checkpoint-test-")
os.environ["XLLY_DATA"] = _BOOT_ROOT

from xlly_harness.core import checkpoint as CK  # noqa: E402


def tearDownModule():
    shutil.rmtree(_BOOT_ROOT, ignore_errors=True)


def _node(state, attempts=0, output="", error=None, started_at=0.0,
          ended_at=0.0):
    return {"state": state, "attempts": attempts, "output": output,
            "error": error, "started_at": started_at, "ended_at": ended_at}


class CheckpointTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="case-", dir=_BOOT_ROOT)
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "checkpoint.json")

    # ── A. 往返一致性 ────────────────────────────────────────
    def test_roundtrip_fields_equal(self):
        nodes = {
            "n1": _node("success", attempts=2, output="done-1",
                        started_at=10.0, ended_at=12.5),
            "n2": {"state": "pending", "attempts": 0},
        }
        built = CK.build(
            "sess-roundtrip", nodes,
            context={"messages": [{"role": "user", "content": "跑长任务"}]},
            cursor={"step": 3, "done": ["n1"]},
            origin={"hostname": "device-A", "device_kind": "desktop"},
            created_at=1794202781.25)

        CK.save(built, self.path)
        loaded = CK.load(self.path)

        self.assertEqual(loaded, built)
        self.assertEqual(loaded["schema"], CK.SCHEMA)
        self.assertEqual(loaded["version"], CK.VERSION)
        self.assertEqual(loaded["session_id"], "sess-roundtrip")
        self.assertEqual(loaded["created_at"], 1794202781.25)
        self.assertEqual(loaded["origin"],
                         {"hostname": "device-A", "device_kind": "desktop"})
        self.assertEqual(loaded["nodes"]["n1"]["attempts"], 2)
        self.assertEqual(loaded["context"]["messages"][0]["content"], "跑长任务")
        with open(self.path, encoding="utf-8") as fh:
            raw = fh.read()
        self.assertIn("跑长任务", raw, "中文必须按 UTF-8 原样落盘")
        with self.assertRaises(CK.CheckpointError):
            CK.build("sess-bad-row", {"n1": "not-a-row"})

    # ── B. 原子写入 ──────────────────────────────────────────
    def test_atomic_write_failure_keeps_old_file_intact(self):
        old = CK.build("sess-old", {"n1": _node("success", attempts=1)},
                       created_at=100.0)
        CK.save(old, self.path)
        with open(self.path, "rb") as fh:
            before = fh.read()

        new = CK.build("sess-new", {"n1": _node("running", attempts=1)},
                       created_at=200.0)

        def boom(_obj, fp, **_kw):
            fp.write('{"schema": "xlly.dag.checkpoint", "version": 1,')
            raise OSError("simulated disk full")

        with mock.patch("json.dump", side_effect=boom):
            with self.assertRaises(CK.CheckpointError):
                CK.save(new, self.path)

        with open(self.path, "rb") as fh:
            after = fh.read()
        self.assertEqual(after, before, "写失败后原文件必须是完整旧内容")
        self.assertEqual(CK.load(self.path)["session_id"], "sess-old")
        leftovers = [n for n in os.listdir(self.dir)
                     if n.startswith(".tmp-json-")]
        self.assertEqual(leftovers, [], "临时文件必须清理，不能残留半份 JSON")

    # ── C1. 全部成功：直接复原报告 ───────────────────────────
    def test_tier1_all_success_restores_report_without_rerun(self):
        cp = CK.build("s1", {
            "n1": _node("success", attempts=1, output="a"),
            "n2": _node("success", attempts=2, output="b"),
        }, created_at=1.0)

        plan = CK.resume_plan(cp)

        self.assertEqual(plan["stage"], "restore")
        self.assertTrue(plan["restore_only"])
        self.assertEqual(plan["integrity"], "intact")
        self.assertEqual(plan["outcome"], "all_success")
        self.assertEqual(plan["rerun"], [])
        self.assertEqual(plan["keep"], ["n1", "n2"])
        self.assertEqual(plan["double_run_risk"], [])
        self.assertEqual(plan["warnings"], [])
        rep = plan["report"]
        self.assertEqual(rep["total"], 2)
        self.assertEqual(rep["counts"]["success"], 2)
        self.assertEqual(rep["attempts_total"], 3)
        self.assertEqual(rep["integrity"], "intact")
        self.assertEqual(rep["outcome"], "all_success")
        self.assertNotIn("complete", rep, "单个 complete 布尔已拆除")
        self.assertEqual([r["output"] for r in rep["nodes"]], ["a", "b"])

    # ── C2. 部分完成：只重跑未完成；skipped 必须显式配置 ─────
    def test_tier2_partial_reruns_unfinished_and_skipped_needs_explicit(self):
        cp = CK.build("s2", {
            "n1": _node("success", attempts=1),
            "n2": _node("pending"),
            "n3": _node("failed", attempts=3, error="boom"),
            "n4": _node("skipped", error="blocked by upstream"),
            "n5": _node("cancelled", attempts=1),
        }, created_at=1.0)

        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.resume_plan(cp)
        self.assertIn("rerun_skipped", str(ctx.exception),
                      "有 skipped 节点时不许替用户默认决定")

        keep_skipped = CK.resume_plan(cp, rerun_skipped=False)
        self.assertEqual(keep_skipped["stage"], "partial")
        self.assertFalse(keep_skipped["restore_only"])
        self.assertEqual(keep_skipped["integrity"], "intact",
                         "失败/取消已彻底结束，不影响完整性")
        self.assertEqual(keep_skipped["outcome"], "has_failure",
                         "同时有 failed 与 skipped 时结果轴取 has_failure")
        self.assertEqual(keep_skipped["rerun"], ["n2", "n3", "n5"])
        self.assertEqual(keep_skipped["keep"], ["n1", "n4"])

        rerun_skipped = CK.resume_plan(cp, rerun_skipped=True)
        self.assertEqual(rerun_skipped["rerun"], ["n2", "n3", "n4", "n5"])
        self.assertEqual(rerun_skipped["keep"], ["n1"])

    # ── C3. 有 running：可能已执行两次 ───────────────────────
    def test_tier3_running_marked_possibly_executed_twice(self):
        cp = CK.build("s3", {
            "n1": _node("success", attempts=1),
            "n2": _node("running", attempts=1),
            "n3": _node("pending"),
        }, created_at=1.0)

        plan = CK.resume_plan(cp)

        self.assertEqual(plan["stage"], "interrupted")
        self.assertFalse(plan["restore_only"])
        self.assertEqual(plan["integrity"], "interrupted",
                         "有 running 才算检查点被切断")
        self.assertEqual(plan["outcome"], "all_success",
                         "已结束节点全成功；running/pending 不参与结果轴")
        self.assertEqual(plan["rerun"], ["n2", "n3"])
        self.assertEqual(plan["keep"], ["n1"])
        self.assertEqual(plan["double_run_risk"], ["n2"])
        self.assertEqual(len(plan["warnings"]), 1)
        self.assertIn("n2", plan["warnings"][0])
        self.assertIn("twice", plan["warnings"][0])
        self.assertEqual(plan["report"]["integrity"], "interrupted")
        self.assertEqual(plan["report"]["outcome"], "all_success")

    # ── C4. 失败不等于被切断：两轴拆开 ───────────────────────
    def test_failure_alone_keeps_integrity_intact(self):
        cp = CK.build("s-fail", {
            "n1": _node("success", attempts=1),
            "n2": _node("failed", attempts=2, error="boom"),
        }, created_at=1.0)

        plan = CK.resume_plan(cp)

        self.assertEqual(plan["integrity"], "intact")
        self.assertEqual(plan["outcome"], "has_failure")
        self.assertEqual(plan["stage"], "partial")
        self.assertEqual(plan["rerun"], ["n2"])

    # ── D. fail-closed：损坏 / 缺字段 / 版本不符 ────────────
    def test_truncated_json_is_rejected(self):
        valid = CK.build("s-trunc", {"n1": _node("success", attempts=1)},
                         created_at=1.0)
        blob = json.dumps(valid, ensure_ascii=False)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(blob[:len(blob) // 2])

        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.load(self.path)
        msg = str(ctx.exception)
        self.assertTrue("损坏" in msg or "截断" in msg, msg)

    def test_missing_required_field_is_rejected(self):
        valid = CK.build("s-missing", {"n1": _node("success", attempts=1)},
                         created_at=1.0)
        broken = dict(valid)
        broken.pop("cursor")
        self._write_raw(broken)

        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.load(self.path)
        self.assertIn("cursor", str(ctx.exception))

    def test_schema_and_version_mismatch_are_rejected(self):
        valid = CK.build("s-version", {"n1": _node("success", attempts=1)},
                         created_at=1.0)

        future = dict(valid, version=CK.VERSION + 1)
        self._write_raw(future)
        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.load(self.path)
        self.assertIn("version", str(ctx.exception))

        bad_schema = dict(valid, schema="xlly.other")
        self._write_raw(bad_schema)
        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.load(self.path)
        self.assertIn("schema", str(ctx.exception))

    # ── E. 跨设备不被误判为不兼容 ────────────────────────────
    def test_cross_device_origin_is_not_incompatible(self):
        cp = CK.build("s-cross", {"n1": _node("success", attempts=1)},
                      origin={"hostname": "device-A",
                              "device_kind": "desktop"},
                      created_at=1.0)
        CK.save(cp, self.path)
        loaded = CK.load(self.path)          # 不同设备标识也不许拒载

        self.assertTrue(CK.is_foreign(loaded, local_identity={
            "hostname": "device-B", "device_kind": "termux"}))
        self.assertFalse(CK.is_foreign(loaded, local_identity={
            "hostname": "device-A", "device_kind": "desktop"}))
        plan = CK.resume_plan(loaded)
        self.assertEqual(plan["stage"], "restore")

    # ── F. 不可序列化：拒绝写入并点名键路径 ──────────────────
    def test_unserializable_context_names_key_path(self):
        class _Handle(object):
            pass

        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.build("s-bad-ctx", {"n1": _node("success", attempts=1)},
                     context={"tool_results": [{}, {}, {"handle": _Handle()}]})
        self.assertIn("context.tool_results[2].handle", str(ctx.exception))

        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.build("s-bad-output", {
                "n1": {"state": "success", "attempts": 1,
                       "output": _Handle()}})
        self.assertIn("nodes.n1.output", str(ctx.exception))

    # ── F2. 自引用环：不能打成 RecursionError ────────────────
    def test_circular_context_is_rejected_with_key_path(self):
        loop = {}
        loop["self"] = loop
        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.build("sess-loop", {"n1": _node("success", attempts=1)},
                     context={"loop": loop})
        msg = str(ctx.exception)
        self.assertIn("context.loop.self", msg,
                      "环引用必须点名到重复出现的那一处键路径")
        self.assertIn("circular reference", msg)
        self.assertNotIsInstance(ctx.exception, RecursionError)

        used = []
        used.append(used)
        with self.assertRaises(CK.CheckpointError) as ctx:
            CK.build("sess-loop-list", {"n1": _node("success", attempts=1)},
                     cursor={"stack": used})
        self.assertIn("cursor.stack[0]", str(ctx.exception),
                      "列表自引用同样要报键路径而不是栈溢出")

    # ── G. 并发写：最后写入者胜 ──────────────────────────────
    def test_last_writer_wins_and_history_is_not_kept(self):
        first = CK.build("sess-first", {"n1": _node("success", attempts=1)},
                         created_at=1.0)
        second = CK.build("sess-second", {"n1": _node("success", attempts=1)},
                          created_at=2.0)
        CK.save(first, self.path)
        CK.save(second, self.path)

        self.assertEqual(CK.load(self.path)["session_id"], "sess-second",
                         "同一路径后写覆盖前写，不保留历史版本")

    # ── G2. 读者持句柄：Windows 抛错必须转成 CheckpointError ─
    def test_reader_holding_handle_save_behavior(self):
        """Windows：读者持句柄时 os.replace 失败，save 重试后转 CheckpointError。

        2026-11-10 Windows 实测底层为 ``PermissionError [WinError 5]``；
        POSIX 上读者不阻塞 replace，新内容生效而旧读者仍读旧文件。
        """
        old = CK.build("sess-old", {"n1": _node("success", attempts=1)},
                       created_at=1.0)
        CK.save(old, self.path)
        with open(self.path, "rb") as reader:
            before = reader.read()
            new = CK.build("sess-new", {"n1": _node("running", attempts=1)},
                           created_at=2.0)
            if os.name == "nt":
                with self.assertRaises(CK.CheckpointError) as ctx:
                    CK.save(new, self.path)
                msg = str(ctx.exception)
                self.assertIn(self.path, msg, "错误必须点名路径")
                self.assertIn("文件被占用", msg, "错误必须说清是被占用")
                self.assertNotIsInstance(
                    ctx.exception, PermissionError,
                    "不得把 PermissionError 裸抛给续跑逻辑")
                self.assertIsNone(ctx.exception.__cause__,
                                  "不挂系统异常链，续跑层只看到一个显式检查点错误")
                reader.seek(0)
                self.assertEqual(reader.read(), before, "失败时旧文件保持完整")
                self.assertEqual(CK.load(self.path)["session_id"], "sess-old")
            else:
                CK.save(new, self.path)
                reader.seek(0)
                self.assertEqual(reader.read(), before,
                                 "POSIX：已打开的读者继续读旧文件")
                self.assertEqual(CK.load(self.path)["session_id"], "sess-new")

        if os.name == "nt":
            CK.save(new, self.path)  # 读者关闭后必须能写进去
        self.assertEqual(CK.load(self.path)["session_id"], "sess-new")
        leftovers = [n for n in os.listdir(self.dir)
                     if n.startswith(".tmp-json-")]
        self.assertEqual(leftovers, [], "失败尝试不许残留临时文件")

    # ── G3. 占用类失败：3 次 × 20ms 退避后报错 ──────────────
    def test_save_retries_busy_target_then_checkpoint_error(self):
        cp = CK.build("sess-busy", {"n1": _node("success", attempts=1)},
                      created_at=1.0)
        calls = []
        sleeps = []

        def busy(target, data, backup=True):
            calls.append(target)
            return False, "PermissionError: [WinError 5] 拒绝访问。"

        with mock.patch.object(CK, "save_json", side_effect=busy), \
                mock.patch.object(CK.time, "sleep",
                                  side_effect=sleeps.append):
            with self.assertRaises(CK.CheckpointError) as ctx:
                CK.save(cp, self.path)

        self.assertEqual(len(calls), CK.SAVE_RETRY_ATTEMPTS,
                         "占用类失败必须重试到上限次数")
        self.assertEqual(sleeps,
                         [CK.SAVE_RETRY_BACKOFF_S]
                         * (CK.SAVE_RETRY_ATTEMPTS - 1),
                         "每次失败后固定退避，最后一次失败不再睡")
        msg = str(ctx.exception)
        self.assertIn(self.path, msg)
        self.assertIn("文件被占用", msg)
        self.assertIn("PermissionError", msg, "底层原因仍要带出，便于排查")

    # ── G4. 非占用类失败：立即报错，不浪费 3 次重试 ──────────
    def test_save_does_not_retry_non_busy_errors(self):
        cp = CK.build("sess-full", {"n1": _node("success", attempts=1)},
                      created_at=1.0)
        calls = []

        def disk_full(target, data, backup=True):
            calls.append(target)
            return False, "OSError: [Errno 28] No space left on device"

        with mock.patch.object(CK, "save_json", side_effect=disk_full), \
                mock.patch.object(CK.time, "sleep") as sleeper:
            with self.assertRaises(CK.CheckpointError) as ctx:
                CK.save(cp, self.path)

        self.assertEqual(len(calls), 1, "磁盘满不重试")
        sleeper.assert_not_called()
        self.assertIn("No space left", str(ctx.exception))

    # ── H1. 2×3 六行 stage 矩阵逐行断言 ─────────────────────
    def test_stage_matrix_covers_all_six_axis_pairs(self):
        def plan_for(states, **kw):
            nodes = {}
            for index, state in enumerate(states, 1):
                nodes["n%d" % index] = _node(
                    state, attempts=0 if state == "pending" else 1)
            return CK.resume_plan(
                CK.build("sess-matrix", nodes, created_at=1.0), **kw)

        # intact × all_success → restore（最常见的正常路径）
        p = plan_for(["success", "success"])
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("intact", "all_success", "restore"))

        # intact × has_failure → partial
        p = plan_for(["success", "failed"])
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("intact", "has_failure", "partial"))

        # intact × has_skipped → restore（保留）/ partial（显式重跑）
        p = plan_for(["success", "skipped"], rerun_skipped=False)
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("intact", "has_skipped", "restore"))
        p = plan_for(["success", "skipped"], rerun_skipped=True)
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("intact", "has_skipped", "partial"))

        # interrupted × all_success → interrupted
        p = plan_for(["success", "running"])
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("interrupted", "all_success", "interrupted"))

        # interrupted × has_failure → interrupted
        p = plan_for(["running", "failed"])
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("interrupted", "has_failure", "interrupted"))

        # interrupted × has_skipped → interrupted（rerun_skipped 两态都一样）
        p = plan_for(["running", "skipped"], rerun_skipped=False)
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("interrupted", "has_skipped", "interrupted"))
        p = plan_for(["running", "skipped"], rerun_skipped=True)
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("interrupted", "has_skipped", "interrupted"))

        # 已知边界：pending 不参与结果轴，intact+all_success 仍可能是 partial
        p = plan_for(["success", "pending"])
        self.assertEqual((p["integrity"], p["outcome"], p["stage"]),
                         ("intact", "all_success", "partial"))

    # ── H2. outcome 有损：resume_plan 必须另给 counts ───────
    def test_outcome_axis_is_lossy_so_plan_also_carries_counts(self):
        cp = CK.build("sess-counts", {
            "n1": _node("success", attempts=1),
            "n2": _node("pending"),
            "n3": _node("running", attempts=1),
            "n4": _node("failed", attempts=2, error="boom"),
            "n5": _node("failed", attempts=1, error="boom"),
            "n6": _node("failed", attempts=1, error="boom"),
            "n7": _node("skipped", error="blocked by upstream"),
            "n8": _node("cancelled", attempts=1),
        }, created_at=1.0)

        plan = CK.resume_plan(cp, rerun_skipped=False)

        self.assertEqual(plan["outcome"], "has_failure",
                         "3 failed + 1 skipped 在结果轴上只剩 has_failure")
        self.assertEqual(plan["counts"], {
            "pending": 1, "running": 1, "success": 1, "failed": 3,
            "skipped": 1, "cancelled": 1,
        }, "轴丢掉的 skipped 必须能在计数里找回来")
        self.assertEqual(sum(plan["counts"].values()), 8)
        self.assertEqual(plan["report"]["counts"], plan["counts"],
                         "复原报告与续跑计划给同一份计数")

    # ── 工具 ────────────────────────────────────────────────
    def _write_raw(self, payload):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
