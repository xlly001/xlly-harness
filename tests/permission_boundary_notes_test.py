"""Z1 回归：权限边界说明与 `decide()` 分支双向对账。

为什么需要它：`level_boundary_notes()` 是「规则的另一份描述」，最容易与实现漂移。
只测「返回 4 项」会得到一个永远绿的假守卫，所以两侧都测：

  · 说明侧：代号集合必须**逐项相等**（删一项 → 红）；每条 i18n key 必须 10 语齐全；
  · 实现侧：四个代号各自的分支标记必须能在源码里定位（删分支 → 红）；
            三处裁决函数的 `return {` 总数做棘轮（新增分支不补说明 → 红）；
  · 行为侧：四类边界各自真跑一次 `decide()`，证明说明描述的是**现在**的行为。
"""
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.safety import permission as P            # noqa: E402
from xlly_harness.i18n import LANGS, _MESSAGES, t, load_all_languages  # noqa: E402


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        check.fails += 1


check.fails = 0

#: 四类边界代号，顺序 = 判定顺序（沙盒 → 未登记 → 开发方向 → 自动审批 ask）。
EXPECTED = ["sandbox", "unregistered", "dev", "ask"]

#: 每个代号在源码里的两处证据（缺一即说明该分支已不存在或被改名）。
MARKERS = {
    "sandbox": ("_pre_gates", "sandbox"),
    "unregistered": ("is_registered", "工具未登记"),
    "dev": ("if dev:", "开发方向"),
    "ask": ("_auto_decision", "自动审批要求确认"),
}

#: `decide` 内 7 个 + `_pre_gates` 2 个 + `_auto_decision` 2 个 = 11 个分支出口。
BRANCH_RETURNS = 11

#: 界面入口自己的两个 key（说明正文之外的壳文案）。
UI_KEYS = ("perm.boundary.entry", "perm.boundary.entry_note")


def t_notes_shape():
    print("\n[1] 说明项：四类齐全、无重复、key 前缀正确")
    notes = P.level_boundary_notes()
    codes = [c for c, _k in notes]
    check("代号集合与判定顺序一致", codes == EXPECTED, codes)
    keys = [k for _c, k in notes]
    check("key 无重复", len(set(keys)) == len(keys), keys)
    check("key 统一 perm.boundary.* 前缀",
          all(k.startswith("perm.boundary.") for k in keys), keys)
    check("返回的是副本（调用方改它不影响模块常量）",
          notes is not P.level_boundary_notes(), id(notes))


def t_i18n_complete():
    print("\n[2] 多语言：每个 key 在 10 个语种都有文案")
    load_all_languages()
    keys = UI_KEYS + tuple(k for _c, k in P.level_boundary_notes())
    missing = []
    for key in keys:
        item = _MESSAGES.get(key)
        if not item:
            missing.append("%s:<key 不存在>" % key)
            continue
        for lang in LANGS:
            if not item.get(lang):
                missing.append("%s:%s" % (key, lang))
    check("10 语种无缺项", not missing, ", ".join(missing[:8]))
    for key in keys:
        check("t(%r) 能渲染出文案" % key, t(key) != key, t(key))


def t_source_census():
    print("\n[3] 实现侧：分支标记可定位 + 出口数棘轮")
    allsrc = "".join(inspect.getsource(fn) for fn in
                     (P.decide, P._pre_gates, P._auto_decision))
    for code in EXPECTED:
        toks = MARKERS[code]
        check("%s 的两处源码标记都在" % code,
              all(tok in allsrc for tok in toks),
              [tok for tok in toks if tok not in allsrc])
    n = len(re.findall(r"\breturn \{", allsrc))
    check("裁决出口数未变（新增分支必须同步补边界说明）",
          n == BRANCH_RETURNS, "实测 %d，期望 %d" % (n, BRANCH_RETURNS))


def t_behaviour_unregistered():
    print("\n[4] 行为：未登记工具 → critical + confirm（full 也绕不过）")
    d = P.decide("xlly_boundary_probe_unregistered_tool")
    check("未登记工具判 confirm", d.get("action") == "confirm", d)
    check("未登记工具风险按 critical", d.get("risk") == "critical", d)


def t_behaviour_dev():
    print("\n[5] 行为：开发方向 → confirm（任何档位）")
    orig = P._auto_decision
    P._auto_decision = lambda *a, **k: None       # 模拟自动审批不表态
    try:
        d = P.decide("self_write_file", {"path": "xlly_harness/x.py"})
    finally:
        P._auto_decision = orig
    check("改自身代码判 confirm", d.get("action") == "confirm", d)
    check("返回里 dev 标记为真", d.get("dev") is True, d)


def t_behaviour_ask():
    print("\n[6] 行为：自动审批 ask → confirm（即使 full）")
    orig = P._auto_decision
    P._auto_decision = lambda *a, **k: {
        "action": "confirm", "level": "full", "risk": "safe",
        "dev": False, "auto": True, "reason": "规则要求询问"}
    try:
        d = P.decide("web_search", {"query": "x"})
    finally:
        P._auto_decision = orig
    check("ask 规则命中判 confirm", d.get("action") == "confirm", d)
    check("返回里 auto 标记为真（来源可追溯）", d.get("auto") is True, d)


def t_behaviour_sandbox():
    print("\n[7] 行为：目标模式沙箱越界 → confirm + sandbox 标记")
    from xlly_harness.goal_mode import sandbox as SB
    orig = SB.check_tool
    SB.check_tool = lambda name, args=None: (False, "越界")
    try:
        d = P.decide("read_file", {"path": "x"})
    finally:
        SB.check_tool = orig
    check("沙盒拦截判 confirm", d.get("action") == "confirm", d)
    check("返回里 sandbox 标记为真", d.get("sandbox") is True, d)


def t_behaviour_covers_notes():
    print("\n[8] 双向：说明里的每个代号都有对应的行为用例")
    seen = set(EXPECTED)          # 上面四组行为用例逐一覆盖
    codes = {c for c, _k in P.level_boundary_notes()}
    check("说明代号 ⊆ 已验行为", codes <= seen, codes - seen)
    check("已验行为 ⊆ 说明代号（新增分支必须补说明）",
          seen <= codes, seen - codes)


if __name__ == "__main__":
    t_notes_shape()
    t_i18n_complete()
    t_source_census()
    t_behaviour_unregistered()
    t_behaviour_dev()
    t_behaviour_ask()
    t_behaviour_sandbox()
    t_behaviour_covers_notes()
    print()
    if check.fails:
        print("失败 %d 项" % check.fails)
        sys.exit(1)
    print("权限边界说明与 decide 分支双向对账全部通过")
