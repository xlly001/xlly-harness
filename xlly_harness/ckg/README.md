# `xlly_harness/ckg` —— 代码知识图（CKG）：索引与离线查询。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

代码知识图（CKG）：索引与离线查询。

## 文件清单（5 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 31 | CKG —— 项目代码本地向量检索（Code Knowledge Graph）。 |
| `build.py` | 167 | CKG 建库：把源码目录切成块并写入本地向量库。 |
| `chunker.py` | 251 | CKG 代码切块：把源码文件切成「可检索的最小语义单元」。 |
| `query.py` | 144 | CKG 检索：按自然语言/代码片段在本地向量库里找回相关代码块。 |
| `store.py` | 280 | CKG 清单（manifest）与向量作用域（scope）的读写。 |

## 对外入口 / 主要符号（静态）

- 类：无（或非 Python 目录）
- 顶层函数 34 个；代表：`_block_chunks`、`_cap`、`_conn`、`_def_signature`、`_guard`、`_make_chunk`、`_node_end`、`_node_start`、`_python_chunks`、`_skip_dir`、`_split_key`、`_truncate`、`_walk_python`、`build`、`chunks_for_file` …

## 依赖方向（静态，基于 import 图）

- 本目录（子包）import 了：`llm`、`storage`
- 被这些子包 import：`agent`、`cli`、`tools`

## 相关测试

- `tests/ckg_inject_test.py`、`tests/ckg_offline_test.py`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 5 个 Python 文件、约 873 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
