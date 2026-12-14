# -*- coding: utf-8 -*-
"""同一轮内多工具并行调度与结果聚合（2026-11-09 R136.82）。

背景：模型一次可能要求调用五个工具。既有 `agent/parallel_tools.execute_tools`
已经能把「连续只读工具」凑成一批并发跑，但它的分类依据是**自己维护的
`PARALLEL_SAFE` / `SERIAL_ONLY` 两份硬编码集合**。那两份集合与
`safety` 的风险登记（`TOOL_RISK`）和只读名单（`permission.READONLY_TOOLS`）
是两套独立事实，新增工具时必须记得往三处登记，漏一处就会出现
「分类器认为危险、调度器仍并发跑」的错位。

本模块把分类**收敛回既有风险登记**，只做三件事：

1. **分类**：每个调用按 `safety.classifier` 的静态风险 + 显式只读名单 +
   当前权限档位，归入三类之一：
     · `parallel_read`    可并行读（显式只读且静态风险 safe）
     · `serial_write`     必须串行写（已登记、非只读）
     · `needs_approval`   需人审批（未登记 / 开发方向 / 静态判定要确认）
   不另造名单，也不复制 `permission.decide()` 里依赖模型的语义复核。

2. **调度**：连续的可并行读合并成一批并发执行；其余（写 / 审批）逐个串行，
   且**严格保序**。串行项在调用线程执行，`ask_user` 一类交互式工具的
   线程语义因此保持不变（与 `tools/timeout_policy.INTERACTIVE_TOOLS` 一致）。
   审批项在任何工具开始执行**之前**统一预审 —— 这是「不留先执行后审批
   窗口」的实现方式：预审全部完成，才开始第一批执行。

3. **聚合**：返回顺序 = 请求顺序（不是完成顺序）。单个失败不影响其他
   结果进入上下文；失败项带可读原因（异常类型 + 消息），并沿用既有失败
   前缀（`[工具异常]` / `[权限未通过] / `[超时]`），保证
   `tools.registry.result_ok()` 与既有重试闸门口径一致。

## 为什么要与 `turn_budget` 对接

`agent/turn_budget.py` 是单轮时间 / 次数 / 字节三本账的唯一账本。并行批次
如果自己计数，两本账必然漂移。本模块的 `run_with_budget()` 直接复用它的
公开接口，**不改它的任何默认值**：

| 维度 | 计入方式 | 口径说明 |
|---|---|---|
| 次数 | `before_tools(calls)` 一次性按**请求条数**计 | 5 个并行读记 5 次，不因并发而变少；与串行同口径 |
| 时间 | 账本 `active_seconds()` 是**墙钟** | 并行把 5×200ms 压成 ~200ms，墙钟自然只走 200ms；不把各工具耗时相加 |
| 字节 | `enforce_bytes(results)` 按**原始输出**计 | 先记原始字节再截断，不假装没产出 |

## 并发度默认值 8 的理由

- 并行读是 I/O 型（读文件、查状态、列目录），线程等待为主，不吃满 CPU；
- 既有 `parallel_tools.execute_tools(max_workers=8)` 已是生产默认，沿用可避免
  同一项目出现两个并行上限；
- 验收反例是 5 个 200ms 只读工具，需要默认值 ≥ 5 才能在**一波**内跑完；
- 上限夹在 1..32，避免把 200+ 工具一次全放出去在 Termux / 低配机把线程打爆。
覆盖顺序：环境变量 `XLLY_TOOL_PARALLELISM` > `config.TOOL_PARALLELISM` > 8。

## 重复调用的合并策略（明确选择：默认不合并）

默认 `dedupe="none"`。理由：

1. **同名不等于同参**：`read_file(path=a)` 与 `read_file(path=b)` 是两件事；
2. **同参也可能不同义**：`read_file(x)` 夹在两次 `write_file(x)` 之间时，
   读到的内容不同，跨写合并会返回过期快照；
3. **结果条数不能悄悄变**：每个 `tool_call_id` 都要拿到一条 result 写回
   历史，合并会让模型看到的调用数与回执数不一致，配对容易断。

提供可选的 `dedupe="exact"`：**只在同一个连续只读段内**、且
`(工具名, 规范化参数 JSON)` 完全一致时合并执行，每个调用仍各得一条回执
（复制同一结果）。跨写边界永不合并，正是为了堵第 2 条。

## 接入点（本轮不改 `agent/loop.py` / `core/task_graph.py`）

`parallel_tools.execute_tools()` 的批次执行段落可替换为：

    from .tool_scheduler import execute_tool_calls
    results = execute_tool_calls(tool_calls, already_approved=True)

`already_approved=True` 表示调用方已经跑过 `parallel_tools._permission_filter`
（被拒的调用已合成 `[权限未通过]` 回执、不在这份清单里）。若要独立使用本
模块、由它自己做审批预审，则不传该参数并提供 `approver=`；不提供审批通道
时按 fail-closed 拒绝审批类调用，绝不默认放行。

预算接线同理：把 `turn_budget.turn_exec()` 里的一行改为
`tool_scheduler.run_with_budget(tb, tool_calls)` 即可，三本账口径不变。
"""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ..quiet import note as _qnote

