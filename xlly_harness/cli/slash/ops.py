# -*- coding: utf-8 -*-
"""运维与健康：logs/loglevel/logs-clear/health/doctor/fix/clear。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ...quiet import note as _qnote
from ...ui import C

from .common import (
    _UNHANDLED,
)


def _slash_ops_cmds(op, a1, client):
    """`/logs` `/loglevel` `/logs-clear` `/health` `/doctor` `/fix` `/clear`。"""
    if op == "/logs":
        try:
            r = client.logs(a1)
            stats = r.get("stats", {})
            print(f"[日志] 共 {stats.get('total', 0)} 条  "
                  f"级别 {stats.get('level', '?')}")
            print(f"  文件：{stats.get('file', '?')}")
            print()
            for x in r.get("logs", [])[-40:]:
                lvl = x.get("level") or "-"
                color = {"DEBUG": "", "INFO": C.GREEN,
                         "WARN": C.YELLOW, "ERROR": C.RED}.get(lvl, "")
                ts = x["ts"][11:19]
                print(f"  {C.DIM}{ts}{C.RESET} {color}[{lvl}]{C.RESET} "
                      f"{C.DIM}[{x.get('tag')}]{C.RESET} {x.get('msg', '')}")
        except Exception as e:
            print(f"[!!] {e}")
        return None
    if op == "/loglevel":
        try:
            if not a1:
                r = client.logs_stats()
                print(f"当前级别：{r.get('level')}")
            else:
                r = client.logs_set_level(a1)
                print(f"[ok] 级别已切到 {r.get('level')}")
        except Exception as e:
            print(f"[!!] {e}")
        return None
    if op == "/logs-clear":
        try:
            client.logs_clear()
            print("[ok] 内存日志已清空")
        except Exception as e:
            print(f"[!!] {e}")
        return None
    if op == "/health":
        # ① 环境层（boot.health，含自动修复建议）
        try:
            r = client.health_report()
            checks = r.get("checks", [])
            if checks:
                print(f"{C.BOLD}环境检查{C.RESET}")
            for c in checks:
                mark = "[ok]" if c["ok"] else "[!!]"
                detail = "  " + c["detail"] if c.get("detail") else ""
                fixed = " [已修复]" if c.get("fixed") else ""
                print(f"  {mark} {c['name']}{detail}{fixed}")
                if not c["ok"] and c.get("suggestion"):
                    print(f"      建议：{c['suggestion']}")
            print(f"  -- {r.get('ok', 0)} 通过 / {r.get('fail', 0)} 异常")
        except Exception as e:
            print(f"[!!] 环境检查失败：{e}")
        # ② 行为层（health.report）：环境全绿也可能"功能静默失效"
        try:
            print()
            from ...health import report as _hreport
            text, nfail, _ = _hreport()
            print(f"{C.BOLD}行为检查{C.RESET}")
            print(text)
        except Exception as e:
            print(f"[!!] 行为检查失败：{e}")
        return None
    if op == "/doctor":
        # 一次看全：环境 + 行为 + 用量 + 备份占用
        print(f"{C.BOLD}XLLY 体检{C.RESET}")
        try:
            from ...health import report as _hreport
            text, nfail, _ = _hreport()
            print(text)
            print()
            from ...tools.self_upgrade import backup_usage
            u = backup_usage()
            print(f"备份：{u['entries']} 条目 / {u['bytes'] / 1048576.0:.1f}MB")
            from ...storage import token_stats
            d = token_stats.get() or {}
            tot = d.get("total") or {}
            calls = tot.get("calls") or 0
            if calls:
                print(f"用量：{calls} 次调用，平均 prompt "
                      f"{(tot.get('prompt') or 0) / calls:,.0f} token/次")
            # 按天趋势：判断最近的改动有没有效果
            from ...health import progress_summary
            by_day, err = progress_summary()
            if by_day:
                print()
                print(f"{C.BOLD}按天真失败率{C.RESET}")
                for day in sorted(by_day):
                    dd = by_day[day]
                    c, f = dd["calls"], dd["fail"]
                    print(f"  {day}  {c:>5} 次调用  {f:>4} 真失败  "
                          f"{f/max(1,c)*100:>5.1f}%")
            if nfail:
                print(f"\n{nfail} 项异常，修法见上")
        except Exception as e:
            print(f"[!!] {e}")
        return None
    if op == "/fix":
        try:
            r = client.health_fix()
            print(f"[ok] 已修复 {r.get('fixed', 0)} 项")
            for name in r.get("fixes", []):
                print(f"  - {name}")
        except Exception as e:
            print(f"[!!] {e}")
        return None
    if op == "/clear":
        r = client.clear_session()
        print("[ok] 已清空" if r.get("ok") else "[!!] 失败")
        # [2026-10-16 修] 清空对话 = 这一轮任务的"关键结论"也作废，否则它们会跟着
        # 新对话继续注入（compact 的 pins 注入点）。换会话那条走 run_agent 的守卫。
        try:
            from ...agent import compact as _cmp_clr
            _cmp_clr.clear_pins()
        except Exception as _e_clr:                                # noqa: BLE001
            _qnote(_e_clr, "cli/slash_commands:clear-pins")
        return None
    return _UNHANDLED
