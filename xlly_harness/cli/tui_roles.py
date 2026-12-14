# -*- coding: utf-8 -*-
"""TUI 语义颜色层：渲染代码只问「这段是什么信息」，不直接写色值。

[2026-11-07 新增·选中高亮吃掉语义色]
以前鼠标选中用 ``\\x1b[7m`` 反显，终端会把前景/背景互换：错误红、成功绿、
代码行号灰全部塌成同一种底色灰。现在选中由本层给出**只改背景**的序列，
前景原样保留；角色到颜色的映射集中在这里，可整体替换主题。

能力降级（truecolor → 256 → 16 → none）复用
``cli/tui/terminal/capabilities.py`` 的探测，不在本模块写平台判定。
``NO_COLOR`` / ``TERM=dumb`` / 非 TTY（无显式覆盖时）自动退化为无色，
无色档一律返回空串，不把裸转义漏给日志或管道。

默认主题映射到 ``ui_spec`` 既有角色，渲染字节与改动前一致；迁移调用点时
只要语义角色对应同一个 ``ui_spec`` 角色，输出就逐字节相同。
"""
from __future__ import annotations

import os
import re

from . import ui_spec as U

#: 语义角色 → 默认前景（``ui_spec`` 角色名，或 {"rgb","ansi16"}）。
#: 调用方只认左边的名字；换主题时整表替换即可。
ROLES = {
    "body": "text",
    "muted": "text.dim",
    "emphasis": "text.strong",
    "success": "ok",
    "warning": "warn",
    "error": "error",
    "path": "link",
    "command": "tool.cmd",
    "number": "code.num",
    "link": "link",
    "diff.add": "ok",
    "diff.del": "error",
    "code.lineno": "code.num",
    "code.lineno.key": "code.num.key",
    "code.sep": "code.sep",
    # ── 工具族徽标（L09 · 2026-11-10）──────────────────────
    # 徽标（``cli/tui_tool_badge.py``）只认左边的族名，不写 RGB；右边是
    # ``ui_spec`` 里已有的角色名。换主题 / 改调色板时，徽标颜色自动跟着走，
    # 不需要动映射表。
    #
    # [2026-11-10 裁决] 不再追求「19 族 19 色」。为了凑出互不相同的颜色去借
    # 语义相反的角色（git 借删除色 ``diff.del``、process 借审批色
    # ``block.approval``、package 借语言色 ``code.js``）会让读操作显示成删除色，
    # 同色只是不区分，错色是主动误导。现在只保证语义不相反，允许两族同色：
    # 字形是主键，颜色只是辅助。对比度由 19 族 × 3 主题矩阵守着（≥4.5）。
    "tool.family.read": "tool.read",        # 文件读
    "tool.family.write": "tool.write",      # 文件写
    "tool.family.dir": "link",              # 目录遍历：路径/链接语义
    "tool.family.shell": "tool.cmd",        # Shell 执行
    "tool.family.net": "tool.net",          # 网络请求
    "tool.family.pkg": "info",              # 包管理：元信息语义，不借语言色
    "tool.family.git": "magic",             # Git：中性强调色，不借删除色
    "tool.family.search": "accent",         # 检索/搜索
    "tool.family.db": "tool.memory",        # 数据库/记忆
    "tool.family.proc": "mode.build",       # 进程管理：运行语义，不借审批色
    "tool.family.ui": "tool.phone",         # 界面/交互/设备
    "tool.family.host": "tool.config",      # 主机/系统诊断
    "tool.family.security": "warn",         # 安全审计：风险提示
    "tool.family.state": "hud.val",         # 状态/进度
    "tool.family.util": "text.strong",      # 通用小工具：中性强调
    "tool.family.config": "tool.env",       # 配置/权限/环境
    "tool.family.orchestration": "tool.agent",  # 编排/协作
    "tool.family.selfheal": "ok",           # 备份/自愈
    "tool.family.other": "text.dim",        # 其它兜底：压暗
}

#: 语义背景角色 → 默认背景（``ui_spec.BG_ROLES`` 角色名，或 {"rgb","ansi16"}）。
BG_ROLES = {
    "selection": "sel",
    "canvas": "canvas",
    "sunken": "sunken",
    "surface": "surface",
    "elevated": "elevated",
}

