# TUI 重做设计（v2）—— 参考 opencode 的终端界面

> 状态：**设计定稿 + 渲染核心 + 交互层已落地**（`cli/tui_app.py`、`cli/tui_loop.py`），
> `xlly.bat tui` / `xlly.sh tui` 已接 v2，旧版保留回退。真终端手测未做（见§七）。
> 视觉基线见 `docs/shots/tui-20261020/`。
> 日期：2026-10-20。依据：本机 opencode 1.19.3 + 官方文档（见文末链接）。

## 一、为什么要重做（旧 `tui_native2` 的问题）

用户实测截图（旧版）暴露的是**结构问题**，不是配色问题：

1. **巨型 ASCII logo + 右侧三块常驻面板（Plan / Todos / Tasks）+ 统计框**
   吃掉了大半个屏幕；对话只剩中间一条窄列，而三块面板在大多数时间显示
   “No active plan / No active tasks”——常驻信息为零，空间成本却是满的。
2. **对话模型是 `(color_tag, text)` 平铺**：没有消息块边界、没有 Markdown
   渲染、没有工具卡、没有折叠、没有状态行语义；长对话和代码块糊成一片。
3. **几乎没有交互层**：没有命令面板、没有会话/模型选择对话框、没有 leader
   快捷键、输入框永远一行、没有滚动回看结构。
4. **只有 Windows 输入**（直接 `import msvcrt`），Termux/Linux 起不来。

## 二、opencode 的做法（本机安装版 + 官方文档）

opencode 的 TUI（Go + bubbletea）给的核心答案：

- **全屏、无边框、一条对话主列**：没有 logo、没有常驻侧栏；屏幕几乎全部给
  对话与输入。辅助信息内联进消息（工具卡、折叠的 thinking），需要时开对话框。
- **底部多行编辑器**：Enter 发送、Ctrl+J 换行；输入框随内容长高（有上限）；
  输入区下面是**一行状态栏**（模型/用量/提示）。
- **操作全部走对话框**：斜杠命令 `/`、设置中心 `ctrl+p`、会话 `ctrl+x l`、
  模型 `ctrl+x m`、主题 `ctrl+x t`、帮助；`ctrl+x` 是 leader 键（2000ms 超时）。
- **消息内联工具执行**：工具调用 + 结果卡紧贴对话，`/details`（或键位）开关
  详情；thinking 块可整体显示/隐藏（`/thinking`）。
- **输入侧的自然语言入口**：`@` 引用文件（模糊搜索）、`!` 跑 shell、
  `/` 斜杠命令；Esc 中断当前回合；历史上下键；分页/半页滚动。
- **主题/宽度/降级**：主题可换；窄终端自动降级（diff 用 stacked 布局）。

参考：
- TUI 文档 <https://opencode.ai/docs/tui/>
- 键位文档 <https://opencode.ai/docs/keybinds/>

## 三、XLLY TUI v2 设计

### 3.1 布局（已对齐 opencode 实机截图）

```
                                                                          ← 无 header
  ▌ 把 README 里的错别字改掉                                               ← 用户消息（左竖轨）
  ┆ 思考 2.4s · 1 行 · ctrl+t 展开
  ● read_file(path=README.md)
    ⎿ read_file · 成功 · 0.4s · 3 行
    │ # XLLY 可移动 Agent
  看完了，找到 3 处错别字……                                            ← 正文（无轨道）
  ■ Build · DeepSeek-V4.1-Flash · 1.6s                                   ← 元信息行
  ● edit_file(path=README.md)
    ⎿ edit_file · 失败 · 1.1s · 3 行
──────────────────────────────────────────────────────────────────────────
▌ 输入消息…                                        composer（左竖轨 + 框内状态行）
▌ Build · DeepSeek-V4.1-Flash
C:\path\to\project                               12.8k tok  82%  / 命令 · ctrl+p 设置   ← footer
```

- **没有 header**：信息收进 composer 框内状态行（`Build · 模型`）与底部 footer
  （左 cwd、右 tokens/缓存/提示），与 opencode 一致。
