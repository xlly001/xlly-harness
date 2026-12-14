# `xlly_harness/modes` —— Plan/Team/Goal 模式注册、路由与只读拦截配置

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：把 `/plan`、`/team`、`/goal` 等模式做成**可注册、可叠加**的模块，决定"当前能不能写、要不要审批、prompt 加什么"。
边界：只产出模式状态与判定；**执行拦截**在 `tools/registry._mode_gate`，不在本目录。

## 关键文件（7 个模块，全部）

| 文件 | 行数 | 作用 |
|---|---|---|
| `mode_registry.py` | 205 | 模式注册表（`ModeSpec`/`MODES`/`register_mode`）；`plan_allows()` `:82`（只读白名单，deny-by-default） |
| `router.py` | 138 | 前缀解析与路由：`parse_modes()` `:29`、`route()` `:105`、`describe_stack()` `:132` |
| `orchestrator.py` | 137 | 模式叠加编排 |
| `base.py` | 130 | 模式基类/公共逻辑 |
| `state.py` | 124 | 当前模式组合持久化（`load_mode_state()` `:57`、`_ex()` `:71`、`save()` `:94`） |
| `plan_mode.py` | 98 | Plan 模式的 prompt 扩展与阶段 |
| `__init__.py` | 27 | 导出注册表与路由函数 |

## 入口与数据流

- 用户输入带 `/plan ...` 等前缀 → `cli`（`slash_commands`/`session_loop`）→ `router.parse_modes/route` 解析并叠加。
- 工具执行时：`tools/registry.py:664 _mode_gate()` → `mode_registry.plan_allows()`（`registry.py:699/715`），读模式状态文件判断是否处于"待批准计划"阶段。
- 状态：`data/current_mode_state.json`（机器运行态，不跨设备同步）。
- 被 `server/routes_mode.py`、`arch/` 调用（实测入：`cli` 10、`server` 5、`tools` 2、`arch` 2）。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`quiet` 3、`config` 2 —— 几乎无出依赖，属"纯逻辑层"，是被低估的好设计。
- 入：`cli` 10（全延迟）、`server` 5（全延迟）、`tools` 2、`arch` 2。

## 相关测试（tests/）

`modes_test.py`、`modes_e2e_test.py`、`test_plan_mode.py`、`test_mode_orchestrator.py`、`mode_runtime_test.py`、`mode_stack_sim.py`（辅助）、`mode_api_test.py`。

## 坑 / 注意事项（带 file:line）

- **模式状态损坏必须 fail-closed**：`tools/registry.py:667-705` 记录旧实现"`run_shell` 被当只读放行"的 P0 事故；现在状态文件损坏时写/执行类一律拒绝，只读工具照常。
- Plan 只读白名单 `plan_allows()` 是 deny-by-default；新增"只读 shell 命令"必须过 `_PLAN_SHELL_OK` 评审（`mode_registry.py:62-67` 附近），否则会重开 `python -c "open(...,'w')"` 的口子。
- 状态文件路径随数据根（`config.ROOT_DIR`），测试必须用 `XLLY_DATA` 隔离，别污染真实模式状态。
- 模式状态不跨设备同步（机器运行态），文档别写成"换设备接着用"。

## 维护提示

- 新模式：在 `mode_registry.py` 注册 `ModeSpec`（prompt 扩展/工具拦截/生命周期钩子）即可被 `/前缀` 路由。
- 改只读白名单：跑 `test_plan_mode.py` + `permission_gate_test.py` + `mode_runtime_test.py`。
- 三界面共享模式语义：不要在每个界面各写一套模式判断。
