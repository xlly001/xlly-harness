# -*- coding: utf-8 -*-
"""单轮总预算 + 串行工具外层看门狗（2026-11-09 R136.70）。

背景：上一轮把超时口径统一成三层（并行默认 30s / 串行未声明 = 0 / 工具内部
自定），其中「串行未声明 = 0」是有意例外（`ask_user` 一类工具依赖主线程等
输入）。但串行工具一旦卡住，会话可以无限期挂住；并行有默认上限、串行没有，
口径不对称。本模块补的**不是**在工具内部加超时，而是：

1. **外层看门狗**：工具照旧按原语义执行（`ask_user` 仍在调用线程等用户），
   看门狗只在外面观测「等了多久、在等谁、在第几步」，卡住就产出结构化事件，
   到点则**放弃等待**（Python 杀不掉线程，和既有 `[超时]` 语义一致）。
2. **单轮总预算**，三个维度：
   - 时间 `turn_time_budget`（秒，默认 900，0=关）
   - 工具调用次数 `max_tool_calls_per_turn`（默认 300，0=关）
   - 单轮工具输出总字节 `turn_output_bytes`（默认 4 MiB，0=关）
3. **分级行为**：告警（warn，默认达到 80%）→ 中止本轮（abort_turn，达到上限）
   → 中止任务（abort_task，达到上限的 2 倍，说明这不是「慢」而是「失控」）。

配置与环境变量（优先级：环境变量 > `config` 属性 > 内置默认）
-------------------------------------------------------------------
| 维度 | config 属性 | 环境变量 | 默认 |
|---|---|---|---|
| 时间 | `TURN_TIME_BUDGET` | `XLLY_TURN_TIME_BUDGET` | 900 秒 |
| 次数 | `MAX_TOOL_CALLS_PER_TURN` | `XLLY_TURN_TOOL_CALLS` | 300 次 |
| 字节 | `TURN_OUTPUT_BYTES` | `XLLY_TURN_OUTPUT_BYTES` | 4194304 |

注：`config.py` 当前只定义了 `MAX_TOOL_CALLS_PER_TURN`；另外两项以
`getattr(config, 名, 默认)` 读取，config.toml 想生效需要在 `config.py` 里
落键（本轮不在文件所有权内，环境变量是当下可用的覆盖方式）。

`ask_user` 例外（明确选择）
---------------------------
**等用户不计入时间预算**，且保留工具自带的等待上限（`ask_user` 默认 180s /
最多 1800s），而不是给整轮再加一个「用户必须在这段时间内回答」的隐含超时。
理由：用户离开去接电话不是 agent 失控；把人类时间算进 agent 预算，会让
「预算」变成偷偷替用户设定的答复时限，属于把两种完全不同的等待混为一谈。
实现上：批次里只要含交互式工具，就 `pause()` 计时并在调用线程直接执行，
`resume()` 后继续用剩余预算。

结果前缀（不改 `registry.result_ok`，复用既有失败前缀）
---------------------------------------------------------
· 时间看门狗放弃等待 → `[超时] [预算] …`（`[超时]` 本就是失败前缀）；
· 次数 / 字节预算停住 → `[!!] [预算] …`（`[!!]` 本就是失败前缀）。
`[预算]` 是机器可读标记，放在失败前缀之后，便于日志与测试精确识别。

仍然停不下来的情况（如实写在 REPORT.md，不在这里假装解决）
-------------------------------------------------------------
· 模型请求本身（LLM 流式）不在本层看门狗范围内，受 `LLM_TIMEOUT` 约束；
· 非 agent 路径直接 `registry.execute(...)` 的串行调用不经过本模块；
· 工具在工作线程里的副作用无法收回，「放弃等待」不等于「已终止」。
"""
from __future__ import annotations

import contextvars
import json
import os
import threading
import time

from ..quiet import note as _qnote

# ── 内置默认值 ────────────────────────────────────────────────
DEFAULT_TIME_S = 900.0
DEFAULT_TOOL_CALLS = 300
DEFAULT_OUTPUT_BYTES = 4 * 1024 * 1024

