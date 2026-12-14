#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事件覆盖闸门：后端发的每一种事件，四个入口都必须有渲染分支。

为什么要这个测试
----------------
2026-10-05 实测发现：后端共发 17 种事件，而四个 CLI 入口各自只处理一部分，
且**没有任何机制阻止新增事件被静默丢弃**：

    6 种事件此前无人处理：budget / compact / hotload / steer /
                          tools_planned / warning
    其中 warning（思考闸门、步数闸门告警）与 budget（超预算提醒）
    用户完全看不到 —— 不报错、只是缺，正是本项目的主要故障形态。

`agent/loop.py:358` 当时甚至写了注释承认这点：
    "前端（cli/turn_render.py）目前没有 warning 的渲染分支，只发 warning
     用户当场看不到。这里补一条 note 保证可见；等前端加上分支后可撤。"

本测试把"后端事件清单"作为**唯一事实源**（从 loop.py 的 _emit 提取），
要求四方全覆盖。以后后端加了新事件而前端没跟，这个测试会红。

覆盖的四个入口：
    repl   -> cli/turn_render.py 的 _print_event_inner（行式 CLI 主渲染）
    fcli   -> cli/fcli.py 的 _on_event
    wui    -> cli/wui/entry.py 的 apply_event
    tui2   -> cli/tui_native2.py 的 _handle_event
