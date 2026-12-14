# `xlly_harness/scheduler` —— 定时任务：中文 NL 解析 → 存储 → 后台 tick → 跑一次 agent 回合

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

让用户说「每天早上 8 点提醒我…」变成一条定时任务，并在到点时独立跑一个 agent 回合。
**边界**：本目录只负责「何时跑」；跑什么由 `_run_task_once` 组 prompt + 调 `llm/tools`；
通知走 `activity`/`termux-notification`。

## 关键文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `nlp.py` | 205 | 中文自然语言 → 时间表达式（`parse_when`） |
| `runner.py` | 191 | tick 循环/单次执行/通知；`start_thread()`(服务内) 与 `run_foreground()`(独立) |
| `store.py` | 176 | 任务存储 `<数据根>/schedules.json`：进程锁 + fcntl 文件锁 + 原子写 |
| `expr.py` | 62 | 时间表达式：`next_run` / `is_once` |

## 入口与数据流

- 独立进程：`pyproject.toml:20` `xlly-sched = xlly_harness.scheduler.runner:run_foreground`。
- 服务内：`server/app.py` 加载时 `start_thread()`（另有 `server/routes_admin.py`、`tools/schedule_tools.py` 管理任务）。
- 每次 tick：`store.list_all()` → `expr.next_run` → 到期则 `_run_task_once`（组 prompt + 调 agent）→
  写 `activity` 事件 + `store.update_last`（one-shot 自动停用）。

## 依赖方向（实测 import）

- 被谁 import：`server/app.py`、`server/routes_admin.py`、`tools/schedule_tools.py`、`health.py`。
- 本目录 import：`config`、`logger`、`ui`、`quiet`；执行期延迟 import `tools.registry`/`llm.client`。

## 相关测试

无同名专用套件（实测 `tests/*schedule*` 为空）；行为由 `tests/smoke_test.py`、`tests/mode_runtime_test.py`
间接覆盖。改 `expr.py` 时建议补 `next_run` 边界用例（月末/闰年/首次）。

## 坑 / 注意事项

- **首次 `every Nm/Nh` 必须以 `created` 为基准**，否则 `next_run = now + N` 永远不触发——真实 bug 记录在
  `runner.py:104-112`（线上 every 6h 任务两天没跑）。
- 成败判定不要用前缀猜：`runner.py:128-142` 已改用 `registry.result_ok()`；项目里 160+ 个**成功**结果以
  `[!!]` 开头，用前缀会把成功标成失败。
- 时区用本机 `datetime.now()`（无跨时区处理）；手机休眠可能错过 tick，醒来只补一次。
- 任务存储有进程内锁 + 跨进程 `fcntl.flock`（Windows 上自动降级，见 `store.py:1-14`）——多实例同数据根
  仍有竞态，别开两个调度器。
- 前台不显示执行过程（`runner.py:116-119`），用户只看通知栏；排查先看 `activity` 与 `logger`。

## 维护提示

改存储格式要兼容旧 `schedules.json`（`store._load` 有 `.corrupt-*` 留档）；新增时间语法要同时改
`nlp.py` 与 `expr.py` 并补测试；调度器默认全局开关 `store.global_enabled()` 关时全部不跑——先查它。
