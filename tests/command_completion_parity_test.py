# -*- coding: utf-8 -*-
"""补全表 == 分派面：双向差集必须为空。

为什么需要
----------
`/locale` 藏在 `_slash_i18n_cmd` 的 `op not in ("/language", "/locale")` 条件里：
分派**接受**它，`help_text.HELP` 却从未登记 → 运行期 Tab 补全少一条、`/help`
清单里也看不到。这类"只改了一边"的缺口不会自己变红：`cli_command_registry_test`
只查 A→B（补全里的每条都要有分派实现），查不出 B→A（分派接受的命令没进补全）。

本测试双向都查：
  A = `completion.load_commands()` 的命令名集合（补全与命令面板的事实源）
  B = 分派面里**比较上下文**的命令字面量集合
      （`op == "/x"` / `op in (...)` / `op not in (...)` 的字符串操作数）

为什么 B 只取比较上下文：提示文案里也会出现 `"/help"` 这类字面量，
全量扫字符串会把"提示"误当成"接受点"；比较上下文才是命令真正被接受的地方。

口径边界（与 `cli_command_registry_test` 一致）：字面量级、不解析控制流。
若将来分派改成 dict 表驱动，A 侧命令在 B 里会整体缺席 → 本测试变红暴露，
不会静默放过。
"""
import ast
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

CLI = os.path.join(ROOT, "xlly_harness", "cli")
SLASH = os.path.join(CLI, "slash")
_FAILS = []

#: 只认"整串就是一个命令名"的字面量（`/goal reset` 这类带参数的用法不算）
_CMD_RE = re.compile(r"^/[A-Za-z0-9_!-]+$")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        _FAILS.append(name)


def _dispatch_files():
    """`_slash` 可达的全部分派文件：主分派 + 域处理器 + 旧兜底。"""
    files = [os.path.join(CLI, "slash_commands.py"),   # _slash 主链
             os.path.join(CLI, "cmd_impl.py")]         # _try_commands_module 兜底
    if os.path.isdir(SLASH):
        files += [os.path.join(SLASH, f) for f in sorted(os.listdir(SLASH))
                  if f.endswith(".py")]
    return files


def _compare_strings(path):
    """文件里出现在比较上下文中的字符串常量（命令接受点的来源）。"""
    tree = ast.parse(io.open(path, encoding="utf-8").read())
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        for side in [node.left] + list(node.comparators):
            if isinstance(side, ast.Constant) and isinstance(side.value, str):
                out.add(side.value)
            elif isinstance(side, (ast.Tuple, ast.List, ast.Set)):
                for el in side.elts:
                    if isinstance(el, ast.Constant) and isinstance(el.value, str):
                        out.add(el.value)
    return out


def dispatch_surface():
    """分派面实际接受的命令名集合。"""
    raw = set()
    for p in _dispatch_files():
        raw |= _compare_strings(p)
    return {s for s in raw if _CMD_RE.match(s)}


def main():
    from xlly_harness.cli import completion
    print("[T] 补全表 == 分派面（双向）")
    cmds, _desc = completion.load_commands()
    a_set = set(cmds)
    b_set = dispatch_surface()
    check("补全表非空", len(a_set) > 40, len(a_set))
    check("分派面非空", len(b_set) > 40, len(b_set))

    only_dispatch = sorted(b_set - a_set)      # 分派接受、补全没登记
    only_completion = sorted(a_set - b_set)    # 补全登记、分派不接受
    check("分派接受但补全未登记（B-A 为空）", not only_dispatch, only_dispatch)
    check("补全登记但分派不接受（A-B 为空）", not only_completion, only_completion)
    check("集合 A 与 B 完全相等", a_set == b_set,
          "A=%d B=%d 仅B有=%s 仅A有=%s"
          % (len(a_set), len(b_set), only_dispatch, only_completion))
    print("      A=%d 条 ｜ B=%d 条" % (len(a_set), len(b_set)))

    print("-" * 46)
    if _FAILS:
        print("[!!] 失败 %d 项：%s" % (len(_FAILS), " / ".join(_FAILS)))
        return 1
    print("补全表与分派面一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
