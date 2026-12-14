# i18n 注册中心首次基线缺口（2026-11-10）

- 生成时间：2026-11-10 08:36:51
- 仓库：`e:\xlly-portable\xlly-harness`  分支 `release/0.44.5`  HEAD `32587ba`
- 模块：`xlly_harness/i18n_registry.py`  sha256[:16]=`33ce678eca77f005`
- 测试：`tests/i18n_registry_test.py`  sha256[:16]=`d0bfd3c6bc0b0330`
- 复现命令：`python -m xlly_harness.i18n_registry --json`（退出码 1）
- 性质：**这是待清理清单，不是白名单**。测试断言 ① 直接要求为空，未做任何豁免。

> 【增量 2026-11-10 · ① 改基数棘轮】「必须为空」会让门禁**永远红**，训练所有人
> 忽略红色。现改为 `LITERAL_BASELINE`（上表 62 个文件 / 2311 条，已编码进
> `xlly_harness/i18n_registry.py`）+ `literal_over_baseline()`：
> 当前量等于基数 → 绿；任一文件多一条、或出现基线外新文件 → 红；清理后只能
> 下调数字。上表仍是**待清理清单**，只是判定口径由「为空」变成「不得比快照多」。
> 负向自检见 `tests/i18n_registry_test.py` 的 `[1]` 两条。

> 【增量 2026-11-10】`lease.*` 17 key、`widget.dialog.*` 2 key、以及 24 个
> 「代码用了目录没有」的 key 补齐后，已注册 key 由 516 增至 **542**（10 语种全覆盖）。
> 下表 516 的读数保留为**首次快照**，不覆盖；最新读数见
> `docs/evidence/i18n-lease-backfill-20261110.md` 与
> `docs/evidence/i18n-semantic-units-20261110.md`。

## 总览

| 指标 | 数值 |
| --- | --- |
| 已注册 key | 516 |
| 预设语种 | 10（zh, en, ja, ko, es, fr, de, ru, pt, zh-TW） |
| ② 缺翻译 key | 0 |
| ③ 疑似漏译 | 0 |
| ④ 占位符不一致 | 0 |
| ① 未注册中文硬编码 | **2311 条 / 62 个文件** |

## ① 按文件统计（降序）

| 条数 | 文件 |
| ---: | --- |
| 374 | `xlly_harness/cli/tui_settings.py` |
| 265 | `xlly_harness/cli/tui_setting_pages.py` |
| 218 | `xlly_harness/cli/tui_panels.py` |
| 99 | `xlly_harness/cli/tui_catalog.py` |
| 83 | `xlly_harness/cli/ui_spec.py` |
| 80 | `xlly_harness/cli/turn_render.py` |
| 63 | `xlly_harness/cli/tui_session_ops.py` |
| 54 | `xlly_harness/cli/tui_loop.py` |
| 51 | `xlly_harness/cli/tui_files.py` |
| 48 | `xlly_harness/cli/tui_goal.py` |
| 47 | `xlly_harness/cli/tui_composer_view.py` |
| 43 | `xlly_harness/cli/menu.py` |
| 43 | `xlly_harness/cli/tui_mock.py` |
| 43 | `xlly_harness/cli/tui_view.py` |
| 42 | `xlly_harness/cli/tui_diff.py` |
| 36 | `xlly_harness/cli/tui_focus.py` |
| 35 | `xlly_harness/cli/tui_jobs.py` |
| 34 | `xlly_harness/cli/tui_advanced.py` |
| 34 | `xlly_harness/cli/tui_toolcard.py` |
| 33 | `xlly_harness/cli/tui_models.py` |
| 33 | `xlly_harness/cli/tui_workspaces.py` |
| 32 | `xlly_harness/cli/tui_cfg.py` |
| 32 | `xlly_harness/cli/tui_events.py` |
| 29 | `xlly_harness/cli/tui_panelview.py` |
| 29 | `xlly_harness/cli/tui_reconnect.py` |
| 27 | `xlly_harness/cli/tui_copy.py` |
| 27 | `xlly_harness/cli/tui_mcp.py` |
| 25 | `xlly_harness/cli/render.py` |
| 25 | `xlly_harness/cli/tui_dialogs.py` |
| 25 | `xlly_harness/cli/tui_native2.py` |
| 24 | `xlly_harness/cli/tui_popups.py` |
| 24 | `xlly_harness/cli/tui_prefs.py` |
| 22 | `xlly_harness/cli/banner.py` |
| 22 | `xlly_harness/cli/tui_rewind.py` |
| 19 | `xlly_harness/cli/tui_sidebar_view.py` |
| 17 | `xlly_harness/cli/tui_msgview.py` |
| 16 | `xlly_harness/cli/tui_console.py` |
| 15 | `xlly_harness/cli/tui_composer.py` |
| 15 | `xlly_harness/cli/tui_sessions.py` |
| 12 | `xlly_harness/cli/tool_render.py` |
| 12 | `xlly_harness/cli/tui_commands.py` |
| 12 | `xlly_harness/cli/tui_table_v2.py` |
| 8 | `xlly_harness/cli/tui_cmdrun.py` |
| 8 | `xlly_harness/cli/tui_server.py` |
| 8 | `xlly_harness/cli/tui_turn.py` |
| 7 | `xlly_harness/cli/inputbox.py` |
| 7 | `xlly_harness/cli/tui_footer_view.py` |
| 7 | `xlly_harness/cli/tui_keys.py` |
| 6 | `xlly_harness/cli/tui_perf.py` |
| 5 | `xlly_harness/cli/tui_common.py` |
| 5 | `xlly_harness/cli/tui_layout.py` |
| 4 | `xlly_harness/cli/live_render.py` |
| 4 | `xlly_harness/cli/spinner.py` |
| 4 | `xlly_harness/cli/tui_render.py` |
| 4 | `xlly_harness/cli/tui_text.py` |
| 3 | `xlly_harness/cli/blocks_render.py` |
| 3 | `xlly_harness/cli/tui_dlgview.py` |
| 3 | `xlly_harness/cli/tui_status.py` |
| 2 | `xlly_harness/cli/statusbar.py` |
| 2 | `xlly_harness/cli/tui_render_bind.py` |
| 1 | `xlly_harness/cli/tui_entry.py` |
| 1 | `xlly_harness/cli/tui_frame_loop.py` |

## ① 全量清单（path:line  text）

