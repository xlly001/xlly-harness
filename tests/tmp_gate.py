# -*- coding: utf-8 -*-
"""临时目录增量门禁（**观察态：只报告，不判红**）。

判据
----
    S0 = snapshot(roots)        # 套件启动前
    S1 = snapshot(roots)        # 套件退出后（finally —— 三个 return 全经过）
    leaks = (S1 \\ S0)                              # 本次新建且未清理 → 报
          ∪ { n : n ∈ S0 ∩ S1 且创建时刻变了 }       # 同名重建 → 报
    # 反向不判：n ∈ S0 且 n ∉ S1 → 静默（顺手清掉历史垃圾，不罚）

身份判据
--------
Windows 的 `st_ctime` 是**创建时间**，目录删掉后同名重建必然换一个创建时刻，
所以「同名 ≠ 同一个对象」用创建时刻就能判。真实 `st_ino` 用
`os.stat(..., follow_symlinks=False)` 取——`DirEntry.stat()` 在 Windows 上
`st_ino` 恒为 0（实测 `adb.log` → 0 vs 1688849860468072），靠它判不出重建。

为什么快照不全量走 os.stat
--------------------------
本机 `runtime/tmp` 顶层 22.5k 条，全量 `os.stat` 实测 **1.94s/次**；每套件前后
各一次、QUICK 约 150 套件，就是额外十分钟。而 `st_ino` **只有交集需要**：新增
名字不需要（本来就要报），消失名字不需要（本来就不罚）。所以 S0/S1 只取
scandir 的 `(is_dir, ctime_ns)`（实测 9ms/次，且 ctime_ns 与 os.stat 完全一致），
交集里的名字再按需 `os.stat` 取真 ino 作为输出证据。

为什么只判增量
--------------
全树仍有大量历史泄漏（无清理点），判总量或直接判红会满屏红，反而看不出
「谁在新增」。翻成判红的条件写在提交信息里：**族名棘轮归零之后**。

观测范围
--------
同时看两个根：子进程的 `TMPDIR`（便携根 `runtime/tmp`）与仓库自己的
`runtime/tmp`——`session-lease/lease-data-*` 建在后者，只看 TMPDIR 会漏。
非 mkdtemp 形态（无 8 位随机尾）的目录按「静态容器」展开一级子项，
否则 `lease-data-*` 这类二级目录永远看不见。
"""
import os
import re
import stat

# mkdtemp 命名 = 前缀 + 8 位 [a-z0-9_] 随机尾
_RAND_TAIL = re.compile(r"[a-z0-9_]{8}$")
# 单容器子项上限：实测最大容器 221 项（tui-restore），2000 足够；超限截断，
# 只影响该容器内部新子项的可见性，不会误报。
_CONTAINER_CAP = 2000


def _mkdtemp_shaped(name: str) -> bool:
    return bool(_RAND_TAIL.search(name))


def _add_entries(snap: dict, label: str, path: str, prefix: str = "",
                 cap: int | None = None) -> list:
    """把一个目录的一级条目记进快照。返回条目表（供容器展开复用）。

    `cap` 只用于**容器展开**；顶层必须全量——实测顶层 22.5k 条，若被 2000
    截断，`xlly-*`（按字典序靠后）会被整族漏掉。
    """
    try:
        entries = list(os.scandir(path))
    except OSError:
        return []
    picked = entries if cap is None else entries[:cap]
    for e in picked:
        try:
            st = e.stat(follow_symlinks=False)   # 便宜；st_ino 在 Windows 恒 0
        except OSError:
            continue
        snap[f"{label}:{prefix}{e.name}"] = (
            e.is_dir(follow_symlinks=False), st.st_ctime_ns)
    return entries


def snapshot(roots: list) -> dict:
    """roots = [(label, 绝对路径), ...] → {key: (is_dir, ctime_ns)}。"""
    snap = {}
    for label, root in roots:
        if not root or not os.path.isdir(root):
            continue
        entries = _add_entries(snap, label, root)
        for e in entries[:_CONTAINER_CAP]:
            try:
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir and not _mkdtemp_shaped(e.name):
                _add_entries(snap, label, e.path, e.name + "/",
                             cap=_CONTAINER_CAP)
    return snap


def _resolve(roots: list, key: str) -> str:
    """把快照 key 还原成绝对路径（key = "label:相对名"，容器子项用 "/"）。"""
    label, _, rest = key.partition(":")
    for lab, root in roots:
        if lab == label:
            return os.path.join(root, *rest.split("/"))
    return ""


def _ino(path: str):
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return None
    return st.st_ino


def diff(roots: list, before: dict, after: dict) -> list:
    """返回 [(key, kind, is_dir, ino)]；kind ∈ {"新增", "重建"}。"""
    leaks = []
    for key in sorted(set(after) - set(before)):
        is_dir, _ct = after[key]
        leaks.append((key, "新增", is_dir, _ino(_resolve(roots, key))))
    for key in sorted(set(before) & set(after)):
        if before[key][1] == after[key][1]:
            continue          # 创建时刻没变 → 同一个对象
        is_dir, _ct = after[key]
        leaks.append((key, "重建", is_dir, _ino(_resolve(roots, key))))
    return leaks


def report(suite: str, roots: list, before: dict) -> list:
    """对套件跑后的临时根取 S1，与 S0 差分并打印。**不改任何 rc**。

    无新增 → 完全静默（本就不留目录的套件必须没有输出）。
    """
    leaks = diff(roots, before, snapshot(roots))
    if not leaks:
        return []
    rebuilt = sum(1 for _k, kind, _d, _i in leaks if kind == "重建")
    print("[门禁·观察] %s 临时根新增 %d 项（其中同名重建 %d）"
          % (suite, len(leaks), rebuilt), flush=True)
    for key, kind, is_dir, ino in leaks:
        print("    %s %s %s%s"
              % ("[~]" if kind == "重建" else "[+]",
                 "[dir]" if is_dir else "[file]",
                 key,
                 "" if ino is None else "  ino=%d" % ino),
              flush=True)
    return leaks
