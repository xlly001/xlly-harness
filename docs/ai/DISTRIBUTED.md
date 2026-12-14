# DISTRIBUTED：跨设备 Agent 互联（agent's lang）

本文只依据代码写成，不引用历史文档。核心包：`xlly_harness/agents_lang/`、`xlly_harness/arch/`、
`xlly_harness/server/routes_agents_lang.py`、`xlly_harness/tools/`。

## 1. 一句话与默认可用性

跨设备通道叫 **agent's lang**：不同设备上的 agent 互相发消息、委托任务、编队协作、交接会话。
但**默认配置下它不可用于跨设备**——不是「装上就能连」：

- 名册默认空（`AGENTS_LANG_PEERS=""`）、群口令默认空（`AGENTS_LANG_TOKEN=""`）；
- 没有群口令时 `protocol.verify()` **一律拒收**外来消息（fail-closed，`protocol.py:184-194`）；
- 服务默认只绑 `127.0.0.1`（`server/app.py:1722`），跨设备要显式绑非回环地址且必须先配
  `[server].token`（`:1731-1744`）；
- 发现默认关、编队默认不可用、远端目标步数默认 0（见 §9）。

默认真正可用的只有「本机通过 `/v1` 独立运行」；分布式能力全部要显式配置。

## 2. 协议（`agents_lang/protocol.py`）

- 协议串 `PROTO = "xlly.agents.lang/1"`（`:21`），信封是紧凑 JSON（UTF-8）。
- 9 种 `kind`（`:29-30`）：`hello / ping / status / notify / task / reply / progress / cancel /
  handoff`。未知 kind 会被 `load()` 拒（400）或由 service 默认分支明确回「这个类型我不处理」，
  不静默吞。
- 大小上限：正文 `MAX_TEXT = 64*1024` **字符**；整个信封 `MAX_ENVELOPE = 256*1024` **字节**
  （`:32-35`）；超限 `BadEnvelope`，HTTP 面回 400。
- 信封字段：`proto/id/kind/from/to/text/ts`，可选 `reply_to/task_id/extra`（`:50-67`）。
- 签名：`HMAC-SHA256`，对 `proto\x1f id\x1f kind\x1f from\x1f to\x1f ts\x1f text`
  规范串（`canonical`，`:137-144`）。**`extra` 不参与签名**（设计如此）。
- 群口令来源：环境变量 `XLLY_AGENTS_TOKEN` 优先，否则 `config.AGENTS_LANG_TOKEN`
  （`:114-126`）；没配则 `sign()` 返回空串、`verify()` 直接拒绝并说明原因。
- `GET /v1/agents/lang/peers` 用固定挑战串验签（`PEERS_ENV`/`sign_peers`/`verify_peers`，
  `:160-173`），避免双方各自拼串导致永远 401（注释记录了该历史 bug）。

### 2.1 会话接力包（`handoff.py`）的独立上限

`LIMITS`：messages ≤40 条、单条 ≤2000 字、open_tasks ≤10、summary ≤2000 字、整包 ≤128 KB；
记忆增量交换单次 ≤200 条 / ≤256 KB（`handoff.py:18-27`）。校验不过**直接拒**，不截断、
不「帮忙修好」（`:64-96`）。

## 3. 身份、签名与传输安全

### 3.1 群口令与 per-peer 子口令

- 发送：`transport.send()` 用 `peer.secret`（有则子口令，无则群口令）签名，签名同时放
  `X-XLLY-Sig` 头与信封 `sig` 字段（`transport.py:188-205`）。
- 接收：`routes_agents_lang._verify_chain()`——`from` 配了子口令就**只认子口令**，
  没配才回退群口令（`routes_agents_lang.py:56-63`）；发送侧验回信同样「只认子口令，不回退」
  （`transport.py:179-185`），否则成对保护失效。
- 子口令只存本机：名册接口输出时打码成 `***`（`routes_agents_lang.py:45-53`）。
- 回信也签名（`_signed`，`:35-42`），防中间人改回信内容。

### 3.2 TLS 固定指纹（可选，https 时强制）

- peer 字段 `scheme="https"` 时必须配 `ca`（PEM 证书路径，绝对路径或相对数据根）。
- 实现：`ssl.create_default_context(cafile=ca)` + `check_hostname=False` + `CERT_REQUIRED`
  （`transport.py:93-120`）——只信任指定证书签出的链，靠指纹而不是域名。
- https 却缺 `ca`：**拒绝以不校验方式连接**，返回人话错误（`:123-143`）。
- 默认是明文 http；HMAC 只保证完整性与来源，**不保证机密性**。要机密性必须显式上 https。

### 3.3 信任边界（谁凭什么被信）

