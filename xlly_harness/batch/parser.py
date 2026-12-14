"""`.task` 批量任务脚本的解析器（0.28 新增）。

格式（严格按约定实现，不做扩展）
--------------------------------
UTF-8 文本；`#` 开头是注释；正文之前是 `key: value` 头部：

    task:     任务名（给人和日志看的）
    on_error: abort | continue | retry
    confirm:  normal | high        high = 开跑前要过二次确认闸门
    retry:    整数，on_error=retry 时每个子任务最多重试几次
    session:  可选，跑这次批量用哪个会话（存进度时有用）

一个 `---` 单独成行，之后就是正文。没有 `---` 时，第一条**不是**
`key: value` 的行开始正文 —— 这样「只写正文、不写头部」的极简文件也能用。

正文 = 每个非空行一个子任务：
  * 行首的 `1.` / `-` / `*` 去掉；
  * 缩进 2 空格以上的行是**接续行**，拼到上一个子任务后面。

超过 `config.BATCH_MAX_STEPS` 或一个子任务都没有 -> 报中文错误，不执行。
"""

from __future__ import annotations

import os
import re

from .. import config

#: 头部键 -> 是否认。写错键名时忽略（不因为一个拼写错误否决整份脚本）。
_HEADER_KEYS = ("task", "on_error", "confirm", "retry", "session")
#: on_error 合法值
_ON_ERROR_VALUES = ("abort", "continue", "retry")
#: confirm 合法值
_CONFIRM_VALUES = ("normal", "high")

_RE_HEADER = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*[:：]\s*(.*)$")
_RE_NUMBERED = re.compile(r"^\(?\d+\)?[.、)]\s+(.*)$")
_RE_PREFIXED = re.compile(r"^[-*+]\s+(.*)$")


def _blank(task=""):
    """默认（空）解析结果。"""
    return {"task": task, "on_error": "abort", "confirm": "normal",
            "retry": 0, "session": "", "steps": [], "errors": []}


def _is_comment(line):
    return line.lstrip().startswith("#")


def _strip_marker(text):
    """去掉行首的 `1.` / `-` / `*` 编号或项目符号。"""
    t = text.strip()
    m = _RE_NUMBERED.match(t)
    if m:
        return m.group(1).strip()
    m = _RE_PREFIXED.match(t)
    if m:
        return m.group(1).strip()
    return t


def _leading_spaces(line):
    return len(line) - len(line.lstrip(" ")) if line.strip() else 0


def parse(path):
    """解析一个 `.task` 文件。

    返回 {"task","on_error","confirm","retry","session","steps","errors"}。
    任何失败都写进 errors（中文），调用方看 errors 决定是否执行 —— 本函数
    不会抛异常。
    """
    out = _blank()
    p = str(path or "").strip()
    if not p:
        out["errors"].append("没有给 .task 文件路径")
        return out
    if not os.path.isfile(p):
        out["errors"].append(f"找不到任务文件：{p}")
        return out
    try:
        with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
            raw_lines = f.read().splitlines()
    except OSError as e:
        out["errors"].append(f"读取失败：{e}")
        return out

    lines = [ln for ln in raw_lines if not _is_comment(ln)]

    # ── 阶段 1：头部 ────────────────────────────────────────
    body, body_start = [], len(lines)
    header_open = True
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            # 空行：头部还没开始时跳过；已经开始头部就先当作"分隔"
            if header_open:
                continue
            break
        if s == "---":
            body_start = i + 1
            break
        m = _RE_HEADER.match(s)
        if not header_open or not m:
            body_start = i
            break
        key = m.group(1).strip().lower()
        val = m.group(2).strip()
        if key in _HEADER_KEYS:
            _apply_header(out, key, val)
        # 认不出的 key（含正文字符串恰好带冒号）当正文起点
        else:
            body_start = i
            break
    body = lines[body_start:]

    # ── 阶段 2：正文 ────────────────────────────────────────
    for ln in body:
        if not ln.strip():
            continue
        if _leading_spaces(ln) >= 2 and out["steps"]:
            cont = ln.strip()
            out["steps"][-1] = (out["steps"][-1] + " " + cont).strip()
            continue
        text = _strip_marker(ln)
        if text:
            out["steps"].append(text)

    # ── 阶段 3：校验 ────────────────────────────────────────
    if not out["steps"]:
        out["errors"].append("任务文件里一个子任务都没有（正文需要每行一个子任务）")
        return out
    limit = _max_steps()
    if len(out["steps"]) > limit:
        out["errors"].append(
            f"子任务太多：{len(out['steps'])} 个，上限 {limit} 个"
            f"（config.BATCH_MAX_STEPS）。请拆成多个 .task 文件。")
    return out


def _apply_header(out, key, val):
    """把一条头部键值写进结果。非法值只记警告，不否决整份文件。"""
    if key == "task":
        out["task"] = val
    elif key == "on_error":
        v = val.lower()
        if v in _ON_ERROR_VALUES:
            out["on_error"] = v
        elif v:
            out["errors"].append(
                f"on_error 只能是 {'/'.join(_ON_ERROR_VALUES)}，收到 {val!r}，"
                f"已按 abort 处理")
            out["on_error"] = "abort"
    elif key == "confirm":
        v = val.lower()
        if v in _CONFIRM_VALUES:
            out["confirm"] = v
        elif v:
            out["errors"].append(
                f"confirm 只能是 {'/'.join(_CONFIRM_VALUES)}，收到 {val!r}，"
                f"已按 normal 处理")
            out["confirm"] = "normal"
    elif key == "retry":
        try:
            out["retry"] = max(0, min(int(val), 10))
        except (TypeError, ValueError):
            if val:
                out["errors"].append(f"retry 必须是整数，收到 {val!r}，已按 0 处理")
    elif key == "session":
        out["session"] = val


def _max_steps():
    """取上限。配置模块出问题也不让解析崩（回退 50）。"""
    try:
        return max(1, int(getattr(config, "BATCH_MAX_STEPS", 50) or 50))
    except Exception:                                   # noqa: BLE001
        return 50


def render_plan(parsed):
    """把解析结果渲染成人看的计划文本（`--dry-run` / `show` 用）。"""
    p = parsed if isinstance(parsed, dict) else _blank()
    steps = list(p.get("steps") or [])
    errs = list(p.get("errors") or [])
    on_error = p.get("on_error") or "abort"
    retry = int(p.get("retry") or 0)
    lines = []
    lines.append("批量任务计划" + ("" if not p.get("task") else "：" + str(p["task"])))
    lines.append("-" * 46)
    lines.append(f"子任务数 ：{len(steps)}"
                 + (f"（上限 {_max_steps()}）" if steps else ""))
    lines.append(f"出错处理 ：{on_error}"
                 + (f"（最多重试 {retry} 次）" if on_error == "retry" else ""))
    lines.append(f"确认级别 ：{p.get('confirm') or 'normal'}"
                 + ("（执行前需要二次确认）"
                    if (p.get("confirm") or "") == "high" else ""))
    if p.get("session"):
        lines.append(f"会话     ：{p['session']}")
    lines.append("")
    for i, s in enumerate(steps, 1):
        lines.append(f"{i:>3}. {s}")
    if errs:
        lines.append("")
        lines.append("问题：")
        for e in errs:
            lines.append("  ! " + str(e))
    if not steps and not errs:
        lines.append("(没有任何子任务)")
    return "\n".join(lines)
