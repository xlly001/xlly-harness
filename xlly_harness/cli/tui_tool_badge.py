# -*- coding: utf-8 -*-
"""工具族徽标：工具 → 族 → (字形, 颜色角色) 的唯一事实源。

[2026-11-10 L09 · 用户投诉「不同工具确实相同颜色、不同工具确实相同图标」]
============================================================================
旧实现的两次分型都不够：

* ``tui_icons`` 按**工具名**给图标（604 条双字符组合），确实全局唯一，但两个
  字符里的第一个只是 10 个 ``tool.*`` 域符号，第二个从 90 多个变体里挑——远看
  仍是「一排 ⊙ 里换尾字」，读文件与跑命令的第一眼观感接近；
* 颜色走 ``ui_spec`` 的 10 个 ``tool.*`` 角色，文件、网络、配置、手机常常落到
  同一个色号，「扫一眼分不出这是读文件还是发网络请求」。

本模块把「**工具族 → 字形 + 颜色角色**」抽成数据表，作为唯一事实源：

* **族按语义划分**，不按工具名前缀硬抄：文件读、文件写、目录遍历、Shell 执行、
  网络请求、包管理、Git 操作、检索/搜索、数据库、进程管理、界面/交互，外加
  主机诊断、安全审计、状态自省、通用工具、配置权限、编排协作、自愈恢复，
  最后才是其它兜底；
* 每个族一个**可打印特殊字符字形**（单码点），另有一张**同键集**的 ASCII
  回退表，终端字体缺字时可整体降级；
* 颜色只写**角色名**（``tui_roles.ROLES`` 的 ``tool.family.*``），一个 RGB 都
  不写——换主题 / 改调色板时徽标颜色自动跟着走。角色选型只求语义不相反，
  **不为凑「族族不同色」去借删除色 / 审批色 / 语言色**：同色只是不区分，
  错色是主动误导；
* 新增工具**只改数据**：先看 ``TOOL_FAMILY``（显式覆盖），再看
  ``FAMILY_PREFIXES``（前缀规则，要求同一工具只有唯一前缀命中，测试守着），
  都没有就归 ``other``。``unmapped_tools()`` 可随时把落兜底的工具名完整列出。

字形选择沿用 ``tui_icons._narrow_ok`` 的口径：单码点、窄宽（不可见 emoji 变体）、
GBK 可编码，Windows 控制台不降级。ASCII 回退表是该族的纯 ASCII 代号，键集与
``FAMILIES`` 严格一致（测试守着）。

【已知宽度不一致 · 2026-11-10 实测】
当前 19 个字形里 **17 个**的 ``unicodedata.east_asian_width`` 是
**Ambiguous**：§ U+00A7、≡ U+2261、┼ U+253C、→ U+2192、← U+2190、⊙ U+2299、
■ U+25A0、◎ U+25CE、◇ U+25C7、∏ U+220F、⊿ U+22BF、⊕ U+2295、◆ U+25C6、
▲ U+25B2、○ U+25CB、□ U+25A1、△ U+25B3；只有 ``%`` U+0025 与 ``?`` U+003F
是 Narrow。本项目 ``widths.dw()`` 按 1 列计（``_WIDE`` 只收 W/F），而 CJK
宽度终端（conhost 936 代码页、部分 mintty/putty 配置）会按 2 列画 Ambiguous
——徽标在行首时整行右移一格。**纯标准库层无法归一**，所以 ``width_of()``
直接返回 ``dw(glyph)``：终端策略一变，宽度跟着变；表里再写一个常量就一定会
漏改。禁止把本模块的宽度表述为「已实测正确」。

【604 与 463 是两个量 · 2026-11-10 实测】
``604 = registry.list_all_names()``（``xlly_harness/tools/registry.py:709``）
返回的 ``TOOL_MAP`` 键集，口径如下：

* **不按平台过滤**：当前 Windows 主机上 ``_platform_ok()`` 通过 504 个，
  其余 100 个是 Linux/macOS/Termux/Android 专用项，仍计入 604；
* **包含名字里带 ``_test`` 的真实工具 2 个**（``run_single_test``、
  ``task_notify_test``），它们是可执行工具，不是测试夹具；
* 包含 helper 动态注册的 11 个（口径见 ``xlly-harness/docs/ai/FACTS.md``
  第 8 行：「工具装饰器 593；唯一工具名 604（含 helper 动态注册 11）」）；
* **不含** ``TOOL_ALIASES`` 的别名（别名不参与计数，见 registry.py:13-23；
  当前只有 1 条 ``agents_lang``）。

``463`` 与工具数无关，是 ``docs/ai/FACTS.md`` **第 9 行**的**回归套件数**：
「回归套件：QUICK 456 + FULL 7 = 463」（本轮实跑
``tests/run_quick.py`` 的 ``QUICK``/``FULL`` 清单核对，rc=0）。它统计的是
``run_quick.py`` 里登记的脚本条目，不是注册表里的工具；462 是同一条目在
更早快照下的读数（例如 ``.xlly-wt-c5base/docs/ai/FACTS.md`` 的旧副本写的是
391+5=396），属于过期快照。

**门禁口径**：本模块的覆盖率与 ``other`` 棘轮一律用 **604**（注册表条目数）；
**463/462 只能作为回归套件规模引用，绝不能拿来当工具分母**。两个数并列写清，
就是为了避免下一次再把「套件数」误读成「工具数」。

本模块**没有面向用户的文案**：输出只有字形与 SGR 颜色，不新增国际化 key。
"""

