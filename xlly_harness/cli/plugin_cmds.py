"""CLI 子命令：/plugin —— 插件清单与启停（0.28 新增）。

用法：
  /plugin                 列出所有插件（含禁用与杂物）
  /plugin list            同上
  /plugin enable <名>     启用（把 <名>.py.disabled 改回 <名>.py 并重载）
  /plugin disable <名>    禁用（改名为 .py.disabled，下一轮就不再加载）
  /plugin reload          全量热重载，打印新加载/重载/卸载/新工具/失败
  /plugin prune           把 .bak*/.pyc/.orig 搬进 _backup/（高危，要二次确认）
  /plugin status          启用/禁用/杂物 计数

启停的**真正开关是文件名**：hotload 只扫 `*.py`，所以改名即生效；
`plugins.json` 只是记账（谁在什么时候被关的、版本是多少）。
"""

from .. import config, hotload, plugin_state
from ..safety import double_confirm
from ..ui import C

_BACKUP_NOTE = "（搬进 _backup/，不是删除）"


def _human_size(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "?"
    for unit, div in (("MB", 1048576), ("KB", 1024)):
        if n >= div:
            return f"{n / div:.1f}{unit}"
    return f"{n}B"


def _manifest_cell(m):
    """manifest 摘要：版本 + 描述（截断）。"""
    if not isinstance(m, dict) or not m:
        return f"{C.DIM}-{C.RESET}"
    ver = str(m.get("version") or "-")
    desc = str(m.get("desc") or "").strip()
    if len(desc) > 18:
        desc = desc[:18] + "…"
    return f"{ver}" + (f"  {C.DIM}{desc}{C.RESET}" if desc else "")


def _remark(e):
    """备注列：stray / 作者 / 空。"""
    tags = []
    if e.get("stray"):
        tags.append("杂物")
        return f"{C.YELLOW}{'/'.join(tags)}{C.RESET}"
    m = e.get("manifest") or {}
    if isinstance(m, dict) and m.get("author"):
        tags.append(str(m["author"]))
    if not m:
        tags.append("无 manifest")
    return f"{C.DIM}{'/'.join(tags)}{C.RESET}" if tags else ""


def cmd_list():
    items = plugin_state.list_plugins()
    if not items:
        print(f"{C.DIM}插件目录是空的：{config.PLUGIN_DIR}{C.RESET}")
        return
    print(f"{C.BOLD}插件目录：{config.PLUGIN_DIR}{C.RESET}")
    print(f"  {'名称':<20}{'状态':<6}{'工具':>4}  {'体积':>8}  manifest")
    for e in items:
        if e.get("stray"):
            state = f"{C.YELLOW}杂物{C.RESET}"
            tools = "-"
        else:
            state = (f"{C.GREEN}启用{C.RESET}" if e.get("enabled")
                     else f"{C.DIM}禁用{C.RESET}")
            tools = str(e.get("tools", 0))
        name = str(e.get("name") or "?")
        print(f"  {name:<20} {state}  {tools:>3}  "
              f"{_human_size(e.get('size')):>8}  {_manifest_cell(e.get('manifest'))}"
              f"  {_remark(e)}")


def _reload(force=True):
    """全量热重载并打印结果（打印风格对齐 cli/commands.py 的 /reload）。"""
    from .. import config_loader
    try:
        config.apply(config_loader.load())
    except Exception as e:                              # noqa: BLE001
        print(f"{C.RED}配置重载失败：{e}{C.RESET}")
    try:
        res = hotload.scan_and_reload(force=force, reason="cli")
    except Exception as e:                              # noqa: BLE001
        print(f"{C.RED}热重载失败：{type(e).__name__}: {e}{C.RESET}")
        return None
    print(f"{C.GREEN}已重载{C.RESET}")
    for key, label in (("added", "新加载"), ("reloaded", "重载"),
                       ("removed", "卸载")):
        if res.get(key):
            print(f"  {label}：{', '.join(res[key])}")
    if res.get("new_tools"):
        print(f"  {C.GREEN}新工具："
              f"{', '.join(sorted(set(res['new_tools'])))}{C.RESET}")
    for k, v in (res.get("failed") or {}).items():
        print(f"  {C.RED}失败 {k}：{v}{C.RESET}")
    if not res.get("changed") and not res.get("failed"):
        print(f"  {C.DIM}没有变化{C.RESET}")
    return res


def _set(name, enabled):
    if not str(name or "").strip():
        print(f"{C.RED}要给插件名：/plugin "
              f"{'enable' if enabled else 'disable'} <名>{C.RESET}")
        return
    ok, msg = plugin_state.set_enabled(name, enabled)
    color = C.GREEN if ok else C.RED
    print(f"{color}{msg}{C.RESET}")
    if not ok:
        return
    res = _reload(force=True)
    if res is not None:
        gone = [t for t in (res.get("removed") or [])]
        if gone:
            print(f"  {C.DIM}已卸载：{', '.join(gone)}{C.RESET}")


def cmd_prune():
    """清理杂物。必须先过 double_confirm 闸门（plugin_prune 在
    classifier.FORCE_ASK_TOOLS 里，所以 require_if_high_risk 一定会拦）。"""
    try:
        ok, msg = double_confirm.require_if_high_risk("plugin_prune", {})
    except Exception as e:                              # noqa: BLE001
        print(f"{C.RED}确认通道异常：{type(e).__name__}: {e}{C.RESET}")
        return
    if not ok:
        print(f"{C.RED}[权限未通过] {msg}{C.RESET}")
        return
    moved, dest = plugin_state.prune_backups()
    if not moved:
        print(f"{C.DIM}没有需要清理的杂物{C.RESET}")
        return
    print(f"{C.GREEN}已清理 {moved} 个文件 -> {dest}{C.RESET}{_BACKUP_NOTE}")
    _reload(force=True)


def cmd_status():
    on, off, stray = plugin_state.counts()
    print(f"启用 {C.GREEN}{on}{C.RESET}   禁用 {C.DIM}{off}{C.RESET}   "
          f"杂物 {C.YELLOW}{stray}{C.RESET}")
    print(f"{C.DIM}目录：{config.PLUGIN_DIR}{C.RESET}")
    if stray:
        print(f"{C.DIM}杂物可用 /plugin prune 搬进 _backup/（要二次确认）{C.RESET}")


def _usage():
    print(f"{C.BOLD}/plugin —— 插件清单与启停{C.RESET}")
    print("  /plugin list              列出插件（含禁用与杂物）")
    print("  /plugin enable <名>       启用并热重载")
    print("  /plugin disable <名>      禁用（改名为 .py.disabled）")
    print("  /plugin reload            全量热重载")
    print("  /plugin prune             清理杂物到 _backup/（高危，二次确认）")
    print("  /plugin status            启用/禁用/杂物 计数")
    print(f"{C.DIM}启停真相在文件名上：hotload 只加载 *.py；"
          f"plugins.json 只记账。{C.RESET}")


def handle(a1, a2):
    op = (str(a1 or "")).strip().lower()
    arg = str(a2 or "").strip()
    if op in ("", "list", "ls"):
        cmd_list()
    elif op in ("enable", "on"):
        _set(arg, True)
    elif op in ("disable", "off"):
        _set(arg, False)
    elif op in ("reload", "rl"):
        _reload(force=True)
    elif op in ("prune", "clean"):
        cmd_prune()
    elif op in ("status", "stat", "count"):
        cmd_status()
    else:
        # /plugin <名> 直接看这一个插件
        items = [e for e in plugin_state.list_plugins()
                 if str(e.get("name")) == op]
        if items:
            e = items[0]
            print(f"{C.BOLD}{e['name']}{C.RESET}  "
                  f"{'启用' if e.get('enabled') else '禁用'}  "
                  f"工具 {e.get('tools', 0)} 个  {_human_size(e.get('size'))}")
            print(f"  文件：{e['file']}")
            m = e.get("manifest") or {}
            if m:
                print(f"  manifest：{m}")
            else:
                print(f"{C.DIM}  没有 PLUGIN 清单块{C.RESET}")
        else:
            print(f"{C.RED}没有名为 {a1} 的插件（/plugin list 看全部）{C.RESET}")
