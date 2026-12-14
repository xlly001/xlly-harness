"""旧版 readline 历史（**遗留模块**）。

[2026-10-09 全包体检] 本模块全项目**零引用**：CLI 的跨会话历史早已改用
cli/history.py（不依赖 readline，Windows 可用），readline 行历史在
cli/session_loop.py 与 cli/slash_commands.py 里各有一份带守卫的实现。

原来这里顶格 `import readline`，而 readline 是 POSIX 专属标准库 —— 在 Windows
上直接 ModuleNotFoundError，是「394 个真实模块逐个 import」体检里**唯一**的失败项
（CLI 之所以没炸，是因为那些调用点都是懒加载且包在 try 里）。

保留模块（不删）是为兼容可能的旧调用，但改成缺失时降级为空实现：任何入口
都能安全 import，函数退化为 no-op。真要清理请走 codereview —— 它的功能
已被 cli/history.py 覆盖。
"""

import os

try:
    import readline                      # POSIX 标准库
except Exception:                        # Windows：没有，降级空实现
    class _NoReadline:
        """readline 缺失时的替身：所有方法都是 no-op / 返回 0。"""

        def __getattr__(self, name):
            def _noop(*_a, **_kw):
                return 0 if name.startswith("get_current") else None
            return _noop

    readline = _NoReadline()             # noqa: F811

from . import config

HIST_FILE = os.path.join(config.ROOT_DIR, "history.txt")
_MAX = 500


def init():
    try:
        if os.path.exists(HIST_FILE):
            readline.read_history_file(HIST_FILE)
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "history:13")
    try:
        readline.set_history_length(_MAX)
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "history:17")


def save():
    try:
        readline.write_history_file(HIST_FILE)
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "history:24")


def search(keyword):
    out = []
    try:
        n = readline.get_current_history_length()
        for i in range(1, n + 1):
            line = readline.get_history_item(i)
            if line and keyword in line:
                out.append(line)
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "history:36")
    return out[-30:]
