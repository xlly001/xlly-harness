# -*- coding: utf-8 -*-
"""P4 渲染接线守卫：markdown_it + pygments 库路径 / 无库回退路径，内容都不许丢。

运行（两条模式都必须通过）：
    python tests/render_markdown_test.py
    XLLY_NO_OPTIONAL=1 python tests/render_markdown_test.py

断言口径（两种模式同一套）：
  1. 代码块内容逐字保留（去 ANSI、去行号栏后仍能找到原代码行）；
  2. 列表项文字、粗体文字、表格每个单元格、标题文字都在；
  3. 任何一行显示宽度 <= 终端列数（行宽 / 预算口径没被破坏）；
  4. 正常模式：走 markdown_it 后端 + pygments 高亮；
     XLLY_NO_OPTIONAL=1：必须回退 BodyStream / 自写正则高亮，且行为不崩。
  5. 流式分块喂（含把一行拆成多个 chunk）与整段喂，纯文本内容一致（不重复不丢）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import optional_deps as od  # noqa: E402
from xlly_harness.cli import body_render as BR  # noqa: E402
from xlly_harness.cli import code_block as CB  # noqa: E402
from xlly_harness.cli import code_hl as CH  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


COLS = 96

SAMPLE = "\n".join([
    "# 渲染标题",
    "",
    "这是**粗体文字**和 `行内代码`，以及一个[链接](https://example.com)。",
    "",
    "- 列表第一项",
    "- 列表第二项",
    "  1. 嵌套有序一",
    "",
    "```python",
    "def add(a, b):",
    "    return a + b",
    "```",
    "",
    "| 名字 | 数量 |",
    "| --- | --- |",
    "| 苹果 | 3 |",
    "| 香蕉 | 5 |",
    "",
    "> 引用一句话。",
    "",
]) + "\n"


def _render(stream):
    rows = list(stream.feed(SAMPLE))
    rows.extend(stream.flush())
    return rows


def _plain(rows):
    return "\n".join(U.plain(r) for r in rows)


def _content_ok(rows, tag):
    """关键元素不许被渲染吞掉；行宽不许超终端列数。"""
    text = _plain(rows)
    # 标题 / 粗体 / 行内代码 / 链接文字
    check("%s: 标题文字在" % tag, "渲染标题" in text, text[:300])
    check("%s: 粗体文字在（标记可丢，文字不可丢）" % tag, "粗体文字" in text)
    check("%s: 行内代码文字在" % tag, "行内代码" in text)
    check("%s: 链接文字在" % tag, "链接" in text)
    # 列表
    check("%s: 列表项在" % tag,
          "列表第一项" in text and "列表第二项" in text)
    check("%s: 嵌套有序列表项在" % tag, "嵌套有序一" in text)
    # 代码块：内容逐字保留（去 ANSI / 去行号栏）
    code_lines = [CB.gutterless(r) for r in rows]
    check("%s: 代码块 def 行逐字保留" % tag,
          any(x.strip() == "def add(a, b):" for x in code_lines),
          [x for x in code_lines if "add" in x][:3])
    check("%s: 代码块 return 行逐字保留" % tag,
          any(x.strip() == "return a + b" for x in code_lines))
    # 表格
    for cell in ("名字", "数量", "苹果", "香蕉", "3", "5"):
        check("%s: 表格单元格 %r 在" % (tag, cell), cell in text, text[:400])
    # 引用
    check("%s: 引用文字在" % tag, "引用一句话" in text)
    # 行宽硬约束
    over = [(i, U.dw(r), r) for i, r in enumerate(rows) if U.dw(r) > COLS]
    check("%s: 所有行显示宽度 <= %d" % (tag, COLS), not over,
          over[:3])


print("=== A) 可选库可用性（由 XLLY_NO_OPTIONAL 决定模式）===")
lib_md = od.available("markdown_it")
lib_pyg = od.available("pygments")
print("  markdown_it=%s pygments=%s  (XLLY_NO_OPTIONAL=%r)"
      % (lib_md, lib_pyg, os.environ.get(od.ENV_DISABLE, "")))
check("可用性与后端探测一致",
      lib_md == BR.markdown_engine_available(),
      "available=%s engine=%s" % (lib_md, BR.markdown_engine_available()))
check("pygments 探测一致", lib_pyg == CH.pygments_available())

print("\n=== B) 老实现（BodyStream，逐行自写解析）内容不丢 ===")
legacy = _render(BR.BodyStream(cols=COLS))
_content_ok(legacy, "legacy")

print("\n=== C) 生产工厂 make_body_stream 的自动选择 ===")
stream = BR.make_body_stream(cols=COLS)
if lib_md:
    check("有库时走 MarkdownBodyStream",
          isinstance(stream, BR.MarkdownBodyStream), type(stream).__name__)
else:
    check("无库时回退 BodyStream（不是库后端）",
          isinstance(stream, BR.BodyStream)
          and not isinstance(stream, BR.MarkdownBodyStream),
          type(stream).__name__)
CLI_LEGACY = os.environ.get("XLLY_CLI_MD_ENGINE", "").strip().lower()
if CLI_LEGACY not in ("legacy", "0", "off"):
    auto = _render(stream)
    _content_ok(auto, "auto")

print("\n=== D) 强制回退开关 XLLY_CLI_MD_ENGINE=legacy ===")
_old = os.environ.get("XLLY_CLI_MD_ENGINE")
try:
    os.environ["XLLY_CLI_MD_ENGINE"] = "legacy"
    forced = BR.make_body_stream(cols=COLS)
    check("开关生效：强制得到 BodyStream",
          isinstance(forced, BR.BodyStream)
          and not isinstance(forced, BR.MarkdownBodyStream),
          type(forced).__name__)
    _content_ok(_render(forced), "forced-legacy")
finally:
    if _old is None:
        os.environ.pop("XLLY_CLI_MD_ENGINE", None)
    else:
        os.environ["XLLY_CLI_MD_ENGINE"] = _old

print("\n=== E) 代码块高亮：库路径 / 回退路径内容都逐字保留 ===")
_CODE = "def add(a, b):\n    return a + b  # 求和"
code_rows = CB.render(_CODE.split("\n"), lang="python", cols=COLS)
stripped = [CB.gutterless(r) for r in code_rows]
check("code_block.render 两行代码都在",
      [x.strip() for x in stripped if x.strip()][1:3]
      == ["def add(a, b):", "return a + b  # 求和"],
      stripped)
whole = CH.highlight(_CODE, "python", "bright")
check("highlight 文本逐字保留",
      U.plain(whole) == _CODE, U.plain(whole))
check("highlight 行数不变", len(whole.split("\n")) == 2)
if lib_pyg:
    check("有 pygments 时 highlight 走库（含 ANSI 转义）",
          "\x1b[" in whole or not U.enabled())
    check("pygments_highlight 直接可用",
          CH.pygments_highlight(_CODE, "python", "bright") is not None)
else:
    check("无 pygments 时回退自写高亮（不抛异常）",
          isinstance(whole, str) and bool(whole))
    check("pygments_highlight 返回 None（调用方回退）",
          CH.pygments_highlight(_CODE, "python", "bright") is None)

print("\n=== F) 流式分块：拆行喂 vs 整段喂，内容一致 ===")


def _chunked(stream, n=7):
    rows = []
    for i in range(0, len(SAMPLE), n):
        rows.extend(stream.feed(SAMPLE[i:i + n]))
    rows.extend(stream.flush())
    return rows


whole_rows = _render(BR.make_body_stream(cols=COLS))
chunk_rows = _chunked(BR.make_body_stream(cols=COLS))
a = _plain(whole_rows).strip()
b = _plain(chunk_rows).strip()
check("分块喂不丢内容（chunk 版包含全部关键字）",
      all(k in b for k in ("渲染标题", "粗体文字", "列表第一项", "def add(a, b):",
                           "苹果", "引用一句话")))
check("分块喂不重复（逐行可见文本一致）", a == b,
      "whole=%r chunked=%r" % (a[:200], b[:200]))

print("\n=== G) 异常回退：解析器崩了也走逐行老实现 ===")
class _Boom(object):
    def parse(self, _src):
        raise RuntimeError("boom")


_old_engine = BR._MD_ENGINE
try:
    BR._MD_ENGINE = _Boom()
    rows = _render(BR.MarkdownBodyStream(cols=COLS))
    _content_ok(rows, "boom-fallback")
finally:
    BR._MD_ENGINE = _old_engine

print()
if FAILS:
    print("失败 %d 项：%s" % (len(FAILS), FAILS))
    sys.exit(1)
print("render_markdown_test 通过（mode=%s）"
      % ("no_optional" if os.environ.get(od.ENV_DISABLE) else "normal"))
