"""批量任务执行器（0.28 新增）。

设计要点
--------
**可注入的 run_step**：`run_batch(parsed, run_step=...)` 里的 run_step 是一个
`(step_text, index) -> 任意` 的函数。默认实现才去 `import run_agent`（延迟导入，
只有真的跑批量时才会碰到模型）。测试传一个假的 run_step 就能把「顺序、出错策略、
重试、确认闸门」全部跑一遍，**不花一分钱 token、不需要 API key**。

on_error 三态
  abort     第一个失败就停（默认，最保守）
  continue  失败也往下走，最后汇总
  retry     每个子任务最多重试 config/文件里给的 retry 次，仍失败再按 abort 处理

confirm: high
  在**动第一个子任务之前**调
  `safety.double_confirm.require("batch_run", {...}, reason="批量任务脚本")`，
  用户不点头就整批不跑。这是"批量"这种一次性影响很多文件的动作该有的闸门。
"""

from __future__ import annotations

import time

from .. import config
from ..quiet import note as _qnote

#: 单个子任务能写进日志的结果预览长度（防止一条超长输出把进度文件撑爆）
_PREVIEW = 200
#: require() 里给用户看的说明
_CONFIRM_REASON = "批量任务脚本"


def _preview(text, limit=_PREVIEW):
    s = "" if text is None else str(text)
    s = s.replace("\r\n", "\n").replace("\n", " [换行] ")
    return s if len(s) <= limit else s[:limit] + " …"


def _ok_of(output):
    """按 registry.ERR_PREFIXES 判成功/失败；判定失败时保守当成功。"""
    if isinstance(output, BaseException):
        return False
    try:
        from ..tools.registry import result_ok
        return bool(result_ok(output))
    except Exception:                                   # noqa: BLE001
        return True


def _guard_step(fn, text, index):
    """单个子任务的一次尝试。把「抛异常」和「返回错误串」归一成 done/error。"""
    try:
        res = fn(text, index)
    except Exception as e:                              # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    if _ok_of(res):
        return True, ("" if res is None else str(res))
    return False, ("" if res is None else str(res))


def _default_run_step(text, index=1):
    """默认执行方式：起一轮真正的 agent 对话来干这件事（延迟导入模型层）。"""
    from ..agent.loop import run_agent
    sys_prompt = ("你是批量任务执行器。只完成下面这一个子任务，做完给一句简洁结论。"
                  "不要提问，不要做清单之外的事。")
    try:
        from ..agent.prompt import build_system_prompt
        sys_prompt = build_system_prompt()
    except Exception as _e:                                   # noqa: BLE001
        _qnote(_e, "batch/runner.py:70")
    history = [{"role": "system", "content": sys_prompt},
               {"role": "user", "content": f"子任务 {index}：{text}"}]
    res = run_agent(text, history)
    return _final_text(res)


def _final_text(res):
    """run_agent 的返回值形态不止一种，统一抽成文本。"""
    if res is None:
        return ""
    if isinstance(res, str):
        return res
    if isinstance(res, dict):
        for k in ("content", "text", "result", "output", "reply"):
            v = res.get(k)
            if isinstance(v, str) and v.strip():
                return v
        return str(res)
    if isinstance(res, (list, tuple)):
        # (history, text) 之类的常见返回
        for item in reversed(list(res)):
            if isinstance(item, str) and item.strip():
                return item
            if isinstance(item, dict):
                return _final_text(item)
        return str(res)
    return str(res)


# ── 断点持久化（可选依赖：storage/task_checkpoint.py 由队友并行开发）──

def _ckpt():
    """取 task_checkpoint 模块；不存在返回 None。"""
    try:
        from ..storage import task_checkpoint as tc
    except Exception:                                   # noqa: BLE001
        return None
    for fn_name in ("save_progress", "save"):
        fn = getattr(tc, fn_name, None)
        if callable(fn):
            return tc
    return None


def _ckpt_save(task_id, payload):
    tc = _ckpt()
    if tc is None:
        return False
    for fn_name in ("save_progress", "save"):
        fn = getattr(tc, fn_name, None)
        if not callable(fn):
            continue
        try:
            fn(task_id, payload)
            return True
        except TypeError:
            try:
                fn(task_id=task_id, payload=payload)
                return True
            except Exception:                           # noqa: BLE001
                continue
        except Exception as e:                          # noqa: BLE001
            _qnote(e, "batch/runner:checkpoint")
            return False
    return False


def _ckpt_load(task_id):
    tc = _ckpt()
    if tc is None:
        return None
    for fn_name in ("load_progress", "load"):
        fn = getattr(tc, fn_name, None)
        if not callable(fn):
            continue
        try:
            return fn(task_id)
        except Exception:                               # noqa: BLE001
            return None
    return None


# ── 主流程 ────────────────────────────────────────────────

