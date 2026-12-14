# XLLY TUI 用户视角测试记录

目标：像用户一样真跑（真启动器 / 真后端 / 真模型 / 真终端），找问题 → 计划 → 开发 → 再找问题。

验证方式：本机真 ConPTY + 真实 `xlly.bat tui`（真实 data/ 配置，DeepSeek-V4.1-Flash），
截帧存在 `docs/shots/tui-20261020/user-*.png`。

## 第 1 轮（2026-10-20）

### 实测流程

1. `启动-Windows.bat` / `xlly.bat tui` 启动 → 进入欢迎屏；
2. 输入中文「你好，做个自我介绍」→ Enter → 真实模型回合；
3. 观察首帧、输入回显、流式回复、工具行、footer。

### 发现的问题与处理

| # | 现象 | 根因 | 状态 |
|---|---|---|---|
| 1 | 双击/命令行 `tui` 直接闪退，报「系统找不到指定的批处理标签 - tui」 | `xlly.bat` 漏写 `:tui` 标签（goto 悬空） | 已修（`8cbaf0055`），T12 加标签完整性断言防回归 |
| 2 | 中文输入打不进去（界面无回显，英文正常） | VT 输入模式下控制台输入字节按 **CP=936(GBK)** 编码，解码器按 UTF-8 解失败后缓冲区卡死 | 已修：进入 TUI 设 `SetConsoleCP(65001)`，退出恢复；解码器按单一编码严格解码（不再用 GBK 兜底吞 UTF-8） |
| 3 | 中文能显示但变成「浣犲ソ」乱码 | UTF-8 三字节字符前两字节恰好是合法 GBK 双字节，旧解码器提前按 GBK 解 | 已修：`_decode_mb` 严格按会话编码解，坏字节只丢 1 个不堵死 |
| 4 | footer 显示 `2740.1K tok`（超过模型 1M 上下文，明显不对） | 取了 `/v1/status.tokens` 的**累计计费用量**（prompt+completion，跨 49 次调用） | 已修：改用 `/v1/status.ctx.chars/ratio` 显示「113.8K 字符 · 上下文 18%」；无 ctx 时退回 tokens |
| 5 | 首屏/输入区观感：竖轨与输入框有缝、光标偏左、缩进不齐 | 渲染和光标各自算几何；composer 竖轨后多一个裸空格 | 已修（`23063a507`）：竖轨贴框、光标与文字同列、Thought/正文/工具统一缩进 3 |

### 实测结果（修复后）

- 启动到欢迎屏约 **0.6s**；
- 中文输入正常回显；真实回合 **7.5s / 11.8s** 两种一次成功；
- 回复含 Thought 头、正文、内联工具行（`$ cmd` / `◇ tool`）、`■ Build · 模型 · 7.4s`；
- footer：`E:\...\xlly-harness:feature/uia-recording    113.8K 字符 · 上下文 18%  ctrl+p 命令`；
- 退出：`Ctrl+X Q` 正常还原屏幕，退出码 0。

### 下一轮要测/要修

1. **串流期间**：逐字渲染、Esc 中断、中断后状态栏/提示是否正确；
2. **弹框实测**：会话列表（真实 3 个工作区/多会话）、模型切换（真实 /v1/models）、`@` 文件；
3. **侧栏**：宽终端自动展开时的布局、计划/任务/队列真实数据；
4. **长输出/代码块/表格**：真实工具输出下的折行、折叠、滚动；
5. **错误路径**：后端未启动、无 API key、断网、模型 401 时的用户提示是否可理解；
6. **性能**：长会话滚动/输入延迟；窗口 resize。

## 第 2 轮（2026-10-20）

### 实测流程

1. 真实启动 → 发一条会触发思考+长回复的中文消息 → 串流中按 **Esc 中断**；
2. 中断后继续输入；再打开会话列表、模型列表、`@` 文件三个真实弹框；
3. 终端 resize 到 140×34（宽屏）再缩到 80×24；
4. 另一路：`XLLY_SERVER` 指向不可达地址启动，看错误提示与重连入口。

### 发现的问题与处理

| # | 现象 | 根因 | 状态 |
|---|---|---|---|
| 1 | 中断后对话里冒出十几条 `+ Thought: 不` / `接` / `参数` 碎片 | 中断时 `streaming=False`，服务端迟到的 reasoning 分片每条都新建思考块 | 已修：reasoning 按「当前回合」合流（`_turn_reasoning`），正文/工具后开新块；中断后到 `_done` 之前丢弃迟到 content/reasoning/tool 事件 |
| 2 | 后端连不上时，启动后黑屏 **~18s** 才出现提示 | `run()` 先同步 `connect()` 再进备用屏幕；显式 `XLLY_SERVER` 还白等本地 spawn 8s | 已修：先进屏画首帧（「正在连接后端…」），连接放后台线程；显式 XLLY_SERVER 不 spawn；失败提示 + `Ctrl+X R` 重连 |
| 3 | 终端拉宽到 140 列后侧栏不出现，得手动按 Ctrl+X B | 自动侧栏只在 run() 开头判断一次 | 已修：每帧按宽度自动开/关；用户手动切过后不再自动 |
| 4 | 中断后不知道还能不能继续 | —（验证项） | 实测中断 155ms 生效、提示「已中断」，之后输入正常、可继续发消息 |
| 5 | 面板/弹框是否可用 | —（验证项） | 实测：会话 41 个、模型 56 个（DeepSeek/Kimi…）、`@` 文件均正常打开，155–165ms |

### 实测结果（修复后）

- 启动到首帧 0.31s（后端不可达场景 0.8s 内出界面）；
- 串流 15–19 帧变化；Esc 中断 155ms；中断后不再出现 Thought 碎片；
- 宽屏自动出侧栏，窄屏 80 列所有行 ≤80 且不崩；
- 退出码 0；截图：`docs/shots/tui-20261020/user2-*.png`。

### 下一轮

1. 长输出/代码块/表格的真实渲染与折叠；
2. 无 key / 401 / 断网三种错误回合的提示文案；
3. 串流期间输入 steer、排队行为实测；
4. resize 极端尺寸（40×12、超宽）与性能（长会话输入延迟）；
5. leader 提示目前会作为消息留在对话里，考虑改为瞬态提示（下一轮评估）。

## 第 3 轮（2026-10-20）

### 实测流程

