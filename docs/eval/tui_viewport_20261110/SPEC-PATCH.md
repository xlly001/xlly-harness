# `.trae/specs/` 增量应改清单（R136.103）

> **本补丁只追加、不删除任何历史条目。** 三份文档各自在末尾追加，既有行一字不动；
> 若与并行线冲突，保留双方，冲突处标【待团队评审】。
>
> **取号时间**：2026-11-10 08:39:43 +08:00
> **取号命令**（在 `e:\xlly-portable` 下执行，实际跑的就是这段）：
>
> ```powershell
> $spec = "e:\xlly-portable\.trae\specs\tasks.md"
> $occ = Select-String -Path $spec -Pattern '\bT(\d{3,4})\b' -AllMatches | ForEach-Object { $_.Matches } | ForEach-Object { [int]$_.Groups[1].Value } | Sort-Object -Unique
> "time  : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')"
> "file  : .trae/specs/tasks.md"
> "count : $($occ.Count) unique T ids"
> "range : T$($occ[0]) .. T$($occ[-1])"
> $n = $occ[-1] + 1
> $free = @()
> while ($free.Count -lt 8) { if ($occ -notcontains $n) { $free += $n }; $n++ }
> "next  : " + (($free | ForEach-Object { "T$_" }) -join ", ")
> ```
>
> **实际输出**：
>
> ```
> time  : 2026-11-10 08:39:43 +08:00
> file  : .trae/specs/tasks.md
> count : 595 unique T ids
> range : T100 .. T709
> next  : T710, T711, T712, T713, T714, T715, T716, T717
> ```
>
> 因此本补丁取 **T710–T716**。原稿的 T705–T711 已作废：并行线已占用 T705/T706
> （`tasks.md` 里可见两处 T705/T706，分属「VS15/VS16 裁决」与「tui_smoke_test」
> 两条线），沿用会重号。**粘贴前请用上面的命令复核一次**：若 `range` 的右端已
> 大于 T709，按实际输出顺延，不要照抄本补丁的号。
>
> 本轮授权范围是 `e:\xlly-portable\xlly-harness` 内新增模块/测试/基准/产物，
> 且明确「不碰外层与 gitlink」；`.trae/specs/` 位于外层仓库，且正被并行线修改
> （`git status` 已显示三份文档 M）。按团队「只有指定文档 owner 可落笔」的约定，
> 本轮不直接写入，改为交付可直接粘贴的三段增量。
>
> 落笔位置：三个文件各自的**末尾追加**；R 编号取 spec 现有最大值 `R136.102`
> 之后（本补丁为 `R136.103`），T 编号取 `T709` 之后（本补丁为 `T710–T716`）。

---

## 一、`spec.md` 追加

