# -*- coding: utf-8 -*-
"""CLI 停服务端引擎的口径：`/goal stop` / `/team stop` 必须**先问接口端**，且不许谎报。

[2026-10-16 新增] 由来（真缺陷）：引擎有两个入口 —— CLI 当场跑（in-process）与服务端
后台跑（`/v1/mode/*`，即 Web 控制台起的那些）。`routes_mode.stop` 才是服务端那条的
**合作式停止**（置作业标记 → 引擎回调里 `_stopped(jid)` 抛 CircuitBreak / 把 team
预算压到 0）。而 CLI 的 `/goal stop` 原来只调 `mark_interrupted()`（写本地 PAUSED 标记）
就打印「已停下」—— 实测后果是：Web 上起一个目标/专家团，回 CLI 打 `/goal stop`，
界面说已停，**服务端那一轮照跑照烧 token**。

本用例钉住：问到就在，问不到就**明说问不到**，绝不代替接口端宣布"已停"。
运行：python tests/mode_stop_cli_test.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_modestop_")

from xlly_harness.cli import slash_commands as SC  # noqa: E402
from xlly_harness.client.api import XllyClient as _ApiClient

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


class FakeClient(_ApiClient):
    """只实现 _req，记录调用（这是 CLI 与接口端唯一的接触面）。"""

    def __init__(self, reply=None, boom=False):
        self.calls = []
        self.reply = reply
        self.boom = boom

    def _req(self, method, path, payload=None, **kw):
        self.calls.append((method, path, payload))
        if self.boom:
            raise RuntimeError("connection refused")
        return self.reply


def t1_ok_path():
    print("\n[T1] 接口端说停到了 -> 如实转述它的话，并确实打了那个接口")
    c = FakeClient(reply={"ok": True, "jid": "j1", "kind": "goal",
                          "message": "目标模式：当前步骤跑完即暂停（落 GOAL_PAUSED）"})
    out = SC.run_command_capture(c, "/goal stop")
    check("打了 POST /v1/mode/stop", c.calls == [("POST", "/v1/mode/stop", {"jid": ""})],
          c.calls)
    check("转述接口端的话", "当前步骤跑完即暂停" in out, out.strip()[:120])
    check("没有本地态时如实说未改动（不假装写了）", "本地状态未改动" in out or "已暂停" in out,
          out.strip()[:160])


def t2_server_down():
    print("\n[T2] 接口端连不上 -> 必须明说没确认到，禁说『已停下』")
    c = FakeClient(boom=True)
    out = SC.run_command_capture(c, "/goal stop")
    check("点出没能确认", "没能确认服务端已停" in out, out.strip()[:120])
    check("给出原因", "接口端没连上" in out, out.strip()[:160])
    check('不出现「已停下」这种断言', "已停下" not in out, out.strip()[:160])


def t3_no_job():
    print("\n[T3] 接口端回 error（没有在跑的任务）-> 照实说，不谎报")
    c = FakeClient(reply={"error": "没有在跑的任务：(空)"})
    out = SC.run_command_capture(c, "/goal stop")
    check("转述接口端的原因", "没有在跑的任务" in out, out.strip()[:140])
    check('仍然不出现「已停下」', "已停下" not in out, out.strip()[:140])


def t4_no_client():
    print("\n[T4] 没有后端连接（client=None）-> 明说只能标本地状态")
    out = SC.run_command_capture(None, "/goal stop")
    check("点出没有连到后端", "没有连到后端" in out, out.strip()[:140])
    check('不出现「已停下」', "已停下" not in out, out.strip()[:140])


def t5_team_stop():
    print("\n[T5] /team stop：同一套口径（以前根本没有这条命令）")
    c = FakeClient(reply={"ok": True, "jid": "j2", "kind": "team",
                          "message": "专家团：会在下一个阶段边界停下"})
    out = SC.run_command_capture(c, "/team stop")
    check("打了 POST /v1/mode/stop", c.calls == [("POST", "/v1/mode/stop", {"jid": ""})],
          c.calls)
    check("转述接口端的话", "下一个阶段边界停下" in out, out.strip()[:140])
    check("说明产出保留可续跑", "resume" in out or "保留" in out, out.strip()[:180])

    c2 = FakeClient(boom=True)
    out2 = SC.run_command_capture(c2, "/team stop")
    check("连不上时指引 Ctrl+C（前台跑着的那轮只能这样停）",
          "Ctrl+C" in out2, out2.strip()[:160])
    check("/team stop 连不上时也不谎报", "已停下" not in out2, out2.strip()[:160])


def t6_usage_mentions_stop():
    print("\n[T6] 用法提示里要提到 stop（否则用户不知道有这条）")
    o1 = SC.run_command_capture(None, "/goal")
    o2 = SC.run_command_capture(None, "/team")
    check("/goal 用法含 stop", "stop" in o1, o1.strip()[:120])
    check("/team 用法含 stop", "stop" in o2, o2.strip()[:140])


def t7_team_reset():
    print("\n[T7] /team reset：丢弃上轮进度（clear_team_state 不许是死代码）")
    from xlly_harness.agents import team_engine as TE
    import io as _io
    import json as _json
    import os as _os

    p = TE._state_path()
    _os.makedirs(_os.path.dirname(p), exist_ok=True)
    with _io.open(p, "w", encoding="utf-8") as f:
        _json.dump({"goal": "上一轮实验", "experts": [{"role": "coder"}]}, f)
    check("先造出一份「上轮未跑完」的进度", _os.path.exists(p))

    out = SC.run_command_capture(None, "/team reset")
    check("提示已丢弃", "已丢弃" in out, out.strip()[:90])
    check("进度文件真的没了", not _os.path.exists(p))
    check("resume 接不上了（读回空）", not (TE.load_team_state() or {}))

    # 没有进度时**不许假装清掉了**
    out2 = SC.run_command_capture(None, "/team reset")
    check("没有进度时如实说没有",
          "没有可清" in out2 and "已丢弃" not in out2, out2.strip()[:90])

    # 用法提示里要有 reset
    o3 = SC.run_command_capture(None, "/team")
    check("/team 用法含 reset", "reset" in o3, o3.strip()[:160])


if __name__ == "__main__":
    t1_ok_path()
    t2_server_down()
    t3_no_job()
    t4_no_client()
    t5_team_stop()
    t6_usage_mentions_stop()
    t7_team_reset()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("CLI 停服务端引擎测试全部通过")
    sys.exit(0)
