# -*- coding: utf-8 -*-
"""xlly 架构（XLLY 专属融合架构）：形态选择 / 编排 / 代码闸 / 早停 / 诚实边界。

[2026-10-11 新增] 被测的是"专属架构"这个说法能不能站住 —— 所以钉死的都是**可证伪**的点：

  1. 它是编排层最后注册的一个（v2 M4 起为第 12 个），且**没有抢默认**
     （默认仍是 react，未显式选择时行为不变）；
  2. signals/route 是纯函数：确定性、有界、只从形态目录里挑、**绝不挑自己**（不自我递归）；
  3. "特征 -> 形态"的映射逐条钉死（跨平台 / 取舍 / 多步 / 小活 / 有校验器 / 有未知）；
  4. 有代码校验器时 **命中即停**，且判定来自**代码**（不是模型自述"我做对了"）；
  5. 没有代码校验器时 **不许**声称选优/裁定 —— 文本与证据都要如实说"没有代码裁定"；
  6. 形态收据齐全：每段有 arch/role/why/判定，forms_used ⊆ 形态目录 + 记账层；
  7. 预算闸真的会停（max_rounds=1 时第 2 段根本不跑），不是写来好看的。

全程离线：注入假 loop / 假 runner，**不调模型**。

运行：python tests/arch_xlly_test.py
"""
import atexit
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import Collect, FakeLoop, FakeRunner  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_main_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.arch import (  # noqa: E402
    ArchContext, current_name, get_arch, list_archs, run_arch,
)
from xlly_harness.arch.xlly import (  # noqa: E402
    FORMS, XllyArch, profile_of, route, signals,
)

FAILS = []

#: 被编排的十一个形态（xlly 自己是第 12 个；v2 M4 起加了 fleet）
ELEVEN = ("react", "plan_execute", "reflexion", "debate", "union", "probe", "port",
          "frugal", "cascade", "tournament", "fleet")

HIT = [{"kind": "file_exists", "path": "out.txt"}]
MISS = [{"kind": "file_exists", "path": "绝不存在的东西.txt"}]


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def prof_of(goal, verifiers=None, max_steps=None):
    """只做特征面（不跑任何形态）：用来单测 route()。"""
    data = {"verifiers": list(verifiers)} if verifiers is not None else {}
    ctx = ArchContext(goal=goal, history=[], runner=FakeRunner(), loop_runner=FakeLoop(),
                      max_steps=max_steps, data=data)
    return profile_of(goal, ctx)


def names_of(stages):
    return [s["arch"] for s in stages]


def reply(spec):
    """给各架构的桩件回答（形状照抄 tests/arch_cli_test.py 与 scripts 里的那份）。

    注意签名：`_arch_fakes.FakeRunner` 的可调用形态是 `replies(spec)`（传整个 spec），
    不是 `replies(role, task)` —— 写成后者会 TypeError，而被测架构把异常吞成
    "这一段没做成"，于是**测试会假绿**（本轮实测踩到）。
    """
    role = str((spec or {}).get("role") or "")
    t = str((spec or {}).get("task") or "")
    if role == "planner" and "lane" in t:
        return ('{"lanes":[{"laneId":"A","title":"数据层","scope":"只动存储"},'
                '{"laneId":"B","title":"接口层","scope":"只动 API"}]}')
    if role == "planner":
        return ('{"steps":[{"step":"读配置确认现状","platforms":[],"branch":"",'
                '"verify":"看配置"}]}')
    if role == "architect":
        return '[{"title":"第一步","task":"甲"},{"title":"第二步","task":"乙"}]'
    if role == "reviewer":
        return "PASS"
    if role == "summarizer":
        return "【结论】已按契约交付；缺口如实标注。\n【平台矩阵】见下。"
    if "lane：" in t:
        return ('{"laneId":"A","title":"产出","deliverable":"具体产出",'
                '"requires":[],"provides":["字段命名约定"],"confidence":0.8}')
    return "按我的视角：应该这样做。"


