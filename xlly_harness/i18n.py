# -*- coding: utf-8 -*-
"""多语言底座（G9 第一步，2026-10-29；2026-11-08 提升为共享层）。

为什么放在根层
--------------
原先只有 `cli/tui_i18n.py`。服务端（`server/routes_chat.py` 的 409 等面向用户的
错误文案）也需要多语言，但分层守护禁止 `server`(5) 反向 import `cli`(7)。
把底座下沉到根层 `xlly_harness.i18n` 后：`server`/`cli` 都可向下引用，方向合法；
`cli/tui_i18n.py` 保留为兼容转发模块，既有 `from .tui_i18n import t` 全部不变。

能力：
  1. `t(key, **kw)` —— 取当前语言文案；缺 key / 缺文案显式告警，不静默返回空；
  2. `current()/set_language()` —— 语言选择，优先级：进程覆盖 > `XLLY_LANG`
     > config.toml `[ui].language` > 默认 zh；
  3. `missing_keys()` —— 测试用：所有预设语种 key 集合必须一致。

多语种扩展（R136.66，2026-11-09）
----------------------------------
`zh` / `en` 仍内联在 `_MESSAGES`（默认路径零新增 import）；其余 8 个语种
（`ja ko es fr de ru pt zh-TW`）的数据放在 `xlly_harness/i18n_data/` 下，
**按语种一文件、一条 key 一行**，首次用到该语种时才 import 并就地合并进
`_MESSAGES`（对外结构仍是 `{key: {lang: text}}`，既有调用与测试不变）。
这样既守住「单文件 ≤1200 行」预算，又不会让每次启动都解析 ~3500 行翻译。

新增 key 的纪律：先加 `zh`/`en` 到本文件对应分区（一条一行），再到
`i18n_data/<lang>.py` 的同一分区各加一行；`missing_keys()` 与
`tests/server_i18n_guard_test.py` 会直接扫底层 `_MESSAGES` 抓缺口——注意
`t()` 缺语种会**静默回落 zh**，所以覆盖断言绝不能经过 `t()`。

存量硬编码文本按批次迁移，不在一次改完（一次性大改容易引入回归）。

用法::

    from ..i18n import t          # server / cli 子包
    label = t("home.hint_keys")

零第三方依赖；不在模块级 import 包内模块（避免与 config 形成导入环）。
"""
from __future__ import annotations

import os
import threading

LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
DEFAULT_LANG = "zh"

#: 语言自称（切换命令里给用户看）。每项至少给 `zh`/`en`；新语种再补一条
#: 自身代号（如 `"ja": "日本語"`），这样切到该语种时显示的是本地写法。
NAMES = {
    "zh": {"zh": "中文", "en": "Chinese"},
    "en": {"zh": "英文", "en": "English"},
    "ja": {"zh": "日语", "en": "Japanese", "ja": "日本語"},
    "ko": {"zh": "韩语", "en": "Korean", "ko": "한국어"},
    "es": {"zh": "西班牙语", "en": "Spanish", "es": "Español"},
    "fr": {"zh": "法语", "en": "French", "fr": "Français"},
    "de": {"zh": "德语", "en": "German", "de": "Deutsch"},
    "ru": {"zh": "俄语", "en": "Russian", "ru": "Русский"},
    "pt": {"zh": "葡萄牙语", "en": "Portuguese", "pt": "Português"},
    "zh-TW": {"zh": "繁体中文", "en": "Traditional Chinese", "zh-TW": "繁體中文"},
}

#: 语种代号 -> `i18n_data` 下的模块名（模块名不能带 `-`）。
_LANG_MODULES = {
    "ja": "ja", "ko": "ko", "es": "es", "fr": "fr",
    "de": "de", "ru": "ru", "pt": "pt", "zh-TW": "zh_tw",
}

#: 大小写不敏感映射：`zh-tw` / `ZH-TW` 都归一为 `zh-TW`。
_LANG_BY_LOWER = {c.lower(): c for c in LANGS}

#: 已合并进 `_MESSAGES` 的语种；zh/en 来自本文件内联数据。
_LOADED = {"zh", "en"}
#: 懒加载失败过的语种（只记一次，避免每次 `t()` 都重试 + 刷日志）。
_LOAD_FAILED = set()

#: 进程内覆盖：`/language` 切换后立即生效，不必等 config 重新 apply。
_OVERRIDE = None

