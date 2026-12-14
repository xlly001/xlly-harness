# RELEASE 0.44.5（2026-11-01）

> 当前版本：0.44.5 ｜ 类型：补丁（PATCH）｜ 主题：**发布门禁补全（scripts/check_version.py）+ 版本位同步**
> 范围：新增 harness 本地版本一致性门禁脚本；将版本位同步至 0.44.5。**不改**任何业务行为。
> 收口基线：`release/0.44.5 @ 805046a`（继承自 0.44.4）。

## 变更摘要

### 发布门禁补全

- 新增 `scripts/check_version.py`：以 `pyproject.toml` 为唯一事实源，校验 **7 个代码版本位**
  （`__init__.__version__` / `tui_app.VERSION` / `tui_state.VERSION` / `tui_native2` banner /
  `files._BAK_TAG` / `tools/manifest.json` / `pyproject.version`）+ `README.md` 的
  `RELEASE-<ver>.md` 引用存在性 + `docs/evidence/<ver>/README.md` 存在性；纯标准库，退出码
  0 = 一致。补齐了根仓 `scripts/check_version.py` 漏检的 `tui_state.VERSION` 与
  `tools/manifest.json` 两处代码位，与 `tests/version_consistency_test.py` 互补。

### 版本位同步 0.44.5

- 上述 7 处代码版本位 + `README.md` 发布说明引用 + `tui_state.py` 证据路径 docstring 全部升 0.44.5；
  双门禁（`version_consistency_test` + 新增 `check_version`）全绿。

## 门禁结果（如实）

| 判据 | 命令 | 结果 |
|---|---|---|
| 版本门禁（新增） | `python scripts/check_version.py` | **PASS（rc=0）** |
| 版本位一致（既有） | `python tests/version_consistency_test.py` | **PASS** |
| 代码预算棘轮 | `python tests/code_budget_test.py` | **PASS（rc=0）**；覆盖率探针 env-skip |
| 配置/TUI/CLI/学习等套件 | 见 0.44.4 证据 | **沿用**（本版未触碰业务代码） |
| 目标配置绑定 | `goal_config_binding_test` | **环境限制（沿用 0.44.4，非回归）** |
| MCP 编排 | `mcp_orchestrate_test` | **环境限制（沿用 0.44.4，非回归）** |
| Shell 自动 | `shell_auto_test` | **环境限制（沿用 0.44.4，非回归）** |
| TUI 应用 | `tui_app_test` | **环境限制（沿用 0.44.4，非回归）** |

> 详细说明见 `docs/evidence/0.44.5/README.md`。**禁止把"环境限制"改写成"通过"。**

## 平台产物现状

| 平台 | 最新产物 | 状态 |
|---|---|---|
| Windows | 沿用 0.44.0/0.44.2 便携包 | 本环境未重新产出 |
| Linux | 沿用 0.44.2 包 | 本环境未重新产出 |
| macOS | 无 | 未产出（不冒充） |
| Termux | 无 | 未真机验证 |

## 已知缺口

- 本环境未重新构建四平台产物；未做真机（macOS / Termux）验证。
- 真实模型 FULL 套件、remote CI、本地 clean-room 连续 14 天复核：本环境不具备。
- 3 个沙箱环境限制项（见上）需在具备真实文件系统/网络的非沙箱环境复跑确认。
