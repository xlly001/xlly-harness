#!/usr/bin/env python3
"""渲染宽度一致性回归：钉死「宽度只有一个事实源」。

为什么要有它：
    宽度算错是纯显示层的静默故障——不报错、不打日志，只会让边框参差、
    文本折行、内容被截断。本会话连撞了四次同类问题（思考框收尾行硬压
    60 列、阶段总结行拿 len() 当宽度、工具结果摘要同理、各模块自己算
    east_asian_width），所以必须把「唯一事实源」这件事钉在测试里。

断言五件事：
    1. 同一思考框内所有行等宽，且不超终端宽度（多档宽度都要满足）
    2. 阶段总结行不超终端宽度（含 3 列缩进）
    3. cli/ 下除 widths.py 外，没有第二处在读 east_asian_width
    4. cli/ 下没有把 len() 当显示宽度用的地方
    5. 宽度文件（widths.py / 本文件）的混合行尾不被自动脚本整文件归一化
"""
import io
import os
import re
import sys
import contextlib
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["XLLY_FORCE_COLOR"] = "1"

CLI = os.path.join(ROOT, "xlly_harness", "cli")
fails = []


def check(name, cond, extra=""):
    print("  %-44s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


def _render(cols, points=None):
    """在指定终端宽度下渲染一轮思考 + 收尾，返回纯文本。"""
    from xlly_harness.cli import repl as R
    from xlly_harness.cli import turn_render as TR
    from xlly_harness.cli.widths import sw
    TR._tw = lambda: cols
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        R._print_event("thinking", {"text": ""})
        R._print_event("reasoning", {"text": "第一行中文思考内容，用来量宽度。" + chr(10)})
        R._print_event("reasoning", {"text": "第二行也是中文，宽度基准必须一致。" + chr(10)})
        if points:
            R._print_event("thinking_done", {"text": "完成", "points": points})
        else:
            R._print_event("content", {"text": "正文开始了。"})
    return sw(buf.getvalue())


def t_frame_uniform():
    from xlly_harness.cli.widths import dw
    for cols in (120, 100, 80, 72, 66, 60, 44, 36):
        plain = _render(cols)
        # [2026-10-04] 只统计框内行：框外的「阶段总结」要点行本来就
        # 比框短，混进来会误报不等宽。
        rows = [l for l in plain.split(chr(10))
                if l.strip() and l.lstrip()[0] in ("\u256d", "\u2570", "\u2502")]
        assert rows, "终端 %d 列：没有任何输出" % cols
        widths = sorted({dw(l) for l in rows})
        check("框内等宽 @ %d 列" % cols, len(widths) == 1,
              "行宽 %s" % widths)
        worst = max(widths)
        check("不超终端宽 @ %d 列" % cols, worst <= cols,
              "最宽 %d / 终端 %d" % (worst, cols))


def t_points_width():
    from xlly_harness.cli.widths import dw
    LONG = ("这是一条很长的中文要点，用来验证截断到底是不是按显示宽度算的，"
            "如果按字符数算就会漏掉一半宽度。")
    for cols in (120, 72, 60, 44):
        plain = _render(cols, points=[LONG, LONG, LONG])
        worst = max((dw(l) for l in plain.split(chr(10)) if l.strip()), default=0)
        check("要点行不超宽 @ %d 列" % cols, worst <= cols,
              "最宽 %d" % worst)


def t_emoji_cluster_width():
    """[2026-11-10] 字素簇宽度：emoji 必须按「整簇」计，不能逐码点相加。

    六条红线逐条断言（前两条是旧缺陷，后四条是「错因对果 / 因对果对」的
    回归护栏——改猛了会从 2 掉到 1/0 或把半角字符升成 2 列）。

    VS15/VS16 裁决（owner 2026-11-10，见 DW-FIX-BRIEF §5 裁决记录）：
        语义优先，**无同值要求**。`❤️`=2、`❤`=1 是 Unicode / wcwidth 的
        正确结果；把 `❤` 抬到 2 是拿数值对齐制造新的宽度错误，明确禁止。
        任务文本里「两者要一致」只约束「变体选择符有确定语义」，不约束数值。
    """
    from xlly_harness.cli.widths import dw, pad, trunc
    cases = [
        # (名称, 输入, 期望, 说明)
        ("ZWJ 家庭 emoji", "\U0001F469\u200D\U0001F469\u200D"
                            "\U0001F467\u200D\U0001F466", 2, "旧值 11"),
        ("肤色修饰符", "\U0001F44D\U0001F3FD", 2, "旧值 4"),
        ("VS16 红心", "\u2764\uFE0F", 2,
         "错因对果，必须仍为 2（owner 裁决：语义优先，无同值要求）"),
        ("国旗 RI 对", "\U0001F1E8\U0001F1F3", 2, "错因对果，必须仍为 2"),
        ("韩文谚文", "\uD55C", 2, "因对果对，不得被合并逻辑误伤"),
        ("半角片假名", "\uFF71", 1, "因对果对，不得被升成 2 列"),
        # 扩展护栏：防「修一个坏三个」
        ("孤立 RI", "\U0001F1E8", 1, "落单的区域指示符"),
        ("裸红心（无 VS16）", "\u2764", 1,
         "文本型 presentation 为 1（owner 裁决：语义优先，不得抬到 2）"),
        ("裸红心 + VS15", "\u2764\uFE0E", 1, "文本型变体选择符不升宽"),
        ("组合重音", "e\u0301", 1, "组合标记 0 列，旧行为不得回退"),
        ("键帽（带 VS16）", "1\uFE0F\u20E3", 2, "旧值 3，键帽整簇 2 列"),
        ("键帽（不带 VS16）", "1\u20E3", 2, "旧值 2，修复后不得减少"),
        ("子区域旗帜 tag 序列", "\U0001F3F4\U000E0067\U000E0062"
                                "\U000E0073\U000E0063\U000E0074\U000E007F",
         2, "旧值 8"),
        ("ZWJ 情侣（中间夹非宽基字符）", "\U0001F468\u200D\u2764\uFE0F"
                                        "\u200D\U0001F468", 2, "整簇一个字形"),
        ("制表符既有约定", "\t", 1, "控制字符仍按 1 列"),
    ]
    for name, text, want, note in cases:
        got = dw(text)
        check("%s = %d" % (name, want), got == want, "实得 %d（%s）" % (got, note))
    # ANSI 包裹后宽度不变（plain 前置不变）
    ansi = "\x1b[31m\U0001F469\u200D\U0001F469\u200D\U0001F467\u200D\U0001F466\x1b[0m"
    check("ANSI 包裹的 ZWJ 簇 = 2", dw(ansi) == 2, "实得 %d" % dw(ansi))
    # 下游：trunc / pad 走同一个 dw，必须跟着正确
    fam = "\U0001F469\u200D\U0001F469\u200D\U0001F467\u200D\U0001F466"
    check("trunc(ZWJ 家庭, 2) 不丢字", trunc(fam, 2) == fam, repr(trunc(fam, 2)))
    check("pad(👍🏽, 4) 补 2 空格", pad("\U0001F44D\U0001F3FD", 4)
          == "\U0001F44D\U0001F3FD  ", repr(pad("\U0001F44D\U0001F3FD", 4)))
    # [2026-11-10 修] trunc 原实现逐码点累加，前缀比整簇窄时切在簇中间：
    # 旗标切成 "🇨…"、红心切成 "❤️" 的半截。切点改钉在 cluster_end 上。
    flag = "\U0001F1E8\U0001F1F3"
    check("trunc(国旗×2, 2) 不劈旗", trunc(flag * 2, 2) == "…",
          repr(trunc(flag * 2, 2)))
    check("trunc(红心 VS16 ×2, 3) 不丢 VS16",
          trunc("\u2764\uFE0F" * 2, 3) == "\u2764\uFE0F…",
          repr(trunc("\u2764\uFE0F" * 2, 3)))
    check("trunc 与 dw 同尺：结果宽度 <= 预算",
          all(dw(trunc(x, w)) <= w
              for x in (flag * 2, "\u2764\uFE0F" * 2, fam * 2)
              for w in (1, 2, 3, 4, 5)))
    # 补齐四态：0 / False / None 按字面宽度，不当「空」
    check("pad(0, 3) 按字面宽补", pad(0, 3) == "0  ", repr(pad(0, 3)))
    check("pad(None, 5) 按字面宽补", pad(None, 5) == "None ", repr(pad(None, 5)))


def t_eol_contract():
    """[2026-11-10] 行尾契约：宽度文件是「混合行尾」，禁止整文件归一化。

    事故记录：反例注入脚本用 ``read_text`` / ``write_text`` 回写 widths.py，
    把原有 30 行 CRLF 拉平成 LF，制造了 30 行纯格式 diff；事后用 difflib 按
    HEAD 行尾逐行还原。约束：任何回写这两个文件的脚本必须**按原行尾读写**——
    读前记 CRLF 计数、写后复比，计数下降即视为破坏，必须还原后再提交。
    """
    for rel, floor in (("xlly_harness/cli/widths.py", 30),
                       ("tests/render_width_test.py", 1)):
        path = os.path.join(ROOT, rel)
        try:
            crlf = open(path, "rb").read().count(b"\r\n")
        except OSError as exc:
            check("%s 可读" % rel, False, str(exc))
            continue
        check("%s 保留 CRLF 行尾（>=%d）" % (rel, floor), crlf >= floor,
              "实得 %d；若确属有意改动请同步下调本护栏下限" % crlf)


def _ea_hits_in_source(src):
    """返回 ``east_asian_width`` 出现在**代码**里的行号（注释/字符串不算）。

    [2026-11-10 修] 原实现只跳过以 ``#`` 开头的行，文档字符串里提到
    ``east_asian_width`` 也会被判红——「说明自己在用哪套口径」的散文被当成
    第二套宽度表，两个真实的注释命中（tui_tool_badge / progress_bar）让这条
    守卫长期红着，红灯失去了指向。改为按 tokenize 只扫代码 token：真正的
    调用照旧判红，散文不再误报。解析失败时退回逐行扫描（宁可误报，不漏报）。
    """
    try:
        hits = []
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in (tokenize.COMMENT, tokenize.STRING):
                continue
            if "east_asian_width" in tok.string:
                hits.append(tok.start[0])
        return hits
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return [i for i, l in enumerate(src.split("\n"), 1)
                if "east_asian_width" in l and not l.strip().startswith("#")]


def t_single_source():
    """cli/ 下除 widths.py 外，不应再有第二处读 east_asian_width。

    [2026-11-10] 常驻守卫（`main()` 的 §5 每次必跑），扫描范围是**整个
    `cli/`**（递归），不只是 composer。同时断言「确实扫到了文件」：一个零
    文件的扫描器永远返回「无越界」，那是常量不是守卫。
    """
    check("守卫自检：代码判红 / 注释与文档字符串不误报",
          _ea_hits_in_source("w = unicodedata.east_asian_width(c)\n") == [1]
          and _ea_hits_in_source("# east_asian_width 的宽字类\n") == []
          and _ea_hits_in_source('"""文档里提到 east_asian_width。"""\n') == [],
          "注入代码行 -> 判红；散文 -> 不误报")
    offenders = []
    scanned = 0
    for root, dirs, files in os.walk(CLI):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if not fn.endswith(".py") or fn == "widths.py":
                continue
            p = os.path.join(root, fn)
            scanned += 1
            src = open(p, encoding="utf-8", errors="replace").read()
            for i in _ea_hits_in_source(src):
                offenders.append("%s:%d" % (os.path.relpath(p, ROOT), i))
    check("east_asian_width 只有 widths.py 在算",
          not offenders, "越界：%s ｜ 扫描 %d 个 .py" % (offenders[:5], scanned))
    check("单源扫描非空（覆盖整个 cli/）", scanned >= 10,
          "扫描 %d 个 .py（CLI=%s）" % (scanned, os.path.relpath(CLI, ROOT)))


def t_composer_parity():
    """[2026-11-10] composer 的簇宽度必须与 ``widths.dw`` 同构。

    反例：``a\\u200d中``（ASCII 基字符 + ZWJ + 宽字符尾）。
    旧 ``cluster_width`` 对簇内所有非零宽字符取 ``max()`` -> 2；``widths`` 明写
    「簇内宽度由**首个基字符**决定」-> 1。两者不一致时，输入框光标列与实际渲染
    列会错开一格（下拉/退格/行尾可见）。本用例守住「只有一套簇宽度规则」。
    """
    from xlly_harness.cli import tui_composer_multiline as CM
    from xlly_harness.cli.widths import dw
    samples = ["a\u200d中", "a\u200d", "中\u200da",
               "\U0001F469\u200D\U0001F469\u200D\U0001F467\u200D\U0001F466",
               "\U0001F44D\U0001F3FD", "\u2764\uFE0F", "\U0001F1E8\U0001F1F3",
               "e\u0301", "中文", "abc"]
    diffs = []
    for s in samples:
        for cl in CM.clusters(s):
            if cl == "\n":
                continue
            if CM.cluster_width(cl) != dw(cl):
                diffs.append("%r composer=%d dw=%d"
                             % (cl, CM.cluster_width(cl), dw(cl)))
    check("簇宽度与 widths.dw 同构", not diffs, "；".join(diffs[:4]))
    check("ASCII 基 + ZWJ + 宽字符尾 = 1（旧实现 2）",
          CM.cluster_width("a\u200d中") == 1, "实得 %d" % CM.cluster_width("a\u200d中"))
    text = "a\u200d中b"
    check("cells() = 逐簇之和（wrap/cursor 依赖这条）",
          CM.cells(text) == sum(dw(cl) for cl in CM.clusters(text)),
          "实得 %d" % CM.cells(text))


def t_no_len_as_width():
    """cli/ 下不应有 len(x) 参与宽度比较的写法。"""
    # [2026-10-09 修] 原正则把 limit 也算宽度变量，且 [a-z_]*(w|...) 会命中
    # 任何以 w 结尾的名字（max_show 就被误伤了）。实测 3 处报警全是
    # 「列表条数」判断（len(items) >= limit 分页、len(cands) > max_show），
    # 与显示宽度无关。这里只认真正的宽度变量名，并加词边界。
    pat = re.compile(r"len\([^)]*\)\s*[<>]=?\s*_?(w|width|body_w|avail|cols)\b")
    offenders = []
    for root, dirs, files in os.walk(CLI):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if not fn.endswith(".py"):
                continue
            p = os.path.join(root, fn)
            for i, l in enumerate(open(p, encoding="utf-8", errors="replace")
                                  .read().split("\n"), 1):
                s = l.strip()
                if s.startswith("#"):
                    continue
                if pat.search(s):
                    offenders.append("%s:%d %s" % (os.path.relpath(p, ROOT), i, s[:60]))
    check("没有把 len() 当显示宽度用", not offenders,
          "越界：%s" % offenders[:3])


def main():
    print("=" * 62)
    print("渲染宽度一致性回归")
    print("=" * 62)
    print()
    print("[1. 思考框等宽性]")
    t_frame_uniform()
    print()
    print("[2. 阶段总结行不超宽]")
    t_points_width()
    print()
    print("[3. 字素簇宽度（emoji）]")
    t_emoji_cluster_width()
    print()
    print("[4. 行尾契约（防整文件归一化）]")
    t_eol_contract()
    print()
    print("[5. 宽度事实源唯一性]")
    t_single_source()
    t_composer_parity()
    print("[6. 禁用 len() 当宽度]")
    t_no_len_as_width()
    print()
    if fails:
        print("结果：失败 %d 项 -> %s" % (len(fails), "；".join(fails)))
        return 1
    print("结果：全部通过——宽度只有一个事实源，框内等宽、不溢出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
