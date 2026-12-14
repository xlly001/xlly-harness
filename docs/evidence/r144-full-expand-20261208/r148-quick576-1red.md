# R148 后 QUICK 576：575 过 / 1 红

> 原日志：`r148-quick576-1red.log`；SHA256：`63043A776C069EA3B295ADAD20EFD291859E4348AC3D6E6C39ADC25E39624D9E`。
> 不设置 XLLY_DATA，使用便携根配置；未加 --strict/--offline，未含 --full。
> 唯一红：tool_scheduler_test（append_file 已登记 caution，旧断言要求未登记 critical）。
> check_launchers / provider / goal / tui_app / tui_tool_flood 均 EXIT=0。

```text
[*] 解释器：C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe
[*] 测试根：C:\xlly\xlly-portable\xlly-harness
[*] 临时根：C:\xlly\xlly-portable\runtime\tmp（已强制注入 TMPDIR/TEMP/TMP）
[*] 共 576 个套件（快组）（单套件超时 120 s）
[*] adb = C:\xlly\xlly-portable\runtime\platform-tools\adb.exe（自动发现，已注入子进程 ADB/PATH）

############ smoke_test.py ############
[门禁·观察] smoke_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-smoke-token-l9cavu74  ino=3377699721477189
smoke_test.py 耗时 1.0s（退出码 0）

############ manifest_test.py ############
manifest_test.py 耗时 2.5s（退出码 0）

############ ai_docs_test.py ############
ai_docs_test.py 耗时 13.3s（退出码 0）

############ session_autoname_test.py ############
session_autoname_test.py 耗时 0.3s（退出码 0）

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
    [+] [dir] root-tmp:xlly-taskresult-hmzwmbnz  ino=5066549581741126
agents_lang_task_result_test.py 耗时 0.4s（退出码 0）

############ secret_perm_test.py ############
secret_perm_test.py 耗时 0.3s（退出码 0）

############ cli_command_registry_test.py ############
cli_command_registry_test.py 耗时 0.6s（退出码 0）

############ block_audit.py ############
block_audit.py 耗时 0.3s（退出码 0）

############ behavior_test.py ############
behavior_test.py 耗时 15.9s（退出码 0）

############ args_validation_test.py ############
args_validation_test.py 耗时 0.6s（退出码 0）

############ turn_admission_test.py ############
turn_admission_test.py 耗时 2.1s（退出码 0）

############ tool_cache_test.py ############
tool_cache_test.py 耗时 0.6s（退出码 0）

############ proactive_test.py ############
proactive_test.py 耗时 1.0s（退出码 0）

############ context_importance_test.py ############
context_importance_test.py 耗时 0.1s（退出码 0）

############ context_budget_test.py ############
context_budget_test.py 耗时 0.7s（退出码 0）

############ ctxcache_test.py ############
ctxcache_test.py 耗时 1.2s（退出码 0）

############ context_layers_test.py ############
context_layers_test.py 耗时 0.9s（退出码 0）

############ resume_journal_test.py ############
resume_journal_test.py 耗时 0.6s（退出码 0）

############ resume_prompt_test.py ############
resume_prompt_test.py 耗时 0.3s（退出码 0）

############ step_journal_test.py ############
step_journal_test.py 耗时 0.4s（退出码 0）

############ resume_inject_test.py ############
resume_inject_test.py 耗时 0.5s（退出码 0）

############ watchdog_test.py ############
[门禁·观察] watchdog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-wd-kmuji8__  ino=17169973580299344
watchdog_test.py 耗时 0.8s（退出码 0）

############ scheduler_async_test.py ############
scheduler_async_test.py 耗时 2.8s（退出码 0）

############ restart_chain_test.py ############
restart_chain_test.py 耗时 0.5s（退出码 0）

############ api_robustness_test.py ############
api_robustness_test.py 耗时 0.2s（退出码 0）

############ server_security_test.py ############
[门禁·观察] server_security_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_sec_test_zv63ddn9  ino=57420895249923153
    [+] [dir] root-tmp:xlly_static_mime_i96aufzb  ino=1688849861213272
server_security_test.py 耗时 4.6s（退出码 0）

############ rate_limit_localhost_test.py ############
[门禁·观察] rate_limit_localhost_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rl_enforce_ctl0d3oa  ino=844424931081366
    [+] [dir] root-tmp:xlly_rl_exempt_gpl2nwvz  ino=1407374884502650
rate_limit_localhost_test.py 耗时 4.6s（退出码 0）

############ rate_limit_lan_test.py ############
rate_limit_lan_test.py 耗时 0.4s（退出码 0）

############ web_config_set_test.py ############
web_config_set_test.py 耗时 0.1s（退出码 0）

############ git_diff_route_test.py ############
[门禁·观察] git_diff_route_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-gitdiff-3unmu1ky  ino=844424931081395
git_diff_route_test.py 耗时 1.6s（退出码 0）

############ server_i18n_guard_test.py ############
server_i18n_guard_test.py 耗时 0.4s（退出码 0）

############ session_truth_test.py ############
[门禁·观察] session_truth_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesstruth-_624csix  ino=1125899907792054
session_truth_test.py 耗时 1.3s（退出码 0）

############ ask_user_test.py ############
ask_user_test.py 耗时 7.3s（退出码 0）

############ ask_user_flow_test.py ############
ask_user_flow_test.py 耗时 0.3s（退出码 0）

############ live_tty_test.py ############
live_tty_test.py 耗时 0.0s（退出码 0）

############ live_progress_test.py ############
live_progress_test.py 耗时 6.2s（退出码 0）

############ p1_split_semantics_test.py ############
p1_split_semantics_test.py 耗时 0.6s（退出码 0）

############ code_hl_render_test.py ############
code_hl_render_test.py 耗时 0.6s（退出码 0）

############ cli_ui_spec_test.py ############
cli_ui_spec_test.py 耗时 0.1s（退出码 0）

############ cli_code_block_test.py ############
cli_code_block_test.py 耗时 0.2s（退出码 0）

############ cli_body_render_test.py ############
cli_body_render_test.py 耗时 0.6s（退出码 0）

############ cli_tool_render_test.py ############
cli_tool_render_test.py 耗时 0.2s（退出码 0）

############ cli_blocks_render_test.py ############
cli_blocks_render_test.py 耗时 0.3s（退出码 0）

############ cli_run_test.py ############
cli_run_test.py 耗时 0.4s（退出码 0）

############ eval_harness_test.py ############
eval_harness_test.py 耗时 0.6s（退出码 0）

############ eval_proactive_gate_test.py ############
eval_proactive_gate_test.py 耗时 1.3s（退出码 0）

############ eval_memory_recall_test.py ############
[门禁·观察] eval_memory_recall_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-emem-t2ep3690  ino=72057594038858509
eval_memory_recall_test.py 耗时 2.6s（退出码 0）

############ eval_baseline_test.py ############
eval_baseline_test.py 耗时 2.5s（退出码 0）

############ eval_last_api_test.py ############
eval_last_api_test.py 耗时 0.8s（退出码 0）

############ eval_run_api_test.py ############
eval_run_api_test.py 耗时 2.3s（退出码 0）

############ eval_gate_test.py ############
[门禁·观察] eval_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-egate-ttzxkfw5  ino=24206847998065892
eval_gate_test.py 耗时 0.8s（退出码 0）

############ self_eval_gate_test.py ############
self_eval_gate_test.py 耗时 0.3s（退出码 0）

############ eval_compact_quality_test.py ############
eval_compact_quality_test.py 耗时 1.0s（退出码 0）

############ memory_noise_filter_test.py ############
memory_noise_filter_test.py 耗时 0.1s（退出码 0）

############ memory_layer_hint_test.py ############
[门禁·观察] memory_layer_hint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lhint-ln05or67  ino=9288674232401128
memory_layer_hint_test.py 耗时 1.0s（退出码 0）

############ memory_audit_test.py ############
[门禁·观察] memory_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memau-1c31z38c  ino=8444249302269165
memory_audit_test.py 耗时 1.0s（退出码 0）

############ memory_remediate_test.py ############
[门禁·观察] memory_remediate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mrem-29d89a56  ino=3096224744766711
memory_remediate_test.py 耗时 1.3s（退出码 0）

############ memory_graph_api_test.py ############
memory_graph_api_test.py 耗时 1.2s（退出码 0）

############ cli_slash_sessions_test.py ############
cli_slash_sessions_test.py 耗时 0.2s（退出码 0）

############ launcher_cli_test.py ############
launcher_cli_test.py 耗时 4.4s（退出码 0）

############ launcher_menu_standard_test.py ############
launcher_menu_standard_test.py 耗时 0.0s（退出码 0）

############ model_switch_test.py ############
[门禁·观察] model_switch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mswitch-6qaenaj8  ino=1970324837924097
model_switch_test.py 耗时 8.6s（退出码 0）

############ cli_help_surface_test.py ############
cli_help_surface_test.py 耗时 0.2s（退出码 0）

############ tui_render_test.py ############
tui_render_test.py 耗时 1.3s（退出码 0）

############ tui_app_test.py ############
[门禁·观察] tui_app_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-exp-mc_a3d12  ino=844424931081495
    [+] [dir] root-tmp:xlly-fav-iblnuks4  ino=844424931081500
    [+] [dir] root-tmp:xlly-hist-2wf7f2em  ino=844424931081501
    [+] [dir] root-tmp:xlly-img-fjmfn3g8  ino=562949954370848
    [+] [dir] root-tmp:xlly-init-3d_xxl3i  ino=562949954370842
tui_app_test.py 耗时 23.8s（退出码 0）

############ tui_tool_flood_test.py ############
tui_tool_flood_test.py 耗时 0.9s（退出码 0）

############ tui_semantic_color_icon_test.py ############
tui_semantic_color_icon_test.py 耗时 0.7s（退出码 0）

############ tui_table_render_test.py ############
tui_table_render_test.py 耗时 0.5s（退出码 0）

############ tui_data_table_render_test.py ############
tui_data_table_render_test.py 耗时 0.7s（退出码 0）

############ tui_display_bugfix_test.py ############
tui_display_bugfix_test.py 耗时 1.0s（退出码 0）

############ tui_hit_click_bugfix_test.py ############
[门禁·观察] tui_hit_click_bugfix_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_click_34usgb_g  ino=2251799814634786
tui_hit_click_bugfix_test.py 耗时 2.5s（退出码 0）

############ tui_session_scope_bugfix_test.py ############
tui_session_scope_bugfix_test.py 耗时 0.7s（退出码 0）

############ tui_state_bugfix_test.py ############
tui_state_bugfix_test.py 耗时 0.6s（退出码 0）

############ render_graphics_test.py ############
render_graphics_test.py 耗时 0.4s（退出码 0）

############ tui_code_block_copy_test.py ############
tui_code_block_copy_test.py 耗时 0.8s（退出码 0）

############ tui_drag_abort_test.py ############
tui_drag_abort_test.py 耗时 0.8s（退出码 0）

############ tui_copy_clean_source_test.py ############
tui_copy_clean_source_test.py 耗时 0.6s（退出码 0）

############ tui_copy_osc52_test.py ############
tui_copy_osc52_test.py 耗时 0.5s（退出码 0）

############ tui_session_isolation_test.py ############
tui_session_isolation_test.py 耗时 1.4s（退出码 0）

############ tui_native2_exit_interrupt_test.py ############
[门禁·观察] tui_native2_exit_interrupt_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tui2-exit-i1abqp5j  ino=2533274791345447
tui_native2_exit_interrupt_test.py 耗时 0.2s（退出码 0）

############ tui_mono_focus_test.py ############
tui_mono_focus_test.py 耗时 0.2s（退出码 0）

############ tui_focus_fg_test.py ############
tui_focus_fg_test.py 耗时 0.4s（退出码 0）

############ persona_entry_test.py ############
persona_entry_test.py 耗时 0.2s（退出码 0）

############ read_file_offset_test.py ############
read_file_offset_test.py 耗时 0.6s（退出码 0）

############ tui_settings_binding_test.py ############
tui_settings_binding_test.py 耗时 1.8s（退出码 0）

############ tui_settings_audit_test.py ############
tui_settings_audit_test.py 耗时 1.0s（退出码 0）

############ tui_perf_panel_test.py ############
[门禁·观察] tui_perf_panel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tuiperf-a574vryp  ino=5066549581741355
tui_perf_panel_test.py 耗时 0.3s（退出码 0）

############ tui_input_hygiene_test.py ############
tui_input_hygiene_test.py 耗时 0.3s（退出码 0）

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
platform_concentration_test.py 耗时 8.2s（退出码 0）

############ platform_capabilities_test.py ############
platform_capabilities_test.py 耗时 0.2s（退出码 0）

############ tui_terminal_matrix_test.py ############
tui_terminal_matrix_test.py 耗时 0.2s（退出码 0）

############ tui_dialog_contract_test.py ############
tui_dialog_contract_test.py 耗时 1.7s（退出码 0）

############ tui_esc_button_test.py ############
tui_esc_button_test.py 耗时 4.9s（退出码 0）

############ tui_goal_progress_test.py ############
tui_goal_progress_test.py 耗时 0.7s（退出码 0）

############ tui_client_contract_test.py ############
tui_client_contract_test.py 耗时 1.8s（退出码 0）

############ tui_module_split_test.py ############
tui_module_split_test.py 耗时 0.5s（退出码 0）

############ tui_footer_anchor_test.py ############
tui_footer_anchor_test.py 耗时 1.0s（退出码 0）

############ tui_escape_injection_test.py ############
tui_escape_injection_test.py 耗时 1.3s（退出码 0）

############ optional_deps_test.py ############
optional_deps_test.py 耗时 4.0s（退出码 0）

############ locked_aead_test.py ############
[门禁·观察] locked_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaead-d3dn_btf  ino=2533274791345458
locked_aead_test.py 耗时 2.5s（退出码 0）

############ tui_prompt_input_test.py ############
[门禁·观察] tui_prompt_input_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_prompt_input_s5fbwao1  ino=844424931081531
    [+] [dir] root-tmp:xlly_prompt_input_wlqxkfcf  ino=844424931081527
    [+] [dir] root-tmp:xlly_prompt_input_xwi0vqhm  ino=1688849861213491
tui_prompt_input_test.py 耗时 0.5s（退出码 0）

############ client_transport_test.py ############
client_transport_test.py 耗时 3.8s（退出码 0）

############ render_markdown_test.py ############
render_markdown_test.py 耗时 0.3s（退出码 0）

############ config_toml_parse_test.py ############
config_toml_parse_test.py 耗时 0.4s（退出码 0）

############ server_asgi_test.py ############
server_asgi_test.py 耗时 0.7s（退出码 0），含 skip 标记

############ client_stream_live_test.py ############
client_stream_live_test.py 耗时 1.9s（退出码 0）

############ cli_stream_preview_test.py ############
cli_stream_preview_test.py 耗时 0.5s（退出码 0）

############ longterm_memory_test.py ############
[门禁·观察] longterm_memory_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ltmem-fvokk1a9  ino=1688849861213500
longterm_memory_test.py 耗时 3.1s（退出码 0）

############ memory_recall_rank_test.py ############
[门禁·观察] memory_recall_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memrank-42_e7axr  ino=1407374884502850
memory_recall_rank_test.py 耗时 0.8s（退出码 0）

############ query_expand_test.py ############
[门禁·观察] query_expand_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-qexp-oosa73qo  ino=1407374884502855
query_expand_test.py 耗时 0.8s（退出码 0）

############ memory_graph_test.py ############
memory_graph_test.py 耗时 0.4s（退出码 0）

############ tui_progress_test.py ############
[门禁·观察] tui_progress_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progress-p6sxns_9  ino=3659174698188111
tui_progress_test.py 耗时 0.7s（退出码 0）

############ tui_hit_geometry_test.py ############
[门禁·观察] tui_hit_geometry_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_geo_qrcnbthv  ino=844424931081559
tui_hit_geometry_test.py 耗时 1.3s（退出码 0）

############ tui_click_dispatch_test.py ############
tui_click_dispatch_test.py 耗时 1.0s（退出码 0）

############ tui_turn_visibility_test.py ############
[门禁·观察] tui_turn_visibility_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_turn_status_fz39ab7w  ino=844424931081563
tui_turn_visibility_test.py 耗时 0.9s（退出码 0）

############ tui_glyph_encoding_test.py ############
[门禁·观察] tui_glyph_encoding_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_glyph_enc_q_6xtldx  ino=844424931081568
tui_glyph_encoding_test.py 耗时 0.7s（退出码 0）

############ model_add_page_test.py ############
[门禁·观察] model_add_page_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-addmodel-1size4fp  ino=844424931081572
    [+] [dir] root-tmp:xlly-mkey-n3717cco  ino=562949954370920
model_add_page_test.py 耗时 1.1s（退出码 0）

############ model_cfg_string_shape_test.py ############
[门禁·观察] model_cfg_string_shape_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgshape-9nu7lfjz  ino=1407374884502890
    [+] [dir] root-tmp:xlly-mkey-wvbarwh5  ino=562949954370926
model_cfg_string_shape_test.py 耗时 1.0s（退出码 0）

############ config_write_guard_test.py ############
[门禁·观察] config_write_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-nmmwziel  ino=562949954370932
    [+] [dir] root-tmp:xlly-writeguard-0lq6u_0n  ino=1407374884502896
config_write_guard_test.py 耗时 1.4s（退出码 0）

############ web_providers_test.py ############
[门禁·观察] web_providers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-webprov-65reffg3  ino=844424931081593
web_providers_test.py 耗时 2.4s（退出码 0）

############ tui_setting_pages_test.py ############
tui_setting_pages_test.py 耗时 1.3s（退出码 0）

############ settings_wired_toggles_test.py ############
settings_wired_toggles_test.py 耗时 0.7s（退出码 0）

############ settings_not_hollow_test.py ############
settings_not_hollow_test.py 耗时 0.3s（退出码 0）

############ cloud_tty_regression_test.py ############
cloud_tty_regression_test.py 耗时 0.6s（退出码 0）

############ model_state_test.py ############
model_state_test.py 耗时 0.2s（退出码 0）

############ model_key_store_test.py ############
[门禁·观察] model_key_store_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-q1qaltkb  ino=844424931081599
model_key_store_test.py 耗时 2.5s（退出码 0）

############ tui_depth_test.py ############
tui_depth_test.py 耗时 0.3s（退出码 0）

############ tui_mode_display_test.py ############
tui_mode_display_test.py 耗时 0.7s（退出码 0）

############ tui_auto_session_test.py ############
tui_auto_session_test.py 耗时 0.8s（退出码 0）

############ tui_block_width_test.py ############
tui_block_width_test.py 耗时 0.3s（退出码 0）

############ tui_ui_fixes_test.py ############
tui_ui_fixes_test.py 耗时 1.2s（退出码 0）

############ tui_display_audit.py ############
tui_display_audit.py 耗时 3.7s（退出码 0）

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
    [+] [dir] root-tmp:xllycors-5yp7zk0y  ino=1688849861208723
cors_allow_test.py 耗时 0.4s（退出码 0）

############ shell_auto_test.py ############
shell_auto_test.py 耗时 6.5s（退出码 0）

############ wrap_guard_test.py ############
wrap_guard_test.py 耗时 0.1s（退出码 0）

############ reasoning_guard_test.py ############
reasoning_guard_test.py 耗时 0.2s（退出码 0）

############ project_rules_test.py ############
project_rules_test.py 耗时 0.4s（退出码 0）

############ event_coverage_test.py ############
event_coverage_test.py 耗时 0.2s（退出码 0）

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
turn_snapshot_test.py 耗时 4.0s（退出码 0）

############ preset_audit_test.py ############
[门禁·观察] preset_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bom__ajj60p2  ino=3940649674898828
preset_audit_test.py 耗时 1.0s（退出码 0）

############ no_new_deps_test.py ############
no_new_deps_test.py 耗时 3.9s（退出码 0）

############ double_confirm_test.py ############
double_confirm_test.py 耗时 0.1s（退出码 0）

############ compact_noise_test.py ############
compact_noise_test.py 耗时 0.7s（退出码 0）

############ compact_guard_test.py ############
[门禁·观察] compact_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cguard-1y9brzdc  ino=1688849861213584
compact_guard_test.py 耗时 0.2s（退出码 0）

############ compaction_stats_test.py ############
[门禁·观察] compaction_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cstat-y7592vib  ino=1688849861213591
compaction_stats_test.py 耗时 0.5s（退出码 0）

############ task_checkpoint_test.py ############
task_checkpoint_test.py 耗时 0.7s（退出码 0）

############ ckg_offline_test.py ############
ckg_offline_test.py 耗时 0.9s（退出码 0）

############ offline_guard_test.py ############
offline_guard_test.py 耗时 0.5s（退出码 0）

############ plugin_state_test.py ############
plugin_state_test.py 耗时 0.4s（退出码 0）

############ batch_task_test.py ############
batch_task_test.py 耗时 0.8s（退出码 0）

############ file_diff_guard_test.py ############
file_diff_guard_test.py 耗时 0.9s（退出码 0）

############ jobs_persistence_test.py ############
jobs_persistence_test.py 耗时 8.4s（退出码 0）

############ platform_kill_tree_test.py ############
platform_kill_tree_test.py 耗时 0.8s（退出码 0）

############ log_redact_test.py ############
log_redact_test.py 耗时 0.2s（退出码 0）

############ shell_quote_test.py ############
shell_quote_test.py 耗时 0.5s（退出码 0）

############ ckg_inject_test.py ############
ckg_inject_test.py 耗时 0.2s（退出码 0）

############ mode_runtime_test.py ############
[门禁·观察] mode_runtime_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mode_runtime_nsszrxt_  ino=6473924465294750
mode_runtime_test.py 耗时 4.8s（退出码 0）

############ autopilot_test.py ############
[门禁·观察] autopilot_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autopilot_test_inmabxv8  ino=7318349395426734
autopilot_test.py 耗时 2.3s（退出码 0）

############ expert_team_test.py ############
[门禁·观察] expert_team_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_team_test_lobr213l  ino=1688849861213651
expert_team_test.py 耗时 1.2s（退出码 0）

############ modes_test.py ############
modes_test.py 耗时 0.2s（退出码 0）

############ modes_e2e_test.py ############
modes_e2e_test.py 耗时 0.2s（退出码 0）

############ test_plan_mode.py ############
test_plan_mode.py 耗时 0.3s（退出码 0）

############ test_mode_orchestrator.py ############
test_mode_orchestrator.py 耗时 0.2s（退出码 0）

############ learning_loop_test.py ############
[门禁·观察] learning_loop_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_learning_test_9ld37i73  ino=3377699721477599
learning_loop_test.py 耗时 0.7s（退出码 0）

############ learning_feedback_test.py ############
[门禁·观察] learning_feedback_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_learn2_test_0kh9kb7h  ino=1125899907792376
learning_feedback_test.py 耗时 3.1s（退出码 0）

############ p0_regression_test.py ############
[门禁·观察] p0_regression_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_p0_test_57b558xy  ino=2814749768056321
p0_regression_test.py 耗时 2.6s（退出码 0）

############ metering_test.py ############
[门禁·观察] metering_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_meter_test_pktef2ga  ino=1688849861213725
metering_test.py 耗时 1.9s（退出码 0）

############ mode_api_test.py ############
[门禁·观察] mode_api_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modeapi_test_4hvz2kxi  ino=1688849861213744
mode_api_test.py 耗时 0.8s（退出码 0）

############ engine_lock_test.py ############
[门禁·观察] engine_lock_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lock_test_qw6lp7el  ino=1125899907792456
engine_lock_test.py 耗时 0.8s（退出码 0）

############ root_report_test.py ############
[门禁·观察] root_report_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_fake_home_n204guce  ino=562949954371165
    [+] [dir] root-tmp:xlly_root_test_04f36k0i  ino=1125899907792473
root_report_test.py 耗时 0.1s（退出码 0）

############ goal_state_test.py ############
[门禁·观察] goal_state_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_gstate_test_yrvho4vx  ino=844424931081826
goal_state_test.py 耗时 0.3s（退出码 0）

############ upgrade_v0281_test.py ############
upgrade_v0281_test.py 耗时 1.6s（退出码 0）

############ learning_sink_test.py ############
learning_sink_test.py 耗时 0.4s（退出码 0）

############ failure_loop_e2e_test.py ############
[门禁·观察] failure_loop_e2e_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_e2e_learn_jyodoqgx  ino=1125899907792493
failure_loop_e2e_test.py 耗时 2.1s（退出码 0）

############ atomic_write_test.py ############
[门禁·观察] atomic_write_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomic_ws_jzzc71_6  ino=1407374884503159
atomic_write_test.py 耗时 0.3s（退出码 0）

############ host_deps_test.py ############
host_deps_test.py 耗时 2.4s（退出码 0）

############ goal_budget_ledger_test.py ############
[门禁·观察] goal_budget_ledger_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_ledger_8_d59xbo  ino=1407374884503173
goal_budget_ledger_test.py 耗时 3.5s（退出码 0）

############ goal_provider_usage_test.py ############
[门禁·观察] goal_provider_usage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_provider_l7hc7csi  ino=2814749768056464
goal_provider_usage_test.py 耗时 2.7s（退出码 0）

############ goal_ledger_cli_test.py ############
[门禁·观察] goal_ledger_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_cli_gydqt7h1  ino=1407374884503248
goal_ledger_cli_test.py 耗时 2.8s（退出码 0）

############ goal_evidence_sandbox_test.py ############
[门禁·观察] goal_evidence_sandbox_test.py 临时根新增 12 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ev_79btd95m  ino=562949954371369
    [+] [dir] root-tmp:xlly_evroot_k5g2bjql  ino=562949954371378
    [+] [dir] root-tmp:xlly_goal_ev_test_4b2r4_8w  ino=1688849861213937
    [+] [dir] root-tmp:xlly_out_hjaci24s  ino=844424931082012
    [+] [dir] root-tmp:xlly_sb2_45fruqma  ino=562949954371361
    [+] [dir] root-tmp:xlly_sb3_1b085spp  ino=562949954371363
    [+] [dir] root-tmp:xlly_sb_tpy7rwqj  ino=562949954371353
    [+] [dir] root-tmp:xlly_sbwire_mvk46zxh  ino=1125899907792687
    [+] [dir] root-tmp:xlly_sd_ev_n5mi147o  ino=562949954371413
    [+] [dir] root-tmp:xlly_sd_strict_icm2y1r_  ino=844424931082093
    [+] [dir] root-tmp:xlly_sd_t14_fjm9adck  ino=562949954371383
    [+] [dir] root-tmp:xlly_sd_t18_n67eb8tc  ino=1688849861214096
goal_evidence_sandbox_test.py 耗时 6.7s（退出码 0）

############ goal_web_selfdrive_test.py ############
[门禁·观察] goal_web_selfdrive_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_websd_test_su5kxgyy  ino=1125899907792825
goal_web_selfdrive_test.py 耗时 2.8s（退出码 0）

############ goal_web_e2e_test.py ############
[门禁·观察] goal_web_e2e_test.py 临时根新增 1 项（其中同名重建 1）
    [~] [file] root-tmp:xlly_e2e_server.log  ino=562949954371568
goal_web_e2e_test.py 耗时 45.0s（退出码 0）

############ goal_selfdrive_faults_test.py ############
[门禁·观察] goal_selfdrive_faults_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_faults_jc117xjf  ino=2814749768051963
goal_selfdrive_faults_test.py 耗时 2.7s（退出码 0）

############ goal_contract_doc_test.py ############
goal_contract_doc_test.py 耗时 0.2s（退出码 0）

############ goal_longrun_soak_test.py ############
[门禁·观察] goal_longrun_soak_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_soak_0w8gpbyd  ino=5629499535163437
goal_longrun_soak_test.py 耗时 2.8s（退出码 0）

############ goal_runlog_verify_test.py ############
[门禁·观察] goal_runlog_verify_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rlv_o0kq0vhn  ino=2814749768056895
goal_runlog_verify_test.py 耗时 0.8s（退出码 0）

############ goal_evidence_bundle_test.py ############
[门禁·观察] goal_evidence_bundle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bundle_ta1f2f2c  ino=1688849861214310
goal_evidence_bundle_test.py 耗时 1.0s（退出码 0）

############ goal_ledger_chain_test.py ############
[门禁·观察] goal_ledger_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lchain_7vncfijs  ino=1125899907793040
goal_ledger_chain_test.py 耗时 1.0s（退出码 0）

############ goal_chain_anchor_test.py ############
[门禁·观察] goal_chain_anchor_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_anchor_167bed55  ino=2533274791346326
goal_chain_anchor_test.py 耗时 1.8s（退出码 0）

############ goal_anchor_token_test.py ############
[门禁·观察] goal_anchor_token_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atok_7fd7dzno  ino=1125899907793098
goal_anchor_token_test.py 耗时 1.1s（退出码 0）

############ goal_selfdrive_helpers_test.py ############
[门禁·观察] goal_selfdrive_helpers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_helpers_efg3122_  ino=1125899907793122
goal_selfdrive_helpers_test.py 耗时 0.3s（退出码 0）

############ goal_timeline_test.py ############
[门禁·观察] goal_timeline_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tl_js68xxl4  ino=1125899907793130
goal_timeline_test.py 耗时 0.3s（退出码 0）

############ goal_reset_test.py ############
[门禁·观察] goal_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_reset_fzva7hz4  ino=1125899907793135
goal_reset_test.py 耗时 1.0s（退出码 0）

############ goal_cli_errorpaths_test.py ############
[门禁·观察] goal_cli_errorpaths_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_errp_c19clh7h  ino=1688849861214472
goal_cli_errorpaths_test.py 耗时 0.5s（退出码 0）

############ goal_heartbeat_stop_test.py ############
goal_heartbeat_stop_test.py 耗时 0.1s（退出码 0）

############ goal_persist_cwd_test.py ############
[门禁·观察] goal_persist_cwd_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_persist_7xl4e_nj  ino=1407374884503822
goal_persist_cwd_test.py 耗时 0.3s（退出码 0）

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
    [+] [dir] root-tmp:xlly_render_9o1eqbi5  ino=1125899907793171
rich_render_guard_test.py 耗时 0.2s（退出码 0）

############ render_shape_robustness_test.py ############
[门禁·观察] render_shape_robustness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render_shape_cafam1b0  ino=844424931082520
render_shape_robustness_test.py 耗时 0.7s（退出码 0）

############ open_encoding_guard_test.py ############
open_encoding_guard_test.py 耗时 20.1s（退出码 0）

############ fd_leak_guard_test.py ############
fd_leak_guard_test.py 耗时 6.4s（退出码 0）

############ resource_leak_guard_test.py ############
[门禁·观察] resource_leak_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_resguard_o6ifbtji  ino=844424931082526
resource_leak_guard_test.py 耗时 7.0s（退出码 0）

############ subprocess_timeout_guard_test.py ############
subprocess_timeout_guard_test.py 耗时 5.0s（退出码 0）

############ server_concurrency_test.py ############
[门禁·观察] server_concurrency_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_conctest_g_l4rqpv  ino=1125899907793183
server_concurrency_test.py 耗时 1.9s（退出码 0）

############ adb_discovery_test.py ############
[门禁·观察] adb_discovery_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_adbguard_ecshqqld  ino=1407374884503840
adb_discovery_test.py 耗时 4.4s（退出码 0）

############ atomic_write_guard_test.py ############
[门禁·观察] atomic_write_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomicguard_046kx1ck  ino=1125899907793185
atomic_write_guard_test.py 耗时 6.0s（退出码 0）

############ json_read_guard_test.py ############
[门禁·观察] json_read_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_jsonrguard_30yz53y1  ino=1407374884503848
json_read_guard_test.py 耗时 7.0s（退出码 0）

############ env_parse_guard_test.py ############
[门禁·观察] env_parse_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_envguard_wm87ik10  ino=1407374884503854
env_parse_guard_test.py 耗时 7.5s（退出码 0）

############ run_quick_env_test.py ############
run_quick_env_test.py 耗时 0.3s（退出码 0）

############ import_all_modules_test.py ############
[门禁·观察] import_all_modules_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_imp_epj1fwe3  ino=2251799814635823
import_all_modules_test.py 耗时 2.5s（退出码 0），含 skip 标记

############ selfcheck_report_test.py ############
[门禁·观察] selfcheck_report_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_selfcheck_t_a5826xfk  ino=1125899907793206
selfcheck_report_test.py 耗时 0.6s（退出码 0）

############ goal_ctrl_c_stop_test.py ############
[门禁·观察] goal_ctrl_c_stop_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlc_s2l89qms  ino=1125899907793212
goal_ctrl_c_stop_test.py 耗时 1.0s（退出码 0）

############ goal_ctrlc_wiring_test.py ############
[门禁·观察] goal_ctrlc_wiring_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlcwire__3jei26j  ino=1688849861214529
goal_ctrlc_wiring_test.py 耗时 0.4s（退出码 0）

############ goal_selfcall_base_test.py ############
goal_selfcall_base_test.py 耗时 0.2s（退出码 0）

############ arch_base_test.py ############
[门禁·观察] arch_base_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_base_e14myzl1  ino=844424931082584
arch_base_test.py 耗时 0.3s（退出码 0）

############ arch_plan_execute_test.py ############
[门禁·观察] arch_plan_execute_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_pe_pzmiq6qr  ino=844424931082591
arch_plan_execute_test.py 耗时 0.2s（退出码 0）

############ arch_reflexion_test.py ############
[门禁·观察] arch_reflexion_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_refl_lqr5e7lf  ino=844424931082595
arch_reflexion_test.py 耗时 0.7s（退出码 0）

############ arch_debate_test.py ############
[门禁·观察] arch_debate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_debate_dgwa2c4d  ino=1407374884503914
arch_debate_test.py 耗时 0.2s（退出码 0）

############ arch_union_test.py ############
[门禁·观察] arch_union_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_union_bgcac0o3  ino=844424931082606
arch_union_test.py 耗时 0.2s（退出码 0）

############ arch_probe_test.py ############
[门禁·观察] arch_probe_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_probe_15mp6ao2  ino=844424931082610
arch_probe_test.py 耗时 0.2s（退出码 0）

############ arch_port_test.py ############
[门禁·观察] arch_port_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_port_gyuaiaoo  ino=844424931082614
arch_port_test.py 耗时 0.2s（退出码 0）

############ arch_frugal_test.py ############
[门禁·观察] arch_frugal_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_frugal_amz8fxaa  ino=844424931082618
arch_frugal_test.py 耗时 0.7s（退出码 0）

############ arch_cascade_test.py ############
[门禁·观察] arch_cascade_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-files-soeursze  ino=562949954371976
    [+] [dir] root-tmp:xlly_arch_cascade_v_ci0bs4  ino=844424931082628
arch_cascade_test.py 耗时 0.4s（退出码 0）

############ arch_tournament_test.py ############
[门禁·观察] arch_tournament_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:tour-9isaf2aj  ino=281474977661331
    [+] [dir] root-tmp:tour-ebd5hwzz  ino=281474977661328
    [+] [dir] root-tmp:tour-gth9i14g  ino=281474977661332
    [+] [dir] root-tmp:tour-prn6s20i  ino=562949954371982
    [+] [dir] root-tmp:tour-roxjx72k  ino=281474977661330
arch_tournament_test.py 耗时 0.3s（退出码 0）

############ arch_xlly_test.py ############
[门禁·观察] arch_xlly_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_main_w__ru6qn  ino=562949954371990
    [+] [dir] root-tmp:xlly_gate__kf8ugmb  ino=281474977661347
    [+] [dir] root-tmp:xlly_hit_zllvvir3  ino=281474977661344
    [+] [dir] root-tmp:xlly_miss_l81ykjs2  ino=281474977661346
arch_xlly_test.py 耗时 1.0s（退出码 0）

############ arch_fleet_test.py ############
[门禁·观察] arch_fleet_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_fleet_ylpcti69  ino=562949954372005
arch_fleet_test.py 耗时 0.3s（退出码 0）

############ arch_catalog_test.py ############
[门禁·观察] arch_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-catalog-1crye7g_  ino=562949954372010
arch_catalog_test.py 耗时 0.3s（退出码 0）

############ self_orchestration_test.py ############
[门禁·观察] self_orchestration_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-caps-u4gl3uez  ino=281474977661379
    [+] [dir] root-tmp:xlly-selforch-r19joq49  ino=562949954372017
self_orchestration_test.py 耗时 1.7s（退出码 0）

############ eval_pn.py ############
[门禁·观察] eval_pn.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-evalpn-zu6d6ggz  ino=1125899907793348
eval_pn.py 耗时 1.2s（退出码 0）

############ protocol_extra_sig_test.py ############
protocol_extra_sig_test.py 耗时 0.2s（退出码 0）

############ failure_injection_test.py ############
failure_injection_test.py 耗时 0.4s（退出码 0）

############ mcp_orchestrate_test.py ############
mcp_orchestrate_test.py 耗时 0.6s（退出码 0）

############ mcp_server_test.py ############
[门禁·观察] mcp_server_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcp-test-nen5kzy_  ino=844424931082702
mcp_server_test.py 耗时 1.3s（退出码 0）

############ locked_pack_test.py ############
[门禁·观察] locked_pack_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllylock-jiclwsl0  ino=562949954372065
locked_pack_test.py 耗时 5.6s（退出码 0）

############ agents_lang_test.py ############
[门禁·观察] agents_lang_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-dev-fty3x_6g  ino=844424931082734
    [+] [dir] root-tmp:xlly-lang-hub-v8zifl4m  ino=281474977661447
    [+] [dir] root-tmp:xlly-lang-pull-noip81vy  ino=281474977661470
    [+] [dir] root-tmp:xlly-lang-qvfrawyl  ino=1125899907793378
agents_lang_test.py 耗时 11.5s（退出码 0）

############ agents_lang_tls_test.py ############
agents_lang_tls_test.py 耗时 0.4s（退出码 0）

############ agents_lang_reliable_test.py ############
[门禁·观察] agents_lang_reliable_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-pull-_jkt5igr  ino=1688849861214825
    [+] [dir] root-tmp:xlly-lang-rate-trz7ss90  ino=844424931082818
    [+] [dir] root-tmp:xlly-lang-rel-bwg5fjme  ino=562949954372153
    [+] [dir] root-tmp:xlly-lang-replay-f685_ujq  ino=281474977661519
    [+] [dir] root-tmp:xlly-lang-secret-yyp4zh5d  ino=844424931082820
agents_lang_reliable_test.py 耗时 6.8s（退出码 0）

############ agents_lang_caps_test.py ############
[门禁·观察] agents_lang_caps_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-caps-dev-vf2xka6k  ino=281474977661567
    [+] [dir] root-tmp:xlly-lang-caps-la88mur2  ino=562949954372222
agents_lang_caps_test.py 耗时 2.0s（退出码 0）

############ agents_lang_handoff_test.py ############
[门禁·观察] agents_lang_handoff_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-handoff-dev-zrd145nk  ino=281474977661587
    [+] [dir] root-tmp:xlly-lang-handoff-r3n6sabn  ino=562949954372239
agents_lang_handoff_test.py 耗时 14.3s（退出码 0）

############ agents_lang_discovery_test.py ############
[门禁·观察] agents_lang_discovery_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-discovery-dev-n877tz5p  ino=281474977661689
    [+] [dir] root-tmp:xlly-lang-discovery-fh19smpe  ino=1125899907793582
agents_lang_discovery_test.py 耗时 10.7s（退出码 0）

############ fleet_view_test.py ############
[门禁·观察] fleet_view_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-9n8ky0le  ino=562949954372369
    [+] [dir] root-tmp:xlly-fleet-dev-i8rumdhz  ino=281474977661718
fleet_view_test.py 耗时 4.0s（退出码 0）

############ model_routing_test.py ############
[门禁·观察] model_routing_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-model-rm5sinsp  ino=844424931083087
    [+] [dir] root-tmp:xlly_model_routing_708u00ta  ino=562949954372409
model_routing_test.py 耗时 1.7s（退出码 0）

############ tool_schema_lean_test.py ############
[门禁·观察] tool_schema_lean_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_lean_ccesx5dd  ino=1125899907793733
tool_schema_lean_test.py 耗时 0.9s（退出码 0）

############ config_knobs_test.py ############
[门禁·观察] config_knobs_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgknobs-7_9zoh10  ino=1970324837925722
config_knobs_test.py 耗时 0.8s（退出码 0）

############ llm_retry_test.py ############
llm_retry_test.py 耗时 0.8s（退出码 0）

############ llm_stats_test.py ############
[门禁·观察] llm_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmst-0jbp2gd4  ino=562949954372444
llm_stats_test.py 耗时 0.7s（退出码 0）

############ llm_degraded_chain_test.py ############
[门禁·观察] llm_degraded_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-chainv-62ciauh4  ino=562949954372448
llm_degraded_chain_test.py 耗时 0.2s（退出码 0）

############ llm_events_test.py ############
[门禁·观察] llm_events_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmev-2mz7v64d  ino=562949954372452
llm_events_test.py 耗时 0.5s（退出码 0）

############ fleet_readiness_test.py ############
[门禁·观察] fleet_readiness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-23dya633  ino=562949954372456
fleet_readiness_test.py 耗时 0.4s（退出码 0）

############ fleet_degrade_test.py ############
[门禁·观察] fleet_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fdeg-l06is42v  ino=562949954372460
fleet_degrade_test.py 耗时 0.4s（退出码 0）

############ tool_metrics_test.py ############
[门禁·观察] tool_metrics_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tmet-4hwh6bgj  ino=562949954372464
tool_metrics_test.py 耗时 0.9s（退出码 0）

############ tool_seq_timeout_test.py ############
[门禁·观察] tool_seq_timeout_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tseq-msrl7gkn  ino=562949954372470
tool_seq_timeout_test.py 耗时 0.8s（退出码 0）

############ tool_inflight_test.py ############
[门禁·观察] tool_inflight_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tif-uqbc6wnn  ino=562949954372476
tool_inflight_test.py 耗时 1.4s（退出码 0）

############ tool_repeats_test.py ############
[门禁·观察] tool_repeats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rep-zk3s6tss  ino=562949954372482
tool_repeats_test.py 耗时 0.9s（退出码 0）

############ parallel_batch_test.py ############
[门禁·观察] parallel_batch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-batch-fuyb8hzz  ino=562949954372488
parallel_batch_test.py 耗时 0.9s（退出码 0）

############ runtime_reset_test.py ############
[门禁·观察] runtime_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rr-daia8cgn  ino=562949954372496
runtime_reset_test.py 耗时 0.3s（退出码 0）

############ tui_pending_turn_test.py ############
[门禁·观察] tui_pending_turn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tpend-05wi56al  ino=562949954372500
tui_pending_turn_test.py 耗时 0.3s（退出码 0）

############ apply_patch_test.py ############
[门禁·观察] apply_patch_test.py 临时根新增 9 项（其中同名重建 0）
    [+] [dir] root-tmp:ap-bad-ggace367  ino=281474977661863
    [+] [dir] root-tmp:ap-crlf-nq7lez7s  ino=281474977661872
    [+] [dir] root-tmp:ap-dry-_mstth7l  ino=562949954372514
    [+] [dir] root-tmp:ap-mod-v6dpb61l  ino=281474977661849
    [+] [dir] root-tmp:ap-multi-aq7io2b4  ino=562949954372507
    [+] [dir] root-tmp:ap-path-xvdns60t  ino=281474977661871
    [+] [dir] root-tmp:ap-tool-oex8881q  ino=281474977661876
    [+] [dir] root-tmp:ap-tx-m2c5_ole  ino=281474977661867
    [+] [dir] root-tmp:xlly-ap-t0ylzaby  ino=562949954372504
apply_patch_test.py 耗时 0.9s（退出码 0）

############ memory_autorecall_test.py ############
[门禁·观察] memory_autorecall_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-arc-_2pqj9ok  ino=844424931083190
    [+] [dir] root-tmp:xlly-arc-root-34c6ryd2  ino=281474977661900
    [+] [dir] root-tmp:xlly-arc-root-59izmpip  ino=3377699721479103
    [+] [dir] root-tmp:xlly-arc-root-hauvyif3  ino=281474977661895
    [+] [dir] root-tmp:xlly-arc-root-nekgyfbh  ino=281474977661883
    [+] [dir] root-tmp:xlly-arc-root-rjmec_m4  ino=4503599628321725
memory_autorecall_test.py 耗时 2.0s（退出码 0）

############ repo_map_test.py ############
[门禁·观察] repo_map_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rmap-7pwluiyw  ino=562949954372547
    [+] [dir] root-tmp:rmap-f-xyga_e76  ino=281474977661918
    [+] [dir] root-tmp:rmap-l-uef3oj41  ino=281474977661939
    [+] [dir] root-tmp:rmap-t-ubqmf3ge  ino=281474977661965
    [+] [dir] root-tmp:xlly-rmap-r0846j5g  ino=1125899907793858
repo_map_test.py 耗时 0.8s（退出码 0）

############ git_snapshot_test.py ############
[门禁·观察] git_snapshot_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gsnap-31zapgs_  ino=562949954372718
    [+] [dir] root-tmp:gsnap-5j_eo8sh  ino=562949954372675
    [+] [dir] root-tmp:gsnap-ds5_uu9v  ino=281474977661987
    [+] [dir] root-tmp:gsnap-myy_6jnk  ino=281474977662128
    [+] [dir] root-tmp:gsnap-plain-4a416t2f  ino=562949954372778
    [+] [dir] root-tmp:xlly-gsnap-xo0pqlku  ino=562949954372642
git_snapshot_test.py 耗时 4.1s（退出码 0）

############ verify_change_test.py ############
[门禁·观察] verify_change_test.py 临时根新增 11 项（其中同名重建 0）
    [+] [dir] root-tmp:vchg-8o65310u  ino=281474977662186
    [+] [dir] root-tmp:vchg-c47i9qgv  ino=281474977662193
    [+] [dir] root-tmp:vchg-mk-zjobb6ap  ino=281474977662181
    [+] [dir] root-tmp:vchg-none-6s9dep78  ino=281474977662192
    [+] [dir] root-tmp:vchg-npm-uxoa3fum  ino=281474977662177
    [+] [dir] root-tmp:vchg-oq9byubi  ino=281474977662174
    [+] [dir] root-tmp:vchg-plain-hhs3zcrs  ino=562949954372828
    [+] [dir] root-tmp:vchg-py-c03n89vj  ino=281474977662179
    [+] [dir] root-tmp:vchg-qvewec0o  ino=281474977662189
    [+] [dir] root-tmp:vchg-t7qy1rd1  ino=281474977662183
    [+] [dir] root-tmp:xlly-vchg-a_8hztvw  ino=844424931083472
verify_change_test.py 耗时 6.0s（退出码 0）

############ code_symbols_test.py ############
[门禁·观察] code_symbols_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:csym-g-e0xgkmwp  ino=281474977662236
    [+] [dir] root-tmp:csym-l-o59qm8c3  ino=281474977662228
    [+] [dir] root-tmp:csym-m-z33e9u12  ino=281474977662230
    [+] [dir] root-tmp:csym-s-vxojfe1k  ino=281474977662215
    [+] [dir] root-tmp:csym-voqywyor  ino=281474977662202
    [+] [dir] root-tmp:xlly-csym-3r77uegm  ino=562949954372857
code_symbols_test.py 耗时 0.9s（退出码 0）

############ read_symbol_test.py ############
[门禁·观察] read_symbol_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rsym-c-lavmugv0  ino=281474977662259
    [+] [dir] root-tmp:rsym-js-ri41mhjd  ino=281474977662257
    [+] [dir] root-tmp:rsym-l-gfrwp7qs  ino=281474977662263
    [+] [dir] root-tmp:rsym-py-5fuc2ghp  ino=281474977662255
    [+] [dir] root-tmp:xlly-rsym-lga45zaz  ino=562949954372910
read_symbol_test.py 耗时 0.7s（退出码 0）

############ find_symbol_test.py ############
[门禁·观察] find_symbol_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:fsym-_1gw3gwb  ino=281474977662271
    [+] [dir] root-tmp:fsym-f-z_kkwoxu  ino=281474977662281
    [+] [dir] root-tmp:fsym-l-yp3asgl7  ino=281474977662291
    [+] [dir] root-tmp:fsym-n-6tjdh6si  ino=281474977662297
    [+] [dir] root-tmp:fsym-t-zu412hfp  ino=281474977662304
    [+] [dir] root-tmp:xlly-fsym-l3gw6c1y  ino=562949954372926
find_symbol_test.py 耗时 0.8s（退出码 0）

############ run_single_test_test.py ############
[门禁·观察] run_single_test_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:rsingle-p-ve7xp5rh  ino=281474977662325
    [+] [dir] root-tmp:rsingle-p-y8tws5cy  ino=281474977662315
    [+] [dir] root-tmp:rsingle-r-2p7ee_uy  ino=281474977662322
    [+] [dir] root-tmp:rsingle-r-5xgc1bdh  ino=281474977662334
    [+] [dir] root-tmp:rsingle-u-w8cduzvf  ino=281474977662319
    [+] [dir] root-tmp:xlly-rsingle-tddciw93  ino=562949954372970
run_single_test_test.py 耗时 0.6s（退出码 0），含 skip 标记

############ review_change_test.py ############
[门禁·观察] review_change_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:rvw-4gzrbsp7  ino=844424931083730
    [+] [dir] root-tmp:rvw-6hsewt_6  ino=562949954373044
    [+] [dir] root-tmp:rvw-exlhu01r  ino=281474977662540
    [+] [dir] root-tmp:rvw-k5rjgmcb  ino=1407374884505103
    [+] [dir] root-tmp:rvw-plain-qhc7s5sq  ino=562949954373030
    [+] [dir] root-tmp:rvw-xgylwyjk  ino=281474977662338
    [+] [dir] root-tmp:xlly-rvw-a7xtd3q9  ino=562949954372993
review_change_test.py 耗时 4.9s（退出码 0）

############ context_pack_test.py ############
[门禁·观察] context_pack_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:cpk-bh3768hk  ino=562949954373246
    [+] [dir] root-tmp:cpk-l-fduol660  ino=281474977662604
    [+] [dir] root-tmp:cpk-m-8vwsddji  ino=281474977662597
    [+] [dir] root-tmp:cpk-t-te9lyd7f  ino=281474977662618
    [+] [dir] root-tmp:xlly-cpk-aqv01eou  ino=844424931083888
context_pack_test.py 耗时 0.8s（退出码 0）

############ read_lines_test.py ############
[门禁·观察] read_lines_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rl-e-k3hd77e1  ino=281474977662632
    [+] [dir] root-tmp:rl-s-ii90hpiz  ino=281474977662628
    [+] [dir] root-tmp:rl-t-rufo43as  ino=281474977662639
    [+] [dir] root-tmp:rl-y_rwy7sg  ino=281474977662626
    [+] [dir] root-tmp:xlly-rl-lx6cgj5g  ino=562949954373281
read_lines_test.py 耗时 0.7s（退出码 0）

############ mcp_client_test.py ############
[门禁·观察] mcp_client_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-1gnwnk5i  ino=281474977662653
    [+] [dir] root-tmp:mcpsrv-9w2c5pr9  ino=281474977662649
    [+] [dir] root-tmp:mcpsrv-p3zgcjqi  ino=281474977662647
    [+] [dir] root-tmp:mcpsrv-pa9p9k7e  ino=281474977662645
    [+] [dir] root-tmp:mcpsrv-qpz0o9oa  ino=281474977662651
    [+] [dir] root-tmp:xlly-mcpcli-eqzerord  ino=562949954373297
mcp_client_test.py 耗时 1.6s（退出码 0）

############ mcp_allowlist_test.py ############
[门禁·观察] mcp_allowlist_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcpal-y36031g9  ino=562949954373311
mcp_allowlist_test.py 耗时 1.5s（退出码 0）

############ mcp_reconnect_test.py ############
[门禁·观察] mcp_reconnect_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcprc-srv-bsnh4eqm  ino=281474977662669
    [+] [dir] root-tmp:mcprc-srv-gtel4ofm  ino=281474977662673
    [+] [dir] root-tmp:mcprc-st-dz49buuk  ino=281474977662668
    [+] [dir] root-tmp:mcprc-st2-396jc25m  ino=281474977662672
    [+] [dir] root-tmp:xlly-mcprc-bj43z517  ino=562949954373320
mcp_reconnect_test.py 耗时 0.4s（退出码 0）

############ mcp_observability_test.py ############
[门禁·观察] mcp_observability_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-ecoybrya  ino=281474977662680
    [+] [dir] root-tmp:xlly-mcpobs-crlmxm_6  ino=562949954373332
mcp_observability_test.py 耗时 0.5s（退出码 0）

############ mcp_resources_test.py ############
[门禁·观察] mcp_resources_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpres-97ll42l9  ino=281474977662688
    [+] [dir] root-tmp:mcpres-u4aj8d81  ino=281474977662690
    [+] [dir] root-tmp:mcpres-wxg21fp3  ino=281474977662686
    [+] [dir] root-tmp:xlly-mcpres-1gitro4a  ino=562949954373338
mcp_resources_test.py 耗时 0.5s（退出码 0）

############ mcp_prompts_test.py ############
[门禁·观察] mcp_prompts_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppr-2pbceyyu  ino=281474977662696
    [+] [dir] root-tmp:mcppr-oxx0q29w  ino=281474977662698
    [+] [dir] root-tmp:xlly-mcppr-v9npsfuf  ino=562949954373348
mcp_prompts_test.py 耗时 0.4s（退出码 0）

############ mcp_project_config_test.py ############
[门禁·观察] mcp_project_config_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppj-nczcndjb  ino=281474977662715
    [+] [dir] root-tmp:mcppj-proj-8qvadda0  ino=281474977662707
    [+] [dir] root-tmp:mcppj-proj-i2f1qxae  ino=281474977662713
    [+] [dir] root-tmp:mcppj-proj-yl2pbg8a  ino=281474977662711
    [+] [dir] root-tmp:xlly-mcppj-u9mvw842  ino=562949954373359
mcp_project_config_test.py 耗时 0.4s（退出码 0）

############ mcp_content_types_test.py ############
[门禁·观察] mcp_content_types_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpct-fj5ag989  ino=281474977662721
    [+] [dir] root-tmp:xlly-mcpct-oyctzsvb  ino=562949954373373
mcp_content_types_test.py 耗时 0.3s（退出码 0）

############ mcp_image_save_test.py ############
[门禁·观察] mcp_image_save_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpimg-srv-ebvkfumq  ino=281474977662735
    [+] [dir] root-tmp:xlly-mcpimg-yjktuqrq  ino=562949954373384
mcp_image_save_test.py 耗时 0.4s（退出码 0）

############ skill_catalog_test.py ############
[门禁·观察] skill_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-skc-ckeqp3pd  ino=562949954373394
skill_catalog_test.py 耗时 0.6s（退出码 0）

############ git_diff_test.py ############
[门禁·观察] git_diff_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gdiff-39p01xo5  ino=562949954373461
    [+] [dir] root-tmp:gdiff-60g_uy_5  ino=1125899907794872
    [+] [dir] root-tmp:gdiff-plain-wvo791oe  ino=1125899907794916
    [+] [dir] root-tmp:gdiff-qqi2_hge  ino=1125899907794824
    [+] [dir] root-tmp:gdiff-tx6esyf6  ino=281474977662969
    [+] [dir] root-tmp:gdiff-vc7_2oxs  ino=281474977662773
    [+] [dir] root-tmp:xlly-gdiff-296ge_s_  ino=1407374884505369
git_diff_test.py 耗时 4.6s（退出码 0）

############ git_log_test.py ############
[门禁·观察] git_log_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:glog-7edymajq  ino=1125899907795031
    [+] [dir] root-tmp:glog-empty-pcm_yw2h  ino=1125899907795256
    [+] [dir] root-tmp:glog-iat_maw_  ino=281474977663324
    [+] [dir] root-tmp:glog-jdi9fko4  ino=1125899907795103
    [+] [dir] root-tmp:glog-nhib_sbc  ino=562949954373669
    [+] [dir] root-tmp:glog-plain-myxplq9q  ino=281474977663318
    [+] [dir] root-tmp:xlly-glog-9e5j271k  ino=1407374884505630
git_log_test.py 耗时 8.5s（退出码 0）

############ git_blame_test.py ############
[门禁·观察] git_blame_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gblame-csk2qt6j  ino=1125899907795429
    [+] [dir] root-tmp:gblame-plain-hufyro6c  ino=1125899907795490
    [+] [dir] root-tmp:gblame-wxezlpvh  ino=281474977663535
    [+] [dir] root-tmp:gblame-xphl0soi  ino=844424931084685
    [+] [dir] root-tmp:gblame-y2bsbuhv  ino=1125899907795380
    [+] [dir] root-tmp:xlly-gblame-vx4p2jtr  ino=1407374884505986
git_blame_test.py 耗时 6.3s（退出码 0）

############ git_show_test.py ############
[门禁·观察] git_show_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gshow-5dt04x76  ino=1125899907795591
    [+] [dir] root-tmp:gshow-7ivxt789  ino=844424931084896
    [+] [dir] root-tmp:gshow-empty-5agjevph  ino=1125899907795708
    [+] [dir] root-tmp:gshow-plain-4wn7oq02  ino=281474977663774
    [+] [dir] root-tmp:gshow-uf1atb5i  ino=281474977663780
    [+] [dir] root-tmp:gshow-w9f6oj8v  ino=1125899907795652
    [+] [dir] root-tmp:xlly-gshow-7d0dte1a  ino=1407374884506197
git_show_test.py 耗时 5.6s（退出码 0）

############ mcp_server_requests_test.py ############
[门禁·观察] mcp_server_requests_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsr-05a9g6hj  ino=281474977663839
    [+] [dir] root-tmp:mcpsr-8za_zith  ino=281474977663837
    [+] [dir] root-tmp:mcpsr-m7r8uhgk  ino=281474977663833
    [+] [dir] root-tmp:mcpsr-t_ax4k4g  ino=281474977663835
    [+] [dir] root-tmp:xlly-mcpsr-60ncfvhg  ino=1407374884506442
mcp_server_requests_test.py 耗时 0.5s（退出码 0）

############ budget_status_test.py ############
[门禁·观察] budget_status_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-bud-er2gqa19  ino=562949954374497
budget_status_test.py 耗时 0.9s（退出码 0）

############ llm_cache_stats_test.py ############
[门禁·观察] llm_cache_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmc-7n45k_vp  ino=562949954374504
llm_cache_stats_test.py 耗时 0.6s（退出码 0）

############ session_search_tool_test.py ############
[门禁·观察] session_search_tool_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sse-g09iyun_  ino=844424931085167
session_search_tool_test.py 耗时 0.8s（退出码 0）

############ session_search_surfaces_test.py ############
[门禁·观察] session_search_surfaces_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssapi-w9wrb1q8  ino=562949954374523
session_search_surfaces_test.py 耗时 0.3s（退出码 0）

############ session_search_rank_test.py ############
[门禁·观察] session_search_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssrank-zbsmvro8  ino=562949954374529
session_search_rank_test.py 耗时 0.3s（退出码 0）

############ session_fork_test.py ############
[门禁·观察] session_fork_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fork-6u1vpnf6  ino=562949954374541
session_fork_test.py 耗时 0.7s（退出码 0）

############ lineage_tree_skills_stats_test.py ############
[门禁·观察] lineage_tree_skills_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tree-rukuipqt  ino=1125899907795860
lineage_tree_skills_stats_test.py 耗时 1.0s（退出码 0）

############ workspace_preview_test.py ############
[门禁·观察] workspace_preview_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-5t_fnyjd  ino=281474977663934
    [+] [dir] root-tmp:ws-p2wet_ky  ino=281474977663929
    [+] [dir] root-tmp:ws-qk9rroo8  ino=281474977663931
    [+] [dir] root-tmp:xlly-preview-dw83repu  ino=1125899907795879
workspace_preview_test.py 耗时 0.2s（退出码 0）

############ openai_bridge_test.py ############
[门禁·观察] openai_bridge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-oai-cl2y9nq1  ino=562949954374592
openai_bridge_test.py 耗时 0.2s（退出码 0）

############ workspace_scoped_sessions_test.py ############
[门禁·观察] workspace_scoped_sessions_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ws-_h54rsjy  ino=562949954374597
workspace_scoped_sessions_test.py 耗时 0.3s（退出码 0）

############ workspace_files_test.py ############
[门禁·观察] workspace_files_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:wsfiles-_e8e6yt7  ino=281474977663956
    [+] [dir] root-tmp:xlly-files-q46sp0b7  ino=1125899907795916
workspace_files_test.py 耗时 0.2s（退出码 0）

############ dsh_cmds_test.py ############
[门禁·观察] dsh_cmds_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:dsh-cmds-data-9iyr0_o7  ino=281474977663966
    [+] [dir] root-tmp:dsh-cmds-rhb27w8q  ino=562949954374621
    [+] [dir] root-tmp:dsh-exp-9o7_orn1  ino=1970324837927913
dsh_cmds_test.py 耗时 0.5s（退出码 0）

############ tui_dsh_sidebar_test.py ############
[门禁·观察] tui_dsh_sidebar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tui-dsh-bjeko27b  ino=562949954374642
tui_dsh_sidebar_test.py 耗时 0.5s（退出码 0）

############ mode_stop_cli_test.py ############
[门禁·观察] mode_stop_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modestop_tyapg5ab  ino=562949954374649
mode_stop_cli_test.py 耗时 0.4s（退出码 0）

############ tool_timeout_test.py ############
tool_timeout_test.py 耗时 0.6s（退出码 0）

############ steer_lifecycle_test.py ############
[门禁·观察] steer_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-steer-2xgh6jit  ino=844424931085309
steer_lifecycle_test.py 耗时 1.4s（退出码 0）

############ vault_cli_test.py ############
[门禁·观察] vault_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vault-tlg7c_vc  ino=1125899907795973
vault_cli_test.py 耗时 0.7s（退出码 0）

############ vault_aead_test.py ############
[门禁·观察] vault_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vaead-58iyng6y  ino=562949954374679
vault_aead_test.py 耗时 1.2s（退出码 0）

############ trace_cli_test.py ############
[门禁·观察] trace_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-trace-gu459lwk  ino=562949954374683
trace_cli_test.py 耗时 0.2s（退出码 0）

############ audit_cli_test.py ############
[门禁·观察] audit_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-auditcli-9v3rndcc  ino=562949954374690
audit_cli_test.py 耗时 98.9s（退出码 0）

############ knowledge_test.py ############
[门禁·观察] knowledge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-kb-mi7hxsu_  ino=562949954374696
knowledge_test.py 耗时 0.8s（退出码 0）

############ rerank_test.py ############
rerank_test.py 耗时 0.1s（退出码 0）

############ no_work_gate_test.py ############
[门禁·观察] no_work_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-nowork-z_k22590  ino=562949954374703
no_work_gate_test.py 耗时 2.9s（退出码 0）

############ token_budget_test.py ############
[门禁·观察] token_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tokbudget-c5qhvsfv  ino=1125899907796025
token_budget_test.py 耗时 1.7s（退出码 0）

############ turn_context_test.py ############
turn_context_test.py 耗时 0.2s（退出码 0）

############ arch_port_multi_test.py ############
[门禁·观察] arch_port_multi_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:port-multi-_6bzc9yd  ino=281474977664096
    [+] [dir] root-tmp:xlly_port_multi_hoq2bu2n  ino=1125899907796048
arch_port_multi_test.py 耗时 1.7s（退出码 0）

############ sync_rule_extras_test.py ############
[门禁·观察] sync_rule_extras_test.py 临时根新增 8 项（其中同名重建 0）
    [+] [dir] root-tmp:rule-a-c9metzq1  ino=281474977664106
    [+] [dir] root-tmp:rule-b-y4c073bg  ino=281474977664108
    [+] [dir] root-tmp:rule-c-qj2u5a_s  ino=281474977664110
    [+] [dir] root-tmp:rule-d-qgheia74  ino=281474977664112
    [+] [dir] root-tmp:rule-e-euum6p4k  ino=281474977664116
    [+] [dir] root-tmp:rule-junk-426mhu38  ino=281474977664117
    [+] [dir] root-tmp:rule-ws-q_tyozjm  ino=562949954374754
    [+] [dir] root-tmp:tmplrhefuhh  ino=281474977664105
sync_rule_extras_test.py 耗时 0.2s（退出码 0）

############ health_cross_device_test.py ############
health_cross_device_test.py 耗时 1.7s（退出码 0）

############ quickstart_plan_test.py ############
quickstart_plan_test.py 耗时 0.1s（退出码 0）

############ dual_health_test.py ############
dual_health_test.py 耗时 1.9s（退出码 0）

############ startup_bench_test.py ############
startup_bench_test.py 耗时 0.5s（退出码 0）

############ static_scan_guard_test.py ############
[门禁·观察] static_scan_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-badpy-huy7r1u3  ino=562949954374776
    [+] [dir] root-tmp:xlly-ssa-g49es_ap  ino=844424931085430
static_scan_guard_test.py 耗时 124.2s（退出码 0）

############ code_budget_test.py ############
[门禁·观察] code_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cov-0patobdt  ino=844424931085434
code_budget_test.py 耗时 9.8s（退出码 0）

############ quality_gate_test.py ############
quality_gate_test.py 耗时 0.1s（退出码 0），含 skip 标记

############ arch_menu_test.py ############
arch_menu_test.py 耗时 0.8s（退出码 0）

############ cost_digest_test.py ############
[门禁·观察] cost_digest_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:digest-3jrlb2vb  ino=844424931085552
    [+] [dir] root-tmp:digest-fp-3ihqah69  ino=1688849861217517
cost_digest_test.py 耗时 4.6s（退出码 0）

############ arch_cli_test.py ############
[门禁·观察] arch_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_cli_qvzpsng0  ino=844424931085554
arch_cli_test.py 耗时 10.5s（退出码 0）

############ subagent_parity_test.py ############
[门禁·观察] subagent_parity_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_parity_s_td33x4  ino=1407374884506872
subagent_parity_test.py 耗时 2.6s（退出码 0）

############ subagent_lease_test.py ############
subagent_lease_test.py 耗时 1.7s（退出码 0）

############ router_test.py ############
router_test.py 耗时 0.5s（退出码 0）

############ permission_gate_test.py ############
[门禁·观察] permission_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyperm-0zv3fur6  ino=3659174698192141
permission_gate_test.py 耗时 0.5s（退出码 0）

############ permission_goal_autopilot_test.py ############
[门禁·观察] permission_goal_autopilot_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:xllygoal-out-g_en5_zt  ino=562949954374957
    [+] [dir] root-tmp:xllygoal-sb-ilta59xc  ino=562949954374956
    [+] [dir] root-tmp:xllygoalperm-v24o4tf5  ino=844424931085607
permission_goal_autopilot_test.py 耗时 0.2s（退出码 0）

############ self_git_pull_result_test.py ############
[门禁·观察] self_git_pull_result_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xllygitpull-90znb711  ino=1125899907796267
    [+] [dir] root-tmp:xllygitpull-case-czgw7p5x  ino=562949954374961
self_git_pull_result_test.py 耗时 0.1s（退出码 0）

############ auto_approve_security_test.py ############
[门禁·观察] auto_approve_security_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaasec-aw0j81ba  ino=844424931085620
auto_approve_security_test.py 耗时 0.1s（退出码 0）

############ color_block_test.py ############
color_block_test.py 耗时 0.2s（退出码 0）

############ shell_dialect_test.py ############
[门禁·观察] shell_dialect_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [file] root-tmp:xlly_ps_9368abf1.ps1  ino=844424931085624
    [+] [file] root-tmp:xlly_ps_9bf8d763.ps1  ino=1125899907796282
    [+] [file] root-tmp:xlly_ps_ea71b273.ps1  ino=844424931085625
shell_dialect_test.py 耗时 1.6s（退出码 0）

############ syntax_test.py ############
syntax_test.py 耗时 0.1s（退出码 0）

############ highlight_test.py ############
highlight_test.py 耗时 0.1s（退出码 0）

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
render_width_test.py 耗时 0.9s（退出码 0）

############ data_root_test.py ############
[门禁·观察] data_root_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllydatarootvoqpirlj  ino=1970324837928251
data_root_test.py 耗时 0.6s（退出码 0）

############ events_db_test.py ############
[门禁·观察] events_db_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyedb2-ehgnjtql  ino=562949954374986
    [+] [dir] root-tmp:xllyedbtest-ngqldz4h  ino=1125899907796291
events_db_test.py 耗时 0.4s（退出码 0）

############ events_filter_test.py ############
events_filter_test.py 耗时 0.2s（退出码 0）

############ events_semantic_test.py ############
events_semantic_test.py 耗时 0.1s（退出码 0）

############ events_proactive_test.py ############
events_proactive_test.py 耗时 0.2s（退出码 0）

############ proactive_channel_test.py ############
[门禁·观察] proactive_channel_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-pch-env-d8e89l2x  ino=562949954374997
    [+] [dir] root-tmp:xlly-pch-env-h87ilft3  ino=562949954374990
    [+] [dir] root-tmp:xlly-pch-env-xwxle_uf  ino=844424931085659
    [+] [dir] root-tmp:xlly-pch-env-y4dv1zk8  ino=562949954375006
    [+] [dir] root-tmp:xlly-pch-env-zeuf7_s0  ino=844424931085654
    [+] [dir] root-tmp:xlly-pch-ud77286y  ino=3940649674902857
proactive_channel_test.py 耗时 1.3s（退出码 0）

############ proactive_outbox_api_test.py ############
[门禁·观察] proactive_outbox_api_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-pobx-cberxiqk  ino=1688849861217629
    [+] [dir] root-tmp:xlly-pobx-env-ixtc_j__  ino=844424931085667
    [+] [dir] root-tmp:xlly-pobx-env-n7m7expx  ino=562949954375020
    [+] [dir] root-tmp:xlly-pobx-env-rmbcgw3r  ino=562949954375010
proactive_outbox_api_test.py 耗时 1.1s（退出码 0）

############ proactive_webhook_test.py ############
proactive_webhook_test.py 耗时 4.3s（退出码 0）

############ proactive_stats_test.py ############
proactive_stats_test.py 耗时 0.6s（退出码 0）

############ proactive_decisions_test.py ############
proactive_decisions_test.py 耗时 0.6s（退出码 0）

############ sqlite_conn_test.py ############
[门禁·观察] sqlite_conn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllysqc-5_r445rl  ino=3377699721481578
sqlite_conn_test.py 耗时 0.5s（退出码 0）

############ routes_smoke_test.py ############
routes_smoke_test.py 耗时 3.5s（退出码 0）

############ status_runtime_test.py ############
status_runtime_test.py 耗时 1.0s（退出码 0）

############ trace_spans_test.py ############
[门禁·观察] trace_spans_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tracespans-fl3i2tlu  ino=5629499535166833
    [+] [dir] root-tmp:xlly-tsfiles-1wimdo5m  ino=1125899907796348
trace_spans_test.py 耗时 0.8s（退出码 0）

############ trace_stats_detail_test.py ############
[门禁·观察] trace_stats_detail_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tstats-wq35fa6y  ino=1125899907796354
trace_stats_detail_test.py 耗时 0.3s（退出码 0）

############ session_count_cache_test.py ############
[门禁·观察] session_count_cache_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllycnt-je5lcp9g  ino=1125899907796361
session_count_cache_test.py 耗时 0.4s（退出码 0）

############ session_search_test.py ############
[门禁·观察] session_search_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesssearch-9zlvmpg1  ino=1688849861217680
session_search_test.py 耗时 0.5s（退出码 0）

############ rag_conn_test.py ############
[门禁·观察] rag_conn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyrag-gguh_qh5  ino=1688849861217694
rag_conn_test.py 耗时 0.2s（退出码 0）

############ upload_surface_test.py ############
upload_surface_test.py 耗时 1.9s（退出码 0）

############ wal_checkpoint_test.py ############
[门禁·观察] wal_checkpoint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllywal-6e0ggfij  ino=1970324837928361
wal_checkpoint_test.py 耗时 0.2s（退出码 0）

############ logger_handle_test.py ############
[门禁·观察] logger_handle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyloghandle-dnb2nzka  ino=1970324837928368
logger_handle_test.py 耗时 0.5s（退出码 0）

############ models_catalog_once_test.py ############
[门禁·观察] models_catalog_once_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllymc-ai6v7kc6  ino=1125899907796408
models_catalog_once_test.py 耗时 0.3s（退出码 0）

############ power_mapping_test.py ############
power_mapping_test.py 耗时 0.2s（退出码 0）

############ event_bus_backpressure_test.py ############
[门禁·观察] event_bus_backpressure_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllybus-_zenc24j  ino=1125899907796413
event_bus_backpressure_test.py 耗时 7.7s（退出码 0）

############ token_meta_test.py ############
[门禁·观察] token_meta_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tokmeta_jwrx8pn0  ino=1688849861217730
token_meta_test.py 耗时 4.2s（退出码 0）

############ test_tui_monitor.py ############
test_tui_monitor.py 耗时 0.8s（退出码 0）

############ test_task_graph.py ############
test_task_graph.py 耗时 0.8s（退出码 0）

############ test_event_bus.py ############
[门禁·观察] test_event_bus.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-eventbus-roe75l9x  ino=37436171903471049
test_event_bus.py 耗时 0.5s（退出码 0）

############ test_core_contract.py ############
test_core_contract.py 耗时 0.2s（退出码 0）

############ test_superagent_runtime.py ############
[门禁·观察] test_superagent_runtime.py 临时根新增 19 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sr-close-f0ut_e2e  ino=844424931085839
    [+] [dir] root-tmp:xlly-sr-snap-1k48ifl7  ino=1407374884507115
    [+] [dir] root-tmp:xlly-sr-snap-8sb1ogo7  ino=562949954375164
    [+] [dir] root-tmp:xlly-sr-snap-_ux1ofw_  ino=844424931085811
    [+] [dir] root-tmp:xlly-sr-snap-cfsehg2y  ino=1125899907796479
    [+] [dir] root-tmp:xlly-sr-snap-cqmt6ca8  ino=1970324837928432
    [+] [dir] root-tmp:xlly-sr-snap-e039cp48  ino=4785074605034980
    [+] [dir] root-tmp:xlly-sr-snap-i2es05hl  ino=844424931085833
    [+] [dir] root-tmp:xlly-sr-snap-jam7skrw  ino=562949954375192
    [+] [dir] root-tmp:xlly-sr-snap-lhgklyiu  ino=562949954375184
    [+] [dir] root-tmp:xlly-sr-snap-s43ksw_8  ino=844424931085802
    [+] [dir] root-tmp:xlly-sr-snap-scwj6pq2  ino=562949954375171
    [+] [dir] root-tmp:xlly-sr-snap-tah062pq  ino=1125899907796492
    [+] [dir] root-tmp:xlly-sr-snap-ulktxlo1  ino=1125899907796486
    [+] [dir] root-tmp:xlly-sr-snap-w217movw  ino=562949954375118
    [+] [dir] root-tmp:xlly-sr-snap-wwr8x7w7  ino=562949954375159
    [+] [dir] root-tmp:xlly-sr-snapdir-6ehywion  ino=844424931085847
    [+] [dir] root-tmp:xlly-sr-tool-kmdvp1zz  ino=2533274791349752
    [+] [dir] root-tmp:xlly-superagent-3ik5wdoz  ino=3096224744771018
test_superagent_runtime.py 耗时 10.0s（退出码 0）

############ superagent_tui_test.py ############
[门禁·观察] superagent_tui_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [file] root-tmp:xlly_superagent_36024.txt  ino=844424931085856
superagent_tui_test.py 耗时 1.6s（退出码 0）

############ superagent_quit_stop_test.py ############
superagent_quit_stop_test.py 耗时 0.5s（退出码 0）

############ test_session_manager.py ############
[门禁·观察] test_session_manager.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sm-root-sepsjzgr  ino=2533274791349787
test_session_manager.py 耗时 4.7s（退出码 0）

############ concurrency_soak_test.py ############
concurrency_soak_test.py 耗时 2.4s（退出码 0）

############ test_superagent_http.py ############
[门禁·观察] test_superagent_http.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sa-http-tw8db7wy  ino=10414574139248156
test_superagent_http.py 耗时 1.9s（退出码 0）

############ task_honesty_test.py ############
[门禁·观察] task_honesty_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_q_reload_kvuyov_n  ino=5066549581745706
    [+] [dir] root-tmp:xlly_task_honesty_lhl1s5sg  ino=4503599628324389
task_honesty_test.py 耗时 5.2s（退出码 0）

############ tool_args_contract_test.py ############
tool_args_contract_test.py 耗时 1.0s（退出码 0）

############ tool_result_honesty_test.py ############
tool_result_honesty_test.py 耗时 0.8s（退出码 0）

############ tools_mobile_honesty_test.py ############
[门禁·观察] tools_mobile_honesty_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mobilehonest_9cppxnlh  ino=2533274791349815
tools_mobile_honesty_test.py 耗时 4.6s（退出码 0）

############ tools_security_honesty_test.py ############
tools_security_honesty_test.py 耗时 0.5s（退出码 0）

############ classifier_security_rules_test.py ############
classifier_security_rules_test.py 耗时 0.2s（退出码 0）

############ classifier_sensitive_path_test.py ############
classifier_sensitive_path_test.py 耗时 0.2s（退出码 0）

############ config_tools_redaction_test.py ############
[门禁·观察] config_tools_redaction_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgredact-61rcd7jk  ino=3940649674903104
config_tools_redaction_test.py 耗时 11.1s（退出码 0）

############ permission_matrix_test.py ############
permission_matrix_test.py 耗时 0.4s（退出码 0）

############ permission_option_semantics_test.py ############
permission_option_semantics_test.py 耗时 1.1s（退出码 0）

############ permission_boundary_notes_test.py ############
permission_boundary_notes_test.py 耗时 0.2s（退出码 0）

############ self_upgrade_test.py ############
self_upgrade_test.py 耗时 0.2s（退出码 0）

############ monitor_no_source_test.py ############
monitor_no_source_test.py 耗时 0.3s（退出码 0）

############ orphan_modules_test.py ############
orphan_modules_test.py 耗时 5.7s（退出码 0）

############ tool_risk_coverage_test.py ############
[门禁·观察] tool_risk_coverage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_l1_risk_2mzp_jux  ino=7036874418720339
tool_risk_coverage_test.py 耗时 0.6s（退出码 0）

############ truncation_single_source_test.py ############
[门禁·观察] truncation_single_source_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tmpfka7tip_  ino=1125899907796569
truncation_single_source_test.py 耗时 0.4s（退出码 0）

############ self_upgrade_pending_verify_test.py ############
self_upgrade_pending_verify_test.py 耗时 0.3s（退出码 0）

############ turn_events_test.py ############
turn_events_test.py 耗时 0.4s（退出码 0）

############ plugin_trust_test.py ############
plugin_trust_test.py 耗时 0.4s（退出码 0）

############ subagent_kernel_test.py ############
[门禁·观察] subagent_kernel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-subkernel-sr6enq07  ino=4222124651613787
subagent_kernel_test.py 耗时 0.5s（退出码 0）

############ subagent_registry_test.py ############
subagent_registry_test.py 耗时 2.9s（退出码 0）

############ redaction_test.py ############
redaction_test.py 耗时 0.4s（退出码 0）

############ storage_consistency_test.py ############
storage_consistency_test.py 耗时 0.3s（退出码 0）

############ memory_schema_test.py ############
[门禁·观察] memory_schema_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memschema-_fyrdmkc  ino=3377699721481828
memory_schema_test.py 耗时 3.9s（退出码 0）

############ team_board_test.py ############
team_board_test.py 耗时 1.8s（退出码 0）

############ layering_test.py ############
layering_test.py 耗时 5.7s（退出码 0）

############ files_boundary_test.py ############
[门禁·观察] files_boundary_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-boundary-out-a71drzpn  ino=8162774325562992
files_boundary_test.py 耗时 0.2s（退出码 0）

############ last_workspace_test.py ############
last_workspace_test.py 耗时 0.2s（退出码 0）

############ sidebar_toggle_test.py ############
sidebar_toggle_test.py 耗时 0.5s（退出码 0）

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
tui_ask_draft_test.py 耗时 1.1s（退出码 0）

############ cli_subcommands_test.py ############
cli_subcommands_test.py 耗时 13.1s（退出码 0）

############ cli_help_snapshot_test.py ############
cli_help_snapshot_test.py 耗时 0.4s（退出码 0）

############ data_backup_test.py ############
data_backup_test.py 耗时 6.2s（退出码 0）

############ autonomy_limits_test.py ############
[门禁·观察] autonomy_limits_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autolimit_zvloyn65  ino=13510798883065455
autonomy_limits_test.py 耗时 4.3s（退出码 0）

############ session_handoff_e2e_test.py ############
[门禁·观察] session_handoff_e2e_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-devA-nwzy6h8c  ino=844424931086018
    [+] [dir] root-tmp:xlly-devB-ot6bxbwv  ino=562949954375363
    [+] [dir] root-tmp:xlly-devX-ffnmaw1i  ino=844424931086016
    [+] [dir] root-tmp:xlly-handoff-3zwzfhfp  ino=6192449488588441
    [+] [dir] root-tmp:xlly-wire-nwuukubj  ino=562949954375364
session_handoff_e2e_test.py 耗时 0.7s（退出码 0）

############ inflight_tool_checkpoint_test.py ############
inflight_tool_checkpoint_test.py 耗时 2.2s（退出码 0）

############ handoff_security_test.py ############
handoff_security_test.py 耗时 1.0s（退出码 0）

############ lesson_lifecycle_test.py ############
[门禁·观察] lesson_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lesson-lifecycle-43980-1796683342479  ino=2814749768060623
lesson_lifecycle_test.py 耗时 1.8s（退出码 0）

############ dispatch_degrade_test.py ############
[门禁·观察] dispatch_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-dispatch-3qri1klr  ino=3377699721481936
dispatch_degrade_test.py 耗时 0.2s（退出码 0）

############ win_tools_p0_test.py ############
[门禁·观察] win_tools_p0_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-p0-fgspurtz  ino=2251799814639319
win_tools_p0_test.py 耗时 8.8s（退出码 0）

############ budget_forecast_test.py ############
budget_forecast_test.py 耗时 0.3s（退出码 0）

############ check_launchers_test.py ############
check_launchers_test.py 耗时 2.0s（退出码 0）

############ context_budget_trim_test.py ############
[门禁·观察] context_budget_trim_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cb-handle-6hh5b12b  ino=3659174698192612
    [+] [dir] root-tmp:xlly-contextbudget-vtkojl_i  ino=5348024558456537
context_budget_trim_test.py 耗时 109.8s（退出码 0）

############ eval_capability_split_test.py ############
eval_capability_split_test.py 耗时 0.1s（退出码 0）

############ graphics_frame_test.py ############
graphics_frame_test.py 耗时 1.4s（退出码 0）

############ handoff_context_test.py ############
handoff_context_test.py 耗时 0.8s（退出码 0）

############ lessons_test.py ############
lessons_test.py 耗时 1.7s（退出码 0）

############ peer_router_test.py ############
[门禁·观察] peer_router_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-peer-router-edr5cif0  ino=8444249302273771
peer_router_test.py 耗时 0.2s（退出码 0）

############ resume_e2e_test.py ############
[门禁·观察] resume_e2e_test.py 临时根新增 5 项（其中同名重建 5）
    [~] [dir] repo-tmp:resume-e2e/kill-after-ledger  ino=21955048183851805
    [~] [dir] repo-tmp:resume-e2e/kill-after-return  ino=12666373952131559
    [~] [dir] repo-tmp:resume-e2e/kill-before-first  ino=18858823440034564
    [~] [dir] repo-tmp:resume-e2e/kill-during-side  ino=16607023626300267
    [~] [dir] repo-tmp:resume-e2e/reference  ino=18295873486455554
resume_e2e_test.py 耗时 5.8s（退出码 0）

############ session_lease_test.py ############
session_lease_test.py 耗时 4.8s（退出码 0）

############ task_graph_isolation_test.py ############
task_graph_isolation_test.py 耗时 0.8s（退出码 0）

############ tool_scheduler_test.py ############
[门禁·观察] tool_scheduler_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-toolsched-ux7h02t0  ino=24206847997888817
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
        串行对照：1.002s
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
trace_test.py 耗时 5.2s（退出码 0）

############ triggers_test.py ############
triggers_test.py 耗时 0.8s（退出码 0）

############ tui_input_multiline_test.py ############
tui_input_multiline_test.py 耗时 0.5s（退出码 0）

############ tui_monitor_v2_test.py ############
tui_monitor_v2_test.py 耗时 1.3s（退出码 0）

############ turn_budget_test.py ############
[门禁·观察] turn_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-turnbudget-vfzzfkn2  ino=4785074605035252
turn_budget_test.py 耗时 4.2s（退出码 0）

############ ui_zero_width_test.py ############
ui_zero_width_test.py 耗时 0.2s（退出码 0）

############ agent_router_test.py ############
agent_router_test.py 耗时 0.7s（退出码 0）

############ approval_memory_test.py ############
approval_memory_test.py 耗时 0.8s（退出码 0）

############ approval_test.py ############
approval_test.py 耗时 0.7s（退出码 0）

############ approval_ticket_test.py ############
approval_ticket_test.py 耗时 0.5s（退出码 0）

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
capability_matrix_test.py 耗时 0.5s（退出码 0）

############ capability_negotiation_test.py ############
capability_negotiation_test.py 耗时 0.4s（退出码 0）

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
dep_order_test.py 耗时 0.7s（退出码 0）

############ error_hints_test.py ############
error_hints_test.py 耗时 0.3s（退出码 0）

############ event_journal_test.py ############
event_journal_test.py 耗时 0.7s（退出码 0）

############ event_replay_test.py ############
event_replay_test.py 耗时 0.5s（退出码 0）

############ failure_ledger_test.py ############
failure_ledger_test.py 耗时 0.4s（退出码 0）

############ fuzzy_suggest_test.py ############
fuzzy_suggest_test.py 耗时 0.5s（退出码 0）

############ gfx_test.py ############
gfx_test.py 耗时 0.3s（退出码 0）

############ handoff_plan_test.py ############
handoff_plan_test.py 耗时 0.4s（退出码 0）

############ handoff_protocol_test.py ############
handoff_protocol_test.py 耗时 1.4s（退出码 0）

############ heartbeat_test.py ############
heartbeat_test.py 耗时 0.2s（退出码 0）

############ idempotency_ledger_test.py ############
idempotency_ledger_test.py 耗时 0.2s（退出码 0）

############ layout_width_test.py ############
layout_width_test.py 耗时 0.2s（退出码 0）

############ lesson_index_test.py ############
lesson_index_test.py 耗时 0.6s（退出码 0）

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
offline_queue_test.py 耗时 0.8s（退出码 0）

############ output_truncator_test.py ############
output_truncator_test.py 耗时 0.2s（退出码 0）

############ patch_applier_test.py ############
patch_applier_test.py 耗时 0.1s（退出码 0）

############ path_sandbox_test.py ############
path_sandbox_test.py 耗时 0.4s（退出码 0）

############ plan_cache_test.py ############
plan_cache_test.py 耗时 0.2s（退出码 0）

############ plan_review_test.py ############
plan_review_test.py 耗时 0.5s（退出码 0）

############ plugin_manifest_test.py ############
plugin_manifest_test.py 耗时 0.2s（退出码 0）

############ process_probe_test.py ############
process_probe_test.py 耗时 0.6s（退出码 0）

############ rate_limiter_test.py ############
rate_limiter_test.py 耗时 0.2s（退出码 0）

############ resource_quota_test.py ############
resource_quota_test.py 耗时 0.2s（退出码 0）

############ retry_policy_test.py ############
retry_policy_test.py 耗时 0.2s（退出码 0）

############ rollback_plan_test.py ############
rollback_plan_test.py 耗时 0.3s（退出码 0）

############ secret_redactor_test.py ############
secret_redactor_test.py 耗时 0.2s（退出码 0）

############ self_eval_test.py ############
self_eval_test.py 耗时 0.3s（退出码 0）

############ session_grid_test.py ############
session_grid_test.py 耗时 0.3s（退出码 0）

############ session_index_test.py ############
session_index_test.py 耗时 5.5s（退出码 0）

############ session_snapshot_migrate_test.py ############
session_snapshot_migrate_test.py 耗时 0.2s（退出码 0）

############ spend_predictor_test.py ############
spend_predictor_test.py 耗时 0.2s（退出码 0）

############ step_ledger_test.py ############
step_ledger_test.py 耗时 0.5s（退出码 0）

############ test_cost_model.py ############
test_cost_model.py 耗时 0.1s（退出码 0）

############ text_table_test.py ############
text_table_test.py 耗时 0.4s（退出码 0）

############ time_budget_slicer_test.py ############
time_budget_slicer_test.py 耗时 0.3s（退出码 0）

############ tool_registry_v2_test.py ############
[门禁·观察] tool_registry_v2_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-toolreg2-sub-dtx6vs8k  ino=8725724278984447
    [+] [dir] root-tmp:xlly-toolreg2-sub-kmhguwxz  ino=8725724278984448
    [+] [dir] root-tmp:xlly-toolreg2-sub-kvasd8u0  ino=3940649674903299
    [+] [dir] root-tmp:xlly-toolreg2-test-u8rznfx8  ino=34058472182943483
tool_registry_v2_test.py 耗时 1.1s（退出码 0）

############ tool_result_cache_test.py ############
tool_result_cache_test.py 耗时 0.3s（退出码 0）

############ tool_schema_test.py ############
tool_schema_test.py 耗时 0.2s（退出码 0）

############ tui_quantize_test.py ############
tui_quantize_test.py 耗时 0.3s（退出码 0）

############ tui_supervisor_test.py ############
tui_supervisor_test.py 耗时 0.2s（退出码 0）

############ tui_tool_badge_test.py ############
[门禁·观察] tui_tool_badge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_badge_okpze_ig  ino=5910974511877892
tui_tool_badge_test.py 耗时 0.7s（退出码 0）

############ backoff_schedule_test.py ############
backoff_schedule_test.py 耗时 0.2s（退出码 0）

############ core_context_pack_test.py ############
core_context_pack_test.py 耗时 0.2s（退出码 0）

############ device_clock_test.py ############
device_clock_test.py 耗时 0.2s（退出码 0）

############ progress_bar_test.py ############
progress_bar_test.py 耗时 0.2s（退出码 0）

############ task_queue_test.py ############
task_queue_test.py 耗时 0.2s（退出码 0）

############ session_manager_test.py ############
session_manager_test.py 耗时 1.0s（退出码 0）

############ task_graph_test.py ############
[门禁·观察] task_graph_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_task_graph_l11_zc0wps32  ino=5910974511877901
task_graph_test.py 耗时 0.5s（退出码 0）

############ panels_progress_bar_test.py ############
[门禁·观察] panels_progress_bar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progressbar-4ae58jym  ino=8444249302273804
panels_progress_bar_test.py 耗时 0.2s（退出码 0）

############ command_completion_parity_test.py ############
command_completion_parity_test.py 耗时 0.2s（退出码 0）

############ egress_policy_test.py ############
egress_policy_test.py 耗时 0.9s（退出码 0）

############ goal_config_binding_test.py ############
goal_config_binding_test.py 耗时 0.3s（退出码 0）

############ config_provider_empty_test.py ############
[门禁·观察] config_provider_empty_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-provider-empty-d2a4vavs  ino=3940649674903311
config_provider_empty_test.py 耗时 0.3s（退出码 0）

############ handoff_transport_test.py ############
[门禁·观察] handoff_transport_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-htA-kyqfocy2  ino=844424931086106
    [+] [dir] root-tmp:xlly-htB-y2otie9p  ino=844424931086107
    [+] [dir] root-tmp:xlly-htFrame-u63qbd1w  ino=1407374884507431
    [+] [dir] root-tmp:xlly-htLocal-ltccbvdg  ino=844424931086129
    [+] [dir] root-tmp:xlly-htMix-5upf89z_  ino=844424931086123
    [+] [dir] root-tmp:xlly-htTrunc-ah4tf15u  ino=844424931086126
    [+] [dir] root-tmp:xlly-transport-ugq2e69n  ino=1688849861218070
handoff_transport_test.py 耗时 2.4s（退出码 0）

############ i18n_glossary_test.py ############
i18n_glossary_test.py 耗时 0.4s（退出码 0）

############ i18n_parity_test.py ############
i18n_parity_test.py 耗时 0.3s（退出码 0）

############ i18n_zh_simplified_test.py ############
i18n_zh_simplified_test.py 耗时 4.3s（退出码 0）

############ i18n_keyref_test.py ############
i18n_keyref_test.py 耗时 10.9s（退出码 0）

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
tools_routes_v2_test.py 耗时 0.2s（退出码 0）

############ tui_box_test.py ############
tui_box_test.py 耗时 0.3s（退出码 0）

############ tui_codeblock_copy_test.py ############
tui_codeblock_copy_test.py 耗时 0.6s（退出码 0）

############ tui_dialog_width_test.py ############
tui_dialog_width_test.py 耗时 0.7s（退出码 0）

############ tui_dirty_test.py ############
tui_dirty_test.py 耗时 0.2s（退出码 0）

############ tui_drag_release_lost_test.py ############
tui_drag_release_lost_test.py 耗时 0.9s（退出码 0）

############ tui_focus_test.py ############
tui_focus_test.py 耗时 0.4s（退出码 0）

############ tui_mouse_release_test.py ############
tui_mouse_release_test.py 耗时 1.3s（退出码 0）

############ tui_perf_bench_test.py ############
tui_perf_bench_test.py 耗时 8.5s（退出码 0）

############ tui_selection_invariant_test.py ############
tui_selection_invariant_test.py 耗时 0.3s（退出码 0）

############ tui_solid_capsule_test.py ############
tui_solid_capsule_test.py 耗时 0.3s（退出码 0）

############ tui_table_v2_test.py ############
tui_table_v2_test.py 耗时 0.2s（退出码 0）

############ tui_viewport_test.py ############
tui_viewport_test.py 耗时 0.5s（退出码 0）

############ tui_widgets_test.py ############
tui_widgets_test.py 耗时 0.2s（退出码 0）

############ ui_text_test.py ############
ui_text_test.py 耗时 0.1s（退出码 0）

############ ui_tokens_doc_test.py ############
ui_tokens_doc_test.py 耗时 0.2s（退出码 0）

############ ui_toolmap_test.py ############
ui_toolmap_test.py 耗时 0.2s（退出码 0）

############ width_single_source_test.py ############
width_single_source_test.py 耗时 7.5s（退出码 0）

{
  "ok": false,
  "total": 576,
  "suites": [
    {
      "suite": "smoke_test.py",
      "rc": 0,
      "note": "smoke_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "manifest_test.py",
      "rc": 0,
      "note": "manifest_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "ai_docs_test.py",
      "rc": 0,
      "note": "ai_docs_test.py 耗时 13.3s（退出码 0）"
    },
    {
      "suite": "session_autoname_test.py",
      "rc": 0,
      "note": "session_autoname_test.py 耗时 0.3s（退出码 0）"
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
      "note": "cli_command_registry_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "block_audit.py",
      "rc": 0,
      "note": "block_audit.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "behavior_test.py",
      "rc": 0,
      "note": "behavior_test.py 耗时 15.9s（退出码 0）"
    },
    {
      "suite": "args_validation_test.py",
      "rc": 0,
      "note": "args_validation_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "turn_admission_test.py",
      "rc": 0,
      "note": "turn_admission_test.py 耗时 2.1s（退出码 0）"
    },
    {
      "suite": "tool_cache_test.py",
      "rc": 0,
      "note": "tool_cache_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "proactive_test.py",
      "rc": 0,
      "note": "proactive_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "context_importance_test.py",
      "rc": 0,
      "note": "context_importance_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "context_budget_test.py",
      "rc": 0,
      "note": "context_budget_test.py 耗时 0.7s（退出码 0）"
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
      "note": "resume_journal_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "resume_prompt_test.py",
      "rc": 0,
      "note": "resume_prompt_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "step_journal_test.py",
      "rc": 0,
      "note": "step_journal_test.py 耗时 0.4s（退出码 0）"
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
      "note": "server_security_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "rate_limit_localhost_test.py",
      "rc": 0,
      "note": "rate_limit_localhost_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "rate_limit_lan_test.py",
      "rc": 0,
      "note": "rate_limit_lan_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "web_config_set_test.py",
      "rc": 0,
      "note": "web_config_set_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "git_diff_route_test.py",
      "rc": 0,
      "note": "git_diff_route_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "server_i18n_guard_test.py",
      "rc": 0,
      "note": "server_i18n_guard_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "session_truth_test.py",
      "rc": 0,
      "note": "session_truth_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "ask_user_test.py",
      "rc": 0,
      "note": "ask_user_test.py 耗时 7.3s（退出码 0）"
    },
    {
      "suite": "ask_user_flow_test.py",
      "rc": 0,
      "note": "ask_user_flow_test.py 耗时 0.3s（退出码 0）"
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
      "note": "p1_split_semantics_test.py 耗时 0.6s（退出码 0）"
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
      "note": "cli_body_render_test.py 耗时 0.6s（退出码 0）"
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
      "note": "eval_harness_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "eval_proactive_gate_test.py",
      "rc": 0,
      "note": "eval_proactive_gate_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "eval_memory_recall_test.py",
      "rc": 0,
      "note": "eval_memory_recall_test.py 耗时 2.6s（退出码 0）"
    },
    {
      "suite": "eval_baseline_test.py",
      "rc": 0,
      "note": "eval_baseline_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "eval_last_api_test.py",
      "rc": 0,
      "note": "eval_last_api_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "eval_run_api_test.py",
      "rc": 0,
      "note": "eval_run_api_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "eval_gate_test.py",
      "rc": 0,
      "note": "eval_gate_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "self_eval_gate_test.py",
      "rc": 0,
      "note": "self_eval_gate_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "eval_compact_quality_test.py",
      "rc": 0,
      "note": "eval_compact_quality_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "memory_noise_filter_test.py",
      "rc": 0,
      "note": "memory_noise_filter_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "memory_layer_hint_test.py",
      "rc": 0,
      "note": "memory_layer_hint_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "memory_audit_test.py",
      "rc": 0,
      "note": "memory_audit_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "memory_remediate_test.py",
      "rc": 0,
      "note": "memory_remediate_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "memory_graph_api_test.py",
      "rc": 0,
      "note": "memory_graph_api_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "cli_slash_sessions_test.py",
      "rc": 0,
      "note": "cli_slash_sessions_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "launcher_cli_test.py",
      "rc": 0,
      "note": "launcher_cli_test.py 耗时 4.4s（退出码 0）"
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
      "note": "tui_render_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "tui_app_test.py",
      "rc": 0,
      "note": "tui_app_test.py 耗时 23.8s（退出码 0）"
    },
    {
      "suite": "tui_tool_flood_test.py",
      "rc": 0,
      "note": "tui_tool_flood_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_semantic_color_icon_test.py",
      "rc": 0,
      "note": "tui_semantic_color_icon_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_table_render_test.py",
      "rc": 0,
      "note": "tui_table_render_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_data_table_render_test.py",
      "rc": 0,
      "note": "tui_data_table_render_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_display_bugfix_test.py",
      "rc": 0,
      "note": "tui_display_bugfix_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tui_hit_click_bugfix_test.py",
      "rc": 0,
      "note": "tui_hit_click_bugfix_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "tui_session_scope_bugfix_test.py",
      "rc": 0,
      "note": "tui_session_scope_bugfix_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_state_bugfix_test.py",
      "rc": 0,
      "note": "tui_state_bugfix_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "render_graphics_test.py",
      "rc": 0,
      "note": "render_graphics_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_code_block_copy_test.py",
      "rc": 0,
      "note": "tui_code_block_copy_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_drag_abort_test.py",
      "rc": 0,
      "note": "tui_drag_abort_test.py 耗时 0.8s（退出码 0）"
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
      "note": "tui_session_isolation_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "tui_native2_exit_interrupt_test.py",
      "rc": 0,
      "note": "tui_native2_exit_interrupt_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_mono_focus_test.py",
      "rc": 0,
      "note": "tui_mono_focus_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_focus_fg_test.py",
      "rc": 0,
      "note": "tui_focus_fg_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "persona_entry_test.py",
      "rc": 0,
      "note": "persona_entry_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "read_file_offset_test.py",
      "rc": 0,
      "note": "read_file_offset_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "tui_settings_binding_test.py",
      "rc": 0,
      "note": "tui_settings_binding_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "tui_settings_audit_test.py",
      "rc": 0,
      "note": "tui_settings_audit_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tui_perf_panel_test.py",
      "rc": 0,
      "note": "tui_perf_panel_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_input_hygiene_test.py",
      "rc": 0,
      "note": "tui_input_hygiene_test.py 耗时 0.3s（退出码 0）"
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
      "note": "platform_concentration_test.py 耗时 8.2s（退出码 0）"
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
      "note": "tui_dialog_contract_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "tui_esc_button_test.py",
      "rc": 0,
      "note": "tui_esc_button_test.py 耗时 4.9s（退出码 0）"
    },
    {
      "suite": "tui_goal_progress_test.py",
      "rc": 0,
      "note": "tui_goal_progress_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_client_contract_test.py",
      "rc": 0,
      "note": "tui_client_contract_test.py 耗时 1.8s（退出码 0）"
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
      "note": "tui_escape_injection_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "optional_deps_test.py",
      "rc": 0,
      "note": "optional_deps_test.py 耗时 4.0s（退出码 0）"
    },
    {
      "suite": "locked_aead_test.py",
      "rc": 0,
      "note": "locked_aead_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "tui_prompt_input_test.py",
      "rc": 0,
      "note": "tui_prompt_input_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "client_transport_test.py",
      "rc": 0,
      "note": "client_transport_test.py 耗时 3.8s（退出码 0）"
    },
    {
      "suite": "render_markdown_test.py",
      "rc": 0,
      "note": "render_markdown_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "config_toml_parse_test.py",
      "rc": 0,
      "note": "config_toml_parse_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "server_asgi_test.py",
      "rc": 0,
      "note": "server_asgi_test.py 耗时 0.7s（退出码 0），含 skip 标记"
    },
    {
      "suite": "client_stream_live_test.py",
      "rc": 0,
      "note": "client_stream_live_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "cli_stream_preview_test.py",
      "rc": 0,
      "note": "cli_stream_preview_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "longterm_memory_test.py",
      "rc": 0,
      "note": "longterm_memory_test.py 耗时 3.1s（退出码 0）"
    },
    {
      "suite": "memory_recall_rank_test.py",
      "rc": 0,
      "note": "memory_recall_rank_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "query_expand_test.py",
      "rc": 0,
      "note": "query_expand_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "memory_graph_test.py",
      "rc": 0,
      "note": "memory_graph_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_progress_test.py",
      "rc": 0,
      "note": "tui_progress_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_hit_geometry_test.py",
      "rc": 0,
      "note": "tui_hit_geometry_test.py 耗时 1.3s（退出码 0）"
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
      "note": "model_cfg_string_shape_test.py 耗时 1.0s（退出码 0）"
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
      "note": "tui_setting_pages_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "settings_wired_toggles_test.py",
      "rc": 0,
      "note": "settings_wired_toggles_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "settings_not_hollow_test.py",
      "rc": 0,
      "note": "settings_not_hollow_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "cloud_tty_regression_test.py",
      "rc": 0,
      "note": "cloud_tty_regression_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "model_state_test.py",
      "rc": 0,
      "note": "model_state_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "model_key_store_test.py",
      "rc": 0,
      "note": "model_key_store_test.py 耗时 2.5s（退出码 0）"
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
      "note": "tui_ui_fixes_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_display_audit.py",
      "rc": 0,
      "note": "tui_display_audit.py 耗时 3.7s（退出码 0）"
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
      "note": "reasoning_guard_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "project_rules_test.py",
      "rc": 0,
      "note": "project_rules_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "event_coverage_test.py",
      "rc": 0,
      "note": "event_coverage_test.py 耗时 0.2s（退出码 0）"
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
      "note": "turn_snapshot_test.py 耗时 4.0s（退出码 0）"
    },
    {
      "suite": "preset_audit_test.py",
      "rc": 0,
      "note": "preset_audit_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "no_new_deps_test.py",
      "rc": 0,
      "note": "no_new_deps_test.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "double_confirm_test.py",
      "rc": 0,
      "note": "double_confirm_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "compact_noise_test.py",
      "rc": 0,
      "note": "compact_noise_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "compact_guard_test.py",
      "rc": 0,
      "note": "compact_guard_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "compaction_stats_test.py",
      "rc": 0,
      "note": "compaction_stats_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "task_checkpoint_test.py",
      "rc": 0,
      "note": "task_checkpoint_test.py 耗时 0.7s（退出码 0）"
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
      "note": "plugin_state_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "batch_task_test.py",
      "rc": 0,
      "note": "batch_task_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "file_diff_guard_test.py",
      "rc": 0,
      "note": "file_diff_guard_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "jobs_persistence_test.py",
      "rc": 0,
      "note": "jobs_persistence_test.py 耗时 8.4s（退出码 0）"
    },
    {
      "suite": "platform_kill_tree_test.py",
      "rc": 0,
      "note": "platform_kill_tree_test.py 耗时 0.8s（退出码 0）"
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
      "note": "mode_runtime_test.py 耗时 4.8s（退出码 0）"
    },
    {
      "suite": "autopilot_test.py",
      "rc": 0,
      "note": "autopilot_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "expert_team_test.py",
      "rc": 0,
      "note": "expert_team_test.py 耗时 1.2s（退出码 0）"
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
      "note": "learning_loop_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "learning_feedback_test.py",
      "rc": 0,
      "note": "learning_feedback_test.py 耗时 3.1s（退出码 0）"
    },
    {
      "suite": "p0_regression_test.py",
      "rc": 0,
      "note": "p0_regression_test.py 耗时 2.6s（退出码 0）"
    },
    {
      "suite": "metering_test.py",
      "rc": 0,
      "note": "metering_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "mode_api_test.py",
      "rc": 0,
      "note": "mode_api_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "engine_lock_test.py",
      "rc": 0,
      "note": "engine_lock_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "root_report_test.py",
      "rc": 0,
      "note": "root_report_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "goal_state_test.py",
      "rc": 0,
      "note": "goal_state_test.py 耗时 0.3s（退出码 0）"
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
      "note": "failure_loop_e2e_test.py 耗时 2.1s（退出码 0）"
    },
    {
      "suite": "atomic_write_test.py",
      "rc": 0,
      "note": "atomic_write_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "host_deps_test.py",
      "rc": 0,
      "note": "host_deps_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "goal_budget_ledger_test.py",
      "rc": 0,
      "note": "goal_budget_ledger_test.py 耗时 3.5s（退出码 0）"
    },
    {
      "suite": "goal_provider_usage_test.py",
      "rc": 0,
      "note": "goal_provider_usage_test.py 耗时 2.7s（退出码 0）"
    },
    {
      "suite": "goal_ledger_cli_test.py",
      "rc": 0,
      "note": "goal_ledger_cli_test.py 耗时 2.8s（退出码 0）"
    },
    {
      "suite": "goal_evidence_sandbox_test.py",
      "rc": 0,
      "note": "goal_evidence_sandbox_test.py 耗时 6.7s（退出码 0）"
    },
    {
      "suite": "goal_web_selfdrive_test.py",
      "rc": 0,
      "note": "goal_web_selfdrive_test.py 耗时 2.8s（退出码 0）"
    },
    {
      "suite": "goal_web_e2e_test.py",
      "rc": 0,
      "note": "goal_web_e2e_test.py 耗时 45.0s（退出码 0）"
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
      "note": "goal_longrun_soak_test.py 耗时 2.8s（退出码 0）"
    },
    {
      "suite": "goal_runlog_verify_test.py",
      "rc": 0,
      "note": "goal_runlog_verify_test.py 耗时 0.8s（退出码 0）"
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
      "note": "goal_chain_anchor_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "goal_anchor_token_test.py",
      "rc": 0,
      "note": "goal_anchor_token_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "goal_selfdrive_helpers_test.py",
      "rc": 0,
      "note": "goal_selfdrive_helpers_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "goal_timeline_test.py",
      "rc": 0,
      "note": "goal_timeline_test.py 耗时 0.3s（退出码 0）"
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
      "note": "goal_heartbeat_stop_test.py 耗时 0.1s（退出码 0）"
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
      "note": "render_shape_robustness_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "open_encoding_guard_test.py",
      "rc": 0,
      "note": "open_encoding_guard_test.py 耗时 20.1s（退出码 0）"
    },
    {
      "suite": "fd_leak_guard_test.py",
      "rc": 0,
      "note": "fd_leak_guard_test.py 耗时 6.4s（退出码 0）"
    },
    {
      "suite": "resource_leak_guard_test.py",
      "rc": 0,
      "note": "resource_leak_guard_test.py 耗时 7.0s（退出码 0）"
    },
    {
      "suite": "subprocess_timeout_guard_test.py",
      "rc": 0,
      "note": "subprocess_timeout_guard_test.py 耗时 5.0s（退出码 0）"
    },
    {
      "suite": "server_concurrency_test.py",
      "rc": 0,
      "note": "server_concurrency_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "adb_discovery_test.py",
      "rc": 0,
      "note": "adb_discovery_test.py 耗时 4.4s（退出码 0）"
    },
    {
      "suite": "atomic_write_guard_test.py",
      "rc": 0,
      "note": "atomic_write_guard_test.py 耗时 6.0s（退出码 0）"
    },
    {
      "suite": "json_read_guard_test.py",
      "rc": 0,
      "note": "json_read_guard_test.py 耗时 7.0s（退出码 0）"
    },
    {
      "suite": "env_parse_guard_test.py",
      "rc": 0,
      "note": "env_parse_guard_test.py 耗时 7.5s（退出码 0）"
    },
    {
      "suite": "run_quick_env_test.py",
      "rc": 0,
      "note": "run_quick_env_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "import_all_modules_test.py",
      "rc": 0,
      "note": "import_all_modules_test.py 耗时 2.5s（退出码 0），含 skip 标记"
    },
    {
      "suite": "selfcheck_report_test.py",
      "rc": 0,
      "note": "selfcheck_report_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "goal_ctrl_c_stop_test.py",
      "rc": 0,
      "note": "goal_ctrl_c_stop_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "goal_ctrlc_wiring_test.py",
      "rc": 0,
      "note": "goal_ctrlc_wiring_test.py 耗时 0.4s（退出码 0）"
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
      "note": "arch_reflexion_test.py 耗时 0.7s（退出码 0）"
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
      "note": "arch_frugal_test.py 耗时 0.7s（退出码 0）"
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
      "note": "arch_catalog_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "self_orchestration_test.py",
      "rc": 0,
      "note": "self_orchestration_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "eval_pn.py",
      "rc": 0,
      "note": "eval_pn.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "protocol_extra_sig_test.py",
      "rc": 0,
      "note": "protocol_extra_sig_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "failure_injection_test.py",
      "rc": 0,
      "note": "failure_injection_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "mcp_orchestrate_test.py",
      "rc": 0,
      "note": "mcp_orchestrate_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "mcp_server_test.py",
      "rc": 0,
      "note": "mcp_server_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "locked_pack_test.py",
      "rc": 0,
      "note": "locked_pack_test.py 耗时 5.6s（退出码 0）"
    },
    {
      "suite": "agents_lang_test.py",
      "rc": 0,
      "note": "agents_lang_test.py 耗时 11.5s（退出码 0）"
    },
    {
      "suite": "agents_lang_tls_test.py",
      "rc": 0,
      "note": "agents_lang_tls_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "agents_lang_reliable_test.py",
      "rc": 0,
      "note": "agents_lang_reliable_test.py 耗时 6.8s（退出码 0）"
    },
    {
      "suite": "agents_lang_caps_test.py",
      "rc": 0,
      "note": "agents_lang_caps_test.py 耗时 2.0s（退出码 0）"
    },
    {
      "suite": "agents_lang_handoff_test.py",
      "rc": 0,
      "note": "agents_lang_handoff_test.py 耗时 14.3s（退出码 0）"
    },
    {
      "suite": "agents_lang_discovery_test.py",
      "rc": 0,
      "note": "agents_lang_discovery_test.py 耗时 10.7s（退出码 0）"
    },
    {
      "suite": "fleet_view_test.py",
      "rc": 0,
      "note": "fleet_view_test.py 耗时 4.0s（退出码 0）"
    },
    {
      "suite": "model_routing_test.py",
      "rc": 0,
      "note": "model_routing_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "tool_schema_lean_test.py",
      "rc": 0,
      "note": "tool_schema_lean_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "config_knobs_test.py",
      "rc": 0,
      "note": "config_knobs_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "llm_retry_test.py",
      "rc": 0,
      "note": "llm_retry_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "llm_stats_test.py",
      "rc": 0,
      "note": "llm_stats_test.py 耗时 0.7s（退出码 0）"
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
      "note": "fleet_degrade_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tool_metrics_test.py",
      "rc": 0,
      "note": "tool_metrics_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tool_seq_timeout_test.py",
      "rc": 0,
      "note": "tool_seq_timeout_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tool_inflight_test.py",
      "rc": 0,
      "note": "tool_inflight_test.py 耗时 1.4s（退出码 0）"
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
      "note": "memory_autorecall_test.py 耗时 2.0s（退出码 0）"
    },
    {
      "suite": "repo_map_test.py",
      "rc": 0,
      "note": "repo_map_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "git_snapshot_test.py",
      "rc": 0,
      "note": "git_snapshot_test.py 耗时 4.1s（退出码 0）"
    },
    {
      "suite": "verify_change_test.py",
      "rc": 0,
      "note": "verify_change_test.py 耗时 6.0s（退出码 0）"
    },
    {
      "suite": "code_symbols_test.py",
      "rc": 0,
      "note": "code_symbols_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "read_symbol_test.py",
      "rc": 0,
      "note": "read_symbol_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "find_symbol_test.py",
      "rc": 0,
      "note": "find_symbol_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "run_single_test_test.py",
      "rc": 0,
      "note": "run_single_test_test.py 耗时 0.6s（退出码 0），含 skip 标记"
    },
    {
      "suite": "review_change_test.py",
      "rc": 0,
      "note": "review_change_test.py 耗时 4.9s（退出码 0）"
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
      "note": "mcp_allowlist_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "mcp_reconnect_test.py",
      "rc": 0,
      "note": "mcp_reconnect_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "mcp_observability_test.py",
      "rc": 0,
      "note": "mcp_observability_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "mcp_resources_test.py",
      "rc": 0,
      "note": "mcp_resources_test.py 耗时 0.5s（退出码 0）"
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
      "note": "mcp_image_save_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "skill_catalog_test.py",
      "rc": 0,
      "note": "skill_catalog_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "git_diff_test.py",
      "rc": 0,
      "note": "git_diff_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "git_log_test.py",
      "rc": 0,
      "note": "git_log_test.py 耗时 8.5s（退出码 0）"
    },
    {
      "suite": "git_blame_test.py",
      "rc": 0,
      "note": "git_blame_test.py 耗时 6.3s（退出码 0）"
    },
    {
      "suite": "git_show_test.py",
      "rc": 0,
      "note": "git_show_test.py 耗时 5.6s（退出码 0）"
    },
    {
      "suite": "mcp_server_requests_test.py",
      "rc": 0,
      "note": "mcp_server_requests_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "budget_status_test.py",
      "rc": 0,
      "note": "budget_status_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "llm_cache_stats_test.py",
      "rc": 0,
      "note": "llm_cache_stats_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "session_search_tool_test.py",
      "rc": 0,
      "note": "session_search_tool_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "session_search_surfaces_test.py",
      "rc": 0,
      "note": "session_search_surfaces_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "session_search_rank_test.py",
      "rc": 0,
      "note": "session_search_rank_test.py 耗时 0.3s（退出码 0）"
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
      "note": "openai_bridge_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "workspace_scoped_sessions_test.py",
      "rc": 0,
      "note": "workspace_scoped_sessions_test.py 耗时 0.3s（退出码 0）"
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
      "note": "tui_dsh_sidebar_test.py 耗时 0.5s（退出码 0）"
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
      "note": "steer_lifecycle_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "vault_cli_test.py",
      "rc": 0,
      "note": "vault_cli_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "vault_aead_test.py",
      "rc": 0,
      "note": "vault_aead_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "trace_cli_test.py",
      "rc": 0,
      "note": "trace_cli_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "audit_cli_test.py",
      "rc": 0,
      "note": "audit_cli_test.py 耗时 98.9s（退出码 0）"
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
      "note": "no_work_gate_test.py 耗时 2.9s（退出码 0）"
    },
    {
      "suite": "token_budget_test.py",
      "rc": 0,
      "note": "token_budget_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "turn_context_test.py",
      "rc": 0,
      "note": "turn_context_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "arch_port_multi_test.py",
      "rc": 0,
      "note": "arch_port_multi_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "sync_rule_extras_test.py",
      "rc": 0,
      "note": "sync_rule_extras_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "health_cross_device_test.py",
      "rc": 0,
      "note": "health_cross_device_test.py 耗时 1.7s（退出码 0）"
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
      "note": "static_scan_guard_test.py 耗时 124.2s（退出码 0）"
    },
    {
      "suite": "code_budget_test.py",
      "rc": 0,
      "note": "code_budget_test.py 耗时 9.8s（退出码 0）"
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
      "note": "cost_digest_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "arch_cli_test.py",
      "rc": 0,
      "note": "arch_cli_test.py 耗时 10.5s（退出码 0）"
    },
    {
      "suite": "subagent_parity_test.py",
      "rc": 0,
      "note": "subagent_parity_test.py 耗时 2.6s（退出码 0）"
    },
    {
      "suite": "subagent_lease_test.py",
      "rc": 0,
      "note": "subagent_lease_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "router_test.py",
      "rc": 0,
      "note": "router_test.py 耗时 0.5s（退出码 0）"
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
      "note": "shell_dialect_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "syntax_test.py",
      "rc": 0,
      "note": "syntax_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "highlight_test.py",
      "rc": 0,
      "note": "highlight_test.py 耗时 0.1s（退出码 0）"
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
      "note": "render_width_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "data_root_test.py",
      "rc": 0,
      "note": "data_root_test.py 耗时 0.6s（退出码 0）"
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
      "note": "proactive_channel_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "proactive_outbox_api_test.py",
      "rc": 0,
      "note": "proactive_outbox_api_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "proactive_webhook_test.py",
      "rc": 0,
      "note": "proactive_webhook_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "proactive_stats_test.py",
      "rc": 0,
      "note": "proactive_stats_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "proactive_decisions_test.py",
      "rc": 0,
      "note": "proactive_decisions_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "sqlite_conn_test.py",
      "rc": 0,
      "note": "sqlite_conn_test.py 耗时 0.5s（退出码 0）"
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
      "note": "session_search_test.py 耗时 0.5s（退出码 0）"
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
      "note": "wal_checkpoint_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "logger_handle_test.py",
      "rc": 0,
      "note": "logger_handle_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "models_catalog_once_test.py",
      "rc": 0,
      "note": "models_catalog_once_test.py 耗时 0.3s（退出码 0）"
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
      "note": "token_meta_test.py 耗时 4.2s（退出码 0）"
    },
    {
      "suite": "test_tui_monitor.py",
      "rc": 0,
      "note": "test_tui_monitor.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "test_task_graph.py",
      "rc": 0,
      "note": "test_task_graph.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "test_event_bus.py",
      "rc": 0,
      "note": "test_event_bus.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "test_core_contract.py",
      "rc": 0,
      "note": "test_core_contract.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "test_superagent_runtime.py",
      "rc": 0,
      "note": "test_superagent_runtime.py 耗时 10.0s（退出码 0）"
    },
    {
      "suite": "superagent_tui_test.py",
      "rc": 0,
      "note": "superagent_tui_test.py 耗时 1.6s（退出码 0）"
    },
    {
      "suite": "superagent_quit_stop_test.py",
      "rc": 0,
      "note": "superagent_quit_stop_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "test_session_manager.py",
      "rc": 0,
      "note": "test_session_manager.py 耗时 4.7s（退出码 0）"
    },
    {
      "suite": "concurrency_soak_test.py",
      "rc": 0,
      "note": "concurrency_soak_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "test_superagent_http.py",
      "rc": 0,
      "note": "test_superagent_http.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "task_honesty_test.py",
      "rc": 0,
      "note": "task_honesty_test.py 耗时 5.2s（退出码 0）"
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
      "note": "tools_mobile_honesty_test.py 耗时 4.6s（退出码 0）"
    },
    {
      "suite": "tools_security_honesty_test.py",
      "rc": 0,
      "note": "tools_security_honesty_test.py 耗时 0.5s（退出码 0）"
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
      "note": "config_tools_redaction_test.py 耗时 11.1s（退出码 0）"
    },
    {
      "suite": "permission_matrix_test.py",
      "rc": 0,
      "note": "permission_matrix_test.py 耗时 0.4s（退出码 0）"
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
      "note": "orphan_modules_test.py 耗时 5.7s（退出码 0）"
    },
    {
      "suite": "tool_risk_coverage_test.py",
      "rc": 0,
      "note": "tool_risk_coverage_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "truncation_single_source_test.py",
      "rc": 0,
      "note": "truncation_single_source_test.py 耗时 0.4s（退出码 0）"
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
      "note": "subagent_registry_test.py 耗时 2.9s（退出码 0）"
    },
    {
      "suite": "redaction_test.py",
      "rc": 0,
      "note": "redaction_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "storage_consistency_test.py",
      "rc": 0,
      "note": "storage_consistency_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "memory_schema_test.py",
      "rc": 0,
      "note": "memory_schema_test.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "team_board_test.py",
      "rc": 0,
      "note": "team_board_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "layering_test.py",
      "rc": 0,
      "note": "layering_test.py 耗时 5.7s（退出码 0）"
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
      "note": "sidebar_toggle_test.py 耗时 0.5s（退出码 0）"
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
      "note": "tui_ask_draft_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "cli_subcommands_test.py",
      "rc": 0,
      "note": "cli_subcommands_test.py 耗时 13.1s（退出码 0）"
    },
    {
      "suite": "cli_help_snapshot_test.py",
      "rc": 0,
      "note": "cli_help_snapshot_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "data_backup_test.py",
      "rc": 0,
      "note": "data_backup_test.py 耗时 6.2s（退出码 0）"
    },
    {
      "suite": "autonomy_limits_test.py",
      "rc": 0,
      "note": "autonomy_limits_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "session_handoff_e2e_test.py",
      "rc": 0,
      "note": "session_handoff_e2e_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "inflight_tool_checkpoint_test.py",
      "rc": 0,
      "note": "inflight_tool_checkpoint_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "handoff_security_test.py",
      "rc": 0,
      "note": "handoff_security_test.py 耗时 1.0s（退出码 0）"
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
      "note": "win_tools_p0_test.py 耗时 8.8s（退出码 0）"
    },
    {
      "suite": "budget_forecast_test.py",
      "rc": 0,
      "note": "budget_forecast_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "check_launchers_test.py",
      "rc": 0,
      "note": "check_launchers_test.py 耗时 2.0s（退出码 0）"
    },
    {
      "suite": "context_budget_trim_test.py",
      "rc": 0,
      "note": "context_budget_trim_test.py 耗时 109.8s（退出码 0）"
    },
    {
      "suite": "eval_capability_split_test.py",
      "rc": 0,
      "note": "eval_capability_split_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "graphics_frame_test.py",
      "rc": 0,
      "note": "graphics_frame_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "handoff_context_test.py",
      "rc": 0,
      "note": "handoff_context_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "lessons_test.py",
      "rc": 0,
      "note": "lessons_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "peer_router_test.py",
      "rc": 0,
      "note": "peer_router_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "resume_e2e_test.py",
      "rc": 0,
      "note": "resume_e2e_test.py 耗时 5.8s（退出码 0）"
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
      "note": "trace_test.py 耗时 5.2s（退出码 0）"
    },
    {
      "suite": "triggers_test.py",
      "rc": 0,
      "note": "triggers_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_input_multiline_test.py",
      "rc": 0,
      "note": "tui_input_multiline_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_monitor_v2_test.py",
      "rc": 0,
      "note": "tui_monitor_v2_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "turn_budget_test.py",
      "rc": 0,
      "note": "turn_budget_test.py 耗时 4.2s（退出码 0）"
    },
    {
      "suite": "ui_zero_width_test.py",
      "rc": 0,
      "note": "ui_zero_width_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "agent_router_test.py",
      "rc": 0,
      "note": "agent_router_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "approval_memory_test.py",
      "rc": 0,
      "note": "approval_memory_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "approval_test.py",
      "rc": 0,
      "note": "approval_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "approval_ticket_test.py",
      "rc": 0,
      "note": "approval_ticket_test.py 耗时 0.5s（退出码 0）"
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
      "note": "capability_matrix_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "capability_negotiation_test.py",
      "rc": 0,
      "note": "capability_negotiation_test.py 耗时 0.4s（退出码 0）"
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
      "note": "event_journal_test.py 耗时 0.7s（退出码 0）"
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
      "note": "fuzzy_suggest_test.py 耗时 0.5s（退出码 0）"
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
      "note": "handoff_protocol_test.py 耗时 1.4s（退出码 0）"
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
      "note": "lesson_index_test.py 耗时 0.6s（退出码 0）"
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
      "note": "path_sandbox_test.py 耗时 0.4s（退出码 0）"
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
      "note": "process_probe_test.py 耗时 0.6s（退出码 0）"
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
      "note": "rollback_plan_test.py 耗时 0.3s（退出码 0）"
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
      "note": "session_grid_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "session_index_test.py",
      "rc": 0,
      "note": "session_index_test.py 耗时 5.5s（退出码 0）"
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
      "note": "time_budget_slicer_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tool_registry_v2_test.py",
      "rc": 0,
      "note": "tool_registry_v2_test.py 耗时 1.1s（退出码 0）"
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
      "note": "tui_quantize_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_supervisor_test.py",
      "rc": 0,
      "note": "tui_supervisor_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_tool_badge_test.py",
      "rc": 0,
      "note": "tui_tool_badge_test.py 耗时 0.7s（退出码 0）"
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
      "note": "device_clock_test.py 耗时 0.2s（退出码 0）"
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
      "note": "session_manager_test.py 耗时 1.0s（退出码 0）"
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
      "suite": "config_provider_empty_test.py",
      "rc": 0,
      "note": "config_provider_empty_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "handoff_transport_test.py",
      "rc": 0,
      "note": "handoff_transport_test.py 耗时 2.4s（退出码 0）"
    },
    {
      "suite": "i18n_glossary_test.py",
      "rc": 0,
      "note": "i18n_glossary_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "i18n_parity_test.py",
      "rc": 0,
      "note": "i18n_parity_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "i18n_zh_simplified_test.py",
      "rc": 0,
      "note": "i18n_zh_simplified_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "i18n_keyref_test.py",
      "rc": 0,
      "note": "i18n_keyref_test.py 耗时 10.9s（退出码 0）"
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
      "note": "tools_routes_v2_test.py 耗时 0.2s（退出码 0）"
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
      "note": "tui_dialog_width_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_dirty_test.py",
      "rc": 0,
      "note": "tui_dirty_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_drag_release_lost_test.py",
      "rc": 0,
      "note": "tui_drag_release_lost_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_focus_test.py",
      "rc": 0,
      "note": "tui_focus_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_mouse_release_test.py",
      "rc": 0,
      "note": "tui_mouse_release_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "tui_perf_bench_test.py",
      "rc": 0,
      "note": "tui_perf_bench_test.py 耗时 8.5s（退出码 0）"
    },
    {
      "suite": "tui_selection_invariant_test.py",
      "rc": 0,
      "note": "tui_selection_invariant_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_solid_capsule_test.py",
      "rc": 0,
      "note": "tui_solid_capsule_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_table_v2_test.py",
      "rc": 0,
      "note": "tui_table_v2_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_viewport_test.py",
      "rc": 0,
      "note": "tui_viewport_test.py 耗时 0.5s（退出码 0）"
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
      "note": "ui_toolmap_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "width_single_source_test.py",
      "rc": 0,
      "note": "width_single_source_test.py 耗时 7.5s（退出码 0）"
    }
  ],
  "offline": false,
  "timeout": 120.0
}
############ 有测试失败 ############

```