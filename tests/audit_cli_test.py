# -*- coding: utf-8 -*-
"""CLI `/audit` 的接线测试：把自建审计从"只有开发者会跑的脚本"变成命令。

由来：这一路做的几件审计（孤儿符号 / 工具 schema↔实现 / 配置双向核对 / 失败路径 /
便携路径）一直躺在 `scripts/*_audit.py` 里 —— 又是一次"有实现没入口"。
本用例钉住：命令能跑、能筛、找不到要如实说、在 help 里、而且**只读**（不写数据）。
运行：python tests/audit_cli_test.py
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-auditcli-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import slash_commands as SC     # noqa: E402

FAILS = []
_NO_MATCH = "绝不可能存在的名字xyz"


def check(name, cond, detail=""):
    msg = (("  [ok] " if cond else "  [!!] ") + name
           + ("  " + str(detail) if detail else ""))
    # [2026-11-03] GBK 控制台打印 ✓ 会抛 UnicodeEncodeError，把「断言失败」
    # 变成「测试自己崩了」—— 失败详情必须永远打得出来。
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"))
    if not cond:
        FAILS.append(name)


def _snapshot(root):
    out = {}
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            p = os.path.join(dp, f)
            try:
                st = os.stat(p)
                out[p] = (st.st_size, int(st.st_mtime))
            except OSError:
                out[p] = (-1, -1)
    return out


def main():
    print("[T1] /audit 能跑：逐项 + 汇总（只读快照夹住这一次全量扫描）")
    # [2026-11-08 修·rc124] 旧版 T1/T2/T3/T5 **各跑一次全量** `/audit`：
    # 实测一次全量 ≈ 60s（config_consumer 25s + 限定名 15s + 便携 13s + 孤儿 5s），
    # 四次 ≈ 255s；冷盘（无 pyc）实测 535s，再叠上并行/杀毒就顶破 600s 被杀 → rc124。
    # 其中 T2/T3 两次是纯浪费：筛选词当时根本没传给 `audit_all`（惰性扫描只做了
    # 一半，见 `scripts/audit_all.py` 的 `_NAMES_*` 注释）；T5 的第二次全量也是浪费 ——
    # 要验的是**这批扫描器**写不写盘，夹一次快照就够，跑两遍并不会多验出什么。
    # 现在：一次廉价热身（筛不到 → 惰性扫描，毫秒级）+ 一次全量（夹住前后快照）。
    SC.run_command_capture(None, "/audit " + _NO_MATCH)   # 热身：让 CLI 侧把数据根建好
    before = _snapshot(_TMP)
    out1 = SC.run_command_capture(None, "/audit")
    after = _snapshot(_TMP)
    check("输出里有多个审计项", out1.count("基线") >= 8, out1.count("基线"))
    check("有汇总行（全绿说「全部在基线内」，超线时列名字）",
          ("全部在基线内" in out1) or ("超线" in out1), out1.strip()[-120:])
    check("打印了绿色通过标记", "✓" in out1, "")

    print("\n[T2] /audit <名字>：按名字筛")
    out2 = SC.run_command_capture(None, "/audit 工具 schema")
    check("只留匹配项", "工具 schema" in out2, out2.strip()[:120])
    check("不匹配的没出现", "孤儿·死码" not in out2, out2.strip()[:120])

    print("\n[T3] 筛不到要如实说")
    out3 = SC.run_command_capture(None, "/audit " + _NO_MATCH)
    check("如实说没有", "没有名字含" in out3, out3.strip()[:120])

    print("\n[T4] 命令要能被发现")
    from xlly_harness.cli import completion as CP
    check("/audit 在补全清单里", "/audit" in CP.commands(),
          [c for c in CP.commands() if "audit" in c])

    print("\n[T5] 只读自检：T1 那次全量扫描不许改动数据根里的任何文件")
    # 两张快照在 T1 前后拍好（夹住的就是那次全量扫描），这里只做对比 ——
    # 不再为它多跑一遍全量，覆盖的仍是**同一批扫描器**的写盘行为。
    added = sorted(set(after) - set(before))
    changed = sorted(k for k in before if k in after and before[k] != after[k])
    check("没有新增文件", not added, added[:3])
    check("没有文件被改写", not changed, changed[:3])

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("审计 CLI 测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
