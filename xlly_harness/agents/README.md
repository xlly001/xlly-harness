# `xlly_harness/agents` —— 多 Agent 协作：专家团、编排器、自动领航、引擎单写者锁。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

多 Agent 协作：专家团、编排器、自动领航、引擎单写者锁。

## 文件清单（9 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 1 | agents 包 |
| `autopilot.py` | 1049 | 目标级自编排：拆解 -> 执行 -> 验证 -> 重试 -> 落盘续跑。 |
| `engine_lock.py` | 246 | 引擎单写者锁：/goal /team 这类长跑引擎同一时刻只允许一个实例。 |
| `expert_registry.py` | 208 | 专家注册表（Expert Registry）。 |
| `orchestrator.py` | 551 | 子 agent 编排：并行、流水线、专家团底层。 |
| `roles.py` | 97 | — |
| `shared_context.py` | 136 | 专家团共享上下文（Shared Context）。 |
| `team_engine.py` | 552 | 专家团调度引擎（Expert Team Mode）。 |
| `teams.py` | 97 | 专家团：预定义协作小组，每个成员一个角色。 |

## 对外入口 / 主要符号（静态）

- 类：`Budget`、`ExpertTeam`、`SharedContext`
- 顶层函数 82 个；代表：`_act`、`_alive`、`_blocked`、`_budget_blocked`、`_call_verifier`、`_cfg_int`、`_cfg_mod`、`_clear_line`、`_clear_line_locked`、`_clip`、`_default_planner`、`_default_runner`、`_default_verifier`、`_dep_context`、`_digest_budget` …

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`goal_mode`、`llm`、`tools`
- 被这些子包 import：`arch`、`cli`、`events`、`goal_mode`、`server`、`tools`、`workflow`

## 相关测试

- `tests/agents_lang_caps_test.py`、`tests/agents_lang_discovery_test.py`、`tests/agents_lang_handoff_test.py`、`tests/agents_lang_identity_test.py`、`tests/agents_lang_reliable_test.py`、`tests/agents_lang_test.py`、`tests/agents_lang_tls_test.py`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 9 个 Python 文件、约 2937 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
