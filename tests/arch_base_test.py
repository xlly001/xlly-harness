# -*- coding: utf-8 -*-
"""架构层基座：注册表 / 默认 react / 前缀解析 / 未选择时不改变行为。

[2026-10-11 新增] 验收里最硬的一条是：
    **/arch react 与不指定架构的行为逐字节一致**
本套件用"假 loop"逐字段钉死：react 只是转发，不追加提示、不加轮次、
不改 history、不额外调用 runner。

[2026-10-11 更新] 注册表已长到**十一个**（第十个 tournament、第十一个 xlly 融合架构），
本套件跟着把数量与默认值钉住 —— 默认必须仍是 react（新增架构不许抢默认）。
[2026-10-17 更新·v2 M4] 第十二个 fleet（编队协作）注册；默认仍必须是 react。

运行：python tests/arch_base_test.py
"""
import atexit
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import Collect, FakeLoop, RaisingRunner  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_base_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.arch import (  # noqa: E402
    ArchContext, clear_sticky, current_name, get_arch, list_archs,
    parse_arch_prefix, run_arch, set_sticky,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def t1_registry():
    print("\n[T1] 注册表：十二个架构都在，默认 react")
    names = [a["name"] for a in list_archs()]
    check("十二个架构都注册了",
          set(names) == {"react", "plan_execute", "reflexion", "debate", "union",
                         "probe", "port", "frugal", "cascade", "tournament",
                         "xlly", "fleet"}, names)
    check("默认架构是 react", current_name() == "react", current_name())
    check("未显式选择 -> get_arch('') 命中 react", get_arch("").name == "react")
    check("未知架构名回退 react（不抛）", get_arch("不存在的东西").name == "react")
    for a in list_archs():
        check("  %s 有描述与限额" % a["name"],
              bool(a.get("desc")) and bool(a.get("limits")), a.get("desc"))


def t2_react_is_passthrough():
    print("\n[T2] react = 纯转发（逐字节一致的判据）")
    loop = FakeLoop("最终答案：好")
    runner = RaisingRunner()
    hist = [{"role": "user", "content": "前面的对话"}]
    ctx = ArchContext(goal="做点事", history=hist, runner=runner,
                      loop_runner=loop, max_steps=7)
    events = Collect()
    res = run_arch("react", "做点事", ctx=ctx, on_step=events)
    check("output 与假 loop 返回逐字节相同", res["output"] == "最终答案：好", res["output"])
    check("loop 只被调用 1 次", len(loop.calls) == 1, len(loop.calls))
    check("loop 收到的任务就是原目标（不追加提示）",
          loop.calls[0]["task"] == "做点事", loop.calls[0]["task"])
    check("history 原样传下去（同一个列表对象）",
          loop.calls[0]["history"] is hist, loop.calls[0]["history_id"] == id(hist))
    check("max_steps 原样传下去", loop.calls[0]["max_steps"] == 7,
          loop.calls[0]["max_steps"])
    check("runner 一次都没被调（react 不需要子 agent）", runner.calls == 0, runner.calls)
    check("架构名标成 react", res["arch"] == "react")
    check("ok=True", res["ok"] is True)
    check("证据：loop_calls=1 / 无额外提示词",
          res["evidence"]["loop_calls"] == 1 and res["evidence"]["extra_prompts"] == 0,
          res["evidence"])
    check("进度事件透传给了 on_step", "arch_start" in events.kinds(), events.kinds())
    check("用法用量来源如实（假件无用量 -> unknown）",
          res["usage_source"] in ("unknown", "provider"), res["usage_source"])


def t3_no_selection_keeps_default():
    print("\n[T3] 不指定架构 + 配置默认：都不是 react 之外的东西")
    old = getattr(config, "ARCHITECTURE", None)
    try:
        config.ARCHITECTURE = "debate"
        check("config.ARCHITECTURE=debate -> 默认 debate", current_name() == "debate",
              current_name())
        config.ARCHITECTURE = "没这个架构"
        check("配置写错 -> 回退 react（不崩）", current_name() == "react", current_name())
    finally:
        if old is None:
            try:
                delattr(config, "ARCHITECTURE")
            except Exception:
                pass
        else:
            config.ARCHITECTURE = old
    # 临时选择优先于配置
    set_sticky("reflexion")
    check("临时选择 reflexion 生效", current_name() == "reflexion", current_name())
    set_sticky("react")
    check("显式选 react 也生效（不被配置盖掉）", current_name() == "react", current_name())
    clear_sticky()
    check("reset 后回到配置默认", current_name() == "react", current_name())
    set_sticky("不存在的名字")
    check("未知名字不改动当前选择", current_name() == "react", current_name())


def t4_prefix():
    print("\n[T4] /arch 前缀解析：只认已注册的名字，正文不许被吞")
    cases = [
        ("/arch debate 给方案找漏洞", ("debate", "给方案找漏洞")),
        ("/arch react", ("react", "")),
        ("/arch plan_execute  修死链  ", ("plan_execute", "修死链")),
        ("/arch reset", ("reset", "")),
        ("/arch", ("", "")),
        ("/arch 不存在的架构 正文", (None, "/arch 不存在的架构 正文")),
        ("/goal 干点活", (None, "/goal 干点活")),
        ("普通一句话", (None, "普通一句话")),
    ]
    for line, want in cases:
        got = parse_arch_prefix(line)
        check("  %-28r -> %r" % (line, want), got == want, got)


def t5_interactive_channel():
    """[2026-10-11 新增] 交互通道：架构子循环不许把"用户拍板"通道撤掉。

    实measured 的故障：`/arch xlly "让这个仓库在 Windows/Termux/macOS 都能跑"`
    一跑就是满屏
        [权限] run_shell 待批准… / [权限] run_shell 被拒：无交互通道，按最保守处理：拒绝
    根因：架构侧调 run_agent 时没传 interactive（默认 False），run_agent 会在开头
    clear_hook()，审批通道直接没了。这一组把它钉死：该有通道的时候必须有，
    该保守的时候（无人值守/测试）必须仍然保守。
    """
    from xlly_harness.tools import ask_tools as ASK
    from xlly_harness.safety import permission as PERM
    print("\n[T5] 交互通道：有前端 -> 能问；无人值守 -> 仍然保守拒绝")

    # 1) 真 run_agent 签名：interactive=True 必须传下去，且子循环里通道是通的
    seen = {}

    def loop_with_interactive(user_input, history=None, hook=None, max_steps=None,
                              interactive=None):
        seen["interactive"] = interactive
        seen["hook_installed"] = ASK.HOOK.get("fn") is not None
        return "ok"

    ctx = ArchContext(goal="x", history=[], runner=RaisingRunner(),
                      loop_runner=loop_with_interactive, interactive=True)
    ctx.run_loop("x")
    check("interactive=True 传给了 loop", seen.get("interactive") is True, seen)
    check("子循环运行期间**有**提问通道", seen.get("hook_installed") is True, seen)
    check("跑完把通道还原（不留脏 hook）", ASK.HOOK.get("fn") is None, ASK.HOOK.get("fn"))

    # 2) 注入件不接受 interactive 时不许硬传（否则 TypeError 被吞成"[失败]"）
    seen2 = {}

    def loop4(user_input, history=None, hook=None, max_steps=None):
        seen2["called"] = True
        return "ok"

    ctx2 = ArchContext(goal="x", history=[], loop_runner=loop4, interactive=True)
    out2 = ctx2.run_loop("x")
    check("四参数假 loop 不被硬塞 interactive，也不变成失败",
          seen2.get("called") is True and out2 == "ok", (seen2, out2))

    # 3) 通道真的能让审批通过（走真 permission.request_approval）
    def _auto_approve(event, data):
        if str(event) == "ask_user":
            ASK.submit_answer("批准")

    ASK.clear_hook()
    ok0, msg0 = PERM.request_approval("run_shell", {"cmd": "echo hi"},
                                      {"level": "auto", "reason": "测试"})
    check("没有通道时 -> 保守拒绝（回归：这就是原来的故障）",
          ok0 is False and "无交互通道" in msg0, (ok0, msg0))

    ctx3 = ArchContext(goal="x", history=[], runner=RaisingRunner(),
                       loop_runner=loop4, hook=_auto_approve, interactive=True)
    with ctx3.channel():
        ok1, msg1 = PERM.request_approval("run_shell", {"cmd": "echo hi"},
                                          {"level": "auto", "reason": "测试"})
    check("interactive 时审批能问到人 -> 批准", ok1 is True and "批准" in msg1, (ok1, msg1))
    check("channel() 退出后通道还原", ASK.HOOK.get("fn") is None, ASK.HOOK.get("fn"))

    # 4) ask() 路径：子 agent 运行期间也要有通道
    seen3 = {}

    def runner(spec):
        seen3["ask_hook"] = ASK.HOOK.get("fn") is not None
        return spec.get("id", ""), "回答"

    ctx4 = ArchContext(goal="x", history=[], runner=runner, interactive=True)
    ctx4.ask("planner", "任务")
    check("ask() 期间子 agent 也有提问通道", seen3.get("ask_hook") is True, seen3)
    check("ask() 之后通道还原", ASK.HOOK.get("fn") is None, ASK.HOOK.get("fn"))

    # 5) interactive=False（后台/无人值守/测试）：不许偷偷装通道
    seen4 = {}

    def loop4b(user_input, history=None, hook=None, max_steps=None, interactive=None):
        seen4["interactive"] = interactive
        seen4["hook_installed"] = ASK.HOOK.get("fn") is not None
        return "ok"

    ArchContext(goal="x", history=[], loop_runner=loop4b,
                interactive=False).run_loop("x")
    check("interactive=False 传 False，且不装通道（无人值守仍然保守）",
          seen4.get("interactive") is False and seen4.get("hook_installed") is False,
          seen4)


if __name__ == "__main__":
    t1_registry()
    t2_react_is_passthrough()
    t3_no_selection_keeps_default()
    t4_prefix()
    t5_interactive_channel()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("架构层基座测试全部通过")
    sys.exit(0)