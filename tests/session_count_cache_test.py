#!/usr/bin/env python3
r"""会话消息计数缓存测试（纯函数，不起服务）。

由来（2026-10-05 延迟画像）：`/v1/sessions` 与 `/v1/workspaces/sessions` 实测 P50 **180ms / 198ms**，
而响应体只有 1.1KB。根因是 `list_sessions_api` 对**每个会话**都 `sessions.load()` 把整份历史读进来，
只为数一个"非 system 消息条数"—— O(全部历史字节)/请求，而控制台侧栏会频繁刷新。

改法：`storage/sessions.count_messages()` 按 (mtime, size) 失效做进程内缓存（`save()` 同时写 JSON，
mtime/size 每次写入都变，所以不会读到旧值）。

本测试锁住：条数语义不变（排除 system）· 缓存真的命中（用它数 load 调用次数）·
写入后失效并重算 · 文件消失回 0 · 多会话互不串味。

用法：python tests/session_count_cache_test.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllycnt-")
os.environ["XLLY_TEST"] = "1"

from xlly_harness.storage import sessions as S  # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


def msgs(n_user, n_sys=1):
    out = [{"role": "system", "content": "s"} for _ in range(n_sys)]
    out += [{"role": "user", "content": "u%d" % i} for i in range(n_user)]
    return out


WS = "cntws"
# 1) 语义：排除 system
S.save(msgs(3), workspace=WS, session="a")
check("条数排除 system（3 条 user + 1 条 system -> 3）",
      S.count_messages(WS, "a") == 3, "got=%s" % S.count_messages(WS, "a"))

# 2) 缓存命中：用它数 load 的调用次数（第二次不该再 load）
calls = {"n": 0}
_orig_load = S.load


def _counting_load(*a, **k):
    calls["n"] += 1
    return _orig_load(*a, **k)


S.load = _counting_load
try:
    # 热路径：已缓存 -> 再算三次，一次盘都不该读
    S.count_messages(WS, "a")
    S.count_messages(WS, "a")
    S.count_messages(WS, "a")
    check("热路径命中缓存：三次计数 0 次读盘", calls["n"] == 0, "load 调用 %d 次" % calls["n"])

    # 冷路径：新会话第一次必须读一次，第二次不该再读
    calls["n"] = 0
    S.save(msgs(2), workspace=WS, session="cold")
    S.count_messages(WS, "cold")
    S.count_messages(WS, "cold")
    check("冷路径：首次读一次、之后命中（共 1 次）", calls["n"] == 1,
          "load 调用 %d 次" % calls["n"])
finally:
    S.load = _orig_load

# 3) 写入后失效并重算（save 同时写 JSON，mtime/size 变）
S.save(msgs(5), workspace=WS, session="a")
check("写入后计数跟着变（5）", S.count_messages(WS, "a") == 5,
      "got=%s" % S.count_messages(WS, "a"))

# 4) 多会话互不串味
S.save(msgs(1), workspace=WS, session="b")
check("多会话各自独立（a=5, b=1）",
      S.count_messages(WS, "a") == 5 and S.count_messages(WS, "b") == 1,
      "a=%s b=%s" % (S.count_messages(WS, "a"), S.count_messages(WS, "b")))

# 5) 文件消失 -> 0（且清缓存，不留脏值）
p = S._path(WS, "b")
os.remove(p)
check("文件消失回 0", S.count_messages(WS, "b") == 0, "got=%s" % S.count_messages(WS, "b"))
S.save(msgs(2), workspace=WS, session="b")
check("删掉再建同名的会话计数正确（没有被旧缓存污染）",
      S.count_messages(WS, "b") == 2, "got=%s" % S.count_messages(WS, "b"))

# 6) 极端：空历史 / 全 system
S.save([], workspace=WS, session="empty")
S.save([{"role": "system", "content": "x"}], workspace=WS, session="allsys")
check("空历史 -> 0", S.count_messages(WS, "empty") == 0)
check("全是 system -> 0", S.count_messages(WS, "allsys") == 0)

# ── history_stats：条数 + assistant 的 token 合计（本轮新增的第二步修复）
S.save([
    {"role": "system", "content": "s"},
    {"role": "user", "content": "u"},
    {"role": "assistant", "content": "a", "_usage": {"total": 120}},
    {"role": "assistant", "content": "b", "_usage": {"total": 80}},
    {"role": "assistant", "content": "c"},          # 没有 _usage，不该崩也不该加
], workspace=WS, session="stats")
st = S.history_stats(WS, "stats")
check("history_stats：条数排除 system（2 user? 实际 1 user + 3 assistant = 4）",
      st["msgs"] == 4, str(st))
check("history_stats：token 合计 = 120 + 80（缺 _usage 的不算、不崩）",
      st["tokens"] == 200, str(st))

calls2 = {"n": 0}
_orig2 = S.load


def _count2(*a, **k):
    calls2["n"] += 1
    return _orig2(*a, **k)


S.load = _count2
try:
    S.history_stats(WS, "stats")
    S.history_stats(WS, "stats")
    check("history_stats 第二次命中缓存（0 次读盘）", calls2["n"] == 0,
          "读盘 %d 次" % calls2["n"])
finally:
    S.load = _orig2

S.save([
    {"role": "user", "content": "u"},
    {"role": "assistant", "content": "a", "_usage": {"total": 999}},
], workspace=WS, session="stats")
st2 = S.history_stats(WS, "stats")
check("history_stats 写入后失效并重算", st2["msgs"] == 2 and st2["tokens"] == 999, str(st2))

check("count_messages 与 history_stats 的 msgs 一致",
      S.count_messages(WS, "stats") == st2["msgs"])


w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)
