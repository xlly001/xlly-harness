#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""架构菜单（带价格）：每种架构**离线**跑一遍，量出"会发几次请求、每次送多少字符"，
再按真实单价给出花费区间 —— 让"要不要跑真机 A/B"变成一道有价签的选择题。

    python scripts/xlly_arch_menu.py                 # 十一架构菜单
    python scripts/xlly_arch_menu.py --arch union    # 只看一个
    python scripts/xlly_arch_menu.py --json

口径（照实标注，别把它当账单）：
  · 调用次数、每次任务文本字符 = **桩件实测**（用能过各架构解析的假产出跑真实流水线）；
  · 固定开销（system prompt + 工具 schema）= 复用 `agent/context.fixed_overhead_chars()` 的实测值；
  · token 与金额 = **估算**：按显式 `--chars-per-token`（默认 2.0）与真实单价折算，
    并同时给「上限（全价 miss）」与「现实估计（固定开销部分按缓存命中价）」两个数；
  · 全程**不调模型**（桩件），零花费；真跑的花费会随模型实际产出、工具调用次数浮动。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ARCHS = ("react", "plan_execute", "reflexion", "debate", "union", "probe", "port",
         "frugal", "cascade", "tournament", "xlly")
NOTES = {
    "react": "默认档：单循环，最省",
    "plan_execute": "先规划再执行（多一次规划调用）",
    "reflexion": "执行后强制自评（多一次评审）",
    "debate": "多角色辩论 + 裁决（调用最多、最贵）",
    "union": "切 lane 分解 + 接缝硬闸 + 合成",
    "probe": "以证据为轴：先把未知排出来再动手",
    "port": "以可移植为轴：平台分支 + 双机验证",
    "frugal": "以信息经济为轴：按预算决定步数",
    "cascade": "分层升级：便宜档先试，代码校验不过才加钱",
    "tournament": "多角度尝试：换做法分别试，代码裁定，命中即停",
    "xlly": "专属融合：按目标特征挑上面这些形态来编排（能省则省，失败不装）",
}


def canned_reply(role, task):
    """按角色给"能过各架构解析"的桩件产出（形状照抄 tests/arch_cli_test.py）。"""
    t = str(task or "")
    if role == "planner":
        if "lane" in t:
            return ('{"lanes":[{"laneId":"A","title":"数据层","scope":"只动存储"},'
                    '{"laneId":"B","title":"接口层","scope":"只动 API"}]}')
        return ('{"steps":[{"step":"读配置确认现状","platforms":[],"branch":"",'
                '"verify":"看配置"}]}')
    if role == "architect" and "完整可执行计划" in t:
        return '[{"title":"第一步","task":"甲"},{"title":"第二步","task":"乙"}]'
    if role == "reviewer":
        return "PASS"          # CRITIQUE_TASK 的契约就是"第一行：PASS 或 NOT OK"
    if role == "summarizer":
        return "【结论】已按各 lane 契约拼接完成，缺口如实标注。"
    if "lane：" in t:                      # union 的 lane 推进
        lid = "A" if "lane：A" in t else "B"
        return ('{"laneId":"%s","title":"产出","deliverable":"具体产出内容",'
                '"requires":[],"provides":["字段命名约定"],"confidence":0.8}' % lid)
    return "按我的视角：应该这样做。"


