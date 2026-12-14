# -*- coding: utf-8 -*-
"""LLM 调用的重试/故障转移口径：**内层不重试，外层统一负责**。

[2026-10-16 新增] 由来：`stream_completion` 调 `_post_json` 时没传 `retries`,
于是用它的默认 2（内层 3 次），而外层自己还要重试 `RETRY_TIMES`（默认 3）次
—— 最坏 **9 次请求**；对 429/503 的端点等于"锤得更狠"，
每次换 provider 前还白烧 3 次请求 + 约 3s 退避，故障转移被拖慢一倍以上。
非流式那条（`_post_once`）早就显式传了 `retries=0` 并在文档里写明要避免这个放大，
流式这条一直没有 —— 同一件事两套口径。本用例把这口径钉死。

全程离线：把最底层 `_post_json` 换成假的，只观察**它被以什么参数调了几次**。
运行：python tests/llm_retry_test.py
"""
import os
import ssl
import sys
import time as _time
from contextlib import contextmanager
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

os.environ["XLLY_DATA"] = os.path.join(ROOT, ".selftest", "tmp-llmretry")
from xlly_harness import config              # noqa: E402
from xlly_harness.llm import client as CL    # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


_ORIG_POST = CL._post_json
_ORIG_RETRY = getattr(config, "RETRY_TIMES", 3)
MSGS = [{"role": "user", "content": "ping"}]


def install(fake):
    CL._post_json = fake


def restore():
    CL._post_json = _ORIG_POST
    config.RETRY_TIMES = _ORIG_RETRY


@contextmanager
def fast_tools():
    """把「工具枚举」换成空表替身；重试/退避/断言一概不动。

    [2026-11-08 修·套件被硬超时掐断] 本用例只验**重试口径**，不验工具 schema。
    但 `stream_completion` 每次都会 `_build_stream_body(...) -> get_tools(...)`，
    而 `get_tools` 首次会**全量枚举平台工具**（`tools/platform_tools._index()`
    遍历源码目录并逐文件 stat，cProfile 实测冷启动 ~115 秒）。这一跳与本用例
    无关，却把单跑拖到 197.8 秒，超过 `run_quick` 的 `SUITE_TIMEOUT_DEFAULT=120`
    被掐断判 124。这里只替换"枚举动作"，`_post_json` 替身与全部断言保持不变。
    """
    from xlly_harness.tools import registry as _reg
    _orig = _reg.get_tools
    _reg.get_tools = lambda *a, **k: []
    try:
        yield
    finally:
        _reg.get_tools = _orig


def t1_inner_must_not_retry():
    print("\n[T1] 流式：内层 retries 必须为 0（不许放大成 9 次）")
    seen = []

    def fake(url, body, key, stream=False, timeout=120, retries=2):
        seen.append(retries)
        raise CL.ApiError("网络错误：连接被拒", transient=True)

    try:
        install(fake)
        config.RETRY_TIMES = 3
        with fast_tools(), mock.patch.object(_time, "sleep", lambda s: None):
            try:
                CL.stream_completion(MSGS, show=False, track=False)
                check("持续瞬态失败最终抛出", False, "没抛")
            except Exception as e:
                check("持续瞬态失败最终抛出", True, type(e).__name__)
        check("内层一律 retries=0", seen == [0, 0, 0], seen)
        check("外层尝试次数 == RETRY_TIMES（不是 3x3=9）", len(seen) == 3, seen)
    finally:
        restore()


def t2_success_on_retry_uses_two_calls():
    print("\n[T2] 流式：第 2 次外层尝试成功 -> 总共只调 2 次")
    n = {"c": 0}
    seen = []

    class _Resp:
        def __iter__(self):
            return iter([b'data: {"choices":[{"delta":{"content":"ok"}}]}\n',
                         b"data: [DONE]\n"])

    def fake(url, body, key, stream=False, timeout=120, retries=2):
        seen.append(retries)
        n["c"] += 1
        if n["c"] == 1:
            raise CL.ApiError("网络错误：超时", transient=True)
        return _Resp()

    try:
        install(fake)
        config.RETRY_TIMES = 3
        with fast_tools(), mock.patch.object(_time, "sleep", lambda s: None):
            msg = CL.stream_completion(MSGS, show=False, track=False)
        check("拿到内容", (msg or {}).get("content") == "ok", msg)
        check("只调 2 次（1 失败 + 1 成功）", len(seen) == 2, seen)
        check("两次内层都是 0", seen == [0, 0], seen)
    finally:
        restore()


def t3_non_transient_no_retry():
    print("\n[T3] 流式：非瞬态（HTTP 400）立刻抛，只试 1 次")
    seen = []

    def fake(url, body, key, stream=False, timeout=120, retries=2):
        seen.append(retries)
        raise CL.ApiError("HTTP 400: bad request")

    try:
        install(fake)
        config.RETRY_TIMES = 3
        with fast_tools(), mock.patch.object(_time, "sleep", lambda s: None):
            try:
                CL.stream_completion(MSGS, show=False, track=False)
                check("400 抛出", False, "没抛")
            except Exception:
                check("400 抛出", True)
        check("只试 1 次", len(seen) == 1, seen)
    finally:
        restore()