#: 达到上限的这个比例 → 告警（不中止）。
WARN_RATIO = 0.8
#: 达到上限的这个倍数 → 中止任务（慢/多是能力问题，失控才是任务问题）。
HARD_RATIO = 2.0

#: 看门狗轮询间隔（秒）。小一点才能「卡住很快就被看见」。
STALL_TICK_S = 0.2
#: 等待超过这个秒数才算「卡住」，开始产出 stall 事件（避免刷屏）。
STALL_REPORT_S = 3.0
#: 卡住后再次上报的间隔（秒）。
STALL_REPORT_EVERY_S = 5.0

LEVEL_OK = "ok"
LEVEL_WARN = "warn"
LEVEL_ABORT_TURN = "abort_turn"
LEVEL_ABORT_TASK = "abort_task"

_LEVEL_ORDER = {
    LEVEL_OK: 0, LEVEL_WARN: 1,
    LEVEL_ABORT_TURN: 2, LEVEL_ABORT_TASK: 3,
}

#: 机器可读预算标记（放在失败前缀之后）。
BUDGET_MARK = "[预算]"

ENV_TIME = "XLLY_TURN_TIME_BUDGET"
ENV_CALLS = "XLLY_TURN_TOOL_CALLS"
ENV_BYTES = "XLLY_TURN_OUTPUT_BYTES"

#: i18n key 清单（本轮 i18n 文件被冻结，key 另存 I18N-KEYS.md；
#: 缺失时 `_t()` 退回内置中文，回执仍带失败前缀）。
I18N_KEYS = (
    "turn_budget.stall",
    "turn_budget.warn",
    "turn_budget.abort_turn",
    "turn_budget.abort_task",
    "turn_budget.bytes_truncated",
    "turn_budget.tool_timeout",
)


# ── 配置解析 ──────────────────────────────────────────────────
def _env_float(name):
    """读环境变量里的数字；缺失/非法返回 None（不把脏值当 0 覆盖默认）。"""
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _cfg_float(attr, default):
    try:
        from .. import config
        v = getattr(config, attr, None)
        if v is None:
            return float(default)
        return float(v)
    except Exception:                                        # noqa: BLE001
        return float(default)


def _resolve(env_name, attr, default):
    """环境变量 > config 属性 > 内置默认；负数一律当 0（关）。"""
    v = _env_float(env_name)
    if v is None:
        v = _cfg_float(attr, default)
    return v if v > 0 else 0.0


def resolve_limits():
    """解析三个维度的当前上限（0 = 该维度关闭）。"""
    return {
        "time_s": _resolve(ENV_TIME, "TURN_TIME_BUDGET", DEFAULT_TIME_S),
        "tool_calls": _resolve(ENV_CALLS, "MAX_TOOL_CALLS_PER_TURN",
                               DEFAULT_TOOL_CALLS),
        "output_bytes": _resolve(ENV_BYTES, "TURN_OUTPUT_BYTES",
                                 DEFAULT_OUTPUT_BYTES),
    }


def classify(used, limit):
    """按「已用 / 上限」给出一档级别。limit<=0 表示该维度关闭。"""
    try:
        used = float(used)
        limit = float(limit)
    except (TypeError, ValueError):
        return LEVEL_OK
    if limit <= 0:
        return LEVEL_OK
    if used >= limit * HARD_RATIO:
        return LEVEL_ABORT_TASK
    if used >= limit:
        return LEVEL_ABORT_TURN
    if used >= limit * WARN_RATIO:
        return LEVEL_WARN
    return LEVEL_OK


def _t(key, default, **kw):
    """取译文；缺条目（`t()` 原样返回 key 或抛异常）时退回内置中文。"""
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


def _truncate_utf8(text, max_bytes):
    """按 UTF-8 字节截断，保证不切出半个字符。"""
    raw = str(text).encode("utf-8", "replace")
    if len(raw) <= max_bytes:
        return str(text)
    return raw[:max_bytes].decode("utf-8", "ignore")


def _call_name(tc):
    try:
        return str((tc.get("function") or {}).get("name") or "?")
    except Exception:                                        # noqa: BLE001
        return "?"


