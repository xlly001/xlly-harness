# R169 event_journal / checkpoint_store teardown 有效性 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非隔离提交树。本批**没有修改两个被测套件**，
> 只新增进程外清理 case 与文档。未提交/push/tag。

## 1. 首次运行即 GREEN：48/48

两个套件原本已有：

- `event_journal_test.tearDownModule()` 删除 `xlly-event-journal-*`；
- `event_journal_test.tearDown()` 删除每个 `xlly-ej-case-*`；
- `checkpoint_store_test.tearDownModule()` 删除
  `xlly-checkpoint-store-test-*`，其 `case-*` 位于该根内部。

新增真实 `runpy.run_path(..., run_name='__main__')` case，确保执行
`unittest.main()` 与模块 teardown。首次运行原 46 项与新 2 项全部通过：

```text
ok event_journal_data_and_cases 临时目录已删净
ok checkpoint_store_data 临时目录已删净

审计探针临时目录清理：48/48 通过
R169_RED_EXIT=0
```

日志文件名沿用 `r169-unittest-teardown-red.log`，但内容是**首次即 GREEN**，
不是有效 RED；`R169_RED_EXIT=0` 也明确记录了这一点。文件 2382 B，SHA256：

```text
A66884E62850FB25395026547213D6F835C12A210FD1EBCC88447EE5EAAA4450
```

因此没有为了制造“修复成果”去改两个文件。现有 `ignore_errors=True` 在
当前 Windows 环境成功删除了这些目录；这不等于它在只读文件、句柄占用、
其他平台或强杀路径下同样可靠。

## 2. 排除 0 测试假绿

单独运行两个真实套件，unittest 输出：

```text
event_journal_test.py: Ran 13 tests in 0.095s / OK / EXIT=0
checkpoint_store_test.py: Ran 21 tests in 0.274s / OK / EXIT=0
```

日志：

| 套件 | 大小 | SHA256 |
|---|---:|---|
| `event_journal_test.py` | 1843 B | `E94C005F145B0B2DA2EDBB9B085E8DADA1C21A67FBD1904E6FFB9090FDA1DB05` |
| `checkpoint_store_test.py` | 2210 B | `A7F753ACA91EAEE793D56A619BFF272019B5723393BB019C7F2807092A262F5F` |

`audit_tmp_cleanup_test.py` 的 `py_compile` 与 CRLF 感知
`git diff --check` 均 EXIT=0。

## 3. 完整 QUICK：首跑 1 红，独立复验与完整复验通过

首跑 **576/577、1 红**。唯一失败是
`test_superagent_runtime.py::ConcurrencyHitlTestCase.test_hitl_suspends_only_one_session_then_resumes`：

```text
AssertionError: 1 not greater than 1 : HITL 期间其它 Session 没有推进
Ran 22 tests in 4.904s
"ok": false, "total": 577
R169_QUICK_EXIT=1
```

日志 `r169-quick577.log`，190913 B，SHA256：

```text
0437B36C95481CD32CC1C336AF997761E881D933E4EBCC7D3C9007E076D49AF0
```

随后同一共享工作树、R170 编辑前完整复验 **577/577 rc=0**。JSON 有 577 个
唯一 suite、`bad=0`；控制台 573 条普通耗时行 + 4 条带 `，含 skip 标记`
的耗时行，合计 577，顺序与 JSON 一致。四个额外后缀属于
`server_asgi` / `import_all_modules` / `run_single_test_test` /
`quality_gate`，不是漏跑或重复计数。

日志 `r169-quick-retry1.log`，184399 B，SHA256：

```text
E5BCE556A8B75F6D02F2AD15048868979F3B69A4840304BBE1AE680A65BE7B44
```

首跑后还做了整套独立复跑 3/3、HITL 单例 15/15，均通过。它们只能证明
失败可复现性不足，不能抹去首跑红点，也不能单独证明生产调度存在或不存在
缺陷。固定 0.12s 采样窗口与同步快照 I/O 的调查由 R170 继续；本批没有修改
superagent 产品代码或其测试。

## 4. 记账与边界

- **累计修复模块根仍为 40 个**；本批两个是“已有清理经实测有效”，不计入
  修复数。
- **已覆盖模块根为 42 个**：40 个本系列修复 + event_journal +
  checkpoint_store。
- 清理回归 **48 case**：3 个审计/覆盖探针 + 42 个模块根 + lesson + cost +
  5 个 Git CLI 合并 case + git_diff_route。
- event 的 case 目录在系统 TMP 下，与模块根一起由 prefix 元组检查；
  checkpoint 的内部 `case-*` 随模块根删除。
- 未验证只读 Git 对象式失败、句柄占用、强杀、其他平台或异常中断；
  不将“当前绿”扩大为所有路径可靠。
- 无产品运行时/API/UI/i18n/依赖变化；未做三平台真机/安装包、FULL、干净树。
