# RELEASE 0.44.1（2026-10-27）

> 当前版本：0.44.1 ｜ 类型：补丁（PATCH）
> 说明：本版此前只在 `CHANGELOG.md` 的 Unreleased 段落累计记录，现补一份逐版说明。
> 门禁：**未在本文件生成时复跑**；历史记录引用的 `_t_run_254.txt` / `_t_g1.txt` 不在仓库内，见 `docs/evidence/0.44.2/README.md` 的"证据缺口"。

## 变更摘要

### TUI

- 首启 UX 6 条：未配置 Key 的状态行提示、`/connect` 输入掩码、失败显示真实原因、Key 写入目标提示、401 文案改指 `/connect`、帮助文案去掉硬编码"34 项"。
- `/diff` 改动审查（只读 `/v1/git/diff`，拒绝走最近一轮 `turn_snapshot`，没有快照就明确拒绝）。
- `/jobs` 后台任务面板（列表/输出尾部/二次确认终止）。
- `/rewind` 统一回退/回滚时间线（对话 + 文件快照三选一，回滚前 dry-run 预览）。
- 输入卫生：半截鼠标/CSI 残段不再进入输入框；设置面板筛选前先洗 filter。

### MCP

- stdio 服务在 stdin EOF 后正确退出（原来 EOF 返回 `None` 导致空转 CPU 100%）。
- 新增 `tests/mcp_server_test.py`：initialize / tools/list / 未知工具 / resources + 真 stdio e2e。

### 内核与预算

- 单轮硬 token 预算（`TURN_TOKEN_BUDGET`，默认 0=关）。
- 自编排层按本轮总账收口（剩余 pending 标 `skipped`，不谎报 done）。
- 删除 `agent/self_orchestration.py` 里重复的 `_call_loop`，off 分支复用 `core.dispatch.call_loop`。

### 修复

- Windows ACL 复核把完整性标签误判为继承权限（E: 低完整性卷上 `secret_perm_test` 必红）。
- `tui_app.VERSION` 0.44.0 → 0.44.1；`tui_loop.py` 5320 → 5310（棘轮同步下调）。

## 已知缺口

- 全量门禁在 0.44.1 上的原始日志未入仓；
- macOS / Termux 未真机验证；
- Git 历史与密钥轮换未处理（见 `docs/security/SECURITY.md`）。
