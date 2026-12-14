"""轻量语法高亮器（零依赖，正则 + 行状态机）。

给 TUI 的代码块上色，效果接近 IDE。两套配色：

    bright  正文用 —— 亮色高对比（关键字品红、字符串亮绿、数字亮橙…）
    muted   思考区用 —— 灰调低对比彩色（灰紫关键字、灰绿字符串…），久看不刺眼

为什么不用 pygments：项目零依赖是硬约束，且 TUI 只需要行级着色。
为什么不用标准库 tokenize：它只认 Python，而 agent 输出什么语言都有。

对外接口
--------
    highlight(code, lang, theme)               整块高亮（内部维护跨行状态）
    highlight_line(line, lang, theme, state)   单行高亮（流式场景，状态自己带）
    fence_lang(line)                           判断 ``` 围栏，返回语言或 None
    strip_ansi(s)                              去掉 ANSI，算宽度用
"""

from __future__ import annotations

import re

RST = "\033[0m"

# ── 配色（全部 256 色：比真彩兼容性好，比 16 色细腻）────────────
PALETTES = {
    "bright": {
        "kw":   "\033[38;5;213m",   # 关键字：亮品红
        "kw2":  "\033[38;5;207m",   # 次要关键字：亮粉
        "str":  "\033[38;5;120m",   # 字符串：亮绿
        "com":  "\033[38;5;244m",   # 注释：中灰
        "num":  "\033[38;5;215m",   # 数字：亮橙
        "fn":   "\033[38;5;228m",   # 函数名：亮黄
        "cls":  "\033[38;5;117m",   # 类名/类型：亮青
        "bi":   "\033[38;5;152m",   # 内置名：淡蓝
        "op":   "\033[38;5;252m",   # 运算符：近白
        "punc": "\033[38;5;246m",   # 括号标点：灰
        "deco": "\033[38;5;177m",   # 装饰器：亮紫
    },
    "muted": {
        "kw":   "\033[38;5;103m",   # 关键字：灰紫
        "kw2":  "\033[38;5;103m",
        "str":  "\033[38;5;108m",   # 字符串：灰绿
        "com":  "\033[38;5;240m",   # 注释：深灰
        "num":  "\033[38;5;138m",   # 数字：灰橙
        "fn":   "\033[38;5;144m",   # 函数名：灰黄
        "cls":  "\033[38;5;109m",   # 类名：灰青
        "bi":   "\033[38;5;109m",
        "op":   "\033[38;5;246m",   # 运算符：灰
        "punc": "\033[38;5;242m",
        "deco": "\033[38;5;97m",    # 装饰器：灰紫
    },
}

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(s: str) -> str:
    return _ANSI_RE.sub("", s)


def get_palette(theme: str) -> dict:
    return PALETTES.get(theme) or PALETTES["bright"]


# ── 语言别名 ────────────────────────────────────────────────
_ALIAS = {
    "py": "python", "python3": "python", "python2": "python",
    "js": "javascript", "mjs": "javascript", "cjs": "javascript", "jsx": "javascript",
    "ts": "typescript", "tsx": "typescript",
    "sh": "shell", "bash": "shell", "zsh": "shell", "console": "shell",
    "yml": "yaml", "golang": "go",
    "c++": "cpp", "cc": "cpp", "cxx": "cpp", "hpp": "cpp", "h": "c",
    "rb": "ruby", "rs": "rust", "kt": "kotlin", "cs": "csharp",
    "htm": "html", "xml": "html", "svg": "html", "vue": "html",
    "ps1": "powershell",
}

