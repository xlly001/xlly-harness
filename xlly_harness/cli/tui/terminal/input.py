"""VT/POSIX 键盘字节解码（从 tui_loop.py 抽出，纯函数、可单测）。

终端适配器/旧 Terminal 都通过本模块解码；平台差异只体现在“读字节”的
adapter 里，不在这里。

[2026-10-25 · 去自研轮子改造 P1] 本模块另外承担**行编辑后端的唯一接线点**：
`line_reader()` 按 `optional_deps.available("prompt_toolkit")` 选后端 ——
有库用 prompt_toolkit（补全/历史/粘贴/键位），无库用标准库 `input()`。
下面的键解码函数行为完全不变（缺库回退时现状即正确，不要顺手改）。
"""
from __future__ import annotations

import os
import re

from ....optional_deps import available


WIN_EXT = {
    "H": "up", "P": "down", "K": "left", "M": "right",
    "G": "home", "O": "end", "I": "pgup", "Q": "pgdn",
    "S": "del", "R": "ins", "<": "f2",
}


_WIN_CTRL = {
    "\x01": "ctrl+a", "\x03": "ctrl+c", "\x04": "ctrl+d",
    "\x05": "ctrl+e", "\x06": "ctrl+f", "\x07": "ctrl+g",
    "\x0a": "newline", "\x0b": "ctrl+k", "\x0c": "ctrl+l", "\x0e": "ctrl+n",
    "\x10": "ctrl+p", "\x12": "ctrl+r", "\x14": "ctrl+t", "\x15": "ctrl+u",
    "\x16": "ctrl+v",
    "\x17": "ctrl+w", "\x18": "ctrl+x", "\x0f": "ctrl+o",
    "\x1a": "ctrl+z", "\x19": "ctrl+y",
}
# [2026-11-10 修·TUI 输入框什么都粘贴不了] 这张表**只收控制字节**，缺 `\x16`
# 时 Ctrl+V 会落到 ("char", "\x16")，再被输入卫生 `clean_text` 清成空串——
# 终端不替我们粘贴的那一类（xterm / 部分 SSH / XLLY_TUI_PASTE=raw）因此
# 静默无反应。补上后走 KeysMixin._key_ctrl 的剪贴板兜底；读不到时由
# ComposerMixin._paste 给出既有提示，不再静默。`win_key` 与 `posix_key`
# 共用本表，两条读路径行为一致。


def _decode_mb(buf, enc):
    """严格按会话编码解一个多字节字符：返回 (char, consumed) 或 (None, 0) 等更多字节。

    不能“UTF-8 失败就试 GBK”：UTF-8 三字节字符的前两字节经常是合法 GBK 双字节，
    提前按 GBK 解就会得到「浣犲ソ」这类乱码。
    """
    b0 = buf[0]
    if enc in ("utf-8", "utf8", "cp65001"):
        if b0 < 0x80:
            return None, 0
        if 0xC2 <= b0 <= 0xDF:
            need = 2
        elif 0xE0 <= b0 <= 0xEF:
            need = 3
        elif 0xF0 <= b0 <= 0xF4:
            need = 4
        else:
            return "?", 1
        if len(buf) < need:
            return None, 0
        try:
            return buf[:need].decode("utf-8"), need
        except UnicodeDecodeError:
            return "?", 1
    # 传统双字节代码页（cp936 等）
    if b0 < 0x80:
        return None, 0
    if len(buf) < 2:
        return None, 0
    try:
        return buf[:2].decode(enc), 2
    except (UnicodeDecodeError, LookupError):
        return "?", 1


def win_key(ch):
    """msvcrt.getwch() 的一个字符 → 语义键名（或 ("char", ch)）。"""
    if ch in _WIN_CTRL:
        return _WIN_CTRL[ch]
    if ch in ("\r",):
        return "enter"
    if ch in ("\x08", "\x7f"):
        return "backspace"
    if ch == "\t":
        return "tab"
    if ch == "\x1b":
        return "esc"
    return ("char", ch)


#: [2026-10-26 用户反馈「云端还会把鼠标事件输入到输入框」] SGR 鼠标 body 形状：
#: `35;97;29M` / `113;29M` / `<35;97;29M`。SSH 下 ESC 和 `[` 可能**都**被丢掉，
#: 只剩这一段；`_escape_incomplete` 只在首字节是 ESC 时才拦截，于是它以普通
#: 字节到达 `posix_key`，被逐字符解成 `3`、`5`、`;` … 打进输入框。
#: 约束：必须 ≥2 段数字 + `M/m` 结尾（单段 `3M` 不吞，降低误伤）。
_SGR_MOUSE_BODY = re.compile(r"^\[?(?:<)?\d+(?:;\d+){1,2}[Mm]$")

