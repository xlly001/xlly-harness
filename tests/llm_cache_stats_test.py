# -*- coding: utf-8 -*-
"""LLM 缓存命中统计回归（2026-11-03）。

口径
----
· `cache_tokens(usage)` 兼容三种 provider usage：
  DeepSeek（prompt_cache_hit/miss_tokens）、OpenAI（prompt_tokens_details.
  cached_tokens，miss=prompt-hit）、Anthropic 风格（cache_read_input_tokens）；
  两个都缺 -> 全部 prompt 记 miss（按全价算，不虚构命中）；坏值/负数当 0。
· `_track_usage_full` 把命中/未命中同时写进 cost 与 token_stats；
· `llm_stats()` 暴露 cache_hit / cache_miss / cache_rate_pct / cache_recent_pct；
· 缺失字段/无数据不崩。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-llmc-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.llm import client as LC  # noqa: E402
from xlly_harness.storage import token_stats as TS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 1. cache_tokens 多口径 ───────────────────────────
def t1_parse():
    print("[1] cache_tokens：DeepSeek / OpenAI / Anthropic / 缺失 / 坏值")
    check("DeepSeek 命中/未命中",
          LC.cache_tokens({"prompt_cache_hit_tokens": 800,
                           "prompt_cache_miss_tokens": 200}) == (800, 200))
    check("OpenAI nested cached_tokens",
          LC.cache_tokens({"prompt_tokens": 1000,
                           "prompt_tokens_details": {"cached_tokens": 600}})
          == (600, 400))
    check("Anthropic cache_read_input_tokens",
          LC.cache_tokens({"input_tokens": 900,
                           "cache_read_input_tokens": 300}) == (300, 600))
    check("没有缓存字段 -> 全 miss",
          LC.cache_tokens({"prompt_tokens": 500}) == (0, 500))
    check("空/None -> (0,0)",
          LC.cache_tokens({}) == (0, 0) and LC.cache_tokens(None) == (0, 0))
    check("坏值/负数当 0",
          LC.cache_tokens({"prompt_cache_hit_tokens": -5,
                           "prompt_cache_miss_tokens": "x",
                           "prompt_tokens": 100}) == (0, 100),
          LC.cache_tokens({"prompt_cache_hit_tokens": -5,
                           "prompt_cache_miss_tokens": "x",
                           "prompt_tokens": 100}))
    check("字符串数字可用",
          LC.cache_tokens({"prompt_cache_hit_tokens": "10",
                           "prompt_cache_miss_tokens": "5"}) == (10, 5))


# ── 2. 记账 -> llm_stats 暴露 ───────────────────────
def t2_stats():
    print("[2] 记账后 llm_stats 有 cache_hit/miss/rate/recent")
    TS.reset()
    st0 = LC.llm_stats()
    check("初始命中率 0", st0.get("cache_rate_pct") == 0.0, st0.get("cache_rate_pct"))
    check("初始 recent 为 None", st0.get("cache_recent_pct") is None,
          st0.get("cache_recent_pct"))
    LC._track_usage_full({"prompt_tokens": 1000, "completion_tokens": 100,
                          "prompt_cache_hit_tokens": 800,
                          "prompt_cache_miss_tokens": 200}, {})
    st1 = LC.llm_stats()
    check("累计命中 800", st1.get("cache_hit") == 800, st1.get("cache_hit"))
    check("累计未命中 200", st1.get("cache_miss") == 200, st1.get("cache_miss"))
    check("命中率 80%", st1.get("cache_rate_pct") == 80.0,
          st1.get("cache_rate_pct"))
    check("近 20 次命中率有值", st1.get("cache_recent_pct") == 80.0,
          st1.get("cache_recent_pct"))
    LC._track_usage_full({"prompt_tokens": 1000, "completion_tokens": 10,
                          "prompt_tokens_details": {"cached_tokens": 1000}}, {})
    st2 = LC.llm_stats()
    check("第二次全命中后累计 1800", st2.get("cache_hit") == 1800,
          st2.get("cache_hit"))
    check("累计命中率 90%", st2.get("cache_rate_pct") == 90.0,
          st2.get("cache_rate_pct"))


# ── 3. status 块 / TUI 摘要 ─────────────────────────
def t3_surfaces():
    print("[3] runtime.llm 带缓存字段；TUI 摘要能显示命中率")
    from xlly_harness.server.routes_status import _runtime_block
    rt = _runtime_block()
    llm = rt.get("llm") or {}
    check("runtime.llm 有 cache 字段",
          {"cache_hit", "cache_miss", "cache_rate_pct",
           "cache_recent_pct"} <= set(llm), list(llm.keys())[:12])
    from xlly_harness.cli.tui_panels import _llm_cache_note
    check("无命中数据时为空串", _llm_cache_note({}) == "", _llm_cache_note({}))
    note = _llm_cache_note({"cache_hit": 800, "cache_miss": 200,
                            "cache_rate_pct": 80.0,
                            "cache_recent_pct": 75.0})
    check("摘要含累计与近期",
          "缓存命中 80.0%" in note and "近 20 次 75.0%" in note, note)


def main():
    print("[*] LLM 缓存命中统计（离线）")
    t1_parse()
    t2_stats()
    t3_surfaces()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("LLM 缓存命中统计测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