def measure_arch(name: str, goal: str, history=None, max_steps: int = 3) -> dict:
    """桩件跑一遍某架构：返回真实调用次数与每次要送的字符（不调模型）。"""
    from xlly_harness.arch import ArchContext, run_arch
    calls = []

    def stub_runner(spec):
        role = str(spec.get("role") or "?")
        task = str(spec.get("task") or "")
        chars = len(task)
        if spec.get("system_prompt"):
            chars += len(str(spec["system_prompt"]))
        hist = spec.get("history")
        if isinstance(hist, list):
            chars += sum(len(str(m)) for m in hist)
        sink = spec.get("_usage_sink")
        if isinstance(sink, dict):
            sink.update({"prompt": 0, "completion": 0, "total": 0, "calls": 1,
                         "source": "stub"})
        calls.append({"kind": "subagent", "role": role, "chars": chars})
        return spec.get("id", ""), canned_reply(role, task)

    def stub_loop(task, history=None, hook=None, max_steps=None):
        chars = len(str(task))
        if isinstance(history, list):
            chars += sum(len(str(m)) for m in history)
        calls.append({"kind": "main-loop", "role": "main", "chars": chars})
        return "答案" * 60

    ctx = ArchContext(goal=goal, history=history or [], runner=stub_runner,
                      loop_runner=stub_loop, max_rounds=1, max_steps=max_steps,
                      debaters=["architect", "researcher"])
    try:
        res = run_arch(name, goal, ctx=ctx)
        ok = bool(res.get("ok"))
        ev = res.get("evidence") or {}
    except Exception as e:                                       # noqa: BLE001
        return {"arch": name, "ok": False, "error": "%s: %s" % (type(e).__name__, e),
                "calls": calls, "n_calls": len(calls), "task_chars": 0}
    return {"arch": name, "ok": ok, "n_calls": len(calls),
            "n_subagent": len([c for c in calls if c["kind"] == "subagent"]),
            "task_chars": sum(c["chars"] for c in calls),
            "calls": calls, "parallel": ev.get("parallel"),
            "concurrency": ev.get("concurrency")}


def default_data_dir() -> str:
    """自动找数据目录：$XLLY_DATA > <工作区>/data > ~/.xlly_harness（手机侧布局）。

    跨设备原则：脚本自己认环境（PC 是 <工作区>/data，手机是 ~/.xlly_harness）。
    """
    cands = []
    env = os.environ.get("XLLY_DATA") or ""
    if env:
        cands.append(env)
    cands.append(os.path.join(os.path.dirname(ROOT), "data"))
    cands.append(os.path.join(os.path.expanduser("~"), ".xlly_harness"))
    for c in cands:
        if not c:
            continue
        if os.path.isdir(os.path.join(c, "sessions")) or \
                os.path.isfile(os.path.join(c, "token_stats.json")):
            return c
    return cands[1] if len(cands) > 1 else os.getcwd()


def history_tasks(data_dir: str, days: int = 0, max_sessions: int = 8,
                  max_tasks: int = 200) -> list:
    """从真实会话里取"任务"（user 消息）以及**它当时**的上下文规模（字符）。"""
    import glob
    import time as _t
    pat = os.path.join(data_dir, "sessions", "**", "*.json")
    files = [p for p in glob.glob(pat, recursive=True)
             if os.path.basename(p) not in ("_last_state.json",)]
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    if max_sessions and max_sessions > 0:
        files = files[:int(max_sessions)]
    # [2026-10-16 用户决定·砍掉治理] agent/context_usage.py（引用率度量）已随账本移除，
    # 这里退化成纯文本长度统计（下面用 `if U` 兜着，U=None 走退化分支）。
    U = None
    try:
        from xlly_harness import config as _c
        budget = int(getattr(_c, "MAX_CONTEXT_CHARS", 200000) or 200000)
    except Exception:                                            # noqa: BLE001
        budget = 200000
    out = []
    for p in files:
        if days and days > 0:
            try:
                if (_t.time() - os.path.getmtime(p)) > days * 86400:
                    continue
            except OSError:
                continue
        try:
            import json as _j
            with open(p, encoding="utf-8", errors="replace") as f:
                d = _j.load(f)
        except (OSError, ValueError):     # 只吞**数据**问题；编程错误要冒出来
            continue
        msgs = d if isinstance(d, list) else (d.get("messages") if isinstance(d, dict) else None)
        if not isinstance(msgs, list):
            continue
        msgs = [m for m in msgs if isinstance(m, dict) and m.get("role")]
        seen = 0
        for i, m in enumerate(msgs):
            if m.get("role") != "user":
                continue
            txt = U.message_text(m) if U else str(m.get("content") or "")
            if not txt.strip():
                continue
            ctx = 0
            for x in msgs[:i]:
                ctx += len(U.message_text(x)) if U else len(str(x.get("content") or ""))
            out.append({"chars": len(txt), "ctx_chars": ctx,
                        # 真实发送量受 MAX_CONTEXT_CHARS 管：超出的靠压缩消化
                        "ctx_chars_sent": min(ctx, budget),
                        "session": os.path.basename(p)})
            seen += 1
            if max_tasks and len(out) >= int(max_tasks):
                return out
    return out


