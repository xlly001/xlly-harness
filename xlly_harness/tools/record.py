# -*- coding: utf-8 -*-
"""录制与回放（pynput）—— 把一次真实键鼠操作录下来，存 JSON，再放回去。

[2026-10-03 新增 · 录制第二批] 6 个工具：
    record_start / record_stop      平台无关主名
    win_record_start / win_record_stop   Windows 专属别名
    macro_play                      回放录制文件
    record_save_skill               把录制沉淀成技能

硬性约定（主人拍板）：
- 基于 pynput；后台线程记录 时间戳 / 动作类型 / 参数 / 关键截图
- 紧急停止热键 Ctrl+Alt+Q，录制和回放都生效
- 文件存 ~/.xlly_harness/recordings/，JSON 格式
- 单次操作都有上限，不无限等

[!!] 本文件不碰 api.py / repl.py，纯新增模块。
"""
from __future__ import annotations

import io
import json
import os
import sys
import threading
import time

from .registry import tool
from ..quiet import note as _qnote

EMERGENCY_HOTKEY = "<ctrl>+<alt>+q"
MAX_EVENTS = 20000        # 单次录制事件硬上限，防止失控刷爆内存
MOVE_MIN_DT = 0.04        # 鼠标移动采样间隔（秒）
MOVE_MIN_DIST = 6         # 鼠标移动最小位移（像素）
MAX_SHOTS = 60            # 关键截图上限
SHOT_MIN_GAP = 0.8        # 两张截图最小间隔（秒）
FLUSH_EVERY = 300         # 每多少个事件落一次盘（防崩溃丢档）
AUTO_REPEAT_GAP = 0.05    # 同键间隔 < 此值判为键盘自动重复，折叠掉只留第一条

_REC = None
_REC_LOCK = threading.Lock()
_PLAY_LOCK = threading.Lock()

# ── 基础工具函数 ──────────────────────────────────────────

def _root_dir():
    try:
        from .. import config
        return config.ROOT_DIR
    except Exception:
        return os.path.join(os.path.expanduser("~"), ".xlly_harness")

def _rec_dir():
    d = os.path.join(_root_dir(), "recordings")
    os.makedirs(d, exist_ok=True)
    return d

def _pynput_guard():
    """pynput 只在桌面系统可用；Termux / Android 会拿不到。"""
    if os.environ.get("PREFIX", "").find("com.termux") >= 0 or \
       "com.termux" in os.environ.get("HOME", ""):
        return ("[错误] 录制回放需要桌面环境（Windows / Linux / macOS），"
                "当前是 Termux/Android，pynput 用不了。")
    try:
        import pynput  # noqa: F401
        return ""
    except Exception:
        return ("[错误] 没装 pynput，录制回放没法用。\n"
                "  装它：pip install pynput\n"
                "  装完不用重启，这个工具是懒加载的。")

def _win_only_guard():
    if not sys.platform.startswith("win"):
        return ("[错误] win_record_* 是 Windows 专用别名，"
                "当前平台 %s。请用平台无关的 record_start / record_stop。"
                % sys.platform)
    return ""

def _key_encode(key):
    """把 pynput 的按键对象转成可 JSON 化的 dict。"""
    try:
        ch = getattr(key, "char", None)
        if ch is not None:
            return {"kind": "char", "value": ch, "vk": getattr(key, "vk", None)}
    except Exception as _e:
        _qnote(_e, "tools/record.py:83")
    nm = getattr(key, "name", None)
    if nm:
        return {"kind": "special", "value": nm, "vk": getattr(key, "vk", None)}
    vk = getattr(key, "vk", None)
    return {"kind": "vk", "value": vk, "vk": vk}

def _key_decode(rec):
    """把 dict 还原成可以喂给 Controller 的按键对象。"""
    try:
        from pynput.keyboard import Key, KeyCode
    except Exception:
        return None
    rec = rec or {}
    kind = rec.get("kind")
    val = rec.get("value")
    if kind == "special":
        return getattr(Key, str(val), None)
    if kind == "char":
        return val
    try:
        if val is not None:
            return KeyCode.from_vk(int(val))
    except Exception as _e:
        _qnote(_e, "tools/record.py:107")
    return None