def t4_transient_truth_table():
    print("\n[T4] 瞬态判定：按 HTTP 状态码/异常类型，不靠英文关键字")
    import ssl
    cases = [
        (CL.ApiError("HTTP 429: rate limited"), True, "429 限流"),
        (CL.ApiError("HTTP 503: unavailable"), True, "503 服务不可用"),
        (CL.ApiError("HTTP 502: bad gateway"), True, "502 网关"),
        (CL.ApiError("HTTP 400: bad request"), False, "400 参数错"),
        (CL.ApiError("HTTP 401: unauthorized"), False, "401 未授权"),
        (CL.ApiError("HTTP 422: unprocessable"), False, "422 语义错"),
        (TimeoutError("timed out"), True, "超时"),
        (ssl.SSLError("handshake"), True, "TLS 握手"),
    ]
    for exc, want, label in cases:
        got = CL.is_transient_error(exc)
        check("%s -> %s" % (label, "瞬态" if want else "非瞬态"), got is want, got)


def t5_non_stream_same_shape():
    print("\n[T5] 非流式 _post_once：同一口径（内层 0、外层 RETRY_TIMES 次）")
    seen = []

    def fake(url, body, key, stream=False, timeout=120, retries=2):
        seen.append(retries)
        raise CL.ApiError("HTTP 503: down")

    try:
        install(fake)
        config.RETRY_TIMES = 3
        with mock.patch.object(_time, "sleep", lambda s: None):
            try:
                CL.simple_chat(MSGS)
            except Exception:
                pass
        check("内层一律 retries=0", all(r == 0 for r in seen) and seen, seen)
        check("外层尝试次数 == RETRY_TIMES", len(seen) == 3, seen)
    finally:
        restore()


def t6_retry_after_parsing():
    print("\n[T6] Retry-After：秒数与 HTTP-date 两种写法都要认，并带到 ApiError 上")
    check("纯秒数", CL._parse_retry_after("30") == 30.0, CL._parse_retry_after("30"))
    check("前后空白", CL._parse_retry_after("  12 ") == 12.0, CL._parse_retry_after(" 12 "))
    check("空值 -> None", CL._parse_retry_after("") is None)
    check("None -> None", CL._parse_retry_after(None) is None)
    check("垃圾值 -> None", CL._parse_retry_after("soon") is None)
    # HTTP-date 形态（CDN/网关常见）
    import datetime as _dt
    _future = _dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(seconds=20)
    _hdr = _future.strftime("%a, %d %b %Y %H:%M:%S GMT")
    _got = CL._parse_retry_after(_hdr)
    check("HTTP-date 也能认（约 20s）", _got is not None and 5 <= _got <= 40, (_hdr, _got))

    # _post_json 真的把 429 的 Retry-After 带出来
    import io as _io
    import urllib.error as _ue
    import urllib.request as _ur

    def _boom(req, timeout=None, context=None):
        raise _ue.HTTPError(req.full_url, 429, "Too Many Requests",
                            {"Retry-After": "45"}, _io.BytesIO(b'{"error":"slow down"}'))

    # [2026-10-16 修·接缝搬家] 最底层出口从 `urllib.request.urlopen` 换成了
    # `client._open_url`（走"并发赛跑地址"的连接器，解决 DNS 里有个死地址就卡满
    # 超时的问题）。测试要拦的是**发请求这个动作**，所以拦新接缝。
    _orig = CL._open_url
    CL._open_url = _boom
    try:
        try:
            CL._post_json("https://x/v1/chat/completions", {"a": 1}, "sk-x", retries=0)
            check("429 抛出 ApiError", False, "没抛")
        except CL.ApiError as e:
            check("429 抛出 ApiError", True)
            check("retry_after 带出来了", getattr(e, "retry_after", None) == 45.0,
                  getattr(e, "retry_after", None))
            check("仍被判为瞬态", CL.is_transient_error(e) is True)
            check("错误信息里仍含 HTTP 429", "429" in str(e), str(e)[:60])
    finally:
        CL._open_url = _orig


def t7_wait_plan():
    print("\n[T7] 退避计划：认 Retry-After、夹上限、超过上限且有备胎就不等")
    cap = float(getattr(config, "RETRY_AFTER_CAP", 30) or 30)
    check("无 Retry-After：attempt0 -> 1s", CL._wait_plan(0, CL.ApiError("x"))[0] == 1.0,
          CL._wait_plan(0, CL.ApiError("x"))[0])
    check("attempt1 -> 2s", CL._wait_plan(1, CL.ApiError("x"))[0] == 2.0)
    check("attempt3 -> 8s", CL._wait_plan(3, CL.ApiError("x"))[0] == 8.0)
    _big, _ = CL._wait_plan(10, CL.ApiError("x"))          # RETRY_TIMES 调大后的极端情况
    check("高 attempt 被夹到上限（原来无上限）", _big == cap, (_big, cap))
    check("Retry-After=5 用它", CL._wait_plan(0, CL.ApiError("x", retry_after=5.0))[0] == 5.0)
    _w, _n = CL._wait_plan(0, CL.ApiError("x", retry_after=300.0), has_alt=True)
    check("要求 300s 且有备胎 -> 不等（直接换）", _w == 0.0, _w)
    check("并且如实说明原因", "备用 provider" in _n or "换过去" in _n, _n)
    _w2, _n2 = CL._wait_plan(0, CL.ApiError("x", retry_after=300.0), has_alt=False)
    check("要求 300s 但没备胎 -> 等上限", _w2 == cap, (_w2, cap))
    check("并且说明上限", "上限" in _n2, _n2)


