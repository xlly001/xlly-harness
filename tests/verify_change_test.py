# -*- coding: utf-8 -*-
"""verify_change 变更验证（2026-11-03 能力开发）回归。

口径
----
· 只认显式声明的测试入口：pyproject/tests（pytest）、package.json scripts.test、
  Makefile test 目标、tests/run_quick.py；**不做任意命令猜测**；
· 命令列表执行（无 shell 拼接）；target 只能是检测到的 kind；
· 摘要通过/失败/超时/无法执行；超时如实标注「未完成，不是通过」；
· 检测不到入口时明确说没有。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-vchg-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import verify_change as VC  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _w(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p) or root, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def _rq_project(code):
    root = tempfile.mkdtemp(prefix="vchg-")
    _w(root, "tests/run_quick.py", code)
    return root


# ── 1. 探测 ──────────────────────────────────────────
def t1_detect():
    print("[1] detect：显式入口识别、无入口不瞎猜")
    plain = tempfile.mkdtemp(prefix="vchg-plain-")
    _w(plain, "README.md", "# x\n")
    check("纯文档目录无候选", VC.detect(plain) == [], VC.detect(plain))

    rq = _rq_project("print('ok')\n")
    cands = VC.detect(rq)
    check("识别 run_quick", any(c["kind"] == "run_quick" for c in cands),
          cands)

    npm = tempfile.mkdtemp(prefix="vchg-npm-")
    _w(npm, "package.json", '{"scripts": {"test": "node -e 1"}}')
    kinds = [c["kind"] for c in VC.detect(npm)]
    check("识别 npm test", "npm" in kinds, kinds)

    py = tempfile.mkdtemp(prefix="vchg-py-")
    _w(py, "pyproject.toml", "[tool.pytest.ini_options]\naddopts='-q'\n")
    kinds2 = [c["kind"] for c in VC.detect(py)]
    check("识别 pytest", "pytest" in kinds2, kinds2)

    mk = tempfile.mkdtemp(prefix="vchg-mk-")
    _w(mk, "Makefile", "test:\n\techo hi\n")
    kinds3 = [c["kind"] for c in VC.detect(mk)]
    check("识别 make test", "make" in kinds3, kinds3)


# ── 2. 运行成功/失败摘要 ─────────────────────────────
def t2_run():
    print("[2] 运行：成功/失败摘要与关键失败行")
    okp = _rq_project("print('全部测试通过')\n")
    out = VC.run(okp, timeout=10)
    check("成功标记", "**通过**" in out, out)
    check("带命令与退出码", "命令：" in out and "退出码 0" in out, out)

    badp = _rq_project(
        "print('1 passed')\nprint('FAILED tests/test_x.py::test_a')\n"
        "print('AssertionError: boom')\nraise SystemExit(1)\n")
    out2 = VC.run(badp, timeout=10)
    check("失败标记", "**失败**" in out2, out2)
    check("摘要通过/失败", "通过 1" in out2 and "失败 1" in out2, out2)
    check("列出关键失败", "FAILED tests/test_x.py" in out2, out2)


# ── 3. 超时如实标注 ──────────────────────────────────
def t3_timeout():
    print("[3] 超时：标注未完成（不是通过）")
    slow = _rq_project("import time\nprint('start', flush=True)\n"
                       "time.sleep(10)\n")
    out = VC.run(slow, timeout=5)
    check("超时标记", "超时" in out and "未完成" in out, out)
    check("不写成通过", "**通过**" not in out, out)


# ── 4. 无入口 / target 校验 / 工具注册 ───────────────
def t4_guards():
    print("[4] 无入口明确说；target 只认检测到的；工具注册")
    plain = tempfile.mkdtemp(prefix="vchg-none-")
    out = VC.run(plain)
    check("无入口明确说明", "没有检测到可运行的测试入口" in out, out)

    rq = _rq_project("print('ok')\n")
    out2 = VC.run(rq, target="pytest")
    check("未检测到的 target 被拒", "没有指定的目标" in out2, out2)
    out3 = VC.run(rq, target="run_quick")
    check("指定 run_quick 可跑", "**通过**" in out3, out3)
    out4 = VC.run(rq, target="; rm -rf /")
    check("命令注入字符串被拒", "没有指定的目标" in out4, out4)

    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("verify_change")))
    out5 = R.execute("verify_change", {"project": rq, "target": "run_quick",
                                       "timeout": 10}, _trusted=True)
    check("工具可调用", "[验证]" in out5, out5[:80])


def main():
    print("[*] verify_change 变更验证（离线）")
    t1_detect()
    t2_run()
    t3_timeout()
    t4_guards()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("verify_change 变更验证测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
