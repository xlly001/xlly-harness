# -*- coding: utf-8 -*-
"""`client.stream_live` 契约：**SSE 逐帧优先、轮询兜底、不重复上屏**。

为什么需要这个测试
------------------
用户原话：「现在的 tui 和 cli 文本输出一次输出一大块，看上去很卡」。

根因不是渲染慢，是**取数方式**：`stream()` 每 0.2s 轮询一次，一次可能带回
成百上千个 delta，于是屏幕上「先憋住、再唰地砸出一大块」。服务端
`GET /v1/chat/stream/<tid>` 本来就是 0.1s 粒度逐帧推的，所以改成走 SSE。

这条链路有三个必须钉死的风险：

1. **逐帧真的逐帧**：帧间隔不能塌成 0（塌了就等于又批量上屏）；
2. **老服务端不认 SSE 时不能死**：必须自动退回轮询，且**不重复**已经上过的内容；
3. **`on_idle` 不能停摆**：它是 spinner 刷新与「插话能立刻被处理」的唯一通道，
   SSE 阻塞读会让它停——所以实现用后台线程 + 队列，主循环每 0.1s 醒一次。

用法：`python tests/client_stream_live_test.py`
"""
import http.server
import json
import os
import sys
import threading
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

sys.path.insert(0, str(ROOT))

from xlly_harness.client.api import XllyClient  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("  [ok] " if ok else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not ok else ""))
    if not ok:
        fails.append(name)


#: 打点：SSE 请求数 / 轮询请求数，供「回退是否发生」「开关是否生效」断言
STATS = {"sse": 0, "poll": 0}
LOCK = threading.Lock()


def _bump(k):
    with LOCK:
        STATS[k] += 1


class StubHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):        # 静音
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _sse_open(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def _frame(self, event, data):
        payload = json.dumps(data, ensure_ascii=False)
        self.wfile.write(("event: %s\ndata: %s\n\n" % (event, payload)).encode("utf-8"))
        self.wfile.flush()

    def do_GET(self):                                  # noqa: N802
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if path.startswith("/v1/chat/stream/"):
            tid = path.rsplit("/", 1)[-1]
            _bump("sse")
            if tid == "missing":
                # 模拟老服务端/代理：该端点不存在
                self._json({"error": "not found"}, 404)
                return
            self._sse_open()
            if tid == "slow":
                # 先给 1 帧，然后长时间静默 —— 用来看 on_idle 有没有停摆
                self._frame("delta", {"text": "a"})
                time.sleep(0.8)
                self._frame("delta", {"text": "b"})
                self._frame("done", {})
                return
            for i in range(12):
                self._frame("delta", {"text": "x", "i": i})
                time.sleep(0.05)
            self._frame("done", {})
            return
        if path.startswith("/v1/chat/poll/"):
            tid = path.rsplit("/", 1)[-1]
            _bump("poll")
            # 轮询版把事件**一次性**返回 —— 这正是「一大块」的来源
            self._json({
                "events": [{"event": "delta", "data": {"text": "x", "i": i}}
                           for i in range(12)] + [{"event": "done", "data": {}}],
                "seq": 13, "done": True, "turn_id": tid,
            })
            return
        if path == "/health":
            self._json({"ok": True})
            return
        self._json({"error": "no route: " + path}, 404)


class StubServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _serve():
    srv = StubServer(("127.0.0.1", 0), StubHandler)
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                          daemon=True)
    th.start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


def _reset():
    with LOCK:
        STATS["sse"] = 0
        STATS["poll"] = 0


def drain(client, tid, on_idle=None):
    """跑一遍 stream_live，返回 [(t, event, data)] 与 on_idle 调用次数。"""
    got = []
    idle = {"n": 0}

    def _idle():
        idle["n"] += 1
        if on_idle:
            on_idle()

    t0 = time.time()
    for ev, data in client.stream_live(tid, timeout=15, on_idle=_idle):
        got.append((time.time() - t0, ev, data))
    return got, idle["n"]


def main():
    srv, base = _serve()
    client = XllyClient(base)
    try:
        print("=== A) SSE 路径：帧必须逐帧到达（不是攒一大块）===")
        _reset()
        got, _ = drain(client, "live")
        deltas = [g for g in got if g[1] == "delta"]
        check("收齐 12 个 delta", len(deltas) == 12, len(deltas))
        check("走的是 SSE（无轮询）", STATS["poll"] == 0, STATS["poll"])
        gaps = [deltas[i + 1][0] - deltas[i][0] for i in range(len(deltas) - 1)]
        worst = max(gaps) if gaps else 0.0
        # 服务端每帧 sleep 0.05s；只要没被攒成一批，最大间隔应在几十毫秒量级
        check("最大帧间隔 < 0.35s", worst < 0.35, "worst=%.3fs" % worst)
        span = deltas[-1][0] - deltas[0][0] if len(deltas) > 1 else 0.0
        check("整体跨度 >= 0.4s（说明是逐帧而非一次性）", span >= 0.4, "span=%.3fs" % span)

        print("\n=== B) 老服务端（SSE 404）：自动退回轮询且不重复 ===")
        _reset()
        got, _ = drain(client, "missing")
        deltas = [g for g in got if g[1] == "delta"]
        check("回退后仍收齐 12 个 delta", len(deltas) == 12, len(deltas))
        check("SSE 试过一次", STATS["sse"] >= 1, STATS["sse"])
        check("轮询兜底被调用", STATS["poll"] >= 1, STATS["poll"])
        texts = [json.dumps(g[2], ensure_ascii=False) for g in deltas]
        check("没有重复帧（12 条各不相同）", len(set(texts)) == 12, len(set(texts)))
        errors = [g for g in got if g[1] == "error"]
        check("回退过程不向用户抛错", not errors, errors[:2])

        print("\n=== C) on_idle 在 SSE 静默期不能停摆 ===")
        _reset()
        got, idle_n = drain(client, "slow")
        check("拿到 2 个 delta", len([g for g in got if g[1] == "delta"]) == 2,
              len(got))
        # 0.8s 静默 / 主循环 0.1s 一拍 → 至少应有 3 次
        check("静默期 on_idle 被调用 >= 3 次", idle_n >= 3, idle_n)

        print("\n=== D) XLLY_STREAM_SSE=0 开关：强制走轮询 ===")
        _reset()
        old = os.environ.get("XLLY_STREAM_SSE")
        os.environ["XLLY_STREAM_SSE"] = "0"
        try:
            got, _ = drain(client, "live")
        finally:
            if old is None:
                os.environ.pop("XLLY_STREAM_SSE", None)
            else:
                os.environ["XLLY_STREAM_SSE"] = old
        check("开关生效：没有 SSE 请求", STATS["sse"] == 0, STATS["sse"])
        check("开关生效：走了轮询", STATS["poll"] >= 1, STATS["poll"])
        check("开关下仍收齐 12 个 delta",
              len([g for g in got if g[1] == "delta"]) == 12, len(got))
    finally:
        srv.shutdown()

    print("\n" + "=" * 60)
    if fails:
        print("失败 %d 项：%s" % (len(fails), fails))
        return 1
    print("stream_live 契约通过（逐帧 / 回退 / on_idle / 开关）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
