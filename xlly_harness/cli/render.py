"""XLLY 输出渲染引擎 v1.0
设计：只用 print + ANSI，不用 rich.Live（避免刷屏）。
图形用 Unicode box-drawing，宽度按终端自动适配，中文按 2 列算。
"""
import os
import shutil
import unicodedata


class C:
    RESET = "\033[0m"; DIM = "\033[2m"; BOLD = "\033[1m"
    WHITE = "\033[97m"; GREY = "\033[90m"; RED = "\033[91m"
    GREEN = "\033[92m"; YELLOW = "\033[93m"; BLUE = "\033[94m"
    MAGENTA = "\033[95m"; CYAN = "\033[96m"

if os.environ.get("NO_COLOR"):
    for k in list(vars(C)):
        if not k.startswith("_"):
            setattr(C, k, "")


def _cw(ch):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(ch)

_ANSI_RE = None


def _strip_ansi(s):
    """去掉 ANSI 转义序列（量宽度前必须先过这一步）。"""
    s = str(s)
    if "\x1b" not in s:
        return s
    global _ANSI_RE
    if _ANSI_RE is None:
        import re as _re
        _ANSI_RE = _re.compile("\x1b\\[[0-9;?]*[A-Za-z]")
    return _ANSI_RE.sub("", s)


def w(s):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(s)

def term_width(default=80):
    try: return shutil.get_terminal_size((default, 24)).columns
    except Exception: return default


def _pad(s, target):
    return s + " " * max(0, target - w(s))


def _cut(s, maxw):
    if w(s) <= maxw: return s
    out = []; cur = 0
    for ch in str(s):
        c = _cw(ch)
        if cur + c > maxw - 1: break
        out.append(ch); cur += c
    return "".join(out) + "…"


# ── 分隔 ──────────────────────────────────────
def hr(char="─", color=None):
    print(f"{color or C.GREY}{char * term_width()}{C.RESET}")


def blank(n=1):
    print("\n" * n, end="")


# ── 标题 ──────────────────────────────────────
def h1(text):
    print()
    print(f"{C.BOLD}{C.CYAN}▌ {text}{C.RESET}")
    print(f"{C.CYAN}{'━' * min(term_width(), w(text) + 4)}{C.RESET}")


def h2(text):
    print(f"\n{C.BOLD}{C.WHITE}- {text}{C.RESET}")


def h3(text):
    print(f"{C.CYAN}  · {text}{C.RESET}")


# ── 结构化内容 ─────────────────────────────────
def bullet(items, indent=2, marker="•", color=None):
    color = color or C.WHITE
    for it in items:
        print(f"{' ' * indent}{C.CYAN}{marker}{C.RESET} {color}{it}{C.RESET}")


def numbered(items, indent=2):
    for i, it in enumerate(items, 1):
        print(f"{' ' * indent}{C.CYAN}{i:>2}.{C.RESET} {it}")


def kv(pairs, indent=2, key_color=None, sep=": "):
    key_color = key_color or C.CYAN
    items = list(pairs.items()) if isinstance(pairs, dict) else list(pairs)
    if not items: return
    kw = max(w(str(k)) for k, _ in items)
    for k, v in items:
        print(f"{' ' * indent}{key_color}{_pad(str(k), kw)}{C.RESET}{sep}{v}")


