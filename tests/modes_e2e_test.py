"""多模式端到端集成测试（离线，不调模型）。

复刻 server/routes_chat._run_turn_inner 与 cli/session_loop 里那段
「模式前缀 -> 路由 -> 注入 prompt 扩展 -> 落 current_mode_state.json」
的链路，验证叠加行为与默认放行。

运行：python tests/modes_e2e_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.modes.router import parse_modes, route   # noqa: E402
from xlly_harness.modes import state as ms                 # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def simulate_turn(user_text, base_prompt="BASE-SYSTEM"):
    """复刻服务端的模式拦截段，返回 (改写后的 user_text, 最终 system)。"""
    names, rest = parse_modes(user_text)
    if not names:
        return user_text, base_prompt          # 默认放行：原样
    mr = route(" ".join("/" + m for m in names) + " " + rest)
    body = mr.get("rest") or rest or user_text   # route() 已去引号
    sys_content = base_prompt
    if mr.get("prompt_extension"):
        sys_content += "\n\n" + mr["prompt_extension"]
    st = ms.load_mode_state()
    st.update({"modes": mr["modes"], "goal": body, "phase": "executing"})
    ms.save_mode_state(st)
    return body, sys_content


def t1_stack():
    print("T1 三模式叠加")
    ms.reset_mode_state()
    text, sysmsg = simulate_turn('/plan /team /goal "重构渲染"')
    check("正文被剥离前缀", text == "重构渲染", text)
    for tag in ("【计划模式】", "【专家团模式】", "【目标模式】"):
        check("注入 %s" % tag, tag in sysmsg)
    st = ms.load_mode_state()
    check("模式落盘", st["modes"] == ["plan", "team", "goal"], st["modes"])
    check("目标落盘", st["goal"] == "重构渲染", st["goal"])
    ms.reset_mode_state()


def t2_default_passthrough():
    print("T2 无前缀默认放行")
    ms.reset_mode_state()
    text, sysmsg = simulate_turn("帮我看看电量")
    check("正文不变", text == "帮我看看电量", text)
    check("system 不变", sysmsg == "BASE-SYSTEM", sysmsg)
    check("不落模式状态", ms.load_mode_state()["modes"] == [])
    ms.reset_mode_state()


def t3_plan_blocks_write():
    print("T3 plan 叠加拦截写操作")
    r = route('/plan "改渲染"')
    check("allow_write=False", r["allow_write"] is False)
    check("需审批", r["needs_approval"] is True)


def t4_approve_flow():
    print("T4 审批流（模拟 /plan -> /approve / /reject）")
    ms.reset_mode_state()
    st = ms.load_mode_state()
    st.update({"modes": ["plan"], "goal": "G", "plan": "P",
               "phase": "awaiting_approval", "awaiting_approval": True})
    ms.save_mode_state(st)
    # /approve
    st = ms.load_mode_state()
    st["awaiting_approval"] = False
    st["phase"] = "executing"
    ms.save_mode_state(st)
    check("批准后进入执行", ms.load_mode_state()["phase"] == "executing")
    # /reject
    st = ms.load_mode_state()
    st["awaiting_approval"] = False
    st["phase"] = "rejected"
    st["plan"] = ""
    ms.save_mode_state(st)
    check("拒绝后 phase=rejected", ms.load_mode_state()["phase"] == "rejected")
    ms.reset_mode_state()


if __name__ == "__main__":
    t1_stack()
    t2_default_passthrough()
    t3_plan_blocks_write()
    t4_approve_flow()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
