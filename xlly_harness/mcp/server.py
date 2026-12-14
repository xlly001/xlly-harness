import os
import re
import sys
import json
import traceback

SERVER_INFO = {"name": "xlly", "version": "15.0.0"}
CAPABILITIES = {"tools": {}, "resources": {}, "prompts": {}}


def _allowlist():
    """XLLY_MCP_ALLOW 解析：空/未设 -> None（全放行，保持旧行为）。

    逗号/分号/空白分隔；支持 `*` 全放行与 `前缀*` 通配（如 `read_*`）。
    设置后**只**放行匹配的工具；内部工具（agent_run 等）同样受控。
    """
    raw = os.environ.get("XLLY_MCP_ALLOW", "").strip()
    if not raw:
        return None
    return [p for p in re.split(r"[,;\s]+", raw) if p]


def _allowed(name):
    patterns = _allowlist()
    if patterns is None:
        return True
    name = str(name or "")
    for p in patterns:
        if p == "*":
            return True
        if p.endswith("*"):
            if name.startswith(p[:-1]):
                return True
        elif name == p:
            return True
    return False


def _text_result(text, is_error=False):
    return {
        "content": [{"type": "text", "text": str(text)}],
        "isError": is_error,
    }


def _list_tools():
    from ..tools.registry import TOOLS
    out = []
    for t in TOOLS:
        fn = t.get("function", {})
        out.append({
            "name": fn.get("name"),
            "description": fn.get("description", ""),
            "inputSchema": fn.get("parameters", {"type": "object",
                                                  "properties": {}}),
        })
    out.append({
        "name": "agent_run",
        "description": "让 Agent 执行一段自然语言任务，返回最终回复。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "session": {"type": "string"},
            },
            "required": ["text"],
        },
    })
    out.append({
        "name": "agent_recall",
        "description": "按语义搜索 Agent 的长期记忆。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "scope": {"type": "string"},
            },
            "required": ["query"],
        },
    })
    # [R5] 自编排：把一段自然语言任务交给单机自编排内核（目标理解→分解→
    # 派发→执行→验收→反思）。薄适配：复用 run_self_orchestrated 与既有安全闸门
    # （会话/记忆初始化、系统提示、loop_runner=run_agent），不引入新依赖。
    out.append({
        "name": "agent_orchestrate",
        "description": ("让 Agent 以「自编排」方式完成一段自然语言任务：自动理解目标、"
                        "拆步骤、执行（可跨对端派发）、验收、反思。返回最终汇总。"),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "session": {"type": "string"},
            },
            "required": ["text"],
        },
    })
    # [2026-11-03] XLLY_MCP_ALLOW 放行清单：设置后 tools/list 只暴露匹配项，
    # 未设置的旧行为（全量）不变。内部工具 agent_run/agent_recall/agent_orchestrate
    # 也按同一清单过滤（它们能间接跑全部工具，不能绕过）。
    if _allowlist() is not None:
        out = [t for t in out if _allowed(t.get("name"))]
    return out


def _run_agent(text, session="mcp"):
    from ..state import STATE
    from ..storage import memory, sessions
    from ..agent.loop import run_agent
    from ..agent.prompt import build_system_prompt
    from ..tools import load_builtin
    memory.init()
    load_builtin()
    STATE["session"] = session
    sessions.set_current(session)
    history = sessions.load() or []
    if not history or history[0].get("role") != "system":
        history.insert(0, {"role": "system",
                           "content": build_system_prompt()})
    import io
    import contextlib
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            result = run_agent(text, history)
    except Exception as e:
        return f"[错误] {e}"
    sessions.save(history)
    return result


def _recall(query, scope=None):
    from ..storage import vector
    from ..state import STATE
    vector.init()
    results = vector.search(query, scope=scope or STATE["session"], top_k=5)
    if not results:
        return "(无匹配)"
    return "\n".join(f"[{sc}] {t}  ({s:.2f})"
                     for sc, k, t, s in results)


def _orchestrate(text, session="mcp", planner=None, loop_runner=None,
                 verifier_runner=None, workers=None):
    """[R5] 自编排薄适配：复用 run_self_orchestrated 与既有会话/记忆安全闸门。

    默认 loop_runner 用 agent.loop.run_agent（与 agent_run 同款执行器）；
    planner=None 时由内核默认走 goal_mode.engine.understand。
    planner/loop_runner/verifier_runner 可注入 —— 便于离线测试与后续扩展。
    """
    from ..state import STATE
    from ..storage import memory, sessions
    from ..agent.loop import run_agent
    from ..agent.prompt import build_system_prompt
    from ..tools import load_builtin
    from ..agent import self_orchestration as SO
    memory.init()
    load_builtin()
    STATE["session"] = session
    sessions.set_current(session)
    history = sessions.load() or []
    if not history or history[0].get("role") != "system":
        history.insert(0, {"role": "system", "content": build_system_prompt()})
    if loop_runner is None:
        loop_runner = run_agent
    try:
        res = SO.run_self_orchestrated(
            text, history=history, planner=planner, loop_runner=loop_runner,
            verifier_runner=verifier_runner, workers=workers, persist=False)
    except Exception as e:                                       # noqa: BLE001
        return "[错误] %s" % e
    return res.get("output") or ""


