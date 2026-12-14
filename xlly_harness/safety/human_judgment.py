# -*- coding: utf-8 -*-
"""人工判据：goal / 无人值守模式到底哪些操作必须停下来问人。

[2026-11-08 新增·产品策略]
goal 模式是全自动的，默认一路往前跑；**只有真的需要人判断时才停**。
本模块把"真需要人判断"落成可测的判据，而不是一句口号：

  1. irreversible_destructive  —— 不可逆的高破坏性写操作
     · 权限裁决风险为 dangerous / critical（含 rm -rf、mkfs、格式盘、
       注册表删除、reboot/shutdown、sudo 提权等）
     · classifier 的 force_ask（四类必须二次确认的高危形态）
     · 开发方向：会改动系统自身代码 / 策略
  2. credentials_payment_publish —— 涉及凭据 / 支付 / 对外发布
     · 写、删、移动、上传凭据类路径（.env / secrets.toml / id_rsa / .ssh/
       .aws/ / .kube/config / *.pem / token / password 等）
     · 支付类工具；deploy / publish / release / git push / docker push /
       npm publish / kubectl apply 等对外发布动作
     · 对外发送邮件 / 短信
     · 只读凭据（cat ~/.ssh/id_rsa 之类）不由本规则直接判定，交给
       classifier 兜底 —— 它判到 dangerous 及以上就会停，这是有意的。
  3. external_authorization —— 需要外部授权
     · 越过 goal 工作区沙盒边界（decision.sandbox）
     · set_permission / 授权 / 防火墙 / 开端口 / 内网穿透类工具
  4. manual —— 手动审批档位
     · 用户显式选择 manual 时，所有副作用操作都问；问不到就暂停，不静默跳过
  5. evidence —— 证据不足无法自行决断
     · 由 goal 引擎的 `_verify_selfdrive_claim` 落 PAUSED（专属分支），
       本模块只提供统一文案 key，避免两处口径漂移。

调用点（必须与代码事实一致）：
  · safety/permission.py::request_approval  —— goal_auto 时判定并暂停
  · agent/parallel_tools.py::_permission_filter —— goal_auto 时强制 confirm
  · agent/turn_io.py::_finish_decision_required —— 把暂停信号收束成回合结束
  · goal_mode/engine.py::_sd_bad_stop —— stop=needs-decision 落 PAUSED

零第三方依赖；纯标准库。文案全部走根层 `i18n`，两套语言齐全。
"""
from __future__ import annotations

import re
import threading

# ── 判据种类（机器键，界面展示走 i18n）────────────────────
KIND_IRREVERSIBLE = "irreversible_destructive"
KIND_CREDENTIALS = "credentials_payment_publish"
KIND_EXTERNAL = "external_authorization"
KIND_SELF_MODIFY = "self_modify"
KIND_MANUAL = "manual"
KIND_EVIDENCE = "evidence"

_KIND_TEXT = {
    KIND_IRREVERSIBLE: "goal.decision.kind.irreversible",
    KIND_CREDENTIALS: "goal.decision.kind.credentials",
    KIND_EXTERNAL: "goal.decision.kind.external",
    KIND_SELF_MODIFY: "goal.decision.kind.self_modify",
    KIND_MANUAL: "goal.decision.kind.manual",
    KIND_EVIDENCE: "goal.decision.kind.evidence",
}

# 风险等级：dangerous 及以上一律视为"可能不可逆的高破坏"
_HIGH_RISKS = ("dangerous", "critical")

# 写入/删除/搬运类工具：参数里出现凭据路径就要人判断
_WRITEISH_TOOLS = (
    "write_file", "edit_file", "apply_patch", "multi_edit", "delete_file",
    "move_file", "copy_file", "self_write_file", "data_set", "download_file",
    "upload_file", "http_upload", "archive_extract",
)

# 对外发布 / 对外发送
_PUBLISH_TOOLS = (
    "deploy", "publish", "release", "git_push", "git_push_force",
    "docker_push", "npm_publish", "twine_upload", "send_email", "send_sms",
)

# 支付 / 资金
_PAYMENT_TOOLS = (
    "payment", "pay", "transfer", "checkout", "purchase", "refund", "billing",
)

# 需要外部授权 / 提升权限 / 改变对外暴露面
_AUTH_TOOLS = (
    "set_permission", "mode_approve", "grant", "authorize", "oauth_login",
    "firewall", "open_port", "port_forward", "tunnel", "add_trusted_key",
)

_SHELL_TOOLS = ("run_shell", "run_shell_bg", "safe_run", "sec_run", "adb_shell",
                "pc_exec")

# 凭据路径特征
_CRED_PATH = re.compile(
    r"(?:^|[\\/])\.env(?:$|[.\-_])|secrets?\.toml|id_rsa|id_ed25519|"
    r"(?:^|[\\/])\.ssh[\\/]|(?:^|[\\/])\.aws[\\/]|(?:^|[\\/])\.kube[\\/]config|"
    r"\.pem\b|\.key\b|credentials|passwd|password|api[_-]?key|access[_-]?token|"
    r"wallet|mnemonic|seed[_-]?phrase",
    re.I,
)

