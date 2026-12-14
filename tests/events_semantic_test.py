# -*- coding: utf-8 -*-
"""事件二级过滤（语义慢路径，Default OFF）的离线回归。

口径
----
· 默认关：`enabled() == False` 时 `decide()` 直接放行（degraded=disabled）；
· 显式开：`XLLY_EVENT_SEMANTIC=1`（或 config.EVENT_SEMANTIC_ENABLED）；
· 只有模型明确 NO 才拦；YES / 无法解析 / 异常 / 超预算 → 放行并记 degraded；
· 缓存：同一（规则, 事件）TTL 内复用结论，不重复调模型；
· 预算：全局每分钟 + 单规则每分钟两道闸，超了直接放行；
· 引擎接线：规则带 `semantic: true` 且总开关打开时才走二级。

全程离线（模型调用全部用桩），不写真实数据根。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.events import semantic as S  # noqa: E402
from xlly_harness.events import triggers as T  # noqa: E402
from xlly_harness.events.bus import Event  # noqa: E402

FAILS = []
_ENV = ("XLLY_EVENT_SEMANTIC", "XLLY_EVENT_SEMANTIC_ENABLED",
        "XLLY_EVENT_SEMANTIC_PER_MIN", "XLLY_EVENT_SEMANTIC_PER_RULE",
        "XLLY_EVENT_SEMANTIC_TTL")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __init__(self, **kw):
        self.kw = kw

    def __enter__(self):
        self.old = {k: os.environ.get(k) for k in _ENV}
        for k in _ENV:
            os.environ.pop(k, None)
        for k, v in self.kw.items():
            os.environ[k] = str(v)
        S.reset()
        return self

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        S.reset()
        return False


def _rule(**kw):
    r = {"id": "r1", "on": "win.focus", "action": "notify"}
    r.update(kw)
    return r


def _ev(kind="win.focus", data=None):
    return Event(kind, data or {"app": "code"})


# ── 1. 默认关 ────────────────────────────────────────────
def t1_default_off():
    print("[1] 默认关：不调模型、直接放行")
    with _Env():
        calls = []
        d = S.decide(_rule(), _ev(), ask=lambda r, e: calls.append(1) or "NO")
        check("enabled() 默认 False", S.enabled() is False)
        check("allow=True 且 degraded=disabled",
              d["allow"] is True and d["degraded"] == "disabled", d)
        check("没有调模型", calls == [])


# ── 2. 显式开启 + YES/NO 解析 ──────────────────────────────
def t2_yes_no():
    print("[2] 显式开启：NO 拦截、YES 放行")
    with _Env(XLLY_EVENT_SEMANTIC=1):
        check("enabled() True", S.enabled() is True)
        d1 = S.decide(_rule(), _ev(), ask=lambda r, e: "NO 纯噪声")
        check("NO -> allow=False", d1["allow"] is False and "噪声" in d1["why"], d1)
        S.reset()
        d2 = S.decide(_rule(), _ev(), ask=lambda r, e: "YES 有人需要")
        check("YES -> allow=True", d2["allow"] is True)
        S.reset()
        d3 = S.decide(_rule(), _ev(), ask=lambda r, e: "随便说说")
        check("无法解析 -> 放行（退化一级）",
              d3["allow"] is True and "无法解析" in d3["why"], d3)


# ── 3. 缓存 ──────────────────────────────────────────────
def t3_cache():
    print("[3] 同规则同事件：TTL 内复用结论")
    with _Env(XLLY_EVENT_SEMANTIC=1):
        calls = []
        def ask(r, e):
            calls.append(1)
            return "NO 重复"
        S.decide(_rule(), _ev(), ask=ask)
        d = S.decide(_rule(), _ev(), ask=ask)
        check("第二次命中缓存", d["cached"] is True and len(calls) == 1, (d, calls))


# ── 4. 预算 ──────────────────────────────────────────────
def t4_budget():
    print("[4] 预算：全局每分钟上限 + 超预算放行")
    with _Env(XLLY_EVENT_SEMANTIC=1, XLLY_EVENT_SEMANTIC_PER_MIN=1,
              XLLY_EVENT_SEMANTIC_PER_RULE=5):
        calls = []
        def ask(r, e):
            calls.append(1)
            return "NO"
        S.decide(_rule(), _ev(data={"app": "a"}), ask=ask)
        d = S.decide(_rule(), _ev(data={"app": "b"}), ask=ask)
        check("第二次超预算 -> 放行 + degraded",
              d["allow"] is True and d["degraded"] == "budget", d)
        check("没有第二次模型调用", len(calls) == 1, calls)


# ── 5. 异常退化 ──────────────────────────────────────────
def t5_error_degrade():
    print("[5] 模型异常：退化到一级结果（放行），不炸事件流")
    with _Env(XLLY_EVENT_SEMANTIC=1):
        def boom(r, e):
            raise RuntimeError("model down")
        d = S.decide(_rule(), _ev(), ask=boom)
        check("异常 -> 放行 + degraded=error",
              d["allow"] is True and d["degraded"] == "error", d)


# ── 6. 引擎接线 ──────────────────────────────────────────
def t6_engine_wiring():
    print("[6] 引擎：semantic 规则被二级拦下")
    class _Store:
        def __init__(self, rules):
            self.rules = rules

        def cached_list(self, ttl=1.0):
            return list(self.rules)

        def list_all(self):
            return list(self.rules)

    with _Env(XLLY_EVENT_SEMANTIC=1):
        old_ask = S._ask_default
        S._ask_default = lambda r, e: "NO 噪声"   # 桩：不碰模型
        try:
            rules = [{"id": "s1", "on": "win.focus", "action": "notify",
                      "semantic": True}]
            eng = T.TriggerEngine(_Store(rules))
            fired = []
            eng._fire = lambda rule, event: fired.append(rule["id"])
            n = eng.handle(_ev())
            st = eng.stats()
            check("没有触发", n == 0 and fired == [], (n, fired))
            check("计数：semantic_skips=1",
                  st["semantic_skips"] == 1, st)
        finally:
            S._ask_default = old_ask


def main():
    print("[*] 事件二级过滤（离线）")
    t1_default_off()
    t2_yes_no()
    t3_cache()
    t4_budget()
    t5_error_degrade()
    t6_engine_wiring()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("事件二级过滤测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
