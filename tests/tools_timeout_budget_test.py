# -*- coding: utf-8 -*-
"""网络类工具的「假超时 / 参数拼装 / PS 注入」回归测试（独立，不登记 run_quick）。

为什么单独一份：这些都是**行为**判据（真实耗时、argv 形状、脚本转义），
跑不起真机网络也能离线判定，但不能污染 run_quick 的时长预算。
本轮覆盖：
  1. pc_upload / pc_download 的 scp argv：端口必须只以小写 `-P` 出现，
     不许留下落单的端口 token（那会被 scp 当源文件，报错还指向错误方向）；
  2. Budget 语义：cap 不超过剩余预算、sleep 被截短、总耗时不越过 total+floor；
  3. browser_wait：单次操作耗时 6 秒、预算 2 秒时，必须按 2 秒左右中断，
     且回执如实写「预算用尽 + 实测耗时」，不是写死「等了 2 秒」；
  4. win_netadv.scan / win_port / sec_portscan / sec_hostscan 的总预算与
     「已扫 N/M、被预算截断」回执；
  5. win_dnsq / win_httpcheck 的 PowerShell 单引号转义与 type/method 白名单。

离线：socket / ps / _run 全部替换为假实现，不连真机、不发网络包、不起浏览器。
用法：`python tests/tools_timeout_budget_test.py`（退出码 0 = 全过）。
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from xlly_harness.tools import (browser_cdp, netops, pc_link, secops,
                                win_netadv, win_netdiag)

PASS = 0
FAIL = []


def check(name, ok, detail=""):
    global PASS
    if ok:
        PASS += 1
        print("  [ok]   %s" % name)
    else:
        FAIL.append(name)
        print("  [FAIL] %s%s" % (name, ("  <- " + detail) if detail else ""))


def _stray_port(argv, port):
    """落单的端口 token：值等于端口，但前一个 token 不是 -P/-p。"""
    return [i for i, tok in enumerate(argv)
            if tok == port and (i == 0 or argv[i - 1] not in ("-P", "-p"))]


# ── 1. scp argv 拼装 ────────────────────────────────────────

def test_scp_argv():
    print("[1] pc_link scp 参数拼装")
    cap = {}
    orig = pc_link._run

    def fake_run(cmd, timeout=60, input_text=None):
        cap["cmd"] = list(cmd)
        return True, ""

    pc_link._run = fake_run
    try:
        pc_link._pc_upload("10.0.0.5", __file__, "/tmp/dst", user="u", port="22")
        up = cap["cmd"]
        check("upload: 端口以大写 -P 传", up[up.index("-P") + 1] == "22",
              str(up))
        check("upload: 无落单端口位置参数", _stray_port(up[2:-2], "22") == [],
              str(up))
        check("upload: 不使用小写 -p（ssh 的端口参数）", "-p" not in up)
        check("upload: 末尾是 本地源 + target:remote",
              up[-1] == "u@10.0.0.5:/tmp/dst" and up[-2].endswith(".py"),
              str(up[-2:]))

        pc_link._pc_download("10.0.0.5", "/tmp/x.bin", r"C:\tmp",
                             user="u", port="2222")
        down = cap["cmd"]
        check("download: 非默认端口 2222 只以 -P 出现",
              down[down.index("-P") + 1] == "2222"
              and _stray_port(down[2:-2], "2222") == [], str(down))
        check("download: 源在前、目标在后",
              down[-2] == "u@10.0.0.5:/tmp/x.bin", str(down[-2:]))
    finally:
        pc_link._run = orig

    # 参数校验：非法值必须在本地被拦下，不能交给 ssh/scp 自行解析
    bad = [
        ("端口非整数", {"port": "22;whoami"}),
        ("端口越界", {"port": "70000"}),
        ("用户名以 - 开头（选项注入）", {"user": "-oProxyCommand=x"}),
        ("主机以 - 开头（选项注入）", {"host": "-oProxyCommand=x"}),
        ("remote 为空", {"remote": "   "}),
    ]
    for label, kw in bad:
        args = dict(host="10.0.0.1", local=__file__, remote="/tmp/x",
                    user="u", port="22")
        args.update(kw)
        r = pc_link._pc_upload(**args)
        check("upload 拦截：%s" % label, r.startswith("[错误]"), r[:70])

    check("以 - 开头的相对本地路径补 ./", pc_link._path_arg("-x").startswith("."))


# ── 2. Budget 语义 ─────────────────────────────────────────

def test_budget():
    print("[2] Budget（真实耗时预算）语义")
    b = netops.Budget(0.4)
    check("cap 不超过剩余预算", b.cap(5.0) <= 0.45, "cap=%.3f" % b.cap(5.0))
    check("cap 不小于调用方要的量（预算充足时）", b.cap(0.1) == 0.1)

    t0 = time.monotonic()
    b2 = netops.Budget(0.2)
    alive = b2.sleep(5.0)
    cost = time.monotonic() - t0
    # 下界放宽到 0.1：Budget 构造与调用本身也吃几毫秒，卡死 0.2 会让这条
    # 断言在忙机器上假红；要判的是「没傻睡 5 秒」。
    check("sleep 被截短到剩余预算（远小于 5 秒）", 0.1 <= cost <= 0.35,
          "实测 %.3fs" % cost)
    check("sleep 结束后剩余预算已耗尽（或已不可再 cap）",
          alive is False or b2.left() < 0.05, "left=%.3f" % b2.left())

    b3 = netops.Budget(0.05)
    time.sleep(0.1)
    check("超时后 expired() 为真", b3.expired())
    check("已超时 cap 只给 floor 粒度", b3.cap(5.0) <= 0.06, "cap=%.3f" % b3.cap(5.0))
    check("left() 不为负", b3.left() == 0.0)


# ── 3. browser_wait 不再假超时 ─────────────────────────────

def test_browser_wait_budget():
    print("[3] browser_wait：单次操作 6 秒、预算 2 秒")
    orig_js = browser_cdp._js
    orig_port = browser_cdp._SESSION.get("port")

    def slow_js(expr, timeout=20, await_promise=True, ws_url=None):
        # 模拟一次真实 CDP 往返：尊重调用方给的 timeout（旧实现给的是固定 6）
        time.sleep(min(6.0, max(0.05, float(timeout))))
        return False

    browser_cdp._js = slow_js
    browser_cdp._SESSION["port"] = 9222          # 跳过 browser_start
    try:
        t0 = time.monotonic()
        out = browser_cdp.browser_wait("h1", mode="selector", timeout=2,
                                       interval=0.2)
        cost = time.monotonic() - t0
    finally:
        browser_cdp._js = orig_js
        browser_cdp._SESSION["port"] = orig_port
    check("声明 2 秒就按 2 秒左右中断（不超 2.5 秒）", cost <= 2.5,
          "实测 %.2fs" % cost)
    check("回执如实说明预算用尽", "预算 2 秒已用尽" in out, out[:90])
    check("回执给实测耗时而非声明值", "实测耗时" in out, out[:90])
    check("回执不再写「等了 2 秒」的假话",
          ("等了 2 秒" not in out))


# ── 4. 扫描类总预算 ────────────────────────────────────────

def test_scan_budget():
    print("[4] win_netadv.scan / win_port 总预算与截断回执")
    orig_budget = win_netadv._SCAN_BUDGET_S
    orig_conn = win_netadv.socket.create_connection

    def slow_conn(addr, timeout=None, **kw):
        time.sleep(min(0.2, max(0.05, float(timeout or 0.2))))
        raise ConnectionRefusedError("refused")

    win_netadv.socket.create_connection = slow_conn
    win_netadv._SCAN_BUDGET_S = 0.5
    try:
        t0 = time.monotonic()
        out = win_netadv.win_netadv("scan", host="127.0.0.1", ports="1-40",
                                    timeout=0.2)
        cost = time.monotonic() - t0
    finally:
        win_netadv.socket.create_connection = orig_conn
        win_netadv._SCAN_BUDGET_S = orig_budget
    check("scan 在总预算内返回（不超 1.2 秒）", cost <= 1.2, "实测 %.2fs" % cost)
    check("scan 回执报「已扫 N/M」", "/40" in out and "扫描 " in out, out[:90])
    check("scan 回执标出被预算截断", "[截断]" in out and "未扫" in out, out[:90])

    orig_ps = win_netdiag.ps
    orig_pbudget = win_netdiag._PORT_BUDGET_S

    def slow_ps(script, timeout=90):
        time.sleep(min(0.15, max(0.05, float(timeout))))
        return 0, "CLOSED"

    win_netdiag.ps = slow_ps
    win_netdiag._PORT_BUDGET_S = 0.4
    try:
        t0 = time.monotonic()
        out2 = win_netdiag.win_port("10.0.0.1", "22,80,443,3389,8080,8443")
        cost2 = time.monotonic() - t0
    finally:
        win_netdiag.ps = orig_ps
        win_netdiag._PORT_BUDGET_S = orig_pbudget
    check("win_port 在总预算内返回（不超 1.2 秒）", cost2 <= 1.2,
          "实测 %.2fs" % cost2)
    check("win_port 回执报「已探测 N/M」", "/6" in out2, out2[:90])
    check("win_port 回执标出被预算截断", "[截断]" in out2 and "未探测" in out2,
          out2[:90])


# ── 5. PowerShell 注入面 ───────────────────────────────────

def test_ps_injection():
    print("[5] win_dnsq / win_httpcheck 的 PS 转义与白名单")
    cap = {}
    orig = win_netdiag.ps

    def fake_ps(script, timeout=90):
        cap["s"] = script
        return 0, "x"

    win_netdiag.ps = fake_ps
    try:
        win_netdiag.win_dnsq("example.com", type="A",
                             server="1.1.1.1'; whoami; '")
        s = cap["s"]
        check("dnsq: server 按 PS 单引号规则翻倍",
              "-Server '1.1.1.1''; whoami; '''" in s, s[:120])
        check("dnsq: 注入未以未转义形式出现",
              "-Server '1.1.1.1'; whoami" not in s)

        r = win_netdiag.win_dnsq("example.com", type="A;whoami")
        check("dnsq: 非法 type 被白名单拦下", r.startswith("[错误]"), r[:70])

        cap.pop("s", None)
        win_netdiag.win_dnsq("example.com", type="mx")
        check("dnsq: 合法 type 规范化后进脚本", "-Type MX" in cap["s"],
              cap["s"][:100])

        calls = {"n": 0}

        def counting_ps(script, timeout=90):
            calls["n"] += 1
            cap["s"] = script
            return 0, "x"

        win_netdiag.ps = counting_ps
        r = win_netdiag.win_httpcheck("http://e.com", method="GET'; whoami; '")
        check("httpcheck: 非法 method 被拦下且不执行 PS",
              r.startswith("[错误]") and calls["n"] == 0, r[:70])

        win_netdiag.win_httpcheck("http://e.com", method="post")
        check("httpcheck: 合法 method 规范化后进脚本", "$m='POST'" in cap["s"],
              cap["s"][:80])
        win_netdiag.win_httpcheck("http://e.com/a'b")
        check("httpcheck: url 单引号翻倍",
              "$u='http://e.com/a''b'" in cap["s"], cap["s"][:80])
    finally:
        win_netdiag.ps = orig


# ── 6. secops 两个扫描的总预算 ─────────────────────────────

def test_secops_scan_budget():
    print("[6] sec_portscan / sec_hostscan 总预算与截断回执")
    import types

    orig_socket = secops.socket
    orig_budget = secops._SCAN_BUDGET_S

    class _FakeSock:
        def __init__(self, *a, **kw):
            self.t = 0.1

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def settimeout(self, t):
            self.t = float(t)

        def connect_ex(self, addr):
            # 模拟「防火墙丢弃」：每个端口都耗到超时，但永远连不上
            time.sleep(min(0.08, max(0.02, self.t)))
            return 1

    # 假 socket 必须连 AF_INET / SOCK_STREAM 一起给：只替换 socket() 会让
    # `socket.AF_INET` 取不到，异常被 except 吞成「瞬间扫完」，测了个寂寞。
    secops.socket = types.SimpleNamespace(
        AF_INET=2, SOCK_STREAM=1,
        socket=lambda *a, **kw: _FakeSock())
    secops._SCAN_BUDGET_S = 0.25
    try:
        t0 = time.monotonic()
        out = secops.sec_portscan("10.0.0.1", "1-40", timeout=0.08)
        c1 = time.monotonic() - t0
        t0 = time.monotonic()
        out2 = secops.sec_hostscan("127.0.0", probe_port=445, timeout=0.08)
        c2 = time.monotonic() - t0
    finally:
        secops.socket = orig_socket
        secops._SCAN_BUDGET_S = orig_budget

    check("portscan 在总预算内返回（不超 0.8 秒）", c1 <= 0.8, "实测 %.2fs" % c1)
    check("portscan 回执报「已扫 N/M」", "扫了 " in out and "/40" in out,
          out[:90])
    check("portscan 回执标出被预算截断", "[截断]" in out and "未扫" in out,
          out[:90])
    check("hostscan 在总预算内返回（不超 0.8 秒）", c2 <= 0.8, "实测 %.2fs" % c2)
    check("hostscan 回执报「已探 N/254」", "探了 " in out2 and "/254" in out2,
          out2[:90])
    check("hostscan 回执标出被预算截断", "[截断]" in out2 and "未探" in out2,
          out2[:90])


def main():
    print("=" * 72)
    print("网络类工具：超时预算 / scp 参数 / PS 注入 回归测试（离线）")
    print("=" * 72)
    test_scp_argv()
    test_budget()
    test_browser_wait_budget()
    test_scan_budget()
    test_ps_injection()
    test_secops_scan_budget()
    print("-" * 72)
    print("通过 %d 项，失败 %d 项" % (PASS, len(FAIL)))
    if FAIL:
        for n in FAIL:
            print("  失败：%s" % n)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
