# -*- coding: utf-8 -*-
"""CKG 自动注入测试（0.28 新增）。

为什么能这么测：注入逻辑被抽成 `agent.loop._maybe_inject_ckg(history, payload)`，
所以不必跑真模型回合——只要 monkeypatch `xlly_harness.ckg.query` 就能覆盖
开/关、有命中/无命中、查询抛异常、条数与长度上限。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

import xlly_harness.ckg as ckg_pkg                    # noqa: E402
from xlly_harness import config as C                  # noqa: E402
from xlly_harness.agent import loop as L              # noqa: E402

fails = []


def check(name, got, want):
    ok = (got == want)
    print(("[ok] " if ok else "[!!] ") + f"{name}  got={got!r} want={want!r}")
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print(("[ok] " if cond else "[!!] ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        fails.append(name)


# 保存原始开关
_saved = (C.CKG_ENABLED, C.CKG_AUTO_INJECT, C.CKG_TOP_K, C.CKG_MAX_CHARS)
_real_query = ckg_pkg.query

FAKE_HITS = {
    "ok": True,
    "hits": [
        {"key": "a.py:1-9", "path": "src/a.py", "range": "1-9", "name": "alpha",
         "kind": "function", "score": 0.912, "text": "def alpha():\n    return 1"},
        {"key": "b.py:3-20", "path": "src/b.py", "range": "3-20", "name": "beta",
         "kind": "class", "score": 0.5, "text": "x" * 900},
        {"key": "c.py:1-2", "path": "src/c.py", "range": "1-2", "name": "gamma",
         "kind": "function", "score": 0.25, "text": "def gamma(): pass"},
    ],
}
_calls = {"n": 0, "args": None}


def _fake_query(text, **kw):
    _calls["n"] += 1
    _calls["args"] = kw
    return FAKE_HITS


def fresh():
    return [{"role": "system", "content": "SYS"}]


try:
    print("=== A) 默认关闭：不注入、不查询 ===")
    C.CKG_ENABLED, C.CKG_AUTO_INJECT = False, False
    h = fresh()
    n = L._maybe_inject_ckg(h, "上下文压缩怎么做的")
    check("注入条数", n, 0)
    check("历史长度没变", len(h), 1)
    check("完全没有发起查询", _calls["n"], 0)

    print("=== B) 只开总开关：仍不注入 ===")
    C.CKG_ENABLED, C.CKG_AUTO_INJECT = True, False
    h = fresh()
    check("注入条数", L._maybe_inject_ckg(h, "问题"), 0)
    check("历史长度没变", len(h), 1)
    check("仍然没查询", _calls["n"], 0)

    print("=== C) 两个开关都开：注入一条 system 消息 ===")
    C.CKG_ENABLED, C.CKG_AUTO_INJECT = True, True
    ckg_pkg.query = _fake_query
    h = fresh()
    n = L._maybe_inject_ckg(h, "上下文压缩怎么做的")
    check("注入条数", n, 1)
    check("历史长度 +1", len(h), 2)
    check("新消息角色", h[-1]["role"], "system")
    body = h[-1]["content"]
    check_true("带 CKG 标记", "[项目代码检索" in body)
    check_true("含路径:行号", "src/a.py:1-9" in body)
    check_true("含符号名", "alpha" in body)
    check_true("含相似度", "0.912" in body)
    check_true("查询文本被透传", _calls["n"] >= 1)

    print("=== D) 单条正文截断到 400 字符 ===")
    # 第二条 hit 的 text 是 900 个 x
    seg = body.split("src/b.py:3-20")[1]
    xs = seg.count("x")
    check_true("超长正文被截断", xs <= 400, f"x 数量={xs}")

    print("=== E) top_k 上限生效 ===")
    C.CKG_TOP_K = 2
    h = fresh()
    L._maybe_inject_ckg(h, "问题")
    b2 = h[-1]["content"]
    check_true("保留第 1 条", "src/a.py" in b2)
    check_true("保留第 2 条", "src/b.py" in b2)
    check_true("第 3 条被裁掉", "src/c.py" not in b2)

    print("=== F) 无命中：不注入 ===")
    C.CKG_TOP_K = 5
    ckg_pkg.query = lambda text, **kw: {"ok": True, "hits": []}
    h = fresh()
    check("注入条数", L._maybe_inject_ckg(h, "问题"), 0)
    check("历史长度没变", len(h), 1)

    print("=== G) 查询抛异常：不崩、不注入 ===")
    def _boom(text, **kw):
        raise RuntimeError("索引损坏")
    ckg_pkg.query = _boom
    h = fresh()
    check("注入条数", L._maybe_inject_ckg(h, "问题"), 0)
    check("历史长度没变", len(h), 1)

    print("=== H) 空输入：不查询 ===")
    ckg_pkg.query = _fake_query
    h = fresh()
    check("注入条数", L._maybe_inject_ckg(h, "   "), 0)

finally:
    ckg_pkg.query = _real_query
    (C.CKG_ENABLED, C.CKG_AUTO_INJECT, C.CKG_TOP_K, C.CKG_MAX_CHARS) = _saved

print("=== I) 恢复默认后确认关闭 ===")
check("CKG_ENABLED 默认关", C.CKG_ENABLED, False)
check("CKG_AUTO_INJECT 默认关", C.CKG_AUTO_INJECT, False)

if fails:
    print(f"\n失败 {len(fails)} 项：{fails}")
    sys.exit(1)
print("\nCKG 注入测试全部通过")
