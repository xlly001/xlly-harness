"""工具名 -> 颜色角色的分类表（原 ``cli/ui_spec.py`` 第八节，R136.96 下沉）。

纯数据 + 纯函数，零依赖。``cli/ui_spec.py`` 原样重导出
``tool_role`` / ``_tool_role_table``。
"""
from __future__ import annotations

def tool_role(name):
    """工具名 -> 角色名（与 cli.toolstyle 的分类一致）。"""
    n = str(name or "")
    table = _tool_role_table()
    for keys, role in table:
        for k in keys:
            if n == k or n.startswith(k):
                return role
    return "text.dim"


def _tool_role_table():
    """工具名 -> 角色名 的分类映射表（抽自 ``tool_role``，结构与原来逐字节一致）。

    仅被 ``tool_role`` 调用；移动此表时请保留全部注释与分类顺序。
    """
    return (
        (("run_shell", "safe_run", "job_kill", "verify_change", "run_single_test"), "tool.cmd"),
        (("read_file", "code_symbols", "read_symbol", "find_symbol", "context_pack",
          "read_lines", "search_sessions", "read_docx", "read_xlsx", "pdf_read",
          "image_ocr", "see_image", "audio_transcribe"), "tool.read"),
        (("write_file", "edit_file", "apply_patch", "append_file",
          "self_write_file", "self_edit_file", "create_docx", "create_xlsx",
          "create_pptx", "create_csv", "create_markdown", "data_set",
          "data_convert", "zone_save"), "tool.write"),
        (("web_search", "web_read", "web_fetch", "rss_read",
          "download_file"), "tool.net"),
        (("list_", "browse_dir", "repo_map", "git_snapshot", "which_tools",
          "tool_context", "tool_schema", "ui_dump", "screenshot", "current_app",
          "job_tail", "job_status", "grep", "glob", "code_search",
          "review_change", "git_diff", "git_log", "git_blame", "git_show", "budget_status", "search_text"), "tool.env"),
        (("battery_status", "wifi_info", "storage_info", "device_info",
          "top_processes", "take_photo", "torch", "set_volume",
          "set_brightness", "sms_list", "notification_list", "open_app",
          "key_event", "input_text", "input_tap", "input_swipe",
          "get_location", "termux_", "pick_", "wake_termux_api"),
         "tool.phone"),
        (("remember", "recall", "db_query", "episode_", "add_lesson",
          "reflect_now", "rag_", "skill_", "find_skill", "find_tools", "zone_",
          "auto_learn", "memory_"), "tool.memory"),
        (("emit_plan", "set_config", "get_config", "apply_preset",
          "list_presets", "persona_", "upgrade_", "self_", "schedule_",
          "task_", "queue_task", "clear_queue", "context_",
          "split_context"), "tool.config"),
        (("spawn_subagent", "parallel_subagents", "pipeline_subagents",
          "run_team", "route_tasks", "route_execute"), "tool.agent"),
        (("proactive",), "tool.config"), (("progress_status",), "tool.env"),
        # [2026-10-22 补·编排底座] 团队任务板 + 后台子 Agent 工具
        # （tools/team_tools.py、tools/subagent_runner.py）。不补进分类表
        # tests/tui_app_test 的「没有工具无颜色类别」会红，TUI 里也退化成统一 ◇。
        (("team_task_", "spawn_agent", "agent_send", "agent_wait",
          "agent_list", "agent_result"), "tool.agent"),
        (("styled_output", "render", "data_table", "emit_plan"),
         "tool.render"),
        # [2026-10-21 补·覆盖面] 下面两批是实测"落到 text.dim（无类别）"的 53 个工具，
        # 它们直接导致 TUI 里 105/112 个工具都渲染成同一个 `◇`。按语义归到已有类别，
        # 不新造颜色角色（颜色契约在 CLI-OUTPUT-SPEC，另立角色要同步文档）。
        (("ask_user", "ask_dialog", "win_ask_dialog", "approval_gate",
          "agents_lang"), "tool.agent"),
        (("forget",), "tool.memory"),
        (("balance_check", "http_request", "url_tool", "download_file"),
         "tool.net"),
        (("create_session", "switch_session", "clear_session_overlay",
          "workspace_memory", "purge_", "export_config", "import_config",
          "reset_config", "get_permission", "set_permission",
          "emergency_stop"), "tool.config"),
        (("dir_tree", "du_scan"), "tool.env"),
        # Windows 本机操作（进程/窗口/音量/剪贴板/截图/网络诊断…）：归"设备操作"
        (("win_",), "tool.phone"),
        # 本地数据处理小工具（编解码/哈希/JSON/CSV/正则/时间/UUID…）：归"查看环境"
        (("sec_", "text_", "json_", "csv_", "b64_", "hash_", "jwt_",
          "uuid_", "regex_", "random_", "time_"), "tool.env"),
        # [2026-10-21 补·插件工具] 下面是 tui_loop 触发加载的一批插件工具，
        # 原来没进分类表 → TUI 全退化成 `◇`（"所有工具一个样"的真凶之一）。
        # 按命名族归到已有类别（不新造颜色角色，保持 CLI-OUTPUT-SPEC 契约）：
        # 安卓/ADB/浏览器/屏幕捕获 → 设备操作
        (("adb_", "android_", "priv_adb_", "browser_", "screen_capture",
          "vision_screenshot_analyze"), "tool.phone"),
        # 自动驾驶/对等任务 → 子 Agent
        (("autopilot_", "peer_task"), "tool.agent"),
        # 会话恢复/任务调度 → 配置调度
        (("resume_now", "resume_status", "job_schedule"), "tool.config"),
        # 代码知识图谱 / 定时解析 / 目录快照 → 查看环境
        (("ckg_", "cron_parse", "dir_snapshot"), "tool.env"),
        # [2026-10-21 补·全量覆盖] 实测 209 个注册工具没有类别 → TUI 里
        # 同一个 ◇/灰色（"所有工具长一个样"）。下面按命名族补齐；不新造
        # 颜色角色，只归入已有 10 类，保证每个工具都有图标与颜色。
        # 设备/手机/桌面操作
        (("apk_", "app_", "install_pkg", "launch_app", "lin_", "macos_",
          "linux_ask_dialog", "uia_", "type_text", "send_keys", "input_status",
          "mouse_control", "media_control", "media_scan", "record_",
          "start_recording", "stop_recording", "speech_to_text", "speak",
          "tts_engines", "fingerprint_auth", "camera_info", "call_log",
          "cell_info", "audio_info", "nfc_scan", "ir_", "wifi_", "volume_",
          "set_wallpaper", "lock_screen", "shutdown", "restart", "sleep",
          "wake_lock", "storage_setup", "usb_devices", "serial_", "proc_kill",
          "proc_list", "sys_service", "phone_status", "notify_send",
          "notification_", "notif_", "toast", "vision_", "window_list"),
         "tool.phone"),
        # 网络/远程
        (("net_", "http_fetch", "download_url", "hack_", "smb_", "share_file",
          "open_url", "sys_open_url", "host_ports", "sys_ports"),
         "tool.net"),
        # 读取/查看
        (("pdf_", "data_read", "data_query", "search_files", "saf_read",
          "smb_get", "sys_info", "os_info", "host_caps", "common_knowledge",
          "code_stats", "dir_diff", "preview_diff", "archive_tool",
          "encoding_tool", "clipboard_rw", "watch_dir", "job_list",
          "todo_scan", "saf_list", "table_query", "log_slice"), "tool.env"),
        # 写入/保存
        (("record_save_skill", "saf_write", "smb_put", "fix_shebang",
          "archive_extract_safe", "bulk_replace"), "tool.write"),
        # 配置/调度/会话/工作区
        (("batch_", "create_workspace", "rename_workspace", "delete_workspace",
          "switch_workspace", "workspace_set_cwd", "create_session",
          "rename_session", "delete_session", "switch_session",
          "conversation_", "goal_", "restart_safely", "hot_reload",
          "plugin_", "memory_layers", "get_auto_approve", "set_auto_approve",
          "grant_list", "lock_all_tools", "unlock_all_tools", "recovery_",
          "resume_", "saf_dirs", "sandbox_run", "selfcheck_report",
          "diagnose_system", "suggest_fix", "format_tool_error",
          "explain_error", "classify_", "intent"), "tool.config"),
        # 问人 / 多设备协作
        (("confirm_ask", "pdf_ask", "peer_", "devices_list"), "tool.agent"),
        # 剩余零散工具（补齐 209/209，全部有类别）
        (("pc_", "pcrun_", "priv_", "macro_play", "read_sensor"),
         "tool.phone"),
        (("open_file", "open_path", "office_deps", "sys_procs"),
         "tool.env"),
        (("logout",), "tool.config"),
        (("run_fix",), "tool.write"),
    )
