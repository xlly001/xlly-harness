# -*- coding: utf-8 -*-
"""检索词扩展（2026-11-03）的离线回归。

口径
----
· `query_expand.expand(query)`：原文在前，随后是英文纠错词与中↔英同义词；
· 拼写纠错只对长度 >=4 的 ASCII token、且只在词表内找编辑距离 1 的候选；
· 只扩展**查询**，不扩展文档索引（同义词不污染 IDF）；
· 接入层：`layers.recall` 关键词阶段、`longterm.recall` 打分（命中的扩展词
  按 0.7 降权、不进分母）。

纯离线：临时数据根 + 本地库，不调模型。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-qexp-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.memory import query_expand as QE  # noqa: E402
from xlly_harness.memory import layers as LY  # noqa: E402
from xlly_harness.memory import longterm as LT  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _init_stores():
    from xlly_harness.storage import memory as _M
    from xlly_harness.storage import vector as _V
    for mod in (_M, _V):
        fn = getattr(mod, "init", None)
        if callable(fn):
            try:
                fn()
            except Exception:                                # noqa: BLE001
                pass


# ── 1. 纯扩展函数 ─────────────────────────────────────
def t1_expand():
    print("[1] expand：原文/纠错/同义词")
    check("中文同义词 -> config", "config" in QE.expand("配置写在哪"))
    check("原始 query 在最前", QE.expand("配置写在哪")[0] == "配置写在哪")
    check("英文纠错 confg -> config", "config" in QE.expand("confg"))
    check("英文纠错 memroy -> memory", "memory" in QE.expand("memroy"))
    check("缩写 perf -> performance", "performance" in QE.expand("perf"))
    check("未知词不瞎纠（原样保留）",
          QE.typo_fix("zzzzzz") == "zzzzzz", QE.typo_fix("zzzzzz"))
    check("短词不纠（<4）", QE.typo_fix("cdx") == "cdx")
    check("空查询返回空", QE.expand("") == [], QE.expand(""))
    check("扩展有上限", len(QE.expand("配置 记忆 测试 依赖 数据库 部署")) <= 12,
          len(QE.expand("配置 记忆 测试 依赖 数据库 部署")))


# ── 2. 接入 layers.recall ─────────────────────────────
def t2_layers():
    print("[2] layers.recall：中文问 -> 英文记忆 / 英文手滑")
    LY.save("project", "配置说明", "config.toml 控制模型与提供方")
    rows = LY.recall("配置写在哪")
    got = [t for t in ("%s: %s" % (k, v) for _s, k, v in rows)
           if "config.toml" in t]
    check("中文查询命中英文记忆", bool(got), got[:3])
    rows2 = LY.recall("confg")
    got2 = [t for t in ("%s: %s" % (k, v) for _s, k, v in rows2)
            if "config.toml" in t]
    check("英文手滑也能命中", bool(got2), [str(r) for r in rows2][:3])


# ── 3. 接入 longterm.recall ───────────────────────────
def t3_longterm():
    print("[3] longterm.recall：同义词/纠错参与打分")
    LT.remember("perf: trace 统计每次工具耗时")
    got = LT.recall("性能")
    check("中文「性能」命中 perf 条目", bool(got), got)
    LT.remember("配置: 零依赖、toml 驱动")
    got2 = LT.recall("confg")
    check("手滑 confg 命中 config 条目", bool(got2), got2)
    if got2:
        check("扩展命中仍记正分", all(p["score"] > 0 for p in got2), got2)


# ── 4. 不扩展文档侧（IDF 不被污染）────────────────────
def t4_no_doc_expand():
    print("[4] 文档词表不扩展（只扩查询）")
    doc_terms = LT._entry_terms("性能 相关的东西")
    check("文档词里没有 performance", "performance" not in doc_terms, doc_terms)
    q_terms = LT.keywords("性能")
    check("原查询词表也不含 performance（扩展单独走 extra）",
          "performance" not in q_terms, q_terms)


def main():
    print("[*] 检索词扩展（离线）")
    _init_stores()
    t1_expand()
    t2_layers()
    t3_longterm()
    t4_no_doc_expand()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("检索词扩展测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