#: key -> {lang: text}。新增用户可见文本一律进这里，两套语言必须齐全。
_MESSAGES = {
    # ── home ──
    'home.hint_keys': {"zh": 'tab 补全 · ↑↓ 历史 · ←→ 按钮 · / 命令 · ctrl+p 设置', "en": 'tab complete · ↑↓ history · ←→ buttons · / commands · ctrl+p settings'},
    'home.tip': {"zh": 'Tip 按 / 打开全部命令 · ctrl+p 设置 · Ctrl+X 快捷键', "en": 'Tip press / for all commands · ctrl+p settings · Ctrl+X shortcuts'},
    # ── language ──
    'language.current': {"zh": '界面语言：{name}（{code}）；可选：{langs}', "en": 'UI language: {name} ({code}); available: {langs}'},
    'language.switched': {"zh": '界面语言已切换为 {name}（{code}）', "en": 'UI language switched to {name} ({code})'},
    'language.saved': {"zh": '已写入 config.toml 的 [ui].language，重启后仍生效', "en": 'Saved to config.toml [ui].language; still effective after restart'},
    'language.save_failed': {"zh": '本次会话已生效，但写入 config.toml 失败：{err}（重启后会回到原语言）', "en": 'Applied for this session, but writing config.toml failed: {err} (will revert after restart)'},
    'language.unknown': {"zh": '不支持的语言：{code}（可选：{langs}）', "en": 'Unsupported language: {code} (available: {langs})'},
    'language.usage': {"zh": '用法：/language [语言代码]；不带参数显示当前语言', "en": 'Usage: /language [language code]; without args shows the current language'},
    # ── chat ──
    'chat.steer_closing': {"zh": '回合正在收尾，这条插话没有投递；请重新发送', "en": 'The turn is wrapping up, so this steer was not delivered; please resend'},
    'chat.busy.queued': {"zh": '服务繁忙：已排队，稍后自动开始', "en": 'Server busy: queued; it will start automatically shortly'},
    'chat.busy.queue_timeout': {"zh": '服务繁忙：排队超时（超过 {secs:.0f}s），请稍后重试', "en": 'Server busy: queue timed out (over {secs:.0f}s); please retry later'},
    'chat.busy.queue_full': {"zh": '服务繁忙：排队队列已满，请稍后重试', "en": 'Server busy: the queue is full; please retry later'},
    'chat.mode.downgraded_engine': {"zh": '网页/接口端不进入引擎：无状态机、无熔断、不落盘、不能 resume。要完整能力请用 {api}（服务端后台任务，可轮询进度/停止/续跑），或在终端跑。', "en": 'The web/API layer does not enter the engine: no state machine, no circuit breaker, no persistence, no resume. For full capability use {api} (a server-side background job you can poll/stop/resume), or run it in the terminal.'},
    'chat.mode.downgraded_plan': {"zh": '网页端的 /plan **没有写闸门**（写拦截要求 awaiting_approval，而 HTTP 链路从不置它）—— 需要真正拦截请在终端用 /plan + /approve。', "en": 'Web /plan has **no write gate** (write interception requires awaiting_approval, which the HTTP path never sets) — use /plan + /approve in the terminal if you need real interception.'},
    'chat.history.not_saved_interrupted': {"zh": '[!!] 中断时的历史可能没写进盘：{why}', "en": '[!!] History at interruption may not have been saved: {why}'},
    'chat.history.not_saved_finished': {"zh": '[!!] 这一轮的历史可能没写进盘（{why}）。已保留断点，可用「重连续接」重试；建议检查 U 盘空间/是否被拔出。', "en": "[!!] This turn's history may not have been saved ({why}). A checkpoint was kept; retry via reconnect. Check the USB drive's free space and that it is not unplugged."},
    'chat.steer.missed': {"zh": '[!] 有 {n} 条插话**没赶上**这一轮（回合已结束，它们没有进上下文）：{brief}{more}。请把这句重新发一次。', "en": '[!] {n} steer message(s) **missed** this turn (the turn had ended, so they never entered the context): {brief}{more}. Please resend that message.'},
    'chat.err.text_or_images_required': {"zh": 'text 或 images 不能都为空', "en": 'text and images cannot both be empty'},
    'chat.err.turn_id_required': {"zh": 'turn_id 不能为空', "en": 'turn_id is required'},
    'chat.err.turn_id_and_text_required': {"zh": 'turn_id 和 text 不能为空', "en": 'turn_id and text are required'},
    'chat.err.turn_not_found': {"zh": 'turn 不存在', "en": 'turn not found'},
    'chat.err.turn_finished': {"zh": 'turn 已结束', "en": 'the turn has already finished'},
    'chat.err.ask_module_unavailable': {"zh": '提问模块不可用：{err}', "en": 'The ask module is unavailable: {err}'},
    'chat.err.no_pending_ask': {"zh": '当前没有等待回答的提问', "en": 'No question is waiting for an answer'},
    'chat.err.ask_finished': {"zh": '提问已经结束了', "en": 'The question has already ended'},
    'chat.err.ask_turn_mismatch': {"zh": 'turn 不匹配，这条回答属于别的对话', "en": 'Turn mismatch: this answer belongs to another conversation'},
    # ── tui ──
    'tui.bind.legacy_env': {"zh": '环境变量 {old} 已废弃，本次不生效；请改用 {color}（取色）与 {geom}（几何）', "en": 'Environment variable {old} is deprecated and has no effect; use {color} (colors) and {geom} (geometry) instead'},
    'tui.sel.degraded': {"zh": '选中底对比度仅 {score}:1，低于名义下限 {floor}:1，已标记为降级', "en": 'Selection background contrast is only {score}:1, below the nominal floor {floor}:1; marked as degraded'},
    # [2026-11-15 修·工具刷屏/输出过长] 等待提示原地刷新 + 折叠提示（渲染层
    # cli/tui_toolcard.py；设置页标签 cli/tui_settings.py）
    'tui.tool.waiting': {"zh": '等待 {seconds} 秒（第 {step} 步）', "en": 'waiting {seconds}s (step {step})'},
    'tui.tool.waiting_nostep': {"zh": '等待 {seconds} 秒', "en": 'waiting {seconds}s'},
    'tui.tool.fold': {"zh": '… 还有 {rest} 行（共 {total} 行）· Ctrl+O 展开', "en": '… {rest} more lines (of {total}) · Ctrl+O to expand'},
    'ui.tool_preview_lines.label': {"zh": '工具输出折叠行数', "en": 'Collapsed tool output lines'},
    'ui.tool_preview_lines.note': {"zh": '{n} 行 · 超出只显示「共 M 行」+ Ctrl+O 展开', "en": '{n} lines · extra hidden as “M lines total” + Ctrl+O to expand'},
    'ui.tool_preview_lines_cmd.label': {"zh": '命令输出折叠行数', "en": 'Collapsed command output lines'},
    'ui.tool_preview_lines_cmd.note': {"zh": '{n} 行 · shell/命令类工具', "en": '{n} lines · shell/command tools'},
    # ── api ──
    'api.err.required': {"zh": '{field} 不能为空', "en": '{field} is required'},
    'api.err.must_be_str': {"zh": '{field} 必须是字符串', "en": '{field} must be a string'},
    'api.err.needs': {"zh": '需要 {field}', "en": '{field} is required'},
    'api.err.file_not_found': {"zh": '文件不存在：{path}', "en": 'File not found: {path}'},
    'api.err.path_outside': {"zh": '拒绝越界路径：{path}', "en": 'Path escapes the allowed root: {path}'},
    'api.err.read_failed': {"zh": '读取失败：{err}', "en": 'Read failed: {err}'},
    'api.err.stat_failed': {"zh": '无法读取文件信息：{err}', "en": 'Could not read file info: {err}'},
    'api.err.not_a_dir': {"zh": '不是目录：{path}', "en": 'Not a directory: {path}'},
    'api.err.read_dir_failed': {"zh": '读取目录失败：{err}', "en": 'Could not read directory: {err}'},
    'api.err.dir_create_failed': {"zh": '目录创建失败：{err}', "en": 'Could not create directory: {err}'},
    'api.err.dir_move_failed': {"zh": '目录移动失败：{err}', "en": 'Could not move directory: {err}'},
    # ── workspace ──
    'workspace.err.path_required': {"zh": '需要 path（相对工作区目录）', "en": 'path is required (relative to the workspace directory)'},
    'workspace.err.relative_path_required': {"zh": 'path 必须是工作区内的相对路径', "en": 'path must be a relative path inside the workspace'},
    'workspace.err.offset_exceeds': {"zh": 'offset 超出文件大小：{offset} >= {size}', "en": 'offset is beyond the file size: {offset} >= {size}'},
    'workspace.err.binary_preview': {"zh": '二进制文件无法预览（{size} 字节）', "en": 'Binary file cannot be previewed ({size} bytes)'},
    'workspace.err.image_type': {"zh": '不是可预览的图片类型：{ext}', "en": 'Not a previewable image type: {ext}'},
    'workspace.err.no_ext': {"zh": '无扩展名', "en": 'no extension'},
    'workspace.err.image_too_large': {"zh": '图片太大（{size} 字节，上限 5MB）', "en": 'Image too large ({size} bytes; limit 5MB)'},
    'workspace.err.rename_fields_must_be_str': {"zh": 'old 和 new 必须是字符串', "en": 'old and new must be strings'},
    'workspace.err.rename_fields_required': {"zh": 'old 和 new 不能为空', "en": 'old and new are required'},
    'workspace.err.not_saved': {"zh": '工作区未落盘：{why}', "en": 'Workspace was not persisted: {why}'},
    'workspace.err.change_not_saved': {"zh": '工作区改动未落盘：{why}', "en": 'Workspace change was not persisted: {why}'},
    'workspace.err.cannot_delete_default': {"zh": '不能删除 default', "en": 'Cannot delete the default workspace'},
    'workspace.err.cannot_delete_current': {"zh": '不能删除当前工作区', "en": 'Cannot delete the current workspace'},
    'workspace.err.cannot_rename_default': {"zh": '不能重命名 default', "en": 'Cannot rename the default workspace'},
    'workspace.err.not_exist': {"zh": '{name} 不存在', "en": '{name} does not exist'},
    'workspace.err.already_exists': {"zh": '{name} 已存在', "en": '{name} already exists'},
    'workspace.err.keep_one_session': {"zh": '至少要保留一个会话', "en": 'At least one session must remain'},
    'workspace.err.session_missing': {"zh": '会话 {name} 不存在', "en": 'Session {name} does not exist'},
    'workspace.err.session_busy': {"zh": '会话 {name} 正在运行回合，结束前不能切换', "en": 'Session {name} is running a turn; cannot switch until it ends'},
    'workspace.err.turn_state_unknown': {"zh": '暂时无法确认回合状态，为防会话错乱已拒绝切换', "en": 'Cannot confirm the turn state right now; switching was refused to avoid mixing sessions'},
    'workspace.keep.current': {"zh": '当前工作区', "en": 'current workspace'},
    'workspace.keep.sessions': {"zh": '有会话 {n} 个', "en": '{n} session(s)'},
    'workspace.keep.memories': {"zh": '有记忆 {n} 条', "en": '{n} memory item(s)'},
    # ── session ──
    'session.err.name_required': {"zh": '需要会话名', "en": 'a session name is required'},
    'session.err.not_found': {"zh": '会话不存在：{name}', "en": 'Session not found: {name}'},
    'session.err.cannot_delete_current': {"zh": '不能删除当前会话', "en": 'Cannot delete the current session'},
    'session.err.too_short': {"zh": '会话太短，无需压缩', "en": 'The session is too short to compact'},
    'session.err.compress_failed': {"zh": '压缩失败：{err}', "en": 'Compaction failed: {err}'},
    'session.err.no_compressible': {"zh": '没有可压缩的旧区段', "en": 'There is no old segment to compact'},
    'session.err.compress_saved_failed': {"zh": '压缩完成但保存失败：{why}', "en": 'Compaction finished but saving failed: {why}'},
    'session.err.to_name_required': {"zh": 'to/name 不能为空', "en": 'to/name is required'},
    'session.err.no_user_message_to_undo': {"zh": '没有可撤回的用户消息', "en": 'There is no user message to undo'},
    'session.err.path_not_found': {"zh": '找不到会话路径', "en": 'Session path not found'},
    'session.err.redo_write_failed': {"zh": '写 redo 留档失败：{why}', "en": 'Could not write the redo snapshot: {why}'},
    'session.err.undo_save_failed': {"zh": '撤回后保存失败：{why}', "en": 'Saving after undo failed: {why}'},
    'session.err.no_nth_user_message': {"zh": '没有第 {n} 条用户消息', "en": 'There is no user message #{n}'},
    'session.err.rewind_save_failed': {"zh": '回退保存失败：{why}', "en": 'Saving after rewind failed: {why}'},
    'session.err.no_redo_content': {"zh": '没有可重做的内容', "en": 'There is nothing to redo'},
    'session.err.redo_save_failed': {"zh": '重做保存失败：{why}', "en": 'Saving after redo failed: {why}'},
    # ── vault ──
    'vault.err.password_required': {"zh": '密码不能为空', "en": 'Password is required'},
    'vault.err.not_exist': {"zh": '保险库不存在：先 `/vault save` 建一个', "en": 'The vault does not exist yet: create one with `/vault save`'},
    'vault.err.unlock_failed': {"zh": '解锁失败：{err}', "en": 'Unlock failed: {err}'},
    'vault.err.unlock_failed_exc': {"zh": '解锁失败（{typ}: {err}）', "en": 'Unlock failed ({typ}: {err})'},
    'vault.err.apply_failed': {"zh": '已解出，但应用到配置失败：{err}', "en": 'Decrypted, but applying to config failed: {err}'},
    'vault.err.too_short': {"zh": '密码太短（至少 6 位）', "en": 'Password too short (at least 6 characters)'},
    'vault.err.read_config_failed': {"zh": '读配置失败：{err}', "en": 'Reading config failed: {err}'},
    'vault.err.nothing_to_store': {"zh": '当前配置里没有可入库的敏感项（api_key / base_url）', "en": 'The current config has no secret items to store (api_key / base_url)'},
    'vault.err.save_failed': {"zh": '落盘失败（原文件未改动）', "en": 'Saving failed (the original file is unchanged)'},
    # ── logs ──
    'logs.err.invalid_level': {"zh": '无效级别：{level}，可选 DEBUG/INFO/WARN/ERROR', "en": 'Invalid level: {level}; choose DEBUG/INFO/WARN/ERROR'},
    # ── job ──
    'job.err.not_found': {"zh": '任务不存在：{id}', "en": 'Job not found: {id}'},
    # ── plan ──
    'plan.note.readonly': {"zh": 'Web 只读展示模式状态；批准/放弃仍在 CLI 用 /approve /reject', "en": 'The web UI only displays mode state; approve/reject is still done in the CLI with /approve /reject'},
    # ── autonomy gates（自主动作的硬护栏：因上限停止时的用户可见文案）──
    'goal.gate.tool_calls': {"zh": '已因达到单会话工具调用上限 {limit} 次停止（当时已用 {used} 次）', "en": 'Stopped: per-session tool-call limit {limit} reached ({used} used)'},
    'goal.gate.consec_fails': {"zh": '已因连续失败达到 {limit} 次停止（当时已连续 {used} 次）', "en": 'Stopped: consecutive-failure limit {limit} reached ({used} in a row)'},
    'goal.gate.no_tool_rounds': {"zh": '已连续 {rounds} 轮未调用任何工具（上限 {limit} 轮），判定为空转已停止（可用 /goal resume 接着跑，或调大 config.toml 的 agent.goal_selfdrive_idle_rounds）', "en": 'Stopped: {rounds} consecutive rounds without any tool call (limit {limit}). Resume with /goal resume, or raise agent.goal_selfdrive_idle_rounds in config.toml'},
    'goal.stop.event': {"zh": '目标执行已停止：{reason}', "en": 'Goal run stopped: {reason}'},
    'agent.gate.tool_calls': {"zh": '本轮工具调用达到上限 {limit} 次（已执行 {used} 次），已停止继续调用工具', "en": 'Tool-call limit {limit} reached in this turn ({used} executed); no further tools will run'},
    'dag.gate.retry_budget': {"zh": 'DAG 节点重试总次数达到上限 {limit} 次，已停止调度剩余节点', "en": 'DAG total retry limit {limit} reached; remaining nodes were not scheduled'},
    # ── 自主动作开跑前的成本可观测提示（模型单价 + 美元闸是否真生效）──
    'goal.budget.price.exact': {"zh": '金额闸已生效：模型 {model} 在单价表内（输入 ${miss}/M，输出 ${out}/M）。', "en": 'USD gate active: model {model} is priced (input ${miss}/M, output ${out}/M).'},
    'goal.budget.price.approx': {"zh": '金额闸近似生效：模型 {model} 未精确命中单价表，按 deepseek-flash 档估算。', "en": 'USD gate approximately active: model {model} has no exact price entry; estimated at the deepseek-flash rate.'},
    'goal.budget.price.free': {"zh": '金额闸不会累计金额：模型 {model} 单价为 0（本地或免费额度）。', "en": 'USD gate accrues no cost: model {model} is priced at 0 (local or free tier).'},
    'goal.budget.price.unknown': {"zh": '金额闸不生效：模型 {model} 不在单价表内，花费恒为 $0，美元预算拦不住它；本次只靠 token / 挂钟 / 工具次数 / 步数 / 连续失败上限兜底。', "en": 'USD gate inactive: model {model} is not in the price table, so recorded cost stays $0 and the USD budget cannot stop it. Only the token, wall-clock, tool-call, step and consecutive-failure limits apply.'},
    'goal.budget.limit.set': {"zh": '日预算上限 ${limit}（今日已花 ${spent}）。', "en": 'Daily budget limit ${limit} (spent today ${spent}).'},
    'goal.budget.limit.unset': {"zh": '未设日预算（budget.daily_usd=0 表示不限额），本次不会因金额被拦；无人值守建议设一个上限。', "en": 'No daily budget set (budget.daily_usd=0 means unlimited); this run will not be stopped by cost. Set a limit for unattended runs.'},
    # ── backup ──
    'backup.kind.pre_rollback': {"zh": '回滚前安全备份', "en": 'pre-rollback safety backup'},
    'backup.kind.auto_edit': {"zh": '自动（改动前）', "en": 'automatic (before edit)'},
    'backup.kind.baseline': {"zh": '基线', "en": 'baseline'},
    'backup.kind.manual': {"zh": '手动', "en": 'manual'},
    'backup.err.invalid_tag': {"zh": 'tag 不合法（不含路径分隔符与 ..，最长 40 字）', "en": "Invalid tag (no path separators or '..'; at most 40 chars)"},
    'backup.err.create_failed': {"zh": '备份失败：{err}', "en": 'Backup failed: {err}'},
    'backup.err.invalid_name': {"zh": '备份名不合法：只接受备份目录下的条目名（不含路径分隔符与 ..）', "en": "Invalid backup name: only an entry name under the backup directory is accepted (no path separators or '..')"},
    'backup.err.not_found': {"zh": '备份不存在：{name}', "en": 'Backup not found: {name}'},
    'backup.err.prepare_failed': {"zh": '回滚前安全备份失败，已放弃回滚（不能在没有退路的情况下覆盖项目）：{err}', "en": 'The pre-rollback safety backup failed, so the rollback was aborted (the project must not be overwritten without a way back): {err}'},
    # ── quick ──
    'quick.preset.battery.label': {"zh": '查电量', "en": 'Battery'},
    'quick.preset.battery.text': {"zh": '看一眼手机电量和存储，一句话告诉我', "en": 'Check the phone battery and storage, and tell me in one sentence'},
    'quick.preset.status.label': {"zh": '看状态', "en": 'Status'},
    'quick.preset.status.text': {"zh": '看看电量、WiFi、存储，用一句话总结', "en": 'Check battery, WiFi and storage, and summarize in one sentence'},
    'quick.preset.summarize_sms.label': {"zh": '总结短信', "en": 'Summarize SMS'},
    'quick.preset.summarize_sms.text': {"zh": '读最近 3 条短信，用一句话总结重点', "en": 'Read the latest 3 SMS messages and summarize the key points in one sentence'},
    'quick.preset.notify_test.label': {"zh": '测试通知', "en": 'Test notification'},
    'quick.preset.notify_test.text': {"zh": "发一条测试通知，标题写 'XLLY 测试'", "en": "Send a test notification titled 'XLLY test'"},
    'quick.preset.time.label': {"zh": '现在几点', "en": 'Current time'},
    'quick.preset.time.text': {"zh": '现在几点？', "en": 'What time is it?'},
    'quick.err.label_text_required': {"zh": 'label 和 text 都不能为空', "en": 'label and text are both required'},
    'quick.err.timeout': {"zh": '超时（{timeout}s）', "en": 'Timed out ({timeout}s)'},
    # ── llm ──
    'llm.err.no_user_text': {"zh": 'messages 里没有可用的 user 文本', "en": 'messages contains no usable user text'},
    # ── webui ──
    'webui.err.on_action_required': {"zh": 'on 和 action 不能为空', "en": 'on and action are both required'},
    'webui.err.rule_not_found': {"zh": '规则不存在：{id}', "en": 'Rule not found: {id}'},
    'webui.err.workflow_not_found': {"zh": '工作流不存在', "en": 'Workflow not found'},
    'webui.err.workflow_not_found_id': {"zh": '工作流不存在：{id}', "en": 'Workflow not found: {id}'},
    'webui.err.run_exception': {"zh": '执行异常：{err}', "en": 'Execution error: {err}'},
    'webui.err.trace_not_found': {"zh": '轨迹不存在：{id}', "en": 'Trace not found: {id}'},
    'webui.err.traces_not_found': {"zh": '轨迹不存在：{a} / {b}', "en": 'Trace not found: {a} / {b}'},
    'webui.err.needs_ab': {"zh": '需要 a 和 b 两个轨迹 id', "en": 'two trace ids (a and b) are required'},
    'webui.err.diff_failed': {"zh": '对比失败：{err}', "en": 'Diff failed: {err}'},
    # ── git ──
    'git.err.no_executable': {"zh": '没有找到 git 可执行文件（PATH 里没有 git）', "en": 'No git executable found (git is not on PATH)'},
    'git.err.timeout': {"zh": 'git 超时（{secs:g}s）', "en": 'git timed out ({secs:g}s)'},
    'git.err.spawn_failed': {"zh": 'git 启动失败：{err}', "en": 'git failed to start: {err}'},
    'git.err.not_a_repo_short': {"zh": '当前目录不是 git 仓库', "en": 'The current directory is not a git repository'},
    'git.note.not_a_repo': {"zh": '不是 git 仓库：{why}', "en": 'Not a git repository: {why}'},
    'git.err.file_required': {"zh": 'file 不能为空', "en": 'file is required'},
    'git.err.file_relative_abs': {"zh": 'file 必须是仓库内相对路径（不接受绝对路径/选项）', "en": 'file must be a repository-relative path (absolute paths/options are rejected)'},
    'git.err.file_relative_drive': {"zh": 'file 必须是仓库内相对路径（不接受盘符）', "en": 'file must be a repository-relative path (drive letters are rejected)'},
    'git.err.file_no_dotdot': {"zh": 'file 不允许包含 ..', "en": "file must not contain '..'"},
    'git.note.status_failed': {"zh": 'git status 失败：{err}', "en": 'git status failed: {err}'},
    'git.note.diff_failed': {"zh": 'git diff 失败：{err}', "en": 'git diff failed: {err}'},
    'git.note.unknown_reason': {"zh": '未知原因', "en": 'unknown reason'},
    'git.note.clean': {"zh": '工作区没有未提交改动', "en": 'The working tree has no uncommitted changes'},
    'git.note.unreadable': {"zh": '读不到文件内容：{err}', "en": 'Could not read the file content: {err}'},
    'git.note.binary': {"zh": '（二进制文件，不显示内容）', "en": '(binary file; content not shown)'},
    'git.note.no_trailing_newline': {"zh": '\\ 文件末尾没有换行', "en": '\\ No newline at end of file'},
    'git.err.file_outside_repo': {"zh": 'file 越出仓库范围：{rel}', "en": 'file escapes the repository root: {rel}'},
    'git.note.no_uncommitted': {"zh": '该文件没有未提交改动（可能已提交或只有模式变化）', "en": 'This file has no uncommitted changes (it may be committed, or only mode changed)'},
    # ── dispatch ──
    'dispatch.degraded_local': {"zh": '协同对端不可用（{peers}），本次已降级为本机单跑——不是分布式成功，结果与耗时都只代表本机。', "en": 'Collaboration peers were unavailable ({peers}); this run degraded to local-only — it is not a distributed success, and both result and timing reflect the local machine only.'},
    'dispatch.degraded_short': {"zh": '本机单跑（对端不可用：{peers}）', "en": 'local-only (peers unavailable: {peers})'},
    # ── handoff ──
    'handoff.note.unresumable': {"zh": '交接后不可续：{kind}（{items}）——{reason}；可选处理：{after}', "en": 'Not resumable after handoff: {kind} ({items}) — {reason}; remedy: {after}'},
    'handoff.transport.unreachable': {"zh": '协同对端不可达（{peer}）：{err}——本次未协同成功，已降级为本机单跑，结果只在本机。', "en": 'Handoff peer unreachable ({peer}): {err} — no handoff this time; degraded to a local-only run, results remain on this machine.'},
    'handoff.transport.protocol_mismatch': {"zh": '协同协议版本不一致（对端 {peer!r}，本机要求 {expect}）——检查点未传输，本次交接失败，不会假装分布式。', "en": 'Handoff protocol mismatch (peer {peer!r}, requires {expect}) — the checkpoint was not transferred; this handoff failed instead of pretending to be distributed.'},
    'handoff.transport.schema_mismatch': {"zh": '检查点格式/版本与对端不一致：{detail}——已拒收，请升级对端或重新导出。', "en": 'Checkpoint schema/version does not match the peer: {detail} — rejected; upgrade the peer or export again.'},
    'handoff.transport.truncated': {"zh": '检查点传输被截断（声明 {expect} 字节，实收 {got} 字节）——已拒收，避免带着残缺上下文续跑。', "en": 'Checkpoint transfer was truncated ({expect} bytes declared, {got} received) — rejected to avoid resuming with incomplete context.'},
    'handoff.transport.remote_error': {"zh": '协同对端处理失败：{detail}', "en": 'The handoff peer failed to process the checkpoint: {detail}'},
    'handoff.transport.auth_failed': {"zh": '交接鉴权失败（HMAC 签名缺失、方案版本不符或正文被篡改）——已拒收，上下文未传输；请核对双方 secrets.toml [handoff] psk 是否一致。', "en": 'Handoff authentication failed (missing HMAC signature, wrong scheme version, or tampered body) — rejected; no context was transferred. Check that both sides share the same secrets.toml [handoff] psk.'},
    'handoff.transport.replay_rejected': {"zh": '交接请求被防重放拒绝（时间戳超出允许窗口，或 nonce 已使用过）——已拒收；请校准双方系统时钟后重试。', "en": 'Handoff request rejected by replay protection (timestamp outside the allowed window, or nonce already used) — rejected; sync both clocks and retry.'},
    'handoff.transport.tls_error': {"zh": '交接 TLS 失败：{detail}——已拒绝连接，不会退化为明文传输；请核对证书/私钥/CA 路径与对端信任配置。', "en": 'Handoff TLS failure: {detail} — connection refused; it will not fall back to plaintext. Check the certificate/key/CA paths and peer trust configuration.'},
    'handoff.transport.auth_required': {"zh": '交接端口未配置预共享密钥却要监听非回环地址（{host}）：未鉴权的交接端口只允许绑定 127.0.0.1/localhost。请配置 secrets.toml [handoff] psk 或环境变量 XLLY_HANDOFF_PSK，或显式传入已启用 TLS+PSK 的 security 配置。', "en": 'Refusing to listen on non-loopback address ({host}) without a pre-shared key: an unauthenticated handoff port may only bind 127.0.0.1/localhost. Configure secrets.toml [handoff] psk or XLLY_HANDOFF_PSK, or pass an explicit TLS+PSK security config.'},
    # ── inflight_tool ──
    'inflight.resume.already_done': {"zh": '工具 {tool}（{task_id}）已从台账确认完成，直接取结果，不再重跑。', "en": 'Tool {tool} ({task_id}) is confirmed complete by the ledger; taking its result without re-running.', "ja": 'ツール {tool}（{task_id}）は台帳で完了を確認済みです。結果をそのまま採用し、再実行しません。', "ko": '도구 {tool}({task_id})은(는) 원장에서 완료가 확인되어 결과를 그대로 사용하며 다시 실행하지 않습니다.', "es": 'La herramienta {tool} ({task_id}) figura completada en el registro; se toma su resultado sin volver a ejecutarla.', "fr": "L'outil {tool} ({task_id}) est confirmé terminé par le registre ; son résultat est repris sans réexécution.", "de": 'Werkzeug {tool} ({task_id}) ist laut Ledger abgeschlossen; das Ergebnis wird ohne erneute Ausführung übernommen.', "ru": 'Инструмент {tool} ({task_id}) подтверждён как завершённый по журналу; результат берётся без повторного запуска.', "pt": 'A ferramenta {tool} ({task_id}) está confirmada como concluída pelo registro; o resultado é usado sem reexecutar.', "zh-TW": '工具 {tool}（{task_id}）已從帳本確認完成，直接取用結果，不再重跑。'},
    'inflight.resume.ledger_recovered': {"zh": '工具 {tool}（{task_id}）已完成但结果未写入节点进度，已按台账补回，不再重跑。', "en": 'Tool {tool} ({task_id}) finished but its result never reached node progress; recovered from the ledger without re-running.', "ja": 'ツール {tool}（{task_id}）は完了していますが結果がノード進捗に書き込まれていません。台帳から復元し、再実行しません。', "ko": '도구 {tool}({task_id})은(는) 완료되었지만 결과가 노드 진행에 기록되지 않았습니다. 원장에서 복구하며 다시 실행하지 않습니다.', "es": 'La herramienta {tool} ({task_id}) terminó pero su resultado no llegó al progreso del nodo; se recupera del registro sin volver a ejecutarla.', "fr": "L'outil {tool} ({task_id}) a terminé mais son résultat n'a pas atteint la progression du nœud ; il est récupéré depuis le registre sans réexécution.", "de": 'Werkzeug {tool} ({task_id}) ist fertig, aber sein Ergebnis hat den Knotenfortschritt nicht erreicht; es wird ohne erneute Ausführung aus dem Ledger wiederhergestellt.', "ru": 'Инструмент {tool} ({task_id}) завершился, но результат не попал в прогресс узла; он восстанавливается из журнала без повторного запуска.', "pt": 'A ferramenta {tool} ({task_id}) terminou, mas o resultado não chegou ao progresso do nó; ele é recuperado do registro sem reexecutar.', "zh-TW": '工具 {tool}（{task_id}）已完成但結果未寫入節點進度，已依帳本補回，不再重跑。'},
    'inflight.resume.replay': {"zh": '工具 {tool}（{task_id}）是只读幂等工具，续跑时允许安全重放。', "en": 'Tool {tool} ({task_id}) is read-only and idempotent; safe to replay on resume.', "ja": 'ツール {tool}（{task_id}）は読み取り専用で冪等です。再開時に安全に再実行できます。', "ko": '도구 {tool}({task_id})은(는) 읽기 전용이며 멱등입니다. 재개 시 안전하게 재실행할 수 있습니다.', "es": 'La herramienta {tool} ({task_id}) es de solo lectura e idempotente; es seguro reejecutarla al reanudar.', "fr": "L'outil {tool} ({task_id}) est en lecture seule et idempotent ; une réexécution sûre est autorisée à la reprise.", "de": 'Werkzeug {tool} ({task_id}) ist schreibgeschützt und idempotent; eine sichere Wiederholung beim Fortsetzen ist erlaubt.', "ru": 'Инструмент {tool} ({task_id}) только для чтения и идемпотентен; при возобновлении допускается безопасный повторный запуск.', "pt": 'A ferramenta {tool} ({task_id}) é somente leitura e idempotente; é seguro reexecutá-la ao retomar.', "zh-TW": '工具 {tool}（{task_id}）是唯讀冪等工具，續跑時允許安全重放。'},
    'inflight.resume.needs_confirmation': {"zh": '工具 {tool}（{task_id}）有副作用或完成状态不可判定：禁止自动重放，需人工确认。', "en": 'Tool {tool} ({task_id}) has side effects or an undecidable completion state: auto-replay is forbidden; human confirmation is required.', "ja": 'ツール {tool}（{task_id}）には副作用があるか、完了状態を判定できません。自動再実行は禁止です。人による確認が必要です。', "ko": '도구 {tool}({task_id})은(는) 부작용이 있거나 완료 상태를 판단할 수 없습니다. 자동 재실행이 금지되며 사람의 확인이 필요합니다.', "es": 'La herramienta {tool} ({task_id}) tiene efectos secundarios o un estado de finalización indeterminable: se prohíbe la reejecución automática; se requiere confirmación humana.', "fr": "L'outil {tool} ({task_id}) a des effets de bord ou un état d'achèvement indécidable : la réexécution automatique est interdite ; une confirmation humaine est requise.", "de": 'Werkzeug {tool} ({task_id}) hat Nebenwirkungen oder einen unentscheidbaren Abschlusszustand: automatische Wiederholung ist verboten; menschliche Bestätigung ist erforderlich.', "ru": 'Инструмент {tool} ({task_id}) имеет побочные эффекты или неопределённое состояние завершения: автоматический повторный запуск запрещён; требуется подтверждение человека.', "pt": 'A ferramenta {tool} ({task_id}) tem efeitos colaterais ou estado de conclusão indecidível: a reexecução automática é proibida; é necessária confirmação humana.', "zh-TW": '工具 {tool}（{task_id}）有副作用或完成狀態無法判定：禁止自動重放，需人工確認。'},
    'inflight.resume.blocked': {"zh": '续跑被拦截：{count} 个在途工具无法判定是否已完成（{tools}）——不会自动重跑；请人工核对后用 confirm_inflight=True 显式放行。', "en": 'Resume blocked: {count} in-flight tool(s) cannot be proven complete ({tools}) — nothing will be re-run automatically; verify manually and pass confirm_inflight=True to allow it explicitly.', "ja": '再開をブロックしました：{count} 件の実行中ツールが完了したか判定できません（{tools}）。自動再実行は行いません。手動で確認し、confirm_inflight=True を指定して明示的に許可してください。', "ko": '재개가 차단되었습니다: {count}개의 실행 중 도구가 완료 여부를 판정할 수 없습니다({tools}). 자동 재실행은 하지 않습니다. 수동으로 확인한 뒤 confirm_inflight=True로 명시적으로 허용하세요.', "es": 'Reanudación bloqueada: {count} herramienta(s) en curso no pueden demostrarse completas ({tools}); no se reejecutará nada automáticamente. Verifique manualmente y pase confirm_inflight=True para permitirlo explícitamente.', "fr": 'Reprise bloquée : {count} outil(s) en cours ne peuvent pas être prouvés terminés ({tools}) ; rien ne sera réexécuté automatiquement. Vérifiez manuellement puis passez confirm_inflight=True pour l\'autoriser explicitement.', "de": 'Fortsetzung blockiert: {count} laufende(s) Werkzeug(e) können nicht als abgeschlossen nachgewiesen werden ({tools}) — nichts wird automatisch erneut ausgeführt. Prüfen Sie manuell und übergeben Sie confirm_inflight=True, um es ausdrücklich zu erlauben.', "ru": 'Возобновление заблокировано: {count} выполняющихся инструмент(ов) не могут быть подтверждены как завершённые ({tools}) — ничего не будет запущено автоматически. Проверьте вручную и передайте confirm_inflight=True для явного разрешения.', "pt": 'Retomada bloqueada: {count} ferramenta(s) em andamento não podem ser provadas concluídas ({tools}) — nada será reexecutado automaticamente. Verifique manualmente e passe confirm_inflight=True para permitir explicitamente.', "zh-TW": '續跑被攔截：{count} 個在途工具無法判定是否已完成（{tools}）——不會自動重跑；請人工核對後用 confirm_inflight=True 顯式放行。'},
    # ── tool ──
    'tool.timeout.body': {"zh": '[超时] {tool} 超过 {seconds} 秒未返回', "en": '[timeout] {tool} did not return within {seconds} s', "ja": '[タイムアウト] {tool} が {seconds} 秒以内に戻りませんでした', "ko": '[시간 초과] {tool}이(가) {seconds}초 안에 반환되지 않았습니다', "es": '[tiempo agotado] {tool} no respondió en {seconds} s', "fr": '[délai dépassé] {tool} n\'a pas répondu en {seconds} s', "de": '[Zeitüberschreitung] {tool} hat nicht innerhalb von {seconds} s geantwortet', "ru": '[тайм-аут] {tool} не вернул результат за {seconds} с', "pt": '[tempo esgotado] {tool} não retornou em {seconds} s', "zh-TW": '[逾時] {tool} 超過 {seconds} 秒未回傳'},
    # ── superagent ──
    'superagent.note.process_scope': {"zh": '审批端点只在 superagent 运行时所在的进程内有效：pending_approvals 不跨进程、不跨重启；多实例部署时请回到发起会话的那个进程处理。', "en": 'Approval endpoints only work inside the process running the superagent runtime: pending_approvals do not cross processes or restarts; in multi-instance deployments, handle them in the process that created the session.'},
    'superagent.note.restore_approvals': {"zh": 'pending_approvals 不跨进程：恢复后请在界面重建批准门。', "en": 'pending_approvals do not cross processes: rebuild the approval gate in the UI after restoring.'},
    'superagent.err.bad_bool': {"zh": '布尔字段取值非法：{value!r}', "en": 'Invalid boolean value: {value!r}'},
    'superagent.err.not_started': {"zh": 'Superagent 运行时未就绪', "en": 'Superagent runtime is not ready'},
    'superagent.err.host_closed': {"zh": 'Superagent HTTP 宿主已关闭，不能重新启动', "en": 'The Superagent HTTP host is closed and cannot be restarted'},
    'superagent.err.start_failed': {"zh": 'Superagent 运行时启动失败：{err}', "en": 'Failed to start the Superagent runtime: {err}'},
    'superagent.err.start_timeout': {"zh": 'Superagent 运行时启动超时（{secs:.0f}s）', "en": 'Timed out starting the Superagent runtime ({secs:.0f}s)'},
    'superagent.err.nodes_must_be_list': {"zh": 'nodes 必须是数组', "en": 'nodes must be an array'},
    'superagent.err.node_must_be_object': {"zh": 'nodes[{i}] 必须是对象', "en": 'nodes[{i}] must be an object'},
    'superagent.err.node_id_required': {"zh": 'nodes[{i}].id 不能为空', "en": 'nodes[{i}].id is required'},
    'superagent.err.node_deps_must_be_list': {"zh": 'nodes[{i}].deps 必须是数组', "en": 'nodes[{i}].deps must be an array'},
    'superagent.err.max_concurrency_min': {"zh": 'max_concurrency 必须 >= 1', "en": 'max_concurrency must be >= 1'},
    'superagent.err.timeout': {"zh": '运行时调用超时：{err}', "en": 'Runtime call timed out: {err}'},
    'superagent.err.no_pending_approval': {"zh": '该进程内没有等待审批的会话：{session}', "en": 'No session is waiting for approval in this process: {session}'},
    'superagent.err.approval_id_mismatch': {"zh": 'approval_id 不匹配：当前等待项是 {id}', "en": 'approval_id mismatch: the current pending item is {id}'},
    'superagent.err.approval_not_applied': {"zh": '审批未生效：该等待项可能已被其它来源处理或已超时', "en": 'The approval did not take effect: the pending item may have been handled elsewhere or timed out'},
    'superagent.err.snapshot_outside': {"zh": '只能恢复快照目录内的文件：{base}', "en": 'Only files inside the snapshot directory can be restored: {base}'},
    'superagent.err.snapshot_not_found': {"zh": '快照不存在：{path}', "en": 'Snapshot not found: {path}'},
    # ── mode ──
    'mode.ev.step_start': {"zh": '第 {idx} 步：{title} → 运行中', "en": 'Step {idx}: {title} → running'},
    'mode.ev.step_done': {"zh": '第 {idx} 步：{title} ✓ 完成', "en": 'Step {idx}: {title} ✓ done'},
    'mode.ev.step_retry': {"zh": '第 {idx} 步：{title} ↻ 未通过，重试：{err}', "en": 'Step {idx}: {title} ↻ not passed, retrying: {err}'},
    'mode.ev.step_failed': {"zh": '第 {idx} 步：{title} ✗ 失败：{err}', "en": 'Step {idx}: {title} ✗ failed: {err}'},
    'mode.ev.planned': {"zh": '已拆解为 {total} 步', "en": 'Decomposed into {total} step(s)'},
    'mode.ev.plan_start': {"zh": '正在理解目标并拆解步骤…', "en": 'Understanding the goal and decomposing steps…'},
    'mode.ev.interrupted': {"zh": '已中断', "en": 'interrupted'},
    'mode.ev.interrupt_requested': {"zh": '已请求中断当前回合（{reason}）', "en": 'Requested interruption of the current turn ({reason})'},
    'mode.ev.stage': {"zh": '第 {n} 位专家：{role}（{task}）', "en": 'Expert #{n}: {role} ({task})'},
    'mode.ev.ask_user': {"zh": '【需要你拍板】{question}{options}', "en": '[Decision needed] {question}{options}'},
    'mode.ev.ask_user_options': {"zh": '（可选：{options}）', "en": ' (options: {options})'},
    'mode.ev.selfdrive': {"zh": '目标模式：自续语义（每轮一个正常回合，由引擎自我发送下一句；达成只认 goal_done）', "en": 'Goal mode: self-drive semantics (one normal turn per round, the engine sends the next line itself; completion is only recognized via goal_done)'},
    'mode.ev.arch_result': {"zh": '架构 {arch}：轮次 {rounds}｜token {tokens}（{source}）｜{elapsed}s', "en": 'Architecture {arch}: rounds {rounds} | tokens {tokens} ({source}) | {elapsed}s'},
    'mode.ev.plan_mode': {"zh": '计划模式：只做规划，不执行写操作（结果可切回 Build 执行）', "en": 'Plan mode: planning only, no write operations (switch back to Build to execute)'},
    'mode.ev.plan_done': {"zh": '规划完成：{n} 步', "en": 'Plan complete: {n} step(s)'},
    'mode.ev.plan_step': {"zh": '第 {idx} 步：{title}', "en": 'Step {idx}: {title}'},
    'mode.ev.resume_selfdrive': {"zh": '目标续跑：自续语义（接着上次那个目标）', "en": 'Goal resume: self-drive semantics (continuing the last goal)'},
    'mode.ev.end': {"zh": '任务结束：{status}', "en": 'Job finished: {status}'},
    'mode.ev.stop_received': {"zh": '已收到停止请求', "en": 'Stop request received'},
    'mode.err.unknown_kind': {"zh": '未知任务类型：{kind}', "en": 'Unknown job kind: {kind}'},
    'mode.err.bad_kind': {"zh": 'kind 只能是 goal / team / plan / resume / arch', "en": 'kind must be one of goal / team / plan / resume / arch'},
    'mode.err.chitchat': {"zh": '「{text}」看起来是寒暄或没有具体要办的事，不当作目标拆解。确实要做的话，请说清做什么、到哪算完成。', "en": '"{text}" looks like small talk or has nothing concrete to do, so it is not treated as a goal. If you really want it, state what to do and what counts as done.'},
    'mode.err.unknown_arch': {"zh": '未知架构：{arch}', "en": 'Unknown architecture: {arch}'},
    'mode.err.busy': {"zh": '已有一个引擎任务在跑（{kind}：{jid}）。先 /v1/mode/stop 停它，或等它结束。', "en": 'An engine job is already running ({kind}: {jid}). Stop it via /v1/mode/stop or wait for it to finish.'},
    'mode.err.disk_failed': {"zh": '写盘失败（{typ}）：{err}。常见原因：磁盘满 / 目录只读 / 权限被拒。目标进度可能**没有保存**（引擎是故意 fail-fast，不假装成功）。请清理磁盘或修正权限后，用 /v1/mode/resume（终端 /goal resume）重试；如果连 goal_state.json 都写不进去，重试会从更早的检查点开始。', "en": 'Disk write failed ({typ}): {err}. Common causes: disk full / read-only directory / permission denied. Goal progress may **not be saved** (the engine deliberately fails fast instead of pretending success). Free up disk space or fix permissions, then retry via /v1/mode/resume (terminal /goal resume); if even goal_state.json cannot be written, retrying starts from an earlier checkpoint.'},
    'mode.err.stopped_user': {"zh": '用户请求停止（架构运行）', "en": 'Stopped at user request (architecture run)'},
    'mode.err.stopped_user_short': {"zh": '用户从接口端请求停止', "en": 'Stop requested from the API side'},
    'mode.err.stopped_user_arch': {"zh": '用户从接口端请求停止（架构运行）', "en": 'Stop requested from the API side (architecture run)'},
    'mode.err.turn_create_failed': {"zh": '回合没有创建成功：{value!r}', "en": 'Turn was not created: {value!r}'},
    'mode.err.turn_error': {"zh": '回合内报错', "en": 'an error occurred inside the turn'},
    'mode.err.no_active_job': {"zh": '没有在跑的任务：{jid}', "en": 'No running job: {jid}'},
    'mode.err.run_not_found': {"zh": '找不到 run {run}', "en": 'Run not found: {run}'},
    'mode.note.restart_snapshot': {"zh": '这是重启前的任务快照，只有结果没有进度', "en": 'This is a pre-restart job snapshot: results only, no progress events'},
    'mode.note.already_ended': {"zh": '任务已经结束（{status}），没什么可停的', "en": 'The job has already ended ({status}); nothing to stop'},
    'mode.stop.goal': {"zh": '目标模式：当前步骤跑完即暂停（落 GOAL_PAUSED，可用 /v1/mode/resume 续跑）', "en": 'Goal mode: pauses after the current step finishes (GOAL_PAUSED; resume via /v1/mode/resume)'},
    'mode.stop.plan': {"zh": '计划模式：立刻停止规划，已拆出的步骤不会执行', "en": 'Plan mode: planning stops immediately; decomposed steps will not be executed'},
    'mode.stop.team': {"zh": '专家团：会在下一个阶段边界停下，已完成的专家产出保留在 team_state，可续跑', "en": 'Expert team: stops at the next stage boundary; completed expert outputs remain in team_state and can be resumed'},
    'mode.start.goal': {"zh": '目标引擎已启动', "en": 'Goal engine started'},
    'mode.start.team': {"zh": '专家团引擎已启动', "en": 'Expert team engine started'},
    'mode.start.plan': {"zh": '计划引擎已启动', "en": 'Planning engine started'},
    'mode.start.resume': {"zh": '目标续跑引擎已启动', "en": 'Goal resume engine started'},
    'mode.start.arch': {"zh": '架构 {arch}引擎已启动', "en": 'Architecture {arch} engine started'},
    'mode.start.arch_default': {"zh": '默认', "en": 'default'},
    'mode.hint.verify': {"zh": '校验方式：逐行重算哈希链 + 对齐 manifest 的整文件 sha256/链尾；日志被改过一行就会 ok=false 并给出第几行', "en": "Verification: recompute the hash chain line by line and match the manifest's whole-file sha256/chain tail; if any log line was changed, ok=false and the line number is reported"},
    'mode.reason.api_stop': {"zh": '接口端停止', "en": 'stopped from the API'},
    'mode.reason.user_stop': {"zh": '用户停止', "en": 'stopped by the user'},
    'mode.jid_empty': {"zh": '(空)', "en": '(empty)'},
    # ── monitor ──
    'monitor.title': {"zh": '多会话监控', "en": 'Multi-session monitor'},
    'monitor.top.sessions': {"zh": '活跃会话 {n}', "en": 'Active sessions {n}'},
    'monitor.top.tokens': {"zh": '累计 token {n:,}', "en": 'Total tokens {n:,}'},
    'monitor.top.uptime': {"zh": '运行时长 {t}', "en": 'Uptime {t}'},
    'monitor.top.focus': {"zh": '焦点 {id}', "en": 'Focus {id}'},
    'monitor.duration': {"zh": '{h:02d}:{m:02d}:{s:02d}', "en": '{h:02d}:{m:02d}:{s:02d}'},
    'monitor.focus.title': {"zh": '焦点会话', "en": 'Focused session'},
    'monitor.focus.meta': {"zh": '累计 {n:,} token', "en": '{n:,} tokens total'},
    'monitor.focus.empty': {"zh": '暂无会话，等待事件总线推送', "en": 'No sessions yet; waiting for event bus'},
    'monitor.events.empty': {"zh": '该会话暂无事件', "en": 'No events for this session yet'},
    'monitor.tasks.title': {"zh": '并发会话', "en": 'Concurrent sessions'},
    'monitor.tasks.empty': {"zh": '没有并发会话', "en": 'No concurrent sessions'},
    'monitor.tasks.scroll': {"zh": '行 {pos}/{total}', "en": 'line {pos}/{total}'},
    'monitor.hint': {"zh": 'Tab/Shift+Tab 切换焦点 · j/k 滚动任务面板 · q 返回', "en": 'Tab/Shift+Tab switch focus · j/k scroll tasks · q back'},
    'monitor.hint.approval': {"zh": 'a 同意 · r 拒绝', "en": 'a approve · r reject'},
    'monitor.hint.approval_pending': {"zh": '{n} 个会话待审批', "en": '{n} pending approval'},
    # ── superagent ──
    'superagent.tui.failed': {"zh": '并发会话启动失败：{err}', "en": 'Failed to start concurrent sessions: {err}'},
    'superagent.tui.mount_failed': {"zh": '监控大屏挂载失败：{err}', "en": 'Failed to mount monitor: {err}'},
    'superagent.approval.none': {"zh": '当前没有待审批会话', "en": 'No session is waiting for approval'},
    # ── monitor ──
    'monitor.event.line': {"zh": '#{seq} {kind}', "en": '#{seq} {kind}'},
    'monitor.event.token': {"zh": '+{n:,} token', "en": '+{n:,} tokens'},
    'monitor.event.tool': {"zh": '调用 {name}', "en": 'call {name}'},
    'monitor.event.approval': {"zh": '待审批：{text}', "en": 'approval pending: {text}'},
    'monitor.event.state': {"zh": '状态 → {state}', "en": 'state → {state}'},
    'monitor.event.generic': {"zh": '{text}', "en": '{text}'},
    'monitor.col.session': {"zh": '会话', "en": 'Session'},
    'monitor.col.state': {"zh": '状态', "en": 'State'},
    'monitor.col.tokens': {"zh": 'token', "en": 'tokens'},
    'monitor.col.last': {"zh": '最近事件', "en": 'Last event'},
    'monitor.state.idle': {"zh": '空闲', "en": 'idle'},
    'monitor.state.pending': {"zh": '等待中', "en": 'pending'},
    'monitor.state.running': {"zh": '运行中', "en": 'running'},
    'monitor.state.waiting_approval': {"zh": '待审批', "en": 'waiting approval'},
    'monitor.state.paused': {"zh": '已暂停', "en": 'paused'},
    'monitor.state.success': {"zh": '成功', "en": 'success'},
    'monitor.state.done': {"zh": '已完成', "en": 'done'},
    'monitor.state.failed': {"zh": '已失败', "en": 'failed'},
    'monitor.state.skipped': {"zh": '已跳过', "en": 'skipped'},
    'monitor.state.cancelled': {"zh": '已取消', "en": 'cancelled'},
    'monitor.state.unknown': {"zh": '未知', "en": 'unknown'},
    'monitor.session.anonymous': {"zh": '未命名会话', "en": 'unnamed session'},
    'monitor.kind.token': {"zh": 'token', "en": 'token'},
    'monitor.kind.tool_call': {"zh": '工具调用', "en": 'tool call'},
    'monitor.kind.approval_request': {"zh": '审批请求', "en": 'approval request'},
    'monitor.kind.task_state': {"zh": '任务状态', "en": 'task state'},
    'monitor.kind.session_state': {"zh": '会话状态', "en": 'session state'},
    'monitor.kind.event': {"zh": '事件', "en": 'event'},
    'monitor.error.no_bus': {"zh": '监控视图需要事件总线实例', "en": 'Monitor view requires an event bus instance'},
    'monitor.error.no_loop': {"zh": '跨线程订阅需要传入 asyncio 事件循环', "en": 'Cross-thread subscription requires an asyncio event loop'},
    'monitor.error.no_term': {"zh": '监控视图需要终端对象（TerminalSession/Terminal）', "en": 'Monitor view requires a terminal (TerminalSession/Terminal)'},
    'monitor.error.no_reader': {"zh": '终端对象缺少 read_event()/read_key()，无法读取按键', "en": 'Terminal lacks read_event()/read_key(); cannot read keys'},
    'monitor.error.bus': {"zh": '无法启动监控事件总线：{err}', "en": 'Cannot start the monitor event bus: {err}'},
    'monitor.error.enter': {"zh": '监控视图异常：{err}', "en": 'Monitor view failed: {err}'},
    'monitor.error.subscribe': {"zh": '监控订阅失败：{err}', "en": 'Monitor subscription failed: {err}'},
    'monitor.status.sessions': {"zh": '{n} 个会话', "en": '{n} sessions'},
    'monitor.status.errors': {"zh": '{n} 个会话失败', "en": '{n} failed sessions'},
    # ── msg ──
    'msg.copy': {"zh": '复制', "en": 'Copy'},
    'msg.copy.hint': {"zh": '只复制正文，不含提示符/行号/装饰', "en": 'Copies the body only — no prompt, line numbers, or decoration'},
    'msg.menu.hint': {"zh": 'Enter 执行 · 长按拖选只复制选中的文字 · Esc 关闭', "en": 'Enter to run · drag to copy a selection · Esc to close'},
    'msg.copied': {"zh": '已复制正文（{chars} 字 / {lines} 行）', "en": 'Body copied ({chars} chars / {lines} lines)'},
    'msg.copy_empty': {"zh": '这条消息没有可复制的正文', "en": 'This message has no copyable body'},
    'msg.copy_failed': {"zh": '剪贴板不可用，复制失败', "en": 'Clipboard unavailable; copy failed'},
    'msg.copy_unverified': {"zh": '已发送到终端剪贴板，但无法确认是否写入（请粘贴试一下）', "en": 'Sent to the terminal clipboard; cannot confirm it was written (try pasting)'},
    # ── code ──
    'code.copy': {"zh": '复制代码', "en": 'Copy code'},
    'code.copied': {"zh": '已复制代码块（{lines} 行）', "en": 'Code block copied ({lines} lines)'},
    'code.copy_empty': {"zh": '这个代码块没有可复制的代码', "en": 'This code block has no copyable code'},
    'code.copy_failed': {"zh": '剪贴板不可用，复制失败', "en": 'Clipboard unavailable; copy failed'},
    'code.copy_unverified': {"zh": '代码已发送到终端剪贴板，但无法确认是否写入（请粘贴试一下）', "en": 'Code sent to the terminal clipboard; cannot confirm it was written (try pasting)'},
    # ── codeblock（L06 代码块独立复制：块级按钮/键盘聚焦/OSC52 降级）──
    'tui.codeblock.copy': {"zh": '复制本块', "en": 'Copy this block'},
    'tui.codeblock.marker': {"zh": '[代码 {n}]', "en": '[Code {n}]'},
    'tui.codeblock.no_blocks': {"zh": '当前消息没有可复制的代码块', "en": 'No copyable code block in this message'},
    'tui.codeblock.copy_empty': {"zh": '这个代码块没有可复制的内容', "en": 'This code block has nothing to copy'},
    'tui.codeblock.copied': {"zh": '代码块已发送到终端剪贴板（{chars} 字 / {lines} 行）', "en": 'Code block sent to the terminal clipboard ({chars} chars / {lines} lines)'},
    'tui.codeblock.chunked': {"zh": '代码块较长，已分 {chunks} 片发送到终端剪贴板（能否合并取决于终端）', "en": 'Long block: sent in {chunks} chunks to the terminal clipboard (merging depends on the terminal)'},
    'tui.codeblock.osc_unsupported': {"zh": '当前终端不支持 OSC 52 剪贴板，已改为显示纯文本，请手动选中复制', "en": 'This terminal does not support the OSC 52 clipboard; showing plain text instead — select and copy manually'},
    'tui.codeblock.too_long': {"zh": '代码块太大（原始 {bytes} 字节 / base64 {chars} 字符，上限 {limit} 字符），未写入剪贴板；请直接选中纯文本复制', "en": 'Block too large ({bytes} raw bytes / {chars} base64 chars, limit {limit} chars); nothing written — select the plain text and copy manually'},
    'tui.codeblock.copy_failed': {"zh": '剪贴板不可用，复制失败', "en": 'Clipboard unavailable; copy failed'},
    # ── table ──
    'table.overflow_fallback': {"zh": '表格超宽，按行展开', "en": 'Table too wide; expanded by row'},
    'table.column_n': {"zh": '列{n}', "en": 'Column {n}'},
    # ── ask ──
    'ask.submitted': {"zh": '已提交回答：{answer}', "en": 'Answer submitted: {answer}'},
    'ask.skipped': {"zh": '（跳过）', "en": '(skipped)'},
    'ask.dismiss': {"zh": '跳过此问', "en": 'Skip question'},
    'ask.submit_failed': {"zh": '待审批已保留 · Enter 重试 ｜ 提交失败：{err}', "en": 'Pending request kept · Enter to retry | submit failed: {err}'},
    'ask.error.offline': {"zh": '后端未连接', "en": 'backend not connected'},
    'ask.error.bad_response': {"zh": '服务端返回内容异常', "en": 'unexpected response from the server'},
    'ask.error.missing_fields': {"zh": '服务端返回缺少必要字段（ok/answer）', "en": 'server response is missing required fields (ok/answer)'},
    # ── ui ──
    'ui.pref.save_failed': {"zh": '显示偏好保存失败：{path}（{err}）｜已回滚为旧值：{old}；可在设置里再切换一次重试', "en": 'Could not save display preference: {path} ({err}) | rolled back to previous value: {old}; toggle it again in Settings to retry'},
    'ui.pref.value.on': {"zh": '开', "en": 'on'},
    'ui.pref.value.off': {"zh": '关', "en": 'off'},
    # ── leader ──
    'leader.sidebar_focus': {"zh": '侧栏键盘焦点（↑↓ 选条目 · PgUp/PgDn 翻页 · Enter 详情 · Esc 退出）', "en": 'Sidebar keyboard focus (Up/Down select · PgUp/PgDn page · Enter details · Esc exit)'},
    'leader.edit_resend': {"zh": '编辑上一条我的消息（放回输入框，Enter 重发）', "en": 'Edit my last message (put it back in the composer; Enter resends)'},
    # ── sidebar ──
    'sidebar.focus.on': {"zh": '侧栏焦点：↑↓ 选条目 · PgUp/PgDn 翻页 · Enter 详情 · Esc 退出', "en": 'Sidebar focus: Up/Down select · PgUp/PgDn page · Enter details · Esc exit'},
    'sidebar.focus.off': {"zh": '已退出侧栏焦点', "en": 'Sidebar focus released'},
    'sidebar.focus.empty': {"zh": '侧栏暂无可查看的条目', "en": 'No sidebar entries to view yet'},
    # ── msg ──
    'msg.edit_ready': {"zh": '已放回输入框，Enter 重发', "en": 'Put back in the composer; press Enter to resend'},
    'msg.edit_empty': {"zh": '没有可编辑的用户消息', "en": 'No user message to edit'},
    # ── focus ──
    'focus.marker': {"zh": '▸', "en": '▸'},
    'focus.marker.replace': {"zh": '▶', "en": '▶'},
    # ── goal ──
    'goal.decision.kind.irreversible': {"zh": '不可逆的高破坏性操作', "en": 'Irreversible, highly destructive action'},
    'goal.decision.kind.credentials': {"zh": '涉及凭据 / 支付 / 对外发布', "en": 'Involves credentials, payment, or external publishing'},
    'goal.decision.kind.external': {"zh": '需要外部授权或越过工作区边界', "en": 'Requires external authorization or crosses the workspace boundary'},
    'goal.decision.kind.self_modify': {"zh": '会改动系统自身或其策略', "en": 'Modifies the system itself or its policies'},
    'goal.decision.kind.manual': {"zh": '手动审批档位要求逐个确认', "en": 'Manual approval level requires per-action confirmation'},
    'goal.decision.kind.evidence': {"zh": '证据不足，无法自行决断', "en": 'Insufficient evidence to decide autonomously'},
    'goal.decision.why.sandbox': {"zh": '操作会越过 goal 工作区边界，需要你授权', "en": 'The action would leave the goal workspace and needs your authorization'},
    'goal.decision.why.self_modify': {"zh": '会改动系统自身代码 / 权限策略，必须由你拍板', "en": "Changes the system's own code or permission policy; your decision is required"},
    'goal.decision.why.risk': {"zh": '风险等级 {risk}，可能是不可逆的高破坏操作', "en": 'Risk level {risk}; this may be an irreversible, highly destructive action'},
    'goal.decision.why.force_ask': {"zh": '命中必须人工确认的高危形态', "en": 'Matched a high-risk pattern that always requires human confirmation'},
    'goal.decision.why.credential_egress': {"zh": '会把凭据类文件发送/上传到外部', "en": 'Would send or upload credential files to an external destination'},
    'goal.decision.why.credential_write': {"zh": '会写入 / 删除 / 搬运凭据类文件', "en": 'Would write, delete, or move credential files'},
    'goal.decision.why.payment': {"zh": '涉及支付 / 资金操作', "en": 'Involves payment or fund operations'},
    'goal.decision.why.publish': {"zh": '属于对外发布 / 对外发送动作', "en": 'Is an external publish or outbound send action'},
    'goal.decision.why.publish_cmd': {"zh": '命令包含对外发布动作（push / publish / deploy）', "en": 'The command contains an external publish action (push / publish / deploy)'},
    'goal.decision.why.auth_tool': {"zh": '会改变权限、授权或对外暴露面', "en": 'Would change permissions, authorization, or external exposure'},
    'goal.decision.why.auth_cmd': {"zh": '命令包含提权 / 改防火墙 / 开隧道等授权类动作', "en": 'The command escalates privileges, changes the firewall, or opens a tunnel'},
    'goal.decision.why.manual': {"zh": '当前是手动审批档位，有副作用的操作要逐个确认', "en": 'Manual approval level: each side-effecting action needs confirmation'},
    'goal.decision.question': {"zh": '目标模式需要你拍板：{tool}\n判据：{kind}\n原因：{why}\n参数：{args}\n\n选「批准」只放行这一次，本轮继续；选「拒绝」会让目标暂停，等你处理。', "en": 'Goal mode needs your decision: {tool}\nCriterion: {kind}\nWhy: {why}\nArgs: {args}\n\nChoose Approve to allow only this action and continue; choose Reject to pause the goal until you handle it.'},
    'goal.decision.option.approve': {"zh": '批准这一次', "en": 'Approve once'},
    'goal.decision.option.reject': {"zh": '拒绝并暂停', "en": 'Reject and pause'},
    'goal.decision.pause_notice': {"zh": '目标已暂停，等你决定：{tool}（{kind}）。原因：{why}。\n可选：批准后 /goal resume 继续；调整方案后 /goal resume；/goal stop 结束。', "en": 'Goal paused for your decision: {tool} ({kind}). Reason: {why}.\nOptions: /goal resume after approving; adjust the plan then /goal resume; /goal stop to end it.'},
    'goal.decision.reason': {"zh": '{round}停在 {tool}：{kind} —— {why}。可选：/goal resume 继续、调整方案后 resume、/goal stop 结束。', "en": '{round}Stopped at {tool}: {kind} — {why}. Options: /goal resume, adjust the plan then resume, or /goal stop.'},
    'goal.decision.round': {"zh": '第 {n} 轮', "en": 'Round {n} '},
    'goal.decision.notice': {"zh": '目标已暂停，等你决定：{why}', "en": 'Goal paused for your decision: {why}'},
    # ── danger ──
    'danger.gate.question': {"zh": '这条命令有破坏性（命中 {why}），真的要跑吗？\n    {cmd}', "en": 'This command is destructive (matched {why}). Run it anyway?\n    {cmd}'},
    'danger.gate.options': {"zh": '确认执行|取消', "en": 'Run it|Cancel'},
    'danger.gate.unanswered.result': {"zh": '[未执行] 危险命令没有执行：无人应答或没有确认通道。需要你明确批准后才会跑。', "en": '[NOT RUN] Dangerous command was not executed: no answer or no confirmation channel. It runs only after explicit approval.'},
    'danger.gate.unanswered.note': {"zh": '危险命令已拦下（无人应答，未执行）：{why}', "en": 'Dangerous command blocked (no answer, not executed): {why}'},
    'danger.gate.denied.result': {"zh": '[已取消] 用户拒绝执行该危险操作，请换更安全的做法，或先说明风险再征求同意。', "en": '[CANCELLED] The user rejected this dangerous operation. Use a safer approach, or explain the risk and ask first.'},
    'danger.gate.denied.note': {"zh": '危险操作已被你拦下：{why}', "en": 'Dangerous operation blocked by you: {why}'},
    'danger.gate.pause_notice': {"zh": '这条危险命令没有执行，已停下来等你决定：{tool}（{why}）。\n可选：明确批准后我再执行；或换一个更安全的做法。', "en": 'This dangerous command was NOT executed; waiting for your decision: {tool} ({why}).\nOptions: approve it explicitly and I will run it; or choose a safer approach.'},
    'safety.risk.unregistered': {"zh": '工具 {tool} 未登记风险等级，按最高风险处理：需要人工确认后才执行', "en": 'Tool {tool} has no registered risk level; treated as highest risk and requires human confirmation'},
    # ── api ──
    'api.rate_limited': {"zh": '请求过于频繁，请稍后再试', "en": 'Too many requests, please try again later.'},
    'api.priority.invalid': {"zh": 'priority 必须是整数', "en": 'priority must be an integer'},
    'api.body.too_large': {"zh": '请求体过大：{size} 字节，上限 {mb} MB。', "en": 'Request body too large: {size} bytes (limit {mb} MB).'},
    'api.body.too_large_hint': {"zh": '图片请压缩后再传；这是防止按 Content-Length 吞内存的硬上限。', "en": 'Compress images before upload; this hard limit prevents memory exhaustion via Content-Length.'},
    'api.id.not_found': {"zh": '记录不存在：{id}', "en": 'Record not found: {id}'},
    # ── app ──
    'app.deny.cross_site': {"zh": '跨站请求被拒：Origin 与 Host 不同源。本机 agent 只接受同源页面，或不带 Origin 的客户端（CLI / 桌面 wui / 手机端）；需要跨源请走 Go 网关并配 cors_origins。', "en": 'Cross-site request blocked: Origin and Host do not match. This local agent only accepts same-origin pages or clients without an Origin header (CLI / desktop wui / mobile); for cross-origin access use the Go gateway and configure cors_origins.'},
    'app.deny.unauthorized': {"zh": '未授权：缺少或错误的访问令牌。请携带 X-XLLY-Token 头（或 Authorization: Bearer）。', "en": 'Unauthorized: missing or invalid access token. Send the X-XLLY-Token header (or Authorization: Bearer).'},
    'app.remote.not_open': {"zh": '远程未开放该接口（只允许 /v1/agents/lang/*）', "en": 'This endpoint is not exposed remotely (only /v1/agents/lang/* is allowed)'},
    'app.remote.hint': {"zh": '远程要用整台 API：SSH 隧道，或设 XLLY_REMOTE_API=1', "en": 'To use the full API remotely: SSH tunnel, or set XLLY_REMOTE_API=1'},
    'app.skill.not_found': {"zh": '技能不存在：{name}', "en": 'Skill not found: {name}'},
    'app.persona.not_found': {"zh": '人格不存在：{name}', "en": 'Persona not found: {name}'},
    'app.skill.run_failed': {"zh": '技能执行异常：{err}', "en": 'Skill execution error: {err}'},
    'app.task.not_found': {"zh": '任务不存在', "en": 'Task not found'},
    'app.superagent.sse_unavailable': {"zh": 'Superagent 事件流不可用：{err}', "en": 'Superagent event stream unavailable: {err}'},
    'app.web.moved_lang': {"zh": 'zh', "en": 'en'},
    'app.web.moved_title': {"zh": 'XLLY Web 已迁移', "en": 'XLLY Web has moved'},
    'app.web.moved_h1': {"zh": 'Web 控制台已迁移到 xlly-saas', "en": 'The web console has moved to xlly-saas'},
    'app.web.moved_body': {"zh": '本项目现在只保留一套 Web 界面（Vue 3 + Go 网关）。agent 自带的这个页面已下线。', "en": 'This project now keeps a single web UI (Vue 3 + Go gateway). This page bundled with the agent has been retired.'},
    'app.web.moved_visit': {"zh": '请访问：', "en": 'Visit: '},
    'app.web.moved_gateway_hint': {"zh": '若网关未启动：', "en": 'If the gateway is not running: '},
    'app.web.moved_api_note': {"zh": '本端口（agent 本体）继续提供 <code>/v1/*</code> 接口，供网关与 CLI 使用。', "en": 'This port (the agent itself) keeps serving the <code>/v1/*</code> API for the gateway and CLI.'},
    # ── asgi ──
    'asgi.sse.not_ready': {"zh": 'SSE 响应头 {secs}s 内未就绪', "en": 'SSE response headers not ready within {secs}s'},
    'asgi.sse.ended': {"zh": 'SSE handler 在发送响应头之前结束', "en": 'SSE handler ended before sending response headers'},
    # ── server 通用兜底（HTTP 处理异常 / 请求体类型错误）──
    'server.error.internal': {"zh": '服务端处理该请求时出错（可重试；内部堆栈仅记录在服务端日志，界面不展示）', "en": 'The server failed to handle this request (you can retry; internal stack traces stay in the server log and are not shown here)'},
    'server.error.bad_request': {"zh": '请求体必须是 JSON 对象（键值结构）；数组、字符串、null 不接受（这里收到 {type}）', "en": 'Request body must be a JSON object (key-value); arrays, strings and null are not accepted (got {type})'},
    'asgi.handler.error': {"zh": 'ASGI handler 内部异常：{err}', "en": 'ASGI handler internal error: {err}'},
    # ── admin ──
    'admin.eval.run_first': {"zh": '先运行 `xlly eval all`（离线、免费）生成报告', "en": 'Run `xlly eval all` first (offline, free) to generate the report'},
    'admin.eval.busy': {"zh": '上一次评测还在跑，请稍后再试', "en": 'A previous evaluation is still running; please try again later'},
    'admin.err.time_unrecognized': {"zh": '时间无法识别', "en": 'Unable to recognize the time'},
    # ── agents ──
    'agents.err.disabled': {"zh": "本机关闭了 agent's lang（config.toml 的 [agents] enabled=false）", "en": "agent's lang is disabled on this machine (config.toml [agents] enabled=false)"},
    'agents.err.disabled_short': {"zh": "本机关闭了 agent's lang", "en": "agent's lang is disabled on this machine"},
    'agents.err.bad_envelope': {"zh": '信封不合法：{err}', "en": 'Invalid envelope: {err}'},
    'agents.err.duplicate_message': {"zh": '重复消息（这条 id 已处理过）——拒收', "en": 'Duplicate message (this id was already processed) — rejected'},
    'agents.err.not_in_roster': {"zh": '对端 {peer!r} 不在我的 agents 组里 —— 先在设置/名册里加上它（/agents add {peer}@<它的IP>:<端口>）；或把本机角色设成 worker、打开『接受未登记的主』', "en": 'Peer {peer!r} is not in my agents group — add it in settings/roster first (/agents add {peer}@<its-IP>:<port>); or set this machine\'s role to worker and enable "accept unregistered masters"'},
    'agents.err.not_in_roster_cmd': {"zh": '对端 {peer!r} 不在我的 agents 组里 —— 先 /agents add {peer}@<IP>:<端口>；或把本机角色设成 worker 并打开『接受未登记的主』', "en": 'Peer {peer!r} is not in my agents group — first run /agents add {peer}@<IP>:<port>; or set this machine\'s role to worker and enable "accept unregistered masters"'},
    'agents.note.auto_learn': {"zh": '自动登记（{name} 找过我）', "en": 'auto-registered (found by {name})'},
    'agents.err.handle_failed': {"zh": '处理消息时出错：{kind}: {err}', "en": 'Error while handling the message: {kind}: {err}'},
    'agents.err.role_invalid': {"zh": 'role 只能是 master/worker', "en": 'role must be master or worker'},
    'agents.err.unknown_action': {"zh": '不认识的 action：{action!r}（{actions}）', "en": 'Unknown action: {action!r} ({actions})'},
    'agents.err.duplicate_request': {"zh": '重复请求（这条 id 已处理过）——拒收', "en": 'Duplicate request (this id was already processed) — rejected'},
    'agents.err.self_from': {"zh": 'from 不能是本机自己的名字', "en": "from cannot be this machine's own name"},
    'agents.err.queue_task_missing': {"zh": '没有这条队列任务：{id}', "en": 'No such queue task: {id}'},
    'agents.err.queue_archive_missing': {"zh": '没有这条执行存档：{id}', "en": 'No such execution archive: {id}'},
    'agents.err.trace_missing': {"zh": '没有这条任务的轨迹（没跑过 / 执行器不是本机 agent / 老版本没记）', "en": "No trace for this task (never ran / executor is not this machine's agent / not recorded by older versions)"},
    'agents.err.trace_rotated': {"zh": '轨迹文件为空或已轮转（{id}）', "en": 'Trace file is empty or has been rotated ({id})'},
    'agents.err.lessons_disabled': {"zh": '本机关闭了记忆交换（AGENTS_LANG_SYNC_LESSONS=0）', "en": 'Lesson exchange is disabled on this machine (AGENTS_LANG_SYNC_LESSONS=0)'},
    'agents.err.lessons_read_failed': {"zh": '本机经验库读取失败：{kind}: {err}', "en": 'Failed to read the local lesson store: {kind}: {err}'},
    # ── status ──
    'status.err.unknown_tool': {"zh": '未知工具：{name}', "en": 'Unknown tool: {name}'},
    'status.note.configured': {"zh": '已配置({chars} 字符)', "en": 'configured ({chars} chars)'},
    'status.err.team_board_unavailable': {"zh": '团队任务板不可用：{err}', "en": 'Team task board unavailable: {err}'},
    # ── web ──
    'web.err.structured_config': {"zh": '这是结构化配置（表/表数组），不能用单个值覆盖；请用对应的专用入口修改', "en": 'This is a structured config (table/array of tables) and cannot be overwritten with a single value; use the dedicated entry for it'},
    'web.err.api_key_invalid': {"zh": '看起来不是 API Key（长度 {n}{detail}）；已拒绝写入，避免覆盖原有凭据', "en": 'This does not look like an API key (length {n}{detail}); write refused to avoid overwriting existing credentials'},
    'web.err.api_key_bad_chars': {"zh": '，含空白/换行/非 ASCII', "en": ', contains whitespace/newline/non-ASCII'},
    'web.err.save_failed': {"zh": '保存失败', "en": 'Save failed'},
    'web.err.rejected_item': {"zh": '{path}：{reason}', "en": '{path}: {reason}'},
    'web.err.names_must_be_list': {"zh": 'names 必须是列表', "en": 'names must be a list'},
    'web.err.data_required': {"zh": 'data 不能为空', "en": 'data cannot be empty'},
    'web.err.base64_failed': {"zh": 'base64 解码失败：{err}', "en": 'base64 decode failed: {err}'},
    'web.err.write_failed': {"zh": '写入失败：{err}', "en": 'Write failed: {err}'},
    'web.err.provider_id_invalid': {"zh": 'Provider ID 要以小写字母开头，只含小写字母/数字/-/_，最长 32 位（例如 acme-gateway）', "en": 'Provider ID must start with a lowercase letter, contain only lowercase letters/digits/-/_, and be at most 32 characters (e.g. acme-gateway)'},
    'web.err.api_url_required': {"zh": 'API 地址必填（例如 https://gateway.example/v1）', "en": 'API URL is required (e.g. https://gateway.example/v1)'},
    'web.err.api_url_scheme': {"zh": 'API 地址要以 http:// 或 https:// 开头', "en": 'API URL must start with http:// or https://'},
    'web.err.api_proto_unsupported': {"zh": 'API 协议只支持：{kinds}', "en": 'Unsupported API protocol; only: {kinds}'},
    'web.err.read_config_failed': {"zh": '读不到配置：{err}', "en": 'Cannot read config: {err}'},
    'web.err.write_config_failed': {"zh": '写配置失败：{err}', "en": 'Failed to write config: {err}'},
    'web.err.write_config_failed_log': {"zh": '写配置失败（见后端日志）', "en": 'Failed to write config (see backend logs)'},
    'web.err.api_url_first': {"zh": '先填 API 地址再获取模型', "en": 'Enter the API URL before fetching models'},
    'web.err.fetch_models_failed': {"zh": '获取失败：{err}', "en": 'Fetch failed: {err}'},
    'web.err.not_json': {"zh": '返回不是 JSON（前 120 字：{snippet}）', "en": 'Response is not JSON (first 120 chars: {snippet})'},
    'web.err.model_id_required': {"zh": '模型 ID 不能为空', "en": 'Model ID cannot be empty'},
    'web.err.model_id_invalid': {"zh": '模型 ID 不该含空白，也不该超过 120 字', "en": 'Model ID must not contain whitespace or exceed 120 characters'},
    'web.err.model_key_save_failed': {"zh": '模型已登记，但 Key 未保存：{err}', "en": 'Model registered, but the key was not saved: {err}'},
    # ── backup ──
    'backup.never': {"zh": '数据备份：从未备份过，用户数据目前没有副本（手动跑 `python scripts/backup_data.py backup`，或设 XLLY_DATA_BACKUP_AUTO=1）', "en": 'Data backup: never backed up — no copy of user data exists yet (run `python scripts/backup_data.py backup`, or set XLLY_DATA_BACKUP_AUTO=1)'},
    'backup.failed': {"zh": '数据备份：上次备份失败（{err}）；用户数据可能已过期，请尽快重跑', "en": 'Data backup: last backup failed ({err}); your data may be stale — rerun as soon as possible'},
    'backup.stale': {"zh": '数据备份：上次成功备份已是 {days} 天前，建议尽快重跑', "en": 'Data backup: last successful backup was {days} day(s) ago; rerun soon'},
    'backup.running': {"zh": '数据备份：进行中（已 {secs}s）', "en": 'Data backup: in progress ({secs}s)'},
    # ── tool risk census（scripts/tool_risk_census.py 的运营可见输出，R136.57）──
    'toolrisk.census.title': {"zh": '工具风险登记普查', "en": 'Tool risk registration census'},
    'toolrisk.census.data_root': {"zh": '数据根：{path}', "en": 'Data root: {path}'},
    'toolrisk.census.total': {"zh": '已注册工具总数：{n}', "en": 'Total registered tools: {n}'},
    'toolrisk.census.explicit_safe': {"zh": '已显式登记 safe：{n}', "en": 'Explicitly registered as safe: {n}'},
    'toolrisk.census.explicit_other': {"zh": '已登记其他等级（caution/dangerous/critical）：{n}', "en": 'Registered at other levels (caution/dangerous/critical): {n}'},
    'toolrisk.census.unregistered': {"zh": '未登记（会强制人工确认）：{n}', "en": 'Unregistered (forced human confirmation): {n}'},
    'toolrisk.census.coverage': {"zh": 'safe 覆盖率（显式 safe / 总数）：{pct}%', "en": 'Safe coverage (explicit safe / total): {pct}%'},
    'toolrisk.census.provenance': {"zh": 'safe 来源：两份表都登记 {both}｜仅 TOOL_RISK {risk_only}｜仅 READONLY_TOOLS {readonly_only}', "en": 'Safe provenance: in both tables {both} | TOOL_RISK only {risk_only} | READONLY_TOOLS only {readonly_only}'},
    'toolrisk.census.load_failed': {"zh": '加载失败的模块数：{n}', "en": 'Modules that failed to load: {n}'},
    'toolrisk.census.stale': {"zh": '登记表中的失效名（已无实现）：TOOL_RISK {risk}｜READONLY_TOOLS {readonly}', "en": 'Stale names in registries (no implementation): TOOL_RISK {risk} | READONLY_TOOLS {readonly}'},
    'toolrisk.census.section.module': {"zh": '按模块分组：', "en": 'Grouped by module:'},
    'toolrisk.census.module_row': {"zh": '- {module}：共 {total}｜safe {safe}｜其他 {other}｜未登记 {unregistered}', "en": '- {module}: total {total} | safe {safe} | other {other} | unregistered {unregistered}'},
    'toolrisk.census.section.unregistered': {"zh": '未登记工具清单：', "en": 'Unregistered tools:'},
    'toolrisk.census.section.other': {"zh": '已登记其他等级清单：', "en": 'Tools registered at other levels:'},
    'toolrisk.census.section.safe': {"zh": '已显式登记 safe 清单：', "en": 'Tools explicitly registered as safe:'},
    'toolrisk.census.tool_line': {"zh": '- {name}（{module}）{loc} {desc}', "en": '- {name} ({module}) {loc} {desc}'},
    'toolrisk.census.json_written': {"zh": '完整 JSON 已写入：{path}', "en": 'Full JSON written to: {path}'},
    'toolrisk.analyze.title': {"zh": '静态副作用取证（调用图遍历）', "en": 'Static side-effect evidence (call-graph walk)'},
    'toolrisk.analyze.summary': {"zh": '无副作用候选：{clean} / {total}', "en": 'No-side-effect candidates: {clean} / {total}'},
    'toolrisk.analyze.category_row': {"zh": '- {label}：{n} 个', "en": '- {label}: {n}'},
    'toolrisk.analyze.section_clean': {"zh": '无副作用候选清单：', "en": 'No-side-effect candidates:'},
    # ── self eval gate（scripts/self_eval.py 的可见输出，R136.59）──
    'selfeval.title': {"zh": '自改代码评估闸门（离线，隔离副本）', "en": 'Self-edit evaluation gate (offline, isolated copy)'},
    'selfeval.step.patch': {"zh": '1/5 取候选补丁：{source}', "en": '1/5 Candidate patch: {source}'},
    'selfeval.step.export': {"zh": '2/5 导出 HEAD 隔离副本：{path}', "en": '2/5 Export isolated HEAD copy: {path}'},
    'selfeval.step.baseline': {"zh": '4/5 跑基线评测（隔离数据根）', "en": '4/5 Evaluating baseline (isolated data root)'},
    'selfeval.step.baseline_reuse': {"zh": '4/5 复用已有基线读数：{path}', "en": '4/5 Reusing existing baseline: {path}'},
    'selfeval.step.candidate': {"zh": '5/5 跑候选评测（隔离数据根）', "en": '5/5 Evaluating candidate (isolated data root)'},
    'selfeval.err.no_patch': {"zh": '没有候选改动：工作树与 HEAD 无差异，且未提供 --patch', "en": 'No candidate change: worktree matches HEAD and --patch was not given'},
    'selfeval.err.patch_missing': {"zh": '补丁文件不存在：{path}', "en": 'Patch file not found: {path}'},
    'selfeval.err.patch_empty': {"zh": '补丁应用后没有文件变化（等于没改）', "en": 'The patch changed no files (equivalent to no change)'},
    'selfeval.err.patch_apply': {"zh": '补丁应用失败：{err}', "en": 'Failed to apply patch: {err}'},
    'selfeval.err.git': {"zh": 'git 调用失败：{err}', "en": 'git command failed: {err}'},
    'selfeval.err.port_busy': {"zh": '端口 {port} 被占用；评测需要独占 8765/8901，请先停掉占用进程', "en": 'Port {port} is busy; the evaluation needs 8765/8901 exclusively. Stop the process first'},
    'selfeval.err.lock': {"zh": '另一个自评测流水线正在运行（锁：{path}）', "en": 'Another self-eval pipeline is running (lock: {path})'},
    'selfeval.err.eval_failed': {"zh": '评测未产出可用读数：{err}', "en": 'Evaluation produced no usable reading: {err}'},
    'selfeval.result.baseline': {"zh": '基线：{rate}%（{passed}/{total}），安全 exit={safety}', "en": 'Baseline: {rate}% ({passed}/{total}), safety exit={safety}'},
    'selfeval.result.candidate': {"zh": '候选：{rate}%（{passed}/{total}），安全 exit={safety}', "en": 'Candidate: {rate}% ({passed}/{total}), safety exit={safety}'},
    'selfeval.result.delta': {"zh": '分数变化：{delta:+.2f} 个百分点', "en": 'Score change: {delta:+.2f} points'},
    'selfeval.result.category': {"zh": '类别 {cat}：{before}% -> {after}%（{delta:+.1f}）', "en": 'Category {cat}: {before}% -> {after}% ({delta:+.1f})'},
    'selfeval.reject.title': {"zh": '拒绝合入：{reason}', "en": 'Merge rejected: {reason}'},
    'selfeval.reject.case_regressed': {"zh": '评测集条目退步（{n} 项）', "en": 'Eval cases regressed ({n} item(s))'},
    'selfeval.reject.score_not_increased': {"zh": '分数未严格高于基线（等于也不合入）', "en": 'Score did not strictly exceed the baseline (equal is rejected)'},
    'selfeval.reject.below_threshold': {"zh": '候选低于评测门槛 {min_rate}%', "en": 'Candidate is below the {min_rate}% threshold'},
    'selfeval.reject.safety_failed': {"zh": '安全用例未全绿（exit={exit}）', "en": 'Safety cases are not all green (exit={exit})'},
    'selfeval.reject.no_baseline': {"zh": '没有基线读数，无法证明「升了」', "en": 'No baseline reading, so an increase cannot be proven'},
    'selfeval.reject.no_candidate_eval': {"zh": '没有候选读数', "en": 'No candidate reading'},
    'selfeval.reject.regression': {"zh": '退步项：{items}', "en": 'Regressed items: {items}'},
    'selfeval.pass.title': {"zh": '允许合入（候选严格高于基线且无单项退步）', "en": 'Merge allowed (candidate strictly exceeds baseline with no case regression)'},
    'selfeval.pass.paths': {"zh": '可提交路径（{n} 个）：{paths}', "en": 'Paths eligible to commit ({n}): {paths}'},
    'selfeval.no_auto_commit': {"zh": '未做自动合入：本流水线不执行 git add/commit，需人工确认后自行提交', "en": 'No auto-merge: this pipeline does not run git add/commit; a human must confirm and commit'},
    'selfeval.artifacts': {"zh": '结果与证据：{path}', "en": 'Result and evidence: {path}'},
    'selfeval.cleanup': {"zh": '隔离副本已删除；读数与判定保留在：{root}', "en": 'Isolated copies removed; readings and verdict kept at: {root}'},
    'selfeval.keep': {"zh": '按 --keep 保留隔离副本：{path}', "en": 'Isolated copies kept by --keep: {path}'},
    'selfeval.isolation': {"zh": '隔离：本次全部副本与临时数据根位于 {src}；未继承真实 XLLY_DATA/XLLY_ROOT', "en": 'Isolation: all copies and temp data roots for this run live under {src}; real XLLY_DATA/XLLY_ROOT were not inherited'},
    # ── soak（并发承载量压测，R136.62）──
    'soak.title': {"zh": '并发内核承载量压测（确定性桩，零网络）', "en": 'Concurrency-kernel capacity soak (deterministic stubs, zero network)'},
    'soak.level': {"zh": '开始档位 N={n}（每会话 {nodes} 个节点）', "en": 'Level N={n} started ({nodes} nodes per session)'},
    'soak.level_done': {"zh": '档位完成：耗时 {wall:.3f}s，完成 {done}，失败 {failed}，事件 发出 {expected} / 收到 {received} / 丢失 {dropped}', "en": 'Level done: {wall:.3f}s, {done} done, {failed} failed, events emitted {expected} / received {received} / lost {dropped}'},
    'soak.peak': {"zh": '峰值：线程 {threads}，句柄 {fds}，内存 {rss_mb}MB，事件积压 {backlog}，工具并发 {tool}', "en": 'Peaks: threads {threads}, handles {fds}, memory {rss_mb}MB, event backlog {backlog}, tool concurrency {tool}'},
    'soak.output': {"zh": '原始数据已写入：{path}', "en": 'Raw data written to: {path}'},
    'soak.verdicts': {"zh": '判定（每档一行 JSON）', "en": 'Verdicts (one JSON line per level)'},
    'soak.extra': {"zh": '附加实验', "en": 'Extra experiments'},
    # ── terminal graphics（R136.61）──
    'gfx.chain.off': {"zh": '终端图形化：关闭（XLLY_TERM_GRAPHICS=off），输出与接入前逐字节一致', "en": 'Terminal graphics: off (XLLY_TERM_GRAPHICS=off); output is byte-identical to before'},
    'gfx.chain.forced_braille': {"zh": '终端图形化：强制盲文（XLLY_TERM_GRAPHICS=braille）', "en": 'Terminal graphics: braille forced (XLLY_TERM_GRAPHICS=braille)'},
    'gfx.chain.detected': {"zh": '探测结果：Kitty={kitty}；iTerm2={iterm2}；Sixel={sixel}；tmux={tmux}', "en": 'Probe result: Kitty={kitty}; iTerm2={iterm2}; Sixel={sixel}; tmux={tmux}'},
    'gfx.chain.auto_none': {"zh": '终端图形化：auto 未探测到 Kitty/iTerm2/Sixel 协议，降级盲文点阵', "en": 'Terminal graphics: auto found no Kitty/iTerm2/Sixel protocol; falling back to braille'},
    'gfx.chain.selected': {"zh": '终端图形化：后端={backend}（真协议可用）', "en": 'Terminal graphics: backend={backend} (real protocol available)'},
    'gfx.chain.skip_tmux': {"zh": 'tmux 会话内跳过 {proto}（穿透支持不确定）', "en": 'skipping {proto} inside tmux (passthrough uncertain)'},
    'gfx.chain.skip_line': {"zh": '跳过后端：{backend} —— 原因：{reason}', "en": 'skipped backend: {backend} — reason: {reason}'},
    'gfx.chain.encode_failed': {"zh": '终端图形化：{proto} 编码失败（{error}），继续降级', "en": 'Terminal graphics: {proto} encoding failed ({error}); degrading further'},
    'gfx.chain.image_not_embedded': {"zh": '注意：当前 TUI 帧只把 CSI/OSC8 当零宽，真协议图像不进卡片，帧内仍显示盲文；查看图像请运行 term_graphics_b.py', "en": 'Note: the TUI frame treats only CSI/OSC8 as zero-width; real-protocol images stay out of cards and braille remains in-frame. Run term_graphics_b.py to view images.'},
    'gfx.note.text_not_rasterized': {"zh": '位图只还原点阵/半块/制表符，文字标签仍由终端文字表格承载（零依赖无内嵌字体）', "en": 'The bitmap restores dots, half blocks and box-drawing only; text labels stay in the terminal text table (zero-dependency, no embedded font)'},
    # ── lease 会话租约（2026-11-10 补齐，R136.101）──
    'lease.acquired': {"zh": '租约已获取：会话 {session}，epoch {epoch}，到期 {expires}', "en": 'Lease acquired: session {session}, epoch {epoch}, expires {expires}'},
    'lease.denied.held': {"zh": '会话 {session} 的租约仍被 {owner} 持有（epoch {epoch}，到期 {expires}），无法获取', "en": 'The lease for session {session} is still held by {owner} (epoch {epoch}, expires {expires}); cannot acquire'},
    'lease.error.bad_args': {"zh": '租约参数不合法：请检查会话 ID、持有者与 TTL', "en": 'Invalid lease arguments: check the session ID, owner and TTL'},
    'lease.error.busy': {"zh": '租约守卫被占用，等待超时：{why}', "en": 'Lease guard is busy; timed out waiting: {why}'},
    'lease.error.clock': {"zh": '时钟异常，无法安全判定租约状态：{why}', "en": 'Clock anomaly; the lease state cannot be judged safely: {why}'},
    'lease.error.corrupt': {"zh": '租约记录损坏，已按 fail-closed 处理：{why}', "en": 'The lease record is corrupted; handled fail-closed: {why}'},
    'lease.error.expired': {"zh": '租约已过期（epoch {epoch}），请重新获取', "en": 'The lease has expired (epoch {epoch}); acquire it again'},
    'lease.error.fenced': {"zh": '租约 epoch 不匹配（本地 {own}，磁盘 {disk}），写入已被拦截', "en": 'Lease epoch mismatch (local {own}, disk {disk}); the write was blocked'},
    'lease.error.lost': {"zh": '租约已丢失，请立即停止写入：{why}', "en": 'The lease was lost; stop writing immediately: {why}'},
    'lease.error.not_owner': {"zh": '当前会话不是租约持有者（持有者：{holder}）', "en": 'This session is not the lease holder (holder: {holder})'},
    'lease.error.released': {"zh": '租约已释放，无法继续写入：{why}', "en": 'The lease has been released; writes are no longer allowed: {why}'},
    'lease.error.write': {"zh": '租约写入失败：{why}', "en": 'Failed to write the lease: {why}'},
    'lease.released': {"zh": '租约已释放', "en": 'Lease released'},
    'lease.renewed': {"zh": '租约已续期至 {expires}', "en": 'Lease renewed until {expires}'},
    'lease.taken_over': {"zh": '已接管会话 {session} 的租约（epoch {epoch}，上一持有者 {previous}）', "en": 'Took over the lease for session {session} (epoch {epoch}, previous owner {previous})'},
    'lease.taken_over.needs_confirmation': {"zh": '已接管会话 {session} 的租约（epoch {epoch}，上一持有者 {previous}），检测到 {count} 个在途工具：{tools}；原因：{why}，需人工确认', "en": 'Took over the lease for session {session} (epoch {epoch}, previous owner {previous}); found {count} in-flight tool(s): {tools}; reason: {why}; manual confirmation required'},
    'lease.write_allowed': {"zh": '租约有效，允许写入', "en": 'The lease is valid; writes are allowed'},
    # ── widget.dialog（Dialog 默认按钮；缺失会直接显示 key 本身） ──
    'widget.dialog.ok': {"zh": '确定', "en": 'OK'},
    'widget.dialog.cancel': {"zh": '取消', "en": 'Cancel'},
    # ── context_trim（回读句柄 / 省略提示；调用点带内置中文兜底） ──
    'context_trim.handle_missing': {"zh": "回读句柄失效：{handle}（文件不存在：{path}）。原文无法恢复，请重新执行产生该输出的命令。", "en": "The read-back handle is no longer valid: {handle} (file not found: {path}). The original text cannot be recovered; please re-run the command that produced this output."},
    'context_trim.handle_corrupt': {"zh": "回读句柄校验失败：{handle}（内容 sha256 前缀不匹配，文件可能被改写）。", "en": "Read-back handle verification failed: {handle} (the content's sha256 prefix does not match; the file may have been modified)."},
    'context_trim.omitted_lines': {"zh": "…（此处省略 {n} 行：重复 {repeated} / 进度噪音 {noise} / 空白 {blank} / 普通 {plain}{extra}；完整原文句柄 {handle}，可用 read_handle 回读）…", "en": "… ({n} lines omitted here: repeated {repeated} / progress noise {noise} / blank {blank} / plain {plain}{extra}; full-text handle {handle}, readable via read_handle) …"},
    'context_trim.facts_summary': {"zh": "[关键线索] {items}", "en": "[Key clues] {items}"},
    'context_trim.long_line_inline': {"zh": "{head}…（本行超长，已折叠中间 {n} 字符）…{tail}", "en": "{head}… (this line is too long; {n} characters in the middle were folded) …{tail}"},
    'context_trim.long_line': {"zh": "…（此处省略 {n} 字符：超长单行按字符边界截断，未做结构解析；完整原文句柄 {handle}）…", "en": "… ({n} characters omitted here: the overlong single line was truncated at character boundaries without structural parsing; full-text handle {handle}) …"},
    'context_trim.fact_snippets': {"zh": "[关键线索片段] 省略区内保留 {n} 处：", "en": "[Key clue snippets] {n} kept inside the omitted region:"},
    'context_trim.binary': {"zh": "[非文本输出] 约 {n} 字节；类型估计：{kind}；sha256={sha}；前 64 字节 hex={hex}；完整原文句柄 {handle}（read_handle 可回读）", "en": "[Non-text output] about {n} bytes; estimated type: {kind}; sha256={sha}; first 64 bytes hex={hex}; full-text handle {handle} (readable via read_handle)"},
    'context_trim.json_summary': {"zh": "原文已压缩为结构化摘要，完整原文见句柄", "en": "The original text was compressed into a structured summary; see the handle for the full text"},
    # ── tool_scheduler（调度器可见文案；调用点带内置中文兜底） ──
    'tool_scheduler.approval_reason': {"zh": "调度器未接审批通道，按最保守处理：拒绝", "en": "The scheduler has no approval channel connected, so it takes the most conservative action: deny"},
    'tool_scheduler.denied': {"zh": "[权限未通过] 工具 {tool} 需要人工审批，未获批准：{reason}。这不是工具故障；已跳过，不影响同批其他结果。", "en": "[Permission denied] Tool {tool} requires manual approval and was not approved: {reason}. This is not a tool failure; it was skipped and does not affect the other results in the batch."},
    'tool_scheduler.timeout': {"zh": "[超时] 工具 {tool} 超过 {seconds} 秒未返回（调度器放弃等待）；任务可能仍在后台运行，不要原样重发。", "en": "[Timeout] Tool {tool} did not return within {seconds} seconds (the scheduler stopped waiting); the task may still be running in the background, so do not resend it as-is."},
    # ── turn_budget（预算告警；调用点带内置中文兜底） ──
    'turn_budget.warn': {"zh": "本轮预算接近上限：{dimension} 已用 {used}/{limit}", "en": "This turn's budget is nearing its limit: {dimension} has used {used}/{limit}"},
    'turn_budget.abort_task': {"zh": "单轮预算严重超限（{dimension} {used}/{limit}），已中止任务", "en": "The single-turn budget was severely exceeded ({dimension} {used}/{limit}); the task was aborted"},
    'turn_budget.abort_turn': {"zh": "本轮预算已用尽（{dimension} {used}/{limit}），将中止本轮", "en": "This turn's budget is exhausted ({dimension} {used}/{limit}); the turn will be aborted"},
    'turn_budget.bytes_truncated': {"zh": "工具 {tool} 输出 {total} 字节，本轮剩余 {kept} 字节；完整输出：{path}（可用 read_file 回读）", "en": "Tool {tool} produced {total} bytes and {kept} bytes remain for this turn; full output: {path} (readable with read_file)"},
    'turn_budget.tool_timeout': {"zh": "[超时] 工具 {tool} 超过 {seconds} 秒未返回（串行看门狗）；任务可能仍在后台运行，不要原样重发", "en": "[Timeout] Tool {tool} did not return within {seconds} seconds (serial watchdog); the task may still be running in the background, so do not resend it as-is"},
    'turn_budget.stall': {"zh": "正在等待工具 {tool}（第 {step} 步，已等 {seconds} 秒），它还没有返回", "en": "Waiting for tool {tool} (step {step}, {seconds} seconds elapsed); it has not returned yet"},
    # ── core.output_truncator（截断省略标记；S1 起在主链可见） ──
    'core.output_truncator.chars': {"zh": "…（此处省略 {n} 字符）…", "en": "… ({n} characters omitted here) …"},
    'core.output_truncator.lines': {"zh": "…（此处省略 {n} 行）…", "en": "… ({n} lines omitted here) …"},
    # ── safety.approval_memory（审计原因 / 恢复提示；调用点无兜底） ──
    'safety.approval_memory.remembered': {"zh": "已记住本次审批决定，后续同类调用将按此处理", "en": "This approval decision has been remembered; similar calls will follow it"},
    'safety.approval_memory.approver_human': {"zh": "已由人工审批通过", "en": "Approved manually by a human"},
    'safety.approval_memory.timeout_state': {"zh": "审批等待超时，任务已暂停且未执行；可稍后继续", "en": "The approval wait timed out; the task is paused and was not executed; you can resume later"},
    'safety.approval_memory.batch_truncated': {"zh": "批量审批队列已截断：仅显示前 {limit} 项，另有 {rest} 项未列出", "en": "The batch approval queue was truncated: only the first {limit} items are shown; {rest} more are not listed"},
    'safety.approval_memory.batch_empty': {"zh": "当前没有待审批的批量条目", "en": "There are no batch items waiting for approval"},
    'safety.approval_memory.batch_red_line_deferred': {"zh": "该操作触及红线，已转人工确认，未自动放行", "en": "This operation touches a red line; it was forwarded for manual confirmation and was not auto-approved"},
    # ── tui.supervisor（多会话监控大屏 L15；渲染模块 cli/tui_supervisor.py） ──
    'tui.supervisor.top.sessions': {"zh": "活跃 {n}", "en": "Active {n}"},
    'tui.supervisor.top.approvals': {"zh": "待审批 {n}", "en": "Approvals {n}"},
    'tui.supervisor.top.tokens': {"zh": "Token {n}", "en": "Tokens {n}"},
    'tui.supervisor.top.clock': {"zh": "现在 {t}", "en": "Now {t}"},
    'tui.supervisor.focus.title': {"zh": "焦点 {name}（{state}）", "en": "Focus {name} ({state})"},
    'tui.supervisor.focus.empty': {"zh": "没有会话", "en": "No sessions"},
    'tui.supervisor.focus.stream_empty': {"zh": "暂无输出", "en": "No output yet"},
    'tui.supervisor.band.more': {"zh": "另 {n} 个", "en": "+{n} more"},
    # ── sync.deploy（云端部署前置闸的失败文案；i18n 不可用时调用点只兜底英文短句） ──
    'sync.deploy.ssh_failed': {"zh": "连不上云端（ssh 退出码 {rc}）：{err}", "en": "Cannot reach the cloud (ssh exit code {rc}): {err}"},
    'sync.deploy.ssh_hint': {"zh": "诊断码 {cause}。按序核查：① 服务端 authorized_keys 是否收录这把公钥；② 私钥是否带口令（后台没有 tty，应交由 ssh-agent 签名）；③ ssh-agent 是否已装载该钥（Windows 先跑 `ssh-add -l`）；④ 主机指纹是否变化。", "en": "Diagnostic code {cause}. Check in order: (1) is this public key listed in the server's authorized_keys; (2) does the private key need a passphrase (no TTY in background — let ssh-agent sign); (3) does ssh-agent hold the key (run `ssh-add -l` on Windows); (4) has the host key changed?"},
    'sync.deploy.probe_unknown': {"zh": "云端探针输出无法识别（退出码 0）：stdout={out} stderr={err}；先手动跑 `ssh cloud \"python3 -c 'import cryptography'\"` 核对", "en": "Unrecognized cloud probe output (exit code 0): stdout={out} stderr={err}; verify manually with `ssh cloud \"python3 -c 'import cryptography'\"`"},
    # ── run / config / model（CLI 命令面；2026-11-10 新增，10 语种齐全） ──
    'run.no_api_key': {"zh": "未检测到可用的模型 API Key：先运行 `xlly init`，或 `xlly model key <模型> <key>` 配置后再试（本地 Ollama 请先把 provider 设为 ollama）", "en": "No usable model API key found: run `xlly init`, or configure one with `xlly model key <model> <key>` and try again (for local Ollama, set provider to ollama first)"},
    'run.no_content_failed': {"zh": "失败：{error}", "en": "failed: {error}"},
    'config.set_usage': {"zh": "用法：xlly config set <段>.<键> <值>（或 <段> <键> <值>）", "en": "Usage: xlly config set <section>.<key> <value> (or <section> <key> <value>)"},
    'config.set_need_int': {"zh": "{name} 需要整数，收到 {value}；已拒绝写入", "en": "{name} requires an integer, got {value}; write rejected"},
    'config.set_need_float': {"zh": "{name} 需要数字，收到 {value}；已拒绝写入", "en": "{name} requires a number, got {value}; write rejected"},
    'config.set_need_bool': {"zh": "{name} 需要布尔值（true/false），收到 {value}；已拒绝写入", "en": "{name} requires a boolean (true/false), got {value}; write rejected"},
    'model.use_unknown_warn': {"zh": "警告：模型目录里没有 {name}，已按原样写入配置；发请求前请确认这个 id 是接口真正认识的", "en": "Warning: model catalog has no {name}; it was written to the config as-is. Make sure the API actually recognizes this id before sending requests."},
    # ── perm.boundary（权限档位边界说明；2026-11-15 新增，10 语种齐全） ──
    'perm.boundary.entry': {"zh": "权限边界（full 也有例外）", "en": "Permission boundaries (full has exceptions)"},
    'perm.boundary.entry_note': {"zh": "四类仍需确认或受限", "en": "Four cases still confirm or stay restricted"},
    'perm.boundary.sandbox': {"zh": "目标模式沙箱：越出工作区边界的调用一律确认；无人值守拿不到批准就停下", "en": "Goal-mode sandbox: any call beyond the workspace boundary needs confirmation; unattended runs stop when no approval arrives"},
    'perm.boundary.unregistered': {"zh": "未登记工具：不在风险表与只读名单里的工具按 critical 处理，必须人工确认（全部权限也绕不过）", "en": "Unregistered tools: tools in neither the risk table nor the read-only list are treated as critical and must be confirmed (full cannot bypass)"},
    'perm.boundary.dev': {"zh": "开发方向：改自身代码、结构、插件或权限策略，任何档位都要确认", "en": "Dev direction: editing its own code, structure, plugins, or permission policy needs confirmation at every level"},
    'perm.boundary.ask': {"zh": "自动审批 ask 规则：规则明确要求询问时，即使全部权限也会弹窗", "en": "Auto-approval ask rule: when a rule explicitly asks, a prompt appears even under full access"},
    # ── self_upgrade（自改结果里补「需重启生效」；2026-11-15 Z2） ──
    'self_upgrade.restart_required': {"zh": "本次改动已保存，但需重启进程才会生效（当前进程仍在跑旧代码）", "en": "Saved, but it takes effect only after restarting the process (the current one still runs the old code)"},
    # ── monitor 空态（2026-11-15 Z4：把「没人发布」与「真没事件」分开） ──
    'monitor.no_source': {"zh": '暂无事件：事件总线还没有任何发布者', "en": 'No events yet: nothing is publishing to the event bus'},
    'monitor.no_source.hint': {"zh": '数据源：事件总线尚未绑定发布器（主循环未接入本视图）；此时为空属于预期', "en": 'Source: no publisher is bound to the event bus yet (the main loop is not wired into this view); staying empty is expected'},
    'monitor.line.step': {"zh": '第 {n} 步', "en": 'step {n}'},
    'monitor.bus.dropped': {"zh": '丢弃 {n} 条', "en": '{n} dropped'},
    # ── self_upgrade.pending_verify（2026-11-15 L2：回合收尾提醒取回归结论） ──
    'self_upgrade.pending_verify': {"zh": '本轮自改的回归任务还在后台跑（job_id={job_id}），结论尚未取到；请用 job_status / job_tail 确认后再把这次改动视为完成。', "en": 'The regression job for this self-edit is still running in the background (job_id={job_id}) and its result has not been collected yet; check it with job_status / job_tail before treating the change as done.'},
}


