# agent's lang v2 设计稿：从「设备互喊」到「分布式编队协作」

状态：**[2026-10-17] 已全部落地（M1–M7 ✅，随 0.30.0 发布）** ｜
证据：`HANDOFF.md` §73–§79（每节真实输出）｜ 上游：
[`agents_lang_design.md`](agents_lang_design.md)（v1，已落地）｜ 版本：**0.30.0**
本文口径（本次已拍板）：验证=**离线全验 + U盘↔云真机逐条清单**（手机侧等设备）；**零模型花费**
（真机全部用桩执行器）；安全=**per-peer HMAC 子口令**（维持零依赖）；**不做**端到端加密 / 中继 / 逐台公私钥。

---

## 0. 定位与不变式

**一句话**：v1 让两台设备上的 agent 能互相喊话；v2 让一队设备（U盘 / 手机 / 云）成为
一台**可编排、可靠、可见、可续用**的分布式协作体。

本稿所有设计都受以下不变式约束（与根级 `xlly.md` 一致）：

1. **默认行为逐字节不变**：新能力一律 opt-in、配置开关默认关。
   *唯一例外*：防重放时间窗（§5.1.1），属安全修复，默认开（600s），并给出关回旧行为的旋钮。
2. **零新依赖**：只用标准库（`tests/no_new_deps_test.py` 守着）。
3. **不编数字**：拿不到远端用量就记 `unknown`，绝不估算冒充实测。
4. **离线可验**：每项能力要么在双进程回环夹具上可验，要么明确标「未验证」。
5. **委托 ≠ 提权**：远程来的活=一段普通用户输入，审批/权限门照旧（v1 口径，v2 不变）。
6. **不做中继**：只我 ↔ 你；跨 NAT 靠「编排者本身在云上 + worker pull」，不转发第三方消息。
7. **改动先备份**：`*.bak-<日期>-<原因>`；动代码前先量（startup bench / 消息延迟基线）。

---

## 1. 现状与缺口（逐条带代码证据）

v1 已具备（不重复造）：签名信封协议、名册（config + JSON 双源）、主从模式、pull 队列、
每设备独立会话、TLS 固定指纹、IPv6 优先多地址、CLI/工具/设置三入口、
**双进程回环测试基建**（`tests/_lang_dev_server.py`，本稿所有离线验证的基础）。

| # | 缺口 | 证据（file:line） | 后果 |
|---|---|---|---|
| G1 | pull 任务取走即标 `delivered`，无租约/重试；worker 崩溃=任务**永久丢失** | `agents_lang/registry.py:366`（`take_queued`） | 委托不可靠 |
| G2 | 无幂等：同一条 task 重复投递=重复执行 | `agents_lang/service.py:107`（`_run_task_async` 无 task_id 去重） | 重试即双跑 |
| G3 | push 模式「已接手」的异步结果**不会自动回传**主（只落 worker 自己的收件箱） | `service.py:120`（`push_inbox` 落本机） | 主只拿到「已接手」 |
| G4 | 无进度、无取消：长任务全程黑箱 | `service.py:159`（等到超时先回） | 无法观察/叫停 |
| G5 | 验签不看 ts 新鲜度、不记 id：截获信封可**重放** | `protocol.py:178`（`verify` 只比 HMAC） | 重放可重复触发 task |
| G6 | 无能力清单：哪台有什么工具/技能/资源，模型只能猜 | `service.py:40`（`status_payload` 只有 5 个字段） | 路由靠人填 tags |
| G7 | 编排只在本机：union/team 不跨设备 | `arch/union.py`（全本地 `ctx.ask/run_loop`） | 多设备算力闲置 |
| G8 | 续用靠文件同步（adb/ssh 全量），无会话接力/记忆增量 | `docs/三端同步.md` | 换设备接不上话头 |
| G9 | 编队不可见：无版本漂移检测、无跨设备 trace、无设备间审计 | `server/routes_agents_lang.py:39`（hello 无版本） | 两端不一致还在互派活 |
| G10 | 连接靠手填 IP:端口；pull 延迟=一个轮询周期（默认 10s） | `docs/agents_lang_design.md` §8.1/8.2 | 换网即失联 |
| G11 | 群口令对称共享：泄一台=全泄 | `protocol.py:108`（`secret` 单一来源） | 内部冒充面大 |

**可追溯矩阵**（验收要求：每条缺口→设计节→测试用例，§8 有完整用例清单）：

| 缺口 | 设计节 | 测试组 |
|---|---|---|
| G1 G2 G3 | §5.1.1–5.1.3 | A-01..05 |
| G4 | §5.1.4 | A-06..10 |
| G5 | §5.1.1 | A-11 |
| G11 | §5.1.6 | A-12 |
| G6 | §5.2 | B-01..05 |
| G9 | §5.3 | E-01..05 |
| G7 | §5.4 | C-01..07 |
| G8 | §5.5 | D-01..06 |
| G10 | §5.6 | F-01..06 |

---

## 2. 总体架构

```
                    ┌── 云主机 agent（常驻 hub：编排者 / 队列 / 面板）──┐
                    │   pull / long-poll（worker 主动来取）            │
   U盘(Win) ◄──────►┤   所有信道：签名 + 防重放 + 幂等 + 租约           ├◄──► 手机(Termux)
   caps/委托/接力     │            进度 / 取消 / 用量回收                 │    caps/委托/接力
                    └──────────────────────────────────────────────────┘
```

- **拓扑自由**：任何一台都能当编排者；云主机因常驻 + 公网，是 NATed 设备的天然集结点
  （worker 用 pull/long-poll 来取，不要求云做消息中继）。
- **v2 分层**（新东西全部挂在 v1 之上，L0 主循环 `agent/loop.py` 结构不动）：

```
L4 编队层   fleet 视图 / 分布式编排（union ASSIGN、fleet 扇出）/ 会话接力
L3 数据层   幂等存档(done) / 租约 / 能力清单缓存 / 审计 / handoff 包
L2 守卫层   防重放 / 限流 / per-peer 口令验证链（guard.py）
L1 协议层   信封 v2 增量字段 + 新 kind（progress/cancel/handoff）+ 控制动作扩展
L0 传输层   transport（urllib，零依赖；long-poll；控制动作）
```

- **模块落点**（新 4 个文件 + 改动清单）：