- **composer**：左侧竖轨贯穿输入行与状态行（颜色跟随模式：normal 蓝 / shell 青）；
  多行输入框长高；敲 `/` 时输入框**就是斜杠命令的筛选框**（`/ <过滤词>` 逐字过滤，
  Enter 执行），命令列表走整屏圆角面板（163 条，带 `2/163` 计数与提示行）。
- **footer**：左 cwd、右 `tokens · 缓存% · / 命令 · ctrl+p 设置`，回看/排队时
  追加提示（窄屏 < 80 列收起提示，优先保留 cwd/占用条/上下文）。
- **欢迎屏**：XLLY 渐变字标居中 + 定位文案 + 提示行（输入框仍在底部；opencode
  空态把输入框放屏幕中部，是本项目已知偏差，见§七）。
- 侧栏（Ctrl+X B）在右侧：Context（tokens/缓存/花费）+ 计划/任务/队列 + 版本号；
  宽度 42（≥120 列时），宽屏默认展开，手动切换后记住用户选择。

### 3.2 状态与组件

| 状态 | 内容 |
|---|---|
| 欢迎屏 | 小字标 + 版本/模型/会话 + 三条提示（/help、@ 文件、ctrl+p）+ 最近会话 |
| 对话 | 用户块（`▌ 你`）/ 助手正文（Markdown，沿用 CLI v1.1 的 `body_render`）/ 思考块（折叠）/ 工具卡（`tool_render`，可展开）/ 提示与错误行 |
| 流式 | 助手正文增量 + 底部状态行 `◐ 思考中 3s · 第 2 步 · 推理 1.2K 字 · 正文 30 字 · 1s 前有更新 · ≈48 tok/s`（tok/s 是按已收字符估算的当前速率，排在行尾；2.5s 没有新内容就隐藏这格） |
| 对话框 | 命令面板 / 会话 / 模型 / 帮助：居中圆角框，上下边框等宽，选中行 `▌` |
| 权限确认 | 下一轮：对话区替换为 y/n 确认框（审批来自服务端 ask/approve 事件） |

### 3.3 键位（对齐 opencode 的习惯，做减法）

| 键 | 作用 |
|---|---|
| Enter | 发送 |
| Ctrl+J | 换行（Windows 终端拿不到 Shift+Enter，先给可用的替代） |
| Esc | 中断当前回合 / 关闭对话框 |
| Ctrl+C | 清空输入（空输入时连按两次退出） |
| Ctrl+P | 设置中心（会话 / 模型 / 显示 / 权限 34 项） |
| `/` | 斜杠命令面板（164 条；输入即筛，Enter 执行） |
| Ctrl+X L / M / T / B | 会话 / 模型 / 展开思考 / 侧栏（leader 机制） |
| Ctrl+T / Ctrl+O | 折叠/展开思考 · 工具详情 |
| PgUp / PgDn | 对话滚动 |
| 鼠标滚轮 | 对话滚动（3 行/格，到底自动跟随）；停在右侧栏上则单独滚侧栏 |
| 点击 Thought / 工具行 | 展开 / 收起该块（单块；Ctrl+T/O 仍是全局） |
| Tab | 斜杠命令 / `@` 文件补全 |
| ↑ / ↓ | 输入历史（输入框为空时） |

`ctrl+x` leader：2 秒内再按第二个键；超时视为取消（opencode 默认 2000ms）。

### 3.4 视觉规范（不另起炉灶）

- 颜色、角色、字形、宽度**全部复用** `cli/ui_spec.py`（真彩/256/16/无色四档，
  CJK=2 列），不写颜色字面量；
- 正文渲染复用 `cli/body_render.py`（与 CLI v1.1 同一套 Markdown 排版）；
- 工具卡复用 `cli/tool_render.py`（调用行 + 结果卡 + 轨道 + 折叠提示）；
  例外：`data_table` 的结构转换走 `tools/dataviz.present`、栅格排版走
  `body_render.render_table`（与 CLI 的 `blocks_render` 同一套，见 §七）；
- 结论：**TUI 与 CLI 是同一套输出规范的两个壳**，差异只在布局与交互。

## 四、当前实现（两轮累计）

**渲染核心** `xlly_harness/cli/tui_app.py`：
- `Msg` / `State` 数据模型；纯函数渲染（header / 对话 / composer / 状态栏 /
  欢迎屏 / 对话框），复用 `ui_spec` / `body_render` / `tool_render`；
