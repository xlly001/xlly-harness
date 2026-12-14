# 工具清单（自动生成）

> 唯一工具名 604；口径：`@tool(...)` 装饰器 593 + helper 动态注册 11，与运行时 `TOOL_MAP` 实测一致（详见 `docs/ai/TOOLS.md`）。

## `xlly_harness/capabilities/host/tools.py`
- `browser_ctl`
- `clipboard_rw`
- `host_caps`
- `host_ports`
- `install_pkg`
- `launch_app`
- `list_installed`
- `lock_screen`
- `logout`
- `mouse_control`
- `notify_send`
- `open_path`
- `open_url`
- `os_info`
- `proc_kill`
- `proc_list`
- `restart`
- `screen_capture`
- `send_keys`
- `shutdown`
- `sleep`
- `speak`
- `volume_get`
- `volume_mute`
- `volume_set`
- `window_list`

## `xlly_harness/capabilities/pdf/tools.py`
- `pdf_ask`
- `pdf_deps`
- `pdf_extract`
- `pdf_info`
- `pdf_summary`

## `xlly_harness/capabilities/tasks/tools.py`
- `task_cancel`
- `task_notify_test`
- `task_queue_list`
- `task_status`
- `task_submit`

## `xlly_harness/capabilities/vision/tools.py`
- `vision_deps`
- `vision_describe`
- `vision_info`
- `vision_ocr`
- `vision_screenshot_analyze`

## `xlly_harness/tools/agents_lang_tools.py`
- `agents_lang`
- `peer_ask`
- `peer_broadcast`
- `peer_caps`
- `peer_list`
- `peer_notify`
- `peer_route`
- `peer_task`

## `xlly_harness/tools/android.py`
- `battery_status`
- `device_info`
- `get_location`
- `set_brightness`
- `set_volume`
- `sms_list`
- `storage_info`
- `take_photo`
- `top_processes`
- `torch`
- `wifi_info`

## `xlly_harness/tools/android_apps.py`
- `current_app`
- `list_apps`
- `notification_list`
- `open_app`

## `xlly_harness/tools/android_extra.py`
- `audio_info`
- `call_log`
- `camera_info`
- `cell_info`
- `download_url`
- `fingerprint_auth`
- `list_contacts`
- `list_sensors`
- `media_control`
- `media_scan`
- `notification_dismiss`
- `notification_history`
- `open_file`
- `phone_status`
- `read_sensor`
- `set_wallpaper`
- `share_file`
- `speech_to_text`
- `start_recording`
- `stop_recording`
- `toast`
- `tts_engines`

## `xlly_harness/tools/android_input.py`
- `input_swipe`
- `input_tap`
- `input_text`
- `key_event`
- `screenshot`
- `ui_dump`

## `xlly_harness/tools/android_more.py`
- `android_dialog`
- `ir_frequencies`
- `ir_transmit`
- `job_schedule`
- `nfc_scan`
- `notification_remove`
- `saf_dirs`
- `saf_list`
- `saf_read`
- `saf_write`
- `sys_open_url`
- `termux_info`
- `usb_devices`
- `wifi_detail`
- `wifi_scan`
- `wifi_toggle`

## `xlly_harness/tools/android_priv.py`
- `app_audit`
- `app_control`
- `priv_adb_pair`
- `priv_run`
- `priv_status`
- `wifi_priv`

## `xlly_harness/tools/android_sys.py`
- `android_intent`
- `fix_shebang`
- `notif_channel`
- `storage_setup`
- `termux_backup`
- `termux_reload`
- `wake_lock`

## `xlly_harness/tools/android_uia.py`
- `android_uia_click`
- `android_uia_connect`
- `android_uia_dump`
- `android_uia_find`
- `android_uia_input`
- `android_uia_wait`

## `xlly_harness/tools/api_wake.py`
- `wake_termux_api`

## `xlly_harness/tools/apply_patch.py`
- `apply_patch`

## `xlly_harness/tools/ask_tools.py`
- `ask_user`

## `xlly_harness/tools/auto_approve_tools.py`
- `get_auto_approve`
- `set_auto_approve`

## `xlly_harness/tools/autopilot_tools.py`
- `autopilot_plan`
- `autopilot_resume`
- `autopilot_run`
- `autopilot_status`
- `goal_done`

