"""append-only 事件日志：一次任务一条 JSONL，只追加不改写。

对应 `docs/handoff/next_arch_handoff.md` T2：

  · 路径 `ROOT_DIR/journal/<trace_id>.jsonl`；
  · 事件字段固定：id/trace_id/span/ts/actor/kind/payload/evidence/prev；
  · `kind=="verdict"` 时 evidence 必须非空，否则拒绝写入（返回 -1）；
  · `prev` 一定指向上一条真实存在的 id；首条为 0；
  · 任何失败都返回 -1，绝不抛给主流程。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

from ..quiet import note as _qnote

KINDS = {"goal", "plan", "dispatch", "artifact", "verdict", "replan", "note"}
_LOCK = threading.RLock()


def _dir() -> str:
    from .. import config
    return os.path.join(str(config.ROOT_DIR), "journal")


def _path(trace_id: str) -> str:
    return os.path.join(_dir(), "%s.jsonl" % trace_id)


def _actor() -> str:
    try:
        from ..agents_lang import registry as _R
        n = str(_R.self_name() or "").strip()
        if n:
            return n
    except Exception:                                             # noqa: BLE001
        pass
    return "local"


def _current_trace_id() -> str:
    try:
        from ..observe import trace as _T
        return str((_T.current() or {}).get("trace_id") or "")
    except Exception:                                             # noqa: BLE001
        return ""


def _current_span() -> str:
    try:
        from ..observe import trace as _T
        return str((_T.current() or {}).get("span") or "")
    except Exception:                                             # noqa: BLE001
        return ""


def _last_id(path: str) -> int:
    """读最后一条合法事件的 id；空文件/坏行返回 0。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        return 0
    except Exception as _e:                                        # noqa: BLE001
        _qnote(_e, "protocol/journal:last-read")
        return 0
    for line in reversed(lines):
        try:
            rec = json.loads(line)
            return max(0, int(rec.get("id") or 0))
        except Exception:                                         # noqa: BLE001
            continue
    return 0


def append(kind: str, payload: dict = None, *, trace_id: str = "",
           span: str = "", actor: str = "", evidence: list = None) -> int:
    """追加一条事件，返回序号；失败返回 -1。"""
    k = str(kind or "").strip().lower()
    if k not in KINDS:
        return -1
    ev = list(evidence or [])
    if k == "verdict" and not ev:
        return -1                       # 没证据的验收不许落账
    tid = str(trace_id or _current_trace_id()).strip()
    if not tid or ".." in tid or not re.match(r"^[A-Za-z0-9_.-]{1,80}$", tid):
        return -1
    body = payload if isinstance(payload, dict) else (
        {"text": str(payload)} if payload else {})
    with _LOCK:
        try:
            d = _dir()
            os.makedirs(d, exist_ok=True)
            p = _path(tid)
            prev = _last_id(p)
            rec = {
                "id": prev + 1,
                "trace_id": tid,
                "span": str(span or _current_span()),
                "ts": round(time.time(), 3),
                "actor": str(actor or _actor()),
                "kind": k,
                "payload": body,
                "evidence": ev,
                "prev": prev,
            }
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False,
                                   separators=(",", ":")) + "\n")
            return rec["id"]
        except Exception as _e:                                    # noqa: BLE001
            _qnote(_e, "protocol/journal:append")
            return -1


def recent(limit: int = 20) -> list:
    """最近的 trace_id（按文件修改时间倒序）；目录不存在返回 []。"""
    try:
        d = _dir()
        files = [os.path.join(d, f) for f in os.listdir(d)
                 if f.endswith(".jsonl")]
        files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        return [os.path.basename(p)[:-6] for p in files[:max(1, int(limit or 1))]]
    except FileNotFoundError:
        return []
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "protocol/journal:recent")
        return []


def verify_chain(trace_id: str) -> dict:
    """校验一条 trace 的 `prev` 链；返回 {ok, events, last, reason}。"""
    events = read(trace_id)
    if not events:
        return {"ok": False, "events": 0, "last": 0, "reason": "没有事件"}
    last = 0
    for i, e in enumerate(events):
        try:
            eid = int(e.get("id") or 0)
            prev = int(e.get("prev") or 0)
        except Exception:                                         # noqa: BLE001
            return {"ok": False, "events": len(events), "last": last,
                    "reason": "第 %d 条的 id/prev 不是整数" % (i + 1)}
        if i == 0 and (eid != 1 or prev != 0):
            return {"ok": False, "events": len(events), "last": last,
                    "reason": "首条应为 id=1/prev=0，实际 id=%d/prev=%d"
                              % (eid, prev)}
        if i > 0 and prev != last:
            return {"ok": False, "events": len(events), "last": last,
                    "reason": "第 %d 条 prev=%d，上一条 id=%d"
                              % (i + 1, prev, last)}
        last = eid
    return {"ok": True, "events": len(events), "last": last, "reason": ""}


def read(trace_id: str, limit: int = 0) -> list:
    """按顺序读回事件；坏行跳过，不抛。"""
    tid = str(trace_id or "").strip()
    if not tid or ".." in tid or not re.match(r"^[A-Za-z0-9_.-]{1,80}$", tid):
        return []
    out = []
    try:
        with open(_path(tid), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:                                 # noqa: BLE001
                    continue
                if limit and len(out) >= int(limit):
                    break
    except FileNotFoundError:
        return []
    except Exception as _e:                                        # noqa: BLE001
        _qnote(_e, "protocol/journal:read")
        return []
    return out
