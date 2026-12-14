# -*- coding: utf-8 -*-
"""会话结论召回（2026-11-06）离线回归：角色权重 / 多信号重排 / 上下文窗。

口径
----
· assistant 结论在同等关键词命中下排在 user 提问前（提问句不能占 top-1）；
· 重排接 `knowledge/rerank.py`：同角色同命中时，新会话排旧会话前；
· 命中消息返回正文 `text`（可超过 90 字）+ 前后各 1 条 `context`；
· 旧契约不回退：`score/mtime/workspace/session/role/snippet` 仍在，
  `snippet` 仍 ≤ 90 字；`days/limit/坏文件跳过/扫描上限常量` 行为不变。

纯离线：临时数据根 + 手写会话 JSON，不启服务、不调模型。
"""
import json
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-ssrank-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.storage import session_search as SS  # noqa: E402

FAILS = []

# 长结论（> SNIPPET），尾部有可断言的关键短语
LONG_CONCLUSION = (
    "崩溃原因是 sqlite 在 U 盘上被反复 fsync，写入中途拔盘导致 WAL 回滚；"
    "修复方式：改成 WAL 模式 + 原子写 + 落盘后校验长度，同时把每次写入的耗时记进日志，"
    "并给写失败补了显式报错而不是静默成功；改完观察三天没有再复现，"
    "另外补了一条回归用例守住这条路径。"
)
TAIL = "观察三天没有再复现"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _write(ws, sn, msgs, age_days=0.0):
    d = os.path.join(config.SESSION_DIR, ws)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, sn + ".json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(msgs, f, ensure_ascii=False)
    if age_days:
        t = time.time() - age_days * 86400
        os.utime(p, (t, t))
    return p


def _seed():
    # 结论会话：命中在中间，前后各有一条对话（用于上下文窗）
    _write("proj", "fix", [
        {"role": "user", "content": "服务一开始报异常，怎么查"},
        {"role": "assistant", "content": LONG_CONCLUSION},
        {"role": "user", "content": "那其他库要不要一起改"},
    ])
    # 提问会话：user 命中、assistant 不命中（旧版会排第一）
    _write("proj", "ask", [
        {"role": "user", "content": "崩溃日志到底怎么看"},
        {"role": "assistant", "content": "先看错误码，再看栈顶"},
    ])
    # 噪声会话
    _write("noise", "misc", [
        {"role": "user", "content": "今天天气不错，出去走走"},
        {"role": "assistant", "content": "好的，注意防晒"},
    ])
    # 很老的结论会话：用于 days 过滤
    _write("proj", "oldfix", [
        {"role": "assistant", "content": "崩溃已修复，改动已合并"},
    ], age_days=400)
    # 坏文件：必须跳过不崩
    with open(os.path.join(config.SESSION_DIR, "proj", "broken.json"),
              "w", encoding="utf-8") as f:
        f.write("{not json")


def _names(res):
    return [(h.get("workspace"), h.get("session"), h.get("role"))
            for h in (res.get("hits") or [])]


# ── 1. 角色权重：结论压过提问 ─────────────────────────
def t1_role():
    print("[1] 角色权重：assistant 结论排 top-1（提问句不能占第一）")
    res = SS.search_hits("崩溃", limit=5)
    names = _names(res)
    check("有命中", bool(names), res)
    check("top-1 是 assistant 结论", names and names[0][2] == "assistant", names)
    check("top-1 来自 fix 会话", names and names[0][1] == "fix", names)
    ask = [n for n in names if n[1] == "ask"]
    check("提问会话仍在结果里（不硬过滤）", bool(ask), names)
    check("旧字段仍在", all(k in res["hits"][0] for k in
                        ("score", "mtime", "workspace", "session",
                         "role", "snippet")), res["hits"][0])


