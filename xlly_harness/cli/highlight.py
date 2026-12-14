"""输出着色统一门面：两层 —— 语法高亮 + 常见元素词法着色。

分工
----
  highlight.py  ← 本模块，对外唯一入口
    highlight()  第 1 层：代码语法高亮（委托给 cli/syntax.py）
    paint()      第 2 层：常见元素词法着色（URL/路径/命令/工具名/数字/状态词…）
    render()     两层组合
    strip_ansi() 剥色（用于「保真」校验）
  syntax.py     底层词法高亮实现（token 级、语言识别）
  code_hl.py    更早的语言关键字表与主题调色板

铁律（不变量）
--------------
1. strip_ansi(paint(x)) 必须逐字节等于 x —— 颜色只是包装，绝不改字符。
2. 禁止双重嵌套：一轮一轮匹配，已着色区间用 sentinel 占位保护，
   全部完成后统一回填 ANSI。不能简单 re.sub 叠加。
3. 性能：>5000 字符走轻量模式；单次 >50ms 打 warning 并自动降级。
4. 输出长度不超过原文 3 倍（防爆内存）。
"""
import os
import re

from . import syntax as _syn
from ..quiet import note as _qnote

# 总开关：/paint off 会写 config.toml 的 [ui].paint=false
ENABLED = True
_PAINT_ON = None            # 惰性读一次配置
_SLOW = {"hit": False}
_WARNED = {"done": False}
SLOW_MS = 50.0
LIGHT_LEN = 5000
MAX_RATIO = 3.0             # 输出/原文 长度上限


def paint_enabled():
    """总开关：ENABLED 常量 + config.toml [ui].paint"""
    global _PAINT_ON
    if not ENABLED:
        return False
    if _PAINT_ON is None:
        try:
            from .. import config_loader
            cfg = config_loader.load() or {}
            _PAINT_ON = bool((cfg.get("ui") or {}).get("paint", True))
        except Exception:
            _PAINT_ON = True
    return _PAINT_ON


def reset_config_cache():
    """配置改了以后调用，强制下次重新读。"""
    global _PAINT_ON
    _PAINT_ON = None


# [2026-10-16 修·接线] 之前这句注释是**空话**：全仓没有任何调用者，
# 于是 `/setup` 里改 `ui.paint` 在当前进程里永远不生效（要重启）。
# 现在把本模块的失效回调注册到 config_loader 的"写盘成功"广播上 ——
# 该广播覆盖 `save()` 与 `save_overlay()`，不必在每个保存点打补丁。
try:
    from .. import config_loader as _CL_HL
    _CL_HL.on_config_saved(reset_config_cache)
except Exception as _e_hl:                                      # noqa: BLE001
    _qnote(_e_hl, "cli/highlight:register-config-hook")


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_RST = "\x1b[0m"


def strip_ansi(text):
    if text is None:
        return ""
    return _ANSI_RE.sub("", str(text))


# ── 颜色表（256 色 + 16 色降级 + 24bit）─────────────────────
_KIND_256 = {
    "url": "\x1b[38;5;33;4m",     # 亮蓝 + 下划线
    "path": "\x1b[38;5;81m",      # 亮青
    "cmd": "\x1b[38;5;114m",      # 亮绿
    "tool": "\x1b[38;5;200m",     # 亮品红
    "num": "\x1b[38;5;221m",      # 亮黄
    "ok": "\x1b[38;5;46m",        # 绿
    "err": "\x1b[38;5;196m",      # 红
    "warn": "\x1b[38;5;226m",     # 黄
    "work": "\x1b[38;5;51m",      # 青
    "ts": "\x1b[38;5;244m",       # 灰
    "env": "\x1b[38;5;75m",       # 亮蓝
    "ver": "\x1b[38;5;244m",      # 灰
    "kw": "\x1b[97;1m",           # 亮白粗体
}
_KIND_16 = {
    "url": "\x1b[34;4m", "path": "\x1b[36m", "cmd": "\x1b[32m",
    "tool": "\x1b[35m", "num": "\x1b[33m", "ok": "\x1b[32m",
    "err": "\x1b[31m", "warn": "\x1b[33m", "work": "\x1b[36m",
    "ts": "\x1b[90m", "env": "\x1b[34m", "ver": "\x1b[90m",
    "kw": "\x1b[97;1m",
}
_KIND_TRUE = {
    "url": "\x1b[38;2;95;175;255;4m", "path": "\x1b[38;2;95;215;255m",
    "cmd": "\x1b[38;2;135;255;135m", "tool": "\x1b[38;2;255;95;215m",
    "num": "\x1b[38;2;255;255;135m", "ok": "\x1b[38;2;95;255;135m",
    "err": "\x1b[38;2;255;95;95m", "warn": "\x1b[38;2;255;255;95m",
    "work": "\x1b[38;2;95;255;255m", "ts": "\x1b[38;2;128;128;128m",
    "env": "\x1b[38;2;95;175;255m", "ver": "\x1b[38;2;128;128;128m",
    "kw": "\x1b[97;1m",
}


