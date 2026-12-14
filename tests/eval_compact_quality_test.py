# -*- coding: utf-8 -*-
"""压缩事实保留评测（2026-11-03 评测驱动·压缩线）。

口径
----
· `eval/compact_quality.py`：5 条夹具（完整摘要/漏路径/漏异常/空摘要/无事实），
  量化「补回前保留率 → 补回后保留率」与补回条数；
· 行为：漏事实的夹具补回前 <100%，补回后必须 100%；完整摘要不触发补回；
· `xlly eval compact`：报告落 <数据根>/eval/compact-quality.json；`--min-retention`
  未达标退出码 1；`xlly eval all` 报告含 compact 块与扁平 summary 字段。
"""
import atexit
import io
import json
import os
import sys
import tempfile

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-ecq-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness import config  # noqa: E402
from xlly_harness.eval import compact_quality as CQ  # noqa: E402
from xlly_harness.eval import all as EV  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.new = track(tempfile.mkdtemp(prefix="xlly-ecq-env-"))
        config.ROOT_DIR = self.new
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


# ── 1. 夹具结构 ──────────────────────────────────────
def t1_fixtures():
    print("[1] 夹具：5 条、id 唯一、含完整/残缺/空/无事实")
    fx = CQ.FIXTURES
    ids = [x["id"] for x in fx]
    check("5 条夹具", len(fx) == 5, fx)
    check("id 唯一", len(set(ids)) == 5, ids)
    check("有完整摘要（不补回）",
          any(x["id"] == "complete" and not x["must_compensate"] for x in fx))
    check("有漏事实（必须补回）",
          any(x["id"] == "missing_path" and x["must_compensate"] for x in fx)
          and any(x["id"] == "missing_error" and x["must_compensate"]
                  for x in fx))
    check("有空摘要", any(x["id"] == "empty_summary" for x in fx))


# ── 2. 指标：保留率补回前后 ──────────────────────────
def t2_metrics():
    print("[2] 指标：补回前 < 补回后，补回后=100%，补回条数正确")
    r = CQ.run()
    s = r["summary"]
    check("kind=compact_quality", r.get("kind") == "compact_quality")
    check("5/5 通过", s["passed"] == 5 and float(s["pass_rate"]) == 100.0, s)
    check("补回前保留率 60%", float(s["before_retention"]) == 60.0, s)
    check("补回后保留率 100%", float(s["after_retention"]) == 100.0, s)
    check("补回总数 8", int(s["compensated_total"]) == 8, s)
    by = {x["id"]: x for x in r["records"]}
    check("完整摘要不补回", by["complete"]["compensated"] == 0, by["complete"])
    check("空摘要补回全部 4 条",
          by["empty_summary"]["compensated"] == 4
          and by["empty_summary"]["before_retention"] == 0.0,
          by["empty_summary"])
    check("漏路径补回后 100%",
          by["missing_path"]["after_retention"] == 100.0, by["missing_path"])
    check("无事实夹具 100% 且不补回",
          by["no_facts"]["compensated"] == 0
          and by["no_facts"]["after_retention"] == 100.0, by["no_facts"])


# ── 3. 确定性 ────────────────────────────────────────
def t3_deterministic():
    print("[3] 确定性：两次跑完全一致")
    a, b = CQ.run(), CQ.run()
    check("summary 一致", a["summary"] == b["summary"])
    check("records 一致", a["records"] == b["records"])


# ── 4. CLI：compact 与 all ───────────────────────────
def t4_cli():
    print("[4] CLI：compact JSON/报告/门槛；all 含 compact 块")
    from xlly_harness.cli import eval_cmd
    with _Env():
        out, err = io.StringIO(), io.StringIO()
        rc = eval_cmd.cmd_eval(["compact", "--json"], out=out, err=err)
        check("compact rc=0", rc == 0, (rc, err.getvalue()))
        rep = json.loads(out.getvalue())
        check("JSON kind 对", rep.get("kind") == "compact_quality")
        report = os.path.join(config.ROOT_DIR, "eval", "compact-quality.json")
        check("报告落盘", os.path.isfile(report), report)
        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = eval_cmd.cmd_eval(["compact", "--min-retention", "101"],
                                out=out2, err=err2)
        check("门槛不达标 rc=1", rc2 == 1, rc2)
        out3, err3 = io.StringIO(), io.StringIO()
        rc3 = eval_cmd.cmd_eval(["all", "--json"], out=out3, err=err3)
        check("all rc=0", rc3 == 0, (rc3, err3.getvalue()))
        d = json.loads(out3.getvalue())
        check("all 含 compact 块", "compact" in d, list(d))
        check("all summary 含 compact_after_retention",
              d["summary"].get("compact_after_retention") == 100.0, d["summary"])
        check("run_all 三套都在",
              {"proactive", "memory", "compact"} <= set(EV.run_all()))


def main():
    print("[*] 压缩事实保留评测（离线）")
    t1_fixtures()
    t2_metrics()
    t3_deterministic()
    t4_cli()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("压缩事实保留评测回归全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
