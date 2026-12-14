# -*- coding: utf-8 -*-
"""runlog 哈希链的**可校验入口**：`/goal verify` 与 `/v1/mode/verify`。

为什么（2026-10-18）：
  §102 给自续接上了 runlog（逐轮明细 + 每行哈希链 + manifest 的整文件 sha256），
  但当时只有 Python API —— 人没法真正核对"这份日志有没有被改过"。
  本轮补 CLI 子命令与只读接口，本用例证明三件事：

    1. 正常日志**必须验得过**（否则入口没意义）；
    2. **改一行**必须验不过，并指出第几行（哈希链生效）；
    3. **删一行**也必须验不过（manifest 的整文件 sha256 生效）。
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_rlv_")

FAILS = []
PER_ROUND = 100


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _seed_runlogs(n=2):
    """用假 run_turn 跑 n 次运行，产出 n 份 runlog。"""
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return ("推进完成。\n下一步：继续下一件。",
                {"content_chars": 12, "tools": 0, "stop": "ok",
                 "tokens": PER_ROUND, "usage_source": "provider"})

    for i in range(n):
        ge.run_selfdrive("可校验入口测试" if i == 0 else "", turn,
                         resume=(i > 0), max_rounds=1)


def _logs():
    from xlly_harness.goal_mode import runlog as RL
    out = []
    for m in RL.list_runs(limit=50):
        mp = str(m.get("manifest_path") or "")
        if mp:
            out.append((m, mp[:-len(".manifest.json")] + ".jsonl"))
    return out


def main():
    from xlly_harness.server import routes_mode as M
    from xlly_harness.cli import slash_commands as SC
    from xlly_harness.goal_mode import runlog as RL

    print("=" * 62)
    print("runlog 哈希链可校验入口（CLI /goal verify + GET /v1/mode/verify）")
    print("=" * 62)

    print()
    print("1. 正常日志：必须验得过")
    _seed_runlogs(2)
    logs = _logs()
    check("产出至少 2 份 runlog", len(logs) >= 2, len(logs))
    res = M.verify_runlog()
    check("接口返回 count>=2", int(res.get("count") or 0) >= 2, res.get("count"))
    check("接口 all_ok=True", res.get("all_ok") is True, res.get("runs")[:1])
    check("每份都带记录数与路径",
          all(int(r.get("records") or 0) > 0 and r.get("path")
              for r in res.get("runs") or []),
          (res.get("runs") or [])[:1])
    txt = SC._goal_verify("")
    check("CLI 显示「通过」", "通过" in txt, txt[:300])
    check("CLI 显示合计", "合计" in txt, txt[:300])

    print()
    print("2. 改一行：必须验不过（哈希链生效）")
    m0, p0 = logs[0]
    backup = p0 + ".bak"
    shutil.copyfile(p0, backup)
    with open(p0, encoding="utf-8") as f:
        lines = [ln for ln in f if ln.strip()]
    rec = json.loads(lines[1])
    rec["tokens_total"] = 999999          # 偷偷改掉一个字段
    lines[1] = json.dumps(rec, ensure_ascii=False) + "\n"
    with open(p0, "w", encoding="utf-8") as f:
        f.writelines(lines)
    v = RL.verify(p0)
    check("verify 判不通过", v.get("ok") is False, v)
    check("原因指向第 2 行/哈希", ("第 2 行" in str(v.get("reason"))
                                 or "哈希" in str(v.get("reason"))), v.get("reason"))
    res2 = M.verify_runlog()
    check("接口整体 all_ok=False", res2.get("all_ok") is False, res2.get("all_ok"))
    txt2 = SC._goal_verify("")
    check("CLI 显示「失败」", "失败" in txt2, txt2[:300])

    print()
    print("3. 删一行：也必须验不过（manifest 整文件 sha256 生效）")
    shutil.copyfile(backup, p0)           # 先恢复
    with open(p0, encoding="utf-8") as f:
        lines = [ln for ln in f if ln.strip()]
    with open(p0, "w", encoding="utf-8") as f:
        f.writelines(lines[:-1])          # 删掉最后一行（run_end）
    v2 = RL.verify(p0)
    check("删行后判不通过", v2.get("ok") is False, v2)
    check("原因指向整文件 sha256", "sha256" in str(v2.get("reason")), v2.get("reason"))

    print()
    print("4. 恢复原文件后重新验过（校验不是一次性的）")
    shutil.copyfile(backup, p0)
    os.unlink(backup)
    v3 = RL.verify(p0)
    check("恢复后 ok=True", v3.get("ok") is True, v3)
    res3 = M.verify_runlog()
    check("接口 all_ok 恢复 True", res3.get("all_ok") is True, res3.get("all_ok"))

    print()
    print("5. 按 run_id 过滤只验一份")
    rid = str(m0.get("run_id") or "")
    if rid:
        res4 = M.verify_runlog(rid)
        check("过滤后 count==1", int(res4.get("count") or 0) == 1, res4.get("count"))
        check("过滤到的是目标 run", str((res4.get("runs") or [{}])[0].get("run_id"))
              == rid, res4.get("runs"))
    else:
        check("runlog 里带 run_id（可追溯）", False, m0)

    print()
    print("6. 路由与 CLI 入口真的存在")
    with open(os.path.join(ROOT, "xlly_harness", "server", "app.py"),
              encoding="utf-8") as f:
        app_src = f.read()
    check("app.py 注册了 /v1/mode/verify", "/v1/mode/verify" in app_src)
    check("routes_mode 暴露 verify_runlog", hasattr(M, "verify_runlog"))
    check("CLI 暴露 _goal_verify", hasattr(SC, "_goal_verify"))
    # [2026-11-10 拆分] 扫描 slash_commands.py + cli/slash/*.py 并集，断言不变
    _cli = os.path.join(ROOT, "xlly_harness", "cli")
    _parts = [open(os.path.join(_cli, "slash_commands.py"), encoding="utf-8").read()]
    _sd = os.path.join(_cli, "slash")
    if os.path.isdir(_sd):
        for _fn in sorted(os.listdir(_sd)):
            if _fn.endswith(".py"):
                _parts.append(open(os.path.join(_sd, _fn), encoding="utf-8").read())
    sc_src = "\n".join(_parts)
    check("CLI 分发了 verify 子命令", '"verify"' in sc_src, "缺分发")

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("runlog 可校验入口测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