| 文件 | 新增/修改 | 职责 |
|---|---|---|
| `agents_lang/guard.py` | 新 | 新鲜度窗 / 已见 id 去重 / 限流 / 审计写入（纯逻辑，易测） |
| `agents_lang/caps.py` | 新 | 能力清单组装 + 60s 缓存（懒加载，不许把 `tools.ensure_loaded` 拉进启动链） |
| `agents_lang/router.py` | 新 | **纯函数**路由排序（rank_peers），零网络零全局 |
| `agents_lang/handoff.py` | 新 | 接力包校验 / 序列化 / 落盘（大小硬上限） |
| `agents_lang/fleet.py` | 新 | `/fleet` 一屏渲染（给 CLI 与测试共用，返回字符串列表） |
| `protocol.py` | 改 | `KINDS` 加 `progress/cancel/handoff`；新增 `check_fresh()` 辅助 |
| `registry.py` | 改 | outbox 记录 v2（租约/尝试数）、`done` 幂等存档、discovered 条目 |
| `transport.py` | 改 | 控制动作扩展（progress/cancel_poll/task_status/trace_fetch）、fetch 带 wait、`ts` 修复 |
| `service.py` | 改 | 幂等执行、进度钩子、取消注册表、用量回显、handoff 接收 |
| `server/routes_agents_lang.py` | 改 | guard 接入、新动作、peers 扩展（版本/outbox 摘要） |
| `tools/agents_lang_tools.py` | 改 | `peer_caps` / `peer_route` / `peer_handoff`；`peer_task` 加进度与取消 |
| `cli/slash_commands.py` | 改 | `/agents caps\|route\|cancel\|handoff\|resume\|secret\|discover`、`/fleet` |
| `config.py` + `config_loader.py` + `cli/setup.py` | 改 | 新旋钮（§7 总表）三处同登记 |
| `scripts/xlly_lang_poll.py` | 改 | long-poll、取消轮询、进度上报 |
| `arch/fleet.py` | 新 | 扇出共识架构（opt-in，默认架构仍是 react） |
| `arch/union.py` | 改 | 可选 ASSIGN 阶段（分布式 union） |
| `boot/daemon.py` | 改 | 可选 UDP 信标监听（仅当 discovery 打开） |

- **启动预算铁律**：以上所有新 import **必须按需导入**（函数内、保留别名，见 `xlly.md` §2.9）；
  合并后跑 `scripts/xlly_startup_bench.py`，**启动链模块数不许涨**（机制级证据，比墙上时间可靠）。

---

## 3. 协议 v2 线格式（增量，全部向后兼容）

### 3.1 信封字段（在 v1 基础上新增，全部可选）

```
{
  "proto": "xlly.agents.lang/1",      # 保持不变：canonical 签名含 proto，不能动
  "id": "...", "kind": "...", "from": "...", "to": "...", "text": "...", "ts": 1234.5,
  "reply_to": "...", "task_id": "...",
  "extra": {
     "trace": "t-...",                # [新] 分布式跟踪 id（不参与签名——见 §3.5）
     "usage": {"prompt":n,"completion":n,"total":n,"calls":n,"model":"","source":""},
     "caps":  { ... },                # [新] 能力清单（§5.2.1）
     "handoff": { ... },              # [新] 接力包（§5.5.1）
     "want_usage": true,              # [新] 请求对端在回信里带 usage（不设=不带）
     "want_progress": 30,             # [新] 请求对端按秒节流上报进度（不设=不上报）
     "task_status": "done",           # 既有字段的口径扩展（refused/error/cancelled）
     "cached": true,                  # [新] 幂等缓存命中
  },
  "sig": "..."
}
```

**不参与签名**的理由：`canonical()` 只签 `proto|id|kind|from|to|ts|text`（v1 既定）。
`extra` 改动会让对端验签失败——这是 v1 刻意的（防篡改）。新增字段一律放 `extra`，
**签名覆盖范围内的字段一个都不改**。

### 3.2 新 kind（`KINDS` 元组扩展）

| kind | 方向 | 语义 | 回信 |
|---|---|---|---|
| `progress` | worker → master | 长任务进度：`task_id` + `text`（人话一句）+ `extra.phase/step/tokens` | 回 `reply` 当**投递 ACK**，不要求 master 处理 |
| `cancel` | master → worker | 请求取消 `task_id` 的任务（合作式，步骤间生效） | 回 `reply` 带 `extra.cancel_state`：`stopped`/`running`（下步停）/`unknown`/`too_late` |
| `handoff` | 任意 → 任意 | 会话接力包（`extra.handoff`，§5.5.1） | 回 `reply` 带 `extra.handoff_stored: true/false` |

旧端（v1）收到新 kind 的既有行为：回 `reply` 明说「这个类型我不处理」——**不伪装成功**，
符合 v1 错误口径，无需协议号升级。新端在 `hello` 回包里加 `"v": 2` 作为能力提示（免签、非敏感）。

### 3.3 队列控制动作扩展（POST `/v1/agents/lang/queue`，均需控制签名）

| action | 调用方 | 请求 | 返回 |
|---|---|---|---|
| `fetch`（既有，加 `wait`） | worker | `{wait: 0..25}` | `{tasks:[...], cancels:[task_id...]}` |
| `result`（既有） | worker | 同 v1 | 同 v1 |
| `progress`（新） | worker（pull 模式） | `{task_id, text, phase?, step?}` | `{ok:true}`（落 master outbox 的 progress 日志） |
| `cancel_poll`（新） | worker（pull 模式，跑任务时定期问） | `{task_id}` | `{cancel: true/false}` |
| `task_status`（新） | master | `{task_id}` | `{status, progress_tail, result?, error?}`（来自 worker 的 done 存档） |
| `trace_fetch`（新） | master | `{task_id}` | `{trace: {...recorder 记录...} | null}` |

**`ts` 修复**：v1 的 `transport._control` 把 `ts` 默认成 `0`（`transport.py:284`），
导致控制请求无法参与新鲜度校验。v2 发送端改为真实时间戳；接收端规则见 §5.1.1
（`ts=0` 视为旧版端点，仅跳过时间窗、不跳过验签）。

### 3.4 任务生命周期（终态口径）

```
master 侧                         worker 侧
queued/pending ──push 直发────►  （无状态）
      │                              │ 幂等检查（done 存档）
      │                              ├─ 命中 → 回缓存结果（cached=true）
      └─pull 排队(outbox)            └─ 未命中 → 执行
            │  fetch（租约）              ├─ progress*（按 want_progress）
            │  lease 到期且未完           ├─ cancel 到达 → 合作式停下
            └─ 回收重投（≤max_attempts）  └─ 完成 → done 存档
master 收结果的三条路：
  ① push 模式且 worker 能回连 master → worker 主动 POST reply（best-effort，§5.1.3）
  ② 任一侧可查 → master 调 task_status 拉取
  ③ pull 模式 → master /agents results 直接看 outbox（既有）
```

终态枚举：`done` / `error`（执行异常）/ `refused`（对端关闭委托）/ `cancelled` /
`failed`（重投超限）/ `unknown`（远端报错或不可达，**绝不冒充成功**）。

### 3.5 trace 不参与签名的边界

`extra.trace` 是**软关联**：中间人可改（改了就断链，但骗不了内容）。
真正的防篡改是签名覆盖的 `task_id` 与正文——trace 只用于观测，不作为决策依据。

---

## 4. 数据与状态 schema

### 4.1 outbox 记录 v2（`data/agents_lang_outbox.jsonl`，追加字段，旧记录可读）

```json
{
  "id": "q...", "to": "phone", "kind": "task", "text": "...",
  "ts": "2026-10-17 10:00:00", "status": "pending",
  "attempts": 0, "max_attempts": 3, "lease_until": 0,
  "cancel_requested": false, "progress": ["…最近 5 条…"],
  "result": "", "done_ts": "", "trace": "t-...", "stored": true
}
```

