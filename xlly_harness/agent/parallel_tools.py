"""工具并行执行器。支持 tool_timeout 真正生效。"""
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from ..ui import C
from ..quiet import note as _qnote

# [2026-11-08 产品策略] goal 回合的人工判据。判据模块自身只依赖 re/threading
# 与惰性 i18n，但 `xlly_harness.safety` 包的 `__init__` 会拉入 guard(uuid)，
# 那会污染「import agent.loop 的启动链上不许有 uuid」这条机制级护栏
# （tests/startup_bench_test.py T5）。所以改为**首次调用时**导入并缓存；
# 导入失败时按"不需要人判断"处理，权限闸门照旧工作。
_HJ = None


def _hj():
    """取 human_judgment 模块；导入失败返回 None。"""
    global _HJ
    if _HJ is None:
        try:
            from ..safety import human_judgment as _m
        except Exception:                                    # noqa: BLE001
            _m = False
        _HJ = _m
    return _HJ or None


def _goal_auto_read():
    """当前回合是不是 goal 自动回合（读不到就当普通对话）。"""
    _m = _hj()
    try:
        return bool(_m.goal_auto()) if _m else False
    except Exception:                                        # noqa: BLE001
        return False


def _judge_human(name, args, decision):
    """人工判据（异常不阻断权限闸门：返回 None = 不需要人判断）。"""
    _m = _hj()
    try:
        return _m.judge(name, args, decision) if _m else None
    except Exception as e:                                   # noqa: BLE001
        _qnote(e, "parallel_tools:human-judgment")
        return None


def _peek_pending_safe():
    """本轮是否已挂起"等待用户决定"（异常当作没有）。"""
    _m = _hj()
    try:
        return bool(_m.peek_pending()) if _m else False
    except Exception:                                        # noqa: BLE001
        return False

# [2026-09-28 fix] 超时可观测性：Python 线程无法强杀，超时后工作线程实际仍在
# 运行（僵尸线程）。此前对此完全静默；现以计数器真实记录，并提供 zombie_threads()
# 查询接口，返回文本同步注明，避免误以为任务已被终止。
_ZOMBIE_LOCK = threading.Lock()
_ZOMBIE_COUNT = 0
_ZOMBIE_DETAIL = []


def zombie_threads():
    """返回 (当前累计僵尸线程数, [(工具名, 已运行秒数)...])。诊断用。"""
    with _ZOMBIE_LOCK:
        return _ZOMBIE_COUNT, list(_ZOMBIE_DETAIL)

PARALLEL_SAFE = {
    # 只读
    "read_file", "list_dir", "battery_status", "wifi_info",
    "storage_info", "device_info", "top_processes",
    "get_location", "web_fetch", "web_read", "web_search",
    "recall", "recall_semantic", "recall",
    "sms_list", "termux_clipboard_get",
    "get_config", "list_presets", "list_skills",
    "list_workspaces", "list_sessions", "list_teams",
    "list_queue", "list_lessons", "context_list",
    "context_status", "job_status", "job_tail",
    "which_tools", "self_diagnose", "self_check",
    # 写：相互独立、无依赖
    "set_config", "remember", "episode_remember",
    "queue_task",
    "create_markdown", "create_csv",
}

SERIAL_ONLY = {
    "write_file", "append_file", "edit_file", "run_shell",
    "run_shell_bg", "termux_notify", "termux_tts",
    "termux_clipboard_set", "termux_vibrate", "torch",
    "set_volume", "set_brightness", "take_photo",
    "take_photo_and_see", "see_image",
    "remember", "forget", "spawn_subagent",
    "parallel_subagents", "pipeline_subagents",
}

