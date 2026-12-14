# -*- coding: utf-8 -*-
"""事件触发一级过滤（Super-agent 对齐 P1a）的离线回归。

背景
----
旧实现：每个事件都 `store.list_all()`（一次磁盘读）后遍历**全部规则**做
`match()`。事件一多就是「N 事件 × M 规则」全扫，且规则增删只能靠读盘生效。

本套件钉住新口径：
  1. `build_index/candidates` 只按 `on` 取候选，且**不筛错**（候选是超集）；
  2. 候选顺序 = 规则原始顺序；触发顺序 = priority 降序（稳定）；
  3. `cooldown`（秒）去抖：窗口内同一规则只触发一次；默认 0 不去抖；
  4. 规则列表走 `store.cached_list()`：文件没变不重复读盘，增删改立刻失效；
  5. 行为与旧版一致：默认配置下同一条事件触发同一批规则。

纯离线：不调模型、不写真实数据根（临时目录 + config.ROOT_DIR 替换）。
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.events import store as ES  # noqa: E402
from xlly_harness.events import triggers as T  # noqa: E402
from xlly_harness.events.bus import Event  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _TempRoot:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-events-")
        config.ROOT_DIR = self.dir
        ES._invalidate()
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        ES._invalidate()
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


class _Store:
    """引擎用的最小 store 桩（不发盘）。"""

    def __init__(self, rules):
        self.rules = list(rules)

    def cached_list(self, ttl=1.0):
        return list(self.rules)

    def list_all(self):
        return list(self.rules)


def _rules():
    return [
        {"id": "w1", "on": "win.focus", "action": "notify"},
        {"id": "w2", "on": "win.*", "action": "notify", "when": {"app": "code"}},
        {"id": "a1", "on": "*", "action": "notify"},
        {"id": "d1", "on": "disk.low", "action": "notify", "priority": 5},
        {"id": "d2", "on": "disk.low", "action": "notify", "priority": 1},
    ]


# ── 1. 索引与候选 ────────────────────────────────────────
def t1_index_candidates():
    print("[1] 索引：exact / prefix / wildcard，顺序保持")
    idx = T.build_index(_rules())
    check("exact 命中 win.focus",
          [p for p in T.candidates(idx, "win.focus")] == [0, 1, 2],
          T.candidates(idx, "win.focus"))
    check("win.file 只出前缀 + 通配",
          T.candidates(idx, "win.file") == [1, 2], T.candidates(idx, "win.file"))
    check("disk.low 出精确 + 通配",
          T.candidates(idx, "disk.low") == [2, 3, 4], T.candidates(idx, "disk.low"))
    check("无关事件只出通配",
          T.candidates(idx, "net.up") == [2], T.candidates(idx, "net.up"))


# ── 2. 候选是超集（不筛错）────────────────────────────────
def t2_superset():
    print("[2] 候选必须是 match 的超集")
    rules = _rules()
    idx = T.build_index(rules)
    ok = True
    for kind, data in [("win.focus", {"app": "code"}), ("win.file", {"app": "x"}),
                       ("disk.low", {"free": 1}), ("net.up", {}), ("x.y", {})]:
        ev = Event(kind, data)
        cand = set(T.candidates(idx, kind))
        for pos, rule in enumerate(rules):
            if T.match(rule, ev) and pos not in cand:
                ok = False
                print("    漏了：", kind, rule["id"])
    check("没有漏掉的规则", ok)


# ── 3. 优先级与去抖参数 ───────────────────────────────────
def t3_order_cooldown():
    print("[3] priority 排序与 cooldown 解析")
    rules = _rules()
    order = [r["id"] for r in T.fire_order([rules[3], rules[4], rules[0]])]
    check("priority 降序、同优先级保持原序",
          order == ["d1", "d2", "w1"], order)
    check("cooldown 缺省 0", T.cooldown_of({"id": "x"}) == 0.0)
    check("cooldown_seconds 兼容", T.cooldown_of({"cooldown_seconds": 5}) == 5.0)
    check("非法值按 0", T.cooldown_of({"cooldown": "abc"}) == 0.0)


# ── 4. 引擎：命中、禁用、冷却 ─────────────────────────────
def t4_engine_handle():
    print("[4] 引擎：候选 + 冷却 + 禁用")
    rules = [
        {"id": "a", "on": "win.focus", "action": "notify"},
        {"id": "b", "on": "win.*", "action": "notify", "cooldown": 60},
        {"id": "c", "on": "win.focus", "action": "notify", "enabled": False},
    ]
    eng = T.TriggerEngine(_Store(rules))
    fired = []
    eng._fire = lambda rule, event: fired.append(rule["id"])
    ev = Event("win.focus", {"app": "code"})
    n1 = eng.handle(ev)
    check("首轮触发 a/b，跳过禁用 c", n1 == 2 and fired == ["a", "b"], (n1, fired))
    n2 = eng.handle(ev)
    check("b 在 60s 冷却内不再触发，a 仍触发",
          n2 == 1 and fired == ["a", "b", "a"], (n2, fired))
    eng._last["b"] = 0.0
    n3 = eng.handle(ev)
    check("冷却到期后 b 重新触发", n3 == 2, n3)


# ── 5. store.cached_list：不重复读盘、增删改立刻失效 ───────
def t5_store_cache():
    print("[5] store.cached_list：TTL 缓存 + 本进程失效")
    with _TempRoot():
        ES.add("win.focus", "notify")
        first = ES.cached_list()
        check("写入后立即可见", len(first) == 1, len(first))
        second = ES.cached_list()
        check("同内容命中缓存（返回等值列表）", len(second) == 1, len(second))
        ES.add("disk.low", "notify")
        third = ES.cached_list()
        check("新增后立刻失效并重读", len(third) == 2, len(third))
        rid = third[0]["id"]
        ES.set_enabled(rid, False)
        fourth = ES.cached_list()
        check("set_enabled 后立刻可见",
              any(not r["enabled"] for r in fourth), fourth)


def main():
    print("[*] 事件一级过滤（离线）")
    t1_index_candidates()
    t2_superset()
    t3_order_cooldown()
    t4_engine_handle()
    t5_store_cache()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("事件过滤测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
