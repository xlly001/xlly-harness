# -*- coding: utf-8 -*-
"""L16 配置与额度归一（``budget_guard`` 的限额解析半身）。

为什么单独成文件
----------------
``budget_guard.py`` 触到 1200 行硬上限，按职责把「配置层 → 守卫上限」的
翻译与校验整体迁到这里：维度常量、配置异常、``limit_from_config`` 以及
limits/policies/warn_ratio 的归一都只做一件事——把外部配置变成守卫能用的
形状。主文件只保留判定、事件、checkpoint 与自检渲染。

共享名字由主模块 re-export，旧导入路径不变::

    from xlly_harness.core.budget_guard import BudgetConfigError

依赖方向是单向的 ``budget_guard -> budget_config``，不存在循环 import。

0 的两套语义（唯一合法翻译入口）
--------------------------------
本模块内部：``limits`` 里的 ``0`` 是**零额度**，第一次 ``check()`` 就按该层
策略触发（默认 ``hard_stop``）。这是「额度已经用光」的精确表达，不是「不限」。

项目配置层：``[budget] daily_usd = 0`` 表示**不限额**（见 ``.trae/specs/spec.md``
的 7736 / 7949 / 9681 / 9691 行）。同一个 ``0``，两处含义相反；任何人直接搬运
就会把「不限」变成「全线停机」。

唯一合法的翻译入口是 :func:`limit_from_config`：

    ==========  ======================  ==============================
    配置值      项目口径                映射到守卫
    ==========  ======================  ==============================
    ``0``       「不限额」              ``None``（无限制）
    ``None``    「未配置」              ``None``（无限制）
    负数        「未设预算」（``<=0``） ``None``（无限制），视为异常配置
    正数        「额度为 N」            ``float(N)``
    bool/NaN/字符串以外非法值  ——      ``BudgetConfigError``
    ==========  ======================  ==============================

**禁止**把配置值直接塞进 ``limits``：``limits={"cost_usd": {"global": 0}}`` 是
零额度，会立即 hard_stop。

本文件当前 261/1200 行，同样受 ``tests/code_budget_test.py`` 的 1200 行硬上限
约束；不得靠删注释/缩空行腾额度。
"""
from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional, Tuple

__all__ = [
    "DIMENSIONS",
    "SCOPES",
    "POLICIES",
    "TOKENS",
    "TOOL_CALLS",
    "WALL_TIME_S",
    "COST_USD",
    "DEFAULT_POLICY",
    "BudgetConfigError",
    "limit_from_config",
]

#: 四类预算维度。顺序即自检与同档位并列时的展示顺序。
TOKENS = "tokens"
TOOL_CALLS = "tool_calls"
WALL_TIME_S = "wall_time_s"
COST_USD = "cost_usd"
DIMENSIONS: Tuple[str, ...] = (TOKENS, TOOL_CALLS, WALL_TIME_S, COST_USD)

#: 三层作用域，由窄到宽；同档位并列时窄者优先。
SCOPES: Tuple[str, ...] = ("task", "session", "global")

#: 到限策略（与 ``Tier`` 的可选值一一对应）。
POLICIES: Tuple[str, ...] = ("warn", "degrade", "hard_stop")

#: 未显式配置策略时的默认档位：fail-closed，优先保护账单。
DEFAULT_POLICY = "hard_stop"


class BudgetConfigError(ValueError):
    """预算配置不合法（负数、未知键、非法档位、checkpoint 版本过高……）。"""


# ── 数值与配置归一 ───────────────────────────────────────────────
def _as_amount(value: Any, field_name: str) -> float:
    """非负数量：拒绝 bool / NaN / 负数，非法值显式报错而不是当成 0。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BudgetConfigError("%s 必须是数值，得到 %r" % (field_name, value))
    number = float(value)
    if math.isnan(number) or number < 0:
        raise BudgetConfigError("%s 必须是非负有限数，得到 %r" % (field_name, value))
    if math.isinf(number):
        raise BudgetConfigError("%s 不允许无穷大" % field_name)
    return number


def _as_price(value: Any, field_name: str) -> Optional[float]:
    """单价：None 表示缺价；其余必须是非负有限数。"""
    if value is None:
        return None
    return _as_amount(value, field_name)


def _normalize_limit(value: Any, where: str) -> Optional[float]:
    """上限三态：``None``/``"unlimited"`` -> 无限制；数值 >= 0 -> 该上限。

    注意：这里的数值 ``0`` 是**零额度**（``check()`` 立即按该层策略触发），
    与项目配置层 ``daily_usd = 0``（不限额）相反。配置层数值必须先经过
    :func:`limit_from_config` 翻译，不能直接传进来。
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("unlimited", "none", "inf", "infinity"):
            return None
        raise BudgetConfigError("%s 不是合法上限：%r（无限制请写 null）"
                                % (where, value))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BudgetConfigError("%s 必须是数值或 null，得到 %r" % (where, value))
    number = float(value)
    if math.isnan(number) or number < 0:
        raise BudgetConfigError("%s 必须是非负数，得到 %r" % (where, value))
    if math.isinf(number):
        return None
    return number


