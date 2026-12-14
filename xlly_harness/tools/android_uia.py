# -*- coding: utf-8 -*-
"""Android 控件级操作（uiautomator2 + adbutils）—— 不依赖坐标的第二条腿。

[2026-10-03 新增 · Android UIA 第一批] 补的是 Windows 侧 uia_* 的对称实现。

背景：tools/uia.py 早就把 uia_find / uia_click / uia_input / uia_dump /
uia_wait 这组平台无关名的架子搭好了，但 Android 分支一直只回一句
「Android 侧控件操作还没实现（P1 阶段做）」（见 uia.py:323 / 384 / 514 /
592 / 650）。这里把那条腿补上。

为什么值得补：手机上输入坐标更不可靠 —— 分辨率、密度、状态栏高度、
软键盘高度一变，之前量好的点就废了。控件级操作是**问系统「那个写着
『登录』的按钮在哪」**，位置由系统实时给出。

后端：
    uiautomator2 -> 设备上的 UiAutomator server，按属性查控件、点击、填字
    adbutils     -> 设备发现/连接（u2.connect 底层也依赖它）

命名（与 Windows 侧对齐）：
    android_uia_connect 连设备（这条是 Android 独有的：得先有设备句柄）
    android_uia_find / click / input / dump / wait  六个一组

[!!] 本文件不碰 api.py / repl.py，纯新增模块。
[!!] 依赖是懒加载的：没装 uiautomator2 / adbutils 时本模块照样能导入，
     调用工具时才给出「装什么、还缺什么」的清楚报错。
[!!] 单次操作上限 30 秒，超时抛错不无限等。
"""
from __future__ import annotations

import os
import sys
import threading
import time

from .registry import tool
from ..quiet import note as _qnote

MAX_TIMEOUT = 30          # 单次操作硬上限（秒）
_DUMP_MAX_CHARS = 6000    # 落盘/返回的 XML 截断长度

_LOCK = threading.Lock()
_DEV = {"d": None, "serial": ""}   # 设备句柄缓存（连接一次复用）


# ── 依赖与守卫 ────────────────────────────────────────────────

def _has(mod):
    try:
        __import__(mod)
        return True
    except Exception:
        return False


def _clamp_timeout(t, default=10):
    try:
        v = float(t)
    except Exception:
        v = float(default)
    return max(0.5, min(float(MAX_TIMEOUT), v))


def _guard():
    """依赖检查。缺什么就说什么，别只说「失败了」。"""
    missing = [m for m in ("uiautomator2", "adbutils") if not _has(m)]
    if not missing:
        return ""
    return ("[错误] Android 控件级操作需要 %s，当前没装。\n"
            "  装它：pip install %s\n"
            "  另外还需要：一台开了 USB 调试的 Android 设备，"
            "且 adb 在 PATH 里（uiautomator2 首次连接会往设备推 ATX agent）。\n"
            "  装完不用重启 —— 这些依赖是懒加载的。"
            % (" 和 ".join(missing), " ".join(missing)))


def _device(serial="", reconnect=False):
    """拿到（并缓存）设备句柄。返回 (d, 错误文本)。"""
    err = _guard()
    if err:
        return None, err
    import uiautomator2 as u2
    with _LOCK:
        cur = _DEV.get("d")
        if cur is not None and not reconnect and (not serial or serial == _DEV.get("serial")):
            return cur, ""
        try:
            d = u2.connect(serial) if serial else u2.connect()
        except Exception as e:
            return None, ("[!!] 连不上 Android 设备：%s: %s\n"
                          "  现在 adb 能看到的设备：%s\n"
                          "  排查：1) 数据线插好、USB 调试打开；"
                          "2) adb devices 里出现 device 而不是 unauthorized；"
                          "3) 也可以用 android_uia_connect 显式指定 serial。"
                          % (type(e).__name__, e,
                             _device_list_text() or "(一个都没有)"))
        _DEV["d"] = d
        try:
            _DEV["serial"] = str(getattr(d, "serial", "") or serial)
        except Exception:
            _DEV["serial"] = str(serial or "")
        return d, ""


