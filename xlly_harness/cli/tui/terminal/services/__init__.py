"""终端服务实现：剪贴板 / picker / 通知 / 外部打开。

全部通过 Protocol 注入；核心 TUI 只依赖 ``TerminalServices``，不 import
平台命令。
"""
from .clipboard import TuiClipboard
from .notifier import TuiTerminalNotifier
from .opener import PlatformOpener
from .picker import SystemFolderPicker

__all__ = ["PlatformOpener", "SystemFolderPicker", "TuiClipboard",
           "TuiTerminalNotifier"]