def t8_e2e_capped():
    print("\n[T8] 端到端：流式重试时真的按计划睡（不睡 300s）")
    slept = []

    def fake(url, body, key, stream=False, timeout=120, retries=2):
        raise CL.ApiError("HTTP 429: too many requests", retry_after=300.0)

    try:
        install(fake)
        config.RETRY_TIMES = 3
        with fast_tools(), mock.patch.object(_time, "sleep", lambda s: slept.append(s)):
            try:
                CL.stream_completion(MSGS, show=False, track=False)
            except Exception:
                pass
        _cap = float(getattr(config, "RETRY_AFTER_CAP", 30) or 30)
        check("睡的时长都在上限内", slept and all(s <= _cap for s in slept), slept)
        check("没有白等 300 秒", max(slept or [0]) < 300, slept)
        # 3 次尝试只该睡 2 次：最后一次失败后没有"下一次"，睡就是白等
        check("最后一次尝试不再先睡再抛（3 次尝试只睡 2 次）", len(slept) == 2, slept)
    finally:
        restore()


def t9_race_addresses():
    """[2026-10-16 新增] DNS 多个地址时**并发赛跑**，取最先连上的；SNI 必须是原主机名。

    由来（实测）：`api.deepseek.com` 解析出两个 IPv4，其中一个 TCP 443 直接不通。
    urllib 按顺序串行试 -> 每次请求先卡满握手超时（实测 15~22 秒）才轮到活地址，
    用户看到"提问后二十多秒毫无反应"。这里把两个地址做成一死一活，断言：
      · 选中的是**活**地址（不阻塞到超时）；
      · TLS 仍以 `server_hostname=<原主机名>` 包（**不许**把域名换成 IP 去连）。
    """
    import socket as _sock
    import time as _time
    import threading as _th

    print("\n[t9] 地址赛跑：跳过死地址、SNI 保持原主机名")

    real_gai = _sock.getaddrinfo
    real_socket = _sock.socket

    class _FakeSock:
        """第一个地址必失败，第二个立刻成功。记录用的是哪个地址。"""
        def __init__(self, fam, kind):
            self.fam, self.kind = fam, kind
            self.timeout = None
            self.closed = False

        def settimeout(self, t):
            self.timeout = t

        def connect(self, sa):
            if sa[0] == "10.255.255.1":
                _time.sleep(0.35)          # 假装死地址要等到超时
                raise _sock.timeout("dead addr")
            self.addr = sa

        def close(self):
            self.closed = True

    made = []

    def _fake_socket(fam, kind):
        s = _FakeSock(fam, kind)
        made.append(s)
        return s

    wrapped = {}

    class _FakeCtx:
        verify_mode = ssl.CERT_REQUIRED
        check_hostname = False

        def wrap_socket(self, sock, server_hostname=None):
            wrapped["sni"] = server_hostname
            wrapped["sock"] = sock
            return "TLS:" + str(server_hostname)

    def _fake_gai(host, port, **kw):
        return [(2, 1, 6, "", ("10.255.255.1", 443)),
                (2, 1, 6, "", ("127.0.0.1", 443))]

    _sock.getaddrinfo = _fake_gai
    _sock.socket = _fake_socket
    try:
        c = CL._RaceHTTPSConnection("api.deepseek.com", 443, timeout=20,
                                    context=_FakeCtx())
        t0 = _time.perf_counter()
        c.connect()
        dt = _time.perf_counter() - t0
        check("连上了活地址（不是死地址）", getattr(c, "sock", None) == "TLS:api.deepseek.com",
              getattr(c, "sock", None))
        check("没有卡满超时（<0.3s 就拿到活连接）", dt < 0.3, "%.3fs" % dt)
        check("SNI 是原主机名（不许换成 IP）",
              wrapped.get("sni") == "api.deepseek.com", wrapped.get("sni"))
    finally:
        _sock.getaddrinfo = real_gai
        _sock.socket = real_socket
    # 等待后台那些连死地址的线程收尾，别把噪音带到下一个用例
    for _ in range(10):
        if all(getattr(s, "closed", False) or hasattr(s, "addr") for s in made):
            break
        _time.sleep(0.05)


if __name__ == "__main__":
    t1_inner_must_not_retry()
    t2_success_on_retry_uses_two_calls()
    t3_non_transient_no_retry()
    t4_transient_truth_table()
    t5_non_stream_same_shape()
    t6_retry_after_parsing()
    t7_wait_plan()
    t8_e2e_capped()
    t9_race_addresses()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("LLM 重试口径测试全部通过")
    sys.exit(0)