- **租约规则**：`fetch` 使 `attempts+=1`、`lease_until=now+AGENTS_LANG_LEASE_SECONDS`；
  完成前再次被任何列表/取件操作看到且已过期 → 回到 `pending`；`attempts>max_attempts` → `failed`
  （result 内写「重投 N 次仍未完成」）。旧记录缺字段按 `attempts=1, lease_until=0` 处理。
- **cancel 标记**：master 侧置 `cancel_requested=true`；fetch 响应带 `cancels` 列表；
  worker 完成回传后清标记。

### 4.2 幂等存档 + 结果档（新文件 `data/agents_lang_done.json`）

```json
{ "tasks": { "<task_id>": {
    "status": "done", "text": "…结果（上限 16000 字，超限显式截断标记）…",
    "ts": "...", "seconds": 12.3, "attempts": 1,
    "usage": {...}|null, "trace_id": "t-...", "from": "usb" } },
  "updated": "..." }
```

- 写入用 `utils.io.save_json`（原子写 + fsync 口径与 outbox 对齐，`registry.py:324` 已树立先例）。
- 保留：最近 `AGENTS_LANG_DONE_KEEP=200` 条（LRU 淘汰，淘汰时只删正文不删状态？→ 简化为整条删）。
- 截断规则：正文 ≤16000 字；超限保留头 12000 + 尾 3500，中间插
  `\n…[已截断 N 字，完整结果在 <设备名> 的执行日志]…\n`（显式标记，守「输出完整」）。

### 4.3 能力清单缓存（新文件 `data/agents_lang_caps.json`）

```json
{ "peers": { "phone": { "caps": {...}, "fetched": "ts", "ttl": 300 } }, "updated": "..." }
```

### 4.4 审计（新文件 `data/agents_lang_audit.jsonl`，开关默认关）

每行一条：`{ts, dir:"in|out", kind|action, from, to, task_id, code, decision:"allow|deny",
reason, remote_ip, ms}`。正文只存 `sha1前8位 + 长度`（不把内容抄第二遍）。
轮转：>4MB 改名 `.1`（保留 1 份）。**密钥/签名一律不落日志**。

### 4.5 peers 端点响应扩展（GET `/v1/agents/lang/peers`）

在 v1 基础上加：`"version"`、`"git"`、`"outbox_summary": {"pending":n,"delivered":n,
"done":n,"error":n,"failed":n,"cancelled":n}`、`"caps_age": 秒|null`。旧调用方多收字段不受影响。

---

## 5. 子系统设计

### 5.1 A · 可靠投递（治 G1/G2/G3/G4/G5/G11）

#### 5.1.1 防重放（guard.py）【代码闸】
- 接收侧顺序：`验签 → 新鲜度 → 已见 id → 业务`。
- 新鲜度：`AGENTS_LANG_MAX_SKEW=600`（默认**开**）；`|now-ts|>skew` → `409` + 人话原因。
  `ts` 缺失或 `0` → 视为旧版端点：**只跳过时间窗，不跳过验签**（混合版本窗口期可用的折中，
  残余风险=旧端消息可被重放直到两端升级完，写进 §10）。
- 已见 id：内存 LRU（512 条，TTL=skew）。重复且命中 done 存档的 `task` → 走缓存回信（§5.1.2）；
  其余重复 → `409 重复消息（已处理过）`。重启丢失 LRU 的残余风险写进 §10。
- 关回旧行为：`AGENTS_LANG_MAX_SKEW=0`。

#### 5.1.2 幂等执行（service + registry）【代码闸】
- `task` 进入执行前查 done 存档：命中 → 直接回缓存结果（`extra.cached=true`，不计 attempts）。
- 执行完成/失败都写 done（含 `cancelled`）。
- 语义声明：**task 文本应可安全重放**（写进工具描述与设计文档）；正文带副作用的委托
  由主自行负责用新 task_id 表达「这是另一件事」。

#### 5.1.3 异步结果回传（治 G3）
- worker 执行完（不论 push/pull 发起）：
  1. 先写 done 存档（先落盘后发货，掉电不丢）；
  2. 查名册里 `from` 是否有可达地址 → `transport.send()` 主动回一条 `reply`
     （`task_id` + `extra.task_status/usage/cached`）；不可达/失败 → 如实记录，不重试风暴
     （一次，失败即止）。
- master 收 `reply` 既有行为（落收件箱）即完成闭环；CLI `/agents results` 同时显示
  outbox 与收件箱结果。

#### 5.1.4 进度与取消
- **进度**：仅当 task 信封 `extra.want_progress=N`（秒）时启用。
  push 模式：worker 的 hook 按节流间隔 `transport.send(kind="progress")` 回发；
  pull 模式：走 `queue action=progress`。master 把进度写进 outbox 记录的 `progress`
  环形缓冲（保留 5 条）+ 收件箱（kind=progress，列表可过滤）。
- **取消（合作式，唯一口径）**：
  - push：master 发 `kind=cancel`；worker 路由层把 `task_id` 写进**进程内取消集**；
    运行中的 hook 每次事件查一次（本地内存，零网络）→ 触发即抛内部异常 `Cancelled`，
    由 runner 捕获、落 status=`cancelled`、正常回信。
  - pull：worker 执行长任务时，hook 按 `AGENTS_LANG_CANCEL_POLL_INTERVAL=15`s 调
    `queue action=cancel_poll`；master 在 fetch 响应与 cancel_poll 两处暴露取消请求。
  - 边界：cancel 到达晚于完成 → 回 `too_late`，不改终态（幂等）；**只有 `task` 可取消**，
    `notify/ping` 等瞬时消息无取消语义。
  - **实现校验点（进实现清单）**：`run_agent` 的 hook（`agent/loop.py:778` 注释的
    `hook(event_type, data)`）抛异常时主循环的传播路径必须先写一个针脚测试钉住；
    若主循环吞异常，退路=hook 返回哨兵 + `check_inbox` 注入停止指令（§9 里程碑 M1 门槛）。
- 取消后 worker 仍写 done 存档（status=cancelled），保证「取消」本身也幂等。

#### 5.1.5 限流与审计
- 限流：内存令牌桶，键=`from`（消息口）/`from+IP`（队列口）；
  `AGENTS_LANG_RATE_LIMIT_PER_MIN=0`（默认关）；触发 → `429` + `Retry-After`。
- 审计：§4.4；`AGENTS_LANG_AUDIT=false`（默认关，opt-in 规则）；建议开启并写进三端手册。

#### 5.1.6 per-peer HMAC 子口令（治 G11）【代码闸】
- 名册 peer 新增可选字段 `secret`（只存 `data/agents_lang.json`，编辑入口：设置界面 /
  `/agents secret set <name>`；显示永远打码；不落审计、不进日志、不参与 `peers` 端点回显）。
- **签名**：`sign(env, peer.secret or 群口令)`——发给某台用与该台的共享口令。
- **验签链（接收侧）**：按 `from` 查名册：
  - 该 peer 配了 `secret` → **只认它**（群口令不再兜底，否则成对保护形同虚设）；
  - 未配 `secret` → 认群口令（v1 行为，逐台平滑升级）。
