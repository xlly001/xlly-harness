# -*- coding: utf-8 -*-
"""L1 未登记工具定级表（2026-11-15）。

背景
----
`safety/classifier.py::is_registered()` 只认**显式名单**：工具名要么在
`classifier.TOOL_RISK`，要么在 `permission.READONLY_TOOLS`；都不在就是
「未登记」，`decide()` 会把它一律按 `critical` 强制确认 —— 即使权限档位是
`full`，未登记工具也不会自动放行。实测（2026-11-15，604 个运行时工具）有
**297** 个工具落在这一档，其中大量是纯只读诊断，于是出现「查一下磁盘也要
点确认」的噪声，且 `full` 档下这些工具根本无法无人值守使用。

本表只做一件事：**按工具的真实实现能力补登记**。没有改 `decide()` 的任何
分支，也没有取消「未登记 = critical」这条默认。

定级口径（每条都必须能回答：调用了什么 / 能不能写盘 / 能不能联网）
------------------------------------------------------------------
    safe       只读。不写盘、不触网写、不启动能改状态的子进程、不改系统状态。
    caution    有界副作用。写自己的状态文件、控制本机 UI、读隐私、联网查询。
    dangerous  不可逆或扩大执行面。装/卸软件、改系统配置、扫描、执行命令。
    critical   特权通道 / 远程命令执行。

登记位置
--------
    SAFE_TOOLS  -> 合并进 `permission.READONLY_TOOLS`（任何档位都免确认）
    RISK_TOOLS  -> 合并进 `classifier.TOOL_RISK`（等级 + 原因）

  · `safe` 是唯一会改变**默认 auto 档**行为的等级，所以只有五条全满足才进；
  · `caution` / `dangerous` 在 auto 档下仍需确认，只在 `full` 档减少打扰；
  · 别名（`win_uia_*` / `win_record_start`）与基名**同级**，不得降级。

分批
----
按功能域分五批追加（B1 只读 / B2 本地状态 / B3 网络与安全 / B4 设备与桌面 /
B5 Windows 系统管理 / B6 自身与特权）。每批独立可测：未登记数从 297 起，
逐批下降到 0，落差必须等于该批条目数。
"""

