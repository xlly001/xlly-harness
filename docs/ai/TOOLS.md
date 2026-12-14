# 工具系统（TOOLS）

> 事实源：只读代码 + 只读 AST 扫描（`xlly_harness/tools/**`、`xlly_harness/capabilities/**`）。
>
> **计数口径归属（2026-11-08 起）**：`docs/reference/TOOLS-INVENTORY.md`
> （`scripts/gen_ai_docs.py` 生成，静态口径 **604 = 593 装饰器 + 11 动态别名**）
> 与运行时 `TOOL_MAP` 是唯一数字源；`xlly_harness/tools/manifest.json` 是登记数据
> （604 条，core 33 / extended 571），当前**没有**生成脚本，改工具后需手工同步。
> 本文只解释口径并复述这些数字，不另立标准；`xlly_harness/tools/README.md` 引用本文 §3，
> 不再平行维护同一批计数。运行期实际注册数还取决于平台与导入是否成功。

## 1. 注册机制

- 注册表本体在 `xlly_harness/tools/registry.py`：`TOOLS` 存 schema 列表、`TOOL_MAP` 存实现
  （`registry.py:L8-L9`）。不变量是「实现数 == schema 数」，别名单独放 `TOOL_ALIASES`
  且不参与计数（`registry.py:L11-L21`）。
- 两种写法（`registry.py:L242-L281`）：
  - 显式：`@tool("name", "说明", {params}, [required], timeout=秒)`；
  - 裸装饰器：`@tool`，从函数签名 + docstring 首行推断 schema（`registry.py:L205-L239`）。
- 同名重复注册会**同时替换实现与 schema**，并留下 warning/quiet 审计；插件覆盖内置工具时
  额外告警（`registry.py:L159-L202`）。这是热加载与插件安全的入口约束。
- 每个工具记录归属模块 `_TOOL_OWNER`，供热加载精确摘除/回滚（`registry.py:L106-L109`、
  `registry.py:L859-L929`）。
- 工具执行只有一个出口 `execute()`（`registry.py:L783-L849`），依次经过：未知工具自愈 →
  计划模式闸门 → 权限闸门 → 必填参数校验 → preflight 前置探测 → 执行 → 统一异常格式化。
  子 agent、专家团、定时任务、工作流、MCP、Web 端都直接调它，因此安全闸门只挂这一处。
- 成败判定以错误前缀 `ERR_PREFIXES`（共 14 项，`registry.py:L31-L60`）为准，
  `result_ok()` 不再用「结果是否以 `[` 开头」猜测（`registry.py:L284-L290`）。
- 长跑工具超时：`@tool(..., timeout=)` 优先；否则查中心表 `_LONG_TOOL_TIMEOUTS`
  （20 项，`xlly_harness/agent/parallel_tools.py:L58-L84`），最后回落到全局
  `config.TOOL_TIMEOUT`（`parallel_tools.py:L87-L118`）。当前没有工具使用装饰器的
  `timeout=` 参数（AST 统计 0 处），长任务靠中心表兜底。

## 2. 加载机制

- `xlly_harness/tools/__init__.py` 的 `load_builtin()` 扫描并导入全部工具模块
  （`__init__.py:L86-L148`）：
  - `tools/*.py`（跳过 `registry`/`__init__`/下划线开头）；
  - `capabilities/**/{tools.py,*_tools.py}`；
  - `tools/` 下任意平台子包（如 `tools/linux/*.py`）。
- 幂等、增量；单模块导入失败只进 `failed` 字典，不影响其余工具。加载过程可后台进行，
  `is_loading()` 供界面显示；`ensure_loaded()` 是唯一允许等待的地方（有 30 秒上限，
  `__init__.py:L156-L184`）。
- 当前 AST 统计：**145 个模块文件声明了 `@tool`、共 593 条装饰器声明**
  （`tools/` 141 个文件 552 条，`capabilities/` 4 个文件 41 条）；另有
  **3 个模块通过 `_make_alias`/`_make_win_alias` 动态注册 11 个别名**
  （`record.py`、`uia.py`、`dialogs.py`）。两者合并去重后唯一工具名 **604**，
  与运行时 `ensure_loaded()` 之后 `len(TOOL_MAP)` 实测一致。
  （扫描范围含 `tools/linux/` 与 `capabilities/`。）

