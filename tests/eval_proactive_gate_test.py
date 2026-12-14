# -*- coding: utf-8 -*-
"""主动闸门离线固定夹具评测（2026-11-03 评测驱动）回归。

口径
----
· `xlly_harness/eval/proactive_gate.py`：6 条固定夹具（该放 2 / 该拦 4），
  覆盖评分门槛、静默期、每日上限、最小间隔；用临时数据根 + 固定 now，
  输出 放行率/误放行/误拦截/平均分；
· `xlly eval proactive`：CLI 子命令，报告落 <数据根>/eval/proactive-gate.json，
  `--min-pass` 未达标退出码 1；
· 确定性：同一代码跑两次，summary 与 records 完全一致。

纯离线：不调模型、不联网。
"""
import atexit
import io
import json
import os
import sys
import tempfile

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-epg-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness import config  # noqa: E402
from xlly_harness.eval import proactive_gate as PG  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.new = track(tempfile.mkdtemp(prefix="xlly-epg-env-"))
        config.ROOT_DIR = self.new
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


# ── 1. 夹具结构 ──────────────────────────────────────
def t1_fixtures():
    print("[1] 夹具结构：>=6 条、该放/该拦都有、类别齐全")
    fx = PG.FIXTURES
    check("夹具 >= 6 条", len(fx) >= 6, len(fx))
    ids = [f[0] for f in fx]
    check("id 唯一", len(set(ids)) == len(ids), ids)
    want_act = [f for f in fx if f[2] is True]
    want_block = [f for f in fx if f[2] is False]
    check("该放的 >= 2 条", len(want_act) >= 2, len(want_act))
    check("该拦的 >= 3 条", len(want_block) >= 3, len(want_block))
    cats = {f[1] for f in fx}
    check("覆盖 act/block 两类", {"act", "block"} <= cats, cats)
    check("每条夹具带依赖维度（第 10 项 frozenset）",
          all(len(f) == 10 and isinstance(f[9], frozenset) for f in fx),
          [(f[0], len(f)) for f in fx])
    check("扫 max_per_day 会跳过依赖它的夹具",
          frozenset({"max_per_day"}) in {f[9] for f in fx})
    check("扫 min_interval_minutes 会跳过依赖它的夹具",
          frozenset({"min_interval_minutes"}) in {f[9] for f in fx})


# ── 2. 跑分全部通过 + 指标形状 ───────────────────────
def t2_run():
    print("[2] run：全部通过、误放行/误拦截为 0、指标齐全")
    with _Env():
        rep = PG.run()
        s = rep["summary"]
        check("kind=proactive_gate", rep.get("kind") == "proactive_gate")
        check("全部通过", s["passed"] == s["total"] == len(PG.FIXTURES), s)
        check("pass_rate=100", float(s["pass_rate"]) == 100.0, s)
        check("误放行=0", s["misallow"] == 0, s)
        check("误拦截=0", s["misblock"] == 0, s)
        check("放行率在 0~100", 0 <= float(s["act_rate"]) <= 100, s)
        check("平均分有值", isinstance(s["avg_score"], (int, float)), s)
        check("每条记录有 ok/act/expected",
              all({"ok", "act", "expected"} <= set(r) for r in rep["records"]))
        blocked = [r for r in rep["records"] if r["expected"] is False]
        check("拦下记录带原因",
              all(r["reason"] for r in blocked), blocked)


# ── 3. 确定性 ────────────────────────────────────────
def t3_deterministic():
    print("[3] 确定性：跑两次 summary/records 完全一致")
    with _Env():
        a = PG.run()
        b = PG.run()
        check("summary 一致", a["summary"] == b["summary"],
              (a["summary"], b["summary"]))
        check("records 一致", a["records"] == b["records"])


