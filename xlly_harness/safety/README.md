# `xlly_harness/safety` —— 风险分级、权限档位、确认通道与自保护

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：判断一次工具调用**要不要问用户、能不能执行**（风险分级 + 权限档位 + 确认通道 + 预检/自保护）。
边界：只产出 allow/deny/ask 结论与文案，不执行工具（执行在 `tools/registry.execute`）；确认通道在无交互时必须 fail-closed。

## 关键文件（10 个模块，本表列 9 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `permission.py` | 547 | 权限档位与判定核心：`decide()`、`request_approval()`、`get_level()`；`:479` 延迟 import tools |
| `auto_approve.py` | 482 | 自动批准策略（低风险批量放行） |
| `impact.py` | 469 | 影响面评估（写哪里/删多少） |
| `sentinel.py` | 419 | 模型复核风险（**会发真实模型网络调用**） |
| `classifier.py` | 340 | 风险分级 + `FORCE_ASK` 高危强制确认 |
| `preflight.py` | 335 | 预检探针（`_run_probe`/`observe`） |
| `self_guard.py` | 257 | 保护自身代码/数据不被改 |
| `double_confirm.py` | 187 | 二次确认（`:56` 延迟 import tools） |
| `guard.py` | 73 | 确认通道管理：无通道/超时一律拒绝 |

## 入口与数据流

- 唯一调用汇合点：`tools/registry.py:609 _permission_gate()` → `permission.decide()`（`registry.py:638`）→ `request_approval()`；异常一律**拒绝**（`registry.py:619-622` 记录 fail-open 事故后的修复）。
- 模式闸门：`tools/registry.py:664 _mode_gate()` → `modes.mode_registry.plan_allows()`（`:699/715`）。
- 直接调用方：`agent/loop.py`（危险命令确认）、`agents/batch`、`cli`（提示/审批 UI）。
- 导出面：`safety/__init__.py:1-16` 导出 `decide/get_level/set_level/request_approval/classify` 等。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`config` 14（全延迟）、`quiet` 12（延迟 6）、`tools` 5（**全部函数体内延迟 import**）、`config_loader` 2、`platforms` 2、`goal_mode` 1。
- 入：`tools` 12（全延迟）、`agent` 6（全延迟）、`config` 1、`cli` 1、`batch` 1。

## 相关测试（tests/）

`double_confirm_test.py`、`permission_gate_test.py`、`danger_false_positive_test.py`、`sentinel_test.py`（假模型）、`sentinel_live_test.py`（真模型，手动、不进快组）、`behavior_test.py`、`upgrade_v0281_test.py`。

## 坑 / 注意事项（带 file:line）

- **禁止 fail-open**：权限模块自身异常时 `registry.py:619-622` 已明确改为"拒绝执行"；新增路径不得退回 `return None` 放行。
- **「选项集合」≠「批准集合」**（2026-11-16 手机线实测）：`request_approval` 收到的 `opts` 是
  **给用户看的全部选项**，不是批准词表。判定一律走 `permission.py::_answer_kind`：只有
  `opts[0]` 算批准，`opts[1:]` 一律拒绝且**先于**任何前缀/词表匹配。旧写法
  `set(opts) | {...}` 会把「拒绝」（以及各语种拒绝标签）并进批准集合，实测导致
  **点拒绝反而执行工具**。新增选项时只追加到 `opts[1:]`，不要再往肯定词表里塞选项原文。
- `sentinel.py` 的模型复核路径**会真的发起网络调用**（把命令文本送到模型端点，成本/隐私），改动前读 `permission.py:198-211` 与 `auto_approve.py:336-341` 的采信链路。
- **重入/延迟 import**：safety→tools 5 处（`double_confirm.py:56`、`permission.py::request_approval`（函数体内）、`preflight.py:166/183/309`）全在函数体内，`compileall` 看不见；safety 不能独立 headless 复用。
- 少数风险判定依赖模型置信度（>=0.90 可降级），这是被审计过的 P1 设计点，不是 bug，但改阈值要重跑 `sentinel_test`。
- 审计留痕默认静默（`quiet` 需 `XLLY_DEBUG`）：被吞的确认异常在生产默认不可见。

## 维护提示

- 新增确认/审批入口：先走 `guard.py` 的通道抽象（`no_channel`/`timeout`/`empty` 一律拒绝），不要在业务里直接 `input()`。
- 改 `permission.decide` 后跑 `permission_gate_test.py` + `behavior_test.py`；改 sentinel 跑 `sentinel_test.py`（真模型验证另开预算）。
- 安全默认值（`PERMISSION_LEVEL` 当前默认 `auto`，`config.py:575`）属产品决策，改动需用户拍板。
