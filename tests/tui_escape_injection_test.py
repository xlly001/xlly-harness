# -*- coding: utf-8 -*-
"""TUI 转义注入守卫：外来 CSI/OSC 不许进帧（终端完整性）。

[2026-10-25 新增 · 安全审计 P0]

攻击链：工具输出 / 历史回放 / 输入框正文里的裸 ANSI 序列，以前会经
`_msg_lines` → `render_frame` → `Terminal.draw` **原样写进终端**。危害：
  · `\\x1b]52;c;...` 覆盖用户剪贴板；
  · `\\x1b[2J` 清屏、`\\x1b[?25l` 藏光标、`\\x1b[1;1H` 打乱布局
    —— 都能造成「底部/输入框看不到」，与滚动缺陷同形，但根因不同；
  · `\\x1b]8;;https://evil` 伪造 OSC8 超链接。

本测试钉死：**帧里除自身 SGR（颜色/样式）与 https 的 OSC8 外，不允许出现 ESC**。
另覆盖 `sanitize.py` 的 ESC-less 残段（`[1;1H` / `[0m` / `[?25l` / `[200~`）——
它们以前既不被清、`has_residue()` 还返回 False，会让「设置面板空」复发。
运行：PYTHONIOENCODING=utf-8 python tests/tui_escape_injection_test.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import tui_app as T  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


#: 允许出现在帧里的转义：自身 SGR + https 的 OSC8。
_ALLOWED = re.compile(
    r"\x1b\[[0-9;]*m"
    r"|\x1b\]8;;https?://[^\x07\x1b]*(?:\x07|\x1b\\)")

PAYLOADS = {
    "osc52": "\x1b]52;c;aGFjaw==\x07",
    "clear": "\x1b[2J",
    "hide_cursor": "\x1b[?25l",
    "home": "\x1b[1;1H",
    "title": "\x1b]0;pwned\x07",
    "paste_off": "\x1b[?2004l",
    "scroll_region": "\x1b[1;10r",
    "altscreen": "\x1b[?1049l",
    "osc8_evil": "\x1b]8;;http://evil.example\x1b\\点我\x1b]8;;\x1b\\",
}


def _foreign_esc(line):
    return _ALLOWED.sub("", line).count("\x1b")


def _hits(frame):
    return [(i, _foreign_esc(ln)) for i, ln in enumerate(frame)
            if _foreign_esc(ln)]


def _frame(st, cols=100, rows=30):
    return T.render_frame(st, cols, rows)


# ══════════════════════════════════════════════════════
# T1 三个入口：tool.preview / user.text / composer
# ══════════════════════════════════════════════════════
def t1_sinks():
    print("\n[T1] tool.preview / user.text / composer 三个汇点")
    for name, payload in sorted(PAYLOADS.items()):
        # 工具输出
        st = T.build_mock("chat")
        st.msgs.append(T.Msg("tool", name="read_file", args={"path": "x"},
                             preview="输出：" + payload + " 结束", ok=True))
        check("tool.preview %s 不入帧" % name,
              not _hits(_frame(st)), _hits(_frame(st))[:2])
        # 用户正文（历史回放同路径）
        st = T.build_mock("chat")
        st.msgs.append(T.Msg("user", "看看这个 " + payload))
        check("user.text %s 不入帧" % name,
              not _hits(_frame(st)), _hits(_frame(st))[:2])
        # 输入框
        st = T.build_mock("chat")
        st.composer = "输入 " + payload
        st.cur = len(st.composer)
        check("composer %s 不入帧" % name,
              not _hits(_frame(st)), _hits(_frame(st))[:2])


# ══════════════════════════════════════════════════════
# T2 对话框筛选词 / toast / hint
# ══════════════════════════════════════════════════════
def t2_chrome():
    print("\n[T2] 对话框 filter / toast / hint")
    for name in ("osc52", "clear", "hide_cursor"):
        payload = PAYLOADS[name]
        st = T.build_mock("models")
        st.dialog["filter"] = payload
        check("dialog.filter %s 不入帧" % name,
              not _hits(_frame(st)), _hits(_frame(st))[:2])
        st = T.build_mock("chat")
        st.toast = "提示 " + payload
        st.toast_until = 9e9
        check("toast %s 不入帧" % name,
              not _hits(_frame(st)), _hits(_frame(st))[:2])


# ══════════════════════════════════════════════════════
# T3 自身配色必须保留（别把 SGR 一起洗掉）
# ══════════════════════════════════════════════════════
def t3_keep_own_sgr():
    print("\n[T3] 自身配色 SGR 保留（清洗不能伤到主题色）")
    for cols, rows in ((100, 30), (40, 12), (80, 8)):
        fr = _frame(T.build_mock("chat"), cols, rows)
        n = sum(ln.count("\x1b[") for ln in fr)
        check("%dx%d 仍是彩色帧" % (cols, rows), n > 20, n)


# ══════════════════════════════════════════════════════
# T4 sanitize.py：ESC-less 残段必须被清且 has_residue=True
# ══════════════════════════════════════════════════════
def t4_sanitize_residue():
    print("\n[T4] sanitize：ESC 已丢的 CSI 残段")
    from xlly_harness.cli.tui.terminal import sanitize as S
    cases = ["[1;1H", "[0m", "[?25l", "[200~", "[A", "38;2;255;0;0m",
             "[<65;74;66M"]
    for c in cases:
        out = S.clean_text(c)
        check("clean_text 清掉 %r" % c, out == "", repr(out))
        check("has_residue 认出 %r" % c, S.has_residue(c) is True, c)
        check("scrub_buffer 清掉 %r" % c, S.scrub_buffer(c) == "",
              repr(S.scrub_buffer(c)))
    # 正常文本一个字节都不许动
    for ok in ("你好", "ls -la", "[1] 这是正文", "a[abc]b", "1;2;3", "说明[m]"):
        check("正常文本不动 %r" % ok, S.clean_text(ok) == ok,
              repr(S.clean_text(ok)))
        check("正常文本无残留 %r" % ok, S.has_residue(ok) is False, ok)


# ══════════════════════════════════════════════════════
# T5 幂等：洗两次 == 洗一次
# ══════════════════════════════════════════════════════
def t5_idempotent():
    print("\n[T5] clean_external 幂等")
    for name, payload in sorted(PAYLOADS.items()):
        once = T.clean_external("a" + payload + "b")
        twice = T.clean_external(once)
        check("幂等 %s" % name, once == twice, (once, twice))


# ══════════════════════════════════════════════════════
# T6 OSC8 必须成对：落单的「开」会把终端锁进链接态
# ══════════════════════════════════════════════════════
#: 一条 OSC8 超链接（开：带 URI；闭：URI 为空）。
_OSC8 = re.compile(r"\x1b\]8;;([^\x07\x1b]*)(?:\x07|\x1b\\)")


def _osc8_report(frame):
    """返回 (开数, 闭数, 落单列表, 残字行列表)。"""
    opens = closes = 0
    bad = []
    residue = []
    for i, ln in enumerate(frame):
        pend = None
        for m in _OSC8.finditer(ln):
            if m.group(1):
                if pend is not None:
                    bad.append((i, "double_open"))
                pend = m
                opens += 1
            else:
                if pend is None:
                    bad.append((i, "alone_close"))
                else:
                    pend = None
                closes += 1
        if pend is not None:
            bad.append((i, "dangling_open"))
        # 闭序列的 ESC 被删掉后会在正文里留下 `]8;;\` 这种残字
        if "]8;;" in T.U.plain(ln):
            residue.append(i)
    return opens, closes, bad, residue


def t6_osc8_pairs():
    """[2026-10-31 用户反馈「整屏横虚线」] 帧里的 OSC8 必须成对。

    根因：帧出口白名单只匹配「带 https?:// 的开」，闭合序列
    `\\x1b]8;;\\x1b\\\\` 不匹配 -> 开留下、闭被删。终端把 OSC8 当**有状态**
    序列，落单的开让之后写的每个字符都带链接态（Windows Terminal 给链接
    画下划线）= 整屏每行底下多一条横线。这里钉死：开数 == 闭数、无落单、
    无 `]8;;` 残字。
    """
    print("\n[T6] OSC8 超链接必须成对（否则整屏被下划线）")
    # 测试进程的 stdout 不是 TTY（管道），`osc8_ok()` 会直接关闭 OSC8，
    # 那样就测不到这一层了 —— 临时按「支持超链接的 TTY」渲染。
    _real_isatty = T.U._isatty
    T.U._isatty = lambda: True
    try:
        _osc8_cases()
    finally:
        T.U._isatty = _real_isatty


def _osc8_cases():
    cases = {
        "markdown 链接": "看 [示例](https://example.com/abc) 结束。",
        "裸 URL": "地址 https://example.org/x 结束。",
        "多个链接": ("https://a.example/1 与 https://b.example/2 以及 "
                     "[第三个](https://c.example/3)"),
        "链接在长文里": ("结论：" + "很长的正文。" * 30
                        + "参考 https://example.org/very/long/path 收尾。"),
        "链接贴着右边框": "见 " + "x" * 30 + " https://example.org/" + "y" * 60,
    }
    for name, text in cases.items():
        for cols in (100, 40):
            st = T.build_mock("chat")
            st.msgs = [T.Msg("assistant", text)]
            fr = _frame(st, cols, 24)
            opens, closes, bad, residue = _osc8_report(fr)
            check("%s @%d 帧内 OSC8 成对" % (name, cols),
                  not bad and opens == closes,
                  "开=%d 闭=%d 落单=%s" % (opens, closes, bad[:3]))
            check("%s @%d 无 ]8;; 残字" % (name, cols), not residue, residue[:3])
    # 外部伪装的 OSC8（http evil）整段删除：既不留链接、也不留残字
    st = T.build_mock("chat")
    st.msgs.append(T.Msg("tool", name="read_file", args={"path": "x"},
                         preview="输出：" + PAYLOADS["osc8_evil"] + " 结束",
                         ok=True))
    fr = _frame(st)
    opens, closes, bad, residue = _osc8_report(fr)
    check("外来 OSC8 整段删除（无链接、无残字）",
          opens == 0 and not bad and not residue,
          "开=%d 闭=%d 落单=%s 残字=%s" % (opens, closes, bad[:3], residue[:3]))


def main():
    print("=" * 60)
    print("TUI 转义注入守卫（帧内只允许自身 SGR + https OSC8）")
    print("=" * 60)
    t1_sinks()
    t2_chrome()
    t3_keep_own_sgr()
    t4_sanitize_residue()
    t5_idempotent()
    t6_osc8_pairs()
    print("\n" + "=" * 60)
    if FAILS:
        print("[!!] 失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("     - " + f)
        return 1
    print("[ok] TUI 转义注入测试全部通过")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                                    # noqa: BLE001
        pass
    sys.exit(main())
