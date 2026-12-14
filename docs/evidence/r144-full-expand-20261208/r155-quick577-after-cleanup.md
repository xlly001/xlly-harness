# R155 R153/R154 后完整 QUICK 复验（2026-12-08）

> 当前 Windows 共享工作树，系统 Python 3.12.10。不是隔离提交树。

## 命令与结果

```powershell
python tests/run_quick.py --json
```

日志：`r155-quick577.log`，SHA256：

```text
9370905D550758C7DBC88D8064A2773DC377C3E1E4724CC511C36C606AC09225
```

从首个 `{\n  "ok": true` 起用 `JSONDecoder.raw_decode` 解析：

```text
ok True
total 577
rows 577
bad 0
timeout 120.0
############ 全部测试通过 ############
R155_QUICK_EXIT=0
```

## 重点套件

| 套件 | 耗时 | rc |
|---|---:|---:|
| `audit_tmp_cleanup_test.py` | 6.2s | 0 |
| `goal_state_test.py` | 0.3s | 0 |
| `mode_api_test.py` | 0.8s | 0 |
| `engine_lock_test.py` | 0.7s | 0 |
| `goal_budget_ledger_test.py` | 3.2s | 0 |
| `goal_reset_test.py` | 0.8s | 0 |
| `goal_timeline_test.py` | 0.2s | 0 |
| `audit_cli_test.py` | 69.7s | 0 |
| `static_scan_guard_test.py` | 73.1s | 0 |
| `tool_scheduler_test.py` | 2.0s | 0 |

聚合 `tmp_gate` 对六个已修套件均未再报告对应的新增数据根目录；其他套件的
新增/重建项仍有输出，不能据此宣称所有临时目录已经清零。T823 继续按家族核实。

## 边界

- 这是 R153/R154 测试清理改动后的完整 QUICK，不是 FULL 真实模型组。
- 未在 Linux/macOS/Termux 真机运行，未重建三平台安装包。
- 未执行 Git commit / push / tag，未改写历史或删除版本节点。
