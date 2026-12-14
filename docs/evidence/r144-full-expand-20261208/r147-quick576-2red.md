# R147 后 QUICK 576：574 过 / 2 红

> 原日志：`r147-quick576-2red.log`；SHA256：`8ACC31FC1660D8A4ACB2BB22FC97CC2BEA9B5F5615D63C169A3CAE024B2F9738`。
> 不设置 XLLY_DATA，使用便携根配置；未加 --strict/--offline，未含 --full。
> 红：check_launchers_test（0.46.0 未提交版本位 vs 根文档 0.45.2）、tool_scheduler_test（append_file caution vs 旧 critical 断言）。

```text
[*] 解释器：C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe
[*] 测试根：C:\xlly\xlly-portable\xlly-harness
[*] 临时根：C:\xlly\xlly-portable\runtime\tmp（已强制注入 TMPDIR/TEMP/TMP）
[*] 共 576 个套件（快组）（单套件超时 120 s）
[*] adb = C:\xlly\xlly-portable\runtime\platform-tools\adb.exe（自动发现，已注入子进程 ADB/PATH）

############ smoke_test.py ############
[门禁·观察] smoke_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-smoke-token-r472lnkv  ino=3659174698182997
smoke_test.py 耗时 1.0s（退出码 0）

############ manifest_test.py ############
manifest_test.py 耗时 2.7s（退出码 0）

############ ai_docs_test.py ############
ai_docs_test.py 耗时 15.5s（退出码 0）

############ session_autoname_test.py ############
session_autoname_test.py 耗时 0.4s（退出码 0）

############ sync_all_test.py ############
sync_all_test.py 耗时 0.3s（退出码 0）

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
    [+] [dir] root-tmp:xlly-taskresult-ia3w5k50  ino=4785074605025622
agents_lang_task_result_test.py 耗时 0.4s（退出码 0）

############ secret_perm_test.py ############
secret_perm_test.py 耗时 0.3s（退出码 0）

############ cli_command_registry_test.py ############
cli_command_registry_test.py 耗时 0.7s（退出码 0）

############ block_audit.py ############
block_audit.py 耗时 0.3s（退出码 0）

############ behavior_test.py ############
behavior_test.py 耗时 18.0s（退出码 0）

############ args_validation_test.py ############
args_validation_test.py 耗时 0.7s（退出码 0）

############ turn_admission_test.py ############
turn_admission_test.py 耗时 2.1s（退出码 0）

############ tool_cache_test.py ############
tool_cache_test.py 耗时 0.7s（退出码 0）

############ proactive_test.py ############
proactive_test.py 耗时 0.8s（退出码 0）

############ context_importance_test.py ############
context_importance_test.py 耗时 0.1s（退出码 0）

############ context_budget_test.py ############
context_budget_test.py 耗时 0.7s（退出码 0）

############ ctxcache_test.py ############
ctxcache_test.py 耗时 1.1s（退出码 0）

############ context_layers_test.py ############
context_layers_test.py 耗时 0.8s（退出码 0）

############ resume_journal_test.py ############
resume_journal_test.py 耗时 0.5s（退出码 0）

############ resume_prompt_test.py ############
resume_prompt_test.py 耗时 0.3s（退出码 0）

############ step_journal_test.py ############
step_journal_test.py 耗时 0.4s（退出码 0）

############ resume_inject_test.py ############
resume_inject_test.py 耗时 0.5s（退出码 0）

############ watchdog_test.py ############
[门禁·观察] watchdog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-wd-1433xsso  ino=17169973580294496
watchdog_test.py 耗时 0.8s（退出码 0）

############ scheduler_async_test.py ############
scheduler_async_test.py 耗时 3.1s（退出码 0）

############ restart_chain_test.py ############
restart_chain_test.py 耗时 0.6s（退出码 0）

############ api_robustness_test.py ############
api_robustness_test.py 耗时 0.2s（退出码 0）

############ server_security_test.py ############
[门禁·观察] server_security_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_sec_test_f7l_1oe5  ino=57420895249918305
    [+] [dir] root-tmp:xlly_static_mime_c9_vvno4  ino=1688849861208424
server_security_test.py 耗时 4.5s（退出码 0）

############ rate_limit_localhost_test.py ############
[门禁·观察] rate_limit_localhost_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rl_enforce_28pvmcke  ino=844424931076518
    [+] [dir] root-tmp:xlly_rl_exempt_ri254ky5  ino=1407374884497802
rate_limit_localhost_test.py 耗时 3.5s（退出码 0）

############ rate_limit_lan_test.py ############
rate_limit_lan_test.py 耗时 0.4s（退出码 0）

############ web_config_set_test.py ############
web_config_set_test.py 耗时 0.1s（退出码 0）

############ git_diff_route_test.py ############
[门禁·观察] git_diff_route_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-gitdiff-z4oirkyo  ino=844424931076547
git_diff_route_test.py 耗时 1.7s（退出码 0）

############ server_i18n_guard_test.py ############
server_i18n_guard_test.py 耗时 0.4s（退出码 0）

############ session_truth_test.py ############
[门禁·观察] session_truth_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesstruth-fqub0m4p  ino=1125899907787206
session_truth_test.py 耗时 1.2s（退出码 0）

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
eval_harness_test.py 耗时 0.5s（退出码 0）

############ eval_proactive_gate_test.py ############
eval_proactive_gate_test.py 耗时 1.5s（退出码 0）

############ eval_memory_recall_test.py ############
[门禁·观察] eval_memory_recall_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-emem-k0sjupxe  ino=5348024558432323
eval_memory_recall_test.py 耗时 1.8s（退出码 0）

############ eval_baseline_test.py ############
eval_baseline_test.py 耗时 2.5s（退出码 0）

############ eval_last_api_test.py ############
eval_last_api_test.py 耗时 0.7s（退出码 0）

############ eval_run_api_test.py ############
eval_run_api_test.py 耗时 2.5s（退出码 0）

############ eval_gate_test.py ############
[门禁·观察] eval_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-egate-xb3p_l05  ino=24206847998061039
eval_gate_test.py 耗时 0.5s（退出码 0）

############ self_eval_gate_test.py ############
self_eval_gate_test.py 耗时 0.4s（退出码 0）

############ eval_compact_quality_test.py ############
eval_compact_quality_test.py 耗时 1.0s（退出码 0）

############ memory_noise_filter_test.py ############
memory_noise_filter_test.py 耗时 0.1s（退出码 0）

############ memory_layer_hint_test.py ############
[门禁·观察] memory_layer_hint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lhint-sta4ijdj  ino=9288674232396275
memory_layer_hint_test.py 耗时 1.5s（退出码 0）

############ memory_audit_test.py ############
[门禁·观察] memory_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memau-a2gxylko  ino=8725724278974968
memory_audit_test.py 耗时 1.0s（退出码 0）

############ memory_remediate_test.py ############
[门禁·观察] memory_remediate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mrem-bh49by7y  ino=3096224744761858
memory_remediate_test.py 耗时 1.2s（退出码 0）

############ memory_graph_api_test.py ############
memory_graph_api_test.py 耗时 1.0s（退出码 0）

############ cli_slash_sessions_test.py ############
cli_slash_sessions_test.py 耗时 0.2s（退出码 0）

############ launcher_cli_test.py ############
launcher_cli_test.py 耗时 4.4s（退出码 0）

############ launcher_menu_standard_test.py ############
launcher_menu_standard_test.py 耗时 0.0s（退出码 0）

############ model_switch_test.py ############
[门禁·观察] model_switch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mswitch-ivghoobo  ino=1970324837919244
model_switch_test.py 耗时 8.6s（退出码 0）

############ cli_help_surface_test.py ############
cli_help_surface_test.py 耗时 0.2s（退出码 0）

############ tui_render_test.py ############
tui_render_test.py 耗时 1.3s（退出码 0）

############ tui_app_test.py ############
[门禁·观察] tui_app_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-exp-maa35de6  ino=844424931076642
    [+] [dir] root-tmp:xlly-fav-yfn9gowv  ino=844424931076647
    [+] [dir] root-tmp:xlly-hist-j5hvkcc4  ino=844424931076648
    [+] [dir] root-tmp:xlly-img-0_s776lh  ino=562949954365995
    [+] [dir] root-tmp:xlly-init-rnvojhph  ino=562949954365989
tui_app_test.py 耗时 24.6s（退出码 0）

############ tui_tool_flood_test.py ############
tui_tool_flood_test.py 耗时 0.9s（退出码 0）

############ tui_semantic_color_icon_test.py ############
tui_semantic_color_icon_test.py 耗时 0.7s（退出码 0）

############ tui_table_render_test.py ############
tui_table_render_test.py 耗时 0.4s（退出码 0）

############ tui_data_table_render_test.py ############
tui_data_table_render_test.py 耗时 0.6s（退出码 0）

############ tui_display_bugfix_test.py ############
tui_display_bugfix_test.py 耗时 0.9s（退出码 0）

############ tui_hit_click_bugfix_test.py ############
[门禁·观察] tui_hit_click_bugfix_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_click_urw4plb3  ino=2251799814629934
tui_hit_click_bugfix_test.py 耗时 2.3s（退出码 0）

############ tui_session_scope_bugfix_test.py ############
tui_session_scope_bugfix_test.py 耗时 0.6s（退出码 0）

############ tui_state_bugfix_test.py ############
tui_state_bugfix_test.py 耗时 0.6s（退出码 0）

############ render_graphics_test.py ############
render_graphics_test.py 耗时 0.5s（退出码 0）

############ tui_code_block_copy_test.py ############
tui_code_block_copy_test.py 耗时 0.8s（退出码 0）

############ tui_drag_abort_test.py ############
tui_drag_abort_test.py 耗时 1.0s（退出码 0）

############ tui_copy_clean_source_test.py ############
tui_copy_clean_source_test.py 耗时 0.7s（退出码 0）

############ tui_copy_osc52_test.py ############
tui_copy_osc52_test.py 耗时 0.5s（退出码 0）

############ tui_session_isolation_test.py ############
tui_session_isolation_test.py 耗时 1.2s（退出码 0）

############ tui_native2_exit_interrupt_test.py ############
[门禁·观察] tui_native2_exit_interrupt_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tui2-exit-pgggfls2  ino=2533274791340595
tui_native2_exit_interrupt_test.py 耗时 0.3s（退出码 0）

############ tui_mono_focus_test.py ############
tui_mono_focus_test.py 耗时 0.4s（退出码 0）

############ tui_focus_fg_test.py ############
tui_focus_fg_test.py 耗时 0.4s（退出码 0）

############ persona_entry_test.py ############
persona_entry_test.py 耗时 0.3s（退出码 0）

############ read_file_offset_test.py ############
read_file_offset_test.py 耗时 0.8s（退出码 0）

############ tui_settings_binding_test.py ############
tui_settings_binding_test.py 耗时 2.2s（退出码 0）

############ tui_settings_audit_test.py ############
tui_settings_audit_test.py 耗时 0.9s（退出码 0）

############ tui_perf_panel_test.py ############
[门禁·观察] tui_perf_panel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tuiperf-yyf7iha_  ino=5066549581736503
tui_perf_panel_test.py 耗时 0.4s（退出码 0）

############ tui_input_hygiene_test.py ############
tui_input_hygiene_test.py 耗时 0.4s（退出码 0）

############ tui_color_mode_test.py ############
tui_color_mode_test.py 耗时 0.1s（退出码 0）

############ tui_palette_test.py ############
tui_palette_test.py 耗时 0.2s（退出码 0）

############ tui_render_bind_test.py ############
tui_render_bind_test.py 耗时 1.1s（退出码 0）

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
platform_concentration_test.py 耗时 8.8s（退出码 0）

############ platform_capabilities_test.py ############
platform_capabilities_test.py 耗时 0.3s（退出码 0）

############ tui_terminal_matrix_test.py ############
tui_terminal_matrix_test.py 耗时 0.2s（退出码 0）

############ tui_dialog_contract_test.py ############
tui_dialog_contract_test.py 耗时 1.5s（退出码 0）

############ tui_esc_button_test.py ############
tui_esc_button_test.py 耗时 4.5s（退出码 0）

############ tui_goal_progress_test.py ############
tui_goal_progress_test.py 耗时 0.8s（退出码 0）

############ tui_client_contract_test.py ############
tui_client_contract_test.py 耗时 1.8s（退出码 0）

############ tui_module_split_test.py ############
tui_module_split_test.py 耗时 0.5s（退出码 0）

############ tui_footer_anchor_test.py ############
tui_footer_anchor_test.py 耗时 1.1s（退出码 0）

############ tui_escape_injection_test.py ############
tui_escape_injection_test.py 耗时 1.3s（退出码 0）

############ optional_deps_test.py ############
optional_deps_test.py 耗时 3.8s（退出码 0）

############ locked_aead_test.py ############
[门禁·观察] locked_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaead-91wmyro1  ino=2533274791340606
locked_aead_test.py 耗时 2.3s（退出码 0）

############ tui_prompt_input_test.py ############
[门禁·观察] tui_prompt_input_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_prompt_input_gypjn7ex  ino=844424931076675
    [+] [dir] root-tmp:xlly_prompt_input_lycu9xtn  ino=844424931076679
    [+] [dir] root-tmp:xlly_prompt_input_za_588dp  ino=1688849861208639
tui_prompt_input_test.py 耗时 0.7s（退出码 0）

############ client_transport_test.py ############
client_transport_test.py 耗时 3.9s（退出码 0）

############ render_markdown_test.py ############
render_markdown_test.py 耗时 0.4s（退出码 0）

############ config_toml_parse_test.py ############
config_toml_parse_test.py 耗时 0.3s（退出码 0）

############ server_asgi_test.py ############
server_asgi_test.py 耗时 0.8s（退出码 0），含 skip 标记

############ client_stream_live_test.py ############
client_stream_live_test.py 耗时 1.8s（退出码 0）

############ cli_stream_preview_test.py ############
cli_stream_preview_test.py 耗时 0.4s（退出码 0）

############ longterm_memory_test.py ############
[门禁·观察] longterm_memory_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ltmem-lm2i3a_8  ino=1688849861208648
longterm_memory_test.py 耗时 3.3s（退出码 0）

############ memory_recall_rank_test.py ############
[门禁·观察] memory_recall_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memrank-je_qu2xu  ino=1407374884497998
memory_recall_rank_test.py 耗时 0.6s（退出码 0）

############ query_expand_test.py ############
[门禁·观察] query_expand_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-qexp-qpoaedzi  ino=1407374884498003
query_expand_test.py 耗时 0.5s（退出码 0）

############ memory_graph_test.py ############
memory_graph_test.py 耗时 0.4s（退出码 0）

############ tui_progress_test.py ############
[门禁·观察] tui_progress_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progress-8yfsydlg  ino=3659174698183259
tui_progress_test.py 耗时 0.8s（退出码 0）

############ tui_hit_geometry_test.py ############
[门禁·观察] tui_hit_geometry_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_geo_vt4klxz7  ino=844424931076707
tui_hit_geometry_test.py 耗时 1.3s（退出码 0）

############ tui_click_dispatch_test.py ############
tui_click_dispatch_test.py 耗时 1.0s（退出码 0）

############ tui_turn_visibility_test.py ############
[门禁·观察] tui_turn_visibility_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_turn_status_7x70c0t9  ino=844424931076711
tui_turn_visibility_test.py 耗时 0.8s（退出码 0）

############ tui_glyph_encoding_test.py ############
[门禁·观察] tui_glyph_encoding_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_glyph_enc_dwu1pmgh  ino=844424931076716
tui_glyph_encoding_test.py 耗时 0.7s（退出码 0）

############ model_add_page_test.py ############
[门禁·观察] model_add_page_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-addmodel-vpph4czb  ino=844424931076720
    [+] [dir] root-tmp:xlly-mkey-ak8g7756  ino=562949954366068
model_add_page_test.py 耗时 1.1s（退出码 0）

############ model_cfg_string_shape_test.py ############
[门禁·观察] model_cfg_string_shape_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgshape-ktqyqbnp  ino=1407374884498038
    [+] [dir] root-tmp:xlly-mkey-sr7b4k_f  ino=562949954366074
model_cfg_string_shape_test.py 耗时 0.8s（退出码 0）

############ config_write_guard_test.py ############
[门禁·观察] config_write_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-q784owsi  ino=562949954366080
    [+] [dir] root-tmp:xlly-writeguard-9k1962dq  ino=1407374884498044
config_write_guard_test.py 耗时 1.3s（退出码 0）

############ web_providers_test.py ############
[门禁·观察] web_providers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-webprov-9jqp_pkz  ino=844424931076741
web_providers_test.py 耗时 2.5s（退出码 0）

############ tui_setting_pages_test.py ############
tui_setting_pages_test.py 耗时 1.5s（退出码 0）

############ settings_wired_toggles_test.py ############
settings_wired_toggles_test.py 耗时 0.7s（退出码 0）

############ settings_not_hollow_test.py ############
settings_not_hollow_test.py 耗时 0.3s（退出码 0）

############ cloud_tty_regression_test.py ############
cloud_tty_regression_test.py 耗时 0.5s（退出码 0）

############ model_state_test.py ############
model_state_test.py 耗时 0.2s（退出码 0）

############ model_key_store_test.py ############
[门禁·观察] model_key_store_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-kt0lpcr_  ino=844424931076747
model_key_store_test.py 耗时 2.4s（退出码 0）

############ tui_depth_test.py ############
tui_depth_test.py 耗时 0.4s（退出码 0）

############ tui_mode_display_test.py ############
tui_mode_display_test.py 耗时 0.6s（退出码 0）

############ tui_auto_session_test.py ############
tui_auto_session_test.py 耗时 0.8s（退出码 0）

############ tui_block_width_test.py ############
tui_block_width_test.py 耗时 0.4s（退出码 0）

############ tui_ui_fixes_test.py ############
tui_ui_fixes_test.py 耗时 1.2s（退出码 0）

############ tui_display_audit.py ############
tui_display_audit.py 耗时 3.9s（退出码 0）

############ tui_menu_audit.py ############
tui_menu_audit.py 耗时 7.0s（退出码 0）

############ tui_button_audit.py ############
tui_button_audit.py 耗时 1.7s（退出码 0）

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
    [+] [dir] root-tmp:xllycors-e59oglam  ino=1688849861203876
cors_allow_test.py 耗时 0.4s（退出码 0）

############ shell_auto_test.py ############
shell_auto_test.py 耗时 6.5s（退出码 0）

############ wrap_guard_test.py ############
wrap_guard_test.py 耗时 0.1s（退出码 0）

############ reasoning_guard_test.py ############
reasoning_guard_test.py 耗时 0.2s（退出码 0）

############ project_rules_test.py ############
project_rules_test.py 耗时 0.5s（退出码 0）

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
search_test.py 耗时 0.1s（退出码 0）

############ turn_snapshot_test.py ############
turn_snapshot_test.py 耗时 4.0s（退出码 0）

############ preset_audit_test.py ############
[门禁·观察] preset_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bom_fqfpnl_o  ino=3940649674893976
preset_audit_test.py 耗时 0.9s（退出码 0）

############ no_new_deps_test.py ############
no_new_deps_test.py 耗时 4.4s（退出码 0）

############ double_confirm_test.py ############
double_confirm_test.py 耗时 0.1s（退出码 0）

############ compact_noise_test.py ############
compact_noise_test.py 耗时 0.7s（退出码 0）

############ compact_guard_test.py ############
[门禁·观察] compact_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cguard-otv6xg3m  ino=1688849861208732
compact_guard_test.py 耗时 0.2s（退出码 0）

############ compaction_stats_test.py ############
[门禁·观察] compaction_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cstat-p1f9gz7t  ino=1688849861208739
compaction_stats_test.py 耗时 0.6s（退出码 0）

############ task_checkpoint_test.py ############
task_checkpoint_test.py 耗时 0.9s（退出码 0）

############ ckg_offline_test.py ############
ckg_offline_test.py 耗时 1.0s（退出码 0）

############ offline_guard_test.py ############
offline_guard_test.py 耗时 0.5s（退出码 0）

############ plugin_state_test.py ############
plugin_state_test.py 耗时 0.3s（退出码 0）

############ batch_task_test.py ############
batch_task_test.py 耗时 0.9s（退出码 0）

############ file_diff_guard_test.py ############
file_diff_guard_test.py 耗时 0.7s（退出码 0）

############ jobs_persistence_test.py ############
jobs_persistence_test.py 耗时 6.0s（退出码 0）

############ platform_kill_tree_test.py ############
platform_kill_tree_test.py 耗时 0.8s（退出码 0）

############ log_redact_test.py ############
log_redact_test.py 耗时 0.2s（退出码 0）

############ shell_quote_test.py ############
shell_quote_test.py 耗时 0.5s（退出码 0）

############ ckg_inject_test.py ############
ckg_inject_test.py 耗时 0.3s（退出码 0）

############ mode_runtime_test.py ############
[门禁·观察] mode_runtime_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mode_runtime_hawthylm  ino=6473924465289898
mode_runtime_test.py 耗时 4.7s（退出码 0）

############ autopilot_test.py ############
[门禁·观察] autopilot_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autopilot_test_ba1nty6c  ino=7318349395421882
autopilot_test.py 耗时 1.9s（退出码 0）

############ expert_team_test.py ############
[门禁·观察] expert_team_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_team_test_mbnihnv2  ino=1688849861208799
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
    [+] [dir] root-tmp:xlly_learning_test_0r8wuf5f  ino=3377699721472747
learning_loop_test.py 耗时 0.7s（退出码 0）

############ learning_feedback_test.py ############
[门禁·观察] learning_feedback_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_learn2_test_db66au3y  ino=1125899907787524
learning_feedback_test.py 耗时 3.2s（退出码 0）

############ p0_regression_test.py ############
[门禁·观察] p0_regression_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_p0_test_hxru5po5  ino=2533274791340813
p0_regression_test.py 耗时 2.9s（退出码 0）

############ metering_test.py ############
[门禁·观察] metering_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_meter_test_dmx3eni8  ino=1688849861208873
metering_test.py 耗时 1.8s（退出码 0）

############ mode_api_test.py ############
[门禁·观察] mode_api_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modeapi_test_8h3ea_6k  ino=1688849861208892
mode_api_test.py 耗时 0.8s（退出码 0）

############ engine_lock_test.py ############
[门禁·观察] engine_lock_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lock_test_z25_5k0x  ino=1125899907787604
engine_lock_test.py 耗时 0.9s（退出码 0）

############ root_report_test.py ############
[门禁·观察] root_report_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_fake_home_sp_mdt3k  ino=562949954366313
    [+] [dir] root-tmp:xlly_root_test_izzygjti  ino=1125899907787621
root_report_test.py 耗时 0.1s（退出码 0）

############ goal_state_test.py ############
[门禁·观察] goal_state_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_gstate_test_o00qc9ef  ino=844424931076974
goal_state_test.py 耗时 0.4s（退出码 0）

############ upgrade_v0281_test.py ############
upgrade_v0281_test.py 耗时 1.8s（退出码 0）

############ learning_sink_test.py ############
learning_sink_test.py 耗时 0.4s（退出码 0）

############ failure_loop_e2e_test.py ############
[门禁·观察] failure_loop_e2e_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_e2e_learn_4macviga  ino=1125899907787641
failure_loop_e2e_test.py 耗时 1.9s（退出码 0）

############ atomic_write_test.py ############
[门禁·观察] atomic_write_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomic_ws_kawv87f1  ino=1407374884498307
atomic_write_test.py 耗时 0.3s（退出码 0）

############ host_deps_test.py ############
host_deps_test.py 耗时 2.3s（退出码 0）

############ goal_budget_ledger_test.py ############
[门禁·观察] goal_budget_ledger_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_ledger_xak8ardn  ino=1407374884498320
goal_budget_ledger_test.py 耗时 3.7s（退出码 0）

############ goal_provider_usage_test.py ############
[门禁·观察] goal_provider_usage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_provider_xqc9p1_v  ino=2814749768051611
goal_provider_usage_test.py 耗时 3.4s（退出码 0）

############ goal_ledger_cli_test.py ############
[门禁·观察] goal_ledger_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_cli_fsinsau_  ino=1407374884498395
goal_ledger_cli_test.py 耗时 3.1s（退出码 0）

############ goal_evidence_sandbox_test.py ############
[门禁·观察] goal_evidence_sandbox_test.py 临时根新增 12 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ev_rh85y1ia  ino=562949954366516
    [+] [dir] root-tmp:xlly_evroot_4ivupoeh  ino=562949954366525
    [+] [dir] root-tmp:xlly_goal_ev_test__gvz9l0r  ino=1688849861209084
    [+] [dir] root-tmp:xlly_out_f5wh9ijc  ino=844424931077159
    [+] [dir] root-tmp:xlly_sb2_i0jh9w7n  ino=562949954366508
    [+] [dir] root-tmp:xlly_sb3_rrkcxih6  ino=562949954366510
    [+] [dir] root-tmp:xlly_sb_8xj2ptie  ino=562949954366500
    [+] [dir] root-tmp:xlly_sbwire_6sd7r79j  ino=1125899907787834
    [+] [dir] root-tmp:xlly_sd_ev_rrnrx7sz  ino=562949954366560
    [+] [dir] root-tmp:xlly_sd_strict_81o6ub3a  ino=844424931077240
    [+] [dir] root-tmp:xlly_sd_t14_70dzc4r8  ino=562949954366530
    [+] [dir] root-tmp:xlly_sd_t18_u5uhe8h_  ino=1688849861209243
goal_evidence_sandbox_test.py 耗时 7.7s（退出码 0）

############ goal_web_selfdrive_test.py ############
[门禁·观察] goal_web_selfdrive_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_websd_test_7hppmq0r  ino=1125899907787972
goal_web_selfdrive_test.py 耗时 3.0s（退出码 0）

############ goal_web_e2e_test.py ############
[门禁·观察] goal_web_e2e_test.py 临时根新增 1 项（其中同名重建 1）
    [~] [file] root-tmp:xlly_e2e_server.log  ino=562949954366715
goal_web_e2e_test.py 耗时 45.5s（退出码 0）

############ goal_selfdrive_faults_test.py ############
[门禁·观察] goal_selfdrive_faults_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_faults_et9vtt3k  ino=2814749768047115
goal_selfdrive_faults_test.py 耗时 2.8s（退出码 0）

############ goal_contract_doc_test.py ############
goal_contract_doc_test.py 耗时 0.2s（退出码 0）

############ goal_longrun_soak_test.py ############
[门禁·观察] goal_longrun_soak_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_soak_2vaknjzr  ino=5629499535158584
goal_longrun_soak_test.py 耗时 3.0s（退出码 0）

############ goal_runlog_verify_test.py ############
[门禁·观察] goal_runlog_verify_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rlv_rmhq4tv3  ino=2814749768052042
goal_runlog_verify_test.py 耗时 1.0s（退出码 0）

############ goal_evidence_bundle_test.py ############
[门禁·观察] goal_evidence_bundle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bundle_b8jhao1e  ino=1688849861209457
goal_evidence_bundle_test.py 耗时 1.0s（退出码 0）

############ goal_ledger_chain_test.py ############
[门禁·观察] goal_ledger_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lchain_ldj4otv7  ino=1125899907788187
goal_ledger_chain_test.py 耗时 0.9s（退出码 0）

############ goal_chain_anchor_test.py ############
[门禁·观察] goal_chain_anchor_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_anchor_pl6jnunz  ino=2533274791341473
goal_chain_anchor_test.py 耗时 1.8s（退出码 0）

############ goal_anchor_token_test.py ############
[门禁·观察] goal_anchor_token_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atok_fm_6lbcj  ino=1125899907788245
goal_anchor_token_test.py 耗时 1.4s（退出码 0）

############ goal_selfdrive_helpers_test.py ############
[门禁·观察] goal_selfdrive_helpers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_helpers_wsgz_ome  ino=1125899907788269
goal_selfdrive_helpers_test.py 耗时 0.3s（退出码 0）

############ goal_timeline_test.py ############
[门禁·观察] goal_timeline_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tl_ret0tzam  ino=1125899907788277
goal_timeline_test.py 耗时 0.3s（退出码 0）

############ goal_reset_test.py ############
[门禁·观察] goal_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_reset_3qagqpsa  ino=1125899907788282
goal_reset_test.py 耗时 1.0s（退出码 0）

############ goal_cli_errorpaths_test.py ############
[门禁·观察] goal_cli_errorpaths_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_errp_z1fz2ffr  ino=1688849861209619
goal_cli_errorpaths_test.py 耗时 0.5s（退出码 0）

############ goal_heartbeat_stop_test.py ############
goal_heartbeat_stop_test.py 耗时 0.1s（退出码 0）

############ goal_persist_cwd_test.py ############
[门禁·观察] goal_persist_cwd_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_persist_iauz_ns3  ino=1407374884498969
goal_persist_cwd_test.py 耗时 0.4s（退出码 0）

############ danger_false_positive_test.py ############
danger_false_positive_test.py 耗时 0.2s（退出码 0）

############ danger_confirm_test.py ############
danger_confirm_test.py 耗时 0.2s（退出码 0）

############ human_judgment_test.py ############
human_judgment_test.py 耗时 0.2s（退出码 0）

############ source_encoding_guard_test.py ############
source_encoding_guard_test.py 耗时 0.4s（退出码 0）

############ rich_render_guard_test.py ############
[门禁·观察] rich_render_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render_dvjmfhp0  ino=1125899907788318
rich_render_guard_test.py 耗时 0.2s（退出码 0）

############ render_shape_robustness_test.py ############
[门禁·观察] render_shape_robustness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render_shape_xcytbm8u  ino=844424931077667
render_shape_robustness_test.py 耗时 0.8s（退出码 0）

############ open_encoding_guard_test.py ############
open_encoding_guard_test.py 耗时 21.6s（退出码 0）

############ fd_leak_guard_test.py ############
fd_leak_guard_test.py 耗时 7.7s（退出码 0）

############ resource_leak_guard_test.py ############
[门禁·观察] resource_leak_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_resguard_y7ld8ntz  ino=844424931077673
resource_leak_guard_test.py 耗时 8.1s（退出码 0）

############ subprocess_timeout_guard_test.py ############
subprocess_timeout_guard_test.py 耗时 4.3s（退出码 0）

############ server_concurrency_test.py ############
[门禁·观察] server_concurrency_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_conctest_99iuwi9c  ino=1125899907788330
server_concurrency_test.py 耗时 1.8s（退出码 0）

############ adb_discovery_test.py ############
[门禁·观察] adb_discovery_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_adbguard_4_r6jec0  ino=1407374884498987
adb_discovery_test.py 耗时 4.4s（退出码 0）

############ atomic_write_guard_test.py ############
[门禁·观察] atomic_write_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomicguard_fyzx8un1  ino=1125899907788332
atomic_write_guard_test.py 耗时 6.5s（退出码 0）

############ json_read_guard_test.py ############
[门禁·观察] json_read_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_jsonrguard_ps500cun  ino=1407374884498995
json_read_guard_test.py 耗时 7.6s（退出码 0）

############ env_parse_guard_test.py ############
[门禁·观察] env_parse_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_envguard_ftpwdj_l  ino=1407374884499001
env_parse_guard_test.py 耗时 8.3s（退出码 0）

############ run_quick_env_test.py ############
run_quick_env_test.py 耗时 0.3s（退出码 0）

############ import_all_modules_test.py ############
[门禁·观察] import_all_modules_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_imp_q6jasxp3  ino=2251799814630970
import_all_modules_test.py 耗时 2.8s（退出码 0），含 skip 标记

############ selfcheck_report_test.py ############
[门禁·观察] selfcheck_report_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_selfcheck_t_ezo5hob2  ino=1125899907788353
selfcheck_report_test.py 耗时 0.7s（退出码 0）

############ goal_ctrl_c_stop_test.py ############
[门禁·观察] goal_ctrl_c_stop_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlc_uiesx93m  ino=1125899907788359
goal_ctrl_c_stop_test.py 耗时 0.9s（退出码 0）

############ goal_ctrlc_wiring_test.py ############
[门禁·观察] goal_ctrlc_wiring_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlcwire_rj751lmk  ino=1688849861209676
goal_ctrlc_wiring_test.py 耗时 0.3s（退出码 0）

############ goal_selfcall_base_test.py ############
goal_selfcall_base_test.py 耗时 0.3s（退出码 0）

############ arch_base_test.py ############
[门禁·观察] arch_base_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_base_gdvdlulk  ino=844424931077731
arch_base_test.py 耗时 0.3s（退出码 0）

############ arch_plan_execute_test.py ############
[门禁·观察] arch_plan_execute_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_pe_hopyf10f  ino=844424931077738
arch_plan_execute_test.py 耗时 0.2s（退出码 0）

############ arch_reflexion_test.py ############
[门禁·观察] arch_reflexion_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_refl_vy5z1lua  ino=844424931077742
arch_reflexion_test.py 耗时 0.9s（退出码 0）

############ arch_debate_test.py ############
[门禁·观察] arch_debate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_debate_ginl_epu  ino=1407374884499061
arch_debate_test.py 耗时 0.2s（退出码 0）

############ arch_union_test.py ############
[门禁·观察] arch_union_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_union_1cth_yf1  ino=844424931077753
arch_union_test.py 耗时 0.2s（退出码 0）

############ arch_probe_test.py ############
[门禁·观察] arch_probe_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_probe_xuxm0fja  ino=844424931077757
arch_probe_test.py 耗时 0.2s（退出码 0）

############ arch_port_test.py ############
[门禁·观察] arch_port_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_port_k_9ltvx2  ino=844424931077761
arch_port_test.py 耗时 0.3s（退出码 0）

############ arch_frugal_test.py ############
[门禁·观察] arch_frugal_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_frugal_eftnzt98  ino=844424931077765
arch_frugal_test.py 耗时 0.8s（退出码 0）

############ arch_cascade_test.py ############
[门禁·观察] arch_cascade_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-files-nm2gm85e  ino=562949954367123
    [+] [dir] root-tmp:xlly_arch_cascade_crnz8dz2  ino=844424931077775
arch_cascade_test.py 耗时 0.5s（退出码 0）

############ arch_tournament_test.py ############
[门禁·观察] arch_tournament_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:tour-bov2zt7y  ino=281474977656479
    [+] [dir] root-tmp:tour-dld5bxas  ino=844424931077785
    [+] [dir] root-tmp:tour-hxl674cr  ino=562949954367133
    [+] [dir] root-tmp:tour-i0ml4u9u  ino=562949954367131
    [+] [dir] root-tmp:tour-nsk9ks10  ino=281474977656478
arch_tournament_test.py 耗时 0.4s（退出码 0）

############ arch_xlly_test.py ############
[门禁·观察] arch_xlly_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_main_xfzsxutj  ino=562949954367137
    [+] [dir] root-tmp:xlly_gate_736b_yr9  ino=281474977656494
    [+] [dir] root-tmp:xlly_hit_spkmpguo  ino=281474977656491
    [+] [dir] root-tmp:xlly_miss_gehtasvh  ino=281474977656493
arch_xlly_test.py 耗时 1.1s（退出码 0）

############ arch_fleet_test.py ############
[门禁·观察] arch_fleet_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_fleet_vhrnmo92  ino=562949954367152
arch_fleet_test.py 耗时 0.4s（退出码 0）

############ arch_catalog_test.py ############
[门禁·观察] arch_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-catalog-07lmsjf0  ino=562949954367157
arch_catalog_test.py 耗时 0.5s（退出码 0）

############ self_orchestration_test.py ############
[门禁·观察] self_orchestration_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-caps-2w17x5h9  ino=281474977656526
    [+] [dir] root-tmp:xlly-selforch-4gv5e4k_  ino=562949954367164
self_orchestration_test.py 耗时 2.0s（退出码 0）

############ eval_pn.py ############
[门禁·观察] eval_pn.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-evalpn-2c76uykx  ino=1125899907788495
eval_pn.py 耗时 1.2s（退出码 0）

############ protocol_extra_sig_test.py ############
protocol_extra_sig_test.py 耗时 0.2s（退出码 0）

############ failure_injection_test.py ############
failure_injection_test.py 耗时 0.6s（退出码 0）

############ mcp_orchestrate_test.py ############
mcp_orchestrate_test.py 耗时 0.7s（退出码 0）

############ mcp_server_test.py ############
[门禁·观察] mcp_server_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcp-test-5hhr2l1m  ino=844424931077849
mcp_server_test.py 耗时 1.3s（退出码 0）

############ locked_pack_test.py ############
[门禁·观察] locked_pack_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllylock-hbak90sz  ino=562949954367212
locked_pack_test.py 耗时 5.5s（退出码 0）

############ agents_lang_test.py ############
[门禁·观察] agents_lang_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-dev-9uns6fnn  ino=844424931077881
    [+] [dir] root-tmp:xlly-lang-hub-9xgqmfax  ino=281474977656594
    [+] [dir] root-tmp:xlly-lang-pull-o16660ke  ino=281474977656617
    [+] [dir] root-tmp:xlly-lang-y8todia0  ino=1125899907788525
agents_lang_test.py 耗时 11.6s（退出码 0）

############ agents_lang_tls_test.py ############
agents_lang_tls_test.py 耗时 0.4s（退出码 0）

############ agents_lang_reliable_test.py ############
[门禁·观察] agents_lang_reliable_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-pull-uu8_ckd7  ino=1688849861209972
    [+] [dir] root-tmp:xlly-lang-rate-4vf5lkgn  ino=844424931077965
    [+] [dir] root-tmp:xlly-lang-rel-vpt2x8bc  ino=562949954367300
    [+] [dir] root-tmp:xlly-lang-replay-6g9vhcr2  ino=281474977656666
    [+] [dir] root-tmp:xlly-lang-secret-zyjh2eyb  ino=844424931077967
agents_lang_reliable_test.py 耗时 6.8s（退出码 0）

############ agents_lang_caps_test.py ############
[门禁·观察] agents_lang_caps_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-caps-dev-azcs8t8x  ino=281474977656714
    [+] [dir] root-tmp:xlly-lang-caps-u_483p8p  ino=562949954367369
agents_lang_caps_test.py 耗时 3.4s（退出码 0）

############ agents_lang_handoff_test.py ############
[门禁·观察] agents_lang_handoff_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-handoff-dev-qem6or18  ino=281474977656734
    [+] [dir] root-tmp:xlly-lang-handoff-tt47_iox  ino=562949954367386
agents_lang_handoff_test.py 耗时 15.5s（退出码 0）

############ agents_lang_discovery_test.py ############
[门禁·观察] agents_lang_discovery_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-discovery-dev-0epxdk7v  ino=281474977656836
    [+] [dir] root-tmp:xlly-lang-discovery-lhnr5u19  ino=1125899907788729
agents_lang_discovery_test.py 耗时 11.2s（退出码 0）

############ fleet_view_test.py ############
[门禁·观察] fleet_view_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-92yb9w4z  ino=562949954367516
    [+] [dir] root-tmp:xlly-fleet-dev-_5ydhsyu  ino=281474977656865
fleet_view_test.py 耗时 4.0s（退出码 0）

############ model_routing_test.py ############
[门禁·观察] model_routing_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-model-er9otz5x  ino=844424931078234
    [+] [dir] root-tmp:xlly_model_routing_8lng1wtk  ino=562949954367556
model_routing_test.py 耗时 1.8s（退出码 0）

############ tool_schema_lean_test.py ############
[门禁·观察] tool_schema_lean_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_lean_034is5y6  ino=1125899907788880
tool_schema_lean_test.py 耗时 0.9s（退出码 0）

############ config_knobs_test.py ############
[门禁·观察] config_knobs_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgknobs-95j0aq80  ino=1970324837920869
config_knobs_test.py 耗时 0.9s（退出码 0）

############ llm_retry_test.py ############
llm_retry_test.py 耗时 0.8s（退出码 0）

############ llm_stats_test.py ############
[门禁·观察] llm_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmst-3swcm8ya  ino=562949954367591
llm_stats_test.py 耗时 0.6s（退出码 0）

############ llm_degraded_chain_test.py ############
[门禁·观察] llm_degraded_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-chainv-v0gbm21g  ino=562949954367595
llm_degraded_chain_test.py 耗时 0.2s（退出码 0）

############ llm_events_test.py ############
[门禁·观察] llm_events_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmev-e8mfau2e  ino=562949954367599
llm_events_test.py 耗时 0.5s（退出码 0）

############ fleet_readiness_test.py ############
[门禁·观察] fleet_readiness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-eiv7tgcm  ino=562949954367603
fleet_readiness_test.py 耗时 0.4s（退出码 0）

############ fleet_degrade_test.py ############
[门禁·观察] fleet_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fdeg-94ip8rlq  ino=562949954367607
fleet_degrade_test.py 耗时 0.5s（退出码 0）

############ tool_metrics_test.py ############
[门禁·观察] tool_metrics_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tmet-wkzupi6u  ino=562949954367611
tool_metrics_test.py 耗时 0.8s（退出码 0）

############ tool_seq_timeout_test.py ############
[门禁·观察] tool_seq_timeout_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tseq-07pbwml4  ino=562949954367617
tool_seq_timeout_test.py 耗时 0.9s（退出码 0）

############ tool_inflight_test.py ############
[门禁·观察] tool_inflight_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tif-8ipsgje4  ino=562949954367623
tool_inflight_test.py 耗时 1.5s（退出码 0）

############ tool_repeats_test.py ############
[门禁·观察] tool_repeats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rep-fl2733o2  ino=562949954367629
tool_repeats_test.py 耗时 0.9s（退出码 0）

############ parallel_batch_test.py ############
[门禁·观察] parallel_batch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-batch-_k8v39sx  ino=562949954367635
parallel_batch_test.py 耗时 1.0s（退出码 0）

############ runtime_reset_test.py ############
[门禁·观察] runtime_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rr-b4l8wd4j  ino=562949954367643
runtime_reset_test.py 耗时 0.3s（退出码 0）

############ tui_pending_turn_test.py ############
[门禁·观察] tui_pending_turn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tpend-wqz35wnh  ino=562949954367647
tui_pending_turn_test.py 耗时 0.4s（退出码 0）

############ apply_patch_test.py ############
[门禁·观察] apply_patch_test.py 临时根新增 9 项（其中同名重建 0）
    [+] [dir] root-tmp:ap-bad-62h3x06u  ino=281474977657010
    [+] [dir] root-tmp:ap-crlf-1q8ra5w7  ino=281474977657019
    [+] [dir] root-tmp:ap-dry-bnfp215l  ino=562949954367661
    [+] [dir] root-tmp:ap-mod-swj7_gyw  ino=281474977656996
    [+] [dir] root-tmp:ap-multi-hqydhf_n  ino=562949954367654
    [+] [dir] root-tmp:ap-path-6h5iq_gt  ino=281474977657018
    [+] [dir] root-tmp:ap-tool-j_s487mn  ino=281474977657023
    [+] [dir] root-tmp:ap-tx-kpx5ayjw  ino=281474977657014
    [+] [dir] root-tmp:xlly-ap-l4la0ox2  ino=562949954367651
apply_patch_test.py 耗时 0.9s（退出码 0）

############ memory_autorecall_test.py ############
[门禁·观察] memory_autorecall_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-arc-khd_97gc  ino=844424931078337
    [+] [dir] root-tmp:xlly-arc-root-69nkdvpt  ino=281474977657047
    [+] [dir] root-tmp:xlly-arc-root-6xwegylb  ino=4503599628316872
    [+] [dir] root-tmp:xlly-arc-root-lx5y6zlj  ino=3377699721474250
    [+] [dir] root-tmp:xlly-arc-root-yjbm7kvr  ino=281474977657042
    [+] [dir] root-tmp:xlly-arc-root-yxt5c65b  ino=281474977657030
memory_autorecall_test.py 耗时 2.3s（退出码 0）

############ repo_map_test.py ############
[门禁·观察] repo_map_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rmap-bhsnr8oq  ino=562949954367694
    [+] [dir] root-tmp:rmap-f-r20myunl  ino=281474977657065
    [+] [dir] root-tmp:rmap-l-2j1yow3p  ino=281474977657086
    [+] [dir] root-tmp:rmap-t-q7w3f7lx  ino=281474977657112
    [+] [dir] root-tmp:xlly-rmap-rdk43cch  ino=1125899907789005
repo_map_test.py 耗时 0.9s（退出码 0）

############ git_snapshot_test.py ############
[门禁·观察] git_snapshot_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gsnap-867q8n09  ino=562949954367865
    [+] [dir] root-tmp:gsnap-a5vca7hr  ino=281474977657134
    [+] [dir] root-tmp:gsnap-bj5qhh98  ino=562949954367822
    [+] [dir] root-tmp:gsnap-plain-8j5h2333  ino=844424931078581
    [+] [dir] root-tmp:gsnap-xbvu5wfa  ino=281474977657275
    [+] [dir] root-tmp:xlly-gsnap-xqaqah1h  ino=562949954367789
git_snapshot_test.py 耗时 4.4s（退出码 0）

############ verify_change_test.py ############
[门禁·观察] verify_change_test.py 临时根新增 11 项（其中同名重建 0）
    [+] [dir] root-tmp:vchg-3t5oqew8  ino=281474977657336
    [+] [dir] root-tmp:vchg-5t6l1pk5  ino=281474977657330
    [+] [dir] root-tmp:vchg-7b1wkr_z  ino=281474977657333
    [+] [dir] root-tmp:vchg-8eer2mgg  ino=281474977657340
    [+] [dir] root-tmp:vchg-mk-6ob4gpzx  ino=281474977657328
    [+] [dir] root-tmp:vchg-none-p69pve7n  ino=281474977657339
    [+] [dir] root-tmp:vchg-npm-zm1w3c4r  ino=281474977657324
    [+] [dir] root-tmp:vchg-plain-b98fsbgx  ino=562949954367975
    [+] [dir] root-tmp:vchg-py-5utfpuk5  ino=281474977657326
    [+] [dir] root-tmp:vchg-w1n3bdpk  ino=281474977657321
    [+] [dir] root-tmp:xlly-vchg-etzv9_s0  ino=844424931078619
verify_change_test.py 耗时 6.0s（退出码 0）

############ code_symbols_test.py ############
[门禁·观察] code_symbols_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:csym-bxebu2e_  ino=281474977657349
    [+] [dir] root-tmp:csym-g-0l6hlsr0  ino=281474977657383
    [+] [dir] root-tmp:csym-l-qnjh_iz9  ino=281474977657375
    [+] [dir] root-tmp:csym-m-6h0t0_lp  ino=281474977657377
    [+] [dir] root-tmp:csym-s-wp9gddum  ino=281474977657362
    [+] [dir] root-tmp:xlly-csym-zepmln6b  ino=562949954368004
code_symbols_test.py 耗时 0.9s（退出码 0）

############ read_symbol_test.py ############
[门禁·观察] read_symbol_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rsym-c-zq_8qmrh  ino=281474977657406
    [+] [dir] root-tmp:rsym-js-9sp4l25b  ino=281474977657404
    [+] [dir] root-tmp:rsym-l-hr9yxw1m  ino=281474977657410
    [+] [dir] root-tmp:rsym-py-2y_7q60l  ino=281474977657402
    [+] [dir] root-tmp:xlly-rsym-jvq809y7  ino=562949954368057
read_symbol_test.py 耗时 0.9s（退出码 0）

############ find_symbol_test.py ############
[门禁·观察] find_symbol_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:fsym-f-044ff_nf  ino=281474977657428
    [+] [dir] root-tmp:fsym-g28wbil4  ino=281474977657418
    [+] [dir] root-tmp:fsym-l-zk2uudbl  ino=281474977657438
    [+] [dir] root-tmp:fsym-n-r2h3nvl4  ino=281474977657444
    [+] [dir] root-tmp:fsym-t-39zdq3ev  ino=281474977657451
    [+] [dir] root-tmp:xlly-fsym-jckductp  ino=562949954368073
find_symbol_test.py 耗时 1.1s（退出码 0）

############ run_single_test_test.py ############
[门禁·观察] run_single_test_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:rsingle-p-i8zwqrhw  ino=281474977657472
    [+] [dir] root-tmp:rsingle-p-lofeem3n  ino=281474977657462
    [+] [dir] root-tmp:rsingle-r-hli89xf3  ino=281474977657469
    [+] [dir] root-tmp:rsingle-r-ve93dlwi  ino=281474977657481
    [+] [dir] root-tmp:rsingle-u-l125a2wx  ino=281474977657466
    [+] [dir] root-tmp:xlly-rsingle-wtvg5mdw  ino=562949954368117
run_single_test_test.py 耗时 0.8s（退出码 0），含 skip 标记

############ review_change_test.py ############
[门禁·观察] review_change_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:rvw-_3_10yu2  ino=562949954368329
    [+] [dir] root-tmp:rvw-bp9992r6  ino=562949954368191
    [+] [dir] root-tmp:rvw-ercz6so_  ino=562949954368275
    [+] [dir] root-tmp:rvw-jy1wq2y7  ino=562949954368227
    [+] [dir] root-tmp:rvw-lx_z92z_  ino=281474977657485
    [+] [dir] root-tmp:rvw-plain-ph4k5fas  ino=562949954368177
    [+] [dir] root-tmp:xlly-rvw-4m03iwg3  ino=562949954368140
review_change_test.py 耗时 4.9s（退出码 0）

############ context_pack_test.py ############
[门禁·观察] context_pack_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:cpk-hiyal2_c  ino=562949954368388
    [+] [dir] root-tmp:cpk-l-694h2w1c  ino=281474977657746
    [+] [dir] root-tmp:cpk-m-cuxlpabb  ino=281474977657739
    [+] [dir] root-tmp:cpk-t-2j6n3ei7  ino=281474977657760
    [+] [dir] root-tmp:xlly-cpk-r8pj9038  ino=844424931079031
context_pack_test.py 耗时 0.8s（退出码 0）

############ read_lines_test.py ############
[门禁·观察] read_lines_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rl-e-r1vdjw8e  ino=281474977657774
    [+] [dir] root-tmp:rl-s-5oqnqhm4  ino=281474977657770
    [+] [dir] root-tmp:rl-t-pnzboewh  ino=281474977657781
    [+] [dir] root-tmp:rl-t_1ik88u  ino=281474977657768
    [+] [dir] root-tmp:xlly-rl-bw5o_57z  ino=562949954368423
read_lines_test.py 耗时 0.7s（退出码 0）

############ mcp_client_test.py ############
[门禁·观察] mcp_client_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-3ollil65  ino=281474977657789
    [+] [dir] root-tmp:mcpsrv-8omvqpm5  ino=281474977657793
    [+] [dir] root-tmp:mcpsrv-h31jq1vs  ino=281474977657791
    [+] [dir] root-tmp:mcpsrv-suoh1hjr  ino=281474977657795
    [+] [dir] root-tmp:mcpsrv-vjnl4xec  ino=281474977657787
    [+] [dir] root-tmp:xlly-mcpcli-qwlqij4u  ino=562949954368439
mcp_client_test.py 耗时 1.7s（退出码 0）

############ mcp_allowlist_test.py ############
[门禁·观察] mcp_allowlist_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcpal-7emo8b5j  ino=562949954368453
mcp_allowlist_test.py 耗时 1.4s（退出码 0）

############ mcp_reconnect_test.py ############
[门禁·观察] mcp_reconnect_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcprc-srv-uh06v6ww  ino=281474977657811
    [+] [dir] root-tmp:mcprc-srv-vf5vf0zn  ino=281474977657815
    [+] [dir] root-tmp:mcprc-st-zw5mj2w8  ino=281474977657810
    [+] [dir] root-tmp:mcprc-st2-x4852geq  ino=281474977657814
    [+] [dir] root-tmp:xlly-mcprc-nk4u7_dy  ino=562949954368462
mcp_reconnect_test.py 耗时 0.5s（退出码 0）

############ mcp_observability_test.py ############
[门禁·观察] mcp_observability_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-nsng1h9y  ino=281474977657822
    [+] [dir] root-tmp:xlly-mcpobs-7bnvcdfc  ino=562949954368474
mcp_observability_test.py 耗时 0.5s（退出码 0）

############ mcp_resources_test.py ############
[门禁·观察] mcp_resources_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpres-a58puqt5  ino=281474977657828
    [+] [dir] root-tmp:mcpres-eleooert  ino=281474977657832
    [+] [dir] root-tmp:mcpres-ocwtbv_f  ino=281474977657830
    [+] [dir] root-tmp:xlly-mcpres-ny0phejo  ino=562949954368480
mcp_resources_test.py 耗时 0.5s（退出码 0）

############ mcp_prompts_test.py ############
[门禁·观察] mcp_prompts_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppr-kofpczl2  ino=281474977657838
    [+] [dir] root-tmp:mcppr-pxp27hoh  ino=281474977657840
    [+] [dir] root-tmp:xlly-mcppr-_g3vsong  ino=562949954368490
mcp_prompts_test.py 耗时 0.5s（退出码 0）

############ mcp_project_config_test.py ############
[门禁·观察] mcp_project_config_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppj-proj-e4l6negp  ino=281474977657855
    [+] [dir] root-tmp:mcppj-proj-j3l14gzb  ino=281474977657849
    [+] [dir] root-tmp:mcppj-proj-nwgkqkjr  ino=281474977657853
    [+] [dir] root-tmp:mcppj-ykjcr7r1  ino=281474977657857
    [+] [dir] root-tmp:xlly-mcppj-t6ixyspv  ino=562949954368501
mcp_project_config_test.py 耗时 0.6s（退出码 0）

############ mcp_content_types_test.py ############
[门禁·观察] mcp_content_types_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpct-t8qi78dw  ino=281474977657863
    [+] [dir] root-tmp:xlly-mcpct-lomp26dw  ino=562949954368515
mcp_content_types_test.py 耗时 0.3s（退出码 0）

############ mcp_image_save_test.py ############
[门禁·观察] mcp_image_save_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpimg-srv-ajl25698  ino=281474977657877
    [+] [dir] root-tmp:xlly-mcpimg-hfto5ppn  ino=562949954368526
mcp_image_save_test.py 耗时 0.3s（退出码 0）

############ skill_catalog_test.py ############
[门禁·观察] skill_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-skc-k_vdo8kj  ino=562949954368536
skill_catalog_test.py 耗时 0.7s（退出码 0）

############ git_diff_test.py ############
[门禁·观察] git_diff_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gdiff-c347ea9j  ino=1125899907790014
    [+] [dir] root-tmp:gdiff-j5wpg_mw  ino=281474977657915
    [+] [dir] root-tmp:gdiff-plain-on4vg7_o  ino=1125899907790058
    [+] [dir] root-tmp:gdiff-qp73hg3_  ino=281474977658111
    [+] [dir] root-tmp:gdiff-u9hc7w48  ino=562949954368603
    [+] [dir] root-tmp:gdiff-v6clngyr  ino=1125899907789966
    [+] [dir] root-tmp:xlly-gdiff-v15vhe_l  ino=1407374884500511
git_diff_test.py 耗时 4.4s（退出码 0）

############ git_log_test.py ############
[门禁·观察] git_log_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:glog-9hn45vqo  ino=281474977658467
    [+] [dir] root-tmp:glog-empty-pwktmmm0  ino=1125899907790398
    [+] [dir] root-tmp:glog-g1yvijg2  ino=562949954368811
    [+] [dir] root-tmp:glog-ldhu0o7k  ino=1125899907790246
    [+] [dir] root-tmp:glog-plain-8o36v6fp  ino=281474977658461
    [+] [dir] root-tmp:glog-vcqlgh7c  ino=1125899907790173
    [+] [dir] root-tmp:xlly-glog-n7sgcypg  ino=1407374884500772
git_log_test.py 耗时 9.1s（退出码 0）

############ git_blame_test.py ############
[门禁·观察] git_blame_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gblame-g2tl7hd6  ino=1125899907790572
    [+] [dir] root-tmp:gblame-icqv8wzj  ino=281474977658678
    [+] [dir] root-tmp:gblame-jh2be64f  ino=1125899907790523
    [+] [dir] root-tmp:gblame-plain-a4w8i6no  ino=1125899907790633
    [+] [dir] root-tmp:gblame-wnsxpi4u  ino=844424931079828
    [+] [dir] root-tmp:xlly-gblame-0iyhk_yn  ino=1407374884501129
git_blame_test.py 耗时 4.4s（退出码 0）

############ git_show_test.py ############
[门禁·观察] git_show_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gshow-4egk8svw  ino=1125899907790795
    [+] [dir] root-tmp:gshow-8y15jc_j  ino=1125899907790734
    [+] [dir] root-tmp:gshow-empty-yv7getbz  ino=1125899907790852
    [+] [dir] root-tmp:gshow-lc8loyyc  ino=844424931080039
    [+] [dir] root-tmp:gshow-plain-z8euwp1z  ino=281474977658918
    [+] [dir] root-tmp:gshow-w415981y  ino=281474977658924
    [+] [dir] root-tmp:xlly-gshow-52h4hrcr  ino=1407374884501340
git_show_test.py 耗时 5.4s（退出码 0）

############ mcp_server_requests_test.py ############
[门禁·观察] mcp_server_requests_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsr-16n1f5d2  ino=281474977658983
    [+] [dir] root-tmp:mcpsr-53xg6sy0  ino=281474977658981
    [+] [dir] root-tmp:mcpsr-81_z11e1  ino=281474977658979
    [+] [dir] root-tmp:mcpsr-s5sj66x_  ino=281474977658977
    [+] [dir] root-tmp:xlly-mcpsr-ps5k3f1s  ino=1407374884501586
mcp_server_requests_test.py 耗时 0.5s（退出码 0）

############ budget_status_test.py ############
[门禁·观察] budget_status_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-bud-83eieaoa  ino=562949954369641
budget_status_test.py 耗时 0.9s（退出码 0）

############ llm_cache_stats_test.py ############
[门禁·观察] llm_cache_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmc-aa_jag75  ino=562949954369648
llm_cache_stats_test.py 耗时 0.7s（退出码 0）

############ session_search_tool_test.py ############
[门禁·观察] session_search_tool_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sse-wbx_3shd  ino=844424931080311
session_search_tool_test.py 耗时 0.9s（退出码 0）

############ session_search_surfaces_test.py ############
[门禁·观察] session_search_surfaces_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssapi-wxxbtjtc  ino=562949954369667
session_search_surfaces_test.py 耗时 0.2s（退出码 0）

############ session_search_rank_test.py ############
[门禁·观察] session_search_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssrank-2ogoszbd  ino=562949954369673
session_search_rank_test.py 耗时 0.3s（退出码 0）

############ session_fork_test.py ############
[门禁·观察] session_fork_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fork-706gwnu6  ino=562949954369685
session_fork_test.py 耗时 0.9s（退出码 0）

############ lineage_tree_skills_stats_test.py ############
[门禁·观察] lineage_tree_skills_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tree-skzdphi3  ino=1125899907791004
lineage_tree_skills_stats_test.py 耗时 1.0s（退出码 0）

############ workspace_preview_test.py ############
[门禁·观察] workspace_preview_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-ac8tnesn  ino=281474977659078
    [+] [dir] root-tmp:ws-gh51gg87  ino=281474977659075
    [+] [dir] root-tmp:ws-kqrtc9dv  ino=281474977659073
    [+] [dir] root-tmp:xlly-preview-00n04qkf  ino=1125899907791023
workspace_preview_test.py 耗时 0.2s（退出码 0）

############ openai_bridge_test.py ############
[门禁·观察] openai_bridge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-oai-idsjcbnm  ino=562949954369736
openai_bridge_test.py 耗时 0.3s（退出码 0）

############ workspace_scoped_sessions_test.py ############
[门禁·观察] workspace_scoped_sessions_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ws-tu67aox1  ino=562949954369741
workspace_scoped_sessions_test.py 耗时 0.3s（退出码 0）

############ workspace_files_test.py ############
[门禁·观察] workspace_files_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:wsfiles-h9lofuid  ino=281474977659100
    [+] [dir] root-tmp:xlly-files-wvgmeryq  ino=1125899907791060
workspace_files_test.py 耗时 0.2s（退出码 0）

############ dsh_cmds_test.py ############
[门禁·观察] dsh_cmds_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:dsh-cmds-data-mho8ybdn  ino=281474977659110
    [+] [dir] root-tmp:dsh-cmds-ffr4b4t_  ino=562949954369765
    [+] [dir] root-tmp:dsh-exp-948hbra4  ino=1970324837923057
dsh_cmds_test.py 耗时 0.5s（退出码 0）

############ tui_dsh_sidebar_test.py ############
[门禁·观察] tui_dsh_sidebar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tui-dsh-ft8ao9q0  ino=562949954369786
tui_dsh_sidebar_test.py 耗时 0.5s（退出码 0）

############ mode_stop_cli_test.py ############
[门禁·观察] mode_stop_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modestop_dlytqxoo  ino=562949954369793
mode_stop_cli_test.py 耗时 0.4s（退出码 0）

############ tool_timeout_test.py ############
tool_timeout_test.py 耗时 0.7s（退出码 0）

############ steer_lifecycle_test.py ############
[门禁·观察] steer_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-steer-yaxrpl9o  ino=844424931080453
steer_lifecycle_test.py 耗时 1.4s（退出码 0）

############ vault_cli_test.py ############
[门禁·观察] vault_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vault-00xzai9c  ino=1125899907791117
vault_cli_test.py 耗时 0.7s（退出码 0）

############ vault_aead_test.py ############
[门禁·观察] vault_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vaead-6mt8c62g  ino=562949954369823
vault_aead_test.py 耗时 1.3s（退出码 0）

############ trace_cli_test.py ############
[门禁·观察] trace_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-trace-g7tp7dd5  ino=562949954369827
trace_cli_test.py 耗时 0.2s（退出码 0）

############ audit_cli_test.py ############
[门禁·观察] audit_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-auditcli-d58qxv7v  ino=562949954369834
audit_cli_test.py 耗时 95.6s（退出码 0）

############ knowledge_test.py ############
[门禁·观察] knowledge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-kb-byuwujxb  ino=562949954369840
knowledge_test.py 耗时 0.7s（退出码 0）

############ rerank_test.py ############
rerank_test.py 耗时 0.1s（退出码 0）

############ no_work_gate_test.py ############
[门禁·观察] no_work_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-nowork-hgrm9e3z  ino=562949954369847
no_work_gate_test.py 耗时 2.5s（退出码 0）

############ token_budget_test.py ############
[门禁·观察] token_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tokbudget-bj5hq_ni  ino=1125899907791169
token_budget_test.py 耗时 2.0s（退出码 0）

############ turn_context_test.py ############
turn_context_test.py 耗时 0.2s（退出码 0）

############ arch_port_multi_test.py ############
[门禁·观察] arch_port_multi_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:port-multi-pe88y7e1  ino=281474977659239
    [+] [dir] root-tmp:xlly_port_multi_87ptns1f  ino=1125899907791191
arch_port_multi_test.py 耗时 1.7s（退出码 0）

############ sync_rule_extras_test.py ############
[门禁·观察] sync_rule_extras_test.py 临时根新增 8 项（其中同名重建 0）
    [+] [dir] root-tmp:rule-a-5exu3f_c  ino=281474977659249
    [+] [dir] root-tmp:rule-b-1w4mgkk_  ino=281474977659251
    [+] [dir] root-tmp:rule-c-78gjqyek  ino=281474977659253
    [+] [dir] root-tmp:rule-d-yuvpbwp2  ino=281474977659255
    [+] [dir] root-tmp:rule-e-0a8s8gul  ino=281474977659259
    [+] [dir] root-tmp:rule-junk-yp_wu3sv  ino=281474977659260
    [+] [dir] root-tmp:rule-ws-e_889tit  ino=562949954369897
    [+] [dir] root-tmp:tmpxmkpz3wb  ino=281474977659248
sync_rule_extras_test.py 耗时 0.3s（退出码 0）

############ health_cross_device_test.py ############
health_cross_device_test.py 耗时 1.9s（退出码 0）

############ quickstart_plan_test.py ############
quickstart_plan_test.py 耗时 0.1s（退出码 0）

############ dual_health_test.py ############
dual_health_test.py 耗时 1.8s（退出码 0）

############ startup_bench_test.py ############
startup_bench_test.py 耗时 0.6s（退出码 0）

############ static_scan_guard_test.py ############
[门禁·观察] static_scan_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-badpy-8iiai4_h  ino=562949954369919
    [+] [dir] root-tmp:xlly-ssa-qd2kcwet  ino=844424931080573
static_scan_guard_test.py 耗时 120.1s（退出码 0）

############ code_budget_test.py ############
[门禁·观察] code_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cov-k3z2ae1t  ino=844424931080577
code_budget_test.py 耗时 11.1s（退出码 0）

############ quality_gate_test.py ############
quality_gate_test.py 耗时 0.1s（退出码 0），含 skip 标记

############ arch_menu_test.py ############
arch_menu_test.py 耗时 0.8s（退出码 0）

############ cost_digest_test.py ############
[门禁·观察] cost_digest_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:digest-fp-rk9siyoe  ino=1688849861212660
    [+] [dir] root-tmp:digest-hz_538jl  ino=844424931080695
cost_digest_test.py 耗时 4.5s（退出码 0）

############ arch_cli_test.py ############
[门禁·观察] arch_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_cli_n7ieaaeb  ino=844424931080697
arch_cli_test.py 耗时 10.3s（退出码 0）

############ subagent_parity_test.py ############
[门禁·观察] subagent_parity_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_parity_x5ye0kan  ino=1407374884502015
subagent_parity_test.py 耗时 2.3s（退出码 0）

############ subagent_lease_test.py ############
subagent_lease_test.py 耗时 1.8s（退出码 0）

############ router_test.py ############
router_test.py 耗时 0.6s（退出码 0）

############ permission_gate_test.py ############
[门禁·观察] permission_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyperm-95ruqruu  ino=3659174698187284
permission_gate_test.py 耗时 0.5s（退出码 0）

############ permission_goal_autopilot_test.py ############
[门禁·观察] permission_goal_autopilot_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:xllygoal-out-f7ox68i4  ino=562949954370100
    [+] [dir] root-tmp:xllygoal-sb-xcvc0hqg  ino=562949954370099
    [+] [dir] root-tmp:xllygoalperm-i_sinitn  ino=844424931080750
permission_goal_autopilot_test.py 耗时 0.3s（退出码 0）

############ self_git_pull_result_test.py ############
[门禁·观察] self_git_pull_result_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xllygitpull-_jb91s51  ino=1125899907791410
    [+] [dir] root-tmp:xllygitpull-case-58uvfy3d  ino=562949954370104
self_git_pull_result_test.py 耗时 0.1s（退出码 0）

############ auto_approve_security_test.py ############
[门禁·观察] auto_approve_security_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaasec-yi09uh6g  ino=844424931080763
auto_approve_security_test.py 耗时 0.2s（退出码 0）

############ color_block_test.py ############
color_block_test.py 耗时 0.2s（退出码 0）

############ shell_dialect_test.py ############
[门禁·观察] shell_dialect_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [file] root-tmp:xlly_ps_1791861a.ps1  ino=844424931080767
    [+] [file] root-tmp:xlly_ps_4db730ef.ps1  ino=1125899907791425
    [+] [file] root-tmp:xlly_ps_f939fe21.ps1  ino=844424931080768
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
render_width_test.py 耗时 0.9s（退出码 0）

############ data_root_test.py ############
[门禁·观察] data_root_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllydatarootni8e03h0  ino=1970324837923394
data_root_test.py 耗时 0.7s（退出码 0）

############ events_db_test.py ############
[门禁·观察] events_db_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyedb2-0xnqohvh  ino=562949954370129
    [+] [dir] root-tmp:xllyedbtest-pv_qoe_o  ino=1125899907791434
events_db_test.py 耗时 0.3s（退出码 0）

############ events_filter_test.py ############
events_filter_test.py 耗时 0.2s（退出码 0）

############ events_semantic_test.py ############
events_semantic_test.py 耗时 0.1s（退出码 0）

############ events_proactive_test.py ############
events_proactive_test.py 耗时 0.2s（退出码 0）

############ proactive_channel_test.py ############
[门禁·观察] proactive_channel_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-pch-env-15gok119  ino=844424931080797
    [+] [dir] root-tmp:xlly-pch-env-g5shgez4  ino=562949954370140
    [+] [dir] root-tmp:xlly-pch-env-ig2b7_x5  ino=844424931080802
    [+] [dir] root-tmp:xlly-pch-env-qim_0zf7  ino=562949954370149
    [+] [dir] root-tmp:xlly-pch-env-wccf9l5i  ino=562949954370133
    [+] [dir] root-tmp:xlly-pch-ontrj7mu  ino=3940649674898000
proactive_channel_test.py 耗时 1.2s（退出码 0）

############ proactive_outbox_api_test.py ############
[门禁·观察] proactive_outbox_api_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-pobx-env-16466_xl  ino=562949954370153
    [+] [dir] root-tmp:xlly-pobx-env-qh24og5_  ino=844424931080810
    [+] [dir] root-tmp:xlly-pobx-env-xu9lp9hz  ino=562949954370163
    [+] [dir] root-tmp:xlly-pobx-fok78ehr  ino=1688849861212772
proactive_outbox_api_test.py 耗时 1.2s（退出码 0）

############ proactive_webhook_test.py ############
proactive_webhook_test.py 耗时 4.1s（退出码 0）

############ proactive_stats_test.py ############
proactive_stats_test.py 耗时 0.5s（退出码 0）

############ proactive_decisions_test.py ############
proactive_decisions_test.py 耗时 0.5s（退出码 0）

############ sqlite_conn_test.py ############
[门禁·观察] sqlite_conn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllysqc-ohlfp_kf  ino=3377699721476721
sqlite_conn_test.py 耗时 0.4s（退出码 0）

############ routes_smoke_test.py ############
routes_smoke_test.py 耗时 3.8s（退出码 0）

############ status_runtime_test.py ############
status_runtime_test.py 耗时 1.0s（退出码 0）

############ trace_spans_test.py ############
[门禁·观察] trace_spans_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tracespans-trqerjw_  ino=5629499535161976
    [+] [dir] root-tmp:xlly-tsfiles-98eehxmq  ino=1125899907791491
trace_spans_test.py 耗时 0.8s（退出码 0）

############ trace_stats_detail_test.py ############
[门禁·观察] trace_stats_detail_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tstats-y83u86pw  ino=1125899907791497
trace_stats_detail_test.py 耗时 0.3s（退出码 0）

############ session_count_cache_test.py ############
[门禁·观察] session_count_cache_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllycnt-9adbrh9m  ino=1125899907791504
session_count_cache_test.py 耗时 0.4s（退出码 0）

############ session_search_test.py ############
[门禁·观察] session_search_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesssearch-u_ixvdb6  ino=1688849861212823
session_search_test.py 耗时 0.6s（退出码 0）

############ rag_conn_test.py ############
[门禁·观察] rag_conn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyrag-e53pzums  ino=1688849861212837
rag_conn_test.py 耗时 0.2s（退出码 0）

############ upload_surface_test.py ############
upload_surface_test.py 耗时 1.9s（退出码 0）

############ wal_checkpoint_test.py ############
[门禁·观察] wal_checkpoint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllywal-_3n8bj4g  ino=1970324837923504
wal_checkpoint_test.py 耗时 0.3s（退出码 0）

############ logger_handle_test.py ############
[门禁·观察] logger_handle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyloghandle-e2vukuuh  ino=1970324837923511
logger_handle_test.py 耗时 0.5s（退出码 0）

############ models_catalog_once_test.py ############
[门禁·观察] models_catalog_once_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllymc-12zlgoj3  ino=1125899907791551
models_catalog_once_test.py 耗时 0.2s（退出码 0）

############ power_mapping_test.py ############
power_mapping_test.py 耗时 0.3s（退出码 0）

############ event_bus_backpressure_test.py ############
[门禁·观察] event_bus_backpressure_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllybus-ojrphi5o  ino=1125899907791556
event_bus_backpressure_test.py 耗时 10.0s（退出码 0）

############ token_meta_test.py ############
[门禁·观察] token_meta_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tokmeta_e11pz82s  ino=1688849861212873
token_meta_test.py 耗时 5.0s（退出码 0）

############ test_tui_monitor.py ############
test_tui_monitor.py 耗时 0.7s（退出码 0）

############ test_task_graph.py ############
test_task_graph.py 耗时 0.9s（退出码 0）

############ test_event_bus.py ############
[门禁·观察] test_event_bus.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-eventbus-2i9i6yt5  ino=37436171903466192
test_event_bus.py 耗时 0.4s（退出码 0）

############ test_core_contract.py ############
test_core_contract.py 耗时 0.2s（退出码 0）

############ test_superagent_runtime.py ############
[门禁·观察] test_superagent_runtime.py 临时根新增 19 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sr-close-rpa9wa7z  ino=844424931080982
    [+] [dir] root-tmp:xlly-sr-snap-4zetl1qo  ino=1407374884502258
    [+] [dir] root-tmp:xlly-sr-snap-54g756jk  ino=5066549581740776
    [+] [dir] root-tmp:xlly-sr-snap-5jy1s1ec  ino=1125899907791629
    [+] [dir] root-tmp:xlly-sr-snap-6ly4uryu  ino=562949954370327
    [+] [dir] root-tmp:xlly-sr-snap-c2iu8ep8  ino=562949954370261
    [+] [dir] root-tmp:xlly-sr-snap-jcu_u0k7  ino=562949954370314
    [+] [dir] root-tmp:xlly-sr-snap-k1dmxvc2  ino=1125899907791635
    [+] [dir] root-tmp:xlly-sr-snap-neeu4cha  ino=562949954370335
    [+] [dir] root-tmp:xlly-sr-snap-p5u742r3  ino=844424931080954
    [+] [dir] root-tmp:xlly-sr-snap-qhk_qbe0  ino=844424931080976
    [+] [dir] root-tmp:xlly-sr-snap-qogxc3ez  ino=1125899907791622
    [+] [dir] root-tmp:xlly-sr-snap-rsan0p35  ino=1970324837923575
    [+] [dir] root-tmp:xlly-sr-snap-sy8thzwt  ino=844424931080945
    [+] [dir] root-tmp:xlly-sr-snap-wcd24osq  ino=562949954370302
    [+] [dir] root-tmp:xlly-sr-snap-wnkr7tir  ino=562949954370307
    [+] [dir] root-tmp:xlly-sr-snapdir-x6i0appc  ino=844424931080990
    [+] [dir] root-tmp:xlly-sr-tool-gf2jykhp  ino=2533274791344895
    [+] [dir] root-tmp:xlly-superagent-deqge5hm  ino=3096224744766161
test_superagent_runtime.py 耗时 10.4s（退出码 0）

############ superagent_tui_test.py ############
[门禁·观察] superagent_tui_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [file] root-tmp:xlly_superagent_36860.txt  ino=844424931080999
superagent_tui_test.py 耗时 1.8s（退出码 0）

############ superagent_quit_stop_test.py ############
superagent_quit_stop_test.py 耗时 0.5s（退出码 0）

############ test_session_manager.py ############
[门禁·观察] test_session_manager.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sm-root-3x1jmc69  ino=2533274791344930
test_session_manager.py 耗时 2.7s（退出码 0）

############ concurrency_soak_test.py ############
concurrency_soak_test.py 耗时 2.5s（退出码 0）

############ test_superagent_http.py ############
[门禁·观察] test_superagent_http.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sa-http-fb6sf_om  ino=10414574139243299
test_superagent_http.py 耗时 2.0s（退出码 0）

############ task_honesty_test.py ############
[门禁·观察] task_honesty_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_q_reload_h251tooq  ino=5066549581740849
    [+] [dir] root-tmp:xlly_task_honesty_k0pz3fyh  ino=4503599628319532
task_honesty_test.py 耗时 5.1s（退出码 0）

############ tool_args_contract_test.py ############
tool_args_contract_test.py 耗时 0.9s（退出码 0）

############ tool_result_honesty_test.py ############
tool_result_honesty_test.py 耗时 0.8s（退出码 0）

############ tools_mobile_honesty_test.py ############
[门禁·观察] tools_mobile_honesty_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mobilehonest_613kb4o9  ino=2533274791344958
tools_mobile_honesty_test.py 耗时 4.8s（退出码 0）

############ tools_security_honesty_test.py ############
tools_security_honesty_test.py 耗时 0.4s（退出码 0）

############ classifier_security_rules_test.py ############
classifier_security_rules_test.py 耗时 0.2s（退出码 0）

############ classifier_sensitive_path_test.py ############
classifier_sensitive_path_test.py 耗时 0.2s（退出码 0）

############ config_tools_redaction_test.py ############
[门禁·观察] config_tools_redaction_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgredact-5worcbwq  ino=3940649674898247
config_tools_redaction_test.py 耗时 10.3s（退出码 0）

############ permission_matrix_test.py ############
permission_matrix_test.py 耗时 0.4s（退出码 0）

############ permission_option_semantics_test.py ############
permission_option_semantics_test.py 耗时 1.0s（退出码 0）

############ permission_boundary_notes_test.py ############
permission_boundary_notes_test.py 耗时 0.2s（退出码 0）

############ self_upgrade_test.py ############
self_upgrade_test.py 耗时 0.2s（退出码 0）

############ monitor_no_source_test.py ############
monitor_no_source_test.py 耗时 0.3s（退出码 0）

############ orphan_modules_test.py ############
orphan_modules_test.py 耗时 5.0s（退出码 0）

############ tool_risk_coverage_test.py ############
[门禁·观察] tool_risk_coverage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_l1_risk_ly6qc42e  ino=7036874418715482
tool_risk_coverage_test.py 耗时 0.7s（退出码 0）

############ truncation_single_source_test.py ############
[门禁·观察] truncation_single_source_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tmptvyj9tr4  ino=1125899907791712
truncation_single_source_test.py 耗时 0.3s（退出码 0）

############ self_upgrade_pending_verify_test.py ############
self_upgrade_pending_verify_test.py 耗时 0.3s（退出码 0）

############ turn_events_test.py ############
turn_events_test.py 耗时 0.5s（退出码 0）

############ plugin_trust_test.py ############
plugin_trust_test.py 耗时 0.5s（退出码 0）

############ subagent_kernel_test.py ############
[门禁·观察] subagent_kernel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-subkernel-_2_9cj4p  ino=4222124651608930
subagent_kernel_test.py 耗时 0.5s（退出码 0）

############ subagent_registry_test.py ############
subagent_registry_test.py 耗时 3.0s（退出码 0）

############ redaction_test.py ############
redaction_test.py 耗时 0.3s（退出码 0）

############ storage_consistency_test.py ############
storage_consistency_test.py 耗时 0.3s（退出码 0）

############ memory_schema_test.py ############
[门禁·观察] memory_schema_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memschema-j_9vzws4  ino=3377699721476971
memory_schema_test.py 耗时 3.7s（退出码 0）

############ team_board_test.py ############
team_board_test.py 耗时 1.9s（退出码 0）

############ layering_test.py ############
layering_test.py 耗时 5.7s（退出码 0）

############ files_boundary_test.py ############
[门禁·观察] files_boundary_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-boundary-out-0jqlosgp  ino=8162774325558135
files_boundary_test.py 耗时 0.2s（退出码 0）

############ last_workspace_test.py ############
last_workspace_test.py 耗时 0.2s（退出码 0）

############ sidebar_toggle_test.py ############
sidebar_toggle_test.py 耗时 0.5s（退出码 0）

############ esc_settings_interrupt_test.py ############
esc_settings_interrupt_test.py 耗时 0.7s（退出码 0）

############ tui_i18n_test.py ############
tui_i18n_test.py 耗时 0.2s（退出码 0）

############ tui_settings_split_test.py ############
tui_settings_split_test.py 耗时 1.0s（退出码 0）

############ tui_paste_merge_test.py ############
tui_paste_merge_test.py 耗时 1.2s（退出码 0）

############ tui_ctx_live_test.py ############
tui_ctx_live_test.py 耗时 0.9s（退出码 0）

############ tui_ask_draft_test.py ############
tui_ask_draft_test.py 耗时 1.3s（退出码 0）

############ cli_subcommands_test.py ############
cli_subcommands_test.py 耗时 13.6s（退出码 0）

############ cli_help_snapshot_test.py ############
cli_help_snapshot_test.py 耗时 0.5s（退出码 0）

############ data_backup_test.py ############
data_backup_test.py 耗时 6.1s（退出码 0）

############ autonomy_limits_test.py ############
[门禁·观察] autonomy_limits_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autolimit_rtdsbjb3  ino=13510798883060598
autonomy_limits_test.py 耗时 4.1s（退出码 0）

############ session_handoff_e2e_test.py ############
[门禁·观察] session_handoff_e2e_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-devA-erefcau_  ino=844424931081161
    [+] [dir] root-tmp:xlly-devB-wsksijie  ino=562949954370506
    [+] [dir] root-tmp:xlly-devX-14zdkryj  ino=844424931081159
    [+] [dir] root-tmp:xlly-handoff-w8i6auni  ino=6192449488583584
    [+] [dir] root-tmp:xlly-wire-rqv7fpr7  ino=562949954370507
session_handoff_e2e_test.py 耗时 0.8s（退出码 0）

############ inflight_tool_checkpoint_test.py ############
inflight_tool_checkpoint_test.py 耗时 2.5s（退出码 0）

############ handoff_security_test.py ############
handoff_security_test.py 耗时 1.2s（退出码 0）

############ lesson_lifecycle_test.py ############
[门禁·观察] lesson_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lesson-lifecycle-39188-1796679672392  ino=2814749768055766
lesson_lifecycle_test.py 耗时 1.7s（退出码 0）

############ dispatch_degrade_test.py ############
[门禁·观察] dispatch_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-dispatch-e7vf3aiz  ino=3377699721477079
dispatch_degrade_test.py 耗时 0.2s（退出码 0）

############ win_tools_p0_test.py ############
[门禁·观察] win_tools_p0_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-p0-tnsic5f_  ino=2251799814634462
win_tools_p0_test.py 耗时 8.9s（退出码 0）

############ budget_forecast_test.py ############
budget_forecast_test.py 耗时 0.2s（退出码 0）

############ check_launchers_test.py ############
check_launchers_test.py 耗时 1.8s（退出码 1）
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
    Ran 7 tests in 1.584s
    
    FAILED (failures=1)
    === XLLY 四端启动器一致性校验 ===
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-w2gpc7nc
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
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-hykj_510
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
    根：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-l2ejhojn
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
    
    [*] JSON：C:\xlly\xlly-portable\runtime\tmp\xlly-launcher-check-l2ejhojn\out\launchers.json
---- check_launchers_test.py stdout 结束 ----

############ context_budget_trim_test.py ############
[门禁·观察] context_budget_trim_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cb-handle-tjku5qrc  ino=2814749768055787
    [+] [dir] root-tmp:xlly-contextbudget-5s29se6p  ino=4503599628319712
context_budget_trim_test.py 耗时 108.2s（退出码 0）

############ eval_capability_split_test.py ############
eval_capability_split_test.py 耗时 0.1s（退出码 0）

############ graphics_frame_test.py ############
graphics_frame_test.py 耗时 1.4s（退出码 0）

############ handoff_context_test.py ############
handoff_context_test.py 耗时 0.8s（退出码 0）

############ lessons_test.py ############
lessons_test.py 耗时 2.1s（退出码 0）

############ peer_router_test.py ############
[门禁·观察] peer_router_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-peer-router-cyrpd_3x  ino=7599824372136946
peer_router_test.py 耗时 0.2s（退出码 0）

############ resume_e2e_test.py ############
[门禁·观察] resume_e2e_test.py 临时根新增 5 项（其中同名重建 5）
    [~] [dir] repo-tmp:resume-e2e/kill-after-ledger  ino=21673573207141149
    [~] [dir] repo-tmp:resume-e2e/kill-after-return  ino=12384898975420903
    [~] [dir] repo-tmp:resume-e2e/kill-before-first  ino=18577348463323908
    [~] [dir] repo-tmp:resume-e2e/kill-during-side  ino=16325548649589611
    [~] [dir] repo-tmp:resume-e2e/reference  ino=17732923533034242
resume_e2e_test.py 耗时 5.3s（退出码 0）

############ session_lease_test.py ############
session_lease_test.py 耗时 4.8s（退出码 0）

############ task_graph_isolation_test.py ############
task_graph_isolation_test.py 耗时 1.2s（退出码 0）

############ tool_scheduler_test.py ############
[门禁·观察] tool_scheduler_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-toolsched-phbodvz9  ino=27584547718416688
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
trace_test.py 耗时 5.0s（退出码 0）

############ triggers_test.py ############
triggers_test.py 耗时 0.8s（退出码 0）

############ tui_input_multiline_test.py ############
tui_input_multiline_test.py 耗时 0.4s（退出码 0）

############ tui_monitor_v2_test.py ############
tui_monitor_v2_test.py 耗时 1.3s（退出码 0）

############ turn_budget_test.py ############
[门禁·观察] turn_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-turnbudget-svtpk34c  ino=4785074605030395
turn_budget_test.py 耗时 4.3s（退出码 0）

############ ui_zero_width_test.py ############
ui_zero_width_test.py 耗时 0.3s（退出码 0）

############ agent_router_test.py ############
agent_router_test.py 耗时 0.8s（退出码 0）

############ approval_memory_test.py ############
approval_memory_test.py 耗时 0.9s（退出码 0）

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
capability_matrix_test.py 耗时 0.4s（退出码 0）

############ capability_negotiation_test.py ############
capability_negotiation_test.py 耗时 0.4s（退出码 0）

############ checkpoint_store_test.py ############
checkpoint_store_test.py 耗时 0.8s（退出码 0）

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
dep_order_test.py 耗时 1.0s（退出码 0）

############ error_hints_test.py ############
error_hints_test.py 耗时 0.3s（退出码 0）

############ event_journal_test.py ############
event_journal_test.py 耗时 0.6s（退出码 0）

############ event_replay_test.py ############
event_replay_test.py 耗时 0.5s（退出码 0）

############ failure_ledger_test.py ############
failure_ledger_test.py 耗时 0.5s（退出码 0）

############ fuzzy_suggest_test.py ############
fuzzy_suggest_test.py 耗时 0.6s（退出码 0）

############ gfx_test.py ############
gfx_test.py 耗时 0.3s（退出码 0）

############ handoff_plan_test.py ############
handoff_plan_test.py 耗时 0.4s（退出码 0）

############ handoff_protocol_test.py ############
handoff_protocol_test.py 耗时 1.1s（退出码 0）

############ heartbeat_test.py ############
heartbeat_test.py 耗时 0.3s（退出码 0）

############ idempotency_ledger_test.py ############
idempotency_ledger_test.py 耗时 0.2s（退出码 0）

############ layout_width_test.py ############
layout_width_test.py 耗时 0.1s（退出码 0）

############ lesson_index_test.py ############
lesson_index_test.py 耗时 0.7s（退出码 0）

############ lesson_store_test.py ############
lesson_store_test.py 耗时 0.2s（退出码 0）

############ log_levels_test.py ############
log_levels_test.py 耗时 0.2s（退出码 0）

############ memory_store_test.py ############
memory_store_test.py 耗时 0.3s（退出码 0）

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
session_index_test.py 耗时 6.0s（退出码 0）

############ session_snapshot_migrate_test.py ############
session_snapshot_migrate_test.py 耗时 0.2s（退出码 0）

############ spend_predictor_test.py ############
spend_predictor_test.py 耗时 0.2s（退出码 0）

############ step_ledger_test.py ############
step_ledger_test.py 耗时 0.4s（退出码 0）

############ test_cost_model.py ############
test_cost_model.py 耗时 0.2s（退出码 0）

############ text_table_test.py ############
text_table_test.py 耗时 0.4s（退出码 0）

############ time_budget_slicer_test.py ############
time_budget_slicer_test.py 耗时 0.2s（退出码 0）

############ tool_registry_v2_test.py ############
[门禁·观察] tool_registry_v2_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-toolreg2-sub-d0yc14_v  ino=8725724278979590
    [+] [dir] root-tmp:xlly-toolreg2-sub-tpewzhky  ino=3940649674898442
    [+] [dir] root-tmp:xlly-toolreg2-sub-vzsq0hc3  ino=8725724278979591
    [+] [dir] root-tmp:xlly-toolreg2-test-el15liby  ino=34058472182938626
tool_registry_v2_test.py 耗时 1.0s（退出码 0）

############ tool_result_cache_test.py ############
tool_result_cache_test.py 耗时 0.3s（退出码 0）

############ tool_schema_test.py ############
tool_schema_test.py 耗时 0.2s（退出码 0）

############ tui_quantize_test.py ############
tui_quantize_test.py 耗时 0.4s（退出码 0）

############ tui_supervisor_test.py ############
tui_supervisor_test.py 耗时 0.2s（退出码 0）

############ tui_tool_badge_test.py ############
[门禁·观察] tui_tool_badge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_badge_f1i2lzsz  ino=5910974511873035
tui_tool_badge_test.py 耗时 0.6s（退出码 0）

############ backoff_schedule_test.py ############
backoff_schedule_test.py 耗时 0.2s（退出码 0）

############ core_context_pack_test.py ############
core_context_pack_test.py 耗时 0.2s（退出码 0）

############ device_clock_test.py ############
device_clock_test.py 耗时 0.3s（退出码 0）

############ progress_bar_test.py ############
progress_bar_test.py 耗时 0.1s（退出码 0）

############ task_queue_test.py ############
task_queue_test.py 耗时 0.2s（退出码 0）

############ session_manager_test.py ############
session_manager_test.py 耗时 1.0s（退出码 0）

############ task_graph_test.py ############
[门禁·观察] task_graph_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_task_graph_l11_7hcku31o  ino=5910974511873044
task_graph_test.py 耗时 0.5s（退出码 0）

############ panels_progress_bar_test.py ############
[门禁·观察] panels_progress_bar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progressbar-by2wkzvi  ino=8444249302268947
panels_progress_bar_test.py 耗时 0.1s（退出码 0）

############ command_completion_parity_test.py ############
command_completion_parity_test.py 耗时 0.1s（退出码 0）

############ egress_policy_test.py ############
egress_policy_test.py 耗时 0.8s（退出码 0）

############ goal_config_binding_test.py ############
goal_config_binding_test.py 耗时 0.4s（退出码 0）

############ config_provider_empty_test.py ############
[门禁·观察] config_provider_empty_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-provider-empty-h6_zisao  ino=3940649674898454
config_provider_empty_test.py 耗时 0.3s（退出码 0）

############ handoff_transport_test.py ############
[门禁·观察] handoff_transport_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-htA-kfnkjcja  ino=844424931081249
    [+] [dir] root-tmp:xlly-htB-t1kz20gd  ino=844424931081250
    [+] [dir] root-tmp:xlly-htFrame-9nyp3irn  ino=1407374884502574
    [+] [dir] root-tmp:xlly-htLocal-4j2gpxvn  ino=844424931081272
    [+] [dir] root-tmp:xlly-htMix-5d9f1n4b  ino=844424931081266
    [+] [dir] root-tmp:xlly-htTrunc-vjff94u6  ino=844424931081269
    [+] [dir] root-tmp:xlly-transport-wdcfr05s  ino=1688849861213213
handoff_transport_test.py 耗时 2.2s（退出码 0）

############ i18n_glossary_test.py ############
i18n_glossary_test.py 耗时 0.4s（退出码 0）

############ i18n_parity_test.py ############
i18n_parity_test.py 耗时 0.3s（退出码 0）

############ i18n_zh_simplified_test.py ############
i18n_zh_simplified_test.py 耗时 4.7s（退出码 0）

############ i18n_keyref_test.py ############
i18n_keyref_test.py 耗时 12.2s（退出码 0）

############ self_eval_gate_core_test.py ############
self_eval_gate_core_test.py 耗时 0.2s（退出码 0）

############ self_eval_gate_scorer_test.py ############
self_eval_gate_scorer_test.py 耗时 0.4s（退出码 0）

############ test_spinner.py ############
test_spinner.py 耗时 0.2s（退出码 0）

############ test_thinking_log.py ############
test_thinking_log.py 耗时 0.1s（退出码 0）

############ theme_tokens_test.py ############
theme_tokens_test.py 耗时 0.2s（退出码 0）

############ tools_crosscut_test.py ############
tools_crosscut_test.py 耗时 1.3s（退出码 0）

############ tools_routes_v2_test.py ############
tools_routes_v2_test.py 耗时 0.2s（退出码 0）

############ tui_box_test.py ############
tui_box_test.py 耗时 0.3s（退出码 0）

############ tui_codeblock_copy_test.py ############
tui_codeblock_copy_test.py 耗时 0.5s（退出码 0）

############ tui_dialog_width_test.py ############
tui_dialog_width_test.py 耗时 0.7s（退出码 0）

############ tui_dirty_test.py ############
tui_dirty_test.py 耗时 0.3s（退出码 0）

############ tui_drag_release_lost_test.py ############
tui_drag_release_lost_test.py 耗时 0.8s（退出码 0）

############ tui_focus_test.py ############
tui_focus_test.py 耗时 0.4s（退出码 0）

############ tui_mouse_release_test.py ############
tui_mouse_release_test.py 耗时 1.3s（退出码 0）

############ tui_perf_bench_test.py ############
tui_perf_bench_test.py 耗时 8.8s（退出码 0）

############ tui_selection_invariant_test.py ############
tui_selection_invariant_test.py 耗时 0.3s（退出码 0）

############ tui_solid_capsule_test.py ############
tui_solid_capsule_test.py 耗时 0.2s（退出码 0）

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
width_single_source_test.py 耗时 7.1s（退出码 0）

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
      "note": "manifest_test.py 耗时 2.7s（退出码 0）"
    },
    {
      "suite": "ai_docs_test.py",
      "rc": 0,
      "note": "ai_docs_test.py 耗时 15.5s（退出码 0）"
    },
    {
      "suite": "session_autoname_test.py",
      "rc": 0,
      "note": "session_autoname_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "sync_all_test.py",
      "rc": 0,
      "note": "sync_all_test.py 耗时 0.3s（退出码 0）"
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
      "note": "cli_command_registry_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "block_audit.py",
      "rc": 0,
      "note": "block_audit.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "behavior_test.py",
      "rc": 0,
      "note": "behavior_test.py 耗时 18.0s（退出码 0）"
    },
    {
      "suite": "args_validation_test.py",
      "rc": 0,
      "note": "args_validation_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "turn_admission_test.py",
      "rc": 0,
      "note": "turn_admission_test.py 耗时 2.1s（退出码 0）"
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
      "note": "context_budget_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "ctxcache_test.py",
      "rc": 0,
      "note": "ctxcache_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "context_layers_test.py",
      "rc": 0,
      "note": "context_layers_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "resume_journal_test.py",
      "rc": 0,
      "note": "resume_journal_test.py 耗时 0.5s（退出码 0）"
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
      "note": "scheduler_async_test.py 耗时 3.1s（退出码 0）"
    },
    {
      "suite": "restart_chain_test.py",
      "rc": 0,
      "note": "restart_chain_test.py 耗时 0.6s（退出码 0）"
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
      "note": "rate_limit_localhost_test.py 耗时 3.5s（退出码 0）"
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
      "note": "session_truth_test.py 耗时 1.2s（退出码 0）"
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
      "note": "eval_harness_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "eval_proactive_gate_test.py",
      "rc": 0,
      "note": "eval_proactive_gate_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "eval_memory_recall_test.py",
      "rc": 0,
      "note": "eval_memory_recall_test.py 耗时 1.8s（退出码 0）"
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
      "note": "eval_run_api_test.py 耗时 2.5s（退出码 0）"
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
      "note": "memory_layer_hint_test.py 耗时 1.5s（退出码 0）"
    },
    {
      "suite": "memory_audit_test.py",
      "rc": 0,
      "note": "memory_audit_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "memory_remediate_test.py",
      "rc": 0,
      "note": "memory_remediate_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "memory_graph_api_test.py",
      "rc": 0,
      "note": "memory_graph_api_test.py 耗时 1.0s（退出码 0）"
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
      "note": "tui_app_test.py 耗时 24.6s（退出码 0）"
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
      "note": "tui_display_bugfix_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_hit_click_bugfix_test.py",
      "rc": 0,
      "note": "tui_hit_click_bugfix_test.py 耗时 2.3s（退出码 0）"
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
      "note": "tui_code_block_copy_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_drag_abort_test.py",
      "rc": 0,
      "note": "tui_drag_abort_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tui_copy_clean_source_test.py",
      "rc": 0,
      "note": "tui_copy_clean_source_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "tui_copy_osc52_test.py",
      "rc": 0,
      "note": "tui_copy_osc52_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_session_isolation_test.py",
      "rc": 0,
      "note": "tui_session_isolation_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_native2_exit_interrupt_test.py",
      "rc": 0,
      "note": "tui_native2_exit_interrupt_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_mono_focus_test.py",
      "rc": 0,
      "note": "tui_mono_focus_test.py 耗时 0.4s（退出码 0）"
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
      "note": "read_file_offset_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_settings_binding_test.py",
      "rc": 0,
      "note": "tui_settings_binding_test.py 耗时 2.2s（退出码 0）"
    },
    {
      "suite": "tui_settings_audit_test.py",
      "rc": 0,
      "note": "tui_settings_audit_test.py 耗时 0.9s（退出码 0）"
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
      "note": "tui_render_bind_test.py 耗时 1.1s（退出码 0）"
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
      "note": "platform_concentration_test.py 耗时 8.8s（退出码 0）"
    },
    {
      "suite": "platform_capabilities_test.py",
      "rc": 0,
      "note": "platform_capabilities_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "tui_terminal_matrix_test.py",
      "rc": 0,
      "note": "tui_terminal_matrix_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_dialog_contract_test.py",
      "rc": 0,
      "note": "tui_dialog_contract_test.py 耗时 1.5s（退出码 0）"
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
      "note": "tui_footer_anchor_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "tui_escape_injection_test.py",
      "rc": 0,
      "note": "tui_escape_injection_test.py 耗时 1.3s（退出码 0）"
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
      "note": "config_toml_parse_test.py 耗时 0.3s（退出码 0）"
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
      "note": "longterm_memory_test.py 耗时 3.3s（退出码 0）"
    },
    {
      "suite": "memory_recall_rank_test.py",
      "rc": 0,
      "note": "memory_recall_rank_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "query_expand_test.py",
      "rc": 0,
      "note": "query_expand_test.py 耗时 0.5s（退出码 0）"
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
      "note": "tui_turn_visibility_test.py 耗时 0.8s（退出码 0）"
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
      "note": "tui_setting_pages_test.py 耗时 1.5s（退出码 0）"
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
      "note": "tui_mode_display_test.py 耗时 0.6s（退出码 0）"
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
      "note": "tui_ui_fixes_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_display_audit.py",
      "rc": 0,
      "note": "tui_display_audit.py 耗时 3.9s（退出码 0）"
    },
    {
      "suite": "tui_menu_audit.py",
      "rc": 0,
      "note": "tui_menu_audit.py 耗时 7.0s（退出码 0）"
    },
    {
      "suite": "tui_button_audit.py",
      "rc": 0,
      "note": "tui_button_audit.py 耗时 1.7s（退出码 0）"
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
      "note": "reasoning_guard_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "project_rules_test.py",
      "rc": 0,
      "note": "project_rules_test.py 耗时 0.5s（退出码 0）"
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
      "note": "search_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "turn_snapshot_test.py",
      "rc": 0,
      "note": "turn_snapshot_test.py 耗时 4.0s（退出码 0）"
    },
    {
      "suite": "preset_audit_test.py",
      "rc": 0,
      "note": "preset_audit_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "no_new_deps_test.py",
      "rc": 0,
      "note": "no_new_deps_test.py 耗时 4.4s（退出码 0）"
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
      "note": "compaction_stats_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "task_checkpoint_test.py",
      "rc": 0,
      "note": "task_checkpoint_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "ckg_offline_test.py",
      "rc": 0,
      "note": "ckg_offline_test.py 耗时 1.0s（退出码 0）"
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
      "note": "batch_task_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "file_diff_guard_test.py",
      "rc": 0,
      "note": "file_diff_guard_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "jobs_persistence_test.py",
      "rc": 0,
      "note": "jobs_persistence_test.py 耗时 6.0s（退出码 0）"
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
      "note": "ckg_inject_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "mode_runtime_test.py",
      "rc": 0,
      "note": "mode_runtime_test.py 耗时 4.7s（退出码 0）"
    },
    {
      "suite": "autopilot_test.py",
      "rc": 0,
      "note": "autopilot_test.py 耗时 1.9s（退出码 0）"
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
      "note": "learning_feedback_test.py 耗时 3.2s（退出码 0）"
    },
    {
      "suite": "p0_regression_test.py",
      "rc": 0,
      "note": "p0_regression_test.py 耗时 2.9s（退出码 0）"
    },
    {
      "suite": "metering_test.py",
      "rc": 0,
      "note": "metering_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "mode_api_test.py",
      "rc": 0,
      "note": "mode_api_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "engine_lock_test.py",
      "rc": 0,
      "note": "engine_lock_test.py 耗时 0.9s（退出码 0）"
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
      "note": "upgrade_v0281_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "learning_sink_test.py",
      "rc": 0,
      "note": "learning_sink_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "failure_loop_e2e_test.py",
      "rc": 0,
      "note": "failure_loop_e2e_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "atomic_write_test.py",
      "rc": 0,
      "note": "atomic_write_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "host_deps_test.py",
      "rc": 0,
      "note": "host_deps_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "goal_budget_ledger_test.py",
      "rc": 0,
      "note": "goal_budget_ledger_test.py 耗时 3.7s（退出码 0）"
    },
    {
      "suite": "goal_provider_usage_test.py",
      "rc": 0,
      "note": "goal_provider_usage_test.py 耗时 3.4s（退出码 0）"
    },
    {
      "suite": "goal_ledger_cli_test.py",
      "rc": 0,
      "note": "goal_ledger_cli_test.py 耗时 3.1s（退出码 0）"
    },
    {
      "suite": "goal_evidence_sandbox_test.py",
      "rc": 0,
      "note": "goal_evidence_sandbox_test.py 耗时 7.7s（退出码 0）"
    },
    {
      "suite": "goal_web_selfdrive_test.py",
      "rc": 0,
      "note": "goal_web_selfdrive_test.py 耗时 3.0s（退出码 0）"
    },
    {
      "suite": "goal_web_e2e_test.py",
      "rc": 0,
      "note": "goal_web_e2e_test.py 耗时 45.5s（退出码 0）"
    },
    {
      "suite": "goal_selfdrive_faults_test.py",
      "rc": 0,
      "note": "goal_selfdrive_faults_test.py 耗时 2.8s（退出码 0）"
    },
    {
      "suite": "goal_contract_doc_test.py",
      "rc": 0,
      "note": "goal_contract_doc_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "goal_longrun_soak_test.py",
      "rc": 0,
      "note": "goal_longrun_soak_test.py 耗时 3.0s（退出码 0）"
    },
    {
      "suite": "goal_runlog_verify_test.py",
      "rc": 0,
      "note": "goal_runlog_verify_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "goal_evidence_bundle_test.py",
      "rc": 0,
      "note": "goal_evidence_bundle_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "goal_ledger_chain_test.py",
      "rc": 0,
      "note": "goal_ledger_chain_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "goal_chain_anchor_test.py",
      "rc": 0,
      "note": "goal_chain_anchor_test.py 耗时 1.8s（退出码 0）"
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
      "note": "open_encoding_guard_test.py 耗时 21.6s（退出码 0）"
    },
    {
      "suite": "fd_leak_guard_test.py",
      "rc": 0,
      "note": "fd_leak_guard_test.py 耗时 7.7s（退出码 0）"
    },
    {
      "suite": "resource_leak_guard_test.py",
      "rc": 0,
      "note": "resource_leak_guard_test.py 耗时 8.1s（退出码 0）"
    },
    {
      "suite": "subprocess_timeout_guard_test.py",
      "rc": 0,
      "note": "subprocess_timeout_guard_test.py 耗时 4.3s（退出码 0）"
    },
    {
      "suite": "server_concurrency_test.py",
      "rc": 0,
      "note": "server_concurrency_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "adb_discovery_test.py",
      "rc": 0,
      "note": "adb_discovery_test.py 耗时 4.4s（退出码 0）"
    },
    {
      "suite": "atomic_write_guard_test.py",
      "rc": 0,
      "note": "atomic_write_guard_test.py 耗时 6.5s（退出码 0）"
    },
    {
      "suite": "json_read_guard_test.py",
      "rc": 0,
      "note": "json_read_guard_test.py 耗时 7.6s（退出码 0）"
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
      "note": "import_all_modules_test.py 耗时 2.8s（退出码 0），含 skip 标记"
    },
    {
      "suite": "selfcheck_report_test.py",
      "rc": 0,
      "note": "selfcheck_report_test.py 耗时 0.7s（退出码 0）"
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
      "note": "arch_reflexion_test.py 耗时 0.9s（退出码 0）"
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
      "note": "arch_frugal_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "arch_cascade_test.py",
      "rc": 0,
      "note": "arch_cascade_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "arch_tournament_test.py",
      "rc": 0,
      "note": "arch_tournament_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "arch_xlly_test.py",
      "rc": 0,
      "note": "arch_xlly_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "arch_fleet_test.py",
      "rc": 0,
      "note": "arch_fleet_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "arch_catalog_test.py",
      "rc": 0,
      "note": "arch_catalog_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "self_orchestration_test.py",
      "rc": 0,
      "note": "self_orchestration_test.py 耗时 2.0s（退出码 0）"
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
      "note": "locked_pack_test.py 耗时 5.5s（退出码 0）"
    },
    {
      "suite": "agents_lang_test.py",
      "rc": 0,
      "note": "agents_lang_test.py 耗时 11.6s（退出码 0）"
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
      "note": "agents_lang_caps_test.py 耗时 3.4s（退出码 0）"
    },
    {
      "suite": "agents_lang_handoff_test.py",
      "rc": 0,
      "note": "agents_lang_handoff_test.py 耗时 15.5s（退出码 0）"
    },
    {
      "suite": "agents_lang_discovery_test.py",
      "rc": 0,
      "note": "agents_lang_discovery_test.py 耗时 11.2s（退出码 0）"
    },
    {
      "suite": "fleet_view_test.py",
      "rc": 0,
      "note": "fleet_view_test.py 耗时 4.0s（退出码 0）"
    },
    {
      "suite": "model_routing_test.py",
      "rc": 0,
      "note": "model_routing_test.py 耗时 1.8s（退出码 0）"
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
      "note": "llm_stats_test.py 耗时 0.6s（退出码 0）"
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
      "note": "parallel_batch_test.py 耗时 1.0s（退出码 0）"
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
      "note": "memory_autorecall_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "repo_map_test.py",
      "rc": 0,
      "note": "repo_map_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "git_snapshot_test.py",
      "rc": 0,
      "note": "git_snapshot_test.py 耗时 4.4s（退出码 0）"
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
      "note": "read_symbol_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "find_symbol_test.py",
      "rc": 0,
      "note": "find_symbol_test.py 耗时 1.1s（退出码 0）"
    },
    {
      "suite": "run_single_test_test.py",
      "rc": 0,
      "note": "run_single_test_test.py 耗时 0.8s（退出码 0），含 skip 标记"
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
      "note": "mcp_client_test.py 耗时 1.7s（退出码 0）"
    },
    {
      "suite": "mcp_allowlist_test.py",
      "rc": 0,
      "note": "mcp_allowlist_test.py 耗时 1.4s（退出码 0）"
    },
    {
      "suite": "mcp_reconnect_test.py",
      "rc": 0,
      "note": "mcp_reconnect_test.py 耗时 0.5s（退出码 0）"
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
      "note": "mcp_prompts_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "mcp_project_config_test.py",
      "rc": 0,
      "note": "mcp_project_config_test.py 耗时 0.6s（退出码 0）"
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
      "note": "git_diff_test.py 耗时 4.4s（退出码 0）"
    },
    {
      "suite": "git_log_test.py",
      "rc": 0,
      "note": "git_log_test.py 耗时 9.1s（退出码 0）"
    },
    {
      "suite": "git_blame_test.py",
      "rc": 0,
      "note": "git_blame_test.py 耗时 4.4s（退出码 0）"
    },
    {
      "suite": "git_show_test.py",
      "rc": 0,
      "note": "git_show_test.py 耗时 5.4s（退出码 0）"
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
      "note": "llm_cache_stats_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "session_search_tool_test.py",
      "rc": 0,
      "note": "session_search_tool_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "session_search_surfaces_test.py",
      "rc": 0,
      "note": "session_search_surfaces_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "session_search_rank_test.py",
      "rc": 0,
      "note": "session_search_rank_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "session_fork_test.py",
      "rc": 0,
      "note": "session_fork_test.py 耗时 0.9s（退出码 0）"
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
      "note": "tool_timeout_test.py 耗时 0.7s（退出码 0）"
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
      "note": "audit_cli_test.py 耗时 95.6s（退出码 0）"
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
      "note": "no_work_gate_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "token_budget_test.py",
      "rc": 0,
      "note": "token_budget_test.py 耗时 2.0s（退出码 0）"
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
      "note": "sync_rule_extras_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "health_cross_device_test.py",
      "rc": 0,
      "note": "health_cross_device_test.py 耗时 1.9s（退出码 0）"
    },
    {
      "suite": "quickstart_plan_test.py",
      "rc": 0,
      "note": "quickstart_plan_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "dual_health_test.py",
      "rc": 0,
      "note": "dual_health_test.py 耗时 1.8s（退出码 0）"
    },
    {
      "suite": "startup_bench_test.py",
      "rc": 0,
      "note": "startup_bench_test.py 耗时 0.6s（退出码 0）"
    },
    {
      "suite": "static_scan_guard_test.py",
      "rc": 0,
      "note": "static_scan_guard_test.py 耗时 120.1s（退出码 0）"
    },
    {
      "suite": "code_budget_test.py",
      "rc": 0,
      "note": "code_budget_test.py 耗时 11.1s（退出码 0）"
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
      "note": "cost_digest_test.py 耗时 4.5s（退出码 0）"
    },
    {
      "suite": "arch_cli_test.py",
      "rc": 0,
      "note": "arch_cli_test.py 耗时 10.3s（退出码 0）"
    },
    {
      "suite": "subagent_parity_test.py",
      "rc": 0,
      "note": "subagent_parity_test.py 耗时 2.3s（退出码 0）"
    },
    {
      "suite": "subagent_lease_test.py",
      "rc": 0,
      "note": "subagent_lease_test.py 耗时 1.8s（退出码 0）"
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
      "note": "permission_goal_autopilot_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "self_git_pull_result_test.py",
      "rc": 0,
      "note": "self_git_pull_result_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "auto_approve_security_test.py",
      "rc": 0,
      "note": "auto_approve_security_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "color_block_test.py",
      "rc": 0,
      "note": "color_block_test.py 耗时 0.2s（退出码 0）"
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
      "note": "render_width_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "data_root_test.py",
      "rc": 0,
      "note": "data_root_test.py 耗时 0.7s（退出码 0）"
    },
    {
      "suite": "events_db_test.py",
      "rc": 0,
      "note": "events_db_test.py 耗时 0.3s（退出码 0）"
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
      "note": "proactive_channel_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "proactive_outbox_api_test.py",
      "rc": 0,
      "note": "proactive_outbox_api_test.py 耗时 1.2s（退出码 0）"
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
      "note": "routes_smoke_test.py 耗时 3.8s（退出码 0）"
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
      "note": "power_mapping_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "event_bus_backpressure_test.py",
      "rc": 0,
      "note": "event_bus_backpressure_test.py 耗时 10.0s（退出码 0）"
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
      "note": "test_superagent_runtime.py 耗时 10.4s（退出码 0）"
    },
    {
      "suite": "superagent_tui_test.py",
      "rc": 0,
      "note": "superagent_tui_test.py 耗时 1.8s（退出码 0）"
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
      "note": "concurrency_soak_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "test_superagent_http.py",
      "rc": 0,
      "note": "test_superagent_http.py 耗时 2.0s（退出码 0）"
    },
    {
      "suite": "task_honesty_test.py",
      "rc": 0,
      "note": "task_honesty_test.py 耗时 5.1s（退出码 0）"
    },
    {
      "suite": "tool_args_contract_test.py",
      "rc": 0,
      "note": "tool_args_contract_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tool_result_honesty_test.py",
      "rc": 0,
      "note": "tool_result_honesty_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tools_mobile_honesty_test.py",
      "rc": 0,
      "note": "tools_mobile_honesty_test.py 耗时 4.8s（退出码 0）"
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
      "note": "config_tools_redaction_test.py 耗时 10.3s（退出码 0）"
    },
    {
      "suite": "permission_matrix_test.py",
      "rc": 0,
      "note": "permission_matrix_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "permission_option_semantics_test.py",
      "rc": 0,
      "note": "permission_option_semantics_test.py 耗时 1.0s（退出码 0）"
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
      "note": "orphan_modules_test.py 耗时 5.0s（退出码 0）"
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
      "note": "turn_events_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "plugin_trust_test.py",
      "rc": 0,
      "note": "plugin_trust_test.py 耗时 0.5s（退出码 0）"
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
      "note": "memory_schema_test.py 耗时 3.7s（退出码 0）"
    },
    {
      "suite": "team_board_test.py",
      "rc": 0,
      "note": "team_board_test.py 耗时 1.9s（退出码 0）"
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
      "note": "tui_settings_split_test.py 耗时 1.0s（退出码 0）"
    },
    {
      "suite": "tui_paste_merge_test.py",
      "rc": 0,
      "note": "tui_paste_merge_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tui_ctx_live_test.py",
      "rc": 0,
      "note": "tui_ctx_live_test.py 耗时 0.9s（退出码 0）"
    },
    {
      "suite": "tui_ask_draft_test.py",
      "rc": 0,
      "note": "tui_ask_draft_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "cli_subcommands_test.py",
      "rc": 0,
      "note": "cli_subcommands_test.py 耗时 13.6s（退出码 0）"
    },
    {
      "suite": "cli_help_snapshot_test.py",
      "rc": 0,
      "note": "cli_help_snapshot_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "data_backup_test.py",
      "rc": 0,
      "note": "data_backup_test.py 耗时 6.1s（退出码 0）"
    },
    {
      "suite": "autonomy_limits_test.py",
      "rc": 0,
      "note": "autonomy_limits_test.py 耗时 4.1s（退出码 0）"
    },
    {
      "suite": "session_handoff_e2e_test.py",
      "rc": 0,
      "note": "session_handoff_e2e_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "inflight_tool_checkpoint_test.py",
      "rc": 0,
      "note": "inflight_tool_checkpoint_test.py 耗时 2.5s（退出码 0）"
    },
    {
      "suite": "handoff_security_test.py",
      "rc": 0,
      "note": "handoff_security_test.py 耗时 1.2s（退出码 0）"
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
      "note": "win_tools_p0_test.py 耗时 8.9s（退出码 0）"
    },
    {
      "suite": "budget_forecast_test.py",
      "rc": 0,
      "note": "budget_forecast_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "check_launchers_test.py",
      "rc": 1,
      "note": "check_launchers_test.py 耗时 1.8s（退出码 1）"
    },
    {
      "suite": "context_budget_trim_test.py",
      "rc": 0,
      "note": "context_budget_trim_test.py 耗时 108.2s（退出码 0）"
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
      "note": "lessons_test.py 耗时 2.1s（退出码 0）"
    },
    {
      "suite": "peer_router_test.py",
      "rc": 0,
      "note": "peer_router_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "resume_e2e_test.py",
      "rc": 0,
      "note": "resume_e2e_test.py 耗时 5.3s（退出码 0）"
    },
    {
      "suite": "session_lease_test.py",
      "rc": 0,
      "note": "session_lease_test.py 耗时 4.8s（退出码 0）"
    },
    {
      "suite": "task_graph_isolation_test.py",
      "rc": 0,
      "note": "task_graph_isolation_test.py 耗时 1.2s（退出码 0）"
    },
    {
      "suite": "tool_scheduler_test.py",
      "rc": 1,
      "note": "tool_scheduler_test.py 耗时 2.1s（退出码 1）"
    },
    {
      "suite": "trace_test.py",
      "rc": 0,
      "note": "trace_test.py 耗时 5.0s（退出码 0）"
    },
    {
      "suite": "triggers_test.py",
      "rc": 0,
      "note": "triggers_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "tui_input_multiline_test.py",
      "rc": 0,
      "note": "tui_input_multiline_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_monitor_v2_test.py",
      "rc": 0,
      "note": "tui_monitor_v2_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "turn_budget_test.py",
      "rc": 0,
      "note": "turn_budget_test.py 耗时 4.3s（退出码 0）"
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
      "note": "capability_matrix_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "capability_negotiation_test.py",
      "rc": 0,
      "note": "capability_negotiation_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "checkpoint_store_test.py",
      "rc": 0,
      "note": "checkpoint_store_test.py 耗时 0.8s（退出码 0）"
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
      "note": "dep_order_test.py 耗时 1.0s（退出码 0）"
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
      "note": "failure_ledger_test.py 耗时 0.5s（退出码 0）"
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
      "note": "handoff_protocol_test.py 耗时 1.1s（退出码 0）"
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
      "note": "memory_store_test.py 耗时 0.3s（退出码 0）"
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
      "note": "session_index_test.py 耗时 6.0s（退出码 0）"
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
      "note": "step_ledger_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "test_cost_model.py",
      "rc": 0,
      "note": "test_cost_model.py 耗时 0.2s（退出码 0）"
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
      "note": "tui_quantize_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "tui_supervisor_test.py",
      "rc": 0,
      "note": "tui_supervisor_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tui_tool_badge_test.py",
      "rc": 0,
      "note": "tui_tool_badge_test.py 耗时 0.6s（退出码 0）"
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
      "note": "panels_progress_bar_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "command_completion_parity_test.py",
      "rc": 0,
      "note": "command_completion_parity_test.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "egress_policy_test.py",
      "rc": 0,
      "note": "egress_policy_test.py 耗时 0.8s（退出码 0）"
    },
    {
      "suite": "goal_config_binding_test.py",
      "rc": 0,
      "note": "goal_config_binding_test.py 耗时 0.4s（退出码 0）"
    },
    {
      "suite": "config_provider_empty_test.py",
      "rc": 0,
      "note": "config_provider_empty_test.py 耗时 0.3s（退出码 0）"
    },
    {
      "suite": "handoff_transport_test.py",
      "rc": 0,
      "note": "handoff_transport_test.py 耗时 2.2s（退出码 0）"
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
      "note": "i18n_zh_simplified_test.py 耗时 4.7s（退出码 0）"
    },
    {
      "suite": "i18n_keyref_test.py",
      "rc": 0,
      "note": "i18n_keyref_test.py 耗时 12.2s（退出码 0）"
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
      "note": "test_thinking_log.py 耗时 0.1s（退出码 0）"
    },
    {
      "suite": "theme_tokens_test.py",
      "rc": 0,
      "note": "theme_tokens_test.py 耗时 0.2s（退出码 0）"
    },
    {
      "suite": "tools_crosscut_test.py",
      "rc": 0,
      "note": "tools_crosscut_test.py 耗时 1.3s（退出码 0）"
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
      "note": "tui_codeblock_copy_test.py 耗时 0.5s（退出码 0）"
    },
    {
      "suite": "tui_dialog_width_test.py",
      "rc": 0,
      "note": "tui_dialog_width_test.py 耗时 0.7s（退出码 0）"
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
      "note": "tui_mouse_release_test.py 耗时 1.3s（退出码 0）"
    },
    {
      "suite": "tui_perf_bench_test.py",
      "rc": 0,
      "note": "tui_perf_bench_test.py 耗时 8.8s（退出码 0）"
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
      "note": "width_single_source_test.py 耗时 7.1s（退出码 0）"
    }
  ],
  "offline": false,
  "timeout": 120.0
}
############ 有测试失败 ############

```