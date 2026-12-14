# -*- coding: utf-8 -*-
"""断点续跑 / 跨设备交接检查点（DAG 快照 + 上下文 + 游标）。

与本目录 ``checkpoint_bundle.py`` 的分工
----------------------------------------
``checkpoint_bundle`` 面向「整段会话迁移」：把 SessionSnapshot 扩成可移植包，
重点是消息序列、工具台账与「哪些东西迁移不过去」的边界声明。
本模块面向「同一张 DAG 的断点续跑」：只关心每个节点跑到哪、试过几次，
并给出**停机后该怎么续**的判定（三档语义）。两者都是纯 JSON、可跨设备，
但字段与判定口径不同，不要互相替代。

两个正交轴（:func:`report` / :func:`resume_plan` 同时给出，不再用单个 ``complete``）
----------------------------------------------------------------------------------
``integrity``：``intact`` / ``interrupted``。只回答「检查点有没有在某个节点
跑到一半时被切断」——只有 ``running`` 会让它变成 ``interrupted``；``failed`` /
``cancelled`` 属于「已经彻底结束、只是结果不好」，完整性上仍是 ``intact``。
``outcome``：``all_success`` / ``has_failure`` / ``has_skipped``。只回答「已结束
的节点成没成」——``failed`` / ``cancelled`` → ``has_failure``（优先级最高），
否则有 ``skipped`` → ``has_skipped``，否则 ``all_success``（``pending`` 尚未结束，
不参与该轴）。两个轴各答一件事，禁止再用一个布尔把「有没有被切断」和
「结果好不好」揉在一起。

轴是有损的判读：3 个 ``failed`` + 1 个 ``skipped`` 只会得到 ``has_failure``，
``skipped`` 在轴上消失。因此 :func:`report` 与 :func:`resume_plan` 同时给出
``counts``（``pending/running/success/failed/skipped/cancelled`` 六态全给）。
**轴用于判读，计数用于统计，两者不可互相替代。**

三档恢复语义（判定见 :func:`resume_plan`）
------------------------------------------
1. 完整性完好且没有需要重跑的节点 → ``stage="restore"``，直接复原报告，不重跑；
2. 部分完成 → ``stage="partial"``，只重跑未完成节点
   （``pending`` / ``failed`` / ``cancelled``）；``skipped`` 是「被上游阻断而
   跳过」，要不要重跑**必须由调用方显式传** ``rerun_skipped``，本模块不设默认值：
   检查点里有 skipped 节点而调用方没表态时直接报错，避免默默替用户做决定；
3. 存在 ``running`` 中间态 → ``stage="interrupted"``：这些节点在断电/被杀时
   可能已经产生了副作用，默认重跑，并在 ``double_run_risk`` 与 ``warnings``
   里显式标注「该节点可能已执行两次」，绝不假装没跑过。

``(integrity, outcome) → stage`` 全表（2×3，六行）
--------------------------------------------------
=================  ===============  ==========================================
integrity          outcome          stage
=================  ===============  ==========================================
intact             all_success      restore
intact             has_failure      partial
intact             has_skipped      restore（``rerun_skipped=False``）/
                                    partial（``rerun_skipped=True``）
interrupted        all_success      interrupted
interrupted        has_failure      interrupted
interrupted        has_skipped      interrupted
=================  ===============  ==========================================

``interrupted`` 只由 ``running`` 决定，与结果轴无关，所以后三行 stage 恒为
``interrupted``。表的 ``intact`` 行按「无 ``pending`` 残留」的终态检查点给出；
若仍留着 ``pending``，``outcome`` 依旧是 ``all_success``，但 ``stage`` 是
``partial``——``pending`` 不参与结果轴，这是两轴与 stage 三者的已知边界。

失败即拒绝（fail-closed）
-------------------------
``load`` 只接受完整合法的检查点：schema/版本不符、必填字段缺失、文件被截断、
JSON 损坏、编码错误，一律抛 :class:`CheckpointError` 并说明原因。
**不存在「能读多少读多少」的部分加载**——那会造出一个看起来正常、
实际状态错乱的会话，比直接失败危险得多。

不可序列化即失败
----------------
上下文 / 游标 / 节点输出只接受纯 JSON 类型：**不传 ``default=str``**，不做静默
降级。碰到句柄、Mock、生成器、环引用等，直接抛 :class:`CheckpointError` 并
**点名键路径**（例如 ``context.tool_results[2].handle``）。静默把对象转成字符串
会造出「看起来正常、实际已损坏」的上下文，续跑后行为莫名不对，比直接失败更难查。

写入原子性与并发
----------------
``save`` 复用项目唯一的原子写出口 ``utils.io.save_json``（同目录临时文件 →
flush → fsync → ``os.replace``），失败显式抛错。断电只会留下旧文件或完整新文件，
不会出现半份 JSON。

``save`` **不加锁**：两个写者各自写临时文件再 ``os.replace``，语义是
**最后写入者胜**。较早的检查点会被静默覆盖，本模块不保留历史版本；需要历史
版本的调用方必须自己按版本命名文件，或由上层串行化写入。

读者持句柄时的平台差异（2026-11-10 Windows 实测）
--------------------------------------------------
POSIX 上 ``os.replace`` 可以跨过已打开的读者，读者继续读旧文件、新读者读新文件。
**Windows 不成立**：目标文件被另一个句柄打开时，``os.replace`` 抛
``PermissionError [WinError 5]``（实测命令：``python -`` 内联脚本，先
``open(path, "rb")`` 再 ``os.replace(tmp, path)``，输出
``TYPE=PermissionError WINERROR=5``）。因此 ``save`` 对「文件被占用」类失败做
**3 次 × 20ms 退避重试**；仍失败则抛 :class:`CheckpointError`，消息点名路径与
「文件被占用」，**不把 ``PermissionError`` 裸抛**给续跑逻辑。失败时旧文件保持
完整，临时文件被清理。

跨设备
------
``origin`` 记录生成方的 ``hostname`` / ``device_kind``，仅用于对账展示；
``is_foreign`` 只回答「是不是另一台设备导出的」，**从不**据此拒绝加载：
设备标识不同不是不兼容。

零第三方依赖；不判断 ``os.name`` / ``platform.system``（设备类型走
``config_presets.device_kind``）。
"""
from __future__ import annotations

