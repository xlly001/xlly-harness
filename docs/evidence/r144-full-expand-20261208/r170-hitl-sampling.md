# R170 HITL 并发采样稳定性 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，非锁定提交树。只修改
> `tests/test_superagent_runtime.py` 的采样等待方式；未改 superagent 调度、
> `session_manager.save()`、产品 API、UI、i18n 或依赖。未提交/push/tag。

## 1. 问题边界

R169 完整 QUICK 首跑中，S-05 在固定 `await asyncio.sleep(0.12)` 前后均为
`steps=1`，触发 `1 not greater than 1`。但该用例独立整套复跑 3/3、HITL
单例 15/15、完整 QUICK 复验均通过，因此不能把首跑直接定性为稳定的生产
全局阻塞，也不能忽略红点。

临时探针五轮观察到 `before=0, after=1`；12 次快照 save 合计约 88–96ms、
单次最大约 10ms，事件循环心跳峰值约 46–57ms，未见超过 120ms 的心跳间隔。
这些数据只描述当次探针，不是全量首跑的根因证明。

## 2. 修改：等待首个真实增量，而非固定睡眠

保留 `before = int(worker.steps)` 基线，改为复用测试基类已有的
`wait_for`：最多 5 秒、每 10ms 检查一次，直到 `steps > before`。随后仍断言：

- `progressed` 为真，且再次读取的 `steps` 大于基线；
- S-00 仍为 `WAITING_APPROVAL`；
- 人工批准后 12 个会话全部完成、摘要 `ok`；
- S-00 的审批后节点实际执行，`danger` 工具确被调用。

没有放宽“其他会话必须推进”的语义，只是把“必须在任意 120ms 窗口内出现
增量”改成“必须在 5 秒上限内出现增量”。

## 3. 单例、重复与整套

HITL 单例与 5 次有界等待重复均 `Ran 1 test / OK`：

| 日志 | 字节 | SHA256 |
|---|---:|---|
| `r170-hitl-bounded-1.log` | 103 | `52469C758FEBD0519B16421C7B70552B185A8E9E91B45F139E7650B49244570D` |
| `r170-hitl-bounded-2.log` | 705 | `82094E117367F62153E695A15FFBF508666C210F0E22AF749075A599F35B35A8` |
| `r170-hitl-bounded-3.log` | 705 | `52A71C0BD8A5611EEAE0CE1DD576E2C2DCB407F6D1EF77D80BD771379D741953` |
| `r170-hitl-bounded-4.log` | 705 | `4883ED3A2E856980F100425A420E1741D85E02C23A6D49AE9A8E67A512C2E1DF` |
| `r170-hitl-bounded-5.log` | 705 | `B15D2A6A5EE6B25FD204BCE64C24014B67B298826018D5DCDE42A81B9AEA8068` |

完整 `python tests/test_superagent_runtime.py`：

```text
Ran 22 tests in 5.208s
OK
```

日志 `r170-superagent-full.log`，5110 B，SHA256：

```text
7C9BA66EA23F18B00BCDE736070FC8949630AEB7498FA14EE4A400B4343DDD84
```

`py_compile` 与 CRLF 感知 `git diff --check -- tests/test_superagent_runtime.py`
均 EXIT=0。

## 4. 受控延迟对照：旧窗口会误判，新等待通过

诊断脚本：
`runtime/tmp/r169-hitl-diagnose/controlled_red.py`（非交付测试源码）。
对所有 `slow` 工具注入 0.25 秒同步延迟：

- `old` 模式故意重现已删除的 0.12 秒固定窗口；实测
  `before=0, after=0, old_assert_would_fail=true`，旧断言 rc=1，符合预期。
  日志 `r170-controlled-old-red.log`，208 B，SHA256
  `F3FE75A4B659FC51AC3CEFE743A9BA9A1CDEE9F68D67ED2CFF6FD156ED83A493`。
- `new` 模式调用 R170 修改后的**真实测试方法**，只包装其原 catalog 的
  `slow` 执行并保留 catalog 对象身份；有界等待、审批状态与末尾调用断言
  全部通过，rc=0。日志 `r170-controlled-new-green.log`，42 B，SHA256
  `0CC7557C05A38740475855613207A9B2B23D125676D5B3A1BEB828377D795A22`。

第一次 `new` 探针误替换 catalog，导致测试末尾检查原对象的 `danger` 调用
列表为空；这是探针注入错误，已改为包装原对象后重跑，未修改测试断言。

该对照只证明固定窄窗口在受控延迟下可能误判，**不证明 R169 首跑就是这一
延迟造成**，也不排除未来暴露真实的会话调度饥饿。

## 5. 完整 QUICK

最终测试字节状态的完整 QUICK 与 R171 合并运行，**577/577 rc=0**：

```text
ok True
total 577
json_suites 577
unique 577
bad 0
console_rows 577
console_unique 577
sequence True
all_rc0 True
skip_suffix_rows 4
R170_R171_QUICK_EXIT=0
```

日志 `r170-r171-quick577.log`，200005 B，SHA256：

```text
F5B3B241CE786326477420E41485052B540B4D26039EA9F2A108269D3AAB3B9F
```

`test_superagent_runtime.py` 耗时 8.2s、rc=0；日志中无
`FAIL: test_hitl`、`AssertionError` 或其他非零套件。启动于 R170 编辑之前的
`r169-quick-retry2.log` 不作为最终字节状态证明；`r169-quick-retry3.log`
属于旧自动重试循环，2026-12-09 08:47 发现其与目标 QUICK 并发后，已按
实际命令行/父进程核对并终止旧进程树（PID 44700），该日志是**被中止的
无效中间态**，不得引用为通过或失败证据。目标 QUICK 当时为 PID 42628，
保留运行。

## 6. 后续观察

`SessionManager.save()` 虽是 `async def`，内部仍有同步快照、原子写与文件
fsync；本批没有改它。清理回归耗时上升与全量负载下的事件循环延迟仍分别
作为性能观察债保留，不提高套件超时，也不把本次测试修复当成 I/O 优化。
未做三平台真机/安装包、FULL、干净提交树或浏览器 UI 验证。