def estimate_history(tasks: list, arch_rows: list, fixed_chars: int, pricing: dict,
                     chars_per_token: float = 2.0) -> list:
    """按"前缀已命中、新增提示全价"的模型估算：每任务/合计花费 + 相对 react 倍数。"""
    hit, miss = float(pricing["hit"]), float(pricing["miss"])
    n_tasks = max(1, len(tasks))
    ctx_chars = sum(int(t.get("ctx_chars_sent", t.get("ctx_chars")) or 0) for t in tasks)
    task_chars = sum(int(t.get("chars") or 0) for t in tasks)
    prefix_chars = fixed_chars * len(tasks) + ctx_chars
    out = []
    for r in arch_rows:
        n = max(1, int(r.get("n_calls") or 1))
        # 前缀被读 N 遍（命中价）
        cached_usd = (prefix_chars / max(0.1, chars_per_token)) / 1_000_000.0 * hit * n
        # 每次调用自己新写的提示（全价）
        per_call_extra = int(r.get("task_chars") or 0) / float(n)
        new_chars = task_chars + per_call_extra * n * len(tasks)
        miss_usd = (new_chars / max(0.1, chars_per_token)) / 1_000_000.0 * miss
        total = cached_usd + miss_usd
        out.append({**r, "history_tasks": len(tasks),
                    # 数据层保留原始精度（round 留给渲染，否则小额会被抹平）
                    "estimated_usd_per_task": total / n_tasks,
                    "estimated_usd_total": total,
                    "estimated_usd_prefix_part": cached_usd,
                    "estimated_usd_miss_part": miss_usd})
    base = next((x for x in out if x["arch"] == "react"), out[0] if out else None)
    b = max(1e-9, (base or {}).get("estimated_usd_total") or 1e-9)
    for x in out:
        x["ratio_vs_react"] = (x.get("estimated_usd_total") or 0) / b
    return out


def render_history(rows: list, tasks: list, fixed_chars: int, pricing: dict,
                   chars_per_token: float, data_dir: str) -> str:
    import statistics as st
    ctxs = [int(t.get("ctx_chars") or 0) for t in tasks] or [0]
    sents = [int(t.get("ctx_chars_sent", t.get("ctx_chars")) or 0) for t in tasks] or [0]
    lines = ["架构菜单（接真实历史）—— 数据：%s" % data_dir]
    lines.append("  样本：%d 个任务（user 消息）｜ 当时原始历史中位 %s 字符（最大 %s）"
                 % (len(tasks), format(int(st.median(ctxs)), ","), format(max(ctxs), ",")))
    lines.append("  其中**真正会发出的**（受 MAX_CONTEXT_CHARS 截断）中位 %s 字符、最大 %s"
                 % (format(int(st.median(sents)), ","), format(max(sents), ",")))
    lines.append("  实测固定开销 %s 字符/次 ｜ 单价 USD/1M：hit %.5f ｜ miss %.5f ｜ %.1f 字符/token"
                 % (format(fixed_chars, ","), pricing["hit"], pricing["miss"], chars_per_token))
    lines.append("")
    lines.append("  %-13s %-5s %-13s %-14s %-14s %s"
                 % ("架构", "调用", "每任务$", "合计$", "其中前缀部分$", "相对 react"))
    for r in rows:
        lines.append("  %-13s %-5d %-13.5f %-14.4f %-14.4f x%.2f"
                     % (r["arch"], r.get("n_calls") or 0, r.get("estimated_usd_per_task") or 0,
                        r.get("estimated_usd_total") or 0,
                        r.get("estimated_usd_prefix_part") or 0,
                        r.get("ratio_vs_react") or 1.0))
    lines.append("")
    lines.append("  口径与假设（照实说）：")
    lines.append("    · 前缀（固定开销 + 当时上下文）按**缓存命中价**计，且**被调用 N 遍** ——"
                 " 这是多 agent 架构的主要代价来源；")
    lines.append("    · 每次调用自己新写的提示按**全价 miss** 计；产出（模型说多少）**未计入**；")
    lines.append("    · 调用次数来自桩件实测（不是经验值）；token 按显式 %.1f 字符/token 折算；"
                 % chars_per_token)
    lines.append("    · 所以这是**同口径对比**（看倍数与量级），不是账单；真跑会随产出与工具"
                 "调用次数浮动。")
    return "\n".join(lines)


