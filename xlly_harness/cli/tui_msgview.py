# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：消息块 → 显示行，以及对话视口组装。

从 `tui_app.py` 整段下沉（`_user_lines` 到 `conversation_window`）。这是渲染层
最热的一段：`_msg_lines` 带逐消息缓存（宽度/展开/主题/字形模式都进 key），
视口只拼可见几十行，长对话不再每帧全量重排。

依赖方向：本模块 → `tui_text`（排版）/ `tui_toolcard`（工具卡）/
`tui_composer_view`（模式配色）/ `tui_sanitize`（外部文本清洗）/ `body_render`
（Markdown 正文）。不 import 任何 mixin，也不 import `tui_app`。
"""
from __future__ import annotations

import re
import time

from . import tui_codeblock as _cb
from . import ui_spec as U
from . import body_render as BR
from . import tui_icons as BI
from .tui_i18n import t
from .tui_state import _now, _ts_text, gen_tps
from .tui_text import _dw, _fit_plain, _fill_bg, _p, _wrap_plain
from .tui_toolcard import _tool_lines
from .tui_composer_view import AGENT_MODES, MODE_ROLES
from .tui_sanitize import clean_external


# ══════════════════════════════════════════════════════
# 消息块 → 显示行
# ══════════════════════════════════════════════════════
def _user_lines(m, w, st=None):
    """用户消息：左竖轨 + 实底框（opencode 是整行深色块，不是纯轨道）。

    [2026-10-21 用户反馈] 左竖轨颜色与当前模式一致（Build 绿/Plan 紫/
    Goal 蓝/Chat 灰），与输入框左侧竖线保持同一套视觉语言。
    """
    rows = _wrap_plain(m.text, max(4, w - 4)) or [""]
    ts = _ts_text(st, getattr(m, "ts", 0)) if st is not None else ""
    _amode = str(getattr(st, "agent_mode", "build") or "build") if st else "build"
    rail_role = MODE_ROLES.get(_amode, "mode.build")
    out = []
    for i, ln in enumerate(rows):
        pre = ts if i == 0 else ""
        pad = " " * max(0, w - 2 - _dw(pre) - _dw(ln))
        out.append(_p(BI.BLOCK_ICONS["user"], rail_role)
                   + _p(" " + pre + ln + pad, "text.strong", bg="block.user"))
    return out


def _assistant_lines(m, w, cap=None):
    """助手正文：**直接复用 CLI 的 BodyStream 渲染**（含绿色左轨、Markdown 着色、
    代码块行号/表格），不再自己加缩进、也不再丢掉空行 —— 与 CLI 输出逐行一致。

    ``cap`` 是终端真实列数：``render_frame`` 内部按 ≥40 列排版、最后才裁到真实
    宽度；表格若按 40 列排完再被裁，右边框和末列会被拦腰切掉（用户看到的
    「表格没渲染/乱码」）。这里先按真实宽度收口，让 ``render_table`` 自己
    降级（收列宽 → 单元格折行 → 竖排卡片），而不是排完再裁剪。
    """
    cols = max(24, int(w))
    if cap:
        cols = max(8, min(cols, int(cap)))
    return BR.render_text(m.text or "", cols=cols)


def _thinking_lines(m, w, expanded=False):
    """思考块：`Thought: 摘要 · 时长`（warning 色），展开后缩进正文。"""
    plain = " ".join(str(m.text or "").split())
    # [2026-10-29 用户「思考块也要利用空间」] 原来只取「第一句」，宽屏 200 列时
    # 摘要最多填到 51%（第一句就 100 列出头），右边整片空白。现在按可用宽度截：
    # 窄屏仍是「一句」的观感，宽屏能多看一两句，折叠语义不变（仍是单行摘要）。
    avail = max(12, w - 24)
    title = U.trunc(plain, avail) if plain else ""
    mark = "-" if expanded else "+"
    head = ("   " + _p(BI.BLOCK_ICONS["thinking"], "block.thinking") + " "
            + _p(mark, "block.thinking") + " "
            + _p("Thought", "block.thinking", bold=True))
    if title:
        head += _p(": " + title, "block.thinking")
    if m.elapsed:
        head += _p(" · %.1fs" % m.elapsed, "text.faint")
    if not expanded:
        return [head]
    lines = [head, ""]
    body = _wrap_plain(m.text or "", max(8, w - 6))
    # [2026-10-19 改] 原来只显示前 10 行 + 「…」：用户点开展开后仍是半折叠
    # （截图里的思考有 53 行，展开只看得到 10 行）。展开 = 看全文，不再截断。
    for ln in body:
        if U.plain(ln).strip():
            lines.append("     " + _p(ln, "text.dim"))
    return lines


def _shell_lines(m, w):
    """shell 模式执行结果：`$ cmd` + 缩进输出（opencode ShellDisplay）。"""
    head = "   " + _p("$ ", "block.tool") + _p(
        U.trunc(str(m.text or ""), max(10, w - 6)), "text")
    if m.ok is False:
        head += _p(" · 失败", "block.error")
    out = [head]
    rows = str(m.preview or "").strip().split("\n") if m.preview else []
    for ln in rows[:12]:
        for sub in _wrap_plain(ln, max(8, w - 6)):
            out.append("     " + _p(sub, "block.result"))
    if len(rows) > 12:
        out.append("     " + _p("…（还有 %d 行）" % (len(rows) - 12),
                                 "block.result"))
    return out


def _notice_lines(m, w):
    role = {"notice": "block.notice", "warn": "block.warn",
            "error": "block.error"}.get(m.kind, "block.notice")
    mark = {"notice": BI.BLOCK_ICONS["notice"],
            "warn": BI.BLOCK_ICONS["warn"],
            "error": BI.BLOCK_ICONS["error"]}.get(m.kind,
                                                 BI.BLOCK_ICONS["notice"])
    out = []
    for i, ln in enumerate(_wrap_plain(m.text, max(4, w - 2))):
        out.append(_p(" " + (mark + " " if i == 0 else "  "), role)
                   + _p(ln, role))
    return out


def _k_chars(n):
    """字符数 → 1.2K / 12K / 340 这种人读的量级。"""
    n = int(n or 0)
    if n >= 10000:
        return "%dK" % round(n / 1000.0)
    if n >= 1000:
        return "%.1fK" % (n / 1000.0)
    return str(n)


def _streaming_line(st, w):
    """回合进行中那行提示：转圈 + 已收到多少字 + 多久没更新。

    [2026-10-25 用户「每次批准后存在很长的无动态状态」] 原来只有
    `思考中 325s` —— 转圈数字一直在涨，但看不出模型到底有没有在输出。
    现在把「已收推理/正文字数」和「最近一次事件距今几秒」都摊出来：
    有字在涨 = 模型在干活；长时间不动 = 真卡住或等首字，能一眼区分。
    """
    if not st.streaming:
        return []
    el = max(0.0, _now() - (st.stream_t0 or _now()))
    spin = "◐◓◑◒"[int(el * 8) % 4] if U.unicode_ok() else "-"
    dots = "." * (int(el * 2) % 4)
    # [2026-10-26 专家团实测] 头部原来只看「最后一条是不是 assistant」，
    # 于是工具执行中、**服务端在等用户回答时**都写「思考中 300s」，
    # 最糟的一条是「在等你确认」却显示「已 88s 无新内容（模型在算或已卡住）」。
    # 现在由事件侧的单一 `st.turn_phase` 决定头部，渲染只读不算。
    _rc0 = int(getattr(st, "turn_reasoning_chars", 0) or 0)
    _cc0 = int(getattr(st, "turn_content_chars", 0) or 0)
    phase = str(getattr(st, "turn_phase", "") or "")
    if not phase:                       # 兼容老状态：没有 phase 时退回旧判据
        if st.msgs and st.msgs[-1].kind == "assistant":
            phase = "streaming"
        elif (not st.msgs
              and not float(getattr(st, "last_event_ts", 0) or 0)
              and not _rc0 and not _cc0):
            # 什么都还没收到（无消息/无事件/无任何字数）= 真等首个响应
            phase = "waiting_first"
        else:
            phase = "thinking"
    tname = str(getattr(st, "tool_name", "") or "")
    if phase == "tool":
        head = "%s 执行 %s %.0fs" % (spin, tname or "工具", el)
        _head_role = "block.tool"
    elif phase == "asking":
        head = "? 等你回答/确认 %.0fs" % el
        _head_role = "block.warn"
    elif phase == "streaming":
        head = "▍ 还在输出"
        _head_role = "block.assistant"
    elif phase == "waiting_first":
        head = "%s 等首字 %.0fs" % (spin, el)
        _head_role = "block.thinking"
    else:
        head = "%s 思考中 %.0fs" % (spin, el)
        _head_role = "block.thinking"
    bits = []
    ph = str(getattr(st, "phase", "") or "")
    # [2026-10-26] 工具名已经进了头部，尾部不再重复「执行工具 X」。
    if ph and not (phase == "tool" and ph.startswith("执行工具")):
        bits.append(ph)
    rc, cc = _rc0, _cc0
    if rc:
        bits.append("推理 %s 字" % _k_chars(rc))
    if cc:
        bits.append("正文 %s 字" % _k_chars(cc))
    last = float(getattr(st, "last_event_ts", 0) or 0)
    tt0 = float(getattr(st, "tool_t0", 0) or 0)
    if tt0:
        bits.append("工具已运行 %.0fs" % max(0.0, _now() - tt0))
    if phase == "asking":
        # 在等用户：绝不能提示「模型在算或已卡住」，那是误导。
        bits.append("轮到你了：回答或按 Esc 取消")
    elif last:
        idle = max(0.0, _now() - last)
        if idle >= 8:
            bits.append("已 %.0fs 无新内容（模型在算或已卡住）" % idle)
        else:
            bits.append("%.0fs 前有更新" % idle)
    elif el >= 8 and phase == "waiting_first":
        # 只有真的还没收到任何事件时才说「等首个响应」
        bits.append("等模型首个响应…")
    # [2026-11-04 用户「在状态行文字后面加上每秒多少 token」] 生成吞吐放行尾：
    # 前面是"这个回合怎么了"（阶段/字数/新鲜度），最后这格是"此刻多快"的读数。
    # 服务端生成中不给真实 token 增量，所以按已收字符估算，前缀标 ≈ 不冒充精确值；
    # 此刻没在生成（工具执行/等你回答/卡住）时 gen_tps 返回 0，这格自动消失，
    # 绝不挂一个早就不成立的旧速率。
    _tps = gen_tps(st)
    if _tps >= 0.5:
        bits.append("%s%.0f tok/s" % ("≈" if U.unicode_ok() else "~", _tps))
    tail = ("  ·  " + " · ".join(bits)) if bits else dots
    return [_p(head + tail, _head_role)]


def _msg_lines(m, st, w):
    """单条消息 → 显示行（带缓存：只有内容/展开状态/宽度变化才重排）。"""
    # [2026-10-21] 外部文本（工具输出/命令输出/历史记录）可能带 CRLF 与 Tab：
    # 就地清洗一次（幂等，只去控制字符），否则宽度按含 \r 算、显示时 \r 又把
    # 光标拉回行首，整块内容被覆盖成空白（展开内容块花屏的真实原因）。
    # [2026-10-25 安全审计] 以前只在含 \r/\t 时才洗，带裸 ESC 的内容根本不洗；
    # 现在无条件走 `clean_external`（连 ESC 序列一起删）—— 工具输出/用户输入
    # 都是不可信文本，`\x1b[2J` 能把整个屏幕清掉。
    m.text = clean_external(m.text)
    m.preview = clean_external(m.preview)
    # [2026-12-08] full 不在这里清洗：折叠态根本不读它，而历史消息可能有
    # 几十张携带最多 8000 字符 full 的工具卡。清洗下沉到 _tool_lines 的
    # 展开分支，只处理真正要显示的详情；缓存键仍使用原始 full。
    # [2026-11-09 修·窄终端表格] render_frame 内部按 ≥40 列排版、对外裁到真实
    # 宽度；把真实列数带进来，助手正文里的表格才能按真实宽度降级而不是被裁断。
    _cap = int(getattr(st, "frame_cols", 0) or 0)
    key = (m.kind, len(m.text or ""), m.name, bool(getattr(m, "expanded", False)),
           bool(getattr(m, "ok", True)), round(float(m.elapsed or 0), 1),
           int(w), _cap, str(m.args), getattr(m, "meta", ""),
           int(getattr(m, "lines_n", 0)), str(m.preview),
           # [2026-12-08] full 原文也进 key；命中后仍会逐字比对，防止等长
           # 全文变化（或 rewind 到等长回合）时复用旧展开行。
           str(getattr(m, "full", "") or ""),
           # [2026-11-15 修·工具刷屏] 等待态必须进 key：否则原地刷新的秒数
           # 会被缓存挡住，界面停在第 3 秒不动（看着像卡死）。
           bool(getattr(m, "pending", False)),
           round(float(getattr(m, "wait_s", 0) or 0), 1),
           int(getattr(m, "wait_step", 0) or 0),
           int(getattr(st, "tool_preview_lines", 0) or 0),
           int(getattr(st, "tool_preview_lines_cmd", 0) or 0),
           bool(getattr(st, "show_thinking", False)),
           bool(getattr(st, "show_tool_detail", False)),
           bool(getattr(st, "show_ts", False)),
           bool(st.streaming and m is st.msgs[-1]),
           # [2026-10-21] 字形随 ASCII 模式整体切换（╭→+ / ▌→|）；不进 key 的话
           # 运行时切模式会一直命中旧行，界面一半降级一半没降级（风格撕裂）。
           bool(U._ascii_mode()), U.theme_name(), U.level())
    cache = getattr(st, "_line_cache", None)
    if cache is None:
        cache = {}
        st._line_cache = cache
    hit = cache.get(id(m))
    if hit is not None and hit[0] == key:
        # [2026-10-20] key 里 text 只记长度（逐帧算哈希太贵），所以命中后还要
        # **比对原文**：同长度改内容（另一段等长正文 / rewind 到等长回合）时
        # key 完全不变，只靠 key 会一直命中旧行、界面显示的是上一版内容。
        if hit[2] == m.text and hit[3] == m.preview:
            return hit[1]
    if m.kind == "user":
        lines = [""] + _user_lines(m, w, st)
    elif m.kind == "assistant":
        _ts = _ts_text(st, getattr(m, "ts", 0))
        lines = [""] + (["  " + _p(_ts.rstrip(), "text.faint")] if _ts else [])
        lines += _assistant_lines(m, w, cap=_cap or None)
        meta = getattr(m, "meta", "")
        if meta:
            # [2026-10-21 用户反馈「看看 opencode 的显示」] opencode 的
            # `▣ Build · 模型 · 3.3s` 里只有模式名带模式色，其余灰。
            _explicit = str(getattr(m, "mode", "") or "").strip().lower()
            if _explicit:
                _mrole = next((MODE_ROLES[k] for k, lab in AGENT_MODES
                               if lab.lower() == _explicit), "")
            else:
                _mtoken = str(str(meta).split(" · ")[0]).strip().lower()
                _mrole = MODE_ROLES.get(_mtoken)
            _mrole = _mrole or MODE_ROLES.get(
                str(getattr(st, "agent_mode", "build") or "build"),
                "mode.build")
            _parts = [x for x in str(meta).split(" · ")]
            _head = "  " + _p("■", _mrole) + " " + _p(_parts[0], _mrole, bold=True)
            if len(_parts) > 1:
                _head += _p(" · " + " · ".join(_parts[1:]), "text.faint")
            lines.append(_head)
    elif m.kind == "thinking":
        live = bool(st.streaming and m is st.msgs[-1])
        expanded = bool(getattr(st, "show_thinking", False)
                        or getattr(m, "expanded", False) or live)
        lines = [""] + _thinking_lines(m, w, expanded=expanded)
    elif m.kind == "tool":
        expanded = bool(getattr(st, "show_tool_detail", False)
                        or getattr(m, "expanded", False))
        lines = _tool_lines(m, w, expanded=expanded, cap=_cap or None, st=st)
    elif m.kind == "shell":
        lines = [""] + _shell_lines(m, w)
    else:
        lines = [""] + _notice_lines(m, w)
    # [2026-10-24 性能] 宽度归一 + 彩色块底在**缓存内**完成：以前放在
    # conversation_lines_map 里，每帧对所有消息重跑 U.plain/_fill_bg，
    # 长对话下是主要卡顿源；进缓存后每帧只拼接行。
    _bg = _MSG_BG.get(str(getattr(m, "kind", "") or ""))
    _plain = [U.plain(x) for x in lines]
    # [2026-11-09 R136.67] 图形哨兵行可见文本为 0，但**不能**按空行丢掉：
    # 丢了哨兵，帧出口就展不开真协议块（表现为「帧里还是盲文/什么都没有」）。
    norm = ["" if not (p.strip() or U.has_gfx_marker(x)) else _fit_plain(x, p, w)
            for x, p in zip(lines, _plain)]
    if _bg:
        _nz = [i for i, p in enumerate(_plain) if p.strip()]
        if _nz:
            for i in range(_nz[0], _nz[-1] + 1):
                norm[i] = _fill_bg(norm[i], _bg, w)
    lines = norm
    # 行数/首非空/末非空也进缓存：滚动上限与视口定位只需读这几个数，
    # 不用再逐行扫（300 条 × 上万行时那是滚轮/点击卡顿的主因）。
    _n = len(lines)
    _f = next((i for i, ln in enumerate(lines)
               if ln != "" or U.has_gfx_marker(ln)), None)
    _l = 0
    for _i in range(_n - 1, -1, -1):
        if lines[_i] != "" or U.has_gfx_marker(lines[_i]):
            _l = _i + 1
            break
    meta = (_n, _f, _l)
    # 顺带存下 m 本身：保住强引用，避免对象被回收后 id 被新消息复用而撞缓存
    cache[id(m)] = (key, lines, m.text, m.preview, m, meta)
    return lines


#: 消息类型 → 块底色。用于两件事：`_msg_lines` 给整段铺底、
#: 以及「不同类型相邻时插一空行」的分隔判定。
#: [2026-10-26 用户反馈「背景不一样」] block.* 已统一成 canvas 同色，
#: 所以正文只有一种底色；这里保留映射是为了分隔逻辑与后续可切换。
_MSG_BG = {
    "user": "block.user", "thinking": "block.thinking", "tool": "block.tool",
    "result": "block.result", "notice": "block.notice",
    "warn": "block.warn", "error": "block.error",
}


# ══════════════════════════════════════════════════════
# [2026-11-07 用户反馈「复制出来的内容前面还有不是命令的东西」]
# 拖选复制拿的是**渲染后的显示行**，于是把这些装饰一起带进了剪贴板：
#   · 行首竖轨 `▌` / 引用条 `│`，用户消息的 `12:34 ` 时间戳；
#   · shell 块的 `$ ` 提示符、提示/警告的 `· ` / `! ` / `x `；
#   · 代码块的行号栏 `  12 ┆ `、续行 `  ↳ ┆ `、`▸ python` 徽标、`╰ N 行` 收尾；
#   · 助手块的 `■ Build · …` 元信息行与单独的时间戳行。
# 复制只留正文/纯命令。判定按**消息类型**做，避免把代码里真实的缩进、
# 数字、`|` 当装饰误删。
# ══════════════════════════════════════════════════════
_COPY_RAIL_RE = re.compile(
    r"^(?:[\u258c\u2502\u2503|] ?|"
    + re.escape(BI.BLOCK_ICONS["user"]) + r" ?)+")
_COPY_TS_RE = re.compile(r"^\d{2}:\d{2} ")
_COPY_PROMPT_RE = re.compile(r"^[ \t]*\$ ")
# [2026-11-07 块图标] 提示/警告/错误的行首标记已改为图标注册表里的字符，
# 复制时同样要剥掉；动态拼接避免图标表换字符后这里漏更新。
_COPY_MARK_RE = re.compile(
    r"^(?:(?:[·!x]|" + "|".join(re.escape(BI.BLOCK_ICONS[k])
                                for k in ("notice", "warn", "error"))
    + r") )")
_COPY_GUTTER_RE = re.compile(r"^[ \t]{0,8}(?:\d{1,6}|↳)[ \t]+[┆|│][ \t]?")
_COPY_BADGE_RE = re.compile(r"^[ \t]*[▸>][ \t]+\S+\s*$")
_COPY_FOOT_RE = re.compile(r"^[ \t]*╰[ \t]*\d+[ \t]*行\s*$")
_COPY_META_RE = re.compile(r"^[ \t]*■[ \t]")
_COPY_TS_ONLY_RE = re.compile(r"^[ \t]*\d{2}:\d{2}(?::\d{2})?[ \t]*$")

#: 悬停时画「复制」胶囊的消息类型（有正文可复制的块）
COPY_PILL_KINDS = ("user", "assistant", "shell")

#: 沿用旧行为的 hover 底色类型：助手块只出胶囊，不整块变色
_HOVER_BG_KINDS = ("user", "thinking", "tool")


def strip_copy_prefix(kind, seg):
    """显示行 → 复制文本：剥掉该消息类型的行首装饰。

    返回 ``None`` 表示「整行都是装饰，应整行丢弃」（元信息行、代码块徽标/
    行数收尾、单独的时间戳行）；返回 ``""`` 表示这行本身是正文里的空行，
    保留下来才能维持段落间距。
    """
    s = str(seg or "")
    had_rail = bool(_COPY_RAIL_RE.match(s))
    s = _COPY_RAIL_RE.sub("", s)
    if not s.strip():
        return ""
    if kind == "user":
        return _COPY_TS_RE.sub("", s)
    if kind == "shell":
        return _COPY_PROMPT_RE.sub("", s)
    if kind in ("notice", "warn", "error"):
        return _COPY_MARK_RE.sub("", s)
    if kind == "assistant":
        if _COPY_META_RE.match(s) or _COPY_TS_ONLY_RE.match(s):
            return None
        if _COPY_BADGE_RE.match(s) or _COPY_FOOT_RE.match(s):
            return None
        # 有竖轨的是正文段（`▌ 1 | 2` 里的数字/竖线是内容），不能按代码
        # 行号栏剥；只有裸行才可能是代码块的 `  12 ┆ ` 栏位。
        if had_rail:
            return s
        return _COPY_GUTTER_RE.sub("", s)
    return s


def copy_body(m):
    """消息 → 纯正文（胶囊按钮/菜单复制用，不含任何渲染装饰）。"""
    text = str(getattr(m, "text", "") or "")
    kind = str(getattr(m, "kind", "") or "")
    out = []
    for ln in text.split("\n"):
        s = _COPY_RAIL_RE.sub("", ln)
        if kind == "shell":
            s = _COPY_PROMPT_RE.sub("", s)
        out.append(s)
    return "\n".join(out)


def copy_pill_label():
    """复制胶囊文案（含左右内边距，实底块 = 胶囊观感）。"""
    return " " + t("msg.copy") + " "


def code_pill_label():
    """代码块级复制胶囊文案（与消息级胶囊区分，走独立 i18n key）。

    [L06] 文案改为「复制本块」（`tui.codeblock.copy`）：块级按钮复制的是**这一块**，
    旧文案「复制代码」在一条消息含多块时容易被理解成「复制全部代码」。
    """
    return " " + t("tui.codeblock.copy") + " "


def copy_pill_geometry(st, w, idx, top=0, height=0, hot_idx=None):
    """复制胶囊几何：返回 ``(文案, 显示宽度, 视口行)``；不可用时宽度为 0。

    取行号的方式与 `conversation_hit_map` 完全一致（跟随态走 `_conv_bottom`，
    滚动态走 `conversation_view_map`），避免渲染位置和点击命中各算一套。

    `hot_idx` 透传给装饰层，用于冷点点击时把目标消息按"热的"建一次胶囊
    几何（同时填充 `st._code_pills`，块级胶囊命中才有行号可比）。
    """
    kind = ""
    try:
        kind = str(getattr(st.msgs[int(idx)], "kind", "") or "")
    except (AttributeError, IndexError, TypeError, ValueError):
        return ("", 0, 0)
    if kind not in COPY_PILL_KINDS:
        return ("", 0, 0)
    label = copy_pill_label()
    pw = _dw(label)
    if pw <= 0 or pw + 2 > int(w):
        return ("", 0, 0)
    try:
        if getattr(st, "follow", True):
            _h = max(1, int(height or 0))
            _lines, owner, _unc = _conv_bottom(st, w, _h, hot_idx=hot_idx)
        else:
            _h = max(1, int(height or 0))
            _lines, owner = conversation_view_map(
                st, w, max(0, int(top)), _h, hot_idx=hot_idx)
        rows = [i + 1 for i, o in enumerate(owner) if o == int(idx)]
        if not rows:
            return ("", 0, 0)
        return (label, pw, max(rows))
    except Exception:                                    # noqa: BLE001
        return ("", 0, 0)


def _paint_copy_pill(line, label, pw, w):
    """把胶囊画到行尾（右对齐），返回替换后的显示行。

    实底胶囊读 `sel.solid` / `sel.solid.text`（0.44 亮橙 + 深字），与选中行
    的 `sel` 分离；胶囊没有未选中对照，所以允许「换背景同时换深字」。
    """
    # 不用省略号：复制按钮要贴着右边界，截断处补 "…" 会顶掉胶囊的起点。
    body = U.trunc(line, max(0, int(w) - int(pw)), ellipsis="")
    pad = " " * max(0, int(w) - int(pw) - _dw(U.plain(body)))
    return body + pad + _p(label, "sel.solid.text", bg="sel.solid", bold=True)


def _fenced_blocks(text):
    """[2026-11-07 代码块级复制] 抽取 Markdown 围栏里的**完整原文**。

    渲染层可能折叠/省略，但复制必须拿到原始代码，因此这里直接读 m.text，
    不依赖屏幕上的显示行。
    """
    lines = str(text or "").splitlines()
    out = []
    i = 0
    while i < len(lines):
        s = lines[i].lstrip()
        if s.startswith("```"):
            lang = s[3:].strip()
            body = []
            i += 1
            while i < len(lines) and not lines[i].lstrip().startswith("```"):
                body.append(lines[i])
                i += 1
            out.append((lang, "\n".join(body).rstrip("\n")))
        i += 1
    return out


def _code_block_spans(lines):
    """显示行里的代码块范围：`▸ 语言` 为块首，`╰ N 行` 为块尾。"""
    badge = U.glyph("code_badge")
    bottom = U.glyph("bottom")
    spans = []
    cur = None
    for i, ln in enumerate(lines):
        s = _COPY_RAIL_RE.sub("", U.plain(ln)).strip()
        if not s:
            continue
        if s.startswith(badge):
            if cur is not None:
                spans.append(cur)
            cur = {"start": i, "end": i}
        elif cur is not None and s.startswith(bottom):
            cur["end"] = i
            spans.append(cur)
            cur = None
    if cur is not None:
        cur["end"] = len(lines)
        spans.append(cur)
    return spans


def _reconstruct_code(lines, span):
    """没有原始围栏时的退路：从显示行还原（去轨道、行号栏）。"""
    out = []
    for ln in lines[int(span["start"]) + 1:int(span["end"])]:
        s = _COPY_RAIL_RE.sub("", U.plain(ln))
        if _COPY_GUTTER_RE.match(s):
            s = _COPY_GUTTER_RE.sub("", s)
        elif s.startswith("   "):
            s = s[3:]
        elif s.startswith("  "):
            s = s[2:]
        out.append(s.rstrip())
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


def code_blocks_of(m, lines):
    """消息里的代码块：显示行范围 + 可复制的完整代码正文。

    多个块按出现顺序与围栏一一对应，命中不会串到相邻块。
    """
    fences = _fenced_blocks(getattr(m, "text", ""))
    spans = _code_block_spans(lines)
    out = []
    for i, sp in enumerate(spans):
        code = fences[i][1] if i < len(fences) else _reconstruct_code(lines, sp)
        out.append({"span": sp, "code": code})
    return out


def code_pill_rect(st, m, w, x, y):
    """点到了某个代码块自己的复制胶囊 → (消息下标, 完整代码)。

    胶囊画在块首行（`▸ 语言`）右端，与消息级胶囊（末行）不同行，
    因此多块同屏时按行号即可精确区分，不会串块。
    """
    st_pills = getattr(st, "_code_pills", None) or ()
    if not st_pills:
        return None
    try:
        x1 = int(m) + int(w)
        label = code_pill_label()
        pw = _dw(label)
        if pw <= 0 or pw + 2 > int(w):
            return None
        px0 = x1 - pw + 1
        for p in st_pills:
            if (p.get("row") is not None and int(p["row"]) == int(y)
                    and px0 <= int(x) <= x1):
                return int(p["idx"]), p.get("code") or ""
    except Exception:                                    # noqa: BLE001
        return None
    return None


# ══════════════════════════════════════════════════════
# [L06 · 代码块独立复制] 每块两个入口并存：
#   ① 鼠标：块首行的可点击胶囊（`_paint_copy_pill` / `code_pill_rect`，
#      命中范围限定在该行，不串到相邻块）；
#   ② 键盘：每块一个可聚焦编号（`codeblock_marker`），
#      `cycle_codeblock_focus` 切换焦点、`copy_focused_codeblock` 复制当前块。
# 剪贴板协议（OSC 52 编码/分片/降级）与焦点状态机在 `tui_codeblock`：
# 本文件已逼近 1200 行硬预算，渲染层只留「解析块 + 画编号 + 画胶囊」，
# 依赖方向单向（msgview → codeblock），新模块不反向导入本文件。
# ══════════════════════════════════════════════════════
OSC52_CHUNK_CHARS = _cb.OSC52_CHUNK_CHARS
OSC52_MAX_CHARS = _cb.OSC52_MAX_CHARS
osc52_capability = _cb.osc52_capability
osc52_sequences = _cb.osc52_sequences


def codeblock_blocks(st):
    """把整段对话里**全部代码块**摊平成一个列表（键盘焦点遍历用）。

    每项：``{"idx", "local", "code", "number"}``；``idx`` 是消息下标，
    ``local`` 是该消息内第几块（1 起），``number`` 即显示在块首行的编号。
    只收助手消息 —— 用户消息里的围栏是用户原文，不提供块按钮。
    """
    out = []
    try:
        msgs = list(getattr(st, "msgs", ()) or ())
    except (TypeError, ValueError):
        return out
    for idx, m in enumerate(msgs):
        if str(getattr(m, "kind", "") or "") != "assistant":
            continue
        text = str(getattr(m, "text", "") or "")
        if "```" not in text:
            continue
        # 代码正文从原文围栏取，不依赖渲染/折叠状态。
        for local, (lang, code) in enumerate(_fenced_blocks(text), 1):
            out.append({"idx": idx, "local": local, "code": code,
                        "number": local, "lang": lang})
    return out


def codeblock_marker(n):
    """块首行的可聚焦编号标记（走 i18n，聚焦态靠配色区分）。"""
    return t("tui.codeblock.marker", n=int(n))


def cycle_codeblock_focus(st, step=1):
    """键盘切换代码块焦点（薄封装：块序由本层解析，状态机在 tui_codeblock）。"""
    return _cb.cycle_codeblock_focus(st, codeblock_blocks(st), step)


def focused_codeblock(st):
    """当前聚焦块（没有焦点 / 目标已消失时返回 ``None``）。"""
    return _cb.focused_codeblock(st, codeblock_blocks(st))


def copy_focused_codeblock(st, emit=None, env=None):
    """统一快捷键入口：复制当前聚焦块，返回 `copy_codeblock_text` 的结果。"""
    return _cb.copy_focused_codeblock(st, codeblock_blocks(st),
                                      emit=emit, env=env)


def copy_codeblock_text(text, emit=None, env=None,
                        chunk_chars=OSC52_CHUNK_CHARS,
                        max_chars=OSC52_MAX_CHARS):
    """复制一段代码块正文（薄封装，协议细节见 `tui_codeblock`）。"""
    return _cb.copy_codeblock_text(text, emit=emit, env=env,
                                   chunk_chars=chunk_chars,
                                   max_chars=max_chars)


def handle_codeblock_key(st, key):
    """统一快捷键适配器：命中返回 True（调用方不再往下分发）。"""
    return _cb.handle_codeblock_key(st, key, codeblock_blocks(st))


def _paint_focus_marker(line, n, w, focused=False):
    """块首行左侧画编号标记；聚焦块用实底反白，未聚焦用弱色。"""
    marker = codeblock_marker(n) + " "
    mw = _dw(marker)
    body = U.trunc(line, max(0, int(w) - mw), ellipsis="")
    if focused:
        return _p(marker, "sel.text", bg="sel", bold=True) + body
    return _p(marker, "text.faint") + body


def _hover_overlay(st, idx, lines, w, decorate=True, hot_idx=None):
    """[2026-11-01] 悬停 / 点击反馈：按帧覆盖一层底色。

    底色在 _msg_lines 里已经烘进缓存（跨帧复用），所以这里必须在缓存外
    再铺一层，不能改缓存里的行，否则高亮会粘住不褪。

    [2026-11-08 内容/装饰分层] 本函数是**装饰**层：底色 + 「复制」胶囊都会
    改动显示字符串（胶囊还会截断正文、在行尾追加标签）。复制源必须取
    `_msg_lines` 那份**内容**，因此这里提供 `decorate=False` 的出口，直接
    原样返回，不做任何覆盖——绝不靠"事后删掉胶囊文字"来还原正文。

    `hot_idx` 用于**冷点命中**：用户没先悬停、直接点在胶囊位置上时，由
    点击方指定"把哪条当成热的"，据此建立胶囊几何（`_code_pills`），不再
    依赖上一次悬停留下的 `_conv_hover`。
    """
    if not decorate:
        return lines
    want = None
    hv = getattr(st, "_conv_hover", None)
    kind = ""
    try:
        kind = str(getattr(st.msgs[int(idx)], "kind", "") or "")
    except (AttributeError, IndexError, TypeError, ValueError):
        kind = ""
    if hv is not None:
        try:
            if int(hv[0]) == idx and kind in _HOVER_BG_KINDS:
                want = "block.hover"
        except (TypeError, ValueError, IndexError):
            want = None
    fl = getattr(st, "_conv_flash", None)
    if fl is not None:
        try:
            if int(fl[0]) == idx and (time.time() - float(fl[1])) < 0.24:
                want = "block.flash"
        except (TypeError, ValueError, IndexError):
            pass
    # [L06 键盘态] 导航模式下每块首行左侧画可聚焦编号，聚焦块反白。编号画在
    # **内容行**的左侧、胶囊画在右侧，两者互不遮挡；行数不变，所以下面的
    # 胶囊几何（按行号命中）不受影响。
    _nav_blocks = None
    if kind == "assistant" and getattr(st, "_codeblock_nav", False):
        try:
            _nav_m = st.msgs[int(idx)]
        except (AttributeError, IndexError, TypeError, ValueError):
            _nav_m = None
        if _nav_m is not None:
            _nav_blocks = code_blocks_of(_nav_m, lines)
            if _nav_blocks:
                lines = list(lines)
                _fk = getattr(st, "_codeblock_focus", None)
                for _n, _blk in enumerate(_nav_blocks, 1):
                    _j = int(_blk["span"]["start"])
                    if not (0 <= _j < len(lines)):
                        continue
                    if not U.plain(lines[_j]).strip():
                        continue
                    _on = (isinstance(_fk, tuple) and len(_fk) >= 2
                           and int(_fk[0]) == int(idx) and int(_fk[1]) == _n)
                    lines[_j] = _paint_focus_marker(lines[_j], _n, w,
                                                    focused=_on)
    if want is not None:
        # [2026-11-07 修·悬停变灰] 只能叠背景，绝不能先用 U.plain() 把整行
        # ANSI 前景剥掉——那会让 Thought 的紫色、错误的红、diff 的绿全部
        # 塌成终端默认灰。_fill_bg 本身只补背景，逐段 SGR 原样保留。
        lines = [_fill_bg(x, want, w) if U.plain(x).strip() else x
                 for x in lines]
    # [2026-11-07 用户反馈「你给我的我怎么复制啊」] 悬停可复制块时，在
    # 消息右下角（末个非空行行尾）画一个胶囊「复制」按钮，点一下就复制
    # 纯正文。只在悬停时出现，不占常驻版面，也不改变块高。
    hot = False
    if hv is not None:
        try:
            hot = int(hv[0]) == idx and kind in COPY_PILL_KINDS
        except (TypeError, ValueError, IndexError):
            hot = False
    if hot_idx is not None:
        # [2026-11-08 ④ 冷点胶囊] 点击方明确指定了目标消息：不管当前有没有
        # 悬停，都按"它被悬停"来建立胶囊几何，命中不依赖上一次悬停状态。
        try:
            hot = int(hot_idx) == int(idx) and kind in COPY_PILL_KINDS
        except (TypeError, ValueError):
            hot = False
    if hot:
        label = copy_pill_label()
        clabel = code_pill_label()
        pw = _dw(label)
        cpw = _dw(clabel)
        if 0 < pw and pw + 2 <= int(w):
            lines = list(lines)
            _painted = set()
            # [2026-11-07 代码块级复制] 每个代码块在自己的首行画一枚胶囊，
            # 与消息级胶囊（末行）分行，多块同屏互不串位。
            if kind == "assistant" and cpw + 2 <= int(w):
                try:
                    _m = st.msgs[int(idx)]
                except (AttributeError, IndexError, TypeError, ValueError):
                    _m = None
                if _m is not None:
                    pills = getattr(st, "_code_pills", None)
                    if pills is None:
                        pills = []
                        st._code_pills = pills
                    for blk in (_nav_blocks or code_blocks_of(_m, lines)):
                        j = int(blk["span"]["start"])
                        if not (0 <= j < len(lines)):
                            continue
                        if not U.plain(lines[j]).strip():
                            continue
                        lines[j] = _paint_copy_pill(lines[j], clabel, cpw, w)
                        _painted.add(j)
                        pills.append({"idx": int(idx), "local": j,
                                      "code": blk["code"], "row": None})
            for j in range(len(lines) - 1, -1, -1):
                if j in _painted:
                    continue
                if U.plain(lines[j]).strip():
                    lines[j] = _paint_copy_pill(lines[j], label, pw, w)
                    break
    return lines


def conversation_lines_map(st, w, decorate=True, hot_idx=None):
    """对话渲染：返回 (显示行, 每行归属的消息下标)；点击命中和渲染共用一套行。

    `decorate=False` 得到的是**内容行**（没有悬停底色、没有复制胶囊），
    复制源必须走这一份；默认 `True` 维持渲染/命中图的原有行为。
    """
    # [2026-11-07 代码块级复制] 本次构建重新登记块级胶囊，避免命中图/整段
    # 映射反复调用 `_hover_overlay` 时把上一帧的条目越积越多。
    # [2026-11-08] 只有装饰构建才拥有 `_code_pills`；内容构建不许清空别人的
    # 几何登记。
    if decorate:
        st._code_pills = []
    out = []
    owner = []
    cache = getattr(st, "_line_cache", None)
    if cache is None:
        cache = {}
        st._line_cache = cache
    if len(cache) > max(64, len(st.msgs) * 2):
        alive = {id(m) for m in st.msgs}
        st._line_cache = cache = {k: v for k, v in cache.items() if k in alive}
    for idx, m in enumerate(st.msgs):
        # 内容（含宽度归一 + 彩色块底）由 _msg_lines 缓存提供，这里只拼行
        lines = _msg_lines(m, st, w)
        # 彩色块之间留一空行（canvas 色）分隔；同类型连续块保持紧凑。
        _bg = _MSG_BG.get(str(getattr(m, "kind", "") or ""))
        _prev_kind = (str(getattr(st.msgs[idx - 1], "kind", ""))
                      if idx > 0 else "")
        if (_bg and _prev_kind and _prev_kind != m.kind
                and not (lines and lines[0] == "")):
            lines = [""] + lines
        lines = _hover_overlay(st, idx, lines, w,
                               decorate=decorate, hot_idx=hot_idx)
        out.extend(lines)
        owner.extend([idx] * len(lines))
    tail = _streaming_line(st, w)
    out.extend(tail)
    owner.extend([None] * len(tail))
    while out and not U.plain(out[0]).strip() and not U.has_gfx_marker(out[0]):
        out.pop(0)
        owner.pop(0)
    while out and not U.plain(out[-1]).strip() and not U.has_gfx_marker(out[-1]):
        out.pop()
        owner.pop()
    return out, owner


# ══════════════════════════════════════════════════════
# [2026-10-24 性能] 视口级组装：滚动/鼠标/渲染只拼可见那几十行，
# 不再把整段对话拼成大列表（300 条含展开时整段 >1 万行，每帧/每次
# 滚轮/每次点击都重拼是卡顿主因）。
# ══════════════════════════════════════════════════════
def _conv_seq(st, w):
    """按消息产出 (下标, 缓存行, 分隔行数)；不拼接。"""
    prev_kind = ""
    for idx, m in enumerate(st.msgs):
        lines = _msg_lines(m, st, w)
        _bg = _MSG_BG.get(str(getattr(m, "kind", "") or ""))
        gap = 0
        if (_bg and prev_kind and prev_kind != m.kind
                and not (lines and lines[0] == "")):
            gap = 1
        prev_kind = str(getattr(m, "kind", "") or "")
        yield idx, lines, gap
    tail = _streaming_line(st, w)
    if tail:
        yield None, tail, 0


def conversation_bounds(st, w):
    """返回 (首非空行偏移, 末非空行偏移, 原始总行数) —— 只读缓存元数据。"""
    total = 0
    first_nb = None
    last_nb = 0
    cache = getattr(st, "_line_cache", None)
    if cache is None:
        cache = {}
        st._line_cache = cache
    prev_kind = ""
    for m in st.msgs:
        # 必须走 _msg_lines 做一次 key 校验（命中是 O(1)）：展开/改宽度后
        # 若只读旧缓存元数据，bounds 会拿旧行数，视口和命中图整体错位。
        _msg_lines(m, st, w)
        ent = cache.get(id(m)) or ()
        kind = str(getattr(m, "kind", "") or "")
        _bg = _MSG_BG.get(kind)
        gap = 0
        if ent and _bg and prev_kind and prev_kind != kind:
            lines = ent[1]
            if not (lines and lines[0] == ""):
                gap = 1
        prev_kind = kind
        if gap:
            total += 1
        if ent and len(ent) >= 6:
            n, f, l = ent[5]
            if f is not None and n:
                if first_nb is None:
                    first_nb = total + f
                last_nb = total + l
            total += n
    tail = _streaming_line(st, w)
    for ln in tail:
        if ln != "":
            if first_nb is None:
                first_nb = total
            last_nb = total + 1
        total += 1
    return (first_nb or 0), last_nb, total


def conversation_total(st, w):
    """去掉首尾空行后的总行数（滚动上限用；不拼接）。"""
    a, b, _t = conversation_bounds(st, w)
    return b - a


def conversation_view_map(st, w, top, height, decorate=True, hot_idx=None):
    """视口行 + 每行归属消息下标（top 相对去空后的内容起点）。

    `decorate=False` 返回内容行（复制源），不登记/不改写 `_code_pills`。
    """
    start, end, _total = conversation_bounds(st, w)
    lo = start + max(0, int(top))
    hi = min(end, lo + max(0, int(height)))
    out, owner = [], []
    # [2026-11-07 代码块级复制] 每次重建视口都从零开始收集胶囊落点，
    # 避免上一帧/上一条消息的坐标残留。
    if decorate:
        st._code_pills = []
    if hi <= lo:
        return out, owner
    pos = 0
    for idx, lines, gap in _conv_seq(st, w):
        seg_lo = pos
        seg_hi = pos + gap + len(lines)
        if seg_hi > lo and seg_lo < hi:
            for off in range(gap):
                p = seg_lo + off
                if lo <= p < hi:
                    out.append("")
                    owner.append(idx)
            base_i = seg_lo + gap
            # [2026-11-07] 滚动视口同样要叠悬停覆盖层，否则滚上去以后
            # 「复制」胶囊只有命中区、屏幕上看不到按钮。
            over = _hover_overlay(st, idx, lines, w,
                                  decorate=decorate, hot_idx=hot_idx)
            for i, ln in enumerate(over):
                p = base_i + i
                if lo <= p < hi:
                    out.append(ln)
                    owner.append(idx)
                    if not decorate:
                        continue
                    for _pl in st._code_pills:
                        if (_pl["idx"] == idx and _pl["local"] == i
                                and _pl.get("row") is None):
                            # 视口行号 = 已入视口的行数（1-based），不是
                            # 整段对话里的绝对位置 `p`；滚动后两者差 `lo`。
                            _pl["row"] = len(out)
        pos = seg_hi
        if pos >= hi:
            break
    return out, owner


def _conv_bottom(st, w, height, decorate=True, hot_idx=None):
    """只排版底部可见窗口（跟随态起步用）：从最后一条往前收，够 height 就停。

    返回 (视口行, 归属消息, 未缓存消息数)。长对话首次渲染不再把所有消息都
    排版一遍。

    `decorate=False` 返回**内容行**（无悬停底色 / 无复制胶囊），供复制源
    使用；此时不重置也不回填 `_code_pills`，免得把渲染层的胶囊几何冲掉。
    """
    cache = getattr(st, "_line_cache", None)
    if cache is None:
        cache = {}
        st._line_cache = cache
    blocks = []
    acc = 0
    i = len(st.msgs) - 1
    uncached = 0
    while i >= 0 and acc < height + 2:
        m = st.msgs[i]
        if id(m) not in cache:
            uncached += 1
        lines = _msg_lines(m, st, w)
        kind = str(getattr(m, "kind", "") or "")
        _bg = _MSG_BG.get(kind)
        gap = 0
        if _bg and i > 0:
            _prev = str(getattr(st.msgs[i - 1], "kind", "") or "")
            if _prev and _prev != kind and not (lines and lines[0] == ""):
                gap = 1
        blocks.append((i, gap, lines))
        acc += gap + len(lines)
        i -= 1
    flat, owner = [], []
    marks = []
    # [2026-11-07 代码块级复制] 每帧重建胶囊落点；行号在裁剪后统一回填。
    if decorate:
        st._code_pills = []
    for idx, gap, lines in reversed(blocks):
        if gap:
            flat.append("")
            owner.append(idx)
        # [2026-11-07] 跟随态也要走悬停覆盖层，否则最新消息的「复制」胶囊
        # 永远画不出来（旧版的悬停底色只在滚动视口路径生效）。
        over = _hover_overlay(st, idx, lines, w,
                              decorate=decorate, hot_idx=hot_idx)
        for i, ln in enumerate(over):
            flat.append(ln)
            owner.append(idx)
            if not decorate:
                continue
            for _pl in st._code_pills:
                if (_pl["idx"] == idx and _pl["local"] == i
                        and _pl.get("row") is None):
                    marks.append((len(flat) - 1, _pl))   # 0-based 行下标
    # 流式尾部（「正在思考…」等）永远在最底部
    _tail = _streaming_line(st, w)
    if _tail:
        flat.extend(_tail)
        owner.extend([None] * len(_tail))
    while flat and flat[-1] == "":
        flat.pop()
        owner.pop()
    # 记录从顶部裁掉的行数：顶部裁剪与超长裁剪都会让胶囊整体上移；
    # 尾部裁剪不影响上方行号，不能混进同一个差值里。
    _front = 0
    if i < 0:
        while flat and flat[0] == "":
            flat.pop(0)
            owner.pop(0)
            _front += 1
    if len(flat) > height:
        _front += len(flat) - height
        flat = flat[-height:]
        owner = owner[-height:]
    for _old, _pl in marks:
        _row = _old - _front + 1
        _pl["row"] = _row if 1 <= _row <= len(flat) else None
    if decorate:
        st._code_pills = [_pl for _pl in st._code_pills
                          if _pl.get("row") is not None]
    if len(flat) < height:
        pad = height - len(flat)
        flat = flat + [""] * pad
        owner = owner + [None] * pad
    return flat, owner, uncached


def _prefetch_conv_lines(st, w):
    """后台把还没排版的消息预排版好，滚动时直接命中缓存。

    [2026-10-24] 分片 + 短睡眠：一次性占住 GIL 会让打开命令面板这类
    操作出现「卡死」手感；弹窗打开期间也不再抢主线程。
    """
    import time as _time
    try:
        for m in list(st.msgs):
            if getattr(st, "dialog", None) or getattr(st, "popup", None):
                break
            if id(m) not in (getattr(st, "_line_cache", None) or {}):
                _msg_lines(m, st, w)
                _time.sleep(0.002)
    except Exception:                                    # noqa: BLE001
        pass
    finally:
        st._prefetching = False
        st.dirty = True


def conversation_window(st, w, height):
    """渲染用：返回 (视口行, top)；跟随/滚动逻辑与旧版一致。"""
    height = max(1, int(height))
    if getattr(st, "follow", True):
        # [2026-10-24 性能] 跟随态（默认在底部）不需要知道全局行数：
        # 从最后一条往前排版到够一屏即停；剩下的丢后台线程预排版。
        lines, _owner, uncached = _conv_bottom(st, w, height)
        if uncached > 20 and not getattr(st, "_prefetching", False):
            st._prefetching = True
            try:
                import threading
                threading.Thread(target=_prefetch_conv_lines,
                                 args=(st, w), daemon=True).start()
            except Exception:                            # noqa: BLE001
                st._prefetching = False
        return lines, 0
    start, end, _total = conversation_bounds(st, w)
    total = end - start
    max_top = max(0, total - height)
    if getattr(st, "follow", True) or total <= height:
        top = max_top
    else:
        top = max(0, min(int(getattr(st, "view_top", 0) or 0), max_top))
    st.view_top = top
    lines, _owner = conversation_view_map(st, w, top, height)
    if len(lines) < height:
        lines = lines + [""] * (height - len(lines))
    return lines, top
