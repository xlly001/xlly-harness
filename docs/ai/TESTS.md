# 测试（TESTS）

> 事实源：`run_tests.bat`、`run_tests.sh`、`tests/run_quick.py`、`tests/eval/run_eval.py`、
> `scripts/tui_pty_smoke.py`、`tests/tui_*_test.py`、`.github/workflows/ci.yml`。
> 套件数量会随代码变化；**最近核对：2026-11-10**（数字以实测为准，行号随文件增长会漂移，
> 定位优先看函数名；本页行号是 `@31647725` 快照）。该快照与核对时 HEAD `2964c84c`
> 之间，本文引用的 `run_tests.bat` / `run_tests.sh` / `run_quick.py` 均无改动
> （`git diff --quiet 31647725 2964c84c -- <文件>` 返回 0），行号可直接复用。

## 1. 三个入口，一份清单

| 入口 | 行为 | 来源 |
|---|---|---|
| `run_tests.bat` | Windows；以 **GBK** 保存（CMD 代码页）；设 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`、`PYTHONPATH=<repo>;runtime\py-libs`；找解释器优先级 `runtime\winpython\python.exe` → `..\runtime\winpython\python.exe` → `python`；最后转给 `tests\run_quick.py` | `run_tests.bat (@31647725:1-63)` |
| `run_tests.sh` | POSIX/Termux；`cd` 到仓库根、建沙箱数据根，然后 `exec python3 tests/run_quick.py "$@"` | `run_tests.sh (@31647725:1-43)`（末尾 `L43` 为 `exec`） |
| `python tests/run_quick.py` | 清单唯一事实源；`--full`、`--strict`、`--list`、`--json`、`--shard/--shards`、`--timeout`、`--offline`，其余参数透传给**声明接收**的套件 | `run_quick.py::main (@31647725:1162)`（参数解析） |

要点：

- `run_quick.py` 启动时先做 `check_scripts_exist()`：清单里每个脚本必须真实存在，
  否则**任何模式**都判失败（`run_quick.py::check_scripts_exist (@31647725:707)`；
  调用与判失败在 `main() (@31647725:1185)`）。
- [2026-10-27 P4.5] 清单漂移检查已**不再空转**：`check_drift()` 现在调用
  `manifest_problems()`，校验 QUICK/FULL 自身的重名、跨组重复、非法项，以及
  `run_tests.sh` 是否仍委托 `run_quick.py`；若 `.sh` 又长出第二份清单，旧的
  双清单比对照常报告差异。同一份逻辑由 `tests/manifest_test.py` 独立复跑
  （已登记进 QUICK）。
- 子进程统一注入 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`；自动发现便携 adb
  （环境变量 `ADB` → PATH → `<根>/runtime/platform-tools/adb[.exe]`）并注入
  `ADB`/`PATH`，找不到时如实报缺
  （`run_quick.py::_find_portable_adb (@31647725:807)`）。
- 用 `sys.executable` 调子测试，不依赖 `python3` 这个名字
  （`run_quick.py (@31647725:1281)`）。

## 2. 沙箱数据根（回归不写真实 data/）

- `run_tests.sh`（`@31647725:19-30`）：默认创建
  `${XLLY_TEST_SANDBOX:-${TMPDIR:-/tmp}/xlly-testroot}`，先 `rm -rf` 再播种
  `config.toml`、`secrets.toml`、`unlocked_tools.json`、`history.db`、`token_stats.json`，
  以及 `sessions/`、`personas/`；导出 `XLLY_DATA=<沙箱>`。
  想跑真实数据根：`XLLY_TEST_REAL_DATA=1 bash run_tests.sh`。
- `run_tests.bat`（`@31647725:31-40`）：默认沙箱是
  `<便携根>\runtime\tmp\xlly-testroot`（不在代码树里），播种同样的文件与目录；
  `set XLLY_TEST_REAL_DATA=1` 可关闭沙箱。
- 进程内还有两层保护：
  - `config.py` 的 `_running_tests()` 在 `XLLY_TEST` 或测试脚本名下自动切到
    `XLLY_TEST_ROOT`/`~/.xlly_test_harness`
    （`config.py::_running_tests (@31647725:21)`、`config.py::test_root (@31647725:53)`）；
  - `config_loader._test_write_blocked()` 拒绝测试进程写 `<仓库>/data/config.toml`，
    除非 `XLLY_ALLOW_TEST_WRITE=1`
    （`config_loader.py::_test_write_blocked (@31647725:963-989)`，
    调用点 `@31647725:1044`）。
- 不要直接跑会写真实 `data/` 的测试；审计/静态检查可只跑 AST 或 grep。

### 2.1 临时目录增量门禁（**观察态：只报告，不判红**）

> 【2026-11-14 P0-12 C3】本节描述的是**新增且尚未转正**的机制；行号以当前 HEAD 为准。

- 位置：`tests/tmp_gate.py`（纯 stdlib），接入 `run_quick.py::_run_suite`
  （原函数改为 `_run_suite_inner`）：**S0 取在 `Popen` 之前、S1 取在 `finally`**，
  三个 `return` 分支全部经过，不必逐分支改。
- 判据：`leaks = (S1 \ S0) ∪ { n : n ∈ S0 ∩ S1 且创建时刻变了 }`；
  身份 = `(is_dir, 创建时刻)`，交集项再按需 `os.stat(..., follow_symlinks=False)`
  取真 `st_ino` 作证据（`DirEntry.stat()` 在 Windows 上 `st_ino` 恒为 0，判不出同名重建）。
  **反向不判**：`S0` 有、`S1` 没有 = 顺手清掉历史垃圾，静默。