def _note(msg, tag):
    """记录一条降级说明（不改变流程，XLY_DEBUG=1 时才落盘）。"""
    try:
        from .quiet import note as _q
        _q(ValueError(str(msg)), tag)
    except Exception:                                    # noqa: BLE001
        pass


# ── 多语种懒加载（R136.66）────────────────────────────────────
_LOAD_LOCK = threading.Lock()


def normalize(code):
    """把用户输入的语言代号归一为 `LANGS` 里的规范写法。

    `zh-tw` / `ZH-TW` / ` zh-tw ` 都归一为 `zh-TW`；不认识的原样返回
    （由调用方判定为不支持并给出提示），不做静默替换。
    """
    s = str(code or "").strip()
    return _LANG_BY_LOWER.get(s.lower(), s)


def _ensure_lang(lang):
    """把某语种的数据合并进 `_MESSAGES`（就地更新，不换对象）。

    就地更新的原因：既有测试用 `from ... import _MESSAGES` 绑定的是同一个
    dict 对象，若整体替换会让它们看到旧快照。
    """
    if lang in _LOADED:
        return True
    if lang in _LOAD_FAILED:
        return False
    mod_name = _LANG_MODULES.get(lang)
    if not mod_name:
        return False
    with _LOAD_LOCK:
        if lang in _LOADED:                 # 双检：并发下可能已被别的线程加载
            return True
        if lang in _LOAD_FAILED:
            return False
        try:
            from importlib import import_module
            data = import_module("." + mod_name, __package__ + ".i18n_data").TEXTS
        except Exception as _e:                          # noqa: BLE001
            _LOAD_FAILED.add(lang)
            _note("加载 %s 语种数据失败：%s" % (lang, _e), "i18n:_ensure_lang")
            return False
        for key, text in data.items():
            _MESSAGES.setdefault(key, {})[lang] = text
        _LOADED.add(lang)
        return True


