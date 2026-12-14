# 能力 × 平台矩阵（D1.5）

> 口径：**real** = 本机（Windows）实跑验证，有证据链接；**simulated** = 内核/离线/桩路径验证，非真机链路；**未验证** = 该平台该能力尚无真机证据（等 E3 真人测试）。
> 四平台：Windows / macOS / Linux / Android（Termux）。

## 矩阵

| 能力 | Windows | macOS | Linux | Android(Termux) | 证据链接 |
|---|---|---|---|---|---|
| CLI 唯一入口 `python -m xlly_harness.cli.repl`（12 子命令） | real | 未验证 | 未验证 | 未验证 | `docs/evidence/D6-产品可用性-2026-10-23.md` |
| 会话新建 / `--session` 恢复续聊 | real | 未验证 | 未验证 | 未验证 | `docs/evidence/D2-核心能力-2026-10-23.md`；`docs/evidence/portability/PORTABILITY.json` |
| 数据双向同步（谁新谁赢 + 冲突留档） | real | 未验证 | 未验证 | 未验证 | `docs/evidence/sync/SUMMARY-20.json`；`scripts/sync_verify.py` |
| 冲突落盘 `.conflict-*`（两边不丢） | real | 未验证 | 未验证 | 未验证 | `scripts/sync_verify.py` 场景 5/14 |
| 机器专属文件不动（config/secrets/lock/sock） | real | 未验证 | 未验证 | 未验证 | `scripts/sync_verify.py` 场景 8 |
| SQLite 组整体同步（db + -wal/-shm 不拆） | real | 未验证 | 未验证 | 未验证 | `scripts/sync_verify.py` 场景 9/10 |
| 便携接力：A 建会话 → U 盘 → B 恢复继续 | real | 未验证 | 未验证 | 未验证 | `docs/evidence/portability/PORTABILITY.json`；`scripts/demo_portability.py` |
| agents_lang 9 kind 互通（hello/ping/status/notify/task/reply/progress/cancel/handoff） | real | 未验证 | 未验证 | 未验证 | `docs/evidence/distributed/DISTRIBUTED-9KIND.json`；`tests/distributed_interop_test.py` |
| 任务委托 → 异步结果回收（task/reply 链） | real | 未验证 | 未验证 | 未验证 | `tests/distributed_interop_test.py` T3 |
| handoff 交接包 build/validate + 消息互通 | real | 未验证 | 未验证 | 未验证 | `tests/distributed_interop_test.py` T4 |
| 签名 HMAC / 名册白名单 / 陌生人 403 / 错签名 401 | real | 未验证 | 未验证 | 未验证 | `tests/distributed_interop_test.py` T5 |
| 限流令牌桶（per_min 超配拒绝） | real | 未验证 | 未验证 | 未验证 | `tests/distributed_interop_test.py` T5 |
| TLS 固定指纹（缺失证书安全失败，不静默明文） | real | 未验证 | 未验证 | 未验证 | `tests/distributed_interop_test.py` T5 |
| 分布式默认全关（discovery/fleet/远程步数） | real | 未验证 | 未验证 | 未验证 | `xlly_harness/agents_lang/README.md` |
| 打包校验 `build.py --verify` | real | 未验证 | 未验证 | 未验证 | `docs/evidence/D6-产品可用性-2026-10-23.md` |
| 升级/回滚演练（migrate / upgrade_test） | real | 未验证 | 未验证 | 未验证 | `docs/evidence/D6-产品可用性-2026-10-23.md` |
| 冷启动新用户（cold_start_test） | real | 未验证 | 未验证 | 未验证 | `docs/evidence/D6-产品可用性-2026-10-23.md` |
| 数据随盘（U 盘/移动硬盘整体接力） | real | 未验证 | 未验证 | 未验证 | `docs/evidence/portability/PORTABILITY.json` |
| 手机 adb 同步（产品路径 `xlly_data_sync.py`） | real | 未验证 | 未验证 | simulated | `scripts/xlly_data_sync.py`（需 adb 真机，未接真机） |

## 未验证项声明

- macOS / Linux / Android(Termux) 三平台的实跑证据**均为未验证**：现有环境无真机。
  - 内核层（协议/同步/CLI）跨平台单源，但平台启动器、路径语义、Termux 环境差异需真机确认。
  - Android 行：`xlly_data_sync.py` 的 adb 路径存在（simulated，manifest 逻辑），真机接力待 E3 真人执行。
- 判据 D1.5 要求"空格填未验证"：上表按此口径，**不虚构真机证据**。
- 待办：E3 10 人测试包执行后，按实跑结果回填本矩阵（保留本次快照版本）。

## 关联

- 定位与差异化：`docs/product/POSITIONING.md`（D1.1）。
- 同步语义：`scripts/xlly_data_sync.py`（产品引擎）/ `scripts/sync_verify.py`（验收实现，语义对齐）。
- 协议：`xlly_harness/agents_lang/`（README 12 模块说明）。
