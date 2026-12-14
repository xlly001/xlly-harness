"""平台适配层：统一核心 + 平台独立适配。

[2026-10-02 · 平台适配层重构 W1]

用法（业务层唯一姿势）::

    from ..platforms import get_platform_adapter
    ok, msg = get_platform_adapter().spawn_restart()

约定
----
- 业务代码**只调适配器**，不写 `if platform.system()`，不写平台命令字面量。
- 检测不到适配器时抛 UnsupportedPlatformError（明确报错 + 优雅退出），
  **绝不**回落到 POSIX 命令硬跑——那会导致死循环式失败。
- 想「探测但不要异常」，用 `safe_get_platform_adapter()`（返回 None）。
"""
from __future__ import annotations

import importlib
import os
import sys

from .base import BasePlatform, UnsupportedPlatformError

__all__ = [
    "BasePlatform",
    "UnsupportedPlatformError",
    "get_platform_adapter",
    "safe_get_platform_adapter",
    "detect_platform_key",
    "current_platform_name",
    "reset_cache",
]

#: 平台 key -> 适配器实现模块 / 类名
_REGISTRY = {
    "win":    ("win.adapter",    "WindowsAdapter"),
    "linux":  ("linux.adapter",  "LinuxAdapter"),
    "macos":  ("macos.adapter",  "MacOSAdapter"),
    "termux": ("termux.adapter", "TermuxAdapter"),
}

_cached = None
_cache_key = None


def _looks_like_termux() -> bool:
    """Termux(Android) 判据：只看环境与目录，不做任何执行。

    - PREFIX 指向 com.termux 包路径（Termux 标志性特征）
    - /data/data/com.termux 存在（未被环境变量覆盖时的兜底）
    """
    prefix = os.environ.get("PREFIX") or ""
    if "com.termux" in prefix:
        return True
    if os.environ.get("TERMUX_VERSION"):
        return True
    return os.path.isdir("/data/data/com.termux")


def detect_platform_key() -> str:
    """判定当前平台 key。判不出来就抛 UnsupportedPlatformError。"""
    if sys.platform == "win32" or os.name == "nt":
        return "win"
    if sys.platform == "darwin":
        return "macos"
    if os.name == "posix":
        # linux 家族内部再分：Termux 优先（移动端能力差异大，单独一套）
        return "termux" if _looks_like_termux() else "linux"
    raise UnsupportedPlatformError(
        "无法识别当前平台：sys.platform=%r，os.name=%r。\n"
        "现有适配器只覆盖 Windows / Linux / macOS / Termux 四类；\n"
        "为避免用错误的平台命令硬跑（历史事故根因），此处主动终止。"
        % (sys.platform, os.name))


def current_platform_name() -> str:
    """当前平台名（判不出来返回 "unsupported"，不抛异常）。"""
    try:
        return detect_platform_key()
    except UnsupportedPlatformError:
        return "unsupported"


def get_platform_adapter() -> BasePlatform:
    """取当前平台适配器（单例）。

    没有对应适配器时抛 UnsupportedPlatformError——调用方需要优雅退出。
    """
    global _cached, _cache_key
    key = detect_platform_key()
    if _cached is not None and _cache_key == key:
        return _cached
    pkg = __name__
    mod_name, cls_name = _REGISTRY[key]
    try:
        mod = importlib.import_module(f"{pkg}.{mod_name}")
        cls = getattr(mod, cls_name)
    except Exception as e:
        raise UnsupportedPlatformError(
            f"平台适配器加载失败（{key} -> {mod_name}.{cls_name}）："
            f"{type(e).__name__}: {e}") from e
    _cached = cls()
    _cache_key = key
    return _cached


def safe_get_platform_adapter():
    """取适配器，失败返回 None（供「探测型」老代码平滑迁移用）。"""
    try:
        return get_platform_adapter()
    except UnsupportedPlatformError:
        return None


def reset_cache():
    """清掉单例缓存（测试用）。"""
    global _cached, _cache_key
    _cached = None
    _cache_key = None