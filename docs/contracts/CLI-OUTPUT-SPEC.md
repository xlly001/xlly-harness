# XLLY CLI 输出规范 v1.1

> **状态**：v1.1 · 2026-10-19（v1.1 改思考区与工具卡片）
> **代码侧唯一事实源**：`xlly_harness/cli/ui_spec.py`（调色板 / 字形 / 栅格 / 能力档位）
> **一致性**：本文档的「调色板」「字形表」由 `tests/cli_output_spec_doc_test.py` 逐行解析、与 `ui_spec.ROLES` / `ui_spec.GLYPHS` 比对；文档漂移会让回归变红。
> **v1 实现范围**：行式 CLI（`python -m xlly_harness.cli.repl`，也就是 `xlly` 默认入口）与固定底栏 CLI（`python -m xlly_harness.cli.fcli`）。TUI（tui_native2 / tui_textual）与 wui 的移植见 §8.3，**未接就是未接**，不许在文档里假装已覆盖。

## 0. 一句话

把「用户输入 → 思考 → 工具 → 正文 → 回合总结」的每一段都变成**可扫读的彩色结构**：
颜色只表达角色，字形做第二重编码；代码块左侧有彩色行号栏；正文不再是终端默认白。

---

## 1. 目标与非目标

### 1.1 可验收目标

| 编号 | 目标 | 验收方式 |
| --- | --- | --- |
| G1 | 正文有颜色，不再是终端默认白 | `cli_body_render_test.py` T1 断言正文行含 `text` 角色色且不含 `\033[97m` |
| G2 | 一眼分得清「谁在说、在干什么」 | 用户框青色、正文绿轨、思考框蓝紫渐变、工具按类别上色（§6） |
| G3 | 代码块左侧有彩色行号栏 | `cli_code_block_test.py`（行号连续 / 每 5 行提亮 / 续行 ↳） |
| G4 | 内容保真：上色不改字 | 代码块 `gutterless()` 去掉 ANSI 与行号栏后逐字等于原文 |
| G5 | 任意宽度不顶破版面 | 96/60/44/30 列下每行 `dw(line) <= cols`（`cli_body_render_test.py` T4） |
| G6 | 无色 / 纯 ASCII 终端仍可读 | `NO_COLOR` / `TERM=dumb` / `XLLY_CLI_ASCII=1` 下零 ANSI、结构字形保留（T9） |

### 1.2 非目标

- 不做全屏重绘 / 不用 curses、rich、textual——仍是「逐行 print + ANSI」，零第三方依赖。
- 不改变模型输出的事实内容；只改变**显示层**（Markdown 标记会被渲染成颜色/结构，文字不变）。
- 不追求 16 色下也完整表达 40+ 角色；低色深按 §3.4 合并语义，优先保证「灰度层级」而不是花。
- 不替用户决定「少显示」：任何内容折叠/截断都必须在规范里写死并有开关（§7）。

---

## 2. 不变量（硬约束）

以下 8 条是**回归会拦**的硬约束，改渲染层前先读：

| 编号 | 不变量 | 说明 / 测试 |
| --- | --- | --- |
| I1 | 颜色只表达角色 | 不用颜色做装饰、不做「彩虹正文」；同一行最多两种语义色（正文 + 强调） |
| I2 | 颜色 + 字形双编码 | 每个角色至少有一个可区分的字形/位置；无色终端靠 `▌ ▸ • ▎ ┆ ↳ ⎿` 仍能读懂 |
| I3 | 内容保真 | `plain(输出)` 中的文字与语义内容一致；代码块 `gutterless(line)` == 原代码行 |
| I4 | 宽度绝不溢出 | `dw(任意显示行) <= cols`；避头尾导致的超宽必须二次硬切兜底 |
| I5 | 开 = 闭 | 每段颜色序列都自带复位（段末 `\033[0m`），不允许跨行漏色 |
| I6 | 无色档零颜色转义 | `level()==none` 时输出不含颜色/超链接 ANSI（含思考框、回合面板、语法高亮、工具结果）；交互式实时行的清行控制只在需要时使用 |
| I7 | 行号栏可关 | `XLLY_CLI_CODE_LINES=off` 关行号后，代码仍逐字可读、宽度更省 |
| I8 | 性能线性 | 每行 O(字符数) 上色，不做整屏重绘；流式分片不重复扫描已输出内容 |

---

## 3. 颜色规范

### 3.1 能力档位与优先级

| 档位 | 触发条件 | 颜色码 |
| --- | --- | --- |
| `truecolor` | `COLORTERM=truecolor/24bit`，或 Windows TTY（控制台/Windows Terminal 默认支持 24bit） | `38;2;r;g;b` |
| `256` | `XLLY_CLI_COLOR=256`，或 TERM 含 `256color` | `38;5;n`（由 RGB 换算 xterm 索引，不手写第二份） |
| `16` | `XLLY_CLI_COLOR=16`，或未知 TERM 的 TTY | 基础 ANSI（30-37 / 90-97） |
| `none` | `NO_COLOR` / `XLLY_NO_COLOR` / `TERM=dumb` / 非 TTY / `XLLY_CLI_COLOR=never` | 空串（不写任何转义） |

优先级（从高到低）：

1. `XLLY_CLI_COLOR` **显式值**（`never` / `16` / `256` / `24bit` / `always`）
2. `XLLY_FORCE_COLOR`（历史上就在用的强制开关）
3. `NO_COLOR` / `XLLY_NO_COLOR`
4. `TERM=dumb`
5. 非 TTY（重定向、管道、日志采集）
6. `COLORTERM` / 平台默认

> 说明：显式 `XLLY_CLI_COLOR=truecolor` **可以覆盖** `NO_COLOR`——这是「用户明确要求」优先于环境默认。
> 输出被重定向时默认无色；想让日志带颜色必须显式 `XLLY_CLI_COLOR=always`，这是故意的防呆。

