# -*- coding: utf-8 -*-
"""基于 prompt_toolkit 的行编辑后端（可选依赖）。

[2026-10-25 · 去自研轮子改造 P1]
为什么有这个模块
----------------
XLLY 的行编辑一直自己写：`cli/lineedit.py` 的纯函数 + `cli/footer.py` 的
RawInput + 各入口重复的键处理。这些轮子不该继续造 —— 补全、历史、多行
粘贴、Ctrl-C/Ctrl-D、中文输入是 prompt_toolkit 已经打磨过很多年的东西。

但 XLLY 的硬约束是「零第三方运行时依赖」（`pyproject.toml` dependencies
为空，云端 22MB 精简包没有 prompt_toolkit），所以这里必须是**可选**：

* 有库：`PromptToolkitReader` 走 prompt_toolkit（补全 / 历史 / 粘贴 / 键位）；
* 无库：`StdlibLineReader` 用标准库 `input()`，行为与改造前一致，不崩。

纪律（与 `xlly_harness/optional_deps.py` 一致）
----------------------------------------------
1. **本模块顶层绝不 import prompt_toolkit**：所有第三方 import 都在函数体内，
   缺库时本模块照样能 import（测试 `tests/tui_prompt_input_test.py` 钉住这点）。
2. 后端选择只有一个接线处：`xlly_harness/cli/tui/terminal/input.py` 的
   `line_reader()`，经 `optional_deps.available("prompt_toolkit")` 判断。
3. 两个后端对外接口完全相同，调用方不需要知道自己拿到的是哪一个::

       reader.read_line(prompt="> ")   -> str | None   # None = EOF
       reader.add_history("一行")       -> None
       reader.close()                  -> None
       reader.name                     -> "prompt_toolkit" / "stdlib"

语义约定（两个后端一致）
------------------------
* Enter：返回该行文本（可能为空串）。
* Ctrl-C：**行内有内容 → 清空当前行、继续编辑**；行内为空 → 抛
  `KeyboardInterrupt`（与原生 `input()` 一致，由调用方决定退出/中断）。
* Ctrl-D：行内有内容 → 删除光标右侧字符（等同 Delete）；行内为空 → EOF，
  `read_line()` 返回 `None`（不抛 `EOFError`，调用方统一按 None 处理）。
* 多行粘贴：bracketed paste 整段插入，文本里的换行原样保留。
* 历史：复用 `cli/history.py` 的跨会话历史文件（单一事实源），不另存一份。

不在本模块职责内
----------------
全屏 TUI（`tui_loop.App`）的输入框是**自绘 composer + 逐键渲染**，它占用
raw 模式自己画帧；prompt_toolkit 会接管整个终端循环，硬塞进去会与渲染层
互相抢终端。所以本模块服务的是「按行读入」的入口（REPL / 对话框 / 后续
新入口），不是替换全屏 composer。这一边界是刻意保留的。
"""
from __future__ import annotations

#: EOF 哨兵：read_line() 用它表示输入已结束（Ctrl-D / 管道读完）。
EOF = None

__all__ = [
    "EOF",
    "LineReaderBackend",
    "PromptToolkitReader",
    "StdlibLineReader",
]


class LineReaderBackend:
    """行编辑后端的公共契约。子类必须实现 `read_line()`。"""

    #: 后端名（`xlly doctor` / 测试 / 日志里用来如实说明走的哪条路）
    name = "base"

    def read_line(self, prompt: str = "") -> str | None:
        raise NotImplementedError

    def add_history(self, text: str) -> None:
        """显式记一条历史（某些入口自己读行时用）。默认不做任何事。"""
        return None

    def close(self) -> None:
        """释放资源；默认空实现，可重复调用。"""
        return None

    def describe(self) -> str:
        return self.name


