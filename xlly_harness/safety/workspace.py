"""工作区边界（满分计划 D4.2）——所有文件类工具路径的唯一裁决入口。

职责
----
对一次文件操作的目标路径回答三选一：
    allow   —— 目标在工作区内或命中显式 allowed_roots，直接放行；
    confirm —— 目标在边界模糊区（默认读类操作），由上层决定是否询问；
    deny    —— 目标工作区外 / 命中 deny_roots / 命中永久禁区，必须拒绝。

与既有权力的关系
----------------
- 不做风险分级（那是 safety/classifier）、不做权限档位（那是 safety/permission），
  只回答「这个路径能不能碰」—— 三者正交，可分别演进。
- 不执行任何文件操作，不删改文件；本模块只做解析与判定。
- 只产出结论与理由；执行在 tools/registry 与 tools/files。

关键语义
--------
- 默认根 = STATE["cwd"]（agent 认定的工作目录），退化为进程 cwd ——
  与 tools/files._workspace()、tools/shell.abs_path() 的既有口径一致。
- 判定一律基于 os.path.realpath（Windows 下经 GetFinalPathNameByHandle 可解
  junction/符号链接/8.3/大小写；Python realpath 在 Windows 上解 8.3 与链接），
  不信任用户输入的原始字符串。
- 永久禁区（任何配置都无法打开）：仓库 .git 目录、.xlly-key、secrets.toml、
  auto_approve 日志 —— 计划 D4.1 的承诺在这里收口。
- TOCTOU：写操作返回 allow 后，调用方应再以 os.stat 复核最终路径的
  st_dev/st_ino（Windows 可经 GetFinalPathNameByHandle 拿最终路径再比）；
  本模块提供 `final_path()` 辅助。真正的"打开后复核"在调用方打开句柄后做。
- fail-closed：解析失败、未知平台、配置异常一律 deny —— 宁可不放行，不可误放。
"""
from __future__ import annotations

import os
import re
import sys
from typing import List, Optional, Tuple

# ---------------------------------------------------------------------------
# 常量与结果类型
# ---------------------------------------------------------------------------

ALLOW = "allow"
CONFIRM = "confirm"
DENY = "deny"

# 永久禁区：命中即 deny，任何配置不能打开。
# 匹配路径中**任意一段**为禁区名（如 .git、.git/config、a/secrets.toml/b 都拒）。
_FORBIDDEN_NAMES = (
    ".git",
    ".xlly-key",
    "secrets.toml",
    "auto_approve.log",
)
_FORBIDDEN_NAME_RE = re.compile(
    r"(?:^|[/\\])(?:%s)(?:[/\\]|$)" % "|".join(re.escape(n) for n in _FORBIDDEN_NAMES),
    re.IGNORECASE,
)

# 特殊 Windows 前缀：UNC、盘符、卷路径
_WIN_UNC = re.compile(r"^[\\/]{2}")
_WIN_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")

# 默认配置（模块级，可被 configure() 覆盖）
_defaults = {
    "allowed_roots": [],          # 额外允许的绝对路径（realpath 后比较）
    "deny_roots": [],             # 额外拒绝的绝对路径（realpath 后比较）
    "outside_workspace": "confirm",  # deny|confirm|allow
    # confirm：工作区外写操作在有交互通道时需确认、无人值守时放行
    #          （既满足边界保护，又不打断后台/定时/MCP 自动化）；
    #          永久禁区与 deny_roots 在任何模式下都硬拒。
    "forbid_hidden": True,        # 工作区内也拒绝 .git 等禁区
}


class WorkspaceError(Exception):
    """路径裁决异常：判定失败（fail-closed）时抛出。"""


def configure(**kw) -> None:
    """用配置覆盖默认值。只接受白名单键，未知键忽略。"""
    for k, v in kw.items():
        if k in _defaults:
            _defaults[k] = v


def _norm(p: str) -> str:
    """规范化：绝对化 + normpath + realpath。

    realpath 在 Windows 上会把 8.3 短名、junction、符号链接解析到最终目标，
    这是防「看起来在区内、实际在区外」的关键一步。解析失败时回退 normpath。
    """
    try:
        ap = os.path.abspath(os.path.normpath(str(p)))
        return os.path.realpath(ap)
    except Exception:
        return os.path.abspath(os.path.normpath(str(p)))


def _default_root() -> str:
    """默认工作区根：**本回合** cwd（turn_context），退化 STATE["cwd"]，再退化进程 cwd。

    [2026-10-25 回合隔离] 原来只读全局 STATE["cwd"]：并发回合里 B 回合一开跑就把
    边界换成 B 的目录，A 回合的工具随即被判成「工作区外」——安全边界也被污染。
    先取回合上下文；未绑定时与旧行为逐字节一致。
    """
    try:
        from .. import turn_context as _tc
        c = _tc.get("cwd")
        if c:
            return _norm(c)
    except Exception:
        pass
    try:
        from ..state import STATE
        c = STATE.get("cwd")
        if c:
            return _norm(c)
    except Exception:
        pass
    return _norm(os.getcwd())


