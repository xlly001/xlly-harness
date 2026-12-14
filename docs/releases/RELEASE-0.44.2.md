# RELEASE 0.44.2（2026-10-27）

> 当前版本：0.44.2 ｜ 类型：补丁（PATCH）｜ 主题：**三本账对齐 + 证据入仓**
> 范围：只改文档、校验脚本与版本位；**不改** `agent/` / `tools/` / `cli/` 业务逻辑。

## 变更摘要

### 对齐

- 根 `README.md`、`docs/status/CI.md`、`docs/security/SECURITY.md`、`docs/architecture/interfaces.md`
  统一 `当前版本：0.44.2（唯一源：xlly-harness/pyproject.toml）`。
- 新增 `docs/README.md`（文档总索引）、`docs/评分报告-2026-10-27.md`（独立只读评估 6.4/10）。
- `docs/status/QUALITY.json` 增 0.44.2 快照；保留 0.34 / 0.35.5 / 0.40.1 / 0.41 历史。
- 历史文档只加"快照"标注，不改正文：项目审计 2026-10-26、REPRODUCTION-0.35.5、
  NEXT-PHASE、满分计划评估意见。

### 修正

- 根 `AGENTS.md` / `HANDOFF.md` / `pyproject.toml` 不再是 0 字节；根 pyproject 只留
  "版本唯一源在 xlly-harness"的注释，不写 version。
- 内核拆分第一刀：新增 `agent/text_signals.py`（163 行），
  `usage_tokens` / `claims_done` / `last_assistant_text` / 退化检测从
  `agent/loop.py` 移出；loop 降到 1,793 行（`run_agent` 仍在 `:693`），
  现有测试经 `_` 别名继续可用。
- 删除 `xlly-harness/AGENTS.md` / `docs/ai/ARCHITECTURE.md` 的
  "Git 仍跟踪 data/secrets.toml"过期断言。
- `docs/guides/RELEASE.md`：删去 `git push`，改为仅本地提交 + 本地 tag；版本检查改为
  五个版本位 + 根 README 当前版本行 + QUALITY.json。
- 新增 `docs/guides/SECURITY-ROTATION.md`（密钥轮换 Runbook，不重写历史）与
  `docs/status/HYGIENE-2026-10-27.md`（备份/产物盘点与留存策略，只读不删）。

### 门禁

- `scripts/check_version.py`：新增根 README / 4 份现行文档 / QUALITY.json 版本校验；
  `<!-- snapshot -->` 豁免历史快照。
- `scripts/check_docs.py`：根 `AGENTS.md` / `HANDOFF.md` 为 0 字节在 `--strict` 下判失败。
- 1.0 门槛：remote CI 作废，改为**本地 clean-room 连续 14 天 + 非作者复核**。

## 门禁结果（如实）

| 判据 | 命令 | 结果 |
|---|---|---|
| 版本一致 | `python scripts/check_version.py` | **未执行**（Shell 通道不可用：`process failed to start`） |
| 文档健康 | `python scripts/check_docs.py --strict` | **未执行** |
| CLI 文档零分叉 | `python scripts/check_cli_docs.py --strict` | **未执行** |
| 快组 254 | `python tests/run_quick.py --strict --offline` | **未执行** |
| 仓库卫生 | `python tests/repo_hygiene_test.py` | **未执行** |
| 平台对齐 | `python tests/platform_concentration_test.py` | **未执行** |
| 凭据扫描 | `python scripts/secret_scan.py` | **未执行** |
| 本地 clean-room | `python scripts/ci_external_sim.py` | **未执行** |
| 源码包 | `python scripts/build.py` | **未执行** |
| 四平台产物 | `xlly-harness/scripts/build_releases.py` | **未执行** |

> 详细说明与"未能复核的 10 项"见 `docs/evidence/0.44.2/README.md`。
> **禁止把上表任何"未执行"改写成"通过"。**

## 平台产物现状

| 平台 | 最新产物 | 状态 |
|---|---|---|
| Windows | `dist/xlly-win-cli-0.44.0-20261025-2335.zip` | 0.44.0；0.44.2 未产出 |
| Linux | `dist/xlly-ubuntu-20261027-1115.xllypkg` | 2026-10-27 产物（内部版本未解包核验） |
| macOS | 无 | 未产出（不冒充） |

## 已知缺口

- 0.44.2 的门禁全部未在本环境复跑；
- Git 历史未重写、密钥轮换未执行；
- macOS / Termux 真机未验证；
- TUI 巨石（5310 / 4284 行）与 `agent/loop.py`（1821 行）未拆。