# ── 长跑工具的 agent 侧等待上限（秒）────────────────────────────────
# [2026-10-16 新增·实测] 见 `_tool_timeout()` 的说明：工具**内部**允许的时长
# 常常是 120~1800 秒，而全局 `TOOL_TIMEOUT` 只有 30 秒 —— 30 秒一到就判超时，
# 而这些工具照样在后台跑（Python 杀不掉线程），模型收到的却是"失败"。
# [2026-11-10 下沉] 表的**事实源**已移到 `tools/timeout_policy.LONG_TOOL_TIMEOUTS`：
# 工具名与秒数是工具自身的预算事实，归 tools 层；agent 向下取用是正向依赖，
# 同时消掉 tools 为读这张表而反向 import agent 的环。这里保留模块级别名，
# 既有调用方与 `tests/tool_timeout_test.py`（访问 `PT._LONG_TOOL_TIMEOUTS`）
# 无需改动，也不存在第二份表。
from ..tools.timeout_policy import LONG_TOOL_TIMEOUTS as _LONG_TOOL_TIMEOUTS


def _tool_timeout(name):
    """这个工具的执行上限：**工具自己申报的**优先（`@tool(..., timeout=)`），
    其次是中心表 `_LONG_TOOL_TIMEOUTS`，最后回落到全局 `config.TOOL_TIMEOUT`。

    [2026-10-16 修·真缺陷] 原来所有工具共用同一个全局值（生效 30 秒），
    而工具内部允许的时长常常是 120~1800 秒（见 `_LONG_TOOL_TIMEOUTS` 的逐条证据）：

    | 工具 | 内部允许 | 证据 |
    |---|---|---|
    | `win_copy`（目录同步） | 1800 s | `win_sync.py:57` |
    | `win_defender`（全盘杀毒） | 900 s | `win_admin.py:166` |
    | `win_pkg` / `win_clean` / `win_dup` / `win_zip` / `termux_backup` | 600 s | 各自实现 |
    | `win_big` / `audio_transcribe` / `smb_get` / `smb_put` / `pc_upload` / `pc_download` / `android_dialog` / `pcrun_get` / `pcrun_put` / `pick_media` / `pick_file` | 300 s | 各自实现 |
    | `adb_pull` / `adb_push` | 180 s | `device_link.py:218/236` |

    → 这些工具经 agent 循环**必然被判超时**（"装了用不了"）；更糟的是 Python
    杀不掉线程，超时只是**放弃等待**：任务仍在后台跑，而模型收到的是"失败"，
    很可能原样重发 —— 对目录同步/全盘扫描这类操作就是**同一件事做两遍**。
    """
    try:
        from ..tools.registry import TOOL_MAP
        _fn = TOOL_MAP.get(name)
        _t = getattr(_fn, "_tool_timeout", None)
        if _t:
            return float(_t)
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "agent/parallel_tools:_tool_timeout")
    if name in _LONG_TOOL_TIMEOUTS:
        return float(_LONG_TOOL_TIMEOUTS[name])
    from .. import config as _cfg
    # 统一返回 float：调用方（测试与日志）不必再区分 int/float
    return float(getattr(_cfg, "TOOL_TIMEOUT", 30) or 30)


