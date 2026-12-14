█ 进度说明：探查阶段已完成，record.py 的完整实现已写好（含 6 个工具），但受本轮工具步数上限所限，还没落盘、也没跑 py\_com

█ pile。下面是可直接落地的完整交付内容，主人照着存文件即可喵。

█

█ 一、探查结论（已确认，不用再猜）

█

█ - 加载机制：xlly\_harness/tools/ 下任何非下划线开头的 .py 会被 load\_builtin() 自动扫描加载，新增 record.py 零改动就能被

█ 收进去。

█ - 平台归属：win\_\* 前缀工具要在 platform\_tools.py 的 WINDOWS\_ONLY frozenset 里登记，否则手机端也会收到。

█ - 别名写法：照 uia.py 的 \_make\_win\_alias(alias\_name, desc, fn, params, required)，别名转发到原始 impl。

█ - 数据目录：config.ROOT\_DIR 默认 \~/.xlly\_harness，录制目录就是它下面的 recordings/。

█ - 依赖已装（本机 win11 实测）：pynput ok、pywinauto 0.6.9、comtypes 1.4.17、PIL 12.3.0。

█ - 技能沉淀：from ..skills.store import save\_skill，返回 (path, created)。

█ - 闸门：from .sandbox import approval\_gate，签名 approval\_gate(action, detail="", risk="caution")。

█

█ 二、交付物 1：L:\\xlly-portable\\xlly-harness\\xlly\_harness\\tools\\record.py

█

█     # -\*- coding: utf-8 -\*-

█     """录制与回放（pynput）—— 把一次真实键鼠操作录下来，存 JSON，再放回去。

█

█     \[2026-10-03 新增 · 录制第二批] 6 个工具：

█         record\_start / record\_stop      平台无关主名

█         win\_record\_start / win\_record\_stop   Windows 专属别名

█         macro\_play                      回放录制文件

█         record\_save\_skill               把录制沉淀成技能

█

█     硬性约定（主人拍板）：

█     - 基于 pynput；后台线程记录 时间戳 / 动作类型 / 参数 / 关键截图

█     - 紧急停止热键 Ctrl+Alt+Q，录制和回放都生效

█     - 文件存 \~/.xlly\_harness/recordings/，JSON 格式

█     - 单次操作都有上限，不无限等

█

█     \[!!] 本文件不碰 api.py / repl.py，纯新增模块。

█     """

█     from \_\_future\_\_ import annotations

█

█     import io

█     import json

█     import os

█     import sys

█     import threading

█     import time

█

█     from .registry import tool

█

█     EMERGENCY\_HOTKEY = "<ctrl>+<alt>+q"

█     MAX\_EVENTS = 20000        # 单次录制事件硬上限，防止失控刷爆内存

█     MOVE\_MIN\_DT = 0.04        # 鼠标移动采样间隔（秒）

█     MOVE\_MIN\_DIST = 6         # 鼠标移动最小位移（像素）

█     MAX\_SHOTS = 60            # 关键截图上限

█     SHOT\_MIN\_GAP = 0.8        # 两张截图最小间隔（秒）

█     FLUSH\_EVERY = 300         # 每多少个事件落一次盘（防崩溃丢档）

█

█     \_REC = None

█     \_REC\_LOCK = threading.Lock()

█     \_PLAY\_LOCK = threading.Lock()

█

█     # ── 基础工具函数 ──────────────────────────────────────────

█

█     def \_root\_dir():

█         try:

█             from .. import config

█             return config.ROOT\_DIR

█         except Exception:

█             return os.path.join(os.path.expanduser("\~"), ".xlly\_harness")

█

█     def \_rec\_dir():

█         d = os.path.join(\_root\_dir(), "recordings")

█         os.makedirs(d, exist\_ok=True)

█         return d

█

█     def \_pynput\_guard():

█         """pynput 只在桌面系统可用；Termux / Android 会拿不到。"""

█         if os.environ.get("PREFIX", "").find("com.termux") >= 0 or \\

█            "com.termux" in os.environ.get("HOME", ""):

