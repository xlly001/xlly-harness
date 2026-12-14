# R160 arch 家族收尾与覆盖棘轮 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只修改测试基础设施与文档；
> 未改产品运行时、架构、记忆、API、UI、i18n 或依赖。未提交 / push / tag。

## 1. catalog / fleet：2/23 RED → 23/23 GREEN

最后两个未纳入的 arch 顶层强制数据根：

- `arch_catalog_test.py` → `xlly-catalog-*`
- `arch_fleet_test.py` → `xlly_arch_fleet_*`

`arch_fleet_test.py::_Cfg.__exit__` 只恢复 `config` 旋钮，并不删除数据根，
因此没有被静态启发式误认为清理覆盖。

修复前真实子进程均 rc=0 但有 leftovers：

```text
2/23 项失败
R160_RED_EXIT=1
```

`r160-arch-last-red.log`，1324 B，SHA256：

```text
42BC58D62E70EE9FC103A76C50A97905C879E8BFAA3E4894FAEC54A5412A5EDB
```

两文件补 `atexit + rmtree_report/close_quiet` 后：

```text
审计探针临时目录清理：23/23 通过
R160_GREEN_EXIT=0
```

`r160-arch-last-green.log`，1054 B，SHA256：

```text
47DFEA01604A481F93EFC4EF1A3FCB84853131B49829B56142788A116A830D80
```

`arch_catalog_test.py` 与 `arch_fleet_test.py` 本体分别 EXIT=0；
`py_compile` 与 CRLF 感知 `git diff --check` 均 EXIT=0。

## 2. arch AST 覆盖棘轮

`audit_tmp_cleanup_test._arch_forced_data_roots()`：

1. 枚举 `tests/arch_*_test.py`；
2. 只检查 **模块顶层** 的 `os.environ["XLLY_DATA"] = <mkdtemp call>`；
3. 识别 `tempfile.mkdtemp` / `mkdtemp`，提取字面 `prefix`；
4. 若无法提取 prefix，保留空串并显式失败，不猜测；
5. `check_arch_coverage_registered()` 要求每个文件在 `CASES` 中出现，
   且 case 的 prefix 与 AST 完全一致；
6. `main()` 先运行覆盖检查，失败时不进入子进程清理。

当前枚举 **14 个**文件，prefix 全部提取成功：

```text
arch_base_test.py              xlly_arch_base_
arch_cascade_test.py           xlly_arch_cascade_
arch_catalog_test.py           xlly-catalog-
arch_cli_test.py               xlly_arch_cli_
arch_debate_test.py            xlly_arch_debate_
arch_fleet_test.py             xlly_arch_fleet_
arch_frugal_test.py            xlly_arch_frugal_
arch_plan_execute_test.py      xlly_arch_pe_
arch_port_multi_test.py        xlly_port_multi_
arch_port_test.py              xlly_arch_port_
arch_probe_test.py             xlly_arch_probe_
arch_reflexion_test.py         xlly_arch_refl_
arch_union_test.py             xlly_arch_union_
arch_xlly_test.py              xlly_arch_main_
```

### 正反变异（内存，不改盘上测试）

```text
COVERAGE_OK True
删除 arch_fleet_data 后：False / 1 个问题（未登记）
错误 prefix wrong-prefix- 后：False / 1 个问题（prefix 不一致）
恢复后：True
R160_RATCHET_SELFTEST_OK
```

真实脚本 `r160-ratchet-green.log` 的首行：

```text
ok   arch 强制数据根覆盖棘轮：14 个文件均有进程外 case
审计探针临时目录清理：23/23 通过
R160_RATCHET_REAL_EXIT=0
```

日志 1128 B，SHA256：

```text
AED4087B7E20B27CB5C09FCE89BDC258585E5F514E451CBCDD709DD3641260E3
```

这验证了棘轮既能拒绝漏登记/漂移，也能在正确状态下放行，不是恒真检查。

**覆盖边界**：不覆盖函数内局部目录、共享 `_Env`、非 arch 套件、非
`mkdtemp` 的 XLLY_DATA 或文件级/其他临时产物；不是全项目 T823 完成。

## 3. 完整 QUICK：577/577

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
R160_QUICK_EXIT=0
```

日志 `r160-quick577.log`，189685 B，SHA256：

```text
61F01C7616C85B42EED5DB5FFB209958BE87B230F21EB248D591635BF0AB905D
```

重点读数：

| 套件 | 耗时 | rc |
|---|---:|---:|
| `audit_tmp_cleanup_test.py` | 22.9s | 0 |
| `arch_catalog_test.py` | 0.2s | 0 |
| `arch_fleet_test.py` | 0.2s | 0 |
| `static_scan_guard_test.py` | 80.7s | 0 |
| `code_budget_test.py` | 5.6s | 0 |
| `layering_test.py` | 2.9s | 0 |
| `audit_cli_test.py` | 56.7s | 0 |

JSON `suites` 与行首控制台耗时行均为 577，名称顺序一致；未提高 120s 超时。

## 4. 累计状态与未完成项

- arch 顶层强制数据根：**14/14 已修复、已验证、已上棘轮**。
- 全项目累计核实修复：**20 个**模块数据根（6 个 goal/mode/lock + 14 arch）。
- `audit_tmp_cleanup_test`：**23 case**（3 个审计/覆盖探针 + 20 个数据根）。
- T823 全项目仍为 ⏳：非 arch 候选、共享 `_Env`、局部目录、文件级产物与
  其他家族尚未建立各自棘轮；`wal_checkpoint_test` 的 `xllywal-*` 也仍未处理。
- 未做 Linux/macOS/Termux 真机、安装包、FULL、干净提交树或真实双机验证；
  无新增用户可见文案，因此无 i18n key。
