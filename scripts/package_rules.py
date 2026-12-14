#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打包链公共口径：生成物目录黑名单 + 跟踪清单来源。

为什么单独成一个文件：
- 三条打包链各自维护目录遍历黑名单——根仓 `scripts/build.py` 的 `_select()`、
  本目录 `build_win_package.py` 的 `_ignore()`、`xlly_pack.stage()` 的
  `copy_tree()`。`docs/eval` 这类「测试跑一次就整份重写」的生成物目录，
  三条链原先没有任何一条认得，于是评测报告会被卷进发行物，且移出后又会再生。
- 现在排除口径只在这里定义一次：**以后新增同类生成物目录，只需往
  `GENERATED_DOC_DIRS` 加一项**，三条链同时生效，不用逐脚本复制黑名单。

口径说明：
- `GENERATED_DOC_DIRS` 只作用于 `docs/` 下的一级子目录名。
  `evidence` 是仓库内构建/验收证据（进包会造成「改证据就得重打包」的自指），
  `eval` 是测试生成物（`tests/eval_pn.py` 会重写）。两者都不进发行物。
- `tracked_files()` 是「包内来源」的唯一真值来源：调用方据此判断包内文件
  是否来自 Git 跟踪清单，而不是来自磁盘上恰好存在的东西。
"""
from __future__ import annotations

import os
import subprocess


#: `docs/` 下不进发行物的一级子目录（生成物 / 仓库内证据）
GENERATED_DOC_DIRS = ("evidence", "eval")


def tracked_files(repo_root: str) -> list[str]:
    """返回 `repo_root` 所在 Git 仓库的**已跟踪**文件（仓库根相对、POSIX 分隔）。

    取的是索引（`git ls-files`），不是工作区遍历：未被跟踪的临时目录、`.bak-*`、
    gitignore 掉的缓存都不会出现在结果里。git 不可用或不在仓库内时**显式报错**，
    不静默退回目录遍历——否则「来源=跟踪清单」的保证会无声消失。
    """
    proc = subprocess.run(["git", "ls-files", "-z", "--full-name"],
                          cwd=repo_root, capture_output=True)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError("git ls-files 失败（cwd=%s）：%s" % (repo_root, detail))
    out = []
    for item in proc.stdout.split(b"\x00"):
        if not item:
            continue
        out.append(os.fsdecode(item).replace("\\", "/"))
    return out
