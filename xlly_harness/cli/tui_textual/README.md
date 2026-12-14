# `xlly_harness/cli/tui_textual` —— Textual 框架的实验性 TUI（遗留实现，非默认入口）。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

Textual 框架的实验性 TUI（遗留实现，非默认入口）。

## 文件清单（3 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 5 | 高级 TUI（Textual 全屏）——仅 Windows/Linux/macOS。 |
| `__main__.py` | 5 | `python -m xlly_harness.cli.tui_textual` 的入口。 |
| `app.py` | 193 | Textual 全屏 TUI（双轨升级 · 轨道一）。 |

## 对外入口 / 主要符号（静态）

- 类：`Sidebar`、`XllyTUI`
- 顶层函数 2 个；代表：`_get`、`_post`

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`agent`、`agents`、`agents_lang`、`arch`、`batch`、`ckg`、`client`、`goal_mode`、`growth`、`knowledge`、`llm`、`memory` …
- 被这些子包 import：`boot`、`server`、`tools`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 3 个 Python 文件、约 203 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
