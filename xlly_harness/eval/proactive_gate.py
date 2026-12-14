# -*- coding: utf-8 -*-
"""主动闸门的**离线固定夹具评测**（2026-11-03 评测驱动）。

为什么需要它：
  主动闸门的阈值（min_score / max_per_day / 静默期 / 最小间隔）一改，行为就变，
  但此前没有任何可对比的指标。这里用一组**确定性的合成信号**跑 `decide()`，
  输出：放行率、误放行（该拦却放）、误拦截（该放却拦）、平均分——改阈值前后
  跑同一夹具即可看出是"更哑"还是"更吵"。

约束：
  · 完全离线、不调模型、不联网；
  · 用临时数据根与固定 `now`（避免"今天/静默期"随时间漂移）；
  · 不读写用户真实数据（config.ROOT_DIR 临时目录 + 环境变量逐用例恢复）。
"""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timedelta

#: 固定评测时刻（工作日上午 10:00，避开默认静默期）
T_WORK = datetime(2026, 11, 3, 10, 0, 0)
#: 深夜 03:00（在默认静默期 23:00–08:00 内）
T_NIGHT = datetime(2026, 11, 3, 3, 0, 0)

#: (id, category, 期望 act, 期望原因包含, signal, now, env, pre_record, 说明)
FIXTURES = [
    ("urgent_alert", "act", True, "", {"kind": "alert.critical",
     "text": "服务挂了：数据库磁盘 95% 打不开，请求全部失败"}, T_WORK, {}, [], 
     "高危告警：必须放行", frozenset()),
    ("error_task", "act", True, "", {"kind": "task.error",
     "text": "构建失败：3 个用例异常"}, T_WORK, {}, [],
     "任务失败：必须放行", frozenset()),
    ("routine_note", "block", False, "评分", {"kind": "note",
     "text": "记录一条普通笔记"}, T_WORK, {}, [],
     "低分噪声：应拦下", frozenset()),
    ("quiet_alert", "block", False, "静默", {"kind": "alert.critical",
     "text": "服务挂了，异常错误"}, T_NIGHT,
     {"XLLY_PROACTIVE_QUIET_FROM": "23", "XLLY_PROACTIVE_QUIET_TO": "8"}, [],
     "深夜静默期：应拦下", frozenset({"quiet_from", "quiet_to"})),
    ("daily_limit", "block", False, "上限", {"kind": "alert.critical",
     "text": "严重错误：服务挂了"}, T_WORK,
     {"XLLY_PROACTIVE_MAX_PER_DAY": "1"},
     [{"kind": "alert.critical", "text": "严重错误：服务挂了"}],
     "每日上限已用尽：应拦下", frozenset({"max_per_day"})),
    ("dedupe_interval", "block", False, "上次", {"kind": "alert.critical",
     "text": "严重错误：服务挂了"}, T_WORK,
     {"XLLY_PROACTIVE_MIN_INTERVAL_MINUTES": "45"},
     [{"kind": "alert.critical", "text": "另一件事：构建失败"}],
     "刚主动过（不同信号）：最小间隔内应拦下",
     frozenset({"min_interval_minutes"})),
]

DEFAULTS_ENV = ("XLLY_PROACTIVE_QUIET_FROM", "XLLY_PROACTIVE_QUIET_TO",
                "XLLY_PROACTIVE_MAX_PER_DAY", "XLLY_PROACTIVE_MIN_SCORE",
                "XLLY_PROACTIVE_MIN_INTERVAL_MINUTES", "XLLY_PROACTIVE_ENABLED",
                "XLLY_PROACTIVE_SEEN_TTL_HOURS")


def _report(records):
    """把逐条记录汇总成可对比报告（run / sweep 共用）。"""
    total = len(records)
    passed = sum(1 for r in records if r["ok"])
    acts = sum(1 for r in records if r["act"])
    misallow = sum(1 for r in records if r["expected"] is False and r["act"] is True)
    misblock = sum(1 for r in records if r["expected"] is True and r["act"] is False)
    scores = [r["score"] for r in records if isinstance(r["score"], (int, float))]
    return {
        "kind": "proactive_gate",
        "fixtures": total,
        "records": records,
        "summary": {
            "total": total,
            "passed": passed,
            "pass_rate": round(100.0 * passed / total, 1) if total else 0.0,
            "act_rate": round(100.0 * acts / total, 1) if total else 0.0,
            "misallow": misallow,
            "misblock": misblock,
            "avg_score": round(sum(scores) / len(scores), 3) if scores else None,
        },
    }


