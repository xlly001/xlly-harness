# TUI 渲染接线：新令牌 / flex 几何 / Dialog 卡片（2026-11-10）

> 本轮把此前「独立但未接线」的三组模块接到**真实渲染路径**：
> `theme_tokens` + `tui_palette`（取色）、`tui_box`（几何）、
> `tui_widgets.Dialog/Button`（提问卡片）。
> 判定标准不是"看起来变了"，而是**接线前后完整帧字节的 SHA256 对照**。

## 1. 定位：主渲染入口与两条既有路径

| 项目 | 结论 |
|---|---|
| 主渲染入口 | `xlly_harness/cli/tui_frame.py` → `render_frame(st, cols, rows)` → `_render_frame_inner()` |
| 取色路径 | `render_frame` → `tui_roles` / `tui_text` → `ui_spec.style()` / `role_spec()` → `_THEME_FG` / `_THEME_BG` 覆盖表 |
| 几何路径 | `tui_layout.body_cols()` / `_sidebar_width()`（`SIDEBAR_GAP=7`）→ `_rf_setup()` 的正文/分隔带/侧栏三段 |
| 提问卡片 | `tui_panelview.ask_panel()` → 被 `tui_hit.ask_click_hit()` 按 spans 命中 |

`ui_spec` 是**唯一真实取色源**：所有 `style()` 最终都读它。因此接线没有在渲染器里
再造第二套色表，而是把新令牌**翻译成 ui_spec 的角色覆盖**（见 §2）。

## 2. 接线架构：一层薄适配 `tui_render_bind.py`

| 新模块 | 接线点 | 方式 |
|---|---|---|
| `tui_palette` + `theme_tokens` | `tui_frame._render_frame_inner` 首行 | `_bind.bind_theme(st.theme)` 把 15 语义角色按 `LEGACY_FG_MAP` / `LEGACY_BG_MAP` 写进 `ui_spec._THEME_FG/_THEME_BG`；之后 `style()` / `role_spec()` 全部同源 |
| `tui_box` | `tui_layout.body_cols` | `split_columns(cols, side, gap)`：`[body flex:1][gap fixed][side fixed]` 行布局，取 `body.rect.w` |
| `tui_widgets` | `tui_panelview.ask_panel` | `ask_card(...)`：`Dialog` 画圆角边框 + 正文折行 + 按钮行；`spans` 与 `Dialog._button_cells` 同源 |

开关（2026-11-10 已拆两半，见 §26）：`XLLY_TUI_BIND_COLOR` 控制取色（默认
`0`，即旧取色表），`XLLY_TUI_BIND_GEOM` 控制几何/组件（默认 `1`）。
旧整包开关 `XLLY_TUI_BIND` **已移除**；本文 §3–§25 出现的 `BIND=0/1`
是历史简写，等同 `XLLY_TUI_BIND_COLOR=0/1`。

实现要点（踩坑后固化）：

1. **背景表必须基于当前主题复制再覆盖**。首版整体替换 `_THEME_BG`，浅色主题的
   canvas 覆盖丢失、整帧回落到深色底（快照 04/06/08 抓到 `48;2;11;15;21`）。
   现在先 `U.set_theme("light"/"dark")` 重建干净基表，再只覆盖
   `canvas/surface/elevated/sel`（HC 额外 `sunken`）；与基色等价的角色不覆盖，
   保住 `x256` 档位修正。
2. **关闭开关时提问面板必须逐字节复现旧实现**。`Dialog` 的结构改动不随开关变化，
   因此 `ask_card` 在关闭时走 `_legacy_ask`。
3. `tui_frame._sel_candidates` 对未登记主题（`high-contrast`）按明暗回退，
   修掉旧实现的 `KeyError` 整帧中断。

## 3. 快照场景与 SHA16

10 个场景，覆盖 60/80/100/120/160 列、dark/light 两套主题、对话框、侧栏、底栏：

| 场景 | 终端 | 主题 | 接线前 bytes / sha16 | 接线后 bytes / sha16 | 差异性质 |
|---|---|---|---|---|---|
| 01-chat-60-dark | 60×24 | dark | 4355 / `cf31d65da89321e6` | 4358 / `072d4f41760acaab` | 纯取色 |
| 02-chat-80-dark | 80×24 | dark | 5556 / `dc2fed4132aef1fb` | 5559 / `6cd0df00247c14e9` | 纯取色 |
| 03-chat-120-dark | 120×32 | dark | 8161 / `7995ad41c3a6da61` | 8162 / `fef9395674b21c02` | 纯取色 |
| 04-chat-80-light | 80×24 | light | 5856 / `ea0d0c6028711919` | 5794 / `d0eb78279ed3ae32` | 纯取色 |
| 05-sidebar-160-dark | 160×40 | dark | 14560 / `c9ea66bab57bbee4` | 14576 / `e187c175a7c9ef3e` | 纯取色（含侧栏） |
| 06-sidebar-160-light | 160×40 | light | 15158 / `82a79b9ed4147a3b` | 15093 / `62a28d579df10852` | 纯取色（含侧栏） |
| 07-palette-80-dark | 80×28 | dark | 5601 / `ca9b001a61569ec2` | 5605 / `2925cf3b9a94c83b` | 纯取色 + 聚焦底跳档 |
| 08-sessions-120-light | 120×28 | light | 5814 / `ab4b0a3d0b7904e6` | 5806 / `58a582dbf635d615` | 纯取色 + 聚焦底跳档 |
| 09-ask-80-dark | 80×24 | dark | 5738 / `56759989f774a47a` | 6440 / `eb8d8fd6699cd9a9` | **结构变化**（见 §5） |
| 10-plan-100-dark | 100×30 | dark | 7603 / `7e7465873516edf3` | 7602 / `6ecf4b6d064f2e7d` | 纯取色 |

**关闭开关的回归证据**：`XLLY_TUI_BIND=0` 重跑同一组场景，10/10 与接线前
**逐字节相同**（sha16 全部一致），证明「界面变化只来自接线，不来自别的改动」。

> 【基线漂移修正，见 §15】本表采集于 HEAD=`9ff45d3` 时刻。之后并行线
> `cd4cfff`（选中/聚焦只改底色）改了 `tui_roles.focus`，**未接线**的 08 场景
> 字节也随之变化。现以 §15 的「干净 HEAD」基准为准：08 的接线前/后两列在 §15
> 被刷新，其余 9 个场景两套基准逐字节一致。

复现命令：

```
python tests/tui_render_snapshot.py --out outputs/tui-render-before   # 旧实现（BIND=0）
python tests/tui_render_snapshot.py --out outputs/tui-render-after    # 新实现
python tests/tui_render_snapshot.py --compare outputs/tui-render-before outputs/tui-render-after
```

## 4. 差异全量归类（不是"挑几处看看"）

对 9 个非结构场景做**令牌级**对照，而不是字节偏移比对（换色会改变 ANSI 数字
位数，逐字节比会把对齐漂移误判成结构差异）：

- 文本令牌：逐字节相同；
- SGR 令牌去掉 RGB 三元组后：粗体/反显/重置等参数完全相同；
- 每个 RGB：必须落在「旧色 → 旧角色 → 调色板新色」候选集合，或聚焦底候选跳档。

结果（0 = 没有无法解释的颜色）：

| 场景 | 令牌数（前/后） | 文本 | 非色参数 | 颜色令牌变化 | 越界色 |
|---|---|---|---|---|---|
| 01-chat-60-dark | 325/325 | 同 | 同 | 55 处 | 0 |
| 02-chat-80-dark | 376/376 | 同 | 同 | 60 处 | 0 |
| 03-chat-120-dark | 456/456 | 同 | 同 | 66 处 | 0 |
| 04-chat-80-light | 376/376 | 同 | 同 | 77 处 | 0 |
| 05-sidebar-160-dark | 842/842 | 同 | 同 | 132 处 | 0 |
| 06-sidebar-160-light | 842/842 | 同 | 同 | 210 处 | 0 |
| 07-palette-80-dark | 389/389 | 同 | 同 | 61 处 | 0 |
| 08-sessions-120-light | 242/242 | 同 | 同 | 31 处 | 0 |
| 10-plan-100-dark | 478/478 | 同 | 同 | 70 处 | 0 |

结论：9 个场景的**全部**差异都是取色表替换（含 1 类派生：聚焦底跳档，见 §6），
没有隐藏的排版/文案/粗体变化。**归类：有意改进，0 回归。**

## 5. 09-ask：唯一的结构变化

旧提问面板是 2 行纯文本（问题行 + 按钮行）；新实现是 `Dialog` 卡片（顶边框、
正文、按钮行、底边框），高度 2→4 行。帧预算随之变化，聊天记录视口少 2 行：

```
接线前                          接线后
00 …（342 行，省略）            00 你：帮我核验这 3 个地址的风险（第 342 次重放）
01 ────────────────             01 助手：好的，我先逐条跑合约检测。
02 你：帮我核验这 3 个地址…     02   · 0xabc… ：低危
03 助手：好的，我先逐条跑…      03   · 0xdef… ：中危（授权额度异常）
04   · 0xabc… ：低危            04   · 0x987… ：低危
05   · 0xdef… ：中危            05 ╭─  ──────────────────────────────╮
06   · 0x987… ：低危            06 │ ? 允许执行写入吗？             │
07 ? 允许执行写入吗？           07 │ [ 允许 ] [ 拒绝 ] [ 跳过此问 ] │
08 [ 允许 ] [ 拒绝 ] [ 跳过 ]   08 ╰────────────────────────────────╯
```

逐条判定：

1. 卡片四边边框与内边距：**有意改进**（组件化，按钮与正文同一套几何）。
2. 聊天视口少 2 行：**有意改进的副作用**（面板占位从 2 行变 4 行；
   `_panel_rows` 与帧预算仍一致，无重叠、无越界）。
3. 按钮间距由 2 空格变 1 空格：**有意改进**（`Dialog._button_cells` 统一间距）。
4. 空标题槽保留 2 列空白（`╭─  ───╮`）：**已知外观**，Dialog 顶边框的空标题格式，
   未新增文案。
5. 颜色：同 §4，属令牌替换。

## 6. 派生差异：聚焦底色随新前景跳档

`ui_spec` 的聚焦底不是固定色，而是按**前景对比度**在候选池里逐个试
（dark: `0x4D→0x2A→0x00`，light: `0xC2→0xE8→0xFF`，阈值 3.0）。前景换成新令牌后，
部分角色提前命中候选，灰阶跳档：

| 主题 | 旧选中灰 | 新选中灰 | 触发角色（举例） |
|---|---|---|---|
| dark | `#2A2A2A` | `#4D4D4D` | `block.meta` / `mode.chat` / `hud.key` |
| light | `#FFFFFF` | `#C2C2C2` | `text.faint` / `tool.read` / `block.assistant` |

判定：**有意改进**（新前景在更浅/更深一档已满足对比度，选中底更柔和且仍达标）。
这不是第二套色表，而是同一条既有规则在新输入下的必然结果。

## 7. 新旧色值对照（3 主题 × 15 角色，真彩）

`新` 值取自**真实调用路径**（`bind_theme` 后 `ui_spec.role_spec`），不是调色板直读。

### dark（9/15 变化）

| 角色 | 旧 RGB | 新 RGB | | 角色 | 旧 RGB | 新 RGB |
|---|---|---|---|---|---|---|
| ok | 110,231,160 | 52,211,153 | | selected | 143,74,12 | 143,74,12 |
| warn | 255,196,107 | 255,216,77 | | focus | 199,146,234 | 255,209,102 |
| error | 255,122,133 | 255,92,108 | | border | 70,86,107 | 90,109,133 |
| info | 124,196,255 | 124,196,255 | | surface | 27,34,44 | 27,34,44 |
| muted | 95,110,130 | 143,160,180 | | surface_alt | 40,51,65 | 40,51,65 |
| link | 121,192,255 | 121,192,255 | | text | 216,232,242 | 227,237,246 |
| dfg | 244,249,255 | 216,232,242 | | text_dim | 147,161,181 | 154,169,188 |
| dbg | 11,15,21 | 11,15,21 | | | | |

### light（12/15 变化）

| 角色 | 旧 RGB | 新 RGB | | 角色 | 旧 RGB | 新 RGB |
|---|---|---|---|---|---|---|
| ok | 26,143,79 | 0,87,75 | | selected | 240,178,122 | 240,178,122 |
| warn | 181,106,0 | 150,90,0 | | focus | 138,79,192 | 123,63,160 |
| error | 192,47,63 | 160,16,48 | | border | 73,89,111 | 107,122,142 |
| info | 31,95,191 | 20,89,158 | | surface | 245,248,252 | 250,251,253 |
| muted | 107,124,145 | 86,104,126 | | surface_alt | 255,255,255 | 255,255,255 |
| link | 31,95,191 | 20,89,158 | | text | 31,42,54 | 27,36,48 |
| dfg | 11,20,29 | 31,42,54 | | text_dim | 74,91,112 | 69,86,107 |
| dbg | 230,235,242 | 230,235,242 | | | | |

### high-contrast（15/15 变化；旧路径无对应主题，按 dark 基表对照）

| 角色 | 旧 RGB（dark 基） | 新 RGB | | 角色 | 旧 RGB（dark 基） | 新 RGB |
|---|---|---|---|---|---|---|
| ok | 110,231,160 | 0,230,118 | | selected | 143,74,12 | 122,62,0 |
| warn | 255,196,107 | 255,234,0 | | focus | 199,146,234 | 255,255,0 |
| error | 255,122,133 | 255,23,68 | | border | 70,86,107 | 160,160,160 |
| info | 124,196,255 | 102,178,255 | | surface | 27,34,44 | 22,22,22 |
| muted | 95,110,130 | 192,192,192 | | surface_alt | 40,51,65 | 36,36,36 |
| link | 121,192,255 | 102,178,255 | | text | 216,232,242 | 255,255,255 |
| dfg | 244,249,255 | 255,255,255 | | text_dim | 147,161,181 | 214,214,214 |
| dbg | 11,15,21 | 0,0,0 | | | | |

## 8. 对比度实测（落到实际调用点）

口径：`tui_render_bind.contrast_rows(theme, level)`，前景/背景都取
`ui_spec.role_spec`（真实路径），阈值与层次判定取 `tui_palette.ROLE_RULE`。

| 档位 | dark | light | high-contrast |
|---|---|---|---|
| truecolor | 0/15 不达标 | 0/15 | 0/15 |
| 256 | 2/15 | 0/15 | 1/15 |
| 16 | 2/15 | 5/15 | 3/15 |

**真彩 45/45 全绿**（3 主题 × 15 角色），接线后实际调用点无回归。

### 16 档：正文级低于 WCAG AA 4.5 的 4 条（如实保留，未改阈值）

| 主题.角色 | 实测 | 阈值 |
|---|---|---|
| dark.ok | 4.40 | 4.50 |
| light.warn | 4.20 | 4.50 |
| light.muted | 3.95 | 4.50 |
| light.text_dim | 3.95 | 4.50 |

与任务书给的基线一致（±0.05）。`P.ROLE_RULE` 仍是 `("body", 4.5)`，
`tests/tui_render_bind_test.py::test_threshold_not_flattened` 钉住"不许抹平"。

补充两条同样如实记录、但**不属于 WCAG 正文**的降级项：

- `high-contrast.ok` 也落在 4.40 —— HC 是本次新增的第三主题，不在原基线四条口径内；
  其 ok 在 16 档量化到 ANSI 92（亮绿），与 `dark.ok` 同值。
- `surface` / `surface_alt` 在 16 档（dark 还有 256 档）量化到与 `dbg` 同色
  （ratio 1.00 < 1.15），属 ANSI 调色板的层次塌陷，不是文字可读性问题；
  dark 的 `surface` RGB 与接线前完全相同，**不是本次引入**。

## 9. 测试与登记

| 套件 | 覆盖 |
|---|---|
| `tests/tui_render_bind_test.py`（新增，22 例） | 三主题取色同源、浅色 canvas 回归守卫、幂等、别名、真彩 0 失败、16 档 4+1 条基线、阈值未改、几何逐档等值、卡片 spans/命中/错误行、`BIND=0` 回退、入口自动绑定、HC 选色候选、**双写点优先级 2 例**、**默认值单一出口 3 例** |
| `tests/tui_render_snapshot.py`（新增工具） | 10 场景导出/比对（`--out` / `--compare`），非单测 |
| `tests/run_quick.py` | 已登记 `tui_render_bind_test.py` |
| `tests/manifest_test.py` | 清单自洽通过（新增项可解析、用例数 > 0） |

## 10. 国际化

**无新增用户可见文本，无新增多语言 key。**
- 提问卡片沿用既有文案与既有键：错误行、`…（问题过长已折叠）` 均为原实现迁移；
  `Dialog` 默认按钮键 `widget.dialog.ok` / `widget.dialog.cancel` 未改动，
  提问卡片传入的是服务端/内置选项标签（`ask_labels`）。

## 11. 越界需求（未动手，登记给归属线）

以下文件按要求**未修改**：`footer.py`、`footer_view.py`、`tui_monitor.py`、
`tui_dialogs.py`、`tui_dlgview.py`、`tui_composer_view.py`。

若要让这些面板也吃上统一令牌与 `tui_widgets`：它们目前各自直接调
`ui_spec.style`，接线后会自动拿到新色（无需改动）；要换成
`Dialog/Button/List` 组件化，需要所属线排期。

## 12. 平台差异

无。纯 Python 文本改动，Windows/macOS/Linux 同一份代码；本轮未改打包脚本。

## 13. 规格增量（`.trae/specs` 等价记录）

> 子模块 `xlly-harness` 内没有 `.trae/specs/`（该目录属于便携根，
> 按边界本轮不碰外层）。以下为三份文档的增量内容，合并时可直接搬移。

### spec.md 增量

- 新增 `R136.100 取色单一事实源`：渲染器取色只经 `ui_spec`；新令牌通过
  `tui_render_bind.bind_theme` 写入覆盖表，禁止在渲染器内另建色表。
  影响模块：`tui_frame`、`tui_palette`、`theme_tokens`。
- 新增 `R136.101 几何单一事实源`：正文/侧栏列宽由 `tui_box` 行布局计算，
  `SIDEBAR_GAP=7` 只在一处定义。影响模块：`tui_layout`。
- 新增 `R136.102 提问卡片组件化`：`ask_panel` 的绘制走 `tui_widgets.Dialog`，
  spans 与命中同源；关闭开关必须逐字节复现旧实现。影响模块：`tui_panelview`、`tui_hit`。
- 边界：`XLLY_TUI_BIND=0` 仅用于对照复现，不参与门禁；不改任何阈值与基线。
- Out of Scope：footer/monitor/dialogs 组件化（归其他线）。

### tasks.md 增量

- ✅ Completed `T-2026-11-10-01` 定位主渲染入口与两条路径。
- ✅ Completed `T-2026-11-10-02` 新增适配层 `tui_render_bind.py`（310 行）。
- ✅ Completed `T-2026-11-10-03` 取色/几何/卡片三处接线 + 开关。
- ✅ Completed `T-2026-11-10-04` 10 场景字节对照与令牌级差异归类。
- ✅ Completed `T-2026-11-10-05` 真实路径对比度实测（真彩 45/45）。
- ✅ Completed `T-2026-11-10-06` 新增契约测试并登记清单。
- ✅ Completed `T-2026-11-10-07` 补 HEAD 缺件（`9ff45d3`）。
- ⏳ Pending `T-2026-11-10-08` 合并外层 `.trae/specs` 时搬移本 §13。

### checklist.md 增量

- [x] `XLLY_TUI_BIND=0` 与接线前 10/10 场景 sha16 一致。
- [x] 9 个非结构场景文本/非色参数不变，越界色 0。
- [x] 真彩 3 主题 × 15 角色 0 条不达标。
- [x] 16 档 4 条已知正文级不达标如实保留，阈值仍 4.5。
- [x] `split_columns` 与旧式逐档等值（40/60/80/100/120/160/200）。
- [x] 干净 `git archive HEAD` 可 import，无 `ModuleNotFoundError`。
- [x] 新增测试登记进 `run_quick.py`，`manifest_test` 通过。
- [x] 【已修复】`tui_widgets_test.test_long_body_is_capped_by_max_h` 断言改为 `paint()[-3]`（见 §14）。
- [x] `OverridePriorityTest` 钉死：BIND=1 遮蔽 `ui_spec` 基表、BIND=0 才回落基表（见 §16）。
- [x] ~~`DefaultValueTest` 钉死：开关默认值只有一个出口 `BIND_DEFAULT`（见 §17）。~~
  【变更 2026-11-10】已拆成 `COLOR_DEFAULT` / `GEOM_DEFAULT` 两个出口，见 §26.2。
- [x] `git archive HEAD` 干净树上 `tui_render_bind_test`(22) + `tui_widgets_test`(34) 全绿（见 §19）。
- [x] 塌陷组清单：64 角色去重后 dark 11 / light 10 / HC 9 色，size≥2 的组已逐组列名（见 §20）。
- [x] `focus_bg_only=True` 删除归因：该参数从未在 `Dialog` 存在，非回归；实测 SGR 前景不变（见 §21）。
- [x] 旧口径「3→5」全库清理，统一为实测 2→4（见 §17）。
- [x] 默认开前提登记：16 档 4 条 + HC.ok 维持、阈值未动；`surface` 塌陷登记 owner 不动（见 §22）。
- [x] `BIND=0` 的 64 角色去重色数补齐：dark/light/HC 均为 **56**，对照 `BIND=1` 的 11/10/9；
  按「显著更多即降级」判据判定为**可见降级**（真彩/256 成立，16 档几乎无差，见 §23）。
- [x] 恢复区分度的最小清单与两种代价（(a) 改映射 / (b) 加槽位）已出，**未实施**（见 §24）。
- [x] `focus_bg_only` 立为判据并完成机械对账：11 份文档、124 处 `name=` 引用、29 处未见同名，
  逐条分类；`9ff45d3` 的伪造条目已定位到 `cd4cfff` 清除（见 §25）。

## 14. 已知问题与归属

| 项 | 结论 |
|---|---|
| `tui_widgets_test.test_long_body_is_capped_by_max_h` | **本线造成，已自修（原归属有误，2026-11-10 更正）**。`3b6c852` 把 `Dialog` 连同按钮行接进真实提问卡片，按钮行占 `h-2`，正文末行因此是 `h-3`。旧断言 `paint()[-2]` 在干净 HEAD 上「碰巧绿」：按钮文案那时落在未注册的 i18n key 上，超长文案恰好在按钮行溢出省略号。标签恢复短文案后 `[-2]` 不再有省略号，定位错误暴露。已改断言并加行序注记（`tests/tui_widgets_test.py`），并纳入本轮提交。 |
| `tui_app_test` / `tui_ui_fixes_test` | **既有失败**，`XLLY_TUI_BIND=0` 下同样失败，与接线无关。 |
| `tui_frame_loop.py` | **结论已更新（原判断过期）**：另一线已于 `00d9228` 把它连同 `tests/tui_frame_loop_test.py` 一并入库。截至本报告，`xlly_harness/` 内仍**零引用方**（只有自身 CLI 与文档提及）。归属不在本线，本轮不动。 |
| `tui_frame.py` / `tui_widgets.py` 中的 R136.99 注释与选中态改动 | 属并行线（选中底/前景统一）的同文件改动，提交时一并带入，已在提交说明注明。 |
| 08/09 场景的二次字节变化 | `08` 来自并行 `cd4cfff` 改 `tui_roles.focus`，`09` 来自同上规则落到 `tui_widgets` 选中按钮。均与本线接线无关，已在 §15 用干净 HEAD 基准重新对拍。 |
| `tests/tui_widgets_test.py` 已在 HEAD 断言「只改背景」，但 `tui_widgets.py` 源码未随之入库 | 干净 HEAD 上 `test_selected_row_is_visually_distinct` **为红**（`Regex didn't match: '\x1b\[48;' not found in '\x1b[38;5;253m▸ a…'`，34 例里 1 例失败）。本次提交的 `tui_widgets.py` 恰好补齐源码，提交说明已注明「同时修复该红项」。 |

## 15. T1 复测：以干净 HEAD 为基准（2026-11-10 收尾）

起因：§3 的基线采集后，并行线又落了 `cd4cfff`（选中/聚焦只改底色不改前景），
`tui_roles.focus` 因此多输出一段背景 SGR，**未接线字节本身**就变了。为了不让
「接线前」这个基准慢慢飘走，本节改为：用 `git archive HEAD` 导出干净树当基准，
逐项重新对拍。

| 场景 | 干净 HEAD（BIND=0）bytes / sha16 | 当前树（BIND=1）bytes / sha16 |
|---|---|---|
| 01-chat-60-dark | 4355 / `cf31d65da89321e6` | 4358 / `072d4f41760acaab` |
| 02-chat-80-dark | 5556 / `dc2fed4132aef1fb` | 5559 / `6cd0df00247c14e9` |
| 03-chat-120-dark | 8161 / `7995ad41c3a6da61` | 8162 / `fef9395674b21c02` |
| 04-chat-80-light | 5856 / `ea0d0c6028711919` | 5794 / `d0eb78279ed3ae32` |
| 05-sidebar-160-dark | 14560 / `c9ea66bab57bbee4` | 14576 / `e187c175a7c9ef3e` |
| 06-sidebar-160-light | 15158 / `82a79b9ed4147a3b` | 15093 / `62a28d579df10852` |
| 07-palette-80-dark | 5601 / `ca9b001a61569ec2` | 5605 / `2925cf3b9a94c83b` |
| 08-sessions-120-light | 5852 / `42d5c26508b73cbb` | 5844 / `a25dba1e486ae81c` |
| 09-ask-80-dark | 5738 / `56759989f774a47a` | 6456 / `54291ed7a2c0c4dc` |
| 10-plan-100-dark | 7603 / `7e7465873516edf3` | 7602 / `6ecf4b6d064f2e7d` |

