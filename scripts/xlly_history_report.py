#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""历史回填报告：拿**已有的真实数据**立刻回答"过去这些天，钱花在哪、什么最没被用到"。

为什么要它：`/ledger`（agent/context_ledger.py）从今天才开始记账，只能看未来；
而 `data/token_stats.json`、`data/cost.json`、`data/sessions/*.json` 里已经躺着一堆
真实历史。裁剪决策（要不要丢旧工具输出）需要的是**历史全量**的判断依据。

    python scripts/xlly_history_report.py                  # 最近 14 天
    python scripts/xlly_history_report.py --days 3 --top 5
    python scripts/xlly_history_report.py --json > r.json  # 机器可读

数据来源与口径（**照实标注，不混**）：
  · token/花费：`token_stats.json`（厂商 usage 累计）与 `cost.json`（官方导出校准）→ 真实值
  · 引用率：拿会话原文逐轮算（`agent/context_usage.py` 的 8 字符指纹口径）→ **保守下界**，
    同义改写会算成"没用到"，工具输出也可能在后续几轮才被用到
  · 全程只读、不联网、不调模型
"""
import argparse
import glob
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)


# ── [2026-10-16] 本地垫片：agent/context_usage.py 随「引用率/上下文成本账本」一起移除 ──
# 这个脚本原来借它两样东西：message_text / shingles（中性文本工具，口径照旧），
# 以及 usage_report（**引用率**——那属于被砍掉的治理层，这里如实返回"未统计"，不编数字）。
_SHINGLE_K = 8


def _norm_text(text) -> str:
    import re as _re
    s = _re.sub(r"\s+", "", str(text or ""))
    return _re.sub(r"[^\w\u4e00-\u9fff]+", "", s)


class _UsageShim:
    SHINGLE_K = _SHINGLE_K

    @staticmethod
    def shingles(text, k: int = _SHINGLE_K) -> set:
        s = _norm_text(text)
        if not s:
            return set()
        if len(s) <= k:
            return {s}
        return {s[i:i + k] for i in range(0, len(s) - k + 1)}

    @staticmethod
    def message_text(msg) -> str:
        if not isinstance(msg, dict):
            return str(msg or "")
        c = msg.get("content")
        if isinstance(c, list):
            c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
        out = str(c or "")
        for tc in (msg.get("tool_calls") or []):
            try:
                out += " " + str((tc.get("function") or {}).get("name") or "")
            except Exception:                                    # noqa: BLE001
                pass
        return out

    @staticmethod
    def enabled() -> bool:
        return False

    @staticmethod
    def usage_report(messages, answer, **kw) -> dict:
        return {"measured": False, "reason": "引用率度量已随治理层移除",
                "sent_chars": None, "useful_chars": None,
                "unused_chars": None, "unused_ratio": None, "top_unused": []}


U = _UsageShim()


def _load_json(path):
    """读 JSON；读不到就返回 None（绝不因为缺文件崩）。"""
    try:
        with io.open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                            # noqa: BLE001
        return None


def _num(v):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _fmt(n) -> str:
    try:
        return "{:,}".format(int(n))
    except (TypeError, ValueError):
        return str(n)


def _day_in_range(day: str, days: int) -> bool:
    if days <= 0:
        return True
    try:
        t = time.strptime(str(day)[:10], "%Y-%m-%d")
    except Exception:                                            # noqa: BLE001
        return True                        # 日期不认识的照留（宁可多报）
    return (time.time() - time.mktime(t)) <= days * 86400 + 86400


def collect_tokens(data_dir: str, days: int) -> dict:
    """厂商 token 统计（真实值）。"""
    d = _load_json(os.path.join(data_dir, "token_stats.json")) or {}
    tot = d.get("total") or {}
    by_day = {k: v for k, v in (d.get("by_day") or {}).items() if _day_in_range(k, days)}
    hit, miss = _num(tot.get("cache_hit")), _num(tot.get("cache_miss"))
    return {
        "total": {"prompt": _num(tot.get("prompt")), "completion": _num(tot.get("completion")),
                  "cache_hit": hit, "cache_miss": miss,
                  "cache_ratio": (round(100.0 * hit / (hit + miss), 1) if (hit + miss) else None)},
        "by_day": by_day,
        "by_session": d.get("by_session") or {},
        "by_model": d.get("by_model") or {},
        "updated": d.get("updated") or "",
        "available": bool(d),
    }


def collect_cost(data_dir: str, days: int) -> dict:
    """真实花费（cost.json：history 是历史每日，根上的 date/total_usd 是当天）。"""
    d = _load_json(os.path.join(data_dir, "cost.json")) or {}
    series = {}
    for row in (d.get("history") or []):
        if isinstance(row, dict) and row.get("date"):
            series[str(row["date"])[:10]] = float(row.get("total_usd") or 0)
    cur_date = str(d.get("date") or "")[:10]
    if cur_date:
        series[cur_date] = float(d.get("total_usd") or 0)     # 当天覆盖式写入，不重复累加
    series = {k: v for k, v in series.items() if _day_in_range(k, days)}
    return {"by_day": series, "sum_usd": round(sum(series.values()), 4),
            "calls": _num(d.get("calls")), "by_model": d.get("by_model") or {},
            "available": bool(d), "note": str(d.get("note") or "")}


def load_pricing(model: str = ""):
    """读真实定价表（返回 (模型名, {hit,miss,out}) 或 (None, None)）。

    表在 `xlly_harness/cost.py::DEEPSEEK_PRICING`，是官方导出校准过的（含缓存折扣）；
    读不到就返回 None —— 宁可说"没有定价表"，也不编单价。
    """
    try:
        from xlly_harness.cost import DEEPSEEK_PRICING as PR
    except Exception:                                            # noqa: BLE001
        return None, None
    if not PR:
        return None, None
    name = model or ""
    if name not in PR:
        name = "deepseek-flash" if "deepseek-flash" in PR else sorted(PR)[0]
    def _p(kind):
        v = PR[name].get(kind)
        if isinstance(v, (list, tuple)):
            v = v[0]
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    table = {"hit": _p("hit"), "miss": _p("miss"), "out": _p("out")}
    if any(v is None for v in table.values()):
        return None, None
    return name, table


def cost_breakdown(tokens: dict, pricing: dict) -> dict:
    """把累计 token 拆成 hit / miss / out 三块成本（USD）+ 占比 + 每 10k 单价。"""
    hit = _num((tokens or {}).get("cache_hit"))
    miss = _num((tokens or {}).get("cache_miss"))
    out = _num((tokens or {}).get("completion"))

    def usd(kind, n):
        return n / 1_000_000.0 * float(pricing[kind])

    c_hit, c_miss, c_out = usd("hit", hit), usd("miss", miss), usd("out", out)
    total = c_hit + c_miss + c_out
    return {"hit_tokens": hit, "miss_tokens": miss, "out_tokens": out,
            # 数据层保留原始精度：四舍五入是**展示**的事（渲染时用 %.4f/%.1f）
            "hit_usd": c_hit, "miss_usd": c_miss, "out_usd": c_out, "total_usd": total,
            "hit_share": (100.0 * c_hit / total) if total else None,
            "miss_share": (100.0 * c_miss / total) if total else None,
            "out_share": (100.0 * c_out / total) if total else None,
            "per_10k_hit": usd("hit", 10_000), "per_10k_miss": usd("miss", 10_000),
            "per_10k_out": usd("out", 10_000)}


def scan_sessions(data_dir: str, days: int, max_sessions: int = 30, top_unused: int = 5):
    """逐轮算引用率（**保守下界**）：送进去 vs 被本轮产出用到。"""
    pat = os.path.join(data_dir, "sessions", "**", "*.json")
    files = [p for p in glob.glob(pat, recursive=True)
             if os.path.basename(p) not in ("_last_state.json",)]
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    if max_sessions and int(max_sessions) > 0:          # 0 = 不限
        files = files[:int(max_sessions)]
    out = {"sessions": [], "turns": 0, "sent_chars": 0, "useful_chars": 0,
           "by_role": {}, "scanned_files": 0}
    for p in files:
        if not _day_in_range(time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(p))),
                             days):
            continue
        d = _load_json(p)
        msgs = d if isinstance(d, list) else (d.get("messages") if isinstance(d, dict) else None)
        if not isinstance(msgs, list):
            continue
        msgs = [m for m in msgs if isinstance(m, dict) and m.get("role")]
        if not msgs:
            continue
        out["scanned_files"] += 1
        f_sent = f_use = f_turns = 0
        for i, m in enumerate(msgs):
            if m.get("role") != "assistant" or not str(m.get("content") or "").strip():
                continue
            rep = U.usage_report(msgs[:i], m.get("content"))
            if not rep.get("measured"):
                continue
            f_turns += 1
            f_sent += _num(rep.get("sent_chars"))
            f_use += _num(rep.get("useful_chars"))
            for role, b in (rep.get("by_role") or {}).items():
                slot = out["by_role"].setdefault(str(role), {"chars": 0, "useful_chars": 0})
                slot["chars"] += _num(b.get("chars"))
                slot["useful_chars"] += _num(b.get("useful_chars"))
        if f_turns:
            out["sessions"].append({"file": os.path.basename(p), "turns": f_turns,
                                    "sent_chars": f_sent, "useful_chars": f_use,
                                    "unused_chars": max(0, f_sent - f_use)})
            out["turns"] += f_turns
            out["sent_chars"] += f_sent
            out["useful_chars"] += f_use
    out["sessions"].sort(key=lambda x: -x["sent_chars"])
    out["sessions"] = out["sessions"][:max(0, int(top_unused))]
    for slot in out["by_role"].values():
        slot["unused_chars"] = max(0, slot["chars"] - slot["useful_chars"])
        slot["unused_ratio"] = (round(100.0 * slot["unused_chars"] / slot["chars"], 1)
                                if slot["chars"] else None)
        # 两个比例都存下来：打印时贴错标签比不打印更糟（踩过一次）
        slot["useful_ratio"] = (round(100.0 * slot["useful_chars"] / slot["chars"], 1)
                                if slot["chars"] else None)
    out["unused_chars"] = max(0, out["sent_chars"] - out["useful_chars"])
    out["useful_ratio"] = (round(100.0 * out["useful_chars"] / out["sent_chars"], 1)
                           if out["sent_chars"] else None)
    return out


def restatement_report(data_dir: str, days: int, max_sessions: int = 8,
                       chars_per_token: float = 2.0) -> dict:
    """产出里有多少是"逐字复述已发过的内容"，并按**来源角色**归因（保守下界）。

    两种口径都给（写清楚，避免误读）：
      by_role          最近来源口径（partition）：每个重复指纹归给**最近一条**含它的
                       上下文消息 -> 各类之和 = 复述总量，直接回答"我主要在复述谁"；
      overlap_by_role  重合口径：产出与每一类上下文的指纹重合量，各类可重复计
                       （和会 >100%，这是正常的），看"哪类内容最容易被带出来"。
    金额字段一律 estimated_*（按显式 chars_per_token 假设估算，绝不混进实测字段）。
    """
    pat = os.path.join(data_dir, "sessions", "**", "*.json")
    files = [p for p in glob.glob(pat, recursive=True)
             if os.path.basename(p) not in ("_last_state.json",)]
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    if max_sessions and int(max_sessions) > 0:
        files = files[:int(max_sessions)]
    out = {"turns": 0, "out_chars": 0, "restated_chars": 0, "sessions": [],
           "scanned_files": 0, "chars_per_token": float(chars_per_token),
           "by_role": {}, "overlap_by_role": {}}
    for p in files:
        if not _day_in_range(time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(p))),
                             days):
            continue
        d = _load_json(p)
        msgs = d if isinstance(d, list) else (d.get("messages") if isinstance(d, dict) else None)
        if not isinstance(msgs, list):
            continue
        msgs = [m for m in msgs if isinstance(m, dict) and m.get("role")]
        if not msgs:
            continue
        out["scanned_files"] += 1
        roles = [str(m.get("role") or "?") for m in msgs]
        cache = {}                      # 每条消息的指纹只算一次（省 O(轮×消息) 重复）
        f_out = f_rest = f_turns = 0
        for i, m in enumerate(msgs):
            if roles[i] != "assistant":
                continue
            text = U.message_text(m)
            if not text.strip():
                continue
            own = U.shingles(text)
            if not own:
                continue
            for k in range(i):
                if k not in cache:
                    cache[k] = U.shingles(U.message_text(msgs[k]))
            ctx = set()
            for k in range(i):
                ctx |= cache[k]
            dup = own & ctx
            f_turns += 1
            f_out += len(text)
            if not dup:
                continue
            f_rest += int(len(text) * len(dup) / float(len(own)))
            # ① 最近来源口径：从最近往前，谁先含有就归谁
            attributed = set()
            for k in range(i - 1, -1, -1):
                hit = (dup - attributed) & cache[k]
                if not hit:
                    continue
                attributed |= hit
                slot = out["by_role"].setdefault(roles[k], {"shingles": 0, "chars": 0})
                slot["shingles"] += len(hit)
                slot["chars"] += int(len(text) * len(hit) / float(len(own)))
            # ② 重合口径：与每一类上下文的重合量（可重复计）
            for role in set(roles[:i]):
                same = set()
                for k in range(i):
                    if roles[k] == role:
                        same |= cache[k]
                hit = dup & same
                if hit:
                    slot = out["overlap_by_role"].setdefault(role,
                                                            {"shingles": 0, "chars": 0})
                    slot["shingles"] += len(hit)
                    slot["chars"] += int(len(text) * len(hit) / float(len(own)))
        if f_turns:
            out["sessions"].append({"file": os.path.basename(p), "turns": f_turns,
                                    "out_chars": f_out, "restated_chars": f_rest})
            out["turns"] += f_turns
            out["out_chars"] += f_out
            out["restated_chars"] += f_rest
    out["restated_ratio"] = (round(100.0 * out["restated_chars"] / out["out_chars"], 1)
                             if out["out_chars"] else None)
    out["sessions"].sort(key=lambda x: -x["restated_chars"])
    out["estimated_restated_tokens"] = int(out["restated_chars"] / max(0.1, chars_per_token))
    for bucket in (out["by_role"], out["overlap_by_role"]):
        for slot in bucket.values():
            slot["estimated_tokens"] = int(slot["chars"] / max(0.1, chars_per_token))
            slot["share"] = (round(100.0 * slot["chars"] / out["restated_chars"], 1)
                             if out["restated_chars"] else None)
    return out


DEFAULT_TOOLFILE_THRESHOLD = 4000      # 超过这么多字符的工具输出算"大"
DEFAULT_TOOLFILE_KEEP_LINES = 40       # 落盘后仍交给模型的前 N 行
DEFAULT_TOOLFILE_KEEP_CHARS = 4000     # ……再加一个字符上限（单行大输出靠它兜底）


def new_context_report(data_dir: str, days: int, max_sessions: int = 8,
                       threshold: int = DEFAULT_TOOLFILE_THRESHOLD,
                       keep_lines: int = DEFAULT_TOOLFILE_KEEP_LINES,
                       keep_chars: int = DEFAULT_TOOLFILE_KEEP_CHARS) -> dict:
    """每次调用"新读到"的内容按角色拆分 + 模拟"大工具输出落盘+引用"的节省。

    新读出 = 上一次 assistant 产出之后、到本次调用之前进来的消息（工具/用户）。
    模拟只按**字符**算（信息不丢：全文仍在盘上），金额由渲染层用真实单价乘。
    """
    pat = os.path.join(data_dir, "sessions", "**", "*.json")
    files = [p for p in glob.glob(pat, recursive=True)
             if os.path.basename(p) not in ("_last_state.json",)]
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    if max_sessions and int(max_sessions) > 0:
        files = files[:int(max_sessions)]
    out = {"turns": 0, "scanned_files": 0, "by_role": {},
           "big_tool_outputs": 0, "tool_total_chars": 0, "saved_chars": 0,
           "threshold": int(threshold), "keep_lines": int(keep_lines),
           "keep_chars": int(keep_chars)}
    for p in files:
        if not _day_in_range(time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(p))),
                             days):
            continue
        d = _load_json(p)
        msgs = d if isinstance(d, list) else (d.get("messages") if isinstance(d, dict) else None)
        if not isinstance(msgs, list):
            continue
        msgs = [m for m in msgs if isinstance(m, dict) and m.get("role")]
        if not msgs:
            continue
        out["scanned_files"] += 1
        prev_assistant = -1
        for i, m in enumerate(msgs):
            role = str(m.get("role") or "?")
            if role == "assistant":
                # 本次调用"新读到"的是 prev_assistant+1 .. i-1
                for k in range(prev_assistant + 1, i):
                    r2 = str(msgs[k].get("role") or "?")
                    txt = _msg_chars(msgs[k])
                    slot = out["by_role"].setdefault(
                        r2, {"msgs": 0, "chars": 0, "big": 0, "saved_chars": 0})
                    slot["msgs"] += 1
                    slot["chars"] += txt
                    if r2 == "tool":
                        out["tool_total_chars"] += txt
                        if txt >= int(threshold):
                            out["big_tool_outputs"] += 1
                            # 保留前 keep_lines 行的字符数（按平均行长估）
                            lines = _msg_text(msgs[k]).splitlines() or [""]
                            avg = max(1, len(_msg_text(msgs[k])) // max(1, len(lines)))
                            # "前 N 行" + "字符上限"取小：单行大输出靠后者兜底
                            keep = min(txt, int(keep_lines) * avg, int(keep_chars))
                            gain = max(0, txt - keep)
                            slot["big"] += 1
                            slot["saved_chars"] += gain
                            out["saved_chars"] += gain
                out["turns"] += 1
                prev_assistant = i
    out["tool_share_of_new"] = (round(100.0 * out["tool_total_chars"]
                                      / max(1, sum(v["chars"] for v in out["by_role"].values())), 1)
                                if out["by_role"] else None)
    return out


def _msg_text(m) -> str:
    return U.message_text(m)


def _msg_chars(m) -> int:
    return len(_msg_text(m))


def build(data_dir: str, days: int, top: int, with_usage: bool = True,
          max_sessions: int = 30, restate_sessions: int = 8, simulate: bool = False,
          tool_threshold: int = DEFAULT_TOOLFILE_THRESHOLD,
          tool_keep_lines: int = DEFAULT_TOOLFILE_KEEP_LINES,
          tool_keep_chars: int = DEFAULT_TOOLFILE_KEEP_CHARS) -> dict:
    tk = collect_tokens(data_dir, days)
    cost = collect_cost(data_dir, days)
    model_name, pricing = load_pricing()
    rep = {"range_days": days, "data_dir": data_dir, "tokens": tk, "cost": cost,
           "usage": None, "pricing_model": model_name, "pricing": pricing,
           "restatement": (restatement_report(data_dir, days,
                                              max_sessions=restate_sessions)
                           if with_usage else None),
           "new_context": (new_context_report(data_dir, days, max_sessions=restate_sessions,
                                              threshold=tool_threshold,
                                              keep_lines=tool_keep_lines,
                                              keep_chars=tool_keep_chars)
                           if simulate else None),
           "breakdown": (cost_breakdown(tk.get("total") or {}, pricing)
                         if pricing else None),
           "generated": time.strftime("%Y-%m-%d %H:%M:%S")}
    if with_usage:
        # 注意：扫描范围只由 max_sessions 决定，**不受 --top（显示条数）影响** ——
        # 否则同一数据范围会因显示参数不同而给出不同总量（实测踩过）。
        rep["usage"] = scan_sessions(data_dir, days, max_sessions=max_sessions)
        rep["usage"]["scanned_cap"] = int(max_sessions)
    return rep


def render(rep: dict, top: int = 8) -> str:
    tk, cost, use = rep["tokens"], rep["cost"], rep.get("usage")
    out = []
    out.append("XLLY 历史回填报告（最近 %d 天）" % rep["range_days"])
    out.append("  数据：%s ｜ 生成 %s" % (rep["data_dir"], rep["generated"]))
    out.append("")
    if not tk["available"]:
        out.append("  [无数据] 没读到 token_stats.json —— 这段没法算（不猜）")
    else:
        t = tk["total"]
        out.append("一、真实用量（厂商 usage 累计，来自 token_stats.json）")
        out.append("  prompt %s ｜ completion %s ｜ 缓存命中 %s"
                   % (_fmt(t["prompt"]), _fmt(t["completion"]),
                      "-" if t["cache_ratio"] is None else "%.1f%%" % t["cache_ratio"]))
        out.append("  按天（最近 %d 天有 %d 天）：" % (rep["range_days"], len(tk["by_day"])))
        for day, b in sorted(tk["by_day"].items())[-7:]:
            money = (cost["by_day"] or {}).get(day)
            out.append("    %-12s prompt %12s ｜ %s"
                       % (day, _fmt(b.get("prompt")),
                          ("$%.4f" % money) if money is not None else "花费无记录"))
    out.append("")
    if not cost["available"]:
        out.append("  [无数据] 没读到 cost.json（不猜花费）")
    else:
        out.append("二、真实花费（cost.json，官方导出校准）")
        out.append("  区间合计 $%.4f ｜ 最近一天 %s" % (
            cost["sum_usd"],
            ("$%.4f" % list(cost["by_day"].values())[-1]) if cost["by_day"] else "无"))
        if cost["by_model"]:
            for m, v in sorted(cost["by_model"].items(), key=lambda kv: -float(kv[1] or 0)):
                out.append("    %-20s $%.4f" % (m, float(v or 0)))
    out.append("")
    if not use:
        out.append("三、引用率：跳过（--no-usage）")
    elif not use["scanned_files"]:
        out.append("三、引用率：没有可统计的会话文件")
    else:
        cap = use.get("scanned_cap")
        out.append("三、引用率（逐轮算，**保守下界**）：%d 个会话 / %d 轮%s"
                   % (use["scanned_files"], use["turns"],
                      "" if not cap else "（扫描上限 %d 个，用 --sessions 调）" % cap))
        out.append("  送 %s 字符 ｜ 被本轮产出用到 %s（%s）｜ 未引用 %s"
                   % (_fmt(use["sent_chars"]), _fmt(use["useful_chars"]),
                      "-" if use["useful_ratio"] is None else "%.1f%%" % use["useful_ratio"],
                      _fmt(use["unused_chars"])))
        out.append("  按角色（未引用多的在前 —— 这些就是裁剪候选）：")
        for role, b in sorted(use["by_role"].items(),
                              key=lambda kv: -(kv[1].get("unused_chars") or 0))[:6]:
            out.append("    %-12s 送 %10s ｜ 用到 %9s（%5s）｜ 未引用 %10s（%5s）"
                       % (role, _fmt(b["chars"]), _fmt(b["useful_chars"]),
                          "-" if b.get("useful_ratio") is None
                          else "%.1f%%" % b["useful_ratio"],
                          _fmt(b["unused_chars"]),
                          "-" if b["unused_ratio"] is None
                          else "%.1f%%" % b["unused_ratio"]))
        out.append("  最贵的会话（前 %d）：" % min(top, len(use["sessions"])))
        for s in use["sessions"][:top]:
            ratio = (round(100.0 * s["useful_chars"] / s["sent_chars"], 1)
                     if s["sent_chars"] else None)
            out.append("    %-30s %4d 轮 ｜ 送 %10s ｜ 用到 %s"
                       % (s["file"][:30], s["turns"], _fmt(s["sent_chars"]),
                          "-" if ratio is None else "%.1f%%" % ratio))
    out.append("")
    bd, pr = rep.get("breakdown"), rep.get("pricing")
    if not bd:
        out.append("四、成本构成：读不到定价表（xlly_harness/cost.py 的 DEEPSEEK_PRICING）"
                   "—— 不编单价")
    else:
        out.append("四、成本构成（真实单价：%s，USD/1M：hit %.5f ｜ miss %.5f ｜ out %.5f）"
                   % (rep.get("pricing_model"), pr["hit"], pr["miss"], pr["out"]))
        out.append("  hit（缓存命中）$%.4f（%.0f%%）｜ miss（全价重读）$%.4f（%.0f%%）"
                   "｜ out（产出）$%.4f（%.0f%%）→ 合计 $%.4f"
                   % (bd["hit_usd"], bd["hit_share"] or 0, bd["miss_usd"],
                      bd["miss_share"] or 0, bd["out_usd"], bd["out_share"] or 0,
                      bd["total_usd"]))
        if cost.get("sum_usd"):
            diff = 100.0 * (bd["total_usd"] - cost["sum_usd"]) / max(cost["sum_usd"], 1e-9)
            out.append("  与 cost.json 记录 $%.4f 相差 %.1f%%（可能来自早期单价/其他模型/"
                       "官方口径差异 —— 只如实标出，不强行归因）"
                       % (cost["sum_usd"], diff))
        out.append("  单位成本：每 10k token —— 缓存前缀 $%.5f ｜ 全价重读 $%.5f ｜ 产出 $%.5f"
                   % (bd["per_10k_hit"], bd["per_10k_miss"], bd["per_10k_out"]))
        ratio = (bd["per_10k_out"] / bd["per_10k_hit"]) if bd["per_10k_hit"] else 0
        out.append("  **产出 token 比缓存前缀贵约 %.0f 倍**；全价重读比缓存前缀贵约 %.0f 倍。"
                   % (ratio, (bd["per_10k_miss"] / bd["per_10k_hit"])
                      if bd["per_10k_hit"] else 0))
        out.append("  杠杆（按每 10k token 收益排）—— 括号里是「值不值得做」：")
        out.append("    · 少产出废话/更简洁的回答：省 10k 输出 = $%.5f（**最值**）"
                   % bd["per_10k_out"])
        out.append("    · 减少每次新增上下文（工具输出更短、轮次更少）：省 10k 全价 = $%.5f"
                   "（值）" % bd["per_10k_miss"])
        out.append("    · 裁剪历史前缀：省 10k 缓存 token = $%.5f（**几乎可忽略**）"
                   "—— 我前几轮把重心放这里，是方向错了" % bd["per_10k_hit"])
        out.append("    · 换便宜档模型（用 flash 而非 pro）：按 miss/out 单价差整轮生效，"
                   "量级远大于上面三项")
    out.append("")
    rs = rep.get("restatement")
    if rs:
        out.append("五、复述率（产出里逐字重复已发过内容的比例 —— 保守下界）")
        if not rs.get("scanned_files") or not rs.get("out_chars"):
            out.append("  没有可统计的产出（跳过）")
        else:
            bd2 = rep.get("breakdown") or {}
            est_usd = ""
            if bd2 and rep.get("pricing"):
                est_usd = "｜估算浪费 $%.4f（按 %.1f 字符/token）" % (
                    rs["estimated_restated_tokens"] / 1_000_000.0
                    * float(rep["pricing"]["out"]), rs.get("chars_per_token") or 2.0)
            out.append("  %d 个会话 / %d 轮：产出 %s 字符，其中 **%s 字符是复述**（%.1f%%）%s"
                       % (rs["scanned_files"], rs["turns"], _fmt(rs["out_chars"]),
                          _fmt(rs["restated_chars"]), rs["restated_ratio"] or 0, est_usd))
            out.append("  复述最重的会话：")
            for x in (rs["sessions"] or [])[:5]:
                r = (100.0 * x["restated_chars"] / x["out_chars"]) if x["out_chars"] else 0
                out.append("    %-30s %4d 轮 ｜ 产出 %9s ｜ 复述 %6.1f%%"
                           % (x["file"][:30], x["turns"], _fmt(x["out_chars"]), r))
            out.append("  为什么它值得单独看：复述的字**已经按输入价付过一次**，又被按产出价"
                       "（约 200 倍）吐一遍；而且这是唯一能**不丢信息**就减掉的产出"
                       "（指令改成『引用位置，别复述原文』即可）。")
            by_role = rs.get("by_role") or {}
            if by_role:
                out.append("  按来源归因（**最近来源口径**，各类之和 = 复述总量）：")
                for role, b in sorted(by_role.items(), key=lambda kv: -(kv[1].get("chars") or 0)):
                    out.append("    %-12s 复述 %8s 字符（%5.1f%%）｜ 估 %s token"
                               % (role, _fmt(b.get("chars")), b.get("share") or 0,
                                  _fmt(b.get("estimated_tokens"))))
                top_role = max(by_role.items(), key=lambda kv: (kv[1].get("chars") or 0))
                out.append("    -> 主要在复述「%s」；要收敛优先针对它。" % top_role[0])
            ov = rs.get("overlap_by_role") or {}
            if ov:
                out.append("  重合口径（与各类上下文的指纹重合量，可重复计，和可能 >100%）：")
                out.append("    " + " ｜ ".join(
                    "%s %.1f%%（%s token）" % (r, b.get("share") or 0,
                                              _fmt(b.get("estimated_tokens")))
                    for r, b in sorted(ov.items(), key=lambda kv: -(kv[1].get("chars") or 0))))
            out.append("  口径提醒：逐字指纹口径**保守**（改写式复述不算），所以这是下界；"
                       "金额字段是 estimated_*（按显式字符/token 假设估算）。")
        out.append("")
    nc = rep.get("new_context")
    if nc:
        out.append("六、每次调用「新读到」的内容 + 落盘引用模拟（只算不改）")
        if not nc.get("turns"):
            out.append("  没有可统计的轮次（跳过）")
        else:
            out.append("  %d 个会话 / %d 轮：新增内容按角色（这些是**全价**读入的部分）"
                       % (nc["scanned_files"], nc["turns"]))
            for role, b in sorted(nc["by_role"].items(), key=lambda kv: -(kv[1].get("chars") or 0)):
                out.append("    %-12s %8s 字符 / %5d 条" % (role, _fmt(b["chars"]), b["msgs"]))
            out.append("  -> 工具输出占新增内容的 %s%%" % nc.get("tool_share_of_new"))
            saved = nc["saved_chars"]
            toks = int(saved / 2.0)
            usd = ""
            if rep.get("pricing"):
                usd = " ≈ $%.4f（全价 %.5f/1M）" % (toks / 1_000_000.0
                                                  * float(rep["pricing"]["miss"]),
                                                  float(rep["pricing"]["miss"]))
            out.append("  模拟：超过 %d 字符的工具输出（本次样本 %d 条）落盘，只交前 %d 行"
                       "（且不超过 %d 字符）+ 路径"
                       % (nc["threshold"], nc["big_tool_outputs"], nc["keep_lines"],
                          nc.get("keep_chars")))
            new_total = sum(v["chars"] for v in nc["by_role"].values())
            denom = ""
            if rep.get("pricing") and new_total:
                new_usd = (new_total / 2.0) / 1_000_000.0 * float(rep["pricing"]["miss"])
                pct = 100.0 * saved / max(1, new_total)
                denom = ("；对照：本样本新增内容合计 %s 字符 ≈ $%.4f（全价），"
                         "所以这条策略只省其中 %.1f%%" % (_fmt(new_total), new_usd, pct))
            out.append("    可省 %s 字符 ≈ %s token%s%s（**下界**：只算首次读入；"
                       "缓存前缀侧的省几乎为 0）" % (_fmt(saved), _fmt(toks), usd, denom))
            avg = new_total / max(1, nc["turns"])
            out.append("    为什么只省这么点：新增内容里工具输出占 %s%%，但它们**分散**在 %d 条里"
                       "（平均每条约 %.0f 字符），超过阈值的大输出只有 %d 条 —— "
                       "真正的量在「次数多」，不在「单条大」。"
                       % (nc.get("tool_share_of_new"), nc["by_role"].get("tool", {}).get("msgs", 0),
                          avg, nc["big_tool_outputs"]))
            out.append("    代价 / 风险（想清楚再决定）：① 信息没丢（全文在盘上），但模型默认"
                       "看不到全文，需要时得多跑一轮去读 —— 那轮本身也要花钱；")
            out.append("    ② 它触及项目规则「工具结果不许省略」，所以**必须由用户拍板**；")
            out.append("    ③ 阈值/保留行数可调（--tool-threshold / --tool-keep-lines）。")
        out.append("")
    out.append("口径与局限（照实说）")
    out.append("  · token/花费是**厂商与官方导出**的真值；引用率是本地按 8 字符指纹算的"
               "**保守下界**（同义改写算未用到、工具输出可能在后续轮次才被用到）")
    out.append("  · 因此「未引用比例」只能当**上界参考**：它指方向，不当裁剪配额")
    out.append("  · 本报告只读不写：不删任何东西；要不要裁、裁哪类，由你决定")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--days", type=int, default=14, help="最近多少天（默认 14；0=不限）")
    ap.add_argument("--top", type=int, default=8, help="列前几个会话（默认 8，仅影响显示）")
    ap.add_argument("--sessions", type=int, default=30,
                    help="最多扫描多少个会话算引用率（默认 30；0=不限）")
    ap.add_argument("--data", default=os.path.join(os.path.dirname(ROOT), "data"),
                    help="数据目录（默认 U盘 data/）")
    ap.add_argument("--no-usage", action="store_true", help="跳过会话引用率扫描（快）")
    ap.add_argument("--simulate", action="store_true",
                    help="额外算「大工具输出落盘+引用」能省多少（只算不改）")
    ap.add_argument("--tool-threshold", type=int, default=DEFAULT_TOOLFILE_THRESHOLD,
                    help="多大的工具输出算「大」（字符，默认 %d）" % DEFAULT_TOOLFILE_THRESHOLD)
    ap.add_argument("--tool-keep-lines", type=int, default=DEFAULT_TOOLFILE_KEEP_LINES,
                    help="落盘后仍交给模型的前 N 行（默认 %d）" % DEFAULT_TOOLFILE_KEEP_LINES)
    ap.add_argument("--tool-keep-chars", type=int, default=DEFAULT_TOOLFILE_KEEP_CHARS,
                    help="保留部分的字符上限（默认 %d；单行大输出靠它兜底）"
                         % DEFAULT_TOOLFILE_KEEP_CHARS)
    ap.add_argument("--restate-sessions", type=int, default=8,
                    help="复述率最多扫几个会话（默认 8；调大更准但更慢）")
    ap.add_argument("--json", action="store_true", help="输出 JSON（机器可读）")
    args = ap.parse_args(argv)

    if not os.path.isdir(args.data):
        print("[xx] 数据目录不存在：%s" % args.data)
        return 2
    rep = build(args.data, max(0, args.days), max(1, args.top),
                with_usage=not args.no_usage, max_sessions=max(0, args.sessions),
                restate_sessions=max(0, args.restate_sessions), simulate=args.simulate,
                tool_threshold=max(0, args.tool_threshold),
                tool_keep_lines=max(1, args.tool_keep_lines),
                tool_keep_chars=max(1, args.tool_keep_chars))
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(render(rep, top=max(1, args.top)))
    return 0


if __name__ == "__main__":
    sys.exit(main())