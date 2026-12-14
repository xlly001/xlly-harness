# 配置（CONFIG）

> 事实源：`xlly_harness/config.py`、`xlly_harness/config_loader.py`、`xlly_harness/config_data.py`，
> 以及直接读 `[server]` 的 `server/app.py`、`platforms/base.py`、`webapp/app.py`。本文不引用任何旧文档。
>
> **行号口径（2026-11-10 核对）**：本页行号是提交 `@31647725` 的快照，写作
> `文件::符号 (@31647725:行号)`；`config.py` / `config_loader.py` 已多次拆分，
> **定位一律以「文件::符号」为准**，行号只用于对照该提交。只看裸行号会漂移。
> 该快照在后续 HEAD 上同样成立：`git diff --quiet 31647725 2964c84c -- <上文来源文件>`
> 逐个返回 0（same），即本页引用的源文件在 `31647725..2964c84c` 之间未改。

## 1. 数据根如何判定

优先级（`config.py::ROOT_DIR (@31647725:95)`）：

1. 环境变量 `XLLY_DATA`（最高优先，boot/启动脚本注入）；
2. 环境变量 `XLLY_ROOT`（旧变量名，兼容保留）；
3. `infer_root_dir()` 推断（`config.py::infer_root_dir (@31647725:69)`）：
   - 正在跑测试 → `test_root()`；
   - 便携树里的 `<便携根>/data`；
   - 兜底 `~/.xlly_harness`。

补充事实：

- 「便携树」判据是代码根的上一级存在 `data/`，且带确凿标记之一：
  `config.toml` / `memory.db` / `.first_run` / `history.db`
  （`config.py::_looks_like_data_dir (@31647725:12)`、`config.py::infer_portable_root (@31647725:40)`）。
  空目录不会被误认。
- 「正在跑测试」只认两种确凿信号：`XLLY_TEST` 环境变量，或主脚本位于 `tests/` 下 /
  名字是 `*_test.py` / `test_*.py`（`config.py::_running_tests (@31647725:21)`）。
- 测试根故意不叫 `.xlly_harness`：`XLLY_TEST_ROOT` 优先，否则
  `~/.xlly_test_harness`（`config.py::test_root (@31647725:53)`）。
- `root_origin()` 返回 `XLLY_DATA` / `XLLY_ROOT` / `tests` / `portable` / `home`，
  启动时由 `root_report()` 打印；若另一个数据根 `~/.xlly_harness` 有真实内容，会给出
  「启动入口没注入 XLLY_DATA」的分歧告警（`config.py::root_origin (@31647725:99)`、
  `config.py::root_report (@31647725:119)`）。
- 导入 `config.py` 时会立即 `makedirs` 数据根、`sessions/`、`jobs/`、`plugins/`
  （`config.py::ROOT_DIR 之后 makedirs (@31647725:170)`）。
- 派生路径（`config.py::SESSION_DIR…CURRENT_FILE (@31647725:162-167)`）：
  `SESSION_DIR=<根>/sessions`、`JOB_DIR=<根>/jobs`、`PLUGIN_DIR=<根>/plugins`、
  `MEM_DB=<根>/memory.db`、`LOG_FILE=<根>/agent.log`、`CURRENT_FILE=<根>/current_session`。

### 1.1 数据根审计的两个指标（`scripts/audit_baselines.py` 是唯一事实源）

`tests/` 里用 `os.environ.setdefault(<落盘键>, ...)` 决定写哪个数据根，会踩两个坑：
`run_tests.bat` 恒设 `XLLY_DATA`，`setdefault` 不覆盖 → 写进共享/真实根；而实参先求值
又让 `tempfile.mkdtemp()` 白建目录（孤儿）。护栏用两个指标盯住，**两者计数单位不同**：

- `ROOT_ENV_SETDEFAULT`：数「文件:行号」命中处。同一文件两处 `setdefault` 记 2。
  起于 38 → 批 1 后 34 → 批 2 后 25 → 批 3 后 **0**（含 `import_all_modules_test.py`，
  详见 §1.3）。
