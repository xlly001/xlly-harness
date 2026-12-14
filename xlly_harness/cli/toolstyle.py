"""工具调用显示样式：类别 -> 标记/中文标签 + 参数明细格式化（颜色在 ui_spec）。

[2026-09-29] 用户反馈：工具调用输出太素，一行灰字看不出在干什么。
这里集中定义「工具 -> 标记/中文标签」映射和参数明细格式化（颜色在 ui_spec.tool_role），
由 cli/repl.py 在 tool_call / tool_result 事件里调用，避免逻辑散落。
"""
from __future__ import annotations

from ..ui import C

# 顺序敏感：先匹配到的胜出，所以"写入修改"要排在"配置调度"前面，
# 否则 self_write_file / self_edit_file 会被 self_ 前缀吃掉。
# [CLI 输出规范 v1] 分类与颜色的唯一事实源在 cli/ui_spec.py::tool_role；
# 本表只负责「标记 + 中文标签」这些文案。改分类请改 ui_spec，别在这里另起一套。
_ROLE_META = {
    "tool.cmd":    ("$", "执行命令"),
    "tool.read":   (">", "读取文件"),
    "tool.write":  ("<", "写入修改"),
    "tool.net":    ("@", "联网访问"),
    "tool.env":    ("?", "查看环境"),
    "tool.phone":  ("!", "手机操作"),
    "tool.memory": ("~", "记忆技能"),
    "tool.config": ("#", "配置调度"),
    "tool.agent":  ("+", "子Agent"),
    "tool.render": ("=", "渲染输出"),
}


def tool_style(name):
    """返回 (颜色串, 标记, 中文标签)。

    颜色 = `ui_spec` 的 `tool.<类别>` 角色（跟随色深档位/无色降级）；
    标记与标签查本模块的 `_ROLE_META`。查不到归到次要灰。
    """
    from . import ui_spec as _U
    role = _U.tool_role(name)
    mark, label = _ROLE_META.get(role, ("*", "调用工具"))
    color = _U.fg(role) or C.GRAY2
    return color, mark, label

# 参数展示优先级：越靠前越重要，同优先级保持原顺序
_PRIO = ("path", "file", "url", "command", "cmd", "query", "pattern",
         "name", "key", "text", "content", "old_text", "new_text",
         "code", "value", "limit", "keep")




def _fmt_val(v, maxw=76):
    """把单个参数值压成一行：多行只留首行，过长截断，并给出规模提示。"""
    extra = ""
    if isinstance(v, str):
        if "\n" in v:
            nl = v.count("\n") + 1
            first = v.split("\n", 1)[0].strip()
            extra = f"({nl} 行 · {len(v)} 字符)"
            v = first
        s = v
        from .widths import dw as _dwv, trunc as _trv   # [2026-10-04] 按显示宽度
        if _dwv(s) > maxw:
            s = _trv(s, maxw, "...")
    elif isinstance(v, (dict, list)):
        import json as _json
        s = _json.dumps(v, ensure_ascii=False)
        from .widths import dw as _dwv, trunc as _trv   # [2026-10-04] 按显示宽度
        if _dwv(s) > maxw:
            s = _trv(s, maxw, "...")
            extra = f"({len(v)} 项)"
    elif v is None:
        s = "null"
    else:
        s = str(v)
    return s, extra


def fmt_tool_args(args, value_color, indent="      ", maxw=76):
    """把参数字典格式化成多行明细，关键参数排前面，键对齐。"""
    if not isinstance(args, dict) or not args:
        return []
    items = sorted(args.items(),
                   key=lambda kv: _PRIO.index(kv[0]) if kv[0] in _PRIO else len(_PRIO))
    width = max(len(str(k)) for k, _ in items)
    out = []
    for k, v in items:
        s, extra = _fmt_val(v, maxw)
        pad = " " * (width - len(str(k)))
        tail = f" {C.GRAY}{extra}{C.RESET}" if extra else ""
        # [2026-10-01 G] 值按内容上色：command/script 走 shell，dict/list
        # 走 json；其余短值保留原分类色，避免整行被高亮淹掉。
        _vs = s
        try:
            from . import syntax as _syn
            if k in ("command", "cmd", "script", "code"):
                _vs = _syn.highlight(s, "shell")
            elif isinstance(v, (dict, list)):
                _vs = _syn.highlight(s, "json")
            elif isinstance(v, str) and _syn.detect_lang(s) == "json":
                _vs = _syn.highlight(s, "json")
        except Exception:
            _vs = s
        out.append(f"{indent}{C.GRAY2}{k}{pad}{C.RESET}  "
                   f"{value_color}{_vs}{C.RESET}{tail}")
    return out


def claude_style() -> bool:
    """当前是否走 Claude 紧凑风格（一行 ● name(args)）。

    [CLI 输出规范 v1.1] 该函数在删除旧 fmt_tool_line 时被连带删掉过，
    而 turn_render 用 getattr(..., lambda: False) 兜底 —— 结果默认静默退回
    classic 多行样式，属「不报错只是变了」的故障。这里补回并有单测。
    """
    import os as _os
    return (_os.environ.get("XLLY_STYLE") or "claude").strip().lower() != "classic"



def result_prefix() -> str:
    """结果行前缀：Claude 用 ⎿。非 UTF-8 终端退回 ASCII。"""
    try:
        from . import anim as _a
        return "\u23bf" if _a.unicode_ok() else "->"
    except Exception:
        return "\u23bf"
