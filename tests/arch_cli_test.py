# -*- coding: utf-8 -*-
"""架构层的 CLI 与服务端接线：/arch 查看/选择/跑、叠加、可见性。

[2026-10-11 新增] 接线要钉住的是"用户真能看到、真能用"：
  1. `/arch` 列出十二个架构与当前选择；未知名字如实拒绝（不静默吞正文）；
  2. `/arch <名字>` 落成"临时选择"（写进模式状态，跨进程仍在）；
  3. `/arch <名字> "目标"` 用注入的假件跑通（不真调模型）；
  4. 叠加 `/plan /arch debate "目标"`：模式前缀照常解析，/arch 段落被摘掉；
  5. 服务端 /v1/mode/arch：空 text / 未知架构名如实拒绝，status 能看到当前架构。

运行：python tests/arch_cli_test.py
"""
import atexit
import os
import socket
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_cli_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

from xlly_harness.arch import ArchContext, current_name, run_arch  # noqa: E402
from xlly_harness.cli import slash_commands as SC  # noqa: E402
from xlly_harness.modes import state as MS  # noqa: E402
from xlly_harness.modes.router import parse_modes_arch  # noqa: E402
from xlly_harness.server import routes_mode as RM  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _pin_refused_llm_target():
    """把模型端点**钉死**在「本进程自占、但从不 listen」的回环端口，直到进程退出。

    [2026-11-14 改] 本套件原先会**真的**往 `config.BASE_URL`（缺省
    `https://api.openai.com/v1`）拨号：T6 的两次 `REG.execute` 会走到权限闸门里的
    语义复核，那条链路是 `sentinel._ask_model` 的线程 -> `llm.simple_chat`。
    两件事一起治：
      1. **不再依赖外网与 DNS** —— 换台机器、断网、DNS 污染都不该改变本套件的读数；
      2. 不再付 `RETRY_TIMES` 的 1/2/4s 退避（那段时间与架构接线无关）。
    注意这笔的性质：它**不是**「优化了 80 秒」。80 秒是历史读数（`af7809cb` 重跑
    21.03s / 0 条 10060），成因 `sentinel._ask_model` 已改成 daemon 线程后消失。
    本改动的价值是「套件自足」：不碰网络。

    [2026-11-14 改二] 从「`with` 包住 T6 的窗口」改成「全进程钉死、不还原」。
    两次实测把理由钉死了：
      * 只包 T6 时，T4 的 `RM.start("arch", "", "react")` 起的后台 job
        （`xlly-mode-*` 线程）恰好在 T6 窗口内调模型 —— 那是**时序碰巧**；
      * 把窗口扩大到整个 `__main__` 仍然不够：在非主线程上人为推迟 8s 后，该 job
        在 `with` 块**退出之后**才拨号，`BASE_URL` 已被还原，于是
        `getaddrinfo api.openai.com` + `connect 103.226.246.99:443` 真的发生了
        （`outputs/evidence/net-all-delay.jsonl`）。
    所以这里**不设窗口**：`BASE_URL` 与自占端口一直留到进程退出，任何线程、
    任何时刻的模型调用都只可能打到这个拒不 listen 的回环端口。只有 `RETRY_TIMES`
    会还原（它只影响退避次数，不影响目的地）。

    做法照 `tests/behavior_test.py` 的 B1（`_refused_target`）：
      * 只 `bind`、**不 listen** —— 端口归本进程所有，内核收到 connect 立刻回 RST
        （Windows `WinError 10061`），与有没有外网无关；
      * 端口由系统分配（bind 到 0），不写死；
      * socket 不关闭 —— 关闭会释放端口，等于又开一个「绑完释放、随后被别人占用」
        的竞态窗口；进程退出时由 OS 回收。
    **不碰** `_MODEL_TIMEOUT` / `_wait_plan` / 产品默认值。
    """
    from xlly_harness import config as _cfg

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    old_base = getattr(_cfg, "BASE_URL", None)
    old_retry = getattr(_cfg, "RETRY_TIMES", None)
    srv.bind(("127.0.0.1", 0))
    _cfg.BASE_URL = "http://127.0.0.1:%d/v1" % srv.getsockname()[1]
    _cfg.RETRY_TIMES = 1
    print("  [诊断] 模型端点钉在 %r（原 %r）；RETRY_TIMES %r -> 1，"
          "端口留到进程退出" % (_cfg.BASE_URL, old_base, old_retry))
    return {"srv": srv, "old_base": old_base, "old_retry": old_retry}


