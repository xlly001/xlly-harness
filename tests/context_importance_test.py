# -*- coding: utf-8 -*-
"""P1 上下文语义治理：结论行不被字符阈值折掉。

背景（《Agent 能力开发计划 2026-10-31》P1）：
`clean()` / `_squeeze_old_tools()` 原先只按字符数折叠，一条 5000 字符的工具
输出里唯一的根因句会随中部一起被折掉。本套件钉住三件事：
  1. `importance()` 0~3 的规则打分；
  2. 长工具输出折叠后，中部结论行仍在，且标记写明保留了哪些行；
  3. 噪声输出照旧能折（不因为"保护"而完全不省）。

全程离线、不调模型；`fold_tool_text` / `clean` / `_squeeze_old_tools` 都是纯规则。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import compact as CP  # noqa: E402
from xlly_harness.agent import context as C  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _long_text(conclusions=True, pointer=False):
    """造一条 ~3000 字符的工具输出：头 1200 / 中部日志 / 尾 500。"""
    mid = "过程日志 123\n" * 120
    if conclusions:
        mid += "根因：配置缺失\n已修复：补默认值\n"
    if pointer:
        mid += "完整输出：/tmp/xlly_full.txt\n"
    mid += "噪声日志\n" * 50
    return "H" * 1200 + mid + "T" * 500


# ══════════════════════════════════════════════════════
def t1_importance():
    print("\n[T1] importance：角色 + 结论词 + 路径 + 数字 + 重工具名（0~3）")
    conclusion = {"role": "assistant",
                  "content": "根因是 config.py 缺少 retries，已修复 3 处"}
    check("结论句 + 路径 + 数字 -> 3", C.importance(conclusion) == 3,
          C.importance(conclusion))
    noise = {"role": "tool", "content": "step 1\nstep 2\n处理 10 条记录"}
    check("纯日志（只有数字）-> 1", C.importance(noise) == 1,
          C.importance(noise))
    plain = {"role": "user", "content": "帮我看看这个文件"}
    check("普通用户消息 -> 1", C.importance(plain) == 1, C.importance(plain))
    heavy = {"role": "assistant", "tool_calls": [
        {"id": "1", "function": {"name": "write_file", "arguments": "{}"}}]}
    check("重工具调用 -> 1", C.importance(heavy) == 1, C.importance(heavy))
    check("非 dict -> 0", C.importance("不是消息") == 0)
    check("上限封顶 3", C.importance(
        {"role": "assistant",
         "content": "根因 root.py:42 已修复 3 处必须注意"}) == 3)
    check("结论词表与 compact 同源",
          tuple(C.conclusion_hints()) == tuple(CP._PIN_HINTS),
          (C.conclusion_hints(), CP._PIN_HINTS))


# ══════════════════════════════════════════════════════
def t2_fold():
    print("\n[T2] fold_tool_text：结论行保命 + 标记写明 + 噪声照旧折")
    text = _long_text(conclusions=True, pointer=True)
    kept, pins = C.fold_tool_text(text)
    check("长输出被折叠", len(kept) < len(text), (len(text), len(kept)))
    check("保留 2 条结论行", pins == 2, pins)
    check("根因行仍在", "根因：配置缺失" in kept)
    check("已修复行仍在", "已修复：补默认值" in kept)
    check("标记写明保留了什么",
          "已保留结论行" in kept and "根因：配置缺失" in kept)
    check("取回指针没丢", "完整输出：/tmp/xlly_full.txt" in kept)
    check("标记仍是可识别的省略说明", "中间省略" in kept)
    check("折叠确实省字符", len(text) - len(kept) > 500, len(text) - len(kept))

    noise = _long_text(conclusions=False, pointer=False)
    k2, p2 = C.fold_tool_text(noise)
    check("无结论的噪声输出照旧折叠", len(k2) < len(noise), (len(noise), len(k2)))
    check("无结论时不写保留行", p2 == 0 and "已保留结论行" not in k2, p2)

    short = "短输出，不该动"
    k3, p3 = C.fold_tool_text(short)
    check("短文本原样返回", k3 == short and p3 == 0)


# ══════════════════════════════════════════════════════
def t3_clean():
    print("\n[T3] clean：结论在中部时不被折掉，且统计可观察")
    h = [{"role": "system", "content": "sys"},
         {"role": "tool", "content": _long_text(conclusions=True)},
         {"role": "user", "content": "继续"}]
    st = C.clean(h, protect_recent=0, big_limit=2000)
    check("发生了折叠", st["folded"] == 1, st)
    check("统计记录保留结论条数", st["pinned"] == 2, st)
    check("历史仍是 3 条（只折叠不删）", len(h) == 3, len(h))
    body = h[1]["content"]
    check("根因行没被折掉", "根因：配置缺失" in body)
    check("已修复行没被折掉", "已修复：补默认值" in body)
    check("字符确实下降", st["saved_chars"] > 0, st["saved_chars"])
    check("折叠没有触碰压缩冷却时间",
          C._LAST_AUTO_COMPACT_TS == 0.0, C._LAST_AUTO_COMPACT_TS)


# ══════════════════════════════════════════════════════
def t4_squeeze():
    print("\n[T4] _squeeze_old_tools：压成一行前先留住结论")
    text = _long_text(conclusions=True)
    h = [{"role": "system", "content": "sys"},
         {"role": "tool", "content": text},
         {"role": "user", "content": "继续"}]
    st = C._squeeze_old_tools(h, protect_recent=0)
    body = h[1]["content"]
    check("旧工具结果被压缩", st["squeezed"] == 1, st)
    check("统计记录保留结论条数", st["pinned"] == 2, st)
    check("根因行仍在", "根因：配置缺失" in body, body[:200])
    check("已修复行仍在", "已修复：补默认值" in body)
    check("标记写明保留了几条", "保留结论 2 条" in body)
    check("压缩后比原文短", len(body) < len(text), (len(body), len(text)))

    noise = [{"role": "system", "content": "sys"},
             {"role": "tool", "content": _long_text(conclusions=False)},
             {"role": "user", "content": "继续"}]
    st2 = C._squeeze_old_tools(noise, protect_recent=0)
    check("噪声输出无保留行", st2["pinned"] == 0
          and "保留结论" not in noise[1]["content"], st2["pinned"])


# ══════════════════════════════════════════════════════
def t5_large_session():
    print("\n[T5] 大会话：字符再降 ≥ 15%，且每一条结论都还在")
    h = [{"role": "system", "content": "sys"}]
    for i in range(10):
        base = _long_text(conclusions=False)
        # 结论故意放在第 1200 字符之后（旧逻辑的"头"之外、会被折进中部）
        h.append({"role": "tool",
                  "content": base[:1200] + "根因：第 %d 条配置缺失\n" % (i + 1)
                             + base[1200:]})
    h.append({"role": "user", "content": "继续"})
    before = C.total_chars(h)
    st = C.clean(h, protect_recent=0, big_limit=2000)
    after = C.total_chars(h)
    saved_ratio = (before - after) / float(before or 1)
    check("字符下降 ≥ 15%", saved_ratio >= 0.15,
          "%.1f%%" % (saved_ratio * 100))
    check("10 条中部的结论全部保留",
          all(("根因：第 %d 条配置缺失" % (i + 1)) in h[i + 1]["content"]
              for i in range(10)))
    check("10 条都记入保留统计", st["pinned"] == 10, st["pinned"])
    check("折叠条数与预期一致", st["folded"] == 10, st["folded"])


if __name__ == "__main__":
    t1_importance()
    t2_fold()
    t3_clean()
    t4_squeeze()
    t5_large_session()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("P1 上下文重要度测试全部通过（离线、纯规则）")
    sys.exit(0)
