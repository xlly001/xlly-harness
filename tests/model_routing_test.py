# -*- coding: utf-8 -*-
"""按调用切模型：client / 主循环 / 子 agent / 架构层 四段的端到端与单元验证。

[2026-10-11 新增] 为什么要有这套测试：
  `llm/client` 早就支持 `spec["model"]`，但 `orchestrator` / `run_agent` /
  `stream_completion` 都没有模型入参 —— "按调用切便宜模型"这条路是断的。
  接通后又冒出两个坑，都用测试钉住：
    1. `loop._stream_with_hook` 被 `kernel/planner` 包成 `wrapped(history, hook)`
       （**不吃额外关键字参数**）-> 主循环那条路只能走**线程局部覆盖**；
    2. 注入的假 loop 往往没有 `model` 参数 -> 架构层不许硬传（会 TypeError），
       要先问 `supports_model()`，不传时**如实记 note**，不假装切过模型。

铁律（测试钉死）：**默认行为逐字节不变** —— 不给 model 时一律回落 `current_model()`。

运行：python tests/model_routing_test.py
"""
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import FakeLoop  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_model_routing_")

from xlly_harness import config  # noqa: E402
from xlly_harness.arch import ArchContext, run_arch  # noqa: E402
from xlly_harness.llm import client  # noqa: E402

FAILS = []
_ORIG_POST = client._post_json


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


class FakeResp:
    """伪造的 SSE 流（两行 + [DONE]），完全离线。"""

    def __iter__(self):
        yield b'data: {"choices":[{"delta":{"content":"\xe4\xbd\xa0\xe5\xa5\xbd"}}]}\n'
        yield (b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],'
               b'"usage":{"prompt_tokens":11,"completion_tokens":2,"total_tokens":13}}\n')
        yield b'data: [DONE]\n'


def capture_post(cap):
    """把底层 HTTP 换掉，抓取真正发出去的 body（这样能证明"到了线上"）。"""

    def _fake(url, body, api_key, stream=False, timeout=120, retries=2):
        cap["model"] = body.get("model")
        cap["body_keys"] = sorted(body)
        return FakeResp()

    client._post_json = _fake


def t1_resolve():
    print("\n[T1] resolve_model 优先级：显式 > 线程局部 > 当前模型")
    os.environ.pop("XLLY_CALL_MODEL", None)
    cur = client.current_model()
    check("都不给 -> 当前模型", client.resolve_model() == cur, client.resolve_model())
    check("空串/空白也当不给",
          client.resolve_model("") == cur and client.resolve_model("   ") == cur)
    check("显式优先", client.resolve_model("strong-y") == "strong-y")
    client.set_call_model("cheap-x")
    check("线程局部生效", client.resolve_model() == "cheap-x", client.resolve_model())
    check("显式仍优先于线程局部", client.resolve_model("strong-y") == "strong-y")
    check("get_call_model 可读回", client.get_call_model() == "cheap-x")
    client.set_call_model(None)
    check("清除后回落当前模型",
          client.get_call_model() == "" and client.resolve_model() == cur)
    try:
        client.set_call_model("x")
        raise RuntimeError("模拟异常")
    except RuntimeError:
        client.set_call_model(None)
    check("异常后也能复位", client.get_call_model() == "")


def t2_client_body():
    print("\n[T2] client 层：真正发出去的 body 里 model 是什么")
    cap = {}
    capture_post(cap)
    try:
        client.stream_completion([{"role": "user", "content": "hi"}],
                                 show=False, track=False, model="cheap-x")
        check("显式 model -> body['model']", cap.get("model") == "cheap-x", cap)
        cap.clear()
        client.set_call_model("cheap-tl")
        client.stream_completion([{"role": "user", "content": "hi"}],
                                 show=False, track=False)
        check("线程局部 -> body['model']", cap.get("model") == "cheap-tl", cap)
        client.set_call_model(None)
        cap.clear()
        client.stream_completion([{"role": "user", "content": "hi"}],
                                 show=False, track=False)
        check("都不给 -> 当前模型（默认行为不变）",
              cap.get("model") == client.current_model(), cap)
        cap.clear()
        client.stream_completion([{"role": "user", "content": "hi"}],
                                 show=False, track=False, model="cheap-x")
        check("显式覆盖线程局部", cap.get("model") == "cheap-x", cap)
    finally:
        client.set_call_model(None)
        client._post_json = _ORIG_POST