def _restore_retry(pin):
    """只还原 `RETRY_TIMES`；`BASE_URL` 与自占端口**不还原**（理由见上）。"""
    from xlly_harness import config as _cfg

    _cfg.RETRY_TIMES = pin["old_retry"]
    now = getattr(_cfg, "RETRY_TIMES", None)
    print("  [诊断] 复原后 config.RETRY_TIMES = %r（进入前 %r，一致=%s）；"
          "BASE_URL 仍为 %r（按设计不还原）"
          % (now, pin["old_retry"], now == pin["old_retry"],
             getattr(_cfg, "BASE_URL", None)))


def t1_show_and_select():
    print("\n[T1] /arch 查看与选择")
    out = SC.run_command_capture(None, "/arch")
    check("列出全部形态（v2 M4 起含 fleet）",
          all(n in out for n in ("react", "plan_execute", "reflexion", "debate",
                                 "union", "probe", "port", "frugal", "cascade",
                                 "tournament", "xlly", "fleet")), out[:80])
    check("标出当前架构", "当前架构：react" in out, out.splitlines()[0])
    out2 = SC.run_command_capture(None, "/arch reflexion")
    check("选择成功并回显", "当前架构 = reflexion" in out2, out2.strip()[:60])
    check("临时选择写进了模式状态", (MS.load_mode_state() or {}).get("arch") == "reflexion",
          MS.load_mode_state().get("arch"))
    check("current_name() 跟着变", current_name() == "reflexion", current_name())
    out3 = SC.run_command_capture(None, "/arch 乱写的名字")
    check("未知名字如实拒绝", "没有这个架构" in out3, out3.strip()[:60])
    check("拒绝时当前选择不变", current_name() == "reflexion", current_name())
    out4 = SC.run_command_capture(None, "/arch reset")
    check("reset 回默认", "回默认" in out4 and current_name() == "react", out4.strip()[:40])


def t2_stacking():
    print("\n[T2] 叠加：模式优先，架构只决定怎么跑")
    modes, arch, rest = parse_modes_arch('/plan /arch debate "修死链"')
    check("模式前缀照常解析", modes == ["plan"], modes)
    check("架构被摘出来", arch == "debate", arch)
    check("正文只剩目标", rest == '"修死链"', rest)
    modes2, arch2, rest2 = parse_modes_arch("/goal 普通目标")
    check("不带 /arch 时 arch 为 None", arch2 is None and modes2 == ["goal"], (modes2, arch2))


def t3_run_with_fake(monkeypatch_note=""):
    print("\n[T3] /arch <名字> \"目标\"：用注入的假件跑通（不真调模型）")
    calls = {"loop": 0, "runner": 0}

    def fake_loop(task, history=None, hook=None, max_steps=None):
        calls["loop"] += 1
        if hook:
            hook("step", {"text": "假 loop"})
        return "假 loop 的答案"

    def fake_runner(spec):
        calls["runner"] += 1
        sink = spec.get("_usage_sink")
        if isinstance(sink, dict):
            sink.update({"prompt": 300, "completion": 100, "total": 400,
                         "calls": 1, "source": "mock"})
        return spec.get("id", ""), "VERDICT: PASS"

    # 直接走 run_arch（CLI 的 _arch_run_goal 用的是同一入口）：
    # CLI 那层要真跑会去调 run_agent，测试里用注入件验证"接线走得通"。
    ctx = ArchContext(goal="小事", history=[], runner=fake_runner,
                      loop_runner=fake_loop, max_rounds=1)
    res = run_arch("react", "小事", ctx=ctx)
    check("react 走 loop 一次", calls["loop"] == 1 and calls["runner"] == 0,
          dict(calls))
    check("输出就是 loop 的返回（逐字节）", res["output"] == "假 loop 的答案", res["output"])
    ctx2 = ArchContext(goal="小事", history=[], runner=fake_runner,
                       loop_runner=fake_loop, max_rounds=1)
    res2 = run_arch("reflexion", "小事", ctx=ctx2)
    check("reflexion 额外调了一次 critic", calls["runner"] == 1, dict(calls))
    check("reflexion 的 token 来自注入的真实量", res2["tokens"] == 400,
          res2["tokens"])
    # CLI 的渲染函数不炸（用上面那个 res 直接渲染）
    txt = SC._arch_run_goal and True
    check("CLI 有 _arch_run_goal / _arch_command 两个接线点",
          callable(getattr(SC, "_arch_run_goal", None))
          and callable(getattr(SC, "_arch_command", None)), txt)


