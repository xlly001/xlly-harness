import subprocess, traceback, json

try:
    from xlly_harness.tools.registry import tool
except Exception:
    def tool(f):
        return f


# ── 统一风控接入（2026-11-07 新增·B5 P0-1） ───────────────────
# safe_run 和 run_shell 是同一个执行面：都是「收一条命令行，起 shell 跑」。
# 所以它必须复用 safety/classifier.py 里 run_shell 已经在用的那套判定，
# 而不是在本文件再养一张正则表 ——「正确实现已存在但没被复用」正是这次
# 三层同时漏空的病根。
#
# 参数按「值」扫描、不按「键」扫描：本次漏检的直接原因是扫描表只认
# path/command/target/dest/output/local 这些键，而这里叫 cmd。按值扫描后，
# 参数改名、以后再加参数，都不会再因为「名字不在表里」制造盲区。
_SHELL_FACE = "run_shell"


def _iter_strings(value):
    """递归收集参数里的全部字符串值（dict / list / tuple 都进）。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _iter_strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _iter_strings(v)


def _chain_block_reason(args, what):
    """把参数值交给统一风险链判定；危险/极危返回拒绝文案，否则返回空串。

    只复用 classify()，不在本文件重写规则。分级模块本身不可用时按
    fail-closed 处理（与 tools/registry.py 的权限闸门同口径）：拿不到结论就不执行。
    """
    try:
        from ..safety.classifier import LEVEL_LABELS, LEVELS, classify
    except Exception as e:                                  # noqa: BLE001
        return ("[!!] %s 已拒绝执行：风险分级模块不可用（%s: %s）。"
                "拿不到安全结论就不执行（fail-closed）。"
                % (what, type(e).__name__, e))
    for text in _iter_strings(args):
        if not text.strip():
            continue
        level, reason = classify(_SHELL_FACE, {"command": text})
        if LEVELS.get(level, 0) >= LEVELS["dangerous"]:
            return ("[!!] %s 已拒绝执行：统一风控链判定为「%s」（%s）。\n"
                    "  命令：%s\n"
                    "  这条判定与 run_shell 共用同一套规则，不是本工具另加的判断。\n"
                    "  确实要做：先让用户确认，再用 run_shell 执行；safe_run 不做危险命令的绕行口。"
                    % (what, LEVEL_LABELS.get(level, level), reason or "危险命令",
                       text[:200]))
    return ""


def _stop_block_reason():
    """熔断中返回拒绝文案，否则空串。与 sandbox 的两条执行面共用同一份状态。"""
    try:
        from .sandbox import halt_notice
        return halt_notice()
    except Exception as e:                                  # noqa: BLE001
        return ("[!!] safe_run 已拒绝执行：熔断状态读取失败（%s: %s），"
                "按熔断处理（fail-closed）。" % (type(e).__name__, e))


@tool
def explain_error(raw: str) -> str:
    """把原始报错转成结构化解释：错误类型、关键行、可能原因"""
    text = raw or ""
    lines = [l for l in text.splitlines() if l.strip()]
    tail = lines[-1] if lines else ""
    etype = "unknown"
    if ":" in tail:
        etype = tail.split(":", 1)[0].strip()
    key_lines = [l for l in lines if "Error" in l or "Exception" in l or "Traceback" in l]
    result = {
        "error_type": etype,
        "last_line": tail,
        "key_lines": key_lines[-5:],
        "line_count": len(lines),
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


@tool
def safe_run(cmd: str, timeout: int = 30) -> str:
    """执行命令并捕获所有异常，返回结构化结果，不会让异常冒泡崩掉 agent"""
    result = {"ok": False, "exit": None, "stdout": "", "stderr": "", "exception": ""}
    # [2026-11-07 修·B5 P0-1] 先过统一风控链与熔断，再谈执行。
    # 这两步都不在本文件里做规则判断：一个复用 safety/classifier，一个复用
    # tools/sandbox 的状态读取；参数按值传入，`cmd` 这个键名不再是变量。
    blocked = _stop_block_reason() or _chain_block_reason({"cmd": cmd}, "safe_run")
    if blocked:
        result["refused"] = True
        result["exception"] = blocked
        return json.dumps(result, ensure_ascii=False, indent=2)
    try:
        from ..utils.os_compat import shell_popen
        argv, sh = shell_popen(cmd)
        r = subprocess.run(argv, shell=sh, capture_output=True, text=True, timeout=int(timeout))
        result["exit"] = r.returncode
        result["stdout"] = (r.stdout or "")[-4000:]
        result["stderr"] = (r.stderr or "")[-2000:]
        result["ok"] = r.returncode == 0
    except subprocess.TimeoutExpired:
        result["exception"] = "TimeoutExpired after %ss" % timeout
    except Exception as e:
        result["exception"] = "%s: %s" % (type(e).__name__, e)
        result["traceback"] = traceback.format_exc()[-2000:]
    return json.dumps(result, ensure_ascii=False, indent=2)


@tool
def format_tool_error(tool_name: str, error: str) -> str:
    """把工具执行失败统一格式化，方便回灌给模型自我纠错"""
    return json.dumps({
        "tool": tool_name,
        "status": "failed",
        "error": error,
        "hint": "检查参数类型与必填项，或先调用 find_tools 确认工具签名",
    }, ensure_ascii=False, indent=2)
