"""表格对齐单测：所有行的显示宽度（含边框）必须一致。

运行：cd ~/xlly-harness && python tests/table_align_test.py
"""
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import md_fix as M
from xlly_harness.cli import rich as R

# [2026-10-09 修] 固定终端宽度：本文件的降级阈值、行宽上限（80）都以 80 列为
# 前提。不固定就会随运行环境的真实 tty 宽度漂移 —— 在 120 列终端里，
# 超宽表格压一压就放得下，于是不降级，断言全挂。
R._term_width = lambda: 80

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def vis(s):
    """独立实现的可见宽度（不复用被测代码，避免自证）。"""
    s = ANSI.sub("", s)
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  [ok] %s" % name)
    else:
        FAILS.append(name)
        print("  [!!] %s  %s" % (name, detail))


def show(rendered, tag=""):
    ls = rendered.split("\n")
    ws = [vis(l) for l in ls]
    print("  %s各行宽度: %s" % (tag, ws))
    for l in ls:
        print("    %s" % ANSI.sub("", l))
    return ws


def aligned(name, rendered, expect_cols=1):
    ws = show(rendered)
    check("%s 所有行宽度一致" % name, len(set(ws)) == 1,
          "宽 %r 不齐，差 %d" % (ws, max(ws) - min(ws)))
    return ws


def rt(headers, rows):
    return R._render_table({"headers": headers, "rows": rows})


def t1():
    print("T1 纯中文列")
    aligned("纯中文", rt(["改前", "改后"], [["6 行", "5 行"], ["10 行", "3 行"]]))


def t2():
    print("T2 纯英文列")
    aligned("纯英文", rt(["before", "after"], [["6 rows", "5 rows"], ["10 rows", "3 rows"]]))


def t3():
    print("T3 中英混排")
    aligned("中英混排", rt(["模块", "行数"], [["xlly_harness/cli", "6470"],
                                             ["config.py", "128"]]))


def t4():
    print("T4 单元格含 ANSI")
    h = ["\x1b[1m加粗表头\x1b[0m", "普通"]
    rows = [["\x1b[31m红了\x1b[0m", "colored"], ["普通", "\x1b[1m加粗\x1b[0m"]]
    r = rt(h, rows)
    ws = aligned("ANSI", r)
    # [2026-10-01 fix] 原写法把 vis() 返回的 int 当字符串调 .split()，
    # TypeError 直接崩掉，后面的 T5-T7 全没跑。测试自身的 bug 优先修。
    plain = rt(["加粗表头", "普通"], [["红了", "colored"], ["普通", "加粗"]])
    plain_ws = [vis(l) for l in plain.split("\n")]
    check("ANSI 版与纯文本版逐行宽度一致", ws == plain_ws,
          "ANSI %r vs 纯文本 %r" % (ws, plain_ws))


def t5():
    print("T5 空单元格")
    aligned("空单元格", rt(["项", "值", "备注"], [["a", "1", ""], ["", "2", "有值"]]))


def t6():
    print("T6 超宽单元格 -> 降级为键值对")
    long_cell = "很长的单元格内容不允许截断只允许按显示宽度折行" * 3
    # [2026-10-02 P1] 行为变更：表格自然宽度超出终端时，不再压缩折行，
    # 改为强制降级为「键值对列表」（用户明确要求）。断言降级形态成立。
    rendered = rt(["名称", "说明"], [["x", long_cell], ["y", "短"]])
    check("超宽降级为键值对", (" : " in rendered) and ("▐" in rendered),
          rendered[:60])
    over = [l for l in rendered.split("\n") if vis(l) > 80]
    check("降级后不超宽", not over, over[:2])


def t7():
    print("T7 markdown 管道表（md_fix 路径）")
    src = ("| 改动项 | 旧值 | 新值 | 位置 |\n"
           "|---|---|---|---|\n"
           "| 上下文窗口 | 200000 | 1000000 | config.py 兜底 |\n"
           "| 预设字段 | 7 处 | 0 处 | config_loader.py |\n"
           "| 文档 | 已同步 | - | HANDOFF.md |")
    out = M.fix(src, 80)
    aligned("md 管道表", out)


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6, t7):
        fn()
        print()
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")