### 3.2 调色板

<!--PALETTE:BEGIN-->
| 角色 | RGB | 用途 |
| --- | --- | --- |
| **正文 / 轨道** | | |
| `text` | `#D8E8F2` | 正文常规 |
| `text.strong` | `#F4F9FF` | 正文强调（加粗） |
| `text.dim` | `#93A1B5` | 次要信息 |
| `text.faint` | `#6F8198` | 提示/占位 |
| `sel.text` | `#F2F5F9` | 实底胶囊字（无未选中对照；聚焦/悬停按 R136.42 不换前景） |
| `sel.solid.text` | `#1B222C` | 实底胶囊字（0.44 亮橙底专用，与 sel.text 分离） |
| `rail` | `#56E28C` | 正文左轨道（assistant） |
| `user` | `#5AC8FA` | 用户输入 |
| `think.text` | `#C4D0DE` | 思考正文 |
| `think.edge` | `#50C8E6` | 思考框边（渐变兜底） |
| **状态** | | |
| `ok` | `#6EE7A0` | 成功 |
| `warn` | `#FFC46B` | 警告 |
| `error` | `#FF7A85` | 错误 |
| `info` | `#7CC4FF` | 信息 |
| `accent` | `#C792EA` | 强调/装饰 |
| `magic` | `#FF8ACD` | 意图旁白 |
| **标题** | | |
| `heading1` | `#7EE0FF` | 一级标题 |
| `heading2` | `#9CC8FF` | 二级标题 |
| `heading3` | `#C9B8FF` | 三级标题 |
| `heading4` | `#DDE4F0` | 四~六级标题 |
| **行内 / 表格** | | |
| `inline.code` | `#8FE3D0` | 行内代码 |
| `link` | `#79C0FF` | 链接 |
| `bullet` | `#5FC6E8` | 列表符号 |
| `quote` | `#7FA8C8` | 引用 |
| `table.header` | `#8FD5F2` | 表头 |
| `table.border` | `#566980` | 表格框线 |
| `hud.line` | `#3A4A5E` | 分割线 |
| **代码** | | |
| `code.num` | `#5F7189` | 代码行号 |
| `code.num.key` | `#9DB2CC` | 代码行号（逢 5 高亮） |
| `code.sep` | `#3F6680` | 行号与代码的分隔 |
| `code.python` | `#4FA8E0` | 代码语言：Python |
| `code.shell` | `#7ED957` | 代码语言：Shell |
| `code.js` | `#F0D264` | 代码语言：JS/TS |
| `code.data` | `#C792EA` | 代码语言：JSON/YAML/TOML |
| `code.web` | `#FF9E64` | 代码语言：HTML/CSS |
| `code.default` | `#59C2FF` | 代码语言：其它 |
| **工具类别** | | |
| `tool.cmd` | `#5CD7EE` | 工具：执行命令 |
| `tool.read` | `#6EE7A0` | 工具：读取 |
| `tool.write` | `#FFA94D` | 工具：写入 |
| `tool.net` | `#76BEFF` | 工具：联网 |
| `tool.env` | `#39D9C0` | 工具：查看环境 |
| `tool.phone` | `#FF8ACD` | 工具：手机操作 |
| `tool.memory` | `#82A6FF` | 工具：记忆技能 |
| `tool.config` | `#E678F0` | 工具：配置调度 |
| `tool.agent` | `#FFD166` | 工具：子 Agent |
| `tool.render` | `#D9B36C` | 工具：渲染输出 |
| **状态行 / 键值** | | |
| `hud.key` | `#6F86A8` | 状态键名 |
| `hud.val` | `#E6EDF5` | 状态值 |
| `sel.text` | `#F2F5F9` | 实底胶囊字（无未选中对照；聚焦/悬停按 R136.42 不换前景） |
| `block.user` | `#5AC8FA` | 块：用户（蓝） |
| `block.assistant` | `#56E28C` | 块：助手正文（绿） |
| `block.thinking` | `#B296FF` | 块：思考（紫） |
| `block.tool` | `#3FC9DB` | 块：工具调用（青） |
| `block.result` | `#7FA2C8` | 块：工具结果（钢蓝） |
| `block.notice` | `#8F9BE8` | 块：系统提示（靛） |
| `block.warn` | `#FFC46B` | 块：警告（琥珀） |
| `block.error` | `#FF7A85` | 块：错误（红） |
| `block.meta` | `#6F8199` | 块：元信息（暗灰蓝） |
| `block.plan` | `#A8E06A` | 块：计划（黄绿） |
| `block.approval` | `#FF8F5C` | 块：审批请求（珊瑚橙） |
| `diff.add` | `#5FE0B0` | diff：新增（薄荷绿） |
| `diff.del` | `#E85D9E` | diff：删除（玫红） |
| `mode.build` | `#3FCB7A` | 模式：Build（绿） |
| `mode.plan` | `#9E7DF0` | 模式：Plan（紫） |
| `mode.goal` | `#45AEE8` | 模式：Goal（蓝） |
| `mode.chat` | `#8A7FA8` | 模式：Chat（灰） |
<!--PALETTE:END-->

### 3.3 使用规则

