# XLLY 文档索引

> 事实源是代码和测试。旧 HANDOFF、历史设计稿、`.bak-*` 不再作为 AI 或开发的事实来源。
> 本文只做**导航**；数量、路由、工具等易漂移事实以 `ai/FACTS.md` 和代码为准。

## 0. 快速入口

| 想找什么 | 去哪 |
|---|---|
| 项目怎么启动 / 怎么跑测试 | [`../README.md`](../README.md) |
| 跨根仓 / Harness / SaaS 的统一 Code Wiki | 完整便携工作区中的父仓路径 `docs/CODE-WIKI.md`；独立 checkout 本子仓时不包含该文件，故不设越仓链接 |
| AI 每次请求注入的项目规则 | [`../AGENTS.md`](../AGENTS.md) |
| 当前阶段状态与发布索引 | [`../HANDOFF.md`](../HANDOFF.md) |
| AI 事实、架构、三界面/四平台/分布式 | [`ai/`](ai/)（从 `ai/ARCHITECTURE.md` 开始） |
| 行为契约（改代码前先读） | [`contracts/`](contracts/) |
| 使用/平台/同步指南 | [`guides/`](guides/) |
| 发布说明与历史验收 | [`releases/`](releases/) |
| 设计稿、复盘、研究 | [`design/`](design/) |
| 生成的工具清单 | [`reference/TOOLS-INVENTORY.md`](reference/TOOLS-INVENTORY.md) |
| 生成的工具矩阵 | [`reference/TOOLS-MANIFEST.md`](reference/TOOLS-MANIFEST.md) |
| 评测对比与复盘数据 | [`eval/`](eval/) |
| 发布/门禁证据（含移植说明） | [`evidence/`](evidence/) |
| 产品定位与能力矩阵 | [`product/`](product/) |
| 状态快照（JSON） | [`status/`](status/) |
| 历史归档（仅追溯） | [`archive/`](archive/) |
| **新架构剩余开发交接** | [`handoff/next_arch_remaining_handoff.md`](handoff/next_arch_remaining_handoff.md) |
| **TUI 缺口审计与市场对比（2026-10-26）** | [`design/ui/TUI-GAP-2026-10-26.md`](design/ui/TUI-GAP-2026-10-26.md) |
| **Superagent 并发内核契约（2026-11-07）** | 父仓 `docs/architecture/superagent-contract-2026-11-07.md`（**不在本仓库内**，故不给相对链接；单独 checkout 本仓时该文件不存在） |

## 1. 目录结构

```text
docs/
├── README.md                 # 本索引（唯一入口）
├── ai/                       # AI 文档：架构/界面/平台/协议/配置/测试（含生成文件）
├── contracts/                # 行为契约，受测试保护；改行为必须同步改
├── design/                   # 设计稿、复盘、研究（按主题再分）
│   ├── arch/                 # 推理架构/模式层/union 设计
│   ├── agents-lang/          # 设备间协议与 distributed 设计
│   ├── platform/             # 四平台能力与适配
│   ├── ui/                   # TUI / Web UI 设计
│   ├── plans/                # 跨平台/长期计划
│   └── research/             # 调研、成本决策、复盘
├── guides/                   # 使用说明、便携部署、三端同步
├── releases/                 # RELEASE-*、AUDIT、UPGRADE、BASELINE、按日问题复盘
├── reference/                # 生成清单（TOOLS-INVENTORY / TOOLS-MANIFEST）
├── eval/                     # P1 对 Pn 的逐日评测对比
├── evidence/                 # 发布/门禁证据（按版本号分目录；含移植说明）
├── handoff/                  # 新架构交接与开发门禁流程
├── product/                  # 产品定位、能力矩阵
├── status/                   # 机器可读状态快照（JSON）
├── shots/                    # 截图 / 视觉基线
└── archive/                  # 历史归档（旧 HANDOFF、CMDS、根目录备份）
```