- 观测两个根：子进程 `TMPDIR`（便携根 `runtime/tmp`）+ 仓库内 `runtime/tmp`
  —— `session-lease/lease-data-*` 建在**后者**，只看 TMPDIR 会整族漏。
  非 mkdtemp 形态（无 8 位随机尾）目录按「静态容器」展开一级子项。
- 开销：实测单次快照 0.03s（23k 条，只看 `scandir` 的 `(is_dir, ctime_ns)`），
  每套件两次；全量 `os.stat` 是 1.94s/次，故只对交集惰性取 ino。
- **不改任何 rc**，无新增时**完全静默**。长期留在入口的风险是后来人以为它在守门，
  所以翻转条件写死为：**族名棘轮归零之后**（各族现存泄漏数降到 0 才把
  `leaks != ∅` 计入 rc=1）。
- 已用它验收修复的两族：`session_lease_test.py`（`lease-data-*`，每跑漏 1 个）与
  `superagent_tui_test.py`（`xlly-superagent-tui-*`），均改为
  `mkdtemp + atexit.register(shutil.rmtree, ..., True)`（模板见
  `arg_parser_test.py` 模块级 `_DATA_ROOT` / `atexit` 注册（@455dd3a0:28-30）。**历史目录一个没删**，门禁只证明不再新增。
- 已知仍在漏、不在本轮范围：`superagent_tui_test.py` 跑完会由产品侧
  `xlly_harness/cli/superagent_cmd.py::build_plans`（`@c95a3e8c:140-141`）在临时根写
  `xlly_superagent_<pid>.txt`（审批产物，实测已累积 28 个）。这是产品行为，
  清理需要产品决策，门禁会如实把它报出来。

### 2.1b 审计样本与私有数据根的退出清理（2026-12-08 R150/R153/R154；2026-12-09 R157–R162）

`static_scan_guard_test.py` 的 `xlly-ssa-*` / `xlly-badpy-*` 与
`code_budget_test.coverage_gate()` 的 `xlly-cov-*` 都是**合成输入/覆盖率输出**，
不是历史证据。三者现在都在 `finally` 中删除。

五十二个套件的模块级私有 `XLLY_DATA` 已接 `atexit`：
`goal_state`、`mode_api`、`engine_lock`、`goal_budget_ledger`、`goal_reset`、
`goal_timeline`、`wal_checkpoint`、`goal_ledger_cli`、`render_shape_robustness`、
`learning_loop`、`learning_feedback`、`metering`、`resource_leak_guard`、
`env_parse_guard`、`goal_provider_usage`、`vault_aead`、`trace_cli`、`sqlite_conn`、
`git_log`、`git_blame`、`git_diff`、`git_show`、`git_snapshot`、
`atomic_write_guard`、`config_write_guard`、`json_read_guard`、
`token_meta`、`context_pack`、`goal_selfdrive_helpers`、`adb_discovery`、
`event_bus_backpressure`、`test_event_bus`、`longterm_memory`、
`agents_lang_handoff`、`agents_lang_caps`、`agents_lang_reliable`、
`run_single_test`、`test_superagent_runtime`，
以及全部 **14 个 arch 强制数据根套件**：`arch_base`、
`arch_cascade`、`arch_catalog`、`arch_cli`、`arch_debate`、`arch_fleet`、
`arch_frugal`、`arch_plan_execute`、`arch_port`、`arch_port_multi`、
`arch_probe`、`arch_reflexion`、`arch_union`、`arch_xlly`。
统一顺序是先注册 `rmtree_report`，再注册 `close_quiet`，
利用 LIFO 先关日志、`user_model` 与通用 SQLite 句柄再删数据根；业务断言和数据根位置不变。
另有 `event_journal` / `checkpoint_store` / `event_bus_test` 三个模块根经真实
`unittest.main` 路径验证，其原有 `tearDownModule` / `tearDown` 在当前 Windows
环境已删净，故已覆盖模块根为 **55 个**，累计修复为 **52 个**。

