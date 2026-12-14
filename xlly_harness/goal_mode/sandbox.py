"""Goal Mode 工作区沙盒（Workspace Sandbox）。

[2026-10-13 新增·同日修口径] 目标模式的**越界检测层**（不是隔离层）。

为什么需要它
------------
目标模式是**无人值守**跑的：模型自己决定写哪个文件、跑哪条命令。当前 engine
只把 autopilot 的 runner 接进来，写文件和执行命令没有边界 —— 一旦模型把路径
拼错成 ../../etc/xxx，或者把 `ls; rm -rf` 当一条命令发出去，没有任何东西拦它。

能拦什么（三层判定）
--------------------
1. 路径归一化：resolve 后必须落在 root 之内（挡住 `..` 与符号链接逃逸）；
2. 敏感名单：.env / id_rsa / /etc/shadow 等一律拒绝，即便 root 配成 / 也拦得住；
3. 命令白名单：只跑白名单可执行文件，参数含 shell 元字符直接拦。

⚠️ 口径修正（[2026-10-13 评审实测后] 如实描述，别再吹）
------------------------------------------------------
- **不是"文件与命令的唯一出口"**：生产里被调用的只有 `check_tool()`（唯一调用点
  `safety/permission.decide()`），而且它**只校验工具参数**；真正的执行侧
  （`tools/shell.py` 会把命令落到临时脚本再交给 cmd/powershell）在沙盒根之外，
  不受本模块约束。`safe_read/safe_write/safe_delete/safe_exec` 目前**只有测试与
  `examples/` 在用**（生产零调用）。
- **只覆盖已知参数名**：`PATH_ARG_KEYS` / `COMMAND_TOOLS` 之外的参数不校验
  （`pc_exec` / `adb_shell` 的 `command` 曾整类漏掉，[2026-10-13] 已补）；命令只查
  argv[0] 与元字符，**不查命令内部的路径参数**。
- **一旦配置就是全局生效**：`check_tool` 只看 `config.GOAL_SANDBOX_ROOT`，
  不区分"是否在跑 /goAL 目标"。
- `open_sandbox()` 构造失败会静默返回 None（= 不启用），需要可观测性时自行加审计。

结论：把它当 **opt-in 的越界提示/拦截层**，别当执行边界。

接入方式（**opt-in，默认关**）
------------------------------
config.GOAL_SANDBOX_ROOT 没配 = 不启用沙盒，行为与改动前一致。
配了就在工具调用汇合点（`safety/permission.decide()`）做一次参数级校验。
"""
from __future__ import annotations

import os
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from .guard import SecurityInterceptError, WorkspaceSecurityError  # noqa: F401

# ── 默认拒绝访问的系统敏感路径前缀 ────────────────────────
DEFAULT_DENY_PATHS: Tuple[str, ...] = (
    "/etc/shadow", "/etc/passwd", "/etc/sudoers", "/root",
    "/proc", "/sys", "/dev", "/boot", "/var/run/docker.sock",
)

#: 默认拒绝访问的敏感文件名（任意层级 basename 比对）
DEFAULT_DENY_NAMES: Tuple[str, ...] = (
    ".ssh", "id_rsa", "id_ed25519", ".env", "secrets.toml",
    "credentials", ".aws", ".gnupg",
)

#: shell 元字符：argv 任意 token 里出现就拦（防二次注入）
SHELL_METACHARS: Tuple[str, ...] = (
    ";", "|", "&", "$", "`", ">", "<", "\n", "\r", "*", "?", "{", "}",
)

#: 默认放行的可执行文件（basename 比对）
DEFAULT_ALLOWED_COMMANDS: Tuple[str, ...] = (
    "python", "python3", "pytest", "pip", "git",
    "ls", "cat", "echo", "mkdir", "touch", "cp", "mv", "rm",
    "grep", "find", "wc", "head", "tail", "sort", "uniq", "diff",
)


# ── 越权异常（[2026-10-13 融合] 归进 goal_mode 异常族）──────────────────
# 原来这里自己定义 SecurityInterceptError 且**只继承 Exception**，于是调用方
# 一句 `except Exception` 就把越权拦截当普通失败吞掉、继续往下跑。现在统一由
# guard 提供，继承链是：
#     SecurityInterceptError -> WorkspaceSecurityError -> GoalModeError
# 字段保持兼容（.target / .rule / .detail），sandbox 里的名字照旧可用。


