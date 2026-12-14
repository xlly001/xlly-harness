"""批量任务工具（0.28 新增）：batch_run / batch_list。

自动发现：`tools/__init__.py` 的 `_tool_module_names()` 扫的是 `tools/*.py`，
所以这个文件放进来就会被加载，**不需要**动 config_loader 的 tier 名单
（任务书明确要求不碰那里的名单）。

`batch_run` 支持 dry_run —— 只渲染计划、不起模型、不动任何文件。
真跑的时候走 runner.run_batch：高危（confirm: high）的脚本会先过
safety.double_confirm 闸门，没有交互通道就整批拒绝（fail-closed）。
"""
import os

from .registry import tool
from .. import config
from ..batch import parse as batch_parse
from ..batch import render_plan
from ..batch import run_batch


@tool("batch_run",
      "执行一个 .task 批量任务脚本（每行一个子任务，顺序执行）。"
      "参数 path 是脚本路径；dry_run=true 只渲染计划不执行。"
      "脚本头部可写 on_error=abort|continue|retry、confirm=high 等。",
      {"path": {"type": "string"}, "dry_run": {"type": "boolean"}},
      ["path"])
def _batch_run(path, dry_run=False):
    p = str(path or "").strip()
    if not p:
        return "[参数缺失] 请给出 .task 文件路径"
    # [2026-10-16 DRY] 同 `cli/batch_cmds.cmd_run`：总开关只留一个实现
    from ..batch.runner import batch_enabled as _batch_on
    if not _batch_on():
        return "[错误] 批量任务已在配置里关闭（[batch] enabled = false）"

    parsed = batch_parse(p)
    if not parsed.get("steps"):
        detail = "；".join(parsed.get("errors") or ["没有可执行的子任务"])
        return f"[错误] 批量任务无法执行：{detail}"

    if dry_run or str(dry_run).strip().lower() in ("1", "true", "yes"):
        return ("[dry-run] 未执行任何子任务，仅预览计划：\n\n"
                + render_plan(parsed))

    res = run_batch(parsed, task_id=os.path.basename(p))
    head = (f"批量任务{'：' + res['task'] if res.get('task') else ''} "
            f"（共 {res['total']} 个子任务，完成 {res['done']}，"
            f"失败 {res['failed']}）")
    lines = [head]
    if res.get("denied"):
        lines.append(f"[权限未通过] {res.get('message') or '用户未确认'}")
        return "\n".join(lines)
    if res.get("stopped") and not res.get("denied"):
        lines.append(f"提前中止：{res.get('message') or '出错策略要求停下'}")
    for r in res.get("results") or []:
        mark = {"done": "√", "failed": "×", "skipped": "·"}.get(
            r.get("status"), "?")
        lines.append(f"  {mark} {r['index']:>3}. {r['step'][:60]}"
                     f"  [{r['status']} {r['elapsed']}s]")
        if r.get("status") == "failed" and r.get("output"):
            lines.append(f"        输出：{r['output']}")
    if res.get("task_id"):
        lines.append(f"任务号：{res['task_id']}"
                     + ("（已落断点）" if res.get("checkpoint")
                        else "（无断点模块，未落盘）"))
    return "\n".join(lines)


@tool("batch_list", "列出 .task 批量任务脚本（默认看当前目录，可给 dir 参数）。",
      {"dir": {"type": "string"}}, [])
def _batch_list(dir=""):
    d = str(dir or "").strip() or "."
    if not os.path.isdir(d):
        return f"[错误] 不是目录：{d}"
    try:
        items = sorted(f for f in os.listdir(d) if f.endswith(".task"))
    except OSError as e:
        return f"[错误] 读目录失败：{e}"
    if not items:
        return f"(目录 {os.path.abspath(d)} 下没有 .task 文件)"
    out = [f"{os.path.abspath(d)} 下 {len(items)} 个批量任务脚本："]
    for f in items:
        full = os.path.join(d, f)
        parsed = batch_parse(full)
        errs = parsed.get("errors") or []
        desc = parsed.get("task") or "(未命名)"
        flag = f"  ! {'；'.join(errs)}" if errs else ""
        out.append(f"  - {f}  子任务 {len(parsed.get('steps') or [])} 个  "
                   f"{desc}{flag}")
    return "\n".join(out)
