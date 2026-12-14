# TUI 选中态不变量：违例表 & 图标/颜色分布

> 只读扫描 + 可执行测试产物；R136.99 起按裁定修复授权点，并保留清单。
> 生成命令：`cd xlly-harness && python outputs/sel-invariant/analyze.py`  
> 测试命令：`python -m unittest tests.tui_selection_invariant_test -v`

## 0. 结论摘要

口径：本表每行「说明」列注明测量函数或输入集合；色数另见 §3.9，裸数字自检见 §8.1。

| 项 | 数字 | 说明 |
|---|---|---|
| 选中/聚焦渲染点 | 25 | 逐行内容校验，见 §2 |
| 现存违例 | 0 | R136.99 授权范围内已全部修复 |
| 本轮已修 | 4 | monitor 1 处 + widgets 3 处，见 §2.1 |
| 无法判定 | 2 | 常驻样式，无「未选中」对照 |
| 行号漂移 | 0 | §2 中会标注需复核 |
| 色数（BIND=0） | 56 / 56 / 56 | 字面量 / 全角色解析 / 前景；调用点反查后三者同为 56（§3.9、§3.14） |
| BIND=1 最大同色组 | 16（前景 = 全角色） | 前景集合即全角色，旧的 12 作废，见 §3.10 |
| 低于绝对下限（新引入） | 110 | BIND=0 基准：选中/聚焦后仍差 9 组（并集），见 §3.1；BIND=1 对照见 §3.2「旧两条消失」是**证伪**（量了不显示的颜色），不是修复 |
| 低于绝对下限（预存） | 6 | 选中/聚焦前就已低于下限，不归因于选中 |
| 显式图标重复组 | 0 | 604 个注册工具逐名对账 |
| GBK 终端塌缩工具 | 38 | 双字符图标整体退成 ?，遗留，见 §5.2 |
| 工具颜色种类 | 10 | 604 个工具分配到 10 种角色、10 种具体色值，最大组占 40.6% |

## 1. 可执行不变量测试

`tests/tui_selection_invariant_test.py`，9 个用例，纯标准库，真实调用：
- `tui_frame.apply_selection`（拖选）
- `tui_roles.focus`（聚焦/悬停）

逐 cell 的 SGR 解析覆盖：truecolor / 256 / 16 色、bold/dim/underline、
OSC 8 超链接、行内 reset。场景：普通正文、代码块、diff 增删、工具名、
错误提示、链接/路径、表格单元格、输入框内文本。

最近一次实跑（`outputs/sel-invariant/test_run_final.log`）：
```
Ran 9 tests in 0.015s

OK (expected failures=1)
```
唯一 expectedFailure 是**基线仍在、落点未授权**的一项：
`test_absolute_floor_after_selection` —— BIND=0 基准下，选中/聚焦后仍差
`text.faint` / `code.num` / `diff.del`（及 `table.border`），聚焦灰底另有
`text.dim` / `link` / `error`。**本线不改 `tui_palette` 色值**：颜色架构正在
换（64 角色保留色相、主题只做明度变换），在正要拆掉的结构上修依赖它的
缺陷是白做；本轮只交约束（§3.3），由变换式设计统一满足。
输入框聚焦底缺陷已修复并撤标（§4.3）。

负向对照（证明放宽后的契约断言不是恒真）：
- `test_hue_change_is_detected`：`text` → `error`，色相相差约 146°，判红并命中「色相」；
- `test_lightness_drop_is_detected`：`text` → `code.python`，同色相压暗，判红并命中「明度」。
两条为**常驻用例**，不是一次性演示；断言口径为**色相不变、明度不降**，
当前实现 ΔH=0、ΔL=0，所以不变量本身仍是绿的——绿是契约本该如此，不是放水。
**已知近似**：HSL 的 L 不是感知亮度，同 L 不同饱和度在眼里不等亮；
当前用例都在同色相内比较，够用。要更准应换 WCAG 相对亮度或 L\*，本轮不动，
因此这里只称「明度近似」，不称「对比度语义」。

## 2. 全库选中态违例表

判定口径：**字符与属性全等、前景色相不变且明度不降**（HSL；允许同色相
提亮）。逐字节相等是前几轮自我加严的产物，已【废弃】。
`无法判定` 只用于「没有未选中同文本对照」的常驻按钮，不代表合规。