# ── 分类结果（三选一）──────────────────────────────────────────
PARALLEL_READ = "parallel_read"
SERIAL_WRITE = "serial_write"
NEEDS_APPROVAL = "needs_approval"
CATEGORIES = (PARALLEL_READ, SERIAL_WRITE, NEEDS_APPROVAL)

#: 并发度默认值与硬边界（见模块文档「并发度默认值 8 的理由」）。
DEFAULT_MAX_WORKERS = 8
MAX_WORKERS_CAP = 32
ENV_PARALLELISM = "XLLY_TOOL_PARALLELISM"

#: 失败原因过长时截断，避免一条异常把上下文顶爆。
REASON_LIMIT = 500

#: i18n key 清单。`i18n.py` 与 `i18n_data/*` 本轮冻结，缺失时 `_t()` 退回
#: 内置中文（与 `turn_budget._t()` 同一套兜底策略）。完整词条见
#: `2026-11-09/tool-scheduler/outputs/I18N-KEYS.md`。
I18N_KEYS = (
    "tool_scheduler.denied",
    "tool_scheduler.timeout",
    "tool_scheduler.approval_reason",
)


# ── 惰性导入：避免模块顶层拉入 safety 包（其 __init__ 会引入 guard/uuid，
#    启动链护栏 startup_bench_test T5 对此敏感）────────────────────
_CLS = None
_PERM = None
_REG = None
_TIMEOUT = None


def _classifier():
    """静态风险分类器；导入失败返回 None（由调用方 fail-closed）。"""
    global _CLS
    if _CLS is None:
        try:
            from ..safety import classifier as _m
        except Exception:                                    # noqa: BLE001
            _m = False
        _CLS = _m
    return _CLS or None


def _permission():
    """权限档位与开发方向判定；导入失败返回 None。"""
    global _PERM
    if _PERM is None:
        try:
            from ..safety import permission as _m
        except Exception:                                    # noqa: BLE001
            _m = False
        _PERM = _m
    return _PERM or None


def _registry():
    """工具注册表（`result_ok` 与默认执行器）。"""
    global _REG
    if _REG is None:
        try:
            from ..tools import registry as _m
        except Exception:                                    # noqa: BLE001
            _m = False
        _REG = _m
    return _REG or None


def _timeout_policy():
    """既有超时口径：并行读沿用 `parallel_tools._tool_timeout`。"""
    global _TIMEOUT
    if _TIMEOUT is None:
        try:
            from . import parallel_tools as _m
        except Exception:                                    # noqa: BLE001
            _m = False
        _TIMEOUT = _m
    return _TIMEOUT or None


# ── 小工具 ─────────────────────────────────────────────────────
def _t(key, default, **kw):
    """取译文；缺条目时退回内置中文（与 turn_budget 同策略）。"""
    try:
        from ..i18n import t as _tt
        got = _tt(key, **kw)
        if got and str(got) != key:
            return str(got)
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return default.format(**kw)
    except Exception:                                        # noqa: BLE001
        return default


