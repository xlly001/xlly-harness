# R144 工具结果展开修复 · 证据索引（2026-12-08）

> **后续 R176（2026-12-12）**：`agents_lang_caps` 模块根/dev 根与
> `agents_lang_reliable` 模块根完成 **3/63 RED → 63/63 GREEN**；其中
> `arch_cli_data` 的 RED 是 rc=1、无残留的并发资源竞争，单跑通过后与
> caps 一并串行化，没有伪装成目录泄漏。累计修复模块根 52、覆盖 55、
> 清理回归 63 case。最终 QUICK **577/577 rc=0**，日志 181016 B、SHA256
> `E81C459FA8A7EDB7DCCBF6775ECE9307DDE7EAD708969D579853EC2B02FE779C`，
> 清理套件 84.2s。`handoff_security` 的真实固定便携根尚未有效扫描，
> discovery/task_result 留 R177。见
> [r176-agents-lang-roots.md](r176-agents-lang-roots.md)。

> **后续 R175（2026-12-12）**：`history_db.close()` 补齐独立连接生命周期，
> 接入标准 `_serve_shutdown`；ASGI finally 改为复用完整关停。WAL 先
> 17/22 RED → **23/23 GREEN**，真实 shutdown 行为与 ASGI 契约通过，
> 12 个相关套件 EXIT=0；最终 QUICK **577/577 rc=0**，日志 SHA256
> `3E0F492FCF09264DA8A4D1B4EF3763D10F5887B7A8893B0ED148BF3CA018942B`。
> 未做 uvicorn 进程级 E2E/三平台验收。见
> [r175-history-shutdown.md](r175-history-shutdown.md)。

> **后续 R174（2026-12-12）**：`atomic_*` / `zone_*` 原有 finally 经真实
> 子进程验证有效，新增两个独立 case 后 **61/61 GREEN**；只增加覆盖，
> 不计模块根修复。最终 QUICK **577/577 rc=0**、清理 72.0s，日志 SHA256
> `6A2ED9039685A4117CA64C8F367D98253F4E4B575F5B3750E7EF75562C426643`。见
> [r174-guard-local-dirs.md](r174-guard-local-dirs.md)。

> **后续 R173（2026-12-12）**：superagent 模块根与四类 `xlly-sr-*` 目录
> 完成有效 **1/59 RED → 59/59 GREEN**，superagent 22/22、HITL OK。
> 同时修复 R172 并行调度串行分支 `ok=name` 恒真导致的假绿；并行/串行
> 失败注入均通过。R172 并行/QUICK 全绿不再作为充分证据，AC212.4 重开。
> 累计修复模块根 50、覆盖 53；修正调度后的 QUICK **577/577 rc=0**，
> 清理 75.7s，日志 SHA256
> `C563C350744BD612019B3060E2569D5DE69503B6120171F5EB5C71C172B52385`。见
> [r173-superagent-roots.md](r173-superagent-roots.md)。

> **后续 R172（2026-12-12）**：`test_event_bus` / `longterm_memory` /
> `agents_lang_handoff` / `run_single_test` 完成 4/58 RED → **58/58 GREEN**；
> handoff 的 `history.db` 独立连接在删根前关闭，`event_bus_test` 原有
> teardown 经 20 项真实测试有效。累计修复模块根 49 个、覆盖 52 个；
> 清理套件改 4 worker 有界并发后 QUICK 中 57.4s，表面 **577/577 rc=0**；
> 后发现串行分支假绿，该全绿不再作为充分证据，首跑 >120s 红点保留。
> 服务端关停未关闭 history_db 另记生产生命周期债务。见
> [r172-bus-handoff-roots.md](r172-bus-handoff-roots.md)。

