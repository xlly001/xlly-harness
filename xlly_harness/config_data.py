# -*- coding: utf-8 -*-
"""[2026-10-27 第二十七刀] 配置层的纯数据表（A2：`config_loader.py` 1895 → ≤1200）。

从 `config_loader.py` 整段下沉，**逐字未改**：
  · `CONFIG_PATH` / `SECRETS_PATH`（路径唯一来源）；
  · `DEFAULTS`（出厂默认值，`load()` 的底、`apply()` 的取值表）；
  · 六档工具解锁清单（`_COMMON` … `_DIALOG_TOOLS`）与 `TOOL_TIERS`；
  · `PRESETS` / `PRESET_ALIAS`（预设档位与旧档名兼容）。

本模块只依赖 `os` 与 `config`（取 `ROOT_DIR`），不 import `config_loader`、
不 import 任何功能模块，因此是叶子。`config_loader` 反向导入这些名字并保留
同名重导出，外部 `from xlly_harness.config_loader import DEFAULTS` 不受影响。
"""
from __future__ import annotations

import os

from . import config as _c


CONFIG_PATH = os.path.join(_c.ROOT_DIR, "config.toml")
SECRETS_PATH = os.path.join(_c.ROOT_DIR, "secrets.toml")


DEFAULTS = {
    "provider": "openai",
    "provider_label": "OpenAI",
    "openai": {
        "api_key": "",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "vision_model": "gpt-4o-mini",
    },
    "ollama": {
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "llama3.2",
        "vision_model": "llava",
    },
    # [2026-10-03 新增] 步数闸门按「设备类型」缩放的系数，外露给用户改。
    # desktop = Windows/Linux/macOS 统一一个数，termux = 手机一个数。
    # [2026-10-05 修] 这里原来是 1.0，而 DEFAULT_STEP_SCALING 是 0.7 ——
    # 同一设置两个兜底值（取哪个取决于走哪条路径）。
    # 统一取 **1.0 = 不缩放**：这是当前的实际行为，改成 0.7 会让手机
    # max_steps 60 -> 42，等于又一次压低能力上限，与「闸门不压能力上限」
    # 的既定方向相反。想要 termux 上缩步数，在 config.toml 显式写
    #   [step_scaling]
    #   termux = 0.7
    "step_scaling": {"desktop": 1.4, "termux": 1.0},
    "agent": {
        "max_steps": 60,
        "step_guard": 0,
        "reasoning_max_chars": 4000,
        "dup_limit": 3,
        "self_doubt_step_limit": 5,
        "self_doubt_think_chars": 800,
        "autopilot_max_steps": 40,
        "autopilot_attempts": 2,
        "digest_budget": 6000,
        "tool_head": 1200,
        "tool_tail": 500,
        "parallel_max_tasks": 10,
        "per_entry_cap": 4000,
        "goal_max_tokens": 500000,
        "goal_max_seconds": 7200,
        "goal_max_consec_fails": 5,
        "goal_max_steps": 200,
        # [2026-11-10 补登记·config 登记对账] 这三个键 `_apply_agent_core` 早就在读
        # （`config.py:1387/1392/1397`），但 DEFAULTS 没登记 → 用户只能手改 config.toml，
        # 值还与代码里的兜底值同源。登记值与代码兜底逐字一致，接线后行为不变：
        #   goal_max_tool_calls      500  goal 会话累计工具调用上限（`goal_mode/guard.py:145`）
        #   max_tool_calls_per_turn  300  单轮工具调用硬上限（`agent/guards.py:103` /
        #                                `agent/turn_budget.py:142`）
        #   dag_max_total_retries     20  DAG 全图节点重试总次数（`core/task_graph.py:954`）
        "goal_max_tool_calls": 500,
        "max_tool_calls_per_turn": 300,
        "dag_max_total_retries": 20,
        # [2026-11-03 健康检查] 把近期新增能力的旋钮**登记进配置**（config_knobs_test
        # 要求：代码 getattr(config, "X") 引用的名字必须真的存在，否则永久改不动）。
        "ctx_cache_max_mb": 64,
        "retrieval_budget_chars": 0,
        "working_budget_ratio": 1.0,
        "watchdog_stall_seconds": 900,
        "subagent_lease_ttl": 120,
        "scheduler_max_workers": 2,
        "max_concurrent_turns": 4,
        "event_proactive_enabled": False,
        # [2026-11-03 主动渠道] 可选 webhook：主动提醒落 outbox/界面之外，再
        # POST 一份 JSON 给外部系统（IM/自建服务）。空 = 关闭（默认）；只支持
        # http(s)，失败只留痕不重试（outbox 已落盘，可事后补偿）。
        "proactive_webhook": "",
        # [2026-10-27 新增·轻量目标模式] 用户口径：「目标模式就是和正常 build 一样，
        # 只不过在每轮任务完成自动触发下一轮任务」。开走后纯 TUI 侧：普通回合跑完，
        # 若上一轮没写 GOAL_DONE 且未到上限，就自动再发一轮（不碰服务端引擎）。
        # 默认关 —— 与升级前逐字节一致。
        "goal_light": False,
        "goal_light_max_rounds": 20,
        "shell_timeout": 25,
        # [2026-10-16 新增·§72] 命令方言自动路由（见 config.py 的同名注释）
        "shell_dialect": True,
        "confirm_shell": False,
        "wakelock": True,
        # [2026-10-05 澄清] 比的是 **len(history) 消息条数**，不是「轮数」。
        # 一轮带工具调用每步约加 2 条消息，所以标称 60 实际约 30 步就触发。
        # [2026-10-16 用户决定·砍掉治理] 超 2 倍条数就做一次免费压缩
        # （压旧工具结果 + 折叠超长），占用 ≥0.75 时连模型摘要一起走。
        "compact_threshold": 30,
        "keep_recent": 12,
        "context_tool_chars": 2000,
        "subagent_max_steps": 200,
        "max_workers": 16,
        "subagent_timeout": 1800,
        # [2026-10-16 补登记·审计发现] 这三个旋钮此前**代码在用、定义点没有**，
        # 于是永远是 getattr 的兜底值、用户改不了（详见 config.py 各处注释）。
        "history_tool_chars": 2000,     # 进 history 的工具结果上限；0 = 不限制
        "rotate_threshold": 0.95,       # 该开新对话的占用阈值
        # [2026-10-16 补登记·效率审计发现] 工具 schema **按需加载**四件套。
        # 由来：`config.py:457-460` 定义了它们、`apply()` 也从 **agent 段**读它们，
        # 但**本表没登记、设置界面也没有** → 用户只能手改 config.toml 才能打开，
        # 界面上无处可开。而 docs/token_economy_research.md 记录实测"开了省 67% schema 字符"，
        # 本轮实测（真配置、真解锁状态）也省 55%。**默认仍为关**（与改动前逐字节一致）。
        # 登记后：① apply() 真能取到；② 设置界面可调（见 cli/setup.py 的 Agent 行为组）。
        "tool_schema_lean": False,
        "tool_schema_lean_extra": "",
        "tool_schema_lean_max": 0,
        "tool_schema_lean_keep_unlocked": False,
        # [2026-10-31] 简易 agent 模式（本地模型专用）。"auto" = 端点在本机
        # （127.0.0.1 / localhost）或厂商是 janas/ollama 之类时自动开；
        # "on"/"off" 强制。开启后：核心工具只剩 7 个 + 系统提示换成短版，
        # 固定开销从约 2.6 万 token 降到几千，见 agent/simple_mode.py。
        # [2026-11-05] 是否生效改由**预设**决定（见文件末尾 SIMPLE_MODE_BY_PRESET）：
        # local 档 = on，其余档 = off —— 任何模型都能选 local 档进简易模式，
        # 本地模型选 high/max 也能拿回全量工具；这里的值只在预设没声明时兜底。
        "simple_mode": "auto",
        # [2026-11-01] 本地推理服务自启动 + 内存体检（agent/local_launcher.py）。
        # 默认只在本机端点（127.0.0.1/localhost）且服务没起时动手；启动前先量
        # 可用物理内存，扣掉系统保留与 KV 缓存后算 --cache，低于下限直接拒绝。
        "local_auto_start": True,
        # [2026-11-03 便携修复] 原来把开发机上的 D:\LocalAI\... 写成了默认值：
        # 便携项目不该假设任何盘符/用户名，换台机器就是"找不到推理程序"。
        # 默认空 = 未配置（local_launcher 会给出可照做的提示），要用就写 config.toml。
        "local_server_exe": "",
        "local_model_file": "",
        # [2026-11-07 新增·提速] 同词表的小模型草案档（如 qwen3-0.6b 给
        # Qwen3-8B 用）：janas 的 --draft 投机解码，dense 模型实测 1.1~1.3x。
        # 默认空 = 不用（opt-in）；切模型时若识别到 qwen3 dense 且磁盘上有
        # qwen3-0.6b，会顺手填上（见 model_switch._apply_local）。
        "local_draft_file": "",
        # [2026-11-07 新增] GGUF 模型走 llama.cpp 引擎（janas 只吃 .jns）。
        # 8B 级 MoE（如 LFM2.5-8B-A1B）只有 GGUF，引擎按模型后缀自动选：
        # .gguf -> llama-server，其余 -> janas-server。下面两个只在需要显式
        # 指定/追加参数时用，默认空 = 自动找 D:/LocalAI/tools/llamacpp。
        "local_llama_exe": "",
        "local_llama_args": "",
        "local_store_dir": "",
        "local_model_name": "qwen3.6-35b-a3b",
        "local_reserve_gib": 3.0,
        "local_cache_min_gib": 4.0,
        "local_cache_max_gib": 19.0,
        "local_ctx_tokens": 0,          # 0 = 跟随 model_params.context_window
        "local_kv_gib_per_1k": 0.052,   # 实测 1.69 GiB / 32k，不是 3.28
        "local_start_timeout_s": 180,
        # 引擎调优（2026-11 本机实测；环境变量/命令行传给引擎，见 agent/local_launcher.py）
        "local_experts": 8,               # JANAS_EXPERTS：8 = 模型原生路由，草稿接受率高
        # [2026-11-07 修·8B 慢的根因] 原来默认 20，但 janas 源码里
        # `JANAS_BLOCK_THREADS>0` 会把 tuner 切成**固定线程**（model_tune.c:
        # `janas_tuner_init(..., (tn&&!atoi(tn)) || bt)`）——引擎就不再自己量线程。
        # 这台 Ryzen（4 性能核 + 16 能效核）固定 20 线程时 8B 单 token 只有
        # 0.8 tok/s（4 线程是 9.2），实测差 11 倍。默认 0 = 不传该环境变量，
        # 让引擎按本机自动调（省下的预填充收益远小于解码损失）；想固定线程
        # 再显式写正数。
        "local_block_threads": 0,         # JANAS_BLOCK_THREADS：>0 = 固定提示词线程并关闭自动调优
        "local_head_bits": 0,             # JANAS_HEAD_BITS：0 = 文件自带（质量好）；4 = 快 5% 但有损失
        "local_kv_bits": 16,              # JANAS_KV：KV 精度，8 省一半内存
        "local_quality": "high",          # --quality：high = 不降精度，草稿接受率也更高
        # [2026-11-07 修·8B 慢的第二个根因] 原来默认 True，会传 `--reply-on gpu`。
        # 这台核显（Radeon 880M）在 8B dense 上算单 token 反而慢 2.7 倍（实测
        # 1.94 vs 5.15 tok/s）；不传时引擎自己按机型调，单 token 留在 CPU。
        # 想要旧行为（例如 MoE 上核显确实更快）就显式写 true。
        "local_reply_on_gpu": False,      # --reply-on gpu：True 才传（iGPU 对 dense 单 token 可能更慢）
        "local_keep": True,               # --keep 1：多轮不重算提示词
        # 本地模型"想"多久就停：27 tok/s 下 2048 就是一步 70 秒，512 约 20 秒。
        "local_reasoning_budget": 512,
        # [2026-10-17 登记·v2 M4 分布式编排] 五个新旋钮：`config.py:449` 附近定义、
        # apply() 从 **agent 段**读（与 ARCH_* 同口径），界面在「Agent 行为」组。
        # 默认全关/空 —— 与升级前逐字节一致；远端用量只记 usage.remote（§5.4.3）。
        "arch_union_distribute": 0,      # union ASSIGN：1=可按编队清单派 lane
        "arch_union_strict": 0,          # 1=远端不可达时整单失败（默认回退本机并标注）
        "arch_fleet_peers": "",          # fleet 编队清单（空=fleet 架构不可用）
        "arch_fleet_timeout": 120,       # fleet 每台设备等回信秒数
        "arch_fleet_min_responses": 2,   # 有效回应不足 -> 如实降级为本机单跑
        # [2026-10-17 登记·v2 M5] 目标模式远程步骤（§5.5.3；与 GOAL_MAX_* 同段）。
        # 0=关：目标模式与 M4 逐字节一致。
        "goal_remote_steps": 0,
        # [2026-11-09 登记·实跑审计 H10] 自续空转止损阈值：连续 N 轮零工具调用即停。
        # 与 goal_selfdrive / goal_selfdrive_max_rounds 不同，这个键**登记进 DEFAULTS**：
        # 它是止损/省钱旋钮，不该只让能手改 config.toml 的人够得到（见
        # scripts/config_registration_audit.py 的判据）。默认 2，选值理由见
        # config.py 的 GOAL_SELFDRIVE_IDLE_ROUNDS 注释。
        "goal_selfdrive_idle_rounds": 2,
    },
    "model_params": {
        "temperature": 0.3,
        "max_tokens": 4096,        "context_window": 1048576,
        "tool_timeout": 30,
        "llm_timeout": 180,
        "retry_times": 3,
        # [2026-10-16 登记] 单次退避上限（秒）：夹住 2**attempt 与 Retry-After。
        # 必须在 DEFAULTS 里也有 —— apply() 只从这张表取值，
        # tests/config_knobs_test.py 会对着全包 getattr 引用逐条核对。
        "retry_after_cap": 30,
        "plan_threshold": 3,
        "effort": "",
        # [2026-10-04 补登记]
        # [2026-10-30 省 token] 1,000,000 -> 200,000。这是「对话历史 + 工具输出」
        # 的**字符预算**，不是模型窗口（窗口是上面的 context_window）。设成 100 万
        # 等于把自动清理关掉：ratio 恒在 10% 以下，auto_govern 永不触发，历史一路
        # 涨到几十万字符再被整段重发（实测 prompt token 占 97.5%）。
        # [2026-10-31 修·41k 就满] 上面那条"写死 20 万"在**大窗口模型**上反而成了
        # 天花板：窗口 1,000,000 token，而固定开销（system prompt + 工具 schema）
        # 实测已占 160,574 字符，20 万预算只剩 3.9 万给对话 —— 历史刚到 41k 就报
        # 「上下文已用 100%」，最高预设也不例外。
        # 现在 200,000 的语义变为「**内置默认值**（不是硬上限）」：
        #   · 值 == 本默认（用户没改） → agent/context.py 的 budget_chars() 按模型
        #     窗口推导：max(1, context_window - max_tokens) × 0.5；
        #   · 值 != 本默认（用户显式改过） → 用户的数字优先，省 token 的老行为不变。
        # 保留 20 万作为"窗口未知时的回退值"，也保证既有测试注入的值仍走显式分支。
        # 仍想彻底关掉清理：config.toml 写 [model_params] max_context_chars = 1000000。
        # [2026-11-05 用户「调」] 默认值 200000 -> 1048576，与 1M 窗口的
        # 字符推导值（window × CHARS_PER_TOKEN × WINDOW_BUDGET_RATIO）对齐。
        # 语义不变：这个值仍是「用户没改过」的哨兵 —— 等于它就走窗口推导，
        # 不等它才算用户显式指定。窗口读不到时的保守回退改用
        # config.MAX_CONTEXT_CHARS_FALLBACK（仍为 200000），不再拿默认值兜底。
        "max_context_chars": 1048576,
        "top_p": 1.0,
        # [2026-10-16 补登记·审计发现] 视觉专用温度。**必须在这里也登记**：
        #   ① config.apply() 只从本表取值 → 不登记就永远拿不到；
        #   ② tests/preset_audit_test.py 的 J 组守着"设置界面暴露的键必须在 DEFAULTS 里"
        #      （我第一版只改了 config.py，就是这套件把它照出来的）。
        # 用空串而不是 None：TOML 没有 null，空串能安全过 _toml_dumps；
        # apply() 把空串/None 一律映射成"跟 MODEL_TEMPERATURE 走"。
        "vision_temperature": "",
    },
    "permission": {
        # [2026-10-15 修·实跑发现] 这里才是**真正生效**的出厂默认（load() 会把本表
        # 当底、config.toml 只覆盖差异）。而同一个默认值在全仓有**三处**副本：
        # config.py 的 PERMISSION_LEVEL、safety/permission.py 的 DEFAULT_LEVEL、
        # 以及本表 —— 只改前两处时实跑读数仍是 full（本轮踩到）。三处已同步为 auto。
        # 本盘要保持旧的"全部放行"口径，请在 config.toml 显式写 [permission] level。
        "level": "auto",
        "confirm_timeout": 120,
        # [2026-10-04 补登记] 自动审批子表，原来只在 config.toml 里
        "auto": {
            "enabled": True,
            "audit": True,
            # [2026-10-15] critical → caution：原值等于"风险最高的也自动批"，
            # 与 full 档无差别。现在危险/极危必须问（要与本表同步，别只改 config.py）。
            "max_risk": "caution",
            "allow_tools": [],
            "deny_tools": [],
            # [2026-10-05 补登记] 这三个键**设置界面早就在暴露**、config.py 的
            # PERMISSION_AUTO 也有默认值，唯独 DEFAULTS 里漏登记 —— 属于
            # 三方不一致。补上后 schema 才完整（值取自 config.py）。
            "default": "allow",      # 没命中规则的兜底：allow / ask
            "dev": False,            # 开发方向（改自身代码/安全策略）是否也自动批
            "protect": False,        # 是否保护敏感路径（secrets / /system / 提权）
        },
    },
    # [2026-09-30] 重启自动接任务：上一轮被硬杀（看门狗重启/误 pkill 自己/
    # 系统回收）时，服务重启后自动把中断的任务续上。
    "resume": {
        "auto": True,          # 启动时自动续接残留任务
        "max_attempts": 3,     # 同一任务最多自动续接几次（防「一启动就崩」死循环）
        "stale_seconds": 90,   # 心跳停多久算卡死（pid 已死则不看这个）
        "interactive": False,  # 续接轮是否等用户回答（默认否，避免卡死）
        "notify": True,        # 续接/放弃时推通知
        "reconnect_timeout": 180,  # 有未完成工作时，等新服务重连的上限秒数
        "reconnect_interval": 2,   # 上面的轮询间隔秒数
    },
    # [2026-10-04 补登记] full_tool_output / wrap_width 一直写在 config.toml
    # 里却没进 DEFAULTS：config.toml 一丢就没兜底，设置面板也列不出来。
    "ui": {
        "pager": True,
        "pager_lines": 25,
        "color": True,
        "full_tool_output": True,
        "wrap_width": 0,
        # [2026-10-22] TUI 设置中心会写这些键（_bool/_toggle_local），
        # 登记进 DEFAULTS 才有兜底，也避免「界面暴露了未登记键」的审计漂移。
        "auto_resume_session": True,   # 启动自动跳到最近有内容的会话
        "resume_history": True,        # 自动接续时回放该会话历史
        "show_ts": False,
        "show_thinking": False,
        "show_tool_detail": False,
        "sidebar": False,
        # [2026-10-22 用户要求「侧边栏默认大屏打开」]
        "sidebar_auto_wide": True,      # 大屏（≥ min_cols）自动展开侧栏
        "sidebar_auto_min_cols": 120,   # 自动展开的列宽阈值
        "mouse": True,
        "bell": False,
        "notify": False,
        "scroll_speed": 3,
        "scroll_accel": True,
        "leader_timeout": 2.0,
        "cursor_style": "block",
        "cursor_blink": True,
        "theme": "dark",
        "statusline": "",
        "vim_mode": False,
        # [2026-10-28] 设置中心左右分栏（根视图：左栏分类常驻、右栏显示该分类条目）。
        # opt-in：默认关 = 行为与两级导航逐字节不变；开启后仅宽屏（≥100 列）生效，
        # 组子页/子组页/设置页仍保持原列表（分栏只作用于根视图，避免与组页键盘冲突）。
        "settings_split": False,
        # [2026-10-29 G9；2026-11-09 R136.66 扩到 10 语种] 界面语言
        # （TUI/CLI 文本，见 xlly_harness/i18n.py）。可选值：zh/en/ja/ko/es/
        # fr/de/ru/pt/zh-TW；默认 zh = 与改造前逐字节一致；切换走
        # `/language`、XLLY_LANG 或本项。
        "language": "zh",
        # [2026-11-15 修·工具输出过长] 折叠态显示行数（超过则只留前 N 行 +
        # 「共 M 行 · Ctrl+O 展开」）。普通工具 3 行、shell/命令类 10 行
        # 沿用改造前口径；设置面板可改，渲染层只读配置不再写死。
        "tool_preview_lines": 3,
        "tool_preview_lines_cmd": 10,
    },
    "budget": {"daily_usd": 1.0, "warn_at": 0.8},
    # [2026-10-05] 下面标注「未接线」的键：全仓零消费者（实测 grep），
    # 已从设置界面摘掉，保留在 DEFAULTS 里只为兼容老 config.toml。
    # 接上实现后再放回界面。
    "notify": {"on_done": True},                    # on_done 未接线
    "events": {"enabled": False, "poll_interval": 30, "keep_days": 14},
    "vault": {"enabled": False, "auto_prompt": True},   # auto_prompt 未接线
    "perception": {
        "enabled": False,
        "notify_watch": True,
        "auto_copy_code": True,                     # 未接线
        "auto_vibrate": True,                       # 未接线
    },
    # [2026-10-26 修·误伤] HTTP 滑动窗口限流的开关。服务默认只 bind 回环，
    # 本机 TUI / 手机 App 连自家服务时不应被限流；rate_limit_localhost=true
    # 时连本机也限流（安全测试/特殊加固用），默认关。三个键都已在设置界面
    # （server 组）暴露，且都被 server/app.py 实际读取，preset_audit 不报漂移。
    "server": {
        "rate_limit_localhost": False,   # 关=受信来源（本机/局域网/allow_cidrs）不限流
        "rate_per_min": 300,             # 每 IP 每分钟请求上限
        "rate_limit_allow_cidrs": "",    # 额外信任网段，逗号分隔 CIDR，如 192.168.1.0/24
    },
    "mcp": {"enabled": False, "servers": []},
    # [2026-10-04 补登记] 以下五段一直存在于 config.toml，DEFAULTS 没登记。
    # 补上只是加兜底：config.toml 已有值时仍以文件为准，现有行为不变。
    "hotload": {
        "enabled": True,
        "cooldown": 1.0,
        "auto_unlock": False,
        "watch_config": True,
        "max_per_tick": 40,
    },
    "models": {"custom": {}},
    # [2026-10-11 新增] agent's lang：跨设备 agent 互联（设置里的「agents 组」）。
    # 登记在 DEFAULTS 里，界面（/settings 的 agent's lang 一节）暴露这些键才
    # 不会触发 preset_audit 的"界面暴露了 DEFAULTS 里不存在的键"断言。
    "agents": {
        "enabled": True,
        "self_name": "",
        "token": "",
        "peers": "",
        "timeout": 60,
        "task_max_seconds": 120,
        "allow_tasks": True,
        "port": 8765,
        "role": "master",
        "accept_master": True,
        "auto_learn": True,
        "pull": False,
        # [2026-10-17 新增·v2 M1 可靠投递] 与 config.py 同名常量一一对应：
        # 关掉（0/false）= 与 v1 逐字节一致；max_skew 属安全修复，默认开。
        "max_skew": 600,
        "rate_limit_per_min": 0,
        "audit": False,
        "lease_seconds": 600,
        "max_attempts": 3,
        "done_keep": 200,
        "cancel_poll_interval": 15,
        # [2026-10-17 新增·v2 M2 能力清单与路由] 与 config.py 同名常量一一对应：
        # 空/默认 = 与 M1 行为一致（路由只是个建议，不改默认执行路径）。
        "caps_tags": "",
        "fleet_timeout": 3,
        # [2026-10-17 新增·v2 M5 协作状态与续用] 与 config.py 同名常量一一对应：
        # accept_handoff 默认开（只影响 v2+ 新 kind=handoff，见设计稿 §5.5.1 理由）；
        # sync_lessons 默认关（改经验库是大事）。
        "accept_handoff": True,
        "handoff_keep": 5,
        "sync_lessons": False,
        # [2026-10-17 新增·v2 M6 发现与延迟] 与 config.py 同名常量一一对应：
        # discovery 默认 off（关=不起监听、不发信标、与 M5 行为一致）；
        # max_wait 只影响带 wait 的 fetch 长轮询（0=旧行为）。
        "discovery": "off",
        "discovery_port": 8766,
        "discovery_interval": 15,
        "discovery_ttl": 60,
        "max_wait": 25,
    },
    "model_meta": {
        "provider": "",
        "id": "",
        "name": "",
        "ctx": 0,
        "out": 0,
        "vision": False,
        "source": "builtin",
    },
    "providers": {},
    # ── [0.28 新增] 本次迭代的功能开关（默认值全部保守：不改变既有行为）──
    "context": {
        "auto_summarize": False,    # 默认关；开启后超阈值调模型摘要而非丢弃历史
        "summary_ratio": 0.85,      # 上下文占用超过该比例才考虑摘要
        "summary_cooldown": 60.0,   # 两次自动摘要的最小间隔（秒）
        "pin_max": 20,              # 最多钉住多少条任务关键结论
        # [2026-10-30 省 token] 压缩请求回放会话自己的前缀（命中上下文缓存，
        # 只付指令 + 摘要输出）。不支持缓存的 provider 可置 false 退回旧行为。
        "summary_replay_prefix": True,
        # [2026-11-10 接线] 工具输出裁剪阈值（字节）：超过才裁剪，
        # 由 `config.CONTEXT_TRIM_BYTES` 读取；与 output_trim 的 8192 默认一致。
        "trim_bytes": 8192,
    },
    "task": {
        "enabled": True,            # 任务断点持久化（save-task/load-task/list-task）
        "autosave_steps": 5,        # 每 N 步自动落一次断点（0=只在手动/中断时落）
        "keep": 50,                 # 断点文件保留个数
    },
    "ckg": {
        "enabled": False,           # 项目代码本地向量检索：默认关闭
        "auto_inject": False,       # 是否自动注入检索片段到上下文
        "top_k": 5,
        "max_chars": 800,
        "dir": ".",
    },
    "batch": {"enabled": True, "max_steps": 50},
    "plugin": {"state_enabled": True},
    "log": {
        "level": "INFO",
        "persist_thoughts": False,  # 思考正文默认不落盘
        "persist_tools": True,
        "turn_file": True,
        "keep_days": 14,
    },
    "files": {
        "diff_preview": True,       # 有确认通道时写前给 unified diff
        "freshness_guard": True,    # 覆盖前校验「读后未被外部改动」
        "backup": True,
    },
    # [2026-10-10 新增] 情节记忆注入：此前只写不读（实测 93 条 accesses 全 0）
    "memory": {
        # [2026-10-31 用户「记忆库⊃工作区库⊃会话库；不要每轮都发给模型，
        #  只在需要时调数据库工具定向查」] 自动注入默认关：模型按需用
        # db_query / recall / memory_layers / episode_recall 查。
        "auto_inject": False,           # True 才恢复下面的"每轮自动注入"
        "episodic_inject": True,        # 自动注入打开时：按输入召回相关往事
        "episodic_inject_top": 2,       # 注入几条（1-5，宁少勿多）
        # [2026-10-25 长记忆] 按本轮相关度注入，不再每次全量发送
        "longterm_enabled": True,       # 自动注入打开时：用长记忆检索（关掉回退分层摘要）
        "longterm_top": 5,              # 每轮最多注入几条
        "longterm_budget": 600,         # 注入文本硬字符上限
        "longterm_half_life_days": 30,  # 时间衰减半衰期（天）
    },
    # [2026-10-10 新增] 学习闭环。此前两项默认关，因为判据靠"结果前缀是否
    # 以错误开头"猜，而 160+ 个成功结果也以 `[!!]` 开头 -> 会写编造教训。
    # 现在成败真值随 trace 落盘（loop._emit 写 ok 字段），判据从猜改成读，
    # 才敢默认打开。
    "learning": {
        "sink": True,       # 失败自动沉淀成经验
        "feedback": True,   # 按成败调经验权重 / 技能转正
    },
    "safety": {"force_ask": True, "double_confirm": True},
    "embed": {"local_only": False},
    # [2026-11-10 接线] parallelism 由 config.TOOL_PARALLELISM 读取（默认 8）。
    "tools": {"tier": "high", "lock_after_turn": True, "parallelism": 8},
}

