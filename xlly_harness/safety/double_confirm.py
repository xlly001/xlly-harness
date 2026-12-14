"""高危操作二次确认闸门（0.28 新增）。

为什么不能在权限层做
--------------------
实测默认配置（config.py:350 `PERMISSION_LEVEL = "full"` +
config.py:358-373 `PERMISSION_AUTO = {"enabled":True,"max_risk":"critical",
"default":"allow"}`）下，safety/permission.decide() 会把绝大多数调用直接判成
「自动批准」——**光把工具登记进 classifier.TOOL_RISK 并不会弹窗**。
所以「批量删除 / 修改系统配置 / 内网穿透 / 网络扫描必须二次确认」这条要求，
只能由**高危工具自己在动手前调用本模块**来保证：无论权限档位是 manual、
auto 还是 full，都要过这道闸门。

fail-closed（关键取舍）
-----------------------
`ask_raw` 在没有交互通道时返回 `("no_channel", None)`（后台任务、无人值守、
纯 API 调用）。本模块把它当**拒绝**处理：宁可让高危操作失败，也不要在没人
看着的时候静默做掉。调用方拿到 False 时必须直接返回失败，不要继续执行。

用法（高危工具实现的第一行）
---------------------------
    from ..safety.double_confirm import require_if_high_risk
    ok, msg = require_if_high_risk("my_dangerous_tool", args)
    if not ok:
        return f"[权限未通过] {msg}"
"""
from __future__ import annotations

import re

#: 展示给用户时，参数里命中这些模式的一律打码（盘上 data/secrets.toml 里有明文
#: key，确认框里把 key 打出来等于二次泄露）。
_SECRET_PAT = re.compile(
    r"(sk-[A-Za-z0-9_\-]{6,}|adm-[A-Za-z0-9_\-]{4,}|"
    r"(api[_-]?key|token|password|passwd|secret)\s*[=:]\s*\S+)",
    re.IGNORECASE)   # 注意：不能把 (?i) 写在模式中间（Python 会报
                     # "global flags not at the start of the expression"）

_MAX_SHOW = 240


def _brief(args, limit=_MAX_SHOW):
    """把参数压成一行、给用户看的摘要，并打码敏感值。"""
    try:
        text = str(args or {})
    except Exception:                                   # noqa: BLE001
        text = "<无法序列化的参数>"
    text = _SECRET_PAT.sub("***", text)
    if len(text) > limit:
        text = text[:limit] + " …"
    return text


def _ask(question, options, timeout):
    """底层提问，返回 (state, answer)。延迟 import 避免与 tools 包循环依赖。"""
    try:
        from ..tools.ask_tools import ask_raw
        return ask_raw(question, options, True, timeout)
    except Exception as e:                              # noqa: BLE001
        # 提问通道本身出问题 -> 当作没有通道（fail-closed）
        return "no_channel", f"{type(e).__name__}: {e}"


def is_high_risk(tool, args, reason=""):
    """是否属于「必须二次确认」的高危操作。

    reason 非空时直接视为高危（调用方明确知道自己危险）。
    判定走 safety/classifier.classify_ex 的 force_ask（四类 + 工具名单）。
    """
    if reason:
        return True
    try:
        from .classifier import classify_ex
        return bool(classify_ex(tool, args).get("force_ask"))
    except Exception:                                   # noqa: BLE001
        # 判定不了就不要自己发明拦截面：交给上层原有的权限逻辑
        return False


def risk_reason(tool, args):
    """取分类器给出的原因，供确认框显示。"""
    try:
        from .classifier import classify_ex
        info = classify_ex(tool, args)
        return f"{info.get('reason') or '高危操作'}（等级：{info.get('level')}）"
    except Exception:                                   # noqa: BLE001
        return "高危操作"


def _note_full_auto(tool, args, reason):
    """full 权限下自动放行高危操作时的**留痕**（绝不静默）。

    写进与 auto_approve **同一份**审计（`<数据根>/auto_approve.log`，rule=full_auto）——
    口径只有一处，用户事后能查"当时 full 到底自动批了什么"。
    """
    try:
        from .auto_approve import _write_audit
        import time
        _write_audit({
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "rule": "full_auto",
            "tool": tool,
            "args": _brief(args),
            "reason": "二次确认闸门：full 权限下免确认；%s" % (reason or ""),
        })
    except Exception as _e:                                 # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "double_confirm:_note_full_auto")


