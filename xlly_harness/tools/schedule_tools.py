"""定时任务工具：用中文口语设置提醒与周期任务。

底层是 scheduler 模块（文件存储 + 后台线程执行）。
到点后：执行提示词（走完整 agent 能力）+ 推送手机通知。
"""
from .registry import tool
from ..scheduler import store, expr as expr_mod


def _fmt_next(expr_str):
    try:
        n = expr_mod.next_run(expr_str)
        return n.strftime("%m-%d %H:%M")
    except Exception:
        return "?"


def _fmt_task(t):
    tid = t.get("id", "?")
    name = t.get("name", "") or t.get("prompt", "")[:24]
    ex = t.get("expr", "?")
    on = "开" if t.get("enabled") else "关"
    nxt = _fmt_next(ex) if t.get("enabled") else "-"
    last = (t.get("last_run") or "")[:16] or "从未"
    return (f"{tid} [{on}] {name}\n"
            f"     {ex}  下次 {nxt}  上次 {last}")


@tool("schedule_add",
      "添加定时任务/提醒。到点后自动执行提示词并推送手机通知。"
      "支持中文口语：'每天8点'、'每周一 10:00'、'一小时后'、"
      "'明天九点半'、'每小时'、'每30分钟'、'下午三点'；"
      "也接受标准表达式（daily 08:00 / weekly mon 09:00 / "
      "once 2026-09-30 08:00 / every 2h / hourly）。"
      "用户说'提醒我''定时''每天''到点叫我'时用这个。",
      {"when": {"type": "string",
                "description": "时间描述，如 '每天8点' 或 '一小时后'"},
       "prompt": {"type": "string",
                  "description": "到点要让 agent 做的事/提醒内容"},
       "name": {"type": "string", "description": "任务名（可选）"}},
      ["when", "prompt"])
def _schedule_add(when, prompt, name=""):
    from ..scheduler import nlp
    expr, desc = nlp.parse_when(when)
    if expr is None:
        return f"[!!] 无法识别时间：{desc}"
    if not (prompt or "").strip():
        return "[!!] 缺少要执行的内容（prompt）"
    try:
        tid = store.add(expr, prompt.strip(), name or "")
    except Exception as e:
        return f"[!!] 保存失败：{e}"
    nxt = _fmt_next(expr)
    active = store.global_enabled()
    warn = "" if active else "\n[!!] 注意：调度器全局开关当前是关闭状态，任务不会触发"
    return (f"已添加定时任务 {tid}：{desc}\n"
            f"表达式：{expr}   下次运行：{nxt}\n"
            f"到点会执行：{prompt[:60]}{'…' if len(prompt) > 60 else ''}{warn}")


@tool("schedule_list", "列出所有定时任务（含开关、下次运行时间）。", {}, [])
def _schedule_list():
    try:
        tasks = store.list_all()
    except Exception as e:
        return f"[!!] 读取失败：{e}"
    if not tasks:
        return "还没有定时任务。可以说：每天8点提醒我喝水"
    head = (f"定时任务 {len(tasks)} 个"
            f"（全局开关：{'开' if store.global_enabled() else '关'}）")
    return head + "\n" + "\n".join(_fmt_task(t) for t in tasks)


@tool("schedule_remove", "删除一个定时任务。参数 id 来自 schedule_list。",
      {"id": {"type": "string"}}, ["id"])
def _schedule_remove(id):
    try:
        ok = store.remove(id)
    except Exception as e:
        return f"[!!] 删除失败：{e}"
    return f"已删除定时任务 {id}" if ok else f"[!!] 没找到任务 {id}"


@tool("schedule_toggle",
      "开启或关闭一个定时任务，或总开关。"
      "id 传任务 id（留空则操作全局开关）；on 传 true/false。",
      {"id": {"type": "string"}, "on": {"type": "boolean"}},
      ["on"])
def _schedule_toggle(on, id=""):
    try:
        if id:
            ok = store.set_enabled(id, bool(on))
            if not ok:
                return f"[!!] 没找到任务 {id}"
            return f"任务 {id} 已{'开启' if on else '关闭'}"
        store.global_enabled(bool(on))
        return f"调度器全局开关已{'开启' if on else '关闭'}"
    except Exception as e:
        return f"[!!] 操作失败：{e}"
