
# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import re
import time
import threading
import subprocess
import shutil
from datetime import datetime
from . import expr as expr_mod
from . import store
from .. import logger
from ..ui import C

CHECK_INTERVAL = 20


def _notify(title, content):
    if shutil.which("termux-notification"):
        try:
            subprocess.run(["termux-notification", "--title", title,
                            "--content", content[:300], "--id", "agent-cron"],
                           check=False, timeout=8)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "scheduler/runner:20")


def _run_task_once(task):
    from ..tools import load_builtin
    from ..tools.registry import execute
    from ..llm.client import stream_completion
    import json as _json

    load_builtin()

    prompt = f"""你是定时任务 Agent。只完成下面这一件事，然后给出简洁结果。
不要提问，不要闲聊。最多调用 5 次工具。

任务：{task['prompt']}"""

    # [2026-10-02] 全过程追踪：把「调了哪些工具、每步返回什么」逐条落盘。
    # 用户反馈「查看完整结果不完整，我要整个开始过程结束」——原来的日志
    # 只有 task_start 和 task_done 两条，中间的干活过程全丢了。
    _tid_key = str(task.get("id") or "task")
    _tr = []
    def _rec(seg):
        _tr.append(seg)
        try:
            from .. import activity as _ac
            _ac.write_task_log(_tid_key, task.get("name", ""), seg)
        except Exception as _e:
            _qnote(_e, "scheduler/runner.py:49")
    
    _rec("---- 定时任务开始 %s ｜ %s ----" % (
         time.strftime("%Y-%m-%d %H:%M:%S"), task.get("name", "")))
    _rec("提示词：\n" + str(task.get("prompt", "")))
    h = [{"role": "system", "content": prompt}]
    for _ in range(5):
        try:
            msg = stream_completion(h, show=False, track=True)
        except Exception as e:
            _rec("---- 定时任务异常 ----")
            return f"[任务失败] {e}"
        h.append(msg)
        if not msg.get("tool_calls"):
            _out0 = msg.get("content") or "(空)"
            _rec("---- 定时任务结束 %s ----" % time.strftime("%H:%M:%S"))
            _rec("最终结果：\n" + str(_out0))
            return _out0
        for tc in msg["tool_calls"]:
            name = tc["function"]["name"]
            try:
                args = _json.loads(tc["function"]["arguments"] or "{}")
            except _json.JSONDecodeError:
                args = {}
            result = execute(name, args)
            # [2026-10-02] 全过程追踪：工具名 + 参数 + 返回都留痕。
            # 参数截 300、结果截 800，够看清"干了什么"，又不撑爆日志。
            _rec("[工具] %s" % name)
            _rec("  参数：%s" % str(args)[:300])
            _rec("  返回：%s" % re.sub(r"\s+", " ", str(result))[:800])
            h.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
    _rec("---- 定时任务结束（达到最大步数）----")
    return "[达到最大步数]"


# ── 异步执行（Super-agent 对齐 P3-C）─────────────────────────
# 为什么改：原来 _tick 在调度线程里同步跑 _run_task_once（可能几分钟），
# 一个长任务会拖住所有后续定时任务，下一轮 tick 也被推迟。
# 现在 tick 只做「到点认领 + 提交线程池」，执行/通知在 worker 线程里完成；
# 同一任务上一轮还在跑时跳过本轮（不堆叠），并发满时整轮跳过并如实记日志。
_EXEC_LOCK = threading.RLock()
_EXECUTOR = None
_RUNNING = {}          # task id -> Future


def _max_workers():
    try:
        from .. import config as _c
        return max(1, int(getattr(_c, "SCHEDULER_MAX_WORKERS", 2) or 2))
    except (TypeError, ValueError):
        return 2


def _executor():
    global _EXECUTOR
    with _EXEC_LOCK:
        if _EXECUTOR is None:
            from concurrent.futures import ThreadPoolExecutor
            _EXECUTOR = ThreadPoolExecutor(
                max_workers=_max_workers(), thread_name_prefix="cron")
        return _EXECUTOR


def _prune_running_locked():
    for tid, fut in list(_RUNNING.items()):
        if fut.done():
            _RUNNING.pop(tid, None)


def running():
    """正在跑的定时任务 id 列表（诊断/测试用）。"""
    with _EXEC_LOCK:
        _prune_running_locked()
        return sorted(_RUNNING)


def _shutdown(wait=False):
    """停掉执行器（前台模式 Ctrl+C / 测试收尾用）。"""
    global _EXECUTOR
    with _EXEC_LOCK:
        ex, _EXECUTOR = _EXECUTOR, None
        _RUNNING.clear()
    if ex is not None:
        try:
            ex.shutdown(wait=wait, cancel_futures=True)
        except TypeError:                                    # py<3.9
            ex.shutdown(wait=wait)


