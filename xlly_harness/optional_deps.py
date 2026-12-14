#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可选依赖统一入口（去自研轮子改造的地基）。

## 为什么有这个模块

XLLY 的硬约束是「零第三方运行时依赖」（`pyproject.toml` 的 dependencies 为空）。
但有些轮子不该自己造：加密、终端行编辑、HTTP 客户端、服务端传输。
本项目选择的折中：**可选依赖 + 缺库降级** ——

* 库在：走成熟实现（更安全、更少 bug）；
* 库不在：走原来的标准库实现，行为不变，能力可少但不崩。

纪律（全仓一致）：

1. 第三方库**只能在函数体内导入**，绝不允许出现在模块顶层 —— 否则缺库时
   整个包 import 失败，云端 22MB 的精简包就跑不起来了。
2. 一律经过本模块判断，不要在业务代码里散写 `try: import xxx`。
3. 缺库必须**显式降级**并留下可见原因（`explain()`），不许静默吞掉。

## 用法

    from ..optional_deps import require, available, explain

    def make_client(...):
        if available("httpx"):
            import httpx
            return _HttpxClient(...)
        return _StdlibClient(...)

    def encrypt(...):
        mod = require("cryptography", purpose="打包加密 AEAD")
        ...

## 平台差异

`runtime/py-libs` 是按平台分发的（Windows pyd / linux / macos 各一份），所以
「某个库在这台机器上不可用」是**正常状态**，不是错误。生产路径必须能退化。

## 测试

`XLLY_NO_OPTIONAL=1` 会让所有可选库看起来不可用，用于验证降级路径
（见 `tests/optional_deps_test.py`）。
"""
from __future__ import annotations

import os

__all__ = [
    "OptionalDepMissing",
    "available",
    "require",
    "explain",
    "status",
    "known",
    "disabled",
]

#: 环境变量：置 1 时所有可选依赖都当作不可用（验证降级路径用）
ENV_DISABLE = "XLLY_NO_OPTIONAL"

#: 已知的可选依赖：import 名 -> (用途, 缺失时的后果)
#: 用途文案会出现在 `xlly doctor` / `xlly support` 里，改它就是在改用户可见文案。
_KNOWN = {
    "cryptography": ("打包加密（AEAD / X25519 / 证书校验）", "回退到标准库自研流密码，强度较弱"),
    "prompt_toolkit": ("终端行编辑（补全 / 历史 / 键位 / 粘贴）", "回退到内置 ANSI 行读取器"),
    "httpx": ("HTTP 客户端（重试 / 超时 / 代理 / HTTP2 / 流式）", "回退到标准库 urllib 封装"),
    "starlette": ("服务端 ASGI 应用（SSE / WebSocket / 中间件）", "回退到标准库 http.server 路由"),
    "uvicorn": ("服务端 ASGI 运行时", "回退到标准库 http.server 路由"),
    "adbutils": ("Android 设备操作（adb 协议封装）", "回退到调用 platform-tools/adb 命令行"),
    "smb": ("SMB/CIFS 共享访问", "该能力不可用"),
    "markdown_it": ("Markdown 解析", "回退到内置极简 Markdown 渲染"),
    "pygments": ("代码高亮", "回退到无高亮纯文本"),
    "rich": ("富文本预排版（表格 / 嵌套样式）", "回退到内置 ANSI 排版"),
    "textual": ("全屏 TUI 框架（实验入口）", "该入口不可用，主 TUI 不受影响"),
    "yaml": ("YAML 配置读写", "该能力不可用"),
    "docx": ("Word 文档读写", "该能力不可用"),
    "openpyxl": ("Excel 读写", "该能力不可用"),
    "pptx": ("PowerPoint 读写", "该能力不可用"),
    "pypdf": ("PDF 读写", "该能力不可用"),
    "PIL": ("图像处理（截图 / 缩放 / OCR 前处理）", "该能力不可用"),
    "pynput": ("全局键鼠监听", "该能力不可用"),
    "websockets": ("WebSocket 客户端", "回退到 HTTP 长轮询"),
    "pydantic": ("结构化数据校验", "该能力不可用"),
    "tomli": ("Python <3.11 的 TOML 解析", "3.11+ 无需此库，用内置 tomllib"),
}

# 缓存：lib -> True/False。进程内不变，省掉重复 import 尝试。
_CACHE: dict[str, bool] = {}


class OptionalDepMissing(ImportError):
    """需要某个可选依赖，但它在本机不可用。

    继承 ImportError，便于既有 `except ImportError` 代码继续工作。
    """

    def __init__(self, name: str, purpose: str = "", reason: str = "") -> None:
        self.name = name
        self.purpose = purpose
        self.reason = reason
        msg = "缺少可选依赖 %r" % name
        if purpose:
            msg += "（用途：%s）" % purpose
        if reason:
            msg += "：%s" % reason
        super().__init__(msg)


def disabled() -> bool:
    """是否被 `XLLY_NO_OPTIONAL=1` 强制关闭。"""
    return os.environ.get(ENV_DISABLE, "").strip() not in ("", "0", "false", "False")


def known() -> dict:
    """返回已知可选依赖表的副本（用途文案给 UI/文档用）。"""
    return dict(_KNOWN)


def available(name: str) -> bool:
    """该可选依赖此刻能否 import。结果按进程缓存。"""
    if disabled():
        return False
    hit = _CACHE.get(name)
    if hit is not None:
        return hit
    try:
        __import__(name)
        ok = True
    except Exception:
        ok = False
    _CACHE[name] = ok
    return ok


def require(name: str, purpose: str = ""):
    """取模块；不可用时抛 `OptionalDepMissing`（带原因）。

    在业务代码里优先写成「有库走库、无库走老路」的分支，
    只有「这段逻辑没有这个库就根本没法实现」时才用 require。
    """
    if not available(name):
        if disabled():
            reason = "被 %s=1 强制关闭" % ENV_DISABLE
        elif name in _KNOWN:
            reason = "未安装；缺失后果：%s" % _KNOWN[name][1]
        else:
            reason = "未安装"
        raise OptionalDepMissing(name, purpose=purpose, reason=reason)
    return __import__(name)


def explain(name: str) -> str:
    """一行人类可读的状态说明，给 doctor/support/错误信息用。"""
    use, consequence = _KNOWN.get(name, ("（未登记用途）", "该能力不可用"))
    if available(name):
        return "%s 可用（%s）" % (name, use)
    return "%s 不可用 → %s" % (name, consequence)


def status() -> dict[str, dict[str, object]]:
    """全量状态快照：{lib: {available, purpose, consequence}}，给 doctor 用。"""
    out: dict[str, dict[str, object]] = {}
    for name, (use, consequence) in _KNOWN.items():
        out[name] = {
            "available": available(name),
            "purpose": use,
            "consequence": consequence,
        }
    return out


def summary_line() -> str:
    """`xlly doctor` 一行摘要：可用/登记。"""
    total = len(_KNOWN)
    ok = sum(1 for n in _KNOWN if available(n))
    extra = "（%s=1 已强制关闭）" % ENV_DISABLE if disabled() else ""
    return "可选依赖 %d/%d 可用%s" % (ok, total, extra)
