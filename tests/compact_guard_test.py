# -*- coding: utf-8 -*-
"""压缩事实守卫（2026-11-03）回归：摘要丢路径/异常类名时补回，不静默丢。

口径
----
· `compact_guard.extract_facts`：从旧段抽「文件路径 / 异常类名」事实
  （去重、限量；普通单词不当文件）；
· `verify`：归一化（斜杠/大小写）比对摘要是否保留事实；
· `compensate`：把丢失事实以「[压缩保留事实 · 自动补回]」追加进摘要；
· `compact_history` 接线：模型摘要漏事实 → 摘要带补回块；全保留 → 不加块；
  守卫本身异常时压缩仍成功（旁路失败不影响主流程）。

纯离线：monkeypatch `_call_llm`，不联网。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-cguard-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import compact as C  # noqa: E402
from xlly_harness.agent import compact_guard as G  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


MSGS = [
    {"role": "user", "content": "修一下 xlly_harness/agent/loop.py 的报错，"
                                "不要动 tests/ 下的文件"},
    {"role": "assistant", "content": "跑测试报 ValueError: bad state，"
                                     "根因在 agent/context.py 的预算计算"},
    {"role": "tool", "content": "Traceback (most recent call last):\n"
                                "TimeoutError: 命令超时"},
]


# ── 1. 事实抽取 ──────────────────────────────────────
def t1_extract():
    print("[1] extract_facts：路径 / 异常类名；去重、限量、普通词不算")
    facts = G.extract_facts(MSGS)
    kinds = {f["kind"] for f in facts}
    check("抽到 path 与 error 两类", kinds == {"path", "error"}, kinds)
    texts = [f["text"] for f in facts]
    check("包含 loop.py 路径", any("loop.py" in t for t in texts), texts)
    check("包含 context.py 路径", any("context.py" in t for t in texts), texts)
    check("包含 ValueError", "ValueError" in [t.split(":")[0] for t in texts]
          or "ValueError" in texts, texts)
    check("包含 TimeoutError", "TimeoutError" in texts, texts)
    check("普通单词不当文件（不要 tests 目录名）",
          not any(t.strip().lower() == "tests" for t in texts), texts)
    check("去重生效", len(texts) == len(set(texts)), texts)
    check("有上限", len(G.extract_facts([{"role": "user",
                                          "content": "a.py b.py " * 500}])) <= 40)
    check("空输入返回空", G.extract_facts([]) == [])


# ── 2. 比对与补回 ────────────────────────────────────
def t2_verify_compensate():
    print("[2] verify / compensate：归一化比对、补回块")
    facts = G.extract_facts(MSGS)
    good = "改了 xlly_harness\\agent\\loop.py，ValueError 已修复（TimeoutError 忽略）"
    v = G.verify(good, facts)
    check("摘要保留路径（斜杠归一化）",
          any("loop.py" in f["text"] for f in v["kept"]), v)
    check("摘要保留异常类名",
          any(f["text"] == "ValueError" for f in v["kept"]), v)
    bad = "修了一些代码，测试通过"
    v2 = G.verify(bad, facts)
    check("缺失事实进 lost", len(v2["lost"]) >= 2, v2["lost"])
    text, n = G.compensate(bad, v2["lost"])
    check("补回块标记正确", "[压缩保留事实 · 自动补回]" in text, text)
    check("补回数量与实际丢失一致", n == len(v2["lost"]), (n, len(v2["lost"])))
    check("补回内容含路径", "loop.py" in text, text)
    empty, n0 = G.compensate(bad, [])
    check("无丢失时不改摘要", empty == bad and n0 == 0)


# ── 3. compact_history 接线 ──────────────────────────
def _history():
    sys_msg = {"role": "system", "content": "你是助手"}
    old = [
        {"role": "user", "content": "修 xlly_harness/agent/loop.py 的报错，不要动 tests"},
        {"role": "assistant", "content": "报 ValueError，根因在 context.py"},
        {"role": "tool", "content": "TimeoutError: 超时"},
    ]
    recent = [
        {"role": "user", "content": "继续"},
        {"role": "assistant", "content": "好"},
    ]
    return [sys_msg] + old + recent


def t3_wiring():
    print("[3] compact_history：漏事实 -> 补回；全保留 -> 不加块")
    orig_llm = C._call_llm
    orig_replay = C._replay_enabled
    C._replay_enabled = lambda: False
    try:
        # 摘要漏了路径/异常
        C._call_llm = lambda messages, tools=None: "完成了一些修改，测试通过"
        C.clear_pins()
        h = _history()
        ok = C.compact_history(h, force=True)
        blob = "\n".join(str(m.get("content") or "") for m in h)
        check("压缩成功", ok is True, ok)
        check("补回块出现", "[压缩保留事实 · 自动补回]" in blob, blob[:400])
        check("补回了 loop.py", "loop.py" in blob, blob[:400])

        # 摘要完整保留
        C._call_llm = (lambda messages, tools=None:
                       "改了 xlly_harness/agent/loop.py；ValueError 已修复；"
                       "TimeoutError 忽略")
        C.clear_pins()
        h2 = _history()
        C.compact_history(h2, force=True)
        blob2 = "\n".join(str(m.get("content") or "") for m in h2)
        check("事实齐全时不加补回块",
              "[压缩保留事实 · 自动补回]" not in blob2, blob2[:300])
    finally:
        C._call_llm = orig_llm
        C._replay_enabled = orig_replay
        C.clear_pins()


# ── 4. 守卫异常不拖垮压缩 ────────────────────────────
def t4_fail_open():
    print("[4] 守卫异常时压缩仍成功（旁路失败不影响主流程）")
    orig_llm = C._call_llm
    orig_replay = C._replay_enabled
    orig_extract = G.extract_facts
    C._replay_enabled = lambda: False
    C._call_llm = lambda messages, tools=None: "摘要"
    G.extract_facts = lambda messages: (_ for _ in ()).throw(
        RuntimeError("守卫坏"))
    try:
        h = _history()
        ok = C.compact_history(h, force=True)
        check("压缩仍返回 True", ok is True, ok)
        check("摘要仍写入", "[历史对话摘要]" in
              "\n".join(str(m.get("content") or "") for m in h))
    finally:
        C._call_llm = orig_llm
        C._replay_enabled = orig_replay
        G.extract_facts = orig_extract
        C.clear_pins()


def main():
    print("[*] 压缩事实守卫（离线）")
    t1_extract()
    t2_verify_compensate()
    t3_wiring()
    t4_fail_open()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("压缩事实守卫测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
