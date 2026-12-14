# -*- coding: utf-8 -*-
"""代码块独立复制：OSC 52 写入（base64 + 分片 + 降级）与键盘焦点。

[L06 · 2026-11-10 用户需求]
  「正文里面有一些代码块要有独立复制按钮」——每条代码块自己带复制入口，
  不是整屏/整条消息一个全局复制。

分成两个入口并存：
  · 鼠标：块首行右侧的块级胶囊（渲染与命中共用 `tui_msgview.code_pill_rect`）；
  · 键盘：每块一个可聚焦编号，本模块只管**焦点簿记 + 复制动作**，
    编号怎么画由 `tui_msgview` 的装饰层负责（内容/装饰分层不变）。

为什么单独成模块：`cli/tui_msgview.py` 已逼近 1200 行硬预算（code_budget_test
单文件上限），把「剪贴板协议 + 焦点状态机」放进来，渲染层只留：解析代码块、
画编号、画胶囊。依赖方向单向：`tui_msgview → tui_codeblock`，本模块**不导入**
`tui_msgview`（块列表由调用方传入），因此没有循环依赖。

剪贴板三原则：
  1. 写入接口可注入（`emit`）——测试换成内存收集器，绝不碰真实系统剪贴板；
  2. payload 必为 base64 且按终端长度分片，分片边界对齐 4 字符（每片可独立解码）；
  3. 超长 / 终端不支持 / 写入报错都必须**显式降级**（返回状态 + 多语言提示 +
     原文留给调用方显示），绝不静默截断或假装成功。
"""
from __future__ import annotations

import base64
import os
import sys

from .tui_i18n import t

# ── 三个体积口径（全模块只按②卡上限；改这里之前先读完这三条）──────────
# ① 原始字节数：``len(raw.encode("utf-8"))``。中文一字 3 字节。
#    只用于向用户解释「这段代码到底多大」，**不参与任何上限判断**。
# ② base64 字符数：``ceil(① / 3) * 4``（即 4/3 向上取 4 的倍数）。
#    OSC 52 载荷真正占用的字符数，返回字典的 ``payload_chars`` 就是它。
#    **``OSC52_MAX_CHARS`` 卡的是这个口径** —— 名字里的 CHARS 指的就是②。
# ③ 转义序列字节数：``② + 8 × 片数``。每片 = ``\x1b]52;c;``（7 字节）
#    + 载荷（base64 全 ASCII，1 字符 = 1 字节）+ ``\x07``（1 字节）。
#    这是真正写进 pty 的字节数；``OSC52_CHUNK_CHARS`` 约束单片②的上界。
#
# 换算示例（裁决口径）：6 万**字节**的中文代码块 → ② = ceil(60000/3)*4
#   = 80000 字符 ≤ 100000，不判 too_long，走 ``chunked``（80000/2048 → 40 片）；
#   换成 6 万**字符**的中文（≈18 万字节）→ ② = 240000 > 100000，才是 too_long。
#: 单条 OSC 52 序列里 base64 载荷的字符数上限（4 的倍数）——卡口径②的单片上界。
OSC52_CHUNK_CHARS = 2048
#: 整块 base64 载荷的总字符上限（口径②，不是原始字节①）——超过即判「超长」，
#: 显式降级而不是截断。
OSC52_MAX_CHARS = 100000

#: 终端环境里表示「认 OSC 52」的特征（键存在 / 值前缀命中即算）。
_OSC52_ENV_MARKS = (
    ("WT_SESSION", ""), ("KITTY_WINDOW_ID", ""), ("VTE_VERSION", ""),
    ("ALACRITTY_WINDOW_ID", ""), ("KONSOLE_VERSION", ""), ("TMUX", ""),
    ("SSH_TTY", ""), ("SSH_CONNECTION", ""), ("LC_TERMINAL", "iTerm"),
    ("TERMINAL_EMULATOR", "JetBrains"),
    ("TERM_PROGRAM", "iTerm"), ("TERM_PROGRAM", "Apple_Terminal"),
    ("TERM_PROGRAM", "WezTerm"), ("TERM_PROGRAM", "vscode"),
    ("TERM_PROGRAM", "Hyper"), ("TERM_PROGRAM", "mintty"),
    ("TERM_PROGRAM", "Tabby"), ("TERM_PROGRAM", "ghostty"),
)
#: `TERM` 值里表示「现代终端/多路复用器」的字样。
_OSC52_TERM_MARKS = ("xterm", "screen", "tmux", "rxvt", "kitty", "alacritty",
                     "wezterm", "foot", "vte", "konsole", "iterm")


