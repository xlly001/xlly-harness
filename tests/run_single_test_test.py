# -*- coding: utf-8 -*-
"""run_single_test 定向单测（2026-11-03 能力开发）回归。

口径
----
· build_cmd：pytest 声明 -> pytest file::name；否则 .py -> unittest module[.name]；
  npm/make/run_quick -> 如实说明不支持过滤（不编命令）；
· 安全：file 必须在项目内（拒绝 .. 越界/绝对外逃）；name 只允许安全字符；
· 执行：通过/失败/超时如实标注；超时不是通过；无 pytest 环境时执行组自动 skip；
· 工具注册可经 registry 调用。
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-rsingle-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import run_single_test as RS  # noqa: E402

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


def _pytest_ok():
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "--version"],
                           capture_output=True, text=True, timeout=20)
        return r.returncode == 0
    except Exception:                                        # noqa: BLE001
        return False


def _pytest_project():
    root = tempfile.mkdtemp(prefix="rsingle-p-")
    atexit.register(rmtree_report, root)
    _w(root, "pyproject.toml", "[tool.pytest.ini_options]\naddopts='-q'\n")
    _w(root, "tests/test_mod.py",
       "def test_pass():\n    assert True\n\n"
       "def test_fail():\n    assert False, 'boom'\n")
    return root


def _rq_project(code="print('ok')\n"):
    root = tempfile.mkdtemp(prefix="rsingle-r-")
    atexit.register(rmtree_report, root)
    _w(root, "tests/run_quick.py", code)
    return root


# ── 1. 命令构造 ──────────────────────────────────────
def t1_build():
    print("[1] build_cmd：pytest / unittest / 不支持三态")
    p = _pytest_project()
    cmd, cwd, kind = RS.build_cmd(p, "tests/test_mod.py", "test_pass")
    check("pytest 识别", kind == "pytest", kind)
    check("pytest 命令形式", bool(cmd) and cmd[-1] == "-q"
          and cmd[3] == "tests/test_mod.py::test_pass", cmd)
    check("file 缺省报错", RS.build_cmd(p, "", "")[2].startswith("需要 file"))
    # 未声明 pytest -> unittest 回退
    u = tempfile.mkdtemp(prefix="rsingle-u-")
    atexit.register(rmtree_report, u)
    _w(u, "tests/test_plain.py", "class T:\n    pass\n")
    cmd2, _c, kind2 = RS.build_cmd(u, "tests/test_plain.py", "T.test_a")
    check("unittest 回退", kind2 == "unittest" and cmd2
          and cmd2[-1] == "-v", (kind2, cmd2))
    check("unittest 模块名", any("tests.test_plain.T.test_a" in x
                                 for x in (cmd2 or [])), cmd2)
    # 不支持过滤的项目
    rq = _rq_project()
    cmd3, _c3, why = RS.build_cmd(rq, "tests/run_quick.py", "")
    check("run_quick 不支持过滤", cmd3 is None and "verify_change" in why, why)


# ── 2. 安全校验 ──────────────────────────────────────
def t2_safety():
    print("[2] 越界路径 / 注入 name / 文件不存在")
    p = _pytest_project()
    cmd, _c, why = RS.build_cmd(p, "../escape.py", "")
    check("拒绝 .. 越界", cmd is None and "越界" in why, why)
    cmd2, _c2, why2 = RS.build_cmd(p, "tests/test_mod.py", "x; rm -rf /")
    check("拒绝注入 name", cmd2 is None and "拒绝 name" in why2, why2)
    cmd3, _c3, why3 = RS.build_cmd(p, "tests/nope.py", "")
    check("文件不存在报错", cmd3 is None and "不存在" in why3, why3)


# ── 3. 执行（pytest 可用时） ─────────────────────────
def t3_run():
    print("[3] 执行：单测通过 / 失败 / 超时如实标注")
    if not _pytest_ok():
        print("  [skip-env] 未安装 pytest，跳过执行组（不判失败）")
        return
    p = _pytest_project()
    ok = RS.run(p, "tests/test_mod.py", "test_pass", timeout=60)
    check("单测通过", "**通过**" in ok, ok[:200])
    bad = RS.run(p, "tests/test_mod.py", "test_fail", timeout=60)
    check("单测失败", "**失败**" in bad, bad[:200])
    check("列出失败行", "test_fail" in bad or "FAILED" in bad, bad[:300])

    slow = tempfile.mkdtemp(prefix="rsingle-s-")
    atexit.register(rmtree_report, slow)
    _w(slow, "pyproject.toml", "[tool.pytest.ini_options]\n")
    _w(slow, "tests/test_slow.py",
       "import time\n\ndef test_slow():\n    time.sleep(10)\n")
    to = RS.run(slow, "tests/test_slow.py", "test_slow", timeout=5)
    check("超时标注未完成", "超时" in to and "未完成" in to, to[:160])
    check("超时不写成通过", "**通过**" not in to, to[:160])


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("run_single_test")))
    p = _rq_project()
    out = R.execute("run_single_test", {"project": p,
                                        "file": "tests/run_quick.py"},
                    _trusted=True)
    check("不支持场景可读", out.startswith("[单测] 无法执行"), out[:120])


def main():
    print("[*] run_single_test 定向单测（离线）")
    t1_build()
    t2_safety()
    t3_run()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("run_single_test 定向单测测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
