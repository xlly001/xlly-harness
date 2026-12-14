# 数据根（`data/`）备份与 manifest

> 状态：已实现并实测（2026-11-09）。代码：`xlly_harness/data_backup.py`；
> CLI：`scripts/backup_data.py`；测试：`tests/data_backup_test.py`。
> 本文件解释设计与判据，数量/路由等易漂移事实仍以代码与生成文件为准。

## 1. 为什么补这一块

`xlly_harness/tools/self_upgrade.py` 的 `copytree` 只备 **代码仓** `xlly-harness/`，
且显式排除 `.git`、`*.db`、`secrets.toml`、`runtime`、`logs`。所以便携根
`data/` 下的会话、`history.db`、lessons、上传件、goal 账本**没有任何自动备份**，
盘上只有两份人工 tar（10-02、10-22）；`data/backups/<ts>-auto-edit` 快照没有
manifest，「文件数是否与记录一致」无从比对，只能验目录结构。

本模块与代码快照备份是**两件独立的事**：不改 `self_upgrade.py` 的既有语义，
新增能力单独接入，互不调用。

## 2. 数据分类（实测口径，2026-11-09，882 文件 / 15,812,724 字节）

### 2.1 纳入备份（不可再生优先）

| 类别 | 文件数 | 字节 | 说明 |
|---|---:|---:|---|
| `uploads/` | 6 | 5,003,554 | 用户上传件，**不可再生** |
| 根目录（含 10 个 `*.db`） | 65 | 4,549,248 | `history.db`、`rag.db`、`events.db` 等 |
| `sessions/` | 40 | 3,140,608 | 会话记录，**不可再生** |
| `traces/` | 100 | 1,051,001 | 轮次追踪，排障依据 |
| `tasks/` | 56 | 526,459 | 任务/待办 |
| `turn_snapshots/` | 54 | 350,753 | 回合快照 |
| `self_orchestration/` | 12 | 207,725 | 编排记录 |
| `goals/` | 139 | 150,881 | 目标账本 |
| `goal_runs/` | 115 | 148,032 | 目标运行记录 |
| `skills/` | 51 | 143,811 | 本地技能 |
| `plugins/` | 13 | 135,659 | 插件状态 |
| `goal_runlogs/` | 106 | 122,640 | 目标日志 |
| `goal_states/` | 68 | 118,250 | 目标状态 |
| 其余（eval/recordings/reports/journal/…） | 50 | 约 76 KB | 见 manifest 逐文件清单 |

### 2.2 明确不纳入（manifest 逐条记录原因）

| 目录/文件 | 原因 |
|---|---|
| `backup_data/`（本模块输出根） | **防自我嵌套**；备份的备份会指数膨胀 |
| `backups/`、`_archive_*`、`backup_tui/` | 已有快照/归档，属「备份的备份」 |
| `_merge-inbox/` | 云端同步暂存包（大量 `.db` 快照），非活数据 |
| `logs/`、`log/`、`*.log`、`*.log.*` | 运行日志，可再生 |
| `tool_out/`、`ctx-cache/`、`tmp/`、`*.tmp`、`*.part` | 缓存/临时产物，可再生 |
| `__pycache__/`、`.pytest_cache/`、`.mypy_cache/`、`.ruff_cache/` | 缓存 |
| `android/` | Android UI dump 诊断产物 |
| `node_modules/`、`.git/` | 依赖/版本库内部数据 |
| `*.db-wal`、`*.db-shm`、`*.db-journal` | 数据库统一走一致性快照，不单独抄 sidecar |
| `*.tar`、`*.tar.gz`、`*.tgz`、`*.zip`、`*.pyc`、`embed_cache.json` | 归档/字节码/可再生缓存 |

策略是**包含式默认 + 显式排除**：新目录默认会被备到，避免「悄悄漏备」；
每次排除都写进 manifest（`excluded_dirs` / `excluded_files`）。

### 2.3 密钥（`secrets.toml` 等）

`secrets.toml`、`secrets.toml.bak-*`、`vault.enc`、`vault.meta`、`.xlly-key`
**默认不进快照**，但会在 manifest 的 `secrets.excluded` 里逐个点名并写原因。

选择「排除」而不是「备份后加密/限权」的理由：

1. 零第三方依赖约束下，标准库只能做 Base64/异或这类**假加密**，比明文更危险
   （给人「已加密」的错觉）；
2. 把密钥复制到第二个明文目录会扩大暴露面，且备份目录可能被整盘拷走；
3. 密钥可由各平台重新签发/重新登录恢复，不属于「丢了就不可再生」的数据。

还原后需手工补回密钥文件；manifest 的 `secrets.restore_note` 会提示这一点。

## 3. 备份产物

