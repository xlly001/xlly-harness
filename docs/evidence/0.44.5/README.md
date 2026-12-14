# 门禁证据 · XLLY Harness 0.44.5（2026-11-01）

> 唯一源版本：`xlly-harness/pyproject.toml` → `0.44.5`
> 收口基线：`release/0.44.5 @ 805046a`（继承自 0.44.4）
> 运行环境：WinPython 3.12.8（`runtime/winpython/python.exe`）；`XLLY_DATA` 指向临时目录，不读写真实 `data/` 与密钥。

## 一、本版改动清单（可复核）

| 文件 | 关键改动 | 行为是否变化 |
|---|---|---|
| `scripts/check_version.py`（新增） | harness 本地版本单一源校验门禁：覆盖 7 代码版本位 + README RELEASE 引用 + evidence 文档存在性；stdlib only；rc 0/1 | 纯工具链，不参与运行 |
| 版本位 7 处 | pyproject / `__init__.__version__` / `tui_app.VERSION` / `tui_state.VERSION` / `tui_native2` banner / `files._BAK_TAG` / `tools/manifest.json` → `0.44.5` | 版本一致 |
| `README.md` | 发布说明引用 RELEASE-0.44.4 → RELEASE-0.44.5 | 文档引用 |
| `tui_state.py` docstring | 证据路径 `docs/evidence/0.44.4` → `docs/evidence/0.44.5` | 注释，不影响运行 |

## 二、门禁实跑结果（如实）

| 判据 / 测试 | 命令 | 结果 |
|---|---|---|
| 版本门禁（新增） | `python scripts/check_version.py` | **PASS（rc=0）**：7 代码位 + RELEASE 引用 + evidence 文档全一致 |
| 版本位一致（既有） | `python tests/version_consistency_test.py` | **PASS** |
| 代码预算棘轮 | `python tests/code_budget_test.py` | **PASS（rc=0）**；覆盖率探针 env-skip |
| 配置 / TUI / CLI / 学习等套件 | 见 0.44.4 证据 | **沿用**：本版未触碰业务代码，同代码同结论 |
| 导入无新环 | `no_new_cycles_test` | **PASS**（新增脚本仅 import 标准库，不成环） |

### 覆盖率探针 env-skip（如实记录，不计入 FAILS）

同 0.44.4：沙箱子进程缺 `uuid` 标准库，`code_budget_test` 识别并判 `env_exempt`，rc 仍为 0。

### 环境限制项（沿用 0.44.4 结论，非本版回归）

本版仅新增脚本与版本字面量 bump，未触碰业务代码。0.44.4 的 3 个沙箱环境失败
（`goal_config_binding` 挂起 / `mcp_orchestrate` sqlite / `shell_auto` C:\ 权限）+ `tui_app_test`
超时，在本版代码未变的前提下维持"非回归"结论，不在本环境冒充通过。

## 三、可回滚性

- 所有改动集中在 `release/0.44.5` 分支的单次提交；`git revert <commit>` 即可整体回退。
- 新增 `scripts/check_version.py` 为纯工具链，删除不影响运行；版本位 bump 为字面量同步，回滚后
  跑 `version_consistency_test` 即知版本是否漂移。

## 四、未执行 / 受限项（不冒充通过）

- 平台产物（Windows/Linux/macOS/Termux 真机构建与实测）本环境未产出，沿用 RELEASE-0.44.5 说明。
- 真实模型 FULL 套件、remote CI、本地 clean-room 连续 14 天复核：本环境不具备，依 ADR 不冒充。

<!-- allow-drive: 历史记录/证据需引用真实盘符路径，显式豁免 check_docs 的盘符扫描 -->
