# R144 QUICK 中止轮原始输出（T53 回归）

> 原日志：`quick-aborted-t53.log`；SHA256：`55FF366AA2CAEAE682393C3A5719B8771FB7351E541F4BA9B0A42527724A1AC6`。
> 运行到 tui_tool_flood 后主动停止，避免后续套件读取已修改的工作树；不是完整 QUICK 结果。

```text
[*] 解释器：C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe
[*] 测试根：C:\xlly\xlly-portable\xlly-harness
[*] 临时根：C:\xlly\xlly-portable\runtime\tmp（已强制注入 TMPDIR/TEMP/TMP）
[*] 共 575 个套件（快组）（单套件超时 120 s）
[*] adb = C:\xlly\xlly-portable\runtime\platform-tools\adb.exe（自动发现，已注入子进程 ADB/PATH）

############ smoke_test.py ############
[门禁·观察] smoke_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-smoke-token-h95ib4cb  ino=3659174698086686
smoke_test.py 耗时 1.1s（退出码 0）

############ manifest_test.py ############
manifest_test.py 耗时 3.1s（退出码 0）

############ ai_docs_test.py ############
ai_docs_test.py 耗时 15.9s（退出码 0）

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
    [+] [dir] root-tmp:xlly-taskresult-5yqr6zc5  ino=695806142429671189
agents_lang_task_result_test.py 耗时 0.3s（退出码 0）

############ secret_perm_test.py ############
secret_perm_test.py 耗时 0.3s（退出码 0）

############ cli_command_registry_test.py ############
cli_command_registry_test.py 耗时 0.7s（退出码 0）

############ block_audit.py ############
block_audit.py 耗时 0.3s（退出码 0）

############ behavior_test.py ############
behavior_test.py 耗时 29.0s（退出码 0）

############ args_validation_test.py ############
args_validation_test.py 耗时 0.7s（退出码 0）

############ turn_admission_test.py ############
turn_admission_test.py 耗时 2.2s（退出码 0）

############ tool_cache_test.py ############
tool_cache_test.py 耗时 0.7s（退出码 0）

############ proactive_test.py ############
proactive_test.py 耗时 0.8s（退出码 0）

############ context_importance_test.py ############
context_importance_test.py 耗时 0.2s（退出码 0）

############ context_budget_test.py ############
context_budget_test.py 耗时 0.7s（退出码 0）

############ ctxcache_test.py ############
ctxcache_test.py 耗时 0.9s（退出码 0）

############ context_layers_test.py ############
context_layers_test.py 耗时 0.9s（退出码 0）

############ resume_journal_test.py ############
resume_journal_test.py 耗时 0.5s（退出码 0）

############ resume_prompt_test.py ############
resume_prompt_test.py 耗时 0.3s（退出码 0）

############ step_journal_test.py ############
step_journal_test.py 耗时 0.5s（退出码 0）

############ resume_inject_test.py ############
resume_inject_test.py 耗时 0.5s（退出码 0）

############ watchdog_test.py ############
[门禁·观察] watchdog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-wd-j2au6uro  ino=707909566428229412
watchdog_test.py 耗时 0.8s（退出码 0）

############ scheduler_async_test.py ############
scheduler_async_test.py 耗时 2.8s（退出码 0）

############ restart_chain_test.py ############
restart_chain_test.py 耗时 0.6s（退出码 0）

############ api_robustness_test.py ############
api_robustness_test.py 耗时 0.3s（退出码 0）

############ server_security_test.py ############
[门禁·观察] server_security_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_sec_test_qn3h4c50  ino=748160488097853221
    [+] [dir] root-tmp:xlly_static_mime_7cxxw2jc  ino=692428442709143340
server_security_test.py 耗时 4.4s（退出码 0）

############ rate_limit_localhost_test.py ############
[门禁·观察] rate_limit_localhost_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rl_enforce_xybgwg7b  ino=689895167918747498
    [+] [dir] root-tmp:xlly_rl_exempt_2eongyoy  ino=691865492755722062
rate_limit_localhost_test.py 耗时 3.6s（退出码 0）

############ rate_limit_lan_test.py ############
rate_limit_lan_test.py 耗时 0.3s（退出码 0）

############ web_config_set_test.py ############
web_config_set_test.py 耗时 0.1s（退出码 0）

############ git_diff_route_test.py ############
[门禁·观察] git_diff_route_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-gitdiff-6xvyt350  ino=531987705984070397
git_diff_route_test.py 耗时 1.5s（退出码 0）

############ server_i18n_guard_test.py ############
server_i18n_guard_test.py 耗时 0.4s（退出码 0）

############ session_truth_test.py ############
[门禁·观察] session_truth_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sesstruth-9dden7a_  ino=530580331100517120
session_truth_test.py 耗时 1.2s（退出码 0）

############ ask_user_test.py ############
ask_user_test.py 耗时 7.3s（退出码 0）

############ ask_user_flow_test.py ############
ask_user_flow_test.py 耗时 0.2s（退出码 0）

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
cli_run_test.py 耗时 0.3s（退出码 0）

############ eval_harness_test.py ############
eval_harness_test.py 耗时 0.6s（退出码 0）

############ eval_proactive_gate_test.py ############
eval_proactive_gate_test.py 耗时 1.3s（退出码 0）

############ eval_memory_recall_test.py ############
[门禁·观察] eval_memory_recall_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-emem-kdad9c80  ino=6192449488484301
eval_memory_recall_test.py 耗时 2.4s（退出码 0）

############ eval_baseline_test.py ############
eval_baseline_test.py 耗时 2.3s（退出码 0）

############ eval_last_api_test.py ############
eval_last_api_test.py 耗时 0.9s（退出码 0）

############ eval_run_api_test.py ############
eval_run_api_test.py 耗时 2.2s（退出码 0）

############ eval_gate_test.py ############
[门禁·观察] eval_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-egate-o_klr42r  ino=24206847998047035
eval_gate_test.py 耗时 0.5s（退出码 0）

############ self_eval_gate_test.py ############
self_eval_gate_test.py 耗时 0.5s（退出码 0）

############ eval_compact_quality_test.py ############
eval_compact_quality_test.py 耗时 1.3s（退出码 0）

############ memory_noise_filter_test.py ############
memory_noise_filter_test.py 耗时 0.1s（退出码 0）

############ memory_layer_hint_test.py ############
[门禁·观察] memory_layer_hint_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lhint-y5i8sxc3  ino=9288674232382271
memory_layer_hint_test.py 耗时 1.2s（退出码 0）

############ memory_audit_test.py ############
[门禁·观察] memory_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memau-bfn61b90  ino=8444249302250308
memory_audit_test.py 耗时 1.0s（退出码 0）

############ memory_remediate_test.py ############
[门禁·观察] memory_remediate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mrem-bdg94lb9  ino=3096224744747854
memory_remediate_test.py 耗时 1.2s（退出码 0）

############ memory_graph_api_test.py ############
memory_graph_api_test.py 耗时 1.1s（退出码 0）

############ cli_slash_sessions_test.py ############
cli_slash_sessions_test.py 耗时 0.2s（退出码 0）

############ launcher_cli_test.py ############
launcher_cli_test.py 耗时 6.2s（退出码 0）

############ launcher_menu_standard_test.py ############
launcher_menu_standard_test.py 耗时 0.5s（退出码 0）

############ model_switch_test.py ############
[门禁·观察] model_switch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mswitch-536872yx  ino=1970324837905240
model_switch_test.py 耗时 8.7s（退出码 0）

############ cli_help_surface_test.py ############
cli_help_surface_test.py 耗时 0.2s（退出码 0）

############ tui_render_test.py ############
tui_render_test.py 耗时 1.4s（退出码 0）

############ tui_app_test.py ############
[门禁·观察] tui_app_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-exp-9b8yrr88  ino=844424931062638
    [+] [dir] root-tmp:xlly-fav-3sfgcv3h  ino=844424931062643
    [+] [dir] root-tmp:xlly-hist-9mktqb5y  ino=844424931062644
    [+] [dir] root-tmp:xlly-img-13iv4zpt  ino=562949954351991
    [+] [dir] root-tmp:xlly-init-6b47g5w3  ino=562949954351985
tui_app_test.py 耗时 24.5s（退出码 1）
[!!] tui_app_test.py 退出码 1
---- tui_app_test.py stdout 末尾 80/2426 行 ----
      [ok] 16/text 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[37m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/text.strong 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[97m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/inline.code 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[96m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/code.num 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[90m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/text.faint 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[90m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/error 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[91m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/ok 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[92m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/block.user 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[96m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/table.border 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[90m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/link 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'107'}, {''}, "'\\x1b[94m\\x1b[107mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/diff.del 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[95m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] 16/block.assistant 只改背景（fg 逐字节相等 / 无反显 / 带内同底且非原底）  (True, True, True, {'44'}, {''}, "'\\x1b[92m\\x1b[44mabcdef\\x1b[49m\\x1b[0m'")
      [ok] none 档：选中区间用反显标记  '\x1b[7mabc\x1b[27mdef'
      [ok] none 档：选中项与普通项字节不同  '\x1b[7mabc\x1b[27mdef'
      [ok] none 档：字符内容不变  abcdef
    
    [T206] 只作用于带内；无选区/无效选区原帧零变化
      [ok] 带外 0/1 列状态不变  ([('38;5;60', '', False), ('38;5;60', '', False)], [('38;5;60', '', False), ('38;5;60', '', False)])
      [ok] 带外 4/5 列状态不变  ([('38;5;60', '', False), ('38;5;60', '', False)], [('38;5;60', '', False), ('38;5;60', '', False)])
      [ok] 带内 2/3 列只换背景（同底、非原底、无反显）  [('38;5;60', '48;5;17', False), ('38;5;60', '48;5;17', False)]
      [ok] 无有效选区时原帧零变化（None）  (['\x1b[38;5;60mabcdef\x1b[0m', '\x1b[38;5;189mxy\x1b[0m'], ['\x1b[38;5;60mabcdef\x1b[0m', '\x1b[38;5;189mxy\x1b[0m'])
      [ok] 无有效选区时原帧零变化（{}）  (['\x1b[38;5;60mabcdef\x1b[0m', '\x1b[38;5;189mxy\x1b[0m'], ['\x1b[38;5;60mabcdef\x1b[0m', '\x1b[38;5;189mxy\x1b[0m'])
      [ok] 无有效选区时原帧零变化（{'y0': 0, 'y1': 0, 'x0': 1, 'x1': 2}）  (['\x1b[38;5;60mabcdef\x1b[0m', '\x1b[38;5;189mxy\x1b[0m'], ['\x1b[38;5;60mabcdef\x1b[0m', '\x1b[38;5;189mxy\x1b[0m'])
    
    [T207] 38 载荷不当背景；选区外还原原背景/原前景
      [ok] 38;2 前景不读成背景
      [ok] 38;5 前景不读成背景
      [ok] 48;2 背景仍识别  48;2;1;2;3
      [ok] 48;5 背景仍识别  48;5;238
      [ok] 混合序列只认真正的背景  48;2;1;2;3
      [ok] 字符内容不变  abcdef
      [ok] 选区结束还原原背景  ('\x1b[48;2;27;34;44m', "'\\x1b[38;2;216;232;242;48;2;27;34;44ma\\x1b[48;2;59;42;94mbc\\x1b[48;2;27;34;44mdef\\x1b[0m'")
      [ok] 带内已下发不同于原底的选中底  ({'48;2;59;42;94'}, '48;2;27;34;44', "'\\x1b[38;2;216;232;242;48;2;27;34;44ma\\x1b[48;2;59;42;94mbc\\x1b[48;2;27;34;44mdef\\x1b[0m'")
      [ok] 带内前景与未选中逐字节相等  (['38;2;95;113;137', '38;2;95;113;137', '38;2;95;113;137', '38;2;95;113;137', '38;2;95;113;137', '38;2;95;113;137'], ['38;2;95;113;137', '38;2;95;113;137', '38;2;95;113;137', '38;2;95;113;137', '38;2;95;113;137', '38;2;95;113;137'])
      [ok] 带内无字符增删  abcdef
      [ok] 背景载荷不当前景
      [ok] 38;2 前景载荷整体识别  38;2;63;102;128
      [ok] 38;5 前景载荷整体识别  38;5;238
      [ok] 混合序列前景仍是 38 段  38;2;1;2;3
    
    [T208] 选区 → 松手复制入口 → 剪贴板拿到纯正文
      [ok] 松手后剪贴板有内容  ['alpha beta']
      [ok] 复制拿到正文  'alpha beta'
      [ok] 复制不含 ANSI/覆盖物  'alpha beta'
    
    [T209] 选中底按档位自适应：无 fg/bg 同色 cell；最差对比度不下降
      [ok] truecolor 带内每个 cell 共用一个选中底
      [ok] truecolor 选中带内无 fg/bg 同 RGB 的 cell
      [T209] truecolor 带内最差前景对比度 = 2.220675（下界 1.670168）
      [ok] truecolor 最差对比度不低于实测下界  (2.220675071131172, 1.670168302)
      [T209] truecolor 合并带（12 角色同屏）底={'48;2;59;42;94'}
      [ok] 256 带内每个 cell 共用一个选中底
      [ok] 256 选中带内无 fg/bg 同 RGB 的 cell
      [T209] 256 带内最差前景对比度 = 2.980762（下界 2.404755）
      [ok] 256 最差对比度不低于实测下界  (2.9807617213505804, 2.4047552549)
      [T209] 256 合并带（12 角色同屏）底={'48;5;17'}
      [ok] 16 带内每个 cell 共用一个选中底
      [ok] 16 选中带内无 fg/bg 同 RGB 的 cell
      [T209] 16 带内最差前景对比度 = 4.003957（下界 4.003957）
      [ok] 16 最差对比度不低于实测下界  (4.003956500118101, 4.0039565001)
      [T209] 16 合并带（12 角色同屏）底={'44'}
    
    [T210] ui.leader_timeout 真生效：无按键到点收起 · 按键推后截止
      [ok] leader 窗口读设置 0.1  0.1
      [ok] leader 窗口夹到上界 30  30.0
      [ok] leader 窗口 0 回退默认 2.0  2.0
      [ok] leader 窗口非法值回退默认  2.0
      [ok] leader 面板打开  leader
      [ok] leader 打开写空闲截止（约 0.1 秒后）  0.09999990463256836
      [ok] leader 窗口长度已记录  0.1
      [ok] leader 按键推后截止  0.09999990463256836
      [ok] leader 按键不关面板
      [ok] leader 空闲到点自动收起
      [ok] leader 收起后清截止字段  (0.0, 0.0)
      [ok] leader 收起有瞬态提示  leader 面板已收起（0.1 秒内无按键）
      [ok] 非 leader 对话框不被误关  status
      [ok] 残留截止被清理
    
    ==============================================
    失败 1 项：工具结果正文复用 CLI result_lines
---- tui_app_test.py stdout 结束 ----

############ tui_tool_flood_test.py ############
tui_tool_flood_test.py 耗时 0.9s（退出码 0）

############ tui_semantic_color_icon_test.py ############
tui_semantic_color_icon_test.py 耗时 0.6s（退出码 0）

############ tui_table_render_test.py ############
tui_table_render_test.py 耗时 0.4s（退出码 0）

############ tui_data_table_render_test.py ############
tui_data_table_render_test.py 耗时 0.6s（退出码 0）

############ tui_display_bugfix_test.py ############
tui_display_bugfix_test.py 耗时 1.0s（退出码 0）

############ tui_hit_click_bugfix_test.py ############
[门禁·观察] tui_hit_click_bugfix_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_click_zdmojah6  ino=2251799814615929
tui_hit_click_bugfix_test.py 耗时 2.2s（退出码 0）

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
    [+] [dir] root-tmp:xlly-tui2-exit-exb31l5o  ino=2533274791326590
tui_native2_exit_interrupt_test.py 耗时 0.2s（退出码 0）

############ tui_mono_focus_test.py ############
tui_mono_focus_test.py 耗时 0.2s（退出码 0）

############ tui_focus_fg_test.py ############
tui_focus_fg_test.py 耗时 0.5s（退出码 0）

############ persona_entry_test.py ############
persona_entry_test.py 耗时 0.3s（退出码 0）

############ read_file_offset_test.py ############
read_file_offset_test.py 耗时 0.6s（退出码 0）

############ tui_settings_binding_test.py ############
tui_settings_binding_test.py 耗时 1.7s（退出码 0）

############ tui_settings_audit_test.py ############
tui_settings_audit_test.py 耗时 0.8s（退出码 0）

############ tui_perf_panel_test.py ############
[门禁·观察] tui_perf_panel_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tuiperf-3ggpk2dr  ino=5066549581722498
tui_perf_panel_test.py 耗时 0.4s（退出码 0）

############ tui_input_hygiene_test.py ############
tui_input_hygiene_test.py 耗时 0.3s（退出码 0）

############ tui_color_mode_test.py ############
tui_color_mode_test.py 耗时 0.1s（退出码 0）

############ tui_palette_test.py ############
tui_palette_test.py 耗时 0.2s（退出码 0）

############ tui_render_bind_test.py ############
tui_render_bind_test.py 耗时 1.0s（退出码 0）

############ tui_settings_full_test.py ############
tui_settings_full_test.py 耗时 1.1s（退出码 0）

############ agentlang_settings_group_test.py ############
agentlang_settings_group_test.py 耗时 0.3s（退出码 0）

############ settings_cli_tui_parity_test.py ############
settings_cli_tui_parity_test.py 耗时 0.3s（退出码 0）

############ session_chips_test.py ############
session_chips_test.py 耗时 0.7s（退出码 0）

############ tui_terminal_adapter_test.py ############
tui_terminal_adapter_test.py 耗时 0.4s（退出码 0）

############ tui_platform_guard_test.py ############
tui_platform_guard_test.py 耗时 0.1s（退出码 0）

############ platform_concentration_test.py ############
platform_concentration_test.py 耗时 9.0s（退出码 0）

############ platform_capabilities_test.py ############
platform_capabilities_test.py 耗时 0.2s（退出码 0）

############ tui_terminal_matrix_test.py ############
tui_terminal_matrix_test.py 耗时 0.2s（退出码 0）

############ tui_dialog_contract_test.py ############
tui_dialog_contract_test.py 耗时 1.5s（退出码 0）

############ tui_esc_button_test.py ############
tui_esc_button_test.py 耗时 4.2s（退出码 0）

############ tui_goal_progress_test.py ############
tui_goal_progress_test.py 耗时 0.7s（退出码 0）

############ tui_client_contract_test.py ############
tui_client_contract_test.py 耗时 1.8s（退出码 0）

############ tui_module_split_test.py ############
tui_module_split_test.py 耗时 0.5s（退出码 0）

############ tui_footer_anchor_test.py ############
tui_footer_anchor_test.py 耗时 1.0s（退出码 0）

############ tui_escape_injection_test.py ############
tui_escape_injection_test.py 耗时 1.4s（退出码 0）

############ optional_deps_test.py ############
optional_deps_test.py 耗时 4.8s（退出码 0）

############ locked_aead_test.py ############
[门禁·观察] locked_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllyaead-6xyqy6ry  ino=2533274791326601
locked_aead_test.py 耗时 3.6s（退出码 0）

############ tui_prompt_input_test.py ############
[门禁·观察] tui_prompt_input_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_prompt_input_9qnc55ei  ino=1688849861194634
    [+] [dir] root-tmp:xlly_prompt_input_qczli2ex  ino=844424931062670
    [+] [dir] root-tmp:xlly_prompt_input_xl58a3zr  ino=844424931062674
tui_prompt_input_test.py 耗时 0.7s（退出码 0）

############ client_transport_test.py ############
client_transport_test.py 耗时 4.0s（退出码 0）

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
    [+] [dir] root-tmp:xlly-ltmem-0gn6u8_v  ino=1688849861194643
longterm_memory_test.py 耗时 3.9s（退出码 0）

############ memory_recall_rank_test.py ############
[门禁·观察] memory_recall_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-memrank-alqnj8eo  ino=1407374884483993
memory_recall_rank_test.py 耗时 0.8s（退出码 0）

############ query_expand_test.py ############
[门禁·观察] query_expand_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-qexp-orrn6l8_  ino=1407374884483998
query_expand_test.py 耗时 0.6s（退出码 0）

############ memory_graph_test.py ############
memory_graph_test.py 耗时 0.4s（退出码 0）

############ tui_progress_test.py ############
[门禁·观察] tui_progress_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-progress-37tf191e  ino=3659174698169254
tui_progress_test.py 耗时 0.8s（退出码 0）

############ tui_hit_geometry_test.py ############
[门禁·观察] tui_hit_geometry_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_hit_geo_fh7jss_i  ino=844424931062702
tui_hit_geometry_test.py 耗时 1.3s（退出码 0）

############ tui_click_dispatch_test.py ############
tui_click_dispatch_test.py 耗时 0.8s（退出码 0）

############ tui_turn_visibility_test.py ############
[门禁·观察] tui_turn_visibility_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_turn_status_eahir1fe  ino=844424931062706
tui_turn_visibility_test.py 耗时 0.9s（退出码 0）

############ tui_glyph_encoding_test.py ############
[门禁·观察] tui_glyph_encoding_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_glyph_enc_gc7y74ax  ino=844424931062711
tui_glyph_encoding_test.py 耗时 0.8s（退出码 0）

############ model_add_page_test.py ############
[门禁·观察] model_add_page_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-addmodel-k4xro5hk  ino=844424931062715
    [+] [dir] root-tmp:xlly-mkey-j4nnudkw  ino=562949954352063
model_add_page_test.py 耗时 1.2s（退出码 0）

############ model_cfg_string_shape_test.py ############
[门禁·观察] model_cfg_string_shape_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgshape-eavcan1r  ino=1407374884484033
    [+] [dir] root-tmp:xlly-mkey-57kqjpwa  ino=562949954352069
model_cfg_string_shape_test.py 耗时 0.9s（退出码 0）

############ config_write_guard_test.py ############
[门禁·观察] config_write_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mkey-v44ld46k  ino=562949954352075
    [+] [dir] root-tmp:xlly-writeguard-itzev8m2  ino=1407374884484039
config_write_guard_test.py 耗时 1.5s（退出码 0）

############ web_providers_test.py ############
[门禁·观察] web_providers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-webprov-sf8xn3cg  ino=844424931062736
web_providers_test.py 耗时 2.5s（退出码 0）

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
    [+] [dir] root-tmp:xlly-mkey-9rdh10_s  ino=844424931062742
model_key_store_test.py 耗时 2.4s（退出码 0）

############ tui_depth_test.py ############
tui_depth_test.py 耗时 0.4s（退出码 0）

############ tui_mode_display_test.py ############
tui_mode_display_test.py 耗时 0.7s（退出码 0）

############ tui_auto_session_test.py ############
tui_auto_session_test.py 耗时 0.7s（退出码 0）

############ tui_block_width_test.py ############
tui_block_width_test.py 耗时 0.4s（退出码 0）

############ tui_ui_fixes_test.py ############
tui_ui_fixes_test.py 耗时 1.1s（退出码 0）

############ tui_display_audit.py ############
tui_display_audit.py 耗时 3.9s（退出码 0）

############ tui_menu_audit.py ############
tui_menu_audit.py 耗时 7.0s（退出码 0）

############ tui_button_audit.py ############
tui_button_audit.py 耗时 1.4s（退出码 0）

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
    [+] [dir] root-tmp:xllycors-93n11tjr  ino=1407374884484062
cors_allow_test.py 耗时 0.3s（退出码 0）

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
turn_snapshot_test.py 耗时 2.6s（退出码 0）

############ preset_audit_test.py ############
[门禁·观察] preset_audit_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bom_7r148rbz  ino=3940649674879971
preset_audit_test.py 耗时 0.8s（退出码 0）

############ no_new_deps_test.py ############
no_new_deps_test.py 耗时 4.5s（退出码 0）

############ double_confirm_test.py ############
double_confirm_test.py 耗时 0.1s（退出码 0）

############ compact_noise_test.py ############
compact_noise_test.py 耗时 0.7s（退出码 0）

############ compact_guard_test.py ############
[门禁·观察] compact_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cguard-aieude0x  ino=1688849861194727
compact_guard_test.py 耗时 0.2s（退出码 0）

############ compaction_stats_test.py ############
[门禁·观察] compaction_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cstat-y_ddj9tg  ino=1688849861194734
compaction_stats_test.py 耗时 0.5s（退出码 0）

############ task_checkpoint_test.py ############
task_checkpoint_test.py 耗时 0.9s（退出码 0）

############ ckg_offline_test.py ############
ckg_offline_test.py 耗时 0.9s（退出码 0）

############ offline_guard_test.py ############
offline_guard_test.py 耗时 0.4s（退出码 0）

############ plugin_state_test.py ############
plugin_state_test.py 耗时 0.4s（退出码 0）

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
ckg_inject_test.py 耗时 0.3s（退出码 0）

############ mode_runtime_test.py ############
[门禁·观察] mode_runtime_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_mode_runtime_nfpxi8zg  ino=6473924465275893
mode_runtime_test.py 耗时 5.1s（退出码 0）

############ autopilot_test.py ############
[门禁·观察] autopilot_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_autopilot_test_419jocph  ino=7036874418697221
autopilot_test.py 耗时 2.1s（退出码 0）

############ expert_team_test.py ############
[门禁·观察] expert_team_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_team_test_skf2ffe3  ino=1970324837905450
expert_team_test.py 耗时 1.2s（退出码 0）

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
    [+] [dir] root-tmp:xlly_learning_test_o3stinb8  ino=3659174698169398
learning_loop_test.py 耗时 0.7s（退出码 0）

############ learning_feedback_test.py ############
[门禁·观察] learning_feedback_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_learn2_test_faromftf  ino=1125899907773519
learning_feedback_test.py 耗时 2.8s（退出码 0）

############ p0_regression_test.py ############
[门禁·观察] p0_regression_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_p0_test_3jxve6zk  ino=2533274791326808
p0_regression_test.py 耗时 2.8s（退出码 0）

############ metering_test.py ############
[门禁·观察] metering_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_meter_test_4n7fl8kq  ino=1688849861194868
metering_test.py 耗时 1.5s（退出码 0）

############ mode_api_test.py ############
[门禁·观察] mode_api_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modeapi_test_vdofjcaa  ino=1688849861194887
mode_api_test.py 耗时 0.8s（退出码 0）

############ engine_lock_test.py ############
[门禁·观察] engine_lock_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lock_test_jox_6vk6  ino=1125899907773599
engine_lock_test.py 耗时 0.8s（退出码 0）

############ root_report_test.py ############
[门禁·观察] root_report_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_fake_home_c3v3zwup  ino=562949954352308
    [+] [dir] root-tmp:xlly_root_test_qq2ca458  ino=1125899907773616
root_report_test.py 耗时 0.2s（退出码 0）

############ goal_state_test.py ############
[门禁·观察] goal_state_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_gstate_test_t5jpjitq  ino=844424931062969
goal_state_test.py 耗时 0.5s（退出码 0）

############ upgrade_v0281_test.py ############
upgrade_v0281_test.py 耗时 1.6s（退出码 0）

############ learning_sink_test.py ############
learning_sink_test.py 耗时 0.4s（退出码 0）

############ failure_loop_e2e_test.py ############
[门禁·观察] failure_loop_e2e_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_e2e_learn_5chw4b40  ino=844424931062985
failure_loop_e2e_test.py 耗时 2.0s（退出码 0）

############ atomic_write_test.py ############
[门禁·观察] atomic_write_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomic_ws_j64kgp1z  ino=1407374884484307
atomic_write_test.py 耗时 0.4s（退出码 0）

############ host_deps_test.py ############
host_deps_test.py 耗时 2.2s（退出码 0）

############ goal_budget_ledger_test.py ############
[门禁·观察] goal_budget_ledger_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_ledger__86iq8n4  ino=1407374884484320
goal_budget_ledger_test.py 耗时 3.3s（退出码 0）

############ goal_provider_usage_test.py ############
[门禁·观察] goal_provider_usage_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_provider_xu3_u865  ino=2814749768037611
goal_provider_usage_test.py 耗时 3.2s（退出码 0）

############ goal_ledger_cli_test.py ############
[门禁·观察] goal_ledger_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_goal_cli_qd4c_3ry  ino=1407374884484395
goal_ledger_cli_test.py 耗时 4.8s（退出码 0）

############ goal_evidence_sandbox_test.py ############
[门禁·观察] goal_evidence_sandbox_test.py 临时根新增 12 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ev_nituai4i  ino=562949954352516
    [+] [dir] root-tmp:xlly_evroot_2ts5_wj5  ino=562949954352525
    [+] [dir] root-tmp:xlly_goal_ev_test_alvnax9y  ino=1688849861195084
    [+] [dir] root-tmp:xlly_out_n3dttv0_  ino=844424931063159
    [+] [dir] root-tmp:xlly_sb2_yyxbwwk4  ino=562949954352508
    [+] [dir] root-tmp:xlly_sb3_qk7p9m0z  ino=562949954352510
    [+] [dir] root-tmp:xlly_sb_un_k4d_v  ino=562949954352500
    [+] [dir] root-tmp:xlly_sbwire_o8t3c04z  ino=1125899907773834
    [+] [dir] root-tmp:xlly_sd_ev_qtta3gii  ino=562949954352560
    [+] [dir] root-tmp:xlly_sd_strict_d8374k7z  ino=844424931063240
    [+] [dir] root-tmp:xlly_sd_t14_az1l0i_g  ino=562949954352530
    [+] [dir] root-tmp:xlly_sd_t18_i2qgyvgw  ino=1688849861195243
goal_evidence_sandbox_test.py 耗时 11.4s（退出码 0）

############ goal_web_selfdrive_test.py ############
[门禁·观察] goal_web_selfdrive_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_websd_test_vc4jl5hx  ino=1125899907773972
goal_web_selfdrive_test.py 耗时 2.4s（退出码 0）

############ goal_web_e2e_test.py ############
[门禁·观察] goal_web_e2e_test.py 临时根新增 1 项（其中同名重建 1）
    [~] [file] root-tmp:xlly_e2e_server.log  ino=562949954352715
goal_web_e2e_test.py 耗时 44.8s（退出码 0）

############ goal_selfdrive_faults_test.py ############
[门禁·观察] goal_selfdrive_faults_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_faults_7n2b0qv3  ino=2814749768037080
goal_selfdrive_faults_test.py 耗时 3.3s（退出码 0）

############ goal_contract_doc_test.py ############
goal_contract_doc_test.py 耗时 0.2s（退出码 0）

############ goal_longrun_soak_test.py ############
[门禁·观察] goal_longrun_soak_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_soak_mz61ih48  ino=5629499535144584
goal_longrun_soak_test.py 耗时 2.7s（退出码 0）

############ goal_runlog_verify_test.py ############
[门禁·观察] goal_runlog_verify_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_rlv_x8a511i4  ino=2814749768038042
goal_runlog_verify_test.py 耗时 1.0s（退出码 0）

############ goal_evidence_bundle_test.py ############
[门禁·观察] goal_evidence_bundle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_bundle_quwdwh_c  ino=1688849861195457
goal_evidence_bundle_test.py 耗时 1.0s（退出码 0）

############ goal_ledger_chain_test.py ############
[门禁·观察] goal_ledger_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_lchain_ija1j1x8  ino=1125899907774187
goal_ledger_chain_test.py 耗时 1.4s（退出码 0）

############ goal_chain_anchor_test.py ############
[门禁·观察] goal_chain_anchor_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_anchor_pu1v1bh9  ino=2533274791327473
goal_chain_anchor_test.py 耗时 1.6s（退出码 0）

############ goal_anchor_token_test.py ############
[门禁·观察] goal_anchor_token_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atok_rtgywk2d  ino=1125899907774245
goal_anchor_token_test.py 耗时 1.3s（退出码 0）

############ goal_selfdrive_helpers_test.py ############
[门禁·观察] goal_selfdrive_helpers_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_helpers_5zreykoi  ino=1125899907774269
goal_selfdrive_helpers_test.py 耗时 0.4s（退出码 0）

############ goal_timeline_test.py ############
[门禁·观察] goal_timeline_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tl_uk265ihh  ino=1125899907774277
goal_timeline_test.py 耗时 0.2s（退出码 0）

############ goal_reset_test.py ############
[门禁·观察] goal_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_reset_oynkfmyt  ino=1125899907774282
goal_reset_test.py 耗时 1.0s（退出码 0）

############ goal_cli_errorpaths_test.py ############
[门禁·观察] goal_cli_errorpaths_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_errp_itqb30m_  ino=1688849861195619
goal_cli_errorpaths_test.py 耗时 0.6s（退出码 0）

############ goal_heartbeat_stop_test.py ############
goal_heartbeat_stop_test.py 耗时 0.1s（退出码 0）

############ goal_persist_cwd_test.py ############
[门禁·观察] goal_persist_cwd_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_persist_4i5qalr8  ino=1407374884484969
goal_persist_cwd_test.py 耗时 0.3s（退出码 0）

############ danger_false_positive_test.py ############
danger_false_positive_test.py 耗时 0.2s（退出码 0）

############ danger_confirm_test.py ############
danger_confirm_test.py 耗时 0.2s（退出码 0）

############ human_judgment_test.py ############
human_judgment_test.py 耗时 0.1s（退出码 0）

############ source_encoding_guard_test.py ############
source_encoding_guard_test.py 耗时 0.5s（退出码 0）

############ rich_render_guard_test.py ############
[门禁·观察] rich_render_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render_fu73nnif  ino=1125899907774318
rich_render_guard_test.py 耗时 0.2s（退出码 0）

############ render_shape_robustness_test.py ############
[门禁·观察] render_shape_robustness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_render_shape_lrclskz5  ino=844424931063667
render_shape_robustness_test.py 耗时 0.9s（退出码 0）

############ open_encoding_guard_test.py ############
open_encoding_guard_test.py 耗时 22.2s（退出码 0）

############ fd_leak_guard_test.py ############
fd_leak_guard_test.py 耗时 8.1s（退出码 0）

############ resource_leak_guard_test.py ############
[门禁·观察] resource_leak_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_resguard_sgajn9t1  ino=844424931063673
resource_leak_guard_test.py 耗时 7.9s（退出码 0）

############ subprocess_timeout_guard_test.py ############
subprocess_timeout_guard_test.py 耗时 4.6s（退出码 0）

############ server_concurrency_test.py ############
[门禁·观察] server_concurrency_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_conctest_giwgc3_d  ino=1125899907774330
server_concurrency_test.py 耗时 2.0s（退出码 0）

############ adb_discovery_test.py ############
[门禁·观察] adb_discovery_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_adbguard_goru7uvz  ino=1407374884484987
adb_discovery_test.py 耗时 4.5s（退出码 0）

############ atomic_write_guard_test.py ############
[门禁·观察] atomic_write_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_atomicguard_3bclecjx  ino=1125899907774332
atomic_write_guard_test.py 耗时 6.1s（退出码 0）

############ json_read_guard_test.py ############
[门禁·观察] json_read_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_jsonrguard_7qwngr1p  ino=1407374884484995
json_read_guard_test.py 耗时 7.6s（退出码 0）

############ env_parse_guard_test.py ############
[门禁·观察] env_parse_guard_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_envguard_vql25gv6  ino=1407374884485001
env_parse_guard_test.py 耗时 8.3s（退出码 0）

############ run_quick_env_test.py ############
run_quick_env_test.py 耗时 0.3s（退出码 0）

############ import_all_modules_test.py ############
[门禁·观察] import_all_modules_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_imp_mdkww4uf  ino=2251799814616970
import_all_modules_test.py 耗时 3.0s（退出码 0），含 skip 标记

############ selfcheck_report_test.py ############
[门禁·观察] selfcheck_report_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_selfcheck_t_9il0_c6j  ino=844424931063697
selfcheck_report_test.py 耗时 0.7s（退出码 0）

############ goal_ctrl_c_stop_test.py ############
[门禁·观察] goal_ctrl_c_stop_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlc_ov7gmq_3  ino=844424931063703
goal_ctrl_c_stop_test.py 耗时 0.9s（退出码 0）

############ goal_ctrlc_wiring_test.py ############
[门禁·观察] goal_ctrlc_wiring_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_ctrlcwire_yku7vwpk  ino=1407374884485020
goal_ctrlc_wiring_test.py 耗时 0.3s（退出码 0）

############ goal_selfcall_base_test.py ############
goal_selfcall_base_test.py 耗时 0.2s（退出码 0）

############ arch_base_test.py ############
[门禁·观察] arch_base_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_base_7na9sq5r  ino=562949954353075
arch_base_test.py 耗时 0.3s（退出码 0）

############ arch_plan_execute_test.py ############
[门禁·观察] arch_plan_execute_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_pe_5k3m3jpc  ino=562949954353082
arch_plan_execute_test.py 耗时 0.2s（退出码 0）

############ arch_reflexion_test.py ############
[门禁·观察] arch_reflexion_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_refl_f6di2c8b  ino=562949954353086
arch_reflexion_test.py 耗时 0.7s（退出码 0）

############ arch_debate_test.py ############
[门禁·观察] arch_debate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_debate_g71k_vo5  ino=1125899907774405
arch_debate_test.py 耗时 0.2s（退出码 0）

############ arch_union_test.py ############
[门禁·观察] arch_union_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_union_1oqpw7ly  ino=562949954353097
arch_union_test.py 耗时 0.2s（退出码 0）

############ arch_probe_test.py ############
[门禁·观察] arch_probe_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_probe_oppwkkon  ino=562949954353101
arch_probe_test.py 耗时 0.2s（退出码 0）

############ arch_port_test.py ############
[门禁·观察] arch_port_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_port_vnqxzgw4  ino=562949954353105
arch_port_test.py 耗时 0.2s（退出码 0）

############ arch_frugal_test.py ############
[门禁·观察] arch_frugal_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_frugal_e5y8m98v  ino=562949954353109
arch_frugal_test.py 耗时 0.7s（退出码 0）

############ arch_cascade_test.py ############
[门禁·观察] arch_cascade_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-files-tlmjqoh4  ino=281474977642467
    [+] [dir] root-tmp:xlly_arch_cascade_jpzvgm2s  ino=562949954353119
arch_cascade_test.py 耗时 0.4s（退出码 0）

############ arch_tournament_test.py ############
[门禁·观察] arch_tournament_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:tour-8brffqqy  ino=562949954353129
    [+] [dir] root-tmp:tour-b3vetu8e  ino=281474977642475
    [+] [dir] root-tmp:tour-bi65y_zt  ino=281474977642479
    [+] [dir] root-tmp:tour-czb3qzke  ino=281474977642478
    [+] [dir] root-tmp:tour-zr83izl_  ino=281474977642477
arch_tournament_test.py 耗时 0.3s（退出码 0）

############ arch_xlly_test.py ############
[门禁·观察] arch_xlly_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_main_xm3ejb1m  ino=562949954353137
    [+] [dir] root-tmp:xlly_gate_xvrxj660  ino=281474977642494
    [+] [dir] root-tmp:xlly_hit_so101qld  ino=281474977642491
    [+] [dir] root-tmp:xlly_miss_3fd9priw  ino=281474977642493
arch_xlly_test.py 耗时 0.9s（退出码 0）

############ arch_fleet_test.py ############
[门禁·观察] arch_fleet_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_fleet_om722zze  ino=562949954353152
arch_fleet_test.py 耗时 0.4s（退出码 0）

############ arch_catalog_test.py ############
[门禁·观察] arch_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-catalog-gmw1ehim  ino=562949954353157
arch_catalog_test.py 耗时 0.4s（退出码 0）

############ self_orchestration_test.py ############
[门禁·观察] self_orchestration_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-caps-z7xxx_w4  ino=281474977642526
    [+] [dir] root-tmp:xlly-selforch-h_k4_eiq  ino=562949954353164
self_orchestration_test.py 耗时 1.9s（退出码 0）

############ eval_pn.py ############
[门禁·观察] eval_pn.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-evalpn-gb231ebd  ino=1125899907774495
eval_pn.py 耗时 1.3s（退出码 0）

############ protocol_extra_sig_test.py ############
protocol_extra_sig_test.py 耗时 0.2s（退出码 0）

############ failure_injection_test.py ############
failure_injection_test.py 耗时 0.5s（退出码 0）

############ mcp_orchestrate_test.py ############
mcp_orchestrate_test.py 耗时 0.6s（退出码 0）

############ mcp_server_test.py ############
[门禁·观察] mcp_server_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcp-test-j9i6savn  ino=562949954353195
mcp_server_test.py 耗时 1.4s（退出码 0）

############ locked_pack_test.py ############
[门禁·观察] locked_pack_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xllylock-4jg3k3x7  ino=562949954353213
locked_pack_test.py 耗时 5.4s（退出码 0）

############ agents_lang_test.py ############
[门禁·观察] agents_lang_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-dev-_ntp62ry  ino=844424931063882
    [+] [dir] root-tmp:xlly-lang-hub-wkg0hxkc  ino=281474977642595
    [+] [dir] root-tmp:xlly-lang-pull-i73z0du5  ino=281474977642618
    [+] [dir] root-tmp:xlly-lang-s3ldbrs4  ino=1125899907774526
agents_lang_test.py 耗时 11.6s（退出码 0）

############ agents_lang_tls_test.py ############
agents_lang_tls_test.py 耗时 0.4s（退出码 0）

############ agents_lang_reliable_test.py ############
[门禁·观察] agents_lang_reliable_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-pull-ctr9k6qe  ino=1688849861195973
    [+] [dir] root-tmp:xlly-lang-rate-s6avk73t  ino=844424931063966
    [+] [dir] root-tmp:xlly-lang-rel-9asus7sr  ino=562949954353301
    [+] [dir] root-tmp:xlly-lang-replay-10oo1k29  ino=281474977642667
    [+] [dir] root-tmp:xlly-lang-secret-vvkaz9cb  ino=844424931063968
agents_lang_reliable_test.py 耗时 6.7s（退出码 0）

############ agents_lang_caps_test.py ############
[门禁·观察] agents_lang_caps_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-caps-dev-a1y2el9f  ino=281474977642715
    [+] [dir] root-tmp:xlly-lang-caps-mh392ore  ino=562949954353370
agents_lang_caps_test.py 耗时 2.0s（退出码 0）

############ agents_lang_handoff_test.py ############
[门禁·观察] agents_lang_handoff_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-handoff-_84zzs3l  ino=562949954353387
    [+] [dir] root-tmp:xlly-lang-handoff-dev-kzc6thui  ino=281474977642735
agents_lang_handoff_test.py 耗时 14.4s（退出码 0）

############ agents_lang_discovery_test.py ############
[门禁·观察] agents_lang_discovery_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-lang-discovery-dev-pevari1r  ino=281474977642837
    [+] [dir] root-tmp:xlly-lang-discovery-h1mjhxgb  ino=1125899907774730
agents_lang_discovery_test.py 耗时 10.7s（退出码 0）

############ fleet_view_test.py ############
[门禁·观察] fleet_view_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-dev-x0pt3c_y  ino=281474977642866
    [+] [dir] root-tmp:xlly-fleet-v2ezgj3l  ino=562949954353517
fleet_view_test.py 耗时 4.0s（退出码 0）

############ model_routing_test.py ############
[门禁·观察] model_routing_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:cascade-model-men315cs  ino=844424931064235
    [+] [dir] root-tmp:xlly_model_routing_qpb1wdkd  ino=562949954353557
model_routing_test.py 耗时 1.5s（退出码 0）

############ tool_schema_lean_test.py ############
[门禁·观察] tool_schema_lean_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_tool_lean_hv52p6a0  ino=1125899907774881
tool_schema_lean_test.py 耗时 0.9s（退出码 0）

############ config_knobs_test.py ############
[门禁·观察] config_knobs_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cfgknobs-lgx444tx  ino=1970324837906870
config_knobs_test.py 耗时 1.0s（退出码 0）

############ llm_retry_test.py ############
llm_retry_test.py 耗时 0.7s（退出码 0）

############ llm_stats_test.py ############
[门禁·观察] llm_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmst-3nfpbogr  ino=562949954353592
llm_stats_test.py 耗时 0.6s（退出码 0）

############ llm_degraded_chain_test.py ############
[门禁·观察] llm_degraded_chain_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-chainv-5hehre2w  ino=562949954353596
llm_degraded_chain_test.py 耗时 0.2s（退出码 0）

############ llm_events_test.py ############
[门禁·观察] llm_events_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmev-k50y6gri  ino=562949954353600
llm_events_test.py 耗时 0.5s（退出码 0）

############ fleet_readiness_test.py ############
[门禁·观察] fleet_readiness_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fleet-z1qd6dlm  ino=562949954353604
fleet_readiness_test.py 耗时 0.4s（退出码 0）

############ fleet_degrade_test.py ############
[门禁·观察] fleet_degrade_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fdeg-1fvndx4o  ino=562949954353608
fleet_degrade_test.py 耗时 0.5s（退出码 0）

############ tool_metrics_test.py ############
[门禁·观察] tool_metrics_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tmet-w450vaqg  ino=562949954353612
tool_metrics_test.py 耗时 0.7s（退出码 0）

############ tool_seq_timeout_test.py ############
[门禁·观察] tool_seq_timeout_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tseq-dgy8ig78  ino=562949954353618
tool_seq_timeout_test.py 耗时 0.7s（退出码 0）

############ tool_inflight_test.py ############
[门禁·观察] tool_inflight_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tif-p8wgegq2  ino=562949954353624
tool_inflight_test.py 耗时 1.5s（退出码 0）

############ tool_repeats_test.py ############
[门禁·观察] tool_repeats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rep-0hb8c3ya  ino=562949954353630
tool_repeats_test.py 耗时 0.9s（退出码 0）

############ parallel_batch_test.py ############
[门禁·观察] parallel_batch_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-batch-nte98j51  ino=562949954353636
parallel_batch_test.py 耗时 1.0s（退出码 0）

############ runtime_reset_test.py ############
[门禁·观察] runtime_reset_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-rr-wp_8rl2p  ino=562949954353644
runtime_reset_test.py 耗时 0.3s（退出码 0）

############ tui_pending_turn_test.py ############
[门禁·观察] tui_pending_turn_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tpend-5dvlvzmk  ino=562949954353648
tui_pending_turn_test.py 耗时 0.4s（退出码 0）

############ apply_patch_test.py ############
[门禁·观察] apply_patch_test.py 临时根新增 9 项（其中同名重建 0）
    [+] [dir] root-tmp:ap-bad-7o8c80vj  ino=281474977643011
    [+] [dir] root-tmp:ap-crlf-4agxt260  ino=281474977643020
    [+] [dir] root-tmp:ap-dry-wo5mptke  ino=562949954353662
    [+] [dir] root-tmp:ap-mod-kj1208mz  ino=281474977642997
    [+] [dir] root-tmp:ap-multi-h3kpwtne  ino=562949954353655
    [+] [dir] root-tmp:ap-path-sm9ky7un  ino=281474977643019
    [+] [dir] root-tmp:ap-tool-qi24d622  ino=281474977643024
    [+] [dir] root-tmp:ap-tx-u4dglrfu  ino=281474977643015
    [+] [dir] root-tmp:xlly-ap-hmy1m1gh  ino=562949954353652
apply_patch_test.py 耗时 0.8s（退出码 0）

############ memory_autorecall_test.py ############
[门禁·观察] memory_autorecall_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-arc-lmk9_695  ino=844424931064338
    [+] [dir] root-tmp:xlly-arc-root-84vtyfrr  ino=281474977643031
    [+] [dir] root-tmp:xlly-arc-root-hhlfzbzd  ino=4503599628302873
    [+] [dir] root-tmp:xlly-arc-root-oqze2gjq  ino=3377699721460251
    [+] [dir] root-tmp:xlly-arc-root-qkhzyhvw  ino=281474977643043
    [+] [dir] root-tmp:xlly-arc-root-v29hn8gd  ino=281474977643048
memory_autorecall_test.py 耗时 2.1s（退出码 0）

############ repo_map_test.py ############
[门禁·观察] repo_map_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rmap-f-86aouhf_  ino=281474977643066
    [+] [dir] root-tmp:rmap-i6r_ba8y  ino=562949954353695
    [+] [dir] root-tmp:rmap-l-co7wijxl  ino=281474977643087
    [+] [dir] root-tmp:rmap-t-8nlu7yjz  ino=281474977643113
    [+] [dir] root-tmp:xlly-rmap-j2x8kfhp  ino=1125899907775006
repo_map_test.py 耗时 0.9s（退出码 0）

############ git_snapshot_test.py ############
[门禁·观察] git_snapshot_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gsnap-5bvziufz  ino=281474977643276
    [+] [dir] root-tmp:gsnap-5qkfmcki  ino=562949954353823
    [+] [dir] root-tmp:gsnap-ihjih7f3  ino=281474977643135
    [+] [dir] root-tmp:gsnap-plain-_z2_bf6m  ino=562949954353926
    [+] [dir] root-tmp:gsnap-u8gaqtbq  ino=562949954353866
    [+] [dir] root-tmp:xlly-gsnap-3sqszjl7  ino=562949954353790
git_snapshot_test.py 耗时 4.3s（退出码 0）

############ verify_change_test.py ############
[门禁·观察] verify_change_test.py 临时根新增 11 项（其中同名重建 0）
    [+] [dir] root-tmp:vchg-_k03s1rn  ino=281474977643334
    [+] [dir] root-tmp:vchg-_v90b_ws  ino=281474977643322
    [+] [dir] root-tmp:vchg-bq6wp5fk  ino=281474977643341
    [+] [dir] root-tmp:vchg-mk-8ei13h43  ino=281474977643329
    [+] [dir] root-tmp:vchg-none-42nv0xkm  ino=281474977643340
    [+] [dir] root-tmp:vchg-npm-un841rwp  ino=281474977643325
    [+] [dir] root-tmp:vchg-plain-t5x455z0  ino=562949954353976
    [+] [dir] root-tmp:vchg-py-ynursakg  ino=281474977643327
    [+] [dir] root-tmp:vchg-pzf_jo6u  ino=281474977643331
    [+] [dir] root-tmp:vchg-yotugsws  ino=281474977643337
    [+] [dir] root-tmp:xlly-vchg-9tqtn2ui  ino=844424931064620
verify_change_test.py 耗时 6.0s（退出码 0）

############ code_symbols_test.py ############
[门禁·观察] code_symbols_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:csym-g-x_1nqa7y  ino=281474977643384
    [+] [dir] root-tmp:csym-jvsq0mzg  ino=281474977643350
    [+] [dir] root-tmp:csym-l-zxtlczv0  ino=281474977643376
    [+] [dir] root-tmp:csym-m-hfvaxwj5  ino=281474977643378
    [+] [dir] root-tmp:csym-s-tuj4pjsy  ino=281474977643363
    [+] [dir] root-tmp:xlly-csym-m73ty22p  ino=562949954354005
code_symbols_test.py 耗时 0.9s（退出码 0）

############ read_symbol_test.py ############
[门禁·观察] read_symbol_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rsym-c-27yzki57  ino=281474977643407
    [+] [dir] root-tmp:rsym-js-efq00vzt  ino=281474977643405
    [+] [dir] root-tmp:rsym-l-xsmi7ylr  ino=281474977643411
    [+] [dir] root-tmp:rsym-py-4xr19vfp  ino=281474977643403
    [+] [dir] root-tmp:xlly-rsym-ff7_4cej  ino=562949954354058
read_symbol_test.py 耗时 0.8s（退出码 0）

############ find_symbol_test.py ############
[门禁·观察] find_symbol_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:fsym-dqx8f78t  ino=281474977643419
    [+] [dir] root-tmp:fsym-f-gsomffge  ino=281474977643429
    [+] [dir] root-tmp:fsym-l-23s67fmv  ino=281474977643439
    [+] [dir] root-tmp:fsym-n-8c6ibjh8  ino=281474977643445
    [+] [dir] root-tmp:fsym-t-a2url11d  ino=281474977643452
    [+] [dir] root-tmp:xlly-fsym-bo0mk_li  ino=562949954354074
find_symbol_test.py 耗时 0.8s（退出码 0）

############ run_single_test_test.py ############
[门禁·观察] run_single_test_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:rsingle-p-eo3u8qqp  ino=281474977643463
    [+] [dir] root-tmp:rsingle-p-vyffx5ex  ino=281474977643473
    [+] [dir] root-tmp:rsingle-r-264l1zlc  ino=281474977643470
    [+] [dir] root-tmp:rsingle-r-6p1zp4qp  ino=281474977643482
    [+] [dir] root-tmp:rsingle-u-wp5gar09  ino=281474977643467
    [+] [dir] root-tmp:xlly-rsingle-5i_k1jwe  ino=562949954354118
run_single_test_test.py 耗时 0.7s（退出码 0），含 skip 标记

############ review_change_test.py ############
[门禁·观察] review_change_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:rvw-1lj6zzg6  ino=281474977643486
    [+] [dir] root-tmp:rvw-3yimtrxf  ino=562949954354192
    [+] [dir] root-tmp:rvw-5g33xv2g  ino=562949954354276
    [+] [dir] root-tmp:rvw-688jciid  ino=281474977643688
    [+] [dir] root-tmp:rvw-plain-ld0jgxmx  ino=562949954354178
    [+] [dir] root-tmp:rvw-tfkhvsnq  ino=562949954354228
    [+] [dir] root-tmp:xlly-rvw-42nczzy6  ino=562949954354141
review_change_test.py 耗时 4.7s（退出码 0）

############ context_pack_test.py ############
[门禁·观察] context_pack_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:cpk-5se4gjnc  ino=562949954354394
    [+] [dir] root-tmp:cpk-l-wwe4xfv4  ino=281474977643752
    [+] [dir] root-tmp:cpk-m-h_m_lg6t  ino=281474977643745
    [+] [dir] root-tmp:cpk-t-75i2tn9r  ino=281474977643766
    [+] [dir] root-tmp:xlly-cpk-j3827esa  ino=844424931065036
context_pack_test.py 耗时 0.8s（退出码 0）

############ read_lines_test.py ############
[门禁·观察] read_lines_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:rl-0oedvpee  ino=281474977643774
    [+] [dir] root-tmp:rl-e-074p9owv  ino=281474977643780
    [+] [dir] root-tmp:rl-s-t3ruv0ae  ino=281474977643776
    [+] [dir] root-tmp:rl-t-1rtuonca  ino=281474977643787
    [+] [dir] root-tmp:xlly-rl-erc47fxj  ino=562949954354429
read_lines_test.py 耗时 0.7s（退出码 0）

############ mcp_client_test.py ############
[门禁·观察] mcp_client_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-0r15_2tl  ino=281474977643797
    [+] [dir] root-tmp:mcpsrv-7mhhn0lz  ino=281474977643799
    [+] [dir] root-tmp:mcpsrv-e3hliyyu  ino=281474977643795
    [+] [dir] root-tmp:mcpsrv-risoota1  ino=281474977643793
    [+] [dir] root-tmp:mcpsrv-ssekyyhk  ino=281474977643801
    [+] [dir] root-tmp:xlly-mcpcli-_y4tsn8s  ino=562949954354445
mcp_client_test.py 耗时 1.5s（退出码 0）

############ mcp_allowlist_test.py ############
[门禁·观察] mcp_allowlist_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-mcpal-rvn_wmas  ino=562949954354459
mcp_allowlist_test.py 耗时 1.4s（退出码 0）

############ mcp_reconnect_test.py ############
[门禁·观察] mcp_reconnect_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcprc-srv-47jdnve2  ino=281474977643817
    [+] [dir] root-tmp:mcprc-srv-6ip6fyci  ino=281474977643821
    [+] [dir] root-tmp:mcprc-st-t7e4rf8i  ino=281474977643816
    [+] [dir] root-tmp:mcprc-st2-shx46wt_  ino=281474977643820
    [+] [dir] root-tmp:xlly-mcprc-hapymmef  ino=562949954354468
mcp_reconnect_test.py 耗时 0.5s（退出码 0）

############ mcp_observability_test.py ############
[门禁·观察] mcp_observability_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsrv-k0nv0ecw  ino=281474977643828
    [+] [dir] root-tmp:xlly-mcpobs-8l2an6ds  ino=562949954354480
mcp_observability_test.py 耗时 0.6s（退出码 0）

############ mcp_resources_test.py ############
[门禁·观察] mcp_resources_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpres-ac0y6gd7  ino=281474977643836
    [+] [dir] root-tmp:mcpres-wto4u792  ino=281474977643834
    [+] [dir] root-tmp:mcpres-yds3iagg  ino=281474977643838
    [+] [dir] root-tmp:xlly-mcpres-nzlo6o_7  ino=562949954354486
mcp_resources_test.py 耗时 0.5s（退出码 0）

############ mcp_prompts_test.py ############
[门禁·观察] mcp_prompts_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppr-_n1ypgmk  ino=281474977643846
    [+] [dir] root-tmp:mcppr-qn6x62vw  ino=281474977643844
    [+] [dir] root-tmp:xlly-mcppr-vf7vhkgl  ino=562949954354496
mcp_prompts_test.py 耗时 0.5s（退出码 0）

############ mcp_project_config_test.py ############
[门禁·观察] mcp_project_config_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcppj-_unctfhl  ino=281474977643863
    [+] [dir] root-tmp:mcppj-proj-_u69tq8d  ino=281474977643861
    [+] [dir] root-tmp:mcppj-proj-hzlq83iw  ino=281474977643859
    [+] [dir] root-tmp:mcppj-proj-p_b50cvf  ino=281474977643855
    [+] [dir] root-tmp:xlly-mcppj-8hvm_90v  ino=562949954354507
mcp_project_config_test.py 耗时 0.4s（退出码 0）

############ mcp_content_types_test.py ############
[门禁·观察] mcp_content_types_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpct-yk0s3rp9  ino=281474977643869
    [+] [dir] root-tmp:xlly-mcpct-rhodi5ag  ino=562949954354521
mcp_content_types_test.py 耗时 0.3s（退出码 0）

############ mcp_image_save_test.py ############
[门禁·观察] mcp_image_save_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpimg-srv-ogpetrtu  ino=281474977643883
    [+] [dir] root-tmp:xlly-mcpimg-yo0w4h89  ino=562949954354532
mcp_image_save_test.py 耗时 0.3s（退出码 0）

############ skill_catalog_test.py ############
[门禁·观察] skill_catalog_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-skc-en1cu85v  ino=562949954354542
skill_catalog_test.py 耗时 0.6s（退出码 0）

############ git_diff_test.py ############
[门禁·观察] git_diff_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gdiff-5e8xvzm5  ino=1125899907776020
    [+] [dir] root-tmp:gdiff-jwlp1mo6  ino=1125899907775972
    [+] [dir] root-tmp:gdiff-m3lm0avt  ino=281474977643921
    [+] [dir] root-tmp:gdiff-plain-v32_01ml  ino=1125899907776064
    [+] [dir] root-tmp:gdiff-ssb_dyi6  ino=281474977644117
    [+] [dir] root-tmp:gdiff-w8ddph33  ino=562949954354609
    [+] [dir] root-tmp:xlly-gdiff-86aceyq3  ino=1407374884486517
git_diff_test.py 耗时 4.8s（退出码 0）

############ git_log_test.py ############
[门禁·观察] git_log_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:glog-86co91hn  ino=1125899907776179
    [+] [dir] root-tmp:glog-_zws4o70  ino=562949954354817
    [+] [dir] root-tmp:glog-empty-ahocpwv0  ino=1125899907776406
    [+] [dir] root-tmp:glog-gby3kvk0  ino=1125899907776252
    [+] [dir] root-tmp:glog-oivzfexq  ino=281474977644475
    [+] [dir] root-tmp:glog-plain-tda95eor  ino=281474977644469
    [+] [dir] root-tmp:xlly-glog-zh3uprks  ino=1407374884486778
git_log_test.py 耗时 8.9s（退出码 0）

############ git_blame_test.py ############
[门禁·观察] git_blame_test.py 临时根新增 6 项（其中同名重建 0）
    [+] [dir] root-tmp:gblame-009imggy  ino=844424931065836
    [+] [dir] root-tmp:gblame-g0dmf9lq  ino=1125899907776579
    [+] [dir] root-tmp:gblame-ka5wvh3w  ino=281474977644685
    [+] [dir] root-tmp:gblame-plain-_h_yjsve  ino=1125899907776640
    [+] [dir] root-tmp:gblame-vcaixc24  ino=1125899907776531
    [+] [dir] root-tmp:xlly-gblame-3s08ojb8  ino=1407374884487137
git_blame_test.py 耗时 4.7s（退出码 0）

############ git_show_test.py ############
[门禁·观察] git_show_test.py 临时根新增 7 项（其中同名重建 0）
    [+] [dir] root-tmp:gshow-65fzviix  ino=281474977644930
    [+] [dir] root-tmp:gshow-empty-6afm3q_z  ino=1125899907776858
    [+] [dir] root-tmp:gshow-h2ykknpz  ino=1125899907776741
    [+] [dir] root-tmp:gshow-ovemg0qv  ino=1125899907776802
    [+] [dir] root-tmp:gshow-plain-wb8ejncn  ino=281474977644924
    [+] [dir] root-tmp:gshow-pyewpx1s  ino=844424931066046
    [+] [dir] root-tmp:xlly-gshow-g60prlrz  ino=1407374884487347
git_show_test.py 耗时 5.1s（退出码 0）

############ mcp_server_requests_test.py ############
[门禁·观察] mcp_server_requests_test.py 临时根新增 5 项（其中同名重建 0）
    [+] [dir] root-tmp:mcpsr-iqvz0h9s  ino=281474977644985
    [+] [dir] root-tmp:mcpsr-tu7vu5yx  ino=281474977644989
    [+] [dir] root-tmp:mcpsr-vj77al2l  ino=281474977644987
    [+] [dir] root-tmp:mcpsr-yxg8mrw5  ino=281474977644983
    [+] [dir] root-tmp:xlly-mcpsr-g5ks0_ga  ino=1407374884487592
mcp_server_requests_test.py 耗时 0.5s（退出码 0）

############ budget_status_test.py ############
[门禁·观察] budget_status_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-bud-lmrxfze9  ino=562949954355647
budget_status_test.py 耗时 1.0s（退出码 0）

############ llm_cache_stats_test.py ############
[门禁·观察] llm_cache_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-llmc-qu_c9gza  ino=562949954355654
llm_cache_stats_test.py 耗时 0.8s（退出码 0）

############ session_search_tool_test.py ############
[门禁·观察] session_search_tool_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-sse-anxlxen9  ino=844424931066317
session_search_tool_test.py 耗时 0.9s（退出码 0）

############ session_search_surfaces_test.py ############
[门禁·观察] session_search_surfaces_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssapi-avltizrl  ino=562949954355673
session_search_surfaces_test.py 耗时 0.2s（退出码 0）

############ session_search_rank_test.py ############
[门禁·观察] session_search_rank_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ssrank-7hwwk7nc  ino=562949954355679
session_search_rank_test.py 耗时 0.3s（退出码 0）

############ session_fork_test.py ############
[门禁·观察] session_fork_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-fork-cnw7r7is  ino=562949954355691
session_fork_test.py 耗时 0.7s（退出码 0）

############ lineage_tree_skills_stats_test.py ############
[门禁·观察] lineage_tree_skills_stats_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tree-2socqthc  ino=1125899907777010
lineage_tree_skills_stats_test.py 耗时 1.0s（退出码 0）

############ workspace_preview_test.py ############
[门禁·观察] workspace_preview_test.py 临时根新增 4 项（其中同名重建 0）
    [+] [dir] root-tmp:ws-88do_prb  ino=281474977645084
    [+] [dir] root-tmp:ws-gicu81m1  ino=281474977645081
    [+] [dir] root-tmp:ws-qqck_a7n  ino=281474977645079
    [+] [dir] root-tmp:xlly-preview-0ufkkvzq  ino=1125899907777029
workspace_preview_test.py 耗时 0.2s（退出码 0）

############ openai_bridge_test.py ############
[门禁·观察] openai_bridge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-oai-f3dgli8_  ino=562949954355742
openai_bridge_test.py 耗时 0.3s（退出码 0）

############ workspace_scoped_sessions_test.py ############
[门禁·观察] workspace_scoped_sessions_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-ws-zmcao0qp  ino=562949954355747
workspace_scoped_sessions_test.py 耗时 0.3s（退出码 0）

############ workspace_files_test.py ############
[门禁·观察] workspace_files_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:wsfiles-3g029uuc  ino=281474977645106
    [+] [dir] root-tmp:xlly-files-8v8ao8nv  ino=1125899907777066
workspace_files_test.py 耗时 0.3s（退出码 0）

############ dsh_cmds_test.py ############
[门禁·观察] dsh_cmds_test.py 临时根新增 3 项（其中同名重建 0）
    [+] [dir] root-tmp:dsh-cmds-51zq8ji7  ino=562949954355771
    [+] [dir] root-tmp:dsh-cmds-data-_hgyoo_l  ino=281474977645116
    [+] [dir] root-tmp:dsh-exp-kp6_81ff  ino=1970324837909063
dsh_cmds_test.py 耗时 0.5s（退出码 0）

############ tui_dsh_sidebar_test.py ############
[门禁·观察] tui_dsh_sidebar_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:tui-dsh-ese7x1xi  ino=562949954355792
tui_dsh_sidebar_test.py 耗时 0.5s（退出码 0）

############ mode_stop_cli_test.py ############
[门禁·观察] mode_stop_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_modestop_5rf24shs  ino=562949954355799
mode_stop_cli_test.py 耗时 0.4s（退出码 0）

############ tool_timeout_test.py ############
tool_timeout_test.py 耗时 0.8s（退出码 0）

############ steer_lifecycle_test.py ############
[门禁·观察] steer_lifecycle_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-steer-q6hqym7r  ino=844424931066459
steer_lifecycle_test.py 耗时 1.4s（退出码 0）

############ vault_cli_test.py ############
[门禁·观察] vault_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vault-0_ato5nv  ino=1125899907777123
vault_cli_test.py 耗时 0.7s（退出码 0）

############ vault_aead_test.py ############
[门禁·观察] vault_aead_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-vaead-ma56c6as  ino=562949954355829
vault_aead_test.py 耗时 1.3s（退出码 0）

############ trace_cli_test.py ############
[门禁·观察] trace_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-trace-6w_0wnq0  ino=562949954355833
trace_cli_test.py 耗时 0.2s（退出码 0）

############ audit_cli_test.py ############
[门禁·观察] audit_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-auditcli-iqkwt2vq  ino=562949954355840
audit_cli_test.py 耗时 103.2s（退出码 0）

############ knowledge_test.py ############
[门禁·观察] knowledge_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-kb-nhbpy6ec  ino=562949954355846
knowledge_test.py 耗时 0.8s（退出码 0）

############ rerank_test.py ############
rerank_test.py 耗时 0.1s（退出码 0）

############ no_work_gate_test.py ############
[门禁·观察] no_work_gate_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-nowork-47kxp8qs  ino=562949954355853
no_work_gate_test.py 耗时 3.3s（退出码 0）

############ token_budget_test.py ############
[门禁·观察] token_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-tokbudget-h7dmqsq7  ino=1125899907777175
token_budget_test.py 耗时 1.9s（退出码 0）

############ turn_context_test.py ############
turn_context_test.py 耗时 0.2s（退出码 0）

############ arch_port_multi_test.py ############
[门禁·观察] arch_port_multi_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:port-multi-5c7vcbdb  ino=281474977645246
    [+] [dir] root-tmp:xlly_port_multi_ijn5nukc  ino=1125899907777198
arch_port_multi_test.py 耗时 1.6s（退出码 0）

############ sync_rule_extras_test.py ############
[门禁·观察] sync_rule_extras_test.py 临时根新增 8 项（其中同名重建 0）
    [+] [dir] root-tmp:rule-a-74bvw_48  ino=281474977645256
    [+] [dir] root-tmp:rule-b-i9me5i4l  ino=281474977645258
    [+] [dir] root-tmp:rule-c-mh1_dwtv  ino=281474977645260
    [+] [dir] root-tmp:rule-d-6mmzcttr  ino=281474977645262
    [+] [dir] root-tmp:rule-e-zrxmmyow  ino=281474977645266
    [+] [dir] root-tmp:rule-junk-knzpqx6n  ino=281474977645267
    [+] [dir] root-tmp:rule-ws-fwsj_ylu  ino=562949954355904
    [+] [dir] root-tmp:tmptt1kzx11  ino=281474977645255
sync_rule_extras_test.py 耗时 0.2s（退出码 0）

############ health_cross_device_test.py ############
health_cross_device_test.py 耗时 1.6s（退出码 0）

############ quickstart_plan_test.py ############
quickstart_plan_test.py 耗时 0.1s（退出码 0）

############ dual_health_test.py ############
dual_health_test.py 耗时 1.8s（退出码 0）

############ startup_bench_test.py ############
startup_bench_test.py 耗时 0.5s（退出码 0）

############ static_scan_guard_test.py ############
[门禁·观察] static_scan_guard_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-badpy-h8c84g01  ino=562949954355928
    [+] [dir] root-tmp:xlly-ssa-l9gyx3qp  ino=844424931066580
static_scan_guard_test.py 耗时 128.1s（退出码 0）

############ code_budget_test.py ############
[门禁·观察] code_budget_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly-cov-qqdndyv7  ino=844424931066586
code_budget_test.py 耗时 10.5s（退出码 0）

############ quality_gate_test.py ############
quality_gate_test.py 耗时 0.1s（退出码 0），含 skip 标记

############ arch_menu_test.py ############
arch_menu_test.py 耗时 0.8s（退出码 0）

############ cost_digest_test.py ############
[门禁·观察] cost_digest_test.py 临时根新增 2 项（其中同名重建 0）
    [+] [dir] root-tmp:digest-6rwlgcha  ino=844424931066700
    [+] [dir] root-tmp:digest-fp-5yvytrpz  ino=1688849861198665
cost_digest_test.py 耗时 4.4s（退出码 0）

############ arch_cli_test.py ############
[门禁·观察] arch_cli_test.py 临时根新增 1 项（其中同名重建 0）
    [+] [dir] root-tmp:xlly_arch_cli_f4lrb1qi  ino=844424931066702
arch_cli_test.py 耗时 10.5s（退出码 0）

############ subagent_parity_test.py ############

```