# ── 工具解锁档位（六档，逐级累进）─────────────
# [2026-10-01] 按「低→最高」六档分级解锁，避免 287 个工具（7 万字符 schema）
# 每轮都白白重发。高以下只放日常高频；极高/超高按需加专业能力。
# 用完由 registry.lock_transient() 自动锁回。
_COMMON = [         # 日常高频：手机/记忆/日程/任务/模型/配置/工作区
        # [2026-10-04] 设置域补齐的 5 个工具：以前它们不在任何档位列表里，
        # agent 根本调不到，写了等于没做。放 _COMMON 让 mid 档以上都可见。
        "list_config_items", "reset_config", "clear_session_overlay",
        "export_config", "import_config",
        "battery_status", "wifi_info", "storage_info", "device_info",
        "top_processes", "get_location", "torch", "set_volume",
        "set_brightness", "take_photo", "sms_list", "open_app",
        "list_apps", "current_app", "notification_list", "list_contacts",
        "call_log", "phone_status", "list_sensors", "read_sensor",
        "camera_info", "audio_info", "tts_engines", "media_control",
        "set_wallpaper", "toast", "share_file", "cell_info", "key_event",
        "input_text", "screenshot", "ui_dump", "termux_notify",
        "termux_tts", "termux_clipboard_get", "termux_clipboard_set",
        "termux_vibrate",
        "episode_remember", "episode_recall", "episode_recent",
        "recall_semantic", "context_list", "context_trim", "context_drop",
        "context_keep",
        "schedule_add", "schedule_list", "schedule_remove",
        "schedule_toggle",
        "task_add", "task_list", "task_update", "task_done",
        "task_submit", "task_status", "task_queue_list",
        "list_models", "switch_model", "list_model_providers",
        "token_viz", "token_quota", "balance_check",
        "get_config", "set_config", "apply_preset", "list_presets",
        "get_permission", "set_permission",
        "list_workspaces", "list_sessions", "switch_session",
        "create_session", "workspace_memory",
        "web_search", "web_read", "download_file",
        "see_image", "image_ocr", "pdf_read",
        "tool_context_stats", "tool_context_trim",
        # [2026-10-03 新增] 数据处理与编码（tools/datax.py，跨平台通用）
        "b64_codec", "hash_text", "uuid_gen", "json_tool",
        "csv_tool", "url_tool", "regex_tool", "text_diff",
        "jwt_decode", "random_gen", "text_stats", "time_conv",
        # [2026-10-03 新增] 安全自查里日常也常用的两个
        "sec_pw_strength", "sec_filehash",
        # [2026-10-03 新增] 脱敏：分享日志前打码，日常就该有
        "sec_mask",
        # [2026-10-03 新增] 开发辅助（tools/devkit.py）
        "http_request", "dir_tree", "du_scan",]

