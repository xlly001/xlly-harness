"""Windows PATH 与环境体检：找出失效路径、重复项、命令归属。

[2026-10-02 新增 · 第六批] 为什么单开一个模块做 PATH：

    PATH 是一台机器上「静默坏掉」最多的地方。装完一堆软件又卸载之后，
    PATH 里会留下一堆指向不存在目录的条目，还有重复条目、同名命令多个来源。
    症状是：「明明装了 python，命令行就是找不到」「运行的到底是哪个 python」。
    这些用眼睛看 PATH 那一长串根本看不出来，必须逐条测试。

本模块全部用 winreg 读注册表原始值（不读进程环境变量），
因为进程里的 PATH 是合并后的，看不出「这条是用户级还是系统级」。
"""
from __future__ import annotations

import os

from .registry import tool

_PATHS = {
    "user": (r"HKEY_CURRENT_USER\Environment", "Path"),
    "system": (r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Session Manager\Environment", "Path"),
}


def _read_path(scope):
    """读原始 PATH 字符串（不展开 %VAR%）。"""
    import winreg as wr
    key, name = _PATHS[scope]
    hive = wr.HKEY_CURRENT_USER if scope == "user" else wr.HKEY_LOCAL_MACHINE
    sub = key.split("\\", 1)[1]
    try:
        with wr.OpenKey(hive, sub, 0, wr.KEY_READ) as k:
            val, _t = wr.QueryValueEx(k, name)
            return val, None
    except FileNotFoundError:
        return "", None
    except Exception as e:
        return "", "%s: %s" % (type(e).__name__, e)


def _expand(p):
    return os.path.expandvars(p.strip().strip('"'))


@tool("win_path",
      "PATH 体检与管理：show 列条目（scope=user/system），"
      "dead 找出指向不存在目录的失效项，dup 找重复项，"
      "add 追加一条（value 必填），remove 删除匹配项（value 必填）。"
      "只报告不改，除非明确用 add/remove。改完需要新开窗口才生效。",
      {"action": {"type": "string"}, "scope": {"type": "string"},
       "value": {"type": "string"}})
def win_path(action="dead", scope="both", value=""):
    a = (action or "dead").strip().lower()
    scopes = ["user", "system"] if scope in ("both", "", None) else [scope]

    if a == "show":
        out = []
        for sc in scopes:
            raw, err = _read_path(sc)
            if err:
                out.append("[%s] 读取失败：%s" % (sc, err))
                continue
            items = [p for p in (raw or "").split(";") if p.strip()]
            out.append("=== %s PATH（%d 项）===" % (sc, len(items)))
            out.extend("  %s" % p for p in items)
        return "\n".join(out)

    if a == "dead":
        out = []
        total_dead = 0
        for sc in scopes:
            raw, err = _read_path(sc)
            if err:
                out.append("[%s] 读取失败：%s" % (sc, err))
                continue
            dead = []
            for p in (raw or "").split(";"):
                p = p.strip()
                if not p:
                    continue
                full = _expand(p)
                if not os.path.isdir(full):
                    dead.append((p, full))
            total_dead += len(dead)
            out.append("=== %s：%d 项失效 ===" % (sc, len(dead)))
            out.extend("  %s   ->   %s" % (p, f) for p, f in dead[:30])
        out.append("")
        out.append("合计 %d 条失效路径。清理：win_path(action='remove', scope='...', value='原文本')" % total_dead)
        return "\n".join(out)

    if a == "dup":
        out = []
        for sc in scopes:
            raw, err = _read_path(sc)
            if err:
                continue
            seen, dups = {}, []
            for p in (raw or "").split(";"):
                k = _expand(p).rstrip("\\").lower()
                if not k:
                    continue
                if k in seen:
                    dups.append(p.strip())
                else:
                    seen[k] = 1
            out.append("=== %s：%d 条重复 ===" % (sc, len(dups)))
            out.extend("  %s" % d for d in dups[:30])
        return "\n".join(out) if out else "[ok] 没有重复项"

    if a in ("add", "remove"):
        if not value:
            return "[错误] %s 需要 value 参数" % a
        target = "user" if scope in ("both", "", None) else scope
        import winreg as wr
        key, name = _PATHS[target]
        hive = wr.HKEY_CURRENT_USER if target == "user" else wr.HKEY_LOCAL_MACHINE
        sub = key.split("\\", 1)[1]
        try:
            with wr.OpenKey(hive, sub, 0, wr.KEY_READ | wr.KEY_SET_VALUE) as k:
                try:
                    raw, _t = wr.QueryValueEx(k, name)
                except FileNotFoundError:
                    raw = ""
                items = [p for p in (raw or "").split(";") if p.strip()]
                if a == "add":
                    if any(_expand(p).rstrip("\\").lower() == _expand(value).rstrip("\\").lower()
                           for p in items):
                        return "[ok] 该路径已在 PATH 里，无需重复添加"
                    items.append(value)
                else:
                    before = len(items)
                    items = [p for p in items if _expand(p).rstrip("\\").lower()
                             != _expand(value).rstrip("\\").lower()]
                    if len(items) == before:
                        return "[错误] PATH 里没有这一条：%s" % value
                wr.SetValueEx(k, name, 0, wr.REG_EXPAND_SZ if target == "system" else wr.REG_SZ,
                              ";".join(items))
            return ("[ok] 已%s（%s PATH，现 %d 项）。"
                    "注意：需要新开命令行窗口才生效。" % ("追加" if a == "add" else "移除", target, len(items)))
        except PermissionError:
            return "[错误] 拒绝访问：改系统级 PATH 需要管理员权限"
        except Exception as e:
            return "[错误] %s: %s" % (type(e).__name__, e)

    return "[错误] 未知 action：%s（可用 show/dead/dup/add/remove）" % action


@tool("win_which",
      "查一个命令到底来自哪里：按 PATH 顺序找出所有同名可执行文件，"
      "标出实际会执行的那一个。用来解决「运行的到底是哪个 python」。",
      {"name": {"type": "string"}},
      ["name"])
def win_which(name):
    n = (name or "").strip()
    if not n:
        return "[错误] 需要 name 参数"
    exts = [""] if os.path.splitext(n)[1] else [".exe", ".cmd", ".bat", ".ps1", ""]
    hits = []
    # 进程 PATH 就是合并后的生效顺序，正好用来判断「谁先被找到」
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d.strip():
            continue
        try:
            for e in exts:
                cand = os.path.join(d, n + e)
                if os.path.isfile(cand):
                    hits.append(cand)
        except Exception:
            continue
    if not hits:
        return "[ok] PATH 里找不到命令：%s" % n
    first = hits[0]
    lines = ["[ok] 共找到 %d 个，实际执行的是第一个：" % len(hits), "  -> %s" % first]
    if len(hits) > 1:
        lines.append("其他同名（被前面的遮蔽）：")
        lines.extend("     %s" % h for h in hits[1:8])
    return "\n".join(lines)
