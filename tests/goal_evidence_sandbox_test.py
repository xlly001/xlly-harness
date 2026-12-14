# -*- coding: utf-8 -*-
"""Goal Mode 客观验证器 + 沙盒 + 自续语义：单元测试。

背景：engine._settle 原来靠 autopilot 的 ok/failed 计数判"达成"，模型说成了
就记 GOAL_COMPLETED。本次补上"完成只认证据"（evidence.py）与"文件/命令唯一
出口"（sandbox.py），均为 opt-in，默认关。

[2026-10-13 追加 T15~T21] 自续语义（/goal = 正常回合 + 每轮自我发送，达成由
`goal_done` 判定）的真机缺陷：
  · T15/T18 开关与轮数上限只在 CLI 读 env（config.toml 改不动、提示让人去改一个
    不存在的键）；
  · T16 取"上一轮正文"读的是**已被清空**的缓冲（先 `_MD_BUF`、后 `_answer_text`，
    两处都被清空；真正留存的是 `_LAST_REPLY["text"]`）；
  · T16b 第 1 轮必须是**用户原话**（不再预先单独"理解目标"那次调用），第 2 轮起
    只发锚点+进度+下一步，且**不重发目标全文**；
  · T16c/T19 "完成只认盘上证据"：声称的产出物不在盘上就驳回；**一步都没有的 run
    不许判达成**（假完成修复）；
  · T17 resume 不看模式（自续目标被扔给拆步链立刻又 PAUSED）+ 自续进度在
    `/goal status` 里看不见；
  · T20 目标里带 `{}` 会把 `.format()` 大模板解析崩掉（`_fmt_safe` 修复）；
  · T21 轮末判据：`interrupted`/`max_steps`/空轮都不再自续；每轮用量不许重复或漏记。
T14 用注入的 run_turn 直接返回正文，**绕开了抽取与轮末判据这两条路**；2026-10-15
实跑补上一条它本来测不到的：**达成声明必须对得上盘上真有的产出物**（原来声称的两个
文件不在盘上，声明被逐轮驳回、目标跑到轮数上限，而用例仍以为"两轮就收尾"）。

运行：python tests/goal_evidence_sandbox_test.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_goal_ev_test_")


def _slash_src():
    """[2026-11-10 拆分] CLI 源码 = slash_commands.py + cli/slash/*.py 并集。

    只扩扫描范围，断言不变。
    """
    cli = os.path.join(os.path.dirname(HERE), "xlly_harness", "cli")
    parts = [open(os.path.join(cli, "slash_commands.py"),
                  encoding="utf-8").read()]
    sd = os.path.join(cli, "slash")
    if os.path.isdir(sd):
        for fn in sorted(os.listdir(sd)):
            if fn.endswith(".py"):
                parts.append(open(os.path.join(sd, fn), encoding="utf-8").read())
    return "\n".join(parts)

from xlly_harness.goal_mode import evidence as EV          # noqa: E402
from xlly_harness.goal_mode import sandbox as SB           # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def t1_evidence_model():
    print("T1 证据模型：五类证据 + 指纹")
    f = EV.file_evidence("a.txt", "hello")
    check("FILE 证据带指纹", f.kind == EV.KIND_FILE and f.meta.get("fingerprint"))
    check("指纹稳定", EV.fingerprint("x") == EV.fingerprint("x"))
    check("指纹区分内容", EV.fingerprint("x") != EV.fingerprint("y"))

    empty = EV.diff_evidence("f.py", "same", "same")
    check("无改动的 DIFF 不算 ok", empty.ok is False and empty.payload.strip() == "")
    real = EV.diff_evidence("f.py", "a\n", "a\nb\n")
    check("有改动的 DIFF 算 ok", real.ok is True)

    ok_cmd = EV.command_evidence(["ls"], 0, stdout="x")
    bad_cmd = EV.command_evidence(["ls"], 1, stderr="no")
    check("命令返回码决定 ok", ok_cmd.ok is True and bad_cmd.ok is False)
    check("命令证据 describe 带 rc", "rc=1" in bad_cmd.describe())

    check("测试证据 0 通过不算 ok", EV.test_evidence("pytest", 0, 0).ok is False)
    check("测试证据有通过算 ok", EV.test_evidence("pytest", 3, 0).ok is True)
    check("空文本证据不算 ok", EV.text_evidence("   ").ok is False)


def t2_criteria_matching():
    print("T2 验收标准 -> 证据类型匹配")
    ev = EV.EvidenceEvaluator()

    v = ev.evaluate(["文件 a.txt 已创建"], [])
    check("零证据一律不过", v.passed is False and v.missing)

    v = ev.evaluate(["文件 a.txt 已创建"], [EV.file_evidence("a.txt", "x")])
    check("文件证据满足文件标准", v.passed is True)

    v = ev.evaluate(["测试全部通过"], [EV.test_evidence("pytest", 3, 0)])
    check("测试证据满足测试标准", v.passed is True)

    v = ev.evaluate(["测试通过"], [EV.file_evidence("a.txt", "x")])
    check("文件证据不满足测试标准", v.passed is False)

    v = ev.evaluate(["修改了 config.py"], [EV.file_evidence("config.py", "new")])
    check("diff 规则优先于 file 规则", v.passed is False)

    v = ev.evaluate(["修改了 config.py"], [EV.diff_evidence("config.py", "a", "b")])
    check("真改过才算满足 diff", v.passed is True)

    # [2026-10-13 修·审计发现] **证据目标必须对得上标准里的那个对象**。
    # 原来只判"证据类型符合规则"：`a.txt` 存在就能让「文件 b.txt 已创建」通过。
    v = ev.evaluate(["文件 b.txt 已创建"], [EV.file_evidence("a.txt", "x")])
    check("别的文件存在**不能**顶过 b.txt 的标准（原实现判通过）",
          v.passed is False and v.missing, v.to_dict())
    v = ev.evaluate(["文件 b.txt 已创建"], [EV.file_evidence("b.txt", "x")])
    check("同名文件仍然通过（没修成永远不通过）", v.passed is True, v.to_dict())
    v = ev.evaluate(["产出 eval_report.md 且非空"],
                    [EV.file_evidence("evidence.json", "{}")])
    check("多步场景：A 步产出物顶不过 B 步的标准", v.passed is False, v.to_dict())
    # 同末段但不同父目录：不许互相顶（与沙盒票据匹配同一口径）
    v = ev.evaluate([r"文件 C:\Windows\logs\a.log 已生成"],
                    [EV.file_evidence(r"D:\backup\logs\a.log", "x")])
    check("不同父目录的同名文件不许互相顶", v.passed is False, v.to_dict())
    # [2026-10-15 补·实跑] 上面那句注释写着"与沙盒票据匹配同一口径"，就必须**一起钉住**：
    # 否则一边收紧、另一边留着同一个误命中（票据那边只比末两段，同深度的不同盘照样命中）。
    from xlly_harness.tools import sandbox as _TS
    import time as _time
    _now = _time.time()
    _st_tk = {"grants": [{"code": "A1", "ts": _now, "expire": _now + 600,
                          "targets": [r"C:\Windows\logs\a.log"],
                          "when": "t", "text": "改它"}]}
    check("票据：同路径命中",
          _TS._grant_covers(_st_tk, "write_file", r"C:\Windows\logs\a.log")[0] is True)
    check("票据：不同父目录的同名文件不许命中",
          _TS._grant_covers(_st_tk, "write_file", r"D:\backup\logs\a.log")[0] is False)
    check("票据：子路径仍可命中（相对路径票 -> 绝对路径动作）",
          _TS._grant_covers(
              {"grants": [{"code": "A2", "ts": _now, "expire": _now + 600,
                           "targets": [r"ws\logs\a.log"],
                           "when": "t", "text": "改它"}]},
              "write_file", r"C:\proj\ws\logs\a.log")[0] is True)
    # 标准里没有可核对的实体时，退回原来的类型匹配（不误伤）
    v = ev.evaluate(["日志梳理完成"], [EV.file_evidence("any.txt", "x")])
    check("标准里没有路径时退回类型匹配（不误伤）", v.passed is True, v.to_dict())
    # [2026-10-13 自查] 匹配必须是**路径边界**而不是子串：`b.txt` 不该被
    # `a_b.txt` 顶过（`"b.txt" in "a_b.txt"` 为真 —— 初版就踩了这个坑）
    v = ev.evaluate(["文件 b.txt 已创建"], [EV.file_evidence("a_b.txt", "x")])
    check("子串相似不算命中（a_b.txt 顶不过 b.txt）", v.passed is False, v.to_dict())
    v = ev.evaluate(["文件 b.txt 已创建"], [EV.file_evidence("sub/b.txt", "x")])
    check("子目录下的同名文件算命中（相对路径合理）", v.passed is True, v.to_dict())

    strict = EV.EvidenceEvaluator(strict_unknown=True)
    v = strict.evaluate(["让世界更美好"], [EV.text_evidence("我尽力了")])
    check("strict_unknown 下未识别标准判失败", v.passed is False)

    v = ev.evaluate(["让世界更美好"], [EV.text_evidence("我尽力了")])
    check("默认兜底：有证据即过", v.passed is True)


def t3_verify_steps():
    print("T3 verify_steps 兼容 dict 与对象")
    steps = [{"description": "创建文件 a.txt", "acceptance_criteria": ["文件 a.txt 已创建"]}]
    v = EV.verify_steps(steps, [EV.file_evidence("a.txt", "x")])
    check("dict 步骤能取到标准", v.passed is True)

    v = EV.verify_steps(steps, [])
    check("无证据时不过", v.passed is False)

    class _Step:
        description = "创建文件 b.txt"
        acceptance_criteria = ["文件 b.txt 已创建"]

    v = EV.verify_steps([_Step()], [EV.file_evidence("b.txt", "x")])
    check("对象步骤能取到标准", v.passed is True)


def t4_strict_switch():
    print("T4 严格模式开关：默认关")
    check("默认未开启强制取证", EV.strict_enabled() is False)
    try:
        from xlly_harness import config as C
        C.GOAL_EVIDENCE_STRICT = True
        check("配了开关后开启", EV.strict_enabled() is True)
        C.GOAL_EVIDENCE_STRICT = False
        check("关回去生效", EV.strict_enabled() is False)
    except Exception as e:
        check("config 可写", False, str(e))


def t5_sandbox_paths():
    print("T5 沙盒：路径越界拦截")
    root = os.path.join(tempfile.mkdtemp(prefix="xlly_sb_"), "ws")
    sb = SB.WorkspaceSandbox(root)

    p = sb.safe_write("notes/a.txt", "深海能量块")
    check("正常写入", p.exists() and sb.safe_read("notes/a.txt") == "深海能量块")
    check("列目录排序", sb.safe_list("notes") == ["a.txt"])
    check("exists", sb.safe_exists("notes/a.txt") is True)
    check("删除文件", sb.safe_delete("notes/a.txt") is True)
    check("删不存在的返回 False", sb.safe_delete("notes/a.txt") is False)

    def intercepted(fn):
        try:
            fn()
            return False
        except SB.SecurityInterceptError:
            return True

    check("绝对路径越界被拦", intercepted(lambda: sb.safe_read("/etc/passwd")))
    check(".. 穿越被拦", intercepted(lambda: sb.safe_read("../../../../etc/passwd")))
    check("敏感文件名被拦", intercepted(lambda: sb.safe_write(".env", "SECRET=1")))
    check("目录外写在拦", intercepted(lambda: sb.safe_write("/tmp/x.txt", "x")))

    # 符号链接逃逸：沙盒内软链指向外部目录，resolve 后越界
    outside = tempfile.mkdtemp(prefix="xlly_out_")
    with open(os.path.join(outside, "secret.txt"), "w", encoding="utf-8") as fh:
        fh.write("topsecret")
    link = os.path.join(sb.root, "escape")
    try:
        os.symlink(outside, link)
        check("符号链接逃逸被拦", intercepted(lambda: sb.safe_read("escape/secret.txt")))
    except OSError:
        check("符号链接逃逸被拦（平台不支持 symlink，跳过）", True)

    sb.safe_write("keep/a.txt", "a")
    check("非空目录拒绝删除", intercepted(lambda: sb.safe_delete("keep")))


def t6_sandbox_exec():
    print("T6 沙盒：命令白名单与注入拦截")
    sb = SB.WorkspaceSandbox(tempfile.mkdtemp(prefix="xlly_sb2_"))

    # [2026-10-13 修·Windows] 原来这里用 `echo` / `cat` / `python3`：Windows 上
    # echo 是 shell 内建（没有 echo.exe）、cat 不存在、python3 这个名字本机也没有
    # （项目文档自己写了"系统只装了 python"）。三者都会抛 FileNotFoundError ——
    # 不是被沙盒拦住，而是整条套件直接崩。改用 sys.executable（绝对路径，不依赖
    # PATH）；沙盒白名单比对侧已去掉 .exe 后缀，所以 python.exe 能过"python"那条。
    py = sys.executable or "python"
    res = sb.safe_exec([py, "-c", "print('hi')"])
    check("白名单命令可跑", res.ok is True and res.stdout.strip() == "hi")
    check("返回码非 0 -> ok False",
          sb.safe_exec([py, "-c", "raise SystemExit(1)"]).ok is False)

    def intercepted(cmd, **kw):
        try:
            sb.safe_exec(cmd, **kw)
            return False
        except SB.SecurityInterceptError:
            return True

    check("非白名单命令被拦", intercepted(["curl", "http://x"]))
    check("分号注入被拦", intercepted("echo hi; rm -rf /"))
    check("管道被拦", intercepted("ls | cat"))
    check("空命令被拦", intercepted(""))
    check("cwd 越界被拦", intercepted(["ls"], cwd="../../"))

    sb.safe_write("slow.py", "import time\ntime.sleep(3)\n")
    res = sb.safe_exec([py, "slow.py"], timeout=0.5)
    check("超时被终止", res.timed_out is True and res.ok is False)

    small = SB.WorkspaceSandbox(tempfile.mkdtemp(prefix="xlly_sb3_"), max_output_bytes=64)
    small.safe_write("loud.py", "print('x' * 5000)\n")
    check("超长输出被截断并标注",
          "输出已截断" in small.safe_exec([py, "loud.py"]).stdout)


def t7_optin_default_off():
    print("T7 opt-in：默认不启用，行为不变")
    check("未配 GOAL_SANDBOX_ROOT 时不启用沙盒", SB.sandbox_root() is None)
    check("open_sandbox 返回 None", SB.open_sandbox() is None)

    from xlly_harness.goal_mode import engine as E
    check("_evidence_gate 未开严格模式返回 None",
          E._evidence_gate({"ok": True, "evidences": []}) is None)

    try:
        from xlly_harness import config as C
        C.GOAL_EVIDENCE_STRICT = True
        # 开了严格模式但 res 里没有 evidences 字段 -> 不误伤
        check("开了严格模式、无 evidences 字段 -> None",
              E._evidence_gate({"ok": True, "steps": []}) is None)
        # 提供了 evidences 且不足 -> 给出不过的裁决
        verdict = E._evidence_gate({
            "ok": True, "evidences": [],
            "steps": [{"description": "创建文件 a.txt"}],
        })
        check("开了严格模式且有 evidences -> 核查",
              isinstance(verdict, dict) and verdict.get("passed") is False)
        C.GOAL_EVIDENCE_STRICT = False
    except Exception as e:
        check("engine 证据闸接入", False, str(e))

    # [2026-10-13 修·评审发现 B2] 开关必须真的能"从配置打开"：只在代码里 getattr
    # 是打不开的 —— 用户走的是 config.toml -> config.apply（与 goal_max_step_tokens
    # 那批高级阀同一口径：不进 DEFAULTS、不进界面）。
    # ⚠️ 上一版这条断言只查 `"goal_evidence_strict" in src`，而 config.py 的**注释**
    # 里就有这两个字面量 —— 删掉 apply 的两行照样绿（评审实测指出：纸护栏）。
    # 现在改成**锚定赋值语句**的正则：行首非注释 + 必须出现 a.get("<key>")。
    try:
        import os as _os
        import re as _re
        src = open(_os.path.join(_os.path.dirname(HERE), "xlly_harness", "config.py"),
                   encoding="utf-8").read()
        for _k, _const in (("goal_evidence_strict", "GOAL_EVIDENCE_STRICT"),
                           ("goal_sandbox_root", "GOAL_SANDBOX_ROOT")):
            _pat = r'^\s*%s\s*=\s*[^\n#]*a\.get\(\s*"%s"' % (_const, _k)
            check("apply 里真读了 %s（注释不行、删行更不行）" % _k,
                  bool(_re.search(_pat, src, _re.M)))
        from xlly_harness import config as _C
        check("两个开关有模块级默认值（默认关）",
              getattr(_C, "GOAL_EVIDENCE_STRICT", None) is False
              and getattr(_C, "GOAL_SANDBOX_ROOT", None) == "")
    except Exception as e:
        check("config.apply 接线", False, str(e))


def t8_transition_table():
    print("T8 状态转移表：非法转移抛错 / 同状态幂等 / 空状态视为初始化")
    from xlly_harness.goal_mode import state as S
    from xlly_harness.goal_mode.guard import InvalidTransitionError

    check("运行中 -> 验证中 合法",
          S.can_transition(S.GOAL_IN_PROGRESS, S.GOAL_VERIFYING) is True)
    check("运行中 -> 暂停 合法（中断/熔断）",
          S.can_transition(S.GOAL_IN_PROGRESS, S.GOAL_PAUSED) is True)
    check("验证中 -> 运行中 合法（步骤事件来回切）",
          S.can_transition(S.GOAL_VERIFYING, S.GOAL_IN_PROGRESS) is True)
    check("暂停 -> 运行中 合法（/goal resume）",
          S.can_transition(S.GOAL_PAUSED, S.GOAL_IN_PROGRESS) is True)
    check("失败 -> 运行中 合法（再试一次）",
          S.can_transition(S.GOAL_FAILED, S.GOAL_IN_PROGRESS) is True)
    check("暂停 -> 完成 非法（不能跳过执行直接声称达成）",
          S.can_transition(S.GOAL_PAUSED, S.GOAL_COMPLETED) is False)
    check("未知状态名不合法",
          S.can_transition(S.GOAL_IN_PROGRESS, "GOAL_BOGUS") is False)
    check("同状态重复写幂等", S.can_transition(S.GOAL_PAUSED, S.GOAL_PAUSED) is True)

    st = S.new_state("转移表", "T-TRANS-1")
    S.set_state(st, S.GOAL_VERIFYING)                     # 合法：正常路径
    check("合法转移落盘", st["state"] == S.GOAL_VERIFYING)

    st["state"] = S.GOAL_PAUSED
    raised = False
    try:
        S.set_state(st, S.GOAL_COMPLETED, "凭空达成")
    except InvalidTransitionError:
        raised = True
    except Exception:
        raised = False
    check("非法转移抛 InvalidTransitionError", raised is True)
    check("抛错时不改动既有状态", st["state"] == S.GOAL_PAUSED, st["state"])

    S.set_state(st, S.GOAL_COMPLETED, "显式强制", force=True)
    check("force=True 是逃生口（恢复工具可用）", st["state"] == S.GOAL_COMPLETED)

    blank = {}
    S.set_state(blank, S.GOAL_PAUSED)
    check("空状态（还没落过盘）视为初始化，允许",
          blank.get("state") == S.GOAL_PAUSED)

    before = int(st.get("steps_executed") or 0)
    S.note(st, "bad_transition", "x")
    check("note() 不虚增步数", int(st.get("steps_executed") or 0) == before)
    check("note() 仍写进 history",
          any(h.get("action") == "bad_transition" for h in st.get("history") or []))


def t9_atomic_persist():
    print("T9 原子落盘：fsync 写入 / 不留 tmp / 读回一致")
    import os as _os
    from xlly_harness.goal_mode import state as S

    st = S.new_state("原子落盘", "T-ATOM-1")
    S.set_state(st, S.GOAL_VERIFYING)
    S.save_state(st)
    got = S.load_state("T-ATOM-1")
    check("写盘后可读回", got.get("state") == S.GOAL_VERIFYING, got.get("state"))
    check("当前槽也能读回", (S.load_state() or {}).get("goal_id") == "T-ATOM-1")

    d = _os.path.dirname(S.state_path())
    leftovers = [f for f in _os.listdir(d) if f.endswith(".tmp")]
    check("没有留下 .tmp 半截文件", not leftovers, leftovers)

    p = _os.path.join(d, "_atomic_probe.json")
    S.atomic_write_json(p, {"a": 1, "中文": "值"})
    check("atomic_write_json 能写能读", S.read_json(p) == {"a": 1, "中文": "值"})
    check("read_json 对不存在的文件返回 None",
          S.read_json(_os.path.join(d, "nope-not-here.json")) is None)


def t10_engine_evidence_from_disk():
    print("T10 引擎取证：按步骤声明的产出物到盘上核对（生产链路原来拿不到证据）")
    import os as _os
    import tempfile as _tf
    from xlly_harness import config as C
    from xlly_harness.goal_mode import engine as E
    from xlly_harness.goal_mode import state as S

    check("没声明产出物 -> 不取证（闸门不误伤）",
          E._collect_evidences({"steps": [{"title": "无产出物"}]}) is None)

    evs = E._collect_evidences({"steps": [{"outputs": ["no_such_file_9f2a.txt"]}]})
    check("声明了但盘上没有 -> 给出不通过的证据",
          isinstance(evs, list) and len(evs) == 1 and evs[0].ok is False)

    d = _tf.mkdtemp(prefix="xlly_ev_")
    f = _os.path.join(d, "made.txt")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("做好了")
    evs = E._collect_evidences({"steps": [{"outputs": [f]}]})
    check("真在盘上 -> 通过并带指纹",
          len(evs) == 1 and evs[0].ok is True
          and bool(evs[0].meta.get("fingerprint")))

    C.GOAL_EVIDENCE_STRICT = True
    import json as _json
    from xlly_harness.agents import autopilot as AP
    _g = AP.plan("证据闸-缺失", planner=lambda goal, context="": _json.dumps(
        [{"title": "建文件", "task": "建出 no_such_file_9f2a.txt",
          "acceptance_criteria": ["文件 no_such_file_9f2a.txt 已创建"],
          "outputs": ["no_such_file_9f2a.txt"]}], ensure_ascii=False))
    check("规划出的步骤带着验收标准与产出物",
          bool(_g["steps"][0].get("acceptance_criteria"))
          and _g["steps"][0].get("outputs") == ["no_such_file_9f2a.txt"],
          _g["steps"][0])
    S.save_state(S.new_state("证据闸-缺失", _g["id"]))
    res = E._settle({"ok": True, "status": "done", "failed": 0,
                     "steps": _g.get("steps") or []}, _g["id"])
    check("自报达成但盘上没有 -> 不判达成（落 PAUSED）",
          res.get("state") == S.GOAL_PAUSED, res.get("state"))
    check("裁决随结果带回给调用方",
          isinstance(res.get("evidence_verdict"), dict)
          and res["evidence_verdict"].get("passed") is False)
    _log = " ".join(str(x) for x in ((AP.load(_g["id"]) or {}).get("log") or []))
    check("证据不足时把'缺什么'写进目标日志（PAUSED 可执行）",
          "证据核查" in _log, _log[:160])

    S.save_state(S.new_state("证据闸-齐备", "T-EV-OK"))
    res = E._settle({"ok": True, "status": "done", "failed": 0,
                     "steps": [{"outputs": [f],
                                "acceptance_criteria": ["文件 made.txt 已创建"]}]},
                    "T-EV-OK")
    check("证据齐备 -> 正常判达成",
          res.get("state") == S.GOAL_COMPLETED, res.get("state"))

    C.GOAL_EVIDENCE_STRICT = False
    S.save_state(S.new_state("证据闸-关", "T-EV-OFF"))
    res = E._settle({"ok": True, "status": "done", "failed": 0,
                     "steps": [{"outputs": ["no_such_file_9f2a.txt"],
                                "acceptance_criteria": ["文件 no_such_file_9f2a.txt 已创建"]}]},
                    "T-EV-OFF")
    check("闸门默认关 -> 行为与改动前一致（照旧判达成）",
          res.get("state") == S.GOAL_COMPLETED, res.get("state"))


def t11_sandbox_wired():
    print("T11 沙盒接线：工具调用层真的过沙盒（原来 open_sandbox 无人调用）")
    import os as _os
    import tempfile as _tf
    from xlly_harness import config as C

    check("未配置根目录时恒放行",
          SB.check_tool("read_file", {"path": "/etc/passwd"})[0] is True)

    root = _os.path.join(_tf.mkdtemp(prefix="xlly_sbwire_"), "ws")
    _os.makedirs(root, exist_ok=True)
    C.GOAL_SANDBOX_ROOT = root
    try:
        ok_out, why_out = SB.check_tool("read_file", {"path": "../../etc/passwd"})
        check("越界路径被拦", ok_out is False and bool(why_out), why_out)
        ok_in, _ = SB.check_tool("read_file", {"path": "notes/a.txt"})
        check("沙盒内路径放行", ok_in is True)
        ok_inj, _ = SB.check_tool("run_shell", {"command": "echo hi; rm -rf /"})
        check("shell 注入被拦", ok_inj is False)
        ok_cmd, _ = SB.check_tool("run_shell", {"command": "echo hi"})
        check("白名单命令放行", ok_cmd is True)
        ok_curl, _ = SB.check_tool("run_shell", {"command": "curl http://x"})
        check("非白名单命令被拦", ok_curl is False)
    finally:
        C.GOAL_SANDBOX_ROOT = ""

    root_dir = _os.path.dirname(HERE)
    src = open(_os.path.join(root_dir, "xlly_harness", "safety", "permission.py"),
               encoding="utf-8").read()
    check("权限门（所有工具调用的汇合点）真的接了沙盒",
          "goal_mode import sandbox" in src and "check_tool" in src)


def t12_result_hygiene():
    print("T12 结果瘦身 + 取证路径与沙盒统一（评审 B1/B3 的回归）")
    import os as _os
    import tempfile as _tf
    from xlly_harness import config as C
    from xlly_harness.goal_mode import engine as E

    class _FakeEv(object):
        ok = True

    res = {"ok": True, "status": "done",
           "steps": [{"idx": 0, "title": "第一步", "status": "done",
                      "result": "x" * 5000, "outputs": ["a.txt"],
                      "acceptance_criteria": ["文件 a.txt 已创建"]}],
           "evidences": [_FakeEv()]}
    out = E._slim_result(res)
    check("步骤正文不出引擎（原来整份进服务端快照）",
          all("result" not in s for s in out["steps"]))
    check("步骤定位字段保留",
          out["steps"][0].get("idx") == 0 and out["steps"][0].get("status") == "done")
    check("证据正文换成条数",
          "evidences" not in out and out.get("evidences_count") == 1)

    root = _os.path.join(_tf.mkdtemp(prefix="xlly_evroot_"), "ws")
    _os.makedirs(root, exist_ok=True)
    with open(_os.path.join(root, "made.txt"), "w", encoding="utf-8") as fh:
        fh.write("ok")
    C.GOAL_SANDBOX_ROOT = root
    try:
        evs = E._collect_evidences({"steps": [{"outputs": ["made.txt"]}]})
        check("相对产出物按沙盒根解析（原来必然假 PAUSED）",
              isinstance(evs, list) and len(evs) == 1 and evs[0].ok is True, evs)
        evs2 = E._collect_evidences({"steps": [{"outputs": ["../../outside.txt"]}]})
        check("越界产出物不取证、记 denied",
              isinstance(evs2, list) and len(evs2) == 1 and evs2[0].ok is False
              and (evs2[0].meta or {}).get("denied") is True, evs2)
    finally:
        C.GOAL_SANDBOX_ROOT = ""
    evs3 = E._collect_evidences({"steps": [{"outputs": ["no_such_file_zzz.txt"]}]})
    check("未配沙盒时退回 cwd 口径（旧行为不变）",
          isinstance(evs3, list) and len(evs3) == 1 and evs3[0].ok is False)


def t13_status_shows_understanding():
    print("T13 /goal status 常驻显示目标理解（验收标准/待确认）")
    from xlly_harness.agents import autopilot as AP

    _g = AP.plan("显示理解产出", planner=lambda goal, context="": "[]")
    _g["understanding"] = {"goal": "复述一句话",
                           "acceptance": ["报告文件存在且非空", "每条结论可回溯证据"],
                           "unknowns": ["测评对象是 agent 还是程序"]}
    _txt = AP.render(_g)
    check("status 里有验收标准正文",
          "验收标准" in _txt and "报告文件存在且非空" in _txt, _txt[:200])
    check("status 里有待确认项",
          "待确认" in _txt and "测评对象是 agent 还是程序" in _txt, _txt[:200])

    _g2 = AP.plan("无理解产出", planner=lambda goal, context="": "[]")
    check("没有理解时不出现该区块", "验收标准" not in AP.render(_g2))


def t14_selfdrive_loop():
    print("T14 自续循环：正常回合 + 每轮自我发送 + goal_done 收尾（全程零模型调用）")
    from xlly_harness import config as C
    from xlly_harness.goal_mode import engine as E
    from xlly_harness.goal_mode import state as S
    from xlly_harness.tools.autopilot_tools import goal_done

    C.GOAL_EVIDENCE_STRICT = False
    seen = []
    # [2026-10-15 修·实跑带动] 达成声明要**盘上真有的路径**才算数（2026-10-13 起的
    # "完成只认盘上证据"）：这里原来声称的 `eval_report.md / evidence.json` 只是正文
    # 里的一句话 —— 既不在盘上、也不是两条独立路径，声明每轮都被驳回，目标一路跑到
    # 轮数上限（实跑才暴露）。现在按真实用法先落盘再声明。
    _d14 = tempfile.mkdtemp(prefix="xlly_sd_t14_")
    _outs14 = []
    for _n14 in ("eval_report.md", "evidence.json"):
        _p14 = os.path.join(_d14, _n14)
        with open(_p14, "w", encoding="utf-8") as _fh14:
            _fh14.write("t14 产出物")
        _outs14.append(_p14)

    def _turn(prompt):
        seen.append(prompt)
        if len(seen) == 1:
            return ("第一轮干完了。\n下一步：把 evidence.json 里的 id 对齐报告", {})
        goal_done("测评报告已产出，两个文件都在盘上", "、".join(_outs14))
        return ("收尾。", {})

    res = E.run_selfdrive("对上一轮做一次测评", _turn, max_rounds=5)
    check("两轮后收尾（goal_done 是唯一达成信号）", len(seen) == 2, seen)
    check("达成落 GOAL_COMPLETED", res.get("state") == S.GOAL_COMPLETED, res.get("state"))
    check("第一轮提示词就是目标本身", seen[0] == "对上一轮做一次测评", seen[0][:60])
    check("第二轮提示词带上模型自己写的下一步",
          "把 evidence.json 里的 id 对齐报告" in seen[1], seen[1][:200])
    check("第二轮提示词同时带固定模板（两者结合）",
          "goal_done" in seen[1] and "第 2 轮" in seen[1], seen[1][:200])
    _st = S.load_state() or {}
    check("轮次与下一步都落盘",
          int((_st.get("selfdrive") or {}).get("round") or 0) == 2, _st.get("selfdrive"))
    check("达成后解除自续（不会无限重发）",
          not (_st.get("selfdrive") or {}).get("armed"))

    def _never(prompt):
        return ("还在做。\n下一步：继续", {})

    res2 = E.run_selfdrive("跑不完的目标", _never, max_rounds=3)
    check("轮数用尽落 PAUSED 而不是完成", res2.get("state") == S.GOAL_PAUSED,
          res2.get("state"))
    check("PAUSED 原因说清轮数上限", "轮" in str(res2.get("reason") or ""),
          res2.get("reason"))
    check("没调 goal_done 就不算达成", res2.get("ok") is False)
    check("轮数用尽后仍可 resume（armed 保留）",
          bool((S.load_state() or {}).get("selfdrive", {}).get("armed")))

    n = {"c": 0}

    def _boom(prompt):
        n["c"] += 1
        if n["c"] >= 3:
            raise RuntimeError("模拟模型侧炸了")
        return ("ok\n下一步：再来", {})

    res3 = E.run_selfdrive("会炸的目标", _boom, max_rounds=9)
    check("异常落 PAUSED 且带原因",
          res3.get("state") == S.GOAL_PAUSED and "异常" in str(res3.get("reason") or ""),
          res3.get("reason"))
    check("异常前完成的轮次保留在盘上",
          int((S.load_state() or {}).get("selfdrive", {}).get("round") or 0) == 2,
          (S.load_state() or {}).get("selfdrive"))


# ── [2026-10-13 补] 自续语义的四个洞（T14 恰好绕开了它们）──────────────
# T14 用**注入的 run_turn 直接返回正文**来测引擎，所以它是绿的；但它测不到
# 下面这四件事 —— 而真机上失效的恰恰是这四件：
#   · 开关只在 CLI 里读环境变量 → config.toml 改不动，轮数用尽却提示去改一个
#     **不存在**的键（apply() 里根本没读）；
#   · CLI 抽"上一轮正文"读的是 _MD_BUF，而 turn_render 收尾已经把它清空
#     → "抄模型自己写的下一步"从未生效，每轮都退化成模板兜底句；
#   · /goal resume 不看模式 → 自续目标（没有 steps）会被扔给拆步链，立刻又 PAUSED；
#   · 自续进度在 /goal status 里看不见（单位是"轮"，不是"步"）。
def _sd_reset():
    """把自续相关开关复位成默认（用例之间不互相污染）。

    [2026-10-13 补] 这里原来只复位 GOAL_SELFDRIVE / MAX_ROUNDS：
    `GOAL_EVIDENCE_STRICT` 是**别的用例**（t10）设的，一旦它没把值还原，
    后面依赖"严格关"的自续断言就会红 —— 用例间靠顺序互相假设太脆。
    现在一并复位（严格取证是"覆盖面最广"的开关，必须显式管）。
    """
    from xlly_harness import config as C
    C.GOAL_SELFDRIVE = False
    C.GOAL_SELFDRIVE_MAX_ROUNDS = 20
    C.GOAL_EVIDENCE_STRICT = False
    C.GOAL_SANDBOX_ROOT = ""
    os.environ.pop("XLLY_GOAL_SELFDRIVE", None)


def t15_selfdrive_switch_config():
    print("T15 自续开关：config 可开（原来只有 env 能开）+ env 覆盖 + 非法上限兜底")
    from xlly_harness import config as C
    from xlly_harness.goal_mode import engine as E

    _sd_reset()
    check("模块级默认：关", getattr(C, "GOAL_SELFDRIVE", None) is False)
    check("默认不启用自续", E.selfdrive_enabled() is False)
    C.GOAL_SELFDRIVE = True
    check("config 打开即生效（config.toml 那条路通了）",
          E.selfdrive_enabled() is True)
    os.environ["XLLY_GOAL_SELFDRIVE"] = "0"
    check("env=0 压过 config（临时关）", E.selfdrive_enabled() is False)
    os.environ["XLLY_GOAL_SELFDRIVE"] = "1"
    C.GOAL_SELFDRIVE = False
    check("env=1 压过 config（临时开）", E.selfdrive_enabled() is True)
    os.environ["XLLY_GOAL_SELFDRIVE"] = "maybe"
    check("env 认不出的值不改结论", E.selfdrive_enabled() is False)

    check("轮数上限默认 20", E.selfdrive_max_rounds() == 20)
    C.GOAL_SELFDRIVE_MAX_ROUNDS = 7
    check("轮数上限 config 可设", E.selfdrive_max_rounds() == 7)
    for _bad in (0, -3, None, "abc"):
        C.GOAL_SELFDRIVE_MAX_ROUNDS = _bad
        check("非法上限 %r 退回 20（写 0 不许把兜底关掉）" % (_bad,),
              E.selfdrive_max_rounds() == 20)
    _sd_reset()


def t16_selfdrive_reply_from_turn():
    print("T16 抽取口径：回合收尾后仍取得到正文/用量（原读 _MD_BUF 恒为空）")
    import types
    from xlly_harness.goal_mode import engine as E2
    from xlly_harness.cli import slash_commands as SC

    # 模拟真机回合结束瞬间：`_MD_BUF`（flush 时清空）与 `_answer_text`（final 时清空）
    # **都**是空的，真正留存的是 `_LAST_REPLY["text"]`（`/last` 读的就是它）。
    fake = types.SimpleNamespace(
        _MD_BUF="",
        _RICH_STATE={"_answer_text": ""},
        _LAST_REPLY={"text": "第一轮干完了。\n下一步：核对 evidence.json 的 id"},
        _LAST_USAGE={"total": 4321, "source": "provider"})
    _txt = SC._turn_reply_text(fake)
    check("正文取得到（读 _LAST_REPLY，不是 _MD_BUF/_answer_text）",
          "核对 evidence.json" in _txt, _txt)
    check("抠得出模型自己写的下一步",
          E2.extract_next_step(_txt) == "核对 evidence.json 的 id",
          E2.extract_next_step(_txt))
    check("用量取得到",
          SC._turn_usage_meta(fake).get("tokens") == 4321
          and SC._turn_usage_meta(fake).get("usage_source") == "provider",
          SC._turn_usage_meta(fake))
    # 终止原因要能透出来（自续靠它判断"这一轮是不是被截断的"）
    fake_stop = types.SimpleNamespace(_LAST_USAGE={},
                                      _TURN_META={"stop": "max-tokens"})
    check("终止原因透得出来", SC._turn_usage_meta(fake_stop).get("stop") == "max-tokens",
          SC._turn_usage_meta(fake_stop))
    check("_LAST_REPLY 空时退回 _answer_text",
          SC._turn_reply_text(types.SimpleNamespace(
              _LAST_REPLY={}, _RICH_STATE={"_answer_text": "次选"})) == "次选")
    check("都没有时退回 _MD_BUF",
          SC._turn_reply_text(types.SimpleNamespace(
              _LAST_REPLY={}, _RICH_STATE={}, _MD_BUF="残留")) == "残留")
    check("没有用量返回空 dict（不编数）",
          SC._turn_usage_meta(types.SimpleNamespace(_RICH_STATE={},
                                                    _LAST_USAGE={})) == {})

    _root = os.path.dirname(HERE)
    _sc = _slash_src()
    check("CLI 那轮真的接了抽取器（不是直接读 _MD_BUF）",
          "return (_turn_reply_text(), _turn_usage_meta())" in _sc)
    import re as _re
    _tr = open(os.path.join(_root, "xlly_harness", "cli", "turn_render.py"),
               encoding="utf-8").read()
    check("依据成立：turn_render 收尾确实清空 _MD_BUF",
          bool(_re.search(r'if flush:.*?_RPL\(\)\._MD_BUF = ""', _tr, _re.S)))
    check("依据成立：final 里清空 _answer_text（所以不能读它）",
          bool(_re.search(r'_RICH_STATE\["_answer_text"\] = ""', _tr)))
    check("依据成立：final 里写入 _LAST_REPLY（留存的那份）",
          '_RPL()._LAST_REPLY["text"]' in _tr)
    check("依据成立：end 事件里记了终止原因",
          '"stop"' in _tr and "stop_reason" in _tr)


def t16b_selfdrive_round_prompts():
    print("T16b 轮次提示词：第 1 轮 = 用户原话；后续轮 = 锚点 + 进度 + 下一步（不重发目标）")
    from xlly_harness.goal_mode import engine as E5
    from xlly_harness.goal_mode import state as S5

    S5.save_state(S5.new_state("先清槽", "T-SD-CLEAR3"))
    st = E5.arm_selfdrive("把报告写出来", max_rounds=3)

    _p1 = E5.selfdrive_next_prompt("把报告写出来", 1, "", st)
    check("第 1 轮就是用户原话（不再套模板、不再预先理解）",
          _p1 == "把报告写出来", _p1)
    check("第 1 轮里没有模板壳子（用户那句话原样进会话历史）",
          "goal_done" not in _p1 and "第 1 轮" not in _p1, _p1[:80])

    # 第 2 轮起：锚点 + 进度 + 下一步，且**不重发目标全文**
    st = S5.load_state() or {}
    st["selfdrive"]["outputs_done"] = ["evidence.json"]
    st["selfdrive"]["next_step"] = "写报告"
    S5.save_state(st)
    # [2026-10-15 修·实跑带动] 原为 `* 40`（240 字 < 400），于是
    # `[:400] in p and 全文 not in p` 自相矛盾 —— 这条断言**永远不可能过**。
    # 改成真的超过 400 字，才测得到"锚点被截断"这件事。
    _long_goal = "把报告写出来" * 80
    _p2 = E5.selfdrive_next_prompt(_long_goal, 2, "还在做。\n下一步：写报告", st)
    check("第 2 轮带轮次与上限", "第 2 轮" in _p2 and "最多 3 轮" in _p2, _p2[:80])
    check("第 2 轮带原始目标锚点（但截断到 400 字，防重发目标当工作）",
          _long_goal[:400] in _p2 and _long_goal not in _p2)
    check("第 2 轮带已落盘产出物并说明别重做",
          "evidence.json" in _p2 and "别重做" in _p2, _p2[:400])
    check("第 2 轮带上一轮的下一步", "写报告" in _p2)
    check("第 2 轮明确了要求：这一轮要落盘产出物",
          "盘上必须多出这一轮的产出物" in _p2)
    check("第 2 轮禁止重发目标原文", "不要重发" in _p2)

    # 计划块：understanding 还在时仍旧要渲（resume / 老数据路径）
    _und = {"acceptance": ["报告文件存在且非空"],
            "steps": [{"title": "收集材料", "task": "读 evidence.json",
                       "outputs": ["evidence.json"]}]}
    st2 = E5.arm_selfdrive("另一个目标", understanding=_und, max_rounds=3)
    check("understanding 里的产出物仍记进 outputs_expected",
          (st2.get("selfdrive") or {}).get("outputs_expected") == ["evidence.json"],
          (st2.get("selfdrive") or {}).get("outputs_expected"))
    _p3 = E5.selfdrive_next_prompt("另一个目标", 2, "x\n下一步：收集材料", st2)
    check("有计划时第 2 轮渲出计划块",
          "收集材料" in _p3 and "验收标准" in _p3, _p3[:400])

    # 被驳回的声明：缺口要顶到下一轮开头
    st3 = S5.load_state() or {}
    st3["selfdrive"]["verify_gap"] = "missing.txt 不在盘上"
    S5.save_state(st3)
    _p4 = E5.selfdrive_next_prompt("另一个目标", 3, "x\n下一步：补齐", st3)
    check("缺口顶到下一轮 prompt 里",
          "完成声明被驳回" in _p4 and "missing.txt" in _p4, _p4[:300])
    _sd_reset()


def t16c_selfdrive_completion_needs_disk_evidence():
    print("T16c 完成只认盘上证据：声称的文件不在盘上 -> 驳回声明并继续跑")
    import os as _os
    import tempfile as _tf
    from xlly_harness.goal_mode import engine as E6
    from xlly_harness.goal_mode import state as S6
    from xlly_harness.tools.autopilot_tools import goal_done, _split_paths

    check("产出物清单能拆（逗号/中文顿号/括注）",
          _split_paths("a.txt、b.md（已落盘），c.json") == ["a.txt", "b.md", "c.json"],
          _split_paths("a.txt、b.md（已落盘），c.json"))

    S6.save_state(S6.new_state("先清槽", "T-SD-CLEAR4"))
    _d = _tf.mkdtemp(prefix="xlly_sd_ev_")
    _real = _os.path.join(_d, "made.txt")
    with open(_real, "w", encoding="utf-8") as _fh:
        _fh.write("做好了")

    # ① 全都真实存在 -> 达成
    _st = E6.arm_selfdrive("真产出物", max_rounds=5)
    _gid = str(_st.get("goal_id") or "")

    def _turn_ok(prompt):
        goal_done("做完了", outputs=_real)
        return ("收尾。", {})

    _res = E6.run_selfdrive("", _turn_ok, resume=True)
    check("产出物真在盘上 -> 判达成", _res.get("state") == S6.GOAL_COMPLETED,
          _res.get("state"))
    check("产出物记进 outputs_done",
          _real in ((S6.load_state() or {}).get("selfdrive", {}).get("outputs_done") or []))
    check("目标 id 不变", str(_res.get("goal_id") or "") == _gid)

    # ② 声称了但盘上没有 -> 驳回，循环继续（下一轮才收尾）
    S6.save_state(S6.new_state("先清槽", "T-SD-CLEAR5"))
    E6.arm_selfdrive("假产出物", max_rounds=5)
    _seen = []

    def _turn_bad(prompt):
        _seen.append(prompt)
        goal_done("我做好了", outputs="no_such_file_zzz.txt")
        return ("收尾。", {})

    _res2 = E6.run_selfdrive("", _turn_bad, max_rounds=3)
    check("声称的文件不在盘上 -> 不判达成",
          _res2.get("state") == S6.GOAL_PAUSED, _res2.get("state"))
    check("驳回后继续跑了第 2 轮（不是原地卡死）", len(_seen) == 3, len(_seen))
    check("第 2 轮 prompt 开头提示了缺口",
          "完成声明被驳回" in _seen[1] and "no_such_file_zzz.txt" in _seen[1],
          _seen[1][:200])
    _st2 = S6.load_state() or {}
    _sd2 = _st2.get("selfdrive") or {}
    check("被驳回的声明已清空（不许拿旧声明冒充达成）",
          not _sd2.get("done_claimed")
          and "no_such_file_zzz.txt" in str(_sd2.get("verify_gap") or ""), _sd2)

    # ③ 一个路径都不声称 -> 无从核查，不误伤（沿用"没提供证据就不判"的口径）
    S6.save_state(S6.new_state("先清槽", "T-SD-CLEAR6"))
    E6.arm_selfdrive("没有产出物", max_rounds=5)

    def _turn_none(prompt):
        goal_done("做完了", evidence="口头依据")
        return ("收尾。", {})

    _res3 = E6.run_selfdrive("", _turn_none, resume=True)
    check("没声称任何产出物 -> 不误伤，按达成收尾",
          _res3.get("state") == S6.GOAL_COMPLETED, _res3.get("state"))

    # ④ 严格取证开着时，"不填 outputs"不再等于放行（审计发现：一句话绕过证据闸）
    from xlly_harness import config as C6
    C6.GOAL_EVIDENCE_STRICT = True
    S6.save_state(S6.new_state("先清槽", "T-SD-STRICT"))
    E6.arm_selfdrive("严格取证下不填产出物", max_rounds=5)
    _seen_s = []

    def _turn_hollow(prompt):
        _seen_s.append(prompt)
        goal_done("我做好了（没写产出物）")
        return ("收尾。", {})

    _res_s = E6.run_selfdrive("", _turn_hollow, resume=True)
    check("严格档下不提供产出物 -> 不判达成",
          _res_s.get("state") != S6.GOAL_COMPLETED, _res_s.get("state"))
    check("第 1 次驳回会在 prompt 里索要产出物证据",
          len(_seen_s) >= 2 and "产出物" in _seen_s[1], (_seen_s[1][:200] if len(_seen_s) > 1 else ""))
    check("反复不给证据 -> 最终不达成（不静默放行）",
          _res_s.get("state") in (S6.GOAL_PAUSED, S6.GOAL_FAILED), _res_s.get("state"))

    # ⑤ 严格档下**给了真产出物**仍要正常达成（别修成永远不通过）
    import tempfile as _tf6
    _d6 = _tf6.mkdtemp(prefix="xlly_sd_strict_")
    _real6 = _os.path.join(_d6, "ok.txt")
    with open(_real6, "w", encoding="utf-8") as _fh6:
        _fh6.write("真的落盘了")
    S6.save_state(S6.new_state("先清槽", "T-SD-STRICT2"))
    E6.arm_selfdrive("严格取证下给真产出物", max_rounds=5)

    def _turn_real(prompt):
        goal_done("做完了", outputs=_real6)
        return ("收尾。", {})

    _res_r = E6.run_selfdrive("", _turn_real, resume=True)
    check("严格档下产出物真实存在 -> 正常判达成",
          _res_r.get("state") == S6.GOAL_COMPLETED, _res_r.get("state"))
    C6.GOAL_EVIDENCE_STRICT = False

    # ⑥ 上下文被截断（stop 明确告知）-> 不许再自续
    S6.save_state(S6.new_state("先清槽", "T-SD-CLEAR7"))
    E6.arm_selfdrive("会被截断的目标", max_rounds=5)

    def _turn_cut(prompt):
        return ("", {"stop": "max-tokens"})

    _res4 = E6.run_selfdrive("", _turn_cut, resume=True)
    check("这一轮被截断 -> 落 PAUSED（不再自我发送）",
          _res4.get("state") == S6.GOAL_PAUSED, _res4.get("state"))
    check("原因说清是被截断而不是完成",
          "截断" in str(_res4.get("reason") or ""), _res4.get("reason"))
    check("轮次没有被拿去凑数（只跑了 1 轮）",
          int((S6.load_state() or {}).get("selfdrive", {}).get("round") or 0) <= 1)
    _sd_reset()


def t17_selfdrive_resume_and_status():
    print("T17 resume 分流 + status 可见：自续目标按轮续跑、查得到进度")
    from xlly_harness.goal_mode import engine as E3
    from xlly_harness.goal_mode import state as S3
    from xlly_harness.tools.autopilot_tools import goal_done
    from xlly_harness.cli import slash_commands as SC

    S3.save_state(S3.new_state("先清槽", "T-SD-CLEAR"))
    check("没有自续目标时不可续", E3.selfdrive_resumable() is False)

    st = E3.arm_selfdrive("会被中断的自续目标")
    gid = str(st.get("goal_id") or "")
    st = S3.load_state() or {}
    st["selfdrive"]["round"] = 1
    st["selfdrive"]["next_step"] = "把报告写出来"
    S3.set_state(st, S3.GOAL_PAUSED, "用户中断（自续第 1 轮）")
    S3.save_state(st)
    check("中断后的自续目标可续（resume 不再掉回拆步链）",
          E3.selfdrive_resumable() is True)

    seen = []

    def _turn(prompt):
        seen.append(prompt)
        return ("收尾。", {})

    res = E3.run_selfdrive("", _turn, resume=True)
    check("resume 接着跑：第一轮就是第 2 轮",
          bool(seen) and "第 2 轮" in seen[0], (seen[0][:100] if seen else ""))
    check("上一轮写的下一步带进提示词",
          bool(seen) and "把报告写出来" in seen[0])
    check("续跑不另起目标", str(res.get("goal_id") or "") == gid)

    # 普通目标仍然走老的 resume_goal（分流不能把老路吃掉）
    S3.save_state(S3.new_state("普通目标", "T-SD-PLAIN"))
    check("普通目标不按自续续跑", E3.selfdrive_resumable() is False)

    # goal_done 只在自续目标里登记（普通对话里别误触发）
    out = goal_done("我说完成了", "证据")
    check("没在跑自续目标时不登记", out.startswith("[..]"), out[:60])

    E3.arm_selfdrive("要收尾的目标")
    st = S3.load_state() or {}
    st["selfdrive"]["round"] = 3
    S3.save_state(st)
    out2 = goal_done("测评报告已产出，两个文件都在盘上", "eval_report.md")
    check("自续目标里登记成功", out2.startswith("[ok]"), out2[:80])
    got = S3.load_state() or {}
    check("声明/依据/轮次都落盘",
          (got.get("selfdrive") or {}).get("done_claimed")
          == "测评报告已产出，两个文件都在盘上"
          and int((got.get("selfdrive") or {}).get("done_round") or 0) == 3)
    check("空 summary 被拒", goal_done("").startswith("[!!]"))

    _txt = SC._goal_status(str(got.get("goal_id") or ""))
    check("status 显示自续轮次与上限", "自续：第 3/20 轮" in _txt, _txt[-300:])
    check("status 显示上一轮自己写的下一步", "下一步：" in _txt, _txt[-300:])
    check("status 显示 goal_done 的达成声明", "goal_done" in _txt, _txt[-300:])

    # [2026-10-18] 驳回原因与连续计数必须显示 —— 这是用户当场决定
    # "去补文件 / 改目标 / 放弃"的唯一依据（原来只显示 paused，原因只在日志里）。
    _stb = S3.load_state() or {}
    _stb["selfdrive"]["verify_gap"] = "你声称的 a.txt 在盘上不存在"
    _stb["selfdrive"]["claim_reject_streak"] = 2
    S3.save_state(_stb)
    _txt2 = SC._goal_status(str(got.get("goal_id") or ""))
    check("status 显示驳回原因（verify_gap）", "在盘上不存在" in _txt2, _txt2[-400:])
    check("status 显示连续驳回次数", "连续第 2 次" in _txt2, _txt2[-400:])

    _stb["selfdrive"]["outputs_done"] = ["out/report.md"]
    _stb["selfdrive"]["verify_gap"] = ""
    S3.save_state(_stb)
    _txt3 = SC._goal_status(str(got.get("goal_id") or ""))
    check("status 显示已确认落盘的产出物", "已确认落盘" in _txt3
          and "out/report.md" in _txt3, _txt3[-400:])

    _sc = _slash_src()
    _i_sd = _sc.find("selfdrive_resumable()")
    # [2026-11-10 拆分] 模块下沉一层，相对导入由 `from ..goal_mode` 变为
    # `from ...goal_mode`；用正则接受 2/3 个点，只更新位置相关字面量。
    import re as _re2
    _m_old = _re2.search(r"from \.+goal_mode import resume as _rsg", _sc)
    _i_old = _m_old.start() if _m_old else -1
    check("CLI resume 分支先判模式、后走旧路", -1 < _i_sd < _i_old, (_i_sd, _i_old))
    _sd_reset()


def t18_selfdrive_limits_from_config():
    print("T18 上限接线：config 的上限真的作用到收尾，且状态机不被绕过")
    from xlly_harness import config as C
    from xlly_harness.goal_mode import engine as E4
    from xlly_harness.goal_mode import state as S4

    _sd_reset()
    S4.save_state(S4.new_state("先清槽", "T-SD-CLEAR2"))
    C.GOAL_SELFDRIVE_MAX_ROUNDS = 3
    _st = E4.arm_selfdrive("按 config 上限跑")
    check("config 上限进了运行态",
          int((_st.get("selfdrive") or {}).get("max_rounds") or 0) == 3)
    _st2 = E4.arm_selfdrive("显式参数优先", max_rounds=2)
    check("显式 max_rounds 压过 config",
          int((_st2.get("selfdrive") or {}).get("max_rounds") or 0) == 2)

    res = E4.run_selfdrive("跑到上限", lambda p: ("还在做。\n下一步：继续", {}))
    check("按 config 的 3 轮收尾（不是写死的 20）",
          "3 轮" in str(res.get("reason") or ""), res.get("reason"))
    check("跑满落 PAUSED 且 ok=False",
          res.get("state") == S4.GOAL_PAUSED and res.get("ok") is False)
    check("还能 resume（armed 保留）",
          bool((S4.load_state() or {}).get("selfdrive", {}).get("armed")))

    # 达成那条路：PAUSED -> IN_PROGRESS -> COMPLETED 必须都是合法转移
    st = S4.load_state() or {}
    S4.set_state(st, S4.GOAL_IN_PROGRESS, "续跑")
    S4.save_state(st)

    # [2026-10-15 修·实跑带动] 同 T14：声称的产出物必须是**盘上真有的路径**，
    # 原来写的是「文件在盘上」这句正文 —— 每轮都被驳回，永远落不到 COMPLETED。
    _d18 = tempfile.mkdtemp(prefix="xlly_sd_t18_")
    _real18 = os.path.join(_d18, "done.txt")
    with open(_real18, "w", encoding="utf-8") as _fh18:
        _fh18.write("done")

    def _done_turn(prompt):
        from xlly_harness.tools.autopilot_tools import goal_done
        goal_done("做完了", _real18)
        return ("收尾。", {})

    res2 = E4.run_selfdrive("", _done_turn, resume=True)
    check("续跑后调 goal_done 落 COMPLETED",
          res2.get("state") == S4.GOAL_COMPLETED, res2.get("state"))
    check("达成后解除自续",
          not (S4.load_state() or {}).get("selfdrive", {}).get("armed"))
    _sd_reset()


def t19_empty_goal_is_not_success():
    print("T19 假完成修复：一步都没有的 run 不许判\"目标达成\"")
    from xlly_harness.goal_mode import engine as E7
    from xlly_harness.goal_mode import state as S7

    # autopilot 对「total=0 且没有 pending」会给出 status="done"/ok=True
    # （`done == total and total` 为假 -> else 分支 -> running if pending else done）。
    # 旧代码据此判 GOAL_COMPLETED —— 什么都没干却显示"目标达成"。
    for _gid in ("T-SD-EMPTY", "T-SD-EMPTY2"):
        S7.save_state(S7.new_state("空目标", _gid))
    res = E7._settle({"ok": True, "status": "done", "total": 0, "done": 0,
                      "failed": 0, "skipped": 0, "pending": 0,
                      "steps": []}, "T-SD-EMPTY")
    check("total=0 的 run 落 PAUSED 而不是 COMPLETED",
          res.get("state") == S7.GOAL_PAUSED, res.get("state"))
    check("ok 被改回 False（不许对外说成功）", res.get("ok") is False)
    check("原因说清\"没有可执行的工作\"",
          "没有步骤清单" in str(res.get("reason") or ""), res.get("reason"))
    check("留了一笔 empty_goal_run 痕迹（/goal status 看得见）",
          any(h.get("action") == "empty_goal_run"
              for h in (S7.load_state() or {}).get("history") or []))

    # 反例：真有步骤且全做完 -> 仍要正常判达成（别把闸门做成永远不通过）
    res2 = E7._settle({"ok": True, "status": "done", "total": 2, "done": 2,
                       "failed": 0, "skipped": 0, "pending": 0,
                       "steps": [{"idx": 0}, {"idx": 1}]}, "T-SD-EMPTY2")
    check("有步骤且全完成 -> 正常判达成",
          res2.get("state") == S7.GOAL_COMPLETED, res2.get("state"))


def t20_braces_in_goal_do_not_crash():
    print("T20 花括号修复：目标/下一步里带 {} 不许把模板 format 崩掉")
    from xlly_harness.goal_mode import engine as E8
    from xlly_harness.goal_mode import state as S8

    check("_fmt_safe 转义花括号",
          E8._fmt_safe("a{b}c") == "a{{b}}c" and E8._fmt_safe(None) == "")

    # ① 自续轮次提示词：目标里带 JSON/f-string 太常见
    S8.save_state(S8.new_state("先清槽", "T-SD-BRACE"))
    st = E8.arm_selfdrive("把 config 改成 {\"a\": 1} 并落盘", max_rounds=3)
    _p2 = E8.selfdrive_next_prompt("把 config 改成 {\"a\": 1} 并落盘", 2,
                                   "做完了。\n下一步：写 {\"b\": 2}", st)
    check("目标带花括号不崩且原样出现在提示词里",
          '{"a": 1}' in _p2, _p2[:200])
    check("下一步带花括号也不崩", '{"b": 2}' in _p2)
    check("模板自己的占位符仍被替换（轮次写进去了）",
          "{round}" not in _p2 and "第 2 轮" in _p2)

    # ② 第一轮=原话：不带模板，天然安全
    check("第 1 轮原样返回，花括号照样安全",
          E8.selfdrive_next_prompt("目标 {x} {y}", 1, "", st) == "目标 {x} {y}")

    # ③ 理解阶段（老拆步链那条路）也不能崩：模板是 .format，goal 里有 {} 是常态
    _r = E8.understand("把 run(self) 改成 run(self, **kw) {注意}",
                       runner=lambda task: ("{", "{bad json"))
    check("understand 对带花括号的目标不抛异常（正常返回 ok=False）",
          isinstance(_r, dict) and _r.get("ok") is False, str(_r)[:120])


def t21_selfdrive_turn_stop_and_empty():
    print("T21 轮末判据：中断/截断/空轮都不许再自续；每轮用量不许重复或漏记")
    from xlly_harness.goal_mode import engine as E9
    from xlly_harness.goal_mode import state as S9

    def _fresh(gid, text="目标"):
        S9.save_state(S9.new_state(text, gid))
        return E9.arm_selfdrive(text, max_rounds=5)

    # ① 用户在回合里 Ctrl+C：服务端 end 的 status=interrupted
    _fresh("T-SD-INT")
    _n = {"c": 0}

    def _interrupted(prompt):
        _n["c"] += 1
        return ("", {"stop": "interrupted"})

    _r = E9.run_selfdrive("目标", _interrupted, resume=True)
    check("interrupted 落 PAUSED（用户中断不许变成自动续跑）",
          _r.get("state") == S9.GOAL_PAUSED, _r.get("state"))
    check("只跑了一轮就停", _n["c"] == 1, _n["c"])
    check("原因写明是中断/没正常结束",
          "中断" in str(_r.get("reason") or ""), _r.get("reason"))

    # ② 撞单轮步数上限
    _fresh("T-SD-MAXSTEP")

    def _maxsteps(prompt):
        return ("做了一半", {"stop": "max_steps"})

    _r2 = E9.run_selfdrive("目标", _maxsteps, resume=True)
    check("max_steps 也落 PAUSED", _r2.get("state") == S9.GOAL_PAUSED)
    check("原因写明撞单轮步数上限",
          "步数上限" in str(_r2.get("reason") or ""), _r2.get("reason"))

    # ③ status=ok 但这一轮什么都没产出（没正文、没工具）
    _fresh("T-SD-NOTHING")

    def _silent(prompt):
        return ("", {"stop": "ok", "content_chars": 0, "tools": 0})

    _r3 = E9.run_selfdrive("目标", _silent, resume=True)
    check("空轮落 PAUSED（不空转）", _r3.get("state") == S9.GOAL_PAUSED)
    check("原因写明没有任何产出",
          "没有任何产出" in str(_r3.get("reason") or ""), _r3.get("reason"))

    # ④ 反例：没正文但调过工具 = 干了活，必须继续（不能误停）
    _fresh("T-SD-TOOLSONLY")
    _seq = {"i": 0}

    def _tools_only(prompt):
        _seq["i"] += 1
        if _seq["i"] >= 2:
            from xlly_harness.tools.autopilot_tools import goal_done
            goal_done("落盘完成")
            return ("收尾", {"stop": "ok", "content_chars": 0, "tools": 2})
        return ("", {"stop": "ok", "content_chars": 0, "tools": 3})

    _r4 = E9.run_selfdrive("目标", _tools_only, resume=True)
    check("只调工具不写字的回合不算空转（跑满并达成）",
          _r4.get("state") == S9.GOAL_COMPLETED, _r4.get("state"))

    # ⑤ 每轮用量记账：不重复、不漏记
    _fresh("T-SD-TOK")
    _tk = {"i": 0}

    def _tokens(prompt):
        _tk["i"] += 1
        if _tk["i"] >= 3:
            from xlly_harness.tools.autopilot_tools import goal_done
            goal_done("好了")
        return ("干了点活。\n下一步：继续", {"tokens": 3000, "stop": "ok",
                                            "content_chars": 5, "tools": 1})

    E9.run_selfdrive("目标", _tokens, resume=True)
    _st = S9.load_state() or {}
    check("三轮各 3000 -> 全局正好 9000（旧写法会少记/重复）",
          int(_st.get("tokens") or 0) == 9000, _st.get("tokens"))
    _sd_reset()


def main():
    print("=" * 60)
    for fn in (t1_evidence_model, t2_criteria_matching, t3_verify_steps,
               t4_strict_switch, t5_sandbox_paths, t6_sandbox_exec,
               t7_optin_default_off, t8_transition_table, t9_atomic_persist,
               t10_engine_evidence_from_disk, t11_sandbox_wired,
               t12_result_hygiene, t13_status_shows_understanding,
               t14_selfdrive_loop, t15_selfdrive_switch_config,
               t16_selfdrive_reply_from_turn, t16b_selfdrive_round_prompts,
               t16c_selfdrive_completion_needs_disk_evidence,
               t17_selfdrive_resume_and_status,
               t18_selfdrive_limits_from_config,
               t19_empty_goal_is_not_success,
               t20_braces_in_goal_do_not_crash,
               t21_selfdrive_turn_stop_and_empty):
        fn()
        print("")
    print("=" * 60)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("目标模式 证据验证 + 沙盒 + 自续语义 测试全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
