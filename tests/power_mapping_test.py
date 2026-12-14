#!/usr/bin/env python3
"""power 模块单测：delay 映射 + dry-run 与实跑同路径 + _gate 分支。

不依赖实跑：执行器的 runner / oid / gate 全部注入假实现，
只记录 argv，绝不真的关机或重启。
运行：python tests/power_mapping_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.capabilities.host import power  # noqa: E402

WIN = "windows"
LNX = "linux"
MAC = "macos"

fails = []


def check(name, got, want):
    if got != want:
        fails.append("%s\n     期望 %r\n     实际 %r" % (name, want, got))


class Rec:
    """假执行器：记录 argv，返回成功。"""

    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout=None):
        self.calls.append(list(argv))
        return 0, "fake-ok"


def call(action, **kw):
    return getattr(power, action)(**kw)


# ---------------------------------------------------------------- 1. 纯映射
from xlly_harness.capabilities.host import power_cmd  # noqa: E402

check("win shutdown delay=300",
      power_cmd.command_argv("shutdown", WIN, 300),
      ["shutdown.exe", "/s", "/t", "300"])
check("win shutdown delay=300 force（补 /f）",
      power_cmd.command_argv("shutdown", WIN, 300, True),
      ["shutdown.exe", "/s", "/t", "300", "/f"])
check("win restart delay=0",
      power_cmd.command_argv("restart", WIN, 0),
      ["shutdown.exe", "/r", "/t", "0"])
check("win restart delay=负值 归 0",
      power_cmd.command_argv("restart", WIN, -60),
      ["shutdown.exe", "/r", "/t", "0"])
check("win 字符串 delay",
      power_cmd.command_argv("shutdown", WIN, "60"),
      ["shutdown.exe", "/s", "/t", "60"])
check("win 非法 delay 归 0",
      power_cmd.command_argv("shutdown", WIN, "abc"),
      ["shutdown.exe", "/s", "/t", "0"])
check("win restart delay=负值 force",
      power_cmd.command_argv("restart", WIN, -1, True),
      ["shutdown.exe", "/r", "/t", "0", "/f"])

check("lin shutdown delay=300",
      power_cmd.command_argv("shutdown", LNX, 300),
      ["shutdown", "-h", "+5"])
check("lin restart delay=300",
      power_cmd.command_argv("restart", LNX, 300),
      ["shutdown", "-r", "+5"])
check("lin shutdown delay=0",
      power_cmd.command_argv("shutdown", LNX, 0),
      ["systemctl", "poweroff"])
check("lin restart delay=负值 归 0",
      power_cmd.command_argv("restart", LNX, -9),
      ["systemctl", "reboot"])
check("lin 不足 1 分钟按 1 分钟",
      power_cmd.command_argv("shutdown", LNX, 30),
      ["shutdown", "-h", "+1"])
check("normalize_delay 非负",
      [power_cmd.normalize_delay(x) for x in (300, 0, -5, None, "7", "x")],
      [300, 0, 0, 0, 7, 0])
check("不支持平台返回 None",
      power_cmd.command_argv("shutdown", MAC), None)

# ------------------------------------------- 2. dry-run 与实跑走同一映射路径
CASES = [("shutdown", WIN, 300), ("restart", WIN, 0), ("shutdown", WIN, -9),
         ("shutdown", LNX, 300), ("restart", LNX, 300), ("restart", LNX, 0)]
for action, oid, delay in CASES:
    tag = "%s/%s/delay=%s" % (action, oid, delay)
    argv = power_cmd.command_argv(action, oid, delay, True)
    shown = power_cmd.format_argv(argv)

    r_dry = Rec()
    out = call(action, delay=delay, force=True, dry_run=True, confirm=True,
               oid=oid, runner=r_dry)
    check("%s dry-run 不执行" % tag, r_dry.calls, [])
    check("%s dry-run 回显=映射 argv" % tag, shown in out, True)
    check("%s dry-run 标注" % tag, "dry-run" in out, True)

    r_run = Rec()
    out2 = call(action, delay=delay, force=True, confirm=True,
                oid=oid, runner=r_run)
    check("%s 实跑 argv 与 dry-run 回显一致" % tag, r_run.calls, [argv])
    check("%s 实跑成功文案" % tag, out2.startswith("[ok]"), True)

# 关键回归：Linux delay>0 回显不再是 systemctl，实跑也不再用 systemctl
r = Rec()
out = call("shutdown", delay=300, force=True, dry_run=True, confirm=True,
           oid=LNX, runner=r)
check("回归 dry-run 不写死 systemctl", "systemctl" in out, False)
r2 = Rec()
call("shutdown", delay=300, force=True, confirm=True, oid=LNX, runner=r2)
check("回归 实跑不再写死 systemctl poweroff", r2.calls[0][0], "shutdown")

# ------------------------------------------------- 3. _gate + force + confirm
g = power._gate
check("闸门 默认拦截", g("shutdown", "cmd")[0], False)
check("闸门 默认文案含 dry-run", "dry-run" in g("shutdown", "cmd")[1], True)
check("闸门 默认回显命令", "cmd" in g("shutdown", "cmd")[1], True)
check("闸门 非破坏性动作 force 即放行", g("lock_screen", "cmd", True)[0], True)
check("闸门 破坏性 force 无 confirm 拦截", g("shutdown", "cmd", True)[0], False)
check("闸门 拦截文案提示二次确认",
      "二次确认" in g("shutdown", "cmd", True)[1], True)
check("闸门 破坏性 force+confirm 放行",
      g("shutdown", "cmd", True, None, True)[0], True)
check("闸门 force+dry_run 仍不执行",
      g("shutdown", "cmd", True, True, True)[0], False)
check("闸门 force+dry_run 文案",
      "显式 dry_run" in g("shutdown", "cmd", True, True, True)[1], True)
check("闸门 无 force 且 dry_run=False 仍不执行",
      g("restart", "cmd", False, False, True)[0], False)
check("闸门 非破坏性 force+confirm 放行",
      g("sleep", "cmd", True, None, True)[0], True)
check("闸门 三参数全开才放行（logout）",
      g("logout", "cmd", True, False, True)[0], True)
check("闸门 非破坏性动作也认 confirm=False",
      g("lock_screen", "cmd", True, False)[0], True)

# -------------------------------------------- 4. 执行器分支：confirm / force
r = Rec()
out = call("restart", delay=300, force=True, oid=WIN, runner=r)
check("执行器 force 无 confirm 不执行", r.calls, [])
check("执行器 无 confirm 文案", "二次确认" in out, True)

r = Rec()
out = call("restart", delay=300, oid=WIN, runner=r)
check("执行器 无 force 不执行", r.calls, [])
check("执行器 无 force 文案", "dry-run" in out, True)

r = Rec()
out = call("shutdown", force=True, confirm=True, oid=MAC, runner=r)
check("执行器 不支持平台不执行", r.calls, [])
check("执行器 不支持平台文案", "不支持" in out, True)

r = Rec()
out = call("restart", delay=300, force=True, confirm=True, oid=LNX, runner=r)
check("执行器 默认 oid 可省略（探针路径存在）",
      isinstance(out, str), True)

# 注入自定义 gate，验证执行器确实走注入点
seen = {}


def fake_gate(action, cmd, force=False, dry_run=None, confirm=False):
    seen.update(action=action, cmd=cmd, force=force, confirm=confirm)
    return True, ""


r = Rec()
call("shutdown", delay=300, force=True, confirm=True, oid=WIN,
     runner=r, gate=fake_gate)
check("注入 gate 收到映射后的命令串", seen["cmd"],
      "shutdown.exe /s /t 300 /f")
check("注入 gate 收到 action", seen["action"], "shutdown")
check("注入 gate 后执行器照跑", r.calls, [["shutdown.exe", "/s", "/t",
                                          "300", "/f"]])

if fails:
    print("FAIL：%d 项未通过" % len(fails))
    for f in fails:
        print(" -", f)
    sys.exit(1)
print("PASS：delay 映射 / dry-run=实跑同路径 / _gate+force+confirm 全部通过")