# 写/删/搬运命令特征（读 .env 不算，写/传/删才算）
_CRED_WRITE_CMD = re.compile(
    r"(?:\brm\b|\bdel\b|\bremove-item\b|\bmv\b|\bmove\b|\bcp\b|\bcopy\b|"
    r">\s*|>>\s*|\btee\b|\bscp\b|\brsync\b|\bcurl\b|\bwget\b|\bgit\s+add\b|"
    r"\bset-content\b|\bout-file\b|\bupload\b)",
    re.I,
)

# 对外发布命令特征
_PUBLISH_CMD = re.compile(
    r"\bgit\s+push\b|\bnpm\s+publish\b|\bdocker\s+push\b|\btwine\s+upload\b|"
    r"\bgh\s+release\b|\bvercel\s+(?:deploy|--prod)\b|\bnetlify\s+deploy\b|"
    r"\bkubectl\s+apply\b|\bhelm\s+(?:install|upgrade)\b|\bcargo\s+publish\b|"
    r"\bpip\s+upload\b|\bsendmail\b",
    re.I,
)

# 授权 / 提权 / 开端口命令特征
_AUTH_CMD = re.compile(
    r"\bsudo\b|\bsu\b|\brunas\b|\biptables\b|\bufw\b|\bfirewall-cmd\b|"
    r"\bnetsh\s+advfirewall\b|\bssh\s+-R\b|\bngrok\b|\bfrp[c]?\b",
    re.I,
)


def _text(key, **kw):
    """取当前界面语言文案；底座不可用时退回 key，绝不静默空串。"""
    try:
        from ..i18n import t as _t
        return _t(key, **kw)
    except Exception:                                       # noqa: BLE001
        return key


def _brief(args, limit=240):
    try:
        s = repr(args)
    except Exception:                                       # noqa: BLE001
        s = "<unrepr>"
    return s if len(s) <= limit else s[:limit] + "..."


def _mk(kind, tool, why, args):
    return {
        "kind": kind,
        "kind_text": _KIND_TEXT.get(kind, kind),
        "tool": str(tool or ""),
        "why": str(why or ""),
        "args": _brief(args),
        "options": ["approve_once", "reject_pause"],
    }


def _matches_tool(name, table):
    n = str(name or "").lower()
    return any(n == x or n.endswith("_" + x) or x in n for x in table)


def _credential_write(tool_name, args):
    """凭据路径 + 写/删/搬运/外发 → 命中。只读凭据不算。"""
    blob = _brief(args, 4000)
    if not _CRED_PATH.search(blob):
        return ""
    if _matches_tool(tool_name, ("upload_file", "http_upload", "send_email",
                                 "send_sms")):
        return _text("goal.decision.why.credential_egress")
    if _matches_tool(tool_name, _WRITEISH_TOOLS):
        return _text("goal.decision.why.credential_write")
    if _matches_tool(tool_name, _SHELL_TOOLS) and _CRED_WRITE_CMD.search(blob):
        return _text("goal.decision.why.credential_write")
    return ""


def judge(tool_name, args=None, decision=None):
    """判断一次工具调用是否必须由人拍板。

    返回 None 表示"不需要人判断，goal 可以自动继续"；返回 dict 表示命中判据，
    调用方必须停下来问人，问不到就暂停（不能静默拒绝后继续跑）。
    """
    args = args or {}
    d = decision or {}
    name = str(tool_name or "")

    # 1. 沙盒越界：最优先，属于"需要外部授权"
    if d.get("sandbox"):
        return _mk(KIND_EXTERNAL, name,
                   d.get("reason") or _text("goal.decision.why.sandbox"), args)

    # 2. 开发方向：改系统自身代码 / 策略
    if d.get("dev"):
        return _mk(KIND_SELF_MODIFY, name,
                   d.get("reason") or _text("goal.decision.why.self_modify"), args)

    # 3. 风险等级 dangerous / critical：不可逆高破坏
    risk = str(d.get("risk") or "").lower()
    if risk in _HIGH_RISKS:
        return _mk(KIND_IRREVERSIBLE, name,
                   d.get("reason") or _text("goal.decision.why.risk", risk=risk),
                   args)

    # 4. 凭据 / 支付 / 对外发布
    # 先判领域语义，再让 classifier 兜底：`sudo`、`git push`、`.ssh` 写入
    # 在 classifier 里也常被判成 dangerous，但"为什么停"对人更有用的是
    # 「提权 / 对外发布 / 凭据写入」，而不是笼统的"高危"。
    why = _credential_write(name, args)
    if why:
        return _mk(KIND_CREDENTIALS, name, why, args)
    if _matches_tool(name, _PAYMENT_TOOLS):
        return _mk(KIND_CREDENTIALS, name,
                   _text("goal.decision.why.payment"), args)
    if _matches_tool(name, _PUBLISH_TOOLS):
        return _mk(KIND_CREDENTIALS, name,
                   _text("goal.decision.why.publish"), args)
    if _matches_tool(name, _SHELL_TOOLS):
        blob = _brief(args, 4000)
        if _PUBLISH_CMD.search(blob):
            return _mk(KIND_CREDENTIALS, name,
                       _text("goal.decision.why.publish_cmd"), args)

    # 5. 需要外部授权 / 提权 / 改变对外暴露面
    if _matches_tool(name, _AUTH_TOOLS):
        return _mk(KIND_EXTERNAL, name,
                   _text("goal.decision.why.auth_tool"), args)
    if _matches_tool(name, _SHELL_TOOLS) and _AUTH_CMD.search(_brief(args, 4000)):
        return _mk(KIND_EXTERNAL, name,
                   _text("goal.decision.why.auth_cmd"), args)

    # 6. classifier 兜底：四类 force_ask + 高危等级。
    # 覆盖本模块没有专门规则的形态；**只读凭据**（如 cat ~/.ssh/id_rsa）
    # 也会走到这里 —— 这是有意的：goal 自动回路里读私钥同样值得人看一眼。
    try:
        from .classifier import classify_ex
        ex = classify_ex(name, args) or {}
    except Exception:                                       # noqa: BLE001
        ex = {}
    if ex.get("force_ask"):
        return _mk(KIND_IRREVERSIBLE, name,
                   ex.get("reason") or _text("goal.decision.why.force_ask"), args)
    _ex_risk = str(ex.get("level") or "").lower()
    if _ex_risk in _HIGH_RISKS:
        return _mk(KIND_IRREVERSIBLE, name,
                   ex.get("reason") or _text("goal.decision.why.risk",
                                             risk=_ex_risk), args)

    return None


