"""思考框渲染测试：空思考不上屏（方案 B 延迟开框）。

[2026-10-02] 背景：`thinking` 事件一到达就无条件画顶边，而内容要等
`reasoning` 分片才来。模型没吐思考内容时，屏上只剩一对边框加一行
「阶段总结 · 3.4s」。改成延迟开框后，用事件序列验证四种情况。

运行：cd ~/xlly-harness && python tests/think_box_test.py
"""
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import turn_render as T

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def run(events):
    """按序喂事件，返回去掉 ANSI 的输出。"""
    T._RPL()._RICH_STATE = {"_rline": "", "think_open": False}
    T._RPL()._REASONING_BUF = ""
    buf = io.StringIO()
    old = sys.stdout
    try:
        sys.stdout = buf
        for ev, data in events:
            T._print_event(ev, data)
    except Exception as e:
        sys.stdout = old
        return "<EXC:%s: %s>" % (type(e).__name__, e)
    finally:
        sys.stdout = old
    return ANSI.sub("", buf.getvalue())


def t1():
    print("T1 空思考：thinking + thinking_done，无 reasoning")
    out = run([("thinking", {}), ("thinking_done", {})])
    print("    输出 %r" % out)
    check("完全无输出", out.strip() == "", repr(out))
    check("没有顶边", "╭" not in out)
    check("没有底边", "╰" not in out)
    check("没有阶段总结", "阶段总结" not in out)


def t2():
    print("T2 正常思考：有 reasoning 内容")
    out = run([("thinking", {}),
               ("reasoning", {"text": "第一步：看清楚问题。\n"}),
               ("thinking_done", {})])
    head = out.strip().split("\n")[0] if out.strip() else ""
    print("    首行 %r" % head[:60])
    check("有顶边", "╭" in out)
    check("有内容行", "│" in out and "看清楚问题" in out)
    check("有底边", "╰" in out)
    check("有阶段总结", "阶段总结" in out)


def t3():
    print("T3 残行（无换行的 reasoning）：不能出现孤立竖线")
    out = run([("thinking", {}),
               ("reasoning", {"text": "一整段没有换行"}),
               ("thinking_done", {})])
    print("    输出\n%s" % "\n".join("      " + l for l in out.split("\n") if l.strip()))
    check("有顶边", "╭" in out)
    check("内容在", "一整段没有换行" in out)
    check("有底边", "╰" in out)


def t4():
    print("T4 只有空白的 reasoning：等同空思考")
    out = run([("thinking", {}),
               ("reasoning", {"text": "\n\n"}),
               ("thinking_done", {})])
    print("    输出 %r" % out)
    check("无顶边", "╭" not in out)
    check("无阶段总结", "阶段总结" not in out)


def t5():
    print("T5 连续两轮：第一轮空、第二轮有内容，状态不串")
    out = run([("thinking", {}), ("thinking_done", {}),
               ("thinking", {}),
               ("reasoning", {"text": "第二轮才有内容。\n"}),
               ("thinking_done", {})])
    n_head = out.count("╭")
    print("    顶边数量 %d  阶段总结数量 %d" % (n_head, out.count("阶段总结")))
    check("只出现一个框", n_head == 1, "实际 %d" % n_head)
    check("内容正确", "第二轮才有内容" in out)


def t6():
    print("T6 思考区代码：迷你代码块（▸ 语言 + 行号），不再打印围栏行")
    out = run([("thinking", {}),
               ("reasoning", {"text": "看代码。\n```python\ndef f():\n    return 1\n```\n"}),
               ("thinking_done", {})])
    good = out.split("\n")
    print("    输出\n%s" % "\n".join("      " + l for l in good if l.strip()))
    check("有语言徽标", "▸ python" in out)
    check("有行号栏", "┆" in out)
    check("第 1 行有行号", any(re.search(r"\b1\s*┆", l) for l in good))
    check("不再显示围栏行", "```" not in out)


def t7():
    print("T7 思考区总结：项目符号 + 行宽一致")
    out = run([("thinking", {}),
               ("reasoning", {"text": "第一步看清问题。\n第二步定方案。\n"}),
               ("thinking_done", {})])
    lines = [l for l in out.split("\n") if l.strip()]
    bullets = [l for l in lines if l.lstrip().startswith("·")]
    check("总结要点带 · 项目符号", len(bullets) >= 1, repr(bullets[:2]))
    import unicodedata

    def _dw(s):
        return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
                   for c in s)

    framed = [l for l in lines if l.startswith("│") or l.startswith("╭")
              or l.startswith("╰")]
    widths = {_dw(l.rstrip()) for l in framed}
    check("框内每行等宽（不顶框）", len(widths) <= 1, repr(widths))



if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6, t7):
        fn()
        print()
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")