```text
<data_root>/backup_data/
  LATEST.txt                     # 最近一份成功备份（名称/时间/文件数）
  state.json                     # 健康状态 running/ok/failed（TUI/CLI 横幅读它）
  data-YYYYmmdd-HHMMSS/
    manifest.json                # 审计事实源
    snapshot/                    # 与数据根同构的镜像
      ...（逐文件）
```

- **位置**：默认 `<data_root>/backup_data`，可用 `--dest` / `XLLY_DATA_BACKUP_DIR` 覆盖；
  与 `data/backups`（代码快照）分开。
- **全量镜像**：`mode=full`、`layout=mirror`、`compression=none`。
  选择不压缩：标准库压缩（zip/gzip）会引入「解压才可校验」的第二层故障，
  且当前体量（15.08 MiB）压缩收益有限；以后体量上来再议。
- **命名**：`data-YYYYmmdd-HHMMSS`，同秒冲突加 `-2`…`-99`。
- **写序**：先写 `_partial.flag` → 拷贝 → 校验 → 写 `manifest.json` → 删 flag →
  只有 `status=complete` 才更新 `LATEST.txt`。中途崩溃的目录会留下 flag，
  不会被当成成功备份。
- **原子写**：所有文件走同目录 tmp + `os.fsync` + `os.replace`（沿用
  `utils/io.py` 的落盘纪律）。

### 3.1 触发条件（"自动"到底靠什么触发）

| 场景 | 会不会自动备份 | 说明 |
|---|---|---|
| daemon 运行且 `XLLY_DATA_BACKUP_AUTO=1` | 会 | 启动时查一次；之后每 60 轮看门狗循环（约 8s/轮，合计 ≈8 分钟）再判一次 |
| daemon 运行但未设 AUTO | 不会 | 默认关闭；启动横幅会持续提示"从未备份" |
| 只用 TUI / 只跑 CLI（daemon 不运行） | **不会** | 没有内置定时器；只能手动跑 CLI，或把 daemon 跑起来 |

- 间隔：`XLLY_DATA_BACKUP_INTERVAL_HOURS`（浮点，默认 24；≤0 或非法按 24）。
- 判据是"距上次**成功**备份的时间"，不是固定闹钟；重启或短时间多次启动
  不会连续备份。
- 最坏触发延迟 ≈ 8 分钟轮询粒度 + 一次备份耗时；若 daemon 在备份中被杀，
  `state.json` 的 `running` 超过 1 小时会按 `failed`（进程中断）报出。

> 口径：这不是"数据有备份"，而是"**daemon 跑过、且启用 AUTO 的部署**才有
> 自动备份"。只用 TUI/CLI 的部署必须手动跑
> `python scripts/backup_data.py backup`；启动横幅会如实提示当前状态。

## 4. manifest 字段

每份备份一个 `manifest.json`（`schema=xlly.data_backup/1`）：

| 字段 | 内容 |
|---|---|
| `status` | `complete` / `failed` |
| `generated_at` / `generated_at_epoch` | 生成时间（本地 ISO / Unix 秒） |
| `source_root` / `backup_dir` | 源数据根 / 本次备份目录 |
| `mode` / `layout` / `compression` | `full` / `mirror` / `none` |
| `selection_policy` | 纳入口径 + 全部排除规则及原因 |
| `secrets` | 是否纳入、被排除的密钥清单、原因、还原提示 |
| `sqlite` | 一致性方法说明 + 数据库清单 |
| `counts` | 文件数/字节数/数据库数/排除数/失败数/警告数 |
| `files[]` | 逐文件：`path`、`bytes`、`sha256`、`method`、`mtime`、`consistent`；数据库另带 `source_bytes`、`copy_attempts` |
| `excluded_dirs[]` / `excluded_files[]` | 每条排除的路径与原因（文件排除另带原字节数） |
| `warnings[]` / `failures[]` | 非致命告警 / 显式失败项 |
| `verify` | **生成后回读校验**：`ok`、`checked`、`missing`、`mismatched`、`extra`、`database_integrity` |

`verify_backup()` 可随时重读 manifest 重新校验；`ok` 还要求 manifest 本身
`status=complete`，避免「目录看着全、其实半截」。

## 5. SQLite 一致性

不直接逐字节抄 `*.db`（WAL 里可能有未回放事务），也不使用
`mode=ro` + `Connection.backup()` —— 实测后者会给 WAL 库在**源目录**补建
0 字节 `-wal`（SQLite 读 WAL 需要共享内存），违反「不碰现有数据」。

实现（`_sqlite_snapshot`）：

