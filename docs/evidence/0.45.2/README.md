# 0.45.2 发布证据（2026-11-08）

> 判定对象：**提交树**（HEAD = `ebfa14e`），不是工作区副本。
> 版本单一源：`pyproject.toml` = 0.45.2。
> 本目录在 0.45.2 **产物重建之后**落盘；没跑到的项如实标注，不写"全部通过"。
> **2026-11-08 重打**：判定基线由 `f953368` 前移到 `ebfa14e`（父仓 gitlink `3cc7cdf`）。

## §1 版本位

版本位共 6 处：4 处字面量（`pyproject.toml` / `xlly_harness/__init__.py` /
`xlly_harness/tools/files.py::_BAK_TAG` / `xlly_harness/tools/manifest.json`）
+ 2 处派生（`cli/tui_app.py::VERSION`、`cli/tui_state.py::VERSION`）。
`scripts/bump_version.py` 的 `EXPECTED_SITE_COUNT = 6` 自检通过；
真实版本位以 `scripts/check_version.py`（内层）与根仓同名脚本为准，两者 RC=0。

## §2 三产物（重打终版，2026-11-08 18:05–18:10）

| 产物 | 大小 | 条目数 | = HEAD | 仅换行差异 | 非 git 跟踪 | 不符 | 包内 `docs/evidence` |
|---|---|---|---|---|---|---|---|
| `dist/releases-0.45.2/xlly-0.45.2-win64.zip` | 89,753,927 B（85.6 MiB） | 5,881 | 1,682 | 5 | 4,194 | **0** | **0** |
| `dist/releases-0.45.2/xlly-0.45.2-win64-setup.cmd` | 122,828,150 B（117.1 MiB） | 1 | — | — | — | — | 0（载荷 = 上述 zip） |
| `dist/xlly-src-0.45.2-2026-11-08.tar.gz` | 21,604,632 B（20.6 MiB） | 1,453 | 1,432 | 0 | 21 | **0** | **0** |

- 判据是**内容 = HEAD**，不是 zip 哈希相等：逐条目算 `blob <len>\0 + data` 的 sha1
  与 `git rev-parse HEAD:<path>` 比对；CRLF/LF 归一后相等计「仅换行差异」；
  不在 HEAD tree 的计「非 git 跟踪」；其余计「不符」。
- zip 的 5 条换行差异仍是 `xlly.md` 与 4 个 `launchers/*`；4,194 条非 git 跟踪为
  `runtime/`、`data/` 模板等随包运行态；21 条源码包附属为 `.bak-*` 与未跟踪中文文档。
- **与上一版（`f953368`）的差值可逐笔解释**：`f953368..ebfa14e` 共 **20 个提交**，
  新增跟踪文件 7 个（`docs/evidence/0.45.2/README.md` 被两包证据白名单剔除，
  其余 6 个进包）；同时把未跟踪的 `docs/eval/p1_vs_pn_20261108.md` 移出打包面（−1）。
  故 zip：5,876 → **5,881**（+6−1），`= HEAD` 1,676 → **1,682**（+6），
  非 git 4,195 → **4,194**（−1）；源码包：1,448 → **1,453**（+6−1）。
- `dist/SHA256SUMS.txt`（6 个包）与 `dist/manifest.txt` 由 `scripts/build.py`
  同源重新生成，未手改；`dist/releases-0.45.2/SHA256SUMS` 3 行（源码包 + zip + setup）
  由三件实际文件重算生成（LF 行尾，282 B）。
- 干净环境冒烟（`scripts/build.py` 内置）：`import xlly_harness` → **0.45.2**；
  `permission_gate_test` **76/76**。
- **禁用条目独立点名**（不只看计数）：两包内 `p1_vs_pn_20261108` / `docs/evidence` /
  `__pycache__` / `.pyc` **命中均为 0**（zip 5,881 条目、tar 1,453 条目）。
- **setup 载荷独立核验**（不止看退出码）：从 `__XLLY_PAYLOAD_BEGIN__` /
  `__XLLY_PAYLOAD_END__` 之间取出 base64 解码 → **89,753,927 B**，
  SHA256 `f6aac025…fae8a` 与 zip **逐字节相等**（`EQUAL: True`）。
- 产物 SHA256：
  - zip `f6aac02521e8b053b91077e9da78dd96387b28c13797fb2abb26d55c7cdfae8a`
  - setup `0f55d190645e5ce3fc9be17a915e75e9eb37699dc28c11b05accc4ed80d3f926`
  - 源码包 `1abd5a1296ac771ba1d9cb2d331e94beb86fe111166acf59abfd7a01d041593d`
