# -*- coding: utf-8 -*-
"""CLI 流式输出的「半行逐字预览」契约。

背景（用户原话）
----------------
「现在的 tui 和 cli 文本输出一次输出一大块，看上去很卡」。

两段病因：
1. **取数**：`client.stream()` 每 0.2s 轮询一次，一口气带回上千个 delta →
   屏幕上先憋住、再唰地砸出一大块。已在 `client.stream_live()` 改成 SSE 逐帧
   （见 `tests/client_stream_live_test.py`）。
2. **上屏**：CLI 正文流（`BodyStream`）按**完整行**出货，模型写一长段没有换行
   时，用户要等整段写完才见字。本测试钉住第 2 段的修法：真终端上把「未换行的
   半行」先画出来（`\\r` + `\\x1b[2K` 重画），行一完成清掉换成正式渲染行。

三条不能破的底线：
* **非 TTY（管道/重定向/CI）绝不写 `\\r`/`\\x1b[2K`** —— 会污染文本输出；
* Markdown 结构行（标题/表格/围栏/引用/列表）**不预览**，避免先画一半再换；
* 正式行上屏前必须清掉预览，否则会粘在正文里。

用法：`python tests/cli_stream_preview_test.py`
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

sys.path.insert(0, str(ROOT))

from xlly_harness.cli import turn_render as tr  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("  [ok] " if ok else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not ok else ""))
    if not ok:
        fails.append(name)


class FakeTTY(io.StringIO):
    """假终端：isatty() 为 True，内容落到 StringIO 里供断言。"""

    def isatty(self):
        return True


class FakePipe(io.StringIO):
    def isatty(self):
        return False

def _plain(text):
    """去 ANSI（测试自己实现，避免依赖被测模块的内部函数）。"""
    import re
    return re.sub("\x1b\\[[0-9;?]*[A-Za-z]", "", text)


def _reset():
    st = tr._RPL()._RICH_STATE
    if isinstance(st, dict):
        st.pop("_body_stream", None)
        st.pop("_preview_on", None)


def main():
    print("=== A) 预览文本整形：剥色 / 单行 / 截断 / 结构行不预览 ===")
    check("剥掉 ANSI", tr._preview_text("\x1b[31m红色\x1b[0m文字", 80) == "红色文字",
          repr(tr._preview_text("\x1b[31m红色\x1b[0m文字", 80)))
    check("换行压成空格",
          tr._preview_text("a\nb\rc", 80) == "a b c",
          repr(tr._preview_text("a\nb\rc", 80)))
    check("空白不预览", tr._preview_text("   \n", 80) == "")
    check("标题行不预览", tr._preview_text("## 小标题", 80) == "")
    check("表格行不预览", tr._preview_text("| a | b |", 80) == "")
    check("围栏不预览", tr._preview_text("```python", 80) == "")
    check("列表不预览", tr._preview_text("- 一条", 80) == "")
    long = "字" * 200
    got = tr._preview_text(long, 40)
    check("超宽截断到一屏宽内", len(got) <= 40, len(got))
    check("截断保留尾部（刚写出来的字）", got.endswith("字") and got.startswith("…"),
          repr(got[:6]))

    print("\n=== B) 非 TTY：一个控制字符都不许写 ===")
    old = sys.stdout
    pipe = FakePipe()
    _reset()
    disabled_ok = not tr._preview_enabled()
    sys.stdout = pipe
    try:
        tr._stream_line("这是一段还没换行的长文本" * 5)
        out_b = pipe.getvalue()
    finally:
        sys.stdout = old
    check("_preview_enabled() 在管道下为 False", disabled_ok)
    check("没有 \\r 回车符", "\r" not in out_b, repr(out_b[:80]))
    check("没有 \\x1b[2K 清行", "\x1b[2K" not in out_b, repr(out_b[:80]))
    check("半行不上屏（等换行）", out_b == "", repr(out_b[:80]))

    print("\n=== C) 假 TTY：半行先预览，完成行/收尾时替换预览 ===")
    tty = FakeTTY()
    _reset()
    sys.stdout = tty
    try:
        enabled_tty = tr._preview_enabled()
        tr._stream_line("你好世界")
        out1 = tty.getvalue()
        n1 = len(out1)
        tr._stream_line("，继续写\n")
        out2 = tty.getvalue()[n1:]
        n2 = len(tty.getvalue())
        flag_before_flush = bool(tr._RPL()._RICH_STATE.get("_preview_on"))
        tr._flush_body_stream()
        tail = tty.getvalue()[n2:]
        preview_flag = tr._RPL()._RICH_STATE.get("_preview_on")
    finally:
        sys.stdout = old
    check("_preview_enabled() 在 TTY 下为 True", enabled_tty)
    check("预览写了清行 + 文本", ("\x1b[2K" in out1) and ("你好世界" in out1), repr(out1))
    check("预览不带换行（还在同一行）", not out1.endswith("\n"), repr(out1[-5:]))
    # 两种后端语义不同，但都不能丢内容：
    #   · 行式后端（无 markdown_it）：这一行已完整 → 直接出正式行
    #   · 库后端：按「块」出货，块没结束就先继续预览
    formal = ("\n" in out2) and ("继续写" in _plain(out2))
    preview = ("\x1b[2K" in out2) and ("继续写" in out2)
    check("内容没丢（正式行或预览二者其一带全）", formal or preview, repr(out2[:120]))
    body = _plain(out1 + out2 + tail)      # 行式后端可能中途就出了正式行
    check("完整正文最终出现在终端上", ("你好世界" in body) and ("继续写" in body),
          repr(body[:160]))
    # 收尾只在「当时确实有预览在屏」时才必须清；行式后端早已出正式行时无需清
    check("收尾时清了预览（若当时有预览）",
          (not flag_before_flush) or ("\x1b[2K" in tail) or tail.startswith("\r"),
          repr(tail[:40]))
    check("收尾后不残留预览状态", not preview_flag)

    print("\n=== D) XLLY_STREAM_PREVIEW=0 关闭预览 ===")
    old_env = os.environ.get("XLLY_STREAM_PREVIEW")
    tty2 = FakeTTY()
    _reset()
    os.environ["XLLY_STREAM_PREVIEW"] = "0"
    try:
        off = not tr._preview_enabled()
        sys.stdout = tty2
        try:
            tr._stream_line("半行不该出现")
            out_d = tty2.getvalue()
        finally:
            sys.stdout = old
    finally:
        if old_env is None:
            os.environ.pop("XLLY_STREAM_PREVIEW", None)
        else:
            os.environ["XLLY_STREAM_PREVIEW"] = old_env
    check("开关后 _preview_enabled() 为 False", off)
    check("开关后不写预览", out_d == "", repr(out_d))

    print("\n" + "=" * 60)
    if fails:
        print("失败 %d 项：%s" % (len(fails), fails))
        return 1
    print("cli 流式预览契约通过（整形/非TTY/替换/开关）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
