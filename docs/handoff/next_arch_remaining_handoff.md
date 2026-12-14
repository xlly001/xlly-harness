# 新架构剩余开发交接（2026-10-25）

> 读者：接手的 AI。你不需要重读全部历史；按本文顺序读、按 R1→R6 做。
> 当前结论：**单机新版 agent 已完成并默认启用**；剩余是多设备、评测、T5 路由接线和外围协议。
> 仓库根：`xlly-harness/`（下文路径都相对它）。

---

## 0. 一句话

**不要再重写内核。** 六环内核 + `core.dispatch` 已经是唯一路径；旧 `_call_loop` 只作一键回滚。
剩余按优先级：**R1 G7 评测 → R2 真机 P≥2 → R3 Mesh 增强 → R4 T5 路由接线 → R5 MCP → R6 A2A**。

---

## 1. 现状（已实跑，不要重复开发）

| 能力 | 状态 | 落点 |
|---|---|---|
| 六环内核（理解/分解/执行/验收/反思/落盘） | ✓ | `agent/self_orchestration.py` |
| T1 trace | ✓ | `observe/trace.py`；T9/T10 |
| T2 journal（JSONL + prev 链） | ✓ | `protocol/journal.py` |
| T3 dispatch（LocalWorker/PeerWorker） | ✓ | `core/dispatch.py` |
| T3d 并行 / 租约 / 幂等 / 写作用域分批 | ✓ | `core/dispatch.py` + `self_orchestration` |
| T4 Delivery（空证据不合法） | ✓ | `protocol/contract.py` |
| T5 catalog（12 策略，route 只建议） | ✓ | `arch/catalog.py` |
| queued 异步回捞 | ✓ | `PeerWorker.poll` + `_recover_queued`；T23 |
| 统一派发默认开 | ✓ | `_dispatch_enabled()` 默认 True；显式 0 回旧路径 |
| 跨设备 trace 回传 | ✓（假 peer） | `transport.delegate(trace_id=...)` + `service._task_reply_text()` |

**已实跑证据**（仓库根，未纳入 git）：

- `_t_default_on.txt`：`compileall` rc0；T0-T23 **25 组全 `[ok]`**；`run_quick --strict` 全部 rc0。
- `_t_final2.txt`：queued 回捞 + T23 全绿。
- `_t_static2.txt`：静态守卫全过，D2 = 26 / 基线 26，`undefined-name 0`。
- `_t_orphan.txt`：D2 全量清单（已修 `sign_result/verify_result` 两个孤儿 API）。

**怎么用新版**：

- 不配置任何开关 → `unified_dispatch` 默认开，单机 P=1；
- `unified_dispatch = false` 或 `XLLY_UNIFIED_DISPATCH=0` → 回旧 `_call_loop`；
- `trace` 仍默认关（会落 `data/journal/`），需要时 `XLLY_TRACE=1`；
- 模式 `auto`（复杂任务接管）/ `force`（非空任务都接管）。

---

## 2. 先读这些（约 30 分钟）

1. `docs/design/arch/xlly_next_arch.md` §8 / §9（设计与风险）。
2. `docs/handoff/next_arch_handoff.md` §1-§9（内核施工说明书）。
3. `.trae/specs/agent-mesh-v1.md` §0.1（Mesh 收敛：多设备 = dispatch 的 P，不是第二编排层）。
4. `xlly_harness/agent/self_orchestration.py`：`run_self_orchestrated`、`_run_one`、`_run_parallel`、`_settle_step`、`_recover_queued`。
5. `xlly_harness/core/dispatch.py`：`LocalWorker`、`PeerWorker.run/poll`、`dispatch_many`、`claim/release/lease_of`。
6. `tests/self_orchestration_test.py` T0-T23（尤其 T11/T12/T16-T23）。
7. `.trae/specs/tasks.md` G1-G8、`.trae/specs/checklist.md` 四之二。

---

## 3. 不可违反的硬规则