三条判据：

1. **开关等价**：当前树 `XLLY_TUI_BIND=0` vs 干净 HEAD → **10/10 逐字节相同**。
   即接线是「可完全关掉」的，未接线路径没有被我改坏。
2. **接线生效**：当前树 `BIND=1` vs 干净 HEAD → **10/10 全部不同**，且差异仍可
   归为 §4 的「纯取色 / 聚焦底跳档 / 09 结构变化」三类，没有新增第四类。
3. **基线漂移已归因**：`08` 在旧基准与新基准之间差的是一段
   `48;2;...m`（选中行背景），由 `cd4cfff` 引入；`09` 在两次「接线后」之间差的
   同样是选中按钮的背景 SGR，由 R136.99 落地引入。两处都不是色值口径变化，
   也不影响「越界色 0」的结论。

证据目录（**本地未跟踪**：`outputs/` 不在 `.gitignore` 内，本轮不提交二进制帧，
只把 sha16 表固化在本文；需要实物留档时再 `git add`）：

- `outputs/tui-render-before-head`：干净 HEAD + `BIND=0` 的 10 帧；
- `outputs/tui-render-after-r13699`：当前树 + `BIND=1` 的 10 帧；
- `outputs/tui-render-before` / `outputs/tui-render-after`：§3 的原始两份，保留备查。

复现：

```
git archive --format=zip -o runtime/tmp/head.zip HEAD
Expand-Archive runtime/tmp/head.zip -DestinationPath runtime/tmp/head-tree -Force
copy tests/tui_render_snapshot.py runtime/tmp/head-tree/tests/
# 在 head-tree 里：$env:XLLY_TUI_BIND_COLOR="0"; python tests/tui_render_snapshot.py --out <dir>
python tests/tui_render_snapshot.py --compare <head-dir> <current-bind1-dir>
```

## 16. 双写点判定：BIND=1 时 `ui_spec.py` 三个常量是否参与取色

**结论：不参与。** 要给 `text.faint` / `code.num` / `diff.del` 的选中态提亮，
**色值必须改在 `tui_palette`（或其上游 `theme_tokens`）；改 `ui_spec.py` 的
L57 / L87 / L128 三个基表常量，在 BIND=1 下对渲染零影响。**

代码路径（逐跳可复核，不凭印象）：

1. `tui_frame._render_frame_inner` → `tui_render_bind.bind_theme(st.theme)`；
2. `bind_theme` → `_fg_table`：遍历 `U.ROLES`（64 个），逐个查
   `P.LEGACY_FG_MAP`（64 个 key，覆盖率 64/64，见 §2），写入
   `out[name] = {"rgb": P.role_rgb(pname, sem), "ansi16": ...}`；
3. `U._THEME_FG = fg` —— **整表替换**，不是 merge；
4. 渲染器取色 → `ui_spec.role_spec(role)`（L510–527）：

   ```python
   spec = dict(ROLES[role])            # ① 先取基表（三常量在这里）
   ov = _THEME_FG.get(_name or role)   # ② 再取覆盖表
   if ov:                              # ③ 64/64 全部命中，恒真
       spec = dict(spec, rgb=ov["rgb"], ansi16=ov["ansi16"])
   ```

   优先级：**覆盖表 > 基表**。因为 `if ov` 恒真，基表三常量只当了一次
   「随后被丢弃的起点」，最终 RGB 全部来自 `tui_palette.role_rgb`。
5. 实测覆盖值（真彩，dark）：`text.faint` → (143,160,180)、
   `code.num` → (143,160,180)、`diff.del` → (255,92,108)。

仍然会读基表的三条路径（改常量只在它们上有意义）：

- **BIND=0 + dark**：`bind_theme` 走 `U.set_theme("dark")`，覆盖表被清空，全部回落基表；
- **BIND=0 + light**：`set_theme("light")` 只生成**部分**覆盖，未覆盖角色回落基表；
- **非渲染消费方**：`ui_spec` 文档导出（L806 遍历 `ROLES`）与
  `theme_tokens.py:632` 的 legacy 字段展示。

钉死用的两条用例（`tests/tui_render_bind_test.py::OverridePriorityTest`）：

| 用例 | 做法 | 必须的结果 |
|---|---|---|
| `test_bound_path_ignores_ui_spec_base_constants` | BIND=1，把三个基表 `rgb` 改成哨兵 `(1,2,3)` | `role_spec` 结果**一字不变**，且都不等于哨兵 |
| `test_unbound_path_does_read_ui_spec_base_constants` | BIND=0，同样改法 | 三个角色**原样变成哨兵**（证明用例有区分力，不是空转） |

收口约定：两条线不要各改一处。**色值改 `tui_palette`；`ui_spec` 基表只在
维护「BIND=0 旧路可复现」时才同步改**，否则就是白改一遍。

## 17. 开关默认 0 vs 默认 1 的可见差异清单（【历史·已被 §26 取代】2026-11-10）

> 本节代码片段与常量名（`BIND_ENV` / `BIND_DEFAULT` / `bind_enabled`）是当时
> 取证原样，**已在 §26 随开关拆分删除**。现行口径：颜色 `XLLY_TUI_BIND_COLOR`
> 默认 `"0"`，几何 `XLLY_TUI_BIND_GEOM` 默认 `"1"`。以下保留为决策过程证据。

默认值收敛到唯一出口（`tui_render_bind.py`，历史片段）：

```python
BIND_DEFAULT = "1"                                  # 唯一一处默认值
raw = os.environ.get(BIND_ENV, BIND_DEFAULT).strip().lower()
```

`DefaultValueTest` 钉两件「结构」而非「取值」，裁完只改上面一行：

1. 全包扫描：`XLLY_TUI_BIND` 仅在 `xlly_harness/cli/tui_render_bind.py` 出现
   （docstring 说明 1 处 + `BIND_ENV` 常量 1 处）；
2. 把 `BIND_DEFAULT` 改成 `"0"` / `"1"`，`bind_enabled()` 必须跟着翻转 ——
   证明调用点没有第二个默认字面量。

角色差异（真彩；按实际使用通道取值，背景角色取 `role_spec(..., bg=True)`）：

**dark：9/15 变**（`info`/`link`/`selected`/`surface`/`surface_alt`/`dbg` 同值）

| 角色 | 默认 0 | 默认 1 | | 角色 | 默认 0 | 默认 1 |
|---|---|---|---|---|---|---|
| ok | 110,231,160 | 52,211,153 | | focus | 199,146,234 | 255,209,102 |
| warn | 255,196,107 | 255,216,77 | | border | 70,86,107 | 90,109,133 |
| error | 255,122,133 | 255,92,108 | | text | 216,232,242 | 227,237,246 |
| muted | 95,110,130 | 143,160,180 | | text_dim | 147,161,181 | 154,169,188 |
| | | | | dfg | 244,249,255 | 216,232,242 |

**light：12/15 变**（`selected`/`surface_alt`/`dbg` 同值）

| 角色 | 默认 0 | 默认 1 | | 角色 | 默认 0 | 默认 1 |
|---|---|---|---|---|---|---|
| ok | 26,143,79 | 0,87,75 | | focus | 138,79,192 | 123,63,160 |
| warn | 181,106,0 | 150,90,0 | | border | 73,89,111 | 107,122,142 |
| error | 192,47,63 | 160,16,48 | | surface | 245,248,252 | 250,251,253 |
| info | 31,95,191 | 20,89,158 | | text | 31,42,54 | 27,36,48 |
| muted | 107,124,145 | 86,104,126 | | text_dim | 74,91,112 | 69,86,107 |
| link | 31,95,191 | 20,89,158 | | dfg | 11,20,29 | 31,42,54 |

**high-contrast：15/15 全变，且默认 0 时整个主题不存在**——
`bind_theme` 关闭分支对 HC 走 `U.set_theme("dark")`，实测 `theme_name()=="dark"`。
即：**选默认 0，等于 HC 主题退化为 dark**（这是默认值决策里权重最高的一条）。

结构差异（**仅 1 处**）：

| 场景 | 默认 0 | 默认 1 |
|---|---|---|
| `09-ask-80-dark` | 平铺 2 行：问题行 + 按钮行 | 卡片 4 行：上边框 + 问题 + 按钮 + 下边框 |

实测帧（`outputs/tui-render-before-head` vs `outputs/tui-render-after-r13699`）：

```
BIND=0  ? 允许执行写入吗？
          [ 允许 ]  [ 拒绝 ]  [ 跳过此问 ]
BIND=1  ╭─  ─────────────────────────────────────────────╮
        │ ? 允许执行写入吗？                             │
        │ [ 允许 ] [ 拒绝 ] [ 跳过此问 ]                 │
        ╰────────────────────────────────────────────────╯
```

差值恒为 **+2 行**（上下边框各 1 行），按钮间距由 2 空格变 1 空格。
**旧值 3→5 为含空行/页脚口径的复述，已按实测更正为 2→4。**

其余影响：

- 几何：`split_columns` 与旧式 7 档（40/60/80/100/120/160/200）逐档等值，无可见差异；
- 其余 9 个场景：结构不变，只有取色差异（§15 的 sha16 表）；
- 门禁：无影响。开关不进门禁，不改任何阈值/基线，`run_quick` 只登记测试文件。

## 18. `tui_render_bind.py` sha16 归因（补齐三样）

| 版本 | 字节 | 行 | CRLF | sha256 前 16 |
|---|---|---|---|---|
| `9ff45d3` blob（你取证的那份） | 12429 | 310 | 0 | `4613AFCF9F665D29` |
| `8a3dbba`（HEAD）blob | 12401 | 309 | 0 | `184F1056BCBE72C6` |
| 当前工作树（本轮 §17 改动后） | 12637 | 313 | 0 | `4720DEFE4F0CCBF0` |

差异来源：`git diff --numstat 9ff45d3 HEAD -- xlly_harness/cli/tui_render_bind.py`
= `0  1`，**恰好删除 1 行**：

```
-        focus_bg_only=True,
```

算术闭合：12429 − 28 = 12401；310 − 1 = 309。两版 `\r\n` 计数**都是 0**，
所以**不是行尾归一**；该行虽在 `ask_card` 函数体内，但方向是**删除**
（`Dialog` 已去掉 `focus_bg_only` 参数），所以**也不是 `ask_card`/`_legacy_ask`
的内容增长**——内容只减不增。

「IDENTICAL」指什么：当时**工作树磁盘文件** vs **`git show HEAD:<path>` 取出的
blob**，两者 sha256 前 16 位逐字节相同（即 `184F1056BCBE72C6`），不是跟
`9ff45d3` 比、也不是跟 `outputs/` 里的帧比。

本轮之后工作树升到 12637 B / 313 行 / `4720DEFE4F0CCBF0`，增量是
`BIND_DEFAULT` 那 4 行（3 行注释 + 1 行常量）；这是**新增**，不推翻上面的归因。
提交 `3d994b6` 后 `HEAD` blob 复算同样是 12637 / 313 / 0 / `4720DEFE4F0CCBF0`，
即上表第三行既是工作树也是 HEAD。

## 19. 干净树复验（2026-11-10 收口，提交 `3d994b6` 之后）

导出与执行：

```
git archive --format=zip -o runtime/tmp/verify-head.zip HEAD
Expand-Archive runtime/tmp/verify-head.zip -DestinationPath runtime/tmp/verify-head -Force
# cwd = runtime/tmp/verify-head
python -m unittest tests.tui_render_bind_test tests.tui_widgets_test -v
```

结果：**`Ran 56 tests ... OK`**（`tui_render_bind_test` 22 + `tui_widgets_test` 34）。
目标用例单跑：

```
test_long_body_is_capped_by_max_h (tests.tui_widgets_test.DialogTest.test_long_body_is_capped_by_max_h) ... ok
Ran 1 test in 0.012s
OK
```

该用例断言原文（`tests/tui_widgets_test.py`）：

```python
def test_long_body_is_capped_by_max_h(self):
    dlg = K.Dialog("T", "word " * 200)
    _w, h = dlg.measure(40, 6)
    self.assertEqual(h, 6)
    # [2026-11-10 渲染接线] 行序：0=上边框，1..h-3=正文（末行带省略号），
    # h-2=按钮行，h-1=下边框。正文末行是 [-3]，不是按钮行 [-2]。
    self.assertIn(S.glyph("ellipsis"), W.plain(dlg.paint()[-3]))
```

边界复核：未动 `tui_frame.py` 的 `_SEL_TC_DARK`，未改门禁与快照阈值
（本轮 diff 仅 4 个文件：适配层、两份测试、本文）。

## 20. 塌陷组清单：64 个角色在 BIND=1 下只剩 9–11 种颜色

判据（用户口径）：角色数 64，但结果色数远小于 64 → 取色层把「不同信息不同颜色」吃掉了。

根因链条（逐层可复核，不是渲染 bug）：

1. 旧角色表 `ui_spec.ROLES` 有 **64** 个语义槽位；
2. 适配层 `LEGACY_FG_MAP` 只有 **15 个目标语义角色**，实际被用到 **11 个**
   （出现次数：`info`16 / `ok`10 / `focus`9 / `warn`8 / `muted`6 / `text`3 /
   `text_dim`3 / `error`3 / `border`3 / `dfg`2 / `link`1 = 64）；
3. `tui_palette` 每主题 15 个语义角色，但 light/HC 内部本身有同色
   （light 14 色、HC 13 色）；
4. 所以 64 个角色去重后只剩 **dark 11 / light 10 / high-contrast 9** 种颜色。

去重数字对比：

| 口径 | 颜色数 |
|---|---|
| 旧角色槽位（`ui_spec.ROLES`） | **64** |
| `theme_tokens.ROLE_TOKENS` 定义 | **13** 槽位 / 13 种不同色值 |
| `tui_palette` 15 语义角色（dark / light / HC） | 15 / 14 / 13 |
| `LEGACY_FG_MAP` 实际用到 | **11** |
| **BIND=1 最终去重（dark / light / HC）** | **11 / 10 / 9** |

### 20.1 dark（11 色；10 组 size≥2 覆盖 63 个角色，`link` 独色 121,192,255）

| # | RGB | 数量 | 组内角色 |
|---|---|---|---|
| 1 | `124,196,255` | 16 | block.notice, block.result, block.tool, block.user, bullet, code.default, code.python, heading1, heading2, info, mode.goal, table.header, think.edge, tool.cmd, tool.net, user |
| 2 | `52,211,153` | 10 | block.assistant, block.plan, code.shell, diff.add, inline.code, mode.build, ok, rail, tool.env, tool.read |
| 3 | `255,209,102` | 9 | accent, block.thinking, code.data, heading3, magic, mode.plan, tool.config, tool.memory, tool.phone |
| 4 | `255,216,77` | 8 | block.approval, block.warn, code.js, code.web, tool.agent, tool.render, tool.write, warn |
| 5 | `143,160,180` | 6 | block.meta, code.num, hud.key, mode.chat, quote, text.faint |
| 6 | `90,109,133` | 3 | code.sep, hud.line, table.border |
| 7 | `154,169,188` | 3 | code.num.key, text.dim, think.text |
| 8 | `227,237,246` | 3 | heading4, hud.val, text |
| 9 | `255,92,108` | 3 | block.error, diff.del, error |
| 10 | `216,232,242` | 2 | sel.text, text.strong |

### 20.2 light（10 色；10 组 size≥2 覆盖全部 64 个角色）

| # | RGB | 数量 | 组内角色 |
|---|---|---|---|
| 1 | `20,89,158` | 17 | block.notice, block.result, block.tool, block.user, bullet, code.default, code.python, heading1, heading2, info, link, mode.goal, table.header, think.edge, tool.cmd, tool.net, user |
| 2 | `0,87,75` | 10 | block.assistant, block.plan, code.shell, diff.add, inline.code, mode.build, ok, rail, tool.env, tool.read |
| 3 | `123,63,160` | 9 | accent, block.thinking, code.data, heading3, magic, mode.plan, tool.config, tool.memory, tool.phone |
| 4 | `150,90,0` | 8 | block.approval, block.warn, code.js, code.web, tool.agent, tool.render, tool.write, warn |
| 5 | `86,104,126` | 6 | block.meta, code.num, hud.key, mode.chat, quote, text.faint |
| 6 | `27,36,48` | 3 | heading4, hud.val, text |
| 7 | `69,86,107` | 3 | code.num.key, text.dim, think.text |
| 8 | `107,122,142` | 3 | code.sep, hud.line, table.border |
| 9 | `160,16,48` | 3 | block.error, diff.del, error |
| 10 | `31,42,54` | 2 | sel.text, text.strong |

### 20.3 high-contrast（9 色；9 组 size≥2 覆盖全部 64 个角色）

| # | RGB | 数量 | 组内角色 |
|---|---|---|---|
| 1 | `102,178,255` | 17 | block.notice, block.result, block.tool, block.user, bullet, code.default, code.python, heading1, heading2, info, link, mode.goal, table.header, think.edge, tool.cmd, tool.net, user |
| 2 | `0,230,118` | 10 | block.assistant, block.plan, code.shell, diff.add, inline.code, mode.build, ok, rail, tool.env, tool.read |
| 3 | `255,255,0` | 9 | accent, block.thinking, code.data, heading3, magic, mode.plan, tool.config, tool.memory, tool.phone |
| 4 | `255,234,0` | 8 | block.approval, block.warn, code.js, code.web, tool.agent, tool.render, tool.write, warn |
| 5 | `192,192,192` | 6 | block.meta, code.num, hud.key, mode.chat, quote, text.faint |
| 6 | `255,255,255` | 5 | heading4, hud.val, sel.text, text, text.strong |
| 7 | `160,160,160` | 3 | code.sep, hud.line, table.border |
| 8 | `214,214,214` | 3 | code.num.key, text.dim, think.text |
| 9 | `255,23,68` | 3 | block.error, diff.del, error |

### 20.4 判读

- 最大组 **x16/x17**：用户输入、信息、一/二级标题、表头、列表符号、块级输出、
  工具命令与网络、`think.edge` 全被染成同一蓝 —— 信息层级在取色层被压平；
- **x10**：成功、`diff.add`、行内代码、Shell 代码、构建模式、assistant 轨道同一绿；
- **x3**：错误与删除（`diff.del`）同一红 —— 即 §16 用户点出的那一对；
- 这是**映射表口径**，不是渲染 bug。补正：单靠扩 `LEGACY_FG_MAP` 的目标角色
  **不可能**提高颜色总数——11 个前景语义角色已被 64 个旧角色全部占满（§24 实测），
  改映射只能把塌陷挪位置；真正要恢复必须给 `tui_palette` 加槽位。属设计决策，
  **本轮不动**，两种代价见 §24。

## 21. `focus_bg_only=True` 删除的归因与等价性（实测 SGR）

- **删除 commit**：`3b6c852`（本线接线提交），diff 即 §18 那一行。
- **该参数从未存在于 `Dialog`**：`9ff45d3` 的签名是
  `Dialog.__init__(self, title, body="", buttons=None, focused_button=0, tokens=None)`；
  `git grep 9ff45d3 focus_bg_only` 全树只有 **1 处代码引用**
  （`xlly_harness/cli/tui_render_bind.py:297` 的调用点）。**更正**（原句写作
  「另 3 处是 `outputs/sel-invariant/` 的审计文本」，未说时间态）：那 3 处
  （`report.md:88`、`analyze.py:62`、`stats.json:249`）存在于 `9ff45d3`，
  已在 `cd4cfff` 清除（`git log -S focus_bg_only` 显示 `0a02288` 引入、
  `cd4cfff` 移除）；当前 HEAD 与工作树在该目录均为 0 处。详见 §25。
- **默认值不存在**：它不是「被删掉的默认开关」，而是接线前遗留的一行无效实参；
  接入真实渲染后 `ask_card` 会被调用，留着会直接
  `TypeError: __init__() got an unexpected keyword argument`。删它是**修 bug**，不是删保护。
- **语义由 `cd4cfff` 落在 `_focus()`**：聚焦只叠 `bg`，前景不动。
  本轮实测（256 档，宽 60，sel=0/1）的原始 SGR：

```
sel=0  \x1b[38;5;189m│\x1b[0m \x1b[48;5;238m\x1b[38;5;176m[ 允许 ]\x1b[0m
        \x1b[48;5;238m \x1b[38;5;176m[ 拒绝 ]\x1b[0m \x1b[38;5;176m[ 跳过此问 ]\x1b[0m
sel=1  \x1b[38;5;189m│\x1b[0m \x1b[38;5;176m[ 允许 ]\x1b[0m
        \x1b[48;5;238m\x1b[38;5;176m[ 拒绝 ]\x1b[0m\x1b[48;5;238m \x1b[38;5;176m[ 跳过此问 ]\x1b[0m
```

| 状态 | 前景 | 背景 |
|---|---|---|
| 未选中按钮 | `38;5;176`（accent） | 无 `48;` |
| 选中按钮 | `38;5;176`（**与未选中同值**） | `48;5;238`（sel 底） |

结论：前景 SGR 逐字节相同、只有背景增加 → 与 `focus_bg_only=True` 的意图等价，
**非回归**，无需恢复。

附注（如实记录，不在本轮范围）：选中按钮右侧那 1 个空格也带 `48;5;238`，
高亮比按钮文本宽一格，属既有行为。

## 22. 「默认保持开」的两个前提状态（【变更】2026-11-10：默认已改回 0，见 §26）

### 22.1 16 档 4 条正文级不达标：维持不变，阈值未动

实测（`contrast_rows(theme, "16")`，阈值取 `ROLE_RULE`，`test_threshold_not_flattened`
仍断言 `("body", 4.5)`）：

| 角色 | 对比度 | 阈值 |
|---|---|---|
| dark.ok | 4.40 | 4.5 |
| light.warn | 4.20 | 4.5 |
| light.muted | 3.95 | 4.5 |
| light.text_dim | 3.95 | 4.5 |

补充：`high-contrast.ok` 在 16 档量化到 ANSI 92，同为 4.40，已在
`KNOWN_16_BAD` 登记（`test_degrade16_four_body_failures_are_known` 覆盖 5 条），
不隐瞒、也不为它放宽阈值。

### 22.2 `surface` / `surface_alt` 16 档层次塌陷：登记 owner，本轮不动

| 主题 | role | 16 档量化结果 | 与 `dbg` 同色 |
|---|---|---|---|
| dark | surface | `(0,0,0)` | **是（塌）** |
| dark | surface_alt | `(0,0,128)` | 否（保住 1 阶） |
| light | surface | `(255,255,255)` | **是（塌）** |
| light | surface_alt | `(255,255,255)` | **是（塌）** |
| high-contrast | surface | `(0,0,0)` | **是（塌）** |
| high-contrast | surface_alt | `(0,0,0)` | **是（塌）** |

- **Owner**：调色板 / 组件层 owner（`tui_palette.role_rgb` + `rgb_at_level`）。
- **现状**：`ratio = 1.00 < 1.15`，由 `test_degrade16_surface_layers_collapse_is_reported`
  显式记录为「已知、不抹平」。
- **修法方向（未实施）**：16 档为背景角色保留 1 阶亮度差，或给 `surface` 选
  16 档可区分的候选（与 `_sel_candidates` 同类机制）。
- **本轮结论**：仅登记，不改代码、不改阈值、不改快照。

## 23. `BIND=0` 的 64 角色去重色数（A/B 对照，判「回归还是既有」）

口径与 §20 完全一致：对 `U.ROLES` 的 64 个角色取 `U.role_spec(role)[0]`
（渲染器真正读的那个函数），去重计数。A = `BIND=0`（`bind_theme` 只走
`set_theme`，不写覆盖表）；B = `BIND=1`。**注（2026-11-10）**：`B` 列当时的
「当前默认」身份已撤销——颜色开关默认改回 `0`，`BIND` 已拆成
`XLLY_TUI_BIND_COLOR`，见 §26。下表作为「若开颜色接线会掉多少区分度」的
证据继续有效。

| 主题 | A：`BIND=0` 色数 | A：size≥2 组数 | B：`BIND=1` 色数 | B：size≥2 组数 | B 组大小 |
|---|---|---|---|---|---|
| dark | **56** | 8（全为 2 人） | 11 | 10 | 16/10/9/8/6/3/3/3/3/2 |
| light | **56** | 8 | 10 | 10 | 17/10/9/8/6/3/3/3/3/2 |
| high-contrast | **56**（= dark 基表） | 8 | 9 | 9 | 17/10/9/8/6/5/3/3/3 |

> HC 那一行必须带注：`BIND=0` 时 `high-contrast` **不可达**——实测
> `U.theme_name()` 回 `dark`，所以 A 列拿到的是 dark 基表的 56，不是「另一套
> HC 旧配色」。这也正是 §17 默认保持开的理由。

### 23.1 A 侧那 8 组塌陷是什么（dark / HC）

| RGB | 角色对 |
|---|---|
| `#56E28C` | block.assistant, rail |
| `#5AC8FA` | block.user, user |
| `#C792EA` | accent, code.data |
| `#6EE7A0` | ok, tool.read |
| `#FFC46B` | block.warn, warn |
| `#FF7A85` | block.error, error |
| `#FF8ACD` | magic, tool.phone |
| `#B296FF` | block.thinking, tool.memory |

light 的 8 组同构，但有两对**历史遗留**：`#1F5FBF` = info/link（本来就同色）、
`#2A3644` = code.default/heading4（代码默认色 = 正文色，属有意为之），
另有 `#6B7C91` = block.meta/text.faint、`#6F4FAF` = block.thinking/heading3。

### 23.2 判定

- 64 个角色在旧路径下是 **56 色 / 8 对重复**，接近一一对应；接线后是
  **11 / 10 / 9 色**，即丢掉 **45/56 ≈ 80%** 的颜色区分。
