# -*- coding: utf-8 -*-
r"""数据根备份 CLI：备份 / 预演 / 校验 / 还原 / 轮转预演。

用法（在 xlly-harness 目录下）：
    python scripts/backup_data.py plan                 # 预演：这次会备什么、排除了什么
    python scripts/backup_data.py backup               # 全量备份 + manifest + 回读校验
    python scripts/backup_data.py status               # 最近一份成功备份
    python scripts/backup_data.py verify <备份目录>    # 重新回读校验
    python scripts/backup_data.py restore <备份目录> <目标目录> [--apply]
    python scripts/backup_data.py prune --keep 7       # 默认只预演；--apply 才真正删除

口径：
  · 备份目录默认 <data_root>/backup_data/（与 self_upgrade 的 data/backups 分开）；
  · 密钥默认不进快照，manifest 里逐个点名并写原因；
  · 任何文件失败都会让退出码为 1，不存在"跳过但报成功"；
  · prune 默认 dry-run，删除必须显式 --apply，且只删 data-* 且带 manifest 的目录。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)


def _emit(obj, as_json):
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
        return
    if obj.get("error"):
        print("失败：%s" % obj["error"])
    if "backup_dir" in obj:
        print("备份目录：%s" % obj["backup_dir"])
    if "status" in obj:
        print("状态：%s" % obj["status"])
    if "duration_seconds" in obj:
        print("耗时：%.3fs" % obj["duration_seconds"])
    c = obj.get("counts") or {}
    if c:
        print("文件：%s 个 / %.2f MB；数据库 %s 个；排除目录 %s / 文件 %s；密钥排除 %s；"
              "失败 %s；警告 %s"
              % (c.get("files"), (c.get("bytes") or 0) / 1048576.0, c.get("databases"),
                 c.get("excluded_dirs"), c.get("excluded_files"), c.get("secrets_excluded"),
                 c.get("failures"), c.get("warnings")))
    # verify 子命令把校验结果放在顶层；backup 子命令放在 verify 键下。
    v = obj.get("verify") or (obj if "checked" in obj else {})
    if "checked" in v:
        print("回读校验：%s（检查 %s 个，缺失 %s，不一致 %s，多余 %s）"
              % ("通过" if v.get("ok") else "未通过", v.get("checked"),
                 len(v.get("missing") or []), len(v.get("mismatched") or []),
                 len(v.get("extra") or [])))
    for w in obj.get("warnings") or []:
        print("警告：%s" % w)
    for f in obj.get("failures") or []:
        print("失败项：%s" % f)
    if obj.get("secrets"):
        s = obj["secrets"]
        print("密钥：未纳入（%s 个）—— %s" % (len(s.get("excluded") or []), s.get("reason", "")))


def main(argv=None):
    ap = argparse.ArgumentParser(description="XLLY 数据根备份（全量 + manifest）")
    sub = ap.add_subparsers(dest="cmd")

    for name, help_text in (("backup", "跑一次全量备份"), ("plan", "预演将备份/排除的内容")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--data-root", default=None, help="数据根（默认 XLLY_DATA / config.ROOT_DIR）")
        p.add_argument("--dest", default=None, help="备份输出根（默认 <data_root>/backup_data）")
        p.add_argument("--json", action="store_true")
        if name == "backup":
            p.add_argument("--no-verify", action="store_true", help="跳过生成后回读校验（不建议）")

    p = sub.add_parser("status", help="备份健康状态 + 最近一份成功备份")
    p.add_argument("--data-root", default=None)
    p.add_argument("--dest", default=None)
    p.add_argument("--stale-days", type=int, default=None,
                   help="超过 N 天视为过期（默认 7，或 XLLY_DATA_BACKUP_STALE_DAYS）")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("verify", help="重新回读校验一份已有备份")
    p.add_argument("backup_dir")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("restore", help="还原到目标目录（默认只预演）")
    p.add_argument("backup_dir")
    p.add_argument("target")
    p.add_argument("--apply", action="store_true", help="真正写入（默认 dry-run）")
    p.add_argument("--overwrite", action="store_true", help="允许写非空目标目录")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("prune", help="按保留 N 份轮转（默认只预演）")
    p.add_argument("--keep", type=int, default=None)
    p.add_argument("--apply", action="store_true", help="真正删除旧备份（默认 dry-run）")
    p.add_argument("--data-root", default=None)
    p.add_argument("--dest", default=None)
    p.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    from xlly_harness import data_backup as db

    if args.cmd == "plan":
        out = db.plan(data_root=args.data_root, dest=args.dest)
        if args.json:
            _emit(out, True)
        else:
            print("数据根：%s" % out.get("data_root"))
            print("将纳入：%d 个文件 / %.2f MB；数据库 %d 个 / %.2f MB"
                  % (out.get("include_files", 0), (out.get("include_bytes") or 0) / 1048576.0,
                     out.get("include_dbs", 0), (out.get("db_bytes") or 0) / 1048576.0))
            print("排除目录：%d 个" % len(out.get("excluded_dirs") or []))
            for d in out.get("excluded_dirs") or []:
                print("  - %s（%s）" % (d["path"], d["reason"]))
            print("排除文件：%d 个" % len(out.get("excluded_files") or []))
            for f in out.get("excluded_files") or []:
                print("  - %s（%s）" % (f["path"], f["reason"]))
            print("密钥排除：%s" % (out.get("secrets_excluded") or []))
        return 0 if out.get("ok") else 1

    if args.cmd == "backup":
        out = db.backup(data_root=args.data_root, dest=args.dest, verify=not args.no_verify)
        _emit(out, args.json)
        return 0 if out.get("ok") else 1

    if args.cmd == "status":
        broot = db.backup_root(args.data_root, args.dest)
        last = db.latest_backup(broot)
        health = db.backup_state(args.data_root, args.dest, stale_days=args.stale_days)
        out = {"ok": True, "backup_root": broot, "latest": last, "state": health}
        if args.json:
            _emit(out, True)
        else:
            print("备份根：%s" % broot)
            labels = {"never": "从未备份", "failed": "上次备份失败",
                      "stale": "上次成功但已过期", "ok": "正常", "running": "进行中"}
            state = health.get("state")
            extra = ("（%s）" % health["error"]) if health.get("error") else ""
            print("备份状态：%s%s" % (labels.get(state, state), extra))
            if health.get("age_days") is not None:
                print("距上次成功：%.2f 天（过期阈值 %s 天）"
                      % (health["age_days"], health.get("stale_days")))
            print("最近成功备份：%s" % (last["name"] if last else "无"))
            if last:
                print("生成时间：%s；文件 %s 个"
                      % (last["generated_at"], (last.get("counts") or {}).get("files")))
        return 0

    if args.cmd == "verify":
        out = db.verify_backup(args.backup_dir)
        _emit(out, args.json)
        return 0 if out.get("ok") else 1

    if args.cmd == "restore":
        out = db.restore_backup(args.backup_dir, args.target, overwrite=args.overwrite,
                                dry_run=not args.apply)
        _emit(out, args.json)
        return 0 if out.get("ok") else 1

    if args.cmd == "prune":
        keep = args.keep if args.keep is not None else db.DEFAULT_KEEP
        broot = db.backup_root(args.data_root, args.dest)
        out = db.prune(broot, keep=keep, dry_run=not args.apply)
        if args.json:
            _emit(out, True)
        else:
            print("备份根：%s；共 %s 份，保留 %s 份"
                  % (broot, out.get("total"), out.get("keep")))
            print("模式：%s" % ("预演（未删除）" if out.get("dry_run") else "已执行删除"))
            for x in out.get("candidates") or []:
                print("  将删除：%s（%.2f MB）" % (x["name"], (x.get("bytes") or 0) / 1048576.0))
            print("预计释放：%.2f MB" % ((out.get("freed_bytes") or 0) / 1048576.0))
        return 0 if out.get("ok") else 1

    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
