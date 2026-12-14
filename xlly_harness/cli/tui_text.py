# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：文本宽度、折行、框线、样式底、chip、筛选契约。

这些是 `tui_app.py` 的最底层原语：所有消息块、对话框、侧栏、footer 都只经它们
排版。整段从 `tui_app` 下沉，依赖只有 `ui_spec`（字形/配色契约），因此是叶子模块。

口径提醒（与 `docs` 里的 CLI 输出规范一致）：
  · 圆角框 ╭╮╰╯ —— 浮层；方角框 ┌┐└┘ —— 表格；轨道 ▌ —— 正文（不是框）；
  · 所有框线一律经 `U.glyph()` 取，ASCII 模式整体降级，不允许硬写。
"""
from __future__ import annotations

import re

from . import ui_spec as U
from .widths import cluster_end


# ══════════════════════════════════════════════════════
# 低层排版
# ══════════════════════════════════════════════════════
def _dw(s):
    return U.dw(s)


#: [2026-11-09 R136.67] 序列边界不再在这里重写：统一走 ``ui_spec.seq_end`` /
#: ``match_seq``（CSI / OSC / APC / DCS / PM / SOS）。旧正则只认 CSI+OSC8，
#: 图形序列会被按可见列累加并在裁剪处切断，终端把后半截当文字打印。
#: 这里保留常量名只为兼容既有导入（tui_app 门面重导出），渲染路径不再使用。
_ANSI_SEQ_RE = re.compile(
    r"\x1b\[[0-9;?]*[A-Za-z]"
    r"|\x1b\]8;;[^\x07\x1b]*(?:\x07|\x1b\\)")


def _crop_cols(ln, width):
    """把一行裁到 width 列，保留完整的零宽序列（配色/图形不被切断）。"""
    if _dw(ln) <= width:
        return ln
    out, w, i, n = [], 0, 0, len(ln)
    while i < n:
        seq = U.match_seq(ln, i)
        if seq:
            out.append(seq)
            i += len(seq)
            continue
        ch = ln[i]
        c = _dw(ch)
        if w + c > width:
            break
        out.append(ch)
        w += c
        i += 1
    return "".join(out)


def _fit(s, cols):
    """一行裁到 cols 列并补满（背景连续，帧覆盖才干净）。"""
    s = U.trunc(s, cols) if _dw(s) > cols else s
    return s + " " * max(0, cols - _dw(s))


def _lr(left, right, cols):
    """左对齐 + 右对齐，中间用空格填满；放不下时先裁右边。"""
    lw, rw = _dw(left), _dw(right)
    if lw + rw + 1 > cols:
        right = U.trunc(right, max(0, cols - lw - 3))
        rw = _dw(right)
    return left + " " * max(1, cols - lw - rw) + right


def _center(s, cols):
    pad = max(0, (cols - _dw(s)) // 2)
    return " " * pad + s


def _wrap_plain(text, width):
    """按显示宽度折行。

    [2026-11-10 修·正文折行劈簇] 纯文本快路径原来逐码点累加：行尾只剩 1 列时
    把 ``🇨🇳`` 劈成两个落单的区域指示符、把 ``👍🏽`` 拆成基字与肤色修饰符。
    现在只有含非 ASCII 的行才按 ``widths.cluster_end`` 分组；``line.isascii()``
    为真时逐字符即逐字节，原循环一行不动——快路径不丢，正确性只在需要处付代价。

    与 ``ui_text.split_visible`` 的分工：**面板切片守宽度**（放不下给 ``?``），
    **正文折行保内容**——``''.join(parts) == 原文``（换行除外，换行本来就要拆成
    物理行）。唯一例外：单个簇本身宽过整行（``width < 2`` 且有 emoji）时独占
    一行、允许溢出——正文里把用户的字换成占位符比多占一列更糟。

    [2026-11-09 R136.67] 含零宽序列（SGR / OSC8 / 图形序列）时委托
    ``U.split_visible``，与裁剪、命中矩形共用同一套零宽判定。
    """
    width = max(1, int(width))
    raw = str(text or "")
    if "\x1b" in raw or any(0x90 <= ord(c) <= 0x9F for c in raw):
        wrapped = []
        for line in raw.split("\n"):
            wrapped.extend(U.split_visible(line, width))
        return wrapped or [""]
    out = []
    for line in raw.split("\n"):
        if line.isascii():
            cur, w = "", 0
            for ch in line:
                c = U.cw(ch)
                if w + c > width and cur:
                    out.append(cur)
                    cur, w = ch, c
                else:
                    cur += ch
                    w += c
            out.append(cur)
            continue
        cur, w, i = "", 0, 0
        while i < len(line):
            j = cluster_end(line, i)
            cluster = line[i:j]
            c = U.dw(cluster)
            if w + c > width and cur:
                out.append(cur)
                cur, w = cluster, c
            else:
                cur += cluster
                w += c
            i = j
        out.append(cur)
    return out or [""]


def _g(name):
    return U.glyph(name)


def _col_bounds(s, c0, c1):
    """按显示列（1-based，含端点）返回字符下标区间 [si, ei)。

    [2026-11-09 R136.67] 零宽序列不占列：与 ``_dw`` / ``_crop_cols`` 共用
    ``U.match_seq``。命中矩形由此得到与「无图形块」完全一致的列区间。
    """
    col = 1
    si = None
    ei = len(s)
    i, n = 0, len(s)
    while i < n:
        seq = U.match_seq(s, i)
        if seq:
            i += len(seq)
            continue
        w = U.cw(s[i]) or 1
        end = col + w - 1
        if si is None and end >= c0:
            si = i
        if col > c1:
            ei = i
            break
        col = end + 1
        i += 1
    if si is None:
        si = len(s)
    return si, ei


# ══════════════════════════════════════════════════════
# 边框规则（唯一事实源：ui_spec.GLYPHS）
# ──────────────────────────────────────────────────────
# [2026-10-21] 以前 TUI 里所有框线都是**硬写**的 Unicode（│ ╭ ╮ ╰ ╯ ├ ┤ ─），
# 不走字形表 → ASCII 终端下正文轨道降级成 `|`、框还是 `╭╮╰╯`，边框与轨道风格撕裂。
# 规则（改这里之前先看 docs 里的 CLI 输出规范）：
#   · 圆角框 ╭╮╰╯ + ─/│  —— 浮层：对话框 / toast / 卡片（临时、悬浮于内容之上）
#   · 方角框 ┌┐└┘ + ─/│/├┤┬┴┼ —— 表格数据（结构化、需要对齐列）
#   · 轨道 ▌                    —— 正文/消息左轨道（不是框）
# 所有边框一律经 U.glyph() 取，ASCII 模式自动整体降级，不允许再硬写。
# ══════════════════════════════════════════════════════

def _box_v():
    """框竖线 `│`（ASCII 模式自动降级为 `|`）。"""
    return U.glyph("vert")


def _box_h(n):
    """框横线 `─` × n。"""
    return U.glyph("horiz") * max(0, int(n))


def _box_top(n, sharp=False):
    """框顶：`╭───╮`（表格用方角 `┌───┐`）。"""
    tl = U.glyph("tbl_tl" if sharp else "top")
    tr = U.glyph("tbl_tr" if sharp else "topright")
    return tl + _box_h(n) + tr


def _box_bottom(n, sharp=False):
    """框底：`╰───╯`（表格用方角 `└───┘`）。"""
    bl = U.glyph("tbl_bl" if sharp else "bottom")
    br = U.glyph("tbl_br" if sharp else "bottomright")
    return bl + _box_h(n) + br


def _box_sep(n):
    """框内分隔线：`├───┤`。"""
    return U.glyph("tbl_l") + U.glyph("tbl_h") * max(0, int(n)) + U.glyph("tbl_r")


#: 走「浮层」版式的对话框 kind。判据：条目只有两三条、且**要看着上下文拍板**
#: （确认/二次确认/对某条消息的操作）——这类用圆角小框盖在对话中部，
#: 上下仍看得到被确认的内容。其余（列表/网格/设置）走全屏 `_dialog_lines`。
_BOX_DIALOG_KINDS = (
    "confirm_cmd",
    "confirm_delete",
    "confirm_undo",
    "confirm_compact", "rewind_action", "confirm_kill_job",
    "message",
    "choice",
)


def _is_box_kind(dlg):
    """这个对话框是不是「浮层」版式（圆角小框盖在对话上）。"""
    return bool(dlg) and str(dlg.get("kind") or "") in _BOX_DIALOG_KINDS


def _p(s, role, **kw):
    return U.style(s, role, **kw)


_FILL_SEQ_CACHE = {}


def _fill_seq(bg):
    """背景色 SGR 序列缓存（按 色名/色档/主题）。每帧几十行都要用，别重复拼。"""
    key = (bg, U.level(), U.theme_name())
    seq = _FILL_SEQ_CACHE.get(key)
    if seq is None:
        seq = U._sgr(None, bg=bg) or ""
        _FILL_SEQ_CACHE[key] = seq
    return seq


def _fit_plain(s, plain, cols):
    """已知 plain 宽度时的 _fit：省掉一次 ANSI 宽度测量（渲染热路径）。"""
    pw = U.dw(plain)
    if pw > cols:
        return U.trunc(s, cols)
    return s + " " * (cols - pw)


def _reapply_bg(text, bg):
    """只补背景色不补宽度：把片段里的 reset 后面补回外层底色。

    [2026-10-24] 弹窗覆盖后左右两侧是原行切出来的片段，切点常落在
    reset 之后 —— 不补底色就会露出终端黑底（用户看到的"背景变黑"）。
    """
    seq = _fill_seq(bg)
    s = str(text)
    if not seq:
        return s
    if not s:
        return seq
    return seq + s.replace("\x1b[0m", "\x1b[0m" + seq)


def _fill_bg(text, bg, width):
    """给整行铺一层底色（平面风格的「层次感」靠底色明度差，不画边框）。

    内层片段（用户消息底、选中行底）自己的 reset 会把背景冲回默认黑，
    所以每个 ``\\x1b[0m`` 后面都要补回外层底色，保证整行视觉连续。
    """
    seq = _fill_seq(bg)
    s = str(text)
    if seq:
        s = s.replace("\x1b[0m", "\x1b[0m" + seq)
    return (seq or "") + _fit(s, int(width)) + "\x1b[0m"


#: 弹层标题栏右下角的「Esc」按钮文字：点它 = 关掉当前弹层（与键盘 Esc 同效）。
#: [2026-10-22 用户反馈] 以前这里只是一段不可点的 "esc" 文字，鼠标点上去没反应；
#: 现在渲染成实底按钮，并由 dialog_esc_rect / popup_esc_rect 给出同一套热区。
#: 文字、宽度、热区必须共用这一份常量，否则会出现"文字在但点不到"。
ESC_CHIP_TEXT = " Esc "
ESC_CHIP_W = 5          # _dw(" Esc ") == 5，纯 ASCII 不会因全角字符漂移


def esc_chip():
    """标题栏 Esc 按钮（实底块 + 加粗，一眼看出可点）。

    [2026-11-10 胶囊拆角色] 回退 0.44 的亮橙底 + 深字，读 `sel.solid` /
    `sel.solid.text` 这对独立角色；选中行的 `sel` 不参与，保证「选中只换
    背景、前景一字节不动」不被这处按钮带偏。
    """
    return _p(ESC_CHIP_TEXT, "sel.solid.text", bg="sel.solid", bold=True)


#: 会话对话框标题行的操作按钮：(显示文字, 动作, 是否危险)。
#: 顺序即渲染顺序；窄屏从后往前丢，保证「新建」永远在。
SESSION_CHIPS = (
    ("新建", "sess_new", False),
    ("改名", "sess_rename", False),
    ("删除", "sess_del", True),
    ("分叉", "sess_fork", False),
)

#: 单个 chip 的两侧空格数（纯 ASCII 空格，宽度稳定）。
CHIP_PAD = 1


def chip_width(label):
    """chip 占用的显示列数。"""
    return U.dw(str(label)) + CHIP_PAD * 2


def dialog_chips(dlg, avail_w):
    """当前对话框在给定可用宽度下应显示哪些 chip（以及各自宽度）。

    返回 [(label, action, danger, w), ...]，已按从右到左的顺序排列
    （最右的是第一个，也就是「新建」）。
    """
    kind = str((dlg or {}).get("kind") or "")
    if kind != "sessions":
        return []
    out = []
    used = 0
    for label, act, danger in SESSION_CHIPS:
        w = chip_width(label)
        if used + w > int(avail_w):
            break
        out.append((label, act, danger, w))
        used += w
    return out


def hint_esc_parts(text):
    """把底部提示行拆成 [(文本, 是否可点的 Esc 词)]。

    [2026-10-22] 标题栏的 Esc 已是按钮，但提示行里的「Esc 取消 / Esc 关闭」还是
    纯文字。这里把那个词单独切出来高亮，点击热区见 dialog_hint_rect —— 两处必须
    用同一份切分，否则「文字高亮了却点不到」。
    """
    s = str(text or "")
    for tok in ("Esc", "esc"):
        i = s.find(tok)
        if i >= 0:
            return [(s[:i], False), (s[i:i + len(tok)], True),
                    (s[i + len(tok):], False)]
    return [(s, False)]


def _hint_esc_offset(text, max_w=None):
    """提示行里 Esc 词的显示列偏移（0-based）；没有返回 None。"""
    s = str(text or "")
    if max_w is not None:
        s = U.trunc(s, max(1, int(max_w)))
    for tok in ("Esc", "esc"):
        i = s.find(tok)
        if i >= 0:
            return U.dw(s[:i])
    return None


def _esc_span(content_w, left, extra_x=0):
    """右对齐 Esc 按钮的屏幕列区间 (x0, x1)，1-based 且两端含端点。"""
    x1 = int(extra_x) + int(left) + int(content_w)
    return x1 - ESC_CHIP_W + 1, x1


#: 带「搜索/筛选框」的对话框类型（渲染、鼠标命中、键盘过滤必须同一份）。
#: 带搜索/筛选的对话框类型：渲染搜索行、键盘输入过滤、鼠标点搜索行聚焦
#: 必须共用这一份。历史上这里有 9 种而 `_dialog_key` 接受 17 种，导致
#: modes/images/mcp/doctor/... 能输入过滤却看不到搜索框、点不到搜索行。
FILTER_KINDS = ("palette", "sessions", "models", "files", "commands",
                "histsearch", "slash", "help", "workspaces",
                "modes", "images", "mcp", "doctor", "permissions",
                "rewind", "themes", "tree", "activity", "todos", "jobs",
                "copy_message")

#: 宽屏多列菜单；滚轮按「行」滚动，其余按「条目」滚动。
GRID_KINDS = ("commands", "sessions", "models", "files", "help",
              "histsearch", "workspaces", "modes", "images",
              "permissions", "rewind", "tree", "activity", "todos", "jobs")


def dialog_is_grid(kind, cols):
    return str(kind) in GRID_KINDS and int(cols) >= 88


def _scroll_start(dlg, visible, n):
    max_start = max(0, int(n) - int(visible))
    if "scroll" in dlg:
        try:
            return max(0, min(max_start, int(dlg.get("scroll") or 0)))
        except (TypeError, ValueError):
            return 0
    sel = int(dlg.get("sel") or 0)
    return max(0, min(max_start, sel - int(visible) + 1))


#: 消息类型 → 块角色。`_msg_lines` 用它铺底、分隔判定也用它。
BLOCK_ROLES = {
    "user": "block.user",
    "assistant": "block.assistant",
    "thinking": "block.thinking",
    "tool": "block.tool",
    "result": "block.result",
    "notice": "block.notice",
    "warn": "block.warn",
    "error": "block.error",
    "meta": "block.meta",
}


# ══════════════════════════════════════════════════════
# 进度条族（两套语义**并存**，不要合并成一个函数）
# ──────────────────────────────────────────────────────
# [2026-11-10 审计 §3.10 / §6.5-C] TUI 里同时存在两种「进度」，量纲与配色
# 语义都不同，合并会把「越满越危险」带进任务进度条：
#   · `_progress_bar` —— 任务进度（done/total 步）：满格越多越好，绿=ok；
#   · `_ctx_meter`    —— 上下文窗口占用（0~100）：绿→黄→红，1/8 格精度。
# 本轮只统一「谁在主路径」：`_progress_bar` 是任务进度的唯一主实现，
# 默认宽度与侧栏/上下文条对齐成 12 格；`_ctx_bar` 改名 `_ctx_meter` 以断开
# 同名字族。`cli/panels/progress_bar.py`（组件件，仅有专属测试、无渲染调用点）
# 与 `cli/progress_bar.py`（REPL 专用）**暂不删除**，等未接线模块的处置口径
# 统一后再动——那边另有体检线在统计同一批模块。
# ══════════════════════════════════════════════════════


def _progress_bar(done, total, width=12):
    """任务/计划逐步进度条（**主实现**）：填充=ok（绿），空槽=faint。

    只画格子，**不带百分比**：调用点（`tui_panelview`）已经在条后渲染
    「完成 d/t（pct%）」，函数内再加一遍就是同一行两个百分比。
    高完成=好，所以配色不反色、满格不转 warn/error（那是 `_ctx_meter` 的语义）。
    """
    try:
        d = int(done); t = int(total)
    except (TypeError, ValueError):
        d = t = 0
    if t <= 0:
        return _p("░" * max(4, int(width)), "text.faint")
    r = max(0.0, min(1.0, d / t))
    w = max(4, int(width))
    filled = int(round(w * r))
    return _p("█" * filled, "ok") + _p("░" * max(0, w - filled), "text.faint")


def _ctx_meter(ratio, width=8):
    """上下文占用条（meter，**与 `_progress_bar` 语义并存**）：绿→黄→红，**八分之一格精度**。

    [2026-10-31 用户反馈「上下文没显示进度条」] 早先未填充段用 `░` + text.faint：
    ① 暗色下几乎看不见；② 部分 CJK 等宽字体（SimSun 等）在小字号下把
    U+2591 画成空白 —— 整条只剩左边一小块色块，看起来不像进度条。
    [同日「进度条换一种风格」] 试过 `■`/`□` 分段方格。
    [同日「进度条尽量要细分」] 最终改成**八分之一块**填充：
    `█` 满格 + `▏▎▍▌▋▊▉` 表示末格的 1/8~7/8，空槽用框线 `─`。
    一个格子能分 8 档 ⇒ 默认 12 格 = 96 档（约 1% 一档），48% 能画出
    `████▌────` 这种「半格」而不是非黑即白。ASCII 模式退化 `#`/`-`。
    """
    try:
        r = max(0.0, min(100.0, float(ratio or 0)))
    except (TypeError, ValueError):
        r = 0.0
    w = max(4, int(width))
    if U.unicode_ok():
        #: 末格的部分块（下标 = 八分之几；0/8 分别走空/满格）
        part = " ▏▎▍▌▋▊▉"
        eighths = int(round(w * 8 * r / 100.0))
        if eighths <= 0 and r > 0:
            eighths = 1                    # 有占用就至少亮 1/8 格
        eighths = max(0, min(w * 8, eighths))
        full, rem = divmod(eighths, 8)
        role = "ok" if r < 60 else ("warn" if r < 85 else "error")
        out = _p("█" * full, role)
        if rem:
            out += _p(part[rem], role)
        empty = w - full - (1 if rem else 0)
        return out + _p(U.glyph("horiz") * max(0, empty), "text.dim")
    # ASCII / 老终端：整格计数
    filled = int(round(w * r / 100.0))
    if filled <= 0 and r > 0:
        filled = 1
    filled = min(filled, w)
    role = "ok" if r < 60 else ("warn" if r < 85 else "error")
    return (_p("#" * filled, role) + _p("-" * max(0, w - filled),
                                       "text.dim"))
