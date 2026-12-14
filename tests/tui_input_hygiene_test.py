# -*- coding: utf-8 -*-
"""输入卫生测试：半截鼠标/CSI 残段不许进输入框与筛选词。

由来（用户 2026-10-25 云端实测）：SSH 下滚轮事件被 read() 拆包，前段 ESC 超时被丢掉，
后段 `[<65;74;66M` 以普通字节到达 → 输入框冒鬼画符；打开设置面板时更严重：
这些字节进了 filter，一条都匹配不上，面板看起来**是空的**。

本套件钉住：
  · `clean_text` 丢掉整段 CSI / SGR 鼠标体 / 控制字符，正常中英文一个字节不动；
  · 幂等（洗两遍与洗一遍一致）；
  · `has_residue` 能识别脏串，`scrub_buffer` 能修复已写进缓冲区的残段；
  · 面板筛选路径：脏 filter 会被洗掉并回到全量列表（不再“设置面板空”）。

运行：python tests/tui_input_hygiene_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli.tui.terminal import sanitize as S  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    print("[T1] 整段 CSI 与 SGR 鼠标体被丢掉")
    cases = [
        ("\x1b[<65;74;66M", ""),
        ("[<35;97;29M", ""),
        ("[<0;12;3Mhello", "hello"),
        ("中文[<65;74;66M测试", "中文测试"),
        ("\x1b[1;5C", ""),
        ("abc\x1b[Kdef", "abcdef"),
    ]
    for raw, want in cases:
        got = S.clean_text(raw)
        check("%r -> %r" % (raw, want), got == want, repr(got))

    print("\n[T2] 控制字符丢弃，换行/制表保留")
    check("ESC 被丢掉", "\x1b" not in S.clean_text("a\x1bb"), repr(S.clean_text("a\x1bb")))
    check("BEL 被丢掉", S.clean_text("a\x07b") == "ab", repr(S.clean_text("a\x07b")))
    check("换行保留", S.clean_text("a\nb") == "a\nb")
    check("制表保留", S.clean_text("a\tb") == "a\tb")

    print("\n[T3] 正常输入不动（中英数符号）")
    for ok in ("你好，世界", "hello world", "a+b=1;2", "路径 C:\\xlly\\xlly-portable",
               "`code` [brackets] (parens)"):
        check("保留 %r" % ok, S.clean_text(ok) == ok, repr(S.clean_text(ok)))

    print("\n[T4] 幂等")
    dirty = "\x1b[<65;74;66M设置[<35;97;29M"
    once = S.clean_text(dirty)
    check("洗两遍等于洗一遍", S.clean_text(once) == once, (repr(once), repr(S.clean_text(once))))

    print("\n[T5] has_residue / scrub_buffer")
    check("脏串能识别", S.has_residue("[<65;74;66M") is True)
    check("干净串不误判", S.has_residue("设置") is False)
    check("孤立 `[<` 残段也能清",
          S.scrub_buffer("设置[<65;74;66M") == "设置",
          repr(S.scrub_buffer("设置[<65;74;66M")))
    check("已损坏缓冲修复后可正常筛选词",
          S.scrub_buffer("模[<35;97;29M型") == "模型",
          repr(S.scrub_buffer("模[<35;97;29M型")))

    print("\n[T6] 面板筛选：脏 filter 被洗回全量（设置面板不再空）")
    # 用最小假件模拟 _refilter 的“先洗再匹配”行为
    from xlly_harness.cli.tui_loop import fuzzy_score
    items = [{"label": "设置"}, {"label": "模型"}, {"label": "会话"}]

    def refilter(filter_raw):
        f = S.scrub_buffer(str(filter_raw or "")).strip()
        if not f:
            return list(items), S.has_residue(filter_raw)
        return [it for it in items
                if fuzzy_score(f, it["label"]) is not None], S.has_residue(filter_raw)

    got, dirty_flag = refilter("[<65;74;66M")
    check("脏 filter 被识别", dirty_flag is True)
    check("洗掉后回到全量列表", len(got) == 3, [x["label"] for x in got])
    got2, _ = refilter("模型")
    check("正常筛选仍然生效", [x["label"] for x in got2] == ["模型"],
          [x["label"] for x in got2])

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
