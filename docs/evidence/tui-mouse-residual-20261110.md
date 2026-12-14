# TUI 鼠标拖拽残留：复位调用面与区间口径证据（2026-11-10）

> **性质**：证据文档，只记录事实与结论，不改实现。
> **快照**：`e:\xlly-portable\xlly-harness`，分支 `release/0.44.5`；关键提交 `cdf45c6`（鼠标 release 丢失修复）、`1ea903e`（Esc 接入焦点栈）。
> **行号**：以下行号均为 2026-11-10 工作树快照。代码漂移后用 `git show <sha>:<path>` 复核，不要按"上一轮说的"推理。

## 0. 结论摘要

| # | 结论 | 一句话 |
| ---: | --- | --- |
| 1 | **更正** | 此前"resize 有外部接线"不成立。外部跨文件直接调用 `clear_drag_state` 为 **0 处**。 |
| 2 | **调用面** | 8 个真调用点全在 `tui_mouse.py`；另有 2 条跨文件**间接**复位，都汇到 `_end_drag(abort=True)`。 |
| 3 | **接线点** | 唯一推荐 `tui_render.py::_check_resize`。**遗留项，未实施**。 |
| 4 | **区间口径** | 整数坐标上闭区间/半开等价；真实分歧是「钳位 vs 判无命中」。误改 `contains` 会让每个热区最右一列静默失效。 |
| 5 | **latent** | `sidebar_rail_geometry` 收起态产生反向区间 `[100,108]`，被 `HitMap.add` 静默交换成合法热区；当前被 `_use_side` 守卫挡住，**未触发**。 |

---

## 1. 更正记录：「resize 已接线」不成立

### 1.1 被更正的旧说法

上一轮（2026-11-10 早）的表述是：

> 「resize / 失焦 / 新帧无事件统一调用 `clear_drag_state`」

该说法只有 `tui_mouse.py` 内部证据，**跨文件不成立**，且已在本轮逐文件核实为假。此处留档，防止下一轮继续按"已接线"推理。

### 1.2 复核证据

| 位置 | 行为 | 是否触及拖拽态 |
| --- | --- | --- |
| `tui_render.py:46-73` `_check_resize` | 尺寸变化 → 更新 `_last_size`、作废差分缓存（`sess.invalidate()` / `term._prev = []`）、`self.dirty = True`、`return True` | **否**。方法体内无 `clear_drag_state`，也未调用 `_end_drag` |
| `tui_render.py:300-302` | 事件型 `k == "resize"` → 仅 `self.dirty = True` | **否** |
| 全仓 `grep -n clear_drag_state xlly_harness/**/*.py` | 定义 1 处 + 调用 8 处 + 文档注释 1 处，**全部在 `tui_mouse.py`** | `tui_render.py` / `tui_keys.py` / `tui_loop.py` / `tui_app.py` / `tui_focus.py` 均为 0 处 |

**因此**：resize 目前只能由 `tui_mouse.py:214-222` 的 `_drag_grid_changed` 在**下一条鼠标事件**到来时惰性发现（调用点 123 / 339 / 509）。若 resize 之后没有任何鼠标事件，拖拽态不会因 resize 复位。

### 1.3 `focus_out` 的覆盖边界

- `tui_keys.py:79-82`：`focus_in` / `focus_out` 直接 `return True`，只保证不产生可输入字符。
- 真正的复位在 `tui_keys.py:43-52`：**任意非鼠标事件** → `_end_drag(abort=True)`。
- DEC 1004 的 `focus_out` 只在**终端窗口失去键盘焦点**时上报。用户投诉的场景是「鼠标移出窗口，窗口仍有焦点」——此时既没有 `focus_out`，也没有 `release`。

### 1.4 设计约束（本 bug 的触发前提）

