# -*- coding: utf-8 -*-
"""自主动作**硬护栏**反例验证：把上限调到极小值，实测"真的停、停因正确、不再偷跑"。

为什么需要（2026-11-09）：
  用户的原话是"避免按量付费的云服务器上它自己把自己跑欠费"。只打日志、
  只返回错误都不算停 —— 判据是：触顶后**不再发起任何工具调用或模型调用**，
  且停因同时出现在返回体（用户可见/事件流）与 ``autonomy_stops.jsonl``（可检索）。

覆盖五类上限：
  1. 单会话累计工具调用次数  GOAL_MAX_TOOL_CALLS
  2. 单会话累计 token        GOAL_MAX_TOKENS
  3. 挂钟时间                GOAL_MAX_SECONDS
  4. 连续失败次数            GOAL_MAX_CONSEC_FAILS
  5. DAG 节点重试总次数      DAG_MAX_TOTAL_RETRIES / max_total_retries
  + 单轮工具调用硬闸        MAX_TOOL_CALLS_PER_TURN（agent/loop.py，执行前判）

反例之后的"正常值"用例证明不误伤：默认阈值下两轮正常跑完，只有轮数上限
（max_rounds）该停的地方才停；DAG 一次失败后重试成功，不产生停止记录。

零第三方依赖，纯标准库。运行：``python tests/autonomy_limits_test.py``。
"""
import asyncio
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_autolimit_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _state():
    from xlly_harness import config
    p = os.path.join(config.ROOT_DIR, "goal_state.json")
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                            # noqa: BLE001
        return {}


def _stops():
    from xlly_harness import autonomy_stop
    return autonomy_stop.read_all()


def _last_stop(gate, mode=None):
    for r in reversed(_stops()):
        if str(r.get("gate") or "") != gate:
            continue
        if mode and str(r.get("mode") or "") != mode:
            continue
        return r
    return {}


def _reset_limits():
    """每例独立：把五类阈值显式写回正常值，避免上一例的极小值串味。"""
    from xlly_harness import config
    config.GOAL_MAX_TOOL_CALLS = 500
    config.GOAL_MAX_TOKENS = 500_000
    config.GOAL_MAX_SECONDS = 7200
    config.GOAL_MAX_CONSEC_FAILS = 5
    config.MAX_TOOL_CALLS_PER_TURN = 300
    # [2026-11-09 新增·H10] 空转闸默认值也复位，避免上一例的 N 串味
    config.GOAL_SELFDRIVE_IDLE_ROUNDS = 2


def _run(label, turn, max_rounds=3, on_event=None):
    from xlly_harness.goal_mode import engine as ge
    print()
    print("反例用例：%s" % label)
    print("-" * 62)
    return ge.run_selfdrive("整理季度报表并核对数字", turn, max_rounds=max_rounds,
                            on_event=on_event)


def case_tool_calls():
    """单会话累计工具调用上限：第 1 轮就超，轮末立刻停，不跑第 2 轮。"""
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    config.GOAL_MAX_TOOL_CALLS = 1
    calls = {"n": 0}
    events = []

    def turn(_p):
        calls["n"] += 1
        return "本轮调了两个工具", {"content_chars": 8, "tools": 2,
                                    "stop": "ok", "tokens": 0}

    res = _run("单会话工具调用上限=1（本轮 tools=2）", turn,
               on_event=lambda k, p: events.append((k, p)))
    check("状态是 PAUSED", str(res.get("state")) == ge.GOAL_PAUSED, res.get("state"))
    check("stop_gate 是 tool_calls", res.get("stop_gate") == "tool_calls", res)
    check("停因点名工具调用上限", "工具调用" in str(res.get("reason") or ""),
          res.get("reason"))
    check("只跑了 1 轮（停下来后没有再发提示词）", calls["n"] == 1, calls["n"])
    check("累计工具次数已记账", int(res.get("tool_calls") or 0) == 2, res)
    kinds = [k for k, _p in events]
    check("事件流里有 stop", "stop" in kinds, kinds)
    _ev = [p for k, p in events if k == "stop"]
    check("stop 事件带 gate 与读数",
          bool(_ev) and _ev[-1].get("gate") == "tool_calls"
          and "readings" in _ev[-1], _ev[-1] if _ev else "")
    rec = _last_stop("tool_calls", "selfdrive")
    check("停止记录可检索（selfdrive/tool_calls）", bool(rec), _stops()[-1:])
    if rec:
        rd = rec.get("readings") or {}
        check("记录带当时读数（tool_calls/limits）",
              int(rd.get("tool_calls") or 0) == 2
              and int((rd.get("limits") or {}).get("max_tool_calls") or 0) == 1, rd)


