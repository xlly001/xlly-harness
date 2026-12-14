# -*- coding: utf-8 -*-
"""非交互运行（`xlly run`）的实时事件渲染（CLI 输出规范 v1.1）。

stdout 是正文，stderr 在 TTY 时用同一套视觉看过程：
  · 思考：`▌ ` 轨道 + think.text 灰调（不画整个思考框，保持一行一条）
  · 工具：`● name(args)` 调用行 + `⎿ name · 成功/失败 · 耗时 · 行数` 结果卡
  · 提示：`· ` 语义色短行
管道/重定向时不要这些（由调用方保证），`-v` 仍走旧的 `[thinking]`/`[tool]`
纯文本契约，脚本解析不受影响。
"""
from __future__ import annotations

import time

from . import body_render as BR
from . import tool_render as TR
from . import ui_spec as U

RAIL = U.glyph("rail")


def _words(text, width):
    spans = BR.inline_spans(str(text or ""))
    return [BR.render_spans(r, base="think.text") for r in BR.wrap_spans(spans, width)]


class LivePrinter:
    """把事件流画到 stderr；不碰 stdout，也不改退出码。"""

    def __init__(self, stream, cols=96):
        self.stream = stream
        self.cols = max(40, int(cols or 96))
        self.idx = 0
        self.done = 0
        self.total = 0
        self.starts = {}
        self.think_buf = []

    # ── 低层 ──────────────────────────────────────────────
    def _write(self, line=""):
        try:
            self.stream.write(line + "\n")
            self.stream.flush()
        except Exception:
            pass

    def _dim(self, text, role="text.dim"):
        width = self.cols - 3
        for seg in _words(text, max(8, width)):
            self._write(U.paint(RAIL, "rail") + " " + U.paint(U.plain(seg), role))

    def blank(self):
        self._write("")

    # ── 事件 ──────────────────────────────────────────────
    def thinking(self, text):
        text = str(text or "").strip()
        if not text:
            return
        self._dim(text, "think.text")

    def planned(self, data):
        names = data.get("names") or data.get("tools") or []
        if isinstance(names, (list, tuple)) and len(names) > 1:
            self.total = len(names)

    def tool_call(self, data):
        self.idx += 1
        name = str(data.get("name") or "?")
        tid = str(data.get("id") or name)
        self.starts[tid] = time.time()
        try:
            self.blank()
            for ln in TR.call_lines(name, data.get("args") or {},
                                    idx=self.idx, total=self.total,
                                    cols=self.cols,
                                    classic=_classic()):
                self._write(ln)
        except Exception:
            self._write("  %s %s" % (U.glyph("tool_dot"), name))

    def tool_result(self, data):
        self.done += 1
        name = str(data.get("name") or "?")
        tid = str(data.get("id") or name)
        dt = max(0.0, time.time() - self.starts.pop(tid, time.time()))
        preview = str(data.get("preview") or data.get("output") or "").strip()
        ok = bool(data.get("ok", True))
        if preview.startswith(("[错误]", "[!!]")):
            ok = False
        files = data.get("files")
        table_text = data.get("table_text") or data.get("table") or ""
        try:
            from .. import config as _cfg
            full = bool(getattr(_cfg, "FULL_TOOL_OUTPUT", False))
        except Exception:
            full = False
        try:
            for ln in TR.result_lines(name, preview, ok=ok, elapsed=dt,
                                      done=self.done, total=self.total,
                                      cols=self.cols, full=full, files=files,
                                      table_text=table_text):
                self._write(ln)
        except Exception:
            self._write("  %s %s · %s · %.1fs"
                        % (U.glyph("result"), name,
                           "成功" if ok else "失败", dt))

    def note(self, ev, data):
        text = data.get("text") or data.get("message") or ""
        if not text:
            return
        role = {"warning": "warn", "error": "error", "compact": "text.dim"}.get(
            ev, "text.dim")
        for seg in _words(text, self.cols - 3):
            self._write(U.paint(U.glyph("kv"), "text.faint") + " "
                        + U.paint(U.plain(seg), role))

    def step(self, data):
        n = data.get("n") or data.get("step")
        if n:
            self._write(U.paint("  ── 步骤 %s ──" % n, "hud.line"))


def _classic():
    try:
        from . import toolstyle
        return not toolstyle.claude_style()
    except Exception:
        return False