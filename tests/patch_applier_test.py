# -*- coding: utf-8 -*-
"""`core.patch_applier` 严格语义回归（2026-11-10）。

钉死的七条（逐条对应一个测试段）
--------------------------------
1. 绝不模糊匹配：上下文不符 -> `context_mismatch`，给 hunk 序号 / 行号 / 期望 / 实际；
2. 原子性：任一处失败，返回的原文与输入**逐字节相等**；
3. hunk 偏移允许，但只能由「上下文唯一命中」确定；多处命中 -> `ambiguous_context`；
4. 行尾保留：`\\r\\n` 与 `\\n` 各跑一遍，逐字节断言；**混排**文本里未被覆盖
   的行逐字节不变，绝不静默归一；
5. 末行无换行（`\\ No newline at end of file`）单独处理，不悄悄补换行；
6. `bad_patch` 与 `context_mismatch` / `ambiguous_context` 的 code 分开；
7. 本模块不写文件：静态扫 AST，确认无 `open` / `.write` / I-O 依赖；
8. 纯插入按「插到第 N 行之前」落点，N 越界（含 0）报错，不夹到末行、不追加；
9. `line_no` 基准钉在「该 hunk 应用之前」的文档，用「前一个 hunk 增行」对照验证。

纯内存：测试**不创建、不修改任何仓库文件**（只在末尾只读打开模块源码做 AST 断言）。
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.core import patch_applier as PA  # noqa: E402

FAILS = []
CHECKS = [0]


def check(name, cond, detail=""):
    CHECKS[0] += 1
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def check_fails(name, result, src, code, **fields):
    """失败路径的统一断言：code 对、原文逐字节不变、附加定位字段对。"""
    check(name + "：code=" + code, result.code == code,
          "%s / %s" % (result.code, result.reason))
    check(name + "：原文逐字节不变",
          result.text.encode("utf-8") == src.encode("utf-8"),
          repr(result.text))
    for field, want in fields.items():
        got = getattr(result, field)
        check(name + "：" + field, got == want, "got=%r want=%r" % (got, want))


# ── 1. 基本修改 ───────────────────────────────────────────────
def t1_basic():
    print("[1] 基本修改：单 hunk 多行变化")
    src = "line1\nold2\nline3\n"
    diff = ("--- a/f.txt\n+++ b/f.txt\n@@ -1,3 +1,4 @@\n"
            " line1\n-old2\n+new2\n line3\n+line4\n")
    res = PA.apply_unified_diff(src, diff)
    check("成功", res.ok, res.reason)
    check("结果文本", res.text == "line1\nnew2\nline3\nline4\n", repr(res.text))
    check("hunk 数", res.hunks == 1, res.hunks)
    check("新增/删除计数", (res.added, res.removed) == (2, 1),
          (res.added, res.removed))


# ── 2. hunk 偏移由上下文唯一命中确定 ─────────────────────────
def t2_offset():
    print("[2] 偏移：前面 hunk 改了行数，后面的头行号不再准确仍能落位")
    src = "a\nb\nc\nd\ne\nf\n"
    # hunk1 把 b 换成两行（行数 +1），hunk2 头里仍写 -5，真实已在第 6 行。
    diff = ("@@ -2,1 +2,2 @@\n-b\n+B1\n+B2\n"
            "@@ -5,1 +6,2 @@\n-e\n+E\n+E2\n")
    res = PA.apply_unified_diff(src, diff)
    check("成功", res.ok, res.reason)
    check("两处都落位", res.text == "a\nB1\nB2\nc\nd\nE\nE2\nf\n", repr(res.text))
    check("hunk 数 2", res.hunks == 2, res.hunks)


# ── 3. 上下文不匹配：整条拒绝 + 定位信息 ─────────────────────
def t3_context_mismatch():
    print("[3] 上下文不匹配：整条拒绝，给出 hunk / 行号 / 期望 / 实际")
    src = "line1\nDIFFERENT\nline3\n"
    diff = "@@ -1,3 +1,3 @@\n line1\n-old2\n+new2\n line3\n"
    res = PA.apply_unified_diff(src, diff)
    check_fails("不匹配", res, src, PA.CODE_CONTEXT_MISMATCH,
                hunk_index=1, line_no=2, expected="old2",
                actual="DIFFERENT", actual_present=True)

    print("      · 期望行越过文件末尾时 actual_present=False")
    res2 = PA.apply_unified_diff(src, "@@ -9,1 +9,1 @@\n-ghost\n+ghost2\n")
    check_fails("越界期望行", res2, src, PA.CODE_CONTEXT_MISMATCH,
                hunk_index=1, line_no=9, expected="ghost",
                actual="", actual_present=False)


# ── 4. 原子性：前一个 hunk 合法、后一个不合法 ────────────────
def t4_atomic():
    print("[4] 原子性：hunk1 合法 + hunk2 不合法 -> 一个都不应用")
    src = "a\nb\nc\n"
    diff = ("@@ -1,1 +1,1 @@\n-a\n+A\n"
            "@@ -3,1 +3,1 @@\n-zzz\n+Z\n")
    res = PA.apply_unified_diff(src, diff)
    check_fails("多 hunk 失败", res, src, PA.CODE_CONTEXT_MISMATCH,
                hunk_index=2, line_no=3, expected="zzz", actual="c")
    check("hunk1 的改动没有泄漏", "A" not in res.text, repr(res.text))


# ── 5. 上下文多处命中：拒绝猜 ────────────────────────────────
def t5_ambiguous():
    print("[5] 歧义：同一上下文出现两次 -> ambiguous_context，不取第一个")
    src = "x\ny\nx\ny\n"
    diff = "@@ -1,2 +1,2 @@\n x\n-y\n+Y\n"
    res = PA.apply_unified_diff(src, diff)
    check_fails("歧义", res, src, PA.CODE_AMBIGUOUS_CONTEXT,
                hunk_index=1, line_no=1, matches=2, positions=(1, 3))
    check("未落到第一处（原文不含 Y）", "Y" not in res.text, repr(res.text))


# ── 6. 行尾保留：CRLF / LF 各一遍，逐字节断言 ───────────────
def t6_eol():
    print("[6] 行尾保留：CRLF 原文 + LF 补丁；LF 原文 + CRLF 补丁")
    lf_diff = "@@ -1,2 +1,2 @@\n line1\n-old2\n+new2\n"

    src_crlf = "line1\r\nold2\r\n"
    res = PA.apply_unified_diff(src_crlf, lf_diff)
    want_crlf = "line1\r\nnew2\r\n"
    check("CRLF 成功", res.ok, res.reason)
    check("CRLF 逐字节", res.text.encode() == want_crlf.encode(), repr(res.text))

    src_lf = "line1\nold2\n"
    crlf_diff = lf_diff.replace("\n", "\r\n")
    res2 = PA.apply_unified_diff(src_lf, crlf_diff)
    want_lf = "line1\nnew2\n"
    check("LF 成功", res2.ok, res2.reason)
    check("LF 逐字节", res2.text.encode() == want_lf.encode(), repr(res2.text))


# ── 7. 末行无换行：单独处理，不悄悄补 ───────────────────────
def t7_no_eol():
    print("[7] 末行无换行（\\ No newline at end of file）")
    src = "a\nb\nc"

    mid = "@@ -1,1 +1,1 @@\n-a\n+A\n"
    res = PA.apply_unified_diff(src, mid)
    check("中部改动后仍无尾部换行", res.ok and res.text == "A\nb\nc",
          repr(res.text))

    tail = ("@@ -3,1 +3,1 @@\n-c\n\\ No newline at end of file\n"
            "+C\n\\ No newline at end of file\n")
    res2 = PA.apply_unified_diff(src, tail)
    check("改末行：仍无尾部换行", res2.ok and res2.text == "a\nb\nC",
          repr(res2.text))

    add_tail = ("@@ -2,2 +2,3 @@\n b\n c\n\\ No newline at end of file\n"
                "+d\n\\ No newline at end of file\n")
    res3 = PA.apply_unified_diff(src, add_tail)
    check("末尾追加：仍无尾部换行", res3.ok and res3.text == "a\nb\nc\nd",
          repr(res3.text))

    print("      · 原文有尾部换行、补丁却说末行无换行 -> 语境不匹配")
    res4 = PA.apply_unified_diff("a\nb\nc\n", tail)
    check_fails("末行状态冲突", res4, "a\nb\nc\n", PA.CODE_CONTEXT_MISMATCH,
                hunk_index=1, reason="eof_newline_mismatch")

    print("      · 新侧「无末行换行」落在文本中间 -> 拒绝（否则两行粘连）")
    mid_marker = "@@ -1,0 +1,2 @@\n+x\n+y\n\\ No newline at end of file\n"
    res5 = PA.apply_unified_diff(src, mid_marker)
    check_fails("中部无换行标记", res5, src, PA.CODE_CONTEXT_MISMATCH,
                hunk_index=1, reason="eof_newline_mismatch")


# ── 8. 语法错误：bad_patch（与语义错误分开） ────────────────
def t8_bad_patch():
    print("[8] 语法错误一律 bad_patch，且原文不变")
    src = "a\nb\n"
    cases = [
        ("空补丁", "", "empty_patch"),
        ("没有 @@ 头", "--- a/f\n+++ b/f\n hello\n", "no_hunk_header"),
        ("计数不符", "@@ -1,2 +1,1 @@\n a\n", "count_mismatch"),
        ("行首非法", "@@ -1,1 +1,1 @@\n?a\n", "bad_line_prefix"),
        ("hunk 内空行", "@@ -1,2 +1,2 @@\n a\n\n", "blank_line_in_hunk"),
        ("多文件", "@@ -1,1 +1,1 @@\n-a\n+A\n--- a/g\n+++ b/g\n",
         "multi_file"),
        ("无换行标记悬空", "@@ -1,1 +1,1 @@\n\\ No newline at end of file\n-a\n+A\n",
         "dangling_no_newline"),
        ("无换行标记不在末行",
         "@@ -1,2 +1,2 @@\n a\n\\ No newline at end of file\n-b\n+B\n",
         "no_newline_not_last"),
        ("hunk 外垃圾行", "@@ -1,1 +1,1 @@\n-a\n+A\nzzz\n",
         "trailing_garbage"),
    ]
    for label, diff, reason in cases:
        res = PA.apply_unified_diff(src, diff)
        check_fails(label, res, src, PA.CODE_BAD_PATCH, reason=reason)
    check("bad_patch 与 context_mismatch 是不同 code",
          PA.CODE_BAD_PATCH != PA.CODE_CONTEXT_MISMATCH)


# ── 9. 纯插入 / 纯删除 ─────────────────────────────────────
def t9_insert_delete():
    print("[9] 纯插入与纯删除（旧侧为空时按「插到第 N 行之前」落点）")
    src = "a\nb\n"
    res = PA.apply_unified_diff(src, "@@ -1,0 +1,1 @@\n+head\n")
    check("插到第 1 行之前（文件头）", res.ok and res.text == "head\na\nb\n",
          repr(res.text))

    res1 = PA.apply_unified_diff(src, "@@ -3,0 +4,1 @@\n+tail\n")
    check("插到第 len+1 行之前（末尾）",
          res1.ok and res1.text == "a\nb\ntail\n", repr(res1.text))

    res2 = PA.apply_unified_diff("a\nb\nc\n", "@@ -2,1 +1,0 @@\n-b\n")
    check("删中间一行", res2.ok and res2.text == "a\nc\n", repr(res2.text))

    res3 = PA.apply_unified_diff("a\nb\nc\n",
                                 "@@ -2,2 +1,1 @@\n b\n-c\n")
    check("删到文件尾：末行仍有换行", res3.ok and res3.text == "a\nb\n",
          repr(res3.text))

    res4 = PA.apply_unified_diff("a\nb\n", "@@ -1,2 +0,0 @@\n-a\n-b\n")
    check("删空全文", res4.ok and res4.text == "", repr(res4.text))

    # 越界：非空源文本的 N=0 与 N>len+1 都必须报错，不夹到末行也不追加
    for bad_n in (4, 99):
        res_bad = PA.apply_unified_diff(src, "@@ -%d,0 +1,1 @@\n+x\n" % bad_n)
        check_fails("插入点越界 N=%d" % bad_n, res_bad, src,
                    PA.CODE_CONTEXT_MISMATCH, hunk_index=1, line_no=bad_n,
                    reason="insert_offset_out_of_range")

    # 空文本是唯一放行 `-0,0` 的场合：git 新建文件就是这个形式
    empty = ""
    three = "@@ -0,0 +1,3 @@\n+a\n+b\n+c\n"
    res_e0 = PA.apply_unified_diff(empty, three)
    check("空文本 + -0,0：成功", res_e0.ok, res_e0.reason)
    check("空文本 + -0,0：三行", res_e0.text == "a\nb\nc\n", repr(res_e0.text))
    check("空文本 + -0,0：增 3 删 0", (res_e0.added, res_e0.removed) == (3, 0),
          (res_e0.added, res_e0.removed))

    # 空文本上 `-1,0` 与 `-0,0` 等价（证明不是靠宽容匹配碰上的）
    res_e1 = PA.apply_unified_diff(empty, three.replace("-0,0", "-1,0"))
    check("空文本 + -1,0：同样成功且同结果",
          res_e1.ok and res_e1.text == res_e0.text, repr(res_e1.text))

    # 非空文本写 -0,0：生成方以为文件不存在，认知不一致 -> 拒绝
    res_n0 = PA.apply_unified_diff(src, "@@ -0,0 +1,1 @@\n+x\n")
    check_fails("非空文本 + -0,0", res_n0, src, PA.CODE_CONTEXT_MISMATCH,
                hunk_index=1, line_no=0,
                reason="insert_offset_out_of_range")

    # 与上一条形成对照：非空文本写 -1,0 是合法的「插到文件头」
    res_n1 = PA.apply_unified_diff(src, "@@ -1,0 +1,1 @@\n+x\n")
    check("非空文本 + -1,0：成功插到文件头",
          res_n1.ok and res_n1.text == "x\na\nb\n", repr(res_n1.text))

    # 负行号在统一 diff 语法里不可表示，只能落在解析阶段
    res_neg = PA.apply_unified_diff(src, "@@ --1,0 +1,1 @@\n+x\n")
    check_fails("负行号不可表示", res_neg, src, PA.CODE_BAD_PATCH,
                reason="no_hunk_header")


# ── 10. i18n 词条块：10 语种齐全 + 占位符一致 ───────────────
def t10_i18n():
    print("[10] i18n 词条块：10 语种齐全、占位符跨语种一致")

    def placeholders(entry_text):
        import string
        return sorted(part[1] for part in string.Formatter().parse(entry_text)
                      if part[1])

    check("词条 key 覆盖全部 code",
          set(PA.GLOSSARY) == set(PA.I18N_KEYS.values()),
          sorted(PA.GLOSSARY))
    check("语种表 10 个", len(PA.LANGS) == 10, PA.LANGS)
    for entry_key in sorted(PA.GLOSSARY):
        item = PA.GLOSSARY[entry_key]
        missing = [lang for lang in PA.LANGS if not item.get(lang)]
        check(entry_key + "：无缺语种", not missing, missing)
        base = placeholders(item["zh"])
        bad = [lang for lang in PA.LANGS
               if placeholders(item.get(lang, "")) != base]
        check(entry_key + "：占位符一致", not bad, bad)
        check(entry_key + "：en 不含中文",
              not any("\u4e00" <= ch <= "\u9fff" for ch in item["en"]),
              item["en"])


# ── 11. 不写文件：AST 层面确认无 I-O ───────────────────────
def t11_no_io():
    print("[11] 不写文件：模块无 open / .write / os / io 依赖")
    path = os.path.join(ROOT, "xlly_harness", "core", "patch_applier.py")
    with open(path, "r", encoding="utf-8") as handle:   # 只读，仅测试用
        tree = ast.parse(handle.read(), filename=path)
    io_modules = set()
    io_calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in ("os", "io", "pathlib", "shutil"):
                    io_modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] in ("os", "io", "pathlib", "shutil"):
                io_modules.add(node.module or "")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "open":
                io_calls.append("open@%d" % node.lineno)
            elif isinstance(func, ast.Attribute) and func.attr in (
                    "write", "writelines", "remove", "unlink"):
                io_calls.append("%s@%d" % (func.attr, node.lineno))
    check("无 I-O 模块依赖", not io_modules, sorted(io_modules))
    check("无 open / 写调用", not io_calls, io_calls)


def t12_line_no_basis():
    print("[12] line_no 基准：前一个 hunk 增行后，报错行号按「该 hunk 应用前」的文档计")
    src = "a\nb\nc\n"
    # hunk1 在文件头插一行（注意：纯插入按「插到第 1 行之前」），文档变
    # head/a/b/c；hunk2 头里仍写 -3，此刻第 3 行是 b（原始输入第 3 行是 c）。
    diff = ("@@ -1,0 +1,1 @@\n+head\n"
            "@@ -3,1 +4,1 @@\n-zzz\n+Z\n")
    res = PA.apply_unified_diff(src, diff)
    check_fails("第二个 hunk 失败", res, src, PA.CODE_CONTEXT_MISMATCH,
                hunk_index=2, line_no=3, expected="zzz", actual="b")
    check("原始输入第 3 行确实是 c（证明用的不是原始行号）",
          src.split("\n")[2] == "c", src.split("\n")[2])


def t13_mixed_eol():
    print("[13] 混排行尾：未覆盖行逐字节不变，不静默归一")
    src = "a\r\nb\nc\r\n"

    res = PA.apply_unified_diff(src, "@@ -2,1 +2,1 @@\n-b\n+B\n")
    check("成功", res.ok, res.reason)
    check("逐字节", res.text.encode() == "a\r\nB\nc\r\n".encode(), repr(res.text))
    check("CRLF 计数仍为 2（未被归一）", res.text.count("\r\n") == 2,
          res.text.count("\r\n"))
    check("被替换行沿用原风格（b 原本是 LF）", res.text == "a\r\nB\nc\r\n",
          repr(res.text))

    res2 = PA.apply_unified_diff(src, "@@ -1,1 +1,1 @@\n-a\n+A\n")
    check("换掉 CRLF 行：仍是 CRLF，邻行 LF 不被带走",
          res2.ok and res2.text == "A\r\nb\nc\r\n", repr(res2.text))

    res3 = PA.apply_unified_diff(src, "@@ -2,1 +2,1 @@\n b\n")
    check("纯上下文 hunk：整段逐字节不变",
          res3.ok and res3.text.encode() == src.encode(), repr(res3.text))


def main():
    print("[*] core.patch_applier 严格语义（纯内存）")
    t1_basic()
    t2_offset()
    t3_context_mismatch()
    t4_atomic()
    t5_ambiguous()
    t6_eol()
    t7_no_eol()
    t8_bad_patch()
    t9_insert_delete()
    t10_i18n()
    t11_no_io()
    t12_line_no_basis()
    t13_mixed_eol()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("core.patch_applier 测试全部通过（%d 项断言，纯内存）" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
