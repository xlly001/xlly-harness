# -*- coding: utf-8 -*-
"""TUI 设计令牌「文档-代码一致性」守护（R136.87 文档面补强）。

背景
----
``xlly_harness/cli/theme_tokens.py`` 是 token 的唯一代码事实源，
``docs/design/ui/TUI-TOKENS.md`` 是人读索引。两者一旦各走各的，
文档就会从"索引"退化成"传闻"。本测试把文档里**可机器校验**的部分
逐项对账，任何一项漂移都打印"文档说 X，代码是 Y"后判红。

校验面（全部来自文档，不读代码注释里的自述）
--------------------------------------------
1. §3 语义角色表：13 行的 token 名与 ``#RRGGBB`` 值；
2. §4 间距档位：七档离散刻度；
3. §5 边框：槽位固定顺序 + ascii/unicode 两套 8 槽字形；
4. §5 图标：19 个角色名与各自的 ``unicode/ascii`` 两形态；
5. §6 旧值统计：41 覆盖、32 一致、2 不一致、7 新增；
6. §6 三处已知分歧：值级 ``icon.error`` / ``icon.result``，
   语义级 ``muted`` 别名层级。

已知分歧采用「白名单恰好相等」判据：代码实际分歧集合、
文档记载分歧集合都必须**恰好等于**白名单，多一个或少一个都红；
不使用 ``issubset`` 式包含断言，避免"少记一条也算通过"。

运行::

    python tests/ui_tokens_doc_test.py -v
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

from xlly_harness.cli import theme_tokens as T  # noqa: E402

DOC_PATH = os.path.join(ROOT, "docs", "design", "ui", "TUI-TOKENS.md")

#: 值级分歧白名单（token 值 vs 旧常量的字面量差异）。
KNOWN_VALUE_DIVERGENCES = frozenset({"icon.error", "icon.result"})
#: 语义级分歧白名单（旧别名指向的角色与本 token 指向的角色不同层）。
KNOWN_SEMANTIC_DIVERGENCES = frozenset({"muted"})


# ═══════════════════════════════════════════════════════
# 一、文档解析（只认文档里真实写出的字，不做代码兜底）
# ═══════════════════════════════════════════════════════
def _doc_text():
    with open(DOC_PATH, "r", encoding="utf-8") as f:
        return f.read()


def _section(text, number):
    """截取 ``## <number>.`` 到下一个二级标题之间的正文。"""
    head = re.search(r"^## %d\. .*$" % number, text, re.M)
    if head is None:
        raise AssertionError("文档缺少第 %d 节标题（%s）" % (number, DOC_PATH))
    rest = text[head.end():]
    nxt = re.search(r"^## ", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def _cells(line):
    """拆 Markdown 表格行；``\\|`` 是被转义的单元格内竖线。"""
    sentinel = "\x00"
    body = line.replace("\\|", sentinel).strip().strip("|")
    return [c.replace(sentinel, "|").strip().strip("`").strip()
            for c in body.split("|")]


def _table_rows(section):
    rows = []
    for line in section.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = _cells(s)
        if cells and all(set(c) <= {"-", ":"} for c in cells if c):
            continue  # 分隔行
        rows.append(cells)
    return rows


def _parse_roles(text):
    """§3 角色表 → ``[(name, "#RRGGBB"), ...]``（保持文档顺序）。"""
    rows = []
    for cells in _table_rows(_section(text, 3)):
        if len(cells) < 2 or cells[0] == "token":
            continue
        rows.append((cells[0], cells[1]))
    return rows


def _parse_spacing(text):
    """§4 第一段反引号刻度 → ``(0, 1, 2, ...)``。"""
    m = re.search(r"`([0-9][0-9 /]*)`", _section(text, 4))
    if m is None:
        raise AssertionError("文档第 4 节找不到间距刻度列表")
    return tuple(int(x) for x in re.split(r"\s*/\s*", m.group(1).strip()))


def _parse_border_edges(text):
    """§5 「固定顺序：...」→ 槽位名元组。"""
    m = re.search(r"固定顺序：`([^`]+)`", _section(text, 5))
    if m is None:
        raise AssertionError("文档第 5 节找不到边框槽位固定顺序")
    return tuple(x.strip() for x in m.group(1).split(","))


def _parse_border_styles(text, edges):
    """§5 边框表 → ``{style: {edge: char}}``。"""
    styles = {}
    for cells in _table_rows(_section(text, 5)):
        if len(cells) < 1 + len(edges):
            continue
        style = cells[0]
        if style not in ("ascii", "unicode"):
            continue
        styles[style] = dict(zip(edges, cells[1:1 + len(edges)]))
    return styles


def _parse_icons(text):
    """§5 图标清单 → ``[(name, unicode, ascii), ...]``（保持文档顺序）。"""
    section = _section(text, 5)
    marker = section.find("）：")
    body = section[marker:] if marker >= 0 else section
    body = body.split("ASCII 版")[0]
    icons = []
    for m in re.finditer(r"`([a-z][a-z_]*): ([^`]*)`", body):
        name, pair = m.group(1), m.group(2)
        if name == "name" or "/" not in pair:
            continue  # 表头示意 `name: unicode / ascii`
        unicode_ch, ascii_ch = pair.split("/", 1)
        icons.append((name, unicode_ch, ascii_ch))
    return icons


def _parse_divergence_rows(text):
    """§6 值级不一致表 → ``[{key, value, legacy, source}]``。"""
    rows = []
    for cells in _table_rows(_section(text, 6)):
        if len(cells) < 4 or not re.match(r"^(role|space|border|icon)\.", cells[0]):
            continue
        rows.append({"key": cells[0], "value": cells[1],
                     "legacy": cells[2], "source": cells[3]})
    return rows


def _parse_divergence_counts(text):
    """§6 统计句 → ``{total, covered, same, differs, new}``。"""
    section = _section(text, 6)
    sample = re.search(r"样本 \*\*(\d+) / (\d+)\*\*", section)
    same = re.search(r"(?<!不)一致 \*\*(\d+)\*\*", section)
    differs = re.search(r"不一致 \*\*(\d+)\*\*", section)
    fresh = re.search(r"新增 \*\*(\d+)\*\*", section)
    if not (sample and same and differs and fresh):
        raise AssertionError("文档第 6 节统计句格式变化，无法解析")
    return {
        "total": int(sample.group(1)),
        "covered": int(sample.group(2)),
        "same": int(same.group(1)),
        "differs": int(differs.group(1)),
        "new": int(fresh.group(1)),
    }


def _parse_muted_conflict(text):
    """§6 语义级冲突段 → 别名目标 / 令牌目标及其颜色。"""
    section = _section(text, 6)
    m = re.search(
        r"ALIASES\['muted'\]`\s*指向\s*`([^`]+)`（`(#[0-9A-Fa-f]{6})`）"
        r"[\s\S]*?`muted`\s*取\s*`([^`]+)`（`(#[0-9A-Fa-f]{6})`）",
        section)
    if m is None:
        raise AssertionError("文档第 6 节找不到 muted 别名冲突记录")
    return {
        "alias_target": m.group(1),
        "alias_value": m.group(2).upper(),
        "token_target": m.group(3),
        "token_value": m.group(4).upper(),
    }


# ═══════════════════════════════════════════════════════
# 二、对账辅助（逐项点名，失败信息统一"文档说 X，代码是 Y"）
# ═══════════════════════════════════════════════════════
def _diff_pairs(label, doc_rows, code_rows):
    msgs = []
    doc_names = [n for n, _ in doc_rows]
    code_names = [n for n, _ in code_rows]
    if doc_names != code_names:
        msgs.append("%s名单：文档说 %r，代码是 %r" % (label, doc_names, code_names))
    doc_map, code_map = dict(doc_rows), dict(code_rows)
    for name, value in doc_rows:
        if name not in code_map:
            msgs.append("%s：文档说 %r = %r，代码里没有这个条目" % (label, name, value))
        elif code_map[name] != value:
            msgs.append("%s：文档说 %r = %r，代码是 %r"
                        % (label, name, value, code_map[name]))
    for name, value in code_rows:
        if name not in doc_map:
            msgs.append("%s：文档缺少 %r（代码是 %r）" % (label, name, value))
    return msgs


class RoleDocTest(unittest.TestCase):
    def test_doc_role_table_matches_code(self):
        doc = _parse_roles(_doc_text())
        code = [(r["name"], r["value"]) for r in T.ROLE_TOKENS]
        self.assertEqual(len(doc), len(code),
                         "角色条数：文档说 %d，代码是 %d" % (len(doc), len(code)))
        msgs = _diff_pairs("角色", doc, code)
        self.assertFalse(msgs, "\n".join(msgs))


class SpacingDocTest(unittest.TestCase):
    def test_doc_spacing_scale_matches_code(self):
        doc = _parse_spacing(_doc_text())
        self.assertEqual(doc, T.SPACING_SCALE,
                         "间距档位：文档说 %r，代码是 %r" % (doc, T.SPACING_SCALE))


class BorderDocTest(unittest.TestCase):
    def test_doc_border_edges_and_chars_match_code(self):
        text = _doc_text()
        edges = _parse_border_edges(text)
        self.assertEqual(edges, T.BORDER_EDGES,
                         "边框槽位顺序：文档说 %r，代码是 %r" % (edges, T.BORDER_EDGES))
        doc = _parse_border_styles(text, edges)
        self.assertEqual(sorted(doc), sorted(T.BORDER_STYLES),
                         "边框样式：文档说 %r，代码是 %r"
                         % (sorted(doc), sorted(T.BORDER_STYLES)))
        msgs = []
        for style in sorted(T.BORDER_STYLES):
            for edge in T.BORDER_EDGES:
                doc_ch = doc.get(style, {}).get(edge)
                code_ch = T.BORDER_STYLES[style][edge]
                if doc_ch != code_ch:
                    msgs.append("边框 %s.%s：文档说 %r，代码是 %r"
                                % (style, edge, doc_ch, code_ch))
        self.assertFalse(msgs, "\n".join(msgs))


class IconDocTest(unittest.TestCase):
    def test_doc_icon_list_matches_code(self):
        doc = _parse_icons(_doc_text())
        code = [(i["name"], i["unicode"], i["ascii"]) for i in T.ICON_TOKENS]
        self.assertEqual(len(doc), len(code),
                         "图标条数：文档说 %d，代码是 %d" % (len(doc), len(code)))
        msgs = []
        if [n for n, _u, _a in doc] != [n for n, _u, _a in code]:
            msgs.append("图标名单：文档说 %r，代码是 %r"
                        % ([n for n, _u, _a in doc], [n for n, _u, _a in code]))
        doc_map = {n: (u, a) for n, u, a in doc}
        code_map = {n: (u, a) for n, u, a in code}
        for name, uni, asc in doc:
            if name not in code_map:
                msgs.append("图标 %s：文档说 %r/%r，代码里没有这个角色"
                            % (name, uni, asc))
            elif code_map[name] != (uni, asc):
                msgs.append("图标 %s：文档说 %r/%r，代码是 %r/%r"
                            % (name, uni, asc, code_map[name][0], code_map[name][1]))
        for name, uni, asc in code:
            if name not in doc_map:
                msgs.append("图标 %s：文档缺少（代码是 %r/%r）" % (name, uni, asc))
        self.assertFalse(msgs, "\n".join(msgs))


class KnownDivergenceDocTest(unittest.TestCase):
    """三处历史分歧必须显式存在，且集合**恰好等于**白名单。"""

    def test_code_value_divergences_equal_whitelist(self):
        result = T.from_legacy()
        actual = [r["key"] for r in result["divergences"]]
        self.assertEqual(set(actual), set(KNOWN_VALUE_DIVERGENCES),
                         "代码值级分歧：实际 %r，白名单 %r"
                         % (sorted(actual), sorted(KNOWN_VALUE_DIVERGENCES)))
        self.assertEqual(len(actual), len(KNOWN_VALUE_DIVERGENCES),
                         "代码值级分歧有重复：%r" % (actual,))
        self.assertEqual(result["counts"]["differs"], len(KNOWN_VALUE_DIVERGENCES),
                         "counts.differs：代码说 %r，分歧行是 %d"
                         % (result["counts"]["differs"], len(actual)))

    def test_code_semantic_divergences_equal_whitelist(self):
        findings = T.from_legacy()["alias_findings"]
        actual = [f["token"] for f in findings if not f["consistent"]]
        self.assertEqual(set(actual), set(KNOWN_SEMANTIC_DIVERGENCES),
                         "代码语义级分歧：实际 %r，白名单 %r"
                         % (sorted(actual), sorted(KNOWN_SEMANTIC_DIVERGENCES)))
        self.assertEqual(len(actual), len(KNOWN_SEMANTIC_DIVERGENCES),
                         "代码语义级分歧有重复：%r" % (actual,))

    def test_doc_divergence_rows_equal_whitelist(self):
        doc = _parse_divergence_rows(_doc_text())
        actual = [r["key"] for r in doc]
        self.assertEqual(set(actual), set(KNOWN_VALUE_DIVERGENCES),
                         "文档记载分歧：实际 %r，白名单 %r"
                         % (sorted(actual), sorted(KNOWN_VALUE_DIVERGENCES)))
        self.assertEqual(len(actual), len(KNOWN_VALUE_DIVERGENCES),
                         "文档分歧表有重复：%r" % (actual,))

    def test_doc_divergence_values_match_code(self):
        code_rows = {r["key"]: r for r in T.from_legacy()["divergences"]}
        msgs = []
        for doc_row in _parse_divergence_rows(_doc_text()):
            key = doc_row["key"]
            code_row = code_rows.get(key)
            if code_row is None:
                msgs.append("分歧 %s：文档记载了，代码已无此分歧" % key)
                continue
            if doc_row["value"] != code_row["value"]:
                msgs.append("分歧 %s 新值：文档说 %r，代码是 %r"
                            % (key, doc_row["value"], code_row["value"]))
            if doc_row["legacy"] != code_row["legacy"]:
                msgs.append("分歧 %s 旧值：文档说 %r，代码是 %r"
                            % (key, doc_row["legacy"], code_row["legacy"]))
            if not code_row["source"].endswith(doc_row["source"]):
                msgs.append("分歧 %s 来源：文档说 %r，代码是 %r"
                            % (key, doc_row["source"], code_row["source"]))
        self.assertFalse(msgs, "\n".join(msgs))

    def test_doc_counts_match_code(self):
        doc = _parse_divergence_counts(_doc_text())
        counts = T.from_legacy()["counts"]
        self.assertEqual(doc["total"], counts["total"],
                         "样本总数：文档说 %d，代码是 %d" % (doc["total"], counts["total"]))
        self.assertEqual(doc["covered"], counts["total"],
                         "覆盖数：文档说 %d / %d，代码总数 %d"
                         % (doc["covered"], doc["total"], counts["total"]))
        self.assertEqual(doc["same"], counts["same"],
                         "一致数：文档说 %d，代码是 %d" % (doc["same"], counts["same"]))
        self.assertEqual(doc["differs"], counts["differs"],
                         "不一致数：文档说 %d，代码是 %d" % (doc["differs"], counts["differs"]))
        self.assertEqual(doc["new"], counts["new"],
                         "新增数：文档说 %d，代码是 %d" % (doc["new"], counts["new"]))

    def test_doc_muted_conflict_matches_code(self):
        record = _parse_muted_conflict(_doc_text())
        finding = [f for f in T.from_legacy()["alias_findings"]
                   if f["token"] == "muted"][0]
        self.assertEqual(record["alias_target"], finding["legacy_alias"],
                         "muted 别名目标：文档说 %r，代码是 %r"
                         % (record["alias_target"], finding["legacy_alias"]))
        self.assertEqual(record["alias_value"], finding["legacy_value"].upper(),
                         "muted 别名值：文档说 %r，代码是 %r"
                         % (record["alias_value"], finding["legacy_value"].upper()))
        self.assertEqual(record["token_target"], T.LEGACY_BINDINGS["role.muted"]["ref"],
                         "muted 令牌目标：文档说 %r，代码绑定是 %r"
                         % (record["token_target"], T.LEGACY_BINDINGS["role.muted"]["ref"]))
        self.assertEqual(record["token_value"], finding["token_value"].upper(),
                         "muted 令牌值：文档说 %r，代码是 %r"
                         % (record["token_value"], finding["token_value"].upper()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