1. 让模型输出 Markdown 表格 + 15 行 Python 代码（真实回合 3.9s）；
2. 鼠标滚轮上翻长回答；
3. 发一个长任务，在生成中再发一句（steer 插话）；
4. 串流期间截帧看是否有「生成中」反馈；
5. 40×12 极端窗口启动（离线）看是否崩/越界。

### 结果

| 项 | 结果 |
|---|---|
| 表格渲染 | 正常（box 表格 + 表头/分隔线） |
| 代码块 | 正常（语言标签 + 行号栏 + `╰ N 行` 尾部） |
| 鼠标滚轮 | 帧变化，能回看早期内容 |
| 串流中插话 | **158ms** 出现「↳ 已插话」，回合继续（总 14.1s 完成） |
| 40×12 窗口 | 帧 12 行、最宽 40 列、不崩，退出码 0 |
| 生成中反馈 | **发现问题**：生成期间只有文字在动，没有明确状态；已修 |

### 本轮发现并修复

- **生成中没有状态提示**：composer 状态行现在显示 `Build · 模型 · 生成中…（Esc 中断）`；
  真机验证 `hasStreamingHint=true`。渲染 T16 覆盖「生成中/空闲」两态。

### 下一轮

1. 错误回合：401 / 无 key / 断网时的提示是否可理解（用临时 data 目录改 base_url 实测）；
2. 长会话（几百条消息）输入延迟与滚动性能；
3. leader 提示目前会留在对话里，考虑改为瞬态；
4. 真实终端里粘贴图片/多行粘贴、`!` shell 的实际观感。

## 第 4 轮（2026-10-20）

### 实测

1. **长会话性能**：构造 480 条消息（含思考/工具/长正文），测每帧耗时；
2. **leader 提示**：Ctrl+X 后底部提示是否还塞进对话；
3. **真实 401**：复制真实 data 到临时目录、把 api_key 换成无效值、在 8899 起隔离后端，
   TUI 指向它发消息，看错误提示是否可理解（测完杀掉临时后端）。

### 结果与修复

| 项 | 修复前 | 修复后 |
|---|---|---|
| 480 条消息每帧 | 65ms（100 列）/ 120ms（60 列） → 按键、滚动明显迟滞 | **1.7–2.1ms**（100/140 列）、**1.25ms**（60 列） |
| leader 提示 | 每次 Ctrl+X 都往对话里塞一条 notice | 改瞬态 footer 提示（2.5s 自动消失） |
| 401 错误 | 原始 JSON 整屏 + 「新加载 cli/...」内部通知混进对话 | 0.9s 出现可理解提示：`[!] 模型 API Key 无效或未配置…`；原始错误截断 180 字；hotload 内部通知不再进对话 |

- 性能实现：每条消息的显示行按「消息版本 + 宽度 + 展开/全局开关 + 流式末块」缓存，
  只有变化的消息重排；流式末块每帧仍实时重排。
- 真实 401 验证：临时目录 + 无效 key + 隔离端口 8899，错误 0.9s 显示，退出正常。

### 下一轮

1. 断网（base_url 不可达）真实回合的提示；
2. 长会话在真终端里的实际按键延迟（PTY 计时）；
3. 继续测 CLI / Web 入口的用户路径（目标不只 TUI）。

## 第 5 轮（2026-10-20）

### 实测

1. **断网真实回合**：临时 data 目录把 `[openai].base_url` 改成 `http://127.0.0.1:1/v1`，
   8898 起隔离后端，TUI 指向它发消息；
2. **CLI 用户路径**：`xlly.bat --version/version/help/sessions/zzz-unknown`；
3. 复查中文输入（PTY 冒烟加断言）。

### 结果

| 项 | 结果 |
|---|---|
| 断网错误 | 9.9s 后出现 `x [!] 连不上模型 API（网络或 base_url 不通）：检查网络/代理与 [openai].base_url`，等待期间显示「生成中…（Esc 中断）」 |
| CLI 版本/帮助/会话 | 正常；`sessions` 列出 41 个会话；未知命令退出码 1 + 用法（管道里 GBK 乱码属 PowerShell 解码，正常 cmd 窗口显示正常） |
| 中文输入 | PTY 断言通过（cp936 严格解码） |

### 本轮发现并修复

1. **`xlly help` 里没有 `tui`**：用户从帮助里看不到全屏 TUI 入口。
   → `entry.py` 的 COMMANDS 与 `help_text.py` 都补上 `xlly tui`，实测输出已出现。
2. **TUI 改全局控制台 CP 有副作用**：之前进入 TUI 会 `SetConsoleCP(65001)`，正常退出会恢复，
   但异常退出（崩溃/被杀）后 CP 留在 65001，批处理里的 GBK 文本就变乱码。
   → 不再改全局 CP，只读 `GetConsoleCP()` 选择输入解码（cp936/utf-8）；PTY 中文输入回归已加入 `tui_pty_smoke.py`。

### 下一轮

1. `xlly sessions` 列表只有名字+条数（无时间/排序），评估按最近活动排序；
2. CLI `run` 非交互路径的用户体验（流式、--json、退出码）；
3. Web 入口是否可达、首屏是否正常。

## 第 6 轮（2026-10-20，CLI/Web 入口）

### 实测

1. `xlly.bat run -p "只回答：1+1=2"`、`run --json -p "只回答：OK"`、`run`（无提示词）；
2. `xlly.bat zzz-unknown` 未知命令；
3. 直接启动 `xlly-saas/gateway/xlly-gateway.exe`（8780），抓首页与静态资源，测完关掉。

### 结果

| 项 | 结果 |
|---|---|
| `run -p` | 2.2s，stdout 只有 `1+1=2`，退出码 0 |
| `run --json` | 合法 JSON（ok/session/turn_id/text/elapsed_ms/usage），退出码 0 |
| `run` 无提示词 | 用法 1 行 + 退出码 **2**（修复后 0.2s 返回） |
| 未知命令 | 用法 + 退出码 1（修复后 0s 返回） |
| Web 首屏 | `GET /` 200、标题 `XLLY · Agent 平台`、`/assets/index-*.js` 与 css 均 200；`/api/health` 401 属未登录预期 |

### 本轮发现并修复

