# `xlly_harness/utils` —— 通用小工具（无业务状态）。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

通用小工具（无业务状态）。

## 文件清单（5 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 0 | — |
| `ansi.py` | 21 | ANSI 颜色常量。 |
| `io.py` | 154 | JSON/TOML 通用读写（带备份 + 原子写）。 |
| `os_compat.py` | 380 | 跨平台兼容层（唯一收口）。 |

## 对外入口 / 主要符号（静态）

- 类：无（或非 Python 目录）
- 顶层函数 29 个；代表：`_windows_console_width`、`append_text`、`c256`、`char_w`、`cut`、`decode_bytes`、`dw`、`enable_windows_vt`、`ensure_adb_on_path`、`find_adb`、`get_temp_dir`、`get_terminal_size`、`get_terminal_width`、`init`、`is_android` …

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`platforms`
- 被这些子包 import：`agent`、`agents_lang`、`capabilities`、`cli`、`events`、`goal_mode`、`growth`、`llm`、`perception`、`persona`、`server`、`skills` …

## 相关测试

- `tests/adb_discovery_test.py`、`tests/atomic_write_guard_test.py`、`tests/atomic_write_test.py`、`tests/env_parse_guard_test.py`、`tests/p0_regression_test.py`、`tests/shell_quote_test.py`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 5 个 Python 文件、约 584 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
