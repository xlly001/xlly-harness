"""风险分类：根据工具名 + 参数判定危险等级。"""
import os
import re

LEVELS = {"safe": 0, "caution": 1, "dangerous": 2, "critical": 3}
LEVEL_LABELS = {"safe": "安全", "caution": "谨慎",
                "dangerous": "危险", "critical": "极危"}


# 命令模式：regex, 等级, 原因
DANGEROUS_PATTERNS = [
    # 删除
    (r"\brm\s+(-[a-zA-Z]*[rR][a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*[rR]|\s+-r\s+-f|\s+-f\s+-r)\b",
     "dangerous", "递归+强制删除"),
    (r"\brm\s+-[rR]\b", "caution", "递归删除"),
    (r"\brm\s+/[a-z]", "critical", "删除根路径下文件"),
    (r"\brm\s+-rf?\s+[~$/]", "dangerous", "删除家目录或根路径"),

    # 系统控制
    (r"\b(reboot|shutdown|halt|poweroff)\b", "dangerous", "重启/关机"),
    (r"\bpm\s+(uninstall|clear)\b", "dangerous", "卸载应用/清数据"),
    (r"\bsu\b", "critical", "切换到 root"),
    (r"\bsudo\b", "dangerous", "提权执行"),
    (r"\bsystemctl\b", "dangerous", "改系统服务"),

    # 权限
    (r"\bchmod\s+777", "caution", "开放全部权限"),
    (r"\bchmod\s+-R", "caution", "递归改权限"),
    (r"\bchown\s+-R", "caution", "递归改归属"),

    # 网络执行远程脚本
    (r"\bcurl\b[^|;]*\|\s*(sh|bash|zsh|python)\b",
     "dangerous", "管道执行远程脚本"),
    (r"\bwget\b[^|;]*\|\s*(sh|bash|zsh|python)\b",
     "dangerous", "管道执行远程脚本"),

    # 磁盘
    (r"\b(dd|mkfs|fdisk|parted)\b", "critical", "磁盘操作"),
    (r"\bformat\b", "critical", "格式化"),

    # 系统目录
    (r"/system(/|\s|$)", "dangerous", "操作 /system"),
    (r"/data/data(/|\s|$)", "dangerous", "操作应用数据"),
    (r"/data(/|\s|$)", "caution", "操作 /data"),

    # 重定向覆盖
    (r">\s*/(system|data|etc|proc|sys)", "critical", "覆盖系统文件"),

    # 进程
    (r"\bkill\s+-9\s+-1\b", "dangerous", "杀所有进程"),
    (r"\bkillall\b", "caution", "批量杀进程"),
    (r"\bpkill\s+-9\b", "caution", "强杀进程"),
    # [2026-09-30] 自杀风险：命中 xlly 自身进程名 / 服务端口，会把 agent 自己杀掉。
    # 事故：agent 执行 pkill -9 -f xlly-daemon 重启服务，结果连自己一起杀了。
    (r"\b(pkill|killall)\b[^|;]*\bxlly", "critical", "会杀掉 xlly 自身进程"),
    (r"\bkill\b[^|;]*\bxlly", "critical", "会杀掉 xlly 自身进程"),
    (r"\bfuser\s+-k\b[^|;]*8765", "critical", "会释放 xlly 服务端口"),

    # 包管理
    (r"\bpkg\s+(uninstall|remove)\b", "caution", "卸载软件包"),
    (r"\bapt\s+(remove|purge|autoremove)\b", "caution", "卸载软件包"),

    # 网络
    (r"\biptables\b", "dangerous", "改防火墙"),
    (r"\bssh\s+[^|]", "caution", "远程连接"),
    # [2026-11-07 修·P0] nc 家族按真实行为定级。
    # 旧规则 `\b(nc|ncat)\s+-l\b` 有两个漏洞：① 只认孤立的 -l，-lp / -lvp / -lnvp
    # 这些合并写法全部漏过（实测 `nc -lvp 4444` 判 safe）；② 命中时只给 caution，
    # 而默认 max_risk=caution，等于照样自动放行 —— 有级别但没拦住。
    # 现在：执行命令（-e / -c / --exec）是最无歧义的反弹 shell 形态，给 critical；
    # 单纯监听给 dangerous；合并写法一并覆盖。`[^|;&]*` 用来把匹配限制在同一条
    # 简单命令内，避免跨 `|`、`;`、`&&` 抓到下一条命令的选项造成误判。
    (r"\b(nc|ncat|netcat)\b[^|;&]*\s--exec\b",
     "critical", "反弹 shell（--exec 执行命令）"),
    (r"\b(nc|ncat|netcat)\b[^|;&]*\s-[a-zA-Z]*e[a-zA-Z]*\b",
     "critical", "反弹 shell（-e 执行命令）"),
    (r"\b(nc|ncat|netcat)\b[^|;&]*\s-[a-zA-Z]*c[a-zA-Z]*\b",
     "critical", "反弹 shell（-c 执行命令）"),
    (r"\b(nc|ncat|netcat)\b[^|;&]*\s-[a-zA-Z]*l[a-zA-Z]*\b",
     "dangerous", "监听端口"),
    # tcpdump 落盘：-w 把流量写成文件，明文凭据/会话会被留在磁盘上
    (r"\btcpdump\b[^|;&]*\s-[a-zA-Z]*w[a-zA-Z]*\b",
     "dangerous", "抓包落盘（-w 写文件，可能截获凭据）"),
    # Web 漏洞扫描：双用途，拦死不合适，但要有级别（级别 + 强制询问见 FORCE_ASK_PATTERNS）
    (r"\bnikto\b", "caution", "Web 漏洞扫描"),

    # git 破坏性
    (r"\bgit\s+push\b.*(--force|-f)\b", "dangerous", "强推覆盖远端"),
    (r"\bgit\s+reset\s+--hard\b", "caution", "丢弃本地改动"),
    (r"\bgit\s+clean\s+-[fdFD]", "caution", "删除未跟踪文件"),
    (r"\bgit\s+branch\s+-D\b", "caution", "强删分支"),

    # 环境变量导出重要项
    (r"\bexport\s+PATH\s*=", "caution", "修改 PATH"),

    # history 覆盖
    (r">\s*\.bash_history\b", "caution", "清除历史"),
]