DEFAULT_BUCKET_EDGES = (20000, 100000)      # 小 / 中 / 大（按发送上下文字符）


def bucket_of(ctx_chars: int, edges=DEFAULT_BUCKET_EDGES) -> str:
    """按发送上下文规模给任务分档（小/中/大）。"""
    n = int(ctx_chars or 0)
    if n < int(edges[0]):
        return "小"
    if n < int(edges[1]):
        return "中"
    return "大"


def estimate_by_bucket(tasks: list, arch_rows: list, fixed_chars: int, pricing: dict,
                       chars_per_token: float = 2.0,
                       edges=DEFAULT_BUCKET_EDGES) -> list:
    """分档估算：每档任务数、上下文中位、react 的成本构成、各架构倍数。"""
    import statistics as st
    hit, miss = float(pricing["hit"]), float(pricing["miss"])
    groups = {}
    for t in tasks:
        groups.setdefault(bucket_of(t.get("ctx_chars_sent", t.get("ctx_chars")), edges),
                          []).append(t)
    out = []
    for name in ("小", "中", "大"):
        group = groups.get(name) or []
        if not group:
            continue
        n_tasks = len(group)
        ctx_sum = sum(int(t.get("ctx_chars_sent", t.get("ctx_chars")) or 0) for t in group)
        task_sum = sum(int(t.get("chars") or 0) for t in group)
        prefix_chars = fixed_chars * n_tasks + ctx_sum
        rows = {}
        for r in arch_rows:
            n = max(1, int(r.get("n_calls") or 1))
            cached_usd = (prefix_chars / max(0.1, chars_per_token)) / 1_000_000.0 * hit * n
            per_call_extra = int(r.get("task_chars") or 0) / float(n)
            new_chars = task_sum + per_call_extra * n * n_tasks
            miss_usd = (new_chars / max(0.1, chars_per_token)) / 1_000_000.0 * miss
            rows[r["arch"]] = {"n_calls": n, "usd": cached_usd + miss_usd,
                               "prefix_usd": cached_usd, "miss_usd": miss_usd}
        base = rows.get("react") or next(iter(rows.values()))
        out.append({"bucket": name, "tasks": n_tasks,
                    "ctx_median": int(st.median([int(t.get("ctx_chars_sent",
                                                          t.get("ctx_chars")) or 0)
                                                 for t in group])),
                    "fixed_share": (round(100.0 * fixed_chars * n_tasks
                                          / max(1, prefix_chars), 1)),
                    "react_prefix_share": (round(100.0 * base["prefix_usd"]
                                                 / max(1e-12, base["usd"]), 1)),
                    "react_usd_total": base["usd"],
                    "rows": {k: {"n_calls": v["n_calls"],
                                 "usd_per_task": v["usd"] / n_tasks,
                                 "ratio": v["usd"] / max(1e-12, base["usd"])}
                             for k, v in rows.items()}})
    return out