_VK_NAMES = {
    8: "backspace", 9: "tab", 13: "enter", 16: "shift", 17: "ctrl",
    18: "alt", 19: "pause", 20: "capslock", 27: "esc", 32: "space",
    33: "pageup", 34: "pagedown", 35: "end", 36: "home",
    37: "left", 38: "up", 39: "right", 40: "down",
    45: "insert", 46: "delete", 91: "win", 92: "win",
    112: "f1", 113: "f2", 114: "f3", 115: "f4", 116: "f5", 117: "f6",
    118: "f7", 119: "f8", 120: "f9", 121: "f10", 122: "f11", 123: "f12",
}

_VK_READABLE = {}
for _c in range(ord("0"), ord("9") + 1):
    _VK_READABLE[_c] = chr(_c)
for _c in range(ord("A"), ord("Z") + 1):
    _VK_READABLE[_c] = chr(_c).lower()
for _i, _c in enumerate(")!@#$%^&*("):
    _VK_READABLE[48 + _i] = _c
_VK_READABLE.update({186: ";", 187: "=", 188: ",", 189: "-", 190: ".",
                     191: "/", 192: "`", 219: "[", 220: "\\",
                     221: "]", 222: "'", 32: "space"})


def _key_text(rec):
    """把一条按键记录渲染成人能读的名字。

    [2026-10-03 fix] 之前 vk-only 的按键直接 str(value)，报告里显示成
    「81」——看不出是哪个键。现在查一遍可读表：81 显示成 q，
    未知的退回 vk 数字并标注，不假装知道。
    """
    rec = rec or {}
    kind = rec.get("kind")
    val = rec.get("value")
    if kind == "char":
        return repr(val)
    if kind == "special":
        return str(val)
    vk = rec.get("vk")
    if not isinstance(vk, int):
        try:
            vk = int(val)
        except Exception:
            vk = None
    if vk in _VK_NAMES:
        return "%s (vk %d)" % (_VK_NAMES[vk], vk)
    if vk in _VK_READABLE:
        return "%s (vk %d)" % (_VK_READABLE[vk], vk)
    return "vk %s" % vk

def _btn_obj(name):
    try:
        from pynput.mouse import Button
    except Exception:
        return None
    return {"left": Button.left, "right": Button.right,
            "middle": Button.middle}.get(str(name), Button.left)

def _grab(path):
    """抓一张全屏截图，失败返回 False（不抛）。"""
    try:
        from PIL import ImageGrab
        ImageGrab.grab().save(path)
        return True
    except Exception:
        return False

def _screen_size():
    try:
        from PIL import ImageGrab
        return list(ImageGrab.grab().size)
    except Exception:
        return [0, 0]

def _describe_events(events, limit=200):
    out = []
    for i, ev in enumerate(events[:limit], 1):
        typ = ev.get("type")
        t = ev.get("t", 0.0) or 0.0
        if typ == "mouse_move":
            continue
        if typ == "mouse_click":
            act = "按下" if ev.get("pressed") else "抬起"
            shot = " [截图]" if ev.get("shot") else ""
            out.append("%6.2fs [%d] 鼠标%s %s%s (%s,%s)"
                       % (t, i, act, ev.get("button"), shot,
                          ev.get("x"), ev.get("y")))
        elif typ == "mouse_scroll":
            out.append("%6.2fs [%d] 滚轮 (%s,%s) d=(%s,%s)"
                       % (t, i, ev.get("x"), ev.get("y"),
                          ev.get("dx"), ev.get("dy")))
        elif typ in ("key_press", "key_release"):
            out.append("%6.2fs [%d] 按键%s %s"
                       % (t, i, "按下" if typ == "key_press" else "抬起",
                          _key_text(ev.get("key"))))
    if len(events) > limit:
        out.append("... 还有 %d 个事件未列出" % (len(events) - limit))
    return out

# ── 录制器 ────────────────────────────────────────────────

