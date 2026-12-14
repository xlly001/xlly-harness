# -*- coding: utf-8 -*-
"""R3.3 extra_sig 信封签名：extra 完整性可选签，兼容旧端，错口令 fail-closed。

覆盖：
  · 带 extra + 口令 -> 生成 extra_sig，验签通过；
  · 篡改 extra -> 验签失败（extra_sig 不匹配）；
  · 老信封（无 extra_sig，甚至无 extra）-> 兼容放行；
  · 错误口令 / 本机无口令但对端带了 extra_sig -> fail-closed 拒收；
  · extra_sign 确定性（字段顺序无关）且值变签名变。

运行：python tests/protocol_extra_sig_test.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from xlly_harness.agents_lang import protocol as P  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def _sig(env, pw):
    return P.sign(env, pw)


def main():
    print("R3.3 extra_sig 信封签名")
    pw = "shared-secret-123"

    # 1) 带 extra + 口令 -> 有 extra_sig，且能验过。
    env = P.make("reply", text="结果", sender="a", to="b",
                 extra={"caps": {"tools": {"tags": ["gpu"]}}}, passphrase=pw)
    check("make 带 extra_sig", bool(env.get("extra_sig")), env.get("extra_sig"))
    ok, reason = P.verify(env, _sig(env, pw), pw)
    check("带 extra_sig 验签通过", ok, reason)

    # 2) 篡改 extra -> 验签失败（主签名不含 extra，仍会因 extra_sig 拒收）。
    env2 = P.make("reply", text="结果", sender="a", to="b",
                  extra={"caps": {"tools": {"tags": ["gpu"]}}}, passphrase=pw)
    sig2 = _sig(env2, pw)
    env2["extra"]["caps"]["tools"]["tags"] = ["cpu"]   # 篡改
    ok2, reason2 = P.verify(env2, sig2, pw)
    check("篡改 extra 验签失败", not ok2, reason2)

    # 3) 老信封（无 extra_sig）仍可被收（兼容）。
    env3 = P.make("reply", text="结果", sender="a", to="b",
                  extra={"caps": {"tools": {"tags": ["gpu"]}}})  # 无口令 -> 无 extra_sig
    ok3, reason3 = P.verify(env3, _sig(env3, pw), pw)
    check("老信封（带 extra 未签）兼容放行", ok3, reason3)

    env3b = P.make("status", text="hi", sender="a", to="b")  # 连 extra 都没有
    ok3b, reason3b = P.verify(env3b, _sig(env3b, pw), pw)
    check("无 extra 信封兼容放行", ok3b, reason3b)

    # 4) 错误口令 fail-closed：整体验签失败。
    env4 = P.make("reply", text="结果", sender="a", to="b",
                  extra={"caps": {"tools": {"tags": ["gpu"]}}}, passphrase=pw)
    ok4, reason4 = P.verify(env4, _sig(env4, pw), "wrong-pass")
    check("错口令整体 fail-closed", not ok4, reason4)

    # 4b) extra_sig 单独用错口令验 -> 拒。
    env4b = P.make("reply", text="x", sender="a", to="b",
                   extra={"k": 1}, passphrase=pw)
    ok4b, reason4b = P.extra_verify(env4b, env4b.get("extra_sig"), "wrong-pass")
    check("extra_sig 错口令拒收", not ok4b, reason4b)

    # 4c) 本机没配口令但对端带了 extra_sig -> 拒（fail-closed）。
    env4c = P.make("reply", text="x", sender="a", to="b",
                   extra={"k": 1}, passphrase=pw)
    ok4c, reason4c = P.extra_verify(env4c, env4c.get("extra_sig"), "")
    check("无口令拒收带 extra_sig", not ok4c, reason4c)

    # 5) 确定性：字段顺序无关。
    check("extra_sign 确定性",
          P.extra_sign({"b": 1, "a": 2}, pw) == P.extra_sign({"a": 2, "b": 1}, pw),
          (P.extra_sign({"b": 1, "a": 2}, pw),
           P.extra_sign({"a": 2, "b": 1}, pw)))

    # 6) 值变签名必变。
    check("extra 值变签名变",
          P.extra_sign({"x": 1}, pw) != P.extra_sign({"x": 2}, pw), "应不同")

    # 7) 缺口令时 extra_sign 空串（与 extra_verify 的 fail-closed 自洽）。
    check("无口令 extra_sign 空串", P.extra_sign({"x": 1}, "") == "", "应空")

    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
