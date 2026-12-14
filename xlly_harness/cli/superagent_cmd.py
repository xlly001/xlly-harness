# -*- coding: utf-8 -*-
"""`xlly superagent` / `/superagent`：并发内核的用户启动路径。

为什么要有这个模块
------------------
`core/superagent_runtime.py` 只是「库」：会写 Python 的人能调，普通使用者
没有入口。本模块把运行时接到**既有** CLI 子命令体系（`xlly superagent`）
与斜杠命令体系（`/superagent`）上，不新增 console_scripts、不另起 main、
也不绕过 `run_agent`（agent 节点仍由运行时延迟导入 `agent.loop.run_agent`）。

用法
----
    xlly superagent                       # 6 个会话，交互终端自动上 TUI 大屏
    xlly superagent -n 12 --auto-approve 3
    xlly superagent --no-tui              # 强制串行文本（管道/CI 友好）
    /superagent                           # 交互界面内执行同一套演示（文本模式）

行为
----
1. 创建 N 个 Session，每个 Session 跑一张小 DAG（探针 → 计算 → 汇总；
   S-00 额外插入一个「写结果文件」的有副作用节点）；
2. 演示期间把权限档**仅在内存里**收紧为 ``manual``，让真实
   ``safety.permission.decide`` 对副作用工具返回 ``confirm`` → 触发 HITL；
   结束后还原，不写配置、不落盘；
3. 交互终端：把运行时跑在后台线程，主线程用
   ``cli.tui_monitor.mount_monitor`` 上全屏监控；按 ``a`` 同意、``r`` 拒绝、
   ``q`` 提前退出，超时自动同意（默认 3 秒），不会卡死；
4. 非交互：事件逐行打印，全程有总时限，正常退出码 0；
5. 结束打印汇总（--json 输出机器可读版本）。

本模块只在用户显式敲命令时被导入；`xlly help` 等路径不会加载运行时。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
import time

__all__ = ["cmd_superagent", "build_plans", "USAGE"]

USAGE = """用法：xlly superagent [选项]

  -n, --sessions N       并发会话数（默认 6，范围 1-32）
      --auto-approve S   HITL 挂起后自动同意的等待秒数（默认 3.0；0=只等人工）
      --duration S       整轮总时限秒数（默认 120）
      --approval-timeout S  单个审批的最长挂起秒数（默认 120）
      --no-tui           强制串行文本输出（管道、CI、无终端时自动降级）
      --json             结束时输出机器可读的汇总 JSON
  -h, --help             显示本帮助

