"""TUI 状态行与宽度工具（[2026-10-01 P1] 从 cli/repl.py 拆出）。

纯粹搬运，行为不变。搬出来的理由：这几个函数被输入框、事件渲染、主循环
三处共用，留在一个三千多行的文件里只会互相淹没。

状态归属说明
------------
_STATUS / _LIVE_TICK / _TOOL_START / _RICH_STATE 仍**定义在 repl 模块**。
本模块一律通过 _R() 延迟取得 repl 模块对象再访问属性，好处是 repl 里
对这些全局的重新赋值（_run_turn 每轮开头 `_TOOL_START = {}`、
`_RICH_STATE = {...}`）能被本模块立刻看到。若改成把全局复制一份过来，
两边就会各看各的，运行态行会永久卡在上一轮。

禁止在本模块里新增业务逻辑，只放显示相关的读写。
"""
from ..utils import os_compat
import os
import shutil
import sys
import time
import unicodedata

from ..quiet import note as _qnote
from ..ui import C


def _RPL():
    """延迟取得 repl 模块（避免循环导入）。"""
    from . import repl
    return repl


def _live_tick():
    """在轮询空闲时刷新运行中的工具耗时（不刷屏，每秒一次）。"""
    now = time.time()
    # [2026-10-02 M5] 刷新间隔 1.0s -> 0.15s，让行尾能播放旋转帧动画。
    if now - _RPL()._LIVE_TICK["last"] < 0.15:
        return
    _RPL()._LIVE_TICK["last"] = now
    if not _RPL()._TOOL_START:
        # 清掉残留行
        if _RPL()._LIVE_TICK["line_on"]:
            print("\r\033[K", end="", flush=True)
            _RPL()._LIVE_TICK["line_on"] = False
        return
    # 取最早开始的工具
    t0 = min(_RPL()._TOOL_START.values())
    dt = now - t0
    n = len(_RPL()._TOOL_START)
    # [2026-10-02 插话体验] 用户正在打字就不刷新这一行：
    # 它是 \r 原地重绘，会把人家刚敲的字冲掉。见 win_pump_typing。
    try:
        from .inputbox import win_pump_typing
        if win_pump_typing():
            return
    except Exception as _e:
        _qnote(_e, "cli/statusbar.py:56")
    # [2026-10-02 M5] 单行旋转动画：行尾 ⠋⠙⠹… 帧随时间推进，
    # 执行完由 tool_result 处 \r\033[K 原地清掉，不新增行。
    try:
        # [2026-10-02] 改走动画能力层：帧集选风格、帧率按平台（PC 20fps
        # / Termux 12.5 / SSH 10），原来硬编码 8fps 在 PC 上发顿。
        from . import anim as _anim
        _FR = _anim.frames()
        _frame = _FR[int(now * _anim.fps()) % len(_FR)]
    except Exception:
        _frame = "·"
    print(f"\r  {C.GRAY2}{_frame} 工具运行中 {n} 个 · {dt:.1f}s{C.RESET}",
          end="", flush=True)
    _RPL()._LIVE_TICK["line_on"] = True


def _dw(s):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(s)

def _tw():
    """终端宽度（[2026-10-02] 收口到 cli/widths.term_width 单一事实源）。

    历史：这里原本自己实现一遍，rich.py 里叫 _term_width 又实现一遍，
    rich_advanced 再转发一次。三套入口导致改渲染宽度时容易用错名字。
    现在只保留转发，实现见 widths.term_width 的注释。
    """
    try:
        from . import widths as _widths
        return _widths.term_width(60)
    except Exception:
        _qnote(sys.exc_info()[1], "cli/statusbar:_tw")
        pass
    try:
        return shutil.get_terminal_size(fallback=(60, 24)).columns
    except Exception:
        return 60


_WRAP_CFG = None


def _wrap_cfg_width():
    """从 config.toml 读 [ui].wrap_width。

    [2026-10-01 新增] 换行宽度固化到配置文件，方便窄屏 / 截图对齐时
    强制统一，不用改代码。返回 None 表示走自动。
    """
    global _WRAP_CFG
    if _WRAP_CFG is None:
        _WRAP_CFG = 0
        try:
            import tomllib
            # [2026-10-16 修·路径唯一事实源] 原来读死主目录下的 config.toml ——
            # 便携布局下配置在**数据根**，于是用户设的 `ui.wrap_width` 被静默忽略
            # （换行宽度怎么调都不变）。改为问数据根，取不到才退回老路径。
            try:
                from .. import config as _cfg
                _root = _cfg.ROOT_DIR
            except Exception:                                    # noqa: BLE001
                _root = os.path.expanduser("~/.xlly_harness")
            p = os.path.join(_root, "config.toml")
            with open(p, "rb") as f:
                cfg = tomllib.load(f)
            _WRAP_CFG = int((cfg.get("ui") or {}).get("wrap_width") or 0)
        except Exception:
            _WRAP_CFG = 0
    return _WRAP_CFG or None


