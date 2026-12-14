"""Terminal 的有状态读循环（从 tui_loop.Terminal 抽出，行为不变）。

Terminal 仍持有 _buf/_drop_seq/_torn/_pending/_esc_t/_vt_q 等状态；
本模块只把「读字节 → 解析键」的循环与拆包/吞残段逻辑集中到适配层，
后续 windows_vt/posix adapter 可直接复用。
"""
from __future__ import annotations

import os
import queue
import time

from .input import WIN_EXT, _escape_incomplete, take_paste, vt_key, win_key
from .posix_console import wait_readable as _posix_wait_readable
from .windows_console import read_bytes as _win_read_bytes


def _drain_vt_burst(term, gap=0.035, max_rounds=64):
    """粘贴突发探测：收下「短间隔内连续到达」的字节。

    [2026-11-07 用户反馈·多行粘贴第一行就发] 粘贴时终端是一次性灌入整段
    文本，被 ReadFile 按 512 字节切块后连续投递进 _vt_q；而用户手敲字符
    之间的间隔远大于 gap。所以「极短间隔内还有数据」= 这是粘贴流。

    返回拼接后的字节（可能为空）。调用方负责把没收下/不该收的数据放回缓冲。
    """
    chunks = []
    for _ in range(max_rounds):
        try:
            data = term._vt_q.get(timeout=gap)
        except queue.Empty:
            break
        except Exception:                                # noqa: BLE001
            break
        if not data:
            break
        chunks.append(data)
    return b"".join(chunks)


# ══════════════════════════════════════════════════════
# [2026-11-07 用户反馈·粘贴被拆成逐字符投递]
# Windows 非 VT 回退路径原先是 `msvcrt.getwch()` 一个字符一个字符地取，
# 多行粘贴被读成「多次独立输入」：第一行的 \r 立刻被当成 Enter 提交。
# msvcrt 没有"这一批事件同时到达"的概念，所以这里改用控制台输入队列
# 的 `ReadConsoleInputW`：一次调用取一整批 KEY_EVENT，同批到达的换行
# 就是粘贴（而不是用户按回车）。
#
# 平台判断不新增 `os.name` 分支：只在真正能拿到控制台句柄时启用，
# 拿不到（重定向/无控制台/非 Windows）就原样退回 msvcrt。
# 所有 ctypes 结构只在本函数内部构造，模块顶层零平台依赖。
# ══════════════════════════════════════════════════════
_CONSOLE_API = None          # None=未探测；False=不可用；dict=可用

#: 无 UnicodeChar 的键（方向键等）→ 项目语义键名
_VK_NAMES = {
    0x26: "up", 0x28: "down", 0x25: "left", 0x27: "right",
    0x24: "home", 0x23: "end", 0x21: "pgup", 0x22: "pgdn",
    0x2E: "del", 0x2D: "ins", 0x71: "f2",
    0x1B: "esc", 0x0D: "enter", 0x08: "backspace", 0x09: "tab",
}

#: SHIFT_PRESSED：Shift+Tab 要还原成 shift+tab（与 VT 路径一致）
_SHIFT_PRESSED = 0x0010
#: Ctrl 键位（左/右）：控制台路径下 Ctrl+J 的 UnicodeChar 是 "\n"，
#: 必须靠修饰键把它和真正的回车区分开。
_CTRL_PRESSED = 0x0008 | 0x0004