- **队列控制**同理（控制信封的 `from` 走同一条链）。
- 升级顺序写进 §11：先升两端版本，再逐对配 `secret`；没配的对行为与 v1 逐字节一致。
- 明确不做：逐台公私钥/端到端加密（stdlib 无 ed25519/AEAD，与零依赖红线冲突，§10 非目标）。

**改动文件**：`guard.py`(新) / `registry.py` / `service.py` / `routes_agents_lang.py` /
`transport.py` / `protocol.py` / `config.py` / `config_loader.py` / 设置界面 / CLI。

### 5.2 B · 能力清单与路由（治 G6）

#### 5.2.1 能力清单（caps.py）
```json
{ "v": 2, "version": "0.30.0", "git": "abc1234", "platform": "win", "python": "3.12.1",
  "model": "deepseek-…", "arch": "react", "role": "master", "busy": "",
  "tools": {"loaded": false, "count": null, "tags": ["win","office"]},
  "skills": {"count": 39, "digest": "sha1:…"},
  "resources": {"battery_pct": null, "charging": null},
  "ts": 1234.5 }
```
- **性能红线**：组装 caps 不许触发 `tools.ensure_loaded()`（启动链大头，0.4–0.7s）。
  `tools.loaded=false` 就如实说没加载；`peer_caps` 工具显式请求时才在工作线程里加载并缓存 60s。
- `tools.tags` 来源：平台固有标签 + `AGENTS_LANG_CAPS_TAGS`（手填，如 `gpu,lte`）——确定性，零扫描。
- 获取通道：`peer_ask(action 扩展)` → `status` 回信 `extra.caps`（懒构建 + 60s 内存缓存）；
  落 §4.3 缓存供离线查看。

#### 5.2.2 路由（router.py，纯函数）
```python
def rank_peers(peers, caps_by_name, need_tags=(), prefer_idle=True, now=None) -> list[dict]:
    """返回 [{name, score, reasons}]，降序稳定排序。零网络、零全局、可表驱动测试。"""
```
评分（全部可解释，写进 reasons）：标签命中 +3/个；caps 新鲜(<300s) +2；
cancelled 空转/离线 → 直接排除；空闲（busy 为空）+2；版本一致 +1；caps 缺失 -1；
同分按名册出现顺序（稳定）。**这是建议不是命令**：模型/架构层拿它做决策依据，
最终选择仍可被显式指定覆盖（`peer_task name=`）。

#### 5.2.3 表面
- 工具：`peer_caps(name)`（看清单）、`peer_route(task, tags="")`（看建议+理由）。
- CLI：`/agents caps [name]`、`/agents route <任务> [--tags a,b]`。
- 版本漂移：`/fleet`（§5.3）与 `peer_caps` 都对比 `version/git`，不一致时**显著提示**
  （治「两端代码不一致还在互派活」）。

**改动文件**：`caps.py` / `router.py`(新) / `transport.py` / `tools/agents_lang_tools.py` /
`cli/slash_commands.py` / `config.py`。

### 5.3 E · 编队观测（治 G9）

#### 5.3.1 `/fleet` 一屏（fleet.py，返回字符串列表，CLI 与测试共用）
内容（每台一行 + 汇总）：
```
我是 usb（win）｜ 0.30.0 ｜ 名册 2 台 ｜ 本地队列 pending 1
● cloud  online  0.30.0       master  busy=—     队列 p0 d0 done12 fail0   最近 09:12 完成
● phone  online  0.29.0(!)    worker  busy=整理相册 队列 p2 d1 done3  fail0   版本漂移
○ box    offline（连不上，最后在线 2 小时前）
```
- 数据源：`hello`（3s 超时，`AGENTS_LANG_FLEET_TIMEOUT=3`，逐台串行但受名册规模约束）+
  §4.5 peers 扩展 + §4.3 caps 缓存。**不触发模型调用、不花钱**。
- 版本漂移行：本地 `version/git` vs 对端，标 `(!)` 并给建议（先同步代码再互派活）。
- Web 控制台「编队」页：复用 `/v1/agents/lang/roster`（已有）+ peers 扩展；Vue 页面薄，
  放 M3 可选交付，不阻塞 CLI。

#### 5.3.2 分布式 trace
- master 派活：`recorder.span("agents_lang.delegate", meta={peer,task_id})`，信封带
  `extra.trace=current_trace_id()`（无 trace 上下文则不设）。
- worker 执行：`recorder.start_trace("remote:<from>")`，trace_id 与 task_id 的映射写 done 存档。
- 查看：`/fleet trace <task_id>` → 本地 span + `trace_fetch` 拉远端记录，按时间线合并渲染
  （复用 `trace/viewer`）；远端取不到就如实标「远端 trace 未取到」。

#### 5.3.3 持续体检（opt-in）
- 用既有 scheduler/triggers（`events/triggers.py` + `events/actions.py:ACTIONS`）注册
  `fleet_health` 动作：调 `scripts/xlly_dual_health.py --json` → 写收件箱 + 事件总线。
  默认不加任何 schedule；文档给一条示例配置。
- **实现校验点**：先读 `events/actions.py` 确认动作注册模式，缺 `fleet_health` 才补。

**改动文件**：`fleet.py`(新) / `slash_commands.py` / `routes_agents_lang.py`(peers 扩展) /
`recorder` 调用点 / `events/actions.py`（可选）。

### 5.4 C · 分布式编排（治 G7，旗舰）

#### 5.4.1 分布式 union（`arch/union.py` 扩展，opt-in）
- 现有 SPLIT→BUILD→SEAM→MERGE 不动。新增 **ASSIGN**（SPLIT 后、BUILD 前）：
  - SPLIT 提示词已产 lane（含 `requires/provides`）；v2 在提示词里附**编队清单**
    （名册名 + tags + caps 摘要，来自 §5.2，无网调用），要求 planner 给每个 lane 可选的
    `"device": "<名册名>"` 提示。
  - ASSIGN 用 `router.rank_peers` 校验提示（提示的设备离线/无能力 → 按路由改派或留本机），
    产出每 lane 的 `assignee`（代码决定，模型只是建议）。
  - BUILD：`assignee=本机` 走原路径；`assignee=对端` 走注入的
    `ctx.data["peer_runner"](peer, prompt) -> {"ok","text","status","seconds"}`，
    默认实现= `transport.delegate`（带 `extra.want_usage`）。
  - SEAM/MERGE 完全不变（代码硬闸；远端产出与本地产出同构——都是 lane JSON/文本）。
- **降级口径**（默认宽松）：对端不可达/被拒/超时 → 该 lane **回退本机执行**，
  evidence 记 `{"lane": n, "fell_back": true, "why": "..."}`，交付物「平台矩阵」段如实列出；
  `ARCH_UNION_STRICT=1` 时改为整单失败（如实报错，不硬凑）。
- 开关：`ARCH_UNION_DISTRIBUTE=0`（默认关 = 与现在逐字节一致）；`ARCH_UNION_STRICT=0`。

