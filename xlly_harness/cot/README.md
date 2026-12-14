# `xlly_harness/cot` —— CoT 提取器（步骤 / 摘要 / 关键词 / 是否含绝对化措辞 / 复杂度）。

> 本说明由 `scripts/gen_dir_readmes.py（本文件位于 .eval-20261020/lead/，可复制进 scripts/）` 于 2026-10-20 自动生成（只读源码：模块 docstring / 文件清单 / import 图）。
> 目的：让接手的人先知道「这个目录负责什么、从哪进、依赖谁」；细节以源码与 `xlly-harness/docs/ai/` 为准。
> 可以手工改写本文件并去掉本段「自动生成」标记——生成器不会覆盖已存在的 README.md。

## 职责

CoT 提取器（步骤 / 摘要 / 关键词 / 是否含绝对化措辞 / 复杂度）。

## 文件清单（3 个）

| 文件 | 行数 | 作用（docstring 首行） |
|---|---|---|
| `__init__.py` | 0 | — |
| `extractor.py` | 51 | CoT 提取器（步骤 / 摘要 / 关键词 / 是否含绝对化措辞 / 复杂度）。 |
| `store.py` | 54 | — |

## 对外入口 / 主要符号（静态）

- 类：无（或非 Python 目录）
- 顶层函数 13 个；代表：`bump`、`complexity`、`conn`、`count`、`db_path`、`has_absolutes`、`insert`、`keywords`、`prune`、`qhash`、`recent`、`steps`、`summary`

## 依赖方向

- 本目录不属于 `xlly_harness` 包内子包（或为脚本/文档/测试目录），包内 import 图不适用；见目录内源码与调用方。

## 相关测试

- `tests/data_root_test.py`

## 开发提示

- 数据根由 `config.XLLY_DATA` / `config.ROOT_DIR` 决定；不要在模块里写死盘符或 `~/.xlly_harness`。
- 错误处理优先接入 `quiet.note()`，库代码不打 `print`；吞异常要留可观测线索。
- 改动前先读根目录 `xlly.md` / `xlly-harness/AGENTS.md` 的硬约束与 `xlly-harness/docs/ai/` 的生成事实表。
- 本目录共 3 个 Python 文件、约 105 行；改完跑 `python tests/run_quick.py`（离线快组）。

---

*生成器只做静态摘要（不含代码细节与密钥）；如与源码冲突，以源码为准。*
