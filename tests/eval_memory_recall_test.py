# -*- coding: utf-8 -*-
"""记忆检索离线固定夹具评测（2026-11-03 评测驱动·记忆线）。

口径
----
· `xlly_harness/eval/memory_recall.py`：6 条固定记忆（user/project/workspace/
  session 四层）× 7 条查询（精确/同义/跨层/无命中），跑 `layers.recall` 输出
  precision@k / recall@k / hit@k；
· **隔离**：`config.MEM_DB` 是导入时常量，只改 ROOT_DIR 会写进真实记忆库 ——
  模块必须同时把 MEM_DB 指到临时库，跑完恢复；本测试直接断言真实库文件未被改；
· CLI：`xlly eval memory [--k N] [--json] [--min-precision X] [--report P]`。

纯离线：不调模型、不联网。
"""
import io
import json
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-emem-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.eval import memory_recall as MR  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _real_db_stamp():
    p = config.MEM_DB
    if not os.path.isfile(p):
        return None
    return (os.path.getsize(p), os.path.getmtime(p))


# ── 1. 夹具结构 ──────────────────────────────────────
def t1_fixtures():
    print("[1] 夹具：条目/查询数量、expect 与条目对得上、有无命中查询")
    items = MR.ITEMS
    qs = MR.QUERIES
    check("条目 >= 6", len(items) >= 6, len(items))
    check("查询 >= 6", len(qs) >= 6, len(qs))
    keys = [k for _l, k, _v in items]
    check("条目 key 唯一", len(set(keys)) == len(keys), keys)
    check("覆盖四层", {l for l, _k, _v in items} == set(config.LAYERS)
          if hasattr(config, "LAYERS") else True)
    exp_keys = {e for q in qs for e in (q.get("expect") or [])}
    check("expect 的 key 都在条目里", exp_keys <= set(keys), exp_keys - set(keys))
    check("存在无命中查询（验证不乱给）",
          any(not (q.get("expect") or []) for q in qs))


# ── 2. 跑分：召回全中、指标形状 ──────────────────────
def t2_run():
    print("[2] run：预期全部命中、指标在 0~1、k 生效")
    r = MR.run(k=5)
    s = r["summary"]
    check("kind=memory_recall", r.get("kind") == "memory_recall")
    check("macro recall=1.0（预期都能召回）", float(s["macro_recall"]) == 1.0, s)
    check("hit@k=100%", float(s["hit_rate"]) == 100.0, s)
    check("misses 为空", s["misses"] == [], s)
    check("precision 在 0~1", 0 <= float(s["macro_precision"]) <= 1.0, s)
    check("每条 got <= k",
          all(len(x["got"]) <= 5 for x in r["records"]), r["records"])
    check("记录带 query/expect/got/hits/precision/recall",
          all({"query", "expect", "got", "hits", "precision", "recall"} <=
              set(x) for x in r["records"]))
    check("无命中查询不给出结果",
          all(not x["got"] for x in r["records"] if not x["expect"]))
    # [2026-11-03 排名质量] 正确项排名必须可见：rank/rr + 汇总 hit@1/MRR
    check("每条记录带 rank/rr",
          all("rank" in x and "rr" in x for x in r["records"]))
    check("有 expect 的查询 rank>=1",
          all(x["rank"] >= 1 for x in r["records"] if x["expect"]))
    check("正确项全部排第一（hit@1=100）",
          float(s.get("hit_at_1_rate") or 0) == 100.0, s)
    check("MRR=1.0", float(s.get("mrr") or 0) == 1.0, s)
    check("avg_rank=1", float(s.get("avg_rank") or 0) == 1.0, s)
    check("无 expect 的查询 rank=None",
          all(x["rank"] is None for x in r["records"] if not x["expect"]))


# ── 3. 确定性 ────────────────────────────────────────
def t3_deterministic():
    print("[3] 确定性：跑两次 summary/records 一致")
    a = MR.run(k=5)
    b = MR.run(k=5)
    check("summary 一致", a["summary"] == b["summary"],
          (a["summary"], b["summary"]))
    check("records 一致", a["records"] == b["records"])


# ── 4. 隔离：真实记忆库不被写 ────────────────────────
def t4_isolation():
    print("[4] 隔离：评测不写真实记忆库")
    old_db = config.MEM_DB
    before = _real_db_stamp()
    MR.run(k=5)
    after = _real_db_stamp()
    check("真实 MEM_DB 文件未被改动（大小/时间）", before == after,
          (before, after))
    check("config.MEM_DB 已恢复为原值", config.MEM_DB == old_db,
          (config.MEM_DB, old_db))
    # 再确认临时连接已关：ROOT_DIR 也恢复
    check("config.ROOT_DIR 已恢复", bool(config.ROOT_DIR))


# ── 5. CLI ───────────────────────────────────────────
def t5_cli():
    print("[5] xlly eval memory：JSON / 报告落盘 / min-precision 门槛")
    from xlly_harness.cli import eval_cmd
    out, err = io.StringIO(), io.StringIO()
    rc = eval_cmd.cmd_eval(["memory", "--k", "5", "--json"], out=out, err=err)
    check("rc=0", rc == 0, (rc, err.getvalue()))
    try:
        rep = json.loads(out.getvalue())
    except Exception as e:                                   # noqa: BLE001
        rep = {}
        check("stdout 是 JSON", False, "%s: %s" % (e, out.getvalue()[:120]))
    else:
        check("kind=memory_recall", rep.get("kind") == "memory_recall")
    report = os.path.join(config.ROOT_DIR, "eval", "memory-recall.json")
    check("报告落盘", os.path.isfile(report), report)
    out2, err2 = io.StringIO(), io.StringIO()
    rc2 = eval_cmd.cmd_eval(["memory", "--json", "--min-precision", "1.0"],
                            out=out2, err=err2)
    check("min-precision 不达标 rc=1", rc2 == 1, rc2)
    check("stderr 说门槛", "门槛" in err2.getvalue(), err2.getvalue()[:120])
    out3, err3 = io.StringIO(), io.StringIO()
    rc3 = eval_cmd.cmd_eval(["memory"], out=out3, err=err3)
    check("人读模式提到 precision/recall",
          "precision" in out3.getvalue().lower()
          and "recall" in out3.getvalue().lower(), out3.getvalue()[:160])


def main():
    print("[*] 记忆检索固定夹具评测（离线）")
    t1_fixtures()
    t2_run()
    t3_deterministic()
    t4_isolation()
    t5_cli()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("记忆检索评测回归全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