- `GOAL_WRITER_SHARED_ROOT`：数「同文件内出现写目标状态标记」的**文件**。同一文件
  多处写标记也只记 1。起于 11 → 批 1 后 7 → 批 2 后 **0**。

两个降幅是 **−9 与 −7**，差额 2 不是漏改：批 2 的 9 个文件里，
`goal_ctrlc_wiring_test.py` 与 `goal_persist_cwd_test.py` **本就不写目标状态**，
它们只让「命中处」减 2，不会让「写标记文件」降。**降幅不等不是矛盾，但不写清就是矛盾**；
两者分母不同，不能相互对账，只能各按各的口径单调下降。

### 1.2 改数据根前必须遵守的三条纪律

2026-11-07 用 13 个 `goal_*`/superagent 测试的「执行存根」（`%TEMP%` 下按前缀命名的
孤儿目录）复核得出，写在 `scripts/audit_baselines.py` 同名注释里：

1. **判据必须由读码得出，不得由同类文件外推。** 举例子只能覆盖被举到的例子；
   未举到的必须逐个读码。反例：同一批 13 个文件里，4 个写后由 `finally` 删除、
   1 个先删后写、2 个根本不写目标状态——按「写盘点必然存在文件」的通用判据，
   会把 3 个**实现正确**的测试判成失败。
2. **用一个会留在时间戳里的副作用，证明一个已经消失的东西存在过。** 文件被删后
   `exists()` 什么也证明不了；要看父目录 mtime 是否晚于已知写入点
   （`secrets.toml`/日志），实测三段间隔 85/138/135ms。
3. **假通过不需要谁犯错，它只需要一个慷慨的默认值。** 25 条甄别里 `B = 0`：
   四类读点**全 fail-soft**（`config.toml`→`DEFAULTS`、`unlocked_tools.json`→空集、
   `history.db`→自动建空库、`token_stats.json`→零账本）。所以**不存在「缺文件必然
   报错」这种安全失败模式**——数据根被改到私有空目录后测试**不会红，会照常绿**，
   只是绿的语义变了。凡改数据根，必须两态对照（空根 / 播种根）比较**逐条断言集合**，
   不得以「测试仍然通过」作为未被削弱的证据。

### 1.3 批 3 执行记录（2026-11-07）

`ROOT_ENV_SETDEFAULT` 25 → **0**：20 个 C 类 + 4 个 A 类 + `import_all_modules_test.py`，
一次一档。每档都跑 `python scripts/root_env_audit.py` 并复验共享根
`runtime/tmp/xlly-testroot/goal_state.json` 的 SHA-256、字节数、mtime（100ns），
全程恒为 `45CCE1B1…D6E055 / 405 B / 2026-11-07 11:12:18.2471490`。

4 个 A 类的两态对照（态 1 = 空私有根；态 2 = 只播种各自真读的 fixture），
逐条断言结果集合**完全相同**，故一并归 C：

| 测试 | 态 1 | 态 2 | 判定 |
|---|---|---|---|
| `eval_pn.py` | 5 条 ok（4 门槛 + 总判定），无失败 | 同左，stdout 逐字节相同 | 相同 → C |
| `models_catalog_once_test.py` | 5/5 ok | 5/5 ok，stdout 逐字节相同 | 相同 → C |
| `server_concurrency_test.py` | 6/6 ok | 6/6 ok；唯一差异是耗时文本（0.21s/0.19s），无断言不同 | 相同 → C（子进程本来就用自建 `base_dir`，父进程根不参与） |
| `tui_turn_visibility_test.py` | 27 通过 / 0 失败 | 27 通过 / 0 失败，stdout 逐字节相同 | 相同 → C |

播种内容：前两者 `config.toml` + `secrets.toml`（`config_loader.load()` 的读点）；
`tui_turn_visibility` 另加 `unlocked_tools.json`（`tools/registry._load_unlocked`）；
`server_concurrency` 无需播种。

**`tests/import_all_modules_test.py` 改法（最后一格，1 → 0）**：不是删 `setdefault`，而是

```python
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_imp_")
```

删掉会让 655 个模块的导入副作用落到真实用户目录；强制私有根让副作用落进临时目录。

