# `xlly_harness/arch` —— "怎么想"层：11 个 opt-in 推理架构 + 默认 react

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：在 `agent/loop.run_agent`（"能动手"）之上编排**多轮/多角色/多形态的推理流程**（"怎么想"）。
边界：不实现工具、不做 UI；默认架构 `react` 与 `run_agent` 逐字节一致；所有架构 **opt-in**（`config.ARCHITECTURE`）。

## 关键文件（16 个模块，本表列主要 12 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `base.py` | 609 | 公共层：`ArchContext` `:126`、`ArchBase` `:370`、`ArchRegistry` `:401`、`register_defaults()` `:496`、`run_arch()` `:546`、前缀解析 `:588` |
| `port.py` | 756 | 跨平台架构：勘察→分平台规划→本机验证→平台矩阵（`run()` `:532`，172 行） |
| `union.py` | 552 | 分 lane 推进→接缝检查（纯代码硬闸）→合成（`run()` `:276`，246 行） |
| `probe.py` | 429 | 取证式：列未知项→排序实测→代码判停机→带证据交付 |
| `xlly.py` | 418 | 融合架构：按目标特征动态选形态并编排其它架构 |
| `frugal.py` | 366 | 节用：按上下文余量决定步数/补轮，余量紧如实早停 |
| `fleet.py` | 267 | 分布式编队扇出（默认不可用，需 `ARCH_FLEET_PEERS`） |
| `cascade.py` | 203 | 分层升级：最省档→代码校验→不过才升档 |
| `debate.py` | 180 | 多角色独立作答 + critic 收敛 |
| `tournament.py` | 171 | 多角度尝试：代码校验裁定，一命中即停 |
| `react.py` | 44 | 默认架构：直接转发 `ctx.run_loop()`（= run_agent） |
| `plan_execute.py` / `reflexion.py` | 143 / 131 | 先规划再执行 / 执行后强制自评重来 |

## 入口与数据流

- 选择：`config.ARCHITECTURE` 默认 `"react"`（`config.py:456`）；也可用 `/arch xxx` 前缀临时切换（`base.py:588 parse_arch_prefix`）。
- 调用方（实测）：`cli/slash_commands.py:1220`、`server/routes_mode.py:367` → `run_arch(name, goal, ctx)`（`base.py:546`）。
- 向下：每个实现通过 `ctx.run_loop()`（`base.py:307`，默认注入 `agent/loop.run_agent`）与 `ctx.ask()`（`:240`，单次模型问答）触达模型；`ctx` 处理 usage/预算/事件（`absorb_usage` `:330`、`over_budget` `:361`）。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`config` 12（全延迟）、`agents` 8、`agents_lang` 7（全延迟）、`agent` 5、`tools` 3、`quiet` 5。
- 入：`cli` 6（全延迟）、`agents_lang` 4、`server` 3 —— 由上层界面/服务触发，不主动依赖它们的内部。

## 相关测试（tests/）

`arch_base_test.py`、`arch_plan_execute_test.py`、`arch_reflexion_test.py`、`arch_debate_test.py`、`arch_union_test.py`、`arch_probe_test.py`、`arch_port_test.py`、`arch_port_multi_test.py`、`arch_frugal_test.py`、`arch_cascade_test.py`、`arch_tournament_test.py`、`arch_xlly_test.py`、`arch_fleet_test.py`、`arch_cli_test.py`、`arch_menu_test.py`。

## 坑 / 注意事项（带 file:line）

- **全部测试用假件**（`tests/_arch_fakes.py`），**真机 A/B 从未做过**：`docs/arch_xlly_design.md:199`、`docs/arch_layer_spec.md:492`、`docs/token_economy_research.md:324` 均明确写"真机收益未验证"。任何"省 X%"的说法只能当桩件估算。
- 架构 `run()` 本身是 150-250 行的大函数（`union.py:276` 246 行、`port.py:532` 172 行、`xlly.py:246` 173 行）：改流程先看单测假件契约。
- `cascade.py:19` 记录 `model` 槽位**预留但当前未接通**（便宜档模型实际不切）——不要把"接便宜模型"写进文档。
- 默认 react 逐字节不变是铁律（`xlly.md` 铁律 1）；新架构必须 opt-in（配置默认关/空）。
- 分布式编排（union/fleet）默认关：`ARCH_UNION_DISTRIBUTE=0`、`ARCH_FLEET_PEERS=""`（`config.py:484-490` 附近）。

## 维护提示

- 新增架构：继承 `ArchBase` 实现 `run(goal, ctx, on_step)`，在 `base.py register_defaults()` 注册，补一个与 `arch_base_test.py` 同风格的假件测试。
- 真机验证要花真钱/真设备：做不了就在测试与文档里如实标"未验证"（项目铁律 3/4）。
