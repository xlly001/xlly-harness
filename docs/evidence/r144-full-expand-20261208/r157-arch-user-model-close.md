# R157 arch 数据根第三批与 user_model 连接关停 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，不是隔离提交树。只修改测试清理、
> `user_model.store` 连接生命周期、服务关停接线与对应文档。
> 未执行 Git commit / push / tag，未改写历史或删除版本节点。

## 1. 四个 arch 数据根：4/13 RED

`audit_tmp_cleanup_test.py` 从 9 case 扩至 13 case，新增：

| case | 真实脚本 | 检查前缀 |
|---|---|---|
| `arch_base_data` | `arch_base_test.py` | `xlly_arch_base_` |
| `arch_cascade_data` | `arch_cascade_test.py` | `xlly_arch_cascade_` |
| `arch_cli_data` | `arch_cli_test.py` | `xlly_arch_cli_` |
| `arch_debate_data` | `arch_debate_test.py` | `xlly_arch_debate_` |

每个 case 都在独立 `TMP/TEMP/TMPDIR` 沙箱中以
`runpy.run_path(..., run_name="__main__")` 运行真实脚本。修复前原 9 项全绿，
新 4 项均 `rc=0` 但有 leftovers，合计：

```text
4/13 项失败
R157_RED_EXIT=1
```

日志 `r157-arch-family-red.log`，1170 B，SHA256：

```text
89128139F59722FD14EF522B4CD31865F137786CEBFF4ECE8AD05402F8A99017
```

这只证明上述四个前缀的真实残留；其他 arch 文件没有被批量判红或修改。

## 2. arch_cli 的 EACCES：定位到 user_model.db

四套件先按既有模板注册 `rmtree_report` 与 `close_quiet`。第一次复跑为
**12/13**，只有 `arch_cli_data` 失败：

```text
rc=0 leftovers=[...\xlly_arch_cli_...]
[tmpclean] rmtree 失败 ... errno=13 (EACCES)
```

中间日志 `r157-arch-family-green.log`，868 B，SHA256：

```text
C6CD3F6B83285241F9D6D54FFCCD3374E79E681E9237478970B9C919E4DFAF5F
```

进一步在临时诊断驱动中包装真实 `shutil.rmtree`，观察到：

- 失败函数是 `unlink`，目标为 `user_model.db`；
- 同目录还有 `user_model.db-wal`、`user_model.db-shm`；
- 子进程退出后连续观察 5 秒，目录仍在；
- connect 栈经过
  `/mode/arch::_worker -> run_arch -> learning_loop.wrapped ->
  user_model.learn_user -> context.snapshot -> store.context_save -> store.get`；
- 删除时 `xlly-mode-*` 线程已结束，因此不是任务仍在写，而是
  `store._s` 的进程级 SQLite 长连接未关。

该连接不在 `storage.sqlite_conn` 的登记表中，既有 `_serve_shutdown` 也未覆盖。

## 3. WAL / 关停回归：10/15 RED → 15/15 GREEN

`wal_checkpoint_test.py` 增加 5 个检查：

1. `user_model` 写入后确实产生独立 WAL；
2. `store.close()` 存在且幂等；
3. 关闭后 WAL 消失、主库数据完整；
4. `close()` 后 `get()` 建立新连接；
5. `_serve_shutdown` 源码仍调用 `user_model.store.close()`。

实现前：

```text
10/15 checks passed
R157_USER_MODEL_RED_EXIT=1
```

日志 `r157-user-model-close-red.log`，1092 B，SHA256：

```text
916443505D0F48AD1DC56F8777CDD74F2CE8EBE34985897515782125EBFABD36
```

实现后：

```text
15/15 checks passed
R157_WAL_GREEN_EXIT=0
```

日志 `r157-user-model-close-green.log`，1002 B，SHA256：

```text
555B9E0F20B2BEF5169BCDF175055903719974C0E471739ACAF6842B090BF1BC
```

另以真实 `_serve_shutdown()` 做独立进程冒烟：

```text
SHUTDOWN_SMOKE_EXIT 0
SHUTDOWN_SMOKE_CONN_NONE True WAL_EXISTS False
R157_SHUTDOWN_LOGGED_EXIT=0
```

日志 `r157-serve-shutdown-smoke.log`，122 B，SHA256：

```text
465BC592FF6810790763BDC42EEF245E7A5C43EF7103144D8AFE46C398C4555D
```

