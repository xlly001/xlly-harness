# -*- coding: utf-8 -*-
"""系统自检报告渲染器（面向开发者，强制基线 + 动态参数）。

职责：读「原始自检数据」（JSON 结构 或 原始自检 md/log），渲染成面向开发者的
结构化报告。**强制基线（BASELINE）不可被参数改动**；可调参数只有三个：
report_mode / risk_detail_level / show_action_menu。

强制基线（违反即 bug，见 BASELINE_RULES 与 validate()）：
  1. 输出顺序固定：头部元信息 → 风险汇总（置顶）→ 健康总览 → 资源 → 折叠审计 → 可选菜单；
  2. 风险标签固定：🔴严重 / 🟡告警 / 🟡代码告警 / 🔵提示；
  3. 所有 OK 项**禁止逐条罗列/大表格**，压成一句话汇总；
  4. Agent 内部日志（thinking/token/step 耗时/remember/工具调用）严禁混入正文，
     只有 debug 模式才放进**独立**折叠块；
  5. 正文禁止否定式冗余（"没有修改/没删文件"），只能进折叠审计区；
  6. 风险 ≤ 2 行：现象 + 关键数值 + 一句话影响（full 档追加根因/建议仍不超 2 行）；
  7. 关键数值（数量、磁盘占比、容量、PID）加粗；
  8. 次要/溯源信息全部进 <details> 折叠块，默认不展开。

动态参数：
  report_mode: normal（默认，带折叠审计）｜compact（窄终端极简，无折叠）｜
               debug（基础报告 + 独立折叠块：原始 raw + Agent 调试日志）
  risk_detail_level: brief（默认一句话）｜full（附根因 + 排查建议）
  show_action_menu: true/false（末尾可选操作菜单）
"""
from __future__ import annotations

import json
import re
import time

# ── 强制基线 ─────────────────────────────────────────────
BASELINE_RULES = (
    "输出顺序固定：头部元信息 → 风险汇总（置顶）→ 健康总览 → 资源 → 折叠审计 → 可选菜单",
    "风险标签固定：🔴严重 / 🟡告警 / 🟡代码告警 / 🔵提示",
    "所有 OK 项禁止逐条罗列、禁止全 OK 大表格，压缩为一句汇总",
    "Agent 内部日志（thinking/token/step 耗时/remember/工具调用）严禁混入正文，仅 debug 模式放独立折叠块",
    "正文禁止否定式冗余描述（没有修改/没有删除），仅允许放进折叠审计区块",
    "风险描述 ≤2 行：现象 + 关键数值 + 一句话影响",
    "重点数值（异常数量/磁盘占比/容量/PID）加粗高亮",
    "次要审计、溯源信息全部放入 <details> 折叠块，默认不展开",
)

#: 固定顺序（校验用，按出现位置单调递增）
ORDER_MARKERS = ("# 系统自检报告", "🚨【风险汇总】", "✅【系统健康总览】",
                 "📦【资源&关键文件】")

SEV_TAGS = {
    "critical": ("🔴", "严重"),
    "warn": ("🟡", "告警"),
    "code_warn": ("🟡", "代码告警"),
    "info": ("🔵", "提示"),
}
SEV_ORDER = ("critical", "warn", "code_warn", "info")

MODES = ("normal", "compact", "debug")
DETAIL_LEVELS = ("brief", "full")
PARAM_DEFAULTS = {"report_mode": "normal",
                  "risk_detail_level": "brief",
                  "show_action_menu": True}

#: 正文里**禁止**出现的内部日志关键词（debug 独立块内允许）
LOG_KEYWORDS = ("thinking", "reasoning", "step 耗时", "步耗时",
                "remember(", "工具调用记录", "阶段总结", "thinking 摘要",
                "tokens 消耗", "思考过程")

#: 正文里**禁止**出现的否定式冗余（容易出现在 "没做的事" 段）
NEGATION_PATTERNS = ("没有修改", "没修改", "没有删除", "没删", "没有改动",
                     "未修改", "未删除", "没有定位", "没有创建", "没有安装",
                     "未安装任何", "未做任何")

DETAILS_RE = re.compile(r"<details>.*?</details>", re.S)