@dataclass
class ExecResult:
    """受约束命令的执行结果。ok 是唯一判断成败依据。"""

    command: List[str]
    returncode: int
    stdout: str
    stderr: str
    duration: float
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return (not self.timed_out) and self.returncode == 0

    def to_dict(self) -> Dict[str, Any]:
        return {"command": list(self.command), "returncode": self.returncode,
                "stdout": self.stdout, "stderr": self.stderr,
                "duration": self.duration, "timed_out": self.timed_out, "ok": self.ok}


def _is_within(child: Path, parent: Path) -> bool:
    """child 是否在 parent 之内（含相等）。用 relative_to 而非字符串前缀，
    否则 /srv/foo-evil 会被误判成在 /srv/foo 内。"""
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def sandbox_root() -> Optional[Path]:
    """从 config 读沙盒根；没配返回 None（= 不启用沙盒，行为不变）。"""
    try:
        from .. import config
        raw = str(getattr(config, "GOAL_SANDBOX_ROOT", "") or "").strip()
        return Path(raw).expanduser().resolve() if raw else None
    except Exception:
        return None


class WorkspaceSandbox:
    """受限工作区。所有外部文件/命令操作必须走 safe_* 方法。"""

    def __init__(self, root: Union[str, Path], *,
                 allowed_commands: Optional[Iterable[str]] = None,
                 deny_paths: Iterable[str] = (), deny_names: Iterable[str] = (),
                 max_read_bytes: int = 4 * 1024 * 1024,
                 max_write_bytes: int = 4 * 1024 * 1024,
                 max_output_bytes: int = 64 * 1024,
                 default_timeout: float = 30.0) -> None:
        self.root: Path = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.allowed_commands = frozenset(allowed_commands or DEFAULT_ALLOWED_COMMANDS)
        self.deny_paths: Tuple[Path, ...] = tuple(
            Path(p).expanduser().resolve()
            for p in (DEFAULT_DENY_PATHS + tuple(deny_paths)))
        self.deny_names = frozenset(DEFAULT_DENY_NAMES) | frozenset(deny_names)
        self.max_read_bytes = int(max_read_bytes)
        self.max_write_bytes = int(max_write_bytes)
        self.max_output_bytes = int(max_output_bytes)
        self.default_timeout = float(default_timeout)

    # ------------------------------------------------------------ 工具层接线口
    def check_path(self, path: Union[str, Path]) -> None:
        """只校验、不访问：给工具调用层（safety/permission）用的接线口。

        越界抛 SecurityInterceptError —— 与 safe_* 用同一套判定，工具层不必重复实现。
        """
        self._resolve(path)

    def check_command(self, cmd: Union[str, Sequence[str]]) -> None:
        """只校验命令：是否在白名单内、有没有 shell 元字符（不执行）。"""
        self._normalize_command(cmd)

    # ------------------------------------------------------------ 路径校验
    def _resolve(self, path: Union[str, Path], *, for_write: bool = False) -> Path:
        raw = Path(path)
        candidate = raw if raw.is_absolute() else (self.root / raw)
        resolved = candidate.expanduser().resolve()

        for part in list(resolved.parts) + list(raw.parts):
            if part in self.deny_names:
                raise SecurityInterceptError(str(path), "deny_name",
                                             "命中敏感文件名 {0!r}".format(part))
        for denied in self.deny_paths:
            if resolved == denied or _is_within(resolved, denied):
                raise SecurityInterceptError(str(path), "deny_path",
                                             "命中敏感路径 {0}".format(denied))
        if not _is_within(resolved, self.root):
            raise SecurityInterceptError(
                str(path), "outside_root",
                "解析为 {0}，越出沙盒根 {1}".format(resolved, self.root))
        if for_write and not _is_within(resolved.parent, self.root):
            raise SecurityInterceptError(
                str(path), "parent_outside_root",
                "父目录 {0} 越出沙盒根".format(resolved.parent))
        return resolved

    # ------------------------------------------------------------ 文件操作
    def safe_read(self, path: Union[str, Path]) -> str:
        p = self._resolve(path)
        if not p.exists():
            raise SecurityInterceptError(str(path), "not_found", "文件不存在")
        if not p.is_file():
            raise SecurityInterceptError(str(path), "not_a_file", "目标是目录或特殊文件")
        size = p.stat().st_size
        if size > self.max_read_bytes:
            raise SecurityInterceptError(
                str(path), "read_too_large",
                "{0} 字节超过上限 {1}".format(size, self.max_read_bytes))
        return p.read_text(encoding="utf-8")

    def safe_write(self, path: Union[str, Path], content: str) -> Path:
        """原子写：临时文件 -> fsync -> os.replace，不留半截文件。"""
        p = self._resolve(path, for_write=True)
        data = content if isinstance(content, str) else str(content)
        if len(data.encode("utf-8")) > self.max_write_bytes:
            raise SecurityInterceptError(
                str(path), "write_too_large",
                "内容超过写入上限 {0}".format(self.max_write_bytes))
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp-{0}".format(os.getpid()))
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
        return p

    def safe_list(self, path: Union[str, Path] = ".") -> List[str]:
        p = self._resolve(path)
        if not p.exists():
            raise SecurityInterceptError(str(path), "not_found", "目录不存在")
        if not p.is_dir():
            raise SecurityInterceptError(str(path), "not_a_dir", "目标不是目录")
        return sorted(child.name for child in p.iterdir())

    def safe_exists(self, path: Union[str, Path]) -> bool:
        return self._resolve(path).exists()

    def safe_delete(self, path: Union[str, Path]) -> bool:
        """删单个文件或**空**目录；非空目录拒绝（避免误删整棵树）。"""
        p = self._resolve(path, for_write=True)
        if not p.exists():
            return False
        if p.is_dir():
            if any(p.iterdir()):
                raise SecurityInterceptError(str(path), "dir_not_empty", "拒绝递归删除")
            p.rmdir()
            return True
        p.unlink()
        return True

    # ------------------------------------------------------------ 命令执行
    def _normalize_command(self, cmd: Union[str, Sequence[str]]) -> List[str]:
        argv = shlex.split(cmd) if isinstance(cmd, str) else [str(x) for x in cmd]
        if not argv:
            raise SecurityInterceptError(str(cmd), "empty_command", "命令为空")
        for token in argv:
            for meta in SHELL_METACHARS:
                if meta in token:
                    raise SecurityInterceptError(
                        str(cmd), "shell_metachar",
                        "参数 {0!r} 含元字符 {1!r}".format(token, meta))
        prog = os.path.basename(argv[0])
        # [2026-10-13 修·Windows] Windows 上 python / git / pytest 实际都是
        # `python.exe` / `git.exe`，按 basename 直接比白名单会把它们**全拦掉**
        # （本机实测：sys.executable 结尾就是 python.exe）。只对"白名单比对"去掉
        # 可执行后缀，argv 一字不改 —— 真正要跑的还是原样那个程序。
        _base, _ext = os.path.splitext(prog)
        if _ext.lower() in (".exe", ".cmd", ".bat", ".com", ".ps1"):
            prog = _base
        if prog not in self.allowed_commands:
            raise SecurityInterceptError(
                str(cmd), "command_not_allowed",
                "可执行文件 {0!r} 不在白名单".format(prog))
        return argv

    def safe_exec(self, cmd: Union[str, Sequence[str]], *,
                  timeout: Optional[float] = None,
                  cwd: Union[str, Path, None] = None,
                  stdin: Optional[str] = None) -> ExecResult:
        """在沙盒内执行命令：shell=False + cwd 受限 + 环境最小化 + 超时 + 输出截断。"""
        argv = self._normalize_command(cmd)
        workdir = self._resolve(cwd) if cwd is not None else self.root
        if not workdir.is_dir():
            raise SecurityInterceptError(str(workdir), "cwd_not_dir", "工作目录不存在")

        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
               "HOME": str(self.root),
               "LANG": os.environ.get("LANG", "C.UTF-8"),
               "PYTHONIOENCODING": "utf-8"}
        # [2026-10-13 修·Windows] Windows 子进程缺 SystemRoot / TEMP 时会在加载
        # DLL 或建临时文件环节莫名失败（Linux 上没这个问题）。"最小环境"不等于把
        # 系统必需项也删掉，所以这几个原样透传；PATH 仍用上面那个值，不放宽。
        for _k in ("SystemRoot", "SYSTEMROOT", "windir", "TEMP", "TMP"):
            if os.environ.get(_k):
                env[_k] = os.environ[_k]

        started = time.time()
        timed_out = False
        try:
            proc = subprocess.run(argv, cwd=str(workdir), env=env, input=stdin,
                                  shell=False, capture_output=True, text=True,
                                  timeout=timeout or self.default_timeout, check=False)
            rc, out, err = proc.returncode, proc.stdout or "", proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            rc = -1
            out = exc.stdout if isinstance(exc.stdout, str) else (exc.stdout or b"").decode("utf-8", "replace")
            err = exc.stderr if isinstance(exc.stderr, str) else (exc.stderr or b"").decode("utf-8", "replace")
            err = (err + "\n[沙盒] 命令超时，已被终止").strip()
        duration = time.time() - started
        return ExecResult(command=argv, returncode=rc,
                          stdout=self._truncate(out), stderr=self._truncate(err),
                          duration=duration, timed_out=timed_out)

    def _truncate(self, text: str) -> str:
        raw = text.encode("utf-8")
        if len(raw) <= self.max_output_bytes:
            return text
        head = raw[: self.max_output_bytes].decode("utf-8", "replace")
        return head + "\n[沙盒] 输出已截断（原 {0} 字节）".format(len(raw))

    def __repr__(self) -> str:
        return "WorkspaceSandbox(root={0!r})".format(str(self.root))