- 6 个 mock 状态 + `--mock --cols --rows --out` 离线出帧；`composer_cursor()`
  给真终端定位光标。

**交互层** `xlly_harness/cli/tui_loop.py`：
- `Terminal`：备用屏幕、差分帧、尺寸、光标；Windows `msvcrt` / POSIX `termios` 双实现；
- `App`：输入编辑（复用 `lineedit`）、多行输入（Ctrl+J）、提交、中断（Esc）、
  命令面板（Ctrl+P）、leader（Ctrl+X：l 会话 / ? 帮助 / t 思考 / o 工具 / q 退出）、
  会话对话框、滚动（PgUp/PgDn）、折叠（Ctrl+T/O）、斜杠命令复用 `slash_commands`
  （本地执行，不发给模型）、Ctrl+C 清空/连按退出、Ctrl+D 退出；
- **模型选择**（Ctrl+X M / 命令面板）：数据取服务端 `/v1/models`（内置目录 +
  联网快照 + 自定义），列表带厂商与上下文窗口，可输入筛选；切换走本地
  `/models use` + 服务端 `/v1/web/config/reload`（本地数据根时才成立，见§七）。
- **@ 文件引用**：输入 `@` 即打开文件对话框（当前目录相对路径，跳过
  `.git`/`node_modules`/`__pycache__` 等，上限 4000 条），可筛选，Enter 在光标处
  插入 `@相对路径 `（句中 `@` 也能替换到正确位置）。
- **侧栏（Ctrl+X B）**：右侧 22–30 列只读面板，展示「计划（goal/steps）/
  任务 / 队列 / 活动」，数据来自 `/v1/plan/pending`、`/v1/tasks`、`/v1/queue`；
  开关时立刻拉一次，开着时随 5s 状态轮询刷新；窄屏（<76 列）自动隐藏。
  **侧栏自身可滚动**：内容超出可视高度时，把鼠标滚轮停在右侧栏上即可单独滚动
  侧栏（标题固定、版本号钉底、未到底显示「▾ 更多 N」）；滚轮在左侧对话区则照常
  滚对话。状态 `sidebar_top`，由 `sidebar_lines`/`sidebar_max_top` 驱动。
  **侧栏条目可点击**：点计划/任务/队列/活动条目弹全文详情对话框（行内文本被
  截断时弹完整原文，Enter 复制全文、Esc 关闭）；点侧栏其余位置只吞掉点击，
  不会落到左侧对话行映射（此前点侧栏会误展开/收起左侧的工具/思考块）。
- **滚动（视口 + 跟随）**：`follow`/`view_top` 两个状态；PgUp/PgDn 按页移动视口，
  滚到底自动恢复跟随（新内容不会把正在回看的视口顶走）；Ctrl+G 跳到最上面，
  Esc 从回看状态回到底部；状态栏显示「↑ 回看中」。
- **折叠（全局开关）**：Ctrl+T 展开/收起所有思考块（流式思考自动展开、结束后按开关）、
  Ctrl+O 展开/收起工具结果详情；不再是"只 toggle 最后一块"。
- **对话框（会话/模型/文件）**：居中圆角框、顶部标题右侧 `esc`、可输入筛选
  （会话列表也支持），选中行整行橙底 + 深色字（opencode 同款），列表随选中项
  滚动窗口、筛选行右侧显示「50/100」位置，框下给键位提示。
- **回合中插话**：回合运行中按 Enter 不再新开回合，而是 `client.steer(turn_id, text)`
  插进当前回合（提示「↳ 已插话」）；插不进去时自动**排队**，回合结束后按序自动发出
  （状态栏显示「N 排队」）。斜杠命令仍走本地命令层。
- **粘贴（Ctrl+V）**：Windows 走 Win32 剪贴板；Termux/Wayland/X11/macOS 依次试
  `termux-clipboard-get` / `wl-paste` / `xclip` / `pbpaste`（全部 2s 超时）；
  多行粘贴会按行写进输入框（输入框随之长高）。
- 后端：`cli/session.connect` + `client.api` 的 chat/stream/interrupt；
  事件线程写入队列，主线程消费（不给状态机引入并发写）。