# 中档（mid）用的跨平台核心 32 个。
# [2026-10-03 修] 原来 mid 直接切 _COMMON[:40]，但 _COMMON 是按平台顺序排的，
# 前 37 个全是手机工具 —— Windows/Linux 上过滤完只剩 3 个，等于把「响应优先」
# 档位废掉了。改成显式列跨平台高频，再各自拼本平台的高频工具。
_MID_COMMON = [
    # 记忆
    "episode_remember", "episode_recall", "episode_recent", "recall_semantic",
    # 上下文
    "context_list", "context_trim", "context_drop", "context_keep",
    # 日程
    "schedule_add", "schedule_list", "schedule_remove", "schedule_toggle",
    # 任务
    "task_add", "task_list", "task_update", "task_done",
    # 模型与用量
    "list_models", "switch_model", "token_quota",
    # 配置与权限
    "get_config", "set_config", "get_permission", "set_permission",
    # [2026-10-04] 设置域补齐的 5 个工具，mid 档也要能调到
    "list_config_items", "reset_config", "clear_session_overlay",
    "export_config", "import_config",
    # 工作区与会话
    "list_workspaces", "list_sessions", "switch_session", "workspace_memory",
    # 联网与读图
    "web_search", "web_read", "download_file", "see_image", "image_ocr",
    # [2026-10-03] 数据处理里最高频的四个，中档也给
    "b64_codec", "hash_text", "json_tool", "uuid_gen",
]

