"""子 agent 编排：并行、流水线、专家团底层。"""
import json
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from .roles import get_system_prompt
from .. import logger
from ..quiet import note as _qnote

# [2026-09-29] 长任务可观测性：子 agent 过去全程 show=False，主 agent 阻塞期间
# 终端没有任何输出，看起来像卡死。现统一走 _emit() 往 stderr 打进度行，
# 既不污染工具返回值（stdout 可能被 redirect 捕获），又能让用户实时看到进展。
# 输出统一加锁，避免多线程打印交错。
_EMIT_LOCK = threading.Lock()

# 状态行刷新间隔（秒）
TICK_SEC = 1.0

# [2026-09-29] 运行态行：用户要求"子 agent 显示运行中 + 后面的秒数"。
# 做法是在同一行原地刷新（\r），不滚动堆日志；只在真 TTY 下启用，
# 被重定向到文件/管道时自动退化成低频逐行输出，避免控制字符污染日志。
_LIVE_LOCK = threading.Lock()
_LIVE_ENABLED = sys.stderr.isatty()
_STATUS_LINE = [""]
_LIVE_PREFIX = "  [..] "


def _term_width():
    """当前终端宽度，拿不到就按 80 算。"""
    try:
        return shutil.get_terminal_size((80, 24)).columns
    except Exception:
        return 80


def _clear_line_locked():
    """调用方须持有 _LIVE_LOCK。ANSI 清到行尾，避免中文宽字符补空格算错。"""
    if not _STATUS_LINE[0]:
        return
    try:
        print("\r\x1b[K", end="", file=sys.stderr, flush=True)
    except Exception:
        _qnote(sys.exc_info()[1], "agents/orchestrator:43")
        pass
    _STATUS_LINE[0] = ""


def _clear_line():
    """抹掉当前状态行，为正式日志腾位置。

    ⚠️ [2026-10-13 审计] **全仓无调用者**（只有 `_clear_line_locked` 被状态行刷新用）。
    别看它名字像"收尾时会清屏"就以为它在跑 —— 需要清行的地方目前直接调
    `_clear_line_locked()`（在锁内）。
    """
    if not _LIVE_ENABLED:
        return
    with _LIVE_LOCK:
        _clear_line_locked()


_LAST_ACT_TEXT = ""
def _emit(line):
    """线程安全地打一行正式进度，立即刷出。

    清行与打印合进同一个临界区，锁序固定为 _LIVE_LOCK -> _EMIT_LOCK，
    否则主线程刷新状态行、子线程打步骤日志时会交错出残字。
    """
    with _LIVE_LOCK:
        _clear_line_locked()
        with _EMIT_LOCK:
            try:
                print(line, file=sys.stderr, flush=True)
            except Exception:
                _qnote(sys.exc_info()[1], "agents/orchestrator:67")
                pass


def _status(text):
    # [2026-10-02] 子 agent 进度推进活动流：前台 TUI 能实时看到，
    # 手机通知栏也会节流更新（同 id 原地刷新，不堆一屏）。
    # 去重是必要的：_status 每次进度变化都会被调，重复文本不该重复入流。
    _push_activity(text)


def _push_activity(text):
    global _LAST_ACT_TEXT
    try:
        from .. import activity as _act
        t = str(text or "").strip()
        if t and t != _LAST_ACT_TEXT:
            _LAST_ACT_TEXT = t
            _act.push("subagent", t)
    except Exception as _e:
        _qnote(_e, "agents/orchestrator.py:90")
    """原地刷新运行态行；非 TTY 时退化成普通行。

    P0：用 \\r + \\x1b[K 清整行，不再靠 len() 补空格——中文是宽字符，
    按码点数会少补、留下半截残字。同时按终端宽度截断，避免折行后
    \\r 只回到最后一行、上方内容被永久残留。
    """
    if not _LIVE_ENABLED:
        _emit(_LIVE_PREFIX + text)
        return
    line = _LIVE_PREFIX + text
    limit = max(20, _term_width() - 1)
    if len(line) > limit:
        line = line[:limit - 1] + "…"
    with _LIVE_LOCK:
        try:
            print("\r\x1b[K" + line, end="", file=sys.stderr, flush=True)
        except Exception:
            return
        _STATUS_LINE[0] = line


