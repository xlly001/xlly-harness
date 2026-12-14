# R149 文档链接与裸行号清理 · 验证记录（2026-12-08）

> 范围：根仓 `scripts/check_docs.py`、`.trae/specs` 与扫描面内相关文档。
> 工作树同时存在其他并行线改动；以下是当前工作树实测，不是隔离提交树证据。
> 子仓 HEAD：`455dd3a0`；SaaS HEAD：`6b7332e`；根仓 HEAD：`360cb39`。
> 解释器：系统 Python 3.12.10（`C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe`）。

## 1. 有效 RED

命令：

```powershell
python scripts/check_docs.py --selftest
```

修复前实际输出（摘录）：

```text
[selftest][FAIL] 仓库内 file:// URI 不应误报：['[!!] docs\\uri.md 断链 -> file:///C:/.../target%20file.md', '[!!] docs\\uri.md 越根相对链接 -> file:///C:/.../target%20file.md（解析到 C:Users...，超出仓库根 ...）']
[selftest][FAIL] file:// URI 不得再产生伪越根：...
[selftest] 2 项失败
RED_EXIT=1
```

第一轮 URI 解析修复后，自测又暴露 `%TEMP%` 短路径与目标长路径不一致导致的伪越根；
随后 `_repo_root` 也统一 `resolve()`。最终自测覆盖：

- 日期工作区排除与普通文档照扫；
- 普通文档裸行号统计不变；
- 仓库内含空格/百分号编码的本地 `file://` URI 通过；
- 缺失 URI 只报断链，不产生伪越根；
- 仓库外 URI 仍报越根。

## 2. 最终文档门禁

在 `C:\xlly\xlly-portable` 执行：

```powershell
python scripts/check_docs.py --selftest
python scripts/check_docs.py --strict
python scripts/check_docs.py --bare-lines
python scripts/check_docs.py --historical-links
python -m py_compile scripts/check_docs.py
```

最终结果：

```text
[selftest] PASS：日期工作区（精确/带后缀）整片排除，普通文档照扫，裸行号统计未受影响
EXIT=0

[*] 文档根：C:\xlly\xlly-portable（过期阈值 90 天）
[ok] 文档健康：无断链、无写死路径、无 0 字节/过期问题、无新增裸行号
EXIT=0

[ok] 裸行号引用：0 处新增（基线制，只降不升）
EXIT=0

[ok] 历史文档断链：0 条新增（基线 0 条，上限 0）
EXIT=0

py_compile EXIT=0
```

`docs/spec-ledger/bare-lines-baseline.json` 未修改，`cap=1393` 未提高。
最终 `r149-docs-strict.log` 的 SHA256 见本文 §6；原始 `.log` 被 `.gitignore`
忽略，本 Markdown 代码块是可入库的输出副本。

## 3. 版本与台账

```text
根仓 python scripts/check_version.py
[*] 校验根：C:\xlly\xlly-portable（pyproject 唯一源）
[ok] 全部版本位一致
EXIT=0

harness python scripts/check_version.py
[*] 校验 harness 根：C:\xlly\xlly-portable\xlly-harness（pyproject 唯一源）
[ok] 全部版本位一致（4 字面量位 + 3 派生位 + 发布说明 + 证据文档）
EXIT=0
```

`python scripts/spec_ledger.py --check` 初次在收尾前正确指出
`T810–T812` 的 claim 仍为 `landed=false`、实际任务已存在；改为 `landed: true`
后复跑。最终结果见 §6。既有 R136.44 与 67 个旧 T 号重复仍在显式基线内，
R149 未新增撞号；既有跨文件同号异题只作信息项。

## 4. `xlly.bat --version` 冒烟与环境边界

最初在 `%TEMP%` 新建 XLLY_DATA 时，便携 Python 在 `config.py` 创建
`sessions` 目录处得到 `PermissionError [WinError 5]`。进一步对照：

- PowerShell 可在同一临时根创建子目录；
- 系统 Python 可创建文件和目录；
- 便携 Python 对 `%TEMP%`、`C:\Temp`、用户主目录等工作区外位置均被拒绝；
- 便携 Python 写 `C:\xlly\xlly-portable\runtime\tmp` 成功；
- 直接调用 Win32 `CreateDirectoryW` 也返回 0 / last error 5。

因此该现象发生在当前执行环境对便携解释器的工作区外写入限制，不能归因于
`xlly.bat` 参数或 `config.py` 的目录创建逻辑。没有为此修改运行时代码。

最终有效对照（工作区内隔离数据根）：

```text
XLLY 0.46.0
BAT_CASE_EXIT=0 SESSIONS=True JOBS=True PLUGINS=True
```