- 服务端 token（`[server].token`）是**本机最高权限**凭据（能调 `/v1/tools/call` 执行 shell），
  设备互联口却**不用**它：`/v1/agents/lang/{message,queue,hello,peers}` 被列为 token 豁免，
  改用群口令 HMAC（`server/app.py:65-76`）。两套凭据不要混用，也不要把服务端 token 发给设备。
- 远程面默认只开设备口：非回环请求只允许 `/v1/agents/lang/*`，其他路径要
  `XLLY_REMOTE_API=1`（`server/app.py:261-270`）；CORS 默认一个头都不发（`:78-108`）。
- 名册白名单：`from` 不在名册 → 403 + 怎么加的提示（`routes_agents_lang.py:175-190`）。
  例外：本机 `role=worker` 且 `accept_master=1`（默认）时，签名对就收，并在
  `auto_learn=1`（默认）时把来找过我的设备自动记进名册。
- **收到 `task` 不做特权提升**：它就是一段普通用户输入，照旧走 agent 的一轮与审批/权限门
  （`service.py:11-15`）；本机是否允许被委托由 `AGENTS_LANG_ALLOW_TASKS`（默认 True）控制。
- 不做中继转发（`__init__.py:26-30`），避免变成扫描/放大跳板。
- 防重放：时间窗 `AGENTS_LANG_MAX_SKEW`（默认 600s；`ts` 缺失/0 视为旧端点只豁免窗口、
  不豁免验签）+ 内存已见 id 表（512 条）（`guard.py:51-95`）。限流默认关
  （`AGENTS_LANG_RATE_LIMIT_PER_MIN=0`，`:105-134`）。审计 opt-in，正文只落 sha1 前 8 位+长度，
  密钥/签名不落盘，4 MB 轮转一份（`:153-191`）。

## 4. HTTP 面与消息流

| 方法/路径 | 鉴权 | 作用 |
|---|---|---|
| `GET /v1/agents/lang/hello` | 免签 | 我是谁：proto/name/platform/model/arch/version/git/role，非敏感 |
| `GET /v1/agents/lang/peers` | 群口令/子口令签名（`X-XLLY-Sig`） | 名册（子口令打码）+ 收件箱/outbox + version/outbox_summary |
| `POST /v1/agents/lang/message` | 签名（头或信封 `sig`） | 收发一条信封，回一个回信信封 |
| `POST /v1/agents/lang/queue` | 控制请求签名（`control_env` 折算） | pull 模式：fetch/result/progress/cancel_poll/task_status/trace_fetch |
| `POST /v1/agents/lang/roster` | 常规 `/v1` 鉴权（服务端 token） | 设置界面增删改名册/角色/子口令，走同一份 `data/agents_lang.json` |

接收顺序（`routes_agents_lang.py:117-210`）：关闭 → 503；信封不合法 → 400；验签失败 → 401；
不新鲜 → 409；限流 → 429；重复 id → 409（`task` 命中 done 存档则回缓存结果，`cached=true`）；
白名单/worker 例外 → 403；业务异常 → 500；成功 → 200 + 签名回信。

服务端语义（`service.py:417-561`）：`hello/ping` 回 pong；`status` 回状态 + **caps 能力清单**；
`notify` 落收件箱、不打扰对话；`task` 起独立会话跑一轮（超 `AGENTS_LANG_TASK_MAX_SECONDS`
默认 120s 先回 `accepted`，跑完结果落收件箱并主动回传）；`progress` 记进度环；
`cancel` 是合作式取消（内存集合，重启即失效）；`handoff` 硬校验后存为独立分支；
`reply` 落收件箱。

## 5. 名册与发现

- 名册来源合并：`[agents] peers` 紧凑写法（`phone@192.168.1.7:8765, usb@...`，也接受 JSON 数组）
  → `data/agents_lang.json` 覆盖/追加（`registry.py:1-14,106-198`）。
- peer 字段：`name/host/port/tags/enabled/note/scheme/ca/secret`；`host` 可用 `|` 分隔多地址，
  顺序即优先级（IPv6 优先、必要时回落 IPv4/域名，`transport.py:40-74`）。
- 本机名：`[agents] self_name` > 平台名 > 主机名（`registry.py:44-59`）。
- 来源 IP 自动跟踪：验签通过后用 `client_ip` 补/跟空地址与 `auto/discovered` 条目，
  **手填地址永不覆盖**（`routes_agents_lang.py:191-197`、`registry.py`）。
- 发现（`discovery.py`）：**默认 `off`**；`discovery="broadcast"` 时才启 UDP 信标
  `{"proto":"xlly.agents.lang/beacon/1","name","port","role","v":2}`，默认端口 8766
  （`config.py:521-527`）。信标**明文、无秘密**，不参与认证；入册不覆盖已有条目、自己的信标
  不入册、discovered 条目按 TTL（默认 60s）修剪。跨网段/防火墙/云主机不可用——云主机靠手填名册，
  换 IP 靠来源 IP 更新。Windows 首次监听会弹防火墙授权。

