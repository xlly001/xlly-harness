"""Kitty graphics protocol 编码（纯标准库）。

协议要点（与 kitty 官方 graphics protocol 一致）：

- 传输用 APC 序列：``ESC _ G <key=value,...> ; <base64 数据> ESC \\``；
- 载荷按块发送，单块 base64 不超过 4096 字节；除最后一块外都带 ``m=1``，
  最后一块带 ``m=0``（只有一块时可省略 ``m``）；
- 首块携带全部参数：``a=T``（传输并显示）、``f=100``（PNG）、``t=d``（直接传输）、
  ``i=<image id>``、``c``/``r``（显示占用的列/行）、``C=1``（不移动光标）；
- 图像 ID 由 PNG 内容 CRC32 派生，同一张图两次编码完全相同（可复现）。

本模块只产出字符串，不写 stdout；调用方决定何时把序列交给终端。
"""

from __future__ import annotations

import base64
import zlib
from typing import Optional

from . import frame
from .raster import Bitmap

#: 单块 base64 上限（kitty 文档规定 4096）。
CHUNK_SIZE = 4096

#: APC 起始/结束。
APC_START = "\x1b_G"
APC_END = "\x1b\\"


def image_id(bitmap: Bitmap) -> int:
    """由位图 PNG 内容派生稳定 ID（去掉 0 与符号位）。"""
    crc = zlib.crc32(bitmap.to_png()) & 0x7FFFFFFF
    return crc if crc else 1


def cell_size(bitmap: Bitmap, cell_w: int = 8, cell_h: int = 16) -> tuple[int, int]:
    """位图按单元格尺寸换算显示占用的列/行（[R136.67] 与帧内折算共用一套公式）。"""
    return (frame.cell_cols(bitmap.width, cell_w),
            frame.frame_height(bitmap.height, cell_h))


def encode(
    bitmap: Bitmap,
    *,
    img_id: Optional[int] = None,
    cell_w: int = 8,
    cell_h: int = 16,
    columns: Optional[int] = None,
    rows: Optional[int] = None,
    quiet: int = 2,
    chunk_size: int = CHUNK_SIZE,
) -> str:
    """把位图编码成完整的 Kitty 图形序列（可含多块）。

    ``quiet=2`` 让终端不再回传响应，避免污染 TUI 的输入流；诊断时可调 0。
    """
    if chunk_size <= 0:
        raise ValueError(f"分块大小必须为正：{chunk_size}")
    png = bitmap.to_png()
    payload = base64.b64encode(png).decode("ascii")
    cols, line_rows = cell_size(bitmap, cell_w, cell_h)
    cols = cols if columns is None else max(1, int(columns))
    line_rows = line_rows if rows is None else max(1, int(rows))
    ident = image_id(bitmap) if img_id is None else int(img_id)

    chunks = _split(payload, chunk_size)
    pieces: list[str] = []
    for index, chunk in enumerate(chunks):
        if index == 0:
            params = (
                f"a=T,f=100,t=d,i={ident},q={int(quiet)},"
                f"c={cols},r={line_rows},C=1"
            )
            if len(chunks) > 1:
                params += ",m=1"
            pieces.append(f"{APC_START}{params};{chunk}{APC_END}")
        else:
            more = 1 if index < len(chunks) - 1 else 0
            pieces.append(f"{APC_START}m={more};{chunk}{APC_END}")
    return "".join(pieces)


def _split(text: str, size: int) -> list[str]:
    return [text[start:start + size] for start in range(0, len(text), size)] or [""]


def decode_payload(sequence: str) -> bytes:
    """把本模块产出的序列还原成 PNG 字节（自检/测试用，不参与渲染）。"""
    import re

    pattern = re.compile(r"\x1b_G[^;]*;([A-Za-z0-9+/=]*)\x1b\\")
    joined = "".join(match.group(1) for match in pattern.finditer(sequence))
    return base64.b64decode(joined)
