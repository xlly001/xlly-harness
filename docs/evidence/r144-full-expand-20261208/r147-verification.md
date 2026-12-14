# R147 工作区对账与 provider 空配置验证（2026-12-08）

## A. 工作区真实行为

`python tests/workspace_files_test.py` 全绿，覆盖根/子目录、隐藏与噪音过滤、
dirs-first、5 类越界、非目录、二进制/文本、图片 raw、分块 offset。

## B. 静态契约正负自测

`node tests/workspace-contract-check.test.mjs`：9/9 通过。

首版负向对照曾有一项“抽掉 commonpath 必须红”失败：`String.replace` 只替换
第一处，实际改到了前面的 preview_file，而不是 list_files。已限定 list_files
函数区间，并增加“负例确实改掉目标调用”断言。

`node tests/web-alignment.test.mjs`：285/285。
`node tests/run-all.mjs`：13/13 个测试文件通过，EXIT=0。
`web/` 下 `npm run typecheck`：EXIT=0。

## C. provider 空配置

RED：`config_provider_empty_test.py` 4 项失败：

- `{}`：KeyError openai
- `provider=openai` 缺段：KeyError openai
- ollama 缺段：KeyError ollama
- ollama 空段：KeyError base_url

修复后 13 项断言全绿。

`goal_config_binding_test.py`：

- 空 XLLY_DATA（无 config.toml、无内置 fixture 的旧行为）：6 通过 / 1 失败，
  KeyError openai；修复 provider 后 9/0。
- 内置最小 agent fixture 后空根：19/19。
- 真实便携根：19/19。
- 手工最小 config.toml 对照：19/19（未读取/复制任何密钥）。

## D. 其他 Python 验证（均 EXIT=0）

- compileall
- manifest_test（QUICK 576 + FULL 9）
- ai_docs_test（gen_ai_docs --write 后）
- code_budget / layering（852 文件，35 种 / 59 条）
- platform_concentration（852 文件 / 121 命中 / 新增 0）
- no_new_deps / static_scan_guard
- config_toml_parse / config_knobs / config_hot_reload（51 tests）
- cli_subcommands（66 项）/ cli_run

## E. 未改的红项

- `check_launchers_test`：未提交 0.46.0 版本位与根文档 0.45.2 冲突，未改。
- `tool_scheduler_test`：append_file 已在 R143-L1 新风险表为 caution，
  旧断言仍要求未登记 critical；未改测试或风险等级，留 owner 裁决。