# `xlly_harness/agents_lang` —— 设备间 agent 协议（名册/签名/TLS/发现/编队/handoff）

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：让**不同设备上的 agent 互相说话、委托任务、编队协作、交接会话**（agent 之间的"普通话"）。
边界：不实现业务任务；只做信封格式/签名/传输/对端编排。**分布式默认关闭**（`discovery=off`、`ARCH_FLEET_PEERS=""`、远端步骤默认 0）。

## 关键文件（12 个模块，本表列主要 10 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `registry.py` | 1,020 | 名册（agents 组）：config 紧凑写法 + `data/agents_lang.json` |
| `service.py` | 636 | 对端来消息的处理（hello/status/notify/task/reply）；`handle_message()` `:422` |
| `transport.py` | 520 | 出站投递（urllib HTTP，含超时/重试） |
| `caps.py` | 427 | 能力协商（对方能做什么） |
| `fleet.py` | 335 | 编队清单与扇出 |
| `discovery.py` | 267 | 设备发现 |
| `protocol.py` | 194 | 信封格式 + 签名：`PROTO="xlly.agents.lang/1"` `:21`、`load()` `:75` |
| `guard.py` | 191 | 时间窗/重放/限流 |
| `handoff.py` | 174 | 会话交接 |
| `identity.py` | 71 | 稳定 `device_id`（原子写 + 0600 + 失败降级） |
| `tls.py` / `router.py` | — | TLS 指纹校验 / 消息路由 |

## 入口与数据流

- 入站：对端 → `server/routes_agents_lang.py` 暴露的 `/v1/agents/lang/*` → `guard`（时间窗/重放/限流）→ `protocol.load()`（签名/TLS 校验）→ `service.handle_message()`。
- 出站：`peer_*`/`devices_*` 工具（`tools/agents_lang_tools.py`）与 `arch/fleet.py` → `transport` → 对端 HTTP(S)。
- 身份：`device_id` 被 `service.py:44/47`、`fleet.py:63/66/130`、`routes_agents_lang.py:76` 使用；落数据根 `device_id` 文件。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`config` 17（全延迟）、`quiet` 13（延迟 12）、`platforms` 4（全延迟）、`tools` 4（全延迟）、`arch` 4、`trace` 4。
- 入：`cli` 14（全延迟）、`server` 7（延迟 3）、`arch` 7、`tools` 5（延迟 2）、`goal_mode` 3、`events` 1、`boot` 1。

## 相关测试（tests/）

`agents_lang_test.py`、`agents_lang_tls_test.py`、`agents_lang_reliable_test.py`、`agents_lang_caps_test.py`、`agents_lang_handoff_test.py`、`agents_lang_discovery_test.py`、`agents_lang_identity_test.py`、`device_id_test.py`、`fleet_view_test.py`、`arch_fleet_test.py`、`sync_rule_extras_test.py`。

## 坑 / 注意事项（带 file:line）

- **网络路径静默失败最集中**：`discovery.py` 9 处、`caps.py` 8 处、`service.py` 8 处、`registry.py` 3 处严格吞异常——对端感知就是"没反应"。
- 协议约束：正文上限 64KB、信封上限 256KB、HMAC-SHA256 签名、TLS 证书指纹校验（`protocol.py`）；改字段必须保持与旧端兼容并升 PROTO 版本。
- 远程 API 默认只放行 `/v1/agents/lang/*`，其他 API 要 token/回环（AGENTS.md §6）；不要把管理 API 暴露到远程。
- `identity.py:59-71`：写盘失败仍返回本次可用 `device_id`（不阻塞），但下次进程可能换 ID——依赖 ID 稳定的逻辑要容忍。
- 默认关闭能力（discovery/fleet/remote steps）不得在文档里写成默认可用（本项目铁律）。

## 维护提示

- 改协议/信封：跑 `agents_lang_*` 全套 + `fleet_view_test.py`；真机双端验证需要设备，做不了如实标"未验证"。
- 改名册/发现：注意机器专属文件与 `config.toml`/`secrets.toml` **永不同步**（`xlly.md` §1）。
- 新增消息 kind：`protocol.py` 白名单 + `service.handle_message` 分支 + 测试三处同步。