## `xlly_harness/tools/balance_tools.py`
- `balance_check`

## `xlly_harness/tools/batch_tools.py`
- `batch_list`
- `batch_run`

## `xlly_harness/tools/browser_cdp.py`
- `browser_click`
- `browser_extract`
- `browser_fill`
- `browser_goto`
- `browser_screenshot`
- `browser_start`
- `browser_tabs`
- `browser_wait`

## `xlly_harness/tools/budget_tool.py`
- `budget_status`

## `xlly_harness/tools/ckg_tools.py`
- `ckg_build`
- `ckg_clear`
- `ckg_query`

## `xlly_harness/tools/classify_tools.py`
- `classify_intent`
- `classify_text`

## `xlly_harness/tools/code_symbols.py`
- `code_symbols`

## `xlly_harness/tools/config_tools.py`
- `apply_preset`
- `clear_session_overlay`
- `export_config`
- `get_config`
- `import_config`
- `list_config_items`
- `list_presets`
- `reset_config`
- `set_config`

## `xlly_harness/tools/context_pack.py`
- `context_pack`

## `xlly_harness/tools/context_tools.py`
- `context_clean`
- `context_compress`
- `context_drop`
- `context_keep`
- `context_layers`
- `context_list`
- `context_status`
- `context_trim`

## `xlly_harness/tools/context_zone.py`
- `split_context`
- `zone_delete`
- `zone_list`
- `zone_load`
- `zone_save`

## `xlly_harness/tools/ctxcache_tools.py`
- `context_cache`

## `xlly_harness/tools/data_tools.py`
- `data_convert`
- `data_query`
- `data_read`
- `data_set`

## `xlly_harness/tools/dataviz.py`
- `data_table`

## `xlly_harness/tools/datax.py`
- `b64_codec`
- `csv_tool`
- `hash_text`
- `json_tool`
- `jwt_decode`
- `random_gen`
- `regex_tool`
- `text_diff`
- `text_stats`
- `time_conv`
- `url_tool`
- `uuid_gen`

## `xlly_harness/tools/device_link.py`
- `adb_connect_wifi`
- `adb_devices_detail`
- `adb_pull`
- `adb_push`
- `adb_shell`
- `devices_list`
- `serial_hint`
- `serial_list`

## `xlly_harness/tools/devkit.py`
- `archive_tool`
- `code_stats`
- `cron_parse`
- `dir_tree`
- `du_scan`
- `encoding_tool`
- `http_request`
- `todo_scan`

## `xlly_harness/tools/diagnostics.py`
- `self_diagnose`
- `which_tools`

## `xlly_harness/tools/dialogs.py`
- `android_ask_dialog`
- `ask_dialog`
- `linux_ask_dialog`
- `macos_ask_dialog`
- `win_ask_dialog`

## `xlly_harness/tools/discovery.py`
- `find_tools`
- `list_unlocked`
- `lock_all_tools`
- `unlock_all_tools`

## `xlly_harness/tools/error_tools.py`
- `explain_error`
- `format_tool_error`
- `safe_run`

## `xlly_harness/tools/extra_archive.py`
- `archive_extract_safe`

## `xlly_harness/tools/extra_dataset.py`
- `table_query`

## `xlly_harness/tools/extra_log.py`
- `log_slice`

## `xlly_harness/tools/extra_replace.py`
- `bulk_replace`

## `xlly_harness/tools/extra_text.py`
- `text_probe`

## `xlly_harness/tools/file_diff.py`
- `preview_diff`

## `xlly_harness/tools/files.py`
- `append_file`
- `edit_file`
- `list_dir`
- `read_file`
- `search_files`
- `write_file`

## `xlly_harness/tools/find_symbol.py`
- `find_symbol`

## `xlly_harness/tools/git_blame.py`
- `git_blame`

## `xlly_harness/tools/git_diff.py`
- `git_diff`

## `xlly_harness/tools/git_log.py`
- `git_log`

## `xlly_harness/tools/git_show.py`
- `git_show`

## `xlly_harness/tools/git_snapshot.py`
- `git_snapshot`