from __future__ import annotations

from .ui_spec import dw

#: 兜底族名。未知工具一律归这里，并由 ``unmapped_tools()`` 显式列出。
FALLBACK = "other"

#: 工具族 → 字形 + 颜色角色（``tui_roles.ROLES`` 的键）。
#: 顺序即「族对照表」的展示顺序；新增族只在这里加一行。
#: 不登记宽度：宽度由 ``width_of()`` 现算 ``dw(glyph)``，避免与终端策略脱节。
FAMILIES = {
    "file_read": {
        "glyph": "\u2192",       # → 读入
        "role": "tool.family.read",
    },
    "file_write": {
        "glyph": "\u2190",       # ← 写出
        "role": "tool.family.write",
    },
    "dir_scan": {
        "glyph": "\u253c",       # ┼ 目录树
        "role": "tool.family.dir",
    },
    "shell": {
        "glyph": "%",            # % 命令（Narrow；避开正文 "$ " 的提示前缀）
        "role": "tool.family.shell",
    },
    "network": {
        "glyph": "\u25ce",       # ◎ 网络
        "role": "tool.family.net",
    },
    "package": {
        "glyph": "\u220f",       # ∏ 包/依赖
        "role": "tool.family.pkg",
    },
    "git": {
        "glyph": "\u2299",       # ⊙ 提交节点
        "role": "tool.family.git",
    },
    "search": {
        "glyph": "\u2295",       # ⊕ 放大镜
        "role": "tool.family.search",
    },
    "database": {
        "glyph": "\u2261",       # ≡ 数据层
        "role": "tool.family.db",
    },
    "process": {
        "glyph": "\u22bf",       # ⊿ 运行中的进程
        "role": "tool.family.proc",
    },
    "ui": {
        "glyph": "\u25a1",       # □ 界面/设备
        "role": "tool.family.ui",
    },
    "host": {
        "glyph": "\u25a0",       # ■ 主机
        "role": "tool.family.host",
    },
    "security": {
        "glyph": "\u25c6",       # ◆ 安全审计
        "role": "tool.family.security",
    },
    "state": {
        "glyph": "\u25cb",       # ○ 状态/进度
        "role": "tool.family.state",
    },
    "util": {
        "glyph": "\u25b3",       # △ 通用小工具
        "role": "tool.family.util",
    },
    "config": {
        "glyph": "\u00a7",       # § 配置/权限
        "role": "tool.family.config",
    },
    "orchestration": {
        "glyph": "\u25c7",       # ◇ 编排/协作
        "role": "tool.family.orchestration",
    },
    "selfheal": {
        "glyph": "\u25b2",       # ▲ 备份/自愈
        "role": "tool.family.selfheal",
    },
    "other": {
        "glyph": "?",            # ? 未分类
        "role": "tool.family.other",
    },
}