def require(tool, args, reason="", second_prompt="", timeout=None):
    """二次确认。返回 (ok: bool, msg: str)。

    ok=False 时调用方**必须**中止操作。
    受 config.SAFETY_DOUBLE_CONFIRM 控制：为 False 时只问一次（仍是一次真确认，
    不是静默放行）。
    """
    try:
        from .. import config as _c
        timeout = timeout or getattr(_c, "PERMISSION_CONFIRM_TIMEOUT", 120)
        double = bool(getattr(_c, "SAFETY_DOUBLE_CONFIRM", True))
    except Exception:                                   # noqa: BLE001
        timeout, double = timeout or 120, True

    # [2026-10-16 修·用户实测] `permission.level = full`（全部权限）时**不再打断用户** ——
    # 与 safety/permission.py 的口径一致（"full 一律放行、不打扰用户，唯一例外是开发方向"）。
    # 原来这一层不看级别：即使 full 也要连问两道，用户原话"非常耽误工作"。
    # **不静默**：写一条审计/留痕，事后查得到"full 下自动通过了哪些高危操作"。
    try:
        from .. import config as _c2
        if str(getattr(_c2, "PERMISSION_LEVEL", "") or "").strip().lower() == "full":
            from ..quiet import note as _qnote
            from .permission import is_dev_action
            if is_dev_action(tool, args):
                # 开发方向是文档里**唯一**的例外：再高的权限也要点头
                pass
            else:
                _note_full_auto(tool, args, reason or "")
                return True, "full 权限：高危操作免确认（已记账）"
    except Exception as _e:                                 # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "double_confirm:full_level")

    reason = reason or risk_reason(tool, args)
    brief = _brief(args)

    # ── 第一道：说清楚要做什么、为什么危险 ──────────────────────────
    q1 = (f"【注意】 高危操作需要确认\n"
          f"操作：{tool}\n"
          f"参数：{brief}\n"
          f"原因：{reason}\n"
          f"是否继续？")
    state, ans = _ask(q1, ["批准", "拒绝"], timeout)
    if state == "no_channel":
        return False, "没有交互确认通道（无人值守），高危操作默认拒绝"
    if state in ("unanswered", "cancelled"):
        # [2026-11-07 新增] 提问作废/用户中断：不是"用户拒绝"，也不能落成默认拒绝的理由
        return False, "提问在等待期间作废（未得到回答），高危操作默认拒绝"
    if state == "timeout":
        return False, "等待确认超时，高危操作默认拒绝"
    if ans != "批准":
        return False, "用户在第一道确认中拒绝"

    if not double:
        return True, "已确认（单道）"

    # ── 第二道：不可撤销性单独再问一次 ──────────────────────────────
    tail = second_prompt or "该操作可能不可撤销、且影响范围超出当前目录。"
    q2 = (f"【注意】 再次确认（第 2/2 道）\n"
          f"{tail}\n"
          f"操作：{tool}\n"
          f"参数：{brief}\n"
          f"确认执行请选「确认执行」。")
    state2, ans2 = _ask(q2, ["确认执行", "取消"], timeout)
    if state2 == "no_channel":
        return False, "第二道确认没有交互通道，已放弃"
    if state2 in ("unanswered", "cancelled"):
        return False, "第二道确认在等待期间作废（未得到回答），已放弃"
    if state2 == "timeout":
        return False, "第二道确认超时，已放弃"
    if ans2 != "确认执行":
        return False, "用户在第二道确认中取消"
    return True, "已二次确认"


def require_if_high_risk(tool, args, reason=""):
    """便捷入口：只有判为高危时才要二次确认，否则直接放行。

    返回 (ok, msg)。非高危 -> (True, "")。
    """
    if not is_high_risk(tool, args, reason):
        return True, ""
    return require(tool, args, reason=reason)