def run_batch(parsed, run_step=None, task_id=None, progress=None,
              approved=False):
    """顺序执行一份已解析的批量任务。

    参数
      parsed    parser.parse() 的结果（steps 必须非空）
      run_step  可注入的 (text, index) -> 结果；默认起真 agent
      task_id   进度记录的 id；不给就按时间生成一个
      progress  可选回调 (event: str, data: dict)，用于 CLI/UI 实时显示
      approved  调用方已经替用户确认过（CLI 的 --yes），跳过一次确认

    返回 {"task","total","done","failed","stopped","results":[...],"task_id"}
    """
    p = parsed if isinstance(parsed, dict) else {}
    steps, task_name, on_error, max_attempts = _batch_meta(p)

    if not task_id:
        task_id = "batch-%s" % time.strftime("%Y%m%d-%H%M%S")

    out = {"task": task_name, "total": len(steps), "done": 0, "failed": 0,
           "stopped": False, "results": [], "task_id": task_id,
           "errors": list(p.get("errors") or []), "checkpoint": False}

    def _emit(event, data):
        if callable(progress):
            try:
                progress(event, data)
            except Exception as e:                      # noqa: BLE001
                _qnote(e, "batch/runner:progress")

    # 1) 解析阶段就有的问题（0 子任务 / 超上限 / 头部写错）与 2) 高危确认闸门
    if not _preflight(steps, out, p, task_name, approved, _emit):
        return out

    # 3) 断点：能读就接着上次没跑完的地方跑
    done_before = _resume_done(task_id, _emit)
    fn = run_step if callable(run_step) else _default_run_step
    _run_steps(steps, fn, on_error, max_attempts, done_before, out, _emit,
               task_id, task_name)

    try:
        out["checkpoint"] = _ckpt() is not None
    except Exception:                                   # noqa: BLE001
        out["checkpoint"] = False
    _emit("end", {"done": out["done"], "failed": out["failed"],
                  "stopped": out["stopped"]})
    return out


def _batch_meta(p) -> tuple:
    """解析批量头：步数/任务名/错误策略/最大尝试次数（非法值一律回落默认）。"""
    steps = [str(s) for s in (p.get("steps") or [])]
    task_name = str(p.get("task") or "")
    on_error = str(p.get("on_error") or "abort").lower()
    if on_error not in ("abort", "continue", "retry"):
        on_error = "abort"
    try:
        retry = max(0, int(p.get("retry") or 0))
    except (TypeError, ValueError):
        retry = 0
    max_attempts = (retry + 1) if on_error == "retry" else 1
    return steps, task_name, on_error, max_attempts


def _preflight(steps, out, p, task_name, approved, emit) -> bool:
    """解析期问题与高危确认闸门；返回 False 表示调用方应立即返回 out。"""
    # 1) 解析阶段就有的问题（0 子任务 / 超上限 / 头部写错） -> 一个都不跑
    if not steps:
        out["errors"] = out["errors"] or ["没有可执行的子任务"]
        out["stopped"] = True
        emit("stop", {"reason": "no-steps"})
        return False

    # 2) 高危确认闸门（在第一个子任务之前）
    if (p.get("confirm") or "normal") == "high" and not approved:
        try:
            from ..safety import double_confirm
            ok, msg = double_confirm.require(
                "batch_run", {"task": task_name, "steps": len(steps)},
                reason=_CONFIRM_REASON)
        except Exception as e:                          # noqa: BLE001
            ok, msg = False, f"确认通道异常：{type(e).__name__}: {e}"
        if not ok:
            out["stopped"] = True
            out["denied"] = True
            out["message"] = msg
            out["errors"] = list(out["errors"]) + [f"确认未通过：{msg}"]
            emit("stop", {"reason": "confirm-denied", "message": msg})
            return False
        emit("confirmed", {"message": msg})
    return True


def _resume_done(task_id, emit) -> int:
    """断点：能读就接着上次没跑完的地方跑；读不到/坏值按 0。"""
    done_before = 0
    prev = _ckpt_load(task_id)
    if isinstance(prev, dict):
        try:
            done_before = max(0, int(prev.get("done") or 0))
        except (TypeError, ValueError):
            done_before = 0
        if done_before:
            emit("resume", {"done": done_before})
    return done_before


def _run_steps(steps, fn, on_error, max_attempts, done_before, out, emit,
               task_id, task_name) -> None:
    """逐个跑子任务：重试/中止/继续、进度事件与断点保存。"""
    for i, text in enumerate(steps):
        idx = i + 1
        if idx <= done_before:                          # 上次已经做过的跳过
            out["results"].append({"index": idx, "step": text,
                                   "status": "skipped", "attempts": 0,
                                   "elapsed": 0.0, "output": ""})
            out["done"] += 1
            continue

        emit("step_start", {"index": idx, "total": len(steps), "step": text})
        rec = {"index": idx, "step": text, "status": "running",
               "attempts": 0, "elapsed": 0.0, "output": ""}
        out["results"].append(rec)

        t0 = time.time()
        ok, output = False, ""
        for attempt in range(max_attempts):
            rec["attempts"] = attempt + 1
            ok, output = _guard_step(fn, text, idx)
            if ok or attempt + 1 >= max_attempts or on_error != "retry":
                break
            emit("retry", {"index": idx, "attempt": attempt + 1,
                           "of": max_attempts, "output": _preview(output)})
        rec["elapsed"] = round(time.time() - t0, 3)
        rec["output"] = _preview(output)
        rec["status"] = "done" if ok else "failed"

        if ok:
            out["done"] += 1
            emit("step_done", {"index": idx, "elapsed": rec["elapsed"],
                               "output": rec["output"]})
        else:
            out["failed"] += 1
            emit("step_failed", {"index": idx, "output": rec["output"]})

        _ckpt_save(task_id, {"task": task_name, "total": len(steps),
                             "done": out["done"], "failed": out["failed"],
                             "steps": steps, "results": out["results"],
                             "updated": time.strftime("%Y-%m-%d %H:%M:%S")})

        if not ok and on_error != "continue":
            out["stopped"] = True
            out["stopped_at"] = idx
            out["message"] = (f"第 {idx} 个子任务失败，按 on_error="
                              f"{on_error} 中止" +
                              (f"（已重试 {rec['attempts'] - 1} 次）"
                               if rec["attempts"] > 1 else ""))
            emit("stop", {"reason": "error", "index": idx,
                          "output": rec["output"]})
            break


def batch_enabled():
    """批量功能总开关（config.BATCH_ENABLED）。读不到就当开着。"""
    try:
        return bool(getattr(config, "BATCH_ENABLED", True))
    except Exception:                                   # noqa: BLE001
        return True
