# -*- coding: utf-8 -*-
"""控件级操作（UIA / uiautomator2）—— 不依赖坐标的稳定自动化。

[2026-10-03 新增 · UIA 第一批] 补的是「坐标点击不稳」这个根问题。

现状：win_click 和 vision_click 本质都是「猜坐标」——窗口一移动、
DPI 一缩放、分辨率一换，之前量好的坐标就废了。控件级操作的思路是
**直接问系统「那个叫『确定』的按钮在哪」**，位置由系统实时给出。

调用优先级（主人定的降级链）：
    uia_*（控件级，最稳） -> vision_*（视觉定位） -> win_click（坐标，最后手段）

命名（主人拍板）：
    主名用平台无关名：uia_find / uia_click / uia_input / uia_dump / uia_wait
    同时注册平台别名：win_uia_find / android_uia_find ...
    统名内部按当前平台自动分派；别名强制走指定平台。

后端：
    Windows -> pywinauto（backend='uia'，支持 Win32 / UWP / 部分 WPF）
    Android -> uiautomator2（需 adb + ATX-agent，P1 阶段实现）

[!!] 本文件不碰 api.py / repl.py，纯新增模块。
[!!] 单次查找/操作上限 30 秒，超时抛错而不是无限等（主人的工程约束第 3 条）。
"""
from __future__ import annotations

import json
import os
import sys
import time

from .registry import tool
from ..quiet import note as _qnote

MAX_TIMEOUT = 30          # 单次操作硬上限（秒）


def _clamp_timeout(t, default=10):
    try:
        v = float(t)
    except Exception:
        v = float(default)
    return max(0.5, min(float(MAX_TIMEOUT), v))


def _has_pywinauto():
    try:
        import pywinauto  # noqa: F401
        return True
    except Exception:
        return False


def _win_guard():
    """Windows + pywinauto 双检查，返回错误文本或空串。"""
    if not sys.platform.startswith("win"):
        return "[错误] UIA 的 Windows 后端只能在 Windows 上跑（当前 %s）" % sys.platform
    if not _has_pywinauto():
        return ("[错误] 没装 pywinauto，控件级操作没法用。\n"
                "  装它：pip install pywinauto comtypes\n"
                "  （Windows 上 pywin32 也要，pip 会自动带上）\n"
                "  装完不用重启，这个工具是懒加载的。")
    return ""


def _desktop(backend="uia"):
    from pywinauto import Desktop
    return Desktop(backend=backend)


