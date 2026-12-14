# -*- coding: utf-8 -*-
"""Superagent 工具目录（从 ``core.superagent_runtime`` 拆分而出）。

职责边界：只负责「工具名 -> 可调用函数」的解析、加载与执行前参数预检，
不做权限裁决（审批在 ``superagent_approval_policy.ApprovalPolicy``）。

公共 API 不变：``core.superagent_runtime`` 仍重导出 ``ToolCatalog``。
"""
from __future__ import annotations

from typing import Any, Callable, List, Optional

from .superagent_errors import ToolCatalogError


class ToolCatalog:
    """把 ``tools.registry.TOOL_MAP`` 包成可注入、可测试的解析面。

    注意：这里**不做**权限判断。权限在 ``ApprovalPolicy`` 里裁决，裁决通过
    后再以 ``_trusted=True`` 调 ``registry.execute``，避免同一道闸门弹两次。
    """

    def __init__(self, registry: Any = None,
                 loader: Optional[Callable[[], Any]] = None):
        self._registry = registry
        self._loader = loader
        self._names: List[str] = []
        self._loaded = False
        self.load_error = ""

    # -- 解析 ------------------------------------------------------
    def _registry_module(self):
        if self._registry is not None:
            return self._registry
        from ..tools import registry as _registry   # 延迟 import：避免启动即加载
        self._registry = _registry
        return _registry

    def ensure_loaded(self) -> "ToolCatalog":
        """触发装饰器懒加载并缓存工具名；失败抛 ``ToolCatalogError``。"""
        if self._loaded:
            return self
        try:
            if self._loader is not None:
                self._loader()
            else:
                from ..tools import ensure_loaded as _ensure
                _ensure()
        except Exception as exc:                     # noqa: BLE001
            self.load_error = "%s: %s" % (type(exc).__name__, exc)
            raise ToolCatalogError(
                "工具注册表加载失败：%s" % self.load_error) from exc
        table = getattr(self._registry_module(), "TOOL_MAP", None)
        if not isinstance(table, dict):
            self.load_error = "TOOL_MAP 缺失或类型错误：%r" % type(table).__name__
            raise ToolCatalogError("工具注册表不可用：" + self.load_error)
        self._names = sorted(str(k) for k in table)
        self._loaded = True
        if not self._names:
            self.load_error = "TOOL_MAP 为空"
            raise ToolCatalogError("工具注册表为空：装饰器懒加载可能未生效")
        return self

    @property
    def loaded(self) -> bool:
        return self._loaded

    @property
    def names(self) -> List[str]:
        return list(self._names)

    def count(self) -> int:
        return len(self._names)

    def has(self, name: str) -> bool:
        if not self._loaded:
            self.ensure_loaded()
        return str(name or "") in getattr(self._registry_module(), "TOOL_MAP", {})

    def resolve(self, name: str) -> Callable:
        """按名字取真正的工具函数；不存在时列出最接近的几个候选。"""
        self.ensure_loaded()
        key = str(name or "").strip()
        table = getattr(self._registry_module(), "TOOL_MAP", {}) or {}
        fn = table.get(key)
        if fn is None:
            near = [n for n in self._names if key and key in n][:5]
            hint = ("；相近：%s" % ", ".join(near)) if near else ""
            raise ToolCatalogError("工具不存在：%r%s" % (key, hint))
        return fn

    def execute(self, name: str, args: Optional[dict] = None) -> Any:
        """同步执行（调用方负责放进线程池）。

        这里用 ``registry.execute(..., _trusted=True)``：权限闸门由上层
        ``ApprovalPolicy`` 负责，避免同一道审批弹两次；但 ``_trusted=True``
        会连带跳过注册表的**必填参数 / 类型校验**，所以本方法在调用前用
        注册表自带的 ``_args_problem`` / ``_type_problem`` 显式补一次，
        让「少传参数」变成可读报错而不是底层的 ``TypeError``。结果规整与
        超时仍由注册表（``timeout_guard``）负责。
        """
        key = str(name or "").strip()
        payload = dict(args or {})
        reg = self._registry_module()
        problem = self._precheck(reg, key, payload)
        if problem:
            raise ToolCatalogError(problem)
        runner = getattr(reg, "execute", None)
        if callable(runner):
            try:
                return runner(key, payload, _trusted=True)
            except TypeError as exc:
                # 兼容只接受两个参数的旧签名；其它 TypeError 原样抛出。
                if "_trusted" not in str(exc):
                    raise
        fn = self.resolve(key)
        return fn(**payload)

    @staticmethod
    def _precheck(reg: Any, name: str, args: dict) -> str:
        """用注册表既有校验函数补做必填参数 / 浅层类型校验。

        校验器缺失或自身异常时放行（与注册表 ``_type_problem`` 的既有约定
        一致：校验不能变成新的故障点）。别名先翻译成真名，保证 schema 命中。
        """
        real = name
        try:
            aliases = getattr(reg, "TOOL_ALIASES", {}) or {}
            real = str(aliases.get(name, name))
        except Exception:                            # noqa: BLE001
            real = name
        for attr in ("_args_problem", "_type_problem"):
            checker = getattr(reg, attr, None)
            if not callable(checker):
                continue
            try:
                issue = checker(real, args)
            except Exception:                        # noqa: BLE001
                issue = None
            if issue:
                prefix = "[参数缺失] " if attr == "_args_problem" else ""
                return prefix + str(issue)
        return ""
