# -*- coding: utf-8 -*-
"""保险库（vault）接线测试：原语齐全，却**从来没接线**。

由来（本轮从孤儿清单挖出来的真缺陷）：`vault.py` 的
`save / load / prompt_password / apply_to_config` 一直是**零调用**，
设置界面里有 `[vault] enabled`，服务端启动还打印「请用 **/vault** 命令」——
而那个命令**当时根本不存在**（用户被指向空气，保险库永远解不开）。
本轮把 `/vault` 接上（服务端 `routes_vault` + CLI），这里钉住行为：

  T1 没密文时状态如实说"没有"
  T2 落盘：密码太短 / 无可入库项要拒绝；成功时**明文密钥不得出现在文件里**
  T3 解锁：密码错如实报错；密码对要**真的应用到 config**（密钥生效），
          且**响应里不得回显密钥值**
  T4 没有密文就解锁 → 给出明确指引（不是含糊失败）
  T5 命令真的存在：`/vault` 在 help/补全清单里（启动提示指的就是它）
  T6 CLI 转发：status/unlock 真的打对应接口（假 client 记录调用）

跑在临时 XLLY_DATA 下，不碰真实数据；不联网、不调模型。
运行：python tests/vault_cli_test.py
"""
import io
import json
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-vault-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import config as C                  # noqa: E402
from xlly_harness import config_loader as CL          # noqa: E402
from xlly_harness import vault as V                   # noqa: E402
from xlly_harness.server import routes_vault as RV    # noqa: E402
from xlly_harness.cli import slash_commands as SC     # noqa: E402
from xlly_harness.client.api import XllyClient as _ApiClient

FAILS = []
SECRET = "sk-vault-secret-123"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _cfg_with_secret():
    return {"openai": {"api_key": SECRET, "base_url": "http://127.0.0.1:9/v1"}}


def main():
    print("[T1] 还没有密文：状态要如实说没有")
    RV._STATE.update({"unlocked": False, "applied": []})
    st = RV.status()
    check("status ok", st.get("ok") is True, st)
    check("exists=False（不假装有）", st.get("exists") is False, st)
    check("unlocked=False", st.get("unlocked") is False, st)

    print("\n[T4] 没有密文就解锁：要给出明确指引")
    r = RV.unlock({"password": "abcdef"})
    check("拒绝解锁", r.get("ok") is False, r)
    check("指路 `/vault save`", "/vault save" in str(r.get("error")), r.get("error"))

    print("\n[T2] 落盘：短密码/无可入库项要拒绝；成功后不得含明文密钥")
    check("密码太短被拒", RV.save({"password": "abc"}).get("ok") is False)
    _orig_load = CL.load
    CL.load = lambda *a, **k: {}
    try:
        check("没有敏感项时被拒",
              RV.save({"password": "abcdef"}).get("ok") is False)
    finally:
        CL.load = _orig_load
    CL.load = lambda *a, **k: _cfg_with_secret()
    try:
        ok = RV.save({"password": "abcdef"})
        check("落盘成功", ok.get("ok") is True, ok)
        check("回的是键名不是值", ok.get("saved") == ["openai_api_key", "openai_base_url"],
              ok.get("saved"))
        blob = io.open(V.VAULT_FILE, encoding="utf-8").read()
        check("明文密钥不在密文文件里", SECRET not in blob, blob[:40])
        check("密文文件存在", V.exists() is True)
        if os.name == "posix":
            mode = os.stat(V.VAULT_FILE).st_mode & 0o777
            check("权限 0600", mode == 0o600, oct(mode))

        print("\n[T3] 解锁：密码错要如实；密码对要真的生效且不回显密钥")
        bad = RV.unlock({"password": "wrong-password"})
        check("密码错被拒", bad.get("ok") is False, bad)
        check("错误信息说清是解锁失败", "解锁失败" in str(bad.get("error")), bad.get("error"))
        good = RV.unlock({"password": "abcdef"})
        check("解锁成功", good.get("ok") is True, good)
        check("列出已生效项（键名）",
              good.get("applied") == ["openai_api_key", "openai_base_url"],
              good.get("applied"))
        check("**密钥真的应用到 config**（服务端进程内生效）",
              C.API_KEY == SECRET, getattr(C, "API_KEY", None))
        check("响应里不回显密钥值", SECRET not in json.dumps(good, ensure_ascii=False),
              good)
        st2 = RV.status()
        check("状态显示已解锁", st2.get("unlocked") is True, st2)
    finally:
        CL.load = _orig_load

    print("\n[T5] 命令真的存在（启动提示指的就是它）")
    from xlly_harness.cli import completion as CP
    check("/vault 在 help/补全清单里", "/vault" in CP.commands(),
          [c for c in CP.commands() if "vault" in c])

    print("\n[T6] CLI 转发：status / unlock 真的打接口")
    class FakeClient(_ApiClient):
        def __init__(self, reply):
            self.calls = []
            self.reply = reply

        def _req(self, method, path, payload=None, **kw):
            self.calls.append((method, path, payload))
            return self.reply

    c = FakeClient({"ok": True, "exists": True, "enabled": True,
                    "unlocked": False, "applied": []})
    out = SC.run_command_capture(c, "/vault status")
    check("打了 GET /v1/vault/status",
          c.calls == [("GET", "/v1/vault/status", None)], c.calls)
    check("输出里有状态字样", "保险库" in out and "未解锁" in out, out.strip()[:80])

    c2 = FakeClient({"ok": True, "unlocked": True, "applied": ["openai_api_key"]})
    _orig_pw = V.prompt_password
    V.prompt_password = lambda confirm=False: "abcdef"
    try:
        out2 = SC.run_command_capture(c2, "/vault unlock")
    finally:
        V.prompt_password = _orig_pw
    check("打了 POST /v1/vault/unlock 且带上密码",
          c2.calls == [("POST", "/v1/vault/unlock", {"password": "abcdef"})], c2.calls)
    check("输出报已解锁", "已解锁" in out2, out2.strip()[:80])

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("保险库接线测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