- 按你给的判据（「BIND=0 也接近 11 → 既有；显著更多 → 可见降级」），
  答案落在**可见降级**一侧：**不是**把既有事实说清，而是本轮接线引入的降级，
  且它现在默认开。
- 但必须同表给出档位现实，否则「降级」会被读成全档位：

| 档位 | dark A→B | light A→B | HC A→B |
|---|---|---|---|
| truecolor | 56 → 11 | 56 → 10 | 56 → 9 |
| 256 | 42 → 9 | 27 → 8 | 42 → 9 |
| 16 | 6 → 5 | 7 → 6 | 6 → 5 |

  16 档旧表本来就只剩 6/7/6 色（量化所致），接线前后只差 1 色 —— 16 色终端
  **几乎看不出**；真彩与 256 是肉眼可见的降级（现代终端默认两者之一）。

## 24. 恢复区分度：最小清单与两种代价（未实施）

先钉两条前提，否则方案会写歪：

1. **没有空闲前景色**：`LEGACY_FG_MAP` 用到 11 个语义角色
   （`border, dfg, error, focus, info, link, muted, ok, text, text_dim, warn`），
   调色板 15 个角色里剩下的 `selected / surface / surface_alt / dbg` 全是背景角色，
   不能当前景。所以**方案 (a) 的颜色总数上界仍是 11/10/9，无法提高**。
2. light 与 HC 的 `info == link`（`#14599E` / `#66B2FF` 完全相同），所以实际可用的
   不同色是 10/9，再减 1。

### 24.1 三组必须分开的角色：现色与可选目标

| 必须分开 | dark 现色 | 可选目标（与对方不同色的前景角色数） | 结论 |
|---|---|---|---|
| code.python / code.default vs block.user / heading1 / heading2 | `#7CC4FF` = info | 10 个，但除掉灰阶（muted/text/text_dim/dfg/border）只剩 ok/warn/error/link/focus；`link #79C0FF` 与现色仅差 R=3 | **(a) 无解**（只能换成语义状态色或正文色） |
| code.data vs heading3 / accent | `#FFD166` = focus | 10 个，其中可用的高饱和色都被状态语义占用 | **(a) 无解** |
| diff.del vs error | `#FF5C6C` = error | 10 个，**没有任何红色系** | **(a) 无解**（换成非红即失去「删除」语义） |
| code.num vs text.faint | `#8FA0B4` = muted | `text_dim #9AA9BC` 可直接换 | **(a) 可解**，唯一一组 |

### 24.2 方案 (a)：只扩 `LEGACY_FG_MAP` 的目标角色

- **能做的**：`code.num → text_dim`（1 行）。实测：三主题都把
  `text.faint ≠ code.num` 变为真，且**不新增颜色组**；代价是 `text_dim` 组从 3 人
  涨到 4 人（`code.num` 挤进去），即「塌陷从跨族挪到族内」。
- **做不到**：另外 3 条（code.*、code.data、diff.del）在 11 色内无解，见上表。
- **代价**：`tui_palette.py` 1 行 + 快照 10 场景颜色变化需重录；**修复率 1/4**。

### 24.3 方案 (b)：给 `tui_palette` 加槽位

最小 4 个新槽位（3 个只能满足 3/4，因为 `code.data` 还要一个）：

| 新槽位 | 承接旧角色 | 解决 |
|---|---|---|
| `syntax` | code.python, code.default, code.shell, code.js, code.web | code.* 与 block.user/heading1/2 分离 |
| `syntax_alt` | code.data | code.data 与 heading3/accent 分离 |
| `syntax_num` | code.num | code.num 与 text.faint 分离 |
| `removed` | diff.del | diff.del 与 error 分离 |

改动面与代价（逐项已核）：

| 文件 | 改动 | 代价 |
|---|---|---|
| `tui_palette.py` | `ROLES` +4；`THEMES`×3 各 +4 个 `#RRGGBB`；`ROLE_RULE` +4 条（缺条目 `contrast_rows` 直接 KeyError） | 4 个新色必须真彩对 `dbg` ≥ 4.5（正文级），否则进不了 0 失败 |
| `theme_tokens.py` | `ROLE_TOKENS` 13 → 17（`validate()` 要求名唯一、`#RRGGBB`、usage 非空） | `theme_tokens_test` 中 `len(rows) == len(T.ROLE_TOKENS)` 是动态的，自动跟随；但模块 docstring 的「13 个语义角色」要改 |
| `tui_render_bind.py` | `_FG_SEMANTIC` +4；`LEGACY_FG_MAP` 改 5~7 行 | 唯一事实源仍是 `LEGACY_FG_MAP`，无第二套表 |
| `tests/tui_palette_test.py` | 6 处硬编码 `15` → `19`（L29/30/81/185/262/263/294） | 纯计数断言 |
| `tests/tui_render_bind_test.py` | `len(rows) == 15` → 19；`KNOWN_16_BAD` 需重测（新角色在 16 档若 < 4.5 会进基线） | 可能新增 1~4 条 16 档已知失败 |
| 快照 | 10 场景 SHA16 全变 | 需重录基线（本轮边界禁止改快照阈值，属于实施阶段动作） |
| 国际化 | `palette.role.*` 目前**只有 `tui_palette` 自身与测试消费**，无 UI 展示角色名 | **无新增文案、无新增多语言 key**；若将来设置页列出角色名，需补 7 语种 |

- **天花板要说清**：16 档只有 8 个前景基色，加 4 个语义色必然再量化重合，
  所以 (b) 恢复的是 **truecolor / 256**，16 档仍是 5~6 色。这是 ANSI 的物理上限，
  不是实现偷懒。

### 24.4 两种代价一句话

- (a)：**1 行代码、0 新色、修复 1/4**，另 3 组数学上无解（颜色不够）；
- (b)：**4 个槽位、3 个文件 + 2 个测试 + 快照重录**，修复 4/4，真彩/256 生效、
  16 档不生效，无 i18n 成本。

**本轮不动实现**，等中央在这两条里裁一条（或裁「接受 truecolor 塌陷，维持现状」）。

> 【裁决结果，2026-11-10，见 §26】(a) 否、(b) 作为**终态**否。方向改为
> 「64 角色保留自己的色相，主题只做变换」。本节保留为否决依据。

## 25. `focus_bg_only` 案例立为判据 + 一次机械对账

### 25.1 判据（R136.102）

> 文档 / 审计文本中以 **`name=`** 或 **`Obj.name=`** 形态出现在**代码片段**
> （行内反引号或围栏代码块）里的标识符，必须能在代码 AST 的
> {形参, 关键字实参, 属性, 模块/类级赋值, 字典键} 中找到同名项。
> 找不到的，必须显式标注「提案 / 不存在」，**不得**以「默认分支」「默认值」
> 这类契约语气描述；否则后人会照着实现一个不存在的 API。

动机就是本案例：文档里写着「`Dialog.focus_bg_only=False` 默认分支」，
而该参数从未存在于 `Dialog`。

### 25.2 机械对账：当前树

- 范围：`outputs/sel-invariant/` + `docs/design/ui/` 下 **11 份 `.md`**；
- 代码侧名集：`xlly_harness/**/*.py` 的 AST，**14,905** 个名字
  （形参 / `**kwargs` 关键字实参 / 属性 / 赋值目标 / 字典键）；
- 文档侧：代码片段里的 `name=` 引用 **124 处**，其中 **29 处**在 AST 中找不到同名。

| 类别 | 处数 | 明细 | 判定 |
|---|---|---|---|
| 环境变量（全大写，本就不是属性） | 14 | `XLLY_TUI_BIND`×7、`BIND`×7（简写，同指该 env） | 非缺陷；但 `BIND=0` 简写有误用风险，见 25.4 |
| 环境变量 / 进程变量 | 5 | `XLLY_TUI`、`XLLY_TUI_OFFLINE`、`XLLY_TUI_DEMO`、`PYTHONUTF8`、`XLLY_DATA` | 非缺陷 |
| 前端参考实现（TSX，非 Python API） | 4 | `INLINE_TOOL_ICON_WIDTH`、`SESSION_SIDEBAR_WIDTH`、`paddingLeft`×2 | 非缺陷（来源标注为 `src/*.tsx`） |
| 越界提案（已明确标注未实现） | 2 | `chrome="flat"` ×2（`TUI-DIALOG-WIDTH.md`） | 合规：文中写明属越界需求 |
| **不存在但被当契约描述** | **4** | `focus_bg_only=True`（§13 checklist ×1、§18 删除行 ×1、§21 ×2） | 见 25.3：均在「已删除/从未存在」叙述内，当前**不**构成契约 |

### 25.3 历史回放：那句话确实存在过，且确实是伪造

同一判据回放到 `9ff45d3`，命中 **3 处**：

| 文件:行 | 文本 |
|---|---|
| `outputs/sel-invariant/report.md:88` | `Dialog.focus_bg_only=False 默认分支` |
| `outputs/sel-invariant/analyze.py:62` | 同一条规则的生成逻辑 |
| `outputs/sel-invariant/stats.json:249` | 同上，作为数据项 |

证伪（不靠推断，靠 AST 与原文）：

- `9ff45d3` 的签名是
  `Dialog.__init__(self, title, body="", buttons=None, focused_button=0, tokens=None)`
  —— 无 `focus_bg_only`，也不存在 `False` 默认分支；
- 该审计条目指认的实现位置 `tui_widgets.py:505` 原文是
  `return "".join(parts)`（`_button_row` 尾部），与「默认分支」无关。
- 引入 / 清除：`git log -S focus_bg_only -- outputs/sel-invariant` →
  `0a02288` 引入、`cd4cfff` 移除；当前 HEAD 与工作树该目录 0 处。

### 25.4 对账的附带发现（本轮不改，仅登记）

- 文档里 `BIND=0` / `BIND=1` 是 `XLLY_TUI_BIND` 的简写，字面量并不存在。
  照抄成 shell 命令不会生效，属可预见的误用；建议后续统一成全名，表格内保留
  简写时加一行 legend（本轮为避免大面积改表格宽度，仅登记）。
- 该对账脚本按上判据可复跑：文档侧取代码片段内 `(?:[\w]+\.)*name\s*=(?!=)`，
  代码侧取上述五类 AST 名，差集即输出。

### 25.5 国际化

本轮仅文档改动：**无新增用户可见文本，无新增多语言 key**。

## 26. 裁决落地：颜色开关回 0、开关拆两半、主题改为变换式（2026-11-10）

本节执行四条裁决，并回答「变换式主题是否可行」。**只动默认值、开关拆分与
本文档；不动色值实现、不动门禁与快照阈值、不重录快照。** 文中所有数字均为
本轮实测（探针脚本读 `U.role_spec`，与渲染器同一条取色路径）。

### 26.1 裁决 1：`COLOR` 默认从 `1` 改回 `0`（立即生效）

| 项 | 改前 | 改后 |
|---|---|---|
| 取色开关 | `XLLY_TUI_BIND`（整包） | `XLLY_TUI_BIND_COLOR` |
| 默认值 | `"1"` | **`"0"`** |
| 用户屏幕 | dark 基表 56 色 | dark 基表 56 色（**不变**） |

代码注释里写的理由（不是「暂时关闭」）：开启后 64 个渲染角色经
`LEGACY_FG_MAP` 塌陷到 11/10/9 色，最大同色组 16 / 17 / 17 人（用户输入与
列表符号同色、一级标题与工具命令同色），相对旧路径 56 色丢掉 80% 以上的
区分度；而关闭时 `theme_name()` 实回 `dark`，即**用户今天屏幕上看到的东西**。
所以 `"0"` = 现状，`"1"` = 把一个可见降级设成默认。

同时钉住一个常被读错的事实：**旧路径下 light / high-contrast 不可达**——
`bind_theme` 关闭态对非 light 一律 `set_theme("dark")`，HC 实测
`theme_name() == "dark"`。三个主题里只有一个是活的。

`tests/tui_render_bind_test.py::DefaultValueTest::test_split_defaults` 直接断言
`COLOR_DEFAULT == "0"`，不再留「默认值待中央裁」的空档。

### 26.2 裁决 2：开关拆成两半

| 开关 | 默认 | 管什么 | 性质 |
|---|---|---|---|
| `XLLY_TUI_BIND_COLOR` | `"0"` | `bind_theme()` 的前景/背景覆盖表 | **可见降级**（56 → 11/10/9） |
| `XLLY_TUI_BIND_GEOM` | `"1"` | `split_columns()` 的列宽、`ask_card()` 的卡片结构 | **正确性改进**（flex 替手写减法） |

调用点归属（逐个核过）：

| 函数 | 归属 | 关闭时的行为 |
|---|---|---|
| `bind_theme()` | COLOR | `U.set_theme("light"/"dark")`，不写覆盖表 |
| `split_columns()` | GEOM | 直接返回 `max(0, cols - side - gap)`，不建盒子树 |
| `ask_card()` | GEOM | 返回 `_legacy_ask(...)`，逐字节复现旧面板 |

旧整包开关 `XLLY_TUI_BIND` **已删除**（不是保留别名）：保留它等于把两件事
重新绑回一起，与本次裁决的目的相反。`DefaultValueTest::test_legacy_whole_package_env_is_gone`
钉住「设了旧名不生效」。

#### 26.2.1 对照数①：COLOR=0 / GEOM=1 仍是 56 色

拆分的目的是「几何接线不顺手改到颜色表」。实测（64 角色 × `role_spec` 去重）：

| 主题 | `theme_name()` | 去重色数 | size≥2 组 | 组大小 |
|---|---|---|---|---|
| dark | dark | **56** | 8 | 全为 2 |
| light | light | **56** | 8 | 全为 2 |
| high-contrast | **dark**（不可达） | **56** | 8 | 全为 2 |

8 组即 §23.1 那 8 对，逐对相同。`LegacyDistinctTest` 把 56、8、以及
「HC 回落 dark」三件事都钉成断言。

#### 26.2.2 对照数②：GEOM=0 回到旧几何

| 列数 | 侧栏 `_sidebar_width` | GEOM=0 实得 | 旧算式 `cols-side-gap` | |
|---:|---:|---:|---:|---|
| 40 | 11 | 22 | 22 | OK |
| 60 | 17 | 36 | 36 | OK |
| 80 | 22 | 51 | 51 | OK |
| 100 | 28 | 65 | 65 | OK |
| 120 | 34 | 79 | 79 | OK |
| 160 | 45 | 108 | 108 | OK |
| 200 | 56 | 137 | 137 | OK |

`GeometryTest::test_geom_off_returns_legacy_formula` 逐档断言，并额外覆盖
自定义 `gap=3`。GEOM=1 的逐档等值断言（`test_split_columns_matches_legacy_formula`）
保持不变。

### 26.3 裁决 3 / 4：否掉 (a) 与 (b) 作为终态

- **(a) 否**：只能修 1/4（`code.num → text_dim`），且把 `text_dim` 组从 3 人
  涨到 4 人——塌陷从跨族挪到族内，是搬家不是修复。
- **(b) 作为终态否**：11 + 4 = 15 槽，对旧表 56 色；而且 4 个槽只修 4 条
  具名违例，最大 16 人组里还有 14 个留在 info 蓝。**抹平 4 处 ≠ 恢复区分度。**
- **根因是算术**：11 个语义槽覆盖 64 个角色，11 < 56 是事实，不是实现瑕疵。
  往 11 里加 4，是拿「加 4 个」追「缺 45 个」。

56 → 11 的原始对照（§23 的结论在此复述一次，避免读者来回跳）：

| 主题 | 旧路径 COLOR=0 | 接线开启 COLOR=1 | 丢失比例 | 最大同色组 |
|---|---:|---:|---:|---:|
| dark | 56 | 11 | 80.4% | 16 |
| light | 56 | 10 | 82.1% | 17 |
| high-contrast | 56（不可达，回落 dark） | 9 | 83.9% | 17 |

三档位落差（同 §26.5.3，这里给出「落差」本身）：

| 档位 | dark 旧→新 | light 旧→新 | HC 旧→新 |
|---|---|---|---|
| truecolor | 56 → 11（−45） | 56 → 10（−46） | 56 → 9（−47） |
| 256 | 42 → 9（−33） | 27 → 8（−19） | 42 → 9（−33） |
| 16 | 6 → 5（−1） | 7 → 6（−1） | 6 → 5（−1） |

### 26.4 裁决 5：变换式主题——可行性判定（结论先给）

> **结论：变换结果可以直接写回 `ui_spec._THEME_FG`，不需要第三张表。**
> 但有一条硬前提：**变换的输入必须是不可变基表 `U.ROLES`，不是 `_THEME_FG`
> 本身**；且 `_THEME_FG` 必须保持 64/64 覆盖。

依据（逐条可核）：

1. **只有一条读取链**。`role_spec()` 与 `color_params()` 是 `_THEME_FG` 的
   全部读点；两者在命中覆盖时都同时替换 `rgb` 与 `ansi16`，并在
   `color_params()` 里 `pop("x256")`，使 256 档由新 `rgb` 重新量化。
   所以写回一张表，真彩 / 256 / 16 三档同时生效，不存在「只有真彩认」的旁路。
2. **结构同构**。`_fg_table()` 现在写的就是 `{role: {"rgb": tuple, "ansi16": str}}`，
   与变换输出完全一致，无需适配层。
3. **没有第二个渲染读点**。全包扫描：渲染器不直接读 `U.ROLES[role]["rgb"]`；
   直读只出现在测试、演示脚本与本次探针里。因此覆盖表就是唯一事实源。
4. **`_THEME_FG` 的「双重身份」不构成阻碍，但有顺序要求**。
   `set_theme("light")` 也往 `_THEME_FG` 里写（它是 light 基表的载体）。
   `bind_theme()` 现有顺序就是「先 `set_theme` 重置，再整表替换」；
   变换式必须沿用这个顺序，否则未写入的角色会残留 light 基表值。
   只要保持「重置 → 整表 64/64 写入」，重叠身份不会产生脏读。
5. **第三张表反而会制造双事实源**：`role_spec` 只有一个覆盖槽位，加第三张表
   就必须再改 `role_spec` 的读取优先级，等于在渲染器里立第二套色表——正是
   §1「取色单一事实源」禁止的事。

#### 26.4.1 `LEGACY_FG_MAP` 退化成什么

- **前景别名表不再承载内容色**。64 个角色全部走变换（dark = 恒等），
  `LEGACY_FG_MAP` 只剩 chrome 类键（`table.border` / `hud.line` / `code.sep`
  → `border`），不再把 `block.*`、`code.*`、`heading*` 映射到 11 个语义色。
- **背景（surfaces / 选中底）仍走 `LEGACY_BG_MAP`**：`canvas / surface /
  elevated / sel`（HC 加 `sunken`）本来就是背景角色，与前景变换是两条线，
  继续用别名表，写入 `_THEME_BG`。
- 结果是「一张 `_THEME_FG` + 一张 `_THEME_BG`」，生产者两个（变换 / 别名），
  不新增表。

### 26.5 light / HC 的实际参数（原型实测，未进生产代码）

原型口径：基表 = `U.ROLES` 的 64 条 dark RGB；正文级角色 8 个
（`text / text.strong / text.dim / text.faint / sel.text / think.text /
quote / hud.val`），其余按装饰级。阈值直接取正文 4.5 / 装饰 3.0（HC 提到
7.0 / 4.5）。

#### 26.5.1 light：HSL 明度镜像 + 达标压暗（P2）

```
参数：
  H' = H                      # 色相不动
  S' = S                      # 饱和度不动
  L' = 1 - L                  # 明度镜像（暗底的亮字 → 亮底的暗字）
  若 contrast(RGB', bg_light) < target(role)：
      RGB'' = RGB' * k,  k 为 (0,1] 内满足阈值的最大缩放（二分 60 次）
  bg_light = #E6EBF2, target = 4.5（正文）/ 3.0（装饰）
```

实测结果：

| 指标 | P1：逐角色 max-k | **P2：HSL 镜像** | 参照：旧手调 light 表 |
|---|---|---|---|
| 去重色数 | 56 | **56** | 56 |
| 对比度未达标（64 角色口径） | 0 | **0** | 7 |
| 感知近同对（ΔE76<2.3） | 11 | **3** | 5 |
| 色相偏移 >1°（基色 S≥0.15） | — | **1**（`text.faint` 1.01°） | — |
| 需要二次压暗 | 57/64 | **11/64** | — |

为什么弃 P1：逐角色「刚好压到阈值」会把所有亮色挤到同一条阈值边界上，
`code.default` 与 `code.python` 的 ΔE 从 6+ 掉到 **1.36**，制造 11 对近同色。
P2 保留明度差、只在必要时压暗，近同对降到 3（优于旧手调表的 5）。

如实记录：另有 7 个角色整体色相偏移 >1°（最大 5.71°），全部是基色
**S<0.15 的近中性色**——低饱和时色相本身病态，8 位取整即可造成数度漂移。
因此闸门只对 `S≥0.15` 的角色断言色相，其余只登记不判失败。

#### 26.5.2 high-contrast：按阈值提亮（等比增益 + 向白混合兜底）

```
参数：
  bg_hc = #000000
  target = 7.0（正文，WCAG AAA）/ 4.5（装饰）
  若 contrast(RGB, bg) >= target：恒等
  否则：
      s = (1, 64] 内满足阈值的最小等比增益（二分 60 次）
      RGB' = clamp(RGB * s)
      若 RGB * s 发生裁剪（>255）→ 改用向白混合：
          RGB' = RGB + (255 - RGB) * t,  t 为满足阈值的最小值
```

> **【变更 2026-11-10 §29】** 上面是 §26.5 原型期参数（7.0 / 4.5），**不是落地值**。
> 生产实现是正文 4.5 / 装饰 3.0（`_FLOOR_BODY` / `_FLOOR_DECOR`），理由与
> `_DECOR_ROLES` 的集合在 §26.4 已写；本节保留原型读数不改写历史，落地值以
> §29.1 的门槛表为准。同理下面「去重色数 56 / 256 38」是原型（64 角色、无去重）
> 的读数，落地后是 65 角色 / 58 唯一色、256 45。

实测结果：

| 指标 | 数值 |
|---|---|
| 去重色数 | 56（与基表同 8 对） |
| 对比度未达标 | 0 |
| 色相偏移最大值 | **0.00°**（无裁剪，5 个提亮角色都是纯缩放） |
| 恒等 / 等比增益 / 向白混合 | 59 / 5 / **0** |
| 增益参数 | `code.num` 1.04、`code.sep` 1.191、`table.border` 1.366、`text.faint` 1.368、`hud.line` 1.601 |

注意 HC 的语义边界：它是「同一批色相按对比度闸门提亮」，不是重新配色。
59/64 角色与 dark 完全相同，只有 5 个低亮度角色被抬起来——这正是
「剔除低饱和 / 提升明度差」的字面含义，不要读成「HC 是一套新配色」。

#### 26.5.3 三档位仍然要说清（不重复「11 就够用」那种半个事实）

变换式恢复的是 **truecolor** 的 56 色；256 / 16 档仍受量化约束，必须逐档实测，
不能一句「256 也恢复」带过：

| 档位 | 基表 dark | 旧 COLOR=0 light | 变换后 light（P2） | 变换后 HC |
|---|---|---|---|---|
| truecolor | 56 | 56 | **56** | **56** |
| 256 | 42 | 27 | **24** | **38** |
| 16 | 6 | 7 | **7** | **6** |

如实判读：

- **dark 恒等 → 42 / 6，与今天完全一致**；
- **light 变换在 256 档是 24，比旧手调表的 27 少 3 色**——明度镜像把部分
  颜色推近到同一个 xterm 槽位。这是 256 档的真实小退，不能藏；
- **HC 在 256 档 38、16 档 6**，介于 dark 与 light 之间；
- 16 档是 ANSI 的物理上限（8 个前景基色），三个主题都在 6–7 色，
  变换不承诺改善。

若要求 256 档也不低于旧表，需要在变换后加一步「xterm 槽位去重选色」，
那是实施阶段的新增工作，不属本轮。

> 【补记 2026-11-10，见 §27.4】上表 light 24 / HC 38 是**逐角色 P2** 口径。
> 为保住 A2/A4（56 色 8 组）而改为「按唯一颜色分组、组内取最严阈值」后，
> 实测 light **20**、HC **41**——256 档丢得更多。两个口径都保留，引用时必须
> 注明是哪一种。

### 26.6 对比度闸门怎么断言（可测，不是「提升对比度」一句话）

实施阶段必须按下面 7 条写成断言；每条都给了当前原型的实测值：

| # | 断言 | 口径 | 原型实测 |
|---|---|---|---|
| A1 | dark 恒等 | `transform(role) == U.ROLES[role]["rgb"]`，逐字节 | 64/64 |
| A2 | dark 去重 | `len(set(...)) == 56`，重复组 == 基表 8 组 | 56 / 8 |
| A3 | light/HC 对比度 | 对全部 64 角色：`contrast(rgb', theme_bg) >= target(role)` | light 0 失败 / HC 0 失败 |
| A4 | 单射保持 | `len(set(rgb')) == 56`，且重复分组与基表**逐组相同** | 56 / 同构 |
| A5 | 色相保持 | 基色 `S>=0.15` 的角色：`|H'-H| <= 1.5°` | 最大 1.01° |
| A6 | 感知不新增塌陷 | `ΔE76<2.3` 的对数 ≤ 基线（dark 2 / light 3 / HC 2） | 2 / 3 / 2 |
| A7 | 幂等 | 连续绑定两次，`_THEME_FG` 逐值相同（输入取自 `U.ROLES`） | 成立 |

**A3 的两个必须写明的例外**（不能假装全绿）：

- dark 是恒等变换，**不改值**，所以它不参与 A3；基表自身在 64 角色口径下有
  3 条低于装饰/正文阈值：`hud.line 2.12`、`table.border 2.56`（装饰 3.0）、
  `text.faint 3.69`（正文 4.5）。这是**既有**状态，属 §22 登记范围，不在
  变换式里顺手改。