# ── B1 只读 / 诊断（63）──────────────────────────────────────────────
# 判据：只读；不写盘；不触网写；子进程只跑只读子命令；不改系统状态。
B1_SAFE = {
    "pdf_deps": "只检查 PDF 依赖是否存在（shutil.which），不解析文件",
    "vision_deps": "只检查视觉依赖是否安装（shutil.which）",
    "list_apps": "pm list packages 枚举已装包名，只读",
    "ir_frequencies": "返回内置红外频率常量表，无 I/O",
    "saf_dirs": "列 SAF 目录，只读",
    "saf_list": "列 SAF 目录内容，只读",
    "saf_read": "读 SAF 文件内容，只读",
    "termux_info": "读 Termux 环境信息，只读",
    "usb_devices": "lsusb/dumpsys 枚举 USB 设备，只读",
    "hash_text": "纯内存哈希计算",
    "find_symbol": "在代码里按名查声明行（os.walk + 正则），只读",
    "git_blame": "subprocess 跑 git blame（只读子命令）",
    "git_diff": "subprocess 跑 git diff（只读子命令）",
    "git_log": "subprocess 跑 git log/rev-parse（只读子命令）",
    "git_show": "subprocess 跑 git show（只读子命令）",
    "git_snapshot": "subprocess 跑 git status/rev-parse（只读子命令）",
    "sec_conn_audit": "netstat/ss 读连接表，只读",
    "input_status": "检测输入桥接是否可用（which + 状态读），只读",
    "job_list": "读内存活任务 + index.json 历史，只读",
    "lin_detect": "检测 Linux 桌面环境变量，只读",
    "net_cert": "TLS 握手读证书字段，不写盘不改远端",
    "net_dns": "socket.getaddrinfo 解析域名，只读",
    "net_ping": "ping 指定主机读延迟，只读",
    "review_change": "git diff + 读文件做代码复核，只读",
    "sec_tools": "shutil.which 检测安全工具链，只读",
    "sec_cert": "TLS 握手读证书，只读",
    "sec_filehash": "读文件算哈希，只读",
    "sys_info": "platform/shutil.disk_usage/gethostname 读系统信息",
    "sys_ports": "netstat/ss 读监听端口，只读",
    "sys_procs": "tasklist/ps 读进程表，只读",
    "sys_service": "sc query/systemctl status 读服务状态，只读",
    "win_can": "shutil.which 判断能力可用性，只读",
    "win_caps": "shutil.which 列能力清单，只读",
    "win_disk": "Get-Volume/Get-PhysicalDisk 查询磁盘，只读",
    "win_evt": "Get-WinEvent 读事件日志，只读",
    "win_boot": "读启动性能事件，只读",
    "win_clean": "只统计目录占用，明确不删除",
    "win_dev": "where/版本命令检测工具链，只读",
    "win_hash": "读文件算哈希，只读",
    "win_hardware": "CIM 查询硬件信息，只读",
    "win_health": "体检汇总只读查询",
    "win_pos": "读鼠标位置/屏幕分辨率，只读",
    "win_native": "systeminfo/tasklist/sc/netstat/reg query 只读原生查询",
    "win_arp": "arp -a 读邻居表，只读",
    "win_dnsq": "nslookup 查询解析，只读",
    "win_ping": "ping 读延迟，只读",
    "win_route": "route print 读路由表，只读",
    "win_tracert": "tracert 读路径，只读",
    "win_regcheck": "只读注册表体检（reg query）",
    "win_serv": "只读服务排查（sc query / 依赖树）",
    "win_big": "只读搜索大文件",
    "win_dup": "只读搜索重复文件",
    "win_find": "只读按名/内容搜索文件",
    "win_sec": "只读安全审计查询",
    "win_diff": "两目录哈希对比，只读",
    "win_lock": "查文件占用（openfiles/handle），只读",
    "win_bitlocker": "Get-BitLockerVolume 读加密状态，只读",
    "win_driver": "driverquery 读驱动列表，只读",
    "win_hotfix": "Get-HotFix 读补丁列表，只读",
    "win_licence": "读激活状态，只读",
    "win_perf": "读性能计数器，只读",
    "win_smart": "Get-PhysicalDisk 读健康状态，只读",
    "workspace_memory": "读工作区记忆库（POST 仅携带查询参数），只读",
}