def _console_api():
    """探测并缓存 Windows 控制台读事件 API；不可用返回 None。"""
    global _CONSOLE_API
    if _CONSOLE_API is not None:
        return _CONSOLE_API or None
    try:
        import ctypes
        from ctypes import wintypes

        class _KEY_EVENT_RECORD(ctypes.Structure):
            _fields_ = [
                ("bKeyDown", wintypes.BOOL),
                ("wRepeatCount", wintypes.WORD),
                ("wVirtualKeyCode", wintypes.WORD),
                ("wVirtualScanCode", wintypes.WORD),
                ("UnicodeChar", wintypes.WCHAR),
                ("dwControlKeyState", wintypes.DWORD),
            ]

        class _COORD(ctypes.Structure):
            _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]

        class _MOUSE_EVENT_RECORD(ctypes.Structure):
            #: [2026-11-08] 无 VT 输入时点击只能经 MOUSE_EVENT 到达；此前联合体
            #: 里没有这一支，read_console_events 把 EventType=2 整类丢弃。
            _fields_ = [
                ("dwMousePosition", _COORD),
                ("dwButtonState", wintypes.DWORD),
                ("dwControlKeyState", wintypes.DWORD),
                ("dwEventFlags", wintypes.DWORD),
            ]

        class _EVENT_UNION(ctypes.Union):
            #: INPUT_RECORD 的联合体在 64 位下按 4 字节对齐，KEY_EVENT 16 字节；
            #: 补齐到 16 保证数组步长与 Windows 侧一致。MOUSE_EVENT 同为 16。
            _fields_ = [("KeyEvent", _KEY_EVENT_RECORD),
                        ("MouseEvent", _MOUSE_EVENT_RECORD),
                        ("_pad", ctypes.c_byte * 16)]

        class _INPUT_RECORD(ctypes.Structure):
            _fields_ = [("EventType", wintypes.WORD),
                        ("Event", _EVENT_UNION)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetStdHandle.restype = wintypes.HANDLE
        k32.GetStdHandle.argtypes = [wintypes.DWORD]
        k32.GetConsoleMode.argtypes = [wintypes.HANDLE,
                                       ctypes.POINTER(wintypes.DWORD)]
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.ReadConsoleInputW.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_INPUT_RECORD),
            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        k32.GetNumberOfConsoleInputEvents.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]

        handle = k32.GetStdHandle(wintypes.DWORD(-10))
        mode = wintypes.DWORD(0)
        if not handle or not k32.GetConsoleMode(handle, ctypes.byref(mode)):
            _CONSOLE_API = False
            return None
        _CONSOLE_API = {
            "ctypes": ctypes, "wintypes": wintypes, "k32": k32,
            "handle": handle, "record": _INPUT_RECORD,
        }
        return _CONSOLE_API
    except Exception:                                    # noqa: BLE001
        _CONSOLE_API = False
        return None


def read_console_events(timeout_ms, max_events=256):
    """等最多 timeout_ms 毫秒，读一批控制台事件。

    返回列表，元素有两种：
      · 键盘 ``(down, repeat, vk, ch, state)``；
      · 鼠标 ``("mouse", x, y, button_state, event_flags)``。
    超时返回 ``[]``；控制台 API 不可用返回 ``None``（调用方据此退回 msvcrt）。
    窗口尺寸等其它事件仍然丢弃。键盘消费者（`win_console_keys`）必须跳过
    带 ``"mouse"`` 标记的条目；只有非 VT 回退路径才需要消费鼠标点击。
    """
    api = _console_api()
    if api is None:
        return None
    try:
        ctypes = api["ctypes"]
        wintypes = api["wintypes"]
        k32 = api["k32"]
        handle = api["handle"]
        if k32.WaitForSingleObject(handle, int(max(0, timeout_ms))) != 0:
            return []
        recs = (api["record"] * int(max_events))()
        got = wintypes.DWORD(0)
        if not k32.ReadConsoleInputW(handle, recs, int(max_events),
                                     ctypes.byref(got)):
            return []
        out = []
        for i in range(int(got.value)):
            rec = recs[i]
            et = int(rec.EventType)
            if et == 1:                      # KEY_EVENT
                ev = rec.Event.KeyEvent
                out.append((bool(ev.bKeyDown), int(ev.wRepeatCount),
                            int(ev.wVirtualKeyCode), str(ev.UnicodeChar or ""),
                            int(ev.dwControlKeyState)))
            elif et == 2:                    # MOUSE_EVENT（仅点击模式需要）
                ev = rec.Event.MouseEvent
                out.append(("mouse", int(ev.dwMousePosition.X),
                            int(ev.dwMousePosition.Y),
                            int(ev.dwButtonState), int(ev.dwEventFlags)))
        return out
    except Exception:                                    # noqa: BLE001
        return None