import json
import math
import os
import socket
import time

from ..utils.io import save_json

#: 检查点自身的 schema 标识与版本；字段语义变化才升版本。
SCHEMA = "xlly.dag.checkpoint"
VERSION = 1

#: 节点状态词表与 ``core/types.TaskState`` 一一对应（小写落盘）。
NODE_STATES = ("pending", "running", "success", "failed", "skipped",
               "cancelled")
#: 节点终态：不会再自行向前推进。
TERMINAL_STATES = ("success", "failed", "skipped", "cancelled")
#: 续跑时需要重新执行的「未完成」态（含中断时仍在跑的 running）；
#: skipped 是「被上游阻断而跳过」，单独按显式配置处理。
UNFINISHED_STATES = ("pending", "running", "failed", "cancelled")

#: 必填顶层字段；缺任何一项都拒绝加载（不做部分加载）。
REQUIRED_KEYS = ("schema", "version", "session_id", "created_at", "origin",
                 "nodes", "context", "cursor")

#: Windows 上目标被读者持有句柄时 os.replace 会 PermissionError；
#: 有限重试后再失败才转成 CheckpointError。
SAVE_RETRY_ATTEMPTS = 3
SAVE_RETRY_BACKOFF_S = 0.02

#: 「目标被占用」类失败的识别词。Windows 共享冲突是 WinError 5（拒绝访问）
#: 或 WinError 32（另一个程序正在使用此文件）；少数平台 rename 报 EBUSY。
#: 命中才重试，其余写入错误（磁盘满、只读文件系统等）立即失败。
_BUSY_MARKERS = ("WinError 5", "WinError 32", "EBUSY", "PermissionError",
                 "拒绝访问", "另一个程序", "being used by another process")


