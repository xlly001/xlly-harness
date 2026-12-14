"""权限级别工具：查看和切换 手动审批 / 自动审批 / 全部权限。

判定逻辑不在本文件，在 safety/permission.py；这里只做「人机接口」。
"""
from .registry import tool


def _fmt_levels():
    from ..safety.permission import LEVELS, LABELS, DESCS
    return "；".join(f"{LABELS[l]}（{l}）：{DESCS[l]}" for l in LEVELS)


@tool("set_permission",
      "切换权限级别。三档：manual 手动审批（只读放行，其余都要问用户）、"
      "auto 自动审批（安全操作放行，谨慎及以上才问，默认）、"
      "full 全部权限（一律放行不再询问用户）。"
      "注意：即使 full，「开发方向」——改 agent 自身代码/结构/回滚"
      "——依然要用户确认，因为改坏了 agent 没法自救。"
      "用户说「别问我了/放开权限/全部权限」就设 full；"
      "说「每次问我/严格点/手动审批」就设 manual。",
      {"level": {"type": "string",
                 "description": "manual / auto / full，也认中文：手动审批 / 自动审批 / 全部权限"}},
      ["level"])
def set_permission(level):
    from ..safety.permission import set_level, status, LEVELS
    old, new, err = set_level(level)
    st = status()
    if err:
        return (f"[!!] 权限没能写进配置文件（{err}），"
                f"但本次会话已临时切到 {st['label']}。"
                f"重启后会退回原来的档位。")
    tail = ""
    if new == "full":
        tail = ("。提醒：现在起工具调用不再询问主人了，"
                "只有改我自己代码这类开发方向的操作还会来问。")
    elif new == "manual":
        tail = "。接下来每个有副作用的操作都会先问主人喵。"
    if old == new:
        return f"权限已经是 {st['label']} 了，没变。{st['desc']}{tail}"
    return (f"权限已切换：{st['label']}（{old} -> {new}）。"
            f"{st['desc']}{tail}")


@tool("get_permission",
      "查看当前权限级别，以及三档分别是什么意思、当前档位下哪些操作会问用户。",
      {}, [])
def get_permission():
    from ..safety.permission import (LABELS, DESCS, get_level, DEV_TOOLS,
                                     get_confirm_timeout)
    lvl = get_level()
    lines = [f"当前权限级别：{LABELS.get(lvl, lvl)}（{lvl}）",
             f"说明：{DESCS.get(lvl, '')}",
             f"确认等待上限：{get_confirm_timeout()} 秒"]
    if lvl == "full":
        lines.append("当前档位：工具调用一律放行，不打扰用户。")
    elif lvl == "manual":
        lines.append("当前档位：只读操作放行，其余全部先问用户。")
    else:
        lines.append("当前档位：安全操作放行，谨慎/危险/极危才问用户。")
    lines.append(f"例外（任何档位都要确认）：开发方向与安全策略 {len(DEV_TOOLS)} 项"
                 "——" + " / ".join(sorted(DEV_TOOLS)) +
                 "，以及 shell 里直接改写自身源码的命令。")
    lines.append("可用档位：" + _fmt_levels())
    return "\n".join(lines)