class StdlibLineReader(LineReaderBackend):
    """缺库/显式回退时的实现：标准库 `input()`（或注入的流）。

    这个类**不引入任何新行为**：就是改造前各入口用的那条路 —— 没有补全，
    历史交给调用方（`cli/history.py`），Ctrl-C/Ctrl-D 语义与 `input()` 相同
    （Ctrl-C 抛 KeyboardInterrupt、EOF 转成 None 由本类兜住）。
    """

    name = "stdlib"

    def __init__(self, *, history_path: str | None = None,
                 completions: bool = True, input=None, output=None):
        # history_path / completions 只为与 PromptToolkitReader 保持同一构造签名
        # （接线处传同一组关键字参数），标准库实现本身用不到。
        self.history_path = history_path
        self.completions = bool(completions)
        self._input = input
        self._output = output
        self._history: list[str] = []

    def read_line(self, prompt: str = "") -> str | None:
        if self._input is not None:
            line = self._input.readline()
            if line is None or line == "":
                return EOF
            return line.rstrip("\r\n")
        try:
            return input(prompt)
        except EOFError:
            return EOF

    def add_history(self, text: str) -> None:
        if text:
            self._history.append(str(text))

    def describe(self) -> str:
        return "stdlib（未启用 prompt_toolkit）"


class PromptToolkitReader(LineReaderBackend):
    """prompt_toolkit 实现：补全 / 历史 / 粘贴 / 键位由库负责。

    构造对象**不 import prompt_toolkit**（缺库时构造也不会炸）；
    真正的 import 发生在第一次 `read_line()` 的 `_ensure_session()` 里。
    """

    name = "prompt_toolkit"

    def __init__(self, *, history_path: str | None = None,
                 completions: bool = True, input=None, output=None,
                 multiline: bool = False):
        self.history_path = history_path
        self.completions = bool(completions)
        self._input = input
        self._output = output
        self._multiline = bool(multiline)
        self._session = None
        self._pending_history: list[str] = []
        #: [2026-10-28] 库装上了但跑不起来（如 Windows 上的 asyncio 信号）时
        #: 一次性永久降级，后续 read_line 直接走标准库，不再让用户反复踩同一个崩。
        self._disabled = False

    # ── 惰性建会话 ────────────────────────────────────
    def _ensure_session(self):
        if self._session is not None:
            return self._session
        from prompt_toolkit import PromptSession

        kwargs = {
            "history": self._make_history(),
            "key_bindings": self._make_key_bindings(),
            "multiline": self._multiline,
            # 不在每次按键后弹补全菜单：行编辑入口的 Tab 补全足够，
            # 边打字边弹菜单会把对话正文挤来挤去。
            "complete_while_typing": False,
            "enable_history_search": False,
            # 不预留补全菜单高度：调用方（CLI 主提示符）按「prompt 占 1 行」
            # 排版，预留 8 行会让整屏多出空白/上滚，与原生 input() 不一致。
            "reserve_space_for_menu": 0,
            # 保留 Ctrl-Z 挂起：原生 input() 下由终端处理，换成 raw 模式后
            # 必须显式允许，否则 Ctrl-Z 会被静默吞掉（POSIX 上行为回归）。
            "enable_suspend": True,
        }
        if self.completions:
            kwargs["completer"] = _make_slash_completer()
        if self._input is not None:
            kwargs["input"] = self._input
        if self._output is not None:
            kwargs["output"] = self._output
        self._session = PromptSession(**kwargs)
        for line in self._pending_history:
            self._session.history.append_string(line)
        self._pending_history = []
        return self._session

    def _make_key_bindings(self):
        """Ctrl-C / Ctrl-D 的 XLLY 语义（覆盖 prompt_toolkit 默认行为）。"""
        from prompt_toolkit.key_binding import KeyBindings

        kb = KeyBindings()

        @kb.add("c-c")
        def _clear_line_or_interrupt(event):        # noqa: ANN001
            # 行内有字：清空当前行继续编辑（用户常见预期）；
            # 行内为空：与原生 input() 一致，交给调用方处理中断。
            buf = event.current_buffer
            if buf.text:
                buf.reset()
            else:
                event.app.exit(exception=KeyboardInterrupt())

        @kb.add("c-d")
        def _eof_or_delete(event):                  # noqa: ANN001
            buf = event.current_buffer
            if buf.text:
                buf.delete()                        # 有字：删右侧字符（同 Delete）
            else:
                event.app.exit(exception=EOFError())  # 空行：EOF
        return kb

    def _make_history(self):
        if self.history_path:
            from prompt_toolkit.history import FileHistory
            return FileHistory(str(self.history_path))
        return _make_xlly_history()

    # ── 公共接口 ──────────────────────────────────────
    @staticmethod
    def _prompt_for(prompt: str):
        """把调用方的提示符转成 prompt_toolkit 能正确计宽的格式。

        CLI 的提示符来自 `_rl_prompt()`：ANSI 颜色序列外面包了 readline 的
        chr(1)/chr(2) 不可见标记。prompt_toolkit 不认这对标记（会把它们当
        可见字符），但认 ANSI：去掉标记后用 `ANSI()` 解析，颜色保留、宽度
        按 0 计 —— 否则光标会按 ANSI 字节数偏移。纯文本提示符原样返回。
        """
        text = str(prompt or "")
        if "\x01" in text or "\x02" in text:
            text = text.replace("\x01", "").replace("\x02", "")
        if "\x1b" not in text:
            return text
        try:
            from prompt_toolkit.formatted_text import ANSI
            return ANSI(text)
        except Exception:                                   # noqa: BLE001
            return text

    def read_line(self, prompt: str = "") -> str | None:
        if self._disabled:
            return StdlibLineReader(input=self._input,
                                    output=self._output).read_line(prompt)
        try:
            session = self._ensure_session()
        except Exception:                                   # noqa: BLE001
            # 库在 available() 后仍坏掉（损坏安装/版本不兼容）时不算崩：
            # 退回标准库实现，行为与无库一致。
            return StdlibLineReader(input=self._input,
                                    output=self._output).read_line(prompt)
        try:
            return session.prompt(self._prompt_for(prompt))
        except EOFError:
            return EOF
        except NotImplementedError:
            # [2026-10-28] 平台不支持 asyncio 信号时 prompt_toolkit 的
            # attach_winch_signal_handler() 会抛 NotImplementedError（Windows）。
            # 本次与后续全部退回标准库，不让 CLI 卡死在提示符上。
            self._disabled = True
            self._session = None
            return StdlibLineReader(input=self._input,
                                    output=self._output).read_line(prompt)

    def add_history(self, text: str) -> None:
        if not text:
            return
        line = str(text)
        if self._session is not None:
            try:
                self._session.history.append_string(line)
                return
            except Exception:                               # noqa: BLE001
                pass
        self._pending_history.append(line)

    def close(self) -> None:
        # PromptSession 没有必须显式关闭的资源；留接口给未来版本。
        self._session = None


