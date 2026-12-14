"""适配器注册表：设备名 -> 适配器类。"""
from pathlib import Path

from .base import BaseAdapter
from .termux import TermuxAdapter
from .windows import WindowsAdapter
from .linux import LinuxAdapter
from .macos import MacOSAdapter
from .mcu import McuAdapter

ADAPTER_CLASSES = {
    TermuxAdapter.name: TermuxAdapter,
    WindowsAdapter.name: WindowsAdapter,
    LinuxAdapter.name: LinuxAdapter,
    MacOSAdapter.name: MacOSAdapter,
    McuAdapter.name: McuAdapter,
}


def get_adapter(device: str, root: Path) -> BaseAdapter:
    """按设备名构造适配器实例；未知设备名回退 LinuxAdapter。"""
    cls = ADAPTER_CLASSES.get(device, LinuxAdapter)
    return cls(root)
