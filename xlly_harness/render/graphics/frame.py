"""把真协议图形块嵌进「整屏重绘」的 TUI 帧（路线 B → 帧内）。

为什么需要哨兵
--------------
TUI 每帧都走 ``render_frame``：先排版，再经帧出口白名单 ``_strip_foreign_esc``
（只放行 SGR 与成对 OSC8），最后逐行写终端。真协议序列（Kitty APC、iTerm2
OSC 1337、Sixel DCS）如果直接放进帧里，会在出口被整段删掉；就算不删，按字符
逐个裁剪也会把序列拦腰切断，终端把后半截当文字打印。

因此布局阶段只放一个**合法的零宽 SGR 哨兵**：

    ESC [ 91 ; <payload 的 CRC32> m

它满足三个条件：① ``ui_spec`` 的解析器判为零宽；② 帧出口白名单原样放行；
③ 不会改变任何颜色（91 无定义）。帧的全部裁剪/补齐/OSC8 配平结束后，
``expand()`` 再把哨兵换成真正的协议序列 —— 此时布局已经无关，图形不再
参与列宽、换行、命中矩形与复制文本。

帧内可表达的协议（诚实边界）
----------------------------
* **Kitty**：图形在独立图层，``C=1`` 不移动光标，``c``/``r`` 明确占用的
  字符格；整屏重绘写文字不会擦掉它，帧模型可表达（唯一可用后端）。
* **iTerm2 inline image**：``inline=1`` 会把图像插进文本流并推进/回流光标，
  在固定帧里无法保证行号与光标一致 —— 帧内**不采用**，降级盲文。
* **Sixel**：像素直接写进字符格，下一次整屏重绘会用空格/文字覆盖它；
  且没有「占用 N 行」的协议语义 —— 帧内**不采用**，降级盲文。
"""

from __future__ import annotations

import math
import zlib
from typing import Optional

#: 帧内只用这一种后端（见模块说明）。
FRAME_SAFE_BACKENDS = ("kitty",)

#: 哨兵前缀/后缀：合法 SGR，参数 91 无定义，不影响配色。
MARKER_PREFIX = "\x1b[91;"
MARKER_SUFFIX = "m"

#: 缓存上限：同一张图（CRC 相同）跨帧复用；超过上限按插入顺序淘汰。
SLOT_LIMIT = 256

_SLOTS: "dict[int, str]" = {}


def _crc(payload: str) -> int:
    return zlib.crc32(payload.encode("utf-8", "surrogatepass")) & 0x7FFFFFFF


def marker(payload: str) -> str:
    """登记协议序列并返回零宽哨兵（同一 payload 得到同一哨兵）。"""
    key = _crc(payload)
    if key not in _SLOTS and len(_SLOTS) >= SLOT_LIMIT:
        _SLOTS.pop(next(iter(_SLOTS)), None)
    _SLOTS[key] = payload
    return MARKER_PREFIX + str(key) + MARKER_SUFFIX


def has_marker(line: str) -> bool:
    return bool(line) and MARKER_PREFIX in line


def expand(line: str) -> str:
    """把一行里的所有哨兵换成真实协议序列；无哨兵时原样返回。"""
    if not has_marker(line):
        return line
    out = []
    i, n = 0, len(line)
    while i < n:
        j = line.find(MARKER_PREFIX, i)
        if j < 0:
            out.append(line[i:])
            break
        out.append(line[i:j])
        k = j + len(MARKER_PREFIX)
        while k < n and line[k].isdigit():
            k += 1
        if k < n and line[k] == MARKER_SUFFIX and k > j + len(MARKER_PREFIX):
            payload = _SLOTS.get(int(line[j + len(MARKER_PREFIX):k]))
            if payload is not None:
                out.append(payload)
                i = k + 1
                continue
        # 不是完整哨兵（或槽位已被淘汰）：保留原文，避免吞掉用户文本
        out.append(line[j])
        i = j + 1
    return "".join(out)


def frame_height(bitmap_height: int, cell_h: int = 16) -> int:
    """位图像素高度 → 帧内占用的文本行数（向上取整，至少 1 行）。"""
    if cell_h <= 0:
        raise ValueError(f"单元格高度必须为正：{cell_h}")
    return max(1, int(math.ceil(int(bitmap_height) / float(cell_h))))


def cell_cols(bitmap_width: int, cell_w: int = 8) -> int:
    """位图像素宽度 → 显示占用的文本列数（向上取整，至少 1 列）。"""
    if cell_w <= 0:
        raise ValueError(f"单元格宽度必须为正：{cell_w}")
    return max(1, int(math.ceil(int(bitmap_width) / float(cell_w))))


def image_lines(
    payload: str,
    cols: int,
    rows: int,
    *,
    indent: str = "   ",
) -> list[str]:
    """协议序列 → 帧行：第 1 行放哨兵，其余 ``rows-1`` 行留空占位。

    ``cols`` / ``rows`` 只用于诊断与断言，帧行本身是零宽 + 空白；真正的
    占用尺寸由编码器写进协议参数（Kitty 的 ``c=`` / ``r=``），终端按字符格
    缩放，因此「假设的 8×16 单元」与真实终端字体不一致也不会撑坏布局。
    """
    rows = max(1, int(rows))
    lines = [str(indent) + marker(str(payload))]
    lines.extend([""] * (rows - 1))
    return lines


def unsafe_reason(backend: str) -> Optional[str]:
    """帧内不可表达的后端 → 原因（帧外路径仍可使用）；可表达返回 ``None``。"""
    if backend in FRAME_SAFE_BACKENDS:
        return None
    if backend == "iterm2":
        return "inline image 会推进/回流光标，固定帧无法保证行号一致"
    if backend == "sixel":
        return "像素写入字符格，下次整屏重绘会被覆盖，且无占用行数语义"
    return "未知后端"
