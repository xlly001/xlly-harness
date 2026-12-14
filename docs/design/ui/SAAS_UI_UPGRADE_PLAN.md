# xlly-saas Web 界面升级方案

生成时间：2026-10-01
性质：**诊断 + 方案，不含任何代码改动**
目标：把 Web 界面提升到 ChatGPT / Claude / Cursor 这一档的体验水准

---

## 一、诊断

### 诊断 1：views 逐文件（共 15 个，2722 行）

| view | 行数 | API 调用 | 判定 | 说明 |
|---|---|---|---|---|
| ChatView | 1255 | 7 | 功能完整 | 占全部代码 46%，主界面。含上传/语音/模型切换/复制朗读，但用 **polling** 而非 SSE |
| UsageView | 407 | 1 | 功能完整 | 图表刚重构完（时间轴+刻度+网格线） |
| DashboardView | 197 | 0 | 半真 | 数据全部来自 Pinia store，无独立接口 |
| SkillsView | 142 | 4 | 真功能 | 列表 + 详情 + 操作 |
| SettingsView | 121 | 0 | **假设置** | 只把 API key 存进 localStorage + 切主题，**不改后端任何配置** |
| TenantsView | 116 | 1 | 真功能 | 租户与配额 |
| ModelsView | 111 | 3 | 真功能 | 模型列表与切换 |
| MemoryView | 108 | 1 | 真功能 | 单一接口，无分类 |
| KnowledgeView | 74 | 1 | 部分 | 只有检索，没有索引管理 |
| AgentsView | 69 | 1 | 部分 | 实际展示的是技能列表，命名与内容不符 |
| TeamsView | 59 | 1 | 部分 | 团队列表，无运行入口 |
| RulesView | 16 | 0 | **薄壳** | 套 GenericList，只读 |
| TasksView | 16 | 0 | **薄壳** | 套 GenericList，只读 |
| TracesView | 16 | 0 | **薄壳** | 套 GenericList，只读 |
| ToolsView | 15 | 0 | **薄壳** | 套 GenericList，只读 |

结论：**1 个巨无霸 + 3 个完整 + 6 个半成品 + 4 个薄壳 + 1 个假设置**。

### 诊断 2：components（5 个，620 行）

| 组件 | 行数 | 用途 |
|---|---|---|
| HistoryPanel | 211 | 工作区 → 会话二级历史抽屉 |
| SideNav | 205 | 侧边导航，分三组（核心/上下文/系统） |
| GenericList | 119 | 通用列表：给接口 + 数组字段名就自动轮询渲染，4 个薄壳共用 |
| TopBar | 85 | 顶栏 |
| App.vue | 68 | 布局骨架 |

stores：app.ts（80 行，状态与主题）、chat.ts（70 行，会话与消息）

### 诊断 3：api/client.ts 已封装