> **后续 R171（2026-12-09）**：token_meta / context_pack /
> goal_selfdrive_helpers / adb_discovery / event_bus_backpressure 五个模块根
> 完成 5/53 RED → **53/53 GREEN**；events.db 独立常驻连接纳入
> `close_quiet()`。相关 12 套件 EXIT=0。见
> [r171-small-script-roots.md](r171-small-script-roots.md)。
> 累计修复模块根 45 个、已覆盖 47 个；R170+R171 合并 QUICK
> **577/577 rc=0**，日志 SHA256
> `F5B3B241CE786326477420E41485052B540B4D26039EA9F2A108269D3AAB3B9F`。

> **后续 R170（2026-12-09）**：HITL 用例由固定 0.12s 采样改为 5s 有界等待；
> 单例重复、22 项整套与 0.25s 受控延迟对照通过。旧窗口在受控实验中按预期
> 变红，但不据此宣称已定位 R169 首跑根因。见
> [r170-hitl-sampling.md](r170-hitl-sampling.md)。

> **后续 R169（2026-12-09）**：`event_journal` / `checkpoint_store` 原有
> teardown 经真实 `unittest.main` 验证有效，首次即 **48/48 GREEN**；已覆盖
> 模块根 42 个、累计修复仍 40 个。完整 QUICK 首跑 576/577（HITL 1 红），
> 编辑前复验 **577/577 rc=0**，见
> [r169-unittest-teardown-ok.md](r169-unittest-teardown-ok.md)。

> **后续 R168（2026-12-09）**：`atomic_write_guard` / `config_write_guard` /
> `json_read_guard` 三个模块根完成 3/46 RED → **46/46 GREEN**；完整 QUICK
> **577/577 rc=0**，见 [r168-guards-data-roots.md](r168-guards-data-roots.md)。
> 模块根累计 40 个；局部 atomic_/zone_ 与 unittest teardown 另批核实。

> **后续 R167（2026-12-09）**：`git_diff_route` 虽有 finally，但
> `ignore_errors=True` 未删掉只读 Git 对象；1/43 RED → **43/43 GREEN**，
> 完整 QUICK **577/577 rc=0**，见
> [r167-git-diff-route-cleanup.md](r167-git-diff-route-cleanup.md)。
> 模块根仍 37 个；只验证正常 main/finally 路径。

> **后续 R166（2026-12-09）**：`git_show` / `git_snapshot` 的模块根与局部
> 工作树完成 2/42 RED → **42/42 GREEN**；完整 QUICK **577/577 rc=0**，
> 见 [r166-git-show-snapshot.md](r166-git-show-snapshot.md)。
> 模块根累计 37 个；`git_diff_route` 的静默 `ignore_errors` 清理另列后续。

> **后续 R165（2026-12-09）**：`git_log` / `git_blame` / `git_diff` 的
> 模块根与全部局部临时仓库纳入清理；3/40 RED → **40/40 GREEN**。
> Windows 只读 `.git/objects` 由测试助手去写位后重试，非只读异常不吞。
> 完整 QUICK **577/577 rc=0**，见
> [r165-git-tmp-readonly.md](r165-git-tmp-readonly.md)。
> 模块根累计 35 个；其他 Git 家族与临时产物仍未完成。

> **后续 R164（2026-12-09）**：`lesson_lifecycle` 的特殊仓库内根与
> `cost_digest` 的两个局部目录完成 2/37 RED → **37/37 GREEN**；回归框架
> 支持沙箱内相对扫描根并拒绝越界。完整 QUICK **577/577 rc=0**，见
> [r164-lesson-digest-cleanup.md](r164-lesson-digest-cleanup.md)。
> 模块数据根仍累计 32 个；Git 局部工作树与其他家族未完成。

> **后续 R163（2026-12-09）**：`env_parse_guard` / `goal_provider_usage` /
> `vault_aead` / `trace_cli` / `sqlite_conn` 五个数据根完成 5/35 RED →
> **35/35 GREEN**；五套件本体通过，完整 QUICK **577/577 rc=0**。见
> [r163-five-data-roots.md](r163-five-data-roots.md)。
> T823 累计 32 个；`lesson_lifecycle` 日志句柄问题与局部输出目录另批处理。

