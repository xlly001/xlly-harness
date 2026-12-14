"""单行状态动画 + 日志暂存（M5）。

[2026-10-02 新增 · 三模式集成 M5]

目标：工具调用/子进程执行时，在行尾播放 ⠋ 动画，结束后原地替换 ✓/✗，
绝不新增行、绝不打断排版。

降级策略：非 TTY（重定向/管道/CI）自动关闭动画，避免控制字符污染日志。
线程安全：动画由后台线程驱动，所有输出走同一把锁。

LogBuffer：子进程多行输出先缓存，执行期间只暴露单行摘要，结束时统一
释放——解决「子进程狂刷日志把单行动画顶跑」的问题。
"""
from __future__ import annotations

import shutil
import sys
import threading
import time

# [2026-10-02] 动画能力层：帧集/帧率/开关统一由 cli.anim 决定，
# 以适配 PC（Windows Terminal/conhost）与手机的不同字形与刷新能力。
from . import anim as _anim
from ..quiet import note as _qnote

FRAMES = _anim.frames()          # 取能力层结果（Braille / Block / ASCII）
OK_MARK = "✓" if _anim.unicode_ok() else "OK"
FAIL_MARK = "✗" if _anim.unicode_ok() else "XX"


def term_width(default: int = 80) -> int:
    try:
        return shutil.get_terminal_size((default, 24)).columns
    except Exception:
        return default


class Spinner:
    """单行原地动画。

    用法：
        with Spinner("改代码") as sp:
            ...
            sp.finish(True)      # 或异常时自动 finish(False)
    """

    def __init__(self, text: str = "", stream=None, enabled=None,
                 interval: float = None):
        self.stream = stream if stream is not None else sys.stderr
        if interval is None:
            try:
                interval = 1.0 / max(1.0, _anim.fps())
            except Exception:
                interval = 0.08
        if enabled is None:
            enabled = _anim.enabled(self.stream)
        self.enabled = enabled
        self.text = str(text or "")
        self.interval = float(interval)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._idx = 0
        self._active = False
        self._locked_tty = False

    # ── 生命周期 ──────────────────────────────────────
    def start(self, text: str = "") -> "Spinner":
        if text:
            self.text = str(text)
        if not self.enabled:
            return self
        self._active = True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            self._render()
            self._idx += 1
            self._stop.wait(self.interval)

    def _render(self):
        frame = FRAMES[self._idx % len(FRAMES)]
        line = "%s %s" % (frame, self.text)
        limit = max(10, term_width() - 1)
        from .widths import dw as _wdw3, trunc as _wtr3   # [2026-10-04] 按显示宽度
        if _wdw3(line) > limit:
            _ell = "…" if _anim.unicode_ok() else ".."
            line = _wtr3(line, limit, _ell)
        with self._lock:
            try:
                self.stream.write("\r\x1b[K" + line)
                self.stream.flush()
            except Exception as _e:
                _qnote(_e, "cli/spinner.py:96")

    def finish(self, ok: bool = True, text: str = "") -> None:
        """原地替换为 ✓/✗ 并换行（只占一行）。"""
        if not self.enabled:
            return
        self._stop.set()
        if self._thread is not None:
            try:
                self._thread.join(timeout=0.5)
            except Exception as _e:
                _qnote(_e, "cli/spinner.py:107")
        mark = OK_MARK if ok else FAIL_MARK
        msg = text or self.text
        with self._lock:
            try:
                self.stream.write("\r\x1b[K%s %s\n" % (mark, msg))
                self.stream.flush()
            except Exception as _e:
                _qnote(_e, "cli/spinner.py:115")
        self._active = False

    # ── 上下文管理器 ──────────────────────────────────
    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.finish(ok=exc_type is None)
        return False


class LogBuffer:
    """子进程日志暂存。

    执行期间把多行输出先收进内存，只暴露「最后一行 + 行数」作单行摘要；
    结束后 drain() 一次性取出完整日志统一释放。
    """

    def __init__(self, limit_lines: int = 5000):
        self.limit = int(limit_lines)
        self._lines = []
        self._dropped = 0
        self._lock = threading.Lock()

    def write(self, s) -> None:
        text = str(s)
        with self._lock:
            for ln in text.splitlines() or [""]:
                if len(self._lines) >= self.limit:
                    self._dropped += 1
                    # 环形：丢掉最旧的，保留最近
                    self._lines.pop(0)
                self._lines.append(ln)

    def summary(self) -> str:
        with self._lock:
            if not self._lines:
                return ""
            tail = self._lines[-1]
            n = len(self._lines) + self._dropped
            return "%s（共 %d 行）" % (tail[:60], n)

    def count(self) -> int:
        with self._lock:
            return len(self._lines) + self._dropped

    def drain(self) -> str:
        with self._lock:
            out = "\n".join(self._lines)
            extra = ("\n…（另有 %d 行被截断）" % self._dropped
                     if self._dropped else "")
            self._lines = []
            self._dropped = 0
            return out + extra

    # 供 subprocess 当 stdout/stderr 用
    def writable(self) -> bool:
        return True

    def flush(self) -> None:
        return None


# ── 易用 helper（供调用方按需接入，零侵入主路径）─────────────
def run_with_spinner(text, fn, stream=None):
    """在单行动画包裹下执行 fn()。

    fn 正常返回 -> finish(✓) 并返回其结果；抛异常 -> finish(✗) 后原样抛出。
    非 TTY 下动画自动关闭，行为等同直接调用 fn()。
    """
    sp = Spinner(text, stream=stream)
    sp.start()
    ok = False
    try:
        res = fn()
        ok = True
        return res
    finally:
        sp.finish(ok)


def capture_subprocess(cmd, timeout: int = 600):
    """用 LogBuffer 暂存子进程输出后运行。

    返回 (returncode, log_text)。执行期间不刷屏，结束后一次性拿到
    完整日志（超长自动保留最近若干行 + 截断提示）。
    """
    import subprocess
    buf = LogBuffer()
    try:
        r = subprocess.run(cmd, shell=isinstance(cmd, str),
                           capture_output=True, text=True, timeout=timeout)
        code = r.returncode
        out = (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "[超时] 命令运行超过 %ds" % timeout
    except Exception as e:
        return 1, "[异常] %s: %s" % (type(e).__name__, e)
    buf.write(out)
    return code, buf.drain()