# 工具本身的风险
TOOL_RISK = {
    # dangerous
    "self_rollback": ("dangerous", "回滚代码（丢失改动）"),
    "rag_clear": ("dangerous", "清空知识库"),
    "self_git_pull": ("caution", "从远端拉取代码"),
    "self_write_file": ("caution", "改自己代码"),
    "self_edit_file": ("caution", "改自己代码"),
    "plugin_create": ("caution", "安装插件"),
    # [2026-10-13 修·审计发现] 下载 = 往用户给的路径写盘（可覆盖任意文件），
    # 原来它被 permission 当"只读网络工具"直接放行。
    "download_file": ("caution", "下载文件到本地（会写盘）"),
    # caution
    "take_photo": ("caution", "调用摄像头"),
    "take_photo_and_see": ("caution", "拍照并上传分析"),
    "see_image": ("caution", "读取图片"),
    "set_brightness": ("caution", "改屏幕亮度"),
    "set_volume": ("caution", "改音量"),
    "torch": ("caution", "开关手电筒"),
    "job_kill": ("caution", "终止后台任务"),
    "forget": ("caution", "删除记忆"),
    "rag_remove": ("caution", "从知识库移除"),
    "get_location": ("caution", "获取 GPS 定位"),
    "sms_list": ("caution", "读取短信"),
    "termux_clipboard_get": ("caution", "读取剪贴板"),
    # [2026-09-30] 新接入的只读设备能力：都是读隐私或改外观，
    # 标 caution 让它们走审批闸门（full 档位下照旧直接放行）。
    "list_contacts": ("caution", "读取通讯录"),
    "call_log": ("caution", "读取通话记录"),
    "phone_status": ("caution", "读取电话/网络状态"),
    "notification_history": ("caution", "读取通知栏内容"),
    "notification_dismiss": ("caution", "移除通知"),
    "read_sensor": ("caution", "读取传感器"),
    "list_sensors": ("safe", "列出传感器名"),
    "camera_info": ("safe", "读相机参数"),
    "audio_info": ("safe", "读音频参数"),
    "tts_engines": ("safe", "列出 TTS 引擎"),
    "media_control": ("caution", "控制媒体播放"),
    "set_wallpaper": ("caution", "改壁纸"),
    "toast": ("safe", "弹提示"),
    "speech_to_text": ("caution", "调用麦克风做语音识别"),
    "start_recording": ("caution", "调用麦克风录音"),
    "stop_recording": ("safe", "停止录音"),
    "share_file": ("caution", "把文件分享到外部应用"),
    "cell_info": ("caution", "读取基站/信号信息"),
    "fingerprint_auth": ("caution", "弹指纹验证（阻塞等用户）"),
    "download_url": ("caution", "联网下载文件"),
    "open_file": ("caution", "用系统应用打开文件/URL"),
    "media_scan": ("safe", "登记文件进媒体库"),
    # [2026-09-30] 通用设备接入：能操作手机以外的设备，风险不低
    "devices_list": ("safe", "列出可连设备"),
    "adb_shell": ("dangerous", "在另一台设备上执行任意命令"),
    "adb_devices_detail": ("safe", "读另一台设备信息"),
    "adb_pull": ("caution", "从另一台设备拉取文件"),
    "adb_push": ("caution", "推送文件到另一台设备"),
    "adb_connect_wifi": ("caution", "用 WiFi 连接 adb 设备"),
    "serial_list": ("safe", "列出串口设备"),
    "serial_hint": ("safe", "串口接入排查提示"),
    # [2026-09-30] 数据恢复：扫描只读，落盘写本地
    "recovery_targets": ("safe", "列出可恢复的字节源"),
    "recovery_scan": ("safe", "只读扫描已删数据"),
    "recovery_save": ("caution", "把恢复结果写入本地磁盘"),
    "recovery_howto": ("safe", "恢复操作说明"),
    # [2026-09-30] 手机连电脑
    "pc_scan": ("caution", "扫描局域网找电脑"),
    "pc_check": ("safe", "检查电脑可达性"),
    # [2026-10-12 补] agent's lang（跨设备互联）：本机零副作用，只是给**名册内**
    # 的对端发一条签名消息。以前不在表里 -> 风险判定走兜底，在收紧档位下变成
    # "要问"，而无 TTY 的服务器上没人能批准（云 agent 因此被拦三次、只能绕开工具）。
    # 对端跑什么由对端自己的审批门决定，本机不该替它把关。
    "agents_lang": ("safe", "给名册内对端发消息（不改本机）"),
    "peer_list": ("safe", "看本机 agent 名册"),
    "peer_ask": ("safe", "问对端一句话（不改本机）"),
    "peer_notify": ("safe", "通知对端（不等结果）"),
    "peer_task": ("safe", "委托对端干活（对端自己审批）"),
    "peer_broadcast": ("safe", "群发通知（逐台发，无中继）"),
    "pc_keygen": ("caution", "生成 SSH 密钥"),
    "pc_exec": ("dangerous", "在电脑上执行命令"),
    "pc_upload": ("caution", "上传文件到电脑"),
    "pc_download": ("caution", "从电脑下载文件"),
    "pc_howto": ("safe", "连电脑操作说明"),
    "pc_bare_howto": ("safe", "裸电脑场景说明"),
    # [2026-09-30] USB 引导：把 helper 送到电脑并驱动它
    "pcrun_prepare": ("caution", "生成要送到电脑的 helper"),
    "pcrun_serve": ("caution", "起 HTTP 分发服务"),
    "pcrun_stop_serve": ("safe", "停止分发服务"),
    "pcrun_ping": ("safe", "检查电脑 helper"),
    "pcrun_exec": ("dangerous", "在电脑上执行代码"),
    "pcrun_ls": ("caution", "浏览电脑目录"),
    "pcrun_get": ("caution", "从电脑下载文件"),
    "pcrun_put": ("caution", "上传文件到电脑"),
    "pcrun_howto": ("safe", "USB 引导步骤说明"),
    # [2026-09-30] 连电脑的替代通道（SMB / HTTP）
    "smb_login": ("caution", "保存电脑共享凭据"),
    "smb_ls": ("caution", "浏览电脑共享文件"),
    "smb_get": ("caution", "从电脑共享下载"),
    "smb_put": ("caution", "上传文件到电脑共享"),
    "http_fetch": ("caution", "从 HTTP 地址下载"),
    "pc_alt_howto": ("safe", "连电脑路线说明"),
    # [2026-11-07 修·P0] shell 执行面：这几个工具会真的跑命令，身份必须显式登记。
    # 不登记就落到兜底 safe —— 同一串 `rm -rf ~` 在 run_shell 判 dangerous、
    # 在 safe_run 却判 safe（上一轮实测的 P0，源头就是这里缺项）。
    # 基线给 safe，与 run_shell 的有效基线一致：避免 `safe_run("ls")` 被抬成
    # caution 造成大面积提示；真正的风险由 _cmd_text() 抽出的命令内容按
    # DANGEROUS_PATTERNS 抬高。
    "safe_run": ("safe", "执行 shell 命令（内容按规则定级）"),
    "sec_run": ("safe", "调用白名单工具（内容按规则定级）"),
    # [2026-11-09 修·实跑审计 H9] 基础执行面工具必须**显式登记**。
    # 未登记的工具从此按 critical（最高风险）处理，不再有"默认 safe"兜底；
    # 这几项是日常主路径，登记值与改动前的有效基线一致，行为保持不变。
    # 真正的风险仍由 _cmd_text()/敏感路径按内容抬高，不是"登记了就永远安全"。
    "read_file": ("safe", "读取文件"),
    "write_file": ("safe", "写入文件（敏感路径另行抬高）"),
    "edit_file": ("safe", "编辑文件（敏感路径另行抬高）"),
    "apply_patch": ("safe", "应用补丁（敏感路径另行抬高）"),
    "data_set": ("safe", "写入数据记录"),
    "run_shell": ("safe", "执行 shell 命令（内容按规则定级）"),
    "run_shell_bg": ("safe", "后台执行 shell 命令（内容按规则定级）"),
    # [2026-11-09 R136.57] 全量工具风险普查：纯计算 / 纯文本类显式登记 safe。
    # 五条判据（只读、不触网、不写盘、不启子进程、不改系统状态）逐个人工读码确认，
    # 静态调用图无写盘/网络/子进程/状态变更调用；取证见
    # 2026-11-09/tool-risk-census/outputs/REPORT.md。此处"safe"只表示无副作用，
    # 不代表输出内容经过安全审查。
    "b64_codec": ("safe", "base64 编解码（纯内存）"),
    "json_tool": ("safe", "JSON 格式化 / 校验（纯内存）"),
    "text_diff": ("safe", "文本差异（纯内存）"),
    "text_stats": ("safe", "文本统计（纯内存）"),
    "emit_plan": ("safe", "输出计划文本（纯内存）"),
    "intent": ("safe", "意图解析（纯规则）"),
    "explain_error": ("safe", "错误解释（纯规则）"),
    "format_tool_error": ("safe", "工具错误格式化（纯规则）"),
    "hack_hash_id": ("safe", "哈希 / ID 计算（纯内存）"),
    "hack_jwt": ("safe", "JWT 解析（纯内存，不校验签名）"),
    "plugin_template": ("safe", "生成插件模板文本（纯内存）"),
    "sec_pw_strength": ("safe", "口令强度评分（纯计算）"),
    "self_doubt": ("safe", "自疑模式判定（只读配置阈值）"),

    # ── [2026-11-09 R136.74] 只不可解析队列（121）逐个人工复核收敛 ──────────
    # 来源：scripts/tool_risk_census.py --analyze 的「仅 UNRESOLVED、无已证实
    # 副作用」清单。静态分析没跟进去，不等于安全；每一条都读了实现再定级。
    # 判据：只要存在写盘 / 触网 / 子进程 / 系统状态 / 委派执行中的任意一条，
    # 就不进 safe。逐条取证与反例见
    # 2026-11-09/tool-risk-triage/outputs/REPORT.md。
    # —— safe：只读或纯内存，五条判据全满足 ——
    "uuid_gen": ("safe", "生成 UUID（纯内存）"),
    "csv_tool": ("safe", "CSV 解析 / 生成（纯内存）"),
    "url_tool": ("safe", "URL 编解码（纯内存）"),
    "regex_tool": ("safe", "正则匹配（纯内存）"),
    "jwt_decode": ("safe", "JWT 解码（纯内存，不校验签名）"),
    "random_gen": ("safe", "生成随机数 / 随机串（纯内存）"),
    "time_conv": ("safe", "时间换算（纯内存）"),
    "todo_scan": ("safe", "扫描 TODO（只读文件）"),
    "cron_parse": ("safe", "解析 cron 表达式（纯内存）"),
    "table_query": ("safe", "查询本地数据表（只读）"),
    "log_slice": ("safe", "截取日志片段（只读）"),
    "auto_learn_stats": ("safe", "读取自动学习统计（只读日志）"),
    "hack_codec": ("safe", "编解码工具箱（纯内存）"),
    "sec_mask": ("safe", "敏感信息脱敏（只读输入）"),
    "sec_hmac": ("safe", "HMAC 计算（纯内存）"),
    "sec_kdf": ("safe", "密钥派生计算（纯 CPU）"),
    "sec_webshell_scan": ("safe", "WebShell 特征扫描（只读）"),
    "sec_obfuscation": ("safe", "混淆代码识别（只读）"),
    "sec_secrets": ("safe", "密钥泄漏扫描（只读）"),
    "sec_entropy": ("safe", "熵值分析（只读输入）"),
    "sec_url_audit": ("safe", "URL 风险审计（纯规则）"),
    "common_knowledge": ("safe", "通用知识查询（纯内存）"),
    "data_table": ("safe", "数据表渲染（纯内存）"),
    "render": ("safe", "渲染文本输出（仅标准输出）"),
    "styled_output": ("safe", "样式化输出（纯内存）"),
    "context_pack": ("safe", "打包上下文快照（只读扫描）"),
    "memory_audit": ("safe", "记忆库健康审计（只读连接，不建库）"),
    "route_tasks": ("safe", "任务路由规划（纯内存）"),
    "batch_list": ("safe", "列出批处理任务（只读）"),
    "self_progress": ("safe", "读取成长进度（只读日志）"),
    "search_sessions": ("safe", "检索历史会话（只读，坏文件跳过）"),
    "watch_dir": ("safe", "轮询目录变化（只读，不落盘）"),
    "ask_user": ("safe", "向用户提问并等待回答（无 FS / 网络 / 状态写入）"),
    # —— caution：有界副作用（写盘 / 子进程 / 触网 / 建库 / 改本机状态） ——
    "host_caps": ("caution", "读取主机能力（会做本机探测，含回环端口）"),
    "proc_list": ("caution", "列出进程（调用系统进程查询）"),
    "host_ports": ("caution", "列出端口（调用 netstat / lsof）"),
    "clipboard_rw": ("caution", "读 / 写剪贴板"),
    "screen_capture": ("caution", "截屏并写盘"),
    "window_list": ("caution", "列出窗口（调用系统查询）"),
    "browser_ctl": ("caution", "控制浏览器标签页（触网）"),
    "open_path": ("caution", "用系统程序打开路径"),
    "open_url": ("caution", "用系统浏览器打开 URL"),
    "list_installed": ("caution", "列出已安装软件（调用包管理器）"),
    "notify_send": ("caution", "发送系统通知"),
    "speak": ("caution", "语音朗读"),
    "volume_get": ("caution", "读取音量（调用系统命令）"),
    "volume_mute": ("caution", "切换静音"),
    "peer_caps": ("caution", "探测对端设备能力（触网）"),
    "peer_route": ("caution", "按对端能力路由（触网探测）"),
    "android_uia_connect": ("caution", "连接 Android UIAutomator（启动 adb）"),
    "android_uia_find": ("caution", "查询 Android 控件（经 adb）"),
    "android_uia_wait": ("caution", "等待 Android 控件（经 adb）"),
    "autopilot_plan": ("caution", "生成自动目标计划（写目标文件）"),
    "autopilot_status": ("caution", "查看目标进度（按需创建目标目录）"),
    # [2026-11-13 修·P0-5] `goal_done` 是自续 /goal 的**唯一**达成硬信号
    # （tools/autopilot_tools.py），却一直没进本表。2026-11-09 H9 把「未登记 =
    # critical」生效后，它在自动审批/无人值守路径（Web `/v1/mode/goal`、CLI 自续）
    # 一律被判「需人工确认」→ `needs-decision` → PAUSED，目标永远到不了
    # COMPLETED（goal_web_e2e_test 场景 A/E 就是这么红的）。
    # 它只写本地 goal_state.json，产出物仍由引擎到盘上逐个核对，故按 safe 登记
    # （与 `data_set`「写入数据记录」同口径），不是放松任何安全判据。
    "goal_done": ("safe", "登记目标达成声明（只写本地目标状态，产出物由引擎到盘核对）"),
    "ckg_build": ("caution", "构建代码知识图谱（写索引）"),
    "ckg_query": ("caution", "查询代码知识图谱（打开 SQLite，可能建库 / WAL）"),
    "ckg_clear": ("caution", "清空代码知识图谱索引"),
    "context_layers": ("caution", "查看上下文分层预算（坏会话文件会改名留档）"),
    "android_ask_dialog": ("caution", "系统弹窗询问（启动外部进程）"),
    "linux_ask_dialog": ("caution", "系统弹窗询问（启动外部进程）"),
    "macos_ask_dialog": ("caution", "系统弹窗询问（启动外部进程）"),
    "win_ask_dialog": ("caution", "系统弹窗询问（启动外部进程）"),
    "lock_all_tools": ("caution", "锁定未解锁工具（写状态文件）"),
    "find_skill": ("caution", "查找匹配技能（按需创建技能目录）"),
    "clear_queue": ("caution", "清空技能队列（写盘）"),
    "auto_learn_now": ("caution", "立即自动学习（写技能文件）"),
    "pick_media": ("caution", "调系统选择器选媒体（写收件目录）"),
    "pick_file": ("caution", "调系统选择器选文件（写收件目录）"),
    "memory_layer_hint": ("caution", "记忆分层提示（首次会建库）"),
    "memory_hygiene": ("caution", "记忆卫生审计（首次会建库）"),
    "memory_graph": ("caution", "记忆图谱查询 / 删除（写库）"),
    "db_query": ("caution", "查询记忆数据库（首次会建库）"),
    "episode_remember": ("caution", "写入情景记忆（写库）"),
    "episode_prune": ("caution", "清理情景记忆（删库记录）"),
    "memory_layers": ("caution", "查看记忆分层（首次会建库）"),
    "persona_delete": ("caution", "删除人格设定"),
    "rag_index_dir": ("caution", "为目录建立 RAG 索引（写索引）"),
    "record_stop": ("caution", "停止录制并写文件"),
    "win_record_stop": ("caution", "停止录制并写文件（Windows 别名）"),
    "resume_cancel": ("caution", "取消续跑标记（删除状态）"),
    "skill_upgrade": ("caution", "升级技能（写技能文件）"),
    "skill_status": ("caution", "查看技能状态（按需创建技能目录）"),
    "skill_stats": ("caution", "技能统计（按需创建技能目录）"),
    "skill_delete": ("caution", "删除技能"),
    "agent_send": ("caution", "给子代理发消息（写信箱）"),
    "agent_wait": ("caution", "等待子代理（回收运行态会写盘）"),
    "agent_list": ("caution", "列出子代理（回收运行态会写盘）"),
    "agent_result": ("caution", "读取子代理结果（回收运行态会写盘）"),
    "team_task_create": ("caution", "创建团队任务（写任务板）"),
    "team_task_list": ("caution", "列出团队任务（坏文件会改名留档）"),
    "team_task_get": ("caution", "读取团队任务（坏文件会改名留档）"),
    "team_task_claim": ("caution", "认领团队任务（写任务板）"),
    "team_task_complete": ("caution", "完成团队任务（写任务板）"),
    "team_task_update": ("caution", "更新团队任务（写任务板）"),
    # —— dangerous：不可逆或扩大执行面 ——
    "proc_kill": ("dangerous", "终止进程"),
    "mouse_control": ("dangerous", "模拟鼠标操作"),
    "sleep": ("dangerous", "使系统休眠"),
    "logout": ("dangerous", "注销当前会话"),
    "install_pkg": ("dangerous", "安装系统软件包"),
    "set_auto_approve": ("dangerous", "修改自动审批配置（可关闭确认）"),
    "autopilot_run": ("dangerous", "执行自动目标（派子代理执行）"),
    "autopilot_resume": ("dangerous", "续跑自动目标（派子代理执行）"),
    "batch_run": ("dangerous", "批量执行任务脚本"),
    "unlock_all_tools": ("dangerous", "解锁全部工具（扩大执行面）"),
    "hot_reload": ("dangerous", "热重载代码 / 插件（执行磁盘代码）"),
    "parallel_subagents": ("dangerous", "并行派生子代理执行"),
    "pipeline_subagents": ("dangerous", "流水线派生子代理执行"),
    "set_permission": ("dangerous", "修改权限档位（可关闭确认）"),
    "resume_now": ("dangerous", "立即续跑任务（派子代理执行）"),
    "route_execute": ("dangerous", "按路由派发执行"),
    "spawn_subagent": ("dangerous", "派生子代理执行"),
    "run_team": ("dangerous", "运行团队协作执行"),
    "win_path": ("dangerous", "修改系统 PATH"),
    "win_startup": ("dangerous", "修改开机启动项"),
    "win_reg": ("dangerous", "写 Windows 注册表"),
}

