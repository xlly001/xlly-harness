# -*- coding: utf-8 -*-
"""终端列宽分配测试：和式不变量 / CJK 口径 / 未知宽拒绝 / 余数规则 / ANSI 截断。

判定口径
--------
1. **和严格不超**：对多组列声明与 1..120 列逐一分配，成功时
   ``sum(widths) + leftover == total`` 且 ``sum(widths) <= total``；
   每列 ``>= min_width``、生效的 ``max_width`` 之下。
2. **CJK 按 2 列**：``W``/``F`` 记 2，``Mn``/``Me``/``Cf``/``U+200B`` 记 0；
   对 20 / 40 / 80 三档真实 CJK 串断言**精确列宽**与精确文本（逐字符相等）。
3. **未知宽不编造**：``None`` / ``0`` / 负数一律 ``widths is None`` + reason，
   绝不出现 64/80 这类默认宽；比最小宽之和还窄时同时给出 required/available。
4. **余数规则**：向下取整 + 小数部分大者优先 + 同分按声明顺序；全程不用
   ``round()``，用精确期望值断言（4/3/3、3/2/2、7/3 等）。
5. **截断不切 ANSI**：输出里每个 ``\\x1b`` 都必须是一条**完整**序列；CJK 放不
   下整字丢弃；省略号占 1 列；实际列宽与返回文本的显示宽度严格一致。
6. **提示走 i18n**：新增 key 全部以 ``tui.layout.`` 开头并登记在 ``I18N_KEYS``；
   对模块做 AST 扫描，**非 docstring 字符串字面量里不得出现 CJK 句子**，
   也不得有 ``print`` / ``os.name`` / ``sys.platform`` / ``platform.system`` /
   ``shutil.get_terminal_size``。
7. **预算**：两个新文件均 <= 1200 行，单函数体（end_lineno - lineno）<= 120。

不写盘、不联网、零第三方依赖。运行：``python tests/layout_width_test.py``。
"""
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir                   # noqa: E402

# 先隔离数据根，再 import 包内模块（i18n.current() 可能读 config）。
os.environ["XLLY_DATA"] = tmpdir("layout-width")

from xlly_harness.cli.layout_width import (          # noqa: E402
    Column, ELLIPSIS, I18N_KEYS, KEY_LEFTOVER, KEY_TOO_NARROW,
    KEY_WIDTH_NONPOSITIVE, KEY_WIDTH_UNKNOWN, REASON_TOO_NARROW,
    REASON_WIDTH_NONPOSITIVE, REASON_WIDTH_UNKNOWN, allocate, char_width,
    display_width, fit,
)
from xlly_harness.cli.widths import seq_end         # noqa: E402
from xlly_harness.i18n import t                     # noqa: E402

FAILS = []
CJK_RE = re.compile("[\u2e80-\u9fff\uac00-\ud7af\uff00-\uffef]")


def check(name, cond, detail=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + (("  <- " + str(detail)) if detail else ""))
        FAILS.append(name)


def _exact(columns):
    return [Column(**c) if isinstance(c, dict) else c for c in columns]


def _ansi_complete(text):
    """输出中的每个 ESC 都必须能解析成一条完整序列。"""
    i = 0
    while i < len(text):
        if text[i] != "\x1b":
            i += 1
            continue
        end = seq_end(text, i)
        if end is None or end <= i:
            return False
        i = end
    return True


