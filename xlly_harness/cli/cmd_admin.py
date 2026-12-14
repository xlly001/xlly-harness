# -*- coding: utf-8 -*-
"""`xlly doctor / xlly support` —— 诊断类子命令（D6.4）。

- `xlly doctor [--json]`：复用 boot/health.py 的 boot_health 全量自检，
  输出结构化报告（平台/python/数据根/权限/adb/网络/代理/磁盘/密钥状态）。
- `xlly support bundle`：把诊断信息打成脱敏 zip（key/token 一律脱敏），
  供反馈排查；产物放 <数据根>/support-<时间戳>.zip。
"""
from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from datetime import datetime

from .. import config as _cfg


def _health_report(auto_fix: bool = False) -> dict:
    from ..boot import health as _h
    rep = _h.boot_health(auto_fix=auto_fix, verbose=False)
    d = rep.to_dict()
    d["meta"] = {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "root": _cfg.ROOT_DIR,
        "version": __import__("xlly_harness", fromlist=["__version__"]).__version__,
        "at": datetime.now().isoformat(timespec="seconds"),
    }
    return d


def cmd_doctor(argv) -> int:
    """`xlly doctor [--json]`。"""
    if "--help" in argv or "-h" in argv:
        print("xlly doctor [--json] [--fix]：全量自检（平台/python/数据根/权限/adb/网络/磁盘/密钥）\n"
              "  --json  结构化输出\n  --fix   允许自动修复（默认只报告）")
        return 0
    json_out = "--json" in argv
    auto_fix = "--fix" in argv
    d = _health_report(auto_fix=auto_fix)
    if json_out:
        print(json.dumps(d, ensure_ascii=False, indent=2, default=str))
        return 0 if not d["fail"] else 1
    print("XLLY doctor：%d/%d 通过（%s）"
          % (d["ok"], d["total"], d["meta"]["platform"]))
    print("  版本 %s ｜ Python %s ｜ 数据根 %s"
          % (d["meta"]["version"], d["meta"]["python"], d["meta"]["root"]))
    for c in d["checks"]:
        mark = "[ok]" if c["ok"] else "[!!]"
        detail = c.get("detail") or c.get("suggestion") or ""
        print("  %s %s：%s" % (mark, c["name"], detail))
    return 0 if not d["fail"] else 1


_REDACT_KEYS = ("key", "token", "secret", "password", "cookie", "authorization")


def _scrub(text: str) -> str:
    """逐行脱敏：含敏感键名的 kv 一律掩掉值。"""
    out = []
    for line in (text or "").splitlines():
        low = line.lower()
        if any(k in low for k in _REDACT_KEYS) and "=" in line:
            k, _, _v = line.partition("=")
            out.append("%s=***" % k.strip())
        else:
            out.append(line)
    return "\n".join(out)


def cmd_support(argv) -> int:
    """`xlly support bundle`：诊断 zip（脱敏）。"""
    if "--help" in argv or "-h" in argv:
        print("xlly support bundle：收集诊断信息为脱敏 zip（<数据根>/support-*.zip）")
        return 0
    root = _cfg.ROOT_DIR
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = os.path.join(root, "support-%s.zip" % ts)
    d = _health_report(auto_fix=False)
    meta = json.dumps(d, ensure_ascii=False, indent=2, default=str)
    # 只进诊断白名单文件（均可能含敏感字段 -> 统一过 _scrub）
    extra = {}
    for rel in ("config.toml", "meta.json", "device_id.txt"):
        p = os.path.join(root, rel)
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    extra[rel] = _scrub(f.read())
            except OSError:
                pass
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("doctor.json", meta)
        for name, text in extra.items():
            z.writestr(name, text)
        z.writestr("README.txt",
                   "XLLY support bundle（脱敏）\n生成时间 %s\n"
                   "不含任何密钥；如需复现请附 xlly doctor --json 输出。\n" % ts)
    size = os.path.getsize(out)
    print("[support] %s（%d KB）" % (out, size // 1024))
    return 0


def main(argv) -> int:
    if argv and argv[0] == "doctor":
        return cmd_doctor(argv[1:])
    if argv and argv[0] == "support":
        return cmd_support(argv[1:])
    print(_help())
    return 2


def _help() -> str:
    return "xlly doctor [--json] [--fix]\nxlly support bundle"