- 16 档不作为 A3 的口径（量化后必然塌陷，见 §26.5.3）。16 档另立一条
  「已知塌陷数不变」的回归断言，不承诺新增达标。

> 【变更 2026-11-10，见 §27.3】A3 原先只对**一种**底色（`theme_bg`）算，
> 「0 条不达标」因此不成立。现已扩成「角色 × 四种底色（canvas / surface /
> sel / focus）」矩阵并给出逐角色违例清单；A3 的判定以 §27.3 为准。

### 26.7 裁决 4 的复核：(b) 那 4 个槽位还需不需要（用数字答）

先明确判据：**「不需要」= 两个角色在三种主题下都不是同色，且 ΔE 高于
可辨阈值 2.3**。实测（dark 恒等 / light P2 / HC）：

| (b) 槽位 | 目标分离对 | dark | light | HC | 结论 |
|---|---|---|---|---|---|
| `syntax` | code.default vs block.user | 异 ΔE 7.0 | 异 5.5 | 异 7.0 | **不需要** |
| `syntax` | code.default vs heading1 / heading2 | 19.8 / 14.0 | 14.5 / 11.3 | 19.8 / 14.0 | **不需要** |
| `syntax` | code.python vs block.user | 12.9 | 6.8 | 12.9 | **不需要** |
| `syntax_alt` | code.data vs heading3 | 18.9 | 16.6 | 18.9 | **不需要** |
| `syntax_alt` | **code.data vs accent** | **同色 0.0** | **同色 0.0** | **同色 0.0** | **仍需要**（或改基表一行） |
| `syntax_num` | code.num vs text.faint | 异 2.7 | 异 3.4 | 异 12.8 | 数值可分，但 dark/light 贴着 JND |
| `removed` | diff.del vs error | 28.4 | 26.2 | 28.4 | **不需要** |

判读：

1. **你的判断对了 3/4**：`syntax`、`syntax_num`（严格等值意义）、`removed`
   在变换式下都不需要——它们的冲突原本是「11 槽映射」造成的，不是基表事实。
2. **错了 1 条，而且不是映射造成的**：`code.data` 与 `accent` 在 **dark 基表
   里就是同一个 RGB `#C792EA`**（§23.1 第 3 对），三种主题下 ΔE 都是 0.0。
   变换是确定函数，输入相同则输出必相同，所以任何变换都分不开它们。
   这不是「加语义槽」能解决的，正确落点是**基表改一行**（和另外 7 对
   重复同属一类问题），不是新增 `syntax_alt`。
3. `code.num vs text.faint` 的 ΔE 2.7 刚好越过 JND 2.3，属于「能测出差异、
   肉眼勉强」；若要求可辨，同样建议基表一行微调，而不是加槽位。

**结论**：(b) 的 4 个槽位在变换式里**一个都不需要**；但要补一条前置项——
先修基表里 `code.data == accent` 这一个重复（1 行），否则 56 色里有 8 对
重复这件事原样保留。

> 【变更 2026-11-10，见 §27.5】上表 `code.data vs accent` 行的「仍需要
> `syntax_alt` 槽」已撤回：根因是基表这两个角色本就同值，不是 11 槽映射。
> 改基表会让 A2 的 56/8 变成 57/7，属跨线数字，已登记为**待签字项**，
> 本线不执行。

### 26.8 本轮改动清单（代码 + 文档）

| 文件 | 改动 |
|---|---|
| `xlly_harness/cli/tui_render_bind.py` | 删 `BIND_ENV`/`BIND_DEFAULT`/`bind_enabled`；加 `COLOR_ENV/COLOR_DEFAULT="0"`、`GEOM_ENV/GEOM_DEFAULT="1"`、`color_enabled()`、`geom_enabled()`；`bind_theme` 归 COLOR，`split_columns`/`ask_card` 归 GEOM；模块与函数注释写明「为什么 0」 |
| `tests/tui_render_bind_test.py` | `BindBase` 清两个 env、新增 `ColorOnBase`；`DefaultValueTest` 重写（拆默认、单一出口、旧名失效）；新增 `LegacyDistinctTest`（56 / 8 组 / GEOM 不动颜色）；新增 `test_geom_off_returns_legacy_formula` |
| `tests/tui_render_snapshot.py` | 开关说明改为两个新 env |
| `tests/tui_selection_invariant_test.py` | 仅注释口径：默认已是基表路径，复测 11 色需显式 `COLOR=1`（断言与历史数字未动） |
| `outputs/sel-invariant/analyze.py` | `_use_path` 改设 `XLLY_TUI_BIND_COLOR`（旧名已失效，否则 A/B 两路会静默变成同一路）；报告文案同步口径 |
| `docs/ai/TUI.md` | 模块表开关说明 |
| 本文档 | §2 开关口径、§22/§23/§24 加【变更】指针、新增 §26 |

**未做（按边界）**：色值实现（变换函数）未写进生产代码；门禁阈值与快照
基线未动；`.trae/specs` 三件套未动；快照重录未做。

### 26.9 遗留与下一步（供排期，不属本轮）

1. 实现变换函数并接进 `bind_theme`（仍由 COLOR 开关控制，默认 0 直到验收）。
2. 基表 `code.data` 与 `accent` 去重（1 行），同时复核另外 7 对是否都需要保留。
3. light / HC 快照重录（需新基线，单独一轮）。
4. A1–A7 七条闸门写成单测；A6 的近同对基线随基表微调同步更新。

### 26.10 国际化

本轮无新增用户可见文本：只改开关名、常量注释与设计文档；
**无新增多语言 key**。

---

## 27. 五项后续：旧名清单、基表不变断言、四底色矩阵、退出条件、待签字项（2026-11-10）

本节接着 §26 写，**不覆盖前文**。所有数字为 2026-11-10 实测；凡与基线并列
的地方一律写成「实测 / 基线」，不再只给一个数。

### 27.1 旧环境变量全仓 grep：20 处命中与逐处处置

搜索式 `XLLY_TUI_BIND\b`（`\b` 保证不误伤 `XLLY_TUI_BIND_COLOR/GEOM`）。
命中 **20 处**：`xlly-harness` 内 18 处，`.trae/specs/spec.md` 2 处。
根目录启动器（`*.bat/*.sh/*.ps1/*.cmd`）、`.github`、`launchers/`、`scripts/`
均 **0 命中**（逐目录扫过，不是只看一个数字）。

| # | 位置 | 性质 | 处置 |
|---:|---|---|---|
| 1 | `xlly_harness/cli/tui_render_bind.py:16` | docstring 记录「不再是整包开关」 | **保留**（说明删名的原因） |
| 2 | `xlly_harness/cli/tui_render_bind.py:75` | `LEGACY_ENV` 检测常量 | **保留**（功能：检测并提示） |
| 3 | `tests/tui_render_bind_test.py:267` | 故意设旧名，证明「设了不生效」 | **保留**（夹具） |
| 4 | `tests/tui_render_bind_test.py:272` | 夹具清理 `pop` | **保留** |
| 5 | 设计文档 L30 | §0 变更说明 | **保留**（历史） |
| 6 | 设计文档 L62 | §3 关闭开关的回归证据 | **保留**（历史实测记录） |
| 7 | 设计文档 L265 / L281 | §11 边界与验收勾选 | **保留**（历史） |
| 8 | 设计文档 L308 / L336 | §13 既有失败 / 开关等价 | **保留**（历史） |
| 9 | **设计文档 L358** | 可复制的复现命令 `$env:XLLY_TUI_BIND="0"` | **迁移**为 `$env:XLLY_TUI_BIND_COLOR="0"`（今天照抄旧名会静默无效） |
| 10 | 设计文档 L421 | §17 描述已重写的测试 | **保留并在此标注**：该测试（`DefaultValueTest`）已在 §26.8 重写，L421 的 `BIND_ENV` 描述已失效，以 §26.8 与本节为准 |
| 11 | 设计文档 L835 / L863 | §25 词法统计、简写说明 | **保留**（历史） |
| 12 | 设计文档 L883 / L915 | §26.1 改前/改后、删名声明 | **保留**（本次裁决的出处） |
| 13 | `outputs/sel-invariant/report.md:113` | L09 报告的历史说明 | **保留**（只读产物，不改对方线） |
| 14 | `outputs/sel-invariant/analyze.py:858` | L09 脚本里的说明字符串 | **保留**（只读产物；该脚本的**取值**已在本线改为 `COLOR`，见 §26.8） |
| 15 | `.trae/specs/spec.md:11106` | 过期事实「默认路径 `XLLY_TUI_BIND=1`」 | **已在第五阶段就地标注【变更】**（紧随其后的 L11111 已写明拆分后的默认值）；本轮复核确认标注有效，无需再改 |
| 16 | `.trae/specs/spec.md:11191` | 拆分记录 | **保留**（历史） |

> 判据：**可执行指令（第 9 项）必须迁移；叙述性历史（第 5–8、11–14 项）保留；
> 过期事实（第 15 项）复核后确认已标注、不重复改；检测器与夹具（第 1–4 项）保留。**

#### 27.1.1 静默失效的警示（已落地，不是方案）

旧名被静默忽略，与「缺失基线被当成空基线」是同一类毛病：变量存在、进程
无感、用户以为生效。实现三件：

1. `tui_render_bind.LEGACY_ENV = "XLLY_TUI_BIND"`，**只检测存在性，不读取值**；
2. `legacy_env_notice()` 纯查询；`warn_legacy_env(stream=None)` 向 stderr 写
   **一条**提示（`_LEGACY_WARNED` 保证每进程只写一次，避免逐帧打花全屏）；
3. 调用点在 `tui_entry.main()` 参数解析后、进入全屏/原始模式**之前**
   ——放进 `bind_theme()` 会在全屏里写 stderr，破坏当前帧。

提示文案走 i18n `tui.bind.legacy_env`（10 个预设语种），内容为
「环境变量 {old} 已废弃，本次不生效；请改用 {color}（取色）与 {geom}（几何）」。
它**不是报错**：不改求值、不改退出码。

测试：`DefaultValueTest::test_legacy_env_warns_instead_of_silent_ignore`
（无旧名不写流 / 有旧名写一条 / 第二次安静）。

#### 27.1.2 `spec.md` 过期事实的复核结果

`.trae/specs/spec.md:11106` 原文称「默认路径 `XLLY_TUI_BIND=1`」。复核发现
第五阶段已在紧随其后的 L11111 加了【变更】标注，写明现在的默认是
`COLOR=0` / `GEOM=1`。因此**不重复改**，只在同节①补一条说明：旧名已删、
存在时提示一次（见 27.1.1）。历史数字与上下文保持原样。

### 27.2 硬前提变断言：`U.ROLES` / `U.BG_ROLES` 绑定前后逐值不变

§26.4 的硬前提「输入必须取不可变基表」此前只是约定。现加
`tests/tui_render_bind_test.py::BaseTableImmutableTest`：

```python
before_roles = copy.deepcopy(U.ROLES)
before_bg = copy.deepcopy(U.BG_ROLES)
for _ in range(2):
    for theme in ("dark", "light", "high-contrast"):
        bind_theme(theme)
assert U.ROLES == before_roles
assert U.BG_ROLES == before_bg
```

- 覆盖 **COLOR=1** 与 **COLOR=0** 两条路径（回退路径同样不许写基表）；
- 与 A7 的分工：A7 证明「当前实现没叠加」，本断言证明「输入源没被写坏」，
  包括以后别人往 `ROLES[role]` 加字段、改单值的情况；
- 用 `deepcopy` 全量比较，不假设表结构，新增字段自动纳入。

### 27.3 A3 扩成「角色 × 四种底色」矩阵（实测，含违例清单）

**口径**：变换原型 = §26.5 的 keyed 变体（按唯一颜色分组、组内取最严阈值，
以满足 A2/A4）；对比度为 WCAG `(L1+0.05)/(L2+0.05)`；阈值两套并列——
「逐角色」= 9 个装饰角色 3.0、其余 4.5（变换自身的判据），
「严格」= 全部 57 个前景角色（排除 15 个 `BG_ROLES`，与 L09 同集）一律 4.5。
**该变换尚未进生产代码**，本节是候选实现的实测，不是现网行为。

四底色取值（sel 由 `_pick_sel_bg` 在候选带内取「最差对比度最大」者；
focus 按 L09 C4 固定）：

| 底色 | dark | light | high-contrast |
|---|---|---|---|
| canvas | `#0B0F15` | `#E6EBF2` | `#000000` |
| surface | `#1B222C` | `#FAFBFD` | `#161616` |
| sel | `#3B2A5E` | `#CBE8E4` | `#3B2A5E` |
| focus | `#4D4D4D` | `#C2C2C2` | `#4D4D4D` |

违例数（实测；格式「逐角色 / 严格」）：

| 主题 | canvas | surface | sel | focus |
|---|---:|---:|---:|---:|
| dark | 2 / 5 | 6 / 8 | 10 / 10 | 36 / 33 |
| light（keyed） | 0 / 7 | 0 / 7 | 28 / 27 | 39 / 36 |
| high-contrast（keyed） | 0 / 5 | 3 / 5 | 10 / 10 | 36 / 33 |

**违例清单（逐角色，括号内为对比度）**

dark（恒等，即今天的基表）：

- canvas（2）：`hud.line` 2.12、`table.border` 2.56
- surface（6）：`block.meta` 4.02、`code.sep` 2.61、`hud.key` 4.31、
  `hud.line` 1.77、`mode.chat` 4.33、`table.border` 2.14
- sel（10）：`block.meta` 3.14、`code.num` 2.51、`code.sep` 2.04、
  `diff.del` 3.87、`hud.key` 3.37、`hud.line` 1.38、`mode.chat` 3.38、
  `mode.plan` 3.96、`table.border` 1.67、`text.faint` 2.41
- focus（36）：`accent` 3.51、`block.approval` 3.76、`block.error` 3.37、
  `block.meta` 2.12、`block.notice` 3.23、`block.result` 3.18、
  `block.thinking` 3.50、`block.tool` 4.26、`block.user` 4.46、
  `code.data` 3.51、`code.default` 4.26、`code.num` 1.69、`code.python` 3.22、
  `code.sep` 1.38、`code.web` 4.16、`diff.del` 2.61、`error` 3.37、
  `hud.key` 2.27、`hud.line` 1.07、`link` 4.35、`magic` 3.93、
  `mode.build` 4.04、`mode.chat` 2.29、`mode.goal` 3.41、`mode.plan` 2.68、
  `quote` 3.36、`table.border` 1.13、`text.dim` 3.22、`text.faint` 1.63、
  `tool.config` 3.34、`tool.memory` 3.50、`tool.net` 4.26、`tool.phone` 3.93、
  `tool.render` 4.27、`tool.write` 4.44、`user` 4.46

light（keyed）：

- canvas / surface：**0 条**（逐角色口径）；严格 4.5 下各 7 条
- sel（28）：`block.assistant` 4.17、`block.meta` 4.19、`block.plan` 4.17、
  `block.tool` 4.20、`block.user` 4.16、`block.warn` 4.39、`code.js` 4.19、
  `code.num` 2.79、`code.python` 4.20、`code.sep` 2.78、`code.shell` 4.19、
  `diff.add` 4.21、`hud.key` 4.18、`hud.line` 2.78、`mode.build` 4.17、
  `mode.goal` 4.18、`ok` 4.17、`table.border` 2.78、`text.faint` 2.78、
  `think.edge` 2.84、`tool.agent` 4.18、`tool.cmd` 4.18、`tool.env` 4.18、
  `tool.read` 4.17、`tool.render` 4.16、`tool.write` 4.18、`user` 4.16、
  `warn` 4.39
- focus（39）：`block.approval` 3.89、`block.assistant` 3.04、`block.meta` 3.05、
  `block.plan` 3.03、`block.result` 4.01、`block.tool` 3.06、`block.user` 3.03、
  `block.warn` 3.20、`bullet` 2.60、`code.default` 3.30、`code.js` 3.05、
  `code.num` 2.03、`code.python` 3.05、`code.sep` 2.02、`code.shell` 3.05、
  `code.web` 3.93、`diff.add` 3.06、`diff.del` 4.21、`heading1` 3.85、
  `hud.key` 3.04、`hud.line` 2.02、`inline.code` 3.34、`mode.build` 3.03、
  `mode.chat` 3.69、`mode.goal` 3.04、`ok` 3.03、`quote` 3.75、
  `table.border` 2.02、`text.dim` 4.06、`text.faint` 2.02、`think.edge` 2.06、
  `tool.agent` 3.04、`tool.cmd` 3.04、`tool.env` 3.04、`tool.read` 3.03、
  `tool.render` 3.03、`tool.write` 3.04、`user` 3.03、`warn` 3.20

high-contrast（keyed）：

- canvas：0；surface（3）：`code.sep` 2.95、`hud.line` 2.60、`table.border` 2.61
- sel（10）：`block.meta` 3.14、`code.num` 2.51、`code.sep` 2.04、
  `diff.del` 3.87、`hud.key` 3.37、`hud.line` 1.79、`mode.chat` 3.38、
  `mode.plan` 3.96、`table.border` 1.80、`text.faint` 2.41
- focus（36）：与 dark 同集，`text.faint` 变为 1.63、`code.num` 1.69、
  `code.sep` 1.38 等；完整清单见 `runtime/tmp/keyed_transform_probe.py` 输出

**结构性结论（比数字重要；【更正】见 §28.0：原文「两条规则都与主题无关」只对
focus 成立，sel 是分池的）**：sel 底由 `_pick_sel_bg` 在候选带内挑选、focus
底由 `focus_bg_params` **先试深池且阈值只 3.0**——两条规则都**与主题无关**，
且在变换**之后**执行。所以「只调前景变换」不可能让矩阵归零：light 的 sel
里 20 多条角色卡在 4.16–4.21，差的不是色相，是选中底本身太亮。
退出条件 3 需要同时改选中/聚焦底色池与阈值，属本线范围外。

> 【更正 2026-11-10】上段对 sel 的判断有误，保留原文仅作历史：sel 早已分
> 主题候选池（`tui_frame.py` L292–324），light 的 #CBE8E4 就是浅色池选出
> 的，不是「共用深色底」。真正与主题无关的是 focus（`ui_spec.py` L642 先试
> 深池）。sel 的问题是**评分无下限**、HC 复用 dark、以及 light 的选中底对
> canvas 只有 1.08:1。完整更正与联立求解见 §28.0–§28.1。

另记一条二阶风险：渲染器真实挑底时 light 的 focus 分布是
`{'#000000':28, '#2A2A2A':8, '#C2C2C2':28}`（`matrix.txt` 实测）。本节按
L09 C4 固定 `#C2C2C2` 是为了与 L09 对账；按真实分布，`#000000` 那 28 个
角色的对比度是另一组数，不能把本表当「最坏情况」。

#### 27.3.1 与 L09 的数并排：`text.faint` 3.69 vs 2.41 不矛盾

| 来源 | 角色值 | 底色 | 公式 | 结果 | 阈值 | 判定 |
|---|---|---|---|---|---:|---|
| 本线（§26.6） | `text.faint` `#5F6E82` | canvas `#0B0F15` | WCAG | **3.69** | 4.5 | 违例 |
| 本线（本节） | 同上 | surface `#1B222C` | WCAG | **3.08** | 4.5 | 违例 |
| **L09 C3** | 同上 | sel `#3B2A5E` | WCAG | **2.41** | 4.5 | 违例 |
| 本线（本节） | 同上 | focus `#4D4D4D` | WCAG | **1.63** | 4.5 | 违例 |

**两个数都对，只是底色不同**：3.69 对主面板底、2.41 对拖选紫底，同一角色、
同一公式。以后引用必须带底色，否则「3.69 达标 / 2.41 不达标」会被读成矛盾。

同法对齐另外三条（L09 点名的「换底色才暴露」）：

| 角色 | L09 值 | 本线复算 | 底色 | 备注 |
|---|---:|---:|---|---|
| `text_dim` focus | 不达标（未给数值） | **3.22**（基表 `#93A1B5`） | `#4D4D4D` | **同名不同值**：11 色语义表 `text_dim`=`#9AA9BC` → 3.53 |
| `ok` focus | **4.40** | **5.47**（基表 `#6EE7A0`） | `#4D4D4D` | **同名不同值**：4.40 是 BIND=1 语义表的 `#34D399`，不是基表 |
| `link` focus | **4.35** | **4.35**（基表 `#79C0FF`） | `#4D4D4D` | 完全一致（同值同式同底） |
| `diff.del` sel | 不达标 | **3.87** | `#3B2A5E` | 一致；阈值 4.5（正文级） |

`ok` 这一行是本轮最容易再被读错的地方：**「同名不同值」不是数据打架，是两张
表**。凡是跨线对账，先确认角色值取自哪张表（基表 64 角色 / 接线后 11 语义色）。

### 27.4 `COLOR` 翻回 `"1"` 的四条退出条件与当前卡点

四条必须**同时全绿**，缺一条默认值就停在 `"0"`：

| # | 退出条件 | 现状 | 卡点 |
|---:|---|---|---|
| 1 | A1–A7 全过 | **未过** | A6 近同对：light keyed 11 对 / 基线 3（新增 8）；HC 3 / 基线 2（新增 1）。A7 与 A1–A5 过 |
| 2 | 三主题各 56 色 8 组 | **过** | keyed 变换 56/8，同色被拆 0 对 |
| 3 | 对比度矩阵（四种底色）0 违例 | **未过** | §27.3：dark sel 10 / focus 36；light sel 28 / focus 39；HC surface 3 / sel 10 / focus 36 |
| 4 | 256 档不退化 | **未过** | light 实测 **20**（keyed）/ 24（逐角色 P2）/ 基线 **27**；HC 41 / 逐角色 38 / dark 基线 42 |

结论：**卡在第 1、3、4 条；第 2 条已过。** 其中第 3 条不是前景变换能修的
（见 27.3 结构性结论），第 4 条需要「xterm 槽位去重选色」的新增步骤。

> 与 §26.5.3 的口径差异：那里的 light 24 / HC 38 是**逐角色 P2**；本节
> keyed 变换实测 20 / 41。keyed 为了保住 A2/A4（56 色 8 组）对同色组取
> 组内最严阈值，压暗更多，256 档丢得更多——**这是 A2 与「256 不退化」
> 的直接冲突**，必须记账，不能只报一个好看的数。

### 27.5 待签字项：基表 `code.data == accent`（不顺手改）

事实：`U.ROLES["code.data"]["rgb"] == U.ROLES["accent"]["rgb"] == #C792EA`
（§23.1 第 3 对）。变换是确定函数，输入相同则输出必相同，**任何槽位都分不开**。
§26.7 原判「`syntax_alt` 槽仍需要」**撤回**——根因是基表先重了，不是 11 槽映射。

改这一行会让下列**既有数字**失效（都有人在读，故本线只登记不执行）：

| 数字 | 现测 / 基线 | 改后 | 受影响位置 |
|---|---|---|---|
| dark 唯一色 / 重复组 | 56 / 8 | **57 / 7** | A2、A4、`LegacyDistinctTest.ROLES_N/DISTINCT_N/DUP_PAIRS` |
| light keyed 唯一色 | 56 | **57** | A4 断言、§27.3 |
| HC keyed 唯一色 | 56 | **57** | 同上 |
| 256 档 | dark 42 / light 20 / HC 41 | 需重测 | 退出条件 4 |
| 近同对基线 | dark 2 / light（P2）3 / HC 2 | 需重测 | A6 |
| 快照 | `tests/` 下 TUI 快照基线 | light/HC 需重录 | §26.9 第 3 项 |
| 质量清单 | `docs/status/QUALITY.json` 读取方 | 同步 | 跨线 |

**签字前不动。** 用户裁定前，本节只作为登记；`code.data` 与 `accent` 继续同色。

### 27.5.1 已执行：`tool.memory == block.thinking`（基表缺陷，**非**塌陷产物）

**事实**（dark 基表，`ui_spec.py:111` 与 `:118 @c04d0792`）：
`U.ROLES["tool.memory"]["rgb"] == U.ROLES["block.thinking"]["rgb"] == #B296FF`。

**性质：基表缺陷，不是 `LEGACY_FG_MAP` 的产物。** 判据是关闭态（`COLOR=0`）也撞：
`bind_theme()` 走 `color-disabled` 早退、不写任何覆盖表，`role_spec` 直接读基表，
两个角色仍同值。与 §27.5 的 `code.data == accent` 同类，区别只是那一对**未**执行改动。

**处置**（2026-11-10，第一笔）：

- `tool.memory` → `#82A6FF`；`ansi16` 保持 `"95"`（改它等于顺手改 16 档观感，不在本笔）。
- 选色判据：与 `block.thinking` 的切比雪夫距离 **48**（R 通道 −48、G +16），
  最近邻居是 `block.notice`（23）。相对亮度 170.34→165.38（Δ−4.96），
  focus 底对比度 1.674→1.646，仍 `<` fixture floor 4.5 ——
  `contrast_focus_body_debt.json` 的 `["focus","dark","tool.memory"]` 条目**不动**（仍 86 条）。
- `light` 不动：`_LIGHT_FG` 下两者本来就是 `#3D1A9E` / `#6F4FAF`，不撞。

**数字影响**（关闭态基表，`probe_base_distinct3.py` 实测）：

| 主题 | 唯一色 | 同值组 | 说明 |
|---|---:|---:|---|
| dark | 57 → **58** | 8 → **7** | 本笔直接结果（`#B296FF` 那组被拆开） |
| light | 56（不变） | 9（不变） | 本笔未触碰 |
| high-contrast | 57 → **58** | 8 → **7** | 关闭态回落 dark，随 dark 变 |

`LegacyDistinctTest` 同步两处：`ROLES_N` 64→65、以及「三主题共用单一
`DISTINCT_N`」改为按主题真值表。两者性质不同，别混读：