def _run_one(tc, trace_ctx=None):
    """执行工具，超时返回失败。

    [2026-11-03] trace_ctx：调用线程的 trace 上下文快照。工具执行在单独线程里，
    而 recorder 用 threading.local —— 不传播的话工具 span 全丢。
    """
    from ..tools.registry import execute
    name = tc["function"]["name"]
    try:
        args = json.loads(tc["function"]["arguments"] or "{}")
    except json.JSONDecodeError:
        args = {}

    timeout = _tool_timeout(name)
    box = {"result": None, "done": False}

    def _work():
        # 本批已在 _permission_filter 里集中批准过的，打个线程标记，
        # 让 registry.execute 那道兜底闸门别再问第二遍。
        _perm = None
        if tc.get("_perm_ok"):
            try:
                from ..safety import permission as _perm
                _perm.mark_approved()
            except Exception:
                _perm = None
        try:
            if trace_ctx:
                from ..trace import recorder as _rec2
                with _rec2.adopt(trace_ctx):
                    with _rec2.span("tool.%s" % name, kind="tool",
                                    meta={"tool": name}):
                        box["result"] = execute(name, args)
            else:
                box["result"] = execute(name, args)
        except Exception as e:
            box["result"] = f"[工具异常] {e}"
        finally:
            if _perm is not None:
                try:
                    _perm.clear_approved()
                except Exception:
                    _qnote(sys.exc_info()[1], "agent/parallel_tools:81")
                    pass
        box["done"] = True

    th = threading.Thread(target=_work, daemon=True)
    th.start()
    th.join(timeout=timeout)

    if not box["done"]:
        global _ZOMBIE_COUNT
        with _ZOMBIE_LOCK:
            _ZOMBIE_COUNT += 1
            _ZOMBIE_DETAIL.append((name, timeout))
            # 只保留最近 20 条明细，防长会话内存膨胀
            del _ZOMBIE_DETAIL[:-20]
        print(f"{C.YELLOW}  [tools] {name} 超时（>{timeout:g}s），"
              f"任务仍在后台运行、结果将被丢弃（累计 {_ZOMBIE_COUNT} 次）{C.RESET}",
              file=sys.stderr)
        return (tc["id"], name, args,
                f"[超时] {name} 超过 {timeout:g}s 未返回"
                f"（该任务仍在后台运行，结果将被丢弃）。"
                f"**不要原样重发这个调用**：它可能还在跑，重发等于做第二遍；"
                f"要等就稍后用只读工具查状态，要换就缩小范围（比如分批/加过滤）。")
    return tc["id"], name, args, box["result"]


# ── [2026-11-03 并行批次可解释] 最近一批工具的分项计数 ────────────────
# 模型一次发多个工具调用时，成功/失败/超时/忙碌混在一起；此前只有逐条结果，
# 状态页/日志看不出"这一批到底几成做成了"。这里在批次结束时记一份汇总
# （不改变单条结果与返回顺序）。
_LAST_BATCH = {}


def last_batch():
    """最近一批工具的汇总（total/ok/fail/timeout/busy/denied + 失败名单）。"""
    return dict(_LAST_BATCH) if _LAST_BATCH else {}


def reset_last_batch():
    """测试/换会话用：清空最近批次汇总。"""
    _LAST_BATCH.clear()


def _classify_result(out):
    """按结果前缀归类（与 registry.ERR_PREFIXES / result_ok 同口径）。"""
    s = str(out or "")
    if s.startswith("[超时]"):
        return "timeout"
    if s.startswith("[忙碌]"):
        return "busy"
    if s.startswith("[权限"):
        return "denied"
    try:
        from ..tools.registry import result_ok
        # [2026-11-07 修·判定失真] 不能先 str(out)：ToolResult 的结构化成败标志
        # （job_kill 的 ok、run_fix 的返回码）会被 str() 降级丢失，又退回前缀猜。
        return "ok" if result_ok(out) else "fail"
    except Exception:                                        # noqa: BLE001
        return "fail"


def _record_batch(ordered):
    """记一份批次汇总（纯展示用；失败只留痕，不影响返回）。"""
    try:
        import time as _t
        counts = {"ok": 0, "fail": 0, "timeout": 0, "busy": 0, "denied": 0}
        bad_names = []
        for r in ordered or []:
            kind = _classify_result(r[3] if len(r) > 3 else "")
            counts[kind] = counts.get(kind, 0) + 1
            if kind in ("fail", "timeout", "busy", "denied"):
                bad_names.append(str(r[1] if len(r) > 1 else "?"))
        _LAST_BATCH.update({
            "total": len(ordered or []),
            **counts,
            "failed_names": bad_names[:8],
            "ts": round(_t.time(), 3),
        })
    except Exception as e:                                   # noqa: BLE001
        _qnote(e, "parallel_tools:batch-summary")


