"""safety/gates.py — D4.6 权限闸门单点收口。

计划 D4.6 判据：「`safety/gates.py` 单点收口（权限/模式/风险）」。

所有「该不该放行」的裁决汇到 `gate()` 一个函数：
  1. 权限层  `permission.decide(tool_name, args)` -> allow/confirm
             （内部已含 sentinel 语义复核；D4.6 起 sentinel 永不判 safe，
              复核只降一级、保留一道确认——见 sentinel.evaluate 注释）。
  2. 模式层  plan 模式激活时，**读工具**的目标路径必须落在工作区内
             （workspace.resolve == ALLOW）；区外一律 confirm（fail-closed）。
             写工具在 plan 模式下由既有 `write_allowed=False` 机制拦截，
             gate 不重复接。
  3. 风险层  危险命令的语义复核已在 permission 裁决链内完成，gate 只透传。

上层（工具包装 / server / CLI）只调 gate()，不许各自拼裁决——
新判据只允许加在这一个函数里，否则又是"四处各接一次、漏一处就裸奔"。
"""
from __future__ import annotations

from . import permission as _perm
from . import workspace as _ws


def _plan_active(mode=None) -> bool:
    """当前是否处于计划模式。mode 显式传入优先；否则懒读模式状态。"""
    if mode:
        return str(mode).strip().lower() == "plan"
    try:
        from ..modes import state as _ms
        return "plan" in list(_ms.apply_stack() or [])
    except Exception:                                         # noqa: BLE001
        return False


#: 读工具参数里常见的目标路径键（resolve 用，覆盖 read_file/list_dir/
#: glob/grep/shell 只读等）。列表型参数（path_list/files）逐个检查。
_PATH_KEYS = ("path", "file", "filename", "dir", "directory", "pattern")


def _iter_paths(args):
    """从工具参数里取路径候选。非字符串/不可遍历的跳过，绝不抛。"""
    if not isinstance(args, dict):
        return
    for k, v in args.items():
        if not isinstance(k, str):
            continue
        low = k.lower()
        if not any(key in low for key in _PATH_KEYS):
            continue
        if isinstance(v, str) and v.strip():
            yield v.strip()
        elif isinstance(v, (list, tuple)):
            for item in v:
                if isinstance(item, str) and item.strip():
                    yield item.strip()


def gate(tool_name, args=None, mode=None) -> dict:
    """单点裁决。返回 dict（同 permission.decide 的形状）：
    {action: allow|confirm, level, risk, dev, reason[, mode_gate]}。

    - 非 plan 模式 -> 原样走 permission.decide（风险层在链内）。
    - plan 模式 + 读工具 -> 路径逐个过 workspace.resolve；任一非 ALLOW
      即 confirm（计划模式·读操作限制在工作区内），fail-closed。
    - plan 模式 + 写工具 -> 由 permission.decide 的既有写拦截兜底
      （若某写工具漏进 plan，这里至少不会放行读）。
    """
    args = args or {}
    tool = str(tool_name or "")

    if _plan_active(mode):
        if _perm.is_readonly(tool):
            for p in _iter_paths(args):
                try:
                    verdict, reason = _ws.resolve(p, op="read")
                except Exception as _e:                       # noqa: BLE001
                    verdict, reason = _ws.DENY, f"路径校验异常：{_e}"
                if verdict != _ws.ALLOW:
                    return {
                        "action": "confirm",
                        "level": _perm.get_level(),
                        "risk": "caution",
                        "dev": False,
                        "mode_gate": "plan",
                        "reason": (f"计划模式·读操作限制在工作区内："
                                   f"{p} —— {reason}"),
                    }
        # plan 模式的写拦截走 permission 既有链路（write_allowed=False
        # 由模式运行时在更上层拦；decide 对写工具仍可能 confirm，不越权）。

    return _perm.decide(tool, args)
