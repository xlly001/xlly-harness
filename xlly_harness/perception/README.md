# `xlly_harness/perception` —— 屏幕/视觉感知工具层。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

屏幕/视觉感知工具层。

## 文件清单（4 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 1 | — |
| `classifier.py` | 79 | 通知分类：验证码 / 重要 / 垃圾 / 普通。 |
| `notify_watch.py` | 173 | 通知监听主循环。 |
| `store.py` | 58 | 通知去重：同一通知只处理一次。 |

## 对外入口 / 主要符号（静态）

- 类：无（或非 Python 目录）
- 顶层函数 20 个；代表：`_clip`、`_handle_one`、`_hash`、`_list_notifications`、`_load`、`_loop`、`_record`、`_save`、`_tick`、`_toast`、`_tts`、`_vibrate`、`classify`、`is_new`、`is_running` …

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`utils`
- 被这些子包 import：`boot`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 4 个 Python 文件、约 311 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
