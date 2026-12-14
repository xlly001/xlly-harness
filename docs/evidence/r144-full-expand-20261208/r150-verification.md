# R150 审计/覆盖探针临时根清理 · 验证记录（2026-12-08）

> 工作树并行状态，不是锁定提交树。子仓 HEAD：`455dd3a0`；根仓 HEAD：`360cb39`。
> 解释器：系统 Python 3.12.10。未执行 Git 提交、push、tag 或历史改写。

## 1. 有效复现（修复前）

把 `TMP` / `TEMP` / `TMPDIR` 指向 `runtime/tmp` 下的独立观察目录，
再运行真实探针。目录集合由 PowerShell 在运行前后直接枚举。

### 1.1 静态审计

命令：

```powershell
python tests/static_scan_guard_test.py
```

结果：

```text
STATIC_RC=0 BEFORE=0 AFTER=2
LEAK_DIR=xlly-badpy-067qw6uz
LEAK_DIR=xlly-ssa-57_1rpaj
静态扫描守卫测试全部通过
```

原始输出：`r150-static-before.log`。

### 1.2 覆盖率探针

直接调用真实函数，避免整套 code_budget 的其他扫描影响判断：

```powershell
python -c "import tests.code_budget_test as m; ok,cov,env=m.coverage_gate(); ..."
```

结果：

```text
COV_RC=0 BEFORE=0 AFTER=1
LEAK_DIR=xlly-cov-94zv6vhg
COVERAGE_OK True ENV_EXEMPT False FILES 110
```

原始输出：`r150-cov-before.log`。

## 2. 新回归先 RED

新增 `tests/audit_tmp_cleanup_test.py`，每个 case 使用独立沙箱与子进程，
运行真实静态审计或覆盖探针，再检查对应 prefix 的目录是否仍存在。

修复前：

```text
FAIL ssa 临时目录已删净
     rc=0 leftovers=[...xlly-ssa-wgk_h21t]
FAIL badpy 临时目录已删净
     rc=0 leftovers=[...xlly-badpy-v0bbmw3c]
FAIL cov 临时目录已删净
     rc=0 leftovers=[...xlly-cov-4ofx1rgu]

3/3 项失败
RED_EXIT=1
```

这证明测试能区分“子进程功能成功”与“临时目录已清理”，不是恒绿源码断言。
原始输出：`r150-audit-cleanup-red.log`。

## 3. 修复后 GREEN

三处均只把原有主体放入 `try/finally`，未改审计判据、基线或返回结构：

- `static_scan_guard_test.py` 的 `_d2`（`xlly-ssa-*`）；
- `static_scan_guard_test.py` 的 `_d3`（`xlly-badpy-*`）；
- `code_budget_test.coverage_gate()` 的 `d`（`xlly-cov-*`）。

最终实现使用 `_tmpclean.track` 登记、`rmtree_report` 在 `finally` 删除，
并在两个套件返回前调用 `assert_removed(check)`；因此删除失败会留下 stderr
且产生一条失败断言，而不是被 `ignore_errors=True` 静默吞掉。

复跑同一新套件：

```text
ok   ssa 临时目录已删净
ok   badpy 临时目录已删净
ok   cov 临时目录已删净

审计探针临时目录清理：3/3 通过
SCRIPT_FINAL_EXIT=0
```

原始输出：`r150-audit-cleanup-green.log`、`r150-audit-script-final.log`。

原套件复验：

- `python tests/static_scan_guard_test.py`：EXIT=0，无新增判据失败；
- `python tests/code_budget_test.py`：EXIT=0；print 基线 169、未绑定
  `_qnote` 0、quiet 遮蔽 0、覆盖率探针完成、覆盖 110 模块。
  日志 `r150-code-budget.log`。

## 4. 清单与 unittest 入口

`run_quick.py` 已登记 `audit_tmp_cleanup_test.py`：

```text
manifest_test: QUICK=577 FULL=9
manifest_test EXIT=0
gen_ai_docs --write EXIT=0
ai_docs_test EXIT=0
```

`FACTS.md` 已由生成器重写为 QUICK 577 + FULL 9。