# 手机端的中档高频（Windows 上会被 platform_tools 剔除）
_ANDROID_MID = [
    "battery_status", "wifi_info", "storage_info", "device_info",
    "top_processes", "torch", "set_volume", "take_photo",
    "open_app", "notification_list", "screenshot", "get_location",
]

# 极高档追加：事件 / 工作流 / 知识库 / 设备互联 / 自我维护
_EXT_HIGH = [
    # [0.28 fix] 去掉死名单项 "context_zones"：全仓没有这个工具名，
    # 真正注册的是紧随其后的 zone_save/zone_load/zone_list/zone_delete。
    "episode_prune", "zone_save", "zone_load",
    "zone_list", "zone_delete", "rag_index_file", "rag_index_dir",
    "rag_search", "rag_list", "rag_remove",
    "list_queue", "queue_task", "clear_queue",
    "devices_list", "adb_shell", "adb_pull", "adb_push",
    "adb_connect_wifi", "adb_devices_detail", "serial_list",
    "pc_check", "pc_exec", "pc_upload", "pc_download", "pc_scan",
    "self_check", "self_diagnose", "diagnose_system", "which_tools",
    "upgrade_scan", "self_progress", "self_backup",
    "hot_reload", "hot_reload_status", "plugin_list",
    "list_lessons", "add_lesson", "reflect_now",
    # [2026-10-03 新增] 安全审计（tools/secops.py）
    "sec_secrets", "sec_entropy", "sec_url_audit",
    # [2026-10-03 新增] 信息安全的另一半（tools/infosec.py）
    "sec_hmac", "sec_kdf", "sec_timeline",
    "code_stats", "todo_scan", "encoding_tool", "archive_tool",
    # [2026-10-03 新增 · P0-2] 受限执行（tools/sandbox.py）
    "sandbox_run",
    # [2026-10-03 新增 · P1] 浏览器操控（tools/browser_cdp.py，自研 CDP）
    "browser_start", "browser_goto", "browser_extract",
    "browser_screenshot", "browser_tabs", "browser_wait",
    # [2026-10-03 新增] 控件级操作（tools/uia.py）只读/等待部分
    "uia_find", "uia_dump", "uia_wait",
    "win_uia_find", "win_uia_dump", "win_uia_wait",
    # [0.28 fix] 后台任务的观测工具此前不在任何 tier，实测也不在
    # data/unlocked_tools.json —— 也就是说 run_shell_bg 起了任务之后，
    # 模型**看不到** job_status/job_tail/job_kill，只能干等或重跑。
    # registry.execute 不校验解锁（凭名字仍可调），但不下发 schema 就等于没有。
    # [0.28] job_list 一并登记：否则模型看得到 status/tail/kill，
    # 却看不到「列出全部任务」这个入口（子代理当时按指示留空）。
    # [0.28] job_list 一并登记：否则模型看得到 status/tail/kill，
    # 却看不到「列出全部任务」这个入口（子代理当时按指示留空）。
    # [0.28] job_list 一并登记：否则模型看得到 status/tail/kill，
    # 却看不到「列出全部任务」这个入口（子代理当时按指示留空）。
    "job_status", "job_tail", "job_kill", "job_list", "job_list", "job_list",
    # [0.28 新增] 断点 / CKG / 插件启停（默认按需解锁，不进 CORE_TOOLS）
    "task_save", "task_load", "task_list",
    "ckg_build", "ckg_query", "ckg_clear",
    "plugin_enable", "plugin_disable", "plugin_prune",
    # [0.28] 只读的写前 diff 预览：让模型在覆盖文件前能先看清差异
    "preview_diff",
    # [0.28] 批量脚本工具同样要能被模型发现（它们此前不在任何 tier）。
    # plugin_prune 危险，但它自己会过 double_confirm 二次确认闸门。
    "batch_run", "batch_list",
]