## `xlly_harness/tools/growth_tools.py`
- `add_lesson`
- `auto_learn_now`
- `auto_learn_stats`
- `clear_queue`
- `find_skill`
- `list_lessons`
- `list_queue`
- `list_skills`
- `queue_task`
- `reflect_now`

## `xlly_harness/tools/hackkit.py`
- `hack_banner`
- `hack_codec`
- `hack_dir_enum`
- `hack_hash_id`
- `hack_ip_info`
- `hack_jwt`
- `hack_subdomain`
- `hack_web_fp`
- `hack_whois`

## `xlly_harness/tools/hotload_tools.py`
- `hot_reload`
- `hot_reload_status`

## `xlly_harness/tools/infosec.py`
- `sec_conn_audit`
- `sec_hmac`
- `sec_kdf`
- `sec_mask`
- `sec_obfuscation`
- `sec_perm_audit`
- `sec_timeline`
- `sec_webshell_scan`

## `xlly_harness/tools/input_bridge.py`
- `input_status`
- `type_text`

## `xlly_harness/tools/intent.py`
- `intent`

## `xlly_harness/tools/isolation_tools.py`
- `context_rotate`
- `conversation_new`
- `conversation_status`

## `xlly_harness/tools/jobs_tools.py`
- `job_kill`
- `job_list`
- `job_status`
- `job_tail`
- `run_shell_bg`

## `xlly_harness/tools/knowledge_tools.py`
- `common_knowledge`

## `xlly_harness/tools/linux/desktop.py`
- `lin_app`
- `lin_clip`
- `lin_dbus`
- `lin_detect`
- `lin_keyboard`
- `lin_lock`
- `lin_mouse`
- `lin_notify`
- `lin_screen`
- `lin_volume`
- `lin_window`

## `xlly_harness/tools/linux/netdiag.py`
- `lin_netdiag`

## `xlly_harness/tools/media.py`
- `audio_transcribe`
- `image_ocr`
- `pdf_read`

## `xlly_harness/tools/media_picker.py`
- `list_images`
- `pick_file`
- `pick_media`

## `xlly_harness/tools/memory_tools.py`
- `db_query`
- `episode_prune`
- `episode_recall`
- `episode_recent`
- `episode_remember`
- `forget`
- `memory_audit`
- `memory_graph`
- `memory_hygiene`
- `memory_layer_hint`
- `memory_layers`
- `memory_move`
- `recall`
- `recall_semantic`
- `remember`

## `xlly_harness/tools/netops.py`
- `net_cert`
- `net_dns`
- `net_http_probe`
- `net_ping`

## `xlly_harness/tools/office.py`
- `create_csv`
- `create_docx`
- `create_markdown`
- `create_pptx`
- `create_xlsx`
- `office_deps`
- `read_docx`
- `read_xlsx`

## `xlly_harness/tools/parallel.py`
- `parallel_subagents`
- `pipeline_subagents`

## `xlly_harness/tools/pc_bootstrap.py`
- `pcrun_exec`
- `pcrun_get`
- `pcrun_howto`
- `pcrun_ls`
- `pcrun_ping`
- `pcrun_prepare`
- `pcrun_put`
- `pcrun_serve`
- `pcrun_stop_serve`

## `xlly_harness/tools/pc_link.py`
- `pc_bare_howto`
- `pc_check`
- `pc_download`
- `pc_exec`
- `pc_howto`
- `pc_keygen`
- `pc_scan`
- `pc_upload`

## `xlly_harness/tools/pc_smb.py`
- `http_fetch`
- `pc_alt_howto`
- `smb_get`
- `smb_login`
- `smb_ls`
- `smb_put`

## `xlly_harness/tools/permission_tools.py`
- `get_permission`
- `set_permission`

## `xlly_harness/tools/persona_tools.py`
- `persona_create`
- `persona_delete`
- `persona_list`
- `persona_switch`

## `xlly_harness/tools/plan.py`
- `emit_plan`

## `xlly_harness/tools/plugin_dev.py`
- `plugin_create`
- `plugin_disable`
- `plugin_enable`
- `plugin_list`
- `plugin_prune`
- `plugin_sign`
- `plugin_template`

## `xlly_harness/tools/proactive_tools.py`
- `proactive`

## `xlly_harness/tools/rag_tools.py`
- `rag_clear`
- `rag_index_dir`
- `rag_index_file`
- `rag_list`
- `rag_remove`
- `rag_search`

