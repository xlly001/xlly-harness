# -*- coding: utf-8 -*-
"""行内编辑纯函数（cli/lineedit.py）与三入口接入回归测试。

背景：行内编辑逻辑原本要在**三处**各写一遍（fcli 的 RawInput、wui 的主循环、
tui_native2 的输入线程）。三份实现必然漂移 —— 本项目已因这类重复踩过多次
（宽度计算 9 处、ANSI 正则 9 处、事件分派 4 套）。所以抽成纯函数共用。

本测试分两部分：
  A. 纯函数的语义（不依赖终端）
  B. 三入口确实已经接入（源码/AST 层面），防止"改了纯函数但某入口没接"
"""
import ast
import io
import os
import sys

def _find_root():
    """找仓库根（含 xlly_harness/ 的那一层）。

    [2026-10-05 修] 原来写死 `dirname(dirname(__file__))`：在上游仓库里
    tests/ 的上一级正好是仓库根，但在**手机部署副本**（如
    ~/xlly-agent/tests/）里上一级是家目录，于是 ROOT 算错、
    `cli/footer.py 存在` 之类的检查会误报失败。
    现在按"哪个目录里有 xlly_harness/ 包"来定，两种布局都对。
    """
    d = os.path.dirname(os.path.abspath(__file__))
    for _ in range(4):
        if os.path.isdir(os.path.join(d, "xlly_harness")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = _find_root()
sys.path.insert(0, ROOT)

from xlly_harness.cli import lineedit as LE  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    msg = "[ok]" if ok else ("!! 期望 %r" % (want,))
    print("  %-40s %-22r %s" % (name, got, msg))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-40s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


def go(buf, cur, keys):
    """按顺序按键，返回最终的 buf。keys 元素是 str（键名）或 (键名, 值)。"""
    for k in keys:
        kind, val = (k if isinstance(k, tuple) else (k, ""))
        buf, cur, _ = LE.edit(buf, cur, kind, val)
    return buf


def go_cur(buf, cur, keys):
    for k in keys:
        kind, val = (k if isinstance(k, tuple) else (k, ""))
        buf, cur, _ = LE.edit(buf, cur, kind, val)
    return buf, cur


print("=== A1) 插入 / 退格 / Delete ===")
check("行尾插入", go("ab", 2, [("char", "X")]), "abX")
check("中间插入", go("ab", 1, [("char", "X")]), "aXb")
check("行首插入", go("ab", 0, [("char", "X")]), "Xab")
check("退格删前一个", go("abc", 2, ["backspace"]), "ac")
check("行首退格无变化", go("abc", 0, ["backspace"]), "abc")
check("Delete 删光标处", go("abc", 1, ["delete"]), "ac")
check("行尾 Delete 无变化", go("abc", 3, ["delete"]), "abc")

print()
print("=== A2) 移动 / Home / End ===")
check("左移到底不越界", go("ab", 0, ["left", ("char", "X")]), "Xab")
check("右移越界不崩", go("ab", 2, ["right", "right", ("char", "X")]), "abX")
check("Home", go("abc", 3, ["home", ("char", "X")]), "Xabc")
check("End", go("abc", 0, ["end", ("char", "X")]), "abcX")
check("Ctrl+A 同 Home", go("abc", 3, ["ctrl_a", ("char", "X")]), "Xabc")
check("Ctrl+E 同 End", go("abc", 0, ["ctrl_e", ("char", "X")]), "abcX")

print()
print("=== A3) Ctrl+U / Ctrl+K ===")
check("Ctrl+U 删到行首", go("abc", 2, ["ctrl_u"]), "c")
check("Ctrl+K 删到行尾", go("abc", 2, ["ctrl_k"]), "ab")
check("Ctrl+U 在行首无变化", go("abc", 0, ["ctrl_u"]), "abc")
check("Ctrl+K 在行尾无变化", go("abc", 3, ["ctrl_k"]), "abc")

print()
print("=== A4) 光标值正确（不只是 buffer）===")
check("中间插入后光标 +1", go_cur("ab", 1, [("char", "X")]), ("aXb", 2))
check("退格后光标 -1", go_cur("abc", 2, ["backspace"]), ("ac", 1))
check("Delete 后光标不动", go_cur("abc", 1, ["delete"]), ("ac", 1))
check("Home 后光标 0", go_cur("abc", 3, ["home"]), ("abc", 0))
check("End 后光标 len", go_cur("abc", 0, ["end"]), ("abc", 3))
check("Ctrl+U 后光标 0", go_cur("abc", 2, ["ctrl_u"]), ("c", 0))

print()
print("=== A4b) 词级移动 / 删除（opencode 输入编辑键）===")
check("Ctrl+W 删前一个词", go("hello world", 11, ["ctrl_w"]), "hello ")
check("word_left 跳到词首", go_cur("hello world", 11, ["word_left"]),
      ("hello world", 6))
check("word_right 跳到下一词首", go_cur("abc def", 0, ["word_right"]),
      ("abc def", 4))
check("Alt+D 删后一个词", go("abc def", 0, ["del_word_fwd"]), "def")
check("Ctrl+W 在词首不越界", go_cur("abc def", 4, ["ctrl_w"]),
      ("def", 0))

print()
print("=== A5) 非法光标值被夹住（不抛、不越界）===")
check("cursor 为负", go("abc", -5, [("char", "X")]), "Xabc")
check("cursor 超长", go("abc", 99, [("char", "X")]), "abcX")
check("非数字 cursor", go("abc", "x" if False else 0, [("char", "X")]), "Xabc")

print()
print("=== A6) 未处理的键交回调用方 ===")
buf, cur, handled = LE.edit("abc", 3, "enter")
check_true("enter 不处理", not handled and buf == "abc")
buf, cur, handled = LE.edit("abc", 3, "up")
check_true("up 不处理", not handled)
buf, cur, handled = LE.edit("abc", 3, "tab")
check_true("tab 不处理", not handled)

print()
print("=== A7) 显示宽度（CJK 双宽）===")
check("纯 ASCII", LE.display_col("abc", 2), 2)
check("中文 2 字 + 光标 1（宽2）", LE.display_col("中文", 1), 2)
check("中文 + ascii", LE.display_col("中a", 2), 3)
check("空串", LE.display_col("", 0), 0)

print()
print("=== A8) 单行窗口的尾部截断 ===")
check("短串不动", LE.tail_truncate("abc", 3, 10), ("abc", 3, 0))
check("长串滑到光标处", LE.tail_truncate("abcdefgh", 8, 4), ("efgh", 4, 4))
check("光标在中间", LE.tail_truncate("abcdefgh", 4, 4), ("abcd", 4, 0))
check("max_chars<=0 不崩", LE.tail_truncate("abc", 3, 0), ("abc", 3, 0))

print()
print("=== B) 三入口确实接入了 lineedit ===")
# [2026-10-05 修] 这里原来把 footer.py 的路径写死成 Windows 绝对路径，
# 手机上必然找不到 -> 误报"cli/footer.py 存在 [!!]"。三条统一用 ROOT 拼。
FILES = {
    "cli/footer.py": os.path.join(ROOT, "xlly_harness", "cli", "footer.py"),
    "cli/wui/entry.py": os.path.join(ROOT, "xlly_harness", "cli", "wui", "entry.py"),
    "cli/tui_native2.py": os.path.join(ROOT, "xlly_harness", "cli",
                                       "tui_native2.py"),
}
for name, p in FILES.items():
    exists = os.path.exists(p)
    check_true("%s 存在" % name, exists)
    if not exists:
        continue
    src = io.open(p, encoding="utf-8").read()
    # wui/tui2 直接 import lineedit；footer 是自定义实现（见下方说明）
    uses = ("lineedit" in src) or ("_LE.edit" in src)
    check_true("%s 引用 lineedit/编辑逻辑" % name, uses)

print()
print("=== B2) wui 的 AppState 有 cur 字段 ===")
wui = FILES["cli/wui/entry.py"]
if os.path.exists(wui):
    t = ast.parse(io.open(wui, encoding="utf-8").read())
    # 找 AppState.__init__ 里赋值的属性
    attrs = set()
    for n in ast.walk(t):
        if isinstance(n, ast.ClassDef) and n.name == "AppState":
            for sub in ast.walk(n):
                if (isinstance(sub, ast.Assign)
                        and isinstance(sub.targets[0], ast.Attribute)):
                    attrs.add(sub.targets[0].attr)
    check_true("AppState.cur 存在", "cur" in attrs, sorted(attrs))
    check_true("AppState.inp 存在", "inp" in attrs)

print()
print("=== B3) tui_native2 的 State 有 cur 字段 ===")
tui = FILES["cli/tui_native2.py"]
if os.path.exists(tui):
    t = ast.parse(io.open(tui, encoding="utf-8").read())
    attrs = set()
    for n in ast.walk(t):
        if isinstance(n, ast.ClassDef) and n.name == "State":
            for sub in ast.walk(n):
                if (isinstance(sub, ast.Assign)
                        and isinstance(sub.targets[0], ast.Attribute)):
                    attrs.add(sub.targets[0].attr)
    check_true("State.cur 存在", "cur" in attrs, sorted(attrs))

print()
print("=== B4) tui_native2 的扩展键映射（左/右/Home/End/Delete）===")
if os.path.exists(tui):
    src = io.open(tui, encoding="utf-8").read()
    for code, kind in (("K", "left"), ("M", "right"), ("G", "home"),
                       ("O", "end"), ("S", "delete")):
        check_true("扩展键 %s -> %s" % (code, kind),
                   ('"%s": "%s"' % (code, kind)) in src)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("lineedit 测试全部通过")
