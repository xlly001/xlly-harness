# -*- coding: utf-8 -*-
"""插件清单与启停（xlly_harness/plugin_state.py）回归测试。

覆盖：
  A. manifest 静态读取（合法 / 缺失 / 语法错误 / 非字面量）
  B. list_plugins 枚举 + 大小 + 杂物标记
  C. set_enabled 改名 + plugins.json 记账（含幂等与路径穿越拒绝）
  D. prune_backups 把杂物搬进 _backup/

全部在临时目录里跑：config.PLUGIN_DIR 被指到 tmpdir，绝不碰真实插件目录。
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness import config, plugin_state  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-52s %-16r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


# ── 隔离：插件目录指到临时目录 ─────────────────────────────
PLUG = tmpdir("plugstate")
shutil.rmtree(PLUG, ignore_errors=True)
os.makedirs(PLUG, exist_ok=True)
config.PLUGIN_DIR = PLUG          # plugin_state 每次都重取，改了立刻生效


def wf(name, text):
    p = os.path.join(PLUG, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def rf(name):
    p = os.path.join(PLUG, name)
    return open(p, encoding="utf-8").read() if os.path.exists(p) else None


def tree():
    out = []
    for root, dirs, files in os.walk(PLUG):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), PLUG)
            out.append(rel.replace("\\", "/"))
    return sorted(out)


def by_name(items, name):
    for it in items:
        if it.get("name") == name and not it.get("stray"):
            return it
    return None


A_CODE = '''"""a 插件"""
PLUGIN = {"name": "a", "version": "1.0", "desc": "示例插件", "author": "测试"}


def register(tool):
    @tool("a_hello", "打招呼", {}, [])
    def _a_hello():
        return "hi"
'''

B_CODE = '''"""b 插件：没有 manifest，但有 register"""
def register(tool):
    @tool("b_hello", "打招呼", {}, [])
    def _b_hello():
        return "hi"
'''

BAD_CODE = '''PLUGIN = {"name": "bad", "version":
def register(tool):
    pass
'''

wf("a.py", A_CODE)
wf("b.py", B_CODE)
wf("bad.py", BAD_CODE)
wf("nonlit.py", "import os\nPLUGIN = {'name': os.getcwd()}\n")

print("=== A) manifest 静态读取 ===")
m = plugin_state.read_manifest(os.path.join(PLUG, "a.py"))
check("解析出 version", m.get("version"), "1.0")
check("解析出 author", m.get("author"), "测试")
check("desc 原样", m.get("desc"), "示例插件")
check("没有 manifest -> {}", plugin_state.read_manifest(os.path.join(PLUG, "b.py")), {})
check("语法错误 -> {} 且不抛",
      plugin_state.read_manifest(os.path.join(PLUG, "bad.py")), {})
check("非字面量值 -> {}",
      plugin_state.read_manifest(os.path.join(PLUG, "nonlit.py")), {})
check("文件不存在 -> {}", plugin_state.read_manifest(os.path.join(PLUG, "无.py")), {})
check("suggest_name 去后缀", plugin_state.suggest_name("dir/x.py.disabled"), "x")
check("state_path 落在插件目录", plugin_state.state_path(),
      os.path.join(PLUG, "plugins.json"))

print()
print("=== B) list_plugins 枚举 ===")
wf("old.py.bak-1", "备份")
wf("c.pyc", "字节码")
items = plugin_state.list_plugins()
names = sorted(i["name"] for i in items if not i.get("stray"))
check("4 个真插件（不含杂物）", names, ["a", "b", "bad", "nonlit"])
a = by_name(items, "a")
check_true("a 启用", a and a["enabled"] is True, a)
check("a 体积 > 0", a["size"] > 0, True)
check("a 的文件名", os.path.basename(a["file"]), "a.py")
check("a manifest.version", (a["manifest"] or {}).get("version"), "1.0")
check("a 工具数（未加载 -> 0）", a["tools"], 0)
check_true("b manifest 为空", by_name(items, "b")["manifest"] == {})
stray = sorted(i["name"] for i in items if i.get("stray"))
check("杂物被标出", stray, ["c.pyc", "old.py.bak-1"])
check("counts()", plugin_state.counts(), (4, 0, 2))

print()
print("=== C) 启停（改名 + 记账）===")
ok, msg = plugin_state.set_enabled("a", False)
check_true("禁用返回 ok", ok, msg)
check("a.py 已不在", rf("a.py"), None)
check_true("a.py.disabled 在", rf("a.py.disabled") is not None)
check_true("清单落盘", os.path.isfile(os.path.join(PLUG, "plugins.json")))
st = json.load(open(os.path.join(PLUG, "plugins.json"), encoding="utf-8"))
check("schema", st.get("schema"), 1)
check("disabled 列表", st.get("disabled"), ["a"])
check("meta 记了版本", (st.get("meta", {}).get("a") or {}).get("version"), "1.0")
check_true("meta 记了禁用时间",
           bool((st.get("meta", {}).get("a") or {}).get("disabled_at")))
check("a 现在显示禁用", by_name(plugin_state.list_plugins(), "a")["enabled"], False)
check("a 禁用后工具数为 0", by_name(plugin_state.list_plugins(), "a")["tools"], 0)
check("counts() 变成 3 启用 1 禁用", plugin_state.counts(), (3, 1, 2))

ok, msg = plugin_state.set_enabled("a", False)
check_true("重复禁用幂等", ok, msg)
check("幂等后文件还在", rf("a.py"), None)

ok, msg = plugin_state.set_enabled("a", True)
check_true("重新启用 ok", ok, msg)
check_true("a.py 回来了", rf("a.py") is not None)
check("a.py.disabled 没了", rf("a.py.disabled"), None)
st = json.load(open(os.path.join(PLUG, "plugins.json"), encoding="utf-8"))
check("disabled 清空", st.get("disabled"), [])

print()
print("--- 路径穿越 / 未知名字 必须拒绝 ---")
for bad in ("../x", "..\\x", "a/../b", "/etc/passwd", "sub/x", "", "   "):
    ok, msg = plugin_state.set_enabled(bad, False)
    check_true("拒绝 %r" % bad, ok is False, msg)
ok, msg = plugin_state.set_enabled("不存在", False)
check_true("未知插件拒绝", ok is False, msg)
check_true("拒绝后目录没多东西", "x.py" not in tree() and "passwd" not in tree(),
           tree())
ok, msg = plugin_state.set_enabled("sub", False)
check_true("目录名也拒绝", ok is False, msg)

print()
print("=== D) prune_backups 搬走杂物 ===")
wf("d.py.orig", "编辑器残留")
wf("e.py.bak-2", "旧备份")
before = plugin_state.counts()[2]
moved, dest = plugin_state.prune_backups()
check("搬走 4 个（c.pyc/old.py.bak-1/d.py.orig/e.py.bak-2）", moved, 4)
check_true("目标目录名是 _backup", os.path.basename(dest) == "_backup", dest)
check("源目录杂物清空", plugin_state.counts()[2], 0)
backed = sorted(f for f in os.listdir(dest))
check("备份区文件齐全", backed,
      ["c.pyc", "d.py.orig", "e.py.bak-2", "old.py.bak-1"])
check("a.py 没被动", rf("a.py") is not None, True)
check("b.py 没被动", rf("b.py") is not None, True)
check_true("再清一次为 0", plugin_state.prune_backups()[0] == 0)
check_true("列表里还有真插件", len(plugin_state.list_plugins()) == 4,
           len(plugin_state.list_plugins()))

print()
print("--- 坏 plugins.json 不崩 ---")
with open(os.path.join(PLUG, "plugins.json"), "w", encoding="utf-8") as f:
    f.write("{坏掉的 json")
check("坏清单回退空", plugin_state.load_state().get("disabled"), [])
check_true("坏清单后 list 仍可用", len(plugin_state.list_plugins()) == 4)
ok, msg = plugin_state.set_enabled("b", False)
check_true("坏清单后仍能禁用", ok, msg)
check("重写后清单可读", plugin_state.load_state().get("disabled"), ["b"])

shutil.rmtree(PLUG, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("plugin_state 测试全部通过")