> 根目录暂存（**未归位**，2026-11-09 盘点）：`cost_decision.md`（生成残留，
> 权威副本在 `design/research/cost_decision.md`）、`report.md`、
> `pcl2-investigation-prompt.md`、`设计-TUI模型设置与选择重构-20261028.md`。

## 2. AI 文档（`ai/`）

| 文件 | 用途 | 来源 |
|---|---|---|
| [`ai/ARCHITECTURE.md`](ai/ARCHITECTURE.md) | 模块、启动链、请求链、数据流 | 代码 |
| [`ai/UIS.md`](ai/UIS.md) | CLI/TUI/WebUI 三界面矩阵 | 代码 |
| [`ai/PLATFORMS.md`](ai/PLATFORMS.md) | Windows/Linux/macOS/Termux 四平台矩阵 | 代码 |
| [`ai/DISTRIBUTED.md`](ai/DISTRIBUTED.md) | 设备身份、协议、发现、编队、接力 | 代码 |
| [`ai/API.md`](ai/API.md) | 去重路由索引 | 生成 |
| [`ai/TOOLS.md`](ai/TOOLS.md) | 工具注册/常驻集/解锁 | 代码 |
| [`ai/CONFIG.md`](ai/CONFIG.md) | 配置项、数据根、预设 | 代码 |
| [`ai/MODELS.md`](ai/MODELS.md) | **模型子系统**：provider/model/key 结构、判定规则、Web/TUI 接口契约、排错与扩展 | 代码 |
| [`ai/TESTS.md`](ai/TESTS.md) | 回归套件、PTY、沙箱 | 代码 |
| [`ai/SYNC.md`](ai/SYNC.md) | 三端 U盘/手机/云 同步顺序与安全边界 | 代码 |
| [`ai/TUI.md`](ai/TUI.md) | 当前 TUI 结构、按键、菜单、配色 | 代码 |
| [`ai/FACTS.md`](ai/FACTS.md) | 代码事实表（数量/清单） | 生成 |
| [`ai/NEXT-PHASE.md`](ai/NEXT-PHASE.md) | 下一阶段路线图 | 规划 |
| [`ai/NEXT-PHASE-0.36.md`](ai/NEXT-PHASE-0.36.md) | 0.36 阶段路线图（历史规划） | 规划 |
| [`ai/TEAM.md`](ai/TEAM.md) | 多人协作分工与 owner 约定 | 约定 |

## 3. 行为契约（`contracts/`）

| 文件 | 说明 |
|---|---|
| [`contracts/CLI-OUTPUT-SPEC.md`](contracts/CLI-OUTPUT-SPEC.md) | 颜色/字形/版式契约，受 `tests/cli_output_spec_doc_test.py` 保护 |
| [`contracts/GOAL-MODE-CONTRACT.md`](contracts/GOAL-MODE-CONTRACT.md) | 目标模式状态机/配置/端点契约，受 `tests/goal_contract_doc_test.py` 保护 |
| [`contracts/GOAL-MODE-STATUS.md`](contracts/GOAL-MODE-STATUS.md) | 目标模式一页速查（与契约/代码同真） |
| [`contracts/SELFCHECK-AGENT-CONTRACT.md`](contracts/SELFCHECK-AGENT-CONTRACT.md) | 自检 Agent 行为契约 |
| [`contracts/TUI-USER-TEST.md`](contracts/TUI-USER-TEST.md) | TUI 验收用例 |

## 4. 使用指南（`guides/`）

