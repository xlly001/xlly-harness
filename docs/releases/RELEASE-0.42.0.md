# XLLY 0.42.0 发布说明

> 2026-10-25 · 新架构落地：单机自编排层 + `core.dispatch` 统一派发（P=1 与 P=N 同一条路径）+ trace/journal 可观测 + 协议交付证据闭环

## 一句话

本版把「谁执行这一步」从散落在各入口的判断收进 `core.dispatch`：**单机 `P=1`、多设备 `P=N`，
执行流程只有一条（内核六环），变的只是执行者**。默认行为仍逐字节等于旧路径，
`XLLY_UNIFIED_DISPATCH` 显式 `0`/`false` 可一键回滚。

## 核心变更

### 1. 单机自编排层（`agent/self_orchestration.py`）

- 新增 目标理解→规划→执行→验收→修复 内核，复用 `goal_mode.understand`、`arch/verifiers`、
  `agent.loop.run_agent`；执行统一收口到 `run_agent` 唯一入口，CLI/TUI/Web/MCP/队列/远程任务同一条分流。
- 调度器按「就绪批次」推进（`depends_on` + 拓扑序），新增 `status=queued`
  （排队不是失败、不本地重跑）与 `kind=dispatch` 事件。
- 便携启动器 `<盘根>/data` 下默认 `auto`（库/测试默认 `off`）；
  模式前缀 `/plan /team /goal`、图片回合、显式架构体 `orchestrate=False` 跳过。

### 2. 统一派发 `core/dispatch.py`（T3/T3d）

- `LocalWorker` / `PeerWorker` 两种执行者，`P=min(就绪步骤, 可用对端+1)`；
  对端失败时只对该远端槽位顺序本地兜底，不丢活。
- `parallelism()` / `dispatch_many()`；租约 `claim/release/lease_of`（TTL 900s）+
  幂等键 `idem_key()`（`task_id` 优先、`trace:idx` 兜底）。
- 对端线程执行、本地永远主线程；`queued` 由 `PeerWorker.poll` +
  `_recover_queued` 在每轮开头/收尾回捞，完成后释放租约再重新验收并续跑依赖。
- `write_scopes`/`outputs` 冲突（含目录包含）的步骤不进同一批，避免并发写同一路径。
- **`XLLY_UNIFIED_DISPATCH` 默认开**；显式 `0`/`false` 回滚旧 `_call_loop` 路径（同一内核，非第二套架构）。

### 3. 可观测与证据闭环（T1/T2/T3c/T3d/T4）

- `observe/trace.py`：`xl-<16hex>` trace_id / `current` / `span`；
  `protocol/journal.py`：append-only JSONL、`prev` 链、空证据 verdict 拒绝。
  `XLLY_TRACE` 默认关，开启后写入 `data/journal/<trace_id>.jsonl`，关闭时 `trace_id=""` 且不落文件。
- `protocol/contract.py`：`TaskResult` 收进 `reply.text` 参与 HMAC 签名，
  `ok=True` 但 evidence 为空判不合法；`Delivery`（`ticket=xlly-delivery/1` +
  `task_id/trace_id/summary/evidence/caveats`），空 evidence 判不合法。
- `agents_lang.transport.delegate(want_task_result=True, trace_id=...)` +
  `service._task_reply_text()`：请求时返回带证据的 TaskResult，未请求仍纯文本；
  长任务先回 `task_status=accepted`（PeerWorker 按 queued 处理，不重复执行）。
- `health._check_journal` 接入 journal `recent/verify_chain`。

### 4. 策略目录与能力调度（T11–T15 / R3.1 / R4）

- `arch/catalog.py`：12 个策略从 REGISTRY 生成（含 `xlly`、不含 `peers`），
  `route()` 只给建议不接线（默认仍是 react），异常退回 react 不影响执行。
- `core.dispatch.select_workers` 按步骤 `required_caps` 用**缓存** caps 比对标签筛选对端；
  缓存缺失降级为「可用」纳入而不阻塞，绝不触发 `tools.ensure_loaded()`，也不发网络探测。
- `run_self_orchestrated` 把 route 结果只写进 `plan["strategy_hint"]` / `step["strategy_hint"]`
  与 journal 的 `plan` 事件，不改执行路径。

### 5. 协议安全与失败注入（R3.3 / R3.4）

- `extra_sig`：`make(passphrase=)` 对 `extra` 规范串（排序紧凑 JSON）用同一把 HMAC-SHA256
  密钥签名写入信封，`verify` 在验主签名后一并验；兼容旧端（无 `extra_sig` 放行），
  篡改 `extra` 或错口令 fail-closed 拒收。
