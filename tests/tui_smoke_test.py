# -*- coding: utf-8 -*-
"""TUI 端到端冒烟回归网（R136.102 / AC136.102.1–.8）。

目的：十几条线并行改 TUI 时，兜住「一条线改坏另一条线的产出」这类跨模块回归。
做法：不真开终端，用 headless 方式把既有零件串成一条完整链路——
布局 ``tui_box`` → 组件 ``tui_widgets`` → 表格 ``tui_table_v2`` →
取色 ``tui_palette`` / ``theme_tokens`` → 脏区 ``tui_dirty`` → 焦点 ``tui_focus``，
对 8 个场景的完整帧做 SHA256（截断 16 位）快照。

覆盖：
  AC136.102.1  8 个场景各输出一份完整帧，帧行数 == 目标行数、每行显示宽 == 目标列数
  AC136.102.2  帧内无未替换占位符（``{name}`` / ``%s`` / i18n key 直出 / TODO 等）
  AC136.102.3  ``plain()`` 之后不残留 ESC 或 C0 控制符（ANSI 序列必须被完整消费）
  AC136.102.4  同一场景连跑两次，帧字节完全相同（确定性）
  AC136.102.5  快照缺失时打印当前 sha16 并**判红**，不静默写入；生成需显式开关
  AC136.102.6  脏区增量重绘与全量重绘在虚拟屏上逐字节相同（含 8 个场景）
  AC136.102.7  焦点遍历与模态栈行为稳定（弹层顺序、环回、隐藏节点跳过）
  AC136.102.8  8 场景总耗时 < 10s；快照只存 16 位摘要，不落全文哈希

快照生成（仅首次/有意改版时）::

    # PowerShell
    $env:XLLY_TUI_SMOKE_UPDATE = "1"
    python -m unittest tests.tui_smoke_test -v
    Remove-Item Env:XLLY_TUI_SMOKE_UPDATE

    # 或脚本方式
    python tests/tui_smoke_test.py --update-snapshot

常规运行（在 xlly-harness 下）::

    python -m compileall -q xlly_harness
    python -m unittest tests.tui_smoke_test -v

边界（本网**不**覆盖）：
  - 不验证交互键位/键位冲突（``tui_keys`` 的 AST 审计另有用例）；
  - 不验证真实终端能力协商（TERM、鼠标、括号粘贴、truecolor 探测）；
  - 不验证主渲染入口的会话/流式输出，仅验证零件组合出的静态帧；
  - 不验证实际写 stdout 的编码降级（帧出口的 ENC_FALLBACK 另有断言）。
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

_TMP = tempfile.mkdtemp(prefix="xlly-tui-smoke-")
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_LANG"] = "zh"
# 固定 truecolor：SGR 真实存在，快照才有区分度；与 tests/tui_widgets_test 同口径。
os.environ["XLLY_CLI_COLOR"] = "truecolor"
# 显式保留 Unicode 框线（真 ASCII 终端的降级链不在本网范围）。
os.environ["XLLY_CLI_ASCII"] = "0"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import theme_tokens as TT   # noqa: E402
from xlly_harness.cli import tui_box as B         # noqa: E402
from xlly_harness.cli import tui_dirty as D       # noqa: E402
from xlly_harness.cli import tui_focus as F       # noqa: E402
from xlly_harness.cli import tui_palette as P     # noqa: E402
from xlly_harness.cli import tui_table_v2 as T    # noqa: E402
from xlly_harness.cli import tui_widgets as K     # noqa: E402
from xlly_harness.cli import widths as W          # noqa: E402
from xlly_harness.utils import io as UIO          # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
SNAP_PATH = os.path.join(_HERE, "snapshots", "tui_smoke_frames.json")
SNAP_SCHEMA = 1
ELLIPSIS = "…"

#: 未替换占位符 / i18n key 直出 / 裸标记的判据（作用于 plain 文本）。
_PLACEHOLDERS = (
    re.compile(r"\{[A-Za-z_][A-Za-z0-9_.]*\}"),
    re.compile(r"%[sdr](?![A-Za-z0-9_])"),
    re.compile(r"\b(?:widget|table\.v2|tui\.focus|palette\.role)\.[a-z0-9_.]+"),
    re.compile(r"\b(?:TODO|FIXME|MISSING|PLACEHOLDER)\b"),
)

MESSAGES = (
    ("assistant", "Smoke net online. Eight scenes render headless and get hashed."),
    ("user", "Run the table scene at 40 columns and check every row width."),
    ("assistant", "中文宽度也要算对：每个汉字占两列，行尾必须补齐到终端列数。"),
    ("user", "Then verify the diff and dialog scenes stay deterministic."),
)

CODE_LINES = (
    "def add(a, b):",
    "    return a + b",
    "print(add(1, 2))",
)

DIFF_LINES = (
    "--- a/xlly_harness/cli/tui_smoke_test.py",
    "+++ b/xlly_harness/cli/tui_smoke_test.py",
    "@@ -1,3 +1,4 @@",
    " def build_frame():",
    "-    return 0",
    "+    return []",
    "+    # empty frame",
)

TABLE_HEADERS = ("suite", "status", "ms")
TABLE_ROWS = (
    ("tui_box", "ok", "2"),
    ("tui_widgets", "ok", "5"),
    ("tui_table_v2", "ok", "4"),
    ("tui_dirty", "fail", "7"),
)

DIALOG_BODY = "Apply the pending patch to the table renderer?"
SESSIONS = ("main · smoke", "review · diff", "bench · table", "docs · i18n")


# ═══════════════════════════════════════════════════════
# 一、宽度安全的基础排版（ANSI 感知）
# ═══════════════════════════════════════════════════════
def _fit(text, width):
    """裁剪/补齐到精确显示宽度；``widths.trunc`` 不认 ANSI，这里自己切 token。"""
    text = "" if text is None else str(text)
    width = int(width)
    if width <= 0:
        return ""
    if W.dw(text) <= width:
        return W.pad(text, width)
    budget = max(0, width - W.dw(ELLIPSIS))
    out, used, has_esc = [], 0, False
    for is_esc, tok in W.tokens(text):
        if is_esc:
            has_esc = True
            out.append(tok)
            continue
        step = W.cw(tok)
        if used + step > budget:
            break
        out.append(tok)
        used += step
    out.append(ELLIPSIS)
    if has_esc:
        # 尾部 reset 被截掉时必须补上，否则颜色会漏到补白空格上。
        out.append("\x1b[0m")
    return W.pad("".join(out), width)


def _block(lines, width, height):
    """行块规整：每行精确 width，行数精确 height（不足补空行，超出截断）。"""
    rows = [_fit(x, width) for x in list(lines)[:max(0, int(height))]]
    rows.extend(" " * int(width) for _ in range(int(height) - len(rows)))
    return rows


def _wrap(text, width):
    """按显示宽度贪心折行（中文按字符宽度硬切，不做词边界假设）。"""
    width = int(width)
    if width <= 0:
        return [""]
    out, line, used = [], "", 0
    for word in str(text).split():
        step = W.dw(word)
        sep = 1 if line else 0
        if used + sep + step <= width:
            line = (line + " " + word) if line else word
            used += sep + step
            continue
        if line:
            out.append(line)
            line, used = "", 0
        for ch in word:
            cw = W.cw(ch)
            if used + cw > width:
                out.append(line)
                line, used = "", 0
            line += ch
            used += cw
    if line:
        out.append(line)
    return out or [""]


def _widget_rows(widget, width, height):
    widget.measure(width, height)
    return list(widget.paint())


def _focus_step(ids, current):
    """焦点环回一步，返回下一站 node_id；同时校验树结构可建。"""
    tree = F.FocusTree(F.FocusNode(
        "root", focusable=False, children=[F.FocusNode(i) for i in ids]))
    node = tree.next(current)
    if node is None:
        raise AssertionError("focus tree is empty: %r" % (ids,))
    return node.node_id


# ═══════════════════════════════════════════════════════
# 二、帧拼装：box 布局 → 命名区域 → 逐行横向拼接
# ═══════════════════════════════════════════════════════
def _frame(cols, rows, root, painters):
    """按布局把各命名区域画成整帧；每行必须恰好 ``cols`` 显示宽度。"""
    node = B.layout(root, cols, rows)
    segs = [[] for _ in range(rows)]
    for item in node.walk():
        painter = painters.get(item.box.name)
        if painter is None:
            continue
        cell = item.content
        if cell.w <= 0 or cell.h <= 0:
            continue
        if cell.x < 0 or cell.x + cell.w > cols:
            raise AssertionError("region %r out of frame: %r"
                                 % (item.box.name, (cell.x, cell.w, cols)))
        block = _block(painter(cell.w, cell.h), cell.w, cell.h)
        for k, line in enumerate(block):
            y = cell.y + k
            if 0 <= y < rows:
                segs[y].append((cell.x, line))
    lines = []
    for y in range(rows):
        parts, cur = [], 0
        for x, seg in sorted(segs[y], key=lambda pair: pair[0]):
            if x < cur:
                raise AssertionError("overlapping regions on row %d" % y)
            parts.append(" " * (x - cur))
            parts.append(seg)
            cur = x + W.dw(seg)
        parts.append(" " * max(0, cols - cur))
        lines.append("".join(parts))
    return lines


def _frame_bytes(lines):
    return ("\n".join(lines) + "\n").encode("utf-8")


def _sha16(lines):
    return hashlib.sha256(_frame_bytes(lines)).hexdigest()[:16]


def _glyph_mode():
    """区分 unicode / ascii 字形档位，避免跨编码环境静默对不上快照。"""
    try:
        if TT.icon_pair("ok")[0] == "✓" and TT.border_chars("unicode")["tl"] == "╭":
            return "unicode"
    except Exception:                                    # noqa: BLE001 - 档位探测
        pass
    return "ascii"


# ═══════════════════════════════════════════════════════
# 三、内容块
# ═══════════════════════════════════════════════════════
def _message_block(items, width, height):
    lines = []
    for role, text in items:
        color = "info" if role == "assistant" else "link"
        lines.append(P.paint(role, color))
        for seg in _wrap(text, max(4, width - 2)):
            lines.append("  " + P.paint(seg, "text"))
        lines.append("")
    return _block(lines, width, height)


def _code_block(width, height):
    lines = [
        P.paint("assistant", "info"),
        _widget_rows(K.Divider("python"), width, 1)[0],
        "",
    ]
    for no, code in enumerate(CODE_LINES, 1):
        lines.append(" " + P.paint("%2d" % no, "muted") + "  " + P.paint(code, "text"))
    lines.extend(("", P.paint("run tool", "info")))
    return _block(lines, width, height)


def _diff_block(width, height):
    lines = [
        P.paint("assistant", "info"),
        _widget_rows(K.Divider("diff"), width, 1)[0],
        "",
    ]
    for text in DIFF_LINES:
        if text.startswith("+"):
            role = "ok"
        elif text.startswith("-"):
            role = "error"
        elif text.startswith("@@"):
            role = "info"
        else:
            role = "text"
        lines.append(P.paint(text, role, with_symbol=False))
    return _block(lines, width, height)


def _table_block(width, height):
    render = T.render_table(TABLE_HEADERS, TABLE_ROWS, width=width,
                            footer=True, page_size=3, page_index=0)
    return _block(render.lines, width, height)


def _footer_block(width, height, note=""):
    line = (P.paint("ready", "ok") + "  " + P.paint("job=build", "info")
            + "  " + P.paint("disk=92%", "warn"))
    rows = [line]
    if height > 1:
        rows.append(P.paint(note or "enter send · esc cancel", "muted"))
    return _block(rows, width, height)


# ═══════════════════════════════════════════════════════
# 四、8 个场景
# ═══════════════════════════════════════════════════════
def _scene_message_flow(cols, rows):
    focused = _focus_step(["composer.input", "composer.send"], "composer.input")
    root = B.column(
        B.Box(name="header", height="fixed:1"),
        B.Box(name="body", height="flex:1"),
        B.Box(name="toast", height="fixed:1"),
        B.row(B.Box(name="composer.input", width="flex:1"),
              B.Box(name="composer.send", width="fixed:8"),
              height="fixed:1", gap=1),
        B.Box(name="footer", height="fixed:1"),
    )
    painters = {
        "header": lambda w, h: _widget_rows(K.Divider("xlly · smoke"), w, h),
        "body": lambda w, h: _message_block(MESSAGES, w, h),
        "toast": lambda w, h: _widget_rows(
            K.Toast("snapshot baseline loaded", level="ok"), w, h),
        "composer.input": lambda w, h: _widget_rows(
            K.Input("run the smoke net", focused=True), w, h),
        "composer.send": lambda w, h: _widget_rows(
            K.Button("send", focused=(focused == "composer.send")), w, h),
        "footer": lambda w, h: _footer_block(w, h),
    }
    return root, painters


def _scene_code_block(cols, rows):
    root = B.column(
        B.Box(name="header", height="fixed:1"),
        B.Box(name="code", height="flex:1"),
        B.Box(name="toast", height="fixed:1"),
        B.Box(name="footer", height="fixed:1"),
    )
    painters = {
        "header": lambda w, h: _widget_rows(K.Divider("assistant"), w, h),
        "code": lambda w, h: _code_block(w, h),
        "toast": lambda w, h: _widget_rows(
            K.Toast("exit=0 · 3 lines", level="ok"), w, h),
        "footer": lambda w, h: _footer_block(w, h),
    }
    return root, painters


def _scene_diff(cols, rows):
    root = B.column(
        B.Box(name="header", height="fixed:1"),
        B.Box(name="diff", height="flex:1"),
        B.Box(name="toast", height="fixed:1"),
        B.Box(name="footer", height="fixed:1"),
    )
    painters = {
        "header": lambda w, h: _widget_rows(K.Divider("review"), w, h),
        "diff": lambda w, h: _diff_block(w, h),
        "toast": lambda w, h: _widget_rows(
            K.Toast("1 file changed", level="warn"), w, h),
        "footer": lambda w, h: _footer_block(w, h),
    }
    return root, painters


def _scene_table(cols, rows):
    root = B.column(
        B.Box(name="header", height="fixed:1"),
        B.Box(name="table", height="flex:1"),
        B.Box(name="footer", height="fixed:1"),
    )
    painters = {
        "header": lambda w, h: _widget_rows(K.Divider("test matrix"), w, h),
        "table": lambda w, h: _table_block(w, h),
        "footer": lambda w, h: _footer_block(w, h),
    }
    return root, painters


def _scene_dialog(cols, rows):
    stack = F.ModalStack(limit=4)
    stack.push({"id": "confirm"}, "confirm")
    root = B.column(
        B.Box(name="header", height="fixed:1"),
        B.row(B.Box(width="flex:1"),
              B.Box(name="dialog.zone", width="58%"),
              B.Box(width="flex:1"),
              height="flex:1"),
        B.Box(name="footer", height="fixed:1"),
    )

    def zone(width, height):
        dialog = K.Dialog("Confirm", DIALOG_BODY,
                          buttons=[("ok", "OK"), ("cancel", "Cancel")])
        dw, dh = dialog.measure(width, height)
        body = list(dialog.paint())
        top = max(0, (height - dh) // 2)
        left = max(0, (width - dw) // 2)
        out = [" " * width] * top
        out.extend(_fit(" " * left + line, width) for line in body)
        out.extend([" " * width] * max(0, height - len(out)))
        return out

    painters = {
        "header": lambda w, h: _widget_rows(K.Divider("approval"), w, h),
        "dialog.zone": zone,
        "footer": lambda w, h: _footer_block(
            w, h, "modal depth=%d" % stack.depth),
    }
    return root, painters


def _scene_sidebar_footer(cols, rows):
    root = B.column(
        B.row(B.Box(name="side", width="26%"),
              B.Box(name="main", width="flex:1"),
              height="flex:1", gap=1),
        B.Box(name="footer", height="fixed:2"),
    )
    painters = {
        "side": lambda w, h: _widget_rows(K.List(SESSIONS, selected=1), w, h),
        "main": lambda w, h: _message_block(MESSAGES, w, h),
        "footer": lambda w, h: _footer_block(
            w, h, "tab focus · ctrl+c quit"),
    }
    return root, painters


def _scene_narrow(cols, rows):
    root = B.column(
        B.Box(name="header", height="fixed:1"),
        B.Box(name="body", height="flex:1"),
        B.Box(name="toast", height="fixed:1"),
        B.row(B.Box(name="composer.input", width="flex:1"),
              B.Box(name="composer.send", width="fixed:8"),
              height="fixed:1", gap=0),
        B.Box(name="footer", height="fixed:1"),
    )
    painters = {
        "header": lambda w, h: _widget_rows(K.Divider("40 cols"), w, h),
        "body": lambda w, h: _message_block(MESSAGES, w, h),
        "toast": lambda w, h: _widget_rows(
            K.Toast("narrow frame", level="info"), w, h),
        "composer.input": lambda w, h: _widget_rows(
            K.Input("type here", focused=True), w, h),
        "composer.send": lambda w, h: _widget_rows(K.Button("go"), w, h),
        "footer": lambda w, h: _footer_block(w, h),
    }
    return root, painters


def _scene_wide(cols, rows):
    focused = _focus_step(["side", "composer.input", "composer.send"],
                          "composer.input")
    main = B.column(
        B.Box(name="main.header", height="fixed:1"),
        B.Box(name="main.body", height="flex:1"),
        B.Box(name="main.table", height="fixed:9"),
        B.row(B.Box(name="composer.input", width="flex:1"),
              B.Box(name="composer.send", width="fixed:10"),
              height="fixed:1", gap=1),
    )
    root = B.column(
        B.row(B.Box(name="side", width="20%"), main, height="flex:1", gap=1),
        B.Box(name="footer", height="fixed:1"),
    )
    painters = {
        "side": lambda w, h: _widget_rows(K.List(SESSIONS, selected=0), w, h),
        "main.header": lambda w, h: _widget_rows(K.Divider("200 cols"), w, h),
        "main.body": lambda w, h: _message_block(MESSAGES, w, h),
        "main.table": lambda w, h: _table_block(w, h),
        "composer.input": lambda w, h: _widget_rows(
            K.Input("wide terminal", focused=True), w, h),
        "composer.send": lambda w, h: _widget_rows(
            K.Button("send", focused=(focused == "composer.send")), w, h),
        "footer": lambda w, h: _footer_block(w, h),
    }
    return root, painters


SCENARIOS = (
    {"name": "message_flow", "cols": 80, "rows": 24, "build": _scene_message_flow},
    {"name": "code_block", "cols": 80, "rows": 24, "build": _scene_code_block},
    {"name": "diff_view", "cols": 80, "rows": 24, "build": _scene_diff},
    {"name": "table", "cols": 90, "rows": 24, "build": _scene_table},
    {"name": "dialog", "cols": 80, "rows": 24, "build": _scene_dialog},
    {"name": "sidebar_footer", "cols": 100, "rows": 24, "build": _scene_sidebar_footer},
    {"name": "narrow_40", "cols": 40, "rows": 16, "build": _scene_narrow},
    {"name": "wide_200", "cols": 200, "rows": 30, "build": _scene_wide},
)


def _render(scene):
    root, painters = scene["build"](scene["cols"], scene["rows"])
    return _frame(scene["cols"], scene["rows"], root, painters)


# ═══════════════════════════════════════════════════════
# 五、快照读写
# ═══════════════════════════════════════════════════════
def _update_mode():
    flag = os.environ.get("XLLY_TUI_SMOKE_UPDATE", "").strip().lower()
    return flag in ("1", "true", "yes", "on")


def _load_snapshot():
    if not os.path.exists(SNAP_PATH):
        return None
    with open(SNAP_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _write_snapshot(frames):
    payload = {"schema": SNAP_SCHEMA, "glyph_mode": _glyph_mode(), "frames": frames}
    ok, why = UIO.save_json(SNAP_PATH, payload, backup=False)
    if not ok:
        raise AssertionError("快照写入失败：%s" % why)


# ═══════════════════════════════════════════════════════
# 六、验收
# ═══════════════════════════════════════════════════════
class TuiSmokeTest(unittest.TestCase):

    def _assert_frame(self, scene, lines):
        cols, rows, name = scene["cols"], scene["rows"], scene["name"]
        self.assertEqual(len(lines), rows, "%s: 帧行数" % name)
        for idx, line in enumerate(lines):
            where = "%s: 第 %d 行" % (name, idx)
            self.assertEqual(W.dw(line), cols, "%s: 显示宽度 != %d" % (where, cols))
            plain = W.plain(line)
            self.assertNotIn("\x1b", plain, "%s: 残留 ESC 序列" % where)
            c0 = [hex(ord(ch)) for ch in plain if ord(ch) < 32]
            self.assertEqual(c0, [], "%s: 残留控制字符 %r" % (where, c0))
            for pat in _PLACEHOLDERS:
                self.assertIsNone(pat.search(plain),
                                  "%s: 命中占位符 %r" % (where, pat.pattern))

    def test_frames_contract(self):
        snap = _load_snapshot()
        if snap is not None:
            self.assertEqual(snap.get("schema"), SNAP_SCHEMA, "快照 schema 不符")
            self.assertEqual(snap.get("glyph_mode"), _glyph_mode(),
                             "字形档位与快照不一致（快照=%r，当前=%r），"
                             "请在同一档位重新生成"
                             % (snap.get("glyph_mode"), _glyph_mode()))
        frames = (snap or {}).get("frames", {})
        missing, actual = [], {}
        for scene in SCENARIOS:
            with self.subTest(scene=scene["name"]):
                lines = _render(scene)
                self._assert_frame(scene, lines)
                again = _render(scene)
                self.assertEqual(_frame_bytes(lines), _frame_bytes(again),
                                 "%s: 两次渲染字节不同（非确定性）" % scene["name"])
                digest = _sha16(lines)
                actual[scene["name"]] = {
                    "sha16": digest,
                    "cols": scene["cols"],
                    "rows": scene["rows"],
                    "bytes": len(_frame_bytes(lines)),
                }
                print("[tui-smoke] %-16s %dx%d sha16=%s bytes=%d"
                      % (scene["name"], scene["cols"], scene["rows"],
                         digest, actual[scene["name"]]["bytes"]))
                record = frames.get(scene["name"])
                if record is None:
                    missing.append((scene["name"], digest))
                    continue
                if _update_mode():
                    continue
                self.assertEqual(record.get("sha16"), digest,
                                 "%s: 快照摘要不符（期望 %s，实际 %s）。"
                                 "确认是有意改版后再用 XLLY_TUI_SMOKE_UPDATE=1 重生成"
                                 % (scene["name"], record.get("sha16"), digest))
                self.assertEqual(record.get("cols"), scene["cols"], "cols 快照不符")
                self.assertEqual(record.get("rows"), scene["rows"], "rows 快照不符")
        if _update_mode():
            _write_snapshot(actual)
            print("[tui-smoke] 快照已写入 %s（%d 场景）" % (SNAP_PATH, len(actual)))
            return
        if missing:
            detail = "，".join("%s=%s" % pair for pair in missing)
            self.fail(
                "快照缺失 %d 个场景：%s。当前 sha16 见上；首次生成请显式开启："
                "PowerShell 设为 XLLY_TUI_SMOKE_UPDATE=1 后重跑，"
                "或 python tests/tui_smoke_test.py --update-snapshot"
                % (len(missing), detail))

    def test_dirty_incremental_matches_full(self):
        for scene in SCENARIOS:
            with self.subTest(scene=scene["name"]):
                cols, rows = scene["cols"], scene["rows"]
                lines_a = _render(scene)
                lines_b = _mutate(lines_a)
                self.assertNotEqual(lines_a, lines_b, "变异未生效")
                sched = D.FrameScheduler(cols, rows, merge_window=0.0)
                first = sched.flush(lines_a, reason=D.REASON_FIRST)
                dirty = sched.flush(lines_b, reason=D.REASON_DIRTY)
                self.assertFalse(dirty.full, "第二次出帧应走脏区增量")
                screen = D.VirtualScreen(cols, rows)
                screen.feed_plan(first)
                screen.feed_plan(dirty)
                full = D.FrameScheduler(cols, rows, merge_window=0.0).flush(
                    lines_b, reason=D.REASON_FIRST)
                ref = D.VirtualScreen(cols, rows)
                ref.feed_plan(full)
                self.assertEqual(screen.snapshot_bytes(), ref.snapshot_bytes(),
                                 "%s: 局部重绘 != 全量重绘" % scene["name"])

    def test_focus_cycle_and_modal_stack(self):
        ids = ["sidebar.list", "body.composer", "footer.action"]
        tree = F.FocusTree(F.FocusNode(
            "root", focusable=False, children=[F.FocusNode(i) for i in ids]))
        self.assertEqual(tree.ids(), ids)
        self.assertEqual(tree.first().node_id, ids[0])
        self.assertEqual(tree.last().node_id, ids[-1])
        step = [tree.next(ids[0]).node_id, tree.next(ids[1]).node_id]
        self.assertEqual(step, [ids[1], ids[2]])
        self.assertEqual(tree.next(ids[2]).node_id, ids[0], "Tab 应环回首个节点")
        self.assertEqual(tree.prev(ids[0]).node_id, ids[2], "Shift+Tab 应环回末个节点")

        hidden = F.FocusNode("panel", focusable=False, visible=False,
                             children=[F.FocusNode("hidden.child")])
        tree2 = F.FocusTree(F.FocusNode(
            "root", focusable=False,
            children=[F.FocusNode("visible.one"), hidden]))
        self.assertEqual(tree2.ids(), ["visible.one"], "隐藏子树必须跳过")

        stack = F.ModalStack(limit=4)
        stack.push({"id": 1}, "confirm")
        stack.push({"id": 2}, "menu")
        self.assertEqual(stack.names(), ("confirm", "menu"))
        self.assertEqual(stack.depth, 2)
        self.assertEqual(stack.top().modal, {"id": 2})
        self.assertEqual(stack.pop().modal, {"id": 2})
        self.assertEqual(stack.names(), ("confirm",))
        small = F.ModalStack(limit=1)
        small.push({"id": 3}, "only")
        with self.assertRaises(F.ModalStackFull):
            small.push({"id": 4}, "overflow")

    def test_snapshot_digests_are_truncated(self):
        snap = _load_snapshot()
        if snap is None:
            self.skipTest("快照尚未生成")
        for name, record in snap.get("frames", {}).items():
            self.assertRegex(record.get("sha16", ""), r"^[0-9a-f]{16}$",
                             "%s: 快照摘要必须是 16 位小写十六进制" % name)

    def test_render_runtime_budget(self):
        start = time.perf_counter()
        for _ in range(2):
            for scene in SCENARIOS:
                _render(scene)
        elapsed = time.perf_counter() - start
        print("[tui-smoke] 8 场景 ×2 轮 headless 渲染耗时 %.3fs" % elapsed)
        self.assertLess(elapsed, 10.0, "渲染耗时异常（>10s），不适合作为冒烟网")


def _mutate(lines):
    """把某行一个可见字符换成 Z，宽度不变；用于脏区增量 vs 全量的对照。"""
    out = list(lines)
    for idx in range(len(out) - 1, -1, -1):
        toks = W.tokens(out[idx])
        for pos in range(len(toks) - 1, -1, -1):
            is_esc, tok = toks[pos]
            if is_esc or not tok.strip() or tok == "Z":
                continue
            toks[pos] = (False, "Z")
            out[idx] = "".join(t for _esc, t in toks)
            return out
    return out


if __name__ == "__main__":
    argv = [a for a in sys.argv[1:] if a != "--update-snapshot"]
    if len(argv) != len(sys.argv) - 1:
        os.environ["XLLY_TUI_SMOKE_UPDATE"] = "1"
    unittest.main(argv=[sys.argv[0]] + argv, verbosity=2)