def _c(kind):
    cap = _syn.capability()
    if cap == "16":
        return _KIND_16.get(kind, "")
    if cap == "truecolor":
        return _KIND_TRUE.get(kind, "")
    return _KIND_256.get(kind, "")


# ── 匹配规则（按优先级从高到低）────────────────────────────
_EXT = (r"py|js|ts|jsx|tsx|json|md|txt|toml|yaml|yml|sh|go|vue|sql|log|db|"
        r"png|jpg|jpeg|gif|csv|xlsx|docx|pdf|html|css|ini|conf|cfg")
_RE_URL = re.compile(r"https?://[^\s<>\"')]+")
_RE_CMD = re.compile(r"(?m)^[ \t]*\$\s.+$")
_RE_PATH = re.compile(
    r"(?:~?/[\w.\-]+(?:/[\w.\-]+)*\.(?:" + _EXT + r")\b"
    r"|~?/[\w.\-]+(?:/[\w.\-]+){1,}(?![\w.])"
    r"|[A-Za-z]:\\[\w\\\-.]+\b"
    r"|\b[\w.\-]+/[\w.\-/]*\.(?:" + _EXT + r")\b)")
# 数字+单位：既支持「3.2s / 45%」这种后缀式，也支持「¥9.9 / 元 12」前缀式
_RE_NUM = re.compile(
    r"(?:¥|\$|元)\s?\d+(?:\.\d+)?"
    r"|\d+(?:\.\d+)?\s?(?:s|ms|min|h|个|次|行|字|条|项|tok|%|GB|MB|KB|B|元)")
_RE_TS = re.compile(r"\b\d{2}:\d{2}(?::\d{2})?\b")
_RE_ENV = re.compile(r"\$[A-Z_][A-Z0-9_]{1,}")
_RE_VER = re.compile(r"\bv\d+\.\d+(?:\.\d+)*\b")
_RE_KW = re.compile(r"\b(agent|XLLY|Xlly|xlly|用户|主人)\b")
_RE_OK = re.compile(r"(\[ok\]|完成|成功|通过|\bok\b|✓)")
_RE_ERR = re.compile(r"(\[!!\]|失败|错误|报错|异常|✗)")
_RE_WARN = re.compile(r"(\[\*\]|警告|注意|慎用|风险)")
_RE_WORK = re.compile(r"(进行中|处理中|等待中|运行中|working)")

# 工具名白名单（启动时从注册表拿，拿不到用内置兜底）
_FALLBACK_TOOLS = [
    "run_shell", "run_shell_bg", "read_file", "write_file", "edit_file",
    "list_dir", "search_files", "web_search", "web_read", "web_fetch",
    "task_submit", "pdf_extract", "vision_describe", "episode_remember",
    "skill_save", "styled_output", "data_table", "apply_preset",
]
_TOOL_RE = None


def _tool_re():
    global _TOOL_RE
    if _TOOL_RE is not None:
        return _TOOL_RE
    names = list(_FALLBACK_TOOLS)
    try:
        from ..tools.registry import list_names
        got = list(list_names())
        if got:
            names = got
    except Exception as _e:
        _qnote(_e, "cli/highlight.py:153")
    names = sorted({n for n in names if n}, key=len, reverse=True)
    pat = r"\b(" + "|".join(re.escape(n) for n in names) + r")\b"
    try:
        _TOOL_RE = re.compile(pat)
    except Exception:
        _TOOL_RE = re.compile(r"\b(run_shell|read_file|write_file)\b")
    return _TOOL_RE


