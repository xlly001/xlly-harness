# -*- coding: utf-8 -*-
"""测试临时目录：清理失败要出声，没删净要判红（P0-12）。

背景
----
一批套件在 `_Env.__enter__` 里 `mkdtemp` 一个临时数据根、`__exit__` 里还原
`config.ROOT_DIR` 并 `shutil.rmtree(..., ignore_errors=True)`。两个缺陷叠在一起：

1. `ignore_errors=True` 把 Windows 上常见的「文件仍被句柄占用」吞成成功——
   目录留在盘上，测试照样绿；
2. 实参写的是**模块根**而不是**本次新建的 env 根**——`if False else self.old`
   两侧在求值时已经相等，于是 env 目录 100% 残留，模块根反而在第一个
   `__exit__` 就被删掉（同文件后续 `with` 块跑在已删路径上，断言可能在空目录上恒真）。

两条纪律（2026-11-14 定）
------------------------
1. **`__exit__` 里不许抛错。** 它在异常展开过程中执行，此刻抛错会盖掉正在传播的
   原始异常——把「本来就在失败」变成「失败原因被替换」，是最不该有的诊断污染。
   所以清理失败只在 stderr 留一行（路径 + errno），**不改变控制流**。
2. **「该删的真的删干净了」由独立探针判红**，而不是让清理代码自己喊：`track()`
   登记本次创建的每个目录，套件末尾 `assert_removed(check)` 统一核对。探针不在
   `__exit__` 里，也不看清理代码的返回值——清理说成功不算数，盘上没有了才算。

模块根（`XLLY_DATA` 指向的那个）由 `atexit` 在进程退出时删，本探针在进程内看不到
它是否真的消失；这一点由 `tests/tmp_gate.py`（C3 观察态门禁）在进程外核对。
"""
from __future__ import annotations

import errno
import os
import shutil
import stat
import sys

#: 本次进程内由 `track()` 登记的临时目录
_CREATED = []


def _force_readonly_retry(func, path, exc_info):
    """Windows 下 Git 对象常带只读位；仅对这类失败去只读并重试一次。"""
    try:
        if func in (os.unlink, os.remove) and not os.access(path, os.W_OK):
            os.chmod(path, stat.S_IWRITE)
            func(path)
            return
    except OSError:
        pass
    # 交给 rmtree_report 的外层 except 按原异常报告；不吞其他删除错误。
    raise exc_info[1]


def rmtree_report(path):
    """删 `path`；失败只在 stderr 留一行（路径 + errno），**绝不抛错**。

    专供 `__exit__` / `atexit` 使用：这两处抛错会盖掉正在传播的原始异常。
    Windows 只读文件先经 `_force_readonly_retry` 去只读再重试；被进程占用、
    权限不足等其他 OSError 仍如实报告，不能靠 ignore_errors 伪装删净。
    """
    if not path:
        sys.stderr.write("[tmpclean] rmtree: 空路径，已跳过\n")
        return
    try:
        shutil.rmtree(path, onerror=_force_readonly_retry)
    except FileNotFoundError:
        return                       # 已经不在了，等同成功
    except OSError as exc:
        code = errno.errorcode.get(exc.errno, str(exc.errno))
        sys.stderr.write("[tmpclean] rmtree 失败 path=%s errno=%s (%s)\n"
                         % (path, exc.errno, code))


def track(path):
    """登记本次创建的临时目录，交给进程尾部的独立探针核对。"""
    _CREATED.append(path)
    return path


def close_quiet():
    """关掉会挡住删目录的常驻日志与独立 SQLite 句柄。只在 `atexit` 里用。

    实测（Windows）：`logger` 的常驻写句柄一旦打开，`rmtree(模块根)` 就报
    `errno=13 / winerror=32`（共享冲突），整个模块根留在盘上。atexit 是 LIFO，
    所以本函数**后注册、先执行**：先关句柄，再让排队在后面的 `rmtree_report` 删根。

    两个日志句柄都锁在 `<根>/logs/` 下：主日志（`_FH`）与回合日志（`_TURN_FH`）。
    从未写过回合日志时 `_close_turn_handle()` 取到的是 `None`，是无副作用的空操作。
    `user_model.store` 的 SQLite 连接不在通用 `sqlite_conn` 登记表内，必须
    单独关闭；R157 的 `arch_cli` 曾因此留下 `user_model.db{-wal,-shm}`。
    R158 的 `arch_reflexion` 又证实 `episodic.db` 等连接由通用 `sqlite_conn`
    按路径复用，因此最后还要 `close_all()`，否则同样无法删除数据根。
    R171 的 `event_bus_backpressure` 复现 `events.db` 被独立常驻连接占用；
    `events.db` 不走通用 `sqlite_conn`，还必须单独调用 `events.db.close()`。
    R172 的 `agents_lang_handoff` 又复现 `history_db._CONN`：它同样独立于
    `sqlite_conn`；R175 起已有公开 `history_db.close()`，测试与服务关停共用。

    失败只记一行，不抛错——`atexit` 里抛错会污染退出码，且此时已没有可恢复的语义。
    """
    try:
        from xlly_harness import logger as _lg
        _lg._close_handle()
        _lg._close_turn_handle()              # 潜在缺口补口：当前 9 套件无 logger.turn() 调用
    except Exception as exc:                  # noqa: BLE001 —— 收尾路径不挑异常
        sys.stderr.write("[tmpclean] 关闭日志句柄失败：%r\n" % (exc,))
    try:
        from xlly_harness.memory.user_model import store as _ums
        _ums.close()
    except Exception as exc:                  # noqa: BLE001 —— 收尾路径不挑异常
        sys.stderr.write("[tmpclean] 关闭 user_model 连接失败：%r\n" % (exc,))
    try:
        from xlly_harness.storage import sqlite_conn as _sqc
        _sqc.close_all()
    except Exception as exc:                  # noqa: BLE001 —— 收尾路径不挑异常
        sys.stderr.write("[tmpclean] 关闭通用 SQLite 连接失败：%r\n" % (exc,))
    try:
        from xlly_harness.events import db as _events_db
        _events_db.close()
    except Exception as exc:                  # noqa: BLE001 —— 收尾路径不挑异常
        sys.stderr.write("[tmpclean] 关闭 events.db 连接失败：%r\n" % (exc,))
    try:
        from xlly_harness.storage import history_db as _history_db
        _history_db.close()
    except Exception as exc:                  # noqa: BLE001 —— 收尾路径不挑异常
        sys.stderr.write("[tmpclean] 关闭 history.db 连接失败：%r\n" % (exc,))


def assert_removed(check):
    """独立探针：本次登记的临时目录必须全部消失；没删净就记一行失败。

    `check` 是各套件自己的断言函数（签名 `check(name, cond, detail="")`）。
    只在正常收尾路径调用；探针本身不抛错、不影响清理。
    """
    leaks = [p for p in _CREATED if os.path.lexists(p)]
    del _CREATED[:]
    check("临时目录已删净（独立探针）", not leaks,
          ("残留 %d 个：%s" % (len(leaks), "、".join(leaks[:3]))) if leaks else "")
