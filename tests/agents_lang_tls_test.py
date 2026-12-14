# -*- coding: utf-8 -*-
r"""agent's lang —— **TLS 固定指纹**（自签证书）测试。

为什么要这一条：云主机公网口挂的是自签证书，客户端**不信任系统 CA**，而是把对端
证书当唯一 CA（pinning）。这种"安全声明"必须能被证伪，所以这里跑真 TLS：

  1. 起一个真 TLS 服务器（测试专用证书，仅回环）；
  2. 客户端钉**正确**证书 -> 必须连得上；
  3. 客户端钉**另一张合法**自签证书 -> 必须被拒（certificate verify failed）；
  4. https 但**不配** ca -> 必须干净拒绝（绝不许降级成不校验）；
  5. http 请求 -> 不需要 TLS，老配置零影响。

跑：python tests/agents_lang_tls_test.py
"""
import os
import socket
import ssl
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FX = os.path.join(HERE, "fixtures", "tls")
CERT = os.path.join(FX, "server-cert.pem")
KEY = os.path.join(FX, "server-key.pem")
OTHER = os.path.join(FX, "other-cert.pem")

sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = os.path.join(HERE, ".tmp-tls-data")
os.environ["XLLY_AGENTS_LANG_TOKEN"] = "TLS-Test-Group-Token"

from xlly_harness.agents_lang import transport as T   # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print("  %s %s%s" % ("[ok]" if cond else "[!!]", name,
                         ("  -- " + detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class TlsServer(threading.Thread):
    """最小 HTTPS 服务器：只回一段 JSON。"""

    def __init__(self, port):
        super().__init__(daemon=True)
        self.port = port
        self.ready = threading.Event()
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(5)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERT, KEY)
        self.ctx = ctx

    def run(self):
        self.ready.set()
        while True:
            try:
                raw, _ = self.sock.accept()
            except OSError:
                return
            try:
                conn = self.ctx.wrap_socket(raw, server_side=True)
                conn.recv(65535)
                body = b'{"ok": true, "proto": "xlly.agents.lang/1", "name": "tls-test"}'
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                             b"Content-Length: " + str(len(body)).encode() + b"\r\n"
                             b"Connection: close\r\n\r\n" + body)
                conn.close()
            except Exception:                                    # noqa: BLE001
                try:
                    raw.close()
                except Exception:                                # noqa: BLE001
                    pass


def main():
    for f in (CERT, KEY, OTHER):
        if not os.path.isfile(f):
            print("[!!] 缺测试证书：%s" % f)
            return 1

    print("== T1 固定指纹逻辑（不打网络）==")
    check("http 不需要 TLS", T._ssl_matches({"ca": CERT}, "http://x/y") is None)
    err = T._ssl_matches({"scheme": "https"}, "https://x/y")
    check("https 不配 ca -> 返回错误说明（不是抛异常）", isinstance(err, str), repr(err))
    err2 = T._ssl_matches({"ca": os.path.join(FX, "nope.pem")}, "https://x/y")
    check("https 证书文件不存在 -> 干净报错", isinstance(err2, str), repr(err2))
    ok_ctx = T._ssl_matches({"ca": CERT}, "https://x/y")
    check("https + 正确证书 -> SSLContext", isinstance(ok_ctx, ssl.SSLContext))
    if isinstance(ok_ctx, ssl.SSLContext):
        check("校验模式是 CERT_REQUIRED", ok_ctx.verify_mode == ssl.CERT_REQUIRED)
        check("check_hostname 关闭（靠指纹不靠域名）", ok_ctx.check_hostname is False)

    print()
    print("== T2 真 TLS 握手：钉对 vs 钉错 ==")
    port = _free_port()
    srv = TlsServer(port)
    srv.start()
    srv.ready.wait(3)
    time.sleep(0.2)
    good = {"name": "t", "host": "127.0.0.1", "port": port,
            "scheme": "https", "ca": CERT}
    h = T.hello(good, timeout=8)
    check("钉正确证书 -> 连得上", bool(h.get("ok")), str(h.get("error")))

    bad = dict(good)
    bad["ca"] = OTHER
    b = T.hello(bad, timeout=8)
    check("钉另一张合法自签证书 -> 被拒", not b.get("ok"), "居然连上了")
    if not b.get("ok"):
        low = str(b.get("error", "")).lower()
        check("拒绝原因与证书校验有关（不是网络不通）",
              ("certificate" in low or "verify" in low or "ssl" in low),
              str(b.get("error"))[:120])

    noc = dict(good)
    noc.pop("ca", None)
    c = T.hello(noc, timeout=8)
    check("https 不配 ca -> 拒绝且不降级", not c.get("ok"), "居然连上了")

    print()
    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("[ok] TLS 固定指纹测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
