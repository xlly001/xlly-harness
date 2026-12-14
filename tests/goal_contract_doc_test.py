# -*- coding: utf-8 -*-
"""契约文档不漂移：`docs/contracts/GOAL-MODE-CONTRACT.md` 必须与代码一致。

为什么（2026-10-18）：
  目标模式的行为散落在 7000 行 HANDOFF 的十几个章节里，接手的人读不到全貌。
  写了一份契约文档后，**真正的风险是文档慢慢变成谎话**——改了代码没改文档，
  比没有文档更糟（读者会照着错的做）。
  这里把文档里最容易漂的六类事实钉死：
    1. 状态清单与转移表；2. job 终态清单；3. 事件 kind 清单；
    4. 配置键（必须真的能映射成 config 属性）；5. 接口端点；6. 两条链的函数名。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

DOC = os.path.join(ROOT, "docs", "contracts", "GOAL-MODE-CONTRACT.md")
FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _doc():
    with open(DOC, encoding="utf-8") as f:
        return f.read()


def _code(rel):
    """读源码；目标是 CLI slash 入口时按**并集**读（2026-11-10 拆分）。

    只扩扫描范围，不做任何断言放宽：`slash_commands.py` 与 `cli/slash/*.py`
    拼起来才是原来那份文件的全部内容。
    """
    if rel.replace("\\", "/").endswith("cli/slash_commands.py"):
        cli_dir = os.path.join(ROOT, "xlly_harness", "cli")
        parts = [open(os.path.join(cli_dir, "slash_commands.py"),
                      encoding="utf-8").read()]
        sd = os.path.join(cli_dir, "slash")
        if os.path.isdir(sd):
            for fn in sorted(os.listdir(sd)):
                if fn.endswith(".py"):
                    parts.append(open(os.path.join(sd, fn),
                                      encoding="utf-8").read())
        return "\n".join(parts)
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _transition_lines(doc):
    """抽出文档里状态机代码块的行：{state: line}。"""
    out = {}
    for line in doc.splitlines():
        m = re.match(r"\s*(GOAL_[A-Z_]+)\s+->\s+(.+)", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def t1_states_and_transitions():
    from xlly_harness.goal_mode import state as S
    doc = _doc()
    print("1. 状态清单与转移表")
    for st in S.ALL_STATES:
        check("文档提到状态 %s" % st, st in doc, "缺 %s" % st)
    lines = _transition_lines(doc)
    check("文档里能解析出状态机块", len(lines) >= 5, lines.keys())
    for st, targets in S.TRANSITIONS.items():
        line = lines.get(st, "")
        if not line:
            check("文档画了 %s 的转移" % st, False, "缺该行")
            continue
        short = {t.replace("GOAL_", ""): t for t in targets}
        for sname in short:
            check("文档 %s -> %s" % (st.replace("GOAL_", ""), sname),
                  sname in line, line)


def t2_job_statuses():
    doc = _doc()
    src = _code("xlly_harness/server/routes_mode.py")
    print()
    print("2. job 终态清单")
    used = set(re.findall(r'status\s*=\s*"([a-z]+)"', src))
    used |= {"running"}          # 初始态
    check("文档列出的终态覆盖代码里出现过的", used, used)
    for s in sorted(used):
        check("文档提到 job 状态 %s" % s, s in doc, used)


def t3_event_kinds():
    doc = _doc()
    src = _code("xlly_harness/server/routes_mode.py")
    print()
    print("3. 事件 kind")
    kinds = set(re.findall(r'_ev\(\s*jid\s*,\s*"([a-z_]+)"', src))
    kinds |= set(re.findall(r'on_event\(\s*"([a-z_]+)"', src))
    check("代码里能提取到事件 kind", len(kinds) >= 4, kinds)
    for k in sorted(kinds):
        check("文档提到事件 %s" % k, k in doc, kinds)


def t4_config_keys():
    from xlly_harness import config as C
    doc = _doc()
    print()
    print("4. 配置键真的能映射成属性")
    keys = re.findall(r"\| `(goal_[a-z_]+)` \| `\[agent\]`", doc)
    check("文档表里能解析出配置键", len(keys) >= 8, keys)
    for k in keys:
        attr = k.upper()
        check("config 有属性 %s" % attr, hasattr(C, attr), attr)
    # 每个键都必须真的被 `apply()` 链路赋值，否则"写了也不生效"。
    # [2026-10-28] 原来只在 `apply()` 函数体里找字面量；2026-10-28 第三次拆分
    # 把各段赋值迁进了 `_apply_*` helper（见 config.py apply 顶部注释），于是
    # 6 个 GOAL_* 被误报"静默失效"。改成 AST：配置路径上**任何函数体内**
    # 对同名全局的赋值都算登记（模块级常量定义不算——那只是默认值）。
    import ast as _ast
    src = _code("xlly_harness/config.py")
    tree = _ast.parse(src)
    assigned_in_funcs = set()
    for node in _ast.walk(tree):
        if not isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
            continue
        for sub in _ast.walk(node):
            if isinstance(sub, _ast.Assign):
                for tgt in sub.targets:
                    if isinstance(tgt, _ast.Name):
                        assigned_in_funcs.add(tgt.id)
            elif isinstance(sub, _ast.Global):
                assigned_in_funcs.update(sub.names)
    for k in keys:
        attr = k.upper()
        check("apply 链路里登记了 %s（否则静默失效）" % attr,
              attr in assigned_in_funcs, attr)
    # [budget] 两个键
    for k in ("daily_usd", "warn_at"):
        check("文档提到预算键 %s" % k, k in doc, k)


def t5_endpoints():
    doc = _doc()
    src = _code("xlly_harness/server/app.py")
    print()
    print("5. 接口端点")
    eps = set(re.findall(r'"(/v1/mode/[a-z]+)"', src))
    check("代码里能提取到端点", len(eps) >= 5, eps)
    for e in sorted(eps):
        check("文档提到端点 %s" % e, e in doc, eps)


def t6_chain_entrypoints():
    from xlly_harness.goal_mode import engine as ge
    doc = _doc()
    print()
    print("6. 两条链的入口函数")
    for fn in ("run_selfdrive", "run_goal", "resume_goal", "selfdrive_enabled",
               "selfdrive_resumable", "selfdrive_max_rounds"):
        check("engine 有 %s" % fn, hasattr(ge, fn), fn)
        check("文档提到 %s" % fn, fn in doc, fn)


def t7_test_matrix_mentions_real_files():
    doc = _doc()
    print()
    print("7. 文档里的测试矩阵必须是真的文件名")
    names = set(re.findall(r"`([a-z0-9_]+_test)\.py`", doc))
    check("文档列了测试文件", len(names) >= 8, names)
    for n in sorted(names):
        p = os.path.join(HERE, n + ".py")
        check("测试文件存在：%s.py" % n, os.path.isfile(p), p)


def t8_runlog_wired():
    """文档说自续会写 runlog 哈希链 —— 那就必须真的接上了。"""
    doc = _doc()
    src = _code("xlly_harness/goal_mode/engine.py")
    print()
    print("8. runlog 哈希链接线")
    check("文档提到 runlog", "runlog" in doc, "缺 runlog 说明")
    check("自续引擎里真的引用了 runlog", "runlog" in src, "engine 里没有 runlog")
    runlog_src = _code("xlly_harness/goal_mode/runlog.py")
    for fn in ("new_run", "verify", "list_runs"):
        check("runlog 有 %s" % fn, fn in runlog_src, fn)
    check("文档写了 runlog 目录名", "goal_runlogs" in doc, "缺目录名")


def t9_quickstart_commands_exist():
    """§0「最短上手」里写的命令与开关必须真的存在 —— 否则新人是照着一份假说明书操作。"""
    doc = _doc()
    print()
    print("9. 最短上手：命令/开关真实存在")
    check("文档有最短上手章节", "最短上手" in doc)
    sc = _code("xlly_harness/cli/slash_commands.py")
    subs = set(re.findall(r"/goal ([a-z]+)", doc))
    check("文档提到多个 /goal 子命令", len(subs) >= 4, subs)
    for sub in sorted(subs):
        check("CLI 真的接受 /goal %s" % sub, '"%s"' % sub in sc, sub)
    # 两个开关
    check("文档写了 XLLY_GOAL_SELFDRIVE 覆盖开关",
          "XLLY_GOAL_SELFDRIVE" in doc)
    check("代码里真的有这个环境变量",
          "XLLY_GOAL_SELFDRIVE" in _code("xlly_harness/goal_mode/engine.py"))
    check("文档写了 XLLY_REAL_E2E（真模型可选）", "XLLY_REAL_E2E" in doc)
    check("真模型测试真的认这个变量",
          "XLLY_REAL_E2E" in _code("tests/goal_real_e2e_test.py"))
    check("文档提到 run_quick.py", "run_quick.py" in doc)
    check("run_quick.py 存在", os.path.isfile(os.path.join(HERE, "run_quick.py")))
    # 文档承诺"24 个套件"之类的数字容易过时，这里只要求它提到快组入口
    check("文档提到快组入口 --list", "--list" in doc)


def t10_status_summary_consistent():
    """`docs/contracts/GOAL-MODE-STATUS.md`（一页速查）必须与代码/契约**同真**，否则它又是一份谎言。"""
    print()
    print("10. 状态摘要（速查页）与代码一致")
    p = os.path.join(ROOT, "docs", "contracts", "GOAL-MODE-STATUS.md")
    if not os.path.isfile(p):
        check("状态摘要存在", False, p)
        return
    check("状态摘要存在", True)
    with open(p, encoding="utf-8") as f:
        doc = f.read()
    for sec in ("代码地图", "怎么验证", "已知边界", "开发日志索引"):
        check("摘要含小节：%s" % sec, sec in doc, "缺 %s" % sec)
    check("摘要指向契约文档", "GOAL-MODE-CONTRACT.md" in doc)
    # 摘要里提到的每个 /goal 子命令都必须真的存在
    sc = _code("xlly_harness/cli/slash_commands.py")
    subs = set(re.findall(r"/goal ([a-z]+)", doc))
    check("摘要覆盖主要子命令（>=6 个）", len(subs) >= 6, subs)
    for sub in sorted(subs):
        check("CLI 真的接受 /goal %s" % sub, '"%s"' % sub in sc, sub)
    # 摘要里提到的目标模式代码文件必须存在
    files = set(re.findall(r"`([a-z_]+\.py)`", doc))
    for fn in sorted(files):
        cands = [os.path.join(ROOT, "xlly_harness", "goal_mode", fn),
                 os.path.join(HERE, fn)]
        check("摘要提到的文件存在：%s" % fn, any(os.path.isfile(c) for c in cands), fn)
    # 契约文档必须自足：不再依赖旧 HANDOFF 的章节编号（旧 HANDOFF 已归档）
    check("契约文档不再依赖旧 HANDOFF 章节号",
          all(("## %s " % n) not in doc for n in ("§85", "§100", "§112", "§113", "§114")))


def main():
    print("=" * 62)
    print("目标模式契约文档 vs 代码（防文档变谎话）")
    print("=" * 62)
    if not os.path.isfile(DOC):
        print("[!!] 文档不存在：%s" % DOC)
        return 1
    for fn in (t1_states_and_transitions, t2_job_statuses, t3_event_kinds,
               t4_config_keys, t5_endpoints, t6_chain_entrypoints,
               t7_test_matrix_mentions_real_files, t8_runlog_wired,
               t9_quickstart_commands_exist, t10_status_summary_consistent):
        try:
            fn()
        except BaseException as e:                               # noqa: BLE001
            check("%s 自身没崩" % fn.__name__, False,
                  "%s: %s" % (type(e).__name__, e))
    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("契约文档一致性测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
