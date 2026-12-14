# -*- coding: utf-8 -*-
"""文件写入原子性回归（[2026-10-10] 新增）。

修的是什么
----------
`tools/files.py` 的三条写入路径原本都是"直接往目标上写"：

    check_fresh(p)  ->  open(p, "r")  ->  open(p, "w") + write

两个真实风险，都不是理论问题：
  1. **TOCTOU**：三个独立系统调用之间没有锁，外部进程在窗口里改一下文件，
     改动就被**静默覆盖** —— 而那正是这条护栏本来要防的形态
     （窗口从"几十轮对话"缩到毫秒级，但没有消失）。
  2. **半截文件**：`open(p, "w")` 是**先截断再写**。写到一半断电/被杀，
     文件成半截，旧内容也回不来。

现在三条路径都走「同目录临时文件 + fsync + os.replace」原子落地，替换前复核
盘上签名（被外部改过就 abstain，而不是硬盖上去）。

全部在临时目录里跑，绝不碰项目文件。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

from xlly_harness import config  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.tools import files as F  # noqa: E402
from xlly_harness.tools import _file_reads as FR  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-50s %-14r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-50s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


WS = tempfile.mkdtemp(prefix="xlly_atomic_ws_")
STATE["cwd"] = WS
_CFG = {k: getattr(config, k) for k in
        ("FILES_FRESHNESS_GUARD", "FILES_DIFF_PREVIEW", "FILES_BACKUP")}
config.FILES_FRESHNESS_GUARD = True
config.FILES_DIFF_PREVIEW = False
config.FILES_BACKUP = False


def wf(name, text):
    p = os.path.join(WS, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return p


def rf(p):
    with open(p, encoding="utf-8", newline="") as f:
        return f.read()


def tmps():
    out = []
    for dp, _dn, fn in os.walk(WS):
        out += [os.path.join(dp, n) for n in fn if n.startswith(".tmp")]
    return out


try:
    # ── A. 正常路径 + 不留垃圾 ──────────────────────────────────
    print("\n[A] 原子落地：正常写 + 不残留临时文件")
    p1 = wf("a.txt", "old\n")
    F._read(p1)
    r1 = F._write(p1, "brand new content\n")
    check_true("写入成功", r1.startswith("已写入"), r1)
    check("内容正确", rf(p1), "brand new content\n")
    check("没有残留 .tmp-*", tmps(), [])
    check("换行未被改写（newline='' 语义）", rf(p1), "brand new content\n")

    # ── B. 半截风险：写失败时旧内容必须完好 ─────────────────────
    print("\n[B] 写失败时旧内容完好无损（旧实现会先截断）")
    p2 = wf("safe.txt", "ORIGINAL\n")
    ok2, why2 = F._atomic_write(p2, "\udcff")     # 孤立代理项，UTF-8 编不出来
    check("失败被如实返回（不是静默成功）", ok2, False)
    check("旧内容完好（没被截断）", rf(p2), "ORIGINAL\n")
    check("失败后不留临时文件", tmps(), [])

    # ── C. TOCTOU：替换前被外部改动 -> abstain ──────────────────
    print("\n[C] 替换前被外部改动 -> abstain，不硬盖")
    p3 = wf("race.txt", "v1\n")
    exp = FR._stat_sig(p3)
    wf("race.txt", "EXTERNAL EDIT\n")             # 模拟窗口内被别人改
    ok3, why3 = F._atomic_write(p3, "agent 的内容\n", expect_stat=exp)
    check("abstain（返回失败）", ok3, False)
    check_true("给出了可读原因", "外部改动" in why3, why3)
    check("外部改动完好保留", rf(p3), "EXTERNAL EDIT\n")

    # 签名一致时正常放行（证明不是"永远 abstain"）
    exp2 = FR._stat_sig(p3)
    ok3b, _ = F._atomic_write(p3, "现在可以写了\n", expect_stat=exp2)
    check("签名一致时正常放行", ok3b, True)
    check("放行后内容正确", rf(p3), "现在可以写了\n")

    # ── D. 权限位：POSIX 上不得丢可执行位 ───────────────────────
    print("\n[D] 权限保留（Windows 不支持 POSIX 权限位，跳过）")
    p4 = wf("x.sh", "#!/bin/sh\necho hi\n")
    if os.name == "posix":
        os.chmod(p4, 0o755)
        F._read(p4)
        F._write(p4, "#!/bin/sh\necho bye\n")
        check_true("可执行位保留", bool(os.stat(p4).st_mode & 0o111),
                   oct(os.stat(p4).st_mode))
    else:
        print("  [--] Windows：os.chmod 只能表达只读位，不做断言")

    # ── E. 三条路径都原子化 ─────────────────────────────────────
    print("\n[E] write / append / edit 三条路径都走原子落地")
    pe = wf("e.txt", "aaa\nbbb\n")
    F._read(pe)
    check_true("edit 成功", F._edit(pe, "bbb", "ccc").startswith("已替换"))
    check("edit 结果正确", rf(pe), "aaa\nccc\n")

    pa = wf("app.txt", "line1\n")
    F._read(pa)
    check_true("append 成功", F._append(pa, "line2\n").startswith("已追加"))
    check("append 结果正确", rf(pa), "line1\nline2\n")

    # 三条路径跑完后仍无临时文件残留
    check("三条路径跑完仍无 .tmp 残留", tmps(), [])

    # ── F. 源码级：不许再出现直接 open(p,"w") 的写入 ────────────
    print("\n[F] 源码级：三条写入路径不得绕过原子写")
    import inspect
    src = inspect.getsource(F)
    check_true("_write 走 _atomic_write", "_atomic_write(p, content" in src)
    check_true("_edit 走 _atomic_write", "_atomic_write(p, newc" in src)
    check_true("_append 走 _atomic_write", "_atomic_write(p, _cur +" in src)

    # ── G. 全项目写盘普查（[2026-10-13] 审计发现后的守门）──────────
    # 为什么需要它：项目自己立了"原子写"的规矩，但只落实了一部分 ——
    # 学习库(lessons.json) / 技能库(SKILL.md) / 规则库(triggers.json) /
    # 工作流(workflows.json) / 嵌入缓存 原来都是 `open(path,"w")` 直接截断重写，
    # 写一半中断就成半截文件，下次读到"空库"，再被一次 add 覆盖掉全部。
    # 上面 F 段只扫 tools/files.py 一个模块，**扫不到这些**。
    # 这里用 ast 过一遍：这些"数据真源"里不许再出现裸 open(...,"w"/"a")——
    # 临时文件（tmp/mkstemp 拿到的 fd）不算违规。
    print("\n[G] 全项目写盘普查：数据真源不得裸 open(...,\"w\")")
    import ast as _ast

    _STORES = [
        "xlly_harness/growth/reflector.py",
        "xlly_harness/skills/store.py",
        "xlly_harness/events/store.py",
        "xlly_harness/workflow/store.py",
        "xlly_harness/llm/embeddings.py",
        "xlly_harness/utils/io.py",
        "xlly_harness/storage/tasks.py",
        "xlly_harness/storage/token_stats.py",
    ]

    def _raw_write_opens(path):
        """返回 [(行号, 模式)]：文件里直接对"非临时路径"开的写句柄。"""
        out = []
        try:
            tree = _ast.parse(open(path, encoding="utf-8").read())
        except Exception as e:                                  # noqa: BLE001
            return [(-1, "解析失败: %s" % e)]
        for node in _ast.walk(tree):
            if not (isinstance(node, _ast.Call)
                    and isinstance(node.func, _ast.Name)
                    and node.func.id == "open"):
                continue
            args = node.args
            if len(args) < 2:
                continue
            mode = args[1].value if isinstance(args[1], _ast.Constant) else ""
            if not isinstance(mode, str) or not mode:
                continue
            if "w" not in mode and "a" not in mode:
                continue
            if "+" in mode:            # r+ 之类不属于"截断重写"
                continue
            # 临时路径豁免：名字里带 tmp / 以 "." 开头的隐藏临时名
            src_arg = _ast.unparse(args[0]) if hasattr(_ast, "unparse") else ""
            if "tmp" in src_arg.lower() or "mkstemp" in src_arg:
                continue
            out.append((getattr(node, "lineno", -1), mode))
        return out

    for rel in _STORES:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            continue
        bad = _raw_write_opens(p)
        check_true("%s 无裸写盘" % rel, not bad, str(bad[:3]))

finally:
    for k, v in _CFG.items():
        setattr(config, k, v)
    STATE["cwd"] = os.getcwd()

print("\n" + "=" * 46)
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails[:8])))
    sys.exit(1)
print("文件写入原子性测试全部通过")
sys.exit(0)