def _looks_like_paste(keys, text, n_newline, n_chars):
    """同批到达的键是不是一段粘贴（而不是用户手敲）。

    [2026-11-07 用户反馈·多行粘贴被当成多次输入]
    判据只看"同批"这个事实，不需要时间窗口：
      · 同一批里出现 ≥2 个换行 —— 不可能是手敲；
      · 1 个换行且换行后还有正文 —— 两行文本粘成一块（首行不能被提前发送）；
      · 1 个换行且总字符 ≥16 —— 较长文本粘贴，末尾带回车。
    单敲一个回车（后面什么都没有）仍按 Enter 处理，发送不受影响。
    """
    if not keys or n_newline <= 0:
        return False
    if n_newline >= 2:
        return True
    tail = "".join(text).rsplit("\n", 1)[-1]
    if tail.strip():
        return True
    return n_chars >= 16


def win_console_keys(records):
    """一批 KEY_EVENT 记录 → 键序列；整段粘贴返回 ``("paste", text)``。

    纯函数（不碰控制台），便于跨平台单测。
    """
    keys, text = [], []
    n_newline = 0
    n_chars = 0
    pending_cr = False
    for rec in records or []:
        # 非 VT 路径下鼠标与键盘事件混在同一批；键处理只认 5 元组键事件。
        if isinstance(rec, tuple) and rec and rec[0] == "mouse":
            continue
        try:
            down, repeat, vk, ch, state = rec
        except (TypeError, ValueError):
            continue
        if not down:
            continue
        # 控制台对一次回车同时投递 \r 和 \n 两个 KEY_EVENT（\r\n 换行），
        # 只算一个换行，否则粘贴文本会出现空行。
        if ch == "\n" and pending_cr:
            pending_cr = False
            continue
        pending_cr = (ch == "\r")
        try:
            rep = max(1, min(64, int(repeat or 1)))
        except (TypeError, ValueError):
            rep = 1
        if ch:
            state_i = int(state or 0)
            shift = bool(state_i & _SHIFT_PRESSED)
            ctrl = bool(state_i & _CTRL_PRESSED)
            for _ in range(rep):
                # [2026-11-09 R136.81] 多行编辑：Shift+Enter / Ctrl+J 是换行，
                # 不是提交。控制台把两者都投递成 "\r"/"\n" 文本，只能靠修饰键
                # 区分；不区分的话用户按 Shift+Enter 会直接把半句话发出去。
                if ch in ("\r", "\n") and (shift or (ctrl and ch == "\n")):
                    keys.append("newline")
                    text.append("\n")
                    n_newline += 1
                    continue
                if ch in ("\r", "\n"):
                    keys.append("enter")
                    text.append("\n")
                    n_newline += 1
                    continue
                key = win_key(ch)
                keys.append(key)
                if isinstance(key, tuple) and key[0] == "char":
                    text.append(ch)
                    n_chars += 1
            continue
        name = _VK_NAMES.get(int(vk or 0))
        if name == "tab" and int(state or 0) & _SHIFT_PRESSED:
            name = "shift+tab"
        if name == "enter" and int(state or 0) & _SHIFT_PRESSED:
            # Shift+Enter（无 UnicodeChar 的记录，少见但存在）
            name = "newline"
        if name is None:
            continue
        keys.append(name)
        if name in ("enter", "newline"):
            text.append("\n")
            n_newline += 1
    if _looks_like_paste(keys, text, n_newline, n_chars):
        return ("paste", "".join(text))
    return keys


#: MOUSE_EVENT_RECORD.dwEventFlags
_WIN_MOUSE_MOVED = 0x0001
_WIN_MOUSE_WHEEL = 0x0004
_WIN_MOUSE_HWHEEL = 0x0008
#: MOUSE_EVENT_RECORD.dwButtonState 的左键位
_WIN_MOUSE_BTN1 = 0x0001