# ── 2. 重排：同角色时新会话在前 ───────────────────────
def t2_recency():
    print("[2] 多信号重排：同角色同命中，新会话在旧会话前")
    _write("proj", "midfix", [
        {"role": "assistant", "content": "崩溃的第二个原因是缓存未失效"},
    ], age_days=200)
    res = SS.search_hits("崩溃", limit=20)
    names = [n for n in _names(res) if n[1] in ("fix", "midfix", "oldfix")]
    order = [n[1] for n in names]
    check("三个结论会话都在", set(order) >= {"fix", "midfix", "oldfix"}, order)
    if len(order) >= 2:
        check("新会话在旧会话前", order.index("fix") < order.index("midfix"), order)
        check("200 天前排在 400 天前", order.index("midfix") < order.index("oldfix"),
              order)
    check("带 rerank_score", all(isinstance(h.get("rerank_score"), (int, float))
                                for h in res["hits"]), res["hits"][:1])


# ── 3. 上下文窗与正文 ─────────────────────────────────
def t3_context():
    print("[3] 上下文窗：命中正文可超 90 字 + 前后各 1 条")
    res = SS.search_hits("崩溃", limit=5)
    top = res["hits"][0]
    check("text 是完整结论", TAIL in str(top.get("text")), top.get("text"))
    check("text 超过旧片段上限", len(str(top.get("text"))) > SS.SNIPPET,
          len(str(top.get("text"))))
    check("旧 snippet 仍受限", len(str(top.get("snippet"))) <= SS.SNIPPET + 2,
          len(str(top.get("snippet"))))
    ctx = top.get("context") or []
    check("有前后两条上下文", len(ctx) == 2, ctx)
    check("上文是提问", ctx and ctx[0].get("when") == "before"
          and ctx[0].get("role") == "user", ctx[:1])
    check("下文是后续对话", len(ctx) > 1 and ctx[1].get("when") == "after", ctx)
    txt = SS.search("崩溃", limit=5)
    check("文本输出带 [上文]", "[上文]" in txt, txt[:400])
    check("文本输出带 [下文]", "[下文]" in txt, txt[:400])
    check("文本输出含结论尾部", TAIL in txt, txt[:400])
    check("文本输出有上限", len(txt) <= SS.MAX_OUTPUT + 40, len(txt))


# ── 4. 旧过滤/上限行为不回退 ──────────────────────────
def t4_filters():
    print("[4] days/limit/坏文件/扫描上限：行为不回退")
    recent = SS.search_hits("崩溃", days=30, limit=20)
    names = [n[1] for n in _names(recent)]
    check("days=30 过滤 400 天前", "oldfix" not in names, names)
    alltime = SS.search_hits("崩溃", days=0, limit=20)
    check("days=0 含老会话", "oldfix" in [n[1] for n in _names(alltime)])
    one = SS.search_hits("崩溃", limit=1)
    check("limit=1 只回 1 条", len(one.get("hits") or []) == 1, one.get("hits"))
    check("坏 JSON 跳过不崩", "broken" not in [n[1] for n in
                                          _names(SS.search_hits("崩溃", limit=20))])
    check("扫描上限常量未变", SS.MAX_FILES == 200 and SS.MAX_BYTES == 5 * 1024 * 1024,
          (SS.MAX_FILES, SS.MAX_BYTES))
    check("空 query 报错不变", SS.search_hits("").get("error"))
    check("坏 limit 报错不变", SS.search_hits("x", limit="bad").get("error"))
    check("无命中明确说", "没有匹配" in SS.search("完全不存在的词xyz"))


# ── 5. 旧数据兼容 ─────────────────────────────────────
def t5_compat():
    print("[5] 旧数据兼容：只有 snippet 的命中仍能渲染")
    lines = SS.hit_lines({"snippet": "部署到 Linux 服务器"})
    check("回退到 snippet", lines == ["    部署到 Linux 服务器"], lines)
    lines2 = SS.hit_lines({"text": "结论A", "context": ["bad-shape"]})
    check("坏 context 不崩", lines2 == ["    结论A"], lines2)


def main():
    print("[*] 会话结论召回（离线）")
    _seed()
    t1_role()
    t2_recency()
    t3_context()
    t4_filters()
    t5_compat()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("会话结论召回测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