# ── B2 本地状态 / 配置 / 任务 / 技能 / 文档写入 ──────────────────────
# 判据：副作用只落在自己的状态文件 / 会话上下文 / 用户指定的文档路径上；
# 不触碰系统配置，不扩大执行面（跑命令的另归 B6）。
B2_LOCAL = {
    # 后台任务（提交执行的那一条在 B6）
    "task_cancel": ("caution", "取消后台任务，改任务状态"),
    "task_notify_test": ("caution", "发送系统通知"),
    # PDF：解析要起 pdftotext/pdfinfo 子进程，可能落临时文件
    "pdf_ask": ("caution", "解析 PDF（pdftotext/pypdf 子进程，可能落临时文件）"),
    "pdf_extract": ("caution", "抽取 PDF 文本（子进程 + 临时文件）"),
    "pdf_info": ("caution", "读 PDF 元信息（pdfinfo 子进程）"),
    "pdf_summary": ("caution", "解析 PDF 并摘要（子进程 + 临时文件）"),
    "budget_status": ("caution", "读预算状态，缺文件时会落默认文件"),
    # 配置
    "apply_preset": ("caution", "应用预设配置"),
    "clear_session_overlay": ("caution", "清会话覆盖配置"),
    "export_config": ("caution", "导出配置写盘"),
    "import_config": ("caution", "导入配置写盘"),
    "reset_config": ("caution", "重置配置"),
    "set_config": ("caution", "写任意配置（仍在 POLICY_TOOLS，任何档位都要确认）"),
    # 上下文
    "context_clean": ("caution", "清理会话上下文"),
    "context_compress": ("caution", "压缩会话上下文"),
    "context_drop": ("caution", "丢弃上下文片段"),
    "context_keep": ("caution", "标记保留上下文"),
    "context_trim": ("caution", "裁剪会话上下文"),
    "split_context": ("caution", "拆分会话上下文"),
    "zone_delete": ("caution", "删除上下文分区文件"),
    "zone_save": ("caution", "保存上下文分区文件"),
    "context_cache": ("caution", "写内容寻址缓存"),
    "context_rotate": ("caution", "轮转会话上下文"),
    "conversation_new": ("caution", "新建会话"),
    "tool_context_trim": ("caution", "裁剪工具上下文/解锁面"),
    # 数据 / 文档 / 文件
    "data_convert": ("caution", "转换数据格式并写文件"),
    "archive_tool": ("caution", "打包/解包写盘"),
    "encoding_tool": ("caution", "转码并写文件"),
    "archive_extract_safe": ("caution", "解包写盘（有路径逃逸防护）"),
    "bulk_replace": ("caution", "默认 dry-run，apply 时批量写盘"),
    "append_file": ("caution", "追加写文件"),
    "create_csv": ("caution", "生成 CSV 写盘"),
    "create_docx": ("caution", "生成 DOCX 写盘"),
    "create_markdown": ("caution", "生成 Markdown 写盘"),
    "create_pptx": ("caution", "生成 PPTX 写盘"),
    "create_xlsx": ("caution", "生成 XLSX 写盘"),
    "ask_dialog": ("caution", "弹交互对话框"),
    "find_tools": ("caution", "命中后解锁工具并可能落盘 unlocked_tools.json"),
    # 经验 / 记忆 / 人格
    "add_lesson": ("caution", "写经验库"),
    "queue_task": ("caution", "任务入队"),
    "reflect_now": ("caution", "写反思记录"),
    "memory_move": ("caution", "移动记忆条"),
    "remember": ("caution", "写记忆库"),
    "persona_create": ("caution", "创建人格配置文件"),
    "persona_switch": ("caution", "切换人格"),
    # 插件
    "plugin_disable": ("caution", "禁用插件"),
    "plugin_enable": ("caution", "启用插件"),
    "plugin_prune": ("dangerous", "清理插件目录文件"),
    "plugin_sign": ("caution", "写插件签名文件"),
    "proactive": ("caution", "写主动建议状态"),
    "rag_index_file": ("caution", "建索引写知识库"),
    # 安全闸门自身：必须任何档位都能调到，否则全开模式下反而调不出刹车
    "approval_gate": ("caution", "登记一次高风险动作授权"),
    "confirm_ask": ("caution", "弹二次确认"),
    "emergency_stop": ("caution", "写紧急停止状态"),
    "grant_list": ("caution", "读授权表，缺文件时会初始化"),
    # 定时 / 技能 / 任务清单
    "schedule_add": ("caution", "新增定时任务"),
    "schedule_remove": ("caution", "删除定时任务"),
    "schedule_toggle": ("caution", "启停定时任务"),
    "skill_run": ("caution", "执行技能脚本"),
    "skill_save": ("caution", "写技能文件"),
    "task_add": ("caution", "新增任务并落盘"),
    "task_clear": ("caution", "清空任务清单"),
    "task_done": ("caution", "标记任务完成"),
    "task_load": ("caution", "载入任务清单"),
    "task_remove": ("caution", "删除任务"),
    "task_save": ("caution", "保存任务清单"),
    "task_update": ("caution", "更新任务"),
    "run_single_test": ("caution", "起子进程跑测试"),
    "verify_change": ("caution", "起子进程跑验证命令"),
    # 会话 / 工作区（删除与清空在 B6）
    "create_session": ("caution", "新建会话"),
    "create_workspace": ("caution", "新建工作区"),
    "rename_session": ("caution", "重命名会话"),
    "rename_workspace": ("caution", "重命名工作区"),
    "switch_session": ("caution", "切换当前会话"),
    "switch_workspace": ("caution", "切换当前工作区"),
    "workspace_set_cwd": ("caution", "改工作区当前目录"),
}

