# -*- coding: utf-8 -*-
"""回归测试：goal 模式的阈值配置是否真的绑定到运行时。

[2026-10-22 新增] 起因：担心 goal/plan 的步数、超时、重试是写死的。
查下来它们都是「常量 + config 覆盖」的设计，但**没有任何测试证明这条链路是通的**。
这条测试锁住三件事：

  1. guard.limits() / policy.limits() 是动态 getattr，不是启动时拷贝的快照
  2. config.apply(整份 dict) 能把 [agent] 段写进 config.GOAL_* 并传到 guard/policy
  3. 非法值（0 / 负数）回退默认，不会变成「预算 0 直接熔断」或负预算

跑法：python tests/goal_config_binding_test.py
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness import config
from xlly_harness import config_loader as CL
from xlly_harness.goal_mode import guard, policy

ok = 0
bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("  [ok] %s %s" % (name, extra))
    else:
        bad += 1
        print("  [!!] %s %s" % (name, extra))


def _base_config():
    """真实配置优先；全新数据根用最小 agent fixture，避免跳过预算绑定断言。

    2026-12-08：此前空 XLLY_DATA 下 base={}，第 2/3 组直接跳过，第 5 组又因
    config.apply 缺 openai 段失败。provider 缺段已在 config.py 修复；这里补上
    测试 fixture，确保隔离根也能验证完整预算链路。fixture 不含任何凭据。
    """
    raw = CL._toml_load_path(CL.CONFIG_PATH)
    if raw:
        return raw, False
    return {
        "current_preset": "max",
        "agent": {
            "goal_max_steps": 200,
            "goal_max_tokens": 500000,
            "goal_max_step_tokens": 125000,
        },
    }, True


def main():
    base, used_fixture = _base_config()
    if used_fixture:
        print("[i] 未找到 config.toml：使用内存最小 agent fixture（不写盘、无凭据）")

    # ---- 1. 动态读取：改属性 -> limits() 立刻跟随 ----
    print("== 1. limits() 是动态读，不是快照 ==")
    orig = {k: getattr(config, k, None) for k in
            ("GOAL_MAX_STEPS", "GOAL_MAX_TOKENS", "GOAL_MAX_STEP_TOKENS",
             "GOAL_RETRY_TOKENS")}
    config.GOAL_MAX_STEPS = 777
    config.GOAL_MAX_STEP_TOKENS = 654321
    g = guard.limits()
    p = policy.limits()
    check("guard.max_steps 跟随", g["max_steps"] == 777, "-> %s" % g["max_steps"])
    check("guard.max_step_tokens 跟随", g["max_step_tokens"] == 654321)
    check("policy.step_token_budget 跟随",
          p.get("step_token_budget") == 654321,
          "-> %s" % p.get("step_token_budget"))
    for k, v in orig.items():
        if v is not None:
            setattr(config, k, v)

    # ---- 2. apply 整份配置 -> 传到 guard/policy ----
    print("\n== 2. config.apply([agent]) -> guard/policy ==")
    if not base:
        # _base_config 已保证空根有 fixture；保留防御分支但不静默跳过。
        check("配置基线可用", False, "真实配置与 fixture 均为空")
    else:
        cfg = copy.deepcopy(base)
        cfg.setdefault("agent", {})
        cfg["agent"].update({
            "goal_max_steps": 66, "goal_max_tokens": 88888,
            "goal_max_step_tokens": 99999, "goal_retry_tokens": 2222,
            "goal_reroute_min_tokens": 3333, "goal_max_seconds": 111,
            "goal_max_consec_fails": 7,
        })
        config.apply(cfg)
        g = guard.limits()
        p = policy.limits()
        check("max_steps", g["max_steps"] == 66, "-> %s" % g["max_steps"])
        check("max_tokens", g["max_tokens"] == 88888, "-> %s" % g["max_tokens"])
        check("max_seconds", g["max_seconds"] == 111, "-> %s" % g["max_seconds"])
        check("max_consec_fails", g["max_consec_fails"] == 7)
        check("max_step_tokens", g["max_step_tokens"] == 99999)
        check("retry_tokens", g["retry_tokens"] == 2222)
        check("reroute_min_tokens", g["reroute_min_tokens"] == 3333)
        check("policy.step_token_budget",
              p.get("step_token_budget") == 99999,
              "-> %s" % p.get("step_token_budget"))

        # ---- 3. 非法值回退 ----
        print("\n== 3. 0 / 负数回退默认 ==")
        cfg2 = copy.deepcopy(base)
        cfg2.setdefault("agent", {})
        cfg2["agent"].update({"goal_max_steps": 0,
                              "goal_max_step_tokens": -5})
        config.apply(cfg2)
        g2 = guard.limits()
        check("0 -> 默认 200", g2["max_steps"] == 200, "-> %s" % g2["max_steps"])
        check("负数 -> 默认 125000", g2["max_step_tokens"] == 125000,
              "-> %s" % g2["max_step_tokens"])

    # ---- 4. 预算配置自洽性（单步闸必须先于全局熔断）----
    print("\n== 4. 预算自洽性校验 ==")
    try:
        from xlly_harness.goal_mode import policy as _pol
        bad_cfg = _pol.validate_budget(
            {"step_token_budget": 2_000_000, "retry_token_budget": 10_000,
             "reroute_min_tokens": 20_000},
            {"max_tokens": 500_000})
        check("单步>全局 能被检测出来", len(bad_cfg) == 1 and "单步" in bad_cfg[0],
              "-> %s" % (bad_cfg[0][:36] if bad_cfg else "没报"))
        ok_cfg = _pol.validate_budget(
            {"step_token_budget": 125_000, "retry_token_budget": 10_000,
             "reroute_min_tokens": 20_000},
            {"max_tokens": 500_000})
        check("正常配置不误报", ok_cfg == [], "-> %s" % (ok_cfg or "无问题"))
        retry_bad = _pol.validate_budget(
            {"step_token_budget": 10_000, "retry_token_budget": 50_000,
             "reroute_min_tokens": 1_000},
            {"max_tokens": 500_000})
        check("重试>单步 能被检测", any("重试" in x for x in retry_bad))
    except Exception as e:
        check("validate_budget 可调用", False, "%s: %s" % (type(e).__name__, str(e)[:60]))

    # ---- 5. 完整启动链路（含 apply_preset）----
    # 这是 2026-10-22 踩过的坑：只 apply() 不走 preset，会把 preset 覆盖前的
    # 中间值当成真值，于是「单步预算 > 全局熔断」的假警报就出来了。
    print("\n== 5. 完整启动链路（load -> apply -> apply_preset）==")
    try:
        import copy as _copy
        raw = copy.deepcopy(base)
        preset_name = raw.get("current_preset") or "max"

        mid = _copy.deepcopy(raw)
        config.apply(mid)
        mid_global = getattr(config, "GOAL_MAX_TOKENS", 0)

        full = _copy.deepcopy(raw)
        _okp, _msg = CL.apply_preset(full, preset_name)
        config.apply(full)
        full_global = getattr(config, "GOAL_MAX_TOKENS", 0)
        full_step = getattr(config, "GOAL_MAX_STEP_TOKENS", 0)

        print("  预设 %r：apply 阶段全局=%s，preset 之后全局=%s"
              % (preset_name, format(mid_global, ","), format(full_global, ",")))
        check("apply_preset 能改变全局熔断（说明这步不能漏）",
              full_global >= mid_global,
              "-> %s >= %s" % (format(full_global, ","), format(mid_global, ",")))

        g = guard.limits()
        p = policy.limits()
        issues = policy.validate_budget(p, g)
        check("完整链路下预算自洽", issues == [], "-> %s" % (issues or "无问题"))
        check("单步预算不超过全局熔断",
              g["max_step_tokens"] <= g["max_tokens"],
              "-> %s <= %s" % (format(g["max_step_tokens"], ","),
                               format(g["max_tokens"], ",")))
    except Exception as e:
        check("完整链路可跑", False, "%s: %s" % (type(e).__name__, str(e)[:70]))

    # 还原真实配置，别把测试值留在进程里
    if base:
        config.apply(base)

    print("\n结果: %d 通过 / %d 失败" % (ok, bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
