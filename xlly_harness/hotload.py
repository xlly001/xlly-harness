"""热加载内核：让每一轮对话都能自动吃进新功能，不用重启 xlly。

监控四类来源，按「mtime + 文件大小」指纹比对，只重载真正变过的：

  1. 内置工具模块   xlly_harness/tools/*.py、xlly_harness/capabilities/**/[tools|x_tools].py
  2. 外部插件       ~/.xlly_harness/plugins/*.py（新写一个 .py 就算新功能）
  3. 配置文件       ~/.xlly_harness/config.toml（改完立即生效）
  4. 技能库         skills/ 每次读盘，无需缓存失效，状态里一并报告

设计要点：
  - 幂等：没变就什么都不做，一轮对话的额外开销只是几十次 stat（毫秒级）
  - 安全：重载前先备份该模块注册的工具，模块炸了就原样还原，旧功能不会丢
  - 归属清晰：靠 registry 的 _TOOL_OWNER 记录工具属于哪个模块，才能精确卸载
  - 冷启动：首次扫描只对「未加载过」的模块/插件执行加载，不重复跑已加载模块
  - 可关：配置 [hotload] enabled=false 即可停用；cooldown 控制扫描间隔

入口：
  tick()            每轮对话调用（loop.run_agent 里已挂），轻量、带冷却
  scan_and_reload() 真正干活的一层
  status()          查看看过哪些文件、加载过什么、有没有错误
"""

import importlib
import importlib.util
import os
import sys
import threading
import time
from copy import deepcopy as _deepcopy
import types
from .quiet import note as _qnote

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_PKG_NAME = os.path.basename(_PKG_DIR)

# 这些模块不参与「常规」热加载：注册表本体、包入口、本模块自身
# hotload 自身走另一条通道 —— 内核自举（见 _self_check）
_SKIP_BASES = {"__init__", "registry", "hotload"}
# 内核自举：本模块路径、上次指纹、要继承的运行时状态
_SELF_PATH = os.path.join(_PKG_DIR, "hotload.py")
_SELF_KEY = None
_SELF_SRC = None     # 上次注入的源码文本，用于清理已删除的定义
_SELF_STATE = ("_FP", "_SEEDED", "_LAST_TICK", "_STATS", "_SELF_KEY")
# 插件模块统一加前缀，避免和内置 tools 模块重名互相踩踏
_PLUGIN_PREFIX = "xlly_plugin_"

_LOCK = threading.RLock()
# path -> {"key": (mtime_ns, size), "mod": 模块名, "kind": tool/plugin/config}
_FP = {}
_SEEDED = False
_LAST_TICK = 0.0
_STATS = {
    "ticks": 0,          # tick 次数
    "reloads": 0,        # 累计重载次数
    "added_total": 0,    # 累计新加载模块数
    "tools_total": 0,    # 累计新注册工具数
    "bootstraps": 0,     # 内核自举次数（hotload 把新版的自己换上来）
    "last": None,        # 最近一次结果摘要
    "errors": [],        # 最近错误（最多留 20 条）
}


# ── 配置 ──────────────────────────────────────────────

def _settings():
    """读 [hotload] 段配置，缺省全开。"""
    try:
        from . import config as _c
        h = (_c.CFG or {}).get("hotload", {}) or {}
    except Exception:
        h = {}
    try:
        cooldown = float(h.get("cooldown", 1.0) or 1.0)
    except Exception:
        cooldown = 1.0
    return {
        "enabled": bool(h.get("enabled", True)),
        "cooldown": max(0.0, cooldown),
        "auto_unlock": bool(h.get("auto_unlock", True)),
        "watch_config": bool(h.get("watch_config", True)),
        "max_per_tick": int(h.get("max_per_tick", 40) or 40),
    }


# ── 扫描目标 ──────────────────────────────────────────