1. **一个角色只表达一种语义**：`text` 只给正文，`heading*` 只给标题，`ok/warn/error` 只给状态，不允许「用红色表示重点」这类借用。
2. **正文色为什么不是纯白**：`#D8E8F2` 是略带冷调的暖白，在深色背景下比 `#FFFFFF` 低约一档对比度，长文久看不刺眼；加粗才升到 `text.strong`（近白），形成「正文—强调」两级。
3. **标题层级靠颜色 + 字号感（加粗）区分**：`heading1` 青、`heading2` 蓝、`heading3` 紫、`heading4` 近白；不靠下划线/大字（终端字号不可控）。
4. **状态三色固定**：`ok` 绿 / `warn` 橙 / `error` 红；警告与错误必须同时带字形 `!` / `x`，不许只靠颜色。
5. **工具按操作类别上色**（与 `cli/toolstyle.py` 的分类一致）：执行命令、读取、写入、联网、看环境、手机操作、记忆、配置、子 Agent 各一色；同一类别永远同色。
6. **代码语法色不受本规范约束**：由 `cli/code_hl.py` 的两套配色（正文 bright / 思考 muted）负责；本规范只管代码块的**行号栏、徽标、分隔、收尾**这些结构色。
7. **禁止背景色**：正文/代码都不用背景色块——块选复制、截图、浅色终端下都会翻车；行号栏与代码之间用 `┆` 分隔而不是底色。

### 3.4 色深降级细则

| 档位 | 规则 |
| --- | --- |
| truecolor | 直接用 §3.2 的 RGB |
| 256 | RGB → xterm 色立方/灰阶（`cli.color._rgb2xterm`），同一角色仍保持相对亮度关系 |
| 16 | 每个角色映射到最接近的基础色（§3.2「ansi16」列）；标题 1/2 可能近似，靠加粗+标题条区分 |
| none | 不写任何颜色；角色信息由字形与位置承载（§4） |

---

## 4. 字形规范（颜色之外的第二重编码）

字形表分两套：Unicode（默认）与纯 ASCII（`XLLY_CLI_ASCII=1`，或 stdout 编码非 UTF-8）。
**同一个名字在两种终端里语义一致**；写代码只能通过 `ui_spec.glyph(name)` 取字形，不许写字面量。

<!--GLYPH:BEGIN-->
| 名称 | Unicode | ASCII | 用途 |
| --- | --- | --- | --- |
| `rail` | `▌` | `\|` | 正文左轨道 |

> 块的背景色另有语义层 `ui_spec.BG_ROLES`：`surface`（`#1B222C`，用户消息/
> 面板底）与 `sel`（深色 `#8F4A0C`、浅色 `#F0B27A`，菜单选中行底，
> 深色主题配 `sel.text` 近白字、浅色主题配 `sel.text` 深色字）；
> 通过 `style(..., bg=...)` 使用，16/256/真彩/无色四档都有降级。
> **实底胶囊是独立角色（2026-11-10）**：`sel.solid`（深色 `#E8955A` /
> 浅色 `#FFC46B`，0.44 原值）+ `sel.solid.text`（`#1B222C`）。只有
> `tui_text.esc_chip` 与 `tui_msgview._paint_copy_pill` 读它；胶囊没有
> 「未选中」对照，允许同时换背景与字色。**对比度两套口径都要写**：
> **truecolor** 深色 6.77:1、浅色 10.18:1（WCAG 相对亮度直接算 hex）；
> **256 档量化** 深色 7.52:1、浅色 15.14:1（xterm 173 = `(215,135,95)`，
> 前景量化到 16 纯黑）。同一对颜色在两个量化下是两个数，只写一个会被读成
> 笔误或另一种口径的实测值。历史流传过的 `5.69:1` 两仓 `git log --all
> -S"5.69:1"` 为空、232 条 xterm 穷举无命中，判**不可复现**，不引用。
> `sel` / `sel.text` 一个字节不动——把它们改成亮橙会让选中行前景
> （`text` 1.89:1、`text.dim` 1.11:1）不可读。负向对照见
> `tests/tui_solid_capsule_test.py`。
> **选橙而非亮橙的原因（2026-11-08）**：footer/对话框/弹窗/面板的选中态是
> 「只换背景、前景一字节不动」，前景是 `text` `#C4D0DE` 这类浅色。亮橙
> `#E8955A` 压浅色字不足 1.6:1 会糊；深橙 `#8F4A0C` 有 5.3:1。且 256 档
> 降级须落 `88`（`#870000`）——落 `94`/`130` 会与 `text.faint`/`block.meta`
> 撞到 1.06/1.19，低于 1.2 的可辨下限。
> **256 档特例（M20）**：`surface` 带 `x256=235`（`#262626`），避免与
> `canvas` 同落 `48;5;16`；该色号只对默认深色调色板生效，浅色主题按自身
> RGB 重算（`254`）。
> 正文鼠标选中的底不走固定 `sel`，按档位候选自适应挑选，见
> `docs/design/ui/TUI-GAP-2026-10-26.md` §9.7。
>
> **R136.30 聚焦 / 悬停 / 当前项：只改背景，前景 SGR 一字节不动。**
> 唯一出口是 `tui_roles.focus()`（`ui_spec.focus_bg_params` 选底色）：
> 亮前景配深底、暗前景配浅底，逐候选校验 WCAG 对比度 ≥ `FOCUS_MIN_CONTRAST`
> （3.0），并排除与前景同码/同 RGB 的候选（16 档 `90`/`100` 同色号陷阱）。
> `tui_focus_fg_test.py` 对 11 个入口逐对比较两态，前景序列必须完全一致。
| `rail_thin` | `┃` | `\|` | 细轨道（备用） |
| `bullet` | `•` | `-` | 无序列表 |
| `kv` | `·` | `-` | 键值对分隔 / 窄表降级 |
| `quote` | `▎` | `\|` | 引用条 |
| `heading` | `▍` | `#` | 标题条 |
| `code_badge` | `▸` | `>` | 代码块徽标 |
| `gutter_sep` | `┆` | `\|` | 行号与代码的分隔 |
| `cont` | `↳` | `>` | 折行续行 |
| `tool_dot` | `●` | `*` | 工具调用 |
| `result` | `⎿` | `->` | 工具结果 |
| `arrow` | `→` | `->` | 意图旁白 |
| `ok` | `✓` | `+` | 成功 |
| `cross` | `✗` | `x` | 失败 |
| `warn` | `▲` | `!` | 警告 |
| `ellipsis` | `…` | `...` | 截断 |
| `top` | `╭` | `+` | 框左上角 |
| `topright` | `╮` | `+` | 框右上角 |
| `bottom` | `╰` | `+` | 框左下角 |
| `bottomright` | `╯` | `+` | 框右下角 |
| `vert` | `│` | `\|` | 竖线 |
| `horiz` | `─` | `-` | 横线 |
| `tbl_tl` | `┌` | `+` | 表格左上 |
| `tbl_tr` | `┐` | `+` | 表格右上 |
| `tbl_bl` | `└` | `+` | 表格左下 |
| `tbl_br` | `┘` | `+` | 表格右下 |
| `tbl_v` | `│` | `\|` | 表格竖线 |
| `tbl_h` | `─` | `-` | 表格横线 |
| `tbl_l` | `├` | `+` | 表格左分隔 |
| `tbl_r` | `┤` | `+` | 表格右分隔 |
| `tbl_t` | `┬` | `+` | 表格上分隔 |
| `tbl_b` | `┴` | `+` | 表格下分隔 |
| `tbl_x` | `┼` | `+` | 表格交叉 |
<!--GLYPH:END-->

