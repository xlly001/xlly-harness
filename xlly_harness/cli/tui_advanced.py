"""XLLY 高级 TUI 组件 v1.0
独立模块，不改 repl.py。全部只依赖 ANSI + Unicode，无第三方库。
"""
import difflib
import os
import shutil
import unicodedata


class A:
    R = "\033[0m"; D = "\033[2m"; B = "\033[1m"; I = "\033[3m"
    W = "\033[97m"; G = "\033[90m"; RED = "\033[91m"; GRN = "\033[92m"
    YEL = "\033[93m"; BLU = "\033[94m"; MAG = "\033[95m"; CYA = "\033[96m"

if os.environ.get("NO_COLOR"):
    for k in list(vars(A)):
        if not k.startswith("_"):
            setattr(A, k, "")


def _cw(c):
    """[2026-10-04] 收敛到 cli.widths 单一事实源。"""
    from .widths import cw as _wcw
    return _wcw(c)


_ANSI_RE = __import__("re").compile("\033\\[[0-9;]*m")


def _strip(s):
    return _ANSI_RE.sub("", str(s))


def _w(s): return sum(_cw(c) for c in _strip(s))


def _tw(d=80):
    # [2026-10-02 合并] 原来只读 shutil.get_terminal_size（优先 COLUMNS 环境变量，
    # 终端 resize 后不更新）。现在委托 cli/widths 的单一事实源，优先读 tty 实况。
    try:
        from . import widths as _w8
        return _w8.term_width(d)
    except Exception:
        try: return shutil.get_terminal_size((d, 24)).columns
        except Exception: return d


def _pad(s, n): return s + " " * max(0, n - _w(s))


def _cut(s, n):
    if _w(s) <= n: return s
    out, cw = [], 0
    for c in _strip(s):
        k = _cw(c)
        if cw + k > n - 1: break
        out.append(c); cw += k
    return "".join(out) + "…"


# ══════════════════════════════════════════════
# 1) 代码语法高亮
# ══════════════════════════════════════════════
import re as _re

_PY_KW = set("""def class return if elif else for while try except finally with as import
from pass break continue yield lambda None True False and or not in is global nonlocal
assert del raise""".split())


def highlight_code(code, lang="python"):
    """极简语法高亮：关键字/字符串/注释/数字/装饰器。"""
    lines = str(code).split("\n")
    out = []
    for ln in lines:
        out.append(_hl_line(ln, lang))
    return out


def _hl_line(ln, lang):
    # 注释优先（避免注释里的关键词被高亮）
    comment = ""
    if lang == "python" and "#" in ln:
        idx = ln.find("#")
        # 简单判断：不在字符串里
        pre = ln[:idx]
        if pre.count('"') % 2 == 0 and pre.count("'") % 2 == 0:
            comment = ln[idx:]
            ln = ln[:idx]
    s = ln
    # 字符串
    s = _re.sub(r'("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')',
                lambda m: f"{A.GRN}{m.group(0)}{A.R}" if A.GRN else m.group(0), s)
    # 数字
    s = _re.sub(r"\b(\d+\.?\d*)\b",
                lambda m: f"{A.YEL}{m.group(0)}{A.R}" if A.YEL else m.group(0), s)
    # 关键字（词边界）
    def _kw(m):
        return f"{A.MAG}{m.group(0)}{A.R}" if A.MAG else m.group(0)
    s = _re.sub(r"\b(" + "|".join(_PY_KW) + r")\b", _kw, s)
    # 装饰器
    s = _re.sub(r"(@\w+)", lambda m: f"{A.CYA}{m.group(0)}{A.R}" if A.CYA else m.group(0), s)
    if comment:
        s += f"{A.G}{comment}{A.R}"
    return s


def code_block(code, lang="python", title=""):
    lines = highlight_code(code, lang)
    if isinstance(lines, str):
        lines = lines.split(chr(10))
    total_w = _tw() - 2
    head = f" {title} " if title else ""
    top_fill = total_w - _w(head) - 2
    print(f"{A.G}╭{head}{'─' * max(0, top_fill)}╮{A.R}")
    num_w = max(2, len(str(len(lines))))
    body_w = total_w - num_w - 5
    for i, ln in enumerate(lines, 1):
        num = f"{A.D}{str(i).rjust(num_w)}{A.R}"
        body = _pad(_cut(ln, body_w), body_w)
        print(f"{A.G}│{A.R} {num} {body} {A.G}│{A.R}")
    print(f"{A.G}╰{'─' * (total_w - 2)}╯{A.R}")