def _execute_task(t, now):
    """真正跑一个已认领的任务：执行 -> 活动流 -> 通知 -> 一次性任务停用。"""
    result = _run_task_once(t)
    print(f"{C.DIM}  → {result[:200]}{C.RESET}")
    # [2026-10-02] 结果也进活动流，通知栏要看到收尾（前台不显示）
    try:
        from .. import activity as _act2
        # [2026-10-13 修·审计发现] 原来用
        # `startswith(("[!!]", "[失败]", "[错误]"))` 猜成败 —— 而项目自己
        # 记录过「全库 160+ 个**成功**结果以 `[!!]` 开头」（见
        # growth/learning_loop 的注释）。那会把成功的定时任务标成
        # task_error，也会让"失败"的统计失真。
        # 现在优先用 registry 的 `result_ok()`（与主循环同一口径），
        # 它不可用时才退回前缀判断。
        try:
            from ..tools.registry import result_ok as _r_ok
            _bad = not _r_ok(result)
        except Exception:                                    # noqa: BLE001
            _bad = str(result).lstrip().startswith(
                ("[!!]", "[失败]", "[错误]"))
        _act2.push("task_error" if _bad else "task_done",
                   "定时任务 %s：%s" % (t["name"], str(result)[:300]),
                   {"id": t["id"]})
    except Exception as _e:
        _qnote(_e, "scheduler/runner.py:125")
    _notify(f"定时任务：{t['name']}", result[:200])
    # last_run 在认领时已写（防重复触发）；一次性任务跑完再停用。
    if expr_mod.is_once(t["expr"]):
        store.set_enabled(t["id"], False)


def _run_wrapped(tid, t, now):
    """worker 线程主体：异常收敛成日志，结束后从运行表摘掉。"""
    try:
        _execute_task(t, now)
    except Exception as e:                                   # noqa: BLE001
        logger.log(f"CRON {tid} error: {e}")
    finally:
        with _EXEC_LOCK:
            _RUNNING.pop(tid, None)


def _tick(now=None):
    """到点任务：认领（写 last_run）后提交线程池。返回本次提交的 id 列表。"""
    round_now = now or datetime.now()
    due = []
    for t in store.list_all():
        if not t.get("enabled"):
            continue
        try:
            last_iso = t.get("last_run")
            last = datetime.fromisoformat(last_iso) if last_iso else None
            if expr_mod.is_once(t["expr"]) and last:
                continue
            # every Nm/Nh 的 next_run 是「基准 + 间隔」。首次没有 last_run 时
            # 若拿 now 当基准，next 永远等于 now + 间隔，任务永不触发
            # （线上：09-29 建的 every 6h 任务，两天一次没跑）。用创建时间兜底。
            base = last
            if base is None and t.get("created"):
                try:
                    base = datetime.fromisoformat(t["created"])
                except ValueError:
                    base = None
            nxt = expr_mod.next_run(t["expr"], last=base)
            if nxt <= round_now:
                due.append(t)
        except Exception as e:                               # noqa: BLE001
            logger.log(f"CRON {t['id']} error: {e}")
    if not due:
        return []
    submitted = []
    with _EXEC_LOCK:
        _prune_running_locked()
        if len(_RUNNING) >= _max_workers() * 2:
            logger.log("SCHEDULER 并发已满，本轮跳过 %d 个到期任务" % len(due))
            return []
        ex = _executor()
        for t in due:
            tid = t["id"]
            if tid in _RUNNING:
                logger.log(f"CRON {tid} 上一轮仍在跑，跳过本轮")
                continue
            # 认领：立刻写 last_run，避免 20s 后的下一 tick 重复触发。
            store.update_last(tid, round_now.isoformat())
            _RUNNING[tid] = ex.submit(_run_wrapped, tid, t, round_now)
            logger.log(f"CRON run {tid} ({t['name']})")
            print(f"\n{C.MAGENTA}⏰ 定时任务触发：{t['name']}{C.RESET}")
            try:
                from .. import activity as _act
                _act.push("task_start", "正在执行：" + t.get("prompt", "")[:120],
                          {"id": tid, "name": t["name"]}, notify=True)
            except Exception as _e:                           # noqa: BLE001
                _qnote(_e, "scheduler/runner.py:114")
            submitted.append(tid)
    return submitted


def start_thread():
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            if store.global_enabled():
                try:
                    _tick()
                except Exception as e:
                    logger.log(f"SCHEDULER tick error: {e}")
            stop.wait(CHECK_INTERVAL)

    th = threading.Thread(target=loop, daemon=True, name="scheduler")
    th.start()
    return th, stop


def run_foreground():
    from .. import config_loader, config as cfgmod
    cfg = config_loader.load()
    cfgmod.apply(cfg)

    print(f"{C.MAGENTA}🐋 XLLY 调度器（独立模式）{C.RESET}")
    print(f"  检查间隔：{CHECK_INTERVAL}s   共 {len(store.list_all())} 个任务")
    print("  Ctrl+C 退出")
    try:
        while True:
            if store.global_enabled():
                _tick()
            time.sleep(CHECK_INTERVAL)
    except KeyboardInterrupt:
        print(f"\n{C.MAGENTA}调度器停止{C.RESET}")
        _shutdown()


if __name__ == "__main__":
    run_foreground()
