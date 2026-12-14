# `xlly_harness/boot` —— 启动层：bootstrap（选程序/选数据根）、daemon（看门狗）、health（启动自检）、resume/journal（续跑）

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

负责「进程怎么起来、数据放哪、崩了怎么续」：`bootstrap.py` 是第 1 层入口（决定跑 repl/fcli/wui/tui、
决定数据根），`daemon.py` 是常驻看门狗 + 通知栏，`health.py` 做启动自检/修复，`journal.py` 落盘
「正在跑的这轮」，`resume.py` 在服务重启后把中断任务续上。**不负责**界面渲染（在 `cli/`）、
模型调用（在 `llm/`）、HTTP 路由（在 `server/`）。

## 关键文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `daemon.py` | 545 | XLLY 守护进程：看门狗 + 通知栏常驻（`xlly-daemon` 入口） |
| `resume.py` | 352 | 重启自动接任务：服务启动时检查残留 journal 并续跑 |
| `health.py` | 341 | 启动自检 + 自主修复（目录/存储/密钥/依赖/工具/端口） |
| `journal.py` | 320 | 回合日志：把「正在跑的这一轮」落盘（原子写、过期/次数上限） |
| `bootstrap.py` | 275 | 第 1 层：`pick_program()` 选界面 + `ensure_env()` 定数据根/注入环境 |

## 入口与数据流

- 包入口：`pyproject.toml:25` `xlly-daemon = xlly_harness.boot.daemon:run`。
- 启动链：`bootstrap.ensure_env()` 设置 `XLLY_DATA`（便携树有 `data/` 或 `portable.flag` 时指向同盘，
  `bootstrap.py:150-155`）→ `pick_program()`（`bootstrap.py:185-211`；默认 `repl`，
  显式 `XLLY_UI=fcli|wui|tui` 才进 legacy/实验入口）→ `cli.repl/fcli/wui`。
- 续跑：`server/app.py` 启动时调 `resume.check_and_resume()`；`journal.begin/read_fresh` 供 agent 回合使用。
- 自检：`server/app.py:811-819` 的 `/v1/health/fix` 会调 `health.boot_health(auto_fix=True)`。

## 依赖方向（实测 import）

- 被谁 import：`agent/loop.py`、`safety/self_guard.py`、`server/app.py`、`server/routes_chat.py`、
  `storage/task_checkpoint.py`、`tools/resume_tools.py`。
- 本目录 import：`config`、`platforms`、`client`、`quiet`（都是单向依赖，不进 `cli/` 渲染层）。

## 相关测试

`tests/resume_journal_test.py`、`tests/resume_test.py`（续跑核心）、`tests/behavior_test.py`。

## 坑 / 注意事项

- **与根目录 `boot/` 是两层东西**：根 `boot/bootstrap.py:1-4` 是 U 盘主启动器（跨平台启动、首次向导）；
  本目录 `boot/bootstrap.py:1-8` 是包内第 1 层（选程序 + 数据根）。改启动逻辑先确认在哪一层。
- **数据根只在这里注入**：`config.py:91-95` 优先读 `XLLY_DATA`/`XLLY_ROOT`；不经过本层的入口
  （`entry\*.bat`、`xlly2.bat` 等）会按目录推断，推断错就会读空库（`config.py:101-155` 有告警）。
- `health.auto_fix` 会真改文件权限/目录，HTTP 可触发；排查「谁动了我的目录」先看它。
- `resume` 会自动发起新回合，可能产生模型费用；`journal` 残留文件不要直接删，先看 `resume.status()`。
- 本目录大量 `except Exception` 走 `quiet.note()`，**默认静默**（`quiet.py:37-39`）；要看到日志设
  `XLLY_DEBUG=1`，日志落在 `<数据根>/logs/swallowed.log`（`quiet.py:42-48`）。

## 维护提示

改启动/续跑后跑 `python tests/run_quick.py`（resume 两套在快组）；新增数据根相关逻辑时必须同时
兼容 `XLLY_DATA` 与旧 `XLLY_ROOT`；入口数量变化后跑 `python scripts/gen_ai_docs.py --write`。