def _call_args(tc):
    try:
        raw = (tc.get("function") or {}).get("arguments") or "{}"
        return json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    except Exception:                                        # noqa: BLE001
        return {}


def _doing(tc):
    """「停下时正在做什么」：工具名 + 参数预览。"""
    name = _call_name(tc)
    args = _call_args(tc)
    try:
        preview = json.dumps(args, ensure_ascii=False, sort_keys=True)
    except Exception:                                        # noqa: BLE001
        preview = str(args)
    if len(preview) > 120:
        preview = preview[:117] + "..."
    return "%s(%s)" % (name, preview)


class Gate:
    """次数预算的裁决结果。

    `execute` 是要真正下发的调用（当前实现为一刀切：本批超限就整批不下发，
    保证工具批次语义完整）；`blocked` 是被预算拦下、需要合成回执的调用；
    `stop_text` 非空时调用方应把结果写回历史后结束本轮。
    """

    __slots__ = ("execute", "blocked", "stop_text", "level", "reason",
                 "dimension", "used", "limit")

    def __init__(self, execute=None, blocked=None, stop_text="",
                 level=LEVEL_OK, reason="", dimension="", used=0, limit=0):
        self.execute = list(execute or [])
        self.blocked = list(blocked or [])
        self.stop_text = stop_text
        self.level = level
        self.reason = reason
        self.dimension = dimension
        self.used = used
        self.limit = limit