规则：

1. 每个结构标记后**固定一个空格**再跟内容（`▌ `、`▸ `、`• `、`¦ `），保证栏位对齐。
2. 代码行号与代码之间固定 `┆` + 空格；ASCII 下退化为 `|`。
3. 折行续行统一 `↳`（ASCII `>`），放在行号栏内部，不重复行号。
4. 收尾标记统一 `╰ {N} 行`（代码块）/ `╰─ 阶段总结 ─...`（思考框）。
5. 字形属于显示层：`plain()` 必须能剥掉 ANSI，但**字形本身是可见字符**，会出现在复制/日志里——这是「无色可读」的代价，接受。

---

## 5. 版面与字符串规范

### 5.1 栅格常量（代码：`ui_spec.RAIL_W / INDENT / NUM_W_MAX / WRAP_MIN`）

| 常量 | 值 | 含义 |
| --- | --- | --- |
| `RAIL_W` | 2 | 正文左轨道 `▌ ` 占 2 列 |
| `INDENT` | 2 | 代码块/表格相对正文再缩进 2 列 |
| 行号栏宽 | 4 | 流式时行数未知，固定 4 列（`   1`）保证前后对齐 |
| 代码行前缀 | `缩进2 + 行号4 + 空格 + ┆ + 空格` | 共 9 列，之后才是代码 |
| 表格最小列宽 | 8（本来就窄的列保留原宽，如数字列 3） | 再窄就降级成键值对 |
| 分隔线长度 | 可用正文宽（铺满）个 `─` | [2026-10-31 变更] 原为 `min(可用宽, 48)`；宽终端下只占 1/3、配暗色像断线，改为铺满 |

### 5.2 字符串模板总表（规范的核心）

> **plain 形式**指剥掉 ANSI 后的可见字符；`{...}` 为变量；所有颜色角色见 §3.2。
> **缩进与空格是规范的一部分**，改模板必须同步改本文档与测试。

