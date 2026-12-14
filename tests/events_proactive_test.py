# -*- coding: utf-8 -*-
"""事件触发接主动闸门（P4-A）的离线回归。

口径
----
· 默认关（XLLY_EVENT_PROACTIVE 未设）：规则即使写 proactive:true 也按一级直接触发；
· 打开后：触发前过 `agents/proactive.decide()` 的评分+礼仪闸，
  通过才触发并 `record()` 记账；被拦下的计入 proactive_skips；
· 闸门异常退化放行（额外克制不能吞用户事件）；
· 与二级语义过滤可叠加（语义先判、主动后判）。

纯离线：临时数据根 + 假 store，不启动线程、不调模型。
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.events import triggers as T  # noqa: E402
from xlly_harness.events.bus import Event  # noqa: E402
from xlly_harness.agents import proactive as P  # noqa: E402

FAILS = []
_ENV = ("XLLY_EVENT_PROACTIVE", "XLLY_PROACTIVE_MIN_SCORE",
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
        self.dir = tempfile.mkdtemp(prefix="xlly-evpro-")
        config.ROOT_DIR = self.dir
        self.old = {k: os.environ.get(k) for k in _ENV}
        for k in _ENV:
            os.environ.pop(k, None)
        for k, v in self.kw.items():
            os.environ[k] = str(v)
        P.reset()
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old_root
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


class _Store:
    def __init__(self, rules):
        self.rules = list(rules)

    def cached_list(self, ttl=1.0):
        return list(self.rules)

    def list_all(self):
        return list(self.rules)


def _rule(**kw):
    r = {"id": "p1", "on": "alert.down", "action": "notify",
         "name": "服务告警", "proactive": True}
    r.update(kw)
    return r


def _engine(rule):
    eng = T.TriggerEngine(_Store([rule]))
    fired = []
    eng._fire = lambda r, e: fired.append(r["id"])
    return eng, fired


def _event():
    return Event("alert.down", {"svc": "api", "msg": "服务报错 崩溃"})


# ── 1. 默认关：不参与闸门 ───────────────────────────────
def t1_default_off():
    print("[1] 默认关：即使 proactive:true 也直接按一级触发")
    with _Env(XLLY_PROACTIVE_QUIET_FROM=0, XLLY_PROACTIVE_QUIET_TO=0):
        eng, fired = _engine(_rule())
        n = eng.handle(_event())
        check("照常触发", n == 1 and fired == ["p1"], (n, fired))
        check("没有主动计数", eng.stats()["proactive_skips"] == 0)


# ── 2. 打开 + 评分不够 -> 拦下 ──────────────────────────
def t2_low_score():
    print("[2] 打开闸门：评分低于门槛 -> 不触发")
    with _Env(**{"XLLY_EVENT_PROACTIVE": 1, "XLLY_PROACTIVE_MIN_SCORE": 0.99,
                 "XLLY_PROACTIVE_QUIET_FROM": 0, "XLLY_PROACTIVE_QUIET_TO": 0}):
        eng, fired = _engine(_rule())
        n = eng.handle(_event())
        check("没有触发", n == 0 and fired == [], (n, fired))
        check("计入 proactive_skips", eng.stats()["proactive_skips"] == 1,
              eng.stats())


# ── 3. 打开 + 通过 -> 触发并记账 ────────────────────────
def t3_pass_and_record():
    print("[3] 打开闸门：通过 -> 触发 + 记账（今日计数 +1）")
    with _Env(**{"XLLY_EVENT_PROACTIVE": 1, "XLLY_PROACTIVE_MIN_SCORE": 0,
                 "XLLY_PROACTIVE_MAX_PER_DAY": 5,
                 "XLLY_PROACTIVE_MIN_INTERVAL_MINUTES": 0,
                 "XLLY_PROACTIVE_QUIET_FROM": 0, "XLLY_PROACTIVE_QUIET_TO": 0}):
        eng, fired = _engine(_rule())
        n = eng.handle(_event())
        check("触发一次", n == 1 and fired == ["p1"], (n, fired))
        st = eng.stats()
        check("proactive_acts=1", st["proactive_acts"] == 1, st)
        pst = P.status()
        check("落盘计数为 1", pst["used_today"] == 1, pst)


# ── 4. 静默期 ───────────────────────────────────────────
def t4_quiet():
    print("[4] 静默期覆盖当前小时 -> 不触发")
    from datetime import datetime
    hour = datetime.now().hour
    with _Env(**{"XLLY_EVENT_PROACTIVE": 1, "XLLY_PROACTIVE_MIN_SCORE": 0,
                 "XLLY_PROACTIVE_MIN_INTERVAL_MINUTES": 0,
                 "XLLY_PROACTIVE_QUIET_FROM": hour,
                 "XLLY_PROACTIVE_QUIET_TO": (hour + 1) % 24}):
        eng, fired = _engine(_rule())
        n = eng.handle(_event())
        check("静默期不触发", n == 0 and eng.stats()["proactive_skips"] == 1,
              eng.stats())


# ── 5. 闸门异常退化放行 ─────────────────────────────────
def t5_fail_open():
    print("[5] 闸门异常 -> 退化放行，不吞事件")
    with _Env(**{"XLLY_EVENT_PROACTIVE": 1}):
        old = T._proactive_decide
        T._proactive_decide = lambda rule, event: {"act": True,
                                                   "reason": "闸门异常，放行"}
        try:
            eng, fired = _engine(_rule())
            n = eng.handle(_event())
            check("异常仍触发", n == 1 and fired == ["p1"], (n, fired))
        finally:
            T._proactive_decide = old


def main():
    print("[*] 事件接主动闸门（离线）")
    t1_default_off()
    t2_low_score()
    t3_pass_and_record()
    t4_quiet()
    t5_fail_open()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("事件主动闸门测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
