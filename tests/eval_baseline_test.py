# -*- coding: utf-8 -*-
"""评测基线 + 统一入口（2026-11-03 评测驱动 4）。

口径
----
· `eval/baseline.py`：把 summary 的数值指标存 `<数据根>/eval/baseline-<kind>.json`
  （原子写、只存摘要），下次评测算 Δ 并按方向判定 better/worse/changed；
· `xlly eval all`：一次跑主动闸门 + 记忆检索，输出总览与各自 Δ；`--min-pass`
  要求「主动通过率」与「记忆 recall×100」都达标；`--update-baseline` 更新两份基线；
· 隔离：整个 all 流程不写真实记忆库（沿用 MEM_DB 临时覆盖）。

纯离线。
"""
import atexit
import io
import json
import os
import sys
import tempfile

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-ebase-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness import config  # noqa: E402
from xlly_harness.eval import baseline as BL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.new = track(tempfile.mkdtemp(prefix="xlly-ebase-env-"))
        config.ROOT_DIR = self.new
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


# ── 1. 基线存取 ──────────────────────────────────────
def t1_roundtrip():
    print("[1] baseline：原子存取 / 只存数值指标 / 路径在数据根")
    with _Env():
        rec = BL.save("proactive", {"pass_rate": 100.0, "misallow": 0,
                                    "misses": ["x"], "bool_x": True},
                      fixtures=6)
        check("save 返回记录", isinstance(rec, dict) and rec["kind"] == "proactive",
              rec)
        p = BL.baseline_path("proactive")
        check("路径在 <数据根>/eval/", p.startswith(config.ROOT_DIR)
              and os.path.basename(p) == "baseline-proactive.json", p)
        got = BL.load("proactive")
        check("load 回来 metrics 只有数值",
              set(got["metrics"]) == {"pass_rate", "misallow"}, got["metrics"])
        check("fixtures 记录到", got.get("fixtures") == 6, got)
        check("saved_at 有值", bool(got.get("saved_at")), got)
        os.remove(p)
        check("文件不存在时 load=None", BL.load("proactive") is None)


# ── 2. Δ 方向判定 ────────────────────────────────────
def t2_diff_direction():
    print("[2] diff：越好/越坏/中性方向正确")
    with _Env():
        BL.save("proactive", {"pass_rate": 90.0, "misallow": 2, "avg_score": 0.5})
        d = BL.diff("proactive", {"pass_rate": 95.0, "misallow": 1,
                                  "avg_score": 0.4})
        by = {r["metric"]: r for r in d["rows"]}
        check("has_baseline=True", d["has_baseline"] is True, d)
        check("pass_rate 上升 = better", by["pass_rate"]["verdict"] == "better",
              by["pass_rate"])
        check("misallow 下降 = better", by["misallow"]["verdict"] == "better",
              by["misallow"])
        check("avg_score 下降 = worse", by["avg_score"]["verdict"] == "worse",
              by["avg_score"])
        check("计数：2 好 1 坏", d["improved"] == 2 and d["regressed"] == 1, d)
        lines = BL.format_diff(d)
        check("人读含基线时间与箭头", any("对比基线" in x for x in lines)
              and any("↓" in x or "↑" in x for x in lines), lines)
        d2 = BL.diff("proactive", {"pass_rate": 90.0, "misallow": 2,
                                   "avg_score": 0.5})
        check("全同 = same", all(r["verdict"] == "same" for r in d2["rows"]), d2)
        d3 = BL.diff("memory", {"macro_precision": 0.8})
        check("无基线 has_baseline=False", d3["has_baseline"] is False, d3)


# ── 3. CLI all：总览 / 基线 / 门槛 / 报告 ────────────
def t3_cli_all():
    print("[3] xlly eval all：总览 / --update-baseline / --min-pass / 报告")
    from xlly_harness.cli import eval_cmd
    with _Env():
        out, err = io.StringIO(), io.StringIO()
        rc = eval_cmd.cmd_eval(["all", "--json"], out=out, err=err)
        check("rc=0", rc == 0, (rc, err.getvalue()))
        rep = json.loads(out.getvalue())
        check("kind=eval_all", rep.get("kind") == "eval_all", rep.get("kind"))
        check("两套 summary 都在",
              "proactive" in rep and "memory" in rep, list(rep))
        s = rep["summary"]
        check("总览字段齐全",
              {"proactive_pass_rate", "memory_precision", "memory_recall"} <= set(s),
              s)
        check("首跑无基线", rep["proactive"]["baseline"]["has_baseline"] is False)
        report = os.path.join(config.ROOT_DIR, "eval", "eval-all.json")
        check("报告落盘", os.path.isfile(report), report)
        # 更新基线
        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = eval_cmd.cmd_eval(["all", "--update-baseline"], out=out2, err=err2)
        check("update rc=0", rc2 == 0, (rc2, err2.getvalue()))
        check("两份基线都写了",
              os.path.isfile(BL.baseline_path("proactive"))
              and os.path.isfile(BL.baseline_path("memory")))
        out3, err3 = io.StringIO(), io.StringIO()
        rc3 = eval_cmd.cmd_eval(["all", "--json"], out=out3, err=err3)
        rep3 = json.loads(out3.getvalue())
        check("第二次有基线", rep3["proactive"]["baseline"]["has_baseline"] is True)
        check("Δ 行非空", len(rep3["proactive"]["baseline"]["rows"]) > 0,
              rep3["proactive"]["baseline"])
        out4, err4 = io.StringIO(), io.StringIO()
        rc4 = eval_cmd.cmd_eval(["all", "--min-pass", "101"], out=out4, err=err4)
        check("门槛不达标 rc=1", rc4 == 1, rc4)
        check("stderr 说明未达门槛", "门槛" in err4.getvalue(), err4.getvalue()[:120])
        out5, err5 = io.StringIO(), io.StringIO()
        rc5 = eval_cmd.cmd_eval(["all"], out=out5, err=err5)
        check("人读模式含主动/记忆两组指标",
              "主动闸门" in out5.getvalue() and "记忆检索" in out5.getvalue(),
              out5.getvalue()[:200])


# ── 4. 隔离 + 确定性 ─────────────────────────────────
def t4_isolation_determinism():
    print("[4] 隔离（不写真实记忆库）+ 确定性（两次总览一致）")
    from xlly_harness.cli import eval_cmd

    def stamp():
        p = config.MEM_DB
        return (os.path.getsize(p), os.path.getmtime(p)) if os.path.isfile(p) else None

    with _Env():
        before = stamp()
        o1, e1 = io.StringIO(), io.StringIO()
        eval_cmd.cmd_eval(["all", "--json"], out=o1, err=e1)
        after = stamp()
        check("真实 MEM_DB 未被改动", before == after, (before, after))
        o2, e2 = io.StringIO(), io.StringIO()
        eval_cmd.cmd_eval(["all", "--json"], out=o2, err=e2)
        a = json.loads(o1.getvalue())
        b = json.loads(o2.getvalue())
        check("两次 summary 一致", a["summary"] == b["summary"],
              (a["summary"], b["summary"]))


def main():
    print("[*] 评测基线 + 统一入口（离线）")
    t1_roundtrip()
    t2_diff_direction()
    t3_cli_all()
    t4_isolation_determinism()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("评测基线/统一入口回归全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
