"""终端/终端仿真器能力探测（纯函数、可注入环境，便于测试）。

探测只读环境变量与平台名，不发起阻塞式终端查询；显式覆盖优先。
"""
from __future__ import annotations

import os
from typing import Mapping

from .base import TerminalCapabilities


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def _truthy(env: Mapping[str, str], name: str) -> bool:
    v = str(env.get(name) or "").strip().lower()
    return v not in ("", "0", "false", "no", "off")


def detect_profile(env: Mapping[str, str] | None = None,
                   platform_key: str | None = None) -> str:
    e = _env(env)
    term = str(e.get("TERM") or "").strip().lower()
    program = str(e.get("TERM_PROGRAM") or "").strip().lower()
    prefix = str(e.get("PREFIX") or "")
    if str(e.get("XLLY_TUI_BACKEND") or "").lower() == "dumb":
        return "dumb"
    if term == "dumb":
        return "dumb"
    if str(e.get("TERMUX_VERSION") or "") or "com.termux" in prefix \
            or str(e.get("ANDROID_ROOT") or ""):
        return "termux"
    if e.get("WT_SESSION"):
        return "wt"
    if program in ("iterm.app", "iterm2") or e.get("ITERM_SESSION_ID"):
        return "iterm2"
    if e.get("KITTY_WINDOW_ID"):
        return "kitty"
    if e.get("WEZTERM_PANE") or program == "wezterm":
        return "wezterm"
    if e.get("ALACRITTY_WINDOW_ID") or program == "alacritty":
        return "alacritty"
    if e.get("TMUX"):
        return "tmux"
    if term.startswith("screen") or "screen" in term:
        return "screen"
    if e.get("SSH_CONNECTION") or e.get("SSH_TTY"):
        return "ssh"
    if e.get("WSL_DISTRO_NAME"):
        return "wsl"
    if program == "vscode":
        return "vscode"
    if "mintty" in term:
        return "mintty"
    if not platform_key:
        try:
            from ....platforms import detect_platform_key
            platform_key = detect_platform_key()
        except Exception:  # noqa: BLE001
            platform_key = "linux"
    if platform_key == "win":
        return "conhost"
    if platform_key == "macos":
        return "macos"
    if platform_key == "termux":
        return "termux"
    return "linux"


_BACKENDS = ("auto", "legacy", "windows-vt", "windows-msvcrt", "posix",
             "termux", "dumb")


def resolve_backend(env: Mapping[str, str] | None = None,
                    profile: str = "unknown",
                    platform_key: str | None = None,
                    config: Mapping | None = None) -> str:
    e = _env(env)
    if not platform_key:
        try:
            from ....platforms import detect_platform_key
            platform_key = detect_platform_key()
        except Exception:  # noqa: BLE001
            platform_key = "linux"
    want = str(e.get("XLLY_TUI_BACKEND")
               or (config or {}).get("backend") or "").strip().lower()
    if want in _BACKENDS and want != "auto":
        return want
    if profile == "dumb":
        return "dumb"
    if platform_key == "win":
        return "windows-vt"
    if platform_key == "termux" or profile == "termux":
        return "termux"
    if not platform_key:
        try:
            from ....platforms import detect_platform_key
            platform_key = detect_platform_key()
        except Exception:  # noqa: BLE001
            platform_key = "linux"
    if platform_key == "win":
        return "windows-vt"
    if platform_key == "termux":
        return "termux"
    return "posix"


