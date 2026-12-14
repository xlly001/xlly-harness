# -*- coding: utf-8 -*-
"""架构层测试用的假件（离线，不真调模型）。

为什么单独一份：各架构的用例都要"注入假 runner / 假 loop"，各自抄一遍
会出现四套略有差异的桩，桩之间的差异会掩盖被测代码的差异。
"""


class FakeLoop:
    """agent/loop.run_agent 的假替身。

    outputs: 字符串 / 字符串列表（按调用次序）/ 可调用 (task, history, hook, max_steps)
    """

    def __init__(self, outputs="完成", emit_hook=True):
        self.outputs = outputs
        self.emit_hook = emit_hook
        self.calls = []

    def __call__(self, user_input, history=None, hook=None, max_steps=None):
        rec = {"task": user_input, "history": history,
               "history_id": id(history), "history_len": len(history or []),
               "max_steps": max_steps}
        self.calls.append(rec)
        if self.emit_hook and hook:
            try:
                hook("step", {"text": "假 loop 第 1 步"})
            except Exception:
                pass
        if callable(self.outputs):
            return self.outputs(user_input, history, hook, max_steps)
        if isinstance(self.outputs, (list, tuple)):
            i = min(len(self.calls) - 1, len(self.outputs) - 1)
            return self.outputs[i]
        return self.outputs


class FakeRunner:
    """orchestrator.run_one 的假替身。

    replies: dict（子串 -> 回答）或可调用 (spec) -> str
    usage:   每次调用注入的用量 (prompt, completion)；source 默认 mock
    """

    def __init__(self, replies=None, usage=(800, 200), source="mock",
                 default="(假 runner 无匹配)"):
        self.replies = replies or {}
        self.usage = usage
        self.source = source
        self.default = default
        self.calls = []
        self.sink_total = 0

    def __call__(self, spec):
        task = str(spec.get("task") or "")
        role = str(spec.get("role") or "")
        self.calls.append({"role": role, "task": task,
                           "system_prompt": spec.get("system_prompt") or ""})
        sink = spec.get("_usage_sink")
        if isinstance(sink, dict) and self.usage:
            p, c = self.usage
            sink["prompt"] = int(sink.get("prompt") or 0) + int(p)
            sink["completion"] = int(sink.get("completion") or 0) + int(c)
            sink["total"] = int(sink.get("total") or 0) + int(p) + int(c)
            sink["calls"] = int(sink.get("calls") or 0) + 1
            sink["source"] = self.source
            self.sink_total += int(p) + int(c)
        if callable(self.replies):
            text = self.replies(spec)
        else:
            text = None
            for k, v in self.replies.items():
                if k in task:
                    text = v
                    break
            if text is None:
                text = self.default
        return spec.get("id", ""), str(text)

    def calls_for(self, role: str) -> list:
        return [c for c in self.calls if c["role"] == role]

    def tasks_for(self, role: str) -> list:
        return [c["task"] for c in self.calls_for(role)]


class RaisingRunner:
    """一被调用就炸：用于证明某个架构"不该调 runner"。"""

    def __init__(self):
        self.calls = 0

    def __call__(self, spec):
        self.calls += 1
        raise AssertionError("这个架构不该调用 runner：role=%s"
                             % (spec or {}).get("role"))


class Collect:
    """on_step 收集器。"""

    def __init__(self):
        self.events = []

    def __call__(self, kind, data=None):
        self.events.append((kind, data))
        return None

    def kinds(self) -> list:
        return [k for k, _ in self.events]