| 元素 | plain 模板 | 颜色角色 | 说明 |
| --- | --- | --- | --- |
| 用户输入框 | `  ╭─ 你 {信息} ───...───╮` / `  │ {正文折行}            │` / `  ╰───...───╯` | 边框 `user`；正文 `user` | 顶边右侧可嵌模型/余额；宽 94（96 列终端） |
| 插话框 | 同上，标题 `插话` | 边框 `warn`；正文 `user` | 与用户输入同款，颜色区分 |
| 思考框顶边 | `╭ thinking ───...───╮` | 边框沿色标逐行渐变（`think.edge` 兜底），标题逐字渐变 | 只有真正有思考内容才开框 |
| 思考正文 | `│ {折行内容}            │` | `think.text` | 软折行；框宽 = 终端宽 - 4；短行智能合并（中文不加空格） |
| 思考收尾 | `╰─ 阶段总结 · {s}s · {N} 行 ───...───╯` | 边框渐变 + 白色标签 | 空思考不画框、不打总结 |
| 思考代码头 | `│ ▸ {lang}` | 语言色（`code.python` 等）加粗 | 围栏行不再原样打印 |
| 思考代码行 | `│ {n:>3} ┆ {代码}` | 行号 `code.num`、`┆` `code.sep`、代码 muted 语法色 | 超宽硬折、续行 `↳` 不重复行号 |
| 阶段要点 | `   · {完整句子}` | `·` `accent`；句子 `text` | 最多 3 条，超出提示「另有 N 条」 |
| 步骤标题 | `  ── 步骤 {n} · {tok} · {s}s ──` | `candy` 渐变 | 已开始输出正文后不再打断 |
| 正文行 | `▌ {内容}` | 轨道 `rail`；内容 `text` | 每行都有轨道，空行只剩 `▌` |
| 空行 | `▌` | `rail` | 连续空行压成 1 行 |
| 标题 H1-H6 | `▌ ▍ {标题}` / 续行 `▌   {续}` | `heading1/2/3/4`，加粗 | 标题条 `▍` 同角色色 |
| 无序列表 | `▌ {缩进}• {内容}` / 续行 `▌ {缩进}  {续}` | `bullet` + `text` | 缩进最多 8 列 |
| 有序列表 | `▌ {缩进}{n}. {内容}` | `bullet`（加粗）+ `text` | 序号保留，便于引用 |
| 引用 | `▌ ▎ {内容}` | 条 `quote`；文字 `text.dim` | 可多行，逐行带 `▎` |
| 分隔线 | `▌ ───────...` | `hud.line` | 铺满正文可用宽（2026-10-31 起不再截 48） |
| 行内代码 | `{代码}` | `inline.code` | 去掉反引号，只换色 |
| 加粗 / 斜体 / 删除线 | `{文字}` | `text.strong`+bold / `text`+italic / `text.dim`+strike | 标记本身不显示 |
| 链接（OSC8 可用） | `{文字}`（可点击） | `link` + underline | 不重复显示裸地址 |
| 链接（OSC8 不可用） | `{文字} ({url})` | 文字 `link`；地址 `text.faint` | 地址只出现一次；可折行 |
| 代码块徽标 | `▌   ▸ {lang}` | `code.python/shell/js/data/web/default` 加粗 | 无语言时显示 `▸ code` |
| 代码行 | `▌   {行号:>4} ┆ {代码}` | 行号 `code.num`（每 5 行 `code.num.key`）、`┆` `code.sep`、代码语法色 | 每行都带行号 |
| 代码续行 | `▌      ↳ ┆ {续}` | `code.num.key` / `code.sep` | 不重复行号；拼回 == 原文 |
| 代码收尾 | `▌   ╰ {N} 行` | `text.faint` | 与徽标呼应，闭合代码区 |
| 表格顶/底/分隔 | `▌   ┌──┬──┐` / `├──┼──┤` / `└──┴──┘` | `table.border` | 只在表头下画一条分隔线 |
| 表头单元格 | `│ {内容} │` | `table.header` 加粗 | 单元格内走行内 Markdown |
| 表格正文单元格 | `│ {内容} │` | `text` | 超宽截断补 `…` |
| 表格降级 | `▌   · {键} · {列名} · {值}` | 前缀 `table.border`；内容 `text` | 列宽压不到 8 时启用 |
| 工具调用 | `  ● {name}({k}={v}, ...)` / classic `  ● {name}  {中文标签}` + 参数行 | 点/工具名 `tool.*`；参数键 `hud.key`；值 `text`；序号右对齐 `text.dim` | 只取前 3 个关键参数，超长截断 |
| 工具结果头 | `  ⎿ {name} · {成功\|失败} · {s}s · {n} 行 · {字符数}` + `[done/total]` | `⎿`/成败 `ok`/`error`；工具名类别色；元信息 `text.dim` | 字符数仅 >500 时显示 |
| 工具结果正文 | `  │ {内容}` | 轨道 = 类别色 + dim（失败 `error`）；正文 `text.dim`（JSON/traceback 走语法色） | 超宽折行、续行保留轨道；完整输出受 `FULL_TOOL_OUTPUT` 控制 |
| 命中文件 | `  → 命中文件：{a}、{b} 等 N 个` | `→` `info`；文字 `text` | 最多列 6 个 |
| 空输出 / 截断 | `  │ （无输出）` / `  │ …（还有 {N} 行）` | `text.faint` | 空输出不装死、截断必提示 |
| 过程提示 | `  · {text}` | `text.dim` / `warn` | compact / hotload / note |
| 警告 | `  ! {text}` | `warn` | 思考闸门/步数闸门等 |
| 错误 | `  x {err}` | `error`；下一行提示 `text.dim` | 不打调用栈（`XLLY_DEBUG=1` 才打） |
| 意图旁白 | `  → {what}` | `magic` | 工具调用 `intent` |
| 提问框 | `  ╭─ 提问 ────╮` + 选项 `i) {选项}` | 边框 `info`；选项 `warn` | 回答走 `ask_user` 链路 |
| 回合总结 | 蓝框 + `本轮 / 用量 / 上下文 / 额度` 行 | `info` 边框；键 `hud.key`；值 `hud.val`；状态按 `ok/warn/error` | 已有面板，v1 沿用 |

### 5.3 正文与折行

- 折行规则复用 `cli/md_fix._soft_wrap`：优先在标点/空格处断、避免行首标点（避头尾）、不劈短英文单词。
- 避头尾可能把断点前移，因此折行后再做一次「可见宽度硬切兜底」，保证 I4。
- 中英混排：CJK 全角算 2 列、ANSI 算 0 列、组合字符算 0 列（`cli/widths.py` 单一事实源）。
- 表格行、代码行不参与软折行（结构优先）。
- 段落内最多保留 1 个空行；行尾空轨道在 `flush()` 时裁掉。

### 5.4 代码块

- 进入/退出：Markdown 围栏 ```` ```lang ````；语言按 `code_hl._norm` 归一。
- 行号栏固定 4 列；行号右对齐；每 5 行用 `code.num.key` 提亮一次（便于数行）。
- 超宽代码**不软断**（代码不能重排），按可见宽度硬切；续行 `↳`，且续行不重复行号。
- 保真契约：`gutterless(row)`（去 ANSI + 去行号栏）== 原代码行；所有代码行拼接 == 原代码。
- 关闭行号：`XLLY_CLI_CODE_LINES=off`（仍保留缩进与徽标）。
- Tab 不展开（避免改字符）；终端 tab 宽度差异属已知限制（§10）。

### 5.5 表格

- 画成真表格（制表符框线），表头加粗 + `table.header`，框线 `table.border`，正文 `text`。
- 自然宽度放不下时：先压缩最宽列，但每列最低 8（本来更窄的列保留原宽）；仍放不下降级为键值对。
- 降级目标是「信息不丢」，不是「勉强画个表」——宁可竖着排。

### 5.6 字符串书写细则（统一文案风格）

| 项 | 规则 | 示例 |
| --- | --- | --- |
| 引号 | 中文正文内层引号用「」『』，不用 ASCII 双引号 | 「结论先行」 |
| 分隔符 | 语义并列用 ` · `（空格-中点-空格） | `0.3s · 12 行` |
| 省略 | 用 `…` 不用 `...` | `颜色…` |
| 时间 | 秒保留 1 位小数 + `s` | `0.3s` / `12.4s` |
| 行数 | `{n} 行` | `9 行` |
| token | 1000 进制、`k` 小写 | `49.6k tok` |
| 字符数 | 1000 进制、`字` | `585 字` |
| 颜色 | 十六进制大写带 `#` | `#D8E8F2` |
| 命令/路径 | 行内代码色，不额外加引号 | `xlly_harness/cli/ui_spec.py` |
| 空状态 | 用「还没有 / 未发现」，不用「失败」 | `还没有记录` |
| 禁止 | 不依赖 emoji 表达语义（字体缺失会变豆腐块） | — |


