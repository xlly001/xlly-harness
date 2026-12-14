# -*- coding: utf-8 -*-
"""测试夹具：把"一台设备"跑成**独立进程**，这样才叫真的两台设备在说话。

为什么不在同一个进程里模拟两台：`agents_lang.registry` 的 store_path 是模块级的，
同进程里两个"设备"会共用一本册子 —— 结果就是"白名单/名册"这类逻辑测不出来
（实测踩过：两端互相加名册时被同一条 patch 覆盖，403 一直出现）。

用法（由 tests/agents_lang_test.py 用子进程拉起）：
    XLLY_DATA=<这台设备的数据根> PORT=18766 python -c "from tests._lang_dev_server import serve; serve()"
环境变量：
    XLLY_LANG_TEST=1   用桩 runner（不调模型）
"""
from __future__ import annotations

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _handler():
    from xlly_harness.server import routes_agents_lang as RL

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def _send(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/v1/agents/lang/hello"):
                return self._send(200, RL.hello())
            if self.path.startswith("/v1/agents/lang/peers"):
                # [2026-10-17 修·夹具缺口] 原来没把 X-XLLY-Sig 头传进 RL.peers() ——
                # 真服务端（app.py）是传的，夹具这样等于这个口"谁调都 401"，
                # 实测表现为 /fleet 读不到对端队列（M3 E-02 逮住）。
                body, code = RL.peers(sig=(self.headers.get("X-XLLY-Sig") or ""))
                return self._send(code, body)
            return self._send(404, {"ok": False, "error": "no route"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                payload = {}
            if self.path.startswith("/v1/agents/lang/message"):
                body, code = RL.message(payload,
                                        sig=(self.headers.get("X-XLLY-Sig") or ""),
                                        client_ip=(self.client_address[0]
                                                   if self.client_address else ""))
                return self._send(code, body)
            if self.path.startswith("/v1/agents/lang/queue"):
                qbody, qcode = RL.queue(payload,
                                        sig=(self.headers.get("X-XLLY-Sig") or ""),
                                        client_ip=(self.client_address[0]
                                                   if self.client_address else ""))
                return self._send(qcode, qbody)
            return self._send(404, {"ok": False, "error": "no route"})

    return H


def serve(port: int = 0, wait: bool = True):
    """起这台设备的代理口。返回 httpd（wait=False 时给测试自己收尾）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    # 关键：真启动（bootstrap）会做这一步 —— 读 config.toml 并 apply。
    # 夹具少了它，进程里就还是内置默认（self_name 空、名册空），
    # 表现为"对端说我的 agents 组是空的"（实测踩过）。
    from xlly_harness import config_loader as _CL, config as _C
    _C.apply(_CL.load())
    if os.environ.get("XLLY_LANG_TEST"):
        from xlly_harness.agents_lang import service as S
        # [v2 M7] XLLY_LANG_TEST_SLEEP=<秒>：桩里先睡再完成（异步结果/进度场景用）
        def _stub(t):
            try:
                _s = float(os.environ.get("XLLY_LANG_TEST_SLEEP") or 0)
            except (TypeError, ValueError):
                _s = 0.0
            if _s > 0:
                import time as _t
                _t.sleep(_s)
            return "[桩·%s] 收到并完成：%s" % (
                os.environ.get("XLLY_LANG_NAME", "dev"), str(t)[:80])

        S._default_runner = _stub
    port = int(port or os.environ.get("PORT") or 0)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), _handler())
    print("READY %d" % httpd.server_address[1], flush=True)
    if not wait:
        return httpd
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return httpd


if __name__ == "__main__":
    serve()
