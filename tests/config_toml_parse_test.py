# -*- coding: utf-8 -*-
"""P5 TOML 解析守卫：tomllib（3.11+）/ tomli（老版本可选）/ 自写兜底，三种口径一致。

运行（两条模式都必须通过）：
    python tests/config_toml_parse_test.py
    XLLY_NO_OPTIONAL=1 python tests/config_toml_parse_test.py

断言口径：
  1. 嵌套表、数组（含多行数组）、内联表、多行字符串（basic/literal）、注释、
     UTF-8 BOM —— config_loader 与 boot.bootstrap 的读取结果都与 tomllib 完全一致；
  2. 自写 `_mini_toml_loads` 只在其支持的子集上与 tomllib 等价；高级语法它读不了，
     所以「读取结果 === tomllib」本身就是「库路径真的生效」的证据；
  3. 没有解析器时（3.10 且缺 tomli）显式走降级：返回 {} 且能给出告警，
     不抛异常、不静默崩；
  4. XLLY_NO_OPTIONAL=1 时 tomli 视为不可用，但 3.11+ 的 tomllib 是标准库，
     解析结果必须仍然完全正确。
"""
import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402,F401

from xlly_harness import optional_deps as od  # noqa: E402
from xlly_harness import config_loader as CL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)[:500]) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


try:                                   # 3.11+
    import tomllib as _ref
    REF_OK = True
except ImportError:                    # pragma: no cover - 老版本
    try:
        import tomli as _ref
        REF_OK = True
    except ImportError:
        _ref = None
        REF_OK = False


# ── 样例：覆盖任务要求的全部语法面 ────────────────────────────
SAMPLE = """\
# 顶层注释：解析时必须被忽略
title = "XLLY 配置"            # 行尾注释同样忽略
enabled = true
count = 42
ratio = 0.5
tags = ["a", "b", "c"]
matrix = [
    [1, 2],
    [3, 4],
]

[server]
host = "127.0.0.1"
port = 8765

# 嵌套表（点号目录）
[server.tls]
enabled = false
ca = 'C:\\路径\\ca.pem'

[budget]
daily_usd = 3.5
models = [{ name = "deepseek", weight = 0.7 }, { name = "gpt", weight = 0.3 }]

[prompt]
system = \"\"\"
第一行
第二行
\"\"\"
literal = '''
原样\\n保留
'''
"""

EXPECTED = {
    "title": "XLLY 配置",
    "enabled": True,
    "count": 42,
    "ratio": 0.5,
    "tags": ["a", "b", "c"],
    "matrix": [[1, 2], [3, 4]],
    "server": {
        "host": "127.0.0.1",
        "port": 8765,
        "tls": {"enabled": False, "ca": "C:\\路径\\ca.pem"},
    },
    "budget": {
        "daily_usd": 3.5,
        "models": [{"name": "deepseek", "weight": 0.7},
                   {"name": "gpt", "weight": 0.3}],
    },
    "prompt": {"system": "第一行\n第二行\n", "literal": "原样\\n保留\n"},
}

#: 自写极简解析（旧实现）—— 只支持 [节] + 标量，这里内联保留作对照。
#: 与 boot/bootstrap.py::_mini_toml_loads 保持同一份逻辑（照抄，不 import 私有函数）。
def _old_mini_parse(text):
    data = {}
    section = data
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = data
            for key in line[1:-1].strip().split("."):
                section = section.setdefault(key.strip(), {})
            continue
        if "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        elif val.lower() in ("true", "false"):
            val = val.lower() == "true"
        else:
            try:
                val = int(val)
            except ValueError:
                try:
                    val = float(val)
                except ValueError:
                    pass
        section[key.strip()] = val
    return data