def open_sandbox() -> Optional[WorkspaceSandbox]:
    """按配置构造沙盒；未配置返回 None（= 不启用，行为不变）。"""
    root = sandbox_root()
    if root is None:
        return None
    try:
        return WorkspaceSandbox(root)
    except Exception:
        return None


# ── 工具调用层接线（[2026-10-13 融合] 让沙盒真的生效）────────────────────
# 为什么需要这一段：本模块加进来之后**没有任何生产调用点**（全仓只有测试引用了
# open_sandbox），也就是说"文件与命令的唯一出口"是句空话 —— 目标模式照样能随便
# 写任意路径。真正的出口是工具执行链，而所有工具调用最终都汇到
# safety/permission.decide()，所以在这一层做一次集中校验（同样 opt-in：
# 没配 GOAL_SANDBOX_ROOT 就恒放行，默认行为逐字节不变）。
#
# 只认**确定的**参数名：拿不准就不拦 —— 宁可漏，也不能误伤正常工具调用。
PATH_ARG_KEYS: Tuple[str, ...] = (
    "path", "file", "filename", "filepath", "src", "source", "dst", "dest",
    "destination", "out", "output", "target", "dir", "directory", "cwd",
    "workdir", "save_to",
)
COMMAND_ARG_KEYS: Tuple[str, ...] = ("command", "cmd", "shell", "script")
# [2026-10-13 修·评审发现] 不只本地 shell：`pc_exec`（另一台 Windows）与
# `adb_shell`（手机/设备）同样带 command 参数 —— 漏在名单外就是"命令零校验"。
COMMAND_TOOLS: Tuple[str, ...] = ("run_shell", "run_shell_bg", "shell", "exec",
                                  "pc_exec", "adb_shell")
