# -*- coding: utf-8 -*-
"""进度条渲染组件回归（2026-11-10）。

口径
----
· 五态（不确定 / 未开始 / 进行中 / 完成 / 超限）在**纯文本**上可分辨；
· 显示宽度一律与 `cli.widths.dw` 同源，20 / 40 / 80 三档逐条断言
  「整行显示宽度精确等于 width」；
· 百分比整除向下取整，完成强制 100，源码里不得出现 ``round(``；
· ``render*`` 不含任何 SGR；``render_colored`` 在无色档与 ``render`` 逐字节相同；
· 非法入参返回结构化错误码，不抛裸异常。

纯离线：临时数据根，不读写真实 ``data/``。零第三方依赖。
"""
import ast
import math
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-progressbar-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli.panels import progress_bar as PB  # noqa: E402
from xlly_harness.cli.widths import dw, plain  # noqa: E402

FAILS = []
CHECKS = []


def check(name, cond, detail=""):
    CHECKS.append(name)
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 词条假翻译器（10 语种块未合并进 i18n，测试不得依赖真实词条） ──
_EN = {
    "progressbar.mark.unknown": "?",
    "progressbar.mark.pending": "·",
    "progressbar.mark.running": "▸",
    "progressbar.mark.complete": "✔",
    "progressbar.mark.over": "!",
    "progressbar.value.percent": "{pct}%",
    "progressbar.value.over": "+{over}",
    "progressbar.value.unknown": "???",
    "progressbar.error": "Progress bar argument error: {code}",
}

#: CJK / 全角混排：标记与百分号都是 2 列，验证宽度按 dw 而不是 len。
_WIDE = {
    "progressbar.mark.unknown": "?",
    "progressbar.mark.pending": "·",
    "progressbar.mark.running": "进",
    "progressbar.mark.complete": "✔",
    "progressbar.mark.over": "!",
    "progressbar.value.percent": "{pct}％",
    "progressbar.value.over": "超{over}",
    "progressbar.value.unknown": "未知",
    "progressbar.error": "进度条参数错误：{code}",
}


def _fake(table):
    def tr(key, **kw):
        text = table.get(key, key)
        return text.format(**kw) if kw else text
    return tr


TR = _fake(_EN)
TR_WIDE = _fake(_WIDE)


def _line(done, total, width, tr=TR):
    return PB.render(done, total, width, tr=tr)


# ═══════════════════════════════════════════════════════
# 一、纯计算：百分比与状态
# ═══════════════════════════════════════════════════════
def t01_percent():
    print("[1] percent：整除向下取整 / 完成强制 100")
    cases = [((0, 10), 0), ((1, 3), 33), ((2, 3), 66),
             ((199, 200), 99), ((999, 1000), 99),
             ((10, 10), 100), ((13, 10), 100), ((1, None), None),
             ((1, 0), None)]
    bad = [(k, PB.percent(*k), v) for k, v in cases if PB.percent(*k) != v]
    check("percent 9 组口径", not bad, bad)


def t02_state_of():
    print("[2] state_of：五态判定")
    got = [PB.state_of(0, None), PB.state_of(0, 10), PB.state_of(5, 10),
           PB.state_of(10, 10), PB.state_of(13, 10)]
    want = [PB.STATE_INDETERMINATE, PB.STATE_PENDING, PB.STATE_RUNNING,
            PB.STATE_COMPLETE, PB.STATE_OVER]
    check("五态顺序", got == want, got)


# ═══════════════════════════════════════════════════════
# 二、五态可分辨（纯文本，不依赖颜色）
# ═══════════════════════════════════════════════════════
def t03_indeterminate():
    print("[3] 不确定态：??? 而不是假装 0%")
    r = PB.render_result(0, None, 40, tr=TR)
    check("state=indeterminate", r.state == PB.STATE_INDETERMINATE, r.state)
    check("含 ???", "???" in r.text, r.text)
    check("不含 0%", "0%" not in r.text, r.text)
    check("标记为 ?", r.text.startswith("?"), r.text)
    check("宽度 40", dw(r.text) == 40, dw(r.text))
    check("用 ▒ 纹理而非空轨道", PB.GLYPH_UNKNOWN in r.text
          and PB.GLYPH_TRACK not in r.text, r.text)