# ── 关键字表 ────────────────────────────────────────────────
_KEYWORDS = {
    "python": ("and as assert async await break class continue def del elif else "
               "except finally for from global if import in is lambda nonlocal not "
               "or pass raise return try while with yield match case"),
    "javascript": ("async await break case catch class const continue debugger default "
                   "delete do else export extends finally for function if import in "
                   "instanceof let new of return static super switch this throw try "
                   "typeof var void while with yield"),
    "typescript": ("abstract any as asserts async await break case catch class const "
                   "continue declare default delete do else enum export extends finally "
                   "for from function if implements import in instanceof interface keyof "
                   "let namespace new of private protected public readonly return static "
                   "super switch this throw try type typeof var void while with yield"),
    "shell": ("if then else elif fi for while do done case esac function return exit "
              "export local readonly source alias unset shift break continue"),
    "go": ("break case chan const continue default defer else fallthrough for func go "
           "goto if import interface map package range return select struct switch type var"),
    "c": ("auto break case char const continue default do double else enum extern float "
          "for goto if inline int long register restrict return short signed sizeof "
          "static struct switch typedef union unsigned void volatile while"),
    "cpp": ("auto bool break case catch char class const constexpr continue default "
            "delete do double else enum explicit extern false float for friend goto if "
            "inline int long namespace new nullptr operator private protected public "
            "return short signed sizeof static struct switch template this throw true "
            "try typedef typename union unsigned using virtual void volatile while"),
    "java": ("abstract assert boolean break byte case catch char class const continue "
             "default do double else enum extends final finally float for goto if "
             "implements import instanceof int interface long native new package private "
             "protected public return short static strictfp super switch synchronized "
             "this throw throws transient try void volatile while"),
    "rust": ("as async await break const continue crate dyn else enum extern false fn "
             "for if impl in let loop match mod move mut pub ref return self static "
             "struct super trait true type unsafe use where while"),
    "ruby": ("alias and begin break case class def defined do else elsif end ensure false "
             "for if in module next nil not or redo rescue retry return self super then "
             "true undef unless until when while yield"),
    "sql": ("select from where insert update delete into values set create table drop "
            "alter add index join left right inner outer on group by order having limit "
            "offset union all distinct as and or not null is in like between exists"),
    "lua": ("and break do else elseif end false for function goto if in local nil not or "
            "repeat return then true until while"),
    "yaml": "true false null yes no on off",
    "json": "true false null",
    "toml": "true false",
    "kotlin": ("as break class continue do else false for fun if in interface is null "
               "object package return super this throw true try typealias val var when "
               "while by catch constructor open override private protected public suspend"),
    "csharp": ("abstract as base bool break byte case catch char checked class const "
               "continue decimal default delegate do double else enum event explicit "
               "extern false finally fixed float for foreach goto if implicit in int "
               "interface internal is lock long namespace new null object operator out "
               "override params private protected public readonly ref return sealed "
               "short sizeof static string struct switch this throw true try typeof "
               "uint ulong unchecked unsafe ushort using virtual void volatile while"),
    "powershell": ("begin break catch class continue data do dynamicparam else elseif end "
                   "enum exit filter finally for foreach from function if in param process "
                   "return switch throw trap try until using while"),
}

# ── 内置名 / 常用全局（着色为淡蓝，与普通标识符区分开）────────
_BUILTINS = {
    "python": ("abs all any bool bytes chr dict dir enumerate eval filter float format "
               "frozenset getattr globals hasattr hash hex id input int isinstance iter "
               "len list locals map max min next object open ord pow print property "
               "range repr reversed round set setattr slice sorted str sum super tuple "
               "type vars zip self cls __init__ __name__ __main__"),
    "javascript": ("console document window Math JSON Object Array String Number Boolean "
                   "Promise Map Set Date RegExp Error require module exports process "
                   "parseInt parseFloat isNaN undefined NaN Infinity"),
    "typescript": ("console document window Math JSON Object Array String Number Boolean "
                   "Promise Map Set Date RegExp Error require module exports process "
                   "Record Partial Readonly Pick Omit"),
    "go": ("append cap close copy delete len make new panic print println recover string "
           "int int8 int16 int32 int64 uint uint8 uint16 uint32 uint64 float32 float64 "
           "bool byte rune error nil"),
    "c": "printf scanf malloc free sizeof NULL stdout stderr stdin",
    "cpp": ("std cout cin endl vector string map set unordered_map shared_ptr unique_ptr "
            "move nullptr printf malloc free"),
    "java": ("System String Integer Double Boolean List Map Set ArrayList HashMap out "
             "println print"),
    "rust": ("println format vec String Vec Option Some None Result Ok Err Box Rc RefCell"),
    "sql": "count sum avg min max coalesce cast nullif",
    "shell": ("echo cd pwd ls cat grep sed awk sort uniq head tail wc chmod mkdir rm cp "
              "mv find xargs curl wget export set unset test printf read"),
    "powershell": ("Write-Host Write-Output Get-Item Set-Item Remove-Item Get-ChildItem "
                   "Test-Path Join-Path Split-Path"),
}

# 关键字里但语义上更像「常量/占位」的，走次要色（kw2），避免整片一个颜色
_SOFT_KW = {
    "python": "self cls None True False",
    "javascript": "this undefined null true false",
    "typescript": "this undefined null true false",
    "go": "nil true false",
    "c": "NULL",
    "cpp": "nullptr this true false",
    "java": "this null true false",
    "rust": "self true false",
    "kotlin": "this null true false",
    "csharp": "this null true false",
    "sql": "null true false",
}