| 文件 | 说明 |
|---|---|
| [`guides/PORTABLE.md`](guides/PORTABLE.md) | 便携 U 盘部署、运行时、四平台启动 |
| [`guides/README-使用说明.md`](guides/README-使用说明.md) | 面向使用者的中文说明 |
| [`guides/README_CROSS_PLATFORM.md`](guides/README_CROSS_PLATFORM.md) | 跨平台差异与入口 |
| [`guides/AI_FIXER_GUIDE.md`](guides/AI_FIXER_GUIDE.md) | AI 修复工作流（历史指南） |
| [`guides/README-XLLY.txt`](guides/README-XLLY.txt) | 纯文本快速上手（随包分发） |
| [`guides/三端同步.md`](guides/三端同步.md) | U 盘/手机/云 同步流程与边界 |
| [`guides/SETTINGS_AUDIT_20261026.md`](guides/SETTINGS_AUDIT_20261026.md) | 设置项接线审计（2026-10-26） |

## 5. 设计、复盘与研究（`design/`）

### 5.1 架构（`design/arch/`）

[arch_layer_spec](design/arch/arch_layer_spec.md) ·
[arch_xlly_design](design/arch/arch_xlly_design.md) ·
[arch_cascade_design](design/arch/arch_cascade_design.md) ·
[arch_frugal_design](design/arch/arch_frugal_design.md) ·
[arch_port_design](design/arch/arch_port_design.md) ·
[arch_probe_design](design/arch/arch_probe_design.md) ·
[DUAL_TRACK_ARCH](design/arch/DUAL_TRACK_ARCH.md) ·
[union_agent_prompts](design/arch/union_agent_prompts.md) ·
[union_arch_design](design/arch/union_arch_design.md) ·
[union_runtime_architecture](design/arch/union_runtime_architecture.md) ·
[xlly_next_arch（架构图）](design/arch/xlly_next_arch.md) ·
[xlly_next_arch（HTML）](design/arch/xlly_next_arch.html)

### 5.2 设备间协议（`design/agents-lang/`）

[agents_lang_design](design/agents-lang/agents_lang_design.md) ·
[agents_lang_v2_design](design/agents-lang/agents_lang_v2_design.md)

### 5.3 平台（`design/platform/`）

[PLATFORM_ADAPTER_REFACTOR](design/platform/PLATFORM_ADAPTER_REFACTOR.md) ·
[LINUX_DESKTOP_CAPABILITIES](design/platform/LINUX_DESKTOP_CAPABILITIES.md) ·
[MACOS_CAPABILITIES](design/platform/MACOS_CAPABILITIES.md) ·
[MACOS_SECURITY](design/platform/MACOS_SECURITY.md) ·
[WIN_TOOL_ECOSYSTEM](design/platform/WIN_TOOL_ECOSYSTEM.md) ·
[WIN_TOOL_GAP](design/platform/WIN_TOOL_GAP.md) ·
[X11_WAYLAND_COMPAT](design/platform/X11_WAYLAND_COMPAT.md)

### 5.4 界面设计（`design/ui/`）

[SAAS_UI_UPGRADE_PLAN](design/ui/SAAS_UI_UPGRADE_PLAN.md) ·
[TUI-REDESIGN](design/ui/TUI-REDESIGN.md) ·
[UI_FRAMEWORK](design/ui/UI_FRAMEWORK.md) ·
[TUI-模型设置重构-20261028](design/ui/TUI-模型设置重构-20261028.md) ·
[TUI-GAP-2026-10-26](design/ui/TUI-GAP-2026-10-26.md) ·
[TUI-UX-AUDIT-2026-10-27](design/ui/TUI-UX-AUDIT-2026-10-27.md) ·
[TUI-DIALOG-WIDTH](design/ui/TUI-DIALOG-WIDTH.md) ·
[TUI-RENDER-BIND](design/ui/TUI-RENDER-BIND.md)

### 5.5 计划（`design/plans/`）

[PLAN_MULTIPLATFORM_AGENT](design/plans/PLAN_MULTIPLATFORM_AGENT.md)

### 5.6 运维与数据（`design/ops/`）

[DATA-BACKUP](design/ops/DATA-BACKUP.md)

### 5.7 研究与复盘（`design/research/`）