```markdown
### R136.103 视口惰性排版模块（2026-11-10 并入）

> 只做模块 + 基准，**未接线**。主渲染入口、`tui_perf.py`、`tui_table_v2.py`、
> `tui_dirty.py`、`footer.py` 一行未改；可见输出口径未做任何让步。

#### 需求

- R136.103.1 新增 `xlly_harness/cli/tui_viewport.py`：给定「逻辑条目序列 + 视口
  top/height」的惰性排版视图 `LazyViewport`，只对 `top..top+height` 命中的条目调用
  `measure(item, width)`，其余不排版。
- R136.103.2 行高与行内容按稳定键缓存（显式 `key(item)`；缺省可哈希按内容、
  不可哈希按 `id` 且持有条目引用防复用），同内容重复条目共用一份排版。
- R136.103.3 前缀锚点（默认每 64 条）使邻近跳转不必从 0 起算；`extend_forward` /
  `extend_backward` 支持按需向前/向后扩展（可作后台预排版入口）。
- R136.103.4 **不变量（本模块存在的唯一理由，写进模块 docstring 第一段）**：
  **一帧的字节只由「视口覆盖的显示行内容 + 宽度」决定，与逻辑行总数无关**。
  `visible(top,h).lines == full[top:top+h]`；
  `visible_bottom(h).lines == full[max(0,total-h):]`；切片恒等，不含省略号/折叠提示/
  估算行高。任何以「少显示内容」换性能的改动都直接违约。
- R136.103.5 前置口径用例：`test_blockwise_equals_whole_body` 必须先证明「逐条
  `measure` 拼接 == 整段 `render_text`」；口径不一致时，加速数字不可采信。
- R136.103.6 越界按 Python 切片语义返回空列表，不做隐式回夹；滚到底用
  `visible_bottom`，判断越界用 `total_lines()`（O(N)）。
- R136.103.7 宽度或 `revision` 变化 → 行缓存与锚点整体失效；条目只允许尾部追加/
  截断（追加保留锚点），中途插入/替换须 `reset()` 或 bump `revision`。
- R136.103.8 新增 `tests/tui_viewport_test.py`（23 用例）与
  `scripts/tui_viewport_bench.py` + 产物 `docs/eval/tui_viewport_20261110/`。

#### 边界场景 / 异常处理

- 空语料 / 高度 0 或负 / 负 top（视作 0）/ `measure` 返回单个字符串（`TypeError`）/
  `measure_item` 越界（`IndexError`）/ `items` 不支持 `len()`（`TypeError`）；
- 尾部追加：不重排已有缓存，锚点保留；截断：丢弃越界锚点并清总行数；
- 条数变化一律清总行数（追加也会变长），避免用陈旧总数判断越界；
- **中部跳转**（冷索引直接按显示行偏移跳到未测量中段）仍是 O(top)：先测完前面的
  条目才知道偏移量，属语义代价，不是实现缺陷。它是**边缘路径**（滚动主路径是
  首屏 / 相邻滚动 / 贴底），登记 **P2**，不登记 P0；触发条件与改进判据见报告 §7。

#### 三条改进路径的准入判据（本轮只记录、不实现）

判据：**是否只影响「从哪里开始量」，而不影响「量出来的结果」。**

- `height_hint(item) -> int` **允许**：只能用来挑更近的起始锚点，最终仍须用精确
  `measure` 拼帧；**绝不允许让 hint 直接供给行高**（hint 错只是白量一段，结果仍对）。
- 滚动坐标改条目下标 **否决**：把「字节由内容决定」换成「字节由下标决定」，会一路
  传染到所有滚动调用方，违背不变量。
- 后台预热整篇索引 **可做但必须申报**：占多少 CPU、何时触发、宽度变化如何整体失效、
  如何证明不抢渲染线程，缺一项不得落地。

#### 影响模块 / Out of Scope

- 新增 7 个文件：模块（432 行）、测试（366 行）、基准脚本（319 行）、
  `REPORT.md`、`bench.json`、`TABLE.md`、`SPEC-PATCH.md`；
- 不改任何 `tui_msgview` / `tui_frame` / `tui_app` / `tui_perf` / `tui_table_v2` /
  `tui_dirty` / `footer`；不改门禁规则与基线；未登记 `run_quick.py`；
- 无 i18n key 新增（模块只有面向开发者的异常文案，无界面文案）；纯 Python，
  无平台差异（无 `os.name` / `sys.platform`）；
- Out of Scope：接线（改 `view_top` 语义或提供 `height_hint`）、后台预热索引、
  登记 `run_quick.py`。

#### 变更记录

- 2026-11-10：新增视口惰性排版模块与对拍/基准；10000 行首屏 5.27 ms、
  连续滚动 0.50 ms、对拍 18/18 一致；冷索引跳到中部 928.13 ms 如实登记为
  **P2 边缘路径**（非主路径，未用省略号/折叠/估算行高换速度）。
- 2026-11-10：内存口径登记——全量测量后视口缓存 4798.24 KiB > 全量行表
  3033.04 KiB（约多 58%）。**本模块收益只有帧时间，评估一律用帧时间，不用内存算账。**
```

---

## 二、`tasks.md` 追加

