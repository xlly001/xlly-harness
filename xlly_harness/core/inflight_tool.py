# -*- coding: utf-8 -*-
"""工具执行中断（inflight_tool）的检查点续跑判定。

实测背景（2026-11-09，子进程真 kill，证据见 runtime/tmp/inflight-ckpt/）：

* 情形 A：第一个节点就是慢工具，kill 后 snapshots 目录**没有任何快照**；
* 情形 B：第二个节点是慢工具，kill 后盘上快照停留在上一个节点完成时，
  ``cursor.running`` 把**已经完成**的 n1 标成运行中，真正在途的 n2 毫无痕迹。

也就是说，进程被杀时盘上既不写“工具未开始”，也不写“工具已执行但结果未落”，
而是留下**记错节点**的旧进度。仅凭旧进度续跑无法判断在途工具是否已产生副作用。

本模块给出三条出口，判定一律保守（拿不准就判不可自动重放）：

1. 台账/盘上能确认已完成 → ``already_done``，直接取结果，不再执行；
2. 只读幂等工具 → ``replay``，允许安全重放；
3. 其余（有副作用或完成状态不可判定）→ ``needs_confirmation``，
   必须人工确认后才允许重放，禁止默默重跑。

写前向标记由 :func:`mark_started` 在工具真正执行前完成并落盘，
工具结束（成功/失败/超时）由 :func:`mark_finished` 清除。
"""

from __future__ import annotations

import hashlib
import json
import time

#: 会话 ``cursor`` 中保存“工具已开始但结果未落”的键。
CURSOR_KEY = "inflight_tools"

EFFECT_READ_ONLY = "read_only"
EFFECT_SIDE_EFFECT = "side_effect_unknown"

ACTION_ALREADY_DONE = "already_done"
ACTION_REPLAY = "replay"
ACTION_NEEDS_CONFIRMATION = "needs_confirmation"

#: 明确只读且幂等的工具白名单；不在表内的一律按有副作用处理。
DEFAULT_READ_ONLY_TOOLS = frozenset({
    "read_file",
    "read_lines",
    "list_dir",
    "repo_map",
    "code_symbols",
    "find_symbol",
    "read_symbol",
    "git_log",
    "git_diff",
    "git_blame",
    "git_show",
    "git_snapshot",
})


def _t(key: str, **kw) -> str:
    try:
        from ..i18n import t

        return t(key, **kw)
    except Exception:
        return key


def _cursor_of(target):
    """接受 Session 对象或快照 dict，返回 cursor 字典；不存在时返回 ``None``。"""
    if isinstance(target, dict):
        cur = target.get("cursor")
    else:
        cur = getattr(target, "cursor", None)
    return cur if isinstance(cur, dict) else None


def _context_of(target) -> dict:
    if isinstance(target, dict):
        ctx = target.get("context")
    else:
        ctx = getattr(target, "context", None)
    return ctx if isinstance(ctx, dict) else {}


def _results_of(target) -> dict:
    if isinstance(target, dict):
        res = target.get("results")
    else:
        res = getattr(target, "results", None)
    return res if isinstance(res, dict) else {}


def _dag_of(target) -> dict:
    if isinstance(target, dict):
        dag = target.get("dag")
    else:
        dag = getattr(target, "dag", None)
    return dag if isinstance(dag, dict) else {}


def _is_tool_node(node) -> bool:
    meta = node.get("meta") if isinstance(node, dict) else {}
    kind = str((meta or {}).get("kind") or "tool").strip().lower()
    return kind in ("tool", "call")


def allowlist(readonly_tools=None) -> frozenset:
    """返回只读白名单；显式传入的集合会**替换**默认表，便于宿主定制。"""
    if readonly_tools is None:
        return DEFAULT_READ_ONLY_TOOLS
    try:
        return frozenset(str(x) for x in readonly_tools if str(x))
    except TypeError:
        return DEFAULT_READ_ONLY_TOOLS