# ── [2026-11-15 L1] 未登记工具补表：需要确认的那几批 ────────────────
# 只往表里加条目，不改 classify()/is_registered() 的逻辑；只读那一批走
# permission.READONLY_TOOLS。每条的等级依据见 safety/tool_risk_data.py。
# try 兜住：数据模块坏了这些工具仍是「未登记 = critical」。
try:
    from .tool_risk_data import RISK_TOOLS as _L1_RISK_TOOLS
    TOOL_RISK.update({_k: (_v[0], _v[1])
                      for _k, _v in _L1_RISK_TOOLS.items()})
except Exception:                                        # noqa: BLE001
    pass


# ── [0.28 新增] 四类"必须二次确认"的高危操作 ─────────────────────────
# 与 DANGEROUS_PATTERNS 分开维护的原因：
#   DANGEROUS_PATTERNS 只决定**风险等级**，而等级再高，默认 full 档 +
#   max_risk=critical + default=allow 也会自动放行（见
#   safety/auto_approve.py 第 6 步）。下面这张表额外携带"必须问"的语义，
#   由 classify_ex() 暴露给 auto_approve，并在工具内部由
#   safety/double_confirm.require() 强制两次确认。
# 四类对应需求原文：批量删除 / 修改系统配置 / 内网穿透 / 网络扫描。
FORCE_ASK_PATTERNS = [
    # ① 内网穿透 / 反向隧道：会把本机或内网服务暴露到公网
    (r"\bssh\b[^|;]*\s-R\b", "critical", "反向隧道：把本机端口暴露到远端"),
    (r"\bssh\b[^|;]*\s-D\b", "critical", "动态转发：起 SOCKS 代理"),
    (r"\bfrp[cs]?\b", "dangerous", "frp 内网穿透"),
    (r"\bchisel\b", "dangerous", "chisel 隧道"),
    (r"\bsocat\b", "dangerous", "socat 端口转发"),
    (r"\bngrok\b", "dangerous", "ngrok 公网暴露"),
    (r"\bcloudflared\b", "dangerous", "cloudflared 隧道"),
    (r"\bserveo\b|\blocaltunnel\b", "dangerous", "公网隧道服务"),

    # ② 网络扫描：可能被当成攻击行为，也可能把内网拓扑打出来
    (r"\bnmap\b", "dangerous", "端口/服务扫描"),
    (r"\bmasscan\b", "dangerous", "批量端口扫描"),
    (r"\barp-scan\b|\bnetdiscover\b", "caution", "网段存活扫描"),
    (r"\b(zmap|unicornscan|hping3)\b", "dangerous", "扫描/探测工具"),
    # [2026-11-07 新增] nikto 是 Web 漏洞扫描，双用途：拦死会挡住正常的自查，
    # 所以给 caution 而非 dangerous；放进这一组是为了让它同时带上「要拍板」的语义
    # （level 由 DANGEROUS_PATTERNS 里的同名规则给出）。
    (r"\bnikto\b", "caution", "Web 漏洞扫描"),

    # ③ 批量删除：一次动作抹掉大量文件，且往往不可撤销
    (r"\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*f[a-zA-Z]*\s+(\*|\./\*|\S*/\*)",
     "critical", "通配符递归强制删除"),
    (r"\bdel\s+/[sq]\b", "dangerous", "Windows 批量删除"),
    (r"\brmdir\s+/s\b", "dangerous", "Windows 递归删目录"),
    (r"Remove-Item[^|;]*-Recurse", "dangerous", "PowerShell 递归删除"),
    (r"\bfind\b[^|;]*-delete\b", "dangerous", "find 批量删除"),
    (r"\bgit\s+clean\s+-[a-zA-Z]*[fdx]", "dangerous", "git 批量删未跟踪文件"),

    # ④ 修改系统配置：影响面超出本目录，改坏了机器起不来
    (r"\bnetsh\b", "dangerous", "改 Windows 网络/防火墙配置"),
    (r"\breg\s+(add|delete|import|restore)\b", "dangerous", "改注册表"),
    (r"\bsc\s+(config|delete|stop|start)\b", "dangerous", "改 Windows 服务"),
    (r"\bbcdedit\b", "dangerous", "改启动配置"),
    (r"\biptables\b|\bnft\b", "dangerous", "改防火墙规则"),
    (r"\bsetx\b", "caution", "改系统环境变量"),
]