- **取文件机制**（决定 `mismatch=0` 证明什么）：两条打包链都是**目录遍历**，不是
  `git ls-files`——外层 `scripts/build.py::_select()` 用 `rglob("*")`、内层
  `build_win_package.py::_copy_tree()` 用 `shutil.copytree(ignore=)`、`_zip()` 用
  `os.walk`。因此**未跟踪文件会进包**；`runtime/` 在两条链顶层均被排除，
  `docs/evidence` 在两处均被剔除。`mismatch=0` 只证明「包内文件内容与 HEAD 一致」，
  不证明「包里只有跟踪文件」；故判据三件并立：`mismatch=0` / 包内 evidence=0 /
  无来源文件已物理移出（本次把未跟踪评测报告移到 `runtime/tmp/eval-unverified-20261108/`）。
  详见外层 `.trae/specs/spec.md` R136.40。
  > 【2026-11-08 变更】上述「目录遍历」机制已在后续轮改造：源码包改为
  > `git ls-files` 跟踪清单，Windows 包加「包内非跟踪文件」硬判据，
  > `docs/eval` 由打包链统一剔除。判据读数与残余偏差见 §9；本节保留原文作历史。

## §3 六门禁读数（本轮 QUICK 内，2026-11-08 重打）

同一次 `run_quick.py`（系统 Python 3.12.10）内的分套件读数，未单跑、未 skip：

| 门禁 | 耗时 | 退出码 |
|---|---|---|
| `tests/tui_app_test.py` | 16.2s | **0** |
| `tests/tui_semantic_color_icon_test.py` | 0.4s | **0** |
| `tests/render_golden_test.py` | 0.4s | **0**（499 组 × 2 模式） |
| `tests/static_scan_guard_test.py` | **80.7s** | **0** |
| `tests/code_budget_test.py` | 4.5s | **0** |
| `tests/cli_ui_spec_test.py` | 0.1s | **0** |

`static_scan_guard` 的 80.7s 是本机热盘读数，仍低于其单套件豁免
（`tests/run_quick.py` 的 `PER_SUITE_TIMEOUT`，当前**唯一**豁免；当时为 300s、冷盘 138s、余量 2.17×）。
余量口径与「发布后必办」见外层 `.trae/specs/spec.md` R136.39。
日志：`runtime/tmp/quick_0452_rebuild2.log`（本地暂存，未入库）。

> **[2026-11-08 R14/M25 后续]** 上表 80.7s 与 300s 是 0.45.2 打包时的历史快照，保留原值。
> 本轮把两个共用审计器优化后，同机复测：**热盘 57.5s / 冷盘 71.4s（robocopy 干净副本、无 pyc）/ RC=0**；
> 豁免已由 300s **降**到 150s（只降不升，未放宽任何断言），冷盘余量 **2.10×**。
> 明细：`config_consumer_audit.scan` 31.1s → **0.51s**（输出 JSON 逐字段一致）；
> `orphan_audit.qualified_orphans` 18.6s → **12.4s**（输出 JSON 逐字段一致）。