class TurnBudget:
    """一轮 run_agent 的预算账本 + 串行工具看门狗。"""

    def __init__(self, limits=None, hook=None, clock=None):
        lim = dict(limits or resolve_limits())
        self.time_limit = float(lim.get("time_s") or 0)
        self.calls_limit = float(lim.get("tool_calls") or 0)
        self.bytes_limit = float(lim.get("output_bytes") or 0)
        self.hook = hook
        self._clock = clock or time.monotonic
        self._started = self._clock()
        self._paused_at = None
        self._paused_total = 0.0
        self._lock = threading.RLock()

        # 累计量
        self.tool_calls = 0
        self.output_bytes = 0

        # 级别与停止说明
        self.level = LEVEL_OK
        self.reason = ""
        self._stop_text = ""
        self._warned = set()

    # ── 时间记账 ─────────────────────────────────────────────
    def active_seconds(self):
        """**不计用户等待**的活跃时长。"""
        now = self._clock()
        paused = (now - self._paused_at) if self._paused_at is not None else 0.0
        return max(0.0, now - self._started - self._paused_total - paused)

    def pause(self):
        """暂停计时（等用户）。可重入：重复 pause 只认第一次。"""
        with self._lock:
            if self._paused_at is None:
                self._paused_at = self._clock()

    def resume(self):
        """恢复计时，把暂停区间记入 `_paused_total`。"""
        with self._lock:
            if self._paused_at is not None:
                self._paused_total += self._clock() - self._paused_at
                self._paused_at = None

    # ── 事件 ─────────────────────────────────────────────────
    def _emit(self, event, data):
        hook = self.hook
        if not hook:
            return
        try:
            from .turn_io import _emit as _e
            _e(hook, event, data)
            return
        except Exception as _e:                              # noqa: BLE001
            _qnote(_e, "turn_budget:emit")
        try:
            hook(event, data)
        except Exception as _e:                              # noqa: BLE001
            _qnote(_e, "turn_budget:emit.raw")

    def _raise(self, level, dimension, reason, used, limit):
        """级别只升不降；同一维度同一级别只告警一次。"""
        if _LEVEL_ORDER.get(level, 0) <= _LEVEL_ORDER.get(self.level, 0):
            return
        with self._lock:
            self.level = level
            self.reason = reason
        if level == LEVEL_WARN:
            key = (dimension, level)
            if key in self._warned:
                return
            self._warned.add(key)
        text = _t("turn_budget.warn",
                  "本轮预算接近上限：{dimension} 已用 {used}/{limit}",
                  dimension=dimension, used=used, limit=limit)
        if level == LEVEL_ABORT_TASK:
            text = _t("turn_budget.abort_task",
                      "单轮预算严重超限（{dimension} {used}/{limit}），已中止任务",
                      dimension=dimension, used=used, limit=limit)
        elif level == LEVEL_ABORT_TURN:
            text = _t("turn_budget.abort_turn",
                      "本轮预算已用尽（{dimension} {used}/{limit}），将中止本轮",
                      dimension=dimension, used=used, limit=limit)
        self._emit("warning", {"text": text, "kind": "turn_budget",
                               "dimension": dimension, "level": level,
                               "used": used, "limit": limit})
        self._emit("turn_budget", {"phase": level, "dimension": dimension,
                                   "reason": reason, "used": used,
                                   "limit": limit})

    # ── 时间维度 ─────────────────────────────────────────────
    def check_time(self, step=0):
        """检查时间预算；到线就写入停止说明（调用方据此收束）。"""
        if self.time_limit <= 0:
            return self.level
        used = self.active_seconds()
        lv = classify(used, self.time_limit)
        if lv == LEVEL_OK:
            return self.level
        self._raise(lv, "time", "time", round(used, 3), self.time_limit)
        if lv >= LEVEL_ABORT_TURN and not self._stop_text:
            self._stop_text = (
                "[超时] %s 本轮时间预算 %s 秒已用尽（实际活跃 %s 秒），"
                "已中止本轮；这不是工具报错，是单轮总预算到线。"
                % (BUDGET_MARK, _num(self.time_limit), _num(used)))
        return self.level

    # ── 次数维度 ─────────────────────────────────────────────
    def before_tools(self, tool_calls, step=0):
        """次数预算闸：执行前判，超限则整批不下发并给出停止说明。"""
        calls = list(tool_calls or [])
        if not calls:
            return Gate()
        limit = self.calls_limit
        if limit <= 0:
            self.tool_calls += len(calls)
            return Gate(execute=calls)
        used = self.tool_calls
        planned = len(calls)
        if used + planned <= limit:
            self.tool_calls += planned
            lv = classify(self.tool_calls, limit)
            if lv == LEVEL_WARN:
                self._raise(LEVEL_WARN, "tool_calls", "tool_calls",
                            self.tool_calls, limit)
            return Gate(execute=calls)

        lv = classify(used + planned, limit)
        dimension = "tool_calls"
        doing = _doing(calls[0]) if calls else "?"
        self._raise(lv, dimension, "tool_calls", used + planned, limit)
        text = (
            "[!!] %s 本轮工具调用次数达到上限 %s 次（已执行 %s 次，本批计划 "
            "%s 次），已中止本轮。停下时正要执行：%s"
            % (BUDGET_MARK, _num(limit), _num(used), _num(planned), doing))
        levels = LEVEL_ABORT_TASK if lv >= LEVEL_ABORT_TASK else LEVEL_ABORT_TURN
        with self._lock:
            if not self._stop_text:
                self._stop_text = text
            if _LEVEL_ORDER[levels] > _LEVEL_ORDER[self.level]:
                self.level = levels
                self.reason = "tool_calls"
        blocked = [_synth(tc, text) for tc in calls]
        return Gate(execute=[], blocked=blocked, stop_text=text,
                    level=levels, reason="tool_calls",
                    dimension=dimension, used=used + planned, limit=limit)

    # ── 字节维度 ─────────────────────────────────────────────
    def enforce_bytes(self, results, step=0):
        """按单轮总字节预算截断工具输出，并保留完整输出的回读路径。

        计数口径是**工具原始输出**（截断前），因为「工具无限输出」要拦的是
        产出量本身；截断只是把已经产出的东西折叠起来，不能假装它没发生。
        """
        results = list(results or [])
        limit = self.bytes_limit
        if limit <= 0 or not results:
            return results
        out = []
        for item in results:
            try:
                tc_id, name, args, result = item[0], item[1], item[2], item[3]
            except Exception:                                # noqa: BLE001
                out.append(item)
                continue
            text = result if isinstance(result, str) else str(result)
            size = len(text.encode("utf-8", "replace"))
            remaining = max(0.0, limit - self.output_bytes)
            if size <= remaining:
                self.output_bytes += size
                out.append(item)
                continue

            # 超预算：先把级别算在**原始字节**上，再截断 + 落盘
            lv = classify(self.output_bytes + size, limit)
            self.output_bytes = min(limit, self.output_bytes + size)
            path = _save_full(name, text)
            kept = _truncate_utf8(text, int(remaining))
            note = _t(
                "turn_budget.bytes_truncated",
                "工具 {tool} 输出 {total} 字节，本轮剩余 {kept} 字节；"
                "完整输出：{path}（可用 read_file 回读）",
                tool=name, total=size, kept=int(remaining),
                path=path or "（未能落盘）")
            body = "[!!] %s %s\n%s" % (BUDGET_MARK, note, kept)
            self._raise(lv, "output_bytes", "output_bytes",
                        self.output_bytes, limit)
            if lv >= LEVEL_ABORT_TURN and not self._stop_text:
                self._stop_text = (
                    "[!!] %s 本轮工具输出总量达到上限 %s 字节，已中止本轮。"
                    "停下时正在处理的工具：%s；完整输出已落盘：%s"
                    % (BUDGET_MARK, _num(limit), name,
                       path or "（未能落盘）"))
            out.append((tc_id, name, args, body))
        return out

    # ── 工具批次的看门狗执行 ─────────────────────────────────
    def run_tools(self, executor, tool_calls, step=0):
        """在可中断观测点里执行一批工具。

        语义边界：
        · 含交互式工具（`ask_user` 等）→ **调用线程直接执行**，时间预算暂停，
          不加看门狗（等用户不是 agent 失控）；
        · 其它批次 → 在守护线程里执行，外层看门狗盯「单工具上限 / 本轮时间」；
          到点放弃等待，合成 `[超时] [预算]` 回执，不假装工具已终止。
        """
        calls = list(tool_calls or [])
        if not calls:
            return []

        names = [_call_name(tc) for tc in calls]
        interactive = any(_is_interactive(n) for n in names)
        if interactive:
            self.pause()
            try:
                return list(executor(calls) or [])
            finally:
                self.resume()

        # 单工具上限：取本批里最紧的那个（交互式已在上方排除）
        per_tool = _batch_tool_limit(names)
        state = {"why": "", "waited": 0.0}
        box = {"results": None, "error": None}

        # 传播 trace 上下文（executor 内部再进子线程时用得到）
        try:
            from ..trace import recorder as _tr
            trace_ctx = _tr.current_context()
        except Exception:                                    # noqa: BLE001
            trace_ctx = None

        # [2026-11-13 P0-3] 还要传播**全部 ContextVar**：子 Agent 的工具作用域
        # （白名单 / 深度禁调）挂在 contextvar 上，而裸 ``threading.Thread`` 起的是
        # 空上下文 —— 护栏静默失效后工具退回权限层被拒，回执从「已到嵌套上限」
        # 变成「风险超过上限」，看起来像权限问题，实际是作用域丢了。
        # 探针实测（work/probe_tool_scope_ctx.py）：同线程 deny_reason 有值，
        # run_tools 内为空串。
        try:
            call_ctx = contextvars.copy_context()
        except Exception:                                    # noqa: BLE001
            call_ctx = None

        def _invoke():
            return (call_ctx.run(executor, calls)
                    if call_ctx is not None else executor(calls))

        def _work():
            try:
                if trace_ctx:
                    from ..trace import recorder as _tr2
                    with _tr2.adopt(trace_ctx):
                        box["results"] = _invoke()
                else:
                    box["results"] = _invoke()
            except BaseException as e:                       # noqa: BLE001
                box["error"] = e

        th = threading.Thread(target=_work, daemon=True,
                              name="turn-tools-%s" % (names[0] if names else "?"))
        th.start()

        t_start = self._clock()
        deadlines = {}
        if per_tool > 0:
            deadlines["tool_timeout"] = t_start + per_tool
        if self.time_limit > 0:
            remain = self.time_limit - self.active_seconds()
            deadlines["time"] = t_start + max(0.0, remain)
        wd = _Watchdog(self, names, step, deadlines, state)
        wd.start()
        try:
            while th.is_alive():
                th.join(STALL_TICK_S)
                # 到点判定放在**等待中的主线程**上：看门狗线程只负责上报
                # 「卡住了」，即使它被调度饿死，主线程也会按时放弃等待。
                why = state.get("why") or _hit_deadline(
                    deadlines, self._clock())
                if why:
                    state["why"] = why
                    state["waited"] = self._clock() - t_start
                    break
        finally:
            wd.stop()

        if not th.is_alive():
            if box.get("error") is not None:
                raise box["error"]
            return list(box.get("results") or [])

        # 放弃等待：结果不可用，按 [超时] 语义合成回执
        why = state.get("why") or "tool_timeout"
        waited = float(state.get("waited") or 0.0)
        doing = _doing(calls[0])
        if why == "time":
            self.check_time(step)
            text = (
                "[超时] %s 本轮时间预算 %s 秒已用尽（已等待约 %s 秒），已中止本轮。"
                "停下时正在执行：%s；该工具可能仍在后台运行，不要原样重发。"
                % (BUDGET_MARK, _num(self.time_limit), _num(waited), doing))
            with self._lock:
                if not self._stop_text:
                    self._stop_text = text
                if _LEVEL_ORDER[LEVEL_ABORT_TURN] > _LEVEL_ORDER[self.level]:
                    self.level = LEVEL_ABORT_TURN
                    self.reason = "time"
        else:
            text = _t(
                "turn_budget.tool_timeout",
                "[超时] 工具 {tool} 超过 {seconds} 秒未返回（串行看门狗）；"
                "任务可能仍在后台运行，不要原样重发",
                tool=doing, seconds=_num(per_tool))
            text = "[超时] %s %s" % (BUDGET_MARK, text.lstrip("[超时] ").strip())
        self._emit("turn_budget", {"phase": "abort", "dimension": why,
                                   "tool": names, "waited_s": round(waited, 3),
                                   "step": int(step) + 1})
        return [_synth(tc, text) for tc in calls]

    # ── 收尾 ─────────────────────────────────────────────────
    def should_abort_turn(self):
        return (_LEVEL_ORDER.get(self.level, 0)
                >= _LEVEL_ORDER[LEVEL_ABORT_TURN])

    def stop_text(self):
        return self._stop_text

    def snapshot(self):
        """给日志/测试的只读快照。"""
        return {
            "level": self.level,
            "reason": self.reason,
            "active_s": round(self.active_seconds(), 3),
            "tool_calls": self.tool_calls,
            "output_bytes": self.output_bytes,
            "limits": {"time_s": self.time_limit,
                       "tool_calls": self.calls_limit,
                       "output_bytes": self.bytes_limit},
            "stop": bool(self._stop_text),
        }