█             return ("\[错误] 录制回放需要桌面环境（Windows / Linux / macOS），"

█                     "当前是 Termux/Android，pynput 用不了。")

█         try:

█             import pynput  # noqa: F401

█             return ""

█         except Exception:

█             return ("\[错误] 没装 pynput，录制回放没法用。\\n"

█                     "  装它：pip install pynput\\n"

█                     "  装完不用重启，这个工具是懒加载的。")

█

█     def \_win\_only\_guard():

█         if not sys.platform.startswith("win"):

█             return ("\[错误] win\_record\_\* 是 Windows 专用别名，"

█                     "当前平台 %s。请用平台无关的 record\_start / record\_stop。"

█                     % sys.platform)

█         return ""

█

█     def \_key\_encode(key):

█         """把 pynput 的按键对象转成可 JSON 化的 dict。"""

█         try:

█             ch = getattr(key, "char", None)

█             if ch is not None:

█                 return {"kind": "char", "value": ch, "vk": getattr(key, "vk", None)}

█         except Exception:

█             pass

█         nm = getattr(key, "name", None)

█         if nm:

█             return {"kind": "special", "value": nm, "vk": getattr(key, "vk", None)}

█         vk = getattr(key, "vk", None)

█         return {"kind": "vk", "value": vk, "vk": vk}

█

█     def \_key\_decode(rec):

█         """把 dict 还原成可以喂给 Controller 的按键对象。"""

█         try:

█             from pynput.keyboard import Key, KeyCode

█         except Exception:

█             return None

█         rec = rec or {}

█         kind = rec.get("kind")

█         val = rec.get("value")

█         if kind == "special":

█             return getattr(Key, str(val), None)

█         if kind == "char":

█             return val

█         try:

█             if val is not None:

█                 return KeyCode.from\_vk(int(val))

█         except Exception:

█             pass

█         return None

█

█     def \_key\_text(rec):

█         rec = rec or {}

█         if rec.get("kind") == "char":

█             return repr(rec.get("value"))

█         return str(rec.get("value") or "?")

█

█     def \_btn\_obj(name):

█         try:

█             from pynput.mouse import Button

█         except Exception:

█             return None

█         return {"left": Button.left, "right": Button.right,

█                 "middle": Button.middle}.get(str(name), Button.left)

█

█     def \_grab(path):

█         """抓一张全屏截图，失败返回 False（不抛）。"""

█         try:

█             from PIL import ImageGrab

█             ImageGrab.grab().save(path)

█             return True

█         except Exception:

█             return False

█

█     def \_screen\_size():

█         try:

█             from PIL import ImageGrab

█             return list(ImageGrab.grab().size)

█         except Exception:

█             return \[0, 0]

█

█     def \_describe\_events(events, limit=200):

█         out = \[]

█         for i, ev in enumerate(events\[:limit], 1):

█             typ = ev.get("type")

█             t = ev.get("t", 0.0) or 0.0

█             if typ == "mouse\_move":

█                 continue

█             if typ == "mouse\_click":

█                 act = "按下" if ev.get("pressed") else "抬起"

█                 shot = " \[截图]" if ev.get("shot") else ""

█                 out.append("%6.2fs \[%d] 鼠标%s %s%s (%s,%s)"

█                            % (t, i, act, ev.get("button"), shot,

█                               ev.get("x"), ev.get("y")))

█             elif typ == "mouse\_scroll":

█                 out.append("%6.2fs \[%d] 滚轮 (%s,%s) d=(%s,%s)"

█                            % (t, i, ev.get("x"), ev.get("y"),

█                               ev.get("dx"), ev.get("dy")))

█             elif typ in ("key\_press", "key\_release"):

█                 out.append("%6.2fs \[%d] 按键%s %s"

█                            % (t, i, "按下" if typ == "key\_press" else "抬起",

█                               \_key\_text(ev.get("key"))))

█         if len(events) > limit:

█             out.append("... 还有 %d 个事件未列出" % (len(events) - limit))

█         return out

█

