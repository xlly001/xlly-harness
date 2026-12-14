# -*- coding: utf-8 -*-
"""主动提醒可选 webhook（2026-11-03 主动渠道·外送）。

口径
----
· 默认关闭（config.toml `[agent].proactive_webhook` 空 / env 未设）时 push
  不发任何网络请求，返回 webhook={"sent": False, "reason": "未配置"}；
· 配置后 POST 一份 JSON（event=proactive + ts/title/content/source/data），
  2xx 视为送达；非 2xx / 连接失败只留痕，**outbox 与界面照旧**；
· 只允许 http(s)（file:// 等直接拒绝，不给"配置项变任意文件读取"的口子）；
· 不重试：主动提醒是旁路，漏投可事后从 outbox 补偿；
· 端到端：triggers 过闸门 → action=proactive → outbox + webhook 各一次。

纯离线：本地 HTTP 桩 + 临时数据根，不连外网。
"""
import atexit
import json
import os
import socket
import sys
import tempfile
import threading

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-whk-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness.events import channels as CH  # noqa: E402
from xlly_harness.events import db as EDB  # noqa: E402
from xlly_harness import config  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class _Stub:
    """本地 HTTP 桩：记录收到的 JSON body，回 200（可指定状态码）。"""

    def __init__(self, status=200):
        import http.server

        self.status = status
        self.bodies = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):                               # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n)
                try:
                    outer.bodies.append(json.loads(raw.decode("utf-8")))
                except Exception:                            # noqa: BLE001
                    outer.bodies.append({"_raw": raw[:200]})
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok": true}')

            def log_message(self, *a):                       # noqa: N802
                pass

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)

    @property
    def url(self):
        return "http://127.0.0.1:%d/hook" % self.port

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()
        return False


class _Env:
    def __enter__(self):
        self.old_root = config.ROOT_DIR
        self.old_wh = getattr(config, "PROACTIVE_WEBHOOK", "")
        self.new = track(tempfile.mkdtemp(prefix="xlly-whk-env-"))
        config.ROOT_DIR = self.new
        config.PROACTIVE_WEBHOOK = ""
        os.environ.pop("XLLY_PROACTIVE_WEBHOOK", None)
        CH.clear()
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old_root
        config.PROACTIVE_WEBHOOK = self.old_wh
        os.environ.pop("XLLY_PROACTIVE_WEBHOOK", None)
        # 事件库连接按路径常驻（events/db.py::_CONN）；CH.push 一落库就锁住
        # <env>/events.db（含 -wal/-shm），不先关掉则 Windows 上 env 目录删不掉。
        EDB.close()
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


# ── 1. 默认关闭：不联网 ──────────────────────────────
def t1_default_off():
    print("[1] 默认关闭：不发网络请求、outbox 照写")
    with _Env():
        r = CH.push("默认关", "不该外送")
        check("webhook 未配置", (r.get("webhook") or {}).get("sent") is False,
              r.get("webhook"))
        check("原因写明未配置", "未配置" in str((r.get("webhook") or {}).get("reason")))
        check("outbox 仍落盘", r.get("outbox") is True and len(CH.read()) == 1)


# ── 2. 配置后送达 ────────────────────────────────────
def t2_deliver():
    print("[2] 配了 webhook：POST JSON（2xx = 送达）")
    with _Stub() as stub, _Env():
        config.PROACTIVE_WEBHOOK = stub.url
        r = CH.push("磁盘满", "只剩 3%", data={"pct": 3}, source="event")
        wh = r.get("webhook") or {}
        check("返回 sent=True", wh.get("sent") is True, wh)
        check("状态码 200", wh.get("status") == 200, wh)
        check("桩收到 1 条", len(stub.bodies) == 1, stub.bodies)
        got = stub.bodies[0] if stub.bodies else {}
        check("payload.event=proactive", got.get("event") == "proactive", got)
        check("payload 带 title/content",
              got.get("title") == "磁盘满" and "只剩 3%" in got.get("content", ""), got)
        check("payload 带 data/ts/source",
              got.get("data") == {"pct": 3} and bool(got.get("ts"))
              and got.get("source") == "event", got)
        check("outbox 也有一份", len(CH.read()) == 1)


