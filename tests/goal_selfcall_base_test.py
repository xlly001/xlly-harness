# -*- coding: utf-8 -*-
"""服务端"自调自己"的 base URL：必须打到**本进程实际监听的端口/协议**。

为什么（2026-10-18 真机+云端实测）：
  自续模式在服务端进程里跑回合，靠 `_server_base()` 以客户端身份 POST `/v1/chat`
  到本进程。第一版只认环境变量 `XLLY_PORT`（回退 8765）——手机服务用 `--port 8899`
  启动而环境变量没设：自调用打到 8765 → "连接被拒" → 第 1 轮 GOAL_PAUSED。
  第二版修了端口，但云端暴露第二个：服务是 **TLS**（自签证书），base 却还是
  `http://` → 明文打到 TLS 端口同样失败，而且 `XllyClient` 默认要校验证书。

修法：
  · 端口优先用 `STATE["_server_port"]`（`serve()` 写入），env 只作回退；
  · 有 `XLLY_TLS_CERT`+`XLLY_TLS_KEY` 时 scheme 用 `https`；
  · 自调客户端用 `XllyClient(..., insecure_tls=True)`（仅同机回环、自签证书）。
本用例钉住这三条与脏值容错。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []
_ENV_KEYS = ("XLLY_PORT", "XLLY_HOST", "XLLY_TLS_CERT", "XLLY_TLS_KEY")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def main():
    from xlly_harness.server import routes_mode as M
    from xlly_harness.state import STATE
    from xlly_harness.client.api import XllyClient

    print("=" * 62)
    print("自调 base：本进程端口 + 协议 + 自签证书")
    print("=" * 62)

    _old_env = {k: os.environ.get(k) for k in _ENV_KEYS}
    _old_state = {k: STATE.get(k) for k in ("_server_port", "_server_host")}
    try:
        print()
        print("1. STATE 里的绑定端口优先")
        STATE["_server_port"] = 8899
        STATE["_server_host"] = "127.0.0.1"
        os.environ["XLLY_PORT"] = "7777"
        check("用的是 8899（不是 env 的 7777）",
              M._server_base() == "http://127.0.0.1:8899", M._server_base())

        print()
        print("2. 通配地址要映射成回环")
        STATE["_server_host"] = "0.0.0.0"
        check("0.0.0.0 -> 127.0.0.1",
              M._server_base() == "http://127.0.0.1:8899", M._server_base())
        STATE["_server_host"] = "::"
        check(":: -> 127.0.0.1",
              M._server_base() == "http://127.0.0.1:8899", M._server_base())

        print()
        print("3. TLS 已启用时必须是 https（云端自签证书）")
        STATE["_server_port"] = 443
        os.environ["XLLY_TLS_CERT"] = "/tmp/cert.pem"
        os.environ["XLLY_TLS_KEY"] = "/tmp/key.pem"
        check("TLS -> https + 回环",
              M._server_base() == "https://127.0.0.1:443", M._server_base())
        os.environ.pop("XLLY_TLS_CERT", None)
        check("没 cert 时回到 http",
              M._server_base() == "http://127.0.0.1:443", M._server_base())
        os.environ["XLLY_TLS_CERT"] = "/tmp/cert.pem"
        os.environ.pop("XLLY_TLS_KEY", None)
        check("只有 cert 没 key -> 仍 http（不成对不算启用）",
              M._server_base() == "http://127.0.0.1:443", M._server_base())
        os.environ.pop("XLLY_TLS_CERT", None)

        print()
        print("3b. 自调客户端能接受自签证书（构造不抛）")
        try:
            c = XllyClient("https://127.0.0.1:443", insecure_tls=True)
            ok = c.base == "https://127.0.0.1:443" and c.insecure_tls is True
            mine = c._opener is not None
        except Exception as e:                                   # noqa: BLE001
            ok, mine = False, "%s: %s" % (type(e).__name__, e)
        check("insecure_tls 构造成功", ok, mine)
        try:
            c2 = XllyClient("http://127.0.0.1:8899", insecure_tls=True)
            check("http 下 insecure_tls 不影响正常构造",
                  c2.base == "http://127.0.0.1:8899", c2.base)
        except Exception as e:                                   # noqa: BLE001
            check("http 下 insecure_tls 不影响正常构造", False, str(e))

        print()
        print("4. 无 STATE 回退 env，再回退默认 8765")
        STATE.pop("_server_port", None)
        STATE.pop("_server_host", None)
        os.environ["XLLY_PORT"] = "7777"
        os.environ.pop("XLLY_HOST", None)
        check("env 回退 7777", M._server_base() == "http://127.0.0.1:7777",
              M._server_base())
        os.environ.pop("XLLY_PORT", None)
        check("默认 8765", M._server_base() == "http://127.0.0.1:8765",
              M._server_base())

        print()
        print("5. 脏值不许炸")
        STATE["_server_port"] = "abc"
        try:
            base = M._server_base()
            ok = isinstance(base, str) and base.startswith("http://")
        except Exception as e:                                   # noqa: BLE001
            ok, base = False, "%s: %s" % (type(e).__name__, e)
        check("脏端口值不抛、回退默认", ok and base.endswith(":8765"), base)
    finally:
        for k, v in _old_state.items():
            if v is None:
                STATE.pop(k, None)
            else:
                STATE[k] = v
        for k, v in _old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("自调 base 测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