# ── B3 网络 / 安全扫描 / 浏览器 ─────────────────────────────────────
# 判据：会发起出站请求或驱动浏览器；不改本机系统配置。
# 只读的网络查询（ping/dns/cert）已在 B1，这里都是带副作用的。
B3_NET = {
    # 浏览器自动化：导航、点击、填表、执行页面脚本
    "browser_click": ("caution", "浏览器点击，操作页面状态"),
    "browser_extract": ("caution", "提取页面内容（执行页面脚本）"),
    "browser_fill": ("caution", "填写页面表单"),
    "browser_goto": ("caution", "导航到任意 URL（联网）"),
    "browser_screenshot": ("caution", "页面截图写盘"),
    "browser_start": ("caution", "启动浏览器进程（CDP）"),
    "browser_tabs": ("caution", "列出/切换标签页（联网）"),
    "browser_wait": ("caution", "等待页面条件（执行脚本）"),
    "http_request": ("dangerous", "任意 HTTP 方法（含 POST/PUT/DELETE）可改远端状态"),
    # 安全探测：对自己的目标算诊断，对第三方算扫描，一律走确认
    "hack_banner": ("caution", "服务指纹探测（联网）"),
    "hack_dir_enum": ("caution", "目录枚举（联网）"),
    "hack_ip_info": ("caution", "IP 归属/反解（联网查询）"),
    "hack_subdomain": ("caution", "子域枚举（联网）"),
    "hack_web_fp": ("caution", "Web 指纹识别（联网）"),
    "hack_whois": ("caution", "whois 查询（连 43 端口）"),
    "lin_netdiag": ("caution", "网络诊断（探测 + 子进程）"),
    "net_http_probe": ("caution", "探测 URL，可发任意 HTTP 方法（含 POST/DELETE）"),
    "apk_audit": ("caution", "调 aapt/apksigner 子进程做静态审计"),
    "sec_headers": ("caution", "发 HTTP 请求读安全头"),
    "sec_hostscan": ("caution", "主机存活扫描（联网）"),
    "sec_portscan": ("caution", "端口扫描（联网）"),
}

