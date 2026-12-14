# R144 最终 QUICK 原始输出（575 套件，3 红）

> 原日志：`quick-final-3red.log`；SHA256：`263C263956C576A651EC0B565A73E595CB864660818312AFA3476A72A113E158`。
> 失败：check_launchers_test / tool_scheduler_test / goal_config_binding_test；均非本批 TUI 文件。

```text
[*] 解释器：C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe
[*] 测试根：C:\xlly\xlly-portable\xlly-harness
[*] 临时根：C:\xlly\xlly-portable\runtime\tmp（已强制注入 TMPDIR/TEMP/TMP）
[*] 共 575 个套件（快组）（单套件超时 120 s）
[*] adb = C:\xlly\xlly-portable\runtime\platform-tools\adb.exe（自动发现，已注入子进程 ADB/PATH）

############ smoke_test.py ############
[门禁·观察] smoke_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-smoke-token-rav5znlx  ino=2814749768041347
smoke_test.py 耗时 1.0s（退出码 0）

############ manifest_test.py ############
manifest_test.py 耗时 2.7s（退出码 0）

############ ai_docs_test.py ############
ai_docs_test.py 耗时 14.8s（退出码 0）

############ session_autoname_test.py ############
session_autoname_test.py 耗时 0.4s（退出码 0）

############ sync_all_test.py ############
sync_all_test.py 耗时 0.4s（退出码 0）

############ repo_hygiene_test.py ############
repo_hygiene_test.py 耗时 0.1s（退出码 0）

############ sync_contract_test.py ############
sync_contract_test.py 耗时 0.1s（退出码 0）

############ ssh_argv_test.py ############
ssh_argv_test.py 耗时 0.1s（退出码 0）

############ protocol_contract_test.py ############
protocol_contract_test.py 耗时 0.2s（退出码 0）

############ device_id_test.py ############
device_id_test.py 耗时 0.4s（退出码 0）

############ agents_lang_identity_test.py ############
agents_lang_identity_test.py 耗时 0.3s（退出码 0）

############ agents_lang_task_result_test.py ############
[门禁·观察] agents_lang_task_result_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-taskresult-8xafd31p  ino=4503599628305284
agents_lang_task_result_test.py 耗时 0.4s（退出码 0）

############ secret_perm_test.py ############
secret_perm_test.py 耗时 0.3s（退出码 0）

############ cli_command_registry_test.py ############
cli_command_registry_test.py 耗时 0.6s（退出码 0）

############ block_audit.py ############
block_audit.py 耗时 0.2s（退出码 0）

############ behavior_test.py ############
behavior_test.py 耗时 25.6s（退出码 0）

############ args_validation_test.py ############
args_validation_test.py 耗时 0.6s（退出码 0）

############ turn_admission_test.py ############
turn_admission_test.py 耗时 2.2s（退出码 0）

############ tool_cache_test.py ############
tool_cache_test.py 耗时 0.7s（退出码 0）

############ proactive_test.py ############
proactive_test.py 耗时 0.7s（退出码 0）

############ context_importance_test.py ############
context_importance_test.py 耗时 0.2s（退出码 0）

############ context_budget_test.py ############
context_budget_test.py 耗时 0.8s（退出码 0）

############ ctxcache_test.py ############
ctxcache_test.py 耗时 1.1s（退出码 0）

############ context_layers_test.py ############
context_layers_test.py 耗时 0.7s（退出码 0）

############ resume_journal_test.py ############
resume_journal_test.py 耗时 0.5s（退出码 0）

############ resume_prompt_test.py ############
resume_prompt_test.py 耗时 0.2s（退出码 0）

############ step_journal_test.py ############
step_journal_test.py 耗时 0.3s（退出码 0）

############ resume_inject_test.py ############
resume_inject_test.py 耗时 0.5s（退出码 0）

############ watchdog_test.py ############
[门禁·观察] watchdog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-wd-trdlfth8  ino=16888498603574158
watchdog_test.py 耗时 0.7s（退出码 0）

############ scheduler_async_test.py ############
scheduler_async_test.py 耗时 2.7s（退出码 0）

############ restart_chain_test.py ############
restart_chain_test.py 耗时 0.5s（退出码 0）

############ api_robustness_test.py ############
api_robustness_test.py 耗时 0.2s（退出码 0）

############ server_security_test.py ############
[门禁·观察] server_security_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_sec_test_fo1drz01  ino=57139420273197967
    [+] [dir] root-tmp:xlly_static_mime_09h1thcp  ino=1407374884488086
server_security_test.py 耗时 4.9s（退出码 0）

############ rate_limit_localhost_test.py ############
[门禁·观察] rate_limit_localhost_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rl_enforce_wgqutttd  ino=562949954356180
    [+] [dir] root-tmp:xlly_rl_exempt_otfi3dym  ino=1125899907777464
rate_limit_localhost_test.py 耗时 4.0s（退出码 0）

############ rate_limit_lan_test.py ############
rate_limit_lan_test.py 耗时 0.4s（退出码 0）

############ web_config_set_test.py ############
web_config_set_test.py 耗时 0.2s（退出码 0）

############ git_diff_route_test.py ############
[门禁·观察] git_diff_route_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-gitdiff-op83xcv2  ino=844424931066865
git_diff_route_test.py 耗时 1.7s（退出码 0）

############ server_i18n_guard_test.py ############
server_i18n_guard_test.py 耗时 0.4s（退出码 0）

############ session_truth_test.py ############
[门禁·观察] session_truth_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesstruth-xynfhfhb  ino=1125899907777524
session_truth_test.py 耗时 1.1s（退出码 0）

############ ask_user_test.py ############
ask_user_test.py 耗时 7.4s（退出码 0）

############ ask_user_flow_test.py ############
ask_user_flow_test.py 耗时 0.2s（退出码 0）

############ live_tty_test.py ############
live_tty_test.py 耗时 0.0s（退出码 0）

############ live_progress_test.py ############
live_progress_test.py 耗时 6.1s（退出码 0）

############ p1_split_semantics_test.py ############
p1_split_semantics_test.py 耗时 0.5s（退出码 0）

############ code_hl_render_test.py ############
code_hl_render_test.py 耗时 0.6s（退出码 0）

############ cli_ui_spec_test.py ############
cli_ui_spec_test.py 耗时 0.1s（退出码 0）

############ cli_code_block_test.py ############
cli_code_block_test.py 耗时 0.2s（退出码 0）

############ cli_body_render_test.py ############
cli_body_render_test.py 耗时 0.5s（退出码 0）

############ cli_tool_render_test.py ############
cli_tool_render_test.py 耗时 0.1s（退出码 0）

############ cli_blocks_render_test.py ############
cli_blocks_render_test.py 耗时 0.3s（退出码 0）

############ cli_run_test.py ############
cli_run_test.py 耗时 0.4s（退出码 0）

############ eval_harness_test.py ############
eval_harness_test.py 耗时 0.5s（退出码 0）

############ eval_proactive_gate_test.py ############
eval_proactive_gate_test.py 耗时 1.0s（退出码 0）

############ eval_memory_recall_test.py ############
[门禁·观察] eval_memory_recall_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-emem-x1e_hpuy  ino=5066549581650222
eval_memory_recall_test.py 耗时 2.3s（退出码 0）

############ eval_baseline_test.py ############
eval_baseline_test.py 耗时 2.5s（退出码 0）

############ eval_last_api_test.py ############
eval_last_api_test.py 耗时 0.7s（退出码 0）

############ eval_run_api_test.py ############
eval_run_api_test.py 耗时 2.6s（退出码 0）

############ eval_gate_test.py ############
[门禁·观察] eval_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-egate-2emen9er  ino=24206847998051362
eval_gate_test.py 耗时 0.5s（退出码 0）

############ self_eval_gate_test.py ############
self_eval_gate_test.py 耗时 0.4s（退出码 0）

############ eval_compact_quality_test.py ############
eval_compact_quality_test.py 耗时 0.9s（退出码 0）

############ memory_noise_filter_test.py ############
memory_noise_filter_test.py 耗时 0.1s（退出码 0）

############ memory_layer_hint_test.py ############
[门禁·观察] memory_layer_hint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lhint-oa90h006  ino=9288674232386598
memory_layer_hint_test.py 耗时 1.3s（退出码 0）

############ memory_audit_test.py ############
[门禁·观察] memory_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memau-u721vw_x  ino=8444249302254635
memory_audit_test.py 耗时 1.3s（退出码 0）

############ memory_remediate_test.py ############
[门禁·观察] memory_remediate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mrem-90a8aj84  ino=3096224744752181
memory_remediate_test.py 耗时 1.0s（退出码 0）

############ memory_graph_api_test.py ############
memory_graph_api_test.py 耗时 0.9s（退出码 0）

############ cli_slash_sessions_test.py ############
cli_slash_sessions_test.py 耗时 0.2s（退出码 0）

############ launcher_cli_test.py ############
launcher_cli_test.py 耗时 4.3s（退出码 0）

############ launcher_menu_standard_test.py ############
launcher_menu_standard_test.py 耗时 0.0s（退出码 0）

############ model_switch_test.py ############
[门禁·观察] model_switch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mswitch-vogzy5ls  ino=1970324837909567
model_switch_test.py 耗时 8.6s（退出码 0）

############ cli_help_surface_test.py ############
cli_help_surface_test.py 耗时 0.2s（退出码 0）

############ tui_render_test.py ############
tui_render_test.py 耗时 1.2s（退出码 0）

############ tui_app_test.py ############
[门禁·观察] tui_app_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-exp-d_cuj9q5  ino=844424931066965
    [+] [dir] root-tmp:xlly-fav-hv_dovtz  ino=844424931066970
    [+] [dir] root-tmp:xlly-hist-e_p9chpe  ino=844424931066971
    [+] [dir] root-tmp:xlly-img-sam4kp0n  ino=562949954356318
    [+] [dir] root-tmp:xlly-init-0kpbi51l  ino=562949954356312
tui_app_test.py 耗时 23.6s（退出码 0）

############ tui_tool_flood_test.py ############
tui_tool_flood_test.py 耗时 0.8s（退出码 0）

############ tui_semantic_color_icon_test.py ############
tui_semantic_color_icon_test.py 耗时 0.7s（退出码 0）

############ tui_table_render_test.py ############
tui_table_render_test.py 耗时 0.4s（退出码 0）

############ tui_data_table_render_test.py ############
tui_data_table_render_test.py 耗时 0.6s（退出码 0）

############ tui_display_bugfix_test.py ############
tui_display_bugfix_test.py 耗时 0.8s（退出码 0）

############ tui_hit_click_bugfix_test.py ############
[门禁·观察] tui_hit_click_bugfix_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_click_zxekt58h  ino=2251799814620256
tui_hit_click_bugfix_test.py 耗时 2.2s（退出码 0）

############ tui_session_scope_bugfix_test.py ############
tui_session_scope_bugfix_test.py 耗时 0.6s（退出码 0）

############ tui_state_bugfix_test.py ############
tui_state_bugfix_test.py 耗时 0.6s（退出码 0）

############ render_graphics_test.py ############
render_graphics_test.py 耗时 0.5s（退出码 0）

############ tui_code_block_copy_test.py ############
tui_code_block_copy_test.py 耗时 0.6s（退出码 0）

############ tui_drag_abort_test.py ############
tui_drag_abort_test.py 耗时 0.9s（退出码 0）

############ tui_copy_clean_source_test.py ############
tui_copy_clean_source_test.py 耗时 0.6s（退出码 0）

############ tui_copy_osc52_test.py ############
tui_copy_osc52_test.py 耗时 0.5s（退出码 0）

############ tui_session_isolation_test.py ############
tui_session_isolation_test.py 耗时 1.3s（退出码 0）

############ tui_native2_exit_interrupt_test.py ############
[门禁·观察] tui_native2_exit_interrupt_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tui2-exit-lmxmeaue  ino=2533274791330917
tui_native2_exit_interrupt_test.py 耗时 0.3s（退出码 0）

############ tui_mono_focus_test.py ############
tui_mono_focus_test.py 耗时 0.3s（退出码 0）

############ tui_focus_fg_test.py ############
tui_focus_fg_test.py 耗时 0.4s（退出码 0）

############ persona_entry_test.py ############
persona_entry_test.py 耗时 0.3s（退出码 0）

############ read_file_offset_test.py ############
read_file_offset_test.py 耗时 0.7s（退出码 0）

############ tui_settings_binding_test.py ############
tui_settings_binding_test.py 耗时 1.7s（退出码 0）

############ tui_settings_audit_test.py ############
tui_settings_audit_test.py 耗时 1.1s（退出码 0）

############ tui_perf_panel_test.py ############
[门禁·观察] tui_perf_panel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tuiperf-49mgc_ce  ino=5066549581726825
tui_perf_panel_test.py 耗时 0.4s（退出码 0）

############ tui_input_hygiene_test.py ############
tui_input_hygiene_test.py 耗时 0.4s（退出码 0）

############ tui_color_mode_test.py ############
tui_color_mode_test.py 耗时 0.1s（退出码 0）

############ tui_palette_test.py ############
tui_palette_test.py 耗时 0.2s（退出码 0）

############ tui_render_bind_test.py ############
tui_render_bind_test.py 耗时 0.9s（退出码 0）

############ tui_settings_full_test.py ############
tui_settings_full_test.py 耗时 1.1s（退出码 0）

############ agentlang_settings_group_test.py ############
agentlang_settings_group_test.py 耗时 0.5s（退出码 0）

############ settings_cli_tui_parity_test.py ############
settings_cli_tui_parity_test.py 耗时 0.3s（退出码 0）

############ session_chips_test.py ############
session_chips_test.py 耗时 0.7s（退出码 0）

############ tui_terminal_adapter_test.py ############
tui_terminal_adapter_test.py 耗时 0.4s（退出码 0）

############ tui_platform_guard_test.py ############
tui_platform_guard_test.py 耗时 0.1s（退出码 0）

############ platform_concentration_test.py ############
platform_concentration_test.py 耗时 8.3s（退出码 0）

############ platform_capabilities_test.py ############
platform_capabilities_test.py 耗时 0.2s（退出码 0）

############ tui_terminal_matrix_test.py ############
tui_terminal_matrix_test.py 耗时 0.2s（退出码 0）

############ tui_dialog_contract_test.py ############
tui_dialog_contract_test.py 耗时 1.6s（退出码 0）

############ tui_esc_button_test.py ############
tui_esc_button_test.py 耗时 4.3s（退出码 0）

############ tui_goal_progress_test.py ############
tui_goal_progress_test.py 耗时 0.7s（退出码 0）

############ tui_client_contract_test.py ############
tui_client_contract_test.py 耗时 1.9s（退出码 0）

############ tui_module_split_test.py ############
tui_module_split_test.py 耗时 0.5s（退出码 0）

############ tui_footer_anchor_test.py ############
tui_footer_anchor_test.py 耗时 1.0s（退出码 0）

############ tui_escape_injection_test.py ############
tui_escape_injection_test.py 耗时 1.4s（退出码 0）

############ optional_deps_test.py ############
optional_deps_test.py 耗时 3.8s（退出码 0）

############ locked_aead_test.py ############
[门禁·观察] locked_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaead-p915nexs  ino=2533274791330928
locked_aead_test.py 耗时 2.3s（退出码 0）

############ tui_prompt_input_test.py ############
[门禁·观察] tui_prompt_input_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_prompt_input_myz8gzf8  ino=844424931067001
    [+] [dir] root-tmp:xlly_prompt_input_p88o54lp  ino=844424931066997
    [+] [dir] root-tmp:xlly_prompt_input_x5wg2ukn  ino=1688849861198961
tui_prompt_input_test.py 耗时 0.7s（退出码 0）

############ client_transport_test.py ############
client_transport_test.py 耗时 3.9s（退出码 0）

############ render_markdown_test.py ############
render_markdown_test.py 耗时 0.4s（退出码 0）

############ config_toml_parse_test.py ############
config_toml_parse_test.py 耗时 0.4s（退出码 0）

############ server_asgi_test.py ############
server_asgi_test.py 耗时 0.8s（退出码 0），含 skip 标记

############ client_stream_live_test.py ############
client_stream_live_test.py 耗时 1.9s（退出码 0）

############ cli_stream_preview_test.py ############
cli_stream_preview_test.py 耗时 0.4s（退出码 0）

############ longterm_memory_test.py ############
[门禁·观察] longterm_memory_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ltmem-s0qic7lv  ino=1688849861198970
longterm_memory_test.py 耗时 2.9s（退出码 0）

############ memory_recall_rank_test.py ############
[门禁·观察] memory_recall_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memrank-w54v8vnd  ino=1407374884488320
memory_recall_rank_test.py 耗时 0.7s（退出码 0）

############ query_expand_test.py ############
[门禁·观察] query_expand_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-qexp-dtggacex  ino=1407374884488325
query_expand_test.py 耗时 0.4s（退出码 0）

############ memory_graph_test.py ############
memory_graph_test.py 耗时 0.4s（退出码 0）

############ tui_progress_test.py ############
[门禁·观察] tui_progress_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progress-kwo__sta  ino=3659174698173581
tui_progress_test.py 耗时 0.8s（退出码 0）

############ tui_hit_geometry_test.py ############
[门禁·观察] tui_hit_geometry_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_geo_ibquyc6i  ino=844424931067029
tui_hit_geometry_test.py 耗时 1.2s（退出码 0）

############ tui_click_dispatch_test.py ############
tui_click_dispatch_test.py 耗时 0.9s（退出码 0）

############ tui_turn_visibility_test.py ############
[门禁·观察] tui_turn_visibility_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_turn_status_9u46_4hl  ino=844424931067033
tui_turn_visibility_test.py 耗时 1.0s（退出码 0）

############ tui_glyph_encoding_test.py ############
[门禁·观察] tui_glyph_encoding_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_glyph_enc_p5hghhz4  ino=844424931067038
tui_glyph_encoding_test.py 耗时 0.7s（退出码 0）

############ model_add_page_test.py ############
[门禁·观察] model_add_page_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-addmodel-8ixh5cj8  ino=844424931067042
    [+] [dir] root-tmp:xlly-mkey-hi2w5i1z  ino=562949954356390
model_add_page_test.py 耗时 1.2s（退出码 0）

############ model_cfg_string_shape_test.py ############
[门禁·观察] model_cfg_string_shape_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgshape-wqplxx1m  ino=1407374884488360
    [+] [dir] root-tmp:xlly-mkey-xl_92rxq  ino=562949954356396
model_cfg_string_shape_test.py 耗时 0.8s（退出码 0）

############ config_write_guard_test.py ############
[门禁·观察] config_write_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-udalrjaa  ino=562949954356402
    [+] [dir] root-tmp:xlly-writeguard-_u8pu1mv  ino=1407374884488366
config_write_guard_test.py 耗时 1.4s（退出码 0）

############ web_providers_test.py ############
[门禁·观察] web_providers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-webprov-iohangmg  ino=844424931067063
web_providers_test.py 耗时 2.4s（退出码 0）

############ tui_setting_pages_test.py ############
tui_setting_pages_test.py 耗时 1.4s（退出码 0）

############ settings_wired_toggles_test.py ############
settings_wired_toggles_test.py 耗时 0.6s（退出码 0）

############ settings_not_hollow_test.py ############
settings_not_hollow_test.py 耗时 0.3s（退出码 0）

############ cloud_tty_regression_test.py ############
cloud_tty_regression_test.py 耗时 0.5s（退出码 0）

############ model_state_test.py ############
model_state_test.py 耗时 0.2s（退出码 0）

############ model_key_store_test.py ############
[门禁·观察] model_key_store_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-s7lft6s3  ino=844424931067069
model_key_store_test.py 耗时 2.3s（退出码 0）

############ tui_depth_test.py ############
tui_depth_test.py 耗时 0.3s（退出码 0）

############ tui_mode_display_test.py ############
tui_mode_display_test.py 耗时 0.7s（退出码 0）

############ tui_auto_session_test.py ############
tui_auto_session_test.py 耗时 0.8s（退出码 0）

############ tui_block_width_test.py ############
tui_block_width_test.py 耗时 0.3s（退出码 0）

############ tui_ui_fixes_test.py ############
tui_ui_fixes_test.py 耗时 1.1s（退出码 0）

############ tui_display_audit.py ############
tui_display_audit.py 耗时 3.6s（退出码 0）

############ tui_menu_audit.py ############
tui_menu_audit.py 耗时 7.0s（退出码 0）

############ tui_button_audit.py ############
tui_button_audit.py 耗时 1.4s（退出码 0）

############ tui_perf_test.py ############
tui_perf_test.py 耗时 1.3s（退出码 0）

############ version_consistency_test.py ############
version_consistency_test.py 耗时 0.1s（退出码 0）

############ win_proc_test.py ############
win_proc_test.py 耗时 0.1s（退出码 0）

############ cli_output_spec_doc_test.py ############
cli_output_spec_doc_test.py 耗时 0.1s（退出码 0）

############ sentinel_test.py ############
sentinel_test.py 耗时 0.2s（退出码 0）

############ cors_allow_test.py ############
[门禁·观察] cors_allow_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllycors-ab48kgfw  ino=1407374884488389
cors_allow_test.py 耗时 0.4s（退出码 0）

############ shell_auto_test.py ############
shell_auto_test.py 耗时 6.5s（退出码 0）

############ wrap_guard_test.py ############
wrap_guard_test.py 耗时 0.1s（退出码 0）

############ reasoning_guard_test.py ############
reasoning_guard_test.py 耗时 0.3s（退出码 0）

############ project_rules_test.py ############
project_rules_test.py 耗时 0.6s（退出码 0）

############ event_coverage_test.py ############
event_coverage_test.py 耗时 0.2s（退出码 0）

############ completion_test.py ############
completion_test.py 耗时 0.2s（退出码 0）

############ lineedit_test.py ############
lineedit_test.py 耗时 0.2s（退出码 0）

############ lineedit_shared_test.py ############
lineedit_shared_test.py 耗时 0.2s（退出码 0）

############ cli_history_test.py ############
cli_history_test.py 耗时 0.2s（退出码 0）

############ search_test.py ############
search_test.py 耗时 0.1s（退出码 0）

############ turn_snapshot_test.py ############
turn_snapshot_test.py 耗时 3.3s（退出码 0）

############ preset_audit_test.py ############
[门禁·观察] preset_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bom_yy02raka  ino=3940649674884298
preset_audit_test.py 耗时 1.0s（退出码 0）

############ no_new_deps_test.py ############
no_new_deps_test.py 耗时 4.5s（退出码 0）

############ double_confirm_test.py ############
double_confirm_test.py 耗时 0.1s（退出码 0）

############ compact_noise_test.py ############
compact_noise_test.py 耗时 0.6s（退出码 0）

############ compact_guard_test.py ############
[门禁·观察] compact_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cguard-dvw281yu  ino=1688849861199054
compact_guard_test.py 耗时 0.2s（退出码 0）

############ compaction_stats_test.py ############
[门禁·观察] compaction_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cstat-ne3jzai_  ino=1688849861199061
compaction_stats_test.py 耗时 0.6s（退出码 0）

############ task_checkpoint_test.py ############
task_checkpoint_test.py 耗时 1.1s（退出码 0）

############ ckg_offline_test.py ############
ckg_offline_test.py 耗时 0.9s（退出码 0）

############ offline_guard_test.py ############
offline_guard_test.py 耗时 0.5s（退出码 0）

############ plugin_state_test.py ############
plugin_state_test.py 耗时 0.3s（退出码 0）

############ batch_task_test.py ############
batch_task_test.py 耗时 0.8s（退出码 0）

############ file_diff_guard_test.py ############
file_diff_guard_test.py 耗时 0.8s（退出码 0）

############ jobs_persistence_test.py ############
jobs_persistence_test.py 耗时 5.9s（退出码 0）

############ platform_kill_tree_test.py ############
platform_kill_tree_test.py 耗时 0.7s（退出码 0）

############ log_redact_test.py ############
log_redact_test.py 耗时 0.2s（退出码 0）

############ shell_quote_test.py ############
shell_quote_test.py 耗时 0.5s（退出码 0）

############ ckg_inject_test.py ############
ckg_inject_test.py 耗时 0.2s（退出码 0）

############ mode_runtime_test.py ############
[门禁·观察] mode_runtime_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mode_runtime_w4zhjcuc  ino=6473924465280220
mode_runtime_test.py 耗时 5.5s（退出码 0）

############ autopilot_test.py ############
[门禁·观察] autopilot_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autopilot_test_5qcxz2xz  ino=7036874418701548
autopilot_test.py 耗时 2.5s（退出码 0）

############ expert_team_test.py ############
[门禁·观察] expert_team_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_team_test_73zijp9c  ino=1688849861199121
expert_team_test.py 耗时 1.6s（退出码 0）

############ modes_test.py ############
modes_test.py 耗时 0.2s（退出码 0）

############ modes_e2e_test.py ############
modes_e2e_test.py 耗时 0.2s（退出码 0）

############ test_plan_mode.py ############
test_plan_mode.py 耗时 0.2s（退出码 0）

############ test_mode_orchestrator.py ############
test_mode_orchestrator.py 耗时 0.2s（退出码 0）

############ learning_loop_test.py ############
[门禁·观察] learning_loop_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_learning_test_ygw1tknn  ino=3377699721463069
learning_loop_test.py 耗时 0.8s（退出码 0）

############ learning_feedback_test.py ############
[门禁·观察] learning_feedback_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_learn2_test_3axcshbg  ino=1407374884488502
learning_feedback_test.py 耗时 3.4s（退出码 0）

############ p0_regression_test.py ############
[门禁·观察] p0_regression_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_p0_test_g4_p48aj  ino=2533274791331135
p0_regression_test.py 耗时 3.0s（退出码 0）

############ metering_test.py ############
[门禁·观察] metering_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_meter_test_xfnfocnk  ino=1688849861199195
metering_test.py 耗时 1.7s（退出码 0）

############ mode_api_test.py ############
[门禁·观察] mode_api_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modeapi_test_wvc4jvkw  ino=1688849861199214
mode_api_test.py 耗时 0.8s（退出码 0）

############ engine_lock_test.py ############
[门禁·观察] engine_lock_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lock_test_o13gwbka  ino=1125899907777926
engine_lock_test.py 耗时 1.0s（退出码 0）

############ root_report_test.py ############
[门禁·观察] root_report_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_fake_home_burxlyza  ino=562949954356635
    [+] [dir] root-tmp:xlly_root_test_cqpy83k6  ino=1125899907777943
root_report_test.py 耗时 0.2s（退出码 0）

############ goal_state_test.py ############
[门禁·观察] goal_state_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_gstate_test_u6rrqvuq  ino=844424931067296
goal_state_test.py 耗时 0.5s（退出码 0）

############ upgrade_v0281_test.py ############
upgrade_v0281_test.py 耗时 1.6s（退出码 0）

############ learning_sink_test.py ############
learning_sink_test.py 耗时 0.4s（退出码 0）

############ failure_loop_e2e_test.py ############
[门禁·观察] failure_loop_e2e_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_e2e_learn__snldle9  ino=1125899907777963
failure_loop_e2e_test.py 耗时 1.6s（退出码 0）

############ atomic_write_test.py ############
[门禁·观察] atomic_write_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomic_ws_zepkf172  ino=1407374884488629
atomic_write_test.py 耗时 0.3s（退出码 0）

############ host_deps_test.py ############
host_deps_test.py 耗时 2.2s（退出码 0）

############ goal_budget_ledger_test.py ############
[门禁·观察] goal_budget_ledger_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_ledger_6n49n6md  ino=1407374884488643
goal_budget_ledger_test.py 耗时 3.6s（退出码 0）

############ goal_provider_usage_test.py ############
[门禁·观察] goal_provider_usage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_provider_kilx5784  ino=2814749768041934
goal_provider_usage_test.py 耗时 3.4s（退出码 0）

############ goal_ledger_cli_test.py ############
[门禁·观察] goal_ledger_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_cli_r70d6hp3  ino=1407374884488718
goal_ledger_cli_test.py 耗时 3.3s（退出码 0）

############ goal_evidence_sandbox_test.py ############
[门禁·观察] goal_evidence_sandbox_test.py 临时根新增 12 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ev_m44dm1f0  ino=562949954356839
    [+] [dir] root-tmp:xlly_evroot_hmosx70m  ino=562949954356848
    [+] [dir] root-tmp:xlly_goal_ev_test_t91qlwtn  ino=1688849861199407
    [+] [dir] root-tmp:xlly_out_ukjdh2uh  ino=844424931067482
    [+] [dir] root-tmp:xlly_sb2_w4ajx4f4  ino=562949954356831
    [+] [dir] root-tmp:xlly_sb3_hklzyw1y  ino=562949954356833
    [+] [dir] root-tmp:xlly_sb_0nmlvnpr  ino=562949954356823
    [+] [dir] root-tmp:xlly_sbwire_8l96zru2  ino=1125899907778157
    [+] [dir] root-tmp:xlly_sd_ev_ea3i_27c  ino=562949954356883
    [+] [dir] root-tmp:xlly_sd_strict_axgngzeb  ino=844424931067563
    [+] [dir] root-tmp:xlly_sd_t14_ac1xpeis  ino=562949954356853
    [+] [dir] root-tmp:xlly_sd_t18_ngyssqg9  ino=1688849861199566
goal_evidence_sandbox_test.py 耗时 7.0s（退出码 0）

############ goal_web_selfdrive_test.py ############
[门禁·观察] goal_web_selfdrive_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_websd_test__98jclru  ino=1125899907778295
goal_web_selfdrive_test.py 耗时 2.8s（退出码 0）

############ goal_web_e2e_test.py ############
[门禁·观察] goal_web_e2e_test.py 临时根新增 1 项（其中同名重建 1）
    [~] [file] root-tmp:xlly_e2e_server.log  ino=562949954357038
goal_web_e2e_test.py 耗时 45.3s（退出码 0）

############ goal_selfdrive_faults_test.py ############
[门禁·观察] goal_selfdrive_faults_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_faults_sr30_8g6  ino=2814749768037963
goal_selfdrive_faults_test.py 耗时 2.7s（退出码 0）

############ goal_contract_doc_test.py ############
goal_contract_doc_test.py 耗时 0.2s（退出码 0）

############ goal_longrun_soak_test.py ############
[门禁·观察] goal_longrun_soak_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_soak_ob8ukgdb  ino=5629499535148907
goal_longrun_soak_test.py 耗时 2.9s（退出码 0）

############ goal_runlog_verify_test.py ############
[门禁·观察] goal_runlog_verify_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rlv_9nk1pgv2  ino=2814749768042365
goal_runlog_verify_test.py 耗时 0.9s（退出码 0）

############ goal_evidence_bundle_test.py ############
[门禁·观察] goal_evidence_bundle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bundle_1efrwlb_  ino=1688849861199780
goal_evidence_bundle_test.py 耗时 1.0s（退出码 0）

############ goal_ledger_chain_test.py ############
[门禁·观察] goal_ledger_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lchain_d2b9cwj3  ino=1125899907778510
goal_ledger_chain_test.py 耗时 1.0s（退出码 0）

############ goal_chain_anchor_test.py ############
[门禁·观察] goal_chain_anchor_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_anchor_bobfqnmx  ino=2533274791331796
goal_chain_anchor_test.py 耗时 1.4s（退出码 0）

############ goal_anchor_token_test.py ############
[门禁·观察] goal_anchor_token_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atok_njmq0o9a  ino=1125899907778568
goal_anchor_token_test.py 耗时 1.4s（退出码 0）

############ goal_selfdrive_helpers_test.py ############
[门禁·观察] goal_selfdrive_helpers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_helpers__re5z5r8  ino=1125899907778592
goal_selfdrive_helpers_test.py 耗时 0.3s（退出码 0）

############ goal_timeline_test.py ############
[门禁·观察] goal_timeline_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tl_8d_ktfe0  ino=1125899907778600
goal_timeline_test.py 耗时 0.2s（退出码 0）

############ goal_reset_test.py ############
[门禁·观察] goal_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_reset_73p9cf5g  ino=1125899907778605
goal_reset_test.py 耗时 1.0s（退出码 0）

############ goal_cli_errorpaths_test.py ############
[门禁·观察] goal_cli_errorpaths_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_errp_dqwyfuzr  ino=1688849861199942
goal_cli_errorpaths_test.py 耗时 0.6s（退出码 0）

############ goal_heartbeat_stop_test.py ############
goal_heartbeat_stop_test.py 耗时 0.2s（退出码 0）

############ goal_persist_cwd_test.py ############
[门禁·观察] goal_persist_cwd_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_persist_d33t8m5w  ino=1407374884489292
goal_persist_cwd_test.py 耗时 0.3s（退出码 0）

############ danger_false_positive_test.py ############
danger_false_positive_test.py 耗时 0.2s（退出码 0）

############ danger_confirm_test.py ############
danger_confirm_test.py 耗时 0.3s（退出码 0）

############ human_judgment_test.py ############
human_judgment_test.py 耗时 0.2s（退出码 0）

############ source_encoding_guard_test.py ############
source_encoding_guard_test.py 耗时 0.4s（退出码 0）

############ rich_render_guard_test.py ############
[门禁·观察] rich_render_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render__jy34jnd  ino=1125899907778641
rich_render_guard_test.py 耗时 0.2s（退出码 0）

############ render_shape_robustness_test.py ############
[门禁·观察] render_shape_robustness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render_shape_tj18cudp  ino=844424931067990
render_shape_robustness_test.py 耗时 0.8s（退出码 0）

############ open_encoding_guard_test.py ############
open_encoding_guard_test.py 耗时 23.9s（退出码 0）

############ fd_leak_guard_test.py ############
fd_leak_guard_test.py 耗时 7.4s（退出码 0）

############ resource_leak_guard_test.py ############
[门禁·观察] resource_leak_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_resguard_sj5lvitp  ino=844424931067996
resource_leak_guard_test.py 耗时 7.9s（退出码 0）

############ subprocess_timeout_guard_test.py ############
subprocess_timeout_guard_test.py 耗时 4.2s（退出码 0）

############ server_concurrency_test.py ############
[门禁·观察] server_concurrency_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_conctest_jgz9gdrc  ino=1125899907778653
server_concurrency_test.py 耗时 1.4s（退出码 0）

############ adb_discovery_test.py ############
[门禁·观察] adb_discovery_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_adbguard_cwhqaf4y  ino=1407374884489310
adb_discovery_test.py 耗时 4.3s（退出码 0）

############ atomic_write_guard_test.py ############
[门禁·观察] atomic_write_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomicguard_l_mxfoz4  ino=1125899907778655
atomic_write_guard_test.py 耗时 6.7s（退出码 0）

############ json_read_guard_test.py ############
[门禁·观察] json_read_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_jsonrguard_cbny44nc  ino=1407374884489318
json_read_guard_test.py 耗时 8.1s（退出码 0）

############ env_parse_guard_test.py ############
[门禁·观察] env_parse_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_envguard_85t8zoic  ino=1407374884489324
env_parse_guard_test.py 耗时 8.1s（退出码 0）

############ run_quick_env_test.py ############
run_quick_env_test.py 耗时 0.3s（退出码 0）

############ import_all_modules_test.py ############
[门禁·观察] import_all_modules_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_imp_8148k41z  ino=2251799814621293
import_all_modules_test.py 耗时 2.7s（退出码 0），含 skip 标记

############ selfcheck_report_test.py ############
[门禁·观察] selfcheck_report_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_selfcheck_t_psgys_mx  ino=1125899907778676
selfcheck_report_test.py 耗时 0.6s（退出码 0）

############ goal_ctrl_c_stop_test.py ############
[门禁·观察] goal_ctrl_c_stop_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlc_gwq2g9gl  ino=1125899907778682
goal_ctrl_c_stop_test.py 耗时 0.9s（退出码 0）

############ goal_ctrlc_wiring_test.py ############
[门禁·观察] goal_ctrlc_wiring_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlcwire_4qsdxl6b  ino=1688849861199999
goal_ctrlc_wiring_test.py 耗时 0.3s（退出码 0）

############ goal_selfcall_base_test.py ############
goal_selfcall_base_test.py 耗时 0.3s（退出码 0）

############ arch_base_test.py ############
[门禁·观察] arch_base_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_base_jtw8yo1x  ino=844424931068054
arch_base_test.py 耗时 0.3s（退出码 0）

############ arch_plan_execute_test.py ############
[门禁·观察] arch_plan_execute_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_pe_c7nmg37u  ino=844424931068061
arch_plan_execute_test.py 耗时 0.2s（退出码 0）

############ arch_reflexion_test.py ############
[门禁·观察] arch_reflexion_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_refl_dz84za5p  ino=844424931068065
arch_reflexion_test.py 耗时 0.8s（退出码 0）

############ arch_debate_test.py ############
[门禁·观察] arch_debate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_debate_88v23yr3  ino=1407374884489384
arch_debate_test.py 耗时 0.2s（退出码 0）

############ arch_union_test.py ############
[门禁·观察] arch_union_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_union_71auvfwb  ino=844424931068076
arch_union_test.py 耗时 0.2s（退出码 0）

############ arch_probe_test.py ############
[门禁·观察] arch_probe_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_probe_qfdxvozv  ino=844424931068080
arch_probe_test.py 耗时 0.2s（退出码 0）

############ arch_port_test.py ############
[门禁·观察] arch_port_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_port_b_3mfuym  ino=844424931068084
arch_port_test.py 耗时 0.3s（退出码 0）

############ arch_frugal_test.py ############
[门禁·观察] arch_frugal_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_frugal_p_7_i4zz  ino=844424931068088
arch_frugal_test.py 耗时 0.7s（退出码 0）

############ arch_cascade_test.py ############
[门禁·观察] arch_cascade_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-files-a9lwis1c  ino=562949954357446
    [+] [dir] root-tmp:xlly_arch_cascade_e3gek3kx  ino=844424931068098
arch_cascade_test.py 耗时 0.6s（退出码 0）

############ arch_tournament_test.py ############
[门禁·观察] arch_tournament_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:tour-3x1s4ug9  ino=562949954357456
    [+] [dir] root-tmp:tour-5axggif4  ino=562949954357454
    [+] [dir] root-tmp:tour-evcdzp8r  ino=562949954357458
    [+] [dir] root-tmp:tour-p_1vctau  ino=562949954357457
    [+] [dir] root-tmp:tour-u8419ov8  ino=844424931068108
arch_tournament_test.py 耗时 0.4s（退出码 0）

############ arch_xlly_test.py ############
[门禁·观察] arch_xlly_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_main_4tjkyixn  ino=844424931068116
    [+] [dir] root-tmp:xlly_gate_g79rs45p  ino=562949954357473
    [+] [dir] root-tmp:xlly_hit_had0mwy1  ino=562949954357470
    [+] [dir] root-tmp:xlly_miss__9zotx1d  ino=562949954357472
arch_xlly_test.py 耗时 1.0s（退出码 0）

############ arch_fleet_test.py ############
[门禁·观察] arch_fleet_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_fleet_mmxrfd19  ino=844424931068131
arch_fleet_test.py 耗时 0.4s（退出码 0）

############ arch_catalog_test.py ############
[门禁·观察] arch_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-catalog-yru5m1lj  ino=844424931068136
arch_catalog_test.py 耗时 0.4s（退出码 0）

############ self_orchestration_test.py ############
[门禁·观察] self_orchestration_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-caps-5dxtd9r5  ino=562949954357505
    [+] [dir] root-tmp:xlly-selforch-_jeopxuq  ino=844424931068143
self_orchestration_test.py 耗时 2.1s（退出码 0）

############ eval_pn.py ############
[门禁·观察] eval_pn.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-evalpn-18rwqo56  ino=1407374884489474
eval_pn.py 耗时 1.3s（退出码 0）

############ protocol_extra_sig_test.py ############
protocol_extra_sig_test.py 耗时 0.2s（退出码 0）

############ failure_injection_test.py ############
failure_injection_test.py 耗时 0.6s（退出码 0）

############ mcp_orchestrate_test.py ############
mcp_orchestrate_test.py 耗时 0.7s（退出码 0）

############ mcp_server_test.py ############
[门禁·观察] mcp_server_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcp-test-n30lapr4  ino=1125899907778828
mcp_server_test.py 耗时 1.3s（退出码 0）

############ locked_pack_test.py ############
[门禁·观察] locked_pack_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllylock-o6p1q4w3  ino=844424931068191
locked_pack_test.py 耗时 5.7s（退出码 0）

############ agents_lang_test.py ############
[门禁·观察] agents_lang_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-dev-z7pv19io  ino=1125899907778860
    [+] [dir] root-tmp:xlly-lang-hub-rt94emy1  ino=562949954357573
    [+] [dir] root-tmp:xlly-lang-pull-243_8kyd  ino=562949954357596
    [+] [dir] root-tmp:xlly-lang-txtfrl4g  ino=1407374884489504
agents_lang_test.py 耗时 11.4s（退出码 0）

############ agents_lang_tls_test.py ############
agents_lang_tls_test.py 耗时 0.5s（退出码 0）

############ agents_lang_reliable_test.py ############
[门禁·观察] agents_lang_reliable_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-pull-49hskbmy  ino=1970324837910951
    [+] [dir] root-tmp:xlly-lang-rate-8i1e9_k8  ino=1125899907778944
    [+] [dir] root-tmp:xlly-lang-rel-d_zj4hux  ino=844424931068279
    [+] [dir] root-tmp:xlly-lang-replay-3al498kl  ino=562949954357645
    [+] [dir] root-tmp:xlly-lang-secret-2cptzvfa  ino=1125899907778946
agents_lang_reliable_test.py 耗时 6.5s（退出码 0）

############ agents_lang_caps_test.py ############
[门禁·观察] agents_lang_caps_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-caps-dev-_pud0gwj  ino=562949954357693
    [+] [dir] root-tmp:xlly-lang-caps-hab4vyon  ino=844424931068348
agents_lang_caps_test.py 耗时 2.2s（退出码 0）

############ agents_lang_handoff_test.py ############
[门禁·观察] agents_lang_handoff_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-handoff-9sfsyau2  ino=844424931068365
    [+] [dir] root-tmp:xlly-lang-handoff-dev-oofcztfo  ino=562949954357713
agents_lang_handoff_test.py 耗时 14.1s（退出码 0）

############ agents_lang_discovery_test.py ############
[门禁·观察] agents_lang_discovery_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-discovery-dev-9ryy16_w  ino=562949954357815
    [+] [dir] root-tmp:xlly-lang-discovery-rxbbx385  ino=1407374884489708
agents_lang_discovery_test.py 耗时 10.9s（退出码 0）

############ fleet_view_test.py ############
[门禁·观察] fleet_view_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-dev-rtgn7ab4  ino=562949954357844
    [+] [dir] root-tmp:xlly-fleet-tl9dnm_y  ino=844424931068495
fleet_view_test.py 耗时 3.9s（退出码 0）

############ model_routing_test.py ############
[门禁·观察] model_routing_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-model-o6coumwc  ino=1125899907779213
    [+] [dir] root-tmp:xlly_model_routing_hpayec23  ino=844424931068535
model_routing_test.py 耗时 1.5s（退出码 0）

############ tool_schema_lean_test.py ############
[门禁·观察] tool_schema_lean_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_lean_jljku8kh  ino=1407374884489859
tool_schema_lean_test.py 耗时 0.9s（退出码 0）

############ config_knobs_test.py ############
[门禁·观察] config_knobs_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgknobs-psrfqr_k  ino=2251799814621848
config_knobs_test.py 耗时 0.9s（退出码 0）

############ llm_retry_test.py ############
llm_retry_test.py 耗时 0.8s（退出码 0）

############ llm_stats_test.py ############
[门禁·观察] llm_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmst-5fnzp28s  ino=844424931068570
llm_stats_test.py 耗时 0.5s（退出码 0）

############ llm_degraded_chain_test.py ############
[门禁·观察] llm_degraded_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-chainv-qm98bhbm  ino=844424931068574
llm_degraded_chain_test.py 耗时 0.2s（退出码 0）

############ llm_events_test.py ############
[门禁·观察] llm_events_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmev-rq22zzq_  ino=844424931068578
llm_events_test.py 耗时 0.5s（退出码 0）

############ fleet_readiness_test.py ############
[门禁·观察] fleet_readiness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-5fcv319g  ino=844424931068582
fleet_readiness_test.py 耗时 0.4s（退出码 0）

############ fleet_degrade_test.py ############
[门禁·观察] fleet_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fdeg-i26780dd  ino=844424931068586
fleet_degrade_test.py 耗时 0.5s（退出码 0）

############ tool_metrics_test.py ############
[门禁·观察] tool_metrics_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tmet-lpyni1wb  ino=844424931068590
tool_metrics_test.py 耗时 0.8s（退出码 0）

############ tool_seq_timeout_test.py ############
[门禁·观察] tool_seq_timeout_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tseq-fh37b1s9  ino=844424931068596
tool_seq_timeout_test.py 耗时 0.8s（退出码 0）

############ tool_inflight_test.py ############
[门禁·观察] tool_inflight_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tif-ufwzippg  ino=844424931068602
tool_inflight_test.py 耗时 1.5s（退出码 0）

############ tool_repeats_test.py ############
[门禁·观察] tool_repeats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rep-wbeoh8u5  ino=844424931068608
tool_repeats_test.py 耗时 0.9s（退出码 0）

############ parallel_batch_test.py ############
[门禁·观察] parallel_batch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-batch-3ttcdl21  ino=844424931068614
parallel_batch_test.py 耗时 1.0s（退出码 0）

############ runtime_reset_test.py ############
[门禁·观察] runtime_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rr-84rd7woe  ino=844424931068622
runtime_reset_test.py 耗时 0.2s（退出码 0）

############ tui_pending_turn_test.py ############
[门禁·观察] tui_pending_turn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tpend-aw8_h3ez  ino=844424931068630
tui_pending_turn_test.py 耗时 0.3s（退出码 0）

############ apply_patch_test.py ############
[门禁·观察] apply_patch_test.py 临时根新增 9 项（其中同名重建 0）
    [+] [dir] root-tmp:ap-bad-b3m2t4gc  ino=281474977647337
    [+] [dir] root-tmp:ap-crlf-b0j7j7rj  ino=281474977647346
    [+] [dir] root-tmp:ap-dry-aow4xyb2  ino=844424931068644
    [+] [dir] root-tmp:ap-mod-bzffv01c  ino=562949954357979
    [+] [dir] root-tmp:ap-multi-gxbpcgp8  ino=844424931068637
    [+] [dir] root-tmp:ap-path-opslha7g  ino=281474977647345
    [+] [dir] root-tmp:ap-tool-7zfvv3d3  ino=281474977647350
    [+] [dir] root-tmp:ap-tx-036de9el  ino=281474977647341
    [+] [dir] root-tmp:xlly-ap-e9tc6lru  ino=844424931068634
apply_patch_test.py 耗时 0.9s（退出码 0）

############ memory_autorecall_test.py ############
[门禁·观察] memory_autorecall_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-arc-q1zgp58a  ino=844424931068664
    [+] [dir] root-tmp:xlly-arc-root-16yrtgw2  ino=281474977647369
    [+] [dir] root-tmp:xlly-arc-root-4yhj5ski  ino=4503599628307199
    [+] [dir] root-tmp:xlly-arc-root-70sywoyk  ino=281474977647357
    [+] [dir] root-tmp:xlly-arc-root-b28yl4yh  ino=281474977647374
    [+] [dir] root-tmp:xlly-arc-root-b7s0sb5i  ino=3377699721464577
memory_autorecall_test.py 耗时 2.3s（退出码 0）

############ repo_map_test.py ############
[门禁·观察] repo_map_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rmap-f-6zaogk4o  ino=281474977647392
    [+] [dir] root-tmp:rmap-fhjlgxhh  ino=562949954358021
    [+] [dir] root-tmp:rmap-l-hz96lwkq  ino=281474977647413
    [+] [dir] root-tmp:rmap-t-9ukod5q5  ino=281474977647439
    [+] [dir] root-tmp:xlly-rmap-r00wcpye  ino=1125899907779332
repo_map_test.py 耗时 1.1s（退出码 0）

############ git_snapshot_test.py ############
[门禁·观察] git_snapshot_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gsnap-c9j31e26  ino=281474977647602
    [+] [dir] root-tmp:gsnap-plain-r9ygvgj0  ino=844424931068892
    [+] [dir] root-tmp:gsnap-szfknzpd  ino=281474977647461
    [+] [dir] root-tmp:gsnap-xcrnhqnn  ino=562949954358192
    [+] [dir] root-tmp:gsnap-zv42yz0p  ino=1407374884490122
    [+] [dir] root-tmp:xlly-gsnap-kouxq44p  ino=562949954358116
git_snapshot_test.py 耗时 4.3s（退出码 0）

############ verify_change_test.py ############
[门禁·观察] verify_change_test.py 临时根新增 11 项（其中同名重建 0）
    [+] [dir] root-tmp:vchg-33e0f8kw  ino=281474977647660
    [+] [dir] root-tmp:vchg-ak56fesl  ino=281474977647648
    [+] [dir] root-tmp:vchg-hc_o24bw  ino=281474977647657
    [+] [dir] root-tmp:vchg-k2e4v8wl  ino=281474977647667
    [+] [dir] root-tmp:vchg-lpb84b5s  ino=281474977647663
    [+] [dir] root-tmp:vchg-mk-fm8zywtf  ino=281474977647655
    [+] [dir] root-tmp:vchg-none-boxdp8u6  ino=281474977647666
    [+] [dir] root-tmp:vchg-npm-c04bas3i  ino=281474977647651
    [+] [dir] root-tmp:vchg-plain-1odjxjpd  ino=562949954358302
    [+] [dir] root-tmp:vchg-py-n2xilq9w  ino=281474977647653
    [+] [dir] root-tmp:xlly-vchg-o7nxu2uy  ino=844424931068946
verify_change_test.py 耗时 6.1s（退出码 0）

############ code_symbols_test.py ############
[门禁·观察] code_symbols_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:csym-g-24iom77a  ino=281474977647710
    [+] [dir] root-tmp:csym-l-n971fbtx  ino=281474977647702
    [+] [dir] root-tmp:csym-m-oxe1tuyd  ino=281474977647704
    [+] [dir] root-tmp:csym-r6vyaekm  ino=281474977647676
    [+] [dir] root-tmp:csym-s-f6abr05z  ino=281474977647689
    [+] [dir] root-tmp:xlly-csym-o3d_rw78  ino=562949954358331
code_symbols_test.py 耗时 1.0s（退出码 0）

############ read_symbol_test.py ############
[门禁·观察] read_symbol_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rsym-c-nj920ldz  ino=281474977647733
    [+] [dir] root-tmp:rsym-js-p34_84eg  ino=281474977647731
    [+] [dir] root-tmp:rsym-l-lkf_sykv  ino=281474977647737
    [+] [dir] root-tmp:rsym-py-ib1f_5_n  ino=281474977647729
    [+] [dir] root-tmp:xlly-rsym-w00k55d_  ino=562949954358384
read_symbol_test.py 耗时 0.7s（退出码 0）

############ find_symbol_test.py ############
[门禁·观察] find_symbol_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:fsym-f-c6l53282  ino=281474977647755
    [+] [dir] root-tmp:fsym-l-yp7l8ryk  ino=281474977647765
    [+] [dir] root-tmp:fsym-n-1u7mafvm  ino=281474977647771
    [+] [dir] root-tmp:fsym-q_d0_gbs  ino=281474977647745
    [+] [dir] root-tmp:fsym-t-t8el2fxb  ino=281474977647778
    [+] [dir] root-tmp:xlly-fsym-ku6st9wk  ino=562949954358400
find_symbol_test.py 耗时 0.9s（退出码 0）

############ run_single_test_test.py ############
[门禁·观察] run_single_test_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:rsingle-p-6smlt_a0  ino=281474977647789
    [+] [dir] root-tmp:rsingle-p-qyfu0u9z  ino=281474977647799
    [+] [dir] root-tmp:rsingle-r-as1hf9wu  ino=281474977647808
    [+] [dir] root-tmp:rsingle-r-yi5kmnck  ino=281474977647796
    [+] [dir] root-tmp:rsingle-u-21xk_una  ino=281474977647793
    [+] [dir] root-tmp:xlly-rsingle-7brlwh8w  ino=562949954358444
run_single_test_test.py 耗时 0.8s（退出码 0），含 skip 标记

############ review_change_test.py ############
[门禁·观察] review_change_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:rvw-ajkmz8qv  ino=562949954358518
    [+] [dir] root-tmp:rvw-c4_fb_50  ino=562949954358554
    [+] [dir] root-tmp:rvw-hzfp1co6  ino=281474977648014
    [+] [dir] root-tmp:rvw-plain-0xs0gwjl  ino=562949954358504
    [+] [dir] root-tmp:rvw-rj6jy1_h  ino=281474977647812
    [+] [dir] root-tmp:rvw-wcri6snp  ino=1407374884490577
    [+] [dir] root-tmp:xlly-rvw-vz2sin6i  ino=562949954358467
review_change_test.py 耗时 4.8s（退出码 0）

############ context_pack_test.py ############
[门禁·观察] context_pack_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:cpk-l-jl2y23_a  ino=281474977648078
    [+] [dir] root-tmp:cpk-m-925wu3zv  ino=281474977648071
    [+] [dir] root-tmp:cpk-rlotewhp  ino=562949954358720
    [+] [dir] root-tmp:cpk-t-v9enii1a  ino=281474977648092
    [+] [dir] root-tmp:xlly-cpk-0qxo9bsd  ino=844424931069362
context_pack_test.py 耗时 0.8s（退出码 0）

############ read_lines_test.py ############
[门禁·观察] read_lines_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rl-2x__mwzh  ino=281474977648100
    [+] [dir] root-tmp:rl-e-l7q6wm9g  ino=281474977648106
    [+] [dir] root-tmp:rl-s-aixw5pr8  ino=281474977648102
    [+] [dir] root-tmp:rl-t-_025q1uq  ino=281474977648113
    [+] [dir] root-tmp:xlly-rl-2dz_xide  ino=562949954358755
read_lines_test.py 耗时 0.7s（退出码 0）

############ mcp_client_test.py ############
[门禁·观察] mcp_client_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-1dxi_lc7  ino=281474977648123
    [+] [dir] root-tmp:mcpsrv-byprn8nr  ino=281474977648119
    [+] [dir] root-tmp:mcpsrv-crruumxe  ino=281474977648121
    [+] [dir] root-tmp:mcpsrv-oujf82p8  ino=281474977648125
    [+] [dir] root-tmp:mcpsrv-rkmqy_tp  ino=281474977648127
    [+] [dir] root-tmp:xlly-mcpcli-uv70zwfo  ino=562949954358771
mcp_client_test.py 耗时 1.6s（退出码 0）

############ mcp_allowlist_test.py ############
[门禁·观察] mcp_allowlist_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcpal-94dh58e5  ino=562949954358785
mcp_allowlist_test.py 耗时 1.3s（退出码 0）

############ mcp_reconnect_test.py ############
[门禁·观察] mcp_reconnect_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcprc-srv-pc68tq8r  ino=281474977648147
    [+] [dir] root-tmp:mcprc-srv-zpm70b3r  ino=281474977648143
    [+] [dir] root-tmp:mcprc-st-5oodxkrd  ino=281474977648142
    [+] [dir] root-tmp:mcprc-st2-2huh0svq  ino=281474977648146
    [+] [dir] root-tmp:xlly-mcprc-oullwijc  ino=562949954358794
mcp_reconnect_test.py 耗时 0.5s（退出码 0）

############ mcp_observability_test.py ############
[门禁·观察] mcp_observability_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-6cf6kr41  ino=281474977648154
    [+] [dir] root-tmp:xlly-mcpobs-hw2lmtbp  ino=562949954358806
mcp_observability_test.py 耗时 0.6s（退出码 0）

############ mcp_resources_test.py ############
[门禁·观察] mcp_resources_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpres-2zooh65m  ino=281474977648160
    [+] [dir] root-tmp:mcpres-ugfifpv0  ino=281474977648162
    [+] [dir] root-tmp:mcpres-x4t72rus  ino=281474977648164
    [+] [dir] root-tmp:xlly-mcpres-pzeuur4_  ino=562949954358812
mcp_resources_test.py 耗时 0.4s（退出码 0）

############ mcp_prompts_test.py ############
[门禁·观察] mcp_prompts_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppr-bjtwn5wz  ino=281474977648170
    [+] [dir] root-tmp:mcppr-bvv5uen9  ino=281474977648172
    [+] [dir] root-tmp:xlly-mcppr-ekac0t9v  ino=562949954358822
mcp_prompts_test.py 耗时 0.4s（退出码 0）

############ mcp_project_config_test.py ############
[门禁·观察] mcp_project_config_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppj-h9mlirtr  ino=281474977648189
    [+] [dir] root-tmp:mcppj-proj-bj050btz  ino=281474977648181
    [+] [dir] root-tmp:mcppj-proj-kpf1p3su  ino=281474977648187
    [+] [dir] root-tmp:mcppj-proj-nmfjp39q  ino=281474977648185
    [+] [dir] root-tmp:xlly-mcppj-nx6mziif  ino=562949954358833
mcp_project_config_test.py 耗时 0.4s（退出码 0）

############ mcp_content_types_test.py ############
[门禁·观察] mcp_content_types_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpct-98sdz5ft  ino=281474977648195
    [+] [dir] root-tmp:xlly-mcpct-axptfcu_  ino=562949954358847
mcp_content_types_test.py 耗时 0.3s（退出码 0）

############ mcp_image_save_test.py ############
[门禁·观察] mcp_image_save_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpimg-srv-mhauzqot  ino=281474977648209
    [+] [dir] root-tmp:xlly-mcpimg-fz82fzsk  ino=562949954358858
mcp_image_save_test.py 耗时 0.3s（退出码 0）

############ skill_catalog_test.py ############
[门禁·观察] skill_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-skc-30u962up  ino=562949954358868
skill_catalog_test.py 耗时 0.7s（退出码 0）

############ git_diff_test.py ############
[门禁·观察] git_diff_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gdiff-dr7hcnri  ino=1125899907780298
    [+] [dir] root-tmp:gdiff-mp9y6rdv  ino=1125899907780346
    [+] [dir] root-tmp:gdiff-plain-yd9c_7dy  ino=1125899907780390
    [+] [dir] root-tmp:gdiff-spkuzaas  ino=281474977648247
    [+] [dir] root-tmp:gdiff-vieim93_  ino=281474977648443
    [+] [dir] root-tmp:gdiff-yk7zsej8  ino=562949954358935
    [+] [dir] root-tmp:xlly-gdiff-_otcwb67  ino=1407374884490843
git_diff_test.py 耗时 4.5s（退出码 0）

############ git_log_test.py ############
[门禁·观察] git_log_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:glog-45mwn2y9  ino=1125899907780577
    [+] [dir] root-tmp:glog-5da1y007  ino=281474977648798
    [+] [dir] root-tmp:glog-_kuwcwtk  ino=1125899907780505
    [+] [dir] root-tmp:glog-empty-_fv689_t  ino=1125899907780729
    [+] [dir] root-tmp:glog-fj2iz8us  ino=562949954359143
    [+] [dir] root-tmp:glog-plain-wx9i6b42  ino=281474977648792
    [+] [dir] root-tmp:xlly-glog-0dh2rftt  ino=1407374884491104
git_log_test.py 耗时 8.9s（退出码 0）

############ git_blame_test.py ############
[门禁·观察] git_blame_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gblame-4jeyyzl6  ino=1125899907780854
    [+] [dir] root-tmp:gblame-cyxou2uj  ino=281474977649008
    [+] [dir] root-tmp:gblame-ky3diqv1  ino=1125899907780903
    [+] [dir] root-tmp:gblame-plain-8panwckl  ino=1125899907780963
    [+] [dir] root-tmp:gblame-vt7ypa9t  ino=844424931070159
    [+] [dir] root-tmp:xlly-gblame-8cjli3i_  ino=1407374884491460
git_blame_test.py 耗时 3.9s（退出码 0）

############ git_show_test.py ############
[门禁·观察] git_show_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gshow-empty-b97_w3mz  ino=1125899907781181
    [+] [dir] root-tmp:gshow-gi9695p8  ino=281474977649253
    [+] [dir] root-tmp:gshow-plain-ztp5pj6e  ino=281474977649247
    [+] [dir] root-tmp:gshow-q_h2u_0p  ino=1125899907781125
    [+] [dir] root-tmp:gshow-xjpjsaur  ino=1125899907781064
    [+] [dir] root-tmp:gshow-xlap45hn  ino=844424931070369
    [+] [dir] root-tmp:xlly-gshow-4qnxb43v  ino=1407374884491670
git_show_test.py 耗时 5.3s（退出码 0）

############ mcp_server_requests_test.py ############
[门禁·观察] mcp_server_requests_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsr-493fsho9  ino=281474977649310
    [+] [dir] root-tmp:mcpsr-cmyfcodc  ino=281474977649308
    [+] [dir] root-tmp:mcpsr-l4n7eg1i  ino=281474977649306
    [+] [dir] root-tmp:mcpsr-sj1udpne  ino=281474977649312
    [+] [dir] root-tmp:xlly-mcpsr-nrir_dvj  ino=1407374884491915
mcp_server_requests_test.py 耗时 0.4s（退出码 0）

############ budget_status_test.py ############
[门禁·观察] budget_status_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-bud-0pgdmock  ino=562949954359970
budget_status_test.py 耗时 0.9s（退出码 0）

############ llm_cache_stats_test.py ############
[门禁·观察] llm_cache_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmc-xwbaxg2b  ino=562949954359977
llm_cache_stats_test.py 耗时 0.5s（退出码 0）

############ session_search_tool_test.py ############
[门禁·观察] session_search_tool_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sse-vqib7kyt  ino=844424931070640
session_search_tool_test.py 耗时 0.7s（退出码 0）

############ session_search_surfaces_test.py ############
[门禁·观察] session_search_surfaces_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssapi-jehjavim  ino=562949954359996
session_search_surfaces_test.py 耗时 0.2s（退出码 0）

############ session_search_rank_test.py ############
[门禁·观察] session_search_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssrank-_eofwdd8  ino=562949954360002
session_search_rank_test.py 耗时 0.2s（退出码 0）

############ session_fork_test.py ############
[门禁·观察] session_fork_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fork-cnhxfh99  ino=562949954360014
session_fork_test.py 耗时 0.7s（退出码 0）

############ lineage_tree_skills_stats_test.py ############
[门禁·观察] lineage_tree_skills_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tree-m68hdl6_  ino=1125899907781333
lineage_tree_skills_stats_test.py 耗时 1.0s（退出码 0）

############ workspace_preview_test.py ############
[门禁·观察] workspace_preview_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-6ok1pprb  ino=281474977649402
    [+] [dir] root-tmp:ws-lb2g0dkr  ino=281474977649407
    [+] [dir] root-tmp:ws-nww9lsqb  ino=281474977649404
    [+] [dir] root-tmp:xlly-preview-e2ijhc70  ino=1125899907781352
workspace_preview_test.py 耗时 0.2s（退出码 0）

############ openai_bridge_test.py ############
[门禁·观察] openai_bridge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-oai-xg57519m  ino=562949954360065
openai_bridge_test.py 耗时 0.3s（退出码 0）

############ workspace_scoped_sessions_test.py ############
[门禁·观察] workspace_scoped_sessions_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ws-ojvp98su  ino=562949954360070
workspace_scoped_sessions_test.py 耗时 0.3s（退出码 0）

############ workspace_files_test.py ############
[门禁·观察] workspace_files_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:wsfiles-rmcsr1jd  ino=281474977649429
    [+] [dir] root-tmp:xlly-files-9dswyuib  ino=1125899907781389
workspace_files_test.py 耗时 0.3s（退出码 0）

############ dsh_cmds_test.py ############
[门禁·观察] dsh_cmds_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:dsh-cmds-data-irgm_8s8  ino=281474977649439
    [+] [dir] root-tmp:dsh-cmds-moemmfdk  ino=562949954360094
    [+] [dir] root-tmp:dsh-exp-rmz2u7e2  ino=1970324837913386
dsh_cmds_test.py 耗时 0.7s（退出码 0）

############ tui_dsh_sidebar_test.py ############
[门禁·观察] tui_dsh_sidebar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tui-dsh-rpq3o1fm  ino=562949954360115
tui_dsh_sidebar_test.py 耗时 0.4s（退出码 0）

############ mode_stop_cli_test.py ############
[门禁·观察] mode_stop_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modestop_cstlpvz8  ino=562949954360122
mode_stop_cli_test.py 耗时 0.3s（退出码 0）

############ tool_timeout_test.py ############
tool_timeout_test.py 耗时 0.7s（退出码 0）

############ steer_lifecycle_test.py ############
[门禁·观察] steer_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-steer-pj88e8m8  ino=844424931070782
steer_lifecycle_test.py 耗时 1.3s（退出码 0）

############ vault_cli_test.py ############
[门禁·观察] vault_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vault-qwhynu6n  ino=1125899907781446
vault_cli_test.py 耗时 0.7s（退出码 0）

############ vault_aead_test.py ############
[门禁·观察] vault_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vaead-i1c4f3qh  ino=562949954360152
vault_aead_test.py 耗时 1.3s（退出码 0）

############ trace_cli_test.py ############
[门禁·观察] trace_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-trace-ctntbka1  ino=562949954360156
trace_cli_test.py 耗时 0.2s（退出码 0）

############ audit_cli_test.py ############
[门禁·观察] audit_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-auditcli-_eje6h4v  ino=562949954360163
audit_cli_test.py 耗时 98.8s（退出码 0）

############ knowledge_test.py ############
[门禁·观察] knowledge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-kb-d4mxiv9i  ino=562949954360169
knowledge_test.py 耗时 0.8s（退出码 0）

############ rerank_test.py ############
rerank_test.py 耗时 0.1s（退出码 0）

############ no_work_gate_test.py ############
[门禁·观察] no_work_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-nowork-jplvkg2x  ino=562949954360176
no_work_gate_test.py 耗时 3.0s（退出码 0）

############ token_budget_test.py ############
[门禁·观察] token_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tokbudget-pe_ppnt5  ino=1125899907781498
token_budget_test.py 耗时 2.5s（退出码 0）

############ turn_context_test.py ############
turn_context_test.py 耗时 0.2s（退出码 0）

############ arch_port_multi_test.py ############
[门禁·观察] arch_port_multi_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:port-multi-5zz_bpx3  ino=281474977649569
    [+] [dir] root-tmp:xlly_port_multi_h8lzqzvf  ino=1125899907781521
arch_port_multi_test.py 耗时 1.8s（退出码 0）

############ sync_rule_extras_test.py ############
[门禁·观察] sync_rule_extras_test.py 临时根新增 8 项（其中同名重建 0）
    [+] [dir] root-tmp:rule-a-olpjgk_n  ino=281474977649579
    [+] [dir] root-tmp:rule-b-bslu4c9e  ino=281474977649581
    [+] [dir] root-tmp:rule-c-yxuwhmpq  ino=281474977649583
    [+] [dir] root-tmp:rule-d-7uc_6ra6  ino=281474977649585
    [+] [dir] root-tmp:rule-e-gltmtt2o  ino=281474977649589
    [+] [dir] root-tmp:rule-junk-c3zwljde  ino=281474977649590
    [+] [dir] root-tmp:rule-ws-332neaah  ino=562949954360227
    [+] [dir] root-tmp:tmpu1h2nqjw  ino=281474977649578
sync_rule_extras_test.py 耗时 0.4s（退出码 0）

############ health_cross_device_test.py ############
health_cross_device_test.py 耗时 2.9s（退出码 0）

############ quickstart_plan_test.py ############
quickstart_plan_test.py 耗时 0.4s（退出码 0）

############ dual_health_test.py ############
dual_health_test.py 耗时 3.6s（退出码 0）

############ startup_bench_test.py ############
startup_bench_test.py 耗时 0.5s（退出码 0）

############ static_scan_guard_test.py ############
[门禁·观察] static_scan_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-badpy-x130mhys  ino=844424931070905
    [+] [dir] root-tmp:xlly-ssa-3itb0v8u  ino=1407374884492215
static_scan_guard_test.py 耗时 127.4s（退出码 0）

############ code_budget_test.py ############
[门禁·观察] code_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cov-g4gj69_q  ino=844424931070907
code_budget_test.py 耗时 10.8s（退出码 0）

############ quality_gate_test.py ############
quality_gate_test.py 耗时 0.1s（退出码 0），含 skip 标记

############ arch_menu_test.py ############
arch_menu_test.py 耗时 0.7s（退出码 0）

############ cost_digest_test.py ############
[门禁·观察] cost_digest_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:digest-bg_e66kp  ino=844424931071021
    [+] [dir] root-tmp:digest-fp-fb5ptthl  ino=1688849861202986
cost_digest_test.py 耗时 4.5s（退出码 0）

############ arch_cli_test.py ############
[门禁·观察] arch_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_cli_5poidvey  ino=844424931071023
arch_cli_test.py 耗时 10.5s（退出码 0）

############ subagent_parity_test.py ############
[门禁·观察] subagent_parity_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_parity_inw4pmy8  ino=1407374884492341
subagent_parity_test.py 耗时 2.0s（退出码 0）

############ subagent_lease_test.py ############
subagent_lease_test.py 耗时 1.6s（退出码 0）

############ router_test.py ############
router_test.py 耗时 0.6s（退出码 0）

############ permission_gate_test.py ############
permission_gate_test.py 耗时 0.5s（退出码 0）

############ permission_goal_autopilot_test.py ############
[门禁·观察] permission_goal_autopilot_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xllygoal-out-odwyicd3  ino=2814749768045643
    [+] [dir] root-tmp:xllygoal-sb-btpcqfu3  ino=3940649674888266
permission_goal_autopilot_test.py 耗时 0.2s（退出码 0）

############ self_git_pull_result_test.py ############
[门禁·观察] self_git_pull_result_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllygitpull-case-_2u7gypj  ino=4503599628309601
self_git_pull_result_test.py 耗时 0.1s（退出码 0）

############ auto_approve_security_test.py ############
[门禁·观察] auto_approve_security_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaasec-vmrexozo  ino=844424931071077
auto_approve_security_test.py 耗时 0.1s（退出码 0）

############ color_block_test.py ############
color_block_test.py 耗时 0.2s（退出码 0）

############ shell_dialect_test.py ############
[门禁·观察] shell_dialect_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [file] root-tmp:xlly_ps_012eaa47.ps1  ino=844424931071081
    [+] [file] root-tmp:xlly_ps_3b265ebd.ps1  ino=844424931071082
    [+] [file] root-tmp:xlly_ps_769e75fe.ps1  ino=1125899907781739
shell_dialect_test.py 耗时 1.5s（退出码 0）

############ syntax_test.py ############
syntax_test.py 耗时 0.1s（退出码 0）

############ highlight_test.py ############
highlight_test.py 耗时 0.2s（退出码 0）

############ wrap_test.py ############
wrap_test.py 耗时 0.1s（退出码 0）

############ table_kv_test.py ############
table_kv_test.py 耗时 0.1s（退出码 0）

############ table_align_test.py ############
table_align_test.py 耗时 0.1s（退出码 0）

############ think_box_test.py ############
think_box_test.py 耗时 0.3s（退出码 0）

############ render_bug_test.py ############
render_bug_test.py 耗时 0.2s（退出码 0）

############ render_refactor_test.py ############
render_refactor_test.py 耗时 0.1s（退出码 0）

############ render_width_test.py ############
render_width_test.py 耗时 1.0s（退出码 0）

############ data_root_test.py ############
[门禁·观察] data_root_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllydatarootthu8gjn7  ino=1970324837913708
data_root_test.py 耗时 0.8s（退出码 0）

############ events_db_test.py ############
[门禁·观察] events_db_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyedb2-5p6odhdf  ino=562949954360443
    [+] [dir] root-tmp:xllyedbtest-392twhzv  ino=1125899907781748
events_db_test.py 耗时 0.4s（退出码 0）

############ events_filter_test.py ############
events_filter_test.py 耗时 0.2s（退出码 0）

############ events_semantic_test.py ############
events_semantic_test.py 耗时 0.1s（退出码 0）

############ events_proactive_test.py ############
events_proactive_test.py 耗时 0.2s（退出码 0）

############ proactive_channel_test.py ############
[门禁·观察] proactive_channel_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-pch-env-92lof5fa  ino=844424931071116
    [+] [dir] root-tmp:xlly-pch-env-_e4yurry  ino=562949954360463
    [+] [dir] root-tmp:xlly-pch-env-_ko9szpl  ino=562949954360447
    [+] [dir] root-tmp:xlly-pch-env-f4qvciv5  ino=562949954360454
    [+] [dir] root-tmp:xlly-pch-env-l3lvd3mv  ino=844424931071111
    [+] [dir] root-tmp:xlly-pch-uxnv8wih  ino=3940649674888314
proactive_channel_test.py 耗时 2.5s（退出码 0）

############ proactive_outbox_api_test.py ############
[门禁·观察] proactive_outbox_api_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-pobx-9_2tij5f  ino=1688849861203086
    [+] [dir] root-tmp:xlly-pobx-env-_t8b0caf  ino=844424931071124
    [+] [dir] root-tmp:xlly-pobx-env-idilrwo9  ino=562949954360477
    [+] [dir] root-tmp:xlly-pobx-env-u65hmqtr  ino=562949954360467
proactive_outbox_api_test.py 耗时 1.9s（退出码 0）

############ proactive_webhook_test.py ############
proactive_webhook_test.py 耗时 4.3s（退出码 0）

############ proactive_stats_test.py ############
proactive_stats_test.py 耗时 0.5s（退出码 0）

############ proactive_decisions_test.py ############
proactive_decisions_test.py 耗时 0.5s（退出码 0）

############ sqlite_conn_test.py ############
[门禁·观察] sqlite_conn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllysqc-f8n463h3  ino=3377699721467035
sqlite_conn_test.py 耗时 0.4s（退出码 0）

############ routes_smoke_test.py ############
routes_smoke_test.py 耗时 3.5s（退出码 0）

############ status_runtime_test.py ############
status_runtime_test.py 耗时 1.0s（退出码 0）

############ trace_spans_test.py ############
[门禁·观察] trace_spans_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tracespans-n6dlb4y6  ino=5629499535152290
    [+] [dir] root-tmp:xlly-tsfiles-7963w62u  ino=1125899907781805
trace_spans_test.py 耗时 0.8s（退出码 0）

############ trace_stats_detail_test.py ############
[门禁·观察] trace_stats_detail_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tstats-eqg1li1n  ino=1125899907781811
trace_stats_detail_test.py 耗时 0.3s（退出码 0）

############ session_count_cache_test.py ############
[门禁·观察] session_count_cache_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllycnt-nd6hnlqa  ino=1125899907781818
session_count_cache_test.py 耗时 0.4s（退出码 0）

############ session_search_test.py ############
[门禁·观察] session_search_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesssearch-t2v2fiwn  ino=1688849861203137
session_search_test.py 耗时 0.7s（退出码 0）

############ rag_conn_test.py ############
[门禁·观察] rag_conn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyrag-ueapwdin  ino=1688849861203151
rag_conn_test.py 耗时 0.4s（退出码 0）

############ upload_surface_test.py ############
upload_surface_test.py 耗时 2.0s（退出码 0）

############ wal_checkpoint_test.py ############
[门禁·观察] wal_checkpoint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllywal-6g1exbyj  ino=1970324837913818
wal_checkpoint_test.py 耗时 0.3s（退出码 0）

############ logger_handle_test.py ############
[门禁·观察] logger_handle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyloghandle-nqznq5yw  ino=1970324837913825
logger_handle_test.py 耗时 0.5s（退出码 0）

############ models_catalog_once_test.py ############
[门禁·观察] models_catalog_once_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllymc-47qelj_8  ino=1125899907781865
models_catalog_once_test.py 耗时 0.2s（退出码 0）

############ power_mapping_test.py ############
power_mapping_test.py 耗时 0.2s（退出码 0）

############ event_bus_backpressure_test.py ############
[门禁·观察] event_bus_backpressure_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllybus-eof11nuv  ino=1125899907781870
event_bus_backpressure_test.py 耗时 7.7s（退出码 0）

############ token_meta_test.py ############
[门禁·观察] token_meta_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tokmeta__exlfz8i  ino=1688849861203187
token_meta_test.py 耗时 4.6s（退出码 0）

############ test_tui_monitor.py ############
test_tui_monitor.py 耗时 0.7s（退出码 0）

############ test_task_graph.py ############
test_task_graph.py 耗时 0.8s（退出码 0）

############ test_event_bus.py ############
[门禁·观察] test_event_bus.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-eventbus-ib_8pbr3  ino=37436171903456506
test_event_bus.py 耗时 0.6s（退出码 0）

############ test_core_contract.py ############
test_core_contract.py 耗时 0.2s（退出码 0）

############ test_superagent_runtime.py ############
[门禁·观察] test_superagent_runtime.py 临时根新增 19 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sr-close-ypzpyqbw  ino=844424931071296
    [+] [dir] root-tmp:xlly-sr-snap-56qldxz5  ino=1125899907781949
    [+] [dir] root-tmp:xlly-sr-snap-82caz_87  ino=4785074605020440
    [+] [dir] root-tmp:xlly-sr-snap-_rdojnyn  ino=844424931071290
    [+] [dir] root-tmp:xlly-sr-snap-a8o508vb  ino=844424931071259
    [+] [dir] root-tmp:xlly-sr-snap-avcl3s_a  ino=562949954360628
    [+] [dir] root-tmp:xlly-sr-snap-cx98_sqj  ino=562949954360575
    [+] [dir] root-tmp:xlly-sr-snap-j5nxldoh  ino=1125899907781936
    [+] [dir] root-tmp:xlly-sr-snap-jmstym8u  ino=1407374884492572
    [+] [dir] root-tmp:xlly-sr-snap-mm2wnlqi  ino=562949954360616
    [+] [dir] root-tmp:xlly-sr-snap-o866wwq0  ino=562949954360641
    [+] [dir] root-tmp:xlly-sr-snap-p6_jc4eu  ino=562949954360649
    [+] [dir] root-tmp:xlly-sr-snap-ro_bwj1x  ino=844424931071268
    [+] [dir] root-tmp:xlly-sr-snap-ryw_i9ry  ino=1970324837913889
    [+] [dir] root-tmp:xlly-sr-snap-wed741q6  ino=1125899907781943
    [+] [dir] root-tmp:xlly-sr-snap-xxved8sn  ino=562949954360621
    [+] [dir] root-tmp:xlly-sr-snapdir-ywscwoh2  ino=844424931071304
    [+] [dir] root-tmp:xlly-sr-tool-v03l2e_4  ino=2533274791335209
    [+] [dir] root-tmp:xlly-superagent-q9l32cvp  ino=3096224744756475
test_superagent_runtime.py 耗时 11.7s（退出码 0）

############ superagent_tui_test.py ############
[门禁·观察] superagent_tui_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [file] root-tmp:xlly_superagent_39104.txt  ino=844424931071313
superagent_tui_test.py 耗时 1.9s（退出码 0）

############ superagent_quit_stop_test.py ############
superagent_quit_stop_test.py 耗时 0.5s（退出码 0）

############ test_session_manager.py ############
[门禁·观察] test_session_manager.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sm-root-r6murn1k  ino=2533274791335244
test_session_manager.py 耗时 2.7s（退出码 0）

############ concurrency_soak_test.py ############
concurrency_soak_test.py 耗时 1.9s（退出码 0）

############ test_superagent_http.py ############
[门禁·观察] test_superagent_http.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sa-http-w510788e  ino=10414574139233613
test_superagent_http.py 耗时 1.8s（退出码 0）

############ task_honesty_test.py ############
[门禁·观察] task_honesty_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_q_reload_q1eorack  ino=5066549581731163
    [+] [dir] root-tmp:xlly_task_honesty_4dotwyv3  ino=4503599628309846
task_honesty_test.py 耗时 5.1s（退出码 0）

############ tool_args_contract_test.py ############
tool_args_contract_test.py 耗时 1.0s（退出码 0）

############ tool_result_honesty_test.py ############
tool_result_honesty_test.py 耗时 0.9s（退出码 0）

############ tools_mobile_honesty_test.py ############
[门禁·观察] tools_mobile_honesty_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mobilehonest_yt89qkii  ino=2533274791335272
tools_mobile_honesty_test.py 耗时 4.6s（退出码 0）

############ tools_security_honesty_test.py ############
tools_security_honesty_test.py 耗时 0.4s（退出码 0）

############ classifier_security_rules_test.py ############
classifier_security_rules_test.py 耗时 0.2s（退出码 0）

############ classifier_sensitive_path_test.py ############
classifier_sensitive_path_test.py 耗时 0.2s（退出码 0）

############ config_tools_redaction_test.py ############
[门禁·观察] config_tools_redaction_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgredact-6limb89e  ino=3940649674888561
config_tools_redaction_test.py 耗时 10.4s（退出码 0）

############ permission_matrix_test.py ############
permission_matrix_test.py 耗时 0.3s（退出码 0）

############ permission_option_semantics_test.py ############
permission_option_semantics_test.py 耗时 1.1s（退出码 0）

############ permission_boundary_notes_test.py ############
permission_boundary_notes_test.py 耗时 0.2s（退出码 0）

############ self_upgrade_test.py ############
self_upgrade_test.py 耗时 0.2s（退出码 0）

############ monitor_no_source_test.py ############
monitor_no_source_test.py 耗时 0.4s（退出码 0）

############ orphan_modules_test.py ############
orphan_modules_test.py 耗时 5.5s（退出码 0）

############ tool_risk_coverage_test.py ############
[门禁·观察] tool_risk_coverage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_l1_risk_xalwjvkw  ino=7036874418705796
tool_risk_coverage_test.py 耗时 0.7s（退出码 0）

############ truncation_single_source_test.py ############
[门禁·观察] truncation_single_source_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tmp2fn8ms_l  ino=1125899907782026
truncation_single_source_test.py 耗时 0.3s（退出码 0）

############ self_upgrade_pending_verify_test.py ############
self_upgrade_pending_verify_test.py 耗时 0.3s（退出码 0）

############ turn_events_test.py ############
turn_events_test.py 耗时 0.4s（退出码 0）

############ plugin_trust_test.py ############
plugin_trust_test.py 耗时 0.4s（退出码 0）

############ subagent_kernel_test.py ############
[门禁·观察] subagent_kernel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-subkernel-aswawizt  ino=4222124651599244
subagent_kernel_test.py 耗时 0.5s（退出码 0）

############ subagent_registry_test.py ############
subagent_registry_test.py 耗时 3.0s（退出码 0）

############ redaction_test.py ############
redaction_test.py 耗时 0.3s（退出码 0）

############ storage_consistency_test.py ############
storage_consistency_test.py 耗时 0.3s（退出码 0）

############ memory_schema_test.py ############
[门禁·观察] memory_schema_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memschema-5uex89aw  ino=3377699721467285
memory_schema_test.py 耗时 4.7s（退出码 0）

############ team_board_test.py ############
team_board_test.py 耗时 2.1s（退出码 0）

############ layering_test.py ############
layering_test.py 耗时 6.2s（退出码 0）

############ files_boundary_test.py ############
[门禁·观察] files_boundary_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-boundary-out-39m3ujsz  ino=8162774325548449
files_boundary_test.py 耗时 0.3s（退出码 0）

############ last_workspace_test.py ############
last_workspace_test.py 耗时 0.2s（退出码 0）

############ sidebar_toggle_test.py ############
sidebar_toggle_test.py 耗时 0.5s（退出码 0）

############ esc_settings_interrupt_test.py ############
esc_settings_interrupt_test.py 耗时 0.7s（退出码 0）

############ tui_i18n_test.py ############
tui_i18n_test.py 耗时 0.2s（退出码 0）

############ tui_settings_split_test.py ############
tui_settings_split_test.py 耗时 0.8s（退出码 0）

############ tui_paste_merge_test.py ############
tui_paste_merge_test.py 耗时 1.1s（退出码 0）

############ tui_ctx_live_test.py ############
tui_ctx_live_test.py 耗时 0.8s（退出码 0）

############ tui_ask_draft_test.py ############
tui_ask_draft_test.py 耗时 1.2s（退出码 0）

############ cli_subcommands_test.py ############
cli_subcommands_test.py 耗时 14.6s（退出码 0）

############ cli_help_snapshot_test.py ############
cli_help_snapshot_test.py 耗时 0.4s（退出码 0）

############ data_backup_test.py ############
data_backup_test.py 耗时 6.0s（退出码 0）

############ autonomy_limits_test.py ############
[门禁·观察] autonomy_limits_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autolimit_4lidb5li  ino=13510798883050912
autonomy_limits_test.py 耗时 4.8s（退出码 0）

############ session_handoff_e2e_test.py ############
[门禁·观察] session_handoff_e2e_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-devA-zj2v1pbd  ino=844424931071475
    [+] [dir] root-tmp:xlly-devB-66rhu7r_  ino=562949954360820
    [+] [dir] root-tmp:xlly-devX-fqdxgium  ino=844424931071473
    [+] [dir] root-tmp:xlly-handoff-djcpakmf  ino=6192449488573898
    [+] [dir] root-tmp:xlly-wire-td7snh5p  ino=562949954360821
session_handoff_e2e_test.py 耗时 0.8s（退出码 0）

############ inflight_tool_checkpoint_test.py ############
inflight_tool_checkpoint_test.py 耗时 2.3s（退出码 0）

############ handoff_security_test.py ############
handoff_security_test.py 耗时 1.0s（退出码 0）

############ lesson_lifecycle_test.py ############
[门禁·观察] lesson_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lesson-lifecycle-40776-1796673023344  ino=2814749768046080
lesson_lifecycle_test.py 耗时 1.7s（退出码 0）

############ dispatch_degrade_test.py ############
[门禁·观察] dispatch_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-dispatch-2vrbwozc  ino=3377699721467393
dispatch_degrade_test.py 耗时 0.2s（退出码 0）

############ win_tools_p0_test.py ############
[门禁·观察] win_tools_p0_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-p0-dao79et_  ino=2251799814624776
win_tools_p0_test.py 耗时 8.7s（退出码 0）

############ budget_forecast_test.py ############
budget_forecast_test.py 耗时 0.2s（退出码 0）

############ check_launchers_test.py ############
check_launchers_test.py 耗时 2.2s（退出码 1）
[!!] check_launchers_test.py 退出码 1
---- check_launchers_test.py stdout 末尾 80/81 行 ----
    test_counterexample_missing_script (__main__.CheckLaunchersTest.test_counterexample_missing_script) ... ok
    test_counterexample_one_version_digit (__main__.CheckLaunchersTest.test_counterexample_one_version_digit) ... ok
    test_counterexample_second_version_source (__main__.CheckLaunchersTest.test_counterexample_second_version_source) ... ok
    test_fixture_all_consistent_is_green (__main__.CheckLaunchersTest.test_fixture_all_consistent_is_green) ... ok
    test_json_output_is_machine_readable (__main__.CheckLaunchersTest.test_json_output_is_machine_readable) ... ok
    test_real_repo_version_positions_agree (__main__.CheckLaunchersTest.test_real_repo_version_positions_agree) ... FAIL
    
    ======================================================================
    FAIL: test_real_repo_version_positions_agree (__main__.CheckLaunchersTest.test_real_repo_version_positions_agree)
    ----------------------------------------------------------------------
    Traceback (most recent call last):
      File "C:\xlly\xlly-portable\xlly-harness\tests\check_launchers_test.py", line 199, in test_real_repo_version_positions_agree
        self.assertEqual(len(values), 1, data["version_positions"])
    AssertionError: 2 != 1 : [{'file': 'xlly-harness/pyproject.toml', 'line': 7, 'value': '0.46.0', 'label': 'packaging/pyproject'}, {'file': 'xlly-harness/xlly_harness/__init__.py', 'line': 1, 'value': '0.46.0', 'label': 'package/__version__'}, {'file': 'README.md', 'line': 5, 'value': '0.45.2', 'label': 'README/当前版本'}, {'file': 'README.md', 'line': 1, 'value': '0.45.2', 'label': 'README/标题'}, {'file': 'docs/status/QUALITY.json', 'line': 2, 'value': '0.45.2', 'label': 'QUALITY.json/version'}]
    
    ----------------------------------------------------------------------
    Ran 7 tests in 1.989s
    
    FAILED (failures=1)
    === XLLY 四端启动器一致性校验 ===
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-bx64wcsn
    版本唯一源：0.45.2
    
    平台      根启动器                路径风格        入口模块
    ------------------------------------------------------------------------------
    windows   启动-Windows.bat         relative,var-rooted xlly_harness.cli.repl
    linux     启动-Linux.sh            relative,var-rooted xlly_harness.cli.repl
    macos     启动-macOS.command       relative,var-rooted xlly_harness.cli.repl
    termux    启动-Termux.sh           relative        xlly_harness.cli.repl
    
    版本位：
      [ok] xlly-harness/pyproject.toml:3                  0.45.2
      [ok] xlly-harness/xlly_harness/__init__.py:1        0.45.2
      [ok] README.md:3                                    0.45.2
      [ok] README.md:1                                    0.45.2
      [!!] docs/status/QUALITY.json:2                     0.45.3
    
    漂移 1 处：
      [!!] docs/status/QUALITY.json:2 QUALITY.json/version = 0.45.3 ≠ 唯一源 0.45.2
    [!!] 结论：不一致（红）
    === XLLY 四端启动器一致性校验 ===
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-udv_oq5t
    版本唯一源：0.45.2
    
    平台      根启动器                路径风格        入口模块
    ------------------------------------------------------------------------------
    windows   启动-Windows.bat         relative,var-rooted xlly_harness.cli.repl
    linux     启动-Linux.sh            relative,var-rooted xlly_harness.cli.repl
    macos     启动-macOS.command       relative,var-rooted xlly_harness.cli.repl
    termux    启动-Termux.sh           relative        xlly_harness.cli.repl
    
    版本位：
      [ok] xlly-harness/pyproject.toml:3                  0.45.2
      [ok] xlly-harness/xlly_harness/__init__.py:1        0.45.2
      [ok] README.md:3                                    0.45.2
      [ok] README.md:1                                    0.45.2
      [ok] docs/status/QUALITY.json:2                     0.45.2
    
    [ok] 结论：四端启动器与版本位全部一致（绿）
    === XLLY 四端启动器一致性校验 ===
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-mkuf6lti
    版本唯一源：0.45.2
    
    平台      根启动器                路径风格        入口模块
    ------------------------------------------------------------------------------
    windows   启动-Windows.bat         relative,var-rooted xlly_harness.cli.repl
    linux     启动-Linux.sh            relative,var-rooted xlly_harness.cli.repl
    macos     启动-macOS.command       relative,var-rooted xlly_harness.cli.repl
    termux    启动-Termux.sh           relative        xlly_harness.cli.repl
    
    版本位：
      [ok] xlly-harness/pyproject.toml:3                  0.45.2
      [ok] xlly-harness/xlly_harness/__init__.py:1        0.45.2
      [ok] README.md:3                                    0.45.2
      [ok] README.md:1                                    0.45.2
      [ok] docs/status/QUALITY.json:2                     0.45.2
    
    [ok] 结论：四端启动器与版本位全部一致（绿）
    
    [*] JSON：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-mkuf6lti\out\launchers.json
---- check_launchers_test.py stdout 结束 ----

############ context_budget_trim_test.py ############
[门禁·观察] context_budget_trim_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cb-handle-n151b96w  ino=2814749768046101
    [+] [dir] root-tmp:xlly-contextbudget-z6rp_gfn  ino=4503599628310026
context_budget_trim_test.py 耗时 117.0s（退出码 0）

############ eval_capability_split_test.py ############
eval_capability_split_test.py 耗时 0.2s（退出码 0）

############ graphics_frame_test.py ############
graphics_frame_test.py 耗时 1.4s（退出码 0）

############ handoff_context_test.py ############
handoff_context_test.py 耗时 0.9s（退出码 0）

############ lessons_test.py ############
lessons_test.py 耗时 2.2s（退出码 0）

############ peer_router_test.py ############
[门禁·观察] peer_router_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-peer-router-j027xxui  ino=7599824372127260
peer_router_test.py 耗时 0.2s（退出码 0）

############ resume_e2e_test.py ############
[门禁·观察] resume_e2e_test.py 临时根新增 5 项（其中同名重建 5）
    [~] [dir] repo-tmp:resume-e2e/kill-after-ledger  ino=21110623253719837
    [~] [dir] repo-tmp:resume-e2e/kill-after-return  ino=11821949021999591
    [~] [dir] repo-tmp:resume-e2e/kill-before-first  ino=18014398509902596
    [~] [dir] repo-tmp:resume-e2e/kill-during-side  ino=15762598696168299
    [~] [dir] repo-tmp:resume-e2e/reference  ino=16607023626191618
resume_e2e_test.py 耗时 7.0s（退出码 0）

############ session_lease_test.py ############
session_lease_test.py 耗时 5.1s（退出码 0）

############ task_graph_isolation_test.py ############
task_graph_isolation_test.py 耗时 0.9s（退出码 0）

############ tool_scheduler_test.py ############
[门禁·观察] tool_scheduler_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-toolsched-3_e48khv  ino=16325548649990456
tool_scheduler_test.py 耗时 2.1s（退出码 1）
[!!] tool_scheduler_test.py 退出码 1
---- tool_scheduler_test.py stdout 末尾 80/82 行 ----
      [ok] read_file          -> parallel_read  
      [ok] list_dir           -> parallel_read  
      [ok] search_files       -> parallel_read  
      [ok] write_file         -> serial_write   
      [ok] edit_file          -> serial_write   
      [ok] run_shell          -> serial_write   
      [ok] run_shell          -> needs_approval 
      [ok] no_such_tool_xyz   -> needs_approval 
      [ok] ask_user           -> serial_write   
      [ok] append_file 未登记 → 需审批（偏保守）
      [!!] append_file 的登记事实可独立复核  (True, 'caution')
      [ok] 未登记的 read_xxx 不因前缀获得并行资格
      [ok] manual: read_file 仍可并行读
      [ok] manual: write_file 转需审批
      [ok] full: write_file 仍串行（不是并行）
      [ok] full: 开发方向仍要确认
      [ok] 只读名单无写动词工具
    [2] 5 个 200ms 只读工具：并发 vs 串行（实测）
        并发实测：0.205s（串行理论值约 1.0s）
      [ok] 并发总耗时接近 200ms
      [ok] 5 条结果全部返回
      [ok] 全部判为可并行读
        串行对照：1.003s
      [ok] 串行对照接近 1000ms
      [ok] 并发显著快于串行
      [ok] 两种并发度结果条数一致
    [3] 追加写文件：输出行序 == 请求序；写后的读必须等写完成
      [ok] 文件行序 == 请求序
      [ok] 结果顺序 == 请求序
      [ok] append_file 全部走审批类（未登记 → critical）
      [ok] 审批预审覆盖三个写调用
      [ok] 写后的读看到全部写入（天然屏障）
      [ok] 读在全部写之后开始
    [4] 一个工具抛异常：其余结果完整返回，失败项带可读原因
      [ok] 三条结果都在
      [ok] 顺序未乱
      [ok] 异常项判失败
      [ok] 失败项有可读原因（含异常类型）
      [ok] 失败项带统一失败前缀
      [ok] 其余两项不受影响
    [5] 审批类与读工具混排：审批全部预审完成前，零执行
      [ok] 审批被调用
      [ok] 没有任何执行早于审批完成
      [ok] 危险命令被判需审批
      [ok] 读工具仍可并行读
      [ok] 被拒的写/审批工具没有执行
      [ok] 被拒项回执带权限前缀与原因
      [ok] 被拒不影响读结果
      [ok] 无审批通道时需审批工具被拒（fail-closed）
    [6] 完成顺序与请求顺序相反时，输出仍按请求序
      [ok] 完成顺序确实是反的（fast→mid→slow）
      [ok] 输出顺序仍是请求序
    [7] 重复调用：默认不合并；exact 仅在同一只读段内合并
      [ok] 默认 dedupe=none：执行 5 次
      [ok] 默认仍给 5 条回执
      [ok] exact：只执行 1 次
      [ok] exact：仍给 5 条回执（配对不断）
      [ok] exact：重复项标记来源
      [ok] 跨写边界的同参读不合并（各执行一次）
    [8] turn_budget 对接：次数/时间/字节口径，默认值不变
      [ok] 预算默认值未被本模块改动（900s / 300 次 / 4MiB）
      [ok] 并行批次按请求条数计 5 次
      [ok] 返回 5 条且顺序不变
      [ok] 四元组保留真实参数（可原样替换既有执行段）
      [ok] 墙钟约 100ms（并行省的是时间，不是次数）
      [ok] 超字节预算的项被截断并带 [预算] 标记
      [ok] 额度耗尽后后续项也走落盘回读
      [ok] 截断项仍能定位原始输出文件
      [ok] 额度充足时原样保留
      [ok] 次数超限时整批合成回执
    [9] 并发度：默认 8、可配、夹在 1..32
      [ok] 默认 8
      [ok] 显式值生效
      [ok] 下限 1
      [ok] 上限 32
      [ok] 环境变量覆盖
      [ok] 脏值回落默认 8
    
    ==============================================
    失败 1 项：append_file 的登记事实可独立复核
---- tool_scheduler_test.py stdout 结束 ----

############ trace_test.py ############
trace_test.py 耗时 6.1s（退出码 0）

############ triggers_test.py ############
triggers_test.py 耗时 1.3s（退出码 0）

############ tui_input_multiline_test.py ############
tui_input_multiline_test.py 耗时 0.4s（退出码 0）

############ tui_monitor_v2_test.py ############
tui_monitor_v2_test.py 耗时 1.2s（退出码 0）

############ turn_budget_test.py ############
[门禁·观察] turn_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-turnbudget-d93v7ovp  ino=5066549581731364
turn_budget_test.py 耗时 4.2s（退出码 0）

############ ui_zero_width_test.py ############
ui_zero_width_test.py 耗时 0.3s（退出码 0）

############ agent_router_test.py ############
agent_router_test.py 耗时 0.8s（退出码 0）

############ approval_memory_test.py ############
approval_memory_test.py 耗时 0.9s（退出码 0）

############ approval_test.py ############
approval_test.py 耗时 0.6s（退出码 0）

############ approval_ticket_test.py ############
approval_ticket_test.py 耗时 0.6s（退出码 0）

############ arg_parser_test.py ############
arg_parser_test.py 耗时 0.2s（退出码 0）

############ audit_export_test.py ############
audit_export_test.py 耗时 0.7s（退出码 0）

############ audit_trace_test.py ############
audit_trace_test.py 耗时 0.2s（退出码 0）

############ autonomy_policy_test.py ############
autonomy_policy_test.py 耗时 0.2s（退出码 0）

############ budget_guard_test.py ############
budget_guard_test.py 耗时 0.2s（退出码 0）

############ capability_matrix_test.py ############
capability_matrix_test.py 耗时 0.5s（退出码 0）

############ capability_negotiation_test.py ############
capability_negotiation_test.py 耗时 0.3s（退出码 0）

############ checkpoint_store_test.py ############
checkpoint_store_test.py 耗时 0.9s（退出码 0）

############ checkpoint_test.py ############
checkpoint_test.py 耗时 0.7s（退出码 0）

############ clipboard_bridge_test.py ############
clipboard_bridge_test.py 耗时 0.2s（退出码 0）

############ command_palette_test.py ############
command_palette_test.py 耗时 0.2s（退出码 0）

############ config_hot_reload_test.py ############
config_hot_reload_test.py 耗时 0.2s（退出码 0）

############ config_layers_test.py ############
config_layers_test.py 耗时 0.4s（退出码 0）

############ conflict_resolver_test.py ############
conflict_resolver_test.py 耗时 0.5s（退出码 0）

############ cost_meter_test.py ############
cost_meter_test.py 耗时 0.2s（退出码 0）

############ dag_analysis_test.py ############
dag_analysis_test.py 耗时 0.1s（退出码 0）

############ degraded_mode_test.py ############
degraded_mode_test.py 耗时 0.2s（退出码 0）

############ dep_order_test.py ############
dep_order_test.py 耗时 0.7s（退出码 0）

############ error_hints_test.py ############
error_hints_test.py 耗时 0.3s（退出码 0）

############ event_journal_test.py ############
event_journal_test.py 耗时 0.8s（退出码 0）

############ event_replay_test.py ############
event_replay_test.py 耗时 0.6s（退出码 0）

############ failure_ledger_test.py ############
failure_ledger_test.py 耗时 0.4s（退出码 0）

############ fuzzy_suggest_test.py ############
fuzzy_suggest_test.py 耗时 0.6s（退出码 0）

############ gfx_test.py ############
gfx_test.py 耗时 0.3s（退出码 0）

############ handoff_plan_test.py ############
handoff_plan_test.py 耗时 0.4s（退出码 0）

############ handoff_protocol_test.py ############
handoff_protocol_test.py 耗时 1.3s（退出码 0）

############ heartbeat_test.py ############
heartbeat_test.py 耗时 0.2s（退出码 0）

############ idempotency_ledger_test.py ############
idempotency_ledger_test.py 耗时 0.2s（退出码 0）

############ layout_width_test.py ############
layout_width_test.py 耗时 0.2s（退出码 0）

############ lesson_index_test.py ############
lesson_index_test.py 耗时 0.7s（退出码 0）

############ lesson_store_test.py ############
lesson_store_test.py 耗时 0.2s（退出码 0）

############ log_levels_test.py ############
log_levels_test.py 耗时 0.2s（退出码 0）

############ memory_store_test.py ############
memory_store_test.py 耗时 0.2s（退出码 0）

############ metrics_aggregate_test.py ############
metrics_aggregate_test.py 耗时 0.2s（退出码 0）

############ notification_queue_test.py ############
notification_queue_test.py 耗时 0.2s（退出码 0）

############ offline_queue_test.py ############
offline_queue_test.py 耗时 0.8s（退出码 0）

############ output_truncator_test.py ############
output_truncator_test.py 耗时 0.2s（退出码 0）

############ patch_applier_test.py ############
patch_applier_test.py 耗时 0.1s（退出码 0）

############ path_sandbox_test.py ############
path_sandbox_test.py 耗时 0.5s（退出码 0）

############ plan_cache_test.py ############
plan_cache_test.py 耗时 0.2s（退出码 0）

############ plan_review_test.py ############
plan_review_test.py 耗时 0.4s（退出码 0）

############ plugin_manifest_test.py ############
plugin_manifest_test.py 耗时 0.2s（退出码 0）

############ process_probe_test.py ############
process_probe_test.py 耗时 0.7s（退出码 0）

############ rate_limiter_test.py ############
rate_limiter_test.py 耗时 0.2s（退出码 0）

############ resource_quota_test.py ############
resource_quota_test.py 耗时 0.2s（退出码 0）

############ retry_policy_test.py ############
retry_policy_test.py 耗时 0.2s（退出码 0）

############ rollback_plan_test.py ############
rollback_plan_test.py 耗时 0.2s（退出码 0）

############ secret_redactor_test.py ############
secret_redactor_test.py 耗时 0.2s（退出码 0）

############ self_eval_test.py ############
self_eval_test.py 耗时 0.3s（退出码 0）

############ session_grid_test.py ############
session_grid_test.py 耗时 0.4s（退出码 0）

############ session_index_test.py ############
session_index_test.py 耗时 5.9s（退出码 0）

############ session_snapshot_migrate_test.py ############
session_snapshot_migrate_test.py 耗时 0.2s（退出码 0）

############ spend_predictor_test.py ############
spend_predictor_test.py 耗时 0.2s（退出码 0）

############ step_ledger_test.py ############
step_ledger_test.py 耗时 0.5s（退出码 0）

############ test_cost_model.py ############
test_cost_model.py 耗时 0.2s（退出码 0）

############ text_table_test.py ############
text_table_test.py 耗时 0.5s（退出码 0）

############ time_budget_slicer_test.py ############
time_budget_slicer_test.py 耗时 0.2s（退出码 0）

############ tool_registry_v2_test.py ############
[门禁·观察] tool_registry_v2_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-toolreg2-sub-39zq8lda  ino=34339947159639596
    [+] [dir] root-tmp:xlly-toolreg2-sub-evq629ix  ino=17169973580289581
    [+] [dir] root-tmp:xlly-toolreg2-sub-fn9b4gko  ino=8444249302259248
    [+] [dir] root-tmp:xlly-toolreg2-test-9jv2kmtp  ino=36873221950007801
tool_registry_v2_test.py 耗时 1.2s（退出码 0）

############ tool_result_cache_test.py ############
tool_result_cache_test.py 耗时 0.3s（退出码 0）

############ tool_schema_test.py ############
tool_schema_test.py 耗时 0.2s（退出码 0）

############ tui_quantize_test.py ############
tui_quantize_test.py 耗时 0.5s（退出码 0）

############ tui_supervisor_test.py ############
tui_supervisor_test.py 耗时 0.3s（退出码 0）

############ tui_tool_badge_test.py ############
[门禁·观察] tui_tool_badge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_badge_7vn9nn15  ino=8444249302259249
tui_tool_badge_test.py 耗时 0.9s（退出码 0）

############ backoff_schedule_test.py ############
backoff_schedule_test.py 耗时 0.3s（退出码 0）

############ core_context_pack_test.py ############
core_context_pack_test.py 耗时 0.2s（退出码 0）

############ device_clock_test.py ############
device_clock_test.py 耗时 0.3s（退出码 0）

############ progress_bar_test.py ############
progress_bar_test.py 耗时 0.1s（退出码 0）

############ task_queue_test.py ############
task_queue_test.py 耗时 0.2s（退出码 0）

############ session_manager_test.py ############
session_manager_test.py 耗时 1.5s（退出码 0）

############ task_graph_test.py ############
[门禁·观察] task_graph_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_task_graph_l11_xlctyp8_  ino=5910974511863354
task_graph_test.py 耗时 0.5s（退出码 0）

############ panels_progress_bar_test.py ############
[门禁·观察] panels_progress_bar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progressbar-a12c_jr0  ino=8444249302259257
panels_progress_bar_test.py 耗时 0.3s（退出码 0）

############ command_completion_parity_test.py ############
command_completion_parity_test.py 耗时 0.2s（退出码 0）

############ egress_policy_test.py ############
egress_policy_test.py 耗时 1.0s（退出码 0）

############ goal_config_binding_test.py ############
goal_config_binding_test.py 耗时 0.3s（退出码 1）
[!!] goal_config_binding_test.py 退出码 1
---- goal_config_binding_test.py stdout 末尾 17/17 行 ----
    == 1. limits() 是动态读，不是快照 ==
      [ok] guard.max_steps 跟随 -> 777
      [ok] guard.max_step_tokens 跟随 
      [ok] policy.step_token_budget 跟随 -> 654321
    
    == 2. config.apply([agent]) -> guard/policy ==
      [跳过] 读不到 config.toml
    
    == 4. 预算自洽性校验 ==
      [ok] 单步>全局 能被检测出来 -> 单步预算 2000000 大于全局熔断 500000：单步闸永远不会先触
      [ok] 正常配置不误报 -> 无问题
      [ok] 重试>单步 能被检测 
    
    == 5. 完整启动链路（load -> apply -> apply_preset）==
      [!!] 完整链路可跑 KeyError: 'openai'
    
    结果: 6 通过 / 1 失败
---- goal_config_binding_test.py stdout 结束 ----

############ handoff_transport_test.py ############
[门禁·观察] handoff_transport_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-htA-sruzhky_  ino=2533274791335488
    [+] [dir] root-tmp:xlly-htB-l2mrvcac  ino=2251799814624833
    [+] [dir] root-tmp:xlly-htFrame-pljwrpv1  ino=1407374884492877
    [+] [dir] root-tmp:xlly-htLocal-v7mrhllo  ino=844424931071575
    [+] [dir] root-tmp:xlly-htMix-eefp_ofl  ino=844424931071569
    [+] [dir] root-tmp:xlly-htTrunc-zgzbno8y  ino=844424931071572
    [+] [dir] root-tmp:xlly-transport-5jrmnji8  ino=4222124651599420
handoff_transport_test.py 耗时 3.6s（退出码 0）

############ i18n_glossary_test.py ############
i18n_glossary_test.py 耗时 0.9s（退出码 0）

############ i18n_parity_test.py ############
i18n_parity_test.py 耗时 22.0s（退出码 0）

############ i18n_zh_simplified_test.py ############
i18n_zh_simplified_test.py 耗时 4.6s（退出码 0）

############ i18n_keyref_test.py ############
i18n_keyref_test.py 耗时 11.9s（退出码 0）

############ self_eval_gate_core_test.py ############
self_eval_gate_core_test.py 耗时 0.2s（退出码 0）

############ self_eval_gate_scorer_test.py ############
self_eval_gate_scorer_test.py 耗时 0.4s（退出码 0）

############ test_spinner.py ############
test_spinner.py 耗时 0.2s（退出码 0）

############ test_thinking_log.py ############
test_thinking_log.py 耗时 0.2s（退出码 0）

############ theme_tokens_test.py ############
theme_tokens_test.py 耗时 0.2s（退出码 0）

############ tools_crosscut_test.py ############
tools_crosscut_test.py 耗时 1.4s（退出码 0）

############ tools_routes_v2_test.py ############
tools_routes_v2_test.py 耗时 0.3s（退出码 0）

############ tui_box_test.py ############
tui_box_test.py 耗时 0.3s（退出码 0）

############ tui_codeblock_copy_test.py ############
tui_codeblock_copy_test.py 耗时 0.6s（退出码 0）

############ tui_dialog_width_test.py ############
tui_dialog_width_test.py 耗时 0.6s（退出码 0）

############ tui_dirty_test.py ############
tui_dirty_test.py 耗时 0.3s（退出码 0）

############ tui_drag_release_lost_test.py ############
tui_drag_release_lost_test.py 耗时 0.9s（退出码 0）

############ tui_focus_test.py ############
tui_focus_test.py 耗时 0.5s（退出码 0）

############ tui_mouse_release_test.py ############
tui_mouse_release_test.py 耗时 1.2s（退出码 0）

############ tui_perf_bench_test.py ############
tui_perf_bench_test.py 耗时 9.3s（退出码 0）

############ tui_selection_invariant_test.py ############
tui_selection_invariant_test.py 耗时 0.3s（退出码 0）

############ tui_solid_capsule_test.py ############
tui_solid_capsule_test.py 耗时 0.2s（退出码 0）

############ tui_table_v2_test.py ############
tui_table_v2_test.py 耗时 0.2s（退出码 0）

############ tui_viewport_test.py ############
tui_viewport_test.py 耗时 0.6s（退出码 0）

############ tui_widgets_test.py ############
tui_widgets_test.py 耗时 0.3s（退出码 0）

############ ui_text_test.py ############
ui_text_test.py 耗时 0.1s（退出码 0）

############ ui_tokens_doc_test.py ############
ui_tokens_doc_test.py 耗时 0.2s（退出码 0）

############ ui_toolmap_test.py ############
ui_toolmap_test.py 耗时 0.1s（退出码 0）

############ width_single_source_test.py ############
width_single_source_test.py 耗时 8.4s（退出码 0）

{
  "ok": false,
  "total": 575,
  "suites": [
    {
      "suite": "smoke_test.py",
      "rc": 0,
      "note": "smoke_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "manifest_test.py",
      "rc": 0,
      "note": "manifest_test.py 耗时 2.7s（退出码 0）"
    },
    {
      "suite": "ai_docs_test.py",
      "rc": 0,
      "note": "ai_docs_test.py 耗时 14.8s（退出码 0）"
    },
    {
      "suite": "session_autoname_test.py",
      "rc": 0,
      "note": "session_autoname_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "sync_all_test.py",
      "rc": 0,
      "note": "sync_all_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "repo_hygiene_test.py",
      "rc": 0,
      "note": "repo_hygiene_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "sync_contract_test.py",
      "rc": 0,
      "note": "sync_contract_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "ssh_argv_test.py",
      "rc": 0,
      "note": "ssh_argv_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "protocol_contract_test.py",
      "rc": 0,
      "note": "protocol_contract_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "device_id_test.py",
      "rc": 0,
      "note": "device_id_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "agents_lang_identity_test.py",
      "rc": 0,
      "note": "agents_lang_identity_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "agents_lang_task_result_test.py",
      "rc": 0,
      "note": "agents_lang_task_result_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "secret_perm_test.py",
      "rc": 0,
      "note": "secret_perm_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "cli_command_registry_test.py",
      "rc": 0,
      "note": "cli_command_registry_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "block_audit.py",
      "rc": 0,
      "note": "block_audit.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "behavior_test.py",
      "rc": 0,
      "note": "behavior_test.py 耗时 25.6s（退出码 0）"
    },
    {
      "suite": "args_validation_test.py",
      "rc": 0,
      "note": "args_validation_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "turn_admission_test.py",
      "rc": 0,
      "note": "turn_admission_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "tool_cache_test.py",
      "rc": 0,
      "note": "tool_cache_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "proactive_test.py",
      "rc": 0,
      "note": "proactive_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "context_importance_test.py",
      "rc": 0,
      "note": "context_importance_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "context_budget_test.py",
      "rc": 0,
      "note": "context_budget_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "ctxcache_test.py",
      "rc": 0,
      "note": "ctxcache_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "context_layers_test.py",
      "rc": 0,
      "note": "context_layers_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "resume_journal_test.py",
      "rc": 0,
      "note": "resume_journal_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "resume_prompt_test.py",
      "rc": 0,
      "note": "resume_prompt_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "step_journal_test.py",
      "rc": 0,
      "note": "step_journal_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "resume_inject_test.py",
      "rc": 0,
      "note": "resume_inject_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "watchdog_test.py",
      "rc": 0,
      "note": "watchdog_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "scheduler_async_test.py",
      "rc": 0,
      "note": "scheduler_async_test.py 耗时 2.7s（退出码 0）"
    },
    {
      "suite": "restart_chain_test.py",
      "rc": 0,
      "note": "restart_chain_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "api_robustness_test.py",
      "rc": 0,
      "note": "api_robustness_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "server_security_test.py",
      "rc": 0,
      "note": "server_security_test.py 耗时 4.9s（退出码 0）"
    },
    {
      "suite": "rate_limit_localhost_test.py",
      "rc": 0,
      "note": "rate_limit_localhost_test.py 耗时 4.0s（退出码 0）"
    },
    {
      "suite": "rate_limit_lan_test.py",
      "rc": 0,
      "note": "rate_limit_lan_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "web_config_set_test.py",
      "rc": 0,
      "note": "web_config_set_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "git_diff_route_test.py",
      "rc": 0,
      "note": "git_diff_route_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "server_i18n_guard_test.py",
      "rc": 0,
      "note": "server_i18n_guard_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "session_truth_test.py",
      "rc": 0,
      "note": "session_truth_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "ask_user_test.py",
      "rc": 0,
      "note": "ask_user_test.py 耗时 7.4s（退出码 0）"
    },
    {
      "suite": "ask_user_flow_test.py",
      "rc": 0,
      "note": "ask_user_flow_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "live_tty_test.py",
      "rc": 0,
      "note": "live_tty_test.py 耗时 0.0s（退出码 0）"
    },
    {
      "suite": "live_progress_test.py",
      "rc": 0,
      "note": "live_progress_test.py 耗时 6.1s（退出码 0）"
    },
    {
      "suite": "p1_split_semantics_test.py",
      "rc": 0,
      "note": "p1_split_semantics_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "code_hl_render_test.py",
      "rc": 0,
      "note": "code_hl_render_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "cli_ui_spec_test.py",
      "rc": 0,
      "note": "cli_ui_spec_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "cli_code_block_test.py",
      "rc": 0,
      "note": "cli_code_block_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "cli_body_render_test.py",
      "rc": 0,
      "note": "cli_body_render_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "cli_tool_render_test.py",
      "rc": 0,
      "note": "cli_tool_render_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "cli_blocks_render_test.py",
      "rc": 0,
      "note": "cli_blocks_render_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "cli_run_test.py",
      "rc": 0,
      "note": "cli_run_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "eval_harness_test.py",
      "rc": 0,
      "note": "eval_harness_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "eval_proactive_gate_test.py",
      "rc": 0,
      "note": "eval_proactive_gate_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "eval_memory_recall_test.py",
      "rc": 0,
      "note": "eval_memory_recall_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "eval_baseline_test.py",
      "rc": 0,
      "note": "eval_baseline_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "eval_last_api_test.py",
      "rc": 0,
      "note": "eval_last_api_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "eval_run_api_test.py",
      "rc": 0,
      "note": "eval_run_api_test.py 耗时 2.6s（退出码 0）"
    },
    {
      "suite": "eval_gate_test.py",
      "rc": 0,
      "note": "eval_gate_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "self_eval_gate_test.py",
      "rc": 0,
      "note": "self_eval_gate_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "eval_compact_quality_test.py",
      "rc": 0,
      "note": "eval_compact_quality_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "memory_noise_filter_test.py",
      "rc": 0,
      "note": "memory_noise_filter_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "memory_layer_hint_test.py",
      "rc": 0,
      "note": "memory_layer_hint_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "memory_audit_test.py",
      "rc": 0,
      "note": "memory_audit_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "memory_remediate_test.py",
      "rc": 0,
      "note": "memory_remediate_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "memory_graph_api_test.py",
      "rc": 0,
      "note": "memory_graph_api_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "cli_slash_sessions_test.py",
      "rc": 0,
      "note": "cli_slash_sessions_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "launcher_cli_test.py",
      "rc": 0,
      "note": "launcher_cli_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "launcher_menu_standard_test.py",
      "rc": 0,
      "note": "launcher_menu_standard_test.py 耗时 0.0s（退出码 0）"
    },
    {
      "suite": "model_switch_test.py",
      "rc": 0,
      "note": "model_switch_test.py 耗时 8.6s（退出码 0）"
    },
    {
      "suite": "cli_help_surface_test.py",
      "rc": 0,
      "note": "cli_help_surface_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_render_test.py",
      "rc": 0,
      "note": "tui_render_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_app_test.py",
      "rc": 0,
      "note": "tui_app_test.py 耗时 23.6s（退出码 0）"
    },
    {
      "suite": "tui_tool_flood_test.py",
      "rc": 0,
      "note": "tui_tool_flood_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_semantic_color_icon_test.py",
      "rc": 0,
      "note": "tui_semantic_color_icon_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_table_render_test.py",
      "rc": 0,
      "note": "tui_table_render_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_data_table_render_test.py",
      "rc": 0,
      "note": "tui_data_table_render_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_display_bugfix_test.py",
      "rc": 0,
      "note": "tui_display_bugfix_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_hit_click_bugfix_test.py",
      "rc": 0,
      "note": "tui_hit_click_bugfix_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "tui_session_scope_bugfix_test.py",
      "rc": 0,
      "note": "tui_session_scope_bugfix_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_state_bugfix_test.py",
      "rc": 0,
      "note": "tui_state_bugfix_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "render_graphics_test.py",
      "rc": 0,
      "note": "render_graphics_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_code_block_copy_test.py",
      "rc": 0,
      "note": "tui_code_block_copy_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_drag_abort_test.py",
      "rc": 0,
      "note": "tui_drag_abort_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_copy_clean_source_test.py",
      "rc": 0,
      "note": "tui_copy_clean_source_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_copy_osc52_test.py",
      "rc": 0,
      "note": "tui_copy_osc52_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_session_isolation_test.py",
      "rc": 0,
      "note": "tui_session_isolation_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "tui_native2_exit_interrupt_test.py",
      "rc": 0,
      "note": "tui_native2_exit_interrupt_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_mono_focus_test.py",
      "rc": 0,
      "note": "tui_mono_focus_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_focus_fg_test.py",
      "rc": 0,
      "note": "tui_focus_fg_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "persona_entry_test.py",
      "rc": 0,
      "note": "persona_entry_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "read_file_offset_test.py",
      "rc": 0,
      "note": "read_file_offset_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_settings_binding_test.py",
      "rc": 0,
      "note": "tui_settings_binding_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "tui_settings_audit_test.py",
      "rc": 0,
      "note": "tui_settings_audit_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "tui_perf_panel_test.py",
      "rc": 0,
      "note": "tui_perf_panel_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_input_hygiene_test.py",
      "rc": 0,
      "note": "tui_input_hygiene_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_color_mode_test.py",
      "rc": 0,
      "note": "tui_color_mode_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "tui_palette_test.py",
      "rc": 0,
      "note": "tui_palette_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_render_bind_test.py",
      "rc": 0,
      "note": "tui_render_bind_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_settings_full_test.py",
      "rc": 0,
      "note": "tui_settings_full_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "agentlang_settings_group_test.py",
      "rc": 0,
      "note": "agentlang_settings_group_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "settings_cli_tui_parity_test.py",
      "rc": 0,
      "note": "settings_cli_tui_parity_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "session_chips_test.py",
      "rc": 0,
      "note": "session_chips_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_terminal_adapter_test.py",
      "rc": 0,
      "note": "tui_terminal_adapter_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_platform_guard_test.py",
      "rc": 0,
      "note": "tui_platform_guard_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "platform_concentration_test.py",
      "rc": 0,
      "note": "platform_concentration_test.py 耗时 8.3s（退出码 0）"
    },
    {
      "suite": "platform_capabilities_test.py",
      "rc": 0,
      "note": "platform_capabilities_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_terminal_matrix_test.py",
      "rc": 0,
      "note": "tui_terminal_matrix_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_dialog_contract_test.py",
      "rc": 0,
      "note": "tui_dialog_contract_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "tui_esc_button_test.py",
      "rc": 0,
      "note": "tui_esc_button_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "tui_goal_progress_test.py",
      "rc": 0,
      "note": "tui_goal_progress_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_client_contract_test.py",
      "rc": 0,
      "note": "tui_client_contract_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "tui_module_split_test.py",
      "rc": 0,
      "note": "tui_module_split_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_footer_anchor_test.py",
      "rc": 0,
      "note": "tui_footer_anchor_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tui_escape_injection_test.py",
      "rc": 0,
      "note": "tui_escape_injection_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "optional_deps_test.py",
      "rc": 0,
      "note": "optional_deps_test.py 耗时 3.8s（退出码 0）"
    },
    {
      "suite": "locked_aead_test.py",
      "rc": 0,
      "note": "locked_aead_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "tui_prompt_input_test.py",
      "rc": 0,
      "note": "tui_prompt_input_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "client_transport_test.py",
      "rc": 0,
      "note": "client_transport_test.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "render_markdown_test.py",
      "rc": 0,
      "note": "render_markdown_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "config_toml_parse_test.py",
      "rc": 0,
      "note": "config_toml_parse_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "server_asgi_test.py",
      "rc": 0,
      "note": "server_asgi_test.py 耗时 0.8s（退出码 0），含 skip 标记"
    },
    {
      "suite": "client_stream_live_test.py",
      "rc": 0,
      "note": "client_stream_live_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "cli_stream_preview_test.py",
      "rc": 0,
      "note": "cli_stream_preview_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "longterm_memory_test.py",
      "rc": 0,
      "note": "longterm_memory_test.py 耗时 2.9s（退出码 0）"
    },
    {
      "suite": "memory_recall_rank_test.py",
      "rc": 0,
      "note": "memory_recall_rank_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "query_expand_test.py",
      "rc": 0,
      "note": "query_expand_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "memory_graph_test.py",
      "rc": 0,
      "note": "memory_graph_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_progress_test.py",
      "rc": 0,
      "note": "tui_progress_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_hit_geometry_test.py",
      "rc": 0,
      "note": "tui_hit_geometry_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_click_dispatch_test.py",
      "rc": 0,
      "note": "tui_click_dispatch_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_turn_visibility_test.py",
      "rc": 0,
      "note": "tui_turn_visibility_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tui_glyph_encoding_test.py",
      "rc": 0,
      "note": "tui_glyph_encoding_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "model_add_page_test.py",
      "rc": 0,
      "note": "model_add_page_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "model_cfg_string_shape_test.py",
      "rc": 0,
      "note": "model_cfg_string_shape_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "config_write_guard_test.py",
      "rc": 0,
      "note": "config_write_guard_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "web_providers_test.py",
      "rc": 0,
      "note": "web_providers_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "tui_setting_pages_test.py",
      "rc": 0,
      "note": "tui_setting_pages_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "settings_wired_toggles_test.py",
      "rc": 0,
      "note": "settings_wired_toggles_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "settings_not_hollow_test.py",
      "rc": 0,
      "note": "settings_not_hollow_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "cloud_tty_regression_test.py",
      "rc": 0,
      "note": "cloud_tty_regression_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "model_state_test.py",
      "rc": 0,
      "note": "model_state_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "model_key_store_test.py",
      "rc": 0,
      "note": "model_key_store_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "tui_depth_test.py",
      "rc": 0,
      "note": "tui_depth_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_mode_display_test.py",
      "rc": 0,
      "note": "tui_mode_display_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_auto_session_test.py",
      "rc": 0,
      "note": "tui_auto_session_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_block_width_test.py",
      "rc": 0,
      "note": "tui_block_width_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_ui_fixes_test.py",
      "rc": 0,
      "note": "tui_ui_fixes_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "tui_display_audit.py",
      "rc": 0,
      "note": "tui_display_audit.py 耗时 3.6s（退出码 0）"
    },
    {
      "suite": "tui_menu_audit.py",
      "rc": 0,
      "note": "tui_menu_audit.py 耗时 7.0s（退出码 0）"
    },
    {
      "suite": "tui_button_audit.py",
      "rc": 0,
      "note": "tui_button_audit.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "tui_perf_test.py",
      "rc": 0,
      "note": "tui_perf_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "version_consistency_test.py",
      "rc": 0,
      "note": "version_consistency_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "win_proc_test.py",
      "rc": 0,
      "note": "win_proc_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "cli_output_spec_doc_test.py",
      "rc": 0,
      "note": "cli_output_spec_doc_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "sentinel_test.py",
      "rc": 0,
      "note": "sentinel_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "cors_allow_test.py",
      "rc": 0,
      "note": "cors_allow_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "shell_auto_test.py",
      "rc": 0,
      "note": "shell_auto_test.py 耗时 6.5s（退出码 0）"
    },
    {
      "suite": "wrap_guard_test.py",
      "rc": 0,
      "note": "wrap_guard_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "reasoning_guard_test.py",
      "rc": 0,
      "note": "reasoning_guard_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "project_rules_test.py",
      "rc": 0,
      "note": "project_rules_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "event_coverage_test.py",
      "rc": 0,
      "note": "event_coverage_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "completion_test.py",
      "rc": 0,
      "note": "completion_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "lineedit_test.py",
      "rc": 0,
      "note": "lineedit_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "lineedit_shared_test.py",
      "rc": 0,
      "note": "lineedit_shared_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "cli_history_test.py",
      "rc": 0,
      "note": "cli_history_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "search_test.py",
      "rc": 0,
      "note": "search_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "turn_snapshot_test.py",
      "rc": 0,
      "note": "turn_snapshot_test.py 耗时 3.3s（退出码 0）"
    },
    {
      "suite": "preset_audit_test.py",
      "rc": 0,
      "note": "preset_audit_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "no_new_deps_test.py",
      "rc": 0,
      "note": "no_new_deps_test.py 耗时 4.5s（退出码 0）"
    },
    {
      "suite": "double_confirm_test.py",
      "rc": 0,
      "note": "double_confirm_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "compact_noise_test.py",
      "rc": 0,
      "note": "compact_noise_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "compact_guard_test.py",
      "rc": 0,
      "note": "compact_guard_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "compaction_stats_test.py",
      "rc": 0,
      "note": "compaction_stats_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "task_checkpoint_test.py",
      "rc": 0,
      "note": "task_checkpoint_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "ckg_offline_test.py",
      "rc": 0,
      "note": "ckg_offline_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "offline_guard_test.py",
      "rc": 0,
      "note": "offline_guard_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "plugin_state_test.py",
      "rc": 0,
      "note": "plugin_state_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "batch_task_test.py",
      "rc": 0,
      "note": "batch_task_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "file_diff_guard_test.py",
      "rc": 0,
      "note": "file_diff_guard_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "jobs_persistence_test.py",
      "rc": 0,
      "note": "jobs_persistence_test.py 耗时 5.9s（退出码 0）"
    },
    {
      "suite": "platform_kill_tree_test.py",
      "rc": 0,
      "note": "platform_kill_tree_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "log_redact_test.py",
      "rc": 0,
      "note": "log_redact_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "shell_quote_test.py",
      "rc": 0,
      "note": "shell_quote_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "ckg_inject_test.py",
      "rc": 0,
      "note": "ckg_inject_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "mode_runtime_test.py",
      "rc": 0,
      "note": "mode_runtime_test.py 耗时 5.5s（退出码 0）"
    },
    {
      "suite": "autopilot_test.py",
      "rc": 0,
      "note": "autopilot_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "expert_team_test.py",
      "rc": 0,
      "note": "expert_team_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "modes_test.py",
      "rc": 0,
      "note": "modes_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "modes_e2e_test.py",
      "rc": 0,
      "note": "modes_e2e_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "test_plan_mode.py",
      "rc": 0,
      "note": "test_plan_mode.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "test_mode_orchestrator.py",
      "rc": 0,
      "note": "test_mode_orchestrator.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "learning_loop_test.py",
      "rc": 0,
      "note": "learning_loop_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "learning_feedback_test.py",
      "rc": 0,
      "note": "learning_feedback_test.py 耗时 3.4s（退出码 0）"
    },
    {
      "suite": "p0_regression_test.py",
      "rc": 0,
      "note": "p0_regression_test.py 耗时 3.0s（退出码 0）"
    },
    {
      "suite": "metering_test.py",
      "rc": 0,
      "note": "metering_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "mode_api_test.py",
      "rc": 0,
      "note": "mode_api_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "engine_lock_test.py",
      "rc": 0,
      "note": "engine_lock_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "root_report_test.py",
      "rc": 0,
      "note": "root_report_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "goal_state_test.py",
      "rc": 0,
      "note": "goal_state_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "upgrade_v0281_test.py",
      "rc": 0,
      "note": "upgrade_v0281_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "learning_sink_test.py",
      "rc": 0,
      "note": "learning_sink_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "failure_loop_e2e_test.py",
      "rc": 0,
      "note": "failure_loop_e2e_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "atomic_write_test.py",
      "rc": 0,
      "note": "atomic_write_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "host_deps_test.py",
      "rc": 0,
      "note": "host_deps_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "goal_budget_ledger_test.py",
      "rc": 0,
      "note": "goal_budget_ledger_test.py 耗时 3.6s（退出码 0）"
    },
    {
      "suite": "goal_provider_usage_test.py",
      "rc": 0,
      "note": "goal_provider_usage_test.py 耗时 3.4s（退出码 0）"
    },
    {
      "suite": "goal_ledger_cli_test.py",
      "rc": 0,
      "note": "goal_ledger_cli_test.py 耗时 3.3s（退出码 0）"
    },
    {
      "suite": "goal_evidence_sandbox_test.py",
      "rc": 0,
      "note": "goal_evidence_sandbox_test.py 耗时 7.0s（退出码 0）"
    },
    {
      "suite": "goal_web_selfdrive_test.py",
      "rc": 0,
      "note": "goal_web_selfdrive_test.py 耗时 2.8s（退出码 0）"
    },
    {
      "suite": "goal_web_e2e_test.py",
      "rc": 0,
      "note": "goal_web_e2e_test.py 耗时 45.3s（退出码 0）"
    },
    {
      "suite": "goal_selfdrive_faults_test.py",
      "rc": 0,
      "note": "goal_selfdrive_faults_test.py 耗时 2.7s（退出码 0）"
    },
    {
      "suite": "goal_contract_doc_test.py",
      "rc": 0,
      "note": "goal_contract_doc_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "goal_longrun_soak_test.py",
      "rc": 0,
      "note": "goal_longrun_soak_test.py 耗时 2.9s（退出码 0）"
    },
    {
      "suite": "goal_runlog_verify_test.py",
      "rc": 0,
      "note": "goal_runlog_verify_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "goal_evidence_bundle_test.py",
      "rc": 0,
      "note": "goal_evidence_bundle_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "goal_ledger_chain_test.py",
      "rc": 0,
      "note": "goal_ledger_chain_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "goal_chain_anchor_test.py",
      "rc": 0,
      "note": "goal_chain_anchor_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "goal_anchor_token_test.py",
      "rc": 0,
      "note": "goal_anchor_token_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "goal_selfdrive_helpers_test.py",
      "rc": 0,
      "note": "goal_selfdrive_helpers_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "goal_timeline_test.py",
      "rc": 0,
      "note": "goal_timeline_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "goal_reset_test.py",
      "rc": 0,
      "note": "goal_reset_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "goal_cli_errorpaths_test.py",
      "rc": 0,
      "note": "goal_cli_errorpaths_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "goal_heartbeat_stop_test.py",
      "rc": 0,
      "note": "goal_heartbeat_stop_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "goal_persist_cwd_test.py",
      "rc": 0,
      "note": "goal_persist_cwd_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "danger_false_positive_test.py",
      "rc": 0,
      "note": "danger_false_positive_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "danger_confirm_test.py",
      "rc": 0,
      "note": "danger_confirm_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "human_judgment_test.py",
      "rc": 0,
      "note": "human_judgment_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "source_encoding_guard_test.py",
      "rc": 0,
      "note": "source_encoding_guard_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "rich_render_guard_test.py",
      "rc": 0,
      "note": "rich_render_guard_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "render_shape_robustness_test.py",
      "rc": 0,
      "note": "render_shape_robustness_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "open_encoding_guard_test.py",
      "rc": 0,
      "note": "open_encoding_guard_test.py 耗时 23.9s（退出码 0）"
    },
    {
      "suite": "fd_leak_guard_test.py",
      "rc": 0,
      "note": "fd_leak_guard_test.py 耗时 7.4s（退出码 0）"
    },
    {
      "suite": "resource_leak_guard_test.py",
      "rc": 0,
      "note": "resource_leak_guard_test.py 耗时 7.9s（退出码 0）"
    },
    {
      "suite": "subprocess_timeout_guard_test.py",
      "rc": 0,
      "note": "subprocess_timeout_guard_test.py 耗时 4.2s（退出码 0）"
    },
    {
      "suite": "server_concurrency_test.py",
      "rc": 0,
      "note": "server_concurrency_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "adb_discovery_test.py",
      "rc": 0,
      "note": "adb_discovery_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "atomic_write_guard_test.py",
      "rc": 0,
      "note": "atomic_write_guard_test.py 耗时 6.7s（退出码 0）"
    },
    {
      "suite": "json_read_guard_test.py",
      "rc": 0,
      "note": "json_read_guard_test.py 耗时 8.1s（退出码 0）"
    },
    {
      "suite": "env_parse_guard_test.py",
      "rc": 0,
      "note": "env_parse_guard_test.py 耗时 8.1s（退出码 0）"
    },
    {
      "suite": "run_quick_env_test.py",
      "rc": 0,
      "note": "run_quick_env_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "import_all_modules_test.py",
      "rc": 0,
      "note": "import_all_modules_test.py 耗时 2.7s（退出码 0），含 skip 标记"
    },
    {
      "suite": "selfcheck_report_test.py",
      "rc": 0,
      "note": "selfcheck_report_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "goal_ctrl_c_stop_test.py",
      "rc": 0,
      "note": "goal_ctrl_c_stop_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "goal_ctrlc_wiring_test.py",
      "rc": 0,
      "note": "goal_ctrlc_wiring_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "goal_selfcall_base_test.py",
      "rc": 0,
      "note": "goal_selfcall_base_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "arch_base_test.py",
      "rc": 0,
      "note": "arch_base_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "arch_plan_execute_test.py",
      "rc": 0,
      "note": "arch_plan_execute_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "arch_reflexion_test.py",
      "rc": 0,
      "note": "arch_reflexion_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "arch_debate_test.py",
      "rc": 0,
      "note": "arch_debate_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "arch_union_test.py",
      "rc": 0,
      "note": "arch_union_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "arch_probe_test.py",
      "rc": 0,
      "note": "arch_probe_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "arch_port_test.py",
      "rc": 0,
      "note": "arch_port_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "arch_frugal_test.py",
      "rc": 0,
      "note": "arch_frugal_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "arch_cascade_test.py",
      "rc": 0,
      "note": "arch_cascade_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "arch_tournament_test.py",
      "rc": 0,
      "note": "arch_tournament_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "arch_xlly_test.py",
      "rc": 0,
      "note": "arch_xlly_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "arch_fleet_test.py",
      "rc": 0,
      "note": "arch_fleet_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "arch_catalog_test.py",
      "rc": 0,
      "note": "arch_catalog_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "self_orchestration_test.py",
      "rc": 0,
      "note": "self_orchestration_test.py 耗时 2.1s（退出码 0）"
    },
    {
      "suite": "eval_pn.py",
      "rc": 0,
      "note": "eval_pn.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "protocol_extra_sig_test.py",
      "rc": 0,
      "note": "protocol_extra_sig_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "failure_injection_test.py",
      "rc": 0,
      "note": "failure_injection_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "mcp_orchestrate_test.py",
      "rc": 0,
      "note": "mcp_orchestrate_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "mcp_server_test.py",
      "rc": 0,
      "note": "mcp_server_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "locked_pack_test.py",
      "rc": 0,
      "note": "locked_pack_test.py 耗时 5.7s（退出码 0）"
    },
    {
      "suite": "agents_lang_test.py",
      "rc": 0,
      "note": "agents_lang_test.py 耗时 11.4s（退出码 0）"
    },
    {
      "suite": "agents_lang_tls_test.py",
      "rc": 0,
      "note": "agents_lang_tls_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "agents_lang_reliable_test.py",
      "rc": 0,
      "note": "agents_lang_reliable_test.py 耗时 6.5s（退出码 0）"
    },
    {
      "suite": "agents_lang_caps_test.py",
      "rc": 0,
      "note": "agents_lang_caps_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "agents_lang_handoff_test.py",
      "rc": 0,
      "note": "agents_lang_handoff_test.py 耗时 14.1s（退出码 0）"
    },
    {
      "suite": "agents_lang_discovery_test.py",
      "rc": 0,
      "note": "agents_lang_discovery_test.py 耗时 10.9s（退出码 0）"
    },
    {
      "suite": "fleet_view_test.py",
      "rc": 0,
      "note": "fleet_view_test.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "model_routing_test.py",
      "rc": 0,
      "note": "model_routing_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "tool_schema_lean_test.py",
      "rc": 0,
      "note": "tool_schema_lean_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "config_knobs_test.py",
      "rc": 0,
      "note": "config_knobs_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "llm_retry_test.py",
      "rc": 0,
      "note": "llm_retry_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "llm_stats_test.py",
      "rc": 0,
      "note": "llm_stats_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "llm_degraded_chain_test.py",
      "rc": 0,
      "note": "llm_degraded_chain_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "llm_events_test.py",
      "rc": 0,
      "note": "llm_events_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "fleet_readiness_test.py",
      "rc": 0,
      "note": "fleet_readiness_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "fleet_degrade_test.py",
      "rc": 0,
      "note": "fleet_degrade_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tool_metrics_test.py",
      "rc": 0,
      "note": "tool_metrics_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tool_seq_timeout_test.py",
      "rc": 0,
      "note": "tool_seq_timeout_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tool_inflight_test.py",
      "rc": 0,
      "note": "tool_inflight_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "tool_repeats_test.py",
      "rc": 0,
      "note": "tool_repeats_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "parallel_batch_test.py",
      "rc": 0,
      "note": "parallel_batch_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "runtime_reset_test.py",
      "rc": 0,
      "note": "runtime_reset_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_pending_turn_test.py",
      "rc": 0,
      "note": "tui_pending_turn_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "apply_patch_test.py",
      "rc": 0,
      "note": "apply_patch_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "memory_autorecall_test.py",
      "rc": 0,
      "note": "memory_autorecall_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "repo_map_test.py",
      "rc": 0,
      "note": "repo_map_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "git_snapshot_test.py",
      "rc": 0,
      "note": "git_snapshot_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "verify_change_test.py",
      "rc": 0,
      "note": "verify_change_test.py 耗时 6.1s（退出码 0）"
    },
    {
      "suite": "code_symbols_test.py",
      "rc": 0,
      "note": "code_symbols_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "read_symbol_test.py",
      "rc": 0,
      "note": "read_symbol_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "find_symbol_test.py",
      "rc": 0,
      "note": "find_symbol_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "run_single_test_test.py",
      "rc": 0,
      "note": "run_single_test_test.py 耗时 0.8s（退出码 0），含 skip 标记"
    },
    {
      "suite": "review_change_test.py",
      "rc": 0,
      "note": "review_change_test.py 耗时 4.8s（退出码 0）"
    },
    {
      "suite": "context_pack_test.py",
      "rc": 0,
      "note": "context_pack_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "read_lines_test.py",
      "rc": 0,
      "note": "read_lines_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "mcp_client_test.py",
      "rc": 0,
      "note": "mcp_client_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "mcp_allowlist_test.py",
      "rc": 0,
      "note": "mcp_allowlist_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "mcp_reconnect_test.py",
      "rc": 0,
      "note": "mcp_reconnect_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "mcp_observability_test.py",
      "rc": 0,
      "note": "mcp_observability_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "mcp_resources_test.py",
      "rc": 0,
      "note": "mcp_resources_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "mcp_prompts_test.py",
      "rc": 0,
      "note": "mcp_prompts_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "mcp_project_config_test.py",
      "rc": 0,
      "note": "mcp_project_config_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "mcp_content_types_test.py",
      "rc": 0,
      "note": "mcp_content_types_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "mcp_image_save_test.py",
      "rc": 0,
      "note": "mcp_image_save_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "skill_catalog_test.py",
      "rc": 0,
      "note": "skill_catalog_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "git_diff_test.py",
      "rc": 0,
      "note": "git_diff_test.py 耗时 4.5s（退出码 0）"
    },
    {
      "suite": "git_log_test.py",
      "rc": 0,
      "note": "git_log_test.py 耗时 8.9s（退出码 0）"
    },
    {
      "suite": "git_blame_test.py",
      "rc": 0,
      "note": "git_blame_test.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "git_show_test.py",
      "rc": 0,
      "note": "git_show_test.py 耗时 5.3s（退出码 0）"
    },
    {
      "suite": "mcp_server_requests_test.py",
      "rc": 0,
      "note": "mcp_server_requests_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "budget_status_test.py",
      "rc": 0,
      "note": "budget_status_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "llm_cache_stats_test.py",
      "rc": 0,
      "note": "llm_cache_stats_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "session_search_tool_test.py",
      "rc": 0,
      "note": "session_search_tool_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "session_search_surfaces_test.py",
      "rc": 0,
      "note": "session_search_surfaces_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "session_search_rank_test.py",
      "rc": 0,
      "note": "session_search_rank_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "session_fork_test.py",
      "rc": 0,
      "note": "session_fork_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "lineage_tree_skills_stats_test.py",
      "rc": 0,
      "note": "lineage_tree_skills_stats_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "workspace_preview_test.py",
      "rc": 0,
      "note": "workspace_preview_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "openai_bridge_test.py",
      "rc": 0,
      "note": "openai_bridge_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "workspace_scoped_sessions_test.py",
      "rc": 0,
      "note": "workspace_scoped_sessions_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "workspace_files_test.py",
      "rc": 0,
      "note": "workspace_files_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "dsh_cmds_test.py",
      "rc": 0,
      "note": "dsh_cmds_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_dsh_sidebar_test.py",
      "rc": 0,
      "note": "tui_dsh_sidebar_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "mode_stop_cli_test.py",
      "rc": 0,
      "note": "mode_stop_cli_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tool_timeout_test.py",
      "rc": 0,
      "note": "tool_timeout_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "steer_lifecycle_test.py",
      "rc": 0,
      "note": "steer_lifecycle_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "vault_cli_test.py",
      "rc": 0,
      "note": "vault_cli_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "vault_aead_test.py",
      "rc": 0,
      "note": "vault_aead_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "trace_cli_test.py",
      "rc": 0,
      "note": "trace_cli_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "audit_cli_test.py",
      "rc": 0,
      "note": "audit_cli_test.py 耗时 98.8s（退出码 0）"
    },
    {
      "suite": "knowledge_test.py",
      "rc": 0,
      "note": "knowledge_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "rerank_test.py",
      "rc": 0,
      "note": "rerank_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "no_work_gate_test.py",
      "rc": 0,
      "note": "no_work_gate_test.py 耗时 3.0s（退出码 0）"
    },
    {
      "suite": "token_budget_test.py",
      "rc": 0,
      "note": "token_budget_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "turn_context_test.py",
      "rc": 0,
      "note": "turn_context_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "arch_port_multi_test.py",
      "rc": 0,
      "note": "arch_port_multi_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "sync_rule_extras_test.py",
      "rc": 0,
      "note": "sync_rule_extras_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "health_cross_device_test.py",
      "rc": 0,
      "note": "health_cross_device_test.py 耗时 2.9s（退出码 0）"
    },
    {
      "suite": "quickstart_plan_test.py",
      "rc": 0,
      "note": "quickstart_plan_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "dual_health_test.py",
      "rc": 0,
      "note": "dual_health_test.py 耗时 3.6s（退出码 0）"
    },
    {
      "suite": "startup_bench_test.py",
      "rc": 0,
      "note": "startup_bench_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "static_scan_guard_test.py",
      "rc": 0,
      "note": "static_scan_guard_test.py 耗时 127.4s（退出码 0）"
    },
    {
      "suite": "code_budget_test.py",
      "rc": 0,
      "note": "code_budget_test.py 耗时 10.8s（退出码 0）"
    },
    {
      "suite": "quality_gate_test.py",
      "rc": 0,
      "note": "quality_gate_test.py 耗时 0.1s（退出码 0），含 skip 标记"
    },
    {
      "suite": "arch_menu_test.py",
      "rc": 0,
      "note": "arch_menu_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "cost_digest_test.py",
      "rc": 0,
      "note": "cost_digest_test.py 耗时 4.5s（退出码 0）"
    },
    {
      "suite": "arch_cli_test.py",
      "rc": 0,
      "note": "arch_cli_test.py 耗时 10.5s（退出码 0）"
    },
    {
      "suite": "subagent_parity_test.py",
      "rc": 0,
      "note": "subagent_parity_test.py 耗时 2.0s（退出码 0）"
    },
    {
      "suite": "subagent_lease_test.py",
      "rc": 0,
      "note": "subagent_lease_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "router_test.py",
      "rc": 0,
      "note": "router_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "permission_gate_test.py",
      "rc": 0,
      "note": "permission_gate_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "permission_goal_autopilot_test.py",
      "rc": 0,
      "note": "permission_goal_autopilot_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "self_git_pull_result_test.py",
      "rc": 0,
      "note": "self_git_pull_result_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "auto_approve_security_test.py",
      "rc": 0,
      "note": "auto_approve_security_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "color_block_test.py",
      "rc": 0,
      "note": "color_block_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "shell_dialect_test.py",
      "rc": 0,
      "note": "shell_dialect_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "syntax_test.py",
      "rc": 0,
      "note": "syntax_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "highlight_test.py",
      "rc": 0,
      "note": "highlight_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "wrap_test.py",
      "rc": 0,
      "note": "wrap_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "table_kv_test.py",
      "rc": 0,
      "note": "table_kv_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "table_align_test.py",
      "rc": 0,
      "note": "table_align_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "think_box_test.py",
      "rc": 0,
      "note": "think_box_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "render_bug_test.py",
      "rc": 0,
      "note": "render_bug_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "render_refactor_test.py",
      "rc": 0,
      "note": "render_refactor_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "render_width_test.py",
      "rc": 0,
      "note": "render_width_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "data_root_test.py",
      "rc": 0,
      "note": "data_root_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "events_db_test.py",
      "rc": 0,
      "note": "events_db_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "events_filter_test.py",
      "rc": 0,
      "note": "events_filter_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "events_semantic_test.py",
      "rc": 0,
      "note": "events_semantic_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "events_proactive_test.py",
      "rc": 0,
      "note": "events_proactive_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "proactive_channel_test.py",
      "rc": 0,
      "note": "proactive_channel_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "proactive_outbox_api_test.py",
      "rc": 0,
      "note": "proactive_outbox_api_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "proactive_webhook_test.py",
      "rc": 0,
      "note": "proactive_webhook_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "proactive_stats_test.py",
      "rc": 0,
      "note": "proactive_stats_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "proactive_decisions_test.py",
      "rc": 0,
      "note": "proactive_decisions_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "sqlite_conn_test.py",
      "rc": 0,
      "note": "sqlite_conn_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "routes_smoke_test.py",
      "rc": 0,
      "note": "routes_smoke_test.py 耗时 3.5s（退出码 0）"
    },
    {
      "suite": "status_runtime_test.py",
      "rc": 0,
      "note": "status_runtime_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "trace_spans_test.py",
      "rc": 0,
      "note": "trace_spans_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "trace_stats_detail_test.py",
      "rc": 0,
      "note": "trace_stats_detail_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "session_count_cache_test.py",
      "rc": 0,
      "note": "session_count_cache_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "session_search_test.py",
      "rc": 0,
      "note": "session_search_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "rag_conn_test.py",
      "rc": 0,
      "note": "rag_conn_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "upload_surface_test.py",
      "rc": 0,
      "note": "upload_surface_test.py 耗时 2.0s（退出码 0）"
    },
    {
      "suite": "wal_checkpoint_test.py",
      "rc": 0,
      "note": "wal_checkpoint_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "logger_handle_test.py",
      "rc": 0,
      "note": "logger_handle_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "models_catalog_once_test.py",
      "rc": 0,
      "note": "models_catalog_once_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "power_mapping_test.py",
      "rc": 0,
      "note": "power_mapping_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "event_bus_backpressure_test.py",
      "rc": 0,
      "note": "event_bus_backpressure_test.py 耗时 7.7s（退出码 0）"
    },
    {
      "suite": "token_meta_test.py",
      "rc": 0,
      "note": "token_meta_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "test_tui_monitor.py",
      "rc": 0,
      "note": "test_tui_monitor.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "test_task_graph.py",
      "rc": 0,
      "note": "test_task_graph.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "test_event_bus.py",
      "rc": 0,
      "note": "test_event_bus.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "test_core_contract.py",
      "rc": 0,
      "note": "test_core_contract.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "test_superagent_runtime.py",
      "rc": 0,
      "note": "test_superagent_runtime.py 耗时 11.7s（退出码 0）"
    },
    {
      "suite": "superagent_tui_test.py",
      "rc": 0,
      "note": "superagent_tui_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "superagent_quit_stop_test.py",
      "rc": 0,
      "note": "superagent_quit_stop_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "test_session_manager.py",
      "rc": 0,
      "note": "test_session_manager.py 耗时 2.7s（退出码 0）"
    },
    {
      "suite": "concurrency_soak_test.py",
      "rc": 0,
      "note": "concurrency_soak_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "test_superagent_http.py",
      "rc": 0,
      "note": "test_superagent_http.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "task_honesty_test.py",
      "rc": 0,
      "note": "task_honesty_test.py 耗时 5.1s（退出码 0）"
    },
    {
      "suite": "tool_args_contract_test.py",
      "rc": 0,
      "note": "tool_args_contract_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tool_result_honesty_test.py",
      "rc": 0,
      "note": "tool_result_honesty_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tools_mobile_honesty_test.py",
      "rc": 0,
      "note": "tools_mobile_honesty_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "tools_security_honesty_test.py",
      "rc": 0,
      "note": "tools_security_honesty_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "classifier_security_rules_test.py",
      "rc": 0,
      "note": "classifier_security_rules_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "classifier_sensitive_path_test.py",
      "rc": 0,
      "note": "classifier_sensitive_path_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "config_tools_redaction_test.py",
      "rc": 0,
      "note": "config_tools_redaction_test.py 耗时 10.4s（退出码 0）"
    },
    {
      "suite": "permission_matrix_test.py",
      "rc": 0,
      "note": "permission_matrix_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "permission_option_semantics_test.py",
      "rc": 0,
      "note": "permission_option_semantics_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "permission_boundary_notes_test.py",
      "rc": 0,
      "note": "permission_boundary_notes_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "self_upgrade_test.py",
      "rc": 0,
      "note": "self_upgrade_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "monitor_no_source_test.py",
      "rc": 0,
      "note": "monitor_no_source_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "orphan_modules_test.py",
      "rc": 0,
      "note": "orphan_modules_test.py 耗时 5.5s（退出码 0）"
    },
    {
      "suite": "tool_risk_coverage_test.py",
      "rc": 0,
      "note": "tool_risk_coverage_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "truncation_single_source_test.py",
      "rc": 0,
      "note": "truncation_single_source_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "self_upgrade_pending_verify_test.py",
      "rc": 0,
      "note": "self_upgrade_pending_verify_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "turn_events_test.py",
      "rc": 0,
      "note": "turn_events_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "plugin_trust_test.py",
      "rc": 0,
      "note": "plugin_trust_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "subagent_kernel_test.py",
      "rc": 0,
      "note": "subagent_kernel_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "subagent_registry_test.py",
      "rc": 0,
      "note": "subagent_registry_test.py 耗时 3.0s（退出码 0）"
    },
    {
      "suite": "redaction_test.py",
      "rc": 0,
      "note": "redaction_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "storage_consistency_test.py",
      "rc": 0,
      "note": "storage_consistency_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "memory_schema_test.py",
      "rc": 0,
      "note": "memory_schema_test.py 耗时 4.7s（退出码 0）"
    },
    {
      "suite": "team_board_test.py",
      "rc": 0,
      "note": "team_board_test.py 耗时 2.1s（退出码 0）"
    },
    {
      "suite": "layering_test.py",
      "rc": 0,
      "note": "layering_test.py 耗时 6.2s（退出码 0）"
    },
    {
      "suite": "files_boundary_test.py",
      "rc": 0,
      "note": "files_boundary_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "last_workspace_test.py",
      "rc": 0,
      "note": "last_workspace_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "sidebar_toggle_test.py",
      "rc": 0,
      "note": "sidebar_toggle_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "esc_settings_interrupt_test.py",
      "rc": 0,
      "note": "esc_settings_interrupt_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_i18n_test.py",
      "rc": 0,
      "note": "tui_i18n_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_settings_split_test.py",
      "rc": 0,
      "note": "tui_settings_split_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_paste_merge_test.py",
      "rc": 0,
      "note": "tui_paste_merge_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "tui_ctx_live_test.py",
      "rc": 0,
      "note": "tui_ctx_live_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_ask_draft_test.py",
      "rc": 0,
      "note": "tui_ask_draft_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "cli_subcommands_test.py",
      "rc": 0,
      "note": "cli_subcommands_test.py 耗时 14.6s（退出码 0）"
    },
    {
      "suite": "cli_help_snapshot_test.py",
      "rc": 0,
      "note": "cli_help_snapshot_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "data_backup_test.py",
      "rc": 0,
      "note": "data_backup_test.py 耗时 6.0s（退出码 0）"
    },
    {
      "suite": "autonomy_limits_test.py",
      "rc": 0,
      "note": "autonomy_limits_test.py 耗时 4.8s（退出码 0）"
    },
    {
      "suite": "session_handoff_e2e_test.py",
      "rc": 0,
      "note": "session_handoff_e2e_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "inflight_tool_checkpoint_test.py",
      "rc": 0,
      "note": "inflight_tool_checkpoint_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "handoff_security_test.py",
      "rc": 0,
      "note": "handoff_security_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "lesson_lifecycle_test.py",
      "rc": 0,
      "note": "lesson_lifecycle_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "dispatch_degrade_test.py",
      "rc": 0,
      "note": "dispatch_degrade_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "win_tools_p0_test.py",
      "rc": 0,
      "note": "win_tools_p0_test.py 耗时 8.7s（退出码 0）"
    },
    {
      "suite": "budget_forecast_test.py",
      "rc": 0,
      "note": "budget_forecast_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "check_launchers_test.py",
      "rc": 1,
      "note": "check_launchers_test.py 耗时 2.2s（退出码 1）"
    },
    {
      "suite": "context_budget_trim_test.py",
      "rc": 0,
      "note": "context_budget_trim_test.py 耗时 117.0s（退出码 0）"
    },
    {
      "suite": "eval_capability_split_test.py",
      "rc": 0,
      "note": "eval_capability_split_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "graphics_frame_test.py",
      "rc": 0,
      "note": "graphics_frame_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "handoff_context_test.py",
      "rc": 0,
      "note": "handoff_context_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "lessons_test.py",
      "rc": 0,
      "note": "lessons_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "peer_router_test.py",
      "rc": 0,
      "note": "peer_router_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "resume_e2e_test.py",
      "rc": 0,
      "note": "resume_e2e_test.py 耗时 7.0s（退出码 0）"
    },
    {
      "suite": "session_lease_test.py",
      "rc": 0,
      "note": "session_lease_test.py 耗时 5.1s（退出码 0）"
    },
    {
      "suite": "task_graph_isolation_test.py",
      "rc": 0,
      "note": "task_graph_isolation_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tool_scheduler_test.py",
      "rc": 1,
      "note": "tool_scheduler_test.py 耗时 2.1s（退出码 1）"
    },
    {
      "suite": "trace_test.py",
      "rc": 0,
      "note": "trace_test.py 耗时 6.1s（退出码 0）"
    },
    {
      "suite": "triggers_test.py",
      "rc": 0,
      "note": "triggers_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "tui_input_multiline_test.py",
      "rc": 0,
      "note": "tui_input_multiline_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_monitor_v2_test.py",
      "rc": 0,
      "note": "tui_monitor_v2_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "turn_budget_test.py",
      "rc": 0,
      "note": "turn_budget_test.py 耗时 4.2s（退出码 0）"
    },
    {
      "suite": "ui_zero_width_test.py",
      "rc": 0,
      "note": "ui_zero_width_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "agent_router_test.py",
      "rc": 0,
      "note": "agent_router_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "approval_memory_test.py",
      "rc": 0,
      "note": "approval_memory_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "approval_test.py",
      "rc": 0,
      "note": "approval_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "approval_ticket_test.py",
      "rc": 0,
      "note": "approval_ticket_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "arg_parser_test.py",
      "rc": 0,
      "note": "arg_parser_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "audit_export_test.py",
      "rc": 0,
      "note": "audit_export_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "audit_trace_test.py",
      "rc": 0,
      "note": "audit_trace_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "autonomy_policy_test.py",
      "rc": 0,
      "note": "autonomy_policy_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "budget_guard_test.py",
      "rc": 0,
      "note": "budget_guard_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "capability_matrix_test.py",
      "rc": 0,
      "note": "capability_matrix_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "capability_negotiation_test.py",
      "rc": 0,
      "note": "capability_negotiation_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "checkpoint_store_test.py",
      "rc": 0,
      "note": "checkpoint_store_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "checkpoint_test.py",
      "rc": 0,
      "note": "checkpoint_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "clipboard_bridge_test.py",
      "rc": 0,
      "note": "clipboard_bridge_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "command_palette_test.py",
      "rc": 0,
      "note": "command_palette_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "config_hot_reload_test.py",
      "rc": 0,
      "note": "config_hot_reload_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "config_layers_test.py",
      "rc": 0,
      "note": "config_layers_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "conflict_resolver_test.py",
      "rc": 0,
      "note": "conflict_resolver_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "cost_meter_test.py",
      "rc": 0,
      "note": "cost_meter_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "dag_analysis_test.py",
      "rc": 0,
      "note": "dag_analysis_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "degraded_mode_test.py",
      "rc": 0,
      "note": "degraded_mode_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "dep_order_test.py",
      "rc": 0,
      "note": "dep_order_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "error_hints_test.py",
      "rc": 0,
      "note": "error_hints_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "event_journal_test.py",
      "rc": 0,
      "note": "event_journal_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "event_replay_test.py",
      "rc": 0,
      "note": "event_replay_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "failure_ledger_test.py",
      "rc": 0,
      "note": "failure_ledger_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "fuzzy_suggest_test.py",
      "rc": 0,
      "note": "fuzzy_suggest_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "gfx_test.py",
      "rc": 0,
      "note": "gfx_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "handoff_plan_test.py",
      "rc": 0,
      "note": "handoff_plan_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "handoff_protocol_test.py",
      "rc": 0,
      "note": "handoff_protocol_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "heartbeat_test.py",
      "rc": 0,
      "note": "heartbeat_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "idempotency_ledger_test.py",
      "rc": 0,
      "note": "idempotency_ledger_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "layout_width_test.py",
      "rc": 0,
      "note": "layout_width_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "lesson_index_test.py",
      "rc": 0,
      "note": "lesson_index_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "lesson_store_test.py",
      "rc": 0,
      "note": "lesson_store_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "log_levels_test.py",
      "rc": 0,
      "note": "log_levels_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "memory_store_test.py",
      "rc": 0,
      "note": "memory_store_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "metrics_aggregate_test.py",
      "rc": 0,
      "note": "metrics_aggregate_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "notification_queue_test.py",
      "rc": 0,
      "note": "notification_queue_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "offline_queue_test.py",
      "rc": 0,
      "note": "offline_queue_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "output_truncator_test.py",
      "rc": 0,
      "note": "output_truncator_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "patch_applier_test.py",
      "rc": 0,
      "note": "patch_applier_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "path_sandbox_test.py",
      "rc": 0,
      "note": "path_sandbox_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "plan_cache_test.py",
      "rc": 0,
      "note": "plan_cache_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "plan_review_test.py",
      "rc": 0,
      "note": "plan_review_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "plugin_manifest_test.py",
      "rc": 0,
      "note": "plugin_manifest_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "process_probe_test.py",
      "rc": 0,
      "note": "process_probe_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "rate_limiter_test.py",
      "rc": 0,
      "note": "rate_limiter_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "resource_quota_test.py",
      "rc": 0,
      "note": "resource_quota_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "retry_policy_test.py",
      "rc": 0,
      "note": "retry_policy_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "rollback_plan_test.py",
      "rc": 0,
      "note": "rollback_plan_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "secret_redactor_test.py",
      "rc": 0,
      "note": "secret_redactor_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "self_eval_test.py",
      "rc": 0,
      "note": "self_eval_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "session_grid_test.py",
      "rc": 0,
      "note": "session_grid_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "session_index_test.py",
      "rc": 0,
      "note": "session_index_test.py 耗时 5.9s（退出码 0）"
    },
    {
      "suite": "session_snapshot_migrate_test.py",
      "rc": 0,
      "note": "session_snapshot_migrate_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "spend_predictor_test.py",
      "rc": 0,
      "note": "spend_predictor_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "step_ledger_test.py",
      "rc": 0,
      "note": "step_ledger_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "test_cost_model.py",
      "rc": 0,
      "note": "test_cost_model.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "text_table_test.py",
      "rc": 0,
      "note": "text_table_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "time_budget_slicer_test.py",
      "rc": 0,
      "note": "time_budget_slicer_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tool_registry_v2_test.py",
      "rc": 0,
      "note": "tool_registry_v2_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tool_result_cache_test.py",
      "rc": 0,
      "note": "tool_result_cache_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tool_schema_test.py",
      "rc": 0,
      "note": "tool_schema_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_quantize_test.py",
      "rc": 0,
      "note": "tui_quantize_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_supervisor_test.py",
      "rc": 0,
      "note": "tui_supervisor_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_tool_badge_test.py",
      "rc": 0,
      "note": "tui_tool_badge_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "backoff_schedule_test.py",
      "rc": 0,
      "note": "backoff_schedule_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "core_context_pack_test.py",
      "rc": 0,
      "note": "core_context_pack_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "device_clock_test.py",
      "rc": 0,
      "note": "device_clock_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "progress_bar_test.py",
      "rc": 0,
      "note": "progress_bar_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "task_queue_test.py",
      "rc": 0,
      "note": "task_queue_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "session_manager_test.py",
      "rc": 0,
      "note": "session_manager_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "task_graph_test.py",
      "rc": 0,
      "note": "task_graph_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "panels_progress_bar_test.py",
      "rc": 0,
      "note": "panels_progress_bar_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "command_completion_parity_test.py",
      "rc": 0,
      "note": "command_completion_parity_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "egress_policy_test.py",
      "rc": 0,
      "note": "egress_policy_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "goal_config_binding_test.py",
      "rc": 1,
      "note": "goal_config_binding_test.py 耗时 0.3s（退出码 1）"
    },
    {
      "suite": "handoff_transport_test.py",
      "rc": 0,
      "note": "handoff_transport_test.py 耗时 3.6s（退出码 0）"
    },
    {
      "suite": "i18n_glossary_test.py",
      "rc": 0,
      "note": "i18n_glossary_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "i18n_parity_test.py",
      "rc": 0,
      "note": "i18n_parity_test.py 耗时 22.0s（退出码 0）"
    },
    {
      "suite": "i18n_zh_simplified_test.py",
      "rc": 0,
      "note": "i18n_zh_simplified_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "i18n_keyref_test.py",
      "rc": 0,
      "note": "i18n_keyref_test.py 耗时 11.9s（退出码 0）"
    },
    {
      "suite": "self_eval_gate_core_test.py",
      "rc": 0,
      "note": "self_eval_gate_core_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "self_eval_gate_scorer_test.py",
      "rc": 0,
      "note": "self_eval_gate_scorer_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "test_spinner.py",
      "rc": 0,
      "note": "test_spinner.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "test_thinking_log.py",
      "rc": 0,
      "note": "test_thinking_log.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "theme_tokens_test.py",
      "rc": 0,
      "note": "theme_tokens_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tools_crosscut_test.py",
      "rc": 0,
      "note": "tools_crosscut_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "tools_routes_v2_test.py",
      "rc": 0,
      "note": "tools_routes_v2_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_box_test.py",
      "rc": 0,
      "note": "tui_box_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_codeblock_copy_test.py",
      "rc": 0,
      "note": "tui_codeblock_copy_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_dialog_width_test.py",
      "rc": 0,
      "note": "tui_dialog_width_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_dirty_test.py",
      "rc": 0,
      "note": "tui_dirty_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_drag_release_lost_test.py",
      "rc": 0,
      "note": "tui_drag_release_lost_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_focus_test.py",
      "rc": 0,
      "note": "tui_focus_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_mouse_release_test.py",
      "rc": 0,
      "note": "tui_mouse_release_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_perf_bench_test.py",
      "rc": 0,
      "note": "tui_perf_bench_test.py 耗时 9.3s（退出码 0）"
    },
    {
      "suite": "tui_selection_invariant_test.py",
      "rc": 0,
      "note": "tui_selection_invariant_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_solid_capsule_test.py",
      "rc": 0,
      "note": "tui_solid_capsule_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_table_v2_test.py",
      "rc": 0,
      "note": "tui_table_v2_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_viewport_test.py",
      "rc": 0,
      "note": "tui_viewport_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_widgets_test.py",
      "rc": 0,
      "note": "tui_widgets_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "ui_text_test.py",
      "rc": 0,
      "note": "ui_text_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "ui_tokens_doc_test.py",
      "rc": 0,
      "note": "ui_tokens_doc_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "ui_toolmap_test.py",
      "rc": 0,
      "note": "ui_toolmap_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "width_single_source_test.py",
      "rc": 0,
      "note": "width_single_source_test.py 耗时 8.4s（退出码 0）"
    }
  ],
  "offline": false,
  "timeout": 120.0
}
############ 有测试失败 ############

```