## 6. 编队、路由与观测

- `caps.py`：本机能力清单（平台/版本/git/工具面/技能/资源/忙闲），60s 内存缓存；
  组装**绝不触发** `tools.ensure_loaded()`（`:1-19,210-235`）。名册侧缓存在
  `data/agents_lang_caps.json`，TTL 300s，过期回 `{}`（空=没数据，不是没能力）。
- `router.rank_peers()`：纯函数建议，不是命令；标签命中 +3/个、caps 新鲜 +2、空闲 +2、
  版本一致 +1、缺 caps −1；停用/已取消/离线直接排除并给理由（`router.py:1-115`）。
- `fleet.py`（观测）：`/fleet` 一屏（在线/版本/队列/漂移/离线原因），`/fleet trace 任务ID`
  合并本机 delegate span 与远端 `trace_fetch`；只读、不调模型、不编数字（`:1-18,115-202,282-326`）。
- `arch/fleet.py`（编队架构）：`ARCH_FLEET_PEERS` **为空 = fleet 架构不可用**，直接返回失败
  结果（`:88-96`）；BRIEF→FANOUT→JUDGE→REPORT，有效回应 < `ARCH_FLEET_MIN_RESPONSES`
  （默认 2）时**如实降级为本机单跑**并在台账写明原因（`:165-178,194-210`）；远端用量单独进
  `evidence.usage_remote`（拿不到为 null）。默认架构是 `react`，fleet 只在显式选择时跑。
- `arch/union.py`：分布式派活是 **opt-in**——`ARCH_UNION_DISTRIBUTE=0`（默认）时所有远端分支
  不进；`ARCH_UNION_STRICT=0`（默认）时远端不可用回退本机并记 `fallbacks` 台账，
  strict=1 才整单失败（`:211-266,286-300,344-416`）。
- `arch/port.py`：跨设备可移植性核对。远端执行器来源 = 注入的 `remote_runner` >
  `ARCH_PORT_REMOTE_CMD` 模板（默认空 = **没有远端执行器**，MULTI 段标 skipped，
  `:378-452,658-671`）。模板占位符 `{cmd}`/`{cmd_shq}`（adb/ssh 必须用后者再套一层壳）。
- `arch/probe.py`：取证式架构，**不参与分布式**——它只用本机工具核实未知项，代码里没有
  `agents_lang`/peer 引用（`:1-27`）。不要把它当远程能力。
- `goal_mode/engine.py`：`GOAL_REMOTE_STEPS=0`（默认）时原样返回、行为不变；>0 才给步骤执行
  外包一层「能委就委」，远端失败回退本机、验证永远在本机做（`:951-1000`）。

## 7. 失败与降级（全部「如实」）

- 传输层：多地址按序试，全失败返回所有错误拼接；对端回信验签失败 = 失败，不采信
  （`transport.py:188-232`）。超时默认 `AGENTS_LANG_TIMEOUT=60`。
- pull 兜底：`AGENTS_LANG_PULL=false`（默认）时连不上就是失败；开启后 `delegate()` 会入队并返回
  `ok=True, queued=True` + 说明「已排队等它来取」，**不假装已完成**（`:418-460`）。
- 异步委托：对端只回 `accepted`/`queued` 时，架构层按「本轮没拿到」处理
  （`arch/peers.py:61-81`），`ok=False` 且 `why` 写清原因。
- 编队/联合/目标远程：见 §6，一律回退 + 台账/`reason`，不静默。
- 取消：合作式，尽力而为；取消通知失败会记 `cancel-failed` 收件箱（`service.py:79-104`）。

## 8. 工具面（模型怎么用）

- `tools/agents_lang_tools.py`：`peer_list / peer_ask / peer_task / peer_notify / peer_broadcast /
  peer_caps / peer_route`——只读名册 + 走 HTTP，不替对端做决定；对端权限门说了算。
- `tools/device_link.py`（`devices_list`）与 `tools/pc_link.py`（`pc_scan/pc_check/pc_exec/
  pc_upload/pc_download/...`）是**另一类设备通道**：前者走 adb/USB/termux-usb，后者走 ssh/scp；
  它们不是 agent's lang，别混为一谈。`tools/pc_smb.py` 是 SMB 说明/备用路径。
- `tools/parallel.py` 的 `parallel_subagents` / `pipeline_subagents` 是**本机**多子 Agent，
  不是跨设备分布式（`parallel.py:17-78`）。

## 9. 配置开关（默认值，`config.py:463-527`）