def win_console_mouse(records, prev_state=0):
    """一批控制台事件里的 MOUSE_EVENT → 点击/释放键序列（纯函数）。

    [2026-11-08 修复·Windows 无 VT 输入时鼠标全关] 只处理「仅点击上报」
    （1000+1006）会产生的按下/释放：移动只更新按键位不产出事件，滚轮不算
    点击直接忽略（拖动/悬停依赖 1002/1003，无 VT 输入时本就不开）。
    左键 0→1 产出 ``("mouse_click", x, y)``，1→0 产出
    ``("mouse_release", x, y)``；控制台坐标 0 基，这里 +1 对齐 SGR 的 1 基。

    返回 ``(events, new_prev_state)``；调用方须把 ``new_prev_state`` 存回终端，
    否则下一次读事件无法区分「按下」与「按住后松开」。
    """
    events = []
    state_prev = int(prev_state or 0)
    for rec in records or []:
        if not (isinstance(rec, tuple) and rec and rec[0] == "mouse"):
            continue
        try:
            _tag, x, y, btn, flags = rec
        except (TypeError, ValueError):
            continue
        flags = int(flags or 0)
        btn = int(btn or 0)
        if flags & (_WIN_MOUSE_WHEEL | _WIN_MOUSE_HWHEEL):
            continue
        moved = bool(flags & _WIN_MOUSE_MOVED)
        had = bool(state_prev & _WIN_MOUSE_BTN1)
        now = bool(btn & _WIN_MOUSE_BTN1)
        if not moved:
            if now and not had:
                events.append(("mouse_click", int(x) + 1, int(y) + 1))
            elif had and not now:
                events.append(("mouse_release", int(x) + 1, int(y) + 1))
        state_prev = btn
    return events, state_prev


def _drain_console_batch(timeout_ms, max_rounds=4):
    """把同一段粘贴的多个事件批次并成一批（大粘贴可能超过一次读取上限）。"""
    out = []
    left = int(timeout_ms)
    for _ in range(max_rounds):
        recs = read_console_events(left)
        if recs is None:
            return None if not out else out
        if not recs:
            break
        out.extend(recs)
        left = 0                      # 后续批次只取"已经就绪"的，不再等
    return out


def vt_read_loop(term):
    while not getattr(term, "_vt_stop", False):
        data = _win_read_bytes(1000)
        if data:
            try:
                term._vt_q.put(data)
            except Exception:                            # noqa: BLE001
                return
        else:
            time.sleep(0.01)


def _vt_batch_paste(term):
    """VT 路径：整段成批到达的多行文本 → ``("paste", text)``，否则返回 None。

    [2026-11-07 用户反馈·Windows 多行粘贴第一行就发] Windows VT 读键路径原先
    只有 take_paste / vt_key 两条路，缺了 POSIX 那边（read_key_posix）已有的
    「同一批到达的多个换行当整段粘贴」兜底。paste=0（终端没启用 bracketed
    paste，如被认成 conhost）时，\\r 会被 vt_key 解析成 Enter，于是粘贴的
    第一行立刻被提交。判据与 POSIX 侧一致：成批到达、至少两个换行、无 ESC。
    命中时缓冲整段已取走，返回前清空并复位 ESC 计时。
    """
    if b"\x1b" in term._buf:
        return None
    _nl = term._buf.count(b"\n") + term._buf.count(b"\r")
    if _nl < 2 or len(term._buf) < 16:
        return None
    _ptext = term._buf.decode(term._in_enc or "utf-8", "replace")
    term._buf = b""
    term._esc_t = 0.0
    return ("paste", _ptext)