> **[2026-11-09 R136.51/M26 后续]** 上面两处读数是历史快照，保留原值。本轮继续压
> `static_scan_guard_test`，所有读数都取「同一棵树、同一临时根策略」的前后对照：
>
> - **口径**：`git archive HEAD` 导出提交树 + 复制本地 `bugscan/`；`TEMP/TMP` 仍指
>   `runtime/tmp`（E: 盘），**没有**把临时根挪到 C:。
> - 改前提交树 `bccd794`：**83.558s / RC=0**，`portable_path_audit.scan` 三次合计
>   **35.863s**；对 150s 豁免余量 **1.80×**。
> - 改后同树（只差 `scripts/portable_path_audit.py`）：**54.779s / RC=0**，同一函数
>   合计 **14.607s**；余量 **2.74×**。豁免 150s 未动（只降不升）。
> - **等价性**：各审计完整返回结构 canonical JSON 逐条 diff **0 处差异**；常量命中集
>   `{常量: [(相对路径, 行号), …]}` 全量逐条 diff **0 处差异**（oracle 为逐字抄自改前
>   `scan()` 的扫描循环，对照物为改后生产侧 `_const_refs()`）。不是只比个数。
> - **`config_consumer_audit.scan` 实测 0.57s**（题目记的 25.4s 在本树不成立）。
>   A/B 微基准（各 5 次取最小）：旧 0.570s / 新 0.576s —— `no_read=0` 时旧的
>   `any()` 本就短路。重写等价但**零收益，已回退**，不留无收益复杂化。
> - **盘 IO 归因**：`_product_texts` 读全树 764 个文件仅 **0.065–0.080s**，只占
>   `portable_path_audit.scan` 的 ~0.5%；该段成本是 `ast.parse`/`ast.walk` 的 CPU，
>   不是 E: 盘写惩罚。本套件只用 `mkdtemp` 建两个单文件 fixture，临时根 IO 可忽略。
>   并行线报告的 18.4s 盘罚属写密集测试，不适用于本套件。
> - **未动**：`scripts/orphan_audit.py` 当时带并行线未提交改动，只读不改；其
>   `scan` + `qualified_orphans` 合计仍约 **21.8s**，是剩余最大单块。
> - 日志/探针均在 `runtime/tmp/`，不入库、收尾清理。
>
> **[2026-11-09 R136.51/M26·提交树前移复测]** 落库期间并行线把 HEAD 由 `bccd794`
> 推进到 `650153e`，故在新提交树上重跑同口径（`git archive` + 本地 `bugscan/`，
> `TEMP` 仍在 E: 的 `runtime/tmp`）：
>
> | 口径（同树、同临时根） | 改前 `650153e` | 改后 `5373007` | 余量（150s） |
> |---|---|---|---|
> | 探针 `check()` 打点总计 | 62.552s | **49.607s** | 2.40× → **3.02×** |
> | 无探针直跑 | 60.407s | **49.715s** | 2.48× → **3.02×** |
> | `portable_path_audit.scan` 三次累计 | 26.310s | **13.615s** | — |
>
> 探针与直跑差 0.1s（打点纯观测，不改判据）。收益 98% 来自 `portable_path_audit`
> （−12.7s）。等价性：10 个审计完整返回结构逐条 **0 差异**；拍平
> `(审计/分类, 相对路径, 行号)` 三元组各 **3385 条**、双向差集 **0**；两树守卫
> `[!!]` 各 3 条且逐条相同。该 3 条红是 `650153e` 自身既存（未登记 `agent.arch_*`
> 等键、盘外持久路径超基线、`ROOT_ENV_SETDEFAULT` 超 1 条），非本轮引入，未代为修。
> 剩余最大块仍是 `orphan_audit.qualified_orphans` 14.0s + `scan` 5.4s + `_ids` 3.1s。
>
> **最终 HEAD `e77f31d` 复测（收尾）**：并行线又合入 R136.52 + 6 个套件（+2779 行），
> 判定对象前移。同一棵树、同一临时根，对照树只回退 `portable_path_audit.py`：
>
> | 轮次 | 改前 | 改后 | 余量（150s） |
> |---|---|---|---|
> | 第 1 轮（探针） | 78.181s | 50.811s | 1.92× → **2.95×** |
> | 第 2 轮（探针） | 57.609s | 46.818s | 2.60× → **3.20×** |
> | 无探针直跑（改后树） | — | 44.897s | **3.34×** |
>
> `portable_path_audit.scan`：28.872s / 25.466s → 13.138s / 13.882s。两轮点差是
> 并行线同机跑测试的负载波动，故报区间 **2.95×–3.34×**（全部 ≥2×；改前最差
> 1.92×）。等价性同树重跑：10 审计结构 **0 差异**、三元组各 **3387 条**、双向差集 **0**。
> 红项 2 条（未登记键、盘外持久路径）前后一致；`code_budget_test`（5 个文件
> 超 1200 行）与 `ai_docs_test`（`docs/README.md` 越根死链）前后同样红，均非本线。

## §4 全量 QUICK（2026-11-08 重打，真实读数）

- `python tests/run_quick.py`（系统 Python 3.12.10，`PYTHONUTF8=1`；**未** skip、
  未装依赖、未抬阈值、未加白名单）：**399 套件 / 398 退出码 0 / 1 退出码 1 /
  0 超时 / 0 项 skip-env**。
- 汇总行（日志末行，原样）：`############ 有测试失败 ############`。
  脚本本身**不打印** `exit0/exit1/timeout` 聚合数字，上列计数由日志逐行统计：
  `退出码 0` 结果行 398 条、`退出码 1` 结果行 1 条、`[!!]` 1 条、无超时行。
- 唯一红：`tests/server_asgi_test.py`（0.4s，退出码 1）。分支 A 14 项、分支 B 7 项
  全 `[ok]`；分支 C 在 `from starlette.testclient import TestClient` 处抛
  `RuntimeError('The starlette.testclient module requires the httpx2 package ...')`
  （报错文案写 `httpx2`，实际缺的是 `httpx`）。
  根因：该解释器已装 `starlette 1.10.0` / `uvicorn 0.54.0`（2026-11-06 15:33），
  `asgi.missing_deps()` 只检查这两个库、返回 `[]`，于是走分支 C；
  而系统 Python312 中 `httpx` 与 `httpx2` 均 `ModuleNotFoundError`。
- 交叉验证：便携 `runtime\winpython\python.exe`（3.12.8，`httpx 0.28.1`）
  直接复跑该套件 → **RC=0**，末行 `server_asgi 契约通过（完整分支）`。
  该解释器缺 `pytest`，其整轮 QUICK 不作门禁读数。