# ── 参数解析 ─────────────────────────────────────────────
def resolve_params(params=None, env=None):
    """参数优先级：显式 params > 环境变量 > 默认值。非法值回落默认并记录。"""
    import os as _os
    env = _os.environ if env is None else env
    p = dict(PARAM_DEFAULTS)
    notes = []

    def _pick(name, env_name, allowed):
        v = (params or {}).get(name)
        if v is None or v == "":
            v = env.get(env_name)
        if v is None or v == "":
            return p[name]
        if isinstance(v, bool):
            if name == "show_action_menu":
                return v
        s = str(v).strip().lower()
        if name == "show_action_menu":
            if s in ("1", "true", "yes", "on", "是"):
                return True
            if s in ("0", "false", "no", "off", "否"):
                return False
            notes.append("show_action_menu=%r 非法，回落默认 true" % v)
            return p[name]
        if s in allowed:
            return s
        notes.append("%s=%r 非法（可选 %s），回落默认 %s"
                     % (name, v, "/".join(allowed), p[name]))
        return p[name]

    p["report_mode"] = _pick("report_mode", "XLLY_SELFCHECK_MODE", MODES)
    p["risk_detail_level"] = _pick("risk_detail_level",
                                   "XLLY_SELFCHECK_DETAIL", DETAIL_LEVELS)
    p["show_action_menu"] = _pick("show_action_menu",
                                  "XLLY_SELFCHECK_MENU", (True, False))
    return p, notes


# ── 原始数据解析 ─────────────────────────────────────────
def _empty():
    return {"meta": {"time": "", "env": "", "host": "", "raw_path": ""},
            "risks": [], "health": {}, "resources": [], "disk": {},
            "audit": {"permission_events": [], "fixed_params": {},
                      "provenance": [], "notes": []},
            "raw_logs": {"thinking": [], "tokens": [], "steps": [],
                         "tool_calls": [], "other": []},
            "actions": [], "raw": ""}


def parse_raw(text, source_name=""):
    """把原始自检数据解析成渲染用的结构化 dict。

    支持两种输入：
      · JSON（已是结构化数据，含 risks/health/... 字段，直接归一化）；
      · 原始自检 md/日志（从文本里**只提取真实出现的**事实，抽不到就不写，绝不编造）。
    """
    data = _empty()
    if text is None:
        return data
    text = str(text)
    data["raw"] = text
    data["meta"]["raw_path"] = source_name
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            return normalize(obj, source_name)
        except Exception:                                            # noqa: BLE001
            pass
    return _parse_markdown(text, data)


def _find(rx, text, flags=re.M):
    m = re.search(rx, text, flags)
    return m


