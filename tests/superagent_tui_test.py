#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TUI 内 `/superagent` 的 App 层验收（无真实 pty，可复跑）。

为什么这样测
------------
本轮目标不是「证明终端能启动」，而是「superagent 能在**现有 TUI** 里被正常
使用」。因此直接用 App + 脚本终端：

- 终端把**每一帧文本**记下来，按键脚本只依据「用户看到的画面」决定下一步
  （看到三区才按 Tab、看到活跃会话归零才按 q），不依赖 sleep 猜时序；
- **审批键例外**：`a` 不只看画面文字，还要等「监控视图的 `pending_approvals`
  与运行时的 `waiting_approvals()` 同时 > 0」才按（见 `_pump_approve`）。
  原因（2026-11-13 实测）：视图计数是事件流自己累加的，`approval_request`
  之后若有普通 `session_state` 到达会把计数清零，而「出帧」到「读键」之间
  还有一拍 —— 固定节奏盲按会撞进这个窗口，键送到 `_superagent_decide` 时
  待审批已是 0，于是「按了没人接」，整轮只剩 60 秒预算耗尽的超时症状。
  现在等待有上界（`APPROVE_BUDGET`），按了没回灌（`hook["approvals"]`
  不增长）会重按（`retries` 记账），上界到点或重按用尽则**响亮失败**并打印
  可判读的状态快照，不再只剩一个超时；
- 覆盖：输入 `/superagent -n 3` → 大屏三区 → Tab / Shift+Tab 焦点改写 →
  待审批提示 → a 同意 → 会话跑完 → q 退回对话 → TUI 继续响应按键；
- 全程有 60 秒预算，到点强制按 q，测试不会挂死。

