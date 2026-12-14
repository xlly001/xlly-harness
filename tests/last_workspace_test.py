# -*- coding: utf-8 -*-
"""「默认工作区 = 上一次打开的」回归。

[2026-10-31 用户要求] 原实现把 STATE["workspace"] 硬编码成 "default"，
进程重启就回到 default，用户每次都得手动切回去。现在读 workspaces.json
的 `last`。本测试锁四件事：
  1. last 指向存在的工作区 -> 启动就用它；
  2. last 指向已被删掉的工作区 -> 回退 default（不能起不来）；
  3. 没有 last 字段（老文件）-> 回退 default；
  4. 文件损坏/不存在 -> 回退 default（绝不让启动炸）。

运行：python tests/last_workspace_test.py
"""
import io
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness import config                      # noqa: E402
from xlly_harness.state import _initial_workspace    # noqa: E402

_ok = [0]
_bad = []


def check(name, cond, detail=""):
    if cond:
        _ok[0] += 1
        print("  [ok] %s  %s" % (name, detail))
    else:
        _bad.append(name)
        print("  [!!] %s  %s" % (name, detail))


def write_ws(payload):
    p = os.path.join(config.ROOT_DIR, "workspaces.json")
    with io.open(p, "w", encoding="utf-8") as f:
        if isinstance(payload, str):
            f.write(payload)
        else:
            json.dump(payload, f, ensure_ascii=False)


tmp = tempfile.mkdtemp(prefix="xlly-ws-test-")
old_root = config.ROOT_DIR
try:
    config.ROOT_DIR = tmp

    # 1) last 指向存在的工作区
    write_ws({"last": "beta", "workspaces": {"default": {}, "beta": {}}})
    check("last 存在时就用 last", _initial_workspace() == "beta",
          repr(_initial_workspace()))

    # 2) last 指向已删掉的工作区
    write_ws({"last": "ghost", "workspaces": {"default": {}, "beta": {}}})
    check("last 指向已删工作区时回退 default",
          _initial_workspace() == "default", repr(_initial_workspace()))

    # 3) 老文件没有 last
    write_ws({"workspaces": {"default": {}, "beta": {}}})
    check("没有 last 时回退 default",
          _initial_workspace() == "default", repr(_initial_workspace()))

    # 4) 文件损坏
    write_ws("{ 这不是 json")
    check("文件损坏时回退 default",
          _initial_workspace() == "default", repr(_initial_workspace()))

    # 5) 文件不存在
    os.remove(os.path.join(tmp, "workspaces.json"))
    check("文件不存在时回退 default",
          _initial_workspace() == "default", repr(_initial_workspace()))
finally:
    config.ROOT_DIR = old_root
    shutil.rmtree(tmp, ignore_errors=True)

print()
if _bad:
    print("失败 %d 项：%s" % (len(_bad), _bad))
    sys.exit(1)
print("默认工作区（上次打开）回归全部通过（%d 项）" % _ok[0])