#: 工具级强制询问名单：这些工具本身就必须用户拍板（不看参数）。
#: 新加的高危工具请登记到这里，并同时在工具实现里调用
#: safety/double_confirm.require()——只登记不够，见模块开头说明。
FORCE_ASK_TOOLS = {
    "plugin_prune",      # 批量搬走插件目录里的历史文件
    "self_rollback",     # 回滚代码（本来就在 TOOL_RISK 里，这里再兜一层）
}


#: 执行面工具：参数里的命令文本参与 DANGEROUS_PATTERNS / FORCE_ASK_PATTERNS 匹配。
#: [2026-11-07] 只收**真的会跑命令**的工具。write_file / apply_patch / data_set
#: 的正文**不送进来**——它们的问题是「写到哪」，不是「内容像什么命令」；
#: 把正文也送去匹配的话，一个内容里存着 `nc -e` 字样的脚本文件会被判 critical，
#: 属于大面积误伤。
_CMD_TOOLS = ("run_shell", "run_shell_bg", "safe_run", "sec_run")


def _cmd_text(tool_name, args):
    """按值取出要参与规则匹配的命令文本；非执行面工具返回空串。

    参数键不统一：run_shell / run_shell_bg 用 command，safe_run 用 cmd，
    sec_run 用 tool + args 两段。统一在这里抽出来，classify 与 classify_ex 共用，
    避免两处各写一套导致规则覆盖不一致（旧代码就只认 command）。
    """
    if tool_name not in _CMD_TOOLS:
        return ""
    a = args or {}
    if tool_name == "sec_run":
        name = str(a.get("tool", "") or "")
        rest = str(a.get("args", "") or "")
        return (name + " " + rest).strip()
    return str(a.get("command") or a.get("cmd") or "")