**脚本化调用被 "Press any key to continue" 卡住**：`xlly.bat` 的 `:after` 对所有非零退出都 `pause`，
`xlly run`（缺参数）、未知命令、CI 调用都会被卡住。
→ 改为只在**无参数启动**（菜单/双击）时 pause；带子命令调用保留退出码直接返回。
`launcher_cli_test.py` 加静态断言防回归；实测 `run` 缺参 0.2s 返回 rc=2、未知命令 0s 返回 rc=1。

**限制记录**：`sessions` 接口只返回 name + msgs（没有时间戳），所以 CLI 只能按名字顺序列出，
无法按最近活动排序；要改需服务端补字段。

### 下一轮

1. `xlly run` 的标准输入/管道路径与 `--resume`；
2. Web 登录后的首屏（需要 token，另起隔离实例）；
3. `sessions` 排序（若服务端能补 mtime）。

## 第 7 轮（2026-10-20，CLI 管道 + sessions 排序）

### 实测

1. `echo 只回答：PIPE | xlly.bat run --json`；
2. `xlly.bat sessions` 的实际列表顺序（41 个真实会话）。

### 结果与修复

| 项 | 结果 |
|---|---|
| stdin 管道 | 1.4s，`--json` 输出 `text: "PIPE"`、退出码 0（提示词从 stdin 读取正常） |
| sessions 顺序 | **问题**：原来按名字升序 → 最老的 `chat-0929` 在最上面，找最近会话很费劲；且看不到总数 |

修复 `xlly.bat sessions`：
- **当前会话置顶**（带 `*`）；
- `chat-MMDD-HHMM` 的按日期**倒序**（最近优先）；
- 自定义会话名（webtest/stepD 等）按名字序附后；
- 标题行加「共 N 个」。

实际输出首行变为：

```
工作区 default（当前会话 chat-1018-1544，共 41 个）
  * chat-1018-1544           335 条
    chat-1018-1138           169 条
    ...
```

`cli_run_test.py` T11 新增排序断言（当前置顶 / 最新日期在前 / 自定义名附后）；`sessions --json` 顺序同步。

### 未覆盖 / 下一轮

1. `xlly run --resume`（会切换后端当前会话，需隔离实例测，避免动用户当前会话）；
2. Web 登录后的首屏（需无头浏览器或 token 交互）；
3. `xlly run --timeout` 与中断信号。

## 第 8 轮（2026-10-20，CLI --resume / --timeout）

### 实测方式

复制真实 data 的 config/secrets/sessions/history 到临时目录，**8896 起隔离后端**，
CLI 用 `XLLY_SERVER` 指向它；测完杀临时后端，并校验用户真实
`data/sessions/_last_state.json` 未变化（结果：未变）。

### 结果

| 项 | 结果 |
|---|---|
| `run --json --resume -p "只回答：RESUME"` | rc=0，2.37s，`session=chat-1018-1544`（最近的会话），`text=RESUME` |
| `run --json --timeout 1 -p "请写一篇 800 字…"` | rc=4，**1.3s** 返回，`status=timeout`，不挂住 |
| 文本模式超时 | 修复前只有「本轮没有正文输出（timeout）」；现在补一条明确提示：`[!!] 超时：1 秒内回合没有结束（可用 --timeout 调大，或 Ctrl+C 中断）` |

`cli_run_test.py` T5 增加「超时文本提示明确」断言，全过。

### 未覆盖 / 下一轮

1. Web 登录后的首屏（需要 token 或无头浏览器；本机仅验证了未登录首屏 200）；
2. `xlly run --resume <名字>`（会建/切会话，隔离实例可测）；
3. 长时间流式输出的内存/中断稳定性。

## 第 9 轮（2026-10-20，Web 首屏 / --resume / sessions 时间）

### 实测

1. 启动 saas 网关（8780），用 **headless Edge** 真渲染首页并截图
   （`docs/shots/web-20261020/xlly-web-first-screen.png`）；
2. 隔离实例（临时 data + 8895）测 `--resume <已有名>`、`--resume <不存在名>`、之后 `--resume`；
3. `sessions` 补真实「最近活动」：服务端 `/v1/sessions` 增加 `updated`。

### 结果

| 项 | 结果 |
|---|---|
| Web 首屏 | 1280×800 真渲染：侧栏 41 个会话（带「3 分钟前/1 天前」）、当前会话、模型 V4.1-Flash、已连接、对话与输入框 chips 全部正常 |
| `--resume chat-1017-2356` | rc=0，3.4s，`session=chat-1017-2356`，隔离实例 current 切到该会话 |
| `--resume no-such-session-xyz` | rc=2（用法错误，232ms），不会悄悄新建；真实 `_last_state.json` 校验未变 |
| 之后 `--resume`（不带值） | rc=0，命中上一次用的 `chat-1017-2356` |
| sessions 时间 | 修复前只有名字+条数；现在服务端返回 `updated`（会话文件 mtime，零额外读），CLI 按最近活动排序并显示 `335 条 · 5 分钟前`，与 Web 侧栏口径一致 |

### 实现细节

- `routes_workspaces.list_sessions_api`：复用 `sessions.list_sessions_meta()` 的 mtime，
  每条会话加 `updated`（不增加文件读取）。
- `run_cmd._sessions_snapshot` 保留 `updated`；`_order_sessions` 有 `updated` 时按时间倒序，
  没有时退回名字日期启发式；显示加 `_ago()` 相对时间。
- 隔离实测：41 个会话全部带 `updated`、严格倒序、人读输出含「5 分钟前/1 天前」；
  用户真实 `_last_state.json` 未变。

### 下一轮

1. Web 控制台登录/鉴权路径（当前本机配置免 key 渲染正常，公网/多租户模式未测）；
2. `xlly switch` / `--session` 不存在时新建的行为边界；
3. 长会话（>1000 条消息）在 Web 与 CLI 的加载时间。

## 第 10 轮（2026-10-20，长会话 / switch 错误路径）

### 实测

1. 服务端长会话历史接口耗时（最大 1831 条消息、3.4MB）；
2. `xlly switch no-such-session-xyz`（真实后端，只读，不会切走）；
3. 网关鉴权面：未带 key 的 `/api/health` 返回 401（Web 包内置本机开发 key，首屏正常）。

### 结果

| 项 | 结果 |
|---|---|
| `GET /v1/sessions/chat-1018-1544/history` | 48ms（257KB） |
| `GET /v1/sessions/chat-1002-2001/history` | 60ms（3.4MB，1831 条） |
| `GET /v1/sessions` | 24ms |
| `xlly switch 不存在` | rc=2、给出「没有这个会话」+ 用 `--session` 新建的提示 |

