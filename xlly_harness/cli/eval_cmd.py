# -*- coding: utf-8 -*-
"""`xlly eval`：把「回答质量」变成可对比的数字（P0 评估闭环）。

用法（与《Agent 能力开发计划 2026-10-31》对齐）：

    xlly eval run                     跑全部评测用例（当前 35 条），报告落到 <数据根>/eval/
    xlly eval run --cases a,b         只跑指定 id
    xlly eval run --dry-run           只校验用例并列出，不调模型、不花钱
    xlly eval run --baseline          跑完写 <数据根>/eval/baseline.json
    xlly eval run --report 路径       指定报告路径
    xlly eval diff 旧.json 新.json    质量 Δ / 通过率 Δ / token Δ / 回退清单

退出码：
    0  跑完（或用例校验通过）        1  未达到 --min-pass 门槛 / 报告落盘失败
    2  用法错误、用例不合法          3  没有可用 API Key
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_NO_KEY = 3


def _signed(v, unit=""):
    if v is None:
        return "n/a"
    return "%+.2f%s" % (float(v), unit)


def _build_parser():
    p = argparse.ArgumentParser(
        prog="xlly eval",
        description="XLLY 能力评测：同一批任务跑两次，对比质量 Δ 与 token Δ。",
        epilog=("示例：xlly eval run --dry-run（先校验用例）；"
                "xlly eval run --baseline（落基线）；"
                "xlly eval diff data/eval/baseline.json data/eval/最新报告.json"))
    sub = p.add_subparsers(dest="cmd")

    r = sub.add_parser("run", help="跑用例并生成报告")
    r.add_argument("--cases", default="",
                   help="只跑指定 id（逗号分隔），也可传用例文件/目录")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--report", default="",
                   help="报告路径（默认 <数据根>/eval/日期-指纹.json）")
    g.add_argument("--baseline", action="store_true",
                   help="写入 <数据根>/eval/baseline.json")
    r.add_argument("--dry-run", action="store_true",
                   help="只加载并校验用例、列出清单，不调模型")
    r.add_argument("--max-cases", type=int, default=0, help="只跑前 N 条（默认全跑）")
    r.add_argument("--model", default="", help="覆盖本次评测使用的模型")
    r.add_argument("--llm-judge", action="store_true",
                   help="额外调用一次模型做判官（默认关；会多花钱）")
    r.add_argument("--orchestrate", action="store_true",
                   help="允许单机自编排（默认关：评测统一走 react，结果可对比）")
    r.add_argument("--json", action="store_true", help="把完整报告 JSON 打到 stdout")
    r.add_argument("--workdir", default="", help="沙箱根目录（默认系统临时目录）")
    r.add_argument("--keep-workdir", action="store_true", help="保留沙箱目录供排查")
    r.add_argument("--max-output-chars", type=int, default=2000,
                   help="报告里每条输出保留的字符数（默认 2000）")
    r.add_argument("--min-pass", type=float, default=None,
                   help="通过率低于该百分比时退出码 1（CI 用；默认不设门槛）")

    d = sub.add_parser("diff", help="对比两份报告")
    d.add_argument("base", help="旧报告 JSON")
    d.add_argument("new", help="新报告 JSON")
    d.add_argument("--json", action="store_true", help="输出 diff JSON")

    # [2026-11-03 评测驱动] 主动闸门离线固定夹具评测（不调模型、不联网）：
    # 改阈值前后跑同一夹具，看「误放行/误拦截/放行率」有没有变坏。
    pr = sub.add_parser("proactive", help="主动闸门固定夹具评测（离线、确定性）")
    pr.add_argument("--json", action="store_true", help="输出 JSON")
    pr.add_argument("--min-pass", type=float, default=None,
                    help="通过率低于该百分比时退出码 1（CI 用）")
    pr.add_argument("--report", default="",
                    help="报告路径；默认 <数据根>/eval/proactive-gate.json")
    pr.add_argument("--grid", action="append", default=[], metavar="DIM=V1,V2",
                    help="阈值扫描（可重复）：min_score / max_per_day / "
                         "min_interval_minutes，例如 --grid min_score=0.2,0.35,0.5")
    pr.add_argument("--update-baseline", action="store_true",
                    help="把本次指标存成基线（下次跑自动对比 Δ）")

    # [2026-11-03 评测驱动·记忆线] 记忆检索离线夹具：固定条目+查询 →
    # precision@k / recall@k / hit@k；改检索/扩展/排序逻辑前后跑同一夹具对比。
    mr = sub.add_parser("memory", help="记忆检索固定夹具评测（离线、确定性）")
    mr.add_argument("--k", type=int, default=5, help="取前 K 条（默认 5）")
    mr.add_argument("--json", action="store_true", help="输出 JSON")
    mr.add_argument("--min-precision", type=float, default=None,
                    help="macro precision 低于该值（0~1）时退出码 1（CI 用）")
    mr.add_argument("--report", default="",
                    help="报告路径；默认 <数据根>/eval/memory-recall.json")
    mr.add_argument("--update-baseline", action="store_true",
                    help="把本次指标存成基线（下次跑自动对比 Δ）")

    # [2026-11-03 评测驱动·压缩线] 摘要变体夹具：量化「补回前/后事实保留率」，
    # 防止 compact_guard 静默失效（机制有单测，这里给指标）。
    cp = sub.add_parser("compact", help="压缩事实保留夹具评测（离线、确定性）")
    cp.add_argument("--json", action="store_true", help="输出 JSON")
    cp.add_argument("--min-retention", type=float, default=None,
                    help="补回后事实保留率低于该百分比（0~100）时退出码 1")
    cp.add_argument("--report", default="",
                    help="报告路径；默认 <数据根>/eval/compact-quality.json")

    # [2026-11-03 评测驱动·统一入口] 一条命令跑全部离线评测，供 CI/日常回归：
    # 退出码 = 任一门槛不达标；--update-baseline 同时更新各套基线。
    al = sub.add_parser("all", help="跑全部离线评测（主动闸门 + 记忆检索 + 压缩）")
    al.add_argument("--json", action="store_true", help="输出 JSON")
    al.add_argument("--min-pass", type=float, default=None,
                    help="主动通过率与记忆 recall×100 均需 >= 该值（百分比）")
    al.add_argument("--update-baseline", action="store_true",
                    help="把本次各套指标都存成基线")
    al.add_argument("--report", default="",
                    help="报告路径；默认 <数据根>/eval/eval-all.json")
    # 供 `xlly eval --help` 拼出完整帮助：父解析器默认只列子命令，
    # 而文档零分叉检查（scripts/check_cli_docs.py）要看到 run/diff 的参数。
    p.sub_parsers = {"run": r, "diff": d, "proactive": pr, "memory": mr,
                     "compact": cp, "all": al}
    return p


def _full_help(parser=None) -> str:
    parser = parser or _build_parser()
    subs = getattr(parser, "sub_parsers", {}) or {}
    parts = [parser.format_help()]
    for name in ("run", "diff", "proactive", "memory", "compact", "all"):
        if name in subs:
            parts.append(subs[name].format_help())
    return "\n".join(parts)


def cmd_eval(argv, out=None, err=None) -> int:
    """`xlly eval` 入口；返回退出码（不调用 sys.exit，方便测试/嵌入）。"""
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    raw = list(argv or [])
    # `xlly eval --help`：父解析器的 --help 只列子命令，这里把 run/diff 的
    # 参数一起打出来（用户与文档检查都按「一条命令的完整用法」看待它）。
    if raw and all(a in ("-h", "--help") for a in raw):
        out.write(_full_help())
        return EXIT_OK
    parser = _build_parser()
    try:
        ns = parser.parse_args(raw)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else EXIT_USAGE
    if not ns.cmd:
        out.write(_full_help(parser))
        return EXIT_USAGE
    if ns.cmd == "run":
        return _cmd_run(ns, out, err)
    if ns.cmd == "proactive":
        return _cmd_proactive(ns, out, err)
    if ns.cmd == "memory":
        return _cmd_memory(ns, out, err)
    if ns.cmd == "compact":
        return _cmd_compact(ns, out, err)
    if ns.cmd == "all":
        return _cmd_all(ns, out, err)
    return _cmd_diff(ns, out, err)


# ── run ─────────────────────────────────────────────────────────
def _load_selected(ns):
    """加载 + 过滤用例；`--cases` 里若有不存在的路径/ID 直接报错。"""
    from ..eval.caselib import CaseError, load_cases, select_cases
    spec = str(ns.cases or "").strip()
    paths = []
    if spec:
        for part in [x.strip() for x in spec.split(",") if x.strip()]:
            if os.path.exists(part):
                paths.append(part)
    if paths:
        cases = load_cases(paths)
        if len(paths) < len([x for x in spec.split(",") if x.strip()]):
            raise CaseError("--cases 里混用了路径与 id；请只给路径或只给 id")
    else:
        cases = load_cases()
        cases = select_cases(cases, spec)
    if ns.max_cases and ns.max_cases > 0:
        cases = cases[:int(ns.max_cases)]
    return cases


def _print_case_list(cases, out):
    out.write("用例 %d 条（字段校验通过）：\n" % len(cases))
    for c in cases:
        out.write("  %-22s %-12s max_steps=%-3d %s\n"
                  % (c["id"], c["category"], c["max_steps"], c["task"][:44]))
    out.write("[ok] --dry-run：未执行、未调模型、未产生费用\n")


def _load_runtime(err):
    """加载配置与密钥；失败时给出可执行指引，不猜。"""
    try:
        from .. import config_loader, config as cfgmod
        cfg = config_loader.load()
        cfgmod.apply(cfg)
    except Exception as e:                                    # noqa: BLE001
        err.write("[!!] 读取配置失败：%s\n" % e)
        return EXIT_FAIL
    try:
        ok = bool(config_loader.ensure_api_key(interactive=False))
    except Exception:                                         # noqa: BLE001
        ok = False
    if not ok:
        err.write("[!!] 没有可用的 API Key：先跑 `xlly init` 或 `xlly model key <名字> <key>`\n")
        return EXIT_NO_KEY
    return EXIT_OK


def _eval_dir():
    from .. import config
    return os.path.join(config.ROOT_DIR, "eval")


def _report_path(ns, fingerprint):
    if ns.report:
        return os.path.abspath(ns.report)
    if ns.baseline:
        return os.path.join(_eval_dir(), "baseline.json")
    stamp = time.strftime("%Y%m%d-%H%M")
    return os.path.join(_eval_dir(), "%s-%s.json" % (stamp, fingerprint))


def _progress(err, total):
    def cb(case, result):
        err.write("[%d/%d] %-22s status=%-10s tokens=%-6d steps=%-3d %.1fs\n"
                  % (result.get("index") or 0, total, case["id"],
                     result.get("status") or "?", result.get("tokens") or 0,
                     result.get("steps") or 0,
                     (result.get("elapsed_ms") or 0) / 1000.0))
        err.flush()
    return cb


def _print_summary(records, summary, path, out):
    out.write("=== XLLY eval（%d 条）===\n" % summary["cases"])
    out.write("通过率 %.1f%%（%d/%d）｜平均质量 %.1f｜平均 token %.1f｜平均步数 %.2f｜平均用时 %.1fs\n"
              % (summary["pass_rate"], summary["passed"], summary["cases"],
                 summary["avg_quality"], summary["avg_tokens"],
                 summary["avg_steps"], summary["avg_elapsed_ms"] / 1000.0))
    for cat, b in sorted(summary.get("by_category", {}).items()):
        out.write("  %-12s %d/%d 通过｜质量 %.1f｜token %d\n"
                  % (cat, b["passed"], b["cases"], b["avg_quality"],
                     b["tokens"]))
    bad = [r for r in records if not r.get("passed")]
    if bad:
        out.write("未通过 %d 条：\n" % len(bad))
        for r in bad[:8]:
            miss = [h["point"] for h in r.get("expect_hits") or []
                    if not h.get("hit")]
            extra = ("缺要点：%s" % "；".join(miss[:3])) if miss else ""
            if r.get("forbidden_hits"):
                extra += " 禁项：%s" % "；".join(
                    b["phrase"] for b in r["forbidden_hits"][:3])
            out.write("  %-22s status=%-10s 质量=%.1f %s\n"
                      % (r["id"], r.get("status"), r.get("quality"), extra))
    out.write("报告：%s\n" % path)


def _cmd_run(ns, out, err) -> int:
    from ..eval.caselib import CaseError
    try:
        cases = _load_selected(ns)
    except CaseError as e:
        err.write("[!!] 用例不合法：%s\n" % e)
        return EXIT_USAGE
    if ns.dry_run:
        _print_case_list(cases, out)
        return EXIT_OK

    rc = _load_runtime(err)
    if rc != EXIT_OK:
        return rc

    from ..eval import judge as J, runner as R, score as S
    from ..eval.caselib import DEFAULT_CASES_DIR
    from .. import __version__
    fingerprint = R.code_fingerprint()
    model = ns.model or ""
    model_label = model
    if not model_label:
        try:
            from ..state import current_model
            model_label = str(current_model() or "")
        except Exception:                                     # noqa: BLE001
            model_label = ""
    err.write("[..] 跑 %d 条用例（模型 %s，指纹 %s）\n"
              % (len(cases), model_label or "配置默认", fingerprint))
    results = R.run_cases(cases, progress=_progress(err, len(cases)),
                          workdir_root=(ns.workdir or None), model=model,
                          session_prefix="eval-%s" % time.strftime("%Y%m%d"),
                          keep_workdir=ns.keep_workdir,
                          orchestrate=bool(ns.orchestrate))
    by_id = {c["id"]: c for c in cases}
    records = []
    for res in results:
        case = by_id.get(res.get("id"))
        if case is None:
            continue
        verdict = J.judge_case(
            case, res,
            llm_judge=True if ns.llm_judge else None,
            llm_model=model or None)
        records.append(S.compose_case_record(
            case, res, verdict, max_output_chars=ns.max_output_chars))
    report = S.build_report(records, {
        "version": __version__, "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "fingerprint": fingerprint, "model": model_label,
        "cases_dir": DEFAULT_CASES_DIR,
    })
    path = _report_path(ns, fingerprint)
    try:
        S.save_report(report, path)
    except Exception as e:                                    # noqa: BLE001
        err.write("[!!] 报告落盘失败：%s\n" % e)
        return EXIT_FAIL

    if ns.json:
        out.write(json.dumps(report, ensure_ascii=False) + "\n")
    else:
        _print_summary(records, report["summary"], path, out)
    if ns.min_pass is not None and report["summary"]["pass_rate"] < float(ns.min_pass):
        err.write("[!!] 通过率 %.1f%% 低于门槛 %.1f%%\n"
                  % (report["summary"]["pass_rate"], float(ns.min_pass)))
        return EXIT_FAIL
    return EXIT_OK


# ── diff ────────────────────────────────────────────────────────
def _write_json_report(path, rep):
    """原子落盘评测报告（统一 utils/io.save_json；失败抛 OSError）。"""
    from ..utils.io import save_json
    ok, why = save_json(path, rep, backup=False)
    if not ok:
        raise OSError(why)


def _cmd_proactive(ns, out, err) -> int:
    """`xlly eval proactive`：主动闸门固定夹具评测（离线、确定性）。

    `--grid DIM=V1,V2` 走阈值扫描：对某维度逐值跑夹具，给出误放行/误拦截权衡表
    与 Pareto 最优点（先比错误数，再比通过数，平手取更保守的值）。
    """
    from ..eval import proactive_gate as PG
    try:
        from .. import config
    except Exception:                                        # noqa: BLE001
        config = None
    path = (ns.report or os.path.join(
        getattr(config, "ROOT_DIR", os.getcwd()), "eval", "proactive-gate.json"))
    grid = list(getattr(ns, "grid", None) or [])
    if grid:
        sweeps = []
        try:
            for spec in grid:
                dim, _, vals = str(spec).partition("=")
                vals = [v.strip() for v in vals.split(",") if v.strip()]
                sweeps.append(PG.sweep(dim.strip(), vals))
        except ValueError as e:
            err.write("[!!] %s\n" % e)
            return EXIT_USAGE
        rep = {"kind": "proactive_gate_sweep", "sweeps": sweeps}
        try:
            _write_json_report(path, rep)
        except Exception as e:                               # noqa: BLE001
            err.write("[!!] 评测报告落盘失败：%s\n" % e)
            return EXIT_FAIL
        if ns.json:
            out.write(json.dumps(rep, ensure_ascii=False) + "\n")
        else:
            for sw in sweeps:
                out.write("阈值扫描 %s（跳过 %s；参与 %d 条夹具）\n"
                          % (sw["dim"], "、".join(sw["skipped"]) or "无",
                             len(sw["included"])))
                out.write("  %-8s %6s %6s %8s %8s %8s\n"
                          % ("取值", "通过", "总数", "放行率", "误放行", "误拦截"))
                for row in sw["rows"]:
                    mark = "  <- 最优" if row is sw["pareto"] else ""
                    out.write("  %-8s %6d %6d %7.1f%% %8d %8d%s\n"
                              % (row["value"], row["passed"], row["total"],
                                 float(row["pass_rate"]), row["misallow"],
                                 row["misblock"], mark))
                out.write("  最优：%s=%s（误放行+误拦截=%d，通过 %d/%d）\n"
                          % (sw["dim"], sw["pareto"]["value"],
                             sw["pareto"]["misallow"] + sw["pareto"]["misblock"],
                             sw["pareto"]["passed"], sw["pareto"]["total"]))
            out.write("报告：%s\n" % path)
        if ns.min_pass is not None:
            worst = min(s["pareto"]["pass_rate"] for s in sweeps)
            if float(worst) < float(ns.min_pass):
                err.write("[!!] 最优点通过率 %.1f%% 低于门槛 %.1f%%\n"
                          % (float(worst), float(ns.min_pass)))
                return EXIT_FAIL
        return EXIT_OK
    rep = PG.run()
    from ..eval import baseline as BL
    diff = BL.diff("proactive", rep.get("summary") or {})
    if getattr(ns, "update_baseline", False):
        BL.save("proactive", rep.get("summary") or {},
                fixtures=rep.get("fixtures"))
    rep["baseline"] = diff
    path = ""
    try:
        from .. import config
        path = (ns.report or os.path.join(config.ROOT_DIR, "eval",
                                          "proactive-gate.json"))
        _write_json_report(path, rep)
    except Exception as e:                                   # noqa: BLE001
        err.write("[!!] 评测报告落盘失败：%s\n" % e)
        return EXIT_FAIL
    s = rep.get("summary") or {}
    if ns.json:
        out.write(json.dumps(rep, ensure_ascii=False) + "\n")
    else:
        out.write("主动闸门评测：%d/%d 通过（%.1f%%）｜ 放行率 %.1f%% ｜ "
                  "误放行 %d ｜ 误拦截 %d ｜ 平均分 %s\n"
                  % (int(s.get("passed") or 0), int(s.get("total") or 0),
                     float(s.get("pass_rate") or 0),
                     float(s.get("act_rate") or 0),
                     int(s.get("misallow") or 0), int(s.get("misblock") or 0),
                     s.get("avg_score") if s.get("avg_score") is not None else "-"))
        for r in rep.get("records") or []:
            out.write("  [%s] %-18s 期望%s 实际%s  %s\n"
                      % ("ok" if r.get("ok") else "!!", r.get("id"),
                         "放行" if r.get("expected") else "拦下",
                         "放行" if r.get("act") else
                         ("拦下" if r.get("act") is False else "异常"),
                         str(r.get("reason") or "")[:60]))
        for line in BL.format_diff(diff):
            out.write(line + "\n")
        out.write("报告：%s\n" % path)
    if ns.min_pass is not None and float(s.get("pass_rate") or 0) < float(ns.min_pass):
        err.write("[!!] 通过率 %.1f%% 低于门槛 %.1f%%\n"
                  % (float(s.get("pass_rate") or 0), float(ns.min_pass)))
        return EXIT_FAIL
    return EXIT_OK


def _cmd_memory(ns, out, err) -> int:
    """`xlly eval memory`：记忆检索固定夹具评测（离线、确定性）。"""
    from ..eval import memory_recall as MR
    try:
        rep = MR.run(k=getattr(ns, "k", 5) or 5)
    except Exception as e:                                   # noqa: BLE001
        err.write("[!!] 记忆评测跑失败：%s: %s\n" % (type(e).__name__, e))
        return EXIT_FAIL
    try:
        from .. import config
    except Exception:                                        # noqa: BLE001
        config = None
    from ..eval import baseline as BL
    diff = BL.diff("memory", rep.get("summary") or {})
    if getattr(ns, "update_baseline", False):
        BL.save("memory", rep.get("summary") or {},
                fixtures=rep.get("seeded"))
    rep["baseline"] = diff
    path = (getattr(ns, "report", "") or os.path.join(
        getattr(config, "ROOT_DIR", os.getcwd()), "eval", "memory-recall.json"))
    try:
        _write_json_report(path, rep)
    except Exception as e:                                   # noqa: BLE001
        err.write("[!!] 评测报告落盘失败：%s\n" % e)
        return EXIT_FAIL
    s = rep.get("summary") or {}
    if ns.json:
        out.write(json.dumps(rep, ensure_ascii=False) + "\n")
    else:
        out.write("记忆检索评测（k=%s，%d 条夹具）：macro precision %s ｜ "
                  "macro recall %s ｜ hit@k %s%%\n"
                  % (rep.get("k"), int(s.get("queries") or 0),
                     s.get("macro_precision"), s.get("macro_recall"),
                     s.get("hit_rate")))
        for r in rep.get("records") or []:
            out.write("  [%s] %-16s P=%.2f R=%.2f  top=%s\n"
                      % ("ok" if r.get("hit") else "!!", r.get("query"),
                         float(r.get("precision") or 0),
                         float(r.get("recall") or 0),
                         "、".join(g.get("key", "") for g in
                                  (r.get("got") or [])[:3])))
        for line in BL.format_diff(diff):
            out.write(line + "\n")
        out.write("报告：%s\n" % path)
    if (getattr(ns, "min_precision", None) is not None
            and float(s.get("macro_precision") or 0) < float(ns.min_precision)):
        err.write("[!!] macro precision %.2f 低于门槛 %.2f\n"
                  % (float(s.get("macro_precision") or 0),
                     float(ns.min_precision)))
        return EXIT_FAIL
    return EXIT_OK


def _cmd_compact(ns, out, err) -> int:
    """`xlly eval compact`：压缩事实保留夹具评测（离线、确定性）。"""
    from ..eval import compact_quality as CQ
    try:
        rep = CQ.run()
    except Exception as e:                                   # noqa: BLE001
        err.write("[!!] 压缩评测跑失败：%s: %s\n" % (type(e).__name__, e))
        return EXIT_FAIL
    try:
        from .. import config
    except Exception:                                        # noqa: BLE001
        config = None
    path = (getattr(ns, "report", "") or os.path.join(
        getattr(config, "ROOT_DIR", os.getcwd()), "eval",
        "compact-quality.json"))
    try:
        _write_json_report(path, rep)
    except Exception as e:                                   # noqa: BLE001
        err.write("[!!] 评测报告落盘失败：%s\n" % e)
        return EXIT_FAIL
    s = rep.get("summary") or {}
    if ns.json:
        out.write(json.dumps(rep, ensure_ascii=False) + "\n")
    else:
        out.write("压缩事实保留评测：%d 条夹具 / %d 个事实 ｜ "
                  "补回前保留率 %s%% → 补回后 %s%% ｜ 补回 %s 条 ｜ 通过 %s/%s\n"
                  % (int(s.get("fixtures") or 0), int(s.get("facts") or 0),
                     s.get("before_retention"), s.get("after_retention"),
                     s.get("compensated_total"), s.get("passed"),
                     s.get("fixtures")))
        for r in rep.get("records") or []:
            out.write("  [%s] %-14s facts=%-2s 前 %5s%% → 后 %5s%%  补回 %s\n"
                      % ("ok" if r.get("ok") else "!!", r.get("id"),
                         r.get("facts"), r.get("before_retention"),
                         r.get("after_retention"), r.get("compensated")))
        out.write("报告：%s\n" % path)
    if (getattr(ns, "min_retention", None) is not None
            and float(s.get("after_retention") or 0) < float(ns.min_retention)):
        err.write("[!!] 补回后保留率 %.1f%% 低于门槛 %.1f%%\n"
                  % (float(s.get("after_retention") or 0),
                     float(ns.min_retention)))
        return EXIT_FAIL
    return EXIT_OK


def _cmd_all(ns, out, err) -> int:
    """`xlly eval all`：一次跑主动闸门 + 记忆检索 + 压缩（供 CI/日常回归）。"""
    from ..eval import all as _all
    from ..eval import baseline as BL
    try:
        rep = _all.run_all(update_baseline=getattr(ns, "update_baseline", False))
    except Exception as e:                                   # noqa: BLE001
        err.write("[!!] 评测跑失败：%s: %s\n" % (type(e).__name__, e))
        return EXIT_FAIL
    ps = (rep.get("proactive") or {}).get("summary") or {}
    ms = (rep.get("memory") or {}).get("summary") or {}
    cs = (rep.get("compact") or {}).get("summary") or {}
    try:
        path = _all.write_report(rep, getattr(ns, "report", "") or None)
    except Exception as e:                                   # noqa: BLE001
        err.write("[!!] 评测报告落盘失败：%s\n" % e)
        return EXIT_FAIL
    if ns.json:
        out.write(json.dumps(rep, ensure_ascii=False) + "\n")
    else:
        out.write("离线评测总览\n")
        out.write("  主动闸门：%s/%s 通过（%s%%）｜ 误放行 %s ｜ 误拦截 %s\n"
                  % (ps.get("passed"), ps.get("total"), ps.get("pass_rate"),
                     ps.get("misallow"), ps.get("misblock")))
        out.write("  记忆检索：precision %s ｜ recall %s ｜ hit@k %s%%\n"
                  % (ms.get("macro_precision"), ms.get("macro_recall"),
                     ms.get("hit_rate")))
        out.write("  压缩事实：补回前 %s%% → 补回后 %s%% ｜ 补回 %s 条\n"
                  % (cs.get("before_retention"), cs.get("after_retention"),
                     cs.get("compensated_total")))
        for name, label in (("proactive", "主动闸门"), ("memory", "记忆检索"),
                            ("compact", "压缩事实")):
            for line in BL.format_diff((rep.get(name) or {})
                                       .get("baseline") or {}):
                out.write(label + " " + line + "\n")
        out.write("报告：%s\n" % path)
    bad = []
    if ns.min_pass is not None:
        if float(ps.get("pass_rate") or 0) < float(ns.min_pass):
            bad.append("主动闸门通过率 %.1f%%" % float(ps.get("pass_rate") or 0))
        if float(ms.get("macro_recall") or 0) * 100 < float(ns.min_pass):
            bad.append("记忆 recall %.1f%%"
                       % (float(ms.get("macro_recall") or 0) * 100))
        if float(cs.get("after_retention") or 0) < float(ns.min_pass):
            bad.append("压缩事实保留率 %.1f%%"
                       % float(cs.get("after_retention") or 0))
    if bad:
        err.write("[!!] 未达门槛 %.1f%%：%s\n" % (float(ns.min_pass),
                                                 "；".join(bad)))
        return EXIT_FAIL
    return EXIT_OK


def _cmd_diff(ns, out, err) -> int:
    from ..eval.score import diff_reports, format_diff, load_report
    try:
        base = load_report(ns.base)
        new = load_report(ns.new)
    except (OSError, ValueError) as e:
        err.write("[!!] 读报告失败：%s\n" % e)
        return EXIT_USAGE
    diff = diff_reports(base, new)
    if ns.json:
        out.write(json.dumps(diff, ensure_ascii=False, indent=1) + "\n")
        return EXIT_OK
    for line in format_diff(diff):
        out.write(line + "\n")
    return EXIT_OK