# ══════════════════════════════════════════════════════
# prompt_toolkit 侧的小适配器（全部惰性 import）
# ══════════════════════════════════════════════════════
def _make_xlly_history():
    """把 `cli/history.py`（跨会话历史单一事实源）接到 prompt_toolkit。

    不新建 `prompt_history.txt`：项目已经因为「两份清单/两个历史文件」漂移
    踩过坑（见 cli/history.py 的注释），这里直接复用同一份文件。
    """
    from prompt_toolkit.history import History

    from ... import history as _hist

    class _XllyHistory(History):
        def load_history_strings(self):
            # prompt_toolkit 契约：先给最新的。cli.history.load() 正好是新在前。
            try:
                return iter(_hist.load())
            except Exception:                               # noqa: BLE001
                return iter(())

        def store_string(self, string: str) -> None:
            try:
                _hist.append(_hist.push(_hist.load(), string))
            except Exception:                               # noqa: BLE001
                pass

    return _XllyHistory()


def _make_slash_completer():
    """斜杠命令补全：直接复用 `cli/completion.py`（纯函数、单一事实源）。"""
    from prompt_toolkit.completion import Completer, Completion

    from ... import completion as _cp

    class _SlashCompleter(Completer):
        def get_completions(self, document, complete_event):     # noqa: ANN001
            text = document.text_before_cursor
            try:
                cands, start, _end = _cp.complete(text, len(text))
            except Exception:                               # noqa: BLE001
                return
            offset = int(start) - len(text)
            for c in cands:
                yield Completion(str(c.text), start_position=offset,
                                 display_meta=getattr(c, "desc", "") or "")

    return _SlashCompleter()