**写路径实测（不是读路径）**：把 `XLLY_DATA` 预先指向一个空的「假共享根」，再跑该测试——

- 改前（`setdefault` 不覆盖）：假共享根里被造出 `sessions/`、`jobs/`、`plugins/`、
  `logs/`、`traces/`、`context_splits/`、`context_zones/` **7 个目录**，
  外加 `secrets.toml`（225 B）与 `logs/xlly.log`（227 B）。
- 改后（强制赋值）：同一个假共享根**保持为空**；上述 7 个目录 + `secrets.toml`（225 B）
  + `logs/xlly.log`（218 B）全部落进私有根 `%TEMP%/xlly_imp_*`。
- 两次测试本身都仍打印「全模块导入冒烟测试全部通过」（655 个模块）。

补充判据说明：先前那版探针只包了 `config_loader.load` 与 `open`/`io.open`，
「两态读文件 0 次」只证明**读**没有，**不证明写没有**——探针的覆盖面就是它的盲区。
两态实验回答的是「数据根内容是否影响断言」，而改 `setdefault` 的收益在「副作用落在哪里」，
检验与命题不对题；断言不变是预期结果，不是反对证据。

**附：`eval_pn.py` 两态对照时对当天评测报告的覆盖交代**。两态运行与随后的复验运行
确实各写出过一份新报告，随后被我用运行前的备份覆盖回去。为不靠 SHA 自证，另做了
内容级比对：把恢复回来的 `17:33:13` 那份与「现在再跑一次会产出的那份」逐行比较，
`Compare-Object` 共 2 行差异，**全部是「生成时间」那一行**（一删一增），
其余逐行相同（`DIFF_NON_TIMESTAMP=0`）。因此结论是：**新报告被覆盖了，但其结果内容
与保留版本等价，无信息损失**；被丢弃的只是时间戳。

## 2. config.py 关键常量（出厂初值）

这些是模块级初值，`config.apply(cfg)` 会用 `config.toml`/DEFAULTS 覆盖它们
（`config.py::apply (@31647725:1633)`）。

