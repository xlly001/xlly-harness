# R161 非 arch 三数据根与 SQLite 读连接 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只修改测试清理/连接生命周期与
> 文档；未改产品连接池、WAL、账本、渲染、API、UI 或依赖。未提交/push/tag。

## 1. RED：3/26

在 `audit_tmp_cleanup_test.py` 新增：

| case | 脚本 | 前缀 |
|---|---|---|
| `wal_checkpoint_data` | `wal_checkpoint_test.py` | `xllywal-` |
| `goal_ledger_cli_data` | `goal_ledger_cli_test.py` | `xlly_goal_cli_` |
| `render_shape_data` | `render_shape_robustness_test.py` | `xlly_render_shape_` |

修复前原 23 项全绿，新 3 项均 rc=0 但留下目录：

```text
3/26 项失败
R161_RED_EXIT=1
```

日志 `r161-nonarch3-red.log`，1696 B，SHA256：

```text
7FBA4A0E81C5925A69F610C69517CAB7C64FCA249F8322DBDAEDC78B8FE8CEFC
```

## 2. 中间态：goal/render 转绿，wal 仍 EACCES

三件套注册 `atexit + rmtree_report/close_quiet` 后：

```text
FAIL wal_checkpoint_data
     rc=0 leftovers=[...\xllywal-...]
     [tmpclean] rmtree 失败 ... errno=13 (EACCES)
ok goal_ledger_cli_data
ok render_shape_data

1/26 项失败
```

日志 `r161-nonarch3-green.log`，1542 B，SHA256：

```text
D04AD85BC432370A260E367A7606CCD64B5C28B7702C7303D04A9B83A0FDAFBE
```

文件级诊断确认 `unlink` 失败于 `events.db`。测试虽然调用过
`SC.close_all()`、`EDB.close()` 与 `UMS.close()`，但还分别用：

```python
with sqlite3.connect(p) as fresh:
    ...
```

重新打开 `probe.db`、`events.db`、`user_model.db` 做读取验证。
**SQLite 连接的上下文管理器只负责提交/回滚事务，不负责关闭连接**，
因此这些独立读连接不在上述任何关闭函数的视野内。

## 3. 修复与 GREEN

三处均改为：

```python
with closing(sqlite3.connect(path)) as fresh:
    ...
```

`contextlib.closing` 在退出时调用 `fresh.close()`；查询、断言和 WAL
检查内容没有变化。最终：

```text
ok wal_checkpoint_data
ok goal_ledger_cli_data
ok render_shape_data
审计探针临时目录清理：26/26 通过
R161_GREEN2_EXIT=0
```

日志 `r161-nonarch3-green2.log`，1271 B，SHA256：

```text
349DF0C464488532AF00032ED1A38BEE65705216DAF8B68507F27A3FB4EC35AB
```

`wal_checkpoint_test.py` 本体仍输出 **15/15 checks passed**。其单跑日志
SHA256 与 R157 相同，是因为输出文本未变；本批改动的是连接关闭方式，
不能用日志哈希相同推断文件未改。

以下相关套件均 EXIT=0：

- `wal_checkpoint_test.py`
- `goal_ledger_cli_test.py`
- `render_shape_robustness_test.py`
- `goal_ledger_chain_test.py`
- `tui_render_bind_test.py`
- `sqlite_conn_test.py`

`py_compile` 与 CRLF 感知 `git diff --check` 均 EXIT=0。

## 4. 完整 QUICK：577/577

```text
ok True
total 577
suites 577
unique 577
bad 0
timeout 120.0
console 577
nonzero []
sequence True
R161_QUICK_EXIT=0
```

日志 `r161-quick577.log`，189206 B，SHA256：

```text
167B70275F04556E5F8945EBF531FB29C9EF199A267A3740015774C5A13BF805
```

重点读数：

| 套件 | 耗时 | rc |
|---|---:|---:|
| `audit_tmp_cleanup_test.py` | 26.4s | 0 |
| `wal_checkpoint_test.py` | 0.4s | 0 |
| `goal_ledger_cli_test.py` | 2.0s | 0 |
| `render_shape_robustness_test.py` | 0.5s | 0 |
| `audit_cli_test.py` | 73.2s | 0 |
| `static_scan_guard_test.py` | 88.6s | 0 |
| `code_budget_test.py` | 6.0s | 0 |
| `layering_test.py` | 3.5s | 0 |

JSON `suites` 与行首控制台耗时行均为 577，名称顺序一致；未提高 120s 超时。

## 5. 进度与边界

- T823 累计核实修复 **23 个**模块数据根：6 个 goal/mode/lock、14 个 arch、
  以及本批 wal/goal_ledger_cli/render_shape。
- 清理回归现为 **26 case**：3 个审计/覆盖探针 + 23 个数据根。
- 其他非 arch 候选、共享 `_Env`、函数内局部目录、文件级日志与其他临时
  产物仍未逐族核实，不能宣称 T823 或全部临时目录已清零。
- 本批没有修改产品 SQLite 连接池或 checkpoint 行为；无新增 i18n key、
  依赖、配置、API 或平台分支。
- 未做 Linux/macOS/Termux 真机、安装包、FULL、干净提交树；未提交/push/tag。
