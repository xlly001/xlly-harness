# -*- coding: utf-8 -*-
"""L14 HITL 审批协调器回归（纯标准库，asyncio，不写盘、不起服务）。

锁死的事实
----------
1. 等待是协程级挂起：审批挂起期间别的协程照常推进（用 tick 次数与耗时实测）；
2. 批准 / 拒绝 / 超时 / 取消四条路径都能唤醒等待方，且终态与原因正确；
3. 重复 resolve：同决策幂等（不改原因/时间），冲突决策明确报错；
4. 并发多个请求互不干扰：同会话与跨会话各一组；
5. 审批记录可按会话查询；实例之间零共享（无全局单例）；
6. 不变量：pending 必有未到期超时时刻；人为构造缺失超时的 pending 必须判失败。

用法：``python tests/approval_test.py``（退出码 0 表示全部通过）。
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from xlly_harness.core import approval as A  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> " + str(detail)))
    if not cond:
        FAILS.append(name)
    return bool(cond)


# ══════════════════════════════════════════════════════════════════
# 1. 挂起不阻塞事件循环 + 批准唤醒
# ══════════════════════════════════════════════════════════════════

def test_pending_does_not_block_loop():
    async def scenario():
        loop = asyncio.get_running_loop()
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "rm_rf", "high", {"path": "/tmp/x"})
        ticks = 0

        async def ticker():
            start = loop.time()
            nonlocal ticks
            while loop.time() - start < 0.08:
                ticks += 1
                await asyncio.sleep(0.005)
            return loop.time() - start

        waiter = asyncio.create_task(coord.wait(req.request_id))
        elapsed = await ticker()
        blocked = waiter.done()
        still_pending = req.pending
        await asyncio.sleep(0)
        loop_ok = not waiter.done()

        coord.resolve(req.request_id, "approve", "确认删除")
        result = await asyncio.wait_for(waiter, 1.0)
        return ticks, elapsed, blocked, still_pending, loop_ok, result, req

    ticks, elapsed, blocked, still_pending, loop_ok, result, req = asyncio.run(scenario())
    check("挂起期间其它协程持续获得调度（tick >= 5）", ticks >= 5, ticks)
    check("挂起期间耗时正常推进（>= 0.05s）", elapsed >= 0.05, elapsed)
    check("审批未 resolve 前等待方保持挂起", blocked is False)
    check("审批未 resolve 前请求保持 pending", still_pending is True)
    check("让出事件循环一轮后仍未误唤醒", loop_ok is True)
    check("批准唤醒并返回同一记录对象", result is req)
    check("批准终态 = approved", req.state == A.APPROVED, req.state)


def test_approve_wakes_and_default_reason():
    async def scenario():
        loop = asyncio.get_running_loop()
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "chmod", "high", {"mode": "777"})
        waiter = asyncio.create_task(coord.wait(req.request_id))
        await asyncio.sleep(0.01)
        check("批准前等待方未完成", not waiter.done())
        started = loop.time()
        coord.resolve(req.request_id, "approve", "")
        result = await asyncio.wait_for(waiter, 1.0)
        return result, loop.time() - started

    result, latency = asyncio.run(scenario())
    check("批准唤醒延迟 < 0.2s", latency < 0.2, latency)
    check("空原因批准使用原因代码", result.reason_code == A.REASON_OPERATOR_APPROVED,
          result.reason_code)
    check("原因代码属于内核登记枚举", result.reason_code in A.REASON_CODES,
          result.reason_code)
    check("未填写原因时 reason 为空串而非 None", result.reason == "",
          repr(result.reason))
    check("批准记录有 resolved_at", isinstance(result.resolved_at, float), result.resolved_at)


# ══════════════════════════════════════════════════════════════════
# 2. 拒绝 / 超时 / 取消三条唤醒路径
# ══════════════════════════════════════════════════════════════════

def test_deny_wakes_with_reason():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "http_post", "medium", {"url": "https://example.com"})
        waiter = asyncio.create_task(coord.wait(req.request_id))
        await asyncio.sleep(0.01)
        coord.resolve(req.request_id, "deny", "对外请求需走白名单", actor="alice")
        return await asyncio.wait_for(waiter, 1.0)

    result = asyncio.run(scenario())
    check("拒绝终态 = denied", result.state == A.DENIED, result.state)
    check("拒绝原因原样保留", result.reason == "对外请求需走白名单", result.reason)
    check("拒绝原因代码 = operator_denied",
          result.reason_code == A.REASON_OPERATOR_DENIED, result.reason_code)
    check("审批人写入 actor", result.actor == "alice", result.actor)


def test_timeout_wakes():
    async def scenario():
        loop = asyncio.get_running_loop()
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "transfer_money", "critical", timeout=0.05)
        started = loop.time()
        waiter = asyncio.create_task(coord.wait(req.request_id))
        result = await asyncio.wait_for(waiter, 2.0)
        return req, result, loop.time() - started

    req, result, elapsed = asyncio.run(scenario())
    check("超时后等待方被唤醒（未无限等待）", result is req)
    check("超时终态 = timeout", req.state == A.TIMEOUT, req.state)
    check("超时耗时在下限之后", elapsed >= 0.04, elapsed)
    check("超时耗时在合理上限内", elapsed < 1.5, elapsed)
    check("超时原因代码 = auto_timeout",
          req.reason_code == A.REASON_AUTO_TIMEOUT, req.reason_code)
    check("超时未填写自由文本（reason 为空串）", req.reason == "", repr(req.reason))
    check("定时器已解除", req.timer_armed is False)


def test_cancel_wakes():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "run_shell", "high", {"cmd": "rm -rf build"})
        waiter = asyncio.create_task(coord.wait(req.request_id))
        await asyncio.sleep(0.01)
        coord.cancel(req.request_id, "用户中止")
        return await asyncio.wait_for(waiter, 1.0)

    result = asyncio.run(scenario())
    check("取消终态 = cancelled", result.state == A.CANCELLED, result.state)
    check("取消原因原样保留", result.reason == "用户中止", result.reason)
    check("取消原因代码 = operator_cancelled",
          result.reason_code == A.REASON_OPERATOR_CANCELLED, result.reason_code)


def test_wait_task_cancel_keeps_request_alive():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "write_file", "medium", {"path": "a.txt"})
        first = asyncio.create_task(coord.wait(req.request_id))
        await asyncio.sleep(0.01)
        first.cancel()
        cancelled_raised = False
        try:
            await first
        except asyncio.CancelledError:
            cancelled_raised = True
        still_pending = req.pending
        second = asyncio.create_task(coord.wait(req.request_id))
        await asyncio.sleep(0.01)
        coord.resolve(req.request_id, "approve", "second waiter")
        result = await asyncio.wait_for(second, 1.0)
        return cancelled_raised, still_pending, result

    cancelled_raised, still_pending, result = asyncio.run(scenario())
    check("等待方自身被取消 → 抛 CancelledError", cancelled_raised is True)
    check("等待方取消不改变请求状态（仍 pending）", still_pending is True)
    check("后续等待者仍可被批准唤醒", result.state == A.APPROVED, result.state)


# ══════════════════════════════════════════════════════════════════
# 3. 重复 resolve 行为
# ══════════════════════════════════════════════════════════════════

def test_duplicate_resolve():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "chmod", "high", {"mode": "600"})
        first = coord.resolve(req.request_id, "approve", "第一次原因")
        reason_after_first = first.reason
        resolved_after_first = first.resolved_at
        second = coord.resolve(req.request_id, "approve", "第二次原因")
        same_object = second is req
        reason_kept = req.reason == reason_after_first
        time_kept = req.resolved_at == resolved_after_first
        conflict = None
        try:
            coord.resolve(req.request_id, "deny", "想反悔")
        except A.ApprovalConflictError as exc:
            conflict = str(exc)
        state_after_conflict = req.state
        # 超时后批准也必须冲突
        expired = coord.request("s1", "transfer_money", "critical", timeout=0.02)
        await asyncio.sleep(0.05)
        await coord.wait(expired.request_id)
        timeout_conflict = None
        try:
            coord.resolve(expired.request_id, "approve", "补批")
        except A.ApprovalConflictError as exc:
            timeout_conflict = str(exc)
        return (same_object, reason_kept, time_kept, conflict, state_after_conflict,
                expired, timeout_conflict)

    (same_object, reason_kept, time_kept, conflict, state_after_conflict,
     expired, timeout_conflict) = asyncio.run(scenario())
    check("重复同决策返回同一记录（幂等）", same_object is True)
    check("重复同决策不覆盖第一次原因", reason_kept is True)
    check("重复同决策不改 resolved_at", time_kept is True)
    check("冲突决策抛 ApprovalConflictError", conflict is not None, conflict)
    check("冲突被拒绝后终态保持 approved", state_after_conflict == A.APPROVED, state_after_conflict)
    check("超时后批准同样判冲突", timeout_conflict is not None, timeout_conflict)
    check("超时请求保持 timeout 终态", expired.state == A.TIMEOUT, expired.state)


# ══════════════════════════════════════════════════════════════════
# 4. 并发多请求互不干扰
# ══════════════════════════════════════════════════════════════════

def test_concurrent_requests_isolated():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        a = coord.request("s1", "write_file", "medium", {"path": "a"})
        b = coord.request("s1", "run_shell", "high", {"cmd": "ls"})
        c = coord.request("s2", "http_post", "high", {"url": "https://x"})
        wa = asyncio.create_task(coord.wait(a.request_id))
        wb = asyncio.create_task(coord.wait(b.request_id))
        wc = asyncio.create_task(coord.wait(c.request_id))
        await asyncio.sleep(0.01)

        coord.resolve(a.request_id, "approve", "same-session-a")
        await asyncio.sleep(0.01)
        a_done = wa.done()
        b_untouched = not wb.done() and b.pending
        c_untouched = not wc.done() and c.pending

        coord.resolve(c.request_id, "deny", "cross-session-c")
        await asyncio.sleep(0.01)
        c_done = wc.done()
        b_still_untouched = not wb.done() and b.pending

        coord.resolve(b.request_id, "deny", "same-session-b")
        ra, rb, rc = await asyncio.gather(wa, wb, wc)
        pending_left = coord.pending_requests()
        return (a_done, b_untouched, c_untouched, c_done, b_still_untouched,
                ra, rb, rc, pending_left)

    (a_done, b_untouched, c_untouched, c_done, b_still_untouched,
     ra, rb, rc, pending_left) = asyncio.run(scenario())
    check("同会话：批准 a 后 a 的等待方完成", a_done is True)
    check("同会话：批准 a 不影响 b", b_untouched is True)
    check("同会话：批准 a 不影响跨会话 c", c_untouched is True)
    check("跨会话：处理 c 后 c 的等待方完成", c_done is True)
    check("跨会话：处理 c 不影响 s1 的 b", b_still_untouched is True)
    check("三个请求终态各自正确",
          (ra.state, rb.state, rc.state) == (A.APPROVED, A.DENIED, A.DENIED),
          (ra.state, rb.state, rc.state))
    check("全部裁决后无遗留 pending", pending_left == [], pending_left)


def test_instances_are_isolated():
    async def scenario():
        one = A.ApprovalCoordinator(default_timeout=5.0)
        two = A.ApprovalCoordinator(default_timeout=5.0)
        r1 = one.request("s1", "chmod", "high", request_id="same-id")
        r2 = two.request("s1", "chmod", "high", request_id="same-id")
        one.resolve("same-id", "approve", "instance-one")
        return r1, r2, one.stats(), two.stats()

    r1, r2, stats_one, stats_two = asyncio.run(scenario())
    check("两个实例可持有同名请求（无全局单例）", r1 is not r2)
    check("实例一批准后实例二请求仍 pending", r2.state == A.PENDING, r2.state)
    check("实例统计互不影响",
          (stats_one["approved"], stats_two["pending"]) == (1, 1),
          (stats_one, stats_two))


# ══════════════════════════════════════════════════════════════════
# 5. 记录查询 + 结构化摘要
# ══════════════════════════════════════════════════════════════════

def test_records_by_session():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        s1a = coord.request("s1", "t1", "high", {"k": 1})
        s1b = coord.request("s1", "t2", "high", {"k": 2})
        s2a = coord.request("s2", "t1", "high", {"k": 3})
        coord.resolve(s1a.request_id, "approve", "ok")
        s1_records = coord.records(session_id="s1")
        s2_records = coord.records(session_id="s2")
        approved_s1 = coord.records(session_id="s1", state=A.APPROVED)
        pending_s1 = coord.pending_requests("s1")
        limited = coord.records(session_id="s1", limit=1)
        return (s1a, s1b, s2a, s1_records, s2_records, approved_s1,
                pending_s1, limited)

    (s1a, s1b, s2a, s1_records, s2_records, approved_s1,
     pending_s1, limited) = asyncio.run(scenario())
    check("按会话查询数量正确（s1=2）", len(s1_records) == 2, len(s1_records))
    check("按会话查询不串会话（s2=1 且是自身）",
          len(s2_records) == 1 and s2_records[0] is s2a)
    check("按会话 + 终态组合筛选正确",
          len(approved_s1) == 1 and approved_s1[0] is s1a)
    check("pending_requests 只返回挂起项",
          len(pending_s1) == 1 and pending_s1[0] is s1b)
    check("limit 取最近 N 条", len(limited) == 1 and limited[0] is s1b)
    check("审计快照含结构化摘要", s1a.to_dict()["summary"] == {"k": 1})
    check("审计快照不含运行时句柄",
          "_future" not in s1a.to_dict() and "_timer" not in s1a.to_dict())


def test_summary_is_copied():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        source = {"path": "/tmp/y", "nested": {"flag": True}}
        req = coord.request("s1", "delete_file", "high", source)
        source["path"] = "/etc/passwd"
        return req

    req = asyncio.run(scenario())
    check("注册时对 summary 做浅拷贝",
          req.summary["path"] == "/tmp/y", req.summary)
    check("嵌套结构原样保留", req.summary["nested"] == {"flag": True})


# ══════════════════════════════════════════════════════════════════
# 6. 不变量：pending 必有未到期超时时刻（含反例）
# ══════════════════════════════════════════════════════════════════

def test_invariant():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        r1 = coord.request("s1", "t1", "high")
        r2 = coord.request("s1", "t2", "high", timeout=1.0)
        healthy = coord.invariant_violations()
        futures = [(r.request_id, r.expires_at is not None, r.remaining() > 0,
                    r.timer_armed) for r in (r1, r2)]

        r1.expires_at = None
        broken = coord.invariant_violations()
        raised = False
        try:
            coord.assert_invariants()
        except A.ApprovalInvariantError:
            raised = True

        r1.expires_at = time.time() + 5.0
        r2._timer.cancel()
        r2._timer = None
        no_timer = coord.invariant_violations()
        r2._timer = None
        coord.cancel(r1.request_id, "cleanup")
        coord.cancel(r2.request_id, "cleanup")
        after_terminal = coord.invariant_violations()
        return healthy, futures, broken, raised, no_timer, after_terminal

    healthy, futures, broken, raised, no_timer, after_terminal = asyncio.run(scenario())
    check("正常情况下不变量无违规", healthy == [], healthy)
    check("pending 请求都有未来超时时刻",
          all(has and future and armed for _, has, future, armed in futures), futures)
    check("反例：expires_at=None 被判违规",
          any("缺少超时时刻" in v for v in broken), broken)
    check("反例：assert_invariants 抛 ApprovalInvariantError", raised is True)
    check("反例：缺少定时器被判违规",
          any("没有生效的超时定时器" in v for v in no_timer), no_timer)
    check("终态请求不参与不变量校验", after_terminal == [], after_terminal)


# ══════════════════════════════════════════════════════════════════
# 7. 边界校验 + 关闭语义
# ══════════════════════════════════════════════════════════════════

def test_invariant_short_timeout_expiry_detected():
    """短超时必须真能触发「已过期仍 pending」检查（旧版固定 50ms 宽限是永假）。"""

    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "t", "high", timeout=0.02)
        # 人为让定时器失效：既不自动转终态，也不掩盖「过期仍 pending」。
        req._timer.cancel()
        req._timer = None
        await asyncio.sleep(0.06)
        return req, coord.invariant_violations()

    req, violations = asyncio.run(scenario())
    check("短超时宽限按 10% 相对化（20ms → 2ms）",
          abs(A.grace_for(0.02) - 0.002) < 1e-9, A.grace_for(0.02))
    check("长超时宽限封顶 0.05s", abs(A.grace_for(5.0) - 0.05) < 1e-9,
          A.grace_for(5.0))
    check("极小超时宽限有 1ms 下界（1ms → 1ms，不留 0.1ms）",
          A.grace_for(0.001) == 0.001, A.grace_for(0.001))
    check("低于 1ms 的超时同样取下界", A.grace_for(0.0005) == 0.001,
          A.grace_for(0.0005))
    check("定时器失效后请求仍是 pending（用于验证检查本身）",
          req.state == A.PENDING, req.state)
    check("短超时过期仍 pending 被不变量报出",
          any("超时时刻已过" in v for v in violations), violations)


def test_approval_reason_line_contract():
    """原因栏：无 reason_code 不拼行；缺词条/未知代码 → 代码字面量 + 告警一次。

    替换的是**真实模块属性** ``i18n.t`` / ``i18n._note``：``approval_reason_line``
    在函数内 ``from ..i18n import t, _note``，调用时解析属性，所以这里替换
    之后走的就是生产代码那条路径，不是另写一份假实现。
    """

    from xlly_harness import i18n
    import re

    old_t, old_note = i18n.t, i18n._note
    notes = []
    try:
        i18n._note = lambda msg, tag="": notes.append((str(msg), str(tag)))
        i18n.t = lambda key, **kw: {
            "approval.reason.operator_denied": "已拒绝",
        }.get(key, key)

        check("普通提问（无 reason_code）不拼原因行",
              A.approval_reason_line({"question": "要不要继续？"}) == "",
              A.approval_reason_line({"question": "要不要继续？"}))
        check("data 为空也不抛异常且返回空串",
              A.approval_reason_line({}) == "", A.approval_reason_line({}))
        check("有词条：翻译在前，原话追加在后",
              A.approval_reason_line({"reason_code": "operator_denied",
                                      "reason": "路径越界"}) == "已拒绝：路径越界",
              A.approval_reason_line({"reason_code": "operator_denied",
                                      "reason": "路径越界"}))
        got_ok = A.approval_reason_line({"reason_code": "operator_denied",
                                         "reason": "路径越界"})
        check("词条存在：含中文原因，且不含 ^[a-z][a-z0-9_]*： 形态的机器码前缀",
              "已拒绝" in got_ok
              and re.match(r"^[a-z][a-z0-9_]*：", got_ok) is None, got_ok)
        check("reason 为空串时只显翻译",
              A.approval_reason_line({"reason_code": "operator_denied"})
              == "已拒绝",
              A.approval_reason_line({"reason_code": "operator_denied"}))

        notes.clear()
        got_missing = A.approval_reason_line(
            {"reason_code": "auto_timeout", "reason": "无人审批"})
        check("词条缺失：以 REASON_MISSING_MARK 显式标记降级（不是把代码当译文）",
              got_missing == A.REASON_MISSING_MARK + " auto_timeout：无人审批",
              got_missing)
        check("词条缺失：降级串仍含代码与可读原话",
              "auto_timeout" in got_missing and "无人审批" in got_missing,
              got_missing)
        check("词条缺失：告警恰好一次且点名缺失的 key",
              len(notes) == 1 and "approval.reason.auto_timeout" in notes[0][0],
              notes)

        notes.clear()
        got_unknown = A.approval_reason_line({"reason_code": "not_a_code"})
        check("未知代码：同样走带标记的降级分支而不是抛异常",
              got_unknown.startswith(A.REASON_MISSING_MARK + " "), got_unknown)
        check("未知代码：告警恰好一次且点名缺失的 key",
              len(notes) == 1 and "approval.reason.not_a_code" in notes[0][0],
              notes)
    finally:
        i18n.t, i18n._note = old_t, old_note
    check("替换的 i18n 钩子已还原",
          i18n.t is old_t and i18n._note is old_note)


def test_ask_card_reason_row_fits():
    """[六轮·方向反转] 行数不够时先折问题正文；按钮行与原因行都必须保留。

    旧断言是「原因被折叠、不挤按钮」，方向相反，已整条删除。现在每个接线
    （``XLLY_TUI_BIND_GEOM=1`` Dialog / ``=0`` legacy）都断言三条：
      (a) 按钮行仍在 ``rows`` 内；
      (b) 渲染结果里能查到原因行的**翻译**（不是代码字面量）；
      (c) 问题正文确实被折了（尾部标记消失、折叠提示出现）。

    ``i18n.t`` 被替换为桩：``approval.reason.*`` 的十语种词条按规约属收口项，
    当前**未写入** ``i18n_data/``；这里测的是「翻译一旦存在就能被渲染出来」
    的机制，与 ``test_approval_reason_line_contract`` 同法，不伪造译文入库。
    """

    from xlly_harness import i18n
    from xlly_harness.cli import tui_render_bind as B

    old_t, old_note = i18n.t, i18n._note
    cases = []
    try:
        i18n._note = lambda msg, tag="": None
        i18n.t = lambda key, **kw: {
            "approval.reason.operator_denied": "已拒绝",
        }.get(key, key)

        labels = ["批准", "拒绝"]
        head = "开头标记：允许执行 write_file 写入 /tmp/x 吗？"
        tail = "结尾标记：这一行在折叠后必须消失。"
        long_q = head + "很长的正文。" * 100 + tail
        payload = {"reason_code": "operator_denied", "reason": "路径越界"}
        body = A.approval_panel_body(long_q, payload)

        for geom in ("1", "0"):
            old = os.environ.get(B.GEOM_ENV)
            os.environ[B.GEOM_ENV] = geom
            try:
                cases.append((geom, B.ask_card(body, labels, 0, 60,
                                               max_lines=6)))
            finally:
                if old is None:
                    os.environ.pop(B.GEOM_ENV, None)
                else:
                    os.environ[B.GEOM_ENV] = old
    finally:
        i18n.t, i18n._note = old_t, old_note

    for geom, (rows, _spans, btn_idx) in cases:
        tag = "geom=%s" % geom
        joined = "\n".join(rows)
        check("%s：(a) 按钮行仍在 rows 内且是按钮文案" % tag,
              btn_idx is not None and 0 <= btn_idx < len(rows)
              and "批" in rows[btn_idx], (btn_idx, len(rows)))
        check("%s：(b) 渲染结果里能查到原因行的翻译「已拒绝」" % tag,
              "已拒绝" in joined, rows)
        check("%s：(c) 问题正文确实被折了（尾部标记消失 + 折叠提示出现）" % tag,
              tail not in joined and "折叠" in joined, rows)


def test_ask_payload_carries_reason_code():
    """上游透传：``ask_raw`` 发出的 payload 带原因字段，``routes_mode`` 转发进事件字典。

    端到端止于「服务端事件字典」这一层，不是不想做到底：真正把 payload 收进
    ``st.ask`` 的是 ``cli/tui_composer.py:402-404`` 的**白名单重建**，那里只保留
    question/options/sel/ask_id/allow_input，``reason_code`` 会在这一跳被丢掉。
    该文件不属本线可改范围，故按授权只补到「服务端转发后的事件字典含这两个
    字段」，不伪造一条本不存在的 TUI 链路。
    """

    from xlly_harness.tools import ask_tools as T
    from xlly_harness.server import routes_mode as R

    seen = []
    old_hook = (T.HOOK.get("fn"), T.HOOK.get("turn_id"), T.HOOK.get("owner"))

    def _hook(kind, payload):
        seen.append((kind, dict(payload)))
        # 同步作答：ask_raw 先登记再发事件（ask_tools.py:357-360），所以
        # 回调里提交能被找到，等待不会被 15s 的日志切片拖住。
        T.submit_answer("批准", ask_id=payload.get("ask_id"))

    try:
        T.set_hook(_hook)
        state, ans = T.ask_raw("允许执行吗？", reason_code="operator_denied",
                               reason="路径越界")
        state2, ans2 = T.ask_raw("普通提问")
    finally:
        T.set_hook(*old_hook)

    check("显式传原因时提问仍正常闭环（ok/批准）",
          state == "ok" and ans == "批准", (state, ans))
    check("缺省调用同样闭环（对照）",
          state2 == "ok" and ans2 == "批准", (state2, ans2))
    check("ask_raw payload 带调用方传入的 reason_code",
          seen[0][1].get("reason_code") == "operator_denied", seen[0][1])
    check("ask_raw payload 带调用方传入的 reason 原话",
          seen[0][1].get("reason") == "路径越界", seen[0][1])
    check("缺省调用不自造原因码（两字段都是空串）",
          seen[1][1].get("reason_code") == ""
          and seen[1][1].get("reason") == "", seen[1][1])

    jid = "approval-test-%d" % os.getpid()
    with R._LOCK:
        R._JOBS[jid] = {"jid": jid, "events": []}
    try:
        R._ev(jid, "ask_user", "允许执行吗？", turn_id="t1",
              **R._ask_event_fields(seen[0][1]))
        ev = dict(R._JOBS[jid]["events"][-1])
    finally:
        with R._LOCK:
            R._JOBS.pop(jid, None)

    check("routes_mode 转发后的事件字典含 reason_code",
          ev.get("reason_code") == "operator_denied", ev)
    check("routes_mode 转发后的事件字典含 reason 原话",
          ev.get("reason") == "路径越界", ev)
    check("透传不挤掉旧字段：ask_id 仍在事件字典里",
          ev.get("ask_id") == seen[0][1].get("ask_id"), ev)


def test_ask_full_chain_fills_st_ask():
    """全链路：真 payload 经 routes_mode 转发后，tui_composer 的 st.ask 不丢字段。

    链路四段都是真代码，只有两端的状态壳是桩：
      ``ask_tools.ask_raw``（真，桩 hook 捕获 payload 并同步作答）
      → ``routes_mode._ask_event_fields`` / ``_ev``（真，写入临时 ``_JOBS``）
      → JSON 往返（模拟 SSE 传输的序列化边界）
      → ``ComposerMixin._open_ask``（真，桩 app/st 提供面板状态）

    结构性断言：**payload 的键集必须被 st.ask 包含**，缺哪个点名哪个 ——
    这是防止「下一个新字段又在同一行被白名单丢掉」的守门断言，不是对
    当前字段的一次性检查。

    ``_ask``（tui_composer.py:396-399）不参与渲染：它只在占用判定、
    ask_id 去重与按回合清理时被读（361 / 366 / 448 / 454）；渲染与命中
    测试都走 ``st.ask``（tui_panelview.py:253、tui_hit.py:283）。因此它
    不纳入键集断言，也不需要携带展示字段。

    **交接说明（收口必读）**：``approval.reason.*`` 词条（5 键 × 10 语种）
    当前尚未落盘，本用例的「常态分支」是用桩 ``t`` 注入翻译，**不是**真实
    资源命中；若只跑现状，绿的是「退化分支」。收口写入词条后必须用**真实**
    ``i18n.t`` 复跑本用例并贴输出，否则「验收通过」只覆盖了降级路径。
    """

    import json
    from types import SimpleNamespace

    from xlly_harness import i18n
    from xlly_harness.cli import tui_composer as C
    from xlly_harness.tools import ask_tools as T
    from xlly_harness.server import routes_mode as R

    seen = []
    old_hook = (T.HOOK.get("fn"), T.HOOK.get("turn_id"), T.HOOK.get("owner"))

    def _hook(kind, payload):
        seen.append(dict(payload))
        T.submit_answer("批准", ask_id=payload.get("ask_id"))

    try:
        T.set_hook(_hook)
        T.ask_raw("允许执行 write_file 写入 /tmp/x 吗？", options="批准|拒绝",
                  reason_code="operator_denied", reason="路径越界")
    finally:
        T.set_hook(*old_hook)
    payload = seen[0]

    jid = "approval-chain-%d" % os.getpid()
    with R._LOCK:
        R._JOBS[jid] = {"jid": jid, "events": []}
    try:
        R._ev(jid, "ask_user", payload.get("question") or "",
              turn_id="t-chain", **R._ask_event_fields(payload))
        # 过一遍 JSON：SSE 到达前端时是序列化后的字典，不是同一个对象。
        ev = json.loads(json.dumps(R._JOBS[jid]["events"][-1]))
    finally:
        with R._LOCK:
            R._JOBS.pop(jid, None)

    st = SimpleNamespace(ask=None, plan_pending=None, dialog=None,
                         composer="", cur=0)
    app = SimpleNamespace(st=st, _ask=None, _ask_queue=[], turn_id="",
                          _ask_input=False, dirty=False)
    C.ComposerMixin._open_ask(app, ev)

    old_note = i18n._note
    old_t = i18n.t
    try:
        # ── 情形一：词条缺失（当前真实状态）──────────────────────────
        # 只免掉缺词条告警写日志，保留真实 ``t()`` 路径：缺 key 时 t 原样
        # 返回 key，原因行必须落成带 REASON_MISSING_MARK 的降级串。
        i18n._note = lambda msg, tag="": None
        line_missing = A.approval_reason_line(st.ask)

        # ── 情形二：词条存在（收口落盘后的常态）──────────────────────
        # 用桩 ``t`` 模拟 approval.reason.operator_denied 已落盘，验证常态
        # 分支给出的是译文而不是机器码。
        def _t_stub(key, *a, **kw):
            if key == "approval.reason.operator_denied":
                return "已拒绝"
            return old_t(key, *a, **kw)

        i18n.t = _t_stub
        line_ok = A.approval_reason_line(st.ask)
    finally:
        i18n._note = old_note
        i18n.t = old_t

    missing = sorted(set(payload) - set(st.ask))
    check("全链路：payload 键集被 st.ask 包含（缺失键逐个点名）",
          not missing, missing)
    check("全链路：st.ask 可读到 reason_code",
          st.ask.get("reason_code") == "operator_denied",
          st.ask.get("reason_code"))
    check("全链路：st.ask 可读到 reason 原话",
          st.ask.get("reason") == "路径越界", st.ask.get("reason"))
    # 两分支分别断言：缺词条是「有信号的降级」，不是「无声的合格」。
    check("全链路·词条存在：含中文原因，且不含 ^[a-z][a-z0-9_]*： 形态的机器码前缀",
          "已拒绝" in line_ok
          and re.match(r"^[a-z][a-z0-9_]*：", line_ok) is None, line_ok)
    check("全链路·词条缺失：以 REASON_MISSING_MARK 显式标记降级",
          line_missing.startswith(A.REASON_MISSING_MARK + " "), line_missing)
    check("全链路·词条缺失：降级串仍含代码与可读原话",
          "operator_denied" in line_missing and "路径越界" in line_missing,
          line_missing)


def test_one_millisecond_timeout_boundary():
    """1ms 超时：t=1.5ms 不报过期、t=2.5ms 必须报 —— 证明 1ms 下界是有意的。

    1ms 请求照常受理（不拒绝），``grace_for(0.001) == 0.001``，于是判定线
    落在 ``created_at + 2ms``：1.5ms 时还没越过（不变量必须为空），2.5ms 时
    已越过（必须报「超时时刻已过」）。若 1.5ms 就非空，说明下界不够，应
    回退到「入口拒绝 timeout < 0.01」。

    用 ``invariant_violations(now=...)`` 注入墙钟而不是真的 sleep：真实
    计时在 1ms 量级会被调度抖动吞掉，断言就变成掷骰子。请求创建后**不**
    await，事件循环不推进，超时定时器保持武装但不触发，避免 ``timer_armed``
    违规污染 1.5ms 那一条断言。
    """

    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "rm_rf", "high", timeout=0.001)
        base = req.created_at
        at_15ms = coord.invariant_violations(now=base + 0.0015)
        at_25ms = coord.invariant_violations(now=base + 0.0025)
        armed = req.timer_armed
        state = req.state
        coord.cancel(req.request_id, "cleanup")
        return req, at_15ms, at_25ms, armed, state

    req, at_15ms, at_25ms, armed, state = asyncio.run(scenario())
    check("1ms 超时照常受理（不拒绝，请求处于 pending）",
          state == A.PENDING, state)
    check("1ms 请求的超时时刻 = 创建时间 + 1ms（容差取墙钟分辨率量级）",
          abs((req.expires_at - req.created_at) - 0.001) < 1e-6,
          req.expires_at - req.created_at)
    check("1ms 宽限确实取 1ms 下界（判定线在 created+2ms）",
          A.grace_for(req.timeout) == 0.001, A.grace_for(req.timeout))
    check("注入墙钟时定时器仍武装（1.5ms 断言不受 timer 违规污染）",
          armed is True, armed)
    check("t=1.5ms 未越过「过期+宽限」，不变量为空", at_15ms == [], at_15ms)
    check("t=2.5ms 越过「过期+宽限」，不变量报出",
          any("超时时刻已过" in v for v in at_25ms), at_25ms)


def test_reason_codes_are_stable_contract():
    """5 个代码随审批记录跨设备传输：锁死取值，禁止改名/删除。"""
    expected = {
        "operator_approved",
        "operator_denied",
        "operator_cancelled",
        "auto_timeout",
        "coordinator_closed",
    }
    check("REASON_CODES 精确匹配跨设备契约", set(A.REASON_CODES) == expected,
          sorted(A.REASON_CODES))
    check("REASON_CODES 无重复", len(A.REASON_CODES) == len(set(A.REASON_CODES)),
          A.REASON_CODES)
    keys = [A.reason_i18n_key(code) for code in A.REASON_CODES]
    check("每个代码映射唯一 i18n key（approval.reason.<code>）",
          keys == ["approval.reason." + code for code in A.REASON_CODES], keys)
    unknown_raises = False
    try:
        A.reason_i18n_key("not_a_code")
    except ValueError:
        unknown_raises = True
    check("未知代码映射 i18n key 直接报错", unknown_raises)


def test_input_validation():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        outcomes = {}

        def expect(name, exc_type, fn):
            try:
                fn()
            except exc_type:
                outcomes[name] = True
            except Exception as exc:  # noqa: BLE001
                outcomes[name] = "%s: %s" % (type(exc).__name__, exc)
            else:
                outcomes[name] = "no-exception"

        expect("unknown_get", A.ApprovalNotFound, lambda: coord.get("nope"))
        expect("unknown_resolve", A.ApprovalNotFound,
               lambda: coord.resolve("nope", "approve"))
        req = coord.request("s1", "t", "high")
        expect("bad_decision", ValueError,
               lambda: coord.resolve(req.request_id, "maybe", ""))
        expect("zero_timeout", ValueError,
               lambda: coord.request("s1", "t", "high", timeout=0))
        expect("negative_timeout", ValueError,
               lambda: coord.request("s1", "t", "high", timeout=-1))
        expect("nan_timeout", ValueError,
               lambda: coord.request("s1", "t", "high", timeout=float("nan")))
        expect("inf_timeout", ValueError,
               lambda: coord.request("s1", "t", "high", timeout=float("inf")))
        expect("empty_session", ValueError,
               lambda: coord.request("", "t", "high"))
        expect("empty_tool", ValueError,
               lambda: coord.request("s1", "  ", "high"))
        expect("bad_summary", TypeError,
               lambda: coord.request("s1", "t", "high", summary="not-a-mapping"))
        expect("duplicate_id", ValueError,
               lambda: coord.request("s1", "t", "high", request_id=req.request_id))
        coord.cancel(req.request_id, "done")
        return outcomes

    outcomes = asyncio.run(scenario())
    for name in ("unknown_get", "unknown_resolve", "bad_decision", "zero_timeout",
                 "negative_timeout", "nan_timeout", "inf_timeout", "empty_session",
                 "empty_tool", "bad_summary", "duplicate_id"):
        check("边界校验 %s 抛出预期异常" % name, outcomes.get(name) is True,
              outcomes.get(name))


def test_aclose_cancels_pending():
    async def scenario():
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "t", "high")
        waiter = asyncio.create_task(coord.wait(req.request_id))
        await asyncio.sleep(0.01)
        coord.aclose("shutdown")
        result = await asyncio.wait_for(waiter, 1.0)
        again_ok = True
        try:
            coord.aclose()
        except Exception:  # noqa: BLE001
            again_ok = False
        rejected = False
        try:
            coord.request("s1", "t", "high")
        except RuntimeError:
            rejected = True
        return result, again_ok, rejected, coord.closed

    result, again_ok, rejected, closed = asyncio.run(scenario())
    check("关闭后 pending 落 cancelled", result.state == A.CANCELLED, result.state)
    check("关闭原因写入记录", result.reason == "shutdown", result.reason)
    check("关闭原因代码 = coordinator_closed",
          result.reason_code == A.REASON_COORDINATOR_CLOSED, result.reason_code)
    check("aclose 重复调用安全", again_ok is True)
    check("关闭后拒绝新请求", rejected is True)
    check("closed 标记为真", closed is True)


def test_wait_on_terminal_returns_immediately():
    async def scenario():
        loop = asyncio.get_running_loop()
        coord = A.ApprovalCoordinator(default_timeout=5.0)
        req = coord.request("s1", "t", "high")
        coord.resolve(req.request_id, "approve", "已批")
        started = loop.time()
        result = await coord.wait(req.request_id)
        return result, req, loop.time() - started

    result, req, latency = asyncio.run(scenario())
    check("终态请求 wait 立即返回", result is req and latency < 0.05, latency)


# ══════════════════════════════════════════════════════════════════

TESTS = (
    test_pending_does_not_block_loop,
    test_approve_wakes_and_default_reason,
    test_deny_wakes_with_reason,
    test_timeout_wakes,
    test_cancel_wakes,
    test_wait_task_cancel_keeps_request_alive,
    test_duplicate_resolve,
    test_concurrent_requests_isolated,
    test_instances_are_isolated,
    test_records_by_session,
    test_summary_is_copied,
    test_invariant,
    test_invariant_short_timeout_expiry_detected,
    test_approval_reason_line_contract,
    test_ask_card_reason_row_fits,
    test_ask_payload_carries_reason_code,
    test_ask_full_chain_fills_st_ask,
    test_one_millisecond_timeout_boundary,
    test_reason_codes_are_stable_contract,
    test_input_validation,
    test_aclose_cancels_pending,
    test_wait_on_terminal_returns_immediately,
)


def main():
    for test in TESTS:
        print("\n── %s ──" % test.__name__)
        try:
            test()
        except Exception:  # noqa: BLE001 - 单个用例崩溃不阻断其余用例
            traceback.print_exc()
            FAILS.append(test.__name__ + ":crash")
    print("\n" + "=" * 60)
    if FAILS:
        print("FAILED %d 项：" % len(FAILS))
        for name in FAILS:
            print("  - " + name)
        return 1
    print("ALL PASS（%d 组）" % len(TESTS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