_OFF_VALUES = ("none", "never", "off", "no", "0", "plain", "mono")
_ON_VALUES = ("always", "force", "on", "1", "yes")
_16_TERMS = ("linux", "ansi", "cons25", "cygwin", "interix")

_THEME = None
_THEME_VERSION = 0
_CACHE = {}


def default_theme():
    return {"fg": dict(ROLES), "bg": dict(BG_ROLES)}


def set_theme(theme=None):
    """整体替换主题；传 None 恢复默认。调用方无需感知色值。"""
    global _THEME, _THEME_VERSION
    if not theme:
        _THEME = None
    else:
        _THEME = {"fg": dict(theme.get("fg") or {}),
                  "bg": dict(theme.get("bg") or {})}
    _THEME_VERSION += 1
    _CACHE.clear()


def theme():
    return _THEME or default_theme()


def _truthy(env, name):
    v = str(env.get(name) or "").strip().lower()
    return v not in ("", "0", "false", "no", "off")


def _is_tty():
    import sys
    try:
        return bool(sys.stdout.isatty())
    except Exception:                                    # noqa: BLE001
        return False


def _caps(env, is_tty):
    try:
        from .tui.terminal.capabilities import detect_capabilities
        return detect_capabilities(env=env, is_tty=bool(is_tty))
    except Exception:                                    # noqa: BLE001
        return None


def resolve_level(env=None, is_tty=None, config=None):
    """解析颜色档位：truecolor / 256 / 16 / none。

    优先级：``NO_COLOR``（硬关闭）> ``XLLY_CLI_COLOR``/配置显式档位 >
    哑终端与遮挡探测 > 能力探测。显式档位在非 TTY 下也生效，便于
    CI/快照与测试固定输出；自动档在非 TTY 下必须退化为 none。
    """
    e = os.environ if env is None else env
    cfg = config or {}
    if not config and env is None:
        try:
            from .. import config as _cfg
            cfg = {"color_mode": getattr(_cfg, "TUI_COLOR_MODE", "")}
        except Exception:                                # noqa: BLE001
            cfg = {}
    if str(e.get("NO_COLOR") or "").strip() or _truthy(e, "XLLY_NO_COLOR"):
        return "none"
    want = str(e.get("XLLY_CLI_COLOR")
               or cfg.get("color_mode") or "").strip().lower()
    if want in _OFF_VALUES:
        return "none"
    if want in ("truecolor", "24bit", "24-bit"):
        return "truecolor"
    if want in ("256", "256color", "8bit"):
        return "256"
    if want in ("16", "16color", "basic"):
        return "16"
    if want in _ON_VALUES:
        is_tty = True
    tty = _is_tty() if is_tty is None else bool(is_tty)
    if str(e.get("TERM") or "").strip().lower() == "dumb" or not tty:
        return "none"
    caps = _caps(e, tty)
    if caps is not None and not caps.ansi:
        return "none"
    if str(e.get("TERM") or "").strip().lower() in _16_TERMS:
        return "16"
    if caps is not None and caps.truecolor:
        return "truecolor"
    return "256"


def level():
    return resolve_level()


def color_enabled():
    return level() != "none"


def _target(role, bg=False):
    table = theme()["bg"] if bg else theme()["fg"]
    return table.get(role)


def _rgb_params(spec, lv, bg=False):
    """自定义 RGB 主题项 → SGR 参数（按色档降级）。"""
    prefix = "48" if bg else "38"
    rgb = spec.get("rgb") if isinstance(spec, dict) else None
    ansi16 = str((spec or {}).get("ansi16") or ("47" if bg else "37"))
    try:
        r, g, b = (int(x) for x in rgb)
    except (TypeError, ValueError):
        return [ansi16]
    if lv == "truecolor":
        return [prefix, "2", str(r), str(g), str(b)]
    if lv == "256":
        return [prefix, "5", str(U._xterm((r, g, b)))]
    return [ansi16]


def _params(role, lv, bg=False):
    target = _target(role, bg)
    if target is None:
        return []
    if isinstance(target, str):
        return U.color_params(target, lv, bg=bg)
    return _rgb_params(target, lv, bg)


