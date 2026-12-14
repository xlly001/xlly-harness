# -*- coding: utf-8 -*-
"""跑一条评测用例：复用 `run_agent`，把过程事件收敛成可比较的数字。

隔离策略
--------
每条 case 有自己的沙箱目录：
* case 里的 `fixture` 先写进沙箱（写文件的任务不会碰仓库）；
* 运行期间 `os.chdir` + `STATE["cwd"]` 都指向沙箱，跑完恢复原值；
* 默认跑完删沙箱，`keep_workdir=True` 时保留供排查。

为什么不在子进程里跑：计划要求「复用 run_agent」并记录同一条轨迹的
output/tokens/steps；进程内最直接。代价是评测会写入当前数据根
（token_stats / 可能的断点），所以 CLI 会把评测结果单独放在 `<数据根>/eval/`，
并且每条 case 用独立会话名，避免跨 case 污染记忆。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time

from ..quiet import note as _qnote

#: 代码指纹覆盖的文件：改了它们，回答质量就可能变。用相对包根的路径，
#: 换机器/换盘符不影响指纹（同一份代码得到同一个值）。
_FINGERPRINT_FILES = (
    "agent/prompt.py",
    "agent/context.py",
    "agent/compact.py",
    "agent/loop.py",
    "config.py",
)


def _pkg_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def code_fingerprint(extra_files=None) -> str:
    """当前代码 + 用例集的 sha256 前缀（报告按「日期 + 指纹」落盘）。

    只哈希内容，不哈希 mtime —— 同一份代码重跑必须得到同一个指纹，
    否则 diff 时永远误报"代码变了"。
    """
    h = hashlib.sha256()
    files = [os.path.join(_pkg_root(), p) for p in _FINGERPRINT_FILES]
    for name in ("caselib.py", "judge.py", "runner.py", "score.py"):
        files.append(os.path.join(_pkg_root(), "eval", name))
    files.append(os.path.join(_pkg_root(), "eval", "cases"))
    for p in list(extra_files or []):
        files.append(p)
    for p in files:
        h.update(("F:" + p.replace(_pkg_root(), "") + "\n").encode("utf-8"))
        if os.path.isdir(p):
            for name in sorted(os.listdir(p)):
                if name.lower().endswith(".json"):
                    with open(os.path.join(p, name), "r", encoding="utf-8") as f:
                        h.update(("C:" + name + ":"
                                  + f.read()).encode("utf-8"))
            continue
        try:
            with open(p, "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"<missing>")
    return h.hexdigest()[:12]


def _write_fixtures(case, workdir):
    """把 case 的 fixture 写进沙箱；路径已在 caselib 校验过，这里再挡一次。"""
    for rel, content in (case.get("fixture") or {}).items():
        rel = str(rel)
        parts = rel.replace("\\", "/").split("/")
        if os.path.isabs(rel) or os.path.splitdrive(rel)[0] or ".." in parts:
            raise ValueError("fixture 路径越界：%s" % rel)
        dest = os.path.join(workdir, rel)
        parent = os.path.dirname(dest)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)


def _system_history():
    """评测回合的起始历史：只有系统提示（与真实入口一致）。"""
    try:
        from ..agent.prompt import build_system_prompt
        prompt = build_system_prompt()
    except Exception as e:                                    # noqa: BLE001
        _qnote(e, "eval/runner:prompt")
        prompt = "你是 XLLY，一个可移动的跨设备 agent。"
    return [{"role": "system", "content": prompt}]


def _case_history(case):
    """系统提示 + case 自带的跨轮历史（用于「需要跨轮记忆」的评测）。"""
    hist = _system_history()
    for msg in (case.get("history") or []):
        if isinstance(msg, dict) and msg.get("content"):
            hist.append({"role": msg.get("role") or "user",
                         "content": str(msg["content"])})
    return hist


def _default_runner(task, history, hook=None, max_steps=None, model=None,
                    orchestrate=False):
    """生产路径：真实 `run_agent`（延迟导入，测试用桩件时不碰模型层）。

    orchestrate 默认 False：评测要的是**同一任务的前后对比**，自编排会把
    分析类任务变成「先出计划、再执行」，一次只出计划时输出不是最终回答，
    质量分会被误判（实测 db-test-fail 就命中了这一条）。需要覆盖自编排
    行为时用 `--orchestrate` 显式打开。
    """
    from ..agent.loop import run_agent
    return run_agent(task, history, hook=hook, max_steps=max_steps,
                     interactive=False, model=model, orchestrate=orchestrate)


def _result_text(res):
    """run_agent 返回值形态不止一种，统一抽成文本（与 batch/runner 同口径）。"""
    if res is None:
        return ""
    if isinstance(res, str):
        return res
    if isinstance(res, dict):
        for k in ("content", "text", "result", "output", "reply"):
            v = res.get(k)
            if isinstance(v, str) and v.strip():
                return v
        return str(res)
    if isinstance(res, (list, tuple)):
        for item in reversed(list(res)):
            if isinstance(item, str) and item.strip():
                return item
            if isinstance(item, dict):
                return _result_text(item)
        return str(res)
    return str(res)


def _make_hook(state):
    """把 hook 事件收敛成 (正文, token, 步数, 工具数, 结束状态, 错误)。"""
    def hook(ev, data):
        data = data if isinstance(data, dict) else {"raw": data}
        ev = ev or "unknown"
        try:
            if ev in ("content", "text"):
                chunk = data.get("text")
                if isinstance(chunk, str) and chunk:
                    state["chunks"].append(chunk)
            elif ev == "step":
                state["steps"] = max(state["steps"], int(data.get("n") or 0))
            elif ev == "tool_call":
                state["tools"] += 1
            elif ev == "tool_result":
                state["tool_results"] += 1
            elif ev == "usage":
                from ..agent.text_signals import usage_tokens
                state["tokens"] += int(usage_tokens(data) or 0)
            elif ev == "end":
                state["status"] = str(data.get("status") or "")
            elif ev == "error":
                msg = data.get("error") or data.get("message") or data
                state["errors"].append(str(msg)[:300])
        except Exception as e:                                # noqa: BLE001
            _qnote(e, "eval/runner:hook")
    return hook


def _new_state():
    return {"chunks": [], "steps": 0, "tools": 0, "tool_results": 0,
            "tokens": 0, "status": "", "errors": []}


def _safe_cwd():
    try:
        cur = os.getcwd()
        return cur if cur and os.path.isdir(cur) else None
    except Exception:                                         # noqa: BLE001
        return None


def _restore_state(prev):
    """恢复 STATE 里的两个键；原来没有就删掉，不留下评测残值。"""
    try:
        from ..state import STATE
    except Exception:                                         # noqa: BLE001
        return
    for key, val, existed in (("cwd", prev.get("cwd"), prev.get("has_cwd")),
                              ("session", prev.get("session"),
                               prev.get("has_session"))):
        try:
            if existed:
                STATE[key] = val
            else:
                STATE.pop(key, None)
        except Exception:                                     # noqa: BLE001
            pass


def run_case(case, agent_runner=None, workdir=None, model=None, session=None,
             keep_workdir=False, orchestrate=False) -> dict:
    """跑一条 case，返回结果字典（不判分——判分在 judge.py）。

    结果字段：id / output / status / tokens / steps / tools / elapsed_ms /
              errors / workdir / return_text。
    """
    cid = str(case.get("id") or "case")
    created = workdir is None
    wd = os.path.abspath(workdir) if workdir else tempfile.mkdtemp(
        prefix="xlly-eval-%s-" % cid)
    os.makedirs(wd, exist_ok=True)
    res = {"id": cid, "category": case.get("category") or "",
           "output": "", "return_text": "", "status": "setup_error",
           "tokens": 0, "steps": 0, "tools": 0, "tool_results": 0,
           "elapsed_ms": 0, "errors": [], "workdir": wd}
    try:
        _write_fixtures(case, wd)
    except Exception as e:                                    # noqa: BLE001
        res["errors"].append("fixture 写入失败：%s" % e)
        if created and not keep_workdir:
            shutil.rmtree(wd, ignore_errors=True)
        return res

    state = _new_state()
    hook = _make_hook(state)
    runner = agent_runner or _default_runner
    prev_cwd = _safe_cwd()
    prev_state = {}
    try:
        from ..state import STATE
        prev_state = {"cwd": STATE.get("cwd"),
                      "has_cwd": "cwd" in STATE,
                      "session": STATE.get("session"),
                      "has_session": "session" in STATE}
        STATE["cwd"] = wd
        STATE["session"] = session or ("eval-" + cid)
    except Exception as e:                                    # noqa: BLE001
        prev_state = {}
        res["errors"].append("设置运行态失败：%s" % e)
    t0 = time.time()
    returned = ""
    try:
        if prev_cwd:
            os.chdir(wd)
        returned = runner(case["task"], _case_history(case), hook=hook,
                          max_steps=case["max_steps"], model=model,
                          orchestrate=orchestrate)
        returned = _result_text(returned)
    except Exception as e:                                    # noqa: BLE001
        res["errors"].append("%s: %s" % (type(e).__name__, e))
        state["status"] = state["status"] or "exception"
    finally:
        if prev_cwd:
            try:
                os.chdir(prev_cwd)
            except OSError as e:
                _qnote(e, "eval/runner:chdir-restore")
        _restore_state(prev_state)
        res["elapsed_ms"] = int((time.time() - t0) * 1000)

    streamed = "".join(state["chunks"]).strip()
    res["return_text"] = returned
    # 优先用流式正文：run_agent 走满步数时返回的是 "[达到最大步数]" 这类状态串，
    # 它不能代表模型真正说过的话。没有流式正文时再退回返回值。
    res["output"] = streamed or returned.strip()
    res["status"] = state["status"] or ("ok" if returned.strip() else "no_end")
    res["tokens"] = state["tokens"]
    res["steps"] = state["steps"]
    res["tools"] = state["tools"]
    res["tool_results"] = state["tool_results"]
    res["errors"].extend(state["errors"])
    if created and not keep_workdir:
        shutil.rmtree(wd, ignore_errors=True)
    return res


def run_cases(cases, agent_runner=None, progress=None, workdir_root=None,
              model=None, session_prefix="eval", keep_workdir=False,
              orchestrate=False) -> list:
    """顺序跑一批 case。progress(case, result) 在每条结束后回调一次。"""
    root = None
    if workdir_root:
        root = os.path.abspath(workdir_root)
        os.makedirs(root, exist_ok=True)
    out = []
    for i, case in enumerate(cases, 1):
        wd = os.path.join(root, case["id"]) if root else None
        session = "%s-%s" % (session_prefix, case["id"])
        result = run_case(case, agent_runner=agent_runner, workdir=wd,
                          model=(case.get("model") or model), session=session,
                          keep_workdir=keep_workdir or bool(root),
                          orchestrate=orchestrate)
        result["index"] = i
        out.append(result)
        if progress:
            try:
                progress(case, result)
            except Exception as e:                            # noqa: BLE001
                _qnote(e, "eval/runner:progress")
    return out
