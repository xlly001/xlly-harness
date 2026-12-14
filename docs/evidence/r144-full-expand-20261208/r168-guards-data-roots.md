# R168 atomic/config/json 守卫数据根 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只修改三个测试文件的退出清理、
> 进程外 case 与文档；未改原子写、配置结构保护、JSON 读取产品逻辑或断言。
> 未提交/push/tag。

## 1. RED：3/46

| case | 脚本 | 模块根前缀 |
|---|---|---|
| `atomic_write_guard_data` | `atomic_write_guard_test.py` | `xlly_atomicguard_` |
| `config_write_guard_data` | `config_write_guard_test.py` | `xlly-writeguard-` |
| `json_read_guard_data` | `json_read_guard_test.py` | `xlly_jsonrguard_` |

原 43 项全绿，新三项均 rc=0 但留下目录：

```text
FAIL atomic_write_guard_data ... rc=0 leftovers=[...\xlly_atomicguard_...]
FAIL config_write_guard_data ... rc=0 leftovers=[...\xlly-writeguard-...]
FAIL json_read_guard_data ... rc=0 leftovers=[...\xlly_jsonrguard_...]

3/46 项失败
R168_RED_EXIT=1
```

日志 `r168-guards-red.log`，3131 B，SHA256：

```text
0B24788FE6A4C11188CA99184523661DB26E3E92E2CFB47206EA8825F608C617
```

## 2. GREEN：46/46

三文件新增 `atexit` 与统一清理：

```python
atexit.register(rmtree_report, XLLY_DATA)  # config 使用 _TMP
atexit.register(close_quiet)
```

`config_write_guard` 的注册放在 `model_key_store_test` helper 与其他导入
完成之后，避免漏掉导入阶段已经初始化的句柄。没有新增 EACCES。

```text
审计探针临时目录清理：46/46 通过
R168_GREEN_EXIT=0
```

日志 `r168-guards-green.log`，2277 B，SHA256：

```text
FCDD39274F4632775B14DF7A74917E9BF137EA1B4DF8F829BEFB48BC11E55AC2
```

三套件本体均 EXIT=0：

| 套件 | 日志大小 | SHA256 |
|---|---:|---|
| `atomic_write_guard_test.py` | 1124 B | `AA329E8E61EF70AC1CC891FE7EF55EFB98FCD7CD5802F40379CB230A691BB520` |
| `config_write_guard_test.py` | 2704 B | `AC4264051BFDE174FE8B0D2068FEC1A10C1B36F580138D1986F0BABD72DCE4A6` |
| `json_read_guard_test.py` | 668 B | `02BCB2452159CF2A9BD289CCF51E105818F214AD5FA930841CCE1C109320F730` |

`py_compile` 与 CRLF 感知 `git diff --check` 均 EXIT=0。

## 3. 完整 QUICK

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
R168_QUICK_EXIT=0
```

日志 `r168-quick577.log`，184419 B，SHA256：

```text
E874FCE1A7983B9987708B55493E89FAABB625EE1E483C4C39444D5C482B4272
```

重点读数：清理回归 77.0s、atomic 3.6s、config 0.9s、json 4.0s、
audit_cli 53.1s、static 78.8s、code_budget 7.0s，均 rc=0；未提高
120s 套件超时。

## 4. 记账与边界

- 模块级私有数据根累计 **40 个**（37 + 三个守卫）。
- 清理回归 **46 case**：3 个审计/覆盖探针 + 40 个模块根 + lesson + cost +
  5 个 Git CLI 合并 case + git_diff_route。
- `atomic_` / `zone_` 等函数内局部目录不在本 case 的模块根判定内；它们的
  `finally` 是否删净需另取证据。
- `event_journal` / `checkpoint_store` 已有 unittest `tearDownModule` 静默
  删除，不属于“完全未注册清理”的本批三套件，另批核实。
- 无产品运行时/API/UI/i18n/依赖变化；未做三平台真机/安装包、FULL、干净树。
