# -*- coding: utf-8 -*-
"""断点续跑端到端：真子进程 kill → 真换进程 resume → 产物与「一次跑完」比对。

为什么要这个测试
----------------
上一轮 ``inflight_tool_checkpoint_test.py`` 已经验证了「写前标记 + 三路判定」
的模块级语义，但它没有回答端到端问题：

  · 进程 A 在真实执行中被 kill，盘上留下什么？
  · 进程 B 换一个 Python 进程、用同一数据根 restore + resume，能不能续上？
  · 已产生副作用的工具会不会被跑第二遍？
  · 续跑产物与「一次跑完」的参照产物是否逐文件/逐行一致？

四个 kill 时点
--------------
K1 首个节点执行前（盘上已有初始检查点）
    续跑：全部节点在 B 里跑完；副作用工具恰好执行 1 次；产物 = 参照。
K2 副作用工具执行中（已追加 BEGIN，尚未 END）
    续跑：拦截（``needs_confirmation``）；工具不再执行；outbox 只有 1 个 BEGIN。
K3 副作用工具返回后、``mark_finished`` 前
    续跑：同样拦截；此时工具台账尚未落盘，完成状态不可判定，只能人工确认。
K4 台账已落盘后（附加证据，针对 n3 只读工具被杀）
    续跑：n2 走 ``already_done`` 取台账结果，不重跑；n3 只读重放；
    产物 = 参照；副作用工具仍只执行 1 次。

可证伪判据
----------
副作用工具每次调用都会往 ``attempts.txt`` 追加一行，并往 ``outbox.log``
追加 ``BEGIN n2`` / ``END n2``。只要它被跑第二遍，两个文件都会出现第二份
记录，断言立即失败。K2/K3 的自动续跑必须被拦截，因此续跑前后这两个文件
的行数必须完全不变。

平台差异
--------
Windows 没有 ``kill -9``；``subprocess.Popen.kill()`` 在 Windows 上走
``TerminateProcess``，在 POSIX 上走 ``SIGKILL``。两者都是「不给清理机会」
的硬终止，足以复现断电式中断。

数据根
------
所有临时数据只落 ``runtime/tmp/resume-e2e/``；每个场景一个固定目录，
测试开始时清空，保留本次运行的日志与产物作为证据。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

BASE_TMP = os.path.join(REPO, "runtime", "tmp", "resume-e2e")
os.makedirs(BASE_TMP, exist_ok=True)

# 导入 xlly_harness 前先钉住私有数据根，避免污染真实 data/。
_BOOT_ROOT = tempfile.mkdtemp(prefix="boot-", dir=BASE_TMP)
os.environ["XLLY_DATA"] = _BOOT_ROOT

from xlly_harness.core import checkpoint_bundle as CK          # noqa: E402
from xlly_harness.core import inflight_tool as IT              # noqa: E402


def tearDownModule():
    shutil.rmtree(_BOOT_ROOT, ignore_errors=True)


# ══════════════════════════════════════════════════════════════════
# 子进程探针：A 负责跑到被杀，B 负责 restore + resume
# ══════════════════════════════════════════════════════════════════
CHILD_SRC = r'''# -*- coding: utf-8 -*-
import asyncio
import json
import os
import sys
import time
import traceback

repo, mode, root, sid = sys.argv[1:5]
resume_path = sys.argv[5] if len(sys.argv) > 5 else ""

sys.path.insert(0, repo)
os.environ["XLLY_DATA"] = os.path.join(root, "data")

from xlly_harness.core import inflight_tool as IT
from xlly_harness.core import superagent_runtime as SR
from xlly_harness.core.types import NodeSpec

SNAP = os.path.join(root, "snapshots")
OUTBOX = os.path.join(root, "outbox.log")
ATTEMPTS = os.path.join(root, "attempts.txt")
NODES = os.path.join(root, "nodes")
REPORT = os.path.join(root, "report.json")
FLAG_SIDE = os.path.join(root, "slow.side")
FLAG_READ = os.path.join(root, "slow.read")
SIGNAL = os.path.join(root, "signal")
RESULT = os.path.join(root, "process_b.json")


def _ensure_dir(path):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)


def _write(path, text):
    _ensure_dir(path)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())


def _append(path, line):
    _ensure_dir(path)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(line + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _lines(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as fh:
        return [x.rstrip("\n") for x in fh]


class Catalog:
    loaded = True
    load_error = ""

    def ensure_loaded(self):
        return self

    def count(self):
        return 8

    def names(self):
        return ["fast", "side_append", "read_probe", "report"]

    def has(self, name):
        return name in self.names()

    def resolve(self, name):
        return lambda **kw: self.execute(name, kw)

    def execute(self, name, args=None):
        args = dict(args or {})
        if name == "fast":
            nid = str(args.get("nid") or "node")
            _append(os.path.join(NODES, nid + ".txt"), nid + " ok")
            return nid
        if name == "side_append":
            # 可证伪判据：每次调用都留一条 attempts；每次执行都留 BEGIN/END。
            _append(ATTEMPTS, "call side_append")
            _append(OUTBOX, "BEGIN n2")
            if os.path.exists(FLAG_SIDE):
                _write(SIGNAL + ".side.started", "side started\n")
                time.sleep(120)
            _append(OUTBOX, "END n2")
            _append(os.path.join(NODES, "n2.txt"), "n2 ok")
            return "n2"
        if name == "read_probe":
            if os.path.exists(FLAG_READ):
                _write(SIGNAL + ".read.started", "read started\n")
                time.sleep(120)
            _append(os.path.join(NODES, "n3.txt"), "n3 ok")
            return "n3"
        if name == "report":
            nodes = []
            if os.path.isdir(NODES):
                nodes = sorted(os.path.splitext(f)[0] for f in os.listdir(NODES)
                               if f.endswith(".txt"))
            payload = {
                "attempts": len(_lines(ATTEMPTS)),
                "nodes": nodes,
                "outbox": _lines(OUTBOX),
            }
            _write(REPORT, json.dumps(payload, ensure_ascii=False,
                                      sort_keys=True) + "\n")
            _append(os.path.join(NODES, "n5.txt"), "n5 ok")
            return "n5"
        raise RuntimeError("unknown tool: " + name)


def build_nodes():
    def node(nid, tool, deps, args):
        return NodeSpec(id=nid, prompt="", deps=tuple(deps),
                        meta={"kind": "tool", "tool": tool, "args": args})

    return [
        node("n1", "fast", (), {"nid": "n1"}),
        node("n2", "side_append", ("n1",), {}),
        node("n3", "read_probe", ("n2",), {}),
        node("n4", "fast", ("n3",), {"nid": "n4"}),
        node("n5", "report", ("n4",), {}),
    ]


def make_rt():
    return SR.SuperagentRuntime(
        snapshot_dir=SNAP,
        catalog=Catalog(),
        policy=SR.ApprovalPolicy(
            decider=lambda t, a: {"action": "allow", "risk": "safe",
                                  "reason": "resume-e2e"}),
        approval_timeout=1.0,
        policy_timeout=1.0,
        progress_interval=0.0,
        tool_timeout=120.0,
        agent_timeout=120.0,
        max_concurrency=1,
        readonly_tools={"read_probe"},
    )


async def run_plan():
    rt = make_rt()
    async with rt:
        rt.submit(SR.SessionPlan(sid, nodes=build_nodes(), max_concurrency=1))
        await rt.manager.join(sid, timeout=300.0)


async def kill_before_first():
    """落盘初始检查点后停住，等父进程 kill；首个节点尚未执行。"""
    rt = make_rt()
    async with rt:
        session = rt.ensure_session(sid)
        rt._register_nodes(session, build_nodes())
        await rt.manager.save(sid)
        _write(SIGNAL + ".armed", "armed\n")
        while True:
            await asyncio.sleep(0.2)


async def kill_after_return():
    """工具已返回、``mark_finished`` 尚未完成时停住，等父进程 kill。"""
    original = IT.mark_finished

    def frozen_finish(session, task_id):
        if str(task_id) == "n2":
            _write(SIGNAL + ".finished.entered", "entered\n")
            time.sleep(120)
        return original(session, task_id)

    IT.mark_finished = frozen_finish
    await run_plan()


async def do_resume(path):
    rt = make_rt()
    await rt.start()
    payload = {"mode": "resume", "session_id": sid}
    try:
        await rt.restore_session(path)
        payload["restore"] = dict(getattr(rt, "last_restore", {}) or {})
        try:
            done = await rt.resume_restored(sid, timeout=300.0)
            payload.update({"blocked": False, "done": bool(done)})
        except SR.InflightToolBlocked as exc:
            payload.update({"blocked": True, "done": False,
                            "decisions": [dict(x) for x in (exc.decisions or [])]})
        session = rt.manager.get(sid)
        payload["state"] = session.state.value
        payload["results"] = {k: (v or {}).get("state")
                              for k, v in (session.results or {}).items()}
        payload["inflight_left"] = sorted(
            (session.cursor.get("inflight_tools") or {}).keys())
        payload["attempts_lines"] = len(_lines(ATTEMPTS))
        payload["outbox_lines"] = _lines(OUTBOX)
    except Exception as exc:                          # noqa: BLE001
        payload["error"] = "%s: %s" % (type(exc).__name__, exc)
        payload["traceback"] = traceback.format_exc()
        _write(RESULT, json.dumps(payload, ensure_ascii=False,
                                  indent=2, sort_keys=True) + "\n")
        raise
    finally:
        _write(RESULT, json.dumps(payload, ensure_ascii=False,
                                  indent=2, sort_keys=True) + "\n")
        try:
            await rt.aclose()
        except Exception:                             # noqa: BLE001
            pass


async def main():
    if mode == "resume":
        await do_resume(resume_path)
    elif mode == "reference":
        await run_plan()
    elif mode == "kill_before_first":
        await kill_before_first()
    elif mode in ("kill_during_side", "kill_after_ledger"):
        await run_plan()
    elif mode == "kill_after_return":
        await kill_after_return()
    else:
        raise SystemExit("unknown mode: " + mode)


try:
    asyncio.run(main())
except Exception:                                     # noqa: BLE001
    traceback.print_exc()
    sys.exit(1)
'''


# ══════════════════════════════════════════════════════════════════
# 父进程：起停子进程、读盘对账
# ══════════════════════════════════════════════════════════════════
def _read_text(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as fh:
        return [x.rstrip("\n") for x in fh]


def _touch(path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("1\n")


class ResumeE2ETest(unittest.TestCase):
    """四个 kill 时点的端到端证据。"""

    # ── 环境 ─────────────────────────────────────────────────
    def _root(self, name):
        root = os.path.join(BASE_TMP, name)
        shutil.rmtree(root, ignore_errors=True)
        for sub in ("data", "snapshots", "logs", "nodes"):
            os.makedirs(os.path.join(root, sub), exist_ok=True)
        return root

    def _env(self, root):
        env = dict(os.environ)
        env["XLLY_DATA"] = os.path.join(root, "data")
        env["PYTHONPATH"] = (REPO + os.pathsep + env["PYTHONPATH"]
                             if env.get("PYTHONPATH") else REPO)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        return env

    def _spawn(self, root, mode, sid, path=""):
        script = os.path.join(root, "probe_child.py")
        if not os.path.exists(script):
            with open(script, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(CHILD_SRC)
        log = os.path.join(root, "logs", "%s.log" % mode)
        handle = open(log, "w", encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, script, REPO, mode, root, sid, path],
            cwd=REPO, env=self._env(root),
            stdout=handle, stderr=subprocess.STDOUT)
        return proc, log, handle

    def _wait_signal(self, proc, path, log, handle, timeout=45.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.exists(path):
                return
            if proc.poll() is not None:
                break
            time.sleep(0.02)
        handle.flush()
        out = _read_text(log) if os.path.exists(log) else ""
        self.fail("未等到信号 %s；子进程退出码=%r；日志：\n%s"
                  % (path, proc.poll(), out[-4000:]))

    @staticmethod
    def _kill(proc):
        """硬终止：Windows=TerminateProcess，POSIX=SIGKILL。"""
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)

    def _kill_at(self, name, mode, sid, signal_name, flags=()):
        root = self._root(name)
        for flag in flags:
            _touch(os.path.join(root, flag))
        proc, log, handle = self._spawn(root, mode, sid)
        try:
            self._wait_signal(proc, os.path.join(root, signal_name), log, handle)
            self._kill(proc)
        finally:
            handle.close()
        snap = os.path.join(root, "snapshots", sid + ".json")
        self.assertTrue(os.path.isfile(snap),
                        "kill 后盘上应有快照：%s\n%s"
                        % (snap, _read_text(log) if os.path.exists(log) else ""))
        return root, snap

    def _resume(self, root, sid, snap):
        # 「慢动作」开关只用于制造 A 的杀点，不应污染 B 的续跑。
        for flag in ("slow.side", "slow.read"):
            try:
                os.remove(os.path.join(root, flag))
            except OSError:
                pass
        proc, log, handle = self._spawn(root, "resume", sid, snap)
        try:
            try:
                rc = proc.wait(timeout=300)
            except subprocess.TimeoutExpired:
                self._kill(proc)
                self.fail("进程 B 超时未收敛；日志：\n%s"
                          % (_read_text(log) if os.path.exists(log) else ""))
        finally:
            handle.close()
        result_path = os.path.join(root, "process_b.json")
        self.assertTrue(os.path.isfile(result_path),
                        "进程 B 未写结果：rc=%r\n%s"
                        % (rc, _read_text(log) if os.path.exists(log) else ""))
        result = json.loads(_read_text(result_path))
        self.assertEqual(rc, 0, "进程 B 异常退出：%r\n%s\n%s"
                         % (rc, result, _read_text(log)))
        return result

    def _run_reference(self):
        root = self._root("reference")
        proc, log, handle = self._spawn(root, "reference", "E2E-REF")
        try:
            rc = proc.wait(timeout=180)
        finally:
            handle.close()
        self.assertEqual(rc, 0, "参照运行失败：\n%s" % _read_text(log))
        return root

    # ── 对账 ─────────────────────────────────────────────────
    @staticmethod
    def _readiness(snap_path, root):
        snap = json.loads(_read_text(snap_path))
        bundle = CK.build(snap, origin="process-A",
                          data_root=os.path.join(root, "data"))
        # 接收端与进程 B 使用同一份只读白名单；便携包本身不携带它。
        ready = CK.resume_readiness(bundle, readonly_tools={"read_probe"})
        boundaries = [x for x in CK.unresumable_of(bundle)
                      if x.get("kind") == "inflight_tool"]
        return snap, bundle, ready, boundaries

    @staticmethod
    def _tree(root):
        out = {}
        for rel in ("attempts.txt", "outbox.log", "report.json"):
            path = os.path.join(root, rel)
            if os.path.exists(path):
                out[rel] = _read_text(path)
        nodes = os.path.join(root, "nodes")
        if os.path.isdir(nodes):
            for fn in sorted(os.listdir(nodes)):
                if fn.endswith(".txt"):
                    out["nodes/" + fn] = _read_text(os.path.join(nodes, fn))
        return out

    def _assert_side_effect_once(self, root):
        attempts = _read_lines(os.path.join(root, "attempts.txt"))
        outbox = _read_lines(os.path.join(root, "outbox.log"))
        self.assertEqual(attempts, ["call side_append"],
                         "副作用工具被调用多次：%r" % attempts)
        self.assertEqual(outbox.count("BEGIN n2"), 1,
                         "副作用被追加了多次：%r" % outbox)
        return outbox

    # ── K1：首个节点执行前 ───────────────────────────────────
    def test_k1_kill_before_first_node_resumes_to_reference(self):
        reference = self._run_reference()
        root, snap = self._kill_at("kill-before-first", "kill_before_first",
                                   "E2E-K1", "signal.armed")
        _snap, _bundle, ready, boundaries = self._readiness(snap, root)
        self.assertEqual(ready["inflight"], 0)
        self.assertTrue(ready["auto_resumable"])
        self.assertEqual(boundaries, [])

        result = self._resume(root, "E2E-K1", snap)
        self.assertFalse(result["blocked"])
        self.assertTrue(result["done"])
        self.assertTrue(result["results"])
        self.assertTrue(all(v == "success" for v in result["results"].values()),
                        result["results"])
        outbox = self._assert_side_effect_once(root)
        self.assertEqual(outbox, ["BEGIN n2", "END n2"])
        self.assertEqual(self._tree(root), self._tree(reference),
                         "K1 续跑产物与一次跑完不一致")

    # ── K2：副作用工具执行中 ─────────────────────────────────
    def test_k2_kill_during_side_effect_blocks_without_second_append(self):
        root, snap = self._kill_at("kill-during-side", "kill_during_side",
                                   "E2E-K2", "signal.side.started",
                                   flags=("slow.side",))
        _snap, _bundle, ready, boundaries = self._readiness(snap, root)
        self.assertEqual(ready["blocked"], 1)
        self.assertFalse(ready["auto_resumable"])
        self.assertEqual(ready["decisions"][0]["action"],
                         IT.ACTION_NEEDS_CONFIRMATION)
        self.assertEqual(boundaries[0]["status"], "conditional")
        self.assertEqual(boundaries[0]["resumable_after"],
                         "replay_if_readonly_else_confirm")
        self.assertEqual(self._assert_side_effect_once(root), ["BEGIN n2"])

        result = self._resume(root, "E2E-K2", snap)
        self.assertTrue(result["blocked"])
        self.assertEqual(result["decisions"][0]["action"],
                         IT.ACTION_NEEDS_CONFIRMATION)
        self.assertEqual(result["attempts_lines"], 1)
        self.assertEqual(self._assert_side_effect_once(root), ["BEGIN n2"],
                         "续跑后不得出现第二次追加")
        # 口径 vs 实测：包的 readiness 必须能预测进程 B 的拦截行为。
        self.assertEqual(result["blocked"], not ready["auto_resumable"])

    # ── K3：工具返回后、mark_finished 前 ─────────────────────
    def test_k3_kill_after_return_before_mark_finished_blocks(self):
        root, snap = self._kill_at("kill-after-return", "kill_after_return",
                                   "E2E-K3", "signal.finished.entered")
        snap_data, _bundle, ready, boundaries = self._readiness(snap, root)
        ledger = (snap_data.get("context") or {}).get("tool_calls") or {}
        self.assertTrue((ledger.get("n1") or {}).get("ok"))
        self.assertNotIn("n2", ledger,
                         "本时点的关键事实：工具已返回但台账尚未落盘")
        self.assertEqual(ready["blocked"], 1)
        self.assertFalse(ready["auto_resumable"])
        self.assertEqual(boundaries[0]["items"], ["n2"])
        self.assertEqual(self._assert_side_effect_once(root),
                         ["BEGIN n2", "END n2"])

        result = self._resume(root, "E2E-K3", snap)
        self.assertTrue(result["blocked"])
        self.assertEqual(result["decisions"][0]["action"],
                         IT.ACTION_NEEDS_CONFIRMATION)
        self.assertEqual(result["attempts_lines"], 1)
        self.assertEqual(self._assert_side_effect_once(root),
                         ["BEGIN n2", "END n2"],
                         "续跑后不得出现第二次追加")
        self.assertEqual(result["blocked"], not ready["auto_resumable"])

    # ── K4：台账已落盘后（附加证据） ─────────────────────────
    def test_k4_kill_after_ledger_recovers_already_done_without_rerun(self):
        reference = self._run_reference()
        root, snap = self._kill_at("kill-after-ledger", "kill_after_ledger",
                                   "E2E-K4", "signal.read.started",
                                   flags=("slow.read",))
        snap_data, _bundle, ready, boundaries = self._readiness(snap, root)
        ledger = (snap_data.get("context") or {}).get("tool_calls") or {}
        self.assertTrue((ledger.get("n2") or {}).get("ok"),
                        "n2 应已在台账中留下完成证据")
        self.assertEqual(ready["blocked"], 0)
        self.assertTrue(ready["auto_resumable"])
        self.assertEqual(ready["decisions"][0]["action"], IT.ACTION_REPLAY)
        self.assertEqual(ready["decisions"][0]["task_id"], "n3")
        self.assertEqual(boundaries[0]["items"], ["n3"])
        # 重要边界：便携包不携带宿主只读白名单。同一份包在不声明
        # read_probe 的接收端会被保守降级为 needs_confirmation。
        strict = CK.resume_readiness(_bundle)
        self.assertFalse(strict["auto_resumable"])
        self.assertEqual(strict["decisions"][0]["action"],
                         IT.ACTION_NEEDS_CONFIRMATION)

        result = self._resume(root, "E2E-K4", snap)
        self.assertFalse(result["blocked"])
        self.assertTrue(result["done"])
        self.assertEqual(result["results"].get("n2"), "success")
        self.assertEqual(self._assert_side_effect_once(root),
                         ["BEGIN n2", "END n2"])
        self.assertEqual(self._tree(root), self._tree(reference),
                         "K4 续跑产物与一次跑完不一致")

    # ── 口径护栏 ─────────────────────────────────────────────
    def test_boundary_contract_is_not_changed_by_e2e(self):
        self.assertEqual(CK.BOUNDARY_STATUS["inflight_tool"], "conditional")
        item = CK.boundary("inflight_tool", ["n2"])
        self.assertEqual(item["status"], "conditional")
        self.assertEqual(item["resumable_after"],
                         "replay_if_readonly_else_confirm")
        empty = CK.resume_readiness({"session_id": "empty", "cursor": {},
                                     "context": {}, "results": {}, "dag": {}})
        self.assertEqual(empty["inflight"], 0)
        self.assertTrue(empty["auto_resumable"])
        self.assertEqual(empty["boundary_status"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