- 64→65 与 light 的 56/HC 的 57 差异是**既有欠账**——本笔之前单独跑该类即得
  `65 != 64`，与本笔无关；
- dark 57→58、8→7 才是本笔引起。

**仍未解决**（登记，不在本笔）：light 下 `block.thinking == heading3`、
`info == link`、`code.default == heading4` 三对基表同值；dark 下
`accent == code.data`（§27.5）仍待签字。它们与本节同性质，都需要各自裁决。

### 27.6 弱项登记：`code.num vs text.faint` 贴着 JND 过

ΔE76（JND ≈ 2.3）：

| 主题 | 实测 ΔE | 余量 | 结论 |
|---|---:|---:|---|
| dark | **2.70** | +0.40 | 过，但贴门槛 |
| light（keyed，L09 分类） | **2.58** | **+0.28** | 过得更勉强 |
| light（逐角色 P2，§26.5 分类） | 3.4 | +1.1 | 较稳 |
| HC（keyed） | 2.70 | +0.40 | 过，贴门槛 |

写法纪律：写「贴着门槛过（余量 0.28–0.40）」，不写「达标」。§26.7 表里
light 3.4 是逐角色 P2 口径；按 keyed/L09 分类实测 **2.58**，以更弱者为准。

### 27.7 本轮改动清单（代码 / 测试 / 文档）

| 文件 | 改动 |
|---|---|
| `xlly_harness/cli/tui_render_bind.py` | 加 `LEGACY_ENV`、`_LEGACY_WARNED`、`legacy_env_notice()`、`warn_legacy_env(stream=None)`；`import sys` / `from ..i18n import t`；docstring 说明新增唯一用户文本走 i18n |
| `xlly_harness/cli/tui_entry.py` | `main()` 参数解析后、进全屏前调用 `warn_legacy_env()` |
| `xlly_harness/i18n.py` + 8 个 `i18n_data/*.py` | 新增 `tui.bind.legacy_env`，10 语种齐全 |
| `tests/tui_render_bind_test.py` | 新增 `BaseTableImmutableTest`（2 例）、`test_legacy_env_warns_instead_of_silent_ignore`；模块 docstring 覆盖项 9 → 11 |
| `docs/design/ui/TUI-RENDER-BIND.md` | L358 旧名命令迁移；新增 §27（本节） |
| `docs/ai/TUI.md` | `tui_render_bind` 行补「旧名存在时提示一次」 |
| `.trae/specs/spec.md` | L11106 过期事实加【变更】标注（不删历史） |

未做（按边界）：基表色值未动、A2 的 56/8 未动、变换函数未进生产代码、
sel/focus 底色池未动、未重录快照、未 push、未改历史。

`docs/ai/FACTS.md` 未动：全仓 grep 确认它不索引这两个开关名（0 命中），
不需要重新生成。

### 27.8 国际化

新增 1 个 key，10 个预设语种全覆盖：

| key | 用途 | 参数 |
|---|---|---|
| `tui.bind.legacy_env` | 旧开关废弃提示（stderr，一次） | `old` / `color` / `geom` |

`missing_keys()` 与 `tests/server_i18n_guard_test.py` 会扫底层 `_MESSAGES`
抓缺口；本 key 在 `i18n.py`（zh/en）与 8 个语种文件同分区各一行。

---

## 28. 六项复核：底色主题化、判据统一、ΔE 公式、256 槽位、提交与命名规矩（2026-11-10）

本节回答六件事，全部以**实测**为准。探针：`runtime/tmp/bg_dist_probe.py`（挑底
分布）、`joint_solve_probe.py`（C1–C6 与联立）、`deltae_probe.py`（ΔE 双公式）、
`slot_probe.py`（256 冲突）。四个脚本均在 gitignore 的 `runtime/tmp/`，
不进版本库。

> [2026-11-10 签字后补] 落地阶段又加了两个探针与四份留档，均在同一
> `runtime/tmp/`（gitignore）：
>
> | 文件 | 用途 |
> |---|---|
> | `step_matrix.py` | 用与 §28.2 同源的 keyed 表注入 `ui_spec`，重跑 C1–C6；`PROBE_LEGACY_ORDER=1` 可复现旧 focus 顺序 |
> | `sep_obs_probe.py` | 分隔线 `table.border` / `hud.line` 的实际观测对比度（「已知低对比」清单用） |
> | `matrix_step2_before.txt` / `matrix_step2_after.txt` | 第 2 步（focus 取池）前后矩阵 |
> | `step2_before.txt` / `step2_after.txt` | 第 2 步前后的挑底分布（真实调用路径） |
> | `joint_step3_after.txt` | 第 3 步后的联立上界与现状 C6（1.09–1.20 复算） |

### 28.0 先更正 §27.3 的结构性结论（撤回一半）

| 原判 | 实测 | 处置 |
|---|---|---|
| 「sel 底与主题无关」 | **错**：`_SEL_TC_DARK` / `_SEL_TC_LIGHT` 是两套池（L292–304），`_sel_candidates()` 按 `U.theme_name()` 取池（L330–340）；light 实际挑中 `#CBE8E4`（浅青） | 撤回 |
| 「focus 底与主题无关」 | **对**（当时代码）：`focus_bg_params()` 对任何主题都 `for dark in (True, False)`（旧 L642），先深池、达 3.0 即返回 | 作为**历史事实**保留；【变更·已修】见 §28.8 第 2 步 |
| 「两者都在变换之后执行」 | **对**：挑底发生在渲染期（`_sel_bg_for_segments` / `tui_roles.focus`），输入的是变换后的前景 | 保留 |

改动最小的一处、后果最大的一处，恰好不在同一函数里：sel 是**分池但无下限**，
focus 是**有下限但无视主题**。上一节把两者合并成一句话，抹掉了这个差别。

> 【变更·2026-11-10 签字后第 2 步】「focus 无视主题」已修：`focus_bg_params`
> 改走 `_focus_pool_order()`（`ui_spec.py` L630），light 先浅池、dark/HC 先深池。
> 上表该行保留的是**旧代码的实测结论，不是现状**；现状实测见 §28.2 与 §28.8。

### 28.1 sel / focus 底色的规则位置、性质、主题化与联立求解

#### 28.1.1 位置（逐行）

| 规则 | 文件 | 行 | 内容 |
|---|---|---:|---|
| sel 深色池 | `tui_frame.py` | L288–297 | `_SEL_TC_DARK`：深橙 / 深蓝 / 深紫 / 深青 4 个候选 |
| sel 浅色池 | `tui_frame.py` | L298–304 | `_SEL_TC_LIGHT`：浅橙 / 浅蓝 / 浅紫 / 浅青 4 个候选 |
| sel 256 / 16 池 | `tui_frame.py` | L305–311 | 256 深/浅各 9–10 格；16 档共 16 个码 |
| sel 池登记表 | `tui_frame.py` | L313–324 | HC 显式复用 dark 三档（L320–323 有注释） |
| sel 挑池 | `tui_frame.py` | L339–348 | 按 `U.theme_name()` 取池；【变更】未登记主题 `raise KeyError`，**不再按明暗猜池** |
| **sel 评分** | `tui_frame.py` | **L387–432** | 【变更】返回 `(sgr, min_score, degraded)`；`score = min(对比度)` 仍只做 argmax，但 `min_score < SEL_MIN_CONTRAST(3.0)` 时 `degraded=True`（L333） |
| sel 禁用项 | `tui_frame.py` | L401–408 | 禁前景自身的 RGB 与 canvas；**不做「底对 canvas 是否可见」检查** |
| sel 降级输出 | `tui_frame.py` | L451–468 / L578–580 | 【新增】`_note_sel_degraded()` 写 `tui.sel.degraded` toast（6 秒、按主题/档位/分数去重，不覆盖应用层提示）；由 `apply_selection` 调用 |
| focus 阈值 | `ui_spec.py` | **L542** | `FOCUS_MIN_CONTRAST = 3.0`（单一常量，角色级下限**未签发**） |
| focus 深/浅池 | `ui_spec.py` | L544–547 | 深池 `#4D4D4D`/`#2A2A2A`/`#000000`；浅池 `#C2C2C2`/`#E8E8E8`/`#FFFFFF` |
| **focus 挑底** | `ui_spec.py` | **L644** | 【变更】`for dark in _focus_pool_order()`（L630）：light 先浅池，dark/HC 先深池；未登记主题 `raise ValueError` |
| focus 可见度 | `ui_spec.py` | L621–625 | `_distinguishable()`：对 canvas ≥1.15 **或** RGB 最大差 ≥40 |
| 契约落点 | `tui_roles.py` | L288–345 | `focus()` 只叠背景（**无非颜色提示**，见 §28.1.5 C6-2）；`focus_bg_params()` 只回背景参数 |
| 主题入口 | `ui_spec.py` | L211 / L310–325 | `THEMES = ("dark", "light")`；【变更】未知名字（含 `high-contrast`）`raise ValueError`，**不再静默回退 dark** |

#### 28.1.2 刻意还是遗漏

- **focus「先深池」是刻意的**：旧 L627–629 docstring 写明「亮前景→深底、暗前景→
  浅底」，顺序就是这条意图的实现。
- **focus「不看主题」是遗漏**：意图是「按前景亮度选」，但实现用「深池优先」近似
  了它。light 主题里前景是暗的，深池 `#000000` 对暗前景的对比度很高，于是
  **第一个候选就达标并返回**，浅池永远轮不到。实测 light 的 57 个单角色调用
  分布：`{'#000000':20, '#2A2A2A':18, '#C2C2C2':19}`——20 个角色拿到的是一块
  黑底。多前景行（`matrix.txt`，上一轮）分布是
  `{'#000000':28, '#2A2A2A':8, '#C2C2C2':28}`；**两数口径不同**（单角色 vs
  整行前景集合），并列存档，不互相替代。
- **sel「无下限」是遗漏**：L398–404 只做 `argmax`，没有「最低可读」概念。
  实测 light 全角色合并评分时，四个候选的最低分分别是
  `#F0B27A 1.87 / #C9DCF5 2.47 / #DCD2F2 2.39 / #CBE8E4 2.66`——**四个候选没有
  一个够 3.0**，但函数照样返回最高的那个，且不报警。
- **HC 复用 dark 是登记过的权宜**（L320–323 注释），但 `ui_spec.set_theme()` 的
  `THEMES` 只有 dark/light（L211），`"high-contrast"` 会**静默回退 dark**
  （L310–323）。实测 `set_theme("high-contrast")` 后
  `role_spec("canvas", bg=True)` 仍返回 `#0B0F15`，sel/focus 分布与 dark
  逐值相同。也就是说：HC 在 `ui_spec` 层**没有角色表**，它的 canvas/surface
  来自 `tui_palette`，角色色来自 dark 基表——**这是分层的缺口，不是配色选择**。

> 【变更·签字后三处已修，以上三条是**当时的诊断**，不删】
>
> 1. **sel「无下限」** → 改为**带报告的下限**：`_pick_sel_bg` 返回
>    `(sel_bg_sgr, min_score, degraded)`；`min_score` 是**实际算出来的**带内
>    最低对比度，不是阈值；`min_score < SEL_MIN_CONTRAST(=3.0)` 时
>    `degraded=True`，由 `apply_selection`（L578–580）调 `_note_sel_degraded`
>    写 `tui.sel.degraded`。**挑底规则一个字节没改**（仍是 argmax），
>    这一步只把「都不够」从隐藏状态变成可见状态。
> 2. **focus「不看主题」** → `_focus_pool_order()`（L630）：light 先浅池、
>    dark/HC 先深池；未登记主题 `raise ValueError`。
> 3. **HC「静默回退 dark」** → `set_theme()`（L310–325）改为 `raise ValueError`。
>    HC 的完整表只有 `tui_render_bind.bind_theme("high-contrast")` 一份，
>    `ui_spec` 不复制第二份（理由见 §28.1.4）。
>
> 三处改动的前后实测都在 §28.8；第 1 步特意做到「数字不变」，见该节纪律。

#### 28.1.3 会不会动 A2 / 快照 / 「选中只改背景」

| 对象 | 判定 | 依据 |
|---|---|---|
| A2（56 色 8 组） | **不动** | 主题化只改背景 RGB / 背景 SGR；前景值一个字节不改 |
| A4（单射 + 同色组同构） | **不动** | 同上，作用于前景 |
| 「选中只改背景」契约 | **不动** | `_pick_sel_bg` 返回 `(sgr, min_score, degraded)`（【变更】原为 `(sgr, rgb, score)`）；`focus_bg_params` 只回 `48;…`；`tui_roles.focus()` 只叠背景 |
| 快照 | **需重录** | sel/focus 的背景转义字节会变；这是预期内的重录，不是回归。**按签字第 7 条，压到第 4 步统一重录** |
| HC 路径 | **改为显式失败** | 【变更】原判「需补一层」；签字后选「未知名直接失败」，理由见 §28.1.4 第 3 条 |

#### 28.1.4 主题化方案（最小改动）与落地状态

原方案四条（2026-11-10 早间登记），签字后的落地状态：

| # | 原方案 | 状态 | 实际落地 |
|---|---|---|---|
| 1 | sel 改成「带下限的 argmax」 | **改口径后落地** | 签字版**不改挑底**，只加 `degraded` 报告（§28.1.5 C6-1）。`SEL_MIN_CONTRAST=3.0` 是**名义下限**，不用来筛候选——理由是四个候选在 light 全都不够，筛完只剩空集，等于把「降级」藏成「无解」 |
| 2 | focus 池顺序按主题 + 角色级下限 | **前半落地，后半未签发** | `_focus_pool_order()` 已落地；**角色级下限未签发**，`FOCUS_MIN_CONTRAST` 仍是单一 3.0，C4 仍按「任何前景 4.5」判（§28.2） |
| 3 | HC 补层 **或** 显式报错 | **选「显式失败」** | 理由见下 |
| 4 | 只改背景，前景与基表一行不动 | **已遵守** | 见 §28.7 「未做」清单 |

第 3 条的选择与理由（签字要求写清，不许只写结论）：

- **选「未知名直接失败」，不补 HC 表。**
- `ui_spec` 是取色的**唯一事实源**（R136.100）；`high-contrast` 的完整 15 角色
  表由 `tui_render_bind._fg_table/_bg_table` 按 `tui_palette` 生成。若在
  `ui_spec` 再写一份 HC 表，就有两张会各自漂移的表——正是本轮要消灭的东西。
- 「静默回退 dark」更坏：`set_theme("high-contrast")` 会以**正常运行**的姿态
  返回 dark 的 56 色，调用方无法区分「HC 生效」与「HC 没生效」。
- **代价必须写明**：`ui_spec` 层面对 HC 的 `role_spec("canvas")` 只在
  `bind_theme("high-contrast")` 之后才正确；任何仍直接调用
  `U.set_theme("high-contrast")` 的旧代码会**立刻抛 `ValueError`**。
  这是有意的：宁可启动期报错，也不静默配色错（实测旧路径下 HC 的
  canvas/sel/focus 与 dark 逐值相同，见 §28.1.2 第 3 条）。
- **反向的一条：过高的对比也是缺陷（本轮最有价值的判断）。** light 的 focus
  从 26 个角色拿 `#000000` 变成 `50×#C2C2C2 + 7×#FFFFFF`，而 `#000000` 对
  light canvas `#E6EBF2` 是 **17.53:1**——不是看不见，而是**把浅色面板刷成
  黑块**。
- 所以：**对比度不是单调指标，上下都要有界。** 低于下限是「看不见」，
  高于上限是「糊成一块」；若当初按「把对比度拉高」去修，这 26 个角色
  会越修越黑，最后一片黑块。C1–C5 只写下限，是**不完整的一半**。
- 上界不是拍出来的：它与「全部前景达标」联立后有硬顶——dark 最深只能到
  `#000000`（对 canvas 1.09）、light 最亮只能到 `#FFFFFF`（1.20），所以
  **dark / light 的可实现 c6 带是 [1.05, 1.09–1.20]**（推导见 §28.1.5）。
- **HC 不在这条带里，必须单列（本轮补正）。** HC 的 canvas 本身就是
  `#000000`，「朝 canvas 收」的纯色极值退化成 **1.00**——不是实现得差，
  是这条路在纯色空间里不存在；它的 1.14 来自「前景全达标 + 分隔线豁免」
  的**约束解**（sel `#0A1425` / focus `#141414`，§28.1.5 表）。因此断言
  不能三主题共用一条带：共用会把 HC 的 1.00 判假红，或把 1.14 当纯极值
  判假绿。落地形态见 `tests/tui_render_bind_test.py` 的
  `C6UpperBoundTest`（dark/light 走纯极值带，HC 走「canvas 即极值」断言）。

#### 28.1.5 与「选区自身可见度下限」（C6）联立求解

C6 在 L09 产物里**没有定义**（`report.md` L179–183 只有 C1–C5）。本线按
「选区对画布必须看得见」先给出过一个待签字定义：

> 【已废·待签字原稿，留档】**C6**：`contrast(sel_bg, canvas) ≥ c6` 且
> `contrast(focus_bg, canvas) ≥ c6`，`c6` 待签字（现值仅由
> `_distinguishable()` 的 1.15 兜底）。

签字版把**一条判据**拆成**两条并列判据**（sel 与 focus 的可实现手段不同，
不能共用一条）：

> **C6-1（sel，选区）**：观测值 `contrast(sel_bg, canvas) ≥ 1.05`，且**必须
> 同时报告实际值**。**不给 sel 加非颜色提示要求**——终端选区内画不出边框，
> 背景是唯一提示；要求做不到的提示只会换来假达标。
>
> **C6-2（focus，面板）**：两条**同时**成立——
> 1. **非颜色提示**：边框条或标题条（面板可画框，所以这是硬要求）；
> 2. `contrast(focus_bg, canvas) ≥ 1.05`。

现状（`joint_step3_after.txt` §F / `matrix_step2_after.txt`）：

| 主题 | sel 底 | sel 观测 | C6-1（≥1.05 且报值） | focus 底 | focus 观测 | C6-2 非颜色提示 |
|---|---|---|---:|---|---:|---|
| dark | `#3B2A5E` | **1.54** | 数值过 / 已报值 | `#4D4D4D` | **2.27** | **未实现** |
| light | `#CBE8E4` | **1.08** | 数值过 / 已报值 | `#C2C2C2` | **1.49** | **未实现** |
| HC | `#3B2A5E` | **1.68** | 数值过 / 已报值 | `#4D4D4D` | **2.48** | **未实现** |

→ **C6 判定：C6-1 三主题过（数值 ≥1.05，实际值已在上表报出）；C6-2 数值
半边过、非颜色提示半边未过。** `tui_roles.focus()`（L288–345）现在只叠背景，
没有边框条/标题条；这一半**不得写成「已满足」**，也不得为了让表格全绿而
把它从判据里删掉。

三约束联立（① 前景在底上 ≥ 角色下限；② 底对 canvas ≥ c6；③ 色相不动）：

| 主题 | 底色 | ①+③ 下 c6 的**上界**（分隔线按 3.0 判） | ①+③ 下 c6 的**上界**（分隔线豁免） | 现状 c6 |
|---|---|---:|---:|---:|
| dark | sel | **无解** | **1.09**（`#000000`） | 1.54（`#3B2A5E`） |
| dark | focus | **无解** | 1.09（`#000000`） | 2.27（`#4D4D4D`） |
| light | sel | 1.20（`#FFFFFF`） | 1.20（`#FFFFFF`） | **1.08**（`#CBE8E4`） |
| light | focus | 1.20（`#FFFFFF`） | 1.20（`#FFFFFF`） | 1.49（`#C2C2C2`） |
| HC | sel | 1.00（`#000000`） | 1.14（`#0A1425`） | 1.68（`#3B2A5E`） |
| HC | focus | 1.00（`#000000`） | 1.14（`#141414`） | 2.48（`#4D4D4D`） |

**【已废·算术不可能】`c6 ≥ 1.5`（上一版提法，留档复算）**

上一版曾要求 `c6 = 1.5`。这是**算术错误**，不是口径分歧，必须连算式一起留档，
不许静默删掉——删掉之后，后来人会重新提出同一个数。

上界怎么算出来的（`joint_solve_probe.py` §E，本轮在 `joint_step3_after.txt`
复算一致）：把 sel/focus 的每个底候选沿明度轴双向扫（0→50% 向黑 + 向白混合，
**保色相**），只保留「该底上**所有**前景都达到角色下限（正文 4.5 / 装饰 3.0）」
的候选，再取这些候选对 canvas 的可见度最大值：

| 主题 | 判法 | sel 上界 | focus 上界 |
|---|---|---:|---:|
| dark | 分隔线按 3.0 判 | **无解** | **无解** |
| dark | 分隔线豁免 | **1.09**（`#000000`） | **1.09**（`#000000`） |
| light | 两口径相同 | **1.20**（`#FFFFFF`） | **1.20**（`#FFFFFF`） |
| HC | 分隔线按 3.0 判 | 1.00（`#000000`） | 1.00（`#000000`） |
| HC | 分隔线豁免 | 1.14（`#0A1425`） | 1.14（`#141414`） |

所以上界 = **1.09–1.20**：dark 最深只能到 `#000000`，它对 canvas `#0B0F15`
的可见度就是 1.09；light 最亮只能到 `#FFFFFF`，对 canvas `#E6EBF2` 是 1.20；
HC 夹在 1.00（不豁免）与 1.14（豁免）之间。**`c6 = 1.5` 要求底比「纯黑对
深底」还可辨**——那只能通过「违反①」换：让前景掉到角色下限以下。现状
dark sel 1.54 / focus 2.27 正是这种代价（sel 10 条、focus 31 条违例），
所以它们不是「解」，是「拿可读性买的可见度」。

三条结论，必须一起读：

1. **`table.border` / `hud.line` 的定性不是记账问题，是可行性前提。** 按 3.0
   判，dark 的 sel/focus **无解**——因为 `#46566B`（`table.border`）在任何
   深底上都到不了 3.0；豁免后才有解。另一条线的定性落下来，dark canvas 的
   「2」才会变成「0」，dark sel/focus 的「无解」才会变成「1.09」。
2. **c6 的上界只有 1.09–1.20。** 任何 `c6 ≥ 1.5` 的要求与「全部前景达标」
   **互斥**。现状里 dark sel 的 1.54、focus 的 2.27 不是解，是**以违反①为
   代价**换来的（sel 10 条、focus 31 条违例正是代价；31 是逐角色实际底口径，
   单底 `#4D4D4D` 口径为 33，两数并列见 §28.2）。
3. **三个约束同时成立的唯一出路**：`c6 ≤ 1.2` + **非颜色可见性**（1 列边框 /
   字形 / 反显标记）。不引入非颜色手段，就只能在「读得清」和「看得出选中」
   之间二选一。light 现状 1.08:1 属于「看得出选中」这一侧已接近失效。

> **结论段（写死，不许再改写成「优化项」）**：**底色主题化是必要条件，不是
> 优化项。** 只要 sel/focus 的底色仍由「不分主题的挑底规则 + 无下限评分」
> 产出，前景变换无论怎么调，矩阵都不可能归零；把底色主题化与 C6 联立求解，
> 是退出条件 3 的前置条件。
>
> 【变更·2026-11-10 签字后】这段结论的**前提已部分落地**：focus 已按主题取池
> （§28.8 第 2 步），未登记主题已显式失败（第 3 步）；**sel 挑底规则仍未主题化**
> （只加了降级报告）。因此「必要条件」仍成立，但「不分主题的挑底规则」现在
> 只指向 sel，不再同时指向 focus。

#### 28.1.6 C6-2 的非颜色提示：字形选择与代价（**未实现 · 待签字**）

现状：C6-2 **数值半边过**（focus 底对 canvas 的实测值达标），**非颜色提示
半边未过**——`tui_roles.focus()` 只叠背景。该口子保持敞开，**不写下调**：
**focus 必须有非颜色提示，且底对 canvas ≥1.05**。理由：终端选区画不出
「选区框」，背景是唯一提示；focus 可以有边框条 / 标题条，所以它有解。
**不得把要求改成「只要背景就够了」。**

**字形前提（本轮补的硬约束）：`▌` 是 U+258C，EAW = Ambiguous。**
CJK 宽度终端把它画 **2 列**，而项目宽度的唯一来源 `widths.dw()`（`widths.py`
只把 W/F 记 2 列、A 记 1 列）实测 `dw("▌") == 1`。两者不一致时，「替换
1 个空格、字符总宽不变」在这些终端上**直接加宽 1 列**，右边界会被推出屏幕。
这不是观感问题，是破版。

两条路，**选定 A（换 Narrow 字形 `|`）**：

| 路 | 做法 | 判定 |
|---|---|---|
| A | 换成 EAW=Na 的 ASCII 竖条 U+007C，`dw()` 与终端一致 | **选它** |
| B | 保留 U+258C，`_mono_focus_text()` 按 `dw()` 实算占位，允许各主题可用宽度不同 | 否 |

选 A 的理由（为什么不是 B）：

- `dw()` 是本项目宽度的**单一事实源**（与「`ui_spec` 是唯一取色源」同一条
  原则：一处权威表，不许第二份）。B 要把 `dw("▌")` 改成 2，会让树里**所有**
  用到 `▌` 的地方在非 CJK 终端上多出 1 列空白——为一个字符改全局宽度表。
- 「marker 占 2 列」是**终端属性**，不是**字符属性**。B 把这件终端属性固化
  进宽度表，等于用错了变量：同一份代码在另一类终端上又错回去。
- A 的代价只有「竖条更细」一条，用独立角色 `focus.marker` 的对比度下限
  （≥3.0）兜住；兜不住的主题不启用 marker，而不是放宽下限。

方案（最小改动，复用既有接口）：`_mono_focus_text()` 已经在用 `own` 做
1 列替换，把同一机制扩到彩色路径——**替换而不是追加**：

