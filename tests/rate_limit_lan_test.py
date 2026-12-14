#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""限流豁免测试（修「活跃会话自家轮询被限流 → 请求过于频繁 → 断开」）。

背景：0.41.2 只豁免了「服务端自己的 IP」。修复分两层：
  (A) 受信来源（同局域网 /24 设备、rate_limit_allow_cidrs、本机回环）默认免限流；
  (B) 非严格模式下，所有读接口（GET/HEAD）都不参与限速 —— 这样即便后端在远端
      （桌面版连公网部署、手机 App 走公网），UI 轮询状态 / SSE 事件流重连 / 聊天长轮询
      / 日志尾随这些 GET 也绝不会被 300/min 共享桶误伤。写/动作（POST）仍受限，滥用照拦。
      rate_limit_localhost=true（严格模式）下读接口也照限，安全测试不变。

覆盖：
  1. 同网段手机 IP（默认·POST）连打 350 次不 429（受信来源豁免）。
  2. allow_cidrs 内 IP（默认·POST）不 429。
  3. 陌生外网 IP（默认·POST）仍会被限流（写操作安全不退化）。
  4. 陌生外网 IP（默认·GET）免限流 —— 桌面/手机连远端后端的关键修复。
  5. rate_limit_localhost=true 时，连同网段手机 IP（POST）也 429（严格开关有效）。
  6. 严格模式下，陌生外网 IP（GET）也 429（严格模式读接口仍限）。

运行：python tests/rate_limit_lan_test.py   （退出码 0 = 全通过）
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _net24(a, b, c):
    return ((a << 24) | (b << 16) | (c << 8)) & 0xFFFFFF00


class _FakeHandler:
    """最小的 _rate_check self 替身：提供 client_address、_rate_remain、command。"""
    def __init__(self, ip, command="POST"):
        self.client_address = (ip, 0)
        self._rate_remain = 0
        self.command = command


def _run(ip, per_min, limit_local, local_subnets, allow_cidrs,
         n=350, path="/v1/status", command="POST"):
    from xlly_harness.server import app as A
    saved_settings = A._rate_settings
    saved_cache = dict(A._RATE_CACHE)
    try:
        A._RATE_CACHE["local_subnets"] = local_subnets
        A._RATE_CACHE["allow_cidrs"] = allow_cidrs
        A._RATE_CACHE["window"] = {}          # 隔离各用例的滑动窗口残留
        A._rate_settings = lambda: (per_min, limit_local)
        h = _FakeHandler(ip, command)
        out = []
        for _ in range(n):
            out.append(A._rate_check(h, path))
        return out
    finally:
        A._rate_settings = saved_settings
        A._RATE_CACHE.clear()
        A._RATE_CACHE.update(saved_cache)


def test_lan_exempt():
    print("== 1) 同网段手机 IP 默认配置(POST)应免限流 ==")
    codes = _run("192.168.1.50", 300, False,
                 [_net24(192, 168, 1)], [], n=350)
    n_false = codes.count(False)
    check("同网段手机 IP 350 次全放行", n_false == 0, "出现 %d 次拦截" % n_false)

    print("== 3) 陌生外网 IP 默认配置(POST)仍应限流（写操作安全不退化）==")
    codes = _run("203.0.113.9", 300, False,
                 [_net24(192, 168, 1)], [], n=350, command="POST")
    n_false = codes.count(False)
    check("陌生外网 IP(POST)仍被限流（≥1 次拦截）", n_false >= 1, "未触发限流")

    print("== 4) 陌生外网 IP 默认配置(GET)应免限流（桌面/手机连远端后端的关键修复）==")
    codes = _run("203.0.113.9", 300, False,
                 [_net24(192, 168, 1)], [], n=350, command="GET")
    n_false = codes.count(False)
    check("陌生外网 IP(GET)350 次全放行", n_false == 0, "出现 %d 次拦截" % n_false)


def test_allow_cidrs():
    print("== 2) allow_cidrs 内 IP 默认配置(POST)应免限流 ==")
    codes = _run("10.8.0.55", 300, False, [],
                 [(_net24(10, 8, 0), 0xFFFFFF00)], n=350)
    n_false = codes.count(False)
    check("allow_cidrs 内 IP 350 次全放行", n_false == 0, "出现 %d 次拦截" % n_false)


def test_strict_limits():
    print("== 5) 严格模式连同网段手机 IP(POST)也限流 ==")
    codes = _run("192.168.1.50", 300, True,
                 [_net24(192, 168, 1)], [], n=350, command="POST")
    n_false = codes.count(False)
    check("严格模式(POST)触发限流（≥1 次拦截）", n_false >= 1, "未触发限流")
    check("严格模式仍放行开局请求", codes.count(True) > 0, "开局即全拦截")

    print("== 6) 严格模式下陌生外网 IP(GET)也限流 ==")
    codes = _run("203.0.113.9", 300, True,
                 [_net24(192, 168, 1)], [], n=350, command="GET")
    n_false = codes.count(False)
    check("严格模式(GET)触发限流（≥1 次拦截）", n_false >= 1, "未触发限流")


def main():
    test_lan_exempt()
    test_allow_cidrs()
    test_strict_limits()
    print("")
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for n in FAILS:
            print("  [!!] " + n)
        sys.exit(1)
    print("限流豁免测试全部通过")


if __name__ == "__main__":
    main()
