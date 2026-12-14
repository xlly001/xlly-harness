"""统一错误分类与结构化输出（0.28 新增）。

为什么要这个模块
----------------
在它之前，全包的错误处理是 ad-hoc 的：文件工具回 "[错误] ..."，shell 回
"[错误] ..."，registry 回 "[工具异常] ..."，self_upgrade 回 "[异常已回滚]"，各自
为政。模型拿到一段自由文本，既分不清「是我参数写错了」「是工具本身失败」还是
「是系统级故障」，也拿不到可直接复制粘贴的修复命令。

本模块把错误收成三类，并给出统一文本格式：

  user   —— 用户输入/参数错误：改参数就能过，**不该原样重试同一个调用**
  tool   —— 工具执行失败：环境/依赖/被调用程序出错，可换招或重试
  system —— 系统异常：本进程/内核/网络故障，通常需要人介入

设计约束
--------
1. **零第三方依赖**：只用标准库，可移动盘上必须能跑。
2. **不引入循环 import**：本模块不 import 包内任何其它模块（它被
   tools/registry.py 在很早的时机 import）。
3. **向后兼容**：输出**始终以现有 ERR_PREFIXES 里的前缀开头**，因为
   `tools/registry.result_ok()`、`agent/loop.py` 的成败记账、
   `agent/kernel/reflect.py` 的学习判断、`safety/preflight.py` 的规则 B 都依赖
   那套前缀。结构化信息一律放在前缀之后的正文里，不改变既有判定。
4. 输出是给**模型**看的：要能自我纠错——给「下一步该干什么」，而不是只给一个
   异常类名。
"""
from __future__ import annotations

# ── 错误类别 ────────────────────────────────────────────────────────

KIND_USER = "user"
KIND_TOOL = "tool"
KIND_SYSTEM = "system"

#: 类别 -> 中文标签（给模型/用户看的）
KIND_LABELS = {
    KIND_USER: "用户输入错误",
    KIND_TOOL: "工具执行失败",
    KIND_SYSTEM: "系统异常",
}

#: 类别 -> 输出前缀。刻意沿用既有前缀，保证 result_ok() 判定不变。
#:   user   -> [错误]        （参数/用法类问题）
#:   tool   -> [工具异常]     （工具执行失败）
#:   system -> [错误]        （系统级故障）
KIND_PREFIXES = {
    KIND_USER: "[错误]",
    KIND_TOOL: "[工具异常]",
    KIND_SYSTEM: "[错误]",
}


# ── 异常类型 ────────────────────────────────────────────────────────

class XllyError(Exception):
    """本项目的错误基类。默认按系统异常处理。

    hint: 可能原因（给模型看的判断线索）
    fix:  可直接复制的修复命令（没有就留空）
    """

    kind = KIND_SYSTEM

    def __init__(self, message, hint="", fix="", detail=""):
        super().__init__(message)
        self.message = str(message)
        self.hint = hint
        self.fix = fix
        self.detail = detail


class UserInputError(XllyError):
    """用户/模型给的参数或用法不对。改参数就能过，重试同一个调用没意义。"""

    kind = KIND_USER


class ToolExecutionError(XllyError):
    """工具真的执行了，但失败了（环境、依赖、被调用程序返回非零等）。"""

    kind = KIND_TOOL


class XllySystemError(XllyError):
    """系统级异常：内核、内存、网络、进程自身出问题。

    刻意不叫 SystemError——那是内置异常名，遮蔽它会让排错时看到两个同名类型。
    """

    kind = KIND_SYSTEM


# ── 分类 ────────────────────────────────────────────────────────────

def classify(exc):
    """把一个异常（或字符串）归到三类之一。绝不抛异常。"""
    try:
        if isinstance(exc, XllyError):
            return exc.kind
        if isinstance(exc, (ValueError, TypeError, KeyError, IndexError,
                            AttributeError)):
            # 绝大多数情况是参数形状不对（模型把 list 当 str 传这类）。
            return KIND_USER
        if isinstance(exc, (MemoryError, RecursionError, SystemExit,
                            KeyboardInterrupt)):
            return KIND_SYSTEM
        if isinstance(exc, OSError):
            # 操作系统层面：找不到文件/没权限/文件被占用/磁盘满，都算工具失败
            # ——换路径、换命令或换个做法就能过，不是 agent 自身坏了。
            return KIND_TOOL
        # subprocess 相关异常（TimeoutExpired / CalledProcessError）继承自
        # SubprocessError(Exception)；按名字兜一下，避免为此 import subprocess。
        name = type(exc).__name__
        if name in ("TimeoutExpired", "CalledProcessError", "SubprocessError"):
            return KIND_TOOL
        return KIND_SYSTEM
    except Exception:                                   # noqa: BLE001
        return KIND_SYSTEM


