# XLLY 新架构开发流程（给后续 AI）

> 读者：接手 `docs/design/arch/xlly_next_arch.html` / `next_arch_handoff.md`
> 继续开发 agent 的 AI。
>
> 一句话：**每次开发完成，必须更新架构图状态；没跑绿就不能标 ✓。**
>
> **内核已收口（2026-10-25）**；剩余开发（G7/真机 P≥2/Mesh/T5/MCP/A2A）见
> `next_arch_remaining_handoff.md`。

---

## 1. 唯一事实源

按优先级读：

1. `docs/design/arch/xlly_next_arch.html`：目标架构与状态图（单文件 SVG）。
2. `docs/handoff/next_arch_handoff.md`：T0-T5 任务、验收、环境。
3. `.trae/specs/agent-runtime-v2.md`：运行时契约与实现状态。
4. `.trae/specs/tasks.md`：当前排期与门禁。
5. 代码：`agent/self_orchestration.py`、`core/dispatch.py`、
   `protocol/contract.py`、`protocol/journal.py`、`observe/trace.py`、
   `arch/catalog.py`。

冲突处理：**代码事实优先，文档随后对齐**；不要按旧行号直接改，
`self_orchestration.py` 的旧行号只代表 T1 前快照。

---

## 2. 当前状态（2026-10-25）

| 标记 | 含义 | 当前项 |
|---|---|---|
| ✓ 绿 `#22c55e` | 代码 + 真实回归通过 | 单机自编排内核、T1 trace、T2 journal（T9/T10）、T3 dispatch/PeerWorker、T3d 并行/租约/写作用域、T4 Delivery、T5 catalog、queued 回捞（T23）（2026-10-25 `run_quick --strict` 组合回归全绿） |
| ◐ 橙 `#f59e0b` | 代码已落，回归待跑 | 当前无 |
| ○ 灰 `#64748b` | 未开始 / 旧件复用 | T3 真机跨设备证据闭环（含真机 `fetch_status`）、T5 路由接线、多设备 Mesh（Spec 已于 2026-10-25 收敛，实现未开始） |

**不要把 ◐ 提前改成 ✓。** 只有宿主机真实命令输出通过，才算 ✓。

---

## 3. 开发循环（一次只做一个任务）

1. **选任务**：只选 handoff 的 T0-T5 中一个，不要一口气全改。
2. **读代码**：先读目标文件与调用方，确认现有契约；不要重写内核。
3. **备份**：改前建 `*.bak-<YYYYMMDD>-<原因>`，例如
   `routes_chat.py.bak-20261024-selforch`。
4. **改代码**：
   - 新能力默认关（`XLLY_*` 开关或 `[agent]` / `[agents]` 配置）；
     唯一例外：`unified_dispatch` 已于 2026-10-25 默认开，显式 `0` 回旧路径；
   - P=1 行为与旧路径等价；
   - 复用旧组件，不新建 `core/loop.py`，不新增独立分布式编排层/共享黑板；
   - 不破坏旧端：跨设备新字段只在新请求方要求时出现。
5. **跑验证**：
   ```bash
   python -m compileall -q xlly_harness
   python tests/run_quick.py --strict
   python scripts/xlly_quickstart.py --check
   python tests/self_orchestration_test.py
   python tests/protocol_contract_test.py
   python tests/arch_catalog_test.py
   python tests/agents_lang_task_result_test.py
   ```
   本项目零第三方依赖，**不要用 pytest**。
6. **更新架构图**（见 §4）：◐/✓/○ + 底部日期。
7. **更新文档**：Spec/tasks/CHANGELOG/相关 README；
   运行 `python scripts/gen_ai_docs.py --write`，再跑 `ai_docs_test.py`。
8. **交付**：贴真实命令输出；未跑就写“未运行验证”，不得写“已通过”。

---

## 4. 架构图状态更新（硬要求）

文件：`docs/design/arch/xlly_next_arch.html`（单文件 SVG，直接浏览器打开）。

### 4.1 顶部状态徽标

SVG 里有一段：

```html
<!-- 2026-10-24 状态徽标：✓ 已完成 / ◐ 正在做 -->
<g id="status-badges">
  <text x="60"   y="218" fill="#22c55e" ...>✓ 单机自编排内核</text>
  <text x="245"  y="218" fill="#22c55e" ...>✓ T9/T10 实跑</text>
  <text x="580"  y="218" fill="#f59e0b" ...>◐ T3 代码已落·待回归</text>
  <text x="845"  y="218" fill="#f59e0b" ...>◐ T3a/T4 代码已落</text>
  <text x="1110" y="218" fill="#22c55e" ...>✓ T1/T2 实跑通过</text>
</g>
```

