# -*- coding: utf-8 -*-
"""记忆检索质量（2026-11-03）的离线回归。

口径
----
· `layers.recall` 现在合并 longterm 打分（IDF × 时间衰减 × 访问加成 × 权重）：
  · longterm 独有条目也能被 recall 搜到（以前 remember 镜像后反而搜不到）；
  · 同一 query 下越相关/越新的越前，层"具体优先"只做并列时的次序；
  · 同一 key 不重复返回。
· `recall_semantic` 按四层 scope 全搜（不再是「当前会话 + global」）。

纯离线：临时数据根 + 本地哈希嵌入（set_local_only），不调模型/不联网。
"""
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-memrank-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.memory import layers as LY  # noqa: E402
from xlly_harness.memory import longterm as LT  # noqa: E402

FAILS = []


def _init_stores():
    """新数据根下先建表（真实启动由 boot 建；测试要自己来）。"""
    from xlly_harness.storage import memory as _M
    from xlly_harness.storage import vector as _V
    for mod in (_M, _V):
        fn = getattr(mod, "init", None)
        if callable(fn):
            try:
                fn()
            except Exception:                                # noqa: BLE001
                pass


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _texts(rows):
    return ["%s: %s" % (k, v) for _sc, k, v in rows]


# ── 1. longterm 独有条目可被 recall ────────────────────
def t1_longterm_only():
    print("[1] longterm 独有条目也能被 recall 搜到")
    LT.remember("XLLY 约定: 零第三方运行时依赖")
    rows = LY.recall("零第三方运行时依赖")
    got = [t for t in _texts(rows) if "零第三方" in t]
    check("召回 longterm 条目", bool(got), _texts(rows)[:5])
    check("带 scope 前缀（user/global 一类）", bool(rows) and bool(rows[0][0]))


# ── 2. 同一 key 只返回一次 ─────────────────────────────
def t2_dedupe():
    print("[2] 同一 key 不重复返回")
    LY.save("session", "回答风格", "回答用中文，尽量简短")
    rows = LY.recall("回答用中文")
    hit = [t for t in _texts(rows) if "回答用中文" in t]
    check("只出现一次", len(hit) == 1, hit)


# ── 3. 时间衰减参与排序 ───────────────────────────────
def t3_decay():
    print("[3] 越新越前（longterm 时间衰减）")
    old_id = LT.remember("旧条目: 阿尔法回归测试")
    LT.remember("新条目: 阿尔法回归测试")
    # 把旧条目改成一年前
    try:
        with LT._conn() as c:
            c.execute("UPDATE entries SET ts=? WHERE id=?",
                      (time.time() - 365 * 86400, int(old_id)))
    except Exception as e:                                   # noqa: BLE001
        check("能改旧条目时间", False, e)
        return
    rows = LY.recall("阿尔法回归测试")
    got = [t for t in _texts(rows) if "阿尔法回归测试" in t]
    check("两条都在", len(got) >= 2, got)
    check("新的排在旧的前面", got and got[0].startswith("新条目"), got)


# ── 4. 并列时分数的层优先 ─────────────────────────────
def t4_priority():
    print("[4] 分数并列时：会话层在工作区/项目/用户层之前")
    LY.save("session", "并列甲", "优先级别词测试")
    LY.save("user", "并列乙", "优先级别词测试")
    rows = LY.recall("优先级别词测试")
    idx = {sc.split(":")[0]: i for i, (sc, k, v) in enumerate(rows)
           if "优先级别词测试" in v}
    check("两层都有", "session" in idx and "user" in idx, idx)
    check("session 在 user 之前",
          idx.get("session", 99) < idx.get("user", -1), idx)


# ── 5. 语义搜索覆盖四层 ───────────────────────────────
def t5_semantic_layers():
    print("[5] recall_semantic 覆盖四层 scope")
    from xlly_harness.llm import embeddings as EM
    EM.set_local_only(True)
    LY.save("project", "技术栈", "xlly 使用 sqlite 存储记忆")
    from xlly_harness.tools.memory_tools import _recall_sem
    out = _recall_sem("sqlite 存储记忆", top_k=5)
    check("不报错且非空", bool(out) and "失败" not in out, out[:160])
    check("能搜到项目层条目", "project:" in out or "技术栈" in out, out[:200])


def main():
    print("[*] 记忆检索质量（离线）")
    _init_stores()
    t1_longterm_only()
    t2_dedupe()
    t3_decay()
    t4_priority()
    t5_semantic_layers()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("记忆检索质量测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
