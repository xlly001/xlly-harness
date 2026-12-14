# -*- coding: utf-8 -*-
"""用真实 /v1/status 数据驱动底部固定区（零第三方依赖）。

目的：把 cli/footer.py 接到 XLLY 真实状态上，直接看成品效果。
后端没起时自动退回占位数据，不报错。

运行：python xlly-harness/examples/footer-live-demo.py
退出：Ctrl+C
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

# 可移植定位：本文件在 <repo>/xlly-harness/examples/，上溯两层即仓库根
_HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _HARNESS)

from xlly_harness.cli.footer import Footer, dw   # noqa: E402

BASE = (os.environ.get("XLLY_SERVER") or "http://127.0.0.1:8765").rstrip("/")
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

C = {
    "R": "\x1b[0m", "DIM": "\x1b[2m", "BOLD": "\x1b[1m",
    "CYAN": "\x1b[36m", "MAG": "\x1b[35m", "YEL": "\x1b[33m",
    "GRN": "\x1b[32m", "GRAY": "\x1b[90m", "RED": "\x1b[31m",
}


def get_status(timeout=2.0):
    """尽力取后端状态；失败返回 None。"""
    try:
        with _OPENER.open(BASE + "/v1/status", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except Exception:
        return None


def build_status(st: dict) -> str:
    """拼出状态行：模型 · 余额 · 上下文占比 · 步数。"""
    if not st:
        return (C["DIM"] + "（后端未启动，显示占位）" + C["R"] + " " +
                C["GRAY"] + "│" + C["R"] + " " + C["CYAN"] + "git:master" +
                C["R"])
    model = st.get("model") or "-"
    ws = st.get("workspace") or "default"
    sess = st.get("session") or "-"
    tok = st.get("tokens") or {}
    total = tok.get("total") or 0
    ctx = st.get("ctx") or {}
    ratio = int((ctx.get("ratio") or 0) * 100)
    bar_w = 10
    filled = int(ratio / 100.0 * bar_w)
    bar = (C["YEL"] + "█" * filled + C["DIM"] + "░" * (bar_w - filled) +
           C["R"])
    parts = [
        C["BOLD"] + str(model) + C["R"],
        C["DIM"] + ws + "/" + str(sess) + C["R"],
    ]
    # 余额不在 /v1/status 里：先读 cli 缓存，缓存空就同步查一次（有 5s TTL）
    _bt = None
    try:
        from xlly_harness.cli.inputbox import _ibox_balance_text
        _bt = _ibox_balance_text()
    except Exception:
        _bt = None
    if not _bt or _bt == "--":
        try:
            from xlly_harness import balance as _B
            _bt = _B.fmt_line(_B.query_balance(timeout=5))
        except Exception:
            _bt = None
    if _bt and _bt != "--":
        parts.append(C["GRN"] + "余额 " + _bt + C["R"])
    if total:
        parts.append(C["DIM"] + "%s tok" % total + C["R"])
    parts.append(bar + " %d%%" % ratio)
    return (" " + C["GRAY"] + "│" + C["R"] + " ").join(parts)


def build_hint(mode="plan", agents=1) -> str:
    return (C["DIM"] + "⏸ %s mode on (shift+tab to cycle) · ← %d agent" %
            (mode, agents) + C["R"])


SCRIPT = [
    (C["CYAN"], "❯ 帮我看看当前状态"),
    (C["GRAY"], "· 读取 /v1/status，检查会话与用量"),
    ("", ""),
    (C["YEL"], "● 状态已取回"),
    (C["DIM"], "  模型 / 会话 / 余额 已同步到下方固定状态行"),
    ("", ""),
    (C["GRN"], "✓ 底部三行是绝对定位画上去的，不在滚动区里"),
    (C["DIM"], "  内容区每写一行，终端在 [1;%d] 区域内自己上滚"),
    ("", ""),
    (C["YEL"], "● 继续输出，观察底部是否纹丝不动"),
]


def _diag(foot, stage: str) -> None:
    """把真实判定打到 stderr（不占滚动区，避免干扰观察）。"""
    import shutil
    try:
        ts = shutil.get_terminal_size((80, 24))
        tinfo = "%dx%d" % (ts.columns, ts.lines)
    except Exception as e:
        tinfo = "err:" + type(e).__name__
    try:
        it = sys.stdout.isatty()
    except Exception:
        it = "err"
    g = foot.g
    try:
        from xlly_harness.cli.footer import _win_console_mode
        cm = _win_console_mode()
        cm_s = "句柄有效" if cm else "句柄无效/非控制台"
    except Exception as ex:
        cm_s = "<%s>" % type(ex).__name__
    sys.stderr.write(
        "[diag %s] stdout.isatty=%s  get_terminal_size=%s  "
        "cols=%d rows=%d  enabled=%s active=%s  STD_OUT=%s\n"
        "            滚动区=%d..%d  分隔=%d 输入=%d 状态=%d 提示=%d\n"
        % (stage, it, tinfo, foot.cols, foot.rows, foot.enabled,
           foot._active, cm_s, g["scroll_top"], g["scroll_bot"], g["sep"],
           g["inp"], g["sta"], g["hint"]))
    sys.stderr.flush()


def main() -> int:
    # ── 终端能力探针（打到 stderr，不占滚动区）──
    if os.environ.get("XLLY_FOOTER_PROBE"):
        import ctypes
        i = sys.stdin
        o = sys.stdout
        e = sys.stderr
        sys.stderr.write("── 终端探针 ──\n")
        sys.stderr.write("  stdin .isatty()  = %r\n" %
                         (i.isatty() if hasattr(i, "isatty") else "n/a"))
        sys.stderr.write("  stdout.isatty()  = %r\n" %
                         (o.isatty() if hasattr(o, "isatty") else "n/a"))
        sys.stderr.write("  stderr.isatty()  = %r\n" %
                         (e.isatty() if hasattr(e, "isatty") else "n/a"))
        for f, nm in ((i, "stdin"), (o, "stdout"), (e, "stderr")):
            try:
                sys.stderr.write("  %-6s .fileno() = %r\n" % (nm, f.fileno()))
            except Exception as ex:
                sys.stderr.write("  %-6s .fileno() = <%s>\n" %
                                 (nm, type(ex).__name__))
        sys.stderr.write("  stdout.encoding  = %r\n" %
                         getattr(o, "encoding", None))
        try:
            import shutil as _s
            _t = _s.get_terminal_size((0, 0))
            sys.stderr.write("  terminal_size    = %dx%d\n" %
                             (_t.columns, _t.lines))
        except Exception as ex:
            sys.stderr.write("  terminal_size    = <%s>\n" % type(ex).__name__)
        for k in ("TERM", "WT_SESSION", "MSYSTEM", "ConEmuANSI", "COLUMNS",
                  "LINES"):
            sys.stderr.write("  %-15s = %r\n" % (k, os.environ.get(k)))
        if os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                for h, nm in ((-11, "STD_OUTPUT"), (-12, "STD_ERROR"),
                              (-10, "STD_INPUT")):
                    hh = k32.GetStdHandle(h)
                    m = ctypes.c_ulong()
                    ok = k32.GetConsoleMode(hh, ctypes.byref(m))
                    sys.stderr.write(
                        "  %-10s GetConsoleMode ok=%s mode=0x%04x err=%d\n" %
                        (nm, bool(ok), m.value & 0xFFFF,
                         k32.GetLastError()))
            except Exception as ex:
                sys.stderr.write("  GetConsoleMode 异常: %s\n" %
                                 type(ex).__name__)
        sys.stderr.write("── 探针结束 ──\n")
        sys.stderr.flush()

    st = get_status()
    foot = Footer()                      # 默认 alt_screen=True + 接管鼠标滚轮
    mouse = foot._mouse
    foot.set_hint(build_hint())
    foot.set_status(build_status(st))
    foot.set_input("")
    _diag(foot, "安装前")
    foot.install()
    _diag(foot, "安装后")

    from xlly_harness.cli.footer import RawInput
    ri = RawInput(foot)
    raw_ok = ri.open()
    sys.stderr.write("[diag] RawInput.open()=%s alt_screen=%s mouse=%s\n"
                     % (raw_ok, foot._alt, mouse))
    sys.stderr.flush()

    history = []

    def on_scroll(delta):
        """滚轮/PageUp/PageDown -> 内容视口偏移（底部不参与）。"""
        return foot.scroll(delta)

    try:
        foot.emit(C["DIM"] + "后端: " + BASE +
                  ("  （已连接）" if st else "  （不可达，占位数据）") + C["R"])
        rows = foot.g["scroll_bot"]
        for color, line in SCRIPT:
            txt = line % rows if "%d" in line else line
            foot.emit((color + txt + C["R"]) if txt else "")
            time.sleep(0.10)
        # 灌足内容，方便验证滚轮
        for i in range(1, 61):
            foot.emit(C["DIM"] + "· 填充行 %d —— 用滚轮上下看，底部不应移动" % i +
                      C["R"])
        foot.emit("")
        foot.emit(C["CYAN"] + "── 现在开始真输入 ──" + C["R"])
        foot.emit(C["DIM"] + "   回车提交 / 退格删除 / ↑↓ 历史" + C["R"])
        foot.emit(C["DIM"] + "   鼠标滚轮 或 PgUp/PgDn 上滑看历史" + C["R"])
        foot.emit(C["DIM"] + "   Ctrl+C 退出" + C["R"])
        foot.emit("")

        while True:
            line = ri.read_line("", history=history, on_scroll=on_scroll)
            if line is None:                     # Ctrl+C / Ctrl+D
                break
            if not line.strip():
                continue
            history.append(line)
            foot.emit(C["CYAN"] + "❯ " + C["R"] + line)
            foot.emit(C["GRAY"] + "· （这里接 agent 回复）" + C["R"])
            foot.emit("")
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        ri.close()
        foot.close()


if __name__ == "__main__":
    sys.exit(main())