def _group_tools(tool_calls):
    batches = []
    current_safe = []
    for tc in tool_calls:
        name = tc["function"]["name"]
        if name in PARALLEL_SAFE:
            current_safe.append(tc)
        else:
            if current_safe:
                batches.append(("parallel", current_safe))
                current_safe = []
            batches.append(("serial", [tc]))
    if current_safe:
        batches.append(("parallel", current_safe))
    return batches


def _permission_filter(tool_calls):
    """按当前权限级别过滤工具调用（2026-09-30 新增）。

    返回 (放行的 calls, 已拒绝的结果列表)。
      allow   放行
      confirm 弹窗等用户拍板；被拒就生成一条结果顶回去，
              让模型知道「不是工具坏了，是没获批」，别原样重试。

    权限模块本身出问题时不拦，直接放行——安全机制不能变成新故障点。

    [2026-10-15 修·实跑发现] 上面这句是**错的**，本轮改成 fail-closed：这里原本
    有三处 fail-open —— 权限模块导入失败 `return tool_calls, []`（**整批放行**）、
    `decide()` 抛错就 `allowed.append`（放行）、`request_approval()` 抛错则异常
    冒到上层（整批工具作废）。安全判定出错时的正确姿态是**拒绝并说明原因**。
    """
    try:
        from ..safety.permission import (decide, request_approval,
                                         label, get_level)
    except Exception as e:
        _qnote(e, "parallel_tools:permission-import")
        _why = ("[权限未通过] 权限模块不可用（%s: %s），按最保守处理：这批工具调用"
                "全部拒绝。这是安全机制自检失败，不是工具故障；修好后重试。"
                % (type(e).__name__, e))
        return [], [(tc.get("id", ""),
                     (tc.get("function") or {}).get("name", "?"), {}, _why)
                    for tc in tool_calls]

    allowed, denied = [], []
    # [2026-11-08 产品策略] goal 回合默认自动继续；命中人工判据才停。
    # 标记由路由层从请求体透传（goal_auto=1），普通对话恒为 False。
    _ga = _goal_auto_read()
    _paused = False
    for tc in tool_calls:
        name = tc["function"]["name"]
        try:
            args = json.loads(tc["function"]["arguments"] or "{}")
        except json.JSONDecodeError:
            args = {}
        if _paused:
            # 本批已有人工判据没答上：剩余调用不再问、也不再执行，
            # 统一写"目标暂停"，避免用户以为剩下的都跑完了。
            denied.append((tc["id"], name, args,
                           "[目标已暂停] 本批剩余工具未执行，等待你决定。"))
            continue
        # [2026-10-25 收编子 Agent] 先过**工具作用域**（子 Agent 白名单 / 深度禁调）。
        # 没绑定作用域时恒为空串 —— 主循环行为逐字节不变。
        try:
            from .tool_scope import deny_reason as _scope_deny
            _scope_why = _scope_deny(name)
        except Exception:                                        # noqa: BLE001
            _scope_why = ""
        if _scope_why:
            denied.append((tc["id"], name, args, _scope_why))
            continue
        try:
            d = decide(name, args)
        except Exception as e:
            # [2026-10-15 修·实跑发现] 原来是 allowed.append（放行）。判定不出
            # "能不能做"的时候，正确答案是**不做**。
            _qnote(e, "parallel_tools:decide")
            denied.append((
                tc["id"], name, args,
                "[权限未通过] 权限判定异常（%s: %s），按最保守处理：拒绝。"
                "这不是工具故障；修复权限模块后再试。" % (type(e).__name__, e)))
            continue
        # [2026-11-08 产品策略] goal 自动回合里，人工判据优先于"自动放行"：
        # 即使 auto_approve 配了 dev=true / 规则放行，也强制转成 confirm，
        # 让 request_approval 去问人（full 档是用户显式全权授权，不拦）。
        _rec = _judge_human(name, args, d) if _ga else None
        if _rec is not None and str(d.get("level") or "") != "full":
            d = dict(d)
            d["action"] = "confirm"
            d["reason"] = _rec.get("why") or d.get("reason", "")
        if d.get("action") == "allow":
            allowed.append(tc)
            continue
        print(f"{C.YELLOW}  [权限] {name} 待批准：{d.get('reason', '')}{C.RESET}",
              file=sys.stderr)
        try:
            ok, msg = request_approval(name, args, d, goal_auto=_ga)
        except Exception as e:
            # 审批通道炸了 ≠ 用户批准了（原来是异常外抛，整批工具全废）
            _qnote(e, "parallel_tools:request-approval")
            ok, msg = False, ("审批通道异常（%s: %s），按最保守处理：拒绝"
                              % (type(e).__name__, e))
        if ok:
            # 打标记，避免 registry.execute 的兜底闸门再问一遍
            tc["_perm_ok"] = True
            allowed.append(tc)
        else:
            if _ga:
                _paused = _peek_pending_safe()
            if _paused:
                # 目标暂停：不要把"换权限档位/换个做法"的常规建议写进去，
                # 那会让模型以为只是这一条被拒、继续绕路跑。
                denied.append((tc["id"], name, args, msg))
                continue
            print(f"{C.YELLOW}  [权限] {name} 被拒：{msg}{C.RESET}",
                  file=sys.stderr)
            denied.append((
                tc["id"], name, args,
                f"[权限未通过] {msg}。原因：{d.get('reason', '')}。"
                f"当前档位：{label(get_level())}。"
                "这不是工具故障：用户可以换权限档位（set_permission），"
                "或者换个不需要权限的做法，别原样重试。"))
    return allowed, denied


