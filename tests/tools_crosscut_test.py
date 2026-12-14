#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""[R136.64] 工具层横切缺陷回归：惰性建类 / 索引缓存失效 / 超时语义。

三条判据都属于「平时不炸、压到边界才出」的类型，所以每条都用真实证据而不是
读源码断言：

  1. 子进程 `import tools.web` 之后 `urllib.request` 不得在 `sys.modules`；
     首次取 `_handlers()` / `from .web import _NoRedirect` 时才允许加载。
  2. 同尺寸改写源码 + 还原 mtime 后：进程内与「清内存缓存模拟新进程」都
     不得读到旧索引；坏缓存文件按未命中处理、不许崩。
  3. 慢工具必须**按时**返回 `[超时]` 前缀（不是 `[错误]`、不是空串），且
     `registry.result_ok()` 判失败；本地 stall 服务上的 `web_fetch` 同此。

用法：`python tests/tools_crosscut_test.py`（退出码 0 = 全过）。
真实计时类判据，按 `tools_timeout_budget_test.py` 的约定不进 run_quick 快组。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

_TMP = tempfile.mkdtemp(prefix="xlly_crosscut_")
# 强制私有数据根（合法形态：硬赋值 + mkdtemp，不用 setdefault，
# 否则 run_tests.bat 预设的共享沙箱不被覆盖，缓存/指标会写进别人的根）。
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── 1. 惰性建类 ────────────────────────────────────────────────────
_CHILD = r'''
import json, sys
sys.path.insert(0, ROOT)
import xlly_harness.tools.registry          # noqa: F401  共同成本先排除
import xlly_harness.tools.web as web
pre = "urllib.request" in sys.modules
cls = getattr(web, "_NoRedirect")
post = "urllib.request" in sys.modules
handlers = web._handlers()
print(json.dumps({
    "pre": pre, "post": post,
    "same": handlers["no_redirect"] is cls,
    "mro": [c.__name__ for c in cls.__mro__],
}))
'''


def test_lazy_web():
    print("[1] tools/web.py 惰性建类")
    code = ("ROOT=%r\n" % ROOT) + _CHILD
    raw = subprocess.check_output([sys.executable, "-c", code], cwd=ROOT,
                                  text=True, encoding="utf-8")
    r = json.loads(raw.strip().splitlines()[-1])
    check("import tools.web 不加载 urllib.request", r["pre"] is False, r)
    check("PEP 562：from .web import _NoRedirect 可用且触发加载",
          r["post"] is True and r["same"] is True)
    check("处理器仍继承 urllib 基类", "HTTPRedirectHandler" in r["mro"],
          r["mro"])


# ── 2. 索引缓存失效 ───────────────────────────────────────────────
_SRC = '''from .registry import tool


@tool("%s", "测试用假工具", {}, [])
def _fake():
    return "ok"
'''


def _mk_fixture(base, name):
    pkg = os.path.join(base, "tools")
    os.makedirs(pkg, exist_ok=True)
    path = os.path.join(pkg, "win_probe.py")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_SRC % name)
    caps = os.path.join(base, "capabilities")
    os.makedirs(caps, exist_ok=True)
    return path, pkg, caps