def osc52_capability(env=None):
    """判断当前终端是否认 OSC 52 剪贴板序列。

    返回 ``{"ok": bool, "reason": "..."}``；``reason`` 只用于分支判断，
    面向用户的文案一律走 `tui.codeblock.*` 的 i18n key。

    判定只读环境变量、不探测 tty：`ssh` / `tmux` / Windows Terminal 这类
    「stdout 不是 tty 但仍认 OSC 52」的场景也能正确识别。
    """
    env = os.environ if env is None else env
    try:
        term = str(env.get("TERM", "") or "").strip().lower()
        if term in ("dumb", ""):
            # 空 TERM 不直接判死：Windows 的 cmd/PowerShell 通常没有 TERM，
            # 但 Windows Terminal（WT_SESSION）等仍认 OSC 52。
            if not str(env.get("WT_SESSION", "") or ""):
                if not str(env.get("TERM_PROGRAM", "") or ""):
                    return {"ok": False, "reason": "unknown-term"}
        for key, prefix in _OSC52_ENV_MARKS:
            val = str(env.get(key, "") or "")
            if val and (not prefix or val.lower().startswith(prefix.lower())):
                return {"ok": True, "reason": key.lower()}
        if any(mark in term for mark in _OSC52_TERM_MARKS):
            return {"ok": True, "reason": "term"}
        return {"ok": False, "reason": "unknown-terminal"}
    except Exception:                                    # noqa: BLE001
        return {"ok": False, "reason": "probe-failed"}


