# R158 arch 第四批与 episodic 通用连接清理 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，不是隔离提交树。只改测试退出清理与文档；
> 未改产品运行时、记忆 schema、架构逻辑或 API。未提交 / push / tag。

## 1. RED：4/17

`audit_tmp_cleanup_test.py` 从 R157 的 13 case 扩至 17 case：

- `arch_frugal_data` → `xlly_arch_frugal_`
- `arch_plan_execute_data` → `xlly_arch_pe_`
- `arch_reflexion_data` → `xlly_arch_refl_`
- `arch_union_data` → `xlly_arch_union_`

修复前原 13 项全绿，新 4 项均 rc=0 但有 leftovers：

```text
4/17 项失败
R158_RED_EXIT=1
```

日志 `r158-arch4-red.log`，1367 B，SHA256：

```text
C9B908D531D952E04AF1476A99635D0BE19AF8690A9634E69DE3F6D2E71C61D9
```

## 2. 中间态：16/17，reflexion 留下 episodic.db

四套件注册 `rmtree_report + close_quiet` 后，frugal、plan_execute、union
通过，只有 reflexion 报 EACCES：

```text
FAIL arch_reflexion_data
rc=0 leftovers=[...\xlly_arch_refl_...]
[tmpclean] rmtree 失败 ... errno=13 (EACCES)
```

日志 `r158-arch4-green.log`，1070 B，SHA256：

```text
A1200221B35F6917B0B53A6A71AE5707ED0CC11E6B62D1FCFC47B7FE18CFA401
```

文件级诊断进一步确认：

```text
DIAG_ERROR unlink '...\xlly_arch_refl_...\episodic.db'
PermissionError(13, '另一个程序正在使用此文件，进程无法访问。')
REMAIN xlly_arch_refl_...\episodic.db
```

`episodic.py` 使用 `storage.sqlite_conn.get()`，连接在通用 `_CONNS` 表中按
路径复用，不属于 R157 的 `user_model.store`。因此没有改情节记忆业务，而是在
`tests/_tmpclean.close_quiet()` 末尾追加 `sqlite_conn.close_all()`。
该函数只由 atexit 的测试清理调用，不改变测试运行期间的连接复用、WAL 或提交。

## 3. GREEN：17/17

```text
ok   原 13 case
ok   arch_frugal_data / arch_plan_execute_data
ok   arch_reflexion_data / arch_union_data

审计探针临时目录清理：17/17 通过
R158_GREEN2_EXIT=0
```

日志 `r158-arch4-green2.log`，785 B，SHA256：

```text
A751E5DEC0FC9E04BAA0A2C012B7447CE50F0A3C99A3DF26059AEF3436504F51
```

相关套件本体全部 EXIT=0：

| 套件 | 结果 |
|---|---:|
| `arch_frugal_test.py` | 0 |
| `arch_plan_execute_test.py` | 0 |
| `arch_reflexion_test.py` | 0 |
| `arch_union_test.py` | 0 |
| `longterm_memory_test.py` | 0 |
| `sqlite_conn_test.py` | 0 |
| `wal_checkpoint_test.py` | 0 |
| `memory_schema_test.py` | 0 |
| `code_budget_test.py` | 0 |

`py_compile` 与 `git -c core.whitespace=cr-at-eol diff --check` 均 EXIT=0。
曾尝试寻找 `episodic_memory_test.py`，该文件不存在并明确记为 SKIP_MISSING，
没有把它计入验证通过；实际补跑的是 `longterm_memory_test.py`。

## 4. 完整 QUICK：577/577

```text
ok True
total 577
suites_len 577
unique_suite_names 577
bad 0
timeout 120.0
console_timing_lines 577
nonzero []
console_name_sequence_matches_json True
R158_QUICK_EXIT=0
```

日志 `r158-quick577.log`，190446 B，SHA256：

```text
D7BC1B38043FC4FB4A08A4491DBB614DFEB8EC17C88AC10D5DD783FBEDB60D16
```

重点读数：

| 套件 | 耗时 | rc |
|---|---:|---:|
| `audit_tmp_cleanup_test.py` | 18.5s | 0 |
| `arch_frugal_test.py` | 0.5s | 0 |
| `arch_plan_execute_test.py` | 0.2s | 0 |
| `arch_reflexion_test.py` | 0.5s | 0 |
| `arch_union_test.py` | 0.2s | 0 |
| `longterm_memory_test.py` | 3.2s | 0 |
| `sqlite_conn_test.py` | 0.2s | 0 |
| `wal_checkpoint_test.py` | 0.4s | 0 |
| `audit_cli_test.py` | 54.4s | 0 |
| `static_scan_guard_test.py` | 71.0s | 0 |

解析沿用 R157 修正后的口径：JSON 字段是 `suites`，控制台统计只匹配行首
`<suite>.py 耗时 ...（退出码 N）`，避免把 JSON `note` 再匹配一遍造成 2 倍计数。

## 5. 编号过程、进度与边界

- 本批先预留 T833–T835，随后又执行了一次预留得到 T836–T838。未删除任何
  claim；六个号分别对应 RED、四套件修复、episodic 连接、相关验证、QUICK、
  文档同步。两段 claim 在任务全部写入后转 landed。
- T823 累计核实修复 **14 个**模块数据根，家族棘轮仍未完成。
- 剩余 `arch_port*`、`arch_probe`、`arch_xlly`、`arch_catalog`、`arch_fleet`
  与 `wal_checkpoint_test` 自身 `xllywal-*` 仍需逐族验证。
- `superagent_tui` 的 `xlly_superagent_<pid>.txt` 等其他临时产物仍由
  `tmp_gate` 报告；它们属于已登记的产品行为/其他家族，不在本批清理范围。
- 无 API、UI、i18n、依赖、配置或平台分支变化；共享 Python 测试代码覆盖四端，
  但未做 Linux/macOS/Termux 真机、安装包或干净环境冒烟。
- 未跑 FULL 真实模型组或干净提交树，未提交 / push / tag。
