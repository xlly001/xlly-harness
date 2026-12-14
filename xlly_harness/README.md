# `xlly_harness/.` —— XLLY 的 Python 主包：一个可移动的分布式 Agent（CLI/TUI/WebUI 三界面，Windows/Linux/macOS/Termux 四平台）的核心实现。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

XLLY 的 Python 主包：一个可移动的分布式 Agent（CLI/TUI/WebUI 三界面，Windows/Linux/macOS/Termux 四平台）的核心实现。

## 文件清单（23 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 3 | — |
| `activity.py` | 281 | 活动流：把「后台正在发生什么」推到用户眼前。 |
| `balance.py` | 259 | 各平台余额查询：根据 BASE_URL / MODEL 自动识别厂商接口。 |
| `config.py` | 1369 | [2026-09-28 fix] 删除 smart_effort：4 处逐字重复且全项目零调用的死代码。 |
| `config_loader.py` | 1725 | 配置加载/保存。敏感字段独立存 secrets.toml。 |
| `cost.py` | 291 | [2026-10-15] **模块级**引一次 `_qnote`：本轮给 `_load`/`_save` 的兜底路径加了 |
| `daemon.py` | 99 | 命令行发送：把一条消息投给运行中的 XLLY 后端，并打印回复。 |
| `errors.py` | 219 | 统一错误分类与结构化输出（0.28 新增）。 |
| `health.py` | 726 | 行为级自检：验证各子系统"真的能干活"，而不只是"能 import"。 |
| `history.py` | 70 | 旧版 readline 历史（**遗留模块**）。 |
| `hotload.py` | 659 | 热加载内核：让每一轮对话都能自动吃进新功能，不用重启 xlly。 |
| `isolation.py` | 99 | 上下文隔离：保证每一个对话都是独立、干净的上下文。 |
| `keys.py` | 102 | — |
| `logger.py` | 544 | 结构化日志：级别、轮转、内存缓冲、可查询。 |

…另有 9 个文件（用 `ls`/资源管理器查看）。

## 对外入口 / 主要符号（静态）

- 类：`C`、`DetectedKey`、`ModelEntry`、`ToolExecutionError`、`UserInputError`、`XllyError`、`XllySystemError`、`swallow`
- 顶层函数 278 个；代表：`_adb_devices`、`_atomic_write_json`、`_audit_lines`、`_bad`、`_bad_name`、`_bold_numbers`、`_build_providers`、`_cfg`、`_check_backups`、`_check_cache_reuse`、`_check_capabilities`、`_check_config_roundtrip`、`_check_context_accounting`、`_check_cost_digest`、`_check_cross_device` …

## 依赖方向

- 本目录不属于 `xlly_harness` 包内子包（或为脚本/文档/测试目录），包内 import 图不适用；见目录内源码与调用方。

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 23 个 Python 文件、约 9350 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