def _rect_of(el):
    try:
        r = el.rectangle()
        return {"left": r.left, "top": r.top, "right": r.right,
                "bottom": r.bottom,
                "width": r.right - r.left, "height": r.bottom - r.top,
                "cx": (r.left + r.right) // 2, "cy": (r.top + r.bottom) // 2}
    except Exception:
        return {}


def _info_of(el, with_rect=True):
    """把一个 pywinauto 包装对象转成普通 dict。"""
    out = {}
    try:
        out["name"] = el.window_text()
    except Exception:
        out["name"] = ""
    try:
        ei = el.element_info
        out["control_type"] = str(getattr(ei, "control_type", "") or "")
        out["auto_id"] = str(getattr(ei, "automation_id", "") or "")
        out["class_name"] = str(getattr(ei, "class_name", "") or "")
        out["framework"] = str(getattr(ei, "framework_id", "") or "")
        out["enabled"] = bool(getattr(ei, "enabled", True))
        out["visible"] = bool(getattr(ei, "visible", True))
    except Exception as _e:
        _qnote(_e, "tools/uia.py:96")
    if with_rect:
        out["rect"] = _rect_of(el)
    return out


def _all_titles(limit=15):
    try:
        d = _desktop()
        out = []
        for w in d.windows():
            try:
                t = (w.window_text() or "").strip()
            except Exception:
                t = ""
            if t:
                out.append(t)
        return out[:limit]
    except Exception:
        return []


def _root_window(title="", timeout=5):
    """拿到根窗口。title 给了就找那个窗口（支持子串），没给就用当前前台窗口。

    [2026-10-03 修] 原来用 d.window(title_re=...) —— 那是**惰性绑定**，
    窗口不存在时不会报错，后面 children() 抛异常被吞掉，最后报成
    「没找到控件」，排查方向全错。改用 windows(title_re=...) 立即求值。
    """
    d = _desktop()
    if title:
        try:
            wins = d.windows(title_re=".*%s.*" % str(title))
        except Exception as e:
            wins = []
            if "timeout" not in str(e).lower():
                return None, "[错误] 找窗口时出错：%s: %s" % (type(e).__name__, e)
        if not wins:
            avail = _all_titles(15)
            return None, ("[!!] 没找到标题含「%s」的窗口。\n"
                          "  当前有标题的窗口（前 %d 个）：\n    %s\n"
                          "  提示：uia_dump 不带 window 参数可以直接导出"
                          "当前前台窗口的控件树"
                          % (title, len(avail), "\n    ".join(avail) or "(无)"))
        # 有同名多个时挑标题最长的（通常是最具体那个）
        try:
            wins.sort(key=lambda w: -len(w.window_text() or ""))
        except Exception as _e:
            _qnote(_e, "tools/uia.py:144")
        return wins[0], ""
    # 没指定：用前台窗口
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if hwnd:
            return d.window(handle=hwnd), ""
    except Exception as _e:
        _qnote(_e, "tools/uia.py:153")
    try:
        wins = [w for w in d.windows() if w.window_text().strip()]
        if wins:
            return wins[0], ""
    except Exception as e:
        return None, "[错误] 拿不到任何窗口：%s" % e
    return None, "[错误] 当前没有可用窗口（一个带标题的窗口都没有）"


def _match(el, name="", auto_id="", control_type="", class_name=""):
    """手工匹配：pywinauto 的 child_window 对某些控件不灵，这里自己判。"""
    try:
        ei = el.element_info
    except Exception:
        return False
    if name:
        t = ""
        try:
            t = el.window_text() or ""
        except Exception as _e:
            _qnote(_e, "tools/uia.py:174")
        if str(name).lower() not in t.lower():
            return False
    if auto_id:
        if str(auto_id).lower() != str(getattr(ei, "automation_id", "")).lower():
            return False
    if control_type:
        ct = str(getattr(ei, "control_type", "") or "").lower()
        if str(control_type).lower() not in ct:
            return False
    if class_name:
        cn = str(getattr(ei, "class_name", "") or "").lower()
        if str(class_name).lower() not in cn:
            return False
    return True


def _find_elements(root, name="", auto_id="", control_type="", class_name="",
                   max_depth=8, limit=50, timeout=10):
    """在 root 子树里找匹配的控件。返回 (元素列表, 错误文本)。

    自己递归而不是用 child_window：后者在 depth 大或控件多的时候
    会卡很久，而且第一层没匹配就炸。
    """
    deadline = time.time() + _clamp_timeout(timeout)
    found = []

    def walk(el, depth):
        if len(found) >= limit or time.time() > deadline:
            return
        if depth > max_depth:
            return
        try:
            kids = el.children()
        except Exception:
            return
        for c in kids:
            if len(found) >= limit or time.time() > deadline:
                return
            if _match(c, name, auto_id, control_type, class_name):
                found.append(c)
            walk(c, depth + 1)

    walk(root, 0)
    return found, ""


def _current_platform():
    try:
        from .platform_tools import current_platform
        return current_platform()
    except Exception:
        if sys.platform.startswith("win"):
            return "win"
        return "linux"


def _cond_text(name, auto_id, control_type, class_name):
    parts = []
    if name:
        parts.append("名称含「%s」" % name)
    if auto_id:
        parts.append("AutomationId=%s" % auto_id)
    if control_type:
        parts.append("类型=%s" % control_type)
    if class_name:
        parts.append("类名含「%s」" % class_name)
    return "、".join(parts) or "(没给条件)"


# ── 平台无关主名 ──────────────────────────────────────────────

_UIA_FIND_P = {
    "name": {"type": "string", "description": "控件名称（子串匹配，不区分大小写）"},
    "auto_id": {"type": "string", "description": "AutomationId（精确匹配）"},
    "control_type": {"type": "string", "description": "控件类型，如 Button / Edit / Text"},
    "class_name": {"type": "string", "description": "类名（子串匹配）"},
    "window": {"type": "string", "description": "在哪个窗口里找（标题子串，留空=当前前台窗口）"},
    "index": {"type": "integer", "description": "取第几个匹配（从 0 开始）"},
    "limit": {"type": "integer", "description": "最多返回几个"},
    "timeout": {"type": "integer", "description": "最长找多少秒（上限 30）"},
}

_UIA_FIND_REQ = []

#: click / wait 只需要「定位到第几个」，没有「最多返回几个」的概念。
# [2026-11-10 修·schema 漂移] 原来 click / wait 也复用 `_UIA_FIND_P`，把 `limit`
# 一起发了出去：统名 uia_click / uia_wait 收下 limit 后一路不用（静默无效），
# win_uia_click / win_uia_wait 更是直接 `fn(**kw)` 转发给不收 limit 的
# `_win_click` / `_win_wait` —— 模型按 schema 传 limit 就是 TypeError。
_UIA_TARGET_P = {k: v for k, v in _UIA_FIND_P.items() if k != "limit"}
_UIA_CLICK_P = dict(_UIA_TARGET_P, mode={
    "type": "string", "enum": ["auto", "invoke", "input", "click"],
    "description": "点击方式：auto=先 UIA Invoke，失败退回鼠标（默认）"})
_UIA_WAIT_P = dict(_UIA_TARGET_P, interval={
    "type": "number", "description": "轮询间隔秒（0.2~5，默认 1）"})


def _win_find(name="", auto_id="", control_type="", class_name="",
              window="", index=0, limit=20, timeout=10):
    err = _win_guard()
    if err:
        return err
    t = _clamp_timeout(timeout)
    root, e2 = _root_window(window, timeout=min(5, max(1, t)))
    if e2:
        return e2
    els, _ = _find_elements(root, name, auto_id, control_type, class_name,
                            limit=max(int(limit or 20), int(index or 0) + 1),
                            timeout=t)
    cond = _cond_text(name, auto_id, control_type, class_name)
    if not els:
        try:
            wt = root.window_text()
        except Exception:
            wt = "?"
        return ("[!!] 没找到匹配的控件。\n"
                "  条件：%s\n  窗口：%s\n"
                "  建议：先 uia_dump 导出控件树，看看真实的名字和类型是什么"
                % (cond, wt))
    idx = max(0, int(index or 0))
    if idx >= len(els):
        return ("[!!] 找到 %d 个，但要第 %d 个（从 0 开始）。\n"
                "  条件：%s" % (len(els), idx, cond))
    rows = ["[ok] 找到 %d 个匹配（条件：%s）" % (len(els), cond)]
    for i, el in enumerate(els[:int(limit or 20)]):
        d = _info_of(el)
        mark = " <- 选中" if i == idx else ""
        r = d.get("rect") or {}
        rows.append("  [%d] %s\n      type=%s  auto_id=%s  class=%s\n"
                    "      位置 (%s, %s) %sx%s%s"
                    % (i, (d.get("name") or "(无名称)")[:50],
                       d.get("control_type"), d.get("auto_id"),
                       d.get("class_name"),
                       r.get("left"), r.get("top"), r.get("width"),
                       r.get("height"), mark))
    if idx < len(els):
        sel = _info_of(els[idx])
        rows.append("  选中控件的 int 句柄：%s" % _handle_of(els[idx]))
    return "\n".join(rows)


def _handle_of(el):
    try:
        return el.element_info.handle
    except Exception:
        return "?"


def _android_kw(name="", auto_id="", control_type="", class_name="",
                window=""):
    """把 Windows 侧的查找参数翻成 Android 侧 kwargs，并回报丢弃了哪些。

    [2026-10-03] 两边语义不完全对齐，这里只做能对上的映射，对不上的
    明说丢弃、不硬塞：
        name         -> contains      两边都是子串匹配
        auto_id      -> resource_id   AutomationId <-> resource-id
        class_name   -> class_name    同名
        control_type -> class_name    仅当 class_name 为空时兜底
        window       -> 丢弃          Android 只有一块屏，没有窗口标题
    """
    kw = {}
    if name:
        kw["contains"] = name
    if auto_id:
        kw["resource_id"] = auto_id
    if class_name:
        kw["class_name"] = class_name
    elif control_type:
        kw["class_name"] = control_type
    dropped = []
    if window:
        dropped.append("window=%r" % window)
    if control_type and class_name:
        dropped.append("control_type=%r" % control_type)
    return kw, dropped


def _android_note(dropped):
    if not dropped:
        return ""
    return ("\n  [注] Android 侧没有对应概念，已忽略：%s"
            % "、".join(dropped))


@tool("uia_find",
      "按控件属性查找界面元素（不依赖坐标，窗口移动也不怕）。name 子串匹配名称、"
      "auto_id 精确匹配 AutomationId、control_type 指定类型。Windows 走 UIA，"
      "Android 走 uiautomator2。找不到时建议先 uia_dump 看真实结构",
      _UIA_FIND_P, _UIA_FIND_REQ)
def uia_find(name="", auto_id="", control_type="", class_name="",
             window="", index=0, limit=20, timeout=10):
    plat = _current_platform()
    if plat == "win":
        return _win_find(name, auto_id, control_type, class_name,
                         window, index, limit, timeout)
    if plat in ("termux", "android"):
        # [2026-10-03] 接通 Android 后端：以前这里只回「还没实现」，
        # 现在转到 tools/android_uia.py 的 uiautomator2 实现。
        from . import android_uia as _au
        kw, dropped = _android_kw(name, auto_id, control_type,
                                  class_name, window)
        return (_au.android_uia_find(index=index, limit=limit,
                                     timeout=timeout, **kw)
                + _android_note(dropped))
    return "[错误] 当前平台（%s）不支持控件级操作" % plat


def _win_click(name="", auto_id="", control_type="", class_name="",
               window="", index=0, timeout=10, mode="auto"):
    err = _win_guard()
    if err:
        return err
    t = _clamp_timeout(timeout)
    root, e2 = _root_window(window, timeout=min(5, max(1, t)))
    if e2:
        return e2
    els, _ = _find_elements(root, name, auto_id, control_type, class_name,
                            limit=max(1, int(index or 0) + 1), timeout=t)
    cond = _cond_text(name, auto_id, control_type, class_name)
    idx = max(0, int(index or 0))
    if len(els) <= idx:
        return ("[!!] 没找到要点的控件（找到 %d 个，要第 %d 个）。\n"
                "  条件：%s\n  建议：先 uia_find 看看有哪些"
                % (len(els), idx, cond))
    el = els[idx]
    d = _info_of(el)
    tried = []
    # 优先 UIA 的 Invoke 模式：不移动鼠标，窗口遮挡也不影响
    if mode in ("auto", "invoke"):
        try:
            el.invoke()
            return ("[ok] 已通过 UIA Invoke 点击「%s」（type=%s）\n"
                    "  这种方式不移动鼠标，窗口被遮挡也能点"
                    % ((d.get("name") or "?")[:40], d.get("control_type")))
        except Exception as e:
            tried.append("invoke: %s" % str(e)[:60])
    if mode in ("auto", "input", "click"):
        try:
            el.click_input()
            r = d.get("rect") or {}
            return ("[ok] 已用鼠标点击「%s」（type=%s）\n"
                    "  坐标 (%s, %s)"
                    % ((d.get("name") or "?")[:40], d.get("control_type"),
                       r.get("cx"), r.get("cy")))
        except Exception as e:
            tried.append("click_input: %s" % str(e)[:60])
    return ("[!!] 找到了控件但点不动：%s\n  条件：%s\n"
            "  常见原因：控件不可点（只读文本）、被禁用、或需要先展开父节点"
            % ("；".join(tried) or "未知", cond))


@tool("uia_click",
      "直接点击控件（不依赖坐标）：先按属性找到，再点。调用优先级上它最稳，"
      "优先于 vision_click 和 win_click。默认走 UIA Invoke（不移动鼠标），"
      "失败才退到真实鼠标点击",
      _UIA_TARGET_P, _UIA_FIND_REQ)
def uia_click(name="", auto_id="", control_type="", class_name="",
              window="", index=0, timeout=10):
    plat = _current_platform()
    if plat == "win":
        return _win_click(name, auto_id, control_type, class_name,
                          window, index, timeout)
    if plat in ("termux", "android"):
        # [2026-10-03] 接通 Android 后端
        from . import android_uia as _au
        kw, dropped = _android_kw(name, auto_id, control_type,
                                  class_name, window)
        return (_au.android_uia_click(index=index, timeout=timeout, **kw)
                + _android_note(dropped))
    return "[错误] 当前平台（%s）不支持控件级操作" % plat


def _win_input(text="", name="", auto_id="", control_type="", class_name="",
               window="", index=0, timeout=10, clear=True):
    err = _win_guard()
    if err:
        return err
    t = _clamp_timeout(timeout)
    root, e2 = _root_window(window, timeout=min(5, max(1, t)))
    if e2:
        return e2
    els, _ = _find_elements(root, name, auto_id, control_type, class_name,
                            limit=max(1, int(index or 0) + 1), timeout=t)
    cond = _cond_text(name, auto_id, control_type, class_name)
    idx = max(0, int(index or 0))
    if len(els) <= idx:
        return ("[!!] 没找到输入目标（找到 %d 个，要第 %d 个）。\n  条件：%s"
                % (len(els), idx, cond))
    el = els[idx]
    d = _info_of(el)
    val = str(text)
    label = (d.get("name") or "?")[:40]

    # [2026-10-03 修] 输入前必须确保「窗口在前台 + 控件有焦点」。
    # 实测：notepad 用 subprocess 启动后不在前台，type_keys 往当前焦点
    # 发按键，19 个字全打飞了，读回是空。原来只调了一次 set_focus()，
    # 对没前置的窗口不生效。
    focus_steps = []
    try:
        root.set_focus()
        focus_steps.append("窗口前置")
    except Exception as e:
        focus_steps.append("窗口前置失败(%s)" % str(e)[:30])
    try:
        el.set_focus()
        focus_steps.append("控件聚焦")
    except Exception as e:
        focus_steps.append("控件聚焦失败(%s)" % str(e)[:30])
    got_focus = None
    try:
        got_focus = el.has_focus()
    except Exception:
        got_focus = None
    if got_focus is False:
        try:
            el.click_input()          # 点一下强制聚焦
            time.sleep(0.2)
            focus_steps.append("点击强制聚焦")
            try:
                got_focus = el.has_focus()
            except Exception as _e:
                _qnote(_e, "tools/uia.py:484")
        except Exception as e:
            focus_steps.append("强制聚焦失败(%s)" % str(e)[:30])
    time.sleep(0.15)

    # 优先 UIA 的 Value 模式（不模拟键盘，不会打错地方）
    err1 = ""
    try:
        if clear:
            el.set_edit_text("")
        el.set_edit_text(val)
        time.sleep(0.2)
        back = _read_back(el)
        if back is None or val in back:
            return ("[ok] 已通过 UIA 写入 %d 字到「%s」（type=%s）\n"
                    "  焦点处理：%s%s"
                    % (len(val), label, d.get("control_type"),
                       "、".join(focus_steps),
                       "\n  读回校验：%r" % back[:60] if back else ""))
        err1 = "写入后读回是 %r，不像写进去了" % (back[:40] if back else "")
    except Exception as e:
        err1 = "%s: %s" % (type(e).__name__, str(e)[:80])

    # 退回模拟键盘
    try:
        if clear:
            el.type_keys("^a{DELETE}", with_spaces=True)
            time.sleep(0.1)
        el.type_keys(val, with_spaces=True, pause=0.01)
        time.sleep(0.3)
        back = _read_back(el)
        ok = back is None or val in back
        head = "[ok]" if ok else "[!!]"
        return ("%s 键盘输入 %d 字到「%s」%s\n"
                "  焦点处理：%s\n"
                "  UIA 直写失败原因：%s\n"
                "  读回校验：%s"
                % (head, len(val), label,
                   "" if ok else "**但读回对不上，可能打飞了**",
                   "、".join(focus_steps), err1 or "(无)",
                   ("含标记，成功" if ok else "读到 %r" % (back or "")[:60])))
    except Exception as e2:
        return ("[!!] 输入失败：UIA 直写和模拟键盘都不行。\n"
                "  条件：%s\n  UIA 错误：%s\n  键盘错误：%s"
                % (cond, err1 or "(无)", str(e2)[:120]))


def _read_back(el):
    """把控件里的文字读回来做校验。读不到返回 None。"""
    for how in ("get_value", "texts", "window_text"):
        try:
            v = getattr(el, how)()
            if isinstance(v, (list, tuple)):
                v = " ".join(str(x) for x in v)
            if v is not None:
                return str(v)
        except Exception:
            continue
    return None


@tool("uia_input",
      "往指定控件里输入文本（不依赖坐标）。优先用 UIA 的 Value 模式直接写，"
      "失败才退回模拟键盘。clear=True 会先清空原内容",
      {"text": {"type": "string"}, "name": {"type": "string"},
       "auto_id": {"type": "string"}, "control_type": {"type": "string"},
       "class_name": {"type": "string"}, "window": {"type": "string"},
       "index": {"type": "integer"}, "timeout": {"type": "integer"},
       "clear": {"type": "boolean"}},
      ["text"])
def uia_input(text="", name="", auto_id="", control_type="", class_name="",
              window="", index=0, timeout=10, clear=True):
    plat = _current_platform()
    if plat == "win":
        return _win_input(text, name, auto_id, control_type, class_name,
                          window, index, timeout, clear)
    if plat in ("termux", "android"):
        # [2026-10-03] 接通 Android 后端
        from . import android_uia as _au
        kw, dropped = _android_kw(name, auto_id, control_type,
                                  class_name, window)
        return (_au.android_uia_input(value=text, index=index,
                                      timeout=timeout, clear=clear, **kw)
                + _android_note(dropped))
    return "[错误] 当前平台（%s）不支持控件级操作" % plat


def _win_dump(window="", max_depth=4, limit=120, timeout=10):
    err = _win_guard()
    if err:
        return err
    root, e2 = _root_window(window, timeout=min(5, max(1, _clamp_timeout(timeout))))
    if e2:
        return e2
    counter = [0]

    def walk(el, depth):
        if counter[0] >= int(limit or 120) or depth > int(max_depth or 4):
            return None
        counter[0] += 1
        d = _info_of(el)
        node = {"name": d.get("name") or "",
                "type": d.get("control_type") or "",
                "auto_id": d.get("auto_id") or "",
                "class": d.get("class_name") or "",
                "enabled": d.get("enabled"),
                "visible": d.get("visible"),
                "rect": d.get("rect") or {}}
        if depth < int(max_depth or 4) and counter[0] < int(limit or 120):
            try:
                kids = el.children()
            except Exception:
                kids = []
            sub = []
            for c in kids:
                if counter[0] >= int(limit or 120):
                    break
                n = walk(c, depth + 1)
                if n:
                    sub.append(n)
            if sub:
                node["children"] = sub
        return node

    try:
        tree = walk(root, 0)
    except Exception as e:
        return "[错误] 导出控件树失败：%s: %s" % (type(e).__name__, e)
    try:
        title = root.window_text()
    except Exception:
        title = "?"
    payload = json.dumps({"window": title, "nodes": counter[0], "tree": tree},
                         ensure_ascii=False, indent=2)
    # 顺手落一份盘，方便细看
    try:
        from .. import config
        out = os.path.join(config.ROOT_DIR, "uia_dump.json")
        with open(out, "w", encoding="utf-8") as f:
            f.write(payload)
        saved = "\n  完整结构已存：%s（%d 字符）" % (out, len(payload))
    except Exception:
        saved = ""
    shown = payload[:2500]
    return ("[ok] 窗口「%s」控件树：%d 个节点%s\n%s%s"
            % (title, counter[0], saved, shown,
               "\n...（截断，完整内容看上面那个文件）"
               if len(payload) > 2500 else ""))


@tool("uia_dump",
      "导出窗口的完整控件树（结构化 JSON）。找不到控件时先用它看真实结构："
      "名字、类型、AutomationId 都在这儿。结果同时落在数据根目录"
      "（config.ROOT_DIR）下的 uia_dump.json",
      {"window": {"type": "string"}, "max_depth": {"type": "integer"},
       "limit": {"type": "integer"}, "timeout": {"type": "integer"}},
      [])
def uia_dump(window="", max_depth=4, limit=120, timeout=10):
    plat = _current_platform()
    if plat == "win":
        return _win_dump(window, max_depth, limit, timeout)
    if plat in ("termux", "android"):
        # [2026-10-03] 接通 Android 后端。Android 直接给整棵树，没有
        # max_depth/limit 那套；window 在这里当包名用来过滤。
        from . import android_uia as _au
        out = _au.android_uia_dump(package=window, compressed=True)
        if window:
            out += "\n  [注] window=%r 已当作包名过滤（Android 没有窗口标题）" % window
        return out
    return "[错误] 当前平台（%s）不支持控件级操作" % plat


def _win_wait(name="", auto_id="", control_type="", class_name="",
              window="", index=0, timeout=30, interval=1.0):
    err = _win_guard()
    if err:
        return err
    tmo = _clamp_timeout(timeout, 30)
    iv = max(0.2, min(5.0, float(interval or 1.0)))
    cond = _cond_text(name, auto_id, control_type, class_name)
    t0 = time.time()
    tries = 0
    last_err = ""
    while time.time() - t0 < tmo:
        tries += 1
        try:
            root, e2 = _root_window(window, timeout=2)
            if e2:
                last_err = e2
            else:
                els, _ = _find_elements(root, name, auto_id, control_type,
                                        class_name,
                                        limit=max(1, int(index or 0) + 1),
                                        timeout=min(5, tmo))
                if len(els) > int(index or 0):
                    d = _info_of(els[int(index or 0)])
                    r = d.get("rect") or {}
                    return ("[ok] 等了 %.1f 秒（试了 %d 次）控件出现了：\n"
                            "  「%s」 type=%s auto_id=%s\n"
                            "  位置 (%s, %s) %sx%s"
                            % (time.time() - t0, tries,
                               (d.get("name") or "?")[:40],
                               d.get("control_type"), d.get("auto_id"),
                               r.get("left"), r.get("top"),
                               r.get("width"), r.get("height")))
        except Exception as e:
            last_err = "%s: %s" % (type(e).__name__, e)
        time.sleep(iv)
    return ("[!!] 等了 %d 秒（试了 %d 次）控件还没出现（条件：%s）\n"
            "  建议：uia_dump 看看它到底叫什么名字%s"
            % (int(tmo), tries, cond,
               ("\n  过程中报错：" + last_err) if last_err else ""))


@tool("uia_wait",
      "等某个控件出现，最多等 timeout 秒（默认 30，上限 30）。"
      "用于「点完提交等结果出来」这类场景，比死等固定秒数可靠",
      _UIA_TARGET_P, _UIA_FIND_REQ)
def uia_wait(name="", auto_id="", control_type="", class_name="",
             window="", index=0, timeout=30):
    plat = _current_platform()
    if plat == "win":
        return _win_wait(name, auto_id, control_type, class_name,
                         window, index, timeout)
    if plat in ("termux", "android"):
        # [2026-10-03] 接通 Android 后端
        from . import android_uia as _au
        kw, dropped = _android_kw(name, auto_id, control_type,
                                  class_name, window)
        # [2026-11-10] Android 的 wait 没有「第几个匹配」的概念，index 传了
        # 也用不上；以前是静默忽略，现在照实回报。
        if index:
            dropped.append("index=%r" % index)
        return (_au.android_uia_wait(timeout=timeout, **kw)
                + _android_note(dropped))
    return "[错误] 当前平台（%s）不支持控件级操作" % plat


# ── Windows 专属别名（主人要求：统名 + 平台别名）────────────────
# 别名直接转发到对应实现；实现内部本来就有平台守卫，
# 在非 Windows 上调 win_uia_* 会得到「这是 Windows 专用」的清楚报错。

def _make_win_alias(alias_name, desc, fn, params, required):
    def wrapper(**kw):
        return fn(**kw)
    wrapper.__name__ = alias_name
    # [2026-11-10 修·审计盲区] 别名是 `**kw` 转发，审计脚本原先按「有 **kwargs
    # 就豁免」放过，于是 schema 多发了 limit 也看不出来。挂上 __wrapped__ 后
    # inspect.signature 会跟随到真实实现，别名与实现的参数漂移就能被照出来。
    wrapper.__wrapped__ = fn
    return tool(alias_name, desc, params, required)(wrapper)


_make_win_alias(
    "win_uia_find",
    "Windows 专属别名，等价 uia_find（强制走 Windows UIA 后端）",
    _win_find, _UIA_FIND_P, _UIA_FIND_REQ)
_make_win_alias(
    "win_uia_click",
    "Windows 专属别名，等价 uia_click（强制走 Windows UIA 后端）",
    _win_click, _UIA_CLICK_P, _UIA_FIND_REQ)
_make_win_alias(
    "win_uia_wait",
    "Windows 专属别名，等价 uia_wait（强制走 Windows UIA 后端）",
    _win_wait, _UIA_WAIT_P, _UIA_FIND_REQ)
_make_win_alias(
    "win_uia_dump",
    "Windows 专属别名，等价 uia_dump",
    _win_dump,
    {"window": {"type": "string"}, "max_depth": {"type": "integer"},
     "limit": {"type": "integer"}, "timeout": {"type": "integer"}},
    [])
_make_win_alias(
    "win_uia_input",
    "Windows 专属别名，等价 uia_input",
    _win_input,
    {"text": {"type": "string"}, "name": {"type": "string"},
     "auto_id": {"type": "string"}, "control_type": {"type": "string"},
     "class_name": {"type": "string"}, "window": {"type": "string"},
     "index": {"type": "integer"}, "timeout": {"type": "integer"},
     "clear": {"type": "boolean"}},
    ["text"])