def test_invariants():
    configs = [
        [dict(min_width=0, flex=1.0), dict(min_width=0, flex=1.0),
         dict(min_width=0, flex=1.0)],
        [dict(min_width=2, flex=3.0), dict(min_width=2, flex=1.0),
         dict(min_width=2, flex=0.0)],
        [dict(min_width=1, flex=1.0), dict(min_width=3, max_width=7, flex=2.0),
         dict(min_width=5, max_width=9, flex=3.0)],
        [dict(min_width=4, max_width=4, flex=1.0),
         dict(min_width=0, flex=2.0)],
    ]
    bad = []
    for columns in configs:
        cols = _exact(columns)
        for total in range(1, 121):
            res = allocate(total, cols)
            if not res.ok:
                if res.reason_code != REASON_TOO_NARROW:
                    bad.append(("reason", total, res.reason_code))
                elif res.required is None or res.available != total \
                        or res.required <= total:
                    bad.append(("narrow", total, res.required, res.available))
                continue
            if len(res.widths) != len(cols):
                bad.append(("len", total, res.widths))
            if sum(res.widths) > total:
                bad.append(("over", total, res.widths))
            if sum(res.widths) + res.leftover != total:
                bad.append(("leftover", total, res.widths, res.leftover))
            if res.leftover < 0:
                bad.append(("negative", total, res.leftover))
            for col, w in zip(cols, res.widths):
                if w < col.min_width:
                    bad.append(("min", total, w, col.min_width))
                cap = None if col.max_width is None \
                    else max(col.max_width, col.min_width)
                if cap is not None and w > cap:
                    bad.append(("max", total, w, cap))
    check("和式不变量（4 组声明 x 120 档宽度）", not bad, bad[:6])
    a = allocate(100, _exact(configs[2]))
    b = allocate(100, _exact(configs[2]))
    check("同输入同输出", a == b)


def test_remainder_rule():
    one = [Column(0, flex=1.0) for _ in range(3)]
    check("10 / 三列均权 = 4,3,3", allocate(10, one).widths == (4, 3, 3),
          allocate(10, one).widths)
    check("7 / 三列均权 = 3,2,2", allocate(7, one).widths == (3, 2, 2),
          allocate(7, one).widths)
    check("11 / 三列均权 = 4,4,3", allocate(11, one).widths == (4, 4, 3),
          allocate(11, one).widths)
    check("100 / 三列均权 = 34,33,33",
          allocate(100, one).widths == (34, 33, 33),
          allocate(100, one).widths)

    two = [Column(0, flex=2.0), Column(0, flex=1.0)]
    check("10 / 权重 2:1 = 7,3", allocate(10, two).widths == (7, 3),
          allocate(10, two).widths)
    check("小数大者优先：2:1 的余数给 2/3 那列",
          allocate(10, two).widths[0] == 7)

    capped = [Column(0, max_width=3, flex=1.0), Column(0, flex=1.0)]
    res = allocate(20, capped)
    check("封顶后余额转给还有空间的列", res.widths == (3, 17), res.widths)
    check("封顶列不被硬塞", res.leftover == 0, res.leftover)

    all_capped = [Column(0, max_width=3, flex=1.0),
                  Column(0, max_width=5, flex=1.0)]
    res = allocate(20, all_capped)
    check("全部封顶：widths = 上限", res.widths == (3, 5), res.widths)
    check("全部封顶：余额如实进 leftover", res.leftover == 12, res.leftover)
    check("全部封顶：仍算成功", res.ok and res.reason_code == "")
    check("全部封顶：提示走 i18n", res.message == t(KEY_LEFTOVER, leftover=12),
          res.message)

    fixed = [Column(10, flex=0.0), Column(5, flex=0.0)]
    res = allocate(30, fixed)
    check("flex=0 只吃保底", res.widths == (10, 5), res.widths)
    check("无增长列时余额进 leftover", res.leftover == 15, res.leftover)

    odd = [Column(10, max_width=4, flex=1.0), Column(0, flex=1.0)]
    check("max_width < min_width 时保底优先",
          allocate(20, odd).widths == (10, 10), allocate(20, odd).widths)


def test_unknown_and_narrow():
    cols = [Column(10), Column(10)]
    for total in (None, 0, -3):
        res = allocate(total, cols)
        check("total=%r 不编造默认宽" % (total,), res.widths is None,
              res.widths)
        check("total=%r 有 reason_code" % (total,), bool(res.reason_code))
        check("total=%r available 如实回传" % (total,),
              res.available == total, res.available)
        if total is None:
            check("None -> width_unknown",
                  res.reason_code == REASON_WIDTH_UNKNOWN, res.reason_code)
            check("None 时 message 走 i18n",
                  res.message == t(KEY_WIDTH_UNKNOWN), res.message)
        else:
            check("%r -> width_nonpositive" % (total,),
                  res.reason_code == REASON_WIDTH_NONPOSITIVE,
                  res.reason_code)
            check("%r 时 message 走 i18n" % (total,),
                  res.message == t(KEY_WIDTH_NONPOSITIVE,
                                   total=res.available), res.message)
        check("total=%r 非 64/80" % (total,),
              res.widths not in (64, 80) and res.widths is None)

    res = allocate(15, cols)
    check("过窄 -> too_narrow", res.reason_code == REASON_TOO_NARROW,
          res.reason_code)
    check("过窄 -> required=20", res.required == 20, res.required)
    check("过窄 -> available=15", res.available == 15, res.available)
    check("过窄 -> 无 widths", res.widths is None)
    check("过窄 -> message 走 i18n",
          res.message == t(KEY_TOO_NARROW, required=20, available=15),
          res.message)

    res = allocate(80, [])
    check("空列声明：成功且全余", res.ok and res.widths == ()
          and res.leftover == 80, (res.widths, res.leftover))