## `xlly_harness/tools/read_lines.py`
- `read_lines`

## `xlly_harness/tools/read_symbol.py`
- `read_symbol`

## `xlly_harness/tools/record.py`
- `macro_play`
- `record_save_skill`
- `record_start`
- `record_stop`
- `win_record_start`
- `win_record_stop`

## `xlly_harness/tools/recovery_tools.py`
- `recovery_howto`
- `recovery_save`
- `recovery_scan`
- `recovery_targets`

## `xlly_harness/tools/render_tool.py`
- `render`

## `xlly_harness/tools/repair_tools.py`
- `diagnose_system`
- `run_fix`
- `suggest_fix`

## `xlly_harness/tools/repo_map.py`
- `repo_map`

## `xlly_harness/tools/resume_tools.py`
- `restart_safely`
- `resume_cancel`
- `resume_now`
- `resume_status`

## `xlly_harness/tools/review_change.py`
- `review_change`

## `xlly_harness/tools/router_tools.py`
- `route_execute`
- `route_tasks`

## `xlly_harness/tools/run_single_test.py`
- `run_single_test`

## `xlly_harness/tools/sandbox.py`
- `approval_gate`
- `confirm_ask`
- `emergency_stop`
- `grant_list`
- `sandbox_run`

## `xlly_harness/tools/schedule_tools.py`
- `schedule_add`
- `schedule_list`
- `schedule_remove`
- `schedule_toggle`

## `xlly_harness/tools/sec_bridge.py`
- `apk_audit`
- `sec_run`
- `sec_tools`

## `xlly_harness/tools/secops.py`
- `sec_cert`
- `sec_entropy`
- `sec_filehash`
- `sec_headers`
- `sec_hostscan`
- `sec_portscan`
- `sec_pw_strength`
- `sec_secrets`
- `sec_url_audit`

## `xlly_harness/tools/self_doubt_tool.py`
- `self_doubt`
- `self_doubt_status`

## `xlly_harness/tools/self_repair_mode.py`
- `self_upgrade_mode`
- `upgrade_fix`
- `upgrade_scan`

## `xlly_harness/tools/self_upgrade.py`
- `self_backup`
- `self_backup_usage`
- `self_check`
- `self_edit_file`
- `self_git_pull`
- `self_list_backups`
- `self_progress`
- `self_prune_backups`
- `self_rollback`
- `self_write_file`

## `xlly_harness/tools/selfcheck_report.py`
- `selfcheck_report`

## `xlly_harness/tools/session_search.py`
- `search_sessions`

## `xlly_harness/tools/shell.py`
- `run_shell`

## `xlly_harness/tools/skills_tools.py`
- `skill_delete`
- `skill_list`
- `skill_run`
- `skill_save`
- `skill_stats`
- `skill_status`
- `skill_upgrade`
- `skill_view`

## `xlly_harness/tools/styled.py`
- `styled_output`

## `xlly_harness/tools/subagent.py`
- `spawn_subagent`

## `xlly_harness/tools/subagent_runner.py`
- `agent_list`
- `agent_result`
- `agent_send`
- `agent_wait`
- `spawn_agent`

## `xlly_harness/tools/sysops.py`
- `sys_info`
- `sys_ports`
- `sys_procs`
- `sys_service`

## `xlly_harness/tools/task_tools.py`
- `task_add`
- `task_clear`
- `task_done`
- `task_list`
- `task_load`
- `task_remove`
- `task_save`
- `task_summary`
- `task_update`

## `xlly_harness/tools/team_tools.py`
- `team_task_claim`
- `team_task_complete`
- `team_task_create`
- `team_task_get`
- `team_task_list`
- `team_task_update`

## `xlly_harness/tools/teams_tools.py`
- `list_teams`
- `run_team`

## `xlly_harness/tools/termux.py`
- `termux_clipboard_get`
- `termux_clipboard_set`
- `termux_notify`
- `termux_tts`
- `termux_vibrate`

## `xlly_harness/tools/tool_context.py`
- `tool_context_categories`
- `tool_context_stats`
- `tool_context_top`
- `tool_context_trim`
- `tool_schema`