class _Recorder(object):
    def __init__(self, label="", shots=True):
        self.lock = threading.Lock()
        self.events = []
        self.counts = {"mouse_move": 0, "mouse_click": 0,
                       "mouse_scroll": 0, "key_press": 0,
                       "key_release": 0, "shot": 0,
                       "key_repeat": 0}   # 被折叠掉的键盘自动重复条数
        self.stopped = False
        self.stop_reason = ""
        self.shots = bool(shots)
        self.t0 = time.time()
        self.last_move = 0.0
        self.last_shot = 0.0
        self.label = str(label or "")
        self.dir = _rec_dir()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        safe = "".join(c for c in self.label if c.isalnum() or c in "-_")[:24]
        tail = ("_" + safe) if safe else ""
        self.name = "rec_%s%s.json" % (stamp, tail)
        self.path = os.path.join(self.dir, self.name)
        self.shot_dir = os.path.join(self.dir, "shots_%s%s" % (stamp, tail))
        self.screen = _screen_size()
        self.platform = sys.platform
        self._ml = self._kl = self._hot = None
        self._shot_n = 0
        self._mods = set()      # [2026-10-03] 自判热键用：当前按住的修饰键
        self._last_key = None   # 上一条 key_press（含被折叠掉的），自动重复判定用

    # -- 事件写入 --

    def _is_auto_repeat(self, ev):
        """这一条是不是「键盘自动重复」，是就该折叠掉。

        [2026-10-03 新增] 起因是实测：主人按住 Q 两秒，录进来 66 条
        key_press，全是同一个 vk 81、间隔 30ms 上下。录成的宏又臭又长，
        回放还得老老实实重放这些垃圾。

        判据：和「上一次见到的 key_press」同键（优先比 vk，没有 vk 就比
        kind+value），且时间差 < AUTO_REPEAT_GAP。第一条保留（它表示
        「这个键被按下了」），后续重复丢弃、只累加 counts["key_repeat"]。
        真人连按两次同一键（间隔通常 > 100ms）不会被误折叠。

        [!!] 参考对象必须是 _last_key（每次 key_press 都更新，含被折叠
        的那些），**不能**用 self.events[-1] —— 折叠掉的不进列表，参考
        时刻就不前进，30ms 的重复会被隔一条漏掉一条（实测 66 条只折叠成
        33 条，正好一半）。
        """
        try:
            if ev.get("type") != "key_press":
                return False
            prev = self._last_key
            if not prev:
                return False
            a = prev.get("key") or {}
            b = ev.get("key") or {}
            if (a.get("vk"), a.get("kind"), a.get("value")) != \
               (b.get("vk"), b.get("kind"), b.get("value")):
                return False
            dt = float(ev.get("t", 0.0)) - float(prev.get("t", 0.0))
            return 0.0 <= dt < AUTO_REPEAT_GAP
        except Exception:
            return False

    def _add(self, ev):
        if self.stopped:
            return
        if ev.get("type") == "key_press":
            rep = self._is_auto_repeat(ev)
            # 无论留不留，都要推进「上一次见到的按键」
            self._last_key = ev
            if rep:
                with self.lock:
                    self.counts["key_repeat"] = \
                        self.counts.get("key_repeat", 0) + 1
                return
        with self.lock:
            if len(self.events) >= MAX_EVENTS:
                if not self.stop_reason:
                    self.stop_reason = "事件数达上限 %d，自动停止" % MAX_EVENTS
                self.stopped = True
                return
            self.events.append(ev)
            n = len(self.events)
        if n % FLUSH_EVERY == 0:
            try:
                self._write(final=False)
            except Exception as _e:
                _qnote(_e, "tools/record.py:297")

    def _shot(self, tag):
        if not self.shots or self.stopped:
            return ""
        now = time.time()
        if self._shot_n >= MAX_SHOTS or (now - self.last_shot) < SHOT_MIN_GAP:
            return ""
        self.last_shot = now
        self._shot_n += 1
        try:
            os.makedirs(self.shot_dir, exist_ok=True)
        except Exception:
            return ""
        fn = "%04d_%s.png" % (self._shot_n, str(tag)[:16])
        full = os.path.join(self.shot_dir, fn)
        if _grab(full):
            with self.lock:
                self.counts["shot"] += 1
            return os.path.relpath(full, self.dir).replace(os.sep, "/")
        return ""

    # -- pynput 回调 --
    def _on_move(self, x, y):
        now = time.time()
        if (now - self.last_move) < MOVE_MIN_DT:
            return
        self.last_move = now
        with self.lock:
            if self.events:
                p = self.events[-1]
                if p.get("type") == "mouse_move" and \
                   abs(p.get("x", 0) - x) < MOVE_MIN_DIST and \
                   abs(p.get("y", 0) - y) < MOVE_MIN_DIST:
                    return
            self.counts["mouse_move"] += 1
        self._add({"t": round(now - self.t0, 4), "type": "mouse_move",
                   "x": int(x), "y": int(y)})

    def _on_click(self, x, y, button, pressed):
        tag = "click_%s" % getattr(button, "name", "?")
        shot = self._shot(tag) if pressed else ""
        with self.lock:
            self.counts["mouse_click"] += 1
        self._add({"t": round(time.time() - self.t0, 4),
                   "type": "mouse_click", "x": int(x), "y": int(y),
                   "button": getattr(button, "name", str(button)),
                   "pressed": bool(pressed), "shot": shot})

    def _on_scroll(self, x, y, dx, dy):
        with self.lock:
            self.counts["mouse_scroll"] += 1
        self._add({"t": round(time.time() - self.t0, 4),
                   "type": "mouse_scroll", "x": int(x), "y": int(y),
                   "dx": int(dx), "dy": int(dy)})

    def _combo_hit(self, key):
        """在录制器自己的键盘监听里识别 Ctrl+Alt+Q。

        [2026-10-03 fix · 热键实测永不触发] 原来只靠 pynput 的 GlobalHotKeys。
        实测：对象建起来了（没抛异常），但按下去毫无反应。原因是被注入的按键
        到达监听器时只带 vk=81、char 是 None（合成键拿不到键盘布局映射），
        而 GlobalHotKeys 是按 '<ctrl>+<alt>+q' 做 canonical 字符串匹配的，
        需要一个 char 'q' 才可能对上 —— 于是永远匹配不上。

        这里不依赖那套匹配：自己记住按下的修饰键，再看到 q（char 或 vk 81
        都认）就算命中。真人手按同样走这条路，且不挑终端。
        """
        nm = getattr(key, "name", None)
        if nm in ("ctrl_l", "ctrl_r", "ctrl"):
            self._mods.add("ctrl")
            return False
        if nm in ("alt_l", "alt_r", "alt", "alt_gr"):
            self._mods.add("alt")
            return False
        ch = getattr(key, "char", None)
        vk = getattr(key, "vk", None)
        is_q = (ch in ("q", "Q")) or (vk == 81)
        return bool(is_q and "ctrl" in self._mods and "alt" in self._mods)

    def _mods_release(self, key):
        nm = getattr(key, "name", None)
        if nm in ("ctrl_l", "ctrl_r", "ctrl"):
            self._mods.discard("ctrl")
        elif nm in ("alt_l", "alt_r", "alt", "alt_gr"):
            self._mods.discard("alt")

    def _on_press(self, key):
        # 先判热键。注意要在拿 self.lock 之前判：_hotkey -> stop -> _write
        # 自己也会去拿这把锁，先拿了就死锁。
        try:
            if self._combo_hit(key):
                self._hotkey()
                return
        except Exception as _e:
            _qnote(_e, "tools/record.py:392")
        with self.lock:
            self.counts["key_press"] += 1
        self._add({"t": round(time.time() - self.t0, 4),
                   "type": "key_press", "key": _key_encode(key)})

    def _on_release(self, key):
        try:
            self._mods_release(key)
        except Exception as _e:
            _qnote(_e, "tools/record.py:402")
        with self.lock:
            self.counts["key_release"] += 1
        self._add({"t": round(time.time() - self.t0, 4),
                   "type": "key_release", "key": _key_encode(key)})

    def _hotkey(self):
        self.stop_reason = "紧急停止热键 Ctrl+Alt+Q"
        self.stop()

    # -- 生命周期 --
    def start(self):
        from pynput import mouse as p_mouse, keyboard as p_key
        self._ml = p_mouse.Listener(on_move=self._on_move,
                                    on_click=self._on_click,
                                    on_scroll=self._on_scroll)
        self._kl = p_key.Listener(on_press=self._on_press,
                                  on_release=self._on_release)
        self._ml.start()
        self._kl.start()
        try:
            self._hot = p_key.GlobalHotKeys({EMERGENCY_HOTKEY: self._hotkey})
            self._hot.start()
        except Exception:
            self._hot = None
        return self

    def _payload(self, final=True):
        with self.lock:
            evs = list(self.events)
            counts = dict(self.counts)
        return {
            "version": 1,
            "label": self.label,
            "platform": self.platform,
            "screen": self.screen,
            "started": time.strftime("%Y-%m-%d %H:%M:%S",
                                     time.localtime(self.t0)),
            "duration": round(time.time() - self.t0, 3),
            "stop_reason": self.stop_reason or ("用户停止" if final else "进行中"),
            "counts": counts,
            "events": evs,
        }

    def _write(self, final=True):
        data = self._payload(final)
        tmp = self.path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            # [2026-10-13 修·审计发现] 补 flush + fsync（原来只有 tmp + replace）。
            # 这是"操作录制"的录像文件：掉电留下空文件后，回放会是一片空白，
            # 而用户以为录到了（本项目的失败形态：不报错地丢数据）。
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                _qnote(_e_fsync, "tools/record:RecordSession._write:fsync")
        os.replace(tmp, self.path)
        return data

    def stop(self, reason=""):
        # [2026-10-03 fix] 不覆盖已有的 stop_reason。热键停掉时已经写了
        # 「紧急停止热键 Ctrl+Alt+Q」，事后再调一次 record_stop(reason=..)
        # 会把这条更有信息量的原因冲掉。第一个原因优先，后来的只当补充。
        if reason and not self.stop_reason:
            self.stop_reason = reason
        self.stopped = True
        for lsn in (self._ml, self._kl, self._hot):
            if lsn is None:
                continue
            try:
                lsn.stop()
            except Exception as _e:
                _qnote(_e, "tools/record.py:467")
        for lsn in (self._ml, self._kl, self._hot):
            if lsn is None:
                continue
            try:
                lsn.join(timeout=1.0)
            except Exception as _e:
                _qnote(_e, "tools/record.py:474")
        data = self._write(final=True)
        return self.path, data