- 与上一版（395 套件 / 1 项 ENV-MISSING）的差异可逐笔解释：
  `f953368..ebfa14e` 新增 4 个测试文件（`danger_confirm_test` /
  `human_judgment_test` / `tui_mono_focus_test` / `tui_native2_exit_interrupt_test`）
  → 395 → **399**；同一套件的表现由「缺库早退 `[skip-env]`」变为
  「有库但缺 `httpx` 走分支 C 失败」，属**宿主可选依赖状态**而非代码回归——
  `tests/server_asgi_test.py`、`xlly_harness/server/asgi.py`、
  `xlly_harness/optional_deps.py` 在 `f953368..HEAD` 区间内均无改动（`git log` 三处均空）。
- 日志：`runtime/tmp/quick_0452_rebuild2.log`；便携解释器对照轮
  `runtime/tmp/quick_0452_rebuild2_winpy.log`（不作门禁）。
- 本文档回填发生在**构建之后**：包内 `docs/README.md` 与
  `docs/releases/RELEASE-0.45.2.md` 对应构建时 HEAD `ebfa14e`；
  回填提交只改文档、**未重打**，故不对新 HEAD 重算 `mismatch`。

## §5 选中态：经过、结论与物理限制

### 5.1 被否决的方向（存档）

最初实现为「选中带内给偏暗前景**提亮**」+ 内容角色 ≥ 4.5:1、装饰角色 ≥ 3:1。
用户否决：**「文字颜色选中和不选中要一样，只有背景变」**。判断依据：提亮不管朝
哪个方向（向白 / 向黑 / 抬亮度 / 降饱和度）都是在改文字颜色，故方案本身不成立，
不是阈值高低问题。该实现（`_lift_seq` / `_lift16` / `_role_floors`）已整套删除。

### 5.2 `81128d7`：只发背景，前景逐字节不变

- 选中渲染只输出背景指令；同一 cell 的 `fg` 与未选中帧**逐字节相等**；
  带内逐 cell `reverse == False`；带外零变化（含属性位）。
- 实测 **12 个角色 × 3 档前景（truecolor / 256 / 16）= 36 条断言全部 `[ok]`**：
  `text` / `text.strong` / `inline.code` / `code.num` / `text.faint` / `error` /
  `ok` / `block.user` / `table.border` / `link` / `diff.del` / `block.assistant`。
- `none` 档不新增任何 SGR；选中态在无色终端不产生前景/背景转义。

### 5.3 `f953368`：选中底按色档自适应

前景不许动，唯一可调的是底。规则：按（主题, 档位）预置候选 → 淘汰与带内任一前景、
原背景、`canvas` 同 RGB 的候选 → 取「带内最差前景对比度最高」者 → 整条选区共用一个底 →
缓存 256 条。深色主题实测：

| 档位 | 原底 | 现底 | 改前最差 | 改后最差（逐角色带 / 同屏合并带） |
|---|---|---|---|---|
| truecolor | `48;2;77;77;77` | `48;2;59;42;94`（深紫） | 1.128637 | 1.670168 / 1.670168 |
| 256 | `48;5;238` | `48;5;17`（深蓝） | 1.299623 | 2.404755 / 2.404755 |
| 16 | `100` | `44`（`result` / `notice` 单独带为 `107`） | **1.000000** | **4.003957** / 1.863227 |

16 档的 1.00 是「`fg` 与 `bg` 同 RGB、字直接消失」的信息丢失，不是观感偏淡；
本笔把最差提升到 4.003957（测试断言取实测下界 4.0039565）。

### 5.4 六条物理限制（前景不动 + 单一底 + 候选表固定，仍 < 3:1）

不通过调前景凑数，也不写作「已优化」：

| 档位 | 前景 | 选中底 | 对比度 | 原因 |
|---|---|---|---|---|
| truecolor | `table.border` `(70,86,107)` | `(59,42,94)` | 1.670168 | 同带同时有极暗与极亮前景，单一底无法同时满足两者 3:1 |
| truecolor | `text.faint` `(95,110,130)` | `(59,42,94)` | 2.406092 | 同上 |
| truecolor | `code.num` `(95,113,137)` | `(59,42,94)` | 2.507693 | 同上 |
| 256 | `table.border` `(0,95,95)` | `(0,0,95)` | 2.404755 | 邻域深色格已全部枚举 |
| 256 | `text.faint` / `code.num` `(95,95,135)` | `(0,0,95)` | 2.980762 | 同上 |
| 16 | `link` `(0,0,255)` | `44` `(0,0,128)` | 1.863227 | 16 色无混色空间；11 个候选撞前景被排除，剩余 5 个中 `44` 已最优 |

设计口径见 `docs/design/ui/TUI-GAP-2026-10-26.md` §9.7；规范见外层
`.trae/specs/spec.md` R136.23 / R136.24。

## §6 首次产物：含被否实现，已隔离禁止分发

