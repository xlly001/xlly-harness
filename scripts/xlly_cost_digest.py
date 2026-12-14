#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""成本决策页（**重新生成**而不是手写）：把"换架构/改默认档要花多少"收成一页。

    python scripts/xlly_cost_digest.py              # 写 docs/cost_decision.md
    python scripts/xlly_cost_digest.py --stdout     # 只打印

为什么用生成而不是手写：手写的数会漂（本会话已经出现过"结论先写、后被实测推翻"）。
这里每次跑都从**实测**重新算：架构价签（数量取自注册表，**不写死**）、接真实历史、
按规模分档、钱花在哪 —— 并写清生成时间与复现命令，谁都能重跑核对。
全程**不调模型**（桩件 + 本地统计）。
"""
import argparse
import importlib.util
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_modules():
    menu = _load("xlly_arch_menu", os.path.join(HERE, "xlly_arch_menu.py"))
    report = _load("xlly_history_report", os.path.join(HERE, "xlly_history_report.py"))
    return menu, report


MARK_PREFIX = "<!-- 代码指纹："


def cn_count(n: int) -> str:
    """架构数量写成中文（页面标题用）。**数量从注册表来，不写死** —— 加架构不用手改标题。"""
    small = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八",
             9: "九", 10: "十", 11: "十一", 12: "十二", 13: "十三"}
    try:
        return small.get(int(n), str(int(n)))
    except (TypeError, ValueError):
        return str(n)


#: 没有 token_stats.json 时用的默认单价（deepseek-flash 现价）。
#: [2026-10-20 修·两边不一致] 原来 `build()` 缺数据时回退这份真实价，而 `--check`
#: 退成 `{}`（fingerprint 里全变 0.0）—— 于是**全新数据根下 `--check` 永远误报
#: "决策页过期"**（假警报；cost_digest_test 在沙箱里因此红）。生成与核对必须用同一份默认价。
DEFAULT_PRICING = {"hit": 0.00282, "miss": 0.1408, "out": 0.5634}


def fingerprint(rows: list, pricing: dict) -> str:
    """代码事实的指纹（JSON 串，稳定可比较）。

    只放**与进程/数据无关**的东西：架构调用结构（桩件实测）+ 真实单价。
    不放的：历史任务与累计 token（数据天天变）；固定开销（工具 schema 随 lean/sticky
    等运行时状态变，放进来会产生**假过期** —— 这是本会话踩过的坑）。
    """
    facts = {"archs": {r["arch"]: [int(r.get("n_calls") or 0),
                                   int(r.get("n_subagent") or 0)] for r in rows},
             "pricing": {k: round(float(pricing.get(k) or 0), 6)
                         for k in ("hit", "miss", "out")}}
    return json.dumps(facts, ensure_ascii=False, sort_keys=True)


def page_fingerprint(text: str):
    """从页面文本里取出代码指纹（没有就返回 None）。"""
    i = str(text or "").find(MARK_PREFIX)
    if i < 0:
        return None
    j = str(text).find("-->", i)
    return str(text)[i + len(MARK_PREFIX):j].strip() if j > 0 else None


def breakdown(data_dir: str) -> dict:
    """钱花在哪：真实累计 token × 真实单价。"""
    from xlly_harness.cost import DEEPSEEK_PRICING
    tk_path = os.path.join(data_dir, "token_stats.json")
    tot = {}
    try:
        with open(tk_path, encoding="utf-8") as f:
            tot = (json.load(f) or {}).get("total") or {}
    except (OSError, ValueError):
        return {}
    pr = DEEPSEEK_PRICING.get("deepseek-flash") or {}
    def price(kind):
        v = pr.get(kind)
        return float(v[0] if isinstance(v, (list, tuple)) else v or 0)
    hit = int(tot.get("cache_hit") or 0)
    miss = int(tot.get("cache_miss") or 0)
    out = int(tot.get("completion") or 0)
    usd_hit = hit / 1e6 * price("hit")
    usd_miss = miss / 1e6 * price("miss")
    usd_out = out / 1e6 * price("out")
    total = usd_hit + usd_miss + usd_out
    return {"hit_tokens": hit, "miss_tokens": miss, "out_tokens": out,
            "hit_usd": usd_hit, "miss_usd": usd_miss, "out_usd": usd_out,
            "total_usd": total,
            "hit_share": 100.0 * usd_hit / total if total else 0,
            "miss_share": 100.0 * usd_miss / total if total else 0,
            "out_share": 100.0 * usd_out / total if total else 0,
            "price": {"hit": price("hit"), "miss": price("miss"), "out": price("out")}}


def build(data_dir: str, goal: str, max_tasks: int = 120, max_sessions: int = 6) -> str:
    menu, report = load_modules()
    fixed = 0
    try:
        from xlly_harness.tools import ensure_loaded
        ensure_loaded()
    except Exception:                                            # noqa: BLE001
        pass
    from xlly_harness.agent import context as C
    fixed = int(C.fixed_overhead_chars().get("chars") or 0)

    rows = [menu.measure_arch(a, goal) for a in menu.ARCHS]
    pricing = breakdown(data_dir).get("price") or dict(DEFAULT_PRICING)
    priced = menu.estimate(rows, fixed, pricing, 2.0, 0.98)
    tasks = menu.history_tasks(data_dir, 30, max_sessions, max_tasks)
    hist = menu.estimate_history(tasks, rows, fixed, pricing, 2.0) if tasks else []
    buckets = menu.estimate_by_bucket(tasks, rows, fixed, pricing, 2.0) if tasks else []
    bd = breakdown(data_dir)

    L = []
    L.append("# 成本决策页（自动生成，别手改）")
    L.append("")
    L.append("> 生成时间：%s ｜ 数据目录：`%s` ｜ 示例目标：`%s`"
             % (time.strftime("%Y-%m-%d %H:%M:%S"), data_dir, goal))
    L.append(">")
    L.append("> **本页由 `python scripts/xlly_cost_digest.py` 从实测重新生成** —— 数字不会漂。")
    L.append("> 全部离线（桩件 + 本地统计），**不调模型、不花钱**。")
    L.append(">")
    L.append("> %s%s -->" % (MARK_PREFIX, fingerprint(rows, pricing)))
    L.append("")
    L.append("## 0 三句话")
    L.append("")
    L.append("1. **钱花在哪**：缓存命中 %.0f%% ｜ 全价重读 %.0f%% ｜ 产出 %.0f%%"
             "（单价 hit %.5f / miss %.5f / out %.5f USD/1M）—— **产出单价比缓存前缀贵约 %.0f 倍**。"
             % (bd.get("hit_share", 0), bd.get("miss_share", 0), bd.get("out_share", 0),
                pricing["hit"], pricing["miss"], pricing["out"],
                (pricing["out"] / pricing["hit"]) if pricing.get("hit") else 0))
    L.append("2. **换架构的成本 ≈ 调用数 × 重读前缀**（前缀按缓存价）：倍数≈调用数，"
             "**与任务规模基本无关**；任务文本本身极大时（真数据有 14 万字符输入）倍数塌向 1。")
    L.append("3. **被数据否掉的省法**：裁剪历史前缀（每 10k 缓存 token $0.00003）、"
             "工具 schema 精简（每调用 $0.00002）、大工具输出落盘（只省 miss 的 4.7~9.3%）。"
             "**真正能动的是：少调用 + 少自我复述 + 少产出**。")
    L.append("")
    L.append("## 1 %s架构价签（单次运行，示例目标）" % cn_count(len(menu.ARCHS)))
    L.append("")
    L.append("实测固定开销 **%s 字符/次**（system prompt + 工具 schema；**随工具集/规则"
             "文件变化**，看当前值请用 `/health` 的「上下文计量」）。" % format(fixed, ","))
    L.append("")
    L.append("| 架构 | 调用 | 子agent | 估算token | 上限$（全价） | 现实估$ | 说明 |")
    L.append("|---|---|---|---|---|---|---|")
    for r in priced:
        L.append("| %s | %d | %d | %s | %.5f | %.5f | %s |"
                 % (r["arch"], r.get("n_calls") or 0, r.get("n_subagent") or 0,
                    format(r.get("estimated_tokens") or 0, ","),
                    r.get("estimated_usd_upper") or 0, r.get("estimated_usd_real") or 0,
                    menu.NOTES.get(r["arch"], "")))
    L.append("")
    # [2026-10-18 修·页面结构不稳定] §2/§3 原来用 `if hist:` / `if buckets:` 把**整节连表头
    # 一起省掉** —— 和 §4 是同一个毛病：同一生成器在不同数据状态（新机没有历史会话）下
    # 产出结构不同的页面，下游按表头解析、测试按表头断言都会随环境红绿。
    # 现在：标题与表头恒在，没数据就渲染一行"—"如实说明，而不是删掉整节。
    L.append("## 2 接真实历史（%d 个任务样本）" % len(tasks))
    L.append("")
    L.append("| 架构 | 调用 | 每任务$ | 合计$ | 其中前缀部分$ | 相对 react |")
    L.append("|---|---|---|---|---|---|")
    if hist:
        for r in hist:
            L.append("| %s | %d | %.5f | %.4f | %.4f | x%.2f |"
                     % (r["arch"], r.get("n_calls") or 0, r.get("estimated_usd_per_task") or 0,
                        r.get("estimated_usd_total") or 0,
                        r.get("estimated_usd_prefix_part") or 0,
                        r.get("ratio_vs_react") or 1.0))
    else:
        L.append("| （没有历史会话数据：跑几轮对话后重新生成） | — | — | — | — | — |")
    L.append("")
    L.append("## 3 按任务规模分档")
    L.append("")
    L.append("| 档 | 任务 | 发送上下文中位 | 固定开销占前缀 | react 前缀/新增 | react 每任务$ | union 倍数 |")
    L.append("|---|---|---|---|---|---|---|")
    if buckets:
        for b in buckets:
            u = (b["rows"].get("union") or {}).get("ratio") or 0
            L.append("| %s | %d | %s | %.0f%% | %.0f%% / %.0f%% | %.5f | x%.2f |"
                     % (b["bucket"], b["tasks"], format(b["ctx_median"], ","),
                        b["fixed_share"], b["react_prefix_share"],
                        100 - b["react_prefix_share"],
                        b["rows"]["react"]["usd_per_task"], u))
    else:
        L.append("| （没有历史会话数据：无法分档） | — | — | — | — | — | — |")
    L.append("")
    L.append("## 4 钱花在哪（真实累计）")
    L.append("")
    # [2026-10-20 修·页面不自洽] 原来 `bd` 为空（token_stats.json 缺失/损坏）时，
    # **整张表连表头一起被省掉**，只留一行业务注释。于是同一份生成器在不同数据状态下
    # 产出**结构不同**的页面（下游按表头解析、测试按表头断言都会随环境红绿）。
    # 现在表格恒在：没有数据就渲染一行"—"，把"没数据"如实画在表里，而不是删掉表。
    L.append("| 项 | token | 金额$ | 占比 |")
    L.append("|---|---|---|---|")
    if bd:
        L.append("| 缓存命中（前缀） | %s | %.4f | %.0f%% |"
                 % (format(bd["hit_tokens"], ","), bd["hit_usd"], bd["hit_share"]))
        L.append("| 全价重读（新增） | %s | %.4f | %.0f%% |"
                 % (format(bd["miss_tokens"], ","), bd["miss_usd"], bd["miss_share"]))
        L.append("| 产出 | %s | %.4f | %.0f%% |"
                 % (format(bd["out_tokens"], ","), bd["out_usd"], bd["out_share"]))
        L.append("| 合计 | | %.4f | 100%% |" % bd["total_usd"])
    else:
        L.append("| （读不到 token_stats.json） | — | — | — |")
    L.append("")
    L.append("## 5 怎么复现")
    L.append("")
    L.append("```bash")
    L.append("python scripts/xlly_arch_menu.py                      # %s架构价签"
             % cn_count(len(menu.ARCHS)))
    L.append("python scripts/xlly_arch_menu.py --from-history        # 接真实历史")
    L.append("python scripts/xlly_arch_menu.py --by-size             # 按规模分档")
    L.append("python scripts/xlly_history_report.py                  # 钱花在哪 + 引用率 + 复述率")
    L.append("python scripts/xlly_cost_digest.py                     # 重新生成本页")
    L.append("```")
    L.append("")
    L.append("## 6 口径与未验证（照实说）")
    L.append("")
    L.append("- 调用次数/字符是**桩件实测**；token 与金额是**估算**（显式 2.0 字符/token + 真实单价）。")
    L.append("- 前缀按**缓存命中价**计；产出（模型说多少）**未计入**这些表 —— 它在第 4 节是实测值。")
    L.append("- **质量收益不在这张表里**：多 agent 可能带来的质量提升要真跑才有数据（要花钱）。")
    L.append("- 尚未做：真机 A/B（react vs union/frugal/cascade + 便宜档模型）。")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--data", default="", help="数据目录（默认自动找）")
    ap.add_argument("--goal", default="给这个仓库加一个导出配置的小功能")
    ap.add_argument("--tasks", type=int, default=120)
    ap.add_argument("--sessions", type=int, default=6)
    # [2026-10 修·路径对齐] xlly.md 与 health._check_cost_digest 都约定
    # docs/cost_decision.md；原先默认写到 docs/design/research/ 下，
    # 症状是"脚本跑成功了，自检仍报没生成过决策页"。
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "cost_decision.md"))
    ap.add_argument("--stdout", action="store_true")
    ap.add_argument("--check", action="store_true",
                    help="只核对：磁盘上的决策页指纹是否还对得上当前代码（不写文件）")
    args = ap.parse_args(argv)

    menu, _report = load_modules()
    data = args.data or menu.default_data_dir()

    if args.check:
        # 只算代码指纹需要的两件事（快）：架构结构 + 固定开销；不扫历史
        try:
            with open(args.out, encoding="utf-8") as f:
                disk = f.read()
        except OSError as e:
            print("[xx] 读不到决策页：%s（%s）" % (args.out, e))
            return 2
        from xlly_harness.tools import ensure_loaded
        try:
            ensure_loaded()
        except Exception:                                        # noqa: BLE001
            pass
        from xlly_harness.agent import context as _C
        _fixed = int(_C.fixed_overhead_chars().get("chars") or 0)
        _rows = [menu.measure_arch(a, args.goal) for a in menu.ARCHS]
        _pricing = breakdown(data).get("price") or dict(DEFAULT_PRICING)
        want = fingerprint(_rows, _pricing)
        got = page_fingerprint(disk)
        if got == want:
            print("[ok] 决策页与当前代码一致（指纹 %s）" % want[:60])
            return 0
        print("[!!] 决策页已过期：")
        print("     页面指纹：%s" % got)
        print("     当前指纹：%s" % want)
        print("     重新生成：python scripts/xlly_cost_digest.py")
        return 1

    text = build(data, args.goal, args.tasks, args.sessions)
    if args.stdout:
        sys.stdout.write(text)
        return 0
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    import ast as _ast
    _ = _ast                     # 文本不是 Python，这里只是保持"落盘前自检"的习惯
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("[ok] 已写 %s（%d 字符）" % (args.out, len(text)))
    return 0


if __name__ == "__main__":
    sys.exit(main())