#: 字节流开头直接出现的裸 SGR 残段（含可选的 `[`/`<` 前缀，但不含 ESC）。
#: 只在**流开头**匹配，用于 `vt_key` 整段吞掉，不参与逐字符解析。
_BARE_MOUSE_HEAD = re.compile(rb"^\[?(?:<)?\d+(?:;\d+){1,2}[Mm]")

#: 上一个序列被切断后残留的结尾 M/m（形如 "MM[<35;..."）——
#: 必须剥掉，否则后面的残片会被当文本。
_MOUSE_TAIL = re.compile(rb"^[Mm]+(?=\[)")


def _drop_mouse_residue(b):
    """整段是否是一条「前缀已丢」的 SGR 鼠标残段（是则整段丢掉）。"""
    try:
        return bool(b) and bool(_SGR_MOUSE_BODY.match(b.decode("ascii")))
    except (UnicodeDecodeError, AttributeError):
        return False


def _escape_incomplete(b):
    """ESC 序列还没收完？是则等待，**绝不能把半截 CSI 当普通字符**。

    Termux/Android 的触摸滚动会发 SGR 鼠标序列（如 ``\\x1b[<65;74;66M``）。
    这些字节经常被 read() 拆成 ``\\x1b[<`` + ``65;74;66M`` 两段；旧实现只对
    “只有 ESC”做超时等待，半截 CSI 直接交给 posix_key 返回 unknown 并清空缓冲，
    后半段就被当文字塞进输入框。这里按 CSI 的 final byte（0x40-0x7e）判断完整性。
    """
    if not b or not b.startswith(b"\x1b"):
        # [2026-10-28] 裸残片前半段："[<35;115;20"（结尾 M 还在下一片里）。
        # 这类碎片没有 ESC 也没有结尾字母，以前直接落到字符分支逐个插进
        # 输入框。要求出现分号才等（避免把用户输入的 "[123" 卡住）。
        if b and b[:1] in (b"[", b"<") and len(b) < 32:
            try:
                s = b.decode("ascii")
            except UnicodeDecodeError:
                return False
            if re.match(r"^\[?(?:<)?\d+;\d+(?:;\d+){0,1}$", s):
                return True
        return False
    if len(b) == 1:
        return True
    intro = b[1:2]
    if intro == b"[":
        for ch in b[2:]:
            if 0x40 <= ch <= 0x7E:
                return False
        return True
    if intro == b"O":
        return len(b) < 3
    return False


