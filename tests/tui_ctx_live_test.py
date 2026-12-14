# -*- coding: utf-8 -*-
"""上下文进度条实时性回归。

[2026-10-31 用户实测] 「为什么上下文进度条不是实时刷新」

根因：`_usage()` 只更新 token 计数，不碰 `ctx_ratio`；上下文占用只有
`client.status()` 给，而它只在 turn 收尾/重连时被调 —— 于是进度条要等
下一轮才动。
修法：usage 事件（每步 LLM 调用后都有）按 300ms 去抖拉一次 status，
回合收尾（final）再强制拉一次收口。

本测试锁四件事：
  1. usage 事件之后 ctx_ratio / ctx_chars 立刻更新；
  2. 300ms 内的第二条 usage 被去抖，不重复打 HTTP；
  3. 超过窗口后能再拉一次（不是只刷一次的死逻辑）；
  4. final 收尾无论节流都强制刷一次。

运行：python tests/tui_ctx_live_test.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"

from tui_app_test import _app  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + str(name)
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _wire(app, client):
    """让 status() 返回带 ctx 投影的数据，并记下被调次数。"""
    calls = []
    box = {"ratio": 42.0, "chars": 420000}

    def fake_status(retries=None):
        calls.append(1)
        return {"model": "M", "session": "main", "workspace": "ws",
                "ctx": {"chars": box["chars"], "ratio": box["ratio"],
                        "budget": 1000000}}

    client.status = fake_status
    return calls, box


# 1) usage 之后立刻刷新
app, client, term = _app()
calls, box = _wire(app, client)
check("初始进度为空", float(getattr(app.st, "ctx_ratio", 0.0) or 0.0) == 0.0)
app.apply_event("usage", {"prompt": 100, "completion": 10})
check("usage 后 ctx_ratio 立刻更新", app.st.ctx_ratio == 42.0, app.st.ctx_ratio)
check("usage 后 ctx_chars 立刻更新", app.st.ctx_chars == 420000, app.st.ctx_chars)
check("确实拉了一次 status", len(calls) == 1, len(calls))

# 2) 300ms 内第二次 usage 被去抖
app.apply_event("usage", {"prompt": 120, "completion": 8})
check("300ms 内不重复拉 status", len(calls) == 1, len(calls))

# 3) 超过窗口后会再拉（证明不是一次性逻辑）
time.sleep(0.32)
box["ratio"] = 55.0
app.apply_event("usage", {"prompt": 140, "completion": 8})
check("超过去抖窗口后再拉一次", len(calls) == 2, len(calls))
check("第二次刷新拿到新比例", app.st.ctx_ratio == 55.0, app.st.ctx_ratio)

# 4) 回合收尾（end）强制刷新：即使刚拉过也要再拉一次
# [2026-11-08 修·测试按真实契约] 服务端**终局** end 必带 turn_id
# （server/routes_chat.py：`turn.buffer.push("end", {"turn_id": ...})`）。
# 不带 turn_id 的 end 是 agent 层收尾（tui_events._ev_final 只清 ask、不做
# 终局复位），拿它当终局断言「强制刷新」会与 2026-11-07 的身份收尾设计矛盾。
box["ratio"] = 66.0
before = len(calls)
app.apply_event("end", {"status": "ok", "turn_id": "t1"})
check("回合收尾后强制刷新（多拉一次）", len(calls) == before + 1, len(calls))
check("收尾后比例是最新的", app.st.ctx_ratio == 66.0, app.st.ctx_ratio)

print()
if FAILS:
    print("失败 %d 项：" % len(FAILS))
    for f in FAILS:
        print("  - " + f)
    sys.exit(1)
print("上下文进度条实时刷新回归全部通过")
