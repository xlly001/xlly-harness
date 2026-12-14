"""热加载工具：手动触发重载 / 查看热加载状态。

自动热加载已经挂在 loop.run_agent 每轮开头（见 xlly_harness/hotload.py），
这里的工具是给「立刻生效、不等下一轮」和「排查为什么没生效」用的。
"""

from .registry import tool


def _few(items, limit=3):
    """只列前几个，其余报「总数 + 实列数 + 省略数」。

    force=True 是全量重载，会把 50+ 个内置模块和几百个工具名原样拼进结果，
    实测一次能到 7000+ 字符、直接撑爆上下文。口径与 plugin_dev._few 一致：
    总数、实际列出数、省略数三项都给，读者不会把总数误当成省略数。
    """
    seq = list(items or [])
    shown = "、".join(str(x) for x in seq[:limit])
    if len(seq) > limit:
        shown += (f" 等 {len(seq)} 个（此处只列前 {limit} 个，"
                  f"省略 {len(seq) - limit} 个）")
    return shown


@tool("hot_reload",
      "立即热加载：重新扫描并加载新插件、改动过的工具模块、外部插件目录和配置，"
      "不用重启 xlly。默认全量重载（force=True）；想只吃磁盘上有变化的传 force=False。",
      {"force": {"type": "boolean",
                 "description": "True=全量重载所有工具模块；False=只重载有变化的。默认 True"}},
      [])
def _hot_reload(force=True):
    from .. import hotload

    res = hotload.scan_and_reload(force=bool(force), reason="manual")
    lines = ["热加载完成（手动触发）"]
    if res["added"]:
        lines.append(f"新加载模块：{_few(res['added'])}")
    if res["reloaded"]:
        lines.append(f"重载模块：{_few(res['reloaded'])}")
    if res["new_tools"]:
        lines.append(f"新注册工具：{_few(sorted(set(res['new_tools'])))}（已自动解锁）")
    if res["removed"]:
        lines.append(f"已卸载：{_few(res['removed'])}")
    if res["failed"]:
        lines.append("失败项：")
        for k, v in res["failed"].items():
            lines.append(f"  - {k}: {v}")
    if not res["changed"] and not res["failed"]:
        lines.append("没有发现任何变化（文件都没改过）")
    lines.append("新工具下一轮对话即可调用：直接叫我用，或先 find_tools 搜。")
    return "\n".join(lines)


@tool("hot_reload_status",
      "查看热加载状态：开关、冷却时间、监控了多少文件、累计重载次数、最近的失败原因。"
      "当新写的插件没生效时先调这个排查。",
      {}, [])
def _hot_reload_status():
    from .. import hotload

    st = hotload.status()
    s = st["settings"]
    lines = [
        "热加载状态",
        f"- 自动热加载：{'开启' if s['enabled'] else '关闭'}",
        f"- 扫描冷却：{s['cooldown']} 秒（剩余 {st['cooldown_left']:.1f} 秒）",
        f"- 新工具自动解锁：{'是' if s['auto_unlock'] else '否'}",
        f"- 监控配置文件：{'是' if s['watch_config'] else '否'}",
        f"- 已登记文件：{st['watched_count']} 个",
        f"- 累计扫描：{st['stats']['ticks']} 轮，重载 {st['stats']['reloads']} 次",
        f"- 累计新工具：{st['stats']['tools_total']} 个",
        f"- 最近一次：{(st['stats']['last'] or {}).get('summary', '还没有')}",
    ]
    errs = st["stats"]["errors"]
    if errs:
        lines.append("最近错误：")
        for e in errs[-5:]:
            lines.append(f"  - [{e['at']}] {hotload._short(e['mod'])}: {e['error']}")
    else:
        lines.append("最近错误：无")
    return "\n".join(lines)
