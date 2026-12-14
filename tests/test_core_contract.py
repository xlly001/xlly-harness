# -*- coding: utf-8 -*-
"""契约层自测：`core/types.py` + `core/events.py` 的公开签名与纯 JSON 往返。

跑这个套件回答三个问题：
  1. 名字与取值是否与契约一致（`SessionId`/`TaskState`/`NodeSpec`/…）；
  2. `to_dict()` 是否真的能过 `json.dumps()`，`from_dict()` 是否是它的逆运算；
  3. 旧快照缺字段 / 出现未知字段时，读取是否仍然安全（向后兼容）。

运行（在 `xlly-harness` 目录）：
    python -m unittest tests.test_core_contract -v

测试只读契约层，不触碰真实数据根：导入前把 `XLLY_DATA` 钉到仓库内临时目录。
"""
from __future__ import annotations

import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from _testpath import ROOT, tmpdir  # noqa: E402

# 契约层本身不读配置，但包导入链路可能读数据根：先钉死，避免污染真实 data/。
os.environ["XLLY_DATA"] = tmpdir("core-contract")

from xlly_harness.core import events as E  # noqa: E402
from xlly_harness.core import types as T  # noqa: E402


class AliasAndEnumTest(unittest.TestCase):
    def test_ids_are_plain_str(self):
        self.assertIs(T.SessionId, str)
        self.assertIs(T.TaskId, str)

    def test_task_state_values(self):
        self.assertEqual(
            [s.value for s in T.TaskState],
            ["pending", "running", "success", "failed", "skipped", "cancelled"])
        # 继承 str 才能直接进 JSON，不需要自定义编码器。
        self.assertIsInstance(T.TaskState.SUCCESS, str)

    def test_session_state_values(self):
        self.assertEqual(
            [s.value for s in T.SessionState],
            ["idle", "running", "waiting_approval", "paused", "done", "failed"])
        self.assertIsInstance(T.SessionState.PAUSED, str)


class NodeSpecTest(unittest.TestCase):
    def test_defaults(self):
        node = T.NodeSpec(id="a", prompt="干活")
        self.assertEqual(node.deps, ())
        self.assertEqual(node.max_retries, 2)
        self.assertIsNone(node.timeout_s)
        self.assertEqual(node.meta, {})
        self.assertEqual(node.id, "a")
        self.assertEqual(node.prompt, "干活")

    def test_explicit_values(self):
        node = T.NodeSpec(id="b", prompt="p", deps=("a",), max_retries=0,
                          timeout_s=1.5, meta={"k": "v"})
        self.assertEqual(node.deps, ("a",))
        self.assertEqual(node.max_retries, 0)
        self.assertEqual(node.timeout_s, 1.5)
        self.assertEqual(node.meta, {"k": "v"})

    def test_deps_list_normalized_to_tuple(self):
        node = T.NodeSpec(id="c", prompt="p", deps=["a", "b"])
        self.assertEqual(node.deps, ("a", "b"))
        self.assertIsInstance(node.deps, tuple)

    def test_meta_not_shared_between_instances(self):
        a, b = T.NodeSpec(id="a", prompt="p"), T.NodeSpec(id="b", prompt="p")
        a.meta["x"] = 1
        self.assertEqual(b.meta, {})

    def test_json_roundtrip(self):
        node = T.NodeSpec(id="a", prompt="p", deps=("x", "y"), max_retries=3,
                          timeout_s=2.0, meta={"tag": "t"})
        raw = json.loads(json.dumps(node.to_dict(), ensure_ascii=False))
        self.assertEqual(T.NodeSpec.from_dict(raw), node)

    def test_old_node_missing_fields(self):
        # 旧 DAG 只写了 id/prompt：其余取默认值，不抛错。
        node = T.NodeSpec.from_dict({"id": "a", "prompt": "p"})
        self.assertEqual(node.deps, ())
        self.assertEqual(node.max_retries, 2)
        self.assertIsNone(node.timeout_s)
        self.assertEqual(node.meta, {})

    def test_non_dict_rejected(self):
        with self.assertRaises(TypeError):
            T.NodeSpec.from_dict(["a"])


