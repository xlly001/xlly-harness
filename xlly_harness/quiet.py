"""静默异常的可观测化。

背景：全项目有 300+ 处 `except Exception: pass`。这类写法把编程错误
（NameError、AttributeError 等）吞成「功能静默缺失」，表现为某个功能
一直不工作但又不报错，极难排查——本项目已多次踩坑（cfgmod 未定义、
额度条调用不存在的函数）。

策略：行为仍是「吞掉异常」（不改变流程语义），但把它变得可审计。
[2026-09-29] 全项目 171 处裸 except-pass 已接入 note()（标签形如
"cli/repl:147"）。默认完全静默，只有设置环境变量
    XLLY_DEBUG=1
时才把异常写入**数据根**下的 `logs/swallowed.log`
（U 盘/便携布局里就是 `<XLLY_DATA>/logs/swallowed.log`；真实路径问 `log_path()`）。
[2026-10-16 修] 这段原来写的是 `~/.xlly_harness/logs/…` —— 与实现不符，
医生（health）也照抄了这个错路径，用户去 `~` 找只会以为审计坏了。

用法：
    from ..quiet import note
    try:
        ...
    except Exception as e:
        note(e, "load_balance")

也提供上下文管理器形式：
    from ..quiet import swallow
    with swallow("render_footer"):
        ...
"""
import os
import sys
import threading
from datetime import datetime

_LOCK = threading.Lock()


def _enabled():
    v = os.environ.get("XLLY_DEBUG", "")
    return v not in ("", "0", "false", "False")


def _log_path():
    try:
        from . import config
        root = config.ROOT_DIR
    except Exception:
        root = os.path.expanduser("~/.xlly_harness")
    return os.path.join(root, "logs", "swallowed.log")


def log_path():
    """留痕日志的**真实**路径（对外单一事实源）。

    [2026-10-16 加·修文档缺陷] 别处（`health.py` 的医生输出、本模块的 docstring）
    原来把路径写成 `~/.xlly_harness/logs/swallowed.log` —— 而实际路径是
    **数据根**（U 盘布局下就是 `<XLLY_DATA>/logs/swallowed.log`）。
    用户照医生说的去 `~` 找，什么也找不到，只会以为"审计是坏的"。
    所以要路径就问这里，**不要在各处重写一遍**。
    """
    return _log_path()


def note(exc, tag="", extra=""):
    """记录一个被吞掉的异常。默认静默；XLLY_DEBUG=1 时写日志。

    绝不抛异常——它本身就在异常处理路径上。
    """
    import traceback
    if not _enabled():
        return
    try:
        p = _log_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        tb = traceback.format_exc()
        if tb.strip() == "NoneType: None":  # 不在 except 上下文中
            tb = f"{type(exc).__name__}: {exc}\n"
        line = (f"[{ts}] tag={tag} {type(exc).__name__}: {exc}"
                f"{(' ' + extra) if extra else ''}\n{tb}\n")
        with _LOCK:
            with open(p, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception as _e:  # 记录失败也不能影响主流程
        if _enabled():
            print(f"[quiet] 记录失败: {_e}", file=sys.stderr)


class swallow:
    """上下文管理器：吞掉异常，但按需记录。

        with swallow("tag"):
            risky()
    """

    def __init__(self, tag="", reraise=False):
        self.tag = tag
        self.reraise = reraise

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is None:
            return False
        note(exc, self.tag)
        return not self.reraise