class CheckpointError(ValueError):
    """检查点不合法、损坏或写入失败；调用方必须按失败处理。"""


def _tr(key: str, fallback: str, **kw) -> str:
    """i18n 取词；缺 key 时退回英文兜底（与 ``core/task_graph.py`` 同口径）。"""
    try:
        from ..i18n import t as _t
        text = _t(key, **kw)
        if text != key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return fallback.format(**kw)
    except (KeyError, IndexError, ValueError):
        return fallback


def _text(value, default: str = "") -> str:
    if value is None:
        return default
    return value if isinstance(value, str) else str(value)


def _is_int(value) -> bool:
    """真整数；``bool`` 是 ``int`` 子类，必须排除。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    """有限数值；拒绝 bool / NaN / inf，避免落盘后无法稳定往返。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def _row_value(row, name, default=None):
    """节点记录既接受 dict，也接受 ``TaskResult`` 一类对象。"""
    if isinstance(row, dict):
        return row.get(name, default)
    return getattr(row, name, default)


def identity(*, hostname=None, device_kind=None) -> dict:
    """当前设备的生成方标识；``XLLY_DEVICE`` 优先于主机名。"""
    host = _text(hostname or os.environ.get("XLLY_DEVICE")
                 or socket.gethostname()).strip()
    kind = _text(device_kind).strip()
    if not kind:
        try:
            from ..config_presets import device_kind as _kind
            kind = _text(_kind()).strip()
        except Exception:                                    # noqa: BLE001
            kind = ""
    return {"hostname": host or "unknown", "device_kind": kind or "unknown"}


def _normalize_origin(origin) -> dict:
    if origin is None:
        return identity()
    if not isinstance(origin, dict):
        raise CheckpointError("origin 必须是对象")
    host = _text(origin.get("hostname")).strip()
    kind = _text(origin.get("device_kind")).strip()
    if not host or not kind:
        raise CheckpointError("origin 必须包含非空的 hostname 与 device_kind")
    return {"hostname": host, "device_kind": kind}


def _timestamp(value, where: str) -> float:
    if value is None:
        return 0.0
    if not _is_number(value):
        raise CheckpointError("%s 必须是有限数值：%r" % (where, value))
    return float(value)


def _strict_text(value, path: str, *, allow_none=False):
    """节点 output/error 只收字符串；拒绝把对象 ``str()`` 成看似正常的文本。"""
    if value is None and allow_none:
        return None
    if not isinstance(value, str):
        raise CheckpointError(
            "%s 必须是字符串%s，实际为 %s；拒绝静默转字符串"
            % (path, "或 null" if allow_none else "", type(value).__name__))
    return value


def _normalize_node(nid: str, row) -> dict:
    if not isinstance(row, dict) and not hasattr(row, "state"):
        raise CheckpointError("节点 %s 的记录必须是对象或带 state 属性的对象：%r"
                              % (nid, type(row).__name__))
    state = _row_value(row, "state", "pending")
    state = _text(getattr(state, "value", state)).strip().lower()
    if state not in NODE_STATES:
        raise CheckpointError(
            "节点 %s 的 state 非法：%r（可选 %s）"
            % (nid, state, ", ".join(NODE_STATES)))
    attempts = _row_value(row, "attempts", 0)
    if not _is_int(attempts) or attempts < 0:
        raise CheckpointError("节点 %s 的 attempts 必须是非负整数：%r"
                              % (nid, attempts))
    output = _row_value(row, "output", "")
    if output is None:
        output = ""
    out = {
        "state": state,
        "attempts": int(attempts),
        "output": _strict_text(output, "nodes.%s.output" % nid),
        "error": _strict_text(_row_value(row, "error", None),
                              "nodes.%s.error" % nid, allow_none=True),
        "started_at": _timestamp(_row_value(row, "started_at", 0.0),
                                 "节点 %s 的 started_at" % nid),
        "ended_at": _timestamp(_row_value(row, "ended_at", 0.0),
                               "节点 %s 的 ended_at" % nid),
    }
    why = _check_node(nid, out)
    if why:
        raise CheckpointError(why)
    return out