def run(goal, **kw):
    ctx = ArchContext(goal=goal, history=kw.pop("history", []),
                      runner=FakeRunner(replies=reply), loop_runner=FakeLoop("产出：已完成"),
                      **kw)
    return run_arch("xlly", goal, ctx=ctx)


# ── T1 注册与并列 ────────────────────────────────────────────
def t1_registry():
    print("\n[T1] 注册：最后注册的一个，且不抢默认")
    names = [a["name"] for a in list_archs()]
    check("十二个架构都注册了", set(names) == set(ELEVEN) | {"xlly"}, names)
    check("默认架构仍是 react（未显式选择时行为不变）", current_name() == "react",
          current_name())
    rows = {a["name"]: a for a in list_archs()}
    check("xlly 的 priority 最高（75 > tournament 70）",
          rows["xlly"]["priority"] == 75 and rows["tournament"]["priority"] == 70,
          (rows["xlly"]["priority"], rows["tournament"]["priority"]))
    check("xlly 的 needs = loop + runner", set(rows["xlly"]["needs"]) == {"loop", "runner"},
          rows["xlly"]["needs"])
    check("FORMS 恰好是除 xlly 外的全部（含 v2 M4 的 fleet；这就是不自我递归的闸）",
          set(FORMS) == set(names) - {"xlly"}, FORMS)
    check("按名字取得到、且是 XllyArch", get_arch("xlly").name == "xlly"
          and isinstance(get_arch("xlly"), XllyArch))
    check("未知架构名仍回退 react（本层不因新增架构改变回退语义）",
          get_arch("不存在").name == "react")


# ── T2 route()：纯函数、有界、不挑自己 ───────────────────────
def t2_route_pure():
    print("\n[T2] route()：纯函数 / 确定性 / 有界 / 不挑自己")
    goals = ["改个日志格式", "把某件事做完", "不确定该选哪个方案，查一下再定",
             "让这个仓库在 Windows / Termux / macOS 都能跑", "重构并实现导出功能",
             "统一改造多个模块并迁移配置"]
    bad_arch, empty_why, has_self, nondet = [], [], [], []
    for g in goals:
        p = prof_of(g)
        st = route(p)
        if names_of(st) != names_of(route(p)):
            nondet.append(g)
        if len(st) > 4:
            bad_arch.append((g, "超过 4 段"))
        for s in st:
            if s["arch"] not in FORMS:
                bad_arch.append((g, s["arch"]))
            if s["arch"] == "xlly":
                has_self.append(g)
            if not s.get("why") or not s.get("role"):
                empty_why.append((g, s))
    check("同样输入 -> 同样清单（确定性）", not nondet, nondet)
    check("每段都只从形态目录里挑", not bad_arch, bad_arch)
    check("清单里绝不出现 xlly 自己", not has_self, has_self)
    check("每段都带 why 与 role（收据可审）", not empty_why, empty_why)
    check("段数有上限（ARCH_XLLY_MAX_STAGES 默认 4）", all(len(route(prof_of(g))) <= 4
                                                          for g in goals))


