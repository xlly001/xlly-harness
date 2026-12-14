# 证据 0.44.7（2026-11-03）

> 本版发布的验证证据。全量快组与关键三界面/工具链门禁如下；未跑到的项如实标注。

## 1. 全量快组

- 最近一次全量：**335 套件全部通过（exit 0）**，耗时合计 ≈825.2s（第 90 刀，
  `run_quick --strict`）。
- 发版前新增 3 个套件（`read_lines_test` 及本周期余量），已单独验证；**本版发版时
  未再重跑 335+ 全量**（如需可 `python tests/run_quick.py --strict` 复跑）。
- 仅 2 处设计内 `[skip-env]`：`import_all_modules_test`（缺可选依赖）、
  `quality_gate_test`（本检出无脚本）。

## 2. 关键门禁（本轮全部单独跑过）

- 版本位：`python scripts/check_version.py` —— 7 代码位 + 发布说明 + 证据文档一致。
- 工具清单：585+ → **593** 工具，`tool_audit` 全绿；`manifest_test` /
  `tools_core_test` / `tool_schema_lean_test` 全绿。
- 静态守卫：`static_scan_guard_test` / `code_budget_test` 全绿
  （registry.execute ≤120 行、模块文件 ≤1200 行、未接线候选 ≤ 基线）。
- 评测门禁：`eval_gate_test`（主动 100%、记忆 P≥0.90/R=1.0/hit@1=100%/MRR=1.0、
  压缩补回后 100%）。
- 文档：`ai_docs_test`、`cli_output_spec_doc_test`、`cli_ui_spec_test` 全绿。

## 3. 三界面契约（xlly-saas）

- `node tests/web-alignment.test.mjs`：**68/68 通过**（含工具/记忆/压缩/LLM 可靠性/
  fleet/续跑/记忆召回等新面板）。
- `node tests/density.test.mjs` 通过；`npm run typecheck` 通过；前端用例 11/11；
  `npm run build` 成功。

## 4. 新能力工具（本版新增）自测

`apply_patch`（8 组）/ `repo_map`（4）/ `git_snapshot`（4）/ `verify_change`（4）/
`run_single_test`（4）/ `code_symbols`（4）/ `read_symbol`（4）/ `find_symbol`（4）/
`read_lines`（4）/ `review_change`（4）/ `context_pack`（4）—— 全部离线单测通过；
无第三方运行时依赖。

## 5. 发行包（0.44.7 实产）

- `dist/releases-0.44.7/`：7 个产物，`SHA256SUMS` **7/7 校验通过**。
- Linux 安装器 59.2 MiB（内嵌 CPython 3.12：ELF、`libpython3.12.so`、pip、
  site-packages）；macOS 27.7 MiB（Mach-O + libpython dylib）；Termux 7.7 MiB
  （系统 python，如实提示 `pkg install python`）；Windows zip 85.3 MiB /
  setup.cmd 116.7 MiB；源码包 20.4 MiB（干净环境冒烟 76/76）。
- 校验方式：解出安装器内 base64 载荷 -> tar 列表确认
  `runtime/python/bin/python3` 与 `xlly-harness/xlly_harness` 同时存在；
  `posix.tar.gz` 与 Linux 自包含载荷一致。

## 6. 已知边界

- 全量 338 套件尚未在本版重新跑完（见 §1），发布后建议补跑一次。
- 真模型慢组（`--full`）本版未跑（会花钱，按需执行）。
- Linux/macOS 载荷结构已校验，但**本机为 Windows，未在真实 Linux/macOS 上跑
  安装流程**（不冒充）。