| 开关 | 默认 | 含义 |
|---|---|---|
| `[agents] enabled` | True | 总开关；关掉后收发都停（503） |
| `[agents] token` | 空 | 群口令；空 = 拒收外来消息（fail-closed） |
| `[agents] peers` | 空 | 名册种子；空 = 没有可通信设备 |
| `[agents] self_name` | 空 | 本机名（空=平台名） |
| `[agents] role` | `master` | master 严格白名单；worker 可接受未登记的主 |
| `[agents] accept_master` | True | 仅 worker 有意义 |
| `[agents] auto_learn` | True | 自动把找过我的设备记进名册 |
| `[agents] allow_tasks` | True | 是否允许别人委托本机干活 |
| `[agents] pull` | False | 主连不到从时是否排队等从来取 |
| `[agents] timeout` | 60 | 发消息等回信秒数 |
| `[agents] task_max_seconds` | 120 | 委托先等多久（超过回 accepted） |
| `[agents] max_skew` | 600 | 防重放时间窗；0=关 |
| `[agents] rate_limit_per_min` | 0 | 每来源限流；0=不限 |
| `[agents] audit` | False | 是否写 `data/agents_lang_audit.jsonl` |
| `[agents] discovery` | `off` | `off|broadcast`；非 off 才发/收 UDP 信标 |
| `[agents] discovery_port/interval/ttl` | 8766 / 15 / 60 | 信标参数 |
| `[agents] caps_tags` | 空 | 本机工具标签（路由用） |
| `[agents] fleet_timeout` | 3 | 现场问 caps/探活秒数 |
| `[agents] accept_handoff` | True | 是否接收 handoff |
| `[agents] handoff_keep` | 5 | 每对端保留几份接力包 |
| `[agents] sync_lessons` | False | 记忆增量交换（默认不参与） |
| `[agents] max_wait` | 25 | pull 长轮询上限秒数 |
| `[agent] goal_remote_steps` | 0 | 目标模式每目标最多几步可派远端 |
| `[arch] arch_fleet_peers` | 空 | 空 = fleet 架构不可用 |
| `[arch] arch_fleet_timeout` | 120 | 编队每台等回信秒数 |
| `[arch] arch_fleet_min_responses` | 2 | 有效回应不足则降级本机单跑 |
| `[arch] arch_union_distribute` | 0 | union 是否允许按编队清单派 lane |
| `[arch] arch_union_strict` | 0 | 1=远端不可达不回退、整单失败 |
| `[arch] arch_port_remote_cmd` | 空 | port 远端执行模板；空=无远端执行器 |

（表中 `[agent]`/`[arch]` 段名以 `config.py` 的读取段为准：`GOAL_REMOTE_STEPS` 在
`[agent]` 段读取，`ARCH_*` 在 `[arch]` 段读取。）

## 10. 测试覆盖

- `tests/agents_lang_test.py`：两台真 HTTP 互发（hello/status/notify/task/reply）。
- `tests/agents_lang_reliable_test.py`：可靠投递 A-01..14（重放/限流/幂等/取消等）。
- `tests/agents_lang_caps_test.py`：能力清单与路由 B-01..05；`tests/agents_lang_tls_test.py`：
  自签 + 固定指纹（钉错必须拒）；`tests/agents_lang_handoff_test.py`：接力/记忆交换/目标远程
  步骤 D-01..06；`tests/agents_lang_discovery_test.py`：信标/来源 IP/长轮询 F-01..06。
- `tests/fleet_view_test.py`：`/fleet` 观测 E-01..05（真 HTTP）；`tests/arch_fleet_test.py`：
  编队台账 + union 派活/回退；`tests/dual_health_test.py`、`tests/health_cross_device_test.py`：
  跨设备体检。
- 上述测试需要隔离数据根/端口；不要在真实 `data/` 上跑。真实两机联调前，先确认双方群口令一致、
  名册互通、需要时已配 TLS 指纹。

## 11. 不要夸大的结论

1. 默认安装：名册空 + 群口令空 → 无法跨设备通信，只有本机能力。
2. 发现默认关；UDP 信标是明文且不参与认证，仅同网段可用，云主机/跨网段不可靠。
3. `ARCH_FLEET_PEERS` 空时 fleet 架构不可用；非空也要满足 `min_responses`，否则降级本机单跑。
4. union 分布式默认关（`ARCH_UNION_DISTRIBUTE=0`）；goal 远端步骤默认 0；port 远端执行器默认无。
5. 默认明文 http；TLS 需 peer 配 `scheme=https` + `ca`。HMAC 只保证完整性与来源，不保证机密性。
6. 服务端 token 与群口令是两套凭据；设备口豁免服务端 token 是设计选择，不是「无鉴权」。
7. 本工作区只实测 Windows；跨设备运行证据来自测试（真 HTTP/双实例）而不是多台真机现场记录。