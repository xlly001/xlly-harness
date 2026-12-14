# -*- coding: utf-8 -*-
"""可选依赖入口（optional_deps）的行为契约。

为什么要有这个测试
------------------
「去自研轮子」改造的地基是**可选依赖 + 缺库降级**：
库在走库、库不在走标准库老路。这套机制一旦坏了，表现为
「某台机器上整个包 import 就崩」，属于最致命的故障，所以必须钉住：

1. 未知库 `available()` 返回 False、`require()` 抛 `OptionalDepMissing`（继承 ImportError）；
2. `require()` 的错误信息里带用途与缺失后果（不许是光秃秃的 No module named）；
3. `XLLY_NO_OPTIONAL=1` 时所有库都当作不可用 —— 这是验证降级路径的唯一开关；
4. `status()/summary_line()/explain()` 对**未登记的库**也不能抛异常；
5. 全包**没有模块顶层第三方 import** —— 一旦出现，缺库机器上直接起不来。

用法：python tests/optional_deps_test.py
"""
import ast
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

PKG = os.path.join(ROOT, "xlly_harness")
fails = []


def check(name, ok, detail=""):
    print(("[ok] " if ok else "[!!] ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        fails.append(name)


sys.path.insert(0, str(ROOT))
from xlly_harness import optional_deps as od  # noqa: E402

print("=== A) 未知库：不抛、返回 False ===")
check("available('definitely_not_a_module_xyz') 为 False",
      od.available("definitely_not_a_module_xyz") is False)
try:
    od.require("definitely_not_a_module_xyz")
    check("require 未知库应抛异常", False)
except od.OptionalDepMissing as e:
    check("require 未知库抛 OptionalDepMissing", True)
    check("异常继承 ImportError", isinstance(e, ImportError))
except Exception as e:  # noqa: BLE001
    check("require 未知库抛 OptionalDepMissing", False, "实际抛了 %r" % (e,))

print("\n=== B) 已知库：错误信息带用途与后果 ===")
try:
    od.require("cryptography", purpose="打包加密")
    check("本机装了 cryptography（跳过信息断言）", True)
except od.OptionalDepMissing as e:
    msg = str(e)
    check("错误信息含库名", "cryptography" in msg, msg)
    check("错误信息含用途", "打包加密" in msg, msg)
    # 两种不可用形态都要能解释：真没装（未安装/缺失后果）或被开关强制关闭
    check("错误信息含缺失后果或开关说明",
          ("缺失后果" in msg) or ("未安装" in msg) or ("强制关闭" in msg), msg)

print("\n=== C) status / explain 对未登记与已登记都不抛 ===")
try:
    st = od.status()
    check("status 返回 dict", isinstance(st, dict) and st)
    check("status 条目含 available/purpose/consequence",
          all(set(v) >= {"available", "purpose", "consequence"} for v in st.values()))
    check("explain 已登记库返回字符串", isinstance(od.explain("httpx"), str))
    check("explain 未登记库返回字符串", isinstance(od.explain("not_registered_xyz"), str))
    check("summary_line 含 x/y 形式", "/" in od.summary_line())
except Exception as e:  # noqa: BLE001
    check("status/explain 不抛异常", False, repr(e))

print("\n=== D) XLLY_NO_OPTIONAL=1 时全部视为不可用 ===")
env = dict(os.environ)
env[od.ENV_DISABLE] = "1"
probe = (
    "import sys;"
    "sys.path.insert(0, r'%s');"
    "from xlly_harness import optional_deps as od;"
    "print('ANY', int(od.available('cryptography')) or int(od.available('httpx')) or int(od.available('prompt_toolkit')))"
    % str(ROOT)
)
try:
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True,
                         text=True, env=env, timeout=180)
    line = [ln for ln in (out.stdout or "").splitlines() if ln.startswith("ANY")]
    ok = bool(line) and line[0].strip() == "ANY 0"
    check("XLLY_NO_OPTIONAL=1 下可选库全部不可用", ok,
          (out.stdout or "") + (out.stderr or ""))
except Exception as e:  # noqa: BLE001
    check("XLLY_NO_OPTIONAL=1 子进程可跑", False, repr(e))

print("\n=== E) 全包不得有模块顶层第三方 import ===")
stdlib = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
ours = {"xlly_harness", "optional_deps"}
bad = []
for dirpath, dirnames, filenames in os.walk(PKG):
    dirnames[:] = [d for d in dirnames if d != "__pycache__"]
    for fn in filenames:
        if not fn.endswith(".py"):
            continue
        path = os.path.join(dirpath, fn)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                tree = ast.parse(f.read(), filename=path)
        except SyntaxError:
            continue
        for node in tree.body:                      # 只看模块顶层
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            for m in names:
                if m and m not in stdlib and m not in ours and not m.startswith("xlly"):
                    bad.append((os.path.relpath(path, PKG), m))
if bad:
    for rel, m in bad[:15]:
        print("   [!!] 顶层第三方 import: %s -> %s" % (rel, m))
check("模块顶层零第三方 import", not bad, "共 %d 处" % len(bad))

if fails:
    print("\n失败 %d 项：%s" % (len(fails), fails))
    sys.exit(1)
print("\noptional_deps 契约通过")