# ── 第 2 层：paint ─────────────────────────────────────────
_SENT = re.compile(r"\x00(\d+)\x01")


def _run_rounds(src, rounds, slots):
    """逐轮匹配；命中区间换成 sentinel，后续轮次不会再碰到。"""
    def mk(kind):
        def rep(m):
            slots.append(_c(kind) + m.group(0) + _RST)
            return "\x00%d\x01" % (len(slots) - 1)
        return rep
    out = src
    for pattern, kind in rounds:
        out = pattern.sub(mk(kind), out)
    return out


def _restore(out, slots):
    return _SENT.sub(lambda m: slots[int(m.group(1))], out)


def paint(text):
    """常见元素词法着色。strip_ansi 后与原文逐字节相同。"""
    if text is None:
        return ""
    if not paint_enabled():
        return strip_ansi(text)
    src = strip_ansi(str(text))
    if not src or _syn.capability() == "none":
        return src

    light = _SLOW["hit"] or len(src) > LIGHT_LEN
    if light:
        # 轻量模式：只做高频且低风险的四类
        rounds = [(_RE_CMD, "cmd"), (_RE_TOOL_FALLBACK, "tool"),
                  (_RE_NUM, "num"), (_RE_PATH, "path")]
    else:
        rounds = [
            (_RE_URL, "url"),
            (_RE_CMD, "cmd"),
            (_tool_re(), "tool"),
            (_RE_PATH, "path"),
            (_RE_ENV, "env"),
            (_RE_NUM, "num"),
            (_RE_TS, "ts"),
            (_RE_VER, "ver"),
            (_RE_OK, "ok"),
            (_RE_ERR, "err"),
            (_RE_WARN, "warn"),
            (_RE_WORK, "work"),
            (_RE_KW, "kw"),
        ]

    import time as _t
    t0 = _t.time()
    slots = []
    try:
        out = _run_rounds(src, rounds, slots)
        out = _restore(out, slots)
    except Exception:
        return src
    dt = (_t.time() - t0) * 1000.0

    if dt > SLOW_MS and not light:
        if not _WARNED["done"]:
            _WARNED["done"] = True
            print("[warning] highlight.paint 耗时 %.0fms，后续降级轻量模式" % dt)
        _SLOW["hit"] = True

    # 防爆内存：比例超限 **且** 绝对增量超过 4KB 才退回原文。
    # [2026-10-01 fix] 只看 3 倍比例会误伤短文本：truecolor 的颜色码
    # 本身长（\x1b[38;2;r;g;bm = 20+ 字节），包一个 4 字的 "3.2s"
    # 膨胀就到 4.5 倍，整句被兜底退回原文，表现成「数字和状态词都不上色」。
    if len(out) > len(src) * MAX_RATIO and len(out) - len(src) > 4096:
        return src
    # 保真兜底：万一 sentinel 出岔子，宁可不染色
    if strip_ansi(out) != src:
        return src
    return out


_RE_TOOL_FALLBACK = re.compile(
    r"\b(run_shell|read_file|write_file|edit_file|list_dir|web_search|"
    r"data_table|styled_output)\b")


# ── 第 1 层：语法高亮（委托 syntax）────────────────────────
def highlight(text, lang=None):
    if text is None:
        return ""
    if not ENABLED:
        return strip_ansi(text)
    return _syn.highlight(text, lang)


def render(text, lang=None):
    """两层组合：先语法高亮，再不重复地做词法着色。

    代码片段里不再叠加 paint（避免双重嵌套），只有 lang 为空（非代码）
    时才走 paint。
    """
    if text is None:
        return ""
    src = strip_ansi(str(text))
    if not src:
        return src
    if lang:
        return highlight(src, lang)
    lang2 = _syn.detect_lang(src)
    if lang2 not in ("text", "txt", "plain", ""):
        return highlight(src, lang2)
    return paint(src)
