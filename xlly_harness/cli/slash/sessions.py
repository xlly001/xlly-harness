# -*- coding: utf-8 -*-
"""会话操作：/resume /turn /sessions /new /switch /fork /history。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

import os
import time
from ...quiet import note as _qnote
from ...ui import C

from .common import (
    _UNHANDLED,
)


def _resume_show_list(_ss, _ws, _names):
    """`/resume` 无参数：列出历史对话（编号 / 轮数 / 时间 / 首句摘要）。"""
    _cur = ""
    try:
        _cur = _ss.get_current_session(_ws)
    except Exception as _e:
        _qnote(_e, "cli/slash_commands.py:1198")
    print(f"{C.BOLD}历史对话{C.RESET}  工作区 {C.CYAN}{_ws}{C.RESET}"
          f"  共 {len(_names)} 个")
    for _i, _n in enumerate(_names, 1):
        try:
            _h = _ss.load(_ws, _n) or []
        except Exception:
            _h = []
        _turns = sum(1 for _m in _h if _m.get("role") == "user")
        _first = ""
        for _m in _h:
            if _m.get("role") != "user":
                continue
            _c = str(_m.get("content") or "")
            # 跳过系统注入的头消息（形如「当前会话：xxx 工作目录：yyy」），
            # 否则列表里每个会话的摘要都是同一句废话。
            if _c.startswith(("当前会话：", "当前会话:", "[系统",
                              "（系统", "(系统")):
                continue
            _first = _c.replace("\n", " ")[:34]
            break
        try:
            _ts = time.strftime("%m-%d %H:%M", time.localtime(
                os.path.getmtime(_ss._path(_ws, _n))))
        except Exception:
            _ts = "  --  --  "
        _on = (_n == _cur)
        _mk = f"{C.GREEN}*{C.RESET}" if _on else f"{C.DIM} {C.RESET}"
        _nm = (f"{C.BOLD}{_n[:16]:<16}{C.RESET}" if _on
               else f"{_n[:16]:<16}")
        _idx = f"{C.DIM}{_i:>2}.{C.RESET}"
        _tn = f"{C.DIM}{_turns:>3}{C.RESET}"
        _tm = f"{C.DIM}{_ts}{C.RESET}"
        print(f"  [{_mk}] {_idx} {_nm} {_tn} 轮  {_tm}  {_first}")
    print()
    print(f"  {C.DIM}/resume <编号或名字>  切过去并回放最近几轮{C.RESET}")


def _resume_replay(_ss, _ws, _sel):
    """切到 `_sel` 之后，把历史完整回放到终端。"""
    from ..inputbox import _user_box as _ubox
    try:
        _h = _ss.load_fast(_ws, _sel) or []
    except Exception as _e:
        print(f"{C.DIM}(读历史失败：{_e}){C.RESET}")
        return None
    if not _h:
        print(f"{C.DIM}(这个对话还没有消息){C.RESET}")
        return None
    # [2026-10-02 按用户要求重做：完整 + 快]
    #   ① 完整：不再只取最近 6 条（改成全部按顺序回放）；
    #      不再截断字符（原来用户消息切到 400 字、agent 消息只给 8 行）；
    #   ② 快：先拼成一个列表再一次性输出，避免逐条 print 的 I/O 开销
    #      （逐条打印时每条都要刷一次缓冲，几百条下来肉眼可见地卡）。
    #   注意：套框时 _user_box 会按屏宽折行——那只是排版换行，
    #   字符本身一个不少、顺序也不变。
    _buf = []
    _n_user = _n_asst = 0
    for _m in _h:
        _role = _m.get("role")
        _txt = str(_m.get("content") or "")
        if not _txt.strip():
            continue
        # 跳过 system / tool：历史里存着系统提示词与工具流水，
        # 它们不是「对话内容」，回放里出现只会淹没人话。
        if _role in ("system", "tool"):
            continue
        # 系统注入的头消息（「当前会话：xxx 工作目录：yyy」）在回放里
        # 很突兀，而且每个会话开头都有，跳过它。其余一律原文保留。
        if _role == "user" and _txt.startswith(
                ("当前会话：", "当前会话:", "（系统", "(系统")):
            continue
        if _role == "user":
            _n_user += 1
            _buf.append(_ubox(_txt, tag="你"))
        elif _role == "assistant":
            _n_asst += 1
            for _l in _txt.split("\n"):
                _buf.append(f"{C.GREEN}\u2588{C.RESET} {_l}")
    # [2026-10-02 按实测加保护] 行数太多时先确认再放。
    # 实测：1420 条的对话在 40 列终端下渲染出 5860 行，而手机终端
    # 滚动缓冲通常只有几千行——一口气放完，前面那截滚不回去等于没看。
    # 行数不多时直接全放（保持「一瞬间」），多了才问一句。
    try:
        from ...utils import os_compat as _osc
        _cols = _osc.get_terminal_width(80)
    except Exception:
        _cols = 80
    _n_lines = sum(_x.count("\n") + 1 for _x in _buf)
    _limit = 800 if _cols <= 60 else 2500
    if _n_lines > _limit:
        print(f"{C.YELLOW}回放共 {_n_lines} 行，可能超出终端滚动缓冲。{C.RESET}")
        print(f"{C.DIM}  直接回车 = 全部放  |  输入数字 N = 只看最后 N 行  |  q = 取消{C.RESET}")
        try:
            _ans = input("> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            _ans = "q"
        if _ans == "q":
            print(f"{C.DIM}(已取消回放；会话已经切过去了，可以直接接着聊){C.RESET}")
            return None
        if _ans.isdigit() and int(_ans) > 0:
            _buf = _buf[-int(_ans):]
            print(f"{C.DIM}(只放最后 {_ans} 行){C.RESET}")
    print(f"{C.DIM}── 完整回放：{len(_h)} 条（你 {_n_user} / agent {_n_asst}）──{C.RESET}")
    print("\n".join(_buf))
    print(f"{C.DIM}── 回放结束，接着说就行；上下文已经接上了 ──{C.RESET}")
    return None


def _slash_resume_cmd(op, a1, client, status):
    """`/resume`：列出历史对话 / 切过去并回放；`/turn`：接续单个回合。"""
    if op == "/turn":
        return _slash_turn_cmd(a1, client)
    if op != "/resume":
        return _UNHANDLED
    # [2026-10-02 新增 · 恢复历史对话]
    # /resume           列出历史对话（编号 / 轮数 / 时间 / 首句摘要）
    # /resume <编号>    切过去，并把最近几轮回放出来
    #
    # 与 /sessions 的区别：/sessions 只给名字，切过去屏幕上是空的；
    # 这个会带元信息、并真的把历史内容画出来——用户要知道「我在哪、
    # 之前聊了什么」。
    from ...state import STATE
    from ...storage import sessions as _ss
    _ws = STATE.get("workspace", "default")
    try:
        _names = _ss.list_sessions(_ws) or []
    except Exception as _e:
        print(f"{C.RED}[!!] 读会话列表失败：{_e}{C.RESET}")
        return None
    if not _names:
        print(f"{C.DIM}(这个工作区还没有历史对话){C.RESET}")
        return None
    if not a1:
        _resume_show_list(_ss, _ws, _names)
        return None
    # ── 切换 + 回放 ──
    _sel = None
    if a1.isdigit() and 1 <= int(a1) <= len(_names):
        _sel = _names[int(a1) - 1]
    elif a1 in _names:
        _sel = a1
    if not _sel:
        print(f"{C.RED}[!!] 没有这个对话：{a1}（用 /resume 看编号）{C.RESET}")
        return None
    _r = client.switch_session(_sel)
    if not (isinstance(_r, dict) and _r.get("ok")):
        print(f"{C.RED}[!!] 切换失败：{(isinstance(_r, dict) and _r.get('error')) or _r}{C.RESET}")
        return None
    status["session"] = _sel
    print(f"{C.GREEN}[ok] 已恢复对话：{_sel}{C.RESET}")
    return _resume_replay(_ss, _ws, _sel)


def _slash_turn_cmd(a1, client):
    """`/turn [resume]`：接续被中断/未完成的**回合**（与 TUI 同一契约）。

    [2026-11-03 续跑可见性] 与 `/resume`（切历史会话）、`/team resume`
    （专家团续跑）区分：这里续的是**单个 turn**（`/v1/turns/pending`）。
    由 `_slash_resume_cmd` 在 op=="/turn" 时转入（同属"恢复类"命令，
    避免主分派函数超 120 行预算）。
    """
    sub = str(a1 or "").strip().lower()
    try:
        p = client.pending_turn()
    except Exception as e:                                   # noqa: BLE001
        print(f"{C.RED}[!!] 查询未完成回合失败：{e}{C.RESET}")
        return 0
    t = (p or {}).get("turn") if isinstance(p, dict) and p.get("pending") else None
    if not isinstance(t, dict):
        print(f"{C.DIM}(没有可续跑的回合){C.RESET}")
        return 0
    if sub in ("", "status", "状态"):
        print("未完成回合：步骤 %s ｜ %s"
              % (t.get("step", "?"), str(t.get("task") or "")[:120]))
        print("用 /turn resume 接续")
        return 0
    if sub not in ("resume", "续跑", "continue"):
        print("用法：/turn ｜ /turn resume")
        return 0
    tid = str(t.get("turn_id") or "")
    try:
        r = client.resume_turn(tid) if tid else {}
    except Exception as e:                                   # noqa: BLE001
        print(f"{C.RED}[!!] 接续失败：{e}{C.RESET}")
        return 0
    if isinstance(r, dict) and r.get("resumed"):
        print(f"{C.GREEN}[ok] 已接续回合：{r.get('turn_id') or tid}{C.RESET}")
    else:
        _why = (r or {}).get("reason") if isinstance(r, dict) else r
        print(f"{C.RED}[!!] 接续未生效：{_why or '未知'}{C.RESET}")
    return 0


def _slash_sessions(a1, a2, client):
    """`/sessions`：tree（分叉树）/ search（正文检索）/ 默认列表。"""
    if a1 == "tree":
        # [2026-11-03] 分叉树（roots + children 递归）
        try:
            t = client.session_lineage_tree()
        except Exception as e:                               # noqa: BLE001
            print(f"{C.RED}[!!]{C.RESET} 取分叉树失败：{e}")
            return None
        if not isinstance(t, dict) or t.get("error"):
            print(f"{C.RED}[!!]{C.RESET} "
                  f"{(t or {}).get('error') or '取分叉树失败'}")
            return None
        print(f"[分叉树] 工作区 {t.get('workspace')} · "
              f"{int(t.get('count') or 0)} 条分叉记录")

        def _draw(nodes, depth=0):
            for n in nodes or []:
                print("  " * depth + "- " + str(n.get("session")))
                _draw(n.get("children"), depth + 1)
        roots = t.get("roots") or []
        if not roots:
            print("（暂无分叉）")
        _draw(roots)
        return None
    if a1 == "search":
        q = str(a2 or "").strip()
        if not q:
            print(f"{C.DIM}用法：/sessions search <关键词>（搜历史会话正文）"
                  f"{C.RESET}")
            return None
        res = client.session_search(q, limit=5)
        if not isinstance(res, dict) or res.get("error"):
            print(f"{C.RED}[!!]{C.RESET} "
                  f"{(res or {}).get('error') or '检索失败'}")
            return None
        hits = res.get("hits") or []
        print("[会话检索] %r（扫描 %d 个会话 / %d 条消息）"
              % (q, int(res.get("scanned") or 0),
                 int(res.get("messages") or 0)))
        if not hits:
            print("没有匹配")
        from ...storage import session_search as _ss
        for h in hits:
            import time as _t
            when = _t.strftime("%Y-%m-%d %H:%M",
                               _t.localtime(float(h.get("mtime") or 0)))
            print(f"  {C.DIM}{h.get('workspace')}/{h.get('session')} · "
                  f"{h.get('role')} · {when}{C.RESET}")
            for ln in _ss.hit_lines(h):
                print(ln)
        return None
    r = client.sessions()
    for s in r.get("sessions", []):
        # [2026-10-20] 与 xlly sessions 统一配色：当前会话 * 绿 + 加粗，其余灰括号
        if s == r.get("current"):
            print(f"  {C.GREEN}[*]{C.RESET} {C.BOLD}{s}{C.RESET}")
        else:
            print(f"  {C.DIM}[ ]{C.RESET} {s}")
    return None


def _slash_fork(a1, a2, client, status):
    """`/fork <新名> [N]`：复制当前会话历史到新会话；给 N 则只保留前 N 条。"""
    if not a1:
        print(f"{C.DIM}用法：/fork <新会话名> [前N条]（复制当前会话历史）"
              f"{C.RESET}")
        return None
    src = str((status or {}).get("session") or "main")
    at = None
    txt = str(a2 or "").strip()
    if txt:
        try:
            at = int(txt)
        except (TypeError, ValueError):
            print(f"{C.RED}[!!]{C.RESET} 前N条必须是整数：{txt}")
            return None
    r = client.fork_session(src, a1, at_index=at)
    if r.get("ok"):
        extra = ""
        cut = int(((r.get("lineage") or {}).get("cut")) or 0)
        if cut:
            extra = "（从第 %d 条处分叉，丢弃后 %d 条）" % (at, cut)
        print(f"{C.GREEN}[ok]{C.RESET} 已分叉 {C.BOLD}{src}{C.RESET} -> "
              f"{C.BOLD}{a1}{C.RESET}（历史已复制，源会话不变）{extra}")
    else:
        print(f"{C.RED}[!!]{C.RESET} {r.get('error')}")
    return None
