# -*- coding: utf-8 -*-
"""记忆检索「低相关近邻过滤」的单元回归（2026-11-03 评测驱动优化）。

背景：`layers.recall` 的关键词 LIKE 会把"值里顺带提到"的条目也带出来；
`_filter_low_relevance` 在 longterm 打分正常（>=2 条带分候选）时，把分数
明显偏低（< 最高分 × 0.2）的近邻丢掉，提升 precision 而不伤 recall。

本测试直接喂构造候选（不碰数据库、不依赖打分细节），钉住四条规则：
  · 空输入原样返回；
  · 只有 1 条带分候选 → 不过滤（老数据安全）；
  · >=2 条带分候选 → 极低分近邻被丢、第一名保留；
  · 同分候选全部保留（不误伤并列）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.memory.layers import _filter_low_relevance  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _c(score, key="k", prio=0):
    return ("scope", key, "v", float(score), prio)


def main():
    print("[*] 低相关近邻过滤（离线）")
    check("空输入返回空", _filter_low_relevance([]) == [])
    one = [_c(0.5)]
    check("单条候选原样保留", _filter_low_relevance(one) == one)

    # 1 条带分 + 关键词-only（score=0）：老数据可能没镜像，不能一刀切
    legacy = [_c(1.0, "a"), _c(0.0, "b")]
    check("只有 1 条带分时不过滤（保留关键词-only）",
          _filter_low_relevance(legacy) == legacy, legacy)

    # >=2 条带分：极低分近邻（< 20%）被丢，第一名保留
    mixed = [_c(3.24, "good"), _c(2.1, "mid"), _c(0.465, "noise"), _c(0.0, "kw")]
    got = _filter_low_relevance(mixed)
    names = [c[1] for c in got]
    check("极低分近邻被丢", "noise" not in names and "kw" not in names, names)
    check("第一名与中分保留", names == ["good", "mid"], names)

    # 同分并列全部保留
    ties = [_c(1.0, "a"), _c(1.0, "b"), _c(0.9, "c")]
    check("同分/接近分全部保留",
          [c[1] for c in _filter_low_relevance(ties)] == ["a", "b", "c"])

    # 边界：恰好 20% 不丢（只有 < 才丢）
    edge = [_c(1.0, "top"), _c(0.2, "edge")]
    check("恰好 20% 保留", [c[1] for c in _filter_low_relevance(edge)]
          == ["top", "edge"])

    # 全部 0 分（无打分）原样返回
    zeros = [_c(0.0, "a"), _c(0.0, "b")]
    check("全 0 分原样返回", _filter_low_relevance(zeros) == zeros)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("低相关近邻过滤测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