1. 只读拷贝主库，外加**已存在**的 `-wal` / `-journal`（跳过易失的 `-shm`）；
2. 在**副本**上 `PRAGMA journal_mode=DELETE`，回放 WAL 并清除 sidecar；
3. 拷贝前后对比源库指纹（size + mtime_ns），发现并发写入则重试，最多 3 次；
   仍变化则记 `warnings`（快照仍是合法一致性状态，但可能滞后一个事务）；
4. 快照始终是**自包含单文件**，`bytes/sha256` 按回放后的文件计算。

实测 WAL 回放效果（源字节 → 快照字节）：`rag.db` 24,576 → 1,216,512；
`memory_graph.db` 4,096 → 53,248；`history.db` 1,150,976 → 1,167,360；
`episodic.db` 159,744 → 188,416；`vectors.db` 303,104 → 323,584。

快照失败时退化为 `db + -wal + -shm + -journal` 原样拷贝，manifest 标记
`method=raw_copy`、`consistent=false`，并写 `warnings`；**不会静默跳过**。
`user_model.recovered.db` 源文件本身就是 0 字节，照实记录为 0 字节。

## 6. 失败必须显性

- 任一文件拷贝/快照失败 → `failures[]` 非空 → `status=failed` → `ok=false`
  → CLI 退出码 1；
- `_partial.flag` 只有成功写完 manifest 才删除；残留即「未完成」；
- 不更新 `LATEST.txt`，`status --json` 会显示「最近成功备份」仍是上一份；
- 生成后默认做回读校验（`--no-verify` 可跳过，但不建议），
  `missing/mismatched/extra` 任一非空即 `failed`。

### 6.1 用户在哪里看到失败（不只日志）

每次尝试（running / ok / failed）都原子写 `backup_data/state.json`；
`backup_state()` 归并成五种健康态，其中前三种语义必须区分：

| 状态 | 判定 | 用户可见语义 |
|---|---|---|
| `never` | 从未有成功备份 | "从未备份过，用户数据目前没有副本" |
| `failed` | 上次尝试 failed（含 running 超 1h 的进程中断） | "上次备份失败（原因）；数据可能已过期" |
| `stale` | 上次成功超过 `stale_days`（默认 7，`XLLY_DATA_BACKUP_STALE_DAYS` 可配） | "上次成功已是 N 天前" |
| `ok` | 最近成功且在阈值内 | 不打扰 |
| `running` | 正在备份（attempt 在 1h 内） | "进行中" |

可见位置（至少一处，实际有三处）：

- 经典 CLI 启动横幅（`cli/banner.py`）与 TUI 启动横幅（`cli/fcli.py`）各打印一行 `[!] ...`；
- `python scripts/backup_data.py status` 显示状态、失败原因、距上次成功天数；
- i18n key（zh/en 齐备）：`backup.never`、`backup.failed`、`backup.stale`、`backup.running`。

daemon 日志只是补充，不是唯一出口。

## 7. 保留期：只预演，不自动删

- `plan_prune(backup_root, keep=7)`：列出「保留 N 份会删哪些」，不落盘；
- `prune(..., dry_run=True)` 默认预演；真正删除必须 `dry_run=False`
  （CLI：`prune --apply`）；
- 删除只针对 `data-*` **且带 manifest** 的目录，其余一律跳过；
- `keep < 1` 直接报错，不存在「keep=0 清空」的隐式行为。

自动模式（`XLLY_DATA_BACKUP_AUTO=1`，按间隔轮询，默认 24h）即使设置了
`XLLY_DATA_BACKUP_KEEP=N`，也只返回 `prune_plan` 预演，**不删除**。
原因：本项目的教训是保留期必须人拍板（`KEEP_AUTO_EDIT=8` 实际躺着 34 份）。

## 8. 使用

```bash
python scripts/backup_data.py plan                 # 预演：备什么/排除什么
python scripts/backup_data.py backup               # 全量 + manifest + 回读校验
python scripts/backup_data.py status               # 健康状态 + 最近一份成功备份
python scripts/backup_data.py status --stale-days 3  # 自定义过期阈值
python scripts/backup_data.py verify <备份目录>    # 重新回读校验
python scripts/backup_data.py restore <备份目录> <目标目录>          # 默认 dry-run
python scripts/backup_data.py restore <备份目录> <目标目录> --apply
python scripts/backup_data.py prune --keep 7       # 默认预演
python scripts/backup_data.py prune --keep 7 --apply
```

环境变量：`XLLY_DATA_BACKUP_AUTO=1`（自动模式）、
`XLLY_DATA_BACKUP_INTERVAL_HOURS=24`（间隔小时，浮点）、
`XLLY_DATA_BACKUP_STALE_DAYS=7`（过期阈值）、`XLLY_DATA_BACKUP_KEEP=N`
（轮转预演份数）、`XLLY_DATA_BACKUP_DIR`（输出根）、
`XLLY_DATA_BACKUP_SOURCE`（数据根覆盖，便于演练）。