def _clip(text, limit=REASON_LIMIT):
    s = str(text or "")
    return s if len(s) <= limit else s[:limit] + "…"


def resolve_max_workers(value=None):
    """解析并发度：显式入参 > 环境变量 > config 属性 > 默认 8，夹在 1..32。"""
    raw = value
    if raw is None:
        raw = os.environ.get(ENV_PARALLELISM)
    if raw is None or str(raw).strip() == "":
        try:
            from .. import config
            raw = getattr(config, "TOOL_PARALLELISM", None)
        except Exception:                                    # noqa: BLE001
            raw = None
    if raw is None or str(raw).strip() == "":
        return DEFAULT_MAX_WORKERS
    try:
        n = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return DEFAULT_MAX_WORKERS
    return max(1, min(MAX_WORKERS_CAP, n))


def _canonical_args(args):
    """参数的稳定字符串形式（用于 exact 去重，键排序、保留中文）。"""
    try:
        return json.dumps(args or {}, ensure_ascii=False, sort_keys=True)
    except Exception:                                        # noqa: BLE001
        return str(args)


def _normalize_call(raw, index=0):
    """把 OpenAI 形状的 tool_call 归一成内部结构（坏数据不抛，降级为空）。

    兼容两种写法：
      · 标准：{"id": ..., "function": {"name": ..., "arguments": "<json>"}}
      · 直传：{"name": ..., "args": {...}}（仅测试/内部用）
    """
    d = dict(raw or {}) if isinstance(raw, (dict,)) else {}
    fn = d.get("function") if isinstance(d.get("function"), dict) else {}
    name = str(fn.get("name") or d.get("name") or "?")
    args = d.get("args") if "args" in d else fn.get("arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except (TypeError, ValueError):
            args = {}
    if not isinstance(args, dict):
        args = {}
    return {
        "id": str(d.get("id") or ""),
        "name": name,
        "args": args,
        "index": int(index),
        "raw": d,
    }


# ── 分类 ───────────────────────────────────────────────────────
@dataclass(frozen=True)
class Classification:
    """一个调用的静态分类结论（可审计：带 risk / registered / readonly）。"""

    category: str
    reason: str
    risk: str = "critical"
    registered: bool = False
    readonly: bool = False
    level: str = ""

    def as_dict(self):
        return {
            "category": self.category,
            "reason": self.reason,
            "risk": self.risk,
            "registered": self.registered,
            "readonly": self.readonly,
            "level": self.level,
        }


def _needs_confirm(risk, readonly, level):
    """静态审批判定：镜像 `permission.decide()` 的档位矩阵，**去掉两步依赖模型
    的环节**（sentinel 语义复核、auto_approve 规则）。理由：调度器只做分类与
    排序，真实审批仍由调用方的 `_permission_filter` 完成；在这里再触发一次
    模型调用，会把工具调度变成不可预测的慢路径。

    镜像关系（与 `safety/permission.py` 第 414-432 行逐条对应）：
      · 未登记 / 开发方向：任何档位都要确认（由调用方先判，这里只兜底）；
      · full：放行；
      · manual：只有「静态 safe 且显式只读」放行；
      · auto：静态 safe 放行，其余确认。
    """
    if level == "full":
        return False
    if level == "manual":
        return not (risk == "safe" and readonly)
    # auto（以及任何未知档位：按 auto 处理，宁可多问一次）
    return risk != "safe"


def classify_tool(name, args=None, permission_level=None):
    """把一个工具调用归入三类之一。判定全部来自既有风险登记。

    参数
    ----
    name : 工具名（必须是注册表里的真名；别别名由 registry 翻译，这里不展开）
    args : 调用参数（命令类工具的风险随参数内容抬高）
    permission_level : manual / auto / full；缺省读 `permission.get_level()`

    返回 `Classification`。任何一步导入失败都按 `needs_approval` 处理
    （fail-closed：分类器自身不可用时，不能让写工具混进并行读批次）。
    """
    name = str(name or "")
    args = args or {}
    perm = _permission()
    level = str(permission_level or (perm.get_level() if perm else "") or "auto")

    cls = _classifier()
    if cls is None:
        return Classification(NEEDS_APPROVAL, "风险分类器不可用，按最保守处理",
                              "critical", False, False, level)

    try:
        risk, risk_reason = cls.classify(name, args)
    except Exception as e:                                   # noqa: BLE001
        _qnote(e, "tool_scheduler:classify")
        return Classification(NEEDS_APPROVAL,
                              "风险分级失败（按最严处理）：%s" % e,
                              "dangerous", False, False, level)

    try:
        registered = bool(cls.is_registered(name))
    except Exception:                                        # noqa: BLE001
        registered = False

    try:
        from ..safety.permission import READONLY_TOOLS
        readonly = name in READONLY_TOOLS        # 只认显式名单，不认前缀
    except Exception:                                        # noqa: BLE001
        readonly = False

    # 1. 未登记 = 最高风险（与 permission.decide 0.4 闸同口径）
    if not registered:
        return Classification(NEEDS_APPROVAL,
                              risk_reason or "工具未登记风险等级，按最高风险处理",
                              "critical", False, readonly, level)

    # 2. 开发方向 / 策略类：任何档位都要点头
    dev = False
    try:
        dev = bool(perm.is_dev_action(name, args)) if perm else False
    except Exception:                                        # noqa: BLE001
        dev = True                                           # 判不出就按最严
    if dev:
        return Classification(NEEDS_APPROVAL,
                              risk_reason or "开发方向/策略类操作，必须用户确认",
                              risk, True, readonly, level)

    # 3. 交互式工具：线程语义要求串行，先于只读判定拦下
    try:
        from ..tools.timeout_policy import is_interactive_tool
        if is_interactive_tool(name):
            return Classification(SERIAL_WRITE,
                                  "交互式工具：必须串行等待，不能并发",
                                  risk, True, readonly, level)
    except Exception:                                        # noqa: BLE001
        pass

    # 4. 静态审批矩阵
    if _needs_confirm(risk, readonly, level):
        return Classification(NEEDS_APPROVAL,
                              risk_reason or ("风险等级 %s，需要确认" % risk),
                              risk, True, readonly, level)

    # 5. 只读且静态 safe → 可并行读
    if readonly:
        return Classification(PARALLEL_READ,
                              risk_reason or "显式只读名单 + 静态 safe",
                              risk, True, True, level)

    # 6. 其余已登记、非只读 → 串行写
    return Classification(SERIAL_WRITE,
                          risk_reason or "已登记的非只读工具，必须串行保序",
                          risk, True, False, level)


@dataclass
class PlanItem:
    """一个调用 + 它的分类结论（`plan()` 的产物，可单独审计）。"""

    call_id: str
    name: str
    args: dict
    index: int
    classification: Classification
    raw: dict = field(default_factory=dict)
    approved: object = None          # None=未判 / True=批准 / False=拒绝
    approve_reason: str = ""

    @property
    def category(self):
        return self.classification.category


def plan(tool_calls, permission_level=None):
    """按请求顺序给出分类计划（纯计算，不执行、不弹窗）。"""
    items = []
    for i, raw in enumerate(tool_calls or []):
        call = _normalize_call(raw, i)
        c = classify_tool(call["name"], call["args"], permission_level)
        items.append(PlanItem(call["id"], call["name"], call["args"],
                              call["index"], c, call["raw"]))
    return items


# ── 结果聚合 ───────────────────────────────────────────────────
@dataclass
class ToolOutcome:
    """单个调用的执行结果（顺序由 `index` 固定，与完成先后无关）。"""

    index: int
    call_id: str
    name: str
    category: str
    ok: bool
    result: object
    error: str = ""
    elapsed_ms: float = 0.0
    deduped_from: int = -1


def _result_ok(value):
    """成败判定复用 `registry.result_ok`；拿不到时按错误前缀兜底。"""
    reg = _registry()
    if reg is not None:
        try:
            return bool(reg.result_ok(value))
        except Exception as e:                               # noqa: BLE001
            _qnote(e, "tool_scheduler:result_ok")
    text = str(value or "").lstrip()
    return not text.startswith(("[错误]", "[工具异常]", "[权限未通过]",
                                "[!!]", "[异常]", "[超时]", "[失败]"))


def _failure_text(exc, name):
    """异常 → 可读原因（带统一失败前缀，保证 result_ok 判失败）。"""
    why = "%s: %s" % (type(exc).__name__, exc)
    return "[工具异常] %s 执行失败：%s" % (name, _clip(why))


# ── 调度器 ─────────────────────────────────────────────────────
class ToolScheduler:
    """同一轮多工具的分类 / 调度 / 聚合。

    使用方式（独立使用，自己负责审批）：

        s = ToolScheduler(approver=my_approver)
        outcomes = s.run_detailed(tool_calls)

    或作为既有批次执行段的替代（调用方已审批）：

        results = ToolScheduler(already_approved=True).run(tool_calls)
    """

    def __init__(self, executor=None, approver=None, max_workers=None,
                 permission_level=None, dedupe="none", already_approved=False,
                 tool_timeout=None):
        self._executor = executor
        self.approver = approver
        self.max_workers = resolve_max_workers(max_workers)
        self.permission_level = permission_level
        self.dedupe = dedupe if dedupe in ("none", "exact") else "none"
        self.already_approved = bool(already_approved)
        #: 并行读的单工具超时来源；None=沿用 `parallel_tools._tool_timeout`。
        self._tool_timeout_override = tool_timeout

    # -- 执行器 -------------------------------------------------
    def executor(self, name, args):
        if self._executor is not None:
            return self._executor(name, args)
        reg = _registry()
        if reg is None:
            raise RuntimeError("工具注册表不可用")
        return reg.execute(name, args)

    def _tool_timeout(self, name):
        """并行读的单工具超时（秒，0=不套线程）。

        直接复用既有 `parallel_tools._tool_timeout`（自申报 > 长跑表 >
        `config.TOOL_TIMEOUT`），不新增第四套口径。导入失败按 30s 兜底。
        """
        if self._tool_timeout_override is not None:
            try:
                return max(0.0, float(self._tool_timeout_override(name)))
            except Exception:                                # noqa: BLE001
                return 0.0
        pt = _timeout_policy()
        try:
            if pt is not None:
                return max(0.0, float(pt._tool_timeout(name)))
        except Exception as e:                               # noqa: BLE001
            _qnote(e, "tool_scheduler:tool_timeout")
        try:
            from .. import config
            return max(0.0, float(getattr(config, "TOOL_TIMEOUT", 30) or 30))
        except Exception:                                    # noqa: BLE001
            return 30.0

    # -- 审批预审 -----------------------------------------------
    def _ask(self, item):
        """审批预审，返回 (是否批准, 说明)。

        默认策略（fail-closed）：
          · `already_approved=True`：调用方已跑过 `_permission_filter`，视为已批；
          · 调用自带 `_perm_ok`：`_permission_filter` 明确批准过，视为已批；
          · 有 `approver`：交给它；
          · 都没有：拒绝并说明「缺审批通道」。
        """
        if self.already_approved:
            return True, "调用方已完成权限过滤"
        if bool(item.raw.get("_perm_ok")):
            return True, "权限过滤已标记批准"
        if self.approver is None:
            return False, _t("tool_scheduler.approval_reason",
                             "调度器未接审批通道，按最保守处理：拒绝")
        try:
            res = self.approver(item)
        except Exception as e:                               # noqa: BLE001
            return False, "审批通道异常（%s: %s），按最保守处理：拒绝" % (
                type(e).__name__, e)
        if isinstance(res, tuple) and len(res) >= 2:
            return bool(res[0]), str(res[1] or "")
        if isinstance(res, dict):
            ok = bool(res.get("ok") or res.get("action") == "allow")
            return ok, str(res.get("reason") or "")
        return bool(res), ""

    def _denied_outcome(self, item, why):
        text = _t("tool_scheduler.denied",
                  "[权限未通过] 工具 {tool} 需要人工审批，未获批准：{reason}。"
                  "这不是工具故障；已跳过，不影响同批其他结果。",
                  tool=item.name, reason=_clip(why or "未获批准"))
        return ToolOutcome(item.index, item.call_id, item.name, item.category,
                           False, text, error=_clip(why), elapsed_ms=0.0)

    # -- 单次执行 -----------------------------------------------
    def _execute_one(self, item):
        """执行一个调用，异常/超时都转成结构化结果，绝不向上抛。"""
        t0 = time.perf_counter()
        timeout = self._tool_timeout(item.name) if item.category == PARALLEL_READ else 0.0
        box = {"result": None, "exc": None, "done": False}

        def _work():
            try:
                box["result"] = self.executor(item.name, item.args)
            except Exception as e:                           # noqa: BLE001
                box["exc"] = e
            finally:
                box["done"] = True

        if timeout > 0:
            th = threading.Thread(target=_work, daemon=True,
                                  name="toolsched-%s" % item.name)
            th.start()
            th.join(timeout)
        else:
            _work()

        elapsed = (time.perf_counter() - t0) * 1000.0
        if not box["done"]:
            text = _t("tool_scheduler.timeout",
                      "[超时] 工具 {tool} 超过 {seconds} 秒未返回（调度器放弃等待）；"
                      "任务可能仍在后台运行，不要原样重发。",
                      tool=item.name, seconds=("%.3g" % timeout))
            return ToolOutcome(item.index, item.call_id, item.name,
                               item.category, False, text,
                               error="timeout", elapsed_ms=elapsed)
        if box["exc"] is not None:
            return ToolOutcome(item.index, item.call_id, item.name,
                               item.category, False,
                               _failure_text(box["exc"], item.name),
                               error=str(box["exc"]), elapsed_ms=elapsed)
        result = box["result"]
        ok = _result_ok(result)
        return ToolOutcome(item.index, item.call_id, item.name, item.category,
                           ok, result, error="" if ok else "工具返回失败结果",
                           elapsed_ms=elapsed)

    # -- 批次执行 -----------------------------------------------
    def _run_parallel(self, items):
        """执行一个连续只读段；并发度受限，结果按 index 归位。"""
        unique, alias = [], {}
        if self.dedupe == "exact":
            by_key = {}
            for it in items:
                key = (it.name, _canonical_args(it.args))
                if key in by_key:
                    alias[it.index] = by_key[key].index
                else:
                    by_key[key] = it
                    unique.append(it)
        else:
            unique = list(items)

        results = {}
        if len(unique) == 1:
            one = unique[0]
            results[one.index] = self._execute_one(one)
        else:
            workers = max(1, min(self.max_workers, len(unique)))
            with ThreadPoolExecutor(max_workers=workers,
                                    thread_name_prefix="toolsched") as pool:
                futures = {pool.submit(self._execute_one, it): it
                           for it in unique}
                for fut, it in futures.items():
                    try:
                        results[it.index] = fut.result()
                    except Exception as e:                   # noqa: BLE001
                        results[it.index] = ToolOutcome(
                            it.index, it.call_id, it.name, it.category,
                            False, _failure_text(e, it.name),
                            error=str(e), elapsed_ms=0.0)

        # exact 去重：重复调用各得一条回执（复制同一结果，index 保持自己）
        for dup_index, leader_index in alias.items():
            leader = results.get(leader_index)
            dup = next(x for x in items if x.index == dup_index)
            if leader is None:
                continue
            results[dup_index] = ToolOutcome(
                dup.index, dup.call_id, dup.name, dup.category,
                leader.ok, leader.result, leader.error,
                leader.elapsed_ms, deduped_from=leader_index)
        return results

    # -- 对外：详细结果 -----------------------------------------
    def run_detailed(self, tool_calls):
        """执行一批调用，返回按**请求顺序**排列的 `ToolOutcome` 列表。"""
        items = plan(tool_calls, self.permission_level)
        if not items:
            return []

        # 1) 审批预审：**全部完成**之后才开始任何执行，杜绝先执行后审批窗口。
        outcomes = {}
        for it in items:
            if it.category != NEEDS_APPROVAL:
                continue
            ok, why = self._ask(it)
            it.approved = bool(ok)
            it.approve_reason = why
            if not ok:
                outcomes[it.index] = self._denied_outcome(it, why)

        # 2) 剩余项按请求顺序切段：连续只读 → 并发；其余 → 逐个串行（屏障）。
        pending = [it for it in items if it.index not in outcomes]
        i = 0
        while i < len(pending):
            it = pending[i]
            if it.category == PARALLEL_READ:
                j = i
                while j < len(pending) and pending[j].category == PARALLEL_READ:
                    j += 1
                outcomes.update(self._run_parallel(pending[i:j]))
                i = j
            else:
                # 串行项在**调用线程**执行：交互式工具的等用户语义不变。
                outcomes[it.index] = self._execute_one(it)
                i += 1

        # 3) 请求顺序聚合（不是完成顺序）；缺失项说明是被预算/审批拦下的。
        ordered = []
        for it in items:
            got = outcomes.get(it.index)
            if got is not None:
                ordered.append(got)
                continue
            ordered.append(ToolOutcome(it.index, it.call_id, it.name,
                                       it.category, False,
                                       "[工具异常] 调度器未产出该调用结果",
                                       error="missing"))
        return ordered

    # -- 对外：既有四元组形状 -----------------------------------
    def run(self, tool_calls):
        """等价于 `parallel_tools.execute_tools` 的返回形状（按请求顺序）。

        四元组里的 args 是**归一化后的真实参数**（不是空字典），
        方便上游按 `(id, name, args, result)` 原样消费。
        """
        calls = list(tool_calls or [])
        outs = self.run_detailed(calls)
        packed = []
        for o in outs:
            args = (_normalize_call(calls[o.index], o.index)["args"]
                    if 0 <= o.index < len(calls) else {})
            packed.append((o.call_id, o.name, args, o.result))
        return packed


# ── 显式接入入口 ───────────────────────────────────────────────
def execute_tool_calls(tool_calls, executor=None, approver=None,
                       max_workers=None, permission_level=None, dedupe="none",
                       already_approved=False, tool_timeout=None):
    """一层函数式入口，供 `agent/loop.py` 的批次执行段一行替换。

    返回四元组列表 `[(call_id, name, args, result), ...]`，顺序 = 请求顺序。
    """
    return ToolScheduler(
        executor=executor, approver=approver, max_workers=max_workers,
        permission_level=permission_level, dedupe=dedupe,
        already_approved=already_approved,
        tool_timeout=tool_timeout,
    ).run(tool_calls)


def run_with_budget(budget, tool_calls, scheduler=None, step=0):
    """与 `agent/turn_budget.TurnBudget` 对接执行一批工具。

    口径（不改预算默认值）：
      · 次数：`before_tools(calls)` 按请求条数一次性计入，并行不减免；
      · 时间：执行经 `budget.run_tools()` 的外层看门狗，账本按墙钟计 ——
        并行省下的是墙钟，不是各工具耗时之和；
      · 字节：`enforce_bytes(results)` 按原始输出计并在超限时截断落盘。

    `budget` 为 None 时退化为直接调度（不记账），方便无预算环境使用。
    """
    calls = list(tool_calls or [])
    if not calls:
        return []
    sch = scheduler or ToolScheduler(already_approved=True)
    if budget is None:
        return sch.run(calls)
    gate = budget.before_tools(calls, step)
    if gate.blocked and not gate.execute:
        return list(gate.blocked)
    results = budget.run_tools(lambda cs: sch.run(cs), gate.execute, step)
    return budget.enforce_bytes(results, step)


__all__ = [
    "PARALLEL_READ", "SERIAL_WRITE", "NEEDS_APPROVAL", "CATEGORIES",
    "DEFAULT_MAX_WORKERS", "MAX_WORKERS_CAP", "ENV_PARALLELISM",
    "I18N_KEYS", "Classification", "PlanItem", "ToolOutcome",
    "ToolScheduler", "classify_tool", "plan", "resolve_max_workers",
    "execute_tool_calls", "run_with_budget",
]