def _live_done():
    """结束运行态行：先清到行尾，再换行把光标放下来。

    注意顺序不能反——先 \\r\\x1b[K 清干净，再单独换行；若只清不换行，
    后续正式输出会盖回这一行上。
    """
    if not _LIVE_ENABLED:
        return
    with _LIVE_LOCK:
        if not _STATUS_LINE[0]:
            return
        try:
            print("\r\x1b[K", end="", file=sys.stderr, flush=True)
            print(file=sys.stderr, flush=True)
        except Exception:
            _qnote(sys.exc_info()[1], "agents/orchestrator:107")
            pass
        _STATUS_LINE[0] = ""


def _short(s, n=60):
    """把工具参数压成一行短摘要，进度显示用。"""
    try:
        t = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
    except Exception:
        t = str(s)
    t = " ".join(t.split())
    return t[:n] + ("…" if len(t) > n else "")

FORBIDDEN = {
    "parallel_subagents", "pipeline_subagents", "spawn_subagent",
    "run_team", "run_skill",
    "remember", "forget",
    "take_photo", "take_photo_and_see",
    "run_shell_bg", "job_kill",
    "self_write_file", "self_edit_file", "self_rollback",
}

# [2026-10-11 改·子 Agent 能力对齐]
# 上面这份 FORBIDDEN 是旧的"最小权限"名单。用户定调：**子 Agent 也是跟主 Agent
# 一样干活的 agent，不该被限制怎么干** —— 所以默认**不套用**这份名单，子 Agent
# 拿到与主 Agent 同一套工具（含派子 Agent / 自改 / 记忆）。
# 想回到旧口径：config.SUBAGENT_TOOL_LOCK = True（或 SUBAGENT_FORBIDDEN="a,b"）。
# 唯一保留的默认护栏是"递归深度"（config.SUBAGENT_MAX_DEPTH，默认 2；0=不限）：
# 没有它，一个子 Agent 派子 Agent 再派子 Agent 可以无限套娃烧 token。
RECURSION_TOOLS = {"parallel_subagents", "pipeline_subagents", "spawn_subagent",
                   "run_team", "run_skill"}

_DEPTH = threading.local()


def current_depth() -> int:
    """当前执行栈里的"子 Agent 深度"（主 Agent = 0）。"""
    try:
        return int(getattr(_DEPTH, "n", 0) or 0)
    except Exception:
        return 0


def _tool_lock_on() -> bool:
    try:
        from .. import config as _c
        return bool(getattr(_c, "SUBAGENT_TOOL_LOCK", False))
    except Exception:
        return False


def _max_depth() -> int:
    try:
        from .. import config as _c
        return int(getattr(_c, "SUBAGENT_MAX_DEPTH", 2) or 0)
    except Exception:
        return 2


def depth_banned(depth: int = None) -> set:
    """递归护栏：这个深度下"再派子 Agent"这一类的禁用集合。

    [2026-10-25 拆出来] `forbidden_tools()` 把「深度护栏」与「旧 TOOL_LOCK
    角色名单」并成一个集合，于是执行层只能给出一句"已到嵌套上限" —— 而
    旧口径下被角色名单拦下的 `remember` 根本不是嵌套问题，解释是错的。
    这里把深度那部分单独暴露，让 `_run_one_inner` 能分别装进
    `ToolScope(banned=…, forbidden=…)`，拒绝原因各说各的。
    """
    d = current_depth() if depth is None else int(depth)
    cap = _max_depth()
    return set(RECURSION_TOOLS) if (cap and d >= cap) else set()


def forbidden_tools(depth: int = None) -> set:
    """这个深度的子 Agent 被禁的工具集合（深度护栏 + 旧 TOOL_LOCK 名单）。

    · TOOL_LOCK 关（默认）：只剩深度护栏 —— 与主 Agent 完全相同；
    · TOOL_LOCK 开：旧名单（或 config.SUBAGENT_FORBIDDEN 指定的名单）；
    · 递归护栏（两种情况都生效，除非 SUBAGENT_MAX_DEPTH=0）：
      深度已到上限时只禁"再派子 Agent"这一类，其它工具照给。
    """
    d = current_depth() if depth is None else int(depth)
    ban = set()
    if _tool_lock_on():
        try:
            from .. import config as _c
            raw = str(getattr(_c, "SUBAGENT_FORBIDDEN", "") or "")
        except Exception:
            raw = ""
        names = [x.strip() for x in raw.replace("，", ",").split(",") if x.strip()]
        ban = set(names) if names else set(FORBIDDEN)
    ban |= depth_banned(d)
    return ban

