# -*- coding: utf-8 -*-
"""跨设备会话检查点：可移植 JSON 包 + 不可续边界显式标注。

为什么需要它
------------
``core/session_manager`` 的 ``save()/restore()`` 已经能原子落盘并恢复
``SessionSnapshot``，但它是**本机数据根内**的断点；跨设备交接还需要：

  1. 一份自包含、带 schema/version 的可移植包（拷到另一台机器即可用）；
  2. 把「哪些东西迁移不过去」写进包里，而不是静默丢失；
  3. 原数据根 / 会话级配置随包走，恢复端能对账。

包的结构
--------
包体 = ``SessionSnapshot.to_dict()`` 的全部字段 + 一个顶层 ``checkpoint``::

    {
      "schema_version": 3, "session_id": "...", "state": "...",
      ...,
      "checkpoint": {
        "schema": "xlly.session.checkpoint",
        "version": 1,
        "origin": "device-A",
        "exported_at": 1794202781.0,
        "data_root": "E:/xlly-data-A",
        "config": {"workspace": "...", "labels": {...}, "model": "...", "cwd": "..."},
        "artifacts": ["E:/out/report.md"],
        "history_trimmed": 0,
        "unresumable": [ {...}, ... ]
      }
    }

为什么 ``checkpoint`` 放在顶层而不塞进 ``context``：``SessionSnapshot.from_dict``
对未知顶层键的约定是「收进 ``extra``，不丢数据」，因此这个包可以直接交给
``SessionManager.restore()`` 读取，无需额外的转换步骤。消息序列与工具调用
对则放在 ``context`` 下（契约规定 ``context`` 由 agent 侧决定内容）。

边界（交接后不可续，必须显式列出）
--------------------------------
  · ``file_handle``        正在写的文件句柄：OS 句柄不可序列化，永不在包里；
  · ``inflight_tool``      工具执行到一半进程被杀：实测（2026-11-09）首个节点被杀时
                           盘上无快照，后续节点被杀时快照只保留旧进度且把已完成节点
                           误标为 running。现已改为执行前写入前向标记并落盘；
                           续跑按「台账已完成→取结果 / 只读幂等→重放 /
                           有副作用或不可判定→人工确认」三路分流，禁止默默重跑；
  · ``pending_approval``   挂起中的审批协程：绑定原进程，恢复后需重新发起审批；
  · ``host_path_artifact`` 依赖本机路径的产物：新设备不保证同路径存在。

端到端实测（2026-11-09，子进程真 kill → 新进程 resume）
-----------------------------------------------------
四个时点各跑一次，产物与「一次跑完」参照比对：

  · 首个节点执行前（盘上已有初始检查点）→ 新进程跑完全部节点，
    副作用工具恰好执行 1 次，产物与参照逐字节一致；
  · 副作用工具执行中 → 新进程**拦截**（``needs_confirmation``），
    副作用工具不再执行；盘上是半写状态（只有 BEGIN，没有 END）；
  · 副作用工具返回后、``mark_finished`` 前 → 同样**拦截**：此时
    工具台账尚未落盘，完成状态不可判定，只能人工确认，不能自动续；
  · 台账已落盘后再被杀（附加证据）→ ``already_done``，直接取台账结果，
    已完成副作用工具绝不重跑，产物与参照一致。

口径不变：``inflight_tool`` 恒为 ``conditional`` /
``replay_if_readonly_else_confirm``。本模块只提供读包入口，不替代
``inflight_tool.plan_resume`` 的判定。

零第三方依赖；写盘复用项目唯一原子写出口 ``utils.io.save_json``。
"""
from __future__ import annotations

import os
import time

from ..utils.io import load_json, save_json

#: 包自身的 schema 标识（与 ``SessionSnapshot.schema_version`` 是两套编号）。
SCHEMA = "xlly.session.checkpoint"
VERSION = 1

#: 交接边界类别：固定四种，任何检查点都至少声明一次，避免「没说 = 没丢」。
BOUNDARIES = ("file_handle", "inflight_tool", "pending_approval",
              "host_path_artifact")

_KIND_TEXT = {
    "file_handle": "正在写的文件句柄不可序列化，任何检查点都不包含它",
    "inflight_tool": ("工具已开始但结果未落盘；实测盘上可能出现「无快照」或"
                      "「把上一节点误标为运行中」两种不干净状态"),
    "pending_approval": "挂起中的审批协程绑定原进程，不能迁移",
    "host_path_artifact": "产物路径绑定原设备文件系统，新设备不保证同路径存在",
}