def _call_tool(name, args):
    from ..tools.registry import execute, TOOL_MAP
    if not _allowed(name):
        return _text_result(
            f"[错误] 工具 {name!r} 未被 XLLY_MCP_ALLOW 放行"
            f"（当前清单：{os.environ.get('XLLY_MCP_ALLOW', '')}）",
            is_error=True)
    if name == "agent_run":
        return _text_result(_run_agent(args.get("text", ""),
                                        args.get("session", "mcp")))
    if name == "agent_recall":
        return _text_result(_recall(args.get("query", ""),
                                     args.get("scope")))
    if name == "agent_orchestrate":
        return _text_result(_orchestrate(args.get("text", ""),
                                        args.get("session", "mcp")))
    if name not in TOOL_MAP:
        return _text_result(f"[错误] 未知工具：{name}", is_error=True)
    try:
        result = execute(name, args)
        return _text_result(str(result))
    except Exception as e:
        return _text_result(f"[工具异常] {e}", is_error=True)


def _list_resources():
    return [
        {"uri": "agent://sessions", "name": "所有会话",
         "mimeType": "application/json"},
        {"uri": "agent://memory", "name": "记忆库",
         "mimeType": "application/json"},
        {"uri": "agent://events/recent", "name": "最近事件",
         "mimeType": "application/json"},
        {"uri": "agent://workflows", "name": "工作流列表",
         "mimeType": "application/json"},
    ]


def _list_prompts():
    """把本机技能库暴露成 MCP 提示模板（静态正文；参数暂不支持）。"""
    try:
        from ..skills import store as _sk
        skills = _sk.list_skills()
    except Exception:                                        # noqa: BLE001
        return []
    out = []
    for s in skills[:50]:
        name = s.get("name") or ""
        if not name:
            continue
        out.append({"name": name,
                    "description": (s.get("description") or "")[:200],
                    "arguments": []})
    return out


def _get_prompt(name, arguments=None):
    from ..skills import store as _sk
    sk = _sk.load_skill(str(name or ""))
    if not sk:
        raise ValueError(f"未知提示模板：{name}")
    body = sk.get("body") or ""
    meta = sk.get("meta") or {}
    return {"description": meta.get("description") or "",
            "messages": [{"role": "user",
                          "content": {"type": "text", "text": body}}]}


def _read_resource(uri):
    from ..storage import sessions, memory
    from ..events.db import query as evt_query
    from ..workflow.store import list_all as wf_list
    if uri == "agent://sessions":
        data = sessions.list_all()
    elif uri == "agent://memory":
        data = [{"scope": s, "key": k, "value": v}
                for s, k, v in memory.all_()]
    elif uri == "agent://events/recent":
        data = evt_query(limit=50)
    elif uri == "agent://workflows":
        data = wf_list()
    else:
        raise ValueError(f"未知资源：{uri}")
    return {
        "contents": [{
            "uri": uri, "mimeType": "application/json",
            "text": json.dumps(data, ensure_ascii=False, indent=2),
        }]
    }


def handle_request(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": CAPABILITIES,
            "serverInfo": SERVER_INFO,
        }
    if method == "tools/list":
        return {"tools": _list_tools()}
    if method == "tools/call":
        return _call_tool(params.get("name"), params.get("arguments") or {})
    if method == "resources/list":
        return {"resources": _list_resources()}
    if method == "resources/read":
        return _read_resource(params.get("uri"))
    if method == "prompts/list":
        return {"prompts": _list_prompts()}
    if method == "prompts/get":
        return _get_prompt(params.get("name"), params.get("arguments"))
    raise ValueError(f"未知方法：{method}")


def _write(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _read():
    """读一行 JSON-RPC。返回 dict / None（空行/坏行）/ False（stdin EOF）。

    [R5 e2e] EOF 必须与「空行」区分：原实现两者都返回 None 且外层 `continue`，
    父进程关掉 stdin 后服务端会**空转**（CPU 100%）而不是退出。
    """
    line = sys.stdin.readline()
    if not line:
        return False
    line = line.strip()
    if not line:
        return None
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


def run():
    from .. import config_loader, config as cfgmod
    cfg = config_loader.load()
    cfgmod.apply(cfg)
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        from ..tools import load_builtin
        from ..tools import parallel as _p  # noqa
        load_builtin()

    while True:
        msg = _read()
        if msg is False:
            return                      # stdin 关闭：正常退出（不要空转）
        if msg is None:
            continue
        method = msg.get("method")
        mid = msg.get("id")
        if mid is None:
            continue
        try:
            result = handle_request(method, msg.get("params") or {})
            _write({"jsonrpc": "2.0", "id": mid, "result": result})
        except Exception as e:
            _write({
                "jsonrpc": "2.0", "id": mid,
                "error": {"code": -32603, "message": str(e),
                          "data": traceback.format_exc(limit=3)},
            })


if __name__ == "__main__":
    run()