`audit_tmp_cleanup_test.py` 用独立 `TMP/TEMP/TMPDIR` 沙箱运行真实探针/脚本，
**63 个 case** 核对退出后目录消失：上述 55 个模块根、3 个审计/覆盖探针，
`lesson_lifecycle` 的仓库内 `runtime/tmp` 根、`cost_digest` 的两个
`digest-*` 局部目录、五个 Git CLI 套件的模块根与全部局部工作树，
`git_diff_route` 的 `xlly-gitdiff-*`，以及 R174 单独核对的
`atomic_*` / `zone_*` 局部目录（两者原有 finally 当前有效，不计修复根）。
event case 目录以
`("xlly-event-journal-", "xlly-ej-case-")` 多前缀同 case 检查，checkpoint
内部 `case-*` 随模块根删除。`git_diff_route` 证明“有 finally + ignore_errors”
仍可能删不净；失败必须由独立进程外探针判定。
`lesson` case 通过重定向 `_testpath.ROOT` 把 `runtime/tmp` 关进沙箱；
dict 规格的相对 `scan`/`mkdir` 会拒绝越界路径，prefix 支持元组。
Git 临时对象常带 Windows 只读位，`_tmpclean` 仅对只读文件去写位重试，
其他 OSError 仍报告。`close_quiet()` 除日志、`user_model` 与通用
`sqlite_conn` 外，还单独关闭不走通用池的 `events.db` 与 `history_db`
独立常驻连接；分别由 R171 总线套件的 `events.db`、R172 handoff 的
`history.db` 残留核实补上。R175 起 `history_db` 已有公开幂等 `close()`，
测试助手与标准 `_serve_shutdown` 共用；ASGI `serve()` 的 finally 也复用
完整 `_serve_shutdown`，不再只停回合/worker。WAL 回归覆盖关闭后 -wal
消失、主库完整、重复 close、重新建连及真实 shutdown 行为。其他独立连接
（如 `cot/store.py`）仍需按实际使用证据另行核查。
handoff dev 根与 run_single 的 `rsingle-{p,r,u,s}-*` 局部项目目录、
superagent 的 `xlly-sr-{snap,tool,snapdir,close}-*` 也随对应 case 检查；
不存在的前缀安全跳过。防止“测试绿、目录留”。
【R173 假绿教训】并行调度的串行分支曾把 `execute()` 的 `(name, result)`
整体存入 `results[name]`，导致汇总时 `ok=name` 恒真、所有串行 case 被
假绿。现已修正为只存 `(ok, detail)`；新增调度改动必须分别注入并行与串行
失败，验证 rc=1、目标失败可见、其他 case 不误报、顺序不变。仅看总 rc=0
或 case 行数不足以证明调度正确。
【R160】开头还有 **arch 覆盖棘轮**：AST 枚举 `arch_*_test.py` 顶层强制
`XLLY_DATA=mkdtemp` 的文件与 prefix，要求每个都在 `CASES` 有同 prefix 的
真实进程外 case；新增漏登记或 prefix 漂移会直接失败。它不覆盖函数内局部
目录、共享 `_Env`、非 arch 套件或其他临时产物，全项目 T823 仍未完成。
该套件是脚本型，直接运行 `python tests/audit_tmp_cleanup_test.py`；
`python -m unittest` 会以退出码 2 明确拒绝，而不是 Ran 0 假通过。
【R172/R176】58 个真实子进程串行累计约 100s，QUICK 中曾超过 120s 被 rc=124；
现普通 case 以 **4 worker** 有界并发，handoff/caps（固定端口）、arch_cli
（本地服务与复核线程，并发中曾 rc=1、无残留，单跑通过）、superagent、
lesson（重定向仓库根）与 ssa/badpy/cov（全仓扫描）保持串行。每例沙箱、
子进程、240s 单次驱动超时和残留判定不变，输出按 `CASES` 原顺序汇总；
R172 三次实测 37.92–41.50s、58/58，R176 两次均 **63/63**，最终 QUICK 中
84.2s。失败注入仍必须 rc=1 并打印 case 与详情。
Windows 句柄占用仍可能导致删除失败，此时结构门/`tmp_gate` 的进程外观察负责暴露。

其余未见清理标记的文件只是待核实候选；共享 `_Env`、间接 helper 与父进程清理
必须先排除，不能机械按源码字样批量修改。家族棘轮由 T823 跟进。

### 2.2 九个「假清理」套件：清理失败出声 + 独立探针（2026-11-14 P0-12 第二步）

- **定性（昨日说法已撤销）**：这 9 处**不是**「删产品数据根」。`_Env.__enter__` 里
  `self.old = config.ROOT_DIR`，而这 9 个文件都在 `import config` **之前**设了
  `XLLY_DATA = mkdtemp(...)`，所以 `self.old` 恒等于**本文件自己的模块沙箱根**。
  真实缺陷是两条：① `rmtree` 实参写成模块根（`rmtree(self.old)`，`if False else`
  两侧求值时已相等，是死分支），于是每个 `with` 块新建的 `<前缀>-env-*` **100% 不删**；
  ② 模块根在**第一个** `__exit__` 就被删，同文件后续 1–4 个 `with` 块跑在已删路径上
  ——性质是**断言空转**，不是数据丢失。
- 新助手 `tests/_tmpclean.py`（纯 stdlib）：
  - `rmtree_report(path)`：删；失败只在 stderr 留一行（路径 + errno），**不抛错**。
    `__exit__` 在异常展开中执行，此刻抛错会盖掉正在传播的原始异常。
  - `track(path)` + `assert_removed(check)`：**独立探针**，套件末尾核对「本次创建的
    目录全部消失」，把「删不净」变成一行红灯，而不是让清理代码自己喊。
  - `close_quiet()`：atexit 里**先关日志与独立 SQLite 句柄、再删模块根**（Windows
    实测 `errno=13 / winerror=32`：句柄不关，整个模块根删不掉）。注册顺序靠 atexit
    的 LIFO 保证：先注册 `rmtree_report`、后注册 `close_quiet`。
    日志句柄是主日志 `_FH`（`<根>/logs/xlly.log`）与回合日志 `_TURN_FH`
    （`<根>/logs/turns-*.jsonl`）。从未写过回合日志时 `_close_turn_handle()` 取到
    `_TURN_FH.get("f")` 为 `None`，是无副作用的空操作。
    【R157】另关 `memory.user_model.store` 的独立连接；`arch_cli` 曾因
    `user_model.db{-wal,-shm}` 被占用而留下整个数据根。该连接不属于通用
    `sqlite_conn` 登记表，服务关停 `_serve_shutdown()` 也已显式调用 `close()`。
    【R158】最后调用 `sqlite_conn.close_all()`：`arch_reflexion` 的
    `episodic.db` 由通用连接表按路径复用，漏关同样导致 Windows 下 EACCES。
    【R161】`wal_checkpoint_test` 的三处只读验证连接另用 `contextlib.closing`
    显式关闭：`with sqlite3.connect(...)` 只管理事务，不会关闭裸连接。
