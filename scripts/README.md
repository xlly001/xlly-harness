> 人工维护：2026-10-20（test-auditor）；自动骨架由 Lead 生成后人工校准。

# xlly-harness/scripts —— 开发 / 运维 / 同步 / 打包 / 审计脚本（当前工具与历史遗留混放）

> 本目录**不是** `xlly_harness` 包的一部分（不被业务代码 import，只有部分测试直接 import
> `scripts.xlly_cloud_data_sync` / `scripts.xlly_sync_all`）；它是一堆可直接 `python scripts/xxx.py` 的执行工具。

## 职责（当前工具，按领域）
| 领域 | 文件 | 说明 / 常用参数 |
|---|---|---|
| 跨设备一键 | `xlly_quickstart.py` | 本机体检→设备探测→代码/规则双向同步→数据合并；默认预演，真跑加 `--go`；`--check` / `--only code,data` / `--with-db` / `--keep-going` |
| 手机同步 | `xlly_adb_sync.py` | adb 推/拉代码+规则；`--both --go`，`--list-rules` 离线预演，`--no-rules` 可关 |
| 云端数据 | `xlly_cloud_data_sync.py` | 只推"人的数据"，`--compare` 先看差异、`--to cloud --go` 真推；7 个 SQLite 走 backup 快照 |
| 同步编排 | `xlly_sync_all.py` / `xlly_data_sync.py` / `xlly_sqlite_merge.py` | 四阶段编排（`--list` 可看步骤）、通用数据同步、sqlite 行级并库 |
| 打包 / 部署 | `xlly_pack.py`（`--pass-file`/`--out-dir`/`--with-data`）、`xlly_deploy_cloud.py`（`--dry`）、`build_win_package.py`（`--no-net/--thin`）、`fetch_runtime.py`（`--win/--linux/--mac`）、`xlly_locked.py`、`usb_manifest.py`、`package_rules.py`（打包排除口径 + 跟踪清单唯一来源） | 加密封包/云部署/Windows 绿色版/便携运行时下载 |
| 审计（单一基线源） | `audit_all.py`、`audit_baselines.py`、`orphan_audit.py`、`tool_schema_audit.py`、`config_consumer_audit.py`、`config_registration_audit.py`、`silent_swallow_audit.py`、`portable_path_audit.py`、`audit_project.py`、`audit_platforms.py` | `/audit` 命令与 CI 共用；**基线只在 `audit_baselines.py` 改** |
| 度量 / 报告 | `xlly_history_report.py`（`--days/--json`）、`xlly_cost_digest.py`、`xlly_startup_bench.py`（`--entry/--repeat`）、`xlly_arch_menu.py`（`--from-history/--by-size`）、`xlly_dual_health.py`（`--json`） | xlly.md §3 的"看数入口"就是这些；输出可复现 |
| 文档 / CI | `gen_ai_docs.py`（`--write`/`--check`）、`gen_cli_output_spec_tables.py`、`code_manifest.py`、`ci.sh`、`tui_pty_smoke.py`（`--out/--keep`）、`xlly_py310_scan.py`、`check_platform_safe.py`、`verify_degrade.py` | `gen_ai_docs --check` 是 CI 门禁；改路由/工具/配置后必须重生成 |

## 历史遗留（**当前入口，勿模仿**）
- `tmp-2026-10-03/`、`tmp-2026-10-04/`、`tmp-scan-disk/` 等一次性排障探针目录已于 2026-12-14 移出仓库索引，
  仅保留在 Git 历史中；新工作不要往 tmp 目录加文件，长期工具放本目录根并登记测试。
- 根下仍有部分历史一次性脚本：`test_*.py`（宽度/回复框/编码/resume/history_db 等手工验证）、`verify_*` 旧版、
  `fix_*`/`peek_*`/`patch_*`、`avatar_*`/`demo_width.py`/`model_arena.py` 等实验件；
  `*.bak-*`/`.orig-*` 历史备份已从索引清除并且不入库（见 `.gitignore`）。
- 0.34 的仓库卫生清理只清了 harness 的 runtime/data/pyc；2026-12-14 起 `scripts/tmp-*`、运行态锁与备份副本
  由 `tests/repo_hygiene_test.py` 和 `.gitignore` 共同拦截。

## 怎么跑（真实命令）
```bash
cd C:\xlly\xlly-portable\xlly-harness
python scripts/xlly_quickstart.py --check        # 换设备第一件事（只读）
python scripts/gen_ai_docs.py --check            # 文档事实表与代码一致
python scripts/gen_ai_docs.py --write            # 改完路由/工具/配置后重生成
python scripts/audit_all.py                      # 跑全部审计（/audit 同源）
python scripts/audit_all.py --json               # 机器可读
python scripts/xlly_history_report.py --days 7   # 成本/上下文报告（只读不联网）
bash scripts/ci.sh                               # 本地门禁（POSIX；Windows 上 python3 可能缺）
```
跨设备类脚本默认**预演**，加 `--go` 才真执行（项目铁律：绝不盲覆盖）；缺 adb/ssh 时只如实说明，不假装成功。

## 依赖与平台差异
- 零第三方运行时依赖；adb 用便携 `runtime/platform-tools/adb.exe`（`run_quick.py` 会自动发现并注入 PATH），ssh 用系统客户端。
- `ci.sh`/`sync_project.sh`/`daemon_keeper.sh`/`xlly_instance.sh` 等 `#!/data/data/com.termux/files/usr/bin/bash` 或 bash 脚本只在 POSIX 可用；
  Windows 侧另有 `commit-by-date.ps1`、`_uiatest.ps1`（PowerShell）。
- Termux 下需 `export PATH=$PREFIX/bin:$PATH`（xlly.md 已记录）否则子进程找不到 ssh。

## 相关测试（直接或间接覆盖）
`tests/sync_contract_test.py`（7 库/四阶段）、`sync_all_test.py`、`quickstart_plan_test.py`、`dual_health_test.py`、
`sync_rule_extras_test.py`、`locked_pack_test.py`、`cost_digest_test.py`、`startup_bench_test.py`、
`audit_cli_test.py`（`/audit` 走 `audit_all`）、`static_scan_guard_test.py`、`no_new_deps_test.py`。

## 坑 / 注意事项
1. `gen_ai_docs.py --check` 不过 = CI 失败；生成文件（`docs/ai/FACTS.md`、`API.md`、`TOOLS-INVENTORY.md`）禁止手改。
2. `audit_baselines.py` 是审计基线的单一事实源，改基线要说明原因，否则等于把告警关掉。
3. `xlly_pack.py` 需要口令文件（根仓 `.xlly-key`/`~/.xlly-key`）；口令与 pack 产物都不可入库/外传。
4. 同步三兄弟（quickstart/adb/cloud）默认预演，`--go` 前先 `--compare`/`--list-rules`；冲突落 `_merge-inbox/`，不静默覆盖。
5. `fetch_runtime.py` 会下载运行时（联网、大体积），离线环境跳过。
6. **打包排除口径只改一处**：`package_rules.GENERATED_DOC_DIRS`（当前 `evidence`、`eval`）。
   根仓 `scripts/build.py`、本目录 `build_win_package.py`、`xlly_pack.stage()` 三条链共用；
   新增「测试一跑就重写」的生成物目录时加一项即可，**不要**在单个脚本里另写黑名单。

## 维护提示
新增脚本前先判断是不是一次性：一次性放 `/tmp` 或 `_attic/`，不要进 `scripts/tmp-*`；长期工具再登记进本表与相关测试。