def _device_list_text():
    """用 adbutils 列一下当前 adb 看得到的设备，给报错时当证据。"""
    try:
        import adbutils
        out = []
        for dev in adbutils.adb.device_list():
            out.append("%s(%s)" % (getattr(dev, "serial", "?"),
                                   getattr(dev, "state", "?")))
        return "、".join(out)
    except Exception:
        return ""


def _cur_serial():
    return str(_DEV.get("serial") or "") or "(未连接)"


# ── 选择器与元素信息 ──────────────────────────────────────────

# 只放我们暴露给模型的这几个键，避免把任意 kwargs 透传给 u2
def _sel(text="", contains="", resource_id="", class_name="",
         desc="", package=""):
    """把扁平参数拼成 uiautomator2 的选择器 kwargs。"""
    kw = {}
    if text:
        kw["text"] = str(text)
    if contains:
        kw["textContains"] = str(contains)
    if resource_id:
        kw["resourceId"] = str(resource_id)
    if class_name:
        kw["className"] = str(class_name)
    if desc:
        kw["description"] = str(desc)
    if package:
        kw["packageName"] = str(package)
    return kw


def _cond_text(text="", contains="", resource_id="", class_name="",
               desc="", package=""):
    parts = []
    if text:
        parts.append("文本=%r" % text)
    if contains:
        parts.append("文本含 %r" % contains)
    if resource_id:
        parts.append("id=%s" % resource_id)
    if class_name:
        parts.append("类=%s" % class_name)
    if desc:
        parts.append("描述=%s" % desc)
    if package:
        parts.append("包=%s" % package)
    return "、".join(parts) or "(没给条件)"