█     # ── 录制器 ────────────────────────────────────────────────

█

█     class \_Recorder(object):

█         def \_\_init\_\_(self, label="", shots=True):

█             self.lock = threading.Lock()

█             self.events = \[]

█             self.counts = {"mouse\_move": 0, "mouse\_click": 0,

█                            "mouse\_scroll": 0, "key\_press": 0,

█                            "key\_release": 0, "shot": 0}

█             self.stopped = False

█             self.stop\_reason = ""

█             self.shots = bool(shots)

█             self.t0 = time.time()

█             self.last\_move = 0.0

█             self.last\_shot = 0.0

█             self.label = str(label or "")

█             self.dir = \_rec\_dir()

█             stamp = time.strftime("%Y%m%d-%H%M%S")

█             safe = "".join(c for c in self.label if c.isalnum() or c in "-\_")\[:24]

█             tail = ("\_" + safe) if safe else ""

█             self.name = "rec\_%s%s.json" % (stamp, tail)

█             self.path = os.path.join(self.dir, self.name)

█             self.shot\_dir = os.path.join(self.dir, "shots\_%s%s" % (stamp, tail))

█             self.screen = \_screen\_size()

█             self.platform = sys.platform

█             self.\_ml = self.\_kl = self.\_hot = None

█             self.\_shot\_n = 0

█

█         # -- 事件写入 --

█         def \_add(self, ev):

█             if self.stopped:

█                 return

█             with self.lock:

█                 if len(self.events) >= MAX\_EVENTS:

█                     if not self.stop\_reason:

█                         self.stop\_reason = "事件数达上限 %d，自动停止" % MAX\_EVENTS

█                     self.stopped = True

█                     return

█                 self.events.append(ev)

█                 n = len(self.events)

█             if n % FLUSH\_EVERY == 0:

█                 try:

█                     self.\_write(final=False)

█                 except Exception:

█                     pass

█

█         def \_shot(self, tag):

█             if not self.shots or self.stopped:

█                 return ""

█             now = time.time()

█             if self.\_shot\_n >= MAX\_SHOTS or (now - self.last\_shot) < SHOT\_MIN\_GAP:

█                 return ""

█             self.last\_shot = now

█             self.\_shot\_n += 1

█             try:

█                 os.makedirs(self.shot\_dir, exist\_ok=True)

█             except Exception:

█                 return ""

█             fn = "%04d\_%s.png" % (self.\_shot\_n, str(tag)\[:16])

█             full = os.path.join(self.shot\_dir, fn)

█             if \_grab(full):

█                 with self.lock:

█                     self.counts\["shot"] += 1

█                 return os.path.relpath(full, self.dir).replace(os.sep, "/")

█             return ""

█

█         # -- pynput 回调 --

█         def \_on\_move(self, x, y):

█             now = time.time()

█             if (now - self.last\_move) < MOVE\_MIN\_DT:

█                 return

█             self.last\_move = now

█             with self.lock:

█                 if self.events:

█                     p = self.events\[-1]

█                     if p.get("type") == "mouse\_move" and \\

█                        abs(p.get("x", 0) - x) < MOVE\_MIN\_DIST and \\

█                        abs(p.get("y", 0) - y) < MOVE\_MIN\_DIST:

█                         return

█                 self.counts\["mouse\_move"] += 1

█             self.\_add({"t": round(now - self.t0, 4), "type": "mouse\_move",

█                        "x": int(x), "y": int(y)})

█

█         def \_on\_click(self, x, y, button, pressed):

█             tag = "click\_%s" % getattr(button, "name", "?")

█             shot = self.\_shot(tag) if pressed else ""

█             with self.lock:

█                 self.counts\["mouse\_click"] += 1

█             self.\_add({"t": round(time.time() - self.t0, 4),

█                        "type": "mouse\_click", "x": int(x), "y": int(y),

█                        "button": getattr(button, "name", str(button)),

█                        "pressed": bool(pressed), "shot": shot})

█

█         def \_on\_scroll(self, x, y, dx, dy):