1. **一套内核**：`agent/loop.run_agent` + `self_orchestration`；禁止新建 `core/loop.py`、第二套 DAG 执行器、分布式黑板。
2. **多设备只改 P**：设备数只影响 `core.dispatch` 的 worker 列表和 `parallelism()`；不改六环。
3. **默认开只限 `unified_dispatch`**：`xlly.md` §2 已写例外；其余新能力仍 opt-in、默认关。
4. **证据契约**：TaskResult 放 `reply.text`（被信封 HMAC 签住）；`Delivery` 空 evidence 不合法；`verdict=unknown` 绝不当 pass。
5. **旧路径只作回滚**：`_call_loop` 分支在 G7 通过前不删；通过后再删，最终只留一条路径。
   【2026-10-27】重复实现已合并（off 分支复用 `core.dispatch.call_loop`，删除本地
   `_call_loop`），T11/T12 实跑通过；全量 **254 套件已全绿**（`_t_run_254.txt`）。
   **产品决策（2026-10-27）：保留 `XLLY_UNIFIED_DISPATCH` 一个发布周期**——新路径
   目前只有测试环境证据，尚未经历真实使用；保留 `=0` 作为故障逃生口。0.43 再评估
   是否删除并只留 dispatch 一条路径。本轮不删代码。
6. **不改 Git 远端/不删版本**：只做本地保存，不 push、不删分支/tag。
7. **文档同步**：改代码必须同步 arch HTML 徽标、`tasks.md`、`checklist.md`、相关 Spec、`CHANGELOG.md`。
8. **平台与 i18n**：平台差异放 `platforms/`；任何新增页面/按钮/提示文案必须进多语言配置，不能写死。
9. **不编结果**：测试没跑就说没跑；拿不到真机数据就标 ○，不估算冒充。

---

## 4. 剩余任务（按优先级）

> **2026-10-27 复核（以仓库代码/报告为准，避免重复开发）**：
> R1 ✓（`tests/eval_pn.py` + `docs/eval/p1_vs_pn_20261027.md`，QUICK 已登记）；
> R3.1 ✓（`select_workers` + `required_caps`）；R3.3 ✓（`extra_sig`）；
> R3.4 ✓（`tests/failure_injection_test.py`）；R4 ✓（`strategy_hint`，T24）；
> R5 工具面 ✓（`agent_orchestrate` + `tests/mcp_orchestrate_test.py`），
> R5 协议面 ✓（`tests/mcp_server_test.py`：stdio e2e + EOF 退出，实跑通过）；
> R2 阶段 0-3 ✓（真机证据见 `docs/eval/r2_real_device_20261025.md`），阶段 4 ◐；
> R3.2 跨设备写锁 ◐（需第二台对端）；R6 A2A ○。
> 下面保留原始做法说明，已完成项按此状态表为准。

### R1 · G7 评测（不需要真机，最先做）

**目标**：固定任务集，比较 P=1 与 P=2 的成功率、步数、耗时、证据覆盖率、Delivery 合法率、重试次数。

**做法**：

- 新建 `scripts/eval_pn.py`（或 `tests/eval_pn.py`），复用 `run_self_orchestrated`。
- P=2 用**假 peer**（照 `tests/self_orchestration_test.py` 的 `_TrackPeer/_LivelyPeer/_RecoverPeer` 契约），不要依赖真设备。
- 任务集至少 8 个：单步成功、两步独立、依赖链、验收失败修复、unknown、queued 回捞、peer 失败本地兜底、写作用域冲突。
- 指标从 `res` 里取：`steps`、`status`、`evidence`、`delivery`、`attempts`、`parallelism`；耗时用 `time.monotonic()`；token 用现有 usage 快照（拿不到就写 `null`，不估算）。
- 报告：`docs/eval/p1_vs_pn_2026xxxx.md`，附命令、原始 JSON、结论。

**门槛建议**（可评审调整）：

- P=2 成功率 ≥ P=1；
- 证据覆盖率 ≥ P=1；
- 写作用域冲突场景必须 `max_active==1`；
- 耗时不作为唯一指标，避免假 peer 的 sleep 造成误导。

**产出**：脚本 + 报告 + `run_quick` 登记（若脚本是测试）。

---

### R2 · 真机 P≥2（需要两台设备）

**目标**：两台真设备、同一 `trace_id`、证据闭环、`fetch_status` 回捞。

**前置**：`agents_lang` 的 token、self_name、peer 名册、host/端口互通；先跑 `hello`/`status`。

**步骤**：

