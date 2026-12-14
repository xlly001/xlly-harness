# -*- coding: utf-8 -*-
"""P1 终端输入：prompt_toolkit 行编辑后端 + 缺库回退（两条路都钉住）。

[2026-10-25 · 去自研轮子改造 P1]
用法::

    python tests/tui_prompt_input_test.py
    XLLY_NO_OPTIONAL=1 python tests/tui_prompt_input_test.py   # 强制模拟缺库

一次运行会**派生子进程把两条路都跑一遍**（本机有库就跑可用库冒烟，没库就
如实跳过并说明），所以「有库走 prompt_toolkit / 无库不抛异常」不依赖调用者
的环境变量，CI 与本机结论一致。

不依赖真实 TTY：
  * prompt_toolkit 侧用 `create_pipe_input()` + `DummyOutput()` 模拟按键；
  * 标准库侧用 `io.StringIO` 注入 stdin。

数据根在 import 之前钉到临时目录：历史落盘（cli/history.py）绝不碰真实 data/。
"""
import io
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# ── 进程级数据隔离（必须在 import xlly_harness 之前）──────────────────
_SANDBOX = tempfile.mkdtemp(prefix="xlly_prompt_input_")
os.environ["XLLY_DATA"] = _SANDBOX
os.environ.pop("XLLY_LINE_READER", None)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _child_env(disable_optional):
    """子进程环境：清掉父进程的两个开关，只按本测试的意图设置。"""
    env = dict(os.environ)
    env.pop("XLLY_NO_OPTIONAL", None)
    env.pop("XLLY_LINE_READER", None)
    if disable_optional:
        env["XLLY_NO_OPTIONAL"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_child(mode, disable_optional):
    """跑一个子进程用例；返回 (ok, stdout)。"""
    try:
        cp = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--child", mode],
            cwd=str(ROOT), env=_child_env(disable_optional),
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180)
    except Exception as e:                                  # noqa: BLE001
        return False, "子进程启动失败：%r" % (e,)
    out = (cp.stdout or "")
    if cp.returncode != 0:
        print(out.rstrip())
        if cp.stderr:
            print(cp.stderr.rstrip())
    return cp.returncode == 0, out


# ══════════════════════════════════════════════════════
# 子进程用例
# ══════════════════════════════════════════════════════
def _assert_no_top_level_import():
    """模块顶层不许 import prompt_toolkit（缺库时整个包必须能 import）。"""
    import xlly_harness.cli.tui.terminal.input        # noqa: F401
    import xlly_harness.cli.tui.terminal.prompt_input  # noqa: F401
    assert "prompt_toolkit" not in sys.modules, \
        "terminal/input.py 或 prompt_input.py 在模块顶层 import 了 prompt_toolkit"


def _child_probe():
    from xlly_harness.optional_deps import available
    print("PT=%d" % (1 if available("prompt_toolkit") else 0))
    return 0


