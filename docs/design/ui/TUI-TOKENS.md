# TUI 设计令牌（R136.87 / T629–T633）

> 事实源：`xlly_harness/cli/theme_tokens.py`（v1.0）。
> 本页是 token 的**人读索引**；机器可读的唯一真值在代码里，二者冲突以代码 + 测试为准。

## 1. 定位与边界

- **唯一 token 源**：颜色、间距、边框、图标的第一手定义只写在这里。
- **本轮只建源**：`ui_spec.py` / `color.py` / `tui_icons.py` / `tui_roles.py`
  以及全部 `cli/tui_*.py` 未改动，接线由后续批次做。
- **旧值必须显形**：`from_legacy()` 把旧常量与本表逐项比对，差异作为数据
  返回，禁止"看起来一样就静默对齐"。

## 2. API 速查

| 入口 | 返回 | 用途 |
|---|---|---|
| `ROLE_TOKENS` / `ROLE_NAMES` | 13 条记录 | 语义角色 |
| `SPACING_SCALE` | `(0,1,2,3,4,6,8)` | 唯一合法间距刻度 |
| `BORDER_STYLES` | `ascii` / `unicode` | 每套 8 槽位 |
| `ICON_TOKENS` | 19 条记录 | 每角色 ascii + unicode |
| `role_value(name)` | `#RRGGBB` | 未知角色抛 `KeyError` |
| `space_value(step)` | `int` | 非刻度抛 `KeyError` |
| `border_chars(style)` | 8 槽副本 | 未知样式抛 `KeyError` |
| `icon_pair(name)` | `(unicode, ascii)` | 未知角色抛 `KeyError` |
| `default_theme()` | 深拷贝 | 测试注入用，不污染常量 |
| `validate(theme=None)` | 问题列表 | `[]` 即合法 |
| `from_legacy()` | 对照表 + 统计 | 见第 6 节 |

## 3. 语义角色（13）

| token | 值 | 用途 |
|---|---|---|
| `text` | `#D8E8F2` | 正文常规前景 |
| `text_dim` | `#93A1B5` | 次要信息（三级文字第二级） |
| `muted` | `#6F8198` | 提示/占位（三级文字第三级） |
| `ok` | `#6EE7A0` | 成功（颜色 + ✓ 双编码） |
| `warn` | `#FFC46B` | 警告（颜色 + ▲ 双编码） |
| `error` | `#FF7A85` | 错误（颜色 + ✗ 双编码） |
| `info` | `#7CC4FF` | 信息 |
| `link` | `#79C0FF` | 链接/可点击路径 |
| `selected` | `#8F4A0C` | 选中行背景（只换底，不换前景） |
| `focus` | `#4D4D4D` | 聚焦/悬停底候选（运行期按前景亮度挑） |
| `border` | `#566980` | 框线/分隔线 |
| `surface` | `#1B222C` | 面板层背景 |
| `surface_alt` | `#283341` | 浮起层背景 |

## 4. 间距刻度（7）

`0 / 1 / 2 / 3 / 4 / 6 / 8`。**padding / margin 只能取这七档**；
新代码写 `5`、`7`、`10` 属于违规，`validate()` 会以
`spacing.off_scale` 点名。

## 5. 边框与图标

边框槽位固定顺序：`tl, tr, bl, br, top, bottom, left, right`。

| 样式 | tl | tr | bl | br | top | bottom | left | right |
|---|---|---|---|---|---|---|---|---|
| ascii | `+` | `+` | `+` | `+` | `-` | `-` | `\|` | `\|` |
| unicode | `╭` | `╮` | `╰` | `╯` | `─` | `─` | `│` | `│` |

图标（全量 `name: unicode / ascii`）：
`ok: ✓/+`、`warn: ▲/!`、`error: ✗/x`、`info: ·/.`、`bullet: •/-`、
`arrow: →/->`、`quote: ▎/|`、`rail: ▌/|`、`tool: ●/*`、`result: ⎿/->`、
`ellipsis: …/...`、`focus: ▸/>`、`user: △/^`、`assistant: ■/#`、
`thinking: ◇/o`、`plan: ◆/*`、`approval: ?/?`、`diff_add: +/+`、`diff_del: -/-`。
ASCII 版必须纯 ASCII（`icon.ascii` 守卫）。

## 6. 旧值对照结论

样本 **41 / 41** 全覆盖（13 角色 + 7 间距 + 2 边框 + 19 图标）。

- 一致 **32**；
- 不一致 **2**（值级，见下）；
- 新增 **7**（无旧常量，`from_legacy()` 逐条写明原因）；
- 另发现语义级冲突 **1**（`muted` 别名层级）。

值级不一致（保留差异，不静默对齐）：

| token | 新值 | 旧值 | 旧来源 | 说明 |
|---|---|---|---|---|
| `icon.error` | `✗` | `×` | `tui_icons.py:39` | `ui_glyph.GLYPHS['cross']` 用 `✗`（:35）；`tui_icons` 为 GBK 可编码用 `×`。ASCII 降级 `x` 覆盖两种编码 |
| `icon.result` | `⎿` | `├` | `tui_icons.py:36` | `ui_glyph.GLYPHS['result']` 用 `⎿`（:32）。统一取 `⎿`，ASCII 降级 `->` |

语义级冲突：`ui_spec.ALIASES['muted']` 指向 `text.dim`（`#93A1B5`），
而本表 `muted` 取 `text.faint`（`#6F8198`），用于三级文字的最弱一档。
在接线批次里，任何走旧别名 `muted` 的调用点都会比新 token 亮一档，
必须逐点替换，不能只改别名表。

## 7. `validate()` 契约

| code | 触发条件 | `name` 指向 |
|---|---|---|
| `token.duplicate` | 同名 token 重复定义 | 重复的名字 |
| `token.unnamed` | 空名 token | 所属分组 |
| `role.color` | 非 `#RRGGBB` | 角色名 |
| `role.usage` / `icon.usage` | 缺用途说明 | 角色名 |
| `spacing.off_scale` | 值不在刻度 | `space.<n>` |
| `spacing.name_mismatch` | 名与值不一致 | `space.<n>` |
| `border.char_count` | 槽位数 ≠ 8 或缺槽位 | `border.<style>` |
| `border.char_width` | 槽位不是单字符 | `border.<style>` |
| `icon.missing_variant` | ascii/unicode 缺一 | `icon.<role>` |
| `icon.ascii` | ascii 版含非 ASCII | `icon.<role>` |
| `icon.missing_role` | 必需角色被删 | `icon.<role>` |

所有问题项都是 `{"code", "name", "detail"}`；`name` 必须能定位到具体 token。

## 8. 使用规则

1. 新代码取色只走 `role_value()`，不得再写 `"#RRGGBB"` 字面量；
2. 间距只走刻度，边框只走 `border_chars()`，图标只走 `icon_pair()`；
3. 增删 token 必须同步：本文件、`from_legacy()` 绑定（含文件 + 符号名）、
   `tests/theme_tokens_test.py`、`tests/ui_tokens_doc_test.py`；
4. 旧模块接线完成前，`from_legacy()` 的差异条目就是接线批次的待办清单。
