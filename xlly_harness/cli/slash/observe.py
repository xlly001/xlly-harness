# -*- coding: utf-8 -*-
"""观测与评测：/trace /audit /proactive /eval /dsh。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

import re
from ...quiet import note as _qnote
from ...ui import C

from .common import (
    _UNHANDLED,
)


def _slash_dsh_cmd(op, a1, a2):
    """`/dsh`：在 CLI/TUI 里看/同步 DSH 官方会话（与 WebUI 同数据源）。"""
    if op != "/dsh":
        return _UNHANDLED
    try:
        from .. import dsh_cmds as _dc
        _dc.run(a1, a2)
    except Exception as _e:                                  # noqa: BLE001
        print(f"{C.RED}[!!] /dsh 执行失败：{_e}{C.RESET}")
    return None


def _slash_audit_cmd(op, a1):
    """`/audit`：只读跑一遍自建审计（数值 ≤ 基线 + 三项比例型门禁）。"""
    if op != "/audit":
        return _UNHANDLED
    # [2026-10-16 新增·把自建审计变成 CLI 能力] 由来：这一路做的几件审计
    # （孤儿符号 / 工具 schema↔实现 / 配置双向核对 / 失败路径 / 便携路径）
    # 一直是 `scripts/*_audit.py` 里的脚本 —— 只有开发者知道怎么跑。
    # 这正是本项目反复踩的"有实现没入口"：把入口补上，而且**只看不写**（只读扫描）。
    # 口径单一事实源在 `scripts/audit_baselines.py`，与静态守卫共用同一批数字。
    import os as _os
    import sys as _sys
    _root = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.dirname(
        _os.path.abspath(__file__)))))
    _scripts = _os.path.join(_root, "scripts")
    if _os.path.isdir(_scripts) and _scripts not in _sys.path:
        _sys.path.insert(0, _scripts)
    try:
        import audit_all as _aa
    except Exception as _e_imp:                              # noqa: BLE001
        print(f"{C.YELLOW}[!] 审计模块取不到（{_e_imp}）："
              f"这套审计随源码分发，只从源码树里跑得起来{C.RESET}")
        return None
    _want = (a1 or "").strip()
    print(f"{C.DIM}只读扫描中（孤儿符号 / 工具 schema / 配置 / 失败路径 / 便携路径）…"
          f"{C.RESET}")
    try:
        # [2026-11-08 修·惰性扫描真的接上] 以前这里恒为 `_aa.run()`（无参）：
        # `audit_all` 里那套"按筛选词跳过扫描块"的惰性逻辑从来没被喂到筛选词，
        # 于是 `/audit 工具 schema` 和 `/audit 根本不存在` 都照样付 60s 全量
        # AST 扫描（audit_cli_test 一轮跑 4 次 → 冷盘/并行下顶到 600s 被杀）。
        # 筛选词交给 `run(only=...)`：结果与"全量后再筛"逐条一致（同口径见
        # `audit_all._NAMES_*`），只是不再白跑不相关的扫描块。
        _res = _aa.run(only=_want)
    except Exception as _e_run:                              # noqa: BLE001
        print(f"{C.RED}[!!] 审计跑失败：{_e_run}{C.RESET}")
        return None
    _lit = [_r for _r in _res if not _r["ok"]]
    # [2026-11-03 修·真 bug] 汇总行原来列的是**全量**超线项：`/audit 工具 schema`
    # 明明筛到只打印 3 项，末尾却仍报「超线 7 项：孤儿·死码…」—— 筛选后还带出
    # 无关名字，用户会以为筛出来的这组有问题。汇总也必须按同一个筛选词过滤。
    if _want:
        _lit = [_r for _r in _lit if _want in _r["name"]]
    # 控制台编码兜底：GBK 控制台 encode("✓") 会抛 UnicodeEncodeError，
    # 整个 /audit 直接崩在最后一行；编不了就退成 ASCII 的 "+"。
    def _mark_char():
        try:
            _enc = getattr(_sys.stdout, "encoding", None) or "utf-8"
            "✓".encode(_enc)
            return "✓"
        except Exception:                                    # noqa: BLE001
            return "+"
    _OK = _mark_char()
    _n = 0
    for _r in _res:
        if _want and _want not in _r["name"]:
            continue
        _n += 1
        _mark = (f"{C.GREEN}{_OK}{C.RESET}" if _r["ok"]
                 else f"{C.RED}!!{C.RESET}")
        print("  %s %-34s %4d / 基线 %-4d %s"
              % (_mark, _r["name"], _r["value"], _r["baseline"],
                 f"{C.DIM}{_r['detail']}{C.RESET}" if _r["detail"] else ""))
    # [0.44.2 · 9.0 门禁] 比例型审计：路由清单 / 公共注解 / 重复代码。
    # 与上面"数值 ≤ 基线"不同，这三项按各自方向判定（注解越高越好、
    # 重复越低越好），所以单独打印，不套用「N / 基线 M」那行。
    _extra_bad = 0
    for _nm, _mod in (("路由清单", "route_audit"),
                      ("公共注解", "annotation_audit"),
                      ("重复代码", "dup_scan")):
        if _want and _want not in _nm:
            continue
        try:
            _m = __import__(_mod)
            if _mod == "route_audit":
                _rr = _m.build()
                _fails = _m.check(_rr)
                _ok2, _line = (not _fails), "  %d 条 · %s" % (
                    _rr["count"], _fails[0] if _fails else "清单一致")
            elif _mod == "annotation_audit":
                _rr = _m.scan()
                _c = _rr["counts"]
                _ok2 = bool(_rr["pass"])
                _line = "  参数 %.1f%%（目标 %.0f%%）· 返回 %.1f%% · Any %.1f%%" % (
                    _c["params_ratio"] * 100, _m.MIN_PARAM * 100,
                    _c["return_ratio"] * 100, _c["any_ratio"] * 100)
            else:
                _rr = _m.scan()
                _c = _rr["counts"]
                _ok2 = bool(_rr["pass"])
                _line = "  %.2f%%（上限 %.0f%%）· %d/%d 行重复" % (
                    _c["ratio"] * 100, _m.MAX_RATIO * 100,
                    _c["dup_lines"], _c["lines"])
        except Exception as _e3:                            # noqa: BLE001
            # 分发包里没有 scripts/ 时跳过（不是失败，也不假装通过）；
            # 但"为什么跳过"要留痕，否则又变成静默吞掉。
            _qnote(_e3, "slash_commands:/audit:9.0 审计器 %s" % _mod)
            continue
        _n += 1
        if not _ok2:
            _extra_bad += 1
        _mark = (f"{C.GREEN}{_OK}{C.RESET}" if _ok2 else f"{C.RED}!!{C.RESET}")
        print("  %s %-34s%s%s" % (_mark, _nm, _line, C.RESET))
    if not _n:
        print(f"{C.YELLOW}[!] 没有名字含「{_want}」的审计项{C.RESET}")
        return None
    _nbad = len(_lit) + _extra_bad
    if _nbad:
        print(f"{C.RED}—— 超线 {_nbad} 项："
              f"{'、'.join(x['name'] for x in _lit)}{C.RESET}")
        print(f"{C.DIM}基线在 scripts/audit_baselines.py；"
              f"口径与 tests/static_scan_guard_test.py 共用{C.RESET}")
    else:
        print(f"{C.GREEN}—— 全部在基线内（只许减，不许涨）{C.RESET}")
    return None


def _slash_proactive_cmd(op, a1, client):
    """`/proactive`：主动提醒出件箱（判定 → 投递 → 可追溯）。

    [2026-11-03 主动闸门接渠道] 触发引擎过门后的提醒落在服务端
    `<数据根>/proactive_outbox.jsonl`；这里给 CLI 一个入口看历史/清空。
    与工具 `proactive action=inbox` 同一份数据（三界面一致）。
    """
    if op != "/proactive":
        return _UNHANDLED
    if client is None:
        print(f"{C.YELLOW}[!] 需要后端服务：/proactive 读的是服务端出件箱{C.RESET}")
        return None
    sub = (a1 or "").strip().lower()
    if sub in ("stats", "统计"):
        try:
            s = client.proactive_stats()
        except Exception as e:                               # noqa: BLE001
            print(f"{C.RED}[!!] 统计读取失败：{type(e).__name__}: {e}{C.RESET}")
            return None
        if isinstance(s, dict) and s.get("error"):
            print(f"{C.RED}[!!] 统计读取失败：{s.get('error')}{C.RESET}")
            return None
        ob = s.get("outbox") or {}
        gate = s.get("gate") or {}
        wh = s.get("webhook") or {}
        print(f"{C.GREEN}主动链路统计{C.RESET}")
        print("  出件箱：今日 %d 条 / 共 %d 条"
              % (int(ob.get("today") or 0), int(ob.get("total") or 0)))
        days = ob.get("days") or []
        if days:
            print("  近 7 天：%s" % "  ".join(
                "%s %d" % (str(d.get("day"))[-5:], int(d.get("count") or 0))
                for d in days))
        print("  闸门：%s ｜ 今日已用 %d/%d（剩 %d）｜ 门槛 %.2f ｜ 静默 %s"
              % ("开" if gate.get("events_enabled") else "关",
                 int(gate.get("used_today") or 0),
                 int(gate.get("max_per_day") or 0),
                 int(gate.get("remaining") or 0),
                 float(gate.get("min_score") or 0),
                 gate.get("quiet") or "-"))
        print("  外送：%s" % ("webhook 已配置" if wh.get("configured")
                            else "未配置（只看界面/outbox）"))
        dec = s.get("decisions") or {}
        if dec:
            rate = dec.get("act_rate")
            print("  判定：今日 %d 次 ｜ 放行 %d / 拦下 %d ｜ 放行率 %s ｜ 平均分 %s"
                  % (int(dec.get("today") or 0), int(dec.get("acts") or 0),
                     int(dec.get("skips") or 0),
                     ("%.0f%%" % (float(rate) * 100)) if rate is not None else "-",
                     ("%.2f" % dec.get("avg_score"))
                     if dec.get("avg_score") is not None else "-"))
            rr = dec.get("by_reason") or []
            if rr:
                print("  拦下原因：" + "；".join(
                    "%s ×%d" % (str(r.get("reason"))[:28], int(r.get("count") or 0))
                    for r in rr[:4]))
            kk = dec.get("by_kind") or []
            if kk:
                print("  按类型：" + "；".join(
                    "%s 放行%d/拦%d" % (str(k.get("kind"))[:18],
                                        int(k.get("acts") or 0),
                                        int(k.get("skips") or 0))
                    for k in kk[:4]))
        return None
    if sub in ("clear", "清空"):
        try:
            r = client.proactive_clear()
        except Exception as e:                               # noqa: BLE001
            print(f"{C.RED}[!!] 清空失败：{type(e).__name__}: {e}{C.RESET}")
            return None
        if isinstance(r, dict) and r.get("ok"):
            print(f"{C.GREEN}[ok] 已清空主动提醒出件箱{C.RESET}")
        else:
            print(f"{C.YELLOW}[!] 没有可清空的提醒{C.RESET}")
        return None
    try:
        d = client.proactive_outbox(30)
    except Exception as e:                                   # noqa: BLE001
        print(f"{C.RED}[!!] 读取失败：{type(e).__name__}: {e}{C.RESET}")
        return None
    if isinstance(d, dict) and d.get("error"):
        print(f"{C.RED}[!!] 读取失败：{d.get('error')}{C.RESET}")
        return None
    items = (d or {}).get("items") or []
    if not items:
        print(f"{C.DIM}主动出件箱是空的（过闸门的提醒会出现在这里）{C.RESET}")
        return None
    print(f"{C.GREEN}主动提醒（最近 {len(items)} 条）{C.RESET}")
    for it in items[-15:]:
        print("  %s %s：%s"
              % (C.DIM + str(it.get("ts") or "") + C.RESET,
                 str(it.get("title") or "主动提醒"),
                 str(it.get("content") or "")[:160]))
    print(f"{C.DIM}清空：/proactive clear ｜ 界面里也会实时弹出（proactive 事件）{C.RESET}")
    return None


def _slash_eval_cmd(op, client):
    """`/eval`：最近一次离线评测（`xlly eval all`）总览 + 基线 Δ。

    [2026-11-03 评测驱动] 三界面共用 `<数据根>/eval/eval-all.json`：
    有服务端走 `/v1/eval/last`，没有就本地读同一份文件（CLI 与 daemon 同数据根）。
    """
    if op != "/eval":
        return _UNHANDLED
    d = None
    if client is not None:
        try:
            d = client.eval_last()
        except Exception:                                    # noqa: BLE001
            d = None
    if not isinstance(d, dict) or not d.get("ok"):
        try:
            from ...server import routes_admin as _ra
            d = _ra.eval_last_report()
        except Exception:                                    # noqa: BLE001
            d = None
    if not isinstance(d, dict) or not d.get("ok"):
        print(f"{C.DIM}还没有评测结果：先跑 `xlly eval all`（离线、免费）{C.RESET}")
        return None
    rep = d.get("report") or {}
    s = rep.get("summary") or {}
    print(f"{C.GREEN}离线评测总览{C.RESET}（{d.get('mtime') or d.get('path')}）")
    print("  主动闸门：通过率 %s%% ｜ 误放行 %s ｜ 误拦截 %s"
          % (s.get("proactive_pass_rate"), s.get("proactive_misallow"),
             s.get("proactive_misblock")))
    print("  记忆检索：precision %s ｜ recall %s ｜ hit@k %s%%"
          % (s.get("memory_precision"), s.get("memory_recall"),
             s.get("memory_hit_rate")))
    try:
        from ...eval import baseline as _bl
        for kind, label in (("proactive", "主动闸门"), ("memory", "记忆检索")):
            dd = ((rep.get(kind) or {}).get("baseline") or {})
            for line in _bl.format_diff(dd):
                print(f"{C.DIM}{label} {C.RESET}{line}")
    except Exception as _e:                                  # noqa: BLE001
        print(f"{C.DIM}（Δ 解析跳过：{_e}）{C.RESET}")
    print(f"{C.DIM}更新基线：xlly eval all --update-baseline{C.RESET}")
    return None


def _slash_channels_eval_cmds(op, a1, client):
    """`/proactive` 与 `/eval` 的合并分发（两个都只是读数据、互不依赖）。

    单独抽出来是为了让 `_slash` 主分发函数保持在 120 行预算内（code_budget）。
    """
    r = _slash_proactive_cmd(op, a1, client)
    if r is not _UNHANDLED:
        return r
    return _slash_eval_cmd(op, client)


def _slash_trace_cmd(op, line):
    """`/trace`：列出 / 查看 / 回放 agent 轨迹。"""
    if op != "/trace":
        return _UNHANDLED
    # [2026-10-16 新增·接上断链] 轨迹查看 / 回放。
    # 写端早就接着（`agent/loop.py:1043` 每轮 `start_trace`），Web 也有 `/v1/traces`，
    # **唯独 CLI 没有入口** —— `trace/viewer.load_and_render` 与
    # `trace/replay.replay` 一直零调用（本轮从孤儿清单里挖出来的）。
    from ...trace import recorder as _tr
    from ...trace import viewer as _tv
    from ...trace import replay as _trp
    # 从**整行**重解析（不要用 a1/a2：`/trace --day 1999-01-01` 时 a1 就是 "--day"，
    # 会被当成子命令 —— 写用例时正是这样红了一次）。
    _sp = line.split(maxsplit=1)
    _args = _sp[1].strip() if len(_sp) > 1 else ""
    _day = ""
    _mday = re.search(r"--day\s+(\d{4}-\d{2}-\d{2})", _args)
    if _mday:
        _day = _mday.group(1)
        _args = (_args[:_mday.start()] + _args[_mday.end():]).strip()
    _step = "--step" in _args
    _args = _args.replace("--step", "").strip()
    _parts = _args.split(maxsplit=1)
    _sub = _parts[0] if _parts else ""
    _rest_all = _parts[1].strip() if len(_parts) > 1 else ""
    _where = _day or "今天"
    if _sub in ("stats", "统计", "性能"):
        # [2026-11-03] 性能摘要：模型/工具耗时占比 + 单次最慢 TopN + 工具排行。
        _mdays = re.search(r"--days\s+(\d+)", _args)
        _days = int(_mdays.group(1)) if _mdays else 1
        from ...trace import stats as _tstat
        _tstat.render(max(1, min(30, _days)))
        return None
    if not _sub or _sub in ("list", "列表"):
        _ids = _tr.list_traces(_day or None)
        if not _ids:
            print(f"{C.DIM}{_where}还没有轨迹（每轮对话都会记一条）{C.RESET}")
            return None
        print(f"{C.GREEN}轨迹（{_where}）：{len(_ids)} 条{C.RESET}")
        for _tid in _ids[-10:]:
            _rs = _tr.load_trace(_tid, _day or None)
            _nm = next((r.get("name") for r in _rs
                        if r.get("type") == "trace_start"), "")
            _nev = sum(1 for r in _rs if r.get("type") == "event")
            print(f"  {C.CYAN}{_tid}{C.RESET}  {str(_nm)[:28]}  "
                  f"{C.DIM}{_nev} 个事件{C.RESET}")
        print(f"{C.DIM}看某条：/trace <id> ｜ 按序回放：/trace replay <id>"
              f" ｜ 性能摘要：/trace stats [--days N]"
              f" ｜ 往日：加 --day YYYY-MM-DD{C.RESET}")
        return None
    if _sub in ("replay", "回放"):
        if not _rest_all:
            print(f"{C.YELLOW}[!!] 用法：/trace replay <id> [--day YYYY-MM-DD] "
                  f"[--step]{C.RESET}")
            return None
        if not _tr.load_trace(_rest_all, _day or None):
            print(f"{C.RED}[!!] 找不到轨迹 {_rest_all}（{_where}）{C.RESET}")
            return None
        _trp.replay(_rest_all, _day or None, step_by_step=_step)
        return None
    if not _tr.load_trace(_sub, _day or None):
        print(f"{C.RED}[!!] 找不到轨迹 {_sub}（{_where}）；"
              f"先 /trace 列出今天有哪些{C.RESET}")
        return None
    _tv.load_and_render(_sub, _day or None)
    return None