def t3_main_loop():
    print("\n[T3] 主循环全链（run_agent 被三层包装）：model 真的到了线上")
    cap = {}
    capture_post(cap)
    try:
        from xlly_harness.agent import loop as L
        mod = L.run_agent.__module__
        out = L.run_agent("打个招呼", [], model="cheap-x")
        check("run_agent 被包装过（*a/**kw 兼容）", mod != "xlly_harness.agent.loop", mod)
        check("带 model -> 线上 body 是 cheap-x", cap.get("model") == "cheap-x", cap)
        check("返回了内容（没被包装器吃掉）", isinstance(out, str) and bool(out.strip()),
              str(out)[:30])
        check("跑完线程局部已复位", client.get_call_model() == "", client.get_call_model())
        cap.clear()
        L.run_agent("打个招呼", [])
        check("不给 model -> 当前模型（默认行为不变）",
              cap.get("model") == client.current_model(), cap)
    finally:
        client.set_call_model(None)
        client._post_json = _ORIG_POST


def t4_subagent():
    print("\n[T4] 子 agent：orchestrator 读 task_spec['model'] 并透传")
    cap = {}
    capture_post(cap)
    try:
        from xlly_harness.agents import orchestrator as O
        _tid, text = O.run_one({"id": "t-probe", "task": "打个招呼",
                                "role": "general", "model": "cheap-x"})
        check("带 model 的子任务 -> 线上 body 是 cheap-x", cap.get("model") == "cheap-x",
              (cap.get("model"), str(text)[:40]))
        cap.clear()
        O.run_one({"id": "t-probe2", "task": "打个招呼", "role": "general"})
        check("不带的子任务 -> 当前模型",
              cap.get("model") == client.current_model(), cap)
    finally:
        client.set_call_model(None)
        client._post_json = _ORIG_POST


def t5_arch_layer():
    print("\n[T5] 架构层：ask 走 spec['model']；run_loop 只在被调方接受时才传")
    specs = []

    def full_spec_runner(spec):
        specs.append(dict(spec))
        sink = spec.get("_usage_sink")
        if isinstance(sink, dict):
            sink.update({"prompt": 10, "completion": 5, "total": 15, "calls": 1,
                         "source": "mock"})
        return spec.get("id", ""), "好"

    ctx = ArchContext(goal="x", history=[], runner=full_spec_runner, max_steps=3)
    ctx.ask("general", "任务", model="cheap-x")
    check("ask(model=) -> spec['model']", specs[-1].get("model") == "cheap-x", specs[-1])
    ctx.ask("general", "任务2")
    check("ask 不给 -> spec 里没有 model 键（不污染）",
          "model" not in specs[-1], sorted(specs[-1]))

    fake = FakeLoop("产出")
    ctx2 = ArchContext(goal="x", history=[], loop_runner=fake, max_steps=3)
    check("FakeLoop 不支持 model（判定正确）", ctx2.supports_model() is False)
    out = ctx2.run_loop("任务", model="cheap-x")
    check("对不支持的 loop 不硬传（不抛）", out == "产出")
    check("并且如实记了 note（不假装切过模型）",
          any("model-ignored" == r.get("what") for r in ctx2.records),
          [r.get("what") for r in ctx2.records])

    class ModelLoop:
        def __init__(self):
            self.calls = []

        def __call__(self, user_input, history=None, hook=None, max_steps=None,
                     model=None):
            self.calls.append({"task": user_input, "model": model})
            return "产出2"

    ml = ModelLoop()
    ctx3 = ArchContext(goal="x", history=[], loop_runner=ml, max_steps=3)
    check("自定义带 model 的 loop 判定为支持", ctx3.supports_model() is True)
    ctx3.run_loop("任务", model="cheap-x")
    check("支持时真的把 model 传下去", ml.calls[-1]["model"] == "cheap-x", ml.calls)
    ctx3.run_loop("任务2")
    check("不给 model 时不传（保持默认签名调用）",
          ml.calls[-1]["model"] is None, ml.calls[-1])

    real = ArchContext()
    check("默认 run_agent 判定为支持（**kw 兼容）", real.supports_model() is True)


