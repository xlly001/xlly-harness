

def _rlw(s):
    """[2026-09-29] readline 提示符 ANSI 包裹：不包裹会算错宽度导致重绘覆盖。
    与 cli/repl.py 的 _rl_prompt 同源，独立实现避免循环导入。"""
    import re as _re
    return _re.sub(r"\x1b\[[0-9;]*m",
                   lambda m: chr(1) + m.group(0) + chr(2), s)


class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"

    # 256 色（更细腻）
    GRAY     = "\033[38;5;244m"   # 思考
    GRAY2    = "\033[38;5;245m"   # 参数/次要
    GRAY3    = "\033[38;5;250m"   # 结果预览
    PURPLE   = "\033[38;5;141m"   # 步骤/计划
    PINK     = "\033[38;5;213m"   # 意图
    BLUE2    = "\033[38;5;117m"   # 工具名
    GREEN2   = "\033[38;5;114m"   # 成功
    RED2     = "\033[38;5;203m"   # 失败
    ORANGE   = "\033[38;5;215m"   # 警告
    WHITE    = "\033[97m"


def print_paged(text, pager_lines=25, pager=True):
    lines = text.splitlines()
    if not pager or len(lines) <= pager_lines:
        print(text)
        return
    pages = (len(lines) + pager_lines - 1) // pager_lines
    for p in range(pages):
        print("\n".join(lines[p * pager_lines:(p + 1) * pager_lines]))
        if p < pages - 1:
            try:
                ans = input(_rlw(f"{C.DIM}-- {p+1}/{pages} --{C.RESET} ")).strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                return
            if ans == "q":
                print(f"{C.DIM}(停止){C.RESET}")
                return


# ── 颜色能力检测 ─────────────────────────────
import os as _os
import re as _re
import sys as _sys
from .quiet import note as _qnote

ANSI_RE = _re.compile(r"\033\[[0-9;]*[A-Za-z]")


def color_enabled():
    """终端是否支持/愿意显示 ANSI 颜色。

    [CLI 输出规范 v1] 能力判定收敛到 cli/ui_spec（XLLY_CLI_COLOR 档位/
    NO_COLOR/TERM/TTY 的优先级只在一个地方实现）；这里保留旧逻辑作兜底，
    避免 ui.py 在 ui_spec 不可用时（极端导入顺序）直接炸。
    """
    try:
        from .cli.ui_spec import enabled as _enabled
        return bool(_enabled())
    except Exception:
        pass
    if _os.environ.get("XLLY_FORCE_COLOR"):
        return True
    if _os.environ.get("NO_COLOR"):
        return False
    if _os.environ.get("XLLY_NO_COLOR"):
        return False
    # [2026-10-02 修正] 同 color.py：Windows 开了 VT 就支持 ANSI，
    # 不能因为 TERM 为空就砍掉颜色。
    if _os.environ.get("TERM", "") == "dumb" or _os.environ.get("NO_COLOR"):
        return False
    try:
        if not _sys.stdout.isatty():
            return False
    except Exception as _e:
        _qnote(_e, "ui:75")
    return True


def strip_ansi(text):
    """去掉所有 ANSI 转义，便于复制、写文件、重定向。"""
    if not text:
        return text
    return ANSI_RE.sub("", text)


_COLOR_OK = color_enabled()

if not _COLOR_OK:
    for _k, _v in list(vars(C).items()):
        if _k.isupper() and isinstance(_v, str):
            setattr(C, _k, "")
    del _k, _v


# ── 真彩升级（[2026-09-29 三次升级]）────────────────────────
# 终端支持 24bit 时，把语义色整体替换为更鲜艳的真彩版本。
# 好处：所有 `C.RED` / `C.PINK` 之类的引用点零改动即生效。
# 不支持真彩则保持原 256 色，颜色能力全关时前面已清空，这里直接跳过。
def _upgrade_truecolor():
    """把 C 的语义色就地升级为真彩（不可用时静默跳过）。"""
    if not _COLOR_OK:
        return
    try:
        from .cli.color import truecolor, fg
        if not truecolor():
            return
    except Exception:
        return
    mapping = {
        # 基础色：比 8/256 色更干净，不刺眼
        "RED":     (255, 92, 92),
        "GREEN":   (86, 220, 130),
        "YELLOW":  (255, 200, 80),
        "BLUE":    (110, 162, 255),
        "MAGENTA": (230, 120, 240),
        "CYAN":    (92, 215, 238),
        # 256 色语义槽：真彩下重新调饱和
        "GRAY":    (168, 176, 190),   # 思考
        "GRAY2":   (150, 158, 172),   # 参数/次要
        "GRAY3":   (205, 212, 224),   # 结果预览
        "PURPLE":  (178, 150, 255),   # 步骤/计划
        "PINK":    (255, 138, 205),   # 意图
        "BLUE2":   (118, 190, 255),   # 工具名
        "GREEN2":  (110, 226, 150),   # 成功
        "RED2":    (255, 120, 120),   # 失败
        "ORANGE":  (255, 176, 92),    # 警告
    }
    for _key, _rgb in mapping.items():
        try:
            _s = fg(_rgb)
            if _s and hasattr(C, _key):
                setattr(C, _key, _s)
        except Exception:
            _qnote(_sys.exc_info()[1], "ui:135")
            pass


_upgrade_truecolor()