| 文件:行 | 该处选中态怎么算的 | 是否改 fg | 判定 |
|---|---|---|---|
| `xlly_harness/cli/tui_frame.py:67` | `def _rev_at_cols(line, c0, c1):` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_frame.py:476` | `def _sel_at_cols(line, c0, c1, sel_bg=None):` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_frame.py:532` | `def apply_selection(frame, st, x_max=None):` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_roles.py:271` | `def focus(text, role=None, bold=False, own=None):` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_dlgview.py:105` | `return _focus(body)` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_dlgview.py:281` | `left_txt = _focus(_p(" " + U.trunc(` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_dlgview.py:314` | `right_txt = _focus(body)` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_dlgview.py:354` | `+ _focus(body)` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_dlgview.py:419` | `if idx in (sel, hover):` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_dlgview.py:424` | `rows.append(_focus(body))` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_dlgview.py:507` | `rows.append(_focus(_p(" " + U.pad(label, body_w - 2) + " ",` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_panelview.py:45` | `parts.append(_focus(text, role="accent") if chosen` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_popup_view.py:194` | `rows_out.append(_focus(_line(U.trunc(label, body_w), "text",` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_composer_view.py:511` | `_focus(" " + _label + " ", role="accent") if chosen` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_composer_view.py:522` | `_focus(text, role=role, bold=(action == "mode")) if chosen` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_footer_view.py:311` | `seg = _p(seg, "text", bg="sel")` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_footer_view.py:357` | `left = (_focus(_label, role="block.user", bold=True) if _hover` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_msgview.py:462` | `return body + pad + _p(label, "sel.text", bg="sel", bold=True)` | 否/无对照 | 无法判定 |
| `xlly_harness/cli/tui_msgview.py:609` | `lines = [_fill_bg(x, want, w) if U.plain(x).strip() else x` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_monitor_render.py:342` | `+ _p(ch, "text.strong", bg="sel")` | 否/无对照 | 合规 |
| `xlly_harness/cli/tui_monitor_render.py:491` | `sid_txt = _focus(sid_txt)` | 否/无对照 | 合规（已修） |
| `xlly_harness/cli/tui_text.py:259` | `return _p(ESC_CHIP_TEXT, "sel.text", bg="sel", bold=True)` | 否/无对照 | 无法判定 |
| `xlly_harness/cli/tui_widgets.py:260` | `return _focus(self._paint(W.pad(core, w), "fg"))` | 否/无对照 | 合规（已修） |
| `xlly_harness/cli/tui_widgets.py:407` | `rows.append(_focus(self._paint(W.pad(marker + " " + text, w), "fg")))` | 否/无对照 | 合规（已修） |
| `xlly_harness/cli/tui_widgets.py:502` | `styled = _focus(self._paint(seg, self.button_fg), role=role)` | 否/无对照 | 合规（已修） |

### 2.1 修复记录（R136.99 授权范围）

- `xlly_harness/cli/tui_monitor_render.py:491` — R136.99：焦点会话 ID 只叠底，前景 text / 粗细与未聚焦行一致
- `xlly_harness/cli/tui_widgets.py:260` — R136.99：Button 按下态只叠底，前景与常态一致
- `xlly_harness/cli/tui_widgets.py:407` — R136.99：ListWidget 选中行只叠底
- `xlly_harness/cli/tui_widgets.py:502` — R136.99：Dialog 两条分支统一为只叠底，删除改前景死路径

修法统一为：选中/聚焦分支改走 `tui_roles.focus(...)`，只叠 `bg`，
前景角色与未选中分支保持同一个表达式。`tui_widgets.py` 与
`tui_frame.py` 的改动已被并行线提交 `3b6c852` 一并带走（提交说明已注明），
逐文件溯源见 `outputs/sel-invariant/uncommitted_ownership.md`。

## 3. 对比度：BIND=0 基准 + 设计验收条件（「不得降低」已【废弃】）

判据：**未选中 ≥4.5（正文）/ ≥3.0（次要）；换底（拖选 / 聚焦）后仍须
满足同一阈值**。`bg` 必须变与「对比度不降」在深底浅字下数学互斥，因此
改判据、不改实现。

**基准切换（2026-11-10，L01 + 开关拆分）**：颜色接线开关定案回到 `0`，
理由是开启后颜色塌陷：`56 → 11` 色（§3.9），BIND=1 最大同色组 16 个（§3.10）。
**颜色开关=0 才是用户实际看到的路径**；=1 只作对照。同日该开关已从
整包 `XLLY_TUI_BIND` 拆成 `XLLY_TUI_BIND_COLOR`（默认 `0`）与
`XLLY_TUI_BIND_GEOM`（默认 `1`），本脚本显式切颜色开关，两条路径并列留证。

### 3.1 BIND=0 基准：用户实际路径的逐角色对比度

取色：`ui_spec.role_spec()` 基表返回值（BIND=0 时即渲染值）。
「选中前」一列取 `surface` 承载底，比 `canvas` 更苛刻；代码块实际还可能是
`elevated`，三者都列在 `stats.json.role_contrast_bind0`。

| 角色 | 前景 | 未选中（canvas） | 选中前（surface） | 拖选底后 | 聚焦灰底后 | 下限 | 判定 |
|---|---|---|---|---|---|---|---|
| text | `#D8E8F2` | 15.31 | 12.76 | 9.97 | 6.74 | 4.5 | 达标 |
| text.dim | `#93A1B5` | 7.32 | 6.10 | 4.77 | 3.22 | 4.5 | **选中/聚焦导致** |
| text.faint | `#5F6E82` | 3.69 | 3.08 | 2.41 | 1.63 | 3.0 | **选中/聚焦导致** |
| code.python | `#4FA8E0` | 7.33 | 6.11 | 4.77 | 3.22 | 4.5 | **选中/聚焦导致** |
| code.num | `#5F7189` | 3.85 | 3.21 | 2.51 | 1.69 | 3.0 | **选中/聚焦导致** |
| diff.add | `#5FE0B0` | 11.68 | 9.74 | 7.61 | 5.14 | 4.5 | 达标 |
| diff.del | `#E85D9E` | 5.94 | 4.95 | 3.87 | 2.61 | 4.5 | **选中/聚焦导致** |
| tool.cmd | `#5CD7EE` | 11.35 | 9.46 | 7.39 | 5.00 | 4.5 | 达标 |
| tool.read | `#6EE7A0` | 12.44 | 10.37 | 8.10 | 5.47 | 4.5 | 达标 |
| error | `#FF7A85` | 7.66 | 6.38 | 4.99 | 3.37 | 4.5 | **选中/聚焦导致** |
| link | `#79C0FF` | 9.87 | 8.23 | 6.43 | 4.35 | 4.5 | **选中/聚焦导致** |
| ok | `#6EE7A0` | 12.44 | 10.37 | 8.10 | 5.47 | 4.5 | 达标 |
| table.header | `#8FD5F2` | 11.86 | 9.89 | 7.72 | 5.22 | 4.5 | 达标 |
| table.border | `#46566B` | 2.56 | 2.14 | 1.67 | 1.13 | 3.0 | 未选中即不达标 |

**旧三条在 BIND=0 下是真违例，不是假数据**：`text.faint` 2.41、`code.num` 2.51、`diff.del` 3.87（对紫底）。BIND=1 下前两条消失，是 `bind_theme()` 整表替换了它们的取色——那是**证伪**（量了一个不显示的颜色），不是修复，也不是放宽断言换来的绿；`diff.del` 在 BIND=1 下仍是 4.17，说明它属于「色值本身不够」的另一类。`table.border` 2.56 在 `canvas` 上就已低于 3.0，属**未选中即不达标**。

### 3.2 BIND=1 对照：同一批角色、会被整表替换的那条路径

`LEGACY_FG_MAP` 覆盖 64/64，BIND=1 下 64 角色经 `role_spec()` 解析只剩
**11 个唯一色**；BIND=0 则是 **56 色**（前景 = 全角色，口径定义与可复现值
见 §3.9；上一轮的 53 已作废）。这就是默认值回 0 的直接原因，也是本报告把
BIND=0 定成基准、BIND=1 只留作对照的原因。

| 角色 | 前景 | 未选中（canvas） | 选中前（surface） | 拖选底后 | 聚焦灰底后 | 下限 | 判定 |
|---|---|---|---|---|---|---|---|
| text | `#E3EDF6` | 16.20 | 13.50 | 10.55 | 7.13 | 4.5 | 达标 |
| text.dim | `#9AA9BC` | 8.03 | 6.69 | 5.23 | 3.53 | 4.5 | **选中/聚焦导致** |
| text.faint | `#8FA0B4` | 7.18 | 5.99 | 4.68 | 3.16 | 3.0 | 达标 |
| code.python | `#7CC4FF` | 10.24 | 8.54 | 6.67 | 4.51 | 4.5 | 达标 |
| code.num | `#8FA0B4` | 7.18 | 5.99 | 4.68 | 3.16 | 3.0 | 达标 |
| diff.add | `#34D399` | 9.99 | 8.33 | 6.51 | 4.40 | 4.5 | **选中/聚焦导致** |
| diff.del | `#FF5C6C` | 6.40 | 5.34 | 4.17 | 2.82 | 4.5 | **选中/聚焦导致** |
| tool.cmd | `#7CC4FF` | 10.24 | 8.54 | 6.67 | 4.51 | 4.5 | 达标 |
| tool.read | `#34D399` | 9.99 | 8.33 | 6.51 | 4.40 | 4.5 | **选中/聚焦导致** |
| error | `#FF5C6C` | 6.40 | 5.34 | 4.17 | 2.82 | 4.5 | **选中/聚焦导致** |
| link | `#79C0FF` | 9.87 | 8.23 | 6.43 | 4.35 | 4.5 | **选中/聚焦导致** |
| ok | `#34D399` | 9.99 | 8.33 | 6.51 | 4.40 | 4.5 | **选中/聚焦导致** |
| table.header | `#7CC4FF` | 10.24 | 8.54 | 6.67 | 4.51 | 4.5 | 达标 |
| table.border | `#5A6D85` | 3.62 | 3.02 | 2.36 | 1.59 | 3.0 | **选中/聚焦导致** |

**旧三条在 BIND=1 下不成立**：`text.faint` / `code.num` 实为 `#8FA0B4`
（BIND=1 选中后 4.68）；`diff.del` 实为 `#FF5C6C`（BIND=1 下 4.17，仍不达标）。
因此**路径 A 的落点 `ui_spec.py:57/:87/:128` 作废**：在 BIND=1 下改基表
不参与取色；在 BIND=0 下虽生效，但颜色架构正要换成「64 色相 + 明度变换」，
现在改常量会在换代时全部作废。

### 3.3 设计验收条件（交变换式设计，不由本线改色值）

六条都能对**每个前景角色**逐条算，不依赖 11 个语义 token：

| 编号 | 验收条件 | BIND=0 不满足 | BIND=1 不满足 | 典型角色 |
|---|---|---|---|---|
| C1 | 正文类前景未选中 ≥4.5:1 | 0 / 62 | 0 / 62 |  |
| C2 | 次要文字未选中 ≥3.0:1（纯装饰线不适用） | 0 / 62 | 0 / 62 |  |
| C3 | **任何前景**在拖选底 `#3B2A5E` 上 ≥4.5:1 | 8 / 62 | 4 / 62 | `text.faint`, `code.num`, `code.sep`, `block.meta` |
| C4 | **任何前景**在聚焦灰底 `#4D4D4D` 上 ≥**自身下限**（正文 4.5 / 次要 3.0） | 34 / 62 | 20 / 62 | `text.dim`, `text.faint`, `user`, `accent` |
| C5 | 未选中达标、换底后不达标（证明底色必须进对比度） | 34 / 62 | 20 / 62 | `text.dim`, `text.faint`, `user`, `accent` |
| C6 | **选区自身可见度（观测值）**：选中/聚焦底对 canvas ≥1.05:1 且必须报告实测（1.05 是地板，不是终值；不得读作「已满足可见性」） | 通过 2/2 | 通过 2/2 | 拖选 1.54:1 / 聚焦 2.27:1 |

C3/C4 对**全部 64 个前景角色**计算（BIND=0 下 56 个唯一 RGB），其中 62 个
参与判据；`table.border` / `hud.line` 作为纯装饰分隔线单列（见下）。这是变换式设计比旧槽位模型好测的地方。C5 是专门
防「只算 fg vs canvas」的：它只统计未选中合格、换底后不合格的角色——
这类缺陷改色值治不好，必须把选中 / 聚焦底色纳入取色约束。

**纯装饰分隔线定性**：`table.border` / `hud.line` 是 1px 分隔线，不承载
文字、不表达状态。WCAG 2.1 的 1.4.11「Non-text Contrast」是这条判据的来源，
它覆盖的是「理解内容所必需的图形对象」与「UI 组件的视觉信息」，纯装饰要素
被明确排除；一条分隔线两项都不是，因此 3:1 / 4.5:1 这两个阈值对它**不适用**。

| 角色 | 前景 | 未选中（canvas） | 拖选底后 | 聚焦灰底后 | 定性 |
|---|---|---|---|---|---|
| `hud.line` | `#3A4A5E` | 2.12 | 1.38 | 1.07 | 纯装饰分隔线，不适用对比度阈值 |
| `table.border` | `#46566B` | 2.56 | 1.67 | 1.13 | 纯装饰分隔线，不适用对比度阈值 |

**这是定性，不是放宽**：它们本来就不在这张表的适用范围内，之前计入 C2 是
分类错误；把违例数从 2 改成 0 是修正分类的结果，不是把阈值 3.0 降下来。

读法：C1 现在是 0，正文类未选中是否达标一目了然；C2 剩的是 （无）。
C6 是新增的硬边界：它不评价文字，只评价「选区还看不看得见」，
与 C1/C2 共用同一条亮度轴，因此两条解法必须一起排（§3.11）。
**口径**：C6 判的是**观测对比度**，不是阈值本身；1.05 是今天的地板，
只表示「勉强可辨」，不表示「看得清」。**禁止把 1.05（C6 下限）写成「已满足可见性」**——
前景提亮落地后底色余地变大，这个数应当上抬。

### 3.4 真发现：聚焦灰底把未选中达标的角色压过线

这一类的共同点是**未选中合格、换底后才不合格**，与 `diff.del`（未选中勉强
合格、色值本身偏暗）不是同一种病。BIND=0 实测：

| 角色 | 前景 | 未选中（canvas） | 拖选底后 | 聚焦灰底后 | 下限 |
|---|---|---|---|---|---|
| `text.dim` | `#93A1B5` | 7.32 | 4.77 | 3.22 | 4.5 |
| `link` | `#79C0FF` | 9.87 | 6.43 | 4.35 | 4.5 |
| `error` | `#FF7A85` | 7.66 | 4.99 | 3.37 | 4.5 |

`text.dim` / `link` / `error` 三条在 `canvas` 上都 ≥7，拖选紫底也还过线，
唯独聚焦灰底 `#4D4D4D` 更亮、把对比度压到 4.5 以下——**底色没进对比度**，
改前景值只能掩盖症状，换主题时同一批角色还会再犯。

**`ok` 要分清路径**：BIND=0 下 `ok` 为 `#6EE7A0`，聚焦灰底 5.47（达标）；
BIND=1 下映射成 `#34D399`，聚焦灰底 4.40（不达标，是 §3.2 表里 `ok` 那一行）。
所以 `ok` 不是「用户路径上的真发现」，而是「路径切换后新出现的」；本报告
按 BIND=0 口径把它记为对照，不混入上表。

### 3.5 路径 A 已【废弃】：违例不成立与落点无效要分开说

口径：每一行按「适用范围」列的路径分别读数，BIND=0 为用户基准。

| 结论 | 适用范围 | 依据 |
|---|---|---|
| 旧三条中的 2 条**违例不成立**（证伪） | 仅 BIND=1 | `text.faint` / `code.num` 被 `bind_theme()` 换成 `#8FA0B4`，旧值 `#5F6E82` / `#5F7189` 根本没画出来 |
| 旧三条在 BIND=0 下**真违例** | BIND=0（用户基准） | 2.41 / 2.51 / 3.87 是真实渲染值对紫底的结果，不能因 BIND=1 消失就销案 |
| 路径 A 落点 `ui_spec.py:57/:87/:128` **作废** | 两条路径 | BIND=1 下改基表不生效；BIND=0 下虽生效，但颜色架构要换成 64 色相 + 明度变换，改常量会在换代时全部作废 |

**措辞纪律**：BIND=1 下的消失只能写「违例不成立 / 证伪」，不能写「放宽后
转绿」；放宽的是选中前后前景是否算违例，与绝对下限无关。

### 3.6 路径 B（已否决，不是备选）

更深选中底 `#241A3A` 对当前失败色的对比度：`diff.del` 5.06 / `error` 6.52 / `table.border` 2.18。
但选中底与原底 `#0B0F15` 的对比度只剩 **1.17**，选区几乎不可见——用一个
真 bug（看不见选区）换数字，不可接受。此路作废，下一轮不必重新论证。

### 3.7 归属与收口条件

| 项 | BIND=0 实测 | BIND=1 对照 | 落点 / 收口 |
|---|---|---|---|
| `text.faint` / `code.num` | 2.41 / 2.51（下限 3.0） | 4.68 / 4.68（违例不成立） | **不改 `ui_spec` 常量**；交变换式设计按 C3/C4 满足 |
| `diff.del`（`error` 在 BIND=0 下 4.99 达标） | 3.87（下限 4.5） | 4.17（仍不达标，且与 `error` 同 token） | **不改 `tui_palette`**：`error` 被 8+ 角色共用，且新架构会让 `diff.del` 拿回独立色相 |
| `table.border` | 1.67（下限 3.0） | 2.36 | 同上，按 C1/C2 的装饰阈值交设计 |
| `text.dim` / `link` / `error`（聚焦灰底） | 3.22 / 4.35 / 3.37 | 3.53 / 4.35 / 2.82 | 本轮附带真发现；归聚焦底 token 线，纳入 C4/C5。`ok` 仅在 BIND=1 下不达标（4.40），单列为路径差异，见 §3.4 |

复测方式：新架构落地后重跑本脚本；§3.1 判定列全部达标、且
`test_absolute_floor_after_selection` 变成 unexpected success 时，
才可撤 `expectedFailure`。**本线不改任何色值**。

### 3.8 逐场景 cell 统计

| 路径（BIND=0） | 场景 | 新引入（cell） | 预存（cell） |
|---|---|---|---|
| selection | body | 0 | 0 |
| selection | code_block | 6 | 0 |
| selection | diff_add_del | 20 | 0 |
| selection | tool_name | 0 | 0 |
| selection | error_notice | 0 | 0 |
| selection | link_path | 0 | 0 |
| selection | table_cell | 0 | 3 |
| selection | input_box | 0 | 0 |
| focus | body | 10 | 0 |
| focus | code_block | 6 | 0 |
| focus | diff_add_del | 20 | 0 |
| focus | tool_name | 0 | 0 |
| focus | error_notice | 27 | 0 |
| focus | link_path | 21 | 0 |
| focus | table_cell | 0 | 3 |
| focus | input_box | 0 | 0 |

（旧口径「对比度下降 cell」曾测得 450 个；该口径已【废弃】，保留数字仅供对照。）

### 3.9 口径钉死：色数三口径、渲染真值，以及被作废的 53

同一个「有多少种颜色」，本报告与 L01 报过不同数，原因是**输入集合不同**。
测量函数是 `analyze.py` 的 `color_count_ledger()`；前景集合由 §3.14 的调用点
反查确定，不再是人工维护的角色分类表。

| 口径 | 定义（测量函数 / 输入集合） | BIND=0 | BIND=1 | 渲染是否读它 |
|---|---|---|---|---|
| literal | `U.ROLES` 字面量去重（64 角色） | 56 色 | n/a（与绑定无关） | 否，仅源码事实 |
| resolved | `role_spec(r)[0]` 对全部 64 角色去重 | 56 色 | 11 色 | 是，含背景 |
| fg | 同上，仅**渲染当作前景**的角色（反查 = 全部 64 个） | 56 色 | 11 色 | **是，正文前景读它** |

**渲染真值 = fg 口径 = 56 色**：`_p` → `U.style` → `_sgr` → `color_params` →
`_role` 取的就是 `ROLES` / `_THEME_FG`，与 `role_spec` 同源。BIND=0 下用户
看到的前景就是 **56 色**。
BIND=0 下 literal / resolved / fg **三者同为 56**，这本身就是调用点反查的
直接结果：只要 7 个 `block.*` 当前景画字，就不可能再出现「前景比全角色少」
的口径。

**作废登记**：上一轮的「64 角色 / 57 前景 / 53 色 / 最大组 12」来自人工把
7 个 `block.*` 划成「背景角色」。调用点反查（§3.14）逐行证明 `block.user`、
`block.tool`、`block.result`、`block.notice` 等都被当作前景角色落笔，所以：

- **53 作废**：旧口径复现值 53 色，只用于说明它是怎么算出来的；
- **12 作废**：旧口径复现值 12 个，见 §3.10；
- **79.2% 作废**：同口径改为 **56 → 11（80.4%，45/56）**。
上一轮「解析后 54」同样不可复现，维持【撤销】。

**同口径对比（必须成对引用）**：

| 口径 | BIND=0 | BIND=1 | 丢失 | 丢失占比 |
|---|---|---|---|---|
| resolved | 56 色 | 11 色 | 45 色 | 80.4%（45/56） |
| fg（= 渲染真值） | 56 色 | 11 色 | 45 色 | 80.4%（45/56） |

两行现在数值相同，因为 fg 就是全角色；保留两行是为了让「输入集合」继续可见——
下一轮若再引入背景专属角色，两行会重新分开。
A2 引用的「56 色 8 组」需重述：56 与本文一致，但「8 组」在本脚本无对应实测
（BIND=0 实测 56 组、BIND=1 实测 11 组）；**登记待中央签字，本线不改 A2**。

### 3.10 最大同色组 16：唯一口径，旧的 12 作废

调用点反查后前景集合 = 全角色集合，最大同色组只有一个数：**16**（BIND=1）。

| 口径 | 角色数 | 最大同色组 | 颜色 | 组内角色 |
|---|---|---|---|---|
| 前景 = 全角色 | 64 | **16** | `#7CC4FF` | `block.notice`、`block.result`、`block.tool`、`block.user`、`bullet`、`code.default`、`code.python`、`heading1`、`heading2`、`info`、`mode.goal`、`table.header`、`think.edge`、`tool.cmd`、`tool.net`、`user` |

旧口径 BIND=1 的 12 = 16 − 4：被人工排除的 7 个 `block.*` 里，有 4 个角色
正好落在 `#7CC4FF` 组。
**12 作废，不再作为任何前景口径引用**；引用 16 时必须写「BIND=1 / 前景 = 全角色 / 16 个角色共用 `#7CC4FF`」。

量化口径也逐一核过（BIND=1，前景 = 全角色）：256 档最大组 17 个（槽 221）、16 档最大组 35 个（槽 37）；**16 与量化无关**。

### 3.11 选中底反解：亮度上限、C6 下限与三条解法代价

| 底 | 常量 RGB | 渲染实测 | 相对亮度 | 对 canvas 可见度 |
|---|---|---|---|---|
| 拖选紫底 | `#3B2A5E` | `#3B2A5E` | 0.0339 | 1.54:1 |
| 聚焦灰底 | `#4D4D4D` | `#4D4D4D` | 0.0742 | 2.27:1 |
| canvas | `#0B0F15` | — | 0.0047 | 1.00:1 |

反解：让**全部 55 个正文类前景**（次要 7 个另计）在底上 ≥4.5，底色相对亮度
上限为 **0.00862**；最苛刻的角色是 `block.meta`（`#6F8199`，亮度 0.2138），换算灰阶上限是 
**#171717**，而它对 canvas 的可见度只有 1.07:1。
措辞要准：这不是「不可行」，而是**几乎不留余量**——1.07 只比 C6 下限 1.05 高 0.02，
选中态长期贴在地板线上，属于「勉强可辨」。

| 候选灰底 | 相对亮度 | 正文达标（4.5） | 次要达标（3.0） | 对 canvas 可见度 | C6（观测 ≥1.05） | 仍不达标的正文 |
|---|---|---|---|---|---|---|
| #4D4D4D | 0.0742 | 24/55 | 4/7 | 2.27:1 | 通过 | `text.dim`、`user`、`accent`… |
| #3A3A3A | 0.0423 | 46/55 | 4/7 | 1.69:1 | 通过 | `text.dim`、`code.python`、`block.result`… |
| #333333 | 0.0331 | 50/55 | 4/7 | 1.52:1 | 通过 | `block.meta`、`diff.del`、`mode.plan`… |
| #2A2A2A | 0.0232 | 51/55 | 4/7 | 1.34:1 | 通过 | `block.meta`、`diff.del`、`mode.chat`… |
| #1E1E1E | 0.0130 | 53/55 | 6/7 | 1.15:1 | 通过 | `block.meta`、`hud.key` |
| #171717 | 0.0086 | 55/55 | 6/7 | 1.07:1 | 通过 | （无） |
| #121212 | 0.0060 | 55/55 | 7/7 | 1.03:1 | **不通过** | （无） |

### 3.11.1 C6：选区自身可见度下限（观测值 ≥1.05）

C6 不是「文字对比度」，而是「选区还看不看得见」：选中/聚焦底对 canvas 的
**观测对比度**必须 ≥1.05，并且**必须报告实测值**，不接受只报「通过」。

| 底 | 相对亮度 | 对 canvas 可见度（实测） | 满足 C6（≥1.05） |
|---|---|---|---|
| `#3B2A5E` | 0.0339 | 1.54:1 | 通过 |
| `#4D4D4D` | 0.0742 | 2.27:1 | 通过 |
| 反解灰底 `#171717` | 0.00857 | 1.07:1 | 通过（**压线 0.02**） |

**C6 反解（当前地板 1.05）**：可见度 ≥1.05 要求选中底相对亮度 ≥ **0.00740**，
换算灰阶约 `#151515`（1.05:1）；正文全达标要求 ≤ **0.00862**
（`#171717`，1.07:1）。两者**可同时满足**，余量 0.00122——这正是把可见度地板
从 1.5 降到 C6 下限 1.05 换来的：可行不是因为变容易了，而是因为地板压到了「勉强可辨」。

**【已废·算术不可能】C6 = 1.5**（上一版下限取值，留档复算）：
可见度 ≥1.5 要求选中底相对亮度 ≥ **0.03200**（≈ `#333333`，1.52:1），
而正文全达标要求 ≤ **0.00862**（`#171717`）：**下限高于上限**，缺口 0.02338，
算术上不可同时满足。该值作废，不得再用于任何判定或结论。

**C6 下限 = 1.05 的取值依据**（三条）：
1. **与颜色线同值**：颜色线给出的也是 C6 下限 1.05，两条线不许出现第二个数。
2. 本仓库现有两条真实选中底的实测值是 1.54:1（拖选紫）与 2.27:1（聚焦灰），
今天可用；地板 1.05 落在它们之下，是「不倒退」的下限，不是新加的高门槛。
3. 它是**地板，不是终值**：C6 下限 1.05 只表示「勉强可辨」，不表示「看得清」。
前景提亮落地后底色余地变大，这个数应当上抬；**明确禁止把 1.05 写成
「已满足可见性」**。

| 解法 | 改几个数 | 落在哪一层 | A2 色数是否变 | 实测效果 / 代价 |
|---|---|---|---|---|
| 1 降选中底亮度 | 2 个渲染常量（聚焦灰、拖选紫） | 渲染层 | 不变（只改 bg） | 地板内可达标：`#171717` 正文 55/55、可见度 1.07:1（= 地板 +0.02），**永久贴地**；五条次要文字仍需另补 |
| 2 选中态前景提亮 | 基表 0 个色值；1 个变换函数 + 阈值 | 变换层 | 不变（统一明度变换不改去重数） | **主力**：唯一能同时做到「文字达标」与「选区留余量」的杠杆，覆盖 31 个正文角色 / 26 个唯一 RGB；不碰 `ui_spec` 常量 |
| 3 下限 4.5 → 3.0 | 1 个阈值常量 | 判据 | 不变 | `text.faint` 1.63 / `code.num` 1.69（BIND=0 聚焦灰底）仍低于 3.0，且违背「正文 ≥4.5」的验收条件 |

**解法定位（按 C6 下限 1.05 重述）**：解法 1 不是「便宜的那半」也不是「不可行」，
而是**能把字拉到达标、但把选区永久压在地板上**——它买到的是「勉强可辨」；
解法 2 不是补丁，而是唯一能让「正文达标」与「选区有余量」同时成立的杠杆，
这与「颜色往亮色转移或不变」的授权一致。3 仍是最后手段，理由要写明。

### 3.12 C4 重算：按角色自身下限，并按 BIND=0 结构聚类

**口径修正**：C4 原来一律按 4.5 计、含装饰角色；现按角色自身下限（正文 4.5 / 次要 3.0），与 C1/C2 同一套分类。

| 口径 | 读数 / 分母 | 分母怎么来的 | 说明 |
|---|---|---|---|
| 按自身下限（新） | **34 / 62** | 分母 62 = 前景全量 64 − 2 条纯装饰分隔线（`hud.line`、`table.border`） | 正文 31 条 + 次要 3 条；这是当前唯一有效读数 |
| 一律 4.5（旧定义） | **37 / 62** | 同一分母 62（前景 64 − 装饰 2），只是把次要角色也按 4.5 判 | 定义冲突的旧读数，仅留档 |
| 一律 4.5（旧口径 57） | **33 / 57 → 30 / 57** | 分母 57 = 前景 64 − 旧「背景角色」分类表 7 个 `block.*`（已作废） | 上一轮登记值；33 → 30 是分类修正的结果，不是「调整后达标」 |

**分母矛盾的消解**：64 与 62 不是两个互相矛盾的数，而是两个不同集合——
64 是**前景集合**（调用点反查后 = 全角色），62 是**受判集合**（前景减去 2 条
纯装饰分隔线）。C4 的母数必须用受判集合 62，所以写 34/62；凡写 64 作分母的
C4 读数都是错的，因为装饰线不进判据。

本轮 fg 由 57 纠正为 64 后，同一定义下的读数是 **34**（旧定义 37），同样是分类修正后的重算；
差额来自新增的 `block.*` 前景角色，不是阈值变化。

**聚类结构修正**：旧表拿 BIND=1 的塌陷组解释 BIND=0 的失败分布，正是 §3.13
警告的现场版。现按 **BIND=0 的同色结构**重做：全部 64 个角色在 BIND=0 下有
56 个同色组（BIND=0 口径），其中 8 个是两两配对；C4 的 34 个失败角色落在 29 个组里。

| BIND=0 组色 | 失败角色数 | 组内角色 |
|---|---|---|
| `#5AC8FA` | **2** | `block.user`、`user` |
| `#B296FF` | **2** | `block.thinking`、`tool.memory` |
| `#C792EA` | **2** | `accent`、`code.data` |
| `#FF7A85` | **2** | `block.error`、`error` |
| `#FF8ACD` | **2** | `magic`、`tool.phone` |
| `#3F6680` | **1** | `code.sep` |
| `#3FC9DB` | **1** | `block.tool` |
| `#3FCB7A` | **1** | `mode.build` |
| `#45AEE8` | **1** | `mode.goal` |
| `#4FA8E0` | **1** | `code.python` |
| `#59C2FF` | **1** | `code.default` |
| `#5F6E82` | **1** | `text.faint` |
| `#5F7189` | **1** | `code.num` |
| `#6F8199` | **1** | `block.meta` |
| `#6F86A8` | **1** | `hud.key` |
| `#76BEFF` | **1** | `tool.net` |
| `#79C0FF` | **1** | `link` |
| `#7FA2C8` | **1** | `block.result` |
| `#7FA8C8` | **1** | `quote` |
| `#8A7FA8` | **1** | `mode.chat` |
| `#8F9BE8` | **1** | `block.notice` |
| `#93A1B5` | **1** | `text.dim` |
| `#9E7DF0` | **1** | `mode.plan` |
| `#D9B36C` | **1** | `tool.render` |
| `#E678F0` | **1** | `tool.config` |
| `#E85D9E` | **1** | `diff.del` |
| `#FF8F5C` | **1** | `block.approval` |
| `#FF9E64` | **1** | `code.web` |
| `#FFA94D` | **1** | `tool.write` |

更硬的证据是 C5：**34 个角色未选中达标、只因为换底就不达标**（`text.dim`、`text.faint`、`user`、`accent`、`error`、`magic`、`link`、`quote`…）。
同一角色、同一个色值，只换底就掉下来——这本身就是底色责任，不需要借
另一条路径的分组去解释。

### 3.13 `ok` 订正与「跨路径不得串用」

外部记录称 `text_dim` / `ok` / `link` 在聚焦灰底被压过；实测必须分路径：
`ok` 在 BIND=0 聚焦为 5.47（达标）、在 BIND=1 聚焦为 4.40（不达标）。
把 BIND=1 的读数当成 BIND=0 的结论是**口径串台**；BIND=0 被压的是
`text.dim` 3.22、`link` 4.35、`error` 3.37（均为聚焦灰底）。

> **显式警告**：BIND=1 的读数**不得**用于 BIND=0 的结论。两条路径的取色由
> `bind_theme()` 整表替换，同一角色名在两边是不同的 RGB；引用任何对比度数字，
> 必须同时写清 `BIND=` 与底色。`analyze.py` 在 import 期固定 `bind0`，所有表
> 由 `_use_path()` 显式切换，不依赖环境默认值。

### 3.14 调用点反查：`block.*` 到底是不是前景

上面所有口径都依赖一个前提：**渲染把哪些角色当作前景画字**。上一轮用的是
人工维护的角色分类表，把 7 个 `block.*` 划成「背景角色」，于是得到旧口径 53 色 / 12。
本轮改从调用点反查，方法如下：

扫描 `xlly_harness/cli/*.py`，跳过 `ui_spec.py`（角色声明）与
`tui_palette.py`（绑定表），逐行判断 `block.<名>` 是前景用法还是 `bg="..."`
背景用法。取色链路是 `_p` → `U.style` → `_sgr` → `color_params` → `_role`，
与 `role_spec` 同源：

| 环节 | 文件:行 | 函数 |
|---|---|---|
| 落笔 | tui_text.py:196 | `def _p(s, role, **kw)` |
| 落笔 | ui_spec.py:687 | `def _sgr(` |
| 落笔 | ui_spec.py:490 | `def color_params(` |
| 落笔 | ui_spec.py:518 | `def role_spec(` |

**差集**：人工「57 前景」名单与全量角色集合的差是 7 个角色——`block.user`、`block.thinking`、`block.tool`、`block.result`、`block.notice`、`block.warn`、`block.error`。
逐角色调用点证据（每个角色只取前 3 处，完整清单在 `stats.json`）：

| 角色 | 命中数 | 调用点（前 3） | 结论 |
|---|---|---|---|
| `block.user` | 4 处前景 / 1 处背景 | tui_footer_view.py:357 `left = (_focus(_label, role="block.user", bold=True) if _hover`；tui_footer_view.py:358 `else _p(_label, "block.user", bg="surface", bold=True))`；tui_msgview.py:327 `"user": "block.user", "thinking": "block.thinking", "tool": "block.tool",` | **前景** |
| `block.thinking` | 10 处前景 / 0 处背景 | tui_composer_view.py:351 `segs.append((" 思考:" + _eff_label + " ", "block.thinking", "effort"))`；tui_composer_view.py:378 `segs.append((" " + _label + " ", "block.thinking", None))`；tui_msgview.py:74 `head = ("   " + _p(BI.BLOCK_ICONS["thinking"], "block.thinking") + " "` | **前景** |
| `block.tool` | 7 处前景 / 0 处背景 | tui_composer_view.py:329 `segs = [(" Shell ", "block.tool", "mode")]`；tui_monitor_render.py:89 `"tool_call": "block.tool",`；tui_msgview.py:95 `head = "   " + _p("$ ", "block.tool") + _p(` | **前景** |
| `block.result` | 9 处前景 / 0 处背景 | tui_msgview.py:103 `out.append("     " + _p(sub, "block.result"))`；tui_msgview.py:106 `"block.result"))`；tui_msgview.py:328 `"result": "block.result", "notice": "block.notice",` | **前景** |
| `block.notice` | 4 处前景 / 0 处背景 | tui_msgview.py:111 `role = {"notice": "block.notice", "warn": "block.warn",`；tui_msgview.py:112 `"error": "block.error"}.get(m.kind, "block.notice")`；tui_msgview.py:328 `"result": "block.result", "notice": "block.notice",` | **前景** |
| `block.warn` | 6 处前景 / 0 处背景 | tui_composer_view.py:357 `prole = {"manual": "block.warn", "auto": "ok",`；tui_composer_view.py:387 `segs.append((" " + str(st.status_chip) + " ", "block.warn", None))`；tui_msgview.py:111 `role = {"notice": "block.notice", "warn": "block.warn",` | **前景** |
| `block.error` | 7 处前景 / 0 处背景 | tui_composer_view.py:333 `segs = [(" 未连接后端 ", "block.error", None),`；tui_composer_view.py:358 `"full": "block.error"}.get(`；tui_msgview.py:98 `head += _p(" · 失败", "block.error")` | **前景** |

**结论**：差集非空，且 7/7 个角色有前景调用点，方向是**少算**。
例如 `tui_footer_view.py` 的工作区标签用 `_p(_label, "block.user")` 画字、
`tui_msgview.py` 的工具输出用 `_p(sub, "block.result")` 画字、
`tui_composer_view.py` 的模式段用 `(" Shell ", "block.tool", "mode")` 画字。

**具体到「用户消息正文」这一假设**：`tui_msgview.py:46` 是
`_p(" " + pre + ln + pad, "text.strong", bg="block.user")`——正文取
`text.strong`，`block.user` 走的是**底色槽**（`role_spec(r, bg=True)`）。
所以「用户输入正文用 `block.user` 画」这个具体假设**不成立**，这一条要如实写；
但 `block.user` 仍在前景集合里，证据是 `tui_footer_view.py:357-358`：
`_focus(_label, role="block.user")` 与 `_p(_label, "block.user", bg="surface")`。
工具输出则是真正的前景：`tui_msgview.py:103` `_p(sub, "block.result")`、
`:95` `_p("$ ", "block.tool")`；通知正文 `:119-120` `_p(ln, role)`；
思考头 `:74-76` `_p(..., "block.thinking")`。
**判定不变**：7 个 `block.*` 各自都有前景落点，前景集合仍是全 64 角色；
「57 前景」错在**少算**，不是错在把 `block.user` 当正文色。
因此「57 前景」不成立，用户实际看到的是 **64 个角色 / 56 色**；53/11 作废。
同一批角色里也只有 `block.user` 等少数几处同时被用作 `bg=`（消息块底），
那是**同一个角色名在两个槽位各有一份定义**，不构成「背景角色」这个类别。

**作废的真实原因**（要写成可复用的规矩，而不是一句「换了口径」）：53 是 fg 口径，
但 fg 名单是**人工分类**、少算了 7 个 `block.*`。因此：
**声明口径必须同时给出名单的生成方式；名单靠人工列举的，口径等于没标。**
口径后缀能挡住「这个数是什么」，挡不住「这个集合漏了谁」——本轮 53 就是后者。

**替换后的实测答案**（正文主语已从 `block.user` 换成 `text.strong`）：
`text.strong` = `#F4F9FF`，在 BIND=0 全 64 个角色里**除自身外撞色 0 个**（全角色唯一）。
所以「用户输入与代码块同色」这一条**现象本身消失**，不是换了个主语继续成立；
上一轮「现象还在」的说法按实测更正。
另有一条事实要单列：`block.user` 的两槽是分裂的——前景 `#5AC8FA`（属 2 个角色的同色组），
底色 `#0B0F15` 与 canvas `#0B0F15` **完全相同**。也就是说用户消息块所说的「实底框」
实际与画布无法区分，框不存在；这是底色槽侧的问题，与正文撞色无关。

## 4. 选中底色实际分布（“背景变灰 / 深橙”是否兑现）

| 选中底 | 场景数 | 说明 |
|---|---|---|
| #3B2A5E | 8 | 拖选实际下发色 |

### 4.1 注释与实现已对齐

`tui_frame._SEL_TC_DARK` 的注释原称「首位是默认优先候选（深橙 `#8F4A0C`）」，
实现却按「带内最差前景对比度」取最大，实测 8/8 场景胜出的是紫 `#3B2A5E`。
本轮已改注释为**候选无优先级、按最差对比度评分**，二选一取「改注释」：
改成优先橙色会让 text.dim 2.54、diff.del 2.06（**BIND=0 基准实测**；
BIND=1 的橙底只会更差，结论不变）。

### 4.2 「变灰」到底在说哪条路径

- **拖选**：底色固定为紫 `#3B2A5E`，不是灰。
- **悬停/聚焦**：`ui_spec.focus_bg_params` 的深色池是灰 `#4D4D4D` / `#2A2A2A`；
  用户看到「鼠标移上去还是灰色的字」，命中的是这条路径的**灰色底**。
- 前景经测试证明**从未**在 `focus()` 内改变；历史「文字变色」来自
  `tui_monitor_render` 与 `tui_widgets` 的 4 处前景换色，已在本轮修掉。
  即：**“变灰”是底色（悬停灰），不是前景；真正的前景变色是另一批 bug。**

**这条定性纠正了前几轮的排查方向**：此前一直按「紫底让前景变暗/变灰」在调
紫色候选，方向是错的——用户肉眼看到的灰来自悬停/聚焦的灰底，
而「文字像变了色」来自另外 4 处实现直接换了前景角色。
判据一句话：**「看起来像变色」和「底色被覆盖后不变色」是两种病，药不一样。**

### 4.3 输入框聚焦底缺陷（已修）

最小复现：源行 `U.style("typed input text", "text", bg="surface")` 产出
`\x1b[38;2;216;232;242;48;2;27;34;44m…`（BIND=0 基准取值，即用户路径；
BIND=1 为 `227;237;246`）；旧 `focus()` 只在行首前置聚焦底，随后这条 SGR 的
`48;2;27;34;44` 立刻把前置底覆盖，可见 cell 仍是 surface。
现在 `focus()` 在每条**设置背景**的 SGR 之后补一次聚焦底（`_sgr_sets_bg`），
前景字节不变；`test_focus_background_on_preexisting_bg_is_visible` 已转正。

**这不是 `focus()` 算错了**：前置底、逐 reset 补底都是对的，输在
「行内 SGR 自己声明了背景」。所以补丁只落在 `_sgr_sets_bg()`——对声明背景的
SGR 追加一次聚焦底，既不重写前景，也不改 `focus()` 的整体算法。
留这段是为了让后来人别再去调对比度或候选池：症状是「聚焦了但没反应」，
不是「聚焦后变色」。

## 5. 工具 → 图标分布

| 指标 | 实测值 |
|---|---|
| 注册工具数（manifest） | 604 |
| 显式映射条目 | 604 |
| 显式映射唯一图标 | 604 |
| 显式重复图标组 | 0 |
| 缺显式映射（走回退） | 0 |
| 多余映射（无对应工具） | 0 |
| 回退路径重复组 | 0 |
| 旧 `_TOOL_ICONS` 条目/唯一图标 | 17 / 6 |
| 旧表重复组 | 4 |

**显式映射：604 个注册工具 ↔ 604 个唯一图标，0 重复组。**
用户点名的“不同工具相同图标”在主路径上已消除；残余冲突只在条件路径，
见 §5.2 / §5.3。

### 5.2 GBK / cp936 终端塌缩（条件冲突）

`_enc_icon` 的 ASCII 兜底表 `_TOOL_ICON_ASCII` 只有单字符键；新图标是
双字符（如 `⊕←`），GBK 不可编码时整串查不到键 → 全部退成 `?`。

| 兜底图标 | 工具数 |
|---|---|
| ? | 38 |

不可编码工具 38 个，示例：add_lesson, auto_learn_now, auto_learn_stats, db_query, episode_prune, episode_recall, episode_recent, episode_remember, find_skill, find_tools。

### 5.3 旧表（未接线，仅 re-export）

| 图标 | 工具数 | 工具 |
|---|---|---|
| → | 4 | read_file, read, see_image, audio_transcribe |
| ← | 4 | write_file, write, edit_file, edit |
| $ | 4 | run_shell, safe_run, bash, shell |
| ✱ | 3 | list_dir, glob, grep |

`tui_toolcard._TOOL_ICONS` 只在 `tui_app` re-export，渲染走
`tui_icons.icon_for`；保留旧表会让读者误判当前图标策略。建议后续
标【废弃】或删除 re-export（本任务不动）。

### 5.4 回退算法容量（注入样本，非真实工具）

- 域前缀种类：10；回退 = 域图标 + 变体池单字符。
- 200 个合成未登记名 → 140 个不同图标、48 个碰撞组。
- 说明：只要工具名不走显式表，回退路径不保证唯一；新增工具必须进
  `TOOL_ICONS`（当前 604/604 已对齐）。

## 6. 工具 → 颜色分布（“不同类型相同颜色”）

口径：manifest 中 604 个注册工具的 `tool_role` 分类结果；占比 = 该色工具数 / 604。

| 颜色 | 工具数 | 占比 | 角色 |
|---|---|---|---|
| `#FF8ACD` | 245 | 40.6% | tool.phone |
| `#E678F0` | 110 | 18.2% | tool.config |
| `#39D9C0` | 103 | 17.1% | tool.env |
| `#B296FF` | 38 | 6.3% | tool.memory |
| `#FFD166` | 35 | 5.8% | tool.agent |
| `#76BEFF` | 32 | 5.3% | tool.net |
| `#FFA94D` | 19 | 3.1% | tool.write |
| `#6EE7A0` | 13 | 2.2% | tool.read |
| `#5CD7EE` | 6 | 1.0% | tool.cmd |
| `#D9B36C` | 3 | 0.5% | tool.render |

- 604 个工具 → 10 个角色 / 10 个不同 RGB；最大一组占 40.6%。
- 这是**按类别着色**的设计结果，不是随机撞色；但用户看到的确实是
  “很多工具同一个颜色”。是否细分为按域/按工具哈希，属设计决策。
- 语义角色层面另有 8 组同 RGB 别名（基表口径，前 5 组）：
  - `#56E28C` ← rail, block.assistant
  - `#5AC8FA` ← user, block.user
  - `#C792EA` ← accent, code.data
  - `#6EE7A0` ← ok, tool.read
  - `#FFC46B` ← warn, block.warn

### 6.1 可辨识度建议（只出建议，本轮不实施）

量化事实：604 个工具 → 10 个 `tool.*` 角色，最大一组 `tool.phone` 有 245 个（40.6%）。一个颜色罩住四成工具，就是用户所说“很多工具一个颜色”的根因。

| 项 | 建议 | 理由 |
|---|---|---|
| 细分维度 | `域前缀 × 动作族`：工具名第一段为域（phone / file / agent / web …），第二段归入 read / write / exec / search / list / meta 六族 | 域决定“哪类工具”、动作族决定“会做什么”，两者都能从工具名稳定解析，不需要人工逐个标注 |
| 目标组数 | 20–28 组（8–10 个域 × 6 个动作族的非空组合） | 终端里超过约 30 种颜色就无法可靠区分；少于 20 组又会回到大面积撞色 |
| 单组最大占比 | ≤ 12%（604 个工具下约 ≤ 72 个） | 当前最大组 40.6%，是上限的 3 倍多；12% 是“一眼能看出这是少数派”的经验线 |
| 配色构造 | 6 个语义色相（读=青、写=琥珀、执行=品红、检索=蓝、列举=绿、元操作=灰）× 3 级明度 | 色相表达动作族，明度表达域内次序；18 个可辨组合，不新增色相即可落地 |
| 兜底通道 | 图标已 604/604 唯一，颜色不必再细分到单个工具 | 颜色细分到工具粒度会退化成噪声；保持“图标辨个体、颜色辨类别”的分工 |

按上述口径预估：最大组可从 245 个降到约 72 个，占比从 40.6% 降到 12% 以内。以上**仅为建议**，`ui_spec.tool_role` 本轮不改。

## 7. 处置清单（已修 / 遗留 / 阻塞归属）

### 7.1 本轮已修（R136.99 授权范围）

| 归属文件 | 改法 | 验证 |
|---|---|---|
| `cli/tui_monitor_render.py` 焦点会话 ID | 转调 `tui_roles.focus()`，只叠 bg；fg 仍 `text`、不再加 bold | §2 判定“合规（已修）”；不变量测试 9 用例全绿 |
| `cli/tui_widgets.py` Button / List / Dialog 三处 | 按下 / 选中分支统一转调 `focus()`，只叠 bg | `tests.tui_widgets_test` 单模块通过（选中行断言已改为背景 SGR） |
| `cli/tui_roles.py` `focus()` | 对自带 bg 的 SGR 之后补一次聚焦底（`_sgr_sets_bg`），前景字节不变 | 输入框 `expectedFailure` 已撤标转正（§4.3） |
| `cli/tui_frame.py` `_SEL_TC_DARK` 注释 | 删除“默认优先深橙”，改为“候选无优先级、按带内最差对比度评分” | §4.1 文档与实现一致，不再注释一套实现一套 |

### 7.2 遗留（只登记，本轮不动）

口径：条目数 / 唯一图标数 / 重复组数均按 `tui_toolcard` 旧表与 `tui_icons` 实测。

| 项 | 现状 | 归属 / 备注 |
|---|---|---|
| GBK / cp936 下双字符图标退成 `?` | `_TOOL_ICON_ASCII` 只有单字符键，38 个工具不可编码 | 标**编码路径缺陷**；`tui_icons._enc_icon` / `tui_toolcard._TOOL_ICON_ASCII` |
| `tui_toolcard._TOOL_ICONS` 旧表 | 17 条 / 6 个唯一图标 / 4 组重复，仅 re-export | 标**【废弃】**；唯一事实源是 `tui_icons.TOOL_ICONS`，渲染走 `icon_for` |
| 紫底/灰底让多个角色低于下限（BIND=0 基准） | 选中路径 `text.faint` 2.41 / `code.num` 2.51 / `diff.del` 3.87 / `table.border` 1.67；聚焦灰底另有 `text.dim` / `link` / `error`，见 §3.1 / §3.4 | **不改 `tui_palette` / `ui_spec` 色值**：`error` 被 8+ 角色共用，且新架构会让 `diff.del` 拿回独立色相；改为交 §3.3 的 C1–C5 验收条件，由变换式设计统一满足 |
| 工具颜色 10 组、最大组 40.6% | 604 个工具分配到 10 种角色、10 种具体色值 | 可辨识度建议见 §6.1，**仅建议不实施** |

### 7.3 阻塞归属（方案均已定，等落点交还）

| 项 | 状态 | 归属 |
|---|---|---|
| `test_absolute_floor_after_selection` | 仍 `expectedFailure` | **BIND=0 基准下基线仍在**；方案不是改色值，而是把 §3.3 的 C1–C5交给变换式设计统一满足；契约口径为色相不变、明度不降（§1） |
| `test_long_body_is_capped_by_max_h` | 预存失败，与本轮无关 | Dialog 几何/按钮行布局，属组件会话；省略号在 `paint()[-3]` 而非 `[-2]` |
| `tests.test_tui_monitor.test_i18n_keys_complete_and_english_render` | 预存失败，与本轮无关 | 并行会话 i18n 缺 144 个 key（如 `context_trim.handle_missing:es`） |

### 7.4 已提交改动的归属溯源

`cli/tui_widgets.py` / `cli/tui_frame.py` 的本线 hunk 已被并行线提交
`3b6c852` 一并带走（提交说明注明「并行线 R136.99 同文件改动一并带入」）。
`d4b1880` 是 `tui_widgets.py` 的**创建**提交，不是带走本线改动的提交；
两文件此后无新提交，当前 sha16 与提交落点一致。逐文件溯源见
`outputs/sel-invariant/uncommitted_ownership.md`（commit / 前后 sha16 /
未被再修改的判定依据）。


## 8. 局限

- 测试输入是用渲染同源 API（`U.style`）构造的**代表性行**，不是整屏帧；
  布局列宽、折行、CJK 双宽未纳入逐 cell 比对。
- 违例表由「行内容校验 + 人工读码」得出，证据等级为**读代码**，
  不是真机鼠标事件回放。
- 纯 Python 文本改动，无平台差异；未执行 Windows/macOS/Linux 打包。

### 8.1 裸数字自检

报告里每个数字都必须带口径后缀（测量函数 / 输入集合 / 底色）。
自检命令：

```
python outputs/sel-invariant/number_audit.py --check
```

脚本按行扫描本报告，表格行继承表头与紧邻说明行的口径；豁免围栏代码块、
行内代码、章节号 / 编号 / 日期 / 版本号，以及「个用例 / 个工具 / 个场景 /
处」这类自描述单位。当前裸数字行数为 **0**（由脚本退出码断言）。
**资格证明**（两组，缺一不可）：
1. **注入**：`number_audit.py --self-test` 喂一段已知无口径的文本，断言四个数字
全报；同时喂三个好样本——A 整行带口径、B 口径混排（只许报裸写的那一行）、
C 边界豁免（行内代码 / 章节号 / 验收号 / 任务号 / 日期 / 版本 / 围栏块）——
断言误报为 0 / 1（且必须是第 2 行）/ 0。误报是最容易被 `# noqa` 关掉的东西，
所以好样本必须多于一个。
2. **历史回放**：`git show a5d17d1:outputs/sel-invariant/report.md` 喂进同一脚本，
命中 **14 / 87** 行——87 是那份报告里**含可测数字的行数**（分母），14 是其中
无口径的行数。只报分子会读成「全覆盖」，所以分母必须一并报。
「一直归零」的脚本不算检测器；这两组证据是它的准入条件。
局限：它只能列出**没有口径词**的数字，不能证明已限定的口径写对了；
口径本身仍以 §3.9–§3.14 的实测表为准。

---

本结果仅为 TUI 渲染一致性辅助证据，不构成任何投资/法律建议。