def case_tokens():
    """单会话 token 上限：本轮记账后越线，轮末立刻停。"""
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    config.GOAL_MAX_TOKENS = 1
    calls = {"n": 0}

    def turn(_p):
        calls["n"] += 1
        return "做了点事", {"content_chars": 4, "tools": 0, "stop": "ok",
                            "tokens": 5, "usage_source": "provider"}

    res = _run("token 上限=1（本轮报 5 tokens）", turn)
    check("状态是 PAUSED", str(res.get("state")) == ge.GOAL_PAUSED, res.get("state"))
    check("stop_gate 是 max_tokens", res.get("stop_gate") == "max_tokens", res)
    check("停因点名 Token", "Token" in str(res.get("reason") or ""),
          res.get("reason"))
    check("只跑了 1 轮", calls["n"] == 1, calls["n"])
    check("token 已记账", int(res.get("tokens") or 0) == 5, res)
    check("停止记录可检索（max_tokens）", bool(_last_stop("max_tokens", "selfdrive")),
          _stops()[-1:])


def case_wall_clock():
    """挂钟时间上限：一轮跑过 1 秒即停（轮末复查，不等下一轮）。"""
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    config.GOAL_MAX_SECONDS = 1
    calls = {"n": 0}

    def turn(_p):
        calls["n"] += 1
        time.sleep(1.05)
        return "慢活干完了", {"content_chars": 5, "tools": 0, "stop": "ok"}

    res = _run("挂钟上限=1s（本轮 sleep 1.05s）", turn)
    check("状态是 PAUSED", str(res.get("state")) == ge.GOAL_PAUSED, res.get("state"))
    check("stop_gate 是 max_seconds", res.get("stop_gate") == "max_seconds", res)
    check("停因点名运行时间", "运行时间" in str(res.get("reason") or ""),
          res.get("reason"))
    check("只跑了 1 轮", calls["n"] == 1, calls["n"])
    check("停止记录可检索（max_seconds）",
          bool(_last_stop("max_seconds", "selfdrive")), _stops()[-1:])


def case_consec_fails():
    """连续失败上限：第 1 次异常就触顶（=1），不重试、不偷跑。"""
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    config.GOAL_MAX_CONSEC_FAILS = 1
    calls = {"n": 0}

    def turn(_p):
        calls["n"] += 1
        raise RuntimeError("模型连不上")

    res = _run("连续失败上限=1（turn 必抛）", turn)
    check("状态是 PAUSED", str(res.get("state")) == ge.GOAL_PAUSED, res.get("state"))
    check("stop_gate 是 consec_fails", res.get("stop_gate") == "consec_fails", res)
    check("停因点名连续失败", "连续失败" in str(res.get("reason") or ""),
          res.get("reason"))
    check("只调了 1 次（触顶后没有偷偷再试）", calls["n"] == 1, calls["n"])
    check("停止记录可检索（consec_fails）",
          bool(_last_stop("consec_fails", "selfdrive")), _stops()[-1:])


def case_consec_retry_then_stop():
    """连续失败上限=2：第 1 次失败允许重试 1 次，第 2 次触顶即停（正好 2 次）。"""
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    config.GOAL_MAX_CONSEC_FAILS = 2
    calls = {"n": 0}

    def turn(_p):
        calls["n"] += 1
        raise RuntimeError("总是失败")

    res = _run("连续失败上限=2（turn 必抛）", turn)
    check("stop_gate 是 consec_fails", res.get("stop_gate") == "consec_fails", res)
    check("恰好 2 次调用（1 次重试额度用完就停）", calls["n"] == 2, calls["n"])


def case_turn_tool_cap():
    """单轮工具硬闸（agent/loop.py）：超限在执行**之前**返回说明，一个都不跑。"""
    from xlly_harness import config
    from xlly_harness.agent import loop as L

    _reset_limits()
    config.MAX_TOOL_CALLS_PER_TURN = 1
    events = []
    msg = {"tool_calls": [{"id": "a"}, {"id": "b"}]}
    why = L._tool_budget_stop(msg, lambda k, p: events.append((k, p)), [], 0)
    check("超限返回非空说明", bool(why), why)
    check("说明点名上限与已执行次数",
          "上限" in why and "1" in why, why)
    check("发出 end/max-tool-calls 事件",
          any(k == "end" and (p or {}).get("status") == "max-tool-calls"
              for k, p in events), events)
    config.MAX_TOOL_CALLS_PER_TURN = 5
    check("正常额度下不误停", L._tool_budget_stop(msg, None, [], 0) == "", "误停")
    # 真实调用序：run_agent 先 ``history.append(msg)`` 再进工具段，所以本轮
    # 已执行的那批工具消息就在 history 里，``_used = 计数 - 本批计划数``。
    hist = [{"role": "user", "content": "干"},
            {"role": "assistant", "tool_calls": [{"id": "x"}]}]
    msg2 = {"tool_calls": [{"id": "y"}]}
    hist.append(msg2)
    config.MAX_TOOL_CALLS_PER_TURN = 1
    check("已执行 1 + 本批 1 = 2 > 上限 1，照样拦",
          bool(L._tool_budget_stop(msg2, None, hist, 0)), "漏拦")


