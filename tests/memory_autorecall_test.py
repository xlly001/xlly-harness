# -*- coding: utf-8 -*-
"""跨会话记忆主动召回（2026-11-03 能力开发）回归。

口径
----
· `memory/autorecall.select(query)`：大池召回 → 相关度门槛过滤 → 去重 →
  条数上限 → 字符预算；返回 [{scope,kind,text,score}]；
· `format_block`：标注来源层与相关度（可解释）；空列表返回空串（0 token）；
· 接线：`MEMORY_AUTO_INJECT=True` 时 runtime_snapshot 注入该块；关掉不注入；
· fail-open：召回异常/无命中返回空，绝不阻断提示词构造；
· `/v1/status.runtime.memory_recall`、TUI「记忆召回」行、WebUI 卡
  （WebUI 由 web-alignment 契约测试覆盖）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-arc-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.agent import prompt as P  # noqa: E402
from xlly_harness.memory import autorecall as AR  # noqa: E402
from xlly_harness.memory import longterm as LT  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _patch(**kw):
    old = {}
    for k, v in kw.items():
        old[k] = getattr(config, k, None)
        setattr(config, k, v)

    def _restore():
        for k, v in old.items():
            if v is None:
                try:
                    delattr(config, k)
                except AttributeError:
                    pass
            else:
                setattr(config, k, v)
    return _restore


def _seed():
    """在隔离数据根里种几条长记忆（构建约定 / 部署 / 无关）。"""
    config.ROOT_DIR = tempfile.mkdtemp(prefix="xlly-arc-root-")
    LT.remember("项目构建约定：先跑 tests/run_quick.py 再提交", kind="fact")
    LT.remember("构建脚本入口是 scripts/build.py，产物在 dist/", kind="fact")
    LT.remember("部署前必须轮换密钥并检查 docs/status/CI.md", kind="fact")
    LT.remember("周末喜欢看电影", kind="pref")


# ── 1. 选择：命中 / 无关 / 门槛 / 上限 / 去重 ────────
def t1_select():
    print("[1] select：命中相关、无关不选、门槛过滤、上限、去重")
    _seed()
    AR.reset_last()
    items = AR.select("这个项目构建要跑什么测试？")
    check("有命中", len(items) >= 1, items)
    check("命中包含构建约定",
          any("构建约定" in i["text"] for i in items), items)
    check("每条带 scope/score/rel",
          all(i.get("scope") and "score" in i and "rel" in i for i in items),
          items)
    check("相对相关度 >= 默认门槛 0.55",
          all(float(i["rel"]) >= 0.55 for i in items), items)
    check("最佳命中 rel=1.0", max(i["rel"] for i in items) == 1.0, items)
    check("无关查询不选", AR.select("今天天气怎么样") == [],
          AR.select("今天天气怎么样"))
    only_best = AR.select("项目构建 测试 部署", min_score=1.0)
    check("门槛 1.0 只留最佳命中",
          len(only_best) == 1 and float(only_best[0]["rel"]) == 1.0,
          only_best)
    check("上限 1 条", len(AR.select("项目构建 测试 部署", top=1)) <= 1)
    # 去重：同文本种两次
    LT.remember("项目构建约定：先跑 tests/run_quick.py 再提交", kind="fact")
    dup = AR.select("项目构建约定")
    texts = [i["text"] for i in dup]
    check("同文本去重", len(texts) == len(set(texts)), texts)


# ── 2. 格式化与统计 ─────────────────────────────────
def t2_format():
    print("[2] format_block 可解释；stats 记录上次召回")
    _seed()
    AR.reset_last()
    items = AR.select("项目构建要跑什么测试？")
    block = AR.format_block(items)
    check("含标题与条数", "[相关记忆" in block and "自动召回" in block, block)
    check("标注来源层与百分比",
          "[" in block and "（相关度" in block and "%" in block, block)
    check("空列表返回空串", AR.format_block([]) == "")
    s = AR.stats()
    check("stats 记录条数", int(s["last_count"]) == len(items), s)
    check("stats 记录相对分数", list(s["last_scores"])
          == [i["rel"] for i in items], s)
    check("stats 记录查询摘要", bool(s["last_query"]), s)
    AR.reset_last()
    check("reset 清空", AR.stats()["last_count"] == 0 and
          AR.stats()["last_scores"] == [])


# ── 3. prompt 接线：开关 / 无关不注入 ────────────────
def t3_prompt():
    print("[3] runtime_snapshot：开启才注入、无关不出现相关记忆块")
    _seed()
    undo = _patch(MEMORY_AUTO_INJECT=True, LONGTERM_ENABLED=True)
    try:
        snap = P.runtime_snapshot("这个项目构建要跑什么测试？")
        check("开启时有相关记忆块", "[相关记忆" in snap, snap[-400:])
        check("块内带相关度", "（相关度" in snap, snap[-400:])
        snap2 = P.runtime_snapshot("今天天气怎么样")
        check("无关查询不注入", "[相关记忆" not in snap2, snap2[-300:])
    finally:
        undo()
    undo2 = _patch(MEMORY_AUTO_INJECT=False)
    try:
        snap3 = P.runtime_snapshot("这个项目构建要跑什么测试？")
        check("关闭后不注入相关记忆", "[相关记忆" not in snap3, snap3[-300:])
    finally:
        undo2()


# ── 4. fail-open ────────────────────────────────────
def t4_fail_open():
    print("[4] 召回异常/空查询：返回空且提示词不炸")
    _seed()
    orig = LT.recall
    LT.recall = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        check("异常时返回空", AR.select("构建") == [], AR.select("构建"))
    finally:
        LT.recall = orig
    check("空查询返回空", AR.select("") == [])
    undo = _patch(MEMORY_AUTO_INJECT=True, LONGTERM_ENABLED=True)
    LT.recall = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        snap = P.runtime_snapshot("构建")
        check("提示词仍能构造", "当前会话" in snap, snap[:120])
        check("异常时不注入相关记忆", "[相关记忆" not in snap)
    finally:
        LT.recall = orig
        undo()


# ── 5. runtime + TUI ────────────────────────────────
def t5_surfaces():
    print("[5] status.runtime.memory_recall + TUI「记忆召回」行")
    _seed()
    undo = _patch(MEMORY_AUTO_INJECT=True)
    try:
        AR.select("项目构建要跑什么测试？")
        rb = RS._runtime_block()
        mr = rb.get("memory_recall") or {}
        check("runtime 带 memory_recall", isinstance(mr, dict), rb)
        check("enabled 透传", mr.get("enabled") is True, mr)
        check("last_count >=1", int(mr.get("last_count") or 0) >= 1, mr)

        from types import SimpleNamespace
        from xlly_harness.cli import tui_panels

        class _Cli:
            def status(self, retries=0):
                return {"ctx": {}, "tokens": {}, "runtime": {"memory_recall": mr}}

        class _Me:
            pass

        me = _Me()
        me.client = _Cli()
        me.st = SimpleNamespace(
            dialog=None, version="0.44.6", model="m", session="s", cwd="/tmp",
            branch="main", connected=True, theme="dark", cursor_style="block",
            show_thinking=True, show_tool_detail=False, sidebar=False)
        me.dirty = False
        me._cfg_get = lambda: {}
        tui_panels.PanelsMixin._open_status_view(me)
        row = [it for it in me.st.dialog["items"] if it["label"] == "记忆召回"]
        check("TUI 有记忆召回行", len(row) == 1,
              [x["label"] for x in me.st.dialog["items"]])
        note = row[0]["note"] if row else ""
        check("行内显示开与条数", ("开" in note) and "上次" in note, note)
    finally:
        undo()
    AR.reset_last()


def main():
    print("[*] 跨会话记忆主动召回（离线）")
    t1_select()
    t2_format()
    t3_prompt()
    t4_fail_open()
    t5_surfaces()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("跨会话记忆主动召回测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
