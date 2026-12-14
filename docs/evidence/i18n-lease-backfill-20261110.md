# lease 租约 key 补齐 + 三条同值漏译修复（2026-11-10）

- 生成时间：2026-11-10 08:37:11  HEAD `01bca50`
- 前置检查：`git status --short -- xlly_harness/i18n.py xlly_harness/i18n_data` 与 `git diff` 均为空，确认无他人未提交改动后才动手。
- 改动约束：只新增 key，只改三条已存在值；无删除、无重排。

## 1. lease.* 全族补齐

- 新增 key：**17 个**（严格取 `core/session_lease.py` AST 中的完整字面量，未自创）
- 落盘位置：`i18n._MESSAGES`（zh/en）+ 8 个 `i18n_data/{ja,ko,es,fr,de,ru,pt,zh_tw}.py`，共 10 语种。
- 每个 key 的占位符与调用点实参逐一核对；`t()` 全语种实渲染无缺参、无残留花括号。

| # | key | 语种数 |
| ---: | --- | ---: |
| 1 | `lease.acquired` | 10 |
| 2 | `lease.denied.held` | 10 |
| 3 | `lease.error.bad_args` | 10 |
| 4 | `lease.error.busy` | 10 |
| 5 | `lease.error.clock` | 10 |
| 6 | `lease.error.corrupt` | 10 |
| 7 | `lease.error.expired` | 10 |
| 8 | `lease.error.fenced` | 10 |
| 9 | `lease.error.lost` | 10 |
| 10 | `lease.error.not_owner` | 10 |
| 11 | `lease.error.released` | 10 |
| 12 | `lease.error.write` | 10 |
| 13 | `lease.released` | 10 |
| 14 | `lease.renewed` | 10 |
| 15 | `lease.taken_over` | 10 |
| 16 | `lease.taken_over.needs_confirmation` | 10 |
| 17 | `lease.write_allowed` | 10 |

## 2. 三条同值漏译修复

| key | 改前 ja | 改后 ja | 改前 ko | 改后 ko |
| --- | --- | --- | --- | --- |
| `monitor.col.tokens` | `token` | `トークン` | `token` | `토큰` |
| `monitor.kind.token` | `token` | `トークン` | `token` | `토큰` |
| `monitor.event.token` | `+{n:,} token` | `+{n:,} トークン` | `+{n:,} token` | `+{n:,} 토큰` |

## 3. 校验器实测（`python -m xlly_harness.i18n_registry`）

| 指标 | 实测 |
| --- | --- |
| 已注册 key | 516 |
| 新增 key（本轮） | 17 |
| 预设语种 | 10 |
| ② 缺翻译数 | **0** |
| ② 语种缺失数（有缺口的语种） | **0** |
| ④ 占位符不一致数 | **0** |
| ③ 疑似漏译数 | **0** |
| ① 页面中文硬编码（与本次资源改动无关） | 2311 条 |

> ③ 的口径说明：当前规则是「所有语种逐字相同」或「en 仍含中文」，因此**不会**
> 捕获 ja/ko 只与 en 相同的混合型漏译（本轮三条正是由 L14 审计的规则发现）。
> 如需把该规则收紧为「非 zh 语种值等于 en」，属于新增判据，本轮未擅自改动。

## 4. 门禁与测试

- `python -m compileall -q xlly_harness/i18n.py xlly_harness/i18n_data` → 退出码 0
- `python tests/server_i18n_guard_test.py` → 退出码 0（A 段 0 命中；B 段覆盖/占位符/负向注入全过）
- `python tests/session_lease_test.py` → 12 tests OK
- `python tests/subagent_lease_test.py` → 全部通过
- `python tests/tui_i18n_test.py` → 全部通过
- `python tests/i18n_registry_test.py` → 退出码 1，唯一红项为 ① 存量页面硬编码（设计如此，非本次资源改动引入）

## 5. 改动文件

| 文件 | +/- |
| --- | --- |
| `xlly_harness/i18n.py` | +18 / -0 |
| `xlly_harness/i18n_data/de.py` | +18 / -0 |
| `xlly_harness/i18n_data/es.py` | +18 / -0 |
| `xlly_harness/i18n_data/fr.py` | +18 / -0 |
| `xlly_harness/i18n_data/ja.py` | +21 / -3 |
| `xlly_harness/i18n_data/ko.py` | +21 / -3 |
| `xlly_harness/i18n_data/pt.py` | +18 / -0 |
| `xlly_harness/i18n_data/ru.py` | +18 / -0 |
| `xlly_harness/i18n_data/zh_tw.py` | +18 / -0 |

**未动**：`core/session_lease.py`、`tests/run_quick.py`、门禁基线、L14 其余结论（6701 条待确认 / 约 3300 处字面量 / 3 处本地副本）。

## 6. 哈希

- `xlly_harness/i18n.py` sha256[:16]=`0b95573de5627407`
- `xlly_harness/i18n_data/ja.py` sha256[:16]=`762b101899378783`
- `xlly_harness/i18n_data/ko.py` sha256[:16]=`b478d9dff3a48a95`
- `xlly_harness/i18n_data/es.py` sha256[:16]=`4fbe15313a7de5c7`
- `xlly_harness/i18n_data/fr.py` sha256[:16]=`371d16cfcaa5ffde`
- `xlly_harness/i18n_data/de.py` sha256[:16]=`b755f26d0c069e89`
- `xlly_harness/i18n_data/ru.py` sha256[:16]=`f1defc7e6c583bad`
- `xlly_harness/i18n_data/pt.py` sha256[:16]=`f89b169bbc8218bf`
- `xlly_harness/i18n_data/zh_tw.py` sha256[:16]=`2af154f380e19174`

