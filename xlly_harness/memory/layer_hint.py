# -*- coding: utf-8 -*-
"""记忆**写入分层助手**（2026-11-03）：帮 agent 把记忆写对层、少写重复。

背景：四层记忆（session/workspace/project/user）用得对不对，直接决定"换个
对话还找不找得到" —— 写进 session 的项目约定开新对话就没了。模型常犯两类错：
  ① 把项目事实写成 session（丢失），或把临时信息写成 user（跨项目污染）；
  ② 同一个 key 在不同层各写一份，检索时互相打架。
本模块给纯规则建议（不调模型）：
  · `suggest_layer(key, value)`：按关键词打分给层 + 置信度 + 理由；
  · `similar_memories(key, value)`：找"已有相似记忆"（归一化后相等/包含/近拼写），
    用于去重提示（**只提示，不自动删**）。
"""
from __future__ import annotations

import re

#: 各层关键词（出现即加分；中文按子串、英文按词）
_LAYER_WORDS = {
    "user": ("偏好", "喜欢", "习惯", "称呼", "叫我", "用户", "回答风格",
             "语气", "语言", "中文", "英文", "简洁", "详尽", "persona"),
    "project": ("项目", "仓库", "代码", "构建", "测试", "依赖", "版本", "目录",
                "路径", "函数", "接口", "协议", "约定", "技术栈", "部署",
                "命令", "脚本", "配置", "模块", "架构", "repo", "build",
                "test", "config", "api", "module"),
    "workspace": ("工作区", "便携", "盘", "环境", "当前任务", "进展", "进行中",
                  "分支", "目录结构", "workspace", "workspace:"),
    "session": ("本次", "这轮", "刚才", "临时", "下一步", "当前对话", "这次",
                "暂时", "先记", "session"),
}
#: 默认层（中性内容）：放 session 最安全 —— 不会把临时信息污染到 user/project
DEFAULT_LAYER = "session"


def _norm(text):
    return re.sub(r"[\s:：,，。.\-_/]+", "", str(text or "").lower())


def suggest_layer(key, value=""):
    """给 (key, value) 推荐层；返回 {layer, confidence, reasons, alternatives}。"""
    text = "%s %s" % (str(key or ""), str(value or ""))
    low = text.lower()
    scores = {layer: 0 for layer in _LAYER_WORDS}
    reasons = []
    for layer, words in _LAYER_WORDS.items():
        hit = [w for w in words if w.lower() in low]
        if hit:
            scores[layer] += len(hit)
            reasons.append("%s层命中：%s" % (layer, "、".join(hit[:3])))
    best = max(scores.items(), key=lambda kv: kv[1])
    layer, score = best
    total = sum(scores.values())
    if score == 0:
        layer = DEFAULT_LAYER
        confidence = 0.3
        reasons.append("没有明显线索，默认放 session（换对话就没了，适合临时信息）")
    else:
        # 置信度：命中数 1 -> 0.6；2 -> 0.75；>=3 -> 0.9；再乘"领先度"
        lead = score / max(1, total)
        base = min(0.9, 0.45 + 0.15 * score)
        confidence = round(max(0.35, base * (0.7 + 0.3 * lead)), 2)
    alts = sorted(((l, sc) for l, sc in scores.items() if l != layer and sc > 0),
                  key=lambda kv: -kv[1])
    return {
        "layer": layer,
        "confidence": confidence,
        "reasons": reasons,
        "alternatives": [{"layer": l, "score": s} for l, s in alts[:2]],
    }


def _iter_memories():
    """遍历四层记忆（只读；层模块不可用时静默跳过）。"""
    try:
        from . import layers as _LY
        from ..storage import memory as _m
    except Exception:                                        # noqa: BLE001
        return
    for layer in _LY.LAYERS:
        for sc in _LY._scope_list(layer):
            try:
                rows = _m.all_(scope=sc) or []
            except Exception:                                # noqa: BLE001
                continue
            for r in rows:
                # rows: (scope, key, value, created_at) 或 (scope, key, value)
                yield str(r[0]), str(r[1]), str(r[2] if len(r) > 2 else "")


def similar_memories(key, value="", limit=3):
    """找已有相似记忆：{normalized-key 相等 / 互相包含 / 短 key 近拼写}。

    返回 [{scope, key, value, reason}]（最多 limit 条）；只读、只提示。
    """
    nk = _norm(key)
    if not nk:
        return []
    out = []
    for sc, k, v in _iter_memories():
        ek = _norm(k)
        if not ek:
            continue
        reason = ""
        if ek == nk:
            reason = "同名 key"
        elif len(nk) >= 2 and (nk in ek or ek in nk):
            reason = "key 互相包含"
        elif len(nk) >= 3 and len(ek) >= 3:
            try:
                from .query_expand import _distance_one
                if _distance_one(nk, ek):
                    reason = "拼写相近"
            except Exception:                                # noqa: BLE001
                reason = ""
        if not reason:
            continue
        out.append({"scope": sc, "key": k, "value": v, "reason": reason})
        if len(out) >= max(1, int(limit or 3)):
            break
    return out


def hint_text(key, value=""):
    """人读建议（工具/CLI 共用）。"""
    s = suggest_layer(key, value)
    label = {"user": "用户", "project": "项目", "workspace": "工作区",
             "session": "对话"}
    lines = ["建议层：%s（%s，置信度 %.2f）"
             % (label.get(s["layer"], s["layer"]),
                "；".join(s["reasons"]) or "无", s["confidence"])]
    sim = similar_memories(key, value)
    if sim:
        lines.append("已有相似记忆（避免重复写）：")
        for it in sim:
            lines.append("  [%s] %s: %s（%s）"
                         % (it["scope"], it["key"], it["value"][:60], it["reason"]))
        lines.append("要替换旧值就直接重写同名 key；要删旧值用 forget。")
    return "\n".join(lines)