# ══════════════════════════════════════════════
# 2) 工具调用树
# ══════════════════════════════════════════════
def tool_tree(steps):
    """steps: [{'n':1,'name':'run_shell','args':{...},'ok':True,'elapsed':0.3,'result_lines':12}]
    也支持 dict 简写：{'n':1,'calls':[{'name':..., 'ok':..., 'elapsed':...}]}
    """
    for st in steps:
        n = st.get("n", "-")
        calls = st.get("calls") or [st]
        el = st.get("elapsed")
        head = f" 步骤 {n}" + (f"  {el:.1f}s" if isinstance(el, (int, float)) else "")
        print(f"\n{A.D}──{head} {'─' * max(0, _tw() - _w(head) - 4)}{A.R}")
        for i, c in enumerate(calls):
            last = i == len(calls) - 1
            branch = "└─" if last else "├─"
            # [2026-09-29 fix3] 原来的 ✓ / ✗ 是图形符号：宽度在部分终端有歧义会
            # 让行列错位，而且项目规范要求状态标记只用 [ok]/[!!]。统一改掉。
            mark = f"{A.GRN}[ok]{A.R}" if c.get("ok", True) else f"{A.RED}[!!]{A.R}"
            name = c.get("name") or "-"
            el2 = f"  {A.D}{c.get('elapsed', 0):.2f}s{A.R}" if "elapsed" in c else ""
            print(f"  {A.CYA}{branch}{A.R} {mark} {A.B}{name}{A.R}{el2}")
            args = c.get("args")
            if args:
                sub = "   " if last else "│  "
                if isinstance(args, dict):
                    for k, v in args.items():
                        vs = _cut(str(v), _tw() - 14)
                        print(f"  {A.D}{sub}{A.G}{k}:{A.R} {A.W}{vs}{A.R}")
                else:
                    print(f"  {A.D}{sub}{A.W}{_cut(str(args), _tw() - 8)}{A.R}")
            rl = c.get("result_lines")
            if rl is not None:
                sub = "   " if last else "│  "
                print(f"  {A.D}{sub}└ {A.G}返回 {rl} 行{A.R}")


# ══════════════════════════════════════════════
# 3) Token 实时仪表盘
# ══════════════════════════════════════════════
_SPARK = "▁▂▃▄▅▆▇█"


def token_dashboard(prompt=0, completion=0, cache_hit=0, cache_miss=0,
                    cost_usd=0.0, elapsed=0.0, history=None, ctx_cur=0, ctx_total=0):
    """一行紧凑仪表盘。history 是最近 N 次 prompt 值，用于画火花线。"""
    line = []
    if ctx_total:
        pct = min(1.0, ctx_cur / ctx_total)
        bar_n = 10
        fill = int(pct * bar_n)
        line.append(f"{A.CYA}{'█'*fill}{'░'*(bar_n-fill)}{A.R} {pct*100:4.1f}%")
    if history:
        lo, hi = min(history), max(history) or 1
        span = (hi - lo) or 1
        spark = "".join(_SPARK[int((v - lo) / span * 7)] for v in history[-20:])
        line.append(f"{A.MAG}{spark}{A.R}")
    if cache_hit or cache_miss:
        total = cache_hit + cache_miss
        rate = (cache_hit / total * 100) if total else 0
        col = A.GRN if rate >= 90 else (A.YEL if rate >= 60 else A.RED)
        line.append(f"cache {col}{rate:.0f}%{A.R}")
    if cost_usd:
        line.append(f"{A.YEL}${cost_usd:.3f}{A.R}")
    if elapsed:
        line.append(f"{A.D}{elapsed:.1f}s{A.R}")
    if prompt:
        line.append(f"{A.W}in {prompt/1000:.1f}k{A.R}")
    if completion:
        line.append(f"{A.W}out {completion/1000:.1f}k{A.R}")
    print("  " + "  ".join(line))


# ══════════════════════════════════════════════
# 4) 时间轴
# ══════════════════════════════════════════════
def timeline(events):
    """events: [{'t':'17:29','text':'启动','kind':'info'}, ...]
    kind: info/ok/warn/err"""
    colors = {"info": A.CYA, "ok": A.GRN, "warn": A.YEL, "err": A.RED}
    # [2026-10-01 字符规范] 原来是 ○ ● △ ✗ 四个图形符号，它们的
    # east_asian_width 都是 A（歧义）—— 不同终端可能算 1 列也可能算 2 列，
    # 一旦算错整行对齐就塌。这里改用宽度确定的 ASCII：
    #   i 信息 / + 完成 / ! 警告 / x 错误
    # 代价是观感朴素一点，换来的是任何终端都不会错行。
    marks = {"info": "i", "ok": "+", "warn": "!", "err": "x"}
    n = len(events)
    for i, e in enumerate(events):
        last = i == n - 1
        col = colors.get(e.get("kind", "info"), A.CYA)
        mark = marks.get(e.get("kind", "info"), "○")
        rail = "  " if last else "│ "
        print(f"{A.D}{rail}{A.R}{col}{mark}{A.R} {A.D}{e.get('t','')}{A.R}  {e.get('text','')}")