1. A/B 互相 `hello`，名册可见；A 能 `delegate` 到 B。
2. A 跑一个带证据的任务，B 执行；B 的 done 存档按 **step task_id** 落盘。
3. A 用 `transport.fetch_status(B, task_id)` 取回 TaskResult；`trace_id` 两端一致。
4. 跑一个长任务（B 先回 `accepted`），验证 A 的 `_recover_queued` 能回捞并续跑。
5. 记录两端 trace/journal、命令、时间。

**验收**：命令 + 日志 + trace JSON；失败要如实标，不能拿假 peer 结果冒充真机。

**没有设备就停在 ○**，不要伪造。

---

### R3 · Mesh 增强（可先做假 peer 测试）

#### R3.1 caps 能力卡调度

- 读 `agents_lang/caps.py`：`build(load_tools=False)`、`cached(name)`、`probe(peer)`、`route(need_tags)`。
- 在 `PeerWorker.available()` **之外**做筛选（不要在 `available()` 里发网络请求）：
  建议新增 `select_workers(workers, required_caps)`，用缓存 caps；缓存缺失时降级为可用，不阻塞。
- 步骤可带 `required_caps`（只加字段，不改名）；没有匹配 peer 时本地兜底。
- 测试：假 peer 带不同 caps；只有匹配者接到活；无匹配走本地；不触发 `tools.ensure_loaded()`。

#### R3.2 跨设备写锁（先明确边界）

- **同一主调度器**：`_batch_ready` 已按 `write_scopes/outputs` 把同路径步骤拆批；这层已够。
- **两个独立主调度器**同时写同一路径：当前没有共享锁服务。不要用黑板硬凑。
  可选方案：共享数据根上的原子锁文件（`O_EXCL` + TTL）或外部协调者；没有共享基础设施就明确标“不支持”，不要假装有锁。
- 测试：同主同路径仍串行（T22 守）；跨主场景若实现，必须有并发测试和失败注入。

#### R3.3 `extra_sig`

- 现有 `protocol.canonical()` 只签 `proto/id/kind/from/to/ts/text`，`extra` 不签。
- 新增可选 `extra_sig`：对 `extra` 的规范串做同一 HMAC；有则验，无则兼容旧端。
- 不要动 evidence 的位置（仍在 `text` 里）。
- 测试：篡改 `extra` 验签失败；老信封无 `extra_sig` 仍可收；错误口令 fail-closed。

#### R3.4 失败注入

- 网络分区、重复投递、租约过期、冲突编辑四类，全部用假 transport/假 peer 做确定性测试。
- 每类给出期望：重投不重复执行、TTL 过期可再认领、queued 不丢、冲突步骤不同批。

---

### R4 · T5 路由接线（小，不需要设备）

- `arch/catalog.route(task_features)` 当前只返回建议字符串。
- 在 `_plan`/`_prep_step` 计算特征：`peers`（有无可用 worker）、`risk`、`candidates`、`budget`、`platforms`，调用 `route`，把结果写入 `plan["strategy_hint"]` / `step["strategy_hint"]`。
- **只做提示**：写进 prompt 的“建议策略”和 journal；不改变 `agent.architecture`、不改执行路径。
- 测试：有 hint 时输出包含建议；无 hint 时行为与今天一致；缺 verifier 仍退回 `react`。
- 新增 T24，登记 run_quick。

---

### R5 · MCP（P3，薄适配）

**进展（2026-10-27）**：`mcp/server.py` 已暴露 `agent_run` / `agent_recall` /
`agent_orchestrate`，并有 `tests/mcp_orchestrate_test.py` 钉住登记与注入接线。
本轮补协议面 `tests/mcp_server_test.py`（initialize/tools/list/未知工具/resources
+ 真 stdio e2e），并修复 **stdin EOF 后服务端空转**（`_read()` 区分 EOF/空行）。
✅ **实跑通过**：`_t_mcp_run.txt` → `MCP stdio 契约测试全部通过`；
`_t_run_254.txt` → 该套件 `0.3s（退出码 0）`。

- 先读 `xlly_harness/mcp/README.md`、`client.py`、`server.py`、`stdio.py`、`tools.py`。
- 目标：把 `run_agent` / `self_orchestration` 作为 MCP 工具暴露；**不重写工具实现**，不引第三方依赖。
- 权限/审计沿用现有 MCP 与 safety 机制。
- 验收：一个 stdio e2e 调用 + 工具清单 + 文档；无新依赖。