```markdown
### R136.103 视口惰性排版模块（2026-11-10 并入；T 号取 2026-11-10 08:39:43 空闲段 T710–T716）

| 编号 | 任务 | 状态 | 说明 |
|---|---|---|---|
| T710 | 新增 `xlly_harness/cli/tui_viewport.py`：`Frame` + `LazyViewport`，条目级惰性排版、内容键缓存、前缀锚点、按需前后扩展 | ✅ Completed | 432 行，纯标准库，无平台特判 |
| T711 | 新增 `tests/tui_viewport_test.py`：10000 行 × 5 位置 × 3 高度的逐帧对拍（`lines` + `owners` + SHA-256） | ✅ Completed | 18 帧 0 不一致；23 用例 0.6 s |
| T712 | 边界用例：空语料 / 零负高度 / 负 top / `measure` 返回字符串 / 重复内容共用缓存 / 追加截断 / 宽度与 `revision` 失效 / 真实 `body_render` 集成 | ✅ Completed | 均绑定断言 |
| T713 | 新增 `scripts/tui_viewport_bench.py` 与产物 `bench.json` / `TABLE.md`：复算现状 + 五档场景 p50/p95 + 内存增量 | ✅ Completed | `--samples 9`，整体 72.33 s |
| T714 | 新增 `docs/eval/tui_viewport_20261110/REPORT.md`：结论表、不变量、中部跳转 P2 与三条改进判据、翻车记录、门禁记录、复现命令 | ✅ Completed | 含两次假绿/假红的完整记录 |
| T715 | 接线：用视口替换 `conversation_bounds` + `conversation_view_map` 的全量排版路径 | ⬜ 未完成（授权外） | 需先裁定 `view_top` 语义或 `height_hint` |
| T716 | 登记 `tests/run_quick.py` | ⬜ 未完成（授权外） | 本轮不得改门禁清单与基线 |
```

---

## 三、`checklist.md` 追加

```markdown
### R136.103 视口惰性排版模块（2026-11-10 并入）

| 验收 | 标准 | 证据 / 反例 |
|---|---|---|
| AC136.103.1 | 10000 行冷视口首次可见 p50 < 200 ms | 实测 5.27 ms（p95 8.42）；`bench.json.speed.cold_first` |
| AC136.103.2 | 连续滚动 100 次 p50 < 30 ms 且零重排 | 实测 0.50 ms（max 1.38），100 次合计新排版 300 行；`speed.scroll100` |
| AC136.103.3 | 可见输出与全量排版切片逐字节相同 | 18 帧（5 位置 × 3 高度 + 尾部窗口）0 不一致；`identity.rows` |
| AC136.103.4 | 热缓存不改变可见口径；越界为空、末尾为尾部窗口 | `test_matrix_warm_viewport` + 越界/`visible_bottom` 用例 |
| AC136.103.5 | 「逐行排版 == 整段排版」运行时成立（口径前置） | `blockwise_exact=True`，sha16 `b2bd31dc3f1b7901` |
| AC136.103.6 | 冷索引中部跳转如实登记为 **P2 边缘路径**（非主路径），触发条件写清；未用省略号/折叠/估算行高换速度 | 报告 §7 路径表与三条触发条件；无任何显示口径变更 |
| AC136.103.7 | 三条改进路径只写判据、不实现：`height_hint` 允许但不得供给行高；条目下标否决；后台预热须申报 CPU/时机 | 报告 §7「准入判据」 |
| AC136.103.8 | 内存结论写明：本模块收益只有帧时间，评估不用内存算账 | 报告 §3 内存段（4798.24 KiB > 3033.04 KiB） |
| AC136.103.9 | 门禁：`compileall` / `code_budget` / `platform_concentration` / `no_new_deps` / `manifest` / `import_all_modules` 退出码 0；`static_scan_guard` 的 5 项红逐条确认非本轮文件，未上调基线 | 本报告 §9 清单与文件归属 |
| AC136.103.10 | 未接线、未登记 `run_quick.py`、未改外层与 gitlink；零 i18n key、无平台差异；本地提交只含 7 个新增路径 | `git show --stat`；`platform_concentration_test` 绿 |
```

---

## 四、落笔后自检

1. `python tests/ai_docs_test.py`（若纳入文档字数/链接检查）；
2. 三份文档末尾确认 R136.103 编号不与既有 `R136.102` 冲突；
3. **用本文件头部的取号命令复核 T 号未被并行线占用**；若已变化，顺延并在此登记；
4. 不删除任何历史条目；本次为纯追加，冲突标【待团队评审】。