def _console_read_key(term, timeout):
    """Windows 非 VT 回退：按事件成批读，粘贴能作为一个整体识别。

    [2026-11-07 用户反馈·粘贴逐字符投递] 旧实现 `msvcrt.getwch()` 每次只
    交一个字符，多行粘贴的 \\r 会被当成 Enter 立即提交首行。现在优先走
    ReadConsoleInputW：一批事件一起判定，同批含换行即整段当 paste。
    控制台句柄失效（`_drain_console_batch` 返回 None）时退回 msvcrt。

    [2026-11-08] 同一批事件里可能混有 MOUSE_EVENT：经 `win_console_mouse`
    译成 ``mouse_click`` / ``mouse_release`` 与键盘事件一起排队。没有这一步，
    无 VT 输入时即使打开了「仅点击上报」，点击也会被键处理器整个丢掉。
    """
    q = getattr(term, "_win_q", None)
    if q:
        return q.pop(0)
    api_ok = _console_api() is not None
    t0 = time.time()
    while api_ok and time.time() - t0 < timeout:
        left = max(0.0, timeout - (time.time() - t0))
        recs = _drain_console_batch(min(50, max(1, int(left * 1000))))
        if recs is None:
            api_ok = False              # 控制台句柄失效 → 交给 msvcrt 兜底
            break
        if not recs:
            continue
        mice, term._win_mouse_btn = win_console_mouse(
            recs, getattr(term, "_win_mouse_btn", 0))
        events = win_console_keys(recs)
        if isinstance(events, tuple) and events and events[0] == "paste":
            if mice:                    # 粘贴优先，但点击不能丢
                term._win_q = list(mice)
            return events
        merged = list(events or []) + list(mice)
        if merged:
            term._win_q = merged
            return term._win_q.pop(0)
    if api_ok:
        return None                     # 已按事件读满超时：不要再叠加一次等待
    import msvcrt
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not msvcrt.kbhit():
            time.sleep(0.01)
            continue
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            ext = msvcrt.getwch()
            return ("key", WIN_EXT.get(ext, "?"))
        return win_key(ch)
    return None


def read_key_win(term, timeout):
    if getattr(term, "_vt_in", False):
        t0 = time.time()
        # 上一次「ESC 当键返回」时暂存的后续字节（见下面 data 分支）
        if getattr(term, "_pending", b""):
            term._buf += term._pending
            term._pending = b""
        while time.time() - t0 < timeout:
            if term._buf:
                # 成批到达的多行文本整段当 paste（判据见 _vt_batch_paste）。
                _paste = _vt_batch_paste(term)
                if _paste is not None:
                    return _paste
                pkey, pused = take_paste(term._buf, term._in_enc)
                if pkey is not None:
                    term._buf = term._buf[pused:]
                    term._esc_t = 0.0
                    return pkey
                if pused != -1:
                    # [2026-11-10 · L08 收口] 焦点上报不再在这里特判：
                    # `ESC [ I` / `ESC [ O` 已是 `posix_key` 的一般解码
                    # （见 input.py 的 CSI 分支），`vt_key` 会按一条完整
                    # 序列切出来，剩余字节留在缓冲里。这里再 `startswith`
                    # 一遍等于同一语义两份实现，且会多切一次。
                    key, used = vt_key(term._buf, term._in_enc)
                    if key is not None:
                        # [2026-11-07 用户反馈·多行粘贴第一行就发] 上面的
                        # 「同批 ≥2 换行」兜底只对**一次到齐**的粘贴有效；
                        # 实际粘贴常被 ReadFile 按 512 字节切块，第一块往往
                        # 只含一个 \r，于是 vt_key 判成 Enter，第一行立刻发。
                        # 这里在「解析出 Enter」的瞬间做一次突发探测：把紧跟
                        # 其后的字节（同批剩余 + 极短间隔内新到的）一起收下，
                        # 只要后面还跟着文本（含换行，或非 ESC 的可打印字节），
                        # 就说明是粘贴流 —— 整段当 paste 交给输入框，
                        # 等用户真正按 Enter 再发送。
                        if key == "enter":
                            _tail = term._buf[used:]
                            _burst = _drain_vt_burst(term, 0.035)
                            _comb = _tail + _burst
                            # [2026-11-07 用户反馈·多行粘贴第一行就发·补口]
                            # 只看「后面还有换行」漏掉了**两行文本**被切成
                            # 「首行+\r」和「末行(无换行)」两块的情况：末块里
                            # 没有换行，于是仍判成 Enter，第一行照样被提交。
                            # 人按回车后 35ms 内不会紧跟可打印字符，而粘贴一定
                            # 会紧跟剩余文本 —— 所以「后面还有非 ESC 字节」本身
                            # 就是粘贴信号。ESC 必须排除：鼠标 hover 一直在发
                            # `\x1b[<35;x;yM`，把它算进粘贴会把坐标写进输入框。
                            _is_paste = (b"\n" in _comb or b"\r" in _comb
                                         or (_comb and b"\x1b" not in _comb))
                            if _is_paste:
                                _ptext = (term._buf[:used] + _comb).decode(
                                    term._in_enc or "utf-8", "replace")
                                term._buf = b""
                                term._esc_t = 0.0
                                return ("paste", _ptext)
                            # 不是粘贴：burst 原样放回，别吃掉用户刚敲的字
                            term._buf = _comb
                            return key
                        term._buf = term._buf[used:]
                        return key
                    # 半截 ESC/CSI 不能无限等：超时整段丢掉，续体交给吞残段逻辑。
                    if not term._esc_t:
                        term._esc_t = time.time()
                    else:
                        lone = term._buf == b"\x1b"
                        if time.time() - term._esc_t > (0.06 if lone else 0.30):
                            key = term._escape_timed_out()
                            if key is not None:
                                return key
                            return None
            try:
                data = term._vt_q.get(
                    timeout=min(0.02, max(0.001, timeout - (time.time() - t0))))
            except queue.Empty:
                continue
            except Exception:                            # noqa: BLE001
                return None
            if data:
                # [2026-10-21 用户反馈「按 Esc 有时候菜单没退」]
                # 鼠标 hover（1003）会持续发 `\x1b[<35;x;yM`。用户按 Esc
                # 时，ESC 与紧随其后的鼠标序列可能落在两次 read 里；旧逻辑
                # 会把它们拼成一条鼠标序列，ESC 被吞 → 菜单不退。
                # 判定：ESC 已单独在缓冲里停留 >30ms，就把新到的字节当成
                # **下一个事件**（先返回 Esc，把 data 暂存到 _pending），
                # 因为真正被拆开的 CSI 续体间隔通常只有几毫秒。
                if (term._buf == b"\x1b" and data[:1] == b"\x1b"):
                    gap = time.time() - float(term._esc_t or 0)
                    if gap > 0.03:
                        term._pending = data
                        term._buf = b""
                        term._esc_t = 0.0
                        term._drop_seq = False
                        term._torn = False
                        return "esc"
                if term._drop_seq:
                    data = term._strip_torn_seq(data)
                    if not data:
                        term._esc_t = 0.0
                        continue
                term._buf += data
                term._esc_t = 0.0
        return None
    # ── Windows 非 VT 回退：按事件成批读，粘贴能作为一个整体识别 ──
    return _console_read_key(term, timeout)