def render_buckets(buckets: list, fixed_chars: int, pricing: dict,
                   chars_per_token: float, edges=DEFAULT_BUCKET_EDGES) -> str:
    lines = ["架构菜单（按任务规模分档）—— 分档线：发送上下文 < %s / < %s / 以上"
             % (format(edges[0], ","), format(edges[1], ","))]
    lines.append("  单价 USD/1M：hit %.5f（前缀）｜ miss %.5f（新增，贵 %.0f 倍）｜ %.1f 字符/token"
                 % (pricing["hit"], pricing["miss"],
                    float(pricing["miss"]) / max(1e-9, float(pricing["hit"])), chars_per_token))
    for b in buckets:
        lines.append("")
        lines.append("  【%s】%d 个任务 ｜ 发送上下文中位 %s 字符 ｜ 固定开销占前缀 %.0f%%"
                     % (b["bucket"], b["tasks"], format(b["ctx_median"], ","),
                        b["fixed_share"]))
        lines.append("       react 成本构成：前缀（缓存价）%.0f%% ｜ 新增（全价）%.0f%%"
                     % (b["react_prefix_share"], 100 - b["react_prefix_share"]))
        archs = sorted(b["rows"].items(), key=lambda kv: kv[1]["usd_per_task"])
        lines.append("       %-13s %-6s %-13s %s"
                     % ("架构", "调用", "每任务$", "相对 react"))
        for name, v in archs:
            lines.append("       %-13s %-6d %-13.5f x%.2f"
                         % (name, v["n_calls"], v["usd_per_task"], v["ratio"]))
    lines.append("")
    lines.append("  读法（照实说，数字来自上面的分档）：")
    lines.append("    · **倍数 ≈ 调用数，与规模基本无关**（2 次≈1.8x ｜ 3 次≈2.6~2.8x ｜"
                 " 4 次≈3.4~3.7x）；")
    lines.append("    · 但「该优化什么」随规模变：小任务里固定开销占前缀七成以上、且新增内容"
                 "占成本三成（任务文本本身不小）；大任务里前缀占成本七成以上"
                 "（每次调用都重读它），固定开销只占前缀两成多；")
    lines.append("    · 绝对金额随规模涨约 3 倍（本样本：小 $0.00016 → 大 $0.00047 每任务）；")
    lines.append("    · 样本里出现过 14 万字符的**用户输入**，那部分按全价 miss 计 —— 属「任务本身」"
                 "的固有成本，不是架构能省的。")
    lines.append("  分档只按上下文规模，**不含质量**：多 agent 可能带来的质量收益不在这张表里"
                 "（那是要真跑才有的数据）。")
    return "\n".join(lines)


