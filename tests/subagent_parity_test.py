# -*- coding: utf-8 -*-
"""子 Agent 能力对齐：他们也是干活的 agent，不该被限制"怎么干"。

[2026-10-11 新增] 用户口径：**子 Agent 也是跟主 Agent 一样干活的 agent**。
本轮把四处"限制怎么干活"的预置代码打开（默认放开，只留通用护栏）：

  1. 子 Agent 系统提示里那套"最多 5 次工具 / 不要问问题 / 200 字内 /
     禁止再派子 Agent"—— 现在默认不追加（config.SUBAGENT_STRICT_RULES）；
  2. orchestrator.FORBIDDEN 那 13 个"子 Agent 无权调用"的工具 —— 默认空集，
     子 Agent 与主 Agent 同工具面（config.SUBAGENT_TOOL_LOCK 可回到旧口径）；
  3. 专家团按角色锁工具（reviewer 不能跑命令、summarizer 没有工具）—— 默认不锁
     （config.TEAM_ROLE_TOOL_LOCK 可回到旧口径）；
  4. 架构层给子 Agent 下"不要重新规划/不许改计划"的命令、发私有历史副本 ——
     改成真实历史 + 明确"怎么干由你决定"。

保留的只有**通用**护栏（不是针对子 Agent 的"怎么干活"）：
  · 递归深度（config.SUBAGENT_MAX_DEPTH，默认 2；0=不限）—— 防无限套娃烧 token；
  · 步数预算（config.SUBAGENT_MAX_STEPS）与省电开关；
  · 计划模式的写拦截（那是**模式层**的语义：批准前不许改文件，不在此列）。

运行：python tests/subagent_parity_test.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_parity_")

from xlly_harness import config  # noqa: E402
from xlly_harness.agents import orchestrator as ORCH  # noqa: E402
from xlly_harness.agents import roles as ROLES  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _with_cfg(**kw):
    """临时改 config，恢复时还原（含"本来没有这个属性"的情况）。"""
    class _Ctx:
        def __enter__(self):
            self.old = {}
            for k, v in kw.items():
                self.old[k] = getattr(config, k, None)
                setattr(config, k, v)
            return self

        def __exit__(self, *a):
            for k, v in self.old.items():
                if v is None:
                    try:
                        delattr(config, k)
                    except Exception:
                        pass
                else:
                    setattr(config, k, v)
            return False
    return _Ctx()


class FakeStream:
    """假 llm 补全：第一次返回一个工具调用，第二次收尾。"""

    def __init__(self, tool_name, args=None):
        self.tool_name = tool_name
        self.args = args or {}
        self.calls = 0
        self.seen = []

    def __call__(self, messages, show=True, track=True, on_delta=None):
        self.calls += 1
        self.seen.append(list(messages))
        if self.calls == 1:
            return {"role": "assistant", "content": None,
                    "tool_calls": [{"id": "c1", "type": "function",
                                    "function": {"name": self.tool_name,
                                                 "arguments": __import__("json")
                                                 .dumps(self.args)}}]}
        return {"role": "assistant", "content": "收尾"}


def _run_with_stub(tool_name, spec=None, args=None, executed=None):
    """跑一次 run_one，把 registry.execute 换成记录器（不产生真实副作用）。"""
    import xlly_harness.tools.registry as R
    from xlly_harness.llm import client as CL
    fake = FakeStream(tool_name, args)
    orig_stream = CL.stream_completion
    orig_exec = R.execute
    seen_exec = []

    def _exec(name, a=None, **kw):
        seen_exec.append(name)
        return "[执行器桩] %s" % name

    CL.stream_completion = fake
    R.execute = _exec
    try:
        s = {"id": "t", "role": "general", "task": "随便做点事"}
        s.update(spec or {})
        out = ORCH.run_one(s)
    finally:
        CL.stream_completion = orig_stream
        R.execute = orig_exec
    if executed is not None:
        executed.extend(seen_exec)
    return out, fake, seen_exec


def t1_prompt_free():
    print("\n[T1] 子 Agent 系统提示：默认没有『限制怎么干活』那套条款")
    p = ROLES.get_system_prompt("general")
    check("没有『最多 5 次』", "最多 5 次" not in p, p[:60])
    check("没有『不要问问题』", "不要问问题" not in p)
    check("没有『200 字内』", "200 字内" not in p)
    check("没有『禁止调用 spawn_subagent』", "禁止调用" not in p)
    check("角色身份仍在（分工不是限制）", "通用助手" in p, p[:40])
    with _with_cfg(SUBAGENT_STRICT_RULES=True):
        p2 = ROLES.get_system_prompt("general")
        check("显式打开严格条款后，旧条文回来",
              "最多 5 次" in p2 and "禁止调用" in p2, p2[-60:])
    with _with_cfg(SUBAGENT_TOOL_LOCK=True):
        check("TOOL_LOCK 一并带回严格条文",
              "最多 5 次" in ROLES.get_system_prompt("general"))


def t2_tool_surface():
    print("\n[T2] 工具面：默认与主 Agent 相同（旧 FORBIDDEN 不再生效）")
    check("默认 depth=1 不禁任何工具", ORCH.forbidden_tools(1) == set(),
          ORCH.forbidden_tools(1))
    # [2026-10-25] 权限裁决层在**本组用例之外**：本组问的是"工具面是否与主
    # Agent 相同"，而 `self_write_file` 属 DEV_TOOLS（任何档位都要用户点头），
    # 无交互通道时按最保守策略拒绝 —— 那是 safety/permission 的专门测试覆盖的
    # 审批策略，不是工具面。这里把裁决层放行以隔离变量（同一思路：
    # tests/goal_provider_usage_test.py 用 config.PERMISSION_LEVEL 隔离权限层）。
    import xlly_harness.safety.permission as PERM
    _orig_decide = PERM.decide
    PERM.decide = lambda name, args=None: {
        "action": "allow", "level": "full", "risk": "safe", "dev": False,
        "reason": "测试隔离：本组只验证工具面"}
    try:
        for name in ("spawn_subagent", "remember", "self_write_file", "job_kill",
                     "run_shell_bg"):
            execd = []
            _run_with_stub(name, executed=execd)
            check("  可以调用 %s" % name, execd == [name], execd)
        with _with_cfg(SUBAGENT_TOOL_LOCK=True):
            check("打开 TOOL_LOCK 后旧名单回来了",
                  "spawn_subagent" in ORCH.forbidden_tools(1), ORCH.forbidden_tools(1))
            execd = []
            _out, fake, _e = _run_with_stub("spawn_subagent", executed=execd)
            tool_msgs = [str(m.get("content") or "") for m in fake.seen[-1]
                         if m.get("role") == "tool"]
            check("  旧口径下被拦（工具回执里给出原因）",
                  execd == [] and any("无权调用" in x for x in tool_msgs),
                  (execd, tool_msgs))
    finally:
        PERM.decide = _orig_decide


def t3_depth_guard():
    print("\n[T3] 递归护栏：只拦『再派子 Agent』，且可配置为不限")
    check("默认上限 2", ORCH._max_depth() == 2, ORCH._max_depth())
    check("depth=1 还能派", not (ORCH.RECURSION_TOOLS & ORCH.forbidden_tools(1)))
    check("depth=2 不许再派", ORCH.RECURSION_TOOLS <= ORCH.forbidden_tools(2),
          ORCH.forbidden_tools(2))
    check("到顶时只禁递归工具，别的照给",
          "remember" not in ORCH.forbidden_tools(2), ORCH.forbidden_tools(2))
    # [2026-11-13 P0-3] 与 T2 同样的隔离：`spawn_subagent` 自 2026-11-09 H9 起是
    # `dangerous`，自动审批档位下要人工确认；单测没有交互通道 → 一律拒绝。那样
    # 「depth=1 放行」测的就不是深度护栏而是审批策略。本组只问深度，故把裁决层放行。
    import xlly_harness.safety.permission as PERM
    _orig_decide = PERM.decide
    PERM.decide = lambda name, args=None: {
        "action": "allow", "level": "full", "risk": "safe", "dev": False,
        "reason": "测试隔离：本组只验证深度护栏"}
    try:
        execd = []
        _out, fake, _e = _run_with_stub("spawn_subagent", spec={"_depth": 2},
                                        executed=execd)
        tool_msgs = [str(m.get("content") or "") for m in fake.seen[-1]
                     if m.get("role") == "tool"]
        check("depth=2 的 spawn 被拦（且不是『无权调用』口径）",
              execd == [] and any("嵌套上限" in x for x in tool_msgs),
              (execd, tool_msgs))
        execd2 = []
        _run_with_stub("spawn_subagent", spec={"_depth": 1}, executed=execd2)
        check("depth=1 的 spawn 放行", execd2 == ["spawn_subagent"], execd2)
    finally:
        PERM.decide = _orig_decide
    with _with_cfg(SUBAGENT_MAX_DEPTH=0):
        check("SUBAGENT_MAX_DEPTH=0 -> 完全不限", ORCH.forbidden_tools(9) == set(),
              ORCH.forbidden_tools(9))


def t4_history_seed():
    print("\n[T4] 上下文对齐：子 Agent 也能看到对话历史")
    hist = [{"role": "user", "content": "之前说过项目在 L 盘"},
            {"role": "assistant", "content": "收到"},
            {"role": "tool", "tool_call_id": "x", "content": "工具回执"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "y"}]}]
    _out, fake, _e = _run_with_stub("read_file", spec={"history": hist,
                                                       "task": "接着干"})
    first = fake.seen[0]
    joined = "\n".join(str(m.get("content") or "") for m in first)
    check("历史里的对话被带进去了", "L 盘" in joined, joined[:60])
    check("tool 角色消息没有原样搬（避免请求被拒）",
          all(m.get("role") != "tool" for m in first), [m.get("role") for m in first])
    check("带 tool_calls 的 assistant 也跳过",
          all(not m.get("tool_calls") for m in first))
    check("system 只有一条（子 Agent 自己的）",
          sum(1 for m in first if m.get("role") == "system") == 1)
    check("顺序：system -> 历史 -> 本条任务",
          first[0]["role"] == "system" and first[-1]["role"] == "user"
          and "接着干" in str(first[-1]["content"]), [m.get("role") for m in first])
    # 调用方不传 history 时保持老行为（只有 system + 任务）
    _out2, fake2, _e2 = _run_with_stub("read_file")
    check("不传 history 时行为不变（system + 任务两条）",
          len(fake2.seen[0]) == 2, [m.get("role") for m in fake2.seen[0]])


def t5_spawn_tool_uses_shared_runner():
    print("\n[T5] spawn_subagent：删掉私有迷你循环，走同一条 run_one")
    import xlly_harness.tools.registry as R
    from xlly_harness.tools import subagent as SA
    captured = []

    def _fake_run_one(spec, **kw):
        captured.append(spec)
        return spec.get("id", ""), "子 Agent 的结果"

    orig = ORCH.run_one
    ORCH.run_one = _fake_run_one
    try:
        out = SA._spawn("查一下磁盘占用", "researcher")
    finally:
        ORCH.run_one = orig
    check("spawn 走的是 orchestrator.run_one", len(captured) == 1, captured)
    check("角色被透传", (captured[0] or {}).get("role") == "researcher",
          captured[0])
    check("没有自带 allowed_tools 锁",
          "allowed_tools" not in (captured[0] or {}), captured[0])
    check("返回结果原样回给模型", out == "子 Agent 的结果", out)
    check("文件里不再有独立的 FORBIDDEN 名单",
          not hasattr(SA, "FORBIDDEN"), dir(SA))
    with open(os.path.join(ROOT, "xlly_harness", "tools", "subagent.py"),
              encoding="utf-8") as _fh:
        _src = _fh.read()
    check("旧的写死系统提示常量已删掉（不再自带提示词）",
          "SUBAGENT_PROMPT" not in _src, "SUBAGENT_PROMPT" in _src)
    check("自己的迷你循环也没了（不再直接调 stream_completion）",
          "stream_completion" not in _src, "stream_completion" in _src)
    check("工具仍注册在册", "spawn_subagent" in R.TOOL_MAP)


def t6_expert_team_spec():
    print("\n[T6] 专家团：默认不按角色锁工具、系统提示不带铁律")
    from xlly_harness.agents.team_engine import ExpertTeam
    specs = []

    def runner(spec):
        specs.append(spec)
        return spec.get("id", ""), "PASS"

    t = ExpertTeam("目标", runner=runner)
    t._ask("tester", "跑个测试")
    s = specs[0]
    check("不给 allowed_tools（与主 Agent 同工具面）",
          "allowed_tools" not in s, list(s.keys()))
    check("系统提示不带『铁律』那套限制",
          "铁律" not in str(s.get("system_prompt") or ""),
          str(s.get("system_prompt") or "")[:60])
    with _with_cfg(TEAM_ROLE_TOOL_LOCK=True):
        specs.clear()
        t2 = ExpertTeam("目标", runner=runner)
        t2._ask("tester", "跑个测试")
        check("打开锁后按角色给白名单",
              isinstance(specs[0].get("allowed_tools"), list),
              specs[0].get("allowed_tools"))


if __name__ == "__main__":
    t1_prompt_free()
    t2_tool_surface()
    t3_depth_guard()
    t4_history_seed()
    t5_spawn_tool_uses_shared_runner()
    t6_expert_team_spec()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("子 Agent 能力对齐测试全部通过")
    sys.exit(0)