# -*- coding: utf-8 -*-
"""记忆写入分层助手（2026-11-03）回归。

口径
----
· `memory/layer_hint.suggest_layer(key, value)`：纯规则建议层（user/project/
  workspace/session）+ 置信度 + 理由；中性内容默认 session（最安全）；
· `similar_memories`：写前找已有相似记忆（同名/互相包含/拼写相近），只提示；
· 工具 `remember layer=auto`：按建议选层并在输出里说明；重复写同一 key 时
  输出「已有相似记忆」提示（不自动删）；
· 新工具 `memory_layer_hint`：只读建议（建议层 + 相似记忆清单）。

纯离线、临时数据根。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-lhint-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.memory import layer_hint as H  # noqa: E402
from xlly_harness.memory import layers as LY  # noqa: E402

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
            fn()


# ── 1. 规则建议层 ────────────────────────────────────
def t1_suggest():
    print("[1] suggest_layer：四层特征词 + 中性默认 + 置信度")
    cases = [
        ("回答风格", "用户喜欢简洁中文", "user"),
        ("构建命令", "项目构建用 run_quick", "project"),
        ("便携数据", "工作区数据跟着盘走", "workspace"),
        ("下一步", "这轮先做落地", "session"),
        ("随手记", "abc", "session"),
    ]
    for key, value, want in cases:
        s = H.suggest_layer(key, value)
        check("%s -> %s" % (key, want), s["layer"] == want, s)
        check("  %s 置信度在 0~1" % key, 0 <= s["confidence"] <= 1, s)
        check("  %s 有理由" % key, bool(s["reasons"]), s)
    # 中英混合：仓库/构建 应压过 喜欢（user 只有 1 个命中）
    s = H.suggest_layer("仓库构建", "用户喜欢的方式：build 命令 config 路径")
    check("多命中压过单命中", s["layer"] == "project", s)
    check("alternatives 最多 2 条", len(s["alternatives"]) <= 2, s)


# ── 2. 相似记忆（只读）────────────────────────────────
def t2_similar():
    print("[2] similar_memories：同名/包含/无匹配")
    _init_stores()
    LY.save("project", "构建命令", "构建用 run_quick")
    hits = H.similar_memories("构建命令", "")
    check("同名 key 能找到", any(x["key"] == "构建命令" for x in hits), hits)
    check("理由是同名 key", any(x["reason"] == "同名 key" for x in hits), hits)
    hits2 = H.similar_memories("构建 命令 测试", "")
    check("归一化后能命中（去空格）",
          any(x["key"] == "构建命令" for x in hits2), hits2)
    miss = H.similar_memories("完全无关的标题 xyz", "")
    check("无匹配返回空", miss == [], miss)
    check("limit 生效", len(H.similar_memories("构", "", limit=1)) <= 1)


# ── 3. 工具 remember(layer=auto) ─────────────────────
def t3_remember_auto():
    print("[3] 工具 remember layer=auto：按建议选层 + 重复提示")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as R
    load_builtin()
    out = R.TOOL_MAP["remember"]("用户回答偏好", "用户喜欢简洁中文", "auto")
    check("输出说明自动选层", "自动选层" in out and "user" in out, out)
    rows = LY.recall("简洁中文", limit=5)
    scopes = [sc for sc, _k, _v in rows]
    check("确实写进 user 层", any(sc.startswith("user") or sc == "global"
                                   for sc in scopes), scopes)
    out2 = R.TOOL_MAP["remember"]("用户回答偏好", "用户喜欢详细中文", "auto")
    check("重复写提示已有相似记忆", "已有相似记忆" in out2, out2)
    check("提示含同名 key", "用户回答偏好" in out2, out2)


# ── 4. 默认层不变 + 未知层报错 ───────────────────────
def t4_default_and_error():
    print("[4] 默认层仍是 session；未知层报错并提示 auto")
    from xlly_harness.tools import registry as R
    out = R.TOOL_MAP["remember"]("临时要点", "这轮先这样")
    check("默认写 session", "对话层" in out, out)
    bad = R.TOOL_MAP["remember"]("k", "v", "neverland")
    check("未知层报错", "[!!]" in bad and "auto" in bad, bad)


# ── 5. memory_layer_hint 工具 ────────────────────────
def t5_tool():
    print("[5] 工具 memory_layer_hint：建议 + 相似记忆")
    from xlly_harness.tools import registry as R
    out = R.TOOL_MAP["memory_layer_hint"]("构建命令", "项目构建用 run_quick")
    check("给出建议层", "建议层" in out and "项目" in out, out)
    check("列出已有相似记忆", "已有相似记忆" in out, out)
    out2 = R.TOOL_MAP["memory_layer_hint"]("绝无仅有的标题", "zzz")
    check("无相似时不硬凑", "已有相似记忆" not in out2, out2)


def main():
    print("[*] 记忆写入分层助手（离线）")
    t1_suggest()
    t2_similar()
    t3_remember_auto()
    t4_default_and_error()
    t5_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("记忆写入分层助手测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