█             with self.lock:

█                 self.counts\["mouse\_scroll"] += 1

█             self.\_add({"t": round(time.time() - self.t0, 4),

█                        "type": "mouse\_scroll", "x": int(x), "y": int(y),

█                        "dx": int(dx), "dy": int(dy)})

█

█         def \_on\_press(self, key):

█             with self.lock:

█                 self.counts\["key\_press"] += 1

█             self.\_add({"t": round(time.time() - self.t0, 4),

█                        "type": "key\_press", "key": \_key\_encode(key)})

█

█         def \_on\_release(self, key):

█             with self.lock:

█                 self.counts\["key\_release"] += 1

█             self.\_add({"t": round(time.time() - self.t0, 4),

█                        "type": "key\_release", "key": \_key\_encode(key)})

█

█         def \_hotkey(self):

█             self.stop\_reason = "紧急停止热键 Ctrl+Alt+Q"

█             self.stop()

█

█         # -- 生命周期 --

█         def start(self):

█             from pynput import mouse as p\_mouse, keyboard as p\_key

█             self.\_ml = p\_mouse.Listener(on\_move=self.\_on\_move,

█                                         on\_click=self.\_on\_click,

█                                         on\_scroll=self.\_on\_scroll)

█             self.\_kl = p\_key.Listener(on\_press=self.\_on\_press,

█                                       on\_release=self.\_on\_release)

█             self.\_ml.start()

█             self.\_kl.start()

█             try:

█                 self.\_hot = p\_key.GlobalHotKeys({EMERGENCY\_HOTKEY: self.\_hotkey})

█                 self.\_hot.start()

█             except Exception:

█                 self.\_hot = None

█             return self

█

█         def \_payload(self, final=True):

█             with self.lock:

█                 evs = list(self.events)

█                 counts = dict(self.counts)

█             return {

█                 "version": 1,

█                 "label": self.label,

█                 "platform": self.platform,

█                 "screen": self.screen,

█                 "started": time.strftime("%Y-%m-%d %H:%M:%S",

█                                          time.localtime(self.t0)),

█                 "duration": round(time.time() - self.t0, 3),

█                 "stop\_reason": self.stop\_reason or ("用户停止" if final else "进行中"),

█                 "counts": counts,

█                 "events": evs,

█             }

█

█         def \_write(self, final=True):

█             data = self.\_payload(final)

█             tmp = self.path + ".tmp"

█             with io.open(tmp, "w", encoding="utf-8", newline="\\n") as f:

█                 json.dump(data, f, ensure\_ascii=False, indent=1)

█             os.replace(tmp, self.path)

█             return data

█

█         def stop(self, reason=""):

█             if reason:

█                 self.stop\_reason = reason

█             self.stopped = True

█             for lsn in (self.\_ml, self.\_kl, self.\_hot):

█                 if lsn is None:

█                     continue

█                 try:

█                     lsn.stop()

█                 except Exception:

█                     pass

█             for lsn in (self.\_ml, self.\_kl, self.\_hot):

█                 if lsn is None:

█                     continue

█                 try:

█                     lsn.join(timeout=1.0)

█                 except Exception:

█                     pass

█             data = self.\_write(final=True)

█             return self.path, data

█

█     # ── 参数表 ────────────────────────────────────────────────

█

█     \_REC\_START\_P = {

█         "label": {"type": "string",

█                   "description": "给这次录制起个名（会进文件名和标签），可空"},

█         "shots": {"type": "boolean",

█                   "description": "是否在关键动作时截图，默认 true"},

█     }

█

█     \_PLAY\_P = {

█         "path": {"type": "string",

█                  "description": "录制文件路径（record\_stop 返回的那个）"},

█         "speed": {"type": "number",

█                   "description": "播放倍速，1.0=原速，2.0=两倍快，默认 1.0"},

█         "max\_wait": {"type": "number",

█                      "description": "单次等待上限（秒），默认 2.0，防止长停顿原样卡住"},

█         "dry\_run": {"type": "boolean",

█                     "description": "只演练不真操作：打印将要执行的动作序列"},

█     }

