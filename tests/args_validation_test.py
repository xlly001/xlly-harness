# -*- coding: utf-8 -*-
"""工具参数类型校验（2026-11-03 新增）的离线回归。

口径
----
· 按 schema 的 type/enum 做浅层校验：顶层属性 + 数组 items.type；
· integer/number 接受数字或数字字符串（与工具内部 int() 的宽松口径一致）；
· boolean 只认真 bool（1/0 不算）；array 不接受 dict；enum 越界报可读错误；
· 未声明的键不检查；非必填的 None 放过；
· 校验器自身异常绝不拦工具（fail-open）；
· `execute()` 里在「必填校验」之后、「执行」之前给出 `[参数类型]` 提示。

纯离线：不调模型、不写盘。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import argcheck as A  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.safety import classifier  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


SCHEMA = {
    "type": "object",
    "properties": {
        "n": {"type": "integer"},
        "x": {"type": "number"},
        "s": {"type": "string"},
        "flag": {"type": "boolean"},
        "items": {"type": "array", "items": {"type": "string"}},
        "obj": {"type": "object"},
        "mode": {"type": "string", "enum": ["a", "b"]},
    },
    "required": ["n"],
}


# ── 1. 类型判定 ─────────────────────────────────────────
def t1_types():
    print("[1] 类型判定：宽松与严格的分界")
    check("integer 收到字符串 many -> 报错",
          any("n 类型不对" in e for e in A.problems(SCHEMA, {"n": "many"})))
    check("integer 收到数字字符串 '5' -> 放过（工具自己会 int）",
          A.problems(SCHEMA, {"n": "5"}) == [])
    check("integer 收到 2.0 -> 放过", A.problems(SCHEMA, {"n": 2.0}) == [])
    check("boolean 收到 1 -> 报错",
          any("flag 类型不对" in e for e in A.problems(SCHEMA, {"n": 1, "flag": 1})))
    check("boolean 收到 true -> 放过",
          A.problems(SCHEMA, {"n": 1, "flag": True}) == [])
    check("array 收到 dict -> 报错",
          any("items 类型不对" in e for e in A.problems(SCHEMA, {"n": 1, "items": {}})))
    check("array 元素类型不对 -> 报错",
          any("第 1 项" in e for e in
              A.problems(SCHEMA, {"n": 1, "items": ["ok", 3]})))
    check("enum 越界 -> 报错",
          any("取值不在允许范围" in e for e in
              A.problems(SCHEMA, {"n": 1, "mode": "c"})))
    check("enum 合法 -> 放过", A.problems(SCHEMA, {"n": 1, "mode": "a"}) == [])
    check("未声明的键不检查", A.problems(SCHEMA, {"n": 1, "extra": object()}) == [])
    check("非必填 None 放过", A.problems(SCHEMA, {"n": 1, "flag": None}) == [])
    check("必填 None 报错",
          any("不能为 null" in e for e in A.problems(SCHEMA, {"n": None})))


# ── 2. 消息可照做 ───────────────────────────────────────
def t2_message():
    print("[2] 错误消息可照着改")
    msg = A.message("demo", ["参数 n 类型不对：应为 integer，实际 str（'many'）"])
    check("带工具名与 [参数类型] 前缀", "[参数类型]" in msg and "demo" in msg)
    check("带修正指引", "不要原样重发" in msg)
    check("空问题返回空串", A.message("x", []) == "")


# ── 3. execute 接线 ─────────────────────────────────────
def _register_probe():
    @R.tool("_argcheck_probe", "测试用：参数类型探针。",
            {"n": {"type": "integer"}, "s": {"type": "string"}}, ["n"])
    def _probe(n, s=""):
        return "ok:%s:%s" % (n, s)
    # [2026-11-09 修·实跑审计 H9] 合成探针必须显式登记为 safe，否则会按最高
    # 风险要求人工确认；本用例只测参数类型校验，不测权限。
    classifier.TOOL_RISK["_argcheck_probe"] = ("safe", "测试用参数类型探针")
    return R.TOOL_MAP["_argcheck_probe"]


def t3_execute_hook():
    print("[3] execute 里接到类型校验")
    from xlly_harness.tools import load_builtin
    load_builtin()
    _register_probe()
    out = R.execute("_argcheck_probe", {"n": [1, 2]})
    check("类型错误被拦并给 [参数类型]",
          isinstance(out, str) and out.startswith("[参数类型]"), str(out)[:120])
    out2 = R.execute("_argcheck_probe", {"n": 3, "s": "ok"})
    check("类型正确正常执行", str(out2) == "ok:3:ok", str(out2)[:120])
    # 真实工具的正向路径不受影响
    out3 = R.execute("context_status", {})
    check("真实工具正常", isinstance(out3, str) and "消息" in out3, str(out3)[:80])


# ── 4. fail-open ────────────────────────────────────────
def t4_fail_open():
    print("[4] 校验器异常不拦工具")
    class _Boom:
        def problems(self, *a, **k):
            raise RuntimeError("boom")
    old = A.problems
    A.problems = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        check("_type_problem 异常返回 None",
              R._type_problem("_argcheck_probe", {"n": 1}) is None)
    finally:
        A.problems = old


def main():
    print("[*] 工具参数类型校验（离线）")
    t1_types()
    t2_message()
    t3_execute_hook()
    t4_fail_open()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("参数类型校验测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