### 5.7 富文本块（`styled_output` / `render` / `data_table`）

这三类工具一次产出结构化块（banner / section / stat_group / kv / table / callout …）。
v1.1 起不再原样打印旧 `rich.render_rich()` 输出（白字 + `████` 大帽 + 无轨道），
而是统一走 `cli/blocks_render.py`：

| 块类型 | plain 模板 | 颜色角色 | 说明 |
| --- | --- | --- | --- |
| `banner` | `▌ ▍ {标题}` / `▌   {副标题}` / `▌ ───...───` | 标题 `heading1`；副标题 `text.dim`；线 `hud.line` | **禁止再用 `████` 画页头** |
| `title` / `section` / `subtitle` | `▌ ▍ {标题}` | `heading1/2/3` 加粗 | 标题为空时不输出空行 |
| `stat_group` / `metrics` | `▌   · {label} {value}   {label} {value}` | label `text.dim`；value `text.strong` | 按宽度贪心装行 |
| `kv` / `kv_grid` | `▌   {key}  {value}` | key `hud.key`；value `text` | 键宽对齐 |
| `table` / `data_table` | 与正文表格同模板（`▌   ┌─┬─┐ …`） | 同 §5.5 | 复用 `body_render.render_table` |
| `callout` | `▌   {▲/→/✓/x} {title}` + `▌     {正文}` | 按 kind：`warn/info/ok/error` | 正文自动折行 |
| `box` / `card` / `quote_box` | `▌   ╭─ {title} ──...──╮` / `▌   │ … │` / `▌   ╰─...─╯` | 边框 `text.dim` | 不再用 `██` 画框 |
| `code` | 与正文代码块同模板 | 同 §5.4 | 带行号栏 |
| `progress` | `▌   {label} {███░░░} {pct}` | 填充 `ok`、空白 `text.faint` | 数据条允许 `█`（语义是条，不是页头） |
| 其它类型 | `▌   {旧 rich 输出（重映射）}` | 旧 ANSI → 规范角色 | 兜底：加轨道、折行、无色档剥 ANSI |

规则：每个块都带正文轨道 `▌`；块之间空一行；任意行宽度 ≤ 终端列数。

TUI 侧（`cli/tui_app`，无正文轨道）自 2026-11-08 起对齐 `data_table`：
表格走**同一个** `body_render.render_table`（缩进 = 工具卡正文 3 列 + 表格自带
2 列，宽度按消息宽度扣减），数据结构走 `tools.dataviz.normalize`——与工具执行
时的排序 / 数值格式化 / `limit` / `summary` **同一套**，界面不另写转换。
`title` / `footer` / `limit` 说明随之显示，行不截断；展开工具卡不再 dump 入参
（`columns` / `rows` 就是数据本身）。

---

## 6. 各阶段规范（渲染状态机）

### 6.1 用户输入（`_user_box`）

事件：REPL 收到一行输入 / 插话（steer）。
绘制：顶部边框 → 逐行正文（软折行，宽度 = 框内宽）→ 底边。
颜色：边框 `user`（插话 `warn`），正文 `user`，标题 `你`/`插话` 加粗。
要求：历史回放（`/resume`）用**同一模板**，不许另画一套。

### 6.2 思考（`thinking` / `reasoning` / `thinking_done`）

- `thinking` 只建状态，**不上屏**（避免空框噪声）。
- 首个 `reasoning` 分片到达才画顶边；正文逐行软折行、`think.text` 上色。
- **思考区代码**（v1.1）：围栏行换成迷你头 `▸ python`，代码行带 3 位行号 + `┆` + muted 语法色；
  超宽硬折、续行 `↳` 不重复行号；行号只在本代码块内从 1 计。
- `thinking_done`（或正文/工具开始）收尾：底边 + `阶段总结 · 耗时 · 行数` + 最多 3 条要点
  （`·` 项目符号 + 正文色）；要点只收叙述行，不把代码行混进总结。
- 短行合并（v1.1）：两三个字的动作标记先攒再画；中文直接拼接、ASCII 词之间留空格；
  围栏出现前先吐缓冲，保证「文字 → 代码 → 文字」的原始顺序不乱。

### 6.3 工具（`tool_call` / `tool_result`）

- **调用行**：`● name(关键参数)` 一行；参数取前 3 个关键项、键/值分色、超长截断；
  `XLLY_STYLE=classic` 走「工具名 + 中文标签 + 逐参数展开」。
- **结果卡**：`⎿ name · 成功/失败 · 耗时 · 行数 · 字符数` 头行；正文每行带 `│` 轨道
  （类别色 + dim，失败 `error`）；超宽折行且续行保留轨道；错误首行 `error` 色。
- 表格型结果走 rich 表格；`styled_output` / `render` / `data_table` 的富文本块走
  `blocks_render`（§5.7），并打印调用行 + `⎿ 已渲染 N 个块` 收尾，不再"报告凭空出现"。