class TaskResultTest(unittest.TestCase):
    def test_defaults(self):
        res = T.TaskResult(task_id="a", state=T.TaskState.PENDING)
        self.assertEqual(res.output, "")
        self.assertIsNone(res.error)
        self.assertEqual(res.attempts, 1)
        self.assertEqual(res.started_at, 0.0)
        self.assertEqual(res.ended_at, 0.0)
        self.assertEqual(res.worker, "")
        self.assertEqual(res.meta, {})

    def test_json_roundtrip(self):
        res = T.TaskResult(task_id="a", state=T.TaskState.FAILED, output="partial",
                           error="boom", attempts=2, started_at=1.0, ended_at=2.5,
                           worker="dev-a", meta={"code": 7})
        raw = json.loads(json.dumps(res.to_dict(), ensure_ascii=False))
        restored = T.TaskResult.from_dict(raw)
        self.assertEqual(restored, res)
        self.assertIs(restored.state, T.TaskState.FAILED)

    def test_state_string_coerced(self):
        res = T.TaskResult.from_dict({"task_id": "a", "state": "success"})
        self.assertIs(res.state, T.TaskState.SUCCESS)

    def test_old_result_missing_fields(self):
        res = T.TaskResult.from_dict({"task_id": "a", "state": "running"})
        self.assertEqual(res.output, "")
        self.assertEqual(res.attempts, 1)
        self.assertEqual(res.worker, "")
        self.assertEqual(res.meta, {})

    def test_bad_state_rejected(self):
        with self.assertRaises(ValueError):
            T.TaskResult.from_dict({"task_id": "a", "state": "nope"})


