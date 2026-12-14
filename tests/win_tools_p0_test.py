# -*- coding: utf-8 -*-
"""win 工具 P0 回归：launch_app 真起进程 / send_keys 组合键不退化。

背景（2026-11-07 B7 评审实测）：
  1. `launch_app` 在 Windows 上必然失败：旧 `_spawn` 把 list 塞进
     `["cmd","/c","start","",cmd]` → Popen 收到嵌套 list 抛 TypeError，
     被 except 吞成 (False, "TypeError...")，调用方只看到「启动失败」。
  2. `send_keys("ctrl+c")` 旧判定要求每段都在 SPECIAL 表里，`c` 不在表内，
     于是整串 `ctrl+c` 落进「逐字键入」分支——用户以为发了中断，实际往
     焦点窗口敲了 6 个字面字符。

这里不注册进 run_quick.py，按需单跑：
    python tests/win_tools_p0_test.py
"""
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.capabilities.host import apps, guiauto  # noqa: E402

FAILS = []
WIN = guiauto.probe.osid() == guiauto.probe.WIN


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def _kill(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                   capture_output=True, text=True)


def t1_spawn_contract():
    print("T1 _spawn 契约：返回 (ok, 消息, Popen)，list 参数不再嵌套")
    check("_argv_text 加引号", apps._argv_text(["a b", "c"]) == '"a b" c',
          apps._argv_text(["a b", "c"]))
    if not WIN:
        print("  [skip-env] 非 Windows，跳过真实进程")
        return
    ok, msg, proc = apps._spawn(["cmd", "/c", "exit", "0"])
    check("_spawn 成功且拿到句柄", ok and proc is not None, "%r %r" % (ok, msg))
    if proc is not None:
        proc.wait(timeout=10)
        check("进程可回收", proc.returncode == 0, str(proc.returncode))


def t2_launch_real():
    print("T2 launch_app 真起进程：ping 存活 -> 独立核对 -> 关掉")
    if not WIN:
        print("  [skip-env] 非 Windows")
        return
    msg = apps.launch_app("ping", ["-n", "6", "127.0.0.1"])
    print("  " + msg.replace("\n", "\n  "))
    m = re.search(r"PID (\d+)", msg)
    check("返回 ok 且给出 PID", msg.startswith("[ok]") and bool(m), msg)
    if not m:
        return
    pid = int(m.group(1))
    try:
        alive = pid in (apps._image_pids("PING.EXE") or set())
        check("tasklist 独立核对 PID 存在", alive, str(pid))
    finally:
        _kill(pid)
    print("  已结束 PID %d" % pid)


def t3_launch_reasons():
    print("T3 launch_app 失败给具体原因（不是笼统 False）")
    if not WIN:
        print("  [skip-env] 非 Windows")
        return
    msg = apps.launch_app("no_such_app_zzz_%d" % os.getpid())
    check("未知名字 -> 未找到可执行文件", msg.startswith("[!!]")
          and "未找到可执行文件" in msg, msg.splitlines()[0])
    msg = apps.launch_app(r"C:\no\such\dir\app.exe")
    check("路径形式 -> 指出路径不存在/无权限", "这是路径形式" in msg,
          msg.splitlines()[0])
    d = tempfile.mkdtemp(prefix="xlly-p0-")
    fake = os.path.join(d, "not_a_program.exe")
    with open(fake, "w", encoding="utf-8") as f:
        f.write("not a PE\n")
    msg = apps.launch_app(fake)
    check("非法 PE -> 带 winerror 的系统原因",
          msg.startswith("[!!]") and "winerror" in msg, msg.splitlines()[0])


def t4_combo_parse():
    print("T4 _parse_combo：只有首段是修饰键才算组合键")
    check("ctrl+c", guiauto._parse_combo("ctrl+c") == (["ctrl"], "c", ""))
    check("ctrl+shift+esc",
          guiauto._parse_combo("ctrl+shift+esc") == (["ctrl", "shift"], "esc", ""))
    check("a+b 仍按文本", guiauto._parse_combo("a+b") == ([], None, ""))
    check("ctrl 单键不算组合", guiauto._parse_combo("ctrl") == ([], None, ""))
    for bad in ("ctrl+", "ctrl+shift+", "ctrl++c"):
        _m, _main, err = guiauto._parse_combo(bad)
        check("%r 报空段错误" % bad, bool(err), err)
    _m, _main, err = guiauto._parse_combo("ctrl+alt+c")
    check("ctrl+alt+c 允许（都是修饰键）", not err and _m == ["ctrl", "alt"], err)


def t5_combo_send():
    print("T5 send_keys 干跑：VK 顺序正确，未知键位明确报错")
    if not WIN:
        print("  [skip-env] 非 Windows（会走 xdotool）")
        return
    _, _, const = guiauto._win_input()
    VK = const["VK"]
    events, typed = [], []
    old_vk, old_uni = guiauto._win_send_vk, guiauto._win_type_unicode
    guiauto._win_send_vk = lambda u, i, c, vk, up=False: events.append((vk, up))
    guiauto._win_type_unicode = lambda u, i, c, text: typed.append(text)
    try:
        cases = [
            ("ctrl+c", [(VK["ctrl"], False), (0x43, False),
                        (0x43, True), (VK["ctrl"], True)]),
            ("alt+f4", [(VK["alt"], False), (VK["f4"], False),
                        (VK["f4"], True), (VK["alt"], True)]),
            ("ctrl+shift+esc", [(VK["ctrl"], False), (VK["shift"], False),
                                (VK["esc"], False), (VK["esc"], True),
                                (VK["shift"], True), (VK["ctrl"], True)]),
        ]
        for text, want in cases:
            events.clear()
            typed.clear()
            r = guiauto.send_keys(text)
            check("%s 发组合键而非打字" % text,
                  r.startswith("[ok]") and events == want and not typed,
                  "%r / %r" % (r, events))
        for bad in ("ctrl+foo", "alt+hello", "ctrl+shift+nosuch"):
            events.clear()
            typed.clear()
            r = guiauto.send_keys(bad)
            check("%s 明确报错且零注入" % bad,
                  r.startswith("[!!]") and not events and not typed, r)
        events.clear()
        typed.clear()
        r = guiauto.send_keys("a+b")
        check("a+b 仍逐字键入（文本路径未破坏）",
              typed == ["a+b"] and not events, "%r %r" % (r, typed))
    finally:
        guiauto._win_send_vk, guiauto._win_type_unicode = old_vk, old_uni


if __name__ == "__main__":
    for fn in (t1_spawn_contract, t2_launch_real, t3_launch_reasons,
               t4_combo_parse, t5_combo_send):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过：launch_app 真起进程 / send_keys 组合键不退化")