2026-11-08 13:58–14:01 首次构建的三产物（zip / setup / 源码包）及其
`SHA256SUMS`、`xlly-win-cli-…zip.sha256` 共 6 个文件，构建于方向回退**之前**，
含被用户否决的「选中带内提亮前景」实现，**禁止分发**。全部以 Move（未删除）方式
放入根仓 `dist/superseded-0.45.2-pre-revert/`，逐文件原路径、大小、条目数、SHA256
与构建时间见该目录 `SUPERSEDED.md`。本轮重建**未删除**该目录任何文件，也**未删除**
`dist/releases-0.44.0 / 0.44.6 / 0.44.7 / 0.45.0 / 0.45.1` 与既有旧源码包。

## §7 已知偏差（如实）

1. `scripts/bump_version.py` 的旧版本残留扫描把
   `tests/version_consistency_test.py` 的历史注记 `[2026-11-08 0.45.1]` 判为残留，
   脚本退出码 **1**。该命中是模块 docstring 的历史记录，按「历史不改」保留；
   真实版本位以 `check_version.py` 为准（RC=0）。
2. 根仓 `scripts/check_docs.py --strict` 仍有 **17 项**（全部位于 `2026-11-07/`
   未跟踪草稿，加 `.trae/specs/spec.md` 两条盘符告警），本轮**不修**，只记录。
3. Linux / macOS / Termux 产物本轮**未构建**：本机仅 Windows，不产出未验证的假产物。
   复现命令 `cd xlly-harness && python scripts/build_releases.py --skip-win`。
4. QUICK 的 1 红是系统 Python312（3.12.10）缺 `httpx`，且 `asgi.missing_deps()`
   只检查 `starlette` / `uvicorn`、未纳入 `httpx`，故没走 `[skip-env]` 而是分支 C 失败；
   **不是**代码回归（三个相关文件在本区间无改动）。便携 winpython（`httpx 0.28.1`）
   复跑同套件 RC=0。要让门禁解释器闭环，需给系统 Python312 装 `httpx`，或把 `httpx`
   纳入 `missing_deps()`——本版**未改**，只记录。
   > **[2026-11-08 IN-R13 已修]** `asgi.DEP_MODULES` 已补 `httpx`，缺失提示改为逐个点名
   > 并按实际缺包生成 `pip install` 命令；`server_asgi_test` 的跳过热也改为点名缺包。
   > 实测本机系统 Python312：修前 `missing_deps() == []`（故误走分支 C），
   > 修后 `['httpx']` → 正确走 `[skip-env]`，`RC=0`；`XLLY_NO_OPTIONAL=1` 分支同样 `RC=0`。

## §8 重打前置（2026-11-08，三项，先于打包完成）

1. **父仓 gitlink bump**：父仓 `6710161` → `3cc7cdf`；子仓 `fd2033c` → `ebfa14e`；
   gitlink `6e24d80` → `ebfa14e`。区间 **20 个提交**，含 `9c11105`
   （`get_tools()` 冷启动根因修复）、`4e1e495`（撤回误建内层 spec）、`fd2033c`
   （删除 `audit_cli_test` 的 600s 豁免）。仅更新 gitlink 一个路径。
2. **`static_scan_guard` 的 300s 豁免**：本次**保留**，且它是 `PER_SUITE_TIMEOUT`
   中**当前唯一豁免**（`tests/run_quick.py:677-679`）。读数：本机 **77.8s / RC=0**、
   报告方 **77.4s**、冷盘（干净 clone / 首次无 pyc）**138s**；对 300s 余量
   **3.86× / 3.88× / 2.17×**。冷盘 2.17× 在黄灯线，故带**发布后必办**：
   删豁免压回 120s，或优化 `static_scan_guard` 使冷盘 ≤40s。
   **不许新增第二条豁免**；这是「经过一次有意识的例外决定」（R136.39）。
   > **[2026-11-08 「发布后必办」已执行]** 审计器算法优化后，豁免 **300s → 150s**
   > （只降不升）。新读数：热盘 **57.5s**、冷盘（robocopy 干净副本 / 无 pyc）**71.4s**，
   > 均 RC=0；对 150s 冷盘余量 **2.10×**，已离开黄灯线。上段 138s/2.17× 保留为历史快照。
3. **无来源评测报告移出打包面**：未跟踪的 `docs/eval/p1_vs_pn_20261108.md`
   与 `20261107` 版只差一行生成时间（`1 insertion(+), 1 deletion(-)`），不能自证
   独立重跑。已 Move（只移不删）到 `runtime/tmp/eval-unverified-20261108/`。
   因打包链是**目录遍历**而非 `git ls-files`，未跟踪文件本会进包，必须物理移出
   （机制与判据边界见 §2 末条与 R136.40）。
   **再生事实**：该文件由 `tests/eval_pn.py:365` 在 QUICK 中自动重写，本轮
   18:35:37 再次生成同名文件（与隔离件仅差生成时间行），已二次 Move 为
   `p1_vs_pn_20261108.quick-1835.md`（只移不删）。因此"移出"不是一次性动作：
   每次打包前须在 QUICK 之后复查该路径为空；长期解为打包链排除 `docs/eval`
   （本版未改脚本与忽略规则）。