class SessionSnapshotTest(unittest.TestCase):
    def _full(self):
        node = T.NodeSpec(id="a", prompt="do a", deps=("seed",), max_retries=3,
                          timeout_s=12.5, meta={"stage": 1})
        res = T.TaskResult(task_id="a", state=T.TaskState.SUCCESS, output="ok",
                           attempts=2, started_at=1.0, ended_at=2.0,
                           worker="dev-a", meta={"tokens": 12})
        return T.SessionSnapshot(
            session_id="s-1",
            state=T.SessionState.WAITING_APPROVAL,
            created_at=1700000000.0,
            updated_at=1700000010.5,
            device_id="dev-a",
            epoch=3,
            workspace="/data/ws/proj",
            labels={"tenant": "t1", "user": "u1"},
            event_seq=42,
            dag={"a": node.to_dict(), "seed": {"id": "seed", "prompt": "s"}},
            results={"a": res.to_dict()},
            context={"pins": ["结论一"], "summary": "正在等批准"},
            cursor={"ready": ["b"], "running": [], "done": ["a"], "round": 2},
            pending_approvals={"ap-1": {"action": "write", "detail": "改文件"}},
            error=None,
            extra={"future_flag": True},
        )

    def test_full_json_roundtrip(self):
        snap = self._full()
        text = json.dumps(snap.to_dict(), ensure_ascii=False, sort_keys=True)
        restored = T.SessionSnapshot.from_dict(json.loads(text))
        self.assertEqual(restored, snap)
        # 枚举读回来必须是枚举，不是裸字符串。
        self.assertIs(restored.state, T.SessionState.WAITING_APPROVAL)
        self.assertEqual(restored.dag["a"]["deps"], ["seed"])
        self.assertEqual(restored.results["a"]["state"], "success")
        self.assertEqual(restored.extra, {"future_flag": True})

    def test_to_dict_is_pure_json(self):
        snap = self._full()
        # 不能有 tuple / Enum 漏网，否则 json.dumps 会炸。
        json.dumps(snap.to_dict(), ensure_ascii=False)

    def test_defaults(self):
        snap = T.SessionSnapshot(session_id="s")
        self.assertIs(snap.state, T.SessionState.IDLE)
        self.assertEqual(snap.schema_version, T.CONTRACT_VERSION)
        self.assertEqual(snap.epoch, 1)
        self.assertEqual(snap.event_seq, 0)
        self.assertEqual(snap.device_id, "")
        self.assertEqual(snap.workspace, "")
        self.assertEqual(snap.labels, {})
        self.assertEqual(snap.dag, {})
        self.assertEqual(snap.results, {})
        self.assertEqual(snap.context, {})
        self.assertEqual(snap.cursor, {})
        self.assertEqual(snap.pending_approvals, {})
        self.assertIsNone(snap.error)

    def test_mutable_defaults_not_shared(self):
        a, b = T.SessionSnapshot(session_id="a"), T.SessionSnapshot(session_id="b")
        a.labels["tenant"] = "x"
        a.dag["n"] = {"id": "n"}
        self.assertEqual(b.labels, {})
        self.assertEqual(b.dag, {})

    def test_old_snapshot_minimal_keys(self):
        # 旧快照只有最初契约的 7 个字段：其余全部取默认值，不能抛错。
        old = {
            "session_id": "s-old",
            "state": "running",
            "created_at": 1.0,
            "updated_at": 2.0,
            "dag": {},
            "context": {"k": "v"},
            "cursor": {},
        }
        snap = T.SessionSnapshot.from_dict(old)
        self.assertEqual(snap.session_id, "s-old")
        self.assertIs(snap.state, T.SessionState.RUNNING)
        self.assertEqual(snap.context, {"k": "v"})
        self.assertEqual(snap.schema_version, T.CONTRACT_VERSION)
        self.assertEqual(snap.device_id, "")
        self.assertEqual(snap.epoch, 1)
        self.assertEqual(snap.workspace, "")
        self.assertEqual(snap.labels, {})
        self.assertEqual(snap.event_seq, 0)
        self.assertEqual(snap.results, {})
        self.assertEqual(snap.pending_approvals, {})
        self.assertIsNone(snap.error)
        self.assertEqual(snap.extra, {})

    def test_old_snapshot_without_timestamps(self):
        # 连 created_at/updated_at 都没有时给 0.0（"未知"），不伪造当前时间。
        snap = T.SessionSnapshot.from_dict({"session_id": "s"})
        self.assertEqual(snap.created_at, 0.0)
        self.assertEqual(snap.updated_at, 0.0)

    def test_unknown_keys_preserved_and_stable(self):
        snap = T.SessionSnapshot.from_dict({
            "session_id": "s", "device_hint": "dev-b", "retry_budget": 4,
            "extra": {"explicit": 1},
        })
        self.assertEqual(snap.extra, {"device_hint": "dev-b", "retry_budget": 4,
                                      "explicit": 1})
        # 再往返一次仍然稳定（extra 不会自我膨胀，也不会丢键）。
        again = T.SessionSnapshot.from_dict(
            json.loads(json.dumps(snap.to_dict(), ensure_ascii=False)))
        self.assertEqual(again.extra, snap.extra)
        self.assertEqual(again, snap)

    def test_future_schema_version_kept(self):
        # 新设备先升级：旧代码按已知字段尽力解析，且不把版本号降级写回。
        snap = T.SessionSnapshot.from_dict({"session_id": "s", "schema_version": 99})
        self.assertEqual(snap.schema_version, 99)
        self.assertEqual(snap.to_dict()["schema_version"], 99)

    def test_bad_state_rejected(self):
        with self.assertRaises(ValueError):
            T.SessionSnapshot.from_dict({"session_id": "s", "state": "bogus"})

    def test_non_dict_rejected(self):
        with self.assertRaises(TypeError):
            T.SessionSnapshot.from_dict("not-a-dict")

    def test_bad_dict_field_rejected(self):
        with self.assertRaises(TypeError):
            T.SessionSnapshot.from_dict({"session_id": "s", "labels": "t1"})

    def test_non_json_dag_rejected(self):
        snap = T.SessionSnapshot(session_id="s")
        snap.dag["a"] = T.NodeSpec(id="a", prompt="p")   # 运行时对象，不是纯 JSON
        with self.assertRaises(TypeError):
            snap.to_dict()

    def test_epoch_and_event_seq_are_fencing_tokens(self):
        snap = T.SessionSnapshot(session_id="s", epoch=2, event_seq=10)
        restored = T.SessionSnapshot.from_dict(
            json.loads(json.dumps(snap.to_dict(), ensure_ascii=False)))
        self.assertEqual(restored.epoch, 2)
        self.assertEqual(restored.event_seq, 10)


