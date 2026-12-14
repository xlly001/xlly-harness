# R171 五个小型脚本数据根 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非锁定提交树。只修改五个测试脚本的退出清理、
> `tests/_tmpclean.py` 与进程外清理回归；未改 token 记账、上下文打包、
> selfdrive 读取、adb 发现或事件总线产品代码。未提交/push/tag。

## 1. 未登记预检：5/5 rc=0 后残留

先用 `audit_tmp_cleanup_test.run_case()` 对五个候选做独立 TMP、真实
`runpy.run_path(..., run_name="__main__")` 预检，尚未修改 `CASES`：

| case | 套件 | prefix |
|---|---|---|
| `token_meta_data` | `token_meta_test.py` | `xlly_tokmeta_` |
| `context_pack_data` | `context_pack_test.py` | `xlly-cpk-` |
| `goal_selfdrive_helpers_data` | `goal_selfdrive_helpers_test.py` | `xlly_helpers_` |
| `adb_discovery_data` | `adb_discovery_test.py` | `xlly_adbguard_` |
| `event_bus_backpressure_data` | `event_bus_backpressure_test.py` | `xllybus-` |

五项均 `rc=0` 且 leftovers 非空。预检日志 `r171-preprobe.log`，1782 B，
SHA256 `9058117A9B14EBBC6FCE601805AC3F97C7815F2555EBDC4878CFBE249BD3CF7F`。

## 2. 正式 RED：5/53

把五项登记进 `CASES` 后直接运行脚本型
`python tests/audit_tmp_cleanup_test.py`。原 48 项通过，新五项失败：

```text
FAIL token_meta_data ... rc=0 leftovers=[...xlly_tokmeta_...]
FAIL context_pack_data ... rc=0 leftovers=[...xlly-cpk-...]
FAIL goal_selfdrive_helpers_data ... rc=0 leftovers=[...xlly_helpers_...]
FAIL adb_discovery_data ... rc=0 leftovers=[...xlly_adbguard_...]
FAIL event_bus_backpressure_data ... rc=0 leftovers=[...xllybus-...]
5/53 项失败
R171_RED_EXIT=1
```

日志 `r171-data-roots-red.log`，4000 B，SHA256：

```text
F03724FC16FFA211216039F2C17FC6EE322B345F29229A3660D5A666C2AA8801
```

## 3. 最小修复与 EACCES 跟进

五个文件新增 `atexit`，在原有数据根赋值/必要导入之后注册：

```python
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关句柄，再删根
```

首轮 GREEN 为 **52/53**。前四项删净，`event_bus_backpressure` 仍留下：

```text
[tmpclean] rmtree 失败 ... xllybus-... errno=13 (EACCES)
1/53 项失败
```

日志 `r171-data-roots-green.log`，3035 B，SHA256：

```text
E880F2A41F8FFBDD79C4C340C62B78F9DA136ACE5BAA4E83602CAF7B98380AFE
```

保留沙箱后确认目录中只有 `events.db`，mode `0o100666`、可写，且
`open(path, "ab")` 成功，故不是 Git 对象式只读位。源码确认
`xlly_harness/events/db.py` 有独立 `_CONN` 常驻连接，不走
`storage.sqlite_conn` 的 `_CONNS`。

一次性因果探针在同一真实套件退出前注册 `events.db.close()`，结果
`leftovers=[]`、rc=0。随后把 `events.db.close()` 加入共享
`close_quiet()`，位于通用 `sqlite_conn.close_all()` 之后；仍失败只报告，
不在 atexit 抛错。

最终：

```text
审计探针临时目录清理：53/53 通过
R171_GREEN2_EXIT=0
```

日志 `r171-data-roots-green2.log`，2614 B，SHA256：

```text
B44BF5D418142CFC9504B674904A48B5E4EC751C6DC22D7640523F6E7C785ADD
```

## 4. 相关回归与格式

以下 12 个套件单独执行均 EXIT=0，日志为
`r171-<suite>.py.log`：

- 五个本批套件：token_meta、context_pack、goal_selfdrive_helpers、
  adb_discovery、event_bus_backpressure；
- 共享 `close_quiet` 相关：wal_checkpoint、sqlite_conn、event_journal、
  checkpoint_store、arch_reflexion、arch_cli、test_event_bus。

七个改动/相关 Python 文件 `py_compile` EXIT=0；CRLF 感知
`git diff --check` EXIT=0。

## 5. 记账与边界

- 累计修复模块根 **45 个**（40 + 5）。
- 已覆盖模块根 **47 个**（45 + event_journal + checkpoint_store）。
- 清理回归 **53 case**：3 个审计/覆盖探针 + 47 个模块根 + lesson + cost +
  5 个 Git CLI 合并 case + git_diff_route。
- `event_bus_test.py` 的 `xlly-eventbus-contract-*` 已有
  `tearDownModule(ignore_errors=True)`，`test_event_bus.py` 的
  `xlly-eventbus-*` 尚未纳入本批；二者是后续独立候选，不在 47 个已覆盖数内。
- `agents_lang_handoff`、`longterm_memory`、`run_single_test`、superagent
  的模块根/局部目录也未在本批处理。
- 未验证强杀、main 外异常、其他平台或所有 Windows 句柄竞争；
  `close_quiet()` 新增的是测试退出清理，不是产品关停流程改造。
- 无产品运行时/API/UI/i18n/依赖变化；未做三平台真机/安装包、FULL、干净树。

## 6. 完整 QUICK

覆盖 R170 与 R171 最终测试字节状态的 QUICK **577/577 rc=0**。JSON 577 个
唯一 suite、bad=0；控制台 577 条耗时行（573 普通 + 4 含 skip 后缀），
顺序与 JSON 完全一致。日志 200005 B，SHA256：

```text
F5B3B241CE786326477420E41485052B540B4D26039EA9F2A108269D3AAB3B9F
```

重点耗时：清理回归 **94.6s**（53/53，低于 120s 超时）、
event_bus_backpressure 5.9s、token_meta 4.5s、context_pack 0.5s、
goal_selfdrive_helpers 17.0s、adb_discovery 2.7s、audit_cli 55.8s、
static 70.2s、code_budget 5.5s；均 rc=0，未提高超时。
