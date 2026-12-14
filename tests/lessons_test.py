# -*- coding: utf-8 -*-
"""[2026-11-09 新增] 教训闭环测试（R136.68 / AC136.68.1-.8）。

覆盖：
  1. 数据结构 + 原子写
  2. 损坏自愈（坏文件改名留证，不静默丢）
  3. 三处写入时机（工具失败自动 / 用户纠正需确认 / goal 中止自动）
  4. 检索注入 Top-N + 注入 token 成本实测
  5. 度量表（≥3 条教训：命中 / 采纳 / 复发率）
  6. 核心反例：同类错误第二次被「上次教训」拦住（桩模型，不调远端）
  7. 反例另一面：没有可执行拦截条件时照样犯，复发率如实上升
  8. 条数/字节上限与淘汰（淘汰写审计 JSONL；审计失败则不淘汰）
  9. 引擎接入点：_sd_stop 真的会写一条 goal 中止教训

测试用自己的临时数据根（XLLY_LESSONS_FILE / XLLY_DATA），tearDownClass 清理，
不碰全局真实数据根。
"""
import glob
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

TMP = tempfile.mkdtemp(prefix="xlly-lessons-test-%d-" % os.getpid())
os.environ["XLLY_DATA"] = TMP
os.environ["XLLY_LESSONS_FILE"] = os.path.join(TMP, "lessons_ledger.json")
os.environ["XLLY_LESSONS_EVICTED_FILE"] = os.path.join(TMP, "lessons_evicted.jsonl")
os.environ["XLLY_FAILURE_LESSONS_FILE"] = os.path.join(TMP, "lessons_failures.json")

from xlly_harness.core import lessons as L  # noqa: E402


