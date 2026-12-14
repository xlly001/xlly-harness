# -*- coding: utf-8 -*-
"""工作区：/ws 列表、选择与切换。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ... import config
from ...ui import C

from .common import (
    _RPL,
    _UNHANDLED,
)


def _ws_pick_interactive(client, status):
    """`/ws` 无参数：先列工作区 → 选一个 → 再列会话 → 选一个。"""
    # 三层：工作区 -> 会话
    r = client.workspaces()
    cur_ws = r.get("current_workspace") or "-"
    wss = r.get("workspaces", [])
    print(f"{C.BOLD}工作区{C.RESET}  "
          f"({len(wss)} 个，当前 {cur_ws})")
    for i, w in enumerate(wss, 1):
        mark = f"{C.GREEN}*{C.RESET}" if w["name"] == cur_ws else " "
        cwd = w.get("cwd", "").replace(config.HOME, "~")
        print(f"  {mark} {C.CYAN}{i:>2}{C.RESET}. "
              f"{C.YELLOW}{w['name']:<14}{C.RESET} "
              f"{C.DIM}[{w.get('session_count',0)} 会话, "
              f"{w.get('memories',0)} 记忆] {cwd}{C.RESET}")
    print()
    print(f"{C.DIM}选编号切工作区 / 回车取消 / "
          f"/ws new <名> [目录] / /ws del <名>{C.RESET}")
    try:
        pick = input(_RPL()._rl_prompt(f"{C.BOLD}工作区 > {C.RESET}")).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if not pick.isdigit():
        return None
    idx = int(pick) - 1
    if not (0 <= idx < len(wss)):
        return None
    chosen = wss[idx]

    # 切换工作区（如果不同）
    if chosen["name"] != cur_ws:
        rr = client.workspace_switch(chosen["name"])
        if rr.get("error"):
            print(f"{C.RED}[!!] {rr['error']}{C.RESET}")
            return None
        status["session"] = rr["session"]

    # 拉会话列表
    rr = client.sessions_of(chosen["name"])
    sns = rr.get("sessions", [])
    cur_sn = rr.get("current", "main")
    print()
    print(f"{C.BOLD}{chosen['name']} 的会话{C.RESET}  "
          f"({len(sns)} 个，当前 {cur_sn})")
    for i, s in enumerate(sns, 1):
        mark = f"{C.GREEN}*{C.RESET}" if s["name"] == cur_sn else " "
        print(f"  {mark} {C.CYAN}{i:>2}{C.RESET}. "
              f"{C.YELLOW}{s['name']:<16}{C.RESET} "
              f"{C.DIM}{s['msgs']} 消息{C.RESET}")
    print()
    print(f"{C.DIM}选编号切会话 / 回车留当前 / "
          f"/ws new-session <名>{C.RESET}")
    try:
        sp = input(_RPL()._rl_prompt(f"{C.BOLD}会话 > {C.RESET}")).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if sp.isdigit():
        si = int(sp) - 1
        if 0 <= si < len(sns):
            rr = client.switch_session(sns[si]["name"], chosen["name"])
            if rr.get("error"):
                print(f"{C.RED}[!!] {rr['error']}{C.RESET}")
            else:
                print(f"{C.GREEN}[ok] 进入 "
                      f"{rr['workspace']}/{rr['session']}{C.RESET}")
                status["session"] = rr["session"]
                status["workspace"] = rr["workspace"]
    return None


def _slash_ws_cmd(op, a1, a2, client, status):
    """`/ws`：工作区/会话的三层浏览与新建、切目录、删、记忆。"""
    if op != "/ws":
        return _UNHANDLED
    try:
        if not a1 or a1 == "list":
            _ws_pick_interactive(client, status)
        elif a1 == "new" and a2:
            parts = a2.split(maxsplit=1)
            name = parts[0]
            cwd = parts[1] if len(parts) > 1 else ""
            r = client.workspace_create({"name": name, "cwd": cwd})
            if r.get("error"):
                print(f"{C.RED}[!!] {r['error']}{C.RESET}")
            else:
                print(f"{C.GREEN}[ok] 已创建 {name}{C.RESET}")
                print(f"  目录：{r.get('cwd')}")
                status["session"] = r.get("session", "main")
                status["workspace"] = name
        elif a1 == "new-session" and a2:
            r = client.new_session(a2)
            if r.get("error"):
                print(f"{C.RED}[!!] {r['error']}{C.RESET}")
            else:
                print(f"{C.GREEN}[ok] 已创建会话 {r['session']}{C.RESET}")
                status["session"] = r["session"]
        elif a1 == "cd" and a2:
            r = client.workspace_set_cwd(a2)
            if r.get("error"):
                print(f"{C.RED}[!!] {r['error']}{C.RESET}")
            else:
                print(f"{C.GREEN}[ok] 目录 -> {r.get('cwd')}{C.RESET}")
        elif a1 == "del" and a2:
            r = client.workspace_delete(a2)
            print(f"{C.GREEN}[ok]{C.RESET}" if r.get("ok")
                  else f"{C.RED}[!!] {r.get('error')}{C.RESET}")
        elif a1 == "mem":
            r = client.workspace_memory(a2)
            ms = r.get("memories", [])
            if not ms:
                print(f"{C.DIM}(无记忆){C.RESET}")
            else:
                for m in ms:
                    print(f"  {C.YELLOW}{m['key']}{C.RESET} = {m['value']}")
        else:
            # 直接当工作区名切换
            r = client.workspace_switch(a1)
            if r.get("error"):
                print(f"{C.RED}[!!] {r['error']}{C.RESET}")
            else:
                print(f"{C.GREEN}[ok] 切到 {r['workspace']}/"
                      f"{r['session']}{C.RESET}")
                print(f"  目录：{r.get('cwd')}")
                status["session"] = r["session"]
                status["workspace"] = r["workspace"]
    except Exception as e:
        print(f"{C.RED}[!!] {e}{C.RESET}")
    return None