# ── 参数表 ────────────────────────────────────────────────

_REC_START_P = {
    "label": {"type": "string",
              "description": "给这次录制起个名（会进文件名和标签），可空"},
    "shots": {"type": "boolean",
              "description": "是否在关键动作时截图，默认 true"},
}

_PLAY_P = {
    "path": {"type": "string",
             "description": "录制文件路径（record_stop 返回的那个）"},
    "speed": {"type": "number",
              "description": "播放倍速，1.0=原速，2.0=两倍快，默认 1.0"},
    "max_wait": {"type": "number",
                 "description": "单次等待上限（秒），默认 2.0，防止长停顿原样卡住"},
    "dry_run": {"type": "boolean",
                "description": "只演练不真操作：打印将要执行的动作序列"},
}

_SAVE_SKILL_P = {
    "path": {"type": "string", "description": "录制文件路径"},
    "name": {"type": "string",
             "description": "技能名，英文下划线，如 login_flow"},
    "description": {"type": "string",
                    "description": "一句话说明这个宏干什么"},
    "tags": {"type": "array", "items": {"type": "string"},
             "description": "技能标签，默认自动加 macro / recorded"},
}

# ── 工具：record_start ────────────────────────────────────

@tool("record_start",
      "开始录制键鼠操作（pynput，后台线程）。记录带时间戳的动作序列，"
      "关键动作顺带截图。紧急停止热键 Ctrl+Alt+Q，或调 record_stop 收尾。"
      "录制文件存 ~/.xlly_harness/recordings/*.json。"
      "开录前先用 record_stop 结束上一次会话，避免叠加。",
      _REC_START_P, [])