#### 5.4.2 新架构 fleet（扇出共识，`arch/fleet.py`）
- 流程：BRIEF（本地）→ FANOUT（同一目标发 N 台，各自独立产出方案+依据）→
  JUDGE（本地裁判：合并/挑优/列分歧，**至少 `ARCH_FLEET_MIN_RESPONSES=2` 份回应**，
  否则如实降级为「编队不可用，已本机单跑」）→ REPORT（含各设备署名与耗时）。
- 与 debate/tournament 的关系：debate 是本地多角色，fleet 是**跨设备多现实**（不同模型/平台/
  数据），裁判逻辑复用 tournament 的「先看后判」思路但代码独立、不互相 import。
- 开关：`ARCH_FLEET_PEERS="cloud,phone"`（空=架构不可用）、`ARCH_FLEET_TIMEOUT=120`、
  `ARCH_FLEET_MIN_RESPONSES=2`；注册进 arch REGISTRY（`arch/base.py` 的
  `register_defaults` 模式），**默认架构仍是 react**。
- 用量：请求 `want_usage`；回填 `state` 时 tags 标来源（`usage_source` 字段区分
  `local/remote:<peer>/mixed/unknown`，复用 `arch/base.py:330` 的 absorb_usage 口径）。

#### 5.4.3 成本口径
- 远端消耗花的是**对端自己的 key**：master 只记 `usage.remote`（拿不到=null）；
  `/ledger` 与上报里分清 `local` 与 `remote:<peer>`，不混算、不编数。

**改动文件**：`arch/union.py` / `arch/fleet.py`(新) / `arch/__init__.py`（注册）/
`config.py` / `tests/arch_fleet_test.py`(新)。

### 5.5 D · 协作状态与续用（治 G8）

#### 5.5.1 会话接力（handoff.py + kind=handoff）
- 包 schema（`extra.handoff`）：
```json
{ "id": "h-…", "created": 1234.5, "origin": "usb", "note": "接着聊部署的事",
  "summary": "≤2000 字",
  "messages": [{"role":"user|assistant","content":"…"}],
  "open_tasks": [{"id":"t-…","text":"…"}] }
```
（硬校验：messages ≤40 条、每条 ≤2000 字；open_tasks ≤10 条；总大小 ≤128KB；
至少要有 summary。）
- 接收：`AGENTS_LANG_ACCEPT_HANDOFF=true`（默认开；理由=v1 对 unknown kind 本就拒绝，
  此开关只影响 v2+ 端点，不改变任何既有端点行为）；存进 per-peer 会话
  （`agents_lang_sessions.json` 增 `handoffs` 子表，每对端保留 `AGENTS_LANG_HANDOFF_KEEP=5` 份）。
- 续用：`/agents resume <peer>` 列出该对端的接力包，确认后把 messages 追加进**当前**会话
  （交互确认，防误接）；`/agents handoff to <peer> [--session 当前]` 打包发出（默认当前会话，
  走 CLI 现有会话读取接口，实现时对齐 `cli` 的会话存储）。
- 冲突口径：接力**不是覆盖**——对端收到的是独立分支，两端各自继续；要合并由人决定
  （与「绝不盲覆盖」一致）。
- 非目标：不做自动双向会话合并、不动 SQLite。

#### 5.5.2 记忆增量交换（experimental，默认关）
- 只换 `lessons.json`（结构已确认：`{lessons:[{id,kind,summary,tags,weight,hits,created}]}`）。
- 协议：两段式控制动作——先 `lessons_digest`（{count, ids}），后 `lessons_fetch(ids)`；
  接收侧上限 ≤200 条/次、≤256KB。
- 合并：新 id 直接追加；**同 id 内容不同 → 保留本机版，对端版改名 `<id>-remote-<peer>` 追加**，
  并在 `data/_merge-inbox/agents_lang/` 留一份对账记录。skills 目录同步**本阶段不做**（体量大、
  文件多，仍走文件同步腿）。
- 开关：`AGENTS_LANG_SYNC_LESSONS=false`（默认关）。

#### 5.5.3 目标模式远程步骤（opt-in）
- `GOAL_REMOTE_STEPS=0`（默认关）。开启后：goal_mode 某步的「所需能力」本机没有、
  而编队里有对端有（用 §5.2 caps + router）→ 该步委托远程执行。
- **验证永远由目标所有者做**（本地 verify 照旧跑，evidence 标注 `device=<peer>` +
  「远端执行、本地核验」）；预算熔断按本地口径 + 远端 usage 显示，拿不到记 unknown。
- 实现点：goal_mode 引擎的步骤执行器注入（与 union 的 `peer_runner` 同构，复用同一注入协议）。

**改动文件**：`handoff.py`(新) / `service.py` / `routes_agents_lang.py` / `transport.py` /
`protocol.py`（KINDS）/ `slash_commands.py` / `goal_mode/engine.py` + `config.py`。

### 5.6 F · 发现与延迟（治 G10）

#### 5.6.1 UDP 广播信标（默认关）
- `AGENTS_LANG_DISCOVERY="off|broadcast"`（默认 `off`）；端口 `AGENTS_LANG_DISCOVERY_PORT=8766`；
  周期 `AGENTS_LANG_DISCOVERY_INTERVAL=15`s；TTL `AGENTS_LANG_DISCOVERY_TTL=60`s。
- 信标（明文、无秘密）：`{"proto":"xlly.agents.lang/beacon/1","name":"usb","port":8765,"role":"master","v":2}`。
- 发送/监听方：daemon 常驻时（`boot/daemon.py:432 run()`）按开关起监听线程；
  也可 `/agents discover --listen`（前台，调试用）。
- 入册规则：收到信标 → `learn_peer(name, 来源IP, port, tags=["discovered"])`，
  JSON 名册该条目带 `"discovered": true`；TTL 过期只清理 `discovered` 条目，
  **绝不动手动添加/配置种子**。信标无认证 → 只影响「看到」；
  真正通信仍要过签名（fail-closed 不变）。Windows 首次监听会弹防火墙授权（写进手册）。
- 局限（如实写）：跨网段/防火墙/云主机（公网）不可用；云放在名册手填/自动 IP 更新。
- 安全说明：伪造信标=投毒显示层（DoS 噪音），上限=TTL 60s 自动清；可整体关闭。

#### 5.6.2 来源 IP 自动更新
- 收到**验签通过**的消息时：若该 peer 的地址为空、或条目带 `auto/discovered` 标签 →
  更新其 host 为本次 `client_ip`（仅 http；https 经代理时 IP 不可信，不更新）。
  手动填写的地址永不覆盖（与 `learn_peer` 既有「已有不覆盖」口径一致，`registry.py:278`）。

#### 5.6.3 long-poll（把 pull 延迟从「一个周期」降到「有活即得」）
- `fetch` 请求带 `wait`（秒，上限 `AGENTS_LANG_MAX_WAIT=25`，默认 0=旧行为）。
- 服务端：在 outbox 上等（本进程内 `threading.Event` + 0.5s 文件 mtime 兜底轮询）；
  超时回空列表。`ThreadingHTTPServer`（`tests/_lang_dev_server.py:82` 同款）天然支持并发
  → 每 worker 一个挂起线程，上限受限流与名册规模约束（写进风险）。
