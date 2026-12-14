# -*- coding: utf-8 -*-
"""渲染链 golden 比对（WP5 基线，防重构/优化改变输出字节）。

[2026-11-06 WP5] `rich.render_block` 从 6 层猴补丁（v2→v3→v4→code→v5→
rich_advanced）收敛为一张 `BLOCK_RENDERERS` 分发表。这类重构最容易
「看起来更整洁、实际悄悄改了输出」，所以判据只有一条：**同一批输入，
逐字节一致**。

覆盖（见 scripts/gen_render_golden.py）：
  · block_audit 的 49 个块样本 x 7 档宽度（40/50/60/80/100/120/160）
  · 52 个扩展样本 x 3 档宽度（40/80/160）：空输入、超长不可断行、
    宽字符/组合字符、控制序列、非法输入、深树/宽表/多列
  = 499 组；彩色（XLLY_CLI_COLOR=256）与无色（none）各跑一遍。

运行：python tests/render_golden_test.py
退出码：0 一致；1 基线缺失或有差异。
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

SCRIPT = os.path.join(ROOT, "scripts", "gen_render_golden.py")
BASES = (
    ("彩色（256 色）", "256",
     os.path.join(ROOT, "docs", "evidence", "render-golden-before-color.txt")),
    ("无色（none）", "none",
     os.path.join(ROOT, "docs", "evidence", "render-golden-before-plain.txt")),
)
EXPECTED_CASES = 499

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  " + str(detail)))
    if not cond:
        FAILS.append(name)


def _run(mode, base):
    env = dict(os.environ)
    env["XLLY_CLI_COLOR"] = mode
    env.pop("NO_COLOR", None)
    env.pop("XLLY_FORCE_COLOR", None)
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run([sys.executable, SCRIPT, "compare", base],
                       cwd=ROOT, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def main():
    print("=" * 62)
    print("渲染链 golden 比对（%d 组 x 2 种颜色模式）" % EXPECTED_CASES)
    print("=" * 62)

    print()
    print("1. 分发表完整性：KNOWN_TYPES 里的每个类型都必须有渲染器")
    from xlly_harness.cli import rich as R
    # 基础类型由 _render_base 的兜底链负责（BASE_TYPES），其余必须登记在表里。
    missing = sorted(set(R.KNOWN_TYPES) - set(R.BLOCK_RENDERERS)
                     - set(R.BASE_TYPES))
    check("KNOWN_TYPES ⊆ BLOCK_RENDERERS ∪ BASE_TYPES", not missing, missing)
    stray = sorted(set(R.BLOCK_RENDERERS) - set(R.KNOWN_TYPES))
    check("BLOCK_RENDERERS ⊆ KNOWN_TYPES", not stray, stray)
    overlap = sorted(set(R.BLOCK_RENDERERS) & set(R.BASE_TYPES))
    check("BLOCK_RENDERERS 与 BASE_TYPES 不重叠", not overlap, overlap)
    check("高级图形层已注册（donut 等 %d 个）"
          % len(R._EXTERNAL_TYPES), len(R._EXTERNAL_TYPES) == 11,
          len(R._EXTERNAL_TYPES))

    print()
    print("2. 与重构前基线逐字比对（同一批输入，重新渲染）")
    for label, mode, base in BASES:
        if not os.path.isfile(base):
            check("%s 基线存在" % label, False, "缺少：%s" % base)
            continue
        rc, out = _run(mode, base)
        lines = [l for l in out.strip().splitlines()
                 if l.startswith("[ok]") or l.startswith("[!!]")]
        detail = "\n".join(lines[-8:]) or out[-400:]
        check("%s 逐字一致" % label, rc == 0, detail)
        for l in lines[-2:]:
            print("      " + l)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("渲染链 golden 比对全部通过（%d 组 x 2 模式）" % EXPECTED_CASES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
