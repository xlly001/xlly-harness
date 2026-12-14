# -*- coding: utf-8 -*-
"""MCP 外部 server 配置装配（全局 config + 可选项目级 .mcp.json）。

安全边界（重要）
----------------
· 项目级配置**默认不读**：克隆一个仓库不会因为里面放了 `.mcp.json` 就执行
  任意命令。必须显式 opt-in：
    - 环境变量 `XLLY_MCP_PROJECT=1`：读当前目录 `.mcp.json`
    - 或 `XLLY_MCP_CONFIG=<path>`：只读指定文件（仍只在 mcp.enabled=true 时生效）
· 文件最大 1MB；坏 JSON/形状不对只记日志、退回全局配置，不崩；
· 合并规则：同名项目项**覆盖**全局项，新名字追加（后者带 source=project 标记）。

格式（Claude 风格映射）：
    {"mcpServers": {"fs": {"command": "npx", "args": ["-y", "..."],
                           "env": {"K": "V"}}}}
也可以写成列表 `{"servers": [...]}`（与全局同构）。
"""
from __future__ import annotations

import json
import os

from .. import logger

MAX_PROJECT_BYTES = 1 << 20


def _project_path():
    explicit = os.environ.get("XLLY_MCP_CONFIG", "").strip()
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    if os.environ.get("XLLY_MCP_PROJECT", "").strip() in ("1", "true", "yes", "on"):
        return os.path.abspath(".mcp.json")
    return ""


def _read_project(path):
    """读项目级配置 -> [(name, spec, source)]；失败返回 []（只记日志）。"""
    if not path or not os.path.isfile(path):
        return []
    try:
        if os.path.getsize(path) > MAX_PROJECT_BYTES:
            logger.log(f"MCP 项目配置过大（>{MAX_PROJECT_BYTES} 字节），忽略：{path}")
            return []
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            data = json.load(f)
    except Exception as e:                                   # noqa: BLE001
        logger.log(f"MCP 项目配置读取失败（忽略）：{path}：{e}")
        return []
    out = []
    try:
        mapping = data.get("mcpServers")
        if isinstance(mapping, dict):
            for name, spec in mapping.items():
                if isinstance(spec, dict):
                    s = dict(spec)
                    s.setdefault("name", str(name))
                    out.append(dict(s, source="project"))
        seq = data.get("servers")
        if isinstance(seq, list):
            for spec in seq:
                if isinstance(spec, dict):
                    out.append(dict(spec, source="project"))
    except Exception as e:                                   # noqa: BLE001
        logger.log(f"MCP 项目配置形状不对（忽略）：{path}：{e}")
        return []
    return out


def load_servers(cfg):
    """全局 + 项目级合并后的 server 列表；mcp.enabled=false 时返回 []。"""
    m = cfg.get("mcp") or {}
    if not m.get("enabled"):
        return []
    servers = [dict(s, source=s.get("source") or "global")
               for s in (m.get("servers") or [])]
    by_name = {}
    for s in servers:
        by_name[str(s.get("name") or "")] = s
    for spec in _read_project(_project_path()):
        name = str(spec.get("name") or "")
        if not name:
            logger.log("MCP 项目配置里有条目缺 name，已忽略")
            continue
        if name in by_name:                                  # 同名：项目覆盖全局
            idx = servers.index(by_name[name])
            servers[idx] = spec
            by_name[name] = spec
            logger.log(f"MCP 项目配置覆盖同名 server：{name}")
        else:
            servers.append(spec)
            by_name[name] = spec
    return servers
