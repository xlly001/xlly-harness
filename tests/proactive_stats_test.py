# -*- coding: utf-8 -*-
"""主动链路统计（2026-11-03 主动观测）。

口径
----
· `GET /v1/proactive/stats` → routes_admin.proactive_stats()：
  outbox{total, today, days[7]} + gate{events_enabled, used_today, remaining,
  max_per_day, quiet, min_score} + webhook{configured}；
· 只统计**已过门并投递**的事实（outbox）；不猜"拦截原因分布"（需要逐次判定
  审计日志，属后续独立轮次）；
· days 固定 7 天（含 0），按本地日期从 outbox ts 前缀分组；
· CLI `/proactive stats`、TUI 面板头部、WebUI 面板都消费同一接口。

纯离线：临时数据根；旧日期记录直接写 JSONL 模拟。
"""
import atexit
import json
import os
import sys
import tempfile
from datetime import date, timedelta

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-pstat-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness.events import channels as CH  # noqa: E402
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
        self.old_wh = getattr(config, "PROACTIVE_WEBHOOK", "")
        self.new = track(tempfile.mkdtemp(prefix="xlly-pstat-env-"))
        config.ROOT_DIR = self.new
        config.PROACTIVE_WEBHOOK = ""
        CH.clear()
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        config.PROACTIVE_WEBHOOK = self.old_wh
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


def _append(ts, title="t"):
    """直接往 outbox 追加一条（指定 ts，用来模拟"往日"）。"""
    rec = {"ts": ts, "title": title, "content": "c", "source": "test",
           "data": {}}
    with open(CH.outbox_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ── 1. 空 outbox ─────────────────────────────────────
def t1_empty():
    print("[1] 空 outbox：total/today=0，7 天全是 0")
    with _Env():
        s = RA.proactive_stats({})
        ob = s["outbox"]
        check("total=0", ob["total"] == 0, ob)
        check("today=0", ob["today"] == 0, ob)
        check("days 固定 7 天且全 0",
              len(ob["days"]) == 7 and all(d["count"] == 0 for d in ob["days"]),
              ob["days"])
        check("最后一天是今天",
              ob["days"][-1]["day"] == date.today().strftime("%Y-%m-%d"),
              ob["days"][-1])


# ── 2. 按天分组 ──────────────────────────────────────
def t2_days():
    print("[2] 近 7 天按天分组（含往日/今日）")
    with _Env():
        today = date.today()
        _append(today.strftime("%Y-%m-%d") + " 10:00:00", "今天1")
        _append(today.strftime("%Y-%m-%d") + " 11:00:00", "今天2")
        y = (today - timedelta(days=1)).strftime("%Y-%m-%d")
        _append(y + " 09:00:00", "昨天")
        old = (today - timedelta(days=10)).strftime("%Y-%m-%d")
        _append(old + " 09:00:00", "十天前")
        s = RA.proactive_stats({})
        ob = s["outbox"]
        check("total 统计全部（含 7 天外）", ob["total"] == 4, ob)
        check("today=2", ob["today"] == 2, ob)
        by = {d["day"]: d["count"] for d in ob["days"]}
        check("昨天计入 1", by.get(y) == 1, by)
        check("10 天前不在 7 天窗口", old not in by, list(by))


# ── 3. 闸门/外送快照 ─────────────────────────────────
def t3_gate():
    print("[3] gate 配额与 webhook 配置状态")
    with _Env():
        s = RA.proactive_stats({})
        g = s["gate"]
        for k in ("events_enabled", "used_today", "remaining", "max_per_day"):
            check("gate 含 %s" % k, k in g, g)
        check("max_per_day > 0", int(g["max_per_day"]) > 0, g)
        check("静默期是 [from,to] 二元组",
              isinstance(g.get("quiet"), list) and len(g["quiet"]) == 2, g)
        check("webhook 默认未配置", s["webhook"]["configured"] is False, s["webhook"])
        config.PROACTIVE_WEBHOOK = "http://127.0.0.1:9/hook"
        s2 = RA.proactive_stats({})
        check("配了 webhook 后 configured=True",
              s2["webhook"]["configured"] is True, s2["webhook"])


# ── 4. 客户端 / CLI / TUI / WebUI 入口 ───────────────
def t4_entries():
    print("[4] 客户端方法 + CLI stats 输出 + TUI 面板")
    from xlly_harness.client.api import XllyClient
    check("client.proactive_stats 存在",
          callable(getattr(XllyClient, "proactive_stats", None)))

    from xlly_harness.cli import slash_commands as SC

    class _C:
        def proactive_stats(self):
            return {"outbox": {"total": 3, "today": 1,
                               "days": [{"day": "2026-11-03", "count": 1}]},
                    "gate": {"events_enabled": False, "used_today": 0,
                             "remaining": 3, "max_per_day": 3, "min_score": 0.35,
                             "quiet": [23, 7]},
                    "webhook": {"configured": False}}

    SC._slash_proactive_cmd("/proactive", "stats", _C())
    check("CLI stats 不抛（输出见上）", True)
    from xlly_harness.cli import tui_panels
    src = open(tui_panels.__file__, encoding="utf-8").read()
    check("TUI 面板消费 proactive_stats", "proactive_stats" in src)

    # 工具端不需要新 action：/proactive stats 与 CLI 同源


def main():
    print("[*] 主动链路统计（离线）")
    t1_empty()
    t2_days()
    t3_gate()
    t4_entries()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("主动链路统计测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