## 3. 数量口径（重要，避免继续漂移）

| 口径 | 数字 | 来源/说明 |
|---|---|---|
| 运行时注册表（权威） | **604** | `ensure_loaded()` 后 `len(TOOL_MAP)`，Windows 实测 |
| 唯一工具名（静态合计） | **604** | 593 条装饰器 + 11 条 helper 动态注册，无重名 |
| `@tool(...)` 装饰器声明 | 593 | 全包 AST（145 个文件），含裸 `@tool` |
| helper 动态注册别名 | 11 | `_make_win_alias` 7 + `_make_alias` 4，装饰器 AST 看不到 |
| 行首 `@tool` 文本匹配 | 596 | grep 级口径：593 条真装饰器 + 3 行文档/模板示例（`plugin_dev.py:76`、`registry.py:315-316`） |
| `tools/` 内装饰器 | 552 | 593 − capabilities 41 |
| capabilities 装饰器 | 41 | 4 个 `capabilities/**/tools.py` |
| 旧本文局部扫描 | 546 | 【废弃】曾只扫局部且漏动态别名，与 604 口径无关，仅留作历史对照 |

复现运行时真值（`XLLY_DATA` 指向临时目录，避免污染真实数据根）：

```bash
python -c "from xlly_harness.tools import ensure_loaded; import xlly_harness.tools.registry as r; ensure_loaded(); print(len(r.TOOL_MAP))"
```

> 口径约定：`docs/ai/` 与 `scripts/gen_ai_docs.py` 统一采用**静态可复现口径 604**
> （593 装饰器 + 11 helper 动态注册）；运行时 `TOOL_MAP` 在 Windows 实测同为 604，
> 但平台专属模块导入失败时可能略低，此时以实测输出为准并在此登记差异。

## 4. 常驻工具（CORE_TOOLS）

`CORE_TOOLS` 共 **33 个名字**（`registry.py:L63-L92`），按用途：

| 分组 | 工具 |
|---|---|
| 文件/Shell | `run_shell`、`run_shell_bg`、`read_file`、`write_file`、`append_file`、`edit_file`、`list_dir` |
| 记忆 | `remember`、`recall`、`forget` |
| 上下文 | `context_status`、`context_clean`、`context_compress`、`context_cache` |
| 输出/计划 | `styled_output`、`emit_plan`、`data_table`、`render` |
| 数据/查询 | `db_query` |
| 发现/交互 | `find_tools`、`ask_user` |
| 子 agent/团队 | `spawn_subagent`、`list_teams`、`run_team` |
| 技能 | `skill_list`、`skill_view`、`skill_save`、`skill_run` |
| 安全底线 | `emergency_stop`、`approval_gate` |
| 自维护/互联 | `self_upgrade_mode`、`agents_lang`、`wake_termux_api` |

注意 `wake_termux_api` 属于 Android 专属（`tools/platform_tools.py:L62`），在 Windows/Linux/macOS
上会被平台过滤，**实际常驻为 32 个**（`filter_names(CORE_TOOLS)` 实测 32）；Android 上为 33 个。

## 5. 解锁与可见性

- 可见集合 = `CORE_TOOLS ∪ _UNLOCKED`；全开模式下为全部已注册工具
  （`registry.py:L480-L508` 的 `get_tools()` / `L511-L517` 的 `list_names()`）。
- 解锁清单持久化在 `<数据根>/unlocked_tools.json`，结构
  `{"unlock_all": bool, "tools": [...]}`，原子写入且**刻意不清理**已不存在的名字
  （`registry.py:L112-L156`）。
- 三套解锁状态（`registry.py:L94-L104`、`L544-L596`）：
  - `_UNLOCKED`：预设基线解锁；
  - `_TRANSIENT`：`find_tools` 的临时解锁，回合结束由 `lock_transient()` 收回；
  - `_UNLOCK_ALL`：工具全开，持久化，重启后仍有效。
- 切换预设时 `set_baseline()` 清空并重建解锁集（`registry.py:L577-L586`）；
  配置为空且非全开时，`config.apply()` 会按 `current_preset` 的 tier 自动补一次基线
  （`config.py:L1356-L1369`）。