def t04_pending():
    print("[4] 未开始：done=0 / total=10")
    r = PB.render_result(0, 10, 40, tr=TR)
    check("state=pending", r.state == PB.STATE_PENDING, r.state)
    check("含 0%", "0%" in r.text, r.text)
    check("标记为 ·", r.text.startswith("·"), r.text)
    check("轨道全空", PB.GLYPH_FILL not in r.text, r.text)
    check("宽度 40", dw(r.text) == 40, dw(r.text))


def t05_running():
    print("[5] 进行中：5 / 10")
    r = PB.render_result(5, 10, 40, tr=TR)
    check("state=running", r.state == PB.STATE_RUNNING, r.state)
    check("含 50%", "50%" in r.text, r.text)
    check("标记为 ▸", r.text.startswith("▸"), r.text)
    check("同时有填充与轨道", PB.GLYPH_FILL in r.text and PB.GLYPH_TRACK in r.text)
    check("宽度 40", dw(r.text) == 40, dw(r.text))


def t06_complete():
    print("[6] 完成：10 / 10")
    r = PB.render_result(10, 10, 40, tr=TR)
    check("state=complete", r.state == PB.STATE_COMPLETE, r.state)
    check("含 100%", "100%" in r.text, r.text)
    check("标记为 ✔", r.text.startswith("✔"), r.text)
    check("无空轨道", PB.GLYPH_TRACK not in r.text, r.text)
    check("宽度 40", dw(r.text) == 40, dw(r.text))


def t07_over():
    print("[7] 超限：13 / 10（100% + 超出量）")
    r = PB.render_result(13, 10, 40, tr=TR)
    check("state=over", r.state == PB.STATE_OVER, r.state)
    check("含 100%", "100%" in r.text, r.text)
    check("标注 +3", "+3" in r.text, r.text)
    check("标记为 !", r.text.startswith("!"), r.text)
    check("无空轨道", PB.GLYPH_TRACK not in r.text, r.text)
    check("宽度 40", dw(r.text) == 40, dw(r.text))


# ═══════════════════════════════════════════════════════
# 三、三档宽度精确
# ═══════════════════════════════════════════════════════
def t08_width20():
    print("[8] 宽度 20 · 进行中：整行显示宽度 == 20")
    line = _line(7, 10, 20)
    check("dw == 20", dw(line) == 20, (dw(line), line))
    check("含 70%", "70%" in line, line)


def t09_width40():
    print("[9] 宽度 40 · 超限：整行显示宽度 == 40")
    line = _line(13, 10, 40)
    check("dw == 40", dw(line) == 40, (dw(line), line))


def t10_width80():
    print("[10] 宽度 80 · 完成：整行显示宽度 == 80")
    line = _line(30, 30, 80)
    check("dw == 80", dw(line) == 80, (dw(line), line))


def t11_width_unknown():
    print("[11] 不确定态三档宽度 20 / 40 / 80")
    bad = [(w, dw(_line(0, None, w))) for w in (20, 40, 80)
           if dw(_line(0, None, w)) != w]
    check("三档均精确", not bad, bad)


# ═══════════════════════════════════════════════════════
# 四、取整规则与「小进度不等于未开始」
# ═══════════════════════════════════════════════════════
def t12_floor_one_third():
    print("[12] 1/3 向下取整为 33%（不是 34%）")
    line = _line(1, 3, 40)
    check("含 33%", "33%" in line, line)
    check("不含 34%", "34%" not in line, line)


def t13_no_round_up():
    print("[13] 199/200 = 99%（round 会给 100，禁止）")
    line = _line(199, 200, 40)
    check("含 99%", "99%" in line, line)
    check("不含 100%", "100%" not in line, line)


def t14_tiny_progress():
    print("[14] 2/500 取整为 0%，但状态仍是进行中（标记 ▸）")
    r = PB.render_result(2, 500, 40, tr=TR)
    check("含 0%", "0%" in r.text, r.text)
    check("state=running", r.state == PB.STATE_RUNNING, r.state)
    check("标记 ▸ 而非 ·", r.text.startswith("▸"), r.text)


