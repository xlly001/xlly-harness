# -*- coding: utf-8 -*-
r"""agent's lang 的路由排序（router）：**纯函数**，零网络、零全局可变状态。

[2026-10-17 新增·v2 M2「能力清单与路由」] 对应设计稿 §5.2.2。

这是**建议不是命令**：模型/架构层拿它当决策依据，最终选谁仍由显式指定覆盖
（`peer_task name=`）——路由不替用户做决定。

评分（全部写进 reasons，可解释）：
  · 标签命中 +3/个（need_tags 与 caps.tools.tags 的交集）
  · caps 新鲜（ts 距今 < 300s）+2
  · 空闲（busy 为空）+2（prefer_idle=False 时不参与评分）
  · 版本与本机一致 +1
  · caps 缺失 -1（不撒谎：没数据就是没数据）

排除（也返回，score=None，让调用方看得见"为什么没推荐它"）：
  · enabled=False（名册里停用）/ cancelled=True（对端已取消/空转）/
    online=False（调用方探活失败）

同分按名册出现顺序（稳定排序）。
"""
from __future__ import annotations

import time

CAP_FRESH_SECONDS = 300
_TAG_SCORE = 3
_FRESH_SCORE = 2
_IDLE_SCORE = 2
_VERSION_SCORE = 1
_NO_CAPS_PENALTY = -1


def _caps_tags(caps: dict) -> list:
    try:
        tools = caps.get("tools")
        tags = tools.get("tags") if isinstance(tools, dict) else None
        return [str(t) for t in (tags or [])]
    except Exception:                                            # noqa: BLE001
        return []


def rank_peers(peers: list, caps_by_name: dict, need_tags=(), prefer_idle: bool = True,
               now: float = None) -> list:
    """给名册排个序。返回 [{name, score, reasons, excluded}]，降序稳定排序。

    `now` 可注入（假时钟测试用）；默认取真实时间。
    """
    try:
        now_ts = float(now if now is not None else time.time())
    except (TypeError, ValueError):
        now_ts = 0.0
    lv = ""
    try:
        from .. import __version__
        lv = str(__version__)
    except Exception:                                            # noqa: BLE001
        pass
    need = [str(t).strip() for t in (need_tags or []) if str(t).strip()]

    out = []
    for p in (peers or []):
        p = p or {}
        name = str(p.get("name") or "")
        if not p.get("enabled", True):
            out.append({"name": name, "score": None, "reasons": ["排除：名册里已停用"],
                        "excluded": "已停用"})
            continue
        if p.get("cancelled"):
            out.append({"name": name, "score": None, "reasons": ["排除：对端已取消/空转"],
                        "excluded": "已取消"})
            continue
        if p.get("online") is False:
            out.append({"name": name, "score": None, "reasons": ["排除：探活失败（离线）"],
                        "excluded": "离线"})
            continue
        score = 0
        reasons = []
        caps = caps_by_name.get(name) if isinstance(caps_by_name, dict) else None
        if not isinstance(caps, dict) or not caps:
            score += _NO_CAPS_PENALTY
            reasons.append("缺 caps（没问过或对端老版本，-1）")
        else:
            tags = _caps_tags(caps)
            hits = [t for t in need if t in tags]
            if hits:
                score += _TAG_SCORE * len(hits)
                reasons.append("标签命中：%s（+%d）" % (",".join(hits),
                                                      _TAG_SCORE * len(hits)))
            try:
                ts = float(caps.get("ts") or 0)
            except (TypeError, ValueError):
                ts = 0.0
            if ts and (now_ts - ts) < CAP_FRESH_SECONDS:
                score += _FRESH_SCORE
                reasons.append("caps 新鲜（+%d）" % _FRESH_SCORE)
            if prefer_idle:
                busy = str(caps.get("busy") or "")
                if not busy:
                    score += _IDLE_SCORE
                    reasons.append("空闲（+%d）" % _IDLE_SCORE)
                else:
                    reasons.append("正忙：%s" % busy[:40])
            ver = str(caps.get("version") or "")
            if ver and lv and ver == lv:
                score += _VERSION_SCORE
                reasons.append("版本一致（+%d）" % _VERSION_SCORE)
            elif ver and lv and ver != lv:
                reasons.append("版本漂移：%s ≠ %s" % (ver, lv))
        out.append({"name": name, "score": score, "reasons": reasons, "excluded": ""})

    included = [r for r in out if r["score"] is not None]
    excluded = [r for r in out if r["score"] is None]
    included.sort(key=lambda r: -r["score"])          # 稳定：同分保持名册顺序
    return included + excluded
