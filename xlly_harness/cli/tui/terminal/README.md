# `cli/tui/terminal` —— 跨系统/跨终端适配层

## 职责

把 TUI 与具体终端解耦：备用屏、鼠标、粘贴、resize、光标、剪贴板、
原生 picker、通知、外部打开等能力，统一成可注入的接口。

边界：
- 本目录负责**终端协议与终端服务**；
- `xlly_harness/platforms/` 继续负责 OS 服务（shell/重启/路径/权限/`open_path`/尺寸），
  不重复平台探测；
- 核心 TUI 只依赖 `TerminalSession` / `TerminalCapabilities` / `InputEvent`。

## 快速接入

```python
from xlly_harness.cli.tui.terminal import build_terminal_session

session = build_terminal_session()          # 自动探测
session.start()
while True:
    ev = session.read_event(0.06)
    ...
session.stop()
```

显式覆盖：`XLLY_TUI_BACKEND=auto|dumb|posix|windows-vt|windows-msvcrt|termux`，
`XLLY_TUI_MOUSE=off|click|hover`，`XLLY_TUI_PASTE=raw|bracketed`，
`XLLY_TUI_OSC52=on|off`。

## 新增一种终端

1. 在 `capabilities.py` 的 profile 探测里加环境判据（如新的 `TERM_PROGRAM`）；
2. 声明该 profile 的默认能力（鼠标/粘贴/OSC52/通知/图片协议等）；
3. 若协议与现有 Windows/POSIX 相同，只加 profile/能力即可；
4. 若不同，新增 `xxx.py` 实现 `TerminalAdapter`，在 `registry.py` 注册；
5. 用 `testing.FakeTerminalAdapter` 同一套契约测试 + 真 PTY 冒烟验证；
6. 在文档/交付说明中如实标注“已测/未验证”。

## 当前状态（2026-10-21）

- 已有：接口/事件/能力探测、ANSI 序列、dumb 降级、legacy 兼容、
  Windows VT/POSIX/Termux/msvcrt 包装适配器；剪贴板/原生 picker/通知/外部
  打开服务已从 `tui_loop.py` 抽出；App `/doctor` 展示终端能力；
- App `run()` 的生命周期、输入读取、绘制、尺寸已改走 `TerminalSession`
  （start/stop/read_event/draw/size）；键盘字节解码在 `terminal/input.py`，
  有状态读循环/拆包/吞残段在 `terminal/readers.py`，Windows/POSIX 低层
  控制台调用在 `windows_console.py`/`posix_console.py`。多行终端粘贴按
  capability 开启 DEC 2004 并整段插入，不会把换行当 Enter 发送；
  适配器 `read_event()` 还会先报告尺寸变化（不依赖 SIGWINCH）；
  App 的编辑器/语音等外部程序入口已改用 `TerminalSession.suspend()/resume()`。
  终端配置支持 `[tui] backend/mouse/paste/osc52/notify`，环境变量优先；
  adapter.start() 会把 mouse/bracketed_paste 能力落到终端，配置能真正生效；
  剪贴板实现（Win32/clip.exe/PowerShell/xclip/OSC52）已整体迁入
  `services/clipboard.py`，`tui_loop` 只保留兼容别名。
  适配器已持有 `InputState` 并直接走 reader（Windows VT 共享旧 Terminal
  的读取线程/队列，POSIX 仅在拿到真实 fileno 时使用），真 ConPTY 已回归；
  备用屏/raw mode/VT 输入/尺寸/鼠标/光标/差分绘制均已抽到 `host.py`，
  旧 `Terminal` 只保留兼容委托。下一步跑 POSIX 真 PTY CI。