def posix_key(seq):
    """POSIX 一段字节（可能含 ESC 序列）→ 语义键名。

    只解码本项目用到的序列；未知序列返回 ("unknown", seq)。
    """
    if not seq:
        return None
    b = seq if isinstance(seq, bytes) else str(seq).encode("utf-8", "ignore")
    # [2026-10-28] 上一个序列被切断残留的结尾 M/m（形如 "MM[<35;..."）先剥掉，
    # 否则后面的残片会走到字符分支，整串插进输入框。
    if b[:1] in (b"M", b"m"):
        b2 = _MOUSE_TAIL.sub(b"", b)
        if b2 != b:
            b = b2
            if not b:
                return ("unknown", b)
    # [2026-10-26] ESC 与 `[` 都被丢掉的 SGR 鼠标残段：整段丢弃，绝不逐字符进框。
    if _drop_mouse_residue(b):
        return ("unknown", b)
    esc = b"\x1b"
    if b.startswith(esc):
        rest = b[1:]
        if rest.startswith(b"["):
            tail = rest[1:]
            # [2026-11-10 · L08 收口] xterm 焦点上报（DEC 1004）：`ESC [ I`
            # 获得焦点 / `ESC [ O` 失去焦点。此前 `read_key_win` /
            # `read_key_posix` 各自 `startswith` 特判一遍，`posix_key` 反而不
            # 认 —— 同一语义三份实现，换一条读路径就漏。失焦是「指针移出
            # 窗口后不再上报 release」的唯一信号，漏掉它选区就永久卡在画面
            # 上，所以只留这一处解码。
            if tail in (b"I", b"O"):
                return "focus_in" if tail == b"I" else "focus_out"
            if tail.startswith(b"<"):
                m = re.match(rb"<(\d+);(\d+);(\d+)([Mm])", tail)
                if m:
                    btn = int(m.group(1))
                    mx, my = int(m.group(2)), int(m.group(3))
                    if m.group(4) == b"M":
                        if btn & 64:
                            # [2026-10-21] 滚轮带坐标：落在右侧栏上方时由
                            # handle_key 路由去滚动侧栏，否则滚动对话。
                            return (("wheel_up" if (btn & 1) == 0
                                     else "wheel_down"), mx, my)
                        if btn & 32:
                            # 1003 any-event：无按键移动 = hover；按住拖动 = drag
                            if (btn & 3) == 3:
                                return ("mouse_move", mx, my)
                            if (btn & 3) == 0:
                                return ("mouse_drag", mx, my)
                            return ("mouse_other", mx, my)
                        if (btn & 3) == 0:
                            return ("mouse_click", mx, my)
                        return ("mouse_other", mx, my)
                    return ("mouse_release", mx, my)
            # [2026-10-20] 现代终端的修饰键编码（opencode 同款）：
            #   CSI u（kitty/Windows Terminal）: \x1b[13;2u = Shift+Enter
            #   带修饰的方向键: \x1b[1;5C = Ctrl+→ / \x1b[1;3D = Alt+←
            #   F2: \x1b[12~ / \x1bOQ；Shift+Tab: \x1b[Z
            if tail == b"Z":
                return "shift+tab"
            m = re.match(rb"(\d+)(?:;(\d+))?([A-Za-z~u])", tail)
            if m:
                code = int(m.group(1))
                mod = int(m.group(2) or 1)
                final = m.group(3)
                if final == b"u" and code == 13:
                    return "newline"        # Shift/Ctrl/Alt+Enter 都按换行
                base = {b"A": "up", b"B": "down", b"C": "right",
                        b"D": "left", b"H": "home", b"F": "end"}.get(final)
                if base is not None:
                    bits = mod - 1
                    if bits & 4:
                        return "ctrl+" + base
                    if bits & 2:
                        return "alt+" + base
                    if bits & 1:
                        return "shift+" + base
                if code == 12 and final == b"~":
                    return "f2"
            return {
                b"A": "up", b"B": "down", b"C": "right", b"D": "left",
                b"H": "home", b"F": "end",
                b"5~": "pgup", b"6~": "pgdn", b"3~": "del", b"2~": "ins",
                b"12~": "f2",
            }.get(tail, ("unknown", b))
        if rest.startswith(b"O"):
            tail = rest[1:]
            return {b"A": "up", b"B": "down", b"C": "right", b"D": "left",
                    b"H": "home", b"F": "end", b"Q": "f2"}.get(
                        tail, ("unknown", b))
        # Alt+键：ESC + 单字节
        if len(rest) == 1:
            try:
                return ("alt", rest.decode("utf-8", "ignore"))
            except Exception:                                # noqa: BLE001
                return ("unknown", b)
        return ("unknown", b)
    if len(b) == 1:
        ch = b.decode("latin-1")
        if ch in _WIN_CTRL:
            return _WIN_CTRL[ch]
        if ch in ("\r",):
            return "enter"
        if ch in ("\x08", "\x7f"):
            return "backspace"
        if ch == "\t":
            return "tab"
        if ch == "\x1b":
            return "esc"
        return ("char", ch)
    # UTF-8 多字节字符
    try:
        return ("char", b.decode("utf-8"))
    except Exception:                                        # noqa: BLE001
        return ("unknown", b)


def vt_key(buf, enc="utf-8"):
    """从 VT 字节流里取一个键：返回 (key, consumed)；不完整返回 (None, 0)。"""
    if not buf:
        return None, 0
    # [2026-10-26 用户反馈「云端还会把鼠标事件输入到输入框」] ESC 与 `[` 都被丢掉
    # 的 SGR 鼠标残段（`35;97;29M`）：必须**整段**吞掉。这里是唯一能看到整段
    # 字节的地方；再往下 `posix_key` 是逐字节的，会把 `3` 当成可打印字符。
    _m = _BARE_MOUSE_HEAD.match(buf)
    if _m:
        return ("unknown", buf[:_m.end()]), _m.end()
    if buf[0:1] == b"\x1b":
        if len(buf) < 2:
            return None, 0
        # [2026-10-21 用户反馈「按 Esc 有时候没退菜单」] 真 Esc 键与紧随的
        # 鼠标事件在同一 read 里合并时是 `\x1b\x1b[<...`：旧逻辑当 Alt+Esc
        # 吞成 unknown，菜单不退、后半截还进输入框。这里第一个 ESC 就是键。
        if buf[1:2] == b"\x1b":
            return "esc", 1
        if buf[1:2] == b"[":
            for i in range(2, len(buf)):
                if 0x40 <= buf[i] <= 0x7e:
                    return posix_key(buf[:i + 1]), i + 1
            return None, 0
        if buf[1:2] == b"O":
            if len(buf) >= 3:
                return posix_key(buf[:3]), 3
            return None, 0
        return posix_key(buf[:2]), 2
    if buf[0] < 0x80:
        return posix_key(buf[:1]), 1
    ch, used = _decode_mb(buf, enc)
    if ch is None:
        return None, 0
    if ch == "?":
        return ("unknown", buf[:used]), used
    return ("char", ch), used