`python -m unittest tests.audit_tmp_cleanup_test` 最初得到 `Ran 0 tests` /
EXIT=5；随后增加与其他脚本型套件一致的 `load_tests` 拒绝逻辑。最终：

```text
UNITTEST_REJECT_EXIT=2
本文件必须脚本执行：python tests/audit_tmp_cleanup_test.py
```

直接脚本运行仍 EXIT=0。

## 5. 结构门与清理边界

读取并核对了三个历史目录的内容：

- `xlly-ssa-sy421x1p/sample.py`：静默写失败样本；
- `xlly-badpy-vvfkebz4/broken.py`：故意语法错误样本；
- `xlly-cov-witbtecf/cov_probe.py`：覆盖率最小探针。

它们通过删除工具移入 Windows 回收站（可恢复，非永久删除）。
结构门前后：

```text
修复前：结构违规 16 项（root 12 + harness 4）
修复后：结构违规 13 项（root 12 + harness 1）
STRUCTURE_AFTER_EXIT=1
```

剩余项未处理：

- `.scnet-tmp`：已知含 SSH 私钥/脚本，不读取、不复制、不清理；
- `plugins`：可能是真实插件目录，需 owner 核对；
- 5 个 `xlly-dbg*` 与 5 个 `xlly-flood-measure-*`：疑似旧调试数据，
  含 `secrets.toml` 空模板及目录，未证明无价值，未删除；
- `probe-data-z8vq5pdt`：空目录，来源未确认，未删除。

没有修改根/harness 白名单。完整剩余清单见 `r150-structure-after.log`。

## 6b. R151 完整 QUICK 首跑与超时修正

首跑命令：

```powershell
python tests/run_quick.py --json
```

原始输出：`r151-quick577.log`（含末尾 JSON 与 `QUICK577_EXIT=1`）。
JSON 从首个 `{\n  "ok": false` 开始，用 `JSONDecoder.raw_decode` 解析；
字段为 `total` / `suites`，不是 `results`。实际统计：

```text
total 577
rows 577
passed 575
bad 2
BAD ('audit_tmp_cleanup_test.py', 124, '超时（>120s），已杀进程树')
BAD ('tool_scheduler_test.py', 1, 'tool_scheduler_test.py 耗时 2.0s（退出码 1）')
```

`tool_scheduler` 仍是 R143-L1 后 append_file 已登记 caution、旧测试却要求
“未登记 + critical”的既有冲突，本批未改风险表或断言。

新回归超时的根因是 `ssa` 与 `badpy` 两个 case 各运行一次完整
`static_scan_guard_test.py`，两遍约 95 秒的全仓扫描叠加，并非清理失败。
修复：抽取 `write_shape_sample()` / `parse_failure_sample()`，全仓
`write_shape_gaps()`、真实仓库 `parse_failed` 汇总与其他静态检查仍在
`main()`；`audit_tmp_cleanup_test` 直接调用两个样本函数。

复验：

```text
audit_tmp_cleanup_test.py  1.19s  EXIT=0  3/3 通过
static_scan_guard_test.py  95.6s（QUICK 内）EXIT=0；随后单跑 EXIT=0
code_budget_test.py         7.1s（QUICK 内）EXIT=0；随后单跑 EXIT=0
```

日志：`r151-audit-cleanup-fast.log`、`r151-static-final.log`、
`r151-code-budget-final.log`。未做第二次完整 577 套 QUICK，因此不能声称
全量只剩 tool_scheduler 或已经全绿。

## 7. 未验证 / 不能声称

- 未做超时修复后的第二次完整 577 套 QUICK；不能声称全量转绿。R148 的
  `tool_scheduler_test` 冲突仍待 L1/调度 owner 裁决。
- 未在 Linux、macOS、Termux 真机运行；未重建三平台安装包。
- `rmtree_report` 不保证 Windows 句柄被占用时必删成功；本批验证的是
  当前环境下正常路径、`finally` 接线与 `assert_removed` 独立探针，
  不承诺所有异常/句柄场景零残留。
- 未改 Agent 运行时、CLI/TUI/WebUI、协议、配置默认值或工具实现；
  无新增用户可见界面文案、i18n key、第三方依赖。
- 未执行 push、tag、历史改写或 Git 版本节点删除。
