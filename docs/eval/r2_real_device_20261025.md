# R2 · 真机 P≥2 验证报告（2026-10-25）

> 结论：**阶段 0/1/2/3 在真机上通过；阶段 4 部分通过（反向未做、≥2 远端并发不可验证）。**
> 因此 R2 徽标**不改为通过**，维持 ◐。全部数字来自真机实测，无假 peer、无估算。

---

## 0. 环境（实测）

| 项 | 值 |
|---|---|
| 本端 | usb（Windows / U 盘端），harness 0.41.2，8765 在监听（pid 30756） |
| 对端 | cloud（cloud-host，Linux x86_64），harness 0.41.2，systemd xlly-lang active |
| 连通方式 | 本端 → 对端：`127.0.0.1:8443`（ssh 隧道，https），对端服务监听 443 |
| 统一派发 | `_dispatch_enabled() = True`（两端一致） |
| trace | `_trace_enabled() = False`（两端一致）；本次验证在脚本内用 `XLLY_TRACE=1` + 显式 trace_id |

**身份口径说明（重要）**：主进程（真 agent）自报 `usb` / `role=worker`（本机 hello 实测 `{"name": "usb", "role": "worker", "needs_token": true}`）。
本次验证脚本是独立进程，config 模块在脚本环境里未加载 `[agents]` 段，`R.self_name()` 退化成平台名 **`win`**。
所以对端名册里登记的名字是 `win`。这是**环境差异**，不是身份串味；但下次应在主进程内跑，避免这一层歧义。

---

## 1. 前置检查（缺一即停）

### 1.1 名册与 ping

```
$ python r2_stage0.py
self_name = win
名册: [{"name": "cloud", "host": "127.0.0.1", "port": 8443, "scheme": "https", "enabled": true}]
default_workers() -> 1 个，available=True
hello: ok=true
ping (首次): ok=false  HTTP 401「缺少签名（X-XLLY-Sig 头）」
```

**卡点与修复**：本端名册里 `cloud` 条目没有 `secret`，而签名规则是
「发送侧用**对端的 secret** 签，接收侧用**本端的 token** 验」（`protocol.sign/verify`）。
两端 token 指纹实测一致（`b6d0052088b1`，各 30 位）→ 是同一个群口令。

给 `cloud` 条目补 secret 后，**引出第二个坑**：`registry.set_secret()` 重写 peer 时丢掉了
`scheme` 与 `ca` 两个字段（只剩 name/host/port/secret），导致 `base_url` 退化成 `http://`，
对端是 https，于是全部请求变成 `RemoteDisconnected`。补齐 `scheme=https` / `ca=tls/xlly-cloud.pem` 后恢复。

```
$ python r2_repair_peer.py
base_url: https://127.0.0.1:8443
hello: ok=true
ping : ok=false  HTTP 403「对端 'win' 不在我的 agents 组里」
```

对齐说明：`routes_agents_lang.py` 的判定是「名字不在名册，且本端 role≠worker 或 accept_master=False → 403」。
对端 role=master 且名册里没有 `win` → 403。在云端名册登记 `win`（enabled=true，secret=群口令）后：

```
$ python ... ping
ping  : {"ok": true, ... "from": "cloud", "to": "win" ...}
peers : {"ok": false, "error": "读不到对端名册（连不上或签名被拒）"}
```

**阶段 0 判定：通过**（A↔B 可见、ping 通、签名通）。
`peers` 接口仍失败，但不影响委托链路，记为遗留项。

---

## 2. 阶段 1 · 委托（真机执行）

```
$ python r2_stage1_delegate.py
trace_id = xl-cd5f368527e8494e
marker   = R2MARK123720
delegate 返回（3.3s）ok=true
reply.text(解析后) = {
  "schema": "xlly.task_result/1", "ok": true,
  "result": "```\ncloud-host\nLinux x86_64\n2026-10-25T04:37:21Z\nR2MARK123720\n```",
  "evidence": [{"kind": "task", "cmd": "agents_lang.task",
                "out": "原始输出…", "status": "done", "seconds": 3.18}],
  "worker": "cloud",
  "trace_id": "xl-cd5f368527e8494e",
  "queued": false
}
```