# 超高档再追加：多媒体 / 联网设备 / 生成 Office / 高级 web
_EXT_ULTRA = [
    "audio_transcribe", "start_recording", "stop_recording",
    "vision_info", "vision_describe", "vision_ocr",
    "take_photo_and_see", "pdf_info", "pdf_extract", "pdf_summary",
    "pdf_ask", "open_file", "open_app", "media_scan", "pick_file",
    "pick_media", "list_images", "download_url", "open_url",
    "create_docx", "create_xlsx", "create_pptx", "create_csv",
    "create_markdown", "read_docx", "read_xlsx", "office_deps",
    "list_unlocked", "unlock_all_tools", "lock_all_tools",
    "tool_context_top", "tool_context_categories",
    "spawn_subagent" if False else "parallel_subagents",
    "pipeline_subagents", "run_team", "list_teams",
    # [2026-10-03 新增] 联网探测类。放最高档：会主动连外部主机，
    # 属于「要用户明确知道」的能力，不默认暴露。
    "sec_cert", "sec_headers", "sec_portscan", "sec_hostscan",
    "sec_webshell_scan", "sec_obfuscation",
    "sec_conn_audit", "sec_perm_audit",
    "cron_parse",
    # [2026-10-03 新增 · P0] 视觉驱动的自主操作闭环
    # （tools/vision_agent.py：定位 -> 点击 -> 验证 -> 等待）。
    # 放最高档：会真的动鼠标，必须让用户明确知道才解锁。
    "vision_locate", "vision_click", "vision_verify", "vision_wait_for",
    # [2026-10-03 新增 · P1] 浏览器交互类：非无头模式下动的是用户自己的
    # 浏览器（可能带登录态/支付信息），放最高档更稳妥
    "browser_click", "browser_fill",
    # [2026-10-03 新增] 控件级操作：会真动界面，放最高档
    "uia_click", "uia_input", "win_uia_click", "win_uia_input",
]

