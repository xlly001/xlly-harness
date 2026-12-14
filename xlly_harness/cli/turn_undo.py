# -*- coding: utf-8 -*-
"""`/rollback --turn` 的实现：列出 / 预览 / 回滚每轮文件快照。

分工（避免和整包备份混淆）：
    /rollback <name>            整包备份回滚（cli/upgrade_cmd.do_rollback）
    /rollback --turn            列出最近的每轮快照
    /rollback --turn last       预览最近一轮会改回什么（不写盘）
    /rollback --turn <id>       真的回滚到该轮开始前
    /rollback --turn <id> --yes 跳过确认

快照本体在 `agent/turn_snapshot.py`，由 `agent/loop.py` 在**工具执行前**写入。
"""
from __future__ import annotations

import os


class _Safe:
    """颜色取值兜底。

    [2026-10-05] 颜色常量在 `xlly_harness.ui.C`（turn_render 用的就是它），
    **不在** `cli/color.py`（那个模块只有 CMAPS/THEMES/_RST）。
    而且非 TTY 下这些值本来就是空串 —— 所以取值一律 getattr 兜底，
    绝不让一句 print 因为缺个颜色名而抛 AttributeError。
    """

    def __init__(self, mod=None):
        self._m = mod

    def __getattr__(self, name):
        try:
            return getattr(self._m, name, "") if self._m else ""
        except Exception:
            return ""


def _c():
    try:
        from ..ui import C
        return _Safe(C)
    except Exception:
        return _Safe(None)


def _show_list(C):
    from ..agent import turn_snapshot as TS
    snaps = TS.list_snapshots()
    print()
    if not snaps:
        print("  %s暂无每轮快照。%s" % (C.DIM, C.RESET))
        print("  %s（agent 每次调用写工具前会自动留存；" % C.DIM)
        print("    不是整包备份 —— 那个用 /backups 看）%s" % C.RESET)
        print()
        return
    print("  最近 %d 轮快照（新 -> 旧）：" % len(snaps))
    for s in snaps[:15]:
        print("    %-28s %s  %s 个文件" %
              (s["turn"], s.get("time", ""), s["n"]))
    print()
    print("  %s回滚：/rollback --turn <id>     预览：/rollback --turn last%s"
          % (C.DIM, C.RESET))
    print("  %s根目录：%s%s" % (C.DIM, TS.snapshot_root(), C.RESET))
    print()


def handle(arg: str = "") -> None:
    C = _c()
    arg = (arg or "").strip()
    try:
        from ..agent import turn_snapshot as TS
    except Exception as e:
        print("  %s✗ 快照模块不可用：%s%s" % (C.RED2, e, C.RESET))
        return

    # 无参数 / list -> 列表
    if not arg or arg in ("list", "ls", "-l", "--list"):
        _show_list(C)
        return

    yes = "--yes" in arg or "-y" in arg
    arg = arg.replace("--yes", "").replace("-y", "").strip()

    # last -> 最近一轮
    if arg in ("last", "latest", "-1"):
        s = TS.last_snapshot()
        if not s:
            print("  %s暂无快照%s" % (C.DIM, C.RESET))
            return
        arg = s["turn"]

    # 预览（默认**先预览**，要真回滚得加 --yes）
    res = TS.restore_turn(arg, dry_run=not yes)
    if res["errors"] and not res["restored"] and not res["deleted"]:
        for e in res["errors"]:
            print("  %s✗ %s%s" % (C.RED2, e, C.RESET))
        print("  %s用 /rollback --turn 看可用轮次%s" % (C.DIM, C.RESET))
        return

    mode = "将恢复" if res["dry_run"] else "已恢复"
    print()
    print("  轮次：%s" % arg)
    print("  %s %d 个文件，删除 %d 个本轮新建的文件"
          % (mode, res["restored"], res["deleted"]))
    if res["dry_run"]:
        print("  %s（这是预览，没有写盘。确认无误后加 --yes 执行）%s"
              % (C.DIM, C.RESET))
    else:
        print("  %s✓ 回滚完成%s" % (C.GREEN, C.RESET))
    for m in res.get("missing", []):
        print("  %s! 备份缺失，未恢复：%s%s" % (C.ORANGE, m, C.RESET))
    for e in res.get("errors", []):
        print("  %s✗ %s%s" % (C.RED2, e, C.RESET))
    print()


def status_line() -> str:
    """给 /status 用的一行摘要。"""
    try:
        from ..agent import turn_snapshot as TS
        return TS.summarize()
    except Exception:
        return "无快照"