# ── 词法风格解析 ─────────────────────────────────────────────
_HASH_COM = ("python", "shell", "yaml", "toml", "ruby", "perl", "r", "powershell")
_SLASH_COM = ("javascript", "typescript", "go", "c", "cpp", "java", "rust", "kotlin",
              "csharp", "swift", "php", "css", "scss", "less", "dart")
_DASH_COM = ("sql", "lua", "haskell", "elm")
# 关键字大小写不敏感的语言：SQL 习惯写成大写，查表时对小写形态再兜一次
_CASE_INSENSITIVE_KW = ("sql",)


def _norm(lang: str) -> str:
    lang = (lang or "").strip().lower()
    return _ALIAS.get(lang, lang)


def _kw_set(lang: str) -> set:
    return set((_KEYWORDS.get(lang) or "").split())


def _soft_set(lang: str) -> set:
    return set((_SOFT_KW.get(lang) or "").split())


def _bi_set(lang: str) -> set:
    return set((_BUILTINS.get(lang) or "").split())


def _style_of(lang: str) -> dict:
    """该语言的词法风格：行注释前缀 / 块注释 / 三引号 / 单行引号 / 装饰器。"""
    st = {"com": (), "bc": "", "ec": "", "q3": (), "q1": "\"'", "deco": False}
    if lang in _HASH_COM:
        st["com"] = ("#",)
    elif lang in _SLASH_COM:
        st["com"] = ("//",)
        st["bc"], st["ec"] = "/*", "*/"
    elif lang in _DASH_COM:
        st["com"] = ("--",)
    if lang in ("python", "kotlin"):
        st["q3"] = ('"""', "'''")
    elif lang in ("go", "javascript", "typescript", "shell"):
        st["q3"] = ("`",)
        st["q1"] = "\"'`"
    if lang == "python":
        st["deco"] = True
    if lang == "html":
        st["com"] = ()
        st["bc"], st["ec"] = "<!--", "-->"
    return st


_NUM_RE = re.compile(
    r"(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+"
    r"|\d[\d_]*\.?[\d_]*(?:[eE][+-]?\d+)?|\.\d[\d_]*)")