- 档位表 `TOOL_TIERS`（`config_loader.py:L452-L678`）与预设 `PRESETS`（L682-L751）：
  `low` 只核心（表内为空）、`mid` 66、`high` 127、`xhigh` 248、`ultra` 332、`max` 全开（原始条数）。
  在 Windows 上经平台过滤后为 51/87/194/271，再与已注册名求交后为 48/82/189/266。
  xhigh/ultra 内部有重复名（去重后 245/328）。
- 档位表存在 5 个**未注册的死名字**（`list_models`、`switch_model`、
  `list_model_providers`、`token_quota`、`token_viz`），登记了也不会生效；604 个注册工具中
  有 281 个不在任何档位里（其中 31 个是核心工具；核心里的 `list_teams`/`run_team` 在 ultra 档），
  其余只能靠 `find_tools`/全开或 CORE 常驻拿到。

## 6. find_tools / unlock_all 机制

- `find_tools(query)`（`tools/discovery.py:L101-L155`）：对**注册表全部 schema** 打分
  （名称命中 +3、描述命中 +1），取前 8；中文先按 `_ZH_ALIAS` 映射成英文词根
  （`discovery.py:L11-L80`）。命中后调 `unlock(names, transient=True)`，
  下一轮可见，回合结束自动锁回。
- 零命中时返回按类目统计的分布提示，并指引用 `unlock_all_tools`
  （`discovery.py:L121-L136`）。
- `unlock_all_tools` 置 `_UNLOCK_ALL` 并落盘（重启仍生效）；`lock_all_tools` 回到核心集；
  `list_unlocked` 只读展示（`discovery.py:L158-L189`）。
- 权限/计划模式不依赖解锁：`execute()` 只要名字在 `TOOL_MAP` 里就能调；
  解锁影响的是**发给模型的 schema**（`registry.py:L480-L508`、`L783-L849`）。

## 7. 别名与热加载

- 别名表 `TOOL_ALIASES` 当前只有一条：`agentlang -> agents_lang`
  （`tools/agents_lang_tools.py:L388-L389`）。`execute()` 先查真名、再翻译一次别名
  （`registry.py:L789-L805`）；别名不占 `TOOL_MAP`、不增加计数。
- 热加载 `xlly_harness/hotload.py`：按 mtime+size 指纹扫描内置工具模块、外部插件、
  `config.toml`、技能库（`hotload.py:L1-L21`）；`loop.run_agent` 每轮开头调
  `hotload.tick()`（`agent/loop.py:L912-L926`）。重载前 `registry.snapshot()`，
  失败 `registry.restore()` 原样回滚（`registry.py:L895-L929`）。
- 插件模块统一前缀 `xlly_plugin_`，热加载默认每轮上限 40、冷却 1 秒，
  新工具默认自动解锁（`hotload.py:L64-L81`、`config_loader.py:L335-L341`）。

## 8. 按子系统分组的代表工具