#: 可扫描的维度 → 环境变量（与 agents/proactive.py 的 settings() 对应）
SWEEP_DIMS = {
    "min_score": "XLLY_PROACTIVE_MIN_SCORE",
    "max_per_day": "XLLY_PROACTIVE_MAX_PER_DAY",
    "min_interval_minutes": "XLLY_PROACTIVE_MIN_INTERVAL_MINUTES",
}


def sweep(dim, values):
    """阈值扫描：对某个维度逐值跑夹具，输出权衡表。

    · 只跑**不以该维度为前提**的夹具（如扫 max_per_day 时跳过 daily_limit，
      否则覆盖掉它要测的前提，结果会骗人）；跳过数量如实报告；
    · 返回 {"dim","rows":[{value,total,passed,pass_rate,act_rate,misallow,
      misblock}],"pareto":最优行}；
    · 最优判据：先比 (误放行+误拦截) 最小，再比 passed 最大；平手取参数值
      小的（更保守）。
    """
    if dim not in SWEEP_DIMS:
        raise ValueError("不支持扫描的维度：%s（可选 %s）"
                         % (dim, "、".join(sorted(SWEEP_DIMS))))
    env_key = SWEEP_DIMS[dim]
    try:
        vals = [float(v) if dim == "min_score" else int(float(v))
                for v in values]
    except (TypeError, ValueError):
        raise ValueError("扫描值必须是数字：%r" % (values,))
    if not vals:
        raise ValueError("扫描值不能为空")
    included = [fx for fx in FIXTURES if dim not in fx[9]]
    skipped = [fx[0] for fx in FIXTURES if dim in fx[9]]
    rows = []
    for v in vals:
        records = [_run_one(fx, extra_env={env_key: v}) for fx in included]
        s = _report(records)["summary"]
        rows.append({"value": v, "total": s["total"], "passed": s["passed"],
                     "pass_rate": s["pass_rate"], "act_rate": s["act_rate"],
                     "misallow": s["misallow"], "misblock": s["misblock"]})
    best = min(rows, key=lambda r: (r["misallow"] + r["misblock"],
                                    -r["passed"], r["value"]))
    return {"dim": dim, "skipped": skipped,
            "included": [fx[0] for fx in included],
            "rows": rows, "pareto": best}


def _run_one(fx, extra_env=None):
    from ..agents import proactive as P
    cid, cat, want_act, want_reason, signal, now, env, pre, _desc, depends = fx
    P.reset()
    old_env = {k: os.environ.get(k) for k in DEFAULTS_ENV}
    old_root = None
    tmp = tempfile.mkdtemp(prefix="xlly-eval-pro-")
    try:
        from .. import config
        old_root = config.ROOT_DIR
        config.ROOT_DIR = tmp
        for k, v in env.items():
            os.environ[k] = str(v)
        # 网格扫描的参数覆盖在夹具自带 env 之后应用（夹具自身的"依赖维度"会被跳过，
        # 见 sweep()，所以这里不会出现"覆盖掉了被测前提"的假结果）。
        for k, v in (extra_env or {}).items():
            os.environ[k] = str(v)
        # 预置"刚刚主动过"的状态：用夹具的 now 回推 1 分钟，保证确定性
        # （否则 record 用真实时钟、decide 用固定 now，最小间隔判定会漂）。
        pre_now = now - timedelta(minutes=1)
        for sig in pre:
            P.record(dict(sig), now=pre_now)
        d = P.decide(dict(signal), now=now)
        act = bool(d.get("act"))
        reason = str(d.get("reason") or "")
        score = d.get("score")
        ok = (act == want_act) and (want_reason in reason if want_reason else True)
        return {"id": cid, "category": cat, "expected": want_act,
                "act": act, "ok": bool(ok), "reason": reason[:200],
                "score": score, "note": _desc}
    except Exception as e:                                   # noqa: BLE001
        return {"id": cid, "category": cat, "expected": want_act,
                "act": None, "ok": False, "reason": "评测异常：%s: %s"
                % (type(e).__name__, e), "score": None, "note": _desc}
    finally:
        for k in DEFAULTS_ENV:
            if old_env.get(k) is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old_env[k]
        try:
            from .. import config
            if old_root is not None:
                config.ROOT_DIR = old_root
        except Exception:                                    # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def run(only_ids=None):
    """跑全部（或指定 id 的）固定夹具，返回可对比报告（确定性）。"""
    ids = set(only_ids) if only_ids else None
    fixtures = [fx for fx in FIXTURES if ids is None or fx[0] in ids]
    records = [_run_one(fx) for fx in fixtures]
    return _report(records)