def _wrap_width():
    """正文软断行宽度。

    [2026-10-01] 改为可配置：
      config.toml 的 [ui].wrap_width > 0 -> 强制使用该值
      0 或缺失                          -> 自动：终端宽 - 4，限制在 [30, 72]
    """
    try:
        _forced = _wrap_cfg_width()
        if _forced:
            return max(10, int(_forced))
    except Exception as _e:
        _qnote(_e, "cli/statusbar.py:131")
    try:
        # [2026-10-02] 去掉 72 列硬上限。原来终端 120 列时正文也只断到 72，
        # 右边空掉一大块——正是用户说的「文字只占了半个屏幕」。
        # 块渲染改了宽度，正文这条链却一直卡在 72，属于漏网。
        # 现在按终端宽 - 4 断行，只在极窄屏保留 30 的下限。
        return max(30, int(_tw()) - 4)
    except Exception:
        return 42


def _status_draw(base=None, elapsed=False):
    if _RPL()._STATUS.get("suppress"):
        return
    if base is not None:
        _RPL()._STATUS["base"] = base
    text = _RPL()._STATUS.get("base", "")
    if not text:
        return
    if elapsed:
        dt = time.time() - _RPL()._STATUS.get("t0", time.time())
        text = f"{text}  {dt:.1f}s"
    # 截断到终端宽度 - 2，避免换行
    w = _tw() - 2
    if _dw(text) > w:
        while _dw(text) > w and len(text) > 3:
            text = text[:-2] + ".."
        text = text[:w]
    try:
        sys.stdout.write(f"\r\x1b[2K{C.DIM}{text}{C.RESET}")
        sys.stdout.flush()
    except Exception as _e:
        _qnote(_e, "cli/repl:109")
    _RPL()._STATUS["active"] = True


def _status_start(base):
    _RPL()._STATUS["t0"] = time.time()
    _RPL()._STATUS["base"] = base
    _status_draw(base, elapsed=True)


def _status_tick():
    # 流式输出期间绝不重绘，否则会覆盖未换行的正文
    if _RPL()._STATUS.get("suppress"):
        return
    if _RPL()._RICH_STATE.get("streaming"):
        return
    # [2026-10-02 插话体验] 用户正在打字时让开：状态行是 \r 原地重绘，
    # 会在下一帧把人家刚打的字擦掉。见 inputbox.win_pump_typing 的注释。
    try:
        from .inputbox import win_pump_typing
        if win_pump_typing():
            return
    except Exception as _e:
        _qnote(_e, "cli/statusbar.py:187")
    if _RPL()._STATUS.get("base"):
        _status_draw(elapsed=True)


def _status_pause():
    """开始输出正文/工具结果：清掉状态行并暂停重绘。"""
    _status_clear()
    _RPL()._STATUS["suppress"] = True


def _status_resume():
    """行尾自然暂停处：允许状态行重新绘制。"""
    _RPL()._STATUS["suppress"] = False


def _status_clear():
    if not _RPL()._STATUS.get("active"):
        return
    try:
        sys.stdout.write("\r\x1b[2K")
        sys.stdout.flush()
    except Exception as _e:
        _qnote(_e, "cli/repl:147")
    _RPL()._STATUS["active"] = False


def _status_stop():
    """整轮结束：撤掉状态行，不再重绘。"""
    _status_clear()
    _RPL()._STATUS["base"] = ""
    _RPL()._STATUS["suppress"] = False

def invalidate_wrap_cache():
    """[2026-10-28 空壳修] 配置里改 ui.wrap_width 后清掉进程级缓存。

    `_WRAP_CFG` 原是一次性快照：设置面板改完宽度，进程内永远读旧值，
    用户看到「改了没反应」。写配置成功后由 tui_cfg._config_set 调这里。
    """
    global _WRAP_CFG
    _WRAP_CFG = None
