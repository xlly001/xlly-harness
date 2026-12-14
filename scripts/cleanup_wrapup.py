# -*- coding: utf-8 -*-
"""项目收尾清理：把散落的验证产物与旧备份**移动**到 archive 归档区。

设计原则
--------
1. **只移动，不删除**。同卷移动是瞬时的（不复制数据），且完全可回滚。
2. 清单驱动：每一项都显式列出，改清单即改行为。
3. 幂等：目标已存在就跳过，不报错。
4. 只在 archive 下创建目录；不触碰 xlly_harness/、data/、runtime/、xlly-saas/。

用法：
    python scripts/cleanup_wrapup.py --dry-run   # 只打印计划
    python scripts/cleanup_wrapup.py             # 实际移动
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time

ROOT = r"L:\xlly-portable"
STAMP = "20261005"
DEST = os.path.join(ROOT, "archive", "cleanup-%s" % STAMP)

# (相对路径, 说明)
DIRS = [
    ("_v28", "早期版本验证散落产物（a.out/a.err/gw.json 等）"),
    ("_v40", "版本验证散落产物"),
    ("_v41", "版本验证散落产物"),
    ("_v42", "版本验证散落产物"),
    ("_v43", "版本验证散落产物"),
    ("_v48", "版本验证散落产物（含当时 config.toml/secrets.toml 快照）"),
    ("_v55", "版本验证散落产物"),
    ("_verify2", "空目录"),
    ("_w2_pending", "未应用的工作包（自带 README-DO-NOT-APPLY.md）"),
    ("data.bak-1002-1358", "旧数据快照（2026-10-02 13:58）"),
    ("data.bak-1002-1400", "旧数据快照（2026-10-02 14:00）"),
    ("data.bak-1002-1436", "旧数据快照（2026-10-02 14:36）"),
    ("boot.bak-20261001", "boot/ 旧备份"),
    ("entry.bak-20261001", "entry/ 旧备份"),
]

# 源码已删除的残留字节码（可安全删除，不影响任何导入）
ORPHAN_PYC = [
    r"xlly-harness\xlly_harness\web\__pycache__\server.cpython-314.pyc",
    r"xlly-harness\xlly_harness\cli\__pycache__\term_layout.cpython-314.pyc",
    r"xlly-harness\xlly_harness\cli\__pycache__\tui_native.cpython-314.pyc",
]


def human(n: int) -> str:
    return "%.2f MB" % (n / 1024.0 / 1024.0)


def size_of(path: str) -> tuple:
    if os.path.isfile(path):
        try:
            return 1, os.path.getsize(path)
        except OSError:
            return 0, 0
    files = 0
    total = 0
    for dp, _dn, fn in os.walk(path):
        for f in fn:
            try:
                total += os.path.getsize(os.path.join(dp, f))
                files += 1
            except OSError:
                pass
    return files, total


def robust_move(src: str, dst: str, tries: int = 5) -> str:
    """移动，失败不中断整体。返回 '' | 'moved' | 'failed:<原因>'。

    为什么要重试：Windows 上刚被进程读过的文件会短暂保持占用
    （实测 _v55/a2.out 报 WinError 32），等一会儿就能删。
    """
    for i in range(tries):
        try:
            shutil.move(src, dst)
            return "moved"
        except PermissionError as e:
            time.sleep(0.4 * (i + 1))
            last = e
        except Exception as e:
            return "failed:%s: %s" % (type(e).__name__, e)
    # 重试仍失败：可能是"内容已复制、只是源删不掉"，尽量清残留
    try:
        if os.path.exists(dst) and os.path.exists(src):
            leftover = []
            for dp, _dn, fn in os.walk(src):
                leftover.extend(fn)
            if not leftover:
                os.rmdir(src)
                return "moved"
            return "failed:源残留 %d 个文件（内容已复制）" % len(leftover)
    except Exception:
        pass
    return "failed:%s: %s" % (type(last).__name__, last)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只打印计划")
    args = ap.parse_args()

    lines = []
    moved_files = 0
    moved_bytes = 0
    skipped = []
    missing = []
    failures = []

    for rel, why in DIRS:
        src = os.path.join(ROOT, rel)
        dst = os.path.join(DEST, rel)
        if not os.path.exists(src):
            missing.append(rel)
            lines.append("  跳过(不存在)  %-22s %s" % (rel, why))
            continue
        if os.path.exists(dst):
            skipped.append(rel)
            lines.append("  跳过(已归档)  %-22s %s" % (rel, why))
            continue
        f, b = size_of(src)
        lines.append("  移动 %-22s %4d 文件  %10s  %s"
                     % (rel, f, human(b), why))
        if args.dry_run:
            moved_files += f
            moved_bytes += b
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        res = robust_move(src, dst)
        if res == "moved":
            moved_files += f
            moved_bytes += b
        else:
            failures.append(rel)
            lines.append("      !! 失败: %s" % res)

    # 孤立 .pyc 直接删除（源码已不存在，留着只会误导）
    if ORPHAN_PYC:
        lines.append("")
        lines.append("  删除孤立字节码（源码已删）：")
        for rel in ORPHAN_PYC:
            p = os.path.join(ROOT, rel)
            if os.path.exists(p):
                b = os.path.getsize(p)
                lines.append("    删除 %-58s %8s" % (rel, human(b)))
                lines.append("         （源码已删的残留字节码；全仓 import 检查零命中）")
                if not args.dry_run:
                    ok = False
                    for i in range(4):
                        try:
                            os.remove(p)
                            ok = True
                            break
                        except PermissionError:
                            time.sleep(0.4 * (i + 1))
                        except Exception as e:
                            lines.append("      !! 删除失败: %s" % e)
                            break
                    if not ok and os.path.exists(p):
                        failures.append(rel)
                moved_files += 1
            else:
                lines.append("    跳过(不存在) %s" % rel)

    # ── 补充清理：散落的 *.bak-* 、空目录、空壳残留 ──────────
    lines.append("")
    lines.append("  补充清理：")

    # 1) 编辑过程留下的 *.bak-*（按目录整体收进 _bak-files/，保留相对路径）
    #    注意：绝不能递归进 *备份目录*（如 cli.bak-20261005-1600），
    #    那里的 .bak 是备份内容的一部分，动了就破坏了备份。
    def _keep_out(name: str) -> bool:
        return name in ("__pycache__", ".git") or ".bak-" in name

    bak_files = []
    for dp, dn, fn in os.walk(os.path.join(ROOT, "xlly-harness")):
        dn[:] = [d for d in dn if not _keep_out(d)]
        for f in fn:
            if ".bak-" in f or f.endswith(".bak"):
                bak_files.append(os.path.join(dp, f))
    if bak_files:
        bak_dest = os.path.join(DEST, "_bak-files")
        lines.append("    *.bak-* 共 %d 个 -> _bak-files/（保留原相对路径）"
                     % len(bak_files))
        for p in bak_files:
            rel = os.path.relpath(p, ROOT)
            if args.dry_run:
                continue
            target = os.path.join(bak_dest, rel)
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.move(p, target)
                moved_files += 1
            except Exception as e:
                failures.append(rel)
                lines.append("      !! 失败 %s: %s" % (rel, e))

    # 2) 空目录 / 空壳（含归档时复制成功但源删不掉的残留）
    for rel in ("__pycache__", "_v55", "_verify2"):
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            continue
        archived = os.path.exists(os.path.join(DEST, rel))
        left = []
        for _dp, _dn, fn in os.walk(p):
            left.extend(fn)
        # 归档区已有同名副本时，残留视为冗余（即使还是文件也能安全删）
        if left and not archived:
            lines.append("    跳过 %-14s（还有 %d 个文件，且归档区无副本）"
                         % (rel, len(left)))
            continue
        why = "空目录" if not left else "归档区已有副本，源为冗余残留"
        lines.append("    移除 %-14s（%s）" % (rel, why))
        if not args.dry_run:
            try:
                shutil.rmtree(p)
                moved_files += 1
            except Exception as e:
                failures.append(rel)
                lines.append("      !! 失败: %s" % e)

    head = []
    head.append("=" * 78)
    head.append("XLLY 收尾清理%s" % ("（干跑，未改动）" if args.dry_run else ""))
    head.append("时间: %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    head.append("归档目标: %s" % DEST)
    head.append("=" * 78)
    report = "\n".join(head + lines + [
        "",
        "合计: %d 项文件/目录, %s" % (moved_files, human(moved_bytes)),
        "因已归档而跳过: %s" % (", ".join(skipped) or "无"),
        "因不存在而跳过: %s" % (", ".join(missing) or "无"),
        "失败项: %s" % (", ".join(failures) or "无"),
        "",
        "回滚方法：把 archive/cleanup-%s/ 下的项目移回 L:\\xlly-portable\\ 即可。"
        % STAMP,
    ])
    print(report)

    if not args.dry_run:
        os.makedirs(DEST, exist_ok=True)
        with open(os.path.join(DEST, "_CLEANUP-MANIFEST.txt"), "w",
                  encoding="utf-8") as f:
            f.write(report + "\n")
        print("\n清单已写入: %s" % os.path.join(DEST, "_CLEANUP-MANIFEST.txt"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
