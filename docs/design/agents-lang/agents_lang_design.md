# agent's lang 设计稿：让不同设备上的 agent 互相说话、一起干活

状态：**[2026-10-11] 第一版落地；[2026-10-17] v2 收尾（0.30.0）** ｜
代码：`xlly_harness/agents_lang/` ｜
测试：`tests/agents_lang_test.py`（含**两台独立进程真的互发**的回环集成）

主人原话：
> 开发一个 xllyagent 新模块，叫做 agent`s lang。作用是通过不同设备上的 agent 共同完成工作，
> 在设置中有 agents 组，里面可以添加 agent 的运行设备 IP（公网内网等等），
> 功能是设计一个 agent 互相沟通的模块，让 agent 互联。

---

## 1 它是什么（一句话）

**agent 之间的普通话**：一台设备上的 agent 可以把活**委托**给另一台上的 agent，
也可以只发个通知；每台设备各有一本**名册**（设置里的「agents 组」），
名册里写对方的名字 + IP/端口（内网、公网、v6 都行）。名字叫 `agent's lang`，
因为它是"两个 agent 之间说话用的语言"，不是又一个工具。

```
   设备 A（U盘/Win）                     设备 B（手机/Termux）
   ┌───────────────┐   HTTPS/HTTP POST   ┌───────────────┐
   │ agent         │  ─── 信封+签名 ───►  │ agent         │
   │ 名册: B@ip:port│  ◄── 回信+签名 ───  │ 名册: A@ip:port│
   └───────────────┘                     └───────────────┘
            同一串群口令（HMAC-SHA256 签名）
```

## 1.5 主从模式（默认口径：一个主 agent + 加设备就能用）

主人补的要求：
> 「只有单个 ip 怎么办呢，我要的是一个主 agent，在设置里面添加新的 agent 设备就能直接用。」

所以默认是**主从**，不是"人人互加"：

| 角色 | 要配什么 | 行为 |
|---|---|---|
| **master（主，默认）** | 在 agents 组里**只填从机的 IP:端口** | 主发起一切：ping / 问状态 / 委托干活；回信走**同一条 HTTP 连接**，所以从机不需要知道主的地址 |
| **worker（从）** | **什么都不用配**，只要群口令一致 | 收到签名正确的消息就办（`accept_master=1` 默认开），并把"谁找过我"自动记进名册（`auto_learn=1`） |

关键点：**只有从机的 IP 需要被知道**（这就是"只有单个 ip 怎么办"的答案）——
主可能是 NAT 后面、只有私网地址，甚至地址会变；从机永远不用填主的地址。

**反过来的情况**（主有 IP、从机在 NAT 后面，主连不到从）用 **pull 模式**：
`[agents] pull = true` 打开后，主连不上时不再报错，而是把活**排进本机队列**
（`/agents results` 看得到，状态 `待取`），从机在那一侧跑
`python scripts/xlly_lang_poll.py <主IP:8765>`（或 `/agents poll 主IP:8765`），
定期来取活、跑完把结果回传（主的队列里变 `完成` 并带结果）。

```
   主（可能 NAT，无公网 IP）                     从（Y，有 IP 或有公网）
   名册: Y@ip:port        ──── push（默认）────►  不用配，签名对就干
                          ◄─── 同连接回信 ─────
   队列 outbox            ◄─── pull 取活 ──────   poll 轮询器（主连不到 Y 时）
   结果落 outbox          ──── 回传结果 ──────►
```

## 2 四个部件（纯标准库，零新依赖）
| 文件 | 职责 | 关键点 |
|---|---|---|
| `protocol.py` | 信封格式 + 签名 | 一条消息一个结构，`kind` 决定怎么处理；只签语义字段；**没配口令一律拒收** |
| `registry.py` | 名册（agents 组） | config 紧凑写法 + `data/agents_lang.json`；自我识别（防回环）；收件箱 |
| `transport.py` | 把信送出去 | `urllib`；超时/连不上/被拒**都带原因**；**回信也验签** |
| `service.py` | 别人发到我这台时怎么处理 | `hello/status/notify/task/reply`；委托=跑一轮普通 agent |

消息类型（`kind`）：

| kind | 方向 | 干什么 |
|---|---|---|
| `hello` | 问 | 你是谁（免签，只给平台/模型/架构，不给名册） |
| `ping` | 问 | 活着吗（回一个带 status 的 reply） |
| `status` | 问 | 说一句你的状态（人话 + 结构化 status） |
| `notify` | 单发 | 只通知，落进对端收件箱，**不打扰它的对话** |
| `task` | **委托** | 对端跑一轮 agent，把结果回给你（超时先回"已接手"） |
| `reply` | 回 | 上面几种的回信 |

## 3 设置里的「agents 组」

三处入口，改的是同一份名册：

