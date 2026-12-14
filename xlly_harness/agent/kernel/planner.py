_FRAME = """
【思考框架 · 强制】
复杂任务(≥2步)必须按 5 步结构：
1. 拆解：≤5 个子问题
2. 检索：find_tools/find_skill/episode_recall 找现成方案
3. 执行：逐个处理，说清做什么/为什么/预期
4. 验证：对照预期，不符回第1步(≤2次)
5. 收敛：给答案 + 标明不确定处
简单任务直接执行，不套框架。
"""


def frame() -> str:
    """公开访问器：把这份思考框架借给架构层（arch/plan_execute）。

    [2026-10-11 新增·多架构] 架构层要"复用 kernel/planner"，而不是另抄一份
    5 步框架 —— 两份措辞一旦分叉，模型在同一件事上会收到两套要求。
    同一份常量导出即可；本函数不改 patch() 的任何行为。
    """
    return _FRAME


_patched = False
def patch():
    global _patched
    if _patched: return
    from .. import loop
    orig = getattr(loop, "_stream_with_hook", None)
    if not orig: return
    def wrapped(history, hook):
        # [2026-10-25] 子 Agent（loop.turn_context(False)）不追加这段框架：
        # 它的请求只该是「角色提示 -> 历史 -> 任务」，框架属主回合的干活风格。
        if isinstance(history, list) and loop.turn_context_enabled():
            has = any(isinstance(m, dict) and "思考框架" in str(m.get("content","")) for m in history)
            if not has:
                # [2026-10-04 修] 两处都对齐项目既定惯例，原实现都是反的：
                #
                # 1) 角色用 user 而不是 system。loop.py:696 已写明这条惯例：
                #    「提示用 user 身份追加是刻意的 —— system 消息容易被模型当
                #      背景资料，而 user 消息它会当成最新指令去响应」。
                #    本框架是**强制指令**（"复杂任务(≥2步)必须按 5 步结构"），
                #    用 system 会被当成参考资料、约束力打折。
                #    同文件里「思考闸门」的提示也是按这条用 user 追加的。
                #
                # 2) 追加到**末尾**而不是「最后一条 user 之后」。原先的插法在
                #    正常情况下正好等于末尾（首次调用时 history 以 user 结尾），
                #    但一旦在带 assistant/tool 的 history 上被调用，就会把框架
                #    插进对话**中段** —— 既埋没了指令，又破坏了前缀缓存
                #    （loop.py:581-584 专门为此维护前缀不变）。
                #    追加到末尾两种情况都对，也保证模型最后读到的是它。
                history.append({"role": "user", "content": _FRAME})
        return orig(history, hook)
    loop._stream_with_hook = wrapped
    _patched = True
