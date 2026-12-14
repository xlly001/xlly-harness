# R152 调度器事实迁移与 QUICK 577/577 · 验证记录（2026-12-08）

> 范围：`tool_scheduler_test.py` 过时登记事实迁移、相关安全回归、第二次完整 QUICK。
> 环境：Windows，系统 Python 3.12.10；子仓 HEAD `455dd3a0`，根仓 HEAD `360cb39`。
> **当前共享工作树实测，不是隔离提交树；未执行 commit / push / tag。**

## 1. 冲突复核

迁移前实测：

```text
python tests/tool_scheduler_test.py
SCHED_BEFORE=1
[ok] append_file 未登记 → 需审批（偏保守）
[!!] append_file 的登记事实可独立复核  (True, 'caution')
```

`tool_risk_coverage_test.py`：

```text
PASS 运行时工具 100% 已登记（604 个）
PASS 风险表等级都合法
PASS 每条登记都写了依据
PASS 只读表与风险表无重叠
PASS 只读条目确实进了 READONLY_TOOLS
PASS 风险条目确实进了 TOOL_RISK
PASS 只读条目没有被塞进风险表
PASS 别名与基名同级

9 项检查，0 项失败；EXIT=0
```

R143.7 / T781–T786 已明确：补登记按真实能力进行，「未登记 = critical」默认不变，
终态未登记 297→0。`tool_risk_data.RISK_TOOLS` 中 `append_file` 为
`("caution", "追加写文件")`。因此旧测试要求“未登记 + critical”属于前提过期。

本批未改：

- `xlly_harness/agent/tool_scheduler.py`
- `xlly_harness/safety/permission.py`
- `xlly_harness/safety/classifier.py`
- `xlly_harness/safety/tool_risk_data.py`

只改 `tests/tool_scheduler_test.py` 的登记事实与描述。

## 2. 迁移后的安全断言

```text
[ok] append_file 已登记 caution，auto 仍需审批
[ok] append_file manual 仍需审批
[ok] append_file full 仍串行保序（不因已登记而并行）
[ok] 真正未登记工具仍为 critical + 需审批
[ok] 未登记的 read_xxx 不因前缀获得并行资格
[ok] append_file 全部走审批类（已登记 caution，auto 仍预审）
[ok] 审批预审覆盖三个写调用
[ok] 文件行序 == 请求序
[ok] 结果顺序 == 请求序
```

结果：

```text
tool_scheduler_test.py EXIT=0，全部通过（离线）
python -m unittest xlly_harness.tests.tool_risk_triage_test
Ran 10 tests in 0.125s
OK，EXIT=0
permission_matrix_test.py EXIT=0
```

一次 `tool_risk_triage_test.py` EXIT=2 是把包内文件误当 `tests/` 顶层脚本且未用
unittest 调用，日志为 `can't open file ...\tests\tool_risk_triage_test.py`；
改用上节正确命令后通过，不是产品/测试断言失败。

## 3. 第二次完整 QUICK

命令：

```powershell
python tests/run_quick.py --json
```

日志：`r152-quick577-final.log`，末尾另有 `QUICK577_FINAL_EXIT=0`。
日志 SHA256：

```text
FCFCB024A837E626923E6F80329F72A422766875EDAF15E8DF2BAA3EE400C254
```

解析方法（PowerShell 中调用 Python；JSON 前有大量套件输出，不能直接 `json.load` 整份）：

```python
import json
from pathlib import Path
s = Path("r152-quick577-final.log").read_text(encoding="utf-8", errors="replace")
start = s.find('{\n  "ok": true')
d, end = json.JSONDecoder().raw_decode(s[start:])
rows = d["suites"]
bad = [(r["suite"], r["rc"]) for r in rows if r["rc"] != 0]
print(d["ok"], d["total"], len(rows), bad, d["timeout"])
```

实测：

```text
ok True
total 577
rows 577
bad []
timeout 120.0
offline False
############ 全部测试通过 ############
QUICK577_FINAL_EXIT=0
```

重点套件：

| 套件 | 耗时 | rc |
|---|---:|---:|
| `audit_tmp_cleanup_test.py` | 1.5s | 0 |
| `tool_scheduler_test.py` | 2.0s | 0 |
| `static_scan_guard_test.py` | 62.9s | 0 |
| `code_budget_test.py` | 5.7s | 0 |
| `audit_cli_test.py` | 109.9s | 0 |

`audit_cli_test` 距 120s 上限仅约 10s，已登记为性能观察项；未提高超时。

## 4. 不能外推的结论

- 这不是隔离提交树：工作树含多条并行线未提交改动。
- 这只是 QUICK，不含 FULL 的真实模型/付费链路。
- 未在 Linux、macOS、Termux 真机运行，未重建三平台安装包。
- 结构门仍有 13 项；`runtime/tmp` 观察器还报告多套测试的隔离目录残留，
  未在本批扩大清理或声称这些观察项已解决。
- 无运行时/界面/协议/配置/依赖/i18n 变更，因此本批本身不需要重新打包；
  正式发布仍须按项目规则统一核对四端代码并重建、验证安装包。