def case_turn_tool_stop():
    """宿主单轮工具硬闸回传 stop=max-tool-calls：引擎必须落 PAUSED 且记清停因。"""
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    calls = {"n": 0}

    def turn(_p):
        calls["n"] += 1
        return "工具太多被宿主截断", {"content_chars": 9, "tools": 2,
                                     "stop": "max-tool-calls", "tokens": 0}

    res = _run("宿主单轮工具硬闸（stop=max-tool-calls）", turn)
    check("状态是 PAUSED", str(res.get("state")) == ge.GOAL_PAUSED, res.get("state"))
    check("stop_gate 是 turn_tool_calls",
          res.get("stop_gate") == "turn_tool_calls", res)
    check("停因点名单轮工具调用上限",
          "单轮工具调用上限" in str(res.get("reason") or ""), res.get("reason"))
    check("只跑了 1 轮", calls["n"] == 1, calls["n"])
    check("停止读数含本轮工具数", int(res.get("tool_calls") or 0) == 2, res)
    check("停止记录可检索（turn_tool_calls）",
          bool(_last_stop("turn_tool_calls", "selfdrive")), _stops()[-1:])


def case_dag_retry_budget():
    """DAG 全图重试总次数：额度=1，失败节点只允许 1 次重试，下游不再调度。"""
    from xlly_harness.core import task_graph as TG
    from xlly_harness.core.types import NodeSpec

    _reset_limits()
    calls = {"n": 0}

    def boom(nid, ctx):
        calls["n"] += 1
        raise RuntimeError("节点总是失败")

    nodes = [NodeSpec(id="a", prompt="a", deps=(), max_retries=5),
             NodeSpec(id="b", prompt="b", deps=("a",))]
    print()
    print("反例用例：DAG 重试总次数=1（a 失败重试，b 等 a）")
    print("-" * 62)
    res = asyncio.run(TG.TaskGraph(nodes).run(
        boom, max_concurrency=2, max_total_retries=1, session_id="t-dag"))
    check("执行器只被调 2 次（首次 + 1 次重试，之后不再发起）",
          calls["n"] == 2, calls["n"])
    check("失败节点 attempts=2", int(res.by_id()["a"].attempts) == 2,
          res.by_id()["a"].attempts)
    check("有失败节点", res.failed == 1, res.failed)
    check("下游被标 SKIPPED（不再给执行机会）", res.skipped >= 1, res.skipped)
    check("stopped_reason 非空", bool(res.stopped_reason), res.stopped_reason)
    check("stopped_reason 点名重试总次数上限",
          "重试总次数" in res.stopped_reason, res.stopped_reason)
    check("retry_budget_exhausted=True", res.retry_budget_exhausted is True, res)
    rec = _last_stop("dag_retry", "dag")
    check("停止记录可检索（dag/dag_retry）", bool(rec), _stops()[-1:])
    if rec:
        rd = rec.get("readings") or {}
        check("记录带 limit/used/skipped",
              int(rd.get("limit") or 0) == 1 and int(rd.get("used") or 0) == 1
              and int(rd.get("skipped") or 0) >= 1, rd)


def case_dag_normal():
    """DAG 正常值：1 次失败后重试成功，不产生任何停止记录（不误伤）。"""
    from xlly_harness.core import task_graph as TG
    from xlly_harness.core.types import NodeSpec

    _reset_limits()
    _before = len(_stops())
    calls = {"n": 0}

    def flaky(nid, ctx):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("第一次抖一下")
        return "ok"

    nodes = [NodeSpec(id="a", prompt="a", max_retries=2)]
    print()
    print("正常值用例：DAG 一次失败后重试成功")
    print("-" * 62)
    res = asyncio.run(TG.TaskGraph(nodes).run(flaky, max_total_retries=20))
    check("节点最终成功", res.succeeded == 1 and res.failed == 0, res)
    check("没有停止原因", not res.stopped_reason, res.stopped_reason)
    check("没有新增停止记录", len(_stops()) == _before, len(_stops()) - _before)


