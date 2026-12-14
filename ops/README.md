# ops/ 运维工具说明（2026-09-30 从 PC 工作目录迁入）

> 维护备注：2026-10-20（test-auditor）复核：原三张子目录表与当前目录一致，保留原文；补充见文末「0.34 复核补充」。

## deploy/ — 部署与维护
| 文件 | 用途 |
|---|---|
| deploy.py | 在 PC 上打包 xlly_harness/tests/run_tests.sh/pyproject.toml（排除 __pycache__），生成 pkg.tar 待推送 |
| restart.sh | 重启服务：杀 daemon/server → nohup xlly-daemon → pgrep + /health 验证。用法：`run-as com.termux sh /data/local/tmp/restart.sh`（需先 adb push） |
| fix_scrollback.sh | termux.properties 追加 terminal-transcript-rows=20000（已执行过，留档备用） |

## verify/ — 验证与诊断
| 文件 | 用途 |
|---|---|
| finHO.sh | 全量回归：compileall + smoke 17 + behavior 31 + upgrade_scan（接手第一步跑的就是它） |
| check_device_ver.sh | 核对设备三处版本号（pyproject/__init__/运行时 import） |
| verify_backup.sh | 验证备份包条目数/无 pycache/关键文件在位 |
| verify_runtime.sh | 输出 agent 位置 + 运行时实际加载路径证据 |
| run_behavior.sh / run_selfcheck.sh | 单跑行为测试 / 12 项自检（不经 fho.sh 全量） |
| dump_window.sh | dump token_stats 最近窗口（缓存命中率排查） |
| test_status.sh / chk_rc.py | 状态栏对账 / reasoning_content 规则单测 |
| probe_backup.sh / probe_cfg.sh / probe_log.sh / probe_runtime.sh / probe_termux.sh | 设备状态探针五件套 |

## pc/ — PC 端工具
| 文件 | 用途 |
|---|---|
| xlly_pc_helper.ps1 | PC 侧辅助程序 |
| gen_pc_bootstrap.py | PC 引导生成器 |
| gen_online_catalog.py | 模型在线目录生成器 |

## 快照
- `src-v0.27.0.tar.gz`：PC 本地源码完整快照（v0.27.0，含 tests/pyproject），已于 2026-12-14 移出仓库索引，仅保留在 Git 历史中。
  需要时从历史提交取回；重建开发环境仍走「解包后改代码 → deploy.py 打包 → adb push → run-as 解包 → finHO.sh 回归」。

## 完整操作手册见仓库根目录 HANDOFF.md


## 0.34 复核补充（2026-10-20，test-auditor）

- 上面三张子目录表已逐项核对，与当前文件**一致**；`src-v0.27.0.tar.gz`（594KB 快照）已于 2026-12-14 移出仓库。
- 本目录根下原有的约 60 个一次性现场脚本/输出（`fix_*.py`、`peek*.py`、`patch_*.py`、`win_fix*.py`、
  `dump.py`、`*_probe.py`、`existing_tools.txt` 等）已于 2026-12-14 移出仓库索引，仅保留在 Git 历史中；
  根目录当前只保留本 README 与 `deploy/`、`verify/`、`pc/` 三个子目录。新工作不要往 `ops/` 根新增脚本
  （长期工具放 `xlly-harness/scripts/` 并登记测试）。
- `HANDOFF.md` 现在位于 `xlly-harness/HANDOFF.md`（0.34 起旧 HANDOFF 归档到 `docs/archive/`），
  原文"仓库根目录 HANDOFF.md"按 harness 根理解。
- `ops/` 不参与快组：无测试直接覆盖本目录；改脚本后至少 `python -m py_compile <file>` 抽查。