def table(headers, rows, indent=2):
    if not headers and not rows: return
    cols = len(headers)
    widths = [w(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            if i < cols:
                widths[i] = max(widths[i], w(str(cell)))
    maxw = max(6, (term_width() - indent - 3 * cols - 1) // max(cols, 1))
    widths = [min(x, maxw) for x in widths]
    pad = " " * indent

    def _row(cells, color=None):
        parts = [_pad(_cut(str(c), widths[i]), widths[i]) for i, c in enumerate(cells)]
        line = " │ ".join(parts)
        return f"{pad}{color or ''}{line}{C.RESET if color else ''}"

    print(_row(headers, C.BOLD + C.CYAN))
    print(f"{pad}{C.GREY}{'─┼─'.join('─' * x for x in widths)}{C.RESET}")
    for row in rows:
        print(_row(list(row) + [""] * (cols - len(row))))


def success(text): print(f"{C.GREEN}[ok]{C.RESET} {text}")
def warn(text):    print(f"{C.YELLOW}⚠{C.RESET} {text}")
def error(text):   print(f"{C.RED}[!!]{C.RESET} {text}")
def info(text):    print(f"{C.CYAN}ℹ{C.RESET} {text}")


# ── 面板 ──────────────────────────────────────
def panel(title, content, color=None, indent=0):
    color = color or C.CYAN
    pad = " " * indent
    inner = term_width() - indent - 2
    tstr = f" {title} " if title else ""
    top = "╭" + tstr + "─" * max(0, inner - w(tstr)) + "╮"
    bot = "╰" + "─" * inner + "╯"
    print(f"{pad}{color}{top}{C.RESET}")
    lines = content if isinstance(content, list) else str(content).split("\n")
    cw_ = inner - 2
    for ln in lines:
        print(f"{pad}{color}│{C.RESET} {_pad(_cut(str(ln), cw_), cw_)} {color}│{C.RESET}")
    print(f"{pad}{color}{bot}{C.RESET}")


# ── 数据可视化 ─────────────────────────────────
def progress(cur, total, width=30, label="", filled="█", empty="░"):
    pct = 0.0 if total <= 0 else min(1.0, cur / total)
    n = int(pct * width)
    bar = filled * n + empty * (width - n)
    tail = f" {cur}/{total}" if total > 0 else ""
    print(f"  {C.CYAN}{bar}{C.RESET} {C.BOLD}{pct*100:5.1f}%{C.RESET}{tail}  {label}")


def bar_chart(data, width=40, indent=2):
    items = list(data.items()) if isinstance(data, dict) else list(data)
    if not items: return
    maxv = max(v for _, v in items) or 1
    maxl = max(w(str(k)) for k, _ in items)
    for k, v in items:
        n = int((v / maxv) * width)
        print(f"{' ' * indent}{C.CYAN}{_pad(str(k), maxl)}{C.RESET}  {C.GREEN}{'▇' * n}{C.RESET} {v}")


def sparkline(values):
    if not values: return
    blocks = "▁▂▃▄▅▆▇█"
    lo, hi = min(values), max(values)
    span = hi - lo or 1
    line = "".join(blocks[int((v - lo) / span * (len(blocks) - 1))] for v in values)
    print(f"  {C.CYAN}{line}{C.RESET}")


def tree(node, indent=2, prefix=""):
    """统一 tree 渲染：与 cli/rich.py 的 tree 块同源。
    兼容嵌套字典 {根:{子}} / {root,children} / {name,children} / 列表。"""
    try:
        from .rich import normalize_tree
        root, children = normalize_tree(node)
    except Exception:
        # 回退：只认嵌套字典
        if not isinstance(node, dict):
            return
        root = ""
        def _fb(n):
            r = []
            if isinstance(n, dict):
                for k, v in n.items():
                    r.append({"name": str(k), "children": _fb(v)})
            return r
        children = _fb(node)

    pad = " " * indent
    if root:
        print(f"{pad}{C.CYAN}{root}{C.RESET}")

    def _walk(n, pre, last):
        branch = "└── " if last else "├── "
        print(f"{pad}{C.CYAN}{pre}{branch}{n.get('name', '')}{C.RESET}")
        kids = n.get("children") or []
        nxt = pre + ("    " if last else "│   ")
        for i, ch in enumerate(kids):
            _walk(ch, nxt, i == len(kids) - 1)

    for i, ch in enumerate(children):
        _walk(ch, prefix, i == len(children) - 1)


# ── 超文本 ────────────────────────────────────
def logo(art, color=None):
    color = color or C.CYAN
    tw = term_width()
    for ln in art.strip("\n").split("\n"):
        print(" " * max(0, (tw - w(ln)) // 2) + f"{color}{ln}{C.RESET}")


_FONT = {
    "A": [" █ ", "█ █", "███", "█ █", "█ █"], "B": ["██ ", "█ █", "██ ", "█ █", "██ "],
    "C": [" ██", "█  ", "█  ", "█  ", " ██"], "D": ["██ ", "█ █", "█ █", "█ █", "██ "],
    "E": ["███", "█  ", "██ ", "█  ", "███"], "F": ["███", "█  ", "██ ", "█  ", "█  "],
    "G": [" ██", "█  ", "█ █", "█ █", " ██"], "H": ["█ █", "█ █", "███", "█ █", "█ █"],
    "I": ["███", " █ ", " █ ", " █ ", "███"], "J": ["  █", "  █", "  █", "█ █", " █ "],
    "K": ["█ █", "█ █", "██ ", "█ █", "█ █"], "L": ["█  ", "█  ", "█  ", "█  ", "███"],
    "M": ["█ █", "███", "███", "█ █", "█ █"], "N": ["█ █", "███", "███", "███", "█ █"],
    "O": [" █ ", "█ █", "█ █", "█ █", " █ "], "P": ["██ ", "█ █", "██ ", "█  ", "█  "],
    "Q": [" █ ", "█ █", "█ █", "██ ", " ██"], "R": ["██ ", "█ █", "██ ", "█ █", "█ █"],
    "S": [" ██", "█  ", " █ ", "  █", "██ "], "T": ["███", " █ ", " █ ", " █ ", " █ "],
    "U": ["█ █", "█ █", "█ █", "█ █", " █ "], "V": ["█ █", "█ █", "█ █", " █ ", " █ "],
    "W": ["█ █", "█ █", "███", "███", "█ █"], "X": ["█ █", "█ █", " █ ", "█ █", "█ █"],
    "Y": ["█ █", "█ █", " █ ", " █ ", " █ "], "Z": ["███", "  █", " █ ", "█  ", "███"],
    "0": [" █ ", "█ █", "█ █", "█ █", " █ "], "1": [" █ ", "██ ", " █ ", " █ ", "███"],
    "2": ["██ ", "  █", " █ ", "█  ", "███"], "3": ["██ ", "  █", " █ ", "  █", "██ "],
    "4": ["█ █", "█ █", "███", "  █", "  █"], "5": ["███", "█  ", "██ ", "  █", "██ "],
    "6": [" ██", "█  ", "██ ", "█ █", " █ "], "7": ["███", "  █", " █ ", " █ ", " █ "],
    "8": [" █ ", "█ █", " █ ", "█ █", " █ "], "9": [" █ ", "█ █", " ██", "  █", "██ "],
    " ": ["   ", "   ", "   ", "   ", "   "], "-": ["   ", "   ", "███", "   ", "   "],
    ".": ["   ", "   ", "   ", "   ", " █ "], "!": [" █ ", " █ ", " █ ", "   ", " █ "],
    "?": ["██ ", "  █", " █ ", "   ", " █ "],
}


def big_text(text, color=None):
    color = color or C.CYAN
    text = text.upper()
    rows = [""] * 5
    for ch in text:
        g = _FONT.get(ch, _FONT["?"])
        for i in range(5):
            rows[i] += g[i] + " "
    for ln in rows:
        print(f"{color}{ln}{C.RESET}")


def step_bar(n, total=None, elapsed=None):
    right = [f"{n}/{total}" if total else f"{n}"]
    if elapsed is not None:
        right.append(f"{elapsed:.1f}s")
    mid = " 步骤 " + " · ".join(right) + " "
    print(f"\n{C.DIM}{'─' * 4}{mid}{'─' * max(0, term_width() - w(mid) - 8)}{C.RESET}")


# ── Demo ──────────────────────────────────────
if __name__ == "__main__":
    big_text("XLLY")
    blank()
    h1("项目状态报告")
    kv({"版本": "0.25.1", "模型": "DeepSeek-V4.1-Flash", "effort": "low", "进程": "1 个", "端口": "8765"})
    h2("代码规模")
    table(["模块", "行数", "说明"], [["loop.py", "412", "主循环"], ["repl.py", "1930", "TUI"], ["render.py", "320", "本模块"]])
    h2("资源占用")
    progress(331000, 600000, label="上下文")
    progress(45, 100, label="磁盘")
    h2("模块分布")
    bar_chart({"tools": 163, "agent": 12, "storage": 8, "web": 5})
    h2("目录树")
    tree({"xlly_harness/": {"agent/": {"loop.py": "", "prompt.py": ""}, "cli/": {"repl.py": "", "render.py": ""}, "tools/": {"registry.py": ""}}})
    blank()
    success("所有检查通过")
    warn("备份目录已膨胀到 83M")
    error("无致命错误")
    info("下次运行前请清理会话")
    blank()
    panel("下一步", ["运行 xlly 查看新 UI", "测试 3 种输出场景", "如有问题回滚 render.py"])
    step_bar(2, 12, 5.6)
