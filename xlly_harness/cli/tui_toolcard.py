# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：工具卡（摘要 / 参数 / diff / 结果）。

从 `tui_app.py` 整段下沉（`_diff_rows` 到 `_tool_lines`）。这一簇只依赖
`ui_spec`（工具类别/配色）与 `tool_render`（CLI 同款结果卡），
以及 `tui_text` 的排版原语；不持有状态、不 import 任何 mixin。
"""
from __future__ import annotations

import difflib
import zlib

from ..i18n import t
from . import ui_spec as U
from . import body_render as BR
from . import tool_render as TR
from .tui_icons import icon_for
from .tui_table_gfx import table_graphics_lines
from .tui_text import _dw, _p, _wrap_plain
from .tui_sanitize import clean_external


_TOOL_ICONS = {
    "read_file": "→", "read": "→", "see_image": "→", "audio_transcribe": "→",
    "write_file": "←", "write": "←", "edit_file": "←", "edit": "←",
    "run_shell": "$", "safe_run": "$", "bash": "$", "shell": "$",
    "list_dir": "✱", "glob": "✱", "grep": "✱",
    "web_search": "◈", "web_fetch": "%",
}

#: 类别 → 图标。[2026-10-21] 原来只有上面那张 15 条的表，注册的 112 个工具里
#: **只有 7 个命中（6%）**，其余 105 个全渲染成同一个 `◇` —— 用户看到的就是
#: "调用的工具都显示同样的字符"。改成按 `ui_spec.tool_role()` 的 9 个类别取图标，
#: 新增工具自动落到它的类别上，只有真正无法归类的才走到兜底。
#: 图标归 TUI 显示层（CLI 用的是 toolstyle 里的 ASCII 标记），两者共用同一套分类。
_TOOL_ROLE_GLYPHS = {
    "tool.read": "→",      # 读文件/图片/文档
    "tool.write": "←",     # 写/改/追加
    "tool.cmd": "$",       # 本地命令
    "tool.env": "✱",       # 查环境/列目录/工具自省
    "tool.net": "◈",       # 联网
    "tool.phone": "▤",     # 手机/设备
    "tool.memory": "✦",    # 记忆/技能/RAG
    "tool.config": "⚙",    # 配置/计划/上下文
    "tool.agent": "⊕",     # 子 Agent / 团队
    "tool.render": "▦",    # 渲染/表格
}

#: 未知工具（tool_role 落到 text.dim）的兜底图标：绝不再是 `◇`
#: （用户反馈"所有工具都显示同样的字符"的根因就是 94% 工具退化成 ◇）。
#: 这里按名字哈希稳定地分派到 9 个类别图标之一 —— 未知工具之间也尽量互异，
#: 且永远不会出现一片 ◇；工具名本身始终会显示在摘要行，所以可区分。
_TOOL_FALLBACK_GLYPHS = tuple(_TOOL_ROLE_GLYPHS.values())

#: [2026-10-26] 工具图标里那些 **GBK/CP936 编不出**的字形 → ASCII 备选。
#: 工具图标是数据表字面量（不走 `U.glyph()`），GBK 终端下原样输出会让
#: 整帧某行写 stdout 抛 UnicodeEncodeError。只登记实测编不出的。
_TOOL_ICON_ASCII = {
    "◈": "*",   # U+25C8 联网
    "▤": "#",   # U+25A4 设备/手机
    "▦": "#",   # U+25A6 渲染
    "✦": "*",   # U+2726 记忆/技能
    "⚙": "&",   # U+2699 配置
    "⊕": "+",   # U+2295 子 Agent
    "✱": "*",   # U+2731 环境/列表
}

#: 折叠态最多显示几行结果：opencode 的口径是 shell 10 行、通用 3 行
_TOOL_PREVIEW_LINES = {"tool.cmd": 10}
_TOOL_PREVIEW_DEFAULT = 3
#: 折叠阈值的合法区间（设置面板与配置刷新共用，避免两处各写一套上下限）
TOOL_PREVIEW_MIN = 1
TOOL_PREVIEW_MAX = 200

#: 参数里最值得出现在摘要行的键（与 toolstyle._PRIO 同序，取第一个存在的）
_ARG_HINT_KEYS = ("path", "file", "file_path", "url", "command", "cmd",
                  "query", "pattern", "question", "goal", "task",
                  "description", "name", "key", "text")


def _diff_rows(m):
    """工具调用的代码修改 → 逐行 diff（opencode 同款：删除红、添加绿）。

    返回 [(role, text), ...]；不是写文件类工具或没有可用参数时返回 []。
    """
    name = str(getattr(m, "name", "") or "")
    a = getattr(m, "args", None) or {}
    if not isinstance(a, dict):
        return []
    rows = []
    old = a.get("old_text")
    new = a.get("new_text")
    content = a.get("content")
    if name in ("edit_file", "self_edit_file", "self_edit") \
            and isinstance(old, str) and isinstance(new, str):
        for ln in difflib.unified_diff(old.splitlines(), new.splitlines(),
                                       lineterm="", n=2):
            if ln.startswith("+++") or ln.startswith("---"):
                continue
            if ln.startswith("+"):
                rows.append(("diff.add", "+ " + ln[1:]))
            elif ln.startswith("-"):
                rows.append(("diff.del", "- " + ln[1:]))
            elif ln.startswith("@@"):
                rows.append(("info", ln))
            else:
                rows.append(("text.dim", ln))
    elif name in ("write_file", "append_file") and isinstance(content, str) and content:
        for ln in content.splitlines()[:2000]:
            rows.append(("diff.add", "+ " + ln))
    return rows


def _diff_stat(m):
    rows = _diff_rows(m)
    adds = sum(1 for r, _t in rows if r == "diff.add")
    dels = sum(1 for r, _t in rows if r == "diff.del")
    return adds, dels


def _arg_hint(args):
    """从参数里挑一个最能说明"在干什么"的值，压成一行。"""
    if not isinstance(args, dict):
        return ""
    for k in _ARG_HINT_KEYS:
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            s = v.strip().split("\n", 1)[0]
            return U.trunc(s, 60)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return "%s=%s" % (k, v)
    for k, v in args.items():
        if isinstance(v, str) and v.strip():
            return "%s=%s" % (k, U.trunc(v.strip().split("\n", 1)[0], 40))
        if isinstance(v, (int, float, bool)):
            return "%s=%s" % (k, v)
    return ""


def tool_icon(name):
    """工具名 → 图标。604 个已注册工具各有显式双字符图标（域符号+变体）。

    [2026-11-07 用户验收门槛「全特殊字符图标」] 旧实现按 10 个类别取符号，
    实测 604 个工具只有 10 种图标：`▤` 一个符号被 245 个工具共用，
    `job_status` 落到 `✱` 再被 GBK 兜底成 `*`。现在显式表见
    `tui_icons.TOOL_ICONS`；未登记工具走稳定派生（unique per name），
    并且自检会对「未显式登记」判红，禁止悄悄共用默认符号。
    """
    return _enc_icon(icon_for(name))


def _enc_icon(ch):
    """图标字符在当前输出编码下编不出时，退回该字符的 ASCII 备选。"""
    if U._encodable(ch):
        return ch
    return _TOOL_ICON_ASCII.get(ch, "?")


def tool_color_role(name, ok=True):
    """工具名 → 颜色角色。CLI 按类别上色，TUI 以前全用同一个 block.tool。"""
    if ok is False:
        return "block.error"
    role = U.tool_role(name)
    return role if role.startswith("tool.") else "block.tool"


def _fmt_wait_seconds(secs):
    """等待秒数：<10 留 1 位小数，>=10 取整（与用户截图 8.02 / 28.1 同观感）。"""
    try:
        s = float(secs or 0)
    except (TypeError, ValueError):
        s = 0.0
    if s >= 10:
        return "%d" % int(round(s))
    return ("%.1f" % s).rstrip("0").rstrip(".") or "0"


def _wait_phrase(m):
    """工具卡等待后缀的正文（`等待 8 秒（第 11 步）`），全部走 i18n key。"""
    secs = _fmt_wait_seconds(getattr(m, "wait_s", 0))
    try:
        step = int(getattr(m, "wait_step", 0) or 0)
    except (TypeError, ValueError):
        step = 0
    if step > 0:
        return t("tui.tool.waiting", seconds=secs, step=step)
    return t("tui.tool.waiting_nostep", seconds=secs)


def _preview_cap(role, st=None):
    """折叠态最多显示几行：配置优先（ui.tool_preview_lines[_cmd]），钳到 1..200。

    [2026-11-15 修·工具输出过长] 以前阈值是模块里的字面量 3 / 10，改不了；
    现在从 State（由配置刷新同步）取，缺省仍回到同一组默认值。
    """
    if role == "tool.cmd":
        v = getattr(st, "tool_preview_lines_cmd", None)
        if v is None:
            v = _TOOL_PREVIEW_LINES.get("tool.cmd", _TOOL_PREVIEW_DEFAULT)
    else:
        v = getattr(st, "tool_preview_lines", None)
        if v is None:
            v = _TOOL_PREVIEW_DEFAULT
    try:
        v = int(v)
    except (TypeError, ValueError):
        v = _TOOL_PREVIEW_LINES.get(role, _TOOL_PREVIEW_DEFAULT)
    return max(TOOL_PREVIEW_MIN, min(TOOL_PREVIEW_MAX, v))


def _fold_hint(rest, total):
    """折叠提示行：`… 还有 7 行（共 10 行）· Ctrl+O 展开`（i18n key）。"""
    return t("tui.tool.fold", rest=rest, total=total)


def _tool_summary(m):
    """把工具调用压成一行（opencode InlineToolRow 的 children）。"""
    name = str(m.name or "tool")
    args = m.args or {}
    icon = tool_icon(name)
    path = args.get("path") or args.get("file_path") or args.get("file") or ""
    cmd = args.get("command") or args.get("cmd") or ""
    query = args.get("query") or args.get("pattern") or ""
    url = args.get("url") or ""
    role = U.tool_role(name)
    if name in ("read_file", "read"):
        text = ("读取 " + str(path)) if path else "读取文件"
    elif name in ("write_file", "write", "edit_file", "edit"):
        text = ("修改 " + str(path)) if path else "写入文件"
    elif name in ("run_shell", "safe_run", "bash", "shell"):
        text = U.trunc(str(cmd), 70) if cmd else "执行命令"
    elif name in ("list_dir", "glob", "dir_tree", "browse_dir"):
        text = ("列出 " + str(path or args.get("pattern") or "")) or "列目录"
    elif name in ("grep", "code_search", "search_text"):
        text = ("搜索 " + str(query)) if query else "搜索代码"
    elif name == "web_search":
        text = "搜索 " + str(query or "")
    elif name in ("web_fetch", "web_read", "http_request"):
        text = "抓取 " + str(url or "") if url else "联网访问"
    elif name in ("ask_user", "ask_dialog", "win_ask_dialog"):
        # 提问是**给人看**的：直接把问题本身当摘要，别写成"子Agent ask_user"
        text = "等你拍板：" + U.trunc(str(args.get("question") or ""), 56)
    elif name == "approval_gate":
        text = "等待审批：" + U.trunc(
            str(args.get("question") or args.get("path")
                or args.get("command") or ""), 56)
    else:
        # [2026-10-21] 通用工具不再只显示名字：给出"类别标签 + 关键参数"，
        # 这样 100 多个没写专属分支的工具也能一眼看出在干什么。
        # 有中文类别名就只给"类别 · 参数"（"记忆 · 用户偏好中文"），
        # 没有类别名才露出工具原名（"b64_codec · aGk="），便于排查。
        _label = _ROLE_LABELS.get(role, "") if role in _LABELED_ROLES else ""
        _hint = _arg_hint(args)
        if _label and _hint:
            text = "%s · %s" % (_label, _hint)
        elif _label:
            text = "%s %s" % (_label, name)
        elif _hint:
            text = "%s · %s" % (name, _hint)
        else:
            text = name
    suffix = ""
    # [2026-11-15 修·工具刷屏] 等待中的卡只换后缀：`等待 8 秒（第 11 步）`。
    # 同一张卡每 5 秒原地刷新一次，历史里永远只有一行；结果回来 pending
    # 被清掉，这里自然回到「N 行 / 失败 / 耗时」的结果行。
    # 只在**收到第一拍心跳**（wait_s > 0）后才显示：tool_call 刚发出、还没到
    # STALL_REPORT_S 的两三秒里不该先挂一个「等待 0 秒」。
    if (getattr(m, "pending", False)
            and float(getattr(m, "wait_s", 0) or 0) > 0):
        return icon, text, " · " + _wait_phrase(m)
    if m.ok is False:
        suffix = " · 失败"
    else:
        n = m.lines_n or (str(m.preview).count("\n") + 1 if m.preview else 0)
        if n:
            suffix = " · %d 行" % n
    # 写文件类：折叠行直接给 +N/-M（opencode 的 diff 统计口径）；失败时保留"失败"
    if m.ok is not False:
        _adds, _dels = _diff_stat(m)
        if _adds or _dels:
            suffix = " · +%d/-%d" % (_adds, _dels)
    # [2026-10-21 用户反馈] 工具/命令耗时不能只在展开态出现：
    # 折叠行也要能看到真实执行时间。
    try:
        _el = float(m.elapsed or 0)
    except (TypeError, ValueError):
        _el = 0.0
    if _el >= 0.05:
        suffix += " · %.1fs" % _el
    return icon, text, suffix


#: 这些类别的中文名加在通用摘要前面读起来自然（其余类别只给"工具名 · 参数"）
_LABELED_ROLES = {"tool.cmd", "tool.read", "tool.write", "tool.net",
                  "tool.agent", "tool.memory", "tool.phone"}

#: 类别中文名（与 cli/toolstyle._ROLE_META 同义；TUI 需要"标签+工具名"的写法）
_ROLE_LABELS = {
    "tool.cmd": "执行命令", "tool.read": "读取", "tool.write": "写入",
    "tool.net": "联网", "tool.env": "查看环境", "tool.phone": "设备操作",
    "tool.memory": "记忆", "tool.config": "配置", "tool.agent": "子Agent",
    "tool.render": "渲染",
}


def _fmt_arg_value(v):
    """参数值 → (单行纯文本, 规模提示)。与 cli/toolstyle._fmt_val 同口径。"""
    extra = ""
    if isinstance(v, str):
        if "\n" in v:
            extra = "(%d 行 · %d 字符)" % (v.count("\n") + 1, len(v))
            v = v.split("\n", 1)[0].strip()
        s = v
    elif isinstance(v, (dict, list)):
        import json as _json
        s = _json.dumps(v, ensure_ascii=False)
        extra = "(%d 项)" % len(v)
    elif v is None:
        s = "null"
    elif isinstance(v, bool):
        s = "true" if v else "false"
    else:
        s = str(v)
    return s, extra


def _tool_arg_lines(m, w, skip=()):
    """展开态：参数明细（与 CLI 的 toolstyle.fmt_tool_args 同款）。

    [2026-10-21] 原来 TUI 展开后只有"结果"（diff / 输出预览），看不到"传入了什么参"，
    而 CLI 一直有 key 对齐 + 规模提示 + shell/json 语法高亮的参数块。这里补齐：
    先按显示宽度截断**纯文本**再上色（否则 ANSI 会被算进宽度，行会超宽）。
    """
    args = getattr(m, "args", None) or {}
    if not isinstance(args, dict) or not args:
        return []
    try:
        from . import syntax as _syn
    except Exception:                                        # noqa: BLE001
        _syn = None
    items = sorted(
        args.items(),
        key=lambda kv: (_ARG_HINT_KEYS.index(kv[0])
                        if kv[0] in _ARG_HINT_KEYS else len(_ARG_HINT_KEYS),
                        str(kv[0])))
    items = [(k, v) for k, v in items if k not in skip]
    if not items:
        return []
    maxk = max(len(str(k)) for k, _ in items)
    indent = "     "
    out = []
    for k, v in items[:12]:
        s, extra = _fmt_arg_value(v)
        room = max(8, int(w) - len(indent) - maxk - 2
                   - sum(U.cw(c) for c in extra))
        s = U.trunc(s, room, "...")
        if _syn is not None:
            try:
                if k in ("command", "cmd", "script", "code"):
                    s = _syn.highlight(s, "shell")
                elif isinstance(v, (dict, list)):
                    s = _syn.highlight(s, "json")
                else:
                    s = _syn.highlight_tool_args(
                        s, str(getattr(m, "name", "") or ""))
            except Exception:                                # noqa: BLE001
                pass
        out.append(indent + _p(str(k).ljust(maxk), "text.dim") + "  " + s
                   + (_p(extra, "text.dim") if extra else ""))
    if len(items) > 12:
        out.append(indent + _p("… 共 %d 个参数" % len(items), "text.dim"))
    return out


#: 这些工具产出的是「结构化结果」，TUI 不能把它们的**入参**摊成卡片明细：
#: `data_table` 的 columns/rows 就是数据本身，摊成 JSON 后用户看到的是一坨
#: 原始参数而不是表格 —— 2026-11-08 用户报的「正文表格渲染错误」正是这条。
_TABLE_TOOLS = ("data_table",)


def _table_block(m):
    """`data_table` 的工具入参 → 要画的表（headers/rows/aligns/title/footer）。

    结构转换统一走工具侧 `tools.dataviz.present`（排序 / 数值格式化 /
    `limit` / `summary` / 字段别名与工具执行、CLI 排版**同一套**），TUI 只负责
    排版，不另写一份转换 —— 否则同一 args 在 CLI 和 TUI 会显示成两张不同的表。
    取不到就返回 None，调用方退回普通工具卡（绝不静默吞掉内容）。
    """
    args = getattr(m, "args", None)
    if not isinstance(args, dict) or not args:
        return None
    try:
        from ..tools.dataviz import present      # 惰性：TUI 启动链不驮工具包
        return present(args)
    except Exception:                            # noqa: BLE001
        return None


def _table_summary(m, block):
    """表格工具的摘要行：`表格 3 行 × 4 列`（有标题就用标题）。"""
    name = str(getattr(m, "name", "") or "data_table")
    icon = tool_icon(name)
    title = block.get("title") or ""
    text = title or ("表格 %d 行 × %d 列"
                     % (len(block.get("rows") or []),
                        len(block.get("headers") or [])))
    suffix = " · 失败" if m.ok is False else ""
    try:
        _el = float(m.elapsed or 0)
    except (TypeError, ValueError):
        _el = 0.0
    if _el >= 0.05:
        suffix += " · %.1fs" % _el
    return icon, text, suffix


def _detail_lines(text, w, role, bold=False):
    """表格的标题/说明行：缩进 5（与其它工具卡正文同一条缩进），按宽折行。"""
    text = str(text or "").strip()
    if not text:
        return []
    return ["     " + _p(ln, role, bold=bold)
            for ln in (_wrap_plain(text, max(8, int(w) - 5)) or [text])]


def _table_lines(block, w, cap=None):
    """表格工具卡正文：真表格（与正文 Markdown 表格同一套 `render_table`）。

    宽度口径：`render_table` 内部按「正文轨道 + 2 列缩进」预留，而工具卡正文
    缩进 5 列（3 + 内部 2）。这里把预留的轨道宽度补回去，保证整行正好落在
    消息宽度内，不会因为多留 2 列而提前降级、也不会画出超宽行。

    ``cap`` 是终端真实列数：``render_frame`` 按 ≥40 列排版再裁剪，窄终端下
    表格必须按真实宽度排版，否则右边框会被裁掉（2026-11-09 修）。
    """
    w = min(int(w), int(cap)) if cap else int(w)
    cols = max(16, w - 3 + U.RAIL_W)
    headers = [list(block.get("headers") or [])]
    table = (headers if headers[0] else []) + list(block.get("rows") or [])
    # [2026-11-08 R1 修·标题重复] 标题已经在摘要行（`_table_summary`：有 title 就
    # 用它当 `◤← 销售报表`），这里再画一行 title 就是相邻两行重复同一串。标题只
    # 保留摘要行那一处；无 title 时摘要行退化成「表格 N 行 × M 列」，同样不需要
    # 正文标题。footer/note 不重复，仍由下面两行画。
    out = []
    # [2026-11-09] 图形化分支：默认 off（返回空列表，下面的文字表格逐字节不变）；
    # auto 只在探测到图形协议时生效，braille 强制执行。窄屏复用既有降级提示。
    out.extend(table_graphics_lines(block, cap or w))
    body = BR.render_table(table, cols, block.get("aligns") or None)
    out.extend("   " + ln for ln in body)
    out.extend(_detail_lines(block.get("note"), w, "text.dim"))
    out.extend(_detail_lines(block.get("footer"), w, "text.dim"))
    return out


def table_markdown(m):
    """`data_table` 消息 → Markdown 表格（会话导出用；取不到返回 ""）。

    与屏幕上的表格共用 `_table_block`（同一套工具侧 normalize），否则导出
    正文里只剩 `[data_table] 已渲染…` 占位串，与界面各说各话。
    """
    block = _table_block(m)
    if block is None:
        return ""
    headers = block.get("headers") or []
    if not headers:
        return ""

    def _cell(v):
        return str(v).replace("|", "\\|").replace("\n", "<br>")

    lines = []
    if block.get("title"):
        lines += ["**%s**" % block["title"], ""]
    lines.append("| " + " | ".join(_cell(h) for h in headers) + " |")
    lines.append("|" + "|".join("---" for _ in headers) + "|")
    for r in block.get("rows") or []:
        lines.append("| " + " | ".join(_cell(c) for c in r) + " |")
    if block.get("note"):
        lines += ["", "_%s_" % block["note"]]
    if block.get("footer"):
        lines += ["", block["footer"]]
    return "\n".join(lines)


def _head_lines(m, icon, text, suffix, w):
    """工具卡首行：`   → 读取 README.md · 3 行`；摘要过长折到 5 空格缩进。"""
    # [2026-10-21] 按类别上色（读/写/命令/联网…各一色），与 CLI 的 tool.<类别> 一致；
    # 原来整块只有一个 block.tool 灰色，"所有工具长一个样"就是这么来的。
    role = tool_color_role(m.name, m.ok)
    avail = max(8, w - 6)
    plain = text + suffix
    chunks = _wrap_plain(plain, avail) or [plain]
    out = ["   " + _p(icon, role) + " " + _p(chunks[0], "text")]
    for ln in chunks[1:]:
        out.append("     " + _p(ln, "text"))
    return out


def _tool_lines(m, w, expanded=False, cap=None, st=None):
    """工具行：`   → 读取 README.md · 3 行`；展开后详情缩进 5（opencode 同款）。

    ``st`` 可选：给了就按其中的 `tool_preview_lines[_cmd]` 取折叠阈值；
    不给则回到内置默认（3 / 命令 10），既有调用点行为不变。
    """
    # 表格工具走「画表格」路径：入参就是数据，展开与否都不摊 JSON
    # （2026-11-08 修：以前这里输出的是 columns/rows 的原始 JSON + 结果占位串）。
    if str(getattr(m, "name", "") or "") in _TABLE_TOOLS \
            and getattr(m, "ok", True) is not False:
        _block = _table_block(m)
        if _block is not None:
            _icon, _text, _suffix = _table_summary(m, _block)
            return (_head_lines(m, _icon, _text, _suffix, w)
                    + _table_lines(_block, w, cap=cap))
    icon, text, suffix = _tool_summary(m)
    out = _head_lines(m, icon, text, suffix, w)
    # 折叠态的 preview / diff 截断口径（`_head_lines` 内部自己算同一份可用宽）。
    avail = max(8, w - 6)
    if not expanded:
        # 折叠态也要露出**具体内容**（opencode 工具块收起时仍能看到几行输出），
        # 但不展开全部：最多 3 行 preview / 2 行 diff，剩余提示 Ctrl+O。
        dr = _diff_rows(m)
        if dr:
            adds, dels = _diff_stat(m)
            out.append("     " + _p("↳ 改动 +%d/-%d" % (adds, dels),
                                    "block.result"))
            shown = 0
            for role, txt in dr:
                if role == "info":
                    continue          # @@ 头不展示，保留正文对比
                _role = {"diff.add": "diff.add", "diff.del": "diff.del",
                         "text.dim": "block.result"}.get(role, "block.result")
                out.append("       " + _p(U.trunc(txt, max(8, avail - 7)),
                                          _role))
                shown += 1
                if shown >= 8:
                    break
            _rows_total = sum(1 for r, _t in dr if r != "info")
            if shown < _rows_total:
                out.append("       "
                           + _p(_fold_hint(_rows_total - shown, _rows_total),
                               "block.result"))
        elif getattr(m, "preview", ""):
            _lines = [ln.strip() for ln in str(m.preview).splitlines()
                      if ln.strip() and not ln.strip().startswith("@@")]
            # opencode 口径：shell 类默认 10 行、通用工具默认 3 行；
            # [2026-11-15] 阈值改为配置项（ui.tool_preview_lines[_cmd]）。
            _maxprev = _preview_cap(U.tool_role(m.name), st)
            for i, _ln in enumerate(_lines[:_maxprev]):
                out.append("     " + _p(("↳ " if i == 0 else "  ")
                                        + U.trunc(_ln, max(8, avail - 2)),
                                        "block.result"))
            if len(_lines) > _maxprev:
                out.append("     " + _p(_fold_hint(len(_lines) - _maxprev,
                                                   len(_lines)),
                                        "block.result"))
    if expanded:
        # [2026-10-21] 展开态先给"传入了什么"（参数明细），再给"返回了什么"
        # （diff / 结果正文）。原来 TUI 只显示结果，看不到入参 —— 与 CLI 的
        # fmt_tool_args 对齐后，展开一个工具块就能看清完整的一次调用。
        drows = _diff_rows(m)
        _skip = ("old_text", "new_text", "content") if drows else ()
        out.extend(_tool_arg_lines(m, w, skip=_skip))
        # 代码修改类优先渲染 diff：删除红（-）、添加绿（+）（opencode 同款）
        if drows:
            for role, raw in drows:
                for ln in _wrap_plain(raw, max(8, w - 6)):
                    out.append("     " + _p(ln, role))
            return out
        # [2026-12-08] 展开用事件 full（未被 preview 的 600 字符预算截断）；
        # 旧服务端/历史消息没有 full 时退回 preview，不改变兼容路径。
        # 只清洗新增的 full：preview 已在 _msg_lines 公共入口清洗，且直接
        # 调用本函数的旧测试/调用方依赖其原文本（含 Tab），不能二次清洗。
        _full = str(getattr(m, "full", "") or "")
        _detail = clean_external(_full) if _full else str(m.preview or "")
        if _detail:
            # 与 CLI 同款：result_lines 给带类别轨道的卡片正文（语法高亮/错误色）
            try:
                rows = TR.result_lines(
                    m.name, _detail, ok=bool(m.ok),
                    elapsed=float(m.elapsed or 0), cols=max(24, int(w) - 1))
            except Exception:                            # noqa: BLE001
                rows = []
            if rows:
                # 头部 TUI 缩进 3；CLI 正文 IND=2，补 1 空格让 │ 轨道对齐
                out.extend(" " + r for r in rows[1:])
            else:
                for raw in _detail.split("\n"):
                    for ln in _wrap_plain(raw, max(8, w - 6)):
                        out.append("     " + _p(ln, "text.dim"))
    return out