# ── Windows 侧工具（2026-10-03 新增）─────────────────────────
# 这 57 个是 tools/win_*.py 注册的，只在 Windows 上有意义。
# [为什么单列] 它们此前压根不在任何档位里 —— 切预设解锁不到，
# 唯一拿到的方式是 find_tools 临时解一次锁，等于白开发。
# 现在按「日常高频 / 系统管理 / 专业工具」三层，接进 high / xhigh / ultra。
# 手机上这些名字会被 platform_tools.filter_names() 剔除，不占 schema。
_WIN_COMMON = [                     # 日常高频：朗读/剪贴板/通知/音量/截图/文件
    "win_tts", "win_clip", "win_toast", "win_vol", "win_shot",
    "win_open", "win_which", "win_hash", "win_find", "win_proc",
    "win_disk", "win_net", "win_hardware", "win_app", "win_caps",
    # [2026-10-03 新增] 日常也常用得上的诊断三件
    "win_ping", "win_dnsq", "win_perf",
]

# Windows 端的中档高频（手机上会被 platform_tools 剔除）
_WIN_MID = _WIN_COMMON[:8]

_WIN_ADMIN = [                      # 系统管理：服务/任务/注册表/事件/安全/电源
    "win_service", "win_task", "win_env", "win_startup", "win_reg",
    "win_serv", "win_regcheck", "win_evt", "win_health", "win_sec",
    "win_defender", "win_fw", "win_wifi", "win_netadv", "win_power",
    "win_boot", "win_clean", "win_media", "win_display", "win_remote",
    # [2026-10-03 新增] 网络诊断 + 系统深挖
    "win_tracert", "win_port", "win_route", "win_arp", "win_httpcheck",
    "win_hotfix", "win_smart", "win_bitlocker", "win_driver",
    "win_licence", "win_restore",
]