1. **CLI**：`/agents`（list/add/rm/enable/disable/ping/ask/task/inbox/me）
2. **设置面板**：`/settings` → 「agent's lang（跨设备 agent 互联）」——
   总开关 / 本机角色（master·worker）/ 本机名字 / 群口令 / agents 组（名册）/
   接受未登记的主 / 自动记下找过我的设备 / pull 排队 / 超时 / 接受委托的等待 /
   是否允许被委托 / 端口
3. **config.toml**：
   ```toml
   [agents]
   enabled = true
   role = "master"                       # master=主（默认）｜worker=从（不用配）
   self_name = "usb"                     # 这台在群里叫什么
   token = "两端必须一致的群口令"          # 也可以放环境变量 XLLY_AGENTS_TOKEN
   peers = "phone@192.168.1.7:8765, box@1.2.3.4:8765"   # 内网/公网都行（**只填从机**）
   accept_master = true                  # 从机：接受"还没加进名册"但签名对的主
   auto_learn = true                     # 谁找过我，就把它记进名册
   pull = false                          # 主连不到从时：排队等它来取（穿透 NAT）
   timeout = 60
   task_max_seconds = 120
   allow_tasks = true
   port = 8765
   ```

名册的实际增删改落在 `data/agents_lang.json`（设置/命令写的），config 里那份是"种子"；
同名以 JSON 为准。收件箱 `data/agents_lang_inbox.jsonl`（notify 与委托结果都落这里）。

## 4 HTTP 面（对端调这三个口）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/agents/lang/hello` | 自我介绍（免签，非敏感） |
| GET | `/v1/agents/lang/peers` | 我的名册 + 收件箱（要签名） |
| POST | `/v1/agents/lang/message` | 收消息：body=信封，`X-XLLY-Sig`=签名，返回回信信封 |
| POST | `/v1/agents/lang/queue` | pull 模式的活口：`{"action":"fetch"}` 取待办 / `{"action":"result"}` 回传结果（要签名） |

状态码口径：`503` 总开关关了 ｜ `400` 信封不合法 ｜ `401` 签名不对/没配口令 ｜
`403` 对端不在我的名册里（**worker + accept_master 时放行**）｜ `404` 没有这条队列任务 ｜
`500` 处理出错。**每一种都带人话原因**，不静默丢包。

## 5 模型能用的工具（自动加载）

| 工具 | 用途 |
|---|---|
| `peer_list` | 看 agents 组 + 探活（跑之前先看有谁） |
| `peer_ask` | 问对端一句（它的状态/它那边的情况） |
| `peer_task` | **把活委托过去**，拿回结果（含对端耗时；"已接手"≠成功） |
| `peer_notify` | 只通知，不等它干活 |
| `peer_broadcast` | 群发通知（逐台发，不做中继） |

## 6 安全口径（刻意保守）

1. **fail-closed**：没配群口令 -> 什么都不收（不是"默认放行"）；
2. **签名**：HMAC-SHA256 只签语义字段（id/kind/from/to/ts/text），改一个字节就拒；
   回信同样带签名，中间人改不了结论；
3. **白名单**：对端名字必须在我的 agents 组里（`403` + 告诉你怎么加）；
4. **不做中继**：只我 <-> 你，不转发第三方消息（免得被当放大器/扫描器跳板）；
5. **委托不等于提权**：`task` 的正文就是一段普通用户输入，走**同一套**审批/权限门，
   跟用户自己敲进去没有区别；
6. **防回环**：指向自己（同名，或回环地址 + 本机端口）的委托直接拒；
7. 单条正文 ≤ 64KB，信封 ≤ 256KB（对端内存不该被喂爆）。
8. **公网面只开设备互联口**（[2026-10-11 加固]）：非回环客户端只能碰
   `/v1/agents/lang/*` 和 `/health`，其余 `/v1/*`（`/v1/tools/call` 能跑 shell、
   `/v1/chat` 能花钱）**一律只认回环**——想远程用整台 API 就走 SSH 隧道，或自己
   显式设 `XLLY_REMOTE_API=1`。GET 面同样受限（以前 GET 完全没有门）。
9. **TLS + 固定指纹**（[2026-10-11 新增]）：公网口挂自签证书，客户端**不信任系统 CA**，
   而是把对端证书当唯一 CA（pinning）：

   ```toml
   # 服务端（systemd Environment 或环境变量）
   XLLY_TLS_CERT=/opt/xlly/data/tls/cert.pem
   XLLY_TLS_KEY=/opt/xlly/data/tls/key.pem
   ```
   ```json
   // 客户端名册 data/agents_lang.json（紧凑写法表达不了，要用 JSON）
   {"name": "cloud", "host": "cloud.example:80|[2402:...]:80", "port": 80,
    "scheme": "https", "ca": "tls/xlly-cloud.pem"}
   ```
   * `ca` 可以写**相对数据根**的路径（U 盘换盘符不影响）；
   * https 但没配 `ca` -> **拒绝连接**，绝不降级成"不校验"；
   * 钉错证书 -> `certificate verify failed`（另一张合法自签证书也过不了）；
   * 证书换了要**重放** `tls/xlly-cloud.pem` 到各设备；
   * 测试：`python tests/agents_lang_tls_test.py`（真 TLS 握手：钉对能连 / 钉错必须拒）。