- 轮询器：`scripts/xlly_lang_poll.py` 改为 `wait=AGENTS_LANG_MAX_WAIT` 循环，
  保留 `--interval` 作为 wait=0 时兼容路径。
- **先量后改**：合并前实测「空队列 fetch 延迟 / 有活 fetch 延迟 / 挂起线程内存」三组数字，
  与 wait=0 逐项对比后再定默认推荐值。

**改动文件**：`registry.py` / `transport.py` / `routes_agents_lang.py` / `boot/daemon.py` /
`scripts/xlly_lang_poll.py` / `config.py`。

---

## 6. 安全设计汇总

| 面 | v1 | v2 增量 |
|---|---|---|
| 来源认证 | 群口令 HMAC | + per-peer 子口令（§5.1.6），逐对平滑升级 |
| 完整性 | 签名（semantic 字段） | 不变；extra 仍不签名（防篡改用 text/task_id） |
| 新鲜度 | 无 | 时间窗 600s（ts=0 旧端豁免）+ 已见 id LRU（§5.1.1） |
| 滥用面 | 体积上限 | + 限流（opt-in）+ 审计（opt-in）+ 幂等（防重放风暴） |
| 隔离 | 白名单/worker 口径/回环防环 | 不变；发现条目仅进显示层 |
| 传输 | TLS 固定指纹（可选） | 不变；long-poll 同 TLS 路径 |
| 委托 | ≠提权（同权限门） | 不变；取消不得成为特权操作（只停自己接的活） |

**非目标（明确不做，附理由）**：端到端加密、逐台公私钥、消息中继/多跳。
理由：stdlib 无 ed25519/AEAD，与「零新依赖」红线冲突；中继属 v1 明确否决项
（`agents_lang_design.md:135`），v2 不改。

---

## 7. 配置旋钮总表（全部登记三处：`config.py` / `config_loader.DEFAULTS.agent` / 设置界面）

| 旋钮 | 默认 | 行为承诺 |
|---|---|---|
| `AGENTS_LANG_MAX_SKEW` | 600 | 唯一例外：安全修复默认开；0=回到 v1 无窗行为 |
| `AGENTS_LANG_RATE_LIMIT_PER_MIN` | 0 | 关=与现在一致 |
| `AGENTS_LANG_AUDIT` | false | 关=不产生新文件 |
| `AGENTS_LANG_LEASE_SECONDS` | 600 | 只影响 pull+超时场景（默认 pull=false 时无感） |
| `AGENTS_LANG_MAX_ATTEMPTS` | 3 | 同上 |
| `AGENTS_LANG_DONE_KEEP` | 200 | 幂等存档条数 |
| `AGENTS_LANG_CANCEL_POLL_INTERVAL` | 15 | 仅 pull 长任务且收到查询时生效 |
| `AGENTS_LANG_CAPS_TAGS` | "" | 空=不加手填标签 |
| `AGENTS_LANG_FLEET_TIMEOUT` | 3 | 只影响 `/fleet` 与 `peer_caps` |
| `AGENTS_LANG_ACCEPT_HANDOFF` | true | 仅影响 v2+ 端点的 additive kind（理由见 §5.5.1） |
| `AGENTS_LANG_HANDOFF_KEEP` | 5 | 接力包保留数 |
| `AGENTS_LANG_SYNC_LESSONS` | false | 关=不参与记忆交换 |
| `AGENTS_LANG_MAX_WAIT` | 25 | fetch 的 wait 上限；0=旧行为 |
| `AGENTS_LANG_DISCOVERY` | "off" | 关=不起监听、不发信标 |
| `AGENTS_LANG_DISCOVERY_PORT` | 8766 | 仅 discovery=on 时使用 |
| `AGENTS_LANG_DISCOVERY_INTERVAL` | 15 | 同上 |
| `AGENTS_LANG_DISCOVERY_TTL` | 60 | 仅清理 discovered 条目 |
| `ARCH_UNION_DISTRIBUTE` | 0 | 0=union 与现在逐字节一致 |
| `ARCH_UNION_STRICT` | 0 | 0=回退本机并如实标注 |
| `ARCH_FLEET_PEERS` | "" | 空=架构不可用 |
| `ARCH_FLEET_TIMEOUT` / `ARCH_FLEET_MIN_RESPONSES` | 120 / 2 | 仅 fleet 架构 |
| `GOAL_REMOTE_STEPS` | 0 | 0=目标模式与现在一致 |

> 提醒：`AGENTS_LANG_MAX_SKEW` 与 `AGENTS_LANG_ACCEPT_HANDOFF` 是本表仅有的两个
> 「默认开」项，各有书面理由；评审不通过就改默认关（MAX_SKEW=0 / ACCEPT_HANDOFF=false）。

---

## 8. 测试与验证计划

### 8.1 离线套件（新增 6 个，双处登记 `tests/run_tests.sh` + `tests/run_quick.py`，
否则 `run_quick --strict` 清单漂移会红）

| 套件 | 用例（示例 id） |
|---|---|
| `tests/agents_lang_reliable_test.py` | A-01 租约回收重投；A-02 超限失败；A-03 幂等缓存回信；A-04 done 落盘先于发货；A-05 异步结果回连 master；A-06 进度（want_progress 节流）；A-07 取消(push/内存集)；A-08 取消(pull/cancel_poll)；A-09 too_late 幂等；A-10 限流 429；A-11 新鲜度+重放 409+ts=0 豁免；A-12 per-peer 口令三态（成对/未配回退群口令/配了拒群口令）；A-13 审计轮转；A-14 长任务 hook 抛异常的传播（§5.1.4 校验点） |
| `tests/agents_lang_caps_test.py` | B-01 caps 组装（不触发 ensure_loaded）；B-02 60s 缓存；B-03 rank_peers 表驱动（标签/离线/忙闲/版本/缺 caps）；B-04 status 回信带 caps；B-05 版本漂移判定 |
| `tests/fleet_view_test.py` | E-01 渲染（在线/离线/漂移行）；E-02 peers 扩展解析；E-03 trace 合并（本地+远端桩）；E-04 远端取不到如实标注；E-05 fleet_health 动作（可选） |
| `tests/arch_fleet_test.py` | C-01 分布式 union：ASSIGN 用注入 peer_runner；C-02 离线→本机回退+evidence；C-03 strict 失败；C-04 seam 硬闸不受远端影响；C-05 fleet 扇出（假 peers）；C-06 min_responses 不足降级；C-07 usage 来源标签 |
| `tests/agents_lang_handoff_test.py` | D-01 包校验（超限拒）；D-02 落盘/保留数；D-03 resume 预览；D-04 lessons 合并冲突留档；D-05 goal 远程步骤（假 runner）；D-06 默认关=行为不变 |
| `tests/agents_lang_discovery_test.py` | F-01 信标解析；F-02 回路（本机 UDP 广播收自己，校验 TTL 清理）；F-03 discovered 不覆盖手动条目；F-04 来源 IP 更新三态；F-05 long-poll 有活即回（计时断言）；F-06 long-poll 超时回空 |