def _rewrite(path, old, new):
    assert len(old) == len(new), "同尺寸改写要求等长"
    st = os.stat(path)
    with open(path, "rb") as fh:
        blob = fh.read()
    with open(path, "wb") as fh:
        fh.write(blob.replace(old.encode(), new.encode()))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def test_index_cache():
    print("[2] tools/platform_tools.py 内容摘要失效")
    from xlly_harness import config
    from xlly_harness.tools import platform_tools as pt

    base = os.path.join(_TMP, "pkgroot")
    path, pkg, caps = _mk_fixture(base, "win_aaa")
    data_dir = os.path.join(_TMP, "data")
    os.makedirs(data_dir, exist_ok=True)
    old_root, old_roots, old_ttl = pt._PKG_ROOT, pt._SCAN_ROOTS, pt._INDEX_TTL
    old_data = getattr(config, "ROOT_DIR", "")
    pt._PKG_ROOT, pt._SCAN_ROOTS, pt._INDEX_TTL = base, (pkg, caps), 0.0
    pt._INDEX_CACHE.clear()
    config.ROOT_DIR = data_dir
    try:
        first = pt._index(True)
        check("首次索引含 win_aaa", "win_aaa" in first)
        _rewrite(path, "win_aaa", "win_bbb")
        second = pt._index(True)
        check("同尺寸改写 + 还原 mtime 后进程内刷新",
              "win_bbb" in second and "win_aaa" not in second,
              sorted(second))
        pt._INDEX_CACHE.clear()                       # 模拟新进程
        _rewrite(path, "win_bbb", "win_ccc")
        third = pt._index(True)
        check("跨进程不读旧磁盘索引（摘要不匹配即重建）",
              "win_ccc" in third and "win_bbb" not in third, sorted(third))
        cache = os.path.join(data_dir, "cache", "platform_index.json")
        check("平台索引已持久化", os.path.isfile(cache), cache)
        with open(cache, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        pt._INDEX_CACHE.clear()
        bad = pt._index(True)
        check("坏缓存按未命中处理、不崩", "win_ccc" in bad)
    finally:
        config.ROOT_DIR = old_data
        pt._PKG_ROOT, pt._SCAN_ROOTS, pt._INDEX_TTL = old_root, old_roots, old_ttl
        pt._INDEX_CACHE.clear()


# ── 3. 超时语义 ────────────────────────────────────────────────────
class _Stall:
    """接受连接但永不回包，用于制造真实读超时。"""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.conns = []
        self._stop = False
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                break
            self.conns.append(c)

    def url(self):
        return "http://127.0.0.1:%d/stall" % self.port

    def close(self):
        self._stop = True
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass
        try:
            self.sock.close()
        except OSError:
            pass


def test_timeout():
    print("[3] 超时口径与返回语义")
    import urllib.error
    from xlly_harness.tools import registry, timeout_guard, timeout_policy as tp
    from xlly_harness.tools import web

    check("is_timeout_error(TimeoutError)", tp.is_timeout_error(TimeoutError()))
    check("is_timeout_error(URLError(TimeoutError))",
          tp.is_timeout_error(urllib.error.URLError(TimeoutError("timed out"))))
    check("普通异常不算超时", not tp.is_timeout_error(ValueError("boom")))
    txt = tp.timeout_text("demo_tool", 1.5)
    check("timeout_text 带 [超时] 前缀", txt.startswith(tp.TIMEOUT_PREFIX), txt)
    check("普通 [错误] 不被前缀判据误判",
          not "[错误] boom".startswith(tp.TIMEOUT_PREFIX))
    import xlly_harness.i18n as _i18n
    _orig_t = _i18n.t
    _i18n.t = lambda key, **kw: key              # 模拟缺翻译（返回 key 本身）
    try:
        fallback = tp.timeout_text("demo_tool", 1)
    finally:
        _i18n.t = _orig_t
    check("i18n 缺条目时仍带 [超时] 前缀（有兜底）",
          fallback.startswith(tp.TIMEOUT_PREFIX), fallback)

    def _slow(**kw):
        time.sleep(1.2)
        return "late"

    _slow._tool_timeout = 0.2
    t0 = time.monotonic()
    out = timeout_guard.run_tool_body("crosscut_slow", _slow, {})
    spent = time.monotonic() - t0
    check("串行 run_tool_body 按预算返回（%.2fs < 1.0s）" % spent, spent < 1.0)
    check("返回可识别超时语义", isinstance(out, str)
          and out.startswith(tp.TIMEOUT_PREFIX) and "仍在后台运行" in out,
          out[:60])
    check("没有混成普通失败", not out.startswith("[错误]"))
    check("result_ok 判失败", registry.result_ok(out) is False)

    import xlly_harness.safety.egress as eg
    orig_validate, orig_online = eg.validate_url, web.is_online
    eg.validate_url = lambda url: (True, "127.0.0.1")
    web.is_online = lambda: True
    stall = _Stall()
    try:
        t0 = time.monotonic()
        got = web._fetch(stall.url(), timeout=0.6)
        spent = time.monotonic() - t0
    finally:
        stall.close()
        eg.validate_url, web.is_online = orig_validate, orig_online
    check("web_fetch 真实读超时按时返回（%.2fs < 2s）" % spent, spent < 2.0)
    check("web_fetch 返回 [超时] 而不是 [错误]/空",
          bool(got) and got.startswith(tp.TIMEOUT_PREFIX)
          and not got.startswith("[错误]"), got[:80])


def main():
    print("[*] R136.64 工具层横切缺陷回归")
    try:
        test_lazy_web()
        test_index_cache()
        test_timeout()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("工具层横切缺陷回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
