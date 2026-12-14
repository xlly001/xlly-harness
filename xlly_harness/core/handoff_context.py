# -*- coding: utf-8 -*-
"""跨设备会话交接的**内容层**：可序列化 context bundle + 摘要 + 显式丢失清单。

定位
----
上一轮 ``core/handoff_security`` 解决「这个包是不是对的人发的」，``core/handoff_transport``
解决「包怎么从 A 到 B」。两者都默认「包里的内容本身是完整的」——本模块补的正是
这块空白：**交接的上下文到底哪些过去了、哪些过不去、过不去时用户能不能知道**。

一次交接包（``context bundle``）长这样::

    {
      "schema": "xlly.handoff.context",
      "version": 1,
      "created_at": 1794202781.0,
      "origin": "laptop-A",
      "session_id": "S-001",
      "digest": {"algo": "sha256", "value": "<hex>", "covers": "payload"},
      "payload": {
        "session": {
          "history": [ ... 裁剪后的消息尾部 ... ],
          "history_total": 120,
          "history_kept": 40,
          "trimmed": {"dropped": 80, "dropped_by_role": {...},
                      "first_kept_index": 80}
        },
        "goal": {"id": "...", "objective": "...", "state": "running",
                 "progress": {"done": 3, "total": 7, "percent": 42.86},
                 "current_step": "..."},
        "tasks": {"graph_id": "...", "nodes": [...], "done": [...],
                  "pending": [...], "next_ready": [...]},
        "tool_results": [{"tool": "...", "status": "...", "summary": "...",
                          "bytes": 0, "truncated": false, "digest": "..."}],
        "files": [{"path": "...", "exists": true, "sha256": "...",
                   "size": 0, "mtime": 0.0, "binary": false}],
        "meta": {"history_window": 40, "history_dropped": 80,
                 "trimmed_ratio": 0.6667, "include_file_bodies": false, ...},
        "resume_plan": {"reusable_done": [...], "next_ready": [...],
                        "blocked_by_missing_files": [...],
                        "needs_confirmation": [...]}
      },
      "loss_report": [
        {"kind": "history_trimmed", "items": [...],
         "reason": "...", "receiver_sees": "...", "resumable_after": "..."},
        ...
      ]
    }

三条硬规矩
----------
1. **摘要不符就拒绝**：``digest`` 覆盖 ``payload`` 的规范化 JSON（键排序 + 紧凑分隔），
   接收端重算后用 ``hmac.compare_digest`` 比对。不一致直接抛
   :class:`DigestMismatch`，绝不「凑合用」。
2. **丢失清单必须显式**：``loss_report`` 是必填键（可以为空数组，但不能缺）。
   大文件正文、二进制、被打断的半截工具输出、超出裁剪窗口的历史，逐条写明
   「没带过去」以及 ``receiver_sees``（接收端会看到什么）。缺该键判 ``loss_report_missing``。
3. **不完整要能说出缺哪段**：``session.history_total == history_kept + trimmed.dropped``
   且 ``len(history) == history_kept``。两者不成立即 ``context_incomplete``，
   并在 ``missing`` 里给出尾部缺几条、对应 1-based 区间。

向前兼容策略（version: int）
---------------------------
  · 接收端只接受 ``MIN_VERSION <= version <= VERSION``；
  · 同版本内**只允许新增可选字段**，接收端忽略未知键、不因此报错（向前兼容）；
  · 删除 / 改名字段语义、改变裁剪规则或摘要口径，都必须升 ``VERSION`` 并提供迁移；
  · ``version > VERSION`` 一律拒绝并提示「请先升级」，不做「尽力解析」——
    上下文语义错位的代价高于跑不动。

零第三方依赖；写盘复用 ``utils.io.save_json``（原子写 + fsync）。四端（Windows /
Linux / macOS / Termux）均只走标准库路径；``render_summary`` 为纯文本、按显示宽度
折行，窄屏与无网络场景可用。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import unicodedata

from ..utils.io import load_json, save_json

#: 包自身的 schema 标识（与 ``checkpoint_bundle.SCHEMA``、传输协议版本是三个维度）。
SCHEMA = "xlly.handoff.context"
VERSION = 1
MIN_VERSION = 1
DIGEST_ALGO = "sha256"

#: 默认只带最近 40 条消息；更早的进丢失清单，不静默丢。
DEFAULT_HISTORY_WINDOW = 40
#: 工具结果摘要的默认字符上限。
DEFAULT_MAX_SUMMARY_CHARS = 400
#: 已完成节点输出超过该长度时不当作可复用（避免「截断后用」导致下游错位）。
DEFAULT_MAX_NODE_OUTPUT = 20000
#: 允许随包携带正文时的单文件上限（默认不带正文）。
DEFAULT_BODY_LIMIT = 64 * 1024

#: 丢失清单允许的类别；接收端对未知类别宽容（向前兼容），但必须是字符串。
LOSS_KINDS = (
    "history_trimmed",
    "file_body",
    "binary_file",
    "file_unreadable",
    "inflight_tool_output",
    "tool_result_truncated",
    "node_output_truncated",
)

#: 各类丢失的默认处置方式（写进 ``resumable_after``）。
_RESUME_AFTER = {
    "history_trimmed": "view_on_origin",
    "file_body": "local_file_required",
    "binary_file": "local_file_required",
    "file_unreadable": "manual_check",
    "inflight_tool_output": "replay_if_readonly_else_confirm",
    "tool_result_truncated": "reopen_on_origin",
    "node_output_truncated": "rerun_node",
}


# ── i18n 取词：新增 key 在 i18n 解冻后再并入，落地前用中文兜底 ──────────

def _has_i18n_key(key: str) -> bool:
    try:
        from .. import i18n as _i18n
        return key in getattr(_i18n, "_MESSAGES", {}) or False
    except Exception:                                        # noqa: BLE001
        return False


def _msg(key: str, fallback: str, **kw) -> str:
    """取 i18n 文案；key 尚未并入 i18n 时退回中文兜底（保持可读）。

    这不是绕开国际化：``i18n_key`` 仍是唯一标识，译文见
    ``2026-11-09/handoff-context/outputs/I18N-KEYS.md``，解冻后原样并入
    ``i18n.py`` / ``i18n_data/*`` 即可自动切换。
    """
    text = None
    if _has_i18n_key(key):
        try:
            from ..i18n import t as _t
            text = _t(key, **kw)
        except Exception:                                    # noqa: BLE001
            text = None
    if text is None or text == key:
        try:
            return str(fallback).format(**kw)
        except (KeyError, IndexError, ValueError):
            return str(fallback)
    return text


# ── 安全取值（项目硬约束：禁止裸 int()/str() 造成连接截断）─────────────

def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def _as_str(value, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _role(msg) -> str:
    return _as_str(_as_dict(msg).get("role")).strip().lower()


# ── 异常：code 直接映射到传输层失败码 ────────────────────────────────

class HandoffContextError(ValueError):
    """交接内容层统一异常；``code`` 是稳定失败码，``notice`` 是用户可读文案。"""

    code = "invalid_context"

    def __init__(self, detail: str = "", *, notice: str = "", code: str = "",
                 missing=None):
        self.detail = _as_str(detail)
        self.code = code or self.code
        self.missing = dict(_as_dict(missing))
        self.notice = notice or _msg(
            "handoff.context.invalid",
            "交接包结构非法：{detail}", detail=self.detail)
        super().__init__(self.detail or self.code)


class SchemaError(HandoffContextError):
    code = "schema_mismatch"


class VersionError(HandoffContextError):
    code = "version_mismatch"


class DigestMismatch(HandoffContextError):
    code = "digest_mismatch"


class IncompleteContext(HandoffContextError):
    code = "context_incomplete"


class LossReportMissing(HandoffContextError):
    code = "loss_report_missing"


# ── 规范化与摘要 ─────────────────────────────────────────────────────

def canonical(payload) -> bytes:
    """规范化 JSON：键排序 + 紧凑分隔 + UTF-8。摘要只覆盖这一串字节。"""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str).encode("utf-8")


def payload_digest(payload) -> str:
    """``payload`` 的 SHA256（十六进制小写）。"""
    return hashlib.sha256(canonical(payload)).hexdigest()


def serialized_size(bundle) -> int:
    """整包（含 digest / loss_report / stats）序列化后的字节数。"""
    return len(canonical(bundle))


# ── 历史裁剪 ─────────────────────────────────────────────────────────

def trim_history(messages, window: int = DEFAULT_HISTORY_WINDOW) -> tuple:
    """保留最近 ``window`` 条消息，且绝不从「孤立的工具结果」开始。

    裁剪规则
    --------
    1. 起始下标 ``start = total - window``；
    2. 若 ``messages[start]`` 是 ``tool`` 角色（它对应的 assistant tool_call
       可能已被裁掉），则继续后移，直到首条不是 ``tool``——宁可少带几条，
       也不让接收端拿到缺失前因的工具结果；
    3. 返回 ``(kept, info)``，``info`` 记录丢弃数量与角色分布，交给丢失清单。

    ``window <= 0`` 表示只带零条（用于极端窄带宽场景），仍然显式记账。
    """
    msgs = [m for m in _as_list(messages) if isinstance(m, dict)]
    total = len(msgs)
    win = max(0, _as_int(window, DEFAULT_HISTORY_WINDOW))
    if total <= win:
        return msgs, {"dropped": 0, "dropped_by_role": {},
                      "first_kept_index": 0, "total": total, "kept": total}
    start = total - win
    while start < total and _role(msgs[start]) == "tool":
        start += 1
    dropped = msgs[:start]
    by_role: dict = {}
    for m in dropped:
        r = _role(m) or "unknown"
        by_role[r] = by_role.get(r, 0) + 1
    kept = msgs[start:]
    info = {
        "dropped": len(dropped),
        "dropped_by_role": by_role,
        "first_kept_index": start,
        "total": total,
        "kept": len(kept),
    }
    return kept, info


# ── 文件指纹 ─────────────────────────────────────────────────────────

def _looks_binary(path: str) -> bool:
    """读首 8KB 判二进制：含 NUL 或 UTF-8 解码失败占比过高即视为二进制。"""
    try:
        with open(path, "rb") as f:
            chunk = f.read(8192)
    except OSError:
        return False
    if not chunk:
        return False
    if b"\x00" in chunk:
        return True
    try:
        chunk.decode("utf-8")
        return False
    except UnicodeDecodeError:
        return chunk.count(b"\xff") + chunk.count(b"\xfe") > len(chunk) // 10


def fingerprint_file(path, *, body_limit: int = DEFAULT_BODY_LIMIT,
                     include_body: bool = False) -> dict:
    """算单个文件的 ``sha256 + size + mtime``；读不到就显式 ``exists=false``。

    正文默认**不**随包走（跨设备交接的正确默认：上下文走、大对象留在原设备）。
    """
    p = _as_str(path)
    out = {"path": p, "exists": False, "sha256": "", "size": 0,
           "mtime": 0.0, "binary": False, "body": None, "error": ""}
    if not p:
        out["error"] = "empty_path"
        return out
    try:
        st = os.stat(p)
    except OSError as exc:
        out["error"] = "%s: %s" % (type(exc).__name__, exc)
        return out
    out["exists"] = True
    out["size"] = _as_int(st.st_size, 0)
    out["mtime"] = round(_as_float(st.st_mtime, 0.0), 3)
    digest = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for block in iter(lambda: f.read(1024 * 256), b""):
                digest.update(block)
    except OSError as exc:
        out["exists"] = False
        out["error"] = "%s: %s" % (type(exc).__name__, exc)
        return out
    out["sha256"] = digest.hexdigest()
    out["binary"] = _looks_binary(p)
    if include_body and not out["binary"] and 0 <= out["size"] <= body_limit:
        try:
            with open(p, "r", encoding="utf-8", errors="strict") as f:
                out["body"] = f.read()
        except (OSError, UnicodeDecodeError):
            out["binary"] = True
    return out


# ── 任务 / 目标归一 ──────────────────────────────────────────────────

REUSABLE_STATES = ("SUCCESS",)
PENDING_STATES = ("PENDING", "RUNNING")


def _levels(nodes: dict) -> dict:
    """最长路径层级（wave）：无依赖为 0；有环按 0 处理，不在这里报错。"""
    memo: dict = {}

    def depth(nid, seen):
        if nid in memo:
            return memo[nid]
        if nid in seen:
            return 0
        deps = [d for d in _as_list(_as_dict(nodes.get(nid)).get("deps"))
                if d in nodes]
        value = 0 if not deps else 1 + max(
            depth(d, seen | {nid}) for d in deps)
        memo[nid] = value
        return value

    for nid in nodes:
        depth(nid, set())
    return memo


def normalize_tasks(tasks) -> dict:
    """把 DAG 快照 / 节点列表归一成可续跑的视图。

    接受两种输入：
      · ``{"nodes": [{id, deps, state, output, files, attempts}, ...]}``；
      · 检查点风格 ``{"dag": {...}, "results": {...}}``（与 ``checkpoint_bundle`` 对齐）。
    """
    data = _as_dict(tasks)
    raw_nodes = []
    if isinstance(data.get("nodes"), list):
        for item in data["nodes"]:
            node = _as_dict(item)
            nid = _as_str(node.get("id"))
            if not nid:
                continue
            raw_nodes.append({
                "id": nid,
                "deps": [_as_str(x) for x in _as_list(node.get("deps"))],
                "state": _as_str(node.get("state") or "PENDING").upper(),
                "output": _as_str(node.get("output")),
                "error": None if node.get("error") in (None, "") else
                _as_str(node.get("error")),
                "attempts": _as_int(node.get("attempts"), 0),
                "started_at": _as_float(node.get("started_at"), 0.0),
                "ended_at": _as_float(node.get("ended_at"), 0.0),
                "files": [_as_str(x) for x in _as_list(node.get("files"))],
            })
    else:
        dag = _as_dict(data.get("dag"))
        results = _as_dict(data.get("results"))
        if not results:                          # 检查点快照把结果放在 cursor.results
            results = _as_dict(_as_dict(data.get("cursor")).get("results"))
        for nid, meta in dag.items():
            row = _as_dict(results.get(nid))
            raw_nodes.append({
                "id": _as_str(nid),
                "deps": [_as_str(x) for x in _as_list(_as_dict(meta).get("deps"))],
                "state": _as_str(row.get("state") or "PENDING").upper(),
                "output": _as_str(row.get("output")),
                "error": None if row.get("error") in (None, "") else
                _as_str(row.get("error")),
                "attempts": _as_int(row.get("attempts"), 0),
                "started_at": _as_float(row.get("started_at"), 0.0),
                "ended_at": _as_float(row.get("ended_at"), 0.0),
                "files": [_as_str(x) for x in _as_list(
                    _as_dict(meta).get("files")
                    or _as_dict(meta).get("touches"))],
            })

    by_id = {n["id"]: n for n in raw_nodes}
    levels = _levels(by_id)
    for node in raw_nodes:
        node["position"] = "wave %d" % (levels.get(node["id"], 0) + 1)

    done = [n["id"] for n in raw_nodes if n["state"] in REUSABLE_STATES]
    pending = [n["id"] for n in raw_nodes if n["state"] in PENDING_STATES]
    next_ready = [
        n["id"] for n in raw_nodes
        if n["state"] == "PENDING"
        and all(_as_dict(by_id.get(d)).get("state") in REUSABLE_STATES
                for d in n["deps"])
    ]
    return {
        "graph_id": _as_str(data.get("graph_id")),
        "nodes": raw_nodes,
        "done": done,
        "pending": pending,
        "next_ready": next_ready,
    }


def _summarize_tool_results(items, max_chars: int) -> tuple:
    """工具结果只带摘要；被截断的显式记账（返回 ``(rows, truncated_tools)``）。"""
    rows, cut = [], []
    for item in _as_list(items):
        data = _as_dict(item)
        tool = _as_str(data.get("tool") or data.get("name") or "unknown")
        status = _as_str(data.get("status") or "unknown")
        content = _as_str(data.get("output") if data.get("output") is not None
                          else data.get("content"))
        raw = content.encode("utf-8")
        truncated = len(content) > max_chars
        summary = content[:max_chars] + ("…" if truncated else "")
        rows.append({
            "tool": tool,
            "status": status,
            "summary": summary,
            "bytes": len(raw),
            "truncated": truncated,
            "digest": hashlib.sha256(raw).hexdigest(),
        })
        if truncated:
            cut.append(tool)
    return rows, cut


def _loss(kind: str, items, reason: str, receiver_sees: str) -> dict:
    return {
        "kind": kind,
        "items": [_as_str(x) for x in _as_list(items)],
        "reason": reason,
        "receiver_sees": receiver_sees,
        "resumable_after": _RESUME_AFTER.get(kind, "manual_check"),
    }


# ── 建构 ─────────────────────────────────────────────────────────────

def _resolve_limits(history_window, max_summary_chars, max_node_output) -> dict:
    """把三个上限参数归一成非负整数（口径与旧 ``build`` 内联实现一致）。"""
    window = max(0, _as_int(
        DEFAULT_HISTORY_WINDOW if history_window is None else history_window,
        DEFAULT_HISTORY_WINDOW))
    summary_chars = max(0, _as_int(
        DEFAULT_MAX_SUMMARY_CHARS if max_summary_chars is None
        else max_summary_chars, DEFAULT_MAX_SUMMARY_CHARS))
    node_cap = max(1, _as_int(
        DEFAULT_MAX_NODE_OUTPUT if max_node_output is None
        else max_node_output, DEFAULT_MAX_NODE_OUTPUT))
    return {"window": window, "summary_chars": summary_chars,
            "node_cap": node_cap}


def _collect_history(messages, window: int) -> tuple:
    """裁剪会话历史，并显式记账被裁掉的那一段。"""
    kept, trim = trim_history(messages, window)
    loss = []
    if trim["dropped"] > 0:
        loss.append(_loss(
            "history_trimmed",
            ["messages[0:%d]" % trim["first_kept_index"]],
            "超出裁剪窗口（窗口 %d 条，共 %d 条），更早的 %d 条未携带"
            % (window, trim["total"], trim["dropped"]),
            _msg("handoff.context.loss.history_trimmed",
                 "接收端只看到最近 {kept} 条消息（共 {total} 条），更早的 "
                 "{dropped} 条不可见；需要时请在原设备查看历史。",
                 kept=trim["kept"], total=trim["total"],
                 dropped=trim["dropped"])))
    return kept, trim, loss


def _collect_files(files, include_file_bodies: bool,
                   body_limit: int) -> tuple:
    """收集文件指纹；正文默认不带，并逐条登记丢失原因。"""
    file_rows, file_index, loss = [], {}, []
    for item in _as_list(files):
        if isinstance(item, dict):
            row = dict(item)
            row.setdefault("path", _as_str(row.get("path")))
            row.setdefault("exists", bool(row.get("sha256")))
        else:
            row = fingerprint_file(item, body_limit=body_limit,
                                   include_body=include_file_bodies)
        file_rows.append(row)
        file_index[_as_str(row.get("path"))] = row
        path = _as_str(row.get("path"))
        if not row.get("exists"):
            loss.append(_loss(
                "file_unreadable", [path],
                "无法读取文件指纹：%s" % (_as_str(row.get("error")) or "unknown"),
                _msg("handoff.context.loss.file_unreadable",
                     "文件 {path} 无法读取指纹（{err}），接收端会看到 "
                     "exists=false，不能据此判断内容是否一致。",
                     path=path, err=_as_str(row.get("error")) or "unknown")))
            continue
        if row.get("binary"):
            loss.append(_loss(
                "binary_file", [path],
                "二进制文件只携带指纹，不携带正文",
                _msg("handoff.context.loss.binary_file",
                     "二进制文件只带指纹，不带正文；接收端无法渲染或执行其内容。")))
        elif row.get("body") is None:
            loss.append(_loss(
                "file_body", [path],
                "正文未携带（默认策略：上下文走、大对象留在原设备）",
                _msg("handoff.context.loss.file_body",
                     "接收端只有文件指纹（sha256/大小/mtime），读不到正文；"
                     "续跑前需在新设备本地准备同名文件，否则相关步骤会显式报缺文件。")))
    return file_rows, file_index, loss


def _collect_tool_results(tool_results, summary_chars: int) -> tuple:
    """工具结果只带摘要；超限的显式记账。"""
    tool_rows, cut_tools = _summarize_tool_results(tool_results, summary_chars)
    loss = []
    if cut_tools:
        loss.append(_loss(
            "tool_result_truncated", cut_tools,
            "工具结果超过摘要上限 %d 字，只携带前缀" % summary_chars,
            _msg("handoff.context.loss.tool_result_truncated",
                 "以下工具结果超过 {limit} 字，只带摘要：{tools}；"
                 "接收端知道结果被截断，不会当成完整结果。",
                 limit=summary_chars, tools=", ".join(cut_tools))))
    return tool_rows, loss


def _collect_inflight(inflight) -> tuple:
    """被打断的半截工具输出：只登记，永不进包。"""
    inflight_rows, loss = [], []
    for item in _as_list(inflight):
        data = _as_dict(item)
        tool = _as_str(data.get("tool") or data.get("name") or "unknown")
        size = _as_int(data.get("bytes"), 0)
        inflight_rows.append({"tool": tool, "bytes": size,
                              "state": "interrupted"})
        loss.append(_loss(
            "inflight_tool_output", [tool],
            "工具执行到一半被中断，半截输出（约 %d 字节）不作为结果携带" % size,
            _msg("handoff.context.loss.inflight_tool_output",
                 "工具 {tool} 执行到一半被中断，半截输出不携带；接收端会把它"
                 "标为 interrupted，按副作用等级重放或等待人工确认。",
                 tool=tool)))
    return inflight_rows, loss


def _cap_node_outputs(task_view: dict, node_cap: int) -> tuple:
    """已完成节点输出过长时不当作可复用：截断 + 记账，避免下游错位。"""
    reusable, rerun, loss = [], [], []
    for node in task_view["nodes"]:
        if node["state"] not in REUSABLE_STATES:
            continue
        if len(node["output"]) > node_cap:
            kept_output = node["output"][:node_cap]
            node["output"] = kept_output
            node["reusable"] = False
            rerun.append(node["id"])
            loss.append(_loss(
                "node_output_truncated", [node["id"]],
                "已完成节点输出超过 %d 字，只带前缀，判定为需重跑" % node_cap,
                _msg("handoff.context.loss.node_output_truncated",
                     "已完成节点 {node} 的输出超过上限，只带前 {kept} 字，"
                     "因此该节点不会被当作可直接复用，接收端会重跑。",
                     node=node["id"], kept=node_cap)))
        else:
            node["reusable"] = True
            reusable.append(node["id"])
    return reusable, rerun, loss


def _collect_blocked(task_view: dict, file_index: dict) -> list:
    """缺文件阻塞：待跑节点显式声明的 files 在指纹里不存在。"""
    blocked = []
    for node in task_view["nodes"]:
        if node["state"] not in PENDING_STATES or not node["files"]:
            continue
        missing = [p for p in node["files"]
                   if not _as_dict(file_index.get(p)).get("exists")]
        if missing:
            blocked.append({"node": node["id"], "files": missing})
    return blocked


def _build_resume_plan(task_view: dict, reusable: list, rerun: list,
                       blocked: list, inflight_rows: list) -> dict:
    return {
        "reusable_done": reusable,
        "needs_rerun": rerun,
        "next_ready": [n for n in task_view["next_ready"] if n in reusable
                       or n not in task_view["done"]],
        "blocked_by_missing_files": blocked,
        "needs_confirmation": [r["tool"] for r in inflight_rows],
        "can_continue_immediately": bool(task_view["next_ready"]) and not blocked,
    }


def _build_goal_view(goal, task_view: dict) -> dict:
    """没给 goal 就返回空；给了就按任务进度补一个最小视图，不伪造语义。"""
    goal_view = dict(_as_dict(goal))
    if goal_view:
        progress = _as_dict(goal_view.get("progress"))
        done_n = _as_int(progress.get("done"),
                         len(task_view["done"]))
        total_n = _as_int(progress.get("total"),
                          len(task_view["nodes"]))
        goal_view["progress"] = {
            "done": done_n,
            "total": total_n,
            "percent": round(done_n * 100.0 / total_n, 2) if total_n else 0.0,
        }
        goal_view.setdefault("id", _as_str(goal_view.get("id")))
        goal_view.setdefault("objective", _as_str(goal_view.get("objective")))
        goal_view.setdefault("state", _as_str(goal_view.get("state")))
    return goal_view


def _assemble_payload(*, kept, trim, goal_view, task_view, tool_rows, file_rows,
                      inflight_rows, resume_plan, labels, config, window,
                      summary_chars, node_cap, include_file_bodies,
                      body_limit) -> dict:
    total_msgs = trim["total"]
    payload = {
        "session": {
            "history": kept,
            "history_total": total_msgs,
            "history_kept": len(kept),
            "trimmed": trim,
        },
        "goal": goal_view,
        "tasks": task_view,
        "tool_results": tool_rows,
        "files": file_rows,
        "inflight": inflight_rows,
        "resume_plan": resume_plan,
        "labels": dict(_as_dict(labels)),
        "config": dict(_as_dict(config)),
        "meta": {
            "history_window": window,
            "history_total": total_msgs,
            "history_kept": len(kept),
            "history_dropped": trim["dropped"],
            "history_bytes": len(canonical(kept)),
            "trimmed_ratio": round(trim["dropped"] / total_msgs, 4)
            if total_msgs else 0.0,
            "max_summary_chars": summary_chars,
            "max_node_output": node_cap,
            "include_file_bodies": bool(include_file_bodies),
            "body_limit": max(0, _as_int(body_limit, DEFAULT_BODY_LIMIT)),
            "file_count": len(file_rows),
            "tool_result_count": len(tool_rows),
            "inflight_count": len(inflight_rows),
            "payload_bytes": 0,
        },
    }
    # payload_bytes 是自描述字段：迭代两次让数字与最终序列化长度稳定一致。
    for _ in range(2):
        payload["meta"]["payload_bytes"] = len(canonical(payload))
    return payload


def _assemble_bundle(*, payload, loss, kept, trim, file_rows, now, origin,
                     session_id) -> dict:
    bundle = {
        "schema": SCHEMA,
        "version": VERSION,
        "created_at": round(_as_float(
            now if now is not None else time.time(), time.time()), 3),
        "origin": _as_str(origin),
        "session_id": _as_str(session_id),
        "digest": {"algo": DIGEST_ALGO,
                   "value": payload_digest(payload),
                   "covers": "payload"},
        "payload": payload,
        "loss_report": loss,
    }
    # stats 不进摘要（纯统计，被改也不影响上下文正确性）。
    bundle["stats"] = {
        "payload_bytes": payload["meta"]["payload_bytes"],
        "bundle_bytes": len(canonical(bundle)),
        "history_kept": len(kept),
        "history_total": trim["total"],
        "trimmed_ratio": payload["meta"]["trimmed_ratio"],
        "loss_count": len(loss),
        "files_without_body": sum(
            1 for r in file_rows if r.get("body") is None),
    }
    return bundle


def build(*, session_id: str, messages=(), goal=None, tasks=None,
          tool_results=(), files=(), inflight=(), history_window=None,
          max_summary_chars=None, max_node_output=None, include_file_bodies=False,
          body_limit=DEFAULT_BODY_LIMIT, origin: str = "", labels=None,
          config=None, now=None) -> dict:
    """生成一份可交接的 context bundle（纯 JSON）。

    ``files`` 可传路径字符串或已算好的指纹字典；``inflight`` 是「执行到一半」
    的工具列表 ``[{tool, bytes, reason?}]``——它们的半截输出**永不**进包。
    """
    limits = _resolve_limits(history_window, max_summary_chars, max_node_output)
    window = limits["window"]
    summary_chars = limits["summary_chars"]
    node_cap = limits["node_cap"]

    kept, trim, loss = _collect_history(messages, window)

    file_rows, file_index, file_loss = _collect_files(
        files, include_file_bodies, body_limit)
    loss.extend(file_loss)

    tool_rows, tool_loss = _collect_tool_results(tool_results, summary_chars)
    loss.extend(tool_loss)

    inflight_rows, inflight_loss = _collect_inflight(inflight)
    loss.extend(inflight_loss)

    task_view = normalize_tasks(tasks)
    reusable, rerun, node_loss = _cap_node_outputs(task_view, node_cap)
    loss.extend(node_loss)

    blocked = _collect_blocked(task_view, file_index)
    resume_plan = _build_resume_plan(task_view, reusable, rerun, blocked,
                                     inflight_rows)

    goal_view = _build_goal_view(goal, task_view)

    payload = _assemble_payload(
        kept=kept, trim=trim, goal_view=goal_view, task_view=task_view,
        tool_rows=tool_rows, file_rows=file_rows, inflight_rows=inflight_rows,
        resume_plan=resume_plan, labels=labels, config=config, window=window,
        summary_chars=summary_chars, node_cap=node_cap,
        include_file_bodies=include_file_bodies, body_limit=body_limit)

    return _assemble_bundle(payload=payload, loss=loss, kept=kept, trim=trim,
                            file_rows=file_rows, now=now, origin=origin,
                            session_id=session_id)


# ── 校验 ─────────────────────────────────────────────────────────────

def _missing_segment(hist_total: int, dropped: int, got: int) -> dict:
    """算出「缺哪段」：按 1-based 尾部区间描述。"""
    expected = max(0, hist_total - dropped)
    if got < expected:
        return {"side": "tail", "count": expected - got,
                "from": got + 1, "to": expected,
                "expected_kept": expected, "got": got}
    if got > expected:
        return {"side": "extra", "count": got - expected,
                "from": expected + 1, "to": got,
                "expected_kept": expected, "got": got}
    return {}


def verify(bundle) -> dict:
    """硬校验；任一不成立即抛 :class:`HandoffContextError` 子类。

    顺序：结构 → schema → 版本 → 摘要 → 完整性 → 丢失清单。
    摘要先于完整性：先把「内容被改过」与「内容本来就不全」分开报。
    """
    if not isinstance(bundle, dict):
        raise HandoffContextError("bundle 不是对象", notice=_msg(
            "handoff.context.invalid", "交接包结构非法：{detail}",
            detail="bundle 不是对象"))
    got_schema = _as_str(bundle.get("schema"))
    if got_schema != SCHEMA:
        raise SchemaError(
            "schema=%r" % got_schema,
            notice=_msg("handoff.context.schema_mismatch",
                        "交接包 schema 不匹配：{got}（期望 {expect}）。",
                        got=got_schema, expect=SCHEMA))

    ver = bundle.get("version")
    if not isinstance(ver, int) or isinstance(ver, bool) or ver < MIN_VERSION:
        raise VersionError("version=%r" % (ver,), notice=_msg(
            "handoff.context.version_too_old",
            "交接包版本 {got} 低于最低支持版本 {min}，无法解析。",
            got=ver, min=MIN_VERSION))
    if ver > VERSION:
        raise VersionError("version=%r > %r" % (ver, VERSION), notice=_msg(
            "handoff.context.version_too_new",
            "交接包版本 {got} 高于本机支持的 {supported}，请先升级再接收。",
            got=ver, supported=VERSION))

    digest = _as_dict(bundle.get("digest"))
    algo = _as_str(digest.get("algo"))
    declared = _as_str(digest.get("value")).strip().lower()
    if algo != DIGEST_ALGO or not declared:
        raise DigestMismatch("digest 缺失或算法不支持：%r" % algo, notice=_msg(
            "handoff.context.digest_mismatch",
            "bundle 摘要缺失或算法不支持（{algo}），已拒绝接收。", algo=algo))
    payload = bundle.get("payload")
    if not isinstance(payload, dict):
        raise HandoffContextError("payload 不是对象", notice=_msg(
            "handoff.context.invalid", "交接包结构非法：{detail}",
            detail="payload 不是对象"))
    computed = payload_digest(payload)
    if not hmac.compare_digest(declared, computed):
        raise DigestMismatch(
            "declared=%s computed=%s" % (declared[:16], computed[:16]),
            notice=_msg("handoff.context.digest_mismatch",
                        "bundle 摘要不符：声明 {declared} ≠ 重算 {computed}；"
                        "内容可能被截断或被篡改，已拒绝接收。",
                        declared=declared[:16], computed=computed[:16]))

    loss = bundle.get("loss_report")
    if not isinstance(loss, list):
        raise LossReportMissing("loss_report=%r" % type(loss).__name__,
                                notice=_msg(
                                    "handoff.context.loss_report_missing",
                                    "交接包缺少丢失清单（loss_report）："
                                    "禁止静默截断，已拒绝接收。"))
    for item in loss:
        row = _as_dict(item)
        if not _as_str(row.get("kind")):
            raise LossReportMissing("loss 条目缺 kind",
                                    notice=_msg(
                                        "handoff.context.loss_report_missing",
                                        "交接包缺少丢失清单（loss_report）："
                                        "禁止静默截断，已拒绝接收。"))
        if not _as_str(row.get("receiver_sees")):
            raise LossReportMissing(
                "loss 条目缺 receiver_sees（kind=%s）" % row.get("kind"),
                notice=_msg(
                    "handoff.context.loss_report_missing",
                    "丢失清单条目缺少「接收端会看到什么」（kind={kind}），"
                    "视为未说明，已拒绝接收。", kind=row.get("kind")))

    session = _as_dict(payload.get("session"))
    history = session.get("history")
    if not isinstance(history, list):
        raise HandoffContextError("payload.session.history 不是数组", notice=_msg(
            "handoff.context.invalid", "交接包结构非法：{detail}",
            detail="payload.session.history 不是数组"))
    hist_total = _as_int(session.get("history_total"), len(history))
    hist_kept = _as_int(session.get("history_kept"), len(history))
    dropped = _as_int(_as_dict(session.get("trimmed")).get("dropped"), 0)
    missing = _missing_segment(hist_total, dropped, len(history))
    inconsistent = (len(history) != hist_kept
                    or hist_kept + dropped != hist_total)
    if inconsistent:
        if not missing:
            missing = {"side": "bookkeeping", "count": abs(
                hist_kept + dropped - hist_total), "expected_kept": hist_kept,
                "got": len(history)}
        seg = _segment_text(missing)
        raise IncompleteContext(
            "history_total=%d kept=%d dropped=%d actual=%d"
            % (hist_total, hist_kept, dropped, len(history)),
            missing=missing,
            notice=_msg("handoff.context.incomplete",
                        "上下文不完整：缺少{segment}（应保留 {expected} 条，"
                        "实收 {got} 条）。为避免拿残缺上下文硬跑，已拒绝接收。",
                        segment=seg, expected=missing.get("expected_kept", "?"),
                        got=missing.get("got", "?")))

    return {
        "ok": True,
        "session_id": _as_str(bundle.get("session_id")),
        "version": ver,
        "digest": computed,
        "loss_count": len(loss),
        "history_kept": len(history),
        "history_total": hist_total,
    }


def _segment_text(missing: dict) -> str:
    side = _as_str(_as_dict(missing).get("side"))
    if side == "tail":
        return "尾部第 %s–%s 条（共 %s 条）" % (
            missing.get("from"), missing.get("to"), missing.get("count"))
    if side == "extra":
        return "记录外的第 %s–%s 条（多出 %s 条）" % (
            missing.get("from"), missing.get("to"), missing.get("count"))
    return "核对项（count=%s）" % _as_dict(missing).get("count", "?")


def verify_result(bundle) -> dict:
    """非抛异常版本：给传输层直接回包用。"""
    try:
        info = verify(bundle)
    except HandoffContextError as exc:
        return {"ok": False, "code": exc.code, "detail": exc.detail,
                "notice": exc.notice, "missing": dict(_as_dict(exc.missing))}
    out = {"ok": True, "code": "ok"}
    out.update(info)
    return out


# ── 落盘 / 读取 ──────────────────────────────────────────────────────

def _safe_name(text: str) -> str:
    keep = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in _as_str(text))
    return (keep or "session")[:120]


def save(bundle: dict, path: str) -> str:
    """校验后原子落盘；校验不过 / 写失败都显式抛，绝不假装成功。"""
    verify(bundle)
    ok, why = save_json(_as_str(path), bundle)
    if not ok:
        raise HandoffContextError("交接包写入失败：%s" % why, notice=_msg(
            "handoff.context.invalid", "交接包结构非法：{detail}",
            detail="写入失败：%s" % why))
    return _as_str(path)


def load(path: str) -> dict:
    """读取并硬校验；损坏 / 不完整 / 摘要不符都显式抛。"""
    data = load_json(_as_str(path), default=None)
    if not isinstance(data, dict):
        raise HandoffContextError(
            "交接包不存在或不是对象：%s" % path,
            notice=_msg("handoff.context.invalid", "交接包结构非法：{detail}",
                        detail="不存在或不是对象"))
    verify(data)
    return data


def accept(bundle: dict, root: str) -> dict:
    """接收端落盘：``<root>/handoff-context/<session>.json``，返回元信息。"""
    info = verify(bundle)
    inbox = os.path.join(_as_str(root), "handoff-context")
    os.makedirs(inbox, exist_ok=True)
    path = os.path.join(inbox, "%s.json" % _safe_name(info["session_id"]))
    save(bundle, path)
    return {
        "session_id": info["session_id"],
        "path": path,
        "data_root": _as_str(root),
        "bytes": os.path.getsize(path),
        "digest": info["digest"],
        "loss_count": info["loss_count"],
    }


# ── 续跑输入 ─────────────────────────────────────────────────────────

def resume_results(bundle: dict) -> list:
    """把 bundle 里「可复用」的已完成节点还原成 ``TaskResult`` 列表。

    直接喂给 ``TaskGraph.run(resume_from=...)``；不可复用节点（输出被截断 /
    有缺文件阻塞）不会出现在结果里，由 DAG 重新执行。
    """
    verify(bundle)
    from . import task_graph as TG
    tasks = _as_dict(_as_dict(bundle.get("payload")).get("tasks"))
    blocked_nodes = {row.get("node") for row in _as_list(
        _as_dict(_as_dict(bundle.get("payload")).get("resume_plan"))
        .get("blocked_by_missing_files"))}
    out = []
    for node in _as_list(tasks.get("nodes")):
        row = _as_dict(node)
        if _as_str(row.get("state")).upper() not in REUSABLE_STATES:
            continue
        if row.get("reusable") is False:
            continue
        if _as_str(row.get("id")) in blocked_nodes:
            continue
        out.append(TG.TaskResult(
            task_id=_as_str(row.get("id")),
            state=TG.TaskState.SUCCESS,
            output=_as_str(row.get("output")),
            error=None,
            attempts=_as_int(row.get("attempts"), 0),
            started_at=_as_float(row.get("started_at"), 0.0),
            ended_at=_as_float(row.get("ended_at"), 0.0),
        ))
    return out


def session_of(bundle: dict) -> dict:
    """取裁剪后的会话历史视图（不改包）。"""
    return dict(_as_dict(_as_dict(_as_dict(bundle).get("payload"))
                         .get("session")))


def loss_of(bundle: dict) -> list:
    """取丢失清单；缺失返回空数组（校验阶段已拒收，不在这里伪造）。"""
    return [x for x in _as_list(_as_dict(bundle).get("loss_report"))
            if isinstance(x, dict)]


def summary(bundle: dict) -> dict:
    """对账用的缩略信息（不触发校验，便于展示半成品原因）。"""
    payload = _as_dict(_as_dict(bundle).get("payload"))
    tasks = _as_dict(payload.get("tasks"))
    plan = _as_dict(payload.get("resume_plan"))
    return {
        "session_id": _as_str(_as_dict(bundle).get("session_id")),
        "version": _as_int(_as_dict(bundle).get("version"), 0),
        "history_kept": _as_int(_as_dict(payload.get("session"))
                                .get("history_kept"), 0),
        "history_total": _as_int(_as_dict(payload.get("session"))
                                 .get("history_total"), 0),
        "done_nodes": len(_as_list(tasks.get("done"))),
        "pending_nodes": len(_as_list(tasks.get("pending"))),
        "next_ready": len(_as_list(plan.get("next_ready"))),
        "loss_count": len(loss_of(bundle)),
        "blocked": len(_as_list(plan.get("blocked_by_missing_files"))),
        "bundle_bytes": _as_int(_as_dict(_as_dict(bundle).get("stats"))
                                .get("bundle_bytes"), serialized_size(bundle)),
    }


# ── 窄屏纯文本渲染（Termux / 无网络）─────────────────────────────────

def display_width(text: str) -> int:
    """近似终端显示宽度：CJK 全角记 2，其余记 1。"""
    width = 0
    for ch in _as_str(text):
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def wrap_text(text: str, width: int = 80) -> list:
    """按显示宽度折行（不拆 ASCII 单词以外的东西；纯终端友好）。"""
    limit = max(1, _as_int(width, 80))
    lines, current, cur_w = [], "", 0
    for ch in _as_str(text):
        w = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if ch == "\n":
            lines.append(current)
            current, cur_w = "", 0
            continue
        if cur_w + w > limit and current:
            lines.append(current)
            current, cur_w = "", 0
        current += ch
        cur_w += w
    lines.append(current)
    return lines


def render_summary(bundle: dict, width: int = 80) -> list:
    """把摘要渲染成窄屏可用的文本行列表（纯函数，无副作用、无网络）。"""
    info = summary(bundle)
    total = info["history_total"] or 0
    ratio = (info["history_kept"] * 100.0 / total) if total else 100.0
    parts = [
        _msg("handoff.context.summary.title",
             "交接包摘要（{schema} v{version}）",
             schema=SCHEMA, version=info["version"]),
        _msg("handoff.context.summary.session",
             "会话：{sid} · 消息 {kept}/{total}（保留 {pct:.1f}%）",
             sid=info["session_id"] or "-", kept=info["history_kept"],
             total=total, pct=ratio),
        _msg("handoff.context.summary.bytes",
             "体积：完整包 {bundle} 字节", bundle=info["bundle_bytes"]),
        _msg("handoff.context.summary.tasks",
             "任务：完成 {done} · 待跑 {pending} · 可续 {ready}",
             done=info["done_nodes"], pending=info["pending_nodes"],
             ready=info["next_ready"]),
        _msg("handoff.context.summary.loss",
             "丢失清单：{n} 项（逐条说明接收端会看到什么）",
             n=info["loss_count"]),
        _msg("handoff.context.summary.blocked",
             "因缺文件阻塞：{n} 个节点", n=info["blocked"]),
    ]
    lines = []
    for part in parts:
        lines.extend(wrap_text(part, width))
    return lines