SUBAGENT_MAX_STEPS = 200
MAX_WORKERS = 16
SUBAGENT_TIMEOUT = 600


def _cfg_int(name, default):
    """从 config 动态读取，读不到就回退默认值。"""
    try:
        from .. import config as _c
        v = int(getattr(_c, name, default) or default)
        return v if v > 0 else default
    except Exception:
        return default


def _cfg_mod():
    """拿 config 模块本身（读非 int 的开关用）。"""
    from .. import config as _c
    return _c


def _seed_messages(msgs: list) -> list:
    """把调用方给的历史消息洗成可安全拼进子 Agent 请求的片段。

    [2026-10-11 新增·上下文对齐] 子 Agent 要看得到对话（和主 Agent 一样），
    但它的请求是"system + 历史 + 本条任务"的一问一答结构：把主循环历史里的
    assistant.tool_calls / tool 回执原样搬过来会带出没有配对上下文的工具消息，
    部分服务端会直接拒。这里只保留**文本轮次**（user/assistant 的 content），
    丢掉工具轨迹；system 一律丢掉（系统提示由本函数自己给）。
    """
    out = []
    for m in msgs or []:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        if role not in ("user", "assistant"):
            continue
        if m.get("tool_calls"):
            continue
        content = m.get("content")
        if isinstance(content, list):
            content = " ".join(str(x) for x in content)
        content = str(content or "").strip()
        if not content:
            continue
        out.append({"role": role, "content": content})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def run_one(task_spec, progress=False, system_prompt=None, allowed_tools=None):
    """跑一个子 Agent（对外的唯一入口）。

    [2026-10-11 改·能力对齐] 现在它同时负责**深度记账**：把当前子 Agent 的深度
    放进线程本地，嵌套的 spawn/parallel 工具据此算出下一层的深度，从而让
    "递归护栏"生效（默认最多再往下 1 层；SUBAGENT_MAX_DEPTH=0 则完全不限）。
    """
    spec = task_spec if isinstance(task_spec, dict) else {}
    depth = int(spec.get("_depth", current_depth() + 1) or 0)
    prev = getattr(_DEPTH, "n", None)
    _DEPTH.n = depth
    try:
        return _run_one_inner(task_spec, progress=progress,
                              system_prompt=system_prompt,
                              allowed_tools=allowed_tools, depth=depth)
    finally:
        if prev is None:
            try:
                delattr(_DEPTH, "n")
            except Exception as _e:
                _qnote(_e, "agents/orchestrator.py:281")
        else:
            _DEPTH.n = prev