| 领域 | 常量与初值 |
|---|---|
| Agent 循环 | `MAX_STEPS=60`、`STEP_GUARD=0`（0=不限）、`REASONING_MAX_CHARS=4000`、`DUP_LIMIT=3`、`COMPACT_THRESHOLD=30`、`KEEP_RECENT=12`、`HISTORY_TOOL_CHARS=2000`（字符口径，超长按头尾保留切，**默认不落盘**）、`HISTORY_TRUNC_LEGACY=False`（置 True 退回旧实现：写 `tool_out/` + 路径指针，单点回滚用）、`TOOL_HEAD=1200`、`TOOL_TAIL=500`、`PARALLEL_MAX_TASKS=10` |
| 超时/重试 | `TOOL_TIMEOUT=60`、`LLM_TIMEOUT=300`、`RETRY_TIMES=4`、`RETRY_AFTER_CAP=30`、`SHELL_TIMEOUT=25` |
| 模型 | `MODEL_TEMPERATURE=0.3`、`VISION_TEMPERATURE=None`（跟主温度）、`MODEL_MAX_TOKENS=16384`、`CONTEXT_WINDOW=1000000`、`MAX_CONTEXT_CHARS=200000` |
| 目标模式 | `GOAL_MAX_TOKENS=500000`、`GOAL_MAX_SECONDS=7200`、`GOAL_MAX_CONSEC_FAILS=5`、`GOAL_MAX_STEPS=200`、`GOAL_MAX_STEP_TOKENS=125000`、`GOAL_RETRY_TOKENS=10000`、`GOAL_REROUTE_MIN_TOKENS=20000`、`GOAL_EVIDENCE_STRICT=False`、`GOAL_SANDBOX_ROOT=""`、`GOAL_SELFDRIVE=False`、`GOAL_SELFDRIVE_MAX_ROUNDS=20`、`GOAL_REMOTE_STEPS=0` |
| 架构层 | `ARCHITECTURE="react"`、`ARCH_MAX_ROUNDS=3`、`ARCH_MAX_TOKENS=150000`、`ARCH_DEBATE_ROLES="architect,researcher"`、`ARCH_PROBE_MAX=3`、`ARCH_FRUGAL_*=2/24/2000`、`ARCH_CASCADE_*=6/1/0`、`ARCH_UNION_CONCURRENCY=1`、`ARCH_TOURNAMENT_*=3/6`、`ARCH_XLLY_MAX_STAGES=4`、`ARCH_UNION_DISTRIBUTE=0`、`ARCH_UNION_STRICT=0`、`ARCH_FLEET_PEERS=""`、`ARCH_FLEET_TIMEOUT=120`、`ARCH_FLEET_MIN_RESPONSES=2` |
| agent's lang | `AGENTS_LANG_ENABLED=True`、`PORT=8765`、`ROLE="master"`、`PEERS=""`、`MAX_SKEW=600`、`LEASE_SECONDS=600`、`MAX_ATTEMPTS=3`、`DONE_KEEP=200`、`ACCEPT_HANDOFF=True`、`HANDOFF_KEEP=5`、`SYNC_LESSONS=False`、`DISCOVERY="off"`、`DISCOVERY_PORT=8766`、`DISCOVERY_INTERVAL=15`、`DISCOVERY_TTL=60`、`MAX_WAIT=25` |
| 工具 schema | `TOOL_SCHEMA_LEAN=False`、`TOOL_SCHEMA_LEAN_EXTRA=""`、`TOOL_SCHEMA_LEAN_MAX=0`、`TOOL_SCHEMA_LEAN_KEEP_UNLOCKED=False` |
| 权限/安全 | `PERMISSION_LEVEL="auto"`、`PERMISSION_CONFIRM_TIMEOUT=120`、`PERMISSION_AUTO`（`enabled=True`、`default="allow"`、`max_risk="caution"`、`dev=False`、`audit=True`）、`SAFETY_SENTINEL=True`、`SAFETY_FORCE_ASK=True`、`SAFETY_DOUBLE_CONFIRM=True` |
| 热加载/日志 | `HOTLOAD_ENABLED=True`、`HOTLOAD_COOLDOWN=1.0`、`HOTLOAD_AUTO_UNLOCK=True`、`LOG_LEVEL="INFO"`、`LOG_PERSIST_THOUGHTS=False`、`LOG_KEEP_DAYS=14` |

`config.py` 还定义了 `MODEL_LABELS` / `MODEL_IDS` 双向表（显示名 ↔ 接口 id，
`config.py::MODEL_LABELS (@31647725:181)`），以及 `apply()` 在切换 provider 时对
`API_KEY`/`BASE_URL`/`MODEL`/`VISION_MODEL` 的覆盖：环境变量
`OPENAI_API_KEY`/`OPENAI_BASE_URL`/`OPENAI_MODEL`/`OPENAI_VISION_MODEL` 优先于配置文件
（`config.py::_apply_provider (@31647725:1335)`）。

## 3. config_loader.DEFAULTS 与合并顺序

- `DEFAULTS` 是唯一出厂基线（已迁到 `config_data.py`，`config_loader` 只做导入），
  共 **34 个顶层段**（`config_data.py::DEFAULTS (@31647725:25)`）：
  `provider`、`provider_label`、`openai`、`ollama`、`step_scaling`、`agent`、
  `model_params`、`permission`、`resume`、`ui`、`budget`、`notify`、`events`、`vault`、
  `perception`、`server`、`mcp`、`hotload`、`models`、`agents`、`model_meta`、`providers`、
  `context`、`task`、`ckg`、`batch`、`plugin`、`log`、`files`、`memory`、`learning`、
  `safety`、`embed`、`tools`。
  > 33 → 34 的差额来自 2026-11-09 补登记的 `server`（`fdbd7633`）。
- `load()` 合并顺序（`config_loader.py::load (@31647725:775)`）：
  `DEFAULTS` < `config.toml` < `secrets.toml` < 会话覆盖文件。
  若存在 `current_preset`，缺失的键按该预设补齐，只有「刚从预设补进来的」步数键
  才按设备类型缩放（`config_loader.py::_fill_from_preset (@31647725:729)`）。
