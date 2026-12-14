# -*- coding: utf-8 -*-
"""P2 检索重排：BM25 + 时间衰减 + 来源权重（纯函数、离线）。

判据：同样余弦命中时，**包含查询词、更新时间近、来源可信**的候选排前。
不联网、不调模型、不依赖第三方分词。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.knowledge import rerank as R  # noqa: E402

FAILS = []
NOW = 1793414400.0          # 2026-10-31 固定时间，保证可复现


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _cand(text, score=0.9, source="docs/a.md", age_h=0):
    return {"text": text, "score": score, "source": source,
            "ts": NOW - age_h * 3600}


def t1_tokenize_and_bm25():
    print("\n[T1] 分词与 BM25：英文词 + 中文单字/双字，相关文档分更高")
    toks = R.tokenize("配置 timeout 默认 30")
    check("英文词被抽出", "timeout" in toks, toks)
    check("中文单字与双字都在", "配" in toks and "配置" in toks, toks)
    docs = ["配置 timeout 默认 30", "完全无关的日志内容"]
    scores = R.bm25_scores("配置 timeout", docs)
    check("相关文档 BM25 更高", scores[0] > scores[1], scores)
    check("空 query 全 0", R.bm25_scores("", docs) == [0.0, 0.0])


def t2_same_base_bm25_wins():
    print("\n[T2] 同余弦分：命中查询词者排前")
    items = [_cand("完全无关的日志内容"),
             _cand("配置 timeout 默认 30，写得很清楚")]
    out = R.rerank("配置 timeout", items, now=NOW)
    check("相关文本第一", out[0]["text"].startswith("配置 timeout"), out)


def t3_recency():
    print("\n[T3] 同文本同分：新的比旧的排前")
    items = [_cand("配置 timeout 默认 30", age_h=24 * 30),
             _cand("配置 timeout 默认 30", age_h=1)]
    out = R.rerank("配置 timeout", items, now=NOW)
    check("新文档第一", out[0]["recency"] > out[1]["recency"], out)
    check("旧文档明显衰减", out[1]["recency"] < 0.1, out[1]["recency"])


def t4_source_weight():
    print("\n[T4] 同文本同分同时间：docs 高于 tests/tmp")
    items = [_cand("配置 timeout 默认 30", source="tests/a.md"),
             _cand("配置 timeout 默认 30", source="docs/a.md")]
    out = R.rerank("配置 timeout", items, now=NOW)
    check("docs 来源第一", out[0]["source"].startswith("docs/"), out)
    check("来源权重可读", out[0]["source_weight"] == 1.1,
          out[0]["source_weight"])
    check("tmp 权重最低",
          R.source_weight("tmp/x.md") < R.source_weight("tests/x.md")
          < R.source_weight("docs/x.md"))


def t5_edges():
    print("\n[T5] 边界：空候选 / 不改原对象 / 无 NaN")
    check("空候选返回空", R.rerank("q", []) == [])
    items = [_cand("a"), _cand("b")]
    before = [dict(x) for x in items]
    out = R.rerank("q", items, now=NOW, top_k=1)
    check("top_k 生效", len(out) == 1, len(out))
    check("不改原对象", items == before)
    flat = R.rerank("q", [_cand("a", score=5), _cand("b", score=5)], now=NOW)
    check("同分不产生 NaN",
          all(0.0 <= x["rerank_score"] <= 2.0 for x in flat), flat)
    check("无文本候选不崩", R.rerank("q", [{"score": 1}], now=NOW)[0]["rerank_score"]
          >= 0.0)


if __name__ == "__main__":
    t1_tokenize_and_bm25()
    t2_same_base_bm25_wins()
    t3_recency()
    t4_source_weight()
    t5_edges()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("P2 检索重排测试全部通过（离线纯函数）")
    sys.exit(0)
