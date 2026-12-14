# -*- coding: utf-8 -*-
"""压缩事实守卫（2026-11-03）：摘要丢事实时**补回**，而不是悄悄丢。

背景：`compact_history` 已有 pins（结论钉住）与 directives（用户明确指令）机制，
但模型摘要仍可能漏掉**可校验的事实**——文件路径、异常类名。这些一旦丢了，
后续回合会"忘记改的是哪个文件/报的什么错"。

本模块（纯规则、可离线验证）：
  · `extract_facts(messages)`：从旧段抽可校验事实（路径 / 异常类名）；
  · `verify(summary_text, facts)`：检查摘要是否保留（归一化：斜杠、大小写）；
  · `compensate(summary_text, lost)`：把丢失事实以
    「[压缩保留事实 · 自动补回]」追加进摘要（不静默丢）。
只在有丢失时补，不改变"摘要完全保住事实"的正常路径。
"""
from __future__ import annotations

import re

#: 文件路径：带扩展名、至少一个路径分隔符或盘符（避免把普通单词当文件）
_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/])?(?:[\w.\-]+[\\/])+[\w.\-]+\."
    r"(?:py|md|toml|json|jsonl|js|ts|tsx|vue|css|html|bat|sh|ps1|cmd|"
    r"txt|yaml|yml|ini|cfg|db|sqlite|exe|log|zip|tar|gz)\b")
#: 异常类名（如 ValueError / HTTPError / WinError 10061）
_ERR_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]*(?:Error|Exception|Timeout|Warning))\b")
#: 报错行（用来摘异常类名与短签名）
_ERR_LINE_HINTS = ("Traceback", "异常", "失败", "报错", "Error", "Exception")
MAX_FACTS = 40


def _text_of(m):
    c = m.get("content") if isinstance(m, dict) else None
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(str(b.get("text", "")) for b in c if isinstance(b, dict))
    return "" if c is None else str(c)


def _norm(text):
    return str(text or "").replace("\\", "/").strip().lower()


def extract_facts(messages):
    """从消息里抽可校验事实：[{kind:"path"|"error", text, norm}]（去重、限量）。"""
    out, seen = [], set()

    def _add(kind, text):
        t = str(text or "").strip()
        n = _norm(t)
        if not t or len(t) > 240 or n in seen:
            return
        seen.add(n)
        out.append({"kind": kind, "text": t, "norm": n})
        return len(out) < MAX_FACTS

    for m in messages or []:
        if not isinstance(m, dict):
            continue
        txt = _text_of(m)
        if not txt:
            continue
        for mt in _PATH_RE.finditer(txt):
            if not _add("path", mt.group(0)):
                break
        for line in txt.splitlines():
            if not any(h in line for h in _ERR_LINE_HINTS):
                continue
            for mt in _ERR_RE.finditer(line):
                if not _add("error", mt.group(1)):
                    break
        if len(out) >= MAX_FACTS:
            break
    return out[:MAX_FACTS]


def verify(summary_text, facts):
    """检查摘要保留哪些事实：{"kept":[...], "lost":[...]}（norm 比对）。"""
    hay = _norm(summary_text)
    kept, lost = [], []
    for f in facts or []:
        (kept if f["norm"] in hay else lost).append(f)
    return {"kept": kept, "lost": lost}


def compensate(summary_text, lost, limit=8):
    """把丢失事实补进摘要；返回 (新摘要, 实际补回的事实数)。"""
    miss = [f for f in (lost or []) if f.get("kind") in ("path", "error")][:limit]
    if not miss:
        return summary_text, 0
    lines = [summary_text or "", "", "[压缩保留事实 · 自动补回]"]
    for f in miss:
        lines.append("- %s" % f["text"])
    return "\n".join(lines).strip(), len(miss)
