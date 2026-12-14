"""自主动作停止记录（可检索的 JSONL 账）。

为什么单独一个文件：goal 全自动、TUI 轻量目标、DAG 三条路径都要在
「因上限停止」时留下可检索证据，但它们分属 goal_mode / cli / core 三层。
放在包根，三层都可以向下引用，避免 core 反向依赖 goal_mode。

落盘约定（与项目既有铁律一致）：
- 追加写 + ``os.fsync``，不覆盖历史；
- 一行一条 JSON（JSONL），字段固定，便于 ``grep``/``jq``；
- 写失败不抛给调用方（停止本身不能被账本写失败阻断），只走 quiet 日志，
  同时由调用方把原因写进事件流与用户可见输出。
"""

from __future__ import annotations

import json
import os
import time


def _root() -> str:
    """数据根。优先 config.ROOT_DIR，取不到退化到 ~/.xlly_harness。"""
    try:
        from . import config
        root = getattr(config, "ROOT_DIR", "")
        if root:
            return root
    except Exception:                                            # noqa: BLE001
        pass
    return os.path.expanduser("~/.xlly_harness")


def path() -> str:
    return os.path.join(_root(), "autonomy_stops.jsonl")


def record(mode: str, gate: str, reason: str, readings: dict = None,
           session: str = "", goal_id: str = "", run_id: str = "") -> str:
    """追加一条停止记录，返回文件路径；失败返回空串（不抛）。"""
    now = time.time()
    rec = {
        "ts": round(now, 3),
        "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "mode": str(mode or ""),
        "session": str(session or ""),
        "goal_id": str(goal_id or ""),
        "run_id": str(run_id or ""),
        "gate": str(gate or ""),
        "reason": str(reason or ""),
        "readings": dict(readings or {}),
    }
    p = path()
    try:
        _dir = os.path.dirname(p)
        if _dir and not os.path.isdir(_dir):
            os.makedirs(_dir, exist_ok=True)
        line = json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n"
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        return p
    except Exception as exc:                                     # noqa: BLE001
        try:
            from .quiet import note as _qnote
            _qnote(exc, "autonomy_stop:record")
        except Exception:                                        # noqa: BLE001
            pass
        return ""


def read_all(limit: int = 0) -> list:
    """读取停止记录（供自测/事后核对）；坏行跳过，不抛。"""
    out = []
    try:
        with open(path(), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:                                # noqa: BLE001
                    continue
    except FileNotFoundError:
        return []
    except Exception as exc:                                     # noqa: BLE001
        try:
            from .quiet import note as _qnote
            _qnote(exc, "autonomy_stop:read_all")
        except Exception:                                        # noqa: BLE001
            pass
        return out
    if limit and limit > 0:
        return out[-int(limit):]
    return out