# ── B4 设备 / 桌面自动化 ────────────────────────────────────────────
# 判据：操作本机或已连设备的 UI / 硬件 / 剪贴板，写自己的截图与快照。
# 都不扩大执行面（跑命令的归 B6），但都能代替用户操作，故一律 caution。
B4_DEVICE = {
    # 本机外壳
    "launch_app": ("caution", "启动本机程序（可执行任意已装程序）"),
    "lock_screen": ("caution", "锁定屏幕，改本机 UI 状态"),
    "restart": ("dangerous", "重启系统，中断所有会话"),
    "send_keys": ("caution", "向焦点窗口发送按键"),
    "shutdown": ("dangerous", "关机，中断所有会话"),
    "volume_set": ("caution", "修改系统音量"),
    # 视觉
    "vision_describe": ("caution", "读图并调用视觉模型（可能落临时文件 + 联网）"),
    "vision_ocr": ("caution", "调用 tesseract 子进程识别 + 临时文件"),
    "vision_screenshot_analyze": ("caution", "截屏写临时文件后分析"),
    "vision_click": ("caution", "视觉定位后点击（截屏 + 模拟点击）"),
    "vision_locate": ("caution", "截屏做视觉定位（写临时文件）"),
    "vision_verify": ("caution", "截屏做视觉校验（写临时文件）"),
    "vision_wait_for": ("caution", "轮询截屏等待视觉条件"),
    "audio_transcribe": ("caution", "音频转写（子进程 + 临时文件）"),
    "image_ocr": ("caution", "图片 OCR（子进程 + 临时文件）"),
    # Android
    "notification_list": ("caution", "读取通知内容（隐私）"),
    "open_app": ("caution", "启动 Android 应用"),
    "input_swipe": ("caution", "模拟滑动，操作设备 UI"),
    "input_tap": ("caution", "模拟点击，操作设备 UI"),
    "input_text": ("caution", "模拟键入，操作设备 UI"),
    "key_event": ("caution", "注入按键事件，操作设备 UI"),
    "screenshot": ("caution", "截图并写盘"),
    "android_dialog": ("caution", "弹系统对话框"),
    "ir_transmit": ("caution", "发送红外指令，控制外部设备"),
    "nfc_scan": ("caution", "读 NFC 标签内容"),
    "notification_remove": ("caution", "删除通知"),
    "saf_write": ("caution", "写共享存储文件"),
    "sys_open_url": ("caution", "打开外部 URL/应用"),
    "wifi_detail": ("caution", "读 WiFi 详情（SSID/BSSID 等隐私）"),
    "wifi_scan": ("caution", "扫描周边 WiFi（隐私）"),
    "wifi_toggle": ("caution", "开关无线网卡"),
    "android_intent": ("caution", "发送系统 Intent"),
    "fix_shebang": ("caution", "批量改写脚本首行"),
    "notif_channel": ("caution", "修改通知渠道设置"),
    "storage_setup": ("caution", "配置存储目录"),
    "termux_backup": ("dangerous", "备份/恢复 home+usr，恢复会覆盖现有文件"),
    "termux_reload": ("caution", "重载 Termux 配置"),
    "wake_lock": ("caution", "申请唤醒锁，改电源状态"),
    "android_uia_click": ("caution", "控件级点击设备 UI"),
    "android_uia_dump": ("caution", "导出控件树并写 XML"),
    "android_uia_input": ("caution", "控件级输入设备 UI"),
    "wake_termux_api": ("caution", "唤起 Termux API 服务"),
    "type_text": ("caution", "模拟键入，操作本机 UI"),
    "termux_clipboard_set": ("caution", "写系统剪贴板"),
    "termux_notify": ("caution", "发送通知"),
    "termux_tts": ("caution", "语音朗读"),
    "termux_vibrate": ("caution", "触发振动"),
    # Linux 桌面
    "lin_app": ("caution", "启动 Linux 应用"),
    "lin_clip": ("caution", "读写剪贴板"),
    "lin_dbus": ("caution", "调用 D-Bus 接口"),
    "lin_keyboard": ("caution", "模拟键盘输入"),
    "lin_lock": ("caution", "锁屏"),
    "lin_mouse": ("caution", "模拟鼠标操作"),
    "lin_notify": ("caution", "发送桌面通知"),
    "lin_screen": ("caution", "截图写盘"),
    "lin_volume": ("caution", "修改音量"),
    "lin_window": ("caution", "操作窗口"),
    # 录制 / 回放
    "macro_play": ("dangerous", "重放键鼠宏（可触发任意界面操作）"),
    "record_save_skill": ("caution", "写技能文件"),
    "record_start": ("caution", "开始录制键鼠事件"),
    "win_record_start": ("caution", "别名，等价 record_start（同级）"),
    # Windows 控件层（uia 与 win_uia_* 别名必须同级）
    "uia_click": ("caution", "控件级点击本机 UI"),
    "uia_dump": ("caution", "导出控件树并写 uia_dump.json"),
    "uia_find": ("caution", "按属性查找控件（可跨应用读取界面结构）"),
    "uia_input": ("caution", "控件级输入"),
    "uia_wait": ("caution", "轮询等待控件出现"),
    "win_uia_click": ("caution", "别名，等价 uia_click（同级）"),
    "win_uia_dump": ("caution", "别名，等价 uia_dump（同级）"),
    "win_uia_find": ("caution", "别名，等价 uia_find（同级）"),
    "win_uia_input": ("caution", "别名，等价 uia_input（同级）"),
    "win_uia_wait": ("caution", "别名，等价 uia_wait（同级）"),
    # 文件快照
    "dir_diff": ("caution", "读快照对比，缺目录时会创建"),
    "dir_snapshot": ("caution", "写目录快照文件"),
    # Windows 桌面
    "win_app": ("caution", "启动本机程序"),
    "win_click": ("caution", "模拟鼠标点击"),
    "win_drag": ("caution", "模拟拖拽"),
    "win_key": ("caution", "模拟按键"),
    "win_move": ("caution", "移动鼠标"),
    "win_scroll": ("caution", "滚轮滚动"),
    "win_type": ("caution", "模拟键入"),
    "win_media": ("caution", "控制媒体播放"),
    "win_ocr": ("caution", "OCR 子进程 + 临时文件"),
    "win_print": ("caution", "取消打印任务/设默认打印机"),
    "win_clip": ("caution", "写剪贴板"),
    "win_link": ("caution", "创建快捷方式写盘"),
    "win_shot": ("caution", "截图写盘"),
    "win_toast": ("caution", "弹桌面通知"),
    "win_tts": ("caution", "语音朗读"),
    "win_vol": ("caution", "修改音量"),
    "win_window": ("caution", "操作窗口（可关闭/发键）"),
    "win_display": ("caution", "改主题/显示设置（注册表）"),
    "win_usb": ("caution", "弹出 USB 设备"),
    "win_copy": ("caution", "复制文件写盘"),
}