SGR 1006 + DEC 1003 下，终端在指针移出窗口后**不上报 release**，也不保证随后还有任何事件。任何「只等 release 再收尾」的设计注定漏。本次修复的价值不在于"更早收到 release"，而在于提供**与 release 无关**的复位路径。

---

## 2. `clear_drag_state` 的真实调用面

### 2.1 定义

`tui_mouse.py:224-244`。语义：清 `_press`、`st.selection`、`_drag_motion_streak`、`_drag_grid`，置 `_swallow_release = True`，有东西被清时标脏；返回布尔值。`reason` 只用于排障标注，不参与判定。

### 2.2 8 个真调用点（全部在同一文件）

| # | 行 | 所在方法 | 触发条件 | `reason` | 连选区一起清 |
| ---: | ---: | --- | --- | --- | --- |
| 1 | 123 | `_hover_mouse` | 拖拽中检测到终端尺寸变化（`_drag_grid_changed`） | `resize` | 是 |
| 2 | 128 | `_hover_mouse` | 拖拽中连续 ≥ 2 条「无键位」motion（`_DRAG_ABORT_MOTION_STREAK`） | `release-lost-motion` | 是 |
| 3 | 265 | `_end_drag(abort=True)` | 兼容壳：`abort=True` 时委托给公开入口 | `abort` | 是 |
| 4 | 297 | `_mouse_down` | 上一次 `_press` 未收尾就再次按下 | `new-press` | 是 |
| 5 | 335 | `_mouse_drag_to` | 拖动坐标落在网格 `[1,cols+1)×[1,rows+1)` 之外 | `drag-outside-grid` | 是 |
| 6 | 339 | `_mouse_drag_to` | 拖拽途中尺寸变化 | `resize` | 是 |
| 7 | 506 | `_mouse_up` | 松手坐标落在网格之外 | `release-outside-grid` | 是 |
| 8 | 509 | `_mouse_up` | 松手时尺寸已变 | `release-after-resize` | 是 |

补充：`_end_drag(abort=False)`（`tui_mouse.py:266-271`）是**另一条路径**，只清 `_press`、**保留选区**，不经过 `clear_drag_state`。它服务于"正常结束拖拽"的旧语义。

### 2.3 跨文件**直接**调用：0 处

- `tui_render.py`：0
- `tui_keys.py`：0
- `tui_loop.py` / `tui_app.py` / `tui_focus.py` / `tui_dialogs.py` / `tui_footer.py`：0

### 2.4 两条跨文件**间接**复位（两条最终都落到 265 行）

| 路径 | 触发条件 | 局限（为什么不能当作已覆盖） |
| --- | --- | --- |
| `tui_keys.py:43-52` → `_end_drag(abort=True)` → `tui_mouse.py:265` | 收到**任意非鼠标事件**（按键、paste、focus_in/out…） | 指针移出后用户不按键就永不触发；纯挂机场景无效 |
| `tui_render.py:295-297` → `_drag_watchdog()` → `tui_mouse.py:287` → 265 | 距离上一次**有效鼠标事件** ≥ `_DRAG_IDLE_ABORT_S = 3.0` 秒（`tui_mouse.py:65`） | ① 只在**已形成非空选区**时判定（281-282）；按下即移出、还没拖出选区时不生效；② 修复前 `_hover_mouse` 会无条件刷新 `_last_mouse_t`，hover 洪水把 watchdog 喂饱，永不触发 |

「按下即移出、尚未形成选区」这一格，目前只能靠 297（下一次按下）或 123/128（下一条 motion）收敛——这也是 2026-11-10 补 `_DRAG_ABORT_MOTION_STREAK` 的原因。

---

## 3. 唯一推荐接线点（遗留项，未实施）

### 3.1 位置

`tui_render.py:46-73` 的 `_check_resize`，在 `return True` 之前。

### 3.2 为什么是这里

`run()` 每轮循环（`tui_render.py:290`）都会调用 `_check_resize()`，因此：