def record_start(label="", shots=True):
    global _REC
    err = _pynput_guard()
    if err:
        return err
    with _REC_LOCK:
        if _REC is not None and not _REC.stopped:
            return ("[!!] 已经在录了（文件 %s）。先 record_stop 收尾再开新的。"
                    % _REC.path)
        try:
            _REC = _Recorder(label=label, shots=shots).start()
        except Exception as e:
            _REC = None
            return "[错误] 启动录制失败：%s: %s" % (type(e).__name__, e)
        rec = _REC
    return ("[ok] 开始录制。\n"
            "  文件：%s\n"
            "  截图：%s\n"
            "  紧急停止：Ctrl+Alt+Q\n"
            "  停止并保存：调 record_stop"
            % (rec.path, "开" if rec.shots else "关"))

# ── 工具：record_stop ─────────────────────────────────────

@tool("record_stop",
      "停止录制并落盘。返回事件统计和文件路径。"
      "可用 reason 备注这次为什么停。",
      {"reason": {"type": "string",
                  "description": "停止原因备注，可空"}},
      [])
def record_stop(reason=""):
    global _REC
    with _REC_LOCK:
        rec = _REC
        if rec is None:
            return "[!!] 当前没有在录制。"
        if rec.stopped and not rec.events:
            return "[!!] 上一次录制已经停了，没有新内容。"
        try:
            path, data = rec.stop(reason=reason)
        except Exception as e:
            return "[错误] 停止录制时出错：%s: %s" % (type(e).__name__, e)
        _REC = None
    c = data.get("counts") or {}
    # [2026-10-03] 折叠掉的自动重复条数也报出来，别偷偷吞掉
    extra = ""
    if c.get("key_repeat"):
        extra = "  （已折叠 %d 条键盘自动重复）\n" % c.get("key_repeat")
    return ("[ok] 录制已保存。\n"
            "  文件：%s\n"
            "  时长：%.2f 秒\n"
            "  事件：%d 个（鼠标移动 %d / 点击 %d / 滚轮 %d / "
            "按键按下 %d · 抬起 %d）\n"
            "  关键截图：%d 张\n"
            "%s"
            "  停止原因：%s\n"
            "  下一步：macro_play 回放，或 record_save_skill 沉淀成技能"
            % (path, data.get("duration", 0), len(data.get("events") or []),
               c.get("mouse_move", 0), c.get("mouse_click", 0),
               c.get("mouse_scroll", 0), c.get("key_press", 0),
               c.get("key_release", 0), c.get("shot", 0),
               extra,
               data.get("stop_reason", "")))


