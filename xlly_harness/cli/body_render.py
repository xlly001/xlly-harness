# -*- coding: utf-8 -*-
"""正文渲染：流式 Markdown -> 彩色终端行（CLI 输出规范 v1 §5.2）。

调用方（cli.turn_render / cli.fcli）只做一件事::

    body = make_body_stream(cols=term_cols)
    for row in body.feed(chunk):
        print(row)
    ...
    for row in body.flush():
        print(row)

返回的每一行都是**可直接上屏的完整行**（含正文左轨道与 ANSI）。这样：
  · 颜色、折行、行号全部收敛在本模块，前端不再各画一套；
  · 流式边界（一行被拆进两个 chunk）由内部缓冲处理，不会断色/重复；
  · 关闭颜色时（NO_COLOR / 管道）自动退化为带字形的纯文本。

覆盖的块级元素：标题 `#`~`######`、无序/有序列表、引用 `>`、分隔线、
围栏代码块（交给 code_block 渲染行号栏）、管道表格、普通段落。
行内元素：`**粗**`、`*斜*`、`` `代码` ``、`[文本](url)`、裸 URL、`~~删除~~`。

设计约束（规范 §2）：
1. 字符保真：Markdown 标记会被「显示层替换」为颜色/符号，但文字内容
   一字不改；代码块内部字符逐字保留（只加行号栏与颜色）。
2. 颜色 + 字形双编码：无色终端仍能靠 rail/▸/•/┆ 认出结构。
3. 宽度单一事实源：一律走 cli.widths（CJK 双宽、ANSI 不计列）。

[2026-11-09 结构] 实现按职责下沉到 ``cli/render/`` 子包（inline / wrap /
blocks / tables / stream / md_stream），本模块只保留**对外入口与再导出**：
``from xlly_harness.cli.body_render import X`` 对所有既有调用方保持可用，
渲染产出逐字节不变。``_MD_ENGINE`` 与 ``_md_engine`` 因被测试直接猴补丁，
仍定义在本模块（库后端在调用时惰性取用）。
"""
from __future__ import annotations

import os

# ── 再导出：既有调用方/测试依赖的全部名字（含私有名）──────────────
from .render.blocks import (          # noqa: F401
    _HEAD_RE,
    _HR_RE,
    _OL_RE,
    _QUOTE_RE,
    _SEP_CELL_RE,
    _UL_RE,
    _env_flag,
    _is_block_start,
    _is_table_candidate,
    _is_table_line,
    _is_table_row,
    _pipe_split,
    _sanitize,
    _split_cells,
    _is_sep_row,
)
from .render.inline import (          # noqa: F401
    _INLINE_RE,
    _URL_TAIL,
    _merge,
    _plain_spans,
    inline_spans,
    render_spans,
)
from .render.md_stream import (       # noqa: F401
    MarkdownBodyStream,
    _find_close,
)
from .render.stream import BodyStream  # noqa: F401
from .render.tables import (          # noqa: F401
    _TABLE_MIN_COL,
    _cell_align,
    _cell_rows,
    _kv_table,
    _parse_table,
    _table_confirmed,
    render_table,
)
from .render.wrap import wrap_spans    # noqa: F401


def render_text(text, cols=80, **kw):
    """一次性把整段正文渲染成显示行（单测/演示/回放用）。"""
    body = BodyStream(cols=cols, **kw)
    out = body.feed(text if text is not None else "")
    out.extend(body.flush())
    return out


# ═══════════════════════════════════════════════════════
# 可选库后端：markdown_it 解析 + 统一显示
# ═══════════════════════════════════════════════════════
# 设计约束（与 P4 改造一致）：
#   · 第三方库只在函数体内 import，统一经 xlly_harness/optional_deps.py 判断；
#   · 库路径的产出仍是**同样的纯文本行序列**（feed/flush 契约不变）；
#   · 块级结构给库，显示（轨道/折行/角色色/行号栏）复用同一套实现；
#   · 库缺失或解析异常 -> 逐行回退 BodyStream 老实现，绝不吞内容。
_MD_ENGINE = None          # None=未探测；False=不可用；否则=已配置的解析器


def _md_engine():
    """markdown_it 解析器（CommonMark + 表格 + 删除线），不可用返回 None。"""
    global _MD_ENGINE
    if _MD_ENGINE is not None:
        return _MD_ENGINE or None
    mod = None
    # 统一经 optional_deps 判断：XLLY_NO_OPTIONAL=1 时必须判定「不可用」。
    try:
        from ..optional_deps import available as _avail
    except Exception:                             # pragma: no cover - 包外运行
        _avail = None
    if _avail is not None:
        ok = False
        try:
            ok = bool(_avail("markdown_it"))
        except Exception:                         # pragma: no cover - 防御
            ok = False
        if not ok:
            _MD_ENGINE = False
            return None
        try:
            import markdown_it
            mod = markdown_it
        except Exception:                         # pragma: no cover - 防御
            mod = None
    else:                                         # 脚本 / 单文件拷贝场景
        try:
            import markdown_it
            mod = markdown_it
        except Exception:
            mod = None
    parser = None
    if mod is not None:
        try:
            parser = (mod.MarkdownIt("commonmark")
                      .enable("table")
                      .enable("strikethrough"))
        except Exception:                         # pragma: no cover - 防御
            parser = None
    _MD_ENGINE = parser if parser is not None else False
    return parser


def markdown_engine_available():
    """markdown_it 后端此刻是否可用（doctor / 测试用）。"""
    return _md_engine() is not None


def make_body_stream(cols=80, **kw):
    """正文流工厂：markdown_it 可用时走库后端，否则回退 BodyStream 老实现。

    环境变量 ``XLLY_CLI_MD_ENGINE=legacy`` 可强制走老实现（排障/逐字比对）。
    """
    engine = str(os.environ.get("XLLY_CLI_MD_ENGINE", "")).strip().lower()
    if engine not in ("legacy", "body", "off", "0", "false", "no"):
        if markdown_engine_available():
            try:
                return MarkdownBodyStream(cols=cols, **kw)
            except Exception:                     # pragma: no cover - 防御
                pass
    return BodyStream(cols=cols, **kw)