**openCode 源码对照（本机装的是 1.19.3，仓库 `anomalyco/opencode` dev，TUI 在
`packages/tui`）**：
- `src/routes/session/message-parts.tsx`：工具是**单行内联行**（`INLINE_TOOL_ICON_WIDTH=2`、
  整行 `paddingLeft=3`、展开详情再缩进一个 icon 宽）；思考头是 `Thought: 摘要 · 时长`
  （warning 色，收起单行、展开正文带左框）；助手正文 `paddingLeft=3`。
- `src/routes/session/index.tsx`：工具 icon 表（read `→` / write `←` / glob·grep `✱` /
  webfetch `%` / websearch `◈` / shell `$`）；用户消息左框 + raised 底色；
  工具错误在下一行缩进显示。
- `src/component/prompt/metadata.tsx`：composer 元信息行是 `agent · model provider · variant`，
  窄屏按宽度逐级降级。
- `src/ui/layout.ts` + `src/component/session-frame.tsx`：`SESSION_SIDEBAR_WIDTH = 42`，
  侧栏在 `width - tabs > 120` 时默认 auto 显示，可手动开关。
- `src/component/logo.tsx` + `src/logo.ts`：4 行半块字符字标（不是整幅 banner）。
- `src/ui/dialog-select.tsx`：筛选用 fuzzysort（keys=title/category/searchText，
  命令面板 threshold=0.7），是子序列匹配 + 打分排序，不是子串包含。
- `src/config/keybind.ts`：`app.exit = ctrl+c,ctrl+d,<leader>q`；`messages.copy =
  <leader>y`；`session.sidebar.toggle = <leader>b`；`composer.shell.up/down` 翻 shell 历史。
- `src/component/prompt/index.tsx`：占位符是 `Ask anything… "<示例>"`（示例轮换）；
  输入区有 raised 底色；footer 显示 `directory:branch`；**shell 模式**：空输入、
  光标在 0 时按 `!` 进入，Esc / 空输入退格 / 空输入 ctrl+c 退出，元信息行显示 `Shell`，
  占位符 `Run a command… "<示例>"`，执行结果用 ShellDisplay（`$ cmd` + 缩进输出）。

本轮照源码改掉的：工具卡 → **单行内联工具行**（`→ 读取 path · N 行` / `← 修改 path · 失败`）；
思考头 → `+ Thought: 首句摘要 · 时长`，展开后缩进正文；助手正文缩进 3；侧栏宽 42（≥120 列）
且宽屏自动显示（用户手动切过后不再自动）；筛选从子串包含改成 **fuzzy 子序列打分排序**；
占位符改成轮换示例（`输入消息… “修一下失败的测试”`）并给输入区加 surface 底色；
footer 显示 `cwd:git 分支`（启动时探测，失败则只显示 cwd）；**shell 模式**：`!` 进入、
Esc/退格退出，提交走本地 `subprocess(shell=True, timeout=30)`，结果以 `$ cmd` + 缩进输出
追加为 shell 块（输出截断 12 行）；shell 模式 ↑/↓ 翻命令历史；`<leader>q` 退出、
`<leader>y` 复制最后一条助手消息（Win32/termux/wl-copy/xclip/pbcopy 写剪贴板）、
`<leader>Y` 复制**任意一条**消息（弹列表挑一条，支持输入筛选，Enter 即复制全文）、
`/copy`（无参弹列表挑一条）/ `/copy N`（复制第 N 条）。**剪贴板写入带 OSC 52 兜底**
（`\x1b]52;c;<base64>\x07`，远端/SSH/tmux·allow-passthrough/kitty/iTerm2/Ghostty/
Windows Terminal 都认），本地剪贴板命令拿不到数据时也能把字送进本地剪贴板——
与 opencode 的 copy-on-select 同一机制，保证"任何环境都能复制"。