#: ASCII 回退表：终端字体缺字形 / 编码受限时整族降级。
#: 键集必须与 ``FAMILIES`` 完全一致（测试守着），值必须是单字符 ASCII。
ASCII_FALLBACK = {
    "file_read": "r",
    "file_write": "w",
    "dir_scan": "d",
    "shell": "%",
    "network": "n",
    "package": "p",
    "git": "g",
    "search": "s",
    "database": "b",
    "process": "x",
    "ui": "u",
    "host": "h",
    "security": "k",
    "state": "t",
    "util": "z",
    "config": "c",
    "orchestration": "o",
    "selfheal": "e",
    "other": "?",
}

#: 显式覆盖：工具名 → 族。优先级最高；语义有歧义的工具必须在这里点名。
TOOL_FAMILY = {
    # ── 文件读 ──────────────────────────────────────────
    "image_ocr": "file_read", "see_image": "file_read",
    "audio_transcribe": "file_read", "saf_read": "file_read",
    "data_read": "file_read", "log_slice": "file_read",
    "csv_tool": "file_read", "json_tool": "file_read",
    "text_diff": "file_read", "text_probe": "file_read",
    "text_stats": "file_read", "encoding_tool": "file_read",
    "b64_codec": "file_read", "jwt_decode": "file_read",
    "hash_text": "file_read", "preview_diff": "file_read",
    "archive_tool": "file_read", "code_stats": "file_read",
    "open_file": "file_read", "win_diff": "file_read",
    "win_hash": "file_read",
    # ── 文件写 ──────────────────────────────────────────
    "write_file": "file_write", "append_file": "file_write",
    "edit_file": "file_write", "apply_patch": "file_write",
    "bulk_replace": "file_write", "data_convert": "file_write",
    "data_set": "file_write", "fix_shebang": "file_write",
    "run_fix": "file_write", "saf_write": "file_write",
    "self_edit_file": "file_write", "self_write_file": "file_write",
    "zone_save": "file_write", "archive_extract_safe": "file_write",
    "win_move": "file_write",
    # ── 目录遍历 ────────────────────────────────────────
    "browse_dir": "dir_scan", "du_scan": "dir_scan",
    "list_dir": "dir_scan", "watch_dir": "dir_scan",
    "pick_file": "dir_scan", "pick_media": "dir_scan",
    "open_path": "dir_scan", "saf_dirs": "dir_scan",
    "saf_list": "dir_scan", "list_images": "dir_scan",
    "win_big": "dir_scan", "win_dup": "dir_scan",
    # ── Shell 执行 ──────────────────────────────────────
    "run_shell": "shell", "run_shell_bg": "shell",
    "safe_run": "shell", "sec_run": "shell",
    "sandbox_run": "shell", "run_single_test": "shell",
    "verify_change": "shell", "adb_shell": "shell",
    "priv_run": "shell",
    # ── 网络请求（含跨设备通信）──────────────────────────
    "agents_lang": "network", "devices_list": "network",
    "balance_check": "network", "host_ports": "network",
    "sys_ports": "network", "sys_open_url": "network",
    "open_url": "network", "url_tool": "network",
    "rss_read": "network", "share_file": "network",
    "hack_ip_info": "network", "hack_whois": "network",
    "hack_subdomain": "network", "hack_web_fp": "network",
    "hack_banner": "network", "lin_netdiag": "network",
    "wake_termux_api": "network",
    # Windows 主机上的网络诊断/共享：语义与通用网络族一致。
    "win_net": "network", "win_netadv": "network",
    "win_ping": "network", "win_tracert": "network",
    "win_port": "network", "win_dnsq": "network",
    "win_httpcheck": "network", "win_route": "network",
    "win_remote": "network", "win_share": "network",
    "win_share_file": "network", "win_link": "network",
    "win_wifi": "network", "win_proxy": "network",
    "win_fw": "network", "win_arp": "network",
    # ── 包管理 ──────────────────────────────────────────
    "pdf_deps": "package", "vision_deps": "package",
    "office_deps": "package", "install_pkg": "package",
    "list_installed": "package", "win_pkg": "package",
    "list_skills": "package", "win_hotfix": "package",
    "win_soft": "package", "win_zip": "package",
    "self_upgrade_mode": "package",
    # ── Git 操作 ────────────────────────────────────────
    "review_change": "git", "self_git_pull": "git",
    # ── 检索/搜索 ───────────────────────────────────────
    "find_symbol": "search", "find_tools": "search",
    "find_skill": "search", "repo_map": "search",
    "code_symbols": "search", "todo_scan": "search",
    "hack_dir_enum": "search", "web_search": "search",
    "rag_search": "search", "ckg_query": "search",
    "win_find": "search",
    # ── 数据库（记忆 / 检索库 / 会话存储）────────────────
    "db_query": "database", "data_query": "database",
    "table_query": "database", "remember": "database",
    "recall": "database", "recall_semantic": "database",
    "forget": "database", "add_lesson": "database",
    "list_lessons": "database", "auto_learn_now": "database",
    "auto_learn_stats": "database", "reflect_now": "database",
    "common_knowledge": "database",
    "create_session": "database", "delete_session": "database",
    "rename_session": "database", "switch_session": "database",
    "list_sessions": "database",
    "create_workspace": "database", "delete_workspace": "database",
    "rename_workspace": "database", "switch_workspace": "database",
    "list_workspaces": "database", "workspace_memory": "database",
    "workspace_set_cwd": "database",
    "purge_empty_workspaces": "database",
    "conversation_new": "database", "conversation_status": "database",
    "clear_session_overlay": "database",
    # ── 进程管理（进程 / 后台任务 / 定时）────────────────
    "top_processes": "process", "sys_procs": "process",
    "sys_service": "process", "win_proc": "process",
    "win_service": "process", "win_serv": "process",
    "restart": "process", "restart_safely": "process",
    "shutdown": "process", "sleep": "process",
    "emergency_stop": "process", "list_queue": "process",
    "queue_task": "process", "clear_queue": "process",
    "cron_parse": "process", "win_task": "process",
    "win_power": "process",
    # ── 界面/交互（弹窗 / 输入 / 屏幕 / 设备 / 渲染输出）──
    "adb_connect_wifi": "ui", "adb_devices_detail": "ui",
    "adb_pull": "ui", "adb_push": "ui",
    "android_ask_dialog": "ui", "android_dialog": "ui",
    "android_intent": "ui", "app_control": "ui",
    "approval_gate": "ui", "audio_info": "ui",
    "battery_status": "ui", "call_log": "ui",
    "camera_info": "ui", "cell_info": "ui",
    "clipboard_rw": "ui", "confirm_ask": "ui",
    "current_app": "ui", "device_info": "ui",
    "fingerprint_auth": "ui", "get_location": "ui",
    "ir_frequencies": "ui", "ir_transmit": "ui",
    "key_event": "ui", "launch_app": "ui",
    "list_apps": "ui", "list_contacts": "ui",
    "list_sensors": "ui", "lock_screen": "ui",
    "macro_play": "ui", "media_control": "ui",
    "media_scan": "ui", "mouse_control": "ui",
    "nfc_scan": "ui", "notif_channel": "ui",
    "notify_send": "ui", "open_app": "ui",
    "phone_status": "ui", "priv_adb_pair": "ui",
    "priv_status": "ui", "read_sensor": "ui",
    "record_start": "ui", "record_stop": "ui",
    "screen_capture": "ui", "screenshot": "ui",
    "send_keys": "ui", "serial_hint": "ui",
    "serial_list": "ui", "set_brightness": "ui",
    "set_volume": "ui", "set_wallpaper": "ui",
    "sms_list": "ui", "speak": "ui",
    "speech_to_text": "ui", "start_recording": "ui",
    "stop_recording": "ui", "storage_info": "ui",
    "storage_setup": "ui", "take_photo": "ui",
    "take_photo_and_see": "ui", "toast": "ui",
    "torch": "ui", "tts_engines": "ui",
    "type_text": "ui", "ui_dump": "ui",
    "usb_devices": "ui", "wake_lock": "ui",
    "wifi_detail": "ui", "wifi_info": "ui",
    "wifi_priv": "ui", "wifi_scan": "ui",
    "wifi_toggle": "ui", "window_list": "ui",
    "win_ask_dialog": "ui", "linux_ask_dialog": "ui",
    "macos_ask_dialog": "ui",
    "win_click": "ui", "win_drag": "ui",
    "win_scroll": "ui", "win_type": "ui",
    "win_key": "ui", "win_pos": "ui",
    "win_window": "ui", "win_vol": "ui",
    "win_display": "ui", "win_media": "ui",
    "win_clip": "ui", "win_copy": "ui",
    "win_record_start": "ui", "win_record_stop": "ui",
    "win_lock": "ui", "win_open": "ui",
    "win_shot": "ui", "win_toast": "ui",
    "win_tts": "ui", "win_ocr": "ui",
    "win_app": "ui",
    # 渲染输出的三件套是「往界面上放东西」，归界面族而不是兜底。
    "render": "ui", "styled_output": "ui",
    "data_table": "ui", "emit_plan": "ui",
    # ── 主机/系统诊断 ───────────────────────────────────
    "sys_info": "host", "os_info": "host",
    "host_caps": "host", "self_check": "host",
    "self_diagnose": "host", "diagnose_system": "host",
    "selfcheck_report": "host", "win_health": "host",
    "win_boot": "host", "win_can": "host",
    "win_caps": "host", "win_dev": "host",
    "win_disk": "host", "win_driver": "host",
    "win_evt": "host", "win_hardware": "host",
    "win_licence": "host", "win_native": "host",
    "win_perf": "host", "win_print": "host",
    "win_restore": "host", "win_smart": "host",
    "win_usb": "host", "win_wsl": "host",
    "win_clean": "host",
    # ── 安全审计 ────────────────────────────────────────
    "hack_codec": "security", "hack_hash_id": "security",
    "hack_jwt": "security", "apk_audit": "security",
    "app_audit": "security", "win_sec": "security",
    "win_defender": "security", "win_bitlocker": "security",
    "win_acl": "security", "win_regcheck": "security",
    # ── 状态/自省 ───────────────────────────────────────
    "budget_status": "state", "progress_status": "state",
    "goal_done": "state", "self_progress": "state",
    "resume_status": "state", "resume_cancel": "state",
    "resume_now": "state", "self_doubt": "state",
    "self_doubt_status": "state", "proactive": "state",
    "tool_context_categories": "state", "tool_context_stats": "state",
    "tool_context_top": "state", "tool_context_trim": "state",
    "win_startup": "process",
    # ── 通用小工具 ──────────────────────────────────────
    "time_conv": "util", "uuid_gen": "util",
    "random_gen": "util", "regex_tool": "util",
    "format_tool_error": "util", "which_tools": "util",
    "tool_schema": "util", "intent": "util",
    "classify_intent": "util", "classify_text": "util",
    "explain_error": "util", "suggest_fix": "util",
    "win_path": "util", "win_which": "util",
    # ── 配置/权限 ───────────────────────────────────────
    "apply_preset": "config", "export_config": "config",
    "import_config": "config", "reset_config": "config",
    "get_config": "config", "set_config": "config",
    "list_config_items": "config", "list_presets": "config",
    "get_permission": "config", "set_permission": "config",
    "get_auto_approve": "config", "set_auto_approve": "config",
    "grant_list": "config", "lock_all_tools": "config",
    "unlock_all_tools": "config", "list_unlocked": "config",
    "hot_reload": "config", "hot_reload_status": "config",
    "logout": "config", "win_reg": "config",
    "win_env": "config",
    # ── 编排/协作 ───────────────────────────────────────
    "autopilot_plan": "orchestration", "autopilot_resume": "orchestration",
    "autopilot_run": "orchestration", "autopilot_status": "orchestration",
    "batch_list": "orchestration", "batch_run": "orchestration",
    "parallel_subagents": "orchestration",
    "pipeline_subagents": "orchestration",
    "run_team": "orchestration", "spawn_agent": "orchestration",
    "spawn_subagent": "orchestration",
    "route_execute": "orchestration", "route_tasks": "orchestration",
    "team_task_claim": "orchestration",
    "team_task_complete": "orchestration",
    "team_task_create": "orchestration",
    "team_task_get": "orchestration",
    "team_task_list": "orchestration",
    "team_task_update": "orchestration",
    "split_context": "orchestration",
    "record_save_skill": "orchestration",
    "list_teams": "orchestration",
    "persona_create": "orchestration", "persona_delete": "orchestration",
    "persona_list": "orchestration", "persona_switch": "orchestration",
    # ── 备份/自愈 ───────────────────────────────────────
    "self_backup": "selfheal", "self_backup_usage": "selfheal",
    "self_list_backups": "selfheal", "self_prune_backups": "selfheal",
    "self_rollback": "selfheal", "recovery_howto": "selfheal",
    "recovery_save": "selfheal", "recovery_scan": "selfheal",
    "recovery_targets": "selfheal",
}

