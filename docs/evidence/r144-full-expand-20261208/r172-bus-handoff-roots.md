# R172 事件总线/长记忆/handoff/run_single 数据根 · 验证记录（2026-12-12）

> 当前 Windows 共享工作树，非锁定提交树。只修改四个测试脚本、
> `tests/_tmpclean.py` 与进程外清理回归；未改事件总线、长记忆、agents_lang、
> run_single_test 或服务端产品代码。未提交/push/tag。

## 1. 预检与正式 RED：4/58

未登记预检中，`test_event_bus`（19 项）、`longterm_memory`、
`agents_lang_handoff`、`run_single_test` 均 rc=0 后留下模块根。
`event_bus_test` 的 20 项真实通过，原有 `tearDownModule` 删净
`xlly-eventbus-contract-*`，因此只登记有效性核对，不计修复。

正式把五项写入 `CASES` 后直接运行脚本型
`python tests/audit_tmp_cleanup_test.py`：

```text
FAIL test_event_bus_data ... rc=0 leftovers=[...xlly-eventbus-...]
FAIL longterm_memory_data ... rc=0 leftovers=[...xlly-ltmem-...]
FAIL agents_lang_handoff_data_and_dev ... leftovers=[...xlly-lang-handoff-...]
FAIL run_single_test_data_and_projects ... leftovers=[...xlly-rsingle-...]
4/58 项失败
R172_RED_EXIT=1
```

日志 `r172-data-roots-red.log`，5191 B，SHA256：

```text
934A1A5248C37E76163811C8439D45C23F0FBB7F2D55F459E17D4DBB9992ED62
```

预检日志：

- `r172-preprobe.log`，2312 B，SHA256
  `CE13FE01C51CECF61C042D92B4F893D861F8BAA8E78C5FA9B2778841BAABDAB3`；
- `r172-event-contract-preprobe.log`，752 B，SHA256
  `30C19A19E9E16799BBA02FE0B064CFAA7B7CA4A5C1769EE58897B42B10384F66`。

## 2. 最小清理与首轮 57/58

四个文件新增 `atexit + rmtree_report/close_quiet`。此外：

- handoff 的 `xlly-lang-handoff-dev-*` 根在 `main()` 创建后立即注册；
- run_single_test 的 `rsingle-p-*` / `rsingle-r-*` / `rsingle-u-*` /
  `rsingle-s-*` 局部项目目录逐一注册；某前缀因 pytest 不可用而未创建时，
  `rmtree_report` 对不存在路径安全跳过；
- `event_bus_test.py` 本身未修改。

首轮结果 **57/58**，只剩 handoff 模块根 EACCES：

```text
[tmpclean] rmtree 失败 ... xlly-lang-handoff-... errno=13 (EACCES)
1/58 项失败
```

日志 `r172-data-roots-green.log`，3377 B，SHA256：

```text
A6E283597867B16AD43DB8FB66D91BB71FB36B0A9F2F196DB19C9E7C67A962C7
```

## 3. history.db 独立连接与 LIFO 诊断

保留沙箱后，handoff 根中残留 `history.db`、`lessons.json`、
`secrets.toml`；`history.db` 可追加打开，不是只读位。
`storage/history_db.py` 使用独立 `_CONN/_CONN_PATH`，不在通用
`sqlite_conn` 池，也没有公开 `close()`。

第一次因果探针在 runpy **之前**注册关闭回调；它早于测试模块导入时注册的
`rmtree_report`，按 atexit LIFO 会**晚于删根**执行。独立 trace 文件显示
`HISTORY_CLOSED` 确实是在删根失败之后才写入，因此这次失败没有被误判为
“history 无关”。

第二次在 `try/finally` 中、runpy 返回后注册关闭回调，使其在 LIFO 顺序中
先于早先的删根回调执行；同一套件、同一前缀立即 `leftovers=[]`、rc=0，
证实“history 连接先关闭”是充分条件。

随后 `close_quiet()` 在锁内取出并清空 `history_db._CONN/_CONN_PATH`，
再关闭连接；异常仍只报告、不在 atexit 抛出。最终：

```text
审计探针临时目录清理：58/58 通过
R172_GREEN2_EXIT=0
```

日志 `r172-data-roots-green2.log`，2886 B，SHA256：

```text
ADBF15DFED7BA4F2D631D5FBF44036C089A5BFE35B9BD9C0029BB94CBE443751
```

## 4. 相关回归与格式

以下 13 个套件单独执行均 EXIT=0，日志为 `r172-<suite>.py.log`：

- 本批：`test_event_bus`、`event_bus_test`、`longterm_memory`、
  `agents_lang_handoff`、`run_single_test`；
- 历史/脱敏/P0/存储：`redaction`、`p0_regression`、
  `storage_consistency`、`cli_history`；
- 共享连接清理相关：`wal_checkpoint`、`sqlite_conn`、
  `event_bus_backpressure`、`arch_cli`。

六个改动/相关 Python 文件 `py_compile` EXIT=0；CRLF 感知
`git diff --check` EXIT=0。

## 5. 记账口径（按实际 CASES 清单）

`CASES` 共 **58 case**：

- 3 个审计/覆盖探针（ssa/badpy/cov）；
- **52 个模块根 case**：49 个本系列修复 + 3 个已有 teardown 经实测有效
  （event_journal、checkpoint_store、event_bus_contract）；