def _parse_markdown(text, data):
    t = text
    m = _find(r"时间[：:]\s*([^\n]+)", t)
    if m:
        data["meta"]["time"] = m.group(1).strip()
    m = _find(r"环境[：:]\s*([^\n]+)", t)
    if m:
        data["meta"]["env"] = m.group(1).strip()
    if not data["meta"]["time"]:
        data["meta"]["time"] = time.strftime("%Y-%m-%d %H:%M")

    # 代码健康：只从表格里取真实数字
    health = data["health"]
    m = _find(r"工具总数\s*\|\s*([0-9,]+)", t) or _find(r"工具注册[^0-9]*([0-9,]+)\s*个", t)
    if m:
        health["tools"] = str(m.group(1)).replace(",", "")
    for key, rx in (("syntax", r"语法错误\s*\|\s*([^\n|]+)"),
                    ("import", r"导入错误\s*\|\s*([^\n|]+)"),
                    ("tool_dup", r"工具重名\s*\|\s*([^\n|]+)"),
                    ("tool_param", r"参数名不匹配\s*\|\s*([^\n|]+)"),
                    ("entry", r"入口点失效\s*\|\s*([^\n|]+)"),
                    ("lint", r"静态\s*lint\s*\|\s*([^\n|]+)")):
        mm = _find(rx, t, re.M | re.I)
        if mm:
            val = mm.group(1).strip()
            health[key] = 0 if val in ("无", "0 个", "0", "无错误") else val
    if "tools" not in health:
        mm = _find(r"工具[^0-9]{0,8}([0-9]{2,})\s*个", t)
        if mm:
            health["tools"] = mm.group(1)

    # 云 / 隧道
    cloud = data.setdefault("cloud", {})
    if _find(r"云\s*agent[^（(\n]*在线|云 agent[^（(\n]*在线", t, re.I):
        cloud["online"] = True
    mm = _find(r"隧道进程[：:｜|\s]*\s*([0-9]+)\s*个[，,]\s*pid\s*=?\s*([0-9]+)", t)
    if mm:
        cloud["tunnel_count"] = int(mm.group(1))
        cloud["tunnel_pid"] = mm.group(2)
    mm = _find(r"(\d{2,5})\s*->\s*(?:云端|云)?\s*[0-9.]*?:(\d{2,5})", t)
    if mm:
        cloud["tunnel"] = "%s → %s" % (mm.group(1), mm.group(2))
    if _find(r"隧道进程[：:]\s*0\s*个", t) and not cloud.get("tunnel_pid"):
        mm = _find(r"可见\s*([0-9]{2,5})\s*在监听[^0-9]*pid\s*([0-9]+)", t)
        data["audit"]["notes"].append("隧道进程数读取抖动（报 0，但端口在监听）")
        if mm:
            cloud["tunnel_pid"] = mm.group(2)

    # 断点卡死
    mm = (_find(r"([0-9]+)\s*个任务断点(?:全部|全都|全|都)?\s*(?:都|全)?卡在\s*running", t)
          or _find(r"([0-9]+)\s*个[^\n]{0,12}断点[^\n]{0,12}running", t))
    if mm:
        data["risks"].append({
            "severity": "critical",
            "desc": "任务断点全部卡在 running，无终态",
            "values": "**%s 个**断点" % mm.group(1),
            "impact": "业务收不了尾，续跑/统计全部失真",
            "cause": "任务结束时没人写终态（或进程被杀）",
            "advice": "逐个 task_checkpoint 收尾为 done/failed，并检查收尾路径"})

    # 磁盘
    mm = _find(r"磁盘已用\s*([0-9.]+)\s*%[^0-9]*([0-9.]+)\s*G[^0-9/]*/\s*([0-9.]+)\s*G", t)
    if mm:
        data["disk"] = {"used_pct": float(mm.group(1)),
                        "used": "%sG" % mm.group(2),
                        "total": "%sG" % mm.group(3)}
        if data["disk"]["used_pct"] >= 80:
            data["risks"].append({
                "severity": "warn",
                "desc": "磁盘占用临近阈值",
                "values": "已用 **%s%%**（%s / %s）" % (
                    mm.group(1), data["disk"]["used"], data["disk"]["total"]),
                "impact": "可整理空间变小，日志/会话增长可能写失败",
                "cause": "未定位到具体占用来源（不编造）",
                "advice": "先 `du` 定位大目录；本报告不猜测原因"})

    # 可清理备份（文件名 + 大小）
    for mm in re.finditer(r"`?([A-Za-z0-9_.\-]{6,60}(?:\.tar|\.tgz|\.bak|backup[^`\s]*))`?[^0-9\n]{0,20}([0-9.]+)\s*MB", t):
        data["resources"].append({"name": mm.group(1),
                                  "size": "%sMB" % mm.group(2),
                                  "note": "可清理备份"})
    mm = _find(r"可清理备份\s*([0-9.]+)\s*MB", t)
    if mm and not data["resources"]:
        data["resources"].append({"name": "可清理备份（合计）",
                                  "size": "%sMB" % mm.group(1),
                                  "note": "按报告统计"})

    # 配置/审计：只收"固定全局参数"这类行
    for mm in re.finditer(r"\|\s*`?([a-z_.]{4,40})`?\s*\|\s*`?([^|\n]{1,60})`?\s*\|", t):
        k, v = mm.group(1), mm.group(2).strip()
        if k in ("permission.level", "agents.enabled", "agents.self_name",
                 "agents.role", "goal_max_step_tokens", "agents.peers"):
            data["audit"]["fixed_params"][k] = v.strip("` ").rstrip("`；;，,")
    if "goal_max_step_tokens" in data["audit"]["fixed_params"]:
        v = data["audit"]["fixed_params"]["goal_max_step_tokens"]
        mm = re.search(r"([0-9]{3,})", v)
        if mm:
            data["risks"].append({
                "severity": "warn",
                "desc": "单步 token 上限未按预期放开",
                "values": "goal_max_step_tokens = **%s**" % mm.group(1),
                "impact": "超长单步会被熔断打断",
                "cause": "权限闸门拦下 set_config",
                "advice": "人工确认后再改配置"})

    # 缺外部工具 / 裸 except / 未做溯源 / 权限拦截 / 抖动说明（见 helper）
    _parse_markdown_tail(data, t)

    _dedupe_risks(data)
    data["actions"] = _derive_actions(data)
    return data