def t6_cascade_cheap_rung():
    print("\n[T6] cascade 便宜档：配了才切，没配/不支持就如实标注")
    class ModelLoop:
        def __init__(self, out="产出内容" * 20):
            self.calls = []
            self.out = out

        def __call__(self, user_input, history=None, hook=None, max_steps=None,
                     model=None):
            self.calls.append({"model": model, "max_steps": max_steps})
            return self.out

    old = getattr(config, "ARCH_CHEAP_MODEL", "")
    flag = os.path.join(tempfile.mkdtemp(prefix="cascade-model-"), "ok.flag")
    with io.open(flag, "w", encoding="utf-8") as f:
        f.write("done")
    try:
        config.ARCH_CHEAP_MODEL = "cheap-x"
        ml = ModelLoop()
        ctx = ArchContext(goal="做点事", history=[], loop_runner=ml,
                          data={"verifiers": [{"kind": "file_exists", "path": flag}],
                                "cwd": os.path.dirname(flag)})
        res = run_arch("cascade", "做点事", ctx=ctx)
        ev = res["evidence"]
        check("便宜档真的带上了便宜模型", ml.calls[0]["model"] == "cheap-x", ml.calls)
        check("evidence.cheap_model 如实", ev.get("cheap_model") == "cheap-x", ev.get("cheap_model"))
        check("model_rungs_supported=True（配了且运行时支持）",
              ev.get("model_rungs_supported") is True, ev)
        check("只跑一档（便宜档就通过）", len(ml.calls) == 1, len(ml.calls))

        config.ARCH_CHEAP_MODEL = ""
        ml2 = ModelLoop()
        ctx2 = ArchContext(goal="做点事", history=[], loop_runner=ml2,
                           data={"verifiers": [{"kind": "file_exists", "path": flag}],
                                 "cwd": os.path.dirname(flag)})
        res2 = run_arch("cascade", "做点事", ctx=ctx2)
        check("没配便宜模型 -> 不带 model", ml2.calls[0]["model"] is None, ml2.calls)
        check("model_rungs_supported=False（不假装）",
              res2["evidence"].get("model_rungs_supported") is False, res2["evidence"])

        config.ARCH_CHEAP_MODEL = "cheap-x"
        fake = FakeLoop("产出" * 40)
        ctx3 = ArchContext(goal="做点事", history=[], loop_runner=fake,
                           data={"verifiers": [{"kind": "file_exists", "path": flag}],
                                 "cwd": os.path.dirname(flag)})
        res3 = run_arch("cascade", "做点事", ctx=ctx3)
        check("配了但运行时 loop 不支持 -> 仍标 False",
              res3["evidence"].get("model_rungs_supported") is False, res3["evidence"])
        check("并且跑了（不因模型不支持而失败）", res3["ok"] is True)
    finally:
        config.ARCH_CHEAP_MODEL = old
        client.set_call_model(None)
        client._post_json = _ORIG_POST


def t7_defaults_unchanged():
    print("\n[T7] 铁律：默认行为不变（不给 model = 原样）")
    import inspect
    sig = inspect.signature(client.stream_completion)
    check("stream_completion 的 model 默认是 None",
          sig.parameters["model"].default is None, sig)
    from xlly_harness.agent import loop as L
    try:
        sig2 = inspect.signature(L.run_agent)
        params = sig2.parameters
        if "model" in params:
            check("run_agent 的 model 默认是 None", params["model"].default is None, sig2)
        else:
            check("run_agent 被包装成 *a/**kw（model 仍可传）",
                  any(p.kind == p.VAR_KEYWORD for p in params.values()), sig2)
    except Exception as e:                                       # noqa: BLE001
        check("run_agent 签名可读", False, e)
    check("cascade 的 model_rungs_supported 字段存在（证据口径固定）",
          "model_rungs_supported" in inspect.getsource(
              __import__("xlly_harness.arch.cascade", fromlist=["x"]).CascadeArch.run),
          True)


if __name__ == "__main__":
    t1_resolve()
    t2_client_body()
    t3_main_loop()
    t4_subagent()
    t5_arch_layer()
    t6_cascade_cheap_rung()
    t7_defaults_unchanged()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("按调用切模型测试全部通过")
    sys.exit(0)