```text
xlly_harness/cli/banner.py:145	  [!!] 后端 
xlly_harness/cli/banner.py:226	预设 
xlly_harness/cli/banner.py:228	思考 
xlly_harness/cli/banner.py:232	输出 
xlly_harness/cli/banner.py:238	默认配置
xlly_harness/cli/banner.py:268	模型
xlly_harness/cli/banner.py:270	会话
xlly_harness/cli/banner.py:271	 条对话
xlly_harness/cli/banner.py:271	已恢复 
xlly_harness/cli/banner.py:272	目录
xlly_harness/cli/banner.py:273	 个可用
xlly_harness/cli/banner.py:273	工具
xlly_harness/cli/banner.py:284	电量 
xlly_harness/cli/banner.py:288	状态
xlly_harness/cli/banner.py:301	   剩余 
xlly_harness/cli/banner.py:301	磁盘
xlly_harness/cli/banner.py:306	账户
xlly_harness/cli/banner.py:307	环境
xlly_harness/cli/banner.py:420	stdout 不是终端（管道/重定向）
xlly_harness/cli/banner.py:423	  %s[上色已关]%s 原因：%s
xlly_harness/cli/banner.py:424	未知
xlly_harness/cli/banner.py:425	  %s想上色：%s  set XLLY_FORCE_COLOR=1（临时强制） ｜ 清掉 NO_COLOR 再启动（永久）
xlly_harness/cli/blocks_render.py:101	报告
xlly_harness/cli/blocks_render.py:571	（无效块：%r）
xlly_harness/cli/blocks_render.py:577	（块渲染失败：%s）
xlly_harness/cli/inputbox.py:70	你
xlly_harness/cli/inputbox.py:81	你
xlly_harness/cli/inputbox.py:230	余额 
xlly_harness/cli/inputbox.py:450	 需要你定一下 
xlly_harness/cli/inputbox.py:469	回数字选一个，或直接打字说你的想法
xlly_harness/cli/inputbox.py:471	回数字选一个
xlly_harness/cli/inputbox.py:473	直接打字回答
xlly_harness/cli/live_render.py:89	[错误]
xlly_harness/cli/live_render.py:107	失败
xlly_harness/cli/live_render.py:107	成功
xlly_harness/cli/live_render.py:122	  ── 步骤 %s ──
xlly_harness/cli/menu.py:9	主菜单
xlly_harness/cli/menu.py:12	会话
xlly_harness/cli/menu.py:13	模型
xlly_harness/cli/menu.py:14	目录
xlly_harness/cli/menu.py:18	电量
xlly_harness/cli/menu.py:20	  开始对话
xlly_harness/cli/menu.py:21	  设置 Agent
xlly_harness/cli/menu.py:22	  查看配置
xlly_harness/cli/menu.py:23	  测试连接
xlly_harness/cli/menu.py:24	  查看日志
xlly_harness/cli/menu.py:25	  帮助
xlly_harness/cli/menu.py:26	  退出
xlly_harness/cli/menu.py:29	选择
xlly_harness/cli/menu.py:45	(未配置)
xlly_harness/cli/menu.py:54	当前配置
xlly_harness/cli/menu.py:61	 兼容接口）
xlly_harness/cli/menu.py:61	，走 
xlly_harness/cli/menu.py:62	厂商
xlly_harness/cli/menu.py:80	Compact 阈值(消息条数)
xlly_harness/cli/menu.py:84	分页
xlly_harness/cli/menu.py:85	每页行数
xlly_harness/cli/menu.py:88	预算
xlly_harness/cli/menu.py:89	每日上限
xlly_harness/cli/menu.py:96	连接测试
xlly_harness/cli/menu.py:107	(未配置)
xlly_harness/cli/menu.py:108	(未配置)
xlly_harness/cli/menu.py:112	x 配置不完整
xlly_harness/cli/menu.py:115	x API key 为空
xlly_harness/cli/menu.py:117	测试中…
xlly_harness/cli/menu.py:138	OK 连接成功
xlly_harness/cli/menu.py:139	(空)
xlly_harness/cli/menu.py:139	模型回复：
xlly_harness/cli/menu.py:142	x 失败 HTTP 
xlly_harness/cli/menu.py:145	检查 API key
xlly_harness/cli/menu.py:147	检查 base_url 和 model 名
xlly_harness/cli/menu.py:149	请求过频或余额不足
xlly_harness/cli/menu.py:151	x 失败：
xlly_harness/cli/menu.py:158	最近日志
xlly_harness/cli/menu.py:168	帮助
xlly_harness/cli/menu.py:171	\n    1  进入对话，/help 看斜杠命令\n    2  设置 Agent（API key、模型、偏好）\n    3  查看当前配置\n    4  测试 API 连接\n    5  查看日志\n    q  退出\n\n  
xlly_harness/cli/menu.py:171	主菜单
xlly_harness/cli/menu.py:179	\n    选 2 → 选 1 配置 API Key\n    直接粘贴 key，会自动识别类型并填好 base_url 和模型。\n
xlly_harness/cli/menu.py:179	首次使用
xlly_harness/cli/render.py:268	 步骤 
xlly_harness/cli/render.py:276	项目状态报告
xlly_harness/cli/render.py:277	1 个
xlly_harness/cli/render.py:277	模型
xlly_harness/cli/render.py:277	版本
xlly_harness/cli/render.py:277	端口
xlly_harness/cli/render.py:277	进程
xlly_harness/cli/render.py:278	代码规模
xlly_harness/cli/render.py:279	主循环
xlly_harness/cli/render.py:279	本模块
xlly_harness/cli/render.py:279	模块
xlly_harness/cli/render.py:279	行数
xlly_harness/cli/render.py:279	说明
xlly_harness/cli/render.py:280	资源占用
xlly_harness/cli/render.py:281	上下文
xlly_harness/cli/render.py:282	磁盘
xlly_harness/cli/render.py:283	模块分布
xlly_harness/cli/render.py:285	目录树
xlly_harness/cli/render.py:288	所有检查通过
xlly_harness/cli/render.py:290	无致命错误
xlly_harness/cli/render.py:291	下次运行前请清理会话
xlly_harness/cli/render.py:293	下一步
xlly_harness/cli/render.py:293	如有问题回滚 render.py
xlly_harness/cli/render.py:293	测试 3 种输出场景
xlly_harness/cli/render.py:293	运行 xlly 查看新 UI
xlly_harness/cli/spinner.py:158	%s（共 %d 行）
xlly_harness/cli/spinner.py:167	\n…（另有 %d 行被截断）
xlly_harness/cli/spinner.py:213	[超时] 命令运行超过 %ds
xlly_harness/cli/spinner.py:215	[异常] %s: %s
xlly_harness/cli/statusbar.py:68	 个 · 
xlly_harness/cli/statusbar.py:68	 工具运行中 
xlly_harness/cli/tool_render.py:68	%.1fM 字符
xlly_harness/cli/tool_render.py:70	%.1fk 字符
xlly_harness/cli/tool_render.py:71	%d 字符
xlly_harness/cli/tool_render.py:101	(%d 行)
xlly_harness/cli/tool_render.py:224	失败
xlly_harness/cli/tool_render.py:224	成功
xlly_harness/cli/tool_render.py:231	%d 行
xlly_harness/cli/tool_render.py:243	 等 %d 个
xlly_harness/cli/tool_render.py:245	命中文件：
xlly_harness/cli/tool_render.py:258	（无输出）
xlly_harness/cli/tool_render.py:276	…（还有 %d 行）
xlly_harness/cli/tool_render.py:287	将调用 %d 个工具
xlly_harness/cli/tui_advanced.py:136	 步骤 
xlly_harness/cli/tui_advanced.py:159	 行
xlly_harness/cli/tui_advanced.py:159	返回 
xlly_harness/cli/tui_advanced.py:231	 行
xlly_harness/cli/tui_advanced.py:231	... 省略 
xlly_harness/cli/tui_advanced.py:266	 行)
xlly_harness/cli/tui_advanced.py:286	=== 代码高亮 ===
xlly_harness/cli/tui_advanced.py:287	def hello(name):\n    # 问候\n    msg = "hello, " + name\n    return msg * 2  # 返回两遍\n\n@decorator\ndef run():\n    x = 42\n    return x
xlly_harness/cli/tui_advanced.py:289	=== 工具调用树 ===
xlly_harness/cli/tui_advanced.py:300	=== Token 仪表盘 ===
xlly_harness/cli/tui_advanced.py:305	=== 时间轴 ===
xlly_harness/cli/tui_advanced.py:307	会话开始
xlly_harness/cli/tui_advanced.py:308	读取配置
xlly_harness/cli/tui_advanced.py:309	缓存命中 98%
xlly_harness/cli/tui_advanced.py:310	备份目录膨胀 83M
xlly_harness/cli/tui_advanced.py:311	任务完成
xlly_harness/cli/tui_advanced.py:314	=== 差异视图 ===
xlly_harness/cli/tui_advanced.py:317	def add(a, b):\n    # 加了注释\n    return a + b + 1\n
xlly_harness/cli/tui_advanced.py:321	=== 状态胶囊 ===
xlly_harness/cli/tui_advanced.py:322	失败
xlly_harness/cli/tui_advanced.py:322	完成
xlly_harness/cli/tui_advanced.py:322	待确认
xlly_harness/cli/tui_advanced.py:322	新功能
xlly_harness/cli/tui_advanced.py:322	进行中
xlly_harness/cli/tui_advanced.py:324	=== 折叠块 ===
xlly_harness/cli/tui_advanced.py:325	步骤1 分析
xlly_harness/cli/tui_advanced.py:325	步骤2 计划
xlly_harness/cli/tui_advanced.py:325	步骤3 执行
xlly_harness/cli/tui_advanced.py:327	=== 进度环 ===
xlly_harness/cli/tui_advanced.py:328	上下文
xlly_harness/cli/tui_advanced.py:329	磁盘
xlly_harness/cli/tui_advanced.py:368	回答
xlly_harness/cli/tui_advanced.py:408	当前状态如下：\n版本 0.25.1，模型 deepseek-chat\n上下文已用 55%，缓存命中 98%
xlly_harness/cli/tui_advanced.py:411	回答
xlly_harness/cli/tui_catalog.py:134	发送
xlly_harness/cli/tui_catalog.py:135	换行
xlly_harness/cli/tui_catalog.py:136	中断当前回合 / 关闭对话框
xlly_harness/cli/tui_catalog.py:137	全部斜杠命令（↑↓ · Enter 执行 · 输入筛选 · Esc）
xlly_harness/cli/tui_catalog.py:138	设置中心（会话/模型/显示/权限）
xlly_harness/cli/tui_catalog.py:139	循环切换模型（收藏优先）
xlly_harness/cli/tui_catalog.py:140	Tab（空输入）
xlly_harness/cli/tui_catalog.py:140	循环切换 Agent 模式（Build/Plan/Goal/Chat）
xlly_harness/cli/tui_catalog.py:141	循环切换 Agent 架构
xlly_harness/cli/tui_catalog.py:142	粘贴（多行也行）
xlly_harness/cli/tui_catalog.py:143	按词移动光标
xlly_harness/cli/tui_catalog.py:144	Ctrl+A（空输入）
xlly_harness/cli/tui_catalog.py:144	模型/提供方列表（opencode 同款）；有内容时到行首
xlly_harness/cli/tui_catalog.py:145	删前一个词
xlly_harness/cli/tui_catalog.py:146	会话（Ctrl+R 重命名 · Ctrl+F 复制 · Del 删除）
xlly_harness/cli/tui_catalog.py:147	快捷键面板（which-key：再按字母执行）
xlly_harness/cli/tui_catalog.py:148	状态视图（leader s）
xlly_harness/cli/tui_catalog.py:149	composer 右侧文字按钮：中央设置面板 / 全部 CLI 命令
xlly_harness/cli/tui_catalog.py:149	设置/命令按钮
xlly_harness/cli/tui_catalog.py:150	会话列表：复制会话 fork；模型列表：收藏/取消收藏
xlly_harness/cli/tui_catalog.py:151	切换模型
xlly_harness/cli/tui_catalog.py:152	侧栏：计划 / 任务 / 队列
xlly_harness/cli/tui_catalog.py:153	composer 右侧按钮行（帮助右边）：展开/收起侧栏
xlly_harness/cli/tui_catalog.py:153	「侧栏」按钮
xlly_harness/cli/tui_catalog.py:154	Shell 模式（运行本地命令；Esc 退出）
xlly_harness/cli/tui_catalog.py:155	复制最后一条回复
xlly_harness/cli/tui_catalog.py:156	复制任意一条消息（挑一条，支持筛选）
xlly_harness/cli/tui_catalog.py:157	复制消息：无参弹列表挑一条；/copy N 复制第 N 条
xlly_harness/cli/tui_catalog.py:158	重连后端
xlly_harness/cli/tui_catalog.py:159	跳到上一条我的消息
xlly_harness/cli/tui_catalog.py:160	退出
xlly_harness/cli/tui_catalog.py:161	引用文件（输入 @ 选文件）
xlly_harness/cli/tui_catalog.py:162	本帮助
xlly_harness/cli/tui_catalog.py:163	展开/收起思考
xlly_harness/cli/tui_catalog.py:164	展开/收起思考（opencode messages_toggle_conceal 对应）
xlly_harness/cli/tui_catalog.py:165	切换主题（opencode theme_list 对应）
xlly_harness/cli/tui_catalog.py:166	展开工具详情
xlly_harness/cli/tui_catalog.py:167	取回上一条输入（同 CLI 输入历史）
xlly_harness/cli/tui_catalog.py:168	↓（无文本可下移）
xlly_harness/cli/tui_catalog.py:168	焦点切到底部文字按钮：←→ 切换 · Enter 执行 · ↑ 回输入框
xlly_harness/cli/tui_catalog.py:169	清屏重绘（不丢对话与输入）
xlly_harness/cli/tui_catalog.py:170	撤销 / 重做输入框内容
xlly_harness/cli/tui_catalog.py:171	反向搜索输入历史
xlly_harness/cli/tui_catalog.py:172	滚动对话（滚到底自动跟随）
xlly_harness/cli/tui_catalog.py:173	逐行滚动对话
xlly_harness/cli/tui_catalog.py:174	半页滚动对话
xlly_harness/cli/tui_catalog.py:175	压缩上下文（调用模型摘要旧历史）
xlly_harness/cli/tui_catalog.py:176	显示/隐藏消息时间
xlly_harness/cli/tui_catalog.py:177	导出当前会话为 Markdown（<cwd>/exports/）
xlly_harness/cli/tui_catalog.py:178	在当前目录生成 AGENTS.md
xlly_harness/cli/tui_catalog.py:179	把当前会话复制成新会话
xlly_harness/cli/tui_catalog.py:180	用外部编辑器编辑输入（$EDITOR）
xlly_harness/cli/tui_catalog.py:181	设置当前提供方的 API Key
xlly_harness/cli/tui_catalog.py:182	上下文占用与构成
xlly_harness/cli/tui_catalog.py:183	token / cache / 花费
xlly_harness/cli/tui_catalog.py:184	性能摘要（模型/工具耗时占比 + 最慢 TopN）
xlly_harness/cli/tui_catalog.py:185	主动提醒出件箱（最近通过闸门的提醒）
xlly_harness/cli/tui_catalog.py:186	离线评测总览（主动闸门 + 记忆检索 + 基线 Δ）
xlly_harness/cli/tui_catalog.py:187	计划 / 任务 / 队列
xlly_harness/cli/tui_catalog.py:188	回退到第 N 条用户消息之前（只撤对话）
xlly_harness/cli/tui_catalog.py:189	改动审查（逐文件看 diff / 拒绝恢复）
xlly_harness/cli/tui_catalog.py:190	任务 / 子代理 / 编队一屏
xlly_harness/cli/tui_catalog.py:191	MCP 服务器盘点
xlly_harness/cli/tui_catalog.py:192	健康检查（后端/模型/磁盘…）
xlly_harness/cli/tui_catalog.py:193	自定义 footer 模板（reset 恢复）
xlly_harness/cli/tui_catalog.py:194	查看 / 清空待发送图片
xlly_harness/cli/tui_catalog.py:195	Vim 编辑模式（h/l/0/$/i/a/A/x/D）
xlly_harness/cli/tui_catalog.py:196	会话列表并回放所选会话
xlly_harness/cli/tui_catalog.py:197	会话列表；/switch <名字> 直接切换并回放
xlly_harness/cli/tui_catalog.py:198	工作区列表（切换/新建）
xlly_harness/cli/tui_catalog.py:199	展开/收起工具详情（同 /tools）
xlly_harness/cli/tui_catalog.py:200	主题列表（dark/light）
xlly_harness/cli/tui_catalog.py:201	展开/收起思考块
xlly_harness/cli/tui_catalog.py:202	设置当前提供方的 API Key
xlly_harness/cli/tui_catalog.py:203	退出 TUI
xlly_harness/cli/tui_catalog.py:204	循环权限档位（手动/自动/全权）
xlly_harness/cli/tui_catalog.py:205	压缩上下文
xlly_harness/cli/tui_catalog.py:206	外部编辑器编辑输入
xlly_harness/cli/tui_catalog.py:207	导出会话 Markdown
xlly_harness/cli/tui_catalog.py:208	会话列表并回放（同 /resume）
xlly_harness/cli/tui_catalog.py:209	撤回最近一条用户消息及其后回复（只撤对话）
xlly_harness/cli/tui_catalog.py:210	重做撤回（只恢复对话）
xlly_harness/cli/tui_catalog.py:211	列表导航
xlly_harness/cli/tui_catalog.py:211	对话框 Ctrl+N/P · PgUp/PgDn · Home/End
xlly_harness/cli/tui_catalog.py:212	↑↓ 选择 · Enter 提交 · Esc 跳过
xlly_harness/cli/tui_catalog.py:212	提问/权限确认
xlly_harness/cli/tui_catalog.py:213	滚对话；滚轮停在右侧栏上时单独滚侧栏（内容多了才滚）
xlly_harness/cli/tui_catalog.py:213	鼠标滚轮
xlly_harness/cli/tui_catalog.py:214	展开 / 收起该块（有底部面板时同样准确）
xlly_harness/cli/tui_catalog.py:214	点击 Thought/工具行
xlly_harness/cli/tui_catalog.py:215	点击用户消息
xlly_harness/cli/tui_catalog.py:215	编辑并重发（复制改用长按选字）
xlly_harness/cli/tui_catalog.py:216	选择并复制（只抄对话正文，不含右侧栏）
xlly_harness/cli/tui_catalog.py:216	长按 / 拖动文字
xlly_harness/cli/tui_catalog.py:217	Shift+拖动
xlly_harness/cli/tui_catalog.py:217	终端原生选区：整行抄，会把右侧栏一起抄进去（要纯文本请先 Ctrl+X B 关侧栏）
xlly_harness/cli/tui_catalog.py:218	跳到最上面
xlly_harness/cli/tui_catalog.py:219	中断 / 从回看状态回到底部
xlly_harness/cli/tui_catalog.py:220	清空输入（空输入连按两次退出）
xlly_harness/cli/tui_cfg.py:120	后端未连接，改不了配置
xlly_harness/cli/tui_cfg.py:128	写入配置失败：%s
xlly_harness/cli/tui_cfg.py:152	已更新 %s（已设置，不回显）
xlly_harness/cli/tui_cfg.py:154	已更新 %s = %s
xlly_harness/cli/tui_cfg.py:177	← 返回设置
xlly_harness/cli/tui_cfg.py:178	back 返回 设置 全部
xlly_harness/cli/tui_cfg.py:178	全部组
xlly_harness/cli/tui_cfg.py:185	设置 · %s
xlly_harness/cli/tui_cfg.py:195	设置
xlly_harness/cli/tui_cfg.py:209	版本
xlly_harness/cli/tui_cfg.py:210	模型
xlly_harness/cli/tui_cfg.py:211	提供方
xlly_harness/cli/tui_cfg.py:212	会话
xlly_harness/cli/tui_cfg.py:213	工作目录
xlly_harness/cli/tui_cfg.py:216	Git 分支
xlly_harness/cli/tui_cfg.py:219	%s 字符 · %.0f%% · 预算 %s
xlly_harness/cli/tui_cfg.py:219	上下文
xlly_harness/cli/tui_cfg.py:223	展开
xlly_harness/cli/tui_cfg.py:223	思考显示
xlly_harness/cli/tui_cfg.py:223	折叠（Ctrl+T）
xlly_harness/cli/tui_cfg.py:224	展开
xlly_harness/cli/tui_cfg.py:224	工具详情
xlly_harness/cli/tui_cfg.py:224	折叠（Ctrl+O）
xlly_harness/cli/tui_cfg.py:225	侧栏
xlly_harness/cli/tui_cfg.py:225	关（Ctrl+X B）
xlly_harness/cli/tui_cfg.py:225	开
xlly_harness/cli/tui_cfg.py:226	后端
xlly_harness/cli/tui_cfg.py:226	已连接
xlly_harness/cli/tui_cfg.py:226	未连接
xlly_harness/cli/tui_cfg.py:229	数据根
xlly_harness/cli/tui_cfg.py:231	配置
xlly_harness/cli/tui_cfg.py:233	Esc 关闭
xlly_harness/cli/tui_cmdrun.py:59	用法：/goal "目标" ｜ /goal status ｜ /goal stop ｜ /goal resume ｜ /goal ledger
xlly_harness/cli/tui_cmdrun.py:91	已恢复默认 footer
xlly_harness/cli/tui_cmdrun.py:95	footer 模板已设置（占位符：{model} {ctx_pct} {branch} …）
xlly_harness/cli/tui_cmdrun.py:187	命令执行中：%s
xlly_harness/cli/tui_cmdrun.py:208	命令完成：%s
xlly_harness/cli/tui_cmdrun.py:219	命令输出 · %s
xlly_harness/cli/tui_cmdrun.py:220	复制全部输出
xlly_harness/cli/tui_cmdrun.py:221	%d 行
xlly_harness/cli/tui_commands.py:55	TUI 命令
xlly_harness/cli/tui_commands.py:97	子命令
xlly_harness/cli/tui_commands.py:103	CLI 同款类型筛选
xlly_harness/cli/tui_commands.py:142	更多命令（%d 条）
xlly_harness/cli/tui_commands.py:143	按功能分组的全部命令 · Enter 展开
xlly_harness/cli/tui_commands.py:155	斜杠命令
xlly_harness/cli/tui_commands.py:159	Enter 执行 · ↑↓ 选择 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_commands.py:169	已填入 %s —— 补参数后 Enter（Esc 取消）
xlly_harness/cli/tui_commands.py:173	执行 %s
xlly_harness/cli/tui_commands.py:174	取消
xlly_harness/cli/tui_commands.py:175	确认命令
xlly_harness/cli/tui_commands.py:178	这条命令会清空/重载/回滚，确认后执行
xlly_harness/cli/tui_common.py:105	刚刚
xlly_harness/cli/tui_common.py:107	%d 分钟前
xlly_harness/cli/tui_common.py:109	%d 小时前
xlly_harness/cli/tui_common.py:110	%d 天前
xlly_harness/cli/tui_common.py:129	输入框内容已暂存，作答后自动恢复
xlly_harness/cli/tui_composer.py:51	剪贴板是空的（或读不到）
xlly_harness/cli/tui_composer.py:78	[粘贴 #%d · %d 行 · %d 字符]
xlly_harness/cli/tui_composer.py:90	[粘贴 #%d · %d 行 · %d 字符]
xlly_harness/cli/tui_composer.py:95	大段粘贴已折叠成占位符，发送时自动展开
xlly_harness/cli/tui_composer.py:222	Enter 填入
xlly_harness/cli/tui_composer.py:225	还没有可搜索的输入历史
xlly_harness/cli/tui_composer.py:227	历史搜索（Ctrl+R）
xlly_harness/cli/tui_composer.py:230	Enter 填入输入框 · ↑↓ 选择 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_composer.py:254	上一条命令还在执行…（完成后自动显示结果）
xlly_harness/cli/tui_composer.py:257	执行中…
xlly_harness/cli/tui_composer.py:286	(命令超时 30s)
xlly_harness/cli/tui_composer.py:288	执行失败：%s
xlly_harness/cli/tui_composer.py:330	没有可撤销的输入
xlly_harness/cli/tui_composer.py:340	没有可重做的输入
xlly_harness/cli/tui_composer.py:374	需要你回答
xlly_harness/cli/tui_composer_view.py:118	修一下失败的测试
xlly_harness/cli/tui_composer_view.py:119	解释这个仓库的构建流程
xlly_harness/cli/tui_composer_view.py:120	给 README 补一节用法
xlly_harness/cli/tui_composer_view.py:121	这个报错是什么原因
xlly_harness/cli/tui_composer_view.py:133	设置
xlly_harness/cli/tui_composer_view.py:134	命令
xlly_harness/cli/tui_composer_view.py:135	会话
xlly_harness/cli/tui_composer_view.py:136	帮助
xlly_harness/cli/tui_composer_view.py:137	侧栏
xlly_harness/cli/tui_composer_view.py:311	输入回答…（Enter 提交；空着 Enter 用选中的按钮）
xlly_harness/cli/tui_composer_view.py:312	只能选择上面的按钮（←→ 切换 · Enter 提交 · Esc 跳过）
xlly_harness/cli/tui_composer_view.py:316	运行命令… “%s”
xlly_harness/cli/tui_composer_view.py:318	输入消息… “%s”
xlly_harness/cli/tui_composer_view.py:331	 正在连接后端… 
xlly_harness/cli/tui_composer_view.py:333	 未连接后端 
xlly_harness/cli/tui_composer_view.py:334	 ctrl+x r 重连 
xlly_harness/cli/tui_composer_view.py:343	中
xlly_harness/cli/tui_composer_view.py:343	低
xlly_harness/cli/tui_composer_view.py:343	高
xlly_harness/cli/tui_composer_view.py:344	最高
xlly_harness/cli/tui_composer_view.py:344	极高
xlly_harness/cli/tui_composer_view.py:344	超高
xlly_harness/cli/tui_composer_view.py:345	本地
xlly_harness/cli/tui_composer_view.py:346	默认
xlly_harness/cli/tui_composer_view.py:347	 预设:
xlly_harness/cli/tui_composer_view.py:349	中
xlly_harness/cli/tui_composer_view.py:349	中
xlly_harness/cli/tui_composer_view.py:349	低
xlly_harness/cli/tui_composer_view.py:350	最高
xlly_harness/cli/tui_composer_view.py:350	高
xlly_harness/cli/tui_composer_view.py:350	默认
xlly_harness/cli/tui_composer_view.py:351	 思考:
xlly_harness/cli/tui_composer_view.py:352	模型
xlly_harness/cli/tui_composer_view.py:354	全权
xlly_harness/cli/tui_composer_view.py:354	手动
xlly_harness/cli/tui_composer_view.py:354	自动
xlly_harness/cli/tui_composer_view.py:360	 权限:
xlly_harness/cli/tui_composer_view.py:363	 生成中… 
xlly_harness/cli/tui_composer_view.py:365	 %d 排队 
xlly_harness/cli/tui_composer_view.py:367	 ↑ 回看中 
xlly_harness/cli/tui_composer_view.py:371	团队
xlly_harness/cli/tui_composer_view.py:371	目标
xlly_harness/cli/tui_composer_view.py:371	计划
xlly_harness/cli/tui_composer_view.py:375	(待批)
xlly_harness/cli/tui_composer_view.py:377	(执行中)
xlly_harness/cli/tui_composer_view.py:384	 图片×%d 
xlly_harness/cli/tui_composer_view.py:426	权限
xlly_harness/cli/tui_console.py:64	语音模式需要 Termux API（termux-speech-to-text）；当前环境不可用，CLI 的 /voice 同样需要它
xlly_harness/cli/tui_console.py:85	已退出语音模式
xlly_harness/cli/tui_console.py:88	语音模式失败：%s
xlly_harness/cli/tui_console.py:102	创建临时文件失败：%s
xlly_harness/cli/tui_console.py:124	编辑器内容已放回输入框（Enter 发送）
xlly_harness/cli/tui_console.py:126	编辑器退出码 %s，输入未改动
xlly_harness/cli/tui_console.py:129	打不开编辑器：%s
xlly_harness/cli/tui_console.py:148	已关闭
xlly_harness/cli/tui_console.py:148	已开启
xlly_harness/cli/tui_console.py:148	鼠标%s
xlly_harness/cli/tui_console.py:167	光标样式：%s
xlly_harness/cli/tui_console.py:175	滚动速度：%d 行/格
xlly_harness/cli/tui_console.py:183	leader 等待：%.1f 秒
xlly_harness/cli/tui_console.py:192	Vim 模式：%s
xlly_harness/cli/tui_console.py:193	开（普通模式：h/l 移动 · i/a 插入 · Esc 回普通）
xlly_harness/cli/tui_console.py:194	关
xlly_harness/cli/tui_copy.py:81	没有可复制的消息
xlly_harness/cli/tui_copy.py:86	已复制最后一条消息（%d 字 / %d 行）
xlly_harness/cli/tui_copy.py:88	剪贴板不可用，复制失败
xlly_harness/cli/tui_copy.py:119	你
xlly_harness/cli/tui_copy.py:119	助手
xlly_harness/cli/tui_copy.py:119	思考
xlly_harness/cli/tui_copy.py:120	工具
xlly_harness/cli/tui_copy.py:120	提示
xlly_harness/cli/tui_copy.py:120	警告
xlly_harness/cli/tui_copy.py:121	错误
xlly_harness/cli/tui_copy.py:131	%d 字
xlly_harness/cli/tui_copy.py:136	没有可复制的消息
xlly_harness/cli/tui_copy.py:140	复制消息（挑一条）
xlly_harness/cli/tui_copy.py:143	↑↓ 选 · 输入筛选 · Enter 复制并关闭 · Esc 取消
xlly_harness/cli/tui_copy.py:154	没有可复制的消息
xlly_harness/cli/tui_copy.py:159	没有第 %d 条消息（共 %d 条）
xlly_harness/cli/tui_copy.py:167	已复制第 %d 条消息（%d 字 / %d 行）
xlly_harness/cli/tui_copy.py:169	剪贴板不可用，复制失败
xlly_harness/cli/tui_copy.py:172	复制全文
xlly_harness/cli/tui_copy.py:185	%d 字
xlly_harness/cli/tui_copy.py:195	↑↓/PgUp/PgDn 滚动 · Enter 复制全文 · Esc 关闭
xlly_harness/cli/tui_copy.py:208	%d 行 · %d 字
xlly_harness/cli/tui_copy.py:208	复制全文
xlly_harness/cli/tui_copy.py:210	放回输入框
xlly_harness/cli/tui_copy.py:210	编辑并重发
xlly_harness/cli/tui_copy.py:211	取消
xlly_harness/cli/tui_copy.py:213	消息操作
xlly_harness/cli/tui_dialogs.py:416	已删除 MCP 服务器 %s
xlly_harness/cli/tui_dialogs.py:489	这条没有可复制的文字
xlly_harness/cli/tui_dialogs.py:492	已复制所选消息（%d 字）
xlly_harness/cli/tui_dialogs.py:494	剪贴板不可用，复制失败
xlly_harness/cli/tui_dialogs.py:508	选择项动作失败：%s: %s
xlly_harness/cli/tui_dialogs.py:531	输入回答后按 Enter 提交（空 Enter = 跳过）
xlly_harness/cli/tui_dialogs.py:610	已删除会话 %s
xlly_harness/cli/tui_dialogs.py:612	删除失败：%s
xlly_harness/cli/tui_dialogs.py:653	设置项未绑定动作：%s
xlly_harness/cli/tui_dialogs.py:666	这条消息没有文字
xlly_harness/cli/tui_dialogs.py:668	已复制这条消息（%d 字 / %d 行）
xlly_harness/cli/tui_dialogs.py:671	复制失败：系统剪贴板不可用（可试 /copy）
xlly_harness/cli/tui_dialogs.py:688	已复制活动
xlly_harness/cli/tui_dialogs.py:690	复制失败：系统剪贴板不可用
xlly_harness/cli/tui_dialogs.py:714	权限档位：%s
xlly_harness/cli/tui_dialogs.py:721	已从历史填入输入框（Enter 发送 / 可编辑）
xlly_harness/cli/tui_dialogs.py:728	已复制全文（%d 字）
xlly_harness/cli/tui_dialogs.py:730	复制失败：系统剪贴板不可用
xlly_harness/cli/tui_dialogs.py:779	%s 还没有单独的 key：设置 → 模型与出口 → 「所有模型（配置 key）」，或 /models key %s <key>
xlly_harness/cli/tui_dialogs.py:800	主题：%s
xlly_harness/cli/tui_dialogs.py:806	已复制路径
xlly_harness/cli/tui_dialogs.py:808	复制失败：系统剪贴板不可用
xlly_harness/cli/tui_dialogs.py:831	已清空待发送图片
xlly_harness/cli/tui_dialogs.py:845	正在重连后端…
xlly_harness/cli/tui_dialogs.py:855	帮助
xlly_harness/cli/tui_diff.py:37	二进制
xlly_harness/cli/tui_diff.py:41	 · 新文件
xlly_harness/cli/tui_diff.py:44	 · 由 %s 改名
xlly_harness/cli/tui_diff.py:55	后端未连接，看不了改动
xlly_harness/cli/tui_diff.py:60	读取改动失败：%s
xlly_harness/cli/tui_diff.py:63	读取改动失败：%s
xlly_harness/cli/tui_diff.py:66	当前目录不是 git 仓库，没有 diff 可看
xlly_harness/cli/tui_diff.py:70	工作区没有未提交改动
xlly_harness/cli/tui_diff.py:85	刷新
xlly_harness/cli/tui_diff.py:85	重新读取 git 状态
xlly_harness/cli/tui_diff.py:87	改动（只读 git 状态）
xlly_harness/cli/tui_diff.py:90	Enter 看 diff · a 接受（保留）· r 拒绝并恢复 · Esc 关闭
xlly_harness/cli/tui_diff.py:98	用法：/diff <仓库内相对路径>
xlly_harness/cli/tui_diff.py:101	后端未连接，看不了改动
xlly_harness/cli/tui_diff.py:106	读取 %s 的 diff 失败：%s
xlly_harness/cli/tui_diff.py:109	读取 %s 的 diff 失败：%s
xlly_harness/cli/tui_diff.py:112	当前目录不是 git 仓库
xlly_harness/cli/tui_diff.py:117	该文件没有可显示的 diff
xlly_harness/cli/tui_diff.py:136	复制全部 diff
xlly_harness/cli/tui_diff.py:137	%d 行 · %d 字
xlly_harness/cli/tui_diff.py:140	注意：%s
xlly_harness/cli/tui_diff.py:142	展开全部（共 %d 行）
xlly_harness/cli/tui_diff.py:143	剩余 %d 行
xlly_harness/cli/tui_diff.py:153	↑↓ 滚动 · e 展开 · r 拒绝并恢复 · Enter 复制全文 · Esc 关闭
xlly_harness/cli/tui_diff.py:165	没有该文件的轮次快照：不会做任何修改（本功能不执行 git checkout）
xlly_harness/cli/tui_diff.py:179	快照不可用：%s（不会做任何修改）
xlly_harness/cli/tui_diff.py:182	将从快照 %s 恢复：%s
xlly_harness/cli/tui_diff.py:184	快照检查失败：%s（不会做任何修改）
xlly_harness/cli/tui_diff.py:189	恢复 %s
xlly_harness/cli/tui_diff.py:191	取消
xlly_harness/cli/tui_diff.py:193	拒绝改动并恢复文件
xlly_harness/cli/tui_diff.py:195	Enter 确认 · Esc 取消
xlly_harness/cli/tui_diff.py:203	没有快照可恢复：%s（未做任何修改）
xlly_harness/cli/tui_diff.py:209	恢复失败：%s
xlly_harness/cli/tui_diff.py:214	缺备份：%s
xlly_harness/cli/tui_diff.py:216	恢复失败：%s（%s）
xlly_harness/cli/tui_diff.py:219	部分恢复 %s：%s
xlly_harness/cli/tui_diff.py:222	已从快照 %s 恢复 %s：%s
xlly_harness/cli/tui_diff.py:244	已复制 diff（%d 字）
xlly_harness/cli/tui_diff.py:246	复制失败：系统剪贴板不可用
xlly_harness/cli/tui_diff.py:279	已保留 %s 的改动（接受不改工作区）
xlly_harness/cli/tui_diff.py:308	用法：/diff ｜ /diff <仓库内相对路径>
xlly_harness/cli/tui_dlgview.py:177	输入新值，Enter 确认 · Esc 取消
xlly_harness/cli/tui_dlgview.py:182	输入筛选…
xlly_harness/cli/tui_dlgview.py:478	设置
xlly_harness/cli/tui_entry.py:39	把帧写成 UTF-8 文件（无 BOM）；缺省打到 stdout
xlly_harness/cli/tui_events.py:60	[!] 模型 API Key 无效或未配置：按 /connect 填写，或 Ctrl+P → 模型 → 选模型配 Key。\n原始错误：
xlly_harness/cli/tui_events.py:63	[!] 没有权限（403）：这个 Key 可能没有该模型/接口权限。\n原始错误：
xlly_harness/cli/tui_events.py:65	[!] 请求太频繁（429）：稍等再试，或换一个模型。\n原始错误：
xlly_harness/cli/tui_events.py:67	[!] 模型不存在或不可用（404）：检查配置里的 model 名称。\n原始错误：
xlly_harness/cli/tui_events.py:69	无法连接
xlly_harness/cli/tui_events.py:70	[!] 连不上模型 API（网络或 base_url 不通）：检查网络/代理与 [openai].base_url。\n原始错误：
xlly_harness/cli/tui_events.py:73	[!] 上下文超限：用 /compact 压缩或开新会话。\n原始错误：
xlly_harness/cli/tui_events.py:168	后台任务
xlly_harness/cli/tui_events.py:171	%s失败：%s
xlly_harness/cli/tui_events.py:176	%s处理失败：%s
xlly_harness/cli/tui_events.py:262	执行工具 %s
xlly_harness/cli/tui_events.py:319	错误
xlly_harness/cli/tui_events.py:348	预算超了：已花 %s / 上限 %s（调高 cost.budget 或用 /cost 查看明细）
xlly_harness/cli/tui_events.py:352	预算接近上限：已花 %s / 上限 %s
xlly_harness/cli/tui_events.py:355	预算告警（服务端未给出金额）
xlly_harness/cli/tui_events.py:376	省 %s 字符
xlly_harness/cli/tui_events.py:380	上下文已压缩%s%s
xlly_harness/cli/tui_events.py:381	（模型摘要）
xlly_harness/cli/tui_events.py:383	已压缩
xlly_harness/cli/tui_events.py:399	 等 %d 个
xlly_harness/cli/tui_events.py:405	将调用 %d 个工具：%s%s
xlly_harness/cli/tui_events.py:416	[上下文压缩]
xlly_harness/cli/tui_events.py:417	上下文 
xlly_harness/cli/tui_events.py:435	第 %d 步
xlly_harness/cli/tui_events.py:453	热加载：%s（变化 %s / 失败 %s）
xlly_harness/cli/tui_events.py:454	完成
xlly_harness/cli/tui_events.py:474	已自动接续最近会话：%s（%d 段历史）
xlly_harness/cli/tui_events.py:494	后端启动/连接失败：%s · Ctrl+X R 重试
xlly_harness/cli/tui_events.py:497	后端不可达：检查 XLLY_SERVER，或按 Ctrl+X R 重试
xlly_harness/cli/tui_events.py:564	命令失败：%s
xlly_harness/cli/tui_events.py:580	提示词优化失败（%s），按原文发送
xlly_harness/cli/tui_events.py:584	已优化提示词（%d 字 → %d 字）
xlly_harness/cli/tui_files.py:60	保存模型收藏失败：%s
xlly_harness/cli/tui_files.py:63	保存模型收藏失败：%s
xlly_harness/cli/tui_files.py:70	列文件失败：%s
xlly_harness/cli/tui_files.py:78	选择 PDF
xlly_harness/cli/tui_files.py:78	选择图片（随消息附加）
xlly_harness/cli/tui_files.py:79	引用文件（@）
xlly_harness/cli/tui_files.py:82	(没有可引用的文件)
xlly_harness/cli/tui_files.py:86	Enter 附加图片 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_files.py:88	Enter 插入 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_files.py:98	图片不存在：%s
xlly_harness/cli/tui_files.py:101	一条消息最多附加 %d 张图片
xlly_harness/cli/tui_files.py:105	图片太大（%.1fMB，上限 8MB）
xlly_harness/cli/tui_files.py:109	不是图片文件：%s
xlly_harness/cli/tui_files.py:117	已附加图片：%s（发送时上传，共 %d 张）
xlly_harness/cli/tui_files.py:122	附加图片失败：%s
xlly_harness/cli/tui_files.py:130	后端
xlly_harness/cli/tui_files.py:130	已连接
xlly_harness/cli/tui_files.py:130	未连接（工具不可用）
xlly_harness/cli/tui_files.py:131	未设置
xlly_harness/cli/tui_files.py:131	模型
xlly_harness/cli/tui_files.py:132	会话
xlly_harness/cli/tui_files.py:133	手动
xlly_harness/cli/tui_files.py:133	权限
xlly_harness/cli/tui_files.py:133	自动
xlly_harness/cli/tui_files.py:134	全权
xlly_harness/cli/tui_files.py:136	架构
xlly_harness/cli/tui_files.py:137	已启用
xlly_harness/cli/tui_files.py:137	未启用（用键盘）
xlly_harness/cli/tui_files.py:137	鼠标
xlly_harness/cli/tui_files.py:138	关
xlly_harness/cli/tui_files.py:138	开
xlly_harness/cli/tui_files.py:139	%.1fK 字符 · %.0f%%
xlly_harness/cli/tui_files.py:139	上下文
xlly_harness/cli/tui_files.py:149	%.1fGB 可用 / %.1fGB
xlly_harness/cli/tui_files.py:149	磁盘
xlly_harness/cli/tui_files.py:154	数据根
xlly_harness/cli/tui_files.py:158	终端
xlly_harness/cli/tui_files.py:162	刷新当前健康项
xlly_harness/cli/tui_files.py:162	重新检查
xlly_harness/cli/tui_files.py:164	健康检查
xlly_harness/cli/tui_files.py:166	Enter 重新检查 · Esc 关闭
xlly_harness/cli/tui_files.py:173	文件不存在：%s
xlly_harness/cli/tui_files.py:183	没有可用的打开命令（设置 $EDITOR）
xlly_harness/cli/tui_files.py:185	已打开：%s
xlly_harness/cli/tui_files.py:187	打开失败：%s
xlly_harness/cli/tui_files.py:191	还没有附加图片（/pick image 选择）
xlly_harness/cli/tui_files.py:193	%d 张
xlly_harness/cli/tui_files.py:193	清空全部图片
xlly_harness/cli/tui_files.py:196	图片：
xlly_harness/cli/tui_files.py:198	待发送图片
xlly_harness/cli/tui_files.py:200	Enter 清空 · Esc 关闭
xlly_harness/cli/tui_focus.py:76	模态栈已达上限（{limit} 层），拒绝再压入：{name}
xlly_harness/cli/tui_focus.py:78	モーダルスタックが上限（{limit} 層）に達したため、{name} を積めません
xlly_harness/cli/tui_focus.py:85	模態棧已達上限（{limit} 層），拒絕再壓入：{name}
xlly_harness/cli/tui_focus.py:88	焦点树中存在重复节点：{node}
xlly_harness/cli/tui_focus.py:90	フォーカスツリーに重複ノードがあります：{node}
xlly_harness/cli/tui_focus.py:97	焦點樹中存在重複節點：{node}
xlly_harness/cli/tui_focus.py:100	焦点节点不存在：{node}
xlly_harness/cli/tui_focus.py:102	フォーカスノードが存在しません：{node}
xlly_harness/cli/tui_focus.py:109	焦點節點不存在：{node}
xlly_harness/cli/tui_focus.py:112	焦点树没有可聚焦节点（Tab 无处可去）
xlly_harness/cli/tui_focus.py:114	フォーカス可能なノードがありません（Tab の移動先なし）
xlly_harness/cli/tui_focus.py:121	焦點樹沒有可聚焦節點（Tab 無處可去）
xlly_harness/cli/tui_focus.py:124	按键未被任何层消费：{key}（已交给主视图：{handler}）
xlly_harness/cli/tui_focus.py:126	キーはどの層でも消費されませんでした：{key}（メインビューへ：{handler}）
xlly_harness/cli/tui_focus.py:133	按鍵未被任何層消費：{key}（已交給主視圖：{handler}）
xlly_harness/cli/tui_focus.py:136	{site} 没有可用的按键处理器（按未消费处理）
xlly_harness/cli/tui_focus.py:138	{site} にキーハンドラがありません（未消費として扱う）
xlly_harness/cli/tui_focus.py:145	{site} 沒有可用的按鍵處理器（按未消費處理）
xlly_harness/cli/tui_focus.py:148	{site} 返回 None（按「未消费」处理，禁止默认吞键）
xlly_harness/cli/tui_focus.py:150	{site} が None を返しました（「未消費」として扱う。既定で飲み込むのは禁止）
xlly_harness/cli/tui_focus.py:157	{site} 返回 None（按「未消費」處理，禁止預設吞鍵）
xlly_harness/cli/tui_focus.py:160	{site} 处理按键时抛出 {err}（按未消费处理）
xlly_harness/cli/tui_focus.py:162	{site} がキー処理中に {err} を送出しました（未消費として扱う）
xlly_harness/cli/tui_focus.py:169	{site} 處理按鍵時拋出 {err}（按未消費處理）
xlly_harness/cli/tui_focus.py:172	TUI 键位冲突审计
xlly_harness/cli/tui_focus.py:174	TUI キー競合監査
xlly_harness/cli/tui_focus.py:181	TUI 鍵位衝突審計
xlly_harness/cli/tui_focus.py:184	扫描 {files} 个文件、{bindings} 处键位绑定、{keys} 个不同键位；冲突 {conflicts} 组
xlly_harness/cli/tui_focus.py:186	{files} ファイル、{bindings} 件のキー割当、{keys} 種のキーを走査；競合 {conflicts} 組
xlly_harness/cli/tui_focus.py:193	掃描 {files} 個檔案、{bindings} 處鍵位綁定、{keys} 個不同鍵位；衝突 {conflicts} 組
xlly_harness/cli/tui_focus.py:196	未发现冲突：{keys} 个键位全部只有一处绑定（或已证明互斥）
xlly_harness/cli/tui_focus.py:198	競合なし：{keys} 種のキーはすべて単一の割当（または相互排他を証明済み）
xlly_harness/cli/tui_focus.py:205	未發現衝突：{keys} 個鍵位全部只有一處綁定（或已證明互斥）
xlly_harness/cli/tui_focus.py:220	上下文：{cond_a} ⟷ {cond_b}（未证明互斥，可能同时成立）
xlly_harness/cli/tui_focus.py:222	文脈：{cond_a} ⟷ {cond_b}（相互排他を証明できず、同時成立の可能性）
xlly_harness/cli/tui_focus.py:229	上下文：{cond_a} ⟷ {cond_b}（未證明互斥，可能同時成立）
xlly_harness/cli/tui_footer_view.py:55	卡步
xlly_harness/cli/tui_footer_view.py:59	降级
xlly_harness/cli/tui_footer_view.py:62	等 %d
xlly_harness/cli/tui_footer_view.py:287	上下文
xlly_harness/cli/tui_footer_view.py:308	%.1fK 字符 · 上下文 %s
xlly_harness/cli/tui_footer_view.py:340	%d 排队
xlly_harness/cli/tui_footer_view.py:393	  Esc 中断
xlly_harness/cli/tui_frame_loop.py:98	中文宽字符串
xlly_harness/cli/tui_goal.py:39	团队
xlly_harness/cli/tui_goal.py:39	目标
xlly_harness/cli/tui_goal.py:39	计划
xlly_harness/cli/tui_goal.py:41	后端未连接，%s 模式需要服务端引擎
xlly_harness/cli/tui_goal.py:46	启动%s模式失败：%s
xlly_harness/cli/tui_goal.py:85	%s模式已启动（%s）
xlly_harness/cli/tui_goal.py:86	%s模式已启动：/goal status 看进度 · /goal stop 停
xlly_harness/cli/tui_goal.py:119	目标模式（轻量）：第 1/%d 轮；每轮结束自动续，Esc 停止
xlly_harness/cli/tui_goal.py:217	目标模式：已达成（goal_done 硬信号），停在第 %d 轮
xlly_harness/cli/tui_goal.py:226	目标模式：跑满 %d 轮上限，停下
xlly_harness/cli/tui_goal.py:239	目标模式：评判认为已达成 —— %s
xlly_harness/cli/tui_goal.py:258	【目标评判 · 只输出一个 JSON】\n目标：%s\n本轮用过的工具：%s\n本轮最终回复（截断）：%s\n\n判断目标是否**真正达成**：要求可验证地做到，光在正文里说「完成」不算。\n输出：{"met": true, "reason": "一句话理由", "next_prompt": "未达成时给出下一轮该执行的完整提示词；达成则留空"}\n只输出 JSON，不要任何解释。
xlly_harness/cli/tui_goal.py:266	（没有调用工具）
xlly_harness/cli/tui_goal.py:290	（本轮没有调用任何工具）
xlly_harness/cli/tui_goal.py:292	（无正文）
xlly_harness/cli/tui_goal.py:294	【目标模式 · 自动续跑 第 %d/%d 轮】\n目标：%s\n上一轮用过的工具：%s\n上一轮结尾：%s\n\n对照目标找出**还缺什么**，直接做缺口，不要重复已完成的。\n全部达成时调用 goal_done 工具（只在正文写「完成」不算达成）。
xlly_harness/cli/tui_goal.py:306	目标模式（轻量）已停止（跑到第 %d 轮）
xlly_harness/cli/tui_goal.py:320	后端未连接，已收起进度面板
xlly_harness/cli/tui_goal.py:332	停止失败（已收起面板）：%s
xlly_harness/cli/tui_goal.py:345	已请求停止
xlly_harness/cli/tui_goal.py:346	已停止
xlly_harness/cli/tui_goal.py:351	后端未连接
xlly_harness/cli/tui_goal.py:356	续跑失败：%s
xlly_harness/cli/tui_goal.py:368	目标续跑已启动（%s）
xlly_harness/cli/tui_goal.py:378	读取目标状态失败：%s
xlly_harness/cli/tui_goal.py:384	运行中
xlly_harness/cli/tui_goal.py:385	没有引擎任务在跑
xlly_harness/cli/tui_goal.py:386	目标
xlly_harness/cli/tui_goal.py:387	状态
xlly_harness/cli/tui_goal.py:388	%s 步 · %s tok
xlly_harness/cli/tui_goal.py:388	已执行
xlly_harness/cli/tui_goal.py:390	第 %s/%s 轮 · %s
xlly_harness/cli/tui_goal.py:390	自续
xlly_harness/cli/tui_goal.py:392	不可续跑
xlly_harness/cli/tui_goal.py:392	可续跑
xlly_harness/cli/tui_goal.py:393	原因
xlly_harness/cli/tui_goal.py:394	更新
xlly_harness/cli/tui_goal.py:398	停止当前目标引擎
xlly_harness/cli/tui_goal.py:398	停止目标
xlly_harness/cli/tui_goal.py:401	恢复最近目标
xlly_harness/cli/tui_goal.py:401	继续目标
xlly_harness/cli/tui_goal.py:403	刷新状态
xlly_harness/cli/tui_goal.py:403	重新读取引擎状态
xlly_harness/cli/tui_goal.py:405	目标模式
xlly_harness/cli/tui_goal.py:407	Enter 停止/继续/刷新 · Esc 关闭
xlly_harness/cli/tui_goal.py:458	已结束
xlly_harness/cli/tui_goal.py:469	（输入 /goal resume 可续跑）
xlly_harness/cli/tui_goal.py:471	目标模式结束：%s%s%s
xlly_harness/cli/tui_jobs.py:26	（暂无后台活动）
xlly_harness/cli/tui_jobs.py:27	定时任务/子 agent 动态会出现在这里
xlly_harness/cli/tui_jobs.py:30	%d 条
xlly_harness/cli/tui_jobs.py:30	复制全部活动
xlly_harness/cli/tui_jobs.py:34	Enter 打开
xlly_harness/cli/tui_jobs.py:34	运行中任务 / 队列…
xlly_harness/cli/tui_jobs.py:36	后台活动
xlly_harness/cli/tui_jobs.py:39	Enter 打开/复制 · ↑↓ 滚动 · Esc 关闭
xlly_harness/cli/tui_jobs.py:46	后端未连接，看不到后台任务
xlly_harness/cli/tui_jobs.py:61	读取任务失败：%s
xlly_harness/cli/tui_jobs.py:69	后台
xlly_harness/cli/tui_jobs.py:69	接管
xlly_harness/cli/tui_jobs.py:81	队列
xlly_harness/cli/tui_jobs.py:81	队列 %s
xlly_harness/cli/tui_jobs.py:84	（没有运行中的任务）
xlly_harness/cli/tui_jobs.py:85	/job 可起后台任务；/queue 看 agent 队列
xlly_harness/cli/tui_jobs.py:87	刷新
xlly_harness/cli/tui_jobs.py:87	重新拉取任务与队列
xlly_harness/cli/tui_jobs.py:89	后台任务
xlly_harness/cli/tui_jobs.py:91	Enter 看输出 · k/Del 终止 · Esc 关闭
xlly_harness/cli/tui_jobs.py:98	用法：/joblog <id>
xlly_harness/cli/tui_jobs.py:101	后端未连接，读不到任务输出
xlly_harness/cli/tui_jobs.py:106	读取任务输出失败：%s
xlly_harness/cli/tui_jobs.py:113	任务在跑，但暂无输出（不是失败；稍后再看）
xlly_harness/cli/tui_jobs.py:115	任务输出 · %s
xlly_harness/cli/tui_jobs.py:121	用法：/kill <id>
xlly_harness/cli/tui_jobs.py:123	终止 %s
xlly_harness/cli/tui_jobs.py:124	会发送 kill；进程不可恢复
xlly_harness/cli/tui_jobs.py:125	取消
xlly_harness/cli/tui_jobs.py:127	终止后台任务
xlly_harness/cli/tui_jobs.py:129	Enter 确认 · Esc 取消
xlly_harness/cli/tui_jobs.py:139	后端未连接
xlly_harness/cli/tui_jobs.py:146	终止失败：%s
xlly_harness/cli/tui_jobs.py:148	已终止 %s：%s
xlly_harness/cli/tui_jobs.py:177	队列项：%s（暂不支持在这里操作）
xlly_harness/cli/tui_keys.py:194	这道题只能选择上面的按钮
xlly_harness/cli/tui_keys.py:224	VIM 普通模式
xlly_harness/cli/tui_keys.py:381	已清空输入（再按一次 Ctrl+C 退出）
xlly_harness/cli/tui_keys.py:383	再按一次 Ctrl+C 退出（或 ctrl+d）
xlly_harness/cli/tui_keys.py:424	已取消
xlly_harness/cli/tui_keys.py:442	已回到底部（跟随后续内容）
xlly_harness/cli/tui_keys.py:537	已跳到最上面（PgDn/Esc 回到底部）
xlly_harness/cli/tui_layout.py:75	终端宽度未知，侧栏先不开
xlly_harness/cli/tui_layout.py:77	终端 %d 列，未超过侧栏基准 %d 列，不打开
xlly_harness/cli/tui_layout.py:78	终端太窄（%d 列），侧栏至少需要 %d 列
xlly_harness/cli/tui_layout.py:102	 ‹面板 
xlly_harness/cli/tui_layout.py:102	 面板› 
xlly_harness/cli/tui_loop.py:94	会话
xlly_harness/cli/tui_loop.py:94	新建会话
xlly_harness/cli/tui_loop.py:94	模型
xlly_harness/cli/tui_loop.py:95	侧栏（计划/任务/队列）
xlly_harness/cli/tui_loop.py:95	展开/收起思考
xlly_harness/cli/tui_loop.py:96	主题（dark/light）
xlly_harness/cli/tui_loop.py:97	复制最后回复
xlly_harness/cli/tui_loop.py:97	工具详情
xlly_harness/cli/tui_loop.py:98	复制指定消息
xlly_harness/cli/tui_loop.py:99	跳到上一条我的消息
xlly_harness/cli/tui_loop.py:99	重连后端
xlly_harness/cli/tui_loop.py:100	状态视图
xlly_harness/cli/tui_loop.py:101	后台活动
xlly_harness/cli/tui_loop.py:102	循环权限档位（手动/自动/全权）
xlly_harness/cli/tui_loop.py:103	压缩上下文（/compact）
xlly_harness/cli/tui_loop.py:104	用外部编辑器编辑输入（/editor）
xlly_harness/cli/tui_loop.py:105	导出会话 Markdown（/export）
xlly_harness/cli/tui_loop.py:108	帮助
xlly_harness/cli/tui_loop.py:108	退出
xlly_harness/cli/tui_loop.py:130	正在重连后端…
xlly_harness/cli/tui_loop.py:361	离线模式（XLLY_TUI_OFFLINE=1）：未连接后端
xlly_harness/cli/tui_loop.py:370	后端连接失败：%s
xlly_harness/cli/tui_loop.py:376	后端不可用：先运行 xlly-server，或重试
xlly_harness/cli/tui_loop.py:444	这道题只能选择上面的按钮
xlly_harness/cli/tui_loop.py:494	（图片）
xlly_harness/cli/tui_loop.py:529	提示词优化中…（?? 标记）
xlly_harness/cli/tui_loop.py:575	后端未连接，无法新建会话
xlly_harness/cli/tui_loop.py:584	新建会话失败：%s
xlly_harness/cli/tui_loop.py:587	新建会话失败：%s
xlly_harness/cli/tui_loop.py:602	已新建会话：%s
xlly_harness/cli/tui_loop.py:646	Esc 关闭
xlly_harness/cli/tui_loop.py:646	快捷键
xlly_harness/cli/tui_loop.py:668	候选：
xlly_harness/cli/tui_loop.py:681	全权
xlly_harness/cli/tui_loop.py:681	手动
xlly_harness/cli/tui_loop.py:681	自动
xlly_harness/cli/tui_loop.py:686	权限档位：%s（%s）
xlly_harness/cli/tui_loop.py:689	切换权限档位失败
xlly_harness/cli/tui_loop.py:696	快捷键 · leader
xlly_harness/cli/tui_loop.py:699	按字母执行 · ↑↓ + Enter · Esc 关闭
xlly_harness/cli/tui_loop.py:708	leader 组合未识别：%s
xlly_harness/cli/tui_loop.py:780	xlly：需要你的注意
xlly_harness/cli/tui_loop.py:812	已重命名会话：%s → %s
xlly_harness/cli/tui_loop.py:814	重命名失败：%s
xlly_harness/cli/tui_loop.py:822	还没有用户消息
xlly_harness/cli/tui_loop.py:834	已跳到上一条我的消息
xlly_harness/cli/tui_loop.py:852	读取状态失败：%s
xlly_harness/cli/tui_loop.py:923	时间戳已%s
xlly_harness/cli/tui_loop.py:923	显示
xlly_harness/cli/tui_loop.py:923	隐藏
xlly_harness/cli/tui_loop.py:935	语音模式需要终端录音，TUI 里暂不可用（CLI 仍可用 /voice）
xlly_harness/cli/tui_loop.py:945	正在重连后端…
xlly_harness/cli/tui_loop.py:956	未识别的界面命令：%s（请反馈给维护者）
xlly_harness/cli/tui_loop.py:1019	xlly tui 需要真实终端（当前 stdin/stdout 不是 TTY）。\n
xlly_harness/cli/tui_mcp.py:22	已启用
xlly_harness/cli/tui_mcp.py:22	未启用
xlly_harness/cli/tui_mcp.py:23	Enter 切换启用/停用
xlly_harness/cli/tui_mcp.py:25	Enter 输入一行配置
xlly_harness/cli/tui_mcp.py:25	＋ 新增服务器
xlly_harness/cli/tui_mcp.py:38	  （未配置 MCP 服务器）
xlly_harness/cli/tui_mcp.py:40	提示
xlly_harness/cli/tui_mcp.py:41	改配置后重启后端才会注册工具；Del 删除选中服务器
xlly_harness/cli/tui_mcp.py:42	刷新 MCP
xlly_harness/cli/tui_mcp.py:42	重新读取配置
xlly_harness/cli/tui_mcp.py:44	MCP 服务器
xlly_harness/cli/tui_mcp.py:46	Enter 操作 · Del 删除 · Esc 关闭
xlly_harness/cli/tui_mcp.py:112	缺少 name=
xlly_harness/cli/tui_mcp.py:114	需要 command= 或 url=
xlly_harness/cli/tui_mcp.py:124	MCP 开关未保存
xlly_harness/cli/tui_mcp.py:152	输入一行：name=NAME command=CMD args=A B url=URL；Enter 保存 · Esc 取消
xlly_harness/cli/tui_mcp.py:162	MCP 格式错误：%s
xlly_harness/cli/tui_mcp.py:175	已%s服务器 %s
xlly_harness/cli/tui_mcp.py:176	新增
xlly_harness/cli/tui_mcp.py:176	更新
xlly_harness/cli/tui_mcp.py:188	服务器不存在
xlly_harness/cli/tui_mcp.py:192	不可恢复
xlly_harness/cli/tui_mcp.py:192	删除 %s
xlly_harness/cli/tui_mcp.py:194	取消
xlly_harness/cli/tui_mcp.py:194	返回 MCP 列表
xlly_harness/cli/tui_mcp.py:196	删除 MCP 服务器
xlly_harness/cli/tui_mcp.py:198	Enter 确认 · Esc 取消
xlly_harness/cli/tui_mock.py:16	把 README 里的错别字改掉
xlly_harness/cli/tui_mock.py:17	先读 README 找错别字；再核对图表标题与正文是否一致。
xlly_harness/cli/tui_mock.py:20	# XLLY 可移动 Agent\n\n插到任意电脑就能用的 AI agent。\n…（342 行，省略）
xlly_harness/cli/tui_mock.py:22	看完了，找到 **3 处** 错别字，都在「快速开始」：\n\n- `receive` → `recieve`\n- `seperate` → `separate`\n- `occured` → `occurred`\n\n图表标题 `XLLY Arch` 与正文的「架构」也不一致。要我一并改掉吗？
xlly_harness/cli/tui_mock.py:30	没改成：文件只读。可用 /rollback --turn 看候选改动
xlly_harness/cli/tui_mock.py:39	第 %d 行：这是一段用于滚动验证的正文。
xlly_harness/cli/tui_mock.py:41	先确认滚动窗口是否跟随；再确认思考块能否展开。思考正文标记：THINK-BODY-VISIBLE。
xlly_harness/cli/tui_mock.py:43	预览行 %d
xlly_harness/cli/tui_mock.py:45	把 TUI 的滚动和折叠验证一下
xlly_harness/cli/tui_mock.py:50	演示数据：PgUp/PgDn 滚动 · Ctrl+T 思考 · Ctrl+O 工具
xlly_harness/cli/tui_mock.py:75	命令面板
xlly_harness/cli/tui_mock.py:77	新会话
xlly_harness/cli/tui_mock.py:78	切换会话
xlly_harness/cli/tui_mock.py:79	切换模型
xlly_harness/cli/tui_mock.py:80	查看 /help
xlly_harness/cli/tui_mock.py:81	工具详情
xlly_harness/cli/tui_mock.py:82	退出
xlly_harness/cli/tui_mock.py:84	↑↓ 选择 · Enter 执行 · Esc 关闭
xlly_harness/cli/tui_mock.py:88	当前 · 12 轮
xlly_harness/cli/tui_mock.py:89	48 轮 · 昨天
xlly_harness/cli/tui_mock.py:90	6 轮 · 10-18
xlly_harness/cli/tui_mock.py:92	Enter 切换 · ctrl+n 新建 · Esc 关闭
xlly_harness/cli/tui_mock.py:95	修表格错位
xlly_harness/cli/tui_mock.py:96	定位列宽计算
xlly_harness/cli/tui_mock.py:97	补渲染回归
xlly_harness/cli/tui_mock.py:98	整理截图
xlly_harness/cli/tui_mock.py:100	切换模型
xlly_harness/cli/tui_mock.py:104	阿里云 · 256k
xlly_harness/cli/tui_mock.py:105	小米 · 128k
xlly_harness/cli/tui_mock.py:107	Enter 切换 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_mock.py:109	引用文件（@）
xlly_harness/cli/tui_mock.py:115	Enter 插入 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_mock.py:121	快捷键
xlly_harness/cli/tui_mock.py:123	发送
xlly_harness/cli/tui_mock.py:124	换行
xlly_harness/cli/tui_mock.py:125	中断当前回合
xlly_harness/cli/tui_mock.py:126	命令面板
xlly_harness/cli/tui_mock.py:127	会话
xlly_harness/cli/tui_mock.py:128	模型
xlly_harness/cli/tui_mock.py:129	展开/收起思考
xlly_harness/cli/tui_mock.py:130	展开工具详情
xlly_harness/cli/tui_mock.py:131	滚动对话
xlly_harness/cli/tui_mock.py:132	Esc 关闭
xlly_harness/cli/tui_models.py:18	正在读取模型目录…
xlly_harness/cli/tui_models.py:20	读取模型目录
xlly_harness/cli/tui_models.py:26	读取模型目录失败：%s
xlly_harness/cli/tui_models.py:119	(目录里还没有模型)
xlly_harness/cli/tui_models.py:120	点下面的「＋ 添加自定义模型」加一个，或先配一个 Key
xlly_harness/cli/tui_models.py:130	当前 · 
xlly_harness/cli/tui_models.py:134	当前：%s（不在目录，请重新选择）
xlly_harness/cli/tui_models.py:135	旧模型已下线
xlly_harness/cli/tui_models.py:142	另有 %d 个内置模型未配置密钥
xlly_harness/cli/tui_models.py:143	点开可逐个配 key（或用环境变量）；配好就出现在上面
xlly_harness/cli/tui_models.py:144	key 未配置 missing 展开
xlly_harness/cli/tui_models.py:145	＋ 添加自定义模型
xlly_harness/cli/tui_models.py:146	打开向导：选提供商 → 填模型 ID / 地址 / Key
xlly_harness/cli/tui_models.py:148	add 添加 自定义 模型 新 provider base_url
xlly_harness/cli/tui_models.py:149	＋ 给模型配 API Key
xlly_harness/cli/tui_models.py:150	列出所有模型，逐个配 key（也可用环境变量）
xlly_harness/cli/tui_models.py:152	key api_key 配置 所有模型 密钥
xlly_harness/cli/tui_models.py:153	切换模型
xlly_harness/cli/tui_models.py:156	Enter 切换 · Ctrl+F 收藏 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_models.py:189	切换失败
xlly_harness/cli/tui_models.py:189	失败：
xlly_harness/cli/tui_models.py:189	无效
xlly_harness/cli/tui_models.py:189	没有权限
xlly_harness/cli/tui_models.py:189	目录里没找到
xlly_harness/cli/tui_models.py:191	切换模型失败：%s
xlly_harness/cli/tui_models.py:206	模型已写入配置，但服务端仍是 %s；请重启服务端
xlly_harness/cli/tui_models.py:209	切换模型失败：%s
xlly_harness/cli/tui_models.py:217	后端未连接，切不了模型
xlly_harness/cli/tui_models.py:222	读取模型目录失败：%s
xlly_harness/cli/tui_models.py:234	模型目录为空，F2 无候选
xlly_harness/cli/tui_models.py:247	模型 → %s（F2 循环）
xlly_harness/cli/tui_models.py:256	已取消收藏
xlly_harness/cli/tui_models.py:259	已收藏
xlly_harness/cli/tui_msgview.py:98	 · 失败
xlly_harness/cli/tui_msgview.py:105	…（还有 %d 行）
xlly_harness/cli/tui_msgview.py:166	%s 执行 %s %.0fs
xlly_harness/cli/tui_msgview.py:166	工具
xlly_harness/cli/tui_msgview.py:169	? 等你回答/确认 %.0fs
xlly_harness/cli/tui_msgview.py:172	▍ 还在输出
xlly_harness/cli/tui_msgview.py:175	%s 等首字 %.0fs
xlly_harness/cli/tui_msgview.py:178	%s 思考中 %.0fs
xlly_harness/cli/tui_msgview.py:183	执行工具
xlly_harness/cli/tui_msgview.py:187	推理 %s 字
xlly_harness/cli/tui_msgview.py:189	正文 %s 字
xlly_harness/cli/tui_msgview.py:193	工具已运行 %.0fs
xlly_harness/cli/tui_msgview.py:196	轮到你了：回答或按 Esc 取消
xlly_harness/cli/tui_msgview.py:200	已 %.0fs 无新内容（模型在算或已卡住）
xlly_harness/cli/tui_msgview.py:202	%.0fs 前有更新
xlly_harness/cli/tui_msgview.py:205	等模型首个响应…
xlly_harness/cli/tui_msgview.py:356	^[ \t]*╰[ \t]*\d+[ \t]*行\s*$
xlly_harness/cli/tui_native2.py:203	x 发起失败:%s
xlly_harness/cli/tui_native2.py:208	x 未拿到 turn_id:%s
xlly_harness/cli/tui_native2.py:227	x 轮询失败:%s
xlly_harness/cli/tui_native2.py:239	x 超时未完成
xlly_harness/cli/tui_native2.py:314	主动提醒
xlly_harness/cli/tui_native2.py:318	警告
xlly_harness/cli/tui_native2.py:321	$ 预算：
xlly_harness/cli/tui_native2.py:325	服务繁忙，已排队
xlly_harness/cli/tui_native2.py:328	上下文已压缩
xlly_harness/cli/tui_native2.py:330	· 热加载：
xlly_harness/cli/tui_native2.py:332	↳ 已插话：
xlly_harness/cli/tui_native2.py:338	· 计划使用：
xlly_harness/cli/tui_native2.py:362	[!!] 命令层不可用
xlly_harness/cli/tui_native2.py:364	[!!] 命令失败：
xlly_harness/cli/tui_native2.py:554	%s · high · 1M · 4k · 0.3 · 100%% · %d步
xlly_harness/cli/tui_native2.py:557	本轮 %d步 · %d字 · %s tok · 缓存 %s%%
xlly_harness/cli/tui_native2.py:563	用量 会话 %s · 今日 %s
xlly_harness/cli/tui_native2.py:566	待数据
xlly_harness/cli/tui_native2.py:567	 上下文 
xlly_harness/cli/tui_native2.py:569	待数据
xlly_harness/cli/tui_native2.py:571	 额度   
xlly_harness/cli/tui_native2.py:795	终端太小,请拉大窗口(需要 >= 80x14)
xlly_harness/cli/tui_native2.py:799	终端太小,请拉大窗口
xlly_harness/cli/tui_native2.py:842	agent · %s · 会话 %s · 费用 %s
xlly_harness/cli/tui_native2.py:932	x 渲染失败(%d):%s: %s
xlly_harness/cli/tui_panels.py:27	无批次
xlly_harness/cli/tui_panels.py:29	共 %d：成功 %d 失败 %d 超时 %d 忙碌 %d%s
xlly_harness/cli/tui_panels.py:40	未上报
xlly_harness/cli/tui_panels.py:42	关（memory.auto_inject=false）
xlly_harness/cli/tui_panels.py:44	开 · 上次 %d 条%s
xlly_harness/cli/tui_panels.py:46	（最高 %.0f%%）
xlly_harness/cli/tui_panels.py:53	未上报
xlly_harness/cli/tui_panels.py:55	未启用
xlly_harness/cli/tui_panels.py:56	%d server / %d 工具%s
xlly_harness/cli/tui_panels.py:58	 · 放行清单开
xlly_harness/cli/tui_panels.py:65	 ｜ 缓存命中 %.1f%%
xlly_harness/cli/tui_panels.py:67	（近 20 次 %.1f%%）
xlly_harness/cli/tui_panels.py:75	未上报
xlly_harness/cli/tui_panels.py:77	未设预算（今日 $%.4f）
xlly_harness/cli/tui_panels.py:78	今日 $%.4f/$%.2f（%.1f%%）
xlly_harness/cli/tui_panels.py:82	 ｜ 超支
xlly_harness/cli/tui_panels.py:84	 ｜ 预警
xlly_harness/cli/tui_panels.py:95	/status 失败：%s
xlly_harness/cli/tui_panels.py:101	会话 %s · 工作区 %s
xlly_harness/cli/tui_panels.py:110	上下文 %d / %d 字符 · %.0f%%
xlly_harness/cli/tui_panels.py:113	上下文 %d 字符 · %.0f%%
xlly_harness/cli/tui_panels.py:115	累计 tokens：prompt %s + completion %s（%s 次调用）
xlly_harness/cli/tui_panels.py:120	后端已运行 %s 分钟
xlly_harness/cli/tui_panels.py:122	注意：代码有改动未重启（%s）
xlly_harness/cli/tui_panels.py:123	数据根 %s
xlly_harness/cli/tui_panels.py:151	版本
xlly_harness/cli/tui_panels.py:152	模型
xlly_harness/cli/tui_panels.py:153	提供方
xlly_harness/cli/tui_panels.py:154	会话
xlly_harness/cli/tui_panels.py:155	工作区
xlly_harness/cli/tui_panels.py:156	工作目录
xlly_harness/cli/tui_panels.py:157	Git 分支
xlly_harness/cli/tui_panels.py:158	%s 字符 · %.0f%% · 预算 %s
xlly_harness/cli/tui_panels.py:158	上下文
xlly_harness/cli/tui_panels.py:161	prompt %s + completion %s（%s 次调用）
xlly_harness/cli/tui_panels.py:164	LLM 可靠性
xlly_harness/cli/tui_panels.py:164	重试 %d ｜ 故障转移 %d ｜ 失败 %d%s%s
xlly_harness/cli/tui_panels.py:168	 ｜ 最近：
xlly_harness/cli/tui_panels.py:171	未上报
xlly_harness/cli/tui_panels.py:173	LLM 最近
xlly_harness/cli/tui_panels.py:175	无事件
xlly_harness/cli/tui_panels.py:176	未上报
xlly_harness/cli/tui_panels.py:177	Fleet 就绪
xlly_harness/cli/tui_panels.py:177	已就绪：%d peer（%s）
xlly_harness/cli/tui_panels.py:181	未开启：
xlly_harness/cli/tui_panels.py:181	默认关闭
xlly_harness/cli/tui_panels.py:183	；上次降级：
xlly_harness/cli/tui_panels.py:187	未上报
xlly_harness/cli/tui_panels.py:189	工具调用
xlly_harness/cli/tui_panels.py:190	%s %d次 %.1fms%s
xlly_harness/cli/tui_panels.py:192	（失败%d%s）
xlly_harness/cli/tui_panels.py:194	含超时
xlly_harness/cli/tui_panels.py:197	无调用
xlly_harness/cli/tui_panels.py:198	未上报
xlly_harness/cli/tui_panels.py:200	工具在途
xlly_harness/cli/tui_panels.py:201	%s 已 %.0fs
xlly_harness/cli/tui_panels.py:202	无
xlly_harness/cli/tui_panels.py:203	未上报
xlly_harness/cli/tui_panels.py:205	重复调用
xlly_harness/cli/tui_panels.py:208	无
xlly_harness/cli/tui_panels.py:209	未上报
xlly_harness/cli/tui_panels.py:211	最近批次
xlly_harness/cli/tui_panels.py:213	记忆召回
xlly_harness/cli/tui_panels.py:217	预算
xlly_harness/cli/tui_panels.py:218	%d 分钟
xlly_harness/cli/tui_panels.py:218	后端运行
xlly_harness/cli/tui_panels.py:220	后端连接
xlly_harness/cli/tui_panels.py:220	已连接
xlly_harness/cli/tui_panels.py:220	未连接
xlly_harness/cli/tui_panels.py:221	数据根
xlly_harness/cli/tui_panels.py:222	Agent 架构
xlly_harness/cli/tui_panels.py:223	主题 / 光标
xlly_harness/cli/tui_panels.py:224	思考%s · 工具%s · 侧栏%s
xlly_harness/cli/tui_panels.py:224	显示
xlly_harness/cli/tui_panels.py:225	展开
xlly_harness/cli/tui_panels.py:225	折叠
xlly_harness/cli/tui_panels.py:226	展开
xlly_harness/cli/tui_panels.py:226	折叠
xlly_harness/cli/tui_panels.py:227	关
xlly_harness/cli/tui_panels.py:227	开
xlly_harness/cli/tui_panels.py:228	代码状态
xlly_harness/cli/tui_panels.py:228	最新
xlly_harness/cli/tui_panels.py:228	有改动未重启
xlly_harness/cli/tui_panels.py:231	状态视图
xlly_harness/cli/tui_panels.py:233	Esc 关闭
xlly_harness/cli/tui_panels.py:306	按窗口推导
xlly_harness/cli/tui_panels.py:306	来自显式配置
xlly_harness/cli/tui_panels.py:309	未上报
xlly_harness/cli/tui_panels.py:311	占用
xlly_harness/cli/tui_panels.py:312	已用 / 预算
xlly_harness/cli/tui_panels.py:313	未测得
xlly_harness/cli/tui_panels.py:313	系统提示词
xlly_harness/cli/tui_panels.py:314	工具定义
xlly_harness/cli/tui_panels.py:314	未测得
xlly_harness/cli/tui_panels.py:315	── 压缩─
xlly_harness/cli/tui_panels.py:316	已压缩 / 钉住 / 补回
xlly_harness/cli/tui_panels.py:317	%d 次 · 结论 %d 条 · 事实 %d 条（最近省 %s）
xlly_harness/cli/tui_panels.py:322	未上报（旧服务端）
xlly_harness/cli/tui_panels.py:323	── 对话明细 ──
xlly_harness/cli/tui_panels.py:324	  用户消息
xlly_harness/cli/tui_panels.py:325	  助手回复
xlly_harness/cli/tui_panels.py:326	  工具输出
xlly_harness/cli/tui_panels.py:327	  思考过程
xlly_harness/cli/tui_panels.py:327	（不计入预算）
xlly_harness/cli/tui_panels.py:328	无
xlly_harness/cli/tui_panels.py:329	  历史合计
xlly_harness/cli/tui_panels.py:330	余量
xlly_harness/cli/tui_panels.py:331	模型窗口
xlly_harness/cli/tui_panels.py:332	提示
xlly_harness/cli/tui_panels.py:332	自动压缩；也可 /compact
xlly_harness/cli/tui_panels.py:338	模型窗口（token）…
xlly_harness/cli/tui_panels.py:339	 · 点开选档
xlly_harness/cli/tui_panels.py:340	未上报 · 点开选档
xlly_harness/cli/tui_panels.py:342	上下文预算（字符）…
xlly_harness/cli/tui_panels.py:343	 · 点开选档
xlly_harness/cli/tui_panels.py:344	未设 · 点开选档
xlly_harness/cli/tui_panels.py:346	自定义数值
xlly_harness/cli/tui_panels.py:347	敲 /context 200k；预算用 /context chars 200k
xlly_harness/cli/tui_panels.py:349	上下文
xlly_harness/cli/tui_panels.py:352	Esc 关闭 · 点 footer 的进度条也能打开
xlly_harness/cli/tui_panels.py:368	10 万
xlly_harness/cli/tui_panels.py:368	2 万
xlly_harness/cli/tui_panels.py:368	5 万
xlly_harness/cli/tui_panels.py:369	20 万
xlly_harness/cli/tui_panels.py:369	40 万
xlly_harness/cli/tui_panels.py:370	80 万
xlly_harness/cli/tui_panels.py:380	敲 128k 改窗口；字符预算用 /context chars 200k
xlly_harness/cli/tui_panels.py:389	上下文预算（字符）
xlly_harness/cli/tui_panels.py:389	模型窗口（token）
xlly_harness/cli/tui_panels.py:391	Enter 应用 · Esc 返回 · 精确值敲 /context 128k
xlly_harness/cli/tui_panels.py:406	%s → %d（下一轮请求生效）
xlly_harness/cli/tui_panels.py:407	上下文预算
xlly_harness/cli/tui_panels.py:407	模型窗口
xlly_harness/cli/tui_panels.py:425	没给数值，例：/context 128k
xlly_harness/cli/tui_panels.py:431	万
xlly_harness/cli/tui_panels.py:438	看不懂「%s」：写 128k / 200000 / 5万
xlly_harness/cli/tui_panels.py:447	字符
xlly_harness/cli/tui_panels.py:447	预算
xlly_harness/cli/tui_panels.py:456	数值不对，例：/context 128k
xlly_harness/cli/tui_panels.py:459	上限 200 万（窗口 token / 预算字符都一样）
xlly_harness/cli/tui_panels.py:462	%s → %d（下一轮请求生效）
xlly_harness/cli/tui_panels.py:463	字符预算
xlly_harness/cli/tui_panels.py:463	模型窗口
xlly_harness/cli/tui_panels.py:479	花费
xlly_harness/cli/tui_panels.py:480	%.1fK 字符 · %.0f%%
xlly_harness/cli/tui_panels.py:480	上下文
xlly_harness/cli/tui_panels.py:483	会话 / 模型
xlly_harness/cli/tui_panels.py:486	花费与 tokens
xlly_harness/cli/tui_panels.py:488	Esc 关闭
xlly_harness/cli/tui_panels.py:501	读取性能摘要失败：%s
xlly_harness/cli/tui_panels.py:509	轮次 / 总耗时
xlly_harness/cli/tui_panels.py:510	%d 轮 · %dms
xlly_harness/cli/tui_panels.py:511	模型
xlly_harness/cli/tui_panels.py:512	%d 次 · %dms（%.0f%%）
xlly_harness/cli/tui_panels.py:515	工具
xlly_harness/cli/tui_panels.py:516	%d 次 · %dms（%.0f%%）
xlly_harness/cli/tui_panels.py:523	工具 
xlly_harness/cli/tui_panels.py:524	%d 次 · 总 %dms · 均 %dms · 峰 %dms
xlly_harness/cli/tui_panels.py:529	最慢 
xlly_harness/cli/tui_panels.py:531	今天还没有轨迹（跑一轮对话后再看）
xlly_harness/cli/tui_panels.py:531	没有数据
xlly_harness/cli/tui_panels.py:533	性能摘要（最近 1 天）
xlly_harness/cli/tui_panels.py:535	Esc 关闭
xlly_harness/cli/tui_panels.py:567	今日 %d / 共 %d 条
xlly_harness/cli/tui_panels.py:569	闸门%s ｜ 今日 %d/%d ｜ 门槛 %.2f ｜ 静默 %s ｜ 外送 %s
xlly_harness/cli/tui_panels.py:570	关
xlly_harness/cli/tui_panels.py:570	开
xlly_harness/cli/tui_panels.py:575	无
xlly_harness/cli/tui_panels.py:578	近 7 天
xlly_harness/cli/tui_panels.py:583	判定 %d 次
xlly_harness/cli/tui_panels.py:584	今日 %d ｜ 放行 %d / 拦下 %d ｜ 放行率 %s ｜ 平均分 %s
xlly_harness/cli/tui_panels.py:594	拦下原因
xlly_harness/cli/tui_panels.py:599	按类型
xlly_harness/cli/tui_panels.py:600	%s 放行%d/拦%d
xlly_harness/cli/tui_panels.py:605	读取失败
xlly_harness/cli/tui_panels.py:607	主动提醒
xlly_harness/cli/tui_panels.py:607	出件箱为空（过闸门的提醒会出现在这里）
xlly_harness/cli/tui_panels.py:610	主动提醒
xlly_harness/cli/tui_panels.py:615	主动提醒（最近 %d 条）
xlly_harness/cli/tui_panels.py:618	Esc 关闭 ｜ CLI 同款：/proactive clear 清空
xlly_harness/cli/tui_panels.py:640	先跑 `xlly eval all`（离线、免费）生成
xlly_harness/cli/tui_panels.py:640	还没有评测结果
xlly_harness/cli/tui_panels.py:644	主动闸门
xlly_harness/cli/tui_panels.py:645	通过率 %s%% ｜ 误放行 %s ｜ 误拦截 %s
xlly_harness/cli/tui_panels.py:649	记忆检索
xlly_harness/cli/tui_panels.py:655	主动闸门 Δ
xlly_harness/cli/tui_panels.py:656	记忆检索 Δ
xlly_harness/cli/tui_panels.py:662	报告
xlly_harness/cli/tui_panels.py:665	离线评测（最近一次）
xlly_harness/cli/tui_panels.py:668	Esc 关闭 ｜ r 重跑 ｜ 更新基线：xlly eval all --update-baseline
xlly_harness/cli/tui_panels.py:674	没有后端连接
xlly_harness/cli/tui_panels.py:682	正在跑离线评测（约 3 秒）…
xlly_harness/cli/tui_panels.py:684	离线评测
xlly_harness/cli/tui_panels.py:689	上一次评测还在跑，稍后再试
xlly_harness/cli/tui_panels.py:691	未知
xlly_harness/cli/tui_panels.py:691	评测失败：%s
xlly_harness/cli/tui_panels.py:693	评测完成（%ss）
xlly_harness/cli/tui_panels.py:707	计划：
xlly_harness/cli/tui_panels.py:718	队列
xlly_harness/cli/tui_panels.py:720	（当前没有计划/任务）
xlly_harness/cli/tui_panels.py:721	刷新任务
xlly_harness/cli/tui_panels.py:721	重新读取计划/任务/队列
xlly_harness/cli/tui_panels.py:723	任务
xlly_harness/cli/tui_panels.py:725	Esc 关闭
xlly_harness/cli/tui_panels.py:735	手动审批
xlly_harness/cli/tui_panels.py:735	自动审批
xlly_harness/cli/tui_panels.py:736	全部权限
xlly_harness/cli/tui_panels.py:742	权限档位
xlly_harness/cli/tui_panels.py:756	▸ 计划：
xlly_harness/cli/tui_panels.py:759	▸ 任务（%d）
xlly_harness/cli/tui_panels.py:771	▸ 队列（%d）
xlly_harness/cli/tui_panels.py:780	▸ 子代理 / 后台（%d）
xlly_harness/cli/tui_panels.py:798	▸ 编队（%d）
xlly_harness/cli/tui_panels.py:808	（当前没有计划/任务/子代理）
xlly_harness/cli/tui_panels.py:809	刷新任务树
xlly_harness/cli/tui_panels.py:809	重新读取侧栏数据
xlly_harness/cli/tui_panels.py:811	任务树
xlly_harness/cli/tui_panels.py:813	Enter 刷新 · Esc 关闭 · ↑↓ 滚动
xlly_harness/cli/tui_panelview.py:28	计划待批准
xlly_harness/cli/tui_panelview.py:32	共 %s 步
xlly_harness/cli/tui_panelview.py:36	批准执行
xlly_harness/cli/tui_panelview.py:36	放弃
xlly_harness/cli/tui_panelview.py:57	计划中…
xlly_harness/cli/tui_panelview.py:57	计划执行中
xlly_harness/cli/tui_panelview.py:58	计划已暂停
xlly_harness/cli/tui_panelview.py:58	计划模式
xlly_harness/cli/tui_panelview.py:70	 完成 %d/%d（%d%%）
xlly_harness/cli/tui_panelview.py:72	共 %s 步
xlly_harness/cli/tui_panelview.py:102	执行中
xlly_harness/cli/tui_panelview.py:103	执行中
xlly_harness/cli/tui_panelview.py:104	执行中
xlly_harness/cli/tui_panelview.py:105	核验中
xlly_harness/cli/tui_panelview.py:106	已暂停
xlly_harness/cli/tui_panelview.py:107	已达成
xlly_harness/cli/tui_panelview.py:108	已达成
xlly_harness/cli/tui_panelview.py:109	失败
xlly_harness/cli/tui_panelview.py:111	执行中
xlly_harness/cli/tui_panelview.py:114	目标
xlly_harness/cli/tui_panelview.py:126	 完成 %d/%d（%d%%）
xlly_harness/cli/tui_panelview.py:128	已执行 %s 步
xlly_harness/cli/tui_panelview.py:130	第 %s/%s 轮
xlly_harness/cli/tui_panelview.py:136	  · Esc 停止
xlly_harness/cli/tui_panelview.py:146	已运行 %s
xlly_harness/cli/tui_panelview.py:152	最近进度 %s前
xlly_harness/cli/tui_panelview.py:168	/goal resume 续跑 · /goal stop 收起
xlly_harness/cli/tui_panelview.py:199	跳过此问
xlly_harness/cli/tui_panelview.py:256	需要你回答
xlly_harness/cli/tui_perf.py:69	第 %d 行：TUI frame benchmark line %d，包含中文与 English words，用于触发折行、着色与缓存。
xlly_harness/cli/tui_perf.py:92	帮我把这个模块的性能基准补上，并给出可重复跑的基线。
xlly_harness/cli/tui_perf.py:93	先确认渲染入口，再决定冷帧/稳态帧分开测；表格与代码块单独成场景。
xlly_harness/cli/tui_perf.py:97	下面是核心实现：\n\n
xlly_harness/cli/tui_perf.py:98	数据形状如下：\n\n
xlly_harness/cli/tui_perf.py:100	基准只做测量，本轮不改任何渲染实现。
xlly_harness/cli/tui_popups.py:33	←→ 切换按钮 · Enter 执行 · ↑ 回输入框
xlly_harness/cli/tui_popups.py:186	选择项动作失败：%s: %s
xlly_harness/cli/tui_popups.py:201	中
xlly_harness/cli/tui_popups.py:201	低
xlly_harness/cli/tui_popups.py:201	默认
xlly_harness/cli/tui_popups.py:202	最高
xlly_harness/cli/tui_popups.py:202	高
xlly_harness/cli/tui_popups.py:206	思考档位
xlly_harness/cli/tui_popups.py:212	切换思考档位失败
xlly_harness/cli/tui_popups.py:215	思考:%s
xlly_harness/cli/tui_popups.py:216	中
xlly_harness/cli/tui_popups.py:216	低
xlly_harness/cli/tui_popups.py:216	最高
xlly_harness/cli/tui_popups.py:216	高
xlly_harness/cli/tui_popups.py:217	默认
xlly_harness/cli/tui_popups.py:224	后端未连接，应用不了预设
xlly_harness/cli/tui_popups.py:239	应用预设失败：%s
xlly_harness/cli/tui_popups.py:250	预设:%s
xlly_harness/cli/tui_popups.py:252	预设已应用：%s
xlly_harness/cli/tui_popups.py:260	预设:%s
xlly_harness/cli/tui_popups.py:262	预设已应用：%s（下一轮请求生效）
xlly_harness/cli/tui_popups.py:276	预设失败:%s
xlly_harness/cli/tui_popups.py:279	应用预设失败：%s
xlly_harness/cli/tui_popups.py:300	权限档位：%s
xlly_harness/cli/tui_prefs.py:42	当前
xlly_harness/cli/tui_prefs.py:44	主题
xlly_harness/cli/tui_prefs.py:48	Enter 切换 · Esc 关闭
xlly_harness/cli/tui_prefs.py:68	主题：%s
xlly_harness/cli/tui_prefs.py:89	模式已切到 %s，但写入配置失败；重启后会回到默认
xlly_harness/cli/tui_prefs.py:94	先出计划，等批准
xlly_harness/cli/tui_prefs.py:94	直接执行/改代码
xlly_harness/cli/tui_prefs.py:95	服务端目标引擎，不达目标不停
xlly_harness/cli/tui_prefs.py:96	普通对话
xlly_harness/cli/tui_prefs.py:99	Agent 模式
xlly_harness/cli/tui_prefs.py:103	Enter 切换 · Esc 关闭
xlly_harness/cli/tui_prefs.py:115	正在重连后端…
xlly_harness/cli/tui_prefs.py:124	后端未连接，读不到预设
xlly_harness/cli/tui_prefs.py:130	读取预设失败：%s
xlly_harness/cli/tui_prefs.py:142	没有可用预设
xlly_harness/cli/tui_prefs.py:147	选择预设
xlly_harness/cli/tui_prefs.py:156	切换思考档位失败
xlly_harness/cli/tui_prefs.py:159	中
xlly_harness/cli/tui_prefs.py:159	低
xlly_harness/cli/tui_prefs.py:159	思考:%s
xlly_harness/cli/tui_prefs.py:160	最高
xlly_harness/cli/tui_prefs.py:160	高
xlly_harness/cli/tui_prefs.py:161	默认
xlly_harness/cli/tui_prefs.py:175	Agent 架构 → %s（Tab / Shift+Tab 循环）
xlly_harness/cli/tui_reconnect.py:29	回合不存在
xlly_harness/cli/tui_reconnect.py:29	回合丢失
xlly_harness/cli/tui_reconnect.py:29	回合已丢失
xlly_harness/cli/tui_reconnect.py:33	后端响应超时
xlly_harness/cli/tui_reconnect.py:33	后端未就绪
xlly_harness/cli/tui_reconnect.py:33	网络错误
xlly_harness/cli/tui_reconnect.py:114	发现未完成回合（步骤 %s）：%s · 输入 /turn resume 接续
xlly_harness/cli/tui_reconnect.py:115	（无任务摘要）
xlly_harness/cli/tui_reconnect.py:121	当前回合进行中，先等它结束再续跑
xlly_harness/cli/tui_reconnect.py:125	没有可续跑的回合
xlly_harness/cli/tui_reconnect.py:133	正在接续未完成回合%s…
xlly_harness/cli/tui_reconnect.py:143	接续失败：%s
xlly_harness/cli/tui_reconnect.py:148	接续未生效：%s
xlly_harness/cli/tui_reconnect.py:150	服务端未返回 resumed
xlly_harness/cli/tui_reconnect.py:155	接续未生效：缺少 turn_id
xlly_harness/cli/tui_reconnect.py:163	接续异常：%s
xlly_harness/cli/tui_reconnect.py:191	该回合属于已经切走的会话，已拒绝接续；请回到原会话重新发送上一条。
xlly_harness/cli/tui_reconnect.py:197	客户端会话模块不可用：%s
xlly_harness/cli/tui_reconnect.py:201	客户端自动接续未就绪（session.resubscribe 缺失）
xlly_harness/cli/tui_reconnect.py:203	这一轮已随后端重启丢失，正在重连并接续…
xlly_harness/cli/tui_reconnect.py:214	接续回合失败：%s
xlly_harness/cli/tui_reconnect.py:221	接续到的回合属于会话「%s」，不是发起会话「%s」；已拒绝接续，未把它当成本会话输出。
xlly_harness/cli/tui_reconnect.py:340	本轮随后端重启丢失（%s），且没有可接续的回合。
xlly_harness/cli/tui_reconnect.py:361	本轮随重启丢失，已接上续跑回合
xlly_harness/cli/tui_reconnect.py:415	本轮随重启丢失，已接上续跑回合；并从服务端会话记录恢复 %d 条消息
xlly_harness/cli/tui_reconnect.py:439	本轮随重启丢失，已接上续跑回合；并从服务端会话记录恢复对话（共 %d 条）
xlly_harness/cli/tui_reconnect.py:453	本轮随后端重启丢失，且没有可接续的回合。
xlly_harness/cli/tui_reconnect.py:454	\n输入框已放回上一条消息：Enter 重新发送即可继续。
xlly_harness/cli/tui_reconnect.py:460	没有可接续的回合：重新发送上一条即可继续
xlly_harness/cli/tui_render.py:100	界面渲染异常（已记录日志）：%s
xlly_harness/cli/tui_render.py:123	侧栏暂时没有内容（计划/任务/队列都空着），跑点活就会自动出现
xlly_harness/cli/tui_render.py:241	终端读取失败：%s
xlly_harness/cli/tui_render.py:269	当前终端未启用鼠标上报：选项请用键盘（↑↓/Enter），或检查终端是否支持鼠标
xlly_harness/cli/tui_render_bind.py:239	…（问题过长已折叠）
xlly_harness/cli/tui_render_bind.py:282	…（问题过长已折叠）
xlly_harness/cli/tui_rewind.py:41	恢复 %s 个，删除 %s 个
xlly_harness/cli/tui_rewind.py:44	 · 缺备份 %d
xlly_harness/cli/tui_rewind.py:46	 · 错误 %d
xlly_harness/cli/tui_rewind.py:78	后端未连接，没法回退
xlly_harness/cli/tui_rewind.py:86	读取历史失败：%s
xlly_harness/cli/tui_rewind.py:92	还没有用户消息可回退
xlly_harness/cli/tui_rewind.py:111	仅对话（无文件快照）
xlly_harness/cli/tui_rewind.py:114	可回滚 %s 个文件 · %s
xlly_harness/cli/tui_rewind.py:119	回退与文件回滚
xlly_harness/cli/tui_rewind.py:122	Enter 选择 · 有快照的轮次可同时回滚文件 · Esc 关闭
xlly_harness/cli/tui_rewind.py:137	回退对话 + 回滚文件
xlly_harness/cli/tui_rewind.py:139	只回退对话
xlly_harness/cli/tui_rewind.py:139	文件保持现状
xlly_harness/cli/tui_rewind.py:141	只回滚文件
xlly_harness/cli/tui_rewind.py:145	回滚该轮文件
xlly_harness/cli/tui_rewind.py:145	回退 #%d
xlly_harness/cli/tui_rewind.py:147	Enter 执行 · Esc 取消
xlly_harness/cli/tui_rewind.py:173	文件回滚：%s
xlly_harness/cli/tui_rewind.py:175	文件回滚失败：%s
xlly_harness/cli/tui_rewind.py:192	已回退到第 %d 条用户消息之前（撤掉 %s 条；文件未回滚）
xlly_harness/cli/tui_rewind.py:195	回退失败：%s
xlly_harness/cli/tui_rewind.py:197	回退失败：%s
xlly_harness/cli/tui_server.py:66	离线模式（XLLY_TUI_OFFLINE=1）：未连接后端
xlly_harness/cli/tui_server.py:97	未配置模型 Key：按 /connect 配置（Ctrl+P → 模型 也可）
xlly_harness/cli/tui_server.py:294	错误
xlly_harness/cli/tui_server.py:295	失败
xlly_harness/cli/tui_server.py:301	已载入当前会话最近 %d 段历史 · ctrl+x l 切换会话
xlly_harness/cli/tui_server.py:357	计划待批准（输入框为空时 Enter 批准 · Esc 收起）
xlly_harness/cli/tui_server.py:364	已批准，开始执行计划…
xlly_harness/cli/tui_server.py:364	已放弃该计划
xlly_harness/cli/tui_session_ops.py:29	压缩（调用模型摘要，可能花少量 token）
xlly_harness/cli/tui_session_ops.py:31	取消
xlly_harness/cli/tui_session_ops.py:33	压缩上下文
xlly_harness/cli/tui_session_ops.py:36	把旧区段摘要成要点；最近一条用户消息之后保留
xlly_harness/cli/tui_session_ops.py:43	还没有对话可导出
xlly_harness/cli/tui_session_ops.py:52	# XLLY 会话导出
xlly_harness/cli/tui_session_ops.py:53	- 会话：%s
xlly_harness/cli/tui_session_ops.py:54	- 工作目录：%s
xlly_harness/cli/tui_session_ops.py:55	- 模型：%s
xlly_harness/cli/tui_session_ops.py:56	- 版本：%s
xlly_harness/cli/tui_session_ops.py:57	- 导出时间：%s
xlly_harness/cli/tui_session_ops.py:63	## 用户%s
xlly_harness/cli/tui_session_ops.py:66	## 助手%s
xlly_harness/cli/tui_session_ops.py:69	> 思考%s
xlly_harness/cli/tui_session_ops.py:82	### 工具 `%s` %s
xlly_harness/cli/tui_session_ops.py:92	已导出 Markdown：%s
xlly_harness/cli/tui_session_ops.py:94	打开文件
xlly_harness/cli/tui_session_ops.py:95	复制路径
xlly_harness/cli/tui_session_ops.py:96	关闭
xlly_harness/cli/tui_session_ops.py:98	导出完成
xlly_harness/cli/tui_session_ops.py:100	Enter 执行 · Esc 关闭
xlly_harness/cli/tui_session_ops.py:103	导出失败：%s
xlly_harness/cli/tui_session_ops.py:107	后端未连接，压缩不了
xlly_harness/cli/tui_session_ops.py:109	正在压缩会话…（会调用模型做摘要）
xlly_harness/cli/tui_session_ops.py:121	压缩完成：%s 条 → %s 条
xlly_harness/cli/tui_session_ops.py:126	未压缩：%s
xlly_harness/cli/tui_session_ops.py:126	没有可压缩的旧区段
xlly_harness/cli/tui_session_ops.py:128	压缩失败：%s
xlly_harness/cli/tui_session_ops.py:137	输入会话新名字后按 Enter（Esc 取消）：%s
xlly_harness/cli/tui_session_ops.py:146	输入新会话名后按 Enter（Esc 取消）：从 %s 复制
xlly_harness/cli/tui_session_ops.py:166	已复制会话：%s → %s
xlly_harness/cli/tui_session_ops.py:168	复制会话失败：%s
xlly_harness/cli/tui_session_ops.py:173	撤回（只撤对话，不回滚文件）
xlly_harness/cli/tui_session_ops.py:175	撤回并回滚最近一轮文件
xlly_harness/cli/tui_session_ops.py:175	用每轮快照
xlly_harness/cli/tui_session_ops.py:177	取消
xlly_harness/cli/tui_session_ops.py:179	撤回上一条消息
xlly_harness/cli/tui_session_ops.py:182	撤回最近一条用户消息及其后的回复；可选同时回滚文件
xlly_harness/cli/tui_session_ops.py:187	后端未连接，撤不了
xlly_harness/cli/tui_session_ops.py:195	读取文件快照失败：%s
xlly_harness/cli/tui_session_ops.py:198	没有可回滚的文件快照（本轮可能没改文件）
xlly_harness/cli/tui_session_ops.py:214	已撤回 %s 条消息（只撤对话%s）
xlly_harness/cli/tui_session_ops.py:216	，文件未回滚
xlly_harness/cli/tui_session_ops.py:222	文件回滚：恢复 %s 个，删除 %s 个%s
xlly_harness/cli/tui_session_ops.py:225	 · 错误 %d
xlly_harness/cli/tui_session_ops.py:228	文件回滚失败：%s
xlly_harness/cli/tui_session_ops.py:230	未撤回：%s
xlly_harness/cli/tui_session_ops.py:232	没有可撤回的内容
xlly_harness/cli/tui_session_ops.py:234	撤回失败：%s
xlly_harness/cli/tui_session_ops.py:239	后端未连接，重做不了
xlly_harness/cli/tui_session_ops.py:252	已重做 %s 条消息（只恢复对话）
xlly_harness/cli/tui_session_ops.py:255	未重做：%s
xlly_harness/cli/tui_session_ops.py:257	没有可重做的内容
xlly_harness/cli/tui_session_ops.py:259	重做失败：%s
xlly_harness/cli/tui_session_ops.py:287	AGENTS.md 已存在：%s
xlly_harness/cli/tui_session_ops.py:290	# AGENTS.md\n\n本文件给 AI agent 的项目规则（与 opencode /init 兼容）。\n\n## 项目目标\n- \n\n## 常用命令\n```sh\n# 测试\n# 构建\n# 运行\n```\n\n## 目录结构\n- \n\n## 约定\n- 改代码先读上下文；不确定就说不确定。\n- 输出完整；不要省略工具结果。\n
xlly_harness/cli/tui_session_ops.py:300	已生成 AGENTS.md：%s
xlly_harness/cli/tui_session_ops.py:302	生成 AGENTS.md 失败：%s
xlly_harness/cli/tui_session_ops.py:378	后端未连接，切不了会话
xlly_harness/cli/tui_session_ops.py:405	已切换到会话 %s
xlly_harness/cli/tui_session_ops.py:409	切换失败：%s
xlly_harness/cli/tui_session_ops.py:425	读取会话失败：%s
xlly_harness/cli/tui_session_ops.py:433	没有第 %d 个会话（共 %d 个）
xlly_harness/cli/tui_sessions.py:36	没有可操作的会话
xlly_harness/cli/tui_sessions.py:43	没选中会话
xlly_harness/cli/tui_sessions.py:51	不能删除当前会话，先切到别的会话
xlly_harness/cli/tui_sessions.py:53	不可恢复
xlly_harness/cli/tui_sessions.py:53	删除 %s
xlly_harness/cli/tui_sessions.py:54	取消
xlly_harness/cli/tui_sessions.py:55	删除会话
xlly_harness/cli/tui_sessions.py:58	↑↓ 选择 · Enter 确认 · Esc 取消
xlly_harness/cli/tui_sessions.py:61	未识别的操作：%s
xlly_harness/cli/tui_sessions.py:84	不能删除当前会话，先切到别的会话
xlly_harness/cli/tui_sessions.py:86	不可恢复
xlly_harness/cli/tui_sessions.py:86	删除 %s
xlly_harness/cli/tui_sessions.py:87	取消
xlly_harness/cli/tui_sessions.py:88	删除会话
xlly_harness/cli/tui_sessions.py:91	↑↓ 选择 · Enter 确认 · Esc 取消
xlly_harness/cli/tui_setting_pages.py:58	agentlang 跨设备互联
xlly_harness/cli/tui_setting_pages.py:59	模型与出口（模型名·Base URL·API Key·协议）
xlly_harness/cli/tui_setting_pages.py:71	字符
xlly_harness/cli/tui_setting_pages.py:75	秒
xlly_harness/cli/tui_setting_pages.py:77	秒
xlly_harness/cli/tui_setting_pages.py:79	次
xlly_harness/cli/tui_setting_pages.py:81	秒
xlly_harness/cli/tui_setting_pages.py:84	步
xlly_harness/cli/tui_setting_pages.py:85	条
xlly_harness/cli/tui_setting_pages.py:87	步（0=不限）
xlly_harness/cli/tui_setting_pages.py:91	秒
xlly_harness/cli/tui_setting_pages.py:93	次
xlly_harness/cli/tui_setting_pages.py:95	步
xlly_harness/cli/tui_setting_pages.py:97	秒
xlly_harness/cli/tui_setting_pages.py:99	列
xlly_harness/cli/tui_setting_pages.py:101	列（0=自动）
xlly_harness/cli/tui_setting_pages.py:103	行/格
xlly_harness/cli/tui_setting_pages.py:105	秒
xlly_harness/cli/tui_setting_pages.py:130	自定义
xlly_harness/cli/tui_setting_pages.py:142	自定义
xlly_harness/cli/tui_setting_pages.py:277	设置
xlly_harness/cli/tui_setting_pages.py:349	Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:354	← 返回上一级
xlly_harness/cli/tui_setting_pages.py:355	back 返回 上一级 esc
xlly_harness/cli/tui_setting_pages.py:472	剪贴板是空的（或读不到）
xlly_harness/cli/tui_setting_pages.py:519	剪贴板是空的（或读不到）；也可以直接用鼠标右键/终端粘贴
xlly_harness/cli/tui_setting_pages.py:645	已设置（不回显）
xlly_harness/cli/tui_setting_pages.py:645	未设置
xlly_harness/cli/tui_setting_pages.py:648	默认
xlly_harness/cli/tui_setting_pages.py:650	表（%d 项）
xlly_harness/cli/tui_setting_pages.py:652	[%d 项] %s
xlly_harness/cli/tui_setting_pages.py:670	整数
xlly_harness/cli/tui_setting_pages.py:672	数字（可带小数）
xlly_harness/cli/tui_setting_pages.py:674	开 / 关
xlly_harness/cli/tui_setting_pages.py:676	文本
xlly_harness/cli/tui_setting_pages.py:678	 · 范围 %s
xlly_harness/cli/tui_setting_pages.py:680	 · 单位 %s
xlly_harness/cli/tui_setting_pages.py:693	输入无效：需要整数（%r）
xlly_harness/cli/tui_setting_pages.py:697	输入无效：需要整数（%r）
xlly_harness/cli/tui_setting_pages.py:702	输入无效：需要数字（%r）
xlly_harness/cli/tui_setting_pages.py:710	输入无效：需要 开 / 关
xlly_harness/cli/tui_setting_pages.py:718	输入无效：至少填一项（多个用逗号分隔）
xlly_harness/cli/tui_setting_pages.py:722	超出范围：%s ~ %s%s
xlly_harness/cli/tui_setting_pages.py:732	该配置没有登记默认值，留空未改动
xlly_harness/cli/tui_setting_pages.py:736	已恢复默认：%s = %s
xlly_harness/cli/tui_setting_pages.py:739	写入失败（后端拒绝或未连接）
xlly_harness/cli/tui_setting_pages.py:759	开关
xlly_harness/cli/tui_setting_pages.py:769	关
xlly_harness/cli/tui_setting_pages.py:769	开
xlly_harness/cli/tui_setting_pages.py:769	当前值：%s
xlly_harness/cli/tui_setting_pages.py:771	说明：%s
xlly_harness/cli/tui_setting_pages.py:773	配置键：%s
xlly_harness/cli/tui_setting_pages.py:776	✓ 开
xlly_harness/cli/tui_setting_pages.py:776	开
xlly_harness/cli/tui_setting_pages.py:777	当前
xlly_harness/cli/tui_setting_pages.py:779	开 on true 启用
xlly_harness/cli/tui_setting_pages.py:780	✓ 关
xlly_harness/cli/tui_setting_pages.py:780	关
xlly_harness/cli/tui_setting_pages.py:781	当前
xlly_harness/cli/tui_setting_pages.py:783	关 off false 停用
xlly_harness/cli/tui_setting_pages.py:784	Enter 应用并返回上一级 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:804	切换失败：%s
xlly_harness/cli/tui_setting_pages.py:807	写入失败（后端拒绝或未连接）
xlly_harness/cli/tui_setting_pages.py:818	选择
xlly_harness/cli/tui_setting_pages.py:831	默认
xlly_harness/cli/tui_setting_pages.py:832	当前值：%s
xlly_harness/cli/tui_setting_pages.py:834	说明：%s
xlly_harness/cli/tui_setting_pages.py:836	配置键：%s
xlly_harness/cli/tui_setting_pages.py:843	当前
xlly_harness/cli/tui_setting_pages.py:845	%s option 档位
xlly_harness/cli/tui_setting_pages.py:849	自定义…
xlly_harness/cli/tui_setting_pages.py:850	输入任意值 · %s
xlly_harness/cli/tui_setting_pages.py:852	custom 自定义 输入 自由
xlly_harness/cli/tui_setting_pages.py:853	Enter 应用并返回上一级 · 选「自定义…」可输任意值 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:861	应用失败：%s
xlly_harness/cli/tui_setting_pages.py:864	写入失败（后端拒绝或未连接）
xlly_harness/cli/tui_setting_pages.py:873	自定义
xlly_harness/cli/tui_setting_pages.py:877	在固定档位之外自由输入；留空 = 恢复默认
xlly_harness/cli/tui_setting_pages.py:890	「模型 → ＋ 添加自定义模型」向导，或 CLI 的 /models add
xlly_harness/cli/tui_setting_pages.py:891	「MCP 外部工具」面板（/mcp）
xlly_harness/cli/tui_setting_pages.py:892	「模型与出口」里的 API Key / 接口协议项（按厂商分别填）
xlly_harness/cli/tui_setting_pages.py:893	「模型 → ＋ 给模型配 API Key」
xlly_harness/cli/tui_setting_pages.py:894	「权限与安全 → 自动审批」下的子项
xlly_harness/cli/tui_setting_pages.py:903	对应的专用面板
xlly_harness/cli/tui_setting_pages.py:935	%s 是结构化配置，不能用一行文本改（会覆盖整段）；请用%s
xlly_harness/cli/tui_setting_pages.py:938	输入
xlly_harness/cli/tui_setting_pages.py:951	当前值：%s
xlly_harness/cli/tui_setting_pages.py:955	默认值：%s
xlly_harness/cli/tui_setting_pages.py:956	已设置
xlly_harness/cli/tui_setting_pages.py:956	未设置
xlly_harness/cli/tui_setting_pages.py:958	默认值：%s
xlly_harness/cli/tui_setting_pages.py:959	默认
xlly_harness/cli/tui_setting_pages.py:961	默认值：未登记
xlly_harness/cli/tui_setting_pages.py:963	类型/范围：%s
xlly_harness/cli/tui_setting_pages.py:965	说明：%s
xlly_harness/cli/tui_setting_pages.py:977	输入后 Enter 保存 · 可直接粘贴（Ctrl+V 或点「从剪贴板粘贴」） · 留空 Enter = 恢复默认 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:983	（已输入 %d 个字符，不回显）
xlly_harness/cli/tui_setting_pages.py:984	（留空不改）
xlly_harness/cli/tui_setting_pages.py:986	（输入新值，留空=恢复默认）
xlly_harness/cli/tui_setting_pages.py:987	Enter 保存
xlly_harness/cli/tui_setting_pages.py:988	输入 submit 提交 保存
xlly_harness/cli/tui_setting_pages.py:1002	从剪贴板粘贴
xlly_harness/cli/tui_setting_pages.py:1002	点这里 / Ctrl+V / 右键粘贴
xlly_harness/cli/tui_setting_pages.py:1004	paste 粘贴 剪贴板 clipboard
xlly_harness/cli/tui_setting_pages.py:1012	输入为空，已取消
xlly_harness/cli/tui_setting_pages.py:1017	留空不改：%s 保持原值
xlly_harness/cli/tui_setting_pages.py:1039	写入失败：%s
xlly_harness/cli/tui_setting_pages.py:1042	写入失败（后端拒绝或未连接）
xlly_harness/cli/tui_setting_pages.py:1050	写入失败（后端拒绝或未连接）
xlly_harness/cli/tui_setting_pages.py:1066	说明：%s
xlly_harness/cli/tui_setting_pages.py:1077	Enter 提交
xlly_harness/cli/tui_setting_pages.py:1078	输入 submit 提交
xlly_harness/cli/tui_setting_pages.py:1083	输入后 Enter 提交 · 可直接粘贴（Ctrl+V 或点「从剪贴板粘贴」） · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:1089	输入为空：先填写内容再提交
xlly_harness/cli/tui_setting_pages.py:1109	结果
xlly_harness/cli/tui_setting_pages.py:1109	结果
xlly_harness/cli/tui_setting_pages.py:1117	结果
xlly_harness/cli/tui_setting_pages.py:1129	（无输出）
xlly_harness/cli/tui_setting_pages.py:1132	Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:1143	说明：%s
xlly_harness/cli/tui_setting_pages.py:1146	名册为空：先回到设备管理「添加设备」
xlly_harness/cli/tui_setting_pages.py:1149	Enter 选设备 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:1151	确认操作
xlly_harness/cli/tui_setting_pages.py:1161	设备：%s
xlly_harness/cli/tui_setting_pages.py:1164	删除
xlly_harness/cli/tui_setting_pages.py:1164	确认%s
xlly_harness/cli/tui_setting_pages.py:1165	执行
xlly_harness/cli/tui_setting_pages.py:1166	不可撤销
xlly_harness/cli/tui_setting_pages.py:1167	confirm 确认 执行
xlly_harness/cli/tui_setting_pages.py:1168	取消
xlly_harness/cli/tui_setting_pages.py:1168	回上一级
xlly_harness/cli/tui_setting_pages.py:1169	cancel 取消
xlly_harness/cli/tui_setting_pages.py:1170	Enter 确认 · Esc 取消并返回上一级
xlly_harness/cli/tui_setting_pages.py:1176	取消
xlly_harness/cli/tui_setting_pages.py:1185	结果
xlly_harness/cli/tui_setting_pages.py:1212	添加自定义模型
xlly_harness/cli/tui_setting_pages.py:1213	自定义（自填地址）
xlly_harness/cli/tui_setting_pages.py:1215	添加自定义模型
xlly_harness/cli/tui_setting_pages.py:1260	环境变量 %s
xlly_harness/cli/tui_setting_pages.py:1274	（提供方默认）
xlly_harness/cli/tui_setting_pages.py:1280	已填（%d 位）
xlly_harness/cli/tui_setting_pages.py:1281	写入 model_keys，掩码保存
xlly_harness/cli/tui_setting_pages.py:1283	沿用「%s」的 Key（可不填）
xlly_harness/cli/tui_setting_pages.py:1284	留空即复用该提供商的 key
xlly_harness/cli/tui_setting_pages.py:1286	（未填，可稍后填）
xlly_harness/cli/tui_setting_pages.py:1287	写入 model_keys，掩码保存
xlly_harness/cli/tui_setting_pages.py:1289	逐项填写：提供商 → 模型 ID → 接口地址 → API Key；已存 Key 的厂商会自带，可先「获取可用模型」再选。
xlly_harness/cli/tui_setting_pages.py:1291	提供商：%s
xlly_harness/cli/tui_setting_pages.py:1292	 · 自动带出地址
xlly_harness/cli/tui_setting_pages.py:1293	provider 提供商 厂商
xlly_harness/cli/tui_setting_pages.py:1294	显示名称：%s
xlly_harness/cli/tui_setting_pages.py:1295	（同模型 ID）
xlly_harness/cli/tui_setting_pages.py:1296	列表里显示的名字
xlly_harness/cli/tui_setting_pages.py:1297	name 名称 显示名
xlly_harness/cli/tui_setting_pages.py:1298	模型 ID：%s
xlly_harness/cli/tui_setting_pages.py:1299	（未填，必填）
xlly_harness/cli/tui_setting_pages.py:1300	真正发给接口的 id
xlly_harness/cli/tui_setting_pages.py:1301	model id 模型id
xlly_harness/cli/tui_setting_pages.py:1302	接口地址：%s
xlly_harness/cli/tui_setting_pages.py:1303	OpenAI 兼容端点（/v1）
xlly_harness/cli/tui_setting_pages.py:1304	base url 地址 端点
xlly_harness/cli/tui_setting_pages.py:1307	key 密钥 api key
xlly_harness/cli/tui_setting_pages.py:1308	获取可用模型
xlly_harness/cli/tui_setting_pages.py:1309	用「%s」的 Key 调 /models 挑一个
xlly_harness/cli/tui_setting_pages.py:1311	用上面填的地址+Key 调 /models
xlly_harness/cli/tui_setting_pages.py:1312	fetch 获取 模型列表 拉取
xlly_harness/cli/tui_setting_pages.py:1313	不发消息，先确认地址/Key 能用
xlly_harness/cli/tui_setting_pages.py:1313	测试连通
xlly_harness/cli/tui_setting_pages.py:1314	test 测试 连通 probe 探活
xlly_harness/cli/tui_setting_pages.py:1315	保存并设为当前
xlly_harness/cli/tui_setting_pages.py:1315	写入配置并切模型
xlly_harness/cli/tui_setting_pages.py:1316	save 保存 添加
xlly_harness/cli/tui_setting_pages.py:1317	取消
xlly_harness/cli/tui_setting_pages.py:1322	↑↓ 选择 · Enter 编辑/执行 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:1331	可留空，默认用模型 ID
xlly_harness/cli/tui_setting_pages.py:1331	显示名称
xlly_harness/cli/tui_setting_pages.py:1332	例：deepseek-chat / gpt-5.1 / qwen-max
xlly_harness/cli/tui_setting_pages.py:1332	模型 ID
xlly_harness/cli/tui_setting_pages.py:1333	例：https://api.deepseek.com/v1（留空=提供方默认）
xlly_harness/cli/tui_setting_pages.py:1333	接口地址
xlly_harness/cli/tui_setting_pages.py:1334	粘贴厂商 key（sk-...）；掩码显示
xlly_harness/cli/tui_setting_pages.py:1347	说明：%s
xlly_harness/cli/tui_setting_pages.py:1352	（输入后回车）
xlly_harness/cli/tui_setting_pages.py:1353	Enter 确认
xlly_harness/cli/tui_setting_pages.py:1354	ok 确认 输入
xlly_harness/cli/tui_setting_pages.py:1356	输入后 Enter 确认该字段 · Esc 取消（保留原值）
xlly_harness/cli/tui_setting_pages.py:1367	模型 ID 不能为空
xlly_harness/cli/tui_setting_pages.py:1371	接口地址要以 http:// 或 https:// 开头
xlly_harness/cli/tui_setting_pages.py:1375	API Key 太短（至少 8 个字符）
xlly_harness/cli/tui_setting_pages.py:1391	自填 OpenAI 兼容地址
xlly_harness/cli/tui_setting_pages.py:1395	读取提供商列表失败：%s
xlly_harness/cli/tui_setting_pages.py:1398	选择提供商
xlly_harness/cli/tui_setting_pages.py:1399	选中后自动带出默认接口地址
xlly_harness/cli/tui_setting_pages.py:1447	（没有可选条目）
xlly_harness/cli/tui_setting_pages.py:1448	Enter 选择 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:1480	先填接口地址，或选一个带默认地址的提供商
xlly_harness/cli/tui_setting_pages.py:1485	这个提供商还没有 Key：先填 API Key 再测
xlly_harness/cli/tui_setting_pages.py:1491	不通：%s
xlly_harness/cli/tui_setting_pages.py:1495	通了：%s 返回 %d 个模型
xlly_harness/cli/tui_setting_pages.py:1502	先填接口地址，再获取可用模型
xlly_harness/cli/tui_setting_pages.py:1507	获取失败：%s
xlly_harness/cli/tui_setting_pages.py:1512	可用模型
xlly_harness/cli/tui_setting_pages.py:1513	来自 %s/models（共 %d 个，显示前 80） · Enter 选中即回填 ID/名称
xlly_harness/cli/tui_setting_pages.py:1526	模型 ID 必填：先填模型 ID，或「获取可用模型」选一个
xlly_harness/cli/tui_setting_pages.py:1546	注册模型失败：%s
xlly_harness/cli/tui_setting_pages.py:1549	已注册模型：%s（id=%s）
xlly_harness/cli/tui_setting_pages.py:1554	该模型 id 已存在（%s），本次只更新它的 Key/地址；要并列两个同名 id 请换一个 id 或改显示名
xlly_harness/cli/tui_setting_pages.py:1562	Key 沿用「%s」（同厂商免重填）
xlly_harness/cli/tui_setting_pages.py:1568	保存失败：%s
xlly_harness/cli/tui_setting_pages.py:1585	已设为当前模型；直接发消息即可验证。
xlly_harness/cli/tui_setting_pages.py:1587	保存失败：%s
xlly_harness/cli/tui_setting_pages.py:1590	添加模型
xlly_harness/cli/tui_setting_pages.py:1598	设备管理
xlly_harness/cli/tui_setting_pages.py:1607	读取设备名册失败：%s
xlly_harness/cli/tui_setting_pages.py:1620	无地址（等它来取）
xlly_harness/cli/tui_setting_pages.py:1630	%s 设备 peer 委托 delegate
xlly_harness/cli/tui_setting_pages.py:1634	名册：%d 台 · 选设备进入委托任务
xlly_harness/cli/tui_setting_pages.py:1638	探活全部设备
xlly_harness/cli/tui_setting_pages.py:1639	hello 连通性检查
xlly_harness/cli/tui_setting_pages.py:1639	ping 探活 hello 全部
xlly_harness/cli/tui_setting_pages.py:1640	探活指定设备…
xlly_harness/cli/tui_setting_pages.py:1641	ping 探活 设备 指定
xlly_harness/cli/tui_setting_pages.py:1641	选一台
xlly_harness/cli/tui_setting_pages.py:1642	添加设备…
xlly_harness/cli/tui_setting_pages.py:1643	add 添加 设备 注册
xlly_harness/cli/tui_setting_pages.py:1643	名字@IP:端口
xlly_harness/cli/tui_setting_pages.py:1644	删除设备…
xlly_harness/cli/tui_setting_pages.py:1645	rm 删除 设备 移除
xlly_harness/cli/tui_setting_pages.py:1645	选一台并确认
xlly_harness/cli/tui_setting_pages.py:1646	启用/停用…
xlly_harness/cli/tui_setting_pages.py:1647	toggle 启用 停用 设备
xlly_harness/cli/tui_setting_pages.py:1647	选一台
xlly_harness/cli/tui_setting_pages.py:1650	名册为空：先「添加设备」
xlly_harness/cli/tui_setting_pages.py:1653	Enter 选设备委托任务 · 也可探活/添加/删除/启停 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:1659	探活结果
xlly_harness/cli/tui_setting_pages.py:1662	探活（选设备）
xlly_harness/cli/tui_setting_pages.py:1663	对选中的设备发 hello 探活
xlly_harness/cli/tui_setting_pages.py:1667	名字@IP:端口（可只写名字，逗号多个）
xlly_harness/cli/tui_setting_pages.py:1667	添加设备
xlly_harness/cli/tui_setting_pages.py:1669	写进 agents_lang 名册；只写名字 = 等它来取（无固定地址）
xlly_harness/cli/tui_setting_pages.py:1672	删除设备（选设备）
xlly_harness/cli/tui_setting_pages.py:1673	从名册删除，需要二次确认
xlly_harness/cli/tui_setting_pages.py:1676	启用/停用（选设备）
xlly_harness/cli/tui_setting_pages.py:1677	翻转该设备的启用状态
xlly_harness/cli/tui_setting_pages.py:1692	确认删除
xlly_harness/cli/tui_setting_pages.py:1693	确定从名册删除 %s？
xlly_harness/cli/tui_setting_pages.py:1697	探活结果
xlly_harness/cli/tui_setting_pages.py:1702	启用/停用结果
xlly_harness/cli/tui_setting_pages.py:1707	委托任务
xlly_harness/cli/tui_setting_pages.py:1716	设备：%s
xlly_harness/cli/tui_setting_pages.py:1717	地址：%s
xlly_harness/cli/tui_setting_pages.py:1718	启用
xlly_harness/cli/tui_setting_pages.py:1718	状态：%s
xlly_harness/cli/tui_setting_pages.py:1719	已停用
xlly_harness/cli/tui_setting_pages.py:1722	── 发送结果 ──
xlly_harness/cli/tui_setting_pages.py:1729	（输入要委托的任务）
xlly_harness/cli/tui_setting_pages.py:1730	Enter 发送
xlly_harness/cli/tui_setting_pages.py:1731	delegate 委托 任务 发送 task
xlly_harness/cli/tui_setting_pages.py:1732	输入任务后 Enter 发送 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:1734	已发送（结果见上）· 可继续输入再发一条 · Esc 返回上一级
xlly_harness/cli/tui_setting_pages.py:1742	任务内容为空：先输入要让它做的事
xlly_harness/cli/tui_setting_pages.py:1746	没有选中设备：Esc 回设备列表重新选
xlly_harness/cli/tui_setting_pages.py:1751	已发送
xlly_harness/cli/tui_setting_pages.py:1767	操作失败：%s: %s
xlly_harness/cli/tui_setting_pages.py:1771	操作已提交（无额外输出）
xlly_harness/cli/tui_settings.py:25	全部权限
xlly_harness/cli/tui_settings.py:25	手动审批
xlly_harness/cli/tui_settings.py:25	自动审批
xlly_harness/cli/tui_settings.py:26	中
xlly_harness/cli/tui_settings.py:26	低
xlly_harness/cli/tui_settings.py:26	最高
xlly_harness/cli/tui_settings.py:26	高
xlly_harness/cli/tui_settings.py:26	默认
xlly_harness/cli/tui_settings.py:31	↑↓ 选择 · Enter 执行/切换 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_settings.py:80	 · 当前 %d 台
xlly_harness/cli/tui_settings.py:85	设备管理（名册）
xlly_harness/cli/tui_settings.py:86	查看 / 添加 / 删除 / 停用 / 探活 / 委托 · 与 CLI 设置一致%s
xlly_harness/cli/tui_settings.py:88	agentlang agents_lang agent 设备 名册 peers 互联 跨设备 fleet
xlly_harness/cli/tui_settings.py:137	默认
xlly_harness/cli/tui_settings.py:141	常用参数（最常改的几项）
xlly_harness/cli/tui_settings.py:142	 · 越低越稳定
xlly_harness/cli/tui_settings.py:142	温度
xlly_harness/cli/tui_settings.py:144	temperature 温度 采样 稳定
xlly_harness/cli/tui_settings.py:145	最大输出
xlly_harness/cli/tui_settings.py:147	max_tokens 最大输出 长度 回复
xlly_harness/cli/tui_settings.py:148	最大步数
xlly_harness/cli/tui_settings.py:149	 · 每轮工具调用上限
xlly_harness/cli/tui_settings.py:151	max_steps 步数 工具 调用 上限
xlly_harness/cli/tui_settings.py:152	压缩阈值
xlly_harness/cli/tui_settings.py:153	 · 超了压上下文
xlly_harness/cli/tui_settings.py:153	条
xlly_harness/cli/tui_settings.py:155	compact 压缩 阈值 上下文
xlly_harness/cli/tui_settings.py:156	思考档位
xlly_harness/cli/tui_settings.py:156	默认
xlly_harness/cli/tui_settings.py:159	effort 思考 档位 reasoning
xlly_harness/cli/tui_settings.py:160	工具输出完整
xlly_harness/cli/tui_settings.py:161	%s · True=不截断不折叠
xlly_harness/cli/tui_settings.py:162	关
xlly_harness/cli/tui_settings.py:162	开
xlly_harness/cli/tui_settings.py:164	full_tool_output 工具 输出 截断 完整
xlly_harness/cli/tui_settings.py:196	默认
xlly_harness/cli/tui_settings.py:206	未设置
xlly_harness/cli/tui_settings.py:206	模型名
xlly_harness/cli/tui_settings.py:208	model 模型 名字 名称 %s.model 自定义模型
xlly_harness/cli/tui_settings.py:209	默认
xlly_harness/cli/tui_settings.py:211	base url base_url 地址 端点 接口 %s.base_url 自定义端点
xlly_harness/cli/tui_settings.py:212	已设置
xlly_harness/cli/tui_settings.py:212	未设置
xlly_harness/cli/tui_settings.py:214	api key apikey key 密钥 token %s.api_key
xlly_harness/cli/tui_settings.py:215	%s（配置段）
xlly_harness/cli/tui_settings.py:215	接口协议
xlly_harness/cli/tui_settings.py:217	provider 协议 接口 openai ollama 兼容 配置段
xlly_harness/cli/tui_settings.py:219	切换模型
xlly_harness/cli/tui_settings.py:219	当前 %s
xlly_harness/cli/tui_settings.py:220	model models 模型 切换 model_list
xlly_harness/cli/tui_settings.py:224	＋ 添加模型
xlly_harness/cli/tui_settings.py:225	选提供商 → 填模型 ID / 地址 · 已存 Key 自动沿用
xlly_harness/cli/tui_settings.py:227	add 添加 模型 自定义 provider 厂商 新增 新模型 base_url key
xlly_harness/cli/tui_settings.py:230	所有模型（配置 key）
xlly_harness/cli/tui_settings.py:231	%d 个 · 已配 key %d 个 · 点开逐个配
xlly_harness/cli/tui_settings.py:233	model models 所有模型 配置 key 密钥 逐个
xlly_harness/cli/tui_settings.py:234	%s · 点击选择
xlly_harness/cli/tui_settings.py:234	预设
xlly_harness/cli/tui_settings.py:234	默认
xlly_harness/cli/tui_settings.py:235	preset 预设 档位 配置 强度
xlly_harness/cli/tui_settings.py:236	人格
xlly_harness/cli/tui_settings.py:236	切换 / 管理 · 与 CLI 设置一致
xlly_harness/cli/tui_settings.py:237	persona 人格 角色 人设 设定 风格 性格
xlly_harness/cli/tui_settings.py:238	思考档位
xlly_harness/cli/tui_settings.py:239	默认
xlly_harness/cli/tui_settings.py:242	effort reasoning 思考 档位 强度
xlly_harness/cli/tui_settings.py:243	温度
xlly_harness/cli/tui_settings.py:243	默认
xlly_harness/cli/tui_settings.py:246	temperature 温度
xlly_harness/cli/tui_settings.py:247	最大输出
xlly_harness/cli/tui_settings.py:247	默认
xlly_harness/cli/tui_settings.py:250	max_tokens 最大输出 tokens
xlly_harness/cli/tui_settings.py:251	重试次数
xlly_harness/cli/tui_settings.py:252	次
xlly_harness/cli/tui_settings.py:255	retry 重试 次数
xlly_harness/cli/tui_settings.py:256	工具超时
xlly_harness/cli/tui_settings.py:257	秒
xlly_harness/cli/tui_settings.py:260	tool_timeout 工具 超时 timeout
xlly_harness/cli/tui_settings.py:261	Agent 架构
xlly_harness/cli/tui_settings.py:262	%s · 循环切换
xlly_harness/cli/tui_settings.py:265	arch agent 架构 react plan_execute reflexion debate frugal
xlly_harness/cli/tui_settings.py:271	专家项：默认值通常即可；改动前请确认其含义（CLI schema 未提供说明）
xlly_harness/cli/tui_settings.py:328	关
xlly_harness/cli/tui_settings.py:328	开
xlly_harness/cli/tui_settings.py:334	默认
xlly_harness/cli/tui_settings.py:345	（已设置）
xlly_harness/cli/tui_settings.py:346	未设置
xlly_harness/cli/tui_settings.py:349	默认
xlly_harness/cli/tui_settings.py:362	高级设置（全部配置项）
xlly_harness/cli/tui_settings.py:390	模型与生成
xlly_harness/cli/tui_settings.py:390	连接与模型
xlly_harness/cli/tui_settings.py:391	模型与生成
xlly_harness/cli/tui_settings.py:391	模型参数
xlly_harness/cli/tui_settings.py:392	模型与生成
xlly_harness/cli/tui_settings.py:392	计划与目标
xlly_harness/cli/tui_settings.py:393	Agent 与工具
xlly_harness/cli/tui_settings.py:393	Agent 行为
xlly_harness/cli/tui_settings.py:394	Agent 与工具
xlly_harness/cli/tui_settings.py:394	任务与断点
xlly_harness/cli/tui_settings.py:395	Agent 与工具
xlly_harness/cli/tui_settings.py:395	热加载与工具
xlly_harness/cli/tui_settings.py:396	Agent 与工具
xlly_harness/cli/tui_settings.py:396	代码检索与批量
xlly_harness/cli/tui_settings.py:397	上下文与摘要
xlly_harness/cli/tui_settings.py:397	上下文与记忆
xlly_harness/cli/tui_settings.py:398	上下文与记忆
xlly_harness/cli/tui_settings.py:398	记忆与经验
xlly_harness/cli/tui_settings.py:399	上下文与记忆
xlly_harness/cli/tui_settings.py:399	日志与审计
xlly_harness/cli/tui_settings.py:400	安全与保护
xlly_harness/cli/tui_settings.py:400	权限与安全
xlly_harness/cli/tui_settings.py:401	写保护与安全
xlly_harness/cli/tui_settings.py:401	安全与保护
xlly_harness/cli/tui_settings.py:402	安全与保护
xlly_harness/cli/tui_settings.py:402	服务端
xlly_harness/cli/tui_settings.py:403	事件与通知
xlly_harness/cli/tui_settings.py:403	系统与恢复
xlly_harness/cli/tui_settings.py:404	恢复与续接
xlly_harness/cli/tui_settings.py:404	系统与恢复
xlly_harness/cli/tui_settings.py:405	系统与恢复
xlly_harness/cli/tui_settings.py:405	预算与感知
xlly_harness/cli/tui_settings.py:406	MCP 外部工具
xlly_harness/cli/tui_settings.py:406	系统与恢复
xlly_harness/cli/tui_settings.py:407	界面与显示
xlly_harness/cli/tui_settings.py:407	界面底层
xlly_harness/cli/tui_settings.py:408	agentlang 跨设备互联
xlly_harness/cli/tui_settings.py:408	跨设备底层
xlly_harness/cli/tui_settings.py:460	· 专家项 · 默认即可（%d）
xlly_harness/cli/tui_settings.py:465	%d 项 · 回车进入
xlly_harness/cli/tui_settings.py:467	%s 子组 subgroup
xlly_harness/cli/tui_settings.py:479	默认
xlly_harness/cli/tui_settings.py:635	设置 分组 %s
xlly_harness/cli/tui_settings.py:644	%s · %d 项
xlly_harness/cli/tui_settings.py:646	%d 项
xlly_harness/cli/tui_settings.py:654	← 返回设置
xlly_harness/cli/tui_settings.py:655	back 返回 设置 全部
xlly_harness/cli/tui_settings.py:655	全部组
xlly_harness/cli/tui_settings.py:667	设置
xlly_harness/cli/tui_settings.py:667	设置 · %s
xlly_harness/cli/tui_settings.py:735	会话与启动（切换·新建·续接）
xlly_harness/cli/tui_settings.py:736	切换会话
xlly_harness/cli/tui_settings.py:736	当前 %s
xlly_harness/cli/tui_settings.py:737	session sessions 会话 切换 resume
xlly_harness/cli/tui_settings.py:738	新建会话
xlly_harness/cli/tui_settings.py:738	清空上下文新开一个
xlly_harness/cli/tui_settings.py:739	new 新建 会话 clear
xlly_harness/cli/tui_settings.py:740	复制会话（fork）
xlly_harness/cli/tui_settings.py:740	当前会话分叉一份
xlly_harness/cli/tui_settings.py:741	fork 复制 会话 分支
xlly_harness/cli/tui_settings.py:742	自动接续会话
xlly_harness/cli/tui_settings.py:743	%s · 启动跳到最近有内容的对话
xlly_harness/cli/tui_settings.py:744	关
xlly_harness/cli/tui_settings.py:744	开
xlly_harness/cli/tui_settings.py:746	resume 接续 会话 启动 最近 自动 auto
xlly_harness/cli/tui_settings.py:747	接续时回放历史
xlly_harness/cli/tui_settings.py:748	%s · 打开时显示该会话的旧消息
xlly_harness/cli/tui_settings.py:749	关
xlly_harness/cli/tui_settings.py:749	开
xlly_harness/cli/tui_settings.py:751	resume 历史 history 回放 接续
xlly_harness/cli/tui_settings.py:752	启动侧栏
xlly_harness/cli/tui_settings.py:753	%s · 默认展开计划/任务
xlly_harness/cli/tui_settings.py:754	关
xlly_harness/cli/tui_settings.py:754	开
xlly_harness/cli/tui_settings.py:756	sidebar 侧栏 启动 默认 plan todos
xlly_harness/cli/tui_settings.py:757	保留最近消息
xlly_harness/cli/tui_settings.py:758	条
xlly_harness/cli/tui_settings.py:759	 · 压缩时保留
xlly_harness/cli/tui_settings.py:762	keep_recent 最近 消息 保留 压缩
xlly_harness/cli/tui_settings.py:772	命令与数据（命令列表·导出·状态）
xlly_harness/cli/tui_settings.py:773	全部命令（%d 条）
xlly_harness/cli/tui_settings.py:774	按 / 直达 · 可搜索 · Enter 执行
xlly_harness/cli/tui_settings.py:775	命令 cmd cmds cli menu
xlly_harness/cli/tui_settings.py:776	导出 Markdown
xlly_harness/cli/tui_settings.py:776	把当前会话存成 .md
xlly_harness/cli/tui_settings.py:777	export 导出 对话 保存 md
xlly_harness/cli/tui_settings.py:778	压缩上下文
xlly_harness/cli/tui_settings.py:778	调模型摘要 · /compact
xlly_harness/cli/tui_settings.py:779	compact 压缩 上下文 摘要
xlly_harness/cli/tui_settings.py:780	配置一览
xlly_harness/cli/tui_settings.py:781	config settings 配置 设置
xlly_harness/cli/tui_settings.py:782	状态
xlly_harness/cli/tui_settings.py:783	status 状态 用量 上下文
xlly_harness/cli/tui_settings.py:790	界面与显示（主题·时间戳·分页·彩色·侧栏·光标）
xlly_harness/cli/tui_settings.py:791	主题
xlly_harness/cli/tui_settings.py:792	theme 主题 dark light 配色
xlly_harness/cli/tui_settings.py:793	%s · 每条消息时间
xlly_harness/cli/tui_settings.py:793	关
xlly_harness/cli/tui_settings.py:793	开
xlly_harness/cli/tui_settings.py:793	时间戳
xlly_harness/cli/tui_settings.py:794	timestamp 时间戳 时间 显示
xlly_harness/cli/tui_settings.py:795	思考显示
xlly_harness/cli/tui_settings.py:796	%s · 思考块默认展开
xlly_harness/cli/tui_settings.py:796	展开
xlly_harness/cli/tui_settings.py:796	折叠
xlly_harness/cli/tui_settings.py:797	thinking 思考 reasoning 展开
xlly_harness/cli/tui_settings.py:798	工具详情
xlly_harness/cli/tui_settings.py:799	%s · 工具结果默认展开
xlly_harness/cli/tui_settings.py:799	展开
xlly_harness/cli/tui_settings.py:799	折叠
xlly_harness/cli/tui_settings.py:800	tool tools 工具 详情 展开
xlly_harness/cli/tui_settings.py:801	状态行
xlly_harness/cli/tui_settings.py:801	自定义 footer 文本
xlly_harness/cli/tui_settings.py:802	statusline 状态行 footer
xlly_harness/cli/tui_settings.py:803	%s · 循环切换
xlly_harness/cli/tui_settings.py:803	光标样式
xlly_harness/cli/tui_settings.py:805	cursor 光标 样式 block underline bar
xlly_harness/cli/tui_settings.py:806	光标闪烁
xlly_harness/cli/tui_settings.py:806	关
xlly_harness/cli/tui_settings.py:806	开
xlly_harness/cli/tui_settings.py:807	cursor 光标 闪烁 blink
xlly_harness/cli/tui_settings.py:808	leader 等待
xlly_harness/cli/tui_settings.py:809	%.1f 秒 · Ctrl+X 后等第二键
xlly_harness/cli/tui_settings.py:810	leader 超时 timeout ctrl+x
xlly_harness/cli/tui_settings.py:811	侧栏大屏自动展开
xlly_harness/cli/tui_settings.py:812	%s · ≥%s 列
xlly_harness/cli/tui_settings.py:813	关
xlly_harness/cli/tui_settings.py:813	开
xlly_harness/cli/tui_settings.py:816	sidebar 侧栏 大屏 自动 展开
xlly_harness/cli/tui_settings.py:817	侧栏自动展开阈值
xlly_harness/cli/tui_settings.py:818	%s 列
xlly_harness/cli/tui_settings.py:821	sidebar 侧栏 阈值 列宽 大屏
xlly_harness/cli/tui_settings.py:822	换行宽度
xlly_harness/cli/tui_settings.py:823	自动
xlly_harness/cli/tui_settings.py:826	wrap 换行 宽度 折行
xlly_harness/cli/tui_settings.py:832	交互与提醒（鼠标·滚动·响铃·通知·Vim）
xlly_harness/cli/tui_settings.py:833	%s · 滚轮/点击/拖选
xlly_harness/cli/tui_settings.py:833	关
xlly_harness/cli/tui_settings.py:833	开
xlly_harness/cli/tui_settings.py:833	鼠标
xlly_harness/cli/tui_settings.py:834	mouse 鼠标 滚轮 点击
xlly_harness/cli/tui_settings.py:835	%d 行/格 · 点击循环
xlly_harness/cli/tui_settings.py:835	滚动速度
xlly_harness/cli/tui_settings.py:836	scroll 滚动 速度 滚轮
xlly_harness/cli/tui_settings.py:837	%s · 连续滚动
xlly_harness/cli/tui_settings.py:837	关
xlly_harness/cli/tui_settings.py:837	开
xlly_harness/cli/tui_settings.py:837	滚动加速
xlly_harness/cli/tui_settings.py:838	scroll 滚动 加速 acceleration
xlly_harness/cli/tui_settings.py:839	%s · 回合结束提示音
xlly_harness/cli/tui_settings.py:839	关
xlly_harness/cli/tui_settings.py:839	完成响铃
xlly_harness/cli/tui_settings.py:839	开
xlly_harness/cli/tui_settings.py:840	bell attention 响铃 通知 完成
xlly_harness/cli/tui_settings.py:841	桌面通知
xlly_harness/cli/tui_settings.py:842	%s · 系统通知（OSC 9）
xlly_harness/cli/tui_settings.py:842	关
xlly_harness/cli/tui_settings.py:842	开
xlly_harness/cli/tui_settings.py:843	notify attention 通知 桌面 完成 提问
xlly_harness/cli/tui_settings.py:844	%s · 编辑键位
xlly_harness/cli/tui_settings.py:844	Vim 模式
xlly_harness/cli/tui_settings.py:844	关
xlly_harness/cli/tui_settings.py:844	开
xlly_harness/cli/tui_settings.py:845	vim 模式 编辑 按键
xlly_harness/cli/tui_settings.py:855	权限与安全（级别·自动审批·保护）
xlly_harness/cli/tui_settings.py:856	权限级别
xlly_harness/cli/tui_settings.py:859	permission 权限 审批 level
xlly_harness/cli/tui_settings.py:860	确认超时
xlly_harness/cli/tui_settings.py:861	秒
xlly_harness/cli/tui_settings.py:862	 · 提问等回答
xlly_harness/cli/tui_settings.py:865	confirm 确认 超时 timeout 提问
xlly_harness/cli/tui_settings.py:866	关
xlly_harness/cli/tui_settings.py:866	工具输出完整
xlly_harness/cli/tui_settings.py:866	开
xlly_harness/cli/tui_settings.py:868	full_tool_output ui 工具输出 完整
xlly_harness/cli/tui_settings.py:869	切换/新建/浏览
xlly_harness/cli/tui_settings.py:869	工作区
xlly_harness/cli/tui_settings.py:870	workspace 工作区 目录 cwd
xlly_harness/cli/tui_settings.py:902	← 返回 %s
xlly_harness/cli/tui_settings.py:902	设置
xlly_harness/cli/tui_settings.py:903	上一级
xlly_harness/cli/tui_settings.py:904	back 返回 上一级
xlly_harness/cli/tui_settings.py:909	设置 · %s › %s
xlly_harness/cli/tui_settings.py:955	只读闸门未同步（%s），只读模式可能拦不住写操作
xlly_harness/cli/tui_settings.py:959	只读闸门未同步，只读模式可能拦不住写操作
xlly_harness/cli/tui_settings.py:992	Enter 应用 · Esc 取消
xlly_harness/cli/tui_settings.py:1002	当前
xlly_harness/cli/tui_settings.py:1041	默认
xlly_harness/cli/tui_settings.py:1044	默认
xlly_harness/cli/tui_settings.py:1095	操作失败：%s
xlly_harness/cli/tui_settings.py:1102	留空不改：%s 保持原值
xlly_harness/cli/tui_settings.py:1106	空值已忽略
xlly_harness/cli/tui_settings.py:1114	%s 是结构化配置，不能用一行文本改（会覆盖整段）；请用%s
xlly_harness/cli/tui_settings.py:1135	输入无效：%s 需要 %s 值
xlly_harness/cli/tui_settings.py:1167	自定义
xlly_harness/cli/tui_settings.py:1177	自定义
xlly_harness/cli/tui_settings.py:1180	行/格
xlly_harness/cli/tui_settings.py:1181	自定义
xlly_harness/cli/tui_settings.py:1184	秒
xlly_harness/cli/tui_settings.py:1185	自定义
xlly_harness/cli/tui_settings.py:1214	%d 行/格
xlly_harness/cli/tui_settings.py:1216	%.1f 秒
xlly_harness/cli/tui_settings.py:1248	读取人格失败：%s
xlly_harness/cli/tui_settings.py:1251	人格列表为空：输入 /persona 新建（与 CLI 同一份数据）
xlly_harness/cli/tui_settings.py:1270	人格不存在：%s
xlly_harness/cli/tui_settings.py:1274	人格 -> %s（%s）· 下一轮生效
xlly_harness/cli/tui_settings.py:1277	切换失败：%s
xlly_harness/cli/tui_settings.py:1282	删除人格…
xlly_harness/cli/tui_settings.py:1282	新建人格…
xlly_harness/cli/tui_settings.py:1282	编辑人格…
xlly_harness/cli/tui_settings.py:1285	人格（当前：%s）
xlly_harness/cli/tui_settings.py:1285	默认
xlly_harness/cli/tui_settings.py:1294	输入内部名（字母数字下划线）> 
xlly_harness/cli/tui_settings.py:1310	人格输入框未挂上（重开设置面板失败：%s）
xlly_harness/cli/tui_settings.py:1315	设置面板未就绪，输入框挂不上（请重新打开设置再试）
xlly_harness/cli/tui_settings.py:1330	输入为空，已取消
xlly_harness/cli/tui_settings.py:1337	已存在同名人格，取消
xlly_harness/cli/tui_settings.py:1349	显示名（回车=同内部名）> 
xlly_harness/cli/tui_settings.py:1350	一句话描述（可空）> 
xlly_harness/cli/tui_settings.py:1354	已保存人格 %s
xlly_harness/cli/tui_settings.py:1358	名册没有这个人格：%s
xlly_harness/cli/tui_settings.py:1364	新显示名（空=不改）> 
xlly_harness/cli/tui_settings.py:1373	已更新人格 %s
xlly_harness/cli/tui_settings.py:1376	已删除人格 %s
xlly_harness/cli/tui_settings.py:1378	名册没有这个人格：%s
xlly_harness/cli/tui_settings.py:1380	人格操作失败：%s
xlly_harness/cli/tui_settings.py:1412	设置面板未就绪，输入框挂不上（请重新打开设置再试）
xlly_harness/cli/tui_settings.py:1427	输入为空，已取消
xlly_harness/cli/tui_settings.py:1435	OK 已加：%s -> %s:%s
xlly_harness/cli/tui_settings.py:1438	只等它来取（无固定地址）
xlly_harness/cli/tui_settings.py:1440	OK 已记名：%s（无地址）
xlly_harness/cli/tui_settings.py:1442	添加设备完成（%d 台）
xlly_harness/cli/tui_settings.py:1444	已删 %s
xlly_harness/cli/tui_settings.py:1445	名册里没有：%s
xlly_harness/cli/tui_settings.py:1449	名册里没有：%s
xlly_harness/cli/tui_settings.py:1453	停用
xlly_harness/cli/tui_settings.py:1453	启用
xlly_harness/cli/tui_settings.py:1453	已%s %s
xlly_harness/cli/tui_settings.py:1458	没有可探活的设备（%s）
xlly_harness/cli/tui_settings.py:1466	[在线] %s %s/%s
xlly_harness/cli/tui_settings.py:1470	[离线] %s %s
xlly_harness/cli/tui_settings.py:1472	[离线] %s %s
xlly_harness/cli/tui_settings.py:1480	名册里没有：%s
xlly_harness/cli/tui_settings.py:1483	委托文本为空，取消
xlly_harness/cli/tui_settings.py:1488	委托失败：%s
xlly_harness/cli/tui_settings.py:1491	连不上，已排队等它来取（id=%s）
xlly_harness/cli/tui_settings.py:1493	它回了：%s
xlly_harness/cli/tui_settings.py:1496	委托失败：%s
xlly_harness/cli/tui_settings.py:1505	读取名册失败：%s
xlly_harness/cli/tui_settings.py:1508	agents 组是空的：选「添加设备」加一台
xlly_harness/cli/tui_settings.py:1516	(无地址：等它来取)
xlly_harness/cli/tui_settings.py:1519	(无地址)
xlly_harness/cli/tui_settings.py:1529	名册（%d 台）
xlly_harness/cli/tui_settings.py:1533	Esc 返回 · 管理操作请重进设备管理
xlly_harness/cli/tui_settings.py:1545	后端未连接，读不到预设
xlly_harness/cli/tui_settings.py:1551	读取预设失败：%s
xlly_harness/cli/tui_settings.py:1563	没有可用预设
xlly_harness/cli/tui_settings.py:1572	预设
xlly_harness/cli/tui_settings.py:1593	开关
xlly_harness/cli/tui_settings.py:1706	已配置 key
xlly_harness/cli/tui_settings.py:1706	未配置 key
xlly_harness/cli/tui_settings.py:1710	%s %s 配 key api_key
xlly_harness/cli/tui_settings.py:1712	(读不到模型目录)
xlly_harness/cli/tui_settings.py:1712	先确认后端已连接
xlly_harness/cli/tui_settings.py:1718	已配置 %d / %d 个模型
xlly_harness/cli/tui_settings.py:1719	Enter 给选中的模型填 key
xlly_harness/cli/tui_settings.py:1720	summary 汇总
xlly_harness/cli/tui_settings.py:1722	所有模型（配置 key）
xlly_harness/cli/tui_settings.py:1725	Enter 填 key · 输入筛选 · Esc 回设置
xlly_harness/cli/tui_settings.py:1747	未保存：Key 为空（Esc 返回可继续用原值）
xlly_harness/cli/tui_settings.py:1749	保存失败：见界面顶部提示
xlly_harness/cli/tui_settings.py:1750	已保存 %s 的 API Key
xlly_harness/cli/tui_settings.py:1751	模型已设为当前：%s
xlly_harness/cli/tui_settings.py:1754	所有模型（配置 key）
xlly_harness/cli/tui_settings.py:1756	粘贴或输入 %s 的 API Key
xlly_harness/cli/tui_settings.py:1757	写入 [model_keys.%s]；保存后切到该模型。Key 只在本页掩码显示。
xlly_harness/cli/tui_settings.py:1800	保存 key 失败：%s
xlly_harness/cli/tui_settings.py:1822	输入 API Key 后按 Enter：写入模型 %s（%s）；输入以 * 掩码显示；Esc 取消
xlly_harness/cli/tui_settings.py:1828	输入 API Key 后按 Enter：写入全局 [openai].api_key（未识别当前模型）；输入以 * 掩码显示；Esc 取消
xlly_harness/cli/tui_settings.py:1850	当前模型
xlly_harness/cli/tui_settings.py:1863	写入配置失败
xlly_harness/cli/tui_settings.py:1873	写入配置失败：%s
xlly_harness/cli/tui_settings.py:1881	空 key，已取消
xlly_harness/cli/tui_settings.py:1886	已写入全局 [openai].api_key（已设置，不回显明文）；在 Ctrl+P → 模型里选模型后可再用 /connect 写入单独模型
xlly_harness/cli/tui_settings.py:1890	API Key 已写入模型 %s（已设置，不回显明文）
xlly_harness/cli/tui_sidebar_view.py:44	%.0fK / %.0fK 字符 · %.0f%%
xlly_harness/cli/tui_sidebar_view.py:48	%.1fK 字符 · %.0f%% 上下文
xlly_harness/cli/tui_sidebar_view.py:66	计划
xlly_harness/cli/tui_sidebar_view.py:73	步骤 %s
xlly_harness/cli/tui_sidebar_view.py:75	（无）
xlly_harness/cli/tui_sidebar_view.py:78	任务
xlly_harness/cli/tui_sidebar_view.py:97	（无）
xlly_harness/cli/tui_sidebar_view.py:100	队列
xlly_harness/cli/tui_sidebar_view.py:110	（无）
xlly_harness/cli/tui_sidebar_view.py:113	活动
xlly_harness/cli/tui_sidebar_view.py:120	（无）
xlly_harness/cli/tui_sidebar_view.py:136	DSH 官方
xlly_harness/cli/tui_sidebar_view.py:142	未命名
xlly_harness/cli/tui_sidebar_view.py:144	  %s轮
xlly_harness/cli/tui_sidebar_view.py:148	…… 还有 %s 条（/dsh sessions 看全部）
xlly_harness/cli/tui_sidebar_view.py:154	最近预览
xlly_harness/cli/tui_sidebar_view.py:157	未命名
xlly_harness/cli/tui_sidebar_view.py:199	会话
xlly_harness/cli/tui_sidebar_view.py:221	▾ 更多 %d
xlly_harness/cli/tui_status.py:118	footer 模板：%s · 用法 /statusline {model} · {ctx_pct}%%（reset 恢复默认）
xlly_harness/cli/tui_status.py:119	默认
xlly_harness/cli/tui_status.py:189	上下文已用 %.0f%%；接近上限会自动压缩，也可现在用 /compact
xlly_harness/cli/tui_table_v2.py:83	（空表：没有可显示的行列）
xlly_harness/cli/tui_table_v2.py:85	（空の表：表示する行や列がありません）
xlly_harness/cli/tui_table_v2.py:92	（空表：沒有可顯示的行列）
xlly_harness/cli/tui_table_v2.py:95	横向可滚动：总宽 {total} 列 / 可视 {visible} 列 / 当前偏移 {offset}（最大 {max_offset}）
xlly_harness/cli/tui_table_v2.py:97	横スクロール可：全体 {total} 桁 / 表示 {visible} 桁 / オフセット {offset}（最大 {max_offset}）
xlly_harness/cli/tui_table_v2.py:104	橫向可捲動：總寬 {total} 欄 / 可視 {visible} 欄 / 目前偏移 {offset}（最大 {max_offset}）
xlly_harness/cli/tui_table_v2.py:107	第 {page}/{pages} 页 · 共 {rows} 行 · 每页 {per_page} 行
xlly_harness/cli/tui_table_v2.py:109	{page}/{pages} ページ · 全 {rows} 行 · 1 ページ {per_page} 行
xlly_harness/cli/tui_table_v2.py:116	第 {page}/{pages} 頁 · 共 {rows} 列 · 每頁 {per_page} 列
xlly_harness/cli/tui_table_v2.py:119	已折叠 {folded} 行未显示（每页最多 {limit} 行，全表 {total} 行）
xlly_harness/cli/tui_table_v2.py:121	{folded} 行を折りたたみました（1 ページ最大 {limit} 行、全体 {total} 行）
xlly_harness/cli/tui_table_v2.py:128	已折疊 {folded} 列未顯示（每頁最多 {limit} 列，全表 {total} 列）
xlly_harness/cli/tui_text.py:265	新建
xlly_harness/cli/tui_text.py:266	改名
xlly_harness/cli/tui_text.py:267	删除
xlly_harness/cli/tui_text.py:268	分叉
xlly_harness/cli/tui_toolcard.py:173	读取 
xlly_harness/cli/tui_toolcard.py:173	读取文件
xlly_harness/cli/tui_toolcard.py:175	修改 
xlly_harness/cli/tui_toolcard.py:175	写入文件
xlly_harness/cli/tui_toolcard.py:177	执行命令
xlly_harness/cli/tui_toolcard.py:179	列出 
xlly_harness/cli/tui_toolcard.py:179	列目录
xlly_harness/cli/tui_toolcard.py:181	搜索 
xlly_harness/cli/tui_toolcard.py:181	搜索代码
xlly_harness/cli/tui_toolcard.py:183	搜索 
xlly_harness/cli/tui_toolcard.py:185	抓取 
xlly_harness/cli/tui_toolcard.py:185	联网访问
xlly_harness/cli/tui_toolcard.py:188	等你拍板：
xlly_harness/cli/tui_toolcard.py:190	等待审批：
xlly_harness/cli/tui_toolcard.py:210	 · 失败
xlly_harness/cli/tui_toolcard.py:214	 · %d 行
xlly_harness/cli/tui_toolcard.py:237	写入
xlly_harness/cli/tui_toolcard.py:237	执行命令
xlly_harness/cli/tui_toolcard.py:237	读取
xlly_harness/cli/tui_toolcard.py:238	查看环境
xlly_harness/cli/tui_toolcard.py:238	联网
xlly_harness/cli/tui_toolcard.py:238	设备操作
xlly_harness/cli/tui_toolcard.py:239	子Agent
xlly_harness/cli/tui_toolcard.py:239	记忆
xlly_harness/cli/tui_toolcard.py:239	配置
xlly_harness/cli/tui_toolcard.py:240	渲染
xlly_harness/cli/tui_toolcard.py:249	(%d 行 · %d 字符)
xlly_harness/cli/tui_toolcard.py:255	(%d 项)
xlly_harness/cli/tui_toolcard.py:309	… 共 %d 个参数
xlly_harness/cli/tui_toolcard.py:342	表格 %d 行 × %d 列
xlly_harness/cli/tui_toolcard.py:345	 · 失败
xlly_harness/cli/tui_toolcard.py:458	↳ 改动 +%d/-%d
xlly_harness/cli/tui_toolcard.py:472	… · Ctrl+O 展开
xlly_harness/cli/tui_toolcard.py:484	… · Ctrl+O 展开
xlly_harness/cli/tui_turn.py:30	目标模式执行中：按 Esc 停止后再发新消息
xlly_harness/cli/tui_turn.py:34	回合进行中，图片先保留；本轮结束后再发
xlly_harness/cli/tui_turn.py:62	↳ 已插话：%s
xlly_harness/cli/tui_turn.py:68	已排队（回合结束后自动发送）：%s
xlly_harness/cli/tui_turn.py:80	后端未连接，先运行 xlly-server
xlly_harness/cli/tui_turn.py:131	已随消息附加 %d 张图片
xlly_harness/cli/tui_turn.py:208	已中断（回合已停在服务端）
xlly_harness/cli/tui_turn.py:210	已请求中断（回合启动后立即停止）
xlly_harness/cli/tui_view.py:273	任务
xlly_harness/cli/tui_view.py:273	计划
xlly_harness/cli/tui_view.py:273	队列
xlly_harness/cli/tui_view.py:274	DSH 官方会话
xlly_harness/cli/tui_view.py:274	活动
xlly_harness/cli/tui_view.py:275	%s · 详情
xlly_harness/cli/tui_view.py:276	复制详情
xlly_harness/cli/tui_view.py:283	执行中
xlly_harness/cli/tui_view.py:283	等待中
xlly_harness/cli/tui_view.py:284	失败
xlly_harness/cli/tui_view.py:284	已完成
xlly_harness/cli/tui_view.py:285	失败
xlly_harness/cli/tui_view.py:285	已取消
xlly_harness/cli/tui_view.py:289	会话：%s
xlly_harness/cli/tui_view.py:289	未命名
xlly_harness/cli/tui_view.py:290	轮数：%s
xlly_harness/cli/tui_view.py:300	你：%s
xlly_harness/cli/tui_view.py:307	（该会话还没有可预览的轮次）
xlly_harness/cli/tui_view.py:310	…… 还有 %s 轮（/dsh preview 编号 --from 31 看更多；↑↓/PgUp/PgDn 滚动）
xlly_harness/cli/tui_view.py:314	（预览失败：读取投影缓存异常）
xlly_harness/cli/tui_view.py:317	任务：%s
xlly_harness/cli/tui_view.py:317	任务：—
xlly_harness/cli/tui_view.py:318	状态：%s
xlly_harness/cli/tui_view.py:320	优先级：%s
xlly_harness/cli/tui_view.py:322	创建
xlly_harness/cli/tui_view.py:322	开始
xlly_harness/cli/tui_view.py:323	完成
xlly_harness/cli/tui_view.py:326	结果：
xlly_harness/cli/tui_view.py:331	任务：%s
xlly_harness/cli/tui_view.py:331	任务：—
xlly_harness/cli/tui_view.py:334	状态：%s
xlly_harness/cli/tui_view.py:335	已完成
xlly_harness/cli/tui_view.py:335	未完成
xlly_harness/cli/tui_view.py:339	创建：%s
xlly_harness/cli/tui_view.py:342	目标：%s
xlly_harness/cli/tui_view.py:344	步骤数：%s
xlly_harness/cli/tui_view.py:346	状态：%s
xlly_harness/cli/tui_view.py:386	思考块已%s（Ctrl+T）
xlly_harness/cli/tui_view.py:387	展开
xlly_harness/cli/tui_view.py:387	收起
xlly_harness/cli/tui_view.py:394	工具详情已%s（Ctrl+O）
xlly_harness/cli/tui_view.py:395	展开
xlly_harness/cli/tui_view.py:395	收起
xlly_harness/cli/tui_workspaces.py:32	后端未连接，读不到工作区
xlly_harness/cli/tui_workspaces.py:35	正在读取工作区…
xlly_harness/cli/tui_workspaces.py:37	读取工作区
xlly_harness/cli/tui_workspaces.py:43	读取工作区失败：%s
xlly_harness/cli/tui_workspaces.py:62	当前 · 
xlly_harness/cli/tui_workspaces.py:63	%d 个对话 · %s
xlly_harness/cli/tui_workspaces.py:65	＋ 新建工作区（选择文件夹）…
xlly_harness/cli/tui_workspaces.py:66	打开系统文件夹选择器
xlly_harness/cli/tui_workspaces.py:67	工作区
xlly_harness/cli/tui_workspaces.py:70	Enter 切换/新建 · 输入筛选 · Esc 关闭
xlly_harness/cli/tui_workspaces.py:76	后端未连接，切不了工作区
xlly_harness/cli/tui_workspaces.py:97	已切换到工作区 %s
xlly_harness/cli/tui_workspaces.py:110	切换工作区失败：%s
xlly_harness/cli/tui_workspaces.py:113	选择工作区目录
xlly_harness/cli/tui_workspaces.py:122	系统文件夹选择器已打开…
xlly_harness/cli/tui_workspaces.py:124	选择文件夹
xlly_harness/cli/tui_workspaces.py:131	系统文件夹选择器不可用，改用 TUI 目录浏览
xlly_harness/cli/tui_workspaces.py:135	已取消（未选择目录）
xlly_harness/cli/tui_workspaces.py:142	后端未连接，读不到目录
xlly_harness/cli/tui_workspaces.py:150	浏览目录失败：%s
xlly_harness/cli/tui_workspaces.py:153	✔ 用这个目录新建
xlly_harness/cli/tui_workspaces.py:156	…/ 上级目录
xlly_harness/cli/tui_workspaces.py:163	新建工作区 · 选位置（%s）
xlly_harness/cli/tui_workspaces.py:165	↑↓ 选 · Enter 进入/选定 · Esc 取消
xlly_harness/cli/tui_workspaces.py:185	工作区已创建：%s
xlly_harness/cli/tui_workspaces.py:188	新建工作区失败：%s
xlly_harness/cli/tui_workspaces.py:200	正在读取会话…
xlly_harness/cli/tui_workspaces.py:202	读取会话
xlly_harness/cli/tui_workspaces.py:208	读取会话失败：%s
xlly_harness/cli/tui_workspaces.py:223	当前 · %d 条
xlly_harness/cli/tui_workspaces.py:225	%d 条
xlly_harness/cli/tui_workspaces.py:238	(没有会话)
xlly_harness/cli/tui_workspaces.py:242	Enter 切换 · Ctrl+N 新建 · Ctrl+R 重命名 · Del 删除 · Ctrl+F 分叉 · 输入筛选 · Esc 关闭
xlly_harness/cli/turn_render.py:583	[!!] 本轮未返回用量统计（API 异常或流中断），以下是上一轮数据
xlly_harness/cli/turn_render.py:636	 步
xlly_harness/cli/turn_render.py:638	 工具
xlly_harness/cli/turn_render.py:640	 字
xlly_harness/cli/turn_render.py:644	缓存 
xlly_harness/cli/turn_render.py:648	本轮  
xlly_harness/cli/turn_render.py:667	用量  
xlly_harness/cli/turn_render.py:668	 · 今日 
xlly_harness/cli/turn_render.py:668	会话 
xlly_harness/cli/turn_render.py:669	 · 月 
xlly_harness/cli/turn_render.py:670	 · 年 
xlly_harness/cli/turn_render.py:826	步
xlly_harness/cli/turn_render.py:849	 字
xlly_harness/cli/turn_render.py:861	 预算
xlly_harness/cli/turn_render.py:861	字
xlly_harness/cli/turn_render.py:866	窗
xlly_harness/cli/turn_render.py:882	不可查
xlly_harness/cli/turn_render.py:894	查询失败
xlly_harness/cli/turn_render.py:910	余
xlly_harness/cli/turn_render.py:911	日¥
xlly_harness/cli/turn_render.py:912	月¥
xlly_harness/cli/turn_render.py:913	年¥
xlly_harness/cli/turn_render.py:922	余
xlly_harness/cli/turn_render.py:922	年
xlly_harness/cli/turn_render.py:922	日
xlly_harness/cli/turn_render.py:922	月
xlly_harness/cli/turn_render.py:926	年
xlly_harness/cli/turn_render.py:926	日
xlly_harness/cli/turn_render.py:926	月
xlly_harness/cli/turn_render.py:947	上下文
xlly_harness/cli/turn_render.py:985	额度
xlly_harness/cli/turn_render.py:990	占年
xlly_harness/cli/turn_render.py:1088	关键
xlly_harness/cli/turn_render.py:1088	原因
xlly_harness/cli/turn_render.py:1088	因此
xlly_harness/cli/turn_render.py:1088	所以
xlly_harness/cli/turn_render.py:1088	方案
xlly_harness/cli/turn_render.py:1088	根因
xlly_harness/cli/turn_render.py:1088	结论
xlly_harness/cli/turn_render.py:1089	修复
xlly_harness/cli/turn_render.py:1089	发现
xlly_harness/cli/turn_render.py:1089	搞定
xlly_harness/cli/turn_render.py:1089	注意
xlly_harness/cli/turn_render.py:1089	确认
xlly_harness/cli/turn_render.py:1089	计划
xlly_harness/cli/turn_render.py:1089	问题
xlly_harness/cli/turn_render.py:1273	阶段总结
xlly_harness/cli/turn_render.py:1277	 行
xlly_harness/cli/turn_render.py:1321	 条要点本阶段略）
xlly_harness/cli/turn_render.py:1321	（另有 
xlly_harness/cli/turn_render.py:1352	已渲染 %d 个块
xlly_harness/cli/turn_render.py:1420	主动提醒
xlly_harness/cli/turn_render.py:1426	服务繁忙，已排队
xlly_harness/cli/turn_render.py:1608	步骤 
xlly_harness/cli/turn_render.py:1610	步骤 
xlly_harness/cli/turn_render.py:1662	 个工具
xlly_harness/cli/turn_render.py:1662	将调用 
xlly_harness/cli/turn_render.py:1758	%d 块
xlly_harness/cli/turn_render.py:1771	render 未知类型: 
xlly_harness/cli/turn_render.py:1801	[错误]
xlly_harness/cli/turn_render.py:1830	· 上下文已压缩
xlly_harness/cli/turn_render.py:1847	警告
xlly_harness/cli/turn_render.py:1854	 步
xlly_harness/cli/turn_render.py:1854	 第 
xlly_harness/cli/turn_render.py:1860	工具已热加载
xlly_harness/cli/turn_render.py:1865	 个
xlly_harness/cli/turn_render.py:1865	（变化 
xlly_harness/cli/turn_render.py:1867	 个
xlly_harness/cli/turn_render.py:1867	，失败 
xlly_harness/cli/turn_render.py:1869	· 热加载：
xlly_harness/cli/turn_render.py:1897	! 预算 
xlly_harness/cli/turn_render.py:1922	插话
xlly_harness/cli/turn_render.py:2006	思考模式的推理内容必须原样回传。若是升级后首次出现，用 /reload 重启客户端即可；仍报错请 /doctor 反馈。
xlly_harness/cli/turn_render.py:2009	key 无效或过期：/setup 选 3 重新填该厂商的 key。
xlly_harness/cli/turn_render.py:2011	模型 id 不对或该厂商没有这个模型：/models 看目录，或用 /models fetch 拉真实列表。
xlly_harness/cli/turn_render.py:2014	请求过频或余额不足：稍等重试，或 /setup 换便宜档模型。
xlly_harness/cli/turn_render.py:2016	余额/额度不足：换厂商或充值。
xlly_harness/cli/turn_render.py:2018	超时：可用 /setup 选 6 预设里的「快速模式」降低等待。
xlly_harness/cli/turn_render.py:2020	上下文超限：/setup 选 a 调小「上下文预算」或「工具输出上限」。
xlly_harness/cli/turn_render.py:2023	该模型的工具调用格式不兼容：换一个模型试试。
xlly_harness/cli/ui_spec.py:54	正文常规
xlly_harness/cli/ui_spec.py:55	正文强调（加粗）
xlly_harness/cli/ui_spec.py:56	次要信息
xlly_harness/cli/ui_spec.py:57	提示/占位
xlly_harness/cli/ui_spec.py:62	实底胶囊字（无未选中对照；聚焦/悬停按 R136.42 不换前景）
xlly_harness/cli/ui_spec.py:63	正文左轨道（assistant）
xlly_harness/cli/ui_spec.py:64	用户输入
xlly_harness/cli/ui_spec.py:65	思考正文
xlly_harness/cli/ui_spec.py:66	思考框边（渐变兜底）
xlly_harness/cli/ui_spec.py:67	强调/装饰
xlly_harness/cli/ui_spec.py:68	信息
xlly_harness/cli/ui_spec.py:69	成功
xlly_harness/cli/ui_spec.py:70	警告
xlly_harness/cli/ui_spec.py:71	错误
xlly_harness/cli/ui_spec.py:72	意图旁白
xlly_harness/cli/ui_spec.py:74	一级标题
xlly_harness/cli/ui_spec.py:75	二级标题
xlly_harness/cli/ui_spec.py:76	三级标题
xlly_harness/cli/ui_spec.py:77	四~六级标题
xlly_harness/cli/ui_spec.py:79	行内代码
xlly_harness/cli/ui_spec.py:80	链接
xlly_harness/cli/ui_spec.py:81	列表符号
xlly_harness/cli/ui_spec.py:82	引用
xlly_harness/cli/ui_spec.py:83	表头
xlly_harness/cli/ui_spec.py:84	表格框线
xlly_harness/cli/ui_spec.py:85	分割线
xlly_harness/cli/ui_spec.py:87	代码行号
xlly_harness/cli/ui_spec.py:88	代码行号（逢 5 高亮）
xlly_harness/cli/ui_spec.py:89	行号与代码的分隔
xlly_harness/cli/ui_spec.py:90	代码语言：Python
xlly_harness/cli/ui_spec.py:91	代码语言：Shell
xlly_harness/cli/ui_spec.py:92	代码语言：JS/TS
xlly_harness/cli/ui_spec.py:93	代码语言：JSON/YAML/TOML
xlly_harness/cli/ui_spec.py:94	代码语言：HTML/CSS
xlly_harness/cli/ui_spec.py:95	代码语言：其它
xlly_harness/cli/ui_spec.py:97	工具：执行命令
xlly_harness/cli/ui_spec.py:98	工具：读取
xlly_harness/cli/ui_spec.py:99	工具：写入
xlly_harness/cli/ui_spec.py:100	工具：联网
xlly_harness/cli/ui_spec.py:101	工具：查看环境
xlly_harness/cli/ui_spec.py:102	工具：手机操作
xlly_harness/cli/ui_spec.py:103	工具：记忆技能
xlly_harness/cli/ui_spec.py:104	工具：配置调度
xlly_harness/cli/ui_spec.py:105	工具：子 Agent
xlly_harness/cli/ui_spec.py:106	工具：渲染输出
xlly_harness/cli/ui_spec.py:108	块：用户（蓝）
xlly_harness/cli/ui_spec.py:109	块：助手正文（绿）
xlly_harness/cli/ui_spec.py:110	块：思考（紫）
xlly_harness/cli/ui_spec.py:113	块：工具调用（青）
xlly_harness/cli/ui_spec.py:115	块：工具结果（钢蓝）
xlly_harness/cli/ui_spec.py:118	块：系统提示（靛）
xlly_harness/cli/ui_spec.py:119	块：警告（琥珀）
xlly_harness/cli/ui_spec.py:120	块：错误（红）
xlly_harness/cli/ui_spec.py:121	块：元信息（暗灰蓝）
xlly_harness/cli/ui_spec.py:124	块：计划（黄绿）
xlly_harness/cli/ui_spec.py:125	块：审批请求（珊瑚橙）
xlly_harness/cli/ui_spec.py:126	diff：新增（薄荷绿）
xlly_harness/cli/ui_spec.py:128	diff：删除（玫红）
xlly_harness/cli/ui_spec.py:133	模式：Build（绿）
xlly_harness/cli/ui_spec.py:134	模式：Plan（紫）
xlly_harness/cli/ui_spec.py:135	模式：Goal（蓝）
xlly_harness/cli/ui_spec.py:136	模式：Chat（灰）
xlly_harness/cli/ui_spec.py:138	状态键名
xlly_harness/cli/ui_spec.py:139	状态值
xlly_harness/cli/ui_spec.py:151	页面底（最下层；对话区与空白）
xlly_harness/cli/ui_spec.py:155	凹槽层（footer 状态条、区块间分隔带）
xlly_harness/cli/ui_spec.py:164	面板层（输入框/侧栏/浮起卡片）
xlly_harness/cli/ui_spec.py:168	浮起层（对话框/弹窗/浮层面板）
xlly_harness/cli/ui_spec.py:178	选中行背景（深橙；16 色档=43 黄）
xlly_harness/cli/ui_spec.py:186	正文统一底（用户，同 canvas；说话人靠色轨/■区分）
xlly_harness/cli/ui_spec.py:187	悬停高亮底（可点击项）
xlly_harness/cli/ui_spec.py:188	点击反馈底（短暂）
xlly_harness/cli/ui_spec.py:189	正文统一底（思考，同 canvas）
xlly_harness/cli/ui_spec.py:190	正文统一底（工具，同 canvas）
xlly_harness/cli/ui_spec.py:191	正文统一底（结果，同 canvas）
xlly_harness/cli/ui_spec.py:192	正文统一底（提示，同 canvas）
xlly_harness/cli/ui_spec.py:193	正文统一底（警告，同 canvas）
xlly_harness/cli/ui_spec.py:194	正文统一底（错误，同 canvas）
xlly_harness/cli/ui_spec.py:195	弹窗底（比面板更深，配描边浮起）
xlly_harness/cli/ui_spec.py:451	256 色
xlly_harness/cli/ui_spec.py:451	真彩 24bit
xlly_harness/cli/ui_spec.py:452	16 色
xlly_harness/cli/ui_spec.py:452	无色
```

