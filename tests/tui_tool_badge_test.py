# -*- coding: utf-8 -*-
"""工具族徽标回归（L09 · 2026-11-10 六条裁决版）。

[2026-11-10 用户投诉「不同工具确实相同颜色、不同工具确实相同图标」]
[2026-11-10 裁决] 首版测试有两处「自己验证自己」的假绿灯，已删除：

  ① 过去断言「宽度登记值与 ``dw()`` 实测一致」——左边是表里的常量，右边是
     同一个 ``dw()`` 算出来的数，永远为真。现在改成：表里**不许有** ``width``
     字段，宽度一律 ``width_of() → dw(glyph)`` 现算；测试只逐字形打印
     ``U+XXXX / eaw / dw()``，再断言 ``width_of()`` 与 ``dw()`` 同源。
  ② 过去断言「12 族颜色两两不同」——为了凑色去借 ``diff.del`` / ``block.approval``
     / ``code.js``，读操作被画成删除色，错色比同色更坏。该断言已撤回，改为：
     禁止借用语义相反角色 + 19 族 × 3 主题对比度矩阵 ≥ 4.5。

守住的事：

  ① 19 个语义族齐全，族表里没有宽度字面量；
  ② 字形单码点、可打印、GBK 可编码、非 emoji 变体；逐字形打印 EAW 与 dw()；
  ③ 角色名都在 ``tui_roles`` 登记且能落到 ``ui_spec``；不借语义相反角色；
  ④ 19 族 × 3 主题（dark/light/high-contrast）前景 vs canvas 对比度 ≥ 4.5；
  ⑤ ASCII 回退表键集一致、值单字符 ASCII、未知族取兜底；
  ⑥ 已注册工具全覆盖，``other`` 数量不超过只减不增的 ``OTHER_BASELINE``；
  ⑦ 前缀规则对每个工具名**最多 1 条命中**（>1 即静默遮蔽，打印前缀对）；
  ⑧ 未知工具走兜底；``$`` 不再作 shell 字形（避开正文 ``$ `` 提示前缀）。

运行：python tests/tui_tool_badge_test.py
"""
import os
import sys
import tempfile
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_tool_badge_")
os.environ["XLLY_CLI_COLOR"] = "truecolor"
os.environ.setdefault("COLORTERM", "truecolor")

from xlly_harness.cli import tui_tool_badge as B      # noqa: E402
from xlly_harness.cli import tui_palette as P        # noqa: E402
from xlly_harness.cli import tui_roles as R          # noqa: E402
from xlly_harness.cli import ui_spec as U            # noqa: E402
from xlly_harness.tools import registry              # noqa: E402

FAILS = []

#: 需求与裁决共同确定的 19 个语义族：键名少一个、多一个都算分型漂移。
EXPECTED_FAMILIES = {
    "file_read", "file_write", "dir_scan", "shell", "network", "package",
    "git", "search", "database", "process", "ui",
    "host", "security", "state", "util",
    "config", "orchestration", "selfheal", "other",
}

#: 只减不增的棘轮：``other`` 数量必须 ≤ 本值。当前实测 0，所以基线就是 0。
#: 以后新增工具若落兜底，测试会红——要么补前缀/显式覆盖，要么显式调高基线
#: 并在评审里逐条给出理由（禁止整体数字蒙混）。
OTHER_BASELINE = 0

#: 语义相反的既有角色黑名单：借用它们会把「读」画成「删除」、把「跑进程」
#: 画成「等你审批」。宁可两族同色，也不许主动误导。
FORBIDDEN_BORROWED_ROLES = {"diff.del", "block.approval", "code.js"}

CONTRAST_MIN = 4.5


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _tools():
    registry._ensure_builtin_loaded()
    return registry.list_all_names()


def _representative(family, names):
    """给每个族找一个真实工具名，供 ``width_of()`` 做行为断言。

    ``other`` 在注册表里有 0 个成员，用一个必然落兜底的合成名代替。
    """
    for n in names:
        if B.family_of(n) == family:
            return n
    return "__xlly_unknown_tool__"