def _derive_profile_capabilities(e: Mapping[str, str], profile: str,
                                 platform_key: str | None) -> dict:
    """按 profile 推导各项能力（仅依赖 profile 与平台）。"""
    modern = profile in ("wt", "kitty", "wezterm", "alacritty", "vscode",
                         "iterm2")
    ansi = True
    colorterm = str(e.get("COLORTERM") or "").strip().lower()
    term = str(e.get("TERM") or "").strip().lower()
    truecolor = (colorterm in ("truecolor", "24bit")
                 or platform_key == "win" or modern)
    if e.get("NO_COLOR") or _truthy(e, "XLLY_NO_COLOR"):
        truecolor = False
    if str(e.get("XLLY_CLI_COLOR") or "").strip().lower() in (
            "none", "never", "off", "no", "0", "plain", "mono"):
        truecolor = False
    unicode = not _truthy(e, "XLLY_CLI_ASCII")
    mouse = profile not in ("mintty",)
    mouse_hover = profile in ("wt", "kitty", "wezterm", "alacritty", "vscode")
    # [2026-11-07 用户反馈·Windows 多行粘贴第一行就发] 原先把 conhost 排除在
    # bracketed paste 之外，但 Windows Terminal 被包装启动时 WT_SESSION 会丢，
    # profile 就落到 conhost -> paste=0 -> 终端不发 ESC[200~ 标记 -> 粘贴的 \r
    # 被当 Enter，第一行立刻提交。conhost（Win10 1511+）本身支持 DEC 2004，
    # 而真正不支持的老后端由 _apply_backend_downgrade 的 windows-msvcrt 分支
    # 单独关掉，所以这里把 conhost 一并放开。
    bracketed = profile in ("wt", "kitty", "wezterm", "alacritty", "vscode",
                            "iterm2", "tmux", "ssh", "wsl", "termux",
                            "conhost")
    focus = profile in ("wt", "kitty", "wezterm", "alacritty", "vscode",
                        "iterm2")
    resize = True
    osc52 = profile not in ("conhost", "mintty", "windows-msvcrt")
    notifications = profile in ("wt", "kitty", "wezterm", "iterm2",
                                "vscode", "termux")
    sync = profile in ("kitty", "wezterm")
    hyperlinks = profile not in ("conhost", "mintty", "termux")
    image = ""
    if profile in ("kitty", "wezterm"):
        image = "kitty"
    elif profile == "iterm2":
        image = "iterm2"
    return {
        "ansi": ansi, "truecolor": truecolor, "unicode": unicode,
        "mouse": mouse, "mouse_hover": mouse_hover, "bracketed": bracketed,
        "focus": focus, "resize": resize, "osc52": osc52,
        "notifications": notifications, "sync": sync,
        "hyperlinks": hyperlinks, "image": image, "term": term,
    }


def _apply_backend_downgrade(caps: dict, backend: str, notes: list) -> None:
    """显式后端保守降级。"""
    if backend == "windows-msvcrt":
        caps["mouse"] = caps["mouse_hover"] = caps["bracketed"] = \
            caps["focus"] = caps["osc52"] = False
        caps["notifications"] = False
        notes.append("msvcrt 回退：无鼠标/无 bracketed paste")


def _apply_config_overrides(caps: dict, cfg: Mapping, notes: list) -> None:
    """配置文件覆盖（低于环境变量）。"""
    m = str(cfg.get("mouse") or "").strip().lower()
    if m in ("off", "0", "no", "false"):
        caps["mouse"] = caps["mouse_hover"] = False
        notes.append("[tui] mouse=off")
    elif m == "click":
        caps["mouse_hover"] = False
        notes.append("[tui] mouse=click")
    elif m == "hover":
        caps["mouse"] = caps["mouse_hover"] = True
        notes.append("[tui] mouse=hover")
    p = str(cfg.get("paste") or "").strip().lower()
    if p == "raw":
        caps["bracketed"] = False
        notes.append("[tui] paste=raw")
    elif p == "bracketed":
        caps["bracketed"] = True
        notes.append("[tui] paste=bracketed")
    o = str(cfg.get("osc52") or "").strip().lower()
    if o in ("on", "1", "yes", "true"):
        caps["osc52"] = True
        notes.append("[tui] osc52=on")
    elif o in ("off", "0", "no", "false"):
        caps["osc52"] = False
        notes.append("[tui] osc52=off")
    if str(cfg.get("notify") or "").strip().lower() in ("off", "0", "no", "false"):
        caps["notifications"] = False
        notes.append("[tui] notify=off")