# ── 4. CLI：报告落盘 / JSON / min-pass ───────────────
def t4_cli():
    print("[4] xlly eval proactive：JSON / 报告落盘 / min-pass 退出码")
    from xlly_harness.cli import eval_cmd
    with _Env():
        out, err = io.StringIO(), io.StringIO()
        rc = eval_cmd.cmd_eval(["proactive", "--json"], out=out, err=err)
        check("rc=0", rc == 0, (rc, err.getvalue()))
        try:
            rep = json.loads(out.getvalue())
        except Exception as e:                               # noqa: BLE001
            rep = {}
            check("stdout 是 JSON", False, "%s: %s" % (e, out.getvalue()[:120]))
        else:
            check("stdout 是 JSON 且 kind 对",
                  rep.get("kind") == "proactive_gate", rep.get("kind"))
        report = os.path.join(config.ROOT_DIR, "eval", "proactive-gate.json")
        check("报告落盘", os.path.isfile(report), report)
        if os.path.isfile(report):
            with open(report, encoding="utf-8") as f:
                disk = json.load(f)
            check("报告内容=评测结果", disk.get("summary") == rep.get("summary"))
        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = eval_cmd.cmd_eval(["proactive", "--json", "--min-pass", "101"],
                                out=out2, err=err2)
        check("min-pass 不达标 rc=1", rc2 == 1, rc2)
        check("stderr 说明门槛", "门槛" in err2.getvalue(), err2.getvalue()[:120])
        out3, err3 = io.StringIO(), io.StringIO()
        rc3 = eval_cmd.cmd_eval(["proactive"], out=out3, err=err3)
        check("人读模式提到误放行/误拦截",
              "误放行" in out3.getvalue() and "误拦截" in out3.getvalue(),
              out3.getvalue()[:160])


def t5_sweep():
    print("[5] 阈值扫描：权衡表 / 跳过依赖夹具 / Pareto / 确定性")
    with _Env():
        sw = PG.sweep("min_score", [0.1, 0.35, 0.65])
        check("min_score 扫 3 个值", len(sw["rows"]) == 3, sw["rows"])
        check("min_score 不跳过夹具", sw["skipped"] == [], sw["skipped"])
        check("每条都跑全部 6 条", all(r["total"] == 6 for r in sw["rows"]),
              sw["rows"])
        check("0.1 时有误放行（低分被放进来）",
              sw["rows"][0]["misallow"] >= 1, sw["rows"][0])
        check("Pareto 选 0.35（错误最少 + 更保守）",
              float(sw["pareto"]["value"]) == 0.35, sw["pareto"])
        sw2 = PG.sweep("max_per_day", [1, 3])
        check("max_per_day 扫描跳过 daily_limit",
              "daily_limit" in sw2["skipped"], sw2["skipped"])
        check("跳过之后参与 5 条", all(r["total"] == 5 for r in sw2["rows"]),
              sw2["rows"])
        sw3 = PG.sweep("min_interval_minutes", [0, 45])
        check("min_interval 扫描跳过 dedupe_interval",
              "dedupe_interval" in sw3["skipped"], sw3["skipped"])
        check("扫描确定性（同参数两次一致）",
              PG.sweep("min_score", [0.1, 0.35]) ==
              PG.sweep("min_score", [0.1, 0.35]))
        try:
            PG.sweep("bogus", [1])
            check("非法维度抛 ValueError", False)
        except ValueError:
            check("非法维度抛 ValueError", True)
        from xlly_harness.cli import eval_cmd
        out, err = io.StringIO(), io.StringIO()
        rc = eval_cmd.cmd_eval(
            ["proactive", "--grid", "min_score=0.1,0.35", "--json"],
            out=out, err=err)
        check("CLI --grid rc=0", rc == 0, (rc, err.getvalue()))
        try:
            rep = json.loads(out.getvalue())
        except Exception:                                    # noqa: BLE001
            rep = {}
        check("CLI grid JSON kind 对",
              rep.get("kind") == "proactive_gate_sweep", rep.get("kind"))
        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = eval_cmd.cmd_eval(["proactive", "--grid", "bogus=1"],
                                out=out2, err=err2)
        check("CLI 非法维度 rc=2", rc2 == 2, (rc2, err2.getvalue()[:80]))
        out3, err3 = io.StringIO(), io.StringIO()
        rc3 = eval_cmd.cmd_eval(
            ["proactive", "--grid", "min_score=0.35", "--min-pass", "101"],
            out=out3, err=err3)
        check("CLI grid min-pass 不达标 rc=1", rc3 == 1, (rc3, err3.getvalue()[:80]))


def main():
    print("[*] 主动闸门固定夹具评测（离线）")
    t1_fixtures()
    t2_run()
    t3_deterministic()
    t4_cli()
    t5_sweep()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("主动闸门评测回归全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