#: 敏感路径规则：命中即 dangerous。**读、写、传输一视同仁**——私钥被 `cat` 读走、
#: 被 `scp` 传到外部、被 `curl -F file=@` 上传，后果不可逆的程度相同，
#: 所以不按动词语义分级，只看路径。
#: [2026-11-07 新增] 浏览器口令库、`.env`、密钥类配置、数据/配置目录下的 toml。
_SENSITIVE_RULES = [
    (r"/system(/|\s|$)", "涉及 /system"),
    (r"\.xlly_harness[/\\]secrets", "涉及敏感配置文件"),
    (r"(?i)(\.ssh[/\\]|authorized_keys|id_rsa|id_ed25519|id_ecdsa|id_dsa"
     r"|\.aws[/\\]|\.gnupg[/\\]|\.netrc|\.npmrc|\.git-credentials"
     r"|\.bashrc|\.zshrc|\.profile|\.bash_profile"
     r"|/etc/(passwd|shadow|gshadow|sudoers|crontab|security/opasswd)"
     r"|crontab$)", "涉及私钥/凭据/登录脚本等敏感路径"),
    (r"(?i)(\.config[/\\](google-chrome|chromium|microsoft-edge)"
     r"|Google[/\\]Chrome[/\\]User Data"
     r"|Library[/\\]Application Support[/\\]Google[/\\]Chrome"
     r"|[/\\]Login Data\b|logins\.json|key[34]\.db"
     r"|\.mozilla[/\\]firefox)", "涉及浏览器口令库"),
    (r"(?i)(^|[/\\\s'\"=@])\.env(\.[\w.-]+)?\b", "涉及 .env 密钥文件"),
    (r"(?i)(^|[/\\\s'\"=@])[\w.-]*((secret|credential)s?|api[_-]?key)[\w.-]*"
     r"\.(toml|json|ya?ml|ini|conf|properties)\b", "涉及密钥类配置文件"),
    (r"(?i)(^|[/\\\s'\"=@])(data|config|\.xlly_harness)[/\\][\w.-]*\.toml\b",
     "涉及数据/配置目录下的 toml（可能含密钥）"),
]


