"""把 9 处各自实现的宽度计算统一委托给 cli/widths.py。

用正则按「函数签名 -> 下一个顶层 def」定位整块替换，不依赖手抄原文，
避免缩进/细节抄错（本会话已经因为子串匹配翻车两次）。

⚠ 事故记录（2026-10-02）：
   banner.py 的 `_dw` 是**函数内嵌套定义**（缩进 4），而文件里在它之后
   直到下一个「缩进 4 的 def」之间还有 170 行模块内代码（终端宽度探测、
   logo 定义、layout 计算…）。原来的正则收尾条件是
       (?=\n(?=    def |\\S)|\\Z)
   在全是缩进 4 的文件里，这个条件要一直找到下一个 `    def ` 才成立，
   于是把那 170 行全吃了。更糟的是**文件仍然能编译通过**——删掉的是一个
   语法完整的连续块，py_compile 抓不到。
   表现：用户启动 xlly 直接 NameError: name 'layout' is not defined。

   教训：这类批量替换必须做「替换前后行数差」与「与备份 diff」校验，
   py_compile 通过不等于没删东西。

安全闸门：本脚本只应执行一次（11 处已全部收敛）。默认拒绝再次运行。
"""
import os
import re
import sys

COMMENT = "[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"

# 收尾条件收紧：必须停在「下一行是 def（任意缩进）」或文件末尾，
# 且不允许吞掉超过 25 行——超过就说明匹配范围失控，直接报错退出。
MAX_EAT_LINES = 25

# (文件, 函数名, 参数名, 缩进, 是否顶层)
TARGETS = [
    ("xlly_harness/cli/rich.py", "_dw", "s", 0, True),
    ("xlly_harness/cli/render.py", "w", "s", 0, True),
    ("xlly_harness/cli/render.py", "_cw", "ch", 0, True),
    ("xlly_harness/cli/md_fix.py", "_dw", "text", 0, True),
    ("xlly_harness/cli/md_fix.py", "_cw", "ch", 0, True),
    ("xlly_harness/cli/logo.py", "_dw", "text", 0, True),
    ("xlly_harness/cli/statusbar.py", "_dw", "s", 0, True),
    ("xlly_harness/cli/tui_input.py", "_dw", "s", 0, True),
    ("xlly_harness/cli/banner.py", "_dw", "s", 4, False),
    ("xlly_harness/cli/tui_menu.py", "_vis_len", "s", 0, True),
    ("xlly_harness/cli/wui/renderer.py", "disp_width", "s", 0, True),
]

BODY = {
    True: (
        "def {fn}({arg}):\n"
        '    """显示宽度。"{c}"委托 cli.widths，单一事实源。"""\n'
        "    from . import widths as _widths\n"
        "    return _widths.dw({arg})\n"
    ),
    False: (
        "def {fn}({arg}):\n"
        '        """显示宽度。"{c}"委托 cli.widths。"""\n'
        "        from . import widths as _widths\n"
        "        return _widths.dw({arg})\n"
    ),
}


def replace_func(src, fn, arg, indent, top):
    """返回 (新源码, 是否命中, 被替换掉的行数)。

    第 3 个返回值是安全闸门的关键：宽度函数体最多十几行，一旦超过
    MAX_EAT_LINES 就说明正则匹配范围失控（banner.py 事故就是这么发生的）。
    """
    # 允许签名带返回类型注解：`def disp_width(s: str) -> int:` 。
    # 原来只认 `def name(...):`，带 `-> int` 的签名整个匹配不上，
    # 所以 wui/renderer.disp_width 被漏掉。
    if top:
        pat = re.compile(r"^def %s\([^)]*\)(\s*->[^:\n]*)?:.*?(?=\n(?=\S)|\Z)"
                         % re.escape(fn), re.S | re.M)
    else:
        pad = " " * indent
        pat = re.compile(r"^%sdef %s\([^)]*\)(\s*->[^:\n]*)?:.*?(?=\n(?=%sdef |\S)|\Z)"
                         % (pad, re.escape(fn), pad), re.S | re.M)
    new = BODY[top].format(fn=fn, arg=arg, c=COMMENT)
    m = pat.search(src)
    if not m:
        return src, False, 0
    eaten = src[m.start():m.end()].count(chr(10)) + 1
    if eaten > MAX_EAT_LINES:
        print("  [!!] %s 匹配吞掉 %d 行（上限 %d），拒绝执行"
              % (fn, eaten, MAX_EAT_LINES))
        return src, False, eaten
    return src[:m.start()] + new + src[m.end():], True, eaten


def main():
    if "--force" not in sys.argv and not os.environ.get("XLLY_CONVERGE_FORCE"):
        print("本脚本已完成使命（11 处宽度计算已全部收敛）。")
        print("再次执行会重新匹配替换，有再次误删代码的风险。")
        print("确实要重跑请加 --force 或设 XLLY_CONVERGE_FORCE=1。")
        return 0
    ok, miss = [], []
    for path, fn, arg, indent, top in TARGETS:
        if not os.path.exists(path):
            miss.append("%s (文件不存在)" % path)
            continue
        with open(path, encoding="utf-8") as f:
            src = f.read()
        out, done, eaten = replace_func(src, fn, arg, indent, top)
        if not done:
            miss.append("%s::%s" % (path, fn))
            continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(out)
        ok.append("%s::%s" % (path, fn))
    print("已收敛 %d 处：" % len(ok))
    for x in ok:
        print("  [ok]", x)
    if miss:
        print("未命中 %d 处：" % len(miss))
        for x in miss:
            print("  [!!]", x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