def limit_from_config(value: Any, *, field: str = "limit") -> Optional[float]:
    """把**项目配置层**的额度值翻译成本模块 ``limits`` 里可用的上限。

    0 在两处语义相反，本函数是唯一合法的翻译入口（见模块 docstring 映射表）：

    ==========  ======================  ==============================
    配置值      项目口径                返回（守卫上限）
    ==========  ======================  ==============================
    ``0``       「不限额」              ``None``（无限制）
    ``None``    「未配置」              ``None``（无限制）
    负数        「未设预算」（``<=0``） ``None``（无限制），视为异常配置
    正数        「额度为 N」            ``float(N)``
    bool/NaN/其他字符串  ——             ``BudgetConfigError``
    ==========  ======================  ==============================

    负数按项目 ``daily_usd <= 0 = 未设预算`` 的口径映射为无限制，而不是报错：
    报错会让一份历史配置直接阻断启动。但负数是异常值，调用方应记录告警。

    与直接构造 ``BudgetGuard(limits={"tokens": {"task": 0}})`` 的零额度语义
    严格分离；不要绕过本函数把配置值塞进 ``limits``。
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise BudgetConfigError("%s 不接受 bool：%r" % (field, value))
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("", "unlimited", "none", "inf", "infinity"):
            return None
        try:
            value = float(text)
        except ValueError:
            raise BudgetConfigError("%s 不是合法配置额度：%r"
                                    % (field, value))
    if not isinstance(value, (int, float)):
        raise BudgetConfigError("%s 必须是数值或 null，得到 %r" % (field, value))
    number = float(value)
    if math.isnan(number):
        raise BudgetConfigError("%s 不允许 NaN" % field)
    if math.isinf(number):
        return None
    if number <= 0:
        # 0 与负数在项目配置层都表示「未设预算」；绝不翻译成零额度。
        return None
    return number


def _normalize_limit_table(limits: Optional[Mapping[str, Any]]) -> Dict[str, Dict[str, Optional[float]]]:
    """把配置归一成 ``dimension -> scope -> limit``；缺省一律「无限制」。"""
    table: Dict[str, Dict[str, Optional[float]]] = {
        dim: {scope: None for scope in SCOPES} for dim in DIMENSIONS
    }
    if limits is None:
        return table
    if not isinstance(limits, Mapping):
        raise BudgetConfigError("limits 必须是映射，得到 %s"
                                % type(limits).__name__)
    unknown = sorted(set(str(k) for k in limits) - set(DIMENSIONS))
    if unknown:
        raise BudgetConfigError("limits 含未知维度：%s（可选 %s）"
                                % (", ".join(unknown), ", ".join(DIMENSIONS)))
    for dim in DIMENSIONS:
        spec = limits.get(dim)
        if spec is None:
            continue
        if isinstance(spec, Mapping):
            bad = sorted(set(str(k) for k in spec) - set(SCOPES))
            if bad:
                raise BudgetConfigError("%s 含未知作用域：%s（可选 %s）"
                                        % (dim, ", ".join(bad), ", ".join(SCOPES)))
            for scope in SCOPES:
                if scope in spec:
                    table[dim][scope] = _normalize_limit(
                        spec[scope], "%s.%s" % (dim, scope))
        else:
            # 便捷写法：一个数值表示三层同上限（仍是三层，不是「只建一层」）。
            single = _normalize_limit(spec, dim)
            for scope in SCOPES:
                table[dim][scope] = single
    return table


def _normalize_policy_table(policies: Optional[Mapping[str, Any]]) -> Dict[str, Dict[str, str]]:
    """把策略表归一成 ``dimension -> scope -> policy``；缺省 fail-closed。"""
    table: Dict[str, Dict[str, str]] = {
        dim: {scope: DEFAULT_POLICY for scope in SCOPES} for dim in DIMENSIONS
    }
    if policies is None:
        return table
    if not isinstance(policies, Mapping):
        raise BudgetConfigError("policies 必须是映射，得到 %s"
                                % type(policies).__name__)
    unknown = sorted(set(str(k) for k in policies) - set(DIMENSIONS))
    if unknown:
        raise BudgetConfigError("policies 含未知维度：%s（可选 %s）"
                                % (", ".join(unknown), ", ".join(DIMENSIONS)))
    for dim in DIMENSIONS:
        spec = policies.get(dim)
        if spec is None:
            continue
        if isinstance(spec, Mapping):
            bad = sorted(set(str(k) for k in spec) - set(SCOPES))
            if bad:
                raise BudgetConfigError("%s 含未知作用域：%s"
                                        % (dim, ", ".join(bad)))
            for scope, value in spec.items():
                if scope in table[dim]:
                    table[dim][scope] = _as_policy(value, "%s.%s" % (dim, scope))
        else:
            single = _as_policy(spec, dim)
            for scope in SCOPES:
                table[dim][scope] = single
    return table


def _as_policy(value: Any, where: str) -> str:
    """校验档位字符串；不认识的档位显式报错，不退化成 warn。"""
    text = str(value or "").strip().lower()
    if text not in POLICIES:
        raise BudgetConfigError("%s 是未知策略：%r（可选 %s）"
                                % (where, value, ", ".join(POLICIES)))
    return text


def _normalize_warn_ratio(value: Any) -> Optional[float]:
    """提前预警阈值：``None`` 关闭提前预警；否则必须落在 [0, 1)。"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BudgetConfigError("warn_ratio 必须是数值或 null，得到 %r" % (value,))
    ratio = float(value)
    if math.isnan(ratio) or ratio < 0 or ratio >= 1:
        raise BudgetConfigError("warn_ratio 必须满足 0 <= x < 1，得到 %r" % (value,))
    return ratio
