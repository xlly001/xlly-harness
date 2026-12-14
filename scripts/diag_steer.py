# -*- coding: utf-8 -*-
"""插话（steer）链路诊断：验证 stdin 泵能不能跨轮重启。

背景：Windows 上插话靠 inputbox 的 msvcrt 输入泵。旧代码用
「thread 引用是否为 None」判断要不要启动泵，而泵退出后引用仍在，
导致第二轮起再也启动不了 —— 症状就是「第一轮能插话，之后插不进去」。

用法：python scripts/diag_steer.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.cli import inputbox as IB   # noqa: E402


class _FakeRepl:
    """假的 repl 模块，避免为了诊断去 import 整个主循环。"""
    _WIN_STDIN_PUMP = {"q": None, "active": False, "thread": None}


IB._RPL = lambda: _FakeRepl

print("=== 环境 ===")
print("  os.name      :", os.name)
try:
    print("  stdin.isatty :", sys.stdin.isatty())
except Exception as e:
    print("  stdin.isatty : 读取失败 %s" % e)
try:
    import msvcrt  # noqa: F401
    print("  msvcrt       : 可用")
    _has_m = True
except ImportError:
    print("  msvcrt       : 不可用（非 Windows，泵为 no-op）")
    _has_m = False

if os.name != "nt":
    print("\n非 Windows：插话走另一条路径（input() 独占 stdin），本诊断跳过。")
    sys.exit(0)

st = _FakeRepl._WIN_STDIN_PUMP
ok = True

print("\n=== 第一轮 turn ===")
IB.win_pump_start()
t1 = st.get("thread")
alive1 = t1.is_alive() if t1 else False
print("  泵已启动 =", t1 is not None, " 线程存活 =", alive1)
if not alive1:
    ok = False
    print("  [!!] 泵没起来——检查 msvcrt 是否可用")

print("\n=== 停泵（turn 结束）===")
IB.win_pump_stop()
time.sleep(0.3)
alive1b = t1.is_alive() if t1 else False
print("  线程存活 =", alive1b, "(应为 False，stdin 已归还主线程)")
print("  但 st['thread'] 引用是否还在 =", st.get("thread") is not None,
      "  <- 旧代码就是被这个引用骗了")

print("\n=== 第二轮 turn（关键）===")
IB.win_pump_start()
t2 = st.get("thread")
alive2 = t2.is_alive() if t2 else False
restarted = (t2 is not t1)
print("  线程存活 =", alive2)
print("  是否换了新线程 =", restarted)
if not alive2:
    ok = False
    print("  [!!] 第二轮泵没起来 —— 插话会失效")
elif not restarted:
    ok = False
    print("  [!!] 仍然复用已死的线程对象 —— 插话会失效")
IB.win_pump_stop()

print("\n=== 结论 ===")
print("  [%s] 跨轮重启 %s" % ("ok" if ok else "!!", "正常" if ok else "异常"))
print("  注：本脚本只验证泵的生命周期。真终端里还要看 kbhit() 能否收到按键——")
print("      若 stdin 被重定向或不是真控制台，msvcrt 收不到键，那种情况要换启动方式。")