def _parse_markdown_tail(data, t):
    """缺外部工具 / 裸 except / 未做溯源 / 权限拦截 / 抖动说明（A3 下沉，逐字）。

    这些段落只从原始报告文本里挑事实，不改判据、不编造原因。
    """
    # 缺外部工具
    for mm in re.finditer(r"缺\s*`?([a-z][a-z0-9_.\-]{2,30})`?[：:]?\s*([^\n]{0,40})", t):
        name = mm.group(1)
        if name in ("tesseract", "wmic", "adb", "ffmpeg"):
            data["risks"].append({
                "severity": "info",
                "desc": "缺少外部工具：%s" % name,
                "values": "`%s` 不可用" % name,
                "impact": "对应功能降级",
                "cause": "系统未安装/新版系统移除",
                "advice": "按需安装或改用替代命令"})

    # 裸 except: pass 策略项 -> 代码告警（数值来自原文）
    mm = _find(r"([0-9]+)\s*处裸\s*`?except", t) or _find(r"except[^0-9\n]{0,10}([0-9]+)\s*处", t)
    if mm:
        data["risks"].append({
            "severity": "code_warn",
            "desc": "裸 except: pass 未注释",
            "values": "**%s 处**" % mm.group(1),
            "impact": "可能吞掉真实错误，长期稳定性风险",
            "cause": "策略项，不阻断",
            "advice": "补注释或收窄异常类型"})

    # "没做的事"/"没改没删" -> 审计溯源（正文禁止出现否定式，只进折叠块）
    mm = _find(r"##[^\n]*(?:没做的事|未做|没做)[^\n]*\n([\s\S]*?)(?=\n##|\Z)", t)
    if mm:
        for line in mm.group(1).splitlines():
            ln = line.strip()
            if ln.startswith(("-", "*", "·")):
                data["audit"]["provenance"].append(ln.lstrip("-*· ").strip()[:100])

    # 权限拦截事件（原文出现才记）
    for mm in re.finditer(r"(set_config[^\n。]{0,60}被权限闸门拦下[^\n。]{0,40})", t):
        data["audit"]["permission_events"].append(mm.group(1).strip()[:100])

    # 抖动说明 -> 审计 notes
    mm = _find(r"抖动[^\n]*", t)
    if mm:
        note = mm.group(0).replace("**", "").strip()
        note = re.split(r"[。\n]", note)[0]
        data["audit"]["notes"].append(note[:120])


def _dedupe_risks(data):
    seen = set()
    out = []
    for r in data.get("risks") or []:
        key = (r.get("severity"), (r.get("desc") or "").strip())
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    data["risks"] = out


def normalize(obj, source_name=""):
    """把结构化 JSON 原始数据归一化成渲染模型（缺字段就空，不补编造值）。"""
    data = _empty()
    data["meta"]["raw_path"] = source_name
    meta = obj.get("meta") or {}
    data["meta"]["time"] = str(meta.get("time") or obj.get("time") or
                               time.strftime("%Y-%m-%d %H:%M"))
    data["meta"]["env"] = str(meta.get("env") or obj.get("env") or "")
    data["meta"]["host"] = str(meta.get("host") or obj.get("host") or "")
    for r in (obj.get("risks") or []):
        if not isinstance(r, dict):
            continue
        sev = str(r.get("severity") or r.get("level") or "info").lower()
        sev = {"严重": "critical", "告警": "warn", "代码告警": "code_warn",
               "提示": "info", "error": "critical", "warning": "warn",
               "info": "info"}.get(sev, "info" if sev not in SEV_TAGS else sev)
        data["risks"].append({"severity": sev,
                              "desc": str(r.get("desc") or r.get("title") or ""),
                              "values": str(r.get("values") or r.get("value") or ""),
                              "impact": str(r.get("impact") or ""),
                              "cause": str(r.get("cause") or ""),
                              "advice": str(r.get("advice") or "")})
    health = obj.get("health") or {}
    if isinstance(health, dict):
        data["health"] = {k: v for k, v in health.items() if v is not None}
    cloud = obj.get("cloud") or {}
    if isinstance(cloud, dict):
        data["cloud"] = dict(cloud)
    disk = obj.get("disk") or {}
    if isinstance(disk, dict):
        data["disk"] = dict(disk)
    for x in (obj.get("resources") or []):
        if isinstance(x, dict) and (x.get("name") or x.get("path")):
            data["resources"].append({"name": str(x.get("name") or x.get("path")),
                                      "size": str(x.get("size") or ""),
                                      "note": str(x.get("note") or "")})
    audit = obj.get("audit") or {}
    if isinstance(audit, dict):
        for k in ("permission_events", "provenance", "notes"):
            if isinstance(audit.get(k), list):
                data["audit"][k] = [str(x) for x in audit[k]]
        if isinstance(audit.get("fixed_params"), dict):
            data["audit"]["fixed_params"] = dict(audit["fixed_params"])
    logs = obj.get("raw_logs") or obj.get("agent_logs") or {}
    if isinstance(logs, dict):
        for k in data["raw_logs"]:
            v = logs.get(k)
            if isinstance(v, list):
                data["raw_logs"][k] = [str(x) for x in v]
            elif v:
                data["raw_logs"][k] = [str(v)]
    data["actions"] = obj.get("actions") or _derive_actions(data)
    data["raw"] = json.dumps(obj, ensure_ascii=False, indent=1)[:20000]
    return data


