# RELEASE 0.45.2（2026-11-08）

> 版本单一源：`pyproject.toml`（0.45.2）。本版是 **0.45.1 之后的补丁版**：
> 两条 TUI 线（选中态渲染、复制链路四条修复）落库收口 + 行数棘轮压回 +
> 复制线测试接入快组门禁。无新功能，按补丁位递增。

## 1. 两条 TUI 线收口

- **选中态渲染**（`846a187` / `ead4f0f`）——**方向已撤销，判据改用 R136.23**。

  > **【已撤销 · 2026-11-08 · 用户否决】** 原文写的是「内容角色 ≥ 4.5:1、装饰角色
  > ≥ 3:1、只做加亮方向、16 色先判达标再提亮」。该方案被用户否决：提亮不管朝哪个
  > 方向都是在改文字颜色；用户要求是**前景逐字节不变、只有背景变化**。
  > 以下原文保留作存档，不再作为实现或验收依据。

  ~~内容角色（`text` / `text.strong` / `inline.code` / `block.assistant` / 块轨道
  `rail`）≥ 4.5:1，装饰角色（边框 / 分隔符 / 行号 / 元信息 / `dim`）≥ 3:1；
  只做加亮方向、只作用选中列区间内、出带即还原。16 色档先判达标再提亮（已达标
  零字节，`90` 与选中底同亮度，只能落 `97`）；浅色主题选中底为浅灰、向白提亮物理
  够不着时保持原字节，不反向压暗。~~

  **现行判据（R136.23，取代上述原文）**：选中渲染**只允许输出背景指令**；
  同一 cell 的 `fg` 必须与未选中帧**逐字节相等**；带内逐 cell 断言
  `reverse == False`；`bg` 由该档位候选按带内前景自适应挑选（见设计文档
  §9.7），且不与带内任一前景同 RGB；
  **truecolor / 256 / 16 / `none` 四档各验**；带外零变化（含属性位）。
  原 `_lift_seq` / `_lift16` / `_role_floors` 属被否方向，已由 `81128d7` 整套删除。
  实测：12 个角色 × 3 档（truecolor / 256 / 16）共 36 条断言，`fg` 全部与未选中帧
  逐字节相等、`reverse == False`、带内 `bg` 一致且不等于原底。
- **选中底按色档自适应**（`f953368`）：选中背景不再写死，改由该档位候选底按带内
  前景挑选，且不同屏出现同 RGB；消除 16 色档「选中后与 `90` 同亮度、字消失」。
  16 档带内最差前景对比度由 **1.00 → 4.00**（实测下界 4.003957）；
  六条物理限制组合逐条见设计文档 §9.7、证据 `docs/evidence/0.45.2/README.md` §5。
- **复制链路**（`f5b46a4`）：①复制源走无装饰层（`decorate=False`），不从渲染行
  删字符串对抗 UI 覆盖；②收敛判据用真实 `mouse_release` / `focus_out` / 任意非
  鼠标键 / 坐标落网格外 / 连续 3 秒无鼠标事件，**不用**「任意未按键 motion」
  （`posix_key` 解析阶段已折算掉按键位）；③OSC 52 三态 `ok`/`sent`/`failed`，
  只有 `ok` 算成功，`sent` 走 `copy_unverified` 文案；④冷点胶囊从命中图判定
  行归属，不依赖上一次悬停。

## 2. 行数棘轮压回

`252f98a`（0.45.1 版本位收口）把 `tui_app.VERSION` 改为派生时新增
`from .. import __version__` 与一行空行，净 +1，使 `tui_app.py` 从 164 增到 165，
违反 `APP_MAX_LINES = 164` 且同笔未调水位。本版把 import 并进既有组、去掉多余
空行，实测 **165 → 164**；水位常量与测试断言均未改，行为未变。

## 3. 门禁接入

`tests/run_quick.py` 的 QUICK 清单 **393 → 395**：新增
`tui_copy_clean_source_test.py`、`tui_copy_osc52_test.py` 两项登记
（`tui_drag_abort_test.py` / `tui_code_block_copy_test.py` / `tui_app_test.py`
已在 `af44dcd` 登记，本次只做核实）。四个文件均不接收透传参数，按
`("xxx.py", False)` 形式登记，用 `sys.executable` 在 `tests/` 目录语义下调用。

## 4. 发布面

