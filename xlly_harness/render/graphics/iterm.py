"""iTerm2 inline image 编码（纯标准库）。

格式（iTerm2 文档 ``OSC 1337 ; File = ... : <base64> BEL``）：

- ``inline=1`` 让图片内嵌在光标处，而不是下载成文件；
- ``size`` 是**原始文件字节数**（不是 base64 长度），终端用它判断传输是否完整；
- ``name`` 必须是 base64（文件名本身也要编码）；
- ``width`` / ``height`` 用单元格数（不带单位），``preserveAspectRatio=1``
  让终端按比例缩放；
- 结尾用 ``BEL``（``\\x07``）；iTerm2 也接受 ``ST``，这里固定用 BEL，
  保证输出确定性。

载荷不支持分块，因此一条序列可能很长；调用方需要一次性写出，不能按行裁剪。
"""

from __future__ import annotations

import base64
from typing import Optional

from . import frame
from .raster import Bitmap

OSC_START = "\x1b]1337;File="
OSC_END = "\x07"
DEFAULT_NAME = "xlly-termgfx.png"


def cell_size(bitmap: Bitmap, cell_w: int = 8, cell_h: int = 16) -> tuple[int, int]:
    """位图按单元格尺寸换算显示占用的列/行（[R136.67] 与帧内折算共用一套公式）。"""
    return (frame.cell_cols(bitmap.width, cell_w),
            frame.frame_height(bitmap.height, cell_h))


def encode(
    bitmap: Bitmap,
    *,
    name: str = DEFAULT_NAME,
    cell_w: int = 8,
    cell_h: int = 16,
    columns: Optional[int] = None,
    rows: Optional[int] = None,
    preserve_aspect_ratio: bool = True,
) -> str:
    """把位图编码成一条 iTerm2 inline image 序列。"""
    png = bitmap.to_png()
    payload = base64.b64encode(png).decode("ascii")
    encoded_name = base64.b64encode((name or DEFAULT_NAME).encode("utf-8")).decode("ascii")
    cols, line_rows = cell_size(bitmap, cell_w, cell_h)
    cols = cols if columns is None else max(1, int(columns))
    line_rows = line_rows if rows is None else max(1, int(rows))
    params = [
        "inline=1",
        f"size={len(png)}",
        f"name={encoded_name}",
        f"width={cols}",
        f"height={line_rows}",
        f"preserveAspectRatio={1 if preserve_aspect_ratio else 0}",
    ]
    return f"{OSC_START}{';'.join(params)}:{payload}{OSC_END}"
