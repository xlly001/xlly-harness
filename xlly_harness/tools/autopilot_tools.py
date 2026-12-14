"""自编排：目标级拆解与执行（autopilot）。

把「一个大目标」拆成带依赖的步骤图，逐步交给子 agent 执行，验证结果、
失败重试、全程落盘，进程死了能续。是自编排 agent 的目标层。

与 goal_mode（终端里的 `/goal`）的关系：
  · 这四个工具是**原语层**：拆/跑/查/续，直接调 agents.autopilot；
  · /goal 走的是 goal_mode.engine —— 在同样的原语之上加了状态机 + 四道熔断
    + 「不达目标不停」的多轮重规划。
  [2026-10-09] autopilot_resume 已改为复用 goal_mode.engine.resume_goal，
  免得同一个"续跑"在两处各长一套、其中一套还没有熔断保护。
"""
import json

from .registry import tool


def _m():
    try:
        import importlib
        return importlib.import_module("xlly_harness.agents.autopilot"), ""
    except Exception as e:
        return None, "[!!] 加载 autopilot 失败：%s: %s" % (type(e).__name__, e)


@tool("autopilot_plan",
      "把一个大目标拆成带依赖的步骤图（只拆不跑）。"
      "例如：帮我把这个需求拆成几步、规划一下这件事怎么做。",
      {"goal": {"type": "string"}, "context": {"type": "string"}}, ["goal"])
def autopilot_plan(goal, context=""):
    ap, err = _m()
    if err:
        return err
    g = ap.plan(goal, context=context)
    return "[ok] 已拆解为 %d 步，目标 id=%s\n%s" % (
        len(g["steps"]), g["id"], ap.render(g))


@tool("autopilot_run",
      "执行一个已拆解的目标（按依赖顺序跑，失败自动重试）。"
      "verify=True 时每步额外让 critic 独立验证产出；"
      "auto_replan=True 时某步彻底失败后自动重新安排剩余步骤。"
      "goal_id 来自 autopilot_plan 的返回；不传则执行最近一个。"
      "例如：把这个目标跑完、严格模式跑一遍那个计划。",
      {"goal_id": {"type": "string"}, "max_attempts": {"type": "integer"},
       "verify": {"type": "boolean"}, "auto_replan": {"type": "boolean"}},
      [])
def autopilot_run(goal_id="", max_attempts=2, verify=False, auto_replan=False):
    ap, err = _m()
    if err:
        return err
    if not goal_id:
        gs = ap.list_goals(1)
        if not gs:
            return "[!!] 还没有任何目标，先用 autopilot_plan 拆解一个"
        goal_id = gs[0]["id"]
    r = ap.run(goal_id, max_attempts=max_attempts, verify=verify,
               auto_replan=auto_replan)
    if not r.get("ok") and r.get("error"):
        return "[!!] %s" % r["error"]
    g = ap.load(goal_id)
    return ("[ok] %s  完成 %d/%d  失败 %d  跳过 %d  耗时 %ss\n%s"
            % (r["status"], r["done"], r["total"], r["failed"], r["skipped"],
               r["elapsed"], ap.render(g)))


@tool("autopilot_status",
      "看目标进度。不传 goal_id 则列出全部目标。"
      "例如：那个计划跑到哪了、还有哪些目标没做完。",
      {"goal_id": {"type": "string"}, "full": {"type": "boolean"}}, [])
def autopilot_status(goal_id="", full=False):
    ap, err = _m()
    if err:
        return err
    if goal_id:
        g = ap.load(goal_id)
        if not g:
            return "[!!] 找不到目标 %s" % goal_id
        return ap.render(g, full=full)
    gs = ap.list_goals(10)
    if not gs:
        return "(还没有目标)"
    lines = ["  %-18s %-9s %-5s %s" % ("id", "状态", "步数", "标题")]
    for g in gs:
        done = sum(1 for s in g.get("steps", []) if s["status"] == "done")
        lines.append("  %-18s %-9s %d/%d   %s"
                     % (g["id"], g.get("status", "?"), done,
                        len(g.get("steps", [])), g.get("title", "")[:34]))
    return "@@TABLE\n" + "\n".join(lines)


@tool("autopilot_resume",
      "续跑一个没跑完的目标（跳过已完成的步骤）。"
      "例如：接着上次那个计划继续做。",
      {"goal_id": {"type": "string"}}, [])
def autopilot_resume(goal_id=""):
    ap, err = _m()
    if err:
        return err
    if not goal_id:
        for g in ap.list_goals(10):
            if g.get("status") in ("ready", "running", "partial", "failed"):
                goal_id = g["id"]
                break
    if not goal_id:
        return "[!!] 没有待续的目标"
    # [2026-10-09] 交给 goal_mode 引擎续跑：同一套状态机 + 熔断 + 多轮重规划，
    # 不再各处一套。中断留下的 running 步骤也由它统一退回 pending 重新排队。
    try:
        from ..goal_mode.engine import resume_goal
        r = resume_goal(goal_id)
    except Exception as e:                                   # noqa: BLE001
        return "[!!] 续跑失败：%s: %s" % (type(e).__name__, e)
    if r.get("status") == "error":
        return "[!!] %s" % r.get("reason", "续跑失败")
    g = ap.load(goal_id)
    return ("[%s] 完成 %s/%s  失败 %s  跳过 %s  重规划 %s 轮  耗时 %ss\n%s"
            % (r.get("state") or r.get("status") or "?",
               r.get("done", 0), r.get("total", 0), r.get("failed", 0),
               r.get("skipped", 0), r.get("replan_rounds", 0),
               r.get("elapsed", 0), ap.render(g)))