def _rect_of(info):
    b = (info or {}).get("bounds") or {}
    try:
        l, t = int(b.get("left", 0)), int(b.get("top", 0))
        r, bo = int(b.get("right", 0)), int(b.get("bottom", 0))
    except Exception:
        return {}
    return {"left": l, "top": t, "right": r, "bottom": bo,
            "width": r - l, "height": bo - t,
            "cx": (l + r) // 2, "cy": (t + bo) // 2}


def _info_of(el):
    """把 uiautomator2 的 UiObject 转成普通 dict。"""
    try:
        raw = el.info or {}
    except Exception:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    d = {
        "text": raw.get("text") or "",
        "resource": raw.get("resourceName") or "",
        "class": raw.get("className") or "",
        "desc": (raw.get("contentDescription")
                 or raw.get("content-desc") or ""),
        "package": raw.get("packageName") or "",
        "clickable": bool(raw.get("clickable")),
        "enabled": bool(raw.get("enabled", True)),
        "checkable": bool(raw.get("checkable")),
        "checked": bool(raw.get("checked")),
    }
    d["rect"] = _rect_of(raw)
    return d


def _matches(d, kw, limit=20, index=0):
    """返回 (元素列表, 匹配总数)。u2 的 instance 是从 0 数起。"""
    want = max(int(limit or 20), int(index or 0) + 1)
    try:
        total = int(d(**kw).count)
    except Exception:
        total = 0
    if total <= 0:
        return [], 0
    els = []
    for i in range(min(total, want)):
        try:
            els.append(d(**kw, instance=i))
        except Exception:
            break
    return els, total


def _fmt_el(i, d, mark=""):
    r = d.get("rect") or {}
    return ("  [%d] %s\n      text=%r  id=%s\n      class=%s  desc=%r\n"
            "      位置 (%s,%s)-(%s,%s) 中心 (%s,%s)  %s%s"
            % (i, mark,
               (d.get("text") or "")[:40], d.get("resource") or "-",
               (d.get("class") or "").split(".")[-1],
               (d.get("desc") or "")[:30],
               r.get("left"), r.get("top"), r.get("right"), r.get("bottom"),
               r.get("cx"), r.get("cy"),
               "可点" if d.get("clickable") else "不可点",
               "" if d.get("enabled", True) else " 已禁用"))


def _dump_path():
    try:
        from .. import config
        root = os.path.join(config.ROOT_DIR, "android")
    except Exception:
        root = os.path.join(os.path.expanduser("~"), ".xlly_harness", "android")
    try:
        os.makedirs(root, exist_ok=True)
    except Exception as _e:
        _qnote(_e, "tools/android_uia.py:236")
    return os.path.join(root, "ui_dump_%s.xml" % time.strftime("%Y%m%d-%H%M%S"))


def _wait_matches(d, kw, limit=20, index=0, timeout=5.0):
    """等到至少有一个匹配，或超时。返回 (元素列表, 总数)。"""
    deadline = time.time() + max(0.0, float(timeout or 0))
    els, total = _matches(d, kw, limit=limit, index=index)
    while not els and time.time() < deadline:
        time.sleep(0.25)
        els, total = _matches(d, kw, limit=limit, index=index)
    return els, total


# ── 参数表 ────────────────────────────────────────────────────

_SEL_P = {
    "text": {"type": "string", "description": "控件文本（精确匹配）"},
    "contains": {"type": "string", "description": "文本包含（模糊匹配，比 text 实用）"},
    "resource_id": {"type": "string", "description": "resourceId，如 com.foo:id/btn"},
    "class_name": {"type": "string", "description": "类名，如 android.widget.Button"},
    "desc": {"type": "string", "description": "contentDescription（无障碍描述）"},
    "package": {"type": "string", "description": "限定包名"},
}


def _sel_params(*extra):
    p = dict(_SEL_P)
    for k, v in extra:
        p[k] = v
    return p


_SER_P = {
    "serial": {"type": "string",
               "description": "设备序列号，留空=自动选当前唯一设备"},
    "reconnect": {"type": "boolean",
                  "description": "强制重新连接，丢弃缓存的设备句柄"},
}


# ── 工具 1：连接 ──────────────────────────────────────────────

@tool("android_uia_connect",
      "连接 Android 设备（uiautomator2）。不传 serial 就自动选唯一一台，"
      "连接后其余 android_uia_* 复用这个句柄。返回序列号、屏幕尺寸、"
      "当前前台应用，以及 adb 能看到哪些设备。",
      dict(_SER_P), [])
def android_uia_connect(serial="", reconnect=False):
    d, err = _device(serial, reconnect=bool(reconnect))
    if err:
        return err
    rows = ["[ok] 已连接 Android 设备", "  serial：%s" % _cur_serial()]
    if _has("uiautomator2"):
        try:
            import uiautomator2 as u2
            rows.append("  uiautomator2：%s" % getattr(u2, "__version__", "?"))
        except Exception as _e:
            _qnote(_e, "tools/android_uia.py:294")
    try:
        w, h = d.window_size()
        rows.append("  屏幕：%sx%s" % (w, h))
    except Exception as e:
        rows.append("  屏幕：取不到（%s）" % type(e).__name__)
    try:
        cur = d.app_current() or {}
        rows.append("  前台：%s / %s"
                    % (cur.get("package") or "?", cur.get("activity") or "?"))
    except Exception as e:
        rows.append("  前台：取不到（%s）" % type(e).__name__)
    devs = _device_list_text()
    rows.append("  adb 可见设备：%s" % (devs or "(列不出来)"))
    rows.append("  下一步：android_uia_find 找控件，或 android_uia_dump 看控件树")
    return "\n".join(rows)


# ── 工具 2：查找 ──────────────────────────────────────────────

@tool("android_uia_find",
      "按属性查 Android 控件（不依赖坐标，分辨率/键盘高度变化都不怕）。"
      "contains 做模糊文本匹配、resource_id 精确匹配 id、class_name 匹配类型。"
      "返回每个匹配的文本/id/类/描述/边界/中心点。找不到时先用 "
      "android_uia_dump 看真实结构。",
      _sel_params(("index", {"type": "integer",
                             "description": "取第几个匹配（从 0 开始）"}),
                  ("limit", {"type": "integer",
                             "description": "最多返回几个"}),
                  ("timeout", {"type": "integer",
                               "description": "最长等多少秒（上限 30）"})),
      [])
def android_uia_find(text="", contains="", resource_id="", class_name="",
                     desc="", package="", index=0, limit=20, timeout=10):
    err = _guard()
    if err:
        return err
    kw = _sel(text, contains, resource_id, class_name, desc, package)
    if not kw:
        return ("[参数缺失] 至少给一个条件：text / contains / resource_id / "
                "class_name / desc / package")
    d, err = _device()
    if err:
        return err
    t = _clamp_timeout(timeout, 10)
    els, total = _wait_matches(d, kw, limit=limit, index=index, timeout=t)
    cond = _cond_text(text, contains, resource_id, class_name, desc, package)
    if not els:
        return ("[!!] 没找到匹配的控件。\n"
                "  条件：%s\n"
                "  建议：先 android_uia_dump 导出控件树，看看真实的 text / "
                "resourceId 是什么" % cond)
    idx = max(0, int(index or 0))
    rows = ["[ok] 匹配 %d 个（条件：%s）" % (total, cond)]
    for i, el in enumerate(els[:int(limit or 20)]):
        rows.append(_fmt_el(i, _info_of(el), "<- 选中" if i == idx else ""))
    return "\n".join(rows)


# ── 工具 3：点击 ──────────────────────────────────────────────

@tool("android_uia_click",
      "点 Android 控件（按属性找，不依赖坐标）。默认点 index 指定的那个。"
      "long=true 走长按。比坐标点击稳：控件移动、分辨率变化都不影响。",
      _sel_params(("index", {"type": "integer",
                             "description": "点第几个匹配（从 0 开始）"}),
                  ("timeout", {"type": "integer",
                               "description": "最长等多少秒（上限 30）"}),
                  ("long", {"type": "boolean",
                            "description": "true=长按"})),
      [])
def android_uia_click(text="", contains="", resource_id="", class_name="",
                      desc="", package="", index=0, timeout=10, long=False):
    err = _guard()
    if err:
        return err
    kw = _sel(text, contains, resource_id, class_name, desc, package)
    if not kw:
        return "[参数缺失] 至少给一个定位条件（text / contains / resource_id …）"
    d, err = _device()
    if err:
        return err
    cond = _cond_text(text, contains, resource_id, class_name, desc, package)
    idx = max(0, int(index or 0))
    els, total = _wait_matches(d, kw, limit=idx + 1, index=idx,
                              timeout=_clamp_timeout(timeout, 10))
    if not els:
        return ("[!!] 没找到要点的控件。\n  条件：%s\n"
                "  建议先 android_uia_dump 看结构" % cond)
    if idx >= len(els):
        return ("[!!] 找到 %d 个，但要第 %d 个（从 0 开始）。\n  条件：%s"
                % (total, idx, cond))
    target = els[idx]
    info = _info_of(target)
    try:
        if long:
            target.long_click()
        else:
            target.click()
    except Exception as e:
        return ("[!!] 点击失败：%s: %s\n  控件：%s"
                % (type(e).__name__, e, _fmt_el(idx, info)))
    r = info.get("rect") or {}
    return ("[ok] 已%s控件 [%d]。\n  text=%r id=%s\n  中心 (%s,%s)"
            % ("长按" if long else "点击", idx,
               (info.get("text") or "")[:40], info.get("resource") or "-",
               r.get("cx"), r.get("cy")))


# ── 工具 4：输入 ──────────────────────────────────────────────

@tool("android_uia_input",
      "往 Android 控件里填文本（不依赖坐标）。先点一下聚焦，再写值。"
      "clear=true 会先清空原内容。set_text 失败时退回 send_keys 逐字打。",
      _sel_params(("value", {"type": "string", "description": "要写入的文本"}),
                  ("index", {"type": "integer",
                             "description": "写第几个匹配（从 0 开始）"}),
                  ("timeout", {"type": "integer",
                               "description": "最长等多少秒（上限 30）"}),
                  ("clear", {"type": "boolean",
                             "description": "先清空原内容，默认 true"})),
      ["value"])
def android_uia_input(value="", text="", contains="", resource_id="",
                      class_name="", desc="", package="", index=0,
                      timeout=10, clear=True):
    err = _guard()
    if err:
        return err
    kw = _sel(text, contains, resource_id, class_name, desc, package)
    if not kw:
        return "[参数缺失] 至少给一个定位条件（text / contains / resource_id …）"
    d, err = _device()
    if err:
        return err
    cond = _cond_text(text, contains, resource_id, class_name, desc, package)
    idx = max(0, int(index or 0))
    els, total = _wait_matches(d, kw, limit=idx + 1, index=idx,
                              timeout=_clamp_timeout(timeout, 10))
    if not els:
        return ("[!!] 没找到要填的控件。\n  条件：%s\n"
                "  建议先 android_uia_dump 看结构" % cond)
    if idx >= len(els):
        return ("[!!] 找到 %d 个，但要第 %d 个。\n  条件：%s" % (total, idx, cond))
    el = els[idx]
    # 先点一下聚焦：不少输入框不聚焦时 set_text 无效或写到别处
    try:
        el.click()
        time.sleep(0.15)
    except Exception as _e:
        _qnote(_e, "tools/android_uia.py:443")
    tried = []
    try:
        if clear:
            try:
                el.clear_text()
            except Exception as _e:
                _qnote(_e, "tools/android_uia.py:450")
        el.set_text(str(value))
        tried.append("set_text")
    except Exception as e:
        tried.append("set_text失败(%s)" % type(e).__name__)
        try:
            if clear:
                try:
                    el.clear_text()
                except Exception as _e:
                    _qnote(_e, "tools/android_uia.py:460")
            d.send_keys(str(value), clear=bool(clear))
            tried.append("send_keys")
        except Exception as e2:
            return ("[!!] 写入失败。\n  控件：%s\n  set_text: %s\n"
                    "  send_keys: %s: %s\n"
                    "  提示：确认这是个可编辑控件（dump 里找 EditText）"
                    % (cond, e, type(e2).__name__, e2))
    # 读回验证，别只说「成功了」
    got = ""
    try:
        got = (el.info or {}).get("text") or ""
    except Exception as _e:
        _qnote(_e, "tools/android_uia.py:473")
    same = (got == str(value))
    return ("[ok] 已写入控件 [%d]（%s）。\n  text=%r id=%s\n"
            "  期望 %r，读回 %r —— %s"
            % (idx, "+".join(tried), (text or contains or resource_id or "?")[:40],
               "", str(value)[:40], got[:40],
               "一致" if same else "不一致（有些输入框不回填 text，属正常）"))


# ── 工具 5：导出控件树 ────────────────────────────────────────

def _summarize_xml(xml, limit=40):
    """从控件树里挑出「有可定位属性」的节点，给人看。

    [2026-10-03 新增 · 真机实测驱动] 真机 dump 出来 129 个节点，其中只有
    15 个非空 text、19 个非空 content-desc、36 个非空 resource-id —— 剩下
    全是空属性的容器。而 dump 默认只回前面 6000 字符，**按顺序截基本只能
    看到系统 UI**（状态栏、手势条），真正要操作的应用节点全在后面。用户
    照这样看只会得出「找不到控件」的错误结论。

    所以先把「有用的节点」挑出来列清楚，原始 XML 附在后面当参考。
    """
    import re as _re
    out = []
    for nd in _re.findall(r"<node\b[^>]*>", xml):
        def g(k, _nd=nd):
            m = _re.search(r'\b%s="([^"]*)"' % k, _nd)
            return m.group(1) if m else ""

        txt = g("text").strip()
        dsc = g("content-desc").strip()
        rid = g("resource-id").strip()
        cls = g("class").strip()
        bnd = g("bounds").strip()
        if not (txt or dsc or rid):
            continue
        out.append("  %-3d %s\n      text=%r  desc=%r\n      id=%s\n"
                   "      class=%s  bounds=%s"
                   % (len(out) + 1,
                      "[可点]" if g("clickable") == "true" else "      ",
                      txt[:38], dsc[:28], rid or "-",
                      cls.split(".")[-1] or "-", bnd or "-"))
        if len(out) >= limit:
            out.append("  …（还有更多，见落盘文件）")
            break
    return out


@tool("android_uia_dump",
      "导出 Android 当前界面的控件树（XML）。找不到控件时先用它看真实结构："
      "text / resource-id / class / bounds 都在里面。XML 同时落盘到 "
      "data/android/ 下，返回头部和节点统计。",
      {"package": {"type": "string", "description": "只看某个包的节点（可选）"},
       "compressed": {"type": "boolean",
                      "description": "压缩输出（去掉不可见节点），默认 true"},
       "save": {"type": "boolean", "description": "是否落盘，默认 true"},
       "max_chars": {"type": "integer",
                     "description": "返回的 XML 最多多少字符"}},
      [])
def android_uia_dump(package="", compressed=True, save=True, max_chars=0):
    err = _guard()
    if err:
        return err
    d, err = _device()
    if err:
        return err
    try:
        xml = d.dump_hierarchy(compressed=bool(compressed))
    except Exception as e:
        return ("[!!] 导出控件树失败：%s: %s\n"
                "  排查：设备是否还在线（android_uia_connect 看一眼）、"
                "ATX agent 是否被系统杀掉（重新 connect 会重推）"
                % (type(e).__name__, e))
    if not isinstance(xml, str):
        xml = str(xml)
    if package:
        # 粗筛：只保留 mention 该包名的行，方便在大树里定位
        kept = [ln for ln in xml.splitlines() if package in ln]
        xml = "\n".join(kept) if kept else xml
    nodes = xml.count("<node")
    limit = int(max_chars or _DUMP_MAX_CHARS)
    saved = ""
    if save:
        p = _dump_path()
        try:
            import io
            with io.open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(xml)
            saved = p
        except Exception as e:
            saved = "(落盘失败：%s)" % type(e).__name__
    head = xml[:limit]
    tail = "" if len(xml) <= limit else \
        "\n…（还有 %d 字符，完整内容见落盘文件）" % (len(xml) - limit)
    rows = ["[ok] 控件树已导出。节点 %d 个，共 %d 字符。" % (nodes, len(xml))]
    if saved:
        rows.append("  落盘：%s" % saved)
    if package:
        rows.append("  过滤包名：%s" % package)
    # [2026-10-03] 先列可定位节点：原始 XML 按顺序截出来大多是空容器，
    # 真正能用来查的 text/id/desc 在后面，不看这个等于白 dump。
    summ = _summarize_xml(xml)
    if summ:
        rows.append("")
        rows.append("── 有定位属性的节点（拿来当 find 的条件）──")
        rows.extend(summ)
    else:
        rows.append("")
        rows.append("── 没找到任何带 text/desc/resource-id 的节点"
                    "（界面可能全是自绘控件）──")
    rows.append("")
    rows.append("── 原始 XML（前 %d 字符）──" % limit)
    rows.append(head + tail)
    return "\n".join(rows)


# ── 工具 6：等待控件出现 ──────────────────────────────────────

@tool("android_uia_wait",
      "等某个 Android 控件出现，最多等 timeout 秒（默认 15，上限 30）。"
      "用于「点完提交等结果出来」这类场景，比死等固定秒数可靠。"
      "找到就返回它的信息；超时返回最后状态并给排查建议。",
      _sel_params(("timeout", {"type": "integer",
                               "description": "最长等多少秒（默认 15，上限 30）"})),
      [])
def android_uia_wait(text="", contains="", resource_id="", class_name="",
                     desc="", package="", timeout=15):
    err = _guard()
    if err:
        return err
    kw = _sel(text, contains, resource_id, class_name, desc, package)
    if not kw:
        return "[参数缺失] 至少给一个等待条件（text / contains / resource_id …）"
    d, err = _device()
    if err:
        return err
    cond = _cond_text(text, contains, resource_id, class_name, desc, package)
    t0 = time.time()
    els, total = _wait_matches(d, kw, limit=1, index=0,
                              timeout=_clamp_timeout(timeout, 15))
    el_ms = time.time() - t0
    if not els:
        return ("[!!] 等了 %.1f 秒，控件还是没出现。\n  条件：%s\n"
                "  排查：1) android_uia_dump 看看当前界面到底是什么；"
                "2) 确认上一步操作真的生效了；3) 条件是不是写太严"
                "（试试 contains 代替 text）" % (el_ms, cond))
    info = _info_of(els[0])
    return ("[ok] 控件出现了，用时 %.2f 秒。\n  条件：%s\n%s"
            % (el_ms, cond, _fmt_el(0, info, "<- 命中")))
