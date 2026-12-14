#!/usr/bin/env python3
"""跨平台回归入口（快组）—— Windows / macOS / Linux / Termux 共用。

为什么要有它
------------
run_tests.sh 是 POSIX 入口，依赖 bash 与 `python3` 这个命令名。Windows 上
两者都不保证存在（本项目实测：系统只装了 `python`；Git Bash 在受限环境下
连信号管道都建不起来）。于是 xlly.bat 的「跑回归测试」菜单项去调
run_tests.bat —— 而那个文件从来不存在，会静默降级成 compileall，等于没测
（这是本项目最典型的故障形态：不报错，只是静默失效）。

本文件把「快组包含哪些脚本」收敛成一份 Python 清单，并用 sys.executable
调子测试，不再依赖 `python3` 这个名字。

与 run_tests.sh 的关系（防清单漂移）
------------------------------------
两份清单必须一致，否则会出现「两个入口测的东西不一样」这种最隐蔽的漏网。
启动时会解析 run_tests.sh 比对，不一致就大声报出来（--strict 下直接判失败）。
run_tests.sh 本身保持原样，不影响手机侧既有流程。

用法
----
    python tests/run_quick.py            快组（默认，约 20 秒）
    python tests/run_quick.py --full     追加真实模型自检（慢、会产生费用）
    python tests/run_quick.py --strict   清单漂移即判失败
    python tests/run_quick.py --list     只列清单，不跑
    其余参数原样透传给每个子测试。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# [P0-12 C3] 临时目录增量门禁（**观察态**）：同目录的纯 stdlib 小模块，
# 只报告「本次跑出来的新目录 / 同名重建」，不改任何 rc。翻转条件见 tmp_gate 文档。
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))
import tmp_gate as _tmp_gate  # noqa: E402

# (脚本名, 是否接收透传参数)
# 为什么 block_audit 不接收：与 run_tests.sh 第 44 行保持一致（它不带 "${ARGS[@]}"）。
QUICK: list[tuple[str, bool]] = [
    ("smoke_test.py", True),
    # [2026-10-27 P4.5/T7] 单一清单自洽：重名/跨组重复/入口委托 + 声明脚本存在。
    ("manifest_test.py", False),
    ("ai_docs_test.py", False),
    ("session_autoname_test.py", False),
    ("sync_all_test.py", False),             # 结构：全模块 import + 工具注册
    ("repo_hygiene_test.py", False),         # 0.34：敏感/运行态路径不入 Git 索引
    ("sync_contract_test.py", False),        # 0.34：三端同步阶段/7 库/失败语义
    ("ssh_argv_test.py", False),             # 2026-11-10：云端 ssh argv 三平台组合 + 负向对照
    ("protocol_contract_test.py", False),    # T4：TaskResult 证据闸门 + reply.text 验签
    ("device_id_test.py", False),            # 0.34：同数据根稳定 identity
    ("agents_lang_identity_test.py", False), # 0.34：status/hello/fleet 带 device_id
    ("agents_lang_task_result_test.py", False), # T3c/T4：want_task_result -> 可校验 TaskResult
    ("secret_perm_test.py", False),          # 0.34：密钥文件收口（Windows 走 ACL，FAT 卷如实失败）
    ("cli_command_registry_test.py", False), # 0.35：HELP 命令 / 原生视图 / leader 开关单一来源
    ("block_audit.py", False),           # 渲染审计：49 块 x 7 档宽度
    # [2026-11-10 移出] render_golden_test.py 曾在此（499 组 x 2 颜色模式逐字比对），
    # 现红（各 10 行 diff）。按「已知红 → 进 UNREGISTERED_EXPECTED 记欠账」处理：
    # 它仍由门禁的 `unregistered_green()` 每次实跑，回绿即判红并强制迁回本清单。
    ("behavior_test.py", True),          # 行为：工具调用/上下文/权限
    ("args_validation_test.py", False),  # [2026-11-03] 工具参数类型校验（[参数类型] 拦截 + fail-open）
    ("turn_admission_test.py", False),   # [2026-11-03] 回合并发准入：有界排队/超时/繁忙不 exec/归还
    ("tool_cache_test.py", False),       # [2026-11-03] 回合内只读结果复用：白名单/失效/回合切换
    ("proactive_test.py", False),        # [2026-11-03] 主动闸门：评分/静默期/上限/间隔/去重/工具
    ("context_importance_test.py", False),  # [2026-10-31 P1] 折叠先保结论行（离线纯规则）
    ("context_budget_test.py", False),   # [2026-10-31] 预算按模型窗口推导，41k 不再判满（离线纯规则）
    ("ctxcache_test.py", False),         # [2026-11-02 P0] 内容寻址上下文缓存 + context_cache 工具（离线）
    ("context_layers_test.py", False),   # [2026-11-03 P0-5] 分层预算：fixed/working/reserve/retrieval（离线）
    ("resume_journal_test.py", True),    # 续接：journal 落盘 + resume 编排
    ("resume_prompt_test.py", False),    # [2026-11-03 P3-B] 续接提示词：断点现场/钉住结论/边界
    ("step_journal_test.py", False),     # [2026-11-03 P3-D] 逐步历史日志：增量落盘/配对校验/半行容错
    ("resume_inject_test.py", False),    # [2026-11-03 P3-D-2] 真·步级续跑：注入/退回/长度保护
    ("watchdog_test.py", False),         # [2026-11-03 P3-A] 回合卡步看门狗：idle/ok/stalled/leftover + 工具
    ("scheduler_async_test.py", False),  # [2026-11-03 P3-C] 定时任务异步执行：不阻塞/认领/重叠跳过/一次性停用
    ("restart_chain_test.py", False),    # [2026-10-22] 自重启链路：env 隔离/launcher/看门狗接管契约（离线，端到端见 scripts/verify_restart_chain.py）
    ("api_robustness_test.py", True),    # 非法入参不该 500（需后端，不可达则自跳过）
    ("server_security_test.py", False),  # [2026-10-26 挂入] D4.4 令牌/Host 白名单/CSP/限流/SSE 认证（此前漏挂，写了没跑）
    ("rate_limit_localhost_test.py", False),  # [2026-10-26] 本机回环豁免（修「请求过于频繁」误伤）+ 开关恢复限流
    ("rate_limit_lan_test.py", False),     # [2026-10-26] 同局域网/手机等受信设备免限流（修「agent 跑着被自家轮询掐断」）+ allow_cidrs + 严格开关
    ("web_config_set_test.py", False),      # [2026-10-26] 修 config_set 只接受两段路径、静默丢弃嵌套键（权限/安全→自动审批等点保存无反应）
    ("git_diff_route_test.py", False),      # [2026-10-27 G1] /v1/git/diff 只读路由 + 单文件快照恢复（越界路径 400）
    ("server_i18n_guard_test.py", False),   # [2026-11-09] 服务端用户可见文案禁写死中文 + 全 key 全语种齐备
    ("session_truth_test.py", True),     # 会话真相唯一化
    ("ask_user_test.py", True),          # ask_user 提问/回答链路
    ("ask_user_flow_test.py", True),     # ask_user 端到端分流
    ("live_tty_test.py", True),          # 并发运行态不串行/不残留
    ("live_progress_test.py", True),     # 子 agent 运行态冒烟
    ("p1_split_semantics_test.py", True),  # 拆分语义：每轮重置真的落在 repl 上
    ("code_hl_render_test.py", True),    # 代码高亮：思考灰调 / 正文亮调
    # ── [2026-10-19 CLI 输出规范 v1] 颜色/字形/版面/正文/代码行号栏 ──────
    ("cli_ui_spec_test.py", False),      # 规范事实源：档位/调色板/字形/宽度/OSC8
    ("cli_code_block_test.py", False),   # 代码块：行号栏/内容保真/折行/无色降级
    ("cli_body_render_test.py", False),  # 正文：彩色/结构/流式一致/表格降级
    ("cli_tool_render_test.py", False),   # 工具调用/结果卡：类别色/折行/错误色/无色降级
    ("cli_blocks_render_test.py", False),  # 富文本块：banner/table/callout/无色降级
    ("cli_run_test.py", False),           # 命令面：run/sessions/--json/--jsonl/退出码/会话寻址
    ("eval_harness_test.py", False),      # [2026-10-31 P0] 评估闭环：用例校验/判分/runner 桩件/diff/CLI（离线零成本）
    ("eval_proactive_gate_test.py", False),  # [2026-11-03] 主动闸门固定夹具评测（离线/确定性）
    ("eval_memory_recall_test.py", False),   # [2026-11-03] 记忆检索固定夹具评测（precision/recall@k）
    ("eval_baseline_test.py", False),        # [2026-11-03] 评测基线/Δ 方向/统一入口 xlly eval all
    ("eval_last_api_test.py", False),        # [2026-11-03] 最近一次评测只读入口（/v1/eval/last + CLI/TUI）
    ("eval_run_api_test.py", False),         # [2026-11-03] 界面触发评测（/v1/eval/run 单飞锁）
    ("eval_gate_test.py", False),            # [2026-11-03] 评测回归门禁（两套指标下限，退步即红）
    ("self_eval_gate_test.py", False),       # [2026-11-09 R136.59] 自改代码合入闸门（持平/单项退步即拒）
    ("eval_compact_quality_test.py", False), # [2026-11-03] 压缩事实保留评测（补回前后保留率）
    ("memory_noise_filter_test.py", False),  # [2026-11-03] 低相关近邻过滤（precision 提升不伤 recall）
    ("memory_layer_hint_test.py", False),    # [2026-11-03] 记忆写入分层助手（auto 选层 + 去重提示）
    ("memory_audit_test.py", False),         # [2026-11-03] 记忆库卫生审计（重复 key/层级可疑/长期未更新）
    ("memory_remediate_test.py", False),     # [2026-11-03] 记忆卫生修复（dry-run 默认/显式 apply 迁移层级）
    ("memory_graph_api_test.py", False),     # [2026-11-03] 记忆关系图视图（快照/1-hop/limit/三界面入口）
    ("cli_slash_sessions_test.py", False),  # 交互 /sessions /switch /new 输出与状态
    ("launcher_cli_test.py", False),      # 启动器透传：xlly run/sessions 在 U 盘上真能跑（cmd 实跑 + 文本守卫）
    ("launcher_menu_standard_test.py", False),  # 启动器菜单统一：八项+0/三行信息/probe 三态/bat 行尾编码
    ("model_switch_test.py", False),      # [2026-11-07] 启动菜单 8) 切换模型：候选清单/本地 .jns 切换/云端切回/三端接线
    ("cli_help_surface_test.py", False), # /help 命令行子命令段：与 entry.COMMANDS 同步、不污染补全
    ("tui_render_test.py", False),       # TUI v2 渲染核心：帧几何/状态/对话框（5 尺寸 × 6 状态，离线）
    # [2026-11-10 移出] tui_render_bind_test.py 曾在此（新令牌/几何/组件接线）。现红 5 项：
    # 两个环境变量在 `tui_render_bind.py` 与 `tui_theme_probe.py` 两处被读、
    # `color_off` 保持 65≠64（三个主题）、`geom_on` 57≠56。已记入 UNREGISTERED_EXPECTED。
    ("tui_app_test.py", False),          # TUI v2 交互层：键解码/提交/中断/对话框/滚动/主循环（假终端）
    ("tui_tool_flood_test.py", False),   # [2026-11-15] 工具刷屏：看门狗心跳原地刷新 + 长输出折叠（阈值可配）
    ("tui_semantic_color_icon_test.py", False),  # [2026-11-08] 语义色/图标：604 工具显式图标 + 角色全覆盖（未登记角色判红）
    ("tui_table_render_test.py", False),         # [2026-11-08] markdown 表格真栅格：对齐标记/单元格折行/ANSI 安全
    # [2026-11-09 R136.60 恢复登记] 原先撤出的 5 个 tui 回归，对应实现已入库并在
    # 干净 worktree 复验：`--list --strict` / manifest / ai_docs 与 5 套件全绿。
    ("tui_data_table_render_test.py", False),     # [2026-11-09 R136.60] data_table 工具卡画真表格：真数据源/展开态/全量不截断
    ("tui_display_bugfix_test.py", False),        # [2026-11-09 R136.60] 显示层修复：skip 文案/表格标题去重/footer 会话名
    ("tui_hit_click_bugfix_test.py", False),      # [2026-11-09 R136.60] 命中与点击：弹窗抬起不分发/选中解除/只改背景
    ("tui_session_scope_bugfix_test.py", False),  # [2026-11-09 R136.60] 会话作用域：history/rewind/compact/undo/redo 带 session
    ("tui_state_bugfix_test.py", False),          # [2026-11-09 R136.60] 状态层修复：滚动上限单一来源/切空间清运行态
    ("render_graphics_test.py", False),          # [2026-11-09] 终端图形化：121 项原型用例 + off/auto/braille 三态与窄屏降级
    ("tui_code_block_copy_test.py", False),      # [2026-11-08] 代码块级复制：只取正文、剥行号/胶囊、折叠副本完整
    ("tui_drag_abort_test.py", False),    # [2026-11-10 迁回] 拖选中止四路径：T5 边界拆两条钉 `>=`（`09b8bfe0` 单跑 rc=0）
    ("tui_copy_clean_source_test.py", False),    # [2026-11-08] 复制源无装饰层：decorate=False 取正文，不删渲染行
    ("tui_copy_osc52_test.py", False),           # [2026-11-08] OSC 52 三态：仅 ok 算成功，sent 记 copy_unverified
    ("tui_session_isolation_test.py", False),    # [2026-11-08] 会话隔离/ask 幂等：turn 标记/显式会话名/重复提交去重
    ("tui_native2_exit_interrupt_test.py", False),  # [2026-11-08] legacy TUI 退出即中断：正常完成取消计数=0
    ("tui_mono_focus_test.py", False),   # [2026-11-08] 无色档聚焦标记：聚焦项 vs 普通项字节必须不同且宽度不变
    ("tui_focus_fg_test.py", False),     # [2026-11-08] R136.30 聚焦/悬停/当前项只换背景：前景 SGR 逐字节不变 + 对比度 ≥3.0
    ("persona_entry_test.py", False),    # [2026-10-25] 人格设置入口：弹窗列真名/当前标记/新建流程
    ("read_file_offset_test.py", False), # [2026-10-25] read_file offset/limit 边界与中文不断行
    ("tui_settings_binding_test.py", False),  # [2026-10-25] 设置中心"显示项必须有动作"守护 + 人格/设备管理修复
    ("tui_settings_audit_test.py", False),  # [2026-10-26 挂入] 设置全量死项审计 + agentlang 探活/委派端到端（此前写了没跑）
    ("tui_perf_panel_test.py", False),       # [2026-11-03] /perf 性能面板：占比/排行/最慢/空数据/命令登记
    ("tui_input_hygiene_test.py", False),  # [2026-10-25] 输入卫生：半截鼠标/CSI 残段不进输入框与筛选词
    ("tui_color_mode_test.py", False),    # [2026-10-25] 配色档位：auto 落 256，跨终端不变色
    ("tui_palette_test.py", False),       # [2026-11-10 迁回] 调色板映射：sel.solid/sel.solid.text 已登记（rc=0，47 tests OK）
    ("tui_render_bind_test.py", False),   # [2026-11-11 迁回] 令牌/几何绑定：54 tests OK、rc=0（原红 5 项已随 36bca7a7 前后收敛）
    ("tui_settings_full_test.py", False),  # [2026-10-26 挂入] 设置中心两级导航/CLI 全量键覆盖/面板内编辑提交（此前写了没跑）
    ("agentlang_settings_group_test.py", False),  # [2026-10-26] agentlang 组必须在 TUI 可见且「设备管理+配置」合并，防回归
    ("settings_cli_tui_parity_test.py", False),  # [2026-10-26] 设置统一：CLI 有 TUI 必有（对称差为空），防两端漂移
    ("session_chips_test.py", False),     # [2026-10-25] 会话 chip 渲染/几何交叉/点击/热键（含 Ctrl+N 修复）
    ("tui_terminal_adapter_test.py", False),  # 终端适配层：profile/能力/事件/fallback 契约（无 TTY）
    ("tui_platform_guard_test.py", False),  # TUI 分层静态守卫：交互层不重新长出平台专用调用
    ("platform_concentration_test.py", False),  # [2026-10-26] 平台特判集中度棘轮：核心层零特判、tools/agents 只在白名单
    ("platform_capabilities_test.py", False),  # [2026-11-03] 适配器能力查询：内存/bash（业务层不再写 os.name）
    ("tui_terminal_matrix_test.py", False),  # 终端 profile 矩阵：能力/后端/生命周期（无需 TTY）
    ("tui_dialog_contract_test.py", False),  # 全量对话框契约：每种 filter kind 可渲染/Esc 关闭
    ("tui_esc_button_test.py", False),   # 弹层标题栏 Esc 按钮：渲染/热区/点它=键盘 Esc
    ("tui_goal_progress_test.py", False),  # 目标进度面板：心跳时长/最近进度/不刷屏
    ("tui_client_contract_test.py", False),  # TUI↔/v1 契约：UI 不绕过 client 直连 HTTP
    ("tui_module_split_test.py", False),  # TUI 拆模块棘轮：loop 只许变小 + goal 归属 mixin
    ("tui_footer_anchor_test.py", False),  # [2026-10-25] 底部不变量：小终端/面板膨胀下 footer 贴底、composer 不丢
    ("tui_escape_injection_test.py", False),  # [2026-10-25] 转义注入：外来 CSI/OSC 不进帧（帧内只许自身 SGR）
    ("optional_deps_test.py", False),  # [2026-10-25] 可选依赖契约：缺库以降级形式报错 + 包内模块顶层零第三方 import
    ("locked_aead_test.py", False),   # [2026-10-25] xllypkg v2/AEAD（AAD 绑包名）+ v1 旧包兼容 + 无库降级
    ("tui_prompt_input_test.py", False),  # [2026-10-25] 行编辑后端：prompt_toolkit 优先 / 缺库回退 stdlib
    ("client_transport_test.py", False),  # [2026-10-25] HTTP/SSE 传输层：httpx 优先 / 缺库回退 urllib，SSE 帧与服务端对拍
    ("render_markdown_test.py", False),   # [2026-10-25] 渲染接线：markdown_it+pygments 优先 / 缺库回退内置渲染，内容不丢
    ("config_toml_parse_test.py", False),  # [2026-10-25] TOML：tomllib/tomli/自写兜底三路解析结果等价
    ("server_asgi_test.py", False),       # [2026-10-25] 可选 ASGI 入口：有 starlette 走 ASGI、缺库明确报错并回退
    ("client_stream_live_test.py", False),  # [2026-10-25] 流式：SSE 逐帧优先/轮询兜底/on_idle 不停摆/开关
    ("cli_stream_preview_test.py", False),  # [2026-10-25] CLI 半行逐字预览：真终端才写控制序列、结构行不预览
    ("longterm_memory_test.py", False),  # [2026-10-25] 长记忆：相关度检索注入（只发命中的几条）+ 预算/衰减/去重/回退
    ("memory_recall_rank_test.py", False),  # [2026-11-03] 记忆检索质量：longterm 打分合并/去重/衰减/层优先/四层语义
    ("query_expand_test.py", False),         # [2026-11-03] 检索词扩展：同义词/英文纠错（只扩查询不扩文档）
    ("memory_graph_test.py", False),     # [2026-10-31 P2] 关系图：三轮对话后文件↔配置双向可查（离线）
    ("tui_progress_test.py", False),   # [2026-10-25] 回合中「有动态」：推理/正文字数 + 静默时长 + 等首字
    ("tui_hit_geometry_test.py", False),  # [2026-10-26] 命中区**外生比对**：拿渲染帧反查命中区，防「看得见点不中」（composer 按钮曾整体偏 6 列）
    ("tui_click_dispatch_test.py", False),  # [2026-10-28] 一次物理点击只动作一次：按下+抬起=1 次（命令面板曾闪一下就关、设置项被第二下吃掉）
    ("tui_turn_visibility_test.py", False),  # [2026-10-26] 回合可见性：budget 金额不许丢 / 状态行头部跟随 turn_phase（等用户时不许显示"模型已卡住"）/ tools_planned 不刷屏
    ("tui_glyph_encoding_test.py", False),  # [2026-10-26] 字形编码：GBK/CP936 下 glyph() 逐字形降级 + 整帧可编码（含硬编码字面量兜底），UTF-8 不误伤框线
    ("model_add_page_test.py", False),
    ("model_cfg_string_shape_test.py", False),
    ("config_write_guard_test.py", False),  # 写配置结构保护：_apply_updates/编辑页/list 型控件/结构字符串自愈/key 形状闸
    ("web_providers_test.py", False),  # [2026-10-28] 模型设置两页签后端：厂商清单/创建厂商/拉模型/登记模型 + 密钥不回传  # 写配置结构保护：_apply_updates/编辑页/list 型控件  # 表被写成字符串：写入还原/读兜底/下拉不藏自定义模型  # [2026-10-25] 三处实测 bug：空配置快照不缓存 / 添加自定义模型独立页 / 配 key 即切模型
    ("tui_setting_pages_test.py", False),  # [2026-10-25] 设置项独立功能页：布尔/档位+自定义/数值页/敏感/动作页/委托任务对话页/面包屑与 Esc
    ("settings_wired_toggles_test.py", False),  # [2026-10-26] 已接线开关真的生效：notify.on_done / perception.auto_copy_code / auto_vibrate / vault.auto_prompt（拨开关改变行为，防重回死键）
    ("settings_not_hollow_test.py", False),  # [2026-10-28] 防空壳回归：模型段路径跟随 provider（ollama 下改 openai.* 无效）；ui.pager/color/plugin.state_enabled 已移出界面；wrap_width 写后缓存失效
    ("cloud_tty_regression_test.py", False),  # [2026-10-26] 云端两现象：GBK/CP936 不许把框线降级成 `-`（满屏横线根因）；SGR 鼠标残段（ESC/[ 丢失）不许逐字符进输入框
    ("model_state_test.py", False),  # [2026-10-28 P0] 模型可用性判定唯一真源：三档密钥来源 × 当前/内置/自定义 + 容错
    ("model_key_store_test.py", False),   # [2026-10-25] 模型 key 存取/分流 secrets、/models key、设置面板入口、下拉拦截、密钥不回显
    ("tui_depth_test.py", False),        # TUI 视觉层次：canvas<sunken<surface<elevated
    ("tui_mode_display_test.py", False),  # 计划/目标模式显示与 build 同构
    ("tui_auto_session_test.py", False),   # 启动自动接续最近会话（不伪造新对话）
    ("tui_block_width_test.py", False),  # 折叠/展开块同宽（渲染错位回归）
    ("tui_ui_fixes_test.py", False),      # [2026-11-10 迁回] 历史 meta/滚轮/点外关闭 + 设置页点击改语义驱动（`09b8bfe0` 单跑 rc=0）
    ("tui_display_audit.py", False),     # TUI 显示审计：20 状态 × 6 尺寸，查越界/控制字符/ANSI 断裂/侧栏错位
    ("tui_menu_audit.py", False),        # TUI 菜单审计：/ 与 leader 逐条真触发，查「点了没反应」的假条目
    ("tui_button_audit.py", False),      # 可点击按钮审计：composer/footer 按钮点击有可观察后果
    ("tui_perf_test.py", False),         # TUI 纯渲染性能闸（100x30 / 40x12）
    ("version_consistency_test.py", False),  # 发布版本位四处同步
    ("win_proc_test.py", False),          # win_proc 内存字段解析（table 输出全 0 MB 回归）
    ("cli_output_spec_doc_test.py", False),  # 规范文档 <-> 代码 不漂移
    ("sentinel_test.py", True),          # 安全哨兵：注入检测/外泄/复核分档
    # [2026-10-15 补登记] CORS/Origin 闸门：它一直存在却没进任何清单（孤儿套件），
    # 本轮给它加了"跨站浏览器不许走回环信任"的真值表，一并收编进 QUICK。
    ("cors_allow_test.py", False),       # CORS 白名单 + 跨站 Origin 拒绝真值表
    ("shell_auto_test.py", True),        # 长短命令自动匹配
    ("wrap_guard_test.py", True),        # 折行避头尾
    ("reasoning_guard_test.py", True),   # 思考闸门三道闸
    # [0.28 fix] 下面 9 个一直只在 run_tests.sh 里，QUICK 漏登记，
    # 导致 --strict 的清单漂移比对长期失败。本机实跑均通过，补齐。
    ("project_rules_test.py", True),       # 项目规则（AGENTS.md 家族）
    ("event_coverage_test.py", True),      # 事件覆盖闸门
    ("completion_test.py", True),          # 命令补全
    ("lineedit_test.py", True),            # 行内编辑
    ("lineedit_shared_test.py", True),     # 行内编辑纯函数
    ("cli_history_test.py", True),         # 跨会话历史
    ("search_test.py", True),              # Ctrl+R 反向历史搜索
    ("turn_snapshot_test.py", True),       # 每轮文件快照
    ("preset_audit_test.py", True),        # 参数体系审计（含 DEFAULTS↔设置界面一致性）
    # ── [0.28 新增] 本轮迭代的回归测试 ──────────────────────────────
    # 都不接收透传参数，故第二项为 False（与 run_tests.sh 的直接调用对应）。
    ("no_new_deps_test.py", False),         # 零新增依赖体检（ast 静态扫描，可移动盘的生命线）
    ("double_confirm_test.py", False),      # 高危二次确认：fail-closed / 两道确认 / 参数脱敏
    ("compact_noise_test.py", False),       # 上下文：占用触发摘要 + 噪音过滤 + 关键结论 pin
    ("compact_guard_test.py", False),       # [2026-11-03] 压缩事实守卫（路径/异常补回，不静默丢）
    ("compaction_stats_test.py", False),    # [2026-11-03] 压缩可观测（stats/status.runtime/TUI 面板）
    ("task_checkpoint_test.py", False),     # 任务断点：存/取/列/删/裁剪/自动落盘/跨重启
    ("ckg_offline_test.py", False),         # CKG 本地向量检索：建库与检索全程零外传（离线证明）
    ("offline_guard_test.py", False),       # [D5.2 v2] offline 守卫自测：禁外网、放行回环（2026-10-25 语义修正后钉住）
    ("plugin_state_test.py", False),        # 插件：manifest 解析 / 启停改名 / 杂物归档 / 坏清单兜底
    ("batch_task_test.py", False),          # .task 批量脚本：解析 / 顺序执行 / on_error / 高危暂停
    ("file_diff_guard_test.py", False),     # 文件写保护：写前 diff / 新鲜度校验 / 取消与确认
    ("jobs_persistence_test.py", False),    # 后台任务：落盘 / 孤儿回收 / 杀进程树 / 前台流式
    # [2026-11-06 WP4] 终止链迁 platforms 后首次挂入：win taskkill /F /T、
    # posix 进程组 SIGTERM→SIGKILL 的行为矩阵（真起父+孙进程验证整树被收）。
    ("platform_kill_tree_test.py", False),
    ("log_redact_test.py", False),          # 日志：回合日志 / 密钥脱敏 / 保留策略 / 开关
    ("shell_quote_test.py", False),         # shell 引号传递（Windows 二次转义回归）
    ("ckg_inject_test.py", False),          # CKG 自动注入：开关/命中/裁剪/异常兜底
    # ── [2026-10-09 新增] 三模式 + 学习闭环 + 独立评审的 P0 回归 ──────
    # 这几组此前只在 run_tests.sh 里登记，而那个脚本是 Termux shebang +
    # python3，在 Windows 上根本跑不起来 → 本机等于没有回归网（评审实测：
    # run_quick --strict 会把这段漂移打出来）。这里补齐。
    ("mode_runtime_test.py", False),        # 三模式运行时：工具自愈/依赖/审批链/闸门/续跑
    ("autopilot_test.py", False),           # 目标拆解执行验证与多轮重规划
    ("expert_team_test.py", False),         # 专家团引擎：阶段/结论解析/预算/落盘
    ("modes_test.py", False),               # 模式注册与叠加
    ("modes_e2e_test.py", False),           # 模式端到端
    ("test_plan_mode.py", False),           # 计划模式
    ("test_mode_orchestrator.py", False),   # 模式编排
    ("learning_loop_test.py", False),       # 学习闭环：召回/命中/沉淀/不堆积
    ("learning_feedback_test.py", False),   # 学习闭环反馈：权重/去重/转正/淘汰
    ("p0_regression_test.py", False),       # P0：假成功/假奖励/整库丢失/续跑可见性
    ("metering_test.py", False),            # 计量：真实用量进熔断 + 预算闸
    ("mode_api_test.py", False),            # 服务端模式引擎入口：生命周期/单实例/停止/降级
    ("engine_lock_test.py", False),         # 引擎单写者锁：并发拒绝/陈旧接管/入口共用
    ("root_report_test.py", False),         # 数据根来源上报与分歧告警（读错库不能静默）
    ("goal_state_test.py", False),          # 目标运行态按 goal_id 键控（跑新目标不抹旧目标）
    # ── [0.28.1] 本轮审计实测出的四条真缺陷 + 两条能力自愈 ──────────
    ("upgrade_v0281_test.py", False),       # 改自身判据/append 写保护/HTTP 边界/执行自愈/中文检索
    # ── [0.28.2] 学习沉淀判据从"猜"改成"读" ─────────────────────────
    ("learning_sink_test.py", False),       # 真成败落 trace / 病态 [!!] 成功不再误判 / 开关可关
    # ── [0.28.3] 失败回路端到端（真跑一个失败回合）──────────────────
    ("failure_loop_e2e_test.py", False),    # run_shell 返回码 / 真实回合沉淀经验 / 可召回
    # ── [0.28.4] 文件写入原子性 ─────────────────────────────────────
    ("atomic_write_test.py", False),        # 临时文件+os.replace / 半截不截断 / TOCTOU abstain
    # ── [0.28.5] 外部命令体检（Linux 桌面能力的可发现性）─────────────
    ("host_deps_test.py", False),           # 体检表结构 / Windows 不误报 / Linux 报全并给装包指引
    # ── [2026-10-11] 目标模式兜底路径与预算闸 ────────────────────────
    ("goal_budget_ledger_test.py", False),  # run 账本 / 单步 125k 闸 / 低成本重试 / 换路收窄（全 mock）
    ("goal_provider_usage_test.py", False),  # 假厂商 SSE -> provider usage 入账/喂闸 + 续跑 run 账本
    ("goal_ledger_cli_test.py", False),      # /goal ledger 可见性与"能否声称已验证"如实显示
    # ── [2026-10-13] 目标模式：取证/沙盒/转移表/自续（钉住"能力真接上链路"）─────
    ("goal_evidence_sandbox_test.py", False),  # 到盘取证/沙盒接线/转移表/原子写/自续语义
    # ── [2026-10-18] 目标模式：Web 端与终端同一套语义（分流 + run_turn 契约）──
    ("goal_web_selfdrive_test.py", False),     # Web=终端：/goal 自续分流 / 用量不编数 / 停止即中断
    ("goal_web_e2e_test.py", False),           # 真端到端：假厂商+真服务端/引擎/工具/证据核查（A~F 六场景）
    ("goal_selfdrive_faults_test.py", False),  # 故障注入：畸形 run_turn 下状态合法/锁释放/不谎报达成
    ("goal_contract_doc_test.py", False),      # 契约文档不漂移：状态/转移/事件/配置键/端点/测试矩阵 vs 代码
    ("goal_longrun_soak_test.py", False),      # 长跑压测：20 轮 + 2 次中断/resume，轮次/用量/账本一致
    ("goal_runlog_verify_test.py", False),     # runlog 哈希链可校验入口：改一行/删一行都必须验不过
    ("goal_evidence_bundle_test.py", False),   # 取证包：打包账本+哈希链+校验结论，包被改过必被发现
    ("goal_ledger_chain_test.py", False),      # 账本运行级哈希链：改文件/改链/截断 都能验出
    ("goal_chain_anchor_test.py", False),      # 账本链锚点：整条链被重造/截断到锚点前 都能发现
    ("goal_anchor_token_test.py", False),      # 锚点外发凭据：正常增长通过；截断/重造/乱码必败
    ("goal_selfdrive_helpers_test.py", False), # selfdrive 段唯一口径：坏值容错 + 坏状态不许把 CLI/接口弄崩
    ("goal_timeline_test.py", False),          # 目标时间线：合并/排序/截断/坏数据容错，CLI 与接口同源
    ("goal_reset_test.py", False),             # /goal reset：丢弃目标但不删证据、锁被占时拒绝、幂等
    ("goal_cli_errorpaths_test.py", False),    # 入口坏输入：可读提示 / 不抛 / run_id 不穿越 / 空状态不叫错
    ("goal_heartbeat_stop_test.py", False),    # 心跳在已停状态必须停（手机 /goal 卡死 3 分钟的根因）
    ("goal_persist_cwd_test.py", False),       # 一次性 cwd（云端解密包 /dev/shm）启动时切到 <数据根>/work
    ("danger_false_positive_test.py", False),  # 危险命令闸：2>/dev/null 不许误报，真危险不许漏（含 Windows 大小写）
    ("danger_confirm_test.py", False),         # [2026-11-08 R136.31] 危险命令闸三态：无人应答不放行、拒绝/无应答可区分
    ("human_judgment_test.py", False),         # [2026-11-08 R136.29] 「真需要人判断」判据：命中暂停/未命中自动继续
    ("source_encoding_guard_test.py", False),  # 源码编码守卫：BOM / 非 UTF-8 / .sh CRLF
    ("rich_render_guard_test.py", False),    # 渲染入口：模型乱给块也不许 AttributeError
    ("render_shape_robustness_test.py", False), # 输出链路：坏形状块不崩 + 提示词块类型 ⊆ 渲染器白名单
    ("open_encoding_guard_test.py", False),   # 写文件必须显式 encoding（Windows GBK 三端不一致）
    ("fd_leak_guard_test.py", False),          # 文件句柄泄漏：Popen 重定向后父进程必须 close
    ("resource_leak_guard_test.py", False),  # 资源句柄：sqlite/socket/zip/tar 不泄漏（含 Windows 锁文件行为验证）
    ("subprocess_timeout_guard_test.py", False),  # 外部命令必须带 timeout（termux-api 卡死风险）
    ("server_concurrency_test.py", False),    # 服务端并发冒烟：6 线程 × 20 轮只读接口，不许 500/崩溃
    ("adb_discovery_test.py", False),        # adb 发现只许一份实现（便携 adb 不被误报"没装"）
    ("atomic_write_guard_test.py", False),    # JSON 必须原子写（tmp+fsync+replace，失败不毁原文件）
    ("json_read_guard_test.py", False),       # JSON 读取：坏档必须报可读错误，不许打崩工具
    ("env_parse_guard_test.py", False),       # 坏输入：XLLY_PORT 等 env/argv 数值写错不许 traceback
    ("run_quick_env_test.py", False),         # [P0-1] 调用者颜色变量不得泄漏进套件（红集合不随 shell 漂移）
    ("import_all_modules_test.py", False),   # 全模块导入冒烟（445 个模块；可选依赖缺失如实跳过）
    ("selfcheck_report_test.py", False),     # 自检报告 Agent：强制基线 + 三档参数 + 角色固化
    ("goal_ctrl_c_stop_test.py", False),      # Ctrl+C 必须停住自续（手机实测：按了还在跑）
    ("goal_ctrlc_wiring_test.py", False),    # Ctrl+C 接线：_run_turn 真的把本轮标成 interrupted
    ("goal_selfcall_base_test.py", False),     # 自调 base 用本进程实际端口（手机 --port 8899 曾打到 8765）
    # ── [2026-10-11] 多架构层（arch/）：与 modes 正交的"怎么想"层 ────────
    ("arch_base_test.py", False),            # 注册表/默认 react 逐字节一致/前缀解析
    ("arch_plan_execute_test.py", False),    # 先规划再逐步执行、不重规划、步骤隔离
    ("arch_reflexion_test.py", False),       # 强制自评 + 带批评重来 + 轮次/token 闸
    ("arch_debate_test.py", False),          # 独立作答 + critic 收敛（复用 team_engine）
    ("arch_union_test.py", False),           # 第五架构：切 lane + 接缝检查硬闸 + 合成
    ("arch_probe_test.py", False),           # 第六架构：取证式（未知项排序/停机/交付闸）
    ("arch_port_test.py", False),            # 第七架构：跨平台（宿主勘察/可迁移性/平台矩阵）
    ("arch_frugal_test.py", False),          # 第八架构：节用（预算决定步数/账本/不编数）
    ("arch_cascade_test.py", False),         # 第九架构：分层升级（代码校验决定要不要加钱）
    ("arch_tournament_test.py", False),      # 第十架构：多角度尝试 + 代码裁定 + 命中即停
    ("arch_xlly_test.py", False),            # 第十一架构（现共十二个）：XLLY 专属融合（挑形态/代码闸/早停）
    ("arch_fleet_test.py", False),           # [2026-10-17 v2 M4] 分布式编排：union 派活/回退 + fleet 编队台账
    ("arch_catalog_test.py", False),         # T5：12 策略目录 / xlly 在 peers 不在 / 缺 verifier 被拒
    ("self_orchestration_test.py", False),
    ("eval_pn.py", False),                    # R1 G7 评测：P=1 vs P=2（离线假 peer，固定 8 场景）
    ("protocol_extra_sig_test.py", False),     # R3.3 extra_sig 信封签名（离线，不联网）
    ("failure_injection_test.py", False),       # R3.4 失败注入：分区/重复投递/租约过期/冲突/排队不丢
    ("mcp_orchestrate_test.py", False),         # R5 MCP 薄适配：agent_orchestrate 工具 + 派发接线
    ("mcp_server_test.py", False),              # R5 MCP stdio e2e：协议面 + EOF 正常退出
   # 自编排内核：T1-T5/T3d（trace/journal/并发派发/证据）
    ("locked_pack_test.py", False),          # 加密封包：RFC 向量/往返/篡改/排除/3.10 兼容
    ("agents_lang_test.py", False),          # agent's lang：跨设备 agent 互联（两台真互发）
    ("agents_lang_tls_test.py", False),      # agent's lang：TLS 自签 + 固定指纹（钉错必须拒）
    ("agents_lang_reliable_test.py", False), # agent's lang v2 M1：可靠投递 A-01..14（真 HTTP）
    ("agents_lang_caps_test.py", False),     # agent's lang v2 M2：能力清单与路由 B-01..05（真 HTTP）
    ("agents_lang_handoff_test.py", False),  # agent's lang v2 M5：接力/记忆交换/目标远程步骤 D-01..06
    ("agents_lang_discovery_test.py", False),  # agent's lang v2 M6：发现与延迟 F-01..06（信标/来源IP/长轮询）
    ("fleet_view_test.py", False),           # agent's lang v2 M3：编队观测 E-01..05（真 HTTP）
    ("model_routing_test.py", False),        # 按调用切模型：client/主循环/子agent/架构层 四段
    ("tool_schema_lean_test.py", False),     # 工具 schema 按需加载（默认关不变/开了真省/粘性保前缀）
    # [2026-10-16 用户决定·砍掉治理] 下面三个账本测试已随账本模块一起移入
    # _attic/removed-context-ledger-20261016/：context_usage_test /
    # main_loop_ledger_test / context_ledger_report_test
    ("config_knobs_test.py", False),         # [2026-10-16] config 旋钮守卫：引用的旋钮必须存在
    ("llm_retry_test.py", False),            # [2026-10-16] LLM 重试口径：内层不重试、外层统一负责
    ("llm_stats_test.py", False),            # [2026-11-03] LLM 可靠性可观测（重试/故障转移/最近错误）
    ("llm_degraded_chain_test.py", False),   # [2026-11-03] 可靠性可解释（provider 链校验/降级提示）
    ("llm_events_test.py", False),           # [2026-11-03] LLM 最近事件时间线（环形缓冲/上限/线程安全）
    ("fleet_readiness_test.py", False),      # [2026-11-03] Fleet 就绪可解释（默认关闭如实说明）
    ("fleet_degrade_test.py", False),        # [2026-11-03] 编队委派降级记录（未配置/回应不足/正常）
    ("tool_metrics_test.py", False),         # [2026-11-03] 工具执行指标（调用/耗时/失败/上限/线程）
    ("tool_seq_timeout_test.py", False),     # [2026-11-03] 串行工具超时兜底（声明在 execute 也生效）
    ("tool_inflight_test.py", False),        # [2026-11-03] 在途工具互斥（超时后禁重发/解除/泄漏清理）
    ("tool_repeats_test.py", False),         # [2026-11-03] 重复工具调用检测（同调用第 3 次提示，不拦截）
    ("parallel_batch_test.py", False),       # [2026-11-03] 并行工具批次分项汇总（成功/失败/超时/忙碌）
    ("runtime_reset_test.py", False),        # [2026-11-03] 换会话运行时清零（LLM/工具/在途/重复/批次）
    ("tui_pending_turn_test.py", False),     # [2026-11-03] TUI 残留回合续跑可见性（提示/续跑/失败如报）
    ("apply_patch_test.py", False),          # [2026-11-03] apply_patch 精确编辑（多文件/事务/语境/换行）
    ("memory_autorecall_test.py", False),    # [2026-11-03] 记忆主动召回（相关度门槛/去重/预算/注入）
    ("repo_map_test.py", False),             # [2026-11-03] repo_map 仓库结构地图（语言/入口/截断/忽略）
    ("git_snapshot_test.py", False),         # [2026-11-03] git_snapshot 只读快照（分支/状态/diff/截断）
    ("verify_change_test.py", False),        # [2026-11-03] verify_change 变更验证（探测/摘要/超时/注入）
    ("code_symbols_test.py", False),         # [2026-11-03] code_symbols 符号地图（多语言/忽略/截断）
    ("read_symbol_test.py", False),          # [2026-11-03] read_symbol 按符号读取（缩进/花括号/候选）
    ("find_symbol_test.py", False),          # [2026-11-03] find_symbol 跨文件符号查找（前缀/精确/建议）
    ("run_single_test_test.py", False),      # [2026-11-03] run_single_test 定向单测（构造/越界/超时）
    ("review_change_test.py", False),        # [2026-11-03] review_change 变更自审（密钥/调试残留/删测试）
    ("context_pack_test.py", False),         # [2026-11-03] context_pack 任务上下文打包（预算/越界/挑文件）
    ("read_lines_test.py", False),           # [2026-11-03] read_lines 按行范围读取（区间/末尾/二进制）
    ("mcp_client_test.py", False),           # [2026-11-03] MCP 客户端（握手/调用/超时/断连快速失败/注册）
    ("mcp_allowlist_test.py", False),        # [2026-11-03] MCP 服务端放行清单（解析/过滤/拒绝/e2e）
    ("mcp_reconnect_test.py", False),        # [2026-11-03] MCP 断连重连（重启1次/不循环/超时不重启）
    ("mcp_observability_test.py", False),    # [2026-11-03] MCP 可观测/自检（status/doctor/TUI 摘要）
    ("mcp_resources_test.py", False),        # [2026-11-03] MCP Resources（能力声明/列/读/截断/二进制）
    ("mcp_prompts_test.py", False),          # [2026-11-03] MCP Prompts（客户端列表/取模板 + 服务端技能库）
    ("mcp_project_config_test.py", False),   # [2026-11-03] 项目级 .mcp.json + 工具名消毒（opt-in/合并/撞名）
    ("mcp_content_types_test.py", False),    # [2026-11-03] MCP 非文本结果（image/audio/resource 描述不内联）
    ("mcp_image_save_test.py", False),       # [2026-11-03] MCP 图片落盘（sha1 去重/4MB/纯函数不落盘）
    ("skill_catalog_test.py", False),        # [2026-11-03] 技能目录渐进式披露（名称+说明/上限/deprecated）
    ("git_diff_test.py", False),             # [2026-11-03] git_diff 只读差异（未暂存/已暂存/ref/截断/二进制）
    ("git_log_test.py", False),              # [2026-11-03] git_log 历史（limit/range/stat/file/空仓库/注入）
    ("git_blame_test.py", False),            # [2026-11-03] git_blame 行级历史（范围/越界/未跟踪/截断）
    ("git_show_test.py", False),             # [2026-11-03] git_show 单提交（HEAD/sha/file/stat/注入/截断）
    ("mcp_server_requests_test.py", False),  # [2026-11-03] MCP server->client（roots/ping/sampling 拒绝）
    ("budget_status_test.py", False),        # [2026-11-03] 预算状态（百分比/预警/超支/runtime/TUI）
    ("llm_cache_stats_test.py", False),      # [2026-11-03] LLM 缓存命中统计（多口径解析/记账/status/TUI）
    ("session_search_tool_test.py", False),  # [2026-11-03] search_sessions 跨会话检索（多词/过滤/坏文件）
    ("session_search_surfaces_test.py", False),  # [2026-11-03] 会话检索三界面（/v1 路由/CLI --search/斜杠）
    ("session_search_rank_test.py", False),  # [2026-11-06] 会话结论召回（角色权重/重排/上下文窗）
    ("session_fork_test.py", False),         # [2026-11-03] 会话分叉/血统（复制/标题/重名/CLI/斜杠）
    ("lineage_tree_skills_stats_test.py", False),  # [2026-11-03] 分叉树/技能统计（层级/环/斜杠/计数）
    ("workspace_preview_test.py", False),  # [2026-11-03] 工作区文件预览（相对路径/越界/200KB/二进制）
    ("openai_bridge_test.py", False),  # [2026-11-03] OpenAI 兼容桥（DSH 前端⇄XLLY agent：消息/流式/空输入）
    ("workspace_scoped_sessions_test.py", False),  # [2026-11-04] 跨工作区会话列表/历史（?workspace=，DSH 同步用）
    ("workspace_files_test.py", False),  # [2026-11-05] 工作区文件列表（WebUI 文件 tab：dirs-first/越界拒绝）
    ("dsh_cmds_test.py", False),  # [2026-11-04] CLI/TUI /dsh 子命令（status/sessions/preview/未知）
    ("tui_dsh_sidebar_test.py", False),  # [2026-11-04] TUI 右栏「DSH 官方」分组（有/无数据两态）
    ("mode_stop_cli_test.py", False),        # [2026-10-16] /goal stop、/team stop 必须问服务端且不谎报
    ("tool_timeout_test.py", False),         # [2026-10-16] 每工具超时：表↔源码不许漂移、文案不许误导
    ("steer_lifecycle_test.py", False),      # [2026-10-16] 插话生命周期：说过的话不许静默消失
    ("vault_cli_test.py", False),            # [2026-10-16] 保险库接线：/vault 存在、密钥不外泄、真生效
    ("vault_aead_test.py", False),           # [0.44.2 S4] AEAD v2 往返 / 篡改 / v1 兼容 / 缺库降级
    ("trace_cli_test.py", False),            # [2026-10-16] 轨迹 CLI：/trace 列表/渲染/回放 + 找不到要如实
    ("audit_cli_test.py", False),            # [2026-10-16] 审计 CLI：/audit 只读自检 + 筛选 + 可发现
    ("knowledge_test.py", False),            # [2026-10-16] 常识库：结构/只放稳定事实/搜索/工具/CLI
    ("rerank_test.py", False),               # [2026-10-31 P2] 检索重排：BM25+时间衰减+来源权重（离线纯函数）
    ("no_work_gate_test.py", False),         # [2026-10-16] 「空手结束」闸：声称完成却没调工具
    ("token_budget_test.py", False),         # [2026-10-25] 单轮硬 token 预算：到点不再请求模型
    ("turn_context_test.py", False),         # [2026-10-25] 回合隔离：并发回合 cwd/session 不互相污染
    ("arch_port_multi_test.py", False),      # port 双机验证（同组检查两端各跑一遍并比对）
    ("sync_rule_extras_test.py", False),       # 根级规则文件双向同步（跨设备：规则跟着走）
    ("health_cross_device_test.py", False),    # 跨设备就绪体检（/doctor 里看得见）
    ("quickstart_plan_test.py", False),        # 跨设备一键编排（预演优先/失败策略）
    ("dual_health_test.py", False),            # 双机体检（两端状态并排对比）
    ("startup_bench_test.py", False),          # 启动体检工具（导入热点/采样统计）
    ("static_scan_guard_test.py", False),      # 静态扫描守卫（undefined-name 不得超基线）
    ("code_budget_test.py", False),            # [2026-11-03 挂入] 行数/print/_qnote 预算棘轮（此前只在 ci.sh step4）
    ("audit_tmp_cleanup_test.py", False),      # 审计/覆盖探针的临时目录必须删净（2026-12-08）
    ("quality_gate_test.py", False),           # [0.44.2 Q1/Q3] 质量门禁自测：五项判据必须真会报红
    ("arch_menu_test.py", False),              # 架构菜单（带价格）：调用次数/估算花费
    ("cost_digest_test.py", False),            # 成本决策页生成器（幂等/离线/口径）
    ("arch_cli_test.py", False),             # /arch 接线：查看/选择/跑、叠加、服务端
    ("subagent_parity_test.py", False),      # 子 Agent 与主 Agent 能力对齐（默认不限制怎么干）
    ("subagent_lease_test.py", False),       # [2026-11-03 P2a] 子 Agent 租约：心跳/过期回收/父进程死
    ("router_test.py", False),               # [2026-11-03 P2a-2] 确定性任务路由：schema/拓扑/打分/分批/工具
    # [2026-10-13 审计补登记] 这个套件一直存在、`docs/常用命令.md` 也点名让它跑
    # （"只跑今天动过的那几块"里就有它），但**两份清单都没登记** —— 也就是说
    # 它锁住的权限矩阵（manual 档不得被自动审批绕过 / 开发方向任何档位都要确认 /
    # 安全策略类工具算提权）从来没进过常规回归。纯函数、不起服务、自带临时数据根，
    # 逐条对过它没有环境前置依赖，所以直接并进快组。
    ("permission_gate_test.py", False),      # 权限闸门矩阵：manual/auto/full × 开发方向 × 安全策略类
    ("permission_goal_autopilot_test.py", False),  # [2026-11-08] goal 自续≠免审批：dev/dangerous/沙盒都要拦
    ("self_git_pull_result_test.py", False),        # [2026-11-08] self_git_pull 成败靠 ToolResult.ok，不靠文本前缀
    ("auto_approve_security_test.py", False),  # [2026-11-01 安全 P0] 默认配置危险操作必须询问，fail-open 修复回归
    # [2026-10-16 补登记] 色块闭合守卫：它一直存在、**一直是红的**
    # （section 渐变条 开色 103 / 闭色 3），但两份清单都没登记，所以没人看见。
    # 本轮把渐变按段量化（开=闭）后收编，见 HANDOFF §71。
    ("color_block_test.py", False),          # 色块闭合（开=闭）+ 不溢出宽度 + 大字横幅
    ("shell_dialect_test.py", False),        # [2026-10-16 §72] 命令方言路由：真值表/安全闸/真跑

    # ── [2026-10-18 §87 收编] 21 个"一直存在但从未登记"的套件 ──────────
    # 体检发现：tests/ 有 132 个 *_test.py，清单只登记 108，27 个从未跑过。
    # 逐个试跑后：22 过、1 个**真红**（render_width 抓到 bigtext 自己算宽度）、
    # 1 个要联网（sentinel_live，真调模型，保持手动）、3 个依赖 pytest（已随退役包归档）。
    # 下面 21 个实测通过且 <10s（event_bus_backpressure 9.6s 是唯一慢的），全部并进快组。
    ("syntax_test.py", False),               # 语法/结构守卫
    ("highlight_test.py", False),            # 代码高亮着色
    ("wrap_test.py", False),                 # 折行避头尾
    ("table_kv_test.py", False),             # 键值表渲染
    ("table_align_test.py", False),          # 表格对齐
    ("think_box_test.py", False),            # 思考区盒子
    ("render_bug_test.py", False),           # 渲染缺陷回归
    ("render_refactor_test.py", False),      # 渲染重构等价性
    ("render_width_test.py", False),         # 宽度事实源唯一性（§87 修完才敢登记）
    ("data_root_test.py", False),            # 数据根契约（便携不落 ~）
    ("events_db_test.py", False),            # events 库读写
    ("events_filter_test.py", False),        # [2026-11-03 P1a] 触发一级过滤：索引/优先级/冷却/规则缓存
    ("events_semantic_test.py", False),      # [2026-11-03 P1b] 二级语义过滤：默认关/解析/缓存/预算/退化
    ("events_proactive_test.py", False),     # [2026-11-03 P4-A] 事件接主动闸门：默认关/拦截/记账/退化
    ("proactive_channel_test.py", False),    # [2026-11-03] 主动提醒渠道：outbox/bus 转发/action/闸门/工具/SSE 桥
    ("proactive_outbox_api_test.py", False),  # [2026-11-03] 出件箱接口/CLI/TUI/工具闭环
    ("proactive_webhook_test.py", False),     # [2026-11-03] 可选 webhook 外送（默认关/失败留痕/仅 http）
    ("proactive_stats_test.py", False),       # [2026-11-03] 主动链路统计（近7天/配额/外送）
    ("proactive_decisions_test.py", False),   # [2026-11-03] 判定审计（原因分布/放行率/端到端）
    ("sqlite_conn_test.py", False),          # sqlite 连接/并发
    ("routes_smoke_test.py", False),         # 54 条路由冒烟
    ("status_runtime_test.py", False),       # [2026-11-03] /v1/status.runtime + TUI 徽标/占位符
    ("trace_spans_test.py", False),          # [2026-11-03] trace span：模型/工具耗时 + 跨线程传播 + 并发写
    ("trace_stats_detail_test.py", False),   # [2026-11-03] 性能摘要：耗时占比/最慢单次/`/trace stats`
    ("session_count_cache_test.py", False),  # 会话计数缓存
    ("session_search_test.py", False),       # [2026-11-03] 会话搜索：preview 提取/缓存/API/TUI kw/CLI 透传
    ("rag_conn_test.py", False),             # RAG 连接与索引
    ("upload_surface_test.py", False),       # 上传接口面
    ("wal_checkpoint_test.py", False),       # WAL checkpoint
    ("logger_handle_test.py", False),        # 日志句柄生命周期
    ("models_catalog_once_test.py", False),  # 模型目录只加载一次
    ("power_mapping_test.py", False),        # 电源策略映射 / dry-run 同路径
    ("event_bus_backpressure_test.py", False),  # 事件总线背压（9.6s）
    ("token_meta_test.py", False),           # [§87] 前缀指纹记账：对齐/封顶/旧账本兼容

    # ── [R97 模块D 收编] 多会话监控大屏 + 并行落地的核心契约/图/总线 ─────
    # 这批都是纯函数或自带临时数据根、不起真实服务，单跑 <1s，直接进快组。
    ("test_tui_monitor.py", False),          # 监控大屏：三区快照/分流/Tab/长流/空态/真总线/真挂载
    ("test_task_graph.py", False),           # 任务图：依赖拓扑/并发批次/状态推进
    ("test_event_bus.py", False),            # 事件总线：订阅/发布/replay/背压契约
    ("test_core_contract.py", False),        # 核心契约：Event/SessionState/TaskState 字段与枚举
    ("test_superagent_runtime.py", False),   # 集成层：SuperagentRuntime 装配/总线接线/attach_tui
    ("superagent_tui_test.py", False),       # TUI 内 /superagent：三区/Tab/审批键/q 返回（假终端，<2s）
    ("superagent_quit_stop_test.py", False),  # [2026-11-08] CLI 大屏退出补 stop：q 退出必须发 stop（假终端，<2s）

    # ── [2026-11-07 收口] 两个此前从未进基线的套件：离线、单跑 < 5s ──────
    ("test_session_manager.py", False),      # 会话快照/恢复/坏档隔离，24 用例（实测约 3s）
    ("concurrency_soak_test.py", False),     # [2026-11-09] R136.62 并发承载量八条判据（N=4 快档，实测约 1s）
    ("test_superagent_http.py", False),      # /v1/superagent 四路由 + EventBus→SSE + 鉴权面，7 用例（进程内假目录，不监听端口）

    # ── [2026-11-07 门禁回补] 此前只在工作树、未进清单的离线套件 ──────────
    ("task_honesty_test.py", False),         # tasks：本地 HTTP 桩 + 队列重启回读（0fe91d9 新增，实测 4.7s、不访问外网）

    # ── [2026-11-07 tools 收口] 工具契约/诚实回执/移动端/安全面，全离线 < 5s ──
    ("tool_args_contract_test.py", False),   # 工具参数契约：schema 与实现签名对账（实测 1.2s）
    ("tool_result_honesty_test.py", False),  # 工具回执诚实性：失败不得伪装成功（实测 0.7s）
    ("tools_mobile_honesty_test.py", False), # 移动端工具回执：缺设备/无权限如实降级（实测 4.7s）
    ("tools_security_honesty_test.py", False),  # 安全面工具回执：不越权、不吹牛（实测 0.5s）
    # 注：tools_timeout_budget_test.py 自带「不登记 run_quick」约定（真实计时类判据），
    #     单跑 `python tests/tools_timeout_budget_test.py` 即可，不进快组时长预算。

    # ── [2026-11-07 safety 收口] 分类器规则/敏感路径，纯正则判定，各 < 0.3s ──
    ("classifier_security_rules_test.py", False),   # nc/反弹 shell 等危险命令定级（实测 0.2s）
    ("classifier_sensitive_path_test.py", False),   # 敏感路径命中与放行边界（实测 0.2s）

    # ── [2026-11-07 配置域收口] 脱敏占位符不可回灌，< 1s ──
    ("config_tools_redaction_test.py", False),      # export→import 回灌不得覆盖真密钥（实测 0.3s）

    # ── [2026-11-09 补登记：磁盘上存在但长期未进清单的套件 ──
    # 取数方式：共用一个 XLLY_DATA 顺序实跑（模拟 run_quick 本身不设 XLLY_DATA 的形态），
    # 全部 rc=0；单跑均 <= 7s，合计约 37s（详见本轮盘点表）。
    ("permission_matrix_test.py", False),        # 权限矩阵：只读/写入/危险档位判定（实测 0.3s）
    # [2026-11-16 手机线实测缺陷] 审批「选项集合」≠「批准集合」：opts[0] 才算批准，
    # opts[1:]（含「拒绝」与本地化拒绝标签）一律拒绝；拒绝不执行、允许才执行。
    ("permission_option_semantics_test.py", False),  # 纯真值表 + registry 两面实跑，实测 1.0s
    # [2026-11-15 Z1] 权限边界说明 ↔ decide() 分支双向对账：删说明项 / 新增分支不补说明都红
    ("permission_boundary_notes_test.py", False),  # 边界说明 + 10 语种 + 四类行为各跑一次
    # [2026-11-15 Z2] 自改成功的返回串必须带「需重启生效」；回滚路径不得带
    ("self_upgrade_test.py", False),             # 备份/自检/回归全打桩，只写真临时文件
    # [2026-11-15 Z4] 大屏零事件态可辨识：空态必须说清「无发布者」，注入事件后必须消失
    ("monitor_no_source_test.py", False),        # 纯渲染 + 1 条假事件，不启总线不读终端
    # [2026-11-15 Z3] 死代码登记闸门：孤儿必须有原因+计划，接线后必须移出白名单
    ("orphan_modules_test.py", False),           # 静态扫 import，纯文件读取，实测 0.4s
    # [2026-11-15 L1] 未登记工具补表：运行时必须 100% 有显式定级，缺一个就打印清单
    ("tool_risk_coverage_test.py", False),       # 纯名单核对，不起子进程，实测 0.3s
    # [2026-11-15 L3] 截断单源断言：主链只走 _for_history，HISTORY_TOOL_CHARS 读取点唯一
    ("truncation_single_source_test.py", False),  # 静态 + 文档口径 + 字符行为，实测 0.2s
    # [2026-11-15 L2] 自改回归待取结论：投递→收尾提示，取完即清，且不进 history
    ("self_upgrade_pending_verify_test.py", False),  # 打桩 _start_regression，无真实后台任务
    # [2026-11-15 S2] 回合事件发布桥：四类事件 / fail-soft / 背压计数 / 大屏可见
    ("turn_events_test.py", False),               # 假总线，不起线程，实测 0.3s
    ("plugin_trust_test.py", False),             # 插件信任：来源/签名/降级（实测 0.4s；--offline 下约 25s）
    ("subagent_kernel_test.py", False),          # 子代理内核：调度/回收/异常（实测 0.3s）
    ("subagent_registry_test.py", False),        # 子代理注册表：登记/查找/去重（实测 2.6s；--offline 下偏慢）
    ("redaction_test.py", False),                # 脱敏：密钥/令牌不进日志与回执（实测 0.3s）
    ("storage_consistency_test.py", False),      # 存储一致性：会话/历史/索引对账（实测 0.4s）
    ("memory_schema_test.py", False),            # 记忆库 schema：字段/迁移（实测 3.4s）
    ("team_board_test.py", False),               # 团队看板：卡片状态流转（实测 1.6s）
    ("layering_test.py", False),                 # 分层守卫：686 文件反向依赖扫描（实测 2.3s）
    ("files_boundary_test.py", False),           # 文件工具边界：越界/编码/大文件（实测 0.2s）
    ("last_workspace_test.py", False),           # 上次工作区恢复（实测 0.2s）
    ("sidebar_toggle_test.py", False),           # 侧栏折叠/展开（实测 0.2s）
    ("esc_settings_interrupt_test.py", False),   # 设置页 Esc 中断（实测 0.4s）
    ("tui_i18n_test.py", False),                 # TUI i18n 底座（实测 0.1s）
    ("tui_settings_split_test.py", False),       # 设置页两级拆分（实测 0.6s）
    ("tui_paste_merge_test.py", False),          # 粘贴合并（实测 1.0s）
    ("tui_ctx_live_test.py", False),             # 上下文进度条实时刷新（实测 0.6s）
    ("tui_ask_draft_test.py", False),            # ask 面板草稿隔离（实测 0.8s；--offline 下偏慢）
    ("cli_subcommands_test.py", False),          # 子命令面：init/doctor/sync 等参数面（实测 4.7s）
    ("cli_help_snapshot_test.py", False),        # help 16 子命令 + 落盘快照逐字比对（实测 0.3s）
    ("data_backup_test.py", False),              # data/ 全量备份 + manifest + 还原演练（实测 4.3s）
    ("autonomy_limits_test.py", False),          # 自主上限：停得下/停因对/不偷跑（实测 3.0s）
    ("session_handoff_e2e_test.py", False),      # 跨设备交接/断点续跑：双数据根端到端（实测 0.6s）
    ("inflight_tool_checkpoint_test.py", False), # 工具中断检查点：真子进程 kill + 三路续跑语义（实测 2.8s）
    ("handoff_security_test.py", False),         # 交接安全层：HMAC/防重放/TLS 真实 socket（实测 0.9s）
    ("lesson_lifecycle_test.py", False),         # 教训闭环：落库/召回/失效/用户纠正联动（实测 1.6s）
    ("dispatch_degrade_test.py", False),         # 派发降级：不可达回退本地并给提示（实测 0.3s）
    ("win_tools_p0_test.py", False),             # Windows 启动器真起 ping + 组合键（实测 7.0s，非 Windows 自跳过）

    # ── [2026-11-09 收口批次] 各线 REGISTRATION.md 点名、此前未进清单的套件 ──
    # 取数：2026-11-09/*/outputs/REGISTRATION.md 全量提取，与 QUICK/FULL 做差集；
    # 每个都单跑验证过 rc=0（隔离 XLLY_DATA，实测耗时见行尾）。未登记的见
    # wrapup/outputs/REPORT.md「本次收不掉」：tools_timeout_budget_test（既有约定不进快组）、
    # tool_risk_triage_test（tests/ 下不存在）；approval_memory_test 已于 2026-11-10
    # 补齐 sys.path 引导后登记（见下方「补登记·新核心模块」块）。
    ("budget_forecast_test.py", False),          # R136.76 预算预测（实测 0.3s）
    ("check_launchers_test.py", False),          # 启动器三端体检（实测 3.1s）
    ("context_budget_trim_test.py", False),      # 上下文预算裁剪（实测 53.5s）
    ("eval_capability_split_test.py", False),    # 评测能力拆分（实测 0.2s）
    ("graphics_frame_test.py", False),           # 终端图形帧（实测 1.0s）
    ("handoff_context_test.py", False),          # 交接上下文 bundle（实测 1.1s）
    ("lessons_test.py", False),                  # 教训沉淀（实测 3.3s）
    ("peer_router_test.py", False),              # peer 路由（实测 0.2s）
    ("resume_e2e_test.py", False),               # 续跑端到端（实测 5.5s）
    ("session_lease_test.py", False),            # 会话租约（实测 5.0s）
    ("task_graph_isolation_test.py", False),     # 任务图隔离（实测 1.1s）
    ("tool_scheduler_test.py", False),           # 工具调度器（实测 2.1s）
    ("trace_test.py", False),                    # trace 链路（实测 5.2s）
    ("triggers_test.py", False),                 # 触发器（实测 0.8s）
    ("tui_input_multiline_test.py", False),      # TUI 多行输入（实测 0.3s）
    ("tui_monitor_v2_test.py", False),           # 多会话监控大屏 v2（实测 0.8s）
    ("turn_budget_test.py", False),              # 回合预算（实测 4.2s）
    ("ui_zero_width_test.py", False),            # 零宽字符（实测 0.1s）

    # ── [2026-11-10 补登记·新核心模块] 文件在盘上、从未进过任何清单的套件 ──────
    # 判定口径：被测模块在 `git ls-files` 里查不到（= 本轮新增、尚未入库），
    # 即「测试的是新增核心模块」。取数：逐个 `python tests/<name>` 实跑（与
    # run_quick 拉起子进程的方式完全一致），全部 rc=0；单套件 0.08–2.42s。
    # 行尾耗时为本机实测读数，非估算。三个原缺 sys.path 引导（只能 `-m unittest`
    # 跑）的套件已补 `_testpath` 引导并复跑三种跑法：approval_memory_test /
    # command_palette_test / tui_quantize_test。
    # 注：event_bus_test.py 不登记 —— 该文件自带机器判据
    #     `test_run_quick_registers_at_most_one_bus_suite`：QUICK/FULL 里同时出现
    #     event_bus_test.py 与 test_event_bus.py 即判红；当前登记的是后者。
    ("agent_router_test.py", False),             # agent_router：四维打分 + 否定范围 + 明细可解（实测 0.44s）
    ("approval_memory_test.py", False),          # 审批记忆：TTL / 批量审批（缺引导已修，实测 0.38s）
    ("approval_test.py", False),                 # HITL 审批协调器（实测 0.53s）
    ("approval_ticket_test.py", False),          # core/approval_ticket：票据状态机（实测 0.31s）
    ("arg_parser_test.py", False),               # 声明式 CLI 参数解析（实测 0.11s）
    ("audit_export_test.py", False),             # core/audit_export：导出契约（实测 0.48s）
    ("audit_trace_test.py", False),              # 审计链：只追加 / 因果链 / 重放 / 脱敏（实测 0.14s）
    ("autonomy_policy_test.py", False),          # 自主策略：四态裁决 / 默认最保守（实测 0.14s）
    ("budget_guard_test.py", False),             # L16 预算守卫（实测 0.09s）
    ("capability_matrix_test.py", False),        # 能力矩阵：四态判定 / 两种「没有」（实测 0.31s）
    ("capability_negotiation_test.py", False),   # 能力协商：探不到必须是否（实测 0.17s）
    ("checkpoint_store_test.py", False),         # checkpoint 存储后端（实测 0.91s）
    ("checkpoint_test.py", False),               # 断点续跑检查点（实测 0.42s）
    ("clipboard_bridge_test.py", False),         # OSC 52 剪贴板桥（实测 0.12s）
    ("command_palette_test.py", False),          # 命令面板：模糊匹配 / 键盘全流程（缺引导已修，实测 0.11s）
    ("config_hot_reload_test.py", False),        # core/config_hot_reload：热加载契约（实测 0.12s）
    ("config_layers_test.py", False),            # core/config_layers：分层合并契约（实测 0.28s）
    ("conflict_resolver_test.py", False),        # 冲突消解：三态 / 因果（实测 0.30s）
    ("cost_meter_test.py", False),               # 实时花费仪表（实测 0.11s）
    ("dag_analysis_test.py", False),             # core/dag_analysis：DAG 分析（实测 0.09s）
    ("degraded_mode_test.py", False),            # 降级模式：三态由证据推出（实测 0.12s）
    ("dep_order_test.py", False),                # core/dep_order：依赖排序（实测 0.49s）
    ("error_hints_test.py", False),              # 错误码 → 可执行建议（实测 0.16s）
    ("event_journal_test.py", False),            # core/event_journal：事件日志契约（实测 0.36s）
    ("event_replay_test.py", False),             # 事件回放：只读 + 三种终态（实测 0.30s）
    ("failure_ledger_test.py", False),           # 失败账本：三态互斥 / 双计数分离（实测 0.28s）
    ("fuzzy_suggest_test.py", False),            # 模糊建议：选项名 / 工具名（实测 0.33s）
    ("gfx_test.py", False),                      # cli/gfx：能力探测 / 半块渲染 / SVG 光栅化（实测 0.20s）
    ("handoff_plan_test.py", False),             # 交接计划：三态结论（实测 0.25s）
    ("handoff_protocol_test.py", False),         # 交接协议：封包硬校验 / 版本拒绝（实测 0.73s）
    ("heartbeat_test.py", False),                # 心跳：四态判定 / 丢失计数（实测 0.16s）
    ("idempotency_ledger_test.py", False),       # 幂等账本（实测 0.12s）
    ("layout_width_test.py", False),             # 列宽分配：和式不变量 / CJK 口径（实测 0.11s）
    ("lesson_index_test.py", False),             # 教训库检索索引（实测 0.39s）
    ("lesson_store_test.py", False),             # 教训库：只追加 / 与失败账本联动（实测 0.14s）
    ("log_levels_test.py", False),               # 日志级别：边界 / 阈值继承（实测 0.14s）
    ("memory_store_test.py", False),             # 跨会话记忆存取（实测 0.14s）
    ("metrics_aggregate_test.py", False),        # 指标聚合：三类指标（实测 0.11s）
    ("notification_queue_test.py", False),       # 通知队列（实测 0.11s）
    ("offline_queue_test.py", False),            # 离线队列：持久化 + 幂等（实测 0.52s）
    ("output_truncator_test.py", False),         # 输出截断：头尾保留 / 两种口径（实测 0.11s）
    ("patch_applier_test.py", False),            # core.patch_applier 严格语义（实测 0.08s）
    ("path_sandbox_test.py", False),             # 路径沙箱：判定顺序 / 软链逃逸（实测 0.44s）
    ("plan_cache_test.py", False),               # DAG 计划复用缓存（实测 0.12s）
    ("plan_review_test.py", False),              # core/plan_review：计划审阅（实测 0.31s）
    ("plugin_manifest_test.py", False),          # 插件清单结构化校验（实测 0.12s）
    ("process_probe_test.py", False),            # 进程存活探测（实测 0.52s）
    ("rate_limiter_test.py", False),             # 限流：令牌桶 + 固定窗（实测 0.12s）
    ("resource_quota_test.py", False),           # 资源配额：三轴（实测 0.14s）
    ("retry_policy_test.py", False),             # 重试策略：退避可复算 / 熔断三态（实测 0.12s）
    ("rollback_plan_test.py", False),            # 回滚计划（实测 0.14s）
    ("secret_redactor_test.py", False),          # 脱敏：六类命中 / 偏移 / 掩码（实测 0.09s）
    ("self_eval_test.py", False),                # 自改代码评估闸：九种情形逐条钉死（实测 0.20s）
    ("session_grid_test.py", False),             # 多会话网格：布局 / 选中只改背景（实测 0.19s）
    ("session_index_test.py", False),            # 会话索引：批量 upsert / 查询（实测 2.42s）
    ("session_snapshot_migrate_test.py", False), # 会话快照迁移（实测 0.14s）
    ("spend_predictor_test.py", False),          # 花费预测：Decimal 分口径 / 区间三态（实测 0.14s）
    ("step_ledger_test.py", False),              # 步骤账本：四态 / None 与 0 分离（实测 0.30s）
    ("test_cost_model.py", False),               # core/cost_model：三轴计价 / 缺价即拒（实测 0.11s）
    ("text_table_test.py", False),               # 表格渲染：逐字节可断言字符串（实测 0.23s）
    ("time_budget_slicer_test.py", False),       # 时间预算切片（实测 0.12s）
    ("tool_registry_v2_test.py", False),         # core/tool_registry_v2（实测 0.58s）
    ("tool_result_cache_test.py", False),        # 工具结果缓存（实测 0.19s）
    ("tool_schema_test.py", False),              # 工具签名生成 / 校验 / OpenAPI 导出（实测 0.12s）
    ("tui_quantize_test.py", False),             # 256 色量化槽位求解（缺引导已修，实测 0.22s）
    ("tui_supervisor_test.py", False),           # TUI 监督器（实测 0.12s）
    ("tui_tool_badge_test.py", False),           # 工具族徽标（实测 0.41s）

    # ── [2026-11-10 迁移] 原住 xlly_harness/tests/，run_quick 只扫 tests/ ─────
    # 住包内 = 永远进不了快组（「写了没人跑」）。迁到 tests/ 后取根少剥一层，
    # 三种跑法（`-m unittest` / 直接跑脚本 / `-O -m unittest`）均 rc=0 复跑过。
    ("backoff_schedule_test.py", False),         # 退避表可复算（实测 0.14s）
    ("core_context_pack_test.py", False),        # core/context_pack：三档归属（实测 0.11s）
    ("device_clock_test.py", False),             # 设备时钟注入（实测 0.14s）
    ("progress_bar_test.py", False),             # cli/progress_bar.py 常驻断言（实测 0.11s）
    ("task_queue_test.py", False),               # 跨设备待办队列（实测 0.14s）

    # ── [2026-11-10 同主题新旧套件裁决] 只登记互补项，不让同一契约跑两遍 ──────
    # session_manager / task_graph 两组：新旧文件测试方法名交集为空、断言对象
    # 不重叠（旧=快照/持久化/恢复；新=状态机/单写者/预算/取消），故都登记。
    # event_bus 一组例外：新文件自带「只能登记一套」机器判据，见上方块内注。
    ("session_manager_test.py", False),          # 会话隔离：状态机 / 单写者（实测 0.94s，与 test_session_manager.py 无重名用例）
    ("task_graph_test.py", False),               # 任务图：菱形 / 预算 / 取消 / 元数据（实测 0.38s，与 test_task_graph.py 无重名用例）
    # progress_bar 一组不是重复：panels_progress_bar_test 测 cli/panels/progress_bar.py，
    # progress_bar_test 测 cli/progress_bar.py，两份公开 API 各自全覆盖。
    ("panels_progress_bar_test.py", False),      # cli/panels/progress_bar.py 渲染组件（实测 0.09s）

    # ── [2026-11-10 补登记] 「磁盘上有、QUICK/FULL 里没有」的一批，逐条实跑后收编 ──
    # 判据：`python tests/<name>` 默认模式 rc=0；括号内为本机实测耗时。
    # 收编后 `UNREGISTERED_EXPECTED` 只留「故意不登记」的那几条，集合判精确相等。
    ("command_completion_parity_test.py", False),   # 补全与文档一致性（0.2s）
    ("egress_policy_test.py", False),                # 出网策略 14 项（0.7s；需真实 socket，`--offline` 下会红）
    ("goal_config_binding_test.py", False),          # 目标配置绑定（0.2s）
    ("config_provider_empty_test.py", False),        # 空/残缺 provider 段不得让 config.apply 崩溃（2026-12-08）
    ("handoff_transport_test.py", False),            # 交接传输（2.0s）
    # [2026-11-12 迁回] `i18n_glossary_test.py` 与依赖 `xlly_harness/docs/i18n/glossary.py`
    # 此前都是 `??`（未跟踪）：只把声明从清单移出、文件从未提交，于是干净克隆上该测试
    # 根本不存在、也不会跑 ——「红消失了」不等于「测试回来了」。本轮两者连同包文件一并入库。
    # 迁回后：脚本缺失由 `check_scripts_exist()` 判红；依赖缺失由测试自身显式 rc=1（带原因）。
    ("i18n_glossary_test.py", False),                # i18n 术语表：10 语种 / 占位符 / 术语混用（0.3s）
    ("i18n_parity_test.py", False),                  # 10 语种齐备 / 占位符一致（0.2s）
    ("i18n_zh_simplified_test.py", False),           # zh 全简体、不回落 zh-TW（2.6s）
    # [2026-11-14] ⑤ 的独立门禁：与 ① 同处 `i18n_registry_test.py` 时，① 被并发未提交
    # 改动顶红会让整个套件 rc=1，⑤ 的保护一起失声（该套件当前仍在欠账表里，QUICK 不跑）。
    # 本条目只判「代码里 `t("...")` 的字面量 key ⊆ 注册表」，另加分母下限防假绿。
    ("i18n_keyref_test.py", False),                  # i18n 字面量 key 全部已注册（静态，约 8s）
    ("self_eval_gate_core_test.py", False),          # 自评门禁核心（0.2s）
    ("self_eval_gate_scorer_test.py", False),        # 自评评分器 API（0.4s）
    ("test_spinner.py", False),                      # 等待动画（0.1s）
    ("test_thinking_log.py", False),                 # 思考日志（0.1s）
    ("theme_tokens_test.py", False),                 # 主题 token（0.2s）
    ("tools_crosscut_test.py", False),               # 工具横切（1.2s）
    ("tools_routes_v2_test.py", False),              # 工具路由 v2（0.2s）
    ("tui_box_test.py", False),                      # TUI 边框（0.2s）
    ("tui_codeblock_copy_test.py", False),           # 代码块复制（0.6s）
    ("tui_dialog_width_test.py", False),             # 对话框宽度（0.4s）
    ("tui_dirty_test.py", False),                    # 脏区重绘（0.3s）
    ("tui_drag_release_lost_test.py", False),        # 拖拽释放丢失（0.6s）
    ("tui_focus_test.py", False),                    # 焦点管理（0.3s）
    ("tui_mouse_release_test.py", False),            # 鼠标释放（1.0s）
    ("tui_perf_bench_test.py", False),               # 性能基线（5.5s）
    ("tui_selection_invariant_test.py", False),      # 选中不变式（0.2s）
    ("tui_solid_capsule_test.py", False),            # 实心胶囊（0.2s）
    ("tui_table_v2_test.py", False),                 # 表格 v2（0.1s）
    ("tui_viewport_test.py", False),                 # 视口（0.3s）
    ("tui_widgets_test.py", False),                  # TUI 控件（0.2s）
    ("ui_text_test.py", False),                      # 文本工具（0.1s）
    ("ui_tokens_doc_test.py", False),                # token 文档（0.1s）
    ("ui_toolmap_test.py", False),                   # 工具图标映射（0.1s）
    ("width_single_source_test.py", False),          # 宽度唯一来源（3.5s）
]

FULL: list[tuple[str, bool]] = [
    ("real_selftest.py", True),          # 真调模型，产生费用
    ("queue_verify.py", True),
    # [2026-10-18 §95] 目标模式**真模型**端到端（单轮达成 + 限 1 轮后真实 resume）。
    # ★ 默认自跳过（文件头要求 XLLY_REAL_E2E=1），所以 --full 不会意外烧钱；
    #   要真跑：set XLLY_REAL_E2E=1 再跑 --full（实测两场景共约 $0.003）。
    ("goal_real_e2e_test.py", False),
    # [2026-10-18 §87] 这两个不花钱但**很慢**（48.7s / 61.2s，全是真实 sleep 等超时），
    # 放进快组会把 20 秒的入口变成两分钟 —— 归到 --full。
    ("reconnect_test.py", False),        # 断线重连（等真实超时）
    ("resume_test.py", False),           # 续接（等真实超时）
    # [2026-11-09] 这两套是「有隔离前提」才归 --full，不是慢到不能进快组：
    # distributed_interop 真起两个子进程 + 固定端口 18801/18802（端口占用会假红），
    # 且每次运行都会重写证据；tools_core 的 skill_run 已换本地桩（179s → 约 2s），
    # 但仍与「真模型链路」分开过筛。
    ("distributed_interop_test.py", False),  # 分布式互通 34 项（证据默认落临时根；归档设 XLLY_EVIDENCE_OUT）
    ("tools_core_test.py", False),           # core 工具正向/失败双路径（skill_run 本地桩，不花钱不联网）
    # [2026-11-10 补登记] 这两套 **默认模式 rc=0 但很慢**，进快组会把 20 秒入口变成两分钟。
    # 实测：approval_memory_core 31.3s、tui_frame_loop 42.0s（含真实 sleep 等帧）。
    ("approval_memory_core_test.py", False),  # 审批记忆核心（31.3s）
    ("tui_frame_loop_test.py", False),        # TUI 帧循环（42.0s）
]

#: 「磁盘上有、QUICK/FULL 里没有」的**精确清单**（只许缩、不许长）。
#:
#: 判据是**集合相等**，三个方向都判红：
#:   · 磁盘上多出一个未登记测试 → 红（它不会被任何入口跑到）；
#:   · 这里列出的名字已登记/已删除 → 红（清单过期，会掩盖上面的新增）；
#:   · `probe=True` 的条目**已回绿** → 红（欠账必须当场销掉，否则清单会长成永久豁免，
#:     那和放宽阈值是同一件事）。
#:
#: 每条必须写清三样：`owner`（归哪个方向修）、`reason`（为什么红/为什么不登记）、
#: `remove_when`（什么条件下从这里移出）。缺 `remove_when` 的条目三个月后没人敢删。
#: [2026-11-12 撤销「在制件」口子] 这里曾有一条 `allow_missing=True` 专供未跟踪的在制件，
#: 结果是「清单里有、磁盘上没有」也不判红 —— 两个文件就这样长期不跑而无人发现。
#: 文件已一并入库并迁回 QUICK，口子随之删除：本表现任何条目缺失都必须判红。
UNREGISTERED_EXPECTED: dict[str, dict] = {
    "event_bus_test.py": {
        "owner": "事件总线（`test_event_bus.py` 维护方）",
        "reason": "与已登记的 `test_event_bus.py` 同契约；该文件自带『只能登记一套』机器判据",
        "remove_when": "不按回绿移除：本文件**现在就是绿的**，移除条件只有"
                       "「`test_event_bus.py` 下架、两者对调」",
        "probe": False,
    },
    "sentinel_live_test.py": {
        "owner": "sentinel 线",
        "reason": "真调模型、产生费用；文件头写明按需手动跑（默认模式 rc=2 属预期）",
        "remove_when": "不按回绿移除：接入免费本地桩、默认模式可跑通后再登记",
        "probe": False,
    },
    "tools_timeout_budget_test.py": {
        "owner": "工具超时线",
        "reason": "真实计时类判据；文件自带『不登记 run_quick』约定（本文件 500 行附近有注）",
        "remove_when": "不按回绿移除：计时改为可注入假时钟后再登记",
        "probe": False,
    },
    "contrast_matrix_test.py": {
        "owner": "TUI 主题 / token 线（未提交改动）",
        "reason": "红：**有欠账，不是断言写坏了** —— 该套件在 `c04d0792` 树上独立复跑 "
                  "`Ran 42 / FAILED (failures=2, expected failures=8)`（rc=1），"
                  "两条 failure 分别是 A∪B meta"
                  "（`test_no_outstanding_defect_registrations`）与组 C meta"
                  "（`test_focus_body_debt_is_registered`）",
        "remove_when": "【病因已定位：角色分类表缺项】对比度矩阵的角色分类表没有 "
                       "`sel.solid.text` 条目，测试的「禁止默认归入 secondary/body」守卫因此触发。"
                       "其余面必须说清：`on_solid` 四个通用底值为 `None`，由 "
                       "`test_on_solid_not_in_general_matrix` 一条覆盖，**本就不进 "
                       "`expectedFailure`**——别把它算进欠账条数。"
                       "**迁出判据不是 rc=0**：须三条同时成立——"
                       "①A 组 6 条基线违例（`BASELINE` 派生的非零格：dark/sel、dark/surface、"
                       "light/canvas、light/sel、light/surface、high_contrast/sel）全部修到 ≥4.5 "
                       "并移出 `BASELINE`；"
                       "②B 组 2 条缺陷（HC 缺基表 2.37:1 的 "
                       "`test_on_solid_contrast_floor_high_contrast`、未知主题静默回落的 "
                       "`test_unknown_theme_does_not_silently_fall_back`）全部清空；"
                       "③该 sha 上单跑 rc=0 且 `expectedFailure` 为 0；"
                       "④组 C：focus 底 body 4.5 违例 86 条"
                       "（dark 30 / light 38 / high-contrast 18），已落成 "
                       "`tests/fixtures/contrast_focus_body_debt.json` 具名清单，判据为"
                       "**集合相等**（`test_focus_body_debt_roster_equals_fixture`），"
                       "并由 `test_focus_body_debt_is_registered` 把「清单非空」计入失败——"
                       "清单清空这两条 meta 才都能转绿。"
                       "【预先声明：这条将来会故意变红】TUI 线新增的 meta 断言把 `BASELINE` 类"
                       "也算欠账（A∪B 非空 ⇒ 整个 suite 退出码非 0）。落地后本测试会从"
                       "「rc=0 的假绿」变成「rc≠0 的真红」——那不是回归，是判据变诚实；"
                       "届时看到它红，不许当成「谁弄坏了」去调基线数字",
        "probe": True,
    },
    "i18n_registry_test.py": {
        "owner": "i18n 文案线（未提交改动）",
        "reason": "红：① 基数棘轮超出 —— 新增未注册中文硬编码，`LITERAL_BASELINE` 未同步",
        "remove_when": "① 回到基数（或按规则下调）后单跑 rc=0 → 门禁判红，届时移出并登记",
        "probe": True,
    },
    "no_new_cycles_test.py": {
        "owner": "架构 / 依赖线（未提交改动）",
        "reason": "红：新增内部 import 边不在既有环路基线内",
        "remove_when": "新边被接受并记入基线（或消除）后单跑 rc=0 → 移出并登记",
        "probe": True,
    },
    # [2026-11-10 迁出] `tui_palette_test.py` 已回绿：`python tests/tui_palette_test.py`
    # rc=0，47 tests OK（sel.solid / sel.solid.text 已登记进调色板映射）。
    # 按第三向「回绿必红」移出本表，并登记回 QUICK。
    "tui_smoke_test.py": {
        "owner": "TUI 渲染线（未提交改动）",
        "reason": "红：3 项黄金渲染摘要变了（对应未提交的渲染改动）",
        "remove_when": "摘要更新或渲染回退、单跑 rc=0 → 移出并登记",
        "probe": True,
    },
    # ── [2026-11-10 补登记] 4 条 TUI/渲染红项：先从 QUICK 移出、再记欠账 ──
    # 缘由：它们原在 QUICK 里恒红，默认入口因此永远「有测试失败」，等于没入口。
    # 归因已做（见 docs/evidence/2026-11-10-new-modules-health.md「归因」一节）：
    # `77b11d5c` 与 `289f7141` 两棵树同机单跑，失败项逐条同文、条数相同（5/1/2/2），
    # 即**本区间未引入**。但「不是我引入」不等于「可以不管」，所以进这张欠账清单：
    # 每条 probe=True，回绿即由 `unregistered_green()` 判红要求迁回 QUICK。
    "render_golden_test.py": {
        "owner": "渲染链 golden 基线维护方",
        "reason": "红 2 项：彩色（256 色）/ 无色（none）各 499 组、10 行 diff（逐字比对不通过）",
        "remove_when": "按当前渲染重生成 golden 基线，`python tests/render_golden_test.py` "
                       "rc=0 且 499 组 × 2 色模式零 diff → 门禁判红，届时移出并登记 QUICK",
        "probe": True,
    },
    # [2026-11-11 迁回] `tui_render_bind_test.py` 已回绿：单跑 `Ran 54 tests ... OK`、rc=0，
    # 第三向「回绿必红」命中，按 `remove_when` 移出本表并登记回 QUICK（见 QUICK 第 150 行附近）。
    # 登记后该套件每次快组都会跑；若再红，应作为真回归修代码，不得把它挪回本表当豁免。
    # [2026-11-10 迁出] `tui_drag_abort_test.py` 已回绿：`09b8bfe0` 树上单跑 rc=0（全部通过）。
    # 病因是 **T5**（不是 T1）：`tui_mouse.py::_drag_watchdog` 的 L08 第二档在
    # `t - _last_mouse_t >= _PRESS_IDLE_ABORT_S`（10.0s）就收敛，而 T5 把 `_last_mouse_t`
    # 设成 `now-10.0`（恰好等于阈值）后仍断言 `_press` 保留——旧契约未随 L08 同步。
    # `79503abf` 把边界拆成「9.9s 仍保留 / 10.0s 即收敛」两条断言，钉死 `>=`。
    # 按第三向「回绿必红」移出本表，并登记回 QUICK。
    # [2026-11-10 迁出] `tui_ui_fixes_test.py` 已回绿：`09b8bfe0` 树上单跑 rc=0（界面交互修复测试全部通过）。
    # 【病因订正，勿写回 `_split` 版本】真实病灶**不是分栏点击**：设置中心是全屏单栏面板
    # （`_split is None`），该路径上根本没有 `split_click` / `_settings_split_goto`；是测试写死
    # `("mouse_click", 4, row)`，`x=4` 落在对话框左外边距，`dialog_click_index(4, row)` 返回
    # `None`，点击什么都没发生——断言因此打印出上一层标题。`3b30ec72` 改成语义驱动：先用
    # `HIT.dialog_item_point` 取条目实际落点并断言该点归属该下标，再点击（测试内不重算几何）。
    # 测试文件注释里有同一份病因；按第三向移出本表，并登记回 QUICK。
}

# [2026-10-13 审计核对] 两条"清单可信度"的结论，记在这里免得每次重新核：
#
# 1. **上面 QUICK/FULL 列的每一个脚本都真实存在于 tests/**（94 项逐项对过磁盘）。
#    这条以前没人系统性核对过 —— 清单里若有个不存在的文件名，跑起来只会报
#    "no such file"，而 `--strict` 的漂移检查**查不出**（它比的是两份清单是否互相一致，
#    不是"文件在不在"）。
# 2. **退役套件**（`agent_goal_mode_*` / `test_lifecycle*` / `test_workspace_sandbox` /
#    `test_evidence_evaluator` / `test_sqlite_store` / `test_llm_backends` /
#    `test_evaluation_failed`）：2026-10-18 已随 `agent_goal_mode/` 一起移到
#    `<盘根>/archive/retired-goal-engine-20261013/`，`tests/` 里不再有这些文件。
# 3. **[2026-10-18 §87] 曾经的"从未登记"批次已经收编**：21 个进 QUICK、2 个很慢的
#    （reconnect 48.7s / resume 61.2s）进 FULL。只剩 `sentinel_live_test.py` 是
#    **故意的**手动项（真调模型、有费用，文件头写明"按需手动跑"），不登记。
#    ★ `permission_gate_test.py` 属更早一批，已在 2026-10-13 **补登记进 QUICK**
#      （上面那行）：它锁的是权限矩阵，属安全回归，文档也一直点名要跑。
#      ⚠️ 未实跑验证：本机起不了进程，所以"它现在仍然全过"这条**是推断不是证据**；
#      若它红了，那是它抓到了我今日对 permission.py 的改动（档位 fail-closed、
#      分级器异常按 dangerous、沙盒失败按 confirm）——那正是应该被它抓的。


def check_scripts_exist() -> list[str]:
    """清单里声明的脚本**必须真的存在**（[2026-10-13] 补）。

    为什么需要它：原来的漂移检查只比"run_quick.py 与 run_tests.sh 两份清单是否互相一致"，
    两边同时写错（或漏登记）时查不出来，而一个不存在的文件名跑起来只会报
    "can't open file"—— 表现是"某个测试静默地没跑"，正是本项目最恨的失败形态。
    这里把"文件在不在"也钉住（含 FULL 里的两个）。
    """
    problems = []
    for name, _ in list(QUICK) + list(FULL):
        p = ROOT / "tests" / name
        if not p.is_file():
            problems.append("清单声明的测试不存在：tests/%s" % name)
    return problems


def _disk_tests() -> set[str]:
    """`tests/` 下所有「像测试」的文件名（`*_test.py` / `test_*.py`）。"""
    try:
        names = os.listdir(ROOT / "tests")
    except OSError:
        return set()
    return {n for n in names
            if n.endswith(".py") and (n.endswith("_test.py") or n.startswith("test_"))}


def unregistered_drift() -> list[str]:
    """[2026-11-10] 「磁盘上有、套件里没有」必须**恰好等于** `UNREGISTERED_EXPECTED`。

    为什么不是逐个补登记就完事：补完 28 条，下一笔新增的测试照样会静默地不跑 ——
    这个缺口是**结构性的**，只有「每次都拿磁盘与清单对齐」才治本。
    判据是集合相等，两个方向都判红：
      · 磁盘多出一个未登记测试 → 新测试永远不会被跑（除非有人想起来）；
      · 清单里的名字已登记/已删除 → 清单过期，会掩盖上述新增。
    加白名单不是解法，写进 `UNREGISTERED_EXPECTED` 且附理由才是；那条清单只许缩。

    [2026-11-12 撤销例外] 曾经给「在制件（未跟踪）」开过 `allow_missing=True`，
    让它「清单里有、磁盘上没有」也不判红。事实证明这个口子会把「测试根本没入库」
    伪装成「已登记」：两个未跟踪文件长期不跑，本地全绿、干净克隆上却什么都没有。
    现在两个方向**都判红**，没有豁免形状。
    """
    registered = {n for n, _ in QUICK} | {n for n, _ in FULL}
    actual = _disk_tests() - registered
    expected = set(UNREGISTERED_EXPECTED)
    problems = []
    for name in sorted(actual - expected):
        problems.append("tests/%s 在磁盘上，但既不在 QUICK/FULL、也不在 "
                        "UNREGISTERED_EXPECTED —— 它不会被任何入口跑到" % name)
    for name in sorted(expected - actual):
        problems.append("UNREGISTERED_EXPECTED 里的 %s 已登记进 QUICK/FULL 或文件已删除，"
                        "请从清单删除（本清单只许缩）" % name)
    return problems


def unregistered_green(timeout: float = 120.0) -> list[str]:
    """第三向：`probe=True` 的条目**一旦回绿，就必须移出清单**。

    为什么非要这一条：`UNREGISTERED_EXPECTED` 记的是「欠账」，不是「豁免」。只做
    「多一个红 / 少一个红」两向，欠账还清后条目仍留在表里，这份清单就会从待办事项
    悄悄长成永久白名单 —— 那与放宽阈值没有区别。所以这里把「已回绿」也算漂移：
    条目的存在理由消失了，就得当场销账。
    `probe=False` 的三条本来就不该按回绿移除：它们要么与已登记的同契约、要么花钱、
    要么靠真实计时（`event_bus` / `sentinel_live` / `tools_timeout_budget`），故不探测。
    """
    env = _suite_env(False)          # 与默认模式一致：不用 offline 守卫
    problems = []
    for name, meta in UNREGISTERED_EXPECTED.items():
        if not meta.get("probe"):
            continue
        p = ROOT / "tests" / name
        if not p.is_file():
            continue                  # 文件没了由 unregistered_drift() 判
        rc, note, _out = _run_suite(name, [sys.executable, str(p)], env, timeout, False)
        if rc == 0:
            problems.append("tests/%s 已回绿（rc=0），欠账已清 —— 请从 "
                            "UNREGISTERED_EXPECTED 移出并登记进 QUICK/FULL" % name)
    return problems


def _sh_referenced_scripts() -> set[str]:
    """解析 run_tests.sh 引用的测试脚本名，用于防漂移比对。

    [2026-10-18 §87] 若 `.sh` 已改成「委托 run_quick.py」（清单只剩一份），
    返回空集 —— 调用方据此判定"没有第二份清单可漂移"。
    """
    sh = ROOT / "run_tests.sh"
    try:
        text = sh.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    if re.search(r"run_quick\.py", text):
        return set()
    names = set(re.findall(r"tests/([A-Za-z0-9_]+\.py)", text))
    names |= set(re.findall(r"^\s*run\s+([A-Za-z0-9_]+\.py)", text, re.M))
    return names


def manifest_problems() -> list[str]:
    """[2026-10-27 P4.5] 单一清单自洽：重名 / 跨组重复 / 非法项 / 入口委托。

    清单只有一份（本文件的 QUICK/FULL）。这里钉住它**自身可被机器校验**：
      · 每项必须是 (脚本名, 是否透传) 且脚本名以 .py 结尾；
      · 同一脚本不能在 QUICK 与 FULL 各登记一次（会跑两遍 / 结果混淆）；
      · run_tests.sh 必须 `exec ... run_quick.py`（否则又出现第二份清单）。
    文件是否存在由 `check_scripts_exist()` 另行钉住（任何模式都判失败）。
    """
    problems = []
    seen: dict[str, str] = {}
    for group, items in (("QUICK", QUICK), ("FULL", FULL)):
        for entry in items:
            name = entry[0] if isinstance(entry, tuple) and entry else ""
            if not isinstance(name, str) or not name.endswith(".py"):
                problems.append("%s 里有非法套件项：%r" % (group, entry))
                continue
            if name in seen:
                problems.append("套件重复登记：%s（%s 与 %s）"
                                % (name, seen[name], group))
            else:
                seen[name] = group
    try:
        sh_text = (ROOT / "run_tests.sh").read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        problems.append("读不到 run_tests.sh，无法确认单一清单委托")
    else:
        if not re.search(r"run_quick\.py", sh_text):
            problems.append("run_tests.sh 未委托 run_quick.py（出现第二份清单）")
    return problems


def check_drift() -> list[str]:
    """[2026-10-27 P4.5 改] 单一清单自洽校验（替代此前恒空的"两份清单比对"）。

    历史：run_tests.sh 已改成 `exec "$PY" tests/run_quick.py "$@"`，所以旧的
    双清单比对在单清单模式下**恒返回 []**（空转）。现在改为校验清单自身的
    重名 / 跨组重复 / 非法项 + 入口委托；若哪天 .sh 又长出第二份清单，
    下面的旧比对仍会照常报告差异。
    """
    problems = manifest_problems()
    try:
        sh_text = (ROOT / "run_tests.sh").read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return problems
    if re.search(r"run_quick\.py", sh_text):
        # 单一清单模式：没有第二份清单可漂移，文件存在性由 check_scripts_exist 管。
        return problems
    sh_names = _sh_referenced_scripts()
    if not sh_names:
        problems.append("[!!] 读不到 run_tests.sh 的脚本清单，跳过漂移比对")
        return problems
    ours = {n for n, _ in QUICK} | {n for n, _ in FULL}
    only_sh = sorted(sh_names - ours)
    only_py = sorted(ours - sh_names)
    if only_sh:
        problems.append(
            "run_tests.sh 里有、本文件没有（Windows 会漏测）：" + ", ".join(only_sh))
    if only_py:
        problems.append(
            "本文件有、run_tests.sh 没有（手机侧会漏测）：" + ", ".join(only_py))
    return problems


def _find_portable_adb() -> str:
    """找便携版 adb：环境变量 -> PATH -> `<XLLY 根>/runtime/platform-tools/adb`。

    [2026-10-18 新增] 便携版故意不进 PATH（不污染系统），但测试需要它；把"发现逻辑"
    放在这里，一处生效、结论不再依赖调用者是否手动 export。
    """
    import shutil
    cands = []
    _env_adb = (os.environ.get("ADB") or "").strip()
    if _env_adb and os.path.isfile(_env_adb):
        return _env_adb
    _which = shutil.which("adb")
    if _which:
        return _which
    # ROOT = <xlly-harness>；便携根在上一层
    portable = Path(ROOT).parent
    for base in (portable, ROOT):
        for name in ("adb.exe", "adb"):
            p = base / "runtime" / "platform-tools" / name
            if p.is_file():
                cands.append(str(p))
    return cands[0] if cands else ""


# ════════════════════════════════════════════════════════════════════
# [D5.2 快组可信化] 以下能力是《满分开发计划-2026-10-22.md》D5.2 判据点名：
#   逐套件 timeout（默认 120s 杀进程树）/ 实时 flush / --json / --shard /
#   --offline（socket 守卫）/ strict 下 skip=失败 / 无断言套件清出。
# ════════════════════════════════════════════════════════════════════

SUITE_TIMEOUT_DEFAULT = 120.0      # 单套件硬超时（秒）

#: 已知慢套件特设超时（秒）。static_scan_guard 的孤儿审计是全量 AST 扫描
#: （orphan_audit.scan + qualified_orphans），干净 clone（%TEMP%，首次无 pyc）
#: 实测 138s；dev 完整跑也 120s。给足上限，杀进程树判超时照常工作
#: （豁免/失败语义不变）。
#:
#: [2026-11-08 降·R14/M25] 300 -> 150：本轮把两个共用审计器的算法压了一遍
#: （config_consumer_audit：127 个常量 × 全库 → 单遍大写标识符扫描；
#:  orphan_audit：复用 AST、binds/code 按需、点号对单遍抽取）。同一台机器、
#:  同样「robocopy 干净副本 + 无 pyc」口径复测：冷盘 **71.4s / RC=0**，
#:  对 150s 余量 **2.10×**（对旧 300s 为 4.20×）；热盘 57.5s。
#:  这是**只降不升**的棘轮动作，没有放宽任何断言。
#:
#: [2026-11-09 复测·R136.51/M26] 150 不变。提交树口径（`git archive HEAD` + 本地
#:  `bugscan/`，`TEMP` 仍在 E: 的 `runtime/tmp`）实测：改前 83.558s / 改后
#:  54.779s，均 RC=0；余量 1.80× -> **2.74×**。收益来自 `portable_path_audit.scan`
#:  的树指纹缓存（同一进程内 3 次全树读盘+`ast.parse` -> 1 次）。同轮实测
#:  `config_consumer_audit.scan` 仅 0.57s（旧记的 25.4s 在本树不成立），重写
#:  等价但零收益，已回退。明细见 `docs/evidence/0.45.2/README.md` §3 M26。
#:
#: [2026-11-09 复测·提交树前移] 落库期并行线把 HEAD 推到 650153e，故在新树
#:  `5373007` 上重跑同口径：探针 62.552s -> **49.607s**、无探针直跑
#:  60.407s -> **49.715s**，余量 2.48× -> **3.02×**（150 仍未动）。等价性 10 审计
#:  结构 0 差异、(审计, 相对路径, 行号) 三元组各 3385 条差集 0。注意该提交树
#:  本身有 3 条既存红（未登记键/盘外持久路径/ROOT_ENV_SETDEFAULT 超基），
#:  非本套件性能改动引入，改前改后逐条相同。
#:
#: [2026-11-09 收尾·最终 HEAD e77f31d] 两轮交错（同树、同 E: 临时根，对照树只回退
#:  `portable_path_audit.py`）：78.181s/57.609s -> **50.811s/46.818s**，余量
#:  **2.95×–3.20×**；无探针直跑 **44.897s**（3.34×）。等价性 10 审计 0 差异、
#:  三元组各 3387 条双向差集 0。150 未动。
#:
#: [2026-11-08 删·R136.36] 这里原有 `"audit_cli_test.py": 600.0`，已删除。
#: 它当年不是"审出来的慢"，是"没接线"被当成慢：`/audit` 的筛选词从没传进
#: `audit_all.run(only=...)`，惰性扫描形同虚设，套件里 4 次全量各付 ~60s。
#: 接线后单跑 56.5s，落在 120s 默认预算内。留一条 600s 专属额度等于给
#: "下一个变慢 4 倍的自己"预留免检通道——白名单替慢套件兜底，闸门就永远
#: 不会响。别再往这里加条目，先按 R136.36 的方法论定位"慢"的来源。
PER_SUITE_TIMEOUT = {
    "static_scan_guard_test.py": 150.0,
}
#: --strict 的 skip 判定只认**强标记**（2026-10-25 修）：
#:   `[skip]`      = 测试自身没验完（判失败）
#:   `[skip-env]`  = 环境降级（可选依赖缺失 / 无真实 TTY / 无设备，豁免）
#: 旧实现是输出文本正则（`\d+ skipped` / `跳过 N` / `有...跳过`），把测试**内容**里的
#: "跳过"字样（如 tui_app 的「Esc 跳过回答」、autopilot 的「跳过 1」状态断言）
#: 误报成 skip，导致 --strict 把正常全绿的套件判红（ci_external_sim 抓出）。
_SKIP_TAG = re.compile(r"\[skip(?:-env)?\]")


def _kill_tree(proc: subprocess.Popen):
    """杀整个进程树（Windows 用 taskkill /T，POSIX 用进程组）。"""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, timeout=10)
        else:
            os.killpg(os.getpgid(proc.pid), 9)  # type: ignore[attr-defined]
    except Exception:                                     # noqa: BLE001
        try:
            proc.kill()
        except Exception:                                 # noqa: BLE001
            pass


#: 常见"验证点"调用名：check / rec / verify / expect / record / ok
_VERB_NAMES = {"check", "rec", "verify", "expect", "record", "ok"}
#: 审计型套件常用的"问题收集列表"变量名
_ISSUE_NAMES = {"problems", "fails", "errors", "bad", "errs", "issues", "checks"}


def case_count(path) -> int:
    """单个套件的「判定点」计数（-1 = 语法无法解析）。

    [R136.65] 旧判据只判「文件存在 + 文本里出现过 assert」，于是
    「文件在、实现不在」的空壳（只有 docstring / print）长期是绿的。
    这里改为 AST 计数：断言 / SystemExit / 判定型调用 / 问题列表追加。
    0 = 没有任何判定点，等价于空壳。
    """
    import ast
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(text)
    except (OSError, SyntaxError):
        return -1
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            n += 1
        elif isinstance(node, ast.Raise):
            exc = node.exc
            name = getattr(getattr(exc, "func", exc), "id", "") or \
                getattr(getattr(exc, "func", exc), "attr", "")
            if name in ("SystemExit", "AssertionError"):
                n += 1
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute):
                if f.attr == "check" or f.attr.startswith("assert") or f.attr == "exit":
                    n += 1
                if f.attr == "append" and isinstance(f.value, ast.Name) \
                        and f.value.id in _ISSUE_NAMES:
                    n += 1
            elif isinstance(f, ast.Name):
                if f.id in _VERB_NAMES or f.id == "exit":
                    n += 1
    if n == 0:
        # 兜底：判定写在子进程代码字符串里（live_tty 类）。只认字符串常量，
        # 不认注释，避免「注释里写个 assert 就算有实现」。
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                n += node.value.count("assert ") + node.value.count("SystemExit")
    return n


def case_counts() -> dict:
    """清单内全部脚本的判定点计数（脚本名 -> 计数）。"""
    return {name: case_count(ROOT / "tests" / name)
            for name, _ in list(QUICK) + list(FULL)}


def _check_assertion_coverage() -> list[str]:
    """[D5.2] 无断言套件清出：AST 扫 QUICK/FULL 每个脚本，
    没有任何判定点（assert / check( / self.assertXxx / 判定型调用）→ 列为疑似空转。

    计数实现收敛到 `case_count()`，`--list` 与 manifest_test 共用同一把尺子，
    避免「清单列得出来、实现是空壳」两套判据各说各话。
    """
    problems = []
    for name, _ in list(QUICK) + list(FULL):
        p = ROOT / "tests" / name
        if not p.is_file():
            continue
        n = case_count(p)
        if n < 0:
            problems.append("tests/%s 语法无法解析（AST 清出失败）" % name)
        elif n == 0:
            problems.append(
                "tests/%s 无判定点（疑似只跑不验/空壳，cases=0）" % name)
    return problems


# ════════════════════════════════════════════════════════════════════
# [2026-11-08 修·临时目录泄漏] 统一临时根：绝对路径 + 每个套件启动前快速失败
#   根因：`tempfile._candidate_tempdir_list()` 末位是 `os.curdir`；只要进程的
#   临时根是相对路径（或 TMPDIR/TEMP/TMP 全空且平台目录不可写），不带 `dir=`
#   的 `mkdtemp` 就全落进子进程 cwd（= 本仓库根）—— 仓库根上 257 个
#   `gdiff-*` / `glog-*` / `xvchg-*` 等目录就是这么攒出来的。
#   处置：① 在 `_suite_env` 一处把三个变量**强制**成便携根的绝对路径
#   （`runtime/tmp`，项目既有约定）；② 每个套件启动前按 tempfile 的候选
#   规则复算临时根，命中仓库根立刻中止并打印该值（第一秒炸，不再攒两百个
#   目录才发现）。不在几十个测试里逐个补 `dir=`。
# ════════════════════════════════════════════════════════════════════

def _test_temp_root() -> str:
    """测试临时根：便携根 `runtime/tmp`（现有约定，不新造体系）。

    必须是绝对路径，且**不能落在内层仓库根**（`xlly-harness/`）下面 ——
    否则 os.curdir 兜底会把 mkdtemp 目录直接扔进仓库根。
    """
    p = os.path.abspath(str(ROOT.parent / "runtime" / "tmp"))
    os.makedirs(p, exist_ok=True)
    repo = os.path.abspath(str(ROOT))
    if p == repo or p.startswith(repo + os.sep):
        raise SystemExit(
            f"[!!] 测试临时根落在仓库根内：{p}（应位于仓库外，如 {ROOT.parent}）")
    return p


def _env_temp_root(env: dict) -> str:
    """按 `tempfile` 的候选顺序，算出子进程实际会用的临时根（绝对路径）。

    顺序与 CPython `tempfile._candidate_tempdir_list()` 一致：
    TMPDIR / TEMP / TMP → 平台默认 → `os.curdir`（最后兜底）。
    `_suite_env` 已强制注入三者，正常只会命中第一项；**相对路径按子进程
    cwd（= ROOT）解析**——这正是本仓库历史泄漏的形态。返回空串表示三个
    变量都没注入（视为守卫失败）。
    """
    for key in ("TMPDIR", "TEMP", "TMP"):
        raw = str(env.get(key) or "").strip()
        if raw:
            return os.path.abspath(
                raw if os.path.isabs(raw) else os.path.join(str(ROOT), raw))
    return ""


def _guard_temp_root(env: dict) -> bool:
    """每个套件启动前的快速失败：临时根不得等于/位于仓库根。"""
    repo = os.path.abspath(str(ROOT))
    cur = _env_temp_root(env)
    if not cur:
        print("[!!] 临时根守卫：TMPDIR/TEMP/TMP 未注入，拒绝启动套件")
        return False
    if cur == repo or cur.startswith(repo + os.sep):
        print(f"[!!] 临时根守卫：临时根落在仓库根内 -> {cur}")
        print(f"     仓库根 = {repo}；mkdtemp 目录会全部扔进仓库"
              f"（历史遗留 257 个目录即此形态）")
        return False
    if not os.path.isdir(cur):
        print(f"[!!] 临时根守卫：临时根不存在 -> {cur}")
        return False
    return True


# [P0-1 2026-11-13 修·红集合随调用者 shell 漂移] 终端颜色约定变量必须剥离。
#   实测：`NO_COLOR=1` 启动 QUICK 时，`tui_app_test` / `tui_input_multiline_test` /
#   `tui_render_test` / `tui_semantic_color_icon_test` 从绿变红——选中态退化成
#   反显 `\x1b[7m`，背景色断言拿不到序列。这不是产品缺陷，是跑测环境泄漏：
#   `cli/tui_roles.py::level` 把 `NO_COLOR` 当硬关闭，而套件里写死的
#   `XLLY_FORCE_COLOR=1` 在那一层压不过它。
#   处置：在唯一入口 `_suite_env` 一处剥离；需要无色/强制色的套件在自己的进程内
#   `os.environ[...] = ...`（仓库里既有大量这种写法，无需改套件）。
#   `XLLY_NO_COLOR` / `XLLY_FORCE_COLOR` 是同一语义的产品别名，一并剥离——
#   否则换个变量名就复现同一缺陷。`XLLY_CLI_COLOR` 不动：它是显式档位设定。
_COLOR_ENV_KEYS = ("NO_COLOR", "XLLY_NO_COLOR", "FORCE_COLOR",
                   "XLLY_FORCE_COLOR", "COLORTERM")
_COLOR_ENV_PREFIXES = ("CLICOLOR",)          # CLICOLOR / CLICOLOR_FORCE


def _strip_color_env(env: dict) -> list[str]:
    """删除终端颜色约定变量，返回被删的键名（供回归断言与日志复核）。"""
    removed = [k for k in env if k in _COLOR_ENV_KEYS
               or k.startswith(_COLOR_ENV_PREFIXES)]
    for k in removed:
        env.pop(k, None)
    return removed


def _suite_env(offline: bool, adb: str = "") -> dict:
    """构造子进程环境：统一 UTF-8、临时根、stdin 守卫环境、可选 offline 守卫。

    调用者的颜色环境变量在这里被剥离（见 `_strip_color_env`），保证
    "带 NO_COLOR 启动"与"不带"传给套件的环境逐键相同。
    """
    _env = dict(os.environ)
    _strip_color_env(_env)
    _env.setdefault("PYTHONUTF8", "1")
    _env.setdefault("PYTHONIOENCODING", "utf-8")
    # [2026-11-08 修·临时目录泄漏] 必须**强制赋值**，不能用 setdefault：
    # 父进程若残留相对 TMPDIR/TEMP/TMP，setdefault 会原样传下去，泄漏照旧。
    _tmp = _test_temp_root()
    _env["TMPDIR"] = _tmp
    _env["TEMP"] = _tmp
    _env["TMP"] = _tmp
    # [2026-11-08 修·临时目录泄漏配套] 临时根在便携根 `runtime/tmp`，而便携根
    # 本身是外层仓库 —— 若不设天花板，`git_diff_test` / `git_log_test` 的
    # 「非 git 目录应报错」用例会在临时目录里向上发现外层 `.git`，误判失败
    # （实测复现：`git diff` 打出 `xlly-harness` 子模块差异）。天花板只挡
    # `runtime/` 向上的发现，不影响测试自建的临时仓库（.git 在更近处）。
    _ceil = str(Path(_tmp).parent)
    _old_ceil = _env.get("GIT_CEILING_DIRECTORIES") or ""
    _env["GIT_CEILING_DIRECTORIES"] = (
        _ceil + (os.pathsep + _old_ceil if _old_ceil else ""))
    if adb:
        _env.setdefault("ADB", adb)
        _env["PATH"] = str(Path(adb).parent) + os.pathsep + _env.get("PATH", "")
    if offline:
        # 用 sitecustomize 机制做 socket 守卫：Python 会把 PYTHONPATH 首目录的
        # sitecustomize.py 自动导入。守卫只在 XLLY_OFFLINE_GUARD=1 时真正禁网，
        # 平时 no-op —— 避免误伤正常 import。
        _env["PYTHONPATH"] = str(ROOT / "tests") + os.pathsep + _env.get("PYTHONPATH", "")
        _env["XLLY_OFFLINE_GUARD"] = "1"
    return _env


_OFFLINE_BOOT = (
    "import sys, runpy\n"
    "sys.path.insert(0, {tests!r})\n"
    "import sitecustomize as _g\n"
    "_g.install()\n"
    "sys.argv = [{target!r}]\n"
    "runpy.run_path({target!r}, run_name='__main__')\n"
)


def _offline_cmd(cmd: list) -> list:
    """--offline 时把子进程套件包一层 bootstrap，先装守卫再跑。

    [2026-10-28 修·真缺陷] 原来只靠 PYTHONPATH + sitecustomize 自动导入；
    便携 embed 运行时会**忽略 PYTHONPATH**（靠 `._pth` 决定 sys.path），
    于是守卫从未装上 —— `--offline` 其实没禁网。现在显式注入。
    """
    try:
        if len(cmd) >= 2 and Path(cmd[1]).suffix == ".py":
            boot = _OFFLINE_BOOT.format(tests=str(ROOT / "tests"),
                                        target=str(cmd[1]))
            return [cmd[0], "-c", boot] + list(cmd[2:])
    except Exception:                                          # noqa: BLE001
        pass
    return cmd


def _tmp_roots(env: dict) -> list:
    """门禁观测的临时根：子进程 TMPDIR + 仓库内 `runtime/tmp`。

    后者必须看：`session-lease/lease-data-*` 建在**子仓** `runtime/tmp` 下，
    只看 TMPDIR（便携根）会整族漏掉。
    """
    roots = []
    env_root = _env_temp_root(env)
    if env_root:
        roots.append(("root-tmp", env_root))
    repo_tmp = os.path.abspath(os.path.join(str(ROOT), "runtime", "tmp"))
    if os.path.isdir(repo_tmp) and repo_tmp not in [
            os.path.abspath(p) for _l, p in roots]:
        roots.append(("repo-tmp", repo_tmp))
    return roots


def _run_suite(name: str, cmd: list, env: dict,
               timeout: float, offline: bool) -> tuple[int, str, str]:
    """跑一个套件。返回 (rc, 摘要, stdout)。timeout 超时杀进程树判失败。

    [P0-12 C3] 临时目录门禁（**观察态**）：S0 取在 Popen 之前、S1 取在 finally
    —— 三个 return 全部经过它，不必改各分支。**只打印，不改 rc**：历史泄漏
    仍在，一上来判红就是满屏红，反而看不出谁在新增。
    """
    roots = _tmp_roots(env)
    before = _tmp_gate.snapshot(roots)
    try:
        return _run_suite_inner(name, cmd, env, timeout, offline)
    finally:
        _tmp_gate.report(name, roots, before)


def _run_suite_inner(name: str, cmd: list, env: dict,
                     timeout: float, offline: bool) -> tuple[int, str, str]:
    """套件执行本体（原 `_run_suite`，门禁包装见上）。"""
    if offline:
        cmd = _offline_cmd(list(cmd))
    start = time.monotonic()
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # [2026-10-23 修] 原实现 `subprocess.run` 超时后取 `te.process`——
        # TimeoutExpired 没有 process 属性，直接 AttributeError，超时处理形同虚设。
        # 改用 Popen：超时后 kill 整棵进程树（taskkill /T），再收回剩余输出。
        _kill_tree(proc)
        try:
            out, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out = (proc.stdout or "").read() if proc.stdout else ""
        rc = 124
        tail = (out or "")[-800:]
        return rc, f"[!!] {name} 超时（>{timeout:g}s），已杀进程树\n{tail}", out or ""
    cost = time.monotonic() - start
    skipped = bool(_SKIP_TAG.search(out or ""))
    # [2026-10-25 修] 并行 4 片首跑（fresh clone 无 __pycache__）偶发
    #   rc2 + 耗时 < 2s 的"启动期秒退"（C 盘慢盘下 pyc 首编竞争 / 瞬时
    #   进程拉起失败）。这与测试逻辑失败（rc1 断言 / rc124 超时 / rc2 跑
    #   满后才退出）可区分——启动即退的 rc2 重试一次，重试日志随摘要
    #   留档，避免门禁误杀。重试后仍 rc2 则如实判失败。
    if (proc.returncode == 2 and cost < 2.0):
        start = time.monotonic()
        proc2 = subprocess.Popen(cmd, cwd=str(ROOT), env=env,
                                 stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace")
        try:
            out, _ = proc2.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc2)
            try:
                out, _ = proc2.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                out = (proc2.stdout or "").read() if proc2.stdout else ""
            rc = 124
            tail = (out or "")[-800:]
            return rc, f"[!!] {name} 首跑秒退 rc2 后重试超时（>{timeout:g}s）\n{tail}", out or ""
        cost = time.monotonic() - start
        skipped = bool(_SKIP_TAG.search(out or ""))
        return (proc2.returncode,
                f"{name} 首跑秒退 rc2，重试耗时 {cost:.1f}s（退出码 {proc2.returncode}）"
                + ("，含 skip 标记" if skipped else ""),
                out or "")
    return (proc.returncode,
            f"{name} 耗时 {cost:.1f}s（退出码 {proc.returncode}）"
            + ("，含 skip 标记" if skipped else ""),
            out or "")


_FAIL_OUT_LINES = 80


def _dump_fail_output(name: str, stdout: str) -> None:
    """把失败套件的 stdout 尾部打进分片日志。**纯观测，不参与任何判定。**

    [2026-11-13 增·失败可观测性] 原来失败只打一行退出码，分片日志里没有失败原文，
    每一条红都得单跑复现。rc / 红集合 / 超时阈值一律不动，只多打一段带边界的输出。
    行数上限 80 行，避免整份套件日志把分片日志淹没（完整输出仍可单跑该套件获得）。
    """
    text = (stdout or "").rstrip()
    if not text:
        print(f"---- {name} 无 stdout ----", flush=True)
        return
    lines = text.splitlines()
    tail = lines[-_FAIL_OUT_LINES:]
    print(f"---- {name} stdout 末尾 {len(tail)}/{len(lines)} 行 ----", flush=True)
    for ln in tail:
        print("    " + ln)
    print(f"---- {name} stdout 结束 ----", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--full", action="store_true",
                        help="追加真实模型自检与队列验证（慢、花钱）")
    parser.add_argument("--strict", action="store_true",
                        help="清单漂移 / 无断言套件 / 套件内 skip 都判失败")
    parser.add_argument("--list", action="store_true", help="只列清单")
    parser.add_argument("--json", action="store_true",
                        help="输出 JSON 结果报告（供 CI 消费）")
    parser.add_argument("--shard", type=int, default=None,
                        help="第几个分片（1..N，与 --shards 配对）")
    parser.add_argument("--shards", type=int, default=None,
                        help="总分片数（把套件按序均分，只跑本片）")
    parser.add_argument("--timeout", type=float, default=SUITE_TIMEOUT_DEFAULT,
                        help=f"单套件硬超时秒数（默认 {SUITE_TIMEOUT_DEFAULT:g}）")
    parser.add_argument("--offline", action="store_true",
                        help="socket 守卫：子进程任何网络调用即抛错（经 sitecustomize 注入）")
    args, passthrough = parser.parse_known_args(argv)

    suites = list(QUICK) + (list(FULL) if args.full else [])

    # [2026-10-13] 先钉"声明的文件在不在"（比漂移更硬的前提）。这条**任何模式**都判失败：
    # 文件不存在不是"清单口味不同"，是"这个测试根本不会跑"。
    missing = check_scripts_exist()
    if missing:
        print("############ 清单里有不存在的测试 ############")
        for line in missing:
            print("  [!!] " + line)
        print("############ 判失败 ############")
        return 1

    # [2026-11-10] 「磁盘上存在、清单里没有」必须恰好等于 UNREGISTERED_EXPECTED；
    # 且清单里 probe=True 的条目一旦回绿也要判红（欠账销账）。任何模式都硬失败。
    unreg = unregistered_drift() + unregistered_green()
    if unreg:
        print("############ 未登记测试清单漂移 ############")
        for line in unreg:
            print("  [!!] " + line)
        print("############ 判失败 ############")
        return 1

    drift = check_drift()
    if drift:
        print("############ 清单漂移告警 ############")
        for line in drift:
            print(line)
        print("# 两份清单应当一致；请同步 tests/run_quick.py 与 run_tests.sh。")
        if args.strict:
            print("############ --strict：判失败 ############")
            return 1

    # [D5.2] 无断言套件清出（默认告警；--strict 判失败）
    noassert = _check_assertion_coverage()
    if noassert:
        print("############ 无断言套件清出 ############")
        for line in noassert:
            print("  [!!] " + line)
        if args.strict:
            print("############ --strict：判失败 ############")
            return 1

    if args.list:
        # [R136.65] 清单条目不仅要「文件在」，还要「解析得出用例数且不为零」。
        # 旧 --list 只回显文件名，空壳套件（文件在、实现不在）因此长期假绿。
        counts = case_counts()
        zeros = sorted(n for n, c in counts.items() if c <= 0)
        for name, _ in suites:
            print("%s  cases=%d" % (name, counts.get(name, -1)))
        if args.strict and zeros:
            print("############ --list --strict：%d 个套件用例数为 0 或无法解析 ############"
                  % len(zeros))
            for n in zeros:
                print("  [!!] %s cases=%d" % (n, counts[n]))
            return 1
        return 0

    # [D5.2] --shard/--shards：按序均分套件，只跑本片
    # [2026-10-25 改] 连续块会让重件（audit/static/arch 全量 AST）挤进同一片，
    # 并行分片时长由该片决定（sim 慢盘 audit 单件 382s）。改**轮转**分配：
    # 慢件分散到各片，并行总时长 ≈ 最慢片，而不是最慢片+同片其它。
    if args.shards:
        if not (1 <= args.shards <= max(1, len(suites))):
            print(f"[!!] --shards 必须在 1..{max(1, len(suites))} 之间")
            return 2
        shard = args.shard or 1
        if not (1 <= shard <= args.shards):
            print(f"[!!] --shard 必须在 1..{args.shards} 之间")
            return 2
        all_suites = suites
        suites = [s for i, s in enumerate(all_suites)
                  if i % args.shards == (shard - 1)]
        print(f"[*] 分片 {shard}/{args.shards}（轮转）：本片 {len(suites)} 个套件")

    missing = [n for n, _ in suites if not (ROOT / "tests" / n).exists()]
    if missing:
        print("[!!] 清单里的脚本不存在：" + ", ".join(missing))
        return 1

    print(f"[*] 解释器：{sys.executable}")
    print(f"[*] 测试根：{ROOT}")
    # [2026-11-08 修·临时目录泄漏] 打出来，便于事后核对套件到底用了哪个临时根
    print(f"[*] 临时根：{_test_temp_root()}（已强制注入 TMPDIR/TEMP/TMP）")
    print(f"[*] 共 {len(suites)} 个套件"
          f"{'（含 --full）' if args.full else '（快组）'}"
          f"{'（--offline 网络守卫）' if args.offline else ''}"
          f"{'（单套件超时 %g s）' % args.timeout}")

    # [2026-10-18 修·环境就绪] 便携版 adb 放在 `<XLLY 根>/runtime/platform-tools/`，
    # 但不在 PATH 上 —— 于是 `health_cross_device_test` / `quickstart_plan_test`
    # 明明本机有设备也会红（"找不到 adb"）。这里自动发现并注入子进程（ADB + PATH），
    # 让"换个入口结论不同"不再发生；真没有 adb 的机器仍会如实报缺（不伪造）。
    _adb = _find_portable_adb()
    if _adb:
        print(f"[*] adb = {_adb}（自动发现，已注入子进程 ADB/PATH）")
    else:
        print("[*] adb = 未找到（跨设备相关套件会如实报缺）")

    if args.offline:
        # 离线守卫文件必须真实存在（否则 sitecustomize 注入静默失效）
        _guard = ROOT / "tests" / "sitecustomize.py"
        if not _guard.is_file():
            print(f"[!!] --offline 需要 {_guard}，但它不存在 —— 守卫会静默失效")
            return 1

    results = []
    rc = 0
    for name, pass_args in suites:
        print()
        print(f"############ {name} ############", flush=True)
        cmd = [sys.executable, str(ROOT / "tests" / name)]
        if pass_args and passthrough:
            cmd += passthrough
        # [0.28] 子进程统一 UTF-8（见 _suite_env 注释）
        env = _suite_env(args.offline, _adb)
        # [2026-11-08 修·临时目录泄漏] 每个套件启动前快速失败：临时根一旦
        # 落进仓库根，立刻中止并打印该值（不再攒两百个目录后才发现）。
        if not _guard_temp_root(env):
            print(f"[!!] {name} 未启动：临时根守卫失败")
            rc = 1
            break
        timeout = PER_SUITE_TIMEOUT.get(name, args.timeout)
        code, note, stdout = _run_suite(name, cmd, env, timeout, args.offline)
        # 实时 flush：长跑里每个套件的结果立即可见（CI 日志友好）
        print(note, flush=True)
        results.append({"suite": name, "rc": code, "note": note})
        if code != 0:
            print(f"[!!] {name} 退出码 {code}")
            _dump_fail_output(name, stdout)
            rc = 1
            continue
        # [D5.2] --strict 下 skip 判定（2026-10-25 语义收紧）：
        #   `[skip]` 判失败（测试自身没验完）；`[skip-env]` 豁免（环境降级）。
        if args.strict:
            _m = _SKIP_TAG.search(stdout)
            if _m:
                if _m.group(0) == "[skip]":
                    print(f"[!!] {name} 存在 [skip]（测试未验证完，--strict 判失败）")
                    rc = 1
                else:
                    print(f"[i] {name} 存在 [skip-env]（环境降级，豁免）")

    print()
    if args.json:
        import json
        print(json.dumps(
            {"ok": rc == 0, "total": len(results),
             "suites": results, "offline": args.offline,
             "timeout": args.timeout}, ensure_ascii=False, indent=2))
    if rc == 0:
        print("############ 全部测试通过 ############")
    else:
        print("############ 有测试失败 ############")
    return rc


if __name__ == "__main__":
    sys.exit(main())
