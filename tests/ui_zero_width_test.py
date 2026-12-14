# -*- coding: utf-8 -*-
"""零宽序列边界解析器 + 五处统一（R136.67 / AC136.67.1–.4）。

故障背景：旧实现用一条正则只认 CSI 与 OSC8，APC（Kitty `ESC _ G`）、
OSC 1337（iTerm2 inline image）、DCS（Sixel `ESC P`）被当作**可见字符**。
图形块一旦进帧，换行/裁剪会按可见列累加并在序列中间下刀，终端就把后半截
当文字打印出来（残码）；鼠标命中矩形与复制文本也跟着错位。

本测试钉住的是「用户能观察到的四条不变量」，不看内部实现：
  Z1  六类序列（CSI/OSC/OSC1337/APC/DCS/PM/SOS）宽度一律为 0；
  Z2  折行不切断、不复制、不丢失任何序列；
  Z3  裁剪任意列宽都只切可见文本，序列要么整段在、要么整段不在；
  Z4  命中矩形（列 → 字符下标）在含/不含图形序列两种情况下完全一致；
  Z5  复制文本逐字节一致，图形块贡献 0 个字符；
  Z6  未终止序列整段吃掉，plain 结果里不可能残留半截转义；
  Z7  C1（8 位）形式的 CSI/OSC/DCS 同样零宽。

运行：python tests/ui_zero_width_test.py
"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.cli import ui_spec as U           # noqa: E402
from xlly_harness.cli import widths as W           # noqa: E402
from xlly_harness.cli import tui_text as TT        # noqa: E402
from xlly_harness.cli import ui_text as UT         # noqa: E402
from xlly_harness.cli import tui_msgview as MV     # noqa: E402
from xlly_harness.cli import tui_toolcard as TC    # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


#: 每类序列一个代表；payload 里故意放 `x`/`G`/`]` 等「像文字」的字节，
#: 旧实现会把它们算进宽度。
CASES = {
    "CSI":          "\x1b[38;2;1;2;3m",
    "CSI_clear":    "\x1b[2K",
    "OSC8":         "\x1b]8;;https://example.org/x\x1b\\",
    "OSC_title":    "\x1b]0;title\x07",
    "OSC1337":      "\x1b]1337;File=inline=1;size=9:QUJD\x1b\\",
    "APC_kitty":    "\x1b_Gi=1,a=T,f=100;QUJD\x1b\\",
    "DCS_sixel":    "\x1bPq#0;2;0;0;0#0~~-~-\x1b\\",
    "PM":           "\x1b^private\x1b\\",
    "SOS":          "\x1bXstring\x1b\\",
    "ESC_2byte":    "\x1b(B",
}

C1_CASES = {
    "C1_CSI":       "\x9b31m",
    "C1_OSC":       "\x9d0;t\x9c",
    "C1_DCS":       "\x90q#0~~\x9c",
    "C1_APC":       "\x9f_G;QUJD\x9c",
}


def test_parser_edges():
    print("\n[Z1] 序列边界：六类起止判定 + 零宽")
    for name, seq in CASES.items():
        check("%s 整段被识别" % name, U.seq_end(seq, 0) == len(seq),
              (U.seq_end(seq, 0), len(seq)))
        check("%s 宽度为 0" % name, U.dw(seq) == 0, U.dw(seq))
        check("%s 文本为 0 字符" % name, U.plain(seq) == "", repr(U.plain(seq)))
        check("%s 宽度源一致" % name, W.dw(seq) == 0, W.dw(seq))
        check("%s 剥序列一致" % name, W.sw(seq) == "", repr(W.sw(seq)))
    for name, seq in C1_CASES.items():
        check("%s C1 整段被识别" % name, U.seq_end(seq, 0) == len(seq),
              (U.seq_end(seq, 0), len(seq)))
        check("%s C1 宽度为 0" % name, U.dw(seq) == 0, U.dw(seq))
    # 普通字符不得被误判为序列
    for ch in ("A", "中", "G", "_", "P", "]", "\\", "\x1b"):
        end = U.seq_end(ch, 0)
        ok = (end is None) if ch != "\x1b" else (end == 1)
        check("普通字符 %r 不误判" % ch, ok, end)


def test_unterminated():
    print("\n[Z6] 未终止串式序列：整段吃掉，不留残码")
    for name, raw in (
        ("APC 无 ST", "前\x1b_Gi=1,a=T;QUJD"),
        ("DCS 无 ST", "前\x1bPq#0~~"),
        ("OSC1337 无 ST", "前\x1b]1337;File=inline=1:QUJD"),
        ("孤立 ESC", "前\x1b"),
    ):
        got = U.plain(raw)
        check("%s → 只剩前缀" % name, got == "前", repr(got))
        check("%s 宽度只算前缀" % name, U.dw(raw) == U.dw("前"),
              (U.dw(raw), U.dw("前")))


def test_tokens_roundtrip():
    print("\n[Z1b] token 还原与序列完整性")
    s = "a" + CASES["APC_kitty"] + "中" + CASES["CSI"] + "b"
    toks = U.tokens(s)
    check("token 拼回原文", "".join(t for _, t in toks) == s)
    escs = [t for esc, t in toks if esc]
    check("转义 token 都是完整序列",
          all(U.seq_end(t, 0) == len(t) for t in escs),
          [repr(t) for t in escs if U.seq_end(t, 0) != len(t)])
    check("非转义 token 仍是单字符",
          all(len(t) == 1 for esc, t in toks if not esc))


def test_wrap():
    print("\n[Z2] 折行：不切断、不复制、不丢失序列")
    for seq_name in ("CSI", "OSC8", "OSC1337", "APC_kitty", "DCS_sixel"):
        seq = CASES[seq_name]
        raw = "ab" + seq + "cd" + seq + "ef"
        for width in (1, 2, 3, 4, 5, 6):
            segs = U.split_visible(raw, width)
            joined = "".join(segs)
            # SGR 是「状态」，续行会补；其余是「事件」，必须原样保留两次。
            if seq_name == "CSI":
                check("%s @%d 序列不丢失" % (seq_name, width),
                      joined.count(seq) >= 1, joined.count(seq))
            else:
                check("%s @%d 序列不丢失" % (seq_name, width),
                      joined.count(seq) == 2, joined.count(seq))
            check("%s @%d 无半截序列" % (seq_name, width),
                  all(U.seq_end(t, 0) == len(t)
                      for seg in segs for esc, t in U.tokens(seg) if esc))
            check("%s @%d 可见文本守恒" % (seq_name, width),
                  "".join(U.plain(x) for x in segs) == "abcdef",
                  "".join(U.plain(x) for x in segs))
    # 纯文本折行必须与旧语义逐字节一致（快路径未改）
    check("纯文本折行", TT._wrap_plain("abcdef", 2) == ["ab", "cd", "ef"])
    check("纯文本换行保留", TT._wrap_plain("a\nb", 10) == ["a", "b"])
    check("空串折行", TT._wrap_plain("", 10) == [""])


def test_crop():
    print("\n[Z3] 裁剪：任意列宽只切可见文本，序列整段保留/整段丢弃")
    seq = CASES["APC_kitty"]
    raw = "ab" + seq + "cd"
    visible = "abcd"
    for width in range(0, len(visible) + 3):
        for name, fn in (
            ("ui_spec.trunc", lambda s, w: U.trunc(s, w, ellipsis="")),
            ("tui_text._crop_cols", lambda s, w: TT._crop_cols(s, w)),
        ):
            got = fn(raw, width)
            check("%s @%d 不超宽" % (name, width), U.dw(got) <= width,
                  (U.dw(got), repr(got)))
            check("%s @%d 可见文本是前缀" % (name, width),
                  visible.startswith(U.plain(got)), repr(U.plain(got)))
            check("%s @%d 无半截序列" % (name, width),
                  all(U.seq_end(t, 0) == len(t)
                      for esc, t in U.tokens(got) if esc))
            # 若图形序列在结果里，必须是完整一段（不能只剩 `G...`）
            if seq in raw and U.plain(got) != visible:
                check("%s @%d 未留下裸载荷" % (name, width),
                      "i=1,a=T" not in got or seq in got)


def _col_bounds_equiv(a, b):
    plain_a, plain_b = U.plain(a), U.plain(b)
    bad = []
    for c0 in range(1, U.dw(plain_a) + 3):
        for c1 in range(c0, U.dw(plain_a) + 3):
            sa = TT._col_bounds(plain_a, c0, c1)
            sb = TT._col_bounds(plain_b, c0, c1)
            if sa != sb:
                bad.append((c0, c1, sa, sb))
    return bad


def test_hit_and_copy():
    print("\n[Z4/Z5] 命中矩形 + 复制文本：含/不含图形序列逐字节一致")
    seq = CASES["APC_kitty"]
    without = "前缀 中文 abc 后缀"
    with_g = "前缀 " + seq + "中文 " + seq + "abc 后缀"
    check("可见宽度一致", U.dw(with_g) == U.dw(without),
          (U.dw(with_g), U.dw(without)))
    check("纯文本逐字节一致",
          U.plain(with_g).encode("utf-8") == without.encode("utf-8"),
          repr(U.plain(with_g)))
    bad = _col_bounds_equiv(with_g, without)
    check("命中矩形列区间完全一致", not bad, bad[:3])
    # 光标列：对每个可见前缀，含图形行与纯文本行的「光标所在列」一致
    cursor_bad = []
    for k in range(len(without) + 1):
        target = without[:k]
        j = 0
        while j <= len(with_g) and U.plain(with_g[:j]) != target:
            j += 1
        if j > len(with_g):
            cursor_bad.append((k, "no-prefix"))
            continue
        if U.dw(with_g[:j]) != U.dw(target):
            cursor_bad.append((k, U.dw(with_g[:j]), U.dw(target)))
    check("光标列一致（所有可见前缀）", not cursor_bad, cursor_bad[:3])


def test_marker_not_active():
    print("\n[Z7] 图形哨兵不被当成颜色状态复制到续行")
    m = "\x1b[91;12345m"
    check("哨兵识别", U.is_gfx_marker(m) and not U.is_gfx_marker("\x1b[31m"))
    check("哨兵零宽", U.dw(m) == 0)
    segs = U.split_visible("ab" + m + "cd", 2)
    check("哨兵只出现一次", sum(s.count("\x1b[91;") for s in segs) == 1,
          [repr(s) for s in segs])
    check("哨兵不挡折行", "".join(U.plain(s) for s in segs) == "abcd")


# ═══════════════════════════════════════════════════════
# Z8 字素簇不变量（[2026-11-10] 折行/截断不得按码点下刀）
# ═══════════════════════════════════════════════════════
#: 每一例都是「前缀比整簇窄」：按码点切必然在簇中间停下。
CLUSTER_CASES = {
    "RI×1":       "\U0001F1E8\U0001F1F3",
    "RI×3":       "\U0001F1E8\U0001F1F3" * 3,
    "a+RI":       "a\U0001F1E8\U0001F1F3",
    "heart+VS16": "\u2764\ufe0f",
    "heart×2":    "\u2764\ufe0f" * 2,
    "thumb+skin": "\U0001F44D\U0001F3FD",
    "keycap":     "1\ufe0f\u20e3",
    "zwj-family": "\U0001F468\u200d\U0001F469\u200d\U0001F467",
    "tag-flag":   "\U0001F3F4\U000E0067\U000E0062\U000E0073\U000E0063"
                  "\U000E0074\U000E007F",
}


def _boundaries(s):
    """``s`` 的所有字素簇边界（含 0 与 len(s)）。"""
    out, i = {0}, 0
    while i < len(s):
        i = W.cluster_end(s, i)
        out.add(i)
    return out


def _split_ok(s, w, fn):
    """折行恒等式：每段 ``dw <= w`` + 整簇前进 + 放不下的簇只以占位符出现。"""
    segs = fn(s, w)
    if any(U.dw(x) > w for x in segs):
        return False
    pos, n = 0, len(s)
    for seg in segs:
        vis = U.plain(seg)
        k = 0
        while k < len(vis):
            if pos >= n:
                return False
            j = W.cluster_end(s, pos)
            cluster = s[pos:j]
            if W.dw(cluster) > w:
                if vis[k] != UT._WIDE_PLACEHOLDER:
                    return False
                k += 1
            else:
                if not vis.startswith(cluster, k):
                    return False
                k += len(cluster)
            pos = j
    return pos == n


def _trunc_ok(s, w, fn):
    """截断恒等式：不超宽 + 被截掉的尾巴从簇边界开始。"""
    got = fn(s, w)
    if U.dw(got) > w:
        return False
    body = U.plain(got)
    if body.endswith(U.glyph("ellipsis")):
        body = body[:-1]
    return len(body) in _boundaries(s)


def _legacy_split_visible(text, width):
    """修复前实现（逐 token = 逐码点）。**只用于负向对照**：它必须被判红。"""
    width = max(1, int(width))
    text = str(text)
    if U.dw(text) <= width:
        return [text]
    segs, cur, curw = [], [], 0
    for is_esc, tok in U.tokens(text):
        if is_esc:
            cur.append(tok)
            continue
        c = W.cw(tok)
        if curw + c > width and curw > 0:
            segs.append("".join(cur))
            cur, curw = [], 0
        cur.append(tok)
        curw += c
    if cur:
        segs.append("".join(cur))
    return segs or [""]


def _legacy_trunc(text, width):
    """修复前实现（省略号 + 逐码点累加）。**只用于负向对照**。"""
    width = int(width)
    text = str(text)
    if width <= 0:
        return ""
    if U.dw(text) <= width:
        return text
    ell = U.glyph("ellipsis")
    use_ell = width >= U.dw(ell)
    target = width - U.dw(ell) if use_ell else width
    out, acc = [], 0
    for is_esc, tok in U.tokens(text):
        if is_esc:
            out.append(tok)
            continue
        c = W.cw(tok)
        if acc + c > target:
            break
        out.append(tok)
        acc += c
    return "".join(out) + (ell if use_ell else "")


def test_cluster_invariants():
    print("\n[Z8] 字素簇不变量：折行/截断不按码点下刀")
    bad_split = [(n, w) for n, s in CLUSTER_CASES.items() for w in range(1, 7)
                 if not _split_ok(s, w, U.split_visible)]
    bad_trunc = [(n, w) for n, s in CLUSTER_CASES.items() for w in range(1, 7)
                 if not _trunc_ok(s, w, U.trunc)]
    check("split_visible：每段守预算且只整簇前进", not bad_split, bad_split[:6])
    check("trunc：不超宽且尾部从簇边界起", not bad_trunc, bad_trunc[:6])
    check("单簇超宽 -> 宽度 1 的 ASCII 占位符",
          U.split_visible("\U0001F1E8\U0001F1F3", 1) == [UT._WIDE_PLACEHOLDER]
          and U.dw(UT._WIDE_PLACEHOLDER) == 1,
          U.split_visible("\U0001F1E8\U0001F1F3", 1))
    again = [(n, w, v) for n, s in CLUSTER_CASES.items() for w in range(1, 7)
             for v in range(1, 7)
             if not _split_ok(U.trunc(s, w), v, U.split_visible)]
    check("trunc 结果再折行不劈簇", not again, again[:4])

    # 负向对照：同一判据喂修复前的实现，必须判红——否则「全绿」只是判据恒绿。
    red_split = [(n, w) for n, s in CLUSTER_CASES.items() for w in range(1, 7)
                 if not _split_ok(s, w, _legacy_split_visible)]
    red_trunc = [(n, w) for n, s in CLUSTER_CASES.items() for w in range(1, 7)
                 if not _trunc_ok(s, w, _legacy_trunc)]
    check("负向对照：旧 split_visible 被判红", bool(red_split), red_split[:4])
    check("负向对照：旧 trunc 被判红", bool(red_trunc), red_trunc[:4])
    check("负向对照：整簇溢出（不占位）被判红",
          not _split_ok("\U0001F1E8\U0001F1F3", 1, lambda s, w: [s]),
          "整簇宽 2 / 预算 1")
    check("负向对照覆盖实测的四条错法",
          {("RI×1", 1), ("a+RI", 2)} <= set(red_split)
          and {("heart×2", 3), ("RI×3", 2)} <= set(red_trunc),
          (red_split[:3], red_trunc[:3]))


# ═══════════════════════════════════════════════════════
# Z9 正文折行（[2026-11-10] 保内容、每行守宽、不劈簇）
# ═══════════════════════════════════════════════════════
def _legacy_wrap_plain(text, width):
    """修复前的 ``tui_text._wrap_plain``（快路径逐码点）。

    两用：ASCII 等价比对的基准 + 非 ASCII 负向对照的「坏实现」。
    """
    width = max(1, int(width))
    raw = str(text or "")
    if "\x1b" in raw or any(0x90 <= ord(c) <= 0x9F for c in raw):
        wrapped = []
        for line in raw.split("\n"):
            wrapped.extend(U.split_visible(line, width))
        return wrapped or [""]
    out = []
    for line in raw.split("\n"):
        cur, w = "", 0
        for ch in line:
            c = U.cw(ch)
            if w + c > width and cur:
                out.append(cur)
                cur, w = ch, c
            else:
                cur += ch
                w += c
        out.append(cur)
    return out or [""]


def _wrap_ok(src, w, parts):
    """正文折行恒等式：拼回原文（换行除外）+ 每行只含整簇 + 每行 ``dw <= w``。

    唯一例外：某一整行就是一个簇、且该簇本身宽过 ``w``（``w < 2`` 且有 emoji），
    允许溢出——正文折行保内容，不把用户的字换成占位符。
    """
    flat = src.replace("\n", "")
    if "".join(parts) != flat:
        return False
    pos, n = 0, len(flat)
    for part in parts:
        if W.dw(part) > w and not (part and W.cluster_end(part, 0) == len(part)):
            return False
        k = 0
        while k < len(part):
            if pos >= n:
                return False
            j = W.cluster_end(flat, pos)
            cluster = flat[pos:j]
            if not part.startswith(cluster, k):
                return False
            k += len(cluster)
            pos = j
    return pos == n


def test_wrap_plain_invariants():
    print("\n[Z9] 正文折行 _wrap_plain：保内容、每行守宽、不劈簇")
    body = ("分析已完成 aa\U0001F1E8\U0001F1F3 "
            "bb\U0001F44D\U0001F3FD 继续下一步，确认后合并分支。")
    # 真实调用链①：思考块正文（tui_msgview -> tui_text._wrap_plain）
    m = types.SimpleNamespace(text=body, elapsed=1.0)
    body_lines = MV._thinking_lines(m, 26, expanded=True)[2:]
    # 真实调用链②：工具卡表格的标题/说明行（tui_toolcard -> _wrap_plain）
    card_lines = TC._detail_lines(body, 30, "text")
    for name, lines, w in (("正文(thinking)", body_lines, 20),
                           ("工具卡(说明行)", card_lines, 25)):
        parts = [U.plain(x)[5:] if U.plain(x).startswith("     ") else U.plain(x)
                 for x in lines]
        check("%s：真实调用链守正文折行恒等式" % name, _wrap_ok(body, w, parts),
              [U.plain(x) for x in lines[:4]])

    bad = [(s, w) for s in ("aa\U0001F1E8\U0001F1F3", "aa\U0001F44D\U0001F3FD",
                            "分析 aa\U0001F1E8\U0001F1F3 完成")
           for w in range(1, 7) if not _wrap_ok(s, w, TT._wrap_plain(s, w))]
    check("_wrap_plain：三例 × 1..6 列全部守恒等式", not bad, bad[:6])
    check("单簇超宽时独占一行、不换占位符",
          TT._wrap_plain("\U0001F1E8\U0001F1F3", 1) == ["\U0001F1E8\U0001F1F3"],
          TT._wrap_plain("\U0001F1E8\U0001F1F3", 1))

    ascii_cases = ["", "a", "hello world " * 6, "0123456789" * 5,
                   "  leading  ", "x" * 41, "line1\nline2\n"]
    same = all(_legacy_wrap_plain(s, w) == TT._wrap_plain(s, w)
               for s in ascii_cases for w in range(1, 12))
    check("纯 ASCII 行与旧实现逐字节一致（快路径未改坏）", same)

    red = [(s, w) for s in ("aa\U0001F1E8\U0001F1F3", "aa\U0001F44D\U0001F3FD")
           for w in range(1, 7) if not _wrap_ok(s, w, _legacy_wrap_plain(s, w))]
    check("负向对照：旧 _wrap_plain 被判红", bool(red), red[:4])
    check("负向对照覆盖 aa🇨🇳 / aa👍🏽",
          {("aa\U0001F1E8\U0001F1F3", 3), ("aa\U0001F44D\U0001F3FD", 3)} <= set(red),
          red[:4])


def main():
    print("=" * 60)
    print("零宽序列边界解析器 + 五处统一（R136.67）")
    print("=" * 60)
    test_parser_edges()
    test_unterminated()
    test_tokens_roundtrip()
    test_wrap()
    test_crop()
    test_hit_and_copy()
    test_marker_not_active()
    test_cluster_invariants()
    test_wrap_plain_invariants()
    print("\n" + "=" * 60)
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for name in FAILS:
            print("  - " + name)
        return 1
    print("全部通过：序列边界唯一、五处判定一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
