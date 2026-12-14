# -*- coding: utf-8 -*-
"""目标模式**时间线**：把一处散落的记录整理成"它到底经历了什么"。

为什么（2026-10-20）：
  排查一次目标（"它为什么停了""中间被驳回几次""是不是我 stop 了它"）现在得翻
  `goal_state.json` 的 `history` 数组 + `selfdrive.rounds` + 各文件日志，几十条 JSON
  挨个看，很容易漏。这里把两类记录合并成一行一条的人类可读时间线：

    · `history`：append-only 的操作轨迹（arm / round / goal_done / 驳回 / 预算 / 中断…）
    · `selfdrive.rounds`：逐轮明细（轮次号 + 它自己写的"下一步"）

设计取舍（**不许编造顺序**）：
  两者都只有 `HH:MM:SS`（没有日期），跨天时无法可靠排序。所以这里按**稳定排序**
  （同一时刻保持原始先后：history 在前、rounds 在后），不做任何"猜时间"的处理；
  真需要精确顺序请用 ledger / runlog（它们有 epoch 与哈希链）。

任何坏数据（history 不是 list、条目不是 dict、t 缺失、rounds 损坏）都**跳过并计数**，
绝不抛异常 —— 时间线是排查工具，它自己不能成为新的故障点。
"""
from __future__ import annotations

from .state import selfdrive_of

#: 常见动作的中文短标签（未知动作原样显示，不假装认识）
ACTION_LABELS = {
    "selfdrive_arm": "开始目标",
    "run_resumed": "续跑",
    "selfdrive_round": "一轮完成",
    "selfdrive_budget_extended": "轮数上限放宽",
    "goal_done": "宣告达成",
    "selfdrive_claim_rejected": "完成声明被驳回",
    "claim_rejected_limit": "连续驳回达上限，停止重试",
    "budget_paused": "日预算熔断",
    "resume_reset_claim_streak": "续跑复位驳回计数",
    "bad_transition": "状态机告警",
    "interrupted": "中断",
    "plan": "拆解计划",
    "verify": "核验",
    "retry": "重试",
    "pause": "暂停",
}


def _label(action: str) -> str:
    a = str(action or "").strip()
    return ACTION_LABELS.get(a, a or "?")


def _one_line(s, n: int = 120) -> str:
    t = " ".join(str(s or "").split())
    return t[:n] + ("…" if len(t) > n else "")


def build(st=None, limit: int = 40) -> dict:
    """构造时间线（不改任何状态）。

    返回 {"ok", "lines":[{t,kind,label,text}], "counts", "skipped",
          "state", "reason", "round", "max_rounds", "next_step"}。
    """
    try:
        n = int(limit)
    except Exception:                                            # noqa: BLE001
        n = 40
    n = max(1, min(500, n or 40))
    if st is None:
        try:
            from .state import load_state
            st = load_state() or {}
        except Exception:                                        # noqa: BLE001
            st = {}
    if not isinstance(st, dict):
        st = {}
    sd = selfdrive_of(st)
    skipped = 0
    raw = []

    hist = st.get("history")
    if isinstance(hist, list):
        for i, h in enumerate(hist):
            if not isinstance(h, dict):
                skipped += 1
                continue
            raw.append((str(h.get("t") or ""), 0, i,
                        "history", str(h.get("action") or ""),
                        _one_line(h.get("detail"), 160)))
    else:
        if hist is not None:
            skipped += 1

    rounds = sd.get("rounds") if isinstance(sd.get("rounds"), list) else []
    for i, r in enumerate(rounds):
        if not isinstance(r, dict):
            skipped += 1
            continue
        rnd = r.get("round")
        try:
            rnd_s = "第 %d 轮" % int(rnd or 0)
        except Exception:                                        # noqa: BLE001
            rnd_s = "第 ? 轮"
        nxt = _one_line(r.get("next_step"), 80)
        head = _one_line(r.get("reply_head"), 60)
        txt = nxt and ("下一步：" + nxt) or (head or "（这一轮没留下下一步）")
        raw.append((str(r.get("at") or ""), 1, i, "round", rnd_s, txt))

    # 稳定排序：只按 HH:MM:SS；空时间排最前（宁可显示不全，也不猜时间）
    raw.sort(key=lambda x: (x[0] == "", x[0], x[1], x[2]))
    lines = [{"t": t, "kind": kind, "label": _label(action), "text": text}
             for (t, _pri, _i, kind, action, text) in raw]
    hidden = max(0, len(lines) - n)
    shown = lines[-n:]

    counts = {}
    for ln in shown:
        counts[ln["label"]] = counts.get(ln["label"], 0) + 1
    return {
        "ok": True,
        "lines": shown,
        "shown": len(shown),
        "total": len(lines),
        # 两个计数**必须分开**：一个是"坏数据被跳过"，一个是"因 limit 没显示"。
        # 混成一个会把"截断"说成"无法识别"，等于给人假信息（本模块第一版就这么错了）。
        "skipped_bad": skipped,
        "hidden_by_limit": hidden,
        "counts": counts,
        "state": str(st.get("state") or ""),
        "reason": _one_line(st.get("reason"), 200),
        "round": int(sd.get("round") or 0) if str(sd.get("round") or 0).lstrip("-").isdigit() else 0,
        "max_rounds": int(sd.get("max_rounds") or 0) if str(sd.get("max_rounds") or 0).isdigit() else 0,
        "next_step": _one_line(sd.get("next_step"), 120),
    }


def render(st=None, limit: int = 40) -> str:
    """给人看的文本版（CLI 用）。"""
    info = build(st, limit)
    out = ["目标时间线（最近 %d 条；共 %d 条）" % (info["shown"], info["total"]), ""]
    head = "状态：%s" % (info["state"] or "（无）")
    if info["reason"]:
        head += "｜原因：%s" % info["reason"]
    out.append(head)
    if info["round"] or info["max_rounds"]:
        out.append("进度：第 %s/%s 轮%s" % (
            info["round"], info["max_rounds"],
            ("｜下一步：" + info["next_step"]) if info["next_step"] else ""))
    out.append("")
    if not info["lines"]:
        out.append("  （还没有任何记录）")
    for ln in info["lines"]:
        out.append("  %s %-14s %s" % (ln["t"] or "--:--:--", ln["label"], ln["text"]))
    if info.get("hidden_by_limit"):
        out.append("")
        out.append("  （只显示最近 %d 条，更早的 %d 条未显示；加大数字可看更多）"
                   % (info["shown"], info["hidden_by_limit"]))
    if info.get("skipped_bad"):
        out.append("  （另有 %d 条坏记录被跳过 —— 它们不是「未显示」，是解析不出来）"
                   % info["skipped_bad"])
    return "\n".join(out)