> **后续 R162（2026-12-09）**：`learning_loop` / `learning_feedback` /
> `metering` / `resource_leak_guard` 四个数据根完成 4/30 RED →
> **30/30 GREEN**，无新增 EACCES；完整 QUICK **577/577 rc=0**，
> JSON 与控制台各 577、顺序一致。见
> [r162-learning4-data-roots.md](r162-learning4-data-roots.md)。
> T823 累计 27 个，但其他前缀、局部/异常路径与共享 `_Env` 仍未完成。

> **后续 R161（2026-12-09）**：`wal_checkpoint` / `goal_ledger_cli` /
> `render_shape` 三个非 arch 数据根完成 3/26 RED → **26/26 GREEN**。
> wal 的剩余 EACCES 定位到测试内 `with sqlite3.connect` 只读连接未关闭，
> 三处改 `contextlib.closing`，15/15 WAL 断言不变。完整 QUICK
> **577/577 rc=0**，见 [r161-nonarch-sqlite-read.md](r161-nonarch-sqlite-read.md)。
> T823 累计 23 个，但全项目仍未完成。

> **后续 R160（2026-12-09）**：catalog/fleet 收尾后，**14 个 arch 强制
> 数据根全部有真实进程外清理 case**，并新增 AST 覆盖棘轮（漏登记/prefix
> 漂移会红）。清理回归 **23/23**、完整 QUICK **577/577 rc=0**，见
> [r160-arch-ratchet.md](r160-arch-ratchet.md)。
> T823 全项目仍未完成；棘轮不覆盖非 arch、局部目录或共享 `_Env`。

> **后续 R159（2026-12-09）**：`arch_probe` / `arch_port` /
> `arch_port_multi` / `arch_xlly` 完成 4/21 RED → **21/21 GREEN**；
> 完整 QUICK **577/577 rc=0**。见
> [r159-arch5-data-roots.md](r159-arch5-data-roots.md)。
> T823 累计 18 个，家族棘轮仍未完成；平台模拟测试不是三平台真机验收。

> **后续 R158（2026-12-09）**：frugal / plan_execute / reflexion / union 四个
> arch 数据根完成 4/17 RED → 17/17 GREEN；reflexion 的 `episodic.db` 促使
> `close_quiet` 补通用 `sqlite_conn.close_all()`。完整 QUICK **577/577 rc=0**，
> 见 [r158-arch4-episodic-close.md](r158-arch4-episodic-close.md)。
> T823 累计 14 个，家族棘轮仍未完成。

> **后续 R157（2026-12-09）**：`arch_base` / `arch_cascade` / `arch_cli` /
> `arch_debate` 四个数据根完成 4/13 RED → 13/13 GREEN；`arch_cli` 暴露的
> `user_model.db` 长连接已补幂等 `close()`、服务关停接线与 WAL 回归
> （10/15 RED → 15/15 GREEN）。见 [r157-arch-user-model-close.md](r157-arch-user-model-close.md)。
> T823 仍未完成；覆盖本批的完整 QUICK 已核验 **577/577 rc=0**，
> JSON 与控制台 577 条耗时行一致，详见该记录。

> **后续 R156（2026-12-09）**：SaaS/DSH 路由严格对账由 17 处死调用降至
> **0**，新增 12/12 正负自测，SaaS run-all **14/14**；类型检查、Go
> test/vet 与隔离 Vite build 均 EXIT=0。见
> [r156-route-contract.md](r156-route-contract.md)。B1/B3/C 仅是入口或
> 候选死路由，未在本批删除或补页面。

> **R155 全量复验**：R153/R154 后完整 QUICK **577/577 rc=0**，
> `audit_tmp_cleanup` 6.2s；见 [r155-quick577-after-cleanup.md](r155-quick577-after-cleanup.md)。
> 其他临时根家族仍由 T823 跟进。

> **后续 R154（2026-12-08）**：`goal_budget_ledger` / `goal_reset` /
> `goal_timeline` 三个数据根也已修复；清理回归扩至 **9 case，9/9 GREEN**，
> 见 [r154-goal-data-roots.md](r154-goal-data-roots.md)。T823 家族棘轮仍继续。

