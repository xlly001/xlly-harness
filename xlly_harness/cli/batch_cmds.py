"""CLI 子命令：/batch —— 批量任务脚本（0.28 新增）。

用法：
  /batch run <file.task>            真跑（confirm: high 会先弹二次确认）
  /batch run <file.task> --dry-run  只渲染计划，不执行
  /batch run <file.task> --yes      调用方已代为确认（跳过确认闸门）
  /batch list [目录]                列出 .task 脚本
  /batch show <file.task>           渲染解析后的计划
  /batch                            用法

回调进度实时打印，用户能看到「跑到第几个了」。
"""
from .. import config
from ..batch import parse as batch_parse
from ..batch import render_plan
from ..batch import run_batch
from ..ui import C


def _usage():
    print(f"{C.BOLD}/batch —— 批量任务脚本（.task）{C.RESET}")
    print("  /batch run <file.task> [--dry-run] [--yes]")
    print("      顺序执行脚本；--dry-run 只预览计划，--yes 视为用户已确认")
    print("  /batch list [目录]")
    print("      列出 .task 脚本（默认当前目录）")
    print("  /batch show <file.task>")
    print("      渲染解析后的计划（头部 + 每个子任务）")
    print(f"{C.DIM}格式：头部 key: value（task / on_error / confirm / retry / "
          f"session），一行 --- 之后每行一个子任务；"
          f"# 是注释；上限 {getattr(config, 'BATCH_MAX_STEPS', 50)} 个子任务。{C.RESET}")


def _progress(event, data):
    """run_batch 的进度回调：把关键节点打成一行。"""
    if event == "step_start":
        print(f"  {C.DIM}[{data['index']}/{data['total']}] "
              f"{str(data['step'])[:60]}{C.RESET}")
    elif event == "step_done":
        print(f"       {C.GREEN}√ {data['elapsed']}s{C.RESET}")
    elif event == "step_failed":
        print(f"       {C.RED}× {data['output'][:120]}{C.RESET}")
    elif event == "retry":
        print(f"       {C.YELLOW}重试 {data['attempt']}/{data['of'] - 1}"
              f"：{data['output'][:80]}{C.RESET}")
    elif event == "resume":
        print(f"  {C.DIM}断点续跑：前 {data['done']} 个子任务已完成{C.RESET}")


def cmd_run(arg, dry_run=False, yes=False):
    path = str(arg or "").strip()
    if not path:
        print(f"{C.RED}要跑哪个文件？/batch run <file.task>{C.RESET}")
        return
    # [2026-10-16 DRY] 这个门原来在两处各写一遍 `getattr(config, "BATCH_ENABLED", True)`，
    # 而 `batch.runner.batch_enabled()`（"读不到就当开着"的口径）反而没人用 ——
    # 三处同义写在三个地方，改口径时必漏。统一走那一个函数。
    from ..batch.runner import batch_enabled as _batch_on
    if not _batch_on():
        print(f"{C.YELLOW}批量任务已在配置里关闭（[batch] enabled = false）{C.RESET}")
        return
    parsed = batch_parse(path)
    if not parsed.get("steps"):
        print(f"{C.RED}批量任务无法执行：{'；'.join(parsed.get('errors') or [])}{C.RESET}")
        return
    for e in parsed.get("errors") or []:
        print(f"{C.YELLOW}注意：{e}{C.RESET}")

    if dry_run:
        print(render_plan(parsed))
        print(f"\n{C.DIM}这是 dry-run：一个子任务都没执行。{C.RESET}")
        return

    print(render_plan(parsed))
    print()
    res = run_batch(parsed, task_id=path, progress=_progress, approved=yes)
    if res.get("denied"):
        print(f"{C.RED}已中止：{res.get('message')}{C.RESET}")
        return
    line = (f"完成 {res['done']}/{res['total']}，失败 {res['failed']}")
    color = C.GREEN if not res["failed"] else C.YELLOW
    print(f"{color}{line}{C.RESET}")
    if res.get("stopped") and res.get("message"):
        print(f"{C.YELLOW}{res['message']}{C.RESET}")
    print(f"{C.DIM}任务号 {res['task_id']}"
          + ("（进度已落断点）" if res.get("checkpoint") else "（未落断点）")
          + f"{C.RESET}")


def cmd_list(arg=""):
    import os
    d = str(arg or "").strip() or "."
    if not os.path.isdir(d):
        print(f"{C.RED}不是目录：{d}{C.RESET}")
        return
    try:
        items = sorted(f for f in os.listdir(d) if f.endswith(".task"))
    except OSError as e:
        print(f"{C.RED}读目录失败：{e}{C.RESET}")
        return
    if not items:
        print(f"{C.DIM}({os.path.abspath(d)} 下没有 .task 文件){C.RESET}")
        return
    print(f"{C.BOLD}{os.path.abspath(d)} 下的批量任务脚本{C.RESET}")
    for f in items:
        parsed = batch_parse(os.path.join(d, f))
        errs = parsed.get("errors") or []
        desc = parsed.get("task") or "(未命名)"
        tail = (f"  {C.RED}! {'；'.join(errs)}{C.RESET}" if errs
                else f"  {C.DIM}{parsed.get('on_error')}"
                     f" / confirm={parsed.get('confirm')}{C.RESET}")
        print(f"  {C.GREEN}{f:<28}{C.RESET}"
              f"子任务 {len(parsed.get('steps') or []):>3} 个  {desc}{tail}")


def cmd_show(arg):
    path = str(arg or "").strip()
    if not path:
        print(f"{C.RED}要看哪个文件？/batch show <file.task>{C.RESET}")
        return
    parsed = batch_parse(path)
    print(render_plan(parsed))
    if not parsed.get("steps"):
        print(f"{C.RED}这份脚本不能执行：{'；'.join(parsed.get('errors') or [])}{C.RESET}")


def handle(a1, a2):
    """CLI 入口：a1 = 子命令，a2 = 剩余参数（可能带 --dry-run/--yes）。"""
    op = (str(a1 or "")).strip().lower()
    rest = str(a2 or "")
    parts = [p for p in rest.split() if p]
    flags = {p.lower() for p in parts if p.startswith("-")}
    args = [p for p in parts if not p.startswith("-")]
    dry = bool(flags & {"--dry-run", "-n", "--dry"})
    yes = bool(flags & {"--yes", "-y", "--force"})

    if op in ("", "help", "?"):
        _usage()
    elif op in ("run", "exec"):
        # 例：/batch run f.task --dry-run   -> a1="run",  a2="f.task --dry-run"
        cmd_run(args[0] if args else "", dry_run=dry, yes=yes)
    elif op in ("list", "ls"):
        cmd_list(args[0] if args else "")
    elif op in ("show", "plan", "cat"):
        cmd_show(args[0] if args else "")
    elif op == "dry":
        cmd_run(args[0] if args else "", dry_run=True, yes=yes)
    else:
        # /batch xxx.task 直接当 run 用
        cmd_run(a1, dry_run=dry, yes=yes)
