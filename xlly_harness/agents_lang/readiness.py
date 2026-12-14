# -*- coding: utf-8 -*-
"""Fleet（分布式协作）就绪的可解释快照（2026-11-03）。

项目铁律：分布式**默认关闭**，文档不得把未开启的能力写成可用。此前 UI/自检
只有个"peers 数"，用户看不出「为什么 fleet 不可用」。这里给三态：

  · ready=True   —— 协议开着且名册里至少一个启用的 peer；
  · ready=False  —— 逐条说明原因（显式关闭 / 名册空）；
  · notes        —— 不阻断但影响体验的默认关闭项（discovery=off、
                    ARCH_FLEET_PEERS 空、GOAL_REMOTE_STEPS=0）。

只读、无网络（不探活 peer），可离线测试。
"""
from __future__ import annotations


def _cfg(key, default=None):
    """读配置（与 service._cfg 同口径：config 模块属性，不读 CFG 字典）。"""
    try:
        from .. import config
        return getattr(config, key, default)
    except Exception:                                        # noqa: BLE001
        return default


def readiness():
    """fleet 是否可用 + 为什么（默认关闭时如实说明，不假装可用）。"""
    from . import registry as R
    from . import service as S
    out = {"ready": False, "lang_enabled": False, "peers": 0,
           "peer_names": [], "discovery": "off", "arch_fleet_peers": "",
           "remote_steps": 0, "reasons": [], "notes": [],
           "enabled": False, "blocked": ""}
    try:
        out["lang_enabled"] = bool(S.enabled())
    except Exception:                                        # noqa: BLE001
        out["lang_enabled"] = False
    try:
        peers = R.list_peers(include_disabled=False)
        out["peers"] = len(peers)
        out["peer_names"] = [str(p.get("name") or "") for p in peers][:12]
    except Exception:                                        # noqa: BLE001
        out["reasons"].append("读 peer 名册失败（registry 异常）")
    try:
        from . import discovery as D
        out["discovery"] = str(
            _cfg("AGENTS_LANG_DISCOVERY", "") or "off").strip().lower() or "off"
    except Exception:                                        # noqa: BLE001
        out["discovery"] = "off"
    try:
        from .. import config as _c
        out["arch_fleet_peers"] = str(
            getattr(_c, "ARCH_FLEET_PEERS", "") or "")
        out["remote_steps"] = int(getattr(_c, "GOAL_REMOTE_STEPS", 0) or 0)
    except Exception:                                        # noqa: BLE001
        pass

    if not out["lang_enabled"]:
        out["reasons"].append(
            "AGENTS_LANG_ENABLED=false（设备间协作协议被显式关闭）")
    if out["peers"] == 0:
        out["reasons"].append(
            "名册里没有启用的 peer（AGENTS_LANG_PEERS 为空，也没有已发现的设备）")
    out["ready"] = bool(out["lang_enabled"] and out["peers"] > 0)
    out["enabled"] = out["ready"]
    if out["reasons"]:
        out["blocked"] = out["reasons"][0]
    if out["discovery"] in ("off", "", "none"):
        out["notes"].append(
            "discovery=off：不会自动发现设备，需要手动配置 peers")
    if not out["arch_fleet_peers"]:
        out["notes"].append(
            "ARCH_FLEET_PEERS 为空：fleet 架构不会主动分发任务（默认关闭）")
    if out["remote_steps"] <= 0:
        out["notes"].append(
            "GOAL_REMOTE_STEPS=0：目标模式不会把步骤放到远端执行（默认关闭）")
    return out
