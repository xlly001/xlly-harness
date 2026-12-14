# -*- coding: utf-8 -*-
"""记忆卫生修复（2026-11-03）回归：层级迁移默认预览、显式 apply 才写。

纪律
----
· `fix_plan` 只对「层级可疑」给可执行 moves；重复 key 只列清单（不自动合并）；
· `remediate.move(...)` 默认 dry_run=True：只校验并报告，不动库；
· 显式 dry_run=False：新层写一份（走 layers.save，含镜像）+ 删旧 scope 行；
  任一步失败如实返回错误，不假装成功；
· CLI `/memory audit fix` 预览、`/memory audit apply`（或 `--apply`）执行；
· 工具 `memory_move` 同口径（默认 dry_run=true）。

纯离线、临时数据根。
"""
import io
import os
import sys
import tempfile
from contextlib import redirect_stdout

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mrem-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.memory import audit as A  # noqa: E402
from xlly_harness.memory import layers as LY  # noqa: E402
from xlly_harness.memory import remediate as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _init():
    from xlly_harness.storage import memory as _M
    from xlly_harness.storage import vector as _V
    _M.init()
    _V.init()


# ── 1. 计划：moves 只含层级可疑，重复项不自动修 ──────
def t1_plan():
    print("[1] fix_plan：moves 只含层级可疑；重复项只列清单")
    _init()
    LY.save("session", "项目构建约定", "这个项目构建约定：先跑测试再提交")
    LY.save("project", "构建命令", "项目构建用 run_quick")
    LY.save("user", "构建命令", "用户偏好构建简单")
    plan = R.fix_plan()
    check("readonly 标记", plan.get("readonly") is True, plan)
    keys = [m["key"] for m in plan["moves"]]
    check("含 项目构建约定 迁移", "项目构建约定" in keys, plan["moves"])
    m = [x for x in plan["moves"] if x["key"] == "项目构建约定"][0]
    check("方向 session -> project",
          m["from_layer"] == "session" and m["to_layer"] == "project", m)
    check("带置信度与理由", m["confidence"] >= 0.6 and bool(m["reasons"]), m)
    dups = [d["key"] for d in plan["duplicates"]]
    check("重复项在 duplicates 不在 moves",
          "构建命令" in dups and "构建命令" not in keys, plan)
    check("未确认前不写库（审计仍报层级可疑）",
          A.run()["mislayered_count"] >= 1)


# ── 2. move 默认 dry-run：不动库 ──────────────────────
def t2_move_dryrun():
    print("[2] move 默认 dry_run：只报告不动库")
    res = R.move("项目构建约定", "session:main", "project")
    check("ok=True 且 dry_run", res.get("ok") is True and res.get("dry_run") is True,
          res)
    check("would 描述迁移动作", "迁到" in str(res.get("would"))
          and "删除旧行" in str(res.get("would")), res)
    check("库里没变化（仍 session）",
          A.run()["mislayered_count"] >= 1)
    bad = R.move("项目构建约定", "session:main", "neverland")
    check("未知目标层报错", bad.get("ok") is False and "未知目标层" in
          str(bad.get("error")), bad)
    missing = R.move("不存在的 key", "session:main", "project")
    check("找不到记忆报错", missing.get("ok") is False, missing)


# ── 3. move 显式 apply：迁移且旧行删除 ────────────────
def t3_move_apply():
    print("[3] move(dry_run=False)：迁移成功、旧行删除、审计变干净")
    res = R.move("项目构建约定", "session:main", "project", dry_run=False)
    check("ok=True 且已执行", res.get("ok") is True and res.get("dry_run") is False,
          res)
    check("新 scope 在 project 层",
          str(res.get("new_scope", "")).startswith("project"), res)
    check("删了旧行", res.get("deleted") == 1, res)
    r = A.run()
    check("层级可疑归零", r["mislayered_count"] == 0, r["mislayered"])
    check("project 层多 1 条", r["by_layer"].get("project", 0) >= 2, r["by_layer"])
    rows = LY.recall("项目构建约定", limit=5)
    check("recall 能在 project 层找到",
          any(sc.startswith("project") and k == "项目构建约定"
              for sc, k, _v in rows), rows)


# ── 4. CLI：预览 / apply / 重复项不自动删 ─────────────
def t4_cli():
    print("[4] CLI：fix 预览不动库；apply 才执行；重复项永不自动删")
    from xlly_harness.cli import cmd_impl
    LY.save("session", "另一起项目约定", "项目约定：部署前跑测试")
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_impl._cmd_memory("audit", "fix")
    out = buf.getvalue()
    check("预览含迁移建议", "层级迁移建议" in out, out[:200])
    check("预览声明不执行", "预览模式" in out, out[-160:])
    check("预览后仍可检出层级问题", A.run()["mislayered_count"] >= 1)
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        cmd_impl._cmd_memory("audit", "apply")
    out2 = buf2.getvalue()
    check("apply 有成功输出", "[ok] 已迁移" in out2, out2[-200:])
    check("apply 后层级可疑归零", A.run()["mislayered_count"] == 0)
    # 重复项：apply 不会删
    LY.save("session", "构建命令", "会话里也写一份构建命令")
    buf3 = io.StringIO()
    with redirect_stdout(buf3):
        cmd_impl._cmd_memory("audit", "apply")
    check("重复 key 仍存在（不自动合并）",
          A.run()["duplicate_groups"] >= 1, A.run()["duplicates"])


# ── 5. 工具 memory_move ──────────────────────────────
def t5_tool():
    print("[5] 工具 memory_move：预览 / 执行")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as R2
    load_builtin()
    check("工具已注册", callable(R2.TOOL_MAP.get("memory_move")))
    # 造一条层级可疑（user 层里的项目事实）
    LY.save("user", "仓库构建", "项目仓库构建用 run_quick")
    out = R2.TOOL_MAP["memory_move"]("仓库构建", "user", "project")
    check("默认预览", "[预览]" in out, out)
    check("预览不动库（user 层仍有）",
          any(sc.startswith("user") for sc in
              [s for s, k, _v in LY.recall("仓库构建", limit=5) if k == "仓库构建"]))
    out2 = R2.TOOL_MAP["memory_move"]("仓库构建", "user", "project",
                                      dry_run=False)
    check("执行成功", "[ok] 已迁移" in out2, out2)


def main():
    print("[*] 记忆卫生修复（离线）")
    t1_plan()
    t2_move_dryrun()
    t3_move_apply()
    t4_cli()
    t5_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("记忆卫生修复测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