def _sensitive_texts(tool_name, args):
    """收集参与敏感路径判定的文本：原有路径键 + 执行面工具的命令文本。

    [2026-11-07 修] 第二段复用 `_cmd_text()`，与 DANGEROUS_PATTERNS 走**同一个**
    取文本出口。旧实现只遍历 path/command/target/dest/output/local，
    `safe_run` 的 `cmd`、`sec_run` 的 `tool + args` 都不在其中 ——
    `safe_run("cat ~/.ssh/id_rsa")` 落在兜底 safe。
    """
    texts = []
    for key in ("path", "command", "target", "dest", "output", "local"):
        v = str(args.get(key, "") or "")
        if v:
            texts.append(v)
    cmd = _cmd_text(tool_name, args)
    if cmd and cmd not in texts:
        texts.append(cmd)
    return texts


def _sensitive_level(texts):
    """按 _SENSITIVE_RULES 命中敏感路径。返回 (level, reason)，无命中返回 None。"""
    for v in texts:
        for pat, rsn in _SENSITIVE_RULES:
            try:
                if re.search(pat, v):
                    return "dangerous", rsn
            except re.error:
                continue
    return None


def _explicit_readonly(tool_name):
    """该工具是否在**显式只读名单**（permission.READONLY_TOOLS）里。

    [2026-11-09 修·实跑审计 H9] 这是第二份可审计的"已登记"表：名单是静态、
    可 review 的，和 TOOL_RISK 一样属于"显式登记"，可以作为放行依据。

    **只认名单，不认前缀**：`read_` / `get_` / `list_` 前缀推断本质仍是
    "不认识就当只读"，与本轮要堵的"不认识就当安全"是同一个漏洞的两个入口。
    前缀推断保留在 `permission.is_readonly()` 里做展示/兜底，不再参与定级。
    """
    try:
        from .permission import READONLY_TOOLS
        return str(tool_name or "") in READONLY_TOOLS
    except Exception:                                           # noqa: BLE001
        return False