#: 前缀规则：顺序匹配、先到先得。放在 ``TOOL_FAMILY`` 之后生效，
#: 因此上面点名过的工具不会被这里抢走（例如 ``read_sensor`` → ui）。
#: **新增前缀前先跑 ``tests/tui_tool_badge_test.py`` 的遮蔽检查**：同一工具
#: 只允许唯一前缀命中；两条前缀都能匹配时，靠"先后顺序"决胜负是隐性规则，
#: 不写测试就会静默漂移。新增一族同类工具只在这里加一条，不写 if-else。
FAMILY_PREFIXES = (
    # 界面/交互
    ("win_uia_", "ui"),
    ("android_uia_", "ui"),
    ("browser_", "ui"),
    ("vision_", "ui"),
    ("notification_", "ui"),
    ("termux_", "ui"),
    ("lin_", "ui"),
    ("uia_", "ui"),
    ("input_", "ui"),
    ("volume_", "ui"),
    ("ask_", "ui"),
    # 数据库
    ("memory_", "database"),
    ("episode_", "database"),
    ("rag_", "database"),
    ("ckg_", "database"),
    ("zone_", "database"),
    # 版本控制 / 进程
    ("git_", "git"),
    ("job_", "process"),
    ("proc_", "process"),
    ("task_", "process"),
    ("schedule_", "process"),
    # 检索/搜索
    ("search_", "search"),
    ("find_", "search"),
    # 安全审计 / 状态 / 编排 / 自愈
    ("sec_", "security"),
    ("context_", "state"),
    ("autopilot_", "orchestration"),
    ("batch_", "orchestration"),
    ("team_", "orchestration"),
    ("persona_", "orchestration"),
    ("recovery_", "selfheal"),
    # 网络
    ("peer_", "network"),
    ("agent_", "network"),
    ("http_", "network"),
    ("download_", "network"),
    ("net_", "network"),
    ("smb_", "network"),
    ("pc_", "network"),
    ("pcrun_", "network"),
    ("web_", "network"),
    # 文件
    ("read_", "file_read"),
    ("pdf_", "file_read"),
    ("create_", "file_write"),
    ("dir_", "dir_scan"),
    # 包管理
    ("plugin_", "package"),
    ("skill_", "package"),
    ("upgrade_", "package"),
)