def _run_one_inner(task_spec, progress=False, system_prompt=None,
                   allowed_tools=None, depth=0):
    """子 Agent 执行：**不再自带 ReAct 循环**，统一走 `agent.loop.run_agent`。

    [2026-10-25 收编·架构 10] 历史包袱：这里的旧实现自己发模型请求、自己执行工具，
    于是压缩/预算/工具超时/取消/事件流全都要在主循环再实现一遍（P0-2「两套主循环」）。
    现在只保留与主循环不同的几个参数，其余复用同一内核：

      · `system_prompt` —— 角色提示词（专家团按角色覆盖）；
      · 工具作用域 —— 白名单（专家团最小权限）+ 深度禁调（递归护栏），
        由 `agent.tool_scope` 以 contextvars 约束，执行层统一拒绝并给出可读原因；
      · 用量回流 —— 子 Agent 的真实 usage 累加进调用方的 `_usage_sink`；
      · 上下文隔离 —— `loop.turn_context(False)`：主回合的易变上下文（运行态
        快照/长期记忆/学习召回/思考框架）不灌进子 Agent 的请求（2026-10-25 补）。

    返回值契约不变：`(task_id, 文本结果)`。
    """
    from ..agent import loop as _loop
    from ..agent import tool_scope as _scope
    from ..ui import C

    task = task_spec.get("task", "")
    role = task_spec.get("role", "general")
    tid = task_spec.get("id", "")
    usage_sink = task_spec.get("_usage_sink")
    call_model = task_spec.get("model") or None
    if system_prompt is None:
        system_prompt = task_spec.get("system_prompt")
    if allowed_tools is None:
        allowed_tools = task_spec.get("allowed_tools")

    ban = forbidden_tools(depth)
    depth_ban = depth_banned(depth)
    seed = task_spec.get("history")
    seed_msgs = []
    if isinstance(seed, list) and seed:
        try:
            turns = int(getattr(_cfg_mod(), "SUBAGENT_HISTORY_TURNS", 0) or 0)
        except Exception:                                    # noqa: BLE001
            turns = 0
        part = seed[-turns:] if turns > 0 else list(seed)
        seed_msgs = _seed_messages(part)

    hist = [{"role": "system",
             "content": system_prompt or get_system_prompt(role)}]
    hist.extend(seed_msgs)
    # TTY 下"开始"由主循环的运行态行统一承载，避免重复；非 TTY 才单行打印
    if progress and not _LIVE_ENABLED:
        _emit(f"{C.DIM}    [{tid}] 开始（{role}）：{_short(task)}{C.RESET}")

    before = None
    try:
        from ..state import usage_snapshot as _snap
        before = _snap()
    except Exception:                                        # noqa: BLE001
        before = None

    scope = _scope.ToolScope(allowed=allowed_tools, banned=depth_ban,
                             forbidden=ban - depth_ban)
    try:
        with _scope.bind(scope):
            # 子 Agent 不继承主回合的易变上下文（运行态快照/长期记忆/学习召回/
            # 思考框架）：它的请求只该是「角色提示 -> 历史 -> 任务」。开关默认开，
            # 主循环（CLI/TUI/Web/队列）完全不受影响。
            with _loop.turn_context(False):
                out = _loop.run_agent(
                    task, hist,
                    max_steps=_cfg_int("SUBAGENT_MAX_STEPS", SUBAGENT_MAX_STEPS),
                    model=call_model, orchestrate=False)
    except Exception as e:                                   # noqa: BLE001
        return tid, f"[失败] {e}"

    # 用量回流：只搬**真实 usage** 的差值；取不到就不写（上层据此如实标 unknown）。
    if usage_sink is not None and before is not None:
        try:
            from ..state import usage_snapshot as _snap
            after = _snap()
            d = {k: int(after.get(k) or 0) - int(before.get(k) or 0)
                 for k in ("prompt", "completion", "total", "calls")}
            if int(d.get("total") or 0) > 0:
                for k in ("prompt", "completion", "total"):
                    usage_sink[k] = int(usage_sink.get(k) or 0) + int(d[k])
                usage_sink["calls"] = (int(usage_sink.get("calls") or 0)
                                       + int(d["calls"]))
                usage_sink["source"] = "provider"
        except Exception as _e:                               # noqa: BLE001
            _qnote(_e, "agents/orchestrator:usage")

    return tid, str(out or "(空)")


