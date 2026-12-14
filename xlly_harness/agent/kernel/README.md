# `xlly_harness/agent/kernel` —— run_agent 的"内核三件套"（规划/重试/反思）

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：给 `agent/loop.py` 的 `run_agent` 补上**结构化思考、失败重试、自我反思**三种横切能力。
边界：它**不是独立入口**；import 本包不会生效，必须由 `loop.py` 在文件末尾调用 `auto_patch()` 后才有行为。

## 关键文件（4 个模块，全部）

| 文件 | 行数 | 作用 |
|---|---|---|
| `retry.py` | 118 | 连续失败计数与退避；`record()` 记录工具结果、`note_fail` 驱动重试 |
| `reflect.py` | 91 | 回合后反思/学习（`remember` 等），挂在 loop 的失败路径上 |
| `planner.py` | 52 | 结构化思考（planner.patch 找 `loop._stream_with_hook`） |
| `__init__.py` | 32 | `auto_patch()` 编排 + 上面那条事故注释（务必读） |

## 入口与数据流

- 接入点：`agent/loop.py:15` `from . import kernel`（仅导入，不打补丁）；`agent/loop.py:1761` 在**文件末尾**（所有被 patch 目标已定义）调用 `kernel.auto_patch()`。
- 使用方：`arch/reflexion.py` 通过 `agent/kernel/reflect` 做自评（实测 in：`arch` 2 条）。
- 数据：重试状态在进程内（`retry` 计数器）；反思产物经 quiet/log 与 loop 的 hook 流出，不单独落盘。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`quiet` 2、`tools` 1（延迟）——非常薄，基本只 patch 不实现业务。
- 入：`arch` 2（`reflexion` 用 reflect）；`agent` 通过 `from . import kernel` 接入（同包内，未计入跨子包表）。

## 相关测试（tests/）

- `arch_reflexion_test.py`（覆盖 reflect 的反思逻辑，用假件）。
- 无 kernel 专属测试：改这里属于"无回归网"区域，最低要求手跑 `behavior_test.py` + `p0_regression_test.py` + `p1_split_semantics_test.py`。

## 坑 / 注意事项（带 file:line）

- **不要在 import 时 auto_patch**：`__init__.py:4-18` 记录了 v0.26 的真实事故——import 时 patch，被 patch 的目标函数还没定义，`planner`/`reflect` 静默 no-op、`retry` 装上但因 `note_fail` 零调用永不触发，"整层等于没接上且没有任何报错"。
- **patch 目标在 `loop.py` 的私有函数名上**（如 `_stream_with_hook` 在 `loop.py:1098` 附近）：重命名会静默失配，改 loop 内部函数名必须同步改 patch。
- `retry.note_fail` 如果无人调用，重试永不触发（历史坑，见 `__init__.py:11-15`）。
- `__init__.py` 自身有 1 处严格吞异常：失败可能变成"静默不生效"。

## 维护提示

- 新增横切能力：在 kernel 下建模块 + 提供 `patch(loop_module)`，并在 `__init__.py auto_patch()` 里**幂等**注册；不要动 import 时序。
- 任何 patch 失败都要打印/上报（`auto_patch` 返回 False 时 `loop.py:1761` 会记录），不要静默。
- 改 `loop.py` 中被 patch 的函数，先跑 `arch_reflexion_test.py` 再跑快组。