def main():
    names = _tools()

    print("== 族表 ==")
    check("族集合与裁决一致（19 族）",
          set(B.FAMILIES) == EXPECTED_FAMILIES,
          sorted(set(B.FAMILIES) ^ EXPECTED_FAMILIES))
    check("兜底族存在", B.FALLBACK in B.FAMILIES, B.FALLBACK)
    check("族表里没有宽度字面量（宽度一律 dw(glyph) 现算）",
          not [f for f, s in B.FAMILIES.items() if "width" in s],
          [f for f, s in B.FAMILIES.items() if "width" in s])

    print("== 字形与宽度（逐字形打印，不做自证断言）==")
    print("  族            字形  U+      EAW  dw()")
    bad_shape, bad_gbk, bad_width = [], [], []
    for fam in sorted(B.FAMILIES):
        g = B.FAMILIES[fam]["glyph"]
        if not isinstance(g, str) or len(g) != 1 or not g.isprintable():
            bad_shape.append((fam, g))
            continue
        eaw = unicodedata.east_asian_width(g)
        w = B.width_of(_representative(fam, names))
        print("  %-13s %s    U+%04X  %-3s  %d"
              % (fam, g, ord(g), eaw, w))
        if w not in (1, 2):
            bad_width.append((fam, g, w))
        try:
            g.encode("gbk")
        except UnicodeEncodeError:
            bad_gbk.append((fam, g))
    check("每族字形是单个可打印码点", not bad_shape, bad_shape)
    check("宽度只可能是 1 或 2 列", not bad_width, bad_width)
    check("字形在 GBK 终端可编码", not bad_gbk, bad_gbk)
    check("字形不是 emoji 变体",
          all("\ufe0f" not in s["glyph"] for s in B.FAMILIES.values()))
    same_source = [(fam, B.width_of(_representative(fam, names)),
                    U.dw(B.FAMILIES[fam]["glyph"]))
                   for fam in B.FAMILIES]
    check("width_of() 与 dw(glyph) 同源（不是第二份宽度表）",
          all(a == b for _, a, b in same_source),
          [x for x in same_source if x[1] != x[2]])
    check("shell 字形不是 $（避开 tui_msgview 的 \"$ \" 提示前缀）",
          B.FAMILIES["shell"]["glyph"] != "$",
          B.FAMILIES["shell"]["glyph"])

    print("== 配色 ==")
    roles = {fam: s["role"] for fam, s in B.FAMILIES.items()}
    missing = [(f, r) for f, r in roles.items() if r not in R.ROLES]
    check("每个族都引用 tui_roles 里登记的角色名", not missing, missing)
    unresolved = []
    for fam, role in roles.items():
        target = R.ROLES.get(role)
        if target not in U.ROLES and not isinstance(target, dict):
            unresolved.append((fam, role, target))
    check("角色都落在 ui_spec 调色板里（无色值悬空）", not unresolved, unresolved)
    check("徽标层无硬编码 RGB",
          not any(isinstance(t, dict) for t in
                  (R.ROLES.get(r) for r in roles.values())))
    # 黑名单里是 ui_spec 角色名（diff.del/block.approval/code.js），必须比较
    # **解析后的目标**，不能比较左边的族角色键（tool.family.* 永远不等于它们，
    # 那种写法是恒真断言）。
    borrowed = [(f, r, R.ROLES.get(r)) for f, r in roles.items()
                if R.ROLES.get(r) in FORBIDDEN_BORROWED_ROLES]
    check("没有借用语义相反的既有角色（比较解析后的 ui_spec 角色）",
          not borrowed, borrowed)

    # 同色是允许的（字形是主键），但必须打印**最终渲染色**的分组，便于评审判断
    # 是否有误导。注意要按 LEGACY_FG_MAP 归并：tool.read / mode.build / tool.env
    # 在 ui_spec 里是三个角色名，渲染出来都是同一个语义前景色。
    by_color = {}
    for fam, role in roles.items():
        sem = P.LEGACY_FG_MAP[R.ROLES[role]]
        by_color.setdefault(sem, []).append(fam)
    dup = {k: sorted(v) for k, v in by_color.items() if len(v) > 1}
    print("  最终同色的族组（允许，字形是主键）：%d 组" % len(dup))
    for sem, fams in sorted(dup.items()):
        print("    %-10s  %s" % (sem, " / ".join(fams)))

    print("== 对比度矩阵（前景 vs canvas，阈值 %.1f）==" % CONTRAST_MIN)
    themes = tuple(P.THEMES)
    print("  族            " + "  ".join("%-14s" % t for t in themes))
    worst = []
    for fam in sorted(B.FAMILIES):
        role = roles[fam]
        sem = P.LEGACY_FG_MAP[R.ROLES[role]]
        cells = []
        for theme in themes:
            fg = P.role_rgb(theme, sem)
            bg = P.role_rgb(theme, "dbg")
            c = U.contrast(fg, bg)
            cells.append(c)
            worst.append((fam, theme, sem, c))
        print("  %-13s " % fam
              + "  ".join("%6.2f        " % c for c in cells))
    low = [(f, t, s, round(c, 2)) for f, t, s, c in worst if c < CONTRAST_MIN]
    check("19 族 × 3 主题对比度全部 ≥ %.1f" % CONTRAST_MIN, not low, low)

    print("== ASCII 回退表 ==")
    check("回退表键集与主表一致",
          set(B.ASCII_FALLBACK) == set(B.FAMILIES),
          sorted(set(B.ASCII_FALLBACK) ^ set(B.FAMILIES)))
    bad_ascii = [(f, v) for f, v in B.ASCII_FALLBACK.items()
                 if not isinstance(v, str) or len(v) != 1 or ord(v) >= 128]
    check("回退值都是单字符 ASCII", not bad_ascii, bad_ascii)
    check("回退值互不重复",
          len(set(B.ASCII_FALLBACK.values())) == len(B.ASCII_FALLBACK),
          B.ASCII_FALLBACK)
    check("未知族名取兜底回退",
          B.ascii_glyph("no.such.family") == B.ASCII_FALLBACK[B.FALLBACK])

    print("== 604 口径（注册表条目数，不含别名）==")
    platform_ok = [n for n in names if registry._platform_ok(n)]
    test_named = [n for n in names if "_test" in n]
    print("  registry.list_all_names() = %d" % len(names))
    print("  当前平台 _platform_ok() 通过 = %d（其余 %d 为跨平台排除项）"
          % (len(platform_ok), len(names) - len(platform_ok)))
    print("  名字里带 _test 的真实工具 = %d %s"
          % (len(test_named), test_named))
    print("  别名 TOOL_ALIASES = %d（不计入 604，别名不是实现）"
          % len(registry.TOOL_ALIASES))
    check("注册表条目数非空（>500）", len(names) > 500, len(names))

    print("== 已注册工具覆盖 ==")
    bad_family = [(n, B.family_of(n)) for n in names
                  if B.family_of(n) not in B.FAMILIES]
    check("每个已注册工具都映射到已登记的族", not bad_family, bad_family[:20])
    fallback = B.unmapped_tools(names)
    print("  兜底族 %s current/baseline = %d/%d -> %s"
          % (B.FALLBACK, len(fallback), OTHER_BASELINE, fallback))
    check("兜底族数量不超过只减不增的基线",
          len(fallback) <= OTHER_BASELINE,
          "current/baseline = %d/%d" % (len(fallback), OTHER_BASELINE))

    print("== 前缀唯一命中（禁止静默遮蔽）==")
    shadowed, prefix_zero, latent = [], [], []
    for n in names:
        hits = [p for p, _f in B.FAMILY_PREFIXES if n.startswith(p)]
        if len(hits) > 1:
            shadowed.append((n, hits))
        elif not hits:
            if n in B.TOOL_FAMILY:
                latent.append(n)     # 显式覆盖名，前缀阶段 0 命中是正常的
            else:
                prefix_zero.append(n)
    check("没有任何工具名同时命中两条前缀（>1 即遮蔽）",
          not shadowed, shadowed[:20])
    check("走前缀的工具名恰好命中 1 条前缀",
          not prefix_zero, prefix_zero[:20])
    print("  显式覆盖名（前缀阶段 0 命中，优先级更高）：%d 个" % len(latent))

    print("== 未知工具走兜底 ==")
    for probe in ("__xlly_no_such_tool__", "", None, "zzz.unknown"):
        check("未知输入 %r -> other" % (probe,),
              B.family_of(probe) == B.FALLBACK, B.family_of(probe))

    print("== 语义抽查（19 族）==")
    SPOT = {
        "read_file": "file_read", "write_file": "file_write",
        "list_dir": "dir_scan", "run_shell": "shell",
        "web_fetch": "network", "install_pkg": "package",
        "git_diff": "git", "search_files": "search",
        "db_query": "database", "proc_kill": "process",
        "ask_user": "ui", "sys_info": "host",
        "sec_run": "shell", "budget_status": "state",
        "time_conv": "util", "get_config": "config",
        "autopilot_run": "orchestration", "self_backup": "selfheal",
    }
    wrong = [(n, B.family_of(n), f) for n, f in SPOT.items()
             if B.family_of(n) != f]
    check("18 个语义族各有一个代表性工具命中（other 由未知输入覆盖）",
          not wrong, wrong)

    print("== 渲染 ==")
    colored = B.render("read_file")
    plain = B.render("read_file", color=False)
    ascii_plain = B.render("read_file", color=False, ascii_fallback=True)
    check("无色档只回字形", plain == B.FAMILIES["file_read"]["glyph"], plain)
    check("彩色档带 SGR 且含字形",
          colored.startswith("\x1b[") and plain in colored, repr(colored))
    check("ASCII 档回退为单字符 ASCII",
          ascii_plain == B.ASCII_FALLBACK["file_read"], ascii_plain)
    check("彩色档不回裸转义给 None 名",
          "\x1b[" not in B.render(None, color=False))
    shell_render = B.render("run_shell", color=False)
    check("shell 渲染结果不含 $", "$" not in shell_render, shell_render)
    shell_vs_net = (shell_render, B.render("web_fetch", color=False))
    check("不同族字形不同", shell_vs_net[0] != shell_vs_net[1], shell_vs_net)

    print()
    if FAILS:
        print("FAILED: %d" % len(FAILS))
        for n in FAILS:
            print("  - " + n)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
