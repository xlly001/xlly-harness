# -*- coding: utf-8 -*-
"""TUI 终端外设簇：语音、外部编辑器、鼠标/光标/滚动档位、Vim 模式。

[2026-10-27 · 0.44.2 第十九刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `_voice_available` / `_suspend_terminal` / `_resume_terminal` / `_run_voice` /
  `_run_editor` / `_toggle_terminal` / `_cycle_terminal` / `_toggle_vim` /
  `_vim_normal_key`。

这一簇的共性是「把终端让出去 / 改终端行为」：语音与外部编辑器要 suspend
备用屏幕再恢复（`_suspend_terminal` ↔ `_resume_terminal` 成对），鼠标/光标/
滚动/leader 等待/`Vim` 模式则是把设置项落到 `self.term` 与配置里。它们不参与
主循环的按键状态机（按键仍由 `handle_key` 分发到这些动作）。

依赖说明：顶层只需要 `os`（临时文件路径、`os.name` 选编辑器兜底）。
`shutil`（探测 termux API）、`shlex` / `subprocess` / `tempfile`（外部编辑器）、
`storage.sessions` 与 `voice_loop`（语音会话）原本就在各自方法体内导入，
随方法一起搬、保持原位，避免顶层拉起重依赖。
"""
from __future__ import annotations

import os