def _is_within(child: str, parent: str) -> bool:
    """child 是否位于 parent 之内（含相等）。跨盘/异常返回 False。

    注意：Windows 上 os.path.commonpath 保留传入路径的大小写原样，
    而 normcase 会统一小写 —— 必须对两侧都 normcase 再比，否则
    8.3 短名 / 大小写混合输入会永远判为「不在区内」。
    """
    try:
        cp = os.path.commonpath([child, parent])
        return os.path.normcase(cp) == os.path.normcase(parent)
    except Exception:
        return False


def _is_forbidden(p: str) -> bool:
    """永久禁区判定：realpath 后的路径命中禁区名即 deny。"""
    return bool(_FORBIDDEN_NAME_RE.search(p))


def _classify(p: str, op: str, root: str) -> Tuple[str, str]:
    """核心判定：返回 (verdict, reason)。

    op: "read" | "write" | "list" | "shell"
    """
    # 1) 永久禁区
    if _is_forbidden(p):
        return DENY, "目标位于永久禁区（.git/.xlly-key/secrets/auto_approve）"

    # 2) 显式 deny_roots（优先级高于 allowed_roots）
    for d in _defaults["deny_roots"]:
        if _is_within(p, _norm(d)):
            return DENY, "目标命中配置 deny_roots"

    # 3) 工作区内
    if _is_within(p, root):
        return ALLOW, "目标在工作区内"

    # 4) 显式 allowed_roots（工作区外的例外白名单）
    for a in _defaults["allowed_roots"]:
        if _is_within(p, _norm(a)):
            return ALLOW, "目标命中配置 allowed_roots"

    # 5) 工作区外 —— 按 op 与 outside_workspace 配置裁决
    mode = str(_defaults["outside_workspace"]).lower()
    if mode == "allow":
        return ALLOW, "工作区外（配置 outside_workspace=allow）"
    if mode == "confirm":
        return CONFIRM, "工作区外（配置 outside_workspace=confirm）"
    # deny 及一切未知名：fail-closed
    return DENY, "目标在工作区外（配置 outside_workspace=deny）"


def resolve(path, op="read", root=None) -> Tuple[str, str]:
    """对外裁决入口：返回 (verdict, reason)。

    path 可为 str 或 Path。root 缺省用默认工作区根。
    任何异常一律返回 (DENY, 原因)，绝不放行。
    """
    try:
        p = _norm(path)
        if root is None:
            # [2026-10-23 D4.6 修] 缺省 root 必须同样过 _norm：Windows 8.3
            # 短名下 STATE["cwd"]/进程 cwd 可能是 ADMINI~1 短名，而路径已被
            # _norm 展开成长名，commonpath 失配会把工作区内判成区外。
            # 此前显式传 root 的路径走 else 分支有归一，所以边界测试没暴露。
            root = _norm(_default_root())
        else:
            root = _norm(root)
        return _classify(p, op, root)
    except Exception as e:
        return DENY, "路径裁决失败（fail-closed）：%s" % e


def check(path, op="read", root=None) -> None:
    """裁决 + 抛异常：非 allow 一律 WorkspaceError。"""
    verdict, reason = resolve(path, op, root)
    if verdict != ALLOW:
        raise WorkspaceError(reason)


def final_path(path) -> str:
    """返回操作系统认可的最终路径（用于写后 TOCTOU 复核）。

    Windows：GetFinalPathNameByHandle 需要句柄，这里给基于 realpath 的近似；
    调用方若持有句柄，可自行用 os.fstat(st_dev/st_ino) 与写前快照比对。
    """
    return _norm(path)


def safe_stat_sig(path) -> Optional[Tuple[int, int]]:
    """返回 (st_dev, st_ino) 作为 TOCTOU 复核签名；失败返回 None。

    写入前取一次、写入后（或打开句柄后）再取一次，两者不同即存在竞态。
    """
    try:
        st = os.stat(_norm(path))
        return (st.st_dev, st.st_ino)
    except Exception:
        return None


def workspace_root() -> str:
    """当前生效的工作区根（供诊断/测试）。"""
    return _default_root()


# ---------------------------------------------------------------------------
# 调试辅助
# ---------------------------------------------------------------------------

def _selfcheck() -> str:
    """模块自检：返回一段诊断文本，供 `xlly doctor` / 测试调用。"""
    root = _default_root()
    lines = [
        "workspace: %s" % root,
        "outside_workspace=%s" % _defaults["outside_workspace"],
        "allowed_roots=%s" % _defaults["allowed_roots"],
        "deny_roots=%s" % _defaults["deny_roots"],
    ]
    return "\n".join(lines)
