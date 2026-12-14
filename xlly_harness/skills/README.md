# `xlly_harness/skills` —— 技能库：Markdown+frontmatter 的可复用「专家指令」，含版本/统计/状态机

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

把可复用的做事方法存成技能（`<数据根>/skills/<name>/SKILL.md`），支持列表/查看/执行/统计。
**边界**：本目录只负责存与渲染成 prompt；真正「跑」是 `runner.build_skill_prompt` 把内容喂给子 agent，
工具执行仍走 `tools.registry`。

## 关键文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `store.py` | 394 | 技能 CRUD/解析/渲染：`SKILL.md` + `history.jsonl`，version/status/uses/fails |
| `runner.py` | 35 | `build_skill_prompt()`：把技能内容当「专家指令」注入子 agent |
| `__init__.py` | 2 | 包标记 |

## 入口与数据流

- 工具面：`tools/skills_tools.py`（`skill_list/skill_view/skill_save/skill_run…`）→ 本目录。
- 成长环：`growth/learning_loop.py`、`growth/auto_learn.py`、`growth/skills.py` 会把成功经验沉淀成技能。
- 执行：`runner.build_skill_prompt(name)` → 子 agent 以该 prompt 跑一次任务（skill 里的步骤是文本指令，
  不是可执行代码）。
- 存储：`skill_dir()` = `config.ROOT_DIR/skills`（`store.py:26-29`）；名字经 sanitize 防目录穿越
  （`store.py:32-35`）。

## 依赖方向（实测 import）

- 被谁 import：`tools/skills_tools.py`、`tools/growth_tools.py`、`tools/record.py`、`growth/*`、
  `server/app.py`、旧 `web/server.py`。
- 本目录 import：`config`、`logger`（runner 里延迟 import `agent`）——不 import `agent/loop` 本体。

## 相关测试

`tests/learning_loop_test.py`、`tests/learning_feedback_test.py`；数据根相关在 `tests/data_root_test.py`
（技能目录必须跟随 `XLLY_DATA`）。

## 坑 / 注意事项

- **技能内容是 prompt 注入面**：`runner.py:1-8` 明确「把 skill 内容当专家指令喂给子 agent」。
  从网页/他人手里导入的 SKILL.md 等于可指挥你的 agent；不要自动导入不可信来源。
- 覆盖保护：已存在时默认不覆盖，需 `force=True`；改内容保留 created/uses（`store.py:1-10` 状态机）。
- `history.jsonl` 会追加使用/失败记录，涨大后无自动轮转；长期使用要定期清理。
- 状态机 `draft/stable/deprecated` 会筛选用；新技能默认 draft，别指望立刻被 auto_learn 选中。
- 技能名会 sanitize 成 `[A-Za-z0-9_-]`，中文名会被替换成下划线——取名用英文/数字。

## 维护提示

改 SKILL.md 格式要兼容旧文件（`parse_skill` 有默认值补全）；新增字段同步 `list_skills()` 输出与
`tools/skills_tools.py`；涉及「执行」的改动必须保证仍走注册表权限闸门，不要直接 subprocess。
