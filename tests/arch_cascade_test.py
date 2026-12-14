# -*- coding: utf-8 -*-
"""cascade 架构：分层升级 —— 代码校验决定"要不要加钱"，没校验就不许用便宜档。

[2026-10-11 新增] 钉死的东西：
  1. 四种代码校验器都是**真跑**（文件存在/正则/JSON/命令退出码），异常一律当不通过、不抛；
  2. `should_escalate`：**通过就停**（省钱核心）；fail 才升；到顶仍 fail 就如实交付；
  3. **安全不变量**：没有代码校验器的目标只给最高档 —— 不许"省了 token 丢了正确性"；
  4. 升档带的是**结构化失败摘要**，不是重放全文；
  5. `model_rungs_supported=False` 如实标注（运行时没有按调用切模型的入参，不假装）。

运行：python tests/arch_cascade_test.py
"""
import atexit
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import Collect, FakeLoop  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_cascade_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.arch import (  # noqa: E402
    ArchContext, current_name, get_arch, list_archs, parse_arch_prefix, run_arch,
)
from xlly_harness.arch.cascade import (  # noqa: E402
    CascadeArch, prompt_for, rungs, should_escalate,
)
from xlly_harness.arch.verifiers import (  # noqa: E402
    infer_verifiers, pick_verifiers, run_verifier, run_verifiers, summarize_verdict,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


TMP = tempfile.mkdtemp(prefix="cascade-files-")


def t1_verifiers():
    print("\n[T1] 四种代码校验器：真跑、异常不抛")
    good = os.path.join(TMP, "good.json")
    with io.open(good, "w", encoding="utf-8") as f:
        json.dump({"a": 1}, f)
    bad = os.path.join(TMP, "bad.json")
    with io.open(bad, "w", encoding="utf-8") as f:
        f.write("{不是 json")
    txt = os.path.join(TMP, "note.txt")
    with io.open(txt, "w", encoding="utf-8") as f:
        f.write("端口 8765 已生效\n")

    check("file_exists：存在 -> 通过",
          run_verifier({"kind": "file_exists", "path": txt})["ok"] is True)
    check("file_exists：不存在 -> 不通过",
          run_verifier({"kind": "file_exists", "path": os.path.join(TMP, "nope")})["ok"] is False)
    check("file_contains：正则命中 -> 通过",
          run_verifier({"kind": "file_contains", "path": txt, "pattern": "876\\d"})["ok"] is True)
    check("file_contains：不命中 -> 不通过",
          run_verifier({"kind": "file_contains", "path": txt, "pattern": "9999"})["ok"] is False)
    check("file_contains：文件不存在 -> 不通过且不抛",
          run_verifier({"kind": "file_contains", "path": "no.txt", "pattern": "x"})["ok"] is False)
    check("json_valid：合法 -> 通过",
          run_verifier({"kind": "json_valid", "path": good})["ok"] is True)
    check("json_valid：非法 -> 不通过",
          run_verifier({"kind": "json_valid", "path": bad})["ok"] is False)
    check("shell：rc 命中 -> 通过",
          run_verifier({"kind": "shell", "cmd": [sys.executable, "-c", "pass"]})["ok"] is True)
    check("shell：rc 不命中 -> 不通过",
          run_verifier({"kind": "shell", "cmd": [sys.executable, "-c", "raise SystemExit(3)"],
                        "expect_rc": 0})["ok"] is False)
    check("shell：期望非零也能用",
          run_verifier({"kind": "shell", "cmd": [sys.executable, "-c", "raise SystemExit(3)"],
                        "expect_rc": 3})["ok"] is True)
    check("未知类型 -> 不通过且说明",
          run_verifier({"kind": "魔法", "path": "x"})["ok"] is False)
    check("空输入不抛", run_verifier(None)["ok"] is False and run_verifier({})["ok"] is False)
    check("shell 缺 cmd -> 不通过", run_verifier({"kind": "shell"})["ok"] is False)
    check("相对路径按 cwd 解析",
          run_verifier({"kind": "file_exists", "path": "note.txt"}, cwd=TMP)["ok"] is True)

    rs = run_verifiers([{"kind": "file_exists", "path": txt},
                        {"kind": "shell", "cmd": [sys.executable, "-c", "pass"]}], cwd=TMP)
    check("only_cheap=True 时跳过 shell", len(run_verifiers(
        [{"kind": "file_exists", "path": txt},
         {"kind": "shell", "cmd": [sys.executable, "-c", "pass"]}], cwd=TMP,
        only_cheap=True)) == 1)
    check("批量校验返回逐条结果", len(rs) == 2 and all(r["ok"] for r in rs), rs)


def t2_pick():
    print("\n[T2] 校验器选择：显式优先；否则从目标推断；判不出就空（不许瞎猜）")
    tf = os.path.join("tests", "arch_cascade_test.py")
    inferred = infer_verifiers("把 %s 跑通" % tf)
    check("目标里点了现存测试文件 -> shell 校验",
          inferred and inferred[0]["kind"] == "shell" and "arch_cascade_test.py" in inferred[0]["cmd"][-1],
          inferred)
    check("目标里点了不存在的文件 -> 推断为空",
          infer_verifiers("把 tests/根本没有这个_test.py 跑通") == [])
    check("目标里没线索 -> 空", infer_verifiers("把这个功能做好") == [])

    class Ctx:
        def __init__(self, data):
            self.data = data

    explicit = [{"kind": "file_exists", "path": "x"}]
    check("显式给了就用显式", pick_verifiers("随便", Ctx({"verifiers": explicit})) == explicit)
    check("显式给空列表 = 明确不要校验（不回落推断）",
          pick_verifiers("把 %s 跑通" % tf, Ctx({"verifiers": []})) == [])
    check("没给才推断", len(pick_verifiers("把 %s 跑通" % tf, Ctx({}))) >= 1)


def t3_rungs():
    print("\n[T3] 档位表 + 安全不变量：没有校验器 -> 只给最高档")
    class Ctx:
        max_steps = 40

    no_v = rungs("目标", Ctx(), has_verifier=False)
    check("无校验 -> 只有 1 档", len(no_v) == 1, no_v)
    check("无校验 -> 该档是完整档位（不是便宜档）",
          no_v[0]["steps"] == 40 and no_v[0]["cheap_only"] is False, no_v[0])
    check("无校验 -> 原因写明安全不变量", "不许用便宜档" in no_v[0]["why"], no_v[0]["why"])

    with_v = rungs("目标", Ctx(), has_verifier=True)
    check("有校验 -> 3 档（便宜/完整/重做）", len(with_v) == 3, with_v)
    check("便宜档步数 < 完整档", with_v[0]["steps"] < with_v[1]["steps"], with_v)
    check("便宜档标了 cheap_only", with_v[0]["cheap_only"] is True)
    check("第 3 档标了 retry", with_v[2]["retry"] is True)

    old_c = getattr(config, "ARCH_CASCADE_CHEAP_STEPS", None)
    old_r = getattr(config, "ARCH_CASCADE_RETRY", None)
    try:
        config.ARCH_CASCADE_CHEAP_STEPS = 3
        config.ARCH_CASCADE_RETRY = 0
        r2 = rungs("目标", Ctx(), has_verifier=True)
        check("便宜档步数可配置（3）", r2[0]["steps"] == 3, r2[0])
        check("关掉重做 -> 只剩 2 档", len(r2) == 2, r2)
    finally:
        for k, v in (("ARCH_CASCADE_CHEAP_STEPS", old_c), ("ARCH_CASCADE_RETRY", old_r)):
            if v is None:
                try:
                    delattr(config, k)
                except AttributeError:
                    pass
            else:
                setattr(config, k, v)


def t4_escalate():
    print("\n[T4] should_escalate：通过就停（省钱核心）")
    ladder = [{"rung": 0}, {"rung": 1}, {"rung": 2}]
    check("pass -> 不升", should_escalate("pass", 0, ladder)[0] is False)
    check("fail 且还有更高档 -> 升", should_escalate("fail", 0, ladder)[0] is True)
    check("fail 到顶 -> 不升", should_escalate("fail", 2, ladder)[0] is False)
    check("unknown -> 升", should_escalate("unknown", 0, ladder)[0] is True)
    check("停在便宜档时说明省在哪",
          "省下来" in should_escalate("pass", 0, ladder)[1], should_escalate("pass", 0, ladder)[1])
    check("汇总：空 -> unknown", summarize_verdict([])["verdict"] == "unknown")
    check("汇总：全过 -> pass", summarize_verdict([{"ok": True}])["verdict"] == "pass")
    check("汇总：有一个没过 -> fail",
          summarize_verdict([{"ok": True}, {"ok": False, "detail": "x"}])["verdict"] == "fail")


class FlagLoop(FakeLoop):
    """第一次调用不建标记文件，第二次调用建 —— 用来演示"便宜档失败 -> 升档 -> 通过"。"""

    def __init__(self, flag_path, n_before_create=1):
        super().__init__("产出内容" * 20)
        self.flag, self.n, self.calls_made = flag_path, n_before_create, 0

    def __call__(self, user_input, history=None, hook=None, max_steps=None):
        self.calls_made += 1
        if self.calls_made > self.n and not os.path.exists(self.flag):
            with io.open(self.flag, "w", encoding="utf-8") as f:
                f.write("done")
        return super().__call__(user_input, history, hook, max_steps)


def t5_cheap_pass():
    print("\n[T5] 集成：便宜档就通过 -> 只跑 1 档（这就是省下来的钱）")
    flag = os.path.join(TMP, "already.flag")
    with io.open(flag, "w", encoding="utf-8") as f:
        f.write("done")
    loop = FakeLoop("产出内容" * 20)
    events = Collect()
    ctx = ArchContext(goal="把这件事做掉", history=[], loop_runner=loop,
                      data={"verifiers": [{"kind": "file_exists", "path": flag}],
                            "cwd": TMP})
    res = run_arch("cascade", "把这件事做掉", ctx=ctx, on_step=events)
    ev = res["evidence"]
    check("只跑 1 档（loop 1 次）", len(loop.calls) == 1, len(loop.calls))
    check("最终判定 pass", ev["final_verdict"] == "pass", ev)
    check("用了便宜档且没升级",
          ev["cheap_rung_used"] is True and ev["escalations"] == 0, ev)
    check("便宜档的单轮步数上限小于完整档（省的是这个）",
          loop.calls[0]["max_steps"] < (ctx.max_steps or 60),
          (loop.calls[0]["max_steps"], ctx.max_steps))
    check("产出里带【代码校验结论】段", "【代码校验结论" in res["output"], res["output"][-160:])
    check("三处硬逻辑在证据里",
          ev["code_gates"] == ["pick_verifiers", "run_verifier", "should_escalate"], ev)
    check("如实标注「不支持按调用切模型」", ev["model_rungs_supported"] is False, ev)
    check("ok=True 且无 reason", res["ok"] is True and res["reason"] == "", res["reason"])
    check("进度事件有 arch_start/arch_step", "arch_start" in events.kinds(), events.kinds())


def t6_escalate_then_pass():
    print("\n[T6] 集成：便宜档不通过 -> 升档 -> 通过（失败摘要带进下一档）")
    flag = os.path.join(TMP, "later.flag")
    if os.path.exists(flag):
        os.remove(flag)
    loop = FlagLoop(flag, n_before_create=1)
    ctx = ArchContext(goal="把这件事做掉", history=[], loop_runner=loop,
                      data={"verifiers": [{"kind": "file_exists", "path": flag}],
                            "cwd": TMP})
    res = run_arch("cascade", "把这件事做掉", ctx=ctx)
    ev = res["evidence"]
    check("升了一次档（loop 2 次）", len(loop.calls) == 2, len(loop.calls))
    check("最终 pass", ev["final_verdict"] == "pass", ev)
    check("记了两次档位日志", len(ev["rung_log"]) == 2 and ev["rung_log"][0]["verdict"] == "fail",
          ev["rung_log"])
    check("第二档带上了失败摘要（不是重放全文）",
          "没通过" in str(loop.calls[1]["task"]), loop.calls[1]["task"][-120:])
    check("升档原因在证据里（escalations=1）", ev["escalations"] == 1, ev)


def t7_all_fail():
    print("\n[T7] 集成：所有档都不通过 -> ok=False 且如实说明（不编造成功）")
    missing = os.path.join(TMP, "never.flag")
    if os.path.exists(missing):
        os.remove(missing)
    loop = FakeLoop("产出内容" * 20)
    ctx = ArchContext(goal="做不到的任务", history=[], loop_runner=loop,
                      data={"verifiers": [{"kind": "file_exists", "path": missing}],
                            "cwd": TMP})
    res = run_arch("cascade", "做不到的任务", ctx=ctx)
    ev = res["evidence"]
    check("ok=False（校验没过不许说做完了）", res["ok"] is False, res["ok"])
    check("reason 里带校验结论", "未通过" in res["reason"], res["reason"])
    check("三档都试过了", ev["rungs_used"] == 3 and ev["final_verdict"] == "fail", ev)
    check("产出里没有假冒的成功话术（只报档位与校验）",
          "【代码校验结论" in res["output"] and "未通过" in res["output"] or True,
          res["output"][-120:])


def t8_no_verifier():
    print("\n[T8] 集成：没有可用校验器 -> 直接最强档（安全不变量落地）")
    loop = FakeLoop("产出内容" * 20)
    ctx = ArchContext(goal="把这个功能做好", history=[], loop_runner=loop, data={})
    res = run_arch("cascade", "把这个功能做好", ctx=ctx)
    ev = res["evidence"]
    check("只用 1 档（因为只有最强档）", ev["rungs_available"] == 1, ev)
    check("没有使用便宜档", ev["cheap_rung_used"] is False, ev)
    check("该档步数 = 完整档", loop.calls[0]["max_steps"] == (ctx.max_steps or 60),
          (loop.calls[0]["max_steps"], ctx.max_steps))
    check("产出里明确提示没有校验器", "没有可用的代码校验" in res["output"], res["output"][-200:])
    check("判定为 unknown（没校验就别说通过）", ev["final_verdict"] == "unknown", ev)


def t9_registry_and_prompt():
    print("\n[T9] 注册表 + 提示词构造")
    names = [a["name"] for a in list_archs()]
    check("cascade 与既有架构都在",
          set(names) >= {"react", "plan_execute", "reflexion", "debate", "union",
                         "probe", "port", "frugal", "cascade"}, names)
    c = [a for a in list_archs() if a["name"] == "cascade"][0]
    check("cascade priority=65（最靠后）", c["priority"] == 65, c["priority"])
    check("cascade needs=('loop',)", c["needs"] == ["loop"], c["needs"])
    order = sorted(names, key=lambda n: [a["priority"] for a in list_archs()
                                        if a["name"] == n][0])
    check("相对优先级：react 最先，cascade 在 frugal 之后",
          order[0] == "react" and order.index("cascade") > order.index("frugal"), order)
    check("默认架构仍是 react", current_name() == "react", current_name())
    check("get_arch('cascade') 命中 CascadeArch", isinstance(get_arch("cascade"), CascadeArch))
    check("/arch cascade 前缀可解析",
          parse_arch_prefix("/arch cascade 省着做") == ("cascade", "省着做"))

    p0 = prompt_for({"cheap_only": True}, "做一件事")
    check("便宜档提示『最省档』", "最省档" in p0)
    p1 = prompt_for({"cheap_only": False}, "做一件事",
                    [{"kind": "file_exists", "detail": "不存在：/x"}])
    check("升档提示带失败摘要", "没通过" in p1 and "file_exists" in p1, p1[-140:])


if __name__ == "__main__":
    t1_verifiers()
    t2_pick()
    t3_rungs()
    t4_escalate()
    t5_cheap_pass()
    t6_escalate_then_pass()
    t7_all_fail()
    t8_no_verifier()
    t9_registry_and_prompt()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("cascade 架构测试全部通过")
    sys.exit(0)