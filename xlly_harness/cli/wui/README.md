# `xlly_harness/cli/wui` —— Web 工作台（wui）的旧 stdlib 实现（当前官方 Web 入口是仓库外 xlly-saas）。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

Web 工作台（wui）的旧 stdlib 实现（当前官方 Web 入口是仓库外 xlly-saas）。

## 文件清单（7 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 22 | wui：XLLY 全屏 TUI（纯 ANSI + Unicode，零依赖）。 |
| `agent_link.py` | 138 | agent_link.py：wui 与真实 agent 的连接层。 |
| `entry.py` | 725 | entry.py：wui 全屏工作台（真实功能版）。 |
| `input_win.py` | 99 | input_win.py：Windows 原生终端的逐键输入（非阻塞轮询）。 |
| `layout.py` | 139 | layout.py：分区布局与 resize 重排。 |
| `renderer.py` | 281 | renderer.py：按能力策略出帧（策略 A / B / C）。 |
| `screen.py` | 473 | screen.py：终端能力探测 + 备用屏/光标控制 + 三档降级判定。 |

## 对外入口 / 主要符号（静态）

- 类：`AppState`、`Capability`、`Layout`、`Renderer`、`Screen`
- 顶层函数 37 个；代表：`_can_probe`、`_char_w`、`_chars`、`_detect_alt_screen`、`_detect_colors`、`_detect_decstbm`、`_detect_term_program`、`_dsr_probe`、`_help_lines`、`_render_blocks`、`_win_console_mode`、`_wrap`、`apply_event`、`backend_base`、`box` …

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`agent`、`agents`、`agents_lang`、`arch`、`batch`、`ckg`、`client`、`goal_mode`、`growth`、`knowledge`、`llm`、`memory` …
- 被这些子包 import：`boot`、`server`、`tools`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 7 个 Python 文件、约 1877 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