def test_cjk_width():
    check("汉字 2 列", display_width("中文") == 4, display_width("中文"))
    check("全角字母数字 2 列", display_width("Ａ１") == 4,
          display_width("Ａ１"))
    check("组合字符 0 列", display_width("e\u0301") == 1,
          display_width("e\u0301"))
    check("ZWSP 0 列", display_width("a\u200bb") == 2,
          display_width("a\u200bb"))
    check("Cf（ZWJ）0 列", display_width("中\u200d文") == 4,
          display_width("中\u200d文"))
    check("ANSI 0 列", display_width("\x1b[31m中文\x1b[0m") == 4,
          display_width("\x1b[31m中文\x1b[0m"))
    check("char_width 单码点",
          (char_width("中"), char_width("a"), char_width("\u200b"),
           char_width("\u0301"), char_width("\u200d")) == (2, 1, 0, 0, 0),
          (char_width("中"), char_width("a"), char_width("\u200b"),
           char_width("\u0301"), char_width("\u200d")))


def test_cjk_fit_exact():
    text = "会话网格" * 25                       # 100 字 / 200 列
    cases = ((20, 19, 10), (40, 39, 20), (80, 79, 40))
    for limit, want_w, want_chars in cases:
        got, width = fit(text, limit)
        check("CJK %d 列：实际列宽 = %d" % (limit, want_w), width == want_w,
              width)
        check("CJK %d 列：精确文本" % limit,
              got == text[:want_chars - 1] + ELLIPSIS, got)
        check("CJK %d 列：显示宽度与返回值一致" % limit,
              display_width(got) == width, (display_width(got), width))
        check("CJK %d 列：不切半个字" % limit,
              all(ch == ELLIPSIS or ch in text for ch in got))

    got, width = fit("状态running中", 8)
    check("中英混排精确截断", (got, width) == ("状态run" + ELLIPSIS, 8),
          (got, width))

    got, width = fit("中文", 4)
    check("恰好放下不截断", (got, width) == ("中文", 4), (got, width))
    got, width = fit("中", 1)
    check("1 列放不下一个汉字 -> 省略号", (got, width) == (ELLIPSIS, 1),
          (got, width))
    got, width = fit("", 10)
    check("空串原样", (got, width) == ("", 0), (got, width))
    for limit in (0, -1, None):
        got, width = fit("中文", limit)
        check("width=%r -> ('', 0)" % (limit,), (got, width) == ("", 0),
              (got, width))


