# -*- coding: utf-8 -*-
"""``cli/ui_toolmap.py`` 独立单测（R136.96 下沉模块，此前只靠 ui_spec 旧测试兜底）。

ui_toolmap 只有 140 行、零依赖，是「工具名 -> 颜色角色」的唯一事实源；
TUI 图标域、CLI 中文标签、颜色都从它派生。本文件钉住四件事：

  M1 结构    映射表形态合法（分组 = (键元组, 角色)），角色全部落在 10 个 tool.* 域内；
  M2 兜底    未知 / 空 / 非 str 一律 text.dim，且不会崩；
  M3 顺序    前缀优先匹配的既有语义不被改坏（self_ / read_ / spawn_ 等竞争）；
  M4 完备    以 tui_icons.TOOL_ICONS 的 604 条显式映射为「已知工具全集」，
             每个工具都必须有 tool.* 角色（0 个落到 text.dim）；
  M5 唯一    完全重复键 / 被更早宽前缀遮蔽的键，走「带清单的棘轮」：
             只许变少，不许新增（发现即判红并打印文件位置式清单）；
  M6 契约    ui_spec 重导出的必须是同一批对象。

注意：本轮只做本模块单测，不改映射内容（另一条线在做图标重复/选中不变色的
统计）；映射表里已知的重复与遮蔽只在 M5 打印现状，不判失败。

运行：cd xlly-harness && python tests/ui_toolmap_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.cli import tui_icons as TI          # noqa: E402
from xlly_harness.cli import toolstyle as TS         # noqa: E402
from xlly_harness.cli import ui_spec as U            # noqa: E402
from xlly_harness.cli import ui_toolmap as M         # noqa: E402

FAILS = []

#: 已知的「同一键出现在多个分组」。棘轮：只许变少（修掉一条就删一条）。
KNOWN_DUP_KEYS = {"emit_plan", "download_file", "create_session", "switch_session"}
#: 已知的「声明角色被更早的宽前缀抢走」(emit_plan 同时属于重复键)。
KNOWN_INEFFECTIVE = {"emit_plan", "list_presets", "smb_get", "smb_put",
                     "record_save_skill", "restart_safely", "memory_layers",
                     "pdf_ask"}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def note(msg):
    print("    [记录] " + msg)


def first_match(name):
    """按映射表顺序做一次独立的首匹配（不复用 tool_role 的循环）。"""
    n = str(name or "")
    for keys, role in M._tool_role_table():
        for k in keys:
            if n == k or n.startswith(k):
                return role
    return "text.dim"


def all_keys():
    return [(k, role) for keys, role in M._tool_role_table() for k in keys]


# ── M1 结构与角色域 ────────────────────────────────────────────────────
def m1_structure():
    print("M1 映射表结构：分组形态 / 角色全在 10 个 tool.* 域内")
    table = M._tool_role_table()
    check("返回 tuple（可被外部当只读表使用）", isinstance(table, tuple))
    bad = [(i, type(item)) for i, item in enumerate(table)
           if not (isinstance(item, tuple) and len(item) == 2
                   and isinstance(item[0], (tuple, list))
                   and isinstance(item[1], str))]
    check("每组都是 (键序列, 角色字符串)", not bad, bad[:4])

    keys = all_keys()
    check("键非空且都是 str", keys and all(isinstance(k, str) and k for k, _ in keys))

    roles = {r for _, r in keys}
    canon = set(TS._ROLE_META)
    check("角色集与 toolstyle._ROLE_META 完全一致", roles == canon,
          sorted(roles ^ canon))
    check("角色集与 tui_icons.DOMAIN_GLYPHS 完全一致",
          roles == set(TI.DOMAIN_GLYPHS), sorted(roles ^ set(TI.DOMAIN_GLYPHS)))
    check("所有角色都以 tool. 开头", all(r.startswith("tool.") for r in roles))

    print("    分组 %d / 键 %d / 唯一键 %d / 角色 %d"
          % (len(table), len(keys), len({k for k, _ in keys}), len(roles)))


# ── M2 未知兜底 ────────────────────────────────────────────────────────
def m2_fallback():
    print("M2 未知工具兜底：text.dim，且不抛异常")
    for bad in ("", None, "no_such_tool", "RUN_SHELL", "list", 123, object()):
        r = M.tool_role(bad)
        check("tool_role(%r) -> text.dim" % (bad,), r == "text.dim", r)
    check("兜底角色不是 tool.* 域",
          not M.tool_role("no_such_tool").startswith("tool."))


# ── M3 顺序敏感（前缀竞争）─────────────────────────────────────────────
def m3_order():
    print("M3 首匹配语义：宽前缀不得吃掉更具体的既有分类")
    cases = (
        # 「写入修改」组在「配置调度」组之前，否则 self_ 会吃掉这两个
        ("self_write_file", "tool.write"),
        ("self_edit_file", "tool.write"),
        ("read_file", "tool.read"),
        ("read_symbol", "tool.read"),
        ("read_lines", "tool.read"),
        ("run_shell", "tool.cmd"),
        ("run_shell_bg", "tool.cmd"),
        ("verify_change", "tool.cmd"),
        ("spawn_subagent", "tool.agent"),
        ("spawn_agent", "tool.agent"),
        ("team_task_list", "tool.agent"),
        ("set_config", "tool.config"),
        ("get_config", "tool.config"),
        ("download_url", "tool.net"),
        ("open_url", "tool.net"),
        ("styled_output", "tool.render"),
        ("render", "tool.render"),
        ("data_table", "tool.render"),
    )
    bad = [(n, M.tool_role(n), want) for n, want in cases
           if M.tool_role(n) != want]
    check("18 个顺序敏感样本全部命中预期角色", not bad, bad[:6])

    check("完全相同才命中（大小写敏感）", M.tool_role("RUN_SHELL") == "text.dim")
    check("前缀必须完整（'list' 不命中 'list_'）",
          M.tool_role("list") == "text.dim" and M.tool_role("list_") == "tool.env")


# ── M4 完备性：对全部已知工具 ──────────────────────────────────────────
def m4_coverage():
    print("M4 完备性：604 个已知工具都要有 tool.* 角色")
    names = sorted(TI.TOOL_ICONS)
    check("工具全集非空（tui_icons.TOOL_ICONS）", len(names) > 500, len(names))
    uncls = [n for n in names if not M.tool_role(n).startswith("tool.")]
    check("没有工具落到 text.dim", not uncls, uncls[:10])
    print("    覆盖 %d/%d" % (len(names) - len(uncls), len(names)))

    # 每个工具的角色都必须由独立首匹配复算一致（防 tool_role 内部逻辑漂移）
    mismatch = [(n, M.tool_role(n), first_match(n)) for n in names
                if M.tool_role(n) != first_match(n)]
    check("tool_role 与独立首匹配复算一致", not mismatch, mismatch[:5])

    # 幂等：连续两次调用结果稳定（表是纯数据，不允许有隐藏状态）
    twice = [n for n in names[:200] if M.tool_role(n) != M.tool_role(n)]
    check("同一输入重复调用结果稳定", not twice, twice[:5])


# ── M5 唯一性棘轮 ──────────────────────────────────────────────────────
def m5_uniqueness():
    print("M5 唯一性棘轮：重复键 / 被遮蔽键只许减少")
    table = M._tool_role_table()

    seen, dups = {}, set()
    for gi, (keys, _role) in enumerate(table):
        for k in keys:
            if k in seen:
                dups.add(k)
            else:
                seen[k] = gi

    def ineffective():
        out = {}
        for gi, (keys, role) in enumerate(table):
            for k in keys:
                actual = first_match(k)
                if actual != role:
                    out[k] = (role, actual)
        return out

    ineff = ineffective()

    new_dups = sorted(dups - KNOWN_DUP_KEYS)
    new_ineff = sorted(set(ineff) - KNOWN_INEFFECTIVE)
    check("没有新增重复键", not new_dups, new_dups)
    check("没有新增被遮蔽键", not new_ineff,
          [(k, ineff[k]) for k in new_ineff])

    for k in sorted(dups):
        roles = [r for keys, r in table if k in keys]
        print("    [记录] 重复键 %-18s %s -> 生效 %s"
              % (k, roles, M.tool_role(k)))
    for k in sorted(ineff):
        print("    [记录] 被遮蔽 %-18s 声明 %s -> 生效 %s"
              % (k, ineff[k][0], ineff[k][1]))

    # 首匹配结果必须是角色域内的合法值（不允许把 text.dim 写进表里）
    illegal = sorted({r for _, r in all_keys()} - set(TS._ROLE_META))
    check("表内角色全部合法", not illegal, illegal)


# ── M6 分包契约 ────────────────────────────────────────────────────────
def m6_reexport():
    print("M6 ui_spec 重导出契约：同对象而非复制实现")
    check("tool_role 是同一对象", U.tool_role is M.tool_role)
    check("_tool_role_table 是同一对象", U._tool_role_table is M._tool_role_table)
    check("ui_spec.tool_role 行为一致",
          U.tool_role("run_shell") == M.tool_role("run_shell") == "tool.cmd")


def main():
    for fn in (m1_structure, m2_fallback, m3_order, m4_coverage,
               m5_uniqueness, m6_reexport):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("ui_toolmap 单测全部通过（结构/兜底/顺序/完备/唯一/重导出）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