# ══════════════════════════════════════════════
# 5) 差异视图（edit_file 用）
# ══════════════════════════════════════════════
def diff_view(old, new, title="", max_lines=40):
    if title:
        print(f"{A.B}{A.CYA}▸ {title}{A.R}")
    old_lines = str(old).splitlines()
    new_lines = str(new).splitlines()
    n = 0
    for ln in difflib.unified_diff(old_lines, new_lines, lineterm="", n=2):
        if n >= max_lines:
            print(f"  {A.D}... 省略 {len(list(difflib.unified_diff(old_lines, new_lines)))-max_lines} 行{A.R}")
            break
        if ln.startswith("+++") or ln.startswith("---"):
            continue
        if ln.startswith("@@"):
            print(f"  {A.MAG}{ln}{A.R}")
        elif ln.startswith("+"):
            print(f"  {A.GRN}{ln}{A.R}")
        elif ln.startswith("-"):
            print(f"  {A.RED}{ln}{A.R}")
        else:
            print(f"  {A.D}{ln}{A.R}")
        n += 1


# ══════════════════════════════════════════════
# 6) 状态胶囊 / Badge
# ══════════════════════════════════════════════
def badge(text, kind="info"):
    colors = {"info": A.BLU, "ok": A.GRN, "warn": A.YEL, "err": A.RED, "new": A.MAG}
    c = colors.get(kind, A.BLU)
    return f"{c}[ {text} ]{A.R}"


def badge_line(items):
    """items: [(text, kind), ...]"""
    print("  " + "  ".join(badge(t, k) for t, k in items))


# ══════════════════════════════════════════════
# 7) 折叠块
# ══════════════════════════════════════════════
def collapsible(title, lines, opened=False, indent=0):
    pad = "  " * indent
    arrow = "▼" if opened else "▶"
    print(f"{pad}{A.CYA}{arrow}{A.R} {A.B}{title}{A.R} {A.D}({len(lines)} 行){A.R}")
    if opened:
        for ln in lines:
            print(f"{pad}  {A.G}│{A.R} {ln}")


# ══════════════════════════════════════════════
# 8) 进度环（环状进度）
# ══════════════════════════════════════════════
def gauge(label, value, total, width=24):
    pct = 0.0 if total <= 0 else min(1.0, value / total)
    n = int(pct * width)
    bar = f"{A.GRN}{'█'*n}{A.R}{A.D}{'░'*(width-n)}{A.R}"
    print(f"  {A.W}{_pad(label, 12)}{A.R} {bar} {A.B}{pct*100:5.1f}%{A.R}  {A.D}{value}/{total}{A.R}")


# ══════════════════════════════════════════════
# Demo
# ══════════════════════════════════════════════
if __name__ == "__main__":
    print(f"{A.B}{A.CYA}=== 代码高亮 ==={A.R}")
    code_block('''def hello(name):\n    # 问候\n    msg = "hello, " + name\n    return msg * 2  # 返回两遍\n\n@decorator\ndef run():\n    x = 42\n    return x''', "python", "example.py")

    print(f"\n{A.B}{A.CYA}=== 工具调用树 ==={A.R}")
    tool_tree([
        {"n": 2, "elapsed": 0.8, "calls": [
            {"name": "run_shell", "args": {"cmd": "ls -la", "cwd": "~/xlly-harness"}, "ok": True, "elapsed": 0.3, "result_lines": 12},
            {"name": "edit_file", "args": {"path": "cli/repl.py", "action": "patch"}, "ok": True, "elapsed": 0.1, "result_lines": 1},
        ]},
        {"n": 3, "calls": [
            {"name": "verify", "ok": False, "elapsed": 0.5, "result_lines": 3},
        ]},
    ])

    print(f"\n{A.B}{A.CYA}=== Token 仪表盘 ==={A.R}")
    token_dashboard(prompt=331000, completion=482, cache_hit=327000, cache_miss=4000,
                    cost_usd=0.032, elapsed=5.6, history=[10, 12, 8, 20, 30, 25, 40, 35, 50, 45],
                    ctx_cur=331000, ctx_total=600000)

    print(f"\n{A.B}{A.CYA}=== 时间轴 ==={A.R}")
    timeline([
        {"t": "17:29:03", "text": "会话开始", "kind": "info"},
        {"t": "17:29:05", "text": "读取配置", "kind": "ok"},
        {"t": "17:29:07", "text": "缓存命中 98%", "kind": "ok"},
        {"t": "17:29:09", "text": "备份目录膨胀 83M", "kind": "warn"},
        {"t": "17:29:12", "text": "任务完成", "kind": "ok"},
    ])

    print(f"\n{A.B}{A.CYA}=== 差异视图 ==={A.R}")
    diff_view(
        "def add(a, b):\n    return a + b\n",
        "def add(a, b):\n    # 加了注释\n    return a + b + 1\n",
        "edit_file: add()"
    )

    print(f"\n{A.B}{A.CYA}=== 状态胶囊 ==={A.R}")
    badge_line([("完成", "ok"), ("进行中", "info"), ("待确认", "warn"), ("失败", "err"), ("新功能", "new")])

    print(f"\n{A.B}{A.CYA}=== 折叠块 ==={A.R}")
    collapsible("thinking", ["步骤1 分析", "步骤2 计划", "步骤3 执行"], opened=False)

    print(f"\n{A.B}{A.CYA}=== 进度环 ==={A.R}")
    gauge("上下文", 331000, 600000)
    gauge("磁盘", 45, 100)

