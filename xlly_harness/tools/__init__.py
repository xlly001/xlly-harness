"""tools 包初始化：集中加载全部内置工具模块。

[2026-09-28 fix] 本源码包分发时缺失了原 tools/__init__.py，导致
`from ..tools import load_builtin` 的 10 处调用
（server/app.py、server/routes_chat.py、server/routes_quick.py、
server/routes_web.py、boot/health.py、boot/daemon 相关链路、
mcp/server.py、scheduler/runner.py、growth/queue.py、tools/self_upgrade.py）
在运行时 ImportError。现按调用方约定重建：

- load_builtin() 幂等，可重复调用（server/routes_web.py 注释明确要求）；
- 逐模块 try-import，单个模块失败不影响其余工具，失败清单记录在
  返回值 failed 字典中并打印警告；
- registry.py 是注册表本体，不参与自动扫描加载。
"""

import os
import sys
from copy import deepcopy as _deepcopy
import threading

# 是否已完整执行过一轮加载（幂等开关）
_LOADED = False
# 已成功 import 过的模块名集合（增量补注册用：只补新出现的，不重复加载）
_LOADED_MODULES = set()
# 最近一次加载结果缓存，供重复调用时原样返回
_LAST_RESULT = {"loaded": [], "new": [], "failed": {}, "tools": 0}

# ── 渐进加载（[2026-10-16] 用户要求"提升首次加载速度、改成不断加载、优先用户为主"）──
# _LOAD_LOCK  : **非阻塞**抢锁 —— 抢不到说明别人在加载，本次调用立刻返回、绝不排队
# _READY      : 首次完整加载完成的信号（只有"真要发工具请求"那一轮等它）
# _LOADING    : 是否正在后台加载（界面可据此显示"工具加载中"，不阻塞）
_LOAD_LOCK = threading.Lock()
_READY = threading.Event()
_LOADING = False

# 自动加载时跳过的模块名
_SKIP = {"registry", "__init__"}


