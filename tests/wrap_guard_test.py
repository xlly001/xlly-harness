#!/usr/bin/env python3
"""折行避头尾（禁则处理）回归测试。

背景
----
手机端 TUI 的正文折行只做「数够 N 个列宽就切」，没有中文排版的基本禁则
规则。结果硬断点落在标点前时，标点被甩到下一行开头；落在词中间时词被切成
两半——用户截图里「替代字体」序 / 列，但……」就是这么来的。

修的是 `md_fix._soft_wrap` 的断点选择，宽度算法（中文 2 列、ASCII 1 列）
一个字没动。

判定标准里有一处要说明：ASCII 直引号（" '）开闭同形，程序分不出是开还是闭。
所以：
    · 「行首禁则」不含引号——开引号出现在行首是合法的（它领着内容走）
    · 「行尾禁则」含引号——开引号挂行尾才是要避免的
    · 一行首尾同时是引号（如 '我不去。'）判定为完整引语，合法
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import md_fix as M

QUOTES = '"\''
fails = []


def check(name, cond, extra=""):
    print("  %-40s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


def wrap_and_report(text, width):
    lines = M._soft_wrap(text, width)
    for ln in lines:
        print("      [%s]" % ln)
    return lines


def bad_lines(lines):
    """返回违规说明列表（空 = 全部合法）。"""
    out = []
    idx_last = max([i for i, _l in enumerate(lines) if _l] or [-1])
    for i, ln in enumerate(lines):
        if not ln:
            continue
        if ln[0] in M._NO_LINE_START:
            out.append("行首标点: %r" % ln)
        # [2026-10-02 fix] 末行的行尾禁则要豁免：整段文本以闭引号收尾是合法
        # 的（实测 `他说：'我不去。'` 最后一行 `去。'` 被判成"孤立引号"）。
        # 中文引号开闭同形，字符本身分不出来，只能靠位置判断——文本末尾
        # 那个引号一定是闭引号。
        if i != idx_last and ln[-1] in M._NO_LINE_END:
            if ln[-1] in QUOTES and ln[0] in QUOTES:
                pass                       # 完整引语，合法
            elif ln[-1] in QUOTES:
                out.append("行尾被孤立的引号: %r" % ln)
            else:
                out.append("行尾开括号: %r" % ln)
        if all(c in M._ALL_PUNCT + QUOTES for c in ln):
            out.append("整行只有标点: %r" % ln)
    return out


def main():
    # ── 用例 1：中文逗号不能落行首 ──
    print("[用例 1] 中文逗号不落行首（宽度 10）")
    lines = wrap_and_report("测试一二三四五六七八九十，后面接一段", 10)
    check("无行首标点", not bad_lines(lines), str(bad_lines(lines)))
    check("内容一字未丢", "".join(lines) == "测试一二三四五六七八九十，后面接一段")

    # ── 用例 2：引号不被切成孤立的一行 ──
    print("\n[用例 2] 引号不落单（宽度 6）")
    lines = wrap_and_report("他说：'我不去。'", 6)
    check("无违规行", not bad_lines(lines), str(bad_lines(lines)))
    check("内容一字未丢", "".join(lines) == "他说：'我不去。'")
    check("没有孤立的引号行",
          not any(ln.strip() in ("'", '"') for ln in lines))

    # ── 用例 3：英文逗号不落行首 ──
    print("\n[用例 3] 英文逗号不落行首（宽度 6）")
    lines = wrap_and_report("abcdefghijklmnop,", 6)
    check("无行首标点", not bad_lines(lines), str(bad_lines(lines)))
    check("内容一字未丢", "".join(lines) == "abcdefghijklmnop,")

    # ── 边界：连续标点不能死循环 ──
    # 注意：连续标点超过 3 个时，允许在这一块内部断（用户明确要求，
    # 否则会在标点里来回挪到死）。所以这里只断言「不绕圈」和「内容不丢」，
    # 不断言「无行首标点」——那一条在标点块内部是豁免的。
    print("\n[边界] 连续标点块")
    import time
    t0 = time.time()
    src = "这是一段话。。。。！！？？，、；：结束了"
    lines = M._soft_wrap(src, 8)
    dt = time.time() - t0
    for ln in lines:
        print("      [%s]" % ln)
    check("毫秒级返回（没在标点里绕圈）", dt < 0.5, "%.3fs" % dt)
    check("内容一字未丢", "".join(lines) == src)

    # ── 边界：短文本原样返回，不该被改 ──
    print("\n[边界] 短文本不动")
    s = "短句，不动。"
    check("短文本原样返回", M._soft_wrap(s, 40) == [s])

    # ── 边界：宽度算法没变（中文 2 列、ASCII 1 列）──
    print("\n[边界] 宽度算法未改")
    check("中文按 2 列", M._dw("测试") == 4)
    check("ASCII 按 1 列", M._dw("test") == 4)
    check("混合计数", M._dw("测A试") == 5)

    print()
    if fails:
        print("结果：失败 %d 项 -> %s" % (len(fails), "；".join(fails)))
        return 1
    print("结果：全部通过——标点不落行首、引号不落单、内容一字不丢")
    return 0


if __name__ == "__main__":
    sys.exit(main())
