# -*- coding: utf-8 -*-
"""上下文分层预算（P0-5）的离线回归。

口径
----
· `layer_budgets()`：fixed（提示词+工具 schema）/ working（对话）/ reserve / retrieval；
· 默认 `WORKING_BUDGET_RATIO=1.0` 时 **working == headroom_chars()**（与旧行为逐字节一致）；
· 调小比例 → working 变小、reserve 变大，`_headroom_ratio` 更早报警（压缩更早触发）；
· 比例 clamp 到 0.1~1.0，坏值按 1.0；
· `layers()` 统计 history 里的 `cc:<hash>` 引用条数；
· 工具 `context_layers` 可直接调。

纯离线：临时数据根（固定开销走缓存，不联网）。
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.agent import context as C  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Cfg:
    """临时改 config 属性，退出时还原（含原本不存在的属性）。"""

    def __init__(self, **kw):
        self.kw = kw
        self.old = {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(config, k, _MISSING)
            setattr(config, k, v)
        return self

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is _MISSING:
                try:
                    delattr(config, k)
                except AttributeError:
                    pass
            else:
                setattr(config, k, v)
        return False


_MISSING = object()
_TMP = []


class _TempRoot:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-layers-")
        config.ROOT_DIR = self.dir
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


# ── 1. 默认比例 = 旧口径 ─────────────────────────────────
def t1_default():
    print("[1] 默认 WORKING_BUDGET_RATIO=1.0：working == headroom")
    with _TempRoot(), _Cfg(WORKING_BUDGET_RATIO=1.0):
        b = C.layer_budgets()
        check("working 等于 headroom_chars",
              b["working"] == C.headroom_chars(), (b, C.headroom_chars()))
        check("reserve 为 0", b["reserve"] == 0, b["reserve"])
        check("fixed 与 headroom 口径一致",
              b["room"] == max(int(b["total"] * 0.10), b["total"] - b["fixed"]), b)
        check("比例回读 1.0", b["working_ratio"] == 1.0)


# ── 2. 调小比例：留 reserve、压缩更早 ─────────────────────
def t2_ratio():
    print("[2] 比例 0.5：working 减半、reserve 出现、headroom_ratio 变大")
    hist = [{"role": "user", "content": "x" * 5000}]
    with _TempRoot() as _d, _Cfg(WORKING_BUDGET_RATIO=0.5):
        b = C.layer_budgets()
        check("working ≈ room/2", abs(b["working"] - int(b["room"] * 0.5)) <= 1,
              (b["working"], b["room"]))
        check("reserve = room - working", b["reserve"] == b["room"] - b["working"])
        r_half = C._headroom_ratio(hist)
        with _Cfg(WORKING_BUDGET_RATIO=1.0):
            r_full = C._headroom_ratio(hist)
        check("小比例下占用率更大（更早触发压缩）", r_half > r_full,
              (r_half, r_full))


# ── 3. clamp 与坏值 ─────────────────────────────────────
def t3_clamp():
    print("[3] 比例 clamp：0.01→0.1、5→1.0、坏值→1.0")
    with _TempRoot(), _Cfg(WORKING_BUDGET_RATIO=0.01):
        check("下限 0.1", C.layer_budgets()["working_ratio"] == 0.1)
    with _TempRoot(), _Cfg(WORKING_BUDGET_RATIO=5):
        check("上限 1.0", C.layer_budgets()["working_ratio"] == 1.0)
    with _TempRoot(), _Cfg(WORKING_BUDGET_RATIO="abc"):
        check("坏值回落 1.0", C.layer_budgets()["working_ratio"] == 1.0)


# ── 4. 引用计数 ─────────────────────────────────────────
def t4_refs():
    print("[4] layers() 统计 cc: 引用条数")
    ref = "cc:" + "a" * 64
    hist = [
        {"role": "tool", "content": "结果\n[原文缓存：%s（取回）]" % ref},
        {"role": "assistant", "content": "再看 %s" % ref},
        {"role": "user", "content": "没有引用的普通消息"},
    ]
    with _TempRoot():
        d = C.layers(hist)
        check("引用 2 条", d["cache_refs"] == 2, d["cache_refs"])
        check("working_used 有值", d["working_used"] > 0)
        check("working_pct 是数字", isinstance(d["working_pct"], float), d["working_pct"])


# ── 5. 工具入口 ─────────────────────────────────────────
def t5_tool():
    print("[5] 工具 context_layers 可直接调")
    from xlly_harness.storage import sessions as S
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as REG
    load_builtin()
    check("已注册", "context_layers" in REG.TOOL_MAP)
    with _TempRoot():
        S.save([{"role": "user", "content": "hi"}])
        out = REG.TOOL_MAP["context_layers"]()
        check("输出含三层", "fixed" in out and "working" in out
              and "retrieval" in out, out[:200])


def main():
    print("[*] 上下文分层预算（离线）")
    t1_default()
    t2_ratio()
    t3_clamp()
    t4_refs()
    t5_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("上下文分层预算测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