# ── 工具：macro_play ──────────────────────────────────────

def _load_rec(path):
    if not path:
        return None, "[参数缺失] 需要 path（录制文件路径）"
    if not os.path.isabs(path):
        path = os.path.join(_rec_dir(), path)
    if not os.path.exists(path):
        return None, ("[!!] 找不到录制文件：%s\n"
                      "  目录里的录制文件：\n    %s"
                      % (path, "\n    ".join(
                          sorted(os.listdir(_rec_dir()))[:20]) or "(空)"))
    try:
        with io.open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return None, "[错误] 读录制文件失败：%s: %s" % (type(e).__name__, e)
    if not isinstance(data, dict) or "events" not in data:
        return None, "[错误] 文件格式不对，不像录制文件：%s" % path
    return data, ""

def _play(data, speed=1.0, max_wait=2.0, cancel=None):
    """按事件序列回放；cancel 是可调用的中断检查。返回 (执行数, 中断原因)。"""
    from pynput.mouse import Controller as MC
    from pynput.keyboard import Controller as KC
    mouse, kb = MC(), KC()
    speed = float(speed) if speed and float(speed) > 0 else 1.0
    max_wait = float(max_wait) if max_wait and float(max_wait) > 0 else 2.0
    done = 0
    prev_t = 0.0
    for ev in data.get("events") or []:
        if cancel and cancel():
            return done, "紧急停止热键 Ctrl+Alt+Q"
        t = float(ev.get("t") or 0.0)
        gap = (t - prev_t) / speed
        prev_t = t
        if gap > 0:
            time.sleep(min(gap, max_wait))
        typ = ev.get("type")
        try:
            if typ == "mouse_move":
                mouse.position = (int(ev.get("x", 0)), int(ev.get("y", 0)))
            elif typ == "mouse_click":
                mouse.position = (int(ev.get("x", 0)), int(ev.get("y", 0)))
                b = _btn_obj(ev.get("button"))
                if b is not None:
                    if ev.get("pressed"):
                        mouse.press(b)
                    else:
                        mouse.release(b)
            elif typ == "mouse_scroll":
                mouse.scroll(int(ev.get("dx", 0)), int(ev.get("dy", 0)))
            elif typ == "key_press":
                k = _key_decode(ev.get("key"))
                if k is not None:
                    kb.press(k)
            elif typ == "key_release":
                k = _key_decode(ev.get("key"))
                if k is not None:
                    kb.release(k)
            done += 1
        except Exception:
            continue
    return done, ""