1. `focus()` 增加 `marker=None` 参数；非空时把行首（或行尾，取离内容最远
   的一侧）**1 个空格替换为 `|`**（U+007C，EAW=Na）。宽度**一律以 `dw()`
   计，不以 `len()` 计**；
2. `|` 用独立角色 `focus.marker` 取色（`role_spec("focus.marker")`），
   **不复用行内前景**——否则深色行里的标记会跟正文一起淹没；
3. 该行没有可牺牲的空白时**不退化为覆盖正文首字**，而是回退为纯背景，
   并在 `tui.sel.degraded` 事件里带 `marker=none`。

代价（按验收顺序，任一项不过则该项处置必须执行）：

| # | 代价 | 怎么验 | 不过时怎么办 |
|---|---|---|---|
| 1 | 宽度可能被破坏（行本身占满） | **不用 `U.plain()` 比长度**：断言 `dw(marker) == 1` 且 `dw(替换后行) == dw(原行)`，25 个 focus 落点逐一 | 回退纯背景 + `degraded` 事件，宁可不提示也不破版 |
| 2 | 竖条太细，在部分角色下不可见 | `contrast(marker, focus_bg) ≥ 3.0`，逐主题逐角色 | 该主题不启用 marker，登记为未达标，不静默通过 |
| 3 | 逐字节快照会变 | 先归档三份快照（§28.8 第 4 步） | 未归档不动实现 |
| 4 | 需在 `ui_spec` 新增 1 个角色 | 与「`ui_spec` 是唯一取色源」一致 | 若拒绝新增角色，本方案作废——没有独立色就无法单独校可见度 |

**为什么断言不能只写「`U.plain()` 宽度相等」**：`U.plain()` 剥的是转义
序列，不涉及字形占几列；U+258C 在 `dw()` 与 CJK 终端下都能得到「plain
宽度相等」，而实际列数差 1。宽度断言必须落在 `dw()` 上，另附一条**字形
属性**断言（`east_asian_width(marker)` 不属于 `A` / `W` / `F`），两条同时
过才算过。落地形态见 `tests/tui_render_bind_test.py` 的
`FocusMarkerGlyphTest`。

不做的事：不追加字符（会破宽度）、不覆盖正文首字（会丢信息）、不改判据、
不选 Ambiguous/Wide 字形。

**当前状态：字形已选定、代价已列，但 marker 未接入渲染。这是本线唯一
还开着的口子。**

#### 28.1.7 `set_theme("high-contrast")` 可达性盘点（本轮实测）

问题：`ui_spec.set_theme` 对未登记主题改抛 `ValueError` 后，**有没有调用点
会让 TUI 起不来**。方法：全树 `set_theme(` 调用点 + 配置默认值/合法集合 +
四个启动器 + `XLLY_TUI_*` / `XLLY_THEME` / `--theme` 入口。

**全部调用点（`xlly_harness/`，7 处）：**

| 文件:行 | 传入值来源 | 能否是 `high-contrast` | 后果 |
|---|---|---|---|
| `tui_render_bind.py:213` | 字面量 `light` / `dark` | 否 | — |
| `tui_render_bind.py:222` | 字面量 `light` / `dark` | 否 | — |
| `tui_prefs.py:64` | `theme_names()` 轮换结果 | 否 | 另有 `try/except` |
| `tui_status.py:249` | `ui.theme`，先过 `_theme in theme_names()` 闸 | 否 | 闸外静默忽略 |
| `tui_dialogs.py:795` | 主题列表项，且 `name in theme_names()` | 否 | — |
| `tui_settings.py:1154` | `_apply(v)`，`v` 来自 **custom 自由文本** | **是** | `except Exception: pass` 吞掉 |
| `tui_theme_probe.py:139` | 先判 `canonical in U.theme_names()`，否则走 `bind_theme` | 否 | 探测器，非启动路径 |

**入口盘点：**

- 四个启动器（`启动-Windows.bat` / `启动-Linux.sh` / `启动-macOS.command` /
  `启动-Termux.sh`）：实测只有一个 `XLLY_TMP`，**不注入主题、不设 TUI 变量**。
- 配置默认值：`config_data.py:306` `"theme": "dark"`、`config.py:705`
  `TUI_THEME="dark"`；`config.py:1651` 读 `ui.theme` **无白名单**（任意串可落盘）。
- 合法值集合：`ui_spec.theme_names()` = `dark` / `light`；`tui_palette` 另有一套
  名字（含 `high-contrast`），**只被 `bind_theme` 消费**，不经 `set_theme`。
- 环境变量：`XLLY_THEME` 仅 `color.py:300` 消费（品牌色模块，与 `ui_spec` 无关）；
  `XLLY_TUI_*` 只有 BIND_COLOR / BIND_GEOM，不携带主题名。`--theme` 仅
  `tui_theme_probe.py:661`（探测器）。

**结论（不是二选一，实测是第三种）：有且仅有一条路径能把它送进
`U.set_theme`——设置页自由文本输入——但该处 `except Exception: pass`，
所以不会崩 TUI。** 因此：

1. **不是死代码**（有一处可达），注释里不能写「当前无入口」；
2. **不是崩溃项**（唯一可达点吞掉异常），不必为它补 HC 表；
3. **但它仍是静默失败**：`_apply` 先 `st.theme = v` 再写
   `ui.theme` 落盘，之后每帧 `bind_theme("high-contrast")` 在默认
   `XLLY_TUI_BIND_COLOR=0` 下走 `tui_render_bind.py:212-215`
   （`set_theme("dark")` + `reason:"color-disabled"`）——用户看到的是
   **「选了没反应」**，正是 `ValueError` 想消灭的那种静默。

**处置（2026-11-10 批准后已落地）：边界收在入口，静默失败同时消掉。**
`tui_settings.py` 的 `_apply`（L1152–1178）改为**先白名单、后写状态**：

1. `name = str(v).strip().lower()`，不在 `theme_names()` 里就**直接返回
   False**——**不写 `st.theme`、不调 `_config_set`，即不落盘、不改进程
   状态**；同时 `self._notice(...)` 给一次可见反馈。反馈复用本模块既有的
   无效值提示模板（L1135「输入无效：%s 需要 %s 值」），**没有现场新造词条**。
2. 只在白名单通过后才 `set_theme(name)` → `st.theme = name` → 落盘。
   `ui_spec.set_theme` 的 `ValueError` **保留作纵深防御**：白名单与真实
   登记表万一不一致（有人删了 `THEMES` 里的项），仍走同一条「提示 + 不落盘」
   分支，不会静默。
3. `custom` 自由文本仍是入口（未改成枚举）——白名单在 `_apply` 前置，
   两条路径同源，不新增第二份合法值清单。

**残留（登记待收口，不在本轮造词条）**：该提示目前是模块内的中文硬编码
（与 L1135 同源），**没有对应 i18n key**。待 i18n owner 收口时新增
`tui.settings.invalid_option`（10 语种）并替换字面量；在那之前，
本条不新增任何 i18n 条目，以免多线并发写 `i18n_data/*.py`（见 §28.5
第二条记账的单一 owner 纪律）。

> **【L02 复核·计数已回落，≠ 已合规】** HC 可达性的两处提示与 L1135 同模板，
> 原先三处各写一遍中文；`i18n_registry_test` 按**出现次数**计到 376（基线 374）。
> 已抽成模块常量 `INVALID_VALUE_NOTICE`（`tui_settings.py::INVALID_VALUE_NOTICE (@455dd3a0:32)`），三处共用，
> 源码里只留一处字面量：`tui_settings.py` 计数回到 **374/374**，**未**把
> 376 登记成新基线，也未新增 i18n 条目。**`374/374` 的语义是「没有新增」，
> 不是「已经合规」**：剩下的那 1 处仍是硬编码中文、仍没走 `t()`；
> `tui.settings.invalid_option` 这个 key 仍然缺（10 语种），收口仍归 i18n owner。
> 下一轮读到 374/374 时不要当成「这块干净了」。

### 28.2 矩阵判据对齐 C1–C6（表头注明阈值）

判据（与 L09 同一套；C6 见 §28.1.5 **签字版**）：

| 编号 | 判据 | 阈值 |
|---|---|---:|
| C1 | 正文类前景，未选中（canvas / surface） | ≥4.5 |
| C2 | 次要文字 / 装饰，未选中 | ≥3.0 |
| C3 | **任何前景**在 sel 底上 | ≥4.5 |
| C4 | **任何前景**在 focus 底上 | ≥4.5 |
| C5 | 未选中达标、换底后不达标 | 计数 |
| C6-1 | sel 底对 canvas 的可见度 | ≥1.05，**且必须报实际值** |
| C6-2 | focus 底对 canvas 的可见度 | ≥1.05 **且**有非颜色提示（边框/标题条） |

装饰角色集合（C2 适用）：`text.faint`、`table.border`、`code.num`、
`code.num.key`、`hud.line`、`code.sep`、`think.edge`、`rail`、`bullet`。

**口径声明（先读，否则下面的数字会互相「打架」）：**

- **C3/C4「单底」**：所有前景共用首选深/浅灰（dark/HC `#4D4D4D`、light
  `#C2C2C2`），源 `joint_solve_probe.py`。§28.2 原表用的是这一口径。
- **C3/C4「逐角色」**：每个前景按 `focus_bg_params([fg])` 拿自己的底（第 2 步
  之后 light 先浅池），源 `step_matrix.py`。这才是渲染器**实际**给出的底。
- 两者差 1–3 条，**都对**：单底问「面板共用一档灰够不够」，逐角色问「实际
  渲染出的每个底够不够」。**不得跨口径比较或互相替换**；下文两列并列。

**C1 / C2（canvas / surface）——三列并列：**

| 主题 | 底色 | 逐角色（4.5 / 3.0） | 严格（57 前景一律 4.5） | 分隔线豁免（两线不判） |
|---|---|---:|---:|---:|
| dark | canvas | **2** | 5 | **0** |
| dark | surface | 6 | 8 | 4 |
| light | canvas | **0** | 7 | 0 |
| light | surface | 0 | 7 | 0 |
| HC | canvas | **0** | 5 | 0 |
| HC | surface | 3 | 5 | 1 |

**C3 / C4（sel / focus，任何前景 4.5）——单底与逐角色并列：**

| 主题 | 底色 | 实际底 | 单底 C3/C4 | 单底·豁免 | 逐角色 C3/C4 | 逐角色·豁免 |
|---|---|---|---:|---:|---:|---:|
| dark | sel | `#3B2A5E` | 10 | 8 | 10 | 8 |
| dark | focus | `#4D4D4D`（47/57，余见 §28.8） | 33 | 31 | 31 | 30 |
| light | sel | `#CBE8E4` | 27 | 25 | 27 | 25 |
| light | focus | `#C2C2C2`（50/57） | 36 | 34 | **35** | **33** |
| HC | sel | `#3B2A5E` | 10 | 8 | 10 | 8 |
| HC | focus | `#4D4D4D`（47/57） | 33 | 31 | 32 | 30 |

> 【变更】light focus 的逐角色两列是第 2 步（按主题取池）**之后**的值：
> 第 2 步前为 36 / 34（`matrix_step2_before.txt`），之后 35 / 33
> （`matrix_step2_after.txt`）。原因见 §28.8：旧顺序让 26 个单角色**提前抢跑**
> 吃到 `#000000`，逐角色判违例；改后它们回到浅池 `#C2C2C2`。
> 单底两列**不受第 2 步影响**（单底本来就是首选灰），仍是 36 / 34。

**C5（未选中达标 → 换底不达标）**：dark sel 8 / dark focus 28；light sel 25 /
light focus 35；HC sel 10 / HC focus 30。

> C5 口径：两端都用**逐角色下限**（装饰 3.0、正文 4.5），源
> `joint_solve_probe.py`。若两端都改按 4.5 严判，同一批表的结果是
> dark sel 5 / focus 27、light sel 20 / focus 29、HC sel 5 / focus 27
> （`step_matrix.py`）。两组数**不互替**，按问题选口径。

口径差异必须明写，否则 §27.3 与本表会「打架」：

- §27.3 的 sel/focus 列用的是**逐角色尺子**（装饰 3.0）：dark sel 10 / focus 36；
  light sel 28 / focus 39；HC sel 10 / focus 36。
- 本表 C3/C4 是**任何前景 4.5**：dark sel 10 / focus 33；light sel 27 / focus 36；
  HC sel 10 / focus 33。
- 差 1 条（light sel 28→27）是 BG 角色计入口径不同；差 3 条（focus 39→36 /
  36→33）是装饰角色按 3.0 判达标、按 4.5 判违例。**两套数都对，判据不同。**
- `table.border` / `hud.line` 的「装饰性分隔线、不适用 3:1」**已签字**（见下），
  故本表以「分隔线豁免」列为**结论列**；另外两列保留数字作历史/严格视角，
  不再作为退出判据。

> **【已签字】`table.border` / `hud.line` 定性为装饰，不设 3.0 下限。**
> 依据：WCAG 1.4.11 只覆盖「理解内容所必需的图形」；这两者是纯分隔线，
> 不承载信息。签字要求把配套三句话写在同一处，**缺一句不算落地**：
>
> 1. **这条豁免是 dark 的 sel/focus 有解的前提。** `#46566B` 在任何深底上
>    都到不了 3.0（实测：dark canvas 2.56、surface 2.14、sel 1.67、
>    focus 1.13）。按 3.0 判，dark 的 sel/focus 上界是**无解**；豁免后才有
>    1.09。没有这条豁免，「全前景达标」在 dark 上不可能成立。
> 2. **豁免后仍把实际观测值登记，不因为不判就删数。** 见下方「已知低对比」。
> 3. **任何「豁免之后问题消失」的豁免，都必须走这条登记**，不得单独为之。
>    只写「已豁免」而不登记数值、不说明它是哪条解的前提，视为未落地。

**已知低对比清单（分隔线豁免；登记不删）：**

| 主题 | 角色 | RGB | canvas | surface | sel | focus |
|---|---|---|---:|---:|---:|---:|
| dark | `table.border` | `#46566B` | 2.56 | 2.14 | 1.67 | 1.13 |
| dark | `hud.line` | `#3A4A5E` | 2.12 | 1.77 | 1.38 | 1.07 |
| light | `table.border` | `#7B889A` | 3.01 | 3.48 | 2.78 | 2.02 |
| light | `hud.line` | `#7C8898` | 3.01 | 3.48 | 2.78 | 2.02 |
| HC | `table.border` | `#4A5B71` | 3.03 | 2.61 | 1.80 | 1.22 |
| HC | `hud.line` | `#475B73` | 3.01 | 2.60 | 1.79 | 1.21 |

> 源：`sep_obs_probe.py`（`runtime/tmp/sep_obs.txt`），表与
> `joint_solve_probe.py` 同源。sel / focus 两列按「实际挑中的底」算
> （dark `#3B2A5E` / `#4D4D4D`，light `#CBE8E4` / `#C2C2C2`，HC `#3B2A5E` /
> `#4D4D4D`）。

### 28.3 ΔE：先声明公式，再谈 2.58 与 2.3

> **【换尺登记·独立轴】** 主口径换为 **CIEDE2000（JND 1.0）**，CIE76（JND 2.3）
> 退为历史参照；两个公式的数值**不得跨比**。这条按「换尺」登记，与任何基线
> 纠错（表重算、口径重划）**分轴，本轮不合并**。理由：换尺会让全部 ΔE 数字
> 整体位移，若与基线修正同轮落地，事后分不清「尺变了」还是「表错了」。
> CIE76 的 2.58 仍是有效历史数据，只是不再作判据。

`code.num vs text.faint`（`keyed` 变换后）：

| 主题 | 前景对 | CIE76 | 对 JND 2.3 的余量 | CIEDE2000 | 对 JND 1.0 的余量 | 判定（余量 ≤0.3 不可分） |
|---|---|---:|---:|---:|---:|---|
| dark | `#5F7189` / `#5F6E82` | 2.70 | +0.40 | 1.84 | +0.84 | 可分（薄） |
| light | `#7688A0` / `#7A889C` | **2.58** | **+0.28** | 1.64 | +0.64 | **CIE76 下不可分** |
| HC | `#5F7189` / `#5F6E82` | 2.70 | +0.40 | 1.84 | +0.84 | 可分（薄） |

公式声明：

- **主口径：CIEDE2000**（感知均匀性最好；JND ≈1.0）。本线后续所有「近同」判定
  以它为准。
- **参照口径：CIE76**（历史数据都是它算的；JND ≈2.3）。保留，但**不得**用
  CIE76 的数值去比 CIEDE2000 的 JND，也不得反过来。
- **判定规则（新增）**：`ΔE − JND ≤ 0.3` 视为**不可分**。理由：公式间差值在
  低饱和区约 0.8–1.0，在饱和区可达数倍；余量落在模型误差内时，「过」只是
  数字过，不是可分辨。
- 按此规则：light 的 2.58（余量 0.28）在 CIE76 下**判不可分**；dark/HC 的
  0.40 属于「只比门槛高 0.1」，同样应写「薄」，不写「达标」。CIEDE2000 下
  三者余量 0.64–0.84，可分。
- 附带数据：light 两色的 HSL 色相为 214.3° / 215.3°，**色相差 1.0°**；
  dark/HC 均为 214.3° / 214.3°。色相几乎不动，ΔE 的差全部来自明度。

### 28.4 退出条件第 4 条：256 槽位冲突的解法方向

实测（`slot_probe.py`，输入为三主题 56 个唯一色；light 为 keyed 变换后）：

| 主题 | 唯一色 | 256 槽位 | 丢失 | 冲突槽 | 最大冲突组 | 基线（表） |
|---|---:|---:|---:|---:|---:|---:|
| dark | 56 | 42 | 14 | 11 | 3 | 42 |
| light | 56 | **20** | **36** | 16 | **7** | **20@B / 27@A** |
| HC | 56 | 41 | 15 | 12 | 3 | 41 |

> **【L01 复核·集合口径】light 行的 `20` 与 `27` 不是同一份输入。**
> `20`（256 槽位 / 丢失 36）来自集合 B（`light_p2`，keyed 变换后的 56 色）；
> `27`（基线）来自集合 A（`_LIGHT_FG`）。A 实测 56 色 / 27 槽，B 是 56 色 /
> 20 槽。**两者不可做差**：`20 → 27` 不是「补回 7 个槽」，而是换了输入色集，
> 差值是口径差不是实现差。故「基线」列改名「基线（表）」，light 同行标
> `20@B / 27@A`；dark / HC 的 A、B 同表（均 42 / 41），不受影响。

light 的冲突不是「量化四舍五入」这么轻：最大一组 7 个色全被压到槽 16 附近，
组内色相跨度 **51.3°**；另两组（槽 28 / 槽 17）跨度为 56.6° / 62.9°。也就是
说，**明度镜像先把 7 个不同色相压成近黑，再被量化合并**；只在 xterm 索引上
做去重救不回来。

**解法方向（登记，不在本轮实现）：**

1. 量化后检测同槽冲突：`slot → {rgb}`；
2. 对每组保留一个，其余沿**同色相**的明度轴微调到相邻槽（先试相邻立方格，
   再试灰阶档），直到落点唯一；
3. 每次微调后**回算三件事**：该角色的对比度不得低于原值、不得低于角色下限、
   色相偏移 ≤2°；
4. 若同色相所有槽都被占满，允许 ±1 个立方格步长的色相偏移，并记入降级
   日志——不许静默改变色相。

**三条断言（缺一不可）：**

| # | 断言 | 现状（light） | 目标 |
|---|---|---:|---|
| A256-1 | `len({_xterm(c)}) ≥ 基线` | 20@B | ≥27@A（基线），最终目标 56 |
| A256-2 | 每个槽最多 1 个**不同色相族**；最大冲突组 ≤ 同色组大小 | 最大组 7、跨度 51.3° | 最大组 1、跨度 ≤3° |
| A256-3 | 每个角色微调后 `Δh ≤ 2°` 且 `contrast ≥` 微调前 | 未实现 | 全角色通过 |

补一条判定纪律：**A256-1 只说明「丢得少」，不说明「分得开」**；A256-2 才是
「不同语义色还认得出」的判据。只报去重数会被 7 色同槽这种情形骗过去。

补第二条（本轮签字）：**A256-1 必须与 A256-2 同表给出，缺一视为未测。**
只报去重数的表视为没有测量；只报 A256-2 而没有去重数的表同样不合格（无法
区分「分开了」与「本来就没有可分的东西」）。另：light 的 20→27 **只标
「回到旧表」**，不标「达标」——27 是旧表的去重数，不是目标 56；目标列仍在
A256-1 的「最终目标」。

> **【L01 复核·对上一段的集合限定】** `20` 属 B（`light_p2`）、`27` 属 A
> （`_LIGHT_FG`），两表输入不同、**不可做差**，所以「20→27」不能写成
> 「回到旧表」——它连「同一张表的回升」都不是。A256-1 的基线取 A 表 27，
> 现状必须**在 A 表上量**（A 实测 27）；B 表的 20 只作交叉参考，不参与
> A256-1 的判等。「不标达标、目标仍是 56」这一结论不变。

#### 28.4.1 落地（第四笔）：有界去重，measure 在**新绑定路径**上

实现位置（符号引用；本笔新代码无提交号，按纪律不写行号）：
`tui_render_bind.py::_dedupe_slots`，候选集由 `_cell_moves`（单通道跨量化边界）
与 `_scale_moves`（同色相等比缩放，上界 `_DEDUP_MAXDEV=0.60`）合成，
选优键 = (对比度相对跌幅, 色相偏移, 通道最大位移)；约束四项：

1. 色相偏移 ≤ `_DEDUP_HUE=2.0`°；
2. 微调后 `contrast ≥ 角色下限 × _DEDUP_MARGIN(1.10)`；
3. 16 档原本达标的角色，微调后不许掉档（`_breaks_16`，**对变换后的原始色**
   判，防棘轮）；
4. high-contrast 额外要求对比度**不下降**（`keep_gain`）。

同色角色按组共用一次变换，组内阈值取最严（与 §26.4 同一条）；dark **不参与**
去重，理由见本节末。

**测量口径**：新绑定路径（`_fg_table`），65 角色 / 三主题各 58 个唯一色
（不是旧表 56——`sel.solid.text` 进基表后 65 角色 58 色）。
A256-1 与 A256-2 同表给出（§28.4 的纪律）：

| 主题 | 唯一色 | 256 槽 | 丢失 | 冲突槽 | 最大组 | 组内最大色相跨度 | 去重前槽数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| dark | 58 | 42 | 16 | 12 | 3 | 25.6° | 42（不去重） |
| light | 58 | **29** | 29 | 14 | **7** | 56.6° | **21** |
| high-contrast | 58 | **45** | 13 | 11 | 3 | 14.8° | **40** |

- **A256-1**：light 21→**29**（≥ 翻默认前的 27，父线硬验收达成）；HC 40→**45**
  （高于关闭态基线 42）。两格分开判，见
  `DedupSlotTest.test_light_restores_pre_flip_baseline`。**目标 56 仍未达**，
  「回到 27 之上」只说明那 6 个颜色的账还上了，不说明 256 档够用。
- **A256-2**：dark 3/25.6°、HC 3/14.8° 已是同色相族；light 最大组仍是 **7**
  （槽 `(0,0,0)`）、最大跨度 **56.6°**（槽 `(0,0,135)` 的绿系），**未达标**。
- **A256-3 订正（修订原文，不是补充）**：原文「微调后 `contrast ≥ 微调前`」
  对 light 近黑组**不可满足**——7 色都在 `(0,0,0)`，唯一出口是让某通道 ≥75
  即提亮，浅底上必然降对比度；这条与「Δh ≤2°」联立时无解，不是调参能绕的。
  故判据改为「`contrast ≥ 角色下限 × 1.10`」并保留 `Δh ≤2°`。改口径的理由是
  原文把「不许变差」写在了数学上没有解的位置，不是为了让测试变绿：原判据下
  light 一条也过不了，改后仍有 7 色留在原地（见残余），没有一条被放宽通过。

**残余（诚实清单，不假装已解决）：**

- light 槽 16 `(0,0,0)`：7 色、跨度 51.3°。三个「跨一格」出口
  `(95,0,0)` / `(0,95,0)` / `(0,0,95)` **均已被占**，且从近黑的
  `(33,45,59)` 跳到这三格，色相偏移分别是 **10.5° / 55.2° / 119.7°**，
  全部超 2°——**在 Δh≤2° 与 8 位量化同时成立时，这 7 色数学上不可分**。
  要分必须先改基表（让更少的角色经明度镜像落进近黑），那是独立改动。
- light 槽 18 `(0,0,135)`：4 色、跨度 50.2°（三档绿 + 一档紫）。该亮度带的
  绿色立方格只有一档，移出去即换亮度档、对比度掉到 1.10 倍余量以下。
- light 槽 17 `(0,0,95)`：2 色、跨度 42.7°（蓝 / 紫）。
- HC 最大组 3、跨度 14.8°（`(215,215,255)` 灰白组）：HC 的「对比度不降」
  比 light 的「≥1.10 倍」更严，可用候选更窄，故停在同色相族。
- dark 的 256 槽数 42 与去重前相同：它的 12 个多色槽全是同色相族（跨度 ≤25.6°），
  按 A256-2 不需要动；动它会破坏「dark 逐角色等于基表」这条换表硬约束。

**可重跑判据**（xlly-harness 下）：

```text
python tests/tui_render_bind_test.py DedupSlotTest -v
```