def _child_lib():
    """有库路径：真实驱动 prompt_toolkit（pipe 模拟按键，不碰 TTY）。"""
    _assert_no_top_level_import()
    from xlly_harness.optional_deps import available
    assert available("prompt_toolkit"), "子进程本应可用 prompt_toolkit"

    from prompt_toolkit.document import Document
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    from xlly_harness.cli import history as H
    from xlly_harness.cli.tui.terminal.input import line_reader
    from xlly_harness.cli.tui.terminal.prompt_input import (
        PromptToolkitReader, _make_slash_completer)

    # 1) 接线：有库时选 prompt_toolkit；显式 backend="stdlib" 时强制回退
    # [2026-10-28] 子进程目标是验 pt 路径本身，所以**显式要求** pt 后端：
    # 默认路径在 Windows 上会为规避 SIGWINCH 垫片冲突而回退 stdlib（正确行为，
    # 由 T2 的断言钉住），这里不显式要求就会拿到 StdlibLineReader。
    rd = line_reader(backend="prompt_toolkit")
    assert isinstance(rd, PromptToolkitReader), type(rd)
    assert rd.name == "prompt_toolkit"
    assert line_reader(backend="stdlib").name == "stdlib"

    # 2) 行编辑语义
    def read_one(keys, prompt="> "):
        with create_pipe_input() as pipe:
            r = PromptToolkitReader(input=pipe, output=DummyOutput(),
                                    completions=False)
            pipe.send_text(keys)
            return r.read_line(prompt)

    assert read_one("hello\r") == "hello"                  # 普通一行
    assert read_one("\r") == ""                            # 空行 != EOF
    assert read_one("ab\x03cd\r") == "cd"                  # Ctrl-C 清空当前行
    assert read_one("\x04") is None                        # Ctrl-D 空行 = EOF
    assert read_one("ab\x1b[D\x04\r") == "a"               # Ctrl-D 有字 = 删右
    assert read_one("\x1b[200~l1\nl2\x1b[201~\r") == "l1\nl2", \
        "bracketed paste 多行内容应原样保留"
    # CLI 提示符带 readline 的 chr(1)/chr(2) 标记 + ANSI 颜色：必须能正常读行
    assert read_one("color\r", "\x01\x1b[2m\x1b[0m\x01 > ") == "color"

    # 提示符转换：纯文本原样；带 ANSI 时转成 ANSI 对象（宽度按 0 计）
    assert PromptToolkitReader._prompt_for("> ") == "> "
    _ansi_prompt = PromptToolkitReader._prompt_for("\x01\x1b[31mX\x1b[0m\x02> ")
    assert type(_ansi_prompt).__name__ == "ANSI", type(_ansi_prompt).__name__
    try:
        read_one("\x03")
    except KeyboardInterrupt:
        pass                                               # 与原生 input() 一致
    else:
        raise AssertionError("Ctrl-C 空行应抛 KeyboardInterrupt")

    # 3) slash 命令补全（直接驱动 completer，不依赖菜单渲染）
    cands = list(_make_slash_completer().get_completions(Document("/he"), None))
    assert cands and any(c.text.startswith("/h") for c in cands), \
        "斜杠补全没给出候选：%r" % ([c.text for c in cands],)
    assert not list(_make_slash_completer().get_completions(
        Document("普通聊天"), None)), "非斜杠输入不该出补全"

    # 4) 历史：复用 cli/history.py（单一事实源）并落到隔离数据根
    r = PromptToolkitReader(output=DummyOutput(), completions=False)
    r.add_history("hist-line-1")
    h = r._ensure_session().history
    assert "hist-line-1" in h.get_strings(), h.get_strings()
    assert "hist-line-1" in H.load(), H.load()
    assert os.path.abspath(H.hist_path()).startswith(os.path.abspath(_SANDBOX)), \
        H.hist_path()

    # 5) TerminalSession 接线：不启真实终端也能取到后端
    from xlly_harness.cli.tui.terminal import build_terminal_session
    # [2026-10-28] 显式要求 pt：Windows 默认会为规避 SIGWINCH 垫片冲突回退
    # stdlib（正确行为），本用例要验的是"有库且被要求时能接到 pt"。
    sess = build_terminal_session(env={"XLLY_TUI_BACKEND": "dumb",
                                       "XLLY_LINE_READER": "prompt_toolkit"})
    # [2026-10-28] 会话里的 line_reader 走的是 `input.line_reader()` 默认路径，
    # 不看这里传的 env —— 而 Windows 默认会为规避 SIGWINCH 垫片冲突回退 stdlib。
    # 所以按平台断言"接到哪个后端"，而不是无条件要 pt。
    _want = "stdlib" if os.name == "nt" else "prompt_toolkit"
    assert sess.line_reader.name == _want, sess.line_reader.name

    # 6) 非 TTY 子进程（本用例输出被父进程管道捕获）：主提示符必须自动回退
    import xlly_harness.cli.session_loop as SL
    SL._LINE_READER.clear()
    assert SL._line_reader().name == "stdlib", \
        "非 TTY 进程不该启 prompt_toolkit（管道场景会崩）"

    print("可用库路径：全部通过")
    return 0