def _make_hotkey_watch():
    """装一个真正能生效的 Ctrl+Alt+Q 监听，返回 (listener, 命中标志)。

    [2026-10-03] 不用 pynput 的 GlobalHotKeys —— 它按 canonical 字符串
    '<ctrl>+<alt>+q' 匹配，需要 char 'q'；而后台进程里按键常常只带 vk
    （实测永不触发，见 _Recorder._combo_hit 的注释）。这里 char 和 vk 81
    都认，和录制侧同一套判据。
    """
    flag = {"hit": False}
    mods = set()

    def _on_press(key):
        nm = getattr(key, "name", None)
        if nm in ("ctrl_l", "ctrl_r", "ctrl"):
            mods.add("ctrl")
            return
        if nm in ("alt_l", "alt_r", "alt", "alt_gr"):
            mods.add("alt")
            return
        ch = getattr(key, "char", None)
        vk = getattr(key, "vk", None)
        if (ch in ("q", "Q") or vk == 81) and "ctrl" in mods and "alt" in mods:
            flag["hit"] = True

    def _on_release(key):
        nm = getattr(key, "name", None)
        if nm in ("ctrl_l", "ctrl_r", "ctrl"):
            mods.discard("ctrl")
        elif nm in ("alt_l", "alt_r", "alt", "alt_gr"):
            mods.discard("alt")

    try:
        from pynput import keyboard as p_key
        lsn = p_key.Listener(on_press=_on_press, on_release=_on_release)
        lsn.start()
        return lsn, flag
    except Exception:
        return None, flag


@tool("macro_play",
      "回放一份录制文件（pynput 重放键鼠）。回放前会过审批闸门，"
      "回放中 Ctrl+Alt+Q 可紧急停止。dry_run=true 只打印动作序列不真操作，"
      "建议第一次先 dry_run 看一眼再实放。",
      _PLAY_P, ["path"])
def macro_play(path, speed=1.0, max_wait=2.0, dry_run=False):
    err = _pynput_guard()
    if err:
        return err
    data, e = _load_rec(path)
    if e:
        return e
    events = data.get("events") or []
    if not events:
        return "[!!] 这份录制里没有事件，没法回放。"
    # [2026-10-03 fix · 真回放一跑就暴露的致命 bug]
    # 原来是 `with _PLAY_LOCK:` 里面再 `_PLAY_LOCK.acquire(blocking=False)`——
    # with 已经把非重入锁拿到了，下一行再拿必然返回 False，于是 macro_play
    # **永远**回「已经在回放中」，一次都放不成。
    # 只留非阻塞 acquire 这一条路：拿到就跑，拿不到才拒绝并发。
    #
    # [2026-10-03 fix · dry_run 测试盲区] 拿锁必须在 dry_run 判断之前。
    # 原来 dry_run 在拿锁前就 return，锁那段代码从来没被任何 dry_run 测试
    # 碰到过 —— 上面那个致命 bug 就是这么活下来的（所有测试都报绿）。
    # 现在 dry_run 也走「拿锁 -> 干活 -> 释放」的完整路径：锁一坏，测试就红。
    if not _PLAY_LOCK.acquire(blocking=False):
        return "[!!] 已经在回放中，等它跑完或 Ctrl+Alt+Q 停掉。"
    try:
        if dry_run:
            lines = _describe_events(events, limit=120)
            return ("[ok] 演练模式（未真操作）。共 %d 个事件，时长 %.2f 秒。\n%s"
                    % (len(events), data.get("duration", 0), "\n".join(lines)))
        try:
            from .sandbox import approval_gate
            gate = approval_gate("回放键鼠宏", "文件 %s" % path, "caution")
            if gate and str(gate).startswith("[!!]"):
                return "回放被审批闸门拦下：\n%s" % gate
        except Exception as _e:
            _qnote(_e, "tools/record.py:724")
        # 回放期间的紧急停止：用自家的 vk 判据（GlobalHotKeys 在这里不生效）
        hot, stop_flag = _make_hotkey_watch()
        try:
            done, why = _play(data, speed=speed, max_wait=max_wait,
                              cancel=lambda: stop_flag["hit"])
        finally:
            if hot is not None:
                try:
                    hot.stop()
                except Exception as _e:
                    _qnote(_e, "tools/record.py:735")
        if why:
            # [2026-10-03 fix] 前缀用 [中断] 而不是 [!!]：registry.ERR_PREFIXES
            # 里含 "[!!]"，用它会把「用户主动按 Ctrl+Alt+Q 停掉回放」记成
            # 工具失败，污染失败统计 —— 和当年 intent/styled_output 成功被
            # 当失败是同一类毛病。[中断] 不在 ERR_PREFIXES 里，已核对。
            return "[中断] 回放被中断（%s）。已执行 %d / %d 个事件。" % (
                why, done, len(events))
        return ("[ok] 回放完成。执行 %d / %d 个事件，倍速 %.2f。"
                % (done, len(events), float(speed or 1.0)))
    finally:
        try:
            _PLAY_LOCK.release()
        except Exception as _e:
            _qnote(_e, "tools/record.py:749")

