# -*- coding: utf-8 -*-
"""`budget_status` 工具：给 agent 一个只读的预算/花费快照（不联网）。"""
from __future__ import annotations

from .registry import tool
from .. import cost as _cost


@tool("budget_status",
      "查看 llm 花费与预算（只读、不联网）：今日/本月/今年已花、日/月/年预算、"
      "使用百分比与是否预警/超支。跑长任务前想确认预算时用。",
      {}, [])
def _budget_status_tool():
    try:
        s = _cost.budget_status()
        lines = ["[预算] 今日 $%.4f / $%.2f（%s）"
                 % (s["spent_today"], s["daily_limit"],
                    "未设预算" if not s["daily_limit"]
                    else "%.1f%%" % (s["today_pct"] or 0))]
        lines.append("  本月 $%.4f / $%.2f ｜ 今年 $%.4f / $%.2f"
                     % (s["spent_month"], s["monthly_limit"],
                        s["spent_year"], s["yearly_limit"]))
        if s["over"]:
            lines.append("  [超支] 今日已超过 daily_usd 预算，长任务请先调整")
        elif s["warn"]:
            lines.append("  [预警] 今日已用 ≥80% 日预算")
        return "\n".join(lines)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 预算读取失败：%s: %s" % (type(e).__name__, e)
