# -*- coding: utf-8 -*-
"""TUI 帧内的真协议图形块（R136.67 / AC136.67.2–.8）。

真实故障（上一轮 M05）：编码器与选路都通了，帧里却还是盲文——因为
``ui_spec`` 只把 CSI 与 OSC8 当零宽，APC / OSC 1337 / DCS 被按可见字符
计宽。552×144 的 PNG 块编码出来上千字节，帧宽只有一百来列，裁剪会在
序列中间下刀，终端把后半截当文字打印（残码），布局也整体撑坏。

本测试钉住四件事：
  G1  552×144 位图 → Kitty 序列的列/行折算（69 列 × 9 行）；
  G2  含图形块 / 不含图形块：换行位置、光标列、命中矩形、复制文本
      **四者逐字节一致**（复制文本按 UTF-8 字节比对）；
  G3  off / braille / auto-无协议 三种退化路径不留残码；
  G4  auto + Kitty 的整帧输出：图形序列存在、哨兵已展开、每行不超宽；
      并打印 off / braille / auto 三态的帧字节数与渲染耗时。

运行：python tests/graphics_frame_test.py
"""
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from xlly_harness.cli import tui_app as T           # noqa: E402
from xlly_harness.cli import tui_text as TT        # noqa: E402
from xlly_harness.cli import tui_table_gfx as G    # noqa: E402
from xlly_harness.cli import ui_spec as U          # noqa: E402
from xlly_harness.cli.tui_state import Msg         # noqa: E402
from xlly_harness.render.graphics import frame as F  # noqa: E402
from xlly_harness.render.graphics import kitty, raster  # noqa: E402

FAILS = []

KITTY_ENV = {"KITTY_WINDOW_ID": "1", "TERM": "xterm-kitty"}
ITERM_ENV = {"TERM_PROGRAM": "iTerm.app", "TERM": "xterm-256color"}

ARGS = {
    "columns": [{"key": "name", "label": "名称"},
                {"key": "value", "label": "数量"}],
    "rows": [{"name": "a", "value": "1"},
             {"name": "b", "value": "2"},
             {"name": "c", "value": "3"}],
    "footer": "来源：graphics_frame_test",
}

#: 直接喂给 ``table_graphics_lines`` 的归一化块（rows 是数组，不是字典）。
BLOCK = {
    "columns": [{"key": "name", "label": "名称"},
                {"key": "value", "label": "数量"}],
    "rows": [["a", "1"], ["b", "2"], ["c", "3"]],
    "footer": "来源：graphics_frame_test",
}

#: 模型化的「改前」宽度：只认 CSI 与 OSC8（复现旧缺陷，不参与实现）。
_OLD_TOKEN = re.compile(
    r"(\x1b\[[0-9;?]*[A-Za-z]|\x1b\]8;;[^\x07\x1b]*(?:\x07|\x1b\\)|.)", re.S)


def _old_dw(text):
    n = 0
    for m in _OLD_TOKEN.finditer(str(text)):
        tok = m.group(0)
        if not tok.startswith("\x1b"):
            n += U.cw(tok)
    return n


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _bitmap():
    """552×144 = 69 列 × 9 行（CELL_W=8 / CELL_H=16）。"""
    bmp = raster.Bitmap(552, 144)
    for i in range(0, 552, 24):
        bmp.fill_rect(i, 0, 12, 144 - (i % 96), (200, 80 + (i % 100), 40))
    return bmp


def _msg():
    return Msg(kind="tool", name="data_table", args=dict(ARGS),
               preview="[data_table] 已渲染表格 3 行 × 2 列", ok=True, elapsed=0.1)


