# `xlly_harness/growth` —— 增长/推广类辅助模块（非核心路径）。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

增长/推广类辅助模块（非核心路径）。

## 文件清单（6 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 1 | 自主成长包 |
| `auto_learn.py` | 367 | 自动学习：从 trace / lessons / 对话历史中提炼可复用技能，写入 skills 模块。 |
| `learning_loop.py` | 748 | 学习闭环：让「记下来的经验」真的影响下一次行为。 |
| `queue.py` | 169 | 自主任务队列：把任务排队，xlly 空闲时自己处理。 |
| `reflector.py` | 395 | 反思器：从 trace 提炼经验教训。 |
| `skills.py` | 97 | 技能库适配层：[2026-09-28 升级] 统一到 skills.store（SKILL.md）单一存储。 |

## 对外入口 / 主要符号（静态）

- 类：无（或非 Python 目录）
- 顶层函数 73 个；代表：`_cfg_flags`、`_existing_skill_names`、`_feedback`、`_flag`、`_inject`、`_load`、`_load_log`、`_locked`、`_loop`、`_norm_for_sim`、`_notify_done`、`_recency`、`_remember`、`_run_one`、`_save` …

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`agent`、`skills`、`storage`、`tools`、`trace`、`utils`
- 被这些子包 import：`agent`、`cli`、`server`、`tools`

## 相关测试

- `tests/agents_lang_handoff_test.py`、`tests/atomic_write_test.py`、`tests/failure_loop_e2e_test.py`、`tests/learning_feedback_test.py`、`tests/learning_loop_test.py`、`tests/learning_sink_test.py`、`tests/lesson_lifecycle_test.py`、`tests/p0_regression_test.py`、`tests/queue_verify.py`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 6 个 Python 文件、约 1777 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