class _Watchdog(threading.Thread):
    """外层看门狗：只观测、只上报、只置停止原因，不碰工具语义。"""

    def __init__(self, budget, names, step, deadlines, state):
        super().__init__(daemon=True, name="turn-watchdog")
        self._b = budget
        self._names = list(names or [])
        self._step = int(step or 0)
        self._deadlines = dict(deadlines or {})
        self._state = state
        self._stop_evt = threading.Event()
        # 注意：不能叫 `_started` —— Thread 内部已经用这个名字存 Event。
        self._t0 = budget._clock()
        self._last_report = -1.0

    def stop(self):
        self._stop_evt.set()

    def run(self):
        while not self._stop_evt.wait(STALL_TICK_S):
            now = self._b._clock()
            waited = now - self._t0
            if waited >= STALL_REPORT_S and (
                    self._last_report < 0
                    or waited - self._last_report >= STALL_REPORT_EVERY_S):
                self._last_report = waited
                tool = self._names[0] if len(self._names) == 1 else \
                    "%s 等 %d 个" % (self._names[0], len(self._names))
                text = _t("turn_budget.stall",
                          "正在等待工具 {tool}（第 {step} 步，已等 {seconds} 秒），"
                          "它还没有返回",
                          tool=tool, step=self._step + 1,
                          seconds=_num(waited))
                # [2026-11-15 修·工具刷屏] 等待提示是**状态**不是历史事件：
                # 旧实现每 5 秒发一条纯文本 note，TUI 逐条 append，同一件事
                # 被写成 9 行（只有秒数不同），把对话顶走。这里补结构化字段
                # `live`/`waited_s`/`step`，让消费端能原地刷新同一行；
                # `text` 保留给 CLI 等按纯文本渲染的消费端（行为不变）。
                self._b._emit("note", {
                    "text": text,
                    "live": "tool_wait",
                    "tool": list(self._names),
                    "waited_s": round(waited, 3),
                    "step": self._step + 1})
                self._b._emit("turn_budget", {
                    "phase": "stall", "tool": self._names,
                    "waited_s": round(waited, 3), "step": self._step + 1,
                    "phase_name": "waiting_tool"})
            for why, deadline in self._deadlines.items():
                if now >= deadline:
                    self._state["why"] = why
                    self._state["waited"] = waited
                    return


