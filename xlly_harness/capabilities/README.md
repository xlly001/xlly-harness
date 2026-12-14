# `xlly_harness/capabilities` —— 可选能力门面：tasks/pdf/vision/host，按需加载 + 健康聚合

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一个**门面（facade）**：把按平台/依赖可选的子能力（`tasks`、`pdf`、`vision`、`host`）统一
`load_all()`（导入即注册工具）与 `health_all()`（聚合就绪状态）。**边界**：本目录几乎不含实现，
真正的工具在子包里；失败只降级成状态字符串，不阻断主程序。

## 关键文件

| 文件/目录 | 行数 | 作用 |
|---|---|---|
| `__init__.py` | 35 | 门面：`load_all()` / `health_all()` / `list_capabilities()`；import 即加载 |
| `tasks/` | 子包 | 任务清单类能力（见其内 `tools.py`） |
| `pdf/` | 子包 | PDF 读取/处理能力 |
| `vision/` | 子包 | 视觉能力（取决于模型/依赖） |
| `host/` | 子包 | 宿主环境相关能力（**不在 `load_all` 名单里**，需单独 import） |

## 入口与数据流

- 入口：`import xlly_harness.capabilities` 触发 `load_all()`（`__init__.py:30-34`）；子包内的
  `@tool(...)` 在 import 时注册进全局注册表。
- 状态：`health_all()` 对每个子包调 `health()`（`__init__.py:17-25`），返回 `{name: {ready, error}}`；
  `list_capabilities()` 只给名字。
- 失败语义：`load_all()` 捕获所有异常并写进返回 dict（`__init__.py:10-14`），**不抛**。

## 依赖方向（实测 import）

- 被谁 import：ast 实测**没有外部模块 import 本目录**（靠 import 副作用）；工具加载链
  （`tools/__init__.py` 的模块扫描）并不直接扫这里——所以 `capabilities` 是否被加载取决于调用方
  是否显式 import。
- 本目录 import：`quiet.note` + 各子包自身依赖。

## 相关测试

`tests/host_deps_test.py`（宿主依赖探测）、`tests/data_root_test.py`（数据根隔离）、
`tests/power_mapping_test.py`（能力/电源映射）。

## 坑 / 注意事项

- **失败静默**：子包 import 失败只体现在 `load_all()` 返回的 `err: ...` 里（`__init__.py:10-14`），
  主流程照常跑。表现是「能力/工具不见了」而不是报错——排查先调 `health_all()`。
- `host/` 不在 `load_all` 的三个名字里（只加载 tasks/pdf/vision），需要宿主能力的代码要自己 import；
  这是「可选能力」的取舍，不是遗漏。
- 本目录只有门面、无业务实现：改能力要进子包；`capabilities/README.md` 是目录说明的唯一入口。
- 零第三方依赖约束：子包内新依赖必须可降级（缺依赖时 `health()` 返回未就绪而不是崩）。

## 维护提示

新增可选能力：建子包 + `health()` + 加进 `load_all()` 名单 + 在 `host_deps_test.py` 登记依赖探测；
改完跑 `python tests/run_quick.py`；能力相关的工具数量变化后跑 `scripts/gen_ai_docs.py --write`。
