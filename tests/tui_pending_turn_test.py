# -*- coding: utf-8 -*-
"""TUI 残留回合续跑可见性（2026-11-03）回归。

背景：WebUI 早就有「未完成回合」banner + 续跑按钮；TUI 此前只在**回合进行中
丢流**时自动 resubscribe，**启动时**的 pending turn 完全不提示（用户以为任务
没了）。现在：连接成功后检测 `/v1/turns/pending`，有残留就提示
「发现未完成回合（步骤 N）：任务 · 输入 /turn resume 接续」；命令显式续跑。

口径
----
· `_notice_pending_turn()`：有 pending 返回 True 并提示；没有返回 False；
· `_resume_pending_turn()`：后台 `resume_turn` + `_stream_turn`；失败如实
  报错（不假装成功）；回合进行中拒绝；
· `/turn resume` 走命令分发；不自动续跑（避免用户不知情）。
"""
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tpend-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from types import SimpleNamespace

from xlly_harness.cli import tui_app as V  # noqa: E402
from xlly_harness.cli.tui_reconnect import ReconnectMixin  # noqa: E402
from xlly_harness.cli.tui_cmdrun import CmdRunMixin  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Client:
    def __init__(self, pending=None, resume=None):
        self._pending = pending
        self._resume = resume
        self.resumed_with = []

    def pending_turn(self):
        return self._pending

    def resume_turn(self, tid):
        self.resumed_with.append(tid)
        return self._resume if self._resume is not None else {"resumed": False}


class _Me(ReconnectMixin, CmdRunMixin):
    def __init__(self, client, running=False):
        self.client = client
        self.running = running
        self.turn_id = ""
        self.events = _Q()
        self.notices = []
        self.dirty = False
        self.st = SimpleNamespace(agent_mode="build", streaming=False,
                                  stream_t0=0.0)
        self._streamed = []

    def _notice(self, text):
        self.notices.append(str(text))

    def _stream_turn(self, tid, ticket=None):
        # [2026-11-07 · 第二步] 接续也带发起时归属（ticket）；桩同步签名即可，
        # 断言仍只看 turn_id。
        self._streamed.append(tid)

    _resume_pending_turn_called = 0


class _Q:
    def __init__(self):
        self.items = []

    def put(self, item):
        self.items.append(item)

    def drain(self, timeout=1.0):
        end = time.time() + timeout
        while time.time() < end:
            if len(self.items) >= 1 and any(k == "_done" for k, _ in self.items):
                return
            time.sleep(0.01)


PENDING = {"pending": True,
           "turn": {"turn_id": "t-old", "step": 7,
                    "task": "把构建脚本跑通并提交证据"}}


# ── 1. 提示 ──────────────────────────────────────────
def t1_notice():
    print("[1] 有 pending：提示步骤/任务/命令；无 pending 不提示")
    me = _Me(_Client(pending=PENDING))
    ok = me._notice_pending_turn()
    check("返回 True", ok is True)
    check("提示未完成回合", any("未完成回合" in n for n in me.notices),
          me.notices)
    check("带步骤 7", any("步骤 7" in n for n in me.notices), me.notices)
    check("带任务摘要", any("构建脚本" in n for n in me.notices), me.notices)
    check("告诉用户 /turn resume",
          any("/turn resume" in n for n in me.notices), me.notices)

    me2 = _Me(_Client(pending={"pending": False}))
    check("无 pending 返回 False", me2._notice_pending_turn() is False)
    check("无 pending 不提示", me2.notices == [], me2.notices)


