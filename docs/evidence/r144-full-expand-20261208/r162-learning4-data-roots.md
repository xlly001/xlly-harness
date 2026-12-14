# R162 learning / metering / resource 数据根 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。本批只修改四个测试文件的退出清理、
> `audit_tmp_cleanup_test.py` 的进程外 case 与文档；未改学习、计量、资源守卫
> 产品逻辑、API、UI、i18n 或依赖。未提交/push/tag。

## 1. RED：4/30

在 `audit_tmp_cleanup_test.py` 新增四个真实子进程 case：

| case | 脚本 | 前缀 |
|---|---|---|
| `learning_loop_data` | `learning_loop_test.py` | `xlly_learning_test_` |
| `learning_feedback_data` | `learning_feedback_test.py` | `xlly_learn2_test_` |
| `metering_data` | `metering_test.py` | `xlly_meter_test_` |
| `resource_leak_guard_data` | `resource_leak_guard_test.py` | `xlly_resguard_` |

修复前原 26 项均通过，新四项全部 `rc=0`，但在独立 `TMP/TEMP/TMPDIR`
沙箱中留下对应数据根：

```text
FAIL learning_loop_data ... rc=0 leftovers=[...\xlly_learning_test_...]
FAIL learning_feedback_data ... rc=0 leftovers=[...\xlly_learn2_test_...]
FAIL metering_data ... rc=0 leftovers=[...\xlly_meter_test_...]
FAIL resource_leak_guard_data ... rc=0 leftovers=[...\xlly_resguard_...]

4/30 项失败
```

日志 `r162-learning4-red.log`，2056 B，SHA256：

```text
DD4412258E13BA59B2F2818F371008D7B57D70ED41E85662A944CA695C57984D
```

## 2. 最小修复与 GREEN

四个脚本只新增 `atexit` 与统一清理：

```python
from _tmpclean import close_quiet, rmtree_report
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根
```

没有改变测试输入、断言、业务函数或数据根位置。首轮修复后未出现额外
EACCES，最终：

```text
ok   learning_loop_data 临时目录已删净
ok   learning_feedback_data 临时目录已删净
ok   metering_data 临时目录已删净
ok   resource_leak_guard_data 临时目录已删净

审计探针临时目录清理：30/30 通过
```

日志 `r162-learning4-green.log`，1464 B，SHA256：

```text
8F899094F956770B1857481AF488BB1FFC4BB693FC76EC24F6949D124556B88B
```

四套件本体及 `lesson_lifecycle`、`cost_digest`、`fd_leak_guard` 单独运行
均 EXIT=0；对应日志保留为 `r162-<suite>.log`。`py_compile` 与 CRLF 感知的
`git diff --check` 也均 EXIT=0。完整 QUICK 再次覆盖这些套件，见下节。

## 3. 完整 QUICK：577/577

在 `xlly-harness` 运行：

```powershell
python tests/run_quick.py --json *> docs/evidence/r144-full-expand-20261208/r162-quick577.log
```

进程退出标记为 `R162_QUICK_EXIT=0`。对最终日志重新解析 JSON `suites` 与
行首控制台耗时行，结果为：

```text
ok True
total 577
suites 577
unique 577
bad 0
console_rows 577
console_unique 577
sequence True
all_rc0 True
R162_QUICK_EXIT=0
```

日志 `r162-quick577.log`，188567 B，SHA256：

```text
E9A34CD45AE407783E2036C6A17326088691A10F1EBD3818330E68C95B27016D
```

重点读数：

| 套件 | 耗时 | rc |
|---|---:|---:|
| `audit_tmp_cleanup_test.py` | 34.1s | 0 |
| `learning_loop_test.py` | 0.5s | 0 |
| `learning_feedback_test.py` | 2.4s | 0 |
| `metering_test.py` | 1.6s | 0 |
| `resource_leak_guard_test.py` | 4.4s | 0 |
| `audit_cli_test.py` | 65.4s | 0 |
| `static_scan_guard_test.py` | 83.8s | 0 |
| `code_budget_test.py` | 5.6s | 0 |

控制台 577 行中有 4 行带 `，含 skip 标记`；解析器必须接受这一既有后缀。
JSON 是一个多行对象，不能按单行 JSON 解析。上述两点是本次临时统计脚本
前两次误报的原因，原始测试日志与进程退出码没有因此改变。未提高 120s
单套件超时。

## 4. 进度与边界

- T823 累计核实修复 **27 个**模块数据根：6 个 goal/mode/lock、14 个 arch、
  3 个 wal/goal_ledger_cli/render_shape，以及本批 4 个。
- 清理回归现为 **30 case**：3 个审计/覆盖探针 + 27 个数据根；另有 arch
  AST 覆盖棘轮，仅覆盖 14 个 arch 强制数据根。
- `lesson_lifecycle` 虽被全量 `tmp_gate` 报出新增 `xlly-lesson-lifecycle-*`，
  但源码正常路径已有 `shutil.rmtree(TMP)`；需先核实报告是否来自异常/提前
  退出路径或统计时点，不能与本批四个“完全未注册清理”的文件直接同判。
- 其他非 arch 前缀、函数内局部目录、文件级产物、共享 `_Env` 与异常路径
  仍未逐族核实，因此 **T823 与全部临时目录治理均未完成**。
- 无新增 i18n key、依赖、配置、API 或平台分支；未做 Linux/macOS/Termux
  真机、三平台安装包、FULL 或干净提交树验证。
