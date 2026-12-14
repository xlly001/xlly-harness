# -*- coding: utf-8 -*-
"""对话框/浮层宽度口径统一 + 浮层接入组件契约（R136.100）。

覆盖：
  1. 统一公式 ``dialog_width``：floor、92%、硬上限 160、最小 24；
  2. 整屏与浮层 6 档宽度表（60/80/100/160/200/260）；
  3. 浮层 8 类 × 5 档宽度切换前后**逐字节等价**（对照旧合成算法）；
  4. 切换前基线快照 sha256 不变；
  5. ``_OverlayDialog`` 的 measure/paint/hit 三件套契约；
  6. ``_w`` 只是「按内容宽」的提示值，仍受 160 上限约束（不得成为口径后门）。

运行（在 xlly-harness 下）::

    python -m compileall -q xlly_harness
    python -m unittest tests.tui_dialog_width_test -v
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="xlly-dlgwidth-test-")
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_LANG"] = "zh"
os.environ["XLLY_CLI_COLOR"] = "256"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_dlgview as D          # noqa: E402
from xlly_harness.cli import tui_composer_view as C    # noqa: E402
from xlly_harness.cli import ui_spec as U              # noqa: E402
from xlly_harness.cli.tui_text import _fit, _scroll_start, _dw  # noqa: E402

KINDS = ("confirm_cmd", "confirm_delete", "confirm_undo", "confirm_compact",
         "rewind_action", "confirm_kill_job", "message", "choice")
COLS = (60, 80, 100, 160, 200)
TABLE = (60, 80, 100, 160, 200, 260)
ROWS = 30

#: 8 类浮层各自不同的标题/条目数/选中项/提示，避免 8 份完全相同的样本。
CONTENT = {
    "confirm_cmd": ("执行命令", ["是", "否"], 0, "Esc 取消  ·  Enter 确认",
                    "elevated"),
    "confirm_delete": ("删除会话", ["删除", "取消"], 1,
                       "Esc 取消  ·  Enter 确认", "elevated"),
    "confirm_undo": ("撤销修改", ["撤销", "保留"], 0,
                     "Esc 关闭  ·  Enter 执行", "elevated"),
    "confirm_compact": ("压缩上下文", ["压缩", "取消"], 0,
                        "Esc 关闭  ·  Enter 开始", "surface"),
    "rewind_action": ("回退到该回合", ["回退并继续", "只回退", "取消"], 2,
                      "Esc 关闭  ·  Enter 选择", "elevated"),
    "confirm_kill_job": ("终止后台任务", ["终止", "取消"], 1,
                         "Esc 关闭  ·  Enter 终止", "surface"),
    "message": ("提示", ["知道了"], 0, "Esc 关闭  ·  Enter 确定", "elevated"),
    "choice": ("选择操作", ["查看详情", "重试", "跳过", "取消", "返回"],
               4, "Esc 关闭  ·  Enter 确认", "elevated"),
}

#: 基线 sha 分两把锁：
#:   · BASELINE_SHA —— 完整字节（含 SGR）。[2026-11-10 胶囊拆角色] 由旧值
#:     ``be3b454b…`` 更新：两者差异**只有**标题 Esc 胶囊的 SGR（256 档
#:     ``97``+``88`` → ``30``+``173``）。把 ``sel.solid`` / ``sel.solid.text``
#:     临时改回旧值可**逐字节复现**旧 sha，证明浮层几何与文字零变化。
#:     [2026-11-13 P0-2] 由 ``1733a4ed…`` 更新到 ``fcce5af7…``：**只由
#:     ``text.faint``（``#5F6E82`` → ``#6F8198``，7b4ab087 有意调色）引起**，
#:     与 ``table.border`` 无关 —— 实测只回退 ``text.faint`` 即可逐字节复现
#:     ``1733a4ed…``，只回退 ``table.border`` 时 sha 纹丝不动。四个点的 plain
#:     仍是 ``aeb372aa…``，变化只在 SGR 字节。
#:   · BASELINE_PLAIN_SHA —— 去掉全部 SGR 后的文本 + 几何；颜色调整不得移动它。
BASELINE_SHA = "fcce5af73ee153f25ef0734bcb85006a1c08f597a7b51284063df1e77d36a557"
BASELINE_PLAIN_SHA = "aeb372aa2b588e127c293cf8ca4138d7ec564d37f701d73bd1000253f6a8cafd"


def make_dlg(kind):
    title, labels, sel, hint, bg = CONTENT[kind]
    return {
        "kind": kind,
        "title": title,
        "sel": sel,
        "items": [{"label": x} for x in labels],
        "hint": hint,
        "_box_bg": bg,
    }


def snapshot():
    out = {}
    for kind in KINDS:
        for cols in COLS:
            w = C.content_width(cols)
            view = ["~" * w for _ in range(ROWS)]
            view = D.overlay_dialog(view, make_dlg(kind), w)
            geo = D._overlay_geometry(make_dlg(kind), w, ROWS)
            out["%s@%d" % (kind, cols)] = {
                "geo": list(geo), "w": w, "lines": view}
    return out


def legacy_overlay(view, dlg, w):
    """改动前的合成路径：几何 + dialog_box_lines + 手工覆盖。"""
    n = len(view)
    if n < 4:
        return view
    left, top, W, H = D._overlay_geometry(dlg, w, n)
    box = D.dialog_box_lines(dlg, W, H)
    for i, row in enumerate(box[:H]):
        view[top + i] = (" " * left + _fit(row, W)
                         + " " * max(0, w - left - W))
    return view


class WidthFormulaTest(unittest.TestCase):

    def test_floor_ratio_and_cap(self):
        self.assertEqual(C.dialog_width(100), 92)
        self.assertEqual(C.dialog_width(161), 148)   # floor(148.12)
        self.assertEqual(C.dialog_width(200), 160)   # 上限压住 184
        self.assertEqual(C.dialog_width(260), 160)   # 上限压住 239
        self.assertEqual(C.dialog_width(24), 24)     # 下限
        self.assertLessEqual(C.dialog_width(199), C.DIALOG_W_CAP)

    def test_overlay_width_identical_to_legacy(self):
        """浮层旧公式与新公式在 24..400 全值域逐值相同（零回归面）。"""
        for w in range(24, 401):
            legacy = min(max(24, min(160, w - 2, int(w * 0.92))), w)
            self.assertEqual(C.dialog_width(w), legacy, "w=%d" % w)

    def test_six_column_table(self):
        expect = {
            60: (55, 55),
            80: (73, 73),
            100: (92, 92),
            160: (147, 147),
            200: (160, 160),
            260: (160, 160),
        }
        for cols in TABLE:
            panel = C.dialog_panel_width(cols)
            overlay = D._overlay_geometry({}, C.content_width(cols), ROWS)[2]
            self.assertEqual((panel, overlay), expect[cols], "cols=%d" % cols)
            self.assertLessEqual(panel, C.DIALOG_W_CAP)
            self.assertLessEqual(overlay, C.DIALOG_W_CAP)

    def test_forced_width_is_clamped_by_cap(self):
        """``_w`` 是「宽度=内容宽」的提示值，仍受 160 上限约束。

        [2026-11-10 收尾拍板] 旧语义 ``18..w`` 不受上限改写，等于给统一口径
        开后门：任何调用方传 188 就绕开 160。三处真实调用点（人格 / 名册 /
        预设）都是内容派生值，内置文案实测最大 41 列，夹取对它们零影响。
        """
        # 越界值被压到 160
        big = {"kind": "choice", "_w": 188, "items": [{"label": "x"}]}
        self.assertEqual(D._overlay_geometry(big, 200, ROWS)[2],
                         C.DIALOG_W_CAP)
        # 未越界时保持「内容宽」语义不变，且不得超出正文列宽
        small = {"kind": "choice", "_w": 44, "items": [{"label": "x"}]}
        self.assertEqual(D._overlay_geometry(small, 200, ROWS)[2], 44)
        self.assertEqual(D._overlay_geometry(small, 100, ROWS)[2], 44)
        self.assertEqual(D._overlay_geometry(small, 40, ROWS)[2], 40)
        # 越界值在窄正文里仍受正文列宽约束
        self.assertEqual(D._overlay_geometry(big, 100, ROWS)[2], 100)


class OverlayEquivalenceTest(unittest.TestCase):

    def test_byte_equivalent_to_legacy_8_kinds(self):
        for kind in KINDS:
            dlg = make_dlg(kind)
            for cols in COLS:
                w = C.content_width(cols)
                new = D.overlay_dialog(
                    ["~" * w for _ in range(ROWS)], make_dlg(kind), w)
                old = legacy_overlay(
                    ["~" * w for _ in range(ROWS)], make_dlg(kind), w)
                self.assertEqual(new, old, "%s@%d" % (kind, cols))
                # 覆盖区每行宽度必须等于正文宽，不能多也不能少
                for line in new:
                    self.assertEqual(_dw(line), w)

    def test_baseline_snapshot_sha_unchanged(self):
        raw = json.dumps(snapshot(), ensure_ascii=False,
                         sort_keys=True).encode("utf-8")
        self.assertEqual(hashlib.sha256(raw).hexdigest(), BASELINE_SHA)

    def test_plain_snapshot_sha_unchanged(self):
        """去 SGR 后的文本与几何必须与改色前完全一致（颜色不是布局）。"""
        snap = snapshot()
        for key in snap:
            snap[key]["lines"] = [U.plain(x) for x in snap[key]["lines"]]
        raw = json.dumps(snap, ensure_ascii=False,
                         sort_keys=True).encode("utf-8")
        self.assertEqual(hashlib.sha256(raw).hexdigest(), BASELINE_PLAIN_SHA)


class OverlayHitTest(unittest.TestCase):

    def widget(self, kind="choice", w=60, n=30):
        dlg = make_dlg(kind)
        left, top, W, H = D._overlay_geometry(dlg, w, n)
        widget = D._OverlayDialog(dlg, w, n)
        widget.measure(W, H)
        return widget, dlg, W, H

    def test_item_rows_and_blank_rows(self):
        widget, dlg, W, H = self.widget()
        visible = max(1, H - 4)
        start = _scroll_start(dlg, visible, len(dlg["items"]))
        for r in range(visible):
            self.assertEqual(widget.hit(1, 2 + r), "item:%d" % (start + r))
        self.assertIsNone(widget.hit(1, 1))          # 标题下空行
        self.assertIsNone(widget.hit(1, 2 + visible))  # 提示行
        self.assertIsNone(widget.hit(W, 0))          # 右边界半开
        self.assertIsNone(widget.hit(1, H))          # 下边界半开

    def test_esc_chip_span(self):
        widget, _dlg, W, _H = self.widget()
        body_w = max(8, W - 2)
        self.assertEqual(widget.hit(body_w - 5, 0), "esc")
        self.assertEqual(widget.hit(body_w - 1, 0), "esc")
        self.assertIsNone(widget.hit(body_w, 0))     # 右侧补白不属于 chip

    def test_scroll_window_follows_scroll_start(self):
        widget, dlg, W, H = self.widget(n=8)
        visible = max(1, H - 4)
        start = _scroll_start(dlg, visible, len(dlg["items"]))
        self.assertGreater(start, 0)                 # sel=4 且窗口只有 3 行
        self.assertEqual(widget.hit(1, 2), "item:%d" % start)


if __name__ == "__main__":
    unittest.main(verbosity=2)
