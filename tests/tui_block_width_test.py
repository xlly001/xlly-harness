# -*- coding: utf-8 -*-
"""折叠/展开块必须同宽（用户反馈的渲染错位回归）。

[2026-10-24 用户反馈]「所有折叠块展开后和原来的宽度不一样，容易造成渲染错误，
改成折叠和展开一样宽的块。」

根因：`_thinking_lines` / `_tool_lines` 折叠态只输出摘要行（宽度随文字长短），
展开态正文按 `w-6` 折行再缩进 5 —— 同一个块在两种状态下宽度不同；下游
（选区换算、帧覆盖、块背景）都按"行宽一致"假设写的，展开时就会错位。

修法：`conversation_lines_map` 对每条消息的每一行统一补/裁到正文宽度 `w`
（空白行保持空行）。本测试在 4 种宽度 × 折叠/展开 × 各类块上钉住：

  1. 非空行宽度恰好 == w（不会更宽、不会更窄）；
  2. 同一消息折叠态与展开态的最大宽度一致；
  3. 空白分隔行仍是空串（不变成一行空格）。

运行：python tests/tui_block_width_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from _testpath import ROOT as _R  # noqa: E402,F401
from xlly_harness.cli import tui_app as V   # noqa: E402
from xlly_harness.cli import ui_spec as U   # noqa: E402

FAILS = []
WIDTHS = (40, 60, 80, 100)

LONG_THINK = ("先读 README 再改错别字，然后核对图表标题与正文是否一致。"
              + "这里是一段很长的思考内容，用来触发折行。" * 6)
LONG_PREVIEW = "line1\nline2\n" + "\n".join("第 %d 行输出内容" % i
                                           for i in range(1, 8))
CODE_ASSIST = "改好了：\n\n```python\nprint('hello')\n" + "x = 1\n" * 8 + "```\n"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _blocks(expanded):
    return [
        V.Msg("user", "把 README 里的错别字改掉"),
        V.Msg("thinking", LONG_THINK, elapsed=2.4, expanded=expanded),
        V.Msg("tool", name="read_file", args={"path": "README.md"},
              preview=LONG_PREVIEW, elapsed=0.4, expanded=expanded),
        V.Msg("tool", name="write_file",
              args={"path": "README.md", "old_text": "recieve",
                    "new_text": "receive"}, preview="ok", ok=True,
              elapsed=1.1, expanded=expanded),
        V.Msg("assistant", CODE_ASSIST),
        V.Msg("notice", "一条提示"),
        V.Msg("error", "一条错误"),
    ]


def _widths(st, w):
    lines = V.conversation_lines_map(st, w)[0]
    return lines


def main():
    for w in WIDTHS:
        print("\n[T] 正文宽度 %d" % w)
        for expanded in (False, True):
            st = V.State()
            st.msgs = _blocks(expanded)
            lines = _widths(st, w)
            bad = [(i, U.dw(ln), U.plain(ln)[:30])
                   for i, ln in enumerate(lines)
                   if U.plain(ln).strip() and U.dw(ln) != w]
            check("展开=%s 非空行恰好 w 宽" % expanded, not bad, bad[:4])
            # 折叠与展开的最大宽度必须一致（不能展开就变宽）
            mx = max(U.dw(ln) for ln in lines)
            blank = [ln for ln in lines if not U.plain(ln).strip()]
            check("展开=%s 最大宽度 == w" % expanded, mx == w, mx)
            # 空白行允许两种形态：分隔行 ""、块内彩底空行（全宽空格，plain 为空）
            check("展开=%s 空白行不残留内容" % expanded,
                  all(ln == "" or (not U.plain(ln).strip()
                                   and U.dw(ln) == w) for ln in blank),
                  [repr(x)[:40] for x in blank[:3]])

    print("\n[T2] 同一消息折叠/展开逐项对比")
    for w in (60, 100):
        st_f = V.State()
        st_f.msgs = _blocks(False)
        st_e = V.State()
        st_e.msgs = _blocks(True)
        wf = [U.dw(ln) for ln in _widths(st_f, w)]
        we = [U.dw(ln) for ln in _widths(st_e, w)]
        check("w=%d 折叠宽度集合 ⊆ {0,%d}" % (w, w),
              set(wf) <= {0, w}, sorted(set(wf)))
        check("w=%d 展开宽度集合 ⊆ {0,%d}" % (w, w),
              set(we) <= {0, w}, sorted(set(we)))
        check("w=%d 两态最大宽度相同" % w, max(wf) == max(we) == w,
              (max(wf), max(we)))

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("折叠/展开同宽测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