# ── 工具：record_save_skill ───────────────────────────────

@tool("record_save_skill",
      "把一份录制文件沉淀成可复用技能（Skills）。技能正文自动生成："
      "动作步骤清单 + 事件统计 + 文件路径。"
      "同名技能默认不覆盖，要覆盖得走 skill_upgrade。",
      _SAVE_SKILL_P, ["path", "name", "description"])
def record_save_skill(path, name, description, tags=None):
    data, e = _load_rec(path)
    if e:
        return e
    events = data.get("events") or []
    c = data.get("counts") or {}
    steps = _describe_events(events, limit=150)
    body = "\n".join([
        "# %s" % name,
        "",
        description,
        "",
        "## 来源",
        "- 录制文件：`%s`" % path,
        "- 录制时长：%.2f 秒，共 %d 个事件" % (
            data.get("duration", 0), len(events)),
        "- 平台：%s" % data.get("platform", "?"),
        "",
        "## 事件统计",
        "- 鼠标移动 %d / 点击 %d / 滚轮 %d" % (
            c.get("mouse_move", 0), c.get("mouse_click", 0),
            c.get("mouse_scroll", 0)),
        "- 按键按下 %d / 抬起 %d" % (
            c.get("key_press", 0), c.get("key_release", 0)),
        "- 关键截图 %d 张" % c.get("shot", 0),
        "",
        "## 动作步骤",
        "",
    ] + steps + [
        "",
        "",
        "## 复用方式",
        "- 直接放：调 macro_play(path=\"%s\")" % path,
        "- 想改造：照着上面的步骤序列重写，再逐步替换成控件级操作"
        "（uia_find / uia_click / uia_input），比坐标回放稳。",
    ])
    tg = list(tags or [])
    for extra in ("macro", "recorded"):
        if extra not in tg:
            tg.append(extra)
    try:
        from ..skills.store import save_skill
        p, created = save_skill(name, description, body, tg,
                                status="draft", force=False)
    except Exception as ex:
        return "[错误] 存技能失败：%s: %s" % (type(ex).__name__, ex)
    if not created:
        return ("[跳过] 技能已存在：%s（未覆盖）。要更新用 skill_upgrade。"
                % name)
    return ("[ok] 已把录制沉淀成技能：%s\n"
            "  技能文件：%s\n"
            "  引用录制：%s\n"
            "  下一步：skill_run(\"%s\") 试跑，满意后用 skill_status 升 stable"
            % (name, p, path, name))

# ── Windows 专属别名 ──────────────────────────────────────

def _make_win_alias(alias_name, desc, fn, params, required):
    def wrapper(**kw):
        guard = _win_only_guard()
        if guard:
            return guard
        return fn(**kw)
    wrapper.__name__ = alias_name
    return tool(alias_name, desc, params, required)(wrapper)

_make_win_alias(
    "win_record_start",
    "Windows 专属别名，等价 record_start（强制走 Windows 后端）",
    record_start, _REC_START_P, [])
_make_win_alias(
    "win_record_stop",
    "Windows 专属别名，等价 record_stop（强制走 Windows 后端）",
    record_stop, {"reason": {"type": "string",
                             "description": "停止原因备注，可空"}}, [])
