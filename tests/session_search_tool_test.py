# -*- coding: utf-8 -*-
"""search_sessions 跨会话检索（2026-11-03 能力开发）回归。

口径
----
· 按字面关键词搜历史会话 user/assistant 正文，返回会话/角色/时间/片段；
· 多词命中计分 + 整句命中加权；limit/days 生效；坏 JSON/坏形状跳过不崩；
· 空 query/坏参数给可读错误；工具注册后可经 registry 调用；
· 输出有上限（4000 字符）。
"""
import json
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-sse-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.storage import session_search as SS  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _write_session(ws, sn, msgs, mtime=None):
    d = os.path.join(config.SESSION_DIR, ws)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, sn + ".json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(msgs, f, ensure_ascii=False)
    if mtime:
        os.utime(p, (mtime, mtime))
    return p


def _seed():
    _write_session("default", "main", [
        {"role": "system", "content": "系统提示不该被搜到"},
        {"role": "user", "content": "帮我部署便携包到 U 盘"},
        {"role": "assistant", "content": "好的：先跑 build_releases，再核对 SHA256SUMS"},
        {"role": "tool", "content": "tool 消息不该被搜到"},
    ])
    _write_session("work", "deploy", [
        {"role": "user", "content": "部署到 Linux 服务器，用 systemd"},
        {"role": "assistant", "content": "已经写好 unit 文件，记得 daemon-reload"},
    ])
    old = time.time() - 400 * 86400
    _write_session("work", "oldchat", [
        {"role": "user", "content": "很老的部署笔记"},
    ], mtime=old)
    d = os.path.join(config.SESSION_DIR, "work")
    with open(os.path.join(d, "broken.json"), "w", encoding="utf-8") as f:
        f.write("{not json")


# ── 1. 基本检索 ──────────────────────────────────────
def t1_basic():
    print("[1] 基本检索：多会话命中、角色/时间/片段、跳过 system/tool/坏文件")
    _seed()
    out = SS.search("部署", limit=5)
    check("有标题与统计", out.startswith("[会话检索]") and "扫描" in out, out[:120])
    check("命中 default/main", "default/main" in out, out)
    check("命中 work/deploy", "work/deploy" in out, out)
    check("含角色与时间", "user" in out and "20" in out, out)
    check("有片段", "部署" in out, out)
    check("不搜 system 消息", "系统提示" not in out, out)
    check("不搜 tool 消息", "tool 消息" not in out, out)
    check("坏 JSON 不崩且被跳过", "broken" not in out, out)

    out2 = SS.search("SHA256SUMS")
    check("英文关键词命中", "default/main" in out2, out2)
    out3 = SS.search("SYSTEMD")
    check("英文大小写不敏感", "work/deploy" in out3, out3)


# ── 2. 多词 / days / limit ───────────────────────────
def t2_filters():
    print("[2] 多词计分、days 过滤、limit 截断")
    _seed()
    multi = SS.search("部署 Linux")
    check("多词命中（两个词）", "work/deploy" in multi, multi)
    recent = SS.search("部署", days=30)
    check("days=30 过滤掉老会话", "oldchat" not in recent, recent)
    alltime = SS.search("部署", days=0)
    check("days=0 含老会话", "oldchat" in alltime, alltime)
    one = SS.search("部署", limit=1)
    check("limit=1 只列 1 条",
          len([x for x in one.splitlines()
               if x.startswith("  ") and not x.startswith("    ")]) == 1,
          one)


# ── 3. 无命中 / 坏参数 / 输出上限 ────────────────────
def t3_guards():
    print("[3] 无命中、空 query、坏参数、输出上限")
    out = SS.search("完全不存在的词xyz")
    check("无命中明确说", "没有匹配" in out, out)
    check("空 query 报错", SS.search("").startswith("[错误]"), SS.search(""))
    check("坏 limit 报错", SS.search("x", limit="bad").startswith("[错误]"))
    _seed()
    many = SS.search("部署 服务器 脚本 systemd 旧 新 别的 更多 关键词")
    check("输出有上限", len(many) <= SS.MAX_OUTPUT + 40, len(many))


# ── 4. 工具注册与调用 ────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("search_sessions")))
    out = R.execute("search_sessions", {"query": "部署", "limit": 3},
                    _trusted=True)
    check("工具可调用", out.startswith("[会话检索]"), out[:80])
    out2 = R.execute("search_sessions", {"query": ""}, _trusted=True)
    check("空 query 可读错误", out2.startswith("[错误]"), out2[:80])


def main():
    print("[*] search_sessions 跨会话检索（离线）")
    t1_basic()
    t2_filters()
    t3_guards()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("search_sessions 跨会话检索测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