- 敏感字段分离：`openai.api_key`、`vault.password` 以及
  `providers.<厂商>.api_key` 存在 `secrets.toml`（`config_data.py::DEFAULTS 的
  openai/vault/providers 段 (@31647725:25)`）。
  `redact()` 是给模型/前端/日志脱敏的唯一真源
  （`config_loader.py::redact (@31647725:297)`）。
- 解析健壮性：容忍 UTF-8 BOM；语法错误时不静默——写入 `_LOAD_WARNINGS` 并由
  `load_warnings()` 暴露；Python 3.10 无 `tomllib`/`tomli` 时大声告警
  （`config_loader.py::_toml_load_path (@31647725:605)`、
  `config_loader.py::_warn_no_toml (@31647725:703)`）。
- 预设漂移检测：`current_preset` 声明值 vs 实际值不一致（且实际值停在 DEFAULTS 上）
  会告警；`resync_preset()` 可一键对齐
  （`config_loader.py::resync_preset (@31647725:942)`）。

> 模型相关的结构（`[providers.*]` / `[model_keys.*]` / `[models.custom]` / `[model_meta]`）与「能不能用」的判定规则、Web/TUI 接口契约，见 [`MODELS.md`](MODELS.md)。

## 4. 预设与工具档位

- 预设 7 档（`config_data.py` 的 `PRESETS`）：`low`（最省）、`mid`（响应优先）、
  `high`（默认）、`xhigh`、`ultra`、`max`（全开）、`local`（简易/本地档）。
  `PRESETS` 同时声明 `tools.tier`、`agent.*`、`model_params.*` 三组值。
- 简易模式跟预设走（`config_data.SIMPLE_MODE_BY_PRESET`，2026-11-05）：`local`
  档 = `on`，其余六档 = `off`；`agent/simple_mode.mode()` 以**预设声明**为准，
  预设没声明时才退回 `agent.simple_mode` 的 auto/on/off。含义：任何模型选
  local 档都能进简易模式（核心 7 工具 + 短提示 + 短系统提示），本地模型选
  普通档就能拿回全量工具与提示词。
- 旧档名兼容（`config_data.py` 的 `PRESET_ALIAS`）：`strong→max`、`balanced→high`、
  `fast→mid`、`economy→low`，以及中文「最强/均衡/快速/经济/省电/省token」。
- 工具档位 `TOOL_TIERS`（`config_data.py`）：`low` 只核心、`mid`/`high`/
  `xhigh`/`ultra` 逐级累进、`max=None` 表示全开。实际条数见 `docs/ai/TOOLS.md`。
- 切换预设 `apply_preset()`（`config_presets.py`）：写预设声明的键 →
  置 `current_preset` → 步数键按设备类型缩放 → 按 tier 重置工具解锁基线
  （`max` 走 `set_unlock_all(True)`）。每个模型的档位另存
  `data/model_presets.json`，切模型时自动套回。
- 设备缩放（`config_presets.py` 的 `step_scaling`）：`[step_scaling] desktop=1.4`、
  `termux=1.0`；只缩放 `max_steps`、`step_guard`、`autopilot_max_steps`、
  `goal_max_steps`、`subagent_max_steps` 五个键，`0`/非整数不缩放。
- `DEFAULTS["tools"]` 默认 `{"tier": "high", "lock_after_turn": True}`。

## 5. `[server]` 段（部分登记：限流 3 键在 DEFAULTS）

`DEFAULTS["server"]` 目前只登记了限流三键 `rate_limit_localhost` / `rate_per_min` /
`rate_limit_allow_cidrs`（2026-11-09 `fdbd7633` 补登记）；**连接相关的 `port` / `token` /
`host` / `cors_origins` 仍未登记**，是启动/路由代码直接读的可选段：

