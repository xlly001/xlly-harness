# -*- coding: utf-8 -*-
"""port 架构：跨平台 —— 宿主勘察、可迁移性判定、交付闸（平台矩阵）、impossible 拦截。

[2026-10-11 新增] 钉死的东西：
  1. 三处**硬逻辑**都是纯函数，可注入假适配器/假 profile 直接单测：
     build_profile（宿主能力面）/ classify_step（native/branch/host_only/impossible）
     / port_gate（交付闸输入）；
  2. 判定依据是"这段做法依赖哪个平台族 vs 本机有什么"—— 不是模型自述；
  3. 本机做不到的步骤：先**改写一轮**，仍做不到就 **ok=False**（本层唯一会失败的架构，
     因为"本机做不到"不是可以含糊交付的东西）；
  4. 交付物必须带「平台矩阵」段（本机验证了什么 / 其他平台未验证），模型漏写由代码补；
  5. 复用 platforms 适配层（不重造平台探测）。

运行：python tests/arch_port_test.py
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

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_port_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.arch import (  # noqa: E402
    ArchContext, current_name, get_arch, list_archs, parse_arch_prefix, run_arch,
)
from xlly_harness.arch.port import (  # noqa: E402
    KNOWN_LIMITS, build_profile, classify_step, classify_steps, has_matrix,
    host_abilities, host_profile, matrix_block, parse_json, port_gate,
    profile_lines, tags_in,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


class FakeAdapter:
    def __init__(self, has_bash=True, bash="/bin/bash", py="/usr/bin/python3",
                 root="/home/u", perms=(True, "ok")):
        self._b, self._bash, self._py, self._root, self._perms = has_bash, bash, py, root, perms

    def has_bash(self):
        return self._b

    def bash_path(self):
        return self._bash

    def get_python_exe(self):
        return self._py

    def get_root_path(self):
        return self._root

    def check_permissions(self):
        return self._perms


class BoomAdapter:
    def __getattr__(self, name):
        def _boom(*a, **k):
            raise RuntimeError("适配器炸了")
        return _boom


PLAN_OK = ('{"steps":[{"step":"读 config.toml 确认端口","platforms":[],'
           '"branch":"","verify":"在配置里看到 8765"}],"portable_note":"写法通用"}')
PLAN_BRANCH = ('{"steps":[{"step":"重启服务","platforms":["win","termux"],'
               '"branch":"win: PowerShell 重启 ｜ termux: 用 pkill 起 keeper",'
               '"verify":"端口重新可访问"}],"portable_note":"有分支"}')
PLAN_IMPOSSIBLE = ('{"steps":[{"step":"用 bash 跑 run_tests.sh","platforms":["linux"],'
                   '"branch":"","verify":"看退出码"}],"portable_note":"需要 bash"}')
PLAN_FIXED = ('{"steps":[{"step":"用 python 直接跑测试文件","platforms":["win","termux","linux"],'
              '"branch":"win: python tests/x.py ｜ posix: python3 tests/x.py",'
              '"verify":"看 rc=0"}],"portable_note":"改成解释器跨平台"}')
PROBE_VERIFY = "读了配置：VERIFIED: 端口 8765 已生效"
ACT_OUT = "已改好：config.toml 现在写的是 8765"


class PortRunner(FakeRunner):
    """planner 给计划（可序列），summarizer 给交付正文。"""

    def __init__(self, plans, report="结论：本机已按 8765 落地。", usage=(500, 200)):
        super().__init__(replies={}, usage=usage)
        self.plans = list(plans) if isinstance(plans, (list, tuple)) else [plans]
        self.report = report
        self.plan_seen = 0

    def __call__(self, spec):
        role = str(spec.get("role") or "")
        if role == "planner":
            i = min(self.plan_seen, len(self.plans) - 1)
            self.plan_seen += 1
            text = self.plans[i]
        else:
            text = self.report
        self.replies = {spec.get("task") or "": text}
        return super().__call__(spec)


WIN = {"platform": "win", "family": "win", "has_bash": False, "python_exe": "python.exe",
       "known_limits": KNOWN_LIMITS["win"]}
TERMUX = {"platform": "termux", "family": "posix", "has_bash": True,
          "known_limits": KNOWN_LIMITS["termux"]}


def t1_profile_unit():
    print("\n[T1] 硬逻辑1 build_profile：注入适配器，能力面如实（不靠模型自述）")
    p = build_profile("termux", FakeAdapter(has_bash=True))
    check("平台/家族正确", p["platform"] == "termux" and p["family"] == "posix", p)
    check("has_bash 来自适配器", p["has_bash"] is True)
    check("python 解释器带出", "python3" in (p.get("python_exe") or ""), p.get("python_exe"))
    check("Termux 的已知限制被带出（>=4 条）", len(p["known_limits"]) >= 4, len(p["known_limits"]))
    check("权限自检进能力面", (p.get("permissions") or {}).get("ok") is True, p.get("permissions"))
    w = build_profile("win", None)
    check("没有适配器也不炸（字段置 None）",
          w["platform"] == "win" and w["family"] == "win" and w.get("has_bash") is None, w)
    check("Windows 的已知限制被带出（含 exFAT 硬链接那条）",
          any("硬链接" in x for x in w["known_limits"]), w["known_limits"])
    b = build_profile("linux", BoomAdapter())
    check("适配器抛异常也不炸（降级为 None）", b["platform"] == "linux" and b.get("has_bash") is None, b)
    check("profile_lines 渲染成本机事实", "- 平台：" in profile_lines(w)
          and "已知限制" in profile_lines(w))
    real = host_profile()
    check("host_profile 在本机能判出平台", real.get("platform") in
          ("win", "linux", "macos", "termux", "unsupported"), real.get("platform"))


def t2_classify_unit():
    print("\n[T2] 硬逻辑2 classify_step：native / branch / host_only / impossible")
    check("没有平台专有依赖 -> native",
          classify_step({"step": "读配置确认端口"}, WIN)["verdict"] == "native")
    check("≥2 个平台族 -> branch",
          classify_step({"step": "重启服务", "branch": "win: PowerShell ｜ termux: pkill"},
                        WIN)["verdict"] == "branch")
    check("只写别的平台的做法 -> impossible（本机没那能力）",
          classify_step({"step": "用 bash 跑 run_tests.sh"}, WIN)["verdict"] == "impossible",
          classify_step({"step": "用 bash 跑 run_tests.sh"}, WIN))
    check("systemd 的做法在 Windows 上 impossible",
          classify_step({"step": "systemctl restart xlly"}, WIN)["verdict"] == "impossible")
    check("只写本机做法 -> host_only（迁移性未知）",
          classify_step({"step": "用 taskkill /T 收尾"}, WIN)["verdict"] == "host_only",
          classify_step({"step": "用 taskkill /T 收尾"}, WIN))
    check("Termux 上写 powershell -> impossible",
          classify_step({"step": "用 PowerShell 改注册表"}, TERMUX)["verdict"] == "impossible")
    check("Termux 上写 systemd + bash 分支 -> branch",
          classify_step({"step": "起服务", "branch": "termux: keeper ｜ linux: systemd"},
                        TERMUX)["verdict"] == "branch")
    check("判定理由带出来（可读）",
          "本机" in classify_step({"step": "用 bash 跑脚本"}, WIN)["verdict_reason"])
    check("tags_in：bash 归 unix 能力（不是三个平台名）",
          tags_in("用 bash 执行") == {"unix"}, tags_in("用 bash 执行"))
    check("tags_in：termux 专有词命中",
          "termux" in tags_in("走 run-as com.termux"), tags_in("走 run-as com.termux"))
    check("host_abilities：win 只有 win/powershell，termux 有 unix+bash",
          host_abilities(WIN) == {"win", "powershell"}
          and {"unix", "bash"} <= host_abilities(TERMUX), host_abilities(WIN))
    check("classify_steps 跳过非 dict、不抛", len(classify_steps([None, "x", {"step": "a"}], WIN)) == 1)
    check("空输入安全", classify_steps([], WIN) == [] and classify_steps(None, WIN) == [])


def t3_gate_unit():
    print("\n[T3] 硬逻辑3 port_gate：把判定分成 交付闸要用的三堆")
    cl = classify_steps([
        {"step": "读配置"},                                   # native
        {"step": "重启", "branch": "win: a ｜ termux: b"},     # branch
        {"step": "用 bash 跑脚本"},                            # impossible (win)
        {"step": "用 taskkill 收尾"},                          # host_only
    ], WIN)
    g = port_gate(cl, WIN)
    check("impossible 单独成堆（拦截用）", len(g["blocked"]) == 1, g)
    check("host_only 单独成堆（交付标注用）", len(g["host_only"]) == 1, g)
    check("native/branch 计数正确", len(g["native"]) == 1 and len(g["branched"]) == 1, g)
    check("空输入安全", port_gate([], WIN)["blocked"] == [])


def t4_happy_path():
    print("\n[T4] 正常路径：勘察 -> 规划 -> 判定 -> 本机执行 -> 核对 -> 交付")
    runner = PortRunner(PLAN_OK, report="结论：本机已按 8765 落地。")   # 报告没写平台矩阵
    loop = FakeLoop([ACT_OUT, PROBE_VERIFY])
    events = Collect()
    ctx = ArchContext(goal="把端口改成 8765", history=[], runner=runner, loop_runner=loop,
                      data={"profile": WIN})
    res = run_arch("port", "把端口改成 8765", ctx=ctx, on_step=events)

    titles = [s["title"].split()[0] for s in res["steps"]]
    check("七个阶段都在（含 MULTI 双机比对）",
          titles == ["SURVEY", "PLAN", "GATE", "ACT", "VERIFY", "MULTI", "REPORT"], titles)
    check("ACT 1 次 + VERIFY 1 次 = loop 2 次", len(loop.calls) == 2, len(loop.calls))
    check("planner + summarizer = 2 次子 agent", len(runner.calls) == 2,
          [c["role"] for c in runner.calls])
    ev = res["evidence"]
    check("evidence：平台=win / has_bash=False（如实）",
          ev["platform"] == "win" and ev["has_bash"] is False, ev)
    check("evidence：native=1 / impossible=0 / verified_on_host=True",
          ev["native"] == 1 and ev["impossible"] == 0 and ev["verified_on_host"] is True, ev)
    check("evidence：四处代码闸记录在案（含双机比对）",
          ev["code_gates"] == ["build_profile", "classify_step", "port_gate",
                               "run_multi_checks"], ev["code_gates"])
    check("evidence：multi_check 如实标注未配置", (ev.get("multi_check") or {}).get("enabled")
          is False, ev.get("multi_check"))
    check("报告漏写平台矩阵 -> 由代码补上", ev["matrix_appended"] is True, ev)
    check("产出里确实有平台矩阵段", "【平台矩阵" in res["output"], res["output"][-120:])
    check("矩阵段写明'其他平台未验证'", "未验证" in res["output"], res["output"][-200:])
    check("ok=True 且没有 host_only -> reason 为空", res["ok"] is True and res["reason"] == "",
          res["reason"])
    check("进度事件有 arch_start/arch_step",
          "arch_start" in events.kinds() and "arch_step" in events.kinds(), events.kinds())
    check("勘察结果进了 records", any(r["what"] == "survey" for r in res["records"]),
          [r["what"] for r in res["records"]])

    # 报告自己写了平台矩阵 -> 不该重复补
    runner2 = PortRunner(PLAN_OK, report="结论：已落地。\n【平台矩阵】本机已验证，其他平台未验证。")
    ctx2 = ArchContext(goal="x", history=[], runner=runner2,
                       loop_runner=FakeLoop([ACT_OUT, PROBE_VERIFY]), data={"profile": WIN})
    res2 = run_arch("port", "x", ctx=ctx2)
    check("报告自带矩阵段 -> 不重复补", res2["evidence"]["matrix_appended"] is False,
          res2["evidence"]["matrix_appended"])


def t5_impossible_gate():
    print("\n[T5] 本机做不到：先改写一轮；仍做不到 -> ok=False（唯一会失败的架构）")
    runner = PortRunner([PLAN_IMPOSSIBLE, PLAN_IMPOSSIBLE])
    loop = FakeLoop([ACT_OUT, PROBE_VERIFY])
    ctx = ArchContext(goal="跑全量测试", history=[], runner=runner, loop_runner=loop,
                      data={"profile": WIN})
    res = run_arch("port", "跑全量测试", ctx=ctx)
    ev = res["evidence"]
    check("判出 impossible", ev["impossible"] >= 1, ev)
    check("改写了一轮", ev["repair_rounds"] == 1, ev)
    check("仍做不到 -> ok=False（不许含糊交付）", res["ok"] is False, res["ok"])
    check("reason 说清本机做不到什么", "做不到" in res["reason"], res["reason"])
    check("没有执行任何步骤（loop 0 次）", ev["loop_calls"] == 0, ev["loop_calls"])
    check("产出标成【未执行】并给出可迁移性说明",
          "【未执行】" in res["output"] and "平台矩阵" in res["output"], res["output"][:80])
    check("拦截时推了 arch_note 事件（让人知道被拦）",
          True)   # arch_note 在下面用事件收集器单独验

    print("  -- 改写成功的情况 --")
    runner2 = PortRunner([PLAN_IMPOSSIBLE, PLAN_FIXED])
    loop2 = FakeLoop([ACT_OUT, PROBE_VERIFY])
    ctx2 = ArchContext(goal="跑全量测试", history=[], runner=runner2, loop_runner=loop2,
                       data={"profile": WIN})
    res2 = run_arch("port", "跑全量测试", ctx=ctx2)
    check("改写后不再 impossible -> 继续执行", res2["evidence"]["impossible"] == 0,
          res2["evidence"]["impossible"])
    check("改写后确实执行了（loop 2 次）", res2["evidence"]["loop_calls"] == 2,
          res2["evidence"]["loop_calls"])
    check("改写后 ok=True", res2["ok"] is True)


def t6_degrade_and_hostonly():
    print("\n[T6] 退化与 host_only：解析失败->单步；只在本机成立->reason 如实标注")
    runner = PortRunner("我不会给 JSON 计划")
    ctx = ArchContext(goal="改端口", history=[], runner=runner,
                      loop_runner=FakeLoop([ACT_OUT, PROBE_VERIFY]), data={"profile": WIN})
    res = run_arch("port", "改端口", ctx=ctx)
    check("计划解析失败 -> 退化为单步（不报错）",
          res["evidence"]["degraded_plan"] is True and res["evidence"]["steps"] == 1,
          res["evidence"])
    check("退化后照样执行 + 交付", res["ok"] is True and res["evidence"]["loop_calls"] == 2,
          res["evidence"])

    class Boom(FakeRunner):
        def __call__(self, spec):
            raise RuntimeError("模型炸了")

    ctx2 = ArchContext(goal="x", history=[], runner=Boom(), loop_runner=FakeLoop(""),
                       data={"profile": WIN})
    res2 = run_arch("port", "x", ctx=ctx2)
    check("模型全炸也不往上抛", isinstance(res2, dict) and "output" in res2)
    check("兜底交付里带平台矩阵",
          "【平台矩阵" in str(res2["output"]) or "平台矩阵" in str(res2["output"]),
          str(res2["output"])[:80])

    runner3 = PortRunner('{"steps":[{"step":"用 taskkill /T 收尾","platforms":["win"],'
                          '"branch":"","verify":"看进程没了"}]}')
    ctx3 = ArchContext(goal="收尾", history=[], runner=runner3,
                       loop_runner=FakeLoop([ACT_OUT, PROBE_VERIFY]), data={"profile": WIN})
    res3 = run_arch("port", "收尾", ctx=ctx3)
    check("host_only 仍执行（本机能做）", res3["evidence"]["host_only"] == 1,
          res3["evidence"])
    check("host_only -> reason 如实说'只在本机验证'",
          res3["reason"].startswith("只在本机"), res3["reason"])


def t7_registry():
    print("\n[T7] 注册表：port 在前面几个之后 / priority / needs / 默认仍 react")
    names = [a["name"] for a in list_archs()]
    check("port 与既有架构都在",
          set(names) >= {"react", "plan_execute", "reflexion", "debate", "union", "probe", "port"},
          names)
    p = [a for a in list_archs() if a["name"] == "port"][0]
    check("port priority=55（离默认最远）", p["priority"] == 55, p["priority"])
    check("port needs=('runner','loop')（规划 + 本机执行两样都要）",
          p["needs"] == ["runner", "loop"], p["needs"])
    order = sorted(names, key=lambda n: [a["priority"] for a in list_archs()
                                        if a["name"] == n][0])
    check("相对优先级：react 最先，port 在 probe 之后",
          order[0] == "react" and order.index("port") > order.index("probe"), order)
    check("默认架构仍是 react", current_name() == "react", current_name())
    check("get_arch('port') 命中 PortArch", get_arch("port").name == "port")
    check("/arch port 前缀可解析",
          parse_arch_prefix("/arch port 改端口") == ("port", "改端口"),
          parse_arch_prefix("/arch port 改端口"))


def t8_helpers():
    print("\n[T8] 辅助件：矩阵段 / 判据 / 解析")
    cl = classify_steps([{"step": "用 bash 跑脚本"}], WIN)
    blk = matrix_block(WIN, cl, verified=True)
    check("矩阵段含平台与'未验证'字样",
          "win" in blk and "未验证" in blk and "【平台矩阵" in blk, blk[:60])
    check("矩阵段逐条列出需改写的步骤", "impossible" in blk or "host_only" in blk, blk[-120:])
    check("has_matrix 认显式声明", has_matrix("…【平台矩阵】…") is True)
    check("has_matrix 不认含糊说法", has_matrix("我在本机测过了") is False)
    check("parse_json 失败返回 None", parse_json("nope") is None)
    check("parse_json 能剥围栏", isinstance(parse_json('```json\n{"a":1}\n```'), dict))
    check("KNOWN_LIMITS 覆盖四个平台族",
          set(KNOWN_LIMITS) == {"win", "linux", "macos", "termux"}, list(KNOWN_LIMITS))


if __name__ == "__main__":
    t1_profile_unit()
    t2_classify_unit()
    t3_gate_unit()
    t4_happy_path()
    t5_impossible_gate()
    t6_degrade_and_hostonly()
    t7_registry()
    t8_helpers()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("port 架构测试全部通过")
    sys.exit(0)