# -*- coding: utf-8 -*-
"""基础导航：help/status/tools/unlock 与会话命令的入口分支。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ... import config
from ...ui import C

from .common import (
    _UNHANDLED,
)

from .sessions import (
    _slash_fork,
    _slash_sessions,
)


def _slash_basic_cmds(op, a1, client, status, a2=""):
    """`/help`、`/status`、`/tools`、`/unlock`、`/sessions`、`/new`、`/switch`、`/history`。"""
    if op == "/help":
        # [2026-10-16] 走 visible()：HELP 里混着工程注释行，直接 print 会把它们
        # 打给用户（见 help_text.visible 的说明）。
        from ..help_text import visible as _help_visible
        print(_help_visible())
        return None
    if op == "/status":
        s = client.status()
        print(f"{C.GREEN}{s}{C.RESET}")
        return None
    if op == "/tools":
        if a1 == "all":
            r = client.tools_active()
            alln = r.get("all", [])
            active = set(r.get("active", []))
            print(f"共 {len(alln)} 个工具：")
            for n in alln:
                mark = "*" if n in active else " "
                print(f"  [{mark}] {n}")
        else:
            r = client.tools()
            print("、".join(t["name"] for t in r.get("tools", [])))
        return None
    if op == "/unlock":
        if a1 == "all":
            r = client.unlock_all()
            print(f"[ok] 已解锁全部 {r.get('count', 0)} 个工具")
            print("[..] 立即生效，下一轮对话即可用")
        elif a1 == "reset":
            r = client.lock_all()
            print("[ok] 已重置解锁状态")
        elif a1 == "list":
            r = client.tools_active()
            un = r.get("unlocked", [])
            if not un:
                print("(无已解锁工具)")
            else:
                for n in un:
                    print(f"  {n}")
        else:
            print("用法：/unlock all | reset | list")
        return None
    if op == "/sessions":
        return _slash_sessions(a1, a2, client)
    if op == "/new":
        # [2026-10-29] 原来 `and a1` 直接把缺参情况漏到兜底，用户看到的是
        # 「未知命令：/new」——命令明明存在。缺参时给用法，不谎称不存在。
        if not a1:
            print(f"{C.DIM}用法：/new <会话名>（先用 /sessions 看已有会话）"
                  f"{C.RESET}")
            return None
        r = client.new_session(a1)
        if r.get("ok"):
            print(f"{C.GREEN}[ok]{C.RESET} 新会话: {C.BOLD}{a1}{C.RESET}")
        else:
            print(f"{C.RED}[!!]{C.RESET} {r.get('error')}")
        if r.get("ok"):
            status["session"] = a1
        return None
    if op == "/switch":
        # [2026-10-29] 同上：缺参不能再落到「未知命令」。
        if not a1:
            print(f"{C.DIM}用法：/switch <会话名>（/sessions 列出全部）"
                  f"{C.RESET}")
            return None
        r = client.switch_session(a1)
        if r.get("ok"):
            print(f"{C.GREEN}[ok]{C.RESET} 已切换到会话 {C.BOLD}{a1}{C.RESET}")
        else:
            print(f"{C.RED}[!!]{C.RESET} {r.get('error')}")
        if r.get("ok"):
            status["session"] = a1
        return None
    if op == "/fork":
        # [2026-11-03] 复制当前会话历史到新会话（源会话不动）
        return _slash_fork(a1, a2, client, status)
    if op == "/history":
        r = client.history()
        _full = bool(getattr(config, "FULL_TOOL_OUTPUT", False))
        for m in r.get("messages", []):
            _c = m.get("content") or ""
            print(f"  [{m.get('role','?')}] "
                  f"{_c if _full else _c[:120]}")
        return None
    return _UNHANDLED
