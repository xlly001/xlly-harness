# -*- coding: utf-8 -*-
"""工具超时口径：**每个工具可以有自己的上限**，且表必须与工具源码对得上。

[2026-10-16 新增] 由来（真缺陷）：agent 侧原来给**所有**工具套同一个全局
`config.TOOL_TIMEOUT`（生效 30 秒），而盘上几十个工具**内部**允许 120~1800 秒
（win_copy 1800 / win_defender 900 / win_clean 600 …）—— 它们经 agent 循环
**必然被判超时**（"装了用不了"）；而 Python 杀不掉线程，超时只是放弃等待，
任务仍在后台跑，模型收到的却是"失败"，很可能原样重发
（目录同步 / 全盘扫描这类操作于是**做两遍**）。

本用例钉三件事：
  1. 优先级：`@tool(timeout=)` 自申报 > 中心表 `_LONG_TOOL_TIMEOUTS` > 全局 `TOOL_TIMEOUT`；
  2. **表不许漂移**：表里每个工具必须真的注册着，且值 ≥ 该工具源码里 `timeout=` 的最大值；
  3. 超时回给模型的话必须带 `[超时]` 前缀（`registry.ERR_PREFIXES` / `result_ok` 依赖它），
     并明确"不要原样重发"、说明任务仍在后台跑。

运行：python tests/tool_timeout_test.py
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

os.environ["XLLY_DATA"] = os.path.join(ROOT, ".selftest", "tmp-tooltimeout")
from xlly_harness import config                      # noqa: E402
from xlly_harness.agent import parallel_tools as PT  # noqa: E402
from xlly_harness.tools import registry as REG        # noqa: E402
from xlly_harness.tools import timeout_policy as TP   # noqa: E402

FAILS = []
TOOLS_DIR = os.path.join(ROOT, "xlly_harness", "tools")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _load():
    try:
        from xlly_harness.tools import load_builtin
        load_builtin()
    except Exception as e:                                   # noqa: BLE001
        print("  （内置工具加载提示：%s）" % e)


#: 证据表：工具名 -> (源码文件, 该工具内部允许的秒数)。值取自各自实现里的 `timeout=`。
#: 这张表就是"为什么给这个工具配这么久"的台账，改坏了这里会红。
EVIDENCE = {
    "win_copy": ("win_sync.py", 1800),
    "win_defender": ("win_admin.py", 900),
    "win_pkg": ("win_admin.py", 600),
    "win_clean": ("win_clean.py", 600),
    "win_dup": ("win_search.py", 600),
    "win_zip": ("win_file.py", 600),
    "win_big": ("win_search.py", 300),
    "audio_transcribe": ("media.py", 300),
    "smb_get": ("pc_smb.py", 300),
    "smb_put": ("pc_smb.py", 300),
    "pc_upload": ("pc_link.py", 300),
    "pc_download": ("pc_link.py", 300),
    "android_dialog": ("android_more.py", 300),
    "pcrun_get": ("pc_bootstrap.py", 300),
    "pcrun_put": ("pc_bootstrap.py", 300),
    "pick_media": ("media_picker.py", 300),
    "pick_file": ("media_picker.py", 300),
    "adb_pull": ("device_link.py", 180),
    "adb_push": ("device_link.py", 180),
    "termux_backup": ("android_sys.py", 600),
}


def t1_priority():
    print("\n[T1] 优先级：自申报 > 中心表 > 全局默认")
    _load()
    # ① 自申报（@tool(timeout=) 会写到函数属性上）
    def _fake():
        return "ok"
    _fake._tool_timeout = 0.05
    REG.TOOL_MAP["__tt_self__"] = _fake
    try:
        check("自申报生效", PT._tool_timeout("__tt_self__") == 0.05,
              PT._tool_timeout("__tt_self__"))
    finally:
        REG.TOOL_MAP.pop("__tt_self__", None)

    # ② 中心表
    check("表里有 win_copy", "win_copy" in PT._LONG_TOOL_TIMEOUTS)
    check("表值生效", PT._tool_timeout("win_copy") == float(PT._LONG_TOOL_TIMEOUTS["win_copy"]),
          PT._tool_timeout("win_copy"))

    # ③ 都没声明 -> 回落全局
    def _plain():
        return "ok"
    REG.TOOL_MAP["__tt_plain__"] = _plain
    try:
        want = float(getattr(config, "TOOL_TIMEOUT", 30))
        check("未声明的工具回落到全局 TOOL_TIMEOUT", PT._tool_timeout("__tt_plain__") == want,
              (PT._tool_timeout("__tt_plain__"), want))
    finally:
        REG.TOOL_MAP.pop("__tt_plain__", None)

    # ④ 完全不存在的名字也要能拿到一个数（不许抛）
    check("不存在的工具名不抛", isinstance(PT._tool_timeout("__no_such_tool__"), float))

    # ⑤ [2026-11-10] 长跑表只有一份：agent 侧是 tools 事实源的别名，不是副本。
    # 防回归：将来谁再往 parallel_tools 里抄一份字面量，这条立刻红。
    check("长跑表单一事实源（agent 侧是别名）",
          PT._LONG_TOOL_TIMEOUTS is TP.LONG_TOOL_TIMEOUTS)


def t2_table_matches_source():
    print("\n[T2] 表 ↔ 工具源码：值必须 ≥ 内部 timeout，且工具真的注册着")
    _load()
    for name, (fname, internal) in sorted(EVIDENCE.items()):
        p = os.path.join(TOOLS_DIR, fname)
        if not os.path.exists(p):
            check("%s 的源码文件存在（%s）" % (name, fname), False, p)
            continue
        nums = [int(x) for x in re.findall(r"timeout=(\d+)",
                                           open(p, encoding="utf-8", errors="replace").read())]
        check("%-16s 源码里仍有 >=%ds 的内部超时" % (name, internal),
              any(n >= internal for n in nums), nums[:6])
        check("%-16s 已登记进长跑表" % name, name in PT._LONG_TOOL_TIMEOUTS)
        check("%-16s 表值 > 内部值（留余量）" % name,
              PT._LONG_TOOL_TIMEOUTS.get(name, 0) > internal,
              (PT._LONG_TOOL_TIMEOUTS.get(name), internal))
        check("%-16s 工具真的注册着（改名会红）" % name, name in REG.TOOL_MAP)


def t3_timeout_message():
    print("\n[T3] 超时回给模型的话：带 [超时] 前缀 + 明确「不要原样重发」")
    _load()
    def _slow():
        time.sleep(0.6)
        return "太晚了"
    _slow._tool_timeout = 0.05
    REG.TOOL_MAP["__tt_slow__"] = _slow
    _orig_exec = REG.execute
    REG.execute = lambda n, a: _slow()          # 绕过权限/参数闸门，只测超时路径
    try:
        res = PT._run_one({"id": "c1", "function": {"name": "__tt_slow__",
                                                    "arguments": "{}"}})
        body = str(res[3])
        check("结果是四元组且 id 对得上", isinstance(res, tuple) and res[0] == "c1", res[:2])
        check("带 [超时] 前缀（失败判定依赖它）", body.startswith("[超时]"), body[:40])
        check("写明工具名与上限", "__tt_slow__" in body and "0.05" in body, body[:80])
        check("说明任务仍在后台跑", "仍在后台运行" in body, body[:120])
        check("明确告诉模型不要原样重发", "不要原样重发" in body, body[:200])
        check("仍被判为失败（result_ok=False）", REG.result_ok(body) is False, body[:60])
    finally:
        REG.execute = _orig_exec
        REG.TOOL_MAP.pop("__tt_slow__", None)

    check("[超时] 仍在 registry.ERR_PREFIXES 里（不许动）",
          "[超时]" in getattr(REG, "ERR_PREFIXES", ()),
          getattr(REG, "ERR_PREFIXES", ()))


if __name__ == "__main__":
    t1_priority()
    t2_table_matches_source()
    t3_timeout_message()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("工具超时测试全部通过")
    sys.exit(0)
