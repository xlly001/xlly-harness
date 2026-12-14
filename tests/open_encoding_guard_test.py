# -*- coding: utf-8 -*-
"""写文件必须显式 `encoding`：否则 Windows 按 GBK 写、Linux/Termux 按 UTF-8 写。

为什么（2026-10-18 三端审计发现）：
  `open(path, "w")` 不写 encoding 时用的是**进程 locale**：Windows 中文机是 GBK，
  Linux/Termux 是 UTF-8。同一段代码在电脑上写出的中文/emoji 文件，拿到手机或云上
  读就成了乱码或 `UnicodeDecodeError`；反过来也一样。这是典型的"三端不一致"低级 bug。
  本项目已经踩过 config.toml（BOM）和日志（GBK）两类坑。

修掉的真风险：
  · storage/sessions.py：会话名（`_current`）读写 —— 中文会话名会写坏；
  · boot/daemon.py：`server.log` 是 stdout 重定向目标，写中文/emoji 会抛 UnicodeEncodeError；
  · health.py：读自己的 JSONL 日志（用 errors=replace 但没 encoding → Windows 上乱码）。

白名单（不含文本、只作锁/占位）：
  · `_lock_file()` / `*.lock`（flock 用，内容为空）；
  · `REC_PID` / `PIDFILE`（纯 ASCII pid）。
"""
import ast
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []

#: (文件后缀, 源码片段) —— 允许不带 encoding 的写 open（理由见上面白名单说明）
ALLOW = {
    ("config_loader.py", "_lock_file()"),
    ("token_stats.py", '.lock"'),
    ("store.py", '.lock"'),
    ("android_extra.py", "REC_PID"),
    ("pc_bootstrap.py", "PIDFILE"),
}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _scan():
    bad = []
    for d in ("xlly_harness", "tests", "scripts"):
        base = os.path.join(ROOT, d)
        for dp, _dn, fn in os.walk(base):
            if "__pycache__" in dp:
                continue
            for f in fn:
                if not f.endswith(".py") or ".bak-" in f:
                    continue
                p = os.path.join(dp, f)
                rel = os.path.relpath(p, ROOT)
                try:
                    src = io.open(p, encoding="utf-8-sig").read()
                    tree = ast.parse(src)
                except Exception:                                # noqa: BLE001
                    continue
                lines = src.splitlines()
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    fnode = node.func
                    is_open = (isinstance(fnode, ast.Name) and fnode.id == "open") or (
                        isinstance(fnode, ast.Attribute) and fnode.attr == "open"
                        and isinstance(fnode.value, ast.Name)
                        and fnode.value.id == "io")
                    if not is_open:
                        continue
                    mode = None
                    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                        mode = str(node.args[1].value)
                    for kw in node.keywords:
                        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                            mode = str(kw.value.value)
                    if mode and "b" in mode:
                        continue
                    if any(kw.arg == "encoding" for kw in node.keywords):
                        continue
                    m = mode or "r"
                    if not any(c in m for c in "wax+"):
                        continue           # 只查写模式
                    line = lines[node.lineno - 1] if node.lineno - 1 < len(lines) else ""
                    exempt = any(
                        (f.endswith(sfx) and frag in line) for sfx, frag in ALLOW)
                    if exempt:
                        continue
                    bad.append((rel, node.lineno, line.strip()[:100]))
    return bad


def main():
    print("=" * 62)
    print("写文件必须显式 encoding（防 Windows GBK 三端不一致）")
    print("=" * 62)

    print()
    print("1. 写模式 open 必须带 encoding（锁/PID 文件白名单除外）")
    bad = _scan()
    check("没有裸写 open", not bad, bad[:8])

    print()
    print("2. Path.read_text/write_text 也必须带 encoding")
    bad2 = []
    for d in ("xlly_harness", "tests", "scripts"):
        for dp, _dn, fn in os.walk(os.path.join(ROOT, d)):
            if "__pycache__" in dp:
                continue
            for f in fn:
                if not f.endswith(".py") or ".bak-" in f:
                    continue
                p = os.path.join(dp, f)
                try:
                    tree = ast.parse(io.open(p, encoding="utf-8-sig").read())
                except Exception:                            # noqa: BLE001
                    continue
                for node in ast.walk(tree):
                    if (isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Attribute)
                            and node.func.attr in ("read_text", "write_text")):
                        if not any(kw.arg == "encoding" for kw in node.keywords):
                            bad2.append((os.path.relpath(p, ROOT), node.lineno))
    check("read_text/write_text 都带 encoding", not bad2, bad2[:8])

    print()
    print("3. 这次修过的三处仍在（防回退）")
    def _has(rel, frag):
        p = os.path.join(ROOT, rel)
        return frag in io.open(p, encoding="utf-8").read()
    check("sessions 会话名写入带 encoding",
          _has("xlly_harness/storage/sessions.py",
               'open(os.path.join(default_dir, "_current"), "w", encoding="utf-8")'))
    check("daemon server.log 带 encoding",
          _has("xlly_harness/boot/daemon.py", 'encoding="utf-8", errors="replace"'))
    check("health 日志读取带 encoding",
          _has("xlly_harness/health.py", 'open(path, encoding="utf-8", errors="replace")'))

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("写文件编码守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