# ── T3 特征 -> 形态：逐条钉死 ────────────────────────────────
def t3_mapping():
    print("\n[T3] 特征 -> 形态（五类信号 + 有无代码校验器）")
    cases = [
        ("改个日志格式", None, ["react"], "小活 + 无校验 -> 只跑 react（不给自己加戏）"),
        ("把某件事做完", None, ["react", "reflexion"],
         "普通目标 + 无校验 -> react + 模型自评"),
        ("把某件事做完", HIT, ["cascade"], "有代码校验器 -> cascade（省档先试，不过才升档）"),
        ("重构并实现导出功能", None, ["plan_execute", "reflexion"],
         "多步 + 无校验 -> 先规划再执行 + 自评"),
        ("重构并实现导出功能", HIT, ["union"],
         "多步 + 预算宽裕 + 有校验 -> union 切 lane"),
        ("选哪个方案更好", HIT, ["tournament"], "取舍 + 有校验 -> 多角度 + 代码裁定"),
        ("选哪个方案更好", None, ["debate"], "取舍 + 无校验 -> 多角色 + 收敛（不声称选优）"),
        ("让这个仓库在 Windows 与 Termux 都能跑", None, ["port"],
         "跨平台 -> port 主执行（宿主能力面由代码勘察）"),
        ("不确定该选哪个方案，查一下再定", HIT, ["probe", "tournament"],
         "有未知 + 取舍 + 有校验 -> 先取证，再多角度裁定"),
    ]
    for goal, ver, want, why in cases:
        p = prof_of(goal, verifiers=ver, max_steps=1)      # max_steps=1 -> 预算档 roomy
        got = names_of(route(p))
        check(why, got == want, "得到 %s / 期望 %s" % (got, want))
    # 预算紧（余量账装不下几步）：主段交给 frugal，而且**不加**自评段
    p = prof_of("重构并实现导出功能")
    p["budget"]["tier"] = "tight"
    check("预算紧 + 无校验 -> 主段改用 frugal，且不加自评段（钱花在干活上）",
          names_of(route(p)) == ["frugal"], names_of(route(p)))
    p["verifiers"] = list(HIT)
    check("预算紧 + 有校验 -> 仍然走 frugal（最紧的那本账说话）",
          names_of(route(p)) == ["frugal"], names_of(route(p)))
    check("signals 把命中的词也带出来（可审）",
          signals("让 Windows 与 Termux 都能跑")["port_hits"] != [], None)


# ── T4 命中即停：判定来自代码 ────────────────────────────────
def t4_hit_stops():
    print("\n[T4] 有代码校验器：命中即停 + 判定来自代码")
    tmp = tempfile.mkdtemp(prefix="xlly_hit_")
    with open(os.path.join(tmp, "out.txt"), "w", encoding="utf-8") as f:
        f.write("ok")
    goal = "不确定该选哪个方案，查一下再定"
    events = Collect()
    ctx = ArchContext(goal=goal, history=[], runner=FakeRunner(replies=reply),
                      loop_runner=FakeLoop("产出：已完成"), max_rounds=3, max_steps=3,
                      data={"cwd": tmp, "verifiers": HIT})
    res = run_arch("xlly", goal, ctx=ctx, on_step=events)
    ev = res.get("evidence") or {}
    check("计划两段（probe -> tournament）",
          names_of(ev.get("route") or []) == ["probe", "tournament"],
          names_of(ev.get("route") or []))
    check("第 1 段后代码校验通过 -> 提前停止，第 2 段不跑",
          ev.get("stages_used") == 1 and "提前停止" in str(ev.get("stop_reason")),
          (ev.get("stages_used"), ev.get("stop_reason")))
    check("最终判定是代码给的 pass", ev.get("final_verdict") == "pass",
          ev.get("final_verdict"))
    check("结果 ok=True", res.get("ok") is True, res.get("ok"))
    check("事件里有 arch_start / arch_step（外部能看到编排）",
          "arch_start" in events.kinds() and "arch_step" in events.kinds(),
          events.kinds())


# ── T5 全不通过：如实说失败 ──────────────────────────────────
def t5_all_fail_is_honest():
    print("\n[T5] 代码校验判失败：ok=False + 如实列出，不编造")
    goal = "选哪个方案更好"
    ctx = ArchContext(goal=goal, history=[], runner=FakeRunner(replies=reply),
                      loop_runner=FakeLoop("产出：已完成"), max_rounds=2, max_steps=3,
                      data={"cwd": tempfile.mkdtemp(prefix="xlly_miss_"), "verifiers": MISS})
    res = run_arch("xlly", goal, ctx=ctx)
    ev = res.get("evidence") or {}
    check("判定为 fail", ev.get("final_verdict") == "fail", ev.get("final_verdict"))
    check("ok=False", res.get("ok") is False, res.get("ok"))
    check("reason 说清是『代码校验未通过』", "代码校验未通过" in str(res.get("reason")),
          res.get("reason"))
    check("交付文本里列出了失败项", "失败项" in str(res.get("output")), None)