| 键 | 行为 | 来源 |
|---|---|---|
| `port` | **启动命令本身只认 `XLLY_PORT`/`--port`（默认 8765），不读本键**；`platforms/base.get_port()` 才按 `XLLY_PORT` > `STATE['_server_port']` > `[server].port` > 8765 取值 | `server/app.py::__main__ 启动块 (@31647725:2614-2624)`；`platforms/base.py::get_port (@31647725:117-146)` |
| `token` | API 鉴权口令；优先级 `XLLY_TOKEN` > `XLLY_SERVER_TOKEN` > config；未配置时行为不变 | `server/app.py::_server_token (@31647725:452-457)`、`server/app.py::_authorized (@31647725:694)` |
| `cors_origins` | 列表；默认空 = 一个 CORS 头都不发；写 `"*"` 才全放行 | `server/app.py::_cors_allow (@31647725:377-392)` |
| host | 不在 config：`XLLY_HOST`（默认 `127.0.0.1`），命令行 `--host/--port` 优先；绑定非回环地址但未配 token 时**拒绝启动** | `server/app.py::__main__ 启动块 (@31647725:2619)` |
| Web 后端 | `XLLY_WEB_HOST`（默认 127.0.0.1）、`XLLY_WEB_PORT`（默认 8766） | `webapp/app.py::main (@31647725:198-202)` |

CLI 多实例会按终端派生 `XLLY_PORT`（8801..9000），只通过环境变量传给后端
（`platforms/base.py::get_port 注释 (@31647725:122-126)`）。

## 6. `[agents]`（agent's lang）开关

29 个键全部登记在 `DEFAULTS["agents"]`（`config_data.py::DEFAULTS["agents"] (@31647725:25)`），
`config.apply()` 逐个读取（`config.py::_apply_agents (@31647725:957)`）。默认口径：

- 总开关 `enabled=True`、`role="master"`、`port=8765`、名册 `peers=""`；
- 委托 `allow_tasks=True`、`task_max_seconds=120`、`accept_master=True`、`auto_learn=True`；
- 可靠投递 `max_skew=600`、`rate_limit_per_min=0`（不限流）、`audit=False`、
  `lease_seconds=600`、`max_attempts=3`、`done_keep=200`、`cancel_poll_interval=15`；
- v2 协作 `caps_tags=""`、`fleet_timeout=3`、`accept_handoff=True`、`handoff_keep=5`、
  `sync_lessons=False`；
- 发现默认关闭：`discovery="off"`、`discovery_port=8766`、`interval=15`、`ttl=60`、
  `max_wait=25`。
- 群口令还可用环境变量 `XLLY_AGENTS_TOKEN` 覆盖
  （`agents_lang/protocol.py::secret (@31647725:122-127)`）。

## 7. arch / goal 开关实际在 `[agent]` 段

没有 `[arch]` / `[goal]` 段：`ARCH_*`、`GOAL_*` 都由 `apply()` 从 `cfg["agent"]` 读取
（`config.py::_apply_arch (@31647725:862)`、`config.py::_apply_goal_and_schema (@31647725:1438)`）。其中：

- 已在 `DEFAULTS["agent"]` 登记、可被设置界面/预设管理：
  `goal_max_tokens/seconds/consec_fails/steps`、`goal_remote_steps`、
  `goal_max_tool_calls`、`max_tool_calls_per_turn`、`dag_max_total_retries`、
  `arch_union_distribute`、`arch_union_strict`、`arch_fleet_peers`、`arch_fleet_timeout`、
  `arch_fleet_min_responses`。
  （后三个 2026-11-10 补登记：`goal_max_tool_calls=500` 由
  `goal_mode/guard.py::goal 步数守卫 (@31647725:145)` 读取；
  `max_tool_calls_per_turn=300` 由 `agent/guards.py::工具调用上限 (@31647725:103)` /
  `agent/turn_budget.py::额度读取 (@31647725:142)` 读取；
  `dag_max_total_retries=20` 由 `core/task_graph.py::DAG 重试读取 (@31647725:954)` 读取。
  值与代码兜底一致，均可手改 `config.toml` 的 `[agent]`。）
