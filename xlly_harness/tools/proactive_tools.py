# -*- coding: utf-8 -*-
"""主动闸门工具：让 agent 自己判断「现在该不该主动行动/开口」。

底层是 `agents/proactive.py`（纯规则、不调模型）。这是 DSH awake/speakUp 那类
克制策略的最小可调用形态：评分 + 静默期 + 每日上限 + 最小间隔 + 去重。
"""
from .registry import tool


@tool("proactive",
      "主动行动闸门：判断现在是否适合主动出手/开口。综合评分（紧急词/告警类型）、"
      "静默期、每日上限、最小间隔与去重窗口。action=check 只判定；record 记录一次"
      "已主动行动（计入配额/去重）；status 看今日配额；inbox 看最近通过闸门的"
      "主动提醒（界面/出件箱里实际发出过的）。",
      {"action": {"type": "string",
                  "enum": ["check", "record", "status", "inbox"],
                  "description": "check=判定；record=记录已行动；status=看配额；"
                                 "inbox=最近主动提醒"},
       "kind": {"type": "string", "description": "信号类型（如 alert/note/task_error）"},
       "text": {"type": "string", "description": "信号内容（用于评分与去重）"},
       "limit": {"type": "integer", "description": "inbox 返回条数（默认 10）"}},
      ["action"])
def _proactive(action, kind="", text="", limit=10):
    try:
        from ..agents import proactive as P
    except Exception as e:                                   # noqa: BLE001
        return "[异常] 主动闸门模块不可用：%s: %s" % (type(e).__name__, e)
    act = str(action or "").strip().lower()
    sig = {"kind": kind, "text": text}
    try:
        if act == "check":
            d = P.decide(sig)
            lines = ["[%s] %s" % ("可行动" if d["act"] else "先别动", d["reason"]),
                     "  评分：%.2f（%s）" % (d["score"], "；".join(d["reasons"])),
                     "  限额：每日 %d 次 / 间隔 %d 分钟 / 静默 %02d:00–%02d:00 / 门槛 %.2f"
                     % (d["limits"]["max_per_day"],
                        d["limits"]["min_interval_minutes"],
                        d["limits"]["quiet"][0], d["limits"]["quiet"][1],
                        d["limits"]["min_score"])]
            return "\n".join(lines)
        if act == "record":
            r = P.record(sig)
            if not r.get("ok"):
                return "[错误] 主动状态写入失败（不影响判定，下次会重试）"
            return "[ok] 已记录主动行动：今日第 %d 次（%s）" % (r["count"], r["day"])
        if act == "status":
            s = P.status()
            lines = ["[ok] 今日已用 %d/%d 次，剩余 %d；去重表 %d 条"
                     % (s["used_today"], s["settings"]["max_per_day"],
                        s["remaining"], s["seen"]),
                     "  静默期 %02d:00–%02d:00，最小间隔 %d 分钟，评分门槛 %.2f"
                     % (s["settings"]["quiet_from"], s["settings"]["quiet_to"],
                        s["settings"]["min_interval_minutes"],
                        s["settings"]["min_score"])]
            return "\n".join(lines)
        if act == "inbox":
            from ..events import channels as _ch
            rows = _ch.read(limit=int(limit or 10))
            if not rows:
                return "[ok] 主动出件箱为空（还没有通过闸门发出去的提醒）"
            lines = ["[ok] 最近 %d 条主动提醒：" % len(rows)]
            for r in rows:
                lines.append("  %s %s：%s" % (
                    r.get("ts") or "", r.get("title") or "主动提醒",
                    str(r.get("content") or "")[:160]))
            return "\n".join(lines)
        return "[错误] 未知 action：%s（可选 check/record/status/inbox）" % action
    except Exception as e:                                   # noqa: BLE001
        return "[异常] proactive: %s: %s" % (type(e).__name__, e)