[RESEARCH](design/research/RESEARCH.md) ·
[token_economy_research](design/research/token_economy_research.md) ·
[cost_decision](design/research/cost_decision.md) ·
[ROUTER_POSTMORTEM](design/research/ROUTER_POSTMORTEM.md) ·
[goal-mode-diagnosis-20261018](design/research/goal-mode-diagnosis-20261018.md)

## 6. 发布与验收（`releases/`）

| 文件 | 说明 |
|---|---|
| [`releases/RELEASE-0.45.2.md`](releases/RELEASE-0.45.2.md) | 最新发布说明（TUI 两条线收口 + 水位压回 + 门禁接入） |
| [`evidence/0.45.2/README.md`](evidence/0.45.2/README.md) | 0.45.2 产物与门禁证据（2026-11-08 重打终版，基线 `ebfa14e`；含取文件机制与判据边界） |
| [`releases/RELEASE-0.45.1.md`](releases/RELEASE-0.45.1.md) | 0.45.1（三笔修复 + 版本位收口） |
| [`releases/RELEASE-0.45.0.md`](releases/RELEASE-0.45.0.md) | 0.45.0（TUI 全量收口 + 会话隔离 + 版本位收口） |
| [`releases/RELEASE-0.44.7.md`](releases/RELEASE-0.44.7.md) ～ [`releases/RELEASE-0.35.5.md`](releases/RELEASE-0.35.5.md) | 历史版本发布说明 |
| [`releases/RELEASE-0.35.4.md`](releases/RELEASE-0.35.4.md) | 目标模式回归引擎 |
| [`releases/RELEASE-0.35.3.md`](releases/RELEASE-0.35.3.md) | 小屏侧栏不打开 |
| [`releases/RELEASE-0.35.2.md`](releases/RELEASE-0.35.2.md) | 模型切换/大屏侧栏/设置扩展 |
| [`releases/RELEASE-0.35.1.md`](releases/RELEASE-0.35.1.md) | 侧栏详情修复 |
| [`releases/RELEASE-0.35.0.md`](releases/RELEASE-0.35.0.md) | TUI 模块化 + 弹窗体系 |
| [`releases/RELEASE-0.44.6.md`](releases/RELEASE-0.44.6.md) ～ [`releases/RELEASE-0.44.1.md`](releases/RELEASE-0.44.1.md) | 0.44 系列（0.44.3 缺失，未归档） |
| [`releases/RELEASE-0.42.0.md`](releases/RELEASE-0.42.0.md) | 0.42.0 |
| [`releases/RELEASE-0.41.2.md`](releases/RELEASE-0.41.2.md) ～ [`releases/RELEASE-0.41.0.md`](releases/RELEASE-0.41.0.md) | 0.41 系列 |
| `releases/RELEASE-0.29.0.md` ～ `releases/RELEASE-0.34.2.md` | 历史版本发布说明 |
| `releases/2026-10-22-*.md`、`releases/2026-10-23-断连根因.md` | 按日问题复盘（命令补齐/侧栏/自适应/自重启/阈值/断连） |
| [`releases/AUDIT-0.34.md`](releases/AUDIT-0.34.md) | 0.34 逐条验收实测（含可复跑命令） |
| [`releases/UPGRADE-0.28.1.md`](releases/UPGRADE-0.28.1.md) ～ [`UPGRADE-0.28.4`](releases/UPGRADE-0.28.4.md) | 0.28 升级记录 |
| [`releases/BASELINE-0.28.4.md`](releases/BASELINE-0.28.4.md) | 0.28.4 基线快照 |
| [`releases/ITERATION-0.28.md`](releases/ITERATION-0.28.md) | 0.28 迭代记录 |

## 7. 生成清单（`reference/`）

| 文件 | 说明 |
|---|---|
| [`reference/TOOLS-INVENTORY.md`](reference/TOOLS-INVENTORY.md) | 全部工具清单（`@tool` AST 生成，禁止手改） |
| [`reference/TOOLS-MANIFEST.md`](reference/TOOLS-MANIFEST.md) | 工具矩阵（`tool_audit.py` + `gen_tools_docs.py` 生成，禁止手改） |