- **未登记进 DEFAULTS**、只能手写 `config.toml` 的 `[agent]` 才能改：
  `architecture`、`arch_max_rounds`、`arch_max_tokens`、`arch_debate_roles`、
  `arch_probe_max`、`arch_port_max_steps`、`arch_port_checks`、`arch_port_remote_cmd`、
  `arch_port_remote_prelude`、`arch_frugal_*`、`arch_cascade_*`、`arch_cheap_model`、
  `arch_union_concurrency`、`arch_tournament_*`、`arch_xlly_max_stages`、
  `goal_max_step_tokens`、`goal_retry_tokens`、`goal_reroute_min_tokens`、
  `goal_evidence_strict`、`goal_sandbox_root`、`goal_selfdrive`、
  `goal_selfdrive_max_rounds`。`config.py::opt-in 注释 (@31647725:483-502)` 明确说明这些是
  opt-in、默认关。
- 例外：`XLLY_GOAL_SELFDRIVE=1` 环境变量也可打开自续（`config.py (@31647725:502)`）。

## 8. 配置写到哪里、怎么写

- 路径常量（`config_data.py::CONFIG_PATH/SECRETS_PATH (@31647725:21-22)`）：
  `CONFIG_PATH=<ROOT_DIR>/config.toml`、`SECRETS_PATH=<ROOT_DIR>/secrets.toml`；
  会话覆盖在 `SESSION_DIR/<workspace>/<session>.cfg.toml`
  （`config_loader.py::overlay_path (@31647725:647)`）。
- `save()`（`config_loader.py::save (@31647725:990)`）：
  - `config.toml` 只写**与 DEFAULTS 的差异**（`_minimal_cfg`），不是全量落盘；
  - secrets 单独写 `secrets.toml`，权限 0600；新值为空而旧值非空时保留旧值，
    防止误清空；按厂商凭据的 `api_key` 也搬进 secrets；
  - 写前过 `_test_write_blocked()`：测试进程写 `<仓库>/data/config.toml` 会被拒绝，
    除非 `XLLY_ALLOW_TEST_WRITE=1`
    （`config_loader.py::_test_write_blocked (@31647725:963-989)`）。
- `set_value(section,key,value)` 做「读-改-写」，进程内 `RLock` + 跨进程
  `fcntl.flock(<根>/.config.lock)`（`config_loader.py::set_value (@31647725:216)`）；
  `save_overlay()` 用同一套锁写会话覆盖
  （`config_loader.py::save_overlay (@31647725:661)`）。
- `on_config_saved()` 可注册保存回调，`_notify_saved()` 统一触发
  （`config_loader.py::on_config_saved (@31647725:499)`、
  `config_loader.py::_notify_saved (@31647725:507)`）。
- `get_config_path()` / `get_secrets_path()` 是外部读取路径的公开入口
  （`config_loader.py::get_secrets_path (@31647725:1067)`、
  `config_loader.py::get_config_path (@31647725:1071)`）。

## 9. 生效收口与已知口径问题

- 配置生效唯一收口是 `config.apply(cfg)`：它把所有段映射到模块级常量，
  并清空 provider 故障转移链缓存（`config.py::apply (@31647725:1633)`）。
- 坏值容错：`_as_int`/`_as_float` 与逐字段 try 兜底，单个坏字段不会拖垮整份配置
  （`config.py::_as_int/_as_float (@31647725:1260-1263)`）。
- 工具基线兜底：解锁集为空且非全开时，`apply()` 按 `current_preset` 的 tier 补一次
  基线（`config.py::_apply_unlock_baseline (@31647725:1615)`）。
- 已知不一致/待核实：
  - `config.py` 与 `config_loader.DEFAULTS` 是两套初值（如 `TOOL_TIMEOUT=60` vs
    `model_params.tool_timeout=30`）；最终值以 `apply()` 读 DEFAULTS/配置后的结果为准
    （默认 30）。
  - `[server]` 只登记了限流三键，连接键（`port`/`token`/`host`/`cors_origins`）不在
    DEFAULTS，因此「设置界面能列出的键」不包含它们，只能手改 `config.toml` 或用环境变量。
  - 上节列出的 arch/goal opt-in 键同样不在 DEFAULTS/设置界面，文档若写成「可配置项」
    需注明「手写 config.toml 才生效」。