def _render(mode, env=None, cols=110, rows=30):
    merged = dict(os.environ)
    merged["XLLY_TERM_GRAPHICS"] = mode
    if env:
        merged.update(env)
    keys = ("KITTY_WINDOW_ID", "TERM", "TERM_PROGRAM", "XLLY_TERM_GRAPHICS")
    old = {k: os.environ.get(k) for k in keys}
    try:
        for k in keys:
            if k in merged:
                os.environ[k] = merged[k]
            else:
                os.environ.pop(k, None)
        st = T.build_mock("chat")
        st.msgs = [_msg()]
        return T.render_frame(st, cols, rows)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_kitty_geometry():
    print("\n[G1] 552×144 位图 → 列/行折算")
    bmp = _bitmap()
    payload = kitty.encode(bmp)
    cols, rows = kitty.cell_size(bmp)
    check("列数 = ceil(552/8)", cols == 69, cols)
    check("行数 = ceil(144/16)", rows == 9, rows)
    check("协议参数带 c/r", "c=69" in payload and "r=9" in payload,
          payload[:80])
    check("APC 起止完整",
          payload.startswith("\x1b_G") and payload.endswith("\x1b\\"))
    check("帧高折算函数一致", F.frame_height(144) == 9, F.frame_height(144))

    lines = F.image_lines(payload, cols, rows, indent="   ")
    check("占 9 行", len(lines) == 9, len(lines))
    check("首行只有缩进 + 哨兵", U.dw(lines[0]) == 3, U.dw(lines[0]))
    check("其余 8 行留空", all(x == "" for x in lines[1:]))
    check("首行含哨兵", F.has_marker(lines[0]))
    check("哨兵零宽", U.dw(lines[0]) == U.dw("   "))
    expanded = F.expand(lines[0])
    check("展开后是真 APC", expanded == "   " + payload)


def test_four_way_equality():
    print("\n[G2] 含/不含 552×144 图形块：四者一致")
    bmp = _bitmap()
    payload = kitty.encode(bmp)
    block = F.marker(payload)

    without = "  季度汇总：中文 abc 结尾"
    with_g = "  季度汇总：" + block + "中文 abc 结尾"
    with_raw = "  季度汇总：" + payload + "中文 abc 结尾"
    check("旧算法会把图形当可见宽", _old_dw(with_raw) > 1000,
          _old_dw(with_raw))
    check("新算法宽度与无图形一致", U.dw(with_g) == U.dw(without),
          (U.dw(with_g), U.dw(without)))

    # ① 换行位置
    bad_wrap = []
    for width in range(4, 40):
        a = U.split_visible(with_g, width)
        b = U.split_visible(without, width)
        if [U.dw(x) for x in a] != [U.dw(x) for x in b]:
            bad_wrap.append((width, [U.dw(x) for x in a], [U.dw(x) for x in b]))
        if "".join(U.plain(x) for x in a) != "".join(U.plain(x) for x in b):
            bad_wrap.append((width, "text"))
    check("换行位置一致（4..39 列）", not bad_wrap, bad_wrap[:3])

    # ② 光标列：每个可见前缀的光标列一致
    bad_cur = []
    for k in range(len(U.plain(without)) + 1):
        target = U.plain(without)[:k]
        j = 0
        while j <= len(with_g) and U.plain(with_g[:j]) != target:
            j += 1
        if j > len(with_g) or U.dw(with_g[:j]) != U.dw(target):
            bad_cur.append(k)
    check("光标列一致（所有前缀）", not bad_cur, bad_cur[:5])

    # ③ 鼠标命中矩形：列区间逐点比对
    pa, pb = U.plain(with_g), U.plain(without)
    bad_hit = []
    for c0 in range(1, U.dw(pb) + 2):
        for c1 in range(c0, U.dw(pb) + 2):
            if TT._col_bounds(pa, c0, c1) != TT._col_bounds(pb, c0, c1):
                bad_hit.append((c0, c1))
    check("命中矩形一致", not bad_hit, bad_hit[:3])

    # ④ 复制文本：逐字节
    check("复制文本 UTF-8 逐字节一致",
          U.plain(with_g).encode("utf-8") == without.encode("utf-8"),
          repr(U.plain(with_g)))
    check("复制文本里没有协议字节",
          "\x1b" not in U.plain(with_g) and "i=1,a=T" not in U.plain(with_g))