长会话加载没有性能问题（服务端毫秒级）。

### 发现并修复

**`xlly switch` 的错误提示里会话列表顺序与 sessions 相反（最老在前），且只悄悄列 8 个名字。**
→ 改为：**最近优先**列表；超过 8 个时补「…（共 N 个，完整列表用 xlly sessions）」；
`xlly switch` 不带参数时的列表同样改为最近优先 + 相对时间。
`cli_run_test` T18 增加「总数提示 / 最近优先截断」断言；真实输出已验证。

### 未覆盖

- 公网/多租户模式的登录鉴权（本机配置下 Web 首屏免 key 正常，其它模式未测）；
- `--session` 新建会话的真实集成路径（单元测试 T7 已覆盖，隔离集成可后续补）。

### 下一轮

1. 公网网关鉴权（另起配置 allow_anonymous=false + 非本机 key 的实例，用浏览器测 401 提示）；
2. TUI 里长会话（1000+ 条）滚动/输入实测；
3. `xlly run --session` 新建 + 后续回切的端到端。

## 第 11 轮（2026-10-20，Web 鉴权轮换 / TUI 历史）

### 实测

1. 隔离网关（8781、`allow_anonymous=false`、租户 key 换成随机值），headless Edge 真渲染；
2. 真机 TUI 启动（当前会话 335 条历史）看是否还永远显示欢迎屏；
3. `XLLY_TUI_NO_HISTORY=1` 回退验证。

### 结果与发现

| 项 | 结果 |
|---|---|
| 网关鉴权 | 旧内置 key → 401；新 key → 200；无 key → 401（鉴权本身正确） |
| 鉴权失败的 Web 首屏 | 显示「未连接」+ 一条「缺少或无效的 API Key」提示，**但没有明显的「去设置填 Key」入口**；设置页在 `/settings` 里，用户不容易发现（记录为 UX 缺口，前端改动留后续） |
| TUI 启动 | **问题**：永远显示欢迎屏，看不到当前会话已有历史（335 条），像"丢了" |
| 修复后 TUI | 连接后载入当前会话**最近 200 条**历史，630ms 内显示对话；footer 提示「已载入当前会话最近 200 条历史 · ctrl+x l 切换会话」；`XLLY_TUI_NO_HISTORY=1` 仍显示欢迎屏（390ms） |

### 根因与修复

1. TUI 启动本来不拉历史：新增 `_load_history()`（user/assistant 文本、跳过 system、最多 200 条）。
2. 拉历史时发现 **`client.history()` 不带名字会请求 `/v1/sessions/_current/history`**，
   服务端把 `_current` 当普通会话名返回 0 条 —— TUI 历史为空、`/history` 斜杠命令也看不到。
   → `XllyClient.history()` 改为先 `status()` 取当前会话名再请求；真实 API 验证
   `session=chat-1018-1544, n=335`。
3. 测试：T30 覆盖载入/跳过 system/不重复载入/`history()` 路径解析；渲染/交互套件全绿。

### 下一轮

1. Web 鉴权失败时加「去设置」入口（Vue 源码在 `xlly-saas/web/src`，需要重建前端）；
2. TUI `/history` 斜杠命令真机验证；
3. 历史载入扩展到 thinking/tool（当前只载入 user/assistant 文本）。

## 第 12 轮（2026-10-20，Web 未连接入口 / TUI 斜杠命令）

### 实测

1. 重建 Web 前端后，用 headless Edge 看正常配置与「换租户 key 鉴权失败」两种首屏；
2. 真机 TUI 输入 `/history`。

### 结果与修复

| 项 | 结果 |
|---|---|
| Web 正常配置 | 右上角「已连接」，页面正常（重建后无回归） |
| Web 鉴权失败 | 右上角变为「**未连接 · 去设置**」链接，点击进 `/settings`；设置页有 API Key 输入框（截图 `auth-offline-settings-link.png`、`settings-page.png`） |
| TUI `/history` | **问题**：`[!!] 命令执行失败：AttributeError: 'NoneType' object has no attribute 'history'` |

### 根因与修复

1. **Web 鉴权失败没有入口**：`TopBar.vue` 原来只显示静态「未连接」。改为：
   失败时渲染 `<router-link to="/settings">未连接 · 去设置</router-link>`，标题提示
   「检查 API Key / 后端地址」。重建前端（vite build 直接输出到 `gateway/public`），
   正常/失败两种配置 headless 验证通过；改动提交在 xlly-saas 仓库（`fa6b6944`）。
2. **TUI 斜杠命令把 client 写死成 None**：`_run_command` 调
   `run_command_capture(None, ...)`，所有依赖后端的命令（`/history`、`/status`、`/resume`…）
   在 TUI 里必然失败。改为传 `self.client`。
   真机复测：`/history` 157ms 输出 `[user]/[assistant] …`；T31 覆盖。

### 下一轮

1. TUI 其他依赖 client 的斜杠命令实测（`/status`、`/resume`、`/self`）；
2. 历史载入扩展 thinking/tool（现在只载 user/assistant 文本）；
3. 前端构建流程写进文档（避免下次「改了源码没重建」）。

## 第 13 轮（2026-10-20，TUI 斜杠命令）

### 实测

真机 TUI 依次执行 `/status` `/self` `/help` `/models`（只读，不切会话、不调模型），
检查是否报错、输出是否可读。

### 结果

| 命令 | 结果 |
|---|---|
| `/self` | 正常（自我面板/经验/技能等） |
| `/help` | 正常（完整命令清单） |
| `/models` | 正常（DeepSeek 官方 2 个模型，含 id/ctx/说明） |
| `/status` | 不再报错，但原来直接把 Python dict repr 倒进对话：`{'version': '0.31.0', 'model': …, 'toke…` 被截断成「…」，很难读 |

### 修复：`/status` 可读摘要

TUI 里拦截 `/status`，渲染成几行：

```
XLLY 0.31.0 · DeepSeek-V4.1-Flash · openai
会话 chat-1018-1544 · 工作区 default
上下文 120504 字符 · 18% · 预算 1000000
累计 tokens：prompt 4618724 + completion 30535（64 次调用）
后端已运行 196 分钟
注意：代码有改动未重启（cli\tui_loop.py）
数据根 C:\xlly\xlly-portable\xlly-harness\..\data
```