铁律：无模型调用、无外网；计时断言用宽松阈值（防 CI 抖动）；静态守卫
`static_scan_guard_test.py` / `no_new_deps_test.py` / `xlly_startup_bench.py`（模块数不涨）
全部进回归。

### 8.2 U盘↔云真机清单（**桩执行器，零模型花费**；手机侧等设备）

前提：云上 `xlly-lang` 服务在跑；两端 `[agents] token` 一致；U盘/云名册互加。
所有验证命令用 `XLLY_LANG_TEST=1`（桩 runner，已有先例 `xlly_lang_poll.py:46`）
+ 新增 `XLLY_LANG_TEST_SLEEP=<秒>`（桩里睡，用于租约/取消/进度场景）。

```text
[1] 互 ping 两端在册            /agents ping            → 两台都 [在线]
[2] push 委托+桩结果            /agents task cloud 测试  → [ok] 桩结果回显
[3] 异步结果回传                XLLY_LANG_TEST_SLEEP=5 下派单 →
                                5s 内主侧收件箱出现 task-result（治 G3 的实证）
[4] pull 取活                  云侧 outbox 排队 → U盘 python scripts/xlly_lang_poll.py <云> --once
[5] 租约回收                    poll 取走任务后 kill -9 → 等 lease 过期 → 再 poll →
                                任务变成 pending 重取；跑两次桩计数=1（幂等，治 G1/G2）
[6] 取消                        sleep=60 的任务跑起来后 /agents cancel cloud <task_id> →
                                /agents results 看 status=cancelled
[7] 进度                        want_progress 请求 → /agents results 滚动出 progress 行
[8] 版本漂移                   一端临时改 __version__ 重启 → /fleet 标 (!)
[9] long-poll 延迟              先量 wait=0 基线 → 开 wait=25 → 有活延迟对比（先量后改）
[10] 审计（开开关）             跑 5 条消息 → agents_lang_audit.jsonl ≥5 行、无密钥内容
[11] per-peer 口令              云端配与 U盘 的子口令 → 互通；清掉相端口令 → 明确 401
[12] discovery                  U盘/云不同网段 → 标「本机回环已验，跨网不可验（预期）」
```

每条都要贴**真实输出**进 HANDOFF 轮次记录；跑不动的（如手机）如实写「未验证」。

### 8.3 待花钱（本阶段不做，只留清单）
- 分布式 union 真机一笔（云+U盘真模型）：先 `scripts/xlly_arch_menu.py` 估倍数，
  等预算到位再跑，跑完在 RELEASE 里报真实数字。

---

## 9. 实施顺序与里程碑（每步可独立回滚）

| 里程碑 | 内容 | 门槛（完成判据） |
|---|---|---|
| M0 | **本设计稿** | 评审通过（含 §7 两个默认开项的确认） |
| M1 | A 可靠投递（guard/租约/幂等/取消/进度/限流/审计/子口令） | A-01..14 全绿；run_quick --strict 无漂移；startup bench 模块数不涨；备份标签齐 |
| M2 | B 能力清单 + 路由 | B-01..05 全绿；`peer_caps` 对云真机取到真清单（不花钱） |
| M3 | E 编队观测（fleet/trace/体检） | E-01..05 全绿；`/fleet` 真机一屏贴 HANDOFF |
| M4 | C 分布式编排 | C-01..07 全绿（全离线假件）；真机 A/B 标「未验证待预算」 |
| M5 | D 续用 | D-01..06 全绿；U盘→云 handoff 真机一次（桩） |
| M6 | F 发现与延迟 | F-01..06 全绿；long-poll 前后对比数字 |
| M7 | 真机清单全跑 + 文档收尾 | §8.2 全清单真实输出；`agents_lang_design.md` §8 重写；RELEASE-0.30.0；HANDOFF 分节记录 |

- 版本：中间不单独发版，M7 统一 `0.29.0 → 0.30.0`（`pyproject.toml` /
  `xlly_harness/__init__.py` / `_BAK_TAG` 三处同步，照既有口径）。
- 每步收尾动作（固定套路）：全量回归（基准 102 套 + 新增 6 套）→ 静态守卫 →
  startup bench → HANDOFF 新节（为什么/怎么修/怎么验/还剩什么）。
- 进度：[2026-10-17] **M1 ✅**（证据见 HANDOFF §73：A-01..14 全绿；103 套件
  101 绿，两红为 adb 环境；清单漂移 0；启动链模块数 241 不变）。
  [2026-10-17] **M2 ✅**（证据见 HANDOFF §74：B-01..05 全绿 54 项；104 套件
  102 绿，两红仍为 adb 环境；真 HTTP 环回设备取到真 caps；云真机实测未做，
  记入 M7 清单；清单漂移 0；启动链模块数 241 不变）。
  [2026-10-17] **M3 ✅**（证据见 HANDOFF §75：E-01..05 全绿 28 项；105 套件
  103 绿，两红仍为 adb 环境；真 HTTP 环回设备取到真轨迹/真队列计数；真机一屏
  未做记入 M7 清单；worker trace 采「截获 run_agent 自开 trace」实现
  （偏差已记 §75.5）；清单漂移 0；启动链模块数 241 不变）。
  [2026-10-17] **M4 ✅**（证据见 HANDOFF §76：C-01..07 全绿 + 注册面共 60 项；
  106 套件 104 绿，两红仍为 adb 环境；全离线假件（注入 peer_runner）；真机 A/B
  排产未做，标「未验证待预算」记入 M7 清单；pull 路径不带 usage 为已知边界；
  menu ARCHS 有意不加 fleet；清单漂移 0；启动链模块数 241 不变）。
  [2026-10-17] **M5 ✅**（证据见 HANDOFF §77：D-01..06 全绿（约 48 项）；
  107 套件 105 绿，两红仍为 adb 环境；4 台环回桩真 HTTP 验证接力/合并/远程步骤；
  U盘→云 handoff 真机未做，记入 M7 清单；清单漂移 0；启动链模块数 241 不变）。
  [2026-10-17] **M6 ✅**（证据见 HANDOFF §78：F-01..06 全绿 43 项；108 套件
  106 绿，两红仍为 adb 环境；long-poll 实测数字：入队 0.8s → 1.04s 取回（有活即回，
  含 0.5s 跨进程文件兜底）、wait=2 超时 2.02s 回空、wait=8 被设备 max_wait=5
  钳到 5.02s；UDP 信标本机回环真发真收；跨网段/防火墙/云主机广播不可用（如实局限），
  真机跨设备发现记 M7 清单；清单漂移 0；启动链模块数 241 不变（discovery 懒加载））。
  [2026-10-17] **M7 ✅ = v2 收束**（证据见 HANDOFF §79：§8.2 清单做了**本机环回
  替代版**全跑（`tests/_lang_manual_checklist.py`，[1][2][4][5][6][7][9][10][11]
  live 真输出；[3][8] 引用套件结论；[12] 与真机 U盘↔云 标未验证）；
  `agents_lang_design.md` §8 重写；版本三处同步 **0.30.0**（pyproject 原滞后在
  0.28.7 一并修正）；全量回环 108 套件 106 绿（两红仍是无 adb 环境项）；
  `/audit` 16 项全在基线内；RELEASE-0.30.0.md 已出。**M1–M7 全部完成。**）