| 子系统 | 代表工具（模块） |
|---|---|
| 文件/Shell | `read_file`/`write_file`/`edit_file`/`search_files`（`files.py`）、`run_shell`（`shell.py`）、`preview_diff`（`file_diff.py`） |
| 记忆/知识 | `remember`/`recall_semantic`/`episode_*`（`memory_tools.py`）、`rag_*`（`rag_tools.py`）、`ckg_*`（`ckg_tools.py`） |
| 上下文 | `context_*`（`context_tools.py`）、`zone_*`/`split_context`（`context_zone.py`） |
| Agent/团队/并行 | `spawn_subagent`、`list_teams`/`run_team`、`parallel_subagents`/`pipeline_subagents`、`autopilot_*`（`autopilot_tools.py`） |
| 模式/权限/安全 | `ask_user`、`set_permission`/`get_permission`、`sandbox_run`/`confirm_ask`/`approval_gate`/`emergency_stop`、`get_auto_approve`/`set_auto_approve` |
| 配置/自维护 | `get_config`/`set_config`/`apply_preset`（`config_tools.py`）、`self_*`（`self_upgrade.py`）、`hot_reload`/`plugin_*`、`self_diagnose`/`which_tools` |
| 学习/技能 | `skill_*`（`skills_tools.py`）、`add_lesson`/`reflect_now`/`find_skill`（`growth_tools.py`） |
| Web/网络/浏览器 | `web_search`/`web_read`/`download_file`（`web_advanced.py`）、`browser_*`（`browser_cdp.py`）、`net_dns`/`net_ping`/`net_http_probe`/`net_cert`（`netops.py`） |
| 办公/媒体/视觉 | `create_docx`/`read_xlsx`/`create_pptx`（`office.py`）、`pdf_read`/`image_ocr`/`audio_transcribe`（`media.py`）、`see_image`、`vision_*` |
| 设备互联 | `agents_lang` + `peer_*`（`agents_lang_tools.py`）、`devices_list`/`adb_*`/`serial_*`（`device_link.py`）、`pc_*`（`pc_link.py`/`pc_bootstrap.py`/`pc_smb.py`）、`smb_*` |
| 调度/任务/批处理 | `schedule_*`、`task_*`（`task_tools.py`）、`task_submit`/`task_status`（`capabilities/tasks`）、`batch_run`/`batch_list`、`job_*` |
| 工作区/会话 | `list_workspaces`/`switch_session`/`browse_dir` 等 13 个（`workspaces_tools.py`） |
| 数据/编码/开发 | `b64_codec`/`json_tool`/`csv_tool`/`text_diff` 等 12 个（`datax.py`）、`http_request`/`dir_tree`/`code_stats`（`devkit.py`）、`data_read`/`data_query`（`data_tools.py`） |
| 录制/UI 自动化 | `record_start`/`macro_play`（`record.py`）、`uia_*`、`win_input` 7 个、`android_uia_*` |
| 观测/自检 | `tool_context_*`、`selfcheck_report`、`diagnostics.py` 的 `self_diagnose`/`which_tools` |

## 9. 平台专属工具

单一事实源是 `tools/platform_tools.py`（`registry._platform_ok()` 只查它，
查询异常时放行，`registry.py:L293-L303`；`filter_names()` 保持顺序去重）。
AST 实测集合大小：`WINDOWS_ONLY` **86**、`ANDROID_ONLY` **86**、`LINUX_ONLY` **13**、
`MACOS_ONLY` **1**。`WINDOWS_ONLY` 恰好等于已注册的全部 86 个 `win_*`（无遗漏、无多余）；
`ANDROID_ONLY` 86 = 78 个 `android*` 装饰器名 + 8 个 Termux/原生弹窗工具
（`android_ask_dialog`、`take_photo_and_see`、5 个 `termux_*`、`wake_termux_api`）；
早期「29 个 Android 工具未进平台表」的缺口已补齐。

- Windows 专属：`win_*` 全部模块（`win_adapt`、`win_admin`、`win_sys`、`win_input`、
  `win_netdiag`、`win_sysadv`、`win_ui`、`win_file` 等）。
- Android/Termux 专属：`android*.py` + `termux.py` + Android 原生弹窗 + `wake_termux_api`；
  当前 78 个 `android*` 装饰器名已全部登记进 `ANDROID_ONLY`。
- Linux 专属：`tools/linux/desktop.py` 11 个 + `linux_ask_dialog` + `lin_netdiag`
  （`LINUX_ONLY` 共 13，`lin_netdiag` 已登记）。
- macOS 专属：目前只有 `macos_ask_dialog`；`tools/macos/` 目录尚不存在。
- 平台判定优先级：先问 `platforms.get_platform_adapter().name`，再兜底
  `sys.platform` / `PREFIX`（`platform_tools.py:L148-L169`）。

## 10. 已知口径缺口

- 注册数量已完成收敛：运行时 `TOOL_MAP` = 静态口径 `TOOLS-INVENTORY.md` = **604**
  （593 装饰器 + 11 动态别名）。历史上的 546/505/492/553/540 等局部扫描值【废弃】；
  平台专属模块导入失败时运行时可能略低，以实测输出为准并在此登记差异。
- 档位表 5 个死名字是唯一剩余的代码口径缺口（登记不生效）；修改 `TOOL_TIERS` 时需同步核对。
  Android 平台表缺口已清零，`lin_netdiag` 已登记。
- `CORE_TOOLS` 的去平台口径是动态的：Windows 上 32 个、Android 上 33 个，
  文档/测试若硬编码 33 会在 Windows 上产生假差异。