获取失败时退回原来的 `/status` 输出。T32 覆盖（版本/上下文/非 dict repr/stale 提示）。

### 下一轮

1. 历史载入扩展 thinking/tool（现在只载 user/assistant 文本）；
2. `/resume` 交互（会切会话，需隔离实例）；
3. 前端构建流程写进文档。

## 第 14 轮（2026-10-20，真 PTY 回归 + 欢迎屏）

### 实测

`python scripts/tui_pty_smoke.py --out docs/shots/tui-20261020/round15`（真 ConPTY、真按键、真帧）。

### 发现并修复

| # | 现象 | 根因 | 状态 |
|---|---|---|---|
| 1 | 启动后欢迎屏消失，只剩一行「离线模式…」+ 输入框 | 启动期 `_notice()` 把提示写进 `st.msgs`，首页只在 `msgs` 为空时渲染 | 已修：新增 `_startup_notice()`——无对话时只进 footer 提示，不占对话；欢迎屏恢复（含字标/Tip） |
| 2 | 手动 Ctrl+X B 打开的侧栏立刻被自动侧栏关掉 | leader/命令/快捷按钮切换侧栏时没置 `_sidebar_user`，每帧 `_auto_sidebar()` 又按宽度覆盖 | 已修：三处手动切换都置 `_sidebar_user=True`，手动选择优先 |
| 3 | PTY 鼠标点 Thought 不展开 | 冒烟驱动只发按下（`M`）不发松开（`m`），TUI 的点击要成对事件才能区分点击/拖选 | 测试修正为 press+release；真机验证点 Thought 展开（`THINK-BODY-VISIBLE`） |
| 4 | 欢迎屏被 toast 覆盖 | 启动提示先用了 toast | 改为只走 footer 提示（12s），欢迎屏干净 |

### 结果

PTY 全部通过：ready / typed / chinese / submitted / palette / files / sidebar / multiline /
exit0；demo：滚动、折叠、shell、滚轮、鼠标点 Thought 全过。帧存 `round15/`。
### 补充（2026-10-20，第 14 轮续）

- **空输入 Tab 循环 Agent 架构**（opencode Tab=主 Agent 循环的对应）：有输入时 Tab 仍是补全；
  `_cycle_arch` 现在同步 `st.arch`，状态行即时更新；帮助页补这一行。
- 测试：T78（空 Tab 切架构并写配置、有输入 Tab 不切）。
## 第 15 轮（2026-10-20，opencode 命令别名 / 退出）

对照 opencode 命令表发现：

| opencode | TUI 之前 | 现在 |
|---|---|---|
| `/exit` `/quit` `/q` | 走 CLI 后台捕获，输出 `[quit]` 但不退出 | 直接 `st.quit=True` 退出 |
| `/details` | 无 | 切换工具详情（同 `/tools`） |
| `/themes` | 无（只有 `/theme`） | 切换 dark/light |
| `/thinking` | 无 | 展开/收起思考块 |
| `/login` | 无（只有 `/connect`） | 进入 API Key 输入 |

帮助页补了这些别名；测试 T79 覆盖退出与四个别名。
## 第 16 轮（2026-10-20，对照 opencode 官方 TUI 文档）

参考：<https://docs.opencode.ai/docs/tui/>（命令表 / keybinds / tui.json）。

### 本轮补齐

| opencode | TUI 现在 |
|---|---|
| leader `c` 压缩（`/compact`，别名 `/summarize`） | leader c + `/summarize` |
| leader `e` 外部编辑器 | leader e |
| leader `x` 导出 Markdown | leader x |
| `/sessions` 别名 `/resume` `/continue` | `/resume` `/continue` 都打开会话列表 |

帮助页补了这些条目；测试 T80 覆盖 leader c 与 `/summarize` `/continue`。

### 已知仍与 opencode 不同（有意保留）

- `/undo` `/redo` 只撤/恢复对话，**不回滚文件**（opencode 用 Git 回滚；xlly 现有链路明确只动对话）。
- `/clear` 清空当前对话（opencode 里 `/clear` 是 `/new` 的别名，换新会话）。
- leader `u` 在 xlly 是“跳到上一条我的消息”（opencode 是 undo）、`r` 是重连（opencode 是 redo）；
  保留 xlly 既有习惯，未改键。
- `/share`、desktop notification/sound attention、tui.json keybinds 自定义暂未实现。
## 第 17 轮（2026-10-20，对照 opencode keybinds）

参考：<https://docs.opencode.ai/docs/keybinds/>。

- opencode 默认 `<leader>t` = theme_list、`<leader>h` = messages_toggle_conceal；
  TUI 原来 `<leader>t` 是思考、`<leader>h` 未用。
- 现在：`<leader>t` 切主题（dark/light），`<leader>h` 展开/收起思考；
  直接 `Ctrl+T` 仍是思考（保留既有习惯），帮助页两处都写了。
- 测试：T81；两套 TUI 测试全绿。
- 未改：opencode `<leader>u` undo / `<leader>r` redo / `<leader>g` timeline、
  Ctrl+A 模型提供方列表、Ctrl+T variant cycle —— 与 xlly 既有键冲突或后端无对应能力。
## 第 18 轮（2026-10-20，输入框撤销 / 命令提交清空）

- **命令提交后输入框不清空**：原来 `/xxx` 执行完，命令文本还留在输入框；从命令面板选中也会残留 `/` 或筛选词。
  → 提交命令前清空 composer/undo 栈；`_command_chosen` 选中后也先清空（需要参数的命令会再预填）。
- **输入框撤销/重做**（opencode input_undo/input_redo 对应）：Ctrl+Z 撤销、Ctrl+Y 重做，
  栈上限 100，提交/清空时重置；无可撤销时右上角 toast 提示。
- 测试：T82（撤销/重做/连续撤销/无可撤销提示、命令提交清空、面板选中清空）；两套 TUI 测试全绿。
## 第 19 轮（2026-10-20，/help 面板化）

- opencode `/help` 打开帮助对话框；TUI 之前 `/help` 把整份 CLI help 丢进命令输出/对话。
- 改为 `/help` 直接打开 TUI 快捷键面板（含新增命令 entries）；想找 CLI 全量命令仍有
  命令面板「全部 CLI 命令…」。
- 测试 T8 更新为断言帮助对话框；两套 TUI 测试全绿。
## 第 20 轮（2026-10-20，会话列表信息）