> 上一批三产物（`f953368` 基线）已整体隔离到
> `dist/superseded-0.45.2-pre-revert/round2-20261108-1804/`，登记见该目录
> `SUPERSEDED.md` 第二批；只移不删。

## §9 打包来源收口（IN-R9–IN-R12，2026-11-08 后续轮）

> **【编号更正 · 2026-11-09】** 本节原写作内层 `R9`–`R12`，与外层
> `.trae/specs/spec.md` 的 §R9–§R12 真撞号；现内层编号统一加 `IN-` 前缀
> （合并方案见外层 spec R136.65）。原文措辞保留在上句括注与本注中，正文一律用
> `IN-` 形式；内层 `R13` / `R13-2` 同理改为 `IN-R13` / `IN-R13-2`。

### 9.1 IN-R11 生成物目录排除：口径写在哪、以后怎么覆盖

- **唯一口径**：`xlly-harness/scripts/package_rules.py::GENERATED_DOC_DIRS`
  （当前 `("evidence", "eval")`，作用于 `docs/` 下一级子目录）。
- **三条链共用**：
  1. 根仓 `scripts/build.py`（源码包）——`_select(..., skip_prefixes=GENERATED_DOC_DIRS)`；
  2. 内层 `scripts/build_win_package.py::_ignore()`（Windows 便携包）；
  3. 内层 `scripts/xlly_pack.py::stage()`（POSIX/云包，`copy_tree` 的 skip 元组）。
- **以后新增同类生成目录**：只往 `GENERATED_DOC_DIRS` 加一项即可三条链同时生效；
  **不要**在单个脚本另写黑名单（这正是 `docs/eval` 曾被三条链同时漏掉的原因）。
- 未被跟踪的 `docs/eval/p1_vs_pn_2026*.md` 与跟踪在库的 12 个 `docs/eval/*.md`
  现在都**不会被卷进产物**；§8.3 的「每次打包前手动复查 + 物理移出」不再是长期手段。

### 9.2 IN-R12 来源改造：两条链各选一种，理由如下

| 链 | 方案 | 理由 |
|---|---|---|
| 源码包 `dist/xlly-src-*.tar.gz` | **跟踪清单**（`git ls-files`） | 包内只含 Git 跟踪文件，未跟踪文件物理上进不了包；构建输出实测「非跟踪/生成物 0」 |
| Windows 便携包 `xlly-*-win64.zip` | **包内非跟踪文件硬判据** | 该包按定义含 `runtime/winpython`（嵌入式解释器）、`runtime/py-libs`（本就不入库），改成清单驱动会打不出「解压即用」的包；故退一步做事后硬判据 |

- 硬判据实现：`build_win_package.py::_audit_untracked()`，白名单 `UNTRACKED_ALLOW`
  （`runtime/`、`data/`、`README-CLI.txt`、`启动-CLI-Windows.bat`），白名单外即
  `return False` → `main()` 拒绝出包。
- **判据在构建输出里可见**（原文摘录）：
  - Windows：`[ok] 包内文件 5869；跟踪 1714；白名单非跟踪 4155；白名单外非跟踪 0`
  - 源码包：`[ok] 包内复核：1430 个文件；来源=git ls-files；非跟踪/生成物 0`
- **判据首跑即抓到真缺陷**：对旧 `dist_win` 审计得到
  `xlly-harness/scripts/test_budget_pct.py.bak`（白名单外 1 条）。根因是
  `SKIP_SUFFIX` 只有 `.bak-`/`.bak_`，裸 `.bak` 漏网；已补 `.bak`。
- 附带修复（同批）：`build.py::_audit_package()` 对成品 tar 逐成员复核
  「必须来自跟踪清单且不命中生成物目录」；不一致则拒绝发布。

### 9.3 IN-R9 gitlink 收口

- 收口前：外层 `89ad2bc`，gitlink 仍指 `ebfa14e`（内层实际 HEAD 已到 `4d6d533`）。
- 本轮内层先落入打包改造提交 `4a4564f`；并行会话随后提交 M20 颜色修复到 `2126776`。
- 两个打包快照：一轮 `2126776`（读数见 §9.4）、二轮 `4b05bb1`（读数见 §9.4.1）。
  二轮之后只剩本证据目录的文档提交；**gitlink 收口到内层最终 HEAD**（外层只 add
  `xlly-harness` 一个路径）。证据目录不参与打包，故文档提交不改变包内容与读数。

### 9.4 IN-R10 重打包读数（打包快照 `2126776`；对最终 HEAD `1473f5c` 复测读数一致，如实）

产物（同目录 `SHA256SUMS.txt` 已重生成）：

