"""代码语法高亮统一入口（任务 G）。

与 cli/code_hl.py 的分工
------------------------
  code_hl.py —— 真正的词法高亮实现（多语言关键字表、状态机、主题调色板）
  syntax.py  —— 对外统一门面：能力探测与降级、语言启发式识别、性能保护、
                以及「工具参数 / 工具结果」两个便捷包装

零依赖：不引入 pygments（项目 dependencies=[] 是设计原则，TUI 只需
5~6 种语言，自研约 200 行足够）。

不变量（务必保持）
------------------
1. strip ANSI 后必须与原文完全一致 —— 用户要复制，颜色层不能改字符。
   实现上所有输出都是「原文切片 + 颜色包裹」，不新增/删除任何可见字符。
2. 输入若已含 ANSI，先剥掉再上色，避免双重嵌套出乱码。
"""
import json
import os
import re
import time

from . import code_hl as _hl

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_RST = "\x1b[0m"

# ── 能力探测（模块级缓存，只算一次）──────────────────────────
_CAP = None
# 一旦某次高亮超过 50ms，之后自动走轻量模式
_SLOW = {"hit": False}
_WARNED = {"done": False}
SLOW_MS = 50.0
LIGHT_LEN = 5000


def capability():
    """返回 none / 16 / 256 / truecolor。

    [CLI 输出规范 v1] 先问 cli/ui_spec 的档位：XLLY_CLI_COLOR=never /
    NO_COLOR / 非 TTY 时直接 none，语法高亮器绝不往无色输出里塞 256 色码。
    """
    try:
        from . import ui_spec as _U
        lv = _U.level()
        if lv in ("none", "16", "256", "truecolor"):
            return lv
    except Exception:
        pass
    global _CAP
    if _CAP is not None:
        return _CAP
    term = (os.environ.get("TERM") or "").lower()
    # [2026-10-02 修正] 不再把空 TERM 当 dumb —— Windows 开 VT 后支持 ANSI。
    colorterm = (os.environ.get("COLORTERM") or "").lower()
    if term == "dumb":
        _CAP = "none"
    elif colorterm in ("truecolor", "24bit"):
        _CAP = "truecolor"
    elif "256color" in term:
        _CAP = "256"
    else:
        _CAP = "16"
    return _CAP


def ansi_enabled():
    return capability() != "none"


# ── 颜色规范（按 token）256 色 ──────────────────────────────
_C256 = {
    "kw": "\x1b[38;5;200m",     # 亮品红：关键字/保留字
    "str": "\x1b[38;5;114m",    # 亮绿：字符串
    "num": "\x1b[38;5;221m",    # 亮黄：数字
    "com": "\x1b[38;5;244m",    # 灰：注释
    "fn": "\x1b[38;5;81m",      # 亮青：函数名/类名
    "bi": "\x1b[38;5;75m",      # 亮蓝：内置名/常量
}
_C16 = {
    "kw": "\x1b[35m", "str": "\x1b[32m", "num": "\x1b[33m",
    "com": "\x1b[90m", "fn": "\x1b[36m", "bi": "\x1b[34m",
}
_TRUE = {
    "kw": "\x1b[38;2;255;95;215m",
    "str": "\x1b[38;2;135;255;135m",
    "num": "\x1b[38;2;255;255;135m",
    "com": "\x1b[38;2;128;128;128m",
    "fn": "\x1b[38;2;95;215;255m",
    "bi": "\x1b[38;2;95;175;255m",
}


def _c(kind, cap=None):
    cap = cap or capability()
    if cap == "16":
        return _C16.get(kind, "")
    if cap == "truecolor":
        return _TRUE.get(kind, "")
    return _C256.get(kind, "")


# ── 语言启发式识别 ─────────────────────────────────────────
_RE_PY = re.compile(r"\b(def|import|class|print|self|None|True|False|lambda|elif)\b")
_RE_SH = re.compile(r"(^|\s)(ls|cd|grep|echo|curl|cat|git|chmod|mkdir|rm|export)\b")
_RE_JS = re.compile(r"\b(const|let|function|require|module)\b|=>")
_TEXT = ("text", "txt", "plain", "")


def detect_lang(text):
    """启发式识别语言：json / python / shell / javascript / text。"""
    t = (text or "").strip()
    if not t:
        return "text"
    if t.startswith("Traceback (most recent call last)"):
        return "python"
    if t[0] in "{[":
        try:
            json.loads(t)
            return "json"
        except Exception:
            if re.search(r'"[^"]*"\s*:', t):
                return "json"
    if t.startswith("#!"):
        return "shell"
    if _RE_PY.search(t):
        return "python"
    if _RE_JS.search(t):
        return "javascript"
    if _RE_SH.search(t) or re.search(r"[$|><]", t):
        return "shell"
    return "text"


# ── 轻量高亮（超长或已降级时用）：只做字符串/数字/注释 ────────
_LIGHT_RE = re.compile(
    r'("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|\b\d+(?:\.\d+)?\b|#[^\n]*)')


def _hl_light(text, cap):
    def rep(m):
        s = m.group(0)
        if s.startswith("#"):
            return _c("com", cap) + s + _RST
        if s[0] in "\"'":
            return _c("str", cap) + s + _RST
        return _c("num", cap) + s + _RST
    return _LIGHT_RE.sub(rep, text)


# ── 完整高亮：按 token 扫，保证「拼接即原文」────────────────
_HASH_COM = ("python", "shell", "yaml", "toml", "ruby", "perl", "r",
             "powershell")
_SLASH_COM = ("javascript", "typescript", "go", "c", "cpp", "java", "rust",
              "kotlin", "swift", "php")