- 会话列表原来只有「当前 · N 条 / N 条」，看不到最近活动；opencode sessions 会显示时间。
- 现在：
  - 当前会话置顶，其余按 `updated` 倒序；
  - 每条显示 `N 条 · 刚刚/N 分钟前/N 小时前/N 天前`；
  - 复用服务端 `/v1/sessions` 已有的 `updated` 字段，无额外请求。
- 测试：T83（当前置顶、条数+分钟前、其它会话小时/天前）；两套 TUI 测试全绿。
## 第 21 轮（2026-10-20，Ctrl+A 上下文行为）

- opencode 默认 `ctrl+a` = 模型提供方列表；xlly 里 Ctrl+A 是行首。
- 按上下文折中：**空输入 Ctrl+A 打开模型列表**（不再需要记 F2/Ctrl+X M）；有内容时仍是行首。
- 帮助页补一行；测试 T84（空输入开 models、有内容回行首）；两套 TUI 测试全绿。
## 第 22 轮（2026-10-20，/export 结果对话框）

- opencode `/export` 导出后直接在编辑器打开；TUI 之前只提示路径。
- 现在导出完成弹结果对话框：
  - `打开文件`（优先 `$EDITOR`，Windows 用系统默认程序，Linux 用 xdg-open）；
  - `复制路径`（右下角 toast 反馈）；
  - `关闭`。
- 不自动打开外部程序（避免在 TUI 里突然拉编辑器），由用户选。
- 测试：T85（结果对话框、文件真实存在、复制路径）；两套 TUI 测试全绿。
## 第 23 轮（2026-10-20，/resume N / /switch name 直接切会话）

- 之前只有 `/resume` 无参打开列表；带参走 CLI 后台，切了后端但 **TUI 对话区不跟着变**。
- 现在：
  - `/resume` / `/continue` / `/switch` 无参 → 会话列表；
  - `/resume 2` → 按列表序号切会话并回放历史；
  - `/resume name` / `/switch name` → 按名字切；
  - 序号越界明确提示「没有第 N 个会话（共 M 个）」；
  - 切换逻辑收成 `_switch_session()`，对话框/命令共用。
- 测试：T86（按序号切、回放历史、按名字切、越界提示）；两套 TUI 测试全绿。
## 第 24 轮（2026-10-20，/undo 可选回滚文件）

- opencode `/undo` 会同时回滚文件改动；TUI 之前只有「只撤对话」一种。
- 现在 `/undo` 确认框有两个选项：
  - 撤回（只撤对话，不回滚文件）；
  - **撤回并回滚最近一轮文件**（用 `agent/turn_snapshot` 的每轮快照，`restore_turn` 真正写盘）；
  - 取消。
- 回滚结果提示「文件回滚：恢复 N 个，删除 M 个」，失败如实提示；没有快照时明确说没有。
- 测试：T87（文件回滚选项、真实调用 restore_turn、只撤对话不调用）；两套 TUI 测试全绿。
## 第 25 轮（2026-10-20，发送后撤销栈）

- 发现：新加的 Ctrl+Z 输入撤销栈在消息发送后没清空，发送后按 Ctrl+Z 会把刚发出去的文字塞回输入框。
- 修复：`_start_turn` 发送时清空撤销/重做栈（命令提交此前已清）。
- 测试：T88；两套 TUI 测试全绿。
## 第 26 轮（2026-10-20，attention 桌面通知）

- opencode attention 同时支持声音与桌面通知；TUI 之前只有 bell。
- 设置中心新增「桌面通知」开关（`State.notify`，默认关）；开启后完成/出错/提问时发 OSC 9：
  `ESC ]9;xlly：需要你的注意 BEL`（Windows Terminal / Termux 等支持 OSC 9 的终端会弹通知）。
- 响铃与通知独立开关，互不误触发；测试 T89；两套 TUI 测试全绿。
## 第 27 轮（2026-10-20，attention 设置持久化）

- 上一轮加的「响应/桌面通知」只改内存，重启就丢；opencode 的 attention 配置持久。
- 现在设置中心切换「完成响铃」「桌面通知」会写 `ui.bell` / `ui.notify`，
  `refresh_status` 启动时读回。
- 测试：T90（开关写配置、启动读回）；两套 TUI 测试全绿。
## 第 28 轮（2026-10-20，TUI 外观设置持久化）

- 对照 opencode tui.json：主题 / mouse / cursor.style 应跨重启保存。
- TUI 之前只有 Vim/statusline 写配置；主题、鼠标、光标样式是内存态。
- 现在：
  - `_cycle_theme` 写 `ui.theme`；
  - `_toggle_terminal("mouse")` 写 `ui.mouse`；
  - `_cycle_terminal("cursor_style")` 写 `ui.cursor_style`；
  - `refresh_status` 启动读回并应用（含 term.set_mouse/set_cursor_style）。
- 测试：T91（三项写配置、启动读回）；两套 TUI 测试全绿。
## 第 29 轮（2026-10-20，显示设置持久化）

- 时间戳 / 思考默认展开 / 工具详情默认展开原来也是内存态，重启恢复默认。
- 现在：
  - `/timestamps`、设置中心「时间戳」写 `ui.show_ts`；
  - `_toggle_thinking` 写 `ui.show_thinking`；
  - `_toggle_tool` 写 `ui.show_tool_detail`；
  - `refresh_status` 启动读回并清行缓存重排。
- 测试：T92（三项写配置、启动读回）；两套 TUI 测试全绿。
## 第 30 轮（2026-10-20，侧栏偏好持久化）

- 手动打开的侧栏在重启后恢复默认（宽屏自动/窄屏关闭），用户偏好丢失。
- 现在：
  - leader b / 命令 / 设置中心切侧栏时写 `ui.sidebar`；
  - 启动读回 `ui.sidebar` 并置 `_sidebar_user=True`，自动侧栏不再覆盖用户选择。
- 测试：T93；两套 TUI 测试全绿。
## 第 31 轮（2026-10-20，光标闪烁设置）

- 对照 opencode tui.json 的 `cursor.blinking`：
  - `State.cursor_blink`（默认 True）+ 设置中心「光标闪烁」开关；
  - `Terminal.set_cursor_style(style, blink)` 用 DECSCUSR 的稳定/闪烁码（block 1/2、underline 3/4、bar 5/6）；
  - 切换写 `ui.cursor_blink`，启动读回并应用。
