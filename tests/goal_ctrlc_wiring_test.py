# -*- coding: utf-8 -*-
"""Ctrl+C 接线真测试：`_run_turn` 收到 KeyboardInterrupt 后必须把本轮标成 interrupted。

为什么（2026-10-18 手机实测）：用户在 /goal 自续途中按 Ctrl+C，CLI 打印「已中断」，
目标却继续跑第 2 轮。根因是 `_run_turn` 的 KI 分支只调 `client.interrupt()` 就正常返回，
meta 里没有 stop —— 引擎以为这轮正常结束。之前只测了"标记函数本身"（`_mark_turn_interrupted`），
**没测接线**：真正调用它的那段代码是否被执行。本用例用 fake client 让 `stream()` 抛
KeyboardInterrupt，走真实 `_run_turn` 代码路径，断言：
  1. `_TURN_META["stop"] == "interrupted"`（引擎据此 PAUSED）；
  2. 后端 `client.interrupt(turn_id)` 被调用（尽力让服务端也停）；
  3. 函数**正常返回**（普通对话不炸）；
  4. 之后 `_turn_usage_meta()` 能把它透出来（与引擎同源）。
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_ctrlcwire_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


class _FakeRpl(object):
    def __init__(self):
        self._TURN_META = {}
        self._ASK_STATE = {"active": False}
        self._STEER_ECHOED = []
        self._reconnect_calls = 0

    def _reconnect(self, client, quiet=True):
        self._reconnect_calls += 1
        return True


class _FakeClient(object):
    """最小 client：chat 立即给 turn_id；stream 抛 KeyboardInterrupt（模拟 Ctrl+C）。"""

    def __init__(self):
        self.interrupted = []
        self.chat_calls = 0

    def chat(self, text, session=None, images=None, goal_auto=False):
        # [2026-11-08 R136.29] 跟真实签名对齐（goal 轻量回合会带 goal_auto）。
        self.chat_calls += 1
        return {"turn_id": "turn-xyz"}

    def stream(self, turn_id, on_idle=None):
        raise KeyboardInterrupt
        yield  # pragma: no cover  （保持 generator 语义）

    def interrupt(self, turn_id):
        self.interrupted.append(turn_id)
        return {"ok": True}


def main():
    from xlly_harness.cli import session_loop as SL
    from xlly_harness.cli.slash_commands import _turn_usage_meta

    print("=" * 62)
    print("Ctrl+C 接线：_run_turn -> _TURN_META.stop=interrupted")
    print("=" * 62)

    fake_rpl = _FakeRpl()
    fake_client = _FakeClient()

    # 把 _run_turn 依赖的模块级名字换掉（都是 session_loop 命名空间里的符号）
    _saved = {}
    for nm in ("_RPL", "_status_stop", "_flush_md", "_print_turn_meta",
               "_status_tick", "_read_user_input_nonblock", "_note_said",
               "_route_input", "_log"):
        _saved[nm] = getattr(SL, nm, None)
    try:
        SL._RPL = lambda: fake_rpl
        SL._status_stop = lambda *a, **k: None
        SL._flush_md = lambda *a, **k: None
        SL._print_turn_meta = lambda *a, **k: None
        SL._status_tick = lambda *a, **k: None
        SL._read_user_input_nonblock = lambda: None
        SL._note_said = lambda *a, **k: None
        SL._route_input = lambda line: ("noop", "")
        SL._log = lambda *a, **k: None

        print()
        print("1. stream 抛 KeyboardInterrupt -> _run_turn 正常返回")
        try:
            SL._run_turn(fake_client, "测试中断")
            ok = True
            err = ""
        except BaseException as e:                              # noqa: BLE001
            ok, err = False, "%s: %s" % (type(e).__name__, e)
        check("_run_turn 没有把异常抛出去（普通对话不炸）", ok, err)

        print()
        print("2. 本轮被标成 interrupted（引擎据此停下）")
        check("_TURN_META.stop == interrupted",
              fake_rpl._TURN_META.get("stop") == "interrupted",
              fake_rpl._TURN_META)
        meta = _turn_usage_meta(fake_rpl)
        check("_turn_usage_meta 透出 stop=interrupted",
              meta.get("stop") == "interrupted", meta)

        print()
        print("3. 后端也收到 interrupt（尽力让服务端那半也停）")
        check("client.interrupt 被调用一次",
              fake_client.interrupted == ["turn-xyz"], fake_client.interrupted)
        check("chat 只发了 1 次（没有重试/重发）",
              fake_client.chat_calls == 1, fake_client.chat_calls)
    finally:
        for nm, val in _saved.items():
            if val is not None:
                setattr(SL, nm, val)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("Ctrl+C 接线测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