def t15_no_round_in_source():
    print("[15] 源码 AST 检查：不得调用 round()（文档里的反例提及不算）")
    with open(PB.__file__, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    calls = [n.lineno for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "round"]
    check("round 调用零命中", not calls, calls)


# ═══════════════════════════════════════════════════════
# 五、颜色与纯文本分离
# ═══════════════════════════════════════════════════════
def t16_plain_no_sgr():
    print("[16] render 全程不含 SGR（五态 + 错误态）")
    samples = [_line(0, None, 40), _line(0, 10, 40), _line(5, 10, 40),
               _line(10, 10, 40), _line(13, 10, 40), PB.render(-1, 10, 40)]
    bad = [s for s in samples if "\x1b" in s]
    check("六条样本零 SGR", not bad, bad)


def _with_color(value):
    old = os.environ.get("XLLY_CLI_COLOR")
    os.environ["XLLY_CLI_COLOR"] = value
    return old


def _restore_color(old):
    if old is None:
        os.environ.pop("XLLY_CLI_COLOR", None)
    else:
        os.environ["XLLY_CLI_COLOR"] = old


def t17_color_off_equal():
    print("[17] 颜色关闭：render_colored 与 render 逐字节相同")
    old = _with_color("none")
    try:
        samples = [(0, None, 40), (0, 10, 40), (5, 10, 40),
                   (10, 10, 40), (13, 10, 40)]
        bad = [(s, PB.render_colored(*s, tr=TR), PB.render(*s, tr=TR))
               for s in samples
               if PB.render_colored(*s, tr=TR) != PB.render(*s, tr=TR)
               or "\x1b" in PB.render_colored(*s, tr=TR)]
        check("五态均逐字节相同且无 SGR", not bad, bad)
    finally:
        _restore_color(old)


def t18_color_on_separated():
    print("[18] 颜色开启：只加转义序列，文字与宽度不变")
    old = _with_color("truecolor")
    try:
        colored = PB.render_colored(7, 10, 40, tr=TR)
        plain_text = PB.render(7, 10, 40, tr=TR)
        check("含 SGR", "\x1b[" in colored, repr(colored[:20]))
        check("去序列后文字一致", plain(colored) == plain_text,
              (plain(colored), plain_text))
        check("显示宽度仍为 40", dw(colored) == 40, dw(colored))
    finally:
        _restore_color(old)


# ═══════════════════════════════════════════════════════
# 六、CJK / 全角混排：宽度按显示宽度而不是 len
# ═══════════════════════════════════════════════════════
def t19_cjk_widths():
    print("[19] CJK 混排：20 / 40 / 80 仍精确（len != dw）")
    bad = []
    for w in (20, 40, 80):
        line = _line(7, 10, w, tr=TR_WIDE)
        if dw(line) != w or len(line) >= dw(line):
            bad.append((w, len(line), dw(line), line))
    check("三档宽度精确且含 2 列字符", not bad, bad)


def t20_wide_mark():
    print("[20] 宽标记（进 = 2 列）仍保持整行宽度")
    line = _line(5, 10, 30, tr=TR_WIDE)
    check("dw == 30", dw(line) == 30, (dw(line), line))
    check("含全角％", "％" in line, line)


# ═══════════════════════════════════════════════════════
# 七、结构化错误码（不抛裸异常）
# ═══════════════════════════════════════════════════════
def _err(done, total, width):
    try:
        return PB.render_result(done, total, width, tr=TR)
    except Exception as exc:                                 # noqa: BLE001
        return exc


def t21_negative_done():
    print("[21] done 为负 -> E_DONE_NEGATIVE")
    r = _err(-1, 10, 40)
    check("结构化返回", isinstance(r, PB.RenderResult), repr(r))
    check("code 正确", getattr(r, "code", "") == PB.E_DONE_NEGATIVE, r)
    check("ok=False / state=error", r.ok is False and r.state == PB.STATE_ERROR)


def t22_negative_total():
    print("[22] total 为负 -> E_TOTAL_NEGATIVE")
    r = _err(0, -5, 40)
    check("code 正确", getattr(r, "code", "") == PB.E_TOTAL_NEGATIVE, r)


def t23_bad_width():
    print("[23] width <= 0 -> E_WIDTH_NONPOSITIVE")
    codes = [_err(1, 10, 0).code, _err(1, 10, -3).code]
    check("0 与 -3 均命中", codes == [PB.E_WIDTH_NONPOSITIVE] * 2, codes)


def t24_total_zero():
    print("[24] total == 0 -> E_TOTAL_ZERO")
    r = _err(0, 0, 40)
    check("code 正确", getattr(r, "code", "") == PB.E_TOTAL_ZERO, r)


def t25_type_errors():
    print("[25] 类型错误 -> 三个 *_TYPE 码")
    codes = [_err("5", 10, 40).code, _err(1, "x", 40).code,
             _err(1, 10, "20").code, _err(True, 10, 40).code]
    want = [PB.E_DONE_TYPE, PB.E_TOTAL_TYPE, PB.E_WIDTH_TYPE, PB.E_DONE_TYPE]
    check("四个类型错误码", codes == want, codes)


def t26_not_finite():
    print("[26] NaN / inf -> *_NOT_FINITE（total=None 仍合法）")
    codes = [_err(math.nan, 10, 40).code, _err(1, math.inf, 40).code]
    check("两个有限性错误码",
          codes == [PB.E_DONE_NOT_FINITE, PB.E_TOTAL_NOT_FINITE], codes)
    check("total=None 不误判", _err(0, None, 40).ok is True)


# ═══════════════════════════════════════════════════════
# 八、窄宽度降级与其它不变量
# ═══════════════════════════════════════════════════════
def t27_narrow_widths():
    print("[27] 窄宽度 1 / 2 / 6：降级后仍精确")
    bad = [(w, dw(_line(3, 10, w))) for w in (1, 2, 6)
           if dw(_line(3, 10, w)) != w]
    check("1/2/6 三档精确", not bad, bad)


def t28_error_text():
    print("[28] render 的错误分支返回字符串且含错误码")
    text = PB.render(-1, 10, 40, tr=TR)
    check("是 str", isinstance(text, str), type(text))
    check("含错误码", PB.E_DONE_NEGATIVE in text, text)


def t29_i18n_keys():
    print("[29] I18N_KEYS：9 条、唯一、前缀统一、与使用处一致")
    keys = PB.I18N_KEYS
    check("共 9 条", len(keys) == 9, len(keys))
    check("无重复", len(set(keys)) == len(keys), keys)
    check("前缀统一", all(k.startswith("progressbar.") for k in keys), keys)
    used = set(PB._MARK_KEYS.values()) | {
        "progressbar.value.percent", "progressbar.value.over",
        "progressbar.value.unknown", "progressbar.error"}
    check("使用处全覆盖", used == set(keys), (used, set(keys)))


def t30_deterministic():
    print("[30] 纯函数：同参两次调用逐字节相同")
    a = _line(7, 10, 40)
    b = _line(7, 10, 40)
    check("两次一致", a == b, (a, b))


def t31_default_i18n_width():
    print("[31] 词条未合并时（t 返回 key）：宽度仍精确、不崩")
    bad = [(w, dw(PB.render(3, 10, w))) for w in (20, 40, 80)
           if dw(PB.render(3, 10, w)) != w]
    check("默认翻译器三档精确", not bad, bad)


def t32_no_platform_branch():
    print("[32] 源码静态检查：无 os.name / sys.platform 分支")
    with open(PB.__file__, "r", encoding="utf-8") as f:
        src = f.read()
    check("os.name 零命中", "os.name" not in src)
    check("sys.platform 零命中", "sys.platform" not in src)


def t33_budget():
    print("[33] 预算：文件 <= 1200 行、单函数 <= 120 行（AST 口径）")
    with open(PB.__file__, "r", encoding="utf-8") as f:
        src = f.read()
    lines = src.count("\n") + (0 if src.endswith("\n") else 1)
    tree = ast.parse(src)
    spans = [(n.name, n.end_lineno - n.lineno)
             for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    over = [s for s in spans if s[1] > 120]
    check("总行数 <= 1200", lines <= 1200, lines)
    check("单函数 <= 120", not over, over)
    print("      实测：文件 %d 行，函数 %d 个，最长 %d 行"
          % (lines, len(spans), max([s[1] for s in spans] or [0])))


def main():
    for fn in (t01_percent, t02_state_of, t03_indeterminate, t04_pending,
               t05_running, t06_complete, t07_over, t08_width20, t09_width40,
               t10_width80, t11_width_unknown, t12_floor_one_third,
               t13_no_round_up, t14_tiny_progress, t15_no_round_in_source,
               t16_plain_no_sgr, t17_color_off_equal, t18_color_on_separated,
               t19_cjk_widths, t20_wide_mark, t21_negative_done,
               t22_negative_total, t23_bad_width, t24_total_zero,
               t25_type_errors, t26_not_finite, t27_narrow_widths,
               t28_error_text, t29_i18n_keys, t30_deterministic,
               t31_default_i18n_width, t32_no_platform_branch, t33_budget):
        fn()
    print("")
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for name in FAILS:
            print("  - " + name)
        return 1
    print("全部通过（33 组 / %d 条断言）" % len(CHECKS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