def _find_unserializable(value, path: str, seen=None):
    """返回 ``(键路径, 类型名)``；可序列化返回 ``None``。

    只认 JSON 原生类型（str/int/float/bool/None、list、tuple、dict），
    其余一律视为不可序列化——包括句柄、Mock、生成器、set、bytes 与环引用。
    """
    if seen is None:
        seen = set()
    if value is None or isinstance(value, (str, int, float, bool)):
        return None
    if isinstance(value, dict):
        if id(value) in seen:
            return path, "circular reference"
        seen.add(id(value))
        try:
            for key, child in value.items():
                if not isinstance(key, (str, int, float, bool)) and key is not None:
                    return "%s.{%r}" % (path, key), type(key).__name__
                child_path = "%s.%s" % (
                    path, key if isinstance(key, str) else repr(key))
                bad = _find_unserializable(child, child_path, seen)
                if bad:
                    return bad
        finally:
            seen.discard(id(value))
        return None
    if isinstance(value, (list, tuple)):
        if id(value) in seen:
            return path, "circular reference"
        seen.add(id(value))
        try:
            for index, child in enumerate(value):
                bad = _find_unserializable(child, "%s[%d]" % (path, index), seen)
                if bad:
                    return bad
        finally:
            seen.discard(id(value))
        return None
    return path, type(value).__name__


def _plain_dict(value, where: str) -> dict:
    """深拷贝成纯 JSON 对象；不可序列化直接点名键路径拒绝（不静默降级）。"""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise CheckpointError("%s 必须是对象" % where)
    bad = _find_unserializable(value, where, set())
    if bad:
        raise CheckpointError(
            "%s 含不可序列化的值：%s（类型 %s）；已拒绝写入，不会静默转字符串"
            % (where, bad[0], bad[1]))
    try:
        return json.loads(json.dumps(value, ensure_ascii=False))
    except (TypeError, ValueError) as exc:
        raise CheckpointError("%s 必须是 JSON 可序列化的对象：%s"
                              % (where, exc))


def _check_node(nid, row) -> str:
    """单节点校验；返回空串表示通过，否则返回可读原因。"""
    if not isinstance(nid, str) or not nid:
        return "节点 id 必须是非空字符串：%r" % (nid,)
    if not isinstance(row, dict):
        return "节点 %s 的记录必须是对象" % nid
    state = row.get("state")
    if not isinstance(state, str) or state not in NODE_STATES:
        return ("节点 %s 的 state 非法：%r（可选 %s）"
                % (nid, state, ", ".join(NODE_STATES)))
    attempts = row.get("attempts")
    if not _is_int(attempts) or attempts < 0:
        return "节点 %s 的 attempts 必须是非负整数：%r" % (nid, attempts)
    for key in ("output", "error"):
        if key in row and row[key] is not None and not isinstance(row[key], str):
            return "节点 %s 的 %s 必须是字符串或 null" % (nid, key)
    for key in ("started_at", "ended_at"):
        if key in row and not _is_number(row[key]):
            return "节点 %s 的 %s 必须是有限数值" % (nid, key)
    return ""


