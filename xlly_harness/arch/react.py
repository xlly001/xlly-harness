"""react 架构：默认架构 = 现有 agent/loop.run_agent 的同一份行为。

[2026-10-11 新增] 这一层**不做任何推理编排**，只是把调用转发给主循环：
  思考 -> 调工具 -> 观察 -> 再思考，直到模型自己收尾或撞上步数闸。

为什么必须是纯转发（逐字节一致的口径）：
  硬约束是"不改 run_agent 默认行为"。react 就是它本人 —— 同一份函数、同样的
  参数、同样的返回值、同样的 hook 事件流。因此：
    · 不追加提示词（不改 history）
    · 不套额外轮次（不重试、不自评、不辩论）
    · 输出原样返回（output == run_agent 的返回字符串）
  测试 tests/arch_base_test.py 用注入的假 loop 逐字段钉死了这三点。

token 记账：主循环不接受 _usage_sink（它的签名不许动），但每次真实调用都会进
state.STATE["tokens"]；本架构不动那个计数器，由 base.run_arch() 用前后差值
结算（真实值 -> usage_source="provider"；拿不到 -> unknown，绝不编数）。
"""

from .base import ArchBase, ArchContext, make_result


class ReactArch(ArchBase):
    name = "react"
    desc = "默认：思考-调工具-观察循环（= 现有 run_agent，逐字节一致）"
    priority = 10
    needs = ("loop",)

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        ctx.emit("arch_start", {"text": "架构 react：单轮 ReAct 循环"})
        out = ctx.run_loop(goal)
        ctx.note("loop", out[:200])
        return make_result(
            self.name, True, out,
            steps=[{"title": "react 循环", "result": out[:400]}],
            rounds=1,
            tokens=ctx.tokens(),
            usage_source=ctx.usage_source(),
            reason="",
            elapsed=ctx.elapsed(),
            evidence={"loop_calls": 1,
                      "steps_recorded": len([r for r in (ctx.records or [])
                                             if r.get("what") == "loop"]),
                      "extra_prompts": 0},
        )