def _kw_of(lang):
    try:
        return _hl._kw_set(lang) or set()
    except Exception:
        return set()


def _bi_of(lang):
    try:
        return _hl._bi_set(lang) or set()
    except Exception:
        return set()


def _color_line(line, lang, kws, bis, cap):
    if not line:
        return line
    res = []
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch == "#" and lang in _HASH_COM:
            res.append(_c("com", cap) + line[i:] + _RST)
            break
        if (ch == "/" and i + 1 < n and line[i + 1] == "/"
                and lang in _SLASH_COM):
            res.append(_c("com", cap) + line[i:] + _RST)
            break
        # shell：$VAR / ${VAR} / $1 -> 亮蓝（内置名色）
        if ch == "$" and lang == "shell":
            m = re.match(r"\$\{[^}]*\}|\$[A-Za-z_]\w*|\$\d+|\$[?@#*!]",
                         line[i:])
            if m:
                res.append(_c("bi", cap) + m.group(0) + _RST)
                i += len(m.group(0))
                continue
        # shell：-a / --long 选项 -> 亮青
        if (ch == "-" and lang == "shell" and i + 1 < n
                and line[i + 1].isalpha()):
            m = re.match(r"-{1,2}[A-Za-z][\w-]*", line[i:])
            if m:
                res.append(_c("fn", cap) + m.group(0) + _RST)
                i += len(m.group(0))
                continue
        # shell：管道与重定向 -> 亮品红
        if lang == "shell" and ch in "|><&":
            m = re.match(r"[|&]{1,2}|>{1,2}|<", line[i:])
            if m:
                res.append(_c("kw", cap) + m.group(0) + _RST)
                i += len(m.group(0))
                continue
        if ch in "\"'":
            j = i + 1
            while j < n:
                if line[j] == "\\":
                    j += 2
                    continue
                if line[j] == ch:
                    j += 1
                    break
                j += 1
            seg = line[i:j]
            k = j
            while k < n and line[k] == " ":
                k += 1
            # JSON 里的 key（字符串后跟冒号）用亮蓝，与字符串值区分
            kind = "bi" if (lang == "json" and k < n
                            and line[k] == ":") else "str"
            res.append(_c(kind, cap) + seg + _RST)
            i = j
            continue
        if ch.isdigit() and (i == 0 or not (line[i - 1].isalnum()
                                            or line[i - 1] == "_")):
            m = re.match(r"\d+(?:\.\d+)?", line[i:])
            res.append(_c("num", cap) + m.group(0) + _RST)
            i += len(m.group(0))
            continue
        if ch.isalpha() or ch == "_":
            m = re.match(r"[A-Za-z_]\w*", line[i:])
            w = m.group(0)
            key = w.lower() if lang == "sql" else w
            if key in kws:
                res.append(_c("kw", cap) + w + _RST)
            elif w in bis:
                res.append(_c("bi", cap) + w + _RST)
            elif i + len(w) < n and line[i + len(w)] == "(":
                res.append(_c("fn", cap) + w + _RST)
            else:
                res.append(w)
            i += len(w)
            continue
        res.append(ch)
        i += 1
    return "".join(res)


def _hl_full(text, lang, cap):
    kws = _kw_of(lang)
    bis = _bi_of(lang)
    return "\n".join(_color_line(ln, lang, kws, bis, cap)
                     for ln in text.split("\n"))


# ── 对外主接口 ─────────────────────────────────────────────
def highlight(text, lang=None):
    """给代码上色。strip(ANSI) 后与输入完全一致。"""
    if text is None:
        return ""
    src = _ANSI_RE.sub("", str(text))
    if not src:
        return src
    cap = capability()
    if cap == "none":
        return src
    if lang is None:
        lang = detect_lang(src)
    lang = (lang or "").lower()
    if lang in _TEXT:
        lang = "shell" if _RE_SH.search(src) else ""
    light = _SLOW["hit"] or len(src) > LIGHT_LEN
    t0 = time.time()
    try:
        out = _hl_light(src, cap) if light else _hl_full(src, lang, cap)
    except Exception:
        return src
    dt = (time.time() - t0) * 1000.0
    if dt > SLOW_MS and not light:
        if not _WARNED["done"]:
            _WARNED["done"] = True
            print("[warning] syntax.highlight 耗时 %.0fms，后续降级轻量模式" % dt)
        _SLOW["hit"] = True
    return out


def inline_code(text):
    """行内 `code`：只加亮青，不做完整高亮。"""
    if not text:
        return text or ""
    cap = capability()
    if cap == "none":
        return str(text)
    return _c("fn", cap) + _ANSI_RE.sub("", str(text)) + _RST


def highlight_tool_args(text, tool=""):
    """工具调用参数：run_shell 的 command 走 shell，其余 JSON 走 json。"""
    t = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    s = (t or "").strip()
    if not s:
        return t or ""
    if tool in ("run_shell", "run_shell_bg", "bash", "shell"):
        return highlight(t, "shell")
    if s[0] in "{[":
        return highlight(t, "json")
    lang = detect_lang(s)
    return highlight(t, lang) if lang not in _TEXT else t


def highlight_tool_result(text):
    """工具结果：JSON / Python traceback / shell 才上色，stdout 不乱染。"""
    if not isinstance(text, str) or not text.strip():
        return text or ""
    s = text.strip()
    if "Traceback (most recent call last)" in s:
        return highlight(text, "python")
    if s[0] in "{[" and re.search(r'"[^"]*"\s*:', s):
        return highlight(text, "json")
    if s.startswith("#!") or _RE_SH.match(s) or re.search(r"^\s*\$\s", s):
        return highlight(text, "shell")
    return text
