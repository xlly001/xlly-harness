# -*- coding: utf-8 -*-
"""MCP 配置自检（doctor 用，不启动子进程）。

检查 mcp.enabled / servers 列表的静态合法性：
  · command 缺失或不可执行（绝对路径看存在；裸名走 shutil.which）；
  · name 缺失/重复；args/env 类型不对。
不校验远端协议（那要真连，doctor 不做副作用操作）；运行期连接状态看
`mcp.tools.mcp_status()`（/v1/status.runtime.mcp）。
"""
from __future__ import annotations

import os
import shutil


def _command_ok(cmd):
    cmd = str(cmd or "").strip()
    if not cmd:
        return False, "command 为空"
    if os.path.isabs(cmd) or os.sep in cmd or "/" in cmd:
        if not os.path.isfile(cmd):
            return False, "command 不存在：%s" % cmd
        if os.name != "nt" and not os.access(cmd, os.X_OK):
            return False, "command 不可执行：%s" % cmd
        return True, cmd
    if shutil.which(cmd) is None:
        return False, "command 不在 PATH：%s" % cmd
    return True, cmd


def check_mcp(cfg=None):
    """返回检查项列表：[{"name","ok","detail","suggestion"}]。"""
    if cfg is None:
        from .. import config_loader
        cfg = config_loader.load()
    mcp = (cfg or {}).get("mcp") or {}
    if not mcp.get("enabled"):
        return [{"name": "MCP", "ok": True,
                 "detail": "未启用（mcp.enabled=false）"}]
    servers = mcp.get("servers") or []
    if not isinstance(servers, list):
        return [{"name": "MCP", "ok": False, "detail": "mcp.servers 不是数组",
                 "suggestion": "改成 [[mcp.servers]] 数组"}]
    if not servers:
        return [{"name": "MCP", "ok": True, "detail": "已启用但未配置 server"}]
    problems, names = [], []
    for i, spec in enumerate(servers):
        if not isinstance(spec, dict):
            problems.append("第 %d 个不是表" % (i + 1))
            continue
        name = str(spec.get("name") or "").strip()
        if not name:
            problems.append("第 %d 个缺 name" % (i + 1))
        elif name in names:
            problems.append("name 重复：%s" % name)
        else:
            names.append(name)
        ok, why = _command_ok(spec.get("command"))
        if not ok:
            problems.append("%s：%s" % (name or "第 %d 个" % (i + 1), why))
        if not isinstance(spec.get("args") or [], list):
            problems.append("%s：args 不是数组" % (name or i + 1))
        if not isinstance(spec.get("env") or {}, dict):
            problems.append("%s：env 不是表" % (name or i + 1))
    allow = os.environ.get("XLLY_MCP_ALLOW", "").strip()
    try:
        n = len(mcp.get("servers") or [])
    except TypeError:
        n = 0
    detail = "server %d 个；放行清单 %s" % (n, "开" if allow else "关")
    if problems:
        return [{"name": "MCP", "ok": False,
                 "detail": detail + "；" + "；".join(problems[:5]),
                 "suggestion": "修正 config.toml 的 [mcp] 配置后重试"}]
    return [{"name": "MCP", "ok": True, "detail": detail}]
