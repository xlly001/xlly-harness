#!/usr/bin/env python3
r"""CORS 白名单的纯函数测试（不启服务）。

由来（2026-10-05 实测）：agent 在三处（通用响应、对话 SSE、事件 SSE）**无条件**发
`Access-Control-Allow-Origin: *`。网关虽然收紧了 CORS，却会把上游响应头**原样透传** ——
于是任意网页仍能用**简单请求**（GET，无需预检）读走响应，包括 /v1/web/config（里面有模型 API Key）。
修复后：默认一个 CORS 头都不发；只有 `[server] cors_origins` 里显式列出的来源才回显（写 "*" 才全放行）。

用法：python tests/cors_allow_test.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllycors-")
os.environ["XLLY_TEST"] = "1"

from xlly_harness.server import app as A  # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


def allow(origin, config_value):
    A._CORS_CACHE["v"] = config_value
    A._CORS_CACHE["loaded"] = True
    return A._cors_allow(origin)


# 默认（未配置白名单）：一律不发
check("未配置白名单 · 无 Origin -> 不发", allow("", []) == "")
check("未配置白名单 · 任意来源 -> 不发（原来是 *）", allow("http://evil.example", []) == "")
check("未配置白名单 · 本机来源 -> 也不发（同源本来不需要）",
      allow("http://127.0.0.1:8780", []) == "")

# 显式白名单：只回显列出的来源
check("白名单内 -> 回显该来源",
      allow("http://127.0.0.1:3000", ["http://127.0.0.1:3000"]) == "http://127.0.0.1:3000")
check("白名单内（带/不带末尾斜杠等价）",
      allow("http://127.0.0.1:3000", ["http://127.0.0.1:3000/"]) == "http://127.0.0.1:3000")
check("白名单外 -> 不发",
      allow("http://evil.example", ["http://127.0.0.1:3000"]) == "")
check("大小写不敏感",
      allow("HTTP://127.0.0.1:3000", ["http://127.0.0.1:3000"]) == "HTTP://127.0.0.1:3000")

# 显式 "*" 才全放行（知情选择）
check("显式 * -> 全放行", allow("http://evil.example", ["*"]) == "*")

# 代码层面：不该再有写死的通配头
src = open(os.path.join(ROOT, "xlly_harness", "server", "app.py"), encoding="utf-8").read()
check("app.py 里不再有写死的 Allow-Origin: *",
      'Allow-Origin", "*"' not in src, "仍有写死")

# ── [2026-10-15 新增] 跨站浏览器请求不许走"回环信任"（drive-by RCE 的入口）──
# 背景：未配 token 时 `_authorized` 只信任回环来源，而 do_POST 此前完全不看
# Origin —— 用户访问的任意网页都能用**免预检的简单 POST** 打到
# /v1/tools/call（= run_shell）。Go 网关那边有 CheckOrigin 与跨站测试，
# Python 这个 8765 直连面此前没有。
import types                                                     # noqa: E402

_xs = A.Handler._origin_cross_site


def _hdr(origin, host="127.0.0.1:8765"):
    h = types.SimpleNamespace(headers={"Host": host})
    if origin is not None:
        h.headers["Origin"] = origin
    return h


check("Origin · 无 Origin（CLI/wui/手机端）不算跨站", _xs(_hdr(None)) is False)
check("Origin · 同源不算跨站", _xs(_hdr("http://127.0.0.1:8765")) is False)
check("Origin · 跨站算跨站", _xs(_hdr("http://evil.example")) is True)
check("Origin · `null`（沙箱 iframe / file://）算跨站", _xs(_hdr("null")) is True)
check("Origin · 端口不同算跨站", _xs(_hdr("http://127.0.0.1:9999")) is True)


def _auth(origin, token=""):
    """用假 handler 走一遍真实的 `_authorized` 真值表。"""
    A._server_token = lambda: token
    h = types.SimpleNamespace(
        headers={"Host": "127.0.0.1:8765"}, path="/v1/tools/call",
        _remote_allowed=lambda p: True,
        _is_loopback_client=lambda: True)
    if origin is not None:
        h.headers["Origin"] = origin
    h._origin_cross_site = lambda: A.Handler._origin_cross_site(h)
    return A.Handler._authorized(h, "/v1/tools/call")


check("真值表 · 未配 token + 跨站 -> 必须拒（原来放行）",
      _auth("http://evil.example") is False)
check("真值表 · 未配 token + 无 Origin -> 仍按回环信任放行",
      _auth(None) is True)
check("真值表 · 未配 token + 同源 -> 放行",
      _auth("http://127.0.0.1:8765") is True)
check("真值表 · 配了 token 时跨站仍需真令牌",
      _auth("http://evil.example", token="s3cret") is False)
check("源码级 · _authorized 里真的调了 _origin_cross_site",
      "_origin_cross_site()" in src and 'app.deny.cross_site' in src)

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)