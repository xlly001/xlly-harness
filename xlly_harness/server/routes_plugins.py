"""插件（`PLUGIN_DIR` 下的 .py）的只读盘点 —— CLI 的 `/plugins`。

CLI 的 `/plugins` 只做一件事：列出插件目录里的 .py。放到 Web 上如果只列文件名，
价值有限 —— 插件真正的问题是"**加载了没有、注册了哪些工具、为什么没生效**"。
所以这里把三处既有信息拼在一起（**不新增任何机制**）：

  · 文件面：`config.PLUGIN_DIR` 下的 .py（以及目录里其它文件，例如 .bak，单独列出）
  · 运行时面：`hotload` 的加载命名规则 `xlly_plugin_<文件名>`，据此判断是否已在
    `sys.modules` 里 —— 这就是"已加载"
  · 能力面：`tools/registry.tools_of_module()` 给出该插件注册的工具名，
    于是"插件装了但没用到"这件事一眼可见

另外把 `hotload` 的开关（enabled / cooldown / auto_unlock）与**最近加载错误**一并带出去：
插件没生效时，人最需要看的就是这几行。
"""
from __future__ import annotations

import os
import sys
import time
from ..quiet import note as _qnote


def _hotload():
    from .. import hotload
    return hotload


def _plugin_prefix():
    try:
        return _hotload()._PLUGIN_PREFIX
    except Exception:
        return "xlly_plugin_"


def _settings():
    """hotload 的三个开关；读不到就返回 None（不猜）。"""
    try:
        s = _hotload()._settings()
    except Exception:
        return None
    # _settings() 可能返回 dict 或 tuple，两种都兼容
    if isinstance(s, dict):
        return {"enabled": bool(s.get("enabled", True)),
                "cooldown": s.get("cooldown"),
                "auto_unlock": bool(s.get("auto_unlock", True))}
    if isinstance(s, (tuple, list)) and len(s) >= 3:
        return {"enabled": bool(s[0]), "cooldown": s[1], "auto_unlock": bool(s[2])}
    return None


def list_plugins():
    from .. import config
    d = config.PLUGIN_DIR
    prefix = _plugin_prefix()
    try:
        from ..tools import registry
    except Exception:
        registry = None

    plugins = []
    others = []
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            p = os.path.join(d, f)
            if os.path.isdir(p):
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            is_py = f.endswith(".py") and not f.startswith("_")
            if not is_py:
                # .bak / .py.txt 之类：列出来，但明确不是插件
                others.append({"file": f, "size_kb": round(st.st_size / 1024.0, 1)})
                continue
            name = f[:-3]
            modname = prefix + name
            loaded = modname in sys.modules
            tools = []
            if registry is not None:
                try:
                    tools = sorted(registry.tools_of_module(modname) or [])
                except Exception:
                    tools = []
            plugins.append({
                "name": name,
                "file": f,
                "path": p,
                "module": modname,
                "size_kb": round(st.st_size / 1024.0, 1),
                "mtime": st.st_mtime,
                "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                "loaded": loaded,
                "tools": tools,
                "tools_count": len(tools),
            })

    stats = {}
    errors = []
    try:
        hl = _hotload()
        raw = dict(getattr(hl, "_STATS", {}) or {})
        errors = list(raw.pop("errors", []) or [])[-10:]
        last = raw.pop("last", None)
        stats = {k: v for k, v in raw.items()}
        if last is not None:
            stats["last"] = last
    except Exception as _e:
        _qnote(_e, "server/routes_plugins.py:108")

    return {
        "dir": d,
        "exists": os.path.isdir(d),
        "count": len(plugins),
        "loaded_count": len([x for x in plugins if x["loaded"]]),
        "plugins": plugins,
        # 目录里非插件的文件（.bak 等）：不混进插件列表，但也不藏起来
        "others": others,
        "hotload": _settings(),
        "stats": stats,
        "errors": errors,
    }