def escape_timed_out(term):
    """半截 ESC 序列等到超时了：整段丢掉，别把半截当 Esc 返回。

    [2026-10-21 用户反馈] 以前这里无条件 `return "esc"`，后果有两个：
      1. 鼠标移动产生的 SGR 序列被拆包时误报一次 Esc —— 正在跑的回合被
         "凭空"中断；
      2. 后半截（`[<35;97;29M`）随后以普通字节到达，被打进输入框，输入框
         多行变高把版面顶上去，按钮跟着跑位，用户看到的就是"卡死"。
    现在：单独一个 ESC 才算 Esc 键；更长的残段返回 None（不产键）。
    两种情况都进入"吞续体"状态，后续半截字节会被 _strip_torn_seq 吃掉。
    """
    lone = term._buf == b"\x1b"
    term._torn = bool((not lone) and term._buf.startswith(b"\x1b["))
    term._buf = b""
    term._esc_t = 0.0
    term._drop_seq = True
    return "esc" if lone else None


def strip_torn_seq(term, data):
    """吞掉「被拆包丢掉 ESC 之后剩下的那半截」序列。

    [2026-10-21 用户反馈] 点右下角按钮时输入框里冒出 `[<35;97;29M` 这种
    鬼画符：鼠标移动事件（SGR 1003: `\\x1b[<35;97;29M`）被 read() 拆成
    `\\x1b` + `[<35;97;29M`；前半截超时后被当成 Esc 丢掉，后半截就以普通
    字节到达，于是真的被打进输入框。输入框多行变高 → 整个版面往上挤 →
    按钮跑位、点不动，看起来就是"卡死"。

    只在残段**看起来像 CSI/SS3 续体**时吞：必须 `[` 或 `O` 开头，一直吞到
    final byte（0x40-0x7E）。形状不符立刻收手，免得误伤正常打字。
    返回应当继续参与正常解析的字节。
    """
    if not data or not term._drop_seq:
        return data

    def _skip_until_final(buf, start=0):
        j = start
        while j < len(buf) and not (0x40 <= buf[j] <= 0x7E):
            j += 1
        return j

    def _swallow_bodies(rest, start=0):
        # 一次 read 里可能挤着多条鼠标 body（`5;64;70M5;65;66M...`）：
        # 只吞第一条的话，第二条会以普通字节进输入框（实测 Termux 触摸滚动）。
        # 循环吞到不再像 CSI/SS3 续体为止。
        while rest:
            head = rest[0:1]
            if head in (b"[", b"O"):
                j = _skip_until_final(rest, 1)
                if j >= len(rest):
                    term._torn = True
                    return b""
                rest = rest[j + 1:]
                continue
            if head.isdigit() or head in (b";", b"<"):
                j = _skip_until_final(rest)
                if j < len(rest) and rest[j] in b"Mm":
                    rest = rest[j + 1:]
                    continue
            break
        return rest

    if term._torn:
        # 前一段是 `\x1b[<35;113;` 这种**前缀已丢**的残段：后续可能
        # 只剩 body（`29M` / `113;29M`）。吞到 final byte 为止。
        j = _skip_until_final(data)
        if j >= len(data):
            return b""
        rest = _swallow_bodies(data[j + 1:])
        if not rest:
            term._drop_seq = False
            term._torn = False
        return rest
    if data[0:1] in (b"[", b"O"):
        j = _skip_until_final(data, 1)   # `[`/`O` 自身落在 final 区间，跳过
        if j >= len(data):
            term._torn = True            # 前缀到了、body 还没到齐
            return b""
        rest = _swallow_bodies(data[j + 1:])
        if not rest:
            term._drop_seq = False
            term._torn = False
        return rest
    # body 直接到达（如 `29M`）：形状像 SGR mouse body 才吞
    if data[0:1].isdigit() or data[0:1] in (b";", b"<"):
        j = _skip_until_final(data)
        if j < len(data) and data[j] in b"Mm":
            rest = _swallow_bodies(data[j + 1:])
            if not rest:
                term._drop_seq = False
                term._torn = False
            return rest
    term._drop_seq = False
    term._torn = False
    return data


