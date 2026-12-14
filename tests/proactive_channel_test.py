# -*- coding: utf-8 -*-
"""主动提醒渠道（2026-11-03）的离线回归。

口径
----
· `events/channels.push()`：写 `<数据根>/proactive_outbox.jsonl`（可追溯）+
  publish 一个 `proactive` bus 事件（服务端把它桥到 `/v1/events/stream`）；
· 规则 `action = "proactive"` 走 `events/actions.run_action` 落到同一个 outbox；
· 主动闸门拦截时不产生任何提醒/不记账（端到端：triggers + 渠道）；
· 工具 `proactive action=inbox` 能读回最近提醒；`read/clear` 幂等；
· 渠道异常不打断发布（bus 转发器异常隔离）。

纯离线：临时数据根，不启服务、不联网。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-pch-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

import importlib

from xlly_harness.events import channels as CH  # noqa: E402
from xlly_harness.events import actions as A  # noqa: E402

# 注意：`events/__init__.py` 里 `bus` 是**函数**（from .bus import bus），
# `from xlly_harness.events import bus` 拿到的是函数不是模块 —— 显式取子模块。
B = importlib.import_module("xlly_harness.events.bus")
from xlly_harness.events.bus import Event  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __init__(self, **kw):
        self.kw = kw

    def __enter__(self):
        from xlly_harness import config
        self.old_root = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-pch-env-")
        config.ROOT_DIR = self.dir
        self.old = {k: os.environ.get(k) for k in self.kw}
        for k, v in self.kw.items():
            os.environ[k] = str(v)
        return self

    def __exit__(self, *exc):
        from xlly_harness import config
        config.ROOT_DIR = self.old_root
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


# ── 1. outbox：写/读/清 ───────────────────────────────
def t1_outbox():
    print("[1] outbox：push / read / clear")
    with _Env():
        CH.clear()
        r = CH.push("构建失败", "CI 红了：3 个用例失败", {"kind": "ci.fail"})
        check("push 返回 outbox=True", r.get("outbox") is True, r)
        CH.push("第二提醒", "内存到 90%")
        rows = CH.read(limit=10)
        check("读到两条", len(rows) == 2, rows)
        check("内容正确", rows[0]["title"] == "构建失败"
              and "CI 红了" in rows[0]["content"], rows[0])
        check("limit 生效", len(CH.read(limit=1)) == 1)
        check("文件存在", os.path.isfile(CH.outbox_path()), CH.outbox_path())
        check("clear 成功", CH.clear() is True)
        check("清空后为空", CH.read() == [])


# ── 2. bus 转发器（进程内桥）─────────────────────────
def t2_forwarder():
    print("[2] bus 转发器：只转指定 kind + 异常隔离")
    got = []
    fw = B.add_forwarder(lambda ev: got.append((ev.kind, ev.data)),
                         kinds=("proactive",))
    try:
        B.publish("battery.low", {"pct": 5})
        check("其他 kind 不转发", got == [], got)
        B.publish("proactive", {"title": "t", "content": "c"})
        check("proactive 被转发", len(got) == 1 and got[0][0] == "proactive", got)
    finally:
        B.remove_forwarder(fw)
    # 异常隔离：转发器抛异常不能影响发布返回
    def _boom(ev):
        raise RuntimeError("channel down")
    fw2 = B.add_forwarder(_boom)
    try:
        n = B.publish("proactive", {"title": "x"})
        check("转发器异常不打断发布", isinstance(n, int), n)
    finally:
        B.remove_forwarder(fw2)


# ── 3. action=proactive ───────────────────────────────
def t3_action():
    print("[3] 规则 action=proactive 落到 outbox")
    with _Env():
        CH.clear()
        ev = Event("alert.down", {"svc": "api", "msg": "服务报错"})
        A.run_action({"action": "proactive",
                      "params": {"title": "服务挂了：{kind}",
                                 "content": "对端报错：{kind}"}}, ev)
        rows = CH.read()
        check("outbox 有一条", len(rows) == 1, rows)
        check("模板已展开", rows and "alert.down" in rows[0]["title"]
              and rows[0]["content"], rows)
        check("source=event", rows and rows[0].get("source") == "event")


# ── 4. 端到端：闸门放行才投递 ─────────────────────────
def t4_trigger_gate():
    print("[4] triggers + 闸门：放行才投递，拦截不投递")
    from xlly_harness.events import triggers as T

    class _Store:
        def __init__(self, rules):
            self.rules = list(rules)

        def cached_list(self, ttl=1.0):
            return list(self.rules)

        def list_all(self):
            return list(self.rules)

    rule = {"id": "p1", "on": "alert.down", "action": "proactive",
            "params": {"title": "主动：{kind}", "content": "{msg}"},
            "proactive": True}

    with _Env(XLLY_EVENT_PROACTIVE=1, XLLY_PROACTIVE_MIN_SCORE=0,
              XLLY_PROACTIVE_MAX_PER_DAY=5,
              XLLY_PROACTIVE_MIN_INTERVAL_MINUTES=0,
              XLLY_PROACTIVE_QUIET_FROM=0, XLLY_PROACTIVE_QUIET_TO=0):
        CH.clear()
        eng = T.TriggerEngine(_Store([rule]))
        n = eng.handle(Event("alert.down", {"msg": "磁盘满"}))
        rows = CH.read()
        check("放行：触发 1 次", n == 1, n)
        check("放行：outbox 有条目", len(rows) == 1, rows)
        # 第二次：去重窗口会拦下（同签名）
        n2 = eng.handle(Event("alert.down", {"msg": "磁盘满"}))
        check("去重拦截：不再触发", n2 == 0, n2)
        check("去重拦截：outbox 没变", len(CH.read()) == 1, CH.read())

    with _Env(XLLY_EVENT_PROACTIVE=1, XLLY_PROACTIVE_MIN_SCORE=0.99,
              XLLY_PROACTIVE_QUIET_FROM=0, XLLY_PROACTIVE_QUIET_TO=0):
        CH.clear()
        eng = T.TriggerEngine(_Store([rule]))
        n3 = eng.handle(Event("alert.down", {"msg": "另一件事"}))
        check("低分拦截：不触发", n3 == 0, n3)
        check("低分拦截：outbox 空", CH.read() == [], CH.read())


# ── 5. 工具 inbox ─────────────────────────────────────
def t5_tool():
    print("[5] 工具 proactive action=inbox")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as R
    load_builtin()
    with _Env():
        CH.clear()
        out0 = R.TOOL_MAP["proactive"]("inbox")
        check("空箱给「为空」", "[ok]" in out0 and "为空" in out0, out0)
        CH.push("提醒A", "内容A")
        out = R.TOOL_MAP["proactive"]("inbox", limit=5)
        check("能读回提醒", "提醒A" in out and "内容A" in out, out)


# ── 6. server SSE 桥 ──────────────────────────────────
def t6_sse_bridge():
    print("[6] server/app 注册桥：bus 事件进 SSE 队列")
    import xlly_harness.server.app as APP  # noqa: F401  导入即注册转发器
    from xlly_harness.server import sse
    with _Env():
        q = sse.MANAGER.subscribe("proactive")
        try:
            CH.push("桥测试", "到界面")
            payload = None
            try:
                payload = q.get_nowait()
            except Exception:                                # noqa: BLE001
                payload = None
            check("SSE 队列收到 event: proactive",
                  payload is not None and "proactive" in payload, payload)
        finally:
            sse.MANAGER.unsubscribe(q)


def main():
    print("[*] 主动提醒渠道（离线）")
    t1_outbox()
    t2_forwarder()
    t3_action()
    t4_trigger_gate()
    t5_tool()
    t6_sse_bridge()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("主动提醒渠道测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
