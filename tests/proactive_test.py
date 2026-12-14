# -*- coding: utf-8 -*-
"""主动行动闸门（2026-11-03）的离线回归。

口径
----
· `score()` 确定性评分（紧急词/求助/告警类型加分，近 1 小时同类信号减分）；
· `decide()` 礼仪闸：静默期 → 每日上限 → 最小间隔 → 去重窗口 → 评分门槛；
· `record()` 计数/刷新时间/写去重签名，状态落盘可跨重启；
· 配置：config.PROACTIVE_* 或 XLLY_PROACTIVE_<KEY>；时间可注入（测试不靠真实时钟）。

纯离线：临时数据根 + 固定时间，不调模型。
"""
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.agents import proactive as P  # noqa: E402

FAILS = []
_ENV_KEYS = ("XLLY_PROACTIVE_ENABLED", "XLLY_PROACTIVE_MIN_SCORE",
             "XLLY_PROACTIVE_MAX_PER_DAY", "XLLY_PROACTIVE_MIN_INTERVAL_MINUTES",
             "XLLY_PROACTIVE_QUIET_FROM", "XLLY_PROACTIVE_QUIET_TO",
             "XLLY_PROACTIVE_SEEN_TTL_HOURS")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __init__(self, **kw):
        self.kw = kw

    def __enter__(self):
        self.old_root = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-pro-")
        config.ROOT_DIR = self.dir
        self.old_env = {k: os.environ.get(k) for k in _ENV_KEYS}
        for k in _ENV_KEYS:
            os.environ.pop(k, None)
        for k, v in self.kw.items():
            os.environ["XLLY_PROACTIVE_" + k.upper()] = str(v)
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old_root
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _dt(hour=10, minute=0, day=3):
    return datetime(2026, 11, day, hour, minute)


# ── 1. 评分 ─────────────────────────────────────────────
def t1_score():
    print("[1] 评分：紧急词/求助/告警加分，重复信号减分")
    with _Env():
        plain = P.score({"kind": "note", "text": "今天天气不错"})
        urgent = P.score({"kind": "alert", "text": "服务报错 崩溃 失败"})
        check("普通信号分低", plain["score"] < 0.35, plain["score"])
        check("紧急信号分高", urgent["score"] >= 0.6, urgent["score"])
        P.record({"kind": "alert", "text": "服务报错 崩溃 失败"}, now=_dt())
        again = P.score({"kind": "alert", "text": "服务报错 崩溃 失败"}, now=_dt())
        check("近 1 小时同类信号减分", again["score"] < urgent["score"],
              (again["score"], urgent["score"]))


# ── 2. 静默期 ───────────────────────────────────────────
def t2_quiet():
    print("[2] 静默期（默认 23:00–08:00）")
    with _Env():
        sig = {"kind": "alert", "text": "报错 紧急"}
        check("23:30 不动", P.decide(sig, now=_dt(23, 30))["act"] is False)
        check("07:59 不动", P.decide(sig, now=_dt(7, 59))["act"] is False)
        check("09:00 可动", P.decide(sig, now=_dt(9, 0))["act"] is True,
              P.decide(sig, now=_dt(9, 0)))


# ── 3. 每日上限 / 最小间隔 / 去重 ────────────────────────
def t3_limits():
    print("[3] 每日上限、最小间隔、去重窗口")
    with _Env(max_per_day=2, min_interval_minutes=45):
        base = _dt(10, 0)
        s1 = {"kind": "alert", "text": "报错 失败 一"}
        s2 = {"kind": "alert", "text": "报错 失败 二"}
        s3 = {"kind": "alert", "text": "报错 失败 三"}
        check("第一次可动", P.decide(s1, now=base)["act"] is True)
        P.record(s1, now=base)
        r2 = P.decide(s2, now=base + timedelta(minutes=10))
        check("间隔不足 -> 不动", r2["act"] is False and "不足" in r2["reason"], r2)
        r3 = P.decide(s2, now=base + timedelta(minutes=50))
        check("过间隔后可动", r3["act"] is True, r3)
        P.record(s2, now=base + timedelta(minutes=50))
        r4 = P.decide(s3, now=base + timedelta(minutes=120))
        check("每日上限 -> 不动", r4["act"] is False and "上限" in r4["reason"], r4)

    with _Env(max_per_day=10, min_interval_minutes=1):
        sig = {"kind": "note", "text": "报错 失败 重复"}
        t = _dt(10, 0)
        P.record(sig, now=t)
        r = P.decide(sig, now=t + timedelta(minutes=5))
        check("去重窗口内不动", r["act"] is False and "去重" in r["reason"], r)


# ── 4. 落盘与状态 ───────────────────────────────────────
def t4_state():
    print("[4] 状态落盘：计数/时间/去重签名可跨重启读回")
    with _Env(max_per_day=3):
        t = _dt(11, 0)
        P.record({"kind": "alert", "text": "报错 A"}, now=t)
        P.record({"kind": "alert", "text": "报错 B"}, now=t + timedelta(minutes=60))
        st = P.status(now=t + timedelta(minutes=61))
        check("今日已用 2", st["used_today"] == 2, st)
        check("剩余 1", st["remaining"] == 1, st)
        check("去重表 2 条", st["seen"] == 2, st["seen"])
        raw = P._load()
        check("落盘有 count", raw["count"] == 2, raw["count"])


# ── 5. 工具入口 ─────────────────────────────────────────
def t5_tool():
    print("[5] 工具 proactive 可直接调")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as R
    load_builtin()
    check("已注册", "proactive" in R.TOOL_MAP)
    with _Env():
        out = R.TOOL_MAP["proactive"]("check", kind="alert", text="服务报错 崩溃")
        check("check 给评分与结论", "评分" in out and ("可行动" in out or "先别动" in out),
              out[:160])
        rec = R.TOOL_MAP["proactive"]("record", kind="alert", text="服务报错 崩溃")
        check("record 计数", rec.startswith("[ok]") and "今日第 1 次" in rec, rec)
        st = R.TOOL_MAP["proactive"]("status")
        check("status 可读", st.startswith("[ok]") and "今日已用" in st, st)


def main():
    print("[*] 主动行动闸门（离线）")
    t1_score()
    t2_quiet()
    t3_limits()
    t4_state()
    t5_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("主动闸门测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
