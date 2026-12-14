"""TaskResult 契约：把“结果 + 证据”放进可验签的信封里。

对应 `docs/handoff/next_arch_handoff.md` T3a/T4：

  · `TaskResult` 固定字段：schema/ok/result/evidence/error/worker/trace_id/caveats/queued；
  · `Delivery`（T4 收据）固定字段：ticket=xlly-delivery/1、
    task_id/trace_id/summary/evidence/caveats；空 evidence 判不合法；
  · 结果正文放在 agents_lang 的 `reply.text` 里，于是它被现有 HMAC **真正签住**；
    `extra` 仍然不签，所以关键证据绝不放 extra；
  · `validate_result()` 管 TaskResult（ok=True 无证据不合法）；
    `validate()` 管 T4 Delivery（空 evidence 不合法）。
  · 签/验签本身走 `agents_lang.protocol` 的 `make/sign/verify`；
    本模块不另造一套签名入口（避免“有实现没接线”的孤儿 API）。
"""
from __future__ import annotations

import json

SCHEMA = "xlly.task_result/1"
TICKET = "xlly-delivery/1"


def make_result(ok: bool, result: str = "", evidence: list = None,
                error: str = "", worker: str = "", trace_id: str = "",
                caveats: list = None, queued: bool = False) -> dict:
    return {
        "schema": SCHEMA,
        "ok": bool(ok),
        "result": str(result or ""),
        "evidence": list(evidence or []),
        "error": str(error or ""),
        "worker": str(worker or ""),
        "trace_id": str(trace_id or ""),
        "caveats": list(caveats or []),
        "queued": bool(queued),
    }


def make_delivery(step: dict, summary: str, evidence: list,
                  caveats: list = None) -> dict:
    """T4 交付收据：ticket/task_id/trace_id/summary/evidence/caveats。"""
    s = step if isinstance(step, dict) else {}
    tid = s.get("id") or s.get("task_id")
    if not tid and s.get("idx") is not None:
        tid = s.get("idx")
    return {
        "ticket": TICKET,
        "task_id": str(tid if tid is not None else ""),
        "trace_id": str(s.get("trace_id") or ""),
        "summary": str(summary or ""),
        "evidence": list(evidence or []),
        "caveats": list(caveats or []),
    }


def validate(delivery) -> list:
    """T4 Delivery 硬校验：6 个字段都在；空 evidence 直接判问题。"""
    if not isinstance(delivery, dict):
        return ["交付不是对象"]
    p = []
    if str(delivery.get("ticket") or "") != TICKET:
        p.append("ticket 不匹配")
    for key in ("task_id", "trace_id"):
        if key not in delivery:
            p.append("缺 %s" % key)
    if not isinstance(delivery.get("summary"), str):
        p.append("summary 必须是字符串")
    if not isinstance(delivery.get("evidence"), list):
        p.append("evidence 必须是列表")
    elif not delivery.get("evidence"):
        p.append("evidence 为空")
    if not isinstance(delivery.get("caveats"), list):
        p.append("caveats 必须是列表")
    return p


def validate_result(result) -> list:
    """T3 TaskResult 校验（对端回信）；成功结果必须有证据。"""
    if not isinstance(result, dict):
        return ["结果不是对象"]
    p = []
    if str(result.get("schema") or "") != SCHEMA:
        p.append("schema 不匹配")
    if not isinstance(result.get("ok"), bool):
        p.append("ok 必须是 bool")
    if not isinstance(result.get("result"), str):
        p.append("result 必须是字符串")
    if not isinstance(result.get("evidence"), list):
        p.append("evidence 必须是列表")
    if result.get("ok") and not result.get("evidence"):
        p.append("ok=True 但 evidence 为空")
    return p


def encode(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))