## 9. 实测（2026-11-09）

权威备份：`data/backup_data/data-20261109-134736`

- 状态 `complete`；882 文件 / 15,812,724 字节（15.08 MiB）；10 个数据库；
- 排除目录 17、排除文件 50、密钥 3；`failures=0`、`warnings=0`；
- 回读校验：882 检查、缺失 0、不一致 0、多余 0；10 个库 integrity 全部 `ok`；
- 三次耗时 **52.9s / 63.2s / 162.8s**（约 3 倍波动）。根因是 E: 卷当前
  NTFS dirty + 8 个 MFT 层不可读文件，fsync 延迟抖动，不是备份逻辑的稳定吞吐。

**定时窗口必须按最坏值留余量**：任何"每小时/每天"调度、看门狗超时、CI 等待
窗口都要按 160s+（建议 ≥180s）估算一次备份，不能按 60s 设计；否则在 dirty
卷上会把正常备份误判为卡死。

**与前台交互并发**：备份在 daemon 进程内**同步单线程**执行，期间看门狗循环
被占住（最长约 163s）。与 TUI 属不同进程，但共享同一块盘，磁盘 I/O 争用
会拖慢 TUI 的读写。现有实现**未做**优先级、限速、分片休眠，也没有把备份
挪到后台线程；若前台明显卡顿，建议临时关掉 AUTO 并在低峰期手动跑 CLI。

还原演练（复制到临时目录，原目录保留作证据）：

- `%TEMP%\xlly-restore-drill-20261109-1345`（来自中间有效备份 134307）
- `%TEMP%\xlly-restore-drill-20261109-1352`（来自权威备份 134736）
- 读数：还原 882 文件；`import xlly_harness` 通过；`compileall` 退出码 0；
  `config.ROOT_DIR` 指向演练目录；`sessions/` 5 个条目、`uploads/` 6 个；
  `lessons.json` 可解析；10 个库 integrity `ok`；
  `events.db` 6331 行、`history.db` 1507 行、`rag.db` 318 行、
  `memory.db` 117 行、`episodic.db` 237 行；演练目录内**没有任何**
  `secrets.toml`/`vault*` 文件。

## 10. 已知缺陷备份（留痕，不删）

首次实跑 `data-20261109-134105` 的 `snapshot/` 里多出 16 个
`*.db-wal`/`*.db-shm`（当时用了 `mode=ro` + backup API，且 manifest 的
「多余文件」检查早于完整性校验）。该目录**未删除**，内放
`_KNOWN_ISSUE.txt` 说明根因与修复；权威备份以 134736 为准。
另有中间有效备份 `data-20261109-134307`。

## 11. 边界与未验证

- **逐文件时间点，不是跨文件事务快照，也不宣称强一致**：备份期间仍在写入的
  JSON/日志可能来自不同瞬间；数据库各自独立回放 WAL，彼此不是同一时刻的
  一致性组。还原后可能出现轻微不一致（例如会话索引比消息文件旧一个回合），
  业务层需要容忍或自行修复。它保证的是"每个文件在拷贝那一刻可读、可校验、
  可回读"，**不保证跨文件业务一致**；不得把它宣传为"完整快照/强一致备份"。
- 数据库快照失败会退化并告警，但 `consistent=false` 需要人看 manifest。
- 未做压缩/增量/去重；每次都是全量镜像。
- 仅在 Windows + 便携 E: 卷实测；Linux / macOS / Android Termux 未跑
  （代码只用标准库与 `os`/`shutil`/`sqlite3`，无平台字面量，但未实测）。
- 启动横幅文案已走 i18n（`backup.never` / `backup.failed` / `backup.stale` /
  `backup.running`，zh/en 齐备）；`scripts/backup_data.py` 的 CLI 输出仍是
  中文开发者口径，未做多语言。

## 12. 变更记录

- 2026-11-09：新增 `xlly_harness/data_backup.py`、`scripts/backup_data.py`、
  `tests/data_backup_test.py`；`boot/daemon.py` 增加默认关闭的 `_maybe_data_backup()`；
  实测备份与还原演练；保留期仅预演，不自动删除。
- 2026-11-09（补）：触发点从"仅启动时一次"改为"启动 + 每 ≈8 分钟轮询"，
  间隔可配；新增 `backup_data/state.json` 与 `backup_state()`，TUI/CLI 启动
  横幅显示从未/失败/过期；`status` 增加健康状态与 `--stale-days`；
  新增 i18n `backup.*`（zh/en）；文档补触发矩阵、失败可见性、耗时抖动与
  并发限制、逐文件时间点口径。