def test_fit_ansi():
    got, width = fit("\x1b[31mabcdef\x1b[0m", 4)
    check("ANSI 截断保留开头色码", got == "\x1b[31mabc" + ELLIPSIS, got)
    check("ANSI 截断实际列宽 = 4", width == 4, width)
    check("ANSI 序列完整", _ansi_complete(got), got)

    got, width = fit("\x1b[38;2;1;2;3m中文测试\x1b[0m", 5)
    check("真彩 + CJK 精确截断",
          got == "\x1b[38;2;1;2;3m中文" + ELLIPSIS, got)
    check("真彩 + CJK 列宽 = 5", width == 5, width)
    check("真彩 + CJK 序列完整", _ansi_complete(got), got)

    got, width = fit("\x1b[31mab", 1)
    check("没有正文落地时不留开头色码",
          (got, width) == (ELLIPSIS, 1), (got, width))
    check("无正文时输出无 ESC", "\x1b" not in got, got)

    got, width = fit("a\x1b[0mbcdef", 3)
    check("落地字符之间的完整序列保留",
          got == "a\x1b[0mb" + ELLIPSIS, got)
    check("序列完整（含复位）", _ansi_complete(got), got)
    check("实际列宽 = 3", width == 3, width)

    original = "\x1b[31m\x1b[0mabc"
    got, width = fit(original, 3)
    check("零宽序列不占预算（不超宽则原样）", (got, width) == (original, 3),
          (got, width))

    got, width = fit("ab\x1b[1mcd\x1b[0m", 3)
    check("截断点之后的序列不残留在输出里", got == "ab" + ELLIPSIS, got)
    check("截断点之后无半条序列", _ansi_complete(got), got)

    corpus = ("\x1b[1m标题\x1b[0m", "\x1b[38;5;196m高亮中文\x1b[0m",
              "纯文本", "a\u200bb中文")
    for item in corpus:
        for limit in (1, 2, 3, 5, 8, 13):
            out, w = fit(item, limit)
            if display_width(out) != w or not _ansi_complete(out):
                check("截断一致性 %r @ %d" % (item, limit), False,
                      (out, w))
                return
    check("截断一致性语料（4 串 x 6 档）", True)


def _docstring_ids(tree):
    ids = set()

    def mark(node):
        body = getattr(node, "body", [])
        if body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            ids.add(id(body[0].value))

    mark(tree)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            mark(node)
    return ids


def _module_source():
    path = os.path.join(ROOT, "xlly_harness", "cli", "layout_width.py")
    with open(path, "r", encoding="utf-8") as fh:
        return path, fh.read()


def test_i18n_keys():
    check("I18N_KEYS 以 tui.layout. 开头",
          all(k.startswith("tui.layout.") for k in I18N_KEYS), I18N_KEYS)
    check("I18N_KEYS 无重复", len(set(I18N_KEYS)) == len(I18N_KEYS),
          I18N_KEYS)
    check("错误 key 全部登记",
          {KEY_WIDTH_UNKNOWN, KEY_WIDTH_NONPOSITIVE, KEY_TOO_NARROW,
           KEY_LEFTOVER} == set(I18N_KEYS), I18N_KEYS)

    path, source = _module_source()
    tree = ast.parse(source)
    keep = _docstring_ids(tree)
    hardcoded = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and id(node) not in keep and CJK_RE.search(node.value):
            hardcoded.append((node.lineno, node.value[:40]))
    check("代码字面量无硬编码中英文句子", not hardcoded, hardcoded)

    calls = []
    attrs = []
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "print":
            calls.append(node.lineno)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            key = node.value.id + "." + node.attr
            if key in ("os.name", "sys.platform", "platform.system",
                       "shutil.get_terminal_size"):
                attrs.append((node.lineno, key))
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        if isinstance(node, ast.ImportFrom) and not node.level:
            imports.append(node.module or "")
    check("库代码不 print", not calls, calls)
    check("不判断平台/不探测终端", not attrs, attrs)
    check("只导入标准库与本包模块",
          set(imports) <= {"__future__", "math", "unicodedata", "dataclasses",
                           "typing", "i18n", "widths"}, imports)
    check("源文件路径可回查", os.path.isfile(path), path)


def test_budget():
    for rel in ("xlly_harness/cli/layout_width.py",
                "tests/layout_width_test.py"):
        path = os.path.join(ROOT, *rel.split("/"))
        with open(path, "r", encoding="utf-8") as fh:
            source = fh.read()
        check("%s <= 1200 行" % rel, len(source.splitlines()) <= 1200,
              len(source.splitlines()))
        over = []
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = (node.end_lineno or node.lineno) - node.lineno
                if length > 120:
                    over.append((node.name, length))
        check("%s 单函数 <= 120 行" % rel, not over, over)


def main():
    for test in (test_invariants, test_remainder_rule,
                 test_unknown_and_narrow, test_cjk_width,
                 test_cjk_fit_exact, test_fit_ansi, test_i18n_keys,
                 test_budget):
        print("[%s]" % test.__name__)
        test()
    print("\n%d 项失败" % len(FAILS))
    if FAILS:
        print("失败项：" + "；".join(FAILS))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