> **后续 R153（2026-12-08）**：`goal_state` / `mode_api` / `engine_lock` 三个
> 私有数据根已接 atexit 清理；`audit_tmp_cleanup_test` 扩为 6 case，
> 3/6 RED → 6/6 GREEN，见 [r153-data-root-cleanup.md](r153-data-root-cleanup.md)。
> 146 个“未见清理标记”仅为启发式候选，T823 继续逐族核实。

> **后续 R150（2026-12-08）**：审计/覆盖探针临时根泄漏已修，新增
> `audit_tmp_cleanup_test.py`（RED 3/3 → GREEN 3/3），QUICK 577；
> 三个历史同类目录移入回收站，结构门 16→13，剩余项见
> [r150-verification.md](r150-verification.md)。R151 完整 QUICK 首跑
> 575 过 / 2 非零：tool_scheduler 旧冲突 + 新回归 124 超时；后者已抽取
> 秒级样本函数并复跑 1.19s 转绿，完整 static/code_budget 亦绿。
> **R152 第二次完整 QUICK 已 577/577 rc=0**，见
> [r152-quick577-verification.md](r152-quick577-verification.md)。

> **后续 R149（2026-12-08）**：文档 URI/短路径解析、可移植链接与裸行号清理，
> 以及 `xlly.bat --version` 工作区隔离冒烟，见
> [r149-verification.md](r149-verification.md)。`check_docs --strict` 与
> `spec_ledger --check` 均 EXIT=0；结构门仍有 16 项并行临时目录告警，
> 未在该批清理。R144–R148 的下列历史读数保持当时口径。

> 范围：TUI 消费 `tool_result.full`。以下均为**当前 Windows 工作树实测**，
> 不是隔离提交树证据；工作树同时存在其他并行线改动。未执行 git add/commit。
> 子仓 HEAD：`455dd3a0`；根仓 HEAD：`360cb39`。

## 1. 原始日志与 SHA256

`*.log` 被 `.gitignore` 忽略，因此按项目规则保留原日志并在本文件登记
原样副本的 SHA256；若需随 Git 入库，必须另存为 `.md` 代码块，不能强塞 `.log`。

| 文件 | 性质 | 原始文件大小 | SHA256 |
|---|---|---:|---|
| `red-final.log` | T7/T8 修正测试前提后的 RED；5 项预期失败，套件 EXIT=1 | 4222 B | `5DAEDA9A3D3DD3B9776EAC45C1FCB55988A36A20EBFEF28179544ED44C096F15` |
| `green-target.log` | 最小实现及“清洗只在展开分支”调整后的最终目标套件；31 项断言，EXIT=0 | 4261 B | `3E17F83F3C000DFB658795BB367A0D47F5FAA2942E8C7828EBD973F810780577` |

RED 过程中另有一次测试构造错误：直接给 `Msg(..., full=...)` 传了尚不存在的
关键字，得到 `TypeError`。该日志（`xLLY-T8-RED.log`）只用于记录测试自身错误，
不作为功能 RED 证据；有效功能 RED 以 `red-final.log` 为准。

## 2. 复现命令

在 `e:\xlly-portable\xlly-harness`，使用系统 Python 3.12.10；每个命令使用
独立 `XLLY_DATA` 临时目录。

```powershell
$env:XLLY_DATA = Join-Path $env:TEMP ('xlly-r144-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $env:XLLY_DATA -Force | Out-Null
python tests/tui_tool_flood_test.py
```

## 3. 已实际观察的回归（均 EXIT=0）

