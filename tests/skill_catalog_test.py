# -*- coding: utf-8 -*-
"""技能目录（渐进式披露第一层）回归（2026-11-03）。

口径
----
· `_skill_catalog()` 只列 名称 + ≤60 字说明，不塞正文；
· 跳过 deprecated；空库返回空串（不占提示词）；
· 最多 8 条、总长 ≤900 字符，超出截断并提示 skill_list；
· `build_system_prompt()` 在有技能时包含该块；简易/纯聊天档不拼（见 prompt
  的 simple_mode 分支，本测试只断言稳定正文路径）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-skc-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import prompt as P  # noqa: E402
from xlly_harness.skills import store as SK  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 1. 空库 ─────────────────────────────────────────
def t1_empty():
    print("[1] 空技能库：目录为空串，prompt 不含技能库块")
    check("空库返回空串", P._skill_catalog() == "", P._skill_catalog())
    text = P.build_system_prompt()
    check("prompt 不含技能库块", "【技能库（名称+一句说明" not in text)


# ── 2. 名称/说明/跳过 deprecated ────────────────────
def t2_basic():
    print("[2] 名称+说明、deprecated 跳过、上限 8 条、正文不出现")
    ok, why = SK.save_skill("deploy_flow", "部署流程：构建+校验+上线",
                            "第一步：跑 build_releases…\n第二步：核对 SHA")
    check("（前置）技能保存", ok, why)
    ok2, _ = SK.save_skill("old_skill", "过时流程", "旧正文")
    SK.set_status("old_skill", "deprecated")
    block = P._skill_catalog()
    check("含名称", "deploy_flow" in block, block)
    check("含说明", "部署流程" in block, block)
    check("跳过 deprecated", "old_skill" not in block, block)
    check("不塞正文", "第一步" not in block and "build_releases" not in block, block)
    for i in range(12):
        SK.save_skill("skill_%02d" % i, "说明 %d" % i, "body")
    block2 = P._skill_catalog()
    lines = [x for x in block2.splitlines() if x.startswith("- ")]
    check("最多 8 条", len(lines) <= 8, len(lines))
    check("总长 ≤900+截断提示", len(block2) <= 950, len(block2))
    text = P.build_system_prompt()
    check("prompt 含技能库块", "【技能库（名称+一句说明" in text)


# ── 3. 排序：uses 高的靠前 ──────────────────────────
def t3_order():
    print("[3] 按 uses 倒序（常用技能排前面）")
    for _ in range(5):
        SK.bump_use("deploy_flow", ok=True)
    block = P._skill_catalog(limit=3)
    first = [x for x in block.splitlines() if x.startswith("- ")][0]
    check("deploy_flow 排第一", "deploy_flow" in first, first)
    check("目录长度受参数限制",
          len([x for x in block.splitlines() if x.startswith("- ")]) == 3,
          block)


def main():
    print("[*] 技能目录渐进式披露（离线）")
    t1_empty()
    t2_basic()
    t3_order()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("技能目录测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