def _tool_module_names():
    """扫描 tools/ 目录，返回全部工具模块名（不含扩展名）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    names = []
    for f in sorted(os.listdir(here)):
        if not f.endswith(".py"):
            continue
        base = f[:-3]
        if base in _SKIP or base.startswith("_"):
            continue
        names.append(base)
    # 追加 capabilities 下的工具模块
    pkg_root = os.path.dirname(here)          # .../xlly_harness
    pkg_name = os.path.basename(pkg_root)     # xlly_harness
    cap_dir = os.path.join(pkg_root, "capabilities")
    if os.path.isdir(cap_dir):
        for root, dirs, files in os.walk(cap_dir):
            dirs[:] = [d for d in dirs if d != "__pycache__" and not d.startswith("_")]
            for f in files:
                if f == "tools.py" or f.endswith("_tools.py"):
                    full = os.path.join(root, f)
                    rel = os.path.relpath(full, pkg_root)   # capabilities/tasks/tools.py
                    mod = pkg_name + "." + rel[:-3].replace(os.sep, ".")
                    names.append(mod)
    # [2026-10-03 新增 · P2] tools/ 下的平台子包（linux / macos）。
    # 原来只扫 tools/ 单层 .py，所以 tools/linux/desktop.py 永远不会被加载。
    # 仿照上面 capabilities 的写法补一段：只加不改，不动既有逻辑。
    #
    # [2026-10-13 修·审计发现] 这里原来是**硬编码的 `for sub in ("linux", "macos")`** ——
    # 将来再加一个平台（比如 tools/termux/、tools/android/），工具文件就在那儿、
    # 却**永远不会被加载**，而且没有任何报错（正是本项目最恨的"能力在、链路不在"）。
    # 改成通用扫描：tools/ 下**任何**子包都扫（跳过 __init__/__pycache__/下划线开头）。
    # 现有行为不变（linux 照旧、macos 建了也自动生效）。
    for sub in sorted(os.listdir(here)):
        sub_dir = os.path.join(here, sub)
        if not os.path.isdir(sub_dir) or sub.startswith("_") or sub == "__pycache__":
            continue
        for f in sorted(os.listdir(sub_dir)):
            if not f.endswith(".py") or f == "__init__.py" or f.startswith("_"):
                continue
            rel = os.path.join("tools", sub, f)
            mod = pkg_name + "." + rel[:-3].replace(os.sep, ".")
            if mod not in names:
                names.append(mod)
    return names


def load_builtin(verbose=False):
    """导入全部内置工具模块，触发各模块 @tool 注册。幂等。

    [2026-10-16 改·渐进加载] 允许**后台**加载：如果已有线程正在加载，
    本次调用立刻返回现状、**绝不阻塞**调用方。
    由来（用户要求"提升首次加载速度、优先用户为主"）：这几步要 import 119 个模块、
    注册 553 个工具（实测 1~4 秒），原来卡在服务开始监听之前 —— 用户必须先等它跑完。
    现在服务先起、界面先可用，工具在后台补齐；**真正要用工具的那一轮**
    由 `ensure_loaded()` 兜住（那是唯一该等的地方）。

    返回 {"loaded": [模块名...], "failed": {模块名: 错误摘要},
          "tools": 注册表当前工具总数, "loading": 是否仍在后台加载}
    """
    global _LOADED, _LAST_RESULT, _LOADING

    import importlib
    from . import registry  # 显式触发注册表初始化
    from . import render_tool  # noqa

    if not _LOAD_LOCK.acquire(blocking=False):
        # 别人正在加载：如实回报"进行中"，让调用方先干别的（不阻塞、不重复加载）
        return {"loaded": sorted(_LOADED_MODULES), "new": [], "failed": {},
                "tools": len(registry.TOOL_MAP), "loading": True}
    _LOADING = True
    try:
        # 增量：只 import 还没加载过的模块。已在 sys.modules 里的 import
        # 是命缓存，几乎零成本，所以每次重扫目录是安全的。
        new_loaded, failed = [], {}
        for name in _tool_module_names():
            if name in _LOADED_MODULES:
                continue
            try:
                if "." in name:
                    importlib.import_module(name)
                else:
                    importlib.import_module("." + name, __package__)
                _LOADED_MODULES.add(name)
                new_loaded.append(name)
            except Exception as e:
                # 失败的模块不进 _LOADED_MODULES，下次调用会再试一次
                failed[name] = f"{type(e).__name__}: {e}"
                print(f"[tools] 模块 {name} 加载失败：{e}", file=sys.stderr)

        _LAST_RESULT = {
            "loaded": sorted(_LOADED_MODULES),
            "new": new_loaded,
            "failed": failed,
            "tools": len(registry.TOOL_MAP),
            "loading": False,
        }
        _LOADED = True

        if verbose:
            extra = f"（本次新增 {len(new_loaded)} 个）" if new_loaded else ""
            print(f"[tools] 累计加载 {len(_LOADED_MODULES)} 个模块{extra}，"
                  f"注册 {len(registry.TOOL_MAP)} 个工具，"
                  f"失败 {len(failed)} 个")

        return _deepcopy(_LAST_RESULT)
    finally:
        _LOADING = False
        _LOAD_LOCK.release()
        _READY.set()


def is_loading():
    """是否仍在后台加载（给界面显示"工具加载中"用，不阻塞）。"""
    return bool(_LOADING)


def ensure_loaded():
    """保证内置工具至少完整加载过一次。幂等。

    [2026-10-09 新增] 为什么需要它：判断"注册表能不能用"不能看 TOOL_MAP 空不空。
    CLI 前端进程经常因为别的代码路径顺手 import 了一两个工具模块（实测 sandbox
    带来 approval_gate + emergency_stop），TOOL_MAP 就**非空但不完整**了 ——
    只判空的守卫会直接从旁边走过去，子 agent 依旧拿不到 read_file / run_shell，
    三个模式继续空转（用户看到第二轮"还是不行"就是栽在这里）。
    真正的判据是"完整加载过没有"，也就是本模块的 _LOADED。

    [2026-10-16 改·渐进加载] 这里是**唯一允许等待**的地方：后台正在加载就等它
    （有上限，超时如实返回 False，让调用方按现状处理）；没有人在加载就自己加载。

    失败不抛：返回 False，注册表现状照旧（调用方自己决定怎么处理）。
    """
    global _LOADED
    if _LOADED:
        return True
    if _LOADING:
        # 后台加载中：等它。这是"用户那一轮"该付的等待，别的地方都不该等。
        _READY.wait(30.0)
        return bool(_LOADED)
    try:
        load_builtin()
    except Exception as e:                                   # noqa: BLE001
        print(f"[tools] ensure_loaded 失败：{type(e).__name__}: {e}",
              file=sys.stderr)
        return False
    return bool(_LOADED)