1. **轮询发现尺寸变化**：本轮回合即可复位；
2. **终端发 `resize` 键**：`tui_render.py:300-302` 只标脏，但下一轮 `_check_resize` 会读到新尺寸，同一钩子仍然覆盖。

一个钩子覆盖两条来路，不需要在 `run()` 里加第二处。

### 3.3 建议形态（伪代码，**未落地**）

```python
self.dirty = True
_clear = getattr(self, "clear_drag_state", None)
if _clear is not None:
    _clear("resize")
return True
```

用 `getattr` 守卫：`RenderMixin` 会被非 `App` 宿主复用（测试替身、基准脚本），不能假定该方法一定存在。

### 3.4 状态：遗留项，未实施

未实施的原因，按事实排列：

1. **授权**：本任务明确「只写文档，不动 `tui_render.py`」。
2. **渲染层有未提交批次**（`git status --short` 快照）：`tui_render_bind.py`、`tui_frame_loop.py` 未跟踪；`tui_frame.py`、`tui_panelview.py`、`tui_table_v2.py`、`tui_widgets.py`、`ui_text.py` 已修改；`tui_layout.body_cols` 已改为经 `split_columns`（`tui_layout.py:161-168`）。
   - 需精确说明：**`tui_render.py` 本身此刻是无未提交修改的**（`git status -- tui_render.py` 无输出）。先前"`tui_render.py` 正在被接线批次改动"应更正为"渲染层正在被该批次改动，`tui_render.py` 是它的落点文件之一，当前自身干净"。
3. **主循环可能搬家**：帧循环正在被抽到 `tui_frame_loop.FrameLoop`（未接入 App；live 入口仍是 `tui_loop` → `tui_render.RenderMixin`，见 `tui_loop.py:65`）。现在落钩子，可能很快要跟着迁一次。

### 3.5 接线后的验收口径

- 既有 `tests/tui_drag_release_lost_test.py` 的 R4（resize 作废）必须继续绿；
- 新增一条「resize 且**没有任何鼠标事件**」的用例（当前 R4 是靠一条 `mouse_drag` 触发的惰性检测，覆盖不到 `_check_resize` 直连路径）。

---

## 4. 闭区间 / 半开区间审计（只读，未改 `tui_hit.py`）

### 4.1 等价性结论

对 1-based 屏幕网格，若 `x1` 是"最后占用的格子"，则 `x0 <= x <= x1` 与 `x0 <= x < x1 + 1` 在**整数坐标上完全等价**。所以「闭区间 vs 半开区间」不是本 bug 的分歧点，只是写法差异。

### 4.2 各几何出口的判定口径对照

| # | 几何出口 | 位置 | 写法 | `x == 末列` | `x == 末列 + 1` |
| ---: | --- | --- | --- | --- | --- |
| 1 | `HitRegion.contains` | `tui_hit.py:41-42` | 闭区间 `x0 <= x <= x1` | 命中 | 不命中 |
| 2 | `grid_contains` | `tui_mouse.py:49-58` | 半开 `[1, cols+1)` | 命中 | 不命中 |
| 3 | `half_open_contains` | `tui_mouse.py:29-46` | 半开 `[x0, x1)`，上界由调用方 +1 提供 | 命中（`grid_contains` 传 `cols+1`） | 不命中 |
| 4 | `conversation_content_span` | `tui_hit.py`（返回 `m+1, m+w`） | 含端点 | 命中 | 不命中 |
| 5 | `_in_conversation_area` | `tui_mouse.py:95-102` | `x0 <= x <= x1 and 1 <= y <= conv_h` | 命中 | 不命中 |
| 6 | `composer_geom` 的 quick/meta spans | `tui_hit.py`（`base + x0 + 1 .. base + x1 + 1`） | 含端点 | 命中 | 不命中 |
| 7 | `footer_workspace_span` / `footer_ctx_span` | `tui_footer_view.py:195-210` | 文档明确「1-based，含端点」 | 命中 | 不命中 |
| 8 | `popup_hit_map` 条目 | `tui_hit.py:534-535` | `left .. left + w - 1` | 命中 | 不命中 |
| 9 | `dialog_click_index` 面板框 | `tui_hit.py:730` | `left+1 <= x <= left+bw-2` | 命中 | 不命中 |
| 10 | `_esc_span`（Esc 芯片） | `tui_text.py:328-331` | 文档明确「1-based 且两端含端点」 | 命中 | 不命中 |
| 11 | `plan_click_hit` / `ask_click_hit` | `tui_hit.py:564` / `586` | 区间含端点 | 命中 | 不命中 |
| 12 | `HitMap.add` | `tui_hit.py:51-56` | `x1 < x0` 时**静默交换**，无上界校验 | — | — |