---

### R6 · A2A（P4，后置）

- 只做真实对接需要的子集；读 `docs/ai/DISTRIBUTED.md` 与 `agents_lang`。
- 不建第二套 Mesh；不替 `agents_lang` 的签名/名册/传输。
- 验收：一个互操作测试 + 文档；全集不做。

---

## 5. 每次改完的验证（一条命令块）

```powershell
cd e:\xlly-portable\xlly-harness
$env:PYTHONUTF8="1"
$env:PYTHONIOENCODING="utf-8"
$log = "_t_handoff_check.txt"
"=== compileall ===" | Out-File -Encoding utf8 $log
python -m compileall -q xlly_harness 2>&1 | Out-File -Append -Encoding utf8 $log
"=== self_orchestration ===" | Out-File -Append -Encoding utf8 $log
python tests/self_orchestration_test.py 2>&1 | Out-File -Append -Encoding utf8 $log
"=== static_scan ===" | Out-File -Append -Encoding utf8 $log
python tests/static_scan_guard_test.py 2>&1 | Out-File -Append -Encoding utf8 $log
"=== run_quick ===" | Out-File -Append -Encoding utf8 $log
python tests/run_quick.py --strict 2>&1 | Out-File -Append -Encoding utf8 $log
"=== done ===" | Out-File -Append -Encoding utf8 $log
```

**DoD**：上述全绿 + 新测试登记 + arch HTML 徽标更新 + tasks/checklist/CHANGELOG/Spec 同步 + 可回滚开关。

---

## 6. 状态更新规则

- ✓：代码 + **真实命令输出**通过；
- ◐：代码已落、回归未跑；
- ○：未开始/旧件复用；
- 不把 ◐ 提前改 ✓；没跑就说没跑。
- 每次更新 `docs/design/arch/xlly_next_arch.html` 底部日期与徽标。

---

## 7. 已知坑（别踩）

- **本地执行必须在主线程**：`STATE` 是进程级；对端才能进线程池。
- **租约是进程内 `_LEASES`**，TTL 900s；成功即释放，`queued` 保留；进程重启会丢租约。
- **幂等键 = step task_id**：`_run_with_lease` 会把 step `task_id` 写进执行 ctx；不要退回“ctx 用 run 级 task_id”，否则对端 done 存档键与主端不一致，queued 回捞查不到。
- **`fetch_status` 读的是对端 done 存档**：key 必须是发送时的 task_id；查不到按“还在排队”，不要当失败。
- **`_recover_queued` 每轮 + 收尾各一次**：不要写成无限轮询；对端没完成就保持 queued、保留租约。
- **写作用域归一化**：Windows 先 `normcase` 再换回 `/`；macOS 大小写不敏感卷用 `casefold`；目录包含也要判。
- **`extra` 不签名**：证据在 `text`；不要把 evidence 塞回 `extra`。
- **`verdict=unknown` 仍是 `status=done`**：整体 `ok` 只要求 done，不要求全部 pass；这是待评审的产品口径，不要静默改。
- **`catalog.route` 只建议**：不要拿它直接改执行路径。
- **旧 `_call_loop`**：G7 前保留回滚；G7 通过后再删。
- **Shell/终端**：本会话 IDE Shell 不可用、Computer Use 禁止启动终端；用宿主机终端跑上面的命令块，别反复重试启动。

---

## 8. 待产品决策（不要擅自改）

1. `ok` 是否收紧为“全部 pass + 证据非空”（现在只看 done）。
2. `unknown` 步骤是否降级为 failed（现在 done + caveat）。
3. `extra_sig` 是否强制（现在计划为可选、兼容旧端）。
4. 跨主调度器写锁：是否引入共享锁基础设施，还是明确不支持。
5. MCP/A2A 的对外认证与权限边界。

---

## 9. 接手第一天清单

- [ ] 读 §2 的文档与代码。
- [ ] 跑 §5 命令块，确认 25 组 + run_quick 全绿。
- [ ] 选 R1（G7 评测）开工；不需要设备。
- [ ] 有设备再做 R2；没有就先把 R3.1/R3.3/R4 做掉。
- [ ] 每完成一项更新 arch HTML + tasks/checklist + CHANGELOG。
- [ ] 不 push 远端、不删版本、不绕开关。
