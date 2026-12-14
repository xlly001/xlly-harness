#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""路线预告（不花钱）：先看 xlly 打算怎么跑，再决定要不要真跑。

    python scripts/xlly_route_preview.py "让 tests/arch_xlly_test.py 在 Windows 与 Termux 上都能跑"
    python scripts/xlly_route_preview.py --cwd . "重构并实现导出配置"

为什么要有它：xlly 的形态是**按目标特征由代码挑的**（`signals` -> `profile_of` -> `route`），
所以"这句提示词会走哪条路"完全可以在**不调模型、不花钱**的情况下先看出来。
测试新 agent 的正确顺序是：**先看路线 -> 觉得对 -> 再真跑**。

口径（照实说）：
  · 本脚本只调三处**纯代码**逻辑，**零模型调用、零花费**；
  · 预算档（roomy/tight/unknown）取自 frugal 的余量公式；量不到账时标 unknown；
  · 代码校验器由 `verifiers.infer_verifiers` 从目标文本里**推断**（只认真实存在的
    `tests/*.py` 与 `*.json`），推断不出就是"没有代码裁判"。
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

SIGNAL_LABEL = {
    "port": "跨平台/平台",
    "unknown": "不确定/要取证",
    "decide": "取舍/选型",
    "multi": "多步/大改",
    "easy": "小活",
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="xlly 路线预告（纯代码，不调模型）")
    ap.add_argument("goal", help="目标文本（就是你要给 agent 的提示词）")
    ap.add_argument("--cwd", default=ROOT, help="校验器推断用的工作目录（默认仓库根）")
    args = ap.parse_args(argv)

    from xlly_harness.arch import ArchContext
    from xlly_harness.arch.xlly import FORMS, profile_of, route, signals

    cwd = os.path.abspath(args.cwd or ROOT)
    prof = profile_of(args.goal, ArchContext(goal=args.goal, history=[], max_steps=60), cwd)
    stages = route(prof)
    sig = prof["signals"]

    print("目标：%s" % args.goal)
    print("工作目录：%s" % cwd)
    print()
    print("命中的信号：%s" % ("、".join("%s(%s)" % (SIGNAL_LABEL.get(k, k), "/".join(sig.get(k + "_hits") or []))
                                       for k in ("port", "unknown", "decide", "multi", "easy")
                                       if sig.get(k)) or "无（会退回最省的那条路）"))
    ver = prof["verifiers"]
    print("代码校验器：%s" % ("；".join("[%s] %s" % (v.get("kind"), v.get("path") or v.get("cmd"))
                                       for v in ver) or "无 -> 没有代码裁定，只能到『模型自评/无裁定』"))
    b = prof["budget"]
    print("预算档：%s（单轮步数上限 %s / 上限 %s，量到账=%s）"
          % (b["tier"], b["loop_steps"], b["cap"], bool(b["state"].get("measured"))))
    print()
    print("路线（%d 段，硬上限 %s）：" % (len(stages), arch_max_stages()))
    for i, s in enumerate(stages, 1):
        print("  %d. %-13s [%s] %s" % (i, s["arch"], s["role"], s["why"]))
    print()
    print("形态目录（可被编排的十种）：%s" % "、".join(FORMS))
    print("提示：真跑（/arch xlly \"目标\"）会调模型花钱；本预告不花钱。")
    print("      若目标里点名了 tests/*.py，代码闸会**真跑那个文件**（rc=0 才算过）。")
    return 0


def arch_max_stages() -> str:
    try:
        from xlly_harness import config as C
        return str(getattr(C, "ARCH_XLLY_MAX_STAGES", 4))
    except Exception:                                            # noqa: BLE001
        return "4"


if __name__ == "__main__":
    sys.exit(main())
