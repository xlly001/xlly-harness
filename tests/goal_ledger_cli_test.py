# -*- coding: utf-8 -*-
"""/goal ledger：账本的用户可见面（[2026-10-11] 新增）。

修复把账本落到了 data/goal_runs/，但如果用户看不到，账本就只是自娱自乐。
本套件钉住三个入口：
  /goal ledger              最近几次 run 一览
  /goal ledger <run_id>     某一次 run 的逐 attempt 明细（带 usage_source）
  /goal 结果尾部            每次跑完自动挂一行账本摘要
以及账本最重要的一句话：**"预算闸能否声称已验证"必须如实显示** ——
只有全部 attempt 都来自厂商真实 usage 才是"可以"，mock/unknown 一律"不可以"。

全程离线：一半用 mock runner，一半用假厂商 SSE 流（替换最底层 _post_json）。
运行：python tests/goal_ledger_cli_test.py
"""
import atexit
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_goal_cli_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.goal_mode import ledger as L  # noqa: E402
from xlly_harness.goal_mode import engine as E  # noqa: E402
from xlly_harness.llm import client as CL  # noqa: E402
from xlly_harness.cli import slash_commands as SC  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


config.PERMISSION_LEVEL = "full"
config.GOAL_MAX_TOKENS = 500000
config.GOAL_MAX_STEP_TOKENS = 125000
config.GOAL_RETRY_TOKENS = 10000
config.GOAL_REROUTE_MIN_TOKENS = 20000

PLAN_1 = json.dumps([{"title": "一步", "task": "做一步", "role": "general",
                      "depends_on": []}], ensure_ascii=False)


def planner_1(goal, context=""):
    return PLAN_1


def runner_mock(spec):
    sink = spec.get("_usage_sink")
    if sink is not None:
        sink["prompt"] = int(sink.get("prompt") or 0) + 800
        sink["completion"] = int(sink.get("completion") or 0) + 200
        sink["total"] = int(sink.get("total") or 0) + 1000
        sink["calls"] = int(sink.get("calls") or 0) + 1
        sink["source"] = "mock"
    return spec.get("id"), "完成"


def verifier_ok(step, goal, sink=None):
    return "OK"


# ── 假厂商流（只为验证"可以声称已验证"这一路的显示）──
class _FakeSSE:
    def __init__(self, lines):
        self._lines = list(lines)

    def __iter__(self):
        return iter(self._lines)


_ORIG_POST = CL._post_json


def fake_post(url, body, api_key, stream=False, timeout=120, retries=2):
    usage = json.dumps({"usage": {"prompt_tokens": 2400, "completion_tokens": 600,
                                  "total_tokens": 3000}}).encode("utf-8")
    content = json.dumps({"choices": [{"delta": {"content": "OK"}}]}).encode("utf-8")
    return _FakeSSE([b"data: " + content + b"\n", b"data: " + usage + b"\n",
                     b"data: [DONE]\n"])


def t1_empty():
    print("\n[T1] 还没有任何 run：如实说没有，而不是装作有")
    out = SC.run_command_capture(None, "/goal ledger")
    check("提示还没有账本", "还没有任何 run 账本" in out, out.strip()[:80])
    out2 = SC.run_command_capture(None, "/goal ledger no_such_run")
    check("查不存在的 run 如实报错", "找不到 run" in out2, out2.strip()[:80])


def t2_list_and_detail_mock():
    print("\n[T2] mock run：列表 + 明细 + 『预算闸验证：不可以』")
    res = E.run_goal("账本可见性", runner=runner_mock, planner=planner_1,
                     verifier=verifier_ok)
    rid = res.get("run_id", "")
    check("run 有 id", bool(rid), rid)
    out = SC.run_command_capture(None, "/goal ledger")
    check("列表里有这次 run", rid in out, out.splitlines()[:3])
    check("列表带来源列", "mock" in out, "")
    detail = SC.run_command_capture(None, "/goal ledger " + rid)
    check("明细里有 manifest", "manifest：有" in detail, "")
    check("明细里有 run_start/run_end", "run_start" in detail and "run_end" in detail)
    check("明细逐 attempt 列出 token", "1000" in detail and "mock" in detail,
          [l for l in detail.splitlines() if "mock" in l][:1])
    check("mock 数据下如实写『不可以』声称已验证",
          "预算闸能否声称已验证：**不可以**" in detail, detail.splitlines()[-1])
    return rid


def t3_result_tail_and_usage():
    print("\n[T3] 结果尾部自动挂账本摘要；/goal 无参用法里带 ledger")
    res = E.run_goal("账本摘要", runner=runner_mock, planner=planner_1,
                     verifier=verifier_ok)
    txt = SC._fmt_goal_result(res)
    check("结果里带账本行", "账本：run " in txt, txt.splitlines()[-1][:100])
    check("账本行写明来源", "mock" in txt, "")
    check("三件套判据可读", "manifest/start/end" in txt, "")
    out = SC.run_command_capture(None, "/goal")
    check("用法提示里带 ledger", "ledger" in out, out.strip()[:120])


def t4_provider_verdict():
    print("\n[T4] 假厂商 usage 的 run：明细必须写『可以』声称已验证")
    CL._post_json = fake_post
    try:
        res = E.run_goal("厂商账本", planner=planner_1)       # 真 runner + 真 verifier
    finally:
        CL._post_json = _ORIG_POST
    rid = res.get("run_id", "")
    detail = SC.run_command_capture(None, "/goal ledger " + rid)
    check("明细里来源为 provider", "provider" in detail, "")
    check("provider 数据下可以声称已验证",
          "预算闸能否声称已验证：可以" in detail,
          [l for l in detail.splitlines() if "预算闸能否" in l])
    check("账本自洽（无自相矛盾行）",
          "自相矛盾" not in detail
          and L.run_summary(rid).get("inconsistent_totals") == [],
          detail.splitlines()[-1])
    return rid


def t5_http_route(rid_provider: str):
    print("\n[T5] 接口端 /v1/mode/ledger 同源（列表 / 明细 / 404）")
    from xlly_harness.server import routes_mode as RM
    body, code = RM.ledger("")
    check("列表 200", code == 200 and isinstance(body.get("runs"), list), code)
    check("列表里每条都带『能否声称已验证』判据",
          all("verified_budget_claim" in r for r in body["runs"]),
          [r.get("verified_budget_claim") for r in body["runs"]][:1])
    check("provider 那次在列表里且可以声称已验证",
          any(r.get("run_id") == rid_provider
              and r["verified_budget_claim"].get("verified") is True
              for r in body["runs"]), "")
    d1, c1 = RM.ledger(rid_provider)
    check("明细 200 且 attempts 带 usage_source",
          c1 == 200 and bool(d1.get("attempts"))
          and all("usage_source" in a for a in d1["attempts"]), c1)
    d2, c2 = RM.ledger("no_such_run")
    check("未知 run -> 404（不假装有）", c2 == 404 and "找不到" in d2.get("error", ""), (c2, d2))


if __name__ == "__main__":
    t1_empty()
    rid_mock = t2_list_and_detail_mock()
    t3_result_tail_and_usage()
    rid_provider = t4_provider_verdict()
    t5_http_route(rid_provider)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("/goal ledger 可见性测试全部通过")
    sys.exit(0)