**判定：通过。** 证据：对端主机名 `cloud-host`、内核 `Linux x86_64`、UTC 时间、
以及为本轮临时生成的唯一标记 `R2MARK123720` 原样返回（不是缓存、不是编造）。
`evidence` 非空，`trace_id` 与本端生成值完全一致。

---

## 3. 阶段 2 · 取回与对账

第一次取回失败，原因是**拿错了 key**：

```
fetch_status(cloud, d98dd2834f50) -> HTTP 404「没有这条执行存档：d98dd2834f50」
```

`d98dd2834f50` 是**回包 id**，不是对端存档的 `task_id`。重新委托时显式指定 `task_id`：

```
$ python r2_stage1b.py
task_id  = r2task123739
trace_id = xl-7f0e06d6d8384cfe
marker   = R2K123739
delegate  ok=true (3.7s)
fetch_status(cloud, r2task123739) -> 第1次 ok=True status=done
  text: "…cloud-host…1792903061…R2K123739…"
```

对端 done 存档逐字段核对：

```
$ ssh cloud 'python3 /tmp/r2_cloud_done.py r2task123739'
位置: /tasks/r2task123739
键: ['status','text','seconds','attempts','from','usage','trace_id','remote_trace','ts']
trace 相关: {'trace_id': '7ee5aeb14a2b', 'remote_trace': 'xl-7f0e06d6d8384cfe'}
status: done   from: win
```

**判定：通过。** 硬证据是 `remote_trace = xl-7f0e06d6d8384cfe`，与本端生成值逐字符相同
（对端另有一个自己的 turn 级 `trace_id=7ee5aeb14a2b`，两者不混）。

证据契约（空证据必须判非法）：

```
$ python r2_stage2_fetch.py
空证据 -> ["ticket 不匹配", "evidence 为空", "caveats 必须是列表"]
有证据 -> ["ticket 不匹配", "caveats 必须是列表"]
```

`evidence=[]` 被判非法 ✓。`ticket 不匹配` 是本次构造的测试数据缺 ticket 字段所致，
不是缺陷；但说明 **`validate()` 要求 ticket/caveats 完整**，后续写 Delivery 时必须补齐。

---

## 4. 阶段 3 · 长任务排队回捞

先澄清一处文档错误：`_recover_queued` **不在 `core/dispatch.py`**，
它在 `agent/self_orchestration.py:1189`（闭包）。`dispatch.py` 侧提供的是原语
`PeerWorker.poll()`（L252）。本次验证的是这两个真机原语。

复现（本端只等 8 秒，任务本身 25 秒）：

```
$ python r2_stage3_long.py
worker: cloud available: True
第1次 run：耗时 8.1s -> {"ok": false, "error": "超时（8.0s）"}
轮询回捞：
  第1次 (+5s)  queued=True
  第2次 (+10s) queued=True
  第3次 (+15s) queued=True
  第4次 (+20s) queued=False ok=True
最终：
  marker 出现   : True
  trace_id 一致 : True
  result: "原始输出（本机实际执行，未改写、未跳过 sleep）：``` R2LONG123831 1792903137 ``` …
           - sleep 25 真实等待了 25 秒后才输出"
```

**判定：通过**，但有一处与规格不一致需记录：
本端超时返回的是 `{"ok": false, "error": "超时（8.0s）"}`，**不是** `queued=True`；
`queued=True` 出现在随后 `poll()` 的返回里（对端仍在跑）。也就是说
「B 先回 accepted」这条路径本次没有走通，实际走的是「A 超时 → 对端继续跑 → A 轮询捞回」。
两条路径最终都能续跑，但成因不同，不应混为一谈。

---

## 5. 阶段 4 · 反向 + 并行（部分通过）

### 5.1 P=2 派发