def _derive_actions(data):
    acts = []
    texts = " ".join((r.get("desc") or "") for r in data.get("risks") or [])
    if "断点" in texts:
        acts.append("收尾卡死断点（逐个置终态）")
    if data.get("disk", {}).get("used_pct", 0) >= 80:
        acts.append("清理可整理备份，腾出空间")
    if any(r.get("severity") == "code_warn" for r in data.get("risks") or []):
        acts.append("补注释/收窄异常，处理代码告警")
    if not acts:
        acts.append("继续常规巡检")
    return acts[:3]


# ── 渲染 ─────────────────────────────────────────────────
def _bold_numbers(text):
    """把关键数值加粗：百分数、容量、pid、计数。已加粗的不重复包裹。"""
    if not text:
        return ""
    out = text
    patterns = (
        r"(?<!\*)(\d+(?:\.\d+)?\s*%)(?!\*)",
        r"(?<!\*)(\d+(?:\.\d+)?\s*(?:MB|GB|G|KB))",
        r"(?<!\*)(pid\s*=?\s*\d+)",
        r"(?<!\*)(\d+\s*个)",
        r"(?<!\*)(\d+\s*处)",
        r"(?<!\*)(\d+\s*次)",
    )
    for rx in patterns:
        out = re.sub(rx, r"**\1**", out)
    return out


def _risk_lines(data, params):
    brief = params["risk_detail_level"] == "brief"
    out = []
    risks = sorted(data.get("risks") or [],
                   key=lambda r: SEV_ORDER.index(r.get("severity"))
                   if r.get("severity") in SEV_ORDER else 99)
    for r in risks:
        icon, label = SEV_TAGS.get(r.get("severity"), ("🔵", "提示"))
        head = "%s %s：%s" % (icon, label, r.get("desc") or "未命名风险")
        vals = _bold_numbers(r.get("values") or "")
        imp = (r.get("impact") or "").strip()
        line1 = head + (("｜" + vals) if vals else "") + (("｜" + imp) if imp else "")
        out.append(line1)
        if not brief:
            cause = (r.get("cause") or "").strip()
            advice = (r.get("advice") or "").strip()
            if cause or advice:
                line2 = "　　" + "｜".join(x for x in (
                    ("根因：" + cause) if cause else "",
                    ("建议：" + advice) if advice else "") if x)
                out.append(line2)
    if not out:
        out.append("🟢 无风险项（本次自检没有发现需要处理的问题）")
    return out


def _health_line(data):
    h = data.get("health") or {}
    parts = []
    defects = h.get("defects")
    if defects is None:
        numeric = [v for k, v in h.items()
                   if isinstance(v, int) and k not in ("tools",)]
        defects = sum(numeric) if numeric else (0 if h else None)
    if defects is not None:
        parts.append("代码校验 ✅（**%s 处**缺陷）" % defects)
    if h.get("tools"):
        parts.append("工具注册 ✅ **%s 个**" % h["tools"])
    cloud = data.get("cloud") or {}
    if cloud.get("online") is True:
        parts.append("云 Agent ✅ 在线")
    elif cloud.get("online") is False:
        parts.append("云 Agent ❌ 离线")
    if cloud.get("tunnel"):
        parts.append("隧道通道 ✅ %s" % cloud["tunnel"])
    if cloud.get("tunnel_pid"):
        parts.append("隧道进程 ✅ pid **%s**" % cloud["tunnel_pid"])
    if not parts:
        return "本次自检没有可汇总的正常项（原始数据不足）。"
    return "｜".join(parts)


