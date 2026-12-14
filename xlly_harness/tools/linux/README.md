# `xlly_harness/tools/linux` —— Linux 桌面能力的平台工具（Linux 上才加载）。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

Linux 桌面能力的平台工具（Linux 上才加载）。

## 文件清单（3 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 13 | Linux 桌面工具子包。 |
| `desktop.py` | 670 | Linux 桌面操作（X11 / Wayland 双路，自动选）。 |
| `netdiag.py` | 188 | Linux 网络诊断：路由跟踪 / 端口连通性 / 路由表 / ARP / 网卡地址。 |

## 对外入口 / 主要符号（静态）

- 类：无（或非 Python 目录）
- 顶层函数 19 个；代表：`_desktop_env`、`_distro`、`_first_need`、`_is_linux`、`_need`、`_run`、`_session_type`、`lin_app`、`lin_clip`、`lin_dbus`、`lin_detect`、`lin_keyboard`、`lin_lock`、`lin_mouse`、`lin_netdiag` …

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`agent`、`agents`、`agents_lang`、`batch`、`boot`、`ckg`、`cli`、`goal_mode`、`growth`、`knowledge`、`llm`、`memory` …
- 被这些子包 import：`agent`、`agents`、`agents_lang`、`arch`、`batch`、`boot`、`capabilities`、`cli`、`growth`、`llm`、`mcp`、`safety` …

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 3 个 Python 文件、约 871 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