"""
import ast
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402
PKG = os.path.join(ROOT, "xlly_harness")

fails = []


def check(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


def backend_events() -> set:
    """从 agent/loop.py 等提取后端实际发出的事件名。"""
    out = set()
    for rel, pats in (
        ("agent/loop.py", (r'_emit\(\s*\w+\s*,\s*"([a-z_]+)"',)),
        ("server/routes_chat.py", (r'_sse_frame\(\s*"([a-z_]+)"',
                                   r'buffer\.push\(\s*"([a-z_]+)"')),
    ):
        p = os.path.join(PKG, rel)
        if not os.path.exists(p):
            continue
        src = io.open(p, encoding="utf-8").read()
        for pat in pats:
            out |= set(re.findall(pat, src))
    # reasoning/content 是三元式里发的（loop.py: `"reasoning" if kind == ...`）
    loop = os.path.join(PKG, "agent/loop.py")
    if os.path.exists(loop):
        s = io.open(loop, encoding="utf-8").read()
        if '"reasoning" if' in s or "'reasoning' if" in s:
            out |= {"reasoning", "content"}
    # [2026-10-20 0.35] 两条只能人工维护：
    #  - final 已由 routes_chat.py 的 buffer.push 提取到，这里兜底防提取失效；
    #  - ask_user 由 server hook 以动态 event_type 推入（`buffer.push(event_type)`），
    #    静态提取拿不到字面量，但它是「用户必须能回答」的关键事件，必须常驻闸门。
    out |= {"final", "ask_user"}
    return out


def func_strings(rel, funcs) -> set:
    """某文件（或文件列表）里出现的字符串常量。

    `funcs=None` 表示"扫整个文件的所有字符串"——TUI v2 已经拆成
    tui_loop / tui_events / tui_server 等多个模块，事件名散落在各文件，
    不能再只看 tui_loop.apply_event。
    """
    rels = rel if isinstance(rel, (list, tuple)) else [rel]
    out = set()
    for r in rels:
        p = os.path.join(PKG, r)
        if not os.path.exists(p):
            continue
        t = ast.parse(io.open(p, encoding="utf-8").read())
        if funcs is None:
            for n in ast.walk(t):
                if isinstance(n, ast.Constant) and isinstance(n.value, str):
                    out.add(n.value)
            continue
        for n in ast.walk(t):
            if isinstance(n, ast.FunctionDef) and n.name in funcs:
                for s in ast.walk(n):
                    if isinstance(s, ast.Constant) and isinstance(s.value, str):
                        out.add(s.value)
    return out


DISPATCH = {
    "repl(turn_render)": ("cli/turn_render.py",
                          {"_print_event_inner", "_print_event"}),
    "fcli": ("cli/fcli.py", {"_on_event"}),
    "wui": ("cli/wui/entry.py", {"apply_event"}),
    "tui_native2": ("cli/tui_native2.py", {"_handle_event"}),
    # [2026-10-20 0.35] 真正在跑的 TUI v2 之前**没进闸门**，所以上面四个入口全绿
    # 而 tui_loop.apply_event 悄悄漏掉 final/hotload/step 也没人发现。
    "tui_v2": (("cli/tui_loop.py", "cli/tui_events.py", "cli/tui_server.py",
                "cli/tui_goal.py", "cli/tui_mouse.py", "cli/tui_view.py",
                "cli/tui_status.py", "cli/tui_settings.py"), None),
}

# 控制标记：没有用户可见语义，允许没有渲染分支（不是「静默丢弃」）。
IGNORE = {"start"}

# 必须全覆盖的入口（对外宣称的正式界面）。
PRIMARY = {"repl(turn_render)", "tui_v2"}

# 遗留入口暂不强制的事件：两个都是**已知功能缺口**，先只要求「不是完全无人处理」，
# 每次跑测试把缺口打印出来（不假装已覆盖），补齐后再从这里删掉：
#   final    —— 本轮无正文时没有兜底，界面可能空白结束
#   ask_user —— 提问/权限确认收不到，用户无法回答，回合只能空等超时（P4 补齐）
OPTIONAL_LEGACY = {"final", "ask_user"}

print("=== 后端事件清单（唯一事实源）===")
be = backend_events()
check("后端事件数 >= 15（预期约 17）", len(be) >= 15, "实际 %d" % len(be))
print("    %s" % ", ".join(sorted(be)))

print()
print("=== 入口事件覆盖（主入口全覆盖，遗留入口只要求非完全丢弃）===")
covered = {}
for tag, (rel, funcs) in DISPATCH.items():
    names = func_strings(rel, funcs)
    covered[tag] = names
    required = (be - IGNORE) if tag in PRIMARY else (be - IGNORE - OPTIONAL_LEGACY)
    miss = sorted(e for e in required if e not in names)
    check("%s 覆盖 %d/%d" % (tag, len(required) - len(miss), len(required)),
          not miss, ("缺: %s" % ", ".join(miss)) if miss else "")
    soft = sorted(e for e in (be - IGNORE) if e not in names and e not in required)
    if soft:
        print("      [i] %s 暂未覆盖（遗留入口，已登记待补）：%s"
              % (tag, ", ".join(soft)))

print()
print("=== 关键事件必须至少有一个入口渲染（防静默丢弃）===")
CRITICAL = ["warning", "budget", "error", "content", "reasoning",
            "tool_call", "tool_result", "usage", "compact", "steer"]
for ev in CRITICAL:
    if ev not in be:
        continue
    who = [t for t in DISPATCH if ev in covered[t]]
    check("后端发的 %-14s 有人处理" % ev, bool(who), ",".join(who))

print()
print("=== 交叉校验：后端发的事件都在清单里 ===")
# [2026-10-28] 排除 IGNORE：控制标记 `start` 本来就被允许"没有渲染分支"，
# 上面的逐入口检查已按 be-IGNORE 计算，只有这句仍对全量 be 判，导致
# start 永远被报"无人处理"，把 IGNORE 的设计意图架空了。
unknown = sorted(e for e in (be - IGNORE) if e not in
                 set(list(covered.values())[0]) and
                 not any(e in covered[t] for t in DISPATCH))
check("没有完全无人处理的事件", not unknown,
      ("无人处理: %s" % ", ".join(unknown)) if unknown else "")

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("事件覆盖闸门通过：后端 %d 种事件，%d 个入口（主入口全覆盖）"
      % (len(be), len(DISPATCH)))