def classify(tool, *, readonly_tools=None) -> str:
    """按白名单判定工具副作用等级；默认保守判为有副作用。"""
    name = str(tool or "")
    if name and name in allowlist(readonly_tools):
        return EFFECT_READ_ONLY
    return EFFECT_SIDE_EFFECT


def _digest(args) -> str:
    try:
        blob = json.dumps(args or {}, ensure_ascii=False, sort_keys=True,
                          default=str)
    except Exception:
        blob = "{}"
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def mark_started(session, task_id: str, tool: str, args=None, *,
                 readonly_tools=None, now=None) -> dict:
    """在工具真正执行前写入前向标记（调用方负责随后落盘）。"""
    tid = str(task_id or "")
    cursor = _cursor_of(session)
    if not tid or cursor is None:
        return {}
    bucket = cursor.get(CURSOR_KEY)
    if not isinstance(bucket, dict):
        bucket = {}
        cursor[CURSOR_KEY] = bucket
    entry = {
        "task_id": tid,
        "tool": str(tool or ""),
        "effect": classify(tool, readonly_tools=readonly_tools),
        "args_digest": _digest(args),
        "started_at": round(float(now if now is not None else time.time()), 3),
    }
    bucket[tid] = entry
    return entry


def mark_finished(session, task_id: str) -> bool:
    """工具结束（成功/失败/超时）后清除标记，并顺手清掉同节点的 running 残影。"""
    tid = str(task_id or "")
    cursor = _cursor_of(session)
    if cursor is None:
        return False
    removed = False
    bucket = cursor.get(CURSOR_KEY)
    if isinstance(bucket, dict):
        removed = bucket.pop(tid, None) is not None
    running = cursor.get("running")
    if isinstance(running, list) and tid in running:
        cursor["running"] = [x for x in running if x != tid]
    return removed


def pending(target) -> dict:
    """返回在途工具标记。

    新格式快照只认 ``cursor[inflight_tools]``；旧格式（无该键）才回退到
    ``cursor.running``，并把副作用等级标为未知，续跑时按人工确认处理。
    """
    cursor = _cursor_of(target) or {}
    out = {}
    if CURSOR_KEY in cursor:
        bucket = cursor.get(CURSOR_KEY)
        if isinstance(bucket, dict):
            for tid, entry in bucket.items():
                if isinstance(entry, dict):
                    item = dict(entry)
                    item.setdefault("task_id", str(tid))
                    out[str(tid)] = item
        return out
    running = cursor.get("running")
    if isinstance(running, list):
        dag = _dag_of(target)
        for tid in running:
            name = str(tid or "")
            if not name:
                continue
            node = dag.get(name)
            # 旧格式快照没有前向标记，只能看 running；但 agent 节点不是工具，
            # 不能误报成 inflight_tool。dag 缺失时保守纳入（续跑需人工确认）。
            if isinstance(node, dict) and not _is_tool_node(node):
                continue
            out[name] = {"task_id": name, "tool": "", "effect": "",
                         "started_at": 0.0, "legacy_running": True}
    return out


def completion_evidence(target, task_id: str) -> dict:
    """从工具台账里找“已完成”证据；只有 ``ok is True`` 才算数。"""
    calls = _context_of(target).get("tool_calls")
    if not isinstance(calls, dict):
        return {}
    entry = calls.get(str(task_id or ""))
    if isinstance(entry, dict) and entry.get("ok") is True:
        return entry
    return {}


