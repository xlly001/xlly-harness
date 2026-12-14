# R173 superagent 临时根与并行调度假绿修复 · 验证记录（2026-12-12）

> 当前 Windows 共享工作树，非锁定提交树。修改
> `tests/test_superagent_runtime.py` 与 `tests/audit_tmp_cleanup_test.py`；
> 未改 superagent 产品调度、审批、快照格式或 `session_manager.save()`。
> 未提交/push/tag。

## 1. 候选与真实残留

`test_superagent_runtime.py` 创建：

- 模块根 `xlly-superagent-*`；
- `make_runtime()` 默认快照目录 `xlly-sr-snap-*`；
- 真实工具工作目录 `xlly-sr-tool-*`；
- 显式快照目录 `xlly-sr-snapdir-*`；
- 优雅关停测试目录 `xlly-sr-close-*`。

预检真实运行 **Ran 22 tests / OK**、rc=0，但上述目录均有残留；保留沙箱
还看到 `.json` / `.json.bak` 快照、`hello.txt` 与 `auto_approve.log`。
`run_case` 的 detail 只打印 `leftovers[-3:]`，曾让人误以为只有后三类，
列出 sandbox 后确认五类都存在。预检日志 `r173-preprobe.log`，1069 B，
SHA256 `8421C87D6F1C4A3C390439509590C2AB6FEB69D3E77F454E71059D9D1C8B089C`。

`superagent_tui_test.py` 的 `xlly-superagent-tui-*` 已有单独 `atexit`，
不在本 case。产品 `xlly_superagent_<pid>.txt` 是审批写入的副作用文件，
未纳入删除断言，也未修改产品行为。

## 2. 并行调度假绿事故（必须保留）

R172 的并行 main 初版在串行分支误写：

```python
for name in serial:
    results[name] = execute(name)
```

而 `execute()` 返回 `(name, (ok, detail))`。汇总时实际执行：

```python
ok, detail = results[name]   # ok=name（非空字符串恒真）
```

因此所有**串行 case**（handoff、lesson、ssa、badpy、cov，以及 R173 加入的
superagent）无论真实结果如何都显示 `ok`，并在失败时不计入 failures。
并行 future 分支 `name, result = future.result()` 则是正确的。

事故暴露于 R173：单独 `run_case` 三次均因 superagent 残留返回 False，
完整 main 却连续显示 59/59。临时诊断在 `execute()` 内记录到
`result=(False, ...)`，最终仍打印 ok，才定位到结果结构被多包了一层。
修复为：

```python
for name in serial:
    case_name, result = execute(name)
    results[case_name] = result
```

并加注释禁止再次把 `(name, result)` 直接存入 `results[name]`。

**对 R172 证据的影响**：R172 的三次“并行 58/58”和最终 QUICK 577/577
不能作为全部 case 真实通过的充分证据，因为 6 个串行 case 的结果被假绿
覆盖。R172 各串行套件的独立运行证据仍有效，但完整聚合结论必须由修复
调度器后的 R173 全量重新证明。首跑超时与治理记录保留。

## 3. 有效 RED：1/59

修复调度后、修改 superagent 清理前，运行完整 59 case：

```text
FAIL superagent_runtime_all_dirs ... leftovers=[...xlly-sr-tool...,
  ...xlly-sr-snapdir..., ...xlly-sr-close...]
1/59 项失败
R173_VALID_RED_EXIT=1
```

其余 58 个真实 case 通过。日志 `r173-data-roots-red-valid.log`，4056 B，
SHA256：

```text
8AB4A881C165A5F3BF688336E2D0CAAF669793AB388269039B3A7D08F495D599
```

此前的 `r173-data-roots-red.log` / `red2.log` 是调度 bug 下的假绿，
不得作为 RED 或 GREEN 证据。

## 4. 最小修复与 GREEN

`test_superagent_runtime.py`：

- 模块根注册 `rmtree_report + close_quiet`；
- `make_runtime()` 只在实际创建默认快照目录时注册；显式传入的目录由各
  测试自己注册，避免重复登记；
- `sr-tool` / `sr-snapdir` / `sr-close` 创建后立即注册。

未改 R170 的有界等待、审批状态、12 会话完成或 danger 调用断言。

真实完整清理回归：

| 日志 | 耗时 | 结果 |
|---|---:|---|
| `r173-data-roots-green1.log` | 约 41s | 59/59 rc=0 |
| `r173-data-roots-green2.log` | 42.8s | 59/59 rc=0 |
| `r173-data-roots-green3.log` | 41.3s | 59/59 rc=0 |

green1 为 2942 B，SHA256
`7D396BB134B73318EE458541AC48D51B49C933D726A76D31FB474C0B8E0CB855`。
三次均无 `[tmpclean] rmtree` 失败输出。

## 5. 正负例与套件回归

调度负例分别注入：

- 串行 `superagent_runtime_all_dirs` 失败；
- 并行 `token_meta_data` 失败。

两次均 **rc=1**、目标 `FAIL` 与详情可见、其他 case 无误报、59 行顺序与
`CASES` 一致。说明两个执行分支的失败都能传到最终汇总。

`python tests/test_superagent_runtime.py`：**Ran 22 tests / OK**，日志
`r173-superagent-full.log`，4663 B，SHA256
`B57805F92AFF199C6144A46BF493B3A6221CA7A569B6F98613800949C8FCCB63`。

HITL 单例通过正确的 `PYTHONPATH=tests` + `python -m unittest
test_superagent_runtime.ConcurrencyHitlTestCase...` 运行：
**Ran 1 test / OK**，日志 `r173-hitl-valid.log`，705 B，SHA256
`3B2F65310BD969B17BE3D871A8977397BEF2B5CB0E658493082883D57CF0A489`。
先前误用 `tests.test_superagent_runtime` 的一次 0 秒 import error 已识别，
不计为产品测试失败。

py_compile（audit/superagent/_tmpclean）与 CRLF 感知 diff-check 均 0。

## 6. 记账与边界

- 累计修复模块根 **50 个**（49 + superagent）；
- 已覆盖模块根 **53 个**（52 + superagent）；
- 清理回归 **59 case**：3 探针 + 53 模块根 + lesson + cost +
  git_diff_route。
- 本 case 把 superagent 模块根与 4 类局部目录合并检查，不另增 case。
- 产品 `xlly_superagent_<pid>.txt`、其他 atomic_/zone_ 局部目录、cot
  独立连接、服务端 history_db 关停仍未处理；T823 未完成。
- 未做三平台真机/安装包、FULL、干净树；无 API/UI/i18n/依赖变化。

## 7. 完整 QUICK：修正后 577/577

R173 最终字节状态 QUICK **577/577 rc=0**：`ok=true / total=577 /
unique=577 / bad=0`，控制台 577 行与 JSON 顺序一致。日志
`r173-quick577.log`，181688 B，SHA256：

```text
C563C350744BD612019B3060E2569D5DE69503B6120171F5EB5C71C172B52385
```

重点耗时：清理回归 **75.7s**、superagent 10.7s、static 111.7s（150s
预算内）、audit_cli 92.4s、handoff 13.5s，均 rc=0。

聚合器没有保留清理套件的逐 case stdout（只保留耗时摘要），所以没有从
QUICK 日志声称看到 59 行；逐 case 证据来自同代码版本三次独立完整运行
59/59，以及串行/并行两个失败注入负例。R172 的 AC212.4 也由这次修正版
全量与上述独立证据重新满足，原假绿历史仍保留。