# ── 2. 续跑成功 ──────────────────────────────────────
def t2_resume_ok():
    print("[2] 续跑成功：resume_turn(turn_id) + 订阅新回合 + 收尾 _done")
    cli = _Client(pending=PENDING,
                  resume={"resumed": True, "turn_id": "t-new"})
    me = _Me(cli)
    me._resume_pending_turn()
    check("置 running", me.running is True)
    check("进入 streaming", me.st.streaming is True)
    me.events.drain()
    check("用旧 turn_id 续跑", cli.resumed_with == ["t-old"], cli.resumed_with)
    check("订阅新 turn_id", me._streamed == ["t-new"], me._streamed)
    check("turn_id 更新", me.turn_id == "t-new", me.turn_id)
    check("收尾事件", any(k == "_done" for k, _ in me.events.items))
    check("无 error 事件", not any(k == "error" for k, _ in me.events.items),
          me.events.items)


# ── 3. 失败如实报错 ──────────────────────────────────
def t3_resume_fail():
    print("[3] 续跑未生效：error 事件如实说明，不假装成功")
    cli = _Client(pending=PENDING, resume={"resumed": False,
                                           "reason": "journal 已清理"})
    me = _Me(cli)
    me._resume_pending_turn()
    me.events.drain()
    errs = [d.get("error") for k, d in me.events.items if k == "error"]
    check("有 error 事件", bool(errs), me.events.items)
    check("带原因", any("journal" in str(e) for e in errs), errs)
    check("没有订阅假回合", me._streamed == [], me._streamed)


# ── 4. 回合进行中拒绝 + 无 pending ───────────────────
def t4_guards():
    print("[4] 回合进行中拒绝；无 pending 明确提示")
    me = _Me(_Client(pending=PENDING), running=True)
    me._resume_pending_turn()
    check("提示等回合结束",
          any("进行中" in n for n in me.notices), me.notices)
    check("没有发起续跑", me.client.resumed_with == [])

    me2 = _Me(_Client(pending={"pending": False}))
    me2._resume_pending_turn()
    check("提示没有可续跑回合",
          any("没有可续跑" in n for n in me2.notices), me2.notices)


# ── 5. 命令分发 /turn resume ─────────────────────────
def t5_command():
    print("[5] 命令分发：/turn resume 调续跑")
    calls = []
    me = _Me(_Client())
    me._resume_pending_turn = lambda: calls.append(1)
    me._run_command("/turn resume")
    check("分发到续跑", calls == [1], calls)
    me._run_command("/resume-turn")
    check("别名也生效", calls == [1, 1], calls)


# ── 6. CLI 同款 /turn 入口（与 TUI 同一契约） ────────
def t6_cli():
    print("[6] CLI /turn [resume]：与 TUI 同一契约")
    import io
    from contextlib import redirect_stdout
    from xlly_harness.cli import slash_commands as SC

    cli = _Client(pending=PENDING,
                  resume={"resumed": True, "turn_id": "t-cli"})
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = SC._slash_turn_cmd("", cli)
    out = buf.getvalue()
    check("无参数只报状态（rc=0）", rc == 0, rc)
    check("状态含步骤与任务",
          "步骤 7" in out and "构建脚本" in out, out)
    check("告诉用户 /turn resume", "/turn resume" in out, out)

    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        rc2 = SC._slash_turn_cmd("resume", cli)
    out2 = buf2.getvalue()
    check("resume 返回 0", rc2 == 0, rc2)
    check("已接续成功输出", "已接续回合" in out2, out2)

    cli2 = _Client(pending={"pending": False})
    buf3 = io.StringIO()
    with redirect_stdout(buf3):
        SC._slash_turn_cmd("resume", cli2)
    check("无 pending 明确提示",
          "没有可续跑" in buf3.getvalue(), buf3.getvalue())

    # 分派入口：/turn 由 _slash_resume_cmd 转入（预算原因合并）
    buf4 = io.StringIO()
    with redirect_stdout(buf4):
        SC._slash_resume_cmd("/turn", "resume", cli, {})
    check("/turn 走恢复类分派", "已接续回合" in buf4.getvalue(),
          buf4.getvalue())


def main():
    print("[*] TUI 残留回合续跑可见性（离线）")
    t1_notice()
    t2_resume_ok()
    t3_resume_fail()
    t4_guards()
    t5_command()
    t6_cli()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("TUI 残留回合续跑可见性测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
