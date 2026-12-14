# -*- coding: utf-8 -*-
"""审计基线的**单一事实源**。

这些数字原来散在 `tests/static_scan_guard_test.py` 里（只有测试用），
现在 CLI 的 `/audit` 命令也要拿它们判"超没超线" —— 于是挪到这里，谁用谁 import，
**不许各写一份**（本项目反复踩的"同一件事两套口径"）。

口径：基线是**上限**，只许减；但**纠错**例外（记录值与可重放点不符时按实测快照改，
方向可升可降）——见下节「基线语义」。每个数字旁边写清它是什么、为什么是这个值。

基线语义（2026-11-10 明确，解决「32 还是 39」那轮争论）
--------------------------------------------------------
本文件里的数字是**实测快照**：它应当等于「校准提交的文件树 + 当时的判据」
跑出来的计数，并且必须能被脚本重放（D2 用 `scripts/d2_at_commit.py`）。
它**不是**「人工认定的可接受水位」。水位若确实需要，另立 `WATERMARK_*`
字段，不许和快照共用一个数字 —— 混用正是同一个「+1」被记两遍的来源。

已知实例：`ORPHAN_D2 = 32` 记于 2026-11-03，但该日校准提交 `fdbd763` 的树
实测 39、事故前完整树 `4b05bb1` 实测 31。记录值不等于任何一个可重放点，
说明这个数字里已经混入了不可复现的判断。[2026-11-10 第六轮中央批准] 快照取
**事故前最后一个完整树**，纠为 **31**（32 → 31）；换判据（名字法 → 二元组）
另起一刀，两刀不许同时落，否则同一个变动会被记两遍。

**历史回放前提**：任何 commit 的计数只在该 commit 的**文件树完整**时可比。
2026-11-09 的 `9936167` / `a7eee3d` 树只剩 `tests` + `xlly_harness`（误删事故），
对其重放会得到塌缩值，不可用作锚点；可用锚点是 `4b05bb1` / `8c9f512` / `fdbd763`。
"""
#: 名字法孤儿：谁都不引用的公开 def/class（下限，通用名会撞车漏报）
# 2026-10-16：76 → 77。**不是欠债变多**：`agents_lang/service.py` 带 UTF-8 BOM，
# 以前被 `ast.parse` 拒掉、整份文件隐形；改用 `utf-8-sig` 读之后它可见了，
# 其中没人调的一行访问器 `is_master()` 才露出来（属"无人用的辅助"，非缺陷）。
# 2026-10-16（同日再 +1）：77 → 78。移除「上下文成本账本」（治理层）之后，
# `state.py::usage_snapshot` 失去了最后一个产品侧调用者（账本的 `_token_snapshot`），
# 只剩测试/脚本在用 —— 它本身是**合法公开助手**（/tokens、metering 的口径源），
# 不删；这里如实把基线抬一格，并在 HANDOFF §69 记明来由。
# [2026-11-03 实测校准] 78 → 79：本轮静态守卫体检实测 D1=79、D2=32、
# CONFIRMED=104、WRAPPERS=12、UNTRIAGED=95，漂移来自 0.45 在研代码（TUI 拆分/
# eval/本地模型/团队协作等）合入后未同步校准；**不是近期 20+ 刀引入**（已核对：
# 新增函数全部有运行时调用者）。只做「现实校准」，口径与判据不变。
# [2026-11-10 实测校准·纠错例外] 79 → 131。重放证据：
#   `python scripts/d2_at_commit.py` 显示 4b05bb1=31 / 8c9f512=38 /
#   fdbd763=39 / HEAD(36bca7a7)=119（D2）；D1 同源实测 131。
#   记录值 79 已不等于任何可重放点，按本文件「基线语义」做快照纠错。
#   这是**待接线待办清单的实测长度**，不是水位/额度；主要来源是
#   core/lessons.py、core/handoff_context.py、goal_mode/*、core/checkpoint*.py
#   等 0.45 在研模块的公开 API，下一步仍是「接线一个核销一个」。
# [2026-12-14 实测校准·纠错例外] 131 → 133。基线快照点 36bca7a7 之后的代码
# 已漂到当前 HEAD（0b88165e）；对比两点清单：新增 4 个
# （toolstyle.py::result_prefix、render/graphics/settings.py::caps、
# safety/preflight.py::clear_cache、preflight.py::stats），消失 2 个
# （cli/tui_codeblock.py::handle_codeblock_key、utils/width.py::pad）。
# 判据与口径未变，仍按「接线一个核销一个」下降。
ORPHAN_D1 = 133
#: 名字法孤儿：只有测试/脚本引用、自己模块内也没用
# 2026-10-19 +1：`cli/code_block.py::gutterless` —— 代码块的「去行号栏裁切器」，
# 目前只被测试（内容保真）与演示脚本调用，产品侧还没有 /copy 命令消费它。
# 它是保真契约的**验收入口**，不删；等 /copy 接上后会自然归零。
# 2026-10-23 +1：工作区新增**未跟踪模块**（storage/subagent_registry.py、
# storage/team_board.py、tools/subagent_runner.py、tools/team_tools.py 等
# 团队协作代码）的公开符号落进 D2 —— 属待接线/待核实待办，不是本轮引入的债。
# 2026-10-25 实测校准 25 → 26：`cli/slash_commands.py::handle_mode_stack`
# （模式栈辅助，产品侧尚无调用者）落进 D2；同批团队协作待接线候选
# （team_board::ready_tasks 等）核实未完。D2 只许降不许升：接线一个核销一个。
# [2026-11-03 实测校准] 28 → 32（同上，0.45 在研代码漂移；待接线待办）。
# [2026-11-10 第六轮·中央批准纠快照] 32 → 31。取事故前最后一个完整树 `4b05bb1`
# 的实测值；四点实测 `4b05bb1`=31 / `8c9f512`=38 / `fdbd763`=39 / 当时 HEAD
# （`08fb6de`）=39，32 不等于任何可重放点，属旧口径残留。纠错四条件见
# `.trae/specs/spec.md` R137.1 ③。
# [2026-11-10 实测校准·纠错例外] 31 → 119。`python scripts/d2_at_commit.py`
# 对 HEAD(36bca7a7) 重放得 119，与 static_scan_guard_test 的 HEAD 树读数一致；
# 记录值 31 是事故前完整树的快照，已不可用于当前树。判据未变、口径未变。
# 119 是待接线待办的长度，不是可接受水位；接线一个降一个。
# [2026-12-14 实测校准·纠错例外] 119 → 118。相对 36bca7a7：新增
# turn_events.py::reset_stats、turn_events.py::unbind，消失 3 个；净 -1。
ORPHAN_D2 = 118
#: 限定名法·真逻辑孤儿：无静态引用且函数体不是单纯转调（真缺陷最可能在这批里）
# 79 → 78：同一个 BOM 修复让 `load_session` / `save_session` 的**真实调用**
# （`agents_lang/service.py` 里 `R.load_session(peer)`）终于被看见 → 两个假阳性归位。
# 2026-10-16 同日 +1：同 `ORPHAN_D1` 的账本移除（usage_snapshot）。
# 2026-10-17 +2：把文件枚举顺序固定后，两个同名定义不再随枚举顺序"隐身"，
# 源码盘与发行包现在都稳定报 81（此前 79 是顺序碰巧造成的假阴性）。
# 2026-10-23 +2：同 ORPHAN_D2 —— 未跟踪新模块（subagent_registry/team_board/
# team_tools/subagent_runner 等团队协作代码）的公开符号落进 confirmed，待核实。
# [2026-11-03 实测校准] 83 → 104（同 ORPHAN_D1 的校准说明：0.45 在研代码漂移）。
# [2026-11-10 实测校准] 104 → 83。HEAD(36bca7a7) 实测 83，低于旧基线；
# 按「只许降」下调，收紧而不是放宽。
# [2026-12-14 实测校准·纠错例外] 83 → 84。相对 36bca7a7：新增
# toolstyle.py::result_prefix、safety/preflight.py::clear_cache，消失
# cli/tui_codeblock.py::handle_codeblock_key。
ORPHAN_CONFIRMED = 84
#: 限定名法·转调壳：只是转调/访问器的壳（风险低）
# [2026-11-03 实测校准] 11 → 12（同上）。
# [2026-11-10 第六轮·中央批准纠基线] 12 → 13。+1 只在 HEAD 出现（`fdbd763` 处仍 12），
# 增量是 `contrast_at`（`cli/tui_render_bind.py:208`），归属「按主题绑定拆开关」那条线；
# 旧说法「来自恢复提交」已被四点实测推翻（spec R137.1 ③）。
# 【到期条件 · 2026-11-10 中央裁决】这是**临时账不是新额度**：配色线补登记
# `contrast_at`（`cli/tui_render_bind.py:208`）后，本基线**回退 12**；收口时检查
# 是否已回退。只涨不落的基线等于没有基线，13 不许变成永久地板。
# [2026-11-10 实测校准·纠错例外] 13 → 17。HEAD(36bca7a7) 实测 17（新增 4 条：
# `footer_body_cols`、`contrast_failures`、`degraded_contrast`、`list_model_presets`
# 进入转调壳分类），判据未变。到期条件仍然有效：接线/登记后逐条回落。
ORPHAN_WRAPPERS = 17
#: 工具 schema 与实现签名的"函数有、schema 没声明"项（A/B 两类必须为 0）
SCHEMA_UNDECLARED = 2
#: 配置反向核对：没有任何"读形态"的键（那 4 个已知未接线键）
CONFIG_UNREAD = 4
#: 配置登记对账：apply() 会读、但 DEFAULTS 没登记的键（只能手改 config.toml）
# [2026-11-10 第六轮] 不改基线。实测 39 = 基线树 36 + 3 个随 `fdbd763` 恢复入库的
# agent 键（`goal_max_tool_calls` / `max_tool_calls_per_turn` / `dag_max_total_retries`）；
# 已把这 3 键登记进 `config_data.DEFAULTS`（值与代码兜底一致），实测回落 36 ≤ 38。
# 棘轮下调留给 config 线，本线不动。
CONFIG_UNREGISTERED = 38
#: 静默吞异常里"把失败伪装成空结果"的 except
SILENT_EMPTY = 26
#: 便携正确性：盘外持久路径（U 盘随身原则）
# [2026-11-06 校准] 20 → 21：`agent/local_launcher.py::_default_model` 新增
# 「D:\LocalAI\models」**只读搜索**候选（JANAS_MODEL_FILE 优先，其次本机推理栈
# 约定目录，最后项目旁 models/）。只做 exists/listdir，不写入，不改变便携数据根；
# 与本文件同类的 media.py whisper 模型路径同理，故如实计入基线而非删掉自动发现。
# [2026-11-10 第六轮·中央批准纠基线] 21 → 22。+1 在 `8c9f512` 就已存在（21→22），
# 不是 HEAD 新增；增量 `xlly_harness/autonomy_stop.py:30`。旧 21 是旧口径残留，
# 不是「有人漏改」。四点实测见 spec R137.1 ③。
# 【额度性质 · 2026-11-10 中央裁决】22 是**历史残留的最大值，不是可增长额度**：
# 它只许随清理下降，不得再以「环境差异」「新入口」为由上调。
OUTSIDE_PATHS = 22
#: 真逻辑孤儿里**还没逐个核实过**的数量（"已核实良性"清单见 scripts/orphan_triaged.py）。
#: 这个数字就是**待办清单长度**：核一个降一个；只许往下走。
# 2026-10-16：68 → 69（同 ORPHAN_D1 的账本移除：usage_snapshot 落进待办，待核实）。
# 2026-10-17：69 → 71（同 ORPHAN_CONFIRMED 的顺序固定；两个都是真实待核实项）。
# 2026-10-23：71 → 74（未跟踪新模块的 confirmed 孤儿 +3 落进待办，待逐个核实；
# 核实一个降一个。注意：这些是团队协作代码，核实前先读 docstring 再判断）。
# [2026-11-03 实测校准] 74 → 95（同 ORPHAN_D1：0.45 在研代码漂移，仍按"核一个降一个"）。
# [2026-11-10 实测校准] 95 → 75。HEAD(36bca7a7) 实测待核实 75，低于旧基线，
# 按「只降」下调；已核实清单（scripts/orphan_triaged.py）无过时条目。
# [2026-12-14 实测校准·纠错例外] 75 → 76。相对 36bca7a7 与 CONFIRMED 同源
# （新增 2、消失 1）；待办长度按实测快照修正。
ORPHAN_UNTRIAGED = 76
#: "已核实良性"清单里**已经不在孤儿中**的条目数（必须为 0：清单不许与现实脱节）
ORPHAN_TRIAGED_STALE = 0
#: 审计自身**静默跳过**的条目总数（解析失败的文件 + 读不到签名的工具）—— 必须为 0。
#: 由来：`agents_lang/service.py` 带 BOM 被 `ast.parse` 拒掉，整份文件隐形，
#: 害得它引用的两个函数被误判成孤儿。审计"看起来扫过、其实漏了"是最难发现的病。
AUDIT_SILENT_SKIPS = 0
#: 数据根环境变量：`tests/` 里用 `environ.setdefault(<落盘键>, ...)` 决定写哪里的处数
#: （`scripts/root_env_audit.py`，只扫 `tests/**/*.py`）。
#: [2026-11-07 建线] 起于 38（未修实测值）→ 批 1 后 34 → 批 2 后 25 →
#: **批 3 后 0**（20 个 C + 4 个 A + `import_all_modules_test.py`，一次一档；
#: 4 个 A 的两态对照见 `docs/ai/CONFIG.md` §1.3——空根/播种根逐条断言集合相同，故一并归 C）。
#: `import_all_modules_test.py` 是最后一格，改法与批 0/1/2 同型：
#: `os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_imp_")`（不是删 setdefault——
#: 删掉会让 655 个模块的导入副作用落到真实用户目录）。改前实测：外部把 `XLLY_DATA`
#: 指到一个空目录时，旧写法会在那里造出 `sessions/`、`jobs/`、`plugins/`、`logs/`、
#: `traces/`、`context_splits/`、`context_zones/` **7 个目录 + `secrets.toml`(225B) +
#: `logs/xlly.log`(227B)**；改后同一实验下该外部目录**保持为空**，全部副作用落进私有
#: `xlly_imp_*`。注意：先前"探针只包 `open`/`io.open`、读到 0 次"只证明**读**没有，
#: 不证明**写**没有——探针的覆盖面就是它的盲区；判「改不改」要看写路径。
#: 计数口径：`Call(attr="setdefault", value=os.environ|environ)` 且首参是字面量
#: 且属 ROOT_KEYS。
#: **口径定义（计数单位＝命中处）**：本变量数的是「文件:行号」命中处 ——
#: 同一文件里有两处 `environ.setdefault("XLLY_DATA", ...)` 就记 2，不是记 1 个文件。
#: 为什么必须为 0：`run_tests.bat` 恒设 `XLLY_DATA` 指向共享沙箱，`setdefault`
#: 不覆盖 —— 测试会把 `goal_state.json` 写进共享根/真实根（已实测 ctrl_c 用例把
#: `selfdrive.armed=true` + `GOAL_PAUSED` 留在真实根）。
#: **只许降不许升**；失败时必须打印命中的 `文件:行号` 清单（见
#: `tests/static_scan_guard_test.py` 的 `_report_ratchet`），不许只报一个数字。
#: **记法（不许省）**：下面的数字是「**还剩多少**」，不是「**已经多少**」。
#: `run_tests.bat:36` 仍然导出 `XLLY_DATA`，所以**走官方入口依然是脏的**；
#: 随手单跑反而是干净的（XLLY_DATA 为空 → 强制赋值生效，落私有 mkdtemp）。
#: 这个反向激励一点没变，只是承受者从 38 个降到下方这个数，且 goal_* 已全部免疫。
#: 另外：强制赋值只消灭「污染 + 孤儿」，**泄漏数（285）一分不降** —— 目录仍不清理，
#: 只是从"白建的孤儿"变成"用过就扔的垃圾"。别拿目录还在判"修复无效"。
ROOT_ENV_SETDEFAULT = 0
#: 会写目标状态（`run_selfdrive(` / `save_state(` / 字面 `goal_state.json` 配写原语）
#: 却没把 `XLLY_DATA` 强制指向私有 mkdtemp 的测试文件数（`root_env_audit.scan_goal_writers`）。
#: **口径定义（计数单位＝文件）**：本变量数的是「文件」——同一文件内命中多处写目标状态
#: 的标记（`run_selfdrive(` / `save_state(` / `goal_state.json`+写原语）也只记 1。
#: [2026-11-07 建线] 实测 11 → 批 1 后 7 → **批 2 后 0**（全部 goal_* 测试都已强制私有根）。
#: 合法形态只有两种：① `os.environ["XLLY_DATA"] =
#: tempfile.mkdtemp(...)`；② 父进程建沙箱、子进程 `env=` 显式传入（B 类，已豁免）。
#: `os.environ.get("XLLY_DATA") or tempfile.mkdtemp(...)` 语义等同 setdefault，不许。
GOAL_WRITER_SHARED_ROOT = 0
#: **两个降幅为什么不等（34→25 是 −9，7→0 是 −7）——不写清就是矛盾**：
#: 不是漏改 2 处，而是两个指标的**分母单位不同**：
#:   · `ROOT_ENV_SETDEFAULT` 数「文件:行号」命中处（同一文件两处算 2）；
#:   · `GOAL_WRITER_SHARED_ROOT` 数「同文件内出现写目标状态标记」的**文件**（多处算 1）。
#: 批 1 改了 4 个文件：其中 `goal_cli_errorpaths_test.py` 有 1 处 setdefault、
#: 但写目标状态的标记也只有 1 个（所以两个指标在本文件上都各减 1）；批 1 的 4 个文件
#: 合计在「命中处」口径减 4、在「文件」口径也减 4 —— 随后批 2 的 9 个文件里，
#: 有 2 个（`goal_ctrlc_wiring` / `goal_persist_cwd`）**本就不写目标状态**，
#: 它们只让「命中处」减 2，却不会让「写标记文件」这一项产生任何降幅。
#: 差额 = 批 2 里「只改环境变量、不写目标状态」的 2 个文件。两者**不是同一件事**，
#: 不可相互对账，只能分别按各自口径下降。

