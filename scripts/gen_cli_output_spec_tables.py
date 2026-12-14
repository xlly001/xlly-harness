# -*- coding: utf-8 -*-
"""把 ui_spec 里的调色板/字形生成进 docs/contracts/CLI-OUTPUT-SPEC.md 的占位符。

文档表格不允许手写：手写会漂移。改完 ui_spec.ROLES/GLYPHS 后跑一次本脚本
（或直接跑 tests/cli_output_spec_doc_test.py 看哪里不一致）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

from xlly_harness.cli import ui_spec as U  # noqa: E402

GROUPS = [
    ("正文 / 轨道", ["text", "text.strong", "text.dim", "text.faint",
                   "rail", "user", "think.text", "think.edge"]),
    ("状态", ["ok", "warn", "error", "info", "accent", "magic"]),
    ("标题", ["heading1", "heading2", "heading3", "heading4"]),
    ("行内 / 表格", ["inline.code", "link", "bullet", "quote",
                    "table.header", "table.border", "hud.line"]),
    ("代码", ["code.num", "code.num.key", "code.sep", "code.python",
             "code.shell", "code.js", "code.data", "code.web",
             "code.default"]),
    ("工具类别", ["tool.cmd", "tool.read", "tool.write", "tool.net",
                 "tool.env", "tool.phone", "tool.memory", "tool.config",
                 "tool.agent", "tool.render"]),
    ("状态行 / 键值", ["hud.key", "hud.val"]),
]

GLYPH_USE = {
    "rail": "正文左轨道", "rail_thin": "细轨道（备用）", "bullet": "无序列表",
    "kv": "键值对分隔 / 窄表降级", "quote": "引用条", "heading": "标题条",
    "code_badge": "代码块徽标", "gutter_sep": "行号与代码的分隔",
    "cont": "折行续行", "tool_dot": "工具调用", "result": "工具结果",
    "arrow": "意图旁白", "ok": "成功", "cross": "失败", "warn": "警告",
    "ellipsis": "截断", "top": "框左上角", "topright": "框右上角",
    "bottom": "框左下角", "bottomright": "框右下角", "vert": "竖线",
    "horiz": "横线", "tbl_tl": "表格左上", "tbl_tr": "表格右上",
    "tbl_bl": "表格左下", "tbl_br": "表格右下", "tbl_v": "表格竖线",
    "tbl_h": "表格横线", "tbl_l": "表格左分隔", "tbl_r": "表格右分隔",
    "tbl_t": "表格上分隔", "tbl_b": "表格下分隔", "tbl_x": "表格交叉",
}


def palette_table():
    out = ["| 角色 | RGB | 用途 |", "| --- | --- | --- |"]
    for gname, roles in GROUPS:
        out.append("| **%s** | | |" % gname)
        for r in roles:
            spec = U.ROLES[r]
            out.append("| `%s` | `#%02X%02X%02X` | %s |"
                       % (r, spec["rgb"][0], spec["rgb"][1], spec["rgb"][2],
                          spec["desc"]))
    listed = {r for _g, rs in GROUPS for r in rs}
    for r in U.ROLES:
        if r not in listed:
            spec = U.ROLES[r]
            out.append("| `%s` | `#%02X%02X%02X` | %s |"
                       % (r, spec["rgb"][0], spec["rgb"][1],
                          spec["rgb"][2], spec["desc"]))
    return "\n".join(out)


def glyph_table():
    out = ["| 名称 | Unicode | ASCII | 用途 |", "| --- | --- | --- | --- |"]
    for name, (uni, asc) in U.GLYPHS.items():
        asc_cell = asc.replace("|", "\\|")
        use = GLYPH_USE.get(name, "—")
        out.append("| `%s` | `%s` | `%s` | %s |"
                   % (name, uni, asc_cell, use))
    return "\n".join(out)


def main():
    doc_path = os.path.join(ROOT, "docs", "contracts", "CLI-OUTPUT-SPEC.md")
    with open(doc_path, encoding="utf-8") as f:
        doc = f.read()
    import re
    blocks = {
        "<!--PALETTE:BEGIN-->": (palette_table(), "<!--PALETTE:END-->"),
        "<!--GLYPH:BEGIN-->": (glyph_table(), "<!--GLYPH:END-->"),
    }
    for begin, (table, end) in blocks.items():
        pat = re.compile(re.escape(begin) + r".*?" + re.escape(end), re.S)
        if not pat.search(doc):
            raise SystemExit("文档里找不到表格标记：%s .. %s" % (begin, end))
        doc = pat.sub(begin + "\n" + table + "\n" + end, doc)
    with open(doc_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(doc)
    print("已写入 %s（%d 角色 / %d 字形）"
          % (doc_path, len(U.ROLES), len(U.GLYPHS)))


if __name__ == "__main__":
    main()