## `xlly_harness/tools/uia.py`
- `uia_click`
- `uia_dump`
- `uia_find`
- `uia_input`
- `uia_wait`
- `win_uia_click`
- `win_uia_dump`
- `win_uia_find`
- `win_uia_input`
- `win_uia_wait`

## `xlly_harness/tools/verify_change.py`
- `verify_change`

## `xlly_harness/tools/vision.py`
- `see_image`
- `take_photo_and_see`

## `xlly_harness/tools/vision_agent.py`
- `vision_click`
- `vision_locate`
- `vision_verify`
- `vision_wait_for`

## `xlly_harness/tools/watch_files.py`
- `dir_diff`
- `dir_snapshot`
- `watch_dir`

## `xlly_harness/tools/watchdog_tools.py`
- `progress_status`

## `xlly_harness/tools/web.py`
- `web_fetch`

## `xlly_harness/tools/web_advanced.py`
- `download_file`
- `rss_read`
- `web_read`
- `web_search`

## `xlly_harness/tools/win_adapt.py`
- `win_can`
- `win_caps`

## `xlly_harness/tools/win_admin.py`
- `win_defender`
- `win_disk`
- `win_evt`
- `win_pkg`
- `win_remote`

## `xlly_harness/tools/win_app.py`
- `win_app`

## `xlly_harness/tools/win_bootperf.py`
- `win_boot`

## `xlly_harness/tools/win_clean.py`
- `win_clean`

## `xlly_harness/tools/win_dev.py`
- `win_dev`
- `win_proxy`
- `win_soft`
- `win_wsl`

## `xlly_harness/tools/win_envx.py`
- `win_path`
- `win_which`

## `xlly_harness/tools/win_file.py`
- `win_acl`
- `win_hash`
- `win_open`
- `win_share_file`
- `win_zip`

## `xlly_harness/tools/win_hardware.py`
- `win_hardware`

## `xlly_harness/tools/win_health.py`
- `win_health`

## `xlly_harness/tools/win_input.py`
- `win_click`
- `win_drag`
- `win_key`
- `win_move`
- `win_pos`
- `win_scroll`
- `win_type`

## `xlly_harness/tools/win_media.py`
- `win_media`

## `xlly_harness/tools/win_native.py`
- `win_native`

## `xlly_harness/tools/win_net.py`
- `win_fw`
- `win_net`
- `win_share`
- `win_wifi`

## `xlly_harness/tools/win_netadv.py`
- `win_netadv`

## `xlly_harness/tools/win_netdiag.py`
- `win_arp`
- `win_dnsq`
- `win_httpcheck`
- `win_ping`
- `win_port`
- `win_route`
- `win_tracert`

## `xlly_harness/tools/win_ocr.py`
- `win_ocr`
- `win_print`

## `xlly_harness/tools/win_power.py`
- `win_power`

## `xlly_harness/tools/win_proc.py`
- `win_proc`

## `xlly_harness/tools/win_regcheck.py`
- `win_regcheck`
- `win_serv`

## `xlly_harness/tools/win_search.py`
- `win_big`
- `win_dup`
- `win_find`

## `xlly_harness/tools/win_sec.py`
- `win_sec`

## `xlly_harness/tools/win_sync.py`
- `win_copy`
- `win_diff`
- `win_lock`

## `xlly_harness/tools/win_sys.py`
- `win_env`
- `win_reg`
- `win_service`
- `win_startup`
- `win_task`

## `xlly_harness/tools/win_sysadv.py`
- `win_bitlocker`
- `win_driver`
- `win_hotfix`
- `win_licence`
- `win_perf`
- `win_restore`
- `win_smart`

## `xlly_harness/tools/win_ui.py`
- `win_clip`
- `win_link`
- `win_shot`
- `win_toast`
- `win_tts`
- `win_vol`
- `win_window`

## `xlly_harness/tools/win_usb.py`
- `win_display`
- `win_usb`

## `xlly_harness/tools/workspaces_tools.py`
- `browse_dir`
- `create_session`
- `create_workspace`
- `delete_session`
- `delete_workspace`
- `list_sessions`
- `list_workspaces`
- `purge_empty_workspaces`
- `rename_session`
- `rename_workspace`
- `switch_session`
- `switch_workspace`
- `workspace_memory`
- `workspace_set_cwd`