**[2026-11-08 复制链路修复]** 四条约束已固化，改这块务必一起看：
① **复制源只取内容行**：渲染层 `_hover_overlay` 是装饰层（悬停底色 +
「复制」/「复制代码」胶囊会改显示字符串、截断正文），`_msg_lines` 才是内容。
拖选复制 / 长按选词一律走 `_viewport_lines(decorate=False)`，不许靠"复制后
删字符串"还原正文（下次加图标又会漏）。
② **无键位 motion 不是松手**：SGR 1006 在部分终端会丢按键位，一条路过的
motion 不许清掉拖选。收敛只认 release / `focus_out` / 越界 motion /
3 秒 watchdog（`_DRAG_IDLE_ABORT_S`），「鼠标移出终端不残留选区」由这三条锁住。
③ **OSC 52 不报假成功**：`write_clipboard_ex` 三态 `ok`（回读确认）/
`sent`（只发出、无法确认，i18n `msg.copy_unverified` / `code.copy_unverified`）/
`failed`；`TuiClipboard.copy()` 只有 `ok` 才是 True。
④ **冷点胶囊可用**：命中判定从对话命中图取行归属（`_copy_pill_at` 的 `hit` /
`idx`），不依赖上一次悬停留下的 `_conv_hover`；未悬停直接点也能复制。
回归：`tests/tui_copy_clean_source_test.py`、`tests/tui_drag_abort_test.py`、
`tests/tui_copy_osc52_test.py`、`tests/tui_code_block_copy_test.py`。

**布局规范（2026-10-20 按用户反馈重构）**：所有块共用同一个内容左缘；composer 竖轨
紧贴输入底色块（中间不再夹裸空格），文字列 = 竖轨 + 2；光标列由同一几何计算
（`composer_layout`），渲染/光标不再各算一套；Thought 头、助手正文、工具行统一缩进 3，
展开详情缩进 5；首页快捷键行右对齐到输入框右缘而不是整屏。

**视觉（对齐 opencode 1.19.3 实机截图）**：无 header；composer 左竖轨 +
框内 `Build · 模型` 状态行；底部 footer 左 cwd / 右 tokens+提示；首页居中字标 +
居中窄输入框 + `● Tip`；命令面板是输入框上方内联列表（输入框显示 `/筛选`，
选中行整行橙底）；用户消息是 surface 实底框 + 蓝竖轨；助手正文无轨道，块后跟
`■ Build · 模型 · 时长`；侧栏会话名 + Context 段 + 版本号。

背景语义色是这轮新增的底层能力：`ui_spec.BG_ROLES`（`surface` / `sel`）+
`style(..., bg=)`，16/256/真彩/无色四档都有降级；`scripts/cli_output_preview.py`
也认识 `48/49`，所以离线帧截图能真实呈现底色，不是画上去的假高亮。

**入口**：
- `python -m xlly_harness.cli.tui_app`（无 `--mock` 时进入真实交互）；
- `xlly.bat tui` / `xlly.sh tui` 默认启动 v2；`XLLY_TUI=legacy` 强制旧版；
  v2 退出码非 0（含"非 TTY"）时自动回退旧 `tui_native2`。

## 五、测试与验证

### 5.1 离线（不依赖终端）

- `tests/tui_render_test.py`：5 尺寸 × 6 状态的帧几何 / 内容 / 对话框边框 /
  输入框多行长高；
- `tests/tui_app_test.py`：键解码（Windows/POSIX 序列）、输入编辑与多行、
  提交与事件合并、Esc 中断、命令面板、leader+会话切换、滚动、折叠、斜杠命令、
  光标位置、主循环（假终端喂键 → 画帧 → 还原）、启动器接线文本守卫；
- `static_scan_guard_test` 与 `run_quick --list --strict` 绿。

### 5.2 真终端（Windows ConPTY，可复现）

`scripts/tui_pty_smoke.py` 用本机 DSH 自带的 Electron `node-pty`（JS 在 app.asar
里、原生 .node 已解包；脚本自动抽取）起一个**真正的 ConPTY**，把 TUI 跑在 pty 里，
按真实字节喂键，并把每步整帧转储成 ANSI（可再用 `scripts/cli_output_preview.py` 出 PNG）：

```
python scripts/tui_pty_smoke.py --out docs/shots/tui-20261020/pty
```

实测通过（2026-10-19，100×30，离线模式 `XLLY_TUI_OFFLINE=1`）：
- 首帧出现（header + 欢迎/提示）；
- 真实按键 `hello` 回显；Enter 提交后出现用户块；
- Ctrl+P（0x10）打开命令面板；Esc 关闭；
- Ctrl+J（0x0A）在输入框内换行，两行都可见（输入框长高）；
- `@` 打开文件引用对话框（标题/筛选行可见）；Esc 关闭；
- Ctrl+X B 打开侧栏（「侧栏」标题可见），再按关闭；

