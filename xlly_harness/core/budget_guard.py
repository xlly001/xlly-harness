# -*- coding: utf-8 -*-
"""⚠ 本模块当前无生产调用方，仅测试覆盖；⚠ 本模块的 0 ≠ 配置层的 0（此处 0 = 零额度，配置层 0 = 不限额）。

L16 · 预算与欠费自保护：四类预算 × 三层作用域 × 三档策略。

为什么需要这个模块
------------------
自主运行在按量付费的云主机上最危险的事故不是「跑错」，而是「跑不完也不停」：
token 一直烧、工具一直调、任务一直挂、账单一直涨。所有上限都必须**到点可见**，
绝不允许「超限了但继续静默跑」——本模块存在的全部理由就是这句。

0 的两套语义（必须经 ``limit_from_config`` 翻译）
-------------------------------------------------
本模块内部：``limits`` 里的 ``0`` 是**零额度**，第一次 ``check()`` 就按该层策略
触发（默认 ``hard_stop``）。这是「额度已经用光」的精确表达，不是「不限」。

项目配置层：``[budget] daily_usd = 0`` 表示**不限额**（见 ``.trae/specs/spec.md``
的 7736 / 7949 / 9681 / 9691 行）。同一个 ``0``，两处含义相反；任何人直接搬运
就会把「不限」变成「全线停机」。

唯一合法的翻译入口是本模块的 ``limit_from_config()``：

    ==========  ======================  ==============================
    配置值      项目口径                映射到守卫
    ==========  ======================  ==============================
    ``0``       「不限额」              ``None``（无限制）
    ``None``    「未配置」              ``None``（无限制）
    负数        「未设预算」（``<=0``） ``None``（无限制），视为异常配置
    正数        「额度为 N」            ``float(N)``
    bool/NaN/字符串以外非法值  ——      ``BudgetConfigError``
    ==========  ======================  ==============================

调用方映射代码应写成（示例，本模块不读配置）::

    limits = {"cost_usd": {"global": limit_from_config(cfg["daily_usd"])}}

**禁止**把配置值直接塞进 ``limits``：``limits={"cost_usd": {"global": 0}}`` 是
零额度，会立即 hard_stop。

四类预算（彼此并行、同时观测）
------------------------------
============  ==========================================================
``tokens``    prompt + completion 的总 token 数
``tool_calls`` 工具调用次数
``wall_time_s`` 墙钟时长（秒），走注入时钟，不读真实时间
``cost_usd``  累计花费（美元），由可配置单价表折算
============  ==========================================================

三层作用域：``task``（单任务）→ ``session``（会话）→ ``global``（本进程）。
任一层触顶都会按**该层**配置的策略触发；多层同时触顶时取最严档位，
同档位取最窄作用域（task > session > global），保证判定可预测、可解释。

三档策略（显式区分，不允许含糊）
--------------------------------
``warn``       预警：继续跑，但必须发出一条事件，并调用可注入回调；
``degrade``    降级：禁止再发起**新的高成本工具**，允许收尾当前步骤；
``hard_stop``  硬停：立即中止，并给出可续跑的 checkpoint（纯 JSON）。

除此之外还有「提前预警」：任何预算用到 ``warn_ratio``（默认 0.8）就先发一条
``warn`` 事件，不必等到 100%。所以一个配置成 ``hard_stop`` 的维度会依次产生
``warn``（80%）与 ``hard_stop``（100%）两条事件，账目完整可回放。

不可静默
--------
即使调用方没有注入任何回调，每次「首次越过阈值 / 档位升级」也会写进
``guard.events()`` 的事件账本；回调只是**额外**通道，不是唯一通道。回调自身
抛错只累计 ``hook_errors``，不会把事件吞掉，也不会打断主流程。

``summary`` 的消费方：只进日志/诊断，永不渲染
--------------------------------------------
``BudgetDecision.summary`` 是**中文诊断串**，不是界面文案。本模块没有 TUI/CLI
渲染路径，当前没有任何渲染层读它；它只应写进日志、事件或诊断报告。渲染层
一律读结构化字段（``tier`` + ``disabled_dimensions`` + ``values`` + ``limits``）。

因此 ``summary`` 不走 i18n ``t()``、不新增多语言 key——这是「只进日志」这条路
的边界，**不允许**在没有渲染方的情况下假装它已经国际化。若将来真要在界面
显示，必须先把中文串换成 ``t()`` key 并接入全部预设语种，而不是直接输出它。

只读 ``tier`` 不是证据
----------------------
``tier=OK`` 只说明「**已测**维度没有越线」，不等于「全部维度都测过且充足」。
缺价时 ``tier`` 仍是 ``OK``，但 ``disabled_dimensions`` 含 ``"cost_usd"``。
读 ``tier`` 的调用点必须同时读 ``disabled_dimensions``（或 ``summary``）；
**只读 ``tier`` 就下「预算充足」结论的调用点视为缺陷**。``must_stop`` /
``allow_new_tool`` / ``allow_finish_current_step`` 也只是 ``tier`` 的便捷投影，
同样不携带「是否测全」信息，不能单独作为「已测且安全」的证据。

单价缺失：默认「花费维度不限制」，绝不假装知道价格
--------------------------------------------------
单价表按「每千 token 输入 / 输出」分别定价。缺价时**绝不默认为 0**（0 单价
等于永远到不了花费上限，正是事故本身），也**不内置兜底单价**。本模块的处理是：

  1. 某一侧缺价 → 用**已知单价中的最大值**折算该侧（保守估值），并记 ``unknown``；
  2. 整张表都缺、且用户**没有**显式给 ``unknown_per_1k_usd`` → 花费维度
     **降级为不限制**：不累加 ``cost_usd``、不评估花费上限；``check()`` 的
     ``values`` 里**不出现** ``cost_usd/*`` 的 key（缺席 = 未测，不是 0），
     ``disabled_dimensions`` 含 ``"cost_usd"``，``summary`` 显式写「花费维度
     未测」；``record_tokens()`` 的 ``cost_usd`` 返回 ``None``；并发一条
     ``price_unknown`` 事件（``cost_dimension`` 为 ``"disabled"``）；自检显式
     打印「花费维度未启用（缺单价）」并显示「当前=未测」。绝不把未测显示成 0，
     也不往数值字典里塞字符串；
  3. 只有用户在配置里**显式**给出 ``PriceTable(unknown_per_1k_usd=...)`` 时，
     才启用「未知即最贵」估值（``cost_dimension`` 为 ``"estimated"``）；
  4. 显式给 0 一律拒绝（0 兜底等于永不停机）。

为什么删掉内置的 1.0 美元/千 token 兜底：1 USD / 1K token = 1000 USD / 1M token，
而当前主流模型约 3–15 USD / 1M token，高估 60–300 倍。它会把「日预算 10 美元」
在真实花费 0.03 美元时硬停——不是保守早停，是根本干不了活。缺价时诚实地说
「这个维度管不了」并大声发事件，比编一个会误杀正常工作的价格要安全。

为什么「不限制 + 事件」而不是「直接报错」：守卫的职责是保护无人值守的机器，
直接抛错会把一次**可配置的缺失**变成一次**不可预期的运行中断**；而不限制 +
显式告警既不会误杀正常任务，也不会让人误以为花费上限在生效。

可注入的时钟与累计器
--------------------
``clock`` 缺省 ``time.monotonic``（不受系统时间回拨影响），测试注入假时钟即可
确定性地测时长；``counters`` 缺省 ``MemoryCounters``，任何提供 ``get/add`` 的
对象都可替换（例如落到真实账本）。因此本模块的测试不依赖真实时间与真实花费。

checkpoint 里的墙钟是**相对秒数**，不是绝对时刻
-----------------------------------------------
``time.monotonic`` 的起点在不同设备/不同进程各不相同，把某一台机器的
``monotonic`` 读数写进 checkpoint 再拿到另一台机器上比较，得到的差值没有意义。
因此 ``checkpoint()["wall"]`` 每项只存 ``elapsed``（**已用秒数**），恢复时以
**新设备的当前时钟**作为新起点：``已用 = elapsed + (now_B - start_B)``。

例：设备 A 的 ``monotonic`` 从 1000 起算，任务已跑 8 秒 → checkpoint 存
``elapsed = 8``；迁到设备 B（``monotonic`` 从 5_000_000 起算）恢复后，
``check`` 仍读到 8 秒，再跑 2 秒读到 10 秒。停机期间不计入。

零第三方依赖、无平台判断、不做任何网络/磁盘 IO；checkpoint 只产出纯 JSON。

文件拆分与行数预算
------------------
本文件当前 1057/1200 行（``tests/code_budget_test.py`` 硬上限 1200）；超出的
部分已按职责拆到同目录 ``budget_config.py``（当前 261 行）：维度常量、
``BudgetConfigError``、``limit_from_config`` 与 limits/policies/warn_ratio 归一。
共享名字仍从本模块 re-export，旧导入路径不变；禁止靠删注释/缩空行腾额度。
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

# 配置常量、配置异常与「配置层 → 守卫上限」的归一都拆到 ``budget_config``；
# 这里 re-export 保持旧导入路径（``budget_guard.BudgetConfigError`` 等）不变。
from .budget_config import (
    COST_USD,
    DEFAULT_POLICY as DEFAULT_POLICY,
    DIMENSIONS,
    POLICIES as POLICIES,
    SCOPES,
    TOKENS,
    TOOL_CALLS,
    WALL_TIME_S,
    BudgetConfigError,
    _as_amount,
    _as_price,
    _normalize_limit_table,
    _normalize_policy_table,
    _normalize_warn_ratio,
    limit_from_config as limit_from_config,
)

__all__ = [
    "DIMENSIONS",
    "SCOPES",
    "POLICIES",
    "TOKENS",
    "TOOL_CALLS",
    "WALL_TIME_S",
    "COST_USD",
    "Tier",
    "PriceTable",
    "MemoryCounters",
    "BudgetViolation",
    "BudgetDecision",
    "BudgetSelfCheck",
    "BudgetGuard",
    "BudgetConfigError",
    "UNLIMITED_LABEL",
    "WALL_TIME_UNIT",
    "limit_from_config",
    "CHECKPOINT_SCHEMA",
    "CHECKPOINT_VERSION",
]

#: 自检里「无限制」的显式标签。不得用空串或 0 代替。
UNLIMITED_LABEL = "无限制"

#: checkpoint 里墙钟数据的单位：相对秒数（不是绝对 monotonic 时刻）。
WALL_TIME_UNIT = "relative_seconds"

#: hard stop 产出的 checkpoint 包标识与版本（纯 JSON）。
CHECKPOINT_SCHEMA = "xlly.budget.checkpoint"
CHECKPOINT_VERSION = 1


class Tier(str, Enum):
    """预算判定档位；继承 ``str`` 便于直接进事件 JSON。"""

    OK = "ok"
    WARN = "warn"
    DEGRADE = "degrade"
    HARD_STOP = "hard_stop"


_SEVERITY = {
    Tier.OK: 0,
    Tier.WARN: 1,
    Tier.DEGRADE: 2,
    Tier.HARD_STOP: 3,
}


def _as_id(value: Any) -> Optional[str]:
    """标识归一：None/空串 -> None，其余转 str。"""
    if value is None:
        return None
    text = str(value)
    return text if text else None


def _fmt_num(value: Any) -> str:
    """数值展示：整数不带小数点；None 显示「无限制」；字符串原样（如 unknown）。"""
    if value is None:
        return UNLIMITED_LABEL
    if isinstance(value, str):
        return value
    number = float(value)
    if math.isinf(number):
        return "inf"
    if number.is_integer():
        return str(int(number))
    return ("%.6f" % number).rstrip("0").rstrip(".")


def _fmt_used(value: Any) -> str:
    """已用量展示：``None`` 表示「未测」，绝不落到 ``"None"`` 字面量或 0。

    与 :func:`_fmt_num` 分开，因为同一个 ``None`` 在「上限」位置是「无限制」，
    在「已用量」位置是「未测」；混用会把未测错印成「无限制」。

    本函数输出仅面向开发者诊断，非用户界面；``"未测"`` 因此允许是中文硬编码。
    一旦有 TUI/CLI 渲染路径调用它，必须先把该字符串换成 ``t()`` key（建议
    ``budget.dimension.untested``）并补齐全部预设语种，不得把中文串直接上屏。
    """
    if value is None:
        return "未测"
    return _fmt_num(value)


# ── 单价表与累计器 ───────────────────────────────────────────────
@dataclass(frozen=True)
class PriceTable:
    """每千 token 的输入/输出单价（美元）。

    缺价处理（详见模块 docstring）：

      · 某一侧缺价 → 用已知单价中的最大值估算，并标记该侧 ``unknown``；
      · 整表缺价且 ``unknown_per_1k_usd`` 未显式配置 → :meth:`can_price` 为
        ``False``，:meth:`cost` 返回 ``None``（花费维度不限制）；
      · ``unknown_per_1k_usd`` **没有默认值**，必须由用户显式给出才启用兜底。

    显式把 ``unknown_per_1k_usd`` 配成 0 会被拒绝：0 兜底等于永不到限。
    """

    input_per_1k_usd: Optional[float] = None
    output_per_1k_usd: Optional[float] = None
    unknown_per_1k_usd: Optional[float] = None

    def __post_init__(self) -> None:
        for name in ("input_per_1k_usd", "output_per_1k_usd"):
            value = _as_price(getattr(self, name), name)
            object.__setattr__(self, name, value)
        if self.unknown_per_1k_usd is not None:
            unknown = _as_amount(self.unknown_per_1k_usd,
                                 "unknown_per_1k_usd")
            if unknown <= 0:
                # 兜底单价为 0 等价于「永远到不了花费上限」，直接拒绝。
                raise BudgetConfigError("unknown_per_1k_usd 必须 > 0，得到 %r"
                                        % (self.unknown_per_1k_usd,))
            object.__setattr__(self, "unknown_per_1k_usd", unknown)

    def can_price(self) -> bool:
        """是否有任何可用于折算花费的单价依据。

        整表缺价且未显式配置 ``unknown_per_1k_usd`` 时返回 ``False``，
        调用方（守卫）据此把花费维度降级为「不限制」并显式告警。
        """
        return (self.input_per_1k_usd is not None
                or self.output_per_1k_usd is not None
                or self.unknown_per_1k_usd is not None)

    def unit_price(self, side: str) -> Tuple[float, bool]:
        """返回 ``(单价, 是否为缺价估算)``；仅在 :meth:`can_price` 为真时调用。"""
        if not self.can_price():
            raise BudgetConfigError(
                "单价表整表缺价且未显式配置 unknown_per_1k_usd，无法折算花费")
        known = [p for p in (self.input_per_1k_usd, self.output_per_1k_usd)
                 if p is not None]
        if side == "input" and self.input_per_1k_usd is not None:
            return float(self.input_per_1k_usd), False
        if side == "output" and self.output_per_1k_usd is not None:
            return float(self.output_per_1k_usd), False
        if known:
            return float(max(known)), True
        return float(self.unknown_per_1k_usd), True

    def cost(self, prompt_tokens: float,
             completion_tokens: float) -> Tuple[Optional[float], Tuple[str, ...]]:
        """把 token 用量折算成美元。

        返回 ``(金额, 缺价侧列表)``；整表缺价且没有显式兜底单价时金额为
        ``None``，表示「花费维度不可用」，**不是 0 美元**。
        """
        if not self.can_price():
            return None, ("input", "output")
        in_price, in_unknown = self.unit_price("input")
        out_price, out_unknown = self.unit_price("output")
        usd = (prompt_tokens / 1000.0) * in_price
        usd += (completion_tokens / 1000.0) * out_price
        unknown = tuple(
            side for side, flag in (("input", in_unknown), ("output", out_unknown))
            if flag
        )
        return usd, unknown

    def to_dict(self) -> Dict[str, Any]:
        return {
            "input_per_1k_usd": self.input_per_1k_usd,
            "output_per_1k_usd": self.output_per_1k_usd,
            "unknown_per_1k_usd": self.unknown_per_1k_usd,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "PriceTable":
        if data is None:
            return cls()
        if not isinstance(data, Mapping):
            raise BudgetConfigError("prices 必须是映射，得到 %s"
                                    % type(data).__name__)
        return cls(
            input_per_1k_usd=data.get("input_per_1k_usd"),
            output_per_1k_usd=data.get("output_per_1k_usd"),
            unknown_per_1k_usd=data.get("unknown_per_1k_usd"),
        )


class MemoryCounters:
    """默认累计器：纯内存 ``(scope, key, dimension) -> float``。

    外部可用任意提供 ``get/add`` 的对象替换它（真实账本、跨进程存储等），
    守卫只依赖这两个方法，不依赖具体存储。
    """

    def __init__(self) -> None:
        self._data: Dict[Tuple[str, str, str], float] = {}

    def get(self, scope: str, key: str, dimension: str) -> float:
        return float(self._data.get((scope, key, dimension), 0.0))

    def add(self, scope: str, key: str, dimension: str, amount: float) -> float:
        slot = (scope, key, dimension)
        self._data[slot] = self._data.get(slot, 0.0) + float(amount)
        return self._data[slot]

    def items(self) -> List[Tuple[str, str, str, float]]:
        """快照式枚举，便于外接账本对账。"""
        return [(scope, key, dim, value)
                for (scope, key, dim), value in sorted(self._data.items())]


# ── 判定结果 ─────────────────────────────────────────────────────
@dataclass(frozen=True)
class BudgetViolation:
    """一次「越过阈值」的完整证据：哪个维度、哪一层、当前值、上限、档位。"""

    dimension: str
    scope: str
    key: str
    value: float
    limit: float
    tier: Tier
    at_limit: bool
    ratio: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "dimension": self.dimension,
            "scope": self.scope,
            "key": self.key,
            "value": self.value,
            "limit": self.limit,
            "tier": self.tier.value,
            "at_limit": self.at_limit,
            "ratio": None if math.isinf(self.ratio) else self.ratio,
        }


@dataclass(frozen=True)
class BudgetDecision:
    """一次 ``check()`` 的结论；调用方只认这里的字段做动作。

    ⚠ **只读 ``tier`` 不是证据**：``tier=OK`` 只表示「已测维度未越线」，缺价等
    未测维度记在 ``disabled_dimensions`` 里。判断「预算真的测全且充足」必须同时
    读 ``tier`` 与 ``disabled_dimensions``（或 ``summary``）；只读 ``tier`` 就下
    「预算充足」结论的调用点视为缺陷。

    ``disabled_dimensions`` 装的是**维度名**（``DIMENSIONS`` 的子集，例如
    ``("cost_usd",)``），**不是** ``values`` 的键（``values`` 的键形如
    ``"cost_usd/global"``，带作用域）。两个命名空间严格分离：不要拿
    ``disabled_dimensions`` 去 ``values`` 里索引，也不要往里面塞带斜杠的键。

    ``values`` 只放**已测维度**的数值：某维度因缺价等原因未参与判定时，它的
    key 会从 ``values`` 里**缺席**，并记入 ``disabled_dimensions``。缺席表示
    「没测」，而不是「测了且为 0」——这样下游做算术不会撞上字符串，也不会把
    未测误读成绿灯。``summary`` 是**只进日志/诊断**的中文串（永不进渲染层），
    未测维度必须在里面出现。
    """

    tier: Tier
    violations: Tuple[BudgetViolation, ...]
    values: Mapping[str, float]
    limits: Mapping[str, Optional[float]]
    task_id: Optional[str] = None
    session_id: Optional[str] = None
    checkpoint: Optional[dict] = None
    summary: str = ""
    disabled_dimensions: Tuple[str, ...] = ()

    @property
    def trigger(self) -> Optional[BudgetViolation]:
        """生效的那条违规（最严档位；同档位取最窄作用域）。"""
        return self.violations[0] if self.violations else None

    @property
    def must_stop(self) -> bool:
        return self.tier is Tier.HARD_STOP

    @property
    def allow_finish_current_step(self) -> bool:
        """降级仍允许收尾当前步骤，只有硬停不允许。"""
        return self.tier is not Tier.HARD_STOP

    def allow_new_tool(self, *, high_cost: bool = False) -> bool:
        """是否允许**发起新的**工具调用。

        硬停禁止一切新工具；降级只禁止高成本工具；预警不限制。
        """
        if self.tier is Tier.HARD_STOP:
            return False
        if self.tier is Tier.DEGRADE:
            return not high_cost
        return True


@dataclass(frozen=True)
class BudgetSelfCheck:
    """自检报告：每类预算 × 每个可用作用域的当前值/上限/余量/档位。

    ``skipped_scopes`` 记录「因为调用方没给标识而没能参与」的层，必须在文本里
    明说，避免读者把「只看到 global」误当成「task/session 都没问题」。
    """

    rows: Tuple[Dict[str, Any], ...] = field(default_factory=tuple)
    prices: Mapping[str, Any] = field(default_factory=dict)
    unknown_price_sides: Tuple[str, ...] = ()
    skipped_scopes: Tuple[str, ...] = ()
    cost_enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rows": [dict(row) for row in self.rows],
            "prices": dict(self.prices),
            "unknown_price_sides": list(self.unknown_price_sides),
            "skipped_scopes": list(self.skipped_scopes),
            "cost_enabled": self.cost_enabled,
        }

    def render(self) -> str:
        """人读文本；「无限制」必须是显式文字，不能留空或写 0。

        本函数输出仅面向开发者诊断，非用户界面（当前调用方只有自检与测试，
        仓库内没有 CLI/TUI 的 ``--self-check`` 入口）；:func:`_fmt_used` 的中文
        「未测」因此允许硬编码。若将来接入 TUI/CLI 的用户可见输出，必须先整体
        换成 ``t()`` key（未测 → ``budget.dimension.untested``）并补齐全部预设
        语种，不得把本函数的返回值直接上屏。
        """
        lines = ["[budget self-check] 共 %d 项" % len(self.rows)]
        for row in self.rows:
            if row.get("cost_disabled"):
                lines.append(
                    "  %s/%s@%s  当前=未测  花费维度未启用（缺单价）  上限=%s"
                    % (row["dimension"], row["scope"], row["key"],
                       row["limit_label"])
                )
                continue
            lines.append(
                "  %s/%s@%s  当前=%s  上限=%s  余量=%s  档位=%s"
                % (row["dimension"], row["scope"], row["key"],
                   _fmt_used(row["value"]), row["limit_label"],
                   _fmt_num(row["remaining"]), row["tier"])
            )
        if not self.cost_enabled:
            lines.append("  [cost] 花费维度未启用（缺单价）：只发 price_unknown"
                         " 事件，不按花费停机，也不显示为 0")
        if self.unknown_price_sides:
            lines.append("  [prices] 缺价侧=%s 兜底策略=%s"
                         % (", ".join(self.unknown_price_sides),
                            "未启用（整表缺价）" if not self.cost_enabled
                            else "未知即最贵（已知最高价估算）"))
        if self.skipped_scopes:
            lines.append("  [skipped] 未提供 %s 标识，对应层未参与自检"
                         % ", ".join(self.skipped_scopes))
        return "\n".join(lines)


# ── 守卫本体 ─────────────────────────────────────────────────────
class BudgetGuard:
    """四类预算 × 三层作用域的统一守卫。

    参数
    ----
    limits : ``{dimension: {scope: 上限}}``，也接受 ``{dimension: 数值}`` 表示
        三层同上限。``None``/``"unlimited"`` 表示无限制（不是 0，也不是关闭）；
        数值 ``0`` 表示**零额度、立即触发**。配置层数值请先过
        :func:`limit_from_config`。
    policies : ``{dimension: {scope: 档位}}``；缺省 ``hard_stop``（fail-closed）。
    prices : ``PriceTable``；缺省整表缺价 → 花费维度不限制（显式告警，不估 0）。
    warn_ratio : 提前预警阈值，默认 0.8；``None`` 关闭提前预警。
    clock : ``() -> float``，默认 ``time.monotonic``；测试注入假时钟。
    counters : 任何提供 ``get/add`` 的累计器，默认 ``MemoryCounters``。
    event_hook : ``fn(event: dict)``；事件无论如何先写内部账本。
    """

    def __init__(
        self,
        *,
        limits: Optional[Mapping[str, Any]] = None,
        policies: Optional[Mapping[str, Any]] = None,
        prices: Optional[PriceTable] = None,
        warn_ratio: Any = 0.8,
        clock: Optional[Callable[[], float]] = None,
        counters: Any = None,
        event_hook: Optional[Callable[[dict], Any]] = None,
        name: str = "budget-guard",
    ) -> None:
        self._name = str(name or "budget-guard")
        self._clock = clock or time.monotonic
        if not callable(self._clock):
            raise TypeError("clock 必须可调用")
        self._counters = counters if counters is not None else MemoryCounters()
        for attr in ("get", "add"):
            if not callable(getattr(self._counters, attr, None)):
                raise TypeError("counters 必须提供 get/add，得到 %r"
                                % (type(self._counters).__name__,))
        self._limits = _normalize_limit_table(limits)
        self._policies = _normalize_policy_table(policies)
        self._warn_ratio = _normalize_warn_ratio(warn_ratio)
        if prices is None:
            self._prices = PriceTable()
        elif isinstance(prices, PriceTable):
            self._prices = prices
        else:
            raise TypeError("prices 必须是 PriceTable，得到 %s"
                            % type(prices).__name__)
        self._event_hook = event_hook
        self._events: List[dict] = []
        self._emitted: Dict[Tuple[str, str, str, bool], Tier] = {}
        self._starts: Dict[Tuple[str, str], float] = {}
        self._wall_used: Dict[Tuple[str, str], float] = {}
        self._price_unknown_reported: set = set()
        self._prices_unknown_sides: set = set()
        # 是否通过 record_cost 直接回填过花费（此时不依赖单价也能评估花费维度）。
        self._cost_recorded = False
        self.hook_errors = 0
        # 全局层的墙钟从守卫创建时刻起算；会话/任务层在 begin_* 或首次 check 起算。
        self._starts[("global", "global")] = float(self._clock())

    # ── 只读属性 ────────────────────────────────────────────────
    @property
    def name(self) -> str:
        return self._name

    @property
    def prices(self) -> PriceTable:
        return self._prices

    def limits(self) -> Dict[str, Dict[str, Optional[float]]]:
        return {dim: dict(scopes) for dim, scopes in self._limits.items()}

    def policies(self) -> Dict[str, Dict[str, str]]:
        return {dim: dict(scopes) for dim, scopes in self._policies.items()}

    def events(self) -> List[dict]:
        """事件账本的浅拷贝；没有注入回调时它仍是唯一且必然存在的通道。"""
        return [dict(ev) for ev in self._events]

    def counters_snapshot(self) -> List[Tuple[str, str, str, float]]:
        items = getattr(self._counters, "items", None)
        return list(items()) if callable(items) else []

    # ── 生命周期 ────────────────────────────────────────────────
    def begin_session(self, session_id: Any) -> None:
        """记录会话墙钟起点；重复调用不重置（避免静默抹掉已用时长）。"""
        sid = _as_id(session_id)
        if sid:
            self._ensure_start("session", sid, float(self._clock()))

    def begin_task(self, task_id: Any, *, session_id: Any = None) -> None:
        """记录任务墙钟起点；重复调用同样不重置。"""
        tid = _as_id(task_id)
        if not tid:
            raise BudgetConfigError("begin_task 需要非空 task_id")
        if _as_id(session_id):
            self.begin_session(session_id)
        self._ensure_start("task", tid, float(self._clock()))

    def _ensure_start(self, scope: str, key: str, now: float) -> None:
        slot = (scope, key)
        if slot not in self._starts:
            self._starts[slot] = now
            self._wall_used.setdefault(slot, 0.0)

    def _scopes_for(self, task_id: Any,
                    session_id: Any) -> List[Tuple[str, str]]:
        """当前可用的作用域列表（由窄到宽）；缺标识的层不参与判定。"""
        tid, sid = _as_id(task_id), _as_id(session_id)
        pairs: List[Tuple[str, str]] = []
        if tid:
            pairs.append(("task", tid))
        if sid:
            pairs.append(("session", sid))
        pairs.append(("global", "global"))
        return pairs

    # ── 记账 ────────────────────────────────────────────────────
    def record_tokens(self, *, task_id: Any = None, session_id: Any = None,
                      prompt_tokens: Any = 0,
                      completion_tokens: Any = 0) -> Dict[str, Any]:
        """记一次模型用量：同时累加 token 与折算花费（三层同步）。

        整表缺价且未配置兜底单价时，``cost_usd`` 返回 ``None``（**不是** 0，
        也不是字符串），且不累加花费计数——花费维度不限制，但会发
        ``price_unknown`` 事件；展示层要显示文字请自行渲染。
        """
        prompt = _as_amount(prompt_tokens, "prompt_tokens")
        completion = _as_amount(completion_tokens, "completion_tokens")
        total = prompt + completion
        usd, unknown = self._prices.cost(prompt, completion)
        for scope, key in self._scopes_for(task_id, session_id):
            if total:
                self._counters.add(scope, key, TOKENS, total)
                if usd is not None and usd:
                    self._counters.add(scope, key, COST_USD, usd)
        if total and unknown:
            self._note_price_unknown(unknown)
        return {
            "tokens": total,
            "cost_usd": usd,
            "unknown_prices": list(unknown),
        }

    def record_tool_call(self, *, task_id: Any = None, session_id: Any = None,
                         tool_name: str = "", count: Any = 1) -> float:
        """记工具调用次数；``count`` 默认 1。返回本次记账量。"""
        amount = _as_amount(count, "count")
        for scope, key in self._scopes_for(task_id, session_id):
            if amount:
                self._counters.add(scope, key, TOOL_CALLS, amount)
        return amount

    def record_cost(self, *, task_id: Any = None, session_id: Any = None,
                    usd: Any = 0) -> float:
        """直接记一笔花费（例如外部账单回填），避免重复按 token 折算。

        外部回填的花费不依赖单价表；即使整表缺价，花费维度也会重新参与判定。
        """
        amount = _as_amount(usd, "usd")
        for scope, key in self._scopes_for(task_id, session_id):
            if amount:
                self._counters.add(scope, key, COST_USD, amount)
        if amount:
            self._cost_recorded = True
        return amount

    def _cost_evaluable(self) -> bool:
        """花费维度是否可用：有单价依据，或已有外部直接回填的花费。"""
        return self._prices.can_price() or self._cost_recorded

    def _note_price_unknown(self, sides: Iterable[str]) -> None:
        """缺价上报：一次记账一条事件，列出缺失侧与折算策略。

        整表缺价且无显式兜底单价时，事件显式标 ``cost_dimension="disabled"``，
        表示花费维度已降级为不限制；不再给出任何虚构单价。
        """
        missing = set(sides)
        self._prices_unknown_sides.update(missing)
        disabled = not self._prices.can_price()
        token = ("disabled",) if disabled else tuple(sorted(missing))
        if token in self._price_unknown_reported:
            return
        self._price_unknown_reported.add(token)
        units: Dict[str, float] = {}
        if not disabled:
            for side in sorted(missing):
                units[side], _flag = self._prices.unit_price(side)
        self._emit({
            "event": "price_unknown",
            "sides": sorted(missing),
            "unit_price_per_1k_usd": units,
            "prices": self._prices.to_dict(),
            "cost_dimension": "disabled" if disabled else "estimated",
            "policy": "disabled_no_price" if disabled
            else "unknown_is_most_expensive",
        })

    # ── 判定 ────────────────────────────────────────────────────
    def _value(self, scope: str, key: str, dimension: str, now: float) -> float:
        if dimension == WALL_TIME_S:
            start = self._starts.get((scope, key), now)
            used = self._wall_used.get((scope, key), 0.0)
            return max(0.0, used + (now - start))
        return float(self._counters.get(scope, key, dimension))

    def check(self, *, task_id: Any = None,
              session_id: Any = None) -> BudgetDecision:
        """判定当前用量；任何越线都会写事件（即使没注入回调）。"""
        now = float(self._clock())
        scopes = self._scopes_for(task_id, session_id)
        cost_available = self._cost_evaluable()
        values: Dict[str, float] = {}
        limits: Dict[str, Optional[float]] = {}
        violations: List[BudgetViolation] = []
        for scope, key in scopes:
            self._ensure_start(scope, key, now)
            for dimension in DIMENSIONS:
                limit = self._limits[dimension][scope]
                slot = "%s/%s" % (dimension, scope)
                limits[slot] = limit
                if dimension == COST_USD and not cost_available:
                    # 未测：values 里连 key 都不出现。缺席是唯一不误导的表示，
                    # 既不会被下游 float() 撞上字符串，也不会被误读成 0 美元。
                    continue
                value = self._value(scope, key, dimension, now)
                values[slot] = value
                violation = self._evaluate(dimension, scope, key, value, limit)
                if violation is not None:
                    violations.append(violation)
                    self._report(violation)
        if not cost_available:
            # 只要配置了花费上限（或从未有单价依据），就必须显式告警一次。
            if any(self._limits[COST_USD][scope] is not None
                   for scope, _key in scopes):
                self._note_price_unknown(("input", "output"))
        effective = self._pick(violations)
        tier = effective.tier if effective is not None else Tier.OK
        disabled = () if cost_available else (COST_USD,)
        ordered = tuple(sorted(violations, key=self._sort_key))
        checkpoint = None
        if tier is Tier.HARD_STOP:
            checkpoint = self.checkpoint(task_id=task_id, session_id=session_id,
                                         reason="hard_stop")
        return BudgetDecision(
            tier=tier,
            violations=ordered,
            values=values,
            limits=limits,
            task_id=_as_id(task_id),
            session_id=_as_id(session_id),
            checkpoint=checkpoint,
            summary=self._summary(tier, effective, disabled),
            disabled_dimensions=disabled,
        )

    @staticmethod
    def _summary(tier: Tier, effective: Optional[BudgetViolation],
                 disabled: Tuple[str, ...]) -> str:
        """一句话结论：未测维度必须显式出现，不能只靠 tier 的 OK 误导读者。"""
        parts: List[str] = []
        for dimension in disabled:
            if dimension == COST_USD:
                parts.append("花费维度未测（缺单价，未启用）")
            else:
                parts.append("%s 维度未测" % dimension)
        if effective is not None:
            parts.append("触发 %s/%s@%s：%s"
                         % (effective.dimension, effective.scope,
                            effective.key, effective.tier.value))
        else:
            parts.append("已测维度均未越线（档位=%s）" % tier.value)
        return "；".join(parts)

    def _evaluate(self, dimension: str, scope: str, key: str, value: float,
                  limit: Optional[float]) -> Optional[BudgetViolation]:
        """单维度单作用域判定；``None`` 上限 = 无限制，永不触发。"""
        if limit is None:
            return None
        ratio = float("inf") if limit <= 0 else value / limit
        policy = self._policies[dimension][scope]
        if ratio >= 1.0:
            return BudgetViolation(dimension, scope, key, value, limit,
                                   Tier(policy), True, ratio)
        if self._warn_ratio is not None and ratio >= self._warn_ratio:
            return BudgetViolation(dimension, scope, key, value, limit,
                                   Tier.WARN, False, ratio)
        return None

    @staticmethod
    def _sort_key(violation: BudgetViolation) -> Tuple[int, int, int]:
        """最严档位优先；同档位最窄作用域优先；再按维度固定顺序。"""
        return (
            -_SEVERITY[violation.tier],
            SCOPES.index(violation.scope),
            DIMENSIONS.index(violation.dimension),
        )

    def _pick(self, violations: List[BudgetViolation]) -> Optional[BudgetViolation]:
        if not violations:
            return None
        return min(violations, key=self._sort_key)

    def _report(self, violation: BudgetViolation) -> None:
        """写事件；同一（层/键/维度/是否到限）只在新档位上追加，避免刷屏。

        「到限」与「提前预警」分成两个阶段，因此 80% 的 warn 与 100% 的
        policy 档位一定是两条独立事件，不会被前一条消化掉。
        """
        slot = (violation.scope, violation.key, violation.dimension,
                bool(violation.at_limit))
        previous = self._emitted.get(slot)
        if previous is not None and _SEVERITY[previous] >= _SEVERITY[violation.tier]:
            return
        self._emitted[slot] = violation.tier
        payload = violation.to_dict()
        payload.update({
            "event": "budget_limit",
            "guard": self._name,
            "at_limit": violation.at_limit,
            "phase": "limit" if violation.at_limit else "warn",
        })
        self._emit(payload)

    def _emit(self, payload: Dict[str, Any]) -> None:
        """事件先入内部账本，再尽力调用回调；回调失败不吞事件、不打断。"""
        event = {"kind": "budget", "ts": float(self._clock())}
        event.update(payload)
        self._events.append(event)
        if self._event_hook is None:
            return
        try:
            self._event_hook(event)
        except Exception:  # noqa: BLE001 - 回调失败是回调的问题，不是守卫的
            self.hook_errors += 1

    # ── 自检 ────────────────────────────────────────────────────
    def self_check(self, *, task_id: Any = None,
                   session_id: Any = None) -> BudgetSelfCheck:
        """报告每类预算的当前值/上限/余量；无限制必须显式标记。"""
        now = float(self._clock())
        cost_available = self._cost_evaluable()
        rows: List[Dict[str, Any]] = []
        for scope, key in self._scopes_for(task_id, session_id):
            self._ensure_start(scope, key, now)
            for dimension in DIMENSIONS:
                limit = self._limits[dimension][scope]
                unlimited = limit is None
                if dimension == COST_USD and not cost_available:
                    rows.append({
                        "dimension": dimension,
                        "scope": scope,
                        "key": key,
                        # 未测：value 保持为 None，绝不放 0 或 "unknown" 字符串。
                        "value": None,
                        "limit": limit,
                        "limit_label": UNLIMITED_LABEL if unlimited
                        else _fmt_num(limit),
                        "remaining": None,
                        "ratio": None,
                        "tier": "disabled",
                        "unlimited": unlimited,
                        "cost_disabled": True,
                    })
                    continue
                value = self._value(scope, key, dimension, now)
                violation = self._evaluate(dimension, scope, key, value, limit)
                rows.append({
                    "dimension": dimension,
                    "scope": scope,
                    "key": key,
                    "value": value,
                    "limit": limit,
                    "limit_label": UNLIMITED_LABEL if unlimited
                    else _fmt_num(limit),
                    "remaining": None if unlimited
                    else max(0.0, float(limit) - value),
                    "ratio": None if unlimited or limit <= 0
                    else value / float(limit),
                    "tier": (violation.tier if violation else Tier.OK).value,
                    "unlimited": unlimited,
                })
        skipped = tuple(
            scope for scope, present in (("task", _as_id(task_id)),
                                         ("session", _as_id(session_id)))
            if not present
        )
        return BudgetSelfCheck(
            rows=tuple(rows),
            prices=self._prices.to_dict(),
            unknown_price_sides=tuple(sorted(self._prices_unknown_sides)),
            skipped_scopes=skipped,
            cost_enabled=cost_available,
        )

    # ── checkpoint / 恢复 ───────────────────────────────────────
    def checkpoint(self, *, task_id: Any = None, session_id: Any = None,
                   reason: str = "") -> dict:
        """产出可续跑的纯 JSON 快照：计数、已用墙钟、配置与单价都在内。

        ``wall[].elapsed`` 是**相对秒数**（已用时长），不是绝对时刻；
        ``wall_time_unit`` 显式声明这一点，防止跨设备恢复时误当 monotonic 读数。
        """
        now = float(self._clock())
        counters: List[Dict[str, Any]] = []
        wall: List[Dict[str, Any]] = []
        for scope, key in self._scopes_for(task_id, session_id):
            for dimension in DIMENSIONS:
                if dimension == WALL_TIME_S:
                    wall.append({
                        "scope": scope,
                        "key": key,
                        "elapsed": self._value(scope, key, dimension, now),
                    })
                    continue
                value = float(self._counters.get(scope, key, dimension))
                if value:
                    counters.append({
                        "scope": scope,
                        "key": key,
                        "dimension": dimension,
                        "value": value,
                    })
        return {
            "schema": CHECKPOINT_SCHEMA,
            "version": CHECKPOINT_VERSION,
            "resumable": True,
            "reason": str(reason or ""),
            "saved_at": now,
            "guard": self._name,
            "task_id": _as_id(task_id),
            "session_id": _as_id(session_id),
            "warn_ratio": self._warn_ratio,
            "wall_time_unit": WALL_TIME_UNIT,
            "cost_dimension": "enabled" if self._cost_evaluable() else "disabled",
            "limits": {dim: dict(scopes) for dim, scopes in self._limits.items()},
            "policies": {dim: dict(scopes) for dim, scopes in self._policies.items()},
            "prices": self._prices.to_dict(),
            "counters": counters,
            "wall": wall,
        }

    @classmethod
    def resume(cls, state: Mapping[str, Any], *, clock: Optional[Callable] = None,
               counters: Any = None, prices: Optional[PriceTable] = None,
               event_hook: Optional[Callable[[dict], Any]] = None,
               name: Optional[str] = None) -> "BudgetGuard":
        """从 checkpoint 恢复：已有计数与已用墙钟**不归零**，也不重复计时。

        ``wall[].elapsed`` 按**相对秒数**解释，并以本机当前时钟为新起点；
        因此 checkpoint 可以跨设备迁移（``monotonic`` 起点不同也不影响）。
        """
        if not isinstance(state, Mapping):
            raise BudgetConfigError("checkpoint 必须是映射")
        if state.get("schema") != CHECKPOINT_SCHEMA:
            raise BudgetConfigError("checkpoint schema 不匹配：%r"
                                    % (state.get("schema"),))
        version = state.get("version")
        if not isinstance(version, int) or version < 1:
            raise BudgetConfigError("checkpoint version 不合法：%r" % (version,))
        if version > CHECKPOINT_VERSION:
            raise BudgetConfigError("checkpoint 版本过高（%r > %r），请升级后再恢复"
                                    % (version, CHECKPOINT_VERSION))
        unit = state.get("wall_time_unit", WALL_TIME_UNIT)
        if unit != WALL_TIME_UNIT:
            raise BudgetConfigError(
                "checkpoint.wall_time_unit 不支持：%r（只接受 %r；绝对时刻无法"
                "跨设备恢复）" % (unit, WALL_TIME_UNIT))
        guard = cls(
            limits=state.get("limits"),
            policies=state.get("policies"),
            prices=prices if prices is not None
            else PriceTable.from_dict(state.get("prices")),
            warn_ratio=state.get("warn_ratio", 0.8),
            clock=clock,
            counters=counters,
            event_hook=event_hook,
            name=name or str(state.get("guard") or "budget-guard"),
        )
        for row in state.get("counters") or []:
            if not isinstance(row, Mapping):
                continue
            amount = _as_amount(row.get("value"), "checkpoint.counters.value")
            dimension = str(row.get("dimension"))
            guard._counters.add(str(row.get("scope")), str(row.get("key")),
                                dimension, amount)
            if dimension == COST_USD and amount:
                # 盘上有花费计数：可能来自外部回填，不依赖单价也要继续评估。
                guard._cost_recorded = True
        now = float(guard._clock())
        for row in state.get("wall") or []:
            if not isinstance(row, Mapping):
                continue
            scope, key = str(row.get("scope")), str(row.get("key"))
            elapsed = _as_amount(row.get("elapsed"), "checkpoint.wall.elapsed")
            guard._starts[(scope, key)] = now
            guard._wall_used[(scope, key)] = elapsed
        return guard

    # ── 重置 ────────────────────────────────────────────────────
    def reset(self, *, task_id: Any = None, session_id: Any = None,
              dimension: Optional[str] = None) -> None:
        """清空指定作用域的计数与墙钟，并允许同一阈值再次发事件。

        只清「被点名的层」：给了 task/session 标识就只清对应层，不连带清全局；
        两个标识都不给时才清全局层。
        """
        if dimension is not None and dimension not in DIMENSIONS:
            raise BudgetConfigError("未知维度：%r" % (dimension,))
        now = float(self._clock())
        pairs: List[Tuple[str, str]] = []
        if _as_id(task_id):
            pairs.append(("task", str(task_id)))
        if _as_id(session_id):
            pairs.append(("session", str(session_id)))
        if not pairs:
            pairs.append(("global", "global"))
        for scope, key in pairs:
            for dim in DIMENSIONS:
                if dimension is not None and dim != dimension:
                    continue
                if dim == WALL_TIME_S:
                    self._wall_used[(scope, key)] = 0.0
                    self._starts[(scope, key)] = now
                else:
                    current = float(self._counters.get(scope, key, dim))
                    if current:
                        self._counters.add(scope, key, dim, -current)
            keys = [k for k in self._emitted
                    if k[0] == scope and k[1] == key
                    and (dimension is None or k[2] == dimension)]
            for slot in keys:
                self._emitted.pop(slot, None)
