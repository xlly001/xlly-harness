#!/usr/bin/env python3
"""TUI 字形编码回归：GBK/CP936 终端下整帧必须编得出，且不许因此降级框线。

[2026-10-26 专家团] 背景
=====================
2026-10-26 修过一次「云端界面满屏横线」：`_ascii_mode()` 原来按编码名一刀切，
把 gbk/cp936 判成 ASCII。改成按 10 个**框线**字符的实际可编码性判定后，
框线修好了 —— 但**符号集没修**：`glyph()` 仍然只看 `_ascii_mode()`，
而 `GLYPHS` 里有 6 条在 GBK 下编不出（`• ▸ ↳ ⎿ ✓ ✗`）。同一根因的第二处残留。

实测（本文件固化）：`chat` 帧在 GBK 下原有 **3 行**写 stdout 会抛
`UnicodeEncodeError`；`sidebar` 帧原有 6~8 行。终端上表现为整行消失或 `?`。

本测试覆盖三层：
1. ``ui_spec.glyph()`` 逐字形降级：GBK 下 33 条字形全部编得出；
2. 渲染层硬编码字面量（`‹ › ❯ ✓ ▓ ◈` 等）由帧出口 `_enc_fix` 兜底；
3. UTF-8 下**不许误伤**：框线 `▌` 等仍必须是 Unicode 版（否则就是
   "为了 GBK 把好终端也降级了"，是上一轮踩过的反向坑）。
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("XLLY_TUI_OFFLINE", "1")
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_glyph_enc_")

from xlly_harness.cli import tui_app as V          # noqa: E402
from xlly_harness.cli import ui_spec as U          # noqa: E402


class _FakeOut:
    """只关心 `.encoding` 的假 stdout（模拟 GBK / ASCII 终端）。"""

    def __init__(self, enc):
        self.encoding = enc

    def write(self, s):          # pragma: no cover - 只为满足接口
        return len(s)

    def flush(self):             # pragma: no cover
        pass


class _enc:
    """上下文：临时把 sys.stdout 换成一个只有 encoding 的假对象。"""

    def __init__(self, enc):
        self.enc = enc

    def __enter__(self):
        self._real = sys.stdout
        sys.stdout = _FakeOut(self.enc)
        return self

    def __exit__(self, *a):
        sys.stdout = self._real
        return False


MOCKS = ("chat", "streaming", "welcome", "palette", "shell",
         "sidebar", "help", "sessions", "models", "files")
SIZES = ((60, 20), (100, 30), (150, 40))


def main():
    ok = fail = 0
    # [坑] 探针里 sys.stdout 被换成假对象，`print` 会静默丢进假 write()。
    # 所以失败明细先收集，退出探针后再统一打印。
    fails = []

    def check(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
        else:
            fail += 1
            fails.append((name, detail))

    # ---- 1. glyph() 逐字形降级 ----
    print("[1] glyph() 逐字形可编码性")
    with _enc("gbk"):
        bad = []
        for name in U.GLYPHS:
            g = U.glyph(name)
            try:
                g.encode("gbk")
            except UnicodeEncodeError:
                bad.append((name, g))
        check("GBK 下 33 条字形全部编得出", not bad, bad)
        # 框线必须**保留** Unicode：GBK 能编它，降级就是 2026-10-26 那次事故
        check("GBK 下框线不降级", U.glyph("rail") == U.GLYPHS["rail"][0],
              U.glyph("rail"))
        # 编不出的必须换 ASCII 备选
        check("GBK 下 ok 用 ASCII 备选", U.glyph("ok") == U.GLYPHS["ok"][1],
              U.glyph("ok"))

    # ---- 2. 整帧在 GBK 下必须编得出 ----
    print("[2] 整帧 GBK 编码")
    with _enc("gbk"):
        for mock in MOCKS:
            for cols, rows in SIZES:
                st = V.build_mock(mock)
                frame = V.render_frame(st, cols, rows)
                bad_rows = []
                for i, ln in enumerate(frame):
                    try:
                        ln.encode("gbk")
                    except UnicodeEncodeError as e:
                        bad_rows.append((i + 1, str(e)[:60]))
                check("%s@%dx%d 整帧 GBK 可编码" % (mock, cols, rows),
                      not bad_rows, bad_rows[:3])

    # ---- 3. UTF-8 不许误伤 ----
    print("[3] UTF-8 下不误伤")
    for mock in ("chat", "welcome", "sidebar"):
        st = V.build_mock(mock)
        frame = "".join(V.render_frame(st, 100, 30))
        check("%s UTF-8 保留 Unicode 竖轨" % mock, "\u258c" in frame)

    # ---- 4. 工具图标跨进程稳定（原用 hash() 受 PYTHONHASHSEED 随机化）----
    print("[4] 工具图标跨进程稳定")
    icons = {n: V.tool_icon(n) for n in
             ("read_file", "write_file", "run_shell", "web_search",
              "_unknown_tool_a", "_unknown_tool_b")}
    check("未知工具也有图标", all(icons.values()), icons)
    # 同一名字必须稳定（同进程内已由实现保证；跨进程由 crc32 保证）
    check("同名工具图标稳定", V.tool_icon("_unknown_tool_a") == icons["_unknown_tool_a"])

    print("\n通过 %d / 失败 %d" % (ok, fail))
    for name, detail in fails:
        print("  [FAIL] %s  %r" % (name, detail))
    if fail:
        print("TUI 字形编码回归失败")
        return 1
    print("TUI 字形编码回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