def _split_paths(text):
    """把模型写的产出物清单拆成路径列表（逗号/顿号/分号/竖线/换行都算分隔符）。"""
    raw = str(text or "")
    # [2026-10-15 修·实跑发现] 原来只认半角逗号/分号/换行：中文顿号「、」和全角
    # 逗号「，」**不是分隔符**，于是 `a.txt、b.md（已落盘），c.json` 只切出一条
    # "a.txt、b.md"，`c.json` 直接丢掉 —— 而模型（中文语境）最常写的正是这两个。
    # 丢路径的后果是"完成声明"永远核不过、目标一路跑到轮数上限（T16c 实测）。
    for _sep in ("；", "、", "，", "|", ";"):
        raw = raw.replace(_sep, ",")
    raw = raw.replace("\r", ",").replace("\n", ",")
    out = []
    for p in raw.split(","):
        p = p.strip().strip("`'\"")
        if not p:
            continue
        # 模型爱写 "文件：a.txt" / "a.txt（已落盘）" 这类，剥掉前缀与括注
        for _pre in ("文件：", "文件:", "路径：", "路径:", "outputs:", "evidence:"):
            if p.startswith(_pre):
                p = p[len(_pre):].strip()
        p = p.split("（")[0].split("(")[0].strip()
        if p and p not in out:
            out.append(p)
    return out


@tool("goal_done",
      "声明当前 /goal 目标已达成 —— 自续循环的**唯一**收尾信号。"
      "真做完之后才调用，并把产出物路径写进 outputs；"
      "声称的路径**不在盘上**会被驳回、要求你补一轮。例如：目标完成，收尾。",
      {"summary": {"type": "string"}, "outputs": {"type": "string"},
       "evidence": {"type": "string"}},
      ["summary"])
def goal_done(summary, outputs="", evidence=""):
    """登记「目标已完成」声明。

    [2026-10-13 新增·自续语义] 用户定稿：/goal = 正常 agent 回合 + 每轮结束自我
    发送新提示词，直到达成。"达成"不能靠模型在正文里随口说一句（那种话每轮都有），
    所以给它一个**硬信号**：调用本工具。自续驱动每轮结束都来查这里的登记。

    [2026-10-13 补·真机实测] 光有硬信号还不够 —— 原来它**零证据**：模型调一次就
    算达成。现在要求把产出物路径写进 `outputs`，自续驱动会**逐个到盘上核对**：
    声称了但在盘上不存在的，这次声明被驳回并在下一轮开头告知缺口。
    一个路径都不写 = 无从核查（不误伤，放行），但那是下策：有产出物就该写。

    没在跑目标时调用 -> 如实告知，不写任何状态（免得普通对话里误触发）。
    """
    try:
        from ..goal_mode import state as _gs
    except Exception as e:                                   # noqa: BLE001
        return "[!!] 无法读取目标状态：%s: %s" % (type(e).__name__, e)
    st = _gs.load_state() or {}
    sd = _gs.selfdrive_of(st)          # 唯一口径（坏值当空）
    if not _gs.selfdrive_armed(st):
        return ("[..] 当前没有在跑 /goal 目标，这条声明没有登记。"
                "（普通对话里不需要它，直接把结论说给用户。）")
    _s = str(summary or "").strip()[:400]
    if not _s:
        return "[!!] summary 不能为空：用一句话说明达成了什么。"
    _outs = _split_paths(outputs)[:20]
    sd["done_claimed"] = _s
    sd["done_evidence"] = str(evidence or "").strip()[:1000]
    sd["done_outputs"] = _outs
    sd["done_round"] = _gs.selfdrive_round(st)
    if _outs:
        sd["outputs_expected"] = list(dict.fromkeys(
            list(sd.get("outputs_expected") or []) + _outs))[-20:]
    st["selfdrive"] = sd
    _gs.note(st, "goal_done", _s[:200])
    # [2026-10-13 修·审计发现] 这里原来**不兜异常**：`save_state` 的主写（当前槽）
    # 是故意 fail-fast 的，写不进去就抛。而本工具是"达成"的**唯一**硬信号 ——
    # 抛出去之后，工具层虽然会把它包成 `[!!]` 交给模型，但 `st["selfdrive"]` 只改了
    # **内存里的副本**，盘上的 `done_claimed` 从未登记 → 自续循环本轮结束去查盘时
    # **看不到达成**，于是照旧再发一轮（模型还得再宣告一次）。用户看到的是
    # "明明说达成，它却又跑了一轮"。现在：落盘失败就**明确告诉模型"没登记"**，
    # 让它知道必须重试，而不是以为已经报道过了。
    try:
        _gs.save_state(st)
    except Exception as _e_save:                                 # noqa: BLE001
        try:
            from ..quiet import note as _qnote
            _qnote(_e_save, "tools/autopilot_tools:goal_done:save")
        except Exception:                                        # noqa: BLE001
            pass
        return ("[!!] 「目标达成」声明**没有登记成功**（状态写盘失败：%s）。"
                "盘上仍然不认为目标已达成，自续循环会继续跑。"
                "先确认数据目录可写、有空间，然后**再调用一次本工具**。" % str(_e_save)[:120])
    if _outs:
        return ("[ok] 已登记「目标达成」声明（第 %d 轮），产出物 %d 个：%s。"
                "自续循环会在本轮结束后**到盘上逐个核对**，通过才收尾。"
                % (int(sd.get("done_round") or 0), len(_outs), "、".join(_outs[:5])))
    return ("[ok] 已登记「目标达成」声明（第 %d 轮）。自续循环会在本轮结束后收尾，"
            "不会再自我发送下一轮。注意：没写 outputs 时这次声明无从核对。"
            % int(sd.get("done_round") or 0))
