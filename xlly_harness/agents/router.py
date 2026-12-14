# -*- coding: utf-8 -*-
"""确定性任务路由（Super-agent Router 的最小实现，纯代码、不调模型）。

为什么需要
----------
`agents/orchestrator.run_one` 已经统一了子 Agent 内核，但「派给谁、先派谁、
哪些能并行、失败了谁收」目前全靠模型在提示词里自觉。Super-agent 的做法是把
Router 显式化；本模块先做**确定性**的那一半：

    tasks + workers  ──>  拓扑序  ──>  按能力打分的批次计划（含理由/未分配原因）

边界（刻意不做的部分）
----------------------
· **不调模型**：打分是纯规则（角色匹配 / 工具重叠 / 槽位），结果可复现；
· **不改现有执行链**：`orchestrator` / `subagent_runner` 调用它拿到计划后
  自行决定怎么派；本模块不 import 它们，避免依赖环；
· **不假装能派**：没有空闲槽位/依赖成环时如实进 `unassigned` / `errors`。

任务 schema（dict）：
    id       str，缺省 t0/t1…（按数组顺序）
    goal     str，必填非空
    deps     [str]，依赖的任务 id（默认 []）
    role     str，默认 general（决定派给谁）
    budget   number，可选（token/调用预算，本模块只透传）
    cwd      str，可选（工作目录，透传）
    deadline number，可选（epoch 秒，本模块只用于标注已过期）
    tools    [str]，可选（期望工具，参与打分）

worker schema（dict）：
    id       str
    roles    [str]（空 = 通配）
    tools    [str]（空 = 不参与工具打分）
    slots    int，>=1（每批可并行数，默认 1）

对外：
    normalize_task(raw, idx=0) / normalize_tasks(raws)
    topo_order(tasks) -> (order, errors)
    ready(tasks, done_ids) -> [task]
    score(task, worker) -> (score, why)
    plan(tasks, workers=None) -> {ok, order, batches, unassigned, errors}
"""
from __future__ import annotations

import time


# ── schema ────────────────────────────────────────────────