def _tool_targets():
    """内置工具模块 -> [(绝对路径, 模块名)]。

    [2026-10-13 修·审计发现] 平台子包（`tools/linux/`、将来的 `tools/macos/`）原来
    **不在扫描范围内**：`load_builtin()` 会在启动时按 `xlly_harness.tools.linux.desktop`
    把它们导进来，而这里只扫 `tools/*.py` 顶层 —— 于是改 `tools/linux/desktop.py`
    之后热加载**永远发现不了它**，磁盘上是新代码、跑的还是旧的
    （正是这个文件开头那段注释要解决的"明明修好了却还在截断"）。
    `_short()` 早就把 `xlly_harness.tools.linux.desktop` 显示成 `linux/desktop`，
    说明模块名路径本来就是这么设计的，只是这里漏了一段扫描。
    """
    out = []
    d = os.path.join(_PKG_DIR, "tools")
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if not f.endswith(".py") or f.startswith("_"):
                continue
            base = f[:-3]
            if base in _SKIP_BASES:
                continue
            out.append((os.path.join(d, f), f"{_PKG_NAME}.tools.{base}"))
        # 平台子包：与 tools/__init__.py 的 _tool_module_names() 同一口径
        # （那边 2026-10-13 也从硬编码 ("linux","macos") 改成了通用扫描）
        for sub in sorted(os.listdir(d)):
            sub_dir = os.path.join(d, sub)
            if not os.path.isdir(sub_dir) or sub.startswith("_") \
                    or sub == "__pycache__":
                continue
            for f in sorted(os.listdir(sub_dir)):
                if not f.endswith(".py") or f.startswith("_") or f == "__init__.py":
                    continue
                out.append((os.path.join(sub_dir, f),
                            f"{_PKG_NAME}.tools.{sub}.{f[:-3]}"))
    cap = os.path.join(_PKG_DIR, "capabilities")
    if os.path.isdir(cap):
        for root, dirs, files in os.walk(cap):
            dirs[:] = [x for x in dirs
                       if x != "__pycache__" and not x.startswith("_")]
            for f in sorted(files):
                if f != "tools.py" and not f.endswith("_tools.py"):
                    continue
                full = os.path.join(root, f)
                rel = os.path.relpath(full, _PKG_DIR)[:-3].replace(os.sep, ".")
                out.append((full, f"{_PKG_NAME}.{rel}"))
    return out


# CLI 渲染层：只做渲染、不持有 REPL 状态，原地重载是安全的。
# [2026-09-30] 加进来是为了「改配色/换行/表格不用重启」——
# 之前这类改动磁盘上已是新代码，在跑的进程却还是旧的，
# 用户会看到「明明修好了却还在截断」。
# [2026-10-04] 加 setup：设置界面（向导/全部设置/人格菜单）同样是纯函数
# 模块，不持有 REPL 状态，重载安全。之前它不在名单里，改完设置界面必须
# 重启客户端才看得到，改一次等一次。
_UI_BASES = ("rich_advanced", "rich", "output_util", "render", "md_fix",
             "color", "setup")


def _ui_targets():
    """CLI 渲染层模块 -> [(绝对路径, 模块名)]。"""
    out = []
    d = os.path.join(_PKG_DIR, "cli")
    for base in _UI_BASES:
        f = os.path.join(d, base + ".py")
        if os.path.isfile(f):
            out.append((f, f"{_PKG_NAME}.cli.{base}"))
    return out


def _plugin_targets():
    """插件目录里的 .py -> [(绝对路径, 模块名)]。"""
    try:
        from . import config as _c
        d = _c.PLUGIN_DIR
    except Exception:
        return []
    if not os.path.isdir(d):
        return []
    out = []
    for f in sorted(os.listdir(d)):
        if not f.endswith(".py") or f.startswith("_"):
            continue
        out.append((os.path.join(d, f), _PLUGIN_PREFIX + f[:-3]))
    return out


def _config_path():
    try:
        from . import config as _c
        return os.path.join(_c.ROOT_DIR, "config.toml")
    except Exception:
        return None