_IDENT_RE = re.compile(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*")
_DECO_RE = re.compile(r"@[A-Za-z_][\w.]*")
_OPS = set("+-*/%=<>!&|^~?:.,;")
_BRACKETS = set("()[]{}")


# ── 核心扫描器 ───────────────────────────────────────────────
def highlight_line(line, lang="", theme="bright", state=None):
    """高亮单行，返回带 ANSI 的字符串。

    state 是可变的跨行状态（同一代码块内复用），维护两个键：
        q3  当前未闭合的三引号 / 反引号
        bc  True 表示正处于块注释中
    流式场景（思考区逐行输出）必须复用同一个 state，否则跨行字符串会断色。

    分派顺序即原扫描顺序：跨行延续 → 注释/字符串 → 装饰器/数字/标识符 →
    括号/运算符/其他；每个判定函数返回 (新位置, 是否整行结束) 或 None（不适用）。
    """
    pal = get_palette(theme)
    L = _norm(lang)
    style = _style_of(L)
    kws, softs, bis = _kw_set(L), _soft_set(L), _bi_set(L)
    st = state if state is not None else {}

    out = []
    i, n = 0, len(line)
    while i < n:
        r = _hl_carry(line, i, st, pal, style, out)
        if r is None:
            r = _hl_markup(line, i, n, st, pal, style, out)
        if r is None:
            r = _hl_word(line, i, n, L, pal, kws, softs, bis, out)
        if r is None:
            out.append(_hl_punct(line[i], pal))
            r = (i + 1, False)
        i, done = r
        if done:
            break
    return "".join(out)


def _hl_carry(line, i, st, pal, style, out):
    """A) 三引号跨行延续 / B) 块注释跨行延续。"""
    q = st.get("q3")
    if q:
        j = line.find(q, i)
        if j < 0:
            out.append(pal["str"] + line[i:] + RST)
            return (i, True)
        out.append(pal["str"] + line[i:j + len(q)] + RST)
        st["q3"] = None
        return (j + len(q), False)
    if st.get("bc"):
        ec = style["ec"]
        j = line.find(ec, i)
        if j < 0:
            out.append(pal["com"] + line[i:] + RST)
            return (i, True)
        end = j + len(ec)
        out.append(pal["com"] + line[i:end] + RST)
        st["bc"] = False
        return (end, False)
    return None


def _hl_markup(line, i, n, st, pal, style, out):
    """行注释 / 块注释开始 / 三引号开始 / 单行字符串（含转义跳过）。"""
    # 1) 行注释：吃到行尾
    for pre in style["com"]:
        if line.startswith(pre, i):
            out.append(pal["com"] + line[i:] + RST)
            return (i, True)

    # 2) 块注释开始
    if style["bc"] and line.startswith(style["bc"], i):
        j = line.find(style["ec"], i + len(style["bc"]))
        if j < 0:
            out.append(pal["com"] + line[i:] + RST)
            st["bc"] = True
            return (i, True)
        end = j + len(style["ec"])
        out.append(pal["com"] + line[i:end] + RST)
        return (end, False)

    # 3) 三引号 / 反引号开始
    hit3 = ""
    for qq in style["q3"]:
        if line.startswith(qq, i):
            hit3 = qq
            break
    if hit3:
        j = line.find(hit3, i + len(hit3))
        if j < 0:
            out.append(pal["str"] + line[i:] + RST)
            st["q3"] = hit3
            return (i, True)
        end = j + len(hit3)
        out.append(pal["str"] + line[i:end] + RST)
        return (end, False)

    # 4) 单行字符串（含转义跳过）
    ch = line[i]
    if ch in style["q1"]:
        j = i + 1
        while j < n:
            if line[j] == "\\":
                j += 2
                continue
            if line[j] == ch:
                j += 1
                break
            j += 1
        out.append(pal["str"] + line[i:j] + RST)
        return (j, False)
    return None


def _hl_word(line, i, n, L, pal, kws, softs, bis, out):
    """装饰器 / 数字 / 标识符（常量、关键字、内置、函数名、类名）。"""
    ch = line[i]
    if ch == "@" and _style_of(L)["deco"]:
        m = _DECO_RE.match(line, i)
        if m:
            out.append(pal["deco"] + m.group(0) + RST)
            return (m.end(), False)

    m = _NUM_RE.match(line, i)
    if m:
        out.append(pal["num"] + m.group(0) + RST)
        return (m.end(), False)

    m = _IDENT_RE.match(line, i)
    if not m:
        return None
    w = m.group(0)
    j = m.end()
    # SQL 这类语言关键字习惯大写，查表时对小写形态再兜一次
    wl = w.lower()
    loose = L in _CASE_INSENSITIVE_KW
    if w in softs or (loose and wl in softs):
        col = pal["kw2"]
    elif w in kws or (loose and wl in kws):
        col = pal["kw"]
    elif w in bis or (loose and wl in bis):
        col = pal["bi"]
    elif j < n and line[j] == "(":
        col = pal["fn"]
    elif w[:1].isupper():
        col = pal["cls"]
    else:
        col = None      # 普通变量保持默认色，避免满屏花
    out.append((col + w + RST) if col else w)
    return (j, False)


def _hl_punct(ch, pal):
    """括号 / 运算符 / 其他字符。"""
    if ch in _BRACKETS:
        return pal["punc"] + ch + RST
    if ch in _OPS:
        return pal["op"] + ch + RST
    return ch


# ── 可选库路径：pygments（整块高亮）───────────────────────────
#: 模块级缓存：None=没探过 / False=不可用 / 模块对象=可用。
_PYG_CACHE = None

#: 每个主题的 pygments Style 子类（用本项目自己的 256 调色板派生，
#: 这样「换实现」不会换掉品牌配色，终端看到的颜色码与原来一致）。
_PYG_STYLE_CACHE = {}

_XTERM_BASE = [
    (0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
    (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
    (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
    (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255),
]


def _xterm_rgb(n):
    """xterm-256 色号 -> (r, g, b)；越界按黑处理。"""
    n = int(n)
    if n < 16:
        return _XTERM_BASE[max(0, n)]
    if n < 232:
        i, steps = n - 16, (0, 95, 135, 175, 215, 255)
        return (steps[i // 36], steps[(i % 36) // 6], steps[i % 6])
    g = 8 + 10 * (n - 232)
    return (g, g, g)


def _ansi_to_hex(seq):
    """``\\033[38;5;213m`` -> ``#ff87ff``；认不出返回 None。"""
    m = re.search(r"38;5;(\d+)", seq or "")
    if m:
        r, g, b = _xterm_rgb(int(m.group(1)))
        return "#%02x%02x%02x" % (r, g, b)
    m = re.search(r"38;2;(\d+);(\d+);(\d+)", seq or "")
    if m:
        return "#%02x%02x%02x" % tuple(int(x) for x in m.groups())
    return None


def _pygments_style(theme):
    """按本项目 PALETTES 生成 pygments Style（缓存）。失败返回 None。"""
    theme = theme if theme in PALETTES else "bright"
    if theme in _PYG_STYLE_CACHE:
        return _PYG_STYLE_CACHE[theme] or None
    try:
        from pygments.style import Style
        from pygments.token import (Comment, Keyword, Name, Number, Operator,
                                    Punctuation, String, Text, Token,
                                    Whitespace)
        pal = get_palette(theme)

        def hx(key):
            return _ansi_to_hex(pal.get(key)) or pal.get(key)

        styles = {
            Token: "",
            Text: "",
            Whitespace: "",
            Keyword: hx("kw"),
            Keyword.Type: hx("cls"),
            Name.Function: hx("fn"),
            Name.Class: hx("cls"),
            Name.Builtin: hx("bi"),
            String: hx("str"),
            Number: hx("num"),
            Operator: hx("op"),
            Punctuation: hx("punc"),
            Comment: hx("com"),
            Name.Decorator: hx("deco"),
        }
        style = type("XllyPygStyle", (Style,), {"styles": styles})
    except Exception:                             # pragma: no cover - 防御
        style = None
    _PYG_STYLE_CACHE[theme] = style
    return style


def _pygments_module():
    """取 pygments 模块；不可用返回 None。

    第三方库**只在函数体内 import**（见 optional_deps 的纪律），并且统一经
    optional_deps.available 判断 —— 缺库的机器上本模块照样能 import。
    """
    global _PYG_CACHE
    if _PYG_CACHE is not None:
        return _PYG_CACHE or None
    mod = None
    # 统一经 optional_deps 判断：XLLY_NO_OPTIONAL=1 时必须判定「不可用」，
    # 不能被下面的脚本模式兜底绕过（否则降级测试形同虚设）。
    try:
        from ..optional_deps import available as _avail
    except Exception:                             # pragma: no cover - 包外运行
        _avail = None
    if _avail is not None:
        ok = False
        try:
            ok = bool(_avail("pygments"))
        except Exception:                         # pragma: no cover - 防御
            ok = False
        if not ok:
            _PYG_CACHE = False
            return None
        try:
            import pygments
            mod = pygments
        except Exception:                         # pragma: no cover - 防御
            mod = None
    else:                                         # 脚本 / 单文件拷贝场景
        try:
            import pygments
            mod = pygments
        except Exception:
            mod = None
    _PYG_CACHE = mod if mod is not None else False
    return mod


def pygments_available():
    """pygments 是否可用（给 doctor / 测试用）。"""
    return _pygments_module() is not None


def pygments_highlight(code, lang="", theme="bright"):
    """整块高亮（pygments 路径）。不可用或出错返回 ``None``，调用方回退自写实现。

    为什么只接「整块」：pygments 的 lexer 是有状态的（多行字符串 / 块注释），
    逐行喂会丢状态；流式场景仍走 ``highlight_line`` 的正则状态机。
    配色不用 pygments 内置主题，而是用本项目 PALETTES 派生 Style ——
    这样换成库高亮后终端上的颜色码与原来一致（品牌配色不漂移）。
    """
    pyg = _pygments_module()
    if pyg is None:
        return None
    try:
        from pygments.formatters import Terminal256Formatter
        from pygments.lexers import TextLexer, get_lexer_by_name
        name = _norm(lang or "")
        try:
            lexer = get_lexer_by_name(name) if name else TextLexer()
        except Exception:
            lexer = TextLexer()
        fmt = Terminal256Formatter(style=_pygments_style(theme) or "monokai")
        out = pyg.highlight(code if code is not None else "", lexer, fmt)
        return out[:-1] if out.endswith("\n") else out
    except Exception:                             # pragma: no cover - 防御
        return None


def highlight(code, lang="", theme="bright"):
    """整块高亮：pygments 可用走库，否则回退自写正则状态机（输出等价可读）。"""
    got = pygments_highlight(code, lang, theme)
    if got is not None:
        return got
    st = {}
    return "\n".join(highlight_line(ln, lang, theme, st)
                     for ln in (code or "").split("\n"))


_FENCE_RE = re.compile(r"^\s*```+\s*([A-Za-z0-9_+#.\-]*)")


def fence_lang(line):
    """识别 ``` 围栏行。

    返回 (is_fence, lang)：
        开始围栏 -> (True, 语言名)
        结束围栏（``` 后面不带语言）-> (True, "")
        普通行 -> (False, "")
    """
    m = _FENCE_RE.match(line or "")
    if not m:
        return False, ""
    return True, _norm(m.group(1))