_KIND_AFTER = {
    "file_handle": "reopen",
    "inflight_tool": "replay_if_readonly_else_confirm",
    "pending_approval": "reapprove",
    "host_path_artifact": "manual_copy",
}

#: 各类边界实测后的状态：``conditional`` 表示需按工具副作用与台账证据分流。
BOUNDARY_STATUS = {
    "file_handle": "unresumable",
    "inflight_tool": "conditional",
    "pending_approval": "unresumable",
    "host_path_artifact": "unresumable",
}


class CheckpointError(ValueError):
    """检查点包不合法（schema/version/结构不符）。"""


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def _as_str(value, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def boundary(kind: str, items=None, detail: str = "") -> dict:
    """构造一条显式的「交接后不可续」记录。"""
    k = _as_str(kind)
    if k not in BOUNDARIES:
        raise CheckpointError("未知交接边界类别：%r（可选：%s）"
                              % (kind, ", ".join(BOUNDARIES)))
    return {
        "kind": k,
        "items": [str(x) for x in _as_list(items)],
        "reason": detail or _KIND_TEXT[k],
        "resumable_after": _KIND_AFTER[k],
        "status": BOUNDARY_STATUS[k],
    }


def compute_unresumable(snapshot: dict, *, artifacts=None) -> list:
    """按检查点真实内容算出不可续项；``file_handle`` 恒在（边界声明）。"""
    snap = _as_dict(snapshot)
    out = []
    pending = _as_dict(snap.get("pending_approvals"))
    if pending:
        out.append(boundary("pending_approval", sorted(pending)))
    cursor = _as_dict(snap.get("cursor"))
    if "inflight_tools" in cursor:
        # 新格式：只认执行前写入的真实工具标记，避免把 agent 节点或旧残影误报。
        inflight = sorted(_as_dict(cursor.get("inflight_tools")).keys())
    else:
        # 旧格式快照没有前向标记，只能退化为 running；副作用等级未知，续跑需人工确认。
        inflight = [str(x) for x in _as_list(cursor.get("running")) if str(x)]
    if inflight:
        out.append(boundary("inflight_tool", inflight))
    host = [a for a in _as_list(artifacts)
            if isinstance(a, str) and a and os.path.isabs(a)]
    if host:
        out.append(boundary("host_path_artifact", host))
    out.append(boundary("file_handle"))
    return out


def build(snapshot: dict, *, origin: str = "", note: str = "",
          data_root: str = "", config=None, artifacts=None,
          history_trimmed: int = 0, now=None) -> dict:
    """把 ``SessionSnapshot.to_dict()`` 扩成可移植包（纯 JSON）。"""
    snap = dict(_as_dict(snapshot))
    if not _as_str(snap.get("session_id")):
        raise CheckpointError("快照缺少 session_id，拒绝导出")
    meta = {
        "schema": SCHEMA,
        "version": VERSION,
        "origin": _as_str(origin),
        "note": _as_str(note),
        "exported_at": round(float(now if now is not None else time.time()), 3),
        "data_root": _as_str(data_root),
        "config": dict(_as_dict(config)),
        "artifacts": [str(x) for x in _as_list(artifacts)],
        "history_trimmed": max(0, int(history_trimmed or 0)),
    }
    meta["unresumable"] = compute_unresumable(snap, artifacts=meta["artifacts"])
    snap["checkpoint"] = meta
    return snap


def validate(bundle) -> tuple:
    """硬校验；不过就拒（调用方不许截断重拼）。返回 ``(ok, why)``。"""
    if not isinstance(bundle, dict):
        return False, "检查点不是对象"
    if not _as_str(bundle.get("session_id")):
        return False, "检查点缺少 session_id"
    meta = bundle.get("checkpoint")
    if not isinstance(meta, dict):
        return False, "检查点缺少 checkpoint 元信息"
    if _as_str(meta.get("schema")) != SCHEMA:
        return False, "schema 不匹配：%r" % meta.get("schema")
    ver = meta.get("version")
    if not isinstance(ver, int) or ver < 1:
        return False, "version 不合法：%r" % ver
    if ver > VERSION:
        return False, "version 过高（包 %r > 本机 %r），请升级后再导入" % (ver, VERSION)
    for key in ("dag", "results", "context", "cursor", "pending_approvals"):
        if key in bundle and not isinstance(bundle.get(key), dict):
            return False, "%s 必须是对象" % key
    ctx = bundle.get("context")
    if ctx is not None:
        if not isinstance(ctx, dict):
            return False, "context 必须是对象"
        if "messages" in ctx and not isinstance(ctx.get("messages"), list):
            return False, "context.messages 必须是数组"
    return True, ""


def save(bundle: dict, path: str) -> str:
    """原子落盘（tmp + fsync + replace）；失败显式抛，不假装成功。"""
    ok, why = validate(bundle)
    if not ok:
        raise CheckpointError(why)
    ok, detail = save_json(_as_str(path), bundle)
    if not ok:
        raise CheckpointError("检查点写入失败：%s" % detail)
    return _as_str(path)


def load(path: str) -> dict:
    """读取并硬校验；损坏/不合法显式抛 ``CheckpointError``。"""
    data = load_json(_as_str(path), default=None)
    if not isinstance(data, dict):
        raise CheckpointError("检查点不存在或不是对象：%s" % path)
    ok, why = validate(data)
    if not ok:
        raise CheckpointError("检查点不合法（%s）：%s" % (path, why))
    return data


def messages_of(bundle: dict) -> list:
    """取包里的消息序列（含 tool 角色与工具调用对）。"""
    ctx = _as_dict(_as_dict(bundle).get("context"))
    msgs = ctx.get("messages")
    return msgs if isinstance(msgs, list) else []


def tool_calls_of(bundle: dict) -> dict:
    ctx = _as_dict(_as_dict(bundle).get("context"))
    calls = ctx.get("tool_calls")
    return calls if isinstance(calls, dict) else {}


def unresumable_of(bundle: dict) -> list:
    """取包里登记的不可续项；包缺失时返回空数组（不伪造）。"""
    meta = _as_dict(_as_dict(bundle).get("checkpoint"))
    return [x for x in _as_list(meta.get("unresumable")) if isinstance(x, dict)]


def resume_plan(bundle: dict, *, readonly_tools=None) -> list:
    """给定检查点包，返回三路续跑决策（口径唯一来源：``inflight_tool``）。

    包本身就是 ``cursor/context/results/dag`` 的载体，因此可以直接交给
    ``inflight_tool.plan_resume``。延迟导入避免模块级循环依赖。

    ``readonly_tools`` 必须由**接收端**显式传入：便携包不携带宿主的只读
    白名单，包里的 ``effect=read_only`` 只是发送端当时的判定，接收端还要
    用自己的白名单复核，否则 ``replay`` 会被误降级为 ``needs_confirmation``。
    """
    from . import inflight_tool

    return inflight_tool.plan_resume(_as_dict(bundle),
                                     readonly_tools=readonly_tools)


def resume_readiness(bundle: dict, *, readonly_tools=None) -> dict:
    """给接收端一个可直接判定的续跑就绪摘要。

    ``auto_resumable=False`` 表示存在只能人工确认的副作用工具；调用方必须
    把 ``decisions`` 原样呈现给用户，禁止静默重放。``boundary_status`` /
    ``resumable_after`` 直接引用边界表，保证包声明与判定口径不漂移。
    """
    decisions = resume_plan(bundle, readonly_tools=readonly_tools)
    blocked = [x for x in decisions
               if _as_str(x.get("action")) == "needs_confirmation"]
    has_inflight = bool(decisions)
    return {
        "inflight": len(decisions),
        "blocked": len(blocked),
        "auto_resumable": not blocked,
        "decisions": decisions,
        "boundary_status": BOUNDARY_STATUS["inflight_tool"] if has_inflight else "",
        "resumable_after": _KIND_AFTER["inflight_tool"] if has_inflight else "",
    }


def summary(bundle: dict) -> dict:
    """恢复端对账用的缩略信息。"""
    meta = _as_dict(_as_dict(bundle).get("checkpoint"))
    results = _as_dict(_as_dict(bundle).get("results"))
    done = [k for k, v in results.items()
            if isinstance(v, dict) and _as_str(v.get("state")) == "success"]
    return {
        "session_id": _as_str(_as_dict(bundle).get("session_id")),
        "origin": _as_str(meta.get("origin")),
        "data_root": _as_str(meta.get("data_root")),
        "exported_at": meta.get("exported_at"),
        "messages": len(messages_of(bundle)),
        "tool_calls": len(tool_calls_of(bundle)),
        "dag_nodes": len(_as_dict(_as_dict(bundle).get("dag"))),
        "done_nodes": len(done),
        "unresumable": len(unresumable_of(bundle)),
        "config": dict(_as_dict(meta.get("config"))),
    }
