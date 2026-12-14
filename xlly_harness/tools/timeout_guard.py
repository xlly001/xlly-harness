# -*- coding: utf-8 -*-
"""工具执行保护：超时兜底 + 在途互斥 + 指标（2026-11-03）。

从 `registry` 抽出（registry 已顶到 1200 行文件预算）。口径见各函数：

· `tool_timeout_limit`：自申报 `@tool(timeout=)` > agent 长跑表；都没有=0；
· `call_with_timeout`：守护线程跑工具，线程真正结束时清在途登记；
· `run_tool_body`：真执行 + 指标 + 超时放弃等待 + 同名在途拒绝（防重跑）。
"""
from __future__ import annotations

import threading
import time


def tool_timeout_limit(fn, name):
    """工具声明的执行上限（秒）：自申报 > agent 长跑表；都不声明返回 0。

    [2026-11-03 工具超时兜底] 之前这些声明只被 `agent/parallel_tools` 用，
    **串行 registry.execute 完全不生效** —— 直接调用（内部 trusted 记账、
    工具间互调、路由调用）时卡住的工具会无限期阻塞。这里让串行 execute 也认
    同一套声明；未声明的工具保持原行为（不套线程，避免影响依赖主线程/交互
    输入的工具，也避免给绝大多数快工具平白加线程）。
    """
    try:
        v = getattr(fn, "_tool_timeout", None)
        if v is not None:
            limit = float(v)
            return limit if limit > 0 else 0.0
        from .timeout_policy import longrun_timeout
        return max(0.0, longrun_timeout(name))
    except Exception:                                        # noqa: BLE001
        return 0.0


def call_with_timeout(fn, args, limit, name=""):
    """在守护线程里跑工具；返回 (是否已结束, box{out/err})。

    超时后线程无法被杀（Python 无强制终止），只能**放弃等待**并如实说明；
    工具的副作用由各工具自己保证幂等/可恢复，这里不假装"已中断"。
    线程真正结束时清掉在途登记（`tools/inflight`），让该工具重新可调用。
    """
    box = {}

    def _target():
        try:
            box["out"] = str(fn(**args))
        except BaseException as e:                           # noqa: BLE001
            box["err"] = e
        finally:
            try:
                from . import inflight as _if
                _if.end(name)
            except Exception:                                # noqa: BLE001
                pass

    th = threading.Thread(target=_target, daemon=True,
                          name="tool-exec-%s" % getattr(fn, "__name__", "fn"))
    th.start()
    th.join(limit)
    return (not th.is_alive()), box


def record_metric(name, t0, ok, err=""):
    """记一笔工具指标（失败不影响主流程）。"""
    try:
        from . import metrics as _tm
        _tm.record(name, time.perf_counter() - t0, ok, err)
    except Exception:                                        # noqa: BLE001
        pass


def run_tool_body(name, fn, args):
    """真正执行 + 指标 + 超时兜底 + 在途互斥 + 重复调用提示。

    返回 str（成功/超时/忙碌说明）；异常照旧抛出（附带 `_repeat_n` 属性，
    由 execute 格式化时补提示）。超时是**放弃等待**而不是中断：明确告诉
    调用方任务仍在后台跑；同一工具在途期间再次调用直接拒绝（不重跑长任务）。
    重复调用只在**真正执行**时计数（[忙碌] 拒绝不算一次执行）。
    """
    _t0 = time.perf_counter()
    _limit = tool_timeout_limit(fn, name)
    if _limit:
        from . import inflight as _if
        _busy = _if.begin(name, _limit,
                          args_hint=str(args)[:80] if args else "")
        if _busy is not None:
            record_metric(name, _t0, False, "busy")
            return ("[忙碌] 工具 %s 上一次调用仍在后台运行（已 %.1fs，上限 %.3gs）；"
                    "不要重复执行，稍后查状态或缩小范围"
                    % (name, time.time() - float(_busy.get("started") or 0),
                       _limit))
    # [2026-11-03 防死循环] 真正执行才计数（忙碌拒绝不算）
    _rep_n = 0
    try:
        from . import repeats as _rp
        _sig, _rep_n = _rp.note(name, args)
    except Exception:                                        # noqa: BLE001
        _rep_n = 0

    def _hint(out):
        try:
            if _rep_n >= 3 and isinstance(out, str) and out:
                from . import repeats as _rp2
                return out + _rp2.hint_text(name, int(_rep_n))
        except Exception:                                    # noqa: BLE001
            pass
        return out

    if _limit:
        _done, _box = call_with_timeout(fn, args, _limit, name=name)
        if not _done:
            record_metric(name, _t0, False, "timeout")
            return _hint("[超时] 工具 %s 超过 %.3gs 未返回；任务仍在后台运行，"
                         "不要原样重发（先确认它在做什么/是否已生效）"
                         % (name, _limit))
        if "err" in _box:
            record_metric(name, _t0, False, "执行异常")
            try:
                _box["err"]._repeat_n = int(_rep_n)
            except Exception:                                # noqa: BLE001
                pass
            raise _box["err"]
        _out = _box.get("out")
    else:
        try:
            _out = str(fn(**args))
        except Exception as e:
            record_metric(name, _t0, False, "执行异常")
            try:
                e._repeat_n = int(_rep_n)
            except Exception:                                # noqa: BLE001
                pass
            raise
    record_metric(name, _t0, True)
    return _hint(_out)
