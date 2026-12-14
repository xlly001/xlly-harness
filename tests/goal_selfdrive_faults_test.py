# -*- coding: utf-8 -*-
"""自续引擎**故障注入**：喂畸形的 run_turn，检查它是否还能守住不变量。

为什么需要（2026-10-18）：
  正常路径已有六个假厂商 E2E + 三个真模型场景覆盖。但 `run_turn` 是**宿主注入**的
  函数 —— CLI 传的是真实回合，服务端传的是自调用回合，测试里传各种替身。
  任何一方返回了意料外的东西（None / 空串 / 畸形 meta / 抛异常），引擎都必须：
    1. 不崩（异常不许穿出去，除了键盘中断也要转成 PAUSED）；
    2. 状态永远停在合法值（GOAL_PAUSED / COMPLETED / FAILED，不许留在半路）；
    3. **绝不谎报达成**（没调过 goal_done 就不能 COMPLETED）；
    4. 跨进程锁必须释放（否则之后每次 /goal 都被自己的锁挡住）；
    5. 落盘 state 必须是合法 JSON 且 round 不超上限。

这些不变量比"能跑通"更重要 —— 它们是无人值守长跑的下限。
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_faults_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _state_path():
    from xlly_harness import config
    return os.path.join(config.ROOT_DIR, "goal_state.json")


def _load_state():
    p = _state_path()
    if not os.path.isfile(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


LEGAL = ("GOAL_IN_PROGRESS", "GOAL_PAUSED", "GOAL_COMPLETED", "GOAL_FAILED")


def run_case(label, turn, max_rounds=2, expect_state=None, expect_completed=False):
    """跑一次自续，返回 (结果, 落盘状态)。断言不变量后交给调用方加具体检查。"""
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.agents import engine_lock as L
    print()
    print("故障用例：%s" % label)
    print("-" * 62)
    crashed = None
    res = None
    try:
        res = ge.run_selfdrive("%s 的目标" % label, turn, max_rounds=max_rounds)
    except BaseException as e:                                   # noqa: BLE001
        crashed = "%s: %s" % (type(e).__name__, e)
    check("引擎没有把异常抛出去", crashed is None, crashed)
    st = _load_state()
    state = str(st.get("state") or "")
    check("落盘状态是合法值（不是半路）", state in LEGAL, state)
    check("state 文件是合法 JSON 且 goal_id 在", bool(st.get("goal_id")), st)
    rnd = int(((st.get("selfdrive") or {}).get("round")) or 0)
    check("round 没超过上限", rnd <= max_rounds, (rnd, max_rounds))
    if expect_state:
        check("状态是 %s" % expect_state, state == expect_state, state)
    if not expect_completed:
        check("没有谎报达成", state != "GOAL_COMPLETED", state)
    # 锁必须已释放（否则下一次 /goal 会被自己的锁挡住）
    try:
        _ok, info = L.acquire("故障注入复查")
        check("跨进程锁已释放", _ok is True, info)
        if _ok:
            L.release((info or {}).get("token"))
    except Exception as e:                                       # noqa: BLE001
        check("跨进程锁已释放（探测没出错）", False, e)
    return res, st


def t1_turn_raises():
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        raise RuntimeError("模型连不上")

    res, _st = run_case("run_turn 抛普通异常", turn, expect_state=ge.GOAL_PAUSED)
    check("reason 里带上异常信息",
          "模型连不上" in str((res or {}).get("reason") or ""),
          (res or {}).get("reason"))


def t2_turn_circuit_break():
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        raise ge.CircuitBreak("用户从接口端请求停止")

    res, _st = run_case("run_turn 抛 CircuitBreak（停止）", turn,
                        expect_state=ge.GOAL_PAUSED)
    check("reason 说明是停止/中断",
          any(k in str((res or {}).get("reason") or "")
              for k in ("停止", "中断", "CircuitBreak")),
          (res or {}).get("reason"))


def t3_turn_returns_none():
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return None

    run_case("run_turn 返回 None（解包失败）", turn, expect_state=ge.GOAL_PAUSED)


def t4_turn_returns_junk_tuple():
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return ["只有一个元素"]

    run_case("run_turn 返回单元素列表", turn, expect_state=ge.GOAL_PAUSED)


def t5_empty_round():
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return "", {}

    run_case("空回合（无正文无工具）", turn, expect_state=ge.GOAL_PAUSED)


def t6_weird_meta():
    """meta 里的值类型乱七八糟，不许把引擎带崩，也不许影响"没达成"的判断。"""
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return "我在做事", {"content_chars": "12", "tools": None,
                            "stop": 123, "tokens": "不是数字",
                            "usage_source": None}

    run_case("meta 类型全乱（字符串/None/数字）", turn,
             expect_state=ge.GOAL_PAUSED)


def t7_stop_status_bad():
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return "被截断了", {"content_chars": 5, "tools": 0, "stop": "length"}

    run_case("回合终止状态是 length（上下文截断）", turn,
             expect_state=ge.GOAL_PAUSED)


def t8_claim_without_evidence():
    """声称达成但盘上没有产出物：必须驳回，绝不许 COMPLETED。"""
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode import state as gs
    ge.arm_selfdrive("声称达成的目标", max_rounds=2)

    def turn(_p):
        # 模拟轮内模型调 goal_done（真实路径是工具改盘上 state，这里直接改）
        st = gs.load_state() or {}
        sd = st.get("selfdrive") or {}
        sd["done_claimed"] = "我做完了"
        sd["done_outputs"] = ["这个文件根本不在/missing_zzz.txt"]
        st["selfdrive"] = sd
        gs.save_state(st)
        return "做完了", {"content_chars": 4, "tools": 1, "stop": "ok",
                          "tokens": 100, "usage_source": "provider"}

    res, st = run_case("声称达成但产出物不存在", turn, max_rounds=2,
                       expect_state=ge.GOAL_PAUSED)
    sd = st.get("selfdrive") or {}
    check("verify_gap 记下缺口", bool(str(sd.get("verify_gap") or "").strip()),
          sd.get("verify_gap"))
    check("声明被清空（不许拿旧声明冒充）", not sd.get("done_claimed"),
          sd.get("done_claimed"))


def t9_tokens_negative():
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return "做事", {"content_chars": 2, "tools": 0, "stop": "ok",
                        "tokens": -99999, "usage_source": "provider"}

    _res, st = run_case("tokens 为负（记账不许变负）", turn,
                        expect_state=ge.GOAL_PAUSED)
    check("全局 tokens 没被写成负数", int(st.get("tokens") or 0) >= 0,
          st.get("tokens"))


def t10_resume_without_armed():
    """盘上没有 armed 的自续目标时，resume 必须**如实拒绝**：
    不许凭空 arm 一个空目标、不许白跑一轮、更不许谎报达成。"""
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode import state as gs
    # 清掉自续标记
    st = gs.load_state() or {}
    sd = st.get("selfdrive") or {}
    sd["armed"] = False
    st["selfdrive"] = sd
    gs.save_state(st)
    before = _load_state()
    calls = {"n": 0}

    def turn(_p):
        calls["n"] += 1
        return "不该跑到这里", {"content_chars": 6, "tools": 0, "stop": "ok"}

    res = ge.run_selfdrive("", turn, resume=True, max_rounds=1)
    st2 = _load_state()
    print("  [..] resume(未 armed) 返回：%s" % (res or {}).get("reason"))
    check("状态仍合法", str(st2.get("state") or "") in LEGAL, st2.get("state"))
    check("没有谎报达成", str(st2.get("state") or "") != "GOAL_COMPLETED",
          st2.get("state"))
    check("标了 resume_noop", bool((res or {}).get("resume_noop")), res)
    check("reason 说清『没有可续跑的自续目标』",
          "没有可续跑" in str((res or {}).get("reason") or ""),
          (res or {}).get("reason"))
    check("一轮都没跑（不白烧钱）", calls["n"] == 0, calls["n"])
    check("没有把盘上状态改成新目标",
          str(st2.get("goal_id") or "") == str(before.get("goal_id") or ""),
          (before.get("goal_id"), st2.get("goal_id")))


def t11_disk_full_on_web_job():
    """落盘失败（磁盘满/只读/权限）时，Web 任务必须**明确失败**，绝不停在 running。

    `goal_mode.state.save_state` 是故意 fail-fast 的（写不进去就抛，不假装保存成功）。
    这里验证边界层 `routes_mode._worker` 接住它之后：
      · 任务翻成 error（不是永远 running，否则之后所有 /goal 都会被 409 挡住）；
      · reason 给出**可执行**的处置说明（磁盘/权限 + 用 resume 重试）；
      · `_ACTIVE` 清空、跨进程锁释放 —— 进程内还能继续干活。
    """
    from xlly_harness.server import routes_mode as M
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.agents import engine_lock as L
    print()
    print("故障用例：落盘失败（模拟磁盘满）下的 Web 任务")
    print("-" * 62)
    jid = "t-disk"
    with M._LOCK:
        M._JOBS[jid] = {"jid": jid, "kind": "goal", "text": "落盘失败测试",
                        "arch": "", "status": "running", "started": 0.0,
                        "events": [], "stop": False, "result": {}}
        M._ACTIVE["jid"] = jid
    orig = ge.save_state
    orig_sd = M._run_goal_selfdrive
    orig_enabled = ge.selfdrive_enabled
    orig_goal = ge.run_goal

    def boom(*_a, **_k):
        raise OSError(28, "No space left on device (模拟)")

    def _boom_goal(*_a, **_k):
        raise OSError(28, "No space left on device (模拟)")

    try:
        # 走老链入口，并把入口本身替换成"抛落盘异常"：这条路径**不碰网络**，
        # 失败点稳定落在 _worker 的异常处理分支（正是本用例要测的边界）。
        ge.selfdrive_enabled = lambda: False
        ge.run_goal = _boom_goal
        M._worker(jid)
    except BaseException as e:                                   # noqa: BLE001
        check("_worker 自己没把异常抛出去", False, "%s: %s" % (type(e).__name__, e))
    finally:
        ge.save_state = orig
        M._run_goal_selfdrive = orig_sd
        ge.selfdrive_enabled = orig_enabled
        ge.run_goal = orig_goal
    job = M._JOBS.get(jid) or {}
    status = str(job.get("status") or "")
    result = job.get("result") or {}
    reason = str(result.get("reason") or "")
    check("任务没有停在 running", status != "running", status)
    check("状态是 error", status == "error", status)
    check("reason 说明写盘失败", "写盘失败" in reason, reason[:140])
    check("reason 给了处置指引（磁盘/权限 + resume）",
          ("磁盘" in reason and "resume" in reason), reason[:200])
    check("result 标了 disk_error", bool(result.get("disk_error")), result)
    check("_ACTIVE 已清空（不挡住后续任务）", not M._ACTIVE.get("jid"),
          M._ACTIVE.get("jid"))
    kinds = [e.get("kind") for e in (job.get("events") or [])]
    check("有 error 事件", "error" in kinds, kinds)
    check("有 end 事件（收尾没被跳过）", "end" in kinds, kinds)
    try:
        _ok, info = L.acquire("落盘失败后复查")
        check("跨进程锁已释放", _ok is True, info)
        if _ok:
            L.release((info or {}).get("token"))
    finally:
        with M._LOCK:
            M._JOBS.pop(jid, None)
            if M._ACTIVE.get("jid") == jid:
                M._ACTIVE["jid"] = ""


def t12_save_fails_mid_run_then_resume():
    """轮中写盘失败（磁盘满）之后 resume：必须从**一致的检查点**继续。

    关注的不是"能不能抛"（fail-fast 是设计），而是三点一致性：
      1. 失败的这一轮**不能**在盘上留下"已完成"的痕迹（进度宁可回退，不许虚报）；
      2. resume 之后能接着跑完，且**不重复记账**（tokens 不会凭空翻倍）；
      3. 全程不谎报达成。
    """
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode import state as gs
    from xlly_harness.agents import engine_lock as L
    print()
    print("故障用例：轮中写盘失败 -> resume 从一致检查点继续")
    print("-" * 62)
    real_save = ge.save_state
    call = {"n": 0}

    def flaky(st, *a, **k):
        call["n"] += 1
        if call["n"] <= 1:
            return real_save(st, *a, **k)     # 首次（arm 落盘）成功
        raise OSError(28, "No space left on device (模拟)")

    raised = None
    ge.save_state = flaky
    try:
        try:
            ge.run_selfdrive("轮中写盘失败的目标", lambda _p: (
                "推进", {"content_chars": 2, "tools": 0, "stop": "ok",
                         "tokens": 100, "usage_source": "provider"}), max_rounds=1)
        except BaseException as e:                               # noqa: BLE001
            raised = "%s: %s" % (type(e).__name__, e)
    finally:
        ge.save_state = real_save
    check("落盘失败如实抛出（fail-fast，不吞）", raised is not None, raised)
    st = _load_state()
    sd = st.get("selfdrive") or {}
    check("盘上没留下『这一轮已完成』的痕迹",
          int(sd.get("round") or 0) == 0, sd.get("round"))
    check("仍是 armed（进度可续）", sd.get("armed") is True, sd.get("armed"))
    check("没有谎报达成", str(st.get("state")) != "GOAL_COMPLETED",
          st.get("state"))
    # 锁必须已释放，否则下面的 resume 会被自己的锁挡住
    _ok, info = L.acquire("轮中失败后复查")
    check("锁已释放", _ok is True, info)
    if _ok:
        L.release((info or {}).get("token"))

    # 第二轮：盘上"写好了"，用假的完成声明 + 空缺口让它收尾
    o_done, o_verify = ge.selfdrive_done, ge._verify_selfdrive_claim
    try:
        ge.selfdrive_done = lambda _st: (True, "补偿：已完成")
        ge._verify_selfdrive_claim = lambda _st: ((), ())
        res = ge.run_selfdrive("", lambda _p: (
            "补偿跑完", {"content_chars": 4, "tools": 1, "stop": "ok",
                         "tokens": 100, "usage_source": "provider"}),
            resume=True, max_rounds=1)
    finally:
        ge.selfdrive_done, ge._verify_selfdrive_claim = o_done, o_verify
    st2 = _load_state()
    check("resume 后达成", str(st2.get("state")) == "GOAL_COMPLETED",
          st2.get("state"))
    check("resume 后 round=1（只算真正落盘的那一轮）",
          int((st2.get("selfdrive") or {}).get("round") or 0) == 1,
          (st2.get("selfdrive") or {}).get("round"))
    check("用量没有被重复记账（两轮各 100，不该是 400）",
          int(st2.get("tokens") or 0) == 100, st2.get("tokens"))
    check("返回体没有谎报", bool((res or {}).get("ok")) is True, res)


def main():
    print("=" * 62)
    print("自续引擎故障注入：畸形输入下的不变量")
    print("=" * 62)
    for fn in (t1_turn_raises, t2_turn_circuit_break, t3_turn_returns_none,
               t4_turn_returns_junk_tuple, t5_empty_round, t6_weird_meta,
               t7_stop_status_bad, t8_claim_without_evidence,
               t9_tokens_negative, t10_resume_without_armed,
               t11_disk_full_on_web_job,
               t12_save_fails_mid_run_then_resume):
        try:
            fn()
        except BaseException as e:                               # noqa: BLE001
            check("%s 自身没崩" % fn.__name__, False,
                  "%s: %s" % (type(e).__name__, e))
    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("自续故障注入测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