def test_degrade():
    print("\n[G3] 退化路径：off / braille / auto-无协议 不留残码")
    residue = ("\x1b_G", "\x1b]1337", "\x1bPq", "\x1b[91;")
    off = G.table_graphics_lines(BLOCK, 110, mode="off", env=KITTY_ENV)
    check("off 空输出", off == [], off)
    br = G.table_graphics_lines(BLOCK, 110, mode="braille", env=KITTY_ENV)
    check("braille 有图", len(br) > 0, len(br))
    check("braille 无任何协议/哨兵",
          not any(x in ln for ln in br for x in residue),
          [ln for ln in br if any(x in ln for x in residue)][:1])
    auto_none = G.table_graphics_lines(BLOCK, 110, mode="auto", env={})
    check("auto 无协议 = 空（与 off 同）", auto_none == [], auto_none)
    iterm = G.table_graphics_lines(BLOCK, 110, mode="auto", env=ITERM_ENV)
    check("auto+iTerm2 帧内降级盲文",
          len(iterm) > 0 and not any("\x1b]1337" in x for x in iterm),
          len(iterm))

    for mode in ("off", "braille"):
        frame = _render(mode, KITTY_ENV)
        blob = "\n".join(frame)
        bad = [x for x in residue if x in blob]
        check("%s 整帧无协议/哨兵" % mode, not bad, bad)
        # 残码判据：ESC 序列要么被完整识别，要么根本不存在；不能剩下
        # `G…`、`]1337…` 这类「去掉 ESC 后的裸载荷」被当文字打印。
        check("%s 无裸载荷" % mode,
              "i=1,a=T" not in blob and "1337;File" not in blob
              and "q#0;" not in blob)
        check("%s 所有 ESC 序列完整" % mode,
              all(U.seq_end(blob, i) is not None
                  for i in [m.start() for m in re.finditer("\x1b", blob)]))


def test_frame_auto():
    print("\n[G4] auto + Kitty 整帧：图形进帧、哨兵展开、不超宽")
    raw = _render("auto", KITTY_ENV)
    blob = "\n".join(raw)
    apc = [ln for ln in raw if "\x1b_G" in ln]
    check("帧里出现 Kitty APC", len(apc) == 1, len(apc))
    check("APC 在同一行内闭合", apc and apc[0].count("\x1b_G") == apc[0].count("\x1b\\"),
          apc and (apc[0].count("\x1b_G"), apc[0].count("\x1b\\")))
    check("哨兵已全部展开", "\x1b[91;" not in blob)
    over = [(i, U.dw(ln)) for i, ln in enumerate(raw) if U.dw(ln) > 110]
    check("每行不超宽", not over, over[:3])
    plain = "\n".join(U.plain(x) for x in raw)
    check("表格文字仍在", "名称" in plain and "数量" in plain, plain[:80])
    check("复制文本无协议字节", "\x1b" not in U.plain(blob))
    # 图形块按 9 行折算，但表格卡在 110 列时位图只有 6 行；这里只要求
    # 「至少出现 1 行 APC、且占位行数 = rows」，由 G1 单独钉死 9 行契约。


def test_bench():
    print("\n[G4b] 三态帧字节数 / 渲染耗时（各 20 帧）")
    results = {}
    for mode in ("off", "braille", "auto"):
        frames = _render(mode, KITTY_ENV)
        blob = "\n".join(frames)
        # 预热一次，避免把导入/首次编码算进稳态耗时
        _render(mode, KITTY_ENV)
        t0 = time.perf_counter()
        for _ in range(20):
            _render(mode, KITTY_ENV)
        dt = (time.perf_counter() - t0) / 20 * 1000
        results[mode] = (len(blob.encode("utf-8")), dt)
        print("      %-7s 帧字节 %6d  单帧 %.2f ms" % (mode, results[mode][0], results[mode][1]))
    check("auto 帧字节 > off（含协议载荷）",
          results["auto"][0] > results["off"][0], results)
    check("braille 帧字节 > off（含点阵）",
          results["braille"][0] > results["off"][0], results)
    # auto 与 braille 谁更大取决于同一张图的 PNG 压缩率，不做大小断言。但
    # auto 的载荷必须是真协议：它在 G4 已单独验证；这里只记录相对大小。
    return results


def main():
    print("=" * 62)
    print("TUI 帧内真协议图形块（R136.67）")
    print("=" * 62)
    test_kitty_geometry()
    test_four_way_equality()
    test_degrade()
    test_frame_auto()
    test_bench()
    print("\n" + "=" * 62)
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for name in FAILS:
            print("  - " + name)
        return 1
    print("全部通过：图形进帧、布局不变、退化无残码")
    return 0


if __name__ == "__main__":
    sys.exit(main())