- 打包流程：Windows zip → setup → 源码包 → 反算 `SHA256SUMS` → 内容=HEAD 校验。
- **【首次产物已隔离 · 2026-11-08】** 本版首次构建的三产物含被否决的「选中带内提亮前景」
  实现，**禁止分发**，已整体 Move（未删除）到根仓
  `dist/superseded-0.45.2-pre-revert/`（6 个文件，含 `.sha256` 伴随文件）；逐文件原路径、
  大小、条目数、SHA256 与构建时间见该目录 `SUPERSEDED.md`。
- **【已重建 · 2026-11-08 14:38–14:41】** 按 `81128d7`（只发背景）+ `f953368`（底色档
  自适应）就地重建三产物。**该批已因版本落后被隔离**（见下一条）。
- **【重打终版 · 2026-11-08 18:05–18:10】** 基线前移到内层 `ebfa14e`
  （父仓 gitlink `3cc7cdf`），较上一批多 **20 个提交**，含 `9c11105`（`get_tools()`
  冷启动根因修复）、`4e1e495`（撤回误建内层 spec）、`fd2033c`（删除 `audit_cli_test`
  600s 豁免）。三产物：
  - zip 89,753,927 B / 5,881 条目 / **1,682·5·4,194·0**；
  - setup 122,828,150 B / 1 条目（载荷同上）；
  - 源码包 21,604,632 B / 1,453 条目 / **1,432·0·21·0**；
  - 两包 `docs/evidence` 条目数均为 **0**，`不符 / mismatch` 均为 **0**。
  终版读数、四类计数与取文件机制见
  [`docs/evidence/0.45.2/README.md`](../evidence/0.45.2/README.md) §2。
- **【第二批隔离 · 2026-11-08】** 上一批（14:38–14:41）三产物与两份清单共 8 个文件，
  以 Move（未删除）放入 `dist/superseded-0.45.2-pre-revert/round2-20261108-1804/`，
  登记见该目录 `SUPERSEDED.md` 第二批。先移后打，避免新版源码包同日期就地覆盖。
- **【无来源文件移出打包面 · 2026-11-08】** 未跟踪的 `docs/eval/p1_vs_pn_20261108.md`
  （与 `20261107` 版只差一行生成时间，无法自证独立重跑）已 Move 到
  `runtime/tmp/eval-unverified-20261108/`；因打包链是**目录遍历**而非 `git ls-files`，
  未跟踪文件本会进包，故必须物理移出。机制与判据边界见 R136.40。
  **再生风险**：该文件由 `tests/eval_pn.py:365` 在 QUICK 中自动重写，本轮 18:35:37
  再现同名文件并二次隔离为 `p1_vs_pn_20261108.quick-1835.md`；打包前须复查该路径
  为空（长期解为打包链排除 `docs/eval`，本版未改脚本与忽略规则）。
- `docs/evidence` 仍在三处发行白名单外（两包证据条目数实测为 0）。
- 本轮**未删除任何历史版本**：`scripts/build.py` 的 `_prune_old` 默认只留上一版
  源码包，本轮以 `--keep-all` 跳过清理；`dist/superseded-0.45.2-pre-revert/`
  两层共 14 个文件全部保留。

- **【POSIX 六件套补齐 · 2026-11-09】** 补出 Linux / macOS / Termux 三端 6 个产物，
  源码基线锁定内层 `b4b68cc`；逐成员校验 `mismatch` 全为 **0**。作废的三轮中间件
  已 Move 到根仓 `dist/superseded-0.45.2-posix-firstbuild/`（含 `SUPERSEDED.md`）。
  详见 §6。

## 5. 升级注意

- 备份文件后缀 `_BAK_TAG` 随版本变为 `0.45.2`；旧备份不受影响，仍可回滚。
- 改版本号请直接跑 `python scripts/bump_version.py <X.Y.Z>`。该脚本的旧版本残留
  扫描会把 `tests/version_consistency_test.py` 里的历史注记
  `[2026-11-08 0.45.1]` 判为残留（属文档注记，按「历史不改」保留），
  因此本版 bump 的脚本退出码为 1；真实版本位以 `check_version.py` 为准。

## 6. POSIX 发布产物补齐（2026-11-09）

### 6.1 需求判定：POSIX 端不是「纯源码包」

依据 `scripts/build_releases.py` L109–L166 与 `dist/releases-0.45.2/README.txt`：
Linux / macOS 安装器**必须内嵌** `runtime/linux`、`runtime/macos`（解包即用，
不依赖系统 python3）；Termux 因 ABI 差异**不带**运行时，用 `pkg install python`。
`xlly-<ver>-posix.tar.gz` 是 Linux 自包含载荷，同样带运行时。