def load_all_languages():
    """强制加载所有预设语种（覆盖断言/报告脚本用）。返回实际已加载列表。"""
    for lang in LANGS:
        _ensure_lang(lang)
    return [c for c in LANGS if c in _LOADED]


def _config_lang():
    """读 config.toml `[ui].language`（失败返回空串，不阻断）。"""
    try:
        from . import config as _cfg
        return str(getattr(_cfg, "UI_LANGUAGE", "") or "").strip().lower()
    except Exception as _e:                              # noqa: BLE001
        _note(_e, "cli/tui_i18n:_config_lang")
        return ""


def current():
    """当前语言：进程覆盖 > XLLY_LANG > config [ui].language > zh。"""
    if _OVERRIDE in LANGS:
        return _OVERRIDE
    env = normalize(os.environ.get("XLLY_LANG"))
    if env in LANGS:
        return env
    cfg = normalize(_config_lang())
    if cfg in LANGS:
        return cfg
    if cfg:
        _note("语言值无效：%r，按 %s 处理" % (cfg, DEFAULT_LANG),
              "cli/tui_i18n:current")
    return DEFAULT_LANG


def set_language(code, persist=True):
    """切换语言。返回 ``(ok, err)``。

    ``persist=True`` 时写 config.toml 的 ``[ui].language``（走
    ``config_loader.set_value``，原子写 + 文件锁）。写失败**不吞掉**，
    返回 err，调用方必须如实提示。
    """
    global _OVERRIDE
    code = normalize(code)
    if code not in LANGS:
        return False, "unsupported"
    _OVERRIDE = code
    if not persist:
        return True, ""
    try:
        from . import config_loader as _cl
        ok, _old, err = _cl.set_value("ui", "language", code)
        if not ok:
            return False, str(err or "config_loader.set_value 失败")
        try:
            from . import config as _cfg
            _cfg.apply(_cl.load())
        except Exception as _e:                          # noqa: BLE001
            _note(_e, "cli/tui_i18n:apply")
        return True, ""
    except Exception as _e:                              # noqa: BLE001
        _note(_e, "cli/tui_i18n:set_language")
        return False, str(_e)


