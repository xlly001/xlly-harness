# -*- coding: utf-8 -*-
"""分叉树/技能统计 HTTP 面回归（2026-11-03）。

覆盖：
· `sessions.fork_tree()`：多层分叉 roots/children、父被删也保留子、手改坏文件
  成环不死循环；
· `/v1/sessions/lineage/tree` 路由函数；
· 斜杠 `/sessions tree` 文本树（CLI/TUI 共用）；
· 技能只读统计 `routes_webui.skills_stats()`（总数/状态分布/使用排行/从未使用）
  与 `skill_stats` 工具同一口径。
"""
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tree-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import slash_commands as SC  # noqa: E402
from xlly_harness.server import routes_sessions as RS  # noqa: E402
from xlly_harness.server import routes_webui as RW  # noqa: E402
from xlly_harness.skills import store as SK  # noqa: E402
from xlly_harness.storage import sessions as S  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _seed_chain():
    S.save([{"role": "user", "content": "root"}], workspace="default",
           session="main")
    S.fork_session("default", "main", "f1")
    S.fork_session("default", "f1", "f1a")
    S.fork_session("default", "main", "f2")


# ── 1. fork_tree 结构 ───────────────────────────────
def t1_tree():
    print("[1] fork_tree：根/子层级、父被删保留子、环不死循环")
    _seed_chain()
    t = S.fork_tree("default")
    check("有根", bool(t["roots"]), t)
    root = t["roots"][0]
    check("根是 main", root["session"] == "main", t)
    kids = sorted(k["session"] for k in root["children"])
    check("main 的子节点", kids == ["f1", "f2"], kids)
    f1 = [k for k in root["children"] if k["session"] == "f1"][0]
    check("f1 有子 f1a", [k["session"] for k in f1["children"]] == ["f1a"], f1)
    check("count 记录条数", t["count"] == 3, t)

    # 父被删：父名不在 lineage 里也要保留为节点，子会话不丢
    lin = S._load_lineage("default")
    lin["orphan"] = {"parent": "ghost", "at": "2026-11-03"}
    S._save_lineage("default", lin)
    t2 = S.fork_tree("default")
    seen = []

    def _flat(nodes):
        for n in nodes or []:
            seen.append(n["session"])
            _flat(n.get("children"))
    _flat(t2["roots"])
    check("子会话在树里（不丢）", "orphan" in seen, seen)
    check("未知父也作为节点", "ghost" in seen, seen)
    ghost = [r for r in t2["roots"] if r["session"] == "ghost"]
    check("ghost 带子节点 orphan",
          bool(ghost) and [k["session"] for k in ghost[0]["children"]]
          == ["orphan"], t2)

    # 环：a->b->a（手改坏文件），不得死循环
    lin2 = {"a": {"parent": "b"}, "b": {"parent": "a"}}
    S._save_lineage("default", lin2)
    t3 = S.fork_tree("default")
    check("环有输出且不死循环", isinstance(t3, dict) and t3["count"] == 2, t3)
    check("环下没有根（全是后代）", t3["roots"] == [], t3)


# ── 2. 路由 + 斜杠 ──────────────────────────────────
def t2_routes():
    print("[2] routes.lineage_tree + 斜杠 /sessions tree")
    t = RS.lineage_tree()
    check("路由带 workspace", t.get("workspace") == "default"
          or "workspace" in t, t)
    check("路由带 roots/count", "roots" in t and "count" in t, t)

    class _C:
        def session_lineage_tree(self):
            return {"workspace": "default", "count": 1,
                    "roots": [{"session": "main", "children": [
                        {"session": "f1", "children": []}]}]}

    buf = io.StringIO()
    with redirect_stdout(buf):
        r = SC._slash_basic_cmds("/sessions", "tree", _C(), {})
    text = buf.getvalue()
    check("返回 None（已处理）", r is None, r)
    check("标题含分叉树", "[分叉树]" in text, text)
    check("缩进展示子节点", "- main" in text and "  - f1" in text, text)
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        SC._slash_basic_cmds("/sessions", "tree", _C(), {})
    check("二次调用稳定", "- main" in buf2.getvalue(), buf2.getvalue())


# ── 3. 技能统计 ─────────────────────────────────────
def t3_skills():
    print("[3] skills_stats：总数/状态分布/使用排行/从未使用 + 工具口径")
    SK.save_skill("used_a", "常用 A", "body")
    SK.save_skill("used_b", "常用 B", "body")
    SK.save_skill("dead_c", "没用过", "body")
    SK.bump_use("used_a", ok=True)
    SK.bump_use("used_a", ok=True)
    SK.bump_use("used_b", ok=True)
    st = RW.skills_stats()
    check("总数", st["total"] == 3, st)
    check("状态分布", isinstance(st.get("by_status"), dict)
          and sum(st["by_status"].values()) == 3, st)
    names = [x["name"] for x in st.get("top_used") or []]
    check("使用排行按次数", names[:2] == ["used_a", "used_b"], names)
    check("从未使用列出", "dead_c" in (st.get("never_used") or []), st)

    load_builtin()
    out = R.execute("skill_stats", {}, _trusted=True)
    check("工具输出总数", "3" in out, out[:300])
    check("工具输出为文本", isinstance(out, str), out)


def main():
    print("[*] 分叉树/技能统计（离线）")
    t1_tree()
    t2_routes()
    t3_skills()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("分叉树/技能统计测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
