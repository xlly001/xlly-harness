# -*- coding: utf-8 -*-
"""footer.py：底部固定区 + 输出改道层（零第三方依赖）。

参考实现（学人家的做法）
------------------------
- bubbletea pager：`AltScreen=true` + `MouseModeCellMotion` 接管滚轮，
  自己维护 viewport，再把 header + viewport + footer 拼成整帧。
- prompt_toolkit：不设 full_screen 就不进备用屏，只占"内容所需最小空间"。
- Codex / Warp：都在修"把输入框锚定到视口底部"，说明这是公认难点。

两条路线（互斥，本次两条都支持）
--------------------------------
A. 备用屏模式（推荐，alt_screen=True）
   进备用屏 -> 滚轮不会再滚动屏幕（屏幕内容由我们自己钉住）-> 我们自己
   维护一个行缓冲当 viewport，滚轮事件转成 viewport 的偏移。
   代价：原生 scrollback 不可回看（自己实现回看）。

B. 滚动区模式（alt_screen=False）
   DECSTBM 把底部排除在滚动区外，内容靠终端原生滚动。
   代价：鼠标滚轮在普通缓冲里滚的是整个屏幕，**会把底部顶掉** —— 这正是
   "上滑后底部跟着动"的根因，所以要走这条路就必须额外接管滚轮。

公共要点
--------
1. 几何绝对定位，差异刷新：内容没变一个字节都不发。
2. 尺寸查询带节流 + 校验（拒绝 0x0），否则每帧查一次会把输入读成"卡顿"。
3. 非 TTY / 重定向一律直通，绝不把控制字符漏进日志。
"""
from __future__ import annotations

import atexit
import os
import re
import shutil
import sys
import threading
import time
import unicodedata

# [2026-10-05] 行内编辑纯函数：与 wui / tui_native2 共用同一份实现，
# 避免三个入口各写一套编辑逻辑（本项目已因这类重复踩过多次）。
from . import lineedit as _LE
from ..quiet import note as _qnote
# ── R136.96 下沉模块重导出：``from .footer import Footer/StdoutProxy/…``
#    与 ``examples/scroll_probe.py`` 的 ALT_ON/MOUSE_OFF 等旧路径零改动。
from .footer_view import (  # noqa: F401
    ALT_OFF, ALT_ON, CLEAR_EOL, CONTENT_MAX, CUR_HIDE, CUR_SHOW, ESC,
    MOUSE_OFF, MOUSE_ON, RESET, Footer, StdoutProxy, _env_flag,
    _win_console_mode, _win_console_size, clip, cw, dw,
)

# 转义序列（ESC/备用屏/光标/鼠标/擦行）与 CONTENT_MAX 已下沉至
# cli/footer_view.py，本模块重导出。

# 孤立 ESC 的宽限窗口（秒）：等这么久看看后面有没有序列字节
ESC_GRACE = 0.03
# 残留缓冲上限（字节）：超过就判定为垃圾并丢弃
PEND_MAX = 32

# 丢了 ESC 的鼠标/CSI 残渣（如 "[<64;1;1M"）——必须丢掉，不能当文本输入
_CSI_RESIDUE = re.compile(rb"^\[[0-9;<>?]*[A-Za-z~]")

# ══════════════════════════════════════════════════════
# 宽度 —— 委托给 cli/widths.py（宽度计算的单一事实源）
#
# [2026-10-05 收敛] 这三个原本在本模块重复实现了一份（当时的理由是要独立
# 可用）。但 widths.py 的模块注释明确写着"此前项目里有 9 套各自实现的宽度
# 计算，同一个 bug 要改九处"——本模块又成了第 10 套。实测两者对组合字符 /
# CJK 双宽 / ANSI 的处理完全等价，所以直接委托，不再各写一份。
#
# 保留同名包装函数：本模块内部（clip/pad/render）与既有调用方都按
# cw/dw/strip_ansi 这三个名字调用，改签名会牵连调用点。
# ══════════════════════════════════════════════════════


def strip_ansi(s: str) -> str:
    from .widths import sw as _sw
    return _sw(s)






def pad(s, width: int) -> str:
    return str(s) + " " * max(0, width - dw(s))


# ══════════════════════════════════════════════════════
# 环境探测
# ══════════════════════════════════════════════════════