- 统一模板（9 处同形）：`_DATA_ROOT` 接住模块根 + 两级 `atexit`；`__exit__` 只做
  「还原 `config.ROOT_DIR` →（按需关常驻连接）→ `rmtree_report(self.new)`」。
- 三处常驻句柄必须显式关（实证，不是推测）：
  - `memory_graph_api_test.py`：`sqlite_conn.get()` 按路径常驻 → `__exit__` 先
    `sqlite_conn.close_all()`（与 `memory_graph_test.py::_isolate` / `_restore`
    的 @455dd3a0:29,35 同姿势）；
  - `proactive_webhook_test.py`：`CH.push` 经 `events/db.py::_CONN` 锁住
    `<env>/events.db`（含 `-wal/-shm`）→ `__exit__` 先 `db.close()`；
  - 日志句柄见上条 `close_quiet()`。
- 已知行为（**仅调试态**）：`XLLY_DEBUG=1` 时 `xlly_harness/quiet.py::note` 会
  `makedirs(<数据根>/logs)` 并写 `swallowed.log`。若模块根已删之后仍有被吞异常，
  它可能把已删的根**重建出 `logs/` 一级**（`runtime/tmp` 残留读数因此 +1，判据不受影响）。
  默认跑法不触发：`tests/run_quick.py` 与 `run_tests.bat` / `run_tests.sh` 都不设该变量，
  只有 `behavior_test.py`、`p0_regression_test.py` 临时开关并还原。
- 第 9 处（`proactive_webhook_test.py`）单独处理：`__exit__` 实参原为 `self._dir()`，
  而 `_d` 全文件无赋值 → `rmtree("")` 被 `ignore_errors=True` 吞掉，**连删除都没发生**。
  已删掉 `_dir()`/`_d` 残骸，改存 `self.new` 并删它；`old_wh` /
  `XLLY_PROACTIVE_WEBHOOK` 还原逻辑逐行保持原样。
- 语义变化：模块根从「首个 `__exit__` 后消失」变为「进程退出时消失」。逐文件核对
  「依赖前者」的断言（`isdir/lexists/exists/listdir`）：**9 个文件各 0 条**，
  故不翻转任何断言。
- 验收（`c4367a70` 观察态门禁，正反两向）：修前 7 个套件逐族报出新增 `<前缀>-env-*`
  （3–7 项/套件）+ 2 个模块根；修后复跑 **9/9 套件 rc=0、门禁完全静默、
  `[tmpclean]` 零输出**，`runtime/tmp` 同族目录数 **1853 → 1853**；每个套件的
  `[ok]` 条数恰 +1（探针那一条），证明没把测试改松。


## 3. QUICK / FULL 清单（数量以现算为准）

- `QUICK`：快组（默认）；**数量不写死**，一律以 `gen_ai_docs.tests()` 现算为准；
- `FULL`：`--full` 追加（`【变更】2026-11-09 由 5 增至 7`）；
- 本文**不给具体数字**：新模块体检线正在补登记「磁盘上有测试、套件里没有」的具名集合，
  一天内已出现 531→532 的变化，钉数字必然过期。
- 实测方式：`python -c "import sys;sys.path.insert(0,'scripts');import gen_ai_docs as g;q,f=g.tests();print(len(q),len(f))"`
  → 输出两数即 QUICK / FULL 的现算值。
  并发开发期间清单会被其他会话改动，**以提交前最后一次实测为准**。
- 【变更】2026-11-09 由 433 降至 428：撤出 5 个「实现未入库」的 tui 回归，
  理由与恢复条件见 §3.1。文件保留在仓库，只撤登记。
- 【变更】2026-11-09 由 428 回升至 431：撤出后由并行线陆续补登记
  `handoff_security_test.py`（R136.58）、`concurrency_soak_test.py`（R136.62）、
  `inflight_tool_checkpoint_test.py`（R136.63）。
- 【恢复】2026-11-09 R136.60：§3.1 撤出的 5 个套件对应实现已入库，
  `431 → 436`（+5），干净 worktree 复验 `--list --strict` / `manifest_test` /
  `ai_docs_test` 与 5 套件实跑均 rc=0，明细见 §3.1。

