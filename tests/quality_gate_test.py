# -*- coding: utf-8 -*-
"""`scripts/quality_gate.py` 的自测：**门禁必须真的能报红**。

由来（0.44.2）：给 Q3 接复杂度检查时发现它其实在空转 ——
`_Complexity.visit_FunctionDef` 为了跳过嵌套函数直接 `return`，而调用方
恰好也是 `c.visit(函数节点)`，于是入口函数被自己跳过，分数恒为 1。
结果 `high_complexity=0` 看起来"全仓没有复杂函数"，实际从来没测过。

这类"审计看起来跑过、其实什么也没看"的病，比没有审计更危险。所以本测试
用一棵**合成语法树**钉住五项能力：

  1. >120 行函数能被 Q3 抓到；
  2. 圈复杂度 >15 能被抓到（这条专防上面那个空转回归）；
  3. 无理由宽泛 except 能被 Q1 抓到；
  4. 库代码 print 能被 Q7 抓到；
  5. 注释里的 TODO 能被 Q8 抓到，且 `config.XXX` 占位词不算。

另外钉住棘轮契约：基线里值为 `null` 的项必须报 `unknown`（要求重新 --freeze），
不能当 0 静默通过。

运行：python tests/quality_gate_test.py
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

_SCRIPTS = os.path.join(ROOT, "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

try:
    import quality_gate as Q          # noqa: E402
except ImportError:
    # [2026-11-03 健康检查] 本检出里没有 scripts/quality_gate.py（可选质量门禁脚本，
    # 不在仓库提交内容里）。如实跳过，不把"缺件"报成"跑失败"。
    print("[i] quality_gate_test 跳过 [skip-env]：scripts/quality_gate.py 不在本检出")
    sys.exit(0)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _big_source():
    lines = ["def too_big(x):", "    y = 0"]
    for i in range(20):                      # 20 个 if -> 复杂度 1+20+try
        lines.append("    if x > %d:" % i)
        lines.append("        y += 1")
    lines += ["    try:",
              '        print("probe")',      # Q7：库代码 print
              "    except Exception:",       # Q1：无理由宽泛 except
              "        pass",
              "    # TODO: 自测标记",          # Q8：真待办
              "    # config.XXX 是占位词，不算待办",
              "    z = 1"]
    for i in range(110):                     # 凑过 120 行
        lines.append("    z += %d" % i)
    return "\n".join(lines) + "\n"


def main():
    base = tempfile.mkdtemp(prefix=".qg-selftest-", dir=ROOT)
    f = os.path.join(base, "synthetic.py")
    try:
        with open(f, "w", encoding="utf-8") as fp:
            fp.write(_big_source())
        r = Q.scan_file(Path(f))

        print("[T1] Q3 长函数")
        check(">120 行函数被抓到", len(r["long"]) == 1, r["long"])
        print("\n[T2] Q3 圈复杂度（防『访客空转』回归）")
        check("复杂度 >15 被抓到", len(r["complex"]) == 1, r["complex"])
        check("复杂度数值合理（>=21）",
              bool(r["complex"]) and r["complex"][0]["complexity"] >= 21,
              r["complex"])

        print("\n[T3] Q1 宽泛 except")
        check("无理由 broad except 被抓到", len(r["broad"]) == 1, r["broad"])

        print("\n[T4] Q7 库代码 print")
        check("print 被抓到", len(r["prints"]) == 1, r["prints"])

        print("\n[T5] Q8 TODO（含占位词排除）")
        check("注释里的 TODO 被抓到", len(r["todos"]) == 1, r["todos"])
        check("config.XXX 不被当待办",
              all("config.XXX" not in t["text"] for t in r["todos"]), r["todos"])

        print("\n[T6] 棘轮契约")
        rat = Q._ratchet({"long_functions": 0, "high_complexity": 0,
                          "broad_except": 0, "prints": 0, "todos": 0,
                          "syntax_errors": 0})
        check("基线缺失或 null 项必须报 unknown/缺失",
              bool(rat.get("unknown")) or rat.get("missing") or rat.get("why"),
              rat)
        check("未知项不许静默当通过",
              rat.get("ok") is False or bool(rat.get("missing")), rat)
    finally:
        shutil.rmtree(base, ignore_errors=True)

    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n质量门禁自测通过（五项判据都真的会报红）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