## 4. 最终清理与套件本体

最终进程外回归：

```text
ok   ssa / badpy / cov
ok   goal_state / mode_api / engine_lock
ok   goal_budget_ledger / goal_reset / goal_timeline
ok   arch_base / arch_cascade / arch_cli / arch_debate

审计探针临时目录清理：13/13 通过
R157_CLEANUP_GREEN_EXIT=0
```

日志 `r157-arch-family-green2.log`，597 B，SHA256：

```text
5CFFE7F2227F8AD0E3E9265CEFE133F4C1FFBF3AA22511881C9EEA93DDE9248C
```

`arch_cli` 又连续运行 5 个独立子进程：

```text
ITER 0..4 OK True
REPEAT_FAILS 0 / 5
R157_REPEAT5_EXIT=0
```

日志 `r157-archcli-repeat5.log`，230 B，SHA256：

```text
32AFA18C77A13D59C45794653BC15F1DF8CF9DB0ECBB0603A6038A08DC16CFE3
```

以下套件本体均 EXIT=0：`arch_base`、`arch_cascade`、`arch_cli`、
`arch_debate`、`mode_api`、`memory_schema`、`data_root`、`sqlite_conn`；
`code_budget`、`layering`、`static_scan_guard`、`ai_docs` 也均 EXIT=0。
`py_compile` EXIT=0。

原文件行尾已逐字节核对：`arch_base`、`arch_cascade`、`user_model/store.py`、
`server/app.py` 的 HEAD 与工作树均以 CRLF 为主，新增行保持 CRLF；
`git diff --check` 需使用
`git -c core.whitespace=cr-at-eol diff --check`，该口径 EXIT=0。
没有为消除 CR 误报而做全文件 LF 归一。

## 5. 完整 QUICK：577/577

命令：

```powershell
python tests/run_quick.py --json
```

结果：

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
R157_QUICK_EXIT=0
```

日志 `r157-quick577.log`，191066 B，SHA256：

```text
EAEA030EBE92D79F59AA27A4B91A961C8D80274CEDDFCE39FB29238BBEA65E61
```

重点耗时：

| 套件 | 耗时 | rc |
|---|---:|---:|
| `audit_tmp_cleanup_test.py` | 17.8s | 0 |
| `wal_checkpoint_test.py` | 0.3s | 0 |
| `arch_cli_test.py` | 9.3s | 0 |
| `arch_base_test.py` | 0.3s | 0 |
| `arch_cascade_test.py` | 0.4s | 0 |
| `arch_debate_test.py` | 0.2s | 0 |
| `audit_cli_test.py` | 63.2s | 0 |
| `static_scan_guard_test.py` | 74.6s | 0 |

没有提高 120 秒单套件超时。

### 统计口径翻车记录

首次解析误用了不存在的 `rows/results` 字段，得到 `rows 0`；实际字段是
`suites`。第二次又把 JSON 字符串中的 577 个 `"note"` 与控制台 577 条耗时行
同时匹配，得到正好 `1154 = 2 × 577`。这两次都是统计工具错误，不是产品失败。
最终正则只匹配**行首** `<suite>.py 耗时 ...（退出码 N）`，并与 JSON 的
`suites` 名称顺序逐项比对，才采用上述 577/577 结论。

## 6. 未完成与跨端边界

- T823 未完成：本批新增核实修复 4 个模块数据根，累计 **10 个**。
  `arch_frugal`、`arch_plan_execute`、`arch_reflexion`、`arch_union` 等只是
  下一批静态候选；`arch_fleet` 的 `__exit__` 是否清理模块根仍待核实。
- `wal_checkpoint_test.py` 自身的 `xllywal-*` 模块根也尚未接退出清理，
  已登记为下一批；没有在 R157 全量运行中临时扩大改动。
- 聚合 `tmp_gate` 对其他套件仍报告新增目录，不能据此宣称全部临时根清零。
- `user_model.store.close()` 是共享 Python 生命周期改动，无平台分支；
  代码路径同时覆盖 Windows/Linux/macOS/Termux，但未做三平台真机、安装包、
  包内容比对或干净环境冒烟。
- 未跑 FULL 真实模型组、干净提交树或真实浏览器；无新增用户可见文案，
  因此无 i18n key；无新增依赖、配置键或 API 路由。