def recover_completed(session, nodes) -> list:
    """用工具台账补回“已完成但未来得及写入 results”的节点。

    实测：节点完成后的落盘发生在 terminal 事件之前，所以进程若在后续节点被杀，
    已完成节点在盘上只有 ``context.tool_calls`` 台账、``results`` 仍是空的；
    不补回就会在续跑时把**已成功的副作用工具**再跑一遍。这里只认
    ``ok is True`` 的台账证据，且仅处理 tool 类型节点。
    """
    recovered = []
    results = _results_of(session)
    for node in nodes or []:
        tid = str(getattr(node, "id", "") or "")
        if not tid:
            continue
        meta = getattr(node, "meta", {}) or {}
        if str(meta.get("kind") or "tool").strip().lower() not in ("tool", "call"):
            continue
        row = results.get(tid) if isinstance(results, dict) else None
        if isinstance(row, dict) and str(row.get("state") or "") == "success":
            continue
        evidence = completion_evidence(session, tid)
        if not evidence:
            continue
        try:
            session.mark_dag_node(tid, "success",
                                  output=evidence.get("result", ""),
                                  attempts=int(evidence.get("attempts", 1) or 1))
        except Exception:
            continue
        mark_finished(session, tid)
        recovered.append({
            "task_id": tid,
            "tool": str(evidence.get("tool") or ""),
            "result": evidence.get("result", ""),
            "message": _t("inflight.resume.ledger_recovered",
                          tool=str(evidence.get("tool") or tid), task_id=tid),
        })
    return recovered


def plan_resume(target, *, readonly_tools=None) -> list:
    """为每个在途工具给出续跑决策（不修改会话）。"""
    allowed = allowlist(readonly_tools)
    results = _results_of(target)
    decisions = []
    for tid, entry in sorted(pending(target).items()):
        tool = str(entry.get("tool") or "")
        evidence = completion_evidence(target, tid)
        row = results.get(tid) if isinstance(results, dict) else None
        done_row = row if isinstance(row, dict) else {}
        if evidence or str(done_row.get("state") or "") == "success":
            decisions.append({
                "task_id": tid,
                "tool": tool,
                "action": ACTION_ALREADY_DONE,
                "result": evidence.get("result", done_row.get("output", "")),
                "message": _t("inflight.resume.already_done", tool=tool or tid,
                              task_id=tid),
            })
            continue
        effect = str(entry.get("effect") or "")
        if effect == EFFECT_READ_ONLY and tool in allowed:
            decisions.append({
                "task_id": tid,
                "tool": tool,
                "action": ACTION_REPLAY,
                "result": "",
                "message": _t("inflight.resume.replay", tool=tool or tid,
                              task_id=tid),
            })
            continue
        decisions.append({
            "task_id": tid,
            "tool": tool,
            "action": ACTION_NEEDS_CONFIRMATION,
            "result": "",
            "message": _t("inflight.resume.needs_confirmation",
                          tool=tool or tid, task_id=tid),
        })
    return decisions


def apply_decisions(session, decisions, *, allow_confirmed: bool = False) -> dict:
    """把安全决策落到会话；未确认的副作用工具保持原样。

    ``already_done`` 直接把节点记成成功，让 DAG 续跑时跳过；
    ``replay`` 清除标记，交给正常重放；
    ``needs_confirmation`` 仅在 ``allow_confirmed=True`` 时清除标记。
    """
    applied = []
    kept = []
    for item in decisions or []:
        if not isinstance(item, dict):
            continue
        tid = str(item.get("task_id") or "")
        if not tid:
            continue
        action = str(item.get("action") or "")
        if action == ACTION_ALREADY_DONE:
            try:
                session.mark_dag_node(tid, "success",
                                      output=item.get("result", ""),
                                      attempts=1)
            except Exception:
                pass
            mark_finished(session, tid)
            applied.append(dict(item))
        elif action == ACTION_REPLAY:
            mark_finished(session, tid)
            applied.append(dict(item))
        elif action == ACTION_NEEDS_CONFIRMATION and allow_confirmed:
            mark_finished(session, tid)
            applied.append(dict(item))
        else:
            kept.append(dict(item))
    return {"applied": applied, "kept": kept}


class InflightToolBlocked(RuntimeError):
    """存在无法判定是否完成的副作用工具时抛出，禁止自动重放。"""

    def __init__(self, decisions=None):
        self.decisions = [dict(x) for x in (decisions or []) if isinstance(x, dict)]
        names = sorted({str(d.get("tool") or d.get("task_id") or "-")
                        for d in self.decisions})
        super().__init__(_t("inflight.resume.blocked",
                            count=len(self.decisions),
                            tools=", ".join(names) or "-"))