def manual_record(tool_name, decision=None):
    """manual 档位下问不到人时的兜底记录：暂停而不是静默跳过。"""
    d = decision or {}
    return _mk(KIND_MANUAL, tool_name,
               d.get("reason") or _text("goal.decision.why.manual"), {})


def danger_record(tool_name, why):
    """危险命令闸门无人应答时的记录。

    [2026-11-08 修·静默放行] 复用 goal 的挂起形态（kind=不可逆），但带
    `source="danger_gate"`，让收束文案换成"这条命令没执行"，而不是"目标已暂停"。
    """
    rec = _mk(KIND_IRREVERSIBLE, tool_name, why, {})
    rec["source"] = "danger_gate"
    return rec


def question(tool_name, args, decision, record):
    """给用户看的拍板问题：停在哪、为什么、选什么。"""
    kind = _text(record.get("kind_text") or "goal.decision.kind.irreversible")
    return _text(
        "goal.decision.question",
        tool=tool_name,
        kind=kind,
        why=record.get("why") or (decision or {}).get("reason") or "",
        args=_brief(args),
    )


def option_labels():
    """ask 选项（与 i18n 同步；批准只放行这一次）。"""
    return [_text("goal.decision.option.approve"),
            _text("goal.decision.option.reject")]


def pause_notice(record):
    """回合回复文案：明确告诉用户目标已暂停、停在哪、可选什么。"""
    rec = record or {}
    kind = _text(rec.get("kind_text") or "goal.decision.kind.irreversible")
    return _text(
        "goal.decision.pause_notice",
        tool=(rec.get("tool") or "?"),
        kind=kind,
        why=(rec.get("why") or ""),
    )


def describe_pause(record, round_no=None):
    """写进 goal state.reason 的一句话，供 /goal status 展示。"""
    rec = record or {}
    kind = _text(rec.get("kind_text") or "goal.decision.kind.irreversible")
    return _text(
        "goal.decision.reason",
        round=("" if round_no is None else _text("goal.decision.round",
                                                 n=round_no)),
        tool=(rec.get("tool") or "?"),
        kind=kind,
        why=(rec.get("why") or ""),
    )


# ── 暂停标记（按回合隔离）──────────────────────────────────
# parallel_tools 的审批发生在**回合主线程**，与 run_agent 同线程；
# 用 turn_id 做键可以避免同进程多会话互相污染。工作线程里的 second gate
# 不参与 goal 判据（goal 回合不会走到那里），所以不需要线程上下文传播。
_PENDING = {}
_LOCK = threading.Lock()


def _turn_key():
    try:
        from .. import turn_context as _tc
        return str(_tc.get("turn_id") or "")
    except Exception:                                       # noqa: BLE001
        return ""


def goal_auto():
    """当前回合是否是 goal 自动回合（由路由层从请求体透传）。"""
    try:
        from .. import turn_context as _tc
        return str(_tc.get("goal_auto") or "") in ("1", "true", "True")
    except Exception:                                       # noqa: BLE001
        return False


def mark_pending(record):
    """登记"本轮因需要人判断而暂停"，供回合收尾读取。"""
    rec = dict(record or {})
    key = _turn_key()
    with _LOCK:
        _PENDING[key] = rec
    return rec


def peek_pending():
    key = _turn_key()
    with _LOCK:
        rec = _PENDING.get(key)
    return dict(rec) if rec else None


def take_pending():
    key = _turn_key()
    with _LOCK:
        rec = _PENDING.pop(key, None)
    return dict(rec) if rec else None


def clear_pending():
    key = _turn_key()
    with _LOCK:
        _PENDING.pop(key, None)
