# -*- coding: utf-8 -*-
"""目标模式**取证包**：一次运行的可核对材料打包 + 自校验。

为什么需要（2026-10-18）：
  跑完一个目标，可核对材料散在四处（goal_state 片段 / ledger / runlog 哈希链 /
  校验结论）。事后复盘或对外举证时要人自己去拼，容易拼错、也容易被"选择性展示"。
  取证包把它们收成一个目录，并在 `bundle.json` 里写死每个文件的 sha256 与校验结论，
  整个包可以拷走、可以自校验 —— **包被改过就必须 False**。
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_bundle_")

FAILS = []
PER_ROUND = 100


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _seed():
    """跑两次运行，返回最后一次的 run_id（保证 mock 出完整的 ledger + runlog）。"""
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return ("推进完成。\n下一步：继续下一件。",
                {"content_chars": 10, "tools": 0, "stop": "ok",
                 "tokens": PER_ROUND, "usage_source": "provider"})

    rid = ""
    for i in range(2):
        res = ge.run_selfdrive("取证包测试目标" if i == 0 else "", turn,
                               resume=(i > 0), max_rounds=1)
        rid = str((res or {}).get("run_id") or rid)
    return rid


def main():
    from xlly_harness.goal_mode import bundle as B
    from xlly_harness.server import routes_mode as M
    from xlly_harness.cli import slash_commands as SC

    print("=" * 62)
    print("取证包：打包 + 自校验 + 篡改必被发现")
    print("=" * 62)

    rid = _seed()
    check("拿到了 run_id", bool(rid), rid)

    print()
    print("1. build()：内存清单（不写盘）")
    info = B.build(rid)
    check("build ok", info.get("ok") is True, info.get("reason"))
    check("run_id 一致", str(info.get("run_id")) == rid,
          (info.get("run_id"), rid))
    names = [f.get("name") or "" for f in info.get("files") or []]
    check("包含账本文件", any(n.endswith(".run.json") for n in names), names)
    check("包含账本明细", any(n.endswith(".steps.jsonl") for n in names), names)
    check("包含 runlog 与 manifest",
          any(n.endswith(".runlog.jsonl") for n in names)
          and any(n.endswith(".runlog.manifest.json") for n in names), names)
    check("每个文件都有 sha256",
          all(len(str(f.get("sha256") or "")) == 64 for f in info["files"]),
          info["files"][:1])
    check("runlog 哈希链通过", (info.get("runlog") or {}).get("ok") is True,
          info.get("runlog"))
    check("预算闸可声称已验证",
          ((info.get("verify") or {}).get("budget_claim") or {}).get("verified")
          is True, (info.get("verify") or {}).get("budget_claim"))
    ss = info.get("state_slice") or {}
    check("带 goal_state 片段（含 selfdrive 轮次）",
          isinstance(ss.get("selfdrive"), dict)
          and int((ss["selfdrive"].get("round") or 0)) >= 1, ss)
    check("账本摘要里 tokens 与轮数对得上",
          int(info["ledger_summary"].get("tokens_recorded") or 0)
          == int(info["ledger_summary"].get("attempts") or 0) * PER_ROUND,
          info.get("ledger_summary"))

    print()
    print("2. export()：写成目录（带 bundle.json）")
    exp = B.export(rid)
    out = str(exp.get("out_dir") or "")
    check("导出成功", exp.get("ok") is True, exp.get("reason"))
    check("目录存在", bool(out) and os.path.isdir(out), out)
    check("有 bundle.json", os.path.isfile(os.path.join(out, "bundle.json")))
    check("复制后每个文件 sha256 一致",
          all(f.get("sha256_ok") for f in exp.get("files") or []),
          [f.get("name") for f in exp.get("files") or [] if not f.get("sha256_ok")])
    with open(os.path.join(out, "bundle.json"), encoding="utf-8") as f:
        on_disk = json.load(f)
    check("bundle.json 里也带校验结论",
          bool(on_disk.get("verify")) and "runlog" in on_disk["verify"], on_disk.keys())

    print()
    print("3. verify_bundle()：包的完整性可以自校验")
    v = B.verify_bundle(out)
    check("未改动时 ok=True", v.get("ok") is True, v)
    check("检查了文件数", int(v.get("files_checked") or 0) >= 3, v.get("files_checked"))

    print()
    print("4. 改动包内文件 -> 必须被发现")
    victim = next(os.path.join(out, n) for n in os.listdir(out)
                  if n.endswith(".steps.jsonl"))
    backup = victim + ".bak"
    shutil.copyfile(victim, backup)
    with open(victim, "a", encoding="utf-8") as f:
        f.write('{"kind":"attempt","tokens_total":999999}\n')
    v2 = B.verify_bundle(out)
    check("改动后 ok=False", v2.get("ok") is False, v2)
    check("指出了被改的文件", bool(v2.get("tampered")), v2.get("tampered"))

    print()
    print("5. 恢复包内文件 -> 又能验过")
    shutil.copyfile(backup, victim)
    os.unlink(backup)
    v3 = B.verify_bundle(out)
    check("恢复后 ok=True", v3.get("ok") is True, v3)

    print()
    print("6. CLI 与接口入口")
    txt = SC._goal_export(rid)
    check("CLI 打印导出路径", "取证包已导出" in txt, txt[:200])
    check("CLI 打印 runlog 结论", "哈希链" in txt, txt[:300])
    api = M.evidence(rid)
    check("接口 ok", api.get("ok") is True, api.get("reason"))
    check("接口不泄露本机绝对路径",
          all("src" not in f for f in api.get("files") or []),
          [f.keys() for f in (api.get("files") or [])[:1]])
    with open(os.path.join(ROOT, "xlly_harness", "server", "app.py"),
              encoding="utf-8") as f:
        app_src = f.read()
    check("app.py 注册了 /v1/mode/evidence", "/v1/mode/evidence" in app_src)
    # [2026-11-10 拆分] 扫描 slash_commands.py + cli/slash/*.py 并集，断言不变
    _cli = os.path.join(ROOT, "xlly_harness", "cli")
    _parts = [open(os.path.join(_cli, "slash_commands.py"), encoding="utf-8").read()]
    _sd = os.path.join(_cli, "slash")
    if os.path.isdir(_sd):
        for _fn in sorted(os.listdir(_sd)):
            if _fn.endswith(".py"):
                _parts.append(open(os.path.join(_sd, _fn), encoding="utf-8").read())
    sc_src = "\n".join(_parts)
    check("CLI 分发了 export 子命令", '"export"' in sc_src)

    # 清理：这次导出的目录（避免污染 data 根）
    try:
        shutil.rmtree(out, ignore_errors=True)
    except Exception:                                            # noqa: BLE001
        pass

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("取证包测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
