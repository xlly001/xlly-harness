# -*- coding: utf-8 -*-
"""把项目自带的几件审计跑一遍，给出"超没超线"的结论。

为什么做成一个可复用的模块：CLI 的 `/audit` 命令要用它，测试守卫也用它 ——
**口径只有一份**（基线在 `scripts/audit_baselines.py`）。

每件审计都是**只读**的：扫源码、不写盘、不联网。

用法：
    python scripts/audit_all.py            # 人看的一行一条
    python scripts/audit_all.py --json     # 机器读
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


#: 每个扫描块**可能**产出的条目名。两个用途共用这一批字符串：
#: `add()` 的筛选口径（`only in 条目名`）与扫描块的惰性闸门 `_need()`。
#: [2026-11-08 修·惰性只做了一半] 旧闸门吃的是"块关键词"（`_wanted("孤儿")`），
#: 而 `/audit` 命令行压根没把筛选词传进来（`_aa.run()` 无参）——于是
#: `/audit 工具 schema` 与 `/audit 根本不存在` 都是 60s 全量扫描。
#: 现在闸门与显示过滤**同一口径**（都按条目名），筛选才真的省掉扫描。
_NAMES_ORPHAN = ("孤儿·死码 D1", "孤儿·未接线 D2", "孤儿·真逻辑", "孤儿·转调壳",
                 "孤儿·待核实（待办长度）", "孤儿·核实清单过时条目", "孤儿审计")
_NAMES_TOOL = ("工具 schema·A 类（声明了函数没有）",
               "工具 schema·B 类（必填但没这个参数）",
               "工具 schema·C 类（有实现没声明）", "工具 schema 审计")
_NAMES_CONFIG = ("配置·映射了却零引用", "配置·没人读的键", "配置消费审计",
                 "配置·未登记（只能手改 toml）", "配置登记审计")
_NAMES_FAILPATH = ("失败路径·伪装成空结果", "失败路径·写失败值没人看", "失败路径审计")
_NAMES_PORTABLE = ("便携·盘外持久路径", "便携路径审计")
_NAMES_ROOTENV = ("数据根·setdefault 落盘键", "数据根·写目标状态却用共享根", "数据根审计")


def _root_env_block(add, note_skips):
    """数据根环境变量两件审计（从 `run()` 里整段提出来，控函数体在 120 行内）。

    [2026-11-07 加] 由来：`tests/` 里 `environ.setdefault(XLLY_DATA, ...)`
    在 `run_tests.bat`（恒设 XLLY_DATA）下不覆盖共享根 → 写进共享/真实根；
    实参先求值又让 `mkdtemp` 白建目录（孤儿）。改强制赋值只消灭「污染+孤儿」，
    **泄漏不减**。详情必须带 `文件:行号`，不许只报数字。
    """
    import audit_baselines as B
    try:
        import root_env_audit as RE
        r = RE.scan(ROOT)
        add("数据根·setdefault 落盘键", r.get("count", 0),
            B.ROOT_ENV_SETDEFAULT,
            "、".join("%s:%s" % (x["file"], x["line"])
                     for x in (r.get("items") or [])[:3]))
        w = RE.scan_goal_writers(ROOT)
        add("数据根·写目标状态却用共享根", len(w), B.GOAL_WRITER_SHARED_ROOT,
            "、".join("%s:%s" % (x["file"], x["line"]) for x in w[:3]))
        note_skips("数据根", r.get("parse_failed"))
    except Exception as e:                                           # noqa: BLE001
        add("数据根审计", -1, 0, "跑不起来：%s" % e, ok=False)


def run(only=None):
    """跑全部（或指定）审计，返回 [{"name","value","baseline","ok","detail"}]。"""
    import audit_baselines as B
    out = []

    def add(name, value, baseline, detail="", ok=None):
        if only and only not in name:
            return
        out.append({"name": name, "value": value, "baseline": baseline,
                    "ok": (value <= baseline) if ok is None else ok,
                    "detail": detail})

    # [2026-10-25 提速·惰性扫描] 旧实现先全量扫描、add() 才按 only 过滤：
    # `/audit 工具 schema` 也要白跑孤儿审计（约 90s，AST 扫全仓两遍）。
    # 改为扫描块按 only 惰性跳过 —— 筛选即秒回，全量（only=None）行为不变。
    # [2026-11-08] 闸门改成按**条目名**判断（见 _NAMES_* 注释），与 add() 同口径；
    # 只认块关键词时，`/audit D1` 这类按条目名筛的词会漏块。
    def _need(names):
        if not only:
            return True
        return any(only in nm for nm in names)

    #: 审计自身"静默跳过"的条目（解析失败的文件 / 读不到签名的工具）。
    #  这是最阴的病：审计看起来扫过、其实漏了一整份文件 —— 汇总成一条指标盯着。
    skips = []

    def note_skips(where, items):
        for x in (items or []):
            skips.append("%s:%s" % (where, x.get("file") or x.get("name") or "?"))

    if _need(_NAMES_ORPHAN):
        try:
            import orphan_audit as OA
            r = OA.scan()
            add("孤儿·死码 D1", len(r["D1"]), B.ORPHAN_D1)
            add("孤儿·未接线 D2", len(r["D2"]), B.ORPHAN_D2)
            q = OA.qualified_orphans()
            add("孤儿·真逻辑", len(q["confirmed"]), B.ORPHAN_CONFIRMED)
            add("孤儿·转调壳", len(q["confirmed_wrappers"]), B.ORPHAN_WRAPPERS)
            # [2026-10-16 新增] 把"候选"与"待办"分开：真逻辑孤儿里还没逐个核实的才是活。
            add("孤儿·待核实（待办长度）", len(q.get("untriaged") or []),
                B.ORPHAN_UNTRIAGED,
                "已核实良性 %d 个（scripts/orphan_triaged.py）" % len(q.get("triaged") or []))
            add("孤儿·核实清单过时条目", len(q.get("stale_triaged") or []),
                B.ORPHAN_TRIAGED_STALE,
                "清单里写了、但它已不在孤儿中" if q.get("stale_triaged") else "")
            note_skips("孤儿", r.get("parse_failed"))
            note_skips("孤儿·限定名", q.get("parse_failed"))
        except Exception as e:                                       # noqa: BLE001
            add("孤儿审计", -1, 0, "跑不起来：%s" % e, ok=False)

    if _need(_NAMES_TOOL):
        try:
            import tool_schema_audit as TS
            t = TS.scan()
            add("工具 schema·A 类（声明了函数没有）", len(t.get("A_schema_only") or []), 0)
            add("工具 schema·B 类（必填但没这个参数）",
                len(t.get("B_missing_required") or []), 0)
            add("工具 schema·C 类（有实现没声明）",
                len(t.get("C_undeclared") or []), B.SCHEMA_UNDECLARED,
                "已核实：%s" % ", ".join(x["name"] for x in (t.get("C_undeclared") or [])))
            note_skips("工具 schema·签名", t.get("sig_failed"))
        except Exception as e:                                       # noqa: BLE001
            add("工具 schema 审计", -1, 0, "跑不起来：%s" % e, ok=False)

    if _need(_NAMES_CONFIG):
        try:
            import config_consumer_audit as CC
            c = CC.scan(ROOT)
            add("配置·映射了却零引用", len(c.get("unused") or []), 0)
            add("配置·没人读的键", len(c.get("no_read") or []), B.CONFIG_UNREAD,
                "已知未接线：%s" % ", ".join(x["key"] for x in (c.get("no_read") or [])))
        except Exception as e:                                       # noqa: BLE001
            add("配置消费审计", -1, 0, "跑不起来：%s" % e, ok=False)

        try:
            import config_registration_audit as CR
            cr = CR.scan(ROOT)
            add("配置·未登记（只能手改 toml）", len(cr.get("missing") or []),
                B.CONFIG_UNREGISTERED)
        except Exception as e:                                       # noqa: BLE001
            add("配置登记审计", -1, 0, "跑不起来：%s" % e, ok=False)

    if _need(_NAMES_FAILPATH):
        try:
            import silent_swallow_audit as SS
            s = SS.scan()
            se = [x for x in (s.get("items") or [])
                  if x.get("silent_empty") and not x.get("marked_ok")]
            add("失败路径·伪装成空结果", len(se), B.SILENT_EMPTY)
            g = SS.write_shape_gaps()
            add("失败路径·写失败值没人看", len(g.get("items") or []), 0)
            note_skips("失败路径", s.get("parse_failed"))
            note_skips("失败路径·形态②", g.get("parse_failed"))
        except Exception as e:                                       # noqa: BLE001
            add("失败路径审计", -1, 0, "跑不起来：%s" % e, ok=False)

    if _need(_NAMES_PORTABLE):
        try:
            import portable_path_audit as PP
            p = PP.scan()
            add("便携·盘外持久路径", len(p.get("items") or []), B.OUTSIDE_PATHS)
            note_skips("便携", p.get("parse_failed"))
        except Exception as e:                                       # noqa: BLE001
            add("便携路径审计", -1, 0, "跑不起来：%s" % e, ok=False)

    # [2026-11-07 加] 数据根环境变量两件审计：整段在 `_root_env_block()` 里
    # （只读扫描 + 「详情必须带文件:行号」的理由见该函数 docstring）。
    if _need(_NAMES_ROOTENV):
        _root_env_block(add, note_skips)

    # 汇总：审计自身"静默跳过"了多少（必须为 0 —— 审计漏扫比代码有问题更难发现）
    add("审计自身·静默跳过", len(skips), B.AUDIT_SILENT_SKIPS,
        ("、".join(skips[:3]) + ("…" if len(skips) > 3 else "")) if skips else "")

    return out


def format_lines(res=None):
    """给人看的一行一条（带 ✓/!!）。"""
    res = run() if res is None else res
    lines = []
    for x in res:
        mark = "✓" if x["ok"] else "!!"
        lines.append("%s %-32s %4d / 基线 %-4d %s"
                     % (mark, x["name"], x["value"], x["baseline"], x["detail"]))
    bad = [x for x in res if not x["ok"]]
    lines.append("—— 共 %d 项，超线 %d 项" % (len(res), len(bad)))
    return lines


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    res = run()
    if "--json" in argv:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for ln in format_lines(res):
            print(ln)
    return 1 if any(not x["ok"] for x in res) else 0


if __name__ == "__main__":
    sys.exit(main())
