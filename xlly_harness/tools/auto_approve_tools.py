"""自动审批的人机接口：查看规则、改规则、看审计记录。

判定逻辑在 safety/auto_approve.py；本文件只做「人机接口」，
和 tools/permission_tools.py 的分工一致。
"""
from .registry import tool


@tool("get_auto_approve",
      "查看自动审批模块的状态：开关、兜底策略、风险上限、开发方向是否自动批、"
      "强制询问名单、点名放行名单，以及最近的审计记录。"
      "用户问「自动审批怎么配的」「刚才自动批了什么」时用。",
      {"recent": {"type": "integer",
                  "description": "附带显示最近几条审计记录，默认 8，填 0 不看"}},
      [])
def get_auto_approve(recent=8):
    from ..safety import auto_approve as aa
    lines = [aa.status_text()]
    try:
        n = int(recent)
    except (TypeError, ValueError):
        n = 8
    if n > 0:
        recs = aa.recent(n)
        lines.append("")
        lines.append(f"最近 {len(recs)} 条自动批准记录：")
        if not recs:
            lines.append("  （还没有记录）")
        for r in recs:
            lines.append("  [{}] {} {} <- {}".format(
                r.get("ts", "?"), r.get("action", "?"),
                r.get("tool", "?"), r.get("rule", "?")))
            if r.get("reason"):
                lines.append("        " + str(r["reason"]))
    return "\n".join(lines)


@tool("set_auto_approve",
      "修改自动审批配置。两种用法："
      "1) 口语开关，直接传 word：开启 / 关闭 / 全自动 / 别问了 / 恢复询问 / 严格 / 保守；"
      "2) 改单项，传 key + value：key 取 enabled / default / max_risk / dev / "
      "audit / protect / deny_tools / allow_tools。"
      "default 取 allow（自动批）或 ask（询问）；max_risk 取 safe / caution / "
      "dangerous / critical；dev / audit / protect 取 true / false；"
      "deny_tools 与 allow_tools 传逗号分隔的工具名。"
      "用户说「以后别弹那个确认了」「把自动审批打开」时用。",
      {"word": {"type": "string",
                "description": "口语词，如 全自动 / 关闭 / 恢复询问（与 key 二选一）"},
       "key": {"type": "string", "description": "配置项名（与 word 二选一）"},
       "value": {"type": "string", "description": "配置项的值"}},
      [])
def set_auto_approve(word="", key="", value=""):
    from ..safety import auto_approve as aa

    key = str(key or "").strip()
    word = str(word or "").strip()

    if key:
        ok, msg = aa.set_option(key, value)
        tail = "\n\n" + aa.status_text() if ok else ""
        return ("[ok] " if ok else "[!!] ") + msg + tail

    if word:
        ok, msg = aa.apply_alias(word)
        tail = "\n\n" + aa.status_text() if ok else ""
        return ("[ok] " if ok else "[!!] ") + msg + tail

    return aa.status_text()