- 命中文件 `→ …`、无输出 `（无输出）`、截断 `…（还有 N 行）` 都有固定形态。
- 结果正文完整打印（`FULL_TOOL_OUTPUT`）；JSON/traceback 走语法色；**不重复打印摘要**。
- 执行中的实时行由状态行负责，结果到达后原地清掉，不留残行。
- 颜色/字形全走 `ui_spec`；无色档零颜色转义（`cli_tool_render_test` 钉住）。

### 6.4 正文（`content`）

- 流式：每行交给 `BodyStream`，行首轨道 `rail`，正文 `text`。
- 块级元素按 §5.2 模板渲染；围栏代码交给 `CodeBlock`（行号栏）；表格缓冲到块结束再排版。
- 流量边界：内容事件可能在任意字节处切分；`BodyStream` 缓冲半行，保证「逐字符喂 == 整块渲染」。
- 工具调用/回合结束时把正文流收尾，保证顺序：正文 → 工具行 / 总结。

### 6.5 回合总结（`final`）

- 先收尾正文流，再执行 `_print_turn_meta`（蓝框：模型/配置、本轮、用量、上下文、额度）。
- 状态色：`ok` 绿 / `warn` 橙 / `error` 红；数值加粗（`text.strong`）。
- 无用量数据时如实显示「本轮未返回用量统计」，不许编数。

---

## 7. 开关与降级矩阵

| 变量 | 取值 | 效果 |
| --- | --- | --- |
| `XLLY_CLI_COLOR` | `never` / `16` / `256` / `24bit` / `always` | 强制颜色档位（优先级最高） |
| `XLLY_FORCE_COLOR` | 非空 | 强制上色（兼容旧脚本） |
| `NO_COLOR` / `XLLY_NO_COLOR` | 任意 | 关色（显式 `XLLY_CLI_COLOR` 可覆盖） |
| `TERM=dumb` | — | 关色 |
| `XLLY_CLI_ASCII` | `1` | 字形降级为纯 ASCII |
| `XLLY_CLI_CODE_LINES` | `off` | 关代码行号栏 |
| `XLLY_CLI_NO_HYPERLINK` | `1` | 不发 OSC 8，链接降级为「文字 (url)」 |

常见场景：

| 场景 | 期望 |
| --- | --- |
| Windows Terminal / iTerm2 | 真彩 + OSC8 可点击链接 |
| 老式 16 色终端 | `16` 档，结构靠字形 |
| `xlly > log.txt` / 管道 | 无色、无 OSC、无 256 色码（I6） |
| 屏幕阅读器 / 色盲用户 | 字形 + 文字标签承载全部语义（I2） |
| 45 列手机窄屏 | 正文折行、表格降级、代码硬折行，全部不超宽（I4） |

---

## 8. 实现结构（单一事实源）

### 8.1 模块职责

| 文件 | 职责 |
| --- | --- |
| `xlly_harness/cli/ui_spec.py` | **唯一事实源**：ROLES / GLYPHS / 栅格常量 / 能力档位 / `style/plain/trunc/split_visible/hyperlink` |
| `xlly_harness/cli/body_render.py` | 正文渲染**对外入口**：`render_text` / `make_body_stream` / `markdown_engine_available` + 既有名字再导出（实现已下沉 `cli/render/`，调用路径不变） |
| `xlly_harness/cli/render/` | 正文渲染实现子包：`inline`（行内样式）/ `wrap`（折行）/ `blocks`（块级判定与清洗）/ `tables`（管道表格与降级）/ `stream`（`BodyStream`）/ `md_stream`（`MarkdownBodyStream`） |
| `xlly_harness/cli/code_block.py` | 代码块 `CodeBlock`：徽标 + 行号栏 + 语法色 + 硬折行 + `gutterless()` |
| `xlly_harness/cli/turn_render.py` | 事件 → 调用上面的渲染器；正文流在 `_stream_line` 接线、非流式事件前 `_flush_body_stream()` |
| `xlly_harness/cli/inputbox.py` | 用户框 / 插话框 |
| `xlly_harness/cli/toolstyle.py` | 工具类别 → 角色（与 `ui_spec.tool_role` 对齐）+ 标记/中文标签 |
| `xlly_harness/cli/tool_render.py` | 工具调用行 + 结果卡（⎿ 头 / │ 正文 / 折行 / 命中文件 / 无输出 / 预告 / 意图） |
| `xlly_harness/cli/blocks_render.py` | 富文本块（banner/section/table/kv/callout/box…）→ 带轨道的规范输出；未实现类型走旧 rich 重映射兜底 |
| `demos/cli_output_design.py` | 设计总演示（调色板 / 字形 / 整轮 / 窄屏） |

### 8.2 改渲染的正确姿势

1. 先改 `ui_spec.py`（颜色/字形/栅格）→ 再改本文档表格 → 最后改渲染器。
2. 不许在业务模块里写颜色字面量或 ANSI 码；一律 `U.style/paint/fg`。
3. 新增块级元素：在 `cli/render/stream.py::BodyStream._render_line` 分派 + 本文档 §5.2 加一行 + 测试加断言。
4. 新增角色：`ROLES` + §3.2 表 + `tests/cli_output_spec_doc_test.py` 自动比对（漏了会红）。

### 8.3 前端覆盖状态（如实记录）