临时根失败日志仍保留为 `r149-portable-temp-denied.log`；批处理成功日志为
`r149-bat-workspace-version.log`。本记录不声称“不可写数据根已有友好诊断”，
也不声称任意 `%TEMP%` 都能由便携运行时写入。

## 5. 取证过程中的两次命令错误（不作为产品失败）

1. 首轮 PowerShell 批量函数误用自动变量 `$args`，参数没有传给 Python，
   五次进入 REPL。相关输出已由显式参数重跑覆盖，未计入通过证据。
2. 一次在 harness 根执行 `python -m py_compile scripts/check_docs.py`，
   但该文件属于根仓，得到 `No such file or directory` / EXIT=1。随后在
   `C:\xlly\xlly-portable` 对正确路径重跑，EXIT=0。
3. 新建本证据前，CI 链接因目标文件尚不存在被 strict 报 1 项断链；创建本文件
   后复跑，最终以 §2 的绿结果为准。没有通过删除链接或加豁免消除该项。

## 6. 最终复验与日志哈希

最终复跑（AC 改为可扫描的列表体例后）：

```text
spec_ledger.py --write   EXIT=0
LEDGER.json AC191_ROWS=10：AC191 主标题 + AC191.1–AC191.9
spec_ledger.py --check   EXIT=0
check_docs.py --strict   EXIT=0
check_docs.py --bare-lines EXIT=0
check_version.py（根 / harness） EXIT=0 / EXIT=0
py_compile check_docs.py spec_ledger.py EXIT=0
git diff --check（本线脚本与两份状态文档） EXIT=0
```

普通文档裸行号实测 **1388 处 / 86 文件**（不含文件级豁免的自动台账），
基线合计 1393、cap=1393。`LEDGER.md` 的豁免由生成器常量
`LEDGER_BARE_LINES_NOTE` 输出，`--check` 自检确认该常量存在于渲染结果。

原始 `.log` 的 SHA256：

| 日志 | SHA256 |
|---|---|
| `r149-docs-selftest.log` | `5CA6A847B438E6290B16089E4EA0926F72F70789085751E75DD8B8B42F0629F5` |
| `r149-docs-strict.log` | `F7CA35D64618A4D301AD0BAAC83EA006190FE2795B78ABE05382E020D4DD58D6` |
| `r149-docs-bare-lines.log` | `DF268347E507CF7C65A82B799777F5E119C2A4334D07CDC94CBE9B34F893043A` |
| `r149-docs-historical-links.log` | `A9887EBFCD64043A935924AAA845C4FA3CCC6AB18A20D99822F2C634CBE863E5` |
| `r149-root-version.log` | `F8D1511213478F11CF75BABFB38290A65AF80D7D49D8436DDD09D2BA8BB14EF3` |
| `r149-harness-version.log` | `B1BAB10006824B436D52278A3E1D83B9E1F7F4F8110F48D7F615870D7A5AC49B` |
| `r149-ledger-check.log` | `F8BB586FBC2EDD4AFCB9AC11B1C61BFD054D71CE57ACAD84C8746E745F722E45` |
| `r149-bat-workspace-version.log` | `65FB2D28F583BE88A2DD176EB109D634E56C2845612327C62F01C7E02E21A758` |
| `r149-portable-temp-denied.log` | `BF9EBFACCE4D82762520F982ED4FBD7459C47D51E4065E9F7B5B6BC7D1E06434` |
| `r149-structure.log` | `08A145D3E35FD52535BA7EF0776E65000BBE518BFE00DDD703F3824A5F3AAFF8` |

**结构门仍红，不能写成全门禁通过**：`check_structure.py` EXIT=1，报告
根目录 `.scnet-tmp`、`plugins`、`xlly-dbg*`、`xlly-flood-measure-*` 与
harness 顶层 `probe-data-*`、`xlly-badpy-*`、`xlly-cov-*`、`xlly-ssa-*`
等 **16 项**未登记/临时形态。它们是当前共享工作树中的并行/历史产物，
本线未创建、未删除、未迁移，也未放宽白名单；需由对应 owner 核对后清理或登记。

## 7. 未验证 / 不声称

- 未重跑完整 QUICK；R148 的 575 过 / 1 红仍是最近一次全量结果，唯一已知红为
  `tool_scheduler_test` 与 R143-L1 的 append_file 风险登记冲突。
- 未修改调度器测试、L1 风险表或风险等级，不替 owner 裁决。
- 未在 Linux、macOS、Termux 真机执行；未重建三平台安装包。
- 未新增用户可见界面文案，无 i18n key 变更；未新增第三方依赖或平台分支。
- 未执行 push、tag、历史改写、文件版本删除或 Git 节点删除。
