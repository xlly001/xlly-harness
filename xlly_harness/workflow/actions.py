import subprocess
import time
import shutil


def run_action(action, params, ctx, timeout=60):
    fn = ACTIONS.get(action)
    if not fn:
        raise ValueError(f"未知动作：{action}")
    return fn(params, ctx, timeout)


def _tool(params, ctx, timeout):
    from ..tools.registry import execute
    name = params.get("name")
    args = params.get("args") or {}
    if not name:
        raise ValueError("tool 动作需要 name")
    return execute(name, args)


def _agent(params, ctx, timeout):
    from ..agents.orchestrator import run_one
    role = params.get("role", "general")
    prompt = params.get("prompt", "")
    if not prompt:
        raise ValueError("agent 动作需要 prompt")
    _, result = run_one({"task": prompt, "role": role, "id": "wf"})
    return result


def _notify(params, ctx, timeout):
    title = params.get("title", "工作流")
    content = params.get("content", "")
    if shutil.which("termux-notification"):
        subprocess.run(["termux-notification", "--title", title,
                        "--content", content[:300], "--id", "wf"],
                       check=False, timeout=8)
    return f"已通知：{title}"


def _shell(params, ctx, timeout):
    cmd = params.get("command", "")
    if not cmd:
        raise ValueError("shell 动作需要 command")
    from ..utils.os_compat import shell_popen
    argv, sh = shell_popen(cmd)
    r = subprocess.run(argv, shell=sh, capture_output=True,
                       text=True, timeout=timeout)
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 and params.get("fail_on_error", True):
        raise RuntimeError(f"命令退出码 {r.returncode}：{out[:200]}")
    return out.strip() or f"退出码 {r.returncode}"


def _wait(params, ctx, timeout):
    secs = float(params.get("seconds", 1))
    secs = min(secs, timeout)
    time.sleep(secs)
    return f"等待 {secs}s"


def _branch(params, ctx, timeout):
    cond = str(params.get("condition", ""))
    if "if_contains" in params:
        result = params.get("then", "yes") if params["if_contains"] in cond \
            else params.get("else", "no")
    elif "if_equals" in params:
        result = params.get("then", "yes") if cond == params["if_equals"] \
            else params.get("else", "no")
    else:
        result = params.get("then", "yes") if cond else params.get("else", "no")
    return result


def _noop(params, ctx, timeout):
    return "(noop)"


def _tts(params, ctx, timeout):
    text = params.get("text", "")
    if text and shutil.which("termux-tts-speak"):
        subprocess.run(["termux-tts-speak", text], check=False, timeout=8)
    return "已朗读"


def _vibrate(params, ctx, timeout):
    ms = params.get("ms", 500)
    if shutil.which("termux-vibrate"):
        subprocess.run(["termux-vibrate", "-d", str(ms)], check=False, timeout=8)
    return f"震动 {ms}ms"


ACTIONS = {
    "tool": _tool,
    "agent": _agent,
    "notify": _notify,
    "shell": _shell,
    "wait": _wait,
    "branch": _branch,
    "noop": _noop,
    "tts": _tts,
    "vibrate": _vibrate,
}