**第二段：demo 长内容（`XLLY_TUI_DEMO=1`）——滚动与折叠**
- 首帧在底部（第 60 行可见、第 1 行不可见）；Ctrl+G 后「第 1 行」可见（回看）；
- Esc 回到底部（第 60 行重新可见）；
- Ctrl+T 后思考正文标记 `THINK-BODY-VISIBLE` 可见（真展开）；
- Ctrl+O 后工具预览末行 `预览行 12` 可见（真展开）。
- 连按两次 Ctrl+C（Windows 控制台把它变成控制事件 → Python KeyboardInterrupt，
  主循环翻译成同一个键语义）以退出码 0 正常还原屏幕。

截图证据：`docs/shots/tui-20261020/real-*.png`（由真 PTY 帧转出）。

> 这同时验掉了两个真机才会暴露的问题：Windows 的 Ctrl+C 不是字节 0x03（是控制事件），
> 以及输入框原本固定 1 行导致多行输入看不见。

## 六、下一轮路线
0. ~~视觉对齐 opencode~~（已完成两轮：无 header / composer 竖轨+状态行 / footer /
   居中字标+居中窄输入框 / 内联面板（橙底选中）/ 用户实底框 / 助手无轨+元信息行 /
   侧栏 Context+版本）。

1. **Termux/Linux 真机**：POSIX `termios` 路径尚未实跑（本机无可用 shell），
   下一步在手机/Linux 上验证按键与尺寸监听；
2. 消息队列的持久化（现在插话是 steer 进当前回合，没有"排队下一轮"）；
3. `@` 文件引用接入模型上下文（现在只是插入文本，由 agent 自己读）；
4. 鼠标滚动（可选）、图片粘贴；
5. 旧 `tui_native2` 退役（先并跑一轮，确认无回归再删）。

## 七、验收清单（能力 ↔ 证据）

| 能力 | 证据 |
|---|---|
| 布局：无 header / composer 竖轨+状态行 / footer / 侧栏 | 渲染 T1（9 个 mock × 7 种尺寸）、T6（侧栏几何）、截图 `docs/shots/tui-20261020/` |
| 首页：字标 + 居中窄输入框 + Tip；光标跟随 | 渲染 T9、T2；`composer_cursor` 单测（T9 交互层） |
| 消息：用户实底框 / 助手无轨 + 元信息行 / 思考与工具折叠 | 渲染 T2、T9；交互 T7（全局折叠）；真 PTY `real-9/10-*` |
| 内联工具行（icon 2 列 + 说明 + 行数/失败；展开缩进 5） | 渲染 T2（`→ 读取` / `← 修改 · 失败`）、T9；截图 `tui-chat.png` |
| `data_table` 画真表格（不再 dump columns/rows 参数；展开/折叠一致） | `tests/tui_data_table_render_test.py` T1-T5（帧内无 JSON、5 档宽度、title/footer/limit）；`tests/tui_table_render_test.py`（收列宽/单元格折行/对齐/显式换行） |
| 同一 args 的表格在 CLI 与 TUI 逐行一致 | `tests/tui_data_table_render_test.py` T13（两边都走 `tools.dataviz.present`） |
| `data_table` 会话导出落成 Markdown 表格 | `tests/tui_data_table_render_test.py` T11-T12 |
| `Thought: 摘要 · 时长` 思考头（首句摘要） | 交互 T7；截图 `real-9-fold-thinking.png` |
| fuzzy 筛选（子序列 + 打分排序，等价 fuzzysort） | 交互 T21（`tapy` → tui_app.py）；渲染 T2 |
| 轮换示例占位 / composer 底色 / footer `cwd:branch` | 渲染 T11；交互 T21（示例轮换） |
| shell 模式（! / 本地执行 / Esc 退出 / `$ cmd` 输出） | 交互 T22；渲染 T12；真 PTY `real-11-shell.png` |
| `<leader>q` 退出 / `<leader>y` 复制消息 / shell ↑↓ 历史 | 交互 T23；真 PTY 用 leader q 退出验退出码 |
| 命令面板：内联列表 / `/筛选` / 整行橙底 | 渲染 T2、T9；真 PTY `real-4-palette` |
| 弹框：标题 esc / 会话可筛选 / 整行橙底 / 长列表滚动 | 渲染 T3、T4、T10；交互 T5、T13、T19、T20 |
| 键盘：Enter/Ctrl+J/Esc/Ctrl+P/Leader/Ctrl+T/O/PgUp/PgDn/Ctrl+G/Tab/@/Ctrl+V | 交互 T1-T4、T7-T9、T17；PTY 全部键位步骤 |
| 滚动：视口 + 跟随、回看提示、底部自动跟随 | 交互 T7（follow/view_top）、渲染 T8；PTY demo `scrollTop/backBottom` |
| 回合中插话 / 排队；粘贴 | 交互 T16、T17、T18；粘贴只单测（PTY 不碰用户剪贴板） |
| 侧栏：Context / 计划 / 任务 / 队列 / 版本 | 交互 T15、渲染 T6；PTY `real-6-sidebar` |
| 真终端：按键/流式/退出码/屏幕还原 | `scripts/tui_pty_smoke.py` 两段（主流程 + demo） |
| 鼠标：滚轮滚动 / 点击 Thought、工具行展开 | 交互 T24（SGR 解码 + 命中）；真 PTY `real-12-wheel/13-click-think` |
| 布局规范：竖轨贴框 / 光标与文字同列 / 缩进统一 | 渲染 T13 |
| 离线帧截图 | `--mock` 9 个状态 + `docs/shots/tui-20261020/*.png` |
| 静态守卫 / 注册 | `tests/static_scan_guard_test.py`、`tests/run_quick.py --list --strict` |

