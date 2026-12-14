# -*- coding: utf-8 -*-
"""规范文档一致性：docs/contracts/CLI-OUTPUT-SPEC.md <-> ui_spec.ROLES / GLYPHS。

为什么要它
----------
规范文档最容易「写着写着就和代码不一样了」——颜色值手抄一遍、字形表忘更新，
后来的人照文档改代码就被带沟里。本测试把文档里的调色板 / 字形表**当数据解析**，
与 `ui_spec` 逐项比对；不一致直接红。

运行：cd xlly-harness && python tests/cli_output_spec_doc_test.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import ui_spec as U  # noqa: E402

DOC = os.path.join(ROOT, "docs", "contracts", "CLI-OUTPUT-SPEC.md")
FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def read_doc():
    with open(DOC, encoding="utf-8") as f:
        return f.read()


PAL_RE = re.compile(
    r"^\|\s*`([a-z][a-z0-9._]*)`\s*\|\s*`#([0-9A-Fa-f]{6})`\s*\|\s*(.+?)\s*\|\s*$")
GLYPH_RE = re.compile(
    r"^\|\s*`([a-z][a-z0-9_]*)`\s*\|\s*`(.+?)`\s*\|\s*`(.+?)`\s*\|\s*(.*?)\s*\|\s*$")


def t1():
    print("T1 文档存在 / 版本 / 必备章节")
    check("规范文档存在", os.path.isfile(DOC), DOC)
    doc = read_doc()
    check("版本号与 SPEC_VERSION 一致",
          ("v%s" % U.SPEC_VERSION) in doc or U.SPEC_VERSION in doc,
          "SPEC_VERSION=%s" % U.SPEC_VERSION)
    heads = ["## 1. 目标与非目标", "## 2. 不变量", "## 3. 颜色规范",
             "## 4. 字形规范", "## 5. 版面与字符串规范",
             "## 6. 各阶段规范", "## 7. 开关与降级矩阵",
             "## 8. 实现结构", "## 9. 验收与回归", "## 10. 已知限制"]
    missing = [h for h in heads if h not in doc]
    check("规范章节齐全", not missing, ", ".join(missing))
    check("写明 v1 只覆盖行式 CLI（不假装覆盖 fcli/TUI）",
          "fcli" in doc and ("待移植" in doc or "未覆盖" in doc))
    for env in ("XLLY_CLI_COLOR", "NO_COLOR", "XLLY_CLI_ASCII",
                "XLLY_CLI_CODE_LINES", "XLLY_CLI_NO_HYPERLINK"):
        check("写了开关 %s" % env, env in doc)


def t2():
    print("T2 调色板：文档逐行 == ui_spec.ROLES")
    doc = read_doc()
    found = {}
    for line in doc.split("\n"):
        m = PAL_RE.match(line)
        if m:
            found[m.group(1)] = (m.group(2).upper(), m.group(3))
    check("文档里的角色数 == 代码角色数",
          len(found) == len(U.ROLES), "%d vs %d" % (len(found), len(U.ROLES)))
    miss = sorted(set(U.ROLES) - set(found))
    check("没有漏写的角色", not miss, ", ".join(miss))
    extra = sorted(set(found) - set(U.ROLES))
    check("没有代码里不存在的角色", not extra, ", ".join(extra))
    bad = []
    for role, spec in U.ROLES.items():
        if role not in found:
            continue
        hexv = "%02X%02X%02X" % tuple(spec["rgb"])
        if found[role][0] != hexv or found[role][1] != spec["desc"]:
            bad.append("%s: 文档=%r/%r 代码=%s/%s"
                       % (role, found[role][0], found[role][1],
                          hexv, spec["desc"]))
    check("每个角色的 RGB 与用途逐项一致", not bad, "; ".join(bad[:5]))


def t3():
    print("T3 字形表：文档逐行 == ui_spec.GLYPHS")
    doc = read_doc()
    found = {}
    for line in doc.split("\n"):
        m = GLYPH_RE.match(line)
        if m:
            found[m.group(1)] = (m.group(2), m.group(3).replace("\\|", "|"))
    check("文档里的字形数 == 代码字形数",
          len(found) == len(U.GLYPHS), "%d vs %d" % (len(found), len(U.GLYPHS)))
    miss = sorted(set(U.GLYPHS) - set(found))
    check("没有漏写的字形", not miss, ", ".join(miss))
    bad = []
    for name, pair in U.GLYPHS.items():
        if name in found and found[name] != pair:
            bad.append("%s: 文档=%r 代码=%r" % (name, found[name], pair))
    check("Unicode / ASCII 两列逐项一致", not bad, "; ".join(bad[:5]))


def t4():
    print("T4 模板表：关键字符串模板确实写进了规范")
    doc = read_doc()
    keys = {
        "正文轨道": "▌ {内容}",
        "标题条": "▌ ▍ {标题}",
        "列表": "• {内容}",
        "引用": "▌ ▎ {内容}",
        "代码行号": "┆ {代码}",
        "代码续行": "↳",
        "代码收尾": "╰ {N} 行",
        "代码徽标": "▸ {lang}",
        "思考收尾": "阶段总结",
        "思考代码行": "┆ {代码}",
        "思考要点": "· {完整句子}",
        "工具结果头": "⎿ {name}",
        "工具结果正文": "│ {内容}",
        "表格降级": "· {键} · {列名} · {值}",
    }
    for name, token in keys.items():
        check("模板含「%s」" % name, token in doc, token)


def t5():
    print("T5 视觉基线：规范里点名的截图文件真实存在")
    doc = read_doc()
    shots = re.findall(r"docs/shots/cli-output-[A-Za-z0-9._-]+\.png", doc)
    check("至少引用 3 张视觉基线", len(set(shots)) >= 3, str(len(set(shots))))
    missing = [p for p in set(shots)
               if not os.path.isfile(os.path.join(ROOT, *p.split("/")))]
    check("引用的截图都在仓库里", not missing, ", ".join(sorted(missing)[:5]))


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("文档与代码一致：规范没有漂移")