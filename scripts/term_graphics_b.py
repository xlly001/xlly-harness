# -*- coding: utf-8 -*-
"""路线 B（真图形协议）的可复现实验/样张脚本。

用途：

- ``--explain``：打印探测结果与降级链判断（用户能知道为什么没出图）；
- ``--emit <proto>``：把某一协议的原始转义序列写到 stdout（真机验证用）；
- ``--samples <dir>``：生成 A/B 样张（三协议原始序列 + 可读转义 + 盲文对照 + PNG）。

示例::

    python scripts/term_graphics_b.py --explain
    python scripts/term_graphics_b.py --emit kitty
    python scripts/term_graphics_b.py --samples e:\\xlly-portable\\2026-11-09\\terminal-graphics-b\\outputs

样张是**构造帧**（确定性数据），不依赖当前终端；同一份代码两次运行逐字节相同。
本脚本不修改任何 TUI 文件、不写全局状态、不联网。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from typing import Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import tui_table_gfx                      # noqa: E402
from xlly_harness.render.graphics import bridge, chain, raster  # noqa: E402
from xlly_harness.render.graphics.settings import MODE_AUTO     # noqa: E402

BLOCK = {
    "headers": ["月份", "营收(万元)", "同比"],
    "rows": [
        ["1月", "120.00", "12.5%"],
        ["2月", "168.00", "18.2%"],
        ["3月", "143.00", "-4.1%"],
        ["4月", "201.00", "22.0%"],
        ["5月", "188.00", "6.4%"],
        ["6月", "233.00", "15.9%"],
    ],
    "aligns": [None, "right", "right"],
    "title": "上半年的营收",
    "note": "",
    "footer": "",
}

COLS = 72
PROTOCOLS = ("kitty", "iterm2", "sixel")


def forced_env(proto: str) -> Dict[str, str]:
    """构造「该终端可用」的环境；只用于样张与自检，不读取真实终端。"""
    base = {"COLORTERM": "truecolor"}
    if proto == "kitty":
        return dict(base, TERM="xterm-kitty", KITTY_WINDOW_ID="1")
    if proto == "iterm2":
        return dict(base, TERM_PROGRAM="iTerm.app", TERM="xterm-256color")
    if proto == "sixel":
        return dict(base, TERM="xterm-sixel")
    return base


def visible(text: str) -> str:
    """把控制字符写成可读形式：ESC → ``\\x1b``、BEL → ``\\x07``。"""
    out: List[str] = []
    for char in text:
        code = ord(char)
        if char == "\\":
            out.append("\\\\")
        elif code == 0x1B:
            out.append("\\x1b")
        elif code == 0x07:
            out.append("\\x07")
        elif code < 0x20 or code == 0x7F:
            out.append("\\x%02x" % code)
        else:
            out.append(char)
    return "".join(out)


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _write_bytes(path: str, data: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(data)


def build_sample(proto: str) -> Tuple[Optional[str], Optional[raster.Bitmap]]:
    """返回 (原始序列, 位图)；编码失败返回 (None, 位图)。"""
    bitmap = tui_table_gfx.table_bitmap(BLOCK, COLS)
    if bitmap is None:
        return None, None
    result = chain.render_image(bitmap, MODE_AUTO, forced_env(proto))
    if result is None:
        return None, bitmap
    return result.payload, bitmap


def emit(proto: str) -> int:
    if proto == "braille":
        lines = bridge.table_chart_lines(BLOCK, COLS, mode="braille", use_color=False)
        _stdout("\n".join(lines or []) + "\n")
        return 0
    payload, _bitmap = build_sample(proto)
    if payload is None:
        sys.stderr.write("\n".join(chain.explain(MODE_AUTO, forced_env(proto))) + "\n")
        return 2
    _stdout(payload)
    return 0


def _stdout(text: str) -> None:
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:                                    # 被 StringIO 重定向时（测试/嵌入）
        sys.stdout.write(text)
        sys.stdout.flush()


def explain() -> int:
    for proto in PROTOCOLS:
        sys.stdout.write("[%s]\n" % proto)
        sys.stdout.write("\n".join(chain.explain(MODE_AUTO, forced_env(proto))) + "\n\n")
    sys.stdout.write("[off]\n")
    sys.stdout.write("\n".join(chain.explain("off", {})) + "\n")
    return 0


def samples(target: str) -> int:
    os.makedirs(target, exist_ok=True)
    bitmap = tui_table_gfx.table_bitmap(BLOCK, COLS)
    if bitmap is None:
        sys.stderr.write("无法构造样张位图\n")
        return 2
    records: List[Tuple[str, int, str]] = []

    def record(name: str, path: str) -> None:
        records.append((name, os.path.getsize(path), sha256_file(path)))

    png_path = os.path.join(target, "b-frame.png")
    _write_bytes(png_path, bitmap.to_png())
    record("b-frame.png", png_path)

    for proto in PROTOCOLS:
        payload, _ = build_sample(proto)
        if payload is None:
            sys.stderr.write("协议编码失败：%s\n" % proto)
            return 2
        seq_path = os.path.join(target, "b-%s.seq.txt" % proto)
        _write_text(seq_path, payload)
        record("b-%s.seq.txt" % proto, seq_path)
        raw = payload.encode("utf-8")
        esc_path = os.path.join(target, "b-%s.escaped.txt" % proto)
        _write_text(esc_path, visible(payload) + "\n")
        record("b-%s.escaped.txt" % proto, esc_path)
        hex_path = os.path.join(target, "b-%s.head.hex.txt" % proto)
        head = raw[:64]
        _write_text(hex_path, " ".join("%02x" % byte for byte in head) + "\n")
        record("b-%s.head.hex.txt" % proto, hex_path)

    braille_path = os.path.join(target, "b-braille.txt")
    braille = bridge.table_chart_lines(BLOCK, COLS, mode="braille", use_color=False)
    _write_text(braille_path, "\n".join(braille or []) + "\n")
    record("b-braille.txt", braille_path)

    explain_path = os.path.join(target, "b-explain.txt")
    lines: List[str] = []
    for proto in PROTOCOLS:
        lines.append("[%s]" % proto)
        lines.extend(chain.explain(MODE_AUTO, forced_env(proto)))
        lines.append("")
    lines.append("[off]")
    lines.extend(chain.explain("off", {}))
    _write_text(explain_path, "\n".join(lines) + "\n")
    record("b-explain.txt", explain_path)

    manifest = os.path.join(target, "b-MANIFEST.md")
    _write_text(manifest, _manifest_text(records, bitmap.width, bitmap.height))
    record("b-MANIFEST.md", manifest)
    sys.stdout.write("samples written to %s (%d files)\n" % (target, len(records)))
    return 0


def _manifest_text(records: List[Tuple[str, int, str]], width: int, height: int) -> str:
    lines = [
        "# 终端图形化 B 路线样张（构造帧，确定性）",
        "",
        "- 生成日期：2026-11-09",
        "- 数据：6 个月营收（固定种子，无随机、无时间戳）",
        "- 位图尺寸：%dx%d 像素（每字符格 8x16）" % (width, height),
        "- 编码器：`xlly_harness/render/graphics/{raster,kitty,iterm,sixel}.py`",
        "- 选择链：`xlly_harness/render/graphics/chain.py`",
        "",
        "## 复现命令",
        "",
        "```powershell",
        "cd e:\\xlly-portable\\xlly-harness",
        "$env:PYTHONPATH='e:\\xlly-portable\\xlly-harness'",
        "$env:XLLY_DATA='e:\\xlly-portable\\xlly-harness\\runtime\\tmp\\termgfx-b\\data'",
        "python scripts/term_graphics_b.py --samples <本目录>",
        "```",
        "",
        "真机查看（在支持对应协议的终端里）：",
        "",
        "```powershell",
        "python scripts/term_graphics_b.py --emit kitty   # Kitty / Ghostty",
        "python scripts/term_graphics_b.py --emit iterm2  # iTerm2",
        "python scripts/term_graphics_b.py --emit sixel   # mlterm / WezTerm / xterm -ti vt340",
        "python scripts/term_graphics_b.py --emit braille # A 路线对照（纯文本）",
        "```",
        "",
        "## 文件",
        "",
        "| 文件 | 字节 | SHA256 |",
        "| --- | ---: | --- |",
    ]
    for name, size, digest in records:
        lines.append("| %s | %d | `%s` |" % (name, size, digest))
    lines.extend([
        "",
        "## 验证状态（如实记录）",
        "",
        "- 已做：三个编码器的单元测试、PNG/调色板/六像素带的往返解码验证、降级链判定测试、",
        "  `off` 模式的确定性帧探针（与接入前逐字节相同）。",
        "- 未做：**没有在真实 Kitty / iTerm2 / Sixel 终端上确认渲染效果**。",
        "  本目录只有原始字节序列与构造帧，不代表已经看到画面。",
        "- 已知边界：位图只还原点阵/半块/制表符，文字标签不进入位图；",
        "  TUI 帧内仍显示盲文，原因见 `b-explain.txt` 与 `tui_table_gfx` 模块说明。",
        "",
    ])
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="终端图形化 B 路线：探测/发射/样张")
    parser.add_argument("--explain", action="store_true", help="打印探测与降级链判断")
    parser.add_argument("--emit", choices=PROTOCOLS + ("braille", "auto"),
                        help="把指定协议的原始序列写到 stdout")
    parser.add_argument("--samples", metavar="DIR", help="生成 A/B 样张目录")
    args = parser.parse_args(argv)
    if args.explain:
        return explain()
    if args.emit:
        proto = args.emit
        if proto == "auto":
            decision = chain.decide(MODE_AUTO, os.environ)
            if not decision.is_image:
                sys.stderr.write("\n".join(chain.explain(MODE_AUTO, os.environ)) + "\n")
                return emit("braille")
            proto = decision.backend
        return emit(proto)
    if args.samples:
        return samples(args.samples)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