# ══════════════════════════════════════════════════════
# raw 输入
# ══════════════════════════════════════════════════════
class RawInput:
    """raw 模式逐键读取（含鼠标滚轮），自绘回显。

    为什么必须 raw：原生 input() 的回显由终端负责，只能追加在"光标当前
    所在行"，所以输入框要固定在底部、下面还有状态行时，input() 无解。
    """

    def __init__(self, footer: "Footer"):
        self.f = footer
        self._saved = None
        self._fd = None
        self._pend = b""           # ANSI 序列残留缓冲（字节）
        self._junk_streak = 0

    # ── 进入 / 退出 ───────────────────────────────────
    def open(self) -> bool:
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.GetStdHandle.restype = wintypes.HANDLE
                k32.GetStdHandle.argtypes = [wintypes.DWORD]
                k32.GetConsoleMode.argtypes = [wintypes.HANDLE,
                                               ctypes.POINTER(wintypes.DWORD)]
                k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                h = k32.GetStdHandle(-10)          # STD_INPUT_HANDLE
                mode = wintypes.DWORD()
                if not h or not k32.GetConsoleMode(h, ctypes.byref(mode)):
                    return False
                self._saved = (h, mode.value)
                new = (mode.value & ~0x0002 & ~0x0004 & ~0x0001 & ~0x0040)
                # 关 QuickEdit 必须先置 EXTENDED_FLAGS(0x0080)，否则改动被忽略
                if not k32.SetConsoleMode(h, new | 0x0080):
                    return False
                return True
            except Exception:
                self._saved = None
                return False
        try:
            import termios
            import tty
            self._fd = sys.stdin.fileno()
            self._saved = termios.tcgetattr(self._fd)
            tty.setraw(self._fd)
            return True
        except Exception:
            self._saved = None
            return False

    def close(self) -> None:
        if self._saved is None:
            return
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                h, saved = self._saved
                k32.SetConsoleMode(h, saved)
            except Exception as _e:
                _qnote(_e, "cli/footer.py:256")
        else:
            try:
                import termios
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)
            except Exception as _e:
                _qnote(_e, "cli/footer.py:262")
        self._saved = None

    # ── 取字节 ────────────────────────────────────────
    def _read_avail(self, timeout: float = 0.0) -> bytes:
        """取走当前可读的**原始字节**。

        为什么按字节而不是解码后的字符串：输入流会把多字节 UTF-8 汉字从
        中间切断（POSIX 的 os.read 尤其容易），一旦先 decode 再解析就会
        出乱码。所以整条链路都按字节走，只在取出一个完整字符时才解码。
        """
        if os.name == "nt":
            try:
                import msvcrt
            except Exception:
                return b""
            out = []
            while msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):      # 功能键前缀：连读第二字节
                    ext = msvcrt.getwch() if msvcrt.kbhit() else ""
                    out.append((ch + ext).encode("utf-8", "surrogateescape"))
                    continue
                if ch == ESC and msvcrt.kbhit():
                    # 把整个 ANSI 序列一次收齐（ESC [ ... 字母/~）
                    seq = ch
                    while msvcrt.kbhit() and len(seq) < 64:
                        nxt = msvcrt.getwch()
                        seq += nxt
                        if nxt.isalpha() or nxt == "~":
                            break
                    out.append(seq.encode("utf-8", "surrogateescape"))
                    continue
                out.append(ch.encode("utf-8", "surrogateescape"))
                if len(out) > 256:
                    break
            return b"".join(out)
        try:
            import select
            r = select.select([sys.stdin], [], [], timeout)[0]
            if not r:
                return b""
            return os.read(sys.stdin.fileno(), 256)
        except Exception:
            return b""

    # ── 按键 ──────────────────────────────────────────
    def poll_key(self):
        """返回 None（暂无输入）或按键元组。

        元组形式：('char',c) ('back',) ('enter',) ('up',) ('down',)
        ('scroll_up',) ('scroll_down',) ('ctrl_c',) ('ctrl_d',)
        ('esc',) ('ignore',)（鼠标点击等，需忽略而非当作空闲）

        解析器是**有状态且按字节**的：
          · ANSI 序列常被拆到多次 read 里（实测 ESC[<64;10;10M 几乎从不
            一次到齐），未完成的序列必须留在 self._pend 里等后续字节，
            否则后半截会变成垃圾字符灌进输入框 —— 滚轮失效就是这么来的。
          · 多字节 UTF-8 汉字可能被 read 从中间切断，所以先不解码。
        """
        # 每轮都尝试读取并**累加**到 _pend：ANSI 序列常被拆到多次 read 里，
        # 只读一次就解析会让滚轮/方向键随机失效。
        data = self._read_avail(0.0)
        if data:
            self._pend = self._pend + data
        # 孤立 ESC 的宽限期：真终端里 ESC 与其后续字节常隔几毫秒到达，
        # 立刻返回 ('esc',) 会把整个序列拆散（滚轮就此失效）。
        if self._pend[:1] == b"\x1b" and len(self._pend) < 2:
            more = self._read_avail(ESC_GRACE)
            if more:
                self._pend = self._pend + more
        if not self._pend:
            return None
        p = self._pend
        # 垃圾保护：半截序列（例如流里丢了 ESC）会把残渣当文本灌进输入框。
        # 连续解析不出真键就丢弃缓冲。（计数只在 read_line 见到真键时清零）
        if len(p) > PEND_MAX:
            self._pend = b""
            self._junk_streak += 1
            return ("ignore",)

        # 1) 鼠标 SGR：ESC [ < b ; x ; y M|m  （全 ASCII）
        if p.startswith(b"\x1b[<"):
            j = p.find(b"M")
            k = p.find(b"m")
            cands = [x for x in (j, k) if x >= 0]
            if not cands:
                if len(p) > 64:            # 明显不是鼠标序列，别无限等
                    self._pend = b""
                    return ("ignore",)
                return None                # 不完整 -> 等更多字节
            end = min(cands)
            body = p[3:end]
            self._pend = p[end + 1:]
            try:
                btn = int(bytes(body).split(b";")[0])
            except Exception:
                return ("ignore",)
            motion = bool(btn & 32)
            b = btn & 0x7F
            if b in (64, 65):              # 滚轮上/下
                return ("scroll_up",) if b == 64 else ("scroll_down",)
            if motion:
                return ("mouse_move",)     # 移动事件：忽略，且不算空闲
            if b in (0, 1, 2):
                return ("mouse_down",)
            if b == 3:
                return ("mouse_up",)
            return ("ignore",)

        # 2) 方向键 / PgUp / PgDn / Home / End
        #    [2026-10-05] 补 左/右/Home/End —— 之前只有上下，输入时不能
        #    回到中间改字（Tab 补全已预留了 cursor 变量）。
        for tok, kind in ((b"\x1b[A", "up"), (b"\x1b[B", "down"),
                          (b"\x1b[C", "right"), (b"\x1b[D", "left"),
                          (b"\x1b[H", "home"), (b"\x1b[F", "end"),
                          (b"\x1bOH", "home"), (b"\x1bOF", "end"),
                          (b"\x1b[1~", "home"), (b"\x1b[4~", "end"),
                          (b"\x1b[5~", "scroll_up"),
                          (b"\x1b[6~", "scroll_down")):
            if p.startswith(tok):
                self._pend = p[len(tok):]
                return (kind,)
        seqs = (b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D",
                b"\x1b[H", b"\x1b[F", b"\x1bOH", b"\x1bOF",
                b"\x1b[1~", b"\x1b[4~", b"\x1b[5~", b"\x1b[6~")
        if any(t.startswith(p) for t in seqs):
            return None                    # 前缀还不完整 -> 等

        # 2b) 丢了 ESC 的残渣：例如 "[<64;1;1M"（流里 ESC 被吃掉时会出现）
        #     不处理的话会被当 9 个普通字符灌进输入框。
        if _CSI_RESIDUE.match(p):
            self._pend = b""
            return ("ignore",)

        # 3) 孤立的 ESC
        if p[:1] == b"\x1b":
            self._pend = p[1:]
            return ("esc",)

        # 4) 普通字符：按 UTF-8 取一个完整字符（可能多字节）
        for n in (1, 2, 3, 4):
            if len(p) < n:
                return None                # 等剩余字节
            try:
                ch = p[:n].decode("utf-8")
            except UnicodeDecodeError as e:
                if e.reason.startswith("unexpected end"):
                    continue               # 这个长度还不够，试更长的
                self._pend = p[1:]
                return ("ignore",)
            self._pend = p[n:]
            return self._classify(ch)
        self._pend = p[1:]
        return ("ignore",)

    @staticmethod
    def _classify(ch: str):
        o = ord(ch)
        if o == 1:
            return ("ctrl_a",)         # 行首
        if o == 3:
            return ("ctrl_c",)
        if o == 4:
            return ("ctrl_d",)
        if o == 5:
            return ("ctrl_e",)         # 行尾
        if o == 18:
            return ("ctrl_r",)         # [2026-10-05] 反向历史搜索
        if o == 11:
            return ("ctrl_k",)         # 删到行尾
        if o == 21:
            return ("ctrl_u",)         # 删到行首
        if o == 9:
            return ("tab",)            # [2026-10-05] Tab 用于命令补全
        if ch in ("\r", "\n"):
            return ("enter",)
        if o in (8, 127):
            return ("back",)
        if ch.isprintable():
            return ("char", ch)
        return None

    # ── 读一行 ────────────────────────────────────────
    def _reverse_search(self, base_hint: str, history: list):
        """Ctrl+R 反向增量搜索（bash 风格）。

        行为：
          · 敲字符 -> 查询串增长，从最近往更早找"含该串"的条目
          · 再按 Ctrl+R -> 跳到**更早的下一个**匹配
          · Backspace -> 查询串退一格并重搜
          · Enter / Esc / 其它可打印键 -> 结束搜索
              - Enter：结束，并把 buf 设为选中条目（由调用方提交）
              - Esc：结束，**还原**进入搜索前的 buf
              - 其它可打印键：结束搜索，并把该字符追加到选中条目后
                （bash 的 accept-and-hold 简化为追加）

        返回 (mode, buf)；mode ∈ {'accept','cancel','edit'}
        搜索期间提示行显示 `(reverse-i-search)`query`，输入框实时展示候选。

        [2026-08-05 修] 状态机改为"每次成功扩展查询就压栈"：
          · 敲字符让查询仍匹配 -> 压栈 (query, sel, idx)
          · 敲字符让查询不再匹配 -> 结束搜索，把该字符追加到**当前选中项**
            （accept-and-edit，bash 语义）
          · Backspace -> 弹出上一次按压的状态（而不是把字符追加到命中项，
            那是 bug：会把命中的内容重复一遍）
        """
        saved = self.f._input or ""
        query = ""
        sel = None
        idx = -1
        undo = []          # 每次成功扩展查询前的状态栈
        pending = ""       # failed-search 态下已按下的额外字符

        # 重要：history 是**新在前**（history[0] 最新，与 ↑ 的方向一致）。
        # 所以"反向搜索"= 从 0 往**大**下标走（越走越旧）。
        def _find(q, start):
            if not q:
                return None, -1
            for i in range(start, len(history)):
                if q in history[i]:
                    return history[i], i
            return None, -1

        def _refresh():
            if pending:
                label = "(failed reverse-i-search)`%s`: " % (query + pending)
            elif query:
                label = "(reverse-i-search)`%s`: " % query
            else:
                label = "(reverse-i-search): "
            if sel is not None:
                label += sel[:80]
            self.f.set_hint(label)

        _refresh()
        while True:
            key = self.poll_key()
            if key is None:
                time.sleep(0.02)
                continue
            kind = key[0]

            if kind == "ctrl_r":
                if pending:
                    # 失败态下按 Ctrl+R：丢弃失败字符，继续找更早的匹配
                    pending = ""
                    _refresh()
                    continue
                if not query:
                    _refresh()
                    continue
                nxt, ni = _find(query, idx + 1)     # 更早的下一个匹配
                if nxt is not None:
                    sel, idx = nxt, ni
                _refresh()
                continue
            if kind == "back":
                if pending:
                    # 优先退掉失败态里多按的字符（这样打错字母能救回来）
                    pending = pending[:-1]
                    _refresh()
                    continue
                # 弹出上一次按压的状态：查询串退一格 + 选择回退
                if undo:
                    query, sel, idx = undo.pop()
                    self.f.set_input(sel if sel is not None else "", None)
                elif query:
                    query, sel, idx = "", None, -1
                    self.f.set_input("", None)
                _refresh()
                continue
            if kind in ("esc", "ctrl_c"):
                self.f.set_input(saved, len(saved))
                self.f.set_hint(base_hint)
                return ("cancel", saved)
            if kind == "enter":
                self.f.set_hint(base_hint)
                base = sel if sel is not None else saved
                return ("accept", base + pending)
            if kind == "char":
                ch = key[1]
                if pending:
                    # 已处于"失败态"：再来字符就直接把这串交出去
                    self.f.set_hint(base_hint)
                    base = sel if sel is not None else saved
                    return ("edit", base + pending + ch)
                newq = query + ch
                cand, ci = _find(newq, 0)
                if cand is not None:
                    undo.append((query, sel, idx))   # 记录扩展前状态
                    query, sel, idx = newq, cand, ci
                    self.f.set_input(sel, None)
                    _refresh()
                    continue
                # 查询失败 -> 进入 failed-search（**不立刻退出**）。
                # 这样用户打错一个字母还能用退格救回来；Enter 接受，
                # 其它可打印字符则把这串追加到命中项后交给调用方。
                pending += ch
                _refresh()
                continue
            # 其它键（方向键等）：保持搜索态，忽略
            if kind in ("up", "down", "left", "right", "home", "end"):
                continue

    def read_line(self, buf: str = "", history=None, on_scroll=None,
                  cwd: str = "", on_hint=None, on_suggest=None):
        """阻塞读一行，边读边把输入框重画在固定行上。

        返回输入串；Ctrl+C / Ctrl+D 返回 None。

        参数：
          on_scroll(delta) —— 把滚轮转给内容区
          cwd              —— 文件路径补全的基准目录（Tab 补全用）
          on_hint(lines)   —— 候选列表回调；lines 为空表示清空提示。
                              由调用方决定画在哪（一般是输入框下方）。
          on_suggest(text) —— 输入变化时的单行命令建议；空串表示恢复默认提示。
        """
        history = list(history or [])
        hidx = len(history)
        # [2026-10-05] 行内编辑：cur 是光标在 buf 中的字符下标。
        # 补全、插入、删除都以它为准（见下面各分支）。
        cur = len(buf)
        self.f.set_input(buf, cur)

        def _suggest():
            if not on_suggest:
                return
            try:
                from . import completion as _CP
                word = buf.strip().split(" ", 1)[0] if buf.startswith("/") else ""
                on_suggest(_CP.suggest_line(word) if word else "")
            except Exception:
                on_suggest("")

        _suggest()
        idle = 0.0
        while True:
            key = self.poll_key()
            if key is None:
                # 空闲时才做尺寸检查（节流），避免每帧查控制台
                idle += 0.02
                if idle >= 0.25:
                    idle = 0.0
                    self.f.reflow()
                time.sleep(0.02)
                continue
            idle = 0.0
            kind = key[0]
            # 见到真键 -> 清空垃圾计数
            if kind in ("char", "back", "enter", "up", "down", "left",
                        "right", "home", "end", "ctrl_a", "ctrl_e",
                        "ctrl_u", "ctrl_k", "ctrl_r", "scroll_up",
                        "scroll_down", "tab", "delete"):
                self._junk_streak = 0

            # 鼠标点击/移动等：忽略，但绝不能进入空闲分支（否则滚轮抖动）
            if kind in ("ignore", "mouse_move", "mouse_down", "mouse_up"):
                if kind == "ignore" and self._junk_streak >= 8:
                    self._junk_streak = 0     # 连续收垃圾：丢弃残留
                    self._pend = b""
                continue
            if kind in ("ctrl_c", "ctrl_d"):
                return None
            if kind == "enter":
                return buf
            # ── 行内编辑（[2026-10-05]）─────────────────────────
            # 逻辑走 cli/lineedit.py —— 与 wui / tui_native2 **共用同一份**。
            # 早先这里是一份手写实现，三个入口各写一遍必然漂移
            # （本项目因这类重复踩过多次：宽度 9 处、ANSI 9 处、事件分派 4 套）。
            if kind == "back":
                buf, cur, _ = _LE.edit(buf, cur, "backspace")
            elif kind in ("delete", "left", "right", "home", "end",
                          "ctrl_a", "ctrl_e", "ctrl_u", "ctrl_k"):
                buf, cur, _ = _LE.edit(buf, cur, kind)
            # ── Ctrl+R 反向历史搜索 ────────────────────────
            elif kind == "ctrl_r":
                _ret, buf, cur = self._rl_search(history, buf)
                if _ret is not None:
                    return _ret
                self.f.set_input(buf, cur)
                continue
            elif kind == "char":
                buf = buf[:cur] + key[1] + buf[cur:]
                cur += len(key[1])
            # ── Tab 补全（[2026-10-05 新增]）──────────────────
            # 第一次 Tab：补到公共前缀；已到公共前缀且有多个候选 -> 列出候选；
            # 唯一候选 -> 直接补全。逻辑委托 cli/completion.py（纯函数、可测）。
            elif kind == "tab":
                buf, cur = self._rl_complete(buf, cur, cwd, on_hint)
                self.f.set_input(buf, cur)
                _suggest()
                continue
            elif kind in ("scroll_up", "scroll_down"):
                if on_scroll:
                    on_scroll(3 if kind == "scroll_up" else -3)
                continue                    # 滚动不改变输入内容
            elif kind == "esc":
                if on_hint:
                    on_hint([])             # Esc 关掉候选提示
                _suggest()
                continue
            elif kind == "up" and history:
                hidx, buf, cur = self._rl_nav(history, hidx, "up")
            elif kind == "down":
                hidx, buf, cur = self._rl_nav(history, hidx, "down")
            self.f.set_input(buf, cur)
            _suggest()

    def _rl_search(self, history, buf):
        """Ctrl+R 反向历史搜索；返回 (直接返回串|None, buf, cur)。"""
        try:
            _base = getattr(self.f, "_hint", "") or ""
            mode, out = self._reverse_search(_base, history)
        except Exception:
            mode, out = "cancel", buf
        if mode == "accept":
            return out, buf, len(buf)
        if mode == "edit":
            # accept-and-edit：用户已在搜索中"打定"这个字符，立即返回，
            # 不要再要求按一次 Enter。
            self.f.set_input(out, len(out))
            return out, out, len(out)
        return None, out, len(out)

    def _rl_complete(self, buf, cur, cwd, on_hint):
        """Tab 补全：唯一候选直接补、多候选补公共前缀/列候选。"""
        try:
            from . import completion as _CP
            cands, st, en = _CP.complete(buf, cur, cwd=cwd or "")
        except Exception:
            cands = []
        if len(cands) == 1:
            buf, cur = _CP.apply(buf, cands, st, en, 0)
            if on_hint:
                on_hint([])
        elif len(cands) > 1:
            new_buf, new_pos, changed = _CP.expand_common(buf, cands, st, en)
            if changed:
                buf, cur = new_buf, new_pos
                if on_hint:
                    on_hint([])
            elif on_hint:
                # 已到公共前缀：把候选列出来（由调用方渲染在输入框下方）
                on_hint(_CP.format_candidates(cands))
        elif on_hint:
            on_hint([])
        return buf, cur

    @staticmethod
    def _rl_nav(history, hidx, kind):
        """上下键翻历史；返回 (hidx, buf, cur)。"""
        if kind == "up":
            hidx = max(0, hidx - 1)
            buf = history[hidx]
            return hidx, buf, len(buf)
        if hidx < len(history) - 1:
            hidx += 1
            buf = history[hidx]
        else:
            hidx = len(history)
            buf = ""
        return hidx, buf, len(buf)


def _re_mouse(data: str):
    """在串里找 SGR 鼠标序列，返回 (start, end, button) 或 None。"""
    i = data.find(ESC + "[<")
    if i < 0:
        return None
    j = i + 3
    while j < len(data) and data[j] not in ("M", "m"):
        j += 1
    if j >= len(data):
        return None
    body = data[i + 3:j]
    try:
        btn = int(body.split(";")[0])
    except Exception:
        return None
    return i, j + 1, btn


# ══════════════════════════════════════════════════════
# 底部固定区
# ══════════════════════════════════════════════════════
# Footer（单行状态栏 + 底部提示 + 重绘调度）已下沉至 cli/footer_view.py，
# 本模块重导出；RawInput（输入侧）保留在下方的独立实现里。


# StdoutProxy（跨平台 stdout 整行锁代理）已下沉至 cli/footer_view.py。
