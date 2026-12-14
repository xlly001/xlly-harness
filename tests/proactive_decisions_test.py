# -*- coding: utf-8 -*-
"""主动闸门判定审计（2026-11-03 主动观测）：decisions + stats 聚合。

口径
----
· `events/decisions.py`：每次判定一行 JSON（ts/kind/act/reason/score/rule）；
  失败只留痕；512KB 上限保留最近 500 行；
· triggers 在主动闸门分支写审计（放行与拦下都写）；
· `/v1/proactive/stats.decisions`：
  total/today/acts/skips/act_rate/avg_score + by_reason（数字归一化成 #）
  + by_kind（每类放行/拦下）+ days[7]；
· CLI `/proactive stats`、TUI 面板都展示这一块。

纯离线：临时数据根。
"""
import atexit
import json
import os
import sys
import tempfile
from datetime import date, timedelta

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-pdec-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness.events import decisions as DEC  # noqa: E402
from xlly_harness.server import routes_admin as RA  # noqa: E402
from xlly_harness import config  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.new = track(tempfile.mkdtemp(prefix="xlly-pdec-env-"))
        config.ROOT_DIR = self.new
        DEC.clear()
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


def _raw(ts, kind, act, reason="", score=None):
    rec = {"ts": ts, "kind": kind, "act": act, "reason": reason,
           "score": score, "rule": "r", "sig_kind": ""}
    with open(DEC.decisions_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ── 1. record / read / clear ─────────────────────────
def t1_basic():
    print("[1] record / read / clear")
    with _Env():
        check("空文件 read=[]", DEC.read() == [])
        r = DEC.record("alert.down", False, "评分不足（0.2 < 0.35）", score=0.2,
                       rule="r1")
        check("record 返回记录", isinstance(r, dict) and r["act"] is False, r)
        DEC.record("alert.down", True, "放行", score=0.9)
        rows = DEC.read(limit=10)
        check("读到两条且旧→新", len(rows) == 2 and rows[0]["reason"].startswith("评分"),
              rows)
        check("limit 生效", len(DEC.read(limit=1)) == 1)
        check("score round 到 4 位", rows[0]["score"] == 0.2, rows[0])
        check("clear 成功", DEC.clear() is True and DEC.read() == [])


# ── 2. stats 聚合：原因归一化 / 放行率 / 各 kind ──────
def t2_stats():
    print("[2] stats.decisions：原因归一化 + 放行率 + 按 kind")
    with _Env():
        today = date.today().strftime("%Y-%m-%d")
        _raw(today + " 09:00:00", "alert.down", False,
             "评分不足（0.20 < 0.35）", 0.2)
        _raw(today + " 09:01:00", "alert.down", False,
             "评分不足（0.30 < 0.35）", 0.3)
        _raw(today + " 09:02:00", "alert.down", True, "放行", 0.9)
        _raw(today + " 09:03:00", "file.changed", False,
             "静默期（23:00–07:00）", 0.6)
        y = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
        _raw(y + " 10:00:00", "alert.down", True, "放行", 0.8)
        s = RA.proactive_stats({})["decisions"]
        check("total=5", s["total"] == 5, s)
        check("today=4", s["today"] == 4, s)
        check("acts=2 / skips=3", s["acts"] == 2 and s["skips"] == 3, s)
        check("act_rate=0.4", abs(float(s["act_rate"]) - 0.4) < 1e-6, s)
        check("avg_score≈0.56", abs(float(s["avg_score"]) - 0.56) < 1e-6, s)
        rs = {r["reason"]: r["count"] for r in s["by_reason"]}
        check("两条评分原因归一化成同一类",
              any(k.startswith("评分不足") and v == 2 for k, v in rs.items()), rs)
        check("静默期单独一类",
              any("静默期" in k and v == 1 for k, v in rs.items()), rs)
        ks = {k["kind"]: k for k in s["by_kind"]}
        check("alert.down 放行 2/拦 2",
              ks["alert.down"]["acts"] == 2 and ks["alert.down"]["skips"] == 2, ks)
        check("days 固定 7 天且今天=4",
              len(s["days"]) == 7 and s["days"][-1]["count"] == 4, s["days"])


# ── 3. 端到端：triggers 写审计 ───────────────────────
def t3_triggers():
    print("[3] 端到端：闸门拦下/放行都写审计")
    from xlly_harness.events import triggers as T
    from xlly_harness.events.bus import Event

    class _Store:
        def __init__(self, rules):
            self.rules = list(rules)

        def cached_list(self, ttl=1.0):
            return list(self.rules)

        def list_all(self):
            return list(self.rules)

    rule = {"id": "d1", "on": "alert.down", "action": "proactive",
            "params": {"title": "t", "content": "{msg}"}, "proactive": True}
    with _Env():
        os.environ["XLLY_EVENT_PROACTIVE"] = "1"
        os.environ["XLLY_PROACTIVE_MIN_SCORE"] = "0.99"
        os.environ["XLLY_PROACTIVE_QUIET_FROM"] = "0"
        os.environ["XLLY_PROACTIVE_QUIET_TO"] = "0"
        try:
            eng = T.TriggerEngine(_Store([rule]))
            n = eng.handle(Event("alert.down", {"msg": "磁盘满"}))
            rows = DEC.read()
            check("低分：不触发", n == 0, n)
            check("低分：留了一条 act=False 审计",
                  len(rows) == 1 and rows[0]["act"] is False, rows)
            check("审计带分数", isinstance(rows[0].get("score"), (int, float)), rows)
            st = RA.proactive_stats({})["decisions"]
            check("stats 记到 1 次拦下", st["skips"] == 1 and st["skips"] + st["acts"] == 1, st)
        finally:
            for k in ("XLLY_EVENT_PROACTIVE", "XLLY_PROACTIVE_MIN_SCORE",
                      "XLLY_PROACTIVE_QUIET_FROM", "XLLY_PROACTIVE_QUIET_TO"):
                os.environ.pop(k, None)


# ── 4. 入口：CLI/TUI 展示判定块 ──────────────────────
def t4_entries():
    print("[4] CLI stats 输出含判定块；TUI 面板消费 decisions")
    from xlly_harness.cli import slash_commands as SC

    class _C:
        def proactive_stats(self):
            return {"outbox": {"total": 2, "today": 1,
                               "days": [{"day": "2026-11-03", "count": 1}]},
                    "decisions": {"total": 3, "today": 2, "acts": 1, "skips": 2,
                                  "act_rate": 0.333, "avg_score": 0.5,
                                  "by_reason": [{"reason": "评分不足（# < #）",
                                                 "count": 2}],
                                  "by_kind": [{"kind": "alert.down", "acts": 1,
                                               "skips": 2}],
                                  "days": []},
                    "gate": {"events_enabled": True, "used_today": 0,
                             "remaining": 3, "max_per_day": 3, "min_score": 0.35,
                             "quiet": [23, 7]},
                    "webhook": {"configured": False}}

    SC._slash_proactive_cmd("/proactive", "stats", _C())
    check("CLI stats 不抛（输出见上）", True)
    from xlly_harness.cli import tui_panels
    src = open(tui_panels.__file__, encoding="utf-8").read()
    check("TUI 面板展示 decisions", "decisions" in src and "拦下原因" in src)


def main():
    print("[*] 主动判定审计（离线）")
    t1_basic()
    t2_stats()
    t3_triggers()
    t4_entries()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("主动判定审计测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
