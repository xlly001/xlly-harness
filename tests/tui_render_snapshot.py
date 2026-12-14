# -*- coding: utf-8 -*-
"""[2026-11-10 渲染接线] 帧字节快照：接线前/后各导出一份，按 SHA256 对照。

用法::

    python tests/tui_render_snapshot.py --out outputs/tui-render-before
    python tests/tui_render_snapshot.py --out outputs/tui-render-after
    python tests/tui_render_snapshot.py --compare outputs/tui-render-before \
        outputs/tui-render-after

脚本只读渲染入口 `tui_frame.render_frame`，不做任何写盘以外的副作用。
输出目录里的 ``<场景>.bin`` 是整帧（按 ``\\n`` 连接后 UTF-8 编码）的**完整
字节**，不是行列表；``manifest.json`` 记录每个场景的 SHA256 与尺寸。

接线开关（2026-11-10 拆成两半）：``XLLY_TUI_BIND_COLOR=1`` 打开新取色、
``XLLY_TUI_BIND_GEOM=1``（默认）打开新几何/组件。要复现「接线前」字节，
把颜色开关设为 ``0``（默认即 0），几何按需再设 ``0``。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
# 仅在本脚本作为 __main__ 运行时有效：本文件不是 unittest 测试类，
# 全仓无任何模块 import 它。若将来有人 import 本文件，下面两行会在
# import 时刻污染调用方进程的环境变量——届时必须改到 __main__ 内执行。
# 固定真彩档：不同机器/不同 TTY 探测不能影响字节比对。
os.environ["XLLY_CLI_COLOR"] = "truecolor"
# 只读渲染，不需要真实数据根；**强制**指向临时目录：`setdefault` 在
# `run_tests.bat` 恒设 `XLLY_DATA` 时不生效，会落进共享/真实根。
os.environ["XLLY_DATA"] = os.path.join(ROOT, "runtime", "tmp",
                                       "tui-render-snapshot")

from xlly_harness.cli import ui_spec as U          # noqa: E402
from xlly_harness.cli.tui_frame import render_frame  # noqa: E402
from xlly_harness.cli.tui_mock import build_mock   # noqa: E402


def _ask(st):
    st.ask = {"question": "允许执行写入吗？",
              "options": [{"label": "允许"}, {"label": "拒绝"}],
              "sel": 0}
    return st


def _plan(st):
    st.plan_pending = {"goal": "补渲染回归",
                       "plan": "先跑快照，再接线，最后逐条核对差异。",
                       "steps": 3, "sel": 1}
    return st


#: (场景名, mock 名, 列, 行, 主题, 额外状态)
SCENES = (
    ("01-chat-60-dark", "chat", 60, 20, "dark", None),
    ("02-chat-80-dark", "chat", 80, 24, "dark", None),
    ("03-chat-120-dark", "chat", 120, 32, "dark", None),
    ("04-chat-80-light", "chat", 80, 24, "light", None),
    ("05-sidebar-160-dark", "sidebar", 160, 40, "dark", None),
    ("06-sidebar-160-light", "sidebar", 160, 40, "light", None),
    ("07-palette-80-dark", "palette", 80, 24, "dark", None),
    ("08-sessions-120-light", "sessions", 120, 32, "light", None),
    ("09-ask-80-dark", "chat", 80, 24, "dark", _ask),
    ("10-plan-100-dark", "chat", 100, 30, "dark", _plan),
)


def scene_bytes(name, mock, cols, rows, theme, mutate):
    """返回该场景整帧的 UTF-8 字节（不含行尾换行的二义性：用 \\n 连接）。"""
    st = build_mock(mock)
    st.theme = theme
    if mutate is not None:
        st = mutate(st)
    # 先落到旧主题基线，再让适配层按开关决定是否叠加新令牌。
    U.set_theme(theme)
    try:
        from xlly_harness.cli import tui_render_bind as B
    except ImportError:                       # 接线前：模块还不存在
        B = None
    if B is not None:
        B.bind_theme(theme)
    frame = render_frame(st, cols, rows)
    return "\n".join(frame).encode("utf-8")


def export(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    manifest = {"scenes": {}, "bytes_total": 0}
    for scene in SCENES:
        name = scene[0]
        data = scene_bytes(*scene)
        with open(os.path.join(out_dir, name + ".bin"), "wb") as fh:
            fh.write(data)
        digest = hashlib.sha256(data).hexdigest()
        manifest["scenes"][name] = {
            "sha256": digest,
            "sha16": digest[:16],
            "bytes": len(data),
        }
        manifest["bytes_total"] += len(data)
        print("%-22s %s %7d B" % (name, digest[:16], len(data)))
    with open(os.path.join(out_dir, "manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2,
                  sort_keys=True)
    print("total: %d bytes -> %s" % (manifest["bytes_total"], out_dir))
    return manifest


def _first_diff(a, b):
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return i
    return n if len(a) != len(b) else -1


def compare(left, right):
    same = diff = 0
    for scene in SCENES:
        name = scene[0]
        pa = os.path.join(left, name + ".bin")
        pb = os.path.join(right, name + ".bin")
        with open(pa, "rb") as fh:
            a = fh.read()
        with open(pb, "rb") as fh:
            b = fh.read()
        ha, hb = (hashlib.sha256(x).hexdigest()[:16] for x in (a, b))
        if a == b:
            same += 1
            print("SAME %-22s %s" % (name, ha))
            continue
        diff += 1
        off = _first_diff(a, b)
        print("DIFF %-22s %s -> %s  first_byte=%d  len=%d/%d"
              % (name, ha, hb, off, len(a), len(b)))
        lo = max(0, off - 40)
        print("  A…%r" % a[lo:off + 80])
        print("  B…%r" % b[lo:off + 80])
    print("\n%d same / %d diff / %d total" % (same, diff, len(SCENES)))
    return 0 if diff == 0 else 1


def main(argv):
    if "--compare" in argv:
        i = argv.index("--compare")
        return compare(argv[i + 1], argv[i + 2])
    if "--out" in argv:
        i = argv.index("--out")
        export(argv[i + 1])
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