# ── 给轮次循环的三个单行接线点 ────────────────────────────────
def turn_gate(state, msg, hook, history, step,
              emit_append=None, autosave=None):
    """工具执行前的次数/时间闸。返回停止说明（空串 = 继续）。

    预算对象在第一次工具阶段惰性挂到 `state` 上（同一轮跨 step 复用）；
    构造/记账失败一律 fail-soft，交回原有 `_tool_budget_stop` 兜底。
    """
    try:
        if not state:
            return ""
        tb = state.get("turn_budget")
        if tb is None:
            tb = TurnBudget(hook=hook)
            state["turn_budget"] = tb
        elif getattr(tb, "hook", None) is None:
            tb.hook = hook
        gate = tb.before_tools((msg or {}).get("tool_calls") or [], step)
        if gate.blocked and emit_append and autosave:
            emit_append(hook, gate.blocked, history)
            autosave(history, step, gate.blocked)
        if gate.stop_text:
            return gate.stop_text
        tb.check_time(step)
        if tb.should_abort_turn():
            return tb.stop_text() or "（本轮预算已用尽）"
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "turn_budget:turn_gate")
    return ""


def turn_exec(state, executor, msg, step):
    """在预算的看门狗与字节闸里执行一批工具；无预算时行为完全不变。"""
    tool_calls = (msg or {}).get("tool_calls") or []
    tb = (state or {}).get("turn_budget")
    if tb is None:
        return executor(tool_calls)
    return tb.enforce_bytes(tb.run_tools(executor, tool_calls, step), step)


