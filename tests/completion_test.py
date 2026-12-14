# -*- coding: utf-8 -*-
"""completion 引擎回归测试。"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness.cli import completion as CP  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print("  %-50s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


print("=== 1) 命令清单（从 help_text.HELP 解析，单一事实源）===")
cmds = CP.commands()
check("解析到 >= 50 个命令", len(cmds) >= 50, "实际 %d" % len(cmds))
check("都是 / 开头", all(c.startswith("/") for c in cmds))
check("无重复", len(cmds) == len(set(cmds)))
for c in ("/exit", "/status", "/clear", "/config", "/setup", "/models"):
    check("含常见命令 %s" % c, c in cmds)
check("/clear 有说明文本", bool(CP.describe("/clear")),
      repr(CP.describe("/clear"))[:44])
# 【废弃 2026-11-10 变更】原判据（HEAD:tests/completion_test.py:30-32，逐字保留）：
# /help 只存在于各入口自己的小 HELP 里，不在 help_text.HELP 里 ——
# 这是既有事实，测试把它固定下来，避免误以为丢了。
# check("/help 不在 help_text.HELP 里", "/help" not in cmds)
# 废弃原因：新增 tests/command_completion_parity_test.py 要求「补全表 == 分派面」
# 双向差集为空，而 xlly_harness/cli/slash/basic.py:22 实际接受 /help，原事实前提不再成立。
# 钉子意图保留并加强：/help 不许从登记面消失，且必须保持无说明（= 不新增 i18n key）。
check("/help 已登记进 help_text.HELP（裸命令名，无说明）",
      "/help" in cmds and not str(CP.describe("/help") or "").strip(),
      "/help in cmds=%s desc=%r" % ("/help" in cmds, CP.describe("/help")))

print()
print("=== 2) 前缀补全 ===")
check("/cl 只有 /clear", [x.text for x in CP.complete_commands("/cl")] == ["/clear"],
      [x.text for x in CP.complete_commands("/cl")])
check("/co 命中 /config",
      "/config" in [x.text for x in CP.complete_commands("/co")],
      [x.text for x in CP.complete_commands("/co")])
check("/he 命中 /health",
      "/health" in [x.text for x in CP.complete_commands("/he")],
      [x.text for x in CP.complete_commands("/he")])
check("/se 至少 3 个候选", len(CP.complete_commands("/se")) >= 3,
      [x.text for x in CP.complete_commands("/se")])
check("无匹配返回空", CP.complete_commands("/zzzznope") == [])
check("非 / 开头返回空", CP.complete_commands("notslash") == [])

print()
print("=== 3) 子串回退匹配 ===")
c = [x.text for x in CP.complete_commands("/ck")]
check("/ck 回退匹配含 ck 的命令", len(c) >= 1, c)

print()
print("=== 4) complete() 的 token 定位 ===")
cands, s, e = CP.complete("/cl")
check("整行 /cl -> start=0 end=3", s == 0 and e == 3, "s=%d e=%d" % (s, e))
cands, s, e = CP.complete("/help /cl")
check("第二个 token 定位正确", s == 6 and e == 9, "s=%d e=%d" % (s, e))
cands, s, e = CP.complete("/help", cursor=3)
check("光标在中间时只补前缀", e == 3, "s=%d e=%d" % (s, e))

print()
print("=== 5) 公共前缀展开 ===")
cands_c = CP.complete_commands("/c")
new, pos, changed = CP.expand_common("/c", cands_c, 0, 2)
check("/c 的公共前缀就是 /c -> 不展开", not changed, repr(new))
two = [CP.Cand("/clear"), CP.Cand("/clean")]
new2, pos2, ch2 = CP.expand_common("/c", two, 0, 2)
check("两候选展开到公共前缀 /clea", ch2 and new2 == "/clea", repr(new2))
one = [CP.Cand("/x")]
new3, pos3, ch3 = CP.expand_common("/x", one, 0, 2)
check("单候选不展开", not ch3)

print()
print("=== 6) apply() 应用候选 ===")
cands = CP.complete_commands("/cl")
if cands:
    new, pos = CP.apply("/cl", cands, 0, 3, 0)
    check("应用后有尾随空格", new.endswith(" "), repr(new))
    check("光标在末尾", pos == len(new), "pos=%d len=%d" % (pos, len(new)))

print()
print("=== 7) 文件路径补全 ===")
# [2026-10-05 修] 原来写死 L:\xlly-portable\.dsh-tmp\_comp_test（手机上必挂），
# 且复用了 ROOT 这个名字会与 _testpath.ROOT 冲突，改名 PROBE。
PROBE = os.path.join(tmpdir("completion"), "paths")
shutil.rmtree(PROBE, ignore_errors=True)
os.makedirs(os.path.join(PROBE, "src"), exist_ok=True)
os.makedirs(os.path.join(PROBE, "scripts"), exist_ok=True)
with open(os.path.join(PROBE, "readme.md"), "w", encoding="utf-8") as f:
    f.write("x")
with open(os.path.join(PROBE, "src", "main.py"), "w", encoding="utf-8") as f:
    f.write("x")
try:
    texts = [x.text for x in CP.complete_paths("s", cwd=PROBE)]
    check("裸前缀命中 src 与 scripts",
          any(t.startswith("src") for t in texts)
          and any(t.startswith("scripts") for t in texts), texts)
    check("目录候选带分隔符",
          all(t.endswith(("/", os.sep)) for t in texts), texts)
    c = [x.text for x in CP.complete_paths("src" + os.sep, cwd=PROBE)]
    check("子目录补全命中 main.py", "main.py" in c, c)
    c = [x.text for x in CP.complete_paths("src/main", cwd=PROBE)]
    check("正斜杠 src/main 命中 main.py", "main.py" in c, c)
    c = [x.text for x in CP.complete_paths("rea", cwd=PROBE)]
    check("文件前缀命中 readme.md", "readme.md" in c, c)
    c = [x.text for x in CP.complete_paths("./s", cwd=PROBE)]
    check("./s 命中 src（保持正斜杠风格）",
          any(t.startswith("src") for t in c), c)
    check("无匹配返回空", CP.complete_paths("不存在xx", cwd=PROBE) == [])
finally:
    shutil.rmtree(PROBE, ignore_errors=True)

print()
print("=== 8) 渲染候选 ===")
rows = CP.format_candidates(CP.complete_commands("/"))
check("候选渲染出多行", len(rows) > 1, "%d 行" % len(rows))
check("空候选返回空", CP.format_candidates([]) == [])
rows2 = CP.format_candidates([CP.Cand("/" + "x" * 40)] * 100)
check("超量候选有省略提示", any("另有" in r for r in rows2), rows2[-1][:44])

print()
print("=== 9) 边界不崩 ===")
for bad in ("", "/", " ", "  /cl", "\t/cl"):
    try:
        CP.complete(bad)
        CP.complete_commands(bad)
        ok = True
    except Exception:
        ok = False
    check("边界 %r 不崩" % bad, ok)

print()
print("=== 10) [2026-10-16] 别名必须可补全：一行多个 /xxx 全登记 ===")
# 由来：解析器原来只取**一行里的第一个**命令，而 HELP 的别名写在同一个行首
# （`/r  /reason …`、`/q  /quit …`）——第二个别名永远进不了补全/`/help`，
# 别名还会被当成上一条命令的**说明文本**（`/r` 的说明以 "/reason …" 开头）。
cmds2 = CP.commands()
for alias in ("/reason", "/quit", "/settings", "/goal!", "/logs-clear",
              "/save-task", "/load-task", "/list-task",
              "/lang", "/peers", "/agentlang", "/agentslang"):
    check("别名可补全 %s" % alias, alias in cmds2)
check("/r 的说明不再以 / 开头（别名没漏进说明）",
      not CP.describe("/r").startswith("/"), CP.describe("/r")[:40])
check("/r 与 /reason 说明一致（同一件事）",
      CP.describe("/r") == CP.describe("/reason"),
      (CP.describe("/r"), CP.describe("/reason")))
check("/goal! 的说明非空", bool(CP.describe("/goal!")), CP.describe("/goal!"))

print()
print("=== 11) [2026-10-16] 用户可见的 HELP 不许含工程注释行 ===")
from xlly_harness.cli import help_text as HT  # noqa: E402
_v = HT.visible()
check("visible() 去掉了 # 注释行",
      not [l for l in _v.splitlines() if l.lstrip().startswith("#")],
      [l for l in _v.splitlines() if l.lstrip().startswith("#")][:2])
check("visible() 保留了真正的帮助内容（行数够多）",
      len(_v.splitlines()) > 120, len(_v.splitlines()))
check("HELP 里确实有注释行（否则本用例是空转）",
      any(l.lstrip().startswith("#") for l in HT.HELP.splitlines()))
check("没有命令的说明里混进 '#'",
      not [c for c in cmds2 if "#" in CP.describe(c)],
      [c for c in cmds2 if "#" in CP.describe(c)][:3])
# 三个渲染点都走 visible()（不许有人再直接 print(HELP) 把注释打给用户）
import io as _io  # noqa: E402
_cli = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "xlly_harness", "cli")
_bad = []
for _rel in ("slash_commands.py", "session_loop.py", os.path.join("wui", "entry.py")):
    _p = os.path.join(_cli, _rel)
    _t = _io.open(_p, encoding="utf-8", errors="replace").read()
    if "print(HELP)" in _t or "return HELP.strip()" in _t:
        _bad.append(_rel)
check("三个渲染点都没在裸打 HELP", not _bad, _bad)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("completion 测试全部通过")
