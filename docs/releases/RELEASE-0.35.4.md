# XLLY 0.35.4 发布说明

> 2026-10-22 · 目标模式回归服务端引擎（修复假实现）

## 问题

0.35.0 之后，TUI 的目标模式被改成**客户端自驱循环**：

```
/goal 目标 → 发普通回合（前缀）→ 轮末 TUI 自动发「继续」→ 最后一条 assistant
文本里出现「目标达成」等关键词就停
```

这是假实现，与 `docs/GOAL-MODE-CONTRACT.md` 完全不符：

- 没有调用 `/v1/mode/goal`，服务端 `goal_mode.engine` 根本没跑；
- 没有状态机（IN_PROGRESS → VERIFYING → COMPLETED/PAUSED/FAILED）、没有引擎锁；
- 完成靠**关键词**而不是 `goal_done` 工具 + 盘上证据校验；
- 没有预算/token/步数熔断、没有驳回、没有账本/timeline/verify/anchor/export；
- `/goal status` 与界面进度不是引擎事实；Esc 只停 TUI 循环，服务端不知道；
- 每轮重复注入「继续」提示导致行为漂移、越跑越傻。

## 修复

- **删除** `_goal_loop_start/_goal_loop_tick/_goal_loop_stop` 及 `_goal_loop` 状态；
- 模式提交时 `agent_mode == "goal"` → `_goal_start(text)` → `POST /v1/mode/goal`；
- **Esc** → `_goal_interrupt()` → `/v1/mode/stop`（合作式停止），再中断当前回合；
- TUI 只做投影：`_poll_goal` 轮询 `/v1/mode/status`（轮次/步数/token/暂停原因）、
  `_poll_goal_job` 拉 `/v1/mode/job`（进度事件 / ask_user）、`_goal_history_sync`
  增量回填引擎每轮落库的回合产出；
- `/goal status|stop|resume|ledger|timeline|verify|export` 全部转发引擎；
- plan/team 保持"普通回合 + 前缀"的显示形态（未改动）。

## 测试

- `tui_app_test`：goal 提交断言 `/v1/mode/goal`、不再发普通回合、无 `_goal_loop`、
  用户目标原文回显、轮询更新轮次、Esc 调 `/v1/mode/stop`；
- `tui_mode_display_test`：重写为引擎语义（进度轮询/结束状态/Esc 停止）；
- TUI 套件 19/19 通过；`goal_web_e2e_test`（真服务端 + 假厂商六场景）通过；
  真 ConPTY 冒烟通过。