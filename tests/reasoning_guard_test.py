#!/usr/bin/env python3
"""思考闸门（reasoning_guard）回归测试。

背景：agent 会在 reasoning 里把同一个决策反复推演几十行，明知该执行却出不来。
loop.py 新加了三道闸，在流式阶段就掐断。

这里直接测闸门函数本身（不需要真跑一轮 agent，快且不花钱）：
    闸 1 长度：单轮累计 > 4000 字符
    闸 2 循环：同一段 30 字以上文本出现 3 次
    闸 3 步数：step > 15 时禁止再调工具（见 _STEP_GUARD 与主循环注入处）
    闸 4 退化：无信息短句 / 单字行碎碎念（判据一看重复，判据三看单字行占比）

一并钉死「同一种闸一轮只触发一次」——否则注入提示后又被掐，就成了死循环。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.agent import loop as L

fails = []


def check(name, cond, extra=""):
    print("  %-42s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


def feed(state, chunks, events, step=0):
    """喂分片，返回 (是否触发, 原因)。"""
    hook = lambda ev, d: events.append((ev, d))       # noqa: E731

    def _run():
        for c in chunks:
            L._guard_feed(state, c, hook, step)
    try:
        _run()
    except L.ReasoningGuard as e:
        return True, e.reason
    return False, None


def distinct_chunks(total):
    """造一批**互不重复**的分片，用来单独触发长度闸而不误触循环闸。"""
    out, n = [], 0
    while n < total:
        seg = "第%04d号推演内容ABCDEFG" % len(out)
        out.append(seg)
        n += len(seg)
    return out


def main():
    print("[闸 1] 长度闸：6000 字思考")
    st = L._guard_new_state()
    ev = []
    hit, reason = feed(st, distinct_chunks(6000), ev)
    check("触发了", hit, reason or "没触发")
    check("原因是长度", reason == "长度", str(reason))
    check("累计字符确实超限", st["chars"] > L._REASONING_MAX_CHARS,
          "累计 %d 字（上限 %d）" % (st["chars"], L._REASONING_MAX_CHARS))
    check("发了 warning 事件", any(e == "warning" for e, _ in ev))
    check("发了 note 事件（前端当下能看见）",
          any(e == "note" for e, _ in ev))

    print("\n[闸 2] 循环闸：同一段重复 4 次")
    st = L._guard_new_state()
    ev = []
    seg = "这段思考在反复推演同一个决策却始终不落到执行上需要被检测出来"  # 32 字
    hit, reason = feed(st, [seg] * 4, ev)
    check("触发了", hit, reason or "没触发")
    check("原因是循环", reason == "循环", str(reason))
    check("累计没超长度闸（确实是循环闸拦下的）",
          st["chars"] <= L._REASONING_MAX_CHARS, "累计 %d 字" % st["chars"])
    check("发了 warning 事件", any(e == "warning" for e, _ in ev))

    print("\n[闸 2 反例] 正常思考不该被误判")
    st = L._guard_new_state()
    ev = []
    hit, reason = feed(st, distinct_chunks(800), ev)
    check("不触发", not hit, reason or "")
    check("一共没发过任何事件", not ev)

    print("\n[幂等] 同一种闸一轮只触发一次")
    st = L._guard_new_state()
    ev = []
    # feed() 内部已经捕获异常并返回 (是否触发, 原因)，这里直接用返回值
    ok, first = feed(st, distinct_chunks(5000), ev)
    # 触发后再喂：fired 里已有记录，应该安静返回而不是再次抛
    again = False
    try:
        for c in distinct_chunks(500):
            L._guard_feed(st, c, lambda ev2, d: None, 0)
    except L.ReasoningGuard:
        again = True
    check("第一次触发", first == "长度", str(first))
    check("第二次不再抛异常", not again)
    check("warning 只发了一条",
          sum(1 for e, _ in ev if e == "warning") == 1,
          "实际 %d 条" % sum(1 for e, _ in ev if e == "warning"))

    print("\n[闸 4] 退化检测：大量无信息短句")
    # 用例 A：正常思考不该被判退化（注意：这里必须用不重复的文本，
    # 否则会先被循环闸拦下，测不到退化闸——第一版就栽在这上面）
    st = L._guard_new_state()
    ev = []
    normal = ("先定位累加点，确认它在 client 里累积；"
              "然后检查事件出口，看看哪里用到了这个缓冲；"
              "接着梳理闸门的触发条件，长度、循环、退化各管一段；"
              "最后确认中断后如何恢复，提示以什么身份注入历史。"
              "同时要留意边界情况：样本太少时不该下判断，"
              "否则正常的短思考会被误伤，那就本末倒置了。")
    hit, reason = feed(st, [normal], ev)
    check("A 正常思考不触发", not hit, reason or "")
    check("A 没发任何事件", not ev)

    # 用例 B：整段都是「做」，典型的空转输出
    st = L._guard_new_state()
    ev = []
    hit, reason = feed(st, ["做" * 50], ev)
    check("B 50 个「做」触发", hit, reason or "没触发")
    check("B 原因是退化", reason == "退化", str(reason))
    check("B 发了 warning 事件", any(e == "warning" for e, _ in ev))

    # 用例 C：前半段正常、后半段开始空转（最常见的退化形态）
    st = L._guard_new_state()
    ev = []
    mixed = ("先定位累加点确认事件出口然后检查闸门逻辑是否合理可执行" * 2 + "等" * 20)
    hit, reason = feed(st, [mixed], ev)
    check("C 混合（正常段+连续「等」）触发", hit, reason or "没触发")
    check("C 原因是退化", reason == "退化", str(reason))

    # 退化闸触发后：停止累积**缓冲**，但长度闸必须继续兜底
    # [2026-10-10 语义修正] 原来是「stopped 后连 chars 也冻住」，副作用是
    # 长度闸一并哑掉——实测触发退化后再喂 1400 字碎碎念，三道闸全不响，
    # 本轮剩下的思考无人看管。用户要的是「不再累积 reasoning」，不是
    # 「整轮放弃监管」，所以这里改成只停 buf。
    check("触发后标记了 stopped", st.get("stopped") is True)
    before_chars, before_buf = st["chars"], len(st["buf"])
    L._guard_feed(st, "又一段新的思考内容", lambda e, d: None, 0)
    check("stopped 后缓冲不再累积", len(st["buf"]) == before_buf,
          "buf %d -> %d" % (before_buf, len(st["buf"])))
    check("stopped 后字符计数继续走（长度闸还活着）",
          st["chars"] > before_chars, "%d -> %d" % (before_chars, st["chars"]))

    print("\n[退化之后] 长度闸仍是本轮唯一的兜底")
    # 退化闸一轮只响一次（fired 去重），后面的碎碎念全指望闸 1。
    st = L._guard_new_state()
    ev = []
    _, first_reason = feed(st, ["做" * 50], ev)
    check("退化先响", first_reason == "退化", str(first_reason))
    hit2, reason2 = feed(st, distinct_chunks(6000), ev)
    check("退化之后长度闸仍会触发", hit2, reason2 or "没触发（闸全哑）")
    check("第二次原因是长度", reason2 == "长度", str(reason2))

    # ── 误伤实测（这组是测出来才补的）──
    # 第一版判据只看「句子短」，结果把分步清单和代码片段全判成退化——
    # 那些短句内容各异，是有信息的正常思考。加了「最高频句占比」才有区分度。
    print("\n[误伤回归] 短句但内容各异的正常思考")
    normal_cases = {
        "分步清单": "1. 检查配置\n2. 读取源码\n3. 运行测试\n4. 查看日志\n"
                    "5. 确认结果\n6. 再核对一遍\n7. 最后总结\n",
        "代码片段": "先看这段：\n```python\ndef f(x):\n    return x + 1\n```\n对吗？",
        "英文思考": "Let me check the config first, then read the source file "
                    "to confirm the caller and verify the return type.",
        "重复词但正常": "然后然后要看下这个，接着接着再确认那个，最后最后核对一下。",
    }
    for name, text in normal_cases.items():
        st = L._guard_new_state()
        ev = []
        hit, reason = feed(st, [text], ev)
        check("正常·%s 不误伤" % name, not hit, reason or "")

    print("\n[漏报回归] 没有分隔符的循环输出")
    loop_cases = {
        "做等sleep循环": "做做做等sleep" * 5,
        "sleep 重复": "sleep " * 8,
        "纯「等」带换行": "等\n" * 20,
    }
    for name, text in loop_cases.items():
        st = L._guard_new_state()
        ev = []
        hit, reason = feed(st, [text], ev)
        check("退化·%s 能认出" % name, hit, reason or "漏报")

    print("\n[漏报回归·判据三] 单字行碎碎念（每行一个字，且各不相同）")
    # 实测漏报：22 个单字行 -> avg=1、short_ratio=1，但 top_ratio 仅 0.09；
    # 判据一要求「重复」，于是整段放行。这正是用户报的「单字碎碎念」。
    st = L._guard_new_state()
    ev = []
    single_mumble = ("我\n想\n先\n看\n下\n这\n个\n文\n件\n再\n说\n吧\n"
                     "嗯\n对\n那\n就\n这\n样\n先\n停\n一\n下\n")
    hit, reason = feed(st, [single_mumble], ev)
    check("单字碎碎念触发", hit, reason or "漏报")
    check("原因是退化", reason == "退化", str(reason))
    check("发了 warning 事件", any(e == "warning" for e, _ in ev))

    # 反例：单字行占比不到 0.9 的正常思考不该误伤（判据三必须看占比）
    st = L._guard_new_state()
    ev = []
    hit, reason = feed(st, ["先看下这个文件。嗯。这里要改。然后跑测试。好。最后总结。"], ev)
    check("单字混在正常句子里不误伤", not hit, reason or "")

    print("\n[闸 3] 步数闸阈值")
    # [2026-10-04] step_guard 已改成「配置驱动、默认 0（不限）」：
    # agent/loop.py 里 _STEP_GUARD = 0 只是兜底，实际值走 _resolve_step_guard()
    # 读 agent.step_guard。原来硬编码期望 15，会永远红着，反而遮蔽真问题。
    # 现在断言「兜底值与配置一致」，默认值语义还在，配置改了也跟得上。
    from xlly_harness import config_loader as _cl
    _cfg_guard = int((_cl.load().get("agent") or {}).get("step_guard") or 0)
    check("阈值跟随配置（默认 0 = 不限）", L._STEP_GUARD == _cfg_guard,
          "%s / 配置 %s" % (L._STEP_GUARD, _cfg_guard))
    check("中断提示文案存在", bool(L._REASONING_MSG))
    check("提示里含「立即停止推演」", "立即停止推演" in L._REASONING_MSG)
    # [2026-10-10] 闸门文案按原因分派：_DEGRADE_MSG 曾经是死代码
    # （全项目只出现 1 次＝定义本身），退化时模型收到的是长度闸的文案。
    check("退化文案已接上（不再是死代码）",
          L._GUARD_MSG.get("退化") is L._DEGRADE_MSG)
    check("退化与长度文案不同",
          L._guard_note_text("退化") != L._guard_note_text("长度"))
    check("退化文案含「退化」", "退化" in L._guard_note_text("退化"))
    check("未知原因回落到默认文案",
          L._guard_note_text("未知") == L._REASONING_MSG)
    check("ReasoningGuard 是独立异常类型",
          issubclass(L.ReasoningGuard, Exception)
          and L.ReasoningGuard is not Exception)

    print()
    if fails:
        print("结果：失败 %d 项 -> %s" % (len(fails), "；".join(fails)))
        return 1
    print("结果：全部通过——长度/循环/步数/退化四道闸按预期触发，"
          "退化后长度闸继续兜底，且文案随原因分派")
    return 0


if __name__ == "__main__":
    sys.exit(main())