| 产物 | 大小 | SHA256 |
|---|---|---|
| `dist/xlly-src-0.45.2-2026-11-08.tar.gz` | 21,442,727 B | `9bc6ebab…cf9acd` |
| `dist/releases-0.45.2/xlly-0.45.2-win64.zip` | 89,736,656 B | `b1eebcea…ed5dd47` |
| `dist/releases-0.45.2/xlly-0.45.2-win64-setup.cmd` | 122,804,516 B | `8d6eb6c8…6480540b` |

逐文件对账（`git cat-file --batch` 取 HEAD blob，两侧 CRLF→LF 归一）：

| 产物 | 包内文件 | 可比对（跟踪） | =HEAD | 仅 CRLF | **mismatch** | 非跟踪 |
|---|---|---|---|---|---|---|
| 源码包 | 1430 | 1430 | 1188 | 240 | **2** | **0** |
| Windows 包 | 5869 | 1714 | 1355 | 355 | **4** | **4155**（全部命中白名单） |

- **排除复核**：源码包 `docs/eval` = 0、`docs/evidence` = 0；Windows 包同为 0/0。
- **复测**：对最终 HEAD `1473f5c` 重跑同一对账脚本，两包读数与上表**完全一致**
  （源码包 mismatch 2 / 非跟踪 0；Windows 包 mismatch 4 / 非跟踪 4155）。
- `mismatch` 命中项**全部是并行会话当时未提交的在途改动**，非本次改造引入：
  - 源码包：`xlly_harness/server/asgi.py`、`tests/server_asgi_test.py`
  - Windows 包：上述两项 + `scripts/config_consumer_audit.py`、`scripts/orphan_audit.py`
  - 已对这 4 个文件执行 `py_compile` 全部通过，排除「半写截断」。
- **未闭合**：`mismatch` 不能在本轮归零——并行会话仍在持续编辑/提交，重打只会
  再次卷入在途改动。待其提交后按同一命令复测，预期归零（跟踪项与非跟踪项
  的分类规则不变）。

### 9.4.1 第二轮（打包快照 HEAD `4b05bb1`，最终读数，如实）

并行会话在二轮前提交 `4b05bb1`（asgi 缺依赖补 httpx、两共用审计器算法优化），
正是第一轮 `mismatch` 命中的四项；随后按新 HEAD 重打。

| 产物 | 大小（B） | SHA256 | 包内文件 | 可比对 | =HEAD | 仅 CRLF | **mismatch** | 非跟踪 |
|---|---|---|---|---|---|---|---|---|
| 源码包 | 21,446,247 | `f56fa21c784ae6df0206d02652e5bbde7e1bfd11b049ccb08f16ee7018baf12e` | 1430 | 1430 | 1185 | 239 | **6** | **0** |
| Windows 包 | 89,740,221 | `1d58be24e01dd8c1fcdbc55d34986ee65344d7a436a3658e664484bae0f9f125` | 5869 | 1714 | 1353 | 355 | **6** | **4155**（全白名单） |
| setup | 122,809,392 | `d6920cbfc3a87602eb660a342c13215fcf154357a1e786a168480ef45039988f` | — | — | — | — | — | — |

- `mismatch` 6 项**全部是并行会话当时未提交**的 TUI 编辑：
  `xlly_harness/cli/{tui_composer_view,tui_dlgview,tui_footer_view,tui_popup_view,tui_roles,ui_spec}.py`。
- `docs/eval`、`docs/evidence` 在两包中均为 **0**；源码包非跟踪 **0**；Windows 包白名单外 **0**。
- 构建输出原样：`[ok] 包内文件 5869；跟踪 1714；白名单非跟踪 4155；白名单外非跟踪 0`。
- 结论：排除规则与来源改造已生效；剩余 `mismatch` 纯由并行在途改动造成，
  待其提交后重打即归零（跟踪/非跟踪分类规则不变）。

### 9.4.2 第三轮（IN-R9 收口后复打，内层 HEAD `8d5efa8`，截至本笔的真实读数）

IN-R9 收口：内层 `4b05bb1 → 8d5efa8`（仅 `docs/evidence` 文档），外层 `80a4f61 → 2be6d18`
（gitlink `1473f5c → 8d5efa8`，只 add `xlly-harness`）。

| 产物 | 结果 | 大小（B） | SHA256 | 包内文件 | =HEAD | 仅 CRLF | **mismatch** | 非跟踪 |
|---|---|---|---|---|---|---|---|---|
| 源码包 | 出包成功 | 21,446,247 | `69ec3e5fff90fd8012efa10bf62068ab1f6262e2b2fe9160abb1d83ed8e0b669` | 1430 | 1185 | 239 | **6** | **0** |
| Windows 包 | **拒不出包** | — | — | — | — | — | — | — |
| setup | 依赖 Windows 包，未产出 | — | — | — | — | — | — | — |