def _stat_key(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _short(modname):
    """模块名缩略显示：插件去前缀，内置模块去包名。"""
    if not modname:
        return "?"
    if modname.startswith(_PLUGIN_PREFIX):
        return "插件:" + modname[len(_PLUGIN_PREFIX):]
    if modname.startswith(_PKG_NAME + ".tools."):
        return modname[len(_PKG_NAME) + 7:]
    if modname.startswith(_PKG_NAME + "."):
        return modname[len(_PKG_NAME) + 1:].replace(".", "/")
    return modname


# ── 加载单元 ──────────────────────────────────────────

def _purge_pyc(path):
    """删掉源文件对应的 .pyc 缓存。

    [2026-09-29 fix] Python 的字节码缓存按「源文件 mtime(秒) + 文件大小」
    校验。改字符串常量、改数字（尺寸不变）又在同一秒内完成时，缓存判定
    「没变」，于是 exec 的还是旧代码 —— 表现就是 hotload 明明报了重载，
    实现却纹丝不动。重载前主动清掉缓存，从根上避免这件事。
    """
    try:
        c = importlib.util.cache_from_source(path)
    except Exception:
        return
    try:
        if os.path.exists(c):
            os.remove(c)
    except OSError:
        pass


def _load_module(path, modname, kind):
    """按文件路径加载或重载一个模块。插件一律重新 exec（覆盖 sys.modules）。

    [2026-09-29 fix] 插件改为「读源码 -> compile -> exec」，彻底不碰
    __pycache__。之前用 spec.loader.exec_module，同秒同尺寸改写会被旧
    .pyc 蒙混过关，热加载看起来成功、实际还是旧实现。
    """
    _purge_pyc(path)
    if kind == "plugin":
        with open(path, "rb") as f:
            src = f.read()
        mod = types.ModuleType(modname)
        mod.__file__ = path
        mod.__loader__ = None
        mod.__package__ = ""
        mod.__spec__ = None
        sys.modules[modname] = mod
        exec(compile(src, path, "exec"), mod.__dict__)
        return mod
    old = sys.modules.get(modname)
    if old is not None:
        return importlib.reload(old)
    return importlib.import_module(modname)


def _reload_one(path, modname, kind):
    """重载单个模块。失败自动还原旧工具，绝不让已有功能消失。

    返回 {"ok": bool, "mod": 模块名, "tools": [新工具名], "error": 错误}
    """
    from .tools import registry

    # [2026-10-23 D4.5] 插件信任门：加载插件（执行任意代码）前先验签名。
    # 未通过 -> 拒绝加载并隔离（记 errors、跳过本插件，不影响其它模块）。
    # 没配 [plugins] hmac_secret 时 verify 恒过，行为与旧版一致。
    if kind == "plugin":
        try:
            from . import plugin_state as _ps
            _ok, _why = _ps.verify_plugin(path)
        except Exception as _e:
            _ok, _why = False, f"{type(_e).__name__}: {_e}"
        if not _ok:
            msg = f"信任校验未通过：{_why}"
            _STATS["errors"].append({"mod": modname, "error": msg,
                                     "at": time.strftime("%m-%d %H:%M:%S")})
            del _STATS["errors"][:-20]
            return {"ok": False, "mod": modname, "tools": [], "error": msg,
                    "kept": []}

    owned = registry.tools_of_module(modname)
    snap = registry.snapshot(owned)
    if owned:
        registry.remove_tools(owned)

    registry.set_loading_module(modname)
    try:
        mod = _load_module(path, modname, kind)
        if kind == "plugin":
            reg = getattr(mod, "register", None)
            if callable(reg):
                reg(registry.tool)
            elif not registry.tools_of_module(modname):
                raise RuntimeError("插件没有 register(tool) 也没有注册任何工具")
    except Exception as e:
        registry.set_loading_module(None)
        registry.restore(snap)
        msg = f"{type(e).__name__}: {e}"
        _STATS["errors"].append({"mod": modname, "error": msg,
                                 "at": time.strftime("%m-%d %H:%M:%S")})
        del _STATS["errors"][:-20]
        return {"ok": False, "mod": modname, "tools": [], "error": msg,
                "kept": owned}
    finally:
        registry.set_loading_module(None)

    return {"ok": True, "mod": modname,
            "tools": registry.tools_of_module(modname), "error": "",
            "previous": owned}


def _reload_config():
    """配置文件热加载：重读 config.toml 并 apply。"""
    from . import config as _c
    from . import config_loader
    cfg = config_loader.load()
    _c.apply(cfg)
    return True


# ── 内核自举 ──────────────────────────────────────────

def _src_names(src):
    """粗略提取源码里的绑定名（函数/类/赋值/import）。

    只用于「源码里被删掉的定义，也从模块里清掉」，所以宁多勿少：
    多收集的名字在 pop 时是空操作，少收集才会漏删。
    """
    names = set()
    if not src:
        return names
    import ast
    try:
        tree = ast.parse(src)
    except Exception:
        return names
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                names.add((a.asname or a.name).split(".")[0])
    return names


def _self_check():
    """hotload 改了自己也能生效 —— 延迟自替换。

    为什么不能 importlib.reload：reload 重跑模块级代码，可当前调用栈还在
    旧模块里；而且 _SKIP_BASES 故意把 hotload 排除在常规扫描之外。
    这里的做法是：
      1. 新源码 compile 后先在隔离命名空间 exec 一遍，坏代码挡在门外，
         完全不碰真模块；
      2. 校验通过再 exec 进模块自身的 __dict__ —— 新函数拿到的 __globals__
         就是模块字典本身，状态天然同步，不会出现「新旧两份 globals 各存
         一份 _FP」的错位；
      3. 注入后把指纹缓存、统计、锁这些运行时状态盖回去。

    本帧继续用旧代码跑完，下一次 tick 跑的就是新实现。
    返回 None = 无需自举或自举成功；返回字符串 = 失败原因。
    """
    global _SELF_KEY

    key = _stat_key(_SELF_PATH)
    if key is None:
        return None
    if _SELF_KEY is None:
        _SELF_KEY = key            # 首次登记指纹，不触发
        return None
    if key == _SELF_KEY:
        return None

    try:
        with open(_SELF_PATH, "rb") as f:
            src = f.read()
        code = compile(src, _SELF_PATH, "exec")
        _purge_pyc(_SELF_PATH)
        probe = {"__name__": __name__, "__file__": _SELF_PATH,
                 "__package__": __package__, "__builtins__": __builtins__}
        exec(code, probe)          # 试跑，坏代码碰不到真模块
    except Exception as e:
        return f"{type(e).__name__}: {e}"   # 不更新指纹，下轮还会再试

    mod = sys.modules.get(__name__)
    if mod is None:
        return None
    g = mod.__dict__
    name_fn = probe.get("_src_names")
    old_src = g.get("_SELF_SRC")
    saved = {k: g[k] for k in _SELF_STATE if k in g}
    saved.setdefault("_LOCK", g.get("_LOCK", _LOCK))
    try:
        exec(code, g)              # 正式注入：新函数直绑模块字典
        if name_fn:
            # 源码里删掉的定义，模块里也清掉，别留幽灵
            keep = set(name_fn(src)) | set(_SELF_STATE)
            keep |= {"_LOCK", "_SELF_SRC", "_SELF_PATH"}
            for nm in set(name_fn(old_src)) - keep:
                if not nm.startswith("__"):
                    g.pop(nm, None)
    except Exception as e:
        g.update(saved)            # 半途炸了就尽量还原
        return f"注入失败 {type(e).__name__}: {e}"
    g.update(saved)                # 状态保回来
    g["_SELF_SRC"] = src
    g["_SELF_KEY"] = key
    st = g.get("_STATS")
    if isinstance(st, dict):
        st["bootstraps"] = int(st.get("bootstraps", 0)) + 1
    return None


# ── 主流程 ────────────────────────────────────────────

def _empty(reason, summary=""):
    return {"changed": [], "added": [], "reloaded": [], "removed": [],
            "failed": {}, "new_tools": [], "plugin_tools": [],
            "unlocked": [], "summary": summary,
            "reason": reason, "seeded": _SEEDED}


def _auto_unlock_new_tools(out, st, seeded):
    """新功能的工具默认自动解锁（插件作者写了就是要用的）。

    [2026-10-27 A3] 从 `scan_and_reload` 整段下沉，逐字迁移。
    冷启动首次批量扫描不解锁（否则等于偷偷全解锁，把工具上下文撑爆）；
    受限预设档位用**临时解锁**，回合结束由 registry.lock_transient() 收回。
    """
    if not (st["auto_unlock"] and out["new_tools"]):
        return
    try:
        from .tools import registry
        fresh = list(out["plugin_tools"])
        if seeded:
            fresh += list(out["new_tools"])
        fresh = sorted({n for n in fresh
                        if n not in registry.CORE_TOOLS})
        if fresh:
            _transient = False
            try:
                from . import config_loader as _cl
                _cur = ((_cl.load() or {}).get("current_preset") or "")
                _tier = ((_cl.PRESETS.get(_cur) or {})
                         .get("tools") or {}).get("tier")
                if _tier and _tier != "max":
                    _transient = True
            except Exception as _e:
                _qnote(_e, "hotload.py:490")
            try:
                registry.unlock(fresh, transient=_transient)
            except TypeError:
                registry.unlock(fresh)
            out["unlocked"] = fresh
    except Exception as e:
        out["failed"]["unlock"] = f"{type(e).__name__}: {e}"


def scan_and_reload(force=False, reason="auto"):
    """扫描并重载变化过的模块。force=True 时无视指纹全量重载。"""
    global _SEEDED

    with _LOCK:
        st = _settings()
        targets = {}
        for path, mod in _tool_targets():
            targets[path] = ("tool", mod)
        for path, mod in _plugin_targets():
            targets[path] = ("plugin", mod)
        for path, mod in _ui_targets():
            targets[path] = ("ui", mod)
        cp = _config_path()
        if st["watch_config"] and cp:
            targets[cp] = ("config", "@config")

        todo, removed, config_dirty = [], [], False
        for path, (kind, mod) in targets.items():
            key = _stat_key(path)
            if key is None:
                continue
            info = _FP.get(path)
            if info is None:
                _FP[path] = {"key": key, "mod": mod, "kind": kind}
                if kind == "config":
                    continue
                # 冷启动：已加载过的内置模块只登记指纹，不重复执行
                # [2026-09-29 fix] force=True 时这条要失效，否则「全量重载」一个模块都不重载
                if not force and not _SEEDED and kind in ("tool", "ui") and mod in sys.modules:
                    continue
                todo.append((path, kind, mod, "modified" if force else "added"))
            elif info["key"] != key or force:
                info["key"] = key
                info["mod"] = mod
                info["kind"] = kind
                if kind == "config":
                    config_dirty = True
                else:
                    todo.append((path, kind, mod, "modified"))

        for path in list(_FP.keys()):
            if path not in targets:
                info = _FP.pop(path)
                if info["kind"] not in ("config", "ui"):
                    removed.append((path, info["kind"], info["mod"]))

        out = _empty(reason)

        # 1. 文件被删 -> 摘掉它注册的工具
        if removed:
            from .tools import registry
            for path, kind, mod in removed:
                names = registry.tools_of_module(mod)
                if names:
                    registry.remove_tools(names)
                sys.modules.pop(mod, None)
                out["removed"].append(_short(mod))

        # 2. 配置热加载
        if config_dirty:
            try:
                _reload_config()
                out["changed"].append("配置")
                out["reloaded"].append("config.toml")
            except Exception as e:
                out["failed"]["config.toml"] = f"{type(e).__name__}: {e}"

        # 3. 模块热加载：插件优先（新功能重点），单轮限量防卡顿
        # [2026-09-29 fix] 原来直接 todo[:limit]，插件排最后会被整批砍掉，
        # 导致新写的插件第一次扫描根本不加载。
        limit = st["max_per_tick"]
        plugins = [t for t in todo if t[1] == "plugin"]
        others = [t for t in todo if t[1] != "plugin"]
        budget = max(0, limit - len(plugins))
        for path, kind, mod, how in plugins + others[:budget]:
            res = _reload_one(path, mod, kind)
            label = _short(mod)
            if res["ok"]:
                (out["added"] if how == "added" else out["reloaded"]).append(label)
                out["changed"].append(label)
                out["new_tools"].extend(res["tools"])
                if kind == "plugin":
                    out["plugin_tools"].extend(res["tools"])
            else:
                out["failed"][label] = res["error"]

        # 4. 新功能的工具默认自动解锁（插件作者写了就是要用的）。
        # 冷启动首次批量扫描不解锁；受限预设档位用临时解锁。见 helper。
        _auto_unlock_new_tools(out, st, _SEEDED)

        out["summary"] = _summary(out)
        _SEEDED = True
        _STATS["reloads"] += len(out["reloaded"]) + len(out["added"])
        _STATS["added_total"] += len(out["added"])
        _STATS["tools_total"] += len(out["new_tools"])
        _STATS["last"] = {"at": time.strftime("%m-%d %H:%M:%S"),
                          "summary": out["summary"] or "无变化",
                          "reason": reason}
        # [2026-09-30] 工具集合变了，context 里缓存的「固定开销（工具 schema
        # 字符数）」必须重算，否则占用率会拿旧值算，压缩触发时机失真。
        if out["new_tools"] or out["removed"] or out["added"] or out["reloaded"]:
            try:
                from .agent import context as _ctx
                _ctx.reset_fixed_cache()
            except Exception:
                _qnote(sys.exc_info()[1], "hotload:471")
                pass
        return out


def _summary(res):
    """一句话说明这次加载了什么，给对话里提示用。"""
    parts = []
    if res["added"]:
        parts.append("新加载 " + "、".join(res["added"][:5]))
    if res["reloaded"]:
        parts.append("重载 " + "、".join(res["reloaded"][:5]))
    if res["new_tools"]:
        parts.append("新工具 " + "、".join(sorted(set(res["new_tools"]))[:6]))
    if res.get("unlocked"):
        parts.append("已解锁 " + "、".join(res["unlocked"][:6]))
    if res["removed"]:
        parts.append("卸载 " + "、".join(res["removed"][:4]))
    if res["failed"]:
        parts.append("失败 " + "、".join(list(res["failed"])[:3]))
    return "；".join(parts)


def tick(force=False, reason="auto"):
    """每轮对话入口。轻量、带冷却、异常不外抛。

    返回结构同 scan_and_reload()；没有变化时 changed 为空列表。
    """
    global _LAST_TICK

    st = _settings()
    if not force and not st["enabled"]:
        return _empty("disabled")

    now = time.time()
    if not force and (now - _LAST_TICK) < st["cooldown"]:
        return _empty("cooldown")
    _LAST_TICK = now

    # 内核自举：先让改过的 hotload.py 自己顶上（延迟自替换）
    _boot_before = int(_STATS.get("bootstraps", 0))
    _boot_err = None
    try:
        _boot_err = _self_check()
    except Exception as e:
        _boot_err = f"{type(e).__name__}: {e}"

    try:
        res = scan_and_reload(force=force, reason=reason)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        _STATS["errors"].append({"mod": "-", "error": msg,
                                 "at": time.strftime("%m-%d %H:%M:%S")})
        del _STATS["errors"][:-20]
        return _empty(f"error: {msg}")
    _STATS["ticks"] += 1

    # 自举结果并入本轮摘要
    try:
        if _boot_err:
            res["failed"]["hotload.py 自举"] = _boot_err
        elif int(_STATS.get("bootstraps", 0)) > _boot_before:
            res["changed"].append("hotload.py(内核自举)")
            res["reloaded"].append("hotload.py")
            extra = "内核自举：hotload.py 已自替换"
            res["summary"] = (f"{res['summary']}；{extra}"
                              if res["summary"] else extra)
    except Exception:
        _qnote(sys.exc_info()[1], "hotload:538")
        pass

    # 增量补注册（2026-09-29）：hotload 的常规扫描只 reload「已加载过的」
    # 模块，管不到源码里「全新出现的」工具模块文件。这里顺手调一次
    # load_builtin（幂等 + 增量），把它扫到的新模块补进注册表，
    # 杜绝「源码加了工具、常驻进程却看不见」。
    try:
        from .tools import load_builtin as _lb_load
        _new_mods = list(_lb_load(verbose=False).get("new", []))
        if _new_mods:
            res["changed"].extend("内置模块:" + m for m in _new_mods)
            _extra2 = f"补注册 {len(_new_mods)} 个工具模块"
            res["summary"] = (f"{res['summary']}；{_extra2}"
                              if res["summary"] else _extra2)
    except Exception as e:
        try:
            res["failed"]["load_builtin 增量补注册"] = f"{type(e).__name__}: {e}"
        except Exception:
            _qnote(sys.exc_info()[1], "hotload:556")
            pass

    return res


# ── 状态 ──────────────────────────────────────────────

def status():
    """热加载现状：看过多少文件、加载了什么、有没有报错。"""
    with _LOCK:
        watched = []
        for path, info in sorted(_FP.items()):
            watched.append({
                "kind": info["kind"],
                "mod": _short(info["mod"]),
                "path": path,
            })
        return {
            "seeded": _SEEDED,
            "bootstraps": _STATS.get("bootstraps", 0),
            "self_key": _SELF_KEY,
            "settings": _settings(),
            "watched_count": len(_FP),
            "watched": watched,
            "stats": _deepcopy(_STATS),
            "cooldown_left": max(0.0, _settings()["cooldown"] -
                                 (time.time() - _LAST_TICK)),
        }


def reset():
    """清空指纹缓存，下次扫描当全新环境处理（调试用）。"""
    global _SEEDED
    with _LOCK:
        _FP.clear()
        _SEEDED = False
