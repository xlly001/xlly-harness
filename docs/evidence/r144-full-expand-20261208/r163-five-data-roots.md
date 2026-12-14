# R163 五个非 arch 数据根 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只修改五个测试文件的退出清理、
> `audit_tmp_cleanup_test.py` 的进程外 case 与文档；未改端口解析、usage 账本、
> AEAD、trace、SQLite 产品代码或业务断言。未提交/push/tag。

## 1. RED：5/35

新增 case：

| case | 脚本 | 前缀 |
|---|---|---|
| `env_parse_guard_data` | `env_parse_guard_test.py` | `xlly_envguard_` |
| `goal_provider_usage_data` | `goal_provider_usage_test.py` | `xlly_goal_provider_` |
| `vault_aead_data` | `vault_aead_test.py` | `xlly-vaead-` |
| `trace_cli_data` | `trace_cli_test.py` | `xlly-trace-` |
| `sqlite_conn_data` | `sqlite_conn_test.py` | `xllysqc-` |

原 30 项全绿；新五项均 `rc=0`，但在独立 TMP/TEMP/TMPDIR 沙箱留下目录：

```text
FAIL env_parse_guard_data ... rc=0 leftovers=[...\xlly_envguard_...]
FAIL goal_provider_usage_data ... rc=0 leftovers=[...\xlly_goal_provider_...]
FAIL vault_aead_data ... rc=0 leftovers=[...\xlly-vaead-...]
FAIL trace_cli_data ... rc=0 leftovers=[...\xlly-trace-...]
FAIL sqlite_conn_data ... rc=0 leftovers=[...\xllysqc-...]

5/35 项失败
R163_RED_EXIT=1
```

日志 `r163-five-data-roots-red.log`，2436 B，SHA256：

```text
48FAA025B06800B3328D4A00103ECE3759CFB8CD58C58262D613A6E4168478F6
```

## 2. GREEN：35/35

五文件只新增 `import atexit` 与：

```python
from _tmpclean import close_quiet, rmtree_report
atexit.register(rmtree_report, os.environ["XLLY_DATA"])  # trace 使用 _TMP
atexit.register(close_quiet)
```

没有新增 EACCES，也不需要额外修改连接关闭逻辑。最终：

```text
审计探针临时目录清理：35/35 通过
R163_GREEN_EXIT=0
```

日志 `r163-five-data-roots-green.log`，1717 B，SHA256：

```text
C83CAA8E432967E8A2CFCEC5A56B55730B2C762C77CB8B76B31E64C22970A30A
```

五套件本体均 EXIT=0：

| 套件 | 日志 SHA256（前 12 位） | 结果 |
|---|---|---|
| `env_parse_guard_test.py` | `07381B2E0AF0` | 坏输入守卫全部通过 |
| `goal_provider_usage_test.py` | `E17116668353` | usage + 续跑账本全部通过 |
| `vault_aead_test.py` | `D337C901E8B0` | AEAD v2 通过 |
| `trace_cli_test.py` | `73D1C6C7270B` | trace CLI 全部通过 |
| `sqlite_conn_test.py` | `EF09D3BA6ABC` | **17/17 checks passed** |

完整哈希见同目录 `r163-<suite>.log` 原文件；`py_compile` 与 CRLF 感知
`git diff --check` 均 EXIT=0。

## 3. 完整 QUICK：577/577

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
R163_QUICK_EXIT=0
```

日志 `r163-quick577.log`，187796 B，SHA256：

```text
28DFE43E4B94D899AD1E0ABC740A19CECF975A505C3280646006A9F537EEDD36
```

重点读数：`audit_tmp_cleanup` 41.5s、`env_parse_guard` 4.9s、
`goal_provider_usage` 2.2s、`vault_aead` 0.9s、`trace_cli` 0.2s、
`sqlite_conn` 0.3s、`audit_cli` 53.5s、static 83.4s、code_budget 5.6s。
未提高单套件 120s 超时。

## 4. 进度与边界

- T823 累计核实修复 **32 个**模块数据根；清理回归 **35 case**：
  3 个审计/覆盖探针 + 32 个数据根。
- `lesson_lifecycle` 不在本批：它已有末尾删除和 user_model 关闭，但实际
  残留仅 `logs/xlly.log` / `turns-*.jsonl`，需独立验证日志句柄与异常路径。
- `cost_digest` 的 `digest-fp-*` / `digest-*` 是函数内局部输出目录，应与
  模块级 `XLLY_DATA` 分开记账。
- 其他局部目录、Git 仓库临时目录、文件级产物、共享 `_Env` 与异常路径仍未
  完成；T823 与全部临时目录治理均未完成。
- 无新增 i18n key、依赖、配置、API 或平台分支；未做三平台真机/安装包、
  FULL、干净提交树；未提交/push/tag。