def _resource_lines(data):
    lines = []
    disk = data.get("disk") or {}
    if disk.get("used_pct") is not None:
        lines.append("- 磁盘：已用 **%s%%**（%s / %s）" % (
            disk.get("used_pct"), disk.get("used") or "?", disk.get("total") or "?"))
    for x in data.get("resources") or []:
        line = "- %s" % x.get("name")
        if x.get("size"):
            line += "（**%s**）" % x["size"]
        if x.get("note"):
            line += "｜" + x["note"]
        lines.append(line)
    return lines


def _audit_lines(data):
    a = data.get("audit") or {}
    lines = []
    if a.get("permission_events"):
        lines.append("- 权限拦截事件：" + "；".join(a["permission_events"][:5]))
    if a.get("fixed_params"):
        pairs = "；".join("%s=%s" % (k, v) for k, v in
                          list(a["fixed_params"].items())[:8])
        lines.append("- 固定全局参数：" + pairs)
    if a.get("provenance"):
        lines.append("- 操作溯源：" + "；".join(a["provenance"][:5]))
    if a.get("notes"):
        lines.append("- 备注：" + "；".join(a["notes"][:5]))
    return lines or ["- （本次没有额外审计项）"]


def _debug_block(data):
    logs = data.get("raw_logs") or {}
    lines = []
    for key in ("thinking", "steps", "tokens", "tool_calls", "other"):
        vals = logs.get(key) or []
        if vals:
            lines.append("### %s" % key)
            lines.extend("- %s" % str(v)[:300] for v in vals[:8])
    raw = (data.get("raw") or "").strip()
    if raw:
        lines.append("### 原始自检数据")
        lines.append("```")
        lines.extend(raw.splitlines()[:60])
        lines.append("```")
    if not lines:
        lines.append("- （没有 Agent 调试日志）")
    return "\n".join(lines)


def render(data, params=None):
    """按强制基线渲染报告。返回 markdown 文本。"""
    p, notes = resolve_params(params)
    raw_path = data.get("meta", {}).get("raw_path") or "（未落盘）"
    where = data.get("meta", {}).get("env") or ""
    host = data.get("meta", {}).get("host") or ""
    env_desc = where or host or ""
    mtime = data.get("meta", {}).get("time") or time.strftime("%Y-%m-%d %H:%M")

    L = []
    L.append("# 系统自检报告｜%s｜%s" % (mtime, env_desc))
    L.append("报告落盘：%s" % raw_path)
    L.append("")
    L.append("🚨【风险汇总】")
    L.extend(_risk_lines(data, p))
    L.append("")
    L.append("✅【系统健康总览】")
    L.append(_health_line(data))
    L.append("")
    L.append("📦【资源&关键文件】")
    res = _resource_lines(data)
    L.extend(res or ["- （原始数据里没有资源信息）"])
    L.append("")

    if p["report_mode"] != "compact":
        L.append("<details>")
        L.append("<summary>📜 审计附加信息（按需展开）</summary>")
        L.append("")
        L.extend(_audit_lines(data))
        L.append("</details>")
        L.append("")

    if p["report_mode"] == "debug":
        L.append("<details>")
        L.append("<summary>🧪 Agent 调试日志 + 原始自检数据（仅 debug 模式）</summary>")
        L.append("")
        L.append(_debug_block(data))
        L.append("</details>")
        L.append("")

    if p["show_action_menu"]:
        acts = (data.get("actions") or [])[:3]
        if acts:
            L.append("---")
            L.append("可选操作：")
            L.append(" ".join("[%d] %s" % (i + 1, a) for i, a in enumerate(acts)))

    if p["report_mode"] == "compact":
        # 窄终端：去掉空行连缀，压到最紧
        L = [ln for ln in L if ln.strip()]
    return "\n".join(L).rstrip() + "\n"


