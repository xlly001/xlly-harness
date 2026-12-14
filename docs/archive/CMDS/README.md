> 人工维护：2026-10-20（test-auditor）；自动骨架由 Lead 生成后人工校准。

# xlly-harness/CMDS —— 命令/交付记录档案（纯文档目录，非代码）

## 职责
保存一次 agent 会话的**完整交付记录**：当时探查到的机制结论 + 因"工具步数上限"没能落盘的完整代码正文，
供人工复制落地与事后追溯"当时为什么这么做"。不是包、不被 import、没有运行入口。

## 关键文件表
| 文件 | 大小 | 作用 |
|---|---|---|
| `record_delivery.md` | 36,538B | 一次交付记录：进度说明 → 探查结论（工具加载机制：`xlly_harness/tools/` 下非下划线 `.py` 被 `load_builtin()` 自动扫描）→ `record.py` 6 个工具的完整实现正文（可直接落盘） |
| `README.md` | 本文件 | 目录说明 |

## 历史背景（为什么会有这个目录）
某次 agent 会话在"探查完成、代码写好，但受工具步数上限所限没能落盘"时，把完整交付正文直接写进了
`record_delivery.md`，让主人照着存文件。它记录了当时对工具加载机制的确认结论与一份完整实现，
属于"交付快照"，不是现行设计文档。0.34 的资料治理口径是：详细资料放 `docs/ai/`（由
`scripts/gen_ai_docs.py` 生成/校验）、旧交接放 `docs/archive/`、新交接放 `docs/handoff/`；`CMDS/`
因此只作为历史档案保留，不再接收新内容。

## 怎么用（人工）
1. 想落地 `record.py`：从 `record_delivery.md` 里复制代码块到 `xlly_harness/tools/record.py`，
   先 `python -c "from xlly_harness.tools import load_builtin; print(load_builtin())"` 确认注册，再补测试。
2. 想追溯历史决策：按文件开头的"探查结论"读，不要把它当当前实现——它记录的是某个时间点的快照。
3. 若确需在本目录引用代码：先 `git grep` 看现实现是否已存在，避免重复实现/覆盖新版本。

## 依赖与平台差异
- 纯 Markdown，无依赖、无平台差异。
- 文档里的示例命令为当时环境（Windows 为主）所写，POSIX 下路径分隔符/编码需自行换算。

## 相关测试
- 无自动测试；若按本目录落地代码，必须新增测试并登记进 `tests/run_quick.py`，
  并跑 `python scripts/gen_ai_docs.py --write`（工具/路由事实表会变）。

## 坑 / 注意事项
1. **内容可能与当前仓库漂移**：先 `git grep`/`git log` 对比现实现再抄，别直接覆盖同名文件。
2. 里面是长行 + 终端块的原始输出，编辑时保持 Markdown 代码围栏完整，否则后续 diff 会很难读。
3. 不要把新的交付记录继续往这里堆——0.34 起该放 `docs/handoff/` 或直接进 PR 说明；`CMDS/` 只保留历史档案。
4. 记录正文可能含真实会话/路径（不含密钥）；外发仓库前先人工过一遍。
