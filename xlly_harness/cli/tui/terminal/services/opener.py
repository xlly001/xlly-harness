"""系统默认程序打开文件/URL：走现有 platforms 适配层。"""
from __future__ import annotations


import os


class PlatformOpener:
    def default_editor(self) -> str:
        return (os.environ.get("XLLY_EDITOR")
                or os.environ.get("VISUAL")
                or os.environ.get("EDITOR")
                or ("notepad" if os.name == "nt" else "vi"))

    def open(self, target: str) -> bool:
        try:
            from .....platforms import get_platform_adapter
            return bool(get_platform_adapter().open_path(str(target)))
        except Exception:  # noqa: BLE001
            return False
