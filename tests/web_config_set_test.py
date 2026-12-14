#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""web/config/set 嵌套路径保存回归测试。

[2026-10-26 修] 原来 config_set 只接受正好两段的路径（sec.key），
多段（带子表）的键会被静默 skip —— 于是「权限与安全」下的自动审批子项
（permission.auto.enabled / max_risk / dev / …）点完保存毫无反应、config.toml
永远不改，表现为「设置无法保存」。本测试锁定该行为：任意深度路径都应写入。

运行：python tests/web_config_set_test.py   （退出码 0 = 全通过）
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def main():
    from xlly_harness.server.routes_web import _apply_updates

    print("== 嵌套 + 类型推断 ==")
    cfg = {
        "permission": {"auto": {}},   # 子表存在但空
        "ui": {},
        "agent": {},
    }
    _apply_updates(cfg, {
        "permission.auto.enabled": False,    # 多段路径 + 字符串 bool
        "permission.auto.max_risk": "high",  # 多段 + 字符串（不应被转成其它类型）
        "permission.auto.dev": "true",       # 多段 + 字符串 true -> bool True
        "ui.theme": "light",                # 两段
        "agent.max_steps": "120",           # 两段 + 字符串 int
        "notify.on_done": None,             # None 应被跳过（不建键）
    })

    check("多段路径写入 permission.auto.enabled 且为 bool False",
          cfg.get("permission", {}).get("auto", {}).get("enabled") is False,
          repr(cfg.get("permission", {}).get("auto")))
    check("多段路径写入 permission.auto.max_risk 且保持字符串",
          cfg.get("permission", {}).get("auto", {}).get("max_risk") == "high",
          repr(cfg.get("permission", {}).get("auto")))
    check("字符串 'true' 推断为 bool True",
          cfg.get("permission", {}).get("auto", {}).get("dev") is True)
    check("两段路径写入 ui.theme",
          cfg.get("ui", {}).get("theme") == "light")
    check("字符串 '120' 推断为 int 120",
          cfg.get("agent", {}).get("max_steps") == 120,
          repr(cfg.get("agent", {}).get("max_steps")))
    check("None 值被跳过（notify 不应被建出）",
          "notify" not in cfg, repr(list(cfg.keys())))

    print("== 更深三层路径 + 新建中间层 ==")
    cfg2 = {}
    _apply_updates(cfg2, {
        "a.b.c.d": "deep",
        "a.b.e": 5,
    })
    check("四段路径写入 a.b.c.d",
          cfg2.get("a", {}).get("b", {}).get("c", {}).get("d") == "deep",
          repr(cfg2))
    check("同前缀另一键 a.b.e 也正确",
          cfg2.get("a", {}).get("b", {}).get("e") == 5, repr(cfg2))

    print("")
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for n in FAILS:
            print("  [!!] " + n)
        sys.exit(1)
    print("web/config/set 嵌套路径保存测试全部通过")


if __name__ == "__main__":
    main()