| 套件/命令 | 结果 |
|---|---|
| `tests/tui_tool_flood_test.py` | 31 项断言全过 |
| `tests/tui_app_test.py` | 完整结束；T210 后输出“TUI v2 交互层测试全部通过” |
| `tests/tui_render_test.py` | “TUI v2 渲染核心测试全部通过” |
| `tests/tui_render_bind_test.py` | Ran 60 tests / OK |
| `tests/tui_hit_click_bugfix_test.py` | 通过 55 / 失败 0 |
| `tests/tui_widgets_test.py` | Ran 49 tests / OK |
| `tests/code_budget_test.py` | EXIT=0；函数超长 0；文件超 1200 基线 10 |
| `tests/manifest_test.py` | 单一清单自洽测试全部通过 |
| `tests/no_new_deps_test.py` | 零新增依赖体检通过 |
| `tests/layering_test.py` | 852 文件；反向依赖 35 种 / 59 条；EXIT=0 |
| `tests/static_scan_guard_test.py` | 静态扫描守卫测试全部通过 |
| `tests/ai_docs_test.py` | AI 文档契约全部通过 |
| `tests/platform_concentration_test.py` | 852 文件 / 121 命中 / 新增 0 / 滞留 0 |
| `tests/tui_i18n_test.py` | TUI i18n 底座测试全部通过 |
| `tests/i18n_parity_test.py` | 0 项失败 |
| `tests/i18n_keyref_test.py` | 0 项失败 |
| `python -m compileall -q xlly_harness tests/tui_tool_flood_test.py` | EXIT=0 |

## 4. QUICK 最终结果（575 套，572 过 / 3 红）

完整原始输出：`quick-final-3red.md`；原日志 `quick-final-3red.log` 的 SHA256：

```text
263C263956C576A651EC0B565A73E595CB864660818312AFA3476A72A113E158
```

| 红套件 | 独立复跑 | 直接原因 | 归属判断 |
|---|---|---|---|
| `check_launchers_test.py` | EXIT=1 | `pyproject.toml` / `__init__.py` = 0.46.0；根 README / QUALITY = 0.45.2 | 版本发布线，非本批 |
| `tool_scheduler_test.py` | EXIT=1 | `append_file` 实际 `caution`，旧断言仍期待「未登记 → critical」 | R143 L1 风险补表后的测试滞后，非本批 |
| `goal_config_binding_test.py` | 空根 EXIT=1；真实根 EXIT=0（19/19） | 空根无 `config.toml`，`apply_preset` 缺 `[openai]` | 测试配置 fixture 依赖，非已证实产品回归 |

第一项与第二项在独立数据根及真实根复跑均红；第三项只在空 `XLLY_DATA`
缺配置时红，真实根单跑 19/19 绿（见 `goal-realroot.md`），已改归类为
测试 fixture 依赖。未修改这些测试或实现，未将全量写成全绿。另有
`quick-aborted-t53.md` 记录本批第一版 preview 二次清洗导致 T53 红、
随后中止并修复的过程。

## 5. R145 后 QUICK 复验（575 套，573 过 / 2 红）

R145 历史回放改动后，不设置 `XLLY_DATA`（使用便携根现有配置）重跑：

- 结果：**575 套 / 573 过 / 2 红，EXIT=1**。
- 红：`check_launchers_test.py`、`tool_scheduler_test.py`，原因同 §4。
- `goal_config_binding_test.py` EXIT=0；`tui_app_test.py` EXIT=0（24.2s）；
  `tui_tool_flood_test.py` EXIT=0（0.9s）。
- 原始输出：`r145-quick-realroot-2red.md`；原日志 SHA256：

```text
2CC9712891EC7FFAB6ABD0B2DC8A59994D72CB342D7EDA34846B4EFED90297FF
```

## 6. 未验证 / 边界

- 未跑 `--full` 真实模型项；上述 QUICK 未加 `--strict` / `--offline`。
- 未做真实终端 pty 人工交互、macOS/Linux/Termux 真机、安装包重建。
- 事件 `full` 非 `FULL_TOOL_OUTPUT` 时只有前 8000 字符；历史会话在 R145 后
  另存 `full=out[:8000]`，但 `out` 本身通常已是 history 截断内容，不是原始全文。
- 旧 WebUI 静态页与 `xlly-saas` 新 WebUI 仍只消费 `preview`，不在本批。