- 测试：T94（切换、终端生效、写配置、启动读回）；两套 TUI 测试全绿。
## 第 32 轮（2026-10-20，滚动速度/加速设置）

- 对照 opencode tui.json 的 `scroll_speed` / `scroll_acceleration`：
  - 设置中心「滚动速度」点击循环 1/3/5/10 行/格，写 `ui.scroll_speed`；
  - 「滚动加速」开关写 `ui.scroll_accel`；关闭后滚轮固定按速度滚，不再 3→6→9 加速；
  - 启动读回两项；滚轮实际使用配置速度。
- 测试：T95（速度循环/写配置/实际滚 5 行/启动读回）；两套 TUI 测试全绿。
## 第 33 轮（2026-10-20，leader 等待时间设置）

- 对照 opencode tui.json `leader_timeout`：
  - 设置中心「leader 等待」循环 1.0 / 2.0 / 3.0 秒，写 `ui.leader_timeout`；
  - leader 组合判定改用配置值（原硬编码 2.0）；
  - 启动读回。
- 测试：T96（循环/写配置/启动读回）；两套 TUI 测试全绿。
## 第 34 轮（2026-10-20，/themes 主题列表）

- opencode `/themes` 是主题列表；TUI 之前是直接循环。
- 现在 `/themes` 打开列表（Dark / Light，标注当前），Enter 选择后：
  - 切换 `st.theme` 并调用 `set_theme`；
  - 写 `ui.theme`；清行缓存重排。
- `/theme` 和 leader t 仍保留快速循环。
- 测试：T79 更新为断言主题列表与选择 Light；两套 TUI 测试全绿。
## 第 35 轮（2026-10-20，上下文压缩不刷屏）

用户截图反馈：TUI 里只剩思考/正文 + 一堆「上下文压缩」行，工具/命令被顶走。

- 根因：agent 每步可能同时发 `compact` 事件和一条 `[上下文压缩] …` note，
  TUI 之前两条都 append 成对话消息；长任务里压缩频繁时对话被刷屏。
- 修复：
  - `compact` 事件不再写对话，只更新 footer 瞬态提示；
  - `[上下文压缩] …` / 「上下文 X%，无需压缩」note 直接忽略（与 compact 重复）；
  - 其他 note 仍正常进对话。
- 这样对话区保留思考、工具行、`$` 命令和正文，压缩状态在底部短暂显示。
- 测试：T65 更新、T97 新增；两套 TUI 测试全绿。
## 第 36 轮（2026-10-20，工具折叠态摘要）

用户反馈「信息显示不完全」：工具收起时只剩工具名/参数，看不到产出。

- `_tool_lines` 折叠态新增一行结果摘要：`↳ <preview 第一行>`（灰色，截断）；
- 完整输出仍按 Ctrl+O / `/details` 展开；错误仍标红。
- 折叠态不再只剩工具名，和 opencode 工具块「收起也能看到产出」更接近。
- 测试：T98（折叠有摘要、不展开第二行、展开后完整）；两套 TUI 测试全绿。
## 第 37 轮（2026-10-20，工具折叠摘要优化）

- 编辑工具的折叠摘要之前可能显示 `@@ -12,7 +12,7 @@` 这种无信息 diff 头。
- 现在：
  - 有 old/new 参数 → `↳ 改动 +N/-N · <首个新增行>`；
  - 没有参数但 preview 是 diff → 跳过 `@@` 头，显示首条 `+/-` 变更行；
  - 普通工具仍显示 `↳ <preview 首行>`。
- 示例帧验证：`← 修改 README.md · 失败` 下面显示 `↳ - recieve`，不再是 diff 头。
- 测试：T99（+N/-N、无 @@、带首个新增行）；两套 TUI 测试全绿。
## 第 38 轮（2026-10-20，窄屏 footer 收缩）

- 窄屏（手机/Termux 60 列左右）footer 同时塞 cwd、占用条、上下文、提示、ctrl+p，
  右侧被截成 `c…`，看不清上下文。
- 现在 `cols < 80` 时隐藏「ctrl+p 命令」，优先保留 cwd/占用条/上下文/提示；
  宽屏不变。
- 测试：T100（100 列有 ctrl+p，60 列无且仍有「上下文 12%」）；两套 TUI 测试全绿。
## 第 39 轮（2026-10-20，窄屏快捷按钮收缩）

- 60 列对话态 composer 右侧五个文字按钮（设置/命令/会话/模型/帮助）挤占模型与状态。
- 现在内容宽度 ≤60 时只渲染「设置/命令/会话」，模型/帮助仍可用 Ctrl+A、/help；
  首页居中输入框宽度通常 >60，仍保持五个按钮。
- 点击命中用同一份 `quick_button_spans`，不会出现渲染/命中不一致。
- 测试：T101（100 列五个、60 列三个且不含模型/帮助、60 列帧不渲染）；T44 回归通过。
- 两套 TUI 测试全绿。
## 第 40 轮（2026-10-20，压缩状态 chip）

- 自动压缩只进 footer 后，状态提示一闪而过、容易错过。
- composer 状态行新增临时 chip：压缩后显示 `· 已压缩` 6 秒，主循环到期清除；
- 仍保留 footer 的压缩前后占用明细；对话区不写压缩消息。
- 测试：T102（压缩后状态行含已压缩、过期消失）；两套 TUI 测试全绿。
## 第 41 轮（2026-10-20，工具块层级分隔）

- 工具块之前紧贴正文/用户/提示，层级不清。
- `conversation_lines_map` 现在在**工具块与前一条非工具/非思考消息之间插一空行**；
  连续工具（同一批）之间不加空行，保持紧凑。
- 点击映射仍按 owner 行归属，空行归属工具消息，不影响点击。
- 测试：T103（正文与首个工具空一行、连续工具不空）；两套 TUI 测试全绿。
## 第 42 轮（2026-10-20，历史工具失败状态）

- 从会话历史载入工具结果时 `ok` 一律 True，失败工具也显示成功色，信息不准确。
- 现在按输出首段识别失败标记（`[!!]` / `[!]` / `x ` / 「错误」/「失败」），
  设置 `ok=False`，渲染为错误色；其他仍为成功。
- 测试：T104（失败工具 ok=False、成功 True、失败行可读）；两套 TUI 测试全绿。
## 第 43 轮（2026-10-20，工具折叠态露出具体内容）