def case_normal_selfdrive():
    """自续正常值：默认阈值下连跑两轮不动用任何成本闸，只在轮数上限停。"""
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    calls = {"n": 0}

    def turn(_p):
        calls["n"] += 1
        return "推进了一步", {"content_chars": 5, "tools": 1, "stop": "ok",
                              "tokens": 100, "usage_source": "provider"}

    res = _run("默认阈值（max_rounds=2，每轮 1 工具 100 tokens）", turn,
               max_rounds=2)
    check("跑满 2 轮", calls["n"] == 2, calls["n"])
    check("只在轮数上限停（stop_gate=max_rounds）",
          res.get("stop_gate") == "max_rounds", res)
    check("工具累计 2 次（远低于 500，没误触）",
          int(res.get("tool_calls") or 0) == 2, res)
    check("状态合法（PAUSED 可续跑）", str(res.get("state")) == ge.GOAL_PAUSED,
          res.get("state"))


def case_pricing_status():
    """单价覆盖判定：exact / approx / free / unknown 四档口径必须可区分。"""
    from xlly_harness import cost
    print()
    print("可观测性用例：模型单价覆盖判定")
    print("-" * 62)
    _ex = cost.pricing_status("gpt-4o-mini")
    check("精确命中 gpt-4o-mini → exact 且计费",
          _ex["tier"] == "exact" and _ex["priced"], _ex)
    _ap = cost.pricing_status("deepseek-something-new")
    check("同厂近似 deepseek-* → approx 且计费",
          _ap["tier"] == "approx" and _ap["priced"], _ap)
    _fr = cost.pricing_status("ollama")
    check("本地模型 ollama → free 且不累计金额",
          _fr["tier"] == "free" and not _fr["priced"], _fr)
    _un = cost.pricing_status("qwen-max")
    check("表外模型 qwen-max → unknown 且不累计金额",
          _un["tier"] == "unknown" and not _un["priced"], _un)
    check("表外模型单价确实全 0（美元闸拦不住）",
          not (_un["hit"] or _un["miss"] or _un["out"]), _un)


def case_budget_notice():
    """开跑提示：模型有无单价 + 美元闸是否真生效，且不改变默认值。"""
    from xlly_harness import cost
    print()
    print("可观测性用例：开跑前的成本提示")
    print("-" * 62)
    _n1 = cost.autonomy_budget_notice(model="gpt-4o-mini",
                                      cfg={"budget": {"daily_usd": 5}})
    check("已设预算 + 有单价 → usd_gate_active=True",
          _n1.get("usd_gate_active") is True, _n1)
    check("提示里带模型名与上限读数",
          "gpt-4o-mini" in _n1.get("text", "")
          and _n1.get("daily_limit") == 5.0, _n1)
    _n2 = cost.autonomy_budget_notice(model="qwen-max",
                                      cfg={"budget": {"daily_usd": 0}})
    check("daily_usd=0 不改默认语义：limit=0 且未设预算",
          _n2.get("daily_limit") == 0.0, _n2)
    check("表外模型 + 未设预算 → usd_gate_active=False",
          _n2.get("usd_gate_active") is False, _n2)
    check("表外模型的提示与已计费模型不同（不会误报有闸）",
          _n2.get("text") and _n2["text"] != _n1.get("text"), _n2)


def case_selfdrive_notice():
    """自续开跑：事件流与返回体都要带这条提示（用户可见 + 可对账）。"""
    from xlly_harness import config
    _reset_limits()
    config.MODEL = "qwen-max"          # 表外模型：美元闸确实拦不住
    events = []

    def turn(_p):
        return "推进了一步", {"tools": 0, "tokens": 10,
                              "usage_source": "provider"}

    res = _run("开跑提示（表外模型 + 默认预算）", turn, max_rounds=1,
               on_event=lambda k, p: events.append((k, p)))
    notes = [str(p.get("text") or "") for k, p in events if k == "note"]
    check("事件流里有开跑提示", any("qwen-max" in n for n in notes), notes[:3])
    check("返回体带 budget_notice",
          "qwen-max" in str(res.get("budget_notice") or ""), res)
    check("返回体带 usd_gate_active（表外模型=False）",
          res.get("usd_gate_active") is False, res)
    config.MODEL = "gpt-4o-mini"