def seq(role, bg=False):
    """角色转义序列（带缓存）；无色档返回空串。"""
    lv = level()
    if lv == "none":
        return ""
    # [2026-11-07 修·切主题后选中底色不跟着变] 主题切换只走
    # `ui_spec.set_theme`（7 个调用点都不经过本模块），本模块的缓存版本号
    # 不会变；把当前主题名并入 key，切主题后的第一帧就会重算。
    key = (role, bool(bg), lv, _THEME_VERSION, U.theme_name())
    hit = _CACHE.get(key)
    if hit is None:
        params = _params(role, lv, bg=bg)
        hit = ("\x1b[" + ";".join(params) + "m") if params else ""
        _CACHE[key] = hit
    return hit


def _fg_seq(role):
    """前景裸序列（内部/测试用，不作公开 API）。

    [2026-11-07 私有化] 产品侧前景一律走 ``paint()``（要带 bold/dim 等属性），
    没有「只要一段裸前景序列」的调用点 —— 公开出来就会被孤儿审计判成
    D2 未接线。背景的 ``bg_seq`` 仍保持公开：``tui_frame`` 要在行中间注入
    选中底色，确实需要裸序列。
    """
    return seq(role, bg=False)


def bg_seq(role):
    return seq(role, bg=True)


def _style_params(role, lv, attrs):
    params = list(_params(role, lv))
    bg = attrs.get("bg")
    if bg:
        params += _params(bg, lv, bg=True)
    for key, code in (("bold", "1"), ("dim", "2"), ("italic", "3"),
                      ("underline", "4"), ("strike", "9")):
        if attrs.get(key):
            params.append(code)
    return params


def paint(text, role=None, **attrs):
    """按语义角色上色；默认主题下与 ``ui_spec.style`` 输出逐字节一致。"""
    target = _target(role) if role else None
    if isinstance(target, str) or role is None:
        return U.style(text, target, **attrs)
    lv = attrs.pop("lv", None) or level()
    if lv == "none":
        return str(text)
    params = _style_params(role, lv, attrs)
    if not params:
        return str(text)
    return "\x1b[" + ";".join(params) + "m" + str(text) + U._RST


def _mono_focus_text(text, own=None):
    """无色档聚焦标记：默认把条目首位空格换成字形，**宽度不变**。

    各调用点传进来的都是 ``" 标签 "`` 这种自带左右留白的片段，换掉首位空格
    后行宽与鼠标命中区都不动；万一某处没有留白，才退化为前置（可能 +1 列）。
    字形走 i18n（``focus.marker``），编码编不出时由 ``ui_spec.enc_fix`` 落到
    ASCII 备选，避免整帧写入 stdout 时抛 ``UnicodeEncodeError``。

    [2026-11-08 补修·▸▸ 双标记] ``own`` = 条目**自带**的标记（分栏左栏
    「当前分类」行本身就是 ``" ▸ 标签 "``）。带上它时改为**替换**行内那个
    标记（换成 i18n ``focus.marker.replace``），不再额外插一个——叠加会渲染
    成 ``▸▸``，读起来像渲染错位。替换只换 1 列字形，宽度与命中区仍不变。
    """
    from .tui_i18n import t as _t
    s = str(text)
    mark = U.enc_fix(_t("focus.marker"))
    if own:
        i = s.find(str(own))
        if i >= 0:
            repl = U.enc_fix(_t("focus.marker.replace"))
            # 只换 1 列字形；own 首字符若不是 1 列（异常输入），退回默认做法。
            if U.dw(str(own)[0]) == 1 and U.dw(repl) == 1:
                return s[:i] + repl + s[i + 1:]
    if s.startswith(" "):
        return mark + s[1:]
    if s.endswith(" "):
        return mark + s[:-1]
    return mark + s