def osc52_sequences(text, chunk_chars=OSC52_CHUNK_CHARS,
                    max_chars=OSC52_MAX_CHARS):
    """把文本编码成 OSC 52 序列（base64 + 按长度分片）。

    返回 ``{"status", "sequences", "chunks", "payload_chars", "raw_bytes"}``：

      · ``empty``    —— 空文本，没有可复制内容；
      · ``too_long`` —— base64 载荷（口径②）超过 ``max_chars``，**不写出任何
                        序列**，由调用方显式降级（绝不发半截序列）；
      · ``ok``       —— ``sequences`` 里每片都是完整可解码的 OSC 52。

    两个计数字段各管一个口径，别混：``raw_bytes`` 是原始 UTF-8 字节数（①），
    ``payload_chars`` 是 base64 字符数（②）；``max_chars`` 只卡②。

    分片边界强制对齐到 4 字符，保证每片 base64 单独解码都合法；把各片载荷
    依次拼接后再解码，得到的正是原文（换行、缩进、行尾空白原样保留）。
    """
    raw = str(text if text is not None else "")
    raw_bytes = len(raw.encode("utf-8"))
    if not raw:
        return {"status": "empty", "sequences": [], "chunks": 0,
                "payload_chars": 0, "raw_bytes": 0}
    payload = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    if int(max_chars) > 0 and len(payload) > int(max_chars):
        return {"status": "too_long", "sequences": [], "chunks": 0,
                "payload_chars": len(payload), "raw_bytes": raw_bytes}
    size = max(4, int(chunk_chars) // 4 * 4)
    parts = [payload[i:i + size] for i in range(0, len(payload), size)]
    return {"status": "ok",
            "sequences": ["\x1b]52;c;%s\x07" % p for p in parts],
            "chunks": len(parts), "payload_chars": len(payload),
            "raw_bytes": raw_bytes}


def _default_osc52_emit(seq):
    """默认写出通道：TUI 已登记的终端输出流 → 真 tty 的 stdout。

    App 初始化时用 `clipboard.set_clipboard_out(term.out)` 登记过输出流；
    没有登记（CLI 直接调用 / 重定向到文件）时只在真 tty 上写，
    避免把转义序列灌进管道。
    """
    try:
        from .tui.terminal.services import clipboard as _clip
        out = getattr(_clip, "_CLIPBOARD_OUT", None)
    except Exception:                                    # noqa: BLE001
        out = None
    try:
        if out is not None:
            out.write(seq)
            out.flush()
            return True
        if sys.stdout is not None and sys.stdout.isatty():
            sys.stdout.write(seq)
            sys.stdout.flush()
            return True
    except Exception:                                    # noqa: BLE001
        return False
    return False


def copy_codeblock_text(text, emit=None, env=None,
                        chunk_chars=OSC52_CHUNK_CHARS,
                        max_chars=OSC52_MAX_CHARS):
    """复制一段代码块正文，返回**可如实转述**的结果字典。

    字段：``status`` / ``chunks`` / ``payload_chars`` / ``raw_bytes`` /
    ``text`` / ``toast``。``payload_chars`` 是 base64 字符数（口径②，也是
    上限真正卡的那个数），``raw_bytes`` 是原始 UTF-8 字节数（口径①），
    两者只在提示文案里同时出现，不做互相换算。

    ``status`` 取值与文案映射（全部 `tui.codeblock.*`）：

      · ``ok``          —— 单条序列已写出；
      · ``chunked``     —— 分多片写出（终端是否合并由终端决定，如实告知）；
      · ``unsupported`` —— 当前终端不认 OSC 52：降级为显示纯文本 + 提示；
      · ``too_long``    —— 载荷（口径②）超上限：不写、给降级提示（不截断）；
      · ``empty``       —— 没有可复制内容；
      · ``failed``      —— 写出通道报错。

    ``emit`` 是唯一的剪贴板写入接口，签名 ``emit(sequence) -> bool``；
    测试传入内存收集器即可完全避开真实系统剪贴板。``text`` 始终原样带回，
    供调用方在降级路径上把「可直接选中的纯文本」显示给用户。
    """
    text = str(text if text is not None else "")
    result = {"status": "empty", "chunks": 0, "payload_chars": 0,
              "raw_bytes": 0, "text": text, "toast": ""}
    if not text:
        result["toast"] = t("tui.codeblock.copy_empty")
        return result
    cap = osc52_capability(env)
    if not cap.get("ok"):
        result["status"] = "unsupported"
        result["toast"] = t("tui.codeblock.osc_unsupported")
        return result
    enc = osc52_sequences(text, chunk_chars=chunk_chars, max_chars=max_chars)
    result["payload_chars"] = enc["payload_chars"]
    result["raw_bytes"] = enc["raw_bytes"]
    if enc["status"] == "empty":
        result["toast"] = t("tui.codeblock.copy_empty")
        return result
    if enc["status"] == "too_long":
        result["status"] = "too_long"
        # 两个占位符各报一个口径：{bytes}=原始 UTF-8 字节（①），
        # {chars}=base64 字符（②，与 {limit} 同口径），绝不混着写。
        result["toast"] = t("tui.codeblock.too_long",
                            bytes=enc["raw_bytes"],
                            chars=enc["payload_chars"],
                            limit=int(max_chars))
        return result
    writer = _default_osc52_emit if emit is None else emit
    try:
        for seq in enc["sequences"]:
            if not writer(seq):
                result["status"] = "failed"
                result["toast"] = t("tui.codeblock.copy_failed")
                return result
    except Exception:                                    # noqa: BLE001
        result["status"] = "failed"
        result["toast"] = t("tui.codeblock.copy_failed")
        return result
    result["chunks"] = enc["chunks"]
    if enc["chunks"] > 1:
        result["status"] = "chunked"
        result["toast"] = t("tui.codeblock.chunked", chunks=enc["chunks"])
    else:
        result["status"] = "ok"
        result["toast"] = t("tui.codeblock.copied",
                            chars=len(text),
                            lines=text.count("\n") + 1)
    return result


def cycle_codeblock_focus(st, blocks, step=1):
    """键盘切换代码块焦点（默认下一块，越界回绕），返回移动后的块。

    `blocks` 由调用方（`tui_msgview.codeblock_blocks`）提供——本模块刻意
    不解析消息正文，避免和渲染层互相导入。

    焦点记在 ``st._codeblock_focus = (消息下标, 块序号)``；同时打开
    ``st._codeblock_nav``，让渲染层把编号画出来。
    """
    blocks = list(blocks or ())
    if not blocks:
        st._codeblock_focus = None
        return None
    cur = getattr(st, "_codeblock_focus", None)
    pos = -1
    if isinstance(cur, tuple) and len(cur) >= 2:
        for i, b in enumerate(blocks):
            if (b["idx"], b["local"]) == (int(cur[0]), int(cur[1])):
                pos = i
                break
    pos = (pos + int(step)) % len(blocks)
    target = blocks[pos]
    st._codeblock_focus = (target["idx"], target["local"])
    st._codeblock_nav = True
    return target


def focused_codeblock(st, blocks):
    """当前聚焦块（没有焦点 / 目标已消失时返回 ``None``）。"""
    cur = getattr(st, "_codeblock_focus", None)
    if not (isinstance(cur, tuple) and len(cur) >= 2):
        return None
    for b in list(blocks or ()):
        if (b["idx"], b["local"]) == (int(cur[0]), int(cur[1])):
            return b
    return None


def copy_focused_codeblock(st, blocks, emit=None, env=None):
    """统一快捷键入口：复制当前聚焦块，返回 `copy_codeblock_text` 的结果。

    没有聚焦块时返回 ``{"status": "no_block", "toast": ...}``（提示走 i18n）。
    """
    blk = focused_codeblock(st, blocks)
    if blk is None:
        return {"status": "no_block", "chunks": 0, "payload_chars": 0,
                "raw_bytes": 0, "text": "",
                "toast": t("tui.codeblock.no_blocks")}
    return copy_codeblock_text(blk["code"], emit=emit, env=env)


def handle_codeblock_key(st, key, blocks):
    """代码块导航态的按键适配器：命中返回 True（调用方不再往下分发）。

    只在 ``st._codeblock_nav`` 为真时调用。导航态是**显式进入的模态**
    （鼠标点块级胶囊，或调用一次 `cycle_codeblock_focus` 进入），所以
    下面这些裸字母不会劫持日常打字；这与 Vim 普通模式是同一套做法。

      · ``n`` / ``j`` —— 下一块；``p`` / ``k`` —— 上一块；
      · ``y``         —— 复制当前聚焦块；
      · ``esc``       —— 退出导航态（清焦点，编号随之消失）。

    **为什么不给 `tab` / `shift+tab`**（见 `cli/tui_keys.py`，按分发优先级）：
    ① `handle_key` 第 69-71 行先问 L15 监控大屏 `_monitor_key`，它抢的正是
       `tab` / `shift+tab`（切焦点会话）；
    ② 第 555 行 `tab`：空输入循环 Agent 模式，有输入做补全；
    ③ 第 563 行 `shift+tab`：循环 Agent 架构；
    ④ 第 173、217 行：对话框内 `tab` 切双按钮/移焦点。
    本模块不抢这些键，导航一律走上面的裸字母 + `esc`。

    **为什么不绑全局 `n` / `y`**：未命中任何分支的裸字母会落到
    `_key_char` → `_edit("char", ...)` 进输入框；且 `Ctrl+X` which-key 表里
    `n` 已是「新建会话」（`tui_loop.LEADER_ITEMS`）、`y` 已是「复制最后回复」。
    入口必须显式（胶囊点击或 `Ctrl+X` 侧新增组合），不能在全局截裸字母。
    """
    k = str(key or "").strip().lower()
    if k in ("n", "j"):
        return cycle_codeblock_focus(st, blocks, 1) is not None
    if k in ("p", "k"):
        return cycle_codeblock_focus(st, blocks, -1) is not None
    if k == "y":
        res = copy_focused_codeblock(st, blocks)
        toast = getattr(st, "_toast", None)
        if callable(toast) and res.get("toast"):
            try:
                toast(res["toast"])
            except Exception:                            # noqa: BLE001
                return False
        return res.get("status") != "no_block"
    if k in ("esc", "escape"):
        st._codeblock_nav = False
        st._codeblock_focus = None
        return True
    return False