def build(session_id, nodes, *, context=None, cursor=None, origin=None,
          created_at=None) -> dict:
    """构造检查点文档（纯 JSON）；``nodes`` 是 ``{节点 id: 记录}``。

    记录可以是 dict，也可以是 ``TaskResult`` 一类带同名属性的对象。
    只保存续跑需要的字段，未知字段不落盘，避免把临时对象带进断点。
    """
    sid = _text(session_id).strip()
    if not sid:
        raise CheckpointError("session_id 必须是非空字符串")
    if not isinstance(nodes, dict):
        raise CheckpointError("nodes 必须是 {节点 id: 记录} 的对象")
    rows = {}
    for nid, row in nodes.items():
        key = _text(nid)
        rows[key] = _normalize_node(key, row)
    doc = {
        "schema": SCHEMA,
        "version": VERSION,
        "session_id": sid,
        "created_at": float(created_at if created_at is not None
                            else time.time()),
        "origin": _normalize_origin(origin),
        "nodes": rows,
        "context": _plain_dict(context, "context"),
        "cursor": _plain_dict(cursor, "cursor"),
    }
    ok, why = validate(doc)
    if not ok:
        raise CheckpointError("构造的检查点不合法：%s" % why)
    return doc


def validate(checkpoint) -> tuple:
    """硬校验；返回 ``(ok, why)``，不抛异常、不改动入参。"""
    if not isinstance(checkpoint, dict):
        return False, "检查点不是对象"
    for key in REQUIRED_KEYS:
        if key not in checkpoint:
            return False, "缺少必填字段：%s" % key
    if _text(checkpoint.get("schema")) != SCHEMA:
        return False, ("schema 不匹配：%r（期望 %r）"
                       % (checkpoint.get("schema"), SCHEMA))
    version = checkpoint.get("version")
    if not _is_int(version) or version < 1:
        return False, "version 不合法：%r" % (version,)
    if version > VERSION:
        return False, ("version 过高：%r > 本机支持的 %r，请升级后再加载"
                       % (version, VERSION))
    if not _text(checkpoint.get("session_id")).strip():
        return False, "session_id 必须是非空字符串"
    if not _is_number(checkpoint.get("created_at")):
        return False, "created_at 必须是有限数值时间戳"
    origin = checkpoint.get("origin")
    if not isinstance(origin, dict):
        return False, "origin 必须是对象"
    for key in ("hostname", "device_kind"):
        if not _text(origin.get(key)).strip():
            return False, "origin.%s 必须是非空字符串" % key
    nodes = checkpoint.get("nodes")
    if not isinstance(nodes, dict):
        return False, "nodes 必须是对象"
    for nid, row in nodes.items():
        why = _check_node(nid, row)
        if why:
            return False, why
    if not isinstance(checkpoint.get("context"), dict):
        return False, "context 必须是对象"
    if not isinstance(checkpoint.get("cursor"), dict):
        return False, "cursor 必须是对象"
    return True, ""


def _is_busy(detail: str) -> bool:
    """写入失败是否属于「目标被占用」；只有这类失败值得退避重试。"""
    text = detail or ""
    return any(marker in text for marker in _BUSY_MARKERS)


def save(checkpoint, path) -> str:
    """原子落盘（tmp + fsync + replace）；失败显式抛，不假装成功。

    Windows 上目标文件被读者持有句柄时 ``os.replace`` 抛
    ``PermissionError [WinError 5]``（POSIX 不会，读者照旧读旧文件）。这类
    「文件被占用」失败按 :data:`SAVE_RETRY_ATTEMPTS` 次、每次间隔
    :data:`SAVE_RETRY_BACKOFF_S` 退避重试；仍失败则抛
    :class:`CheckpointError`，**消息点名路径与「文件被占用」**，绝不把
    ``PermissionError`` 裸抛给续跑逻辑（续跑层只会当未知错误往上冒，用户看到
    的是崩溃而不是「检查点没写进去」）。非占用类错误（磁盘满、只读挂载等）
    不重试，立即报错。失败的每次尝试由 ``utils.io.save_json`` 清理临时文件，
    原文件保持完整旧内容。
    """
    ok, why = validate(checkpoint)
    if not ok:
        raise CheckpointError(why)
    target = os.fspath(path)
    last_detail = ""
    for attempt in range(1, SAVE_RETRY_ATTEMPTS + 1):
        ok, detail = save_json(target, checkpoint)
        if ok:
            return target
        last_detail = detail or ""
        if not _is_busy(last_detail):
            raise CheckpointError("检查点写入失败（%s）：%s"
                                  % (target, last_detail))
        if attempt < SAVE_RETRY_ATTEMPTS:
            time.sleep(SAVE_RETRY_BACKOFF_S)
    raise CheckpointError(
        "检查点写入失败：文件被占用（%s）——目标可能仍被其他进程读取；"
        "已重试 %d 次（每次 %dms）仍无法替换，请关闭占用该文件的进程后重试。"
        "底层错误：%s"
        % (target, SAVE_RETRY_ATTEMPTS, int(SAVE_RETRY_BACKOFF_S * 1000),
           last_detail))


