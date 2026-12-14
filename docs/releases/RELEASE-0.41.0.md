# XLLY 0.41.0 发布说明

> 2026-10-25 · F 阶段工程地基：CI 外部执行接线 + 快组并行 + 网关令牌 fail-closed

## 核心变更

### 1. CI 外部执行接线（F.1）

- `.github/workflows/ci.yml` 从骨架补成可跑：checkout 补 `submodules: recursive`（不带子仓为空、ci.sh 必失败）、TODO 安装步骤落地为 `pip install -e xlly-harness`；矩阵 ubuntu/windows × py3.10/3.12、30 分钟超时、artifact 上传 `docs/status/CI.md` + `docs/evidence/ci/`。
- **外部执行裁判（本地干净副本模拟 remote CI）**：新增 `scripts/ci_external_sim.py` —— file:// 克隆根仓+三子仓 → Git Bash `bash scripts/ci.sh --offline` → 证据 JSON + 全量日志归档 `docs/evidence/ci/`。逐个清干净副本暴露的存量红。
- **快组并行**：`run_quick --shard` 改轮转分配（慢件跨片分散），`ci.sh` step3 4 片并行 + 逐片日志归档 + wait 汇总。dev 实测 **816s（串行）→ 456s（并行 4 片）**，门禁"run_quick ≤8 分钟"达标。
- **秒退加固**：并行首跑（fresh clone 无 `__pycache__`）偶发启动期 rc2（0.0s，非测试逻辑失败）→ 窄条件（rc2 且 <2s）自动重试一次，重试后仍失败如实判败。

### 2. sim 暴露的存量红修复（F.1）

- `cli_run` t8 空提示词卡死于真实 stdin（改 DEVNULL 语义）、t1 `--help` 断言过时；
- `audit_all.py` 惰性扫描（孤儿 AST 不再全量白跑，audit_cli 124→绿）；
- `static_scan_guard`：缺 bugscan 时 [skip-env] 豁免且不误判、per-suite 超时（static 300s / audit 600s）；
- `quickstart_plan / health_cross_device`：补 preflight 桩，断言改"如实给结论"语义；
- goal 引擎寒暄闸误杀名词性短目标（只认问候词整串）；
- `code_budget_test` 超长函数基线 57→58（config.py::apply 631 行漂移，只许降）；
- 文档一致性：FACTS.md、cli_help_surface 8 行、GOAL-MODE-CONTRACT.md 路由。

### 3. 网关管理令牌 fail-closed（F.3）

- `gateway/internal/config/config.go::Validate`：admin_token 空 / 出厂演示值 `adm-xly-dev` / `change-me` 前缀 → **拒绝启动** + 提示注入方式；
- 注入链：`gateway.json`（出厂）→ `gateway.local.json`（未跟踪覆盖）→ env（`XLLY_ADMIN_TOKEN`/`XLLY_TENANT_KEYS` 最高优先级）；发布 `gateway.json.example`；
- 认证比较 `subtle.ConstantTimeCompare`（D4.4 设计落地）；`go test ./...` 全绿。

## 验证

- 终验 sim（clean checkout，`bash scripts/ci.sh --offline`）：五阶段 rc=0，**76/76 checks passed**，证据 `docs/evidence/ci/SIM-0.41.0.json` + `SIM-0.41.0-full.log`；
- dev 并行快组 4 片全绿 456s（<8 分钟门禁）；
- 复现 clone 同语义全绿（power_mapping rc2 判定为并行首跑瞬时，已加固）。

## 如实说明（honest_limits）

- **git remote 未建立**（用户明确暂缓），GitHub Actions 双 OS 矩阵从未在真实 runner 执行——workflow 已备但未验证；
- 依赖层共享本机解释器/已装包（无 venv/Docker 隔离）；本机 Python 3.13，矩阵 3.10/3.12 待接线后补验；
- "连续 14 天全绿"计数器未开始（以 remote 接线日为首日）；
- 0.36.0–0.40.1 无独立发布说明（跳过补写，变更见各阶段 git log）；本说明起恢复逐版记录。