| 成员 | 说明 |
|---|---|
| getApiKey / setApiKey | 钥匙存 localStorage，默认 sk-xly-local |
| ApiError | 带 status 与 detail 的错误类型 |
| api.get / api.post / api.del | 走 /api/*，自动带 X-API-Key |
| api.admin(path, token) | 走 /admin/*，带 X-Admin-Token |
| openStream(path) | **已有 SSE 封装**（EventSource + 查询参数传钥匙） |

结论：**SSE 的管道已经铺好了，但 ChatView 没用它**——这是个现成的便宜突破口。

### 诊断 4：gateway 路由（internal/server/server.go，371 行）

| 路由 | 处理 | 说明 |
|---|---|---|
| /healthz | handleHealth | 健康检查 |
| /admin/ | handleAdmin | 子路由：/tenants、/audit、/limits、/overview |
| /api/ | handleAPI | **反向代理**到 agent 的 /v1/*，附带鉴权/限流/审计 |
| / | handleStatic | 静态托管 + SPA fallback |

结论：网关是**代理型**而非业务型——所有业务接口实际在 agent 侧（Python）。因此「后端只加 SSE 路由」这件事，**改动点在 agent 而不在 Go 网关**（除非要在网关做流式透传）。

### 诊断 5：router（15 条路由）

/ → /chat 重定向；/dashboard、/chat、/skills、/tools、/teams、/knowledge、/memory、/rules、/tasks、/traces、/usage、/tenants、/models、/settings；通配 → /chat。
全部懒加载，`meta` 带 title/icon/group，`afterEach` 更新 document.title。

### 诊断 6：theme.css 变量体系

| 类别 | 变量 |
|---|---|
| 背景 | --bg、--bg-soft、--panel、--panel-2、--hover、--active |
| 描边 | --line（10% 白）、--line-strong（17% 白） |
| 文字 | --t1 到 --t4（#f2f4f8 / #c3c9d4 / #929aa6 / #7c848f） |
| 强调 | --accent #4d7cfe、--accent-hover、--accent-soft |
| 语义 | --ok #3fbf7f、--warn #d9a441、--err #e5645c（各带 soft） |
| 间距 | --s1 到 --s12（4/8/12/16/20/24/32/40/48） |
| 字号 | --f-xs 11.5 / --f-sm 13 / --f-md 15 / --f-lg 17 / --f-xl 22 / --f-2xl 30 |
| 圆角 | --r-xs 6 到 --r-xl 24 |
| 阴影 | --sh-1/2/3 |
| 动效 | --ease、--dur 0.18s |
| 布局 | --sidebar 232、--topbar 52、--content-max 760 |
| 别名层 | --text/--surface/--border 等（向后兼容） |

**重要发现：亮色主题已经写好了**（文件里第二组变量，第 53-81 行），并非从零开始。

### 三个关键判断

1. **SettingsView 是个空壳**——它看起来像设置页，实际只改本地状态。用户要求里的「模型参数/预算/UI 设置」需要**新接口**，这是最大的一块缺口。
2. **SSE 封装已有但未使用**——ChatView 现在用 `/chat/poll` 轮询，改成流式是低成本高收益。
3. **ChatView 1255 行是最大技术债**——不拆开，后面每加一个功能都会更痛。

---

## 二、方案清单

工作量标记：**小**（半天内）/ **中**（1-2 天）/ **大**（3 天以上）

### A. ChatView 升级（主对话）

| 编号 | 项 | 要求 | 工作量 | 现状 |
|---|---|---|---|---|
| A1 | 消息流 | 用户/助手气泡、流式渲染、Markdown（代码高亮/表格/列表） | 中 | 气泡与 Markdown 已有，需接 SSE |
| A2 | 真流式 | 用已有 openStream 替换 polling | 中 | **管道已铺好，未接** |
| A3 | 思考折叠 | reasoning_content 独立折叠块 | 小 | 已有折叠，需接 reasoning 字段 |
| A4 | 工具卡片 | tool_calls + 结果显示卡片（名称/参数/结果/耗时） | 中 | 已有卡片，需补参数与耗时 |
| A5 | 输入框 | 多行 + Enter 发送 / Shift+Enter 换行 | 小 | 已有 textarea，需补快捷键逻辑 |
| A6 | 思考强度三档 | 按钮切 effort（低/中/高） | 小 | 需新接口或复用 /web/config/set |
| A7 | 预设下拉 | 切换 preset（最强/均衡/快速/省钱） | 小 | 同上 |
| A8 | 模型下拉 | 就地切模型 | 小 | 已有（提示词输入式），需改下拉 |
| A9 | 文件上传 | 支持 .txt/.md/.py/.pdf/.png/.jpg | 中 | 现仅图片，需扩展类型与后端 |
| A10 | 粘贴图片 | Ctrl+V 粘贴进输入框 | 小 | 无 |
| A11 | 停止生成 | 中断当前流 | 小 | 无 |
| A12 | 重新生成 | 对上一轮重跑 | 中 | 已有按钮，需接后端 |
| A13 | 顶栏信息 | 模型名 + token 用量 + 余额 + 上下文进度条 | 小 | 部分有（模型名），需补三项 |
| A14 | 紧凑布局 | 气泡间距 ≤8px、字号 14px、移动端全宽 | 小 | 当前字号 13-15 混用 |

### B. 侧边栏逐页增强

| 页面 | 目标功能 | 工作量 | 缺口 |
|---|---|---|---|
| SkillsView | 列表/详情/新建/编辑/删除/运行/搜索 | 大 | 缺新建/编辑/删除/运行/搜索，仅列表 |
| ModelsView | 模型列表、当前配置、自定义模型、vision_model 单独设 | 中 | 缺自定义模型增删、vision 独立设置 |
| RulesView | 系统 prompt 分段查看、persona 切换、权限档位、危险命令白名单 | 大 | 现在只是只读列表，需整页重做 |
| MemoryView | episodic + RAG + lessons 三类，支持搜索/删除/编辑 | 大 | 现只有单一接口，需分类整合 |
| SettingsView | 模型参数、预算、UI（主题/字号/紧凑）、API key | 大 | **现在只存本地，需从零建** |
| TasksView | pending/running/done 三 tab + 定时规则 | 中 | 现在是只读列表 |
| DashboardView | 概览卡片（余额/用量/会话数/工具数） | 小 | 已有 4 卡，补数据源 |
| AgentsView | 修正命名或与 TeamsView 合并 | 小 | 名实不符 |
| TeamsView | 加「运行团队」入口 | 小 | 无入口 |
| ToolsView | 加搜索/分组/详情（按 UI_FRAMEWORK 规范） | 中 | 287 条平铺无检索 |
| TracesView | 加筛选、详情查看 | 中 | 只读列表 |
| UsageView | 补后端聚合、缺口标注、对数轴 | 中 | 前端已做，后端缺 |
| KnowledgeView | 加索引管理（建库/导入/删除） | 中 | 只有检索 |
| TenantsView | 加租户增删、钥匙生成 | 中 | 只读展示 |

### C. 全局

| 编号 | 项 | 工作量 | 现状 |
|---|---|---|---|
| C1 | 暗/亮双主题（默认暗，青/紫/黄强调色） | 中 | **变量已备好**，缺切换入口与强调色扩展 |
| C2 | 移动端优先，320px 起可用 | 中 | 现在按 390px 做，320 未验证 |
| C3 | 导航不刷新切换 | 小 | 已有（SPA 路由） |
| C4 | 快捷键：Ctrl+K 命令面板 / Ctrl+N 新会话 / Esc 停止 | 中 | 无 |
| C5 | PWA | 小 | 有 manifest + sw.js，需补离线与更新提示 |
| C6 | 全局 toast | 小 | 无，各页各自 alert |

### D. 技术约束（必须遵守）

| 编号 | 约束 | 说明 |
|---|---|---|
| D1 | 保持 Vue 3 + Vite + TS + Pinia + Vue Router | 不换框架 |
| D2 | 不引入 React/ElementUI/AntD | 原生 CSS 或 headless 库 |
| D3 | 复用 api/client.ts 封装风格 | 新接口走同一套 request |
| D4 | 后端只加 SSE 路由 + 上传路由 | **注意：真实改动点在 agent 侧**（网关是代理），需与主人确认 |
| D5 | 每个 view 拆 components | 单文件目标 < 400 行 |

---

## 三、建议执行顺序（5 批）

### 第 1 批：地基（不动业务）
- ChatView 拆分成 6 个组件（消息流 / 轮次卡片 / 输入区 / 顶栏 / 历史抽屉 / 工具卡片），单文件降到 400 行内
- 全局 toast（C6）+ 快捷键骨架（C4）
- 主题切换入口（C1，变量已备好，只缺开关）
- **产出**：结构就位，功能零回归

### 第 2 批：对话体验（对标 ChatGPT）
- A2 接 SSE 流式（用已有 openStream，改掉 polling）
- A5 Enter 发送 / Shift+Enter 换行、A11 停止生成、A12 重新生成
- A3 reasoning 折叠、A4 工具卡片补参数与耗时
- A13 顶栏四项信息
- A14 紧凑布局（间距 8px、字号统一 14px）
- **产出**：对话页达到「能长时间用」的水准

### 第 3 批：设置与模型（补最大缺口）
- SettingsView 从零重建（模型参数/预算/UI/API key）
- ModelsView 补自定义模型增删 + vision_model 独立设置
- A6 思考强度三档、A7 预设下拉、A8 模型改真下拉
- **产出**：所有参数能在界面上改，不用去命令行

### 第 4 批：内容管理页
- SkillsView 全功能（增删改查 + 运行 + 搜索）
- MemoryView 三分类整合
- RulesView 重做（prompt 分段 / persona / 权限 / 白名单）
- ToolsView 搜索分组（按 UI_FRAMEWORK 的 ListFrame）
- TasksView 三 tab + 定时规则
- **产出**：侧边栏不再有「只读薄壳」

### 第 5 批：收尾与打磨
- A9/A10 文件上传与粘贴图片（含后端）
- UsageView 后端聚合 + KnowledgeView 索引管理 + TenantsView 增删
- C2 320px 适配、C5 PWA 更新提示
- 全面回归 + 手机真机截图验收
- **产出**：可交付状态

---

## 四、风险点与决策点

### 需要主人确认的决策（4 个）

| 编号 | 决策点 | 为什么需要拍板 |
|---|---|---|
| Q1 | **「后端只加 SSE 路由」改在哪一层？** | 网关（Go）只是代理，业务接口在 agent（Python）。是「在 agent 侧加真流式接口」还是「在 Go 网关做流式透传」？前者改动大但彻底，后者改动小但只在网关层 |
| Q2 | SettingsView 改了参数，**要不要写回 agent 的 config.toml**？ | 写回 = 需要 agent 开放配置写入接口（有安全含义）；不写回 = 设置页只能改会话级参数 |
| Q3 | ChatView 拆分时，**旧文件保留还是直接替换**？ | 保留并行分支更安全但会有一段时间两份代码；直接替换干净但风险集中 |
| Q4 | 亮色主题要用现在的蓝（#2563eb）还是改青/紫/黄？ | 用户要求里写的是「青/紫/黄强调色」，现有亮色主题是蓝色 |

### 技术风险（6 个）

| 风险 | 影响 | 缓解 |
|---|---|---|
| ChatView 拆分引入回归 | 主界面坏掉，影响最大 | 拆分阶段不改逻辑，只挪代码；每步构建 + 截图验收 |
| SSE 在手机上断线 | 长回复丢失 | 保留 polling 作为降级路径；断线后按轮次补拉 |
| 手机内存：长对话 + 图片 | 页面卡死 | 消息窗口上限 + 虚拟滚动（>200 条） |
| 轮询与 SSE 并存期间状态冲突 | 消息重复/丢失 | 同一时刻只启用一条通道，用开关切换 |
| 无后端聚合时图表数据量 | 手机端聚合慢 | 先限制读取条数，后端接口就位后切换 |
| 34 个待办项一次全铺开 | 战线过长，半成品堆积 | 严格按 5 批走，每批可独立验收 |

### 建议先做的三件（如果只给一天）
1. **A2 接 SSE**（管道已有，收益最大）
2. **SettingsView 重建**（缺口最大，不然后面都要去命令行改）
3. **ChatView 拆分**（技术债最重，越晚越痛）