# 命令类工具的工作目录同样要校验，否则执行目录不受限。
COMMAND_CWD_KEYS: Tuple[str, ...] = ("cwd", "workdir", "dir")


def check_tool(tool_name: str, args: Any) -> Tuple[bool, str]:
    """这次工具调用是否越过沙盒。返回 (放行?, 原因)。

    未配置 GOAL_SANDBOX_ROOT 时恒放行（默认行为不变）。
    """
    sb = open_sandbox()
    if sb is None:
        return True, ""
    a = args if isinstance(args, dict) else {}
    try:
        if str(tool_name or "") in COMMAND_TOOLS:
            for k in COMMAND_ARG_KEYS:
                cmd = a.get(k)
                if not cmd:
                    continue
                try:
                    sb.check_command(cmd)
                except SecurityInterceptError as e:
                    return False, str(e)
            # [2026-10-13 修·评审发现] 命令类工具的工作目录也要校验：原来命令分支
            # 提前 return，cwd 根本走不到 PATH_ARG_KEYS → 执行目录不受限。
            for k in COMMAND_CWD_KEYS:
                v = a.get(k)
                if not isinstance(v, str) or not v.strip():
                    continue
                try:
                    sb.check_path(v)
                except SecurityInterceptError as e:
                    return False, str(e)
            return True, ""
        for k in PATH_ARG_KEYS:
            v = a.get(k)
            if not isinstance(v, str) or not v.strip():
                continue
            try:
                sb.check_path(v)
            except SecurityInterceptError as e:
                return False, str(e)
    except Exception:
        # 只对"校验器自己出错"放行：拦截判定本身是 fail-closed（上面直接 False）。
        # 反过来拦的话，一个参数类型意外就会让所有工具调用全废。
        return True, ""
    return True, ""