> 口径说明：任务下发时的快照是 177 + 5 = 182；2026-10-20 审计时为 184 + 5；
> 2026-10-26 实测 `run_quick.py` 头部为 **252** 个快组套件（新增 TUI 字形/命中/
> 回合可见性、云端 TTY、设置接线等回归）；2026-10-27 G1 新增
> `git_diff_route_test.py` → **253**；同日 R5 新增 `mcp_server_test.py` → **254**，
> 并已随全量门禁实跑通过（`_t_run_254.txt`：全部测试通过）。
> **[2026-10-27 P4.5]** 再新增 `manifest_test.py`（单一清单自洽）并登记进 QUICK。
> **[2026-10-31 P0]** 新增 `eval_harness_test.py`（评估闭环，离线零成本）并登记进
> QUICK；`python tests/run_quick.py --list` 实跑确认 **QUICK 265 + FULL 5**。
> **[2026-10-31 P1]** 再新增 `context_importance_test.py`（折叠先保结论行）→
> **QUICK 266 + FULL 5**；权威计数仍以该命令实跑为准。
> **[2026-10-31 P2]** 再新增 `memory_graph_test.py` / `rerank_test.py` →
> `python tests/run_quick.py --list` 实跑确认 **QUICK 268 + FULL 5**。
> **[2026-10-31 修·41k 预算]** 新增 `context_budget_test.py`（预算按模型窗口推导）→
> `python tests/run_quick.py --list --strict` 实跑确认 **QUICK 269 + FULL 5**。
> **[2026-11-06 校准]** 0.44.7 之后 0.45 在研套件累计，`run_quick.py --list --strict`
> 实跑确认为 **QUICK 365 + FULL 5**（rc=0，口径未变；权威计数仍以该命令为准）。
> **[2026-11-06 WP4]** 终止链迁 `platforms` 后，`platform_kill_tree_test.py`
> 首次实跑通过并挂入 QUICK（win `taskkill /F /T`、posix 进程组
> SIGTERM→SIGKILL 的行为矩阵）→ `--list --strict` 实跑确认 **QUICK 366 + FULL 5**。
> **[2026-11-06 WP5]** 渲染链 6 层猴补丁收敛为 `BLOCK_RENDERERS` 注册表，新增
> `render_golden_test.py`（499 组输入 x 彩色/无色两种模式，与重构前基线逐字比对）
> → `--list --strict` 实跑确认 **QUICK 367 + FULL 5**（rc=0）。
> **[2026-11-06 R93]** 会话结论召回（角色权重 + rerank 分档融合 + 上下文窗），新增
> `session_search_rank_test.py`（临时数据根；提问/结论/噪声三类会话 + 200/400 天
> 旧会话 + 坏 JSON；29 项断言）→ `--list --strict` 实跑确认 **QUICK 368 + FULL 5**
> （rc=0）。
> **[2026-11-07 收口]** 补登记两个此前从未进基线的套件：`test_session_manager.py`
> （会话快照/恢复/坏档隔离，24 用例，实测约 3s）、`test_superagent_http.py`
> （`/v1/superagent` 四路由 + EventBus→SSE，6 用例，进程内假工具目录、不监听端口，实测约 1.5s）
> → `--list --strict` 实跑确认 **QUICK 376 + FULL 5**（rc=0）。同批复核的
> `render_golden_test.py`（WP5）与 `session_search_rank_test.py`（R93）**已在 QUICK**，
> 无需重复登记（实测各约 0.6s / 0.4s）。
> **[2026-11-07 R103]** 启动菜单 `8) 切换模型`（云端目录/自定义/按模型存 key
> + 本地 janas `.jns` 同一张清单；切本地一次写全配置、检测服务里是否还是
> 旧模型、`--restart` 才重启）→ 新增 `model_switch_test.py`（临时数据根，
> 离线）+ `--list --strict` 实跑确认 **QUICK 377 + FULL 5**（rc=0）。
> **[2026-11-09 对账]** 上述 377 为 2026-11-07 时点；当前实测 **QUICK 406 + FULL 5 = 411**
> （相对 `HEAD` 净增 6 个：`server_i18n_guard_test.py`、`tui_data_table_render_test.py`、
> `tui_display_bugfix_test.py`、`tui_hit_click_bugfix_test.py`、
> `tui_session_scope_bugfix_test.py`、`tui_state_bugfix_test.py`；以 `--list --strict` 为准）。
> 【后续 2026-11-09】该 6 个中除 `server_i18n_guard_test.py` 之外的 5 个 tui 套件
> 已**撤出登记**（实现只在并行线未提交工作树里，干净 HEAD 上拉取即红），
> 见 §3.1；档案保留，恢复条件写在同节。
> 【已恢复 2026-11-09 R136.60】5 个套件对应实现已随本批提交入库，登记已加回，
> 干净 worktree 实测 5/5 绿；上述撤出为历史快照，保留不删。
> **[2026-11-09 补登记 26 个长期漏网套件]** 磁盘上存在但从未进清单的套件按「共用数据根顺序实跑」
> 取数后登记，`QUICK 407 → 433`（+26，合计增量约 37s，单项均 ≤7s）：
> `permission_matrix`、`plugin_trust`、`subagent_kernel`、`subagent_registry`、`redaction`、
> `storage_consistency`、`memory_schema`、`team_board`、`layering`、`files_boundary`、
> `last_workspace`、`sidebar_toggle`、`esc_settings_interrupt`、`tui_i18n`、`tui_settings_split`、
> `tui_paste_merge`、`tui_ctx_live`、`tui_ask_draft`、`cli_subcommands`、`cli_help_snapshot`、
> `data_backup`、`autonomy_limits`、`session_handoff_e2e`、`lesson_lifecycle`、`dispatch_degrade`、
> `win_tools_p0`。同轮把 `dispatch_degrade_test.py` 的
> `os.environ.setdefault("XLLY_DATA", …)` 改为**强制赋值**（消灭共享根污染与白建孤儿目录，
> `scripts/root_env_audit.py` 命中 1 → 0）。
> 未登记（附理由）：`sentinel_live_test.py`（单跑 >75s，真起常驻探活）、
> `egress_policy_test.py`（绑回环端口，`--offline` 下 12/14 红）、
> `goal_config_binding_test.py`（读真实 `config.toml`，非 hermetic）、
> `no_new_cycles_test.py`（当前恒红，`md_stream.py` 回指 import 未修）、
> `tools_timeout_budget_test.py`（自带「不登记 run_quick」约定）、
> `tools_core_test.py`（实测 179s，`skill_run` 走真实模型重试 → 只能进 FULL，且需先把该路径换成桩）、
> `distributed_interop_test.py`（固定端口 18801/18802 + 每次重写
> `docs/evidence/distributed/DISTRIBUTED-9KIND.json` + 留 `xlly-dist-dev-*` 目录 → 不进 QUICK，
> 建议改为写临时目录后再进 FULL）。
>
> **[2026-11-09 变更] 上述两条已按前置条件处理并登记进 FULL**：
> - 【实测纠偏】`tools_core_test` 的 179s **不是** `skill_run` 造成的，真正来源是
>   `self_upgrade_mode`（全量备份 → 全项目 py_compile → 逐模块 import → lint 扫描，且会写盘）。
>   现已把 `run_one` / `_backup` / `scan_all` / `_sanity` 换成模块级本地桩，
>   实测 **179s → 0.67s**，14 项断言一条未减；`--full` 下不再联网、不再写盘。
> - `distributed_interop_test` 的证据改为默认落 `XLLY_DATA/evidence/distributed/`，
>   仅当显式设置 `XLLY_EVIDENCE_OUT=<目录>` 时才写 `docs/evidence/`；
>   实测 34/34 通过、2.77s，跑完 `git status` 不再出现该 JSON 的脏改动。
>   固定端口 18801/18802 与 `xlly-dist-dev-*` 孤儿目录仍保留（前者是并发敏感理由，
>   后者按项目纪律作证据保留），因此仍只归 `--full`。