def t4_server():
    print("\n[T4] 服务端：/v1/mode/arch 校验 + status 可见当前架构")
    body, code = RM.start("arch", "", "react")
    check("空 text -> 400", code == 400, (code, body))
    body2, code2 = RM.start("arch", "目标", "不存在的架构")
    check("未知架构名 -> 400 且列出可选项",
          code2 == 400 and "react" in (body2.get("available") or []), (code2, body2))
    body3, code3 = RM.start("arch", "目标", "react")
    check("合法请求 -> 200 且是同一个 job 机制",
          code3 == 200 and body3.get("kind") == "arch" and body3.get("jid"), (code3, body3))
    st = RM.status()[0]
    check("status 里能看到当前架构与可选项",
          st.get("arch", {}).get("current") in ("react", "reflexion")
          and set(st.get("arch", {}).get("available") or []) >=
          {"react", "plan_execute", "reflexion", "debate", "union", "probe"},
          st.get("arch"))


def t5_matrix():
    print("\n[T5] 十一架构同题对比：调用次数与 token 必须有可解释差异")
    rows = []

    def build(arch, goal="给一个简单目标做方案"):
        calls = {"loop": 0, "ask": 0}

        def loop(task, history=None, hook=None, max_steps=None):
            calls["loop"] += 1
            return "答案" * 120          # 长到值得反思（刻意）

        def runner(spec):
            role = str(spec.get("role") or "")
            calls["ask"] += 1
            sink = spec.get("_usage_sink")
            if isinstance(sink, dict):
                sink.update({"prompt": 600, "completion": 100, "total": 700,
                             "calls": 1, "source": "mock"})
            if role == "reviewer":
                return spec.get("id", ""), "VERDICT: PASS"
            if role == "architect" and "完整可执行计划" in str(spec.get("task") or ""):
                return spec.get("id", ""), '[{"title":"第一步","task":"甲"},{"title":"第二步","task":"乙"}]'
            return spec.get("id", ""), "按我的视角：应该这样做。"

        ctx = ArchContext(goal=goal, history=[], runner=runner,
                          loop_runner=loop, max_rounds=1,
                          debaters=["architect", "researcher"])
        res = run_arch(arch, goal, ctx=ctx)
        return res, calls

    for arch in ("react", "plan_execute", "reflexion", "debate", "union", "probe"):
        res, calls = build(arch)
        rows.append((arch, calls["loop"], calls["ask"], res["tokens"],
                     res["usage_source"], res["rounds"], res["elapsed"]))
    print("  %-13s %-6s %-6s %-8s %-8s %s" % ("架构", "loop", "子agent",
                                               "token", "来源", "轮次"))
    for r in rows:
        print("  %-13s %-6d %-6d %-8d %-8s %d" % (r[0], r[1], r[2], r[3], r[4], r[5]))
    by = {r[0]: r for r in rows}
    check("react 只调 loop 一次、不调子 agent",
          by["react"][1] == 1 and by["react"][2] == 0, by["react"])
    check("plan_execute 多一次规划调用（子 agent +1）",
          by["plan_execute"][2] == 1 and by["plan_execute"][1] == 2,
          by["plan_execute"])
    check("reflexion 多一次强制自评（子 agent +1）",
          by["reflexion"][2] == 1 and by["reflexion"][1] == 1, by["reflexion"])
    check("debate 一轮 = 2 辩手 + 1 critic + 1 汇总（子 agent +4）",
          by["debate"][2] == 4 and by["debate"][1] == 0, by["debate"])
    check("token 依次可解释：react=0 < plan_execute=700 < reflexion=700 < debate=2800",
          by["react"][3] == 0 and by["plan_execute"][3] == 700
          and by["reflexion"][3] == 700 and by["debate"][3] == 2800,
          [r[3] for r in rows])
    check("十一个经典架构都跑通了（fleet 需配编队，另见 arch_fleet_test）",
          all(build(a)[0]["output"] for a in ("react", "plan_execute", "reflexion",
                                              "debate", "union", "probe", "port",
                                              "frugal", "cascade", "tournament",
                                              "xlly")))
    check("union 的调用结构可解释：planner + lane + summarizer = 3 次子 agent",
          by["union"][2] == 3 and by["union"][1] == 0, by["union"])
    check("union 与 debate 的机制差异在证据里可见（union 有 seam_checked）",
          build("union")[0]["evidence"].get("seam_checked") is True
          and "seam_checked" not in build("debate")[0].get("evidence", {}),
          build("union")[0]["evidence"])
    check("probe 会真的走工具（loop 1 次 + 子 agent 2 次：FRAME/COMMIT）",
          by["probe"][1] == 1 and by["probe"][2] == 2, by["probe"])
    check("probe 与其余架构的差异在证据里可见（三处硬逻辑）",
          build("probe")[0]["evidence"].get("code_gates")
          == ["rank_unknowns", "must_stop", "blocking_unverified"],
          build("probe")[0]["evidence"].get("code_gates"))
    tour = build("tournament")[1]
    check("tournament 无代码校验器时只试一次（loop 1 / 子 agent 0，不假装选优）",
          tour["loop"] == 1 and tour["ask"] == 0, tour)
    xl = build("xlly")
    check("xlly 对『无特征』目标只挑 react + 自评（不给自己加戏）",
          [s["arch"] for s in xl[0]["evidence"]["route"]] == ["react", "reflexion"],
          xl[0]["evidence"]["route"])
    xl2 = build("xlly", "该不该上 Redis 做缓存，对比一下利弊")
    check("xlly 对『取舍』型目标 + 无代码校验器 -> 挑 debate（不假装裁定）",
          [s["arch"] for s in xl2[0]["evidence"]["route"]] == ["debate"],
          xl2[0]["evidence"]["route"])
    check("xlly 的形态收据含 frugal 记账层与全部形态目录（v2 M4 起 11 种）",
          "frugal" in xl[0]["evidence"]["forms_used"]
          and len(xl[0]["evidence"]["forms_catalogue"]) == 11,
          xl[0]["evidence"]["forms_used"])


