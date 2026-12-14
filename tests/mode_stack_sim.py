"""叠加调用模拟（M6 防御性验证）。

模拟 /plan /team /goal "优化表格渲染"，验证：
  1. 三模式按优先级顺序激活
  2. plan 先进入 DRAFTING，写操作被拦
  3. /approve 后 -> APPROVED 并解除写限制
  4. 全过程不抛异常（不会崩 TUI）
  5. 无模式输入 -> 默认放行

运行：python tests/mode_stack_sim.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.modes.orchestrator import ORCH           # noqa: E402
from xlly_harness.modes import plan_mode as P              # noqa: E402
from xlly_harness.modes.base import state_file             # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def t_stack_activate():
    print("T1 叠加激活顺序")
    r = ORCH.dispatch('/plan /team /goal "优化表格渲染"')
    check("activated", r["activated"])
    check("顺序 plan->team->goal", r["modes"] == ["plan", "team", "goal"], r["modes"])
    check("目标正文", r["rest"] == "优化表格渲染", r["rest"])
    check("整体禁写", r["allow_write"] is False)
    check("需审批", r["needs_approval"] is True)
    for tag in ("【计划模式】", "【专家团模式】", "【目标模式】"):
        check("提示含 %s" % tag, tag in r["prompt_extension"])


def t_plan_then_approve():
    print("T2 Plan 先起草 -> /approve")
    check("进入 DRAFTING", P.PlanMode().status().get("state") == P.PLAN_DRAFTING)
    check("写操作被拦", ORCH.intercept(["plan", "team", "goal"], "write_file") is False)
    # 生成计划并审批
    P.PlanMode().set_plan("1. 看渲染代码\n2. 改宽度算法\n3. 回归")
    res = P.PlanMode().approve()
    check("审批通过", res["ok"] and res["state"] == P.PLAN_APPROVED)
    check("批准后放行写", ORCH.intercept(["plan", "team", "goal"], "write_file") is True)


def t_no_crash():
    print("T3 不崩（异常防护）")
    ok = True
    for line in ('/plan "x"', '/team "x"', '/goal "x"', "/plan /goal", "普通对话",
                 "/unknown 你好", "", '   '):
        try:
            ORCH.dispatch(line)
        except Exception as e:
            ok = False
            print("    抛异常:", repr(line), e)
    check("各种输入都不抛异常", ok)


def t_passthrough():
    print("T4 默认放行")
    r = ORCH.dispatch("帮我看看电量")
    check("未激活", r["activated"] is False)
    check("允许写", r["allow_write"] is True)
    check("无提示扩展", r["prompt_extension"] == "")


if __name__ == "__main__":
    try:
        t_stack_activate()
        t_plan_then_approve()
        t_no_crash()
        t_passthrough()
    finally:
        try:
            os.remove(state_file("plan_state.json"))
        except Exception:
            pass
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