def _apply_env_overrides(caps: dict, e: Mapping[str, str], notes: list) -> None:
    """显式能力覆盖（环境变量优先级最高）。"""
    m = str(e.get("XLLY_TUI_MOUSE") or "").strip().lower()
    if m in ("off", "0", "no", "false"):
        caps["mouse"] = caps["mouse_hover"] = False
        notes.append("XLLY_TUI_MOUSE=off")
    elif m == "click":
        caps["mouse_hover"] = False
        notes.append("XLLY_TUI_MOUSE=click")
    elif m == "hover":
        caps["mouse"] = caps["mouse_hover"] = True
        notes.append("XLLY_TUI_MOUSE=hover")
    elif m not in ("", "auto"):
        notes.append("XLLY_TUI_MOUSE=%s 无法识别，按 auto" % m)
    p = str(e.get("XLLY_TUI_PASTE") or "").strip().lower()
    if p == "raw":
        caps["bracketed"] = False
        notes.append("XLLY_TUI_PASTE=raw")
    elif p == "bracketed":
        caps["bracketed"] = True
        notes.append("XLLY_TUI_PASTE=bracketed")
    elif p not in ("", "auto"):
        notes.append("XLLY_TUI_PASTE=%s 无法识别，按 auto" % p)
    o = str(e.get("XLLY_TUI_OSC52") or "").strip().lower()
    if o in ("on", "1", "yes", "true"):
        caps["osc52"] = True
        notes.append("XLLY_TUI_OSC52=on")
    elif o in ("off", "0", "no", "false"):
        caps["osc52"] = False
        notes.append("XLLY_TUI_OSC52=off")


def detect_capabilities(env: Mapping[str, str] | None = None,
                        platform_key: str | None = None,
                        is_tty: bool = True,
                        config: Mapping | None = None) -> TerminalCapabilities:
    e = _env(env)
    cfg = config or {}
    profile = detect_profile(e, platform_key)
    backend = resolve_backend(e, profile, platform_key, config)
    notes = []
    if not is_tty:
        profile, backend = "dumb", "dumb"
    dumb = (profile == "dumb" or not is_tty or backend == "dumb")
    if dumb:
        return TerminalCapabilities(
            ansi=False, truecolor=False, unicode=True, mouse=False,
            mouse_hover=False, bracketed_paste=False, focus_events=False,
            resize=False, osc52=False, notifications=False,
            alt_screen=False, sync_output=False, hyperlinks=False,
            image_protocol="", keyboard_enhanced=False,
            profile=profile, backend=backend,
            notes=("dumb/non-tty：安全降级",))

    caps = _derive_profile_capabilities(e, profile, platform_key)
    _apply_backend_downgrade(caps, backend, notes)
    _apply_config_overrides(caps, cfg, notes)
    _apply_env_overrides(caps, e, notes)
    if caps["term"] == "dumb":
        notes.append("TERM=dumb")
    return TerminalCapabilities(
        ansi=caps["ansi"], truecolor=caps["truecolor"],
        unicode=caps["unicode"], mouse=caps["mouse"],
        mouse_hover=caps["mouse_hover"], bracketed_paste=caps["bracketed"],
        focus_events=caps["focus"], resize=caps["resize"],
        osc52=caps["osc52"], notifications=caps["notifications"],
        alt_screen=True, sync_output=caps["sync"],
        hyperlinks=caps["hyperlinks"], image_protocol=caps["image"],
        keyboard_enhanced=profile in ("kitty", "wezterm"),
        profile=profile, backend=backend, notes=tuple(notes))


def terminal_summary(caps: TerminalCapabilities) -> str:
    items = [
        "backend=%s" % caps.backend,
        "profile=%s" % caps.profile,
        "ansi=%s" % int(caps.ansi),
        "mouse=%s/%s" % (int(caps.mouse), int(caps.mouse_hover)),
        "paste=%s" % int(caps.bracketed_paste),
        "osc52=%s" % int(caps.osc52),
        "notify=%s" % int(caps.notifications),
    ]
    return " · ".join(items)