_WIN_PRO = [                        # 专业工具：开发/归档/ACL/同步/原生调用
    "win_dev", "win_soft", "win_proxy", "win_wsl", "win_path",
    "win_zip", "win_acl", "win_share_file", "win_share", "win_copy",
    "win_diff", "win_lock", "win_big", "win_dup", "win_native",
    "win_can", "win_usb", "win_print", "win_ocr", "win_window",
    "win_link", "win_pkg",
    # [2026-10-03 新增] GUI 自动化：会真的动鼠标键盘、打断用户操作，
    # 所以放在最高一档按需解锁，不默认暴露。
    "win_pos", "win_move", "win_click", "win_drag",
    "win_scroll", "win_key", "win_type",
]

# ── Linux 桌面工具（2026-10-03 新增 · P2）────────────────────
# 对标 Windows 的 _WIN_* 三组。手机和 Windows 上会被 platform_tools 剔除。
_LINUX_TOOLS = [
    "lin_detect", "lin_mouse", "lin_keyboard", "lin_screen", "lin_window",
    "lin_notify", "lin_app", "lin_clip", "lin_volume", "lin_dbus", "lin_lock",
]

# ── 跨系统弹窗（2026-10-03 新增）────────────────────────────
# TUI 里 ask_user 的选项框会抢输入框焦点，改用系统原生弹窗。
# 它是「问用户」的正路，属于常用能力，所以 mid 及以上都给。
# 平台别名会被 platform_tools 按系统剔到只剩本机那一个。
# [!!] 之前漏了这个列表 —— 弹窗工具压根不在任何档位里，agent 只能
#      用 shell 包一层去调，于是弹窗在后台等、回合却提前结束了。
_DIALOG_TOOLS = [
    "ask_dialog",
    "win_ask_dialog", "linux_ask_dialog", "macos_ask_dialog",
    "android_ask_dialog",
]

TOOL_TIERS = {
    "low": [],                                  # 只核心
    "mid": (_MID_COMMON + _ANDROID_MID + _WIN_MID + _DIALOG_TOOLS),
    "high": _COMMON + _WIN_COMMON + _DIALOG_TOOLS,
    "xhigh": (_COMMON + _EXT_HIGH + _WIN_COMMON + _WIN_ADMIN
              + _LINUX_TOOLS + _DIALOG_TOOLS),
    "ultra": (_COMMON + _EXT_HIGH + _EXT_ULTRA
              + _WIN_COMMON + _WIN_ADMIN + _WIN_PRO + _LINUX_TOOLS
              + _DIALOG_TOOLS),
    "max": None,                                # 全开
}


