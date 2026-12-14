"""CLI 子命令：/task —— 任务断点的存 / 取 / 列 / 删。

用法（在 xlly 对话里直接敲）：
  /task save [标题]     把当前任务存成一个断点，打印 task_id 与文件路径
  /task load <id>       装填断点：切会话、回工作目录、铺开子任务清单，然后等你继续
  /task list [--all]    列断点（默认最近 20 条，--all 不限）
  /task rm <id>         删掉一个断点（派生数据，不追问，但会打印删了什么）
  /task                 这一行用法

设计：**load 不自己起回合**。它只把状态准备好（会话 / 工作目录 / 断点标题 /
子任务清单），然后让用户自己接着说。理由：自动开跑会立刻烧 token，而用户敲
load 常常只是想看看「上次干到哪了」。返回值是断点字典，调用方想接自动回合
可以自己拿这个返回值去做，但那是调用方的决定，不是本命令的。

「副标题」为什么写 STATE 而不是直接改状态栏：状态栏属于 cli/footer.py 的 Footer
实例（fcli 持有，没有全局句柄），命令模块拿不到它。所以这里把断点标题写进
STATE（task_id / task_title / task_step），并在终端打一行副标题 —— 谁持有
Footer 谁就能照着 STATE 去刷状态行。
"""
import os

from ..storage import sessions, task_checkpoint as ckpt
from ..storage import tasks as task_store
from ..state import STATE
from ..ui import C
from .widths import dw, pad, trunc

#: 终端里一行的最大显示宽度，超出就截标题
_TITLE_MAX = 32


def _usage():
    print(f"{C.BOLD}/task{C.RESET} —— 任务断点："
          f"save [标题] | load <id> | list [--all] | rm <id>")


def _when(s):
    return str(s or "").replace("T", " ")[:19]


def _cur():
    return (STATE.get("workspace") or "default", STATE.get("session") or "main")


def cmd_save(title=""):
    """把当前任务存成断点，返回新的 task_id（失败返回空串）。"""
    hist, src = ckpt.live_history()
    tid = ckpt.save(hist, title=title, origin="manual")
    if not tid:
        print(f"{C.RED}[错误] 断点保存失败：数据目录不可写或配置异常{C.RESET}")
        return ""
    d = ckpt.load(tid) or {}
    print(f"{C.GREEN}已保存断点 {tid}{C.RESET}：{d.get('title') or '（无标题）'}")
    print(f"  {C.DIM}文件：{ckpt.path(tid)}{C.RESET}")
    print(f"  {C.DIM}进度：第 {d.get('step', 0)} 步，会话 "
          f"{d.get('workspace')}/{d.get('session')}，"
          f"子任务 {len(d.get('subtasks') or [])} 项"
          f"（历史来源：{src}）{C.RESET}")
    return tid


def cmd_list(arg=""):
    """列断点表格：task_id / 标题 / 状态 / 步数 / 更新时间。"""
    a = str(arg or "").strip().lower()
    limit = 0 if a in ("--all", "-a", "all", "*") else 20
    items = ckpt.listing(limit=limit)
    if not items:
        print(f"{C.DIM}还没有任何断点。用 /task save [标题] 存一个{C.RESET}")
        return []
    ids = [str(i.get("task_id") or "") for i in items]
    titles = [trunc(str(i.get("title") or "（无标题）"), _TITLE_MAX) for i in items]
    w_id = max(dw("task_id"), max(dw(x) for x in ids))
    w_ti = max(dw("标题"), max(dw(x) for x in titles))
    print(f"{C.BOLD}{pad('task_id', w_id)}  {pad('标题', w_ti)}  "
          f"{pad('状态', 8)}{pad('步数', 6)}更新时间{C.RESET}")
    for it, tid, ti in zip(items, ids, titles):
        color = {"running": C.GREEN, "paused": C.YELLOW,
                 "done": C.DIM, "failed": C.RED}.get(it.get("status"), "")
        print(f"{color}{pad(tid, w_id)}{C.RESET}  {pad(ti, w_ti)}  "
              f"{color}{pad(str(it.get('status') or ''), 8)}{C.RESET}"
              f"{pad(str(it.get('step', 0)), 6)}"
              f"{C.DIM}{_when(it.get('updated'))}{C.RESET}")
    if limit and len(items) >= limit:
        print(f"{C.DIM}（只显示最近 {len(items)} 条，全部用 /task list --all）{C.RESET}")
    return items


def _restore_subtasks(d, session):
    """会话清单为空时，把断点里的子任务铺回 tasks.json。

    为什么只在**空清单**时铺：断点只是快照，tasks.json 才是待办的真相。清单里
    已经有东西还硬铺一遍，就会变成两套 id 指向同一件事，用户越用越乱。
    返回铺回去的条数（失败 0 条，绝不抛）。
    """
    subs = d.get("subtasks") or []
    if not subs:
        return 0
    try:
        if task_store.listing(session):
            return 0
        n = 0
        for it in subs:
            t = task_store.add(session, it.get("title") or "（无标题）",
                               note=it.get("note") or "")
            st = it.get("status")
            if st in ("in_progress", "done", "blocked"):
                task_store.update(session, t["id"], status=st)
            n += 1
        return n
    except Exception:
        return 0