### 3.1 已恢复登记（2026-11-09 撤出 5 个 → 同日 R136.60 恢复）

> 【历史快照，保留不删】当时的决策：宁可少 5 套，也不让主干长期「工作树绿、拉取红」。
> 这 5 个套件的**测试文件已在 `HEAD`**，但它们要测的实现只在并行线未提交的工作树里；
> 一旦进清单，`check_scripts_exist()` 之后的实跑在干净 checkout 上必然红
> （`manifest_test` 只查文件存在，不会提前发现）。因此只**撤登记**，文件不删、内容不改。

| 套件（文件已在 HEAD） | 干净 HEAD 上原先缺失的实现 | 恢复结论（2026-11-09 R136.60） |
|---|---|---|
| `tui_data_table_render_test.py` | `xlly_harness.cli.blocks_render.data_table_blocks` | 已恢复，rc=0（另需 `tools/dataviz.present`、`cli/turn_render` 真表格路径） |
| `tui_display_bugfix_test.py` | `xlly_harness.cli.tui_panelview.ask_labels` | 已恢复，rc=0（另需 `tui_composer._ask_labels/_ask_value`、`tui_footer_view` 会话名） |
| `tui_state_bugfix_test.py` | `xlly_harness.cli.tui_state.SCROLL_SPEED_MAX` | 已恢复，rc=0（另需 `tui_workspaces` 切空间清运行态、`tui_setting_pages/tui_status` 单一来源） |
| `tui_hit_click_bugfix_test.py` | `xlly_harness.cli.tui_hit` 的「抬起二次分发」 | 已恢复，rc=0（B-02 按下记账在 `tui_keys._key_overlays`，B-04 标签去重在 `tui_composer`） |
| `tui_session_scope_bugfix_test.py` | `xlly_harness.cli.tui_session_ops` 的 `session` 传参 | 已恢复，rc=0（另需 `tui_rewind`/`tui_goal` 按 session 归属） |

**恢复动作（已完成）**：实现与测试同一批提交后，5 行已按原位置加回 `run_quick.py::QUICK`
（`tui_table_render_test.py` 之后），`--list --strict` 实测 `QUICK 436 / FULL 7`，
干净 worktree 复验 5/5 绿。**这条临时例外已关闭**：不允许用 `skip`/白名单/放宽断言替代，
后续若再现「实现只在工作树」必须先入库再登记。

`QUICK` 按主题的代表分布（按名字前缀粗分，非官方分类）：

| 主题 | 实测 | 代表套件 |
|---|---|---|
| 目标模式 `goal_*` | 24 | `goal_state_test`、`goal_evidence_sandbox_test`、`goal_web_e2e_test`、`goal_longrun_soak_test`、`goal_ledger_chain_test` |
| 架构层 `arch_*` | 16 | `arch_base_test`、`arch_plan_execute_test`、`arch_union_test`、`arch_fleet_test`、`arch_port_test`、`arch_xlly_test` |
| CLI/TUI/渲染 | 78 | `cli_ui_spec_test`、`cli_run_test`、`eval_harness_test`、`cli_slash_sessions_test`、`tui_render_test`、`tui_app_test`、`tui_focus_fg_test`、`git_diff_route_test`、`block_audit`、`render_golden_test`、`behavior_test` |
| agent's lang/分布式 | 8 | `agents_lang_test`、`agents_lang_tls_test`、`agents_lang_reliable_test`、`agents_lang_caps_test`、`agents_lang_handoff_test`、`agents_lang_discovery_test` |
| 模式 | 14 | `mode_runtime_test`、`modes_test`、`modes_e2e_test`、`test_plan_mode`、`test_mode_orchestrator`、`mode_api_test`、`mode_stop_cli_test` |
| 学习/记忆 | 16 | `learning_loop_test`、`learning_feedback_test`、`learning_sink_test`、`longterm_memory_test`、`memory_graph_test`、`rerank_test`、`failure_loop_e2e_test`、`task_checkpoint_test` |
| 安全/权限 | 10 | `permission_gate_test`、`sentinel_test`、`double_confirm_test`、`danger_false_positive_test`、`cors_allow_test`、`log_redact_test` |
| 文件/上下文/持久化 | 12 | `atomic_write_test`、`file_diff_guard_test`、`compact_noise_test`、`context_importance_test`、`context_budget_test`、`jobs_persistence_test`、`sqlite_conn_test`、`wal_checkpoint_test` |
| 引擎/观测/自检 | 5 | `engine_lock_test`、`root_report_test`、`selfcheck_report_test`、`static_scan_guard_test`、`import_all_modules_test` |
| 工具/schema/配置 | 14 | `tool_schema_lean_test`、`tool_timeout_test`、`config_knobs_test`、`preset_audit_test`、`models_catalog_once_test` |