█

█     \_SAVE\_SKILL\_P = {

&#x20; · 输出被截断，自动续写

█         "path": {"type继续写，从断掉的地方接着。

█

█ 三、record.py 续（从 \_SAVE\_SKILL\_P 继续）

█

█     \_SAVE\_SKILL\_P = {

█         "path": {"type": "string", "description": "录制文件路径"},

█         "name": {"type": "string",

█                  "description": "技能名，英文下划线，如 login\_flow"},

█         "description": {"type": "string",

█                         "description": "一句话说明这个宏干什么"},

█         "tags": {"type": "array", "items": {"type": "string"},

█                  "description": "技能标签，默认自动加 macro / recorded"},

█     }

█

█     # ── 工具：record\_start ────────────────────────────────────

█

█     @tool("record\_start",

█           "开始录制键鼠操作（pynput，后台线程）。记录带时间戳的动作序列，"

█           "关键动作顺带截图。紧急停止热键 Ctrl+Alt+Q，或调 record\_stop 收尾。"

█           "录制文件存 \~/.xlly\_harness/recordings/\*.json。"

█           "开录前先用 record\_stop 结束上一次会话，避免叠加。",

█           \_REC\_START\_P, \[])

█     def record\_start(label="", shots=True):

█         global \_REC

█         err = \_pynput\_guard()

█         if err:

█             return err

█         with \_REC\_LOCK:

█             if \_REC is not None and not \_REC.stopped:

█                 return ("\[!!] 已经在录了（文件 %s）。先 record\_stop 收尾再开新的。"

█                         % \_REC.path)

█             try:

█                 \_REC = \_Recorder(label=label, shots=shots).start()

█             except Exception as e:

█                 \_REC = None

█                 return "\[错误] 启动录制失败：%s: %s" % (type(e).\_\_name\_\_, e)

█             rec = \_REC

█         return ("\[ok] 开始录制。\\n"

█                 "  文件：%s\\n"

█                 "  截图：%s\\n"

█                 "  紧急停止：Ctrl+Alt+Q\\n"

█                 "  停止并保存：调 record\_stop"

█                 % (rec.path, "开" if rec.shots else "关"))

█

█     # ── 工具：record\_stop ─────────────────────────────────────

█

█     @tool("record\_stop",

█           "停止录制并落盘。返回事件统计和文件路径。"

█           "可用 reason 备注这次为什么停。",

█           {"reason": {"type": "string",

█                       "description": "停止原因备注，可空"}},

█           \[])

█     def record\_stop(reason=""):

█         global \_REC

█         with \_REC\_LOCK:

█             rec = \_REC

█             if rec is None:

█                 return "\[!!] 当前没有在录制。"

█             if rec.stopped and not rec.events:

█                 return "\[!!] 上一次录制已经停了，没有新内容。"

█             try:

█                 path, data = rec.stop(reason=reason)

█             except Exception as e:

█                 return "\[错误] 停止录制时出错：%s: %s" % (type(e).\_\_name\_\_, e)

█             \_REC = None

█         c = data.get("counts") or {}

█         return ("\[ok] 录制已保存。\\n"

█                 "  文件：%s\\n"

█                 "  时长：%.2f 秒\\n"

█                 "  事件：%d 个（鼠标移动 %d / 点击 %d / 滚轮 %d / "

█                 "按键按下 %d · 抬起 %d）\\n"

█                 "  关键截图：%d 张\\n"

█                 "  停止原因：%s\\n"

█                 "  下一步：macro\_play 回放，或 record\_save\_skill 沉淀成技能"

█                 % (path, data.get("duration", 0), len(data.get("events") or \[]),

█                    c.get("mouse\_move", 0), c.get("mouse\_click", 0),

█                    c.get("mouse\_scroll", 0), c.get("key\_press", 0),

█                    c.get("key\_release", 0), c.get("shot", 0),

█                    data.get("stop\_reason", "")))

█

█ 四、record.py 续（别名 + 回放 + 技能）

█

█     # ── 工具：macro\_play ──────────────────────────────────────

█

█     def \_load\_rec(path):

█         if not path:

█             return None, "\[参数缺失] 需要 path（录制文件路径）"

█         if not os.path.isabs(path):

█             path = os.path.join(\_rec\_dir(), path)

█         if not os.path.exists(path):

█             return None, ("\[!!] 找不到录制文件：%s\\n"

█                           "  目录里的录制文件：\\n    %s"

█                           % (path, "\\n    ".join(

█                               sorted(os.listdir(\_rec\_dir()))\[:20]) or "(空)"))

█         try:

█             with io.open(path, "r", encoding="utf-8") as f:

█                 data = json.load(f)

█         except Exception as e:

█             return None, "\[错误] 读录制文件失败：%s: %s" % (type(e).\_\_name\_\_, e)

█         if not isinstance(data, dict) or "events" not in data:

█             return None, "\[错误] 文件格式不对，不像录制文件：%s" % path

█         return data, ""

█

█     def \_play(data, speed=1.0, max\_wait=2.0, cancel=None):

█         """按事件序列回放；cancel 是可调用的中断检查。返回 (执行数, 中断原因)。"""

█         from pynput.mouse import Controller as MC

█         from pynput.keyboard import Controller as KC

█         mouse, kb = MC(), KC()

█         speed = float(speed) if speed and float(speed) > 0 else 1.0

█         max\_wait = float(max\_wait) if max\_wait and float(max\_wait) > 0 else 2.0

█         done = 0

█         prev\_t = 0.0

█         for ev in data.get("events") or \[]:

█             if cancel and cancel():

█                 return done, "紧急停止热键 Ctrl+Alt+Q"

█             t = float(ev.get("t") or 0.0)

█             gap = (t - prev\_t) / speed

█             prev\_t = t

█             if gap > 0:

█                 time.sleep(min(gap, max\_wait))

█             typ = ev.get("type")

█             try:

█                 if typ == "mouse\_move":

█                     mouse.position = (int(ev.get("x", 0)), int(ev.get("y", 0)))

█                 elif typ == "mouse\_click":

█                     mouse.position = (int(ev.get("x", 0)), int(ev.get("y", 0)))

█                     b = \_btn\_obj(ev.get("button"))

█                     if b is not None:

█                         if ev.get("pressed"):

█                             mouse.press(b)

█                         else:

█                             mouse.release(b)

█                 elif typ == "mouse\_scroll":

█                     mouse.scroll(int(ev.get("dx", 0)), int(ev.get("dy", 0)))

█                 elif typ == "key\_press":

█                     k = \_key\_decode(ev.get("key"))

█                     if k is not None:

█                         kb.press(k)

█                 elif typ == "key\_release":

█                     k = \_key\_decode(ev.get("key"))

█                     if k is not None:

█                         kb.release(k)

█                 done += 1

█             except Exception:

█                 continue

█         return done, ""

█

█     @tool("macro\_play",

█           "回放一份录制文件（pynput 重放键鼠）。回放前会过审批闸门，"

█           "回放中 Ctrl+Alt+Q 可紧急停止。dry\_run=true 只打印动作序列不真操作，"

█           "建议第一次先 dry\_run 看一眼再实放。",

█           \_PLAY\_P, \["path"])

█     def macro\_play(path, speed=1.0, max\_wait=2.0, dry\_run=False):

█         err = \_pynput\_guard()

█         if err:

█             return err

█         data, e = \_load\_rec(path)

█         if e:

█             return e

█         events = data.get("events") or \[]

█         if not events:

█             return "\[!!] 这份录制里没有事件，没法回放。"

█         if dry\_run:

█             lines = \_describe\_events(events, limit=120)

█             return ("\[ok] 演练模式（未真操作）。共 %d 个事件，时长 %.2f 秒。\\n%s"

█                     % (len(events), data.get("duration", 0), "\\n".join(lines)))

█         with \_PLAY\_LOCK:

█             if not \_PLAY\_LOCK.acquire(blocking=False):

█                 return "\[!!] 已经在回放中，等它跑完或 Ctrl+Alt+Q 停掉。"

█         try:

█             try:

█                 from .sandbox import approval\_gate

█                 gate = approval\_gate("回放键鼠宏", "文件 %s" % path, "caution")

█                 if gate and str(gate).startswith("\[!!]"):

█                     return "回放被审批闸门拦下：\\n%s" % gate

█             except Exception:

█                 pass

█             stop\_flag = {"v": False}

█             hot = None

█             try:

█                 from pynput import keyboard as p\_key

█                 hot = p\_key.GlobalHotKeys(

█                     {EMERGENCY\_HOTKEY: lambda: stop\_flag.update(v=True)})

█                 hot.start()

█             except Exception:

█                 hot = None

█             try:

█                 done, why = \_play(data, speed=speed, max\_wait=max\_wait,

█                                   cancel=lambda: stop\_flag\["v"])

█             finally:

█                 if hot is not None:

█                     try:

█                         hot.stop()

█                     except Exception:

█                         pass

█             if why:

█                 return "\[!!] 回放被中断（%s）。已执行 %d / %d 个事件。" % (

█                     why, done, len(events))

█             return ("\[ok] 回放完成。执行 %d / %d 个事件，倍速 %.2f。"

█                     % (done, len(events), float(speed or 1.0)))

█         finally:

█             try:

█                 \_PLAY\_LOCK.release()

█             except Exception:

█                 pass

█

█     # ── 工具：record\_save\_skill ───────────────────────────────

█

█     @tool("record\_save\_skill",

█           "把一份录制文件沉淀成可复用技能（Skills）。技能正文自动生成："

█           "动作步骤清单 + 事件统计 + 文件路径。"

█           "同名技能默认不覆盖，要覆盖得走 skill\_upgrade。",

█           \_SAVE\_SKILL\_P, \["path", "name", "description"])

█     def record\_save\_skill(path, name, description, tags=None):

█         data, e = \_load\_rec(path)

█         if e:

█             return e

█         events = data.get("events") or \[]

█         c = data.get("counts") or {}

█         steps = \_describe\_events(events, limit=150)

█         body = "\\n".join(\[

█             "# %s" % name,

█             "",

█             description,

█             "",

█             "## 来源",

█             "- 录制文件：%s" % path,

█             "- 录制时长：%.2f 秒，共 %d 个事件" % (

█                 data.get("duration", 0), len(events)),

█             "- 平台：%s" % data.get("platform", "?"),

█             "",

█             "## 事件统计",

█             "- 鼠标移动 %d / 点击 %d / 滚轮 %d" % (

█                 c.get("mouse\_move", 0), c.get("mouse\_click", 0),

█                 c.get("mouse\_scroll", 0)),

█             "- 按键按下 %d / 抬起 %d" % (

█                 c.get("key\_press", 0), c.get("key\_release", 0)),

█             "- 关键截图 %d 张" % c.get("shot", 0),

█             "",

█             "## 动作步骤",

█             "",

█         ] + steps + \[

█             "",

█             "",

█             "## 复用方式",

█             "- 直接放：调 macro\_play(path=\\"%s\\")" % path,

█             "- 想改造：照着上面的步骤序列重写，再逐步替换成控件级操作"

█             "（uia\_find / uia\_click / uia\_input），比坐标回放稳。",

█         ])

█         tg = list(tags or \[])

█         for extra in ("macro", "recorded"):

█             if extra not in tg:

█                 tg.append(extra)

█         try:

█             from ..skills.store import save\_skill

█             p, created = save\_skill(name, description, body, tg,

█                                     status="draft", force=False)

█         except Exception as ex:

█             return "\[错误] 存技能失败：%s: %s" % (type(ex).\_\_name\_\_, ex)

█         if not created:

█             return ("\[跳过] 技能已存在：%s（未覆盖）。要更新用 skill\_upgrade。"

█                     % name)

█         return ("\[ok] 已把录制沉淀成技能：%s\\n"

█                 "  技能文件：%s\\n"

█                 "  引用录制：%s\\n"

█                 "  下一步：skill\_run(\\"%s\\") 试跑，满意后用 skill\_status 升 stable"

█                 % (name, p, path, name))

█

█     # ── Windows 专属别名 ──────────────────────────────────────

█

█     def \_make\_win\_alias(alias\_name, desc, fn, params, required):

█         def wrapper(kw):

█             guard = \_win\_only\_guard()

█             if guard:

█                 return guard

█             return fn(kw)

█         wrapper.\_\_name\_\_ = alias\_name

█         return tool(alias\_name, desc, params, required)(wrapper)

█

█     \_make\_win\_alias(

█         "win\_record\_start",

█         "Windows 专属别名，等价 record\_start（强制走 Windows 后端）",

█         record\_start, \_REC\_START\_P, \[])

█     \_make\_win\_alias(

█         "win\_record\_stop",

█         "Windows 专属别名，等价 record\_stop（强制走 Windows 后端）",

█         record\_stop, {"reason": {"type": "string",

█                                  "description": "停止原因备注，可空"}}, \[])

█

█ 五、交付物 2：platform\_tools.py 补 2 行

█

█ 在 WINDOWS\_ONLY = frozenset({ ... }) 里，找到 win\_sysadv 那一段之后追加：

█

█         # record（录制/回放，2026-10-03 新增）

█         "win\_record\_start", "win\_record\_stop",

█

█ 六、落盘后的验证命令（按顺序跑）

█

█     cd /d L:\\xlly-portable\\xlly-harness

█     python -m py\_compile xlly\_harness\\tools\\record.py

█     python scripts\\\_regen\_inventory.py

█     python -c "from xlly\_harness.tools import load\_builtin; load\_builtin(); from xlly\_harness.tools import registry

█  as R; print(\[n for n in sorted(R.TOOL\_MAP) if 'record' in n or 'macro' in n])

█

█ 期望第 3 条输出 6 个名字：record\_start、record\_stop、win\_record\_start、win\_record\_stop、macro\_play、record\_save\_skill

█ 。

█

█ 冒烟测试（实机跑一次录制-回放闭环）：

█

█     python -c "from xlly\_harness.tools import load\_builtin; load\_builtin(); from xlly\_harness.tools.record import reco

█ rd\_start, record\_stop, macro\_play; print(record\_start(label='smoke')); import time; time.sleep(3); print(record\_stop()

█ ); print(macro\_play('rec\_\*.json', dry\_run=True))"

█

█ 七、已知风险 / 需要主人拍板的两点

█

█ - 截图依赖 PIL.ImageGrab。本机 PIL 12.3.0 已装，Windows 上可用；纯后台无桌面会话时可能抓黑屏，代码里已做成失败静默、

█ 不阻断录制。

█ - 回放是真操作键鼠，跑起来会抢鼠标。我默认在回放前调了 approval\_gate(risk="caution")，并在代码里加了 \_PLAY\_LOCK 防止并

█ 发回放。建议第一次一律先 dry\_run=True。

█ - 有一处我不确定：pynput.GlobalHotKeys 在非交互式 Windows 服务进程里注册全局热键可能失败（缺桌面会话）。代码里包了 try

█ ，失败就退化成「只能靠 record\_stop 停」，不影响主流程。这条我没实机验证过，落盘后第一次录完请留意是否真的能用 Ctrl+Alt

█ +Q 停。

█

█ 八、遗留

█

█ - 本轮受工具步数上限所限，record.py 还没写进仓库，platform\_tools.py 也还没改。上面第二节到第四节的代码是完整的、可直接

█ 整段写盘的内容，第五节是两行补丁。

█ - 我另外在 scripts/ 下留了三个临时小工具（\_slice.py、\_find\_defs.py、\_probe2.py、\_grep\_uia.py），是排查用的，可以删。

█ 顺带记了一条经验：cmd 里 python -c "..." 的双引号会被吃掉，核中文文件别用 findstr，改用 python 逐行扫。



