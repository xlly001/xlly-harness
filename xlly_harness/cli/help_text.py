HELP = """
【命令行子命令 · 不进交互界面，可被脚本 / CI 调用】
  # [2026-10-20] 命令面（cli/entry.py + cli/run_cmd.py）；启动器已透传（见 xlly.bat / xlly.sh）
  用法：在终端里跑 `xlly <子命令>`（U 盘上：xlly-harness/xlly.bat 或 launchers/xlly.cmd）
  xlly run -p "任务"    非交互跑一轮；正文流式到 stdout
                        --json 结束时一个 JSON ｜ --jsonl 一行一事件
                        --session 名（不存在则建）｜ --resume [名]（不带值 = 最近会话）
                        --timeout 秒 ｜ -v 过程事件进 stderr ｜ --quiet 只出正文
                        --no-start 后端没跑时不自动拉起（直接退出码 3）
  xlly sessions [--json]  列会话（当前会话带 *）
  xlly switch <名字>      切换后端当前会话（只切已有；--json 可机读）
  xlly eval run           跑评测用例并出报告（当前 35 条；--dry-run 只校验不花钱）
                          --cases a,b 只跑指定用例 ｜ --baseline 写基线
                          --report 路径 ｜ --json 输出完整报告 ｜ --min-pass 门槛
  xlly eval diff 旧 新    对比两份报告：质量 Δ / 通过率 Δ / token Δ / 回退清单
  xlly init               首启向导：选模型/填 key/数据根/权限档 + 健康检查（--yes 非交互）
  xlly model [名字]       列出/切换模型
  xlly config [get|set]   查看/设置配置（脱敏）
  xlly doctor [--json]    全量自检：平台/python/数据根/权限/adb/网络/磁盘/密钥
  xlly sync [--go]        三端同步（默认 dry-run 列步骤）
  xlly web                启动 Web 控制台（xlly-saas gateway + 前端）
  xlly update --check     检查新版本
  xlly support bundle     收集脱敏诊断包
  xlly version            打印版本号
  xlly tui                全屏 TUI（opencode 式界面；Ctrl+X 组合键）
  xlly help [命令]        查看子命令用法（例：xlly help run）
  管道用法：git diff | xlly run --json "review 这个改动"
  退出码：0 成功 ｜ 2 用法 ｜ 3 后端不可用 ｜ 4 任务失败 / 未结束 ｜ 130 中断

命令：
  新对话 [名字]      新建对话（本地直处理，同一目录，不进 AI）
  /pick [类型]       弹文件选择器（image/file/pdf/any）
  /tokens [reset]    Token 累计统计
  /more              重看上次完整回答
  /help
  /menu              回到主菜单
  输入末尾加 ??      提示词优化：先把这条输入优化成更好的提示词再自动发出
                     （也支持全角？？；只对发给 AI 的消息生效，命令不受影响）

【设置 · 全部本地完成，不调用模型、不消耗 token】
  /setup  /settings  设置菜单
  /preset            参数预设：均衡 / 最强 / 省钱
  /models            模型目录：列出当前厂商可选模型
  /models all        列出所有厂商的所有模型
  /models use 名字   按名字或 id 切换（也支持编号）
  /models fetch      用你的 key 拉厂商真实模型列表
  /models add 名|id  加自定义模型（名字和 id 分开填）
  /models rm 名字    删自定义模型
  /models providers  看支持哪些厂商、去哪申请 key
  /model [名字]      查看/切换模型（单条写法）

  设置菜单里能做的事：
    1 配置 API Key（自动识别类型）
    2 模型目录（浏览 / 搜索 / 切换，目标厂商没 key 会当场问）
    3 厂商与 Key 管理（每家单独存，来回切不丢 key）
    4 自定义模型（增 / 删）
    5 联网拉取该厂商最新模型
    6 预设（参数套餐）       7 手动选 Provider
    8 改 Base URL            9 预算
    a Agent 参数（步数/上下文/工具输出上限 —— 省 token 主要靠这里）
    e 全部设置（覆盖所有配置项：权限/事件/续接/预算/感知/MCP…）
    0 Logo 风格              t 测试当前连接

  /config            查看配置
  /params            重画状态栏并列出当前生效参数（改完配置后用）
  /test              测试 API 连接
  /logo [风格|preview]  切换启动 logo
  /language [zh|en|ja|ko|es|fr|de|ru|pt|zh-TW]
                     界面语言：不带参数看当前；与 /lang（设备协议语言）无关
  /locale
  /clear             清空对话
  /save /load        保存/加载对话
  /history           消息数
  /resume [编号]     恢复历史对话：不带参数列出全部对话（轮数/时间/首句），
                     带编号或名字则切过去并回放最近几轮
  /sessions          只列对话名
  /sessions search <关键词>  跨会话搜历史正文（片段/角色/时间）
  /sessions tree     分叉树（父子关系缩进展示）
  /dsh               看 DSH 官方 UI 状态（DSH_HOME / host / 后端 / 会话数）
  /dsh sessions [--json]  列出 DSH 官方会话（标题/轮次/更新时间；--json 结构化）
  /dsh start|stop|restart 启停官方 host（走网关，与 WebUI 状态灯同一路径）
  /dsh preview <n> [--from N] [--to M] [--grep 词|正则 [--regex]] [--json]
                     预览第 n 个官方会话的问答（可限轮次范围；读投影缓存）
  /dsh recent [--clear]  最近预览过的会话（h1..h5，可 /dsh preview h1 直接看）
  /dsh sync [--limit N] [--workspace W] [--all] [--exclude W] [--dry-run] [--restart] [--json]
  /dsh export <n>|--all [--out 路径/目录] [--workspace W] [--limit N] [--json]
                     导出 Markdown：单个到「标题.md」，--all 批量到目录（含统计头）
                     触发 XLLY→DSH 会话同步（需要 node + 同级 xlly-saas）
  /fork <新会话名> [前N条]  复制当前会话历史到新会话（给 N 则从中间分叉）
  /switch <名字>     切换到指定对话（不回放内容）
  /tools             列出工具
  /usage             查看 token 用量
  /memory [关键词]   查看记忆（子命令：graph=关系图 / recall / stats）
  /job <命令>        后台启动任务
  /jobs              列出运行中任务
  /superagent [N]    并发内核演示：N 个会话 + DAG + HITL 审批（同 xlly superagent）
  /joblog <id>       查看任务输出
  /kill <id>         终止任务
  /cd <路径>         切换目录
  /pwd /ls           目录操作
  /power             省电模式开关
  /battery           查看电量
  /log               查看日志
  /reload            原地重启客户端（加载最新源码）
  /self              XLLY 自我面板（经验/技能/记忆/知识库/队列）
  /skills            技能库：list / view 名字 / del 名字 / run 名字
  /lessons           经验库：list / del id
  /episodes          情节记忆：recent / search 关键词
  /activity          活动流：看 agent 最近做了什么
  /voice             进入语音模式（连续对话）
【多模式 · 可叠加】
  /plan "目标"       计划模式：先读先规划，拦截写操作，产出计划等审批
  /team "目标"       专家团：架构师->编码->测试->审查，交叉验证
  /team resume       接着上次被中断的专家团继续（跳过已完成的专家）
  /team status       看上轮专家团跑到哪了
  /turn resume       接续上次被中断/未完成的**回合**（启动时若有残留会提示）
  /goal "目标"       目标模式：先理解目标，然后一路执行到达成
                     **不达目标不停**：某步失败会自动换路重排（多轮），
                     只在熔断（Token/时间/连续失败/步数）时才停
  /goal status       看当前目标跑到哪了（/goal list 看全部目标）
  /goal ledger       看 run 账本：每次运行的 token 明细与用量来源（provider/mock/
                     unknown）、单步闸与换路决策、以及"预算闸能否声称已验证"
                     （/goal ledger <run_id> 看某一次；单步累计超 12.5 万会先于
                      全局 500k 硬停该步并暂停）
  /goal stop         主动停下（保留进度，进度都在盘上）
  /team stop         停下**服务端**在跑的那一轮专家团（前台跑的用 Ctrl+C）
  /team reset        丢弃上轮未跑完的专家团进度（此后 /team resume 不会再接上它）
  /goal resume       从断点续跑上次没跑完的目标
  /goal!             同 /goal（等价写法；! 版本不额外提示，直接开跑）
  /arch              看当前架构（与 modes 正交：模式决定"能不能动手"，
                     架构决定"这一轮怎么想"）
  /arch <名字> "目标"  按该架构跑一次：react（默认，= 原有循环）｜plan_execute
                     （先出完整计划再逐步执行，不重规划）｜reflexion（每轮强制
                     自评，不过关带批评重来）｜debate（多角色独立作答 + critic 收敛）
                     ｜union（切 lane 分工推进 + 接缝检查硬闸 + 合成）
                     ｜probe（取证式：列未知项、按影响/成本排序去实测、未核实的如实标注）
                     ｜port（跨平台：勘察宿主能力、按平台分支规划、交付附平台矩阵）
                     ｜frugal（节用：按上下文余量决定步数、每步记账、余量紧就早停）
  /arch <名字>        设为当前架构（写进模式状态，重启仍在）
  /arch reset        回到默认（react）；配置项 architecture 可改初始默认
  叠加写法：/plan /arch debate "目标" —— 模式先拦截（审批/写权限），架构再决定怎么跑
  /agents            跨设备 agent 互联（agent's lang）：看名册/加设备/探活/委托干活
                     写法：/agents add phone@192.168.1.7:8765 ｜ /agents ping ｜
                     /agents task phone 把相册里的截图整理一下 ｜ /agents inbox
                     接力与记忆（v2 M5）：/agents handoff to 名字 [备注]（打包当前会话发过去）
                     ｜ /agents resume 名字 [包ID]（先预览，给包ID才接进当前会话）
                     ｜ /agents lessons sync 名字 [--apply]（默认只预览）
                     发现与延迟（v2 M6）：/agents discover（看发现状态与名单）
                     ｜ /agents discover --listen（前台监听 UDP 信标，Ctrl+C 停）
                     两端要互相加进名册，且 config 的 [agents] token 必须一致
  /lang  /peers  /agentlang  /agentslang    以上四个都是 /agents 的等价写法（历史别名，同一个处理器）
  /fleet             编队观测：一屏看全队（我在哪台/各台在线与版本/队列与最近完成/漂移）
                     写法：/fleet ｜ /fleet trace 任务ID [设备名]（跨设备轨迹合并）
                     （只读观测，不调模型、不花钱；探活超时 AGENTS_LANG_FLEET_TIMEOUT）
  /approve           批准待执行的计划（plan 模式），进入执行
  /reject            放弃待批准的计划
  叠加示例：/plan /team /goal "修复表格渲染错位"
            先规划等审批 -> 批准后组队 -> 目标模式循环直到搞定

  /rag list          列出知识库文档
  /rag index <路径>  索引单个文档
  /rag clear         清空知识库
  /upgrade           自我升级面板
  /backup [tag]      立即备份项目
  /backups           列出备份
  /rollback <name>   回滚到某备份（整包）
  /rollback --turn   每轮文件快照：看/预览/回滚 agent 刚改过的文件
                     （--turn 列出；--turn last 预览；加 --yes 执行）
  /check             自检所有模块 import
  /health            环境检查 + 行为检查（功能是否真的在干活）
  /doctor            体检：行为检查 + 用量 + 备份占用，异常带修法
  /plugins           列出已加载插件
  /reload            热加载：吃进新插件和改过的工具模块（只处理有变化的）
  /reload all        无视指纹全量重载所有工具模块
  # [2026-10-04 补] 以下命令早已在 slash_commands.py 里注册，但 HELP 里漏写了，
  # 用户打 /help 查不到它们。补齐。
  /fix               一键修复：调健康检查修复接口，自动处理检测到的问题
  /status            运行状态速览（会话 / 模型 / 连接等）
  /loglevel [级别]   查看或修改日志级别
  /queue             查看后台任务队列
  /persona           人格 / 角色管理
  /ws                工作区面板：列出工作区及其下的会话，可进入
  /unlock [all]      解锁按需加载的工具；all = 一次解锁全部
  /vault [status|unlock|save]
                     保险库：看状态 / 输密码解锁并生效 / 把 api_key 等加密存库
  /trace [list|id|replay id]
                     轨迹：列今天的 / 渲染某条（树形）/ 按序回放（--day 看往日、--step 逐步）
  /audit [名字]      只读自检：孤儿符号 / 工具 schema↔实现 / 配置双向核对 / 失败路径 / 便携路径
  /proactive [inbox|stats|clear]
                      主动提醒：最近通过闸门的提醒 / 近 7 天统计 / 清空出件箱
  /eval              最近一次离线评测（xlly eval all：主动闸门+记忆检索）与基线 Δ
  /knowledge [关键词|all]
                     agent 常识库：基本不会变的稳定事实（编码/路径/原子写/引号/git/便携 Python）
  # [2026-10-04 补] 第二批。这 11 个命令其实注册在 commands.py 与 wui/entry.py
  # 里（斜杠命令有三个处理器，不是只有 slash_commands.py），HELP 同样漏了。
  # 补完这批后，HELP 与代码里实际注册的 70 个命令完全对齐。
  /banner            重画顶部横幅与状态栏（同 /params）
  /logs [级别]       查看日志
  /logs-clear        清空服务端的内存日志（会话与盘上日志不受影响）
  /net               网络连通状态（在线 / 离线）
  /new <名字>        新建会话
  /pager on|off      长输出分页开关
  /r  /reason        重看本轮的推理过程
  /restart           原地重启客户端（加载最新源码，同 /reload）
  /tasks             查看任务列表
  /q  /quit          退出（/exit 的别名）
  /exit              退出

【都支持不带斜杠的裸命令写法】
  /task save [标题]     把当前任务存成断点（返回 task-id，可退出后恢复）
  /task load <id>       恢复断点：会话 / 目录 / 子任务 / 上下文快照
  /task list [--all]    列出全部断点
  /task rm <id>         删除某个断点
  # [2026-10-16 补] 下面三个是 /task save|load|list 的等价写法。原来只在末尾用散文
  # 提了一句"等价写法"——散文里的别名**不会进补全/清单**（解析器只认行首的 /xxx），
  # 所以用户按 Tab 补不出来。现在各自单独列一行，可补全、可搜索。
  /save-task            同 /task save（可带标题）
  /load-task            同 /task load <id>
  /list-task            同 /task list
  /ckg build [路径]     建/增量更新项目代码本地向量库（纯本地，源码不外传）
  /ckg query <文本>     检索相关代码片段
  /ckg clear            清空该库
  /ckg status           查看索引状态（条目数 / 最近构建时间）
  /plugin list          插件清单：启用状态 / 工具数 / 体积 / 冗余文件
  /plugin enable <名>   启用插件
  /plugin disable <名>  禁用插件（下一轮热加载即卸载它的工具）
  /plugin reload        强制热加载（等价 /reload all）
  /plugin prune         把插件目录里的 .bak/.pyc 归档（高危：需二次确认）
  /batch run <文件>     按 .task 脚本顺序执行（--dry-run 只看计划不执行）
  /batch list           列出 .task 脚本
  /batch show <文件>     显示解析后的执行计划
  /log turn [n]         看回合日志（思考 / 工具调用，需开启持久日志）
  /log files            列出日志文件与体积
  /log on | off         开 / 关「思考正文落盘」
  /log level <级别>     修改日志级别（DEBUG/INFO/WARN/ERROR）
  /log prune            按保留天数清理回合日志
  说明：save-task / load-task / list-task 是 /task save|load|list 的等价写法
"""


def visible() -> str:
    """给用户看的 HELP：**去掉内部注释行**。

    [2026-10-16 修·CLI 质量] HELP 是纯文本、被三处直接 `print` 给用户
    （slash_commands 的 /help、session_loop 的 help/?、wui 的帮助页），
    而字符串里混着 8 条工程笔记（`# [2026-10-04 补] 以下命令……HELP 里漏写了` 之类）——
    实测**会原样打印在用户的 /help 里**，还会被 completion 的续行逻辑吸进上一条命令的
    说明里。注释留在源码里对下一位维护者有用，但不该出现在用户界面。

    渲染用户可见的帮助请一律走这里；解析命令仍用 HELP（注释行对解析无意义，会被跳过）。
    """
    out = []
    for ln in (HELP or "").splitlines():
        if ln.lstrip().startswith("#"):
            continue
        out.append(ln.rstrip())
    collapsed = []
    for ln in out:
        if ln == "" and collapsed and collapsed[-1] == "":
            continue
        collapsed.append(ln)
    return "\n".join(collapsed).strip("\n")