改法：
- 完成一项 → 把对应 `◐` 改成 `✓`，颜色从 `#f59e0b` 改成 `#22c55e`；
- 未开始 → `○`，颜色 `#64748b`；
- 文案保持短（一行能放下），不要盖住 y=238 的层标题。

### 4.2 底座策略注册表

在 `策略注册表` 框内有一行：

```html
<text x="160" y="1092" ...>◐ T5 代码已落</text>
```

T5 回归全绿后改成 `✓ T5 已通过`。

### 4.3 底部图例与状态摘要

HTML 底部有 `.legend` 和 `.foot`。状态摘要格式：

```html
<div class="foot" style="color:#9fb3c8">
<b>状态（YYYY-MM-DD）</b>：✓ ...；
◐ ...；
○ ...。
</div>
```

每次更新：
- 改日期；
- 把完成的项从 ◐ 移到 ✓；
- 把新开工项写进 ◐；
- 未开始项留 ○。

### 4.4 图片更新检查

改完 HTML 后：
- 用浏览器打开，确认徽标不重叠、底部摘要换行正常；
- 如果环境有截图/浏览器工具，生成一张新截图；没有就确保 HTML 本身可打开；
- 不要只改代码不改图。

---

## 5. 各任务的文件与口径（避免旧文档错误）

| 任务 | 文件 | 关键口径 |
|---|---|---|
| T1 trace | `observe/trace.py` | `xl-<16hex>`；关闭时 `trace_id=""` |
| T2 journal | `protocol/journal.py` | `data/journal/<trace_id>.jsonl`；`prev` 链；空证据 verdict 拒写 |
| T3 dispatch | `core/dispatch.py` | `LocalWorker/PeerWorker`；`XLLY_UNIFIED_DISPATCH` 默认开（显式 0 回旧路径）；P=1 同路径；远端失败本地兜底；排队不重复 |
| T3d 并行 | `core/dispatch.py` + `agent/self_orchestration.py` | `parallelism()` / `dispatch_many()`；P=min(就绪,可用对端+1)；本地只主线程；租约 TTL 900s；`queued` 保留租约；`write_scopes`/`outputs` 冲突不同批 |
| T3c 对端回信 | `agents_lang/transport.py` + `service.py` | `want_task_result=True` 时回 TaskResult JSON；不请求仍纯文本；`extra.trace` 原样回传 |
| T4 Delivery | `protocol/contract.py` | `ticket=xlly-delivery/1 + task_id/trace_id/summary/evidence/caveats`；空 evidence 不合法 |
| T5 catalog | `arch/catalog.py` | 12 个策略从 `arch/base.REGISTRY` 生成；`xlly` 在、`peers` 不在；`route()` 只建议、不接线 |
| T2/T5 自检 | `health.py` | `_check_journal`（prev 链断裂报警）+ `_check_catalog`（12 策略/默认 react）接入 doctor |

旧 handoff 里有两处已修正：
- T0 不是 `pytest`，是 `python tests/run_quick.py --strict`；
- T5 第 12 个策略是 `xlly.py`，`peers.py` 是对端 helper。

---

## 6. Definition of Done

一项任务只有同时满足才标 ✓：

1. 代码完成，默认开关符合预期 / P=1 等价（`unified_dispatch` 默认开，显式 0 守旧路径）；
2. 有真实测试输出（不是“应该能过”）；
3. 新测试登记进 `run_quick.py`；
4. `gen_ai_docs --write` 后 `ai_docs_test` 绿；
5. Spec/tasks/CHANGELOG/README 同步；
6. **架构图状态已更新**（徽标 + 底部日期）；
7. 有备份/开关可回滚。

只满足 1-2 的，标 ◐，不标 ✓。

---

## 7. 环境注意

- 内置 Shell 可能报 `process failed to start`（连 `echo hello` 都失败）；
  这不是命令问题，是通道问题。
- 不要用 Computer Use 去读 mintty 文本：它的无障碍树不暴露终端正文，
  只能看到窗口/滚动条，读不到测试输出。
- Shell 坏时：把命令清单交给用户，让用户在本机终端跑并贴输出；
  你继续写代码，不要反复折腾终端。
- 不要把“未跑”写成“通过”；本项目明确禁止。

---

## 8. 状态更新示例

T3 回归全绿后：

```diff
- <text x="580" y="218" fill="#f59e0b" ...>◐ T3 代码已落·待回归</text>
+ <text x="580" y="218" fill="#22c55e" ...>✓ T3 已通过</text>
```

底部：

```diff
- <b>状态（2026-10-24）</b>：... ◐ T3 dispatch...
+ <b>状态（2026-10-26）</b>：✓ T3 dispatch；◐ T4/T5...
```

---

## 9. 最后

**代码可以迭代，状态图不能失真。**
每完成一次开发，先更新图，再向用户汇报；图是团队和后续 AI 的唯一进度看板。