def cmd_load(task_id):
    """装填一个断点：切会话、回目录、铺子任务，打印恢复摘要。返回断点字典。

    注意：不自动开跑（见模块 docstring）。返回 None 表示 id 不存在/文件坏了。
    """
    tid = str(task_id or "").strip()
    if not tid:
        print(f"{C.RED}[错误] 用法：/task load <task_id>{C.RESET}")
        print(f"{C.DIM}不知道 id 就先 /task list{C.RESET}")
        return None
    d = ckpt.load(tid)
    if not d:
        print(f"{C.RED}[错误] 断点不存在或文件损坏：{tid}{C.RESET}")
        return None

    ws = str(d.get("workspace") or "default")
    sn = str(d.get("session") or "main")
    cws, csn = _cur()
    moved = []
    if (ws, sn) != (cws, csn):
        # 切会话走 sessions 的唯一落盘点（它会同时对齐 STATE 与 _last_state），
        # 这样后端重启/刷新后仍然停在这个会话上。
        try:
            sessions.set_current_session(ws, sn)
            moved.append(f"会话 {cws}/{csn} -> {ws}/{sn}")
        except Exception as e:
            print(f"{C.YELLOW}切会话失败：{e}（状态仍按断点恢复）{C.RESET}")
    cwd = str(d.get("cwd") or "")
    if cwd and cwd != STATE.get("cwd"):
        if os.path.isdir(cwd):
            STATE["cwd"] = cwd
            moved.append(f"目录 -> {cwd}")
        else:
            print(f"{C.YELLOW}原工作目录已不存在，保持当前目录：{cwd}{C.RESET}")
    # 状态栏/上层可读的断点标记（见模块 docstring 的「副标题」说明）
    STATE["task_id"] = tid
    STATE["task_title"] = str(d.get("title") or "")
    STATE["task_step"] = int(d.get("step") or 0)

    title = d.get("title") or "（无标题）"
    print(f"{C.BOLD}· 断点 {tid}：{title}{C.RESET}")
    print(f"  {C.DIM}状态 {d.get('status')} · 第 {d.get('step', 0)} 步 · "
          f"会话 {ws}/{sn} · 目录 {STATE.get('cwd')}{C.RESET}")
    if d.get("model") or d.get("preset"):
        print(f"  {C.DIM}模型 {d.get('model') or '-'} · "
              f"预设 {d.get('preset') or '-'}{C.RESET}")
    if moved:
        print(f"  {C.GREEN}已切换：{'；'.join(moved)}{C.RESET}")

    subs = d.get("subtasks") or []
    if subs:
        print(f"  {C.BOLD}子任务（{len(subs)} 项）{C.RESET}")
        marks = {"pending": "[ ]", "in_progress": "[>]",
                 "done": "[x]", "blocked": "[!]"}
        for it in subs[:30]:
            print(f"    {marks.get(it.get('status'), '[?]')} "
                  f"{it.get('title')}"
                  + (f"  {C.DIM}{it.get('note')}{C.RESET}" if it.get("note") else ""))
        n = _restore_subtasks(d, sn)
        if n:
            print(f"    {C.DIM}（本会话清单原本是空的，已按快照铺回 {n} 项）{C.RESET}")
    pins = d.get("pins") or []
    if pins:
        print(f"  {C.BOLD}钉住的结论{C.RESET}")
        for p in pins[:10]:
            print(f"    · {p}")
    tail = d.get("history_tail") or []
    ref = d.get("history_ref") or {}
    if tail:
        print(f"  {C.BOLD}上次聊到这儿（尾巴 {len(tail)} 条，"
              f"全量 {ref.get('count', '?')} 条在 "
              f"{ref.get('ws')}/{ref.get('sn')}）{C.RESET}")
        for m in tail[-3:]:
            c = str(m.get("content") or "").replace("\n", " ")
            print(f"    {C.DIM}[{m.get('role')}] {c[:110]}{C.RESET}")
    if d.get("last_tool"):
        print(f"  {C.DIM}最后动作：{d['last_tool']}"
              + (f" · {str(d.get('last_content') or '')[:80]}"
                 if d.get("last_content") else "") + f"{C.RESET}")
    print(f"  {C.GREEN}状态已就绪，直接说下一步要干什么即可"
          f"（本命令不会自己开跑）{C.RESET}")
    return d


def cmd_rm(task_id):
    """删掉一个断点，打印删了什么。返回 True/False。"""
    tid = str(task_id or "").strip()
    if not tid:
        print(f"{C.RED}[错误] 用法：/task rm <task_id>{C.RESET}")
        return False
    d = ckpt.load(tid)
    p = ckpt.path(tid)
    if not ckpt.delete(tid):
        print(f"{C.RED}[错误] 没有这个断点（或 id 不合法）：{tid}{C.RESET}")
        return False
    print(f"{C.GREEN}已删除断点 {tid}{C.RESET}"
          f"：{(d or {}).get('title') or '（无标题）'}")
    print(f"  {C.DIM}文件：{p}{C.RESET}")
    return True


def handle(arg1, arg2):
    """slash 命令入口：handle(子命令, 参数)。"""
    op = (arg1 or "").strip().lower()
    if op in ("", "help", "?"):
        _usage()
        return None
    if op in ("save", "s", "store"):
        return cmd_save(arg2)
    if op in ("load", "l", "restore", "resume"):
        return cmd_load(arg2)
    if op in ("list", "ls"):
        return cmd_list(arg2)
    if op in ("rm", "del", "delete", "remove"):
        return cmd_rm(arg2)
    # /task t-2026... 手快直接敲 id 也当 load 用
    return cmd_load(arg1)