## 8. 历史归档（`archive/`）

仅用于追溯，不作为事实源，也不进入 AI 上下文：

- `archive/README.md`：归档说明
- `archive/CMDS/`：一次会话的交付快照（原根目录 `CMDS/`）
- 旧 `HANDOFF.md` / `HANDOFF-*`、`PROJECT_REPORT.md`、`SOURCE_README.md`
- 旧 TUI GAP/设计稿、`.bak-*` 备份
- `archive/root-backups/`：从根目录清理出的文档备份

## 9. 维护约定

1. **新文档按主题归位**：行为契约 → `contracts/`；使用指南 → `guides/`；设计/复盘 → `design/<主题>/`；发布/验收 → `releases/`；历史 → `archive/`。
2. **生成文件禁止手改**：`ai/FACTS.md`、`ai/API.md`、`reference/TOOLS-INVENTORY.md`
   由 `scripts/gen_ai_docs.py` 生成；`reference/TOOLS-MANIFEST.md` 由 `tool_audit.py` →
   `gen_tools_docs.py` 生成。重生成顺序不可颠倒：`tool_audit` → `gen_tools_docs` →
   `gen_ai_docs`（顺序错会导致 `ai_docs_test` 逐字节比对失败）。
3. **事实不抄两份**：数量/路由/工具/平台矩阵只引用生成文件或代码，手写文档只做解释与链接。
4. **契约与代码同改**：改 `contracts/` 覆盖的行为，必须同步改测试与代码；`contracts/*` 有对应测试保护。
5. **相对链接**：文档内互相引用用相对路径，并在提交前跑死链检查。
6. **归档不进事实链**：`archive/` 里的内容可以过时，引用时必须注明“历史”。

## 10. 校验命令

```bash
python scripts/gen_ai_docs.py --write   # 更新 ai/FACTS.md、ai/API.md、reference/TOOLS-INVENTORY.md
python scripts/gen_ai_docs.py --check   # 漂移即失败
python tests/ai_docs_test.py             # 文档存在性/死链/生成一致性
python tests/cli_output_spec_doc_test.py # CLI 输出契约
python tests/goal_contract_doc_test.py   # 目标模式契约
python tests/run_quick.py --list --strict # 套件总量与清单漂移
python tests/repo_hygiene_test.py        # 敏感/运行态路径不入索引
```

> 注：文档健康检查脚本 `scripts/check_docs.py` 位于**便携根**（本目录 `xlly-harness/` 的上一级），
> 不在本仓库 `xlly-harness/scripts/` 下。检查断链 / 0 字节 / 写死盘符 / 过期文档 /
> **裸行号引用**（`foo.py` 后面直接跟 `:123`、未绑提交的写法，只认 `文件::符号 (@<短提交>:行号)`），
> 裸行号走「基线 + 只降不升」：`... check_docs.py --bare-lines`（基线
> `docs/spec-ledger/bare-lines-baseline.json`，放宽必须改基线让放宽本身成为可审计的 diff）。
> 扫描范围**排除整个 `20xx-xx-xx/**` 日期工作区**（含 `work/` 与 `outputs/`）与任意
> `outputs/` 运行产物：证据转录里的裸行号本来就是原貌，不参与基线；排除范围扩大导致的
> 基线下调不算放宽阈值。
> 扫描根是整个便携根，**md 总数不写死**：它会随 `2026-*/` 日期工作区与 `outputs/` 持续增长，
> 任何人引用当日常读数都会立刻过期。本目录（`xlly-harness/docs/`）2026-11-10 实测 147 个。
> 跳过含 `archive`、`data`、`runtime`、`handoff`、`dist` 等段落的目录。
> 计数与检查同源，命令原文（在便携根执行）：
> `runtime/winpython/python.exe -c "import sys;sys.path.insert(0,'scripts');import check_docs as c;from pathlib import Path;items=list(c._iter_md(Path('.').resolve()));print(len(items), sum(1 for p,rel in items if len(rel.parts)>2 and rel.parts[0]=='xlly-harness' and rel.parts[1]=='docs'))"`
> → 当日读数 `147`（第二个数限定在本目录，相对稳定）；第一个数（全仓 md 总数）会随
> `2026-*/` 工作区增长，**不写死、勿引为常量**，需要时现场跑一次。
> 从便携根执行：`runtime/winpython/python.exe scripts/check_docs.py --strict`。
> 本仓库内的生成一致性与存在性仍由上面两条 `gen_ai_docs.py --check` 与
> `tests/ai_docs_test.py` 承担（`check_docs.py` 不做逐字节比对）。