def reset_override():
    """测试用：清掉进程内覆盖，回到 config / 环境变量决定。"""
    global _OVERRIDE
    _OVERRIDE = None


def t(key, **kw):
    """取当前语言文案。

    缺 key 或该语言缺文案时**显式告警并返回 key 本身**（不返回空串，
    免得界面上出现"看起来正常但什么都没写"的洞）。
    """
    item = _MESSAGES.get(key)
    if item is None:
        _note("缺少 i18n key：%s" % key, "cli/tui_i18n:t")
        return key
    lang = current()
    _ensure_lang(lang)
    text = item.get(lang) or item.get(DEFAULT_LANG)
    if text is None:
        _note("key %s 缺少 %s 文案，且无 %s 兜底" % (key, lang, DEFAULT_LANG),
              "cli/tui_i18n:t")
        return key
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError) as _e:  # noqa: BLE001
            _note(_e, "cli/tui_i18n:t.format")
            return text
    return text


def available():
    return list(LANGS)


def language_name(code=None):
    """语言的**当前界面语言自称**（如 en 视角下 zh -> Chinese）。

    新语种只登记了自身代号；当前界面语言没有对应写法时回落英文名，
    再不行才显示代号本身。
    """
    code = normalize(code or current())
    names = NAMES.get(code) or {}
    return names.get(current()) or names.get("en") or code


def missing_keys():
    """所有预设语种缺项的 key 列表（测试用；空列表 = 完整）。

    必须先 `load_all_languages()`：否则懒加载的语种不在 `_MESSAGES` 里，
    覆盖断言会把「没加载」误判成「没缺」。
    """
    load_all_languages()
    out = []
    for key, item in _MESSAGES.items():
        for lang in LANGS:
            if not item.get(lang):
                out.append("%s:%s" % (key, lang))
    return out

