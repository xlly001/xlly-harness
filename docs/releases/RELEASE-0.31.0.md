# XLLY 0.31.0 —— 回归可信、前缀可归因

> 这一版不加新功能，只做两件"要长期开发就必须有"的事：
> **① 回归不再丢套件**（132 个测试文件全部有归属）；**② 缓存前缀有仪器可归因**。
> 逐轮工程记录见 `HANDOFF.md` §87（本轮）与 §85–§86（目标模式，同期完成）。

## 一、回归卫生

| 项 | 之前 | 现在 |
|---|---|---|
| `tests/*_test.py` 总数 | 132 | 132 |
| 在册套件 | 108 | **131**（+21 收编、+2 进 `--full`） |
| 从未跑过的套件 | **27** | **1**（`sentinel_live_test.py`，真调模型，故意手动） |
| 套件清单份数 | 2（`run_quick.py` 与 `run_tests.sh` 各 110 行，人肉同步） | **1**（`.sh` 委托 `run_quick.py`） |
| 已知真缺陷 | `render_width_test` 一直是红的（没人看见） | 已修：`bigtext.py` 不再自己算宽度 |

**收编的 21 个**（实测通过且 <10s）：`syntax / highlight / wrap / table_kv /
table_align / think_box / render_bug / render_refactor / render_width / data_root /
events_db / sqlite_conn / routes_smoke / session_count_cache / rag_conn /
upload_surface / wal_checkpoint / logger_handle / models_catalog_once /
power_mapping / event_bus_backpressure`。

**进 `--full` 的 2 个**：`reconnect(48.7s)` / `resume(61.2s)` —— 全是真实 sleep 等超时，
放进快组会把 20 秒的入口变成两分钟。

**归档的退役件**：`agent_goal_mode/` 整包（11 文件 + 3 个 pytest 用例 + 示例）已按该包
README 的既定处置挪到 `archive/retired-goal-engine-20261013/`，`build_win_package.py`
不再把它打进发行包。

## 二、缓存前缀归因（新仪器）

`/doctor` 的「缓存复用」以前只会说"命中率低"，说不出**哪一块**在变。现在：

- `llm/client.py` 每次真实调用把 **system 文本 / 工具 schema / 工具名集合** 各算一个
  10 位哈希（只存哈希、不存正文），随用量写进 `token_stats.json` 的 `recent_meta`
  （与 `recent` 尾部对齐、同样 200 条上限）；
- `scripts/xlly_prefix_diff.py` 比对相邻调用，直接报"哪一块变了多少次"，
  并区分**冷启动**（没有前序可复用，属正常）与**前缀被改**（真问题）。

实测（2 次真实调用）：`sfp/tfp/tnf/n` 两次完全相同 → 同会话内前缀稳定；
第 1 次 0 命中（冷启动）、第 2 次 9,088/9,322 = **97.5%** 命中。

> 口径：本版只是把**仪器**装上。89.8% 那条全局指标要等真实使用累积 ≥30 次后
> 才能归因（`health` 的门槛是 95%）。不达标就如实报，不调门槛。

## 三、验证

| 项 | 结果 |
|---|---|
| 全量回归 | **131 套全跑**，129 绿 / 2 红（`health_cross_device_test`、`quickstart_plan_test`，本机没 adb，环境项） |
| `--strict --list` | rc=0（单一清单，无漂移） |
| 真实数据隔离 | 回归跑完 `data/` 关键文件 mtime 不变（§84 的沙箱根） |
| 版本 | `0.31.0` 三处同步（`pyproject` / `__init__` / `_BAK_TAG`） |

## 四、已知限制

- Termux 侧 `run_tests.sh` 已改成委托 `run_quick.py`，但**本机无设备，未实跑**；
- `--full` 里的两个慢套件没有并入本轮全量验证；
- 缓存归因需要真实调用样本，本版不承诺命中率达标。