def load(path) -> dict:
    """读取并硬校验；损坏/截断/缺字段/版本不符一律抛 ``CheckpointError``。

    绝不返回「部分可用」的字典：只做全量成功或全量失败两种结果。
    """
    target = os.fspath(path)
    try:
        with open(target, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        raise CheckpointError("检查点文件不存在：%s" % target)
    except json.JSONDecodeError as exc:
        raise CheckpointError(
            "检查点 JSON 损坏或文件被截断（%s 第 %d 行第 %d 列）：%s"
            % (target, exc.lineno, exc.colno, exc.msg))
    except UnicodeDecodeError as exc:
        raise CheckpointError("检查点编码损坏（%s）：%s" % (target, exc))
    except OSError as exc:
        raise CheckpointError("检查点读取失败（%s）：%s" % (target, exc))
    ok, why = validate(raw)
    if not ok:
        raise CheckpointError("检查点不合法（%s）：%s" % (target, why))
    return raw


def origin_of(checkpoint) -> dict:
    """取生成方标识（校验后返回副本）。"""
    ok, why = validate(checkpoint)
    if not ok:
        raise CheckpointError(why)
    return {"hostname": checkpoint["origin"]["hostname"],
            "device_kind": checkpoint["origin"]["device_kind"]}


def is_foreign(checkpoint, *, local_identity=None) -> bool:
    """是否由另一台设备生成；仅作展示/对账用，**不参与**加载是否成功的判断。"""
    current = local_identity if local_identity is not None else identity()
    origin = origin_of(checkpoint)
    return (origin["hostname"] != _text(current.get("hostname")).strip()
            or origin["device_kind"] != _text(current.get("device_kind")).strip())


def _state_counts(nodes) -> dict:
    """逐状态计数（六态全给，零也保留），供统计与展示。"""
    counts = {state: 0 for state in NODE_STATES}
    for row in nodes.values():
        counts[row["state"]] += 1
    return counts


def _axes(nodes) -> dict:
    """计算两个正交轴：``integrity``（有没有被切断）与 ``outcome``（结果好不好）。"""
    states = [row["state"] for row in nodes.values()]
    integrity = "interrupted" if "running" in states else "intact"
    if "failed" in states or "cancelled" in states:
        outcome = "has_failure"
    elif "skipped" in states:
        outcome = "has_skipped"
    else:
        outcome = "all_success"
    return {"integrity": integrity, "outcome": outcome}


def report(checkpoint) -> dict:
    """复原「已完成部分」的报告（不执行任何节点）；完整性/结果分两轴给出。"""
    ok, why = validate(checkpoint)
    if not ok:
        raise CheckpointError(why)
    nodes = checkpoint["nodes"]
    counts = _state_counts(nodes)
    rows = []
    attempts_total = 0
    for nid, row in nodes.items():
        attempts_total += row["attempts"]
        rows.append({
            "task_id": nid,
            "state": row["state"],
            "attempts": row["attempts"],
            "output": row.get("output", ""),
            "error": row.get("error"),
        })
    axes = _axes(nodes)
    return {
        "session_id": checkpoint["session_id"],
        "origin": origin_of(checkpoint),
        "created_at": checkpoint["created_at"],
        "total": len(rows),
        "counts": counts,
        "attempts_total": attempts_total,
        "integrity": axes["integrity"],
        "outcome": axes["outcome"],
        "nodes": rows,
    }


def resume_plan(checkpoint, *, rerun_skipped=None) -> dict:
    """给出三档续跑决策；``rerun_skipped`` 无默认值，有跳过节点时必须显式表态。

    返回字段：
      · ``integrity`` / ``outcome`` 两个正交轴（见模块 docstring）；
      · ``stage``             ``restore`` / ``partial`` / ``interrupted``
                              （``restore`` 只表示「没有需要重跑的节点」，
                              不表示全部成功——结果看 ``outcome``）；
      · ``restore_only``      为真表示直接复原报告，一个节点都不重跑；
      · ``rerun`` / ``keep``  重跑与保留（已完成）的节点 id；
      · ``double_run_risk``   检查点时处于 ``running`` 的节点：可能已执行两次；
      · ``counts``            逐状态计数 ``pending/running/success/failed/
                              skipped/cancelled``（六态全给）。``outcome`` 是
                              有损轴（3 个 failed + 1 个 skipped 只报
                              ``has_failure``），**轴用于判读，计数用于统计，
                              两者不可互相替代**；
      · ``warnings``          可直接展示给用户的逐条风险说明；
      · ``report``            同 :func:`report` 的复原报告。
    """
    ok, why = validate(checkpoint)
    if not ok:
        raise CheckpointError(why)
    nodes = checkpoint["nodes"]
    axes = _axes(nodes)
    counts = _state_counts(nodes)
    running = [nid for nid, row in nodes.items()
               if row["state"] == "running"]
    skipped = [nid for nid, row in nodes.items()
               if row["state"] == "skipped"]
    if skipped and rerun_skipped is None:
        raise CheckpointError(_tr(
            "checkpoint.resume.skipped_required",
            "{count} skipped node(s) found; pass rerun_skipped=True or False "
            "explicitly (no default)", count=len(skipped)))
    rerun = []
    for nid, row in nodes.items():
        state = row["state"]
        if state in UNFINISHED_STATES:
            rerun.append(nid)
        elif state == "skipped" and rerun_skipped:
            rerun.append(nid)
    kept = [nid for nid in nodes if nid not in set(rerun)]
    if axes["integrity"] == "interrupted":
        stage = "interrupted"
    elif rerun:
        stage = "partial"
    else:
        stage = "restore"
    warnings = [
        _tr("checkpoint.resume.double_run",
            "node {node_id} was running at checkpoint time; it may already "
            "have run twice, treat its side effects as duplicated",
            node_id=nid)
        for nid in running
    ]
    if stage == "restore":
        message = _tr(
            "checkpoint.resume.restore",
            "all {count} node(s) finished; restore the report without rerunning",
            count=len(nodes))
    elif stage == "interrupted":
        message = _tr(
            "checkpoint.resume.interrupted",
            "{running} node(s) were running at checkpoint time; rerun them "
            "and mark them as possibly executed twice", running=len(running))
    else:
        message = _tr(
            "checkpoint.resume.partial",
            "resume: rerun {count} unfinished node(s)", count=len(rerun))
    return {
        "session_id": checkpoint["session_id"],
        "integrity": axes["integrity"],
        "outcome": axes["outcome"],
        "stage": stage,
        "restore_only": stage == "restore",
        "rerun": rerun,
        "keep": kept,
        "running": running,
        "double_run_risk": list(running),
        "skipped": skipped,
        "rerun_skipped": rerun_skipped,
        "counts": counts,
        "warnings": warnings,
        "message": message,
        "report": report(checkpoint),
    }