# ── 3. 失败只留痕，不抛 ──────────────────────────────
def t3_failure():
    print("[3] 投递失败：只留痕、不重试、outbox 照旧")
    with _Env():
        config.PROACTIVE_WEBHOOK = "http://127.0.0.1:%d/nope" % _free_port()
        r = CH.push("失败投递", "没人接")
        wh = r.get("webhook") or {}
        check("sent=False", wh.get("sent") is False, wh)
        check("带 error 说明", bool(wh.get("error")), wh)
        check("outbox 照旧落盘", r.get("outbox") is True and len(CH.read()) == 1)


# ── 4. 非 http(s) 拒绝 ───────────────────────────────
def t4_scheme():
    print("[4] 只允许 http(s)：file:// 被拒")
    with _Env():
        config.PROACTIVE_WEBHOOK = "file:///etc/passwd"
        r = CH.push("协议检查", "x")
        wh = r.get("webhook") or {}
        check("sent=False", wh.get("sent") is False, wh)
        check("原因写明只支持 http(s)", "http(s)" in str(wh.get("reason")).lower()
              or "http" in str(wh.get("reason")).lower(), wh)


# ── 5. 环境变量兜底 + 配置优先 ──────────────────────
def t5_env():
    print("[5] XLLY_PROACTIVE_WEBHOOK 兜底；config 优先")
    with _Stub() as stub, _Env():
        os.environ["XLLY_PROACTIVE_WEBHOOK"] = stub.url
        r = CH.push("env 兜底", "a")
        check("env 生效", (r.get("webhook") or {}).get("sent") is True, r.get("webhook"))
        config.PROACTIVE_WEBHOOK = stub.url + "?from=config"
        r2 = CH.push("config 优先", "b")
        check("config 优先仍然送达", (r2.get("webhook") or {}).get("sent") is True,
              r2.get("webhook"))
        check("桩收到 2 条", len(stub.bodies) == 2, len(stub.bodies))


# ── 6. 端到端：闸门 → action → outbox + webhook ─────
def t6_e2e():
    print("[6] 端到端：triggers 过闸门 → proactive action → webhook 一次")
    from xlly_harness.events import triggers as T
    from xlly_harness.events.bus import Event as _Event

    class _Store:
        def __init__(self, rules):
            self.rules = list(rules)

        def cached_list(self, ttl=1.0):
            return list(self.rules)

        def list_all(self):
            return list(self.rules)

    rule = {"id": "wh1", "on": "alert.down", "action": "proactive",
            "params": {"title": "服务挂了：{kind}", "content": "{msg}"},
            "proactive": True}
    with _Stub() as stub, _Env():
        config.PROACTIVE_WEBHOOK = stub.url
        os.environ["XLLY_EVENT_PROACTIVE"] = "1"
        os.environ["XLLY_PROACTIVE_MIN_SCORE"] = "0"
        os.environ["XLLY_PROACTIVE_MAX_PER_DAY"] = "5"
        os.environ["XLLY_PROACTIVE_MIN_INTERVAL_MINUTES"] = "0"
        os.environ["XLLY_PROACTIVE_QUIET_FROM"] = "0"
        os.environ["XLLY_PROACTIVE_QUIET_TO"] = "0"
        try:
            eng = T.TriggerEngine(_Store([rule]))
            n = eng.handle(_Event("alert.down", {"msg": "磁盘满"}))
            rows = CH.read()
            check("闸门放行 1 次", n == 1, n)
            check("outbox 1 条", len(rows) == 1, rows)
            check("webhook 收到 1 条", len(stub.bodies) == 1, len(stub.bodies))
            check("webhook 标题模板已展开",
                  "alert.down" in str(stub.bodies[0].get("title")) if stub.bodies else False,
                  stub.bodies[:1])
        finally:
            for k in ("XLLY_EVENT_PROACTIVE", "XLLY_PROACTIVE_MIN_SCORE",
                      "XLLY_PROACTIVE_MAX_PER_DAY",
                      "XLLY_PROACTIVE_MIN_INTERVAL_MINUTES",
                      "XLLY_PROACTIVE_QUIET_FROM", "XLLY_PROACTIVE_QUIET_TO"):
                os.environ.pop(k, None)


def main():
    print("[*] 主动提醒 webhook（离线）")
    t1_default_off()
    t2_deliver()
    t3_failure()
    t4_scheme()
    t5_env()
    t6_e2e()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("主动提醒 webhook 测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