# ── B5 Windows 系统管理 ─────────────────────────────────────────────
# 判据：改的是**系统级**配置（服务、计划任务、防火墙、代理、ACL、共享），
# 或调远端主机执行。只读的 win_* 体检已在 B1，这里都是会留下系统痕迹的。
B5_WIN = {
    "win_defender": ("caution", "Defender 扫描/更新病毒库（可改防护状态）"),
    "win_pkg": ("dangerous", "winget 安装/卸载/升级软件"),
    "win_remote": ("critical", "WinRM 在远端主机执行任意命令"),
    "win_proxy": ("dangerous", "改系统代理设置（注册表）"),
    "win_soft": ("caution", "列已装软件，但 uninstall 会调卸载程序"),
    "win_wsl": ("dangerous", "在 WSL 内执行命令"),
    "win_acl": ("dangerous", "修改文件 ACL 权限"),
    "win_open": ("caution", "用 shell 打开文件/URL"),
    "win_share_file": ("caution", "通过 Shell COM 复制/共享文件"),
    "win_zip": ("caution", "压缩/解压写盘"),
    "win_fw": ("dangerous", "增删防火墙规则（netsh）"),
    "win_net": ("caution", "网络诊断，含 ipconfig /flushdns 改 DNS 缓存"),
    "win_share": ("dangerous", "修改 Windows 共享设置"),
    "win_wifi": ("caution", "读 WiFi 配置（可含明文密钥）"),
    "win_netadv": ("caution", "高级网络探测（联网请求）"),
    "win_port": ("caution", "端口探测（TcpClient 连接）"),
    "win_httpcheck": ("caution", "发 HTTP 请求探测（Invoke-WebRequest）"),
    "win_power": ("dangerous", "改电源计划/关机/休眠"),
    "win_proc": ("dangerous", "可结束进程"),
    "win_env": ("dangerous", "改用户/系统环境变量"),
    "win_service": ("dangerous", "启停/配置 Windows 服务"),
    "win_task": ("dangerous", "增删/运行计划任务"),
    "win_restore": ("dangerous", "创建系统还原点（改系统状态）"),
}

# ── B6 自身 / 特权 / 执行面 ─────────────────────────────────────────
# 判据：能让模型**执行任意命令**或改自身源码，或做不可逆删除。
# 这一批即使在 full 档也应当留确认；登记只是让它们有确定等级，
# 不再落进「未登记 = critical」这条兜底里（临界两条保持 critical）。
B6_SELF = {
    "app_audit": ("caution", "只读审计已装应用权限"),
    "app_control": ("dangerous", "停用/卸载应用"),
    "priv_adb_pair": ("dangerous", "建立特权 adb 通道"),
    "priv_run": ("critical", "特权通道执行任意命令"),
    "priv_status": ("caution", "查询特权通道状态"),
    "wifi_priv": ("dangerous", "特权层改 WiFi 配置"),
    "job_schedule": ("dangerous", "创建系统级计划任务执行命令"),
    "task_submit": ("dangerous", "提交后台任务执行命令/脚本，扩大执行面"),
    "run_fix": ("dangerous", "执行修复命令（默认只预演）"),
    "restart_safely": ("dangerous", "重启 xlly 服务"),
    "sandbox_run": ("dangerous", "受限执行任意命令"),
    "self_upgrade_mode": ("dangerous", "扫描并改自身代码（仍在 DEV_TOOLS，任何档位都要确认）"),
    "upgrade_fix": ("dangerous", "自动修自身代码（仍在 DEV_TOOLS）"),
    "upgrade_scan": ("caution", "只读扫描可升级项"),
    "self_backup": ("caution", "打包备份写盘"),
    "self_prune_backups": ("caution", "删除旧备份"),
    "selfcheck_report": ("caution", "生成自检报告写盘"),
    "spawn_agent": ("dangerous", "派生子代理，扩大执行面"),
    "delete_session": ("dangerous", "删除会话（不可逆）"),
    "delete_workspace": ("dangerous", "删除工作区（不可逆）"),
    "purge_empty_workspaces": ("dangerous", "批量清理空工作区"),
}


SAFE_TOOLS = dict(B1_SAFE)
RISK_TOOLS = {}
for _batch in (B2_LOCAL, B3_NET, B4_DEVICE, B5_WIN, B6_SELF):
    RISK_TOOLS.update(_batch)
del _batch