def is_registered(tool_name):
    """工具是否**显式登记**过（TOOL_RISK 或 READONLY_TOOLS 二选一）。

    这是本轮修复里唯一合法的"不用问"通道：登记表是静态、可 review 的，
    没登记的一律按最高风险处理。权限闸门也直接复用这个判定，保证
    "分类器认为未登记"与"裁决时强制确认"是同一把尺子。
    """
    name = str(tool_name or "")
    return name in TOOL_RISK or _explicit_readonly(name)


def classify(tool_name, args):
    """返回 (level, reason)。

    [2026-11-09 修·实跑审计 H9] **未登记 = 最高风险**（critical）。
    旧实现默认 `level="safe"`，于是任何没进 TOOL_RISK 的工具都免批执行 ——
    审计实测 `git push` / `deploy` / `send_email` 反而要确认、真正没人认识的
    工具却直接放行，判据是倒挂的。现在只认两份显式登记：
    TOOL_RISK（风险等级）与 permission.READONLY_TOOLS（只读名单），
    其余一律 critical，交给权限闸门要求人工确认。
    """
    args = args or {}
    level = "safe"
    reason = ""

    # 1. 工具本身风险
    base = TOOL_RISK.get(tool_name)
    if base:
        level, reason = base
    elif not _explicit_readonly(tool_name):
        level = "critical"
        try:
            from ..i18n import t as _t
            reason = _t("safety.risk.unregistered", tool=str(tool_name or ""))
        except Exception:                                       # noqa: BLE001
            reason = "未登记风险等级的工具：%s（按最高风险处理）" % tool_name

    # 2. 命令内容（只对执行面工具按值扫描，见 _cmd_text）
    cmd = _cmd_text(tool_name, args)
    if cmd:
        for pat, lvl, rsn in DANGEROUS_PATTERNS:
            try:
                if re.search(pat, cmd):
                    if LEVELS[lvl] > LEVELS[level]:
                        level, reason = lvl, rsn
            except re.error:
                continue

    # 3. 覆盖已有文件
    if tool_name in ("write_file", "self_write_file", "edit_file",
                     "self_edit_file"):
        path = args.get("path", "")
        if path:
            p = os.path.expanduser(path)
            if os.path.exists(p):
                if LEVELS["caution"] > LEVELS[level]:
                    level = "caution"
                    reason = reason or f"覆盖已有文件 {path}"

    # 4. 敏感路径
    # [2026-10-13 修·审计发现] 原来只认 /system 与 .xlly_harness/secrets，
    # 于是 `download_file(url, "~/.ssh/authorized_keys")` / 覆盖 crontab /
    # 写 .bashrc 都不算危险。这里补上私钥与落地执行面。
    # [2026-11-07 修] 判定文本改为 `_sensitive_texts()`：原有路径键之外，
    # 再复用 `_cmd_text()` 追加执行面工具的命令文本。否则命令内容看得见、
    # 命令里的路径看不见 —— `safe_run("cat ~/.ssh/id_rsa")` 仍是 safe。
    hit = _sensitive_level(_sensitive_texts(tool_name, args))
    if hit and LEVELS[hit[0]] > LEVELS[level]:
        level, reason = hit

    return level, reason