# ══════════════════════════════════════════════
# 9) 思考块（同色系浅灰调）
# ══════════════════════════════════════════════
def _c256(n):
    return f"\033[38;5;{n}m"


def thinking_block(text, title="thinking"):
    """灰色调同色系：框=灰青，文字=浅灰，高亮=暗青。"""
    if not str(text).strip():
        return
    import re as _r
    BORDER = _c256(66)      # 暗青灰
    TEXT   = _c256(250)     # 浅灰
    HL     = _c256(109)     # 灰蓝
    # [2026-09-28] 删除未使用的 DIM 变量（lint: assigned but never used）

    total_w = _tw() - 4
    head = f" {title} "
    top_fill = total_w - _w(head) - 2
    print(f"{BORDER}╭{head}{'─' * max(0, top_fill)}╮{A.R}")
    for ln in str(text).split(chr(10)):
        colored = ln
        # 数字高亮为灰蓝
        colored = _r.sub(r"(?<![\w.])(\d+\.?\d*)(?![\w.])",
                         lambda m: f"{HL}{m.group(1)}{A.R}{TEXT}", colored)
        # 引号内容高亮为灰蓝
        colored = _r.sub(r'"[^"]*"',
                         lambda m: f"{HL}{m.group(0)}{A.R}{TEXT}", colored)
        body = _pad(_cut(colored, total_w - 4), total_w - 4)
        print(f"{BORDER}│{A.R} {TEXT}{body}{A.R} {BORDER}│{A.R}")
    print(f"{BORDER}╰{'─' * (total_w - 2)}╯{A.R}")


# ══════════════════════════════════════════════
# 10) 正文块（同色系亮调）
# ══════════════════════════════════════════════
def answer_block(text, title="回答"):
    """同色系亮调：框=亮青，文字=亮白，高亮=亮黄/亮绿。"""
    if not str(text).strip():
        return
    import re as _r
    BORDER = _c256(51)      # 亮青
    TEXT   = _c256(231)     # 亮白
    YEL    = _c256(226)     # 亮黄
    GRN    = _c256(46)      # 亮绿
    CYA    = _c256(87)      # 亮青高亮

    total_w = _tw() - 2
    head = f" {title} "
    top_fill = total_w - _w(head) - 2
    print(f"{BORDER}╭{head}{'─' * max(0, top_fill)}╮{A.R}")
    for ln in str(text).split(chr(10)):
        colored = ln
        # `code` 高亮为亮青
        colored = _r.sub(r"`([^`]+)`",
                         lambda m: f"{CYA}{m.group(1)}{A.R}{TEXT}", colored)
        # 数字亮黄
        colored = _r.sub(r"(?<![\w.])(\d+\.?\d*)(?![\w.])",
                         lambda m: f"{YEL}{m.group(1)}{A.R}{TEXT}", colored)
        # 引号内容亮绿
        colored = _r.sub(r'"[^"]*"',
                         lambda m: f"{GRN}{m.group(0)}{A.R}{TEXT}", colored)
        body = _pad(_cut(colored, total_w - 4), total_w - 4)
        print(f"{BORDER}│{A.R} {TEXT}{body}{A.R} {BORDER}│{A.R}")
    print(f"{BORDER}╰{'─' * (total_w - 2)}╯{A.R}")


# ── 单独 demo ───────────────────────────────
if __name__ == "__main__" and os.environ.get("DEMO_BLOCKS"):
    thinking_block(
        "The user wants colored output. Let me check 42 files and compare \"version\" 0.25.1.\n"
        "First I should read cli/repl.py to see the render logic.",
        "thinking"
    )
    print()
    answer_block(
        "当前状态如下：\n"
        "版本 0.25.1，模型 deepseek-chat\n"
        "上下文已用 55%，缓存命中 98%",
        "回答"
    )
