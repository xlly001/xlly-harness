# -*- coding: utf-8 -*-
"""上下文治理增强测试（0.28 新增）。

验收点：
  1. 噪声过滤：ANSI/进度条/分隔线/连续重复行被清掉，**报错行与堆栈帧必须保留**
  2. 触发口径：历史条数没到 COMPACT_THRESHOLD，但占用超阈值时也会压缩
     （需求：超阈值自动摘要，而不是直接丢弃）
  3. 关键结论 pin：命中的结论进 pins，并在压缩后重新注入 [任务关键结论]
  4. pins 能扛住多轮压缩（第二轮不会再被摘要吃掉）
  5. context._max_level()：CONTEXT_AUTO_SUMMARIZE 开关决定是否允许 L3
全程 monkeypatch 掉 LLM 调用，不联网、不花钱。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config as C                       # noqa: E402
from xlly_harness.agent import compact as CP               # noqa: E402
from xlly_harness.agent import context as CX               # noqa: E402
from xlly_harness.agent import noise_filter as NF          # noqa: E402

fails = []


def check(name, got, want):
    ok = (got == want)
    print(("[ok] " if ok else "[!!] ") + f"{name}  got={got!r} want={want!r}")
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print(("[ok] " if cond else "[!!] ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        fails.append(name)


print("=== 1) 噪声过滤 ===")
dirty = "\n".join([
    "\x1b[32m构建开始\x1b[0m",
    "  45%|============          |",
    "----------------------------",
    "重复的一行",
    "重复的一行",
    "重复的一行",
    "重复的一行",
    "重复的一行",
    "重复的一行",
    "Traceback (most recent call last):",
    '  File "app.py", line 12, in main',
    "ValueError: boom",
    "Downloading https://example.com/x.whl",
])
clean, dropped = NF.filter_text(dirty)
check_true("ANSI 被清除", "\x1b" not in clean)
check_true("进度条被丢掉", "45%" not in clean)
check_true("分隔线被丢掉", "-----" not in clean)
check_true("报错行保留", "ValueError: boom" in clean)
check_true("堆栈帧保留（不敢误删）", 'File "app.py", line 12' in clean)
check_true("下载噪音被丢掉", "Downloading" not in clean)
check_true("重复行被折叠", "重复 6 次" in clean or clean.count("重复的一行") <= 2,
           f"出现 {clean.count('重复的一行')} 次")
check_true("确实报告了丢弃行数", dropped > 0, f"dropped={dropped}")

print("=== 2) 触发口径：占用超阈值即压缩（条数没到）===")
_real_llm = CP._call_llm
CP._call_llm = lambda msgs: "（测试摘要）"
_old_budget = C.MAX_CONTEXT_CHARS
# [2026-10-16 用户决定·砍掉治理] CONTEXT_SUMMARY_RATIO 旋钮已删除 →
# 摘要触发比例现在是 compact.TRIGGER_RATIO（本地常量）。
_old_ratio = CP.TRIGGER_RATIO
_old_thr = C.COMPACT_THRESHOLD
C.MAX_CONTEXT_CHARS = 300          # 故意设小，让占用轻易越线
CP.TRIGGER_RATIO = 0.85
C.COMPACT_THRESHOLD = 30
CP.clear_pins()
try:
    hist = [{"role": "system", "content": "S"}]
    hist.append({"role": "user", "content": "帮我修一个 bug"})
    hist.append({"role": "assistant", "content": "结论：崩溃根因是空指针。"})
    hist.append({"role": "tool", "content": "x" * 400})
    hist.append({"role": "assistant", "content": "y" * 400})
    hist.append({"role": "user", "content": "继续"})
    hist.append({"role": "assistant", "content": "z" * 400})
    check_true("条数远没到阈值", len(hist) < C.COMPACT_THRESHOLD, f"len={len(hist)}")
    check_true("占用已越线", CX.total_chars(hist) >= C.MAX_CONTEXT_CHARS * 0.85,
               f"chars={CX.total_chars(hist)}")
    changed = CP.compact_history(hist)
    check("占用越线即压缩", changed, True)

    print("=== 3) pin：结论被钉住并重新注入 ===")
    check_true("pins 里有了结论", any("空指针" in p for p in CP.pins()),
               str(CP.pins())[:120])
    joined = "\n".join(str(m.get("content", "")) for m in hist)
    check_true("压缩后历史里有 [任务关键结论]", "[任务关键结论" in joined)
    check_true("结论正文还在", "空指针" in joined)

    print("=== 4) pins 扛住第二轮压缩 ===")
    # 再撑一轮：加长历史后强制再压一次
    hist.append({"role": "assistant", "content": "q" * 400})
    hist.append({"role": "user", "content": "再继续"})
    hist.append({"role": "assistant", "content": "w" * 400})
    CP.compact_history(hist, force=True)
    joined2 = "\n".join(str(m.get("content", "")) for m in hist)
    check_true("第二轮压缩后结论仍在", "空指针" in joined2)
finally:
    CP._call_llm = _real_llm
    C.MAX_CONTEXT_CHARS = _old_budget
    CP.TRIGGER_RATIO = _old_ratio
    C.COMPACT_THRESHOLD = _old_thr
    CP.clear_pins()

print("=== 5) 治理层已砍（不再有级别/开关）===")
# [2026-10-16 用户决定·砍掉治理] 这一段原来验「CONTEXT_MAX_LEVEL 封顶 + 
# CONTEXT_AUTO_SUMMARIZE 开关」——两个旋钮连同 _max_level() 一起删除了。
# 改为钉住**删除本身**，防止它悄悄回来：
check_true("_max_level 已删除", not hasattr(CX, "_max_level"))
check_true("config.CONTEXT_MAX_LEVEL 已删除", not hasattr(C, "CONTEXT_MAX_LEVEL"))
check_true("config.CONTEXT_AUTO_SUMMARIZE 已删除", not hasattr(C, "CONTEXT_AUTO_SUMMARIZE"))
check_true("compress 不再接受 level 参数",
           "level" not in CX.compress.__code__.co_varnames)

print("=== 6) 冷却判定 ===")
CX._LAST_SUMMARY_TS[0] = 0.0
check("久未摘要 -> 允许", CX._summary_cooldown_ok(), True)
CX.mark_summary_done()
check("刚摘要过 -> 冷却中", CX._summary_cooldown_ok(), False)

print("=== 7) 换会话要清掉钉子（_PINS 是进程级全局，否则跨任务泄漏）===")
# 由来：clear_pins() 的注释写着"换任务/新会话时用"，但全仓无人调用 ——
# 于是上个任务钉住的结论会以 [任务关键结论 · 禁止丢弃] 的身份注入**下一个任务**。
CP.clear_pins()
CP._PIN_SESSION["name"] = None
CP.add_pin("上一个任务的结论：不要删 X")
check("先有钉子", len(CP.pins()), 1)
check("同一会话不清（守卫返回 False）", CP.pins_session_guard("sess-A"), False)
check("钉子还在", len(CP.pins()), 1)
check("换会话 -> 清掉（返回 True）", CP.pins_session_guard("sess-B"), True)
check("钉子空了", CP.pins(), [])
check("再换回 A 也不会复活（内存里已清）",
      (CP.pins_session_guard("sess-A"), CP.pins()), (True, []))
check_true("会话名为空不抛", isinstance(CP.pins_session_guard(None), bool))

import io as _io7  # noqa: E402
import os as _os7  # noqa: E402
_H = _os7.path.join(_os7.path.dirname(_os7.path.abspath(__file__)), "..", "xlly_harness")
_t7 = _io7.open(_os7.path.join(_H, "agent", "loop.py"), encoding="utf-8",
                errors="replace").read()
# [2026-11-23 R143-S2 拆分] `pins_session_guard` 的调用随 `_prepare_turn`
# 下沉到 agent/turn_prep.py；扫描范围扩到 loop.py + turn_prep.py 的并集，
# 断言本身不动（与下面 /clear 拆到 cli/slash/*.py 的处理同一手法）。
_t7 += "\n" + _io7.open(_os7.path.join(_H, "agent", "turn_prep.py"),
                        encoding="utf-8", errors="replace").read()
check_true("run_agent 真的调了守卫（源码级，防被删）", "pins_session_guard" in _t7)
_t7b = _io7.open(_os7.path.join(_H, "cli", "slash_commands.py"), encoding="utf-8",
                 errors="replace").read()
# [2026-11-10 拆分] /clear 的实现移到 cli/slash/ops.py；扫描范围扩到
# slash_commands.py + cli/slash/*.py 的并集，断言本身不动。
_t7b_dir = _os7.path.join(_H, "cli", "slash")
if _os7.path.isdir(_t7b_dir):
    for _t7b_fn in sorted(_os7.listdir(_t7b_dir)):
        if _t7b_fn.endswith(".py"):
            _t7b += "\n" + _io7.open(_os7.path.join(_t7b_dir, _t7b_fn),
                                     encoding="utf-8", errors="replace").read()
check_true("/clear 真的清钉子（源码级，防被删）", "clear_pins" in _t7b)

if fails:
    print(f"\n失败 {len(fails)} 项：{fails}")
    sys.exit(1)
print("\ncompact/noise 测试全部通过")
