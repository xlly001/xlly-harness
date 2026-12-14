"""L3 回归：截断语义单源断言。

盘点的结论是「四套截断，两套在跑」：T1 管整轮字节总量（turn_budget），
T2 管进历史的那一份（turn_io::_for_history）。本测试把「谁才是主链」钉住：

  · 主链 `agent/loop.py` 必须只走 `_for_history`，不得 import 未接线实现；
  · `HISTORY_TOOL_CHARS` 的读取点全包唯一（多一处就是第二本账）；
  · 两份口径文档必须写清单位（字符 / 字节）与「未接线」现状；
  · 双向注入：往 loop 里塞 `from . import context_budget` → 必须红。

[S1 2026-11-15] T4（`core/output_truncator`）已接成 T2 的内部切分器，
不再算孤儿；剩下 `agent/context_budget.py` / `tools/output_trim.py` 两套
仍未接线，注入判据对它们继续有效。
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.agent import turn_io as T                       # noqa: E402
from xlly_harness.tools import output_trim as OT                  # noqa: E402

#: 主链绝不该 import 的截断实现（仍未接线，见 orphan_modules_test.py）。
FORBIDDEN_IN_LOOP = ("context_budget", "output_trim", "output_truncator")

#: 允许读 `config.HISTORY_TOOL_CHARS` 的文件（唯一）。
HISTORY_READER = "xlly_harness/agent/turn_io.py"


def _read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8",
              errors="replace") as f:
        return f.read()


def audit(loop_src, readers):
    """纯函数版判据：返回违规清单（注入数据即可验红）。"""
    errs = []
    if not re.search(r"\b_for_history\s*\(", loop_src):
        errs.append("主链没有经 _for_history 收紧工具结果")
    for name in FORBIDDEN_IN_LOOP:
        if re.search(r"^\s*(?:from|import)\b[^\n]*\b" + name + r"\b",
                     loop_src, re.M):
            errs.append("主链 import 了未接线的截断实现：%s" % name)
    if list(readers) != [HISTORY_READER]:
        errs.append("HISTORY_TOOL_CHARS 的读取点不唯一：%r" % (list(readers),))
    return errs


def _history_readers():
    """扫包内所有「真正读取 HISTORY_TOOL_CHARS」的文件。"""
    out = []
    pkg = os.path.join(ROOT, "xlly_harness")
    for dirpath, dirnames, filenames in os.walk(pkg):
        dirnames[:] = [d for d in dirnames
                       if d not in {"__pycache__", "i18n_data"}]
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
            if rel in ("xlly_harness/config.py", "xlly_harness/config_data.py"):
                continue          # 定义处与默认值表不算「读取点」
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                src = f.read()
            if re.search(r'getattr\([^\n]*"HISTORY_TOOL_CHARS"', src):
                out.append(rel)
    return out


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        check.fails += 1


check.fails = 0


def t_static_single_source():
    print("\n[1] 静态：主链只走 T2，读取点唯一")
    errs = audit(_read("xlly_harness/agent/loop.py"), _history_readers())
    check("无违规", not errs, errs)


def t_injection_red():
    print("\n[2] 双向注入：两种退化都必须红")
    good = _read("xlly_harness/agent/loop.py")
    import_ctx = good.replace("from .turn_io import (", 
                              "from . import context_budget\nfrom .turn_io import (", 1)
    if import_ctx == good:
        import_ctx = good + "\nfrom . import context_budget\n"
    check("注入 context_budget import → 红",
          any("context_budget" in e for e in
              audit(import_ctx, [HISTORY_READER])),
          audit(import_ctx, [HISTORY_READER]))

    check("伪造第二个读取点 → 红",
          any("不唯一" in e for e in
              audit(good, [HISTORY_READER, "xlly_harness/agent/other.py"])),
          audit(good, [HISTORY_READER, "xlly_harness/agent/other.py"]))

    no_hist = good.replace("_for_history(name, result)", "result")
    check("去掉 _for_history 调用 → 红",
          any("没有经 _for_history" in e for e in
              audit(no_hist, [HISTORY_READER])),
          audit(no_hist, [HISTORY_READER]))


def t_docs_contract():
    print("\n[3] 文档口径：单位与「未接线」必须写在 docstring 里")
    hist = T._for_history.__doc__ or ""
    trim = OT.resolve_threshold.__doc__ or ""
    check("_for_history 写明「字符」", "字符" in hist, hist[:60])
    check("_for_history 写明「唯一」", "唯一" in hist, hist[:60])
    check("_for_history 写明默认 2000", "2000" in hist, hist[:60])
    check("resolve_threshold 写明「字节」", "字节" in trim, trim[:60])
    check("resolve_threshold 写明「未接线」", "未接线" in trim, trim[:60])
    check("resolve_threshold 写明不可换算", "不可换算" in trim, trim[:60])


def t_behaviour_unchanged():
    print("\n[4] 行为：字符口径 + 默认 2000（短结果原样、长结果截断）")
    short = "字" * 1200
    check("1200 字符原样返回", T._for_history("probe_short", short) == short)
    long_text = "字" * 3000
    got = T._for_history("probe_long", long_text)
    check("3000 字符被切（长度小于原文）", len(got) < len(long_text), len(got))
    check("切后仍带省略提示", "省略" in got, got[:80])
    # [2026-11-15 S1] 头尾比例沿用 T2 的 1400:400，但省略标记现在**计入**
    # 2000 的预算，所以头尾各少十来个字符。断言从「恰好 1400」的实现细节
    # 换成契约：上下界 + 省略量可复算。
    check("头部仍是长头（>1000 字符）", got.startswith("字" * 1000), got[:40])
    check("尾部仍是长尾（>300 字符）",
          got.rstrip().endswith("字" * 300), got[-40:])
    check("结果总长不超过 2000（标记计入预算）", len(got) <= 2000, len(got))
    m = re.search(r"省略\s*(\d+)\s*字符", got)
    omitted = int(m.group(1)) if m else -1
    kept = len(long_text) - omitted
    check("省略量可复算：保留量落在 1700~1900",
          1700 <= kept <= 1900, (omitted, kept))
    # 标记独占一行：result = 头 + "\n" + 标记 + "\n" + 尾，所以头尾长度可
    # 直接从结果里量出来，不靠反推预算。注意标记正文本身含「字」字，
    # 不能用 count("字") 代表保留量。
    parts = got.split("\n")
    head_len, tail_len = len(parts[0]), len(parts[-1])
    check("头长 + 尾长 + 省略量 = 原文长度",
          head_len + tail_len + omitted == len(long_text),
          (head_len, tail_len, omitted))


def t_no_disk_memory_copy():
    print("\n[5] S1 口径：不落盘 + 会话内存副本")
    import xlly_harness.agent.full_output_store as F
    F.clear()
    long_text = "字" * 3000
    orig = T._long_output_path
    T._long_output_path = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("history 截断又写了盘"))
    try:
        got = T._for_history("probe_nodisk", long_text)
        check("没有调用落盘路径", True)
    except AssertionError:
        check("没有调用落盘路径", False)
        got = ""
    finally:
        T._long_output_path = orig
    check("结果里不再有文件指针", "完整输出：" not in got, got[-60:])
    check("全文副本进了内存表（不截断）", F.latest("probe_nodisk") == long_text,
          len(F.latest("probe_nodisk")))
    check("内存表上限是 20 条 × 20000 字符",
          F.caps() == {"entries": 20, "chars": 20000}, F.caps())
    F.clear()


def t_legacy_rollback():
    print("\n[6] 回滚开关：旧实现原样保留（落盘 + 路径指针 + 1400 头）")
    import tempfile
    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "legacy.txt")
    orig = T._long_output_path
    T._long_output_path = lambda *a, **k: p
    try:
        got = T._for_history_legacy("probe_legacy", "字" * 3000, 2000)
        check("旧实现仍给路径指针", "完整输出：" in got and p in got, got[-90:])
        check("旧实现仍落盘", os.path.exists(p))
        check("旧实现头仍是 1400", got.startswith("字" * 1400), got[:20])
        check("旧实现尾仍是 400", got.endswith("字" * 400), got[-20:])
    finally:
        T._long_output_path = orig


if __name__ == "__main__":
    t_static_single_source()
    t_injection_red()
    t_docs_contract()
    t_behaviour_unchanged()
    t_no_disk_memory_copy()
    t_legacy_rollback()
    print()
    if check.fails:
        print("失败 %d 项" % check.fails)
        sys.exit(1)
    print("截断单源断言通过：主链唯一入口、口径文档、字符行为未变")
