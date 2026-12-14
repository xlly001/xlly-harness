# 贡献指南 CONTRIBUTING.md（D7.5 bus factor）

> 适用：xlly-harness 仓库。规则对应满分开发计划 D7 与 ADR-0001~0005。

## 一、铁律（违反即打回）

1. **不做 demo 壳**：功能必须全链路可用（非只有界面/壳）；未完成不得声称完成
   （AGENTS.md 硬约束，评审以证据文件为准）。
2. **同一文件同一时刻只一人写**：动文件前 `git status --porcelain` 检查他人未提交变更；
   他人重构区（当前：cli/tui_*.py、cli/slash_commands.py、tools/registry.py、config*.py、
   agent/、boot/、tests/tui_*）未交接前不得并行改。
3. **只降不升的棘轮**：`tests/static_scan_guard_test.py`（孤儿/吞异常/空结果/盘外路径）、
   `tests/no_new_cycles_test.py`（循环白名单只减不增）、`tests/code_budget_test.py`（行数）。
4. **凭据零入库**：任何 key/token/口令/网关令牌不提交；新配置入口必须走脱敏。
5. **先搬后改、默认行为逐字节不变**：重构不改变既有行为，除非 ADR 记录决策。

## 二、提交流程

1. 建分支：`git checkout -b feat/xxx`（或 fix/docs）。
2. 改代码 + 写/改测试 + 写证据（`docs/evidence/`）或 ADR。
3. 本地门禁（PR 模板的验证清单全勾）：
   ```powershell
   python tests/layering_test.py; python tests/no_new_cycles_test.py
   python tests/static_scan_guard_test.py; python scripts/check_docs.py
   python scripts/check_version.py  # 若动版本
   python tests/run_quick.py --strict --offline  # 快组（改动影响面相关时）
   ```
4. 开 PR（用 `.github/PULL_REQUEST_TEMPLATE.md`），等至少 1 人评审。
5. main 受保护：不允许直接 push（GitHub 管理员开启 branch protection）。

## 三、分层与依赖（D7.3）

- 允许 DAG：`cli→client→server→agent→modes/arch→tools→storage/safety/platforms`；
- `tools` 禁止 import `cli`/`boot`（含函数内延迟 import，`layering_test.py` 守护）；
- 新文件必须能过 `python tests/layering_test.py` 与 `no_new_cycles_test.py`。

## 四、命令与工具注册（D7.2）

- 新命令：登记 `xlly_harness/cli/commands/registry.py`（name/别名/参数/UI/needs_server），
  执行仍走既有 dispatch（迁移中，见 registry.py 头注释）。
- 新工具：走 `tools/registry.py` 注册 + 权限闸门；网络类工具必须过 egress 白名单登记。

## 五、发布（D7.5）

- 完整流程见 `docs/guides/RELEASE.md`；版本单一源 `pyproject.toml`；
- 每版本：CHANGELOG 一节 + 证据报告 + 门禁复跑 + tag + 回滚演练；
- 第二人复现记录存 `docs/status/REPRODUCTION-*.md`。

## 六、问题归属

- 存量红项与归属：`docs/status/CI.md`（新红一律阻止合入）。
- 质量看板：`scripts/score.py` → `docs/status/QUALITY.json`（每版本更新）。