- 1 个 lesson 特殊仓库内根；
- 1 个 cost_digest 局部目录 case（一次检查两个 `digest-*` 前缀）；
- 1 个 git_diff_route 局部目录 case。

五个 Git CLI 模块根及其局部工作树、handoff dev 根、run_single 局部项目
分别合并在对应 case 的前缀元组中，不另计 case。故 R172 后累计修复模块根
**49 个**、已覆盖模块根 **52 个**，不是把合并前缀数误当 case 数。

## 6. 后续债务与边界

- `server/app.py::_shutdown` 已关闭通用 `sqlite_conn`、events.db 与
  user_model，但**没有关闭 history_db**。本批只在测试 `close_quiet()`
  中处理其私有全局连接，未宣称修复生产关停的 WAL checkpoint/句柄释放；
  后续应先补生产生命周期回归，再决定公开 `history_db.close()` 并接入关停。
- `cot/store.py` 也有独立 `_c`，本批没有证据表明 handoff 使用它，未一并修改。
- superagent 的 `xlly-superagent-*` 模块根、`xlly-sr-*` 局部目录与
  `xlly_superagent_<pid>.txt` 仍未覆盖；atomic_/zone_ 等局部目录另批。
- 未验证强杀、main 外异常、其他平台或所有句柄竞争；无产品 API/UI/i18n/
  依赖变化，未做三平台真机/安装包、FULL、干净树。

## 7. 完整 QUICK：576/577，清理套件超时

R172 完整 QUICK **未全绿**：`ok=false / total=577 / bad=1`，唯一非零项是
`audit_tmp_cleanup_test.py` **>120s、rc=124**；其余 576 项 rc=0。
超时项被-kill 后没有普通耗时行，因此控制台 576 行，不是少跑一个套件。
日志 `r172-quick577.log`，183117 B，SHA256：

```text
5ED25A978A617742A36D4065EBD1F25E13F6BBD5BA60750349837B7E79DD6FD2
```

该套件随后用 `python -u` 单独复测，**58/58、107.71s、rc=0**，日志
`r172-cleanup-timed-rerun.log`。这证明断言可通过，但 120s 预算只有约
12s 余量，QUICK 负载下已实际超时。逐 case 剖析见
`r172-cleanup-profile.log`；性能治理与最终重跑完成前，AC212.4 不勾选。
`test_superagent_runtime` 10.1s、handoff 13.8s、longterm 2.8s、
test_event_bus 0.4s、run_single 0.6s（含 skip 标记）均 rc=0。

### 7.1 性能剖析

逐 case 真实子进程剖析（`r172-cleanup-profile.log`，4364 B，SHA256
`47097FFB8BAD90CFFBCBB57E6B9D2D0E46B14F1A1C64D6000559ACCEB6D139D8`）
得到串行合计约 **100.00s**；最大项：

```text
12.33s agents_lang_handoff_data_and_dev
 9.75s arch_cli_data
 6.38s json_read_guard_data
 5.24s env_parse_guard_data
 5.00s atomic_write_guard_data
 4.89s git_log_data_and_repos
 4.48s resource_leak_guard_data
 4.19s cost_digest_dirs
```

这不是某一个 case 挂死，而是 58 个独立 Python 进程及其导入/磁盘成本累积。
没有提高 `PER_SUITE_TIMEOUT`，也没有删除或静态化任何 case。

### 7.2 有界并行调度与负例

`audit_tmp_cleanup_test.py` 现以 `ThreadPoolExecutor(max_workers=4)` 并发
普通 case；以下 5 类保持串行：

- `agents_lang_handoff_data_and_dev`：固定 18801–18804 假设备端口；
- `lesson_lifecycle_data`：重定向 `_testpath.ROOT` 到沙箱 fake-root；
- `ssa` / `badpy` / `cov`：全仓静态扫描或覆盖率门禁。

每个 case 仍有独立沙箱、真实子进程、240s 单次驱动超时与相同残留检查；
结果按 `CASES` 原顺序汇总输出。三次完整运行：

| 日志 | 耗时 | 结果 |
|---|---:|---|
| `r172-cleanup-parallel1.log` | 40.51s | 58/58 rc=0 |
| `r172-cleanup-parallel2.log` | 41.50s | 58/58 rc=0 |
| `r172-cleanup-parallel3.log` | 37.92s | 58/58 rc=0 |

三份日志均 2886 B、SHA256
`ADBF15DFED7BA4F2D631D5FBF44036C089A5BFE35B9BD9C0029BB94CBE443751`。
另用内存注入让 `token_meta_data` 返回失败：主流程 rc=1、失败与详情可见、
58 行结果顺序与 `CASES` 完全一致；arch 棘轮的额外输出行单独排除。
py_compile 与 diff-check 均 0。

### 7.3 最终 QUICK：577/577

治理后完整 QUICK **577/577 rc=0**：`ok=true / total=577 / unique=577 /
bad=0`，控制台 577 行与 JSON 顺序一致。日志 `r172-quick577-retry1.log`，
182696 B，SHA256：

```text
48E2CA0BB69C12152FE072D5D72B81F5EF72B111EC91CF8D8EC0151538B50A8C
```

重点耗时：清理回归 **57.4s**（rc=0）、superagent 9.4s、handoff 14.4s、
longterm 3.0s、test_event_bus 0.3s、run_single 0.5s（含 skip 标记）、
static 122.1s（其 150s 专属预算内）、audit_cli 80.0s。首跑超时红点与
治理过程均保留，不被这次绿覆盖。