真实运行时隔离
--------------
``XLLY_SUPERAGENT_SNAPSHOT_DIR`` 指向临时目录，快照不落到仓库数据根；
审批后写入的文件本身就在系统临时目录里（`build_plans` 的选择），不碰工作区。
"""
from __future__ import annotations

import atexit
import io
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILS = []
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)")


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> " + str(detail)))
    if not cond:
        FAILS.append(name)
    return bool(cond)


def _plain(frame):
    return [_ANSI.sub("", str(line)) for line in frame]


class ApproveGateTimeout(RuntimeError):
    """审批闸门在上界内既没等到 pending、也没看到回灌（响亮失败）。"""


class ScriptTerm:
    """记录帧、按画面回键的假终端（接口与 App/Terminal 契约一致）。"""

    #: 审批闸门的三个上界：首次观察到 pending 后最多等这么久；重按间隔；
    #: 最多按几次。20s < 60s 总预算，保证失败是「闸门报错」而不是「超时」。
    APPROVE_BUDGET = 20.0
    FEEDBACK_WAIT = 2.5
    MAX_ATTEMPTS = 4

    def __init__(self, size=(120, 36), budget=60.0):
        self._size = size
        self.frames = []
        self.out = io.StringIO()
        self.mouse = True
        self.cursor_style = "block"
        self.steps = []
        self.timed_out = False
        self.seen_monitor = False
        self.sent = {"tab": False, "back": False, "approve": False, "quit": False}
        self._deadline = time.monotonic() + float(budget)
        # —— 审批闸门记账（见 _pump_approve）——
        self.app = None                 # 由 _run 注入，用于读运行时真实状态
        self.approve_ok = False         # 决策真的回灌了（hook["approvals"] 增长）
        self.approve_attempts = 0
        self.approve_first_at = None
        self.approve_last_press = 0.0
        self.approvals_at_first_press = 0
        self.retries = []
        self.approve_fail = ""

    # —— 终端契约 ——
    def size(self):
        return self._size

    def draw(self, frame, cursor=None):
        self.frames.append((list(frame), cursor))

    def enter(self):
        pass

    def leave(self):
        pass

    def clear(self):
        pass

    def set_mouse(self, on):
        self.mouse = bool(on)

    def set_cursor_style(self, style="block", blink=True):
        self.cursor_style = str(style)
        self.cursor_blink = bool(blink)

    def read_event(self, timeout=0.06):
        return self.read_key(timeout)

    def read_key(self, timeout=0.06):
        """按「上一帧」决定下一个键；返回 None 表示这一拍不按键。"""
        time.sleep(0.02)
        text = self.text()
        if (time.monotonic() > self._deadline
                and not self.sent["approve"] and not self.approve_fail):
            # 预算耗尽时如果审批根本没见过/没回灌，先补一份可判读的快照，
            # 再按 q 收尾 —— 让失败原文是「审批闸门」而不是「超时」。
            self.approve_fail = "总预算耗尽仍未观察到 pending 与回灌"
            print(self.diagnose(self.approve_fail))
        if time.monotonic() > self._deadline:
            self.timed_out = True
            if not self.sent["quit"]:
                self.sent["quit"] = True
                self.steps.append("timeout-q")
                return "q"
            return None
        if "多会话监控" in text:
            self.seen_monitor = True
        if not self.seen_monitor:
            return None
        if (not self.sent["tab"] and self._focused("SA-00")
                and "SA-01" in text):
            self.sent["tab"] = True
            self.steps.append("tab")
            return "tab"
        if (self.sent["tab"] and not self.sent["back"]
                and self._focused("SA-01")):
            self.sent["back"] = True
            self.steps.append("shift+tab")
            return "shift+tab"
        if self.sent["back"] and not self.sent["approve"]:
            return self._pump_approve()
        if (self.sent["approve"] and not self.sent["quit"]
                and "活跃会话 0" in text and "SA-00" in text):
            self.sent["quit"] = True
            self.steps.append("q")
            return "q"
        return None

    # —— 审批闸门（等 pending 真出现再按，未回灌则重按，有上界）——
    def _hook(self):
        app = getattr(self, "app", None)
        return (getattr(app, "_superagent_hook", None) or {}) if app else {}

    def _approvals_count(self):
        try:
            return len(self._hook().get("approvals") or [])
        except Exception:                                    # noqa: BLE001
            return 0

    def _pending_counts(self):
        """返回 (监控视图待审批会话数, 运行时挂起审批数)；取不到给 -1。

        两处都要读：`_superagent_decide` 的放行闸门是**视图计数**，而它可能
        被普通 `session_state` 事件清零；运行时 `waiting_approvals()` 才是
        「真有审批挂着」的事实。只有两者同时 > 0 才按，才能既避开空按，
        又不把「视图计数脱钩」误判成「没有审批」。
        """
        view, rt = -1, -1
        app = getattr(self, "app", None)
        if app is not None:
            mon = getattr(app, "_monitor", None)
            state = getattr(mon, "state", None) if mon is not None else None
            if state is not None:
                try:
                    view = sum(
                        1 for sid in state.order
                        if int(getattr(state.sessions.get(sid),
                                       "pending_approvals", 0) or 0) > 0)
                except Exception:                            # noqa: BLE001
                    view = -1
            runtime = self._hook().get("runtime")
            if runtime is not None:
                try:
                    rt = len(runtime.waiting_approvals())
                except Exception:                            # noqa: BLE001
                    rt = -1
        return view, rt

    def _press_approve(self):
        if self.approve_attempts == 0:
            self.approvals_at_first_press = self._approvals_count()
            self.steps.append("a")
        else:
            self.retries.append(
                round(time.monotonic() - self.approve_first_at, 2))
        self.approve_attempts += 1
        self.approve_last_press = time.monotonic()
        return "a"

    def _pump_approve(self):
        """审批闸门：见类注释与模块 docstring。"""
        # 回灌判定必须**先于** pending 判定：审批一旦被接走，视图计数与
        # 运行时挂起数都会立刻归零；若先判 pending，就永远看不到「已回灌」，
        # 于是错过 q 的时机、一路空等到总预算耗尽（实测踩到）。
        if (self.approve_attempts
                and self._approvals_count() > self.approvals_at_first_press):
            self.sent["approve"] = True
            self.approve_ok = True
            return None
        view, rt = self._pending_counts()
        if view <= 0 or rt <= 0:
            return None
        now = time.monotonic()
        if self.approve_first_at is None:
            self.approve_first_at = now
        if self.approve_attempts == 0:
            return self._press_approve()
        if now - self.approve_last_press < self.FEEDBACK_WAIT:
            return None
        if (now - self.approve_first_at > self.APPROVE_BUDGET
                or self.approve_attempts >= self.MAX_ATTEMPTS):
            self._loud_fail("已按 a 共 %d 次，%0.1fs 内 approvals 仍为 %d 条"
                            % (self.approve_attempts,
                               now - self.approve_first_at,
                               self._approvals_count()))
        return self._press_approve()

    def diagnose(self, reason=""):
        """把闸门失败现场拼成可判读的文本（同时用于断言 detail）。"""
        view, rt = self._pending_counts()
        hook = self._hook()
        tail = [ln.rstrip() for ln in self.last_plain()
                if any(k in ln for k in
                       ("待审批", "活跃会话", "SA-00", "a 同意", "焦点"))][:8]
        lines = [
            "!! 审批闸门失败：%s" % (reason or "未知"),
            "   监控视图待审批会话数 = %s；运行时 waiting_approvals = %s"
            % (view, rt),
            "   steps = %s；retries = %s；attempts = %d"
            % (self.steps, self.retries, self.approve_attempts),
            "   hook.approvals = %s；timed_out = %s"
            % (list(hook.get("approvals") or []), self.timed_out),
            "   最近一帧关键行：",
        ]
        lines += [("     | " + ln) for ln in (tail or ["（无可用帧）"])]
        return "\n".join(lines)

    def _loud_fail(self, reason):
        self.approve_fail = reason
        msg = self.diagnose(reason)
        print(msg)
        raise ApproveGateTimeout(msg)

    # —— 画面观察 ——
    def last_plain(self):
        if not self.frames:
            return []
        return _plain(self.frames[-1][0])

    def text(self):
        return "\n".join(self.last_plain())

    def _focused(self, sid):
        from xlly_harness.cli.tui_i18n import t
        title = t("monitor.focus.title")
        return any(title in line and sid in line for line in self.last_plain())

    def all_text(self):
        return "\n".join("\n".join(_plain(f)) for f, _c in self.frames)


def _type(app, text):
    for ch in text:
        app.handle_key(("char", ch))


def _run():
    from xlly_harness.cli import tui_loop as L
    from xlly_harness.cli.tui_i18n import t

    term = ScriptTerm()
    app = L.App(client=None, term=term)
    term.app = app                       # 审批闸门要读运行时真实状态
    started = time.monotonic()
    _type(app, "/superagent -n 3")
    app.handle_key("esc")                         # 关掉 `/` 候选面板，保留输入
    check("命令仍在输入框", app.st.composer == "/superagent -n 3",
          app.st.composer)
    app.handle_key("enter")                       # 阻塞：进入大屏并跑完整轮
    elapsed = time.monotonic() - started
    last = app._superagent_last or {}
    summary = last.get("summary") or {}

    check("退出码为 0", last.get("rc") == 0, last.get("rc"))
    check("驱动线程已收敛", last.get("thread_alive") is False, last)
    check("大屏确实挂载过", term.seen_monitor and len(term.frames) >= 3,
          len(term.frames))
    check("按键脚本全部执行", term.steps[:4] == ["tab", "shift+tab", "a", "q"],
          term.steps)
    # 闸门自证：确实等到了 pending、确实回灌了；没等到的情形要么在
    # `_pump_approve` 里抛 ApproveGateTimeout，要么在这里响亮失败。
    check("审批等到 pending 才按且决策已回灌",
          term.approve_ok and not term.timed_out,
          term.diagnose("approve_ok=%s timed_out=%s"
                        % (term.approve_ok, term.timed_out)))

    # 三区（用真实帧文本逐帧找，而不是只看最后一帧）
    all_text = term.all_text()
    top_ok = any(all(k in "\n".join(_plain(frame))
                     for k in ("多会话监控", "活跃会话", "累计 token", "焦点"))
                 for frame, _c in term.frames)
    check("顶部状态栏出现", top_ok)
    focus_ok = any(t("monitor.focus.title") in line and "SA-00" in line
                   for frame, _c in term.frames for line in _plain(frame))
    check("焦点视图出现且指向 SA-00", focus_ok)
    panel_ok = any(all(k in "\n".join(_plain(frame))
                       for k in ("并发会话", "SA-00", "SA-01", "SA-02"))
                   for frame, _c in term.frames)
    check("底部任务面板列出 3 个会话", panel_ok)
    check("底部提示带审批键", "a 同意" in all_text and "r 拒绝" in all_text
          and "q 返回" in all_text)

    # 焦点切换：SA-01 的焦点帧必须出现在 SA-00 回切之前
    focus_idx = [i for i, (frame, _c) in enumerate(term.frames)
                 if any(t("monitor.focus.title") in ln and "SA-01" in ln
                        for ln in _plain(frame))]
    back_idx = [i for i, (frame, _c) in enumerate(term.frames)
                if any(t("monitor.focus.title") in ln and "SA-00" in ln
                       for ln in _plain(frame))]
    check("Tab 后画面切到 SA-01", bool(focus_idx), term.steps)
    check("Shift+Tab 后画面回到 SA-00",
          bool(focus_idx) and bool(back_idx) and max(back_idx) > min(focus_idx),
          (focus_idx[:3], back_idx[:3]))
    check("焦点迁移被记录", last.get("focus_log") == [
        {"key": "tab", "from": 0, "to": 1},
        {"key": "shift+tab", "from": 1, "to": 0}], last.get("focus_log"))

    # 审批：画面有提示 -> a -> 决策回灌 -> 有副作用的节点真的落盘
    approval_frames = [i for i, (frame, _c) in enumerate(term.frames)
                       if "个会话待审批" in "\n".join(_plain(frame))]
    check("出现审批请求提示", bool(approval_frames), term.steps)
    approvals = last.get("approvals") or []
    check("a 键同意被回灌", approvals == [
        {"session_id": "SA-00", "source": "tui", "approved": True}], approvals)
    out_file = last.get("out_file") or ""
    body = ""
    if out_file and os.path.exists(out_file):
        with open(out_file, "r", encoding="utf-8", errors="replace") as fh:
            body = fh.read()
    check("审批后副作用节点已执行", "approved" in body, (out_file, body[:80]))
    check("会话全部完成", summary.get("total") == 3 and summary.get("done") == 3,
          summary)
    snap = last.get("snapshot_dir") or ""
    check("快照目录已生成", bool(snap) and os.path.isdir(snap), snap)

    # 退出后读键权归主循环
    check("大屏已卸载", app._monitor is None and app._monitor_active is False,
          (app._monitor, app._monitor_active))
    check("q 没有退出整个 TUI", app.st.quit is False, app.st.quit)
    app.handle_key(("char", "x"))
    check("返回对话后输入框仍可输入", app.st.composer == "x", app.st.composer)

    # 关键帧节选（写进报告，便于人工核对）
    if not term.frames:
        return elapsed
    pick = approval_frames[0] if approval_frames else (len(term.frames) - 1)
    lines = _plain(term.frames[pick][0])
    print("\n—— 关键帧节选（第 %d 帧）——" % pick)
    for line in lines:
        if any(k in line for k in ("活跃会话", "SA-00", "SA-01", "SA-02",
                                  "个会话待审批", "a 同意")):
            print("  | " + line.rstrip())
    print("—— 耗时 %.2fs · 帧数 %d ——" % (elapsed, len(term.frames)))
    return elapsed


def main():
    snap = tempfile.mkdtemp(prefix="xlly-superagent-tui-")
    # [P0-12 C3] 每跑一次曾漏一个 `xlly-superagent-tui-*`：只还原了环境变量，
    # 目录从不回收。用 `arg_parser_test.py:28-30` 的模板收口；atexit 在
    # 兜底线程/子进程退出之后跑，比在 finally 里直接删更稳。
    atexit.register(shutil.rmtree, snap, True)
    old = os.environ.get("XLLY_SUPERAGENT_SNAPSHOT_DIR")
    os.environ["XLLY_SUPERAGENT_SNAPSHOT_DIR"] = snap
    try:
        _run()
    except BaseException:                                    # noqa: BLE001
        traceback.print_exc()
        FAILS.append("exception")
    finally:
        if old is None:
            os.environ.pop("XLLY_SUPERAGENT_SNAPSHOT_DIR", None)
        else:
            os.environ["XLLY_SUPERAGENT_SNAPSHOT_DIR"] = old
    print("\n%s（失败 %d 项）" % ("全部通过" if not FAILS else "存在失败",
                                 len(FAILS)))
    if FAILS:
        print("失败项：" + ", ".join(FAILS))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