| 入口 | 状态 |
| --- | --- |
| `cli.repl`（`xlly` 默认） | **v1 已覆盖**：正文/代码/表格/用户框/思考/工具/总结 |
| `cli.fcli`（固定底栏新 CLI） | **v1 已覆盖**：`StreamView.delta(kind="assistant")` 接 `BodyStream`（宽度取 Footer 视口 - 1），思考/工具行按 `ui_spec` 角色上色 |
| `cli.tui_app`（全屏 TUI v2，实际入口） | 正文直接复用 `body_render`（Markdown / 表格 / 代码块）；工具卡自 2026-11-08 起把 `data_table` 画成**真表格**（`tools.dataviz.normalize` + `body_render.render_table`）。其余富文本块（`styled_output` / `render` 的 banner / kv / callout …）仍按通用工具卡展示，**未覆盖** |
| `cli.tui_native2` / `tui_textual` | 遗留全屏 TUI，有自己的布局；配色仍是旧实现，**v1 未覆盖** |
| `cli.wui`（浏览器 WUI） | 终端配色不适用；语义色可在 Web 端另立主题 |

---

## 9. 验收与回归

| 测试 | 钉住什么 |
| --- | --- |
| `tests/cli_ui_spec_test.py` | 档位优先级 / 调色板完整性 / 字形降级 / 宽度 / trunc / split / OSC8 / describe |
| `tests/cli_code_block_test.py` | 行号连续、每 5 行提亮、续行 ↳、内容保真、无色/ASCII 降级 |
| `tests/cli_body_render_test.py` | 正文有颜色、结构、流式一致性、宽度、表格降级、链接、控制字符清理、fcli 同源、整轮无色档零 ANSI |
| `tests/cli_output_spec_doc_test.py` | 本文档与 `ui_spec` 的调色板/字形表逐项一致（防漂移） |
| `tests/code_hl_render_test.py` | 思考灰调 / 正文亮调、正文与思考代码块徽标/行号栏 |
| `tests/cli_tool_render_test.py` | 工具调用行 / 结果卡 / 折行续轨道 / 错误色 / 无色降级 / 表格与命中文件 |
| `tests/cli_blocks_render_test.py` | 富文本块：banner 无 `████`、section 标题不空、表格/kv/stat/callout、坏块兜底、窄屏宽度、无色档 |
| `tests/tui_data_table_render_test.py` | TUI 工具卡 `data_table` 画真表格：不 dump 参数 / 展开态 / 5 档宽度 / 失败退回 / 与正文同渲染器 / 全量不截断 / 会话导出 Markdown |

运行（跨平台）：

```bash
python tests/cli_ui_spec_test.py
python tests/cli_code_block_test.py
python tests/cli_body_render_test.py
python tests/cli_output_spec_doc_test.py
```

视觉基线的**生成方式**（可复现）：先把演示输出到 txt，再按终端栅格画成 PNG——
`scripts/cli_output_preview.py`（等宽 CJK 字体、CJK=2 列、制表符按单元格手绘；
浏览器截图会因字体宽度不同产生「假的右边框错位」，所以不用 HTML）。

```bash
python demos/cli_output_design.py turn > /tmp/turn.txt
python scripts/cli_output_preview.py /tmp/turn.txt docs/shots/cli-output-design-20261019.png --cols 96
```

视觉基线（96 列 / 56 列）：

- `docs/shots/cli-output-design-20261019.png`：一整轮（用户输入→思考→工具→正文→总结）
- `docs/shots/cli-output-palette-20261019.png`：调色板 + 字形表
- `docs/shots/cli-output-narrow-20261019.png`：56 列窄屏降级
- `docs/shots/cli-output-before-after-20261019.png`：同一轮对话改前/改后并排
- `docs/shots/cli-output-rich-blocks-20261019.png`：`styled_output` 富文本块改后（banner/表格/callout）

---

## 10. 已知限制（诚实清单）

1. **行号会被复制**：终端块选代码时行号栏一起选中；需要纯代码时用 `XLLY_CLI_CODE_LINES=off`。
2. **Tab 宽度**：代码里的 Tab 原样保留，终端 tab 宽度设置不同会导致对不齐；模型输出极少用 Tab。
3. **OSC 8 依赖终端**：不支持超链接的终端会显示「文字 (url)」，不会出现乱码控制序列。
4. ~~思考区代码无行号~~（v1.1 已加：思考区迷你代码块 `▸ 语言` + 3 位行号栏，见 §6.2）。
5. **TUI 富文本块只覆盖了表格**（§8.3）：`cli.tui_app` 的正文与 `data_table`
   表格已对齐本规范，`styled_output` / `render` 的 banner / kv / callout 等块在
   TUI 仍按通用工具卡展示（不摊参数、不丢内容，但不是规范排版）；
   `tui_native2` / `tui_textual` 属遗留实现，仍是旧配色。
6. **模型内容里的控制字符会被清理**（ESC 等），防止它把工具输出里的 ANSI 注入终端状态。
7. **颜色语义受终端主题影响**：浅色主题下 `text` 与背景对比度会下降；建议深色主题，或 `XLLY_CLI_COLOR=16` 用系统调色板。

---

## 11. 变更记录

| 版本 | 日期 | 变更 |
| --- | --- | --- |
| v1.0 | 2026-10-19 | 首版：角色调色板（44 角色）、字形双编码、栅格与字符串模板、正文/代码块/表格渲染、无色与 ASCII 降级、行式 CLI 接线、4 套回归 + 设计演示 + 视觉基线 |
| v1.1 | 2026-10-19 | 思考区：代码迷你代码块（▸ 语言 + 行号 + muted 语法色）、短行智能合并、阶段要点项目符号；工具区：调用行类别色 + 结果卡（⎿ 成败/耗时/规模 + │ 轨道正文 + 错误首行红 + 折行续轨道）、命中文件/无输出/截断提示；**富文本块**（styled_output/render/data_table）接 `blocks_render`：banner 去 `████` 大帽、表格/kv/callout 统一轨道与角色色；新增 `cli/tool_render.py` / `cli/blocks_render.py` 与 3 套回归 |
