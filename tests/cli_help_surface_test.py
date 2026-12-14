# -*- coding: utf-8 -*-
"""交互式 /help 里的「命令行子命令」段：与真实命令面同步、且不污染补全清单。

[2026-10-20 新增] 背景
`xlly run / sessions / switch / version / help` 已经可用，但用户敲 `/help`
看不到它们（命令面在交互界面里等于不存在）。本套件钉住：
  1. `help_text.visible()`（/help 的唯一渲染源）里有这一段，且五个子命令都在；
  2. 每一条都和 `cli/entry.py:COMMANDS` 对得上（单一事实源，防止以后加了命令忘了补）；
  3. 这一段**不能**带行首 `/xxx`，否则会被 completion 当成斜杠命令、污染 Tab 补全；
  4. `/help` 真实渲染路径（slash_commands）确实把它打出来了。
离线、不启动后端、不调模型。运行：python tests/cli_help_surface_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import completion as CP  # noqa: E402
from xlly_harness.cli import entry as EN  # noqa: E402
from xlly_harness.cli import help_text as HT  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def t1_section_present():
    print("\n[T1] visible()：命令行子命令段存在且要点齐全")
    v = HT.visible()
    check("有段落标题", "命令行子命令" in v)
    check("有 xlly run 用法", "xlly run -p" in v)
    check("有 --json / --jsonl", "--json" in v and "--jsonl" in v)
    check("有 --resume 语义", "--resume" in v and "最近会话" in v)
    check("有 --session 语义", "--session" in v and "不存在则建" in v)
    check("有 sessions / switch", "xlly sessions" in v and "xlly switch" in v)
    check("有 version / help", "xlly version" in v and "xlly help" in v)
    check("有退出码契约", "退出码" in v and "130" in v)


def t2_sync_with_entry_commands():
    print("\n[T2] 与 entry.COMMANDS 同步（加命令忘补 help 会红）")
    v = HT.visible()
    names = [n for n, _d in EN.COMMANDS]
    check("entry 至少 5 个子命令", len(names) >= 5, names)
    for n in names:
        check("help 里写了 xlly %s" % n, ("xlly %s" % n) in v)


def t3_no_slash_pollution():
    print("\n[T3] 不污染斜杠补全清单")
    cmds = CP.commands()
    # 只检查「本段新引入」的解析污染：/xlly、/run 都不是合法斜杠命令。
    # （/sessions、/switch 是既有的交互式斜杠命令，本来就该在清单里，
    #   不能拿它们当本段污染的判据 —— 这是本条断言之前的误判。）
    parsed = [c for c in cmds if c in ("/xlly", "/run")]
    check("没有把 xlly 子命令解析成新 /命令", not parsed, parsed)
    # 新增行不能是行首 /xxx（那是 completion 的唯一识别方式）
    added = [ln for ln in HT.HELP.splitlines()
             if ln.lstrip().startswith("xlly ")]
    check("新段每条都带缩进/前缀，不以 / 开头",
          all(not ln.lstrip().startswith("/") for ln in added))
    check("确实找到了新段的行", bool(added), len(added))


def t4_real_render():
    print("\n[T4] /help 真实渲染路径也包含该段")
    from xlly_harness.cli import slash_commands as SC
    out = SC.run_command_capture(None, "/help")
    check("渲染结果含段落标题", "命令行子命令" in out)
    check("渲染结果含 xlly run -p", "xlly run -p" in out)
    check("渲染结果没漏出 # 注释行", "# [2026-10-20]" not in out)


if __name__ == "__main__":
    t1_section_present()
    t2_sync_with_entry_commands()
    t3_no_slash_pollution()
    t4_real_render()

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("交互式 /help 的命令行子命令段测试全部通过")
    sys.exit(0)
