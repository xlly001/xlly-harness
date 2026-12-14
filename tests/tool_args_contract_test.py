# -*- coding: utf-8 -*-
"""工具参数契约回归（2026-11-07 评审实测缺陷修复）。

覆盖两条评审实测出来的缺陷：

  · `search_files`：`limit` / `ignore_case` 在 schema 里被声明成 string，
    非 `_trusted` 调用传整数会被参数类型校验直接拒绝；`glob` 只匹配
    basename，`tools/*.py` 这类带路径的写法永远 0 命中。
  · `verify_change`：自动选中 `tests/run_quick.py` 时默认 120 秒、旧上限
    600 秒，而正式轮实测 24 分 15 秒 —— 传多少超时都不可能成功。现在按
    声明的套件数估算，不够就**提前拒绝并说明**。

口径
----
· `search_files` 走**真实调用路径**（`registry.execute`，不带 `_trusted`），
  确保经过权限/必填/类型校验；带 `_trusted=True` 会跳过参数校验，得到假通过。
· `verify_change` 用临时项目（不跑本仓库真套件），只验证「估算 → 拒绝」与
  「短套件正常执行」两条分支。
· 本文件**不登记**进 `tests/run_quick.py`（评审要求独立运行）。
"""
import atexit
import os
import shutil
import sys
import tempfile

_DATA = tempfile.mkdtemp(prefix="xlly-toolargs-data-")
atexit.register(lambda: shutil.rmtree(_DATA, ignore_errors=True))
os.environ["XLLY_DATA"] = _DATA
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import verify_change as VC  # noqa: E402

FAILS = []
_TMPS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _schema(name):
    """从已注册 schema 里取参数表。"""
    for t in R.TOOLS:
        fn = t.get("function") or {}
        if fn.get("name") == name:
            return fn.get("parameters") or {}
    return {}


def _flat(text):
    """Windows 输出用反斜杠，比对前统一成 "/"。"""
    return str(text).replace("\\", "/")


# ── 1. schema 类型与真实参数一致 ─────────────────────
def t1_schema_types():
    print("[1] search_files 的 schema 类型")
    load_builtin()
    props = _schema("search_files").get("properties") or {}
    check("limit 声明为 integer",
          (props.get("limit") or {}).get("type") == "integer", props.get("limit"))
    check("ignore_case 声明为 boolean",
          (props.get("ignore_case") or {}).get("type") == "boolean",
          props.get("ignore_case"))
    check("glob 仍为 string",
          (props.get("glob") or {}).get("type") == "string", props.get("glob"))


# ── 2. 真实调用路径：整数/布尔/带路径 glob ────────────
def t2_real_calls():
    print("[2] search_files 真实调用（registry.execute，无 _trusted）")
    out = _flat(R.execute("search_files", {
        "pattern": "def _search", "path": "xlly_harness",
        "glob": "tools/*.py", "limit": 100, "ignore_case": True}))
    check("整数 limit 未被类型校验拒绝", "[参数类型]" not in out, out[:240])
    check("带路径 glob 命中 tools/files.py", "tools/files.py" in out, out[:240])
    check("命中结果带行号", "files.py:" in out, out[:240])

    up = _flat(R.execute("search_files", {
        "pattern": "DEF _SEARCH", "path": "xlly_harness",
        "glob": "tools/files.py", "ignore_case": True}))
    check("ignore_case=True 命中", "files.py:" in up, up[:240])

    lo = _flat(R.execute("search_files", {
        "pattern": "DEF _SEARCH", "path": "xlly_harness",
        "glob": "tools/files.py", "ignore_case": False}))
    check("ignore_case=False 不命中", "没找到" in lo, lo[:240])

    one = _flat(R.execute("search_files", {
        "pattern": "def", "path": "xlly_harness",
        "glob": "tools/*.py", "limit": 1}))
    check("limit=1 只回 1 条并标明上限", "已达上限 1" in one, one[:240])

    # 旧调用方传字符串（tests/behavior_test.py 就是 limit="5"）：仍要能用。
    compat = _flat(R.execute("search_files", {
        "pattern": "def _search", "path": "xlly_harness",
        "glob": "files.py", "limit": "2"}))
    check("字符串 limit 仍兼容", "[参数类型]" not in compat
          and "files.py:" in compat, compat[:240])
    check("不带路径的 glob 仍按 basename 匹配", "files.py:" in compat,
          compat[:240])


# ── 3. verify_change：短套件执行 / 长套件提前拒绝 ─────
def _mk_project(n_suites):
    """造一个只有 tests/run_quick.py 的项目；脚本本身退出 0（秒回）。"""
    d = tempfile.mkdtemp(prefix="toolargs-vc-")
    _TMPS.append(d)
    p = os.path.join(d, "tests")
    os.makedirs(p)
    entries = "".join('    ("t%03d_test.py", False),\n' % i
                      for i in range(n_suites))
    with open(os.path.join(p, "run_quick.py"), "w", encoding="utf-8") as f:
        f.write("QUICK = [\n" + entries + "]\nprint('1 passed')\n")
    return d


def t3_verify_change():
    print("[3] verify_change 的耗时估算与提前拒绝")
    small = _mk_project(3)
    cand = VC.detect(small)
    est = [c.get("est_seconds") for c in cand if c["kind"] == "run_quick"]
    check("短套件按 3 条估算（12 秒）", est == [12], est)
    out = VC.run(small, timeout=60)
    check("短套件照常执行并通过", "**通过**" in out, out[:300])

    longp = _mk_project(400)
    est2 = [c.get("est_seconds") for c in VC.detect(longp)
            if c["kind"] == "run_quick"]
    check("长套件按 400 条估算（1600 秒）", est2 == [1600], est2)
    rej = VC.run(longp, timeout=120)
    check("长套件提前拒绝", "未执行" in rej and "预计" in rej, rej[:400])
    check("拒绝时没有启动子进程", "命令：" not in rej, rej[:400])
    check("拒绝不写成通过", "**通过**" not in rej, rej[:400])
    check("拒绝给出放宽后的上限", "3200" in rej, rej[:400])

    ok = VC.run(longp, timeout=1600)
    check("显式给足 timeout 后可执行", "**通过**" in ok, ok[:300])


def _cleanup():
    for d in _TMPS:
        shutil.rmtree(d, ignore_errors=True)


def main():
    print("[*] 工具参数契约回归")
    try:
        t1_schema_types()
        t2_real_calls()
        t3_verify_change()
    finally:
        _cleanup()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("工具参数契约测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