def _load_bootstrap():
    """按文件路径加载启动器（boot/ 不是包），返回模块。"""
    boot_dir = os.path.join(ROOT, "boot")
    path = os.path.join(boot_dir, "bootstrap.py")
    old_path = list(sys.path)
    sys.path.insert(0, boot_dir)
    try:
        spec = importlib.util.spec_from_file_location("xlly_boot_bootstrap", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path[:] = old_path


def _write(path, text, bom=False):
    data = text.encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    with open(path, "wb") as f:
        f.write(data)
    return path


print("=== A) 解析器来源（3.11+ 内置 tomllib，不做第三方依赖）===")
print("  python=%s tomllib=%s XLLY_NO_OPTIONAL=%r"
      % (sys.version.split()[0], REF_OK, os.environ.get(od.ENV_DISABLE, "")))
check("3.11+ 用内置 tomllib",
      sys.version_info >= (3, 11) and hasattr(sys.modules.get("tomllib", None) or
                                              _ref, "loads"))
check("config_loader 的解析器可用", CL._toml_parser() is not None)

print("\n=== B) config_loader：样例 === tomllib 结果 ===")
d = tmpdir("toml-parse")
plain = _write(os.path.join(d, "config.toml"), SAMPLE)
got = CL._toml_load_path(plain)
if REF_OK:
    check("与 tomllib 结果完全一致", got == EXPECTED,
          "got=%r\nexp=%r" % (got, EXPECTED))
else:                                  # pragma: no cover - 老版本机器
    check("无参考解析器时至少不崩", isinstance(got, dict))
# 逐项点名（失败时好定位）
for key in ("title", "tags", "matrix", "server", "budget", "prompt"):
    check("字段 %s 解析正确" % key, got.get(key) == EXPECTED[key], got.get(key))
check("嵌套表 server.tls.ca 正确",
      (got.get("server") or {}).get("tls", {}).get("ca")
      == "C:\\路径\\ca.pem", got.get("server"))
check("内联表数组 budget.models 正确",
      (got.get("budget") or {}).get("models") == EXPECTED["budget"]["models"])
check("多行 basic 字符串保留换行",
      (got.get("prompt") or {}).get("system") == "第一行\n第二行\n")
check("多行 literal 字符串不做转义",
      (got.get("prompt") or {}).get("literal") == "原样\\n保留\n")

print("\n=== C) UTF-8 BOM（Windows 记事本保存）===")
bom_path = _write(os.path.join(d, "config_bom.toml"), SAMPLE, bom=True)
got_bom = CL._toml_load_path(bom_path)
check("带 BOM 的配置与不带 BOM 完全等价", got_bom == got,
      "bom=%r" % (got_bom,))
check("BOM 文件不触发解析失败告警",
      not any("解析失败" in w for w in CL.load_warnings()),
      CL.load_warnings())

print("\n=== D) 旧自写解析对照（只在其支持子集上等价）===")
SIMPLE = 'name = "x"\ncount = 3\nflag = true\n\n[sec]\nkey = "v"\nnum = 1.5\n'
SIMPLE_EXPECTED = {"name": "x", "count": 3, "flag": True,
                   "sec": {"key": "v", "num": 1.5}}
if REF_OK:
    check("简单子集：旧解析 == tomllib",
          _old_mini_parse(SIMPLE) == _ref.loads(SIMPLE) == SIMPLE_EXPECTED,
          _old_mini_parse(SIMPLE))
    check("高级语法：旧解析读不了（这正是必须用库的原因）",
          _old_mini_parse(SAMPLE) != EXPECTED)
    check("高级语法：config_loader 用库读对了", got == EXPECTED)

print("\n=== E) 启动器 boot/bootstrap.py：同一份配置同口径 ===")
try:
    B = _load_bootstrap()
    got_boot = B.load_toml(plain)
    if REF_OK:
        check("bootstrap.load_toml 与 tomllib 一致", got_boot == EXPECTED,
              got_boot)
    check("bootstrap.load_toml 带 BOM 也一致",
          B.load_toml(bom_path) == got_boot)
    check("bootstrap 优先 tomllib（非空解析器）", B._toml_parser() is not None)
    # 老兜底仍在：语法错误时退回极简解析，至少不抛异常
    bad = _write(os.path.join(d, "broken.toml"), 'ok = 1\n[sec\nbad\n')
    try:
        B.load_toml(bad)
        check("语法错误不抛异常（兜底可救或返回 {}）", True)
    except Exception as e:                # pragma: no cover
        check("语法错误不抛异常（兜底可救或返回 {}）", False, repr(e))
except Exception as e:                    # pragma: no cover
    check("bootstrap 可加载", False, repr(e))

print("\n=== F) 降级路径：没有解析器时显式退默认值，不炸 ===")
import contextlib  # noqa: E402
import io  # noqa: E402

_old_tomllib = CL.tomllib
_old_tried, _old_mod = CL._TOMLI_TRIED, CL._TOMLI
_old_warned = CL._NO_TOML_WARNED
try:
    CL.tomllib = None                      # 模拟 3.10
    CL._TOMLI_TRIED = True
    CL._TOMLI = None                       # 模拟「没装 tomli」
    check("无解析器时 _toml_parser() 返回 None", CL._toml_parser() is None)
    check("无解析器时读取返回 {}（退回内置默认）",
          CL._toml_load_path(plain) == {})
    CL._NO_TOML_WARNED = False             # 只喊一次：这里重置以便断言
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
        CL._warn_no_toml(plain)
    said = buf.getvalue()
    check("无解析器时留下可见告警",
          ("TOML" in said) and ("tomllib" in said), said[:300])
finally:
    CL.tomllib = _old_tomllib
    CL._TOMLI_TRIED, CL._TOMLI = _old_tried, _old_mod
    CL._NO_TOML_WARNED = _old_warned
    CL._LOAD_WARNINGS.clear()
check("恢复后解析正常", CL._toml_load_path(plain) == EXPECTED)

print("\n=== G) 写盘 -> 读盘 往返（_toml_dumps 与解析器同口径）===")
ROUND = {"title": "往返", "enabled": True, "count": 7,
         "tags": ["x", "y"], "server": {"host": "h", "port": 1}}
rt_path = os.path.join(d, "roundtrip.toml")
with open(rt_path, "w", encoding="utf-8") as f:
    f.write(CL._toml_dumps(ROUND))
check("_toml_dumps -> _toml_load_path 往返一致",
      CL._toml_load_path(rt_path) == ROUND, CL._toml_load_path(rt_path))

print()
if FAILS:
    print("失败 %d 项：%s" % (len(FAILS), FAILS))
    sys.exit(1)
print("config_toml_parse_test 通过（mode=%s）"
      % ("no_optional" if os.environ.get(od.ENV_DISABLE) else "normal"))