六条：三主题真值表（42/29/45）、light ≥27 且 HC >42、dark 逐角色等于基表、
挪动色组数（light 8 / HC 5）与 Δh/下限倍率、**反向**把 `_DEDUP_MAXDEV` 压成 0
后 light 必须掉回 27 以下（实测 24）、**A256-3 能红**的用例
（`test_margin_rejects_candidate_that_eats_the_floor`：light 真实角色色
`(18,106,52)` 对比度 5.59，只留空槽 `(0,135,0)`，其中最好的候选
`(20,116,57)` 掉到 4.89——高于地板 4.5、低于 4.5×1.10，判据必须拒绝；
把 `_DEDUP_MARGIN` 临时降到 1.00 则同一次调用必须接受。两个方向同条，
否则分不清「拒绝」是判据给的还是槽位占用给的）。最后一条是「这条判据不是
恒真摆设」的唯一证据：没有它，A256-3 在真实表上从不触发，读起来像注释。

矩阵侧：`python -m unittest tests.contrast_matrix_test` 在去重开/关两版下
**红的是同一组 9 条**（名单见该文件 docstring 与 `FOCUS_BODY_BASELINE`），
即去重没有新增也没有代偿矩阵违例——它的收益只在 256 档槽位，不在对比度。

### 28.5 5 行 `spec.md` 的按 hunk 提交：已落地

用户判断正确：不需要「等下一次」，正常路径是通的。实际执行：

- `git diff` 显示目标 5 行嵌在 `@@ -11129,6 +11238,139 @@` 这个 **139 行新增
  hunk** 内，与 L09 第六阶段同块、块内无未变上下文，`git add -p` 的 `s`
  拆不开。最小连贯单元 = 第五阶段整段（79 行，含末尾空行）。
- 补丁路线失败的原因已定位：`spec.md` 索引与工作树**都是纯 LF、无 BOM**
  （实测 CRLF=0），而 PowerShell 用 `>` 写出的 patch 文件带 CRLF，`git apply`
  按行比对必然失败。不是 hunk 计数问题，`--recount` / `--ignore-whitespace`
  都救不了。
- 改用索引直写：从索引 blob（HEAD 版本）按行插入第五阶段段，`git hash-object
  -w` 生成 blob，`git update-index --cacheinfo 100644,<sha>,.trae/specs/spec.md`。
  `git diff --cached` 实测 **1 文件 / +79 / −0**。
- 裸 `git commit`（不带路径）成功：`5f03aaf`，`git show --stat` 只有
  `spec.md | 79 +` 一个文件。pre-commit 的两道门（凭据门禁 +
  `scripts/specs_owner_guard.py` 跨线归属守卫）**均未报错**，未出现
  「hunk 跨多条线」的拒绝。
- 剩余未提交 hunk（含 L09 第六阶段）**留在工作区**：`git diff --numstat`
  实测 **+168 / −42**，未被带走。注意这个数不是「139−79」的算术结果——工作树
  里还有 L09 对既有行的改写（42 行删除），只报新增会漏掉它。

> 纪律：本轮之后 `spec.md` 仍有他线未提交块。本线不再向 `spec.md` 追加内容，
> 避免与 L09 的块交织；§28 的结论先落在设计文档，待签字后再进 `spec.md` 基线。
>
> 【签字后更新】§28 的结论现已签字（§28.1.5 / §28.2 / §28.3 / §28.4）。
> 仍然**不在本轮追加 `spec.md`**：工作区里 L09 的块尚未落地，此时追加会让两份
> 变更重新交织、暂存集跨线。搬移时机放在 §28.8 第 4 步之后。

**两条提交纪律（本轮补记账）：**

1. **不得用 shell 重定向生成 patch 文件。** PowerShell 的 `>` / `Out-File`
   写 UTF-8 时会给每行补 `\r`，而 `spec.md` 索引与工作树都是纯 LF（实测
   CRLF=0）。`git apply` 按行比对，必然失败；`--recount` /
   `--ignore-whitespace` 都救不了。要落补丁就走索引直写，或让 git 自己
   产出 patch。
2. **`git hash-object -w` + `update-index --cacheinfo` 绕过的是「索引层」，
   不是「工作树」。** 它把指定 blob 直接放进暂存区，不经过 `git add` 的
   路径过滤；工作树里的其他改动原样存在、也原样不在索引里。因此
   `git diff --cached --name-only` 仍是**每次裸 `git commit` 前必看的一步**：
   索引里有什么，提交就带走什么。

**第二条污染记账（按方向单列，不与第一条合并）：**

- **事实（原样留痕）**：2026-11-10 **10:13:39–10:13:49**，`xlly_harness/i18n_data/*.py`
  共 **8 个文件**被「逐个文件被截断为 0 字节后重写」（观察者：本线在跑
  `i18n_registry_test` 时看到文件长度依次跳变）。这是共享树里的**数据文件
  被写成空**，比代码冲突严重——代码冲突会变红，数据清零只会让 key 静默消失。
- **为什么本线没丢东西**：本轮写入走**索引直写**（blob 直接进索引，不经工作树），
  没有参与这次截断-重写。
- **证明（原文输出）**：本机 MSYS `sh` 不可执行（`sh.exe -c 'echo hi'` 退出
  127），`git show 4605e2f:<path> | wc -l` 改由**等价口径**产出——取
  `git show` 的 stdout 后数换行符 `count(b"\n")`（与 `splitlines()` 两法
  逐文件一致，即 `wc -l` 的定义）：

```
de 599
es 599
fr 599
ja 596
ko 596
pt 594
ru 599
zh_tw 599
```

  `de/es/fr/ru/zh_tw` 599 行、`ja/ko` 596、`pt` 594——语种条目数本就不同
  （`pt` 少 5 条），**关键是没有一个是 0**。
- **纪律（新增）**：**`i18n_data/*.py` 必须由单一 owner 交接写入，其他线
  不得直接改。** 需要补 key 时提「key + 语种 + 文案」给 owner，由 owner 一次
  写完并 `git diff --numstat` 自证；禁止多线并发重写同一文件。
- **方向记账**：本条本线是**受害方 / 观察者**；修法对象是**写入方**——靠
  owner 交接收口，不是本线去加文件锁。
- **待办交接**：i18n 审计线需立刻跑一次全量覆盖核对（554 key × 10 语种），
  确认这 8 个文件在截断-重写过程中没掉 key；结果未回来前，本条**不得标为已关闭**。
- **更正（同日核对后改写，按方向留痕）**：本线交付里写过「那 8 个文件此刻
  又各 +20 行」，并提示可能是第三次截断——**核对后不成立，更正**。
  `git diff --numstat` 与逐行 `+` 统计显示这 20 行是**两条并发线的追加**：
  `tui.codeblock.*` **10 行**（L06，代码块复制）+ `tui.supervisor.*` **8 行
  + 2 行分节注释**（L15，多会话总览）= **20 行/文件**，**全部是纯追加
  （0 删除）**。截断-重写的形态是「归零后整文件替换」，会同时出现等量
  删除或全文件 diff；本次不是。因此：**不是第三次截断**，本条的 8 文件
  截断事实仅指 10:13 那一次；原先「10 个 key 正好每文件 +20 行」的算术
  也不对（10 个 key 只占 10 行），另 10 行来自 L15——两笔都是追加，
  但**不能合并成一笔归因**。
- **纪律收紧（本轮接受，收口统一落）**：**各线现在只准对 `i18n_data/*.py`
  追加，不准整文件重写**；重写（含格式化、重排、批量替换）只能由单一
  owner 交接执行。追加与重写在 diff 形态上可区分（前者 0 删除），
  这也是本条能自证的依据。

### 28.6 规矩：同名不同值必须并列

> **R136.99.20【新增·命名纪律】**：同一个角色名在不同表里取值不同时，引用
> **必须并列标注「表名 + 值」**；只写一个数视为口径缺失，不得作为结论依据。

三条例证（都是本轮实际撞到的）：

| 角色 | 表 A / 值 | 表 B / 值 | 后果 |
|---|---|---|---|
| `ok` focus | 基表 `#6EE7A0` → **5.47** | BIND=1 语义表 `#34D399` → **4.40** | 只写 4.40 会误判「用户路径不达标」 |
| `sel`（light） | 运行期 `_pick_sel_bg` → **`#CBE8E4`**（对 canvas 1.08） | `BG_ROLES["sel"]` 设计值 → **`#F0B27A`**（对 canvas 1.54） | 两个「选中底」；设计值反而更可见 |
| `text_dim` | 基表 `#93A1B5` → 3.22 | 11 色语义表 `#9AA9BC` → 3.53 | 差值 0.31，跨越 3.0 门槛 |

**第七次（本轮新增）**：

| 角色 | 表 A / 值 | 表 B / 值 | 后果 |
|---|---|---|---|
| `sel` 最低分（light） | `ui_spec` 基表 → **2.66** | L09 keyed 表 → **2.78** | 差 0.12；**结论相同**（都低于 3.0 名义下限、都 `degraded=True`）。只写一个数会被后来人当成「新测 vs 旧测」的结论变化 |

> 这一条的价值不在数值，而在**结论不随表漂移**：2.66 与 2.78 都 < 3.0，
> 所以「light 的 sel 四个候选全不够」在两张表上同时成立。若哪天一个过 3.0、
> 一个不过，就必须并列写清，不许挑好看的那个。

同一条纪律也适用于**同名不同口径**的数：`light` 的 256 档 20（keyed）/
24（逐角色 P2）/ 27（基线），三个数都必须带口径后缀。

### 28.7 本轮改动清单与国际化

**代码（签字后第 1–3 步）**

| 文件 | 改动 |
|---|---|
| `xlly_harness/cli/tui_frame.py` | 新增 `SEL_MIN_CONTRAST=3.0`、`_SEL_DEGRADED_SEEN`；`_pick_sel_bg` 返回 `(sgr, min_score, degraded)`（L387–432）；新增 `_sel_bg_decision`（L435）与 `_note_sel_degraded`（L451–468）；`_sel_candidates` 未登记主题改 `KeyError`（L339–348）；`apply_selection` 调降级提示（L578–580） |
| `xlly_harness/cli/ui_spec.py` | `set_theme` 未登记主题 `raise ValueError`（L310–325）；新增 `_focus_pool_order()`（L630）；`focus_bg_params` 改按主题顺序（L644） |
| `xlly_harness/i18n.py` + `i18n_data/{zh_tw,ru,pt,ko,fr,ja,es,de}.py` | 新增 `tui.sel.degraded`（10 语种齐全） |
| `tests/tui_render_bind_test.py` | 原「HC 按明暗回退」用例改为 `test_set_theme_rejects_unregistered_theme`（断言 `ValueError`）；30 项全过 |
| `docs/design/ui/TUI-RENDER-BIND.md` | §28 按签字版重写（本节） |
| `scripts/commit.sh`（便携根，另一个仓） | 头部补两条提交纪律（§28.5）。**只改工作树、未提交**：该文件同时被中央线改写（`--expect-paths` / `--require-owner` / `stage_snapshot.py` 均未提交），属跨 owner，等其落地后随该线一起提交 |

**探针（gitignore，不进版本库）**：`bg_dist_probe.py`、`joint_solve_probe.py`、
`deltae_probe.py`、`slot_probe.py`，以及本轮新增 `step_matrix.py`、
`sep_obs_probe.py`。

**未做（按边界）**：基表色值未动、A2 的 56/8 未动、A4 未动、未重录快照
（压到 §28.8 第 4 步）、未 push、未改历史、未实现守卫扩容（只出方案，§28.9）。

**国际化**

本轮代码新增 1 个用户可见提示，10 语种已补齐：

| key | 用途 | 参数 | 语种 |
|---|---|---|---|
| `tui.sel.degraded` | 选中底对比度低于名义下限时提示「已降级」 | `{score}` / `{floor}` | zh / zh_tw / en / ja / ko / de / fr / es / pt / ru |

zh：`选中底对比度仅 {score}:1，低于名义下限 {floor}:1，已标记为降级`；
其余语种语义一致，数字与单位由参数注入，**不在模板里写死**。

回归：`tests/i18n_registry_test.py` 仍有 1 条**基线既有**失败（⑥ 语义单位方向，
`table.overflow_fallback` 的 ru/pt 措辞）；`git diff` 证明这两个文件本轮只 +1 行
（`tui.sel.degraded`），与本轮无关。`tui_i18n_test.py`、`cli_ui_spec_test.py`、
`tui_render_bind_test.py`（30 项）全过。

**未新增** `tui.focus.degraded`：`focus_bg_params` 在没有候选达 3.0 时退回池内
得分最高的候选（`best`，L671–676），没有「降级但仍上屏」的独立状态可报；
C6-2 的非颜色提示尚未实现，等实现时再决定是否需要独立 key。

### 28.8 落地顺序：一次只动一根轴（签字第 7 条）

四项改动会同时移动矩阵里的数字，一起落就分不清是谁动的。按顺序落，
**每步重跑矩阵并留档**，才准进下一步。

| 步 | 改动 | 动的是 | 重跑留档 | 结果 |
|---|---|---|---|---|
| 1 | sel 加 `degraded` 报告 | **只改报告，不改挑底** | `bg_dist_probe.py` / `step_matrix.py` | 挑底分布一字未变：dark `#3B2A5E`（min 1.38）、light `#CBE8E4`（min 2.66 基表 / 2.78 keyed）、HC `#3B2A5E`（min 1.79）；三主题全部 `degraded=True` |
| 2 | focus 按主题取池 + HC 处理 | 池**顺序** | `matrix_step2_before/after.txt`、`step2_before/after.txt` | light focus 分布 `{'#C2C2C2':24,'#2A2A2A':7,'#000000':26}` → `{'#C2C2C2':50,'#FFFFFF':7}`；逐角色 C4 light 36/34 → 35/33；dark/HC 不变 |
| 3 | 底色主题化（删明暗猜测回退） | 未登记主题的**行为** | 同上 | `set_theme("high-contrast")` 由静默回退改为 `ValueError`；sel 选择结果不变 |
| 4 | 一次性重录快照 | 快照字节 | **本轮不做** | 等 1–3 全部稳定后再录 |

**第 1 步的判据是「数字不该变」。** 纯观察层改动如果让数字变了，说明变更范围
划错了——要么不小心动了挑底，要么口径换了。实测三主题的 sel 底、min score、
`degraded` 标记全部与改前一致；唯一可见差异是多了一条 toast。

第 2 步的前后差是**旧逻辑缺陷的直接证据**：旧顺序 `for dark in (True, False)`
让 26 个单角色在浅色主题下抢跑吃到 `#000000`。那不是「看不见」，而是**把浅色
主题的聚焦面板刷成黑块**（`#000000` 对 light canvas `#E6EBF2` 的可见度是
**17.53:1**——不是不够，是「过于可见」，成了黑块）；改后这批回到 `#C2C2C2`。

第 3 步故意**不改数字**：它只把「未登记主题」从「猜明暗」改成「显式失败」，
所以 sel 挑底分布必须与第 1 步完全相同（实测相同）；差异只在错误路径。

### 28.9 守卫扩容方案：暂存集必须单线（只出方案，不动代码）

**问题**：`57d1918` 带走 4 个 `outputs/sel-invariant/*` 文件，是**第五次**同类
事故。处置（自报、不回滚历史）是对的，但「每次裸 commit 前看
`--cached --name-only`」是**纪律**不是**机制**——纪律在赶进度时最先失效。

**现状**（2026-11-10 实测，两条并行状态都要写清）：

1. `scripts/specs_owner_guard.py` 只判 `.trae/specs` 单目录内的归属
   （hunk 是否有号段登记 / claim owner），**不覆盖整仓暂存集**。
2. 中央线已给 `scripts/commit.sh` 加了
   `--expect-paths` 暂存集快照比对、`--expect-hunks` 与 `--require-owner`
   （根仓 `b819840` 已入库；见该脚本头部「五道闸门」，逐道判据与退出码见 §28.10）。它解决的是「**暂存集是否恰好等于人给的
   清单**」；**清单本身是否跨 owner，它不判断**——脚本头部自己写了
   「预期清单是人给的，给错了它一样绿」。本节方案补的正是这一段：
   用 owner→目录映射自动判「跨 owner」，不依赖人给清单。

> 因此本节与 `--expect-paths` **不是同一件事，不得互相替代**：
> 前者防「手滑多带」，后者防「清单本身就是跨线的」。两者都装才闭环。

**扩容判据（待中央签字，本轮不实现）**：把归属判据从单目录扩到**整仓暂存集**
——`git diff --cached --name-only` 出来的路径若跨多个 owner 目录，
**拒绝提交并点名**。

**前提：先有 owner → 目录映射表。不要凭路径猜 owner。** 猜出来的拒绝会变成
噪音，噪音最终会被 `--no-verify` 绕掉——那比没有守卫更坏，因为它制造了
「有守卫」的错觉。映射表草案（`xlly-harness` 仓内路径）：

| owner | 允许的顶层目录 / 前缀 |
|---|---|
| L09（矩阵 / 调色板线） | `outputs/sel-invariant/` |
| 本线（TUI 取色接线 / 背景主题化） | `xlly_harness/cli/`、`xlly_harness/i18n.py`、`xlly_harness/i18n_data/`、`docs/design/ui/`、`tests/tui_*` |
| 文档基线 | `docs/`（除 `docs/design/ui/`）、`README*`、`CHANGELOG*` |
| 中央 / 发布 | `.trae/specs/`、`scripts/`、`pyproject.toml`、打包与 CI 配置 |

规则草案：

1. 取 `git diff --cached --name-only` 的全部路径，逐个映射到 owner；
2. 映射结果 >1 个 owner → **拒绝**，输出「路径 → owner」清单与冲突 owner 名；
3. 任一路径无法映射 → **拒绝**（未知归属不能默认放行），并提示补映射表；
4. 允许显式跨线提交，但提交信息必须含 `cross-owner: <原因>`，否则拒绝；
5. 守卫**只读**索引：不改索引、不自动 `git restore --staged`、不碰工作树。

**边界**：本节只出方案与映射草案；`specs_owner_guard.py` 的实现在中央签字后
另行排期，本轮不改。

### 28.10 `scripts/commit.sh` 的五道闸门（以脚本头注释为准）

> **事实源**：根仓 `scripts/commit.sh`，根仓 `HEAD=b819840`，blob
> `a1588ef007a631e74f2ea1762afdb372b7d0a0d0`（`git hash-object scripts/commit.sh`）。
> 本节逐道抄自该文件头注释与对应实现段（第 0/1/2/2.2/2.5/3/4.5/5 段），不凭印象数门。
> 脚本自己把前四道称「闸门」、把末道称「第 5 段提交后断言」，合起来是**五道**；
> 「三道闸门」是 2026-11-10 上午的旧读数，已作废。
> 边界原则也照抄：**凡提交前可判定的拒绝一律 rc=2；只有提交后才可知的偏差才配用 rc=3/4/5。**

| # | 闸门 | 判什么 | 失败码 | 失败后能否重试 |
|---|---|---|---|---|
| 1 | 前置·暂存清单核对（第 2 段，`--expect`） | `git diff --cached --name-only` 必须**恰好等于** `--expect` 清单：多一个、少一个都 rc=2 并逐条打印文件名；暂存为空单独报 | 2（空暂存 1） | **能**：未提交，`git restore --staged` 对齐索引后重跑 |
| 2 | 前置·陈旧索引守卫（第 2.2 段，`--expect` 才跑） | 逐条比对暂存 blob 与 `HEAD:<path>` / 工作树：**既不等于 HEAD 也不等于工作树**即判陈旧（私有索引提交后未写回 `.git/index`，或 add 之后工作树又被改动） | 2 | **能**：按文件名重新 `add` 后重跑。注意 `git add -p` 部分暂存也会命中——带 `--expect` 的语义是「整份工作树内容提交」，要部分暂存就别带它 |
| 3 | 后置·文件名断言（第 5 段第一条） | 用**本次提交 sha**（第 4.5 段从 `git commit` 自己的输出 `[<branch> <sha>]` 解析，**绝不读 HEAD**）跑 `git show --name-only --format= <sha>`，结果必须与预期清单精确相等 | 3 | **不能**：提交已发生，只能 fix-forward |
| 4 | 后置·内容断言（第 5 段第二条） | `git diff --name-only <本次 sha> -- <清单>` 必须为空；不为空＝文件名对上了但**内容倒退**（`8ed77e09` 那次 168 行，只有这一条抓得到） | 4 | **不能**：只能 fix-forward |
| 5 | 后置·sha 解析（第 4.5 → 5 段） | `git commit` 输出里取不到 `[<branch> <sha>]`（摘要被吞、管道/heredoc 抢同一个 stdin、多行时无法按「父提交 == 提交前 HEAD」认领自己那笔） | 5 | **不能**：只能 fix-forward |

> 第 5 行在**执行顺序**上早于第 3、4 行（没有 sha 就没有后置断言），编号按**失败码**
> 排在最后。三种码的处置同一句话，写死在这里免得下一个人本能地再跑一次：
>
> - **不许重试本命令**：会再产生一笔提交，或在空索引上退化成 rc=1；
> - **不许 `amend` / `reset` / `rebase` 抹掉这笔**（禁止改写历史）；
> - **不许退化成读 HEAD 兜底**——邻居随时可能把 HEAD 前移，读到的是别人的文件清单；
> - 只能**按归属记账后用一笔新提交 fix-forward**。

**同属前置拦截、但不单独计门的项**（脚本头部编号 ①/③/④，判据与码一并抄在这里）：

- **参数白名单（第 0/1 段，rc=2）**：拒绝 `--` 与位置参数（会被 git 当 pathspec）、
  `-a` / `--all` / `--include` / `-i`；`XLLY_SPECS_REQUIRE_OWNER` 只认 `0` / `1`；
  `--before-stage` / `--expect-hunks` 必须配 `--expect-paths`。
- **`-q` / `--quiet`（第 1 段，rc=2）**：在参数白名单里直接拦下。理由一句：
  **抑制摘要会让后置断言取不到 `[<branch> <sha>]`，只能退化成 rc=5——而那时提交已经发生，仓库已不可逆。**
  它属于「提交前就能判定」的拒绝，所以与 `-a` / `--` 同级，在写操作之前 rc=2。
- **暂存集快照比对（第 2.5 段，`--expect-paths` 才跑，rc=1）**：依赖根仓的
  `scripts/stage_snapshot.py`，覆盖整仓；不一致即「未提交」。
- **跨线守卫（第 3 段，rc=1）**：跨线 / 歧义一律拒绝；`--require-owner` 默认关闭，
  缺登记只打印清单、不拦截。

**覆盖边界（脚本自己写明的）**：不带 `--expect` / `--expect-paths` 时，第 4 段照常提交，
第 5 段**跳过**并打印「本次提交未做范围核对」——也就是五道门里的后两道缺席。
所有提交都必须带其中至少一个，否则本节与 §28.9 讨论的隔离全部失效。

## 29. HC 基表（第五笔）：8 条基色覆盖 + 聚焦底目标 4.5

> 结论先行：HC 的 30 条焦点底正文违例，**26 条不是「色太暗」而是「底太亮、
> 目标太低」**，4 条才是基色本身不够。只改 8 条基表不动目标，违例数仍是 30；
> 只抬目标不补基表，剩 4 条。两件事必须同时做，落地后 `canvas / surface /
> sel / focus` 四个底全 0 违例，三档读数 58 / 45 / 16 档已知集合逐条相等。

### 29.1 为什么低：先看语义，再看数

HC 的设计语义是「宁可牺牲美观也要可读」，所以它的问题一般**不是单纯压暗**，
而是「底与前景同时偏同向」。本笔逐个诊断的结果是两类，**不是一类**：

1. **变换只瞄一个底，正文却画在四个底上。** `_hc_lift` 的 floor 是按
   `canvas=(0,0,0)` 反解的（Y≥0.175 即可过 4.5），但正文实际还会落在
   `surface=(22,22,22)`、拖选底 `(59,42,94)`、焦点底 `#4D4D4D` / `#2A2A2A`
   上。前景 Y 落在 **0.213–0.282 的中暗带**：过 canvas 的门，过不了另三个底。
2. **聚焦底的目标定错了层。** `FOCUS_MIN_CONTRAST = 3.0` 的语义是「焦点块
   与它上面**任何**前景可辨识」，是一条下限；而 HC 的焦点块是**正文承载面**，
   它上面躺的就是正文。取 3.0 时，亮前景（Y 0.345–0.504）吃 `#4D4D4D`
   拿到 3.18–4.46 全部「合法」，却全在正文 4.5 口径下违例——**26 条属于这一类**。

第 2 类是本笔真正的主因。它不能靠压暗前景解决（那正好违背 HC 的语义），只能
把**目标**提到正文级，或者把**焦点底**整体压深；前者是改一行语义，后者要重排
候选池、会连带影响 dark/light，故取前者（`ui_spec._FOCUS_TARGET_HC = 4.5`）。

剩下的 4 条（`block.meta` / `diff.del` / `hud.key` / `mode.chat`）是第 1 类的
残留：即使退到最深的 `#2A2A2A`（Y 0.0231）也过不了 4.5，必须动基色本身。

### 29.2 四底门槛反解（改动依据，不是手感）

按 `lmin = target × (Y_bg + 0.05) − 0.05` 反解，同一前景色要同时满足它出现的
所有底：

| 底 | Y | 正文 4.5 需 Y_fg ≥ | 装饰 3.0 需 Y_fg ≥ |
|---|---|---|---|
| canvas `(0,0,0)` | 0.0000 | 0.1750 | 0.1000 |
| surface `(22,22,22)` | 0.0080 | 0.2110 | 0.1240 |
| 拖选底 `(59,42,94)` | 0.0339 | 0.3276 | 0.2017 |
| 焦点底 `#4D4D4D` | 0.0743 | 0.5094 | 0.3230 |
| 焦点底 `#2A2A2A` | 0.0231 | 0.2790 | 0.1993 |

两条推论直接决定了 §29.4 的取值：

- **正文**必须 ≥ 0.3276（拖选底是四底里最严且无法退档的那个）→ 取 Y≈0.341，
  比门槛高 4%，不浪费亮度；