#: bracketed paste（DEC 2004）标记：整段粘贴内容不再被逐字符当按键解析
PASTE_START = b"\x1b[200~"
PASTE_END = b"\x1b[201~"


def take_paste(buf, enc="utf-8"):
    """从缓冲开头取一段 bracketed paste。

    返回 (key, used)：
      * 不是 paste 开头 -> (None, 0)
      * paste 还没收完 -> (None, -1)
      * 收完 -> (("paste", text), used)
    """
    if not buf or not buf.startswith(PASTE_START):
        return None, 0
    end = buf.find(PASTE_END, len(PASTE_START))
    if end < 0:
        return None, -1
    raw = buf[len(PASTE_START):end]
    try:
        text = raw.decode(enc)
    except (UnicodeDecodeError, LookupError):
        text = raw.decode("utf-8", "replace")
    return ("paste", text), end + len(PASTE_END)


# ══════════════════════════════════════════════════════
# 行编辑后端选择（全仓唯一接线处）
# ══════════════════════════════════════════════════════
#: 显式回退开关：XLLY_LINE_READER=stdlib 时即使装了 prompt_toolkit 也不用它。
#: `XLLY_NO_OPTIONAL=1` 是全局模拟缺库，优先级更高（available() 内部处理）。
ENV_LINE_READER = "XLLY_LINE_READER"

#: 显式要求走 prompt_toolkit 的取值（其余非空值一律按回退处理）
_PT_WANTS = ("prompt_toolkit", "prompt-toolkit", "pt", "auto", "")


def line_reader(*, history_path=None, completions=True,
                input=None, output=None, backend=None):
    """选择行编辑后端 —— 全仓**唯一**的 `available("prompt_toolkit")` 分支。

    参数（两个后端签名一致，调用方无需关心拿到哪个）：
      * ``history_path``：仅 prompt_toolkit 后端用；缺省复用 `cli/history.py`
        的跨会话历史文件。
      * ``completions``：是否挂斜杠命令补全（prompt_toolkit 后端）。
      * ``input`` / ``output``：注入流（测试用管道模拟，不依赖真实 TTY）。
      * ``backend``：显式指定；缺省读环境变量 ``XLLY_LINE_READER``。

    返回对象统一接口::

        read_line(prompt) -> str | None   # None = EOF / Ctrl-D
        add_history(text) -> None
        close() -> None
        name -> "prompt_toolkit" | "stdlib"

    缺库（或 `XLLY_NO_OPTIONAL=1`）时返回 `StdlibLineReader`，行为与改造前
    完全一致，不会抛异常 —— 这是硬约束，不是可选优化。
    """
    from .prompt_input import PromptToolkitReader, StdlibLineReader

    want = str(backend if backend is not None
               else os.environ.get(ENV_LINE_READER, "")).strip().lower()

    kwargs = {
        "history_path": history_path,
        "completions": completions,
        "input": input,
        "output": output,
    }
    if want not in _PT_WANTS:
        # 显式要求回退（或写了无效值）：不再尝试 prompt_toolkit。
        return StdlibLineReader(**kwargs)
    # [2026-10-28 修·真缺陷：Windows 上 CLI 一进提示符就崩]
    # `cli/_win_compat.py` 为了让 `signal.signal(SIGWINCH, ...)` 在 Windows 上能解析，
    # 把 `signal.SIGWINCH` **垫成了 SIGINT**。prompt_toolkit 3.0.53 的
    # `attach_winch_signal_handler()` 只判断 `getattr(signal, "SIGWINCH", None)`，
    # 于是以为"平台支持 WINCH"，调 `loop.add_signal_handler()` → Windows asyncio
    # 抛 NotImplementedError；它的 finally 里又调 `remove_signal_handler()`，
    # 再抛一次并**覆盖**原异常，栈顶就成了裸 NotImplementedError：
    #   application.py:1587 remove_signal_handler → NotImplementedError
    # 结果：选 1（Base CLI）能出 banner、一读提示符就 exit code 1。
    # 垫片不能拆（tui_input.py / repl.py 还要用 signal.signal(SIGWINCH, ...)），
    # 所以在这里显式降级：Windows 默认走标准库 input()，与"缺库"行为一致。
    # 需要验证 pt 路径时用 `XLLY_LINE_READER=prompt_toolkit` 显式要求。
    _pt_explicit = want in ("prompt_toolkit", "prompt-toolkit", "pt")
    if os.name == "nt" and not _pt_explicit:
        return StdlibLineReader(**kwargs)
    if available("prompt_toolkit"):
        try:
            return PromptToolkitReader(**kwargs)
        except Exception:                                     # noqa: BLE001
            # 构造本身不 import 库，理论上不会到这里；真出问题也不能把
            # 用户挡在门外 —— 静默退回标准库实现（行为同无库）。
            pass
    return StdlibLineReader(**kwargs)

