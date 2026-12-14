# R154 goal 数据根清理第二批 · 验证记录（2026-12-08）

> 接续 R153。当前 Windows 共享工作树，未提交 / push / tag。
> 只修改测试的退出清理，不改 goal 实现、账本格式、重置语义或时间线逻辑。

## 1. RED：三个 goal 套件成功退出后仍留下数据根

将下列套件加入 `audit_tmp_cleanup_test.py`：

- `goal_budget_ledger_test.py` → `xlly_goal_ledger_*`
- `goal_reset_test.py` → `xlly_reset_*`
- `goal_timeline_test.py` → `xlly_tl_*`

修复前真实运行：

```text
ok   ssa / badpy / cov
ok   goal_state_data / mode_api_data / engine_lock_data
FAIL goal_budget_ledger_data
     rc=0 leftovers=[...\xlly_goal_ledger_9bdhiun2]
FAIL goal_reset_data
     rc=0 leftovers=[...\xlly_reset_kaeepmdo]
FAIL goal_timeline_data
     rc=0 leftovers=[...\xlly_tl__3ovavp6]

3/9 项失败
R154_RED_EXIT=1
```

日志 `r154-goal-family-red.log`，SHA256：

```text
3B1186D90F9822071DAFF5D448467FC87AD32727A6BFA229178CC0DB6023C44E
```

## 2. GREEN：9/9 且套件本体全绿

三个文件均在 `XLLY_DATA=mkdtemp(...)` 后注册：

```python
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)
```

最终回归：

```text
ok   ssa / badpy / cov
ok   goal_state_data / mode_api_data / engine_lock_data
ok   goal_budget_ledger_data / goal_reset_data / goal_timeline_data

审计探针临时目录清理：9/9 通过
CLEANUP_9_EXIT=0
```

日志 `r154-goal-family-green.log`，SHA256：

```text
76DF2959D2E40E8EB92F4E6BE48012D9E66C34C79EA4B983EEFB3E8575A725D3
```

套件本体：

| 套件 | EXIT | 日志 SHA256 |
|---|---:|---|
| `goal_budget_ledger_test.py` | 0 | `759B106E47C496A949B334255F75E3E4B4405444CED0D7717531B1BEACABA2BE` |
| `goal_reset_test.py` | 0 | `E5ECAF84AD5F853545F06FADE80D517EF74A22D43DB006277E113E108C1C7E42` |
| `goal_timeline_test.py` | 0 | `E9CDF8219F97AB5D44733B4E03BFAE57ED0CCDF85ECE3984E0F5832D1C4D13EC` |

`py_compile` 与 `git diff --check` 均 EXIT=0。QUICK 仍是 577 个文件，
因为只是扩展既有 `audit_tmp_cleanup_test.py` 的 case，没有新增套件。

## 3. 进度与边界

- R153/R154 累计用进程外 RED/GREEN 证实并修复 **6 个**测试数据根：
  `goal_state`、`mode_api`、`engine_lock`、`goal_budget_ledger`、
  `goal_reset`、`goal_timeline`。
- T823 的家族棘轮仍未完成；其余 AST 候选不能直接视为泄漏。
- 清理对象是测试每次新建的临时 `XLLY_DATA`，不是历史 goal 账本、runlog、
  证据包或用户真实数据。
- 本批后未重跑完整 QUICK；R152 的 577/577 是 R153/R154 之前的基线。
- 未做 Linux/macOS/Termux 真机或安装包验证；无运行时/界面/协议/配置/依赖/
  i18n 变更。