- 源码包尺寸与第二轮**完全相同**（21,446,247 B），仅 gzip 头 mtime 不同导致 SHA 变化；
  说明 `8d5efa8` 相对 `4b05bb1` 只改了不参与打包的 `docs/evidence`，
  「文档提交不改变包内容」这句话在本轮得到实测印证（不是推理）。
- 源码包 `mismatch` 仍是那 6 个并行在途 TUI 文件（§9.4.1 同名单），非跟踪 **0**；
  包内复核行：`[ok] 包内复核：1430 个文件；来源=git ls-files；非跟踪/生成物 0`。
- **Windows 包被硬判据拦下**（IN-R12 判据第三次生效，前两次见 §9.2 `.bak` 与 §9.4.1）：
  ```
  [!!] 包内文件 5870；跟踪 1714；白名单非跟踪 4155；白名单外非跟踪 1
       - 白名单外非跟踪：xlly-harness/tests/tui_focus_fg_test.py
  [!!] 包内出现白名单外的非跟踪文件，拒绝出包（见上列清单）
  ```
  该文件是并行会话 2026-11-08 19:28 新建、尚未提交的测试（`py_compile` 通过，
  非半写截断）。它不在 HEAD tree 里，按设计不得进包，也**不得**为它开口子加白名单
  （白名单只收构建期生成物）。因此本轮 Windows 包与 setup 的读数**不存在**；
  不编造、不用上一轮数字冒充。
- 待并行会话提交该测试后，按同一命令复跑即可补齐：
  `python scripts/build_win_package.py --no-net` → 临时脚本补 releases/ + `SHA256SUMS`
  → 同一对账脚本重算。
- 留档：第二轮三件产物整体 Move 到 `dist/_attic-4b05bb1/`（`dist_win`、`releases-0.45.2`、
  源码包），未删除任何文件。

### 9.4.3 第四轮（拦截文件提交后补齐，内层 HEAD `4f7ca91`，2026-11-08 19:55–20:00）

触发：改色线把 `tests/tui_focus_fg_test.py` 连同 7 个源码文件、3 个测试文件提交，
内层 `ee68933 → 6cc8c1e → 4f7ca91`；外层 `fc2e97e → b53d44d → fe3e4d1`。
本轮会话在 `fe3e4d1` 之上线性提交，未与改色线互相覆盖。

| 产物 | 大小（B） | SHA256 | 包内文件 | 可比对 | =HEAD | 仅 CRLF | **mismatch** | 非跟踪 |
|---|---|---|---|---|---|---|---|---|
| 源码包 | 21,455,087 | `2b55dbe41c0b6c3ebca37dbb3c781af5e4102d6331cfcb95dba027004b3719bb` | 1431 | 1431 | 1191 | 240 | **0** | **0** |
| Windows 包 | 89,751,827 | `9a83b7459fc923e09b55c146f345d6c41c260ac99aba59c401d14d44b2e574b1` | 5870 | 1715 | 1358 | 356 | **1** | **4155**（全白名单） |
| setup | 122,825,276 | `d37b8c082a014056e01c1f21c2b9872f5a649889bc70ef2811e623f77ea6236c` | — | — | — | — | — | — |

- **硬判据这次通过**（原样输出）：
  `[ok] 包内文件 5870；跟踪 1715；白名单非跟踪 4155；白名单外非跟踪 0`
  —— 与第三轮 `白名单外 1` 对照，差别只有一项：该测试已被提交、进入跟踪清单。
  判据没有放宽，白名单没有新增任何条目。
- **源码包 `mismatch` 归零（1431/1431 比对，0 不符）**。文件数 1430 → 1431 的 `+1`
  就是新提交的 `tests/tui_focus_fg_test.py`；7 个改色源码文件在 `xlly_harness/` 内一并更新。
  包内复核行：`[ok] 包内复核：1431 个文件；来源=git ls-files；非跟踪/生成物 0`。
- **Windows 包唯一 mismatch**：`xlly-harness/scripts/orphan_audit.py` —— 仪器性能线的
  在途改动（工作区 `+106/−29`，尚未提交）。按约定**如实标为在途改动**，不回退、
  不为其改判据。该文件位于 `scripts/`，而源码包不含 `scripts/`，所以源码包为 0。
- 禁用目录独立复核：zip 5870 条目、tar 1431 条目中 `docs/eval` 与 `docs/evidence`
  命中**均为 0**。
- 留档：第三轮源码包 Move 到 `dist/_attic-8d5efa8/`；第二轮三件产物在
  `dist/_attic-4b05bb1/`。均只移不删。

### 9.5 只移不删留档

旧产物整体移入（未删除）：`dist/_attic-ebfa14e/`（gitlink 收口前一轮）、
`dist/_attic-4a4564f/`（快照前一版，含当时 `dist_win` 与 releases 目录）。
