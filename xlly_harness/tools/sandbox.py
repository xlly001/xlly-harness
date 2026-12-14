# -*- coding: utf-8 -*-
"""安全沙箱与熔断：高风险操作的最后一层闸门。

[2026-10-03 新增 · P0-2] 补的是「agent 自主操作时，谁来踩刹车」。

现有 safety/permission.py 管的是「每次工具调用要不要问用户」，
那是**逐个工具**的粗粒度策略。这一层管的是**具体动作**的粒度：

    approval_gate   动手前先过闸：这个动作在当前档位下准不准做
    sandbox_run     把命令关进受限环境跑（超时 / 工作目录 / 危险模式预检）
    emergency_stop  一句话全停：所有高风险动作立刻被拒，直到手动解除

三层关系：
    permission（档位：manual/auto/full）
        -> approval_gate（动作级：safe/caution/danger 三档风险）
            -> sandbox_run（执行时的硬约束）

【诚实的边界】sandbox_run 不是真沙箱。纯 Python + 标准库做不到文件系统
或网络的硬隔离，那要容器。它能做的是：超时熔断、工作目录约束、
危险命令模式预检、环境变量清理、输出截断。别把它当 Docker 用。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

from .registry import tool
from ..quiet import note as _qnote

# ── 状态存储 ──────────────────────────────────────────────────

_AUDIT_MAX = 200


def _state_path():
    try:
        from .. import config
        return os.path.join(config.ROOT_DIR, "safety_state.json")
    except Exception:
        return os.path.join(os.path.expanduser("~"), ".xlly_safety_state.json")


def _load_state():
    p = _state_path()
    if not os.path.exists(p):
        return {"stopped": False, "reason": "", "since": 0, "audit": []}
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("状态文件根节点不是对象")
        d.setdefault("stopped", False)
        d.setdefault("reason", "")
        d.setdefault("since", 0)
        d.setdefault("audit", [])
        return d
    except Exception as e:
        # [2026-11-07 修·B5 P0-2] 原来这里直接返回 stopped=False 的默认值：
        # 坏档 = 静默解除熔断（fail-open）。项目对数据文件的既有规矩是
        # 「坏档改名 .corrupt-<时间戳> 留证，再按最保守方向返回」。熔断状态的
        # 最保守方向就是「当它仍然熔断」。
        return _fail_closed_state(p, e)


def _quarantine_state(p, err):
    """把坏档改名留证，返回隔离后的路径；失败返回空串（绝不删除原文件）。"""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    dst = "%s.corrupt-%s" % (p, stamp)
    n = 1
    while os.path.exists(dst):
        # 同一秒内连续坏两次也不许覆盖前一份证据
        n += 1
        dst = "%s.corrupt-%s-%d" % (p, stamp, n)
    try:
        os.replace(p, dst)
        return dst
    except Exception as _e_mv:                                  # noqa: BLE001
        _qnote(_e_mv, "tools/sandbox:_quarantine_state")
        return ""


def _fail_closed_state(p, err):
    """坏档 -> 隔离留证 + 按熔断生效。

    不静默重建一个「干净」状态：落盘的新状态是 stopped=True，并把隔离路径
    和原因写进 reason。此后每次读取都会继续熔断，直到用户本人走审批解除。
    """
    dst = _quarantine_state(p, err)
    since = int(time.time())
    if dst:
        why = ("安全状态文件损坏（%s: %s），已隔离为 %s；"
               "按紧急熔断处理（fail-closed），需用户本人确认后才能解除。"
               % (type(err).__name__, err, dst))
    else:
        why = ("安全状态文件损坏（%s: %s），且隔离改名失败（原文件保持不动）；"
               "按紧急熔断处理（fail-closed）。" % (type(err).__name__, err))
    st = {"stopped": True, "reason": why, "since": since, "audit": [],
          "quarantined": dst}
    _audit(st, "(状态文件损坏)", "danger", "blocked", why[:120])
    if dst:
        ok, werr = _save_state(st)
        if not ok:
            # 落盘失败不影响本次返回：内存里仍是熔断态。但必须留痕，不能静默吞掉。
            _qnote(RuntimeError("坏档隔离后写入熔断状态失败：%s" % werr),
                   "tools/sandbox:_fail_closed_state")
    return st


def halt_notice():
    """熔断中返回一句可直接回给模型的拒绝文案；正常返回空串。

    [2026-11-07 新增·B5 P0-1] 三条执行面（approval_gate / sandbox_run /
    error_tools.safe_run）共用同一份状态判断，避免再出现「某条路径忘了查
    熔断」的漏检。
    """
    st = _load_state()
    if not st.get("stopped"):
        return ""
    return ("[!!] 紧急熔断中，命令没有执行。\n"
            "  原因：%s\n"
            "  解除：必须由用户本人在审批里确认（agent 无法自行解除）"
            % (st.get("reason") or "(未填)"))


def _save_state(d):
    try:
        p = _state_path()
        d["audit"] = (d.get("audit") or [])[-_AUDIT_MAX:]
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
            # [2026-10-13 修·审计发现] 补 flush + fsync（原来只有 tmp + replace）。
            # 这里存的是**授权票据**与审计流水：掉电丢票据是**偏保守**的失效方向
            # （用户被重新问一次，而不是被静默放行），但审计流水丢了就再也查不到
            # "谁在什么时候批过什么"，所以仍然要真落盘。
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                _qnote(_e_fsync, "tools/sandbox:_save_state:fsync")
        os.replace(tmp, p)
        return True, ""
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def _audit(d, action, risk, decision, note=""):
    d.setdefault("audit", []).append({
        "ts": int(time.time()),
        "when": time.strftime("%m-%d %H:%M:%S"),
        "action": str(action)[:120],
        "risk": risk,
        "decision": decision,
        "note": str(note)[:120],
    })


# ── 风险分级 ──────────────────────────────────────────────────

RISKS = ("safe", "caution", "danger")

# 动作名或详情里出现这些词 -> 自动升级到 danger（用户/模型忘了标也兜得住）
_DANGER_HINTS = (
    "关机", "重启", "shutdown", "reboot", "格式化", "format", "mkfs",
    "删除", "rm -rf", "del /f", "清空", "wipe", "抹掉", "支付", "付款",
    "转账", "下单", "购买", "退款", "卸载", "uninstall", "分区", "diskpart",
    "注册表", "reg delete", "发消息", "发送邮件", "群发", "审批", "授权",
    "chmod 777", "grant", "sudo", "管理员权限", "提权",
)


def _risk_of(action, detail, declared):
    """返回 (最终风险级别, 升级原因)。声明的级别只升不降。"""
    order = {"safe": 0, "caution": 1, "danger": 2}
    r = str(declared or "caution").lower()
    if r not in RISKS:
        r = "caution"
    blob = ("%s %s" % (action, detail)).lower()
    for h in _DANGER_HINTS:
        if h in blob:
            if order[r] < order["danger"]:
                return "danger", "命中高危关键词「%s」，自动升到 danger" % h
            return r, "命中高危关键词「%s」" % h
    return r, ""


def _strict_danger():
    """danger 动作是否强制二次确认。默认开。

    想关掉（比如全自动跑批）就把配置里 safety.strict_danger 设成 false。
    默认必须开：关机、删除、格式化、支付这类动作一旦做错没法回头。
    """
    try:
        from .. import config
        cfg = getattr(config, "CFG", {}) or {}
        sec = cfg.get("safety") or {}
        if "strict_danger" in sec:
            v = sec.get("strict_danger")
            if isinstance(v, str):
                return v.strip().lower() not in ("0", "false", "no", "off", "关")
            return bool(v)
    except Exception as _e:
        _qnote(_e, "tools/sandbox.py:132")
    return True


def _current_level():
    try:
        from ..safety.permission import get_level
        return str(get_level() or "auto").lower()
    except Exception:
        return "auto"


# ── 用户授权票据（智能闸门） ──────────────────────────────────
#
# [2026-10-05 新增] 原来的 gate 只看 risk 等级，读不到用户说过什么：
# 用户已经在对话里点头，第二次调用照样被拦，只能靠关掉 strict_danger
# 绕过去——那等于把整道闸门拆了。
#
# 这一层把「用户明确同意」变成一张带目标范围和时效的票据：
#     用户发言 --note_user_said--> 解析确认意图 --> 票据
#     agent 调 gate --> 查票据 --> 命中放行，未命中仍然拦
#
# 关键点：票据只能由用户真实输入产生。note_user_said 由 CLI 在收到
# 用户消息时调用，不是工具，agent 自己伪造不了——否则等于自我批准。
_GRANT_TTL = 600          # 自由确认的票据有效期（秒）
_GRANT_MAX = 20           # 最多留存几张票据

_CONFIRM_WORDS = (
    "确认", "可以", "同意", "没问题", "动手", "执行", "开始", "继续",
    "删吧", "清吧", "干掉", "去吧", "就这些", "全清", "都行", "准了",
    "yes", "ok", "go", "approve", "confirm", "do it",
)

# 单独出现也算动作意图的动词（配合待确认清单）。
# ⚠️ 这些词**只表示"用户在说这件事"**，不再单独构成授权 —— 见 note_user_said 的
# _NEG_MULTI/_NEG_LEAD_VERB 判定与"必须点编号才整批授权"的规则。
_ACT_VERBS = ("删", "清", "干掉", "移除", "清理", "remove", "delete", "rm")

# [2026-10-13 修·审计发现] 否定/取消词：出现即**不开票**（哪怕同一句里也有"确认/可以"）。
# 原来用 `any(w in low ...)` 纯子串匹配，用户回「先别删」「不要清」「取消」会把
# pending 里的条目**整批**变成有效票据，安全语义直接反转。
# 写法分三档，避免"宽松到误伤"（第一版我把单个"别/停"也放进子串表，结果
# 「特别」「区别」「停一下服务」都会被判成取消）：
#   ① 单字否定：只认**句首/标点后**的「别/停/不」，且后面紧跟动作动词；
#   ② 多字否定词：子串出现即算（这些词不会被别的词包含）；
#   ③ 英文否定：按词边界（`(?<![a-z0-9])…(?![a-z0-9])`），英中混排也认。
_NEG_MULTI = ("不要", "不用", "先不", "不了", "取消", "算了", "等等", "稍等",
              "等一下", "先缓", "暂不", "别删", "别动", "别急", "先看",
              "don't", "dont")
_NEG_LEAD = re.compile(r"(?:^|[\s,，。;；!！?？])(别|停|不|甭)")
_NEG_LEAD_VERB = re.compile(
    r"(?:^|[\s,，。;；!！?？])(?:别|甭|不要|不用|先不|暂不|停止|暂停)"
    r"\s*[^\s，。;；]{0,6}"
    r"(?:删|清|移除|干掉|执行|动手|做|跑|继续|开始|干)")
_NEG_EN = re.compile(r"(?<![a-z0-9])(no|not|cancel|stop|wait|abort|hold)(?![a-z0-9])")


def _has_negation(low: str) -> bool:
    """用户这句话里有没有否定/取消意图（粗判，宁可保守）。"""
    if not low:
        return False
    if any(w in low for w in _NEG_MULTI):
        return True
    if _NEG_LEAD.search(low):
        return True
    if _NEG_LEAD_VERB.search(low):
        return True
    return bool(_NEG_EN.search(low))

# 路径匹配用：把文本里的 token 按路径分隔符切开比较，而不是子串包含。
_PATH_SEP = re.compile(r"[/\\]")


def _path_token_covers(target: str, blob: str) -> bool:
    """票据目标是否真的覆盖这次动作。

    [2026-10-13 修·审计发现] 原来是 `tl in blob` + **basename 子串**匹配，于是
    `D:\\backup\\logs` 的票能命中 `C:\\Windows\\logs`（basename 都是 logs）。
    改成：把两侧都按 `[\\/]` 切成 token 比对。

    [2026-10-15 修·实跑发现] 上一版只比"末段 + 倒数第二段"，挡不住**同深度**的
    误命中：`D:\\backup\\logs\\a.log` 与 `C:\\Windows\\logs\\a.log` 的倒数第二段都是
    `logs`，不同盘的票据照样互相命中。现在要求**整条父级链对齐**（较短的一侧是
    较长一侧的路径后缀），与 `goal_mode/evidence.py::_target_matches` 同口径。
    只收紧不放宽：老规则命中的每一对，末两段本就相同、或段数不足两级。
    """
    t = str(target or "").strip().lower()
    if not t:
        return False
    if t in blob:                      # 完整路径/命令串原文出现，仍算命中
        return True
    tt = [x for x in _PATH_SEP.split(t.rstrip("/\\")) if x]
    if not tt:
        return False
    base = tt[-1]
    if len(base) < 3:                  # 太短的名字（如 "a"）不做模糊匹配
        return False
    for tok in re.split(r"[\s,，;；()（）\[\]{}'\"|]+", blob):
        if not tok:
            continue
        if tok == t or tok.rstrip("/\\") == t.rstrip("/\\"):
            return True
        pt = [x for x in _PATH_SEP.split(tok.rstrip("/\\")) if x]
        if not pt or pt[-1] != base:
            continue
        # 末段相同还不够：父级要整段对上（较短一侧必须是较长一侧的路径后缀）。
        if len(tt) >= 2 and len(pt) >= 2:
            n = min(len(tt), len(pt))
            if pt[-n:] == tt[-n:]:
                return True
    return False


def _pick_targets(text, items):
    """从用户回复里挑出他点了哪些条目。

    items: [{"code": "A1", "target": "路径", ...}]

    两步识别：
      1. 完整编号精确命中（"a1"、"c3"）
      2. 剥掉所有编号后，剩下的字母簇 = 整组选中

    举例「abc1c3这几个」：
      先剥掉 c1 / c3  ->  剩 "ab"
      "ab" 是字母簇   ->  A 组全选 + B 组全选
      加上剥出来的    ->  C1、C3
      结果 A1A2A3 + B1 + C1 + C3，C2 和 D1 不动。

    [2026-10-05 修正] 早先版本把字母簇里每个字母都当整组展开，
    于是 "abc1c3" 连用户没点的 C2 一起授权了——没点名的东西被删掉
    是不可接受的。改成「先剥编号、再取组」，C2 就留住了。
    """
    low = str(text or "").lower()
    if not items:
        return []

    codes = {}
    for it in items:
        c = str(it.get("code") or "").strip()
        if c:
            codes[c.lower()] = it

    groups = {}
    for c in codes:
        if len(c) >= 2:
            groups.setdefault(c[0], []).append(c)

    picked = {}

    # 逐字符扫描，从左到右：
    #   字母后面跟数字 -> 具体项（c1）
    #   光秃秃的字母   -> 该组全选（a）
    #
    # [2026-10-05 修正] 不能用「边界断言 + 先剥编号」那套：用户是
    # 连写输入 "abc1c3"，c1 的 c 前面紧挨着 b，边界断言直接失配，
    # 于是 c1/c3 判不出来，整串又落回字母簇展开，C2 被顺带授权。
    # 扫描法天然处理连写，不需要分隔符。
    toks = []
    i, n = 0, len(low)
    while i < n:
        ch = low[i]
        if "a" <= ch <= "z":
            j = i + 1
            d = ""
            while j < n and low[j].isdigit():
                d += low[j]
                j += 1
            if d:
                toks.append(("item", ch + d))
                i = j
            else:
                toks.append(("group", ch))
                i += 1
        else:
            i += 1

    for kind, val in toks:
        if kind == "item":
            it = codes.get(val)
            if it is not None:
                picked[val] = it
        else:
            for c in groups.get(val, []):
                picked.setdefault(c, codes[c])

    return list(picked.values())


def _active_grants(st, now=None):
    now = now if now is not None else time.time()
    return [g for g in (st.get("grants") or [])
            if float(g.get("expire") or 0) > now]


def _grant_covers(st, action, detail):
    """查有没有票据覆盖这次动作。返回 (是否命中, 说明)。"""
    gs = _active_grants(st)
    if not gs:
        return False, ""
    blob = ("%s %s" % (action, detail)).lower()
    for g in reversed(gs):
        targets = g.get("targets") or []
        if not targets:
            age = int(time.time() - float(g.get("ts") or 0))
            if age <= _GRANT_TTL:
                return True, ("自由确认票据（用户 %s 说「%s」）"
                              % (g.get("when", "?"), str(g.get("text", ""))[:40]))
            continue
        for t in targets:
            # [2026-10-13 修·审计发现] 不再用 basename 子串匹配（原来
            # `D:\backup\logs` 的票能命中 `C:\Windows\logs`）。改走
            # `_path_token_covers`：完整串包含 or 路径 token 逐段比对。
            if _path_token_covers(t, blob):
                return True, ("票据 %s 命中目标 %s（用户 %s 说「%s」）"
                              % (g.get("code", "?"), t, g.get("when", "?"),
                                 str(g.get("text", ""))[:40]))
    return False, ""


def note_user_said(text, ttl=_GRANT_TTL):
    """记录一次用户发言；若构成确认，则开出一张授权票据。

    [由 CLI 调用，故意不注册成工具] 这是票据可信的根：
    agent 拿不到这个入口，就没法给自己发通行证。
    """
    t = str(text or "").strip()
    if not t:
        return None
    st = _load_state()
    st["user_said"] = {"ts": int(time.time()), "text": t[:400],
                       "when": time.strftime("%m-%d %H:%M:%S")}

    low = t.lower()
    # [2026-10-13 修·审计发现] 三处收紧，都是"安全语义反转"级别的：
    #   ① 否定优先：整句里有没有"别/不要/取消/算了" -> 直接**不开票**。
    #      原来 "先别删" 里的 "删" 会让 pending 整批变有效票据。
    #   ② 没点编号时**不再整批授权**：必须用户明确说出确认词才放行，
    #      光有动作动词（"我在删 xxx 的时候…"这类叙述）不构成授权。
    #   ③ 确认词按词边界匹配（英文词），避免 "okay-ish"/"go" 误命中。
    if _has_negation(low):
        st.pop("pending_confirm", None)
        _audit(st, "(用户取消)", "danger", "denied",
               "用户发言含否定/取消词，未开票：%s" % t[:80])
        _save_state(st)
        return None

    def _hit(words):
        for w in words:
            if re.fullmatch(r"[a-z ]+", w):
                if re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(w), low):
                    return True
            elif w in low:
                return True
        return False

    hit_word = _hit(_CONFIRM_WORDS)
    hit_verb = _hit(_ACT_VERBS)
    pending = st.get("pending_confirm") or None

    picked = _pick_targets(t, (pending or {}).get("items") or [])
    if not (hit_word or hit_verb or picked):
        _save_state(st)
        return None

    # 整批授权只在"用户明确确认"时发生；只说了动作动词不算。
    if pending and not picked and hit_word:
        picked = pending.get("items") or []

    targets = sorted({str(x.get("target") or "") for x in picked if x.get("target")})
    if not (hit_word or picked):
        # 只有动作动词、又没点编号：留个痕（用户可能只是在描述/讨论），不开票
        _audit(st, "(未构成确认)", "danger", "denied",
               "只出现动作动词、未点编号、亦无确认词：%s" % t[:80])
        _save_state(st)
        return None
    span = max(30, int(ttl or _GRANT_TTL))
    if not targets:
        span = min(span, 300)   # 没有具体目标的宽票据，时效压短
    g = {
        "ts": int(time.time()),
        "expire": time.time() + span,
        "when": time.strftime("%m-%d %H:%M:%S"),
        "code": (pending or {}).get("scope", "") or "(自由确认)",
        "text": t[:200],
        "targets": targets,
        "items": [{"code": x.get("code"), "target": x.get("target")}
                  for x in picked][:40],
    }
    st.setdefault("grants", []).append(g)
    st["grants"] = st["grants"][-_GRANT_MAX:]
    st.pop("pending_confirm", None)
    _audit(st, "(用户确认)", "danger", "granted",
           "票据 %s 覆盖 %d 项，有效 %d 秒" % (g["code"], len(targets), span))
    _save_state(st)
    return g


@tool("confirm_ask",
      "把一批待确认的动作登记到闸门里，让用户回编号就能一次性授权。"
      "被 approval_gate 拦下、而要做的是一整批同类动作（比如清理多个目录）时用它。"
      "items 每项：{\"code\":\"A1\",\"target\":\"要操作的路径或对象\",\"desc\":\"说明\"}；"
      "登记完把清单列给用户看，等他回编号",
      {"scope": {"type": "string"}, "items": {"type": "array"},
       "detail": {"type": "string"}},
      ["items"])
def confirm_ask(scope="", items=None, detail=""):
    # [2026-10-13 修·审计发现] 原来签名是 `def confirm_ask(scope, items, detail="")`
    # 而 schema 的 required 只有 ["items"] —— 按 schema 合法地只传 items 会直接
    # TypeError，而 approval_gate 的 danger 分支正是拿它当唯一的批量授权入口，
    # 于是"拦下之后没有合法的放行通道"。这里把无默认值的参数补上。`items` 也可能
    # 为空（模型只传 scope），所以默认给 None 并在函数内按空列表处理。
    st = _load_state()
    norm = []
    for it in (items or [])[:40]:
        if isinstance(it, dict):
            norm.append({"code": str(it.get("code") or "").strip()[:8],
                         "target": str(it.get("target") or "").strip()[:300],
                         "desc": str(it.get("desc") or "").strip()[:80]})
        else:
            norm.append({"code": "", "target": str(it)[:300], "desc": ""})
    if not norm:
        return "[错误] items 是空的，没有可确认的候选"
    st["pending_confirm"] = {
        "scope": str(scope or "")[:40],
        "detail": str(detail or "")[:300],
        "items": norm,
        "ts": int(time.time()),
        "when": time.strftime("%m-%d %H:%M:%S"),
    }
    _save_state(st)
    rows = ["[ok] 已登记 %d 项待确认（scope=%s）" % (len(norm), scope or "-")]
    for it in norm:
        rows.append("  %-4s %s  %s" % (it["code"], it["target"], it["desc"]))
    rows.append("  用户回编号后票据自动生效，届时再调 approval_gate 即可放行。")
    return "\n".join(rows)


@tool("grant_list",
      "看当前有效的用户授权票据，以及最近的用票记录。"
      "排查「为什么这次没拦」或「为什么还是拦」时用",
      {}, [])
def grant_list():
    st = _load_state()
    now = time.time()
    act = _active_grants(st, now)
    rows = ["[%s] 有效票据 %d 张" % ("ok" if act else "..", len(act))]
    for g in act:
        left = int(float(g.get("expire") or 0) - now)
        rows.append("  %s  剩 %ds  目标 %d 项  「%s」"
                    % (g.get("code", "?"), left, len(g.get("targets") or []),
                       str(g.get("text", ""))[:50]))
        for t in (g.get("targets") or [])[:8]:
            rows.append("       - %s" % t)
    exp = [g for g in (st.get("grants") or []) if float(g.get("expire") or 0) <= now]
    if exp:
        rows.append("  已过期 %d 张（下次 note_user_said 时清掉）" % len(exp))
    pc = st.get("pending_confirm")
    if pc:
        rows.append("  待确认清单：%s（%d 项，登记于 %s）"
                    % (pc.get("scope", "-"), len(pc.get("items") or []),
                       pc.get("when", "?")))
    us = st.get("user_said") or {}
    if us:
        rows.append("  用户最近发言 %s：「%s」"
                    % (us.get("when", "?"), str(us.get("text", ""))[:60]))
    if len(rows) == 1:
        rows.append("  （还没有任何票据）")
    return "\n".join(rows)


@tool("approval_gate",
      "高风险动作的二次确认闸门。动手前先过这道：关机、删除、格式化、"
      "发消息、支付、改系统、提权这类必须先调它。risk 三档：safe 只读无害 / "
      "caution 有副作用可逆（默认）/ danger 不可逆或高影响。"
      "返回 [ok] 放行 或 [!!] 拦截 —— 拦下就别做了，把理由告诉用户",
      {"action": {"type": "string"}, "detail": {"type": "string"},
       "risk": {"type": "string"}},
      ["action"])
def approval_gate(action, detail="", risk="caution"):
    st = _load_state()
    act = str(action or "").strip() or "(未说明动作)"
    final_risk, why = _risk_of(act, detail, risk)
    level = _current_level()

    # 1) 熔断优先：停了一切免谈
    if st.get("stopped"):
        _audit(st, act, final_risk, "blocked", "紧急熔断中")
        _save_state(st)
        return ("[!!] 已被紧急熔断拦下，动作没有执行。\n"
                "  原因：%s（自 %s）\n"
                "  解除办法：emergency_stop(action=\"release\")，会弹给用户本人确认；"
                "没有交互通道时按拒绝处理"
                % (st.get("reason") or "(未填)",
                   time.strftime("%m-%d %H:%M:%S",
                                 time.localtime(st.get("since") or 0))))

    # 2) 按档位判
    st["grants"] = _active_grants(st)   # 顺手清掉过期票据
    if final_risk == "danger":
        # [2026-10-05 改] 先查用户授权票据：用户在对话里已经点头的，
        # 不该被机械拦第二次。票据由 note_user_said 从用户真实输入产生，
        # agent 自己造不出来，所以这里放行是可信的。
        # 原来只有「关掉 strict_danger」一条免确认的路，太粗暴——等于
        # 为了过一次闸把整道闸门拆了。
        granted, gwhy = _grant_covers(st, act, detail)
        if granted:
            decision = "allowed"
            note = "danger 放行：%s" % gwhy
        elif _strict_danger():
            decision = "need_confirm"
            note = ("danger 动作没有用户授权（当前档位 %s 也不例外）。"
                    "批量动作先用 confirm_ask 登记候选清单，让用户回编号；"
                    "票据没命中才需要确认。要彻底免确认才关 safety.strict_danger"
                    % level)
        else:
            decision = "allowed"
            note = "danger 放行（strict_danger 已关闭，档位 %s）" % level
    elif final_risk == "caution":
        if level == "manual":
            decision = "need_confirm"
            note = "manual 档下所有副作用动作都要确认"
        else:
            decision = "allowed"
            note = "%s 档放行" % level
    else:
        decision = "allowed"
        note = "safe 动作"

    _audit(st, act, final_risk, decision, note)
    ok, err = _save_state(st)

    head = ("[ok] 闸门放行：%s\n" % act if decision == "allowed"
            else "[!!] 需要用户确认：%s\n" % act)
    body = ("  风险级别：%s%s\n  当前档位：%s\n  判定：%s"
            % (final_risk, ("（%s）" % why) if why else "", level, note))
    if decision == "allowed":
        body += "\n  下一步：可以执行。执行完建议把结果告诉用户。"
    else:
        body += ("\n  下一步：用 ask_user 把动作和影响讲清楚，等用户点头；"
                 "用户没明确同意就别做。")
    if not ok:
        body += "\n  [!!] 审计日志没写成功：%s" % err
    return head + body


# ── 命令预检 ──────────────────────────────────────────────────

_DANGEROUS_CMD = [
    (r"rm\s+-[a-z]*[rf][a-z]*\s+/(\s|$)", "递归删除根目录"),
    (r"\bmkfs(\.|\s)", "格式化文件系统"),
    (r"\bdd\s+.*of=/dev/", "直接写裸设备"),
    (r"\bformat\s+[a-z]:", "格式化盘符"),
    (r"diskpart", "磁盘分区工具"),
    (r":\s*\(\s*\)\s*\{.*\};\s*:", "fork 炸弹"),
    (r"\b(shutdown|reboot|halt|poweroff)\b", "关机 / 重启"),
    (r">\s*/dev/(sd|nvme|hd)", "往裸设备写数据"),
    (r"chmod\s+-R\s+777\s+/(\s|$)", "全局放开权限"),
    (r"\bdel\s+/[fsq].*[a-z]:\\(\s|$)", "递归删整盘"),
    (r"\brm\s+-[a-z]*r[a-z]*\s+~/?(\s|$)", "递归删家目录"),
    (r"vssadmin\s+delete\s+shadows", "删除卷影副本（勒索软件特征）"),
    (r"bcdedit\s+/set", "改启动配置"),
    (r"\bnet\s+user\s+\S+\s+\S+\s+/add", "添加系统账户"),
]


@tool("sandbox_run",
      "在受限环境里跑一条命令：带超时熔断、工作目录约束、危险模式预检、"
      "输出截断。命中高危模式会直接拒绝并让你先走 approval_gate。"
      "注意：这不是真沙箱（没有文件系统/网络硬隔离），只是执行期的硬约束",
      {"command": {"type": "string"}, "timeout": {"type": "integer"},
       "work_dir": {"type": "string"}, "max_output": {"type": "integer"},
       "env_clean": {"type": "boolean"}},
      ["command"])
def sandbox_run(command, timeout=30, work_dir="", max_output=8000,
                env_clean=False):
    cmd = str(command or "").strip()
    if not cmd:
        return "[错误] 命令是空的"
    if len(cmd) > 4000:
        return "[错误] 命令太长（%d 字符），拆开跑" % len(cmd)

    st = _load_state()
    if st.get("stopped"):
        return ("[!!] 熔断中，命令没有执行。\n  原因：%s\n"
                "  解除：emergency_stop(action=\"release\")，需用户本人确认"
                % (st.get("reason") or "(未填)"))

    low = cmd.lower()
    for pat, label in _DANGEROUS_CMD:
        if re.search(pat, low):
            _audit(st, cmd[:80], "danger", "blocked", label)
            _save_state(st)
            return ("[!!] 拒绝执行：命中高危模式「%s」\n"
                    "  命令：%s\n"
                    "  如果确实要做，先调 approval_gate(action=..., risk=\"danger\") "
                    "拿到放行，再让用户确认一遍。" % (label, cmd[:160]))

    cwd = None
    if work_dir:
        cwd = os.path.abspath(os.path.expanduser(str(work_dir)))
        if not os.path.isdir(cwd):
            return "[错误] 工作目录不存在：%s" % cwd

    tmo = max(1, min(300, int(timeout or 30)))
    env = None
    if env_clean:
        env = {"PATH": os.environ.get("PATH", ""),
               "HOME": os.environ.get("HOME", ""),
               "TEMP": os.environ.get("TEMP", ""),
               "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
               "COMSPEC": os.environ.get("COMSPEC", "")}
        env = {k: v for k, v in env.items() if v}

    t0 = time.time()
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True,
                           timeout=tmo, cwd=cwd, env=env)
        rc = r.returncode
        raw = (r.stdout or b"") + (r.stderr or b"")
    except subprocess.TimeoutExpired:
        _audit(st, cmd[:80], "caution", "timeout", "%ss" % tmo)
        _save_state(st)
        return ("[!!] 超时 %d 秒被熔断掐断（进程已终止）。\n"
                "  命令：%s\n"
                "  要跑更久就调大 timeout（上限 300），或者用 run_shell_bg 放后台"
                % (tmo, cmd[:160]))
    except Exception as e:
        return "[错误] 执行失败：%s: %s" % (type(e).__name__, e)

    cost = time.time() - t0
    text = ""
    for enc in ("utf-8", "gbk"):
        try:
            text = raw.decode(enc)
            if "\ufffd" not in text:
                break
        except Exception:
            continue
    if not text:
        text = raw.decode("utf-8", "ignore")

    cap = max(500, min(50000, int(max_output or 8000)))
    truncated = len(text) > cap
    shown = text[:cap]
    _audit(st, cmd[:80], "caution", "ran", "rc=%s" % rc)
    _save_state(st)

    head = ("[%s] 退出码 %s，耗时 %.2fs%s"
            % ("ok" if rc == 0 else "!!", rc, cost,
               "，输出被截断（原 %d 字符）" % len(text) if truncated else ""))
    if not text.strip():
        return head + "\n  （没有任何输出）"
    return head + "\n" + shown + ("\n...（还有 %d 字符未显示）"
                                  % (len(text) - cap) if truncated else "")


# ── 熔断开关 ──────────────────────────────────────────────────


def _release_needs_human(st):
    """熔断中的 release 必须过人工审批（HITL）。返回 (已批准, 说明)。

    [2026-11-07 新增·B5 P0-3] 为什么不用 safety/double_confirm.require：
    那一层在 permission.level=full 时只记一条审计就直接放行（见该模块开头
    说明），熔断解除要是跟着 full 档走，等于全自动模式下谁都能解。这里固定
    每次都真的问一次用户；后台/无人值守没有交互通道时按拒绝处理（fail-closed）。
    """
    try:
        from ..safety.permission import request_approval
    except Exception as e:                                  # noqa: BLE001
        return False, "审批通道不可用（%s: %s）" % (type(e).__name__, e)
    decision = {
        "level": _current_level(),
        "reason": "解除紧急熔断：%s" % (st.get("reason") or "(未填)"),
    }
    try:
        return request_approval("emergency_stop(release)",
                                {"reason": st.get("reason") or ""}, decision)
    except Exception as e:                                  # noqa: BLE001
        return False, "审批调用异常（%s: %s）" % (type(e).__name__, e)


@tool("emergency_stop",
      "紧急熔断总开关。action=status 看状态 / engage 立刻全停 / release 解除 / "
      "audit 看最近的高风险动作记录。engage 之后 approval_gate 会一律拒绝、"
      "sandbox_run 也会拒绝执行，直到 release。怀疑 agent 在做危险动作时就用它",
      {"action": {"type": "string"}, "reason": {"type": "string"},
       "limit": {"type": "integer"}},
      [])
def emergency_stop(action="status", reason="", limit=20):
    a = str(action or "status").lower().strip()
    st = _load_state()

    if a in ("engage", "stop", "on", "熔断", "停"):
        st["stopped"] = True
        st["reason"] = str(reason or "用户/agent 主动触发紧急熔断")
        st["since"] = int(time.time())
        _audit(st, "(紧急熔断)", "danger", "engaged", st["reason"])
        ok, err = _save_state(st)
        return ("[!!] 已启动紧急熔断。从此刻起所有高风险动作都会被拒绝。\n"
                "  原因：%s\n"
                "  解除：emergency_stop(action=\"release\")，需用户本人确认"
                "（被熔断的 agent 不能自行解除）%s"
                % (st["reason"], "" if ok else "\n  [!!] 状态没写成功：" + err))

    if a in ("release", "off", "解", "解除", "resume"):
        was = st.get("stopped")
        # [2026-11-07 修·B5 P0-3] 熔断中解除必须过人工审批。
        # 原来这里把 release 当普通工具动作：被熔断的 agent 自己调一下就能
        # 解除熔断，等于熔断只拦得住"不想解除"的 agent。
        if was:
            ok_human, why = _release_needs_human(st)
            if not ok_human:
                _audit(st, "(解除熔断)", "danger", "blocked",
                       "未获人工审批：%s" % why)
                _save_state(st)
                return ("[!!] 解除熔断未获批准：%s\n"
                        "  熔断继续生效，所有高风险动作仍会被拒绝。\n"
                        "  这个动作必须由用户本人确认，被熔断的 agent 不能自行解除。"
                        % why)
        st["stopped"] = False
        st["reason"] = ""
        st["since"] = 0
        _audit(st, "(解除熔断)", "caution", "released",
               "之前是 %s；解除方式：%s"
               % ("熔断中" if was else "正常",
                  "用户本人审批" if was else "本来就是正常状态"))
        ok, err = _save_state(st)
        return ("[ok] 熔断已解除%s，闸门恢复正常判定。%s"
                % ("（之前处于熔断中，已由用户本人批准）" if was else "（本来就没熔断）",
                   "" if ok else "\n  [!!] 状态没写成功：" + err))

    if a in ("audit", "log", "记录"):
        aud = st.get("audit") or []
        if not aud:
            return "[ok] 还没有任何高风险动作记录"
        n = max(1, min(100, int(limit or 20)))
        rows = ["[ok] 最近 %d 条（共 %d 条）：" % (min(n, len(aud)), len(aud))]
        for it in aud[-n:]:
            rows.append("  %s  [%-7s] %-9s %s%s"
                        % (it.get("when", "?"), it.get("risk", "?"),
                           it.get("decision", "?"), it.get("action", ""),
                           ("  (%s)" % it.get("note")) if it.get("note") else ""))
        return "\n".join(rows)

    # status
    state_txt = "熔断中" if st.get("stopped") else "正常"
    aud = st.get("audit") or []
    lines = ["[%s] 安全层状态：%s"
             % ("!!" if st.get("stopped") else "ok", state_txt),
             "  当前权限档位：%s" % _current_level(),
             "  熔断原因：%s" % (st.get("reason") or "(无)")]
    if st.get("since"):
        lines.append("  开始时间：%s"
                     % time.strftime("%m-%d %H:%M:%S",
                                     time.localtime(st["since"])))
    lines.append("  审计记录：%d 条（用 action=\"audit\" 看明细）"
                 % len(aud))
    blocked = sum(1 for x in aud if x.get("decision") in ("blocked", "need_confirm"))
    lines.append("  其中被拦下/待确认：%d 条" % blocked)
    lines.append("  状态文件：%s" % _state_path())
    return "\n".join(lines)