def case_idle_rounds_stop():
    """[2026-11-09 新增·H10] 连续 N 轮零工具即停：N=3 时**恰好第 3 轮**停。

    反向证明：不是第 2 轮偷跑，也不是第 4 轮才停；gate 与读数都要对得上。
    """
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    config.GOAL_SELFDRIVE_IDLE_ROUNDS = 3
    calls = {"n": 0}
    events = []

    def turn(_p):
        calls["n"] += 1
        return "我想想下一步该干嘛", {"tools": 0, "stop": "ok", "tokens": 10}

    res = _run("空转闸 N=3（每轮零工具）", turn, max_rounds=10,
               on_event=lambda k, p: events.append((k, p)))
    check("恰好在第 3 轮停（不是 2 也不是 4）", calls["n"] == 3, calls["n"])
    check("状态是 PAUSED 可续跑", str(res.get("state")) == ge.GOAL_PAUSED,
          res.get("state"))
    check("stop_gate 是 no_tool_rounds",
          res.get("stop_gate") == "no_tool_rounds", res.get("stop_gate"))
    check("停因点名连续零工具与上限",
          "连续 3 轮" in str(res.get("reason") or "")
          and "上限 3" in str(res.get("reason") or ""), res.get("reason"))
    _ev = [p for k, p in events if k == "stop"]
    check("stop 事件带 gate=no_tool_rounds",
          bool(_ev) and _ev[-1].get("gate") == "no_tool_rounds",
          _ev[-1] if _ev else "")
    rec = _last_stop("no_tool_rounds", "selfdrive")
    check("停止记录可检索（no_tool_rounds）", bool(rec), _stops()[-1:])
    if rec:
        rd = rec.get("readings") or {}
        check("记录读数正确（zero_tool_streak=3 / idle_rounds_limit=3）",
              int(rd.get("zero_tool_streak") or 0) == 3
              and int(rd.get("idle_rounds_limit") or 0) == 3, rd)


def case_idle_rounds_reset_by_tool():
    """[2026-11-09 新增·H10] 有工具调用的轮次会清零连续计数，不误伤正常推进。

    剧本：0,1,0,0 —— N=2。第 1 轮零工具只累计到 1；第 2 轮有工具必须清零，
    真正的连续零工具是第 3、4 轮，所以应恰好在第 4 轮停。
    """
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge
    _reset_limits()
    config.GOAL_SELFDRIVE_IDLE_ROUNDS = 2
    seq = [0, 1, 0, 0, 0]
    calls = {"n": 0}

    def turn(_p):
        _i = calls["n"]
        calls["n"] += 1
        return "推进了一步", {"tools": seq[_i], "stop": "ok", "tokens": 10}

    res = _run("空转闸 N=2（工具序列 0,1,0,0）", turn, max_rounds=10)
    check("有工具调用的第 2 轮把计数清零（未在第 2 轮提前停）",
          calls["n"] == 4, calls["n"])
    check("stop_gate 是 no_tool_rounds",
          res.get("stop_gate") == "no_tool_rounds", res.get("stop_gate"))
    check("工具累计只记真实调用（1 次）",
          int(res.get("tool_calls") or 0) == 1, res.get("tool_calls"))
    check("状态是 PAUSED", str(res.get("state")) == ge.GOAL_PAUSED, res.get("state"))


def case_idle_rounds_unknown_tools():
    """[2026-11-09 新增·H10] 宿主没上报 tools 字段 → 读数未知，不得判空转。"""
    _reset_limits()

    def turn(_p):
        return "推进了一步", {"stop": "ok", "tokens": 10}

    res = _run("空转闸：缺 tools 字段（未知不判）", turn, max_rounds=4)
    check("跑满轮数上限也没被空转闸误停",
          res.get("stop_gate") == "max_rounds", res.get("stop_gate"))


def main():
    case_tool_calls()
    case_tokens()
    case_wall_clock()
    case_consec_fails()
    case_consec_retry_then_stop()
    case_turn_tool_cap()
    case_turn_tool_stop()
    case_dag_retry_budget()
    case_dag_normal()
    case_normal_selfdrive()
    case_pricing_status()
    case_budget_notice()
    case_selfdrive_notice()
    case_idle_rounds_stop()
    case_idle_rounds_reset_by_tool()
    case_idle_rounds_unknown_tools()
    print()
    print("=" * 62)
    if FAILS:
        print("自主上限反例验证：%d 项未通过" % len(FAILS))
        for n in FAILS:
            print("  - %s" % n)
        return 1
    print("自主上限反例验证：全部通过（停得下、停因对、不偷跑、不误伤）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