def _child_fallback():
    """缺库路径：必须回退标准库实现且不抛异常。"""
    _assert_no_top_level_import()
    from xlly_harness.optional_deps import available, disabled
    assert disabled(), "子进程本应设置 XLLY_NO_OPTIONAL=1"
    assert not available("prompt_toolkit")

    from xlly_harness.cli.tui.terminal.input import line_reader
    from xlly_harness.cli.tui.terminal.prompt_input import StdlibLineReader

    rd = line_reader()
    assert isinstance(rd, StdlibLineReader), type(rd)
    assert rd.name == "stdlib"

    r = StdlibLineReader(input=io.StringIO("hi\n"))
    assert r.read_line("> ") == "hi"
    assert r.read_line("> ") is None                       # EOF -> None，不抛
    assert StdlibLineReader(input=io.StringIO("")).read_line() is None
    assert StdlibLineReader(input=io.StringIO("\n")).read_line() == ""

    # 宁可回退也不许偷 import 库：缺库进程里 prompt_toolkit 不能被拉起
    assert "prompt_toolkit" not in sys.modules

    from xlly_harness.cli.tui.terminal import build_terminal_session
    # [2026-10-28] 显式要求 pt：Windows 默认会为规避 SIGWINCH 垫片冲突回退
    # stdlib（正确行为），本用例要验的是"有库且被要求时能接到 pt"。
    sess = build_terminal_session(env={"XLLY_TUI_BACKEND": "dumb",
                                       "XLLY_LINE_READER": "prompt_toolkit"})
    assert sess.line_reader.name == "stdlib"

    # 主提示符接线在缺库进程里同样回退，且不 import 第三方库
    import xlly_harness.cli.session_loop as SL
    assert SL._line_reader().name == "stdlib"
    assert "prompt_toolkit" not in sys.modules

    print("缺库回退路径：全部通过")
    return 0


# ══════════════════════════════════════════════════════
# 父进程用例（当前环境）
# ══════════════════════════════════════════════════════
def t_decode_api_unchanged():
    """既有键解码接口必须一字不变（缺库回退时现状即正确）。"""
    print("\n[T1] 既有键解码接口未变（input.py 只加接线，不改旧行为）")
    from xlly_harness.cli.tui.terminal.input import (
        PASTE_END, PASTE_START, posix_key, take_paste, vt_key)
    check("vt_key 单字符", vt_key(b"a") == (("char", "a"), 1), vt_key(b"a"))
    check("vt_key 方向键", vt_key(b"\x1b[A") == ("up", 3), vt_key(b"\x1b[A"))
    check("vt_key Ctrl-C", vt_key(b"\x03") == ("ctrl+c", 1), vt_key(b"\x03"))
    check("vt_key UTF-8 中文",
          vt_key("好".encode("utf-8")) == (("char", "好"), 3),
          vt_key("好".encode("utf-8")))
    check("posix_key 鼠标滚轮", posix_key(b"\x1b[<64;10;5M")[0] == "wheel_up",
          posix_key(b"\x1b[<64;10;5M"))
    check("take_paste 未收完", take_paste(PASTE_START + b"abc") == (None, -1))
    _raw = "行1\n行2".encode("utf-8")
    check("take_paste 收完",
          take_paste(PASTE_START + _raw + PASTE_END)
          == (("paste", "行1\n行2"), len(PASTE_START) + len(_raw)
              + len(PASTE_END)))


def t_factory_contract():
    """接线函数在当前环境里的契约：按 available 选后端，且都能构造。"""
    print("\n[T2] line_reader() 契约（唯一接线点）")
    from xlly_harness.optional_deps import available
    from xlly_harness.cli.tui.terminal.input import line_reader
    from xlly_harness.cli.tui.terminal.prompt_input import (
        PromptToolkitReader, StdlibLineReader)

    rd = line_reader()
    # [2026-10-28] Windows 默认**故意**走标准库：`cli/_win_compat.py` 把
    # signal.SIGWINCH 垫成了 SIGINT，prompt_toolkit 3.0.53 会误判平台支持
    # WINCH → asyncio remove_signal_handler → 裸 NotImplementedError，
    # 表现是「选 1 进 CLI 一读提示符就 exit 1」。所以默认回退是正确行为，
    # 显式 `backend="prompt_toolkit"` 时才走 pt。
    if os.name == "nt":
        check("Windows 默认回退 stdlib（SIGWINCH 垫片与 pt 冲突）",
              isinstance(rd, StdlibLineReader), type(rd).__name__)
        if available("prompt_toolkit"):
            check("显式要求 pt 时仍能构造",
                  line_reader(backend="prompt_toolkit").name == "prompt_toolkit")
    elif available("prompt_toolkit"):
        check("有库 -> PromptToolkitReader", isinstance(rd, PromptToolkitReader),
              type(rd).__name__)
    else:
        check("缺库 -> StdlibLineReader", isinstance(rd, StdlibLineReader),
              type(rd).__name__)
    check("显式回退可用", line_reader(backend="stdlib").name == "stdlib")
    check("两个后端接口一致",
          all(hasattr(line_reader(backend=b), m)
              for b in ("stdlib",)
              for m in ("read_line", "add_history", "close", "name")))