def turn_done(state, decision):
    """收尾：决策（暂停/追问）优先；否则把预算停止说明交还调用方。"""
    if decision:
        return decision
    tb = (state or {}).get("turn_budget")
    if tb is not None and tb.should_abort_turn():
        return tb.stop_text() or "（本轮预算已用尽）"
    return None


# ── 小工具 ────────────────────────────────────────────────────
def _hit_deadline(deadlines, now):
    """返回第一个已到线的原因（time / tool_timeout）；没有返回空串。"""
    for why, deadline in (deadlines or {}).items():
        if now >= deadline:
            return why
    return ""


def _num(v):
    try:
        return "%.3g" % float(v)
    except (TypeError, ValueError):
        return "?"


def _is_interactive(name):
    try:
        from ..tools.timeout_policy import is_interactive_tool
        return bool(is_interactive_tool(name))
    except Exception:                                        # noqa: BLE001
        return False


def _batch_tool_limit(names):
    """本批的看门狗上限（秒，0=不设）。取最紧的那个。"""
    vals = []
    for n in names:
        try:
            from ..tools.timeout_policy import serial_watchdog_limit
            vals.append(float(serial_watchdog_limit(n)))
        except Exception:                                    # noqa: BLE001
            return 0.0
    vals = [v for v in vals if v > 0]
    return min(vals) if vals else 0.0


def _synth(tc, text):
    """合成一条与真实结果同构的四元组（call_id 必须保留，否则配对断裂）。"""
    return (tc.get("id") or "", _call_name(tc), _call_args(tc), text)


def _save_full(name, text):
    """把完整输出原子落盘，返回路径；失败返回空串（回执里会如实说明）。"""
    try:
        from .turn_io import _long_output_path
        path = _long_output_path(name, text)
        from ..utils.io import save_text
        ok, _why = save_text(path, text)
        return path if ok else ""
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "turn_budget:save_full")
        return ""