class LessonsTest(unittest.TestCase):

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        for p in (L.path(), L._evicted_path()):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
            except Exception:
                pass
        for p in glob.glob(L.path() + ".corrupt-*"):
            try:
                os.remove(p)
            except Exception:
                pass

    # ── AC136.68.1 数据结构 + 原子写 ────────────────────────────
    def test_01_schema_and_atomic_write(self):
        res = L.record_tool_failure(
            "run_shell", {"cmd": "pytest -q", "timeout": 30},
            "timeout after 30s",
            correction="改用 pytest -x 并把 timeout 提到 300",
            verification="同一测试 10 分钟内跑完",
            turn_id="turn-001")
        self.assertTrue(res["recorded"])
        self.assertTrue(res["saved"], res.get("why"))
        self.assertTrue(os.path.exists(L.path()))

        row = L.get(res["id"])
        self.assertIsNotNone(row)
        for k in ("id", "fingerprint", "error_class", "correction",
                  "verification", "source", "scope", "status",
                  "hits", "adopted", "recurrences", "created"):
            self.assertIn(k, row)
        fp = row["fingerprint"]
        for k in ("task_type", "tool", "arg_digest", "arg_signature",
                  "scenario_key"):
            self.assertIn(k, fp)
        self.assertEqual(row["error_class"], "timeout")
        self.assertEqual(row["source"]["origin"], "tool_failure")
        self.assertEqual(row["source"]["turn_id"], "turn-001")
        self.assertEqual(row["scope"], "project")

        # 原子写：落盘后不应残留 .tmp 中间文件
        leftovers = glob.glob(os.path.join(TMP, "*.tmp*"))
        self.assertEqual(leftovers, [], "原子写残留中间文件：%s" % leftovers)

        # 重新读回内容一致
        again = L.get(res["id"])
        self.assertEqual(again["correction"], row["correction"])

    # ── AC136.68.2 损坏自愈 ────────────────────────────────────
    def test_02_corrupt_self_heal(self):
        with open(L.path(), "w", encoding="utf-8") as f:
            f.write("{ 这不是合法 JSON")
        d = L.load()
        self.assertEqual(d["lessons"], [])
        bad = glob.glob(L.path() + ".corrupt-*")
        self.assertEqual(len(bad), 1, "坏文件必须改名留证")
        with open(bad[0], "r", encoding="utf-8") as f:
            self.assertIn("这不是合法 JSON", f.read())

        # 结构不合法（顶层不是含 lessons 的对象）同样留证
        with open(L.path(), "w", encoding="utf-8") as f:
            json.dump({"foo": 1}, f)
        self.assertEqual(L.load()["lessons"], [])
        self.assertEqual(len(glob.glob(L.path() + ".corrupt-*")), 2)

    # ── AC136.68.3 三处写入时机 + 人工确认边界 ─────────────────
    def test_03_three_write_triggers(self):
        # 1) 工具失败：自动采集
        r1 = L.record_tool_failure("read_file", {"path": "a.txt"},
                                   "no such file", turn_id="t1")
        self.assertTrue(r1["recorded"])
        self.assertEqual(L.get(r1["id"])["source"]["origin"], "tool_failure")

        # 2) 用户纠正：未确认不落库
        before = len(L.list_all())
        prop = L.propose_user_correction(
            "不要先改配置", "先备份再改配置", tool="read_file",
            args={"path": "a.txt"})
        self.assertTrue(prop["requires_confirmation"])
        self.assertIn("确认", prop["confirmation_prompt"])
        r2 = L.record_user_correction(
            "不要先改配置", "先备份再改配置", tool="read_file",
            args={"path": "a.txt"}, confirmed=False)
        self.assertFalse(r2["recorded"])
        self.assertEqual(r2["reason"], "needs-confirmation")
        self.assertEqual(len(L.list_all()), before, "未确认不得落库")

        # 确认后才落库，并把同场景的旧工具教训置为 invalid
        r3 = L.record_user_correction(
            "不要先改配置", "先备份再改配置", tool="read_file",
            args={"path": "a.txt"}, confirmed=True, turn_id="t2")
        self.assertTrue(r3["recorded"])
        self.assertIn(r1["id"], r3.get("invalidated") or [])
        self.assertEqual(L.get(r1["id"])["status"], "invalid")
        self.assertTrue(L.get(r3["id"])["guard"]["blockable"])

        # 3) goal 中止：自动采集（超预算 / 连续失败）
        g1 = L.record_goal_abort("daily_usd", "今日预算已用完",
                                 turn_id="run-1")
        self.assertTrue(g1["recorded"])
        self.assertEqual(L.get(g1["id"])["error_class"], "budget_exceeded")
        g2 = L.record_goal_abort("consec_fails", "连续失败 3 次",
                                 turn_id="run-2")
        self.assertTrue(g2["recorded"])
        self.assertEqual(L.get(g2["id"])["error_class"], "consecutive_failure")
        self.assertEqual(L.get(g2["id"])["source"]["origin"], "goal_abort")

    # ── AC136.68.4 检索注入 + token 成本实测 ───────────────────
    def test_04_recall_and_injection_cost(self):
        fp = L.fingerprint("tool_exec", "run_shell", {"cmd": "pytest -q"})
        r = L.record_tool_failure(
            "run_shell", {"cmd": "pytest -q"}, "timeout",
            correction="改用 pytest -x", verification="10 分钟内结束")
        L.record_tool_failure(
            "write_file", {"path": "out.md"}, "permission denied",
            correction="先 chmod 再写")
        L.record_goal_abort("daily_usd", "预算用尽")

        got = L.recall(fp=fp, top_n=3)
        self.assertTrue(got["text"])
        self.assertEqual(got["ids"][0], r["id"], "精确场景指纹必须排第一")
        self.assertGreaterEqual(L.get(r["id"])["hits"], 1)

        cost = L.injection_cost(fp=fp, top_n=3,
                                baseline_prompt="x" * 1000)
        self.assertEqual(cost["baseline_bytes"], 1000)
        self.assertEqual(cost["delta_bytes"],
                         len(cost["text"].encode("utf-8")))
        self.assertEqual(cost["injected_bytes"],
                         cost["baseline_bytes"] + cost["delta_bytes"])
        self.assertEqual(cost["approx_tokens"],
                         (cost["delta_bytes"] + 3) // 4)
        self.assertIn("教训注入成本", cost["line"])
        # 成本测算本身不算一次命中
        self.assertEqual(L.get(r["id"])["hits"], 1)

    # ── AC136.68.5 度量表（≥3 条） ─────────────────────────────
    def test_05_metrics_table(self):
        a = L.record_tool_failure(
            "run_shell", {"cmd": "make"}, "timeout",
            correction="改用 make -j4")
        b = L.record_goal_abort("daily_usd", "预算用尽")
        c = L.record_user_correction(
            "先别删文件", "先移到 _attic", tool="delete_file",
            args={"path": "x"}, confirmed=True)
        L.mark_adopted(a["id"])
        L.recall(fp=L.get(a["id"])["fingerprint"])
        L.recall(fp=L.get(b["id"])["fingerprint"])
        # 预算 gate 第二次停 → 记复发
        L.record_goal_abort("daily_usd", "预算又用尽")

        m = L.metrics()
        self.assertGreaterEqual(len(m["lessons"]), 3)
        self.assertGreaterEqual(m["totals"]["hits"], 2)
        self.assertGreaterEqual(m["totals"]["adopted"], 1)
        self.assertGreaterEqual(m["totals"]["recurrences"], 1)
        by_id = {row["id"]: row for row in m["lessons"]}
        self.assertEqual(by_id[a["id"]]["adopted"], 1)
        brow = by_id[b["id"]]
        self.assertEqual(brow["recurrences"], 1)
        expect = round(1 / float(max(1, brow["hits"] + 1)), 4)
        self.assertEqual(brow["recurrence_rate"], expect)
        self.assertIn(c["id"], by_id)

    # ── AC136.68.6 核心反例：可拦 ──────────────────────────────
    def test_06_counterexample_blockable(self):
        """桩模型：同一场景第二次出现时，若注入了上次教训就改走安全路径。"""
        fp = L.fingerprint("tool_exec", "run_shell",
                           {"cmd": "pytest --maxfail=1", "timeout": 30})

        def stub_plan(guard):
            # 只认「可执行拦截」；没有教训时它会照原样再跑一次
            return "safe_path" if guard.get("blocked") else "run_shell"

        first = stub_plan(L.plan_guard(fp))
        self.assertEqual(first, "run_shell", "第一次没有教训，应照旧")
        # 第一次真的失败了 → 自动沉淀带有替代做法的教训
        L.record_tool_failure(
            "run_shell", {"cmd": "pytest --maxfail=1", "timeout": 30},
            "timeout after 30s",
            correction="改用 safe_path：先跑单测子集，再逐步放大",
            verification="同一命令不再超时")

        guard = L.plan_guard(fp)
        self.assertTrue(guard["blocked"], guard.get("text"))
        self.assertIn("safe_path", guard["text"])
        second = stub_plan(guard)
        self.assertEqual(second, "safe_path", "第二次必须被上次教训拦住")

        row = L.get(guard["lesson_id"])
        self.assertEqual(row["recurrences"], 0, "被拦住就不该记复发")
        self.assertEqual(row["blocked_count"], 1)

    # ── AC136.68.7 反例另一面：不可拦 ──────────────────────────
    def test_07_counterexample_unblockable(self):
        fp = L.fingerprint("tool_exec", "run_shell", {"cmd": "npm test"})
        first = L.record_tool_failure(
            "run_shell", {"cmd": "npm test"}, "timeout after 120s")
        self.assertTrue(first["recorded"])

        guard = L.plan_guard(fp)
        self.assertFalse(guard["blocked"])
        self.assertTrue(guard["warned"], "没有替代方案时至少要有提示")
        self.assertEqual(guard["action"], "warn")

        # 桩模型只看 blocked，没人拦就照样跑 → 同类错误第二次发生
        action = "safe_path" if guard["blocked"] else "run_shell"
        self.assertEqual(action, "run_shell")
        again = L.record_tool_failure(
            "run_shell", {"cmd": "npm test"}, "timeout after 120s")
        self.assertTrue(again.get("recurrence"), "第二次失败必须记成复发")

        row = L.get(first["id"])
        self.assertEqual(row["recurrences"], 1)
        self.assertEqual(row["hits"], 1)
        mrow = [r for r in L.metrics()["lessons"] if r["id"] == first["id"]][0]
        self.assertEqual(mrow["recurrence_rate"], 0.5)

    # ── AC136.68.8 上限与淘汰 ──────────────────────────────────
    def test_08_limits_and_eviction(self):
        with mock.patch.object(L, "MAX_LESSONS", 5), \
                mock.patch.object(L, "MAX_BYTES", 10 ** 7):
            for i in range(7):
                L.record_tool_failure(
                    "tool_%d" % i, {"i": i}, "boom %d" % i,
                    correction="fix %d" % i)
        self.assertLessEqual(len(L.list_all()), 5)
        ev = L.list_evicted()
        self.assertGreaterEqual(len(ev), 2, "被淘汰的教训必须写审计")
        for e in ev:
            self.assertTrue(e.get("evicted_at"))
            self.assertIn("limits", e.get("evict_reason") or "")

        # 失效教训优先被淘汰
        act = L.record_tool_failure("keep_me", {"k": 1}, "err",
                                    correction="keep")
        dead = L.record_tool_failure("drop_me", {"k": 2}, "err",
                                     correction="drop")
        L.invalidate(dead["id"], "测试：判为失效")
        with mock.patch.object(L, "MAX_LESSONS", 2), \
                mock.patch.object(L, "MAX_BYTES", 10 ** 7):
            L.record_tool_failure("new_one", {"k": 3}, "err",
                                  correction="new")
        ids = {l["id"] for l in L.list_all()}
        self.assertNotIn(dead["id"], ids, "失效教训应优先淘汰")
        self.assertIn(act["id"], ids)

    def test_09_eviction_audit_failure_keeps_data(self):
        """审计写不进去时宁可超限，也不静默丢教训。"""
        with mock.patch.object(L, "MAX_LESSONS", 2), \
                mock.patch.object(L, "MAX_BYTES", 10 ** 7), \
                mock.patch.object(L, "_append_evicted",
                                  return_value=(False, "disk full")):
            for i in range(4):
                r = L.record_tool_failure(
                    "audit_tool_%d" % i, {"i": i}, "err",
                    correction="fix")
                self.assertEqual(r.get("evicted"), 0)
        self.assertGreaterEqual(len(L.list_all()), 4)
        self.assertEqual(L.list_evicted(), [])

    # ── 引擎接入点 ─────────────────────────────────────────────
    def test_10_engine_stop_hook(self):
        import xlly_harness.goal_mode.engine as E
        orig = (E.save_state, E._put_state, E._sd_emit, E.note)
        E.save_state = lambda *a, **k: {}
        E._put_state = lambda *a, **k: {}
        E._sd_emit = lambda *a, **k: None
        E.note = lambda *a, **k: None
        try:
            st = {"goal_id": "g1", "run_id": "r1", "state": "running"}
            self.assertTrue(E._sd_stop(st, None, 3, "连续失败 3 次",
                                       "consec_fails"))
        finally:
            (E.save_state, E._put_state, E._sd_emit, E.note) = orig

        rows = [l for l in L.list_all()
                if l.get("error_class") == "consecutive_failure"]
        self.assertEqual(len(rows), 1, "goal 中止必须自动沉淀一条教训")
        self.assertEqual(rows[0]["source"]["origin"], "goal_abort")
        self.assertEqual(rows[0]["source"]["turn_id"], "r1")

    # ── 辅助：i18n 回落与纠正识别 ──────────────────────────────
    def test_11_i18n_fallback_and_correction_detect(self):
        self.assertEqual(
            L._msg("lesson.__missing_key__", "回落到中文原文"), "回落到中文原文")
        self.assertEqual(
            L._msg("lesson.__missing_key2__", "值={v}", v=7), "值=7")
        self.assertTrue(L.looks_like_correction("不对，应该先跑测试"))
        self.assertTrue(L.looks_like_correction("Don't edit that file"))
        self.assertFalse(L.looks_like_correction("继续跑测试"))


class FailureLessonLibraryTest(unittest.TestCase):
    """[2026-11-10 新增 · L17] 失败教训沉淀库：record / lookup / feedback。

    重点不是「存得下」，而是「下次取得到并影响排序」：非空库必须能按指纹命中、
    归一化必须幂等、重复记录必须真去重；衰减与判无效只降权、不删条目。
    """

    def setUp(self):
        os.makedirs(TMP, exist_ok=True)
        p = L.failures_path()
        for f in [p] + glob.glob(p + ".corrupt-*"):
            try:
                os.remove(f)
            except FileNotFoundError:
                pass
            except Exception:
                pass

    @classmethod
    def tearDownClass(cls):
        # 只清本类产物；TMP 目录由 LessonsTest.tearDownClass 统一删除。
        p = L.failures_path()
        for f in [p] + glob.glob(p + ".corrupt-*"):
            try:
                os.remove(f)
            except Exception:
                pass

    def _record(self, **kw):
        kw.setdefault("tool", "run_shell")
        kw.setdefault("error", "TimeoutError: timed out after 30s")
        kw.setdefault("symptom", "pytest -q 卡住不动")
        kw.setdefault("root_cause", "用例里有真实网络等待")
        kw.setdefault("correction", "加 --timeout=60 并跳过网络用例")
        kw.setdefault("scope", "tool")
        kw.setdefault("task_id", "task-001")
        return L.record(**kw)

    def _rows(self):
        return L.load_failures().get("lessons") or []

    def _row(self, fp):
        for r in self._rows():
            if r.get("fingerprint") == fp:
                return r
        return None

    # ── 主路径 ─────────────────────────────────────────────────
    def test_01_record_lookup_feedback(self):
        r = self._record()
        self.assertTrue(r["recorded"], r)
        self.assertTrue(r["saved"], r.get("why"))
        self.assertTrue(os.path.exists(L.failures_path()), "必须落盘")

        row = self._row(r["fingerprint"])
        for k in ("fingerprint", "symptom", "root_cause", "correction", "scope",
                  "hits", "last_hit", "source_task"):
            self.assertIn(k, row, "字段缺失：%s" % k)
        self.assertEqual(row["hits"], 1)
        self.assertEqual(row["scope"], "tool")
        self.assertEqual(row["source_task"], "task-001")
        self.assertAlmostEqual(row["base_weight"], 1.0)

        got = L.lookup(fingerprint=r["fingerprint"], record_hits=False)
        self.assertEqual(got["ids"][0], r["fingerprint"], "非空库必须能命中已知指纹")
        self.assertEqual(got["count"], 1)

        ok = L.feedback(r["fingerprint"], worked=True)
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["adopted"], 1)
        self.assertGreater(ok["weight"], 0.0)

        L.feedback(r["fingerprint"], worked=False)
        bad = L.feedback(r["fingerprint"], worked=False)
        self.assertEqual(bad["ineffective"], 2)
        self.assertLess(bad["base_weight"], 0.3, "判无效要降权更狠")
        self.assertGreaterEqual(bad["base_weight"], L.FAILURE_INEFFECTIVE_FLOOR)
        self.assertIsNotNone(self._row(r["fingerprint"]), "判无效也只能降权，不能删")
        still = L.lookup(fingerprint=r["fingerprint"], record_hits=False)
        self.assertIn(r["fingerprint"], still["ids"], "降权后仍应可检索到")

    def test_02_dedupe_counts(self):
        r1 = self._record()
        r2 = self._record()
        self.assertTrue(r2["deduped"], "同指纹第二次必须走去重分支")
        self.assertFalse(r2["recorded"])
        self.assertEqual(r2["total"], r1["total"], "去重后总数不变")
        self.assertEqual(r2["hits"], 2, "同指纹命中数 +1")
        self.assertEqual(len(self._rows()), 1)
        self.assertEqual(self._row(r1["fingerprint"])["hits"], 2)
        # 同指纹以更宽范围重复写入（tool -> task）= 升级，必须生效
        up = L.record(tool="run_shell",
                      error="TimeoutError: timed out after 30s", scope="task")
        self.assertEqual(up["scope_action"], "upgraded")
        self.assertEqual(self._row(r1["fingerprint"])["scope"], "task")

    # ── 四态区分：显式 0 / 未知反馈 ────────────────────────────
    def test_02b_explicit_zero_top_n_is_not_the_default(self):
        """判据 1：显式 ``0`` 与「未指定」必须分开，不能被 ``or`` 折叠成默认值。

        改前 ``max(1, int(top_n or 3))`` 把 ``top_n=0`` 当「没填」→ 返回 3 条；
        改后 ``0`` 就是「一条都不要」。默认值只在 ``None`` 时生效。
        """
        r = self._record()
        zero = L.lookup(fingerprint=r["fingerprint"], top_n=0, record_hits=False)
        self.assertEqual(zero["count"], 0, "top_n=0 是「不要」，不是「用默认 3」")
        self.assertEqual(zero["ids"], [])
        default = L.lookup(fingerprint=r["fingerprint"], record_hits=False)
        self.assertEqual(default["count"], 1, "不传 top_n 才走默认")

        # recall / metrics 走场景库，单独播种一条可命中的教训。
        fp = L.fingerprint("tool_exec", "run_shell", {"cmd": "pytest -q"})
        L.record_tool_failure("run_shell", {"cmd": "pytest -q"}, "timeout",
                              correction="改用 pytest -x")
        none_recall = L.recall(fp=fp, top_n=0, record_hits=False)
        self.assertEqual(none_recall["ids"], [], "top_n=0 时不得返回任何教训")
        self.assertEqual(none_recall["text"], "", "零条时不能凭空拼出注入文本")
        self.assertGreaterEqual(
            len(L.recall(fp=fp, record_hits=False)["ids"]), 1, "默认仍要能命中")
        self.assertGreaterEqual(len(L.metrics()["lessons"]), 1)
        self.assertEqual(L.metrics(limit=0)["lessons"], [],
                         "limit=0 是「不要」，不是「用默认 20」")

    def test_02c_unknown_feedback_is_not_a_penalty(self):
        """判据 1：``worked=None``（未知）不得被当成 ``False``（无效）降权。

        改前 ``if worked: ... else: 判无效`` 让 None 落进 else，直接写
        ``ineffective += 1`` 并 ×0.5 —— 一次「不知道」永久压掉半条权重。
        改后未知信号只回复 ``ok=False``，不落盘。
        """
        r = self._record()
        before = self._row(r["fingerprint"])["base_weight"]

        got = L.feedback(r["fingerprint"], worked=None)
        self.assertFalse(got["ok"], got)
        self.assertIn("no-signal", got["why"])

        row = self._row(r["fingerprint"])
        self.assertEqual(row["base_weight"], before, "未知反馈不得降权")
        self.assertEqual(row.get("ineffective") or 0, 0)
        self.assertNotIn("last_feedback", row, "未知反馈不得留下引用痕迹")

    # ── 指纹归一化 ─────────────────────────────────────────────
    def test_03_normalize_idempotent_and_variants(self):
        a = ("RuntimeError: failed at 2026-11-10T12:34:56 in "
             "/home/u/proj/app.py after 30s id=7f3a9c2b")
        b = ("RuntimeError: failed at 2025-01-02 08:00:00 in "
             "C:\\work\\other\\app.py after 99s id=deadbeef")
        na, nb = L.normalize_error(a), L.normalize_error(b)
        self.assertEqual(na, nb, "时间戳/路径/随机 id/数字必须被抹平")
        self.assertEqual(L.normalize_error(na), na, "归一化必须幂等")
        self.assertEqual(L.failure_fingerprint("run_shell", a),
                         L.failure_fingerprint("run_shell", b))
        self.assertNotEqual(L.failure_fingerprint("write_file", a),
                            L.failure_fingerprint("run_shell", a),
                            "不同工具不能共用指纹")
        self.assertNotEqual(L.failure_fingerprint("run_shell", "PermissionError: denied"),
                            L.failure_fingerprint("run_shell", a),
                            "不相干错误不能混同")

    # ── 衰减 / 淘汰口径 ────────────────────────────────────────
    def test_04_decay_never_deletes(self):
        r = self._record(now="2024-01-01T00:00:00")
        row = self._row(r["fingerprint"])
        fresh = L.lesson_weight(row, now="2024-01-02T00:00:00")
        stale = L.lesson_weight(row, now="2025-01-01T00:00:00")
        self.assertLess(stale, fresh, "长期未命中必须降权")
        self.assertGreaterEqual(stale, L.FAILURE_WEIGHT_FLOOR, "降权有下限，不归零")
        self.assertEqual(len(self._rows()), 1, "衰减不等于删除")
        self.assertIn(r["fingerprint"],
                      L.lookup(fingerprint=r["fingerprint"], record_hits=False,
                               now="2030-01-01T00:00:00")["ids"])

    # ── 原子写 / 坏文件 ────────────────────────────────────────
    def test_05_atomic_write_no_tmp_left(self):
        self._record()
        d = os.path.dirname(L.failures_path())
        self.assertEqual(glob.glob(os.path.join(d, ".tmp-json-*")), [],
                         "原子写不能遗留临时文件")
        with open(L.failures_path(), "r", encoding="utf-8") as f:
            self.assertIn("fingerprint", json.load(f)["lessons"][0])

    def test_06_corrupt_rejected_and_preserved(self):
        p = L.failures_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write("{ 这不是合法 JSON")
        self.assertEqual(L.load_failures()["lessons"], [], "坏文件必须拒绝加载")
        bak = glob.glob(p + ".corrupt-*")
        self.assertEqual(len(bak), 1, "坏文件必须留档，不能静默丢弃")
        with open(bak[0], "r", encoding="utf-8") as f:
            self.assertIn("不是合法 JSON", f.read())

        with open(p, "w", encoding="utf-8") as f:
            json.dump({"lessons": "not-a-list"}, f)
        self.assertEqual(L.load_failures()["lessons"], [], "结构不合法同样拒绝")
        self.assertEqual(len(glob.glob(p + ".corrupt-*")), 2)

        r = self._record()
        self.assertTrue(r["saved"], "坏库留档后应能重建")

    # ── 「存了等于没存」三条自检 ───────────────────────────────
    def test_07_self_check(self):
        empty = L.self_check()
        self.assertTrue(empty["ok"], empty)
        self.assertEqual(empty["library_size"], 0)
        r = self._record()
        sc = L.self_check()
        self.assertTrue(sc["ok"], sc)
        self.assertTrue(sc["index"], "非空库必须能命中已知指纹")
        self.assertTrue(sc["normalize_idempotent"])
        self.assertTrue(sc["dedupe"])
        self.assertEqual(sc["library_size"], 1)
        self.assertIsNotNone(self._row(r["fingerprint"]))

    # ── 排序与生效范围 ─────────────────────────────────────────
    def test_08_rank_and_scope(self):
        a = self._record()
        self._record()                                   # a 命中 2 次
        b = self._record(tool="write_file",
                         error="PermissionError: permission denied")
        got = L.lookup(tool="run_shell", record_hits=False)
        self.assertEqual(got["ids"], [a["fingerprint"]], "同工具优先，且按命中数排序")
        self.assertNotIn(b["fingerprint"], got["ids"])

        c = self._record(tool="data_set", error="KeyError: 'name'", scope="global")
        self.assertEqual(len(self._rows()), 3)
        only_global = L.lookup(scope="global", record_hits=False)
        self.assertEqual(only_global["ids"], [c["fingerprint"]])
        self.assertEqual(L.lookup(scope=["tool"], record_hits=False)["count"], 2)

    # ── 范围只升不降 ───────────────────────────────────────────
    def test_09_scope_upgrade_only(self):
        g = self._record(scope="global")
        self.assertEqual(g["scope"], "global")
        down = self._record(scope="task")
        self.assertTrue(down["deduped"], down)
        self.assertEqual(down["scope"], "global", "降级尝试不得改动已登记的 global")
        self.assertEqual(down["scope_action"], "downgrade-refused")
        self.assertEqual(self._row(g["fingerprint"])["scope"], "global")

        t = self._record(tool="write_file", error="PermissionError: permission denied",
                         scope="tool")
        self.assertEqual(t["scope"], "tool")
        up = self._record(tool="write_file", error="PermissionError: permission denied",
                          scope="global")
        self.assertTrue(up["deduped"], up)
        self.assertEqual(up["scope"], "global", "升级必须成功")
        self.assertEqual(up["scope_action"], "upgraded")
        self.assertEqual(self._row(t["fingerprint"])["scope"], "global")

    # ── 两条衰减轴叠加后的最终下限 ─────────────────────────────
    def test_10_worst_case_weight_floor(self):
        created, now = "2026-08-12T00:00:00", "2026-11-10T00:00:00"   # 恰好 90 天
        r = self._record(now=created)
        row = self._row(r["fingerprint"])
        trace = [("created", float(row["base_weight"]), L.lesson_weight(row, now))]
        for i in range(1, 9):
            fb = L.feedback(r["fingerprint"], worked=False, now=now)
            trace.append(("feedback#%d" % i, float(fb["base_weight"]), float(fb["weight"])))
        for step, base, weight in trace:
            print("weight-trace %-11s base=%.6f weight=%.6f" % (step, base, weight))
            self.assertGreaterEqual(weight, L.FAILURE_INEFFECTIVE_FLOOR, step)
            self.assertLessEqual(weight, 1.0, step)
            self.assertGreaterEqual(base, L.FAILURE_INEFFECTIVE_FLOOR, step)

        final = self._row(r["fingerprint"])
        self.assertEqual(final["ineffective"], 8)
        self.assertAlmostEqual(final["base_weight"], L.FAILURE_INEFFECTIVE_FLOOR, places=6)
        # 时间衰减落到 0.15 下限、base 也落到 0.02 下限，相乘 = 0.003：
        # 只有 lesson_weight 末尾的第二次夹取能把它抬回 0.02。
        raw = final["base_weight"] * L.FAILURE_WEIGHT_FLOOR
        self.assertLess(raw, L.FAILURE_INEFFECTIVE_FLOOR, "这里必须由最终夹取兜底")
        self.assertGreaterEqual(L.lesson_weight(final, "2029-01-01T00:00:00"),
                                L.FAILURE_INEFFECTIVE_FLOOR)
        self.assertIsNotNone(self._row(r["fingerprint"]), "降权到下限也不删除")


if __name__ == "__main__":
    unittest.main(verbosity=2)
