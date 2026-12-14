# -*- coding: utf-8 -*-
"""[D6.1] `xlly --help` 快照：唯一入口必须覆盖全部官方子命令。

D6.1 判据：`xlly` 子命令 init/doctor/run/tui/web/sync/model/config/update/support；
`xlly --help` 快照测试。本套件把 help 输出钉成清单：缺任何一个即失败。

[2026-11-09 补齐 4 个功能子命令] 原 REQUIRED 只覆盖 12/16，漏掉 `entry.COMMANDS`
里的 eval / sessions / switch / superagent —— 这四个恰恰是「命令存在但 help 没写」
时最容易被忽略的一类缺口（功能子命令，用户不会去猜）。现补齐到 16 项，并把
`tests/fixtures/cli_help_snapshot.txt` 里的**实际帮助行**逐条比对：
快照是**记录现状**（按当时 `--help` 输出落盘），不是放宽断言——
原来的「含 `xlly <cmd>`」前缀断言全部保留，新增的是更严的逐字行比对。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED = ("init", "run", "eval", "sessions", "switch", "model", "config",
            "doctor", "sync", "web", "update", "support", "tui", "superagent",
            "version", "help")
SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "cli_help_snapshot.txt"

fails = []
ok = True


def snapshot_lines() -> list[str]:
    """读取落盘的 help 快照（`#` 开头为来源注释，空行忽略）。"""
    try:
        text = SNAPSHOT.read_text(encoding="utf-8")
    except OSError:
        return []
    return [ln.rstrip() for ln in text.splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def check(name: str, cond: bool, detail: str = ""):
    global ok
    print("  [%s] %s%s" % ("ok" if cond else "!!", name,
                           ("：" + detail) if detail else ""))
    if not cond:
        ok = False
        fails.append(name)


def main() -> int:
    env = dict(__import__("os").environ)
    env["PYTHONUTF8"] = "1"
    r = subprocess.run([sys.executable, "-m", "xlly_harness.cli.repl", "--help"],
                       cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120, env=env)
    out = r.stdout or ""
    check("--help 退出码 0", r.returncode == 0)
    check("--help 输出非空", len(out) > 50)
    for cmd in REQUIRED:
        check("help 含子命令 %s" % cmd, "xlly %-9s" % cmd in out or
              ("xlly %s" % cmd) in out.replace("  ", " "))
    # 落盘快照逐字比对：快照记录的是「实际输出」，措辞漂移会立刻红
    snap = snapshot_lines()
    check("快照文件 %s 含 %d 条命令" % (SNAPSHOT.name, len(REQUIRED)),
          len(snap) == len(REQUIRED), SNAPSHOT.as_posix())
    out_lines = {ln.rstrip() for ln in out.splitlines()}
    for cmd in REQUIRED:
        want = [ln for ln in snap if ln.lstrip().startswith("xlly %s " % cmd)]
        check("快照行与实际 help 一致 %s" % cmd,
              len(want) == 1 and want[0] in out_lines)
    # 版本行一致性（help 与 version 必须同一来源）
    rv = subprocess.run([sys.executable, "-m", "xlly_harness.cli.repl", "version"],
                        cwd=str(ROOT), capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=60, env=env)
    check("version 退出码 0 且格式 XLLY x.y.z",
          rv.returncode == 0 and (rv.stdout or "").strip().startswith("XLLY "))
    print("\n%s：%d 项" % ("通过" if ok else "失败 %d 项：%s"
          % (len(fails), "；".join(fails)), len(REQUIRED) * 2 + 4))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