# ── 预设 ─────────────────────────────────────
PRESETS = {
    "low": {
        "label": "低档（最省）",
        "desc": "只核心工具，上下文与输出都压到最小，最省钱",
        "tools": {"tier": "low", "lock_after_turn": True},
        "agent": {"max_steps": 20, "step_guard": 0, "compact_threshold": 15, "reasoning_max_chars": 4000, "dup_limit": 4, "self_doubt_step_limit": 3, "self_doubt_think_chars": 600, "autopilot_max_steps": 20, "autopilot_attempts": 1, "digest_budget": 3000, "tool_head": 600, "tool_tail": 250, "parallel_max_tasks": 3, "per_entry_cap": 2000, "goal_max_tokens": 100000, "goal_max_seconds": 1800, "goal_max_consec_fails": 3, "goal_max_steps": 50,
                  "keep_recent": 6, "shell_timeout": 25, "subagent_max_steps": 20,
                  "context_tool_chars": 1500, "context_dedup": True},
        "model_params": {"temperature": 0.4, "max_tokens": 1024, "tool_timeout": 30,
                         "llm_timeout": 120, "retry_times": 2,
                         "plan_threshold": 5, "effort": "low"},
    },
    "mid": {
        "label": "中档（响应优先）",
        "desc": "常用工具约 40 个（跨平台核心 + 本平台高频），适合日常轻活",
        "tools": {"tier": "mid", "lock_after_turn": True},
        "agent": {"max_steps": 30, "step_guard": 0, "compact_threshold": 20, "reasoning_max_chars": 6000, "dup_limit": 6, "self_doubt_step_limit": 5, "self_doubt_think_chars": 800, "autopilot_max_steps": 30, "autopilot_attempts": 2, "digest_budget": 4500, "tool_head": 900, "tool_tail": 400, "parallel_max_tasks": 5, "per_entry_cap": 3000, "goal_max_tokens": 200000, "goal_max_seconds": 3600, "goal_max_consec_fails": 4, "goal_max_steps": 100,
                  "keep_recent": 8, "shell_timeout": 30, "subagent_max_steps": 30, "context_tool_chars": 2000, "context_dedup": False},
        "model_params": {"temperature": 0.3, "max_tokens": 2048, "tool_timeout": 45,
                         "llm_timeout": 180, "retry_times": 2,
                         "plan_threshold": 5, "effort": "low"},
    },
    "high": {
        "label": "高档（默认）",
        "desc": "常用工具 81 个，各项折中，适合日常",
        "tools": {"tier": "high", "lock_after_turn": True},
        "agent": {"max_steps": 60, "step_guard": 0, "compact_threshold": 30, "reasoning_max_chars": 12000, "dup_limit": 6, "self_doubt_step_limit": 5, "self_doubt_think_chars": 800, "autopilot_max_steps": 40, "autopilot_attempts": 2, "digest_budget": 6000, "tool_head": 1200, "tool_tail": 500, "parallel_max_tasks": 10, "per_entry_cap": 4000, "goal_max_tokens": 500000, "goal_max_seconds": 7200, "goal_max_consec_fails": 5, "goal_max_steps": 200,
                  "keep_recent": 12, "shell_timeout": 45, "subagent_max_steps": 60, "context_tool_chars": 3000, "context_dedup": False},
        "model_params": {"temperature": 0.3, "max_tokens": 4096, "tool_timeout": 60,
                         "llm_timeout": 300, "retry_times": 3,
                         "plan_threshold": 3, "effort": "high"},
    },
    "xhigh": {
        "label": "极高档",
        "desc": "再加事件/工作流/知识库/设备互联/自维护，适合多步工程活",
        "tools": {"tier": "xhigh", "lock_after_turn": True},
        "agent": {"max_steps": 100, "step_guard": 0, "compact_threshold": 60, "reasoning_max_chars": 20000, "dup_limit": 6, "self_doubt_step_limit": 8, "self_doubt_think_chars": 1200, "autopilot_max_steps": 60, "autopilot_attempts": 3, "digest_budget": 9000, "tool_head": 1800, "tool_tail": 800, "parallel_max_tasks": 10, "per_entry_cap": 6000, "goal_max_tokens": 1000000, "goal_max_seconds": 14400, "goal_max_consec_fails": 8, "goal_max_steps": 400,
                  "keep_recent": 24, "shell_timeout": 60,
                  "context_tool_chars": 4000, "context_dedup": False,
                  "subagent_max_steps": 100, "max_workers": 16},
        "model_params": {"temperature": 0.3, "max_tokens": 8192, "tool_timeout": 120,
                         "llm_timeout": 480, "retry_times": 5,
                         "plan_threshold": 3, "effort": "high"},
    },
    "ultra": {
        "label": "超高档",
        "desc": "几乎全量工具（含多媒体/Office/PC 协作），长任务吃力",
        "tools": {"tier": "ultra", "lock_after_turn": True},
        "agent": {"max_steps": 150, "step_guard": 0, "compact_threshold": 120, "reasoning_max_chars": 30000, "dup_limit": 6, "self_doubt_step_limit": 10, "self_doubt_think_chars": 1600, "autopilot_max_steps": 80, "autopilot_attempts": 3, "digest_budget": 12000, "tool_head": 2400, "tool_tail": 1000, "parallel_max_tasks": 10, "per_entry_cap": 8000, "goal_max_tokens": 2000000, "goal_max_seconds": 28800, "goal_max_consec_fails": 10, "goal_max_steps": 700,
                  "keep_recent": 40, "shell_timeout": 90,
                  "context_tool_chars": 6000, "context_dedup": False,
                  "subagent_max_steps": 150, "max_workers": 16},
        "model_params": {"temperature": 0.3, "max_tokens": 16384, "tool_timeout": 180,
                         "llm_timeout": 720, "retry_times": 6,
                         "plan_threshold": 3, "effort": "high"},
    },
    # [2026-10-31] 本地模型档（janas / 小模型）。与其它档位的区别只有三点，
    # 全都来自实测踩坑：
    #   ① 超时放宽：本地 35B 首 token 就要 60-100 秒，low 档 120 秒会掐断，
    #      掐断的表现就是「模型返回空」（客户端断开、服务端看到 connection reset）。
    #   ② 压缩阈值拉到很大：一旦中途压缩历史，前缀缓存全废，每一步都重新读
    #      整套 prompt（janas 只缓存“上一次算过的对话”）。
    #   ③ 工具档位 low（只核心）：核心集已含 run_shell / read_file / write_file /
    #      edit_file / list_dir，做开发够用；schema 越少固定开销越小。
    # [2026-11-05 用户「任何模型都可以使用这个模式」] 本档同时是**简易模式档**
    # （见文件末尾 SIMPLE_MODE_BY_PRESET）：选它 = 核心 7 工具 + 短系统提示。
    # 它不再绑定本地模型 —— 云端模型嫌固定开销大也可以选；本地模型想全量就选别的档。
    "local": {
        "label": "本地（janas）",
        "desc": "简易档：核心 7 工具 + 短提示、超时放宽、不轻易压历史；任何模型都可选它省固定开销",
        "tools": {"tier": "low", "lock_after_turn": True},
        "agent": {"max_steps": 40, "step_guard": 0, "compact_threshold": 200,
                  "reasoning_max_chars": 12000, "dup_limit": 6,
                  "self_doubt_step_limit": 3, "self_doubt_think_chars": 600,
                  "autopilot_max_steps": 20, "autopilot_attempts": 1,
                  "digest_budget": 4000, "tool_head": 1200, "tool_tail": 500,
                  "parallel_max_tasks": 2, "per_entry_cap": 4000,
                  "goal_max_tokens": 200000, "goal_max_seconds": 3600,
                  "goal_max_consec_fails": 4, "goal_max_steps": 100,
                  "keep_recent": 40, "shell_timeout": 120,
                  "subagent_max_steps": 20, "context_tool_chars": 2000,
                  "context_dedup": True},
        # [2026-11-05 用户「把上下文参数从预设里剥出来」] 上下文窗口/字符预算
        # 不再由预设决定：它们跟「当前这个模型能装多少」绑定，切预设顺手把
        # 预算改掉是错的。改法在 footer 的上下文面板（或 /context 128k）。
        "model_params": {"temperature": 0.3, "max_tokens": 1024,
                         "tool_timeout": 240, "llm_timeout": 900,
                         "retry_times": 2, "plan_threshold": 5,
                         "effort": "low"},
    },
    "max": {
        "label": "最高档（拉满）",
        "desc": "工具全开 + 参数拉满，适合复杂长任务",
        "tools": {"tier": "max", "lock_after_turn": False},
        "agent": {"max_steps": 200, "step_guard": 0, "compact_threshold": 200, "reasoning_max_chars": 0, "dup_limit": 8, "self_doubt_step_limit": 0, "self_doubt_think_chars": 0, "autopilot_max_steps": 150, "autopilot_attempts": 5, "digest_budget": 20000, "tool_head": 4000, "tool_tail": 1500, "parallel_max_tasks": 10, "per_entry_cap": 12000, "goal_max_tokens": 5000000, "goal_max_seconds": 86400, "goal_max_consec_fails": 20, "goal_max_steps": 1500,
                  "keep_recent": 60, "shell_timeout": 120,
                  "context_tool_chars": 8000, "context_dedup": False,
                  "subagent_max_steps": 200, "max_workers": 16,
                  "subagent_timeout": 1800},
        "model_params": {"temperature": 0.3, "max_tokens": 32768, "tool_timeout": 240,
                         "llm_timeout": 900, "retry_times": 8,
                         "plan_threshold": 2, "effort": "max"},
    },
}

# 旧档名兼容：以前叫 strong/balanced/fast/economy，映射到新六档
PRESET_ALIAS = {
    "strong": "max", "balanced": "high", "fast": "mid", "economy": "low",
    "最强": "max", "均衡": "high", "快速": "mid", "经济": "low",
    "省电": "low", "省token": "low",
}


# ── 简易模式归预设管（2026-11-05 用户口径）──────────────────────────
# 用户原话：「任何模型都可以使用这个模式，本地也能使用各个预设。」
# 之前的实现有两个坑，正好是这句要求的反面：
#   ① `simple_mode` 只跟"端点是否在本机"（auto）或全局 config 值走 ——
#      本地模型留下的 "lite" 会跟着网络模型继续生效，于是换到云端模型还是
#      「本地模式」：工具只剩 5 个、系统提示换成短版；
#   ② 预设管不到它 —— 本地模型选 high/max 也只改参数，简易档照样压着工具，
#      「本地也能使用各个预设」实际不成立。
# 现在把 simple_mode 收进预设数据：local 档带简易模式，其余档一律 off。
# apply_preset() 会照常写进 config；`agent/simple_mode.mode()` 以预设声明为准，
# 所以：任何模型选 local 档 → 简易模式；本地模型选普通档 → 全量工具与提示词。
SIMPLE_MODE_BY_PRESET = {
    "low": "off",
    "mid": "off",
    "high": "off",
    "xhigh": "off",
    "ultra": "off",
    "max": "off",
    "local": "on",
}
for _preset_name, _simple_mode in SIMPLE_MODE_BY_PRESET.items():
    _preset = PRESETS.get(_preset_name)
    if isinstance(_preset, dict):
        _preset.setdefault("agent", {})["simple_mode"] = _simple_mode