本机实测 `runtime/linux`（ELF，140.26 MiB）与 `runtime/macos`（Mach-O 64，
60.70 MiB）**都在盘**，所以六件套全部可出，没有「缺 runtime 只能出源码包」的分支。

纯源码包是另一条链：`scripts/build.py` 的 `xlly-src-<ver>-<date>.tar.gz`。本版在
`releases-0.45.2/` 里另有 `xlly-0.45.2-posix-src.tar.gz`（口径 = `build.py::_select`）。

### 6.2 构建口径

- **来源 = 锁定提交 `b4b68cc`** 的 `git ls-tree` 清单 + `git archive` 内容，
  不走工作区。**当前工作区有 49 处未提交改动**，其中 `scripts/orphan_audit.py`
  属另一条线在改，绝不能进包。
- 排除口径沿用 `scripts/package_rules.py`：`GENERATED_DOC_DIRS=("evidence","eval")`。
- **没有走 `build_releases.py`**：该链经 `xlly_pack.stage()` 的 `os.walk` 收文件，
  会把 5 个未跟踪文件卷进包（`tests/tui_*_bugfix_test.py` 等）。
  改用一次性构建器（`runtime/tmp/build_posix_0452.py`，未入库）复刻同一命名与
  安装器模板。**未修改任何既有脚本。**

### 6.3 终版读数

| 产物 | 字节 | 条目 | 四类计数 |
|------|------|------|----------|
| `xlly-0.45.2-posix-src.tar.gz` | 21,383,536 | 1,432 | **1,432 · 0 · 0 · 0** |
| `xlly-0.45.2-posix.tar.gz` | 53,338,125 | 7,596 | 代码 **1,640·0·0·0** + 运行时 5,954 + seed 2 |
| `xlly-0.45.2-linux-install.sh` | 72,060,220 | 载荷 7,596 | 同 `posix.tar.gz` |
| `xlly-0.45.2-macos-install.sh` | 39,018,118 | 载荷 4,586 | 代码 1,640·0·0·0 + 运行时 2,944 + seed 2 |
| `xlly-0.45.2-termux-install.sh` | 8,814,864 | 载荷 1,642 | 代码 1,640·0·0·0 + seed 2 |
| `xlly-0.45.2-posix-install.sh` | 72,060,220 | = Linux | 字节一致 |

四类计数顺序：`=HEAD / 仅CRLF / mismatch / 非跟踪`。
`docs/eval` 与 `docs/evidence` 在两包内命中均为 **0**。
内嵌 `runtime/python/bin/*` 权限实测 **0755**（首版误写 0644，已修）。

`SHA256SUMS` 8 行，Windows 两行未变（`d37b8c08…`、`9a83b745…`）：

```
503e420c3c490d8daaa7abede80207cf687123ba31bdebe2a7592f78ed41a437  xlly-0.45.2-linux-install.sh
e4d923494dc03c5636a1141d8bbb8360c5342297f14de021c3e446cea3d45010  xlly-0.45.2-macos-install.sh
503e420c3c490d8daaa7abede80207cf687123ba31bdebe2a7592f78ed41a437  xlly-0.45.2-posix-install.sh
3f4c22ace1c47f4d89c12b2b35fb37a37156a8abb3fa396f28ccb621b0351e10  xlly-0.45.2-posix-src.tar.gz
2782e7732287abdd7770acdbfb7f3699fd8a5205ca3942a505b9cc47f5e944cd  xlly-0.45.2-posix.tar.gz
c895171ec534f8fabe10e3290eb8dd55732973420b954cb60b4a7b9d91148467  xlly-0.45.2-termux-install.sh
d37b8c082a014056e01c1f21c2b9872f5a649889bc70ef2811e623f77ea6236c  xlly-0.45.2-win64-setup.cmd
9a83b7459fc923e09b55c146f345d6c41c260ac99aba59c401d14d44b2e574b1  xlly-0.45.2-win64.zip
```

### 6.4 未验证项（不得当作已通过）

- 三端安装器**只在 Windows 上做了包结构校验**（成员数、成员内容对 HEAD、权限位），
  **未在真实 Linux / macOS / Termux 机器上执行过 `sh install.sh`**。
- 内层 HEAD 在构建期间被另一条线从 `6a8ad9b` 推进到 `b4b68cc`（后又前进），
  本批产物只对 `b4b68cc` 负责；对当前 HEAD 需重新构建才是最新。
- `dist/` 在根仓 `.gitignore` 内，产物**不入库**，只做本地保存。