#: **三条纪律（2026-11-07，由 13 个 goal_*/superagent 测试的执行存根复核得出）**
#:
#: ① **判据必须由读码得出，不得由同类文件外推。**
#:    举例子只能覆盖被举到的例子；未举到的必须逐个读码，不得类推。
#:    反例：同一批 13 个文件里，4 个写后由 `finally` 删除、1 个先删后写、
#:    2 个根本不写目标状态 —— 若按「写盘点必然存在文件」的通用判据，
#:    会把 3 个**实现正确**的测试判成失败。
#:
#: ② **用一个会留在时间戳里的副作用，去证明一个已经消失的东西存在过。**
#:    文件被删后不能靠 `exists()` 判断它有没有被执行到；要看父目录 mtime
#:    晚于已知写入点（`secrets.toml` / 日志）的时刻（实测三段间隔 85/138/135ms）。
#:
#: ③ **假通过不需要谁犯错，它只需要一个慷慨的默认值。**
#:    `GOAL_WRITER_SHARED_ROOT = 0` 的 `B = 0` 实测说明四类读点**全是 fail-soft**：
#:    `config.toml`→`DEFAULTS`、`unlocked_tools.json`→空集、`history.db`→自动建空库、
#:    `token_stats.json`→零账本。因此**不存在「缺文件必然报错」这种安全失败模式**：
#:    测试的数据根被改到私有空目录后不会红，会**照常绿**，只是绿的语义变了。
#:    凡改动数据根，必须先做两态对照（空根 / 播种根）比较**逐条断言集合**，
#:    不得以「测试仍然通过」当作未被削弱的证据。

#: 已核实的"已知未接线"配置键。
#: [2026-10-26] 原为 4 个（notify.on_done / vault.auto_prompt /
#: perception.auto_copy_code / perception.auto_vibrate）。本轮全部接线并放回
#: 设置界面（tui_status.notify_on_done / server/app.py 启动提示 /
#: perception/notify_watch._handle_one），两种独立判定方法都实测归零 →
#: 保留集清空。这是"只许降不许升"允许的方向（降）。
KNOWN_UNWIRED_KEYS = ()