## 11. 迁移对照（旧路径 → 新路径）

| 旧路径 | 新路径 |
|---|---|
| `RELEASE-*.md`（根目录） | `releases/RELEASE-*.md` |
| `docs/CLI-OUTPUT-SPEC.md` | `contracts/CLI-OUTPUT-SPEC.md` |
| `docs/GOAL-MODE-CONTRACT.md` / `GOAL-MODE-STATUS.md` | `contracts/GOAL-MODE-CONTRACT.md` / `contracts/GOAL-MODE-STATUS.md` |
| `docs/TUI-USER-TEST.md` | `contracts/TUI-USER-TEST.md` |
| `docs/TOOLS-INVENTORY.md` | `reference/TOOLS-INVENTORY.md` |
| `docs/agents_lang*.md` | `design/agents-lang/agents_lang*.md` |
| `docs/arch_*.md` / `union_*.md` / `DUAL_TRACK_ARCH.md` | `design/arch/` |
| `docs/PLATFORM_*` / `MACOS_*` / `WIN_TOOL_*` / `X11_*` / `LINUX_*` | `design/platform/` |
| `docs/TUI-REDESIGN.md` / `UI_FRAMEWORK.md` / `SAAS_UI_UPGRADE_PLAN.md` | `design/ui/` |
| `docs/PLAN_MULTIPLATFORM_AGENT.md` | `design/plans/` |
| `docs/RESEARCH.md` / `token_economy_research.md` / `cost_decision.md` / `ROUTER_POSTMORTEM.md` / `goal-mode-diagnosis-*.md` | `design/research/` |
| `docs/AUDIT-*.md` / `UPGRADE-*.md` / `BASELINE-*.md` / `ITERATION-*.md` | `releases/` |
| `PORTABLE.md` / `README-使用说明.md` / `README_CROSS_PLATFORM.md` / `AI_FIXER_GUIDE.md`（根目录） | `guides/` |
| 根目录 `HANDOFF-OTG.md` / `HANDOFF-PLATFORM.md` / `PROJECT_REPORT.md` / `SOURCE_README.md` | `archive/`（与归档版本相同，根目录副本已删） |
| 根目录 `CMDS/` | `archive/CMDS/` |
| `docs/CLI-TO-SAAS.md` | `archive/CLI-TO-SAAS.md` |

## 12. 其他目录

| 目录 | 内容 | 入口 |
|---|---|---|
| `eval/` | P1 对 Pn 的逐日评测对比（2026-10-25 ～ 2026-11-10；含 `tui_viewport_20261110/`） | 任一 `p1_vs_pn_*.md` |
| `evidence/` | 发布/门禁证据，按版本号分目录；另含 distributed / portability / sync / i18n / TUI 证据与 G4/G5 记录 | `evidence/0.45.2/README.md` |
| `handoff/` | 新架构交接与开发门禁流程 | `handoff/next_arch_dev_workflow.md` |
| `product/` | 产品定位与能力矩阵 | `product/POSITIONING.md`、`product/CAPABILITY-MATRIX.md` |
| `status/` | 机器可读状态快照 + 当日高风险清单 | `status/EVAL-0.35.5.json`、`status/HIGH-RISK-2026-11-10.md` |