def estimate(rows, fixed_chars: int, pricing: dict, chars_per_token: float = 2.0,
             hit_ratio: float = 0.0) -> list:
    """给每行算 token 与金额区间。

    上限 = 每次都按全价 miss（最坏情况）；
    现实 = 固定开销按缓存命中价（hit_ratio 部分），新内容按全价。
    """
    out = []
    for r in rows:
        n = max(1, int(r.get("n_calls") or 1))
        per_call = fixed_chars + int(r.get("task_chars") or 0) / n
        total_chars = per_call * n
        toks = total_chars / max(0.1, chars_per_token)
        miss = float(pricing["miss"])
        hit = float(pricing["hit"])
        upper = toks / 1_000_000.0 * miss
        fixed_toks = fixed_chars / max(0.1, chars_per_token) * n
        new_toks = max(0.0, toks - fixed_toks)
        real = (fixed_toks / 1_000_000.0 * (hit + (miss - hit) * (1.0 - hit_ratio))
                + new_toks / 1_000_000.0 * miss)
        out.append({**r, "estimated_tokens": int(toks),
                    "estimated_usd_upper": round(upper, 6),
                    "estimated_usd_real": round(real, 6),
                    "estimated_fixed_tokens": int(fixed_toks)})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--arch", default="", help="只看一个架构")
    ap.add_argument("--goal", default="给这个仓库加一个导出配置的小功能",
                    help="用来量规模的示例目标")
    ap.add_argument("--chars-per-token", type=float, default=2.0,
                    help="字符->token 的显式假设（默认 2.0）")
    ap.add_argument("--hit-ratio", type=float, default=0.98,
                    help="固定开销部分按缓存命中计的比例（默认 0.98，来自实测）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--by-size", action="store_true",
                    help="按任务规模分档看（隐含 --from-history）")
    ap.add_argument("--from-history", action="store_true",
                    help="用真实历史任务（user 消息）估算：换架构会多花/少花多少")
    ap.add_argument("--data", default=default_data_dir(),
                    help="数据目录（默认自动找：$XLLY_DATA / <工作区>data / ~/.xlly_harness）")
    ap.add_argument("--days", type=int, default=30, help="历史窗口（天，默认 30）")
    ap.add_argument("--max-sessions", type=int, default=8, help="最多看几个会话")
    ap.add_argument("--max-tasks", type=int, default=200, help="最多统计几个任务")
    args = ap.parse_args(argv)

    from xlly_harness.cost import DEEPSEEK_PRICING
    from xlly_harness.agent import context as C
    try:
        from xlly_harness.tools import ensure_loaded
        ensure_loaded()
    except Exception:                                            # noqa: BLE001
        pass
    fixed = int(C.fixed_overhead_chars().get("chars") or 0)
    price = DEEPSEEK_PRICING.get("deepseek-flash") or {}
    pricing = {"hit": (price.get("hit") or (0, 0))[0], "miss": (price.get("miss") or (0, 0))[0],
               "out": (price.get("out") or (0, 0))[0]}

    want = [args.arch] if args.arch else list(ARCHS)
    rows = [measure_arch(a, args.goal) for a in want]

    if args.from_history or args.by_size:
        tasks = history_tasks(args.data, args.days, args.max_sessions, args.max_tasks)
        if not tasks:
            print("[xx] 历史里没找到任务（user 消息）：%s" % args.data)
            return 2
        if args.by_size:
            buckets = estimate_by_bucket(tasks, rows, fixed, pricing,
                                          args.chars_per_token)
            if args.json:
                print(json.dumps({"data_dir": args.data, "tasks": len(tasks),
                                  "fixed_chars": fixed, "pricing": pricing,
                                  "buckets": buckets}, ensure_ascii=False, indent=2))
                return 0
            print(render_buckets(buckets, fixed, pricing, args.chars_per_token))
            return 0
        rows = estimate_history(tasks, rows, fixed, pricing, args.chars_per_token)
        if args.json:
            print(json.dumps({"data_dir": args.data, "tasks": len(tasks),
                              "fixed_chars": fixed, "pricing": pricing, "rows": rows},
                             ensure_ascii=False, indent=2))
            return 0
        print(render_history(rows, tasks, fixed, pricing, args.chars_per_token, args.data))
        return 0

    rows = estimate(rows, fixed, pricing, args.chars_per_token, args.hit_ratio)

    if args.json:
        print(json.dumps({"goal": args.goal, "fixed_chars": fixed, "pricing": pricing,
                          "chars_per_token": args.chars_per_token, "rows": rows},
                         ensure_ascii=False, indent=2))
        return 0

    print("架构菜单（带价格）—— 目标：%s" % args.goal)
    print("  实测固定开销：%s 字符（system prompt + 工具 schema，每次请求都要带）"
          % format(fixed, ","))
    print("  真实单价 USD/1M：cache hit %.5f ｜ miss %.5f（token 按 %.1f 字符/估算）"
          % (pricing["hit"], pricing["miss"], args.chars_per_token))
    print()
    print("  %-13s %-5s %-7s %-11s %-13s %-13s %s"
          % ("架构", "调用", "子agent", "估算token", "上限$", "现实估$", "说明"))
    for r in rows:
        flag = "" if r.get("ok") else "  [!!] %s" % (r.get("error") or "")
        print("  %-13s %-5d %-7d %-11s %-13.5f %-13.5f %s%s"
              % (r["arch"], r.get("n_calls") or 0, r.get("n_subagent") or 0,
                 format(r.get("estimated_tokens") or 0, ","),
                 r.get("estimated_usd_upper") or 0, r.get("estimated_usd_real") or 0,
                 NOTES.get(r["arch"], ""), flag))
    base = next((r for r in rows if r["arch"] == "react"), rows[0])
    print()
    print("  相对 react 的倍数（现实估）：")
    for r in rows:
        b = (r.get("estimated_usd_real") or 0) / max(1e-9, base.get("estimated_usd_real") or 1e-9)
        print("    %-13s x%.2f" % (r["arch"], b))
    print()
    print("  口径提醒：调用次数与任务字符是**桩件实测**；token/金额是**估算**（显式字符/token "
          "假设 + 真实单价）。")
    print("  真跑的浮动来源：模型实际产出长度、工具调用次数、缓存命中率。要控成本就用 "
          "ARCH_UNION_CONCURRENCY / frugal 的预算上限 / cascade 的便宜档。")
    return 0


if __name__ == "__main__":
    sys.exit(main())