def family_of(name):
    """工具名 → 族名。未知工具一律落到 ``other``，不静默冒充语义族。"""
    key = str(name or "")
    hit = TOOL_FAMILY.get(key)
    if hit:
        return hit
    for prefix, family in FAMILY_PREFIXES:
        if key.startswith(prefix):
            return family
    return FALLBACK


def glyph_of(name):
    """工具名 → 族字形（单码点）。"""
    return FAMILIES[family_of(name)]["glyph"]


def width_of(name):
    """工具名 → 族字形宽度：现算 ``dw(glyph)``，绝不返回表里的字面量。

    表里存常量时，``dw()`` 的宽度策略一变（例如把 Ambiguous 改按 2 列），
    常量不会跟着变，两处数字就悄悄分叉；现算则天然同步。
    """
    return dw(FAMILIES[family_of(name)]["glyph"])


def role_of(name):
    """工具名 → 颜色角色名（交给 ``tui_roles`` 解析，本模块不存 RGB）。"""
    return FAMILIES[family_of(name)]["role"]


def ascii_glyph(family):
    """族名 → ASCII 回退字形；未知族名按兜底族处理。"""
    return ASCII_FALLBACK.get(str(family or ""), ASCII_FALLBACK[FALLBACK])


def unmapped_tools(names):
    """筛出落进兜底族的工具名（去重、排序），用于评审时逐条核对。"""
    seen = set()
    for n in names:
        if family_of(n) == FALLBACK:
            seen.add(str(n))
    return sorted(seen)


def render(name, color=True, ascii_fallback=False):
    """渲染徽标：返回可直接塞进帧的字符串。

    ``color=False`` 或当前色档为 none 时只回字形（无裸转义）；
    ``ascii_fallback=True`` 时用 ASCII 回退表，供缺字终端整体降级。
    """
    family = family_of(name)
    glyph = ascii_glyph(family) if ascii_fallback else FAMILIES[family]["glyph"]
    if not color:
        return glyph
    from . import tui_roles as R
    return R.paint(glyph, role=FAMILIES[family]["role"])