---

## 10. 风险与残余风险（如实写）

| # | 风险 | 缓解 / 口径 |
|---|---|---|
| R1 | hook 抛异常能否可靠终止 `run_agent` 未验证 | M1 第一件事写针脚测试；不行走 `check_inbox` 哨兵退路（§5.1.4） |
| R2 | 重放窗口对 ts=0 旧端不生效 | 明说：升级窗口期的残余风险；两端 v2 后自动收紧 |
| R3 | 幂等 LRU/已见 id 重启后丢失 | 残余重放窗口=skew；done 存档是持久的（task 幂等仍成立） |
| R4 | long-poll 挂起线程 × 名册规模 | wait 上限 25s + 限流；实测内存后再定推荐值 |
| R5 | 广播发现被伪造/噪音 | 只进显示层、TTL 60s 自清、可整体关闭；通信仍要签名 |
| R6 | 分布式 union 远端产出质量参差 | SEAM 代码闸不变；evidence 逐 lane 记录执行地与回退原因 |
| R7 | 对端 usage 拿不到 | 记 unknown；`/ledger` 分 local/remote，不混算 |
| R8 | 新文件（done/audit/caps）写盘失败 | 沿用 `save_json` 返回 `(ok, why)` 且调用方必须接住（`registry.py:137` 先例） |
| R9 | Windows UDP 监听触发防火墙弹窗 | 手册写明；discovery 默认关 |

---

## 11. 兼容与迁移

1. **协议**：PROTO 字符串保持 `xlly.agents.lang/1`；只做 additive（新 kind/新 extra/新控制动作）。
   旧端遇新 kind → 明确回「不处理」；旧端遇新控制动作 → 明确回「不认识的 action」。
2. **文件格式**：outbox/done/caps 全为 additive；旧记录缺字段走默认值（§4.1）。
   改动既有文件前 `*.bak-<日期>-<原因>`。
3. **升级顺序**（写进手册）：
   ① 两端升到 0.30.0（先同步代码，后动配置）；
   ② `/fleet` 确认无版本漂移；
   ③ 逐对配 `secret`（§5.1.6）；
   ④ 按需打开 audit / rate-limit / discovery / long-poll。
4. **回滚**：任一旋钮关回默认=旧行为；数据文件向后兼容，不需要清档；
   `AGENTS_LANG_MAX_SKEW=0` 是恢复 v1 网络行为的唯一关键项。
5. **三层嵌套仓库**（盘根 / xlly-harness / xlly-saas）：改动只落 `xlly-harness`；
   `docs/` 下的本稿路径为 `xlly-harness/docs/agents_lang_v2_design.md`。

---

## 附录 A · 接口签名草案（实现时以精确签名为准）

```python
# agents_lang/guard.py
def fresh_enough(env: dict, now: float = None) -> tuple[bool, str]      # (ok, why)
def seen_before(msg_id: str, ttl: float) -> bool                        # 命中即 True 并刷新
def rate_ok(key: str, per_min: int) -> tuple[bool, str, int]            # (ok, why, retry_after)
def audit(rec: dict, enabled: bool) -> None                             # 轮转内置

# agents_lang/caps.py
def build(load_tools: bool = False) -> dict
def cached(name: str, ttl: int = 300) -> dict            # 名册缓存读取
def store(name: str, caps: dict) -> bool

# agents_lang/router.py
def rank_peers(peers: list, caps_by_name: dict, need_tags=(), prefer_idle=True,
               now: float = None) -> list[dict]

# agents_lang/handoff.py
def make(messages: list, summary: str, open_tasks=None, origin="") -> dict
def validate(pack: dict) -> tuple[bool, str]
def store(peer: str, pack: dict, keep: int = 5) -> bool
def list_packs(peer: str = "") -> list

# agents_lang/registry.py 增量
def queue_task(..., trace: str = "") -> dict             # 记录加 attempts/lease/trace
def take_queued(to: str, limit: int = 5, lease: int = 0) -> list
def reclaim(now: float = None) -> int                    # 过期回 pending / 超限 failed
def done_get(task_id: str) -> dict
def done_put(task_id: str, rec: dict, keep: int = 200) -> bool
def request_cancel(task_id: str) -> bool
def take_cancels(to: str) -> list

# agents_lang/transport.py 增量
def fetch_tasks(master, limit=5, wait=0, timeout=None) -> dict      # 响应含 cancels
def post_progress(master, task_id, text, phase="", step=0) -> dict
def poll_cancel(master, task_id) -> dict
def fetch_status(peer, task_id) -> dict
def fetch_trace(peer, task_id) -> dict

# service.py 增量
def execute_task(text, task_id, peer, want_progress=0, cancel_check=None) -> dict
def handle_handoff(env) -> dict
```

## 附录 B · 信封样例

```json
// push 委托（带进度与用量请求）
{"proto":"xlly.agents.lang/1","id":"9f2c…","kind":"task","from":"usb","to":"cloud",
 "text":"把 /tmp/a 里的日志按小时聚合","ts":1792200000.5,"task_id":"9f2c…",
 "extra":{"want_progress":30,"want_usage":true,"trace":"t-8a1"}}

// worker 进度
{"proto":"xlly.agents.lang/1","id":"b01d…","kind":"progress","from":"cloud","to":"usb",
 "text":"已收集 3/8 个文件","ts":1792200025.1,"task_id":"9f2c…",
 "extra":{"phase":"collect","step":3}}

// worker 最终回信（push 回连 / 拉取两用）
{"proto":"xlly.agents.lang/1","id":"c77e…","kind":"reply","from":"cloud","to":"usb",
 "text":"聚合完成，结果：…","ts":1792200060.9,"task_id":"9f2c…","reply_to":"9f2c…",
 "extra":{"task_status":"done","seconds":55.2,
          "usage":{"total":123456,"calls":9,"source":"track_usage"}}}
```

## 附录 C · 与 v1 测试基建的对接

- 回环集成直接扩 `tests/agents_lang_test.py` 的 `_Device` 模式（子进程 + 独立 XLLY_DATA），
  新套件复用 `tests/_lang_dev_server.py`；新增两条测试环境变量：
  `XLLY_LANG_TEST_SLEEP`（桩睡）与 `XLLY_LANG_TEST_COUNT_FILE`（桩执行计数，验幂等）。
- 假时钟：guard/租约的时间一律走模块内 `_now()` 可注入（`now=None` 参数），
  测试传固定值，不 sleep 真时间。
- 所有新插件的 import 走函数内延迟导入；每加一处跑一次
  `python tests/static_scan_guard_test.py`（undefined-name 必须保持 0）。
