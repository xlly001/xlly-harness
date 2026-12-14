# R159 arch 第五批数据根清理 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只修改测试退出清理与文档；
> 未改产品平台适配、架构、API、UI 或依赖。未提交 / push / tag。

## 1. RED 与 GREEN

`audit_tmp_cleanup_test.py` 从 17 case 扩至 21 case：

| case | 脚本 | 前缀 |
|---|---|---|
| `arch_probe_data` | `arch_probe_test.py` | `xlly_arch_probe_` |
| `arch_port_data` | `arch_port_test.py` | `xlly_arch_port_` |
| `arch_port_multi_data` | `arch_port_multi_test.py` | `xlly_port_multi_` |
| `arch_xlly_data` | `arch_xlly_test.py` | `xlly_arch_main_` |

修复前原 17 项全绿，新 4 项均 rc=0 但有 leftovers：

```text
4/21 项失败
R159_RED_EXIT=1
```

`r159-arch5-red.log`，1538 B，SHA256：

```text
2B192ACBD1FC6D617DD77691E971F8B173B37E3B4CCE9C391BCE466000BC8AD1
```

四文件只新增 `atexit` 与 `rmtree_report/close_quiet` 注册。复跑一次通过：

```text
审计探针临时目录清理：21/21 通过
R159_GREEN_EXIT=0
```

`r159-arch5-green.log`，964 B，SHA256：

```text
D63694D8625A2E47792B424D4C6B8DA4A0375581664899F84B482CFF9574B8E0
```

本批没有新增 EACCES；R157/R158 加入的 user_model 与通用 SQLite 退出关闭
继续生效。

## 2. 相关套件

以下均 EXIT=0：

- `arch_probe_test.py`
- `arch_port_test.py`
- `arch_port_multi_test.py`
- `arch_xlly_test.py`
- `platform_kill_tree_test.py`
- `platform_concentration_test.py`
- `code_budget_test.py`

`py_compile` 与 `git -c core.whitespace=cr-at-eol diff --check` 均 EXIT=0。

`arch_port*` 使用注入/模拟适配器，本次通过只证明这些测试及当前 Windows
检查未回归，**不是** Linux/macOS/Termux 真机移植、真实双机或跨设备验证。

## 3. 完整 QUICK：577/577

```text
ok True
total 577
suites_len 577
unique_suite_names 577
bad 0
timeout 120.0
console_timing_lines 577
nonzero []
sequence_match True
R159_QUICK_EXIT=0
```

`r159-quick577.log`，189993 B，SHA256：

```text
5A2276E0BFB54C4C18C708EEB1D70B85518593F594295D16651784150320A511
```

重点读数：

| 套件 | 耗时 | rc |
|---|---:|---:|
| `audit_tmp_cleanup_test.py` | 20.4s | 0 |
| `arch_probe_test.py` | 0.2s | 0 |
| `arch_port_test.py` | 0.2s | 0 |
| `arch_port_multi_test.py` | 1.5s | 0 |
| `arch_xlly_test.py` | 0.6s | 0 |
| `platform_kill_tree_test.py` | 0.4s | 0 |
| `platform_concentration_test.py` | 4.0s | 0 |
| `audit_cli_test.py` | 53.0s | 0 |
| `static_scan_guard_test.py` | 72.2s | 0 |

JSON `suites` 与行首控制台耗时行均为 577，名称顺序一致；未提高 120s 超时。

## 4. 进度与后续

- T823 累计核实修复 **18 个**模块数据根：6 个 goal/mode/lock + 12 个 arch。
- 清理回归现为 **21 case**：3 个审计/覆盖探针 + 18 个模块数据根。
- 剩余 `arch_catalog`、`arch_fleet` 以及大量非 arch 候选仍需逐族核实；
  `wal_checkpoint_test` 自身 `xllywal-*` 也尚未处理。
- 聚合 `tmp_gate` 仍报告其他家族新增目录，不能宣称全部临时根清零。
- 未做三平台真机、安装包、FULL、干净提交树或真实双机验证；无新增 i18n key。
