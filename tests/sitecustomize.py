"""tests/sitecustomize.py — [D5.2] --offline 的 socket 守卫（v2：禁外网、放行回环）。

Python 的 site 机制会自动导入 PYTHONPATH 首目录的 sitecustomize.py；
`tests/run_quick.py --offline` 会把本目录注入 PYTHONPATH 首位并置
XLLY_OFFLINE_GUARD=1。此时本文件把**外网**网络原语替换成直接抛错，
让"声称离线却偷偷联网"的套件立刻爆炸（fail-loud），而不是静默成功。

[2026-10-28 修·真缺陷：便携 embed 运行时的 PYTHONPATH 根本不生效]
`runtime/winpython/python.exe` 用的是 embed 发行版，靠 `python312._pth`
决定 sys.path；**环境变量 PYTHONPATH 被忽略**（docs/guides/PORTABLE.md 早已
记录这一点）。于是 site 机制找不到本文件 → 守卫从未安装 → `--offline`
声称"禁网"但实际照样能解析外网（offline_guard_test 抓到）。
现在把守卫抽成幂等的 `install()`：除了 site 自动导入，`--offline` 的
调用方（run_quick、offline_guard_test）也**显式**导入并调用一次。

v1（2026-10-25 前）把 socket 全部替换，连本机回环（127.0.0.1/::1）也拒绝，
误伤起本机 HTTP 服务的套件（routes_smoke / upload_surface 等）——
ci_external_sim 干净副本 --offline 抓出。v2 修正语义：
**offline = 禁外网，回环放行**（回环是本地测试服务器，不是联网）。

安全设计：**默认 no-op** —— 没有 XLLY_OFFLINE_GUARD=1 时本文件什么都不做，
保证普通跑测试/正常 import 完全不受影响。
"""
import os

_INSTALLED = False


def install() -> bool:
    """安装离线守卫（幂等）。返回是否已启用。"""
    global _INSTALLED
    if _INSTALLED:
        return True
    if os.environ.get("XLLY_OFFLINE_GUARD") != "1":
        return False
    import socket

    _MSG = "[offline-guard] 外网调用被 --offline 守卫拒绝（D5.2）"

    #: 回环 host 判定：显式回环名/IP、空 host（本机）、127.x 段。
    def _is_loopback(host):
        if not host:
            return True
        if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
            return True
        if str(host).startswith("127."):
            return True
        return False

    # ── DNS：外网 host 直接拒；回环 host 走原实现 ──────────────
    _orig_getaddrinfo = socket.getaddrinfo

    def _guarded_getaddrinfo(host, *a, **k):
        if _is_loopback(host):
            return _orig_getaddrinfo(host, *a, **k)
        raise OSError(_MSG)

    socket.getaddrinfo = _guarded_getaddrinfo

    # ── create_connection：回环放行，其余拒 ─────────────────────
    _orig_create_connection = socket.create_connection

    def _guarded_create_connection(address, *a, **k):
        host = address[0] if isinstance(address, tuple) else str(address)
        if _is_loopback(host):
            return _orig_create_connection(address, *a, **k)
        raise OSError(_MSG)

    socket.create_connection = _guarded_create_connection

    # ── socket.connect / connect_ex：回环放行，其余拒 ───────────
    # 兜住不走 create_connection 的裸 socket 客户端；服务器端
    # bind/listen/accept 不涉及 connect，不受影响。
    _orig_connect = socket.socket.connect
    _orig_connect_ex = socket.socket.connect_ex

    def _guarded_connect(self, address, *a, **k):
        host = address[0] if isinstance(address, tuple) else str(address)
        if _is_loopback(host):
            return _orig_connect(self, address, *a, **k)
        raise OSError(_MSG)

    def _guarded_connect_ex(self, address, *a, **k):
        host = address[0] if isinstance(address, tuple) else str(address)
        if _is_loopback(host):
            return _orig_connect_ex(self, address, *a, **k)
        raise OSError(_MSG)

    socket.socket.connect = _guarded_connect
    socket.socket.connect_ex = _guarded_connect_ex
    _INSTALLED = True
    return True


# site 机制能导入本文件时自动安装（普通解释器 / CI runner）
install()