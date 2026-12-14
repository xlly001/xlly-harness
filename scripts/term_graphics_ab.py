# -*- coding: utf-8 -*-
"""终端图形化 A/B 样例生成器（随包脚本，按产品入口计）。

同一份 ``data_table`` 数据，分别产出：

- ``ab-off``      —— 现状文字表格（与 ``XLLY_TERM_GRAPHICS=off`` 一致）；
- ``ab-braille``  —— A 路线盲文柱状图 + 原文字表格。

外加一张能力/其他图形画廊（曲线、散点、热力图、SVG 栅格化），供用户
拍板走 A 还是 B。所有产物均为 UTF-8 无 BOM、``\\n`` 换行。

用法::

    python scripts/term_graphics_ab.py
    python scripts/term_graphics_ab.py --out <目录>
"""
import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from xlly_harness.cli import body_render as BR                    # noqa: E402
from xlly_harness.render.graphics import bridge                   # noqa: E402
from xlly_harness.render.graphics.canvas import BRAILLE, ColorMode  # noqa: E402
from xlly_harness.render.graphics.caps import Caps, detect, parse_da1  # noqa: E402
from xlly_harness.render.graphics.charts import (                 # noqa: E402
    bar_chart,
    heatmap_chart,
    line_chart,
    scatter_chart,
)
from xlly_harness.render.graphics.export import (                 # noqa: E402
    ansi_to_html,
    export_frame_html,
    export_frame_svg,
    export_svg_source,
)
from xlly_harness.render.graphics.svg import svg_to_canvas        # noqa: E402
from xlly_harness.tools.dataviz import present                    # noqa: E402

#: A/B 共用数据：与 tests/render/test_bridge.py 的 fixture 同源。
TABLE = {
    "columns": [{"key": "month", "label": "月份"},
                {"key": "revenue", "label": "营收"},
                {"key": "yoy", "label": "同比"}],
    "rows": [{"month": "1月", "revenue": 120, "yoy": 12.5},
             {"month": "2月", "revenue": 168, "yoy": 18.2},
             {"month": "3月", "revenue": 143, "yoy": -4.1},
             {"month": "4月", "revenue": 201, "yoy": 22.0},
             {"month": "5月", "revenue": 188, "yoy": 6.4},
             {"month": "6月", "revenue": 233, "yoy": 15.9}],
    "title": "上半年的营收",
}

SVG_DEMO = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40">'
    '<rect x="2" y="2" width="96" height="36" rx="3" fill="#101820" stroke="#3a7"/>'
    '<path d="M10 30 L30 18 L50 24 L70 10 L90 16" fill="none" stroke="#4fc3f7"/>'
    '<circle cx="30" cy="18" r="3" fill="#ffb300"/>'
    '<ellipse cx="70" cy="12" rx="5" ry="3" fill="#e57373"/>'
    "</svg>"
)


def _table_lines(block):
    headers = [list(block.get("headers") or [])]
    table = (headers if headers[0] else []) + list(block.get("rows") or [])
    body = BR.render_table(table, 96, block.get("aligns") or None)
    return ["   " + line for line in body]


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _gallery():
    """其他图形能力：曲线 / 散点 / 热力图 / SVG。"""
    points = [(0, 2.0), (1, 3.2), (2, 2.6), (3, 4.8), (4, 4.1), (5, 5.6)]
    bars = bar_chart(["A", "B", "C", "D"], [3, 7, 5, 9],
                     width=48, height=9, mode=ColorMode.TRUECOLOR)
    lines = line_chart(points, width=60, height=10, mode=ColorMode.TRUECOLOR)
    dots = scatter_chart([(x, y * 1.1) for x, y in points],
                         width=60, height=10, mode=ColorMode.TRUECOLOR)
    heat = heatmap_chart(
        [[1, 2, 3], [4, 5, 6], [7, 8, 9]],
        row_labels=["R1", "R2", "R3"], col_labels=["C1", "C2", "C3"],
        width=48, height=10, mode=ColorMode.TRUECOLOR)
    svg_canvas = svg_to_canvas(
        SVG_DEMO, 72, 10, backend=BRAILLE, mode=ColorMode.TRUECOLOR)
    return bars, lines, dots, heat, svg_canvas


def main(argv=None):
    parser = argparse.ArgumentParser(description="terminal graphics A/B samples")
    parser.add_argument("--out", default=str(
        ROOT.parent / "2026-11-09" / "terminal-graphics-integration" / "outputs"))
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    block = present(TABLE)
    text = _table_lines(block)
    chart = bridge.table_chart_lines(
        block, 100, mode="braille",
        color_mode=ColorMode.TRUECOLOR, use_color=True) or []

    off_frame = "\n".join(text)
    braille_frame = "\n".join(chart + text)
    _write(out / "ab-off.txt", off_frame + "\n")
    _write(out / "ab-braille.txt", braille_frame + "\n")
    _write(out / "ab-off.html", ansi_to_html(off_frame, title="off / text", lang="zh"))
    _write(out / "ab-braille.html",
           ansi_to_html(braille_frame, title="braille / A", lang="zh"))

    bars, lines, dots, heat, svg_canvas = _gallery()
    export_frame_html(bars.canvas, out / "ab-bar.html", title="bar")
    export_frame_svg(svg_canvas, out / "ab-svg-render.svg", title="svg render")
    export_svg_source(SVG_DEMO, out / "ab-svg-source.svg")

    gallery = "\n".join([
        "[bar]", bars.canvas.to_ansi(),
        "[line]", lines.canvas.to_ansi(),
        "[scatter]", dots.canvas.to_ansi(),
        "[heatmap]", heat.canvas.to_ansi(),
        "[svg->braille]", svg_canvas.to_ansi(),
    ])
    _write(out / "ab-gallery.txt", gallery + "\n")
    _write(out / "ab-gallery.html",
           ansi_to_html(gallery, title="gallery", lang="zh"))

    base: Caps = detect({})
    da1 = parse_da1("\x1b[?62;4c")
    _write(out / "ab-caps.txt", "\n".join([
        "env_term=%s" % (base.term or "-"),
        "env_term_program=%s" % (base.term_program or "-"),
        "env_graphics=%s" % base.graphics_name,
        "env_color=%s" % base.color_depth_name,
        "da1=%s" % ",".join("%s=%s" % (k, da1[k]) for k in sorted(da1)),
        "recommended_backend=braille",
    ]) + "\n")

    artifacts = sorted(p for p in out.glob("ab-*") if p.is_file())
    manifest = ["# A/B 样例清单", ""]
    for path in artifacts:
        manifest.append("- `%s`  sha256=`%s`  bytes=%d"
                        % (path.name, _sha256(path), path.stat().st_size))
    _write(out / "ab-MANIFEST.md", "\n".join(manifest) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