def _num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _str_list(v):
    if not v:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.replace("，", ",").split(",") if x.strip()]
    if isinstance(v, (list, tuple, set)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [str(v).strip()]


def normalize_task(raw, idx=0):
    """校验并补全一条任务。返回 dict；非法输入抛 ValueError（带字段名）。"""
    if not isinstance(raw, dict):
        raise ValueError("任务必须是对象，收到 %s" % type(raw).__name__)
    tid = str(raw.get("id") or "t%d" % idx).strip()
    if not tid:
        raise ValueError("任务 id 不能为空")
    goal = str(raw.get("goal") or raw.get("task") or "").strip()
    if not goal:
        raise ValueError("任务 %s 缺少 goal" % tid)
    return {
        "id": tid,
        "goal": goal,
        "deps": [d for d in _str_list(raw.get("deps")) if d],
        "role": str(raw.get("role") or "general").strip() or "general",
        "budget": _num(raw.get("budget")),
        "cwd": str(raw.get("cwd") or "").strip(),
        "deadline": _num(raw.get("deadline")),
        "tools": _str_list(raw.get("tools")),
        "retries": max(0, int(_num(raw.get("retries")) or 0)),
        "retry_delay": max(0.0, _num(raw.get("retry_delay")) or 0.0),
    }


def normalize_tasks(raws):
    """批量校验。返回 (tasks, errors)；单条失败不拖垮整批，错误里带下标。"""
    tasks, errors = [], []
    seen = set()
    for i, raw in enumerate(raws or []):
        try:
            t = normalize_task(raw, i)
            if t["id"] in seen:
                raise ValueError("任务 id 重复：%s" % t["id"])
            seen.add(t["id"])
            tasks.append(t)
        except ValueError as e:
            errors.append("第 %d 条：%s" % (i + 1, e))
    # 依赖必须存在（否则拓扑序会给出误导性的「无依赖」）
    ids = {t["id"] for t in tasks}
    for t in tasks:
        for d in t["deps"]:
            if d not in ids:
                errors.append("任务 %s 依赖了不存在的 %s" % (t["id"], d))
    return tasks, errors


def normalize_workers(raws=None):
    if not raws:
        return [{"id": "local", "roles": [], "tools": [], "slots": 2}]
    out = []
    for i, raw in enumerate(raws):
        if not isinstance(raw, dict):
            raise ValueError("worker 必须是对象，收到 %s" % type(raw).__name__)
        try:
            slots = int(raw.get("slots") or 1)
        except (TypeError, ValueError):
            slots = 1
        out.append({"id": str(raw.get("id") or "w%d" % i),
                    "roles": _str_list(raw.get("roles")),
                    "tools": _str_list(raw.get("tools")),
                    "slots": max(1, slots)})
    out.sort(key=lambda w: w["id"])
    return out


# ── 拓扑 ──────────────────────────────────────────────────

def topo_order(tasks):
    """Kahn 拓扑序（同层按 id 字典序，保证可复现）。返回 (order, errors)。"""
    by_id = {t["id"]: t for t in tasks}
    indeg = {t["id"]: 0 for t in tasks}
    children = {t["id"]: [] for t in tasks}
    for t in tasks:
        for d in t["deps"]:
            if d not in by_id:
                continue
            indeg[t["id"]] += 1
            children[d].append(t["id"])
    ready_ids = sorted([i for i, n in indeg.items() if n == 0])
    order = []
    while ready_ids:
        cur = ready_ids.pop(0)
        order.append(cur)
        for ch in sorted(children[cur]):
            indeg[ch] -= 1
            if indeg[ch] == 0:
                ready_ids.append(ch)
        ready_ids.sort()
    errors = []
    if len(order) != len(tasks):
        stuck = sorted(set(by_id) - set(order))
        errors.append("依赖成环，无法排序：%s" % ", ".join(stuck))
    return order, errors


def ready(tasks, done_ids):
    """依赖都已完成、且自己还没完成的任务（按 id 排序）。"""
    done = set(done_ids or ())
    return sorted([t for t in tasks
                   if t["id"] not in done and all(d in done for d in t["deps"])],
                  key=lambda t: t["id"])


# ── 能力打分与分批 ────────────────────────────────────────

def score(task, worker):
    """确定性打分：角色匹配 > 工具重叠 > 通配。返回 (score, why)。"""
    s, why = 0, []
    roles = worker.get("roles") or []
    if not roles:
        s += 1
        why.append("通配 worker")
    elif task["role"] in roles:
        s += 10
        why.append("角色匹配 %s" % task["role"])
    if task.get("tools") and worker.get("tools"):
        hit = len(set(task["tools"]) & set(worker["tools"]))
        if hit:
            s += min(6, hit * 2)
            why.append("工具重叠 %d" % hit)
    return s, ("；".join(why) or "仅空闲")


def _pick(ready_tasks, workers, used):
    """一批之内：按任务 id 顺序贪心分配，同分取 worker id 小的。"""
    picks = []
    for t in ready_tasks:
        best = None
        for w in workers:
            if used.get(w["id"], 0) >= w["slots"]:
                continue
            sc, why = score(t, w)
            key = (-sc, w["id"])
            if best is None or key < best[0]:
                best = (key, w, sc, why)
        if best is None:
            continue
        _key, w, sc, why = best
        used[w["id"]] = used.get(w["id"], 0) + 1
        picks.append({"task": t["id"], "worker": w["id"],
                      "score": sc, "why": why})
    return picks


def plan(tasks, workers=None):
    """完整计划：拓扑序 -> 分批 -> 每批按能力分配。

    返回 {ok, order, batches:[{n, items:[{task,worker,score,why}]}],
          unassigned:[{task,reason}], errors}。
    同一批内的任务互不依赖（可并行）；批与批之间是依赖屏障。
    """
    workers = normalize_workers(workers)
    order, errors = topo_order(tasks)
    out = {"ok": not errors, "order": order, "batches": [],
           "unassigned": [], "errors": list(errors)}
    if errors:
        return out
    by_id = {t["id"]: t for t in tasks}
    done = set()
    batches = []
    while len(done) < len(tasks):
        rdy = ready(tasks, done)
        if not rdy:
            out["unassigned"].append({"task": "*", "reason": "依赖无法满足"})
            break
        used = {}
        picks = _pick(rdy, workers, used)
        if not picks:
            for t in rdy:
                out["unassigned"].append(
                    {"task": t["id"], "reason": "没有空闲 worker 槽位"})
            break
        batches.append({"n": len(batches) + 1, "items": picks})
        for p in picks:
            done.add(p["task"])
    out["batches"] = batches
    # 过期标注（不作为失败，只如实标出来）
    now = time.time()
    for b in batches:
        for it in b["items"]:
            t = by_id[it["task"]]
            if t.get("deadline") and now > t["deadline"]:
                it["overdue"] = True
    return out


def route(tasks, workers=None):
    """语义别名：等价于 plan()（给调用方更贴近 Router 的命名）。"""
    return plan(tasks, workers)


def _run_batch(specs, runner, slots):
    """跑一批子任务：runner 可注入；缺省走 orchestrator.run_parallel。"""
    if not specs:
        return {}
    if runner is not None:
        return runner(specs) or {}
    from .orchestrator import run_parallel
    return run_parallel(specs, max_workers=max(1, slots), progress=False)


def execute_plan(tasks, workers=None, runner=None, on_batch=None,
                 max_tasks=10, sleep=None):
    """按 `plan()` 的批次**真实派活**：批内并行、批间依赖屏障，返回聚合结果。

    runner(specs) -> {id: 文本}；缺省走 `orchestrator.run_parallel`（阻塞到本批
    全部跑完）。注入 runner 是为了离线测试不真的起子 Agent。
    `on_batch(batch)` 是可选进度回调（异常不影响执行）。

    重试（P2a-4）：任务可写 `retries`（次数，默认 0）与 `retry_delay`（秒）。
    只重跑**失败**的任务，且只在同一批内重试（依赖它的后续批次仍然等它）。
    """
    if len(tasks or []) > max_tasks:
        return {"ok": False, "plan": None, "results": {}, "failed": [],
                "attempts": {},
                "errors": ["任务数 %d 超过单次上限 %d" % (len(tasks), max_tasks)]}
    p = plan(tasks, workers)
    out = {"ok": p["ok"], "plan": p, "results": {}, "failed": [],
           "attempts": {}, "errors": list(p["errors"])}
    if p["errors"]:
        return out
    by_id = {t["id"]: t for t in tasks}
    slots = sum(w["slots"] for w in normalize_workers(workers))
    _sleep = sleep or time.sleep
    attempts = out["attempts"]
    for batch in p["batches"]:
        specs = [{"id": it["task"], "task": by_id[it["task"]]["goal"],
                  "role": by_id[it["task"]]["role"]}
                 for it in batch["items"]]
        if on_batch:
            try:
                on_batch(batch)
            except Exception:                                # noqa: BLE001
                pass
        pending = specs
        round_no = 0
        while pending:
            if round_no > 0:
                delay = max(float(by_id[s["id"]].get("retry_delay") or 0.0)
                            for s in pending)
                if delay > 0:
                    _sleep(min(delay, 30.0))
            got = _run_batch(pending, runner, slots)
            round_no += 1
            nxt = []
            for s in pending:
                tid = s["id"]
                txt = str(got.get(tid, "(无结果)"))
                attempts[tid] = attempts.get(tid, 0) + 1
                out["results"][tid] = txt
                bad = txt.lstrip().startswith(("[失败]", "[异常]", "[超时]"))
                if bad and attempts[tid] < 1 + int(by_id[tid].get("retries") or 0):
                    nxt.append(s)
            pending = nxt
    out["failed"] = [tid for tid, txt in out["results"].items()
                     if str(txt).lstrip().startswith(("[失败]", "[异常]", "[超时]"))]
    out["ok"] = bool(out["ok"]) and not out["failed"]
    return out


def summary(res, head=200):
    """把 execute_plan 的结果压成一份可读交付摘要（批次/次数/失败）。"""
    if not isinstance(res, dict):
        return "[错误] 结果不是 dict"
    if res.get("errors"):
        return "[错误] " + "；".join(str(e) for e in res["errors"])
    results = res.get("results") or {}
    failed = res.get("failed") or []
    att = res.get("attempts") or {}
    total = len(results)
    lines = ["完成 %d/%d 个任务%s"
             % (total - len(failed), total,
                ("，失败：" + ", ".join(failed)) if failed else "")]
    for tid, txt in results.items():
        extra = "（%d 次尝试）" % att[tid] if att.get(tid, 0) > 1 else ""
        lines.append("  - %s%s：%s" % (tid, extra,
                                       str(txt).replace("\n", " ")[:head]))
    return "\n".join(lines)