# ── 校验（强制基线的机器可检查版本）────────────────────────
def validate(md, data=None, params=None):
    """检查渲染结果是否违反强制基线，返回违规说明列表（空 = 合规）。

    这是"强制基线不能自行改动"的守门员：测试、工具都跑它。
    """
    p, _ = resolve_params(params)
    bad = []
    md = md or ""
    if md.startswith("\ufeff"):
        bad.append("输出带 BOM")
    # 1) 顺序
    idxs = []
    for marker in ORDER_MARKERS:
        i = md.find(marker)
        if i < 0:
            bad.append("缺少固定区块：%s" % marker)
        else:
            idxs.append(i)
    if len(idxs) == len(ORDER_MARKERS) and idxs != sorted(idxs):
        bad.append("固定区块顺序被调换")
    menu_i = md.find("可选操作：")
    if p["show_action_menu"]:
        if menu_i < 0:
            bad.append("show_action_menu=true 但缺少可选操作菜单")
        elif idxs and menu_i < idxs[-1]:
            bad.append("可选菜单出现在资源区块之前（顺序错误）")
    else:
        if menu_i >= 0:
            bad.append("show_action_menu=false 却输出了可选菜单")
    # 2) 风险标签固定且风险在健康总览之前
    risk_block = md[idxs[1]:idxs[2]] if len(idxs) >= 3 else ""
    for line in risk_block.splitlines():
        s = line.strip()
        if not s or s.startswith("🚨") or s.startswith("🟢"):
            continue
        if line.startswith("　　"):     # full 档第二行（str.strip() 会抹掉全角空格）
            continue
        if not (s.startswith("🔴 严重：") or s.startswith("🟡 告警：")
                or s.startswith("🟡 代码告警：") or s.startswith("🔵 提示：")):
            bad.append("风险行标签不规范：%r" % s[:60])
    # 3) 风险 ≤2 行：一行一项；续行以全角空格开头（full 档的根因/建议）
    if risk_block:
        item_lines = 0
        for line in risk_block.splitlines():
            s = line.strip()
            if not s or s.startswith("🚨") or s.startswith("🟢"):
                continue
            if line.startswith("　　"):          # 续行
                item_lines += 1
                if item_lines > 2:
                    bad.append("某条风险超过 2 行")
                    break
                continue
            # 新的一项：先检查上一项
            if item_lines > 2:
                bad.append("某条风险超过 2 行")
                break
            item_lines = 1
    # 4) OK 项不许罗列：正文不许出现全 OK 表格
    body_wo_details = DETAILS_RE.sub("", md)
    if re.search(r"\|\s*检查项\s*\|", body_wo_details) or re.search(
            r"\|\s*结果\s*\|", body_wo_details):
        bad.append("正文出现检查项表格（OK 项必须压缩成一句话）")
    # 5) 内部日志不许混入正文（debug 的独立折叠块除外）
    if p["report_mode"] != "debug":
        low = body_wo_details.lower()
        for kw in LOG_KEYWORDS:
            if kw.lower() in low:
                bad.append("正文混入 Agent 内部日志关键词：%s" % kw)
                break
    # 6) 正文禁止否定式冗余
    for pat in NEGATION_PATTERNS:
        if pat in body_wo_details:
            bad.append("正文出现否定式冗余描述：%s" % pat)
            break
    # 7) 折叠块：normal/debug 要有，compact 不许有
    has_details = bool(re.search(r"<details>", md))
    if p["report_mode"] == "compact" and has_details:
        bad.append("compact 模式不应有折叠块")
    if p["report_mode"] != "compact" and not has_details:
        bad.append("normal/debug 模式缺少折叠审计块")
    if p["report_mode"] == "debug" and data is not None:
        logs = data.get("raw_logs") or {}
        if any(logs.get(k) for k in logs) and "Agent 调试日志" not in md:
            bad.append("debug 模式缺少 Agent 调试日志折叠块")
    # 8) 关键数值加粗（有数字的风险值必须加粗）
    if data is not None:
        for r in data.get("risks") or []:
            vals = (r.get("values") or "").strip()
            if re.search(r"\d", vals) and "**" not in vals:
                bad.append("风险关键数值未加粗：%r" % vals[:40])
    return bad