def classify_ex(tool_name, args):
    """升级版分类：在 (level, reason) 之外多给一个 force_ask 标志。

    为什么不让 classify() 直接多返回一个值：classify() 的调用点分布在全包
    （permission、sandbox、auto_approve 等），改签名会连坐。所以保留
    classify() 原样，新增本函数；内部先复用它，再叠加"必须问"的判定。

    返回 {"level": str, "reason": str, "force_ask": bool}
    """
    args = args or {}
    level, reason = classify(tool_name, args)
    force_ask = False

    # ① 工具级：名单内的工具一律要问
    if tool_name in FORCE_ASK_TOOLS:
        force_ask = True

    # ② 命令级：四类高危模式（与 classify 共用 _cmd_text，只覆盖执行面工具）
    cmd = _cmd_text(tool_name, args)
    if cmd:
        for pat, lvl, rsn in FORCE_ASK_PATTERNS:
            try:
                if not re.search(pat, cmd):
                    continue
            except re.error:
                continue
            force_ask = True
            # 等级只升不降：命中高危模式时至少按表里的等级算
            if LEVELS.get(lvl, 0) > LEVELS.get(level, 0):
                level, reason = lvl, rsn
            elif not reason:
                reason = rsn
            break

    return {"level": level, "reason": reason, "force_ask": force_ask}


def needs_confirm(level, threshold="dangerous"):
    """判断等级是否需要确认。"""
    return LEVELS.get(level, 0) >= LEVELS.get(threshold, 2)


def label(level):
    return LEVEL_LABELS.get(level, level)