# ── T6 无代码裁判：不许声称选优 ──────────────────────────────
def t6_no_judge_honesty():
    print("\n[T6] 没有代码校验器：不许声称『选优/裁定』")
    res = run("把某件事做完", max_rounds=2, max_steps=3)
    ev = res.get("evidence") or {}
    out = str(res.get("output"))
    check("证据里 has_code_judge=False", ev.get("has_code_judge") is False,
          ev.get("has_code_judge"))
    check("文本写明『没有代码裁定』", "没有代码裁定" in out, None)
    check("文本写明『不算选优』", "不算选优" in out, None)
    check("诚实边界里点出『没有代码裁判』",
          any("没有代码裁判" in n for n in (ev.get("honest_notes") or [])),
          ev.get("honest_notes"))
    check("没校验器时宁可只跑 react + 自评，也不开多角度选优",
          names_of(ev.get("route") or []) == ["react", "reflexion"],
          names_of(ev.get("route") or []))


# ── T7 形态收据：齐全且可审 ──────────────────────────────────
def t7_receipt():
    print("\n[T7] 形态收据：用了哪几种 / 凭什么 / 判定 / 账单")
    res = run("把某件事做完", max_rounds=2, max_steps=3)
    ev = res.get("evidence") or {}
    out = str(res.get("output"))
    check("目录给全了全部形态", list(ev.get("forms_catalogue") or []) == list(FORMS),
          ev.get("forms_catalogue"))
    check("forms_used ⊆ 形态目录 + 记账层 frugal",
          set(ev.get("forms_used") or []) <= set(FORMS) | {"frugal"},
          ev.get("forms_used"))
    check("记账层明确写在证据里（governor=frugal）", ev.get("governor") == "frugal",
          ev.get("governor"))
    log = ev.get("stage_log") or []
    check("每段都有 arch/role/why/判定/用量",
          bool(log) and all(set(("arch", "role", "why", "ok", "tokens", "gate")) <= set(r)
                            for r in log), log)
    check("每段的 arch 都在形态目录里", all(r["arch"] in FORMS for r in log), log)
    check("交付文本含『形态收据』与『成本账单』",
          "形态收据" in out and "成本账单" in out, None)
    check("证据里标出四处纯代码闸",
          list(ev.get("code_gates") or []) == ["signals", "route", "run_verifiers",
                                               "budget_governor"],
          ev.get("code_gates"))


# ── T8 预算闸：真的会停 ──────────────────────────────────────
def t8_budget_gate():
    print("\n[T8] 成本闸：轮次用尽 -> 后面的段根本不跑")
    tmp = tempfile.mkdtemp(prefix="xlly_gate_")
    with open(os.path.join(tmp, "out.txt"), "w", encoding="utf-8") as f:
        f.write("ok")
    goal = "不确定该选哪个方案，查一下再定"
    ctx = ArchContext(goal=goal, history=[], runner=FakeRunner(replies=reply),
                      loop_runner=FakeLoop("产出：已完成"), max_rounds=1, max_steps=3,
                      data={"cwd": tmp, "verifiers": MISS})
    res = run_arch("xlly", goal, ctx=ctx)
    ev = res.get("evidence") or {}
    check("计划 2 段但只跑了 1 段", ev.get("stages_planned") == 2
          and ev.get("stages_used") == 1, (ev.get("stages_planned"), ev.get("stages_used")))
    check("停止原因写的是成本闸（达到最大轮次）",
          "成本闸" in str(ev.get("stop_reason")) and "达到最大轮次" in str(ev.get("stop_reason")),
          ev.get("stop_reason"))


if __name__ == "__main__":
    t1_registry()
    t2_route_pure()
    t3_mapping()
    t4_hit_stops()
    t5_all_fail_is_honest()
    t6_no_judge_honesty()
    t7_receipt()
    t8_budget_gate()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("xlly 融合架构测试全部通过")
    sys.exit(0)