# ── 现场采集（可选；Agent 也可以直接喂原始日志）──────────
def collect_raw(deep=False, raw_path=""):
    """从当前机器采集自检原始数据（只采真实可测项，测不到就不写）。

    deep=True 会跑行为级 health.run_all（慢，几秒）；默认只做轻量采集。
    无论 deep 与否，**不编造**任何没测到的数字。
    """
    data = _empty()
    data["meta"]["time"] = time.strftime("%Y-%m-%d %H:%M")
    data["meta"]["raw_path"] = raw_path
    try:
        import platform
        data["meta"]["env"] = platform.system() or ""
        data["meta"]["host"] = platform.node() or ""
    except Exception:                                        # noqa: BLE001
        pass
    try:
        from .. import config as _cfg
        root = getattr(_cfg, "ROOT_DIR", "") or "."
    except Exception:                                        # noqa: BLE001
        root = "."
    # 工具注册数
    try:
        from .tools import registry as _reg
        data["health"]["tools"] = str(len(getattr(_reg, "TOOL_MAP", {}) or {}))
    except Exception:                                        # noqa: BLE001
        pass
    # 磁盘
    try:
        import shutil
        u = shutil.disk_usage(root)
        pct = round(u.used * 100.0 / u.total, 1) if u.total else None
        data["disk"] = {"used_pct": pct,
                        "used": "%.1fG" % (u.used / (1024 ** 3)),
                        "total": "%.1fG" % (u.total / (1024 ** 3))}
    except Exception:                                        # noqa: BLE001
        pass
    # 任务断点（running 卡死）
    try:
        from .storage import task_checkpoint as _ck
        items = _ck.listing(200) or []
        running = [x for x in items if str(x.get("status") or "") == "running"]
        if running:
            data["risks"].append({
                "severity": "critical",
                "desc": "任务断点卡在 running 且无终态",
                "values": "**%d 个**断点" % len(running),
                "impact": "业务收不了尾，续跑/统计失真",
                "cause": "任务结束时未写终态（或进程被杀）",
                "advice": "逐个收尾为 done/failed，并检查收尾路径"})
        if data["disk"].get("used_pct", 0) >= 80:
            data["risks"].append({
                "severity": "warn",
                "desc": "磁盘占用临近阈值",
                "values": "已用 **%s%%**（%s / %s）" % (
                    data["disk"]["used_pct"], data["disk"]["used"],
                    data["disk"]["total"]),
                "impact": "剩余空间有限，日志可能写失败",
                "cause": "未定位具体占用来源（不编造）",
                "advice": "用 du 定位大目录后再清理"})
    except Exception:                                        # noqa: BLE001
        pass
    # 行为级体检（deep）
    if deep:
        try:
            from . import health as _h
            rep = _h.run_all() or {}
            items = rep.get("checks") if isinstance(rep, dict) else rep
            if isinstance(items, list):
                bad = [x for x in items if isinstance(x, dict) and not x.get("ok")]
                data["health"]["checks_total"] = len(items)
                data["health"]["checks_ok"] = len(items) - len(bad)
                for x in bad[:6]:
                    data["risks"].append({
                        "severity": "warn",
                        "desc": "体检项失败：%s" % (x.get("name") or "?"),
                        "values": str(x.get("detail") or "")[:80],
                        "impact": "该子系统可能不可用",
                        "cause": "见体检明细",
                        "advice": "按体检建议修复后复跑"})
        except Exception:                                    # noqa: BLE001
            pass
    # 配置里固定的全局参数（审计区用）
    try:
        from .. import config_loader as _cl
        cfg = _cl.load() or {}
        perm = ((cfg.get("permission") or {}).get("level"))
        if perm:
            data["audit"]["fixed_params"]["permission.level"] = str(perm)
        agents = cfg.get("agents") or {}
        for k in ("enabled", "self_name", "role"):
            if k in agents:
                data["audit"]["fixed_params"]["agents." + k] = str(agents[k])
    except Exception:                                        # noqa: BLE001
        pass
    data["actions"] = _derive_actions(data)
    return data


def save_report(data, path=None):
    """原子落盘报告；返回实际路径。path 为空就放数据根下的 selfcheck_<日期>.md。"""
    from .utils.io import save_text
    if not path:
        try:
            from . import config as _cfg
            root = getattr(_cfg, "ROOT_DIR", "") or "."
        except Exception:                                    # noqa: BLE001
            root = "."
        path = "%s/selfcheck_%s.md" % (root.rstrip("/\\"),
                                       time.strftime("%Y%m%d"))
    ok, why = save_text(path, data.get("_report_md") or "")
    return (path if ok else ""), why