> 计数规则（2026-11-09）：按清单文件名 `startswith` 下列前缀统计——`goal_`；`arch_`；
> `cli_`/`tui_`/`render_`/`block_`；`agents_lang_`；`mode`/`modes`/`test_plan_mode`/`test_mode`；
> `learning_`/`longterm_memory`/`memory_`/`rerank`/`failure_loop`/`task_checkpoint`；
> `permission_`/`sentinel_`/`double_confirm`/`danger_`/`cors_`/`log_redact`/`redaction`；
> `atomic_write`/`file_diff`/`compact_`/`context_`/`jobs_persistence`/`sqlite_`/`wal_`；
> `engine_lock`/`root_report`/`selfcheck`/`static_scan`/`import_all`；
> `tool_`/`tools_`/`config_knobs`/`preset_audit`/`models_catalog`。
> 十类合计 197 < 436（`2026-11-09 R136.60` 恢复 5 个 tui 后按同一前缀规则重算：CLI/TUI/渲染 73 → 78），差额是未归入这十类的套件（如 `behavior_test.py`、`git_diff_route_test.py`、
> `eval_harness_test.py`），本表仅作导航，权威总数见 §3。

`FULL` 的 7 个（`run_quick.py::FULL L544-L561`，`【变更】2026-11-09 新增末两条`）：

| 套件 | 说明 |
|---|---|
| `real_selftest.py` | 真调模型自检，产生费用 |
| `queue_verify.py` | 队列验证 |
| `goal_real_e2e_test.py` | 真模型端到端；**默认自跳过**，要 `XLLY_REAL_E2E=1` 才真跑（约 $0.003） |
| `reconnect_test.py` | 断线重连，等真实超时（实测 48.7s） |
| `resume_test.py` | 续接，等真实超时（实测 61.2s） |
| `distributed_interop_test.py` | 分布式互通 34 项；固定端口 18801/18802，证据默认落临时根（归档设 `XLLY_EVIDENCE_OUT`）；实测 2.77s |
| `tools_core_test.py` | core 工具正向/失败双路径；`skill_run` 与 `self_upgrade_mode` 均为本地桩，不联网不写盘；实测 0.67s |

## 4. TUI 两套 + 真 PTY 冒烟

- `tests/tui_render_test.py`：离线渲染核心。5 种尺寸（40/60/80/100/140 列）×
  `MOCKS` 里的 8 个状态（`welcome/chat/streaming/palette/sessions/models/files/help`），
  断言行数、宽度、对话框边框、窄屏不崩；纯函数、不需要 TTY
  （`tui_render_test.py:L1-L40`）。文件头注释写「6 个 mock 状态」（`L10`），与代码的 8 个不一致。
- `tests/tui_app_test.py`：交互层。假 client + 假 Terminal（键盘队列 + 帧捕获）离线跑
  键解码 / 输入编辑 / 提交 / 中断 / 对话框 / 滚动 / 主循环（`tui_app_test.py:L1-L30`），
  文件规模 **8180 行、204 个用例函数**（`def t*` 编号至 `t209`，存在跳号；2026-11-09 实测计数，
  方式：`python -c "import re,pathlib;print(sum(1 for l in pathlib.Path('tests/tui_app_test.py').read_text(encoding='utf-8').splitlines() if re.match(r'^def t\\d+_',l)))"`）。
- 2026-10-26 新增 5 个 TUI 回归（均已挂 QUICK，实测 EXIT=0）：
  `tui_glyph_encoding_test.py`（GBK/CP936 逐字形降级 + 整帧可编码，UTF-8 不误伤）、
  `tui_hit_geometry_test.py`（拿渲染帧反查命中区，防「看得见点不中」）、
  `tui_turn_visibility_test.py`（budget 金额不丢 / 状态行跟随 `turn_phase` /
  工具计划不刷屏）、`cloud_tty_regression_test.py`（云端满屏横线 + SGR 鼠标残段）、
  `settings_wired_toggles_test.py`（4 个接线开关拨动后行为真的改变）。
- 2026-11-08 新增 `tui_focus_fg_test.py`（R136.42）：聚焦 / 悬停 / 当前项
  「只改背景」的逐字节断言。三档（truecolor/256/16）× 13 个入口，分别渲染
  「激活 / 未激活」，前景色序列必须一致、可见文本相同时 `no_bg` 逐字节一致、
  背景确实变化、前景/背景 WCAG 对比度 ≥3.0；`none` 档零 SGR。含反向断言：
  把 composer / 计划面板的聚焦改回 `sel.text` 时检查器必须判红。
- 两套都在 QUICK 里且不接收透传参数（`run_quick.py:L115-L116`）。
- `scripts/tui_pty_smoke.py`：真 PTY（Windows ConPTY）冒烟，**不在** run_quick 清单里。
  它从本机 DeepSeek Harness 的 `app.asar` 抽出 `node-pty`，以 100×30 起
  `python -m xlly_harness.cli.tui_app`，喂真实按键字节、抓整帧 ANSI 文件；
  覆盖欢迎屏、中英文输入、提交、命令面板、@ 文件引用、侧栏、多行、折叠、shell 模式、
  鼠标滚轮/点击（`tui_pty_smoke.py:L1-L20`、`L90-L310`）。
  退出码：0 通过 / 1 失败 / 2 跳过（缺 Node.js、DSH node-pty 或盘上 Python 时 SKIP）。

