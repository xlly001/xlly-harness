from ..ui import C
from .recorder import load_trace




def _rlw(s):
    """[2026-09-29] readline 提示符 ANSI 包裹：不包裹会算错宽度导致重绘覆盖。
    与 cli/repl.py 的 _rl_prompt 同源，独立实现避免循环导入。"""
    import re as _re
    return _re.sub(r"\x1b\[[0-9;]*m",
                   lambda m: chr(1) + m.group(0) + chr(2), s)


def replay(trace_id, day=None, step_by_step=True):
    records = load_trace(trace_id, day)
    if not records:
        print(f"{C.DIM}(无记录){C.RESET}")
        return
    events = [r for r in records if r["type"] == "event"]
    print(f"{C.MAGENTA}== 回放 {trace_id}（{len(events)} 个事件）=={C.RESET}")
    for i, ev in enumerate(events, 1):
        name = ev.get("name", "?")
        data = ev.get("data", {})
        if name == "user_message":
            print(f"\n{C.BLUE}[{i}] 用户 >{C.RESET} {data.get('text', '')[:200]}")
        elif name == "assistant_message":
            print(f"\n{C.GREEN}[{i}] Agent >{C.RESET} {data.get('text', '')[:200]}")
        elif name == "tool_call":
            print(f"{C.CYAN}[{i}] 调用 {data.get('name')}({data.get('args_str', '')}){C.RESET}")
        elif name == "tool_result":
            print(f"{C.DIM}[{i}] 结果 {data.get('preview', '')[:120]}{C.RESET}")
        else:
            print(f"{C.DIM}[{i}] {name} {data}{C.RESET}")
        if step_by_step:
            try:
                ans = input(_rlw(f"{C.DIM}(Enter 继续，q 退出){C.RESET} ")).strip().lower()
                if ans == "q":
                    print(f"{C.DIM}(停止){C.RESET}")
                    return
            except (EOFError, KeyboardInterrupt):
                print()
                return