def _hint_for(exc):
    """常见异常 -> (可能原因, 可直接复制的修复命令)。

    修复命令按当前平台给：Windows 用 cmd 语法，其它平台用 POSIX 语法。
    """
    import os
    win = (os.name == "nt")
    name = type(exc).__name__
    text = str(exc)

    if isinstance(exc, FileNotFoundError):
        return ("路径不存在，或已被改名/删除；也可能是命令本身不在 PATH 里。",
                'dir "路径"' if win else 'ls -l "路径"')
    if isinstance(exc, PermissionError):
        return ("没有权限（文件只读、被占用，或该操作需要管理员/root）。",
                'icacls "路径"' if win else 'ls -l "路径"')
    if isinstance(exc, NotADirectoryError):
        return ("路径中间某一段是文件，不是目录。", "")
    if isinstance(exc, IsADirectoryError):
        return ("给的是目录，但这个操作要的是文件。", "")
    if isinstance(exc, ModuleNotFoundError):
        return ("缺 Python 模块。本盘是零依赖可移动版，优先用 find_tools 找现成"
                "工具替代，不要直接 pip install。", "")
    if name == "TimeoutExpired":
        return ("命令太慢，超过了同步等待上限。改用 run_shell_bg 起后台任务，"
                "再用 job_status / job_tail 观察。", "")
    if name in ("ConnectionError", "URLError", "HTTPError", "SSLError"):
        return ("网络不通或被拦。本机没外网时走 SSH 隧道（entry/run_ssh_tunnel）。",
                "curl -sS -m 8 https://api.deepseek.com/v1/models")
    if isinstance(exc, MemoryError):
        return ("内存不足：任务太大，拆小或先清理后台任务。", "")
    if isinstance(exc, ValueError):
        return ("参数值不合法（类型对但内容不对）。", "")
    if isinstance(exc, TypeError):
        return ("参数类型不对。先用 find_tools 查该工具的确切签名再调。", "")
    if isinstance(exc, KeyError):
        return ("缺必填参数，或参数名拼错。", "")
    if "WinError 32" in text or "being used by another process" in text:
        return ("文件被别的进程占用。先关掉占用它的程序再重试。", "")
    if "No space left" in text or "磁盘空间" in text:
        return ("磁盘满了。清理后重试（data/logs、data/traces 是常见大头）。", "")
    return ("", "")


# ── 格式化 ──────────────────────────────────────────────────────────

def format_error(kind, tool="", error="", hint="", fix="", where=""):
    """输出结构化错误文本。

    第一行**必须**是 KIND_PREFIXES 里的前缀，保证 result_ok() 判定不变；
    之后是给模型看的分行字段，便于它直接照着改。
    """
    kind = kind if kind in KIND_LABELS else KIND_SYSTEM
    head = KIND_PREFIXES[kind]
    lines = []

    detail = str(error) if error else ""
    first = detail.splitlines()[0] if detail else "未知错误"
    lines.append(f"{head} [{KIND_LABELS[kind]}] {first}")

    lines.append(f"错误类别：{KIND_LABELS[kind]}")
    if tool:
        lines.append(f"工具：{tool}")
    if where:
        lines.append(f"位置：{where}")
    if detail and len(detail.splitlines()) > 1:
        # 多行异常（traceback 之类）保留全文，但缩进，避免与字段混淆。
        lines.append("原始信息：")
        lines.extend("  " + l for l in detail.splitlines()[:12])
    if hint:
        lines.append(f"可能原因：{hint}")
    if fix:
        lines.append(f"可复制的修复命令：{fix}")
    if kind == KIND_USER:
        lines.append("下一步：按上面的提示改参数后**重新调用**，不要原样重发。")
    elif kind == KIND_TOOL:
        lines.append("下一步：可以换一种做法重试，或先 find_tools 找替代工具。")
    else:
        lines.append("下一步：这是系统级故障，先看日志（/log），必要时停手报告用户。")
    return "\n".join(lines)


def format_tool_failure(tool, exc, where=""):
    """工具执行失败的统一出口（tools/registry.execute 调用）。

    先取显式声明的 hint/fix（XllyError 携带的），没有就按异常类型推断。
    """
    kind = classify(exc)
    hint = getattr(exc, "hint", "") or ""
    fix = getattr(exc, "fix", "") or ""
    detail = getattr(exc, "detail", "") or ""
    if not hint:
        hint, auto_fix = _hint_for(exc)
        fix = fix or auto_fix
    if not detail:
        detail = f"{type(exc).__name__}: {exc}"
    return format_error(kind, tool=tool, error=detail,
                        hint=hint, fix=fix, where=where)
