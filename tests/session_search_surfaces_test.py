# -*- coding: utf-8 -*-
"""会话检索三界面接线回归（2026-11-03）。

覆盖：
· `storage.session_search.search_hits()` 结构化输出（total/hits/snippet/mtime）；
· `/v1/sessions/search` 路由函数（合法参数/空 query 400）；
· CLI `xlly sessions --search Q [--json]`（文本 + JSON 两种输出）；
· 斜杠 `/sessions search Q`（CLI/TUI 共用的 slash 层）。
全部用假 client，不启后端。
"""
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-ssapi-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import run_cmd as RC  # noqa: E402
from xlly_harness.cli import slash_commands as SC  # noqa: E402
from xlly_harness.server import routes_sessions as RS  # noqa: E402
from xlly_harness.storage import session_search as SS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


HITS = {
    "query": "部署",
    "scanned": 2,
    "messages": 5,
    "total": 2,
    "hits": [
        {"score": 3, "mtime": 1700000000.0, "workspace": "work",
         "session": "deploy", "role": "user", "snippet": "部署到 Linux 服务器"},
        {"score": 1, "mtime": 1690000000.0, "workspace": "default",
         "session": "main", "role": "assistant",
         "snippet": "部署完核对 SHA256SUMS"},
    ],
}


class _FakeClient:
    def session_search(self, query="", limit=5, days=0):
        return dict(HITS)

    def sessions(self):
        return {"sessions": ["main"], "current": "main"}


# ── 1. search_hits 结构 ─────────────────────────────
def t1_hits():
    print("[1] search_hits：结构化字段 hits/total/snippet/mtime")
    import time
    d = os.path.join(os.environ["XLLY_DATA"], "sessions", "work")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "deploy.json"), "w", encoding="utf-8") as f:
        json.dump([{"role": "user", "content": "部署到服务器"}], f,
                  ensure_ascii=False)
    res = SS.search_hits("部署")
    check("返回 dict", isinstance(res, dict), res)
    check("hits 非空", bool(res.get("hits")), res)
    h = res["hits"][0]
    check("含 workspace/session/role/snippet",
          all(k in h for k in ("workspace", "session", "role", "snippet")), h)
    check("带 mtime", isinstance(h.get("mtime"), (int, float)), h)
    check("空 query 带 error", SS.search_hits("").get("error"), SS.search_hits(""))


# ── 2. 路由函数 ─────────────────────────────────────
def t2_route():
    print("[2] routes_sessions.search_sessions：合法/空 query 400")
    r = RS.search_sessions("部署", 5, 0)
    check("正常返回 dict", isinstance(r, dict) and "hits" in r, r)
    bad = RS.search_sessions("")
    check("空 query 返回 (dict, 400)",
          isinstance(bad, tuple) and bad[1] == 400 and bad[0].get("error"), bad)


# ── 3. CLI 文本/JSON ────────────────────────────────
def t3_cli():
    print("[3] CLI xlly sessions --search：文本 / --json")
    old = RC.CLIENT_FACTORY
    RC.CLIENT_FACTORY = lambda spawn=False, log=None: (_FakeClient(), True)
    try:
        out, err = io.StringIO(), io.StringIO()
        rc = RC.cmd_sessions(["--search", "部署"], out=out, err=err)
        text = out.getvalue()
        check("退出码 0", rc == 0, (rc, err.getvalue()))
        check("文本有标题", "[会话检索]" in text, text)
        check("文本有命中会话", "work/deploy" in text, text)
        check("文本有片段", "部署到 Linux" in text, text)

        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = RC.cmd_sessions(["--search", "部署", "--json"],
                              out=out2, err=err2)
        check("JSON 退出码 0", rc2 == 0, err2.getvalue())
        data = json.loads(out2.getvalue())
        check("JSON 结构", set(("query", "hits", "scanned", "messages"))
              <= set(data), list(data.keys()))
        check("JSON 命中 2 条", len(data.get("hits") or []) == 2, data.get("hits"))

        class _ErrClient(_FakeClient):
            def session_search(self, query="", limit=5, days=0):
                return {"error": "需要 query（关键词）"}
        RC.CLIENT_FACTORY = lambda spawn=False, log=None: (_ErrClient(), True)
        out3, err3 = io.StringIO(), io.StringIO()
        rc3 = RC.cmd_sessions(["--search", "x"], out=out3, err=err3)
        check("后端报错非 0 且可读", rc3 != 0 and "需要 query" in err3.getvalue(),
              (rc3, err3.getvalue()))
    finally:
        RC.CLIENT_FACTORY = old


# ── 4. 斜杠命令（CLI/TUI 共用） ─────────────────────
def t4_slash():
    print("[4] 斜杠 /sessions search：有结果 / 缺参用法")
    buf = io.StringIO()
    with redirect_stdout(buf):
        r = SC._slash_basic_cmds("/sessions", "search", _FakeClient(), {}, "部署")
    text = buf.getvalue()
    check("返回 None（已处理）", r is None, r)
    check("输出标题", "[会话检索]" in text, text)
    check("输出 work/deploy", "work/deploy" in text, text)
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        SC._slash_basic_cmds("/sessions", "search", _FakeClient(), {}, "")
    check("缺参给用法", "用法" in buf2.getvalue(), buf2.getvalue())


def main():
    print("[*] 会话检索三界面接线（离线）")
    t1_hits()
    t2_route()
    t3_cli()
    t4_slash()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("会话检索三界面接线测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