- `tests/failure_injection_test.py` 四类确定性失败：网络分区本地兜底且不重复执行、
  重复投递同一 `idem_key` 不可重复认领、租约 TTL 过期后可被新执行者再认领、
  写同一路径的步骤任意 P 都不进同一批、排队项在回捞轮被收回。

### 6. MCP 薄适配（R5）

- MCP `server` 新增工具 `agent_orchestrate`，把自然语言任务交给 `run_self_orchestrated`
  （复用既有会话/记忆安全闸门），零新依赖，支持注入 planner/loop_runner/verifier。

### 7. 评测（R1 / G7）

- 新增 `tests/eval_pn.py`：固定 8 场景（单步成功 / 两步独立 / 依赖链 / 验收失败修复 /
  unknown / queued 回捞 / peer 失败本地兜底 / 写作用域冲突），P=1 与 P=2 **只差并行度**；
  P=2 注入两个照真实契约做的假 peer（不依赖真设备）。门槛：P=2 成功率 ≥ P=1、
  证据覆盖率 ≥ P=1、写作用域冲突 P=2 不并发（`max_active==1`）、两步独立 P=2 并发（`max_active≥2`）。
  报告 `docs/eval/p1_vs_pn_20261025.md`。

### 8. TUI 设置中心与 0.41.x 修复并入

- 设置中心并入 CLI 唯一 schema `setup._ALL_SETTINGS`（14 组、约 150 键），
  面板从手写 6 组 35 项扩到 14 组全覆盖；两级导航（Ctrl+P 组列表 → 组内页）、
  面板内输入（Enter 校验、Esc 取消、secret 留空保持原值）、失败动作给 `_notice` 显式反馈。
- 0.41.1：修设置中心入口与会话面板（人格/设备管理/chip+快捷键）。
- 0.41.2：本机回环豁免限流，修桌面连远端时「请求过于频繁」误伤；
  漏挂的 `server_security_test.py` 接入 CI；新增 `rate_limit_localhost_test.py`（12 项）。

### 9. 仓库卫生

- 清理 `xlly-harness/` 根目录 49 个评测/调试残留文件（已逐个核对内容与引用；
  `bugscan_scope_raw.json` 误删后已从备份逐行恢复并校验 15,026 行）。
- 删除 `tests/tui_app_test.py` 中整段重复定义的 `t35`–`t76`（1816 行永不执行），
  `storage/subagent_registry.py` 的只含 docstring 的 `_read_json` 残桩。

## 发版收口（2026-10-26）

- 设置面板三方法（`_settings_presets` / `_settings_bool` / `_settings_toggle_local`，99 行）
  迁入 `cli/tui_settings.py::SettingsMixin`：`tui_loop.py` 5694 → **5594** 行，
  棘轮水位随之下调（只降不升）。
- 正文块底统一 canvas（`block.user` 不再单独提亮，暗/亮两套主题一致），
  与用户反馈「终端颜色修改后背景不一样」及 `tui_depth_test.py` T2b 对齐。
- 修 `scripts/bump_version.py` 缺 `re.M` 导致 `cli/tui_app.py::VERSION` 一直被静默跳过的问题；
  本次五处版本位一次改齐。

## 验证

- `tests/run_quick.py --strict` 全绿（清单无漂移）；
- T0–T23 共 25 组自编排/派发回归在本机实跑 `[ok]`，`_t_default_on.txt` 全量回滚确认默认开；
- 静态守卫 D2 = 26（基线 26），`undefined-name` 0；
- `eval_pn.py` 8 场景全部门槛通过，报告见 `docs/eval/p1_vs_pn_20261025.md`；
- `check_version.py` 全部版本位一致（0.42.0）。

## 如实说明（honest_limits）

- **真机 P≥2 未验证**：没有两台设备同 trace 跑端到端证据闭环（M7 仍为 `◼ 未验证`）；
  当前全部结论来自假 peer / 离线假件，`fetch_status` 链路未经真机校验。
- **能力卡调度只做了「按标签筛选」**：按平台/电量/忙闲的能力细分仍待做。
- **跨设备文件锁未做**：内核已按 `write_scopes/outputs` 拆批，跨设备文件锁尚未实现。
- **`extra` 尚未全字段签名**：证据已放签名内 `text`，但 `task_status/usage` 仍在 `extra`。
- **A2A / MCP 全集未做**：MCP 只做对外薄适配，A2A 属后置。
- 分布式默认口径不变：`discovery=off`、`ARCH_FLEET_PEERS` 为空时 fleet 不可用。