## 7 实测（`python tests/agents_lang_test.py`）

* 协议：签名对/错、正文被改、类型未知、协议不匹配、超限 —— 逐条断言；
* 名册：紧凑写法解析、默认端口、IPv6 字面量、增删改停用、自我识别；
* 服务端：hello/status/notify（落收件箱）/task（桩 runner）/关掉委托后明确拒绝；
* **回环集成**：在 127.0.0.1 上起**两个独立进程**（各自 XLLY_DATA + config 的 `[agents]`），
  devA 委托 -> devB 跑 -> 结果回到 devA；顺带钉住 401/403/503 三条安全口径；
* 工具面：5 个 `peer_*` 工具确实注册进工具表（模型才用得上）；
* 别名 `agentlang` 登记在 `TOOL_ALIASES`（**不占 `TOOL_MAP` 的位**，保住
  「实现数 == schema 数」这个体检断言）；
* TLS：另见 `tests/agents_lang_tls_test.py`（自签 + 固定指纹）。
* v2 新增的 6 个套件（`reliable` / `caps` / `fleet_view` / `arch_fleet` /
  `handoff` / `discovery`）见 [`agents_lang_v2_design.md`](agents_lang_v2_design.md)
  §8.1 与 `HANDOFF.md` §73–§79（每节有真实输出）。

## 8 已知限制 / 下一步（[2026-10-17] v2 收尾后重写）

> v2（0.30.0）把原「下一步」里的大头逐条做出来了：可靠投递（租约 / 幂等 / 重试 /
> 进度 / 取消）、能力清单与路由、编队观测（`/fleet`、分布式 trace、体检动作）、
> 分布式编排（union ASSIGN、fleet 架构）、会话接力与记忆增量、UDP 发现与
> long-poll —— 逐条设计与验收见 [`agents_lang_v2_design.md`](agents_lang_v2_design.md)
> （§9 有逐步进度），工程证据见 `HANDOFF.md` §73–§79。
> 下面是**今天仍然成立**的限制（验过的 / 没验的，分开写清楚）。

1. **真机未验证项（如实标注，不冒充验过）**：真 U盘↔云 handoff、真机长跑 pull、
   跨网段 broadcast 发现、手机（Termux）侧 —— **未验证**；本机环回替代清单
   （`tests/_lang_manual_checklist.py`）已把清单 [1][2][4]–[11] 在真 HTTP +
   真独立进程上跑出真实输出（HANDOFF §79）。云主机与 UDP 广播本质不兼容，
   发现只对**同一网段**有意义。
2. **pull 仍是「从机来取」**：long-poll 把延迟压到秒级（有活即回，实测 0.8s 入队
   → 1.06s 取回），但不是主推；`pull=false` 时主连不到从就是明确失败，不假装排队。
3. **名册地址**：同网段可开 `discovery="broadcast"` 自动发现；跨网/公网仍要手填
   （云上可用来源 IP 自动更新的线索，见 v2 §5.6.2）。
4. **口令是对称的**：per-peer 子口令已实现（`/agents secret`，一台泄漏只影响那一对）；
   但协议层仍是共享密钥 HMAC —— 不做逐台公私钥 / 端到端加密（非目标，见 v2 §6）。
5. **发现信标无认证**：只进显示层、TTL 60s 自清、可整体关；真通信仍要过签名
   （fail-closed 不变）。
6. **分布式编排真机 A/B 未跑**（union 分配 / fleet 扇出全离线假件已验）：
   真机要花模型钱，标「未验证待预算」（v2 §8.3）。
7. **对端 usage 拿不到就 null**：pull 路径不带 usage 是已知边界；不估算（不编数）。
8. **证书轮换仍要手工重放**（自签 + 固定指纹口径不变）：换证书后各设备要重新拿一次
   `tls/xlly-cloud.pem`。
9. 明确不做（非目标，v2 不复议）：中继/多跳、端到端加密。

> [2026-10-17] 本稿是 v1 行为的说明书；v2 的完整设计、验收与证据在
> [`agents_lang_v2_design.md`](agents_lang_v2_design.md)（§9 有逐步进度）。
> **两者不冲突：v2 全部能力 opt-in，默认行为与 v1 逐字节一致。**