结论：

- **热区构建链**（第 4 / 6 / 7 / 8 / 9 / 10 / 11 行）全部按「含端点」产出列区间；
- **热区判定谓词**只有一个：`HitRegion.contains`（第 1 行，闭区间）；
- 半开函数只有第 2 / 3 行，**只用于判断坐标是否落在终端网格内**，不参与任何热区构建。

两套口径在**用途上已经隔离**，没有「同一坐标在两处得到不同命中结果」的现网路径。

### 4.3 真实分歧：钳位 vs 判无命中

- 旧 `_mouse_up` 先调 `_clamp_to_conversation`（`tui_mouse.py:201-212`，把 `x` 钳到 `[m+1, m+w]`、`y` 钳到 `[1, conv_h]`）再收尾 → 越界松手被补成一次**用户没做的**拖选/复制，选区钉在最后一行/最后一列。这正是 `tests/tui_drag_release_lost_test.py` 的 R3。
- 现版本在钳位**之前**先判 `grid_contains`（`tui_mouse.py:504-510`）：网格之外没有任何格子 → 清态、不复制、不选中、吞掉迟到 release。

### 4.4 若把 `HitRegion.contains` 改成 `x < x1` 的后果

前提：只改判定、不把每个 `x1` 同步后移一格。

- **每个热区最右一列静默失效**：不抛异常、不打日志、测试若没有逐列断言也不会红。
- 具体表现（对应 4.2 表）：
  - footer 工作区按钮的**最后一个字**点不中（`footer_workspace_span` 含端点）；
  - popup 条目最右列点不中（`left .. left+w-1`）；
  - 对话框芯片 / Esc 芯片右边缘点不中（`_esc_span` 两端含端点、`left+1..left+bw-2`）；
  - composer quick/meta 按钮最后一个字点不中（spans 含端点）。
- **hover 同步失效**：`_hover_mouse` 读同一批 span，高亮会比可点区域窄一列，用户只会觉得"有时候点不动"。

### 4.5 合并成一处需要谁先让路

- 语义只有两种自洽选择：① 全部改成"存半开上界"（每个 `x1`/`y1` +1）；② 保留闭区间、禁止新增半开热区。
- 当前 `grid_contains` 只在 `tui_mouse.py` 内部使用，不影响命中图，所以可以**先不动**。
- 真要做全局统一，必须由 `tui_hit.py` owner 先定语义并一次性迁移全部热区；并行改动会互相打脸（一半按闭、一半按半开）。

### 4.6 latent：`sidebar_rail_geometry` 收起态反向越界区间

**事实**：

- `_use_side(st, cols)` 为假时，`body_cols` 直接返回 `cols`（`tui_layout.py:161-164`）；
- `SIDEBAR_GAP = 7`（`tui_layout.py:15`）；
- `item_x0 = bc + SIDEBAR_GAP + 1 = cols + 8`，`item_x1 = max(1, cols) = cols`（`tui_hit.py:107-108`）；
- 100 列时：`item_x0 = 108 > item_x1 = 100`；
- `HitMap.add` 在 `x1 < x0` 时**静默交换**（`tui_hit.py:51-53`），于是 `[100,108]` 成为"合法"热区，向右越过屏幕边界 8 列。

