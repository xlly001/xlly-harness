# 基线快照 BASELINE-0.28.4（更新前后对照，供后续验证）

记录时间：本次会话 | 采集点：git HEAD `a3f0d78` + 工作区未提交改动

## 1. 版本号
| 项 | 更新前 | 更新后 |
|---|---|---|
| pyproject version | 0.27.1（pyproject.toml.pre-0284） | 0.28.4 |
| git HEAD | 0.28.3（上一提交） | a3f0d78 |
| requirements | bak-udisk-1003-1335 | requirements.txt（+15 行）|

## 2. 变更范围
- 工作区改动：**657 项**（431 文件，+2043 / −62269 行）
- 未跟踪新增：约 220 项（tests/ 45+、scripts/ 90+、ops/ 40+、docs/ 10）
- 删除大头：旧 web/static 前端资源（−6 万行，随「只保留 saas Web」）

## 3. 接口清单（console_scripts）
| 入口 | 变化 |
|---|---|
| xlly-server / xlly | 不变 |
| xlly-fcli | 新增（修 XLLY_UI=fcli 静默回落） |
| xlly-share | 恢复（按 client SDK 重实现） |
| xlly-sched | 新增 |
| xlly-web | 改别名 → server.app:main（原抢 8765 冲突） |
| xlly-daemon / xlly-send | 恢复 |
| xlly-mcp | 新增 |
- packaging：`namespaces=true`；移除失效 `web/static` package-data

## 4. 依赖差异
| 依赖 | 状态 |
|---|---|
| fastapi/uvicorn/websockets | 不变（可选增强） |
| textual | 不变（可选 TUI） |
| pywinauto==0.6.9 | 新增（仅 Win，可选） |
| comtypes==1.4.17 | 新增（仅 Win，可选） |
| pynput==1.8.2 | 新增（仅 Win，可选）|
- 核心仍**零依赖**；缺库自动降级不崩

## 5. 验证基准要点
1. 版本号自检：`pyproject.toml` == 0.28.4，`xlly-server --version`
2. 入口自检：9 个 console_scripts 全部可 `--help`，尤其 xlly-fcli/xlly-web 不抢端口
3. 零依赖自检：不装 requirements 仍可起 repl + server
4. 回归：run_tests.sh（+122 行）全绿；tests/ 新增 45 项
5. 差异复核：`git status --porcelain` 应仅剩预期项，−62269 行须对应 web/static 删除