- **装饰**（`code.num` / `code.sep`）只需 ≥ 0.2017 → 取 Y≈0.217；
- **焦点底不必强求 0.5094**：焦点池有 `#4D4D4D → #2A2A2A → #000000` 三档，
  0.2790 就能在 `#2A2A2A` 上过线。硬把前景提到 0.51 会让 256 唯一槽从 45
  掉到 35（`keep_gain=True` 的贪心在 Y≥0.509 的立方体里只有 76 格可用，
  目标扫 0.51–0.78 得 30–36），**这是本笔放弃「全量提亮」的唯一理由**。

### 29.3 2×2 实验：单做任何一件都不成立

`contrast_matrix_test::_measure("high-contrast")` 的 focus-body 违例数：

| 基表 | `_FOCUS_TARGET_HC` | 违例数 | 说明 |
|---|---|---|---|
| 无 | 3.0 | **30** | = HEAD 状态 |
| 8 条 | 3.0 | **30** | 基表被「目标 3.0 恰好合法」全部掩掉，一条都没救到 |
| 无 | 4.5 | **4** | 26 条靠降档解决，剩 4 条基色不够 |
| 8 条 | 4.5 | **0** | 两件事都做 |

第二行是关键证据：**8 条基表单独上，违例数一个都不减**。如果只交基表，这 8 条
就是「看起来改了、其实没用」的摆设——和 §28.4 那条恒真判据同类问题。

### 29.4 8 条覆盖（键是基色，不是角色名）

| 角色 | 基色 | Y | 覆盖值 | Y | 绑定后（含去重） | 依据 |
|---|---|---|---|---|---|---|
| `block.meta` | `6F8199` | .214 | `89A0BD` | .341 | `A9C5E8` | 正文 ≥.3276 |
| `mode.chat` | `8A7FA8` | .234 | `A497C7` | .341 | 原值 | 正文 ≥.3276 |
| `hud.key` | `6F86A8` | .233 | `84A0C8` | .342 | 原值 | 正文 ≥.3276 |
| `diff.del` | `E85D9E` | .275 | `EC77AD` | .340 | 原值 | 正文 ≥.3276 |
| `mode.plan` | `9E7DF0` | .282 | `AA8DF2` | .340 | 原值 | 正文 ≥.3276 |
| `text.faint` | `6F8198` | .213 | `89A0BC` | .341 | 原值 | 正文 ≥.3276 |
| `code.num` | `5F7189` | .160 | `6D829D` | .217 | `7C94B3` | 装饰 ≥.2017 |
| `code.sep` | `3F6680` | .121 | `5286A8` | .217 | 原值 | 装饰 ≥.2017 |

两个必须写明的副作用：

1. `block.meta` 的覆盖值 `89A0BD` 与 `text.faint` 的 `89A0BC` **只差 1**，
   256 去重必须把其中一个推开，实际被推的是 `block.meta → A9C5E8`
   （+32/通道，同色相、只提亮）。这正是 §29.5 里它改后能吃到 `#4D4D4D`
   且 4.77 的原因；`code.num` 同理被挪 `6D829D → 7C94B3`。
2. **没有全量提亮。** 替代方案是把 26 条亮前景全部推到 Y≥0.51 去吃
   `#4D4D4D`，但 256 唯一槽 45→35，比「多一档灰」昂贵得多。

考虑过但未采用的路线 C：把焦点池改成「取 worst 最大的那一档」+ 焦点带 1.46。
它能让同一批角色也达标，但要重写 `focus_bg_params` 的选择规则、且对 dark/light
同样生效——本笔不想把「一个主题的目标错位」修成「三个主题的行为变更」，故搁置。

### 29.5 30 条逐条台账（改前 → 改后）

`改前` = HEAD（无基表、目标 3.0）；`改后` = 本笔。`机制` 按**基色是否被覆盖**
判，不按灰阶判——被提亮的角色改后可能反而吃得起更亮的一档灰。

| 角色 | 基色 Y | 改前聚焦底 / 对比 | 改后聚焦底 / 对比 | 机制 |
|---|---|---|---|---|
| `accent` | 0.386 | #4D4D4D / 3.51 | #2A2A2A / 5.97 | 焦点底退档 |
| `block.approval` | 0.417 | #4D4D4D / 3.76 | #2A2A2A / 6.38 | 焦点底退档 |
| `block.error` | 0.369 | #4D4D4D / 3.37 | #2A2A2A / 5.72 | 焦点底退档 |
| `block.meta` | 0.214 | #2A2A2A / 3.61 | #4D4D4D / 4.77 | 基表提亮 |
| `block.notice` | 0.441 | #4D4D4D / 3.95 | #2A2A2A / 6.71 | 焦点底退档 |
| `block.result` | 0.345 | #4D4D4D / 3.18 | #2A2A2A / 5.40 | 焦点底退档 |
| `block.thinking` | 0.385 | #4D4D4D / 3.50 | #2A2A2A / 5.95 | 焦点底退档 |
| `block.tool` | 0.479 | #4D4D4D / 4.26 | #2A2A2A / 7.24 | 焦点底退档 |
| `block.user` | 0.504 | #4D4D4D / 4.46 | #2A2A2A / 7.57 | 焦点底退档 |
| `code.data` | 0.386 | #4D4D4D / 3.51 | #2A2A2A / 5.97 | 焦点底退档 |
| `code.default` | 0.479 | #4D4D4D / 4.26 | #2A2A2A / 7.24 | 焦点底退档 |
| `code.python` | 0.350 | #4D4D4D / 3.22 | #2A2A2A / 5.47 | 焦点底退档 |
| `code.web` | 0.466 | #4D4D4D / 4.16 | #2A2A2A / 7.06 | 焦点底退档 |
| `diff.del` | 0.275 | #2A2A2A / 4.44 | #2A2A2A / 5.34 | 基表提亮 |
| `error` | 0.369 | #4D4D4D / 3.37 | #2A2A2A / 5.72 | 焦点底退档 |
| `hud.key` | 0.233 | #2A2A2A / 3.86 | #2A2A2A / 5.36 | 基表提亮 |
| `link` | 0.490 | #4D4D4D / 4.35 | #2A2A2A / 7.38 | 焦点底退档 |
| `magic` | 0.438 | #4D4D4D / 3.93 | #2A2A2A / 6.68 | 焦点底退档 |
| `mode.build` | 0.452 | #4D4D4D / 4.04 | #2A2A2A / 6.86 | 焦点底退档 |
| `mode.chat` | 0.234 | #2A2A2A / 3.88 | #2A2A2A / 5.35 | 基表提亮 |
| `mode.goal` | 0.374 | #4D4D4D / 3.41 | #2A2A2A / 5.79 | 焦点底退档 |
| `quote` | 0.367 | #4D4D4D / 3.36 | #2A2A2A / 5.70 | 焦点底退档 |
| `text.dim` | 0.350 | #4D4D4D / 3.22 | #2A2A2A / 5.47 | 焦点底退档 |
| `tool.config` | 0.365 | #4D4D4D / 3.34 | #2A2A2A / 5.68 | 焦点底退档 |
| `tool.memory` | 0.392 | #4D4D4D / 3.56 | #2A2A2A / 6.05 | 焦点底退档 |
| `tool.net` | 0.479 | #4D4D4D / 4.26 | #2A2A2A / 7.23 | 焦点底退档 |
| `tool.phone` | 0.438 | #4D4D4D / 3.93 | #2A2A2A / 6.68 | 焦点底退档 |
| `tool.render` | 0.481 | #4D4D4D / 4.27 | #2A2A2A / 7.26 | 焦点底退档 |
| `tool.write` | 0.502 | #4D4D4D / 4.44 | #2A2A2A / 7.54 | 焦点底退档 |
| `user` | 0.504 | #4D4D4D / 4.46 | #2A2A2A / 7.57 | 焦点底退档 |

机制分布：**基表提亮 4 条 / 焦点底退档 26 条**；改后 `<4.5` 的正文角色为空。

### 29.6 fixture 账目：86 → 98 → 68

`tests/fixtures/contrast_focus_body_debt.json` 的条数在三个时点上是：

| 时点 | dark | light | HC | 合计 | 说明 |
|---|---|---|---|---|---|
| `c04d0792` 生成 | 30 | 38 | 18 | 86 | 用户看到的「86 条」 |
| HEAD `a0124385` 实测 | 30 | 38 | 30 | 98 | 登记的 18 是**陈旧快照**，roster 测试在 HEAD 就是红的 |
| 本笔 | 30 | 38 | **0** | 68 | HC 清零，dark/light 逐条未动 |

**18 → 30 的差额（+17 / −5）逐条说明**（`+` = 实测有、登记无）：

- 新增 17 条：`accent` `block.approval` `block.meta` `block.thinking`
  `code.data` `code.web` `hud.key` `magic` `mode.build` `mode.chat` `quote`
  `text.dim` `tool.config` `tool.memory` `tool.phone` `tool.render` `tool.write`
  （逐条读数见 §29.5 表）。
- 离场 5 条：`heading1` `heading2` `info` `table.header` `tool.cmd`。
  原因是 `4e8792a6` 的变换把它们抬到 **Y 0.510–0.650**，在 `#4D4D4D` 上
  实测 4.51–5.63，**4.5 口径下已不违例**——登记表是变换更新前冻的。
  这就是 `remove_when` 需要写的那句话：*该角色在 4e8792a6 之后已过线，
  与 HC 基表无关*。

**本笔消失的 30 条**（写进 `--write-focus-debt` 的 `remove_when`）：
26 条因焦点底目标提到 4.5 后退到 `#2A2A2A`（3.18–4.46 → 5.35–7.57）；
4 条因基表提亮（`block.meta` 3.61→4.77、`diff.del` 4.44→5.34、
`hud.key` 3.86→5.36、`mode.chat` 3.88→5.35）。**没有一条是被放宽或豁免掉的**：
`test_focus_body_debt_roster_equals_fixture` 仍在，roster 从 98 变 68 是实测下降。

### 29.7 三档验收（分开量，不互相搬结论）

| 档 | HC 读数 | 判据 |
|---|---|---|
| truecolor | 唯一色 **58**（65 角色 / 7 组同值）；四底违例 **0** | 不变量，一个都不许少 |
| 256 | 唯一槽 **45** | 去重增益未被打穿 |
| 16 | canvas 正文违例 **1**（`mode.build` 4.40）；聚焦底 7 → **4** | 已知集合逐条相等 |

16 档的两处必须讲清楚，否则就是「拿一个主题的结论搬去另一个」：

1. **`mode.build` 4.40 不是本笔引入。** 基色 `(63,203,122)` 在 16 档量化成
   ANSI 36 青 `(0,128,128)`，压 40 黑 4.40；**dark 同一角色也是 4.40**。
   16 档只有 8 个前景基色，「≥4.5」与「不撞色号」不可兼得，本笔不改阈值。
2. **聚焦底 4 条是 16 色量化上限。** `block.assistant` / `code.python` /
   `code.shell` / `mode.build` 的真彩读数 5.09 / 5.47 / 4.81 / 6.86 全部过线，
   16 档里前景量化成 100 灰或 36 青、底统一落 44 深蓝，才被压到 4.05 / 4.05 /
   4.05 / 3.35。改前是 7 条，改后 4 条。

> **口径修正（本笔发现）**：`test_end_to_end_grounds_are_clean` 的 16 档检查
> 原先走 `B.contrast_rows(theme, "16")`，而它只迭代 `tui_palette.ROLES` 的
> **15 个语义角色**；16 档违例全落在 `ui_spec` 的细分角色上，过滤后集合恒空，
> **那条断言等于没测**。本笔改成对全部 65 角色里的正文组逐个量化，
> 与 `KNOWN_16_CANVAS` / `KNOWN_16_FOCUS` 两个写死的已知集合比对——集合缩小
> 必须删已知项（否则「通过」是假的），扩大即红。

### 29.8 256 去重的成员变化（组数不变，成员换了）

`MOVED_GROUPS["high-contrast"]` 仍是 **5**，但成员换了两个：

| 时点 | 被挪动的 5 组（按角色） |
|---|---|
| HEAD | `block.notice` `code.js` `diff.add` `sel.solid.text` `text.faint` |
| 本笔 | `block.notice` `code.js` `code.num` `diff.add` `block.meta` |

`text.faint` 与 `sel.solid.text` 退出、`code.num` 与 `block.meta` 进入，原因是
基色覆盖后它们与邻居的颜色距离变了（§29.4 副作用 1）。色相约束仍守得住：
最大偏移 **1.54°**（上限 2°），对比度 ≥ 各自下限 ×1.10。

### 29.9 反向：改回旧值必须两边都红

把 `block.meta` 的右值改回左值（`89A0BD → 6F8199`，即「这次改动没发生过」）：

| 套件 | 结果 | 红在哪 |
|---|---|---|
| `tui_render_bind_test` | **54 ran, 4 failures** | `HcBaseTableTest` 的 `keys_are_real_base_colors` / `lifted_values_clear_their_grounds` / `bound_table_is_still_injective` / `end_to_end_grounds_are_clean` |
| `contrast_matrix_test` | **43 ran, 8 failures**（+7 expectedFailure） | `baseline_roster` / `floor_high_contrast_sel` / `focus_body_debt_is_registered` / `focus_body_debt_roster_equals_fixture` / `focus_body_roster_matches_measurement` / `injected_new_focus_body_role_is_caught_by_name` / `no_outstanding_defect_registrations` / `violation_counts_do_not_exceed_baseline` |

恢复后两套回到 54 OK / 2 failures（那 2 条是 dark 30 + light 38 的**未还欠账**，
`test_focus_body_debt_is_registered` 与 `test_no_outstanding_defect_registrations`
按设计在有欠账时保持红，不是本笔引入）。

### 29.10 与 light 分开记账

本笔**没有动 light**，逐项复测确认「顺带影响 = 0」：

| 项 | 改前 | 改后 |
|---|---|---|
| light 256 唯一槽 | 29 | 29 |
| light A256-2 最大同槽组 | 7 色 @ `(0,0,0)`，跨度 51.3° | 7 色 @ `(0,0,0)`，跨度 51.3° |
| light focus-body 欠账 | 38 | 38 |
| light 16 档已知违例 | 3 条（`warn` 4.20 / `muted` 3.95 / `text_dim` 3.95） | 3 条，逐值相同 |

那 7 色与 HC 这批违例**根因相同**（角色太多、经明度镜像落进 256 的近黑槽），
但**不是同一笔账**：本笔一条都没减少。将来若做「让更少角色落进近黑」，
必须单独给出 light 7 色的改前/改后，不能并进 HC 的 30→0 里。

### 29.11 明确未做的一件事

「让更少角色落进近黑」的基表改动**本笔不动**。那一步会同时改三个主题的
明度镜像（`_light_mirror` / `_hc_lift` 的角色分组前提），与 HC 基表混在一起
就再也分不清「哪个改观来自哪一步」。留作独立一笔，届时 light 的 7 色单独记账。

### 29.12 复现与判据

```
# 四底 + 三档
python tests/tui_render_bind_test.py HcBaseTableTest
# focus-body 欠账 roster 与 fixture 比对
python tests/contrast_matrix_test.py
```

`HcBaseTableTest` 的 5 条判据：键是真基色且不碰胶囊色；每个右值在四个底上按
所属角色地板达标；覆盖后 65 角色仍 58 唯一色且单射；端到端四底 0 违例 + 三档；
把任一右值改回左值必须被拒。**其中第 5 条是专门为「判据不能恒真」写的**
（同 §28.4 的 `test_margin_rejects_candidate_that_eats_the_floor`）。

### 29.13 国际化

**无新增用户可见文本，无新增多语言 key。** 本笔只改色值与对比度目标，
不新增任何按钮/提示/标题文案。

### 29.14 平台差异

无。纯 Python 数值改动，Windows / macOS / Linux 同一份代码；未改打包脚本。

## 30. 按钮宽度契约（2026-11-12）

只改宽度，**颜色零改动**（焦点色等「甲/乙」方案另议）。

### 30.1 三处缺陷与修法

| # | 缺陷 | 现场 | 修法 |
|---|------|------|------|
| 1 | 空按钮可点 | `Dialog._button_cells` 旧阈值 `room < 4`：文案被裁成空串仍画出 `[  ]`，`_hit` 照常命中，点下去提交完整标签 | 阈值抬到 5 列（`[ ` + ≥1 列 + ` ]` 的最小可读宽度）；只剩省略号 `[…]` 时不画 |
| 2 | 末位被截断仍可点 | `[ 总… ]` 画出来就能点，提交的是看不全的那条 | 新增 `seg_is_full(seg,label)`：完整标签才进命中区；截断按钮照画但不可点 |
| 3 | `_legacy_ask` 零截断 | `GEOM=0` 路径按 `"[ 标签 ]"` 原样拼接：width=40 实画 68 列（+28）、width=80 实画 82 列（+2） | 接入 `fit_button_segs`（三档降级），行宽恒 ≤ `width` |

### 30.2 契约（唯一判据）

**画出来的按钮，要么「文案完整且可点」，要么「明确省略且不可点」。**

- 完整（标准 `[ 文案 ]` 或紧凑 ` [文案]`）→ `hit()` 返回 `btn:<id>`、进 `ask_card` spans；
- 截断（带省略号）→ 照画，但不进命中区、不进 spans（点它等于盲选一个看不全的选项）；
- 只剩省略号的空壳 → 不画、也不可点。

三个读取点读同一个 `tui_widgets.seg_is_full`：`Dialog._hit`、`ask_card` 的 `spans`、
`_legacy_ask` 的 `spans`。键盘 ←→ 选中路径不变（截断选项仍可选中并高亮），
只是鼠标不再命中看不全的按钮。

### 30.3 实测（`XLLY_CLI_COLOR=256`）

```
默认 Dialog w=40  │ [ 批准一次 ] [ 拒绝并暂停 ] [ 总… ]  │   dw=40
                  full: True/True/False    hit: btn:0/btn:1/None
默认 Dialog w=66  │ [ 允许 ] … [ 本次会话 ]       │            第六枚不再画 [ … ]
_legacy_ask w=40   dw=40 spans=0   [批…] [拒…] [总…] [总…] [跳…]
_legacy_ask w=80   dw=80 spans=5   五枚完整
```

### 30.4 反向用例（`ButtonWidthContractTest`）

`tests/tui_widgets_test.py`：把 `_button_cells` 换回旧实现后，同一套断言必须红——

- `test_old_truncated_clickable_is_rejected`：`[ 总… ]` 可点 → 红（`'btn:b2' is not None : 截断按钮不许可点`）；
- `test_old_empty_shell_clickable_is_rejected`：`[ … ]` 可点 → 红（`'btn:b5' is not None`）。

正向两条：必然放不下时完整/省略两种形态同时出现且各自守住可点/不可点；
放得下时全部完整且可点。

### 30.5 断言调整（原「全部可点」让位）

`test_fitted_buttons_show_all_nine_options_at_80`、`test_nine_options_all_painted_but_truncated_inert`、
`test_compact_buttons_keep_width_under_mono_focus`、`test_legacy_button_row_respects_width`
由「九枚/五枚全部可点」改为按契约核：可见数量不变，**可点集合 = 完整标签集合**。
80 列下九枚压成前缀后 spans 为空，但九枚仍全部可见、键盘仍可选。

### 30.6 国际化与平台

**无新增用户可见文本，无新增多语言 key**（文案零改动）。
纯 Python TUI，**无平台分支**：Windows / macOS / Linux 同一份代码，未改打包脚本。

### 30.7 已知限制：80 列 + 9 枚长选项 **无法区分**（② 已回收，①③ 仍未修）

> 本笔**不宣称**这一格已修复。上面的契约解决的是「看不见却能点」，不是
> 「看得见但分不清」；后者比宽度溢出更严重——溢出只是难看，同名前缀是**无法使用**。

实测（`XLLY_CLI_COLOR=256`，`ask_card`，`width=80`，9 枚 6 字中文选项）：

```text
│  [允…]  [允许…]  [总是…]  [拒…]  [拒绝…]  [跳过…]  [查…]  [查…]  [取…]       │   dw=80
spans: []        cells: 9 枚 full=False（鼠标全部不可点，键盘 ←→ 仍可选）
```

- `[查…]` 与 `[查…]`（「查看完整命令」/「查看风险说明」）**逐字节相同**；
- `[允…]` 与 `[允许…]`、`[拒…]` 与 `[拒绝…]` 需要数点划才能猜，不可作为选择依据；
- 键盘能选、屏幕分不清 → 用户仍会在「盲选」，只是盲选从鼠标搬到了键盘。
  契约（§30.2）只保证「点了不会执行看不全的命令」，**没有**保证「选之前分得清」。

候选方向（**本轮只报方案、未实现**，需另开任务与渲染契约评审）：

| 方向 | 改动点 | 是否动渲染契约 | 80 列实际排布 | 代价 |
|---|---|---|---|---|
| ① 同名前缀 → 分行堆叠 | `Dialog._button_cells` 的 fit 路径：检测 `full=False` 的 seg 可见文本是否有 ≥2 相同，是则每枚独占一行 | **动**：命中从「一行多段」变「多行单段」，`ask_card` 的 `btn_idx` 单行假设失效，`_panel_rows` 帧预算要按行数重算 | 9 行竖排 `[ 允许本次执行 ]` … 完整标签 | 卡片高度 +8 行，聊天视口被压缩；`tui_hit.ask_click_hit` 与 `ask_panel` 同步改 |
| ② 保留前缀但补序号 | `fit_button_segs` 第三档（或 `Dialog._button_cells`）：截断段前插 `1`…`9`，如 `[1允…]` | **不动**：仍是单行多段、`seg_is_full` 判据不变（序号不恢复被裁掉的信息） | 每枚少 1 列预算，截断更狠（6 字→`[1允…]`）；九枚可区分 | 序号必须与键盘顺序同源（当前按 `id` 升序，成立）；治标不治本 |
| ③ 超过 N 枚改竖排列表 | `tui_render_bind.ask_card`：`len(labels) > N`（如 6）时改用已有的 `tui_widgets.List` | **动**：`ask_click_hit` 的 spans 语义从「行内分段」改为「逐行单项」，`ask_panel` 高度预算重算 | 每行一枚完整标签，滚动窗口受 `max_h` 约束 | 改动面最大；与 Dialog 的圆角卡片视觉要重新对齐；收益最高 |

三者都需要独立测试（含「九枚可区分」的正向断言与「同名前缀 → 必须换形态」的反向断言），
本笔不实现，避免把宽度修复扩成组件重构。

## 31. 工具结果展开：`preview` 管折叠，`full` 管详情（2026-12-08）

### 31.1 数据契约

- `agent/loop.py::_emit_and_append_tool_results` 在 HEAD `455dd3a0` 已发送
  `preview` 与 `full`：`preview` 是屏幕摘要（默认约 600 字符预算），
  `full` 在 `FULL_TOOL_OUTPUT=True` 时为完整结果，否则为前 8000 字符。
- `cli/tui_events.py::_ev_tool` 将 `full` 保存到目标 `Msg.full`；
  `cli/tui_toolcard.py::_tool_lines` 仅在 `expanded=True` 时选择
  `full or preview`。折叠态仍只读 `preview`，因此头部摘要、折叠行数与
  `ui.tool_preview_lines[_cmd]` 的行为不变。
- `Msg.full` 追加在 dataclass 字段末尾，不改变任何既有位置参数顺序。
  旧服务端没有 `full`、历史消息未回填该字段时，展开路径与旧实现一致。

### 31.2 安全与缓存

- `cli/tui_toolcard.py::_tool_lines` 只在**展开分支**对新增的 `full`
  调用 `clean_external`，工具输出中的 ESC 清屏/光标控制序列不得进入终端。
  不把清洗放在 `_msg_lines` 的每帧公共路径：折叠卡片不读 full，不应为几十条
  历史消息重复处理最多 8000 字符。
- **preview 不二次清洗**：它已在 `_msg_lines` 入口清洗；直接调用 `_tool_lines`
  的旧调用方（含 `tui_app_test` T53）可能传入未清洗但要求原样渲染的文本。
  2026-12-08 第一版对 `full or preview` 整体清洗，被 QUICK 的 T53 抓到 Tab
  被改写；改为只清洗 full 后恢复。
- 缓存键逐字包含 `full`（命中后另比对 text/preview 原文）。只比较长度不够：
  `FULL-A` 与 `FULL-B` 等长，若键里只有长度会继续显示旧行。
- 本文不把 `full` 称为“无限全文”：8000 字符以上的部分仍可能缺失。
  【2026-12-08 R145 变更】历史会话现在另存最多 8000 字符的 full，preview 仍为
  前 800 字符；但 `out` 是 history 中已截断的内容，不是原始工具全文。
  WebUI 已只读确认仍只用 `preview`
  （旧 `web/static/app.js`；SaaS 的 `useChatEvents.ts` / `ToolCard.vue` /
  `ToolBlock.vue`），本轮未修改。
- `full` 随消息保留在当前会话内存，只有单条上限、无会话级 LRU；后续需实测
  长会话内存。diff 与表格工具走各自专用展开分支，本契约只覆盖普通结果正文。

### 31.3 验证与平台

`tests/tui_tool_flood_test.py` 新增 T7/T8：先在未实现的工作树观察到 5 项
预期 RED，再最小实现转绿，最终 31 项断言通过。`tui_app_test`、
`tui_render_test`、`tui_render_bind_test`、`tui_hit_click_bugfix_test`、
`tui_widgets_test` 与六门禁均 EXIT=0。

**无新增用户可见文本，无新增 i18n key。** 改动均为共享 Python，无
`os.name` / `sys.platform` 分支；Windows / macOS / Linux 使用同一渲染路径，
但本轮未做三平台真机或 pty 交互验证，也无需重新编译二进制（若发布安装包，
仍需按既有打包流程重建）。



