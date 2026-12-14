# -*- coding: utf-8 -*-
"""危险命令确认闸：**不许对无害读取误报**，也不许漏掉真危险。

为什么（2026-10-18 手机实测）：
  手机上让 agent 读目标文件，命令是
  `cat ~/.xlly_harness/goals/x.json 2>/dev/null || echo "不存在"; cat .../goal_state.json`
  —— 纯读取，却被要求"确认执行：这条命令有破坏性（命中 >/dev/）"。
  根因：危险特征 `> /dev/` 那条正则命中了 **`2>/dev/null`**（stdout/stderr 丢弃），
  而这是最常见、最无害的写法。用户当场质问"这种命令为什么还要确认"。

修法：先剔除重定向噪音（`N>/dev/null`、`N>nul`、`N>&M`、`< /dev/null`）再匹配；
真正写设备的命令（`> /dev/sda`、`dd if=... of=/dev/...`）必须仍然命中。

本用例钉住两边：**不误报** 与 **不漏报**。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def main():
    from xlly_harness.agent.loop import _danger_reason, _strip_redirect_noise

    print("=" * 62)
    print("危险命令闸：无害重定向不能误报")
    print("=" * 62)

    print()
    print("1. 纯读取 + 丢弃输出 -> 不许报危险（用户实测的那条）")
    benign = [
        'cat ~/.xlly_harness/goals/1018-125116-2b7e.json 2>/dev/null || echo "目标文件不存在"',
        'cat ~/.xlly_harness/goal_state.json 2>/dev/null',
        'ls -la ~/xlly-agent 2>/dev/null',
        'grep -n "goal_selfdrive" ~/.xlly_harness/config.toml 2>/dev/null || echo "(无匹配)"',
        'python3 -c "import json;print(1)" 2>/dev/null',
        'echo hello >/dev/null',
        'echo hello &>/dev/null',
        'ps aux > /dev/null 2>&1',
        'cat x >nul',
        'cat x 2>&1 | head -3',
        'cat x < /dev/null',
    ]
    for c in benign:
        why = _danger_reason("run_shell", {"command": c})
        check("不报：%s" % c[:56], why == "", "命中 %r" % why)

    print()
    print("2. 真危险仍然必须报（不许为了修误报把闸门放空）")
    danger = [
        'rm -rf ~/xlly-agent',
        'dd if=/dev/zero of=/dev/sda bs=1M',
        'mkfs.ext4 /dev/sdb1',
        'echo x > /dev/sda',
        'git push --force origin main',
        'git reset --hard HEAD~3',
        'shutdown -h now',
        'del /s /q C:\\Windows\\Temp\\*',
        'Remove-Item -Recurse -Force C:\\work',
        'format c: /q',
    ]
    for c in danger:
        why = _danger_reason("run_shell", {"command": c})
        check("仍报：%s" % c[:52], why != "", c)

    print()
    print("3. 噪音剔除函数本身")
    check("2>/dev/null 被剔除", "/dev/null" not in _strip_redirect_noise("a 2>/dev/null")),
    check(">nul 被剔除", "nul" not in _strip_redirect_noise("a >nul").lower())
    check("2>&1 被剔除", "2>&1" not in _strip_redirect_noise("a 2>&1"))
    check("真正的写设备保留",
          "/dev/sda" in _strip_redirect_noise("echo x > /dev/sda"))

    print()
    print("4. 非 shell 工具不参与（行为不变）")
    check("write_file 不判危险",
          _danger_reason("write_file", {"path": "a.txt"}) == "")

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("危险命令闸误报测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
