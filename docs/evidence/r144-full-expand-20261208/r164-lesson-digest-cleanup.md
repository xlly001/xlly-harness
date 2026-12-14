# R164 lesson 数据根与 digest 局部目录 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。只修改测试清理和
> `audit_tmp_cleanup_test.py` 的 case 定位能力；未改教训召回、成本页生成、
> 余额渲染或产品日志实现。未提交/push/tag。

## 1. 框架扩展与一次无效运行

`lesson_lifecycle_test.py` 不使用系统 TMP 作为数据根，而是由
`_testpath.ROOT` 推导 `<ROOT父目录>/runtime/tmp`。为把它纳入独立沙箱，
case 规格新增可选字段：

- `scan`：相对于沙箱的扫描目录（本例 `runtime/tmp`）；
- `mkdir`：运行前在沙箱内预建的相对目录（本例 `fake-root`）；
- driver 中的 `@SANDBOX@` 替换为真实沙箱路径。

`scan` 与 `mkdir` 都经 `abspath + commonpath` 检查，越出沙箱直接失败。
普通二元组 case 的语义不变。

第一次运行在 arch 覆盖棘轮处失败：

```text
ValueError: too many values to unpack (expected 2)
```

原因是棘轮仍假设所有 `CASES` 值都是二元组，执行任何 case 前就退出。
该次 `R164_RED_EXIT=1` **不是有效泄漏 RED**。新增
`_case_prefix_driver()` 统一两种规格后才重新取证。

## 2. 有效 RED：2/37

```text
FAIL lesson_lifecycle_data ... rc=0
  scan='...\lesson_lifecycle_data\runtime\tmp'
  leftovers=['...\xlly-lesson-lifecycle-40032-...']
FAIL cost_digest_dirs ... rc=0
  scan='...\cost_digest_dirs'
  leftovers=['...\digest-377wiac6', '...\digest-fp-euqo32n3']

2/37 项失败
R164_RED_EXIT=1
```

日志 `r164-lesson-digest-red.log`，2445 B，SHA256：

```text
F940EF4F0F51C55C38F770F0980AF5300BE91B6B53C76B507B50E5E01FD9E235
```

## 3. 最小修复与 GREEN

- `lesson_lifecycle`：注册 `rmtree_report(TMP)`，再注册 `close_quiet`，
  利用 atexit LIFO 先关闭日志、user_model 与通用 SQLite 句柄。
  这也覆盖“没有教训可继续验证”分支中的提前 `sys.exit(1)`；但本次实际
  RED/GREEN 都走正常成功路径，**没有注入故障验证该提前退出分支**。
- `cost_digest`：`digest-fp-*` 与 `digest-*` 两个 `mkdtemp` 创建点分别
  注册 `rmtree_report`。它们是函数内局部输出目录，不是两个模块数据根。

最终：

```text
ok   lesson_lifecycle_data 临时目录已删净
ok   cost_digest_dirs 临时目录已删净

审计探针临时目录清理：37/37 通过
R164_GREEN_EXIT=0
```

日志 `r164-lesson-digest-green.log`，1812 B，SHA256：

```text
CE4DD22355B847FA2C7F1F205EB9F105E7E98A46D3CBAEF082BB4062CF5FAFBB
```

两套件本体均 EXIT=0：

| 套件 | 日志大小 | SHA256 |
|---|---:|---|
| `lesson_lifecycle_test.py` | 3356 B | `19C6B71E6734ACDCA5E497525F23FBAB0B85206801611B6C486EC44F1EA16BC4` |
| `cost_digest_test.py` | 3356 B | `18999119678EC9FF6B077D7C4ED07D09E5D3F9D96092085C47950E6A4917A382` |

沙箱负例也实际执行并通过：

```text
outside_scan False scan 越出沙箱：'...\Temp\outside'
outside_mkdir False mkdir 越出沙箱：'...\Temp\outside'
R164_SANDBOX_GUARD_PASS
```

`py_compile` 与 CRLF 感知 `git diff --check` 均 EXIT=0。

## 4. 真实路径时间线核对

修复过程中曾在仓库 `runtime/tmp` 看到一个仍含 2 个日志文件的
`xlly-lesson-lifecycle-16608-...` 目录。核对时间后确认：

- 该目录创建于 **05:19:24–05:19:26**；
- 最终 `lesson_lifecycle_test.py` 清理修改写入于 **05:29:40**；
- 05:30:42 的修复后真实路径单跑没有留下对应新目录。

因此 05:19 目录不能作为修复后反例。历史残留没有在本批擅自删除；
完整 QUICK 对该套件的最终读数另见第 5 节（收尾后填入）。

## 5. 完整 QUICK

完整 QUICK 已重跑并通过 JSON/控制台一致性解析：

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
R164_QUICK_EXIT=0
```

日志 `r164-quick577.log`，187403 B，SHA256：

```text
5F160E97DE94E52919BD32C3F1C2070954344EC6D1406044C9E19598AC83D98C
```

重点读数：`audit_tmp_cleanup` 44.8s、`lesson_lifecycle` 1.1s、
`cost_digest` 3.9s、`audit_cli` 55.6s、static 75.0s、code_budget 6.3s，
均 rc=0；未提高 120s 单套件超时。

## 6. 记账与边界

- 模块级私有数据根累计仍为 **32 个**；本批另处理 **1 个特殊仓库内根**
  （lesson）与 **2 个函数局部目录**（cost）。
- 清理回归共 **37 case**：3 个审计/覆盖探针 + 32 个模块数据根 +
  lesson + cost（cost 一个 case 同时核对两个前缀目录）。
- 其他异常路径、Git 仓库局部工作树、共享 `_Env`、文件级产物与其他家族
  仍未完成；T823 未收口。
- 无新增 i18n key、依赖、配置、API 或平台分支；未做三平台真机/安装包、
  FULL、干净提交树；未提交/push/tag。