def run_parallel(tasks, max_workers=None, progress=True):
    """并行跑子 agent。

    行为约定（用户明确要求）：**等所有子 agent 跑完再返回**。
    SUBAGENT_TIMEOUT 降级为"慢任务警告线"，到点只打提示、不打断、不丢结果。
    等待期用 2 秒轮询，负责逐个完成回执 + 定期心跳，让长任务可见。
    """
    from ..ui import C

    results = {}
    if not tasks:
        return results
    # [2026-10-11 新增·能力对齐] 给每个子任务标好深度：当前深度 + 1。
    # 这样"子 Agent 派子 Agent"能被递归护栏数清楚（并行线程各自从 0 开始的坑）。
    try:
        _d = current_depth() + 1
        for t in tasks:
            if isinstance(t, dict):
                t.setdefault("_depth", _d)
    except Exception as _e:
        _qnote(_e, "agents/orchestrator.py:426")
    for i, t in enumerate(tasks):
        if not t.get("id"):
            t["id"] = f"t{i+1}"
    cap = _cfg_int("MAX_WORKERS", MAX_WORKERS)
    n = max(1, min(max_workers if max_workers else cap, len(tasks), cap))
    soft_timeout = max(5, _cfg_int("SUBAGENT_TIMEOUT", SUBAGENT_TIMEOUT))
    total = len(tasks)
    t0 = time.monotonic()
    finished = {}
    warned = False
    last_beat = t0
    clean = False

    if progress:
        _emit(f"{C.CYAN}  [*] 并行子 agent 启动：{total} 个，并发 {n}，"
              f"慢任务警告线 {soft_timeout}s（到点只提示、不打断）{C.RESET}")

    pool = ThreadPoolExecutor(max_workers=n, thread_name_prefix="subagent")
    try:
        futures = {pool.submit(run_one, t, progress): t for t in tasks}
        pending = set(futures)
        started = {t.get("id"): time.monotonic() for t in tasks}
        while pending:
            done_set, pending = wait(pending, timeout=TICK_SEC,
                                     return_when=FIRST_COMPLETED)
            for fut in done_set:
                t = futures[fut]
                tid = t.get("id", "")
                try:
                    _, res = fut.result()
                    results[tid] = res
                except Exception as e:
                    results[tid] = f"[异常] {e}"
                    logger.log(f"SUBAGENT {tid} error: {e}")
                started.pop(tid, None)
                finished[tid] = True
                if progress:
                    body = str(results.get(tid, ""))
                    bad = body.startswith(("[失败]", "[异常]", "[超时]"))
                    mark = "[!!]" if bad else "[ok]"
                    color = C.YELLOW if bad else C.GREEN
                    _emit(f"{color}  {mark} [{tid}] 完成 "
                          f"({len(finished)}/{total}) "
                          f"耗时 {time.monotonic() - t0:.1f}s{C.RESET}")
            now = time.monotonic()
            if progress and pending:
                if _LIVE_ENABLED:
                    # 每个还在跑的子 agent：id + 运行中 + 实时秒数，原地刷新
                    parts = "   ".join(
                        f"{futures[f].get('id', '')} "
                        f"{C.YELLOW}运行中 "
                        f"{now - started.get(futures[f].get('id', ''), t0):.0f}s"
                        f"{C.RESET}"
                        for f in pending)
                    _status(f"子 agent {len(finished)}/{total} 已完成 | "
                            f"{parts} | 总 {now - t0:.0f}s")
                elif now - last_beat >= 5:
                    # 非 TTY（日志/管道）：降频成每 5 秒一行，同样带实时秒数
                    last_beat = now
                    left = "，".join(
                        f"{futures[f].get('id', '')} "
                        f"{now - started.get(futures[f].get('id', ''), t0):.0f}s"
                        for f in pending)
                    _emit(f"{C.DIM}  [..] 运行中 {len(finished)}/{total}，"
                          f"总 {now - t0:.0f}s | {left}{C.RESET}")
            if not warned and pending and now - t0 > soft_timeout:
                warned = True
                _emit(f"{C.YELLOW}  [!!] 有子 agent 超过警告线 "
                      f"{soft_timeout}s，按约定继续等待全部完成{C.RESET}")
        clean = True
    finally:
        try:
            pool.shutdown(wait=clean, cancel_futures=not clean)
        except TypeError:
            pool.shutdown(wait=clean)
        # 放进 finally：KeyboardInterrupt / 异常退出时也要收掉状态行，
        # 否则残行会盖住后续输出（审查团标为最易复现项）。
        _live_done()
    if progress:
        _emit(f"{C.CYAN}  [*] 全部子 agent 结束：{total} 个，"
              f"总耗时 {time.monotonic() - t0:.1f}s{C.RESET}")
    return results


def run_pipeline(steps):
    prev_output = ""
    all_logs = []
    for i, step in enumerate(steps, 1):
        role = step.get("role", "general")
        task = step.get("task", "")
        name = step.get("name") or f"step{i}"

        if prev_output:
            full_task = f"""上一步的输出：
---
{prev_output[:3000]}
---

你的任务：{task}"""
        else:
            full_task = task

        _, result = run_one({"id": name, "task": full_task, "role": role})
        all_logs.append(f"### {name}（{role}）\n{result}")
        prev_output = result

    return "\n\n".join(all_logs)
