# `xlly_harness/memory/user_model` —— 用户画像/偏好/纠正的增量学习与注入

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：从对话与工具使用中**增量学习用户**（偏好/纠正/常用工具），并在下一轮把画像注入上下文。
边界：只做用户侧建模，不碰 agent 策略；持久化走本目录 `store.py`，数据落数据根。

## 关键文件（7 个模块，全部）

| 文件 | 行数 | 作用 |
|---|---|---|
| `store.py` | 231 | 偏好/纠正的持久化与查询（`pref_list`/`corr_list`/`stats`） |
| `inject.py` | 101 | `build()` 生成注入块、`inject_into(history, text)` |
| `__init__.py` | 97 | 门面：`learn_user`/`learn_assistant`/`build_context`/`note_tool`/`_patch`/`auto_patch` |
| `profile.py` | 77 | 画像汇总视图（供界面展示） |
| `infer.py` | 69 | 偏好推断 |
| `feedback.py` | 68 | `on_user_message`/`on_assistant_message`/`on_tool` 反馈回收 |
| `context.py` | 64 | 近期上下文快照（供注入） |

## 入口与数据流

- 主循环接线：`agent/loop.py:1772-1774`（`from ..memory import user_model; user_model.auto_patch()`），另有 `loop.py:1451`。
- 门面调用：`memory/__init__` 侧经 `from .user_model import ...`；`tools/memory_tools.py` 经 `memory.user_model` 暴露查询。
- 学习流：用户/助手消息 → `feedback.on_*` → `infer`/`store` → `profile`/`context` → `inject.build` → 下一轮上下文。
- 展示：`server` 用户模型视图路由（实测 in：`server` 2）。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`quiet` 5、`agent` 1（延迟/属性引用）、`config` 1 —— 很薄，几乎只向上被 `memory` 与 `agent/loop` 使用。
- 入：`server` 2；另 `memory/` 包内部模块直接用本目录（同包相对 import 未计入跨子包统计）。

## 相关测试（tests/）

- 无本目录专属测试：直接引用只有 `tests/data_root_test.py`、`tests/startup_bench_test.py`（间接）。
- 反馈/学习链路由 `tests/learning_feedback_test.py` 覆盖 memory 侧；改本目录**必须手工验证**（见坑）。

## 坑 / 注意事项（带 file:line）

- **`_patch()` 是 monkey-patch，失败只 `_qnote`（默认静默）**：`memory/user_model/__init__.py:41-46` + `agent/loop.py:1773` → 画像不更新时用户只会觉得"它不记得我"，没有任何报错。
- `feedback.on_tool` 曾零调用导致 `_state["tools_this_turn"]` 恒空、`recent_tools` 永远是 `'[]'`（`__init__.py:17-25` 有完整事故记录）——新增钩子必须确认有调用方。
- 本目录无专属测试（见上），是全包少数"无回归网"的目录之一；改动风险靠人工。
- 注入内容会进模型上下文：注意 token 上限（`inject.build` 有上限参数）与隐私边界（不要把 secrets/密钥写进画像或日志）。
- 数据根规则同 `storage`：`config.ROOT_DIR`，别写死路径。

## 维护提示

- 新增画像字段：`store.py` 做向后兼容迁移 + `profile.py` 展示 + `inject.py` 注入三处同步。
- 改学习逻辑：手工跑一次"对话→画像更新→下一轮注入"链路，并补一个 `user_model_test.py`（当前缺失，是明确的技术债）。
- 任何 patch/写入失败都不能静默：至少 `logger`/`quiet` 留痕并在健康检查里可见。