def read_key_posix(term, timeout):
    try:
        fd = int(term.out.fileno())
    except Exception:  # noqa: BLE001
        return None
    # [2026-11-10 · L08] 缓冲里已经凑得出**一个完整事件**时就先出队、不再等
    # 新数据：同批 read 里的第二条（常常正好是 mouse_release）此前会被搁置到
    # 用户下一次真的动鼠标才吐出。缓冲里还是半截序列（含半截多字节字符、
    # 半截 bracketed paste）时仍要读，否则跨 read 边界切开的序列永远补不齐。
    #
    # 半截 paste 必须单列一条：`vt_key` 会把 `\x1b[200~pad` 的头部当一条
    # unknown 序列「切得出来」，只看它就会误判「缓冲里已有事件」而不去读，
    # 于是永远等不到 `\x1b[201~`（tui_paste_merge_test 用例 12 实测红）。
    _paste_pending = take_paste(term._buf, "utf-8")[1] == -1
    _ready = vt_key(term._buf, "utf-8")
    if _ready[0] is None or _escape_incomplete(term._buf) or _paste_pending:
        if not _posix_wait_readable(fd, timeout):
            return None
        try:
            data = os.read(fd, 64)
        except OSError:
            return None
        if not data:
            # [2026-11-10 · L08 补回] 重构时把这里原来的 `_esc_t` 复位删掉了：
            # EOF 之后半截序列再也不会被超时清掉，`_drop_seq` 永远不置位。
            term._esc_t = 0.0
            return None
        if term._drop_seq:
            data = term._strip_torn_seq(data)
            if not data:
                term._esc_t = 0.0
                return None
        term._buf += data
    # [2026-10-21 用户反馈·Termux 多行粘贴仍被逐行发送] 某些终端（Termux
    # 原生粘贴/无 bracketed paste）不会发 200~/201~，而是把整段多行文本
    # 直接写进 read()。此时一次性到达的 \r/\n 会被逐键当 Enter。
    # 对「同一次 read 里成批到达、至少两条换行、无 ESC」的块做兜底：
    # 整段当 paste 插入，不让第一行回车提交。
    try:
        if b"\x1b" not in term._buf:
            _nl = term._buf.count(b"\n") + term._buf.count(b"\r")
            if _nl >= 2 and len(term._buf) >= 16:
                text = term._buf.decode("utf-8", "replace")
                term._buf = b""
                term._esc_t = 0.0
                return ("paste", text)
    except Exception:  # noqa: BLE001
        pass
    pkey, pused = take_paste(term._buf, "utf-8")
    if pkey is not None:
        term._buf = term._buf[pused:]
        term._esc_t = 0.0
        return pkey
    if pused == -1:
        # bracketed paste 还没收完：保留缓冲，等下一次 read
        return None
    # 按完整序列切（ESC/CSI/SS3 开头时等后续字节到齐）。
    # 手机触摸滚动最容易被拆包；没到 final byte 前绝不能把半截当字符。
    if _escape_incomplete(term._buf):
        if not term._esc_t:
            term._esc_t = time.time()
        elif time.time() - term._esc_t > (0.06 if term._buf == b"\x1b" else 0.30):
            # 半截序列超时：整段丢掉，**别**把半截当 Esc 返回。
            # 单独 Esc 才算 Esc；长残段返回 None 并进入"吞续体"状态，
            # 免得后半截被当文字打进输入框（2026-10-21 用户反馈）。
            return term._escape_timed_out()
        return None
    term._esc_t = 0.0
    # [2026-11-10 · L08 松手丢失 · 收口] 从流开头取**一条**完整事件，剩余字节
    # 留在缓冲里等下一次调用。旧实现把整段 read 当一条序列交给 posix_key
    # （鼠标正则是「从头匹配」，不做尾部校验），于是
    #
    #     `\x1b[A\x1b[<0;12;7m`   方向键与 release **一起**变成 unknown；
    #     `\x1b[1;5C\x1b[<0;12;7m` release 被静默丢掉（只解出 ctrl+right）；
    #     `a\x1b[<0;12;7m`         release 被塞进 ("char", "a\x1b[<...")。
    #
    # 「谁先完整到齐谁先出队」本来就有唯一实现（`vt_key`，Windows VT 路径一直
    # 在用），这里改为同源，不再另写一套切分逻辑。
    key, used = vt_key(term._buf, "utf-8")
    if key is None:
        # 只剩半截多字节字符：缓冲留在原处，下一次头顶判定会继续 read。
        return None
    term._buf = term._buf[used:]
    return key


class InputState:
    """可独立持有的读循环状态（给 adapter 用；字段名与旧 Terminal 兼容）。

    Terminal 目前仍直接持有这些字段；后续 adapter 可以直接实例化本类，
    把 read_key_win/read_key_posix/vt_read_loop 作为实例方法使用。
    """

    def __init__(self, enc="utf-8"):
        self._in_enc = enc
        self._buf = b""
        self._esc_t = 0.0
        self._drop_seq = False
        self._torn = False
        self._pending = b""
        self._vt_in = False
        self._vt_stop = False
        self._vt_q = None
        self.out = None

    def _escape_timed_out(self):
        return escape_timed_out(self)

    def _strip_torn_seq(self, data):
        return strip_torn_seq(self, data)

    def read_key_win(self, timeout=0.06):
        return read_key_win(self, timeout)

    def read_key_posix(self, timeout=0.06):
        return read_key_posix(self, timeout)

    def vt_read_loop(self):
        return vt_read_loop(self)

    def escape_timed_out(self):
        return escape_timed_out(self)

    def strip_torn_seq(self, data):
        return strip_torn_seq(self, data)