用户对照 opencode 截图：工具块收起时仍能看到具体输出，而不是只有一行标题。

- 折叠态普通工具现在显示**最多 3 行 preview**（首行 `↳`），更多时显示 `… · Ctrl+O 展开`；
- 折叠态 diff 显示 `↳ 改动 +N/-N` + 最多 2 行 `+/-` 变更，剩余提示展开；
- 展开后仍是完整内容；失败工具保持红色。
- 示例帧：`→ 读取 README.md · 4 行` 下显示 3 行正文 + 省略提示。
- 测试：T98 更新（3 行可见、第 4 行折叠、Ctrl+O 展开）、T99 保持；两套 TUI 测试全绿。
## 第 44 轮（2026-10-20，输出块颜色族 + 字标对齐）

### 1. 输出块颜色族

新增 9 个语义角色（`ui_spec.ROLES`，TUI 统一使用 `tui_app.BLOCK_ROLES`）：

| 块 | 角色 | 色系 |
|---|---|---|
| 用户 | `block.user` | 蓝 |
| 助手正文 | `block.assistant` | 绿 |
| 思考 | `block.thinking` | 紫 |
| 工具调用 | `block.tool` | 青 |
| 工具结果/摘要 | `block.result` | 灰 |
| 系统提示 | `block.notice` | 灰 |
| 警告 | `block.warn` | 琥珀 |
| 错误 | `block.error` | 红 |
| 元信息 | `block.meta` | 暗灰 |

- 工具不再按 read/write/cmd/net 各用一色（彩虹感），统一青色家族，靠图标和文字区分；
- 思考头/正文、shell 头、notice/warn/error、streaming 行都改用对应 block 角色；
- 浅色主题补了 block.* 覆盖。

### 2. 字标（logo）歪斜修复

- 根因：`_wordmark_lines` 把 logo 每一行单独 `_center`，破坏了 ASCII 字标内部的相对缩进。
- 修复：`logo.art_lines()` 只去掉整块公共左边距，保留行间相对缩进；TUI 按整块宽度居中。
- 宽屏实测字标行首缩进为 `33/33/34/34/33/33`，与原字标相对结构一致。
- T54 改为验证 `logo.art_lines` 被调用；T106 验证相对缩进保留 + 整体居中；T107 验证颜色族角色齐全且四类主色不同。
- 两套 TUI 测试全绿。
## 第 45 轮（2026-10-20，代码修改红删绿增对比）

- 代码修改（edit_file / write_file / append_file）不再只给统计或 2 行摘要。
- 工具折叠态直接展示 diff 对比：
  - `↳ 改动 +N/-M` 统计；
  - 最多 8 行上下文/删除/新增；
  - 删除行红色、新增行绿色、上下文灰色；
  - 还有更多时提示 `… · Ctrl+O 展开`，展开看完整 diff。
- `@@` 头不展示，避免占一行无信息；diff 由 old_text/new_text 生成。
- 测试：T108（折叠显示 `- old` / `+ new` / 上下文 / 统计，展开仍 diff）；两套 TUI 测试全绿。
## 第 46 轮（2026-10-20，命令搜索 · 多列菜单 · 按钮/工作区/模式/悬停）

用户反馈：命令页不能输入搜索；全屏菜单只显示一列浪费空间；快捷按钮左侧有黑块；
工作区要能点开菜单；模型/权限改成按钮；Tab 切 build/plan/goal/chat；鼠标悬停按钮变色。

- **命令搜索**：所有带 filter 的菜单（commands/help/sessions/models/files/…）
  输入即过滤，Backspace 删除；全屏菜单顶部固定 `❯ 输入筛选…` 行。
- **斜杠命令**：不再弹中央框，改为**输入框正上方内联面板**（opencode 同款），
  输入 `/xxx` 直接过滤，↑↓ 选择，Enter 执行；鼠标点击内联条目可命中。
- **全屏菜单多列**：命令/会话/模型/文件/帮助等宽屏按 2–3 列网格排布，
  菜单宽度接近终端全宽；窄屏保持单列。
- **快捷按钮**：设置/命令/会话/帮助都带左右内边距和底色，按钮之间不再有黑缝；
  键盘焦点或鼠标 hover 时橙底反白。
- **左下工作区按钮**：footer 左侧工作区名是按钮，点击打开工作区菜单
  （切换工作区 / ＋新建工作区）；每个工作区切换后会话列表只显示对应工作区对话。
- **模型/权限按钮**：取消右侧“模型”快捷按钮；composer 状态行的模型名、权限文字
  （权限:手动/自动/全权）可点击，分别打开模型/权限菜单。
- **Agent 模式**：composer 左侧 Build 按钮；Tab 空输入循环 build → plan → goal → chat，
  不同模式不同颜色（绿/紫/蓝/灰），点击可打开模式菜单；plan/goal 模式提交时
  分别走 /plan 和 /goal 流程。
- **鼠标悬停**：启用 1003 any-event，快捷按钮/meta 按钮/footer 工作区 hover 时变色。
- 测试：T109（命令搜索/多列）、T110（hover）、T111（模式/模型/权限按钮）、
  T112（工作区菜单/新建/切换）；两套 TUI 测试 + 真 PTY 全绿。
## 第 47 轮（2026-10-20，设置菜单瘦身 · 模式静默 · 配置接口 · 菜单悬停）

- **切模式不再打印**：`_set_mode` 不再 `_notice` 写对话；模式按钮自身变色即可，
  配置写入改为静默（quiet），失败也不把错误刷进对话。
- **修配置 404**：写配置实际接口是 `POST /v1/web/config/set`，之前错写成
  `/v1/web/config` 导致截图里的「写入配置失败：HTTP 404」。
- **`/` 只保留设置**：移除设置菜单里的“命令”分组（引用文件/Shell/复制/undo/redo/
  清空/全部 CLI 命令/帮助/导出/初始化/编辑器/API Key/状态视图/退出）。
  这些命令统一去右侧 **命令** 页面；`/` 只负责会话/模型/生成参数/显示/权限/配置。
- **菜单项鼠标悬停**：全屏菜单和输入框上方的内联面板，鼠标移到条目上会高亮
  （surface 底色 + 加粗），选中回车/点击仍走原逻辑。
- 测试：T113（菜单悬停、Tab 切模式不写对话）；T5/T34 更新；两套 TUI + PTY 全绿。