def focus(text, role=None, bold=False, own=None):
    """聚焦 / 悬停 / 当前项的唯一渲染出口：**只改背景，前景一字节不动**。

    [2026-11-08 第四次投诉 · R136.30] 旧实现固定
    ``U.style(text, "sel.text", bg="sel", bold=True)``：条目一被聚焦，前景
    就被换成 ``sel.text``。用户从 2026-11-07 起定死的判据是「文字颜色选中
    和不选中要一样，只有背景变」，但按钮走聚焦路径、正文选中走的是另一条
    路径 —— 上一轮只修了后者。这里的契约：

    * 纯文本条目传 ``role``（未聚焦态的前景角色，可传多个用于取亮度）；
    * 已上色文本直接传入 —— 本函数只叠背景，内部每个 ``\\x1b[0m`` 后补回
      同一背景，前景 SGR 与属性**一个字节都不改**；
    * 底色由 ``ui_spec.focus_bg_params`` 按原前景亮度挑（亮→深底、暗→浅底），
      并排除同色号 / 同 RGB 候选，保证「前景+背景」不会消失；
    * ``bold`` 只用于纯文本条目，且必须与未聚焦态取值一致（否则字节不同）；
    * 无色档（none）仍走 ``_mono_focus_text``，不新增任何 SGR（R136.23）。
    """
    lv = U.level()
    if lv == "none":
        return _mono_focus_text(text, own=own)
    s = str(text)
    specs = _named_specs(role) if role else []
    if not specs:
        specs = _fg_specs_from_text(s)
    if not specs:
        hit = U.role_spec("text")
        specs = [hit] if hit else []
    bgp = U.focus_bg_params(specs, lv)
    if not bgp:
        return s
    bg_seq = "\x1b[" + ";".join(bgp) + "m"
    if "\x1b[" in s:
        # [2026-11-10 R136.99] 源行自带底色时，前置 bg_seq 会被行内首段 SGR
        # 里的 ``48;2;…`` / ``48;5;…`` 立刻覆盖，导致「聚焦了但没反应」。
        # 在每条设置背景的 SGR 之后补一次聚焦底，前景一个字节不动。
        out, pos = [], 0
        for m in _SGR_RE.finditer(s):
            out.append(s[pos:m.end()])
            if _sgr_sets_bg(m.group(1)):
                out.append(bg_seq)
            pos = m.end()
        out.append(s[pos:])
        body = "".join(out)
        return bg_seq + body.replace(U._RST, U._RST + bg_seq)
    fgp = list(_role_fg_params(
        role[0] if isinstance(role, (list, tuple)) else (role or "body"), lv))
    params = fgp + bgp + (["1"] if bold else [])
    if not params:
        return s
    return "\x1b[" + ";".join(params) + "m" + s + U._RST


def _role_fg_params(role, lv):
    """角色前景参数：自定义主题走本模块，ui_spec 角色名直接问 ui_spec。"""
    target = _target(role)
    if isinstance(target, str):
        return U.color_params(target, lv)
    if isinstance(target, dict):
        return _rgb_params(target, lv)
    return U.color_params(role, lv)


_SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")


def _sgr_sets_bg(params):
    """该 SGR 参数串是否设置背景（含 ``49`` 恢复默认底）。"""
    for part in str(params).split(";"):
        if not part:
            continue
        try:
            n = int(part)
        except ValueError:
            continue
        if n in (48, 49) or 40 <= n <= 47 or 100 <= n <= 107:
            return True
    return False


_ANSI16_FG = {30 + i: i for i in range(8)}
_ANSI16_FG.update({90 + i: 8 + i for i in range(8)})


def _named_specs(role, lv=None):
    """显式角色 → ``[(rgb, ansi16)]``（主题覆盖已叠加）。"""
    names = role if isinstance(role, (list, tuple)) else (role,)
    out = []
    for r in names:
        target = _target(r)
        if isinstance(target, str):
            spec = U.role_spec(target, lv)
        elif isinstance(target, dict):
            spec = (tuple(target.get("rgb") or ()),
                    str(target.get("ansi16") or ""))
        else:
            spec = U.role_spec(r, lv) if isinstance(r, str) else None
        if spec and len(spec[0]) == 3:
            out.append(spec)
    return out


def _fg_specs_from_text(text):
    """从已上色的行里扫出所有前景色（聚焦只叠背景，但挑底色要知道原色）。"""
    out = []
    for m in _SGR_RE.finditer(str(text)):
        p = [x for x in m.group(1).split(";") if x]
        i = 0
        while i < len(p):
            try:
                if p[i] == "38" and p[i + 1] == "2":
                    out.append((tuple(int(x) for x in p[i + 2:i + 5]), ""))
                    i += 5
                    continue
                if p[i] == "38" and p[i + 1] == "5":
                    n = int(p[i + 2])
                    out.append((U._xterm_rgb(n), ""))
                    i += 3
                    continue
                v = int(p[i])
            except (ValueError, IndexError):
                i += 1
                continue
            if v in _ANSI16_FG:
                out.append((U._xterm_rgb(_ANSI16_FG[v]), str(v)))
            i += 1
    return out