交互终端下：a=同意 / r=拒绝 / q=退出监控；TUI 不可用时自动降级为文本。
"""

_DEFAULT_SESSIONS = 6
_MAX_SESSIONS = 32


class _ArgError(ValueError):
    """命令参数不合法（返回码 2，不抛栈）。"""


# ── 参数 ──────────────────────────────────────────────────────────

def _take_value(argv, index, name):
    if index + 1 >= len(argv):
        raise _ArgError("%s 需要一个值" % name)
    return argv[index + 1]


def _parse_argv(argv):
    """手写解析：避免 argparse 在 --help 时直接 SystemExit 打断调用方。"""
    opts = {"sessions": _DEFAULT_SESSIONS, "auto_approve": 3.0,
            "auto_approve_set": False,
            "duration": 120.0, "approval_timeout": 120.0,
            "tui": True, "json": False}
    i = 0
    while i < len(argv):
        arg = str(argv[i])
        if arg in ("-h", "--help"):
            return "help"
        if arg == "--no-tui":
            opts["tui"] = False
        elif arg == "--json":
            opts["json"] = True
        elif arg in ("-n", "--sessions"):
            opts["sessions"] = int(_take_value(argv, i, arg))
            i += 1
        elif arg.startswith("--sessions="):
            opts["sessions"] = int(arg.split("=", 1)[1])
        elif arg == "--auto-approve":
            opts["auto_approve"] = float(_take_value(argv, i, arg))
            opts["auto_approve_set"] = True
            i += 1
        elif arg.startswith("--auto-approve="):
            opts["auto_approve"] = float(arg.split("=", 1)[1])
            opts["auto_approve_set"] = True
        elif arg == "--duration":
            opts["duration"] = float(_take_value(argv, i, arg))
            i += 1
        elif arg.startswith("--duration="):
            opts["duration"] = float(arg.split("=", 1)[1])
        elif arg == "--approval-timeout":
            opts["approval_timeout"] = float(_take_value(argv, i, arg))
            i += 1
        elif arg.startswith("--approval-timeout="):
            opts["approval_timeout"] = float(arg.split("=", 1)[1])
        elif arg.startswith("-"):
            raise _ArgError("未知参数：%s" % arg)
        else:
            raise _ArgError("多余的参数：%s" % arg)
        i += 1
    if not 1 <= opts["sessions"] <= _MAX_SESSIONS:
        raise _ArgError("--sessions 必须在 1-%d 之间" % _MAX_SESSIONS)
    if opts["duration"] < 5:
        raise _ArgError("--duration 至少 5 秒（避免误杀正常收尾）")
    if opts["auto_approve"] < 0:
        raise _ArgError("--auto-approve 不能为负")
    return opts


# ── 任务图构造 ────────────────────────────────────────────────────

def _probe_file():
    """挑一个很小、只读、一定存在的文件当探针，避免把大文件塞进事件。"""
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.join(os.path.dirname(here), "core", "__init__.py")
    return candidate if os.path.exists(candidate) else os.path.abspath(__file__)


def build_plans(count, *, session_prefix="SA"):
    """构造 N 张会话计划；S-00（即第一个）额外走一次 HITL 副作用节点。"""
    from ..core.superagent_runtime import SessionPlan
    from ..core.types import NodeSpec

    probe = _probe_file()
    out_file = os.path.join(tempfile.gettempdir(),
                            "xlly_superagent_%d.txt" % os.getpid())
    plans = []
    for index in range(int(count)):
        sid = "%s-%02d" % (session_prefix, index)
        nodes = [
            NodeSpec(id="probe", prompt="",
                     meta={"kind": "tool", "tool": "read_file",
                           "args": {"path": probe,
                                    "limit": 4 + (index % 4)}}),
            NodeSpec(id="work", prompt="", deps=("probe",),
                     meta={"kind": "sleep",
                           "seconds": 0.15 + (index % 4) * 0.05,
                           "value": "%s work done" % sid}),
            NodeSpec(id="audit", prompt="", deps=("probe",),
                     meta={"kind": "sleep", "seconds": 0.08,
                           "value": "%s audit done" % sid}),
        ]
        tail = ("work", "audit")
        if index == 0:
            # 只给第一个会话加副作用节点：真实写一个临时文件，审批后才落盘。
            nodes.append(NodeSpec(
                id="guard", prompt="", deps=("probe",),
                meta={"kind": "tool", "tool": "write_file",
                      "args": {"path": out_file,
                               "content": "superagent demo approved at %f\n"
                                          % time.time()}}))
            tail = ("guard", "audit")
        nodes.append(NodeSpec(
            id="report", prompt="", deps=tail,
            meta={"kind": "sleep", "seconds": 0.03,
                  "value": "%s done" % sid}))
        plans.append(SessionPlan(session_id=sid, nodes=nodes,
                                 max_concurrency=3,
                                 labels={"role": "worker", "index": index}))
    return plans, out_file


# ── 运行时驱动（跑在后台线程的 asyncio 循环里）────────────────────

def _tighten_permissions():
    """演示期间把权限档临时收紧为 manual（仅内存，退出还原）。"""
    from .. import config
    old = getattr(config, "PERMISSION_LEVEL", None)
    config.PERMISSION_LEVEL = "manual"

    def restore():
        config.PERMISSION_LEVEL = old if old is not None else "auto"
    return restore


async def _auto_approver(runtime, delay, hook):
    """挂在后台的审批守卫：发现挂起就等 delay 秒后自动同意。

    ``delay < 0`` = **纯人工审批**（TUI 内默认）：守卫直接退出，把决策权
    完整留给监控大屏上的 a/r 键，避免「3 秒后自动放行」抢在用户按键之前。
    """
    if float(delay) < 0:
        return
    while True:
        pending = runtime.waiting_approvals()
        if pending:
            item = pending[0]
            hook["approvals"].append({"session_id": item["session_id"],
                                      "approval_id": item.get("approval_id", ""),
                                      "source": "auto", "approved": True})
            await asyncio.sleep(max(0.0, float(delay)))
            for row in runtime.waiting_approvals():
                runtime.approve(row["session_id"], True)
            return
        await asyncio.sleep(0.05)


async def _join_all(runtime, plans, duration, stop=None):
    """等全部会话收敛；``stop``（threading.Event）被置位时立刻放弃剩余会话。

    分片等待（0.2s）而不是一次 ``join(timeout=总时限)``：TUI 里按 q 要能
    马上退出大屏，不能让主线程卡在一个最长 120 秒的等待里。未完成的会话
    由 ``runtime.aclose()`` 统一取消并落快照，标记为可恢复。
    """
    deadline = time.monotonic() + float(duration)
    unfinished = []
    for index, plan in enumerate(plans):
        joined = False
        while not (stop is not None and stop.is_set()):
            left = deadline - time.monotonic()
            if left <= 0:
                break
            if await runtime.manager.join(plan.session_id,
                                          timeout=min(0.2, left)):
                joined = True
                break
        if not joined:
            unfinished.append(plan.session_id)
        if stop is not None and stop.is_set():
            unfinished.extend(p.session_id for p in plans[index + 1:])
            break
    return unfinished


async def _hold_open(hook, limit=3600.0):
    """TUI 专用：会话收敛后仍把事件循环留在驱动线程里，等用户按 q 退出大屏。

    为什么需要：``mount_monitor`` 退出时要在**同一个循环**里
    ``call_soon_threadsafe`` 退订事件总线；循环先被 `asyncio.run` 关掉的话，
    退订会抛 "Event loop is closed"，并让大屏退出路径变成异常路径。
    """
    stop = hook.get("stop")
    if stop is None:
        return
    deadline = time.monotonic() + float(limit)
    while not stop.is_set() and time.monotonic() < deadline:
        await asyncio.sleep(0.05)


async def _drive(opts, bus, hook, writer):
    from ..core.superagent_runtime import SuperagentRuntime

    # 快照目录：显式 opts > 环境变量（供测试/CI 落到沙箱）> 运行时默认数据根。
    runtime = SuperagentRuntime(
        bus=bus, mode="full",
        approval_timeout=opts["approval_timeout"],
        policy_timeout=2.0,
        snapshot_dir=(opts.get("snapshot_dir")
                      or os.environ.get("XLLY_SUPERAGENT_SNAPSHOT_DIR")
                      or None))
    restore = _tighten_permissions()
    try:
        await runtime.start()
        hook["loop"] = asyncio.get_running_loop()
        hook["runtime"] = runtime
        hook["ready"].set()
        runtime.attach_console(writer)
        plans, out_file = build_plans(opts["sessions"])
        hook["out_file"] = out_file
        for plan in plans:
            runtime.submit(plan)
        watcher = asyncio.create_task(
            _auto_approver(runtime, opts["auto_approve"], hook))
        try:
            unfinished = await _join_all(runtime, plans, opts["duration"],
                                         stop=hook.get("stop"))
        finally:
            watcher.cancel()
        if hook.get("hold_open"):
            await _hold_open(hook)
        summary = runtime.summary()
        summary["unfinished"] = unfinished
        hook["summary"] = summary
        hook["stats"] = runtime.stats()
        if unfinished or summary.get("failed"):
            return 1
        return 0
    finally:
        await runtime.aclose()
        restore()


def _worker(opts, bus, hook, writer):
    try:
        hook["rc"] = asyncio.run(_drive(opts, bus, hook, writer))
    except BaseException as exc:                       # noqa: BLE001
        hook["error"] = "%s: %s" % (type(exc).__name__, exc)
        hook["rc"] = 3
    finally:
        hook["done"].set()


# ── 交互终端：真实 TUI 监控大屏 ───────────────────────────────────

class _MonitorTerminal:
    """给 mount_monitor 的终端包一层：拦截 a/r/q，结束时自动退出监控。"""

    def __init__(self, session, hook):
        self._session = session
        self._hook = hook
        self._done_at = None
        self._requested = False

    def size(self):
        return self._session.size()

    def draw(self, frame, cursor=None):
        self._session.draw(frame, cursor)

    def read_event(self, timeout=0.06):
        event = self._session.read_event(timeout)
        if not self._handle_key(event):
            return None
        if self._hook["done"].is_set():
            self._done_at = self._done_at or time.monotonic()
            if time.monotonic() - self._done_at >= 0.8:
                return self._make_quit()
        return event

    def _handle_key(self, event):
        key = getattr(event, "key", "")
        char = (getattr(event, "char", "") or "").lower()
        if key != "char":
            return True
        if char == "a":
            self._request(True)
            return False
        if char == "r":
            self._request(False)
            return False
        if char == "q":
            # [P2-13/superagent] 退出大屏 = 放弃剩余会话。旧实现只写一个无人
            # 读取的 `quit` 标志，`_join_all(stop=None)` 照样等会话自然结束，
            # 主线程在 `thread.join()` 上静默陪跑（最长 --duration + 15s）。
            # 置位 `stop` 后 `_join_all` 立刻返回，未完成的会话由
            # `runtime.aclose()` 取消并落快照 —— 与 TUI 内 `/superagent` 同一条链路。
            self._hook["stop"].set()
            return True
        return True

    def _request(self, approved):
        loop = self._hook.get("loop")
        runtime = self._hook.get("runtime")
        if loop is None or runtime is None or self._requested:
            return
        self._requested = True
        self._hook["approvals"].append({"session_id": "*", "tool": "",
                                        "source": "key", "approved": approved})

        def _do():
            for row in runtime.waiting_approvals():
                runtime.approve(row["session_id"], approved)
        loop.call_soon_threadsafe(_do)

    def _make_quit(self):
        from .tui.terminal.base import KeyEvent
        # 会话已收敛（done 置位）后的自动退出；`Event.set()` 幂等，不必再判重。
        self._hook["stop"].set()
        return KeyEvent(key="q")


def _mount_tui(bus, hook):
    """返回 (exit_code_or_None, error_text)。成功时返回监控器退出原因。"""
    try:
        from .tui.terminal import build_terminal_session
        from .tui_monitor import mount_monitor
        terminal = build_terminal_session()
        terminal.start()
    except Exception as exc:                           # noqa: BLE001
        return None, "%s: %s" % (type(exc).__name__, exc)
    try:
        mount_monitor(bus=bus, term=_MonitorTerminal(terminal, hook),
                      loop=hook["loop"], fps=8.0)
        return "ok", ""
    except Exception as exc:                           # noqa: BLE001
        return None, "%s: %s" % (type(exc).__name__, exc)
    finally:
        try:
            terminal.stop()
        except Exception:                              # noqa: BLE001
            pass


# ── 输出 ──────────────────────────────────────────────────────────

def _print_line(line):
    sys.stdout.write(str(line) + "\n")
    sys.stdout.flush()


class _TextWriter:
    """串行文本输出；连续重复行折叠成计数，避免几十会话时刷屏。"""

    def __init__(self):
        self._last = None
        self._repeat = 0

    def push(self, line):
        text = str(line)
        if text == self._last:
            self._repeat += 1
            return
        self._emit()
        self._last = text
        _print_line(text)

    def flush(self):
        self._emit()

    def _emit(self):
        if self._repeat:
            _print_line("  … 上一行重复 %d 次" % self._repeat)
            self._repeat = 0


class _LineBuffer:
    """TUI 模式下把事件存起来；万一 TUI 起不来，退出后仍能回放。"""

    def __init__(self, limit=400):
        self._lines = []
        self._limit = limit
        self._lock = threading.Lock()

    def push(self, line):
        with self._lock:
            self._lines.append(str(line))
            if len(self._lines) > self._limit:
                del self._lines[:len(self._lines) - self._limit]

    def snapshot(self):
        with self._lock:
            return list(self._lines)


def summary_lines(hook, opts, buffer=None):
    """汇总的**文本行**（不打印）。

    TUI 内 `/superagent` 退出大屏后要把同样的内容贴回对话区，而 CLI 入口
    仍然逐行打印；两边共用这一份格式化，避免出现「命令行看到的汇总」和
    「TUI 看到的汇总」两套措辞。
    """
    summary = hook.get("summary") or {}
    stats = hook.get("stats") or {}
    out = ["", "=" * 62, "Superagent 汇总"]
    if hook.get("error"):
        out.append("  错误：%s" % hook["error"])
    tools = stats.get("tools", "-")
    if isinstance(tools, dict):
        tools = "%s 个（loaded=%s%s）" % (
            tools.get("count", "?"), tools.get("loaded", False),
            ("，错误：" + str(tools["error"])) if tools.get("error") else "")
    out.append("  模式：%s   工具目录：%s" % (stats.get("mode", "-"), tools))
    out.append("  会话：总数 %s / 完成 %s / 失败 %s / 待审批 %s"
               % (summary.get("total", 0), summary.get("done", 0),
                  summary.get("failed", 0),
                  summary.get("waiting_approvals", 0)))
    unfinished = summary.get("unfinished") or []
    if unfinished:
        out.append("  未完成：%s" % ", ".join(unfinished))
    for row in summary.get("sessions", []):
        out.append("    [%s] %-13s steps=%-2s %s"
                   % (row.get("session_id"), row.get("state"),
                      row.get("steps", 0),
                      ("error=" + str(row["error"])) if row.get("error") else ""))
    approvals = hook.get("approvals") or []
    if approvals:
        out.append("  审批：%s" % json.dumps(approvals, ensure_ascii=False))
    else:
        out.append("  审批：未触发")
    if hook.get("out_file"):
        out.append("  审批后落盘：%s" % hook["out_file"])
    if summary.get("snapshot_dir"):
        out.append("  快照目录：%s" % summary["snapshot_dir"])
    if buffer is not None and not hook.get("tui_ok"):
        lines = buffer.snapshot()[-20:]
        if lines:
            out.append("  —— 事件回放（最后 %d 行）——" % len(lines))
            for line in lines:
                out.append("  " + line)
    out.append("  退出码：%s" % hook.get("rc", 1))
    out.append("=" * 62)
    return out


def _print_summary(hook, opts, buffer=None):
    summary = hook.get("summary") or {}
    stats = hook.get("stats") or {}
    if opts["json"]:
        payload = dict(summary)
        payload.update({k: stats.get(k) for k in ("mode", "tools", "agent_entry")
                        if k in stats})
        payload["approvals"] = hook.get("approvals", [])
        payload["out_file"] = hook.get("out_file", "")
        payload["rc"] = hook.get("rc", 1)
        if hook.get("error"):
            payload["error"] = hook["error"]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    for line in summary_lines(hook, opts, buffer):
        _print_line(line)


# ── 入口 ──────────────────────────────────────────────────────────

def _tui_available():
    try:
        from .tui.terminal import build_terminal_session  # noqa: F401
        from .tui_monitor import mount_monitor             # noqa: F401
        return True
    except Exception:                                      # noqa: BLE001
        return False


def _interactive(opts):
    return bool(opts["tui"] and sys.stdin.isatty() and sys.stdout.isatty()
                and _tui_available())


def cmd_superagent(argv) -> int:
    """CLI 子命令入口；返回进程退出码（0 成功 / 1 有失败 / 2 参数错 / 3 内部错）。"""
    try:
        parsed = _parse_argv(list(argv or ()))
    except (ValueError, TypeError) as exc:
        sys.stderr.write("superagent: %s\n\n%s" % (exc, USAGE))
        return 2
    if parsed == "help":
        print(USAGE)
        return 0

    from ..core.event_bus import EventBus
    bus = EventBus()
    hook = {"done": threading.Event(), "ready": threading.Event(),
            "stop": threading.Event(),
            "loop": None, "runtime": None, "rc": 1, "summary": None,
            "approvals": [], "tui_ok": False,
            "error": "", "out_file": ""}

    interactive = _interactive(parsed)
    buffer = _LineBuffer()
    text_writer = _TextWriter()
    writer = buffer.push if interactive else text_writer.push
    if interactive:
        _print_line("[superagent] TUI 监控中：a=同意 / r=拒绝 / q=退出；"
                    "%.1fs 后自动同意待审批项" % parsed["auto_approve"])
    else:
        _print_line("[superagent] 文本模式：%d 个会话，总时限 %.0fs"
                    % (parsed["sessions"], parsed["duration"]))

    thread = threading.Thread(target=_worker, args=(parsed, bus, hook, writer),
                              name="superagent-driver", daemon=True)
    thread.start()
    if not hook["ready"].wait(15.0):
        sys.stderr.write("superagent: 运行时 15 秒未就绪，已中止\n")
        return 3

    if interactive:
        try:
            reason, err = _mount_tui(bus, hook)
        finally:
            # `mount_monitor` 的退出键不止 q（`_is_quit_key` 还认 Esc / Ctrl+C /
            # Ctrl+Q，见 tui_monitor.py:983）。统一在退出路径收口，避免换一种
            # 退出键又回到「主线程陪跑」；会话已收敛时置位无副作用。
            hook["stop"].set()
        hook["tui_ok"] = reason == "ok"
        if err:
            _print_line("[superagent] TUI 不可用，降级文本：%s" % err)

    thread.join(timeout=parsed["duration"] + 15.0)
    if thread.is_alive():
        hook["error"] = "驱动线程未在时限内退出"
        hook["rc"] = 1
    text_writer.flush()
    _print_summary(hook, parsed, buffer if interactive else None)
    return int(hook.get("rc", 1))


def run_slash(a1="", a2="", status=None) -> None:
    """`/superagent` 斜杠命令：复用 CLI 入口，默认文本模式（不抢 TUI 画布）。"""
    argv = [a1] if a1 else []
    if a2:
        argv.extend(str(a2).split())
    if "--no-tui" not in argv:
        argv.append("--no-tui")
    cmd_superagent(argv)
    return None
