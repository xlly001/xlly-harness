# R145 后 QUICK 真实根口径：575 套 / 573 过 / 2 红

> 原日志：`r145-quick-realroot-2red.log`；SHA256：`2CC9712891EC7FFAB6ABD0B2DC8A59994D72CB342D7EDA34846B4EFED90297FF`。
> 未设置 XLLY_DATA（使用便携根配置）；run_quick 统一 TMP/TEMP。
> 红：check_launchers_test（0.46.0 未提交版本位 vs 0.45.2 根文档）、tool_scheduler_test（append_file caution vs 旧 critical 断言）。

```text
[*] 解释器：C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe
[*] 测试根：C:\xlly\xlly-portable\xlly-harness
[*] 临时根：C:\xlly\xlly-portable\runtime\tmp（已强制注入 TMPDIR/TEMP/TMP）
[*] 共 575 个套件（快组）（单套件超时 120 s）
[*] adb = C:\xlly\xlly-portable\runtime\platform-tools\adb.exe（自动发现，已注入子进程 ADB/PATH）

############ smoke_test.py ############
[门禁·观察] smoke_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-smoke-token-iy4_arzi  ino=4503599628310115
smoke_test.py 耗时 1.2s（退出码 0）

############ manifest_test.py ############
manifest_test.py 耗时 3.8s（退出码 0）

############ ai_docs_test.py ############
ai_docs_test.py 耗时 18.1s（退出码 0）

############ session_autoname_test.py ############
session_autoname_test.py 耗时 0.4s（退出码 0）

############ sync_all_test.py ############
sync_all_test.py 耗时 0.4s（退出码 0）

############ repo_hygiene_test.py ############
repo_hygiene_test.py 耗时 0.1s（退出码 0）

############ sync_contract_test.py ############
sync_contract_test.py 耗时 0.2s（退出码 0）

############ ssh_argv_test.py ############
ssh_argv_test.py 耗时 0.1s（退出码 0）

############ protocol_contract_test.py ############
protocol_contract_test.py 耗时 0.2s（退出码 0）

############ device_id_test.py ############
device_id_test.py 耗时 0.3s（退出码 0）

############ agents_lang_identity_test.py ############
agents_lang_identity_test.py 耗时 0.3s（退出码 0）

############ agents_lang_task_result_test.py ############
[门禁·观察] agents_lang_task_result_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-taskresult-ooot1xhg  ino=3659174698178152
agents_lang_task_result_test.py 耗时 0.4s（退出码 0）

############ secret_perm_test.py ############
secret_perm_test.py 耗时 0.3s（退出码 0）

############ cli_command_registry_test.py ############
cli_command_registry_test.py 耗时 0.5s（退出码 0）

############ block_audit.py ############
block_audit.py 耗时 0.3s（退出码 0）

############ behavior_test.py ############
behavior_test.py 耗时 16.6s（退出码 0）

############ args_validation_test.py ############
args_validation_test.py 耗时 0.6s（退出码 0）

############ turn_admission_test.py ############
turn_admission_test.py 耗时 2.2s（退出码 0）

############ tool_cache_test.py ############
tool_cache_test.py 耗时 0.7s（退出码 0）

############ proactive_test.py ############
proactive_test.py 耗时 0.8s（退出码 0）

############ context_importance_test.py ############
context_importance_test.py 耗时 0.1s（退出码 0）

############ context_budget_test.py ############
context_budget_test.py 耗时 0.8s（退出码 0）

############ ctxcache_test.py ############
ctxcache_test.py 耗时 1.2s（退出码 0）

############ context_layers_test.py ############
context_layers_test.py 耗时 0.9s（退出码 0）

############ resume_journal_test.py ############
resume_journal_test.py 耗时 0.7s（退出码 0）

############ resume_prompt_test.py ############
resume_prompt_test.py 耗时 0.3s（退出码 0）

############ step_journal_test.py ############
step_journal_test.py 耗时 0.3s（退出码 0）

############ resume_inject_test.py ############
resume_inject_test.py 耗时 0.5s（退出码 0）

############ watchdog_test.py ############
[门禁·观察] watchdog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-wd-7o3iir4f  ino=17169973580289650
watchdog_test.py 耗时 0.8s（退出码 0）

############ scheduler_async_test.py ############
scheduler_async_test.py 耗时 2.8s（退出码 0）

############ restart_chain_test.py ############
restart_chain_test.py 耗时 0.5s（退出码 0）

############ api_robustness_test.py ############
api_robustness_test.py 耗时 0.2s（退出码 0）

############ server_security_test.py ############
[门禁·观察] server_security_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_sec_test_gji02z24  ino=57420895249913459
    [+] [dir] root-tmp:xlly_static_mime_cwhp1aan  ino=1688849861203578
server_security_test.py 耗时 4.5s（退出码 0）

############ rate_limit_localhost_test.py ############
[门禁·观察] rate_limit_localhost_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rl_enforce_e0kpd0os  ino=844424931071672
    [+] [dir] root-tmp:xlly_rl_exempt_7tmumhbc  ino=1407374884492956
rate_limit_localhost_test.py 耗时 4.1s（退出码 0）

############ rate_limit_lan_test.py ############
rate_limit_lan_test.py 耗时 0.5s（退出码 0）

############ web_config_set_test.py ############
web_config_set_test.py 耗时 0.1s（退出码 0）

############ git_diff_route_test.py ############
[门禁·观察] git_diff_route_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-gitdiff-5zr3vrro  ino=844424931071701
git_diff_route_test.py 耗时 2.1s（退出码 0）

############ server_i18n_guard_test.py ############
server_i18n_guard_test.py 耗时 0.4s（退出码 0）

############ session_truth_test.py ############
[门禁·观察] session_truth_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesstruth-5j2heb95  ino=1125899907782360
session_truth_test.py 耗时 1.1s（退出码 0）

############ ask_user_test.py ############
ask_user_test.py 耗时 7.4s（退出码 0）

############ ask_user_flow_test.py ############
ask_user_flow_test.py 耗时 0.2s（退出码 0）

############ live_tty_test.py ############
live_tty_test.py 耗时 0.0s（退出码 0）

############ live_progress_test.py ############
live_progress_test.py 耗时 6.2s（退出码 0）

############ p1_split_semantics_test.py ############
p1_split_semantics_test.py 耗时 0.5s（退出码 0）

############ code_hl_render_test.py ############
code_hl_render_test.py 耗时 0.6s（退出码 0）

############ cli_ui_spec_test.py ############
cli_ui_spec_test.py 耗时 0.2s（退出码 0）

############ cli_code_block_test.py ############
cli_code_block_test.py 耗时 0.2s（退出码 0）

############ cli_body_render_test.py ############
cli_body_render_test.py 耗时 0.5s（退出码 0）

############ cli_tool_render_test.py ############
cli_tool_render_test.py 耗时 0.2s（退出码 0）

############ cli_blocks_render_test.py ############
cli_blocks_render_test.py 耗时 0.3s（退出码 0）

############ cli_run_test.py ############
cli_run_test.py 耗时 0.4s（退出码 0）

############ eval_harness_test.py ############
eval_harness_test.py 耗时 0.5s（退出码 0）

############ eval_proactive_gate_test.py ############
eval_proactive_gate_test.py 耗时 1.1s（退出码 0）

############ eval_memory_recall_test.py ############
[门禁·观察] eval_memory_recall_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-emem-7e8w09_q  ino=8444249302226607
eval_memory_recall_test.py 耗时 2.1s（退出码 0）

############ eval_baseline_test.py ############
eval_baseline_test.py 耗时 2.6s（退出码 0）

############ eval_last_api_test.py ############
eval_last_api_test.py 耗时 0.7s（退出码 0）

############ eval_run_api_test.py ############
eval_run_api_test.py 耗时 2.6s（退出码 0）

############ eval_gate_test.py ############
[门禁·观察] eval_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-egate-bu9dnnit  ino=24206847998056193
eval_gate_test.py 耗时 0.6s（退出码 0）

############ self_eval_gate_test.py ############
self_eval_gate_test.py 耗时 0.5s（退出码 0）

############ eval_compact_quality_test.py ############
eval_compact_quality_test.py 耗时 0.9s（退出码 0）

############ memory_noise_filter_test.py ############
memory_noise_filter_test.py 耗时 0.1s（退出码 0）

############ memory_layer_hint_test.py ############
[门禁·观察] memory_layer_hint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lhint-n5vh53ta  ino=9288674232391429
memory_layer_hint_test.py 耗时 1.2s（退出码 0）

############ memory_audit_test.py ############
[门禁·观察] memory_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memau-ao39_xzw  ino=8725724278970122
memory_audit_test.py 耗时 1.3s（退出码 0）

############ memory_remediate_test.py ############
[门禁·观察] memory_remediate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mrem-wx5ezfbs  ino=3096224744757012
memory_remediate_test.py 耗时 1.4s（退出码 0）

############ memory_graph_api_test.py ############
memory_graph_api_test.py 耗时 0.9s（退出码 0）

############ cli_slash_sessions_test.py ############
cli_slash_sessions_test.py 耗时 0.2s（退出码 0）

############ launcher_cli_test.py ############
launcher_cli_test.py 耗时 4.5s（退出码 0）

############ launcher_menu_standard_test.py ############
launcher_menu_standard_test.py 耗时 0.0s（退出码 0）

############ model_switch_test.py ############
[门禁·观察] model_switch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mswitch-bwp7c7pi  ino=1970324837914398
model_switch_test.py 耗时 8.7s（退出码 0）

############ cli_help_surface_test.py ############
cli_help_surface_test.py 耗时 0.2s（退出码 0）

############ tui_render_test.py ############
tui_render_test.py 耗时 1.2s（退出码 0）

############ tui_app_test.py ############
[门禁·观察] tui_app_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-exp-cvf0t2zu  ino=844424931071796
    [+] [dir] root-tmp:xlly-fav-90gxlv_n  ino=844424931071801
    [+] [dir] root-tmp:xlly-hist-k6qjf6zl  ino=844424931071802
    [+] [dir] root-tmp:xlly-img-lh_fzrob  ino=562949954361149
    [+] [dir] root-tmp:xlly-init-k6ahq7ge  ino=562949954361143
tui_app_test.py 耗时 24.2s（退出码 0）

############ tui_tool_flood_test.py ############
tui_tool_flood_test.py 耗时 0.9s（退出码 0）

############ tui_semantic_color_icon_test.py ############
tui_semantic_color_icon_test.py 耗时 0.8s（退出码 0）

############ tui_table_render_test.py ############
tui_table_render_test.py 耗时 0.5s（退出码 0）

############ tui_data_table_render_test.py ############
tui_data_table_render_test.py 耗时 0.6s（退出码 0）

############ tui_display_bugfix_test.py ############
tui_display_bugfix_test.py 耗时 0.9s（退出码 0）

############ tui_hit_click_bugfix_test.py ############
[门禁·观察] tui_hit_click_bugfix_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_click_9j47mfug  ino=2251799814625087
tui_hit_click_bugfix_test.py 耗时 2.2s（退出码 0）

############ tui_session_scope_bugfix_test.py ############
tui_session_scope_bugfix_test.py 耗时 0.7s（退出码 0）

############ tui_state_bugfix_test.py ############
tui_state_bugfix_test.py 耗时 0.7s（退出码 0）

############ render_graphics_test.py ############
render_graphics_test.py 耗时 0.5s（退出码 0）

############ tui_code_block_copy_test.py ############
tui_code_block_copy_test.py 耗时 0.7s（退出码 0）

############ tui_drag_abort_test.py ############
tui_drag_abort_test.py 耗时 1.0s（退出码 0）

############ tui_copy_clean_source_test.py ############
tui_copy_clean_source_test.py 耗时 0.8s（退出码 0）

############ tui_copy_osc52_test.py ############
tui_copy_osc52_test.py 耗时 0.5s（退出码 0）

############ tui_session_isolation_test.py ############
tui_session_isolation_test.py 耗时 1.3s（退出码 0）

############ tui_native2_exit_interrupt_test.py ############
[门禁·观察] tui_native2_exit_interrupt_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tui2-exit-d649y0t_  ino=2533274791335748
tui_native2_exit_interrupt_test.py 耗时 0.2s（退出码 0）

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
tui_settings_audit_test.py 耗时 1.0s（退出码 0）

############ tui_perf_panel_test.py ############
[门禁·观察] tui_perf_panel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tuiperf-indxmtgf  ino=5066549581731656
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
tui_settings_full_test.py 耗时 1.2s（退出码 0）

############ agentlang_settings_group_test.py ############
agentlang_settings_group_test.py 耗时 0.4s（退出码 0）

############ settings_cli_tui_parity_test.py ############
settings_cli_tui_parity_test.py 耗时 0.3s（退出码 0）

############ session_chips_test.py ############
session_chips_test.py 耗时 0.8s（退出码 0）

############ tui_terminal_adapter_test.py ############
tui_terminal_adapter_test.py 耗时 0.4s（退出码 0）

############ tui_platform_guard_test.py ############
tui_platform_guard_test.py 耗时 0.1s（退出码 0）

############ platform_concentration_test.py ############
platform_concentration_test.py 耗时 8.5s（退出码 0）

############ platform_capabilities_test.py ############
platform_capabilities_test.py 耗时 0.2s（退出码 0）

############ tui_terminal_matrix_test.py ############
tui_terminal_matrix_test.py 耗时 0.2s（退出码 0）

############ tui_dialog_contract_test.py ############
tui_dialog_contract_test.py 耗时 1.6s（退出码 0）

############ tui_esc_button_test.py ############
tui_esc_button_test.py 耗时 4.5s（退出码 0）

############ tui_goal_progress_test.py ############
tui_goal_progress_test.py 耗时 0.8s（退出码 0）

############ tui_client_contract_test.py ############
tui_client_contract_test.py 耗时 2.3s（退出码 0）

############ tui_module_split_test.py ############
tui_module_split_test.py 耗时 0.6s（退出码 0）

############ tui_footer_anchor_test.py ############
tui_footer_anchor_test.py 耗时 1.1s（退出码 0）

############ tui_escape_injection_test.py ############
tui_escape_injection_test.py 耗时 1.4s（退出码 0）

############ optional_deps_test.py ############
optional_deps_test.py 耗时 3.7s（退出码 0）

############ locked_aead_test.py ############
[门禁·观察] locked_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaead-orjm76n6  ino=2533274791335759
locked_aead_test.py 耗时 2.4s（退出码 0）

############ tui_prompt_input_test.py ############
[门禁·观察] tui_prompt_input_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_prompt_input_9z1eqooa  ino=844424931071832
    [+] [dir] root-tmp:xlly_prompt_input_bh138ih0  ino=1688849861203792
    [+] [dir] root-tmp:xlly_prompt_input_v2367_g8  ino=844424931071828
tui_prompt_input_test.py 耗时 0.6s（退出码 0）

############ client_transport_test.py ############
client_transport_test.py 耗时 3.9s（退出码 0）

############ render_markdown_test.py ############
render_markdown_test.py 耗时 0.4s（退出码 0）

############ config_toml_parse_test.py ############
config_toml_parse_test.py 耗时 0.4s（退出码 0）

############ server_asgi_test.py ############
server_asgi_test.py 耗时 0.8s（退出码 0），含 skip 标记

############ client_stream_live_test.py ############
client_stream_live_test.py 耗时 1.8s（退出码 0）

############ cli_stream_preview_test.py ############
cli_stream_preview_test.py 耗时 0.4s（退出码 0）

############ longterm_memory_test.py ############
[门禁·观察] longterm_memory_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ltmem-at1d_tw9  ino=1688849861203801
longterm_memory_test.py 耗时 2.8s（退出码 0）

############ memory_recall_rank_test.py ############
[门禁·观察] memory_recall_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memrank-jllbg3zr  ino=1407374884493151
memory_recall_rank_test.py 耗时 0.9s（退出码 0）

############ query_expand_test.py ############
[门禁·观察] query_expand_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-qexp-t_pavf3j  ino=1407374884493156
query_expand_test.py 耗时 0.9s（退出码 0）

############ memory_graph_test.py ############
memory_graph_test.py 耗时 0.5s（退出码 0）

############ tui_progress_test.py ############
[门禁·观察] tui_progress_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progress-7elsajrm  ino=3659174698178412
tui_progress_test.py 耗时 0.8s（退出码 0）

############ tui_hit_geometry_test.py ############
[门禁·观察] tui_hit_geometry_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_geo_7b6qhc_0  ino=844424931071860
tui_hit_geometry_test.py 耗时 1.2s（退出码 0）

############ tui_click_dispatch_test.py ############
tui_click_dispatch_test.py 耗时 1.0s（退出码 0）

############ tui_turn_visibility_test.py ############
[门禁·观察] tui_turn_visibility_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_turn_status_sy3oyp8l  ino=844424931071864
tui_turn_visibility_test.py 耗时 0.9s（退出码 0）

############ tui_glyph_encoding_test.py ############
[门禁·观察] tui_glyph_encoding_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_glyph_enc_hittp0qx  ino=844424931071869
tui_glyph_encoding_test.py 耗时 0.7s（退出码 0）

############ model_add_page_test.py ############
[门禁·观察] model_add_page_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-addmodel-x6g45x3f  ino=844424931071873
    [+] [dir] root-tmp:xlly-mkey-ozw5wt8l  ino=562949954361221
model_add_page_test.py 耗时 1.1s（退出码 0）

############ model_cfg_string_shape_test.py ############
[门禁·观察] model_cfg_string_shape_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgshape-4azpee45  ino=1407374884493191
    [+] [dir] root-tmp:xlly-mkey-twas34ea  ino=562949954361227
model_cfg_string_shape_test.py 耗时 0.8s（退出码 0）

############ config_write_guard_test.py ############
[门禁·观察] config_write_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-tccpmefh  ino=562949954361233
    [+] [dir] root-tmp:xlly-writeguard-n69b1_rn  ino=1407374884493197
config_write_guard_test.py 耗时 1.3s（退出码 0）

############ web_providers_test.py ############
[门禁·观察] web_providers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-webprov-zovkjhc9  ino=844424931071894
web_providers_test.py 耗时 2.5s（退出码 0）

############ tui_setting_pages_test.py ############
tui_setting_pages_test.py 耗时 1.4s（退出码 0）

############ settings_wired_toggles_test.py ############
settings_wired_toggles_test.py 耗时 0.6s（退出码 0）

############ settings_not_hollow_test.py ############
settings_not_hollow_test.py 耗时 0.4s（退出码 0）

############ cloud_tty_regression_test.py ############
cloud_tty_regression_test.py 耗时 0.5s（退出码 0）

############ model_state_test.py ############
model_state_test.py 耗时 0.3s（退出码 0）

############ model_key_store_test.py ############
[门禁·观察] model_key_store_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-ddt0cc8n  ino=844424931071900
model_key_store_test.py 耗时 2.4s（退出码 0）

############ tui_depth_test.py ############
tui_depth_test.py 耗时 0.4s（退出码 0）

############ tui_mode_display_test.py ############
tui_mode_display_test.py 耗时 0.8s（退出码 0）

############ tui_auto_session_test.py ############
tui_auto_session_test.py 耗时 0.8s（退出码 0）

############ tui_block_width_test.py ############
tui_block_width_test.py 耗时 0.4s（退出码 0）

############ tui_ui_fixes_test.py ############
tui_ui_fixes_test.py 耗时 1.1s（退出码 0）

############ tui_display_audit.py ############
tui_display_audit.py 耗时 3.9s（退出码 0）

############ tui_menu_audit.py ############
tui_menu_audit.py 耗时 6.9s（退出码 0）

############ tui_button_audit.py ############
tui_button_audit.py 耗时 1.5s（退出码 0）

############ tui_perf_test.py ############
tui_perf_test.py 耗时 1.2s（退出码 0）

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
    [+] [dir] root-tmp:xllycors-hqkz4ur2  ino=3377699721434990
cors_allow_test.py 耗时 0.4s（退出码 0）

############ shell_auto_test.py ############
shell_auto_test.py 耗时 6.5s（退出码 0）

############ wrap_guard_test.py ############
wrap_guard_test.py 耗时 0.1s（退出码 0）

############ reasoning_guard_test.py ############
reasoning_guard_test.py 耗时 0.3s（退出码 0）

############ project_rules_test.py ############
project_rules_test.py 耗时 0.4s（退出码 0）

############ event_coverage_test.py ############
event_coverage_test.py 耗时 0.3s（退出码 0）

############ completion_test.py ############
completion_test.py 耗时 0.1s（退出码 0）

############ lineedit_test.py ############
lineedit_test.py 耗时 0.2s（退出码 0）

############ lineedit_shared_test.py ############
lineedit_shared_test.py 耗时 0.1s（退出码 0）

############ cli_history_test.py ############
cli_history_test.py 耗时 0.2s（退出码 0）

############ search_test.py ############
search_test.py 耗时 0.2s（退出码 0）

############ turn_snapshot_test.py ############
turn_snapshot_test.py 耗时 3.9s（退出码 0）

############ preset_audit_test.py ############
[门禁·观察] preset_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bom_cti9sg8l  ino=3940649674889129
preset_audit_test.py 耗时 0.9s（退出码 0）

############ no_new_deps_test.py ############
no_new_deps_test.py 耗时 4.5s（退出码 0）

############ double_confirm_test.py ############
double_confirm_test.py 耗时 0.1s（退出码 0）

############ compact_noise_test.py ############
compact_noise_test.py 耗时 0.6s（退出码 0）

############ compact_guard_test.py ############
[门禁·观察] compact_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cguard-l3fv6hyj  ino=1688849861203885
compact_guard_test.py 耗时 0.2s（退出码 0）

############ compaction_stats_test.py ############
[门禁·观察] compaction_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cstat-00335wld  ino=1688849861203892
compaction_stats_test.py 耗时 0.6s（退出码 0）

############ task_checkpoint_test.py ############
task_checkpoint_test.py 耗时 0.8s（退出码 0）

############ ckg_offline_test.py ############
ckg_offline_test.py 耗时 0.9s（退出码 0）

############ offline_guard_test.py ############
offline_guard_test.py 耗时 0.5s（退出码 0）

############ plugin_state_test.py ############
plugin_state_test.py 耗时 0.3s（退出码 0）

############ batch_task_test.py ############
batch_task_test.py 耗时 0.8s（退出码 0）

############ file_diff_guard_test.py ############
file_diff_guard_test.py 耗时 1.0s（退出码 0）

############ jobs_persistence_test.py ############
jobs_persistence_test.py 耗时 6.0s（退出码 0）

############ platform_kill_tree_test.py ############
platform_kill_tree_test.py 耗时 0.7s（退出码 0）

############ log_redact_test.py ############
log_redact_test.py 耗时 0.2s（退出码 0）

############ shell_quote_test.py ############
shell_quote_test.py 耗时 0.5s（退出码 0）

############ ckg_inject_test.py ############
ckg_inject_test.py 耗时 0.3s（退出码 0）

############ mode_runtime_test.py ############
[门禁·观察] mode_runtime_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mode_runtime_93ggbl6l  ino=6473924465285051
mode_runtime_test.py 耗时 5.9s（退出码 0）

############ autopilot_test.py ############
[门禁·观察] autopilot_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autopilot_test_qfpvjxyp  ino=7036874418706379
autopilot_test.py 耗时 2.0s（退出码 0）

############ expert_team_test.py ############
[门禁·观察] expert_team_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_team_test_wanjr8h6  ino=1970324837914608
expert_team_test.py 耗时 1.6s（退出码 0）

############ modes_test.py ############
modes_test.py 耗时 0.3s（退出码 0）

############ modes_e2e_test.py ############
modes_e2e_test.py 耗时 0.2s（退出码 0）

############ test_plan_mode.py ############
test_plan_mode.py 耗时 0.3s（退出码 0）

############ test_mode_orchestrator.py ############
test_mode_orchestrator.py 耗时 0.2s（退出码 0）

############ learning_loop_test.py ############
[门禁·观察] learning_loop_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_learning_test_dxrau1bv  ino=3377699721467900
learning_loop_test.py 耗时 1.0s（退出码 0）

############ learning_feedback_test.py ############
[门禁·观察] learning_feedback_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_learn2_test_xmeb5max  ino=1125899907782677
learning_feedback_test.py 耗时 2.9s（退出码 0）

############ p0_regression_test.py ############
[门禁·观察] p0_regression_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_p0_test_t2v1_ew7  ino=2533274791335966
p0_regression_test.py 耗时 3.0s（退出码 0）

############ metering_test.py ############
[门禁·观察] metering_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_meter_test_bu6ca1_3  ino=1688849861204026
metering_test.py 耗时 1.7s（退出码 0）

############ mode_api_test.py ############
[门禁·观察] mode_api_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modeapi_test_mfq0u0_u  ino=1688849861204045
mode_api_test.py 耗时 0.8s（退出码 0）

############ engine_lock_test.py ############
[门禁·观察] engine_lock_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lock_test_ne04uk9h  ino=1125899907782757
engine_lock_test.py 耗时 1.0s（退出码 0）

############ root_report_test.py ############
[门禁·观察] root_report_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_fake_home_8kzwey_2  ino=562949954361465
    [+] [dir] root-tmp:xlly_root_test_1o4152z6  ino=2533274791336042
root_report_test.py 耗时 0.1s（退出码 0）

############ goal_state_test.py ############
[门禁·观察] goal_state_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_gstate_test_tlim6ej3  ino=844424931072126
goal_state_test.py 耗时 0.4s（退出码 0）

############ upgrade_v0281_test.py ############
upgrade_v0281_test.py 耗时 1.7s（退出码 0）

############ learning_sink_test.py ############
learning_sink_test.py 耗时 0.4s（退出码 0）

############ failure_loop_e2e_test.py ############
[门禁·观察] failure_loop_e2e_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_e2e_learn_6adwymzy  ino=1125899907782793
failure_loop_e2e_test.py 耗时 2.0s（退出码 0）

############ atomic_write_test.py ############
[门禁·观察] atomic_write_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomic_ws_dkdubs4_  ino=1407374884493459
atomic_write_test.py 耗时 0.4s（退出码 0）

############ host_deps_test.py ############
host_deps_test.py 耗时 2.4s（退出码 0）

############ goal_budget_ledger_test.py ############
[门禁·观察] goal_budget_ledger_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_ledger_cozs4p7j  ino=1407374884493472
goal_budget_ledger_test.py 耗时 3.6s（退出码 0）

############ goal_provider_usage_test.py ############
[门禁·观察] goal_provider_usage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_provider_fw0cmqmz  ino=2814749768046763
goal_provider_usage_test.py 耗时 3.2s（退出码 0）

############ goal_ledger_cli_test.py ############
[门禁·观察] goal_ledger_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_cli_nvjmtada  ino=1407374884493547
goal_ledger_cli_test.py 耗时 2.5s（退出码 0）

############ goal_evidence_sandbox_test.py ############
[门禁·观察] goal_evidence_sandbox_test.py 临时根新增 12 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ev_78h35_3a  ino=562949954361668
    [+] [dir] root-tmp:xlly_evroot_n0n6ju9j  ino=562949954361677
    [+] [dir] root-tmp:xlly_goal_ev_test_1msqdcs0  ino=1688849861204236
    [+] [dir] root-tmp:xlly_out_y55vso0k  ino=844424931072311
    [+] [dir] root-tmp:xlly_sb2_5t863s0u  ino=562949954361660
    [+] [dir] root-tmp:xlly_sb3_1gkb2pml  ino=562949954361662
    [+] [dir] root-tmp:xlly_sb_utyordsf  ino=562949954361652
    [+] [dir] root-tmp:xlly_sbwire_e97oldzn  ino=1125899907782986
    [+] [dir] root-tmp:xlly_sd_ev_2wvxh9ca  ino=562949954361712
    [+] [dir] root-tmp:xlly_sd_strict_txh56fxj  ino=844424931072392
    [+] [dir] root-tmp:xlly_sd_t14_kgzl1vby  ino=562949954361682
    [+] [dir] root-tmp:xlly_sd_t18_fvt65s2m  ino=1688849861204395
goal_evidence_sandbox_test.py 耗时 8.6s（退出码 0）

############ goal_web_selfdrive_test.py ############
[门禁·观察] goal_web_selfdrive_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_websd_test_hs841xj6  ino=1125899907783124
goal_web_selfdrive_test.py 耗时 2.9s（退出码 0）

############ goal_web_e2e_test.py ############
[门禁·观察] goal_web_e2e_test.py 临时根新增 1 项（其中同名重建 1）
    [~] [file] root-tmp:xlly_e2e_server.log  ino=562949954361867
goal_web_e2e_test.py 耗时 45.8s（退出码 0）

############ goal_selfdrive_faults_test.py ############
[门禁·观察] goal_selfdrive_faults_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_faults_cmajvz78  ino=2814749768042286
goal_selfdrive_faults_test.py 耗时 3.1s（退出码 0）

############ goal_contract_doc_test.py ############
goal_contract_doc_test.py 耗时 0.2s（退出码 0）

############ goal_longrun_soak_test.py ############
[门禁·观察] goal_longrun_soak_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_soak_sc5zwmx2  ino=5629499535153736
goal_longrun_soak_test.py 耗时 3.2s（退出码 0）

############ goal_runlog_verify_test.py ############
[门禁·观察] goal_runlog_verify_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rlv_qwbw5vi4  ino=2814749768047194
goal_runlog_verify_test.py 耗时 0.9s（退出码 0）

############ goal_evidence_bundle_test.py ############
[门禁·观察] goal_evidence_bundle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bundle_5nnfln8l  ino=1688849861204609
goal_evidence_bundle_test.py 耗时 1.0s（退出码 0）

############ goal_ledger_chain_test.py ############
[门禁·观察] goal_ledger_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lchain_jiaxge9c  ino=1125899907783339
goal_ledger_chain_test.py 耗时 1.1s（退出码 0）

############ goal_chain_anchor_test.py ############
[门禁·观察] goal_chain_anchor_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_anchor_1rdez3j3  ino=2533274791336625
goal_chain_anchor_test.py 耗时 1.8s（退出码 0）

############ goal_anchor_token_test.py ############
[门禁·观察] goal_anchor_token_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atok_xkeljr39  ino=1125899907783397
goal_anchor_token_test.py 耗时 1.2s（退出码 0）

############ goal_selfdrive_helpers_test.py ############
[门禁·观察] goal_selfdrive_helpers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_helpers_sqnx0i71  ino=1125899907783421
goal_selfdrive_helpers_test.py 耗时 0.3s（退出码 0）

############ goal_timeline_test.py ############
[门禁·观察] goal_timeline_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tl_ww7dx58g  ino=1125899907783429
goal_timeline_test.py 耗时 0.2s（退出码 0）

############ goal_reset_test.py ############
[门禁·观察] goal_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_reset_o1as6qa9  ino=1125899907783434
goal_reset_test.py 耗时 1.0s（退出码 0）

############ goal_cli_errorpaths_test.py ############
[门禁·观察] goal_cli_errorpaths_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_errp_v02eeypj  ino=1688849861204771
goal_cli_errorpaths_test.py 耗时 0.5s（退出码 0）

############ goal_heartbeat_stop_test.py ############
goal_heartbeat_stop_test.py 耗时 0.2s（退出码 0）

############ goal_persist_cwd_test.py ############
[门禁·观察] goal_persist_cwd_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_persist_joezrcip  ino=1407374884494121
goal_persist_cwd_test.py 耗时 0.4s（退出码 0）

############ danger_false_positive_test.py ############
danger_false_positive_test.py 耗时 0.2s（退出码 0）

############ danger_confirm_test.py ############
danger_confirm_test.py 耗时 0.2s（退出码 0）

############ human_judgment_test.py ############
human_judgment_test.py 耗时 0.1s（退出码 0）

############ source_encoding_guard_test.py ############
source_encoding_guard_test.py 耗时 0.4s（退出码 0）

############ rich_render_guard_test.py ############
[门禁·观察] rich_render_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render_a5hzj1dw  ino=1125899907783470
rich_render_guard_test.py 耗时 0.2s（退出码 0）

############ render_shape_robustness_test.py ############
[门禁·观察] render_shape_robustness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render_shape_x92fehuv  ino=844424931072819
render_shape_robustness_test.py 耗时 0.9s（退出码 0）

############ open_encoding_guard_test.py ############
open_encoding_guard_test.py 耗时 21.3s（退出码 0）

############ fd_leak_guard_test.py ############
fd_leak_guard_test.py 耗时 7.6s（退出码 0）

############ resource_leak_guard_test.py ############
[门禁·观察] resource_leak_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_resguard_g40bsmh1  ino=844424931072825
resource_leak_guard_test.py 耗时 7.7s（退出码 0）

############ subprocess_timeout_guard_test.py ############
subprocess_timeout_guard_test.py 耗时 4.4s（退出码 0）

############ server_concurrency_test.py ############
[门禁·观察] server_concurrency_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_conctest_9bzmv7u_  ino=1125899907783482
server_concurrency_test.py 耗时 1.8s（退出码 0）

############ adb_discovery_test.py ############
[门禁·观察] adb_discovery_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_adbguard_fppi1eex  ino=1407374884494139
adb_discovery_test.py 耗时 3.8s（退出码 0）

############ atomic_write_guard_test.py ############
[门禁·观察] atomic_write_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomicguard_g7iy87lz  ino=1125899907783484
atomic_write_guard_test.py 耗时 6.5s（退出码 0）

############ json_read_guard_test.py ############
[门禁·观察] json_read_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_jsonrguard_6qpad5kw  ino=1407374884494147
json_read_guard_test.py 耗时 8.0s（退出码 0）

############ env_parse_guard_test.py ############
[门禁·观察] env_parse_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_envguard_m307y_ne  ino=1407374884494153
env_parse_guard_test.py 耗时 8.3s（退出码 0）

############ run_quick_env_test.py ############
run_quick_env_test.py 耗时 0.3s（退出码 0）

############ import_all_modules_test.py ############
[门禁·观察] import_all_modules_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_imp_33aa5dxe  ino=2251799814626122
import_all_modules_test.py 耗时 2.9s（退出码 0），含 skip 标记

############ selfcheck_report_test.py ############
[门禁·观察] selfcheck_report_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_selfcheck_t_s261bpaa  ino=1125899907783505
selfcheck_report_test.py 耗时 0.6s（退出码 0）

############ goal_ctrl_c_stop_test.py ############
[门禁·观察] goal_ctrl_c_stop_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlc_2k9edmuu  ino=1125899907783511
goal_ctrl_c_stop_test.py 耗时 1.3s（退出码 0）

############ goal_ctrlc_wiring_test.py ############
[门禁·观察] goal_ctrlc_wiring_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlcwire_lq07s1h_  ino=1688849861204828
goal_ctrlc_wiring_test.py 耗时 0.3s（退出码 0）

############ goal_selfcall_base_test.py ############
goal_selfcall_base_test.py 耗时 0.2s（退出码 0）

############ arch_base_test.py ############
[门禁·观察] arch_base_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_base_ow52itvg  ino=844424931072883
arch_base_test.py 耗时 0.3s（退出码 0）

############ arch_plan_execute_test.py ############
[门禁·观察] arch_plan_execute_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_pe_dn6dwkh4  ino=844424931072890
arch_plan_execute_test.py 耗时 0.2s（退出码 0）

############ arch_reflexion_test.py ############
[门禁·观察] arch_reflexion_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_refl_8jc3pd4_  ino=844424931072894
arch_reflexion_test.py 耗时 0.8s（退出码 0）

############ arch_debate_test.py ############
[门禁·观察] arch_debate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_debate_775a6e0p  ino=1407374884494213
arch_debate_test.py 耗时 0.2s（退出码 0）

############ arch_union_test.py ############
[门禁·观察] arch_union_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_union_9wnfxkuh  ino=844424931072905
arch_union_test.py 耗时 0.2s（退出码 0）

############ arch_probe_test.py ############
[门禁·观察] arch_probe_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_probe_21s8fpqw  ino=844424931072909
arch_probe_test.py 耗时 0.2s（退出码 0）

############ arch_port_test.py ############
[门禁·观察] arch_port_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_port_2r6zdh9y  ino=844424931072913
arch_port_test.py 耗时 0.2s（退出码 0）

############ arch_frugal_test.py ############
[门禁·观察] arch_frugal_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_frugal_4p0gs6w9  ino=844424931072917
arch_frugal_test.py 耗时 0.8s（退出码 0）

############ arch_cascade_test.py ############
[门禁·观察] arch_cascade_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-files-g7h1zou8  ino=562949954362275
    [+] [dir] root-tmp:xlly_arch_cascade_awufutdv  ino=844424931072927
arch_cascade_test.py 耗时 0.4s（退出码 0）

############ arch_tournament_test.py ############
[门禁·观察] arch_tournament_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:tour-iagdc1t3  ino=562949954362285
    [+] [dir] root-tmp:tour-owii6bzp  ino=562949954362286
    [+] [dir] root-tmp:tour-xqrkbzgw  ino=562949954362283
    [+] [dir] root-tmp:tour-ydudd5ch  ino=844424931072937
    [+] [dir] root-tmp:tour-zavobrym  ino=562949954362287
arch_tournament_test.py 耗时 0.3s（退出码 0）

############ arch_xlly_test.py ############
[门禁·观察] arch_xlly_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_main_9j955ucx  ino=844424931072945
    [+] [dir] root-tmp:xlly_gate_ktvfe6ni  ino=562949954362302
    [+] [dir] root-tmp:xlly_hit_qheoca59  ino=562949954362299
    [+] [dir] root-tmp:xlly_miss_6lonvqrw  ino=562949954362301
arch_xlly_test.py 耗时 1.0s（退出码 0）

############ arch_fleet_test.py ############
[门禁·观察] arch_fleet_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_fleet_rlaqwi06  ino=844424931072960
arch_fleet_test.py 耗时 0.3s（退出码 0）

############ arch_catalog_test.py ############
[门禁·观察] arch_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-catalog-z2dltjm9  ino=562949954362309
arch_catalog_test.py 耗时 0.4s（退出码 0）

############ self_orchestration_test.py ############
[门禁·观察] self_orchestration_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-caps-4ynsit24  ino=281474977651678
    [+] [dir] root-tmp:xlly-selforch-_ht0e8vx  ino=562949954362316
self_orchestration_test.py 耗时 1.8s（退出码 0）

############ eval_pn.py ############
[门禁·观察] eval_pn.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-evalpn-66fzjvo7  ino=1125899907783647
eval_pn.py 耗时 1.3s（退出码 0）

############ protocol_extra_sig_test.py ############
protocol_extra_sig_test.py 耗时 0.2s（退出码 0）

############ failure_injection_test.py ############
failure_injection_test.py 耗时 0.5s（退出码 0）

############ mcp_orchestrate_test.py ############
mcp_orchestrate_test.py 耗时 0.8s（退出码 0）

############ mcp_server_test.py ############
[门禁·观察] mcp_server_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcp-test-f0_qogw4  ino=844424931073001
mcp_server_test.py 耗时 1.2s（退出码 0）

############ locked_pack_test.py ############
[门禁·观察] locked_pack_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllylock-e63hm4n_  ino=562949954362364
locked_pack_test.py 耗时 5.5s（退出码 0）

############ agents_lang_test.py ############
[门禁·观察] agents_lang_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-auxgp5ni  ino=1125899907783677
    [+] [dir] root-tmp:xlly-lang-dev-802ash2t  ino=844424931073033
    [+] [dir] root-tmp:xlly-lang-hub-_w6t77gl  ino=281474977651746
    [+] [dir] root-tmp:xlly-lang-pull-31whhqc9  ino=281474977651769
agents_lang_test.py 耗时 11.4s（退出码 0）

############ agents_lang_tls_test.py ############
agents_lang_tls_test.py 耗时 0.5s（退出码 0）

############ agents_lang_reliable_test.py ############
[门禁·观察] agents_lang_reliable_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-pull-tkvbxtj3  ino=1688849861205124
    [+] [dir] root-tmp:xlly-lang-rate-_b3tflgk  ino=844424931073117
    [+] [dir] root-tmp:xlly-lang-rel-4h6smvx7  ino=562949954362452
    [+] [dir] root-tmp:xlly-lang-replay-_1yi4d6l  ino=281474977651818
    [+] [dir] root-tmp:xlly-lang-secret-7plp0a47  ino=844424931073119
agents_lang_reliable_test.py 耗时 6.7s（退出码 0）

############ agents_lang_caps_test.py ############
[门禁·观察] agents_lang_caps_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-caps-brxvgk0y  ino=562949954362521
    [+] [dir] root-tmp:xlly-lang-caps-dev-95wwxuqq  ino=281474977651866
agents_lang_caps_test.py 耗时 2.1s（退出码 0）

############ agents_lang_handoff_test.py ############
[门禁·观察] agents_lang_handoff_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-handoff-dev-z0bg50zw  ino=281474977651886
    [+] [dir] root-tmp:xlly-lang-handoff-rmmcbxdi  ino=562949954362538
agents_lang_handoff_test.py 耗时 14.2s（退出码 0）

############ agents_lang_discovery_test.py ############
[门禁·观察] agents_lang_discovery_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-discovery-dev-y5bbn3t8  ino=281474977651988
    [+] [dir] root-tmp:xlly-lang-discovery-kl8n4v6t  ino=1125899907783881
agents_lang_discovery_test.py 耗时 10.8s（退出码 0）

############ fleet_view_test.py ############
[门禁·观察] fleet_view_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-dev-caxc87xc  ino=281474977652017
    [+] [dir] root-tmp:xlly-fleet-wwwasc_0  ino=562949954362668
fleet_view_test.py 耗时 3.9s（退出码 0）

############ model_routing_test.py ############
[门禁·观察] model_routing_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-model-jqor3frq  ino=844424931073386
    [+] [dir] root-tmp:xlly_model_routing_uevjuqf9  ino=562949954362708
model_routing_test.py 耗时 1.6s（退出码 0）

############ tool_schema_lean_test.py ############
[门禁·观察] tool_schema_lean_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_lean_r2gae5pk  ino=1125899907784032
tool_schema_lean_test.py 耗时 0.8s（退出码 0）

############ config_knobs_test.py ############
[门禁·观察] config_knobs_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgknobs-2wbnit50  ino=1970324837916021
config_knobs_test.py 耗时 0.9s（退出码 0）

############ llm_retry_test.py ############
llm_retry_test.py 耗时 0.7s（退出码 0）

############ llm_stats_test.py ############
[门禁·观察] llm_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmst-pfkfwygl  ino=562949954362743
llm_stats_test.py 耗时 0.7s（退出码 0）

############ llm_degraded_chain_test.py ############
[门禁·观察] llm_degraded_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-chainv-he2n6fiv  ino=562949954362747
llm_degraded_chain_test.py 耗时 0.3s（退出码 0）

############ llm_events_test.py ############
[门禁·观察] llm_events_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmev-kikat78p  ino=562949954362751
llm_events_test.py 耗时 0.5s（退出码 0）

############ fleet_readiness_test.py ############
[门禁·观察] fleet_readiness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-sopo_6zi  ino=562949954362755
fleet_readiness_test.py 耗时 0.5s（退出码 0）

############ fleet_degrade_test.py ############
[门禁·观察] fleet_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fdeg-4obn7k7i  ino=562949954362759
fleet_degrade_test.py 耗时 0.5s（退出码 0）

############ tool_metrics_test.py ############
[门禁·观察] tool_metrics_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tmet-jzauba8s  ino=562949954362763
tool_metrics_test.py 耗时 0.8s（退出码 0）

############ tool_seq_timeout_test.py ############
[门禁·观察] tool_seq_timeout_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tseq-nnrv2d87  ino=562949954362769
tool_seq_timeout_test.py 耗时 0.9s（退出码 0）

############ tool_inflight_test.py ############
[门禁·观察] tool_inflight_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tif-lgl0x8e1  ino=562949954362775
tool_inflight_test.py 耗时 1.5s（退出码 0）

############ tool_repeats_test.py ############
[门禁·观察] tool_repeats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rep-r2elg9pv  ino=562949954362781
tool_repeats_test.py 耗时 0.9s（退出码 0）

############ parallel_batch_test.py ############
[门禁·观察] parallel_batch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-batch-h325dm89  ino=562949954362787
parallel_batch_test.py 耗时 0.9s（退出码 0）

############ runtime_reset_test.py ############
[门禁·观察] runtime_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rr-f9i5m4ch  ino=562949954362795
runtime_reset_test.py 耗时 0.3s（退出码 0）

############ tui_pending_turn_test.py ############
[门禁·观察] tui_pending_turn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tpend-k0gvhjxb  ino=562949954362799
tui_pending_turn_test.py 耗时 0.4s（退出码 0）

############ apply_patch_test.py ############
[门禁·观察] apply_patch_test.py 临时根新增 9 项（其中同名重建 0）
    [+] [dir] root-tmp:ap-bad-s1eurgu3  ino=281474977652162
    [+] [dir] root-tmp:ap-crlf-gcvxh48f  ino=281474977652171
    [+] [dir] root-tmp:ap-dry-9d82ad_s  ino=562949954362813
    [+] [dir] root-tmp:ap-mod-ldc1ls0r  ino=281474977652148
    [+] [dir] root-tmp:ap-multi-ax16_z1k  ino=562949954362806
    [+] [dir] root-tmp:ap-path-f43wy5zz  ino=281474977652170
    [+] [dir] root-tmp:ap-tool-42brmmya  ino=281474977652175
    [+] [dir] root-tmp:ap-tx-lpowv76y  ino=281474977652166
    [+] [dir] root-tmp:xlly-ap-iqvhqrz0  ino=562949954362803
apply_patch_test.py 耗时 0.9s（退出码 0）

############ memory_autorecall_test.py ############
[门禁·观察] memory_autorecall_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-arc-qhqc26i_  ino=844424931073489
    [+] [dir] root-tmp:xlly-arc-root-6gn2lz00  ino=281474977652199
    [+] [dir] root-tmp:xlly-arc-root-9l154hyg  ino=281474977652194
    [+] [dir] root-tmp:xlly-arc-root-edh4vnw8  ino=4503599628312024
    [+] [dir] root-tmp:xlly-arc-root-fcdye7ej  ino=281474977652182
    [+] [dir] root-tmp:xlly-arc-root-z3bskc__  ino=3377699721469402
memory_autorecall_test.py 耗时 2.4s（退出码 0）

############ repo_map_test.py ############
[门禁·观察] repo_map_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rmap-f-1z7mcvk5  ino=281474977652217
    [+] [dir] root-tmp:rmap-l-qnc03q54  ino=281474977652238
    [+] [dir] root-tmp:rmap-t-zbah0yse  ino=281474977652264
    [+] [dir] root-tmp:rmap-y019huq9  ino=562949954362846
    [+] [dir] root-tmp:xlly-rmap-75tnci7q  ino=1125899907784157
repo_map_test.py 耗时 0.9s（退出码 0）

############ git_snapshot_test.py ############
[门禁·观察] git_snapshot_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gsnap-48j2jyoe  ino=281474977652286
    [+] [dir] root-tmp:gsnap-hfh5yq0a  ino=562949954363017
    [+] [dir] root-tmp:gsnap-k04s9ry8  ino=281474977652427
    [+] [dir] root-tmp:gsnap-n_h0c4fj  ino=562949954362974
    [+] [dir] root-tmp:gsnap-plain-1b8mcgqr  ino=562949954363077
    [+] [dir] root-tmp:xlly-gsnap-1tstcrf4  ino=562949954362941
git_snapshot_test.py 耗时 4.5s（退出码 0）

############ verify_change_test.py ############
[门禁·观察] verify_change_test.py 临时根新增 11 项（其中同名重建 0）
    [+] [dir] root-tmp:vchg-00k9b_42  ino=281474977652485
    [+] [dir] root-tmp:vchg-02r860p8  ino=281474977652473
    [+] [dir] root-tmp:vchg-7y2w_whb  ino=281474977652492
    [+] [dir] root-tmp:vchg-cwqzqv1h  ino=281474977652482
    [+] [dir] root-tmp:vchg-mk-701u_2cx  ino=281474977652480
    [+] [dir] root-tmp:vchg-none-ufc3ti2q  ino=281474977652491
    [+] [dir] root-tmp:vchg-npm-q01p7rx2  ino=281474977652476
    [+] [dir] root-tmp:vchg-ocr9053a  ino=281474977652488
    [+] [dir] root-tmp:vchg-plain-8dc4bnfi  ino=562949954363127
    [+] [dir] root-tmp:vchg-py-o810jsdj  ino=281474977652478
    [+] [dir] root-tmp:xlly-vchg-fohtt611  ino=844424931073771
verify_change_test.py 耗时 6.1s（退出码 0）

############ code_symbols_test.py ############
[门禁·观察] code_symbols_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:csym-97mk4xe_  ino=281474977652501
    [+] [dir] root-tmp:csym-g-pjt7d8j4  ino=281474977652535
    [+] [dir] root-tmp:csym-l-wyl5ju2n  ino=281474977652527
    [+] [dir] root-tmp:csym-m-j7tfn39s  ino=281474977652529
    [+] [dir] root-tmp:csym-s-3ftsnm4n  ino=281474977652514
    [+] [dir] root-tmp:xlly-csym-wnqjl8lp  ino=562949954363156
code_symbols_test.py 耗时 0.9s（退出码 0）

############ read_symbol_test.py ############
[门禁·观察] read_symbol_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rsym-c-2wr_9g_e  ino=281474977652558
    [+] [dir] root-tmp:rsym-js-2dktonek  ino=281474977652556
    [+] [dir] root-tmp:rsym-l-gjw1qdo9  ino=281474977652562
    [+] [dir] root-tmp:rsym-py-aim047dl  ino=281474977652554
    [+] [dir] root-tmp:xlly-rsym-4da50fou  ino=562949954363209
read_symbol_test.py 耗时 0.8s（退出码 0）

############ find_symbol_test.py ############
[门禁·观察] find_symbol_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:fsym-_5b0t0qt  ino=281474977652570
    [+] [dir] root-tmp:fsym-f-2tkbwivl  ino=281474977652580
    [+] [dir] root-tmp:fsym-l-4ubl9_hf  ino=281474977652590
    [+] [dir] root-tmp:fsym-n-baxfe4q_  ino=281474977652596
    [+] [dir] root-tmp:fsym-t-ippv7jpy  ino=281474977652603
    [+] [dir] root-tmp:xlly-fsym-ayk53t7d  ino=562949954363225
find_symbol_test.py 耗时 0.9s（退出码 0）

############ run_single_test_test.py ############
[门禁·观察] run_single_test_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:rsingle-p-iyzd9edb  ino=281474977652614
    [+] [dir] root-tmp:rsingle-p-mrgltrj9  ino=281474977652624
    [+] [dir] root-tmp:rsingle-r-w5pcvxi6  ino=281474977652621
    [+] [dir] root-tmp:rsingle-r-wdyucsx9  ino=281474977652633
    [+] [dir] root-tmp:rsingle-u-n3ql6e95  ino=281474977652618
    [+] [dir] root-tmp:xlly-rsingle-ng7e11eh  ino=562949954363269
run_single_test_test.py 耗时 0.7s（退出码 0），含 skip 标记

############ review_change_test.py ############
[门禁·观察] review_change_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:rvw-4jnhiazd  ino=562949954363379
    [+] [dir] root-tmp:rvw-8vhdgccs  ino=562949954363343
    [+] [dir] root-tmp:rvw-dv_t53y1  ino=281474977652637
    [+] [dir] root-tmp:rvw-p7a0rjbe  ino=562949954363427
    [+] [dir] root-tmp:rvw-plain-lnpvkbi4  ino=562949954363329
    [+] [dir] root-tmp:rvw-reol2o06  ino=281474977652839
    [+] [dir] root-tmp:xlly-rvw-61ck76bq  ino=562949954363292
review_change_test.py 耗时 4.3s（退出码 0）

############ context_pack_test.py ############
[门禁·观察] context_pack_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:cpk-a_ew5w46  ino=562949954363545
    [+] [dir] root-tmp:cpk-l-irznjs1b  ino=281474977652903
    [+] [dir] root-tmp:cpk-m-pnhn4x8y  ino=281474977652896
    [+] [dir] root-tmp:cpk-t-fz4urn2i  ino=281474977652917
    [+] [dir] root-tmp:xlly-cpk-6aaoznr4  ino=844424931074187
context_pack_test.py 耗时 0.8s（退出码 0）

############ read_lines_test.py ############
[门禁·观察] read_lines_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rl-e-lzl6j43p  ino=281474977652931
    [+] [dir] root-tmp:rl-rbl9nb_a  ino=281474977652925
    [+] [dir] root-tmp:rl-s-3vgi4ups  ino=281474977652927
    [+] [dir] root-tmp:rl-t-w88n2snq  ino=281474977652938
    [+] [dir] root-tmp:xlly-rl-_8t2hwqs  ino=562949954363580
read_lines_test.py 耗时 0.8s（退出码 0）

############ mcp_client_test.py ############
[门禁·观察] mcp_client_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-1klkn9ji  ino=281474977652952
    [+] [dir] root-tmp:mcpsrv-arzlua86  ino=281474977652946
    [+] [dir] root-tmp:mcpsrv-jn6ccyzv  ino=281474977652944
    [+] [dir] root-tmp:mcpsrv-m8r1n0l1  ino=281474977652950
    [+] [dir] root-tmp:mcpsrv-visr5pt8  ino=281474977652948
    [+] [dir] root-tmp:xlly-mcpcli-h77hx5xh  ino=562949954363596
mcp_client_test.py 耗时 1.5s（退出码 0）

############ mcp_allowlist_test.py ############
[门禁·观察] mcp_allowlist_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcpal-gxi4xaa3  ino=562949954363610
mcp_allowlist_test.py 耗时 1.1s（退出码 0）

############ mcp_reconnect_test.py ############
[门禁·观察] mcp_reconnect_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcprc-srv-4cwedlnx  ino=281474977652968
    [+] [dir] root-tmp:mcprc-srv-hl1afda2  ino=281474977652972
    [+] [dir] root-tmp:mcprc-st-47ziidrj  ino=281474977652967
    [+] [dir] root-tmp:mcprc-st2-hmr0te2z  ino=281474977652971
    [+] [dir] root-tmp:xlly-mcprc-9lyuh6hq  ino=562949954363619
mcp_reconnect_test.py 耗时 0.5s（退出码 0）

############ mcp_observability_test.py ############
[门禁·观察] mcp_observability_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-vosn4ho9  ino=281474977652979
    [+] [dir] root-tmp:xlly-mcpobs-t859qs2k  ino=562949954363631
mcp_observability_test.py 耗时 0.7s（退出码 0）

############ mcp_resources_test.py ############
[门禁·观察] mcp_resources_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpres-0x_32two  ino=281474977652987
    [+] [dir] root-tmp:mcpres-3tvw0c2n  ino=281474977652989
    [+] [dir] root-tmp:mcpres-z4pzntks  ino=281474977652985
    [+] [dir] root-tmp:xlly-mcpres-1spnp417  ino=562949954363637
mcp_resources_test.py 耗时 0.5s（退出码 0）

############ mcp_prompts_test.py ############
[门禁·观察] mcp_prompts_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppr-5opd3hrs  ino=281474977652997
    [+] [dir] root-tmp:mcppr-aofqzjnp  ino=281474977652995
    [+] [dir] root-tmp:xlly-mcppr-44bm7hwe  ino=562949954363647
mcp_prompts_test.py 耗时 0.5s（退出码 0）

############ mcp_project_config_test.py ############
[门禁·观察] mcp_project_config_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppj-proj-bgp3372z  ino=281474977653010
    [+] [dir] root-tmp:mcppj-proj-mbr_9kmv  ino=281474977653006
    [+] [dir] root-tmp:mcppj-proj-yi97_39g  ino=281474977653012
    [+] [dir] root-tmp:mcppj-rt_2etnm  ino=281474977653014
    [+] [dir] root-tmp:xlly-mcppj-91r8ujoq  ino=562949954363658
mcp_project_config_test.py 耗时 0.5s（退出码 0）

############ mcp_content_types_test.py ############
[门禁·观察] mcp_content_types_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpct-0s4v2i18  ino=281474977653020
    [+] [dir] root-tmp:xlly-mcpct-1awn6edd  ino=562949954363672
mcp_content_types_test.py 耗时 0.3s（退出码 0）

############ mcp_image_save_test.py ############
[门禁·观察] mcp_image_save_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpimg-srv-in704m9t  ino=281474977653034
    [+] [dir] root-tmp:xlly-mcpimg-zvwfbtui  ino=562949954363683
mcp_image_save_test.py 耗时 0.3s（退出码 0）

############ skill_catalog_test.py ############
[门禁·观察] skill_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-skc-3xhzikzd  ino=562949954363693
skill_catalog_test.py 耗时 0.6s（退出码 0）

############ git_diff_test.py ############
[门禁·观察] git_diff_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gdiff-81e53_u2  ino=281474977653072
    [+] [dir] root-tmp:gdiff-_qrm7p0x  ino=281474977653268
    [+] [dir] root-tmp:gdiff-p6xgjjcj  ino=1125899907785171
    [+] [dir] root-tmp:gdiff-plain-0uv6mdsr  ino=1125899907785215
    [+] [dir] root-tmp:gdiff-um9eejw6  ino=562949954363760
    [+] [dir] root-tmp:gdiff-zmwam4b6  ino=1125899907785123
    [+] [dir] root-tmp:xlly-gdiff-3w1ol13g  ino=1407374884495668
git_diff_test.py 耗时 4.1s（退出码 0）

############ git_log_test.py ############
[门禁·观察] git_log_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:glog-0f4kcv79  ino=562949954363968
    [+] [dir] root-tmp:glog-11c9l9dg  ino=281474977653624
    [+] [dir] root-tmp:glog-9695wm1y  ino=1125899907785403
    [+] [dir] root-tmp:glog-empty-xlr9wwkj  ino=1125899907785556
    [+] [dir] root-tmp:glog-plain-wxjvg37a  ino=281474977653618
    [+] [dir] root-tmp:glog-wrn5j2gc  ino=1125899907785330
    [+] [dir] root-tmp:xlly-glog-c0i0cjzy  ino=1407374884495929
git_log_test.py 耗时 8.7s（退出码 0）

############ git_blame_test.py ############
[门禁·观察] git_blame_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gblame-hpkcy0aq  ino=1125899907785680
    [+] [dir] root-tmp:gblame-lzb8hzeh  ino=281474977653835
    [+] [dir] root-tmp:gblame-mgy4yxoq  ino=844424931074985
    [+] [dir] root-tmp:gblame-plain-6evhzswf  ino=1125899907785790
    [+] [dir] root-tmp:gblame-rg1jfo7r  ino=1125899907785729
    [+] [dir] root-tmp:xlly-gblame-6v7wm_oi  ino=1407374884496286
git_blame_test.py 耗时 4.1s（退出码 0）

############ git_show_test.py ############
[门禁·观察] git_show_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gshow-0g5nhiw2  ino=844424931075196
    [+] [dir] root-tmp:gshow-12nll3l4  ino=281474977654078
    [+] [dir] root-tmp:gshow-de39srwh  ino=1125899907785891
    [+] [dir] root-tmp:gshow-empty-77nuee3c  ino=1125899907786008
    [+] [dir] root-tmp:gshow-plain-qupf9s18  ino=281474977654072
    [+] [dir] root-tmp:gshow-r4wiwiel  ino=1125899907785952
    [+] [dir] root-tmp:xlly-gshow-8g7txhby  ino=1407374884496497
git_show_test.py 耗时 5.3s（退出码 0）

############ mcp_server_requests_test.py ############
[门禁·观察] mcp_server_requests_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsr-5i3omxb3  ino=281474977654135
    [+] [dir] root-tmp:mcpsr-k04oq5lq  ino=281474977654133
    [+] [dir] root-tmp:mcpsr-pw49ptuo  ino=281474977654131
    [+] [dir] root-tmp:mcpsr-v7nfxnw1  ino=281474977654137
    [+] [dir] root-tmp:xlly-mcpsr-5cf3xhod  ino=1407374884496740
mcp_server_requests_test.py 耗时 0.5s（退出码 0）

############ budget_status_test.py ############
[门禁·观察] budget_status_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-bud-sxrm0wfr  ino=562949954364795
budget_status_test.py 耗时 1.0s（退出码 0）

############ llm_cache_stats_test.py ############
[门禁·观察] llm_cache_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmc-e7_3mk3y  ino=562949954364802
llm_cache_stats_test.py 耗时 0.6s（退出码 0）

############ session_search_tool_test.py ############
[门禁·观察] session_search_tool_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sse-ls_zz8_2  ino=844424931075465
session_search_tool_test.py 耗时 0.7s（退出码 0）

############ session_search_surfaces_test.py ############
[门禁·观察] session_search_surfaces_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssapi-lsak_eib  ino=562949954364821
session_search_surfaces_test.py 耗时 0.2s（退出码 0）

############ session_search_rank_test.py ############
[门禁·观察] session_search_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssrank-6np00vs9  ino=562949954364827
session_search_rank_test.py 耗时 0.2s（退出码 0）

############ session_fork_test.py ############
[门禁·观察] session_fork_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fork-5lvf2kbu  ino=562949954364839
session_fork_test.py 耗时 0.9s（退出码 0）

############ lineage_tree_skills_stats_test.py ############
[门禁·观察] lineage_tree_skills_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tree-icxoj2qv  ino=1125899907786158
lineage_tree_skills_stats_test.py 耗时 1.2s（退出码 0）

############ workspace_preview_test.py ############
[门禁·观察] workspace_preview_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-268c4cvz  ino=281474977654229
    [+] [dir] root-tmp:ws-9q3bd_xd  ino=281474977654227
    [+] [dir] root-tmp:ws-yfsjxaf3  ino=281474977654232
    [+] [dir] root-tmp:xlly-preview-zrxmlosv  ino=1125899907786177
workspace_preview_test.py 耗时 0.2s（退出码 0）

############ openai_bridge_test.py ############
[门禁·观察] openai_bridge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-oai-dxli63zq  ino=562949954364890
openai_bridge_test.py 耗时 0.3s（退出码 0）

############ workspace_scoped_sessions_test.py ############
[门禁·观察] workspace_scoped_sessions_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ws-t3vfwjjp  ino=562949954364895
workspace_scoped_sessions_test.py 耗时 0.2s（退出码 0）

############ workspace_files_test.py ############
[门禁·观察] workspace_files_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:wsfiles-r_m4y3wy  ino=281474977654254
    [+] [dir] root-tmp:xlly-files-6n_jzax3  ino=1125899907786214
workspace_files_test.py 耗时 0.2s（退出码 0）

############ dsh_cmds_test.py ############
[门禁·观察] dsh_cmds_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:dsh-cmds-data-cpq6b_c8  ino=281474977654264
    [+] [dir] root-tmp:dsh-cmds-p7gk2phr  ino=562949954364919
    [+] [dir] root-tmp:dsh-exp-hhpjcf9r  ino=1970324837918211
dsh_cmds_test.py 耗时 0.5s（退出码 0）

############ tui_dsh_sidebar_test.py ############
[门禁·观察] tui_dsh_sidebar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tui-dsh-eowjsjz_  ino=562949954364940
tui_dsh_sidebar_test.py 耗时 0.7s（退出码 0）

############ mode_stop_cli_test.py ############
[门禁·观察] mode_stop_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modestop_0md_whp1  ino=562949954364947
mode_stop_cli_test.py 耗时 0.4s（退出码 0）

############ tool_timeout_test.py ############
tool_timeout_test.py 耗时 0.6s（退出码 0）

############ steer_lifecycle_test.py ############
[门禁·观察] steer_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-steer-7bvdlgbh  ino=844424931075607
steer_lifecycle_test.py 耗时 1.2s（退出码 0）

############ vault_cli_test.py ############
[门禁·观察] vault_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vault-6_3ow05g  ino=1125899907786271
vault_cli_test.py 耗时 0.7s（退出码 0）

############ vault_aead_test.py ############
[门禁·观察] vault_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vaead-3ptrhhpw  ino=562949954364977
vault_aead_test.py 耗时 1.3s（退出码 0）

############ trace_cli_test.py ############
[门禁·观察] trace_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-trace-upr_pdwd  ino=562949954364981
trace_cli_test.py 耗时 0.2s（退出码 0）

############ audit_cli_test.py ############
[门禁·观察] audit_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-auditcli-_usro6po  ino=562949954364988
audit_cli_test.py 耗时 97.4s（退出码 0）

############ knowledge_test.py ############
[门禁·观察] knowledge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-kb-i4nrfg73  ino=562949954364994
knowledge_test.py 耗时 0.7s（退出码 0）

############ rerank_test.py ############
rerank_test.py 耗时 0.1s（退出码 0）

############ no_work_gate_test.py ############
[门禁·观察] no_work_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-nowork-4hdgng34  ino=562949954365001
no_work_gate_test.py 耗时 2.2s（退出码 0）

############ token_budget_test.py ############
[门禁·观察] token_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tokbudget-ktmdpnf7  ino=1125899907786323
token_budget_test.py 耗时 2.2s（退出码 0）

############ turn_context_test.py ############
turn_context_test.py 耗时 0.2s（退出码 0）

############ arch_port_multi_test.py ############
[门禁·观察] arch_port_multi_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:port-multi-9py1jmi5  ino=281474977654394
    [+] [dir] root-tmp:xlly_port_multi_7pizdyyw  ino=1125899907786346
arch_port_multi_test.py 耗时 1.6s（退出码 0）

############ sync_rule_extras_test.py ############
[门禁·观察] sync_rule_extras_test.py 临时根新增 8 项（其中同名重建 0）
    [+] [dir] root-tmp:rule-a-orhk0cr5  ino=281474977654404
    [+] [dir] root-tmp:rule-b-o33dltcm  ino=281474977654406
    [+] [dir] root-tmp:rule-c-bp4wmbm8  ino=281474977654408
    [+] [dir] root-tmp:rule-d-spfe9s81  ino=281474977654410
    [+] [dir] root-tmp:rule-e-ertcdu6a  ino=281474977654414
    [+] [dir] root-tmp:rule-junk-5x8nnydm  ino=281474977654415
    [+] [dir] root-tmp:rule-ws-makiubv8  ino=562949954365052
    [+] [dir] root-tmp:tmpchnwiv1i  ino=281474977654403
sync_rule_extras_test.py 耗时 0.2s（退出码 0）

############ health_cross_device_test.py ############
health_cross_device_test.py 耗时 1.8s（退出码 0）

############ quickstart_plan_test.py ############
quickstart_plan_test.py 耗时 0.1s（退出码 0）

############ dual_health_test.py ############
dual_health_test.py 耗时 1.9s（退出码 0）

############ startup_bench_test.py ############
startup_bench_test.py 耗时 0.5s（退出码 0）

############ static_scan_guard_test.py ############
[门禁·观察] static_scan_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-badpy-yqacpu_o  ino=562949954365074
    [+] [dir] root-tmp:xlly-ssa-82hu0dr2  ino=844424931075728
static_scan_guard_test.py 耗时 125.2s（退出码 0）

############ code_budget_test.py ############
[门禁·观察] code_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cov-cg1oabyk  ino=844424931075732
code_budget_test.py 耗时 11.4s（退出码 0）

############ quality_gate_test.py ############
quality_gate_test.py 耗时 0.1s（退出码 0），含 skip 标记

############ arch_menu_test.py ############
arch_menu_test.py 耗时 0.8s（退出码 0）

############ cost_digest_test.py ############
[门禁·观察] cost_digest_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:digest-fp-1b_m8wk4  ino=1688849861207815
    [+] [dir] root-tmp:digest-ipn5r9kv  ino=844424931075850
cost_digest_test.py 耗时 4.7s（退出码 0）

############ arch_cli_test.py ############
[门禁·观察] arch_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_cli_1di8f0oh  ino=844424931075852
arch_cli_test.py 耗时 10.6s（退出码 0）

############ subagent_parity_test.py ############
[门禁·观察] subagent_parity_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_parity_7vekby94  ino=1407374884497170
subagent_parity_test.py 耗时 2.4s（退出码 0）

############ subagent_lease_test.py ############
subagent_lease_test.py 耗时 1.6s（退出码 0）

############ router_test.py ############
router_test.py 耗时 0.8s（退出码 0）

############ permission_gate_test.py ############
[门禁·观察] permission_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyperm-krnwtgel  ino=3659174698182439
permission_gate_test.py 耗时 0.5s（退出码 0）

############ permission_goal_autopilot_test.py ############
[门禁·观察] permission_goal_autopilot_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:xllygoal-out-fnr307x9  ino=562949954365255
    [+] [dir] root-tmp:xllygoal-sb-dgjjexqg  ino=562949954365254
    [+] [dir] root-tmp:xllygoalperm-mywjd7y9  ino=844424931075905
permission_goal_autopilot_test.py 耗时 0.2s（退出码 0）

############ self_git_pull_result_test.py ############
[门禁·观察] self_git_pull_result_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xllygitpull-case-z6gw3cqf  ino=562949954365259
    [+] [dir] root-tmp:xllygitpull-fjrqxxe3  ino=1125899907786565
self_git_pull_result_test.py 耗时 0.2s（退出码 0）

############ auto_approve_security_test.py ############
[门禁·观察] auto_approve_security_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaasec-xalh2k2s  ino=844424931075918
auto_approve_security_test.py 耗时 0.1s（退出码 0）

############ color_block_test.py ############
color_block_test.py 耗时 0.1s（退出码 0）

############ shell_dialect_test.py ############
[门禁·观察] shell_dialect_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [file] root-tmp:xlly_ps_386d1732.ps1  ino=844424931075922
    [+] [file] root-tmp:xlly_ps_8332f062.ps1  ino=844424931075923
    [+] [file] root-tmp:xlly_ps_d17f4aff.ps1  ino=1125899907786580
shell_dialect_test.py 耗时 1.7s（退出码 0）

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
think_box_test.py 耗时 0.2s（退出码 0）

############ render_bug_test.py ############
render_bug_test.py 耗时 0.2s（退出码 0）

############ render_refactor_test.py ############
render_refactor_test.py 耗时 0.1s（退出码 0）

############ render_width_test.py ############
render_width_test.py 耗时 1.0s（退出码 0）

############ data_root_test.py ############
[门禁·观察] data_root_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllydatarootgvcxbegz  ino=1970324837918549
data_root_test.py 耗时 0.8s（退出码 0）

############ events_db_test.py ############
[门禁·观察] events_db_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyedb2-msbd52em  ino=562949954365284
    [+] [dir] root-tmp:xllyedbtest-jve8q1fu  ino=1125899907786589
events_db_test.py 耗时 0.6s（退出码 0）

############ events_filter_test.py ############
events_filter_test.py 耗时 0.2s（退出码 0）

############ events_semantic_test.py ############
events_semantic_test.py 耗时 0.2s（退出码 0）

############ events_proactive_test.py ############
events_proactive_test.py 耗时 0.2s（退出码 0）

############ proactive_channel_test.py ############
[门禁·观察] proactive_channel_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-pch-env-5zlrmba7  ino=562949954365288
    [+] [dir] root-tmp:xlly-pch-env-ey0_8r30  ino=844424931075957
    [+] [dir] root-tmp:xlly-pch-env-f_l5mhr3  ino=562949954365295
    [+] [dir] root-tmp:xlly-pch-env-o8eg0sfd  ino=562949954365304
    [+] [dir] root-tmp:xlly-pch-env-yek9fnpx  ino=844424931075952
    [+] [dir] root-tmp:xlly-pch-rbu630ye  ino=3940649674893155
proactive_channel_test.py 耗时 1.2s（退出码 0）

############ proactive_outbox_api_test.py ############
[门禁·观察] proactive_outbox_api_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-pobx-env-6bg7tj1_  ino=844424931075965
    [+] [dir] root-tmp:xlly-pobx-env-jlmur991  ino=562949954365308
    [+] [dir] root-tmp:xlly-pobx-env-qx0ojh24  ino=562949954365318
    [+] [dir] root-tmp:xlly-pobx-erg14__v  ino=1688849861207927
proactive_outbox_api_test.py 耗时 1.1s（退出码 0）

############ proactive_webhook_test.py ############
proactive_webhook_test.py 耗时 4.1s（退出码 0）

############ proactive_stats_test.py ############
proactive_stats_test.py 耗时 0.5s（退出码 0）

############ proactive_decisions_test.py ############
proactive_decisions_test.py 耗时 0.4s（退出码 0）

############ sqlite_conn_test.py ############
[门禁·观察] sqlite_conn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllysqc-7shoioy6  ino=3377699721471876
sqlite_conn_test.py 耗时 0.3s（退出码 0）

############ routes_smoke_test.py ############
routes_smoke_test.py 耗时 3.5s（退出码 0）

############ status_runtime_test.py ############
status_runtime_test.py 耗时 1.0s（退出码 0）

############ trace_spans_test.py ############
[门禁·观察] trace_spans_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tracespans-7zfyhvo8  ino=5629499535157131
    [+] [dir] root-tmp:xlly-tsfiles-tgm6dd0t  ino=1125899907786646
trace_spans_test.py 耗时 0.9s（退出码 0）

############ trace_stats_detail_test.py ############
[门禁·观察] trace_stats_detail_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tstats-oav0moyi  ino=1125899907786652
trace_stats_detail_test.py 耗时 0.3s（退出码 0）

############ session_count_cache_test.py ############
[门禁·观察] session_count_cache_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllycnt-hvxqfn1o  ino=1125899907786659
session_count_cache_test.py 耗时 0.6s（退出码 0）

############ session_search_test.py ############
[门禁·观察] session_search_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesssearch-qcpzuye8  ino=1688849861207978
session_search_test.py 耗时 0.6s（退出码 0）

############ rag_conn_test.py ############
[门禁·观察] rag_conn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyrag-mb_yrx2w  ino=1688849861207992
rag_conn_test.py 耗时 0.2s（退出码 0）

############ upload_surface_test.py ############
upload_surface_test.py 耗时 1.9s（退出码 0）

############ wal_checkpoint_test.py ############
[门禁·观察] wal_checkpoint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllywal-k400qwy0  ino=1970324837918659
wal_checkpoint_test.py 耗时 0.3s（退出码 0）

############ logger_handle_test.py ############
[门禁·观察] logger_handle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyloghandle-_be0fzds  ino=1970324837918666
logger_handle_test.py 耗时 0.5s（退出码 0）

############ models_catalog_once_test.py ############
[门禁·观察] models_catalog_once_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllymc-goe9h4wx  ino=1125899907786706
models_catalog_once_test.py 耗时 0.2s（退出码 0）

############ power_mapping_test.py ############
power_mapping_test.py 耗时 0.2s（退出码 0）

############ event_bus_backpressure_test.py ############
[门禁·观察] event_bus_backpressure_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllybus-fh6yjvfz  ino=1125899907786711
event_bus_backpressure_test.py 耗时 10.1s（退出码 0）

############ token_meta_test.py ############
[门禁·观察] token_meta_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tokmeta_8_elci3k  ino=1688849861208028
token_meta_test.py 耗时 5.0s（退出码 0）

############ test_tui_monitor.py ############
test_tui_monitor.py 耗时 0.7s（退出码 0）

############ test_task_graph.py ############
test_task_graph.py 耗时 0.9s（退出码 0）

############ test_event_bus.py ############
[门禁·观察] test_event_bus.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-eventbus-gzo9rna2  ino=37436171903461347
test_event_bus.py 耗时 0.4s（退出码 0）

############ test_core_contract.py ############
test_core_contract.py 耗时 0.2s（退出码 0）

############ test_superagent_runtime.py ############
[门禁·观察] test_superagent_runtime.py 临时根新增 19 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sr-close-zvqsdmj4  ino=844424931076137
    [+] [dir] root-tmp:xlly-sr-snap-15q6r6go  ino=562949954365416
    [+] [dir] root-tmp:xlly-sr-snap-2r79fjnt  ino=1125899907786790
    [+] [dir] root-tmp:xlly-sr-snap-6fo1bc18  ino=1407374884497413
    [+] [dir] root-tmp:xlly-sr-snap-6svpcsbp  ino=562949954365469
    [+] [dir] root-tmp:xlly-sr-snap-6zcqbuku  ino=562949954365490
    [+] [dir] root-tmp:xlly-sr-snap-azipgha2  ino=562949954365462
    [+] [dir] root-tmp:xlly-sr-snap-b520zd6j  ino=1125899907786784
    [+] [dir] root-tmp:xlly-sr-snap-dgij5_jw  ino=562949954365457
    [+] [dir] root-tmp:xlly-sr-snap-f5t7pudd  ino=562949954365482
    [+] [dir] root-tmp:xlly-sr-snap-fvnynh3e  ino=1125899907786777
    [+] [dir] root-tmp:xlly-sr-snap-gla10nd0  ino=844424931076100
    [+] [dir] root-tmp:xlly-sr-snap-mlh22z5o  ino=844424931076131
    [+] [dir] root-tmp:xlly-sr-snap-moju0x3u  ino=1970324837918730
    [+] [dir] root-tmp:xlly-sr-snap-tp_4sn9q  ino=5066549581735930
    [+] [dir] root-tmp:xlly-sr-snap-x1bocnll  ino=844424931076109
    [+] [dir] root-tmp:xlly-sr-snapdir-bitwb6qc  ino=844424931076145
    [+] [dir] root-tmp:xlly-sr-tool-ctzqcz8d  ino=2533274791340050
    [+] [dir] root-tmp:xlly-superagent-6io_oh9h  ino=3096224744761316
test_superagent_runtime.py 耗时 10.7s（退出码 0）

############ superagent_tui_test.py ############
[门禁·观察] superagent_tui_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [file] root-tmp:xlly_superagent_40528.txt  ino=844424931076154
superagent_tui_test.py 耗时 1.7s（退出码 0）

############ superagent_quit_stop_test.py ############
superagent_quit_stop_test.py 耗时 0.5s（退出码 0）

############ test_session_manager.py ############
[门禁·观察] test_session_manager.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sm-root-0ol20xym  ino=2533274791340085
test_session_manager.py 耗时 2.5s（退出码 0）

############ concurrency_soak_test.py ############
concurrency_soak_test.py 耗时 2.3s（退出码 0）

############ test_superagent_http.py ############
[门禁·观察] test_superagent_http.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sa-http-05mfrwxw  ino=10414574139238454
test_superagent_http.py 耗时 2.1s（退出码 0）

############ task_honesty_test.py ############
[门禁·观察] task_honesty_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_q_reload_yvjjmzvm  ino=5066549581736004
    [+] [dir] root-tmp:xlly_task_honesty_pbyrk9qh  ino=4503599628314687
task_honesty_test.py 耗时 5.1s（退出码 0）

############ tool_args_contract_test.py ############
tool_args_contract_test.py 耗时 1.0s（退出码 0）

############ tool_result_honesty_test.py ############
tool_result_honesty_test.py 耗时 0.8s（退出码 0）

############ tools_mobile_honesty_test.py ############
[门禁·观察] tools_mobile_honesty_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mobilehonest_kc3jf609  ino=2533274791340113
tools_mobile_honesty_test.py 耗时 4.7s（退出码 0）

############ tools_security_honesty_test.py ############
tools_security_honesty_test.py 耗时 0.4s（退出码 0）

############ classifier_security_rules_test.py ############
classifier_security_rules_test.py 耗时 0.2s（退出码 0）

############ classifier_sensitive_path_test.py ############
classifier_sensitive_path_test.py 耗时 0.2s（退出码 0）

############ config_tools_redaction_test.py ############
[门禁·观察] config_tools_redaction_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgredact-_pgb9_02  ino=3940649674893402
config_tools_redaction_test.py 耗时 10.8s（退出码 0）

############ permission_matrix_test.py ############
permission_matrix_test.py 耗时 0.3s（退出码 0）

############ permission_option_semantics_test.py ############
permission_option_semantics_test.py 耗时 1.1s（退出码 0）

############ permission_boundary_notes_test.py ############
permission_boundary_notes_test.py 耗时 0.2s（退出码 0）

############ self_upgrade_test.py ############
self_upgrade_test.py 耗时 0.2s（退出码 0）

############ monitor_no_source_test.py ############
monitor_no_source_test.py 耗时 0.3s（退出码 0）

############ orphan_modules_test.py ############
orphan_modules_test.py 耗时 6.1s（退出码 0）

############ tool_risk_coverage_test.py ############
[门禁·观察] tool_risk_coverage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_l1_risk_i82xswk3  ino=7036874418710637
tool_risk_coverage_test.py 耗时 0.7s（退出码 0）

############ truncation_single_source_test.py ############
[门禁·观察] truncation_single_source_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tmpa8jjmlqz  ino=1125899907786867
truncation_single_source_test.py 耗时 0.3s（退出码 0）

############ self_upgrade_pending_verify_test.py ############
self_upgrade_pending_verify_test.py 耗时 0.3s（退出码 0）

############ turn_events_test.py ############
turn_events_test.py 耗时 0.4s（退出码 0）

############ plugin_trust_test.py ############
plugin_trust_test.py 耗时 0.4s（退出码 0）

############ subagent_kernel_test.py ############
[门禁·观察] subagent_kernel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-subkernel-75gdr7zb  ino=4222124651604085
subagent_kernel_test.py 耗时 0.4s（退出码 0）

############ subagent_registry_test.py ############
subagent_registry_test.py 耗时 3.2s（退出码 0）

############ redaction_test.py ############
redaction_test.py 耗时 0.3s（退出码 0）

############ storage_consistency_test.py ############
storage_consistency_test.py 耗时 0.2s（退出码 0）

############ memory_schema_test.py ############
[门禁·观察] memory_schema_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memschema-8sfsvvvh  ino=3377699721472126
memory_schema_test.py 耗时 3.5s（退出码 0）

############ team_board_test.py ############
team_board_test.py 耗时 2.1s（退出码 0）

############ layering_test.py ############
layering_test.py 耗时 6.6s（退出码 0）

############ files_boundary_test.py ############
[门禁·观察] files_boundary_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-boundary-out-e_5no6bj  ino=8162774325553290
files_boundary_test.py 耗时 0.2s（退出码 0）

############ last_workspace_test.py ############
last_workspace_test.py 耗时 0.2s（退出码 0）

############ sidebar_toggle_test.py ############
sidebar_toggle_test.py 耗时 0.4s（退出码 0）

############ esc_settings_interrupt_test.py ############
esc_settings_interrupt_test.py 耗时 0.8s（退出码 0）

############ tui_i18n_test.py ############
tui_i18n_test.py 耗时 0.2s（退出码 0）

############ tui_settings_split_test.py ############
tui_settings_split_test.py 耗时 0.8s（退出码 0）

############ tui_paste_merge_test.py ############
tui_paste_merge_test.py 耗时 1.2s（退出码 0）

############ tui_ctx_live_test.py ############
tui_ctx_live_test.py 耗时 0.8s（退出码 0）

############ tui_ask_draft_test.py ############
tui_ask_draft_test.py 耗时 1.3s（退出码 0）

############ cli_subcommands_test.py ############
cli_subcommands_test.py 耗时 14.0s（退出码 0）

############ cli_help_snapshot_test.py ############
cli_help_snapshot_test.py 耗时 0.5s（退出码 0）

############ data_backup_test.py ############
data_backup_test.py 耗时 6.0s（退出码 0）

############ autonomy_limits_test.py ############
[门禁·观察] autonomy_limits_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autolimit_sahs1hmm  ino=13510798883055753
autonomy_limits_test.py 耗时 4.6s（退出码 0）

############ session_handoff_e2e_test.py ############
[门禁·观察] session_handoff_e2e_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-devA-h4_621oe  ino=844424931076316
    [+] [dir] root-tmp:xlly-devB-s3300g8v  ino=562949954365661
    [+] [dir] root-tmp:xlly-devX-5iehy4or  ino=844424931076314
    [+] [dir] root-tmp:xlly-handoff-v_woiht6  ino=6192449488578739
    [+] [dir] root-tmp:xlly-wire-isr68aib  ino=562949954365662
session_handoff_e2e_test.py 耗时 0.9s（退出码 0）

############ inflight_tool_checkpoint_test.py ############
inflight_tool_checkpoint_test.py 耗时 2.5s（退出码 0）

############ handoff_security_test.py ############
handoff_security_test.py 耗时 1.1s（退出码 0）

############ lesson_lifecycle_test.py ############
[门禁·观察] lesson_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lesson-lifecycle-34504-1796675290496  ino=2814749768050921
lesson_lifecycle_test.py 耗时 1.8s（退出码 0）

############ dispatch_degrade_test.py ############
[门禁·观察] dispatch_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-dispatch-gi_zqlqw  ino=3377699721472234
dispatch_degrade_test.py 耗时 0.2s（退出码 0）

############ win_tools_p0_test.py ############
[门禁·观察] win_tools_p0_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-p0-e0vpvjp4  ino=2251799814629617
win_tools_p0_test.py 耗时 8.7s（退出码 0）

############ budget_forecast_test.py ############
budget_forecast_test.py 耗时 0.3s（退出码 0）

############ check_launchers_test.py ############
check_launchers_test.py 耗时 1.4s（退出码 1）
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
    Ran 7 tests in 1.231s
    
    FAILED (failures=1)
    === XLLY 四端启动器一致性校验 ===
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-tj3ww7nv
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
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-4ckbpgcs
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
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-j9vz661x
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
    
    [*] JSON：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-j9vz661x\out\launchers.json
---- check_launchers_test.py stdout 结束 ----

############ context_budget_trim_test.py ############
[门禁·观察] context_budget_trim_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cb-handle-cxexgw3v  ino=2814749768050942
    [+] [dir] root-tmp:xlly-contextbudget-83_jlstb  ino=4503599628314867
context_budget_trim_test.py 耗时 113.7s（退出码 0）

############ eval_capability_split_test.py ############
eval_capability_split_test.py 耗时 0.2s（退出码 0）

############ graphics_frame_test.py ############
graphics_frame_test.py 耗时 1.5s（退出码 0）

############ handoff_context_test.py ############
handoff_context_test.py 耗时 0.9s（退出码 0）

############ lessons_test.py ############
lessons_test.py 耗时 1.8s（退出码 0）

############ peer_router_test.py ############
[门禁·观察] peer_router_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-peer-router-7cmd1fnu  ino=7599824372132101
peer_router_test.py 耗时 0.2s（退出码 0）

############ resume_e2e_test.py ############
[门禁·观察] resume_e2e_test.py 临时根新增 5 项（其中同名重建 5）
    [~] [dir] repo-tmp:resume-e2e/kill-after-ledger  ino=21392098230430493
    [~] [dir] repo-tmp:resume-e2e/kill-after-return  ino=12103423998710247
    [~] [dir] repo-tmp:resume-e2e/kill-before-first  ino=18295873486613252
    [~] [dir] repo-tmp:resume-e2e/kill-during-side  ino=16044073672878955
    [~] [dir] repo-tmp:resume-e2e/reference  ino=17169973579612930
resume_e2e_test.py 耗时 5.9s（退出码 0）

############ session_lease_test.py ############
session_lease_test.py 耗时 4.8s（退出码 0）

############ task_graph_isolation_test.py ############
task_graph_isolation_test.py 耗时 0.8s（退出码 0）

############ tool_scheduler_test.py ############
[门禁·观察] tool_scheduler_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-toolsched-82cm2g_s  ino=25895697858152750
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
trace_test.py 耗时 5.6s（退出码 0）

############ triggers_test.py ############
triggers_test.py 耗时 1.1s（退出码 0）

############ tui_input_multiline_test.py ############
tui_input_multiline_test.py 耗时 0.4s（退出码 0）

############ tui_monitor_v2_test.py ############
tui_monitor_v2_test.py 耗时 1.2s（退出码 0）

############ turn_budget_test.py ############
[门禁·观察] turn_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-turnbudget-oarivp3p  ino=4785074605025550
turn_budget_test.py 耗时 4.2s（退出码 0）

############ ui_zero_width_test.py ############
ui_zero_width_test.py 耗时 0.3s（退出码 0）

############ agent_router_test.py ############
agent_router_test.py 耗时 0.7s（退出码 0）

############ approval_memory_test.py ############
approval_memory_test.py 耗时 0.7s（退出码 0）

############ approval_test.py ############
approval_test.py 耗时 0.9s（退出码 0）

############ approval_ticket_test.py ############
approval_ticket_test.py 耗时 0.7s（退出码 0）

############ arg_parser_test.py ############
arg_parser_test.py 耗时 0.2s（退出码 0）

############ audit_export_test.py ############
audit_export_test.py 耗时 0.6s（退出码 0）

############ audit_trace_test.py ############
audit_trace_test.py 耗时 0.3s（退出码 0）

############ autonomy_policy_test.py ############
autonomy_policy_test.py 耗时 0.2s（退出码 0）

############ budget_guard_test.py ############
budget_guard_test.py 耗时 0.2s（退出码 0）

############ capability_matrix_test.py ############
capability_matrix_test.py 耗时 0.4s（退出码 0）

############ capability_negotiation_test.py ############
capability_negotiation_test.py 耗时 0.3s（退出码 0）

############ checkpoint_store_test.py ############
checkpoint_store_test.py 耗时 0.8s（退出码 0）

############ checkpoint_test.py ############
checkpoint_test.py 耗时 0.6s（退出码 0）

############ clipboard_bridge_test.py ############
clipboard_bridge_test.py 耗时 0.2s（退出码 0）

############ command_palette_test.py ############
command_palette_test.py 耗时 0.2s（退出码 0）

############ config_hot_reload_test.py ############
config_hot_reload_test.py 耗时 0.2s（退出码 0）

############ config_layers_test.py ############
config_layers_test.py 耗时 0.5s（退出码 0）

############ conflict_resolver_test.py ############
conflict_resolver_test.py 耗时 0.5s（退出码 0）

############ cost_meter_test.py ############
cost_meter_test.py 耗时 0.2s（退出码 0）

############ dag_analysis_test.py ############
dag_analysis_test.py 耗时 0.2s（退出码 0）

############ degraded_mode_test.py ############
degraded_mode_test.py 耗时 0.2s（退出码 0）

############ dep_order_test.py ############
dep_order_test.py 耗时 0.8s（退出码 0）

############ error_hints_test.py ############
error_hints_test.py 耗时 0.3s（退出码 0）

############ event_journal_test.py ############
event_journal_test.py 耗时 0.6s（退出码 0）

############ event_replay_test.py ############
event_replay_test.py 耗时 0.5s（退出码 0）

############ failure_ledger_test.py ############
failure_ledger_test.py 耗时 0.4s（退出码 0）

############ fuzzy_suggest_test.py ############
fuzzy_suggest_test.py 耗时 0.6s（退出码 0）

############ gfx_test.py ############
gfx_test.py 耗时 0.3s（退出码 0）

############ handoff_plan_test.py ############
handoff_plan_test.py 耗时 0.4s（退出码 0）

############ handoff_protocol_test.py ############
handoff_protocol_test.py 耗时 1.2s（退出码 0）

############ heartbeat_test.py ############
heartbeat_test.py 耗时 0.3s（退出码 0）

############ idempotency_ledger_test.py ############
idempotency_ledger_test.py 耗时 0.2s（退出码 0）

############ layout_width_test.py ############
layout_width_test.py 耗时 0.1s（退出码 0）

############ lesson_index_test.py ############
lesson_index_test.py 耗时 0.8s（退出码 0）

############ lesson_store_test.py ############
lesson_store_test.py 耗时 0.3s（退出码 0）

############ log_levels_test.py ############
log_levels_test.py 耗时 0.2s（退出码 0）

############ memory_store_test.py ############
memory_store_test.py 耗时 0.2s（退出码 0）

############ metrics_aggregate_test.py ############
metrics_aggregate_test.py 耗时 0.2s（退出码 0）

############ notification_queue_test.py ############
notification_queue_test.py 耗时 0.2s（退出码 0）

############ offline_queue_test.py ############
offline_queue_test.py 耗时 0.7s（退出码 0）

############ output_truncator_test.py ############
output_truncator_test.py 耗时 0.2s（退出码 0）

############ patch_applier_test.py ############
patch_applier_test.py 耗时 0.1s（退出码 0）

############ path_sandbox_test.py ############
path_sandbox_test.py 耗时 0.5s（退出码 0）

############ plan_cache_test.py ############
plan_cache_test.py 耗时 0.2s（退出码 0）

############ plan_review_test.py ############
plan_review_test.py 耗时 0.5s（退出码 0）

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
session_index_test.py 耗时 5.0s（退出码 0）

############ session_snapshot_migrate_test.py ############
session_snapshot_migrate_test.py 耗时 0.2s（退出码 0）

############ spend_predictor_test.py ############
spend_predictor_test.py 耗时 0.2s（退出码 0）

############ step_ledger_test.py ############
step_ledger_test.py 耗时 0.6s（退出码 0）

############ test_cost_model.py ############
test_cost_model.py 耗时 0.1s（退出码 0）

############ text_table_test.py ############
text_table_test.py 耗时 0.4s（退出码 0）

############ time_budget_slicer_test.py ############
time_budget_slicer_test.py 耗时 0.2s（退出码 0）

############ tool_registry_v2_test.py ############
[门禁·观察] tool_registry_v2_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-toolreg2-sub-56ldwcfb  ino=8725724278974745
    [+] [dir] root-tmp:xlly-toolreg2-sub-5_7wv0a9  ino=3940649674893597
    [+] [dir] root-tmp:xlly-toolreg2-sub-gqy6wx31  ino=8725724278974746
    [+] [dir] root-tmp:xlly-toolreg2-test-qd6ri6qz  ino=34058472182933781
tool_registry_v2_test.py 耗时 1.0s（退出码 0）

############ tool_result_cache_test.py ############
tool_result_cache_test.py 耗时 0.4s（退出码 0）

############ tool_schema_test.py ############
tool_schema_test.py 耗时 0.2s（退出码 0）

############ tui_quantize_test.py ############
tui_quantize_test.py 耗时 0.5s（退出码 0）

############ tui_supervisor_test.py ############
tui_supervisor_test.py 耗时 0.2s（退出码 0）

############ tui_tool_badge_test.py ############
[门禁·观察] tui_tool_badge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_badge_j0o7m0zy  ino=5910974511868190
tui_tool_badge_test.py 耗时 0.8s（退出码 0）

############ backoff_schedule_test.py ############
backoff_schedule_test.py 耗时 0.2s（退出码 0）

############ core_context_pack_test.py ############
core_context_pack_test.py 耗时 0.2s（退出码 0）

############ device_clock_test.py ############
device_clock_test.py 耗时 0.3s（退出码 0）

############ progress_bar_test.py ############
progress_bar_test.py 耗时 0.2s（退出码 0）

############ task_queue_test.py ############
task_queue_test.py 耗时 0.2s（退出码 0）

############ session_manager_test.py ############
session_manager_test.py 耗时 1.1s（退出码 0）

############ task_graph_test.py ############
[门禁·观察] task_graph_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_task_graph_l11_x1tnk53l  ino=5910974511868199
task_graph_test.py 耗时 0.5s（退出码 0）

############ panels_progress_bar_test.py ############
[门禁·观察] panels_progress_bar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progressbar-nv9ip1zt  ino=8444249302264102
panels_progress_bar_test.py 耗时 0.2s（退出码 0）

############ command_completion_parity_test.py ############
command_completion_parity_test.py 耗时 0.2s（退出码 0）

############ egress_policy_test.py ############
egress_policy_test.py 耗时 0.9s（退出码 0）

############ goal_config_binding_test.py ############
goal_config_binding_test.py 耗时 0.3s（退出码 0）

############ handoff_transport_test.py ############
[门禁·观察] handoff_transport_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-htA-0hk13ga5  ino=2251799814629677
    [+] [dir] root-tmp:xlly-htB-gsb6n53_  ino=1688849861208366
    [+] [dir] root-tmp:xlly-htFrame-phot7i47  ino=1407374884497722
    [+] [dir] root-tmp:xlly-htLocal-dh3hbv11  ino=844424931076420
    [+] [dir] root-tmp:xlly-htMix-8am867pb  ino=844424931076414
    [+] [dir] root-tmp:xlly-htTrunc-jz66hofn  ino=844424931076417
    [+] [dir] root-tmp:xlly-transport-6c6nhkov  ino=3940649674893609
handoff_transport_test.py 耗时 2.7s（退出码 0）

############ i18n_glossary_test.py ############
i18n_glossary_test.py 耗时 0.3s（退出码 0）

############ i18n_parity_test.py ############
i18n_parity_test.py 耗时 0.3s（退出码 0）

############ i18n_zh_simplified_test.py ############
i18n_zh_simplified_test.py 耗时 4.6s（退出码 0）

############ i18n_keyref_test.py ############
i18n_keyref_test.py 耗时 11.9s（退出码 0）

############ self_eval_gate_core_test.py ############
self_eval_gate_core_test.py 耗时 0.2s（退出码 0）

############ self_eval_gate_scorer_test.py ############
self_eval_gate_scorer_test.py 耗时 0.5s（退出码 0）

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
tui_codeblock_copy_test.py 耗时 0.7s（退出码 0）

############ tui_dialog_width_test.py ############
tui_dialog_width_test.py 耗时 0.6s（退出码 0）

############ tui_dirty_test.py ############
tui_dirty_test.py 耗时 0.3s（退出码 0）

############ tui_drag_release_lost_test.py ############
tui_drag_release_lost_test.py 耗时 0.8s（退出码 0）

############ tui_focus_test.py ############
tui_focus_test.py 耗时 0.4s（退出码 0）

############ tui_mouse_release_test.py ############
tui_mouse_release_test.py 耗时 1.2s（退出码 0）

############ tui_perf_bench_test.py ############
tui_perf_bench_test.py 耗时 8.6s（退出码 0）

############ tui_selection_invariant_test.py ############
tui_selection_invariant_test.py 耗时 0.3s（退出码 0）

############ tui_solid_capsule_test.py ############
tui_solid_capsule_test.py 耗时 0.2s（退出码 0）

############ tui_table_v2_test.py ############
tui_table_v2_test.py 耗时 0.2s（退出码 0）

############ tui_viewport_test.py ############
tui_viewport_test.py 耗时 0.6s（退出码 0）

############ tui_widgets_test.py ############
tui_widgets_test.py 耗时 0.2s（退出码 0）

############ ui_text_test.py ############
ui_text_test.py 耗时 0.1s（退出码 0）

############ ui_tokens_doc_test.py ############
ui_tokens_doc_test.py 耗时 0.2s（退出码 0）

############ ui_toolmap_test.py ############
ui_toolmap_test.py 耗时 0.1s（退出码 0）

############ width_single_source_test.py ############
width_single_source_test.py 耗时 7.4s（退出码 0）

{
  "ok": false,
  "total": 575,
  "suites": [
    {
      "suite": "smoke_test.py",
      "rc": 0,
      "note": "smoke_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "manifest_test.py",
      "rc": 0,
      "note": "manifest_test.py 耗时 3.8s（退出码 0）"
    },
    {
      "suite": "ai_docs_test.py",
      "rc": 0,
      "note": "ai_docs_test.py 耗时 18.1s（退出码 0）"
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
      "note": "sync_contract_test.py 耗时 0.2s（退出码 0）"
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
      "note": "device_id_test.py 耗时 0.3s（退出码 0）"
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
      "note": "cli_command_registry_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "block_audit.py",
      "rc": 0,
      "note": "block_audit.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "behavior_test.py",
      "rc": 0,
      "note": "behavior_test.py 耗时 16.6s（退出码 0）"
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
      "note": "proactive_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "context_importance_test.py",
      "rc": 0,
      "note": "context_importance_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "context_budget_test.py",
      "rc": 0,
      "note": "context_budget_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "ctxcache_test.py",
      "rc": 0,
      "note": "ctxcache_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "context_layers_test.py",
      "rc": 0,
      "note": "context_layers_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "resume_journal_test.py",
      "rc": 0,
      "note": "resume_journal_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "resume_prompt_test.py",
      "rc": 0,
      "note": "resume_prompt_test.py 耗时 0.3s（退出码 0）"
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
      "note": "watchdog_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "scheduler_async_test.py",
      "rc": 0,
      "note": "scheduler_async_test.py 耗时 2.8s（退出码 0）"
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
      "note": "server_security_test.py 耗时 4.5s（退出码 0）"
    },
    {
      "suite": "rate_limit_localhost_test.py",
      "rc": 0,
      "note": "rate_limit_localhost_test.py 耗时 4.1s（退出码 0）"
    },
    {
      "suite": "rate_limit_lan_test.py",
      "rc": 0,
      "note": "rate_limit_lan_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "web_config_set_test.py",
      "rc": 0,
      "note": "web_config_set_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "git_diff_route_test.py",
      "rc": 0,
      "note": "git_diff_route_test.py 耗时 2.1s（退出码 0）"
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
      "note": "live_progress_test.py 耗时 6.2s（退出码 0）"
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
      "note": "cli_ui_spec_test.py 耗时 0.2s（退出码 0）"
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
      "note": "cli_tool_render_test.py 耗时 0.2s（退出码 0）"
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
      "note": "eval_proactive_gate_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "eval_memory_recall_test.py",
      "rc": 0,
      "note": "eval_memory_recall_test.py 耗时 2.1s（退出码 0）"
    },
    {
      "suite": "eval_baseline_test.py",
      "rc": 0,
      "note": "eval_baseline_test.py 耗时 2.6s（退出码 0）"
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
      "note": "eval_gate_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "self_eval_gate_test.py",
      "rc": 0,
      "note": "self_eval_gate_test.py 耗时 0.5s（退出码 0）"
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
      "note": "memory_layer_hint_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "memory_audit_test.py",
      "rc": 0,
      "note": "memory_audit_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "memory_remediate_test.py",
      "rc": 0,
      "note": "memory_remediate_test.py 耗时 1.4s（退出码 0）"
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
      "note": "launcher_cli_test.py 耗时 4.5s（退出码 0）"
    },
    {
      "suite": "launcher_menu_standard_test.py",
      "rc": 0,
      "note": "launcher_menu_standard_test.py 耗时 0.0s（退出码 0）"
    },
    {
      "suite": "model_switch_test.py",
      "rc": 0,
      "note": "model_switch_test.py 耗时 8.7s（退出码 0）"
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
      "note": "tui_app_test.py 耗时 24.2s（退出码 0）"
    },
    {
      "suite": "tui_tool_flood_test.py",
      "rc": 0,
      "note": "tui_tool_flood_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_semantic_color_icon_test.py",
      "rc": 0,
      "note": "tui_semantic_color_icon_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_table_render_test.py",
      "rc": 0,
      "note": "tui_table_render_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_data_table_render_test.py",
      "rc": 0,
      "note": "tui_data_table_render_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_display_bugfix_test.py",
      "rc": 0,
      "note": "tui_display_bugfix_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_hit_click_bugfix_test.py",
      "rc": 0,
      "note": "tui_hit_click_bugfix_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "tui_session_scope_bugfix_test.py",
      "rc": 0,
      "note": "tui_session_scope_bugfix_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_state_bugfix_test.py",
      "rc": 0,
      "note": "tui_state_bugfix_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "render_graphics_test.py",
      "rc": 0,
      "note": "render_graphics_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_code_block_copy_test.py",
      "rc": 0,
      "note": "tui_code_block_copy_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_drag_abort_test.py",
      "rc": 0,
      "note": "tui_drag_abort_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tui_copy_clean_source_test.py",
      "rc": 0,
      "note": "tui_copy_clean_source_test.py 耗时 0.8s（退出码 0）"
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
      "note": "tui_native2_exit_interrupt_test.py 耗时 0.2s（退出码 0）"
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
      "note": "tui_settings_audit_test.py 耗时 1.0s（退出码 0）"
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
      "note": "tui_settings_full_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "agentlang_settings_group_test.py",
      "rc": 0,
      "note": "agentlang_settings_group_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "settings_cli_tui_parity_test.py",
      "rc": 0,
      "note": "settings_cli_tui_parity_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "session_chips_test.py",
      "rc": 0,
      "note": "session_chips_test.py 耗时 0.8s（退出码 0）"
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
      "note": "platform_concentration_test.py 耗时 8.5s（退出码 0）"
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
      "note": "tui_esc_button_test.py 耗时 4.5s（退出码 0）"
    },
    {
      "suite": "tui_goal_progress_test.py",
      "rc": 0,
      "note": "tui_goal_progress_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_client_contract_test.py",
      "rc": 0,
      "note": "tui_client_contract_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "tui_module_split_test.py",
      "rc": 0,
      "note": "tui_module_split_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_footer_anchor_test.py",
      "rc": 0,
      "note": "tui_footer_anchor_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "tui_escape_injection_test.py",
      "rc": 0,
      "note": "tui_escape_injection_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "optional_deps_test.py",
      "rc": 0,
      "note": "optional_deps_test.py 耗时 3.7s（退出码 0）"
    },
    {
      "suite": "locked_aead_test.py",
      "rc": 0,
      "note": "locked_aead_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "tui_prompt_input_test.py",
      "rc": 0,
      "note": "tui_prompt_input_test.py 耗时 0.6s（退出码 0）"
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
      "note": "client_stream_live_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "cli_stream_preview_test.py",
      "rc": 0,
      "note": "cli_stream_preview_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "longterm_memory_test.py",
      "rc": 0,
      "note": "longterm_memory_test.py 耗时 2.8s（退出码 0）"
    },
    {
      "suite": "memory_recall_rank_test.py",
      "rc": 0,
      "note": "memory_recall_rank_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "query_expand_test.py",
      "rc": 0,
      "note": "query_expand_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "memory_graph_test.py",
      "rc": 0,
      "note": "memory_graph_test.py 耗时 0.5s（退出码 0）"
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
      "note": "tui_click_dispatch_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tui_turn_visibility_test.py",
      "rc": 0,
      "note": "tui_turn_visibility_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_glyph_encoding_test.py",
      "rc": 0,
      "note": "tui_glyph_encoding_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "model_add_page_test.py",
      "rc": 0,
      "note": "model_add_page_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "model_cfg_string_shape_test.py",
      "rc": 0,
      "note": "model_cfg_string_shape_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "config_write_guard_test.py",
      "rc": 0,
      "note": "config_write_guard_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "web_providers_test.py",
      "rc": 0,
      "note": "web_providers_test.py 耗时 2.5s（退出码 0）"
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
      "note": "settings_not_hollow_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "cloud_tty_regression_test.py",
      "rc": 0,
      "note": "cloud_tty_regression_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "model_state_test.py",
      "rc": 0,
      "note": "model_state_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "model_key_store_test.py",
      "rc": 0,
      "note": "model_key_store_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "tui_depth_test.py",
      "rc": 0,
      "note": "tui_depth_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_mode_display_test.py",
      "rc": 0,
      "note": "tui_mode_display_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_auto_session_test.py",
      "rc": 0,
      "note": "tui_auto_session_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_block_width_test.py",
      "rc": 0,
      "note": "tui_block_width_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_ui_fixes_test.py",
      "rc": 0,
      "note": "tui_ui_fixes_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "tui_display_audit.py",
      "rc": 0,
      "note": "tui_display_audit.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "tui_menu_audit.py",
      "rc": 0,
      "note": "tui_menu_audit.py 耗时 6.9s（退出码 0）"
    },
    {
      "suite": "tui_button_audit.py",
      "rc": 0,
      "note": "tui_button_audit.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "tui_perf_test.py",
      "rc": 0,
      "note": "tui_perf_test.py 耗时 1.2s（退出码 0）"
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
      "note": "project_rules_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "event_coverage_test.py",
      "rc": 0,
      "note": "event_coverage_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "completion_test.py",
      "rc": 0,
      "note": "completion_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "lineedit_test.py",
      "rc": 0,
      "note": "lineedit_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "lineedit_shared_test.py",
      "rc": 0,
      "note": "lineedit_shared_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "cli_history_test.py",
      "rc": 0,
      "note": "cli_history_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "search_test.py",
      "rc": 0,
      "note": "search_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "turn_snapshot_test.py",
      "rc": 0,
      "note": "turn_snapshot_test.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "preset_audit_test.py",
      "rc": 0,
      "note": "preset_audit_test.py 耗时 0.9s（退出码 0）"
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
      "note": "task_checkpoint_test.py 耗时 0.8s（退出码 0）"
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
      "note": "file_diff_guard_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "jobs_persistence_test.py",
      "rc": 0,
      "note": "jobs_persistence_test.py 耗时 6.0s（退出码 0）"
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
      "note": "ckg_inject_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "mode_runtime_test.py",
      "rc": 0,
      "note": "mode_runtime_test.py 耗时 5.9s（退出码 0）"
    },
    {
      "suite": "autopilot_test.py",
      "rc": 0,
      "note": "autopilot_test.py 耗时 2.0s（退出码 0）"
    },
    {
      "suite": "expert_team_test.py",
      "rc": 0,
      "note": "expert_team_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "modes_test.py",
      "rc": 0,
      "note": "modes_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "modes_e2e_test.py",
      "rc": 0,
      "note": "modes_e2e_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "test_plan_mode.py",
      "rc": 0,
      "note": "test_plan_mode.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "test_mode_orchestrator.py",
      "rc": 0,
      "note": "test_mode_orchestrator.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "learning_loop_test.py",
      "rc": 0,
      "note": "learning_loop_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "learning_feedback_test.py",
      "rc": 0,
      "note": "learning_feedback_test.py 耗时 2.9s（退出码 0）"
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
      "note": "root_report_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "goal_state_test.py",
      "rc": 0,
      "note": "goal_state_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "upgrade_v0281_test.py",
      "rc": 0,
      "note": "upgrade_v0281_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "learning_sink_test.py",
      "rc": 0,
      "note": "learning_sink_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "failure_loop_e2e_test.py",
      "rc": 0,
      "note": "failure_loop_e2e_test.py 耗时 2.0s（退出码 0）"
    },
    {
      "suite": "atomic_write_test.py",
      "rc": 0,
      "note": "atomic_write_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "host_deps_test.py",
      "rc": 0,
      "note": "host_deps_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "goal_budget_ledger_test.py",
      "rc": 0,
      "note": "goal_budget_ledger_test.py 耗时 3.6s（退出码 0）"
    },
    {
      "suite": "goal_provider_usage_test.py",
      "rc": 0,
      "note": "goal_provider_usage_test.py 耗时 3.2s（退出码 0）"
    },
    {
      "suite": "goal_ledger_cli_test.py",
      "rc": 0,
      "note": "goal_ledger_cli_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "goal_evidence_sandbox_test.py",
      "rc": 0,
      "note": "goal_evidence_sandbox_test.py 耗时 8.6s（退出码 0）"
    },
    {
      "suite": "goal_web_selfdrive_test.py",
      "rc": 0,
      "note": "goal_web_selfdrive_test.py 耗时 2.9s（退出码 0）"
    },
    {
      "suite": "goal_web_e2e_test.py",
      "rc": 0,
      "note": "goal_web_e2e_test.py 耗时 45.8s（退出码 0）"
    },
    {
      "suite": "goal_selfdrive_faults_test.py",
      "rc": 0,
      "note": "goal_selfdrive_faults_test.py 耗时 3.1s（退出码 0）"
    },
    {
      "suite": "goal_contract_doc_test.py",
      "rc": 0,
      "note": "goal_contract_doc_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "goal_longrun_soak_test.py",
      "rc": 0,
      "note": "goal_longrun_soak_test.py 耗时 3.2s（退出码 0）"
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
      "note": "goal_ledger_chain_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "goal_chain_anchor_test.py",
      "rc": 0,
      "note": "goal_chain_anchor_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "goal_anchor_token_test.py",
      "rc": 0,
      "note": "goal_anchor_token_test.py 耗时 1.2s（退出码 0）"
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
      "note": "goal_cli_errorpaths_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "goal_heartbeat_stop_test.py",
      "rc": 0,
      "note": "goal_heartbeat_stop_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "goal_persist_cwd_test.py",
      "rc": 0,
      "note": "goal_persist_cwd_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "danger_false_positive_test.py",
      "rc": 0,
      "note": "danger_false_positive_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "danger_confirm_test.py",
      "rc": 0,
      "note": "danger_confirm_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "human_judgment_test.py",
      "rc": 0,
      "note": "human_judgment_test.py 耗时 0.1s（退出码 0）"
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
      "note": "render_shape_robustness_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "open_encoding_guard_test.py",
      "rc": 0,
      "note": "open_encoding_guard_test.py 耗时 21.3s（退出码 0）"
    },
    {
      "suite": "fd_leak_guard_test.py",
      "rc": 0,
      "note": "fd_leak_guard_test.py 耗时 7.6s（退出码 0）"
    },
    {
      "suite": "resource_leak_guard_test.py",
      "rc": 0,
      "note": "resource_leak_guard_test.py 耗时 7.7s（退出码 0）"
    },
    {
      "suite": "subprocess_timeout_guard_test.py",
      "rc": 0,
      "note": "subprocess_timeout_guard_test.py 耗时 4.4s（退出码 0）"
    },
    {
      "suite": "server_concurrency_test.py",
      "rc": 0,
      "note": "server_concurrency_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "adb_discovery_test.py",
      "rc": 0,
      "note": "adb_discovery_test.py 耗时 3.8s（退出码 0）"
    },
    {
      "suite": "atomic_write_guard_test.py",
      "rc": 0,
      "note": "atomic_write_guard_test.py 耗时 6.5s（退出码 0）"
    },
    {
      "suite": "json_read_guard_test.py",
      "rc": 0,
      "note": "json_read_guard_test.py 耗时 8.0s（退出码 0）"
    },
    {
      "suite": "env_parse_guard_test.py",
      "rc": 0,
      "note": "env_parse_guard_test.py 耗时 8.3s（退出码 0）"
    },
    {
      "suite": "run_quick_env_test.py",
      "rc": 0,
      "note": "run_quick_env_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "import_all_modules_test.py",
      "rc": 0,
      "note": "import_all_modules_test.py 耗时 2.9s（退出码 0），含 skip 标记"
    },
    {
      "suite": "selfcheck_report_test.py",
      "rc": 0,
      "note": "selfcheck_report_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "goal_ctrl_c_stop_test.py",
      "rc": 0,
      "note": "goal_ctrl_c_stop_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "goal_ctrlc_wiring_test.py",
      "rc": 0,
      "note": "goal_ctrlc_wiring_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "goal_selfcall_base_test.py",
      "rc": 0,
      "note": "goal_selfcall_base_test.py 耗时 0.2s（退出码 0）"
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
      "note": "arch_port_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "arch_frugal_test.py",
      "rc": 0,
      "note": "arch_frugal_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "arch_cascade_test.py",
      "rc": 0,
      "note": "arch_cascade_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "arch_tournament_test.py",
      "rc": 0,
      "note": "arch_tournament_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "arch_xlly_test.py",
      "rc": 0,
      "note": "arch_xlly_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "arch_fleet_test.py",
      "rc": 0,
      "note": "arch_fleet_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "arch_catalog_test.py",
      "rc": 0,
      "note": "arch_catalog_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "self_orchestration_test.py",
      "rc": 0,
      "note": "self_orchestration_test.py 耗时 1.8s（退出码 0）"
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
      "note": "failure_injection_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "mcp_orchestrate_test.py",
      "rc": 0,
      "note": "mcp_orchestrate_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "mcp_server_test.py",
      "rc": 0,
      "note": "mcp_server_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "locked_pack_test.py",
      "rc": 0,
      "note": "locked_pack_test.py 耗时 5.5s（退出码 0）"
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
      "note": "agents_lang_reliable_test.py 耗时 6.7s（退出码 0）"
    },
    {
      "suite": "agents_lang_caps_test.py",
      "rc": 0,
      "note": "agents_lang_caps_test.py 耗时 2.1s（退出码 0）"
    },
    {
      "suite": "agents_lang_handoff_test.py",
      "rc": 0,
      "note": "agents_lang_handoff_test.py 耗时 14.2s（退出码 0）"
    },
    {
      "suite": "agents_lang_discovery_test.py",
      "rc": 0,
      "note": "agents_lang_discovery_test.py 耗时 10.8s（退出码 0）"
    },
    {
      "suite": "fleet_view_test.py",
      "rc": 0,
      "note": "fleet_view_test.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "model_routing_test.py",
      "rc": 0,
      "note": "model_routing_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "tool_schema_lean_test.py",
      "rc": 0,
      "note": "tool_schema_lean_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "config_knobs_test.py",
      "rc": 0,
      "note": "config_knobs_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "llm_retry_test.py",
      "rc": 0,
      "note": "llm_retry_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "llm_stats_test.py",
      "rc": 0,
      "note": "llm_stats_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "llm_degraded_chain_test.py",
      "rc": 0,
      "note": "llm_degraded_chain_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "llm_events_test.py",
      "rc": 0,
      "note": "llm_events_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "fleet_readiness_test.py",
      "rc": 0,
      "note": "fleet_readiness_test.py 耗时 0.5s（退出码 0）"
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
      "note": "tool_seq_timeout_test.py 耗时 0.9s（退出码 0）"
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
      "note": "parallel_batch_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "runtime_reset_test.py",
      "rc": 0,
      "note": "runtime_reset_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_pending_turn_test.py",
      "rc": 0,
      "note": "tui_pending_turn_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "apply_patch_test.py",
      "rc": 0,
      "note": "apply_patch_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "memory_autorecall_test.py",
      "rc": 0,
      "note": "memory_autorecall_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "repo_map_test.py",
      "rc": 0,
      "note": "repo_map_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "git_snapshot_test.py",
      "rc": 0,
      "note": "git_snapshot_test.py 耗时 4.5s（退出码 0）"
    },
    {
      "suite": "verify_change_test.py",
      "rc": 0,
      "note": "verify_change_test.py 耗时 6.1s（退出码 0）"
    },
    {
      "suite": "code_symbols_test.py",
      "rc": 0,
      "note": "code_symbols_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "read_symbol_test.py",
      "rc": 0,
      "note": "read_symbol_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "find_symbol_test.py",
      "rc": 0,
      "note": "find_symbol_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "run_single_test_test.py",
      "rc": 0,
      "note": "run_single_test_test.py 耗时 0.7s（退出码 0），含 skip 标记"
    },
    {
      "suite": "review_change_test.py",
      "rc": 0,
      "note": "review_change_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "context_pack_test.py",
      "rc": 0,
      "note": "context_pack_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "read_lines_test.py",
      "rc": 0,
      "note": "read_lines_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "mcp_client_test.py",
      "rc": 0,
      "note": "mcp_client_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "mcp_allowlist_test.py",
      "rc": 0,
      "note": "mcp_allowlist_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "mcp_reconnect_test.py",
      "rc": 0,
      "note": "mcp_reconnect_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "mcp_observability_test.py",
      "rc": 0,
      "note": "mcp_observability_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "mcp_resources_test.py",
      "rc": 0,
      "note": "mcp_resources_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "mcp_prompts_test.py",
      "rc": 0,
      "note": "mcp_prompts_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "mcp_project_config_test.py",
      "rc": 0,
      "note": "mcp_project_config_test.py 耗时 0.5s（退出码 0）"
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
      "note": "skill_catalog_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "git_diff_test.py",
      "rc": 0,
      "note": "git_diff_test.py 耗时 4.1s（退出码 0）"
    },
    {
      "suite": "git_log_test.py",
      "rc": 0,
      "note": "git_log_test.py 耗时 8.7s（退出码 0）"
    },
    {
      "suite": "git_blame_test.py",
      "rc": 0,
      "note": "git_blame_test.py 耗时 4.1s（退出码 0）"
    },
    {
      "suite": "git_show_test.py",
      "rc": 0,
      "note": "git_show_test.py 耗时 5.3s（退出码 0）"
    },
    {
      "suite": "mcp_server_requests_test.py",
      "rc": 0,
      "note": "mcp_server_requests_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "budget_status_test.py",
      "rc": 0,
      "note": "budget_status_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "llm_cache_stats_test.py",
      "rc": 0,
      "note": "llm_cache_stats_test.py 耗时 0.6s（退出码 0）"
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
      "note": "session_fork_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "lineage_tree_skills_stats_test.py",
      "rc": 0,
      "note": "lineage_tree_skills_stats_test.py 耗时 1.2s（退出码 0）"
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
      "note": "workspace_scoped_sessions_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "workspace_files_test.py",
      "rc": 0,
      "note": "workspace_files_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "dsh_cmds_test.py",
      "rc": 0,
      "note": "dsh_cmds_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_dsh_sidebar_test.py",
      "rc": 0,
      "note": "tui_dsh_sidebar_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "mode_stop_cli_test.py",
      "rc": 0,
      "note": "mode_stop_cli_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tool_timeout_test.py",
      "rc": 0,
      "note": "tool_timeout_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "steer_lifecycle_test.py",
      "rc": 0,
      "note": "steer_lifecycle_test.py 耗时 1.2s（退出码 0）"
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
      "note": "audit_cli_test.py 耗时 97.4s（退出码 0）"
    },
    {
      "suite": "knowledge_test.py",
      "rc": 0,
      "note": "knowledge_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "rerank_test.py",
      "rc": 0,
      "note": "rerank_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "no_work_gate_test.py",
      "rc": 0,
      "note": "no_work_gate_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "token_budget_test.py",
      "rc": 0,
      "note": "token_budget_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "turn_context_test.py",
      "rc": 0,
      "note": "turn_context_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "arch_port_multi_test.py",
      "rc": 0,
      "note": "arch_port_multi_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "sync_rule_extras_test.py",
      "rc": 0,
      "note": "sync_rule_extras_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "health_cross_device_test.py",
      "rc": 0,
      "note": "health_cross_device_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "quickstart_plan_test.py",
      "rc": 0,
      "note": "quickstart_plan_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "dual_health_test.py",
      "rc": 0,
      "note": "dual_health_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "startup_bench_test.py",
      "rc": 0,
      "note": "startup_bench_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "static_scan_guard_test.py",
      "rc": 0,
      "note": "static_scan_guard_test.py 耗时 125.2s（退出码 0）"
    },
    {
      "suite": "code_budget_test.py",
      "rc": 0,
      "note": "code_budget_test.py 耗时 11.4s（退出码 0）"
    },
    {
      "suite": "quality_gate_test.py",
      "rc": 0,
      "note": "quality_gate_test.py 耗时 0.1s（退出码 0），含 skip 标记"
    },
    {
      "suite": "arch_menu_test.py",
      "rc": 0,
      "note": "arch_menu_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "cost_digest_test.py",
      "rc": 0,
      "note": "cost_digest_test.py 耗时 4.7s（退出码 0）"
    },
    {
      "suite": "arch_cli_test.py",
      "rc": 0,
      "note": "arch_cli_test.py 耗时 10.6s（退出码 0）"
    },
    {
      "suite": "subagent_parity_test.py",
      "rc": 0,
      "note": "subagent_parity_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "subagent_lease_test.py",
      "rc": 0,
      "note": "subagent_lease_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "router_test.py",
      "rc": 0,
      "note": "router_test.py 耗时 0.8s（退出码 0）"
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
      "note": "self_git_pull_result_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "auto_approve_security_test.py",
      "rc": 0,
      "note": "auto_approve_security_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "color_block_test.py",
      "rc": 0,
      "note": "color_block_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "shell_dialect_test.py",
      "rc": 0,
      "note": "shell_dialect_test.py 耗时 1.7s（退出码 0）"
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
      "note": "think_box_test.py 耗时 0.2s（退出码 0）"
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
      "note": "events_db_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "events_filter_test.py",
      "rc": 0,
      "note": "events_filter_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "events_semantic_test.py",
      "rc": 0,
      "note": "events_semantic_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "events_proactive_test.py",
      "rc": 0,
      "note": "events_proactive_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "proactive_channel_test.py",
      "rc": 0,
      "note": "proactive_channel_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "proactive_outbox_api_test.py",
      "rc": 0,
      "note": "proactive_outbox_api_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "proactive_webhook_test.py",
      "rc": 0,
      "note": "proactive_webhook_test.py 耗时 4.1s（退出码 0）"
    },
    {
      "suite": "proactive_stats_test.py",
      "rc": 0,
      "note": "proactive_stats_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "proactive_decisions_test.py",
      "rc": 0,
      "note": "proactive_decisions_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "sqlite_conn_test.py",
      "rc": 0,
      "note": "sqlite_conn_test.py 耗时 0.3s（退出码 0）"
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
      "note": "trace_spans_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "trace_stats_detail_test.py",
      "rc": 0,
      "note": "trace_stats_detail_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "session_count_cache_test.py",
      "rc": 0,
      "note": "session_count_cache_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "session_search_test.py",
      "rc": 0,
      "note": "session_search_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "rag_conn_test.py",
      "rc": 0,
      "note": "rag_conn_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "upload_surface_test.py",
      "rc": 0,
      "note": "upload_surface_test.py 耗时 1.9s（退出码 0）"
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
      "note": "event_bus_backpressure_test.py 耗时 10.1s（退出码 0）"
    },
    {
      "suite": "token_meta_test.py",
      "rc": 0,
      "note": "token_meta_test.py 耗时 5.0s（退出码 0）"
    },
    {
      "suite": "test_tui_monitor.py",
      "rc": 0,
      "note": "test_tui_monitor.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "test_task_graph.py",
      "rc": 0,
      "note": "test_task_graph.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "test_event_bus.py",
      "rc": 0,
      "note": "test_event_bus.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "test_core_contract.py",
      "rc": 0,
      "note": "test_core_contract.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "test_superagent_runtime.py",
      "rc": 0,
      "note": "test_superagent_runtime.py 耗时 10.7s（退出码 0）"
    },
    {
      "suite": "superagent_tui_test.py",
      "rc": 0,
      "note": "superagent_tui_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "superagent_quit_stop_test.py",
      "rc": 0,
      "note": "superagent_quit_stop_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "test_session_manager.py",
      "rc": 0,
      "note": "test_session_manager.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "concurrency_soak_test.py",
      "rc": 0,
      "note": "concurrency_soak_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "test_superagent_http.py",
      "rc": 0,
      "note": "test_superagent_http.py 耗时 2.1s（退出码 0）"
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
      "note": "tool_result_honesty_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tools_mobile_honesty_test.py",
      "rc": 0,
      "note": "tools_mobile_honesty_test.py 耗时 4.7s（退出码 0）"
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
      "note": "config_tools_redaction_test.py 耗时 10.8s（退出码 0）"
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
      "note": "monitor_no_source_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "orphan_modules_test.py",
      "rc": 0,
      "note": "orphan_modules_test.py 耗时 6.1s（退出码 0）"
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
      "note": "subagent_kernel_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "subagent_registry_test.py",
      "rc": 0,
      "note": "subagent_registry_test.py 耗时 3.2s（退出码 0）"
    },
    {
      "suite": "redaction_test.py",
      "rc": 0,
      "note": "redaction_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "storage_consistency_test.py",
      "rc": 0,
      "note": "storage_consistency_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "memory_schema_test.py",
      "rc": 0,
      "note": "memory_schema_test.py 耗时 3.5s（退出码 0）"
    },
    {
      "suite": "team_board_test.py",
      "rc": 0,
      "note": "team_board_test.py 耗时 2.1s（退出码 0）"
    },
    {
      "suite": "layering_test.py",
      "rc": 0,
      "note": "layering_test.py 耗时 6.6s（退出码 0）"
    },
    {
      "suite": "files_boundary_test.py",
      "rc": 0,
      "note": "files_boundary_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "last_workspace_test.py",
      "rc": 0,
      "note": "last_workspace_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "sidebar_toggle_test.py",
      "rc": 0,
      "note": "sidebar_toggle_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "esc_settings_interrupt_test.py",
      "rc": 0,
      "note": "esc_settings_interrupt_test.py 耗时 0.8s（退出码 0）"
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
      "note": "tui_paste_merge_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_ctx_live_test.py",
      "rc": 0,
      "note": "tui_ctx_live_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_ask_draft_test.py",
      "rc": 0,
      "note": "tui_ask_draft_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "cli_subcommands_test.py",
      "rc": 0,
      "note": "cli_subcommands_test.py 耗时 14.0s（退出码 0）"
    },
    {
      "suite": "cli_help_snapshot_test.py",
      "rc": 0,
      "note": "cli_help_snapshot_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "data_backup_test.py",
      "rc": 0,
      "note": "data_backup_test.py 耗时 6.0s（退出码 0）"
    },
    {
      "suite": "autonomy_limits_test.py",
      "rc": 0,
      "note": "autonomy_limits_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "session_handoff_e2e_test.py",
      "rc": 0,
      "note": "session_handoff_e2e_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "inflight_tool_checkpoint_test.py",
      "rc": 0,
      "note": "inflight_tool_checkpoint_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "handoff_security_test.py",
      "rc": 0,
      "note": "handoff_security_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "lesson_lifecycle_test.py",
      "rc": 0,
      "note": "lesson_lifecycle_test.py 耗时 1.8s（退出码 0）"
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
      "note": "budget_forecast_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "check_launchers_test.py",
      "rc": 1,
      "note": "check_launchers_test.py 耗时 1.4s（退出码 1）"
    },
    {
      "suite": "context_budget_trim_test.py",
      "rc": 0,
      "note": "context_budget_trim_test.py 耗时 113.7s（退出码 0）"
    },
    {
      "suite": "eval_capability_split_test.py",
      "rc": 0,
      "note": "eval_capability_split_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "graphics_frame_test.py",
      "rc": 0,
      "note": "graphics_frame_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "handoff_context_test.py",
      "rc": 0,
      "note": "handoff_context_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "lessons_test.py",
      "rc": 0,
      "note": "lessons_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "peer_router_test.py",
      "rc": 0,
      "note": "peer_router_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "resume_e2e_test.py",
      "rc": 0,
      "note": "resume_e2e_test.py 耗时 5.9s（退出码 0）"
    },
    {
      "suite": "session_lease_test.py",
      "rc": 0,
      "note": "session_lease_test.py 耗时 4.8s（退出码 0）"
    },
    {
      "suite": "task_graph_isolation_test.py",
      "rc": 0,
      "note": "task_graph_isolation_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tool_scheduler_test.py",
      "rc": 1,
      "note": "tool_scheduler_test.py 耗时 2.1s（退出码 1）"
    },
    {
      "suite": "trace_test.py",
      "rc": 0,
      "note": "trace_test.py 耗时 5.6s（退出码 0）"
    },
    {
      "suite": "triggers_test.py",
      "rc": 0,
      "note": "triggers_test.py 耗时 1.1s（退出码 0）"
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
      "note": "agent_router_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "approval_memory_test.py",
      "rc": 0,
      "note": "approval_memory_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "approval_test.py",
      "rc": 0,
      "note": "approval_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "approval_ticket_test.py",
      "rc": 0,
      "note": "approval_ticket_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "arg_parser_test.py",
      "rc": 0,
      "note": "arg_parser_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "audit_export_test.py",
      "rc": 0,
      "note": "audit_export_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "audit_trace_test.py",
      "rc": 0,
      "note": "audit_trace_test.py 耗时 0.3s（退出码 0）"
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
      "note": "capability_matrix_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "capability_negotiation_test.py",
      "rc": 0,
      "note": "capability_negotiation_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "checkpoint_store_test.py",
      "rc": 0,
      "note": "checkpoint_store_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "checkpoint_test.py",
      "rc": 0,
      "note": "checkpoint_test.py 耗时 0.6s（退出码 0）"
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
      "note": "config_layers_test.py 耗时 0.5s（退出码 0）"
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
      "note": "dag_analysis_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "degraded_mode_test.py",
      "rc": 0,
      "note": "degraded_mode_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "dep_order_test.py",
      "rc": 0,
      "note": "dep_order_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "error_hints_test.py",
      "rc": 0,
      "note": "error_hints_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "event_journal_test.py",
      "rc": 0,
      "note": "event_journal_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "event_replay_test.py",
      "rc": 0,
      "note": "event_replay_test.py 耗时 0.5s（退出码 0）"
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
      "note": "handoff_protocol_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "heartbeat_test.py",
      "rc": 0,
      "note": "heartbeat_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "idempotency_ledger_test.py",
      "rc": 0,
      "note": "idempotency_ledger_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "layout_width_test.py",
      "rc": 0,
      "note": "layout_width_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "lesson_index_test.py",
      "rc": 0,
      "note": "lesson_index_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "lesson_store_test.py",
      "rc": 0,
      "note": "lesson_store_test.py 耗时 0.3s（退出码 0）"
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
      "note": "offline_queue_test.py 耗时 0.7s（退出码 0）"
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
      "note": "plan_review_test.py 耗时 0.5s（退出码 0）"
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
      "note": "session_index_test.py 耗时 5.0s（退出码 0）"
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
      "note": "step_ledger_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "test_cost_model.py",
      "rc": 0,
      "note": "test_cost_model.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "text_table_test.py",
      "rc": 0,
      "note": "text_table_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "time_budget_slicer_test.py",
      "rc": 0,
      "note": "time_budget_slicer_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tool_registry_v2_test.py",
      "rc": 0,
      "note": "tool_registry_v2_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tool_result_cache_test.py",
      "rc": 0,
      "note": "tool_result_cache_test.py 耗时 0.4s（退出码 0）"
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
      "note": "tui_supervisor_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_tool_badge_test.py",
      "rc": 0,
      "note": "tui_tool_badge_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "backoff_schedule_test.py",
      "rc": 0,
      "note": "backoff_schedule_test.py 耗时 0.2s（退出码 0）"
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
      "note": "progress_bar_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "task_queue_test.py",
      "rc": 0,
      "note": "task_queue_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "session_manager_test.py",
      "rc": 0,
      "note": "session_manager_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "task_graph_test.py",
      "rc": 0,
      "note": "task_graph_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "panels_progress_bar_test.py",
      "rc": 0,
      "note": "panels_progress_bar_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "command_completion_parity_test.py",
      "rc": 0,
      "note": "command_completion_parity_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "egress_policy_test.py",
      "rc": 0,
      "note": "egress_policy_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "goal_config_binding_test.py",
      "rc": 0,
      "note": "goal_config_binding_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "handoff_transport_test.py",
      "rc": 0,
      "note": "handoff_transport_test.py 耗时 2.7s（退出码 0）"
    },
    {
      "suite": "i18n_glossary_test.py",
      "rc": 0,
      "note": "i18n_glossary_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "i18n_parity_test.py",
      "rc": 0,
      "note": "i18n_parity_test.py 耗时 0.3s（退出码 0）"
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
      "note": "self_eval_gate_scorer_test.py 耗时 0.5s（退出码 0）"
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
      "note": "tui_codeblock_copy_test.py 耗时 0.7s（退出码 0）"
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
      "note": "tui_drag_release_lost_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_focus_test.py",
      "rc": 0,
      "note": "tui_focus_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_mouse_release_test.py",
      "rc": 0,
      "note": "tui_mouse_release_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_perf_bench_test.py",
      "rc": 0,
      "note": "tui_perf_bench_test.py 耗时 8.6s（退出码 0）"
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
      "note": "tui_widgets_test.py 耗时 0.2s（退出码 0）"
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
      "note": "width_single_source_test.py 耗时 7.4s（退出码 0）"
    }
  ],
  "offline": false,
  "timeout": 120.0
}
############ 有测试失败 ############

```