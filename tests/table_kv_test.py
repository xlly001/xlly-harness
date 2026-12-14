"""P1 表格超宽降级为键值对 — 独立单测。

运行：python tests/table_kv_test.py
"""
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import rich as R   # noqa: E402

# [2026-10-09 修] 固定终端宽度：本文件的降级阈值、行宽上限（80）都以 80 列为
# 前提。不固定就会随运行环境的真实 tty 宽度漂移 —— 在 120 列终端里，
# 超宽表格压一压就放得下，于是不降级，断言全挂。
R._term_width = lambda: 80

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FAILS = []


def vis(s):
    s = ANSI.sub("", s)
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


def check(name, cond, detail=""):
    if cond:
        print("  [ok] %s" % name)
    else:
        FAILS.append(name)
        print("  [!!] %s  %s" % (name, detail))


def rt(headers, rows):
    return R._render_table({"headers": headers, "rows": rows})


def t_wide():
    print("T1 超宽表格 -> 降级")
    out = rt(["模块", "负责人", "状态", "备注说明"],
             [["非常非常长的一个模块名字", "张三丰", "进行中",
               "这是一段很长的备注文字需要降级处理"]])
    check("含条目符 ▐", "▐" in out, out[:60])
    check("含 键 : 值 结构", " : " in out, out[:60])
    # 降级后不应有表格边框
    check("不再画表格边框", ("┌" not in out) and ("│" not in out), out[:60])
    over = [l for l in out.split("\n") if vis(l) > 80]
    check("降级后每行不超宽", not over, over[:2])


def t_narrow_keeps_table():
    print("T2 窄表格保持原样")
    out = rt(["项", "值"], [["a", "1"], ["b", "2"]])
    # 窄表应走正常表格渲染（有边框），不降级
    check("窄表保留边框", ("┌" in out) or ("╭" in out) or ("│" in out), out[:60])


def t_direct_kv():
    print("T3 _table_kv 直接调用")
    out = R._table_kv(["名称", "说明"], [["x", "一段说明"], ["y", "短"]])
    check("多行条目", "▐ x" in out and "▐ y" in out, out[:80])
    # [2026-10-19] out 带 ANSI 时 key 被 C.DIM 包住，裸串匹配会假失败；先剥色再看。\n    check("列名:值", "说明 : 一段说明" in ANSI.sub("", out), out[:80])
    check("空表不崩", R._table_kv([], []) == "(空表格)")


if __name__ == "__main__":
    t_wide()
    t_narrow_keeps_table()
    t_direct_kv()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
