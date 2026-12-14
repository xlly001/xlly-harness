# `xlly_harness/web/static` —— 旧 WebUI 静态资源（非当前官方 Web 入口）。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

旧 WebUI 静态资源（非当前官方 Web 入口）。

## 文件清单（13 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `app.js` | 997 | — |
| `common.js` | 51 | — |
| `events.html` | 103 | — |
| `index.html` | 550 | — |
| `logs.html` | 175 | — |
| `manage.html` | 376 | — |
| `manifest.json` | 50 | — |
| `markdown.js` | 39 | — |
| `notify.js` | 34 | — |
| `schedule.html` | 202 | — |
| `style.css` | 1575 | — |
| `traces.html` | 95 | — |
| `workflows.html` | 106 | — |

## 对外入口 / 主要符号（静态）

- 类：无（或非 Python 目录）
- 顶层函数：无（或非 Python 目录）

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`agent`、`events`、`llm`、`persona`、`server`、`skills`、`storage`、`tools`、`trace`、`workflow`
- 被这些子包 import：（无）

## 相关测试

- `tests/static_scan_guard_test.py`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