class EventTest(unittest.TestCase):
    def test_defaults(self):
        ev = E.Event()
        self.assertEqual(ev.kind, "")
        self.assertEqual(ev.session_id, "")
        self.assertIsNone(ev.task_id)
        self.assertIsNone(ev.parent_id)
        self.assertEqual(ev.seq, 0)
        self.assertEqual(ev.payload, {})
        self.assertEqual(ev.device_id, "")
        self.assertIsInstance(ev.ts, float)

    def test_roundtrip(self):
        ev = E.ToolCallEvent(session_id="s", task_id="a", parent_id="root",
                             seq=7, payload={"tool": "read", "ok": True},
                             device_id="dev-a", ts=1700000000.0)
        restored = E.Event.from_dict(json.loads(json.dumps(ev.to_dict())))
        self.assertEqual(restored, ev)
        self.assertIsInstance(restored, E.ToolCallEvent)

    def test_subclass_kinds(self):
        self.assertEqual(E.TokenEvent().kind, "token")
        self.assertEqual(E.ToolCallEvent().kind, "tool_call")
        self.assertEqual(E.ApprovalRequestEvent().kind, "approval_request")
        self.assertEqual(E.TaskStateEvent().kind, "task_state")
        self.assertEqual(E.SessionStateEvent().kind, "session_state")

    def test_from_dict_dispatches_by_kind(self):
        raw = {"kind": "approval_request", "session_id": "s", "seq": 3,
               "payload": {"action": "write"}}
        ev = E.Event.from_dict(raw)
        self.assertIsInstance(ev, E.ApprovalRequestEvent)
        self.assertEqual(ev.seq, 3)
        self.assertEqual(ev.payload, {"action": "write"})

    def test_subclass_from_dict_keeps_class(self):
        ev = E.TaskStateEvent.from_dict({"session_id": "s"})
        self.assertIsInstance(ev, E.TaskStateEvent)
        self.assertEqual(ev.kind, "task_state")

    def test_unknown_kind_kept_as_base(self):
        ev = E.Event.from_dict({"kind": "future_kind", "session_id": "s"})
        self.assertIs(type(ev), E.Event)
        self.assertEqual(ev.kind, "future_kind")

    def test_old_event_missing_new_fields(self):
        # 旧事件没有 device_id：默认空串，不抛错。
        ev = E.Event.from_dict({"kind": "token", "session_id": "s", "ts": 1.5})
        self.assertEqual(ev.device_id, "")
        self.assertEqual(ev.seq, 0)
        self.assertIsNone(ev.task_id)
        self.assertIsNone(ev.parent_id)

    def test_optional_ids_normalized(self):
        ev = E.Event(session_id="s", task_id="", parent_id="")
        raw = ev.to_dict()
        self.assertIsNone(raw["task_id"])
        self.assertIsNone(raw["parent_id"])
        self.assertEqual(E.Event.from_dict(raw), ev)

    def test_payload_enum_and_tuple_jsonable(self):
        ev = E.TaskStateEvent(session_id="s",
                              payload={"state": T.TaskState.RUNNING,
                                       "deps": ("a", "b")})
        raw = ev.to_dict()
        self.assertEqual(raw["payload"], {"state": "running",
                                         "deps": ["a", "b"]})
        json.dumps(raw, ensure_ascii=False)

    def test_payload_non_json_rejected(self):
        ev = E.Event(payload={"obj": object()})
        with self.assertRaises(TypeError):
            ev.to_dict()

    def test_non_dict_rejected(self):
        with self.assertRaises(TypeError):
            E.Event.from_dict(None)


class BoundaryTest(unittest.TestCase):
    def test_core_has_no_platform_branch(self):
        # 契约层不许出现平台特判：平台差异归 platforms/。
        for name in ("types.py", "events.py"):
            path = os.path.join(ROOT, "xlly_harness", "core", name)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for bad in ("os.name", "platform.system", "import platform"):
                self.assertNotIn(bad, text, "%s 不应出现 %s" % (name, bad))

    def test_package_reexports(self):
        import xlly_harness.core as core
        self.assertIs(core.NodeSpec, T.NodeSpec)
        self.assertIs(core.TaskResult, T.TaskResult)
        self.assertIs(core.SessionSnapshot, T.SessionSnapshot)
        self.assertIs(core.Event, E.Event)
        self.assertIs(core.TokenEvent, E.TokenEvent)
        self.assertEqual(core.CONTRACT_VERSION, T.CONTRACT_VERSION)
        for name in ("NodeSpec", "TaskResult", "SessionSnapshot", "Event"):
            self.assertIn(name, core.__all__)

    def test_dispatch_import_unaffected(self):
        # 追加导出不得破坏既有导入路径。
        from xlly_harness.core import dispatch
        self.assertTrue(callable(dispatch.call_loop))
        self.assertTrue(callable(dispatch.idem_key))
        self.assertTrue(hasattr(dispatch, "LocalWorker"))
        self.assertTrue(hasattr(dispatch, "PeerWorker"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