## 5. eval 基准（tests/eval）

- `tests/eval/run_eval.py` 两层：
  - 静态层（默认，免费）：**11 项** `@check` —— 语法编译、核心模块可导入、
    工具注册数 ≥200（`L79`/`L109`）、pyproject 入口点、关键子系统目录、安全模块、
    测试文件数 ≥15（`L160`/`L165`）、测试入口存在、渲染块审计、无裸 `except:`、
    git 有提交（`run_eval.py:L52-L213`）；
  - 动态层 `--live`：2 个真实模型任务（`hello`、`time`，`L217-L249`）。
- 评分：`score = 通过数 / 总数 * 100`，**≥90 分退出码 0**，否则 1
  （`run_eval.py:L312-L323`）。
- `--save` 把结果追加到 `~/.xlly_harness/eval_history.jsonl`（注意是主目录而非数据根，
  `run_eval.py:L34`）；`--trend` 看历史，`--json` 输出机器可读结果。

## 6. 跨设备 / 分布式测试清单（均在 QUICK）

| 套件 | 覆盖 |
|---|---|
| `agents_lang_test.py` | 两台真互发（hello/ping/task 等基础协议） |
| `agents_lang_tls_test.py` | TLS 自签 + 固定指纹，指纹钉错必须拒 |
| `agents_lang_reliable_test.py` | v2 M1 可靠投递 A-01..14（真 HTTP） |
| `agents_lang_caps_test.py` | v2 M2 能力清单与路由 B-01..05 |
| `agents_lang_handoff_test.py` | v2 M5 接力/记忆交换/目标远程步骤 D-01..06 |
| `agents_lang_discovery_test.py` | v2 M6 发现与延迟 F-01..06（UDP 信标/来源 IP/长轮询） |
| `fleet_view_test.py` | v2 M3 编队观测 E-01..05（真 HTTP） |
| `arch_fleet_test.py` | fleet 编排：union 派活/回退、编队台账（不联网） |
| `arch_port_test.py` | port 架构：宿主勘察/可迁移性/平台矩阵 |
| `arch_port_multi_test.py` | port 双机验证：同一组检查两端各跑一遍并比对 |
| `health_cross_device_test.py` | 跨设备就绪体检（`/doctor` 可见） |
| `dual_health_test.py` | 双机体检（两端状态并排对比） |
| `quickstart_plan_test.py` | 跨设备一键编排（预演优先/失败策略） |
| `sync_rule_extras_test.py` | 根级规则文件双向同步（规则跟设备走） |

平台相关补充：`adb_discovery_test.py`（便携 adb 只许一份发现实现）、
`host_deps_test.py`（Linux 桌面能力可发现性）、`win_proc_test.py`（Windows 进程内存解析）。

## 7. 测试门禁现状

- `.github/workflows/ci.yml`（73 行）：Python 3.11 + `pip install -e .`，矩阵
  `ubuntu-latest`/`windows-latest`，依次跑 `tests/eval/run_eval.py`（静态层）、
  `tests/smoke_test.py`、**`python tests/run_quick.py --strict`（全量 406 快组）**、
  `python scripts/gen_ai_docs.py --check`、`python tests/repo_hygiene_test.py`；
  另有两个信息性 PTY job（`tui_pty`/`posix-pty`，允许失败）。
- `.github/workflows/docs.yml`（21 行）：安装后跑 `python scripts/gen_ai_docs.py --check`
  与 `python tests/ai_docs_test.py`，把「生成事实表 / AI 文档契约」纳入 CI。
- **更正**：QUICK 全量已进入 CI（`ci.yml` 的 `run_quick.py --strict` 步骤），
  不再是「两个 workflow 都不跑」。`--strict` 的语义不是只查清单漂移：清单漂移、
  无断言套件、套件内 `skip` 都会判失败（`run_quick.py` 帮助文本 `L958-L959`）。
- `tests/` 根目录下未被任何清单登记的**类测试文件 30 个**（2026-11-09 实测；
  `tests/_testpath.py` 为辅助模块不计）。复现命令：
  `python -c "import sys;sys.path.insert(0,'scripts');import gen_ai_docs as g;from pathlib import Path;q,f=g.tests();print(sorted({p.name for p in Path('tests').glob('*.py') if 'test' in p.name.lower()}-set(q)-set(f)))"`
  典型：`sentinel_live_test.py`（真调模型，按文件头属**故意手动**）、
  `test_spinner.py`、`test_thinking_log.py`、`cli_help_snapshot_test.py`、
  `cli_subcommands_test.py`、`layering_test.py`、`no_new_cycles_test.py` 等。
- 跨平台差异：`.sh` 用 `python3`，`.bat` 用 winpython/`python` 并强制 UTF-8；
  Windows 上部分 Linux/macOS 专属测试会走各自的跳过分支，结论以实际输出为准。
- 不确定点：套件清单正在被并行工作修改（见 §3 口径说明），交付/引用前需
  重新读 `tests/run_quick.py` 确认数量。

### 4.1 模型子系统守卫（2026-10-28 新增）

| 套件 | 守住什么 |
|---|---|
| `tests/model_state_test.py` | 模型可用性判定的唯一真源：三档密钥来源 × 当前/内置/自定义、显示名兼容、坏结构容错 |
| `tests/web_providers_test.py` | 模型设置两页签的后端：厂商清单（密钥不回传）、创建厂商的 slug/地址/协议校验、拉模型的坏输入、登记模型 |
| `tests/model_key_store_test.py` | 下拉折叠规则（声明过的必须可见）、key 只落 secrets |