**为什么现在不炸**：`sidebar_hit_map` 第一行就是 `if not _use_side(st, cols): return hm`（`tui_hit.py:221-236`），收起态直接返回空命中图。

**触发条件（假如有人放开这条守卫）**：收起态侧栏条目热区会向右溢出到窗口外；`HitRegion.contains` 不做上界校验，`x = 101..108` 这类窗口外坐标可能命中，表现为"点在窗口外也触发了侧栏条目"。

**修法（未实施，记在 `tui_hit.py`）**：

- 推荐：`item_x1` 做同向下界钳位，例如 `max(item_x0, int(cols))`，保持"几何出口 = 渲染真值"；
- 备选：`HitMap.add` 对 `x0 > x1` 直接拒收并在调试构建断言，而不是静默交换。

**前置条件更新（重要）**：上一轮记录的是"需等 `tui_hit.py` 未提交的 `esc_router` 改动先落笔"。本轮已核实：该改动由提交 `1ea903e`（"修复TUI对话框静默吞键并将Esc接入焦点栈"）落地，`git status --short -- xlly_harness/cli/tui_hit.py` **无输出**。即前置条件**已解除**；本轮仍不动，原因只是本次授权范围限定为「只写文档」。

---

## 5. 复核命令（可直接复制）

```bash
# 1. 确认修复已提交、文件干净
git -C e:/xlly-portable/xlly-harness log --oneline -1 -- xlly_harness/cli/tui_mouse.py
git -C e:/xlly-portable/xlly-harness status --short -- xlly_harness/cli/tui_hit.py xlly_harness/cli/tui_mouse.py xlly_harness/cli/tui_render.py

# 2. 确认跨文件直接调用为 0
git -C e:/xlly-portable/xlly-harness grep -n "clear_drag_state" -- xlly_harness

# 3. 确认主循环没有 resize 复位钩子
git -C e:/xlly-portable/xlly-harness grep -n "_check_resize\|_drag_watchdog" -- xlly_harness/cli

# 4. 确认 esc_router 已提交（第 1.3 / 4.6 节的前提）
git -C e:/xlly-portable/xlly-harness log --oneline -1 -- xlly_harness/cli/tui_hit.py

# 5. 复跑回归
python tests/tui_drag_release_lost_test.py
python tests/tui_drag_abort_test.py
```

---

## 6. 影响面与未动文件

- **本次变更**：仅新增本文档。无代码改动。
- **平台差异**：无（纯 Python 文本改动，不涉平台分支；Windows / Linux / macOS / Termux 同码）。
- **国际化**：无新增用户可见文本，**无 i18n key**，无需补语种。
- **未动文件**（明确记录，便于下一轮交接）：
  - `xlly_harness/cli/tui_hit.py`（工作树干净，`esc_router` 已由 `1ea903e` 提交）
  - `xlly_harness/cli/tui_mouse.py`（`cdf45c6` 已提交）
  - `xlly_harness/cli/tui_render.py`（自身无未提交改动，但属渲染接线批次文件域）

## 7. 关联材料

| 类型 | 路径 / 标识 |
| --- | --- |
| 修复提交 | `cdf45c6` fix(cli): 鼠标拖选 release 丢失后清空拖拽态与悬空选区 |
| Esc 焦点栈提交 | `1ea903e` 修复TUI对话框静默吞键并将Esc接入焦点栈 |
| 回归用例 | `tests/tui_drag_release_lost_test.py`（R1–R7；R1/R2/R3/R4 可分别证伪对应兜底） |
| 旧补丁用例 | `tests/tui_drag_abort_test.py`（T1–T7，仍全绿） |
| 相邻证据 | `docs/evidence/tui-key-swallow-20261110.md`（同一批 TUI 输入层审计） |