class ConsoleMixin:
    """终端让出/恢复、外部编辑器、语音、鼠标与光标档位、Vim 普通模式。"""

    def _voice_available(self):
        """语音模式依赖 Termux API（termux-speech-to-text / termux-tts-speak）。"""
        import shutil
        return bool(shutil.which("termux-speech-to-text"))

    def _suspend_terminal(self):
        """让出终端给外部程序（编辑器/语音/原生 GUI），优先走 TerminalSession。"""
        try:
            sess = getattr(self, "terminal_session", None)
            if sess is not None:
                sess.suspend()
                return
        except Exception:                                    # noqa: BLE001
            pass
        try:
            self.term.leave()
        except Exception:                                    # noqa: BLE001
            pass

    def _resume_terminal(self):
        """从外部程序返回：恢复备用屏/输入模式。"""
        try:
            sess = getattr(self, "terminal_session", None)
            if sess is not None:
                sess.resume()
                return
        except Exception:                                    # noqa: BLE001
            pass
        try:
            self.term.enter()
        except Exception:                                    # noqa: BLE001
            pass

    def _run_voice(self):
        """CLI 同款语音循环：离开备用屏幕 → voice_session → 回来刷新历史。"""
        fn = self.voice_session_fn
        if fn is None and not self._voice_available():
            self._notice("语音模式需要 Termux API（termux-speech-to-text）；"
                         "当前环境不可用，CLI 的 /voice 同样需要它")
            return
        try:
            hist = self._voice_history
            if hist is None:
                from ..storage import sessions as _ss
                hist = list(_ss.load() or [])
            if fn is None:
                from .voice_loop import voice_session as fn
            try:
                cols, _rows = self._size()
                _ = cols
            except Exception:                            # noqa: BLE001
                pass
            self._suspend_terminal()
            try:
                fn(self, self._cfg_get(), hist)
            finally:
                self._resume_terminal()
            self._reload_history()
            self._notice("已退出语音模式")
        except Exception as e:                               # noqa: BLE001
            self._resume_terminal()
            self._notice("语音模式失败：%s" % e)
        self.dirty = True

    def _run_editor(self):
        """外部编辑器编辑当前输入（suspend 备用屏幕 → 编辑器 → 读回）。"""
        import shlex
        import subprocess
        import tempfile
        path = os.path.join(tempfile.gettempdir(),
                            "xlly-tui-edit-%d.md" % os.getpid())
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(str(self.st.composer or ""))
        except Exception as e:                               # noqa: BLE001
            self._notice("创建临时文件失败：%s" % e)
            return
        cmd = self.editor_cmd
        if cmd is None:
            try:
                cmd = self.services.opener.default_editor()
            except Exception:                                # noqa: BLE001
                cmd = ("notepad" if os.name == "nt" else "vi")
        if isinstance(cmd, (list, tuple)):
            argv = [str(x) for x in cmd]
        else:
            argv = shlex.split(str(cmd))
        argv = argv + [path]
        try:
            self._suspend_terminal()
            rc = subprocess.run(argv, timeout=1800).returncode
            self._resume_terminal()
            if rc == 0:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                self.st.composer = text.rstrip("\n")
                self.st.cur = len(self.st.composer)
                self._notice("编辑器内容已放回输入框（Enter 发送）")
            else:
                self._notice("编辑器退出码 %s，输入未改动" % rc)
        except Exception as e:                               # noqa: BLE001
            self._resume_terminal()
            self._notice("打不开编辑器：%s" % e)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        self.dirty = True

    def _toggle_terminal(self, key):
        if key == "mouse":
            val = not bool(getattr(self.st, "mouse", True))
            self.st.mouse = val
            fn = getattr(self.term, "set_mouse", None)
            if callable(fn):
                try:
                    fn(val)
                except Exception:                            # noqa: BLE001
                    pass
            self._config_set("ui.mouse", val)
            self._notice("鼠标%s" % ("已开启" if val else "已关闭"))
        self.dirty = True

    def _cycle_terminal(self, key):
        if key == "cursor_style":
            order = ["block", "underline", "bar"]
            cur = str(getattr(self.st, "cursor_style", "block"))
            try:
                idx = order.index(cur)
            except ValueError:
                idx = -1
            nxt = order[(idx + 1) % len(order)]
            self.st.cursor_style = nxt
            fn = getattr(self.term, "set_cursor_style", None)
            if callable(fn):
                try:
                    fn(nxt, self.st.cursor_blink)
                except Exception:                            # noqa: BLE001
                    pass
            self._notice("光标样式：%s" % nxt)
            self._config_set("ui.cursor_style", nxt)
        elif key == "scroll_speed":
            order = [1, 3, 5, 10]
            cur = int(getattr(self.st, "scroll_speed", 3) or 3)
            nxt = order[(order.index(cur) + 1) % len(order)] \
                if cur in order else order[0]
            self.st.scroll_speed = nxt
            self._notice("滚动速度：%d 行/格" % nxt)
            self._config_set("ui.scroll_speed", nxt)
        elif key == "leader_timeout":
            order = [1.0, 2.0, 3.0]
            cur = float(getattr(self.st, "leader_timeout", 2.0) or 2.0)
            nxt = order[(order.index(cur) + 1) % len(order)] \
                if cur in order else order[1]
            self.st.leader_timeout = nxt
            self._notice("leader 等待：%.1f 秒" % nxt)
            self._config_set("ui.leader_timeout", nxt)
        self.dirty = True

    def _toggle_vim(self):
        st = self.st
        st.vim_mode = not bool(st.vim_mode)
        st.vim_normal = bool(st.vim_mode)
        self._config_set("ui.vim_mode", bool(st.vim_mode))
        self._notice("Vim 模式：%s" % (
            "开（普通模式：h/l 移动 · i/a 插入 · Esc 回普通）"
            if st.vim_mode else "关"))
        self.dirty = True

    def _vim_normal_key(self, k):
        """Vim 普通模式常用子集：h/l/0/$/i/a/I/A/x/D/Esc。"""
        st = self.st
        ch = k[1] if (isinstance(k, tuple) and k[0] == "char") else ""
        if k == "left":
            ch = "h"
        elif k == "right":
            ch = "l"
        c = str(st.composer or "")
        cur = max(0, min(int(st.cur or 0), len(c)))
        if ch == "h":
            st.cur = max(0, cur - 1)
        elif ch == "l":
            st.cur = min(len(c), cur + 1)
        elif ch == "0":
            st.cur = 0
        elif ch == "$":
            st.cur = len(c)
        elif ch == "i":
            st.vim_normal = False
        elif ch == "a":
            st.cur = min(len(c), cur + 1)
            st.vim_normal = False
        elif ch == "I":
            st.cur = 0
            st.vim_normal = False
        elif ch == "A":
            st.cur = len(c)
            st.vim_normal = False
        elif ch == "x":
            if cur < len(c):
                st.composer = c[:cur] + c[cur + 1:]
            st.cur = min(cur, len(st.composer))
        elif ch == "D":
            st.composer = c[:cur]
            st.cur = min(cur, len(st.composer))
        elif ch in ("j", "k", "u"):
            pass
        else:
            return False
        st.cur = max(0, min(int(st.cur or 0), len(st.composer)))
        self.dirty = True
        return True