```
$ python r2_stage4_p2.py
可用对端数: 1 -> P 上限(远端槽): 2（本地也算一路）
[0] worker=cloud ok=True  markerA=True markerB=False   ← 真机，sleep 4 后 echo R2PA123926
[1] worker=local ok=True  markerB=True markerA=False   ← 本地
总耗时 10.2s，本地槽 max_active=1
能否验证 ≥2 远端并发: **不能（只有 1 台对端）**
```

**判定：部分通过。** 一个远端槽 + 一个本地槽的派发、结果按序回填、marker 不串，都真的成立；
但「两个远端并发」和「写作用域冲突 max_active==1」这两个门槛**本次无法验证**——
它们需要 ≥2 个可用对端，而名册里只有 cloud 一台。

### 5.2 反向委托

未做，如实记录原因：
- 云上名册里 `win` 的地址是占位 `127.0.0.1:8765`，指的是**云端自己**的端口，不是本机；
- 对端在公网、本机在内网，云端没有到本机的路由。要真反向，必须先建**反向隧道**
  （`ssh -R 8765:127.0.0.1:8765 cloud`），并确认云端 8765 未被它自己的服务占用；
- 本机服务端实测可收活：`http://127.0.0.1:8765/v1/agents/lang/hello`
  → `{"ok": true, "name": "usb", "role": "worker", "needs_token": true}`，
  即协议侧 `role=worker + accept_master=true` 是放行的，只差网络。

---

## 6. 本次对配置的改动（全部可回滚）

| 位置 | 改动 | 备份 |
|---|---|---|
| 本机 `data/agents_lang.json` | 给 `cloud` 条目补 `secret`（= 群口令） | `agents_lang.json.bak-r2-20261025-123600` |
| 本机 `data/agents_lang.json` | 补回被 `set_secret` 吞掉的 `scheme=https`、`ca=tls/xlly-cloud.pem` | `agents_lang.json.bak-prepend-*` |
| 云端 `/opt/xlly/data/agents_lang.json` | 新增 `win` 条目（enabled，secret=群口令，host 占位） | `agents_lang.json.bak-r2-123703` |

---

## 7. 发现的两个真实缺陷

1. **`registry.set_secret()` 丢字段**：重写 peer 时只保留 name/host/port/secret，
   `scheme` 与 `ca` 被静默丢弃 → https 对端全部变成 `RemoteDisconnected`，
   且报错完全不指向真因。建议：读改写时只 merge 目标字段，不要重建整个字典。
2. **`peers` 接口 403/失败**（读不到对端名册）：签名已通过、ping 已通过，该接口仍失败，
   原因未查明。不影响委托，但会让「对端能力卡」类功能失效。

---

## 8. 复现命令（按顺序）

```bash
# 前置（两端各一次，密钥长度只打印不显示明文）
python runtime/tmp/r2_cloud_fp.py            # 本端 token 指纹
scp runtime/tmp/r2_cloud_fp.py cloud:/tmp/ && ssh cloud 'python3 /tmp/r2_cloud_fp.py'

# 阶段 0
python runtime/tmp/r2_stage0.py

# 阶段 1/2（真机委托 + 取回对账）
python runtime/tmp/r2_stage1b.py
ssh cloud 'python3 /tmp/r2_cloud_done.py r2task123739'

# 阶段 3（长任务回捞，约 45 秒）
python runtime/tmp/r2_stage3_long.py

# 阶段 4（P=2，仅 1 远端 + 1 本地）
python runtime/tmp/r2_stage4_p2.py
```

---

## 9. 要全绿还差什么

1. 第二台对端（手机或另一台机器）接入名册且 ping 通 → 才能验证 ≥2 远端并发与写作用域冲突门槛。
2. 反向隧道（`ssh -R`）+ 云端 8765 空闲 → 才能验证 B→A 反向委托。
3. 修 `set_secret` 丢字段 → 否则每加一台 https 对端都要手工补 `scheme`/`ca`。
4. 在主进程内跑（而非独立脚本）→ 身份名一致（`usb` 而非 `win`），去掉这层歧义。

在 1、2 完成之前，R2 的状态应保持 **◐（部分通过）**，不改为 ✔。
