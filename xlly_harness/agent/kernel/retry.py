"""重试闸门：同一个工具连续失败到阈值后，不再原样重试。

[2026-10-04 修] 原实现有三个问题，合起来让它永远不会生效、而且一旦生效就会崩：

1. `note_fail()` 全仓只有定义、**零个调用点**（grep 实证），所以
   `should_switch()` 恒为 False，包在 execute_tools 外面的闸门从不触发。
2. 触发时它 `return "一段字符串"`，而 `execute_tools` 的契约是返回
   `(call_id, name, args, result)` 四元组列表（见 agent/parallel_tools.py:174-202）。
   loop.py:920/930 直接 `for tc_id, name, args, result in results` 解包，
   拿到字符串会 ValueError。也就是说：**这个闸门一旦真的触发，就会把主循环炸掉。**
3. 计数没有成功清零、也没有按回合重置 —— 一个工具昨天失败两次，今天会被
   永久拉黑。

修法：
- 新增 `record(name, ok)`：失败 +1，成功清零。由 loop.py 在工具结果分类处调用。
- `wrapped` 保持四元组契约：只短路「已拉黑」的调用，其余照常执行，
  并把提示语作为**工具结果**回给模型（这才是原本想达到的效果）。
- `reset()` 由 loop.py 在每轮 run_agent 开头调用，闸门只在单轮内生效。
"""
import sys

from ...quiet import note as _qnote

_state = {"fail": {}}
_patched = False

# 连续失败几次后拉黑
THRESHOLD = 2


def note_fail(name):
    _state["fail"][name] = _state["fail"].get(name, 0) + 1
    return _state["fail"][name]


def note_ok(name):
    """成功即清零：闸门关心的是「连续」失败。"""
    _state["fail"].pop(name, None)


def record(name, ok):
    """给调用方用的统一入口。"""
    if ok:
        note_ok(name)
    else:
        note_fail(name)
    return _state["fail"].get(name, 0)


def reset():
    _state["fail"] = {}


def should_switch(name):
    return _state["fail"].get(name, 0) >= THRESHOLD


def fail_count(name):
    return _state["fail"].get(name, 0)


def _tool_name(tc):
    if not isinstance(tc, dict):
        return None
    fn = tc.get("function") or {}
    return fn.get("name") if isinstance(fn, dict) else None


def _short_circuit_reply(name):
    n = fail_count(name)
    return (
        f"[内核·重试闸门] 工具 {name} 在本轮已连续失败 {n} 次，这次不再执行。\n"
        f"请换一种做法（换工具 / 换参数 / 换思路），或者把情况和你的判断告诉用户；"
        f"不要原样重试同一个调用。"
    )


def patch():
    global _patched
    if _patched:
        return
    try:
        from .. import loop
        orig = getattr(loop, "execute_tools", None)
        if not orig:
            return

        def wrapped(tool_calls, *a, **kw):
            # 契约：返回 (call_id, name, args, result) 四元组列表，顺序与入参一致。
            if not isinstance(tool_calls, list) or not tool_calls:
                return orig(tool_calls, *a, **kw)

            keep, blocked = [], []
            for tc in tool_calls:
                name = _tool_name(tc)
                if name and should_switch(name):
                    blocked.append(tc)
                else:
                    keep.append(tc)

            if not blocked:
                return orig(tool_calls, *a, **kw)

            results = list(orig(keep, *a, **kw)) if keep else []
            for tc in blocked:
                name = _tool_name(tc)
                results.append((tc.get("id", ""), name, {},
                                _short_circuit_reply(name)))

            # 与 execute_tools 一样按输入顺序归位
            by_id = {r[0]: r for r in results}
            return [by_id[tc.get("id")] for tc in tool_calls
                    if tc.get("id") in by_id]

        loop.execute_tools = wrapped
        _patched = True
    except Exception:
        _qnote(sys.exc_info()[1], "agent/kernel/retry:patch")
