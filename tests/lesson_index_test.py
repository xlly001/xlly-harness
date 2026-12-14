# -*- coding: utf-8 -*-
"""教训库检索索引测试（lesson_index）。

覆盖：
  1. 特征抽取：错误码（POSIX / WinError / HTTP / exit / signal）与关键字切词；
  2. 工具名 + 错误类别 + 错误码召回，命中项带 score 与 matched；
  3. 工具隔离：按工具召回不会把别的工具拉进来；
  4. 空结果三态：empty_index / no_feature / no_match（不拿近似项凑数）；
  5. 只读保证：建索引 + 召回前后，两个库文件字节与目录清单不变，入参行不被改；
  6. 失效教训不参与召回（场景库 status=invalid）；
  7. 排序确定性 + top_n 截断；
  8. min_score 过滤后返回 no_match，并把被丢掉的 id 放进 dropped；
  9. 索引缓存按文件签名自动重建。

测试使用独立临时数据根（XLLY_DATA / XLLY_LESSONS_FILE / XLLY_FAILURE_LESSONS_FILE），
tearDownClass 清理，不碰全局真实数据根。
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

TMP = tempfile.mkdtemp(prefix="xlly-lesson-index-test-%d-" % os.getpid())
os.environ["XLLY_DATA"] = TMP
os.environ["XLLY_LESSONS_FILE"] = os.path.join(TMP, "lessons_ledger.json")
os.environ["XLLY_LESSONS_EVICTED_FILE"] = os.path.join(TMP, "lessons_evicted.jsonl")
os.environ["XLLY_FAILURE_LESSONS_FILE"] = os.path.join(TMP, "lessons_failures.json")

from xlly_harness.core import lesson_index as I  # noqa: E402
from xlly_harness.core import lessons as L  # noqa: E402


def _paths():
    return (L.path(), L.failures_path(), L._evicted_path())


def _sha(p):
    if not os.path.exists(p):
        return ""
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class LessonIndexTest(unittest.TestCase):

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        for p in _paths():
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        I._CACHE["sig"] = None
        I._CACHE["index"] = None

    def _seed_failures(self):
        L.record(tool="run_shell", error="pytest timed out after 300s",
                 symptom="pytest 卡住超时", root_cause="默认 timeout 太小",
                 correction="把 timeout 提到 600", scope="task")
        L.record(tool="write_file", error="EACCES permission denied: /etc/x.conf",
                 symptom="写配置被拒绝", root_cause="目标目录只读",
                 correction="改写到用户目录", scope="task")
        L.record(tool="win_app", error="WinError 5 access denied",
                 symptom="启动应用失败", root_cause="权限不足",
                 correction="以普通用户重试", scope="task")

    # ── 1. 特征抽取 ────────────────────────────────────────────
    def test_01_extract_features(self):
        codes = I.extract_codes(
            "HTTP 429 Too Many Requests; exit code 127; WinError 5; ENOENT")
        self.assertEqual(sorted(codes),
                         sorted(["http-429", "exit-127", "winerror-5", "enoent"]))
        kws = I.extract_keywords("pytest 超时 timeout the")
        self.assertIn("pytest", kws)
        self.assertIn("timeout", kws)
        self.assertIn("超时", kws)
        self.assertNotIn("the", kws)

    # ── 2. 工具 + 类别 + 错误码召回 ────────────────────────────
    def test_02_recall_by_tool_category_code(self):
        self._seed_failures()
        idx = I.build_index()
        res = I.recall(idx, tool="run_shell", error="timeout after 300s")
        self.assertEqual(res["reason"], "")
        self.assertTrue(res["hits"])
        top = res["hits"][0]
        self.assertEqual(top["doc"]["tool"], "run_shell")
        self.assertIn("tool:run_shell", top["matched"])
        self.assertIn("cat:timeout", top["matched"])
        self.assertGreater(top["score"], 0)

    # ── 3. 工具隔离 ────────────────────────────────────────────
    def test_03_tool_isolation(self):
        self._seed_failures()
        idx = I.build_index()
        res = I.recall(idx, tool="write_file")
        self.assertTrue(res["hits"])
        for h in res["hits"]:
            self.assertEqual(h["doc"]["tool"], "write_file")

    # ── 4. 空结果三态 ──────────────────────────────────────────
    def test_04_empty_index(self):
        idx = I.build_index([], [])
        res = I.recall(idx, tool="run_shell")
        self.assertEqual(res["hits"], [])
        self.assertEqual(res["reason"], "empty_index")
        self.assertTrue(res["message"])

    def test_05_no_feature(self):
        self._seed_failures()
        idx = I.build_index()
        res = I.recall(idx)
        self.assertEqual(res["hits"], [])
        self.assertEqual(res["reason"], "no_feature")
        self.assertTrue(res["message"])

    def test_06_no_match_does_not_fabricate(self):
        self._seed_failures()
        idx = I.build_index()
        res = I.recall(idx, keywords=["no_such_token_zzz"])
        self.assertEqual(res["hits"], [])
        self.assertEqual(res["reason"], "no_match")
        self.assertTrue(res["message"])

    # ── 5. 只读保证 ────────────────────────────────────────────
    def test_07_read_only_and_inputs_untouched(self):
        self._seed_failures()
        rows = L.load().get("lessons") or []
        failures = L.load_failures().get("lessons") or []
        before_rows = json.dumps(rows, ensure_ascii=False, sort_keys=True)
        before_fail = json.dumps(failures, ensure_ascii=False, sort_keys=True)
        before_files = {p: _sha(p) for p in _paths()}
        before_listing = sorted(os.listdir(TMP))

        idx = I.build_index(rows, failures)
        I.recall(idx, tool="run_shell", error="timeout")
        I.recall(idx, text="写配置被拒绝 EACCES")

        self.assertEqual(json.dumps(rows, ensure_ascii=False, sort_keys=True),
                         before_rows)
        self.assertEqual(json.dumps(failures, ensure_ascii=False, sort_keys=True),
                         before_fail)
        self.assertEqual({p: _sha(p) for p in _paths()}, before_files)
        self.assertEqual(sorted(os.listdir(TMP)), before_listing)

    # ── 6. 失效教训不参与召回 ──────────────────────────────────
    def test_08_inactive_scenario_excluded(self):
        res = L.record_tool_failure(
            "run_shell", {"cmd": "pytest -q"},
            "TimeoutError: timed out after 30s",
            correction="加 -x 并抬高 timeout")
        self.assertTrue(L.invalidate(res["id"], "test: invalidated"))
        idx = I.get_index(force=True)
        self.assertNotIn(res["id"], idx["docs"])
        out = I.recall(idx, tool="run_shell")
        self.assertEqual(out["hits"], [])
        self.assertEqual(out["reason"], "empty_index")

    # ── 7. 排序确定性 + top_n ──────────────────────────────────
    def test_09_deterministic_and_top_n(self):
        self._seed_failures()
        idx = I.build_index()
        first = I.recall(idx, text="权限不足 写入失败", top_n=2)
        second = I.recall(idx, text="权限不足 写入失败", top_n=2)
        self.assertEqual([h["id"] for h in first["hits"]],
                         [h["id"] for h in second["hits"]])
        self.assertLessEqual(len(first["hits"]), 2)

    # ── 8. min_score 过滤 ──────────────────────────────────────
    def test_10_min_score_filter(self):
        self._seed_failures()
        idx = I.build_index()
        res = I.recall(idx, tool="run_shell", min_score=999.0)
        self.assertEqual(res["hits"], [])
        self.assertEqual(res["reason"], "no_match")
        self.assertTrue(res["dropped"])

    # ── 9. 缓存按文件签名重建 ──────────────────────────────────
    def test_11_cache_rebuilds_on_change(self):
        self._seed_failures()
        n1 = I.get_index(force=True)["meta"]["docs"]
        L.record(tool="brand_new_tool_zz", error="boom",
                 symptom="新工具首次失败", scope="task")
        n2 = I.get_index()["meta"]["docs"]
        self.assertEqual(n2, n1 + 1)

    # ── 10. reason 文案兜底 ────────────────────────────────────
    def test_12_reason_text_fallback(self):
        for code in I.REASONS:
            text = I.reason_text(code)
            self.assertTrue(text)
            self.assertNotEqual(text, "lesson.index.reason." + code)


if __name__ == "__main__":
    unittest.main(verbosity=2)