def t6_approval_channel():
    """[2026-10-11 新增·回归] 架构侧跑必须有"用户拍板"通道。

    实measured 故障（用户原话「根本用不了」）：
        /arch xlly "让这个仓库在 Windows / Termux / macOS 都能跑"
        [权限] run_shell 待批准… / [权限] run_shell 被拒：无交互通道，按最保守处理：拒绝
    根因：架构子循环调 run_agent 时没传 interactive（默认 False），而它会 clear_hook()。
    这里用**真权限闸门 + 真 registry.execute** 钉死两条：
      · 没有通道 -> 拒绝（故障点，不许回归）；
      · 装上 CLI 的提问 hook -> 弹窗（打桩成"批准"）-> 命令真的被放行执行。
    """
    from xlly_harness.arch import ArchContext
    from xlly_harness.llm import client as LLM
    from xlly_harness.safety import permission as PERM, sentinel as SENT
    from xlly_harness.tools import ask_tools as ASK, dialogs as DLG, registry as REG

    print("\n[T6] 审批通道：架构跑的时候，需要拍板的动作能问到人")
    cmd = {"command": "rm -rf xlly_harness/__e2e_no_such_dir__"}   # 命中 dev 规则且无副作用
    d = PERM.decide("run_shell", cmd)
    check("这条命令确实要问（开发方向 / dev_off 规则）",
          d.get("action") == "confirm" and d.get("dev") is True, d)

    ASK.clear_hook()
    out0 = str(REG.execute("run_shell", cmd))
    check("没有通道 -> 保守拒绝（回归点）",
          "权限未通过" in out0 and "无交互通道" in out0, out0[:90])

    orig = DLG.ask_dialog
    DLG.ask_dialog = (lambda q, options=None, default="", title="", timeout=0:
                      "[ok] 用户选择：批准")
    try:
        ctx = ArchContext(goal="x", hook=SC._arch_ask_hook(), interactive=True)
        with ctx.channel():
            out1 = str(REG.execute("run_shell", cmd))
    finally:
        DLG.ask_dialog = orig
        ASK.clear_hook()
    check("装上 CLI 提问 hook -> 用户批准 -> 命令真的放行执行",
          "权限未通过" not in out1, out1[:110])
    check("跑完通道还原干净", ASK.HOOK.get("fn") is None, ASK.HOOK.get("fn"))

    # [2026-11-14 诊断] 证明这笔改的仍是「连不上时的规则降级」，不是「不测了」：
    # 在拒绝端口下直连问一次语义复核，应拿到 skipped + 「复核不可用：<类型>」。
    # 不新增断言：异常类型随平台与包装层漂移，钉死它会让套件在别处变红；
    # 这里只把判据打出来，与 rc、上面的 LLM 统计一起作证。
    SENT.reset_break()
    rr = SENT.review("run_shell", cmd, risk="dangerous", reason="诊断：拒绝端口",
                     force=True)
    print("  [诊断] 语义复核返回 = %r" % (rr,))
    print("  [诊断] LLM 统计 = %r" % (LLM.llm_stats(),))

    # [2026-11-14 改三] 把「静默失效」也变成可检的：钉端口成立的前提是客户端在
    # **调用时**读 `config.BASE_URL`。若将来有人把它固化成模块级常量（或在 import
    # 时缓存），钉端口会失效，而且没有任何报错——那时本套件又会去外网，读数还是绿的。
    # 做法：再开一个自占端口（同样只 bind、不 listen），把 `BASE_URL` 改指它，
    # 触发一次复核，断言复核线程的 connect 落到**新端口**：
    #   · 落到新端口 -> 「调用时读取」成立，钉端口有效；
    #   · 还打旧端口 -> `BASE_URL` 被提前固化，本断言立刻红，不必等真出网才发现。
    # 只认 `xlly-sentinel` 线程：T4 的后台 job 按设计就该打旧端口，不能算成失败。
    from xlly_harness import config as _cfg

    srv2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv2.bind(("127.0.0.1", 0))          # 只 bind、不 listen；同样不关闭
    new_port = srv2.getsockname()[1]
    old_url = getattr(_cfg, "BASE_URL", None)
    try:
        old_port = int(str(old_url).rsplit(":", 1)[1].split("/")[0])
    except Exception:
        old_port = None
    hits = []
    o_connect = socket.socket.connect

    def _rec_connect(self, address):
        try:
            hits.append((threading.current_thread().name, int(address[1])))
        except Exception:                                    # noqa: BLE001
            pass
        return o_connect(self, address)

    try:
        _cfg.BASE_URL = "http://127.0.0.1:%d/v1" % new_port
        socket.socket.connect = _rec_connect
        SENT.reset_break()        # 前面几次失败已把熔断打开；不复位就不会有模型调用
        rr2 = SENT.review("run_shell", cmd, risk="dangerous",
                          reason="探针：BASE_URL 是否在调用时读取", force=True)
    finally:
        socket.socket.connect = o_connect
        _cfg.BASE_URL = old_url    # 复原到「钉死端口」，不是还原成默认端点
        SENT.reset_break()
    sent_ports = sorted({p for (t, p) in hits if t.startswith("xlly-sentinel")})
    check("BASE_URL 必须在调用时读取，否则去外网化会静默失效",
          new_port in sent_ports and (old_port is None or old_port not in sent_ports),
          {"新端口": new_port, "旧端口": old_port, "复核线程打到的端口": sent_ports,
           "全部 connect": len(hits), "复核": str(rr2)[:60]})
    print("  [诊断] 调用时读取探针：新端口 %d，复核线程 connect = %r，全部 connect = %r"
          % (new_port, sent_ports, hits))


if __name__ == "__main__":
    # [2026-11-14 改二] 全进程钉死模型端点，不设窗口：T4 的后台 job 会在别的线程、
    # 别的时刻调模型，而它可能活过任何一个 `with` 块（实测推迟 8s 就拨到了真实端点）。
    _pin = _pin_refused_llm_target()
    try:
        t1_show_and_select()
        t2_stacking()
        t3_run_with_fake()
        t4_server()
        t5_matrix()
        t6_approval_channel()
    finally:
        _restore_retry(_pin)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("架构层接线测试全部通过")
    sys.exit(0)