## 七、未做 / 边界（如实）

- Windows 真终端（ConPTY）已验证；**Termux/Linux 未验**（POSIX 输入层只做了
  字节解码与 raw mode）。
- 模型切换依赖「客户端和服务器共用同一数据根」（本地使用成立）；
  连远端 `XLLY_SERVER` 时会写到本机配置、对远端无效 —— 远端需走服务端接口，未做。
- 侧栏数据是轮询（5s）而非事件推送；侧栏宽度固定档位，不可拖拽。
- 鼠标：Windows 用 VT 输入模式（`ENABLE_VIRTUAL_TERMINAL_INPUT` + 后台 ReadFile 线程）
  解析 SGR 序列；若控制台不支持 VT 输入则自动退回 msvcrt，此时**没有鼠标**（键盘照常）。
  终端本身需支持 SGR 鼠标（Windows Terminal / 现代 conhost；老 cmd 窗口可能不转发）。
- shell 子进程会改控制台输入模式，已在其返回后重新打开 VT 输入；否则后续鼠标会失效。
- 外部编辑器、图片粘贴尚未接；粘贴只取纯文本。
- `styled_output` / `render` 的**非表格**块（banner / kv / callout / gauge …）在
  TUI 仍按通用工具卡展示（会摊参数）；`data_table` 已画真表格，其余块按同法
  接 `blocks_render` 是后续工作（`CLI-OUTPUT-SPEC.md` §10 已如实记录）。
- shell 模式命令 30s 超时、输出只留前 12 行；`!` 需要输入框为空且光标在 0（同 opencode），
  不支持多行命令编辑。
- Ctrl+C 语义有意保留 XLLY 习惯（先清空、1.5s 内再按退出），opencode 是直接退出。
- 首页字标复用 CLI 渐变 banner（6 行），opencode 是 4 行半块字标（本品牌用自己的 banner）；
- 工具行只做了单行/展开两级，没有 opencode 的鼠标悬浮、折叠阈值和输出截断策略；
  侧栏暂未接 LSP 状态（我们没跑 LSP），以计划/任务/队列代替。
- 真 PTY 里 PgUp/PgDn 没能覆盖：ConPTY 输入是 VT 序列，而 Windows 侧按键走
  `msvcrt` 扩展码路径；滚动用 Ctrl+G/Esc 做了真机验证，PgUp/PgDn 由单测覆盖。
- 真 PTY 测试依赖本机 DSH 安装提供 node-pty；没装时会 SKIP 而不是假装通过。