def execute_tools(tool_calls, max_workers=8):
    if not tool_calls:
        return []
    # [2026-10-15 修·实跑发现] 记下**过滤前**的完整清单。`_permission_filter` 会把
    # tool_calls 重绑成"放行子集"，而下面按 id 归并用的是重绑后的列表 ——
    # 于是**被拒的结果永远进不了返回值**：模型收不到拒绝原因（它会以为工具没反应、
    # 甚至原样重试），而那条 assistant.tool_calls 还留在历史里，配对因此断裂。
    # 另外 id 可能为空（厂商不回 id 时 client 填 ""），用 dict 归并会互相覆盖，
    # 所以这里按**入参顺序**用 FIFO 队列归并。
    _all_calls = list(tool_calls)
    # [2026-11-03 可观测性] 在**调用线程**拍 trace 上下文，随任务传给执行线程
    # （并行池/自建线程都用它），否则工具 span 在子线程里全丢。
    try:
        from ..trace import recorder as _tr
        _trace_ctx = _tr.current_context()
    except Exception:                                        # noqa: BLE001
        _trace_ctx = None
    tool_calls, denied = _permission_filter(tool_calls)
    if not tool_calls:
        return denied
    batches = _group_tools(tool_calls)
    results = list(denied)
    for mode, batch in batches:
        if mode == "parallel" and len(batch) > 1:
            print(f"{C.DIM}  并行执行 {len(batch)} 个工具...{C.RESET}")
            with ThreadPoolExecutor(max_workers=min(max_workers, len(batch))) as pool:
                futures = {pool.submit(_run_one, tc, _trace_ctx): tc for tc in batch}
                for fut in as_completed(futures):
                    try:
                        results.append(fut.result())
                    except Exception as e:
                        tc = futures[fut]
                        results.append((tc["id"],
                                        tc["function"]["name"], {}, f"[异常] {e}"))
        else:
            for tc in batch:
                results.append(_run_one(tc, _trace_ctx))
    # 按入参顺序归并（FIFO 兼容空 id / 重复 id），**且包含被拒的那些结果**
    _queue = {}
    for _r in results:
        _queue.setdefault(_r[0], []).append(_r)
    ordered = []
    for _tc in _all_calls:
        _bucket = _queue.get(_tc.get("id", ""))
        if _bucket:
            ordered.append(_bucket.pop(0))
    # [2026-11-03 并行批次可解释] 记一份分项汇总给状态页/日志（不改返回值）
    _record_batch(ordered)
    return ordered