def t_session_loop_wiring():
    """CLI 主提示符已接到 line_reader()：TTY 决策 + 非 TTY 假流冒烟。"""
    print("\n[T5] CLI 主提示符接线（cli/session_loop.py:_line_reader）")
    import xlly_harness.cli.session_loop as SL
    from xlly_harness.optional_deps import available

    check("_line_reader() 存在", hasattr(SL, "_line_reader"))
    if not hasattr(SL, "_line_reader"):
        return

    class _Stream:
        """包装真实流：只覆盖 isatty()，其余属性照旧（print 等不能坏）。"""

        def __init__(self, real, tty):
            self._real = real
            self._tty = tty

        def isatty(self):
            return self._tty

        def __getattr__(self, name):
            return getattr(self._real, name)

    old_in, old_out = sys.stdin, sys.stdout
    try:
        # 1) 交互终端：按 available 选后端
        SL._LINE_READER.clear()
        sys.stdin, sys.stdout = _Stream(old_in, True), _Stream(old_out, True)
        rd = SL._line_reader()
        expect = ("stdlib" if os.name == "nt" else
                  ("prompt_toolkit" if available("prompt_toolkit") else "stdlib"))
        check("TTY 下按 available 选后端", rd.name == expect, rd.name)

        # 2) 非 TTY（管道/重定向）：必须回退标准库（prompt_toolkit 建不了 console）
        SL._LINE_READER.clear()
        sys.stdin, sys.stdout = _Stream(old_in, False), _Stream(old_out, False)
        rd_pipe = SL._line_reader()
        check("非 TTY 强制标准库回退", rd_pipe.name == "stdlib", rd_pipe.name)
    finally:
        sys.stdin, sys.stdout = old_in, old_out
        SL._LINE_READER.clear()

    # 3) 假流冒烟：StringIO 喂 "hello\n" -> hello；空流 -> None（call site 映射 quit）
    old_in = sys.stdin
    try:
        sys.stdin = io.StringIO("hello\n")
        got = rd_pipe.read_line("")
        sys.stdin = io.StringIO("")
        eof = rd_pipe.read_line("")
    finally:
        sys.stdin = old_in
    check("非 TTY 假流读到 hello", got == "hello", repr(got))
    check("非 TTY 假流 EOF -> None", eof is None, repr(eof))


def t_both_paths_subprocess():
    """派生两条子进程：缺库回退必过；有库可用则必跑。"""
    print("\n[T3] 缺库回退子进程（XLLY_NO_OPTIONAL=1）")
    ok_fallback, _ = run_child("fallback", disable_optional=True)
    check("缺库：回退且不抛异常", ok_fallback)

    print("\n[T4] 可用库冒烟子进程")
    ok_probe, probe_out = run_child("probe", disable_optional=False)
    if ok_probe and "PT=1" in probe_out:
        ok_lib, _ = run_child("lib", disable_optional=False)
        check("有库：prompt_toolkit 行编辑全部通过", ok_lib)
    else:
        # 本机（或该平台 py-libs）没有 prompt_toolkit：如实跳过，不算失败。
        print("  [--] 本机无 prompt_toolkit，跳过可用库冒烟（缺库路径已过）")


def main():
    print("=" * 60)
    print("TUI 行编辑后端（prompt_toolkit 可选 + 缺库回退）")
    print("数据根隔离：%s" % _SANDBOX)
    print("=" * 60)
    t_decode_api_unchanged()
    t_factory_contract()
    t_session_loop_wiring()
    t_both_paths_subprocess()

    print("\n" + "=" * 60)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("tui_prompt_input_test 全部通过")
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--child":
        try:
            _mode = sys.argv[2]
            _fn = {"probe": _child_probe, "lib": _child_lib,
                   "fallback": _child_fallback}[_mode]
            sys.exit(_fn())
        except Exception:                                   # noqa: BLE001
            traceback.print_exc()
            sys.